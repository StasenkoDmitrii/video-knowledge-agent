import os
from dotenv import load_dotenv

load_dotenv()
ML_API_URL = (os.getenv("ML_API_URL") or "http://127.0.0.1:8000").rstrip("/")
ML_API_KEY = os.getenv("ML_API_KEY")
if not ML_API_KEY:
    raise RuntimeError("Не задан ML_API_KEY")
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
DATABASE_URL = os.getenv("DATABASE_URL")
API_ID=os.getenv("API_ID")
API_HASH=os.getenv("API_HASH")

if not BOT_TOKEN:
    raise RuntimeError("Не задана переменная окружения BOT_TOKEN")
if not DATABASE_URL:
    raise RuntimeError("Не задана переменная окружения DATABASE_URL")
