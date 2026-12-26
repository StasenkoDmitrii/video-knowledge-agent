import asyncio
import logging
from pathlib import Path

from telethon import TelegramClient
from telethon.errors import ServerError, TimedOutError

from app.config import API_HASH, API_ID, BOT_TOKEN

tg_client = TelegramClient("bot_downloader", int(API_ID), API_HASH)
logger = logging.getLogger(__name__)
IDLE_TIMEOUT = 90
ATTEMPTS = 3


async def start_downloader():
    await tg_client.start(bot_token=BOT_TOKEN)


async def stop_downloader():
    await tg_client.disconnect()


async def _download(chat_id: int, message_id: int, partial: Path):
    loop = asyncio.get_running_loop()
    async with asyncio.timeout(IDLE_TIMEOUT) as deadline:
        msg = await tg_client.get_messages(chat_id, ids=message_id)
        if not msg or not msg.media:
            raise RuntimeError(f"Сообщение {message_id} не содержит видео или недоступно")

        received = 0

        def progress(current, total):
            nonlocal received
            if current > received:
                received = current
                deadline.reschedule(loop.time() + IDLE_TIMEOUT)

        with partial.open("wb") as stream:
            await tg_client.download_media(msg, file=stream, progress_callback=progress)
            size = stream.tell()
        expected = msg.file.size
        if not size or (expected and size != expected):
            raise ConnectionError(f"Неполная загрузка: {size} из {expected} байт")


async def download_video_from_message(chat_id: int, message_id: int, destination: Path | str) -> Path:
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    for attempt in range(1, ATTEMPTS + 1):
        try:
            await _download(chat_id, message_id, partial)
            partial.replace(path)
            logger.info("Видео %s скачано, %s байт", message_id, path.stat().st_size)
            return path
        except (TimeoutError, ConnectionError, ServerError, TimedOutError) as exc:
            logger.warning("Загрузка %s, попытка %s/%s: %r", message_id, attempt, ATTEMPTS, exc)
            if attempt == ATTEMPTS:
                raise
        finally:
            partial.unlink(missing_ok=True)
        await asyncio.sleep(2 ** attempt)
