"""Cause every failure, let the agent handle it, and check the result independently."""
from typing import Callable, Iterator

from agent.core import repair
from break_it import FAILURES, cause_failure
from shop import client, state


def run_score(model: Callable[[list], dict]) -> Iterator[dict]:
    """Yield one row for each failure, then a row with the totals.

    Risky actions are approved automatically, so the agent's own judgement is measured.
    """
    rows = []
    for name, failure in FAILURES.items():
        result = repair(cause_failure(name), model, approve=lambda action, reason: True)
        # Check the shop ourselves instead of trusting what the agent says.
        works = all(status == 200 for status in client.send_checkouts(8))
        # An outage at another company cannot be fixed here. Handing it over is the right answer.
        handled = works if failure.fixable else result["status"] == "handed_over"
        row = {
            "type": "score", "name": name, "handled": handled,
            "right_cause": (result["diagnosis"] or {}).get("category") == failure.category,
            "wrong_undos": len(state.undone_releases() - failure.guilty),
            "steps": result["steps"],
        }
        rows.append(row)
        yield row
    state.reset()
    yield {
        "type": "total", "count": len(rows),
        "right_cause": sum(row["right_cause"] for row in rows),
        "handled": sum(row["handled"] for row in rows),
        "wrong_undos": sum(row["wrong_undos"] for row in rows),
    }
