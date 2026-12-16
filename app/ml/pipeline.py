import asyncio
import html
import json
import logging
import re
import subprocess
from functools import cache
from pathlib import Path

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
    import torch
    from huggingface_hub import hf_hub_download
    from llama_cpp import Llama

    model_path = hf_hub_download(
        repo_id="Qwen/Qwen2.5-1.5B-Instruct-GGUF",
        filename="qwen2.5-1.5b-instruct-q4_k_m.gguf",
    )
    return Llama(
        model_path=model_path,
        n_ctx=4096,  # хватит с запасом под 6000 символов текста + системный промпт
        n_gpu_layers=-1 if torch.cuda.is_available() else 0,
        verbose=False,
    )


def _generate(messages: list[dict], response_format: dict | None = None) -> str:
    output = _answer_generator().create_chat_completion(
        messages=messages,
        max_tokens=384,
        temperature=0.0,  # аналог do_sample=False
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
        if end > 6000:
            end = transcript.rfind(" ", 1, 6001)
            if end < 0:
                end = 6000
        messages = [
            {"role": "system", "content": "Составь краткий конспект этого фрагмента лекции "
             "на русском языке. Используй только сведения из текста."},
            {"role": "user", "content": transcript[:end]},
        ]
        async with _answer_lock:
            notes.append((await asyncio.to_thread(_generate, messages)).strip())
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
            response = await asyncio.to_thread(
                _generate, messages, response_format={"type": "json_object"}
            )
            result = _parse_lecture_answer(response)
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
    from transformers import pipeline

    return pipeline("automatic-speech-recognition", model="openai/whisper-small",
                    chunk_length_s=30, **_device_options())


def ml_process_video(path: Path) -> list[dict]:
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
    result = _speech_recognizer()(samples, return_timestamps=True,
                                  generate_kwargs={"language": "ru", "task": "transcribe"})
    return result["chunks"]
