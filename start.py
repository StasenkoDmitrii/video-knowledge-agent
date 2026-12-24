import os
from pathlib import Path
import runpy
import subprocess


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parent)
    subprocess.run(["docker", "compose", "up", "-d", "--wait", "database"], check=True)
    runpy.run_path("main.py", run_name="__main__")
