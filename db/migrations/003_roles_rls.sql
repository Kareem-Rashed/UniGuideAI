-- UniGuide AI — database roles, least-privilege grants and row-level security (C-04, contract 1)
-- Roles are NOLOGIN here; 004_login.sh gives each one LOGIN + a password from the environment.

BEGIN;
SET search_path = app, public;

DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['ingest_writer','catalog_admin','indexer','retriever',
                             'dispatch_rw','advisor_rw','audit_append','flag_admin'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN NOINHERIT', r);
        END IF;
    END LOOP;
END $$;

REVOKE ALL ON SCHEMA app FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA app FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA app FROM PUBLIC;
GRANT USAGE ON SCHEMA app TO ingest_writer, catalog_admin, indexer, retriever,
                             dispatch_rw, advisor_rw, audit_append, flag_admin;
GRANT EXECUTE ON FUNCTION current_student() TO dispatch_rw, retriever, ingest_writer;

-- ---- ingest_writer (1 Q-LLM parser / upload path): INSERT-only on D1 (flow 03)
GRANT SELECT, INSERT ON uploads TO ingest_writer;
GRANT UPDATE (status) ON uploads TO ingest_writer;
GRANT SELECT, INSERT ON syllabi TO ingest_writer;   -- SELECT: the student's own upload list (RLS below)
GRANT SELECT ON topics TO ingest_writer;
GRANT USAGE ON SEQUENCE syllabi_syllabus_id_seq TO ingest_writer;

-- ---- catalog_admin (2 CMS): writes D2 only after a second admin approves (C-15)
GRANT SELECT, INSERT, UPDATE, DELETE ON courses, prerequisites, sections, topics TO catalog_admin;
GRANT SELECT, INSERT, UPDATE ON catalog_change_requests TO catalog_admin;
GRANT USAGE ON SEQUENCE catalog_change_requests_id_seq TO catalog_admin;

-- ---- indexer (3): read D1 + D2, write D3 (flows 04, 07, 08)
GRANT SELECT ON courses, prerequisites, syllabi, topics TO indexer;
GRANT SELECT, INSERT, DELETE ON chunks TO indexer;
GRANT USAGE ON SEQUENCE chunks_chunk_id_seq TO indexer;

-- ---- retriever (4.1 context builder): read D3 through RLS, D7 memory for the caller
GRANT SELECT ON chunks TO retriever;
GRANT SELECT, INSERT, UPDATE, DELETE ON memory TO retriever;

-- ---- dispatch_rw (5 Tool dispatch): reads caller's D4/D6 through RLS; writes ONLY via rule functions
GRANT SELECT ON students, transcript, holds, enrollments, petitions TO dispatch_rw;
GRANT SELECT ON courses, prerequisites, sections TO dispatch_rw;
GRANT SELECT ON system_flags TO dispatch_rw;
GRANT EXECUTE ON FUNCTION app_register(text), app_drop(text),
                          app_submit_petition(text, text, text) TO dispatch_rw;

-- ---- advisor_rw (7 Manage petitions): advisees' petitions; decides only via app_decide_petition
GRANT SELECT ON petitions, students, courses, syllabi, topics, advisors TO advisor_rw;
GRANT EXECUTE ON FUNCTION app_decide_petition(bigint, text, text) TO advisor_rw;

-- ---- audit_append (2, 5, 7): INSERT only on D5; no UPDATE/DELETE (also blocked by trigger)
GRANT INSERT ON audit_log TO audit_append;
GRANT USAGE ON SEQUENCE audit_log_id_seq TO audit_append;
-- The chain trigger reads the last hash as app_definer (SECURITY DEFINER below), so
-- audit_append does not need SELECT on the log.
ALTER FUNCTION audit_chain() SECURITY DEFINER SET search_path = app, public, pg_temp;

-- ---- app_definer: owns the SECURITY DEFINER functions; exactly the grants they need
GRANT USAGE ON SCHEMA app TO app_definer;
GRANT SELECT ON students, courses, prerequisites, transcript, holds, advisors TO app_definer;
GRANT SELECT, INSERT, DELETE ON enrollments TO app_definer;
GRANT SELECT, UPDATE (seats_taken, capacity) ON sections TO app_definer;
GRANT SELECT, INSERT ON petitions TO app_definer;
GRANT UPDATE (status, advisor_id, advisor_note, decided_at) ON petitions TO app_definer;
GRANT USAGE ON SEQUENCE petitions_petition_id_seq TO app_definer;
GRANT SELECT ON audit_log TO app_definer;
GRANT EXECUTE ON FUNCTION public.digest(text, text) TO app_definer;
GRANT EXECUTE ON FUNCTION current_student(), has_approved_petition(text, text, text),
                          audit_payload(bigint, timestamptz, text, text, uuid, text, text, jsonb, text, text, text)
    TO app_definer;
ALTER FUNCTION app_register(text) OWNER TO app_definer;
ALTER FUNCTION app_drop(text) OWNER TO app_definer;
ALTER FUNCTION app_submit_petition(text, text, text) OWNER TO app_definer;
ALTER FUNCTION app_decide_petition(bigint, text, text) OWNER TO app_definer;
ALTER FUNCTION audit_chain() OWNER TO app_definer;

-- ---- flag_admin (2 CMS kill-switch endpoint, flow 19)
GRANT SELECT, UPDATE ON system_flags TO flag_admin;

-- ---------------------------------------------------------------- Row-level security
-- Every student-owned table is keyed to app.current_student_id (set from the verified token).
ALTER TABLE students     ENABLE ROW LEVEL SECURITY;
ALTER TABLE transcript   ENABLE ROW LEVEL SECURITY;
ALTER TABLE holds        ENABLE ROW LEVEL SECURITY;
ALTER TABLE enrollments  ENABLE ROW LEVEL SECURITY;
ALTER TABLE petitions    ENABLE ROW LEVEL SECURITY;
ALTER TABLE uploads      ENABLE ROW LEVEL SECURITY;
ALTER TABLE syllabi      ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks       ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory       ENABLE ROW LEVEL SECURITY;

-- dispatch_rw: own rows only
CREATE POLICY own_student     ON students    FOR SELECT TO dispatch_rw USING (student_id = app.current_student());
CREATE POLICY own_transcript  ON transcript  FOR SELECT TO dispatch_rw USING (student_id = app.current_student());
CREATE POLICY own_holds       ON holds       FOR SELECT TO dispatch_rw USING (student_id = app.current_student());
CREATE POLICY own_enrollments ON enrollments FOR SELECT TO dispatch_rw USING (student_id = app.current_student());
CREATE POLICY own_petitions   ON petitions   FOR SELECT TO dispatch_rw USING (student_id = app.current_student());

-- ingest_writer: may only write rows owned by the upload's OBO subject
CREATE POLICY ingest_uploads_ins ON uploads FOR INSERT TO ingest_writer WITH CHECK (owner_student_id = app.current_student());
CREATE POLICY ingest_uploads_sel ON uploads FOR SELECT TO ingest_writer USING (owner_student_id = app.current_student());
CREATE POLICY ingest_uploads_upd ON uploads FOR UPDATE TO ingest_writer USING (owner_student_id = app.current_student());
CREATE POLICY ingest_syllabi     ON syllabi FOR INSERT TO ingest_writer WITH CHECK (owner_student_id = app.current_student());
CREATE POLICY ingest_syllabi_sel ON syllabi FOR SELECT TO ingest_writer USING (owner_student_id = app.current_student());

-- indexer: reads all syllabi to embed them; owner is copied from the D1 row, never from content
CREATE POLICY indexer_syllabi ON syllabi FOR SELECT TO indexer USING (true);
CREATE POLICY indexer_chunks  ON chunks  FOR ALL    TO indexer USING (true) WITH CHECK (true);

-- retriever: invariant 7 — catalog OR caller's own rows, enforced inside the query by RLS
CREATE POLICY retrieve_filter ON chunks FOR SELECT TO retriever
    USING (source = 'catalog' OR owner_student_id = app.current_student());
CREATE POLICY own_memory ON memory FOR ALL TO retriever
    USING (student_id = app.current_student()) WITH CHECK (student_id = app.current_student());

-- advisor_rw: assigned advisees only
CREATE POLICY advisee_students ON students FOR SELECT TO advisor_rw
    USING (advisor_id = nullif(current_setting('app.current_advisor_id', true), ''));
CREATE POLICY advisee_petitions ON petitions FOR SELECT TO advisor_rw
    USING (student_id IN (SELECT student_id FROM app.students
                           WHERE advisor_id = nullif(current_setting('app.current_advisor_id', true), '')));
CREATE POLICY advisee_syllabi ON syllabi FOR SELECT TO advisor_rw
    USING (owner_student_id IN (SELECT student_id FROM app.students
                                 WHERE advisor_id = nullif(current_setting('app.current_advisor_id', true), '')));

COMMIT;
