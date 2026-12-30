"""A record of every change that shows if someone edits it later.

Each entry stores the hash (a kind of fingerprint) of the entry before it. If an old entry is edited, the fingerprints
no longer match.
The entry is written in the same transaction as the change it describes, so neither can exist without the other.
Limit: someone with full database access could rebuild the whole chain. Stopping that needs the latest hash to be
stored somewhere they cannot reach.
"""
import hashlib
import json

START = "0" * 64


def _digest(prev, event, order_id, data):
    return hashlib.sha256("\n".join((prev, event, order_id, data)).encode()).hexdigest()


def append(con, event, order_id, **data):
    """Add one entry, linked to the one before it."""
    last = con.execute("SELECT hash FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
    prev, body = last["hash"] if last else START, json.dumps(data, sort_keys=True)
    con.execute("INSERT INTO ledger(event,order_id,data,prev,hash) VALUES(?,?,?,?,?)",
                (event, order_id, body, prev, _digest(prev, event, order_id, body)))


def verify(con) -> dict:
    """Walk the chain, then compare the refunds table with what the chain says was paid."""
    prev, paid, count = START, {}, 0
    for row in con.execute("SELECT * FROM ledger ORDER BY seq"):
        if row["prev"] != prev or row["hash"] != _digest(prev, row["event"], row["order_id"], row["data"]):
            return {"ok": False, "entries": count, "problem": f"Entry {row['seq']} was changed after it was written."}
        prev, count = row["hash"], count + 1
        if row["event"] == "refund_paid":
            if row["order_id"] in paid:
                return {"ok": False, "entries": count, "problem": f"{row['order_id']} was paid twice."}
            paid[row["order_id"]] = json.loads(row["data"])["amount"]
    actual = {r["order_id"]: r["amount"] for r in con.execute("SELECT order_id, amount FROM refunds")}
    for order_id in sorted(paid.keys() | actual.keys()):
        if paid.get(order_id) != actual.get(order_id):
            say = lambda n: "nothing" if n is None else f"₹{n:,}"
            return {"ok": False, "entries": count, "problem":
                    f"{order_id}: the ledger says {say(paid.get(order_id))} was paid, "
                    f"but the refunds table says {say(actual.get(order_id))}."}
    return {"ok": True, "entries": count, "problem": None}
