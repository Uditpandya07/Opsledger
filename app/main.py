"""FastAPI app: one screen, chat, approval, read-only tables and the three proofs. Every visitor gets a private database."""
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import agent, db, ledger, llm, proofs, tools
from .retrieval import CHUNKS

app = FastAPI(title="OpsLedger")
SANDBOXES = Path(tempfile.gettempdir()) / "opsledger"
SANDBOXES.mkdir(exist_ok=True)
MAX_AGE = 6 * 3600  # seconds before an unused sandbox is deleted
proof_running = threading.Lock()
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class Turn(BaseModel):
    role: str
    text: str = Field(max_length=4000)


class Chat(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    history: list[Turn] = Field(default_factory=list, max_length=40)
    order_id: str | None = Field(default=None, max_length=20)
    reason: str | None = Field(default=None, max_length=20)


class Decline(BaseModel):
    proposal_id: str = Field(max_length=32)


class Approval(BaseModel):
    proposal_id: str = Field(max_length=32)
    chaos: bool = False


async def sandbox(request: Request):
    """Point this request at the visitor's own database. The ID is checked because it becomes a file name."""
    visitor = request.cookies.get("visitor", "")
    if not re.fullmatch(r"[0-9a-f]{32}", visitor):
        raise HTTPException(400, "Reload the page to start a new session.")
    path = SANDBOXES / f"{visitor}.db"
    db.use(path)
    if not path.exists():
        for old in SANDBOXES.glob("*.db"):
            try:
                if time.time() - old.stat().st_mtime > MAX_AGE:
                    old.unlink()
            except OSError:
                pass  # in use, or another request already deleted it
        db.reset()


@app.get("/")
def index(request: Request):
    page = FileResponse(STATIC / "index.html")
    if not re.fullmatch(r"[0-9a-f]{32}", request.cookies.get("visitor", "")):
        page.set_cookie("visitor", uuid.uuid4().hex, httponly=True, samesite="lax")
    return page


@app.get("/api/policies")
def policies():
    return {c["cite"]: c["text"] for c in CHUNKS}


@app.post("/api/chat", dependencies=[Depends(sandbox)])
def chat(body: Chat):
    state = {k: v for k, v in (("order_id", body.order_id), ("reason", body.reason)) if v}
    return agent.respond(body.message, [t.model_dump() for t in body.history], state)


@app.post("/api/approve", dependencies=[Depends(sandbox)])
def approve(body: Approval):
    return tools.execute_refund(body.proposal_id, body.chaos)


@app.post("/api/decline", dependencies=[Depends(sandbox)])
def decline(body: Decline):
    return tools.decline_refund(body.proposal_id)


@app.get("/api/tables", dependencies=[Depends(sandbox)])
def tables():
    con = db.connect()
    q = lambda sql: [dict(r) for r in con.execute(sql)]
    out = {"orders": q("SELECT o.id, o.item, o.price, s.status FROM orders o JOIN shipments s ON s.order_id=o.id ORDER BY o.id"),
           "refunds": q("SELECT order_id, amount, created_on FROM refunds ORDER BY id DESC"),
           "escalations": q("SELECT order_id, note FROM escalations ORDER BY id DESC"),
           "ledger": q("SELECT seq, event, order_id, data, hash FROM ledger ORDER BY seq DESC"),
           "ledger_check": ledger.verify(con),
           "llm": llm.enabled()}
    con.close()
    return out


@app.post("/api/proofs/{name}")
def run_proof(name: str):
    """Runs on a throwaway database, one at a time so visitors cannot overload the server."""
    if name not in proofs.ALL:
        raise HTTPException(404, "There is no such proof.")
    with proof_running:
        return proofs.ALL[name]()


@app.post("/api/tamper", dependencies=[Depends(sandbox)])
def tamper():
    """Plays the dishonest insider: edits a refund in the database without going through the app."""
    con = db.connect()
    con.execute("UPDATE refunds SET amount=amount+5000 WHERE id=(SELECT MAX(id) FROM refunds)")
    con.commit()
    con.close()
    return {"ok": True}


@app.post("/api/reset", dependencies=[Depends(sandbox)])
def reset():
    db.reset()
    return {"ok": True}
