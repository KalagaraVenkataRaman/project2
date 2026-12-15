"""Start the shop and the live screen together: python start.py"""
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
SERVERS = [("shop.app:app", 8000, "/health"), ("dashboard.server:app", 8080, "/api/state")]


def answers(port: int, path: str) -> bool:
    try:
        return httpx.get(f"http://127.0.0.1:{port}{path}", timeout=1).status_code == 200
    except httpx.HTTPError:
        return False


def main() -> None:
    for _, port, path in SERVERS:
        if answers(port, path):
            raise SystemExit(f"Port {port} is already in use. Close the other copy first.")
    processes = []
    try:
        for name, port, path in SERVERS:
            process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", name, "--port", str(port), "--log-level", "warning"], cwd=ROOT
            )
            processes.append(process)
            deadline = time.time() + 30
            while not answers(port, path):
                if process.poll() is not None or time.time() > deadline:
                    raise SystemExit(f"Could not start {name}. See the error above.")
                time.sleep(0.3)
        print("Ready: http://127.0.0.1:8080   (press Ctrl+C to stop)", flush=True)
        webbrowser.open("http://127.0.0.1:8080")
        while all(process.poll() is None for process in processes):
            time.sleep(1)
        print("One of the servers stopped. See the error above.")
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        for process in processes:
            process.terminate()


if __name__ == "__main__":
    main()
