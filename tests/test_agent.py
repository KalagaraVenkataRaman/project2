import httpx
import pytest
from fastapi.testclient import TestClient

import break_it
from agent import models
from agent.core import MAX_STEPS, check_diagnosis, repair
from shop import client, state
from shop.app import app

shop = TestClient(app)
ORDER = {"product_id": 1, "quantity": 2}


@pytest.fixture(autouse=True)
def healthy_shop(monkeypatch):
    state.reset()
    monkeypatch.setattr(
        client, "send_checkouts",
        lambda count: [shop.post("/checkout", json=ORDER).status_code for _ in range(count)],
    )


def yes(action, reason):
    return True


def scripted(*steps):
    """A fake model that makes fixed tool calls, then talks without using tools."""
    def model(messages):
        done = sum(m["role"] == "assistant" for m in messages)
        if done < len(steps):
            return models._call(*steps[done], done)
        return {"role": "assistant", "content": "hmm"}
    return model


PLAN = ("write_plan", {"steps": ["look"]})
DIAGNOSIS = [
    PLAN, ("read_logs", {}), ("recent_changes", {}),
    ("submit_diagnosis", {"category": "resource_leak", "cause": "c", "suggested_fix": "f",
                          "evidence": ["shop started", "updated product photos"]}),
]


def blocked(*steps):
    events = []
    result = repair("x", scripted(*steps), yes, events.append)
    return result, " ".join(e["text"] for e in events if e["type"] == "rejected")


def test_healthy_checkout_works():
    response = shop.post("/checkout", json=ORDER)
    assert (response.status_code, response.json()["total"]) == (200, 120)


def test_unknown_product_does_not_use_up_connections():
    for _ in range(10):
        assert shop.post("/checkout", json={"product_id": 99, "quantity": 1}).status_code == 404
    assert shop.post("/checkout", json=ORDER).status_code == 200


@pytest.mark.parametrize("name", break_it.FAILURES)
def test_each_failure_is_real_and_can_be_repaired(name):
    failure = break_it.FAILURES[name]
    assert not break_it.cause_failure(name).startswith("0 of")
    result = repair("checkout is failing", models.offline, yes)
    assert result["status"] == ("resolved" if failure.fixable else "handed_over")
    assert result["diagnosis"]["category"] == failure.category
    assert state.undone_releases() == failure.guilty
    assert client.send_checkouts(8) == [200 if failure.fixable else 500] * 8


def test_ai_call_waits_and_retries_when_the_provider_is_busy(monkeypatch):
    for name in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        monkeypatch.setenv(name, "http://ai.example/")
    reply = {"role": "assistant", "content": "hi"}
    answers = [httpx.ReadTimeout("slow"), httpx.Response(429), httpx.Response(200, json={"choices": [{"message": reply}]})]
    waits = []

    def post(*args, **kwargs):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(models.httpx, "post", post)
    monkeypatch.setattr(models.time, "sleep", waits.append)
    assert models.llm([]) == reply
    assert waits == [5, 20]


def test_restart_alone_does_not_pass_as_a_fix_for_a_leak():
    break_it.cause_failure("leak")
    steps = [PLAN, ("read_logs", {}), ("recent_changes", {}),
             ("submit_diagnosis", {"category": "resource_leak", "cause": "c", "suggested_fix": "f",
                                   "evidence": ["connection pool exhausted", "new_discounts changed"]}),
             ("restart_shop", {"reason": "r"}), ("verify_fix", {}), ("finish", {"summary": "s"})]
    result, problems = blocked(*steps)
    assert result["status"] == "handed_over"
    assert "verify_fix must pass" in problems


def test_refused_action_is_not_done():
    break_it.cause_failure("payment")
    result = repair("checkout is failing", models.offline, lambda action, reason: False)
    assert (result["status"], result["actions"], state.undone_releases()) == ("handed_over", [], set())


def test_agent_must_plan_first():
    assert "write_plan first" in blocked(("read_logs", {}))[1]


def test_agent_cannot_act_before_diagnosis():
    result, problems = blocked(PLAN, ("restart_shop", {"reason": "r"}))
    assert "submit a diagnosis" in problems and result["actions"] == []


def test_a_check_before_the_latest_action_does_not_count():
    _, problems = blocked(*DIAGNOSIS, ("verify_fix", {}), ("restart_shop", {"reason": "r"}), ("finish", {"summary": "s"}))
    assert "verify_fix must pass" in problems


def test_undoing_an_unknown_release_fails_safely():
    result, problems = blocked(*DIAGNOSIS, ("undo_release", {"release": 7, "reason": "r"}))
    assert "does not exist" in problems and result["actions"] == []


def test_made_up_evidence_is_rejected():
    diagnosis = {"category": "unknown", "cause": "x", "suggested_fix": "y",
                 "evidence": ["real log line", "invented log line"]}
    assert "does not appear" in check_diagnosis(diagnosis, ["real log line"])


def test_agent_stops_if_it_never_finishes():
    result, _ = blocked()
    assert (result["status"], result["steps"]) == ("handed_over", MAX_STEPS)
