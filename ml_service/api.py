import asyncio
import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import pipeline
from .chunking import semantic_blocks

bearer = HTTPBearer(auto_error=False)
embedding_lock = asyncio.Lock()
speech_lock = asyncio.Lock()


@asynccontextmanager
async def lifespan(app: FastAPI):
    key = os.environ.get("ML_API_KEY", "")
    if not key:
        raise RuntimeError("Set ML_API_KEY before starting the ML service")
    app.state.key = key.encode()
    if os.getenv("REQUIRE_CUDA") == "1":
        import torch
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable for PyTorch")
    if os.getenv("PRELOAD_MODELS") == "1":
        logger = logging.getLogger("uvicorn.error")
        for name, load in (
            ("Whisper", pipeline._speech_recognizer),
            ("E5", pipeline._embedding_model),
            ("Qwen", pipeline._answer_generator),
        ):
            logger.info("Loading %s...", name)
            await run_in_threadpool(load)
            logger.info("%s ready", name)
    yield


app = FastAPI(lifespan=lifespan)


async def authorize(request: Request, auth: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if not auth or not secrets.compare_digest(auth.credentials.encode(), request.app.state.key):
        raise HTTPException(401, "Invalid access key")


class EmbeddingRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=64)
    is_query: bool = False


class SummaryRequest(BaseModel):
    texts: list[str]


class Location(BaseModel):
    video_id: int | None = None
    title: str
    timecode: str
    lecture_date: str


class Passage(BaseModel):
    text: str
    locations: list[Location]


class AnswerRequest(BaseModel):
    question: str
    fragments: list[Passage]


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/transcribe", dependencies=[Depends(authorize)])
async def transcribe(request: Request):
    async with speech_lock:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "audio.flac"
            size = 0
            with path.open("wb") as stream:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > 512 * 1024 * 1024:
                        raise HTTPException(413, "Audio exceeds 512 MiB")
                    if chunk:
                        await run_in_threadpool(stream.write, chunk)
            if not size:
                raise HTTPException(400, "Empty audio")
            with path.open("rb") as stream:
                if stream.read(4) != b"fLaC":
                    raise HTTPException(415, "Expected FLAC audio")
            segments = await run_in_threadpool(pipeline.ml_transcribe, path)
            return await semantic_blocks(segments)


@app.post("/embed", dependencies=[Depends(authorize)])
async def embed(body: EmbeddingRequest):
    async with embedding_lock:
        return await run_in_threadpool(pipeline.ml_embed_texts, body.texts, is_query=body.is_query)


@app.post("/summarize", dependencies=[Depends(authorize)])
async def summarize(body: SummaryRequest):
    return {"notes": await pipeline.ml_make_notes([{"text": text} for text in body.texts])}


@app.post("/answer", dependencies=[Depends(authorize)])
async def answer(body: AnswerRequest):
    result = await pipeline.ml_generate_answer(body.question, [p.model_dump() for p in body.fragments])
    return result
