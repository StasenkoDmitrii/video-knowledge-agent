import os
import sys
from pathlib import Path

if sys.platform == "win32":
    venv_nvidia = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    if venv_nvidia.exists():
        for bin_dir in venv_nvidia.glob("*/bin"):
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


def _device_options():
    import torch

    if torch.cuda.is_available():
        return {"device": 0, "dtype": torch.float16}
    return {"device": "cpu", "dtype": torch.float32}
