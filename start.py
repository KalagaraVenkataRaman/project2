"""Start the shop and the live screen together: python start.py"""
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
ONLINE = "PORT" in os.environ  # hosting services such as Railway choose the port
PORT = int(os.getenv("PORT", "8080"))
# Only the live screen is reachable from outside. The shop always stays private.
SERVERS = [
    ("shop.app:app", "127.0.0.1", 8000, "/health"),
    ("dashboard.server:app", "0.0.0.0" if ONLINE else "127.0.0.1", PORT, "/api/state"),
]


def answers(port: int, path: str) -> bool:
    try:
        return httpx.get(f"http://127.0.0.1:{port}{path}", timeout=1).status_code == 200
    except httpx.HTTPError:
        return False


def main() -> None:
    for _, _, port, path in SERVERS:
        if answers(port, path):
            raise SystemExit(f"Port {port} is already in use. Close the other copy first.")
    processes = []
    try:
        for name, host, port, path in SERVERS:
            process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", name, "--host", host, "--port", str(port), "--log-level", "warning"],
                cwd=ROOT,
            )
            processes.append(process)
            deadline = time.time() + 30
            while not answers(port, path):
                if process.poll() is not None or time.time() > deadline:
                    raise SystemExit(f"Could not start {name}. See the error above.")
                time.sleep(0.3)
        print(f"Ready: http://127.0.0.1:{PORT}   (press Ctrl+C to stop)", flush=True)
        if not ONLINE:
            webbrowser.open(f"http://127.0.0.1:{PORT}")
        while all(process.poll() is None for process in processes):
            time.sleep(1)
        raise SystemExit("One of the servers stopped. See the error above.")
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        for process in processes:
            process.terminate()


if __name__ == "__main__":
    main()
