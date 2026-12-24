#!/usr/bin/env bash
set -euo pipefail
case "$1" in
    ml)
        ML_API_KEY=$(sed -n 's/^ML_API_KEY=//p' .env)
        export ML_API_KEY
        exec bash ml_service/start_gpu.sh --serve
        ;;
    bot)
        until curl -fs --max-time 3 http://127.0.0.1:8000/health >/dev/null && pg_isready -q -d vka; do
            sleep 3
        done
        exec .venv-bot/bin/python -m app.main
        ;;
    *) exit 2 ;;
esac
