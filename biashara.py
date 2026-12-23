"""Biashara AI: a shop assistant that can request payments and check if they arrived.

    pip install anthropic
    create a .env file with your keys (see README.md)
    python biashara.py

Without M-Pesa keys it uses fake payments. With them it uses Safaricom's sandbox.
"""
import os

from harness import Agent, Tool

MODEL = "claude-sonnet-5-6"

SYSTEM = """You are the WhatsApp assistant for Mama Njeri's Shop, a made-up shop in Kenya.
Reply in the customer's language, in one or two short sentences.
Check stock before you quote a price. Only request payment once the customer confirms.
A sent request is not a payment. Only say an order is paid if check_payment says PAID."""


class FakePayments:
    """Stands in for M-Pesa. Requests always send, and nobody ever pays."""
    label = "(FAKE)"

    def request(self, phone, amount):
        return "fake"

    def status(self, checkout_id):
        return "pending", "fake payments are never paid"


class Shop:
    def __init__(self, payments=None):
        self.payments = payments or FakePayments()
        self.catalogue = {"sugar 1kg": {"price": 180, "stock": 12},
                          "unga 2kg": {"price": 210, "stock": 3},
                          "cooking oil 1l": {"price": 340, "stock": 0}}
        self.orders = {}           # (item, quantity, phone) -> amount, state, checkout id

    @property
    def pending(self):
        """Orders that might still be paid, so they must not be requested again."""
        return {k: o["amount"] for k, o in self.orders.items()
                if o["state"] in ("pending", "unknown")}

    def _find(self, item):
        product = self.catalogue.get(item.strip().lower())
        if product is None:
            raise ValueError(f"'{item}' not sold here. Items: {', '.join(self.catalogue)}")
        return product

    @staticmethod
    def _key(item, quantity, phone):
        digits = "".join(c for c in phone if c.isdigit())
        return item.strip().lower(), quantity, digits[-9:]   # 0712.. and +254712.. match

    def check_stock(self, item):
        p = self._find(item)
        return f"{item}: KES {p['price']} each, {p['stock']} in stock"

    def request_payment(self, item, quantity, phone):
        p = self._find(item)
        if type(quantity) is not int or quantity < 1:
            raise ValueError("Quantity must be a whole number of at least 1.")
        if quantity > p["stock"]:
            raise ValueError(f"Only {p['stock']} in stock.")
        key = self._key(item, quantity, phone)
        if key in self.pending:    # a retry must never charge twice
            return f"Already requested KES {self.pending[key]}. Not charged again."
        # The price comes from our catalogue. The model never gets to choose it.
        amount = p["price"] * quantity
        # Saved as "unknown" first: if the network dies mid-request, we don't ask again.
        order = self.orders[key] = {"amount": amount, "state": "unknown", "id": None}
        try:
            order["id"] = self.payments.request(phone, amount)
        except Exception as e:
            if type(e).__name__ == "PaymentRejected":   # a clear no, so a retry is safe
                order["state"] = "failed"
                raise
            raise RuntimeError(f"Unclear if KES {amount} was requested. "
                               "Don't ask again. The owner must check.") from e
        order["state"] = "pending"
        return f"{self.payments.label} Payment request for KES {amount} sent to {phone}"

    def check_payment(self, item, quantity, phone):
        order = self.orders.get(self._key(item, quantity, phone))
        if order is None:
            raise ValueError("No payment was requested for that order.")
        if order["state"] == "unknown":
            return "UNKNOWN: the owner must check this one by hand."
        reason = ""
        if order["state"] == "pending":
            order["state"], reason = self.payments.status(order["id"])
            if order["state"] == "paid":
                self._find(item)["stock"] -= quantity
        return f"{order['state'].upper()}: KES {order['amount']}" + (f" ({reason})" if reason else "")

    def tools(self):
        text = {"type": "string"}
        order = {"type": "object",
                 "properties": {"item": text, "quantity": {"type": "integer"}, "phone": text},
                 "required": ["item", "quantity", "phone"]}
        return [
            Tool("check_stock", "Get the price and stock of one item.",
                 {"type": "object", "properties": {"item": text}, "required": ["item"]},
                 self.check_stock),
            Tool("request_payment", "Ask the customer to pay. The shop sets the price.",
                 order, self.request_payment, needs_approval=True),
            Tool("check_payment", "Check if an order has been paid. Use the same details.",
                 order, self.check_payment),
        ]


if __name__ == "__main__":
    import anthropic
    from mpesa import Mpesa, load_env

    load_env()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("Add ANTHROPIC_API_KEY to .env first.")
    payments = Mpesa.from_env() if os.environ.get("MPESA_CONSUMER_KEY") else FakePayments()
    agent = Agent(anthropic.Anthropic(), MODEL, SYSTEM, Shop(payments).tools())
    print(f"Payments: {payments.label}. Message the shop as a customer. Type quit to stop.")
    while (text := input("\nCustomer: ").strip()) != "quit":
        if text:
            print("Agent:", agent.run(text))
