from pathlib import Path
from telethon import TelegramClient
from app.config import BOT_TOKEN, API_ID, API_HASH

tg_client = TelegramClient("bot_downloader", int(API_ID), API_HASH)

async def start_downloader():
    await tg_client.start(bot_token=BOT_TOKEN)

async def stop_downloader():
    await tg_client.disconnect()

async def download_video_from_message(chat_id: int, message_id: int, destination: Path | str) -> Path:
    msg = await tg_client.get_messages(chat_id, ids=message_id)
    if not msg or not msg.media:
        raise RuntimeError(f"Сообщение {message_id} в чате {chat_id} не найдено или не содержит медиа")

    dest_path = Path(destination)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    downloaded = await tg_client.download_media(msg, file=str(dest_path))
    if not downloaded:
        raise RuntimeError("Telegram download failed")
    return Path(downloaded)
