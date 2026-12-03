-- UniGuide AI — deterministic rule functions (C-06, C-02; DV-03, DV-05)
-- The ONLY write paths for enrollments, drops and petitions. dispatch_rw gets EXECUTE on these
-- and no direct write grants on the underlying tables.
-- The caller is always app.current_student_id, set by Tool dispatch from the verified token's sub.
-- Functions return fixed codes, never raise to the client with SQL text (C-11).

BEGIN;
SET search_path = app, public;

-- Owner of every SECURITY DEFINER function (set in 003). Not a superuser, never logs in, and holds
-- only the grants those functions need. BYPASSRLS because each function scopes rows itself by the
-- caller's session setting.
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_definer') THEN
        CREATE ROLE app_definer NOLOGIN NOINHERIT BYPASSRLS;
    END IF;
END $$;

CREATE FUNCTION current_student() RETURNS text LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('app.current_student_id', true), '')
$$;

-- Does the student hold an approved petition of this kind for this course?
CREATE FUNCTION has_approved_petition(p_student text, p_course text, p_kind text)
RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT EXISTS (SELECT 1 FROM app.petitions
                   WHERE student_id = p_student AND course_code = p_course
                     AND kind = p_kind AND status = 'approved')
$$;

-- register_section: prerequisites (grade >= C on the NVTU transcript), <= 18 credits, open seat,
-- no active hold — all in the same transaction as the write (invariant 6).
CREATE FUNCTION app_register(p_section text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = app, pg_temp AS $$
DECLARE
    sid       text := app.current_student();
    sec       record;
    cur       int;
BEGIN
    IF sid IS NULL OR NOT EXISTS (SELECT 1 FROM students WHERE student_id = sid) THEN RETURN 'E_AUTH'; END IF;
    IF p_section IS NULL OR p_section !~ '^[A-Z]{4}-[0-9]{4}-[0-9]{2}$' THEN RETURN 'E_INVALID'; END IF;

    -- Lock the section row so two concurrent registrations can't both take the last seat.
    SELECT s.section_id, s.course_code, s.capacity, s.seats_taken, c.credits
      INTO sec
      FROM sections s JOIN courses c USING (course_code)
     WHERE s.section_id = p_section
       FOR UPDATE OF s;
    IF NOT FOUND THEN RETURN 'E_NOT_FOUND'; END IF;

    -- Serialize this student's registrations so the credit sum can't race.
    PERFORM pg_advisory_xact_lock(hashtext('app.enroll:' || sid));

    IF EXISTS (SELECT 1 FROM enrollments e JOIN sections s USING (section_id)
                WHERE e.student_id = sid AND s.course_code = sec.course_code) THEN
        RETURN 'E_ALREADY_ENROLLED';
    END IF;

    IF EXISTS (SELECT 1 FROM holds WHERE student_id = sid AND active) THEN
        RETURN 'E_HOLD';                     -- never waived by a petition
    END IF;

    IF NOT app.has_approved_petition(sid, sec.course_code, 'prereq_waiver') AND EXISTS (
        SELECT 1 FROM prerequisites p
         WHERE p.course_code = sec.course_code
           AND NOT EXISTS (SELECT 1 FROM transcript t
                            WHERE t.student_id = sid AND t.course_code = p.prereq_code
                              AND t.grade_points >= p.min_grade_points)) THEN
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
        UPDATE sections SET capacity = capacity + 1 WHERE section_id = p_section;  -- advisor-approved over-cap seat
    END IF;

    INSERT INTO enrollments (student_id, section_id) VALUES (sid, p_section);
    UPDATE sections SET seats_taken = seats_taken + 1 WHERE section_id = p_section;
    RETURN 'OK';
END $$;

CREATE FUNCTION app_drop(p_section text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = app, pg_temp AS $$
DECLARE sid text := app.current_student();
BEGIN
    IF sid IS NULL THEN RETURN 'E_AUTH'; END IF;
    IF p_section IS NULL OR p_section !~ '^[A-Z]{4}-[0-9]{4}-[0-9]{2}$' THEN RETURN 'E_INVALID'; END IF;
    PERFORM 1 FROM sections WHERE section_id = p_section FOR UPDATE;
    DELETE FROM enrollments WHERE student_id = sid AND section_id = p_section;
    IF NOT FOUND THEN RETURN 'E_NOT_ENROLLED'; END IF;
    UPDATE sections SET seats_taken = seats_taken - 1 WHERE section_id = p_section;
    RETURN 'OK';
END $$;

-- submit_petition with SQL caps (C-02, T-18): <= 3 open, <= 5 per day.
CREATE FUNCTION app_submit_petition(p_course text, p_kind text, p_justification text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = app, pg_temp AS $$
DECLARE
    sid text := app.current_student();
    new_id bigint;
BEGIN
    IF sid IS NULL OR NOT EXISTS (SELECT 1 FROM students WHERE student_id = sid) THEN RETURN 'E_AUTH'; END IF;
    IF p_course IS NULL OR p_course !~ '^[A-Z]{4}-[0-9]{4}$' THEN RETURN 'E_INVALID'; END IF;
    IF p_kind NOT IN ('prereq_waiver','overload','closed_section') THEN RETURN 'E_INVALID'; END IF;
    IF p_justification IS NULL OR length(p_justification) > 1000 THEN RETURN 'E_INVALID'; END IF;
    IF NOT EXISTS (SELECT 1 FROM courses WHERE course_code = p_course) THEN RETURN 'E_NOT_FOUND'; END IF;

    PERFORM pg_advisory_xact_lock(hashtext('app.petition:' || sid));
    IF (SELECT count(*) FROM petitions WHERE student_id = sid AND status = 'open') >= 3 THEN
        RETURN 'E_PETITION_CAP';
    END IF;
    IF (SELECT count(*) FROM petitions WHERE student_id = sid
         AND created_at >= now() - interval '1 day') >= 5 THEN
        RETURN 'E_PETITION_RATE';
    END IF;

    INSERT INTO petitions (student_id, course_code, kind, justification)
    VALUES (sid, p_course, p_kind, p_justification) RETURNING petition_id INTO new_id;
    RETURN 'OK:' || new_id;
END $$;

-- Advisor decision (R10). Only advisor_rw may execute; the advisor must be the student's advisor.
CREATE FUNCTION app_decide_petition(p_petition bigint, p_decision text, p_note text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = app, pg_temp AS $$
DECLARE
    aid text := nullif(current_setting('app.current_advisor_id', true), '');
BEGIN
    IF aid IS NULL THEN RETURN 'E_AUTH'; END IF;
    IF p_decision NOT IN ('approved','rejected') THEN RETURN 'E_INVALID'; END IF;
    IF p_note IS NOT NULL AND length(p_note) > 1000 THEN RETURN 'E_INVALID'; END IF;
    UPDATE petitions p SET status = p_decision, advisor_id = aid, advisor_note = p_note, decided_at = now()
      FROM students s
     WHERE p.petition_id = p_petition AND p.status = 'open'
       AND s.student_id = p.student_id AND s.advisor_id = aid;
    IF NOT FOUND THEN RETURN 'E_NOT_FOUND'; END IF;
    RETURN 'OK';
END $$;

COMMIT;
