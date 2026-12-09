-- UniGuide AI — closest NVTU course for an uploaded syllabus (follows 008_transfer.sql). Owner: Kareem.
--
-- After an upload, the student is shown the NVTU courses whose topics the syllabus covers best and confirms
-- one; only then does app_evaluate_transfer() decide (credit at >= 70%, otherwise an advisor petition).
-- Read only: this function suggests, it never grants credit or files a petition. Like 008 it ranks by the
-- topic IDs from the Q-LLM's schema-bound output against our own course_topics list, never by syllabus text.
-- Courses the student already passed or already has transfer credit for are left out.

BEGIN;
SET search_path = app, public;

CREATE FUNCTION app_suggest_transfer(p_syllabus bigint)
RETURNS TABLE (course_code text, title text, credits int, equivalency numeric)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp AS $$
    SELECT c.course_code, c.title, c.credits::int, app.topic_equivalency(s.topics_covered, c.course_code) AS eq
      FROM app.syllabi s
      CROSS JOIN app.courses c
     WHERE s.syllabus_id = p_syllabus
       AND s.owner_student_id = app.current_student()          -- the caller's own syllabus only
       AND EXISTS (SELECT 1 FROM app.course_topics ct
                    WHERE ct.course_code = c.course_code AND ct.topic_id = ANY (s.topics_covered))
       AND NOT EXISTS (SELECT 1 FROM app.transfer_credits tc
                        WHERE tc.student_id = s.owner_student_id AND tc.course_code = c.course_code)
       AND NOT EXISTS (SELECT 1 FROM app.transcript t
                        WHERE t.student_id = s.owner_student_id AND t.course_code = c.course_code
                          AND t.grade NOT IN ('F', 'W'))
     ORDER BY eq DESC, c.course_code
     LIMIT 3
$$;

ALTER FUNCTION app_suggest_transfer(bigint) OWNER TO app_definer;
REVOKE ALL ON FUNCTION app_suggest_transfer(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app_suggest_transfer(bigint) TO ingest_writer;

COMMIT;
