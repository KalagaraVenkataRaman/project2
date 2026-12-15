"""The live screen. It runs one repair at a time and shows each step as it happens."""
import os
import random
import secrets
import threading
import time
from pathlib import Path
from typing import Literal

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from agent import models
from agent.core import repair
from agent.score import run_score
from break_it import FAILURES, cause_failure

load_dotenv()
app = FastAPI(title="Fixit Agent")

ONLINE = "PORT" in os.environ
APPROVAL_SECONDS = 60 if ONLINE else 300  # online, do not keep other visitors waiting
STEP_PAUSE = float(os.getenv("STEP_PAUSE", "0.7"))  # so people can follow the demo


def missing_settings() -> list[str]:
    """Names (never values) of the settings that AI mode still needs.

    Online, AI also needs a password, so strangers cannot spend the owner's AI credit.
    """
    names = ["LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"] + (["DEMO_PASSWORD"] if ONLINE else [])
    return [name for name in names if not os.getenv(name, "").strip()]


def ai_ready() -> bool:
    return not missing_settings()


print("AI mode is ready." if ai_ready() else f"AI mode is off. Blank or missing: {', '.join(missing_settings())}", flush=True)


class Session:
    """What the screen shows. The lock protects it, because the agent runs in its own thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.events: list[dict] = []
        self.alert: str | None = None
        self.busy = False
        self.question: dict | None = None
        self.answer = False
        self.answered = threading.Event()

    def emit(self, event: dict) -> None:
        with self.lock:
            self.events.append(event)
        time.sleep(STEP_PAUSE)

    def approve(self, action: str, reason: str) -> bool:
        with self.lock:
            self.answer = False
            self.answered.clear()
            self.question = {"id": len(self.events), "action": action, "reason": reason}
        self.answered.wait(APPROVAL_SECONDS)  # no answer counts as "no"
        with self.lock:
            self.question = None
            return self.answer


session = Session()


def claim() -> None:
    with session.lock:
        if session.busy:
            raise HTTPException(409, "The agent is already working.")
        session.busy = True
        session.events = []


def release() -> None:
    with session.lock:
        session.busy = False


class BreakRequest(BaseModel):
    what: str = "random"


class RunRequest(BaseModel):
    mode: Literal["ai", "offline"]
    password: str = ""


class Answer(BaseModel):
    id: int
    allow: bool


@app.get("/")
def page():
    return FileResponse(Path(__file__).parent / "index.html")


@app.get("/api/state")
def get_state():
    with session.lock:
        return {
            "alert": session.alert, "busy": session.busy, "events": session.events,
            "question": session.question, "failures": list(FAILURES),
            "ai_ready": ai_ready(), "needs_password": ONLINE,
        }


@app.post("/api/break")
def break_shop(request: BreakRequest):
    if request.what != "random" and request.what not in FAILURES:
        raise HTTPException(404, "Unknown failure")
    claim()
    try:
        session.alert = cause_failure(
            random.choice(list(FAILURES)) if request.what == "random" else request.what
        )
    except httpx.TransportError as error:
        raise HTTPException(503, "The shop is not running.") from error
    finally:
        release()
    return {"alert": session.alert}


@app.post("/api/run")
def run(request: RunRequest):
    check_access(request)
    if session.alert is None:
        raise HTTPException(409, "Break the shop first.")

    def work(model):
        if repair(session.alert, model, session.approve, session.emit)["status"] == "resolved":
            session.alert = None

    return start(request, work)


@app.post("/api/score")
def score(request: RunRequest):
    check_access(request)

    def work(model):
        session.alert = None
        for row in run_score(model):
            if row["type"] == "total":
                row["model"] = "Offline rules (not AI)" if request.mode == "offline" else os.environ["LLM_MODEL"]
            session.emit(row)

    return start(request, work)


def check_access(request: RunRequest) -> None:
    if ONLINE and request.mode == "ai":
        if not ai_ready():
            raise HTTPException(403, "AI mode is not set up on this website. Use offline rules.")
        if not secrets.compare_digest(request.password.encode(), os.environ["DEMO_PASSWORD"].encode()):
            time.sleep(1)  # slows down guessing
            raise HTTPException(403, "Wrong password for AI mode.")


def start(request: RunRequest, work) -> dict:
    """Run the work in its own thread, so the screen can keep updating."""
    claim()
    model = models.offline if request.mode == "offline" else models.llm

    def safely():
        try:
            work(model)
        except models.ModelError as error:
            session.emit({"type": "error", "text": str(error)})
        except Exception as error:
            session.emit({"type": "error", "text": f"{type(error).__name__}: {error}"})
        finally:
            release()

    threading.Thread(target=safely, daemon=True).start()
    return {"started": True}


@app.post("/api/answer")
def answer(request: Answer):
    with session.lock:
        if session.question is None or session.question["id"] != request.id or session.answered.is_set():
            raise HTTPException(409, "That question is no longer open.")
        session.answer = request.allow
        session.answered.set()
    return {"saved": True}
