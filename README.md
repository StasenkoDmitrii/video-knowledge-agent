# Video Knowledge Agent

Telegram-бот для работы с записями лекций и практических занятий. Староста загружает видео и указывает предмет, дату и тип занятия. Студент выбирает предмет, читает конспекты или задаёт вопрос сразу по нескольким записям своей группы.

* **Telegram-бот:** [@misis_notes_bot](https://t.me/misis_notes_bot)
* **Схема архитектуры:** [Открыть доску в Unidraw](https://unidraw.io/app/board/64f1e9e27b9568359453?allow_guest=true)
* **ER-диаграмма базы данных:** [Изображение](https://i.ibb.co/fzxR6gd7/Untitled-1.png)

## Как бот отвечает на вопросы

1. **Расшифровка.** Бот извлекает аудиодорожку в FLAC и передаёт её ML-сервису. Whisper распознаёт речь и отмечает время каждой реплики. Исходное видео бот не перекодирует.
2. **Смысловые блоки.** Qwen указывает границы тем. Python объединяет соседние реплики, сохраняя исходные слова и время начала блока. Размер блока ограничен 512 токенами E5 с учётом префикса. Если Qwen вернёт некорректные границы, алгоритм разделит текст по длине с учётом границ предложений.
3. **Индексация.** E5 преобразует каждый блок в вектор из 768 чисел. PostgreSQL хранит текст, таймкод, вектор и связь с записью. Для повторной отправки видео бот использует Telegram `file_id`. Qwen также составляет конспект занятия.
4. **Поиск.** E5 кодирует вопрос. Бот ищет по косинусному расстоянию в pgvector и передаёт Qwen до пяти разных текстовых фрагментов по выбранному предмету и группе.
5. **Ответ и источники.** Qwen даёт краткий ответ и выбирает подтверждающие фрагменты. Бот группирует таймкоды по лекциям, добавляет пояснение в скобках к каждому моменту и прикрепляет каждое выбранное видео один раз. Если подтверждённого ответа нет, бот сообщает об этом без вложений.

Разбиение выполняется при загрузке видео. Для старых записей новая разбивка появится только после повторной обработки.

## Архитектура

| Контейнер | Каталог | Назначение |
|---|---|---|
| `bot` | [app/](app/) | Telegram, роли и группы, загрузка видео через Telethon, запросы к БД и ML API |
| `database` | [database/](database/) | PostgreSQL 16 с pgvector, схема и справочники |
| `ml` | [ml_service/](ml_service/) | FastAPI, распознавание речи, разбиение, эмбеддинги и генерация текста |

| Задача | NVIDIA GPU | CPU |
|---|---|---|
| Распознавание речи | Whisper large-v3-turbo, FP16 | Whisper small, INT8 |
| Поиск | multilingual-e5-base, FP16 | multilingual-e5-base, FP32 |
| Разбиение, конспекты и ответы | Qwen2.5-7B-Instruct, 4 бита NF4 | Qwen2.5-3B-Instruct, FP32 |

Модели работают на машине с ML-сервисом. При первом запуске нужен доступ к Hugging Face для скачивания весов. На CPU только веса Qwen 3B требуют около 12 ГБ оперативной памяти. Учитывайте лимит памяти Docker Desktop.

## Быстрый запуск через Docker Compose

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

### Раздельный запуск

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

### Проверка запуска

Проверить API с хоста можно командой `curl http://127.0.0.1:8000/health`. Ответ `{"status":"ok"}` подтверждает доступность сервиса. При отложенной загрузке моделей первый запрос может занять несколько минут. В журнале бота проверьте наличие `Run polling`.

## Запуск без Docker на GPU-сервере

### Бот, база и ML под управлением Supervisor

На чистой Ubuntu 22.04 или 24.04 с NVIDIA и поддержкой CUDA 12.8 остановите локального бота и выполните от root в каталоге проекта `bash start_server.sh`. Укажите BOT_TOKEN, ADMIN_ID, API_ID и API_HASH. Скрипт создаёт отдельную БД vka в стандартном кластере PostgreSQL с локальной peer-аутентификацией и портом 5432. Данные с ПК не переносятся. Ключ ML генерируется автоматически. Настройки хранятся в `/opt/video-knowledge-agent/runtime/.env`.

Supervisor запускает бота после готовности моделей и перезапускает процессы при сбоях. После перезагрузки контейнера снова выполните `bash start_server.sh`. Для обновления сначала остановите этот экземпляр Supervisor командой `supervisorctl -c /etc/video-knowledge-agent.conf shutdown`, затем выполните `git pull --ff-only && bash start_server.sh`.

```bash
supervisorctl -c /etc/video-knowledge-agent.conf status
tail -f /opt/video-knowledge-agent/{ml,bot}.log
```

Бот работает с Telegram и PostgreSQL. Отдельный сервис FastAPI в `ml_service/` запускает Whisper, E5 и Qwen. Используйте один и тот же секрет ML_API_KEY на обеих машинах. Новый ключ можно создать командой `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

### Только ML на GPU-сервере, бот на ПК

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
