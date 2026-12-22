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
  * `Qwen2.5-3B-Instruct (GGUF / llama-cpp-python)` - генерация ответов и конспектов
* **Инфраструктура:** Docker, Docker-Compose

---

## Запуск

### 1. Клонирование репозитория
```bash
git clone https://github.com/StasenkoDmitrii/video-knowledge-agent
cd video-knowledge-agent
```

### 2. Настройка переменных окружения
Скопируйте шаблон `.env.example` в `.env` и заполните своими данными:
```bash
cp .env.example .env
```
Необходимые переменные:
* `BOT_TOKEN` - токен бота
* `ADMIN_ID` - ваш Telegram ID
* `DATABASE_URL` - адрес подключения к PostgreSQL

### 3. Запуск базы данных
Поднимите контейнер с PostgreSQL и pgvector через Docker Compose:
```bash
docker compose up -d
```

### 4. Установка зависимостей и запуск бота
Создайте виртуальное окружение, установите библиотеки и запустите `main.py`:
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```
