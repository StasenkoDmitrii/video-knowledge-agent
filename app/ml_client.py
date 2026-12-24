"""HTTP-клиент сервиса моделей. В процессе бота нет PyTorch и весов моделей."""
import asyncio
from pathlib import Path

import aiohttp
import imageio_ffmpeg

from app.config import ML_API_KEY, ML_API_URL


async def _post(path: str, **kwargs):
    headers = {"Authorization": f"Bearer {ML_API_KEY}"}
    timeout = aiohttp.ClientTimeout(total=7200, connect=15)
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as client:
        async with client.post(ML_API_URL + path, allow_redirects=False, **kwargs) as response:
            response.raise_for_status()
            return await response.json()


async def ml_process_video(path: Path) -> list[dict]:
    # Временный каталог удаляет обработчик загрузки после расшифровки.
    audio = path.with_name("speech.flac")
    proc = await asyncio.create_subprocess_exec(
        imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-y",
        "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "flac", str(audio),
    )
    if await proc.wait():
        raise RuntimeError("Не удалось извлечь аудиодорожку")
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


async def ml_generate_answer(question: str, fragments: list[dict]) -> str:
    passages = [
        {"text": f["text"], "locations": [
            {key: loc[key] for key in ("title", "lecture_date", "timecode")}
            for loc in f["locations"]
        ]}
        for f in fragments
    ]
    result = await _post("/answer", json={"question": question, "fragments": passages})
    return result["answer"]
