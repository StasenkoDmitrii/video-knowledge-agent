# Video Knowledge Agent

ИИ-агент базы знаний учебных материалов в формате Telegram-бота для студентов и старост. Хранит видеозаписи лекций и практик, генерирует по ним конспекты и отвечает на вопросы по содержанию.

* **Telegram-бот:** [@misis_notes_bot](https://t.me/misis_notes_bot)
* **Схема архитектуры:** [Открыть доску в Unidraw](https://unidraw.io/app/board/64f1e9e27b9568359453?allow_guest=true)
* **ER-диаграмма базы данных:** [Изображение](https://i.ibb.co/fzxR6gd7/Untitled-1.png)
---

## Стек

* **Бот:** Python 3.13.14, `aiogram 3`
* **База данных:** PostgreSQL 16, `pgvector`, `asyncpg`
* **ML:**
  * `Whisper` - транскрибация аудиодорожки из видео
  * `intfloat/multilingual-e5-base` - построение эмбеддингов для семантического поиска
  * `Qwen2.5-3B-Instruct (PyTorch / Transformers)` - генерация ответов и конспектов
* **Инфраструктура:** Docker, Docker-Compose

---

## Запуск

### Весь проект на одном GPU-сервере

На чистой Ubuntu 22.04 или 24.04 с NVIDIA и поддержкой CUDA 12.8 остановите локального бота и выполните от root в каталоге проекта `bash start_server.sh`. Укажите BOT_TOKEN, ADMIN_ID, API_ID и API_HASH. Скрипт создаёт отдельную БД vka в стандартном кластере PostgreSQL с локальной peer-аутентификацией и портом 5432. Данные с ПК не переносятся. Ключ ML генерируется автоматически. Настройки хранятся в `/opt/video-knowledge-agent/runtime/.env`.

Supervisor запускает бота после готовности моделей и перезапускает процессы при сбоях. После перезагрузки контейнера снова выполните `bash start_server.sh`. Для обновления сначала остановите этот экземпляр Supervisor командой `supervisorctl -c /etc/video-knowledge-agent.conf shutdown`, затем выполните `git pull --ff-only && bash start_server.sh`.

```bash
supervisorctl -c /etc/video-knowledge-agent.conf status
tail -f /opt/video-knowledge-agent/{ml,bot}.log
```

Бот работает с Telegram и PostgreSQL. Отдельный сервис FastAPI в `ml_service/` запускает Whisper, E5 и Qwen. Используйте один и тот же секрет ML_API_KEY на обеих машинах. Новый ключ можно создать командой `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

### GPU-сервер без Docker

Для Ubuntu x86_64 с драйвером NVIDIA под CUDA 12.8 выполните от root в чистом каталоге.

```bash
apt-get update && apt-get install -y git python3-venv libgomp1 tmux
git clone -b ml_dev_branch --single-branch https://github.com/StasenkoDmitrii/video-knowledge-agent.git && cd video-knowledge-agent
tmux new -s ml 'bash ml_service/start_gpu.sh'
```

Введите ML_API_KEY по запросу. Скрипт ставит зависимости в отдельное окружение, проверяет доступность CUDA и запускает API на 127.0.0.1:8000. После установки зависимостей сервис скачивает Whisper, E5 и Qwen в кеш и загружает их на GPU до начала приёма запросов. Для отключения от tmux нажмите Ctrl+B, затем D. Вернуться можно через `tmux attach -t ml`. После перезагрузки сервера повторите последнюю команду из каталога проекта.

На ПК откройте туннель, заменив PORT и HOST данными сервера. Оставьте окно открытым.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 8000:127.0.0.1:8000 -p PORT root@HOST
```

Проверьте `http://127.0.0.1:8000/health`. На ПК скопируйте .env.example в .env, заполните данные Telegram, ML_API_KEY и задайте `ML_API_URL=http://127.0.0.1:8000`. Запустите БД через `docker compose up -d database`, установите зависимости из requirements.txt и запустите main.py на ПК.

### Docker Compose

Для запуска всего проекта локально заполните .env по примеру .env.example и оставьте ML_API_URL пустым. Выполните `docker compose up -d --build`.

На отдельном сервере достаточно задать ML_API_KEY в .env. Для NVIDIA нужны Docker Compose 2.30+, драйвер и NVIDIA Container Toolkit.

```sh
docker compose -f docker-compose.yaml -f compose.gpu.yaml up -d --build ml
```

Для CPU выполните `docker compose up -d --build ml`. Модели сохраняются в томе models. API доступен через тот же SSH-туннель. Для запуска бота в контейнере с удалённым API задайте доступный из контейнера защищённый HTTPS-адрес в ML_API_URL и выполните `docker compose up -d --build bot`.
