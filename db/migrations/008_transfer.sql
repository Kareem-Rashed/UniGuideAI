-- UniGuide AI — transfer credit from an uploaded syllabus (R4 follow-on). Owner: Salma.
--
-- A student uploads an external syllabus and names the NVTU course it should count for. The database,
-- not the model, decides:
--   equivalency = |NVTU course topics covered by the syllabus| / |NVTU course topics|   (course_topics)
--   >= 0.70 and external credit hours >= NVTU credits  -> transfer credit on the record (decided_by 'policy')
--   otherwise                                          -> a 'transfer_credit' petition with the details,
--                                                          decided by the student's advisor (R10)
-- Transfer credit satisfies prerequisites in app_register. It never registers anyone for a section.
-- The topic IDs come from the Q-LLM's schema-bound output (contract 5); the comparison, threshold and
-- write happen here, in one transaction, as app_definer. Residual risk: a syllabus can list topics it
-- does not really teach (report §8, R-15).

BEGIN;
SET search_path = app, public;

-- ---------------------------------------------------------------- D2: topics each catalog course covers
CREATE TABLE course_topics (
    course_code  text NOT NULL REFERENCES courses(course_code),
    topic_id     text NOT NULL REFERENCES topics(topic_id),
    PRIMARY KEY (course_code, topic_id)
);

-- Joined by department + title because seed course codes (other than the anchors) are generated.
-- Titles that are not in the catalog are skipped, so this also runs on an empty schema (smoke test).
INSERT INTO course_topics (course_code, topic_id)
SELECT c.course_code, t
  FROM (VALUES
    ('CSCE', 'Programming Fundamentals',            ARRAY['T021','T024']),
    ('CSCE', 'Discrete Structures for Computing',   ARRAY['T025']),
    ('CSCE', 'Data Structures',                     ARRAY['T021','T022','T024']),
    ('CSCE', 'Object-Oriented Programming',         ARRAY['T024','T012']),
    ('CSCE', 'Algorithms I',                        ARRAY['T021','T022','T025']),
    ('CSCE', 'Databases I',                         ARRAY['T023','T021']),
    ('CSCE', 'Computer Networks I',                 ARRAY['T020','T006']),
    ('CSCE', 'Linear Algebra for Computing',        ARRAY['T027']),
    ('CSCE', 'Probability for Computing',           ARRAY['T026']),
    ('CSCE', 'Introduction to Computer Security',   ARRAY['T001','T002','T003','T004','T005','T006','T010']),
    ('CSCE', 'Operating Systems',                   ARRAY['T016','T017','T018','T019']),
    ('CSCE', 'Machine Learning',                    ARRAY['T013','T022','T026','T027']),
    ('CSCE', 'Cloud Computing',                     ARRAY['T040','T020','T005']),
    ('CSCE', 'Cryptography',                        ARRAY['T001','T002','T003','T004','T025']),
    ('CSCE', 'Software Engineering',                ARRAY['T012','T038']),
    ('CSCE', 'AI Security',                         ARRAY['T008','T011','T013','T014','T015']),
    ('CSCE', 'Network Security',                    ARRAY['T002','T003','T006','T010','T020']),
    ('CSCE', 'Secure Software Development',         ARRAY['T007','T008','T011','T012']),
    ('CSCE', 'Digital Forensics',                   ARRAY['T009','T010']),
    ('ECEN', 'Circuits I',                          ARRAY['T031']),
    ('ECEN', 'Digital Logic Design',                ARRAY['T030']),
    ('ECEN', 'Signals and Systems',                 ARRAY['T032']),
    ('MATH', 'Calculus I',                          ARRAY['T028']),
    ('MATH', 'Linear Algebra I',                    ARRAY['T027']),
    ('MATH', 'Discrete Mathematics',                ARRAY['T025']),
    ('MATH', 'Statistics I',                        ARRAY['T026']),
    ('MATH', 'Differential Equations',              ARRAY['T028','T029']),
    ('MATH', 'Probability Theory',                  ARRAY['T026']),
    ('PHYS', 'Classical Mechanics',                 ARRAY['T028','T033']),
    ('MECH', 'Thermodynamics I',                    ARRAY['T034']),
    ('BUSN', 'Principles of Accounting',            ARRAY['T036']),
    ('BUSN', 'Microeconomics',                      ARRAY['T037']),
    ('BUSN', 'Project Management',                  ARRAY['T038']),
    ('ENGL', 'Technical Writing',                   ARRAY['T035']),
    ('ENGL', 'Professional Communication',          ARRAY['T035','T039'])
  ) AS v(dept, title, topics)
  JOIN courses c ON left(c.course_code, 4) = v.dept AND c.title = v.title
  CROSS JOIN LATERAL unnest(v.topics) AS t
  JOIN topics tp ON tp.topic_id = t
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------- D4: transfer credit (trusted record)
CREATE TABLE transfer_credits (
    student_id     text NOT NULL REFERENCES students(student_id),
    course_code    text NOT NULL REFERENCES courses(course_code),
    syllabus_id    bigint NOT NULL REFERENCES syllabi(syllabus_id),
    external_code  text NOT NULL CHECK (external_code ~ '^[A-Z]{2,5}[ -]?[0-9]{3,4}[A-Z]?$'),
    equivalency    numeric(4,3) NOT NULL CHECK (equivalency BETWEEN 0 AND 1),
    decided_by     text NOT NULL CHECK (decided_by = 'policy' OR decided_by ~ '^ADV[0-9]{3}$'),
    created_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (student_id, course_code)
);

-- Petitions can now ask for transfer credit and point at the syllabus they are about.
ALTER TABLE petitions ADD COLUMN syllabus_id bigint REFERENCES syllabi(syllabus_id);
ALTER TABLE petitions DROP CONSTRAINT petitions_kind_check;
ALTER TABLE petitions ADD CONSTRAINT petitions_kind_check
    CHECK (kind IN ('prereq_waiver','overload','closed_section','transfer_credit'));
ALTER TABLE petitions ADD CONSTRAINT petitions_transfer_has_syllabus
    CHECK ((kind = 'transfer_credit') = (syllabus_id IS NOT NULL));

-- Policy decisions get their own audit phase (the 70% rule acts with no human and no model).
ALTER TABLE audit_log DROP CONSTRAINT audit_log_phase_check;
ALTER TABLE audit_log ADD CONSTRAINT audit_log_phase_check
    CHECK (phase IN ('proposal','result','human','admin','policy'));

-- ---------------------------------------------------------------- the rule
CREATE FUNCTION topic_equivalency(p_topics text[], p_course text) RETURNS numeric
LANGUAGE sql STABLE SET search_path = app, pg_temp AS $$
    SELECT CASE WHEN count(*) = 0 THEN 0::numeric
                ELSE round((count(*) FILTER (WHERE ct.topic_id = ANY(p_topics)))::numeric / count(*), 3) END
      FROM app.course_topics ct WHERE ct.course_code = p_course
$$;

CREATE FUNCTION app_evaluate_transfer(p_syllabus bigint, p_course text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = app, pg_temp AS $$
DECLARE
    sid      text := app.current_student();
    syl      record;
    crs      record;
    total    int;
    equiv    numeric;
    covered  text;
    missing  text;
    why      text;
    pid      bigint;
BEGIN
    IF sid IS NULL OR NOT EXISTS (SELECT 1 FROM students WHERE student_id = sid) THEN RETURN 'E_AUTH'; END IF;
    IF p_course IS NULL OR p_course !~ '^[A-Z]{4}-[0-9]{4}$' THEN RETURN 'E_INVALID'; END IF;
    SELECT course_code, title, credits INTO crs FROM courses WHERE course_code = p_course;
    IF NOT FOUND THEN RETURN 'E_NOT_FOUND'; END IF;
    -- The syllabus must be the caller's own.
    SELECT syllabus_id, course_code, credit_hours, topics_covered INTO syl
      FROM syllabi WHERE syllabus_id = p_syllabus AND owner_student_id = sid;
    IF NOT FOUND THEN RETURN 'E_NOT_FOUND'; END IF;

    PERFORM pg_advisory_xact_lock(hashtext('app.petition:' || sid));
    IF EXISTS (SELECT 1 FROM transfer_credits WHERE student_id = sid AND course_code = p_course)
       OR EXISTS (SELECT 1 FROM transcript WHERE student_id = sid AND course_code = p_course
                                            AND grade NOT IN ('F','W')) THEN
        RETURN 'E_ALREADY_CREDITED';
    END IF;

    SELECT count(*) INTO total FROM course_topics WHERE course_code = p_course;
    equiv := app.topic_equivalency(syl.topics_covered, p_course);

    IF total > 0 AND equiv >= 0.70 AND syl.credit_hours >= crs.credits THEN
        INSERT INTO transfer_credits (student_id, course_code, syllabus_id, external_code, equivalency, decided_by)
        VALUES (sid, p_course, syl.syllabus_id, syl.course_code, equiv, 'policy');
        RETURN 'OK:CREDITED:' || equiv;
    END IF;

    -- Below the threshold: one open transfer petition per course; the usual petition caps apply.
    SELECT petition_id INTO pid FROM petitions
     WHERE student_id = sid AND course_code = p_course AND kind = 'transfer_credit' AND status = 'open';
    IF FOUND THEN RETURN 'OK:PETITION:' || pid || ':' || equiv; END IF;
    IF (SELECT count(*) FROM petitions WHERE student_id = sid AND status = 'open') >= 3 THEN
        RETURN 'E_PETITION_CAP';
    END IF;
    IF (SELECT count(*) FROM petitions WHERE student_id = sid AND created_at >= now() - interval '1 day') >= 5 THEN
        RETURN 'E_PETITION_RATE';
    END IF;

    -- The justification is composed here from schema-bound fields and the fixed topic labels only.
    SELECT coalesce(string_agg(tp.label, ', ' ORDER BY tp.topic_id) FILTER (WHERE ct.topic_id = ANY(syl.topics_covered)), 'none'),
           coalesce(string_agg(tp.label, ', ' ORDER BY tp.topic_id) FILTER (WHERE NOT ct.topic_id = ANY(syl.topics_covered)), 'none')
      INTO covered, missing
      FROM course_topics ct JOIN topics tp USING (topic_id) WHERE ct.course_code = p_course;
    why := CASE
        WHEN total = 0 THEN 'the catalog has no topic list for this course, so it cannot be compared automatically'
        WHEN equiv < 0.70 THEN format('topic equivalency is %s%%, below the 70%% automatic threshold', round(equiv * 100))
        ELSE format('the external course has %s credit hours, fewer than the %s NVTU credits', syl.credit_hours, crs.credits)
    END;
    INSERT INTO petitions (student_id, course_code, kind, justification, syllabus_id)
    VALUES (sid, p_course, 'transfer_credit',
            left(format('Transfer credit request: %s (%s credit hours) for %s %s (%s credits). Not granted automatically: %s. '
                        'Covered NVTU topics: %s. Missing: %s.',
                        syl.course_code, syl.credit_hours, crs.course_code, crs.title, crs.credits, why,
                        coalesce(covered, 'none'), coalesce(missing, 'none')), 1000),
            syl.syllabus_id)
    RETURNING petition_id INTO pid;
    RETURN 'OK:PETITION:' || pid || ':' || equiv;
END $$;

-- Prerequisites: a transfer credit satisfies the prerequisite like a passing grade does.
CREATE OR REPLACE FUNCTION app_register(p_section text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = app, pg_temp AS $$
DECLARE
    sid       text := app.current_student();
    sec       record;
    cur       int;
BEGIN
    IF sid IS NULL OR NOT EXISTS (SELECT 1 FROM students WHERE student_id = sid) THEN RETURN 'E_AUTH'; END IF;
    IF p_section IS NULL OR p_section !~ '^[A-Z]{4}-[0-9]{4}-[0-9]{2}$' THEN RETURN 'E_INVALID'; END IF;

    SELECT s.section_id, s.course_code, s.capacity, s.seats_taken, c.credits
      INTO sec
      FROM sections s JOIN courses c USING (course_code)
     WHERE s.section_id = p_section
       FOR UPDATE OF s;
    IF NOT FOUND THEN RETURN 'E_NOT_FOUND'; END IF;

    PERFORM pg_advisory_xact_lock(hashtext('app.enroll:' || sid));

    IF EXISTS (SELECT 1 FROM enrollments e JOIN sections s USING (section_id)
                WHERE e.student_id = sid AND s.course_code = sec.course_code) THEN
        RETURN 'E_ALREADY_ENROLLED';
    END IF;

    IF EXISTS (SELECT 1 FROM holds WHERE student_id = sid AND active) THEN
        RETURN 'E_HOLD';
    END IF;

    IF NOT app.has_approved_petition(sid, sec.course_code, 'prereq_waiver') AND EXISTS (
        SELECT 1 FROM prerequisites p
         WHERE p.course_code = sec.course_code
           AND NOT EXISTS (SELECT 1 FROM transcript t
                            WHERE t.student_id = sid AND t.course_code = p.prereq_code
                              AND t.grade_points >= p.min_grade_points)
           AND NOT EXISTS (SELECT 1 FROM transfer_credits tc
                            WHERE tc.student_id = sid AND tc.course_code = p.prereq_code)) THEN
        RETURN 'E_PREREQ';
    END IF;

    SELECT coalesce(sum(c.credits), 0) INTO cur
      FROM enrollments e JOIN sections s USING (section_id) JOIN courses c USING (course_code)
     WHERE e.student_id = sid;
    IF cur + sec.credits > 18 AND NOT app.has_approved_petition(sid, sec.course_code, 'overload') THEN
        RETURN 'E_CREDITS';
    END IF;

    IF sec.seats_taken >= sec.capacity THEN
        IF NOT app.has_approved_petition(sid, sec.course_code, 'closed_section') THEN
            RETURN 'E_SEATS';
        END IF;
        UPDATE sections SET capacity = capacity + 1 WHERE section_id = p_section;
    END IF;

    INSERT INTO enrollments (student_id, section_id) VALUES (sid, p_section);
    UPDATE sections SET seats_taken = seats_taken + 1 WHERE section_id = p_section;
    RETURN 'OK';
END $$;

-- Advisor decision: approving a transfer_credit petition records the credit, decided by that advisor.
CREATE OR REPLACE FUNCTION app_decide_petition(p_petition bigint, p_decision text, p_note text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = app, pg_temp AS $$
DECLARE
    aid  text := nullif(current_setting('app.current_advisor_id', true), '');
    pet  record;
BEGIN
    IF aid IS NULL THEN RETURN 'E_AUTH'; END IF;
    IF p_decision NOT IN ('approved','rejected') THEN RETURN 'E_INVALID'; END IF;
    IF p_note IS NOT NULL AND length(p_note) > 1000 THEN RETURN 'E_INVALID'; END IF;
    UPDATE petitions p SET status = p_decision, advisor_id = aid, advisor_note = p_note, decided_at = now()
      FROM students s
     WHERE p.petition_id = p_petition AND p.status = 'open'
       AND s.student_id = p.student_id AND s.advisor_id = aid
    RETURNING p.student_id, p.course_code, p.kind, p.syllabus_id INTO pet;
    IF NOT FOUND THEN RETURN 'E_NOT_FOUND'; END IF;
    IF p_decision = 'approved' AND pet.kind = 'transfer_credit' THEN
        INSERT INTO transfer_credits (student_id, course_code, syllabus_id, external_code, equivalency, decided_by)
        SELECT pet.student_id, pet.course_code, y.syllabus_id, y.course_code,
               app.topic_equivalency(y.topics_covered, pet.course_code), aid
          FROM syllabi y WHERE y.syllabus_id = pet.syllabus_id
        ON CONFLICT (student_id, course_code) DO NOTHING;
    END IF;
    RETURN 'OK';
END $$;

-- ---------------------------------------------------------------- grants and row-level security
GRANT SELECT ON course_topics TO app_definer, dispatch_rw, advisor_rw;
GRANT SELECT ON topics TO app_definer;
GRANT SELECT ON syllabi TO app_definer;
GRANT SELECT, INSERT ON transfer_credits TO app_definer;
GRANT SELECT ON transfer_credits TO dispatch_rw, advisor_rw;
REVOKE ALL ON FUNCTION topic_equivalency(text[], text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION topic_equivalency(text[], text) TO app_definer, advisor_rw, dispatch_rw;
ALTER FUNCTION app_evaluate_transfer(bigint, text) OWNER TO app_definer;
REVOKE ALL ON FUNCTION app_evaluate_transfer(bigint, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app_evaluate_transfer(bigint, text) TO ingest_writer;

ALTER TABLE transfer_credits ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_transfer ON transfer_credits FOR SELECT TO dispatch_rw
    USING (student_id = app.current_student());
CREATE POLICY advisee_transfer ON transfer_credits FOR SELECT TO advisor_rw
    USING (student_id IN (SELECT student_id FROM app.students
                           WHERE advisor_id = nullif(current_setting('app.current_advisor_id', true), '')));

COMMIT;
