#!/usr/bin/env bash
set -euo pipefail
# "start_server.sh ml|bot" вызывает Supervisor, без аргументов - установка и запуск
case "${1:-}" in
    ml)
        ML_API_KEY=$(sed -n 's/^ML_API_KEY=//p' .env)
        export ML_API_KEY
        exec bash ml_service/start_gpu.sh --serve
        ;;
    bot)
        until curl -fs --max-time 3 http://127.0.0.1:8000/health >/dev/null && pg_isready -q -d vka; do
            sleep 3
        done
        exec .venv-bot/bin/python main.py
        ;;
esac
cd "$(dirname "$0")/.."
[[ $EUID == 0 ]] || { echo "Run as root"; exit 1; }
base=/opt/video-knowledge-agent
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y git ca-certificates python3-venv libgomp1 supervisor postgresql postgresql-server-dev-all build-essential curl
if ! id vka >/dev/null 2>&1; then
    useradd --system --user-group --home-dir "$base" --shell /usr/sbin/nologin vka
fi
install -d -m 750 -o root -g vka "$base"
install -d -m 700 -o vka -g vka "$base/runtime"
for group in video render; do
    if getent group "$group" >/dev/null; then usermod -aG "$group" vka; fi
done
config=/etc/video-knowledge-agent.conf
ctl=(supervisorctl -c "$config")
if [[ -f $config ]] && "${ctl[@]}" pid | grep -Eq '^[1-9][0-9]*$'; then
    echo "Already running. Check: supervisorctl -c $config status"
    exit 0
fi

if [[ ! -s $base/runtime/.env ]]; then
    for key in BOT_TOKEN ADMIN_ID API_ID API_HASH; do
        read -rsp "$key: " value
        echo
        [[ $value =~ ^[a-zA-Z0-9:_-]+$ ]] || { echo "Invalid $key"; exit 1; }
        if [[ $key == *_ID ]]; then [[ $value =~ ^[0-9]+$ ]] || exit 1; fi
        printf -v "$key" '%s' "$value"
    done
    runuser -u vka -- bash -c 'umask 077; cat > "$1/.env.tmp" && mv "$1/.env.tmp" "$1/.env"' _ "$base/runtime" <<EOF
BOT_TOKEN=$BOT_TOKEN
ADMIN_ID=$ADMIN_ID
API_ID=$API_ID
API_HASH=$API_HASH
ML_API_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
ML_API_URL=http://127.0.0.1:8000
DATABASE_URL=postgresql:///vka?host=/var/run/postgresql
EOF
fi

service postgresql start
db() { (cd / && runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 "$@"); }
major=$(db -Atc 'SHOW server_version_num')
pgconfig="/usr/lib/postgresql/$((major / 10000))/bin/pg_config"
if [[ ! -f $("$pgconfig" --sharedir)/extension/vector.control ]]; then
    tmp=$(mktemp -d)
    git clone --depth 1 --branch v0.8.1 https://github.com/pgvector/pgvector.git "$tmp"
    make -C "$tmp" PG_CONFIG="$pgconfig" OPTFLAGS=""
    make -C "$tmp" PG_CONFIG="$pgconfig" install
fi
db <<'SQL'
SELECT 'CREATE ROLE vka LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='vka') \gexec
SELECT 'CREATE DATABASE vka OWNER vka' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname='vka') \gexec
SQL
db -d vka -c 'CREATE EXTENSION IF NOT EXISTS vector'
if [[ $(db -d vka -Atc "SELECT to_regclass('public.videos') IS NULL") == t ]]; then
    { echo 'SET ROLE vka;'; cat sql/schema.sql; } | db -d vka
fi
{ echo 'SET ROLE vka;'; cat sql/seed.sql; } | db -d vka

install -m 644 deploy/server.conf "$config"
tar --exclude=__pycache__ -cf - app ml_service sql main.py deploy | (
    cd "$base/runtime"
    runuser -u vka -- tar -xf -
)
cd "$base/runtime"
runuser -u vka -- env HOME="$PWD" bash -e <<'SETUP'
export ML_API_KEY=install
bash ml_service/start_gpu.sh --install
export PATH="$PWD/.venv-bootstrap/bin:$PATH"
test -x .venv-bot/bin/python || uv venv --python 3.13 .venv-bot
uv pip install --python .venv-bot/bin/python -r app/requirements.txt
.venv-bot/bin/python -c 'import app.bot, app.bot.downloader'
SETUP
if curl -fs --max-time 2 http://127.0.0.1:8000/health >/dev/null; then
    echo "Another ML service is running on port 8000"
    exit 1
fi
supervisord -c "$config"
echo "Waiting for models. Logs: tail -f $base/ml.log"
deadline=$((SECONDS + 3600))
until curl -fsS --max-time 3 http://127.0.0.1:8000/health 2>/dev/null; do
    state=$("${ctl[@]}" status ml || true)
    if [[ $state == *FATAL* || $SECONDS -ge $deadline ]]; then tail -30 "$base/ml.log"; exit 1; fi
    sleep 3
done
echo
"${ctl[@]}" status
