# I wrote this comment to add myself (@dmiptrv0) to the GitHub Contributors list.
"""Stable entry points for the ML API and model preloading."""

from .embeddings import _embedding_model, ml_embed_texts
from .generation import _answer_generator, ml_generate_answer, ml_make_notes
from .transcription import _speech_recognizer, ml_transcribe

__all__ = ["ml_embed_texts", "ml_generate_answer", "ml_make_notes", "ml_transcribe"]
