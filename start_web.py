"""Start the local Olist web assistant and open it in the default browser."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen
import webbrowser


ROOT = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8765"


def ready():
    try:
        with urlopen(URL + "/openapi.json", timeout=1) as response:
            api = json.load(response)
        return api.get("info", {}).get("title") == "Olist 运营问数" and "/api/sessions" in api.get("paths", {})
    except (URLError, TimeoutError, OSError, ValueError):
        return False


def main():
    if ready():
        print(URL, flush=True)
        webbrowser.open_new_tab(URL)
        return 0
    env_dir = ROOT / "work/web-venv"
    python = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(env_dir)], check=True)
    requirements = ROOT / "web/requirements.txt"
    digest = sha256(requirements.read_bytes()).hexdigest()
    marker = env_dir / "olist-requirements.sha256"
    if not marker.is_file() or marker.read_text(encoding="ascii") != digest:
        subprocess.run([str(python), "-m", "pip", "--disable-pip-version-check", "install", "-r", str(requirements)], check=True)
        marker.write_text(digest, encoding="ascii")
    process = subprocess.Popen([str(python), "-B", str(ROOT / "scripts/serve_web.py")], cwd=ROOT)
    try:
        while process.poll() is None:
            if ready():
                print(URL, flush=True)
                webbrowser.open_new_tab(URL)
                break
            time.sleep(0.4)
        return process.wait()
    except KeyboardInterrupt:
        # The foreground server also receives Ctrl+C and closes its local model.
        try:
            return process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.terminate()
            return process.wait()


if __name__ == "__main__":
    sys.exit(main())
