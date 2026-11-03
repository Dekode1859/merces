-- One permanent ownership key on every user-data table. Parent composite keys
-- prevent cross-account references even if a caller supplies a foreign parent ID.
ALTER TABLE public.tax_profiles ADD COLUMN account_id uuid;
UPDATE public.tax_profiles t SET account_id=p.account_id FROM public.issuer_profiles p WHERE p.id=t.issuer_profile_id;
ALTER TABLE public.draft_invoice_line_items ADD COLUMN account_id uuid;
UPDATE public.draft_invoice_line_items l SET account_id=d.account_id FROM public.draft_invoices d WHERE d.id=l.draft_invoice_id;
ALTER TABLE public.invoice_line_items ADD COLUMN account_id uuid;
UPDATE public.invoice_line_items l SET account_id=i.account_id FROM public.invoices i WHERE i.id=l.invoice_id;
ALTER TABLE public.invoice_sequences ADD COLUMN account_id uuid;
UPDATE public.invoice_sequences s SET account_id=p.account_id FROM public.issuer_profiles p WHERE p.id=s.issuer_profile_id;
ALTER TABLE public.draft_invoices ADD UNIQUE (account_id, id);
ALTER TABLE public.invoices ADD UNIQUE (account_id, id);
ALTER TABLE public.tax_profiles ALTER COLUMN account_id SET NOT NULL,
    ADD FOREIGN KEY (account_id) REFERENCES public.accounts(id),
    ADD FOREIGN KEY (account_id, issuer_profile_id) REFERENCES public.issuer_profiles(account_id,id);
ALTER TABLE public.draft_invoice_line_items ALTER COLUMN account_id SET NOT NULL,
    ADD FOREIGN KEY (account_id) REFERENCES public.accounts(id),
    ADD FOREIGN KEY (account_id, draft_invoice_id) REFERENCES public.draft_invoices(account_id,id) ON DELETE CASCADE;
ALTER TABLE public.invoice_line_items ALTER COLUMN account_id SET NOT NULL,
    ADD FOREIGN KEY (account_id) REFERENCES public.accounts(id),
    ADD FOREIGN KEY (account_id, invoice_id) REFERENCES public.invoices(account_id,id);
ALTER TABLE public.invoice_sequences ALTER COLUMN account_id SET NOT NULL,
    ADD FOREIGN KEY (account_id) REFERENCES public.accounts(id),
    ADD FOREIGN KEY (account_id, issuer_profile_id) REFERENCES public.issuer_profiles(account_id,id);
CREATE INDEX tax_profiles_account_idx ON public.tax_profiles(account_id);
CREATE INDEX draft_lines_account_parent_idx ON public.draft_invoice_line_items(account_id,draft_invoice_id);
CREATE INDEX invoice_lines_account_parent_idx ON public.invoice_line_items(account_id,invoice_id);
CREATE INDEX invoice_sequences_account_idx ON public.invoice_sequences(account_id);

-- Never silently relabel issued foreign-currency records as INR.
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM public.invoices WHERE currency <> 'INR') THEN
        RAISE EXCEPTION 'Non-INR invoices require explicit resolution before INR-only migration';
    END IF;
END $$;
ALTER TABLE public.invoices DROP COLUMN currency;
UPDATE public.settings_profiles SET data=data-'currency';
UPDATE public.draft_invoices SET data=data-'currency';
UPDATE public.invoices SET data=data-'currency';
UPDATE public.idempotency_keys SET response=response #- '{invoice,currency}';

-- Email changes refresh metadata while the verified issuer/subject mapping stays
-- stable. No UUID assumption for production OIDC subjects; no email-based linking.
CREATE OR REPLACE FUNCTION public.merces_resolve_account(p_issuer text, p_subject text, p_email text)
RETURNS uuid LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE account uuid;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(p_issuer || ':' || p_subject, 0));
    SELECT id INTO account FROM public.accounts
        WHERE identity_issuer=p_issuer AND identity_subject=p_subject FOR UPDATE;
    IF account IS NULL THEN
        account := CASE WHEN p_issuer='urn:merces:development' THEN p_subject::uuid ELSE gen_random_uuid() END;
        INSERT INTO public.accounts(id,identity_issuer,identity_subject,email) VALUES(account,p_issuer,p_subject,p_email);
        INSERT INTO public.settings_profiles(id,account_id) VALUES(gen_random_uuid(),account);
    ELSE
        UPDATE public.accounts SET email=p_email, updated_at=clock_timestamp(), data_revision=data_revision+1
            WHERE id=account AND email IS DISTINCT FROM p_email;
    END IF;
    RETURN account;
END $$;

CREATE OR REPLACE FUNCTION public.merces_commit_records(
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
                INSERT INTO public.tax_profiles (id, issuer_profile_id, data, created_at, updated_at, account_id)
                    VALUES ((v->>'id')::uuid, issuer, v->'data',
                        (v->>'created_at')::timestamptz, (v->>'updated_at')::timestamptz, p_account)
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
                    INSERT INTO public.draft_invoice_line_items (id, draft_invoice_id, position, data, account_id)
                        VALUES ((line->>'id')::uuid, identifier, (line->>'position')::integer,
                            line - ARRAY['id','position'], p_account);
                END LOOP;
            WHEN 'sequence' THEN
                issuer := (v->>'issuer_profile_id')::uuid;
                IF NOT EXISTS (SELECT 1 FROM public.issuer_profiles
                    WHERE account_id = p_account AND id = issuer) THEN
                    RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND';
                END IF;
                INSERT INTO public.invoice_sequences (issuer_profile_id, financial_year, last_number, account_id)
                    VALUES (issuer, v->>'financial_year', (v->>'number')::bigint, p_account)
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
                            issue_date, grand_total, data, payment_status, paid_date)
                        VALUES (identifier, p_account, (v->>'issuer_profile_id')::uuid,
                            (v->>'client_id')::uuid, v->>'financial_year', (v->>'invoice_number')::bigint,
                            (v->>'issue_date')::date, (v->>'grand_total')::numeric,
                            v - ARRAY['line_items','payment_status','paid_date'],
                            v->>'payment_status', (v->>'paid_date')::date);
                    FOR line IN SELECT value FROM jsonb_array_elements(v->'line_items') LOOP
                        INSERT INTO public.invoice_line_items (id, invoice_id, position, data, account_id)
                            VALUES ((line->>'id')::uuid, identifier, (line->>'position')::integer, line, p_account);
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

NOTIFY pgrst, 'reload schema';
