#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -z "${ML_API_KEY:-}" ]]; then
    read -rsp 'ML_API_KEY: ' ML_API_KEY
    echo
fi
export ML_API_KEY="${ML_API_KEY:?Missing ML_API_KEY}"
export REQUIRE_CUDA=1
export PRELOAD_MODELS=1

env_dir="$PWD/.venv-ml"
py="$env_dir/bin/python"
if [[ ${1:-} != --serve ]]; then
    if ! command -v uv >/dev/null; then
        python3 -m venv .venv-bootstrap
        .venv-bootstrap/bin/python -m pip install -q uv
        export PATH="$PWD/.venv-bootstrap/bin:$PATH"
    fi

    if [[ ! -x "$env_dir/bin/python" ]]; then
        uv venv --python 3.12 "$env_dir"
    fi
    uv pip install --python "$py" --index-url https://download.pytorch.org/whl/cu128 torch==2.9.1+cu128
    uv pip install --python "$py" -r ml_service/requirements.txt
    uv pip check --python "$py"
fi

libs="$env_dir/lib/python3.12/site-packages/nvidia"
export LD_LIBRARY_PATH="$libs/cublas/lib:$libs/cudnn/lib:$libs/cuda_runtime/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
"$py" -c 'import torch; print("GPU:", torch.cuda.get_device_name(0)); torch.ones(1, device="cuda").item()'
if [[ ${1:-} == --install ]]; then exit 0; fi
exec "$py" -m uvicorn ml_service.api:app --host 127.0.0.1 --port 8000
