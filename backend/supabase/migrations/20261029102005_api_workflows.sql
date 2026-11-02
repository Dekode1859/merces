ALTER TABLE invoicing.accounts
    ADD COLUMN email text,
    ADD COLUMN display_name text NOT NULL DEFAULT '',
    ADD COLUMN status text NOT NULL DEFAULT 'active' CHECK (status = 'active'),
    ADD COLUMN created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ADD COLUMN updated_at timestamptz NOT NULL DEFAULT clock_timestamp();

CREATE TABLE invoicing.settings_profiles (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL UNIQUE REFERENCES invoicing.accounts(id),
    data jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE invoicing.tax_profiles (
    id uuid PRIMARY KEY,
    issuer_profile_id uuid NOT NULL UNIQUE REFERENCES invoicing.issuer_profiles(id),
    data jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE invoicing.clients (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES invoicing.accounts(id),
    data jsonb NOT NULL,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    archived_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (account_id, id)
);
CREATE INDEX clients_account_status_idx ON invoicing.clients (account_id, status);

CREATE TABLE invoicing.draft_invoices (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES invoicing.accounts(id),
    issuer_profile_id uuid REFERENCES invoicing.issuer_profiles(id),
    client_id uuid REFERENCES invoicing.clients(id) ON DELETE SET NULL,
    data jsonb NOT NULL,
    revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'finalized')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX drafts_account_status_idx ON invoicing.draft_invoices (account_id, status, updated_at);
CREATE TABLE invoicing.draft_invoice_line_items (
    id uuid PRIMARY KEY,
    draft_invoice_id uuid NOT NULL REFERENCES invoicing.draft_invoices(id) ON DELETE CASCADE,
    position integer NOT NULL CHECK (position > 0),
    data jsonb NOT NULL,
    UNIQUE (draft_invoice_id, position)
);

ALTER TABLE invoicing.issuer_profiles ADD UNIQUE (account_id, id);
CREATE TABLE invoicing.invoice_sequences (
    issuer_profile_id uuid NOT NULL REFERENCES invoicing.issuer_profiles(id),
    financial_year text NOT NULL,
    last_number bigint NOT NULL CHECK (last_number > 0),
    PRIMARY KEY (issuer_profile_id, financial_year)
);
CREATE TABLE invoicing.invoices (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES invoicing.accounts(id),
    issuer_profile_id uuid NOT NULL,
    client_id uuid NOT NULL,
    financial_year text NOT NULL,
    invoice_number bigint NOT NULL CHECK (invoice_number > 0),
    currency text NOT NULL,
    issue_date date NOT NULL,
    grand_total numeric(32,2) NOT NULL CHECK (grand_total >= 0),
    data jsonb NOT NULL,
    payment_status text NOT NULL DEFAULT 'unpaid' CHECK (payment_status IN ('paid', 'unpaid')),
    paid_date date,
    FOREIGN KEY (account_id, issuer_profile_id) REFERENCES invoicing.issuer_profiles(account_id, id),
    FOREIGN KEY (account_id, client_id) REFERENCES invoicing.clients(account_id, id),
    CHECK ((payment_status = 'paid') = (paid_date IS NOT NULL)),
    UNIQUE (issuer_profile_id, financial_year, invoice_number)
);
CREATE INDEX invoices_account_date_idx ON invoicing.invoices (account_id, issue_date DESC);
CREATE INDEX invoices_account_client_idx ON invoicing.invoices (account_id, client_id);
CREATE TABLE invoicing.invoice_line_items (
    id uuid PRIMARY KEY,
    invoice_id uuid NOT NULL REFERENCES invoicing.invoices(id),
    position integer NOT NULL CHECK (position > 0),
    data jsonb NOT NULL,
    UNIQUE (invoice_id, position)
);
CREATE TABLE invoicing.idempotency_keys (
    account_id uuid NOT NULL REFERENCES invoicing.accounts(id),
    key text NOT NULL,
    fingerprint text NOT NULL,
    response jsonb NOT NULL,
    PRIMARY KEY (account_id, key)
);

CREATE TABLE invoicing.assets (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES invoicing.accounts(id),
    purpose text NOT NULL CHECK (purpose IN ('logo', 'signature')),
    content_type text NOT NULL CHECK (content_type IN ('image/png', 'image/jpeg')),
    content bytea NOT NULL CHECK (octet_length(content) <= 5242880),
    width integer NOT NULL CHECK (width BETWEEN 1 AND 4096),
    height integer NOT NULL CHECK (height BETWEEN 1 AND 4096),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX assets_account_idx ON invoicing.assets (account_id);
