# I wrote this comment to add myself (@dmiptrv0) to the GitHub Contributors list.
import asyncio
import html
import json
import logging
import os
import re
import subprocess
import sys
from functools import cache
from pathlib import Path

if sys.platform == "win32":
    venv_nvidia = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    if venv_nvidia.exists():
        for bin_dir in venv_nvidia.glob("*/bin"):
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")

_answer_lock = asyncio.Lock()
_speech_lock = asyncio.Lock()
_embedding_lock = asyncio.Lock()


def _device_options():
    import torch

    if torch.cuda.is_available():
        return {"device": "cuda:0", "dtype": torch.float16}
    return {"device": "cpu", "dtype": torch.float32}


@cache
def _embedding_model():
    from transformers import AutoModel, AutoTokenizer

    model_id = "intfloat/multilingual-e5-base"
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    options = _device_options()
    model = AutoModel.from_pretrained(model_id, dtype=options["dtype"]).to(options["device"]).eval()
    return tokenizer, model


def _embed_texts(texts: list[str], *, is_query: bool = False) -> list[list[float]]:
    import torch

    tokenizer, model = _embedding_model()
    prefix = "query: " if is_query else "passage: "
    embeddings = []
    with torch.inference_mode():
        for start in range(0, len(texts), 16):
            batch = tokenizer(
                [prefix + text for text in texts[start:start + 16]],
                padding=True, truncation=True, max_length=512, return_tensors="pt",
            ).to(model.device)
            hidden = model(**batch).last_hidden_state.float()
            mask = batch["attention_mask"].unsqueeze(-1).bool()
            pooled = hidden.masked_fill(~mask, 0).sum(dim=1) / mask.sum(dim=1)
            embeddings.extend(torch.nn.functional.normalize(pooled, dim=1).cpu().tolist())
    return embeddings


@cache
def _answer_generator():
    import torch
    from huggingface_hub import hf_hub_download
    from llama_cpp import Llama

    model_path = hf_hub_download(
        repo_id="Qwen/Qwen2.5-3B-Instruct-GGUF",
        filename="qwen2.5-3b-instruct-q4_k_m.gguf",
    )
    gpu_layers = -1 if torch.cuda.is_available() else 0
    logging.getLogger("app.ml").info("Qwen GGUF loaded (n_gpu_layers=%s)", gpu_layers)
    return Llama(
        model_path=model_path,
        n_ctx=4096,
        n_gpu_layers=gpu_layers,
        verbose=False,
    )


def _generate(
    messages: list[dict],
    response_format: dict | None = None,
    max_tokens: int = 384,
) -> str:
    output = _answer_generator().create_chat_completion(
        messages=messages,
        max_tokens=max_tokens,
        temperature=0.2,
        repeat_penalty=1.1,
        response_format=response_format,
    )
    return output["choices"][0]["message"]["content"]


def _parse_lecture_answer(response: str) -> tuple[str, list] | None:
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", response):
        try:
            result, _ = decoder.raw_decode(response, match.start())
        except json.JSONDecodeError:
            continue
        answer = result.get("answer")
        sources = result.get("sources")
        if isinstance(answer, str) and isinstance(sources, list):
            return answer, sources
    return None


async def ml_make_notes(chunks: list[dict]) -> str:
    transcript = " ".join(chunk["text"].strip() for chunk in chunks).strip()
    notes = []
    while transcript:
        end = len(transcript)
        if end > 3500:
            end = transcript.rfind(" ", 1, 3501)
            if end < 0:
                end = 3500
        messages = [
            {
                "role": "system",
                "content": (
                    "Ты — внимательный методист. Составь подробный структурированный конспект "
                    "фрагмента лекции на русском языке, используя ТОЛЬКО факты из текста.\n"
                    "Правила:\n"
                    "1. Выдели ключевые темы списком с кратким пояснением каждой.\n"
                    "2. Сохрани все термины, определения, алгоритмы и важные детали.\n"
                    "3. Не пиши вводных слов вроде «В этом фрагменте рассказывается...», сразу давай суть."
                ),
            },
            {"role": "user", "content": transcript[:end]},
        ]
        async with _answer_lock:
            part = await asyncio.to_thread(_generate, messages, None, 1024)
            notes.append(part.strip())
        transcript = transcript[end:].lstrip()
    return "\n\n".join(notes)


async def ml_generate_answer(question: str, fragments: list[dict]) -> str:
    """Сформировать ответ по найденным фрагментам для отправки в Telegram."""
    fallback = "В найденных материалах недостаточно информации для ответа."
    passages = [f for f in fragments if f.get("text", "").strip()]
    if not passages:
        return fallback

    context = {i: f["text"] for i, f in enumerate(passages, start=1)}
    prompt = (
        "Кратко ответь на вопрос по-русски, используя только фрагменты лекций. "
        'Выведи только JSON вида {"answer": "ответ", "sources":} с номерами '
        'использованных фрагментов. Если ответа в материалах нет, верни {"answer": "", "sources": []}.'
    )
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": json.dumps(
            {"question": question, "fragments": context}, ensure_ascii=False
        )},
    ]
    try:
        async with _answer_lock:
            response = await asyncio.to_thread(
                _generate, messages, response_format={"type": "json_object"}
            )
            result = _parse_lecture_answer(response)
    except Exception:
        logging.exception("Ошибка генерации ответа по лекциям")
        return "Не удалось получить ответ от модели. Попробуйте позже."

    if result is None:
        logging.warning("Qwen вернула ответ по лекциям в неожиданном формате")
        return "Не удалось получить ответ от модели. Попробуйте позже."

    answer, sources = result
    refs = []
    for i in sources:
        if type(i) is int and i in context:
            fragment = passages[i - 1]
            for location in fragment.get("locations", [fragment]):
                title = location.get("title")
                label = f"«{title}», " if title else ""
                refs.append(f"• {label}{location['lecture_date']}, {location['timecode']}")
    if not refs or not answer.strip():
        return fallback
    references = "\n".join(dict.fromkeys(refs))
    return html.escape(f"{answer.strip()}\n\nИсточники:\n{references}"[:4096])


@cache
def _speech_recognizer():
    import torch
    from faster_whisper import WhisperModel

    if torch.cuda.is_available():
        return WhisperModel("small", device="cuda", compute_type="float16")
    return WhisperModel("small", device="cpu", compute_type="int8")


def ml_transcribe(path: Path) -> list[dict]:
    """Распознать русскую речь и вернуть сегменты с таймкодами в секундах."""
    import imageio_ffmpeg
    import numpy as np

    audio = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-i", str(path),
         "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"],
        capture_output=True, check=True,
    )
    samples = np.frombuffer(audio.stdout, dtype="<f4").copy()
    if not samples.size:
        return []

    segments, _ = _speech_recognizer().transcribe(
        samples,
        language="ru",
        task="transcribe",
        vad_filter=True,
    )

    chunks = []
    for segment in segments:
        text = segment.text.strip()
        if text:
            chunks.append({
                "timestamp": (segment.start, segment.end),
                "text": text,
            })
    return chunks


async def ml_process_video(path: Path) -> list[dict]:
    async with _speech_lock:
        return await asyncio.to_thread(ml_transcribe, path)


async def ml_embed_texts(texts: list[str], *, is_query: bool = False) -> list[list[float]]:
    async with _embedding_lock:
        return await asyncio.to_thread(_embed_texts, texts, is_query=is_query)
