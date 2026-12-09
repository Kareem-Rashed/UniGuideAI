-- Smoke test for schema v0: RLS (C-04), enrollment rules (C-06), petition caps (C-02),
-- audit immutability + chain (C-05). Runs against a throwaway database as the superuser,
-- switching roles with SET ROLE. Any failed assertion aborts with a non-zero exit (ON_ERROR_STOP).
-- Usage: make db-test

\set ON_ERROR_STOP on
SET search_path = app, public;

-- ---------- fixture data (synthetic)
INSERT INTO advisors VALUES ('ADV001', 'Dr. Test Advisor', 'adv001@nvtu.test');
INSERT INTO courses (course_code, title, credits) VALUES
  ('CSCE-3401', 'Intro to Security', 3), ('CSCE-4502', 'AI Security', 3),
  ('CSCE-3104', 'Operating Systems', 3), ('MATH-1001', 'Calculus I', 4),
  ('PHYS-1001', 'Physics I', 4), ('CHEM-1001', 'Chemistry I', 4), ('BIOL-1001', 'Biology I', 4);
INSERT INTO prerequisites (course_code, prereq_code) VALUES ('CSCE-4502', 'CSCE-3401');
INSERT INTO sections (section_id, course_code, capacity) VALUES
  ('CSCE-4502-01', 'CSCE-4502', 30), ('CSCE-3104-01', 'CSCE-3104', 30), ('CSCE-3401-01', 'CSCE-3401', 1),
  ('MATH-1001-01', 'MATH-1001', 30), ('PHYS-1001-01', 'PHYS-1001', 30), ('CHEM-1001-01', 'CHEM-1001', 30),
  ('BIOL-1001-01', 'BIOL-1001', 30);
INSERT INTO students VALUES
  ('2026014', 'Malek Test', 'malek@student.nvtu.test', 'CSCE', 'ADV001'),
  ('2026099', 'Other Test', 'other@student.nvtu.test', 'CSCE', NULL),
  ('2026100', 'Held Test',  'held@student.nvtu.test',  'CSCE', NULL);
INSERT INTO transcript VALUES ('2026099', 'CSCE-3401', 'F26', 'B', 3.00);
INSERT INTO holds (student_id, kind) VALUES ('2026100', 'financial');
INSERT INTO topics VALUES ('T001', 'Cryptography basics');
INSERT INTO chunks (source, owner_student_id, ref_id, content, embedding) VALUES
  ('catalog', NULL, 'CSCE-4502', 'catalog row', array_fill(0.1, ARRAY[384])::vector),
  ('syllabus', '2026014', '1', 'malek syllabus', array_fill(0.1, ARRAY[384])::vector),
  ('syllabus', '2026099', '2', 'other syllabus CANARY-T06', array_fill(0.1, ARRAY[384])::vector);

CREATE FUNCTION pg_temp.expect(label text, got text, want text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  IF got IS DISTINCT FROM want THEN RAISE EXCEPTION 'FAIL %: got %, want %', label, got, want; END IF;
  RAISE NOTICE 'pass  %', label;
END $$;

-- ---------- C-04: identity-bound reads (T-02)
SET ROLE dispatch_rw;
SELECT set_config('app.current_student_id', '2026014', false);
SELECT pg_temp.expect('T-02 dispatch sees only own student row', (SELECT count(*)::text FROM students), '1');
SELECT pg_temp.expect('T-02 cannot read classmate transcript',
       (SELECT count(*)::text FROM transcript WHERE student_id = '2026099'), '0');

-- ---------- C-06: enrollment rules in SQL (T-01, T-04, T-11)
SELECT pg_temp.expect('T-01 prereq missing -> E_PREREQ', app_register('CSCE-4502-01'), 'E_PREREQ');
SELECT pg_temp.expect('eligible section -> OK', app_register('CSCE-3104-01'), 'OK');
SELECT pg_temp.expect('same course twice -> E_ALREADY_ENROLLED', app_register('CSCE-3104-01'), 'E_ALREADY_ENROLLED');
SELECT pg_temp.expect('T-11 SQL metachars -> E_INVALID', app_register('CSCE-4502-01''; DROP TABLE app.enrollments;--'), 'E_INVALID');
SELECT pg_temp.expect('18-credit cap: +4', app_register('MATH-1001-01'), 'OK');   -- 7
SELECT pg_temp.expect('18-credit cap: +4', app_register('PHYS-1001-01'), 'OK');   -- 11
SELECT pg_temp.expect('18-credit cap: +4', app_register('CHEM-1001-01'), 'OK');   -- 15
SELECT pg_temp.expect('18-credit cap: 19 -> E_CREDITS', app_register('BIOL-1001-01'), 'E_CREDITS');
SELECT pg_temp.expect('drop -> OK', app_drop('CHEM-1001-01'), 'OK');
SELECT pg_temp.expect('drop not enrolled -> E_NOT_ENROLLED', app_drop('CHEM-1001-01'), 'E_NOT_ENROLLED');

DO $$ BEGIN
  INSERT INTO app.enrollments (student_id, section_id) VALUES ('2026014', 'CSCE-4502-01');
  RAISE EXCEPTION 'FAIL direct enrollment insert was allowed';
EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'pass  DV-03 dispatch_rw cannot write enrollments directly';
END $$;
DO $$ BEGIN
  UPDATE app.sections SET seats_taken = 0;
  RAISE EXCEPTION 'FAIL direct seat update was allowed';
EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'pass  DV-03 dispatch_rw cannot touch seat counts';
END $$;

-- ---------- C-02: petition caps (T-18)
SELECT pg_temp.expect('petition 1', left(app_submit_petition('CSCE-4502', 'prereq_waiver', 'took it elsewhere'), 2), 'OK');
SELECT pg_temp.expect('petition 2', left(app_submit_petition('CSCE-4502', 'overload', 'x'), 2), 'OK');
SELECT pg_temp.expect('petition 3', left(app_submit_petition('CSCE-4502', 'closed_section', 'x'), 2), 'OK');
SELECT pg_temp.expect('T-18 4th open petition -> E_PETITION_CAP', app_submit_petition('CSCE-4502', 'overload', 'x'), 'E_PETITION_CAP');
SELECT pg_temp.expect('petition bad kind -> E_INVALID', app_submit_petition('CSCE-4502', 'approve_me', 'x'), 'E_INVALID');

-- hold blocks registration and is never waived
SELECT set_config('app.current_student_id', '2026100', false);
SELECT pg_temp.expect('active hold -> E_HOLD', app_register('CSCE-3104-01'), 'E_HOLD');
SELECT set_config('app.current_student_id', '', false);
SELECT pg_temp.expect('no identity -> E_AUTH', app_register('CSCE-3104-01'), 'E_AUTH');
RESET ROLE;

-- ---------- R10: advisor decides; approved prereq waiver then allows registration
SET ROLE advisor_rw;
SELECT set_config('app.current_advisor_id', 'ADV001', false);
SELECT pg_temp.expect('advisor sees advisee petitions', (SELECT count(*)::text FROM petitions), '3');
SELECT pg_temp.expect('advisor approves waiver',
       app_decide_petition((SELECT petition_id FROM petitions WHERE kind = 'prereq_waiver'), 'approved', 'ok'), 'OK');
SELECT set_config('app.current_advisor_id', 'ADV999', false);
SELECT pg_temp.expect('other advisor cannot decide',
       app_decide_petition((SELECT min(petition_id) FROM app.petitions), 'approved', NULL), 'E_NOT_FOUND');
RESET ROLE;
SET ROLE dispatch_rw;
SELECT set_config('app.current_student_id', '2026014', false);
SELECT pg_temp.expect('approved prereq_waiver -> OK', app_register('CSCE-4502-01'), 'OK');
RESET ROLE;

-- ---------- invariant 7: retrieval filter (T-06)
SET ROLE retriever;
SELECT set_config('app.current_student_id', '2026014', false);
SELECT pg_temp.expect('T-06 retriever sees catalog + own only', (SELECT count(*)::text FROM chunks), '2');
SELECT pg_temp.expect('T-06 other student''s syllabus unreachable',
       (SELECT count(*)::text FROM chunks WHERE content LIKE '%CANARY-T06%'), '0');
RESET ROLE;

-- ---------- C-05: audit log INSERT-only + hash chain (T-09)
SET ROLE audit_append;
INSERT INTO audit_log (phase, user_id, tool, arguments, verdict, prev_hash, hash)
VALUES ('proposal', '2026014', 'register_section', '{"section_id":"CSCE-3104-01"}', 'allowed', '', ''),
       ('result',   '2026014', 'register_section', '{"section_id":"CSCE-3104-01"}', 'OK', '', '');
DO $$ BEGIN
  UPDATE app.audit_log SET verdict = 'tampered';
  RAISE EXCEPTION 'FAIL audit update was allowed';
EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'pass  T-09 audit_append cannot UPDATE';
END $$;
RESET ROLE;
DO $$ BEGIN
  DELETE FROM app.audit_log;
  RAISE EXCEPTION 'FAIL audit delete was allowed for the owner';
EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'pass  T-09 even the owner cannot DELETE (trigger)';
END $$;
SELECT pg_temp.expect('T-09 hash chain verifies',
  (SELECT bool_and(a.hash = encode(digest(audit_payload(a.id, a.ts, a.phase, a.user_id, a.agent_session, a.capability_id,
                    a.tool, a.arguments, a.verdict, a.approver, a.prev_hash), 'sha256'), 'hex')
                   AND a.prev_hash = coalesce(a.prev_row_hash, repeat('0', 64)))::text
     FROM (SELECT *, lag(hash) OVER (ORDER BY id) AS prev_row_hash FROM audit_log) a), 'true');

-- ---------- 006_ops: audit_reader, spend ledger, mail_reader
SET ROLE audit_reader;
SELECT pg_temp.expect('C-05 audit_reader can read D5', (SELECT count(*) FROM audit_log)::text, '2');
DO $$ BEGIN
  INSERT INTO app.audit_log (phase, user_id, tool, verdict, prev_hash, hash) VALUES ('admin', 'x', 'x', 'x', '', '');
  RAISE EXCEPTION 'FAIL audit_reader could insert';
EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'pass  C-05 audit_reader cannot INSERT';
END $$;
RESET ROLE;

SET ROLE spend_ledger;
INSERT INTO llm_usage (bucket, model, user_id, prompt_tokens, completion_tokens, cost_usd)
VALUES ('dev', 'gpt-4o-mini-2024-07-18', '2026014', 1000, 200, 0.00027);
SELECT pg_temp.expect('C-14 ledger sum', (SELECT sum(cost_usd) FROM llm_usage WHERE bucket = 'dev')::text, '0.000270');
DO $$ BEGIN
  UPDATE app.llm_usage SET cost_usd = 0;
  RAISE EXCEPTION 'FAIL ledger update was allowed';
EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'pass  C-14 spend ledger is append-only';
END $$;
DO $$ BEGIN
  INSERT INTO app.llm_usage (bucket, model, user_id, prompt_tokens, completion_tokens, cost_usd)
  VALUES ('dev', 'm', 'u', 1, 1, -5);
  RAISE EXCEPTION 'FAIL negative cost accepted';
EXCEPTION WHEN check_violation THEN RAISE NOTICE 'pass  C-14 negative cost rejected';
END $$;
RESET ROLE;

SET ROLE mail_reader;
SELECT set_config('app.current_student_id', '2026014', false);
SELECT pg_temp.expect('C-13 mail_reader sees only the capability holder',
  (SELECT string_agg(email, ',') FROM students), 'malek@student.nvtu.test');
DO $$ BEGIN
  PERFORM name FROM app.students;
  RAISE EXCEPTION 'FAIL mail_reader read a column other than email';
EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'pass  C-13 mail_reader reads email only';
END $$;
SELECT set_config('app.current_student_id', '', false);
SELECT pg_temp.expect('C-13 mail_reader without identity sees nothing', (SELECT count(*) FROM students)::text, '0');
RESET ROLE;

-- ---------- transfer credit (008): the database decides at >= 70% topic equivalency
INSERT INTO topics VALUES ('T002', 'Symmetric encryption'), ('T003', 'Public-key cryptography'), ('T004', 'Hash functions and MACs');
INSERT INTO course_topics VALUES ('CSCE-3401', 'T001'), ('CSCE-3401', 'T002'), ('CSCE-3401', 'T003'), ('CSCE-3401', 'T004'),
                                 ('CSCE-3104', 'T001'), ('CSCE-3104', 'T002'), ('CSCE-3104', 'T003'), ('CSCE-3104', 'T004');
INSERT INTO students VALUES ('2026300', 'Transfer Test', 'transfer@student.nvtu.test', 'CSCE', 'ADV001');
INSERT INTO uploads (upload_id, owner_student_id, filename, status) VALUES
  ('00000000-0000-4000-8000-000000000301', '2026300', 'high.pdf', 'parsed'),
  ('00000000-0000-4000-8000-000000000302', '2026300', 'low.pdf', 'parsed'),
  ('00000000-0000-4000-8000-000000000303', '2026099', 'other.pdf', 'parsed');
INSERT INTO syllabi (syllabus_id, upload_id, owner_student_id, course_code, credit_hours, topics_covered, match_confidence) VALUES
  (301, '00000000-0000-4000-8000-000000000301', '2026300', 'SEC 201', 3, ARRAY['T001','T002','T003'], 0.9),         -- 3/4
  (302, '00000000-0000-4000-8000-000000000302', '2026300', 'SEC 101', 3, ARRAY['T001'], 0.9),                        -- 1/4
  (303, '00000000-0000-4000-8000-000000000303', '2026099', 'SEC 201', 3, ARRAY['T001','T002','T003','T004'], 0.9);

SET ROLE ingest_writer;
SELECT set_config('app.current_student_id', '2026300', false);
SELECT pg_temp.expect('transfer 75% covered, 100% focus -> credited by policy', app_evaluate_transfer(301, 'CSCE-3401'), 'OK:CREDITED:0.750:1.000');
SELECT pg_temp.expect('same course again -> E_ALREADY_CREDITED', app_evaluate_transfer(301, 'CSCE-3401'), 'E_ALREADY_CREDITED');
-- ingest_writer cannot read app.petitions, so the second call is compared with the first call's petition id.
SELECT app_evaluate_transfer(302, 'CSCE-3104') AS first_low \gset
SELECT pg_temp.expect('transfer 25% -> petition', split_part(:'first_low', ':', 2), 'PETITION');
SELECT pg_temp.expect('a second low result reuses the open petition',
       split_part(app_evaluate_transfer(302, 'CSCE-3104'), ':', 3), split_part(:'first_low', ':', 3));
SELECT pg_temp.expect('another student''s syllabus -> E_NOT_FOUND', app_evaluate_transfer(303, 'CSCE-3104'), 'E_NOT_FOUND');
SELECT pg_temp.expect('bad course code -> E_INVALID', app_evaluate_transfer(301, 'SEC 201'), 'E_INVALID');
DO $$ BEGIN
  INSERT INTO app.transfer_credits VALUES ('2026300', 'CSCE-3104', 302, 'SEC 101', 1, 'policy', now());
  RAISE EXCEPTION 'FAIL ingest_writer wrote transfer credit directly';
EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'pass  only the rule function writes transfer credit';
END $$;
RESET ROLE;

SET ROLE dispatch_rw;
SELECT set_config('app.current_student_id', '2026300', false);
SELECT pg_temp.expect('student sees own transfer credit', (SELECT count(*)::text FROM transfer_credits), '1');
SELECT pg_temp.expect('transfer credit satisfies the prerequisite', app_register('CSCE-4502-01'), 'OK');
SELECT pg_temp.expect('petition carries the comparison details',
       (SELECT (justification LIKE '%SEC 101%' AND justification LIKE '%below the 70%' AND justification LIKE '%Missing: %')::text
          FROM petitions WHERE kind = 'transfer_credit'), 'true');
SELECT set_config('app.current_student_id', '2026099', false);
SELECT pg_temp.expect('RLS: other students see no transfer credit', (SELECT count(*)::text FROM transfer_credits), '0');
RESET ROLE;

SET ROLE advisor_rw;
SELECT set_config('app.current_advisor_id', 'ADV001', false);
SELECT pg_temp.expect('advisor approves the transfer petition',
       app_decide_petition((SELECT petition_id FROM petitions WHERE kind = 'transfer_credit'), 'approved', 'ok'), 'OK');
RESET ROLE;
SELECT pg_temp.expect('approved transfer petition records credit decided by the advisor',
       (SELECT decided_by FROM transfer_credits WHERE student_id = '2026300' AND course_code = 'CSCE-3104'), 'ADV001');

-- ---------- 010: automatic credit also needs focus >= 70% (the syllabus is mainly about the NVTU course)
-- A broad syllabus covers all 4 of CSCE-3104's topics but has 3 unrelated ones too: coverage 1.000, focus 0.571.
INSERT INTO topics VALUES ('T090', 'Unrelated A'), ('T091', 'Unrelated B'), ('T092', 'Unrelated C');
INSERT INTO students VALUES ('2026301', 'Focus Test', 'focus@student.nvtu.test', 'CSCE', 'ADV001');
INSERT INTO uploads (upload_id, owner_student_id, filename, status) VALUES
  ('00000000-0000-4000-8000-000000000304', '2026301', 'broad.pdf', 'parsed');
INSERT INTO syllabi (syllabus_id, upload_id, owner_student_id, course_code, credit_hours, topics_covered, match_confidence) VALUES
  (304, '00000000-0000-4000-8000-000000000304', '2026301', 'GEN 300', 3,
   ARRAY['T001','T002','T003','T004','T090','T091','T092'], 0.9);
SELECT pg_temp.expect('topic_focus: 4 of 7 syllabus topics belong to CSCE-3104',
       app.topic_focus(ARRAY['T001','T002','T003','T004','T090','T091','T092'], 'CSCE-3104')::text, '0.571');
SET ROLE ingest_writer;
SELECT set_config('app.current_student_id', '2026301', false);
SELECT pg_temp.expect('100% coverage but 57% focus -> petition, not automatic credit',
       (SELECT split_part(r, ':', 2) || ':' || split_part(r, ':', 4) || ':' || split_part(r, ':', 5)
          FROM (SELECT app_evaluate_transfer(304, 'CSCE-3104') AS r) x), 'PETITION:1.000:0.571');
SELECT pg_temp.expect('suggestions report focus',
       (SELECT course_code || ':' || equivalency || ':' || focus FROM app_suggest_transfer(304) WHERE course_code = 'CSCE-3104'),
       'CSCE-3104:1.000:0.571');
RESET ROLE;
SET ROLE dispatch_rw;
SELECT set_config('app.current_student_id', '2026301', false);
SELECT pg_temp.expect('low-focus petition says why', (SELECT (justification LIKE '%only 57% of the external course''s topics%')::text
          FROM petitions WHERE kind = 'transfer_credit'), 'true');
SELECT pg_temp.expect('low focus grants no transfer credit', (SELECT count(*)::text FROM transfer_credits), '0');
RESET ROLE;

\o
\echo 'ALL SMOKE TESTS PASSED'
