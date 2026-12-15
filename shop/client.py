"""Acts like customers of the shop."""
import os

import httpx

SHOP_URL = os.getenv("SHOP_URL", "http://127.0.0.1:8000")


def send_checkouts(count: int) -> list[int]:
    """Place real orders in the demo shop and return each HTTP status code."""
    with httpx.Client(base_url=SHOP_URL, timeout=10) as client:
        return [
            client.post("/checkout", json={"product_id": 1, "quantity": 1}).status_code
            for _ in range(count)
        ]
