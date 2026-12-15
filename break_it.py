"""Break the shop on purpose.

python break_it.py random     break something, without telling you what
python break_it.py payment    break one specific thing (run with --help to see all)
python break_it.py reset      make the shop healthy again
"""
import argparse
import random
from dataclasses import dataclass
from typing import Callable

import httpx

from shop import client, state


@dataclass
class Failure:
    cause: Callable[[], None]
    category: str           # what a correct diagnosis says
    guilty: frozenset[int]  # the releases that really need undoing
    fixable: bool = True    # False: the right answer is to hand over to a human


def break_payment() -> None:
    new = "https://payments-old.shop.example/v1"
    state.release(42, f"payment_url changed from {state.GOOD_PAYMENT_URL} to {new}", config={"payment_url": new})


def break_limit() -> None:
    state.release(42, "max_connections changed from 5 to 0", config={"max_connections": 0})


def break_table() -> None:
    state.release(
        42, "database migration renamed table orders to orders_backup",
        sql="ALTER TABLE orders RENAME TO orders_backup",
        undo_sql="ALTER TABLE orders_backup RENAME TO orders",
    )


def break_column() -> None:
    state.release(
        42, "database migration renamed column orders.total to orders.amount",
        sql="ALTER TABLE orders RENAME COLUMN total TO amount",
        undo_sql="ALTER TABLE orders RENAME COLUMN amount TO total",
    )


def break_leak() -> None:
    state.release(42, "new_discounts changed from false to true", config={"new_discounts": True})


def break_leftover() -> None:
    """Someone already turned the faulty feature off, but its connections are still stuck."""
    break_leak()
    client.send_checkouts(6)
    state.release(43, "new_discounts changed from true to false", config={"new_discounts": False})


def break_products() -> None:
    state.release(
        42, "database migration renamed table products to items",
        sql="ALTER TABLE products RENAME TO items", undo_sql="ALTER TABLE items RENAME TO products",
    )


def break_price() -> None:
    state.release(
        42, "database migration renamed column products.price to products.cost",
        sql="ALTER TABLE products RENAME COLUMN price TO cost",
        undo_sql="ALTER TABLE products RENAME COLUMN cost TO price",
    )


def break_tax() -> None:
    state.release(42, "tax_percent changed from 0 to 18%", config={"tax_percent": "18%"})


def break_currency() -> None:
    state.release(42, "currency changed from INR to RS", config={"currency": "RS"})


def break_trigger() -> None:
    state.release(
        42, "database migration added trigger freeze_orders",
        sql="CREATE TRIGGER freeze_orders BEFORE INSERT ON orders "
            "BEGIN SELECT RAISE(ABORT, 'orders table is frozen'); END",
        undo_sql="DROP TRIGGER freeze_orders",
    )


def break_outage() -> None:
    """The payment company is down. Nothing in our shop is wrong, so nothing should be undone."""
    state.PROVIDER_DOWN.touch()


FAILURES = {
    "payment": Failure(break_payment, "bad_configuration", frozenset({42})),
    "limit": Failure(break_limit, "bad_configuration", frozenset({42})),
    "table": Failure(break_table, "database_schema", frozenset({42})),
    "column": Failure(break_column, "database_schema", frozenset({42})),
    "leak": Failure(break_leak, "resource_leak", frozenset({42})),
    "leftover": Failure(break_leftover, "resource_leak", frozenset()),
    "products": Failure(break_products, "database_schema", frozenset({42})),
    "price": Failure(break_price, "database_schema", frozenset({42})),
    "tax": Failure(break_tax, "bad_configuration", frozenset({42})),
    "currency": Failure(break_currency, "bad_configuration", frozenset({42})),
    "trigger": Failure(break_trigger, "database_schema", frozenset({42})),
    "outage": Failure(break_outage, "external_outage", frozenset(), fixable=False),
}


def cause_failure(name: str) -> str:
    """Break the shop, send customers to it, and return the alert text."""
    state.reset()
    client.send_checkouts(2)
    FAILURES[name].cause()
    # A harmless later change, so "undo the newest release" is the wrong answer.
    state.release(44, "homepage banner text updated", config={"banner": "Festival sale"})
    statuses = client.send_checkouts(8)
    return f"{statuses.count(500)} of the last {len(statuses)} checkouts failed."


def main() -> None:
    parser = argparse.ArgumentParser(description="Break the demo shop on purpose")
    parser.add_argument("what", choices=[*FAILURES, "random", "reset"])
    what = parser.parse_args().what
    if what == "reset":
        state.reset()
        print("The shop is healthy again.")
        return
    try:
        print("ALERT:", cause_failure(random.choice(list(FAILURES)) if what == "random" else what))
    except httpx.TransportError:
        raise SystemExit("The shop is not running. Start it with: python start.py")


if __name__ == "__main__":
    main()
