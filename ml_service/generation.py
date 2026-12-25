import asyncio
import html
import json
import logging
import re
from functools import cache

from .device import _device_options

_answer_lock = asyncio.Lock()


@cache
def _answer_generator():
    from transformers import AutoModelForCausalLM, AutoTokenizer

    options = _device_options()
    gpu = options["device"] == 0
    model_id = "Qwen/Qwen2.5-7B-Instruct" if gpu else "Qwen/Qwen2.5-3B-Instruct"
    kwargs = {}
    if gpu:
        from transformers import BitsAndBytesConfig

        kwargs["device_map"] = {"": 0}
        kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=options["dtype"],
        )
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForCausalLM.from_pretrained(
        model_id, dtype=options["dtype"], use_safetensors=True, **kwargs,
    ).eval()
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
