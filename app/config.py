import os
from dotenv import load_dotenv

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
DATABASE_URL = os.getenv("DATABASE_URL")
API_ID=os.getenv("API_ID")
API_HASH=os.getenv("API_HASH")
ML_API_KEY = os.getenv("ML_API_KEY")
# Задан только ключ - значит сервис поднят локально или проброшен через SSH-туннель
ML_API_URL = (os.getenv("ML_API_URL") or ("http://127.0.0.1:8000" if ML_API_KEY else "")).rstrip("/")

if ML_API_URL and not ML_API_KEY:
    raise RuntimeError("Задан ML_API_URL, но не задан ML_API_KEY")
if not BOT_TOKEN:
    raise RuntimeError("Не задана переменная окружения BOT_TOKEN")
if not DATABASE_URL:
    raise RuntimeError("Не задана переменная окружения DATABASE_URL")