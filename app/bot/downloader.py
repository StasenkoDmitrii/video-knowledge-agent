from pathlib import Path
from telethon import TelegramClient
from app.config import BOT_TOKEN, API_ID, API_HASH
from FastTelethonhelper import fast_download
import shutil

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

    downloaded_str = await fast_download(
        client=tg_client,
        msg=msg,
        download_folder=str(dest_path.parent) + "/"
    )
    downloaded_path = Path(downloaded_str)
    dest_path = dest_path.with_suffix(downloaded_path.suffix.lower())

    if downloaded_path.resolve() != dest_path.resolve():
        shutil.move(str(downloaded_path), str(dest_path))

    return dest_path
