BEGIN;

CREATE TABLE users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    telegram_id bigint NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE subjects (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name text NOT NULL CHECK (name ~ '[^[:space:]]'),
    UNIQUE (user_id, name)
);

CREATE TABLE lectures (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    subject_id bigint NOT NULL REFERENCES subjects (id) ON DELETE CASCADE,
    title text NOT NULL CHECK (title ~ '[^[:space:]]'),
    content text NOT NULL CHECK (content ~ '[^[:space:]]'),
    source_type text NOT NULL CHECK (source_type IN ('text', 'video')),
    content_version bigint NOT NULL DEFAULT 1 CHECK (content_version > 0),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE summaries (
    lecture_id bigint PRIMARY KEY REFERENCES lectures (id) ON DELETE CASCADE,
    content text NOT NULL CHECK (content ~ '[^[:space:]]'),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- UNIQUE (user_id, name) already indexes subjects by user_id.
CREATE INDEX lectures_subject_id_idx ON lectures (subject_id);

CREATE FUNCTION update_lecture_metadata()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := clock_timestamp();
    NEW.content_version := OLD.content_version;

    IF NEW.content IS DISTINCT FROM OLD.content THEN
        NEW.content_version := OLD.content_version + 1;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER lectures_update_metadata
BEFORE UPDATE ON lectures
FOR EACH ROW
EXECUTE FUNCTION update_lecture_metadata();

CREATE FUNCTION delete_outdated_summary()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    DELETE FROM summaries WHERE lecture_id = NEW.id;
    RETURN NULL;
END;
$$;

CREATE TRIGGER lectures_delete_outdated_summary
AFTER UPDATE ON lectures
FOR EACH ROW
WHEN (OLD.content IS DISTINCT FROM NEW.content)
EXECUTE FUNCTION delete_outdated_summary();

-- Pass the content_version read with the lecture text before generating a summary.
CREATE PROCEDURE save_summary(
    p_telegram_id bigint,
    p_lecture_id bigint,
    p_content_version bigint,
    p_summary text
)
LANGUAGE plpgsql
AS $$
DECLARE
    current_content_version bigint;
BEGIN
    -- Hold the row lock until the summary is saved so a concurrent edit cannot
    -- invalidate the version between the check and the write.
    SELECT l.content_version
    INTO current_content_version
    FROM lectures AS l
    JOIN subjects AS s ON s.id = l.subject_id
    JOIN users AS u ON u.id = s.user_id
    WHERE l.id = p_lecture_id AND u.telegram_id = p_telegram_id
    FOR UPDATE OF l;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Lecture not found for this user';
    END IF;

    IF p_content_version IS DISTINCT FROM current_content_version THEN
        RAISE EXCEPTION 'Lecture text changed during summary generation';
    END IF;

    INSERT INTO summaries (lecture_id, content)
    VALUES (p_lecture_id, p_summary)
    ON CONFLICT (lecture_id) DO UPDATE
    SET content = EXCLUDED.content,
        created_at = clock_timestamp();
END;
$$;

COMMIT;
