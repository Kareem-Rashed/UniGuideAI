-- UniGuide AI — operations roles and the LLM spend ledger (C-05, C-13, C-14, C-02).
--   audit_reader  verifier CLI + admin audit viewer: SELECT on D5, nothing else
--   spend_ledger  4.2 model loop: append-only LLM usage rows; the ceiling is checked against them
--   mail_reader   mail-mcp: reads ONE student's email (the capability holder) to address a template
-- Roles are NOLOGIN here; 007_login_ops.sh gives them LOGIN from the environment.

BEGIN;
SET search_path = app, public;

DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['audit_reader','spend_ledger','mail_reader'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN NOINHERIT', r);
        END IF;
    END LOOP;
END $$;
GRANT USAGE ON SCHEMA app TO audit_reader, spend_ledger, mail_reader;

-- ---------------------------------------------------------------- audit_reader (C-05)
GRANT SELECT ON audit_log TO audit_reader;
GRANT EXECUTE ON FUNCTION audit_payload(bigint, timestamptz, text, text, uuid, text, text, jsonb, text, text, text)
    TO audit_reader;

-- ---------------------------------------------------------------- LLM spend ledger (C-14, T-08, invariant 13)
-- Every model call appends one row before its result is used. The wrapper refuses a call when
-- the sum for the active key bucket reaches LLM_SPEND_CEILING_USD (fail closed). Append-only, so a
-- bug or compromise in the backend cannot hide spend by rewriting history.
CREATE TABLE llm_usage (
    id                 bigserial PRIMARY KEY,
    ts                 timestamptz NOT NULL DEFAULT now(),
    bucket             text NOT NULL CHECK (bucket IN ('dev','verify','demo','e2e','eval')),
    model              text NOT NULL CHECK (length(model) <= 100),
    user_id            text NOT NULL CHECK (length(user_id) <= 32),
    agent_session      uuid,
    prompt_tokens      integer NOT NULL CHECK (prompt_tokens >= 0),
    completion_tokens  integer NOT NULL CHECK (completion_tokens >= 0),
    cost_usd           numeric(12,6) NOT NULL CHECK (cost_usd >= 0)
);
CREATE INDEX llm_usage_bucket ON llm_usage (bucket);
CREATE INDEX llm_usage_user_day ON llm_usage (user_id, ts);

CREATE FUNCTION llm_usage_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'E_LEDGER_IMMUTABLE' USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER llm_usage_no_update BEFORE UPDATE OR DELETE ON llm_usage FOR EACH ROW EXECUTE FUNCTION llm_usage_immutable();
CREATE TRIGGER llm_usage_no_truncate BEFORE TRUNCATE ON llm_usage FOR EACH STATEMENT EXECUTE FUNCTION llm_usage_immutable();

GRANT SELECT, INSERT ON llm_usage TO spend_ledger;
GRANT USAGE ON SEQUENCE llm_usage_id_seq TO spend_ledger;

-- ---------------------------------------------------------------- mail_reader (C-13, T-10)
-- Only the email column, only for the student named in the verified HMAC capability.
GRANT SELECT (student_id, email) ON students TO mail_reader;
GRANT EXECUTE ON FUNCTION current_student() TO mail_reader;
CREATE POLICY mail_recipient ON students FOR SELECT TO mail_reader USING (student_id = app.current_student());

COMMIT;
