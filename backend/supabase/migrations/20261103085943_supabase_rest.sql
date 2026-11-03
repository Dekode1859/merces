-- Move the existing application tables into the requested public schema.
-- No CASCADE or changes to unrelated public objects.
DO $$
DECLARE table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'accounts', 'issuer_profiles', 'settings_profiles', 'tax_profiles',
        'clients', 'draft_invoices', 'draft_invoice_line_items', 'invoice_sequences',
        'invoices', 'invoice_line_items', 'idempotency_keys', 'assets'
    ] LOOP
        EXECUTE format('ALTER TABLE invoicing.%I SET SCHEMA public', table_name);
    END LOOP;
END $$;
DROP SCHEMA invoicing;

-- Existing tables remain authoritative; no SDK, document mirror or auth.users dependency.
ALTER TABLE public.accounts ADD COLUMN data_revision bigint NOT NULL DEFAULT 0;

-- A draft may reference only its owner's issuer and client. Retain ON DELETE SET NULL
-- on the original client FK, which clears just client_id rather than account_id.
ALTER TABLE public.draft_invoices
    ADD CONSTRAINT draft_owned_issuer FOREIGN KEY (account_id, issuer_profile_id)
        REFERENCES public.issuer_profiles(account_id, id),
    ADD CONSTRAINT draft_owned_client FOREIGN KEY (account_id, client_id)
        REFERENCES public.clients(account_id, id);

CREATE FUNCTION public.merces_resolve_account(p_issuer text, p_subject text, p_email text)
RETURNS uuid LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE account uuid;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(p_issuer || ':' || p_subject, 0));
    SELECT id INTO account FROM public.accounts
        WHERE identity_issuer = p_issuer AND identity_subject = p_subject;
    IF account IS NULL THEN
        account := CASE WHEN p_issuer = 'urn:merces:development'
            THEN p_subject::uuid ELSE gen_random_uuid() END;
        INSERT INTO public.accounts (id, identity_issuer, identity_subject, email)
            VALUES (account, p_issuer, p_subject, p_email);
        INSERT INTO public.settings_profiles (id, account_id)
            VALUES (gen_random_uuid(), account);
    END IF;
    RETURN account;
END $$;

-- One account revision protects all inputs read by a business operation, including
-- profiles, branding, client state and sequences. Every REST mutation uses this RPC.
-- SECURITY INVOKER + service-role-only grants: no arbitrary SQL or browser access.
CREATE FUNCTION public.merces_commit_records(
    p_account uuid, p_revision bigint, p_operations jsonb
) RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE
    current_revision bigint;
    op jsonb;
    v jsonb;
    kind text;
    identifier uuid;
    issuer uuid;
    line jsonb;
    previous public.idempotency_keys;
    remembered jsonb;
BEGIN
    SELECT data_revision INTO current_revision FROM public.accounts
        WHERE id = p_account FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
    IF jsonb_typeof(p_operations) IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'Invalid operation list';
    END IF;
    -- Replays win even when another identical request advanced the account revision.
    FOR op IN SELECT value FROM jsonb_array_elements(p_operations) LOOP
        IF op->>'kind' = 'idempotency' AND op->>'action' = 'put' THEN
            v := op->'value';
            SELECT * INTO previous FROM public.idempotency_keys
                WHERE account_id = p_account
                  AND key = substr(v->>'id', length(p_account::text) + 2);
            IF FOUND THEN
                IF previous.fingerprint <> v->>'fingerprint' THEN
                    RAISE EXCEPTION 'IDEMPOTENCY_KEY_REUSED';
                END IF;
                RETURN previous.response;
            END IF;
        END IF;
    END LOOP;
    IF current_revision IS DISTINCT FROM p_revision THEN
        RAISE EXCEPTION 'CONCURRENT_ACCOUNT_CHANGE';
    END IF;
    FOR op IN SELECT value FROM jsonb_array_elements(p_operations) LOOP
        kind := op->>'kind';
        v := op->'value';
        IF op->>'action' = 'delete' THEN
            identifier := (op->>'id')::uuid;
            CASE kind
            WHEN 'client' THEN
                IF EXISTS (SELECT 1 FROM public.invoices
                    WHERE account_id = p_account AND client_id = identifier) THEN
                    RAISE EXCEPTION 'CLIENT_HAS_INVOICE_HISTORY';
                END IF;
                DELETE FROM public.clients WHERE account_id = p_account AND id = identifier;
            WHEN 'draft' THEN
                DELETE FROM public.draft_invoices
                    WHERE account_id = p_account AND id = identifier AND status = 'draft';
            WHEN 'asset' THEN
                IF EXISTS (SELECT 1 FROM public.issuer_profiles WHERE account_id = p_account
                    AND (data->'branding'->>'logo_asset_id' = identifier::text
                        OR data->'branding'->>'signature_asset_id' = identifier::text))
                    OR EXISTS (SELECT 1 FROM public.invoices WHERE account_id = p_account
                    AND (data->'issuer_snapshot'->'branding'->>'logo_asset_id' = identifier::text
                        OR data->'issuer_snapshot'->'branding'->>'signature_asset_id' = identifier::text)) THEN
                    RAISE EXCEPTION 'ASSET_IN_USE';
                END IF;
                DELETE FROM public.assets WHERE account_id = p_account AND id = identifier;
            ELSE RAISE EXCEPTION 'Unsupported delete';
            END CASE;
            IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
        ELSIF op->>'action' = 'put' THEN
            CASE kind
            WHEN 'account' THEN
                UPDATE public.accounts SET display_name = v->>'display_name',
                    updated_at = (v->>'updated_at')::timestamptz
                    WHERE id = p_account AND id = (v->>'id')::uuid;
                IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
            WHEN 'settings' THEN
                UPDATE public.settings_profiles SET
                    data = v - ARRAY['id','account_id','created_at','updated_at'],
                    updated_at = (v->>'updated_at')::timestamptz
                    WHERE account_id = p_account AND id = (v->>'id')::uuid;
                IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
            WHEN 'issuer' THEN
                INSERT INTO public.issuer_profiles (id, account_id, data, created_at, updated_at)
                    VALUES ((v->>'id')::uuid, p_account, v->'data',
                        (v->>'created_at')::timestamptz, (v->>'updated_at')::timestamptz)
                    ON CONFLICT (account_id) DO UPDATE SET data = EXCLUDED.data,
                        updated_at = EXCLUDED.updated_at;
            WHEN 'tax' THEN
                issuer := (v->>'issuer_profile_id')::uuid;
                IF NOT EXISTS (SELECT 1 FROM public.issuer_profiles
                    WHERE account_id = p_account AND id = issuer) THEN
                    RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND';
                END IF;
                INSERT INTO public.tax_profiles (id, issuer_profile_id, data, created_at, updated_at)
                    VALUES ((v->>'id')::uuid, issuer, v->'data',
                        (v->>'created_at')::timestamptz, (v->>'updated_at')::timestamptz)
                    ON CONFLICT (issuer_profile_id) DO UPDATE SET data = EXCLUDED.data,
                        updated_at = EXCLUDED.updated_at;
            WHEN 'client' THEN
                INSERT INTO public.clients (id, account_id, data, status, archived_at, created_at, updated_at)
                    VALUES ((v->>'id')::uuid, p_account, v->'data', v->>'status',
                        (v->>'archived_at')::timestamptz,
                        (v->>'created_at')::timestamptz, (v->>'updated_at')::timestamptz)
                    ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data, status = EXCLUDED.status,
                        archived_at = EXCLUDED.archived_at, updated_at = EXCLUDED.updated_at
                    WHERE public.clients.account_id = p_account;
                IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
            WHEN 'draft' THEN
                identifier := (v->>'id')::uuid;
                INSERT INTO public.draft_invoices
                    (id, account_id, issuer_profile_id, client_id, data, revision, status, created_at, updated_at)
                    VALUES (identifier, p_account, (v->>'issuer_profile_id')::uuid,
                        (v->>'client_id')::uuid, v->'data', (v->>'revision')::integer,
                        v->>'status', (v->>'created_at')::timestamptz, (v->>'updated_at')::timestamptz)
                    ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data,
                        issuer_profile_id = EXCLUDED.issuer_profile_id, client_id = EXCLUDED.client_id,
                        revision = EXCLUDED.revision, status = EXCLUDED.status, updated_at = EXCLUDED.updated_at
                    WHERE public.draft_invoices.account_id = p_account
                        AND public.draft_invoices.status = 'draft';
                IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
                DELETE FROM public.draft_invoice_line_items WHERE draft_invoice_id = identifier;
                FOR line IN SELECT value FROM jsonb_array_elements(v->'line_items') LOOP
                    INSERT INTO public.draft_invoice_line_items (id, draft_invoice_id, position, data)
                        VALUES ((line->>'id')::uuid, identifier, (line->>'position')::integer,
                            line - ARRAY['id','position']);
                END LOOP;
            WHEN 'sequence' THEN
                issuer := (v->>'issuer_profile_id')::uuid;
                IF NOT EXISTS (SELECT 1 FROM public.issuer_profiles
                    WHERE account_id = p_account AND id = issuer) THEN
                    RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND';
                END IF;
                INSERT INTO public.invoice_sequences (issuer_profile_id, financial_year, last_number)
                    VALUES (issuer, v->>'financial_year', (v->>'number')::bigint)
                    ON CONFLICT (issuer_profile_id, financial_year) DO UPDATE
                        SET last_number = EXCLUDED.last_number;
            WHEN 'invoice' THEN
                identifier := (v->>'id')::uuid;
                IF EXISTS (SELECT 1 FROM public.invoices WHERE id = identifier) THEN
                    -- Issued facts are immutable. Only payment state may change.
                    UPDATE public.invoices SET payment_status = v->>'payment_status',
                        paid_date = (v->>'paid_date')::date
                        WHERE id = identifier AND account_id = p_account;
                    IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
                ELSE
                    INSERT INTO public.invoices
                        (id, account_id, issuer_profile_id, client_id, financial_year, invoice_number,
                            currency, issue_date, grand_total, data, payment_status, paid_date)
                        VALUES (identifier, p_account, (v->>'issuer_profile_id')::uuid,
                            (v->>'client_id')::uuid, v->>'financial_year', (v->>'invoice_number')::bigint,
                            v->>'currency', (v->>'issue_date')::date, (v->>'grand_total')::numeric,
                            v - ARRAY['line_items','payment_status','paid_date'],
                            v->>'payment_status', (v->>'paid_date')::date);
                    FOR line IN SELECT value FROM jsonb_array_elements(v->'line_items') LOOP
                        INSERT INTO public.invoice_line_items (id, invoice_id, position, data)
                            VALUES ((line->>'id')::uuid, identifier, (line->>'position')::integer, line);
                    END LOOP;
                END IF;
            WHEN 'asset' THEN
                INSERT INTO public.assets (id, account_id, purpose, content_type, content, width, height, created_at)
                    VALUES ((v->>'id')::uuid, p_account, v->>'purpose', v->>'content_type',
                        decode(v->>'content', 'base64'), (v->>'width')::integer,
                        (v->>'height')::integer, (v->>'created_at')::timestamptz);
            WHEN 'idempotency' THEN
                INSERT INTO public.idempotency_keys (account_id, key, fingerprint, response)
                    VALUES (p_account, substr(v->>'id', length(p_account::text) + 2),
                        v->>'fingerprint', v->'response');
                remembered := v->'response';
            ELSE RAISE EXCEPTION 'Unsupported record kind';
            END CASE;
        ELSE RAISE EXCEPTION 'Unsupported operation';
        END IF;
    END LOOP;
    IF jsonb_array_length(p_operations) > 0 THEN
        UPDATE public.accounts SET data_revision = data_revision + 1 WHERE id = p_account;
    END IF;
    RETURN remembered;
END $$;

-- No browser/client role may call these functions or access these tables. The
-- backend service role bypasses RLS; tenancy is enforced by verified API identity,
-- account filters, scoped RPC writes and composite foreign keys, not by auth.uid().
REVOKE ALL ON FUNCTION public.merces_resolve_account(text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.merces_commit_records(uuid, bigint, jsonb) FROM PUBLIC;
DO $$
DECLARE table_name text; role_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'accounts', 'issuer_profiles', 'settings_profiles', 'tax_profiles',
        'clients', 'draft_invoices', 'draft_invoice_line_items', 'invoice_sequences',
        'invoices', 'invoice_line_items', 'idempotency_keys', 'assets'
    ] LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC', table_name);
        FOREACH role_name IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = role_name) THEN
                EXECUTE format('REVOKE ALL ON public.%I FROM %I', table_name, role_name);
            END IF;
        END LOOP;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON public.%I TO service_role', table_name);
        END IF;
    END LOOP;
    FOREACH role_name IN ARRAY ARRAY['anon', 'authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = role_name) THEN
            EXECUTE format('REVOKE ALL ON FUNCTION public.merces_resolve_account(text, text, text) FROM %I', role_name);
            EXECUTE format('REVOKE ALL ON FUNCTION public.merces_commit_records(uuid, bigint, jsonb) FROM %I', role_name);
        END IF;
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        GRANT USAGE ON SCHEMA public TO service_role;
        GRANT EXECUTE ON FUNCTION public.merces_resolve_account(text, text, text) TO service_role;
        GRANT EXECUTE ON FUNCTION public.merces_commit_records(uuid, bigint, jsonb) TO service_role;
    END IF;
END $$;
NOTIFY pgrst, 'reload schema';
