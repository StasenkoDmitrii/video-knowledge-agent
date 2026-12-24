# Video Knowledge Agent — локальная версия

Python 3.13, Docker Desktop, PostgreSQL на 127.0.0.1:5433. Модели работают на CPU внутри бота. Whisper small читает звуковую дорожку через PyAV. Для поиска используется multilingual-e5-base, для ответов и конспектов Qwen2.5-1.5B-Instruct.

При установке с нуля на Windows создайте окружение и заполните .env по .env.example.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe start.py
```

В PyCharm выберите интерпретатор .venv и конфигурацию Video Local. Перед запуском остановите другие экземпляры бота с тем же токеном. При первом обращении модели скачиваются в кеш Hugging Face.
