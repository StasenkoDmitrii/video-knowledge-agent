"""HTTP-клиент сервиса моделей. В процессе бота нет PyTorch и весов моделей."""
import asyncio
from pathlib import Path

import aiohttp
import imageio_ffmpeg

from app.config import ML_API_KEY, ML_API_URL
from app.timing import measure_time

async def _post(path: str, **kwargs):
    headers = {"Authorization": f"Bearer {ML_API_KEY}"}
    timeout = aiohttp.ClientTimeout(total=7200, connect=15)
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as client:
        async with client.post(ML_API_URL + path, allow_redirects=False, **kwargs) as response:
            response.raise_for_status()
            return await response.json()


async def ml_process_video(
    path: Path, *, video_id: int | None = None
) -> list[dict]:
    audio = path.with_name("speech.flac")

    with measure_time("extract audio", video_id):
        proc = await asyncio.create_subprocess_exec(
            imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-y",
            "-i", str(path), "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "flac", str(audio),
            stderr=asyncio.subprocess.PIPE,
        )

        _, stderr = await proc.communicate()

        if proc.returncode != 0:
            details = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                f"Не удалось извлечь аудиодорожку "
                f"(FFmpeg exit code {proc.returncode}): {details}"
            )

    with measure_time("transcribe request", video_id):
        with audio.open("rb") as stream:
            return await _post("/transcribe", data=stream)


async def ml_embed_texts(texts: list[str], *, is_query: bool = False) -> list[list[float]]:
    vectors = []
    for offset in range(0, len(texts), 64):
        batch = texts[offset:offset + 64]
        result = await _post("/embed", json={"texts": batch, "is_query": is_query})
        if len(result) != len(batch) or any(len(v) != 768 for v in result):
            raise ValueError("Неверная размерность эмбеддингов")
        vectors.extend(result)
    return vectors


async def ml_make_notes(chunks: list[dict]) -> str:
    result = await _post("/summarize", json={"texts": [c["text"] for c in chunks]})
    return result["notes"]


async def ml_generate_answer(question: str, fragments: list[dict]) -> tuple[str, dict]:
    passages = []
    locations = []
    for fragment in fragments:
        if not fragment["text"].strip():
            continue
        refs = []
        for loc in fragment["locations"]:
            if not loc.get("file_id"):
                continue
            refs.append({key: loc[key] for key in ("video_id", "title", "lecture_date", "timecode")})
            locations.append(loc)
        if refs:
            passages.append({"text": fragment["text"], "locations": refs})

    result = await _post("/answer", json={"question": question, "fragments": passages})
    # Only resolve indices into the candidates for this particular request.
    videos = {}
    for i in result.get("sources", []):
        if type(i) is int and 1 <= i <= len(locations):
            loc = locations[i - 1]
            videos.setdefault(loc["file_id"], loc.get("is_document"))
    return result["answer"], videos
