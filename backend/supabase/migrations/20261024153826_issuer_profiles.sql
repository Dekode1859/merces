-- Private application schema: no Supabase Data API grants or public tables.
CREATE SCHEMA invoicing;
REVOKE ALL ON SCHEMA invoicing FROM PUBLIC;

CREATE TABLE invoicing.accounts (
    id uuid PRIMARY KEY,
    identity_issuer text NOT NULL,
    identity_subject text NOT NULL,
    UNIQUE (identity_issuer, identity_subject)
);

CREATE TABLE invoicing.issuer_profiles (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL UNIQUE REFERENCES invoicing.accounts(id),
    data jsonb NOT NULL CHECK (jsonb_typeof(data) = 'object'),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
