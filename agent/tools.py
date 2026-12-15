"""The only things the agent can do."""
import sqlite3
from contextlib import closing

import httpx

from shop import client, state


# ---- Tools that only read ----

def check_health() -> str:
    lines = []
    for path in ("/health", "/products"):
        try:
            lines.append(f"GET {path}: {httpx.get(client.SHOP_URL + path, timeout=5).status_code}")
        except httpx.TransportError as error:
            lines.append(f"GET {path}: no answer ({type(error).__name__})")
    return "\n".join(lines)


def read_logs() -> str:
    return "\n".join(state.LOG.read_text(encoding="utf-8").splitlines()[-30:]) or "(no logs)"


def recent_changes() -> str:
    return "\n".join(state.CHANGES.read_text(encoding="utf-8").splitlines()[-20:]) or "(no changes)"


def read_config() -> str:
    return "\n".join(f"{key} = {value}" for key, value in state.load_config().items())


def inspect_database() -> str:
    with closing(sqlite3.connect(state.DATABASE)) as db:
        names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        lines = []
        for name in names:
            columns = ", ".join(r[1] for r in db.execute(f"PRAGMA table_info([{name}])"))
            rows = db.execute(f"SELECT COUNT(*) FROM [{name}]").fetchone()[0]
            lines.append(f"table {name} ({columns}): {rows} rows")
        for name, table in db.execute("SELECT name, tbl_name FROM sqlite_master WHERE type = 'trigger'"):
            lines.append(f"trigger {name} on table {table}")
        return "\n".join(lines)


READ_TOOLS = {
    "check_health": (check_health, "Check whether the shop and its product page answer."),
    "read_logs": (read_logs, "Read the latest 30 lines of the shop's log."),
    "recent_changes": (recent_changes, "List recent releases and what each one changed."),
    "read_config": (read_config, "Read the shop's current settings."),
    "inspect_database": (inspect_database, "List the database tables, columns, row counts and triggers."),
}


# ---- Checking a fix ----

VERIFY_ORDERS = 8  # more than max_connections, so a leak that is still there shows up


def verify_fix() -> tuple[bool, str]:
    statuses = client.send_checkouts(VERIFY_ORDERS)
    worked = statuses.count(200)
    return worked == VERIFY_ORDERS, f"{worked} of {VERIFY_ORDERS} test checkouts worked."


# ---- What the model is told about each tool ----

CATEGORIES = {
    "bad_configuration": "a setting has a wrong value",
    "database_schema": "a table, column or trigger is missing or wrong",
    "resource_leak": "something limited is used up and never released, whatever triggered it",
    "external_outage": "another company's service is down and our settings are correct",
    "unknown": "the evidence is not strong enough",
}


def _schema(name: str, description: str, **properties) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(properties)},
        },
    }


TEXT = {"type": "string"}
TEXT_LIST = {"type": "array", "items": TEXT}

TOOL_SCHEMAS = [
    _schema("write_plan", "Write or replace your plan.", steps=TEXT_LIST),
    *[_schema(name, description) for name, (_, description) in READ_TOOLS.items()],
    _schema(
        "submit_diagnosis", "State the root cause. Required before any fix.",
        category={
            "type": "string", "enum": list(CATEGORIES),
            "description": "; ".join(f"{k}: {v}" for k, v in CATEGORIES.items()),
        },
        cause={**TEXT, "description": "The root cause in one or two sentences."},
        evidence={**TEXT_LIST, "description": "At least two pieces of text copied exactly from tool results."},
        suggested_fix=TEXT,
    ),
    _schema("restart_shop", "Restart the shop. Frees stuck connections but changes no settings or data.",
            reason=TEXT),
    _schema("undo_release", "Undo one release. Risky: a human must approve it. Does not restart the shop.",
            release={"type": "integer"}, reason=TEXT),
    _schema("verify_fix", f"Place {VERIFY_ORDERS} test orders to see whether checkout works."),
    _schema("finish", "Close the incident. Only accepted after verify_fix passes.", summary=TEXT),
    _schema("hand_over", "Stop and pass the incident to a human engineer.", reason=TEXT),
]
