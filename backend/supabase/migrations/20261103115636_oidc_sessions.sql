CREATE TABLE public.oidc_login_requests (
    state_hash text PRIMARY KEY CHECK (length(state_hash)=64),
    browser_hash text NOT NULL CHECK (length(browser_hash)=64),
    nonce text NOT NULL,
    code_verifier text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (clock_timestamp()+interval '10 minutes')
);
CREATE INDEX oidc_login_expiry_idx ON public.oidc_login_requests(expires_at);
CREATE TABLE public.auth_sessions (
    session_hash text PRIMARY KEY CHECK (length(session_hash)=64),
    account_id uuid NOT NULL REFERENCES public.accounts(id),
    csrf_token text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    CHECK (expires_at > created_at AND expires_at <= created_at+interval '24 hours')
);
CREATE INDEX auth_sessions_account_idx ON public.auth_sessions(account_id);
CREATE INDEX auth_sessions_expiry_idx ON public.auth_sessions(expires_at);
ALTER TABLE public.accounts DROP CONSTRAINT accounts_status_check;
ALTER TABLE public.accounts ADD CONSTRAINT accounts_status_check CHECK (status IN ('active','disabled'));
ALTER TABLE public.oidc_login_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.auth_sessions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.oidc_login_requests, public.auth_sessions FROM PUBLIC;

CREATE FUNCTION public.merces_auth_begin(p_state text,p_browser text,p_nonce text,p_verifier text)
RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
BEGIN
    DELETE FROM public.oidc_login_requests WHERE expires_at<=clock_timestamp();
    INSERT INTO public.oidc_login_requests(state_hash,browser_hash,nonce,code_verifier)
        VALUES(p_state,p_browser,p_nonce,p_verifier);
    RETURN true;
END $$;
CREATE FUNCTION public.merces_auth_consume(p_state text,p_browser text)
RETURNS jsonb LANGUAGE sql SECURITY INVOKER SET search_path='' AS $$
    WITH consumed AS (
        DELETE FROM public.oidc_login_requests
        WHERE state_hash=p_state AND browser_hash=p_browser AND expires_at>clock_timestamp()
        RETURNING nonce,code_verifier
    ) SELECT to_jsonb(consumed) FROM consumed;
$$;
CREATE FUNCTION public.merces_auth_create_session(p_hash text,p_account uuid,p_csrf text,p_expires timestamptz,p_previous text)
RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
BEGIN
    IF NOT EXISTS(SELECT 1 FROM public.accounts WHERE id=p_account AND status='active') THEN
        RAISE EXCEPTION 'ACCOUNT_DISABLED';
    END IF;
    UPDATE public.auth_sessions SET revoked_at=clock_timestamp() WHERE session_hash=p_previous AND revoked_at IS NULL;
    DELETE FROM public.auth_sessions WHERE expires_at<=clock_timestamp();
    INSERT INTO public.auth_sessions(session_hash,account_id,csrf_token,expires_at)
        VALUES(p_hash,p_account,p_csrf,p_expires);
    RETURN true;
END $$;
CREATE FUNCTION public.merces_auth_session(p_hash text)
RETURNS jsonb LANGUAGE sql STABLE SECURITY INVOKER SET search_path='' AS $$
    SELECT jsonb_build_object('account_id',s.account_id,'csrf_token',s.csrf_token,'expires_at',s.expires_at)
    FROM public.auth_sessions s JOIN public.accounts a ON a.id=s.account_id
    WHERE s.session_hash=p_hash AND s.revoked_at IS NULL AND s.expires_at>now() AND a.status='active';
$$;
CREATE FUNCTION public.merces_auth_revoke(p_hash text,p_all boolean)
RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE owner uuid;
BEGIN
    SELECT account_id INTO owner FROM public.auth_sessions
        WHERE session_hash=p_hash AND revoked_at IS NULL AND expires_at>clock_timestamp();
    UPDATE public.auth_sessions SET revoked_at=clock_timestamp()
        WHERE revoked_at IS NULL AND (session_hash=p_hash OR (p_all AND account_id=owner));
    RETURN true;
END $$;
REVOKE ALL ON FUNCTION public.merces_auth_begin(text,text,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.merces_auth_consume(text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.merces_auth_create_session(text,uuid,text,timestamptz,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.merces_auth_session(text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.merces_auth_revoke(text,boolean) FROM PUBLIC;
DO $$
DECLARE role_name text; f record;
BEGIN
    FOREACH role_name IN ARRAY ARRAY['anon','authenticated'] LOOP
        IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=role_name) THEN
            EXECUTE format('REVOKE ALL ON public.oidc_login_requests, public.auth_sessions FROM %I',role_name);
            FOR f IN SELECT oid::regprocedure AS signature FROM pg_proc
                WHERE pronamespace='public'::regnamespace AND proname IN
                ('merces_auth_begin','merces_auth_consume','merces_auth_create_session','merces_auth_session','merces_auth_revoke') LOOP
                EXECUTE format('REVOKE ALL ON FUNCTION %s FROM %I',f.signature,role_name);
            END LOOP;
        END IF;
    END LOOP;
    IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='service_role') THEN
        GRANT SELECT,INSERT,UPDATE,DELETE ON public.oidc_login_requests,public.auth_sessions TO service_role;
        GRANT EXECUTE ON FUNCTION public.merces_auth_begin(text,text,text,text) TO service_role;
        GRANT EXECUTE ON FUNCTION public.merces_auth_consume(text,text) TO service_role;
        GRANT EXECUTE ON FUNCTION public.merces_auth_create_session(text,uuid,text,timestamptz,text) TO service_role;
        GRANT EXECUTE ON FUNCTION public.merces_auth_session(text) TO service_role;
        GRANT EXECUTE ON FUNCTION public.merces_auth_revoke(text,boolean) TO service_role;
    END IF;
END $$;
NOTIFY pgrst,'reload schema';
