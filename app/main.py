"""FastAPI app: one screen, a chat endpoint, an approval endpoint and read-only tables."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import agent, db, llm, tools
from .retrieval import CHUNKS

app = FastAPI(title="OpsLedger")
db.reset()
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


class Approval(BaseModel):
    proposal_id: str = Field(max_length=32)
    chaos: bool = False


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/policies")
def policies():
    return {c["cite"]: c["text"] for c in CHUNKS}


@app.post("/api/chat")
def chat(body: Chat):
    state = {k: v for k, v in (("order_id", body.order_id), ("reason", body.reason)) if v}
    return agent.respond(body.message, [t.model_dump() for t in body.history], state)


@app.post("/api/approve")
def approve(body: Approval):
    return tools.execute_refund(body.proposal_id, body.chaos)


@app.get("/api/tables")
def tables():
    con = db.connect()
    q = lambda sql: [dict(r) for r in con.execute(sql)]
    out = {"orders": q("SELECT o.id, o.item, o.price, s.status FROM orders o JOIN shipments s ON s.order_id=o.id ORDER BY o.id"),
           "refunds": q("SELECT order_id, amount, created_on FROM refunds ORDER BY id DESC"),
           "escalations": q("SELECT order_id, note FROM escalations ORDER BY id DESC"),
           "llm": llm.enabled()}
    con.close()
    return out


@app.post("/api/reset")
def reset():
    db.reset()
    return {"ok": True}
