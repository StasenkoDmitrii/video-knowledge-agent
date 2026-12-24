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

Проверьте `http://127.0.0.1:8000/health`. На ПК скопируйте .env.example в .env, заполните данные Telegram, ML_API_KEY и задайте `ML_API_URL=http://127.0.0.1:8000`. Запустите БД через `docker compose up -d database`, установите зависимости из `app/requirements.txt` и выполните `python -m app.main` из корня проекта.

### Docker Compose

Скопируйте `.env.example` в `.env` в корне проекта. Заполните данные Telegram и ML_API_KEY. Если работают другие копии бота с тем же токеном, остановите их.

Запускайте из корня проекта с Python 3.10+ и Docker Compose 2.30+.

```sh
python start.py
```

Подробности запуска сохраняются в `logs/startup.log`, предыдущего запуска — в `logs/startup.previous.log`. Журналы работающих контейнеров доступны через `docker compose logs --tail 50`.

Скрипт проверяет доступность NVIDIA в Docker, затем выполнение операции PyTorch на CUDA и видимость устройства для CTranslate2. При недоступности GPU выбирается CPU. Для NVIDIA нужен настроенный контейнерный runtime. При изменении оборудования повторите запуск. Команда `docker compose up -d --build --wait` запускает CPU-вариант без автопроверки.

Контейнер `bot` собирается из `app/`, подключается к PostgreSQL по адресу `database:5432` и к ML по `http://ml:8000`. Контейнер `ml` собирается из `ml_service/`. Контейнер `database` собирается из `database/`. PostgreSQL применяет schema.sql и seed.sql только к новому тому. Для обновления справочников существующей базы выполните `docker compose exec database psql -U db_main -d postgres -v ON_ERROR_STOP=1 -f /docker-entrypoint-initdb.d/02-seed.sql` после пересборки и запуска контейнера. Данные PostgreSQL сохраняются в томе `pgdata`, кеш моделей — в `models`. Модели загружаются при первом обращении.

```sh
docker compose ps
docker compose logs -f bot ml
docker compose down
```

#### Раздельный запуск

| Что запустить | Команда |
|---|---|
| Только PostgreSQL | `docker compose up -d --build --wait database` |
| Бот с PostgreSQL | `docker compose up -d --build --wait bot` |
| Только бот с уже доступной БД | `docker compose up -d --build --no-deps bot` |
| Только ML на CPU | `docker compose up -d --build --wait ml` |
| Только ML с автовыбором GPU или CPU | `python start.py --ml-only` |

Для общей установки оставьте ML_DOCKER_URL и DATABASE_DOCKER_URL пустыми. ML_API_URL и DATABASE_URL из .env используются при запуске бота вне Docker.

Если ML размещён отдельно, на сервере моделей достаточно задать ML_API_KEY. По умолчанию порт 8000 опубликован только на 127.0.0.1 сервера. Настройте HTTPS-прокси на сервере или доступ через частную сеть с ML_BIND_ADDRESS, равным адресу VPN-интерфейса. В .env бота задайте тот же ML_API_KEY и доступный из контейнера ML_DOCKER_URL без суффикса /docs.

Для отдельной PostgreSQL укажите DATABASE_DOCKER_URL в .env бота и используйте --no-deps. Внешняя БД должна содержать pgvector и таблицы из database/schema.sql и начальные данные из database/seed.sql. Внутри контейнера 127.0.0.1 указывает на сам контейнер.
