from app.config import ADMIN_ID, DATABASE_URL
from app.ml.pipeline import ml_embed_texts
import asyncio
import asyncpg
from datetime import date
import logging
from pathlib import Path

db_pool: asyncpg.Pool | None = None
embedding_lock = asyncio.Lock()

async def db_connect():
    global db_pool
    if not DATABASE_URL:
        raise RuntimeError("Не задана переменная окружения DATABASE_URL")
    db_pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=10)

    seed_path = Path(__file__).resolve().parents[2] / "sql" / "seed.sql"
    if seed_path.exists():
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


def _timecode(timestamp) -> str:
    if isinstance(timestamp, (tuple, list)):
        timestamp = timestamp[0] if timestamp else None
    if timestamp is None:
        return "не определён"
    seconds = max(0, int(float(timestamp)))
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


async def db_find_group(group_name: str) -> dict | None:
    row = await _pool().fetchrow(
        "SELECT id, name FROM groups WHERE lower(name) = lower($1)",
        group_name.strip(),
    )
    return dict(row) if row else None


async def db_set_user_group(user_id: int, group_id: int) -> None:
    await _pool().execute(
        "UPDATE users SET group_id = $2 WHERE user_id = $1", user_id, group_id
    )


async def db_get_faq() -> list[dict]:
    rows = await _pool().fetch(
        "SELECT id, question AS q, answer AS a FROM faq ORDER BY created_at, id"
    )
    return [dict(row) for row in rows]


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
                    "INSERT INTO faq (question, answer) VALUES ($1, $2)",
                    row["question"], answer,
                )


async def db_get_subjects(group_id: int) -> list[dict]:
    rows = await _pool().fetch(
        "SELECT id, name FROM subjects WHERE group_id = $1 ORDER BY name",
        group_id,
    )
    return [dict(row) for row in rows]


async def db_get_rules(group_id: int, subject_id: int) -> str | None:
    return await _pool().fetchval(
        "SELECT text FROM rules WHERE group_id = $1 AND subject_id = $2",
        group_id, subject_id,
    )


async def db_set_rules(group_id: int, subject_id: int, text: str, updated_by: int) -> None:
    await _pool().execute(
        """INSERT INTO rules (group_id, subject_id, text, updated_by)
           SELECT $1, s.id, $3, $4
           FROM subjects s
           WHERE s.id = $2 AND s.group_id = $1
           ON CONFLICT (group_id, subject_id)
           DO UPDATE SET text = EXCLUDED.text,
                         updated_by = EXCLUDED.updated_by,
                         updated_at = now()""",
        group_id, subject_id, text, updated_by,
    )


async def db_register_user(user_id: int, username: str | None, full_name: str) -> None:
    await _pool().execute(
        """INSERT INTO users (user_id, username, full_name)
           VALUES ($1, $2, $3)
           ON CONFLICT (user_id) DO UPDATE
           SET username = EXCLUDED.username, full_name = EXCLUDED.full_name""",
        user_id, username, full_name,
    )


async def db_find_user_by_username(username: str) -> dict | None:
    row = await _pool().fetchrow(
        """SELECT user_id, username, full_name, is_headman
           FROM users WHERE lower(username) = lower($1)""",
        username.lstrip("@"),
    )
    return dict(row) if row else None


async def db_is_headman(user_id: int) -> bool:
    return bool(await _pool().fetchval(
        "SELECT is_headman FROM users WHERE user_id = $1", user_id
    ))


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


async def db_save_headman_request(user_id: int, data: str) -> int:
    return await _pool().fetchval(
        "INSERT INTO headman_requests (user_id, data) VALUES ($1, $2) RETURNING id",
        user_id, data,
    )


async def db_decide_headman_request(request_id: int, approved: bool) -> int | None:
    status = "approved" if approved else "rejected"
    async with _pool().acquire() as conn:
        async with conn.transaction():
            user_id = await conn.fetchval(
                """UPDATE headman_requests
                   SET status = $2, decided_at = now()
                   WHERE id = $1 AND status = 'pending'
                   RETURNING user_id""",
                request_id, status,
            )
            if user_id is not None and approved:
                await conn.execute(
                    "UPDATE users SET is_headman = true WHERE user_id = $1", user_id
                )
            return user_id


async def db_user_has_upload_rights(user_id: int) -> bool:
    return user_id == ADMIN_ID or await db_is_headman(user_id)


async def db_save_video(
    group_id: int, subject_id: int, kind: str, title: str,
    lecture_date: date, file_id: str, uploaded_by: int,
    channel_message_id: int,
) -> int:
    return await _pool().fetchval(
        """INSERT INTO videos
           (group_id, subject_id, kind, title, lecture_date,
            channel_message_id, file_id, uploaded_by, processing_status)
           SELECT $1, s.id, $3, $4, $5, $8, $6, $7, 'pending'
           FROM subjects s
           WHERE s.id = $2 AND s.group_id = $1
           RETURNING id""",
        group_id, subject_id, kind, title, lecture_date,
        file_id, uploaded_by, channel_message_id,
    )


async def db_set_video_status(video_id: int, status: str) -> None:
    await _pool().execute(
        "UPDATE videos SET processing_status = $2 WHERE id = $1",
        video_id, status,
    )


async def db_save_fragments(video_id: int, subject_id: int, chunks: list[dict]) -> None:
    texts = [chunk.get("text", "").strip() for chunk in chunks]
    valid = [(chunk, text) for chunk, text in zip(chunks, texts) if text]
    if not valid:
        return
    async with embedding_lock:
        vectors = await asyncio.to_thread(
            ml_embed_texts, [text for _, text in valid]
        )
    async with _pool().acquire() as conn:
        async with conn.transaction():
            await conn.executemany(
                """INSERT INTO lecture_fragments
                   (video_id, subject_id, timecode, text, embedding)
                   VALUES ($1, $2, $3, $4, $5::vector)""",
                [
                    (
                        video_id, subject_id,
                        _timecode(chunk.get("timestamp")),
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
        "SELECT count(*) FROM videos WHERE group_id = $1 AND subject_id = $2",
        group_id, subject_id,
    )
    if not videos:
        return []
    async with embedding_lock:
        query_vector, = await asyncio.to_thread(
            ml_embed_texts, [question], is_query=True
        )
    vector_literal = "[" + ",".join(str(float(x)) for x in query_vector) + "]"
    rows = await _pool().fetch(
        """SELECT lf.text, v.title, v.lecture_date, lf.timecode,
                  lf.embedding <=> $3::vector AS distance
           FROM lecture_fragments lf
           JOIN videos v ON v.id = lf.video_id
           WHERE lf.subject_id = $2 AND v.group_id = $1
             AND lf.embedding IS NOT NULL
           ORDER BY lf.embedding <=> $3::vector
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
            "title": row["title"],
            "lecture_date": row["lecture_date"].strftime("%d.%m.%Y"),
            "timecode": row["timecode"],
        })
    return list(results.values())


async def db_get_dates(group_id: int, subject_id: int, kind: str) -> list[dict]:
    if kind == "lectures":
        rows = await _pool().fetch(
            """SELECT id, title, lecture_date, kind
               FROM videos WHERE group_id = $1 AND subject_id = $2
               ORDER BY lecture_date, id""",
            group_id, subject_id,
        )
        return [
            {"id": r["id"], "title":
             f"{r['lecture_date']:%d.%m.%Y} - {r['title']} ({r['kind']})"}
            for r in rows
        ]
    rows = await _pool().fetch(
        """SELECT n.id, n.title, n.lecture_date
           FROM notes n
           JOIN subjects s ON s.id = n.subject_id
           WHERE s.group_id = $1 AND n.subject_id = $2
           ORDER BY n.lecture_date, n.id""",
        group_id, subject_id,
    )
    return [
        {"id": r["id"], "title": f"{r['lecture_date']:%d.%m.%Y} - {r['title']}"}
        for r in rows
    ]


async def db_get_video(video_id: int) -> dict | None:
    row = await _pool().fetchrow(
        """SELECT id, group_id, subject_id, kind, title, lecture_date,
                  channel_message_id, file_id, processing_status
           FROM videos WHERE id = $1""",
        video_id,
    )
    return dict(row) if row else None


async def db_get_note(note_id: int) -> dict | None:
    row = await _pool().fetchrow(
        """SELECT id, title, text, lecture_date
           FROM notes WHERE id = $1""",
        note_id,
    )
    return dict(row) if row else None


async def db_save_note(subject_id: int, video_id: int, lecture_date: date,
                       title: str, text: str) -> None:
    await _pool().execute(
        """INSERT INTO notes (subject_id, video_id, lecture_date, title, text)
           VALUES ($1, $2, $3, $4, $5)""",
        subject_id, video_id, lecture_date, title, text,
    )
