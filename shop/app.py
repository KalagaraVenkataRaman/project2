"""A small online shop. Start it with: uvicorn shop.app:app --port 8000"""
import sqlite3
from contextlib import closing
from threading import Lock

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from shop import state

if not state.CONFIG.exists():
    state.reset()

app = FastAPI(title="Demo shop")


class ConnectionPool:
    """Allows a fixed number of checkouts to use the database at the same time."""

    def __init__(self):
        self.size = 0
        self.in_use = 0
        self.restart_count = None
        self.lock = Lock()

    def take(self, restart_count: int, size: int) -> None:
        with self.lock:
            self.size = size
            if restart_count != self.restart_count:  # the shop was "restarted"
                self.in_use = 0
                self.restart_count = restart_count
            if self.in_use >= self.size:
                raise RuntimeError(
                    f"connection pool exhausted: {self.in_use} of {self.size} connections in use"
                )
            self.in_use += 1

    def give_back(self) -> None:
        with self.lock:
            self.in_use = max(0, self.in_use - 1)


pool = ConnectionPool()


class Order(BaseModel):
    product_id: int
    quantity: int = Field(gt=0, le=100)


def charge(payment_url: str, currency: str, amount: int) -> None:
    """A pretend payment provider. No real network call or money is involved."""
    if payment_url != state.GOOD_PAYMENT_URL:
        raise ConnectionError(f"payment provider did not answer at {payment_url}")
    if state.PROVIDER_DOWN.exists():
        raise ConnectionError(f"payment provider returned 503 Service Unavailable at {payment_url}")
    if currency != "INR":
        raise ValueError(f"payment provider rejected currency {currency!r}")


def place_order(order: Order, config: dict) -> dict:
    with closing(sqlite3.connect(state.DATABASE)) as db:
        row = db.execute("SELECT price FROM products WHERE id = ?", (order.product_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Product not found")
        total = row[0] * order.quantity
        if config["new_discounts"]:
            total = total * 90 // 100
        total += total * config["tax_percent"] // 100
        cursor = db.execute(
            "INSERT INTO orders (product_id, quantity, total) VALUES (?, ?, ?)",
            (order.product_id, order.quantity, total),
        )
        charge(config["payment_url"], config["currency"], total)
        db.commit()  # saved only after the payment succeeds
        return {"order_id": cursor.lastrowid, "total": total}


@app.get("/health")
def health():
    return {"status": "running"}


@app.get("/products")
def products():
    with closing(sqlite3.connect(state.DATABASE)) as db:
        rows = db.execute("SELECT id, name, price FROM products").fetchall()
    return [{"id": r[0], "name": r[1], "price": r[2]} for r in rows]


@app.post("/checkout")
def checkout(order: Order):
    config = state.load_config()
    taken = False
    try:
        pool.take(config["restart_count"], config["max_connections"])
        taken = True
        result = place_order(order, config)
        state.log("INFO", f"checkout ok order={result['order_id']} connections={pool.in_use}/{pool.size}")
        return result
    except HTTPException:
        raise
    except Exception as error:
        state.log("ERROR", f"checkout failed: {type(error).__name__}: {error}")
        raise HTTPException(500, "Checkout failed") from error
    finally:
        # Deliberate bug for the demo: the new discount code never gives its connection back.
        if taken and not config["new_discounts"]:
            pool.give_back()
