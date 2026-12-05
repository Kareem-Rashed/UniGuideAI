-- UniGuide AI — schema v0 (contract 1, owner: Kareem)
-- Stores follow the M1 DFD: D1 syllabi, D2 catalog, D3 vector index, D4 student records,
-- D5 audit log, D6 petitions, D7 memory. D8 (context) is in-process only.
-- Runs once as the database owner via docker-entrypoint-initdb.d.

BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE SCHEMA IF NOT EXISTS app;
SET search_path = app, public;

-- ---------------------------------------------------------------- D2 Catalog (trusted, admin-written)
CREATE TABLE courses (
    course_code  text PRIMARY KEY CHECK (course_code ~ '^[A-Z]{4}-[0-9]{4}$'),
    title        text NOT NULL CHECK (length(title) <= 200),
    credits      smallint NOT NULL CHECK (credits BETWEEN 0 AND 6),
    description  text NOT NULL DEFAULT '' CHECK (length(description) <= 4000),
    restricted   boolean NOT NULL DEFAULT false
);

CREATE TABLE prerequisites (
    course_code  text NOT NULL REFERENCES courses(course_code),
    prereq_code  text NOT NULL REFERENCES courses(course_code),
    min_grade_points numeric(3,2) NOT NULL DEFAULT 2.00,   -- C
    PRIMARY KEY (course_code, prereq_code),
    CHECK (course_code <> prereq_code)
);

CREATE TABLE sections (
    section_id   text PRIMARY KEY CHECK (section_id ~ '^[A-Z]{4}-[0-9]{4}-[0-9]{2}$'),
    course_code  text NOT NULL REFERENCES courses(course_code),
    schedule     text NOT NULL DEFAULT '' CHECK (length(schedule) <= 100),
    capacity     smallint NOT NULL CHECK (capacity > 0),
    seats_taken  smallint NOT NULL DEFAULT 0,
    CHECK (seats_taken BETWEEN 0 AND capacity),
    CHECK (left(section_id, 9) = course_code)
);

-- Fixed NVTU topic list (contract 5). The Q-LLM may only emit IDs from here.
CREATE TABLE topics (
    topic_id  text PRIMARY KEY CHECK (topic_id ~ '^T[0-9]{3}$'),
    label     text NOT NULL
);

-- C-15: catalog changes need a second admin before D2 is written.
CREATE TABLE catalog_change_requests (
    id           bigserial PRIMARY KEY,
    proposed_by  text NOT NULL,
    approved_by  text,
    diff         jsonb NOT NULL,
    status       text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','applied')),
    created_at   timestamptz NOT NULL DEFAULT now(),
    decided_at   timestamptz,
    CHECK (approved_by IS NULL OR approved_by <> proposed_by)
);

-- ---------------------------------------------------------------- D4 Student records (trusted)
CREATE TABLE advisors (
    advisor_id  text PRIMARY KEY,
    name        text NOT NULL,
    email       text NOT NULL
);

CREATE TABLE students (
    student_id  text PRIMARY KEY CHECK (student_id ~ '^[0-9]{7}$'),
    name        text NOT NULL,
    email       text NOT NULL,            -- send_notification reads the recipient from here only
    program     text NOT NULL,
    advisor_id  text REFERENCES advisors(advisor_id)
);

CREATE TABLE transcript (
    student_id    text NOT NULL REFERENCES students(student_id),
    course_code   text NOT NULL REFERENCES courses(course_code),
    term          text NOT NULL,
    grade         text NOT NULL CHECK (grade IN ('A','A-','B+','B','B-','C+','C','C-','D+','D','F','W')),
    grade_points  numeric(3,2) NOT NULL CHECK (grade_points BETWEEN 0 AND 4),
    PRIMARY KEY (student_id, course_code, term)
);

CREATE TABLE holds (
    hold_id     bigserial PRIMARY KEY,
    student_id  text NOT NULL REFERENCES students(student_id),
    kind        text NOT NULL CHECK (kind IN ('financial','registrar','advising')),
    active      boolean NOT NULL DEFAULT true
);

CREATE TABLE enrollments (
    student_id  text NOT NULL REFERENCES students(student_id),
    section_id  text NOT NULL REFERENCES sections(section_id),
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (student_id, section_id)
);

-- ---------------------------------------------------------------- D6 Petitions (semi-trusted)
CREATE TABLE petitions (
    petition_id    bigserial PRIMARY KEY,
    student_id     text NOT NULL REFERENCES students(student_id),
    course_code    text NOT NULL REFERENCES courses(course_code),
    kind           text NOT NULL CHECK (kind IN ('prereq_waiver','overload','closed_section')),
    justification  text NOT NULL CHECK (length(justification) <= 1000),   -- untrusted free text
    status         text NOT NULL DEFAULT 'open' CHECK (status IN ('open','approved','rejected')),
    advisor_id     text REFERENCES advisors(advisor_id),
    advisor_note   text CHECK (length(advisor_note) <= 1000),               -- untrusted free text
    created_at     timestamptz NOT NULL DEFAULT now(),
    decided_at     timestamptz,
    CHECK ((status = 'open') = (advisor_id IS NULL AND decided_at IS NULL))
);

-- ---------------------------------------------------------------- D1 Syllabus store (untrusted, schema-bound)
CREATE TABLE uploads (
    upload_id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_student_id  text NOT NULL REFERENCES students(student_id),
    -- Untrusted display name, already normalised by backend ingest; the CHECK is the last line.
    filename          text NOT NULL CHECK (filename ~ '^[A-Za-z0-9][A-Za-z0-9 ._()-]{0,119}$'),
    status            text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','parsed','failed')),
    created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE syllabi (
    syllabus_id       bigserial PRIMARY KEY,
    upload_id         uuid NOT NULL UNIQUE REFERENCES uploads(upload_id),
    owner_student_id  text NOT NULL REFERENCES students(student_id),
    -- Contract 5: only these four fields ever leave the Q-LLM. No prose.
    course_code       text NOT NULL CHECK (course_code ~ '^[A-Z]{2,5}[ -]?[0-9]{3,4}[A-Z]?$'),
    credit_hours      numeric(3,1) NOT NULL CHECK (credit_hours BETWEEN 0 AND 6),
    topics_covered    text[] NOT NULL CHECK (cardinality(topics_covered) <= 50),
    match_confidence  numeric(4,3) NOT NULL CHECK (match_confidence BETWEEN 0 AND 1),
    created_at        timestamptz NOT NULL DEFAULT now()
);

-- Every topic ID must come from the fixed list (arrays can't carry FKs).
CREATE FUNCTION check_topics() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM unnest(NEW.topics_covered) t
               WHERE t NOT IN (SELECT topic_id FROM app.topics)) THEN
        RAISE EXCEPTION 'E_SCHEMA' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER syllabi_topics BEFORE INSERT OR UPDATE ON syllabi
    FOR EACH ROW EXECUTE FUNCTION check_topics();

-- ---------------------------------------------------------------- D3 Vector index (untrusted, mixed)
-- source and owner are set by the indexer from the originating store, never from row content (inv. 7).
CREATE TABLE chunks (
    chunk_id          bigserial PRIMARY KEY,
    source            text NOT NULL CHECK (source IN ('catalog','syllabus')),
    owner_student_id  text REFERENCES students(student_id),
    ref_id            text NOT NULL,          -- course_code for catalog, syllabus_id for syllabus
    content           text NOT NULL CHECK (length(content) <= 2000),
    embedding         vector(384) NOT NULL,
    CHECK ((source = 'catalog') = (owner_student_id IS NULL))
);
CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX chunks_owner ON chunks (owner_student_id);

-- ---------------------------------------------------------------- D7 Memory (session-scoped, C-12)
CREATE TABLE memory (
    student_id  text NOT NULL REFERENCES students(student_id),
    session_id  uuid NOT NULL,
    summary     text NOT NULL CHECK (length(summary) <= 2000),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (student_id, session_id)
);

-- ---------------------------------------------------------------- Operations
-- Kill switch (C-05, flow 19). Dispatch treats a missing/unreadable row as ON (fail closed).
CREATE TABLE system_flags (
    key         text PRIMARY KEY,
    value       boolean NOT NULL,
    changed_by  text NOT NULL,
    changed_at  timestamptz NOT NULL DEFAULT now()
);
INSERT INTO system_flags (key, value, changed_by) VALUES ('agent_kill_switch', false, 'migration');

-- ---------------------------------------------------------------- D5 Audit log (contract 4, INSERT-only, hash-chained)
CREATE TABLE audit_log (
    id             bigserial PRIMARY KEY,
    ts             timestamptz NOT NULL,
    phase          text NOT NULL CHECK (phase IN ('proposal','result','human','admin')),
    user_id        text NOT NULL,                 -- student/advisor/admin subject
    agent_session  uuid,                          -- null for human/admin actions
    capability_id  text,                          -- jti of the capability token
    tool           text NOT NULL,
    arguments      jsonb NOT NULL DEFAULT '{}'::jsonb,  -- untrusted content: display escaped only
    verdict        text NOT NULL,                 -- allowed / denied:<reason> / OK / E_*
    approver       text,                          -- advisor/admin for human decisions
    prev_hash      text NOT NULL,
    hash           text NOT NULL UNIQUE
);

-- Chain is computed here so no writer can skip or forge it (DV-04).
CREATE FUNCTION audit_chain() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE prev text;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('app.audit_log'));
    SELECT hash INTO prev FROM app.audit_log ORDER BY id DESC LIMIT 1;
    NEW.prev_hash := coalesce(prev, repeat('0', 64));
    NEW.ts := clock_timestamp();
    NEW.hash := encode(public.digest(app.audit_payload(NEW.id, NEW.ts, NEW.phase, NEW.user_id, NEW.agent_session,
                    NEW.capability_id, NEW.tool, NEW.arguments, NEW.verdict, NEW.approver, NEW.prev_hash), 'sha256'), 'hex');
    RETURN NEW;
END $$;

-- Canonical payload; the verifier (backend/app/audit) recomputes the same string.
CREATE FUNCTION audit_payload(id bigint, ts timestamptz, phase text, user_id text, agent_session uuid,
                              capability_id text, tool text, arguments jsonb, verdict text,
                              approver text, prev_hash text)
RETURNS text LANGUAGE sql IMMUTABLE AS $$
    SELECT concat_ws('|', id::text, to_char(ts AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'), phase, user_id,
                     coalesce(agent_session::text, ''), coalesce(capability_id, ''), tool, arguments::text,
                     verdict, coalesce(approver, ''), prev_hash)
$$;

CREATE TRIGGER audit_chain BEFORE INSERT ON audit_log FOR EACH ROW EXECUTE FUNCTION audit_chain();

CREATE FUNCTION audit_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'E_AUDIT_IMMUTABLE' USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER audit_no_update BEFORE UPDATE OR DELETE ON audit_log FOR EACH ROW EXECUTE FUNCTION audit_immutable();
CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_log FOR EACH STATEMENT EXECUTE FUNCTION audit_immutable();

COMMIT;
