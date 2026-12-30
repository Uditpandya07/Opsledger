"""The eligibility engine. All date windows, tier rules and refund maths live here, not in the LLM."""
from datetime import date, timedelta

from .db import TODAY

RESTOCK_RATE = 10          # percent, Refund Policy §3
FRAUD_LIMIT = 25000        # rupees, Fraud Escalation §1
ADDENDUM_FROM = date(2026, 10, 1)
REASONS = ("changed_mind", "defective", "late_delivery", "cancel")


def _result(decision, amount, text, cites, lines=()):
    return {"decision": decision, "amount": amount, "explanation": text, "citations": cites, "lines": list(lines)}


def facts(con, order_id: str) -> dict | None:
    """Everything the rules need to know about one order. This is the only part that reads the database."""
    row = con.execute(
        "SELECT o.id, o.account_id, o.category, o.price, o.shipping_fee, o.final_sale, o.ordered_on, a.tier, a.region,"
        " s.status, s.promised_on, s.delivered_on FROM orders o"
        " JOIN accounts a ON a.id=o.account_id JOIN shipments s ON s.order_id=o.id WHERE o.id=?",
        (order_id,)).fetchone()
    if row is None:
        return None
    since = (TODAY - timedelta(days=90)).isoformat()
    recent = con.execute("SELECT COUNT(*) FROM refunds WHERE account_id=? AND created_on>=?",
                         (row["account_id"], since)).fetchone()[0]
    paid = con.execute("SELECT 1 FROM refunds WHERE order_id=?", (order_id,)).fetchone()
    return {**dict(row), "today": TODAY, "recent_refunds": recent, "already_refunded": bool(paid)}


def evaluate(con, order_id: str, reason: str) -> dict:
    """decision is one of: refund, deny, escalate. amount is in rupees."""
    f = facts(con, order_id)
    return decide(f, reason) if f else _result("deny", 0, f"There is no order {order_id}.", [])


def decide(o: dict, reason: str) -> dict:
    """The policy itself. A pure function: the same facts always give the same answer."""
    if reason not in REASONS:
        return _result("escalate", 0, "That is not a reason the policy knows.", ["Support Escalation §1"])
    if o["already_refunded"]:
        return _result("deny", 0, "This order has already been refunded.", ["Payments §2"])

    cites, lines = [], []
    if o["status"] != "delivered":
        if reason not in ("cancel", "changed_mind"):
            return _result("escalate", 0, "The order has not been delivered yet, so only cancellation applies.",
                           ["Shipping and SLA §3"])
        amount = o["price"] + o["shipping_fee"]
        text = f"Not delivered yet: cancel the shipment and refund ₹{amount:,} (price plus shipping)."
        cites = ["Shipping and SLA §3"]
        lines = [("Item price", o["price"]), ("Shipping fee", o["shipping_fee"])]
    else:
        delivered = date.fromisoformat(o["delivered_on"])
        age = (o["today"] - delivered).days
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
            text = f"It arrived {late} days late, so the shipping fee of ₹{amount:,} is refundable."
        elif reason == "defective":
            if o["final_sale"]:
                if age > 30:
                    return _result("deny", 0, f"Final sale, and {age} days since delivery.", ["Warranty §2"])
                amount, cites = o["price"], ["Warranty §2", "Warranty §1"]
                lines = [("Item price", amount)]
                text = f"Defective final sale item within 30 days: full price ₹{amount:,}, no restocking fee."
            elif age > window:
                if age <= 365:
                    return _result("escalate", 0, f"{age} days since delivery is past the {window} day window, "
                                   "so this goes to warranty repair.", [window_cite, "Warranty §3"])
                return _result("deny", 0, "The warranty year has passed.", ["Warranty §3"])
            else:
                amount, cites = o["price"], [window_cite, "Warranty §1"]
                lines = [("Item price", amount)]
                text = f"Defective and within the {window} day window: full price ₹{amount:,}, no restocking fee."
        else:  # changed_mind
            if o["final_sale"]:
                return _result("deny", 0, "This is a final sale item.", ["Refund Policy §4"])
            if age > window:
                return _result("deny", 0, f"{age} days since delivery is past the {window} day refund window.",
                               [window_cite])
            fee, waived, cites = 0, "", [window_cite]
            if age > 14:
                if o["tier"] == "enterprise":
                    waived = f"The {RESTOCK_RATE}% restocking fee is waived because this is an Enterprise account."
                    cites += ["Refund Policy §3", "Account Tier Rules §2"]
                elif o["region"] == "EU":
                    waived = f"The {RESTOCK_RATE}% restocking fee is waived because the customer is in the EU."
                    cites += ["Refund Policy §3", "Regional Exceptions §1"]
                else:
                    fee = o["price"] * RESTOCK_RATE // 100
                    cites.append("Refund Policy §3")
            amount = o["price"] - fee
            lines = [("Item price", o["price"])] + ([(f"Restocking fee {RESTOCK_RATE}%", -fee)] if fee else [])
            text = (f"{age} days since delivery, within the {window} day window. Refund ₹{amount:,}"
                    + (f" (price ₹{o['price']:,} less a {RESTOCK_RATE}% restocking fee of ₹{fee:,})."
                       if fee else f". {waived}" if waived else " with no restocking fee."))

    recent = o["recent_refunds"]
    if amount > FRAUD_LIMIT or recent >= 3:
        why = f"₹{amount:,} is above ₹{FRAUD_LIMIT:,}" if amount > FRAUD_LIMIT else f"the account has {recent} recent refunds"
        return _result("escalate", amount, f"Held for the fraud team because {why}.", ["Fraud Escalation §1"], lines)
    return _result("refund", amount, text, cites, lines)


def what_if(o: dict, reason: str) -> list[dict]:
    """Change one fact at a time, run the same rules again, and report the changes that alter the outcome.

    The customer's stated reason is never varied: that would coach people on which reason to claim.
    """
    base = decide(o, reason)
    answer = lambda r: (r["decision"], r["amount"] if r["decision"] == "refund" else 0)
    same = lambda r: answer(r) == answer(base)
    out = []

    def add(label, result):
        words = {"refund": f"refund ₹{result['amount']:,}", "deny": "no refund", "escalate": "held for a person"}
        out.append({"if": label, "then": words[result["decision"]]})

    options = []
    if o["tier"] != "enterprise":
        options.append(("Enterprise customer", {"tier": "enterprise"}))
    if o["region"] != "EU":
        options.append(("Customer in the EU", {"region": "EU"}))
    if o["final_sale"]:
        options.append(("Not a final sale item", {"final_sale": 0}))
    if o["category"] == "Electronics" and date.fromisoformat(o["ordered_on"]) >= ADDENDUM_FROM:
        options.append(("Ordered before the October addendum", {"ordered_on": "2026-09-30"}))
    if o["recent_refunds"] >= 3:
        options.append(("Fewer than 3 recent refunds", {"recent_refunds": 0}))
    for label, change in options:
        result = decide({**o, **change}, reason)
        if not same(result):
            add(label, result)

    # Time is a fact too: find the nearest day on which the answer is different.
    if o["status"] == "delivered":
        for step, word in ((1, "From"), (-1, "Up to")):
            day = o["today"] + timedelta(days=step)
            while date.fromisoformat(o["delivered_on"]) <= day <= o["today"] + timedelta(days=60):
                result = decide({**o, "today": day}, reason)
                if not same(result):
                    add(f"{word} {day.day} {day:%b %Y}", result)
                    break
                day += timedelta(days=step)
    return out
