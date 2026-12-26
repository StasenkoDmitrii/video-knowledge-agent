"""Единая точка входа в ML.

ML_API_URL пустой  -> модели работают внутри процесса бота (app/ml/pipeline.py).
ML_API_URL задан   -> запросы уходят в сервис ml_service (app/ml/client.py).
"""
from pathlib import Path

from app.config import ML_API_URL
from . import client, pipeline


async def ml_process_video(
    path: Path, *, video_id: int | None = None
) -> list[dict]:
    if ML_API_URL:
        return await client.ml_process_video(path, video_id=video_id)

    return await pipeline.ml_process_video(path)


async def ml_embed_texts(texts: list[str], *, is_query: bool = False) -> list[list[float]]:
    backend = client if ML_API_URL else pipeline
    return await backend.ml_embed_texts(texts, is_query=is_query)


async def ml_make_notes(chunks: list[dict]) -> str:
    backend = client if ML_API_URL else pipeline
    return await backend.ml_make_notes(chunks)


async def ml_generate_answer(question: str, fragments: list[dict]) -> tuple[str, dict]:
    """Вернуть ответ (HTML) и материалы к нему в виде {file_id: is_document}."""
    if ML_API_URL:
        return await client.ml_generate_answer(question, fragments)

    answer = await pipeline.ml_generate_answer(question, fragments)
    videos = {}
    if "недостаточно информации" not in answer and not answer.startswith("Не удалось"):
        for fragment in fragments:
            for loc in fragment.get("locations", []):
                if loc.get("file_id"):
                    videos.setdefault(loc["file_id"], loc.get("is_document"))
    return answer, videos
