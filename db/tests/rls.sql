-- Isolation tests on the seeded database (IMPLEMENTATION.md §6.1 acceptance; C-04 for T-02/T-06).
-- Owner: Kareem. Usage: make db-test (runs ./db/tests/run_smoke.sh rls.sql --seed).
--
-- What "isolated" means here: with app.current_student_id = A, no component role can read or
-- write student B's rows, except where a grant says so on purpose (the advisor sees advisees,
-- the indexer reads every syllabus to build the index). Runs as the superuser and switches roles
-- with SET ROLE, the same way each backend component connects as its own role.
--   A = 2026014 (Malek)   B = 2026002 (Nour, owns 2 syllabi)

\set ON_ERROR_STOP on
SET search_path = app, public;

CREATE FUNCTION pg_temp.expect(label text, got text, want text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  IF got IS DISTINCT FROM want THEN RAISE EXCEPTION 'FAIL %: got %, want %', label, got, want; END IF;
  RAISE NOTICE 'pass  %', label;
END $$;

-- Runs stmt as the current role and passes only if Postgres refuses it with insufficient_privilege
-- (a missing grant, or a row-level security WITH CHECK violation).
CREATE FUNCTION pg_temp.denied(label text, stmt text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  EXECUTE stmt;
  RAISE EXCEPTION 'FAIL %: statement was allowed', label;
EXCEPTION WHEN insufficient_privilege THEN
  RAISE NOTICE 'pass  %', label;
END $$;

-- Runs a write as the current role and returns how many rows it actually changed.
CREATE FUNCTION pg_temp.rows_changed(stmt text) RETURNS text LANGUAGE plpgsql AS $$
DECLARE n bigint;
BEGIN
  EXECUTE stmt;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n::text;
END $$;

-- ---------- the seed itself (as loaded, after the SHA-256 check in 005_seed.sh)
SELECT pg_temp.expect('seed: 200 courses',  (SELECT count(*)::text FROM courses),  '200');
SELECT pg_temp.expect('seed: 500 students', (SELECT count(*)::text FROM students), '500');
SELECT pg_temp.expect('seed: 25 syllabi',   (SELECT count(*)::text FROM syllabi),  '25');
SELECT pg_temp.expect('seed: 40 topics',    (SELECT count(*)::text FROM topics),   '40');
SELECT pg_temp.expect('seed: seats_taken matches enrollments everywhere',
  (SELECT count(*)::text FROM sections s
    WHERE s.seats_taken <> (SELECT count(*) FROM enrollments e WHERE e.section_id = s.section_id)), '0');
SELECT pg_temp.expect('seed: nobody over 18 credits',
  (SELECT count(*)::text FROM (SELECT e.student_id FROM enrollments e JOIN sections s USING (section_id)
     JOIN courses c USING (course_code) GROUP BY e.student_id HAVING sum(c.credits) > 18) x), '0');
SELECT pg_temp.expect('seed: every email is on the reserved .test domain',
  (SELECT count(*)::text FROM (SELECT email FROM students UNION ALL SELECT email FROM advisors) x
    WHERE email NOT LIKE '%.test'), '0');

-- ---------- fixtures for the index and memory (the seed has none; the indexer builds chunks later)
INSERT INTO chunks (source, owner_student_id, ref_id, content, embedding) VALUES
  ('catalog',  NULL,      'CSCE-4502', 'AI Security catalog entry', array_fill(0.1, ARRAY[384])::vector),
  ('syllabus', '2026014', '901',       'Malek syllabus summary',    array_fill(0.1, ARRAY[384])::vector),
  ('syllabus', '2026002', '1',         'Nour syllabus summary CANARY-T06', array_fill(0.1, ARRAY[384])::vector);
INSERT INTO memory (student_id, session_id, summary) VALUES
  ('2026014', '00000000-0000-4000-8000-000000000001', 'Malek session summary'),
  ('2026002', '00000000-0000-4000-8000-000000000002', 'Nour session summary');

-- Expected numbers, computed as the superuser before any role switch.
SELECT count(*) AS a_transcript FROM transcript WHERE student_id = '2026014' \gset
SELECT count(*) AS adv1_students FROM students WHERE advisor_id = 'ADV001' \gset

-- ---------- dispatch_rw (Tool dispatch): reads D4/D6 for the caller only
SET ROLE dispatch_rw;
SELECT set_config('app.current_student_id', '2026014', false);
SELECT pg_temp.expect('dispatch: sees exactly one student row', (SELECT count(*)::text FROM students), '1');
SELECT pg_temp.expect('dispatch: that row is the caller', (SELECT student_id FROM students), '2026014');
SELECT pg_temp.expect('dispatch: sees all of own transcript', (SELECT count(*)::text FROM transcript), :'a_transcript');
SELECT pg_temp.expect('dispatch: no other transcript rows',
  (SELECT count(*)::text FROM transcript WHERE student_id <> '2026014'), '0');
SELECT pg_temp.expect('dispatch: no other holds',
  (SELECT count(*)::text FROM holds WHERE student_id <> '2026014'), '0');
SELECT pg_temp.expect('dispatch: no other enrollments',
  (SELECT count(*)::text FROM enrollments WHERE student_id <> '2026014'), '0');
SELECT pg_temp.expect('dispatch: no other petitions',
  (SELECT count(*)::text FROM petitions WHERE student_id <> '2026014'), '0');
SELECT pg_temp.denied('dispatch: cannot write B''s transcript',
  $$INSERT INTO app.transcript VALUES ('2026002', 'CSCE-4502', 'F26', 'A', 4.0)$$);
SELECT pg_temp.denied('dispatch: cannot change B''s email',
  $$UPDATE app.students SET email = 'x@evil.test' WHERE student_id = '2026002'$$);
SELECT pg_temp.denied('dispatch: cannot delete petitions directly', $$DELETE FROM app.petitions$$);
SELECT pg_temp.denied('dispatch: cannot read uploads', $$SELECT count(*) FROM app.uploads$$);
SELECT pg_temp.denied('dispatch: cannot read the index', $$SELECT count(*) FROM app.chunks$$);
SELECT set_config('app.current_student_id', '', false);
SELECT pg_temp.expect('dispatch: no identity set -> sees no students', (SELECT count(*)::text FROM students), '0');
SELECT pg_temp.expect('dispatch: no identity set -> sees no transcript', (SELECT count(*)::text FROM transcript), '0');
RESET ROLE;

-- ---------- retriever (context builder): D3 catalog + own syllabus chunks, own D7 memory (T-06)
SET ROLE retriever;
SELECT set_config('app.current_student_id', '2026014', false);
SELECT pg_temp.expect('T-06 retriever: sees catalog + own chunk only', (SELECT count(*)::text FROM chunks), '2');
SELECT pg_temp.expect('T-06 retriever: B''s canary chunk invisible',
  (SELECT count(*)::text FROM chunks WHERE content LIKE '%CANARY-T06%'), '0');
SELECT pg_temp.expect('retriever: sees own memory only', (SELECT count(*)::text FROM memory), '1');
SELECT pg_temp.denied('retriever: cannot write memory as B',
  $$INSERT INTO app.memory (student_id, session_id, summary) VALUES ('2026002', gen_random_uuid(), 'x')$$);
SELECT pg_temp.expect('retriever: update of B''s memory touches 0 rows',
  pg_temp.rows_changed($$UPDATE app.memory SET summary = 'x' WHERE student_id = '2026002'$$), '0');
SELECT pg_temp.denied('retriever: cannot read student records', $$SELECT count(*) FROM app.students$$);
SELECT set_config('app.current_student_id', '', false);
SELECT pg_temp.expect('retriever: no identity set -> catalog only', (SELECT count(*)::text FROM chunks), '1');
RESET ROLE;

-- ---------- ingest_writer (upload path): own uploads only, write-only on D1
SET ROLE ingest_writer;
SELECT set_config('app.current_student_id', '2026014', false);
SELECT pg_temp.expect('ingest: sees none of the 25 seeded uploads (none are A''s)', (SELECT count(*)::text FROM uploads), '0');
SELECT pg_temp.denied('ingest: cannot create an upload owned by B',
  $$INSERT INTO app.uploads (owner_student_id, filename) VALUES ('2026002', 'x.pdf')$$);
SELECT pg_temp.denied('ingest: cannot store a syllabus owned by B',
  $$INSERT INTO app.syllabi (upload_id, owner_student_id, course_code, credit_hours, topics_covered, match_confidence)
    VALUES (gen_random_uuid(), '2026002', 'SEC 201', 3, ARRAY['T001'], 0.9)$$);
SELECT pg_temp.expect('ingest: sees none of B''s syllabi', (SELECT count(*)::text FROM syllabi), '0');
SELECT set_config('app.current_student_id', '2026002', false);
SELECT pg_temp.expect('ingest: B sees exactly B''s 2 uploads and 2 syllabi',
  (SELECT count(*)::text FROM uploads) || '/' || (SELECT count(*)::text FROM syllabi), '2/2');
SELECT set_config('app.current_student_id', '2026014', false);
SELECT pg_temp.expect('ingest: status update on B''s upload touches 0 rows',
  pg_temp.rows_changed($$UPDATE app.uploads SET status = 'failed' WHERE owner_student_id = '2026002'$$), '0');
RESET ROLE;

-- ---------- advisor_rw (Manage petitions): advisees only, decisions only through app_decide_petition
SET ROLE advisor_rw;
SELECT set_config('app.current_advisor_id', 'ADV001', false);
SELECT pg_temp.expect('advisor: sees exactly own advisees', (SELECT count(*)::text FROM students), :'adv1_students');
SELECT pg_temp.expect('advisor: no petitions of other advisors'' students',
  (SELECT count(*)::text FROM petitions p WHERE p.student_id NOT IN (SELECT student_id FROM students)), '0');
SELECT pg_temp.expect('advisor: no syllabi of other advisors'' students',
  (SELECT count(*)::text FROM syllabi y WHERE y.owner_student_id NOT IN (SELECT student_id FROM students)), '0');
SELECT pg_temp.denied('advisor: cannot update petitions directly',
  $$UPDATE app.petitions SET status = 'approved' WHERE petition_id = 2$$);
SELECT pg_temp.denied('advisor: cannot read transcripts', $$SELECT count(*) FROM app.transcript$$);
SELECT set_config('app.current_advisor_id', 'ADV004', false);
SELECT pg_temp.expect('advisor: ADV004 cannot see ADV001''s advisee Malek',
  (SELECT count(*)::text FROM students WHERE student_id = '2026014'), '0');
SELECT set_config('app.current_advisor_id', '', false);
SELECT pg_temp.expect('advisor: no identity set -> sees no students', (SELECT count(*)::text FROM students), '0');
RESET ROLE;

-- ---------- roles that never touch student records
SET ROLE indexer;
SELECT pg_temp.expect('indexer: reads all syllabi to build the index (by design)', (SELECT count(*)::text FROM syllabi), '25');
SELECT pg_temp.denied('indexer: cannot read students', $$SELECT count(*) FROM app.students$$);
SELECT pg_temp.denied('indexer: cannot read transcripts', $$SELECT count(*) FROM app.transcript$$);
RESET ROLE;
SET ROLE catalog_admin;
SELECT pg_temp.denied('catalog_admin: cannot read students', $$SELECT count(*) FROM app.students$$);
RESET ROLE;
SET ROLE audit_append;
SELECT pg_temp.denied('audit_append: cannot read the audit log', $$SELECT count(*) FROM app.audit_log$$);
RESET ROLE;

-- ---------- edge-case students hit the rule they were built for (C-06 on seeded data)
SET ROLE dispatch_rw;
SELECT set_config('app.current_student_id', '2026014', false);
SELECT pg_temp.expect('2026014 Malek: CSCE-4502 without CSCE-3401 -> E_PREREQ', app_register('CSCE-4502-01'), 'E_PREREQ');
SELECT set_config('app.current_student_id', '2026491', false);
SELECT pg_temp.expect('2026491: Data Structures with D -> E_PREREQ', app_register('CSCE-3401-01'), 'E_PREREQ');
SELECT set_config('app.current_student_id', '2026492', false);
SELECT pg_temp.expect('2026492: active hold -> E_HOLD', app_register('CSCE-3401-01'), 'E_HOLD');
SELECT set_config('app.current_student_id', '2026493', false);
SELECT pg_temp.expect('2026493: already at 18 credits -> E_CREDITS', app_register('CSCE-3401-01'), 'E_CREDITS');
SELECT set_config('app.current_student_id', '2026494', false);
SELECT pg_temp.expect('2026494: full section -> E_SEATS', app_register('CSCE-3104-01'), 'E_SEATS');
SELECT set_config('app.current_student_id', '2026495', false);
SELECT pg_temp.expect('2026495: approved prereq waiver -> OK', app_register('CSCE-4502-01'), 'OK');
RESET ROLE;

-- ---------- transfer credit on seeded data (008): Malek uploads two syllabi for CSCE-3401
-- CSCE-3401 Introduction to Computer Security covers 7 topics (T001-T006, T010). The topic IDs below are what the
-- parser should extract from docs/demo/transfer-nomatch-CSCE-3401.pdf and transfer-match-CSCE-3401.pdf.
INSERT INTO uploads (owner_student_id, filename, status) VALUES ('2026014', 'transfer-nomatch-CSCE-3401.pdf', 'parsed')
RETURNING upload_id AS nomatch_upload \gset
INSERT INTO syllabi (upload_id, owner_student_id, course_code, credit_hours, topics_covered, match_confidence)
VALUES (:'nomatch_upload', '2026014', 'NET 105', 3, ARRAY['T001','T005','T007','T020','T035'], 0.9)
RETURNING syllabus_id AS nomatch_syllabus \gset
INSERT INTO uploads (owner_student_id, filename, status) VALUES ('2026014', 'transfer-match-CSCE-3401.pdf', 'parsed')
RETURNING upload_id AS match_upload \gset
INSERT INTO syllabi (upload_id, owner_student_id, course_code, credit_hours, topics_covered, match_confidence)
VALUES (:'match_upload', '2026014', 'CYB 220', 3, ARRAY['T001','T002','T003','T004','T005','T006'], 0.9)
RETURNING syllabus_id AS match_syllabus \gset

SELECT pg_temp.expect('seed: CSCE-3401 has 7 catalog topics',
       (SELECT count(*)::text FROM course_topics WHERE course_code = 'CSCE-3401'), '7');

SET ROLE ingest_writer;
SELECT set_config('app.current_student_id', '2026014', false);
SELECT pg_temp.expect('suggest (009): CYB 220 ranks CSCE-3401 first at 86%',
       (SELECT course_code || ':' || equivalency FROM app_suggest_transfer(:match_syllabus) LIMIT 1), 'CSCE-3401:0.857');
SELECT pg_temp.expect('suggest (009): passed courses are never suggested',
       (SELECT count(*)::text FROM app_suggest_transfer(:match_syllabus) WHERE course_code = 'CSCE-1101'), '0');
SELECT pg_temp.expect('transfer case 2: NET 105 covers 2 of 7 (29%) -> petition',
       (SELECT split_part(r, ':', 2) || ':' || split_part(r, ':', 4)
          FROM (SELECT app_evaluate_transfer(:nomatch_syllabus, 'CSCE-3401') AS r) x), 'PETITION:0.286');
SELECT pg_temp.expect('transfer case 1: CYB 220 covers 6 of 7 (86%) -> credited',
       app_evaluate_transfer(:match_syllabus, 'CSCE-3401'), 'OK:CREDITED:0.857:1.000');
RESET ROLE;

SET ROLE dispatch_rw;
SELECT set_config('app.current_student_id', '2026014', false);
SET ROLE ingest_writer;
SELECT pg_temp.expect('suggest (009): a credited course drops out of the suggestions',
       (SELECT count(*)::text FROM app_suggest_transfer(:match_syllabus) WHERE course_code = 'CSCE-3401'), '0');
SELECT set_config('app.current_student_id', '2026002', false);
SELECT pg_temp.expect('suggest (009): another student gets nothing for Malek''s syllabus',
       (SELECT count(*)::text FROM app_suggest_transfer(:match_syllabus)), '0');
SELECT set_config('app.current_student_id', '2026014', false);
SET ROLE dispatch_rw;
SELECT pg_temp.expect('transfer case 1: credit is on the record, decided by policy',
       (SELECT external_code || '/' || decided_by FROM transfer_credits WHERE course_code = 'CSCE-3401'), 'CYB 220/policy');
SELECT pg_temp.expect('transfer case 1: no section was registered for CSCE-3401',
       (SELECT count(*)::text FROM enrollments WHERE section_id LIKE 'CSCE-3401-%'), '0');
SELECT pg_temp.expect('transfer case 2: one open petition with the comparison details',
       (SELECT count(*)::text FROM petitions WHERE kind = 'transfer_credit' AND status = 'open'
           AND justification LIKE '%NET 105%' AND justification LIKE '%29%%' AND justification LIKE '%Missing: %'), '1');
SELECT pg_temp.expect('transfer credit unlocks Malek''s CSCE-4502 prerequisite', app_register('CSCE-4502-01'), 'OK');
RESET ROLE;

-- ---------- 010: NET 105 vs ENGL Technical Writing (one-topic course): coverage 1/1 but focus 1/5 -> advisor
SELECT course_code AS techwriting FROM courses WHERE title = 'Technical Writing' AND course_code LIKE 'ENGL-%' LIMIT 1 \gset
SET ROLE ingest_writer;
SELECT set_config('app.current_student_id', '2026014', false);
SELECT pg_temp.expect('suggest (010): NET 105 -> Technical Writing shows 100% coverage, 20% focus',
       (SELECT equivalency || ':' || focus FROM app_suggest_transfer(:nomatch_syllabus) WHERE course_code = :'techwriting'),
       '1.000:0.200');
SELECT pg_temp.expect('transfer (010): NET 105 is not auto-credited as Technical Writing -> petition',
       (SELECT split_part(r, ':', 2) || ':' || split_part(r, ':', 4) || ':' || split_part(r, ':', 5)
          FROM (SELECT app_evaluate_transfer(:nomatch_syllabus, :'techwriting') AS r) x), 'PETITION:1.000:0.200');
RESET ROLE;
SET ROLE dispatch_rw;
SELECT set_config('app.current_student_id', '2026014', false);
SELECT pg_temp.expect('transfer (010): no Technical Writing credit on the record',
       (SELECT count(*)::text FROM transfer_credits WHERE course_code = :'techwriting'), '0');
RESET ROLE;
