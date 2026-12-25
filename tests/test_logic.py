import asyncio
import os

# до импорта app: config требует эти переменные
os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("DATABASE_URL", "postgresql://test")

from app.database import queries
from app.ml import pipeline


def test_format_timecode():
    assert queries._format_timecode(5023) == "01:23:43"


def test_timecode_from_segment():
    assert queries._timecode_to_seconds((12.7, 15.0)) == 12


def test_search_words():
    assert queries._search_words("Что такое инкапсуляция?") == ["инкапсуляция"]


def test_unique_titles():
    items = [{"title": "Лекция 4. Индексы"}, {"title": "Лекция 4. Индексы"}]
    assert [i["title"] for i in queries._unique_titles(items)] == ["Лекция 4. Индексы", "Лекция 4. Индексы #2"]


def test_answer_is_parsed():
    raw_llm_output = 'Результат:\n{"answer": "Индекс ускоряет поиск по таблице.", "sources": [1]}'
    assert pipeline._parse_lecture_answer(raw_llm_output) == (
        "Индекс ускоряет поиск по таблице.",
        [1],
    )

def test_broken_answer():
    assert pipeline._parse_lecture_answer("не json") is None


def test_unknown_source(monkeypatch):
    monkeypatch.setattr(pipeline, "_generate", lambda *a, **k: '{"answer": "да", "sources": [3]}')
    answer = asyncio.run(pipeline.ml_generate_answer("вопрос", [{"text": "фрагмент"}]))
    assert "недостаточно информации" in answer
