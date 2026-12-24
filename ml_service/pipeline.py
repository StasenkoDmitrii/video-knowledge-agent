# I wrote this comment to add myself (@dmiptrv0) to the GitHub Contributors list.
import asyncio
import html
import json
import logging
import re
import os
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

def _device_options():
    import torch

    if torch.cuda.is_available():
        return {"device": 0, "dtype": torch.float16}
    return {"device": "cpu", "dtype": torch.float32}


@cache
def _embedding_model():
    from transformers import AutoModel, AutoTokenizer

    model_id = "intfloat/multilingual-e5-base"
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    options = _device_options()
    device = "cuda:0" if options["device"] == 0 else "cpu"
    model = AutoModel.from_pretrained(model_id, dtype=options["dtype"]).to(device).eval()
    return tokenizer, model


def ml_embed_texts(texts: list[str], *, is_query: bool = False) -> list[list[float]]:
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
    from transformers import AutoModelForCausalLM, AutoTokenizer

    model_id = "Qwen/Qwen2.5-3B-Instruct"
    options = _device_options()
    device = "cuda:0" if options["device"] == 0 else "cpu"
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForCausalLM.from_pretrained(
        model_id, dtype=options["dtype"], use_safetensors=True,
    ).to(device).eval()
    logging.getLogger("uvicorn.error").info("Qwen: %s, %s", model.device, model.dtype)
    return tokenizer, model


def _generate(messages: list[dict], max_tokens: int = 384, prefix: str = "") -> str:
    import torch

    tokenizer, model = _answer_generator()
    prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = tokenizer(prompt + prefix, add_special_tokens=False, return_tensors="pt").to(model.device)
    with torch.inference_mode():
        output = model.generate(
            **inputs, max_new_tokens=max_tokens, do_sample=False, repetition_penalty=1.1,
            pad_token_id=tokenizer.pad_token_id,
        )
    generated = output[0, inputs["input_ids"].shape[1]:]
    return prefix + tokenizer.decode(generated, skip_special_tokens=True)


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
            part = await asyncio.to_thread(_generate, messages, max_tokens=1024)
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
        'Выведи только JSON вида {"answer": "ответ", "sources": [1]} с номерами '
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
            response = await asyncio.to_thread(_generate, messages)
            result = _parse_lecture_answer(response)
            if result is None:
                retry = await asyncio.to_thread(_generate, messages, prefix='{"answer":"')
                result = _parse_lecture_answer(retry)
    except Exception:
        logging.exception("Ошибка генерации ответа по лекциям")
        return "Не удалось получить ответ от модели. Попробуйте позже."

    if result is None:
        logging.warning("Qwen дважды вернула ответ по лекциям в неожиданном формате")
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
    segments, _ = _speech_recognizer().transcribe(
        str(path),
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