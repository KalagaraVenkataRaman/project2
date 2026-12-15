"""Two interchangeable "brains" for the agent."""
import json
import os
import re
import time

import httpx

from agent.tools import TOOL_SCHEMAS


RETRY_WAITS = (5, 20, 60)  # seconds to wait when the provider is busy or we are too fast


class ModelError(Exception):
    """The AI provider could not be used. The message is safe to show to the user."""


def llm(messages: list) -> dict:
    """The real AI. Works with any provider that has an OpenAI-compatible chat API with tools."""
    missing = [n for n in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL") if not os.getenv(n)]
    if missing:
        raise ModelError(f"Missing in your .env file: {', '.join(missing)}. Use offline mode to try without AI.")
    for wait in (*RETRY_WAITS, None):
        try:
            response = httpx.post(
                os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {os.environ['LLM_API_KEY']}"},
                json={"model": os.environ["LLM_MODEL"], "messages": messages, "tools": TOOL_SCHEMAS},
                timeout=60,
            )
        except httpx.TimeoutException as error:
            if wait is None:
                raise ModelError("The AI provider was too slow to answer. Try again later.") from error
            print(f"AI provider is slow. Trying again in {wait} seconds.", flush=True)
            time.sleep(wait)
            continue
        except httpx.HTTPError as error:
            raise ModelError(f"Could not reach the AI provider: {type(error).__name__}") from error
        if response.status_code not in (429, 500, 502, 503) or wait is None:
            break
        print(f"AI provider is busy ({response.status_code}). Trying again in {wait} seconds.", flush=True)
        time.sleep(wait)
    if response.status_code == 429:
        raise ModelError(f"You reached your AI provider's limit. Try again later. {response.text[:300]}")
    if response.status_code != 200:
        raise ModelError(f"The AI provider returned {response.status_code}: {response.text[:300]}")
    try:
        return response.json()["choices"][0]["message"]
    except (ValueError, LookupError, TypeError) as error:
        raise ModelError("The AI provider sent a reply in an unexpected format.") from error


# ---- Offline mode. NOT AI: fixed if/else rules, to try the project without an API key ----

RULES = [
    # text in the log, text in the change list, category, cause
    ("payment provider did not answer", "payment_url changed", "bad_configuration",
     "A release pointed payment_url at the wrong address."),
    ("0 of 0 connections", "max_connections changed", "bad_configuration",
     "A release set max_connections to 0, so no checkout can start."),
    ("no such table", "renamed table", "database_schema",
     "A migration renamed a table that checkout still uses."),
    ("no column named", "renamed column", "database_schema",
     "A migration renamed a column that checkout still uses."),
    ("no such column", "renamed column", "database_schema",
     "A migration renamed a column that checkout still reads."),
    ("table is frozen", "added trigger", "database_schema",
     "A migration added a trigger that blocks every new order."),
    ("TypeError", "tax_percent changed", "bad_configuration",
     "A release set tax_percent to text, but checkout needs a number."),
    ("rejected currency", "currency changed", "bad_configuration",
     "A release set a currency code that the payment provider does not accept."),
    ("connection pool exhausted", "new_discounts changed from true to false", "resource_leak",
     "The discount code was turned off, but the connections it took are still stuck."),
    ("connection pool exhausted", "new_discounts changed from false to true", "resource_leak",
     "The new discount code takes connections and never returns them."),
]


def offline(messages: list) -> dict:
    results = [m["content"] for m in messages if m["role"] == "tool"]
    opening = [
        ("write_plan", {"steps": ["Read the logs", "Read recent changes", "Match the error to a change", "Fix and check"]}),
        ("read_logs", {}),
        ("recent_changes", {}),
    ]
    if len(results) < len(opening):
        return _call(*opening[len(results)], len(results))

    logs, changes = results[1], results[2]
    if "503 Service Unavailable" in logs:
        outage = [
            ("submit_diagnosis", {
                "category": "external_outage", "cause": "The payment company is down. Our settings did not change.",
                "evidence": [_line(logs, "503 Service Unavailable"), _line(logs, "checkout ok")],
                "suggested_fix": "Contact the payment company and wait.",
            }),
            ("hand_over", {"reason": "The payment company is down, so nothing in our shop can fix this."}),
        ]
        return _call(*outage[min(len(results) - len(opening), 1)], len(results))
    rule = next((r for r in RULES if r[0] in logs and r[1] in changes), None)
    if rule is None:
        return _call("hand_over", {"reason": "No rule matches this failure."}, len(results))
    if results[-1].startswith("Refused"):
        return _call("hand_over", {"reason": "The fix was not approved."}, len(results))

    error, change, category, cause = rule
    change_line = _line(changes, change)
    release = int(re.search(r"release (\d+)", change_line).group(1))
    undo = ("undo_release", {"release": release, "reason": cause})
    restart = ("restart_shop", {"reason": "Free the connections that are still stuck."})
    verify = ("verify_fix", {})
    if "true to false" in change:
        fix = [restart, verify]
    elif category == "resource_leak":
        replan = ("write_plan", {"steps": ["Undoing the release was not enough", "Restart to free stuck connections", "Check again"]})
        fix = [undo, verify, replan, restart, verify]
    else:
        fix = [undo, verify]
    script = [
        ("submit_diagnosis", {
            "category": category, "cause": cause,
            "suggested_fix": "Restart the shop." if fix[0] is restart else f"Undo release {release}.",
            "evidence": [_line(logs, error), change_line],
        }),
        *fix,
        ("finish", {"summary": f"{cause} Checkout works again."}),
    ]
    position = len(results) - len(opening)
    if position >= len(script):
        return _call("hand_over", {"reason": "The fixed rules did not solve it."}, len(results))
    return _call(*script[position], len(results))


def _line(text: str, word: str) -> str:
    return next(line for line in text.splitlines() if word in line)


def _call(name: str, arguments: dict, number: int) -> dict:
    function = {"name": name, "arguments": json.dumps(arguments)}
    return {"role": "assistant", "content": None,
            "tool_calls": [{"id": f"call_{number}", "type": "function", "function": function}]}
