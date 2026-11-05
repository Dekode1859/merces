-- Initialize the configured application schema. No data transfer or legacy schema moves.

CREATE TABLE {{schema}}.accounts (
    id uuid NOT NULL,
    identity_issuer text NOT NULL,
    identity_subject text NOT NULL,
    email text,
    display_name text DEFAULT ''::text NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    data_revision bigint DEFAULT 0 NOT NULL,
    CONSTRAINT accounts_status_check CHECK ((status = ANY (ARRAY['active'::text, 'disabled'::text])))
);

CREATE TABLE {{schema}}.assets (
    id uuid NOT NULL,
    account_id uuid NOT NULL,
    purpose text NOT NULL,
    content_type text NOT NULL,
    content bytea NOT NULL,
    width integer NOT NULL,
    height integer NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT assets_content_check CHECK ((octet_length(content) <= 5242880)),
    CONSTRAINT assets_content_type_check CHECK ((content_type = ANY (ARRAY['image/png'::text, 'image/jpeg'::text]))),
    CONSTRAINT assets_height_check CHECK (((height >= 1) AND (height <= 4096))),
    CONSTRAINT assets_purpose_check CHECK ((purpose = ANY (ARRAY['logo'::text, 'signature'::text]))),
    CONSTRAINT assets_width_check CHECK (((width >= 1) AND (width <= 4096)))
);

CREATE TABLE {{schema}}.auth_sessions (
    session_hash text NOT NULL,
    account_id uuid NOT NULL,
    csrf_token text NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    CONSTRAINT auth_sessions_check CHECK (((expires_at > created_at) AND (expires_at <= (created_at + '24:00:00'::interval)))),
    CONSTRAINT auth_sessions_session_hash_check CHECK ((length(session_hash) = 64))
);

CREATE TABLE {{schema}}.clients (
    id uuid NOT NULL,
    account_id uuid NOT NULL,
    data jsonb NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    archived_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT clients_status_check CHECK ((status = ANY (ARRAY['active'::text, 'archived'::text])))
);

CREATE TABLE {{schema}}.draft_invoice_line_items (
    id uuid NOT NULL,
    draft_invoice_id uuid NOT NULL,
    "position" integer NOT NULL,
    data jsonb NOT NULL,
    account_id uuid NOT NULL,
    CONSTRAINT draft_invoice_line_items_position_check CHECK (("position" > 0))
);

CREATE TABLE {{schema}}.draft_invoices (
    id uuid NOT NULL,
    account_id uuid NOT NULL,
    issuer_profile_id uuid,
    client_id uuid,
    data jsonb NOT NULL,
    revision integer DEFAULT 1 NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT draft_invoices_revision_check CHECK ((revision > 0)),
    CONSTRAINT draft_invoices_status_check CHECK ((status = ANY (ARRAY['draft'::text, 'finalized'::text])))
);

CREATE TABLE {{schema}}.idempotency_keys (
    account_id uuid NOT NULL,
    key text NOT NULL,
    fingerprint text NOT NULL,
    response jsonb NOT NULL
);

CREATE TABLE {{schema}}.invoice_line_items (
    id uuid NOT NULL,
    invoice_id uuid NOT NULL,
    "position" integer NOT NULL,
    data jsonb NOT NULL,
    account_id uuid NOT NULL,
    CONSTRAINT invoice_line_items_position_check CHECK (("position" > 0))
);

CREATE TABLE {{schema}}.invoice_sequences (
    issuer_profile_id uuid NOT NULL,
    financial_year text NOT NULL,
    last_number bigint NOT NULL,
    account_id uuid NOT NULL,
    CONSTRAINT invoice_sequences_last_number_check CHECK ((last_number > 0))
);

CREATE TABLE {{schema}}.invoices (
    id uuid NOT NULL,
    account_id uuid NOT NULL,
    issuer_profile_id uuid NOT NULL,
    client_id uuid NOT NULL,
    financial_year text NOT NULL,
    invoice_number bigint NOT NULL,
    issue_date date NOT NULL,
    grand_total numeric(32,2) NOT NULL,
    data jsonb NOT NULL,
    payment_status text DEFAULT 'unpaid'::text NOT NULL,
    paid_date date,
    CONSTRAINT invoices_check CHECK (((payment_status = 'paid'::text) = (paid_date IS NOT NULL))),
    CONSTRAINT invoices_grand_total_check CHECK ((grand_total >= (0)::numeric)),
    CONSTRAINT invoices_invoice_number_check CHECK ((invoice_number > 0)),
    CONSTRAINT invoices_payment_status_check CHECK ((payment_status = ANY (ARRAY['paid'::text, 'unpaid'::text])))
);

CREATE TABLE {{schema}}.issuer_profiles (
    id uuid NOT NULL,
    account_id uuid NOT NULL,
    data jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT issuer_profiles_data_check CHECK ((jsonb_typeof(data) = 'object'::text))
);

CREATE TABLE {{schema}}.oidc_login_requests (
    state_hash text NOT NULL,
    browser_hash text NOT NULL,
    nonce text NOT NULL,
    code_verifier text NOT NULL,
    expires_at timestamp with time zone DEFAULT (clock_timestamp() + '00:10:00'::interval) NOT NULL,
    CONSTRAINT oidc_login_requests_browser_hash_check CHECK ((length(browser_hash) = 64)),
    CONSTRAINT oidc_login_requests_state_hash_check CHECK ((length(state_hash) = 64))
);

CREATE TABLE {{schema}}.settings_profiles (
    id uuid NOT NULL,
    account_id uuid NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);

CREATE TABLE {{schema}}.tax_profiles (
    id uuid NOT NULL,
    issuer_profile_id uuid NOT NULL,
    data jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    account_id uuid NOT NULL
);

ALTER TABLE ONLY {{schema}}.accounts
    ADD CONSTRAINT accounts_identity_issuer_identity_subject_key UNIQUE (identity_issuer, identity_subject);

ALTER TABLE ONLY {{schema}}.accounts
    ADD CONSTRAINT accounts_pkey PRIMARY KEY (id);

ALTER TABLE ONLY {{schema}}.assets
    ADD CONSTRAINT assets_pkey PRIMARY KEY (id);

ALTER TABLE ONLY {{schema}}.auth_sessions
    ADD CONSTRAINT auth_sessions_pkey PRIMARY KEY (session_hash);

ALTER TABLE ONLY {{schema}}.clients
    ADD CONSTRAINT clients_account_id_id_key UNIQUE (account_id, id);

ALTER TABLE ONLY {{schema}}.clients
    ADD CONSTRAINT clients_pkey PRIMARY KEY (id);

ALTER TABLE ONLY {{schema}}.draft_invoice_line_items
    ADD CONSTRAINT draft_invoice_line_items_draft_invoice_id_position_key UNIQUE (draft_invoice_id, "position");

ALTER TABLE ONLY {{schema}}.draft_invoice_line_items
    ADD CONSTRAINT draft_invoice_line_items_pkey PRIMARY KEY (id);

ALTER TABLE ONLY {{schema}}.draft_invoices
    ADD CONSTRAINT draft_invoices_account_id_id_key UNIQUE (account_id, id);

ALTER TABLE ONLY {{schema}}.draft_invoices
    ADD CONSTRAINT draft_invoices_pkey PRIMARY KEY (id);

ALTER TABLE ONLY {{schema}}.idempotency_keys
    ADD CONSTRAINT idempotency_keys_pkey PRIMARY KEY (account_id, key);

ALTER TABLE ONLY {{schema}}.invoice_line_items
    ADD CONSTRAINT invoice_line_items_invoice_id_position_key UNIQUE (invoice_id, "position");

ALTER TABLE ONLY {{schema}}.invoice_line_items
    ADD CONSTRAINT invoice_line_items_pkey PRIMARY KEY (id);

ALTER TABLE ONLY {{schema}}.invoice_sequences
    ADD CONSTRAINT invoice_sequences_pkey PRIMARY KEY (issuer_profile_id, financial_year);

ALTER TABLE ONLY {{schema}}.invoices
    ADD CONSTRAINT invoices_account_id_id_key UNIQUE (account_id, id);

ALTER TABLE ONLY {{schema}}.invoices
    ADD CONSTRAINT invoices_issuer_profile_id_financial_year_invoice_number_key UNIQUE (issuer_profile_id, financial_year, invoice_number);

ALTER TABLE ONLY {{schema}}.invoices
    ADD CONSTRAINT invoices_pkey PRIMARY KEY (id);

ALTER TABLE ONLY {{schema}}.issuer_profiles
    ADD CONSTRAINT issuer_profiles_account_id_id_key UNIQUE (account_id, id);

ALTER TABLE ONLY {{schema}}.issuer_profiles
    ADD CONSTRAINT issuer_profiles_account_id_key UNIQUE (account_id);

ALTER TABLE ONLY {{schema}}.issuer_profiles
    ADD CONSTRAINT issuer_profiles_pkey PRIMARY KEY (id);

ALTER TABLE ONLY {{schema}}.oidc_login_requests
    ADD CONSTRAINT oidc_login_requests_pkey PRIMARY KEY (state_hash);

ALTER TABLE ONLY {{schema}}.settings_profiles
    ADD CONSTRAINT settings_profiles_account_id_key UNIQUE (account_id);

ALTER TABLE ONLY {{schema}}.settings_profiles
    ADD CONSTRAINT settings_profiles_pkey PRIMARY KEY (id);

ALTER TABLE ONLY {{schema}}.tax_profiles
    ADD CONSTRAINT tax_profiles_issuer_profile_id_key UNIQUE (issuer_profile_id);

ALTER TABLE ONLY {{schema}}.tax_profiles
    ADD CONSTRAINT tax_profiles_pkey PRIMARY KEY (id);

CREATE INDEX assets_account_idx ON {{schema}}.assets USING btree (account_id);

CREATE INDEX auth_sessions_account_idx ON {{schema}}.auth_sessions USING btree (account_id);

CREATE INDEX auth_sessions_expiry_idx ON {{schema}}.auth_sessions USING btree (expires_at);

CREATE INDEX clients_account_status_idx ON {{schema}}.clients USING btree (account_id, status);

CREATE INDEX draft_lines_account_parent_idx ON {{schema}}.draft_invoice_line_items USING btree (account_id, draft_invoice_id);

CREATE INDEX drafts_account_status_idx ON {{schema}}.draft_invoices USING btree (account_id, status, updated_at);

CREATE INDEX invoice_lines_account_parent_idx ON {{schema}}.invoice_line_items USING btree (account_id, invoice_id);

CREATE INDEX invoice_sequences_account_idx ON {{schema}}.invoice_sequences USING btree (account_id);

CREATE INDEX invoices_account_client_idx ON {{schema}}.invoices USING btree (account_id, client_id);

CREATE INDEX invoices_account_date_idx ON {{schema}}.invoices USING btree (account_id, issue_date DESC);

CREATE INDEX oidc_login_expiry_idx ON {{schema}}.oidc_login_requests USING btree (expires_at);

CREATE INDEX tax_profiles_account_idx ON {{schema}}.tax_profiles USING btree (account_id);

ALTER TABLE ONLY {{schema}}.assets
    ADD CONSTRAINT assets_account_id_fkey FOREIGN KEY (account_id) REFERENCES {{schema}}.accounts(id);

ALTER TABLE ONLY {{schema}}.auth_sessions
    ADD CONSTRAINT auth_sessions_account_id_fkey FOREIGN KEY (account_id) REFERENCES {{schema}}.accounts(id);

ALTER TABLE ONLY {{schema}}.clients
    ADD CONSTRAINT clients_account_id_fkey FOREIGN KEY (account_id) REFERENCES {{schema}}.accounts(id);

ALTER TABLE ONLY {{schema}}.draft_invoice_line_items
    ADD CONSTRAINT draft_invoice_line_items_account_id_draft_invoice_id_fkey FOREIGN KEY (account_id, draft_invoice_id) REFERENCES {{schema}}.draft_invoices(account_id, id) ON DELETE CASCADE;

ALTER TABLE ONLY {{schema}}.draft_invoice_line_items
    ADD CONSTRAINT draft_invoice_line_items_account_id_fkey FOREIGN KEY (account_id) REFERENCES {{schema}}.accounts(id);

ALTER TABLE ONLY {{schema}}.draft_invoice_line_items
    ADD CONSTRAINT draft_invoice_line_items_draft_invoice_id_fkey FOREIGN KEY (draft_invoice_id) REFERENCES {{schema}}.draft_invoices(id) ON DELETE CASCADE;

ALTER TABLE ONLY {{schema}}.draft_invoices
    ADD CONSTRAINT draft_invoices_account_id_fkey FOREIGN KEY (account_id) REFERENCES {{schema}}.accounts(id);

ALTER TABLE ONLY {{schema}}.draft_invoices
    ADD CONSTRAINT draft_invoices_client_id_fkey FOREIGN KEY (client_id) REFERENCES {{schema}}.clients(id) ON DELETE SET NULL;

ALTER TABLE ONLY {{schema}}.draft_invoices
    ADD CONSTRAINT draft_invoices_issuer_profile_id_fkey FOREIGN KEY (issuer_profile_id) REFERENCES {{schema}}.issuer_profiles(id);

ALTER TABLE ONLY {{schema}}.draft_invoices
    ADD CONSTRAINT draft_owned_client FOREIGN KEY (account_id, client_id) REFERENCES {{schema}}.clients(account_id, id);

ALTER TABLE ONLY {{schema}}.draft_invoices
    ADD CONSTRAINT draft_owned_issuer FOREIGN KEY (account_id, issuer_profile_id) REFERENCES {{schema}}.issuer_profiles(account_id, id);

ALTER TABLE ONLY {{schema}}.idempotency_keys
    ADD CONSTRAINT idempotency_keys_account_id_fkey FOREIGN KEY (account_id) REFERENCES {{schema}}.accounts(id);

ALTER TABLE ONLY {{schema}}.invoice_line_items
    ADD CONSTRAINT invoice_line_items_account_id_fkey FOREIGN KEY (account_id) REFERENCES {{schema}}.accounts(id);

ALTER TABLE ONLY {{schema}}.invoice_line_items
    ADD CONSTRAINT invoice_line_items_account_id_invoice_id_fkey FOREIGN KEY (account_id, invoice_id) REFERENCES {{schema}}.invoices(account_id, id);

ALTER TABLE ONLY {{schema}}.invoice_line_items
    ADD CONSTRAINT invoice_line_items_invoice_id_fkey FOREIGN KEY (invoice_id) REFERENCES {{schema}}.invoices(id);

ALTER TABLE ONLY {{schema}}.invoice_sequences
    ADD CONSTRAINT invoice_sequences_account_id_fkey FOREIGN KEY (account_id) REFERENCES {{schema}}.accounts(id);

ALTER TABLE ONLY {{schema}}.invoice_sequences
    ADD CONSTRAINT invoice_sequences_account_id_issuer_profile_id_fkey FOREIGN KEY (account_id, issuer_profile_id) REFERENCES {{schema}}.issuer_profiles(account_id, id);

ALTER TABLE ONLY {{schema}}.invoice_sequences
    ADD CONSTRAINT invoice_sequences_issuer_profile_id_fkey FOREIGN KEY (issuer_profile_id) REFERENCES {{schema}}.issuer_profiles(id);

ALTER TABLE ONLY {{schema}}.invoices
    ADD CONSTRAINT invoices_account_id_client_id_fkey FOREIGN KEY (account_id, client_id) REFERENCES {{schema}}.clients(account_id, id);

ALTER TABLE ONLY {{schema}}.invoices
    ADD CONSTRAINT invoices_account_id_fkey FOREIGN KEY (account_id) REFERENCES {{schema}}.accounts(id);

ALTER TABLE ONLY {{schema}}.invoices
    ADD CONSTRAINT invoices_account_id_issuer_profile_id_fkey FOREIGN KEY (account_id, issuer_profile_id) REFERENCES {{schema}}.issuer_profiles(account_id, id);

ALTER TABLE ONLY {{schema}}.issuer_profiles
    ADD CONSTRAINT issuer_profiles_account_id_fkey FOREIGN KEY (account_id) REFERENCES {{schema}}.accounts(id);

ALTER TABLE ONLY {{schema}}.settings_profiles
    ADD CONSTRAINT settings_profiles_account_id_fkey FOREIGN KEY (account_id) REFERENCES {{schema}}.accounts(id);

ALTER TABLE ONLY {{schema}}.tax_profiles
    ADD CONSTRAINT tax_profiles_account_id_fkey FOREIGN KEY (account_id) REFERENCES {{schema}}.accounts(id);

ALTER TABLE ONLY {{schema}}.tax_profiles
    ADD CONSTRAINT tax_profiles_account_id_issuer_profile_id_fkey FOREIGN KEY (account_id, issuer_profile_id) REFERENCES {{schema}}.issuer_profiles(account_id, id);

ALTER TABLE ONLY {{schema}}.tax_profiles
    ADD CONSTRAINT tax_profiles_issuer_profile_id_fkey FOREIGN KEY (issuer_profile_id) REFERENCES {{schema}}.issuer_profiles(id);

ALTER TABLE {{schema}}.accounts ENABLE ROW LEVEL SECURITY;

ALTER TABLE {{schema}}.assets ENABLE ROW LEVEL SECURITY;

ALTER TABLE {{schema}}.auth_sessions ENABLE ROW LEVEL SECURITY;

ALTER TABLE {{schema}}.clients ENABLE ROW LEVEL SECURITY;

ALTER TABLE {{schema}}.draft_invoice_line_items ENABLE ROW LEVEL SECURITY;

ALTER TABLE {{schema}}.draft_invoices ENABLE ROW LEVEL SECURITY;

ALTER TABLE {{schema}}.idempotency_keys ENABLE ROW LEVEL SECURITY;

ALTER TABLE {{schema}}.invoice_line_items ENABLE ROW LEVEL SECURITY;

ALTER TABLE {{schema}}.invoice_sequences ENABLE ROW LEVEL SECURITY;

ALTER TABLE {{schema}}.invoices ENABLE ROW LEVEL SECURITY;

ALTER TABLE {{schema}}.issuer_profiles ENABLE ROW LEVEL SECURITY;

ALTER TABLE {{schema}}.oidc_login_requests ENABLE ROW LEVEL SECURITY;

ALTER TABLE {{schema}}.settings_profiles ENABLE ROW LEVEL SECURITY;

ALTER TABLE {{schema}}.tax_profiles ENABLE ROW LEVEL SECURITY;

CREATE FUNCTION {{schema}}.merces_auth_begin(p_state text, p_browser text, p_nonce text, p_verifier text) RETURNS boolean
    LANGUAGE plpgsql SECURITY INVOKER
    SET search_path TO ''
    AS $$
BEGIN
    DELETE FROM {{schema}}.oidc_login_requests WHERE expires_at<=clock_timestamp();
    INSERT INTO {{schema}}.oidc_login_requests(state_hash,browser_hash,nonce,code_verifier)
        VALUES(p_state,p_browser,p_nonce,p_verifier);
    RETURN true;
END $$;

CREATE FUNCTION {{schema}}.merces_auth_consume(p_state text, p_browser text) RETURNS jsonb
    LANGUAGE sql SECURITY INVOKER
    SET search_path TO ''
    AS $$
    WITH consumed AS (
        DELETE FROM {{schema}}.oidc_login_requests
        WHERE state_hash=p_state AND browser_hash=p_browser AND expires_at>clock_timestamp()
        RETURNING nonce,code_verifier
    ) SELECT to_jsonb(consumed) FROM consumed;
$$;

CREATE FUNCTION {{schema}}.merces_auth_create_session(p_hash text, p_account uuid, p_csrf text, p_expires timestamp with time zone, p_previous text) RETURNS boolean
    LANGUAGE plpgsql SECURITY INVOKER
    SET search_path TO ''
    AS $$
BEGIN
    IF NOT EXISTS(SELECT 1 FROM {{schema}}.accounts WHERE id=p_account AND status='active') THEN
        RAISE EXCEPTION 'ACCOUNT_DISABLED';
    END IF;
    UPDATE {{schema}}.auth_sessions SET revoked_at=clock_timestamp() WHERE session_hash=p_previous AND revoked_at IS NULL;
    DELETE FROM {{schema}}.auth_sessions WHERE expires_at<=clock_timestamp();
    INSERT INTO {{schema}}.auth_sessions(session_hash,account_id,csrf_token,expires_at)
        VALUES(p_hash,p_account,p_csrf,p_expires);
    RETURN true;
END $$;

CREATE FUNCTION {{schema}}.merces_auth_revoke(p_hash text, p_all boolean) RETURNS boolean
    LANGUAGE plpgsql SECURITY INVOKER
    SET search_path TO ''
    AS $$
DECLARE owner uuid;
BEGIN
    SELECT account_id INTO owner FROM {{schema}}.auth_sessions
        WHERE session_hash=p_hash AND revoked_at IS NULL AND expires_at>clock_timestamp();
    UPDATE {{schema}}.auth_sessions SET revoked_at=clock_timestamp()
        WHERE revoked_at IS NULL AND (session_hash=p_hash OR (p_all AND account_id=owner));
    RETURN true;
END $$;

CREATE FUNCTION {{schema}}.merces_auth_session(p_hash text) RETURNS jsonb
    LANGUAGE sql SECURITY INVOKER STABLE
    SET search_path TO ''
    AS $$
    SELECT jsonb_build_object('account_id',s.account_id,'csrf_token',s.csrf_token,'expires_at',s.expires_at)
    FROM {{schema}}.auth_sessions s JOIN {{schema}}.accounts a ON a.id=s.account_id
    WHERE s.session_hash=p_hash AND s.revoked_at IS NULL AND s.expires_at>now() AND a.status='active';
$$;

CREATE FUNCTION {{schema}}.merces_commit_records(p_account uuid, p_revision bigint, p_operations jsonb) RETURNS jsonb
    LANGUAGE plpgsql SECURITY INVOKER
    SET search_path TO ''
    AS $$
DECLARE
    current_revision bigint;
    op jsonb;
    v jsonb;
    kind text;
    identifier uuid;
    issuer uuid;
    line jsonb;
    previous {{schema}}.idempotency_keys;
    remembered jsonb;
BEGIN
    SELECT data_revision INTO current_revision FROM {{schema}}.accounts
        WHERE id = p_account FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
    IF jsonb_typeof(p_operations) IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'Invalid operation list';
    END IF;
    -- Replays win even when another identical request advanced the account revision.
    FOR op IN SELECT value FROM jsonb_array_elements(p_operations) LOOP
        IF op->>'kind' = 'idempotency' AND op->>'action' = 'put' THEN
            v := op->'value';
            SELECT * INTO previous FROM {{schema}}.idempotency_keys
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
                IF EXISTS (SELECT 1 FROM {{schema}}.invoices
                    WHERE account_id = p_account AND client_id = identifier) THEN
                    RAISE EXCEPTION 'CLIENT_HAS_INVOICE_HISTORY';
                END IF;
                DELETE FROM {{schema}}.clients WHERE account_id = p_account AND id = identifier;
            WHEN 'draft' THEN
                DELETE FROM {{schema}}.draft_invoices
                    WHERE account_id = p_account AND id = identifier AND status = 'draft';
            WHEN 'asset' THEN
                IF EXISTS (SELECT 1 FROM {{schema}}.issuer_profiles WHERE account_id = p_account
                    AND (data->'branding'->>'logo_asset_id' = identifier::text
                        OR data->'branding'->>'signature_asset_id' = identifier::text))
                    OR EXISTS (SELECT 1 FROM {{schema}}.invoices WHERE account_id = p_account
                    AND (data->'issuer_snapshot'->'branding'->>'logo_asset_id' = identifier::text
                        OR data->'issuer_snapshot'->'branding'->>'signature_asset_id' = identifier::text)) THEN
                    RAISE EXCEPTION 'ASSET_IN_USE';
                END IF;
                DELETE FROM {{schema}}.assets WHERE account_id = p_account AND id = identifier;
            ELSE RAISE EXCEPTION 'Unsupported delete';
            END CASE;
            IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
        ELSIF op->>'action' = 'put' THEN
            CASE kind
            WHEN 'account' THEN
                UPDATE {{schema}}.accounts SET display_name = v->>'display_name',
                    updated_at = (v->>'updated_at')::timestamptz
                    WHERE id = p_account AND id = (v->>'id')::uuid;
                IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
            WHEN 'settings' THEN
                UPDATE {{schema}}.settings_profiles SET
                    data = v - ARRAY['id','account_id','created_at','updated_at'],
                    updated_at = (v->>'updated_at')::timestamptz
                    WHERE account_id = p_account AND id = (v->>'id')::uuid;
                IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
            WHEN 'issuer' THEN
                INSERT INTO {{schema}}.issuer_profiles (id, account_id, data, created_at, updated_at)
                    VALUES ((v->>'id')::uuid, p_account, v->'data',
                        (v->>'created_at')::timestamptz, (v->>'updated_at')::timestamptz)
                    ON CONFLICT (account_id) DO UPDATE SET data = EXCLUDED.data,
                        updated_at = EXCLUDED.updated_at;
            WHEN 'tax' THEN
                issuer := (v->>'issuer_profile_id')::uuid;
                IF NOT EXISTS (SELECT 1 FROM {{schema}}.issuer_profiles
                    WHERE account_id = p_account AND id = issuer) THEN
                    RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND';
                END IF;
                INSERT INTO {{schema}}.tax_profiles (id, issuer_profile_id, data, created_at, updated_at, account_id)
                    VALUES ((v->>'id')::uuid, issuer, v->'data',
                        (v->>'created_at')::timestamptz, (v->>'updated_at')::timestamptz, p_account)
                    ON CONFLICT (issuer_profile_id) DO UPDATE SET data = EXCLUDED.data,
                        updated_at = EXCLUDED.updated_at;
            WHEN 'client' THEN
                INSERT INTO {{schema}}.clients (id, account_id, data, status, archived_at, created_at, updated_at)
                    VALUES ((v->>'id')::uuid, p_account, v->'data', v->>'status',
                        (v->>'archived_at')::timestamptz,
                        (v->>'created_at')::timestamptz, (v->>'updated_at')::timestamptz)
                    ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data, status = EXCLUDED.status,
                        archived_at = EXCLUDED.archived_at, updated_at = EXCLUDED.updated_at
                    WHERE {{schema}}.clients.account_id = p_account;
                IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
            WHEN 'draft' THEN
                identifier := (v->>'id')::uuid;
                INSERT INTO {{schema}}.draft_invoices
                    (id, account_id, issuer_profile_id, client_id, data, revision, status, created_at, updated_at)
                    VALUES (identifier, p_account, (v->>'issuer_profile_id')::uuid,
                        (v->>'client_id')::uuid, v->'data', (v->>'revision')::integer,
                        v->>'status', (v->>'created_at')::timestamptz, (v->>'updated_at')::timestamptz)
                    ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data,
                        issuer_profile_id = EXCLUDED.issuer_profile_id, client_id = EXCLUDED.client_id,
                        revision = EXCLUDED.revision, status = EXCLUDED.status, updated_at = EXCLUDED.updated_at
                    WHERE {{schema}}.draft_invoices.account_id = p_account
                        AND {{schema}}.draft_invoices.status = 'draft';
                IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
                DELETE FROM {{schema}}.draft_invoice_line_items WHERE draft_invoice_id = identifier;
                FOR line IN SELECT value FROM jsonb_array_elements(v->'line_items') LOOP
                    INSERT INTO {{schema}}.draft_invoice_line_items (id, draft_invoice_id, position, data, account_id)
                        VALUES ((line->>'id')::uuid, identifier, (line->>'position')::integer,
                            line - ARRAY['id','position'], p_account);
                END LOOP;
            WHEN 'sequence' THEN
                issuer := (v->>'issuer_profile_id')::uuid;
                IF NOT EXISTS (SELECT 1 FROM {{schema}}.issuer_profiles
                    WHERE account_id = p_account AND id = issuer) THEN
                    RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND';
                END IF;
                INSERT INTO {{schema}}.invoice_sequences (issuer_profile_id, financial_year, last_number, account_id)
                    VALUES (issuer, v->>'financial_year', (v->>'number')::bigint, p_account)
                    ON CONFLICT (issuer_profile_id, financial_year) DO UPDATE
                        SET last_number = EXCLUDED.last_number;
            WHEN 'invoice' THEN
                identifier := (v->>'id')::uuid;
                IF EXISTS (SELECT 1 FROM {{schema}}.invoices WHERE id = identifier) THEN
                    -- Issued facts are immutable. Only payment state may change.
                    UPDATE {{schema}}.invoices SET payment_status = v->>'payment_status',
                        paid_date = (v->>'paid_date')::date
                        WHERE id = identifier AND account_id = p_account;
                    IF NOT FOUND THEN RAISE EXCEPTION 'OWNED_RECORD_NOT_FOUND'; END IF;
                ELSE
                    INSERT INTO {{schema}}.invoices
                        (id, account_id, issuer_profile_id, client_id, financial_year, invoice_number,
                            issue_date, grand_total, data, payment_status, paid_date)
                        VALUES (identifier, p_account, (v->>'issuer_profile_id')::uuid,
                            (v->>'client_id')::uuid, v->>'financial_year', (v->>'invoice_number')::bigint,
                            (v->>'issue_date')::date, (v->>'grand_total')::numeric,
                            v - ARRAY['line_items','payment_status','paid_date'],
                            v->>'payment_status', (v->>'paid_date')::date);
                    FOR line IN SELECT value FROM jsonb_array_elements(v->'line_items') LOOP
                        INSERT INTO {{schema}}.invoice_line_items (id, invoice_id, position, data, account_id)
                            VALUES ((line->>'id')::uuid, identifier, (line->>'position')::integer, line, p_account);
                    END LOOP;
                END IF;
            WHEN 'asset' THEN
                INSERT INTO {{schema}}.assets (id, account_id, purpose, content_type, content, width, height, created_at)
                    VALUES ((v->>'id')::uuid, p_account, v->>'purpose', v->>'content_type',
                        decode(v->>'content', 'base64'), (v->>'width')::integer,
                        (v->>'height')::integer, (v->>'created_at')::timestamptz);
            WHEN 'idempotency' THEN
                INSERT INTO {{schema}}.idempotency_keys (account_id, key, fingerprint, response)
                    VALUES (p_account, substr(v->>'id', length(p_account::text) + 2),
                        v->>'fingerprint', v->'response');
                remembered := v->'response';
            ELSE RAISE EXCEPTION 'Unsupported record kind';
            END CASE;
        ELSE RAISE EXCEPTION 'Unsupported operation';
        END IF;
    END LOOP;
    IF jsonb_array_length(p_operations) > 0 THEN
        UPDATE {{schema}}.accounts SET data_revision = data_revision + 1 WHERE id = p_account;
    END IF;
    RETURN remembered;
END $$;

CREATE FUNCTION {{schema}}.merces_resolve_account(p_issuer text, p_subject text, p_email text) RETURNS uuid
    LANGUAGE plpgsql SECURITY INVOKER
    SET search_path TO ''
    AS $$
DECLARE account uuid;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(p_issuer || ':' || p_subject, 0));
    SELECT id INTO account FROM {{schema}}.accounts
        WHERE identity_issuer=p_issuer AND identity_subject=p_subject FOR UPDATE;
    IF account IS NULL THEN
        account := CASE WHEN p_issuer='urn:merces:development' THEN p_subject::uuid ELSE gen_random_uuid() END;
        INSERT INTO {{schema}}.accounts(id,identity_issuer,identity_subject,email) VALUES(account,p_issuer,p_subject,p_email);
        INSERT INTO {{schema}}.settings_profiles(id,account_id) VALUES(gen_random_uuid(),account);
    ELSE
        UPDATE {{schema}}.accounts SET email=p_email, updated_at=clock_timestamp(), data_revision=data_revision+1
            WHERE id=account AND email IS DISTINCT FROM p_email;
    END IF;
    RETURN account;
END $$;

-- Browser roles cannot access application data or execute backend RPCs.
DO $$
DECLARE item record; role_name text;
BEGIN
    FOR item IN SELECT c.oid::regclass AS object FROM pg_class c
        WHERE c.relnamespace='{{schema}}'::regnamespace AND c.relkind='r'
        AND c.relname <> 'merces_schema_migrations'
    LOOP
        EXECUTE format('REVOKE ALL ON TABLE %s FROM PUBLIC', item.object);
        FOREACH role_name IN ARRAY ARRAY['anon','authenticated'] LOOP
            IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=role_name) THEN
                EXECUTE format('REVOKE ALL ON TABLE %s FROM %I', item.object, role_name);
            END IF;
        END LOOP;
        IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='service_role') THEN
            EXECUTE format('GRANT SELECT,INSERT,UPDATE,DELETE ON TABLE %s TO service_role', item.object);
        END IF;
    END LOOP;
    FOR item IN SELECT p.oid::regprocedure AS object FROM pg_proc p
        WHERE p.pronamespace='{{schema}}'::regnamespace
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', item.object);
        FOREACH role_name IN ARRAY ARRAY['anon','authenticated'] LOOP
            IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=role_name) THEN
                EXECUTE format('REVOKE ALL ON FUNCTION %s FROM %I', item.object, role_name);
            END IF;
        END LOOP;
        IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='service_role') THEN
            EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO service_role', item.object);
        END IF;
    END LOOP;
    IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='service_role') THEN
        GRANT USAGE ON SCHEMA {{schema}} TO service_role;
    END IF;
END $$;
NOTIFY pgrst, 'reload schema';
