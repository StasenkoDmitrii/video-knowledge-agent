# Video Knowledge Agent

ИИ-агент базы знаний учебных материалов в формате Telegram-бота для студентов и старост. Хранит видеозаписи лекций и практик, генерирует по ним конспекты и отвечает на вопросы по содержанию.

* **Telegram-бот:** [@misis_notes_bot](https://t.me/misis_notes_bot)
* **Схема архитектуры:** [Открыть доску в Unidraw](https://unidraw.io/app/board/64f1e9e27b9568359453?allow_guest=true)
* **ER-диаграмма базы данных:** [Изображение](https://i.ibb.co/fzxR6gd7/Untitled-1.png)

## Стек

* **Бот:** Python 3.13, `aiogram 3`
* **База данных:** PostgreSQL 16, `pgvector`, `asyncpg`
* **ML:** `Whisper`, `intfloat/multilingual-e5-base`, `Qwen2.5-Instruct`
* **Инфраструктура:** Docker, Docker Compose, FastAPI, Supervisor

## Структура

```
main.py          запуск бота и Docker
app/bot/         хендлеры и экраны
app/database/    запросы к PostgreSQL
app/ml/          pipeline.py (модели внутри бота), client.py (сервис)
ml_service/      FastAPI-сервис моделей
sql/             схема и начальные данные
deploy/          установка на GPU-сервер без Docker
tests/           тесты
```

## Два режима ML

| | Локальный | Сервис `ml_service` |
|---|---|---|
| Включается | `ML_API_URL` и `ML_API_KEY` пустые | задан `ML_API_KEY` (и при необходимости `ML_API_URL`) |
| Ответы и конспекты | Qwen 3B GGUF (llama-cpp) | Qwen 7B (GPU) или 3B (CPU), Transformers |
| Whisper | small | turbo (GPU) или small (CPU) |
| Разбиение расшифровки | сегменты Whisper | смысловые блоки |
| Зависимости бота | `requirements.txt` | `app/requirements.txt` |

## Запуск

Во всех вариантах сначала скопируйте `.env.example` в `.env` и заполните его. Одновременно может работать только одна копия бота с одним токеном.

### 1. Всё на ПК (локальный режим)

```bash
python -m venv .venv
.venv\Scripts\activate        # Linux: source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

`main.py` сам поднимает контейнер с БД, если `DATABASE_URL` указывает на localhost. Отдельно: `docker compose up -d database`.

### 2. Бот на ПК, модели на GPU-сервере

На сервере (Ubuntu x86_64, драйвер NVIDIA под CUDA 12.8), в каталоге проекта:

```bash
apt-get update && apt-get install -y git python3-venv libgomp1 tmux
tmux new -s ml 'bash ml_service/start_gpu.sh'
```

Введите `ML_API_KEY` по запросу. Новый ключ: `python -c "import secrets; print(secrets.token_urlsafe(32))"`. На ПК откройте туннель:

```sh
ssh -N -o ExitOnForwardFailure=yes -L 8000:127.0.0.1:8000 -p PORT root@HOST
```

Задайте в `.env` тот же `ML_API_KEY` и `ML_API_URL=http://127.0.0.1:8000`, затем:

```bash
pip install -r app/requirements.txt
python main.py
```

### 3. Весь проект на одном GPU-сервере без Docker

На чистой Ubuntu 22.04 или 24.04 с NVIDIA и CUDA 12.8 выполните от root `bash deploy/start_server.sh` и укажите BOT_TOKEN, ADMIN_ID, API_ID, API_HASH. Скрипт создаёт БД `vka`, генерирует ключ ML и хранит настройки в `/opt/video-knowledge-agent/runtime/.env`. Данные с ПК не переносятся.

```bash
supervisorctl -c /etc/video-knowledge-agent.conf status
tail -f /opt/video-knowledge-agent/{ml,bot}.log
# обновление
supervisorctl -c /etc/video-knowledge-agent.conf shutdown
git pull --ff-only && bash deploy/start_server.sh
```

После перезагрузки снова выполните `bash deploy/start_server.sh`.

### 4. Docker Compose

Всегда используется режим сервиса, поэтому нужен `ML_API_KEY`. Требуются Python 3.10+ и Docker Compose 2.30+.

```sh
python main.py docker             # сам выбирает GPU или CPU
python main.py docker --ml-only   # только ML
docker compose logs -f bot ml
docker compose down
```

| Что запустить | Команда |
|---|---|
| Всё на CPU | `docker compose up -d --build --wait` |
| Только PostgreSQL | `docker compose up -d --wait database` |
| Только бот с уже доступной БД | `docker compose up -d --build --no-deps bot` |
| Только ML на CPU | `docker compose up -d --build --wait ml` |

Для отдельного сервера моделей укажите `ML_DOCKER_URL` (без `/docs`), для внешней БД - `DATABASE_DOCKER_URL`. Порт ML по умолчанию открыт только на 127.0.0.1: используйте HTTPS-прокси или частную сеть с `ML_BIND_ADDRESS`.

Схема и `seed.sql` применяются только к новому тому. Обновить справочники:

```sh
docker compose exec database psql -U db_main -d postgres -v ON_ERROR_STOP=1 -f /docker-entrypoint-initdb.d/02-seed.sql
```

## Команды бота

`/start`, `/rules`, `/subjects`, `/stats`, `/all_notes`, `/where_search <слово>`, `/kick @username` (администратор).

## Тесты

```bash
pip install pytest
python -m pytest
```
