"""Точка входа проекта.

python main.py                      запустить бота
python main.py docker [--ml-only]   собрать и запустить контейнеры (GPU или CPU)
"""
import argparse
import asyncio
import logging
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

async def run_bot():
    from aiogram import Bot, Dispatcher
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode
    from aiogram.fsm.storage.memory import MemoryStorage

    from app.bot import router
    from app.bot.downloader import start_downloader, stop_downloader
    from app.config import BOT_TOKEN
    from app.database import queries as db

    logging.basicConfig(level=logging.INFO)

    if not BOT_TOKEN:
        raise RuntimeError("Не задана переменная окружения BOT_TOKEN")

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    await db.db_connect()
    await start_downloader()
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    finally:
        await stop_downloader()
        await db.db_close()
        await bot.session.close()


def start_bot():
    os.chdir(ROOT)
    from app.config import DATABASE_URL

    # Контейнер с БД поднимаем, только если бот запущен на ПК и БД ожидается локально
    if shutil.which("docker") and urlsplit(DATABASE_URL).hostname in {"localhost", "127.0.0.1"}:
        subprocess.run(["docker", "compose", "up", "-d", "--wait", "database"], check=True)

    try:
        asyncio.run(run_bot())
    except (KeyboardInterrupt, SystemExit):
        logging.info("Бот остановлен.")


# ---------- Запуск в Docker Compose ----------

ROOT = Path(__file__).resolve().parent
LOGS = ROOT / "logs"
LOG = LOGS / "startup.log"
GPU = """services:
  ml:
    image: ${COMPOSE_PROJECT_NAME}-ml:cuda
    build:
      args:
        DEVICE: cuda
    gpus: all
    environment:
      REQUIRE_CUDA: "1"
"""


def compose(*args, gpu=False, check=True):
    files = ["-f", "docker-compose.yaml"]
    if gpu:
        files.extend(["-f", "-"])
    with LOG.open("ab") as output:
        return subprocess.run(
            ["docker", "compose", *files, *args], cwd=ROOT,
            input=GPU.encode() if gpu else None, check=check,
            stdout=output, stderr=subprocess.STDOUT,
        ).returncode


def cuda_available():
    # The host may have NVIDIA drivers while Docker cannot access the GPU.
    probe = subprocess.run([
        "docker", "run", "--rm", "--gpus", "all", "python:3.12-slim",
        "nvidia-smi", "-L",
    ], capture_output=True)
    with LOG.open("ab") as output:
        output.write(probe.stdout + probe.stderr)
    if probe.returncode or b"GPU " not in probe.stdout:
        return False
    print("Проверяю CUDA в ML-контейнере…", flush=True)
    compose("build", "ml", gpu=True)
    return compose(
        "run", "--rm", "--no-deps", "-T", "ml", "python", "-c",
        "import torch, ctranslate2; torch.ones(1, device='cuda').item(); "
        "assert ctranslate2.get_cuda_device_count() > 0",
        gpu=True, check=False,
    ) == 0


def start_docker(argv):
    parser = argparse.ArgumentParser(prog="main.py docker", description="Запуск в Docker Compose")
    parser.add_argument("--ml-only", action="store_true")
    args = parser.parse_args(argv)
    LOGS.mkdir(exist_ok=True)
    if LOG.exists():
        LOG.replace(LOGS / "startup.previous.log")
    LOG.write_text(f"{datetime.now().isoformat()}\n", encoding="utf-8")
    print("Проверяю GPU и собираю контейнеры…", flush=True)
    gpu = cuda_available()
    if not gpu:
        compose("build", "ml")
    if not args.ml_only:
        compose("build", "bot")
    services = ["ml"] if args.ml_only else []
    device = "GPU" if gpu else "CPU"
    print(f"Запуск: ML ({device})" + ("" if args.ml_only else ", PostgreSQL, бот"), flush=True)
    compose("up", "-d", "--no-build", "--wait", *services, gpu=gpu)
    print("Контейнеры запущены.", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] != ["docker"]:
        if sys.argv[1:]:
            sys.exit(__doc__)
        start_bot()
    else:
        try:
            start_docker(sys.argv[2:])
        except subprocess.CalledProcessError as exc:
            lines = LOG.read_text(encoding="utf-8", errors="replace").strip().splitlines()
            print(f"Ошибка Docker: {lines[-1][:300] if lines else exc.returncode}", file=sys.stderr)
            sys.exit(f"Подробности: {LOG}")
        except OSError as exc:
            sys.exit(f"Ошибка запуска: {exc}")
