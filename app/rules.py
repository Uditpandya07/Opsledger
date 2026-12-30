"""The refund rules (the eligibility engine). Every date limit, customer rule and amount is worked out here, never by the AI."""
from datetime import date, timedelta

from .db import TODAY

RESTOCK_RATE = 10          # percent, Refund Policy §3
FRAUD_LIMIT = 25000        # rupees, Fraud Escalation §1
ADDENDUM_FROM = date(2026, 10, 1)
REASONS = ("changed_mind", "defective", "late_delivery", "cancel")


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
    """Read the facts, then apply the rules. The decision is refund, deny or escalate. The amount is in rupees."""
    f = facts(con, order_id)
    if f is None:
        return {"decision": "deny", "amount": 0, "explanation": f"There is no order {order_id}.", "citations": [], "lines": [], "checks": []}
    return decide(f, reason)


def decide(o: dict, reason: str) -> dict:
    """The refund policy written as code. It looks only at the facts it is given, so the same facts always give the same answer.

    Every condition goes through test(), which writes it down as a tick or a cross. The person who approves sees that
    same list, so the screen can never say one thing while the code decides another.
    """
    checks = []

    def test(ok, rule, found, cite):
        checks.append({"mark": "pass" if ok else "fail", "rule": rule, "found": found, "cite": cite})
        return ok

    def note(rule, found, cite):  # neither good nor bad, but the approver should know
        checks.append({"mark": "note", "rule": rule, "found": found, "cite": cite})

    def result(decision, amount, text, cites, lines=()):
        return {"decision": decision, "amount": amount, "explanation": text, "citations": cites,
                "lines": list(lines), "checks": checks}

    if reason not in REASONS:
        return result("escalate", 0, "That is not a reason the policy knows.", ["Support Escalation §1"])
    if not test(not o["already_refunded"], "Not refunded before", "Already refunded" if o["already_refunded"] else "No earlier refund", "Payments §2"):
        return result("deny", 0, "This order has already been refunded.", ["Payments §2"])

    if o["status"] != "delivered":
        test(True, "Not delivered yet, so it can be cancelled", "Shipment is " + o["status"].replace("_", " "), "Shipping and SLA §3")
        if not test(reason in ("cancel", "changed_mind"), "The reason fits an undelivered order", reason.replace("_", " "), "Shipping and SLA §3"):
            return result("escalate", 0, "The order has not been delivered yet, so only cancellation applies.", ["Shipping and SLA §3"])
        amount = o["price"] + o["shipping_fee"]
        text = f"Not delivered yet: cancel the shipment and refund ₹{amount:,} (price plus shipping)."
        cites, lines = ["Shipping and SLA §3"], [("Item price", o["price"]), ("Shipping fee", o["shipping_fee"])]
    else:
        delivered = date.fromisoformat(o["delivered_on"])
        age = (o["today"] - delivered).days
        ago = f"Delivered {age} days ago"
        window, window_cite = 30, "Refund Policy §2"
        if o["category"] == "Electronics" and date.fromisoformat(o["ordered_on"]) >= ADDENDUM_FROM:
            window, window_cite = 15, "Addendum 1 October 2026 §1"

        if reason == "cancel":
            test(False, "Not delivered yet, so it can be cancelled", ago, "Shipping and SLA §3")
            return result("deny", 0, "The order is already delivered, so it cannot be cancelled. "
                          "You can ask for a return instead.", ["Shipping and SLA §3"])

        if reason == "late_delivery":
            late = (delivered - date.fromisoformat(o["promised_on"])).days
            if not test(late > 7, "More than 7 days late", f"{max(late, 0)} days late", "Shipping and SLA §2"):
                return result("deny", 0, f"It arrived {max(late, 0)} days late. The shipping fee is refunded "
                              "only after more than 7 days.", ["Shipping and SLA §2"])
            amount, cites, lines = o["shipping_fee"], ["Shipping and SLA §2"], [("Shipping fee", o["shipping_fee"])]
            text = f"It arrived {late} days late, so the shipping fee of ₹{amount:,} is refundable."

        elif reason == "defective":
            amount, lines = o["price"], [("Item price", o["price"])]
            if o["final_sale"]:
                note("Final sale, but defects are covered", "The item is reported defective", "Warranty §2")
                if not test(age <= 30, "Within 30 days for a defect", ago, "Warranty §2"):
                    return result("deny", 0, f"Final sale, and {age} days since delivery.", ["Warranty §2"])
                cites = ["Warranty §2", "Warranty §1"]
                text = f"Defective final sale item within 30 days: full price ₹{amount:,}, no restocking fee."
            else:
                if not test(age <= window, f"Within the {window} day refund window", ago, window_cite):
                    if test(age <= 365, "Within the one year warranty", ago, "Warranty §3"):
                        return result("escalate", 0, f"{age} days since delivery is past the {window} day window, "
                                      "so this goes to warranty repair.", [window_cite, "Warranty §3"])
                    return result("deny", 0, "The warranty year has passed.", ["Warranty §3"])
                cites = [window_cite, "Warranty §1"]
                text = f"Defective and within the {window} day window: full price ₹{amount:,}, no restocking fee."
            test(True, "No restocking fee", "The item is defective", "Warranty §1")

        else:  # changed_mind
            sellable = test(not o["final_sale"], "Not a final sale item", "Final sale" if o["final_sale"] else "Normal sale", "Refund Policy §4")
            in_time = test(age <= window, f"Within the {window} day refund window", ago, window_cite)
            if not sellable:
                return result("deny", 0, "This is a final sale item.", ["Refund Policy §4"])
            if not in_time:
                return result("deny", 0, f"{age} days since delivery is past the {window} day refund window.", [window_cite])
            fee, waived, cites = 0, "", [window_cite]
            if age <= 14:
                test(True, "No restocking fee", f"Day {age} of the first 14", "Refund Policy §3")
            elif o["tier"] == "enterprise":
                waived = f"The {RESTOCK_RATE}% restocking fee is waived because this is an Enterprise account."
                cites += ["Refund Policy §3", "Account Tier Rules §2"]
                test(True, f"{RESTOCK_RATE}% restocking fee waived", "Enterprise account", "Account Tier Rules §2")
            elif o["region"] == "EU":
                waived = f"The {RESTOCK_RATE}% restocking fee is waived because the customer is in the EU."
                cites += ["Refund Policy §3", "Regional Exceptions §1"]
                test(True, f"{RESTOCK_RATE}% restocking fee waived", "Customer in the EU", "Regional Exceptions §1")
            else:
                fee = o["price"] * RESTOCK_RATE // 100
                cites.append("Refund Policy §3")
                note(f"{RESTOCK_RATE}% restocking fee applies", f"Day {age} is past the first 14", "Refund Policy §3")
            amount = o["price"] - fee
            lines = [("Item price", o["price"])] + ([(f"Restocking fee {RESTOCK_RATE}%", -fee)] if fee else [])
            text = (f"{age} days since delivery, within the {window} day window. Refund ₹{amount:,}"
                    + (f" (price ₹{o['price']:,} less a {RESTOCK_RATE}% restocking fee of ₹{fee:,})."
                       if fee else f". {waived}" if waived else " with no restocking fee."))

    recent = o["recent_refunds"]
    small = test(amount <= FRAUD_LIMIT, f"Not above the ₹{FRAUD_LIMIT:,} fraud limit", f"₹{amount:,}", "Fraud Escalation §1")
    normal = test(recent < 3, "Fewer than 3 refunds in 90 days", f"{recent} on this account", "Fraud Escalation §1")
    if not (small and normal):
        why = f"the account has {recent} recent refunds" if small else f"₹{amount:,} is above ₹{FRAUD_LIMIT:,}"
        return result("escalate", amount, f"Held for the fraud team because {why}.", ["Fraud Escalation §1"], lines)
    return result("refund", amount, text, cites, lines)


def what_if(o: dict, reason: str) -> list[dict]:
    """Change one fact at a time, run the same rules again, and keep the changes that give a different answer.

    The customer's reason is never changed here. Showing that would teach people which reason to claim.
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
