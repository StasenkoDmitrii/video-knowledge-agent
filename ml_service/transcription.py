from functools import cache
from pathlib import Path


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
