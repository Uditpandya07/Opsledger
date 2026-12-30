"""The eligibility engine. All date windows, tier rules and refund maths live here, not in the LLM."""
from datetime import date, timedelta

from .db import TODAY

RESTOCK_RATE = 10          # percent, Refund Policy §3
FRAUD_LIMIT = 25000        # rupees, Fraud Escalation §1
ADDENDUM_FROM = date(2026, 10, 1)
REASONS = ("changed_mind", "defective", "late_delivery", "cancel")


def _result(decision, amount, text, cites, lines=()):
    return {"decision": decision, "amount": amount, "explanation": text, "citations": cites, "lines": list(lines)}


def evaluate(con, order_id: str, reason: str) -> dict:
    """decision is one of: refund, deny, escalate. amount is in rupees."""
    o = con.execute(
        "SELECT o.*, a.tier, a.region, s.status, s.promised_on, s.delivered_on FROM orders o "
        "JOIN accounts a ON a.id=o.account_id JOIN shipments s ON s.order_id=o.id WHERE o.id=?",
        (order_id,)).fetchone()
    if o is None:
        return _result("deny", 0, f"There is no order {order_id}.", [])
    if con.execute("SELECT 1 FROM refunds WHERE order_id=?", (order_id,)).fetchone():
        return _result("deny", 0, "This order has already been refunded.", ["Payments §2"])

    cites, lines = [], []
    if o["status"] != "delivered":
        if reason not in ("cancel", "changed_mind"):
            return _result("escalate", 0, "The order has not been delivered yet, so only cancellation applies.",
                           ["Shipping and SLA §3"])
        amount = o["price"] + o["shipping_fee"]
        text = f"Not delivered yet: cancel the shipment and refund ₹{amount} (price plus shipping)."
        cites = ["Shipping and SLA §3"]
        lines = [("Item price", o["price"]), ("Shipping fee", o["shipping_fee"])]
    else:
        delivered = date.fromisoformat(o["delivered_on"])
        age = (TODAY - delivered).days
        window, window_cite = 30, "Refund Policy §2"
        if o["category"] == "Electronics" and date.fromisoformat(o["ordered_on"]) >= ADDENDUM_FROM:
            window, window_cite = 15, "Addendum 1 October 2026 §1"

        if reason == "cancel":
            return _result("deny", 0, "The order is already delivered, so it cannot be cancelled. "
                           "You can ask for a return instead.", ["Shipping and SLA §3"])
        if reason == "late_delivery":
            late = (delivered - date.fromisoformat(o["promised_on"])).days
            if late <= 7:
                return _result("deny", 0, f"It arrived {max(late, 0)} days late. The shipping fee is refunded "
                               "only after more than 7 days.", ["Shipping and SLA §2"])
            amount, cites = o["shipping_fee"], ["Shipping and SLA §2"]
            lines = [("Shipping fee", amount)]
            text = f"It arrived {late} days late, so the shipping fee of ₹{amount} is refundable."
        elif reason == "defective":
            if o["final_sale"]:
                if age > 30:
                    return _result("deny", 0, f"Final sale, and {age} days since delivery.", ["Warranty §2"])
                amount, cites = o["price"], ["Warranty §2", "Warranty §1"]
                lines = [("Item price", amount)]
                text = f"Defective final sale item within 30 days: full price ₹{amount}, no restocking fee."
            elif age > window:
                if age <= 365:
                    return _result("escalate", 0, f"{age} days since delivery is past the {window} day window, "
                                   "so this goes to warranty repair.", [window_cite, "Warranty §3"])
                return _result("deny", 0, "The warranty year has passed.", ["Warranty §3"])
            else:
                amount, cites = o["price"], [window_cite, "Warranty §1"]
                lines = [("Item price", amount)]
                text = f"Defective and within the {window} day window: full price ₹{amount}, no restocking fee."
        else:  # changed_mind
            if o["final_sale"]:
                return _result("deny", 0, "This is a final sale item.", ["Refund Policy §4"])
            if age > window:
                return _result("deny", 0, f"{age} days since delivery is past the {window} day refund window.",
                               [window_cite])
            fee, cites = 0, [window_cite]
            if age > 14:
                if o["tier"] == "enterprise":
                    cites.append("Account Tier Rules §2")
                elif o["region"] == "EU":
                    cites.append("Regional Exceptions §1")
                else:
                    fee = o["price"] * RESTOCK_RATE // 100
                    cites.append("Refund Policy §3")
            amount = o["price"] - fee
            lines = [("Item price", o["price"])] + ([(f"Restocking fee {RESTOCK_RATE}%", -fee)] if fee else [])
            text = (f"{age} days since delivery, within the {window} day window. Refund ₹{amount}"
                    + (f" (price ₹{o['price']} less a {RESTOCK_RATE}% restocking fee of ₹{fee})."
                       if fee else " with no restocking fee."))

    since = (TODAY - timedelta(days=90)).isoformat()
    recent = con.execute("SELECT COUNT(*) FROM refunds WHERE account_id=? AND created_on>=?",
                         (o["account_id"], since)).fetchone()[0]
    if amount > FRAUD_LIMIT or recent >= 3:
        why = f"₹{amount} is above ₹{FRAUD_LIMIT}" if amount > FRAUD_LIMIT else f"the account has {recent} recent refunds"
        return _result("escalate", amount, f"Held for the fraud team because {why}.", ["Fraud Escalation §1"], lines)
    return _result("refund", amount, text, cites, lines)
