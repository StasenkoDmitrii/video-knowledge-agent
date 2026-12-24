"""Start Docker Compose with CUDA when the container can run PyTorch on it."""

import argparse
import subprocess
import sys
from datetime import datetime
from pathlib import Path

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ml-only", action="store_true")
    args = parser.parse_args()
    LOGS.mkdir(exist_ok=True)
    if LOG.exists():
        LOG.replace(LOGS / "startup.previous.log")
    LOG.write_text(f"{datetime.now().isoformat()}\n", encoding="utf-8")
    print("Проверяю GPU и собираю контейнеры…", flush=True)
    gpu = cuda_available()
    if not gpu:
        compose("build", "ml")
    if not args.ml_only:
        compose("build", "database", "bot")
    services = ["ml"] if args.ml_only else []
    device = "GPU" if gpu else "CPU"
    print(f"Запуск: ML ({device})" + ("" if args.ml_only else ", PostgreSQL, бот"), flush=True)
    compose("up", "-d", "--no-build", "--wait", *services, gpu=gpu)
    print("Контейнеры запущены.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        lines = LOG.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        print(f"Ошибка Docker: {lines[-1][:300] if lines else exc.returncode}", file=sys.stderr)
        sys.exit(f"Подробности: {LOG}")
    except OSError as exc:
        sys.exit(f"Ошибка запуска: {exc}")
