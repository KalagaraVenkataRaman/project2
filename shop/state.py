"""Everything the shop stores on disk: config, database, logs and releases."""
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

RUNTIME = Path(os.getenv("FIXIT_RUNTIME", Path(__file__).resolve().parent.parent / "runtime"))
CONFIG = RUNTIME / "config.json"
DATABASE = RUNTIME / "shop.db"
LOG = RUNTIME / "app.log"
CHANGES = RUNTIME / "changes.log"
RELEASES = RUNTIME / "releases.json"
PROVIDER_DOWN = RUNTIME / "provider_down"  # if this file exists, the payment company is offline

GOOD_PAYMENT_URL = "https://payments.shop.example/v2"


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def append(path: Path, line: str) -> None:
    with path.open("a", encoding="utf-8") as file:
        file.write(f"{now()} {line}\n")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    # Write to a second file, then swap, so nobody reads a half-written file.
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temporary.replace(path)


def log(level: str, message: str) -> None:
    append(LOG, f"{level} {message}")


def load_config() -> dict:
    return read_json(CONFIG)


def save_config(**updates) -> None:
    write_json(CONFIG, {**load_config(), **updates})


def run_sql(*statements: str) -> None:
    with closing(sqlite3.connect(DATABASE)) as db:
        for statement in statements:
            db.execute(statement)
        db.commit()


def release(number: int, description: str, config: dict | None = None,
            sql: str | None = None, undo_sql: str | None = None) -> None:
    """Make a change to the shop and remember how to undo it."""
    current = load_config()
    undo = {"config": {key: current[key] for key in config or {}}, "sql": undo_sql}
    if config:
        save_config(**config)
    if sql:
        run_sql(sql)
    releases = read_json(RELEASES)
    releases[str(number)] = {"undo": undo, "undone": False}
    write_json(RELEASES, releases)
    append(CHANGES, f"release {number}: {description}")


def undo_release(number: int) -> str:
    releases = read_json(RELEASES)
    entry = releases.get(str(number))
    if entry is None:
        raise ValueError(f"release {number} does not exist or cannot be undone")
    if entry["undone"]:
        raise ValueError(f"release {number} was already undone")
    if entry["undo"]["config"]:
        save_config(**entry["undo"]["config"])
    if entry["undo"]["sql"]:
        run_sql(entry["undo"]["sql"])
    entry["undone"] = True
    write_json(RELEASES, releases)
    append(CHANGES, f"release {number} was undone")
    return f"Release {number} was undone. The shop was not restarted."


def undone_releases() -> set[int]:
    return {int(number) for number, entry in read_json(RELEASES).items() if entry["undone"]}


def restart_shop() -> str:
    """A pretend restart: the shop clears its memory when this number changes."""
    save_config(restart_count=load_config()["restart_count"] + 1)
    log("INFO", "shop restarted")
    return "The shop was restarted. Settings and database were not changed."


def reset() -> None:
    """Put the shop back into a healthy state."""
    RUNTIME.mkdir(parents=True, exist_ok=True)
    restart_count = load_config().get("restart_count", 0) + 1 if CONFIG.exists() else 0
    write_json(CONFIG, {
        "payment_url": GOOD_PAYMENT_URL,
        "new_discounts": False,
        "max_connections": 5,
        "tax_percent": 0,
        "currency": "INR",
        "banner": "Welcome",
        "restart_count": restart_count,
    })
    write_json(RELEASES, {})
    PROVIDER_DOWN.unlink(missing_ok=True)
    run_sql(
        "DROP TABLE IF EXISTS products",
        "DROP TABLE IF EXISTS orders",
        "DROP TABLE IF EXISTS orders_backup",
        "DROP TABLE IF EXISTS items",
        "CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT, price INTEGER)",
        "CREATE TABLE orders (id INTEGER PRIMARY KEY, product_id INTEGER, quantity INTEGER, total INTEGER)",
        "INSERT INTO products VALUES (1, 'Notebook', 60), (2, 'Pen', 10), (3, 'Backpack', 900)",
    )
    LOG.write_text("", encoding="utf-8")
    CHANGES.write_text("", encoding="utf-8")
    append(CHANGES, "release 41: updated product photos")
    log("INFO", "shop started")
