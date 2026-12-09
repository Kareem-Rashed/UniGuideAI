-- UniGuide AI — automatic transfer credit needs overlap in both directions (follows 008, 009).
--
-- 008 credited a course when the syllabus covered >= 70% of the NVTU course's topics (coverage). That only asks
-- "how much of the NVTU course is covered?", so a course with a short topic list was credited by any syllabus
-- that touched it once: NET 105 (networking; topics T001, T005, T007, T020, T035) covered ENGL-2101 Technical
-- Writing's only topic (T035) and was credited 100% automatically.
--
-- Now both must hold for automatic credit (decided_by 'policy'):
--   coverage = |shared topics| / |NVTU course topics|     >= 0.70   (unchanged)
--   focus    = |shared topics| / |syllabus topics|        >= 0.70   (new: the external course is mainly about it)
--   and external credit hours >= NVTU credits                        (unchanged)
-- Anything else becomes a transfer_credit petition for the advisor, as before. NET 105 -> ENGL-2101 is now
-- coverage 1.000, focus 0.200 -> petition; CYB 220 -> CSCE-3401 stays coverage 0.857, focus 1.000 -> credited.
--
-- Result strings gain focus as the LAST field, so positional readers keep working:
--   'OK:CREDITED:<coverage>:<focus>'   'OK:PETITION:<petition_id>:<coverage>:<focus>'
-- Both ratios use only the Q-LLM's schema-bound topic IDs and our own course_topics list, never syllabus text.
-- Residual: focus trusts the extracted topic list; a syllabus that under-reports its topics overstates focus
-- (report §8). The advisor path is unchanged.

BEGIN;
SET search_path = app, public;

CREATE FUNCTION topic_focus(p_topics text[], p_course text) RETURNS numeric
LANGUAGE sql STABLE SET search_path = app, pg_temp AS $$
    SELECT CASE WHEN count(*) = 0 THEN 0::numeric
                ELSE round((count(*) FILTER (WHERE EXISTS (SELECT 1 FROM app.course_topics ct
                                                            WHERE ct.course_code = p_course AND ct.topic_id = t)))::numeric
                           / count(*), 3) END
      FROM (SELECT DISTINCT unnest(p_topics) AS t) s
$$;
REVOKE ALL ON FUNCTION topic_focus(text[], text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION topic_focus(text[], text) TO app_definer, advisor_rw, dispatch_rw;

CREATE OR REPLACE FUNCTION app_evaluate_transfer(p_syllabus bigint, p_course text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = app, pg_temp AS $$
DECLARE
    sid      text := app.current_student();
    syl      record;
    crs      record;
    total    int;
    equiv    numeric;
    focus    numeric;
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
    focus := app.topic_focus(syl.topics_covered, p_course);

    IF total > 0 AND equiv >= 0.70 AND focus >= 0.70 AND syl.credit_hours >= crs.credits THEN
        INSERT INTO transfer_credits (student_id, course_code, syllabus_id, external_code, equivalency, decided_by)
        VALUES (sid, p_course, syl.syllabus_id, syl.course_code, equiv, 'policy');
        RETURN 'OK:CREDITED:' || equiv || ':' || focus;
    END IF;

    -- Not automatic: one open transfer petition per course; the usual petition caps apply.
    SELECT petition_id INTO pid FROM petitions
     WHERE student_id = sid AND course_code = p_course AND kind = 'transfer_credit' AND status = 'open';
    IF FOUND THEN RETURN 'OK:PETITION:' || pid || ':' || equiv || ':' || focus; END IF;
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
        WHEN focus < 0.70 THEN format('only %s%% of the external course''s topics belong to this course, below the 70%% '
                                      'automatic threshold', round(focus * 100))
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
    RETURN 'OK:PETITION:' || pid || ':' || equiv || ':' || focus;
END $$;

-- Suggestions (009) report focus too, so the picker can say truthfully which choice is automatic.
-- The result type changes, so the function is dropped and recreated with the same grants.
DROP FUNCTION app_suggest_transfer(bigint);
CREATE FUNCTION app_suggest_transfer(p_syllabus bigint)
RETURNS TABLE (course_code text, title text, credits int, equivalency numeric, focus numeric)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp AS $$
    SELECT x.course_code, x.title, x.credits, x.eq, x.fo
      FROM (SELECT c.course_code, c.title, c.credits::int AS credits,
                   app.topic_equivalency(s.topics_covered, c.course_code) AS eq,
                   app.topic_focus(s.topics_covered, c.course_code) AS fo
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
                                  AND t.grade NOT IN ('F', 'W'))) x
     ORDER BY least(x.eq, x.fo) DESC, x.eq DESC, x.course_code   -- best two-way match first
     LIMIT 3
$$;
ALTER FUNCTION app_suggest_transfer(bigint) OWNER TO app_definer;
REVOKE ALL ON FUNCTION app_suggest_transfer(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app_suggest_transfer(bigint) TO ingest_writer;

COMMIT;
