from app.config import ADMIN_ID, DATABASE_URL
from app.ml import ml_embed_texts
import asyncio
import asyncpg
from datetime import date
import logging
import re
from pathlib import Path

db_pool: asyncpg.Pool | None = None
embedding_lock = asyncio.Lock()
STOP_WORDS = {
    "такое", "такой", "такая", "такие", "какой", "какая", "какие", "каком", "чего", "чему",
    "когда", "зачем", "почему", "который", "которая", "которые", "этого", "этот", "если",
    "можно", "нужно", "расскажи", "объясни", "чем", "между", "есть", "было", "будет",
}


async def db_connect():
    global db_pool
    if not DATABASE_URL:
        raise RuntimeError("Не задана переменная окружения DATABASE_URL")
    db_pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=10)

    await db_pool.execute("ALTER TABLE videos ADD COLUMN IF NOT EXISTS is_document boolean")
    # Базы, созданные старой схемой: message_id уникален только в пределах одного чата
    await db_pool.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_constraint
                       WHERE conname = 'videos_channel_message_id_key'
                         AND conrelid = 'videos'::regclass) THEN
                ALTER TABLE videos DROP CONSTRAINT videos_channel_message_id_key;
                ALTER TABLE videos ADD UNIQUE (uploaded_by, channel_message_id);
            END IF;
        END $$
    """)

    seed_path = Path(__file__).resolve().parents[2] / "sql" / "seed.sql"
    if seed_path.exists() and not await db_pool.fetchval("SELECT EXISTS (SELECT 1 FROM groups)"):
        seed_sql = seed_path.read_text(encoding="utf-8").strip()
        if seed_sql:
            async with db_pool.acquire() as conn:
                await conn.execute(seed_sql)


async def db_close():
    if db_pool is not None:
        await db_pool.close()


def _pool() -> asyncpg.Pool:
    if db_pool is None:
        raise RuntimeError("Соединение с PostgreSQL не инициализировано")
    return db_pool


def _timecode_to_seconds(timestamp) -> int:
    if isinstance(timestamp, (tuple, list)):
        timestamp = timestamp[0] if timestamp else None
    if timestamp is None:
        return 0
    return max(0, int(float(timestamp)))


def _format_timecode(seconds: int | None) -> str:
    if seconds is None:
        return "не определён"
    hours, remainder = divmod(max(0, int(seconds)), 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{secs:02}"


async def db_create_group(name: str) -> int:
    return await _pool().fetchval(
        "INSERT INTO groups (name) VALUES ($1) RETURNING id",
        name.strip(),
    )


async def db_find_group(group_name: str) -> dict | None:
    row = await _pool().fetchrow(
        "SELECT id, name FROM groups WHERE lower(name) = lower($1)",
        group_name.strip(),
    )
    return dict(row) if row else None


async def db_get_all_groups() -> list[dict]:
    rows = await _pool().fetch("SELECT id, name FROM groups ORDER BY name")
    return [dict(row) for row in rows]


async def db_update_group(group_id: int, new_name: str) -> bool:
    result = await _pool().execute(
        "UPDATE groups SET name = $2 WHERE id = $1",
        group_id, new_name.strip(),
    )
    return result == "UPDATE 1"


async def db_delete_group(group_id: int) -> bool:
    async with _pool().acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                "UPDATE users SET is_headman = false WHERE group_id = $1 AND is_headman = true",
                group_id,
            )
            result = await conn.execute(
                "DELETE FROM groups WHERE id = $1",
                group_id,
            )
            return result == "DELETE 1"


async def db_get_user_group(user_id: int) -> dict | None:
    row = await _pool().fetchrow(
        """SELECT g.id, g.name
           FROM users u
           JOIN groups g ON g.id = u.group_id
           WHERE u.user_id = $1""",
        user_id,
    )
    return dict(row) if row else None


async def db_register_user(user_id: int, username: str | None, full_name: str) -> None:
    await _pool().execute(
        """INSERT INTO users (user_id, username, full_name)
           VALUES ($1, $2, $3)
           ON CONFLICT (user_id) DO UPDATE
           SET username = EXCLUDED.username, full_name = EXCLUDED.full_name""",
        user_id, username, full_name,
    )


async def db_get_user(user_id: int) -> dict | None:
    row = await _pool().fetchrow(
        """SELECT user_id, username, full_name, is_headman, group_id, created_at
           FROM users WHERE user_id = $1""",
        user_id,
    )
    return dict(row) if row else None


async def db_find_user_by_username(username: str) -> dict | None:
    row = await _pool().fetchrow(
        """SELECT user_id, username, full_name, is_headman, group_id
           FROM users WHERE lower(username) = lower($1)""",
        username.lstrip("@"),
    )
    return dict(row) if row else None


async def db_is_headman(user_id: int) -> bool:
    return bool(await _pool().fetchval(
        "SELECT is_headman FROM users WHERE user_id = $1", user_id
    ))


async def db_user_has_upload_rights(user_id: int) -> bool:
    return user_id == ADMIN_ID or await db_is_headman(user_id)


async def db_set_user_group(user_id: int, group_id: int) -> None:
    async with _pool().acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                """UPDATE users
                   SET group_id = $2,
                       is_headman = CASE WHEN group_id IS DISTINCT FROM $2 THEN false ELSE is_headman END
                   WHERE user_id = $1""",
                user_id, group_id,
            )


async def db_grant_headman_rights(user_id: int) -> None:
    await _pool().execute(
        "UPDATE users SET is_headman = true WHERE user_id = $1", user_id
    )
    logging.info("Права старосты выданы пользователю %s", user_id)


async def db_revoke_headman_rights(user_id: int) -> None:
    await _pool().execute(
        "UPDATE users SET is_headman = false WHERE user_id = $1", user_id
    )
    logging.info("Права старосты сняты у пользователя %s", user_id)


async def db_delete_user(user_id: int) -> bool:
    result = await _pool().execute(
        "DELETE FROM users WHERE user_id = $1", user_id
    )
    return result == "DELETE 1"


async def db_create_subject(group_id: int, name: str) -> int:
    return await _pool().fetchval(
        "INSERT INTO subjects (group_id, name) VALUES ($1, $2) RETURNING id",
        group_id, name.strip(),
    )


async def db_get_subjects(group_id: int) -> list[dict]:
    rows = await _pool().fetch(
        "SELECT id, name FROM subjects WHERE group_id = $1 ORDER BY name",
        group_id,
    )
    return [dict(row) for row in rows]


async def db_get_subject(subject_id: int) -> dict | None:
    row = await _pool().fetchrow(
        "SELECT id, group_id, name FROM subjects WHERE id = $1",
        subject_id,
    )
    return dict(row) if row else None


async def db_update_subject(subject_id: int, new_name: str) -> bool:
    result = await _pool().execute(
        "UPDATE subjects SET name = $2 WHERE id = $1",
        subject_id, new_name.strip(),
    )
    return result == "UPDATE 1"


async def db_delete_subject(subject_id: int) -> bool:
    result = await _pool().execute(
        "DELETE FROM subjects WHERE id = $1",
        subject_id,
    )
    return result == "DELETE 1"


async def db_save_video(
    group_id: int, subject_id: int, kind: str, title: str,
    lecture_date: date, file_id: str, uploaded_by: int,
    channel_message_id: int, is_document: bool,
) -> int:
    return await _pool().fetchval(
        """INSERT INTO videos
           (subject_id, kind, title, lecture_date,
            channel_message_id, file_id, uploaded_by, processing_status, is_document)
           SELECT s.id, $3, $4, $5, $8, $6, $7, 'pending', $9
           FROM subjects s
           WHERE s.id = $2 AND s.group_id = $1
           RETURNING id""",
        group_id, subject_id, kind, title, lecture_date,
        file_id, uploaded_by, channel_message_id, is_document,
    )


async def db_get_video(video_id: int) -> dict | None:
    row = await _pool().fetchrow(
        """SELECT v.id, s.group_id, v.subject_id, v.kind, v.title, v.lecture_date,
                  v.channel_message_id, v.file_id, v.is_document, v.uploaded_by, v.processing_status, v.created_at
           FROM videos v
           JOIN subjects s ON s.id = v.subject_id
           WHERE v.id = $1""",
        video_id,
    )
    return dict(row) if row else None


async def db_set_video_status(video_id: int, status: str) -> None:
    await _pool().execute(
        "UPDATE videos SET processing_status = $2 WHERE id = $1",
        video_id, status,
    )


async def db_update_video_file_id(video_id: int, file_id: str) -> None:
    await _pool().execute(
        "UPDATE videos SET file_id = $2, is_document = false WHERE id = $1",
        video_id, file_id,
    )


async def db_update_video(
    video_id: int,
    title: str | None = None,
    kind: str | None = None,
    lecture_date: date | None = None,
) -> bool:
    result = await _pool().execute(
        """UPDATE videos
           SET title = COALESCE($2, title),
               kind = COALESCE($3, kind),
               lecture_date = COALESCE($4, lecture_date)
           WHERE id = $1""",
        video_id, title, kind, lecture_date,
    )
    return result == "UPDATE 1"


async def db_delete_video(video_id: int) -> bool:
    result = await _pool().execute(
        "DELETE FROM videos WHERE id = $1",
        video_id,
    )
    return result == "DELETE 1"


async def db_save_note(
    subject_id: int, video_id: int | None, lecture_date: date,
    title: str, text: str, url: str | None = None,
) -> int:
    return await _pool().fetchval(
        """INSERT INTO notes (subject_id, video_id, lecture_date, title, text, url)
           VALUES ($1, $2, $3, $4, $5, $6)
           RETURNING id""",
        subject_id, video_id, lecture_date, title, text, url,
    )


async def db_get_note(note_id: int) -> dict | None:
    row = await _pool().fetchrow(
        """SELECT id, subject_id, video_id, title, text, url, lecture_date, created_at
           FROM notes WHERE id = $1""",
        note_id,
    )
    return dict(row) if row else None


async def db_get_group_notes_subquery(group_id: int) -> list[dict]:
    # Вложенный SELECT
    rows = await _pool().fetch(
        """SELECT id, subject_id, title, lecture_date, url
           FROM notes
           WHERE subject_id IN (
               SELECT id FROM subjects WHERE group_id = $1
           )
           ORDER BY lecture_date DESC, id DESC""",
        group_id,
    )
    return [dict(row) for row in rows]


async def db_update_note(
    note_id: int,
    title: str | None = None,
    text: str | None = None,
    lecture_date: date | None = None,
    url: str | None = None,
) -> bool:
    result = await _pool().execute(
        """UPDATE notes
           SET title = COALESCE($2, title),
               text = COALESCE($3, text),
               lecture_date = COALESCE($4, lecture_date),
               url = COALESCE($5, url)
           WHERE id = $1""",
        note_id, title, text, lecture_date, url,
    )
    return result == "UPDATE 1"


async def db_delete_note(note_id: int) -> bool:
    result = await _pool().execute(
        "DELETE FROM notes WHERE id = $1",
        note_id,
    )
    return result == "DELETE 1"


def _unique_titles(items: list[dict]) -> list[dict]:
    used = set()
    for item in items:
        title, number = item["title"], 1
        while title in used:
            number += 1
            title = f"{item['title']} #{number}"
        used.add(title)
        item["title"] = title
    return items


async def db_get_dates(group_id: int, subject_id: int, kind: str) -> list[dict]:
    kind_labels = {
        "lecture": "Лекция",
        "practice": "Практика",
        "seminar": "Семинар",
        "other": "Другое",
    }
    if kind == "lectures":
        rows = await _pool().fetch(
            """SELECT v.id, v.title, v.lecture_date, v.kind
               FROM videos v
               JOIN subjects s ON s.id = v.subject_id
               WHERE s.group_id = $1 AND v.subject_id = $2
               ORDER BY v.lecture_date, v.id""",
            group_id, subject_id,
        )
        return _unique_titles([
            {
                "id": r["id"],
                "title": f"{r['lecture_date']:%d.%m.%Y} - {r['title']} ({kind_labels.get(r['kind'], r['kind'])})",
            }
            for r in rows
        ])

    rows = await _pool().fetch(
        """SELECT n.id, n.title, n.lecture_date
           FROM notes n
           JOIN subjects s ON s.id = n.subject_id
           WHERE s.group_id = $1 AND n.subject_id = $2
           ORDER BY n.lecture_date, n.id""",
        group_id, subject_id,
    )
    return _unique_titles([
        {"id": r["id"], "title": f"{r['lecture_date']:%d.%m.%Y} - {r['title']}"}
        for r in rows
    ])

async def db_save_fragments(video_id: int, subject_id: int, chunks: list[dict]) -> None:
    texts = [chunk.get("text", "").strip() for chunk in chunks]
    valid = [(chunk, text) for chunk, text in zip(chunks, texts) if text]
    if not valid:
        return
    async with embedding_lock:
        vectors = await ml_embed_texts([text for _, text in valid])
    async with _pool().acquire() as conn:
        async with conn.transaction():
            await conn.executemany(
                """INSERT INTO lecture_fragments
                   (video_id, timecode, text, embedding)
                   VALUES ($1, $2, $3, $4::vector(768))""",
                [
                    (
                        video_id,
                        _timecode_to_seconds(chunk.get("timestamp")),
                        text,
                        "[" + ",".join(str(float(x)) for x in vector) + "]",
                    )
                    for (chunk, text), vector in zip(valid, vectors, strict=True)
                ],
            )


async def db_search_fragments(group_id: int, subject_id: int, question: str) -> list[dict]:
    if not question.strip():
        return []
    videos = await _pool().fetchval(
        """SELECT count(*)
           FROM videos v
           JOIN subjects s ON s.id = v.subject_id
           WHERE s.group_id = $1 AND v.subject_id = $2""",
        group_id, subject_id,
    )
    if not videos:
        return []
    async with embedding_lock:
        query_vector, = await ml_embed_texts([question], is_query=True)
    vector_literal = "[" + ",".join(str(float(x)) for x in query_vector) + "]"
    # Объединение трёх таблиц через WHERE
    rows = await _pool().fetch(
        """SELECT lf.text, v.id AS video_id, v.title, v.lecture_date,
                  v.file_id, v.is_document, v.kind, lf.timecode,
                  lf.embedding <=> $3::vector(768) AS distance
           FROM lecture_fragments lf
           JOIN videos v ON v.id = lf.video_id
           JOIN subjects s ON s.id = v.subject_id
           WHERE v.subject_id = $2 AND s.group_id = $1
           ORDER BY lf.embedding <=> $3::vector(768)
           LIMIT 30""",
        group_id, subject_id, vector_literal,
    )
    results: dict[str, dict] = {}
    for row in rows:
        text = row["text"].strip()
        if not text:
            continue
        if text not in results:
            if len(results) >= 5:
                continue
            results[text] = {"text": text, "locations": []}
        results[text]["locations"].append({
            "video_id": row["video_id"],
            "file_id": row["file_id"],
            "is_document": row["is_document"],
            "kind": row["kind"],
            "title": row["title"],
            "lecture_date": row["lecture_date"].strftime("%d.%m.%Y"),
            "timecode": _format_timecode(row["timecode"]),
        })
    return list(results.values())


async def db_get_fragments_where_three_tables(group_id: int, term: str) -> list[dict]:
    # объединение 4 таблиц через WHERE
    rows = await _pool().fetch(
        """SELECT lf.id, lf.timecode, lf.text AS fragment_text,
                  v.id AS video_id, v.file_id, v.is_document, v.kind, v.lecture_date,
                  v.title AS video_title, s.name AS subject_name
           FROM lecture_fragments lf, videos v, subjects s, groups g
           WHERE lf.video_id = v.id
             AND v.subject_id = s.id
             AND s.group_id = g.id
             AND g.id = $1
             AND lf.text ILIKE '%' || $2 || '%'
           ORDER BY v.lecture_date DESC, lf.timecode ASC
           LIMIT 20""",
        group_id, term.strip(),
    )
    return [
        {**dict(row), "timecode": _format_timecode(row["timecode"])}
        for row in rows
    ]


def _search_words(question: str) -> list[str]:
    words = re.findall(r"\w+", question.lower())
    return list(dict.fromkeys(w for w in words if len(w) > 3 and w not in STOP_WORDS))


async def db_search_words(group_id: int, subject_id: int, question: str) -> list[dict]:
    words = _search_words(question)
    if not words:
        return []
    rows = await _pool().fetch(
        """SELECT lf.id, lf.timecode, lf.text AS fragment_text,
                  v.id AS video_id, v.file_id, v.is_document, v.kind, v.lecture_date,
                  v.title AS video_title, s.name AS subject_name
           FROM lecture_fragments lf
           JOIN videos v ON v.id = lf.video_id
           JOIN subjects s ON s.id = v.subject_id
           CROSS JOIN LATERAL (
               SELECT count(*) AS hits
               FROM unnest($3::text[]) AS w
               WHERE strpos(lower(lf.text), w) > 0
           ) m
           WHERE s.group_id = $1 AND s.id = $2 AND m.hits > 0
           ORDER BY m.hits DESC, v.lecture_date DESC, lf.timecode
           LIMIT 20""",
        group_id, subject_id, words,
    )
    return [
        {**dict(row), "timecode": _format_timecode(row["timecode"])}
        for row in rows
    ]


async def db_delete_fragments_by_video(video_id: int) -> int:
    result = await _pool().execute(
        "DELETE FROM lecture_fragments WHERE video_id = $1",
        video_id,
    )
    return int(result.split()[-1])


async def db_get_group_subjects_stats(group_id: int) -> list[dict]:
    # Агрегатные функции COUNT, MAX и группировка GROUP BY
    rows = await _pool().fetch(
        """SELECT s.id AS subject_id,
                  s.name AS subject_name,
                  COUNT(DISTINCT v.id) AS videos_count,
                  COUNT(DISTINCT n.id) AS notes_count,
                  MAX(v.lecture_date) AS last_lecture_date
           FROM subjects s
           LEFT JOIN videos v ON v.subject_id = s.id
           LEFT JOIN notes n ON n.subject_id = s.id
           WHERE s.group_id = $1
           GROUP BY s.id, s.name
           ORDER BY s.name ASC""",
        group_id,
    )
    return [dict(row) for row in rows]


async def db_get_rules(group_id: int, subject_id: int) -> str | None:
    return await _pool().fetchval(
        """SELECT r.text
           FROM rules r
           JOIN subjects s ON s.id = r.subject_id
           WHERE s.group_id = $1 AND r.subject_id = $2""",
        group_id, subject_id,
    )


async def db_set_rules(group_id: int, subject_id: int, text: str, updated_by: int) -> None:
    # Триггер trg_rules_updated_at
    await _pool().execute(
        """INSERT INTO rules (subject_id, text, updated_by)
           SELECT s.id, $3, $4
           FROM subjects s
           WHERE s.id = $2 AND s.group_id = $1
           ON CONFLICT (subject_id)
           DO UPDATE SET text = EXCLUDED.text,
                         updated_by = EXCLUDED.updated_by""",
        group_id, subject_id, text, updated_by,
    )


async def db_delete_rules(group_id: int, subject_id: int) -> bool:
    result = await _pool().execute(
        """DELETE FROM rules r
           USING subjects s
           WHERE r.subject_id = s.id AND s.group_id = $1 AND r.subject_id = $2""",
        group_id, subject_id,
    )
    return result == "DELETE 1"


async def db_save_headman_request(user_id: int, data: str) -> int:
    return await _pool().fetchval(
        "INSERT INTO headman_requests (user_id, comment) VALUES ($1, $2) RETURNING id",
        user_id, data,
    )


async def db_get_pending_headman_requests() -> list[dict]:
    rows = await _pool().fetch(
        """SELECT hr.id, hr.user_id, u.username, u.full_name, u.group_id, hr.comment, hr.created_at
           FROM headman_requests hr
           JOIN users u ON u.user_id = hr.user_id
           WHERE hr.status = 'pending'
           ORDER BY hr.created_at ASC"""
    )
    return [dict(row) for row in rows]


async def db_decide_headman_request(request_id: int, approved: bool) -> int | None:
    # Вызов процедуры proc_decide_headman_request через CALL
    return await _pool().fetchval(
        "CALL proc_decide_headman_request($1, $2, NULL)",
        request_id, approved,
    )


async def db_delete_headman_request(request_id: int) -> bool:
    result = await _pool().execute(
        "DELETE FROM headman_requests WHERE id = $1",
        request_id,
    )
    return result == "DELETE 1"


async def db_save_pending_question(user_id: int, question: str, admin_message_id: int) -> int:
    return await _pool().fetchval(
        """INSERT INTO user_questions (user_id, question, admin_message_id)
           VALUES ($1, $2, $3) RETURNING id""",
        user_id, question, admin_message_id,
    )


async def db_get_pending_question(admin_message_id: int) -> dict | None:
    row = await _pool().fetchrow(
        """SELECT id, user_id, question, admin_message_id
           FROM user_questions
           WHERE admin_message_id = $1 AND status = 'pending'""",
        admin_message_id,
    )
    return dict(row) if row else None


async def db_answer_question(question_id: int, answer: str, publish: bool) -> None:
    async with _pool().acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """UPDATE user_questions
                   SET answer = $2, status = 'answered', answered_at = now(),
                       is_published = $3
                   WHERE id = $1 AND status = 'pending'
                   RETURNING question""",
                question_id, answer, publish,
            )
            if row is None:
                raise ValueError("Вопрос уже обработан или не найден")
            if publish:
                await conn.execute(
                    """INSERT INTO faq (question_id, question, answer)
                       VALUES ($1, $2, $3)
                       ON CONFLICT (question) DO UPDATE
                       SET answer = EXCLUDED.answer, question_id = EXCLUDED.question_id""",
                    question_id, row["question"], answer,
                )


async def db_close_question(question_id: int) -> bool:
    result = await _pool().execute(
        "UPDATE user_questions SET status = 'closed' WHERE id = $1",
        question_id,
    )
    return result == "UPDATE 1"


async def db_delete_question(question_id: int) -> bool:
    result = await _pool().execute(
        "DELETE FROM user_questions WHERE id = $1",
        question_id,
    )
    return result == "DELETE 1"


async def db_create_faq(question: str, answer: str) -> int:
    return await _pool().fetchval(
        "INSERT INTO faq (question, answer) VALUES ($1, $2) RETURNING id",
        question.strip(), answer.strip(),
    )


async def db_get_faq() -> list[dict]:
    rows = await _pool().fetch(
        "SELECT id, question AS q, answer AS a FROM faq ORDER BY created_at, id"
    )
    return [dict(row) for row in rows]


async def db_update_faq(faq_id: int, question: str | None = None, answer: str | None = None) -> bool:
    result = await _pool().execute(
        """UPDATE faq
           SET question = COALESCE($2, question),
               answer = COALESCE($3, answer)
           WHERE id = $1""",
        faq_id, question, answer,
    )
    return result == "UPDATE 1"


async def db_delete_faq(faq_id: int) -> bool:
    result = await _pool().execute(
        "DELETE FROM faq WHERE id = $1",
        faq_id,
    )
    return result == "DELETE 1"
