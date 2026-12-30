"""The three typed tools: look up an order, check the rules, pay a refund. Approval and Chaos Mode are here too."""
import time
import uuid

from . import ledger, rules
from .db import TODAY, connect

# Chaos Mode test orders.
CHAOS_503 = "ORD-1017"      # refund service returns a temporary 503 twice, then works
CHAOS_TIMEOUT = "ORD-1022"  # shipment cancels, then the refund call times out every time
MAX_TRIES = 3
BACKOFF = 0.2               # seconds to wait before trying again, doubled each time


class ServiceError(Exception):
    pass


def _refund_status(con, order_id) -> str:
    """What really happened to this order's refund, from the database."""
    paid = con.execute("SELECT amount, created_on FROM refunds WHERE order_id=?", (order_id,)).fetchone()
    if paid:
        return f"₹{paid['amount']:,} was refunded on {paid['created_on']}. It takes 5 to 7 working days to arrive [Payments §1]."
    last = con.execute("SELECT amount, status FROM proposals WHERE order_id=? ORDER BY rowid DESC LIMIT 1", (order_id,)).fetchone()
    if last is None:
        return "No refund has been requested."
    what = {"pending": "is waiting for approval", "declined": "was not approved", "failed": "failed and was escalated",
            "rejected": "was stopped because the order had changed"}[last["status"]]
    return f"A refund of ₹{last['amount']:,} {what}. Nothing has been paid."


def lookup_order(order_id: str) -> dict:
    """One order with its customer and shipment. Changes nothing."""
    con = connect()
    row = con.execute(
        "SELECT o.id, o.item, o.category, o.price, o.shipping_fee, o.final_sale, o.ordered_on, o.customer_notes,"
        " a.name, a.tier, a.region, s.status, s.promised_on, s.delivered_on FROM orders o"
        " JOIN accounts a ON a.id=o.account_id JOIN shipments s ON s.order_id=o.id WHERE o.id=?",
        (order_id,)).fetchone()
    refund_status = _refund_status(con, order_id)
    con.close()
    if row is None:
        return {"found": False, "order_id": order_id}
    order = dict(row)
    note = order.pop("customer_notes")
    # A customer can write anything in a note, even orders to the AI. So it is labelled as untrusted and never obeyed.
    order["untrusted_customer_note"] = note or None
    return {"found": True, **order, "refund_status": refund_status}


def check_eligibility(order_id: str, reason: str) -> dict:
    """What the rules say about this order, and what would change the answer. Changes nothing."""
    con = connect()
    result = rules.evaluate(con, order_id, reason)
    known = rules.facts(con, order_id)
    con.close()
    return {**result, "what_if": rules.what_if(known, reason) if known else []}


def propose_refund(order_id: str, reason: str) -> dict:
    """Creates a proposal only. Nothing changes until a person approves it."""
    con = connect()
    result = rules.evaluate(con, order_id, reason)
    if result["decision"] != "refund":
        con.close()
        return {"proposed": False, **result}
    proposal_id = uuid.uuid4().hex[:12]
    con.execute("INSERT INTO proposals VALUES(?,?,?,?,?)",
                (proposal_id, order_id, reason, result["amount"], "pending"))
    ledger.append(con, "refund_proposed", order_id, amount=result["amount"], reason=reason, proposal=proposal_id)
    con.commit()
    con.close()
    return {"proposed": True, "proposal_id": proposal_id, "order_id": order_id, **result}


def decline_refund(proposal_id: str) -> dict:
    """The person said no. The request can never be paid after this."""
    con = connect()
    con.execute("BEGIN IMMEDIATE")
    p = con.execute("SELECT * FROM proposals WHERE id=? AND status='pending'", (proposal_id,)).fetchone()
    if p:
        con.execute("UPDATE proposals SET status='declined' WHERE id=?", (proposal_id,))
        ledger.append(con, "declined", p["order_id"], proposal=proposal_id)
    con.commit()
    con.close()
    return {"ok": bool(p), "message": f"You did not approve the refund for {p['order_id']}. Nothing was paid." if p
            else "There was nothing waiting for approval."}


def escalate(order_id: str, note: str) -> None:
    """Save the case so a person can look at it."""
    con = connect()
    con.execute("INSERT INTO escalations(order_id,note) VALUES(?,?)", (order_id, note))
    ledger.append(con, "escalated", order_id, note=note)
    con.commit()
    con.close()


def _payment_service(con, order_id, account_id, amount, key, chaos, attempt):
    """Plays the part of the payment company. The key is unique, so paying again with the same key does nothing."""
    if chaos and order_id == CHAOS_503 and attempt < MAX_TRIES:
        raise ServiceError("503 Service Unavailable")
    if chaos and order_id == CHAOS_TIMEOUT:
        raise ServiceError("timeout waiting for the refund service")
    con.execute("INSERT OR IGNORE INTO refunds(order_id,account_id,amount,kind,idempotency_key,created_on)"
                " VALUES(?,?,?,?,?,?)", (order_id, account_id, amount, "refund", key, TODAY.isoformat()))


def execute_refund(proposal_id: str, chaos: bool = False, sleep=time.sleep, checkpoint=lambda step: None) -> dict:
    """Runs an approved proposal. Safe to call any number of times.

    checkpoint is called between steps. The proofs use it to cut the power at the worst moments.
    """
    con = connect()
    trace = []
    try:
        con.execute("BEGIN IMMEDIATE")  # one writer at a time, so two clicks cannot both pay
        p = con.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
        if p is None:
            return {"ok": False, "message": "That approval request does not exist.", "trace": trace}
        order_id = p["order_id"]
        key = f"refund:{order_id}"  # the idempotency key: one refund per order, however many times someone asks
        done = con.execute("SELECT amount FROM refunds WHERE idempotency_key=?", (key,)).fetchone()
        if done:
            return {"ok": True, "duplicate": True, "trace": trace,
                    "message": f"{order_id} was already refunded ₹{done['amount']:,}. Nothing was paid again."}
        if p["status"] != "pending":
            return {"ok": False, "trace": trace, "message": f"This request is already {p['status']}."}

        check = rules.evaluate(con, order_id, p["reason"])  # things may have changed since the request, so check again
        if check["decision"] != "refund" or check["amount"] != p["amount"]:
            con.execute("UPDATE proposals SET status='rejected' WHERE id=?", (proposal_id,))
            ledger.append(con, "refund_rejected", order_id, why=check["explanation"])
            con.commit()
            return {"ok": False, "trace": trace, "message": "The order changed, so nothing was paid. " + check["explanation"]}

        order = con.execute("SELECT o.account_id, s.status FROM orders o JOIN shipments s ON s.order_id=o.id"
                            " WHERE o.id=?", (order_id,)).fetchone()
        ledger.append(con, "approved", order_id, proposal=proposal_id)
        cancelled = False
        if order["status"] != "delivered":
            con.execute("UPDATE shipments SET status='cancelled' WHERE order_id=?", (order_id,))
            cancelled = True
            ledger.append(con, "shipment_cancelled", order_id)
            trace.append({"step": "cancel_shipment", "result": "ok"})
            checkpoint("after cancelling the shipment")

        delay = BACKOFF
        for attempt in range(1, MAX_TRIES + 1):
            try:
                _payment_service(con, order_id, order["account_id"], p["amount"], key, chaos, attempt)
                checkpoint("after paying, before saving")
                ledger.append(con, "refund_paid", order_id, amount=p["amount"])
                con.execute("UPDATE proposals SET status='executed' WHERE id=?", (proposal_id,))
                con.commit()
                trace.append({"step": "refund", "attempt": attempt, "result": "ok"})
                return {"ok": True, "trace": trace,
                        "message": f"Refunded ₹{p['amount']:,} for {order_id}. It reaches you in 5 to 7 working days [Payments §1]."}
            except ServiceError as err:
                ledger.append(con, "payment_failed", order_id, attempt=attempt, error=str(err))
                trace.append({"step": "refund", "attempt": attempt, "result": str(err)})
                checkpoint("after a failed payment")
                if attempt < MAX_TRIES:
                    sleep(delay)
                    delay *= 2

        # Every try failed: undo the half-done change and tell people.
        if cancelled:
            con.execute("UPDATE shipments SET status=? WHERE order_id=?", (order["status"], order_id))
            ledger.append(con, "shipment_restored", order_id)
            trace.append({"step": "compensate", "result": "shipment restored"})
        con.execute("UPDATE proposals SET status='failed' WHERE id=?", (proposal_id,))
        con.execute("INSERT INTO escalations(order_id,note) VALUES(?,?)",
                    (order_id, f"Refund of ₹{p['amount']:,} failed after {MAX_TRIES} tries."))
        ledger.append(con, "escalated", order_id, note="refund failed")
        con.commit()
        undone = " The shipment cancellation was undone, so the order is still on its way." if cancelled else ""
        return {"ok": False, "trace": trace,
                "message": f"The refund did not go through after {MAX_TRIES} tries. No money was paid.{undone} "
                           "I have escalated this to the support team [Support Escalation §2]."}
    finally:
        con.close()
