"""CRUD API for the application's records: CRM enquiries, notes, customer
interactions, tasks and comments, meetings, messages, and the assistant chat."""


import logging
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..db import Database

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["records"])

Text = Field(default="", max_length=50_000)


class EnquiryIn(BaseModel):
    customer_name: str = Field(min_length=1, max_length=200)
    email: str = Field(default="", max_length=320)
    phone: str = Field(default="", max_length=50)
    subject: str = Field(min_length=1, max_length=300)
    description: str = Text
    status: Literal["open", "in_progress", "won", "lost", "closed"] = "open"


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=50_000)


class InteractionIn(BaseModel):
    channel: Literal["call", "meeting", "email", "visit", "chat"] = "call"
    summary: str = Field(min_length=1, max_length=50_000)
    outcome: str = Text
    occurred_at: str | None = Field(default=None, max_length=40)


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str = Text
    due_date: str | None = Field(default=None, max_length=40)
    status: Literal["todo", "in_progress", "done"] = "todo"


class MeetingIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    attendees: str = Field(default="", max_length=2000)
    meeting_date: str | None = Field(default=None, max_length=40)
    notes: str = Text
    summary: str = Text
    action_items: str = Text


class MessageIn(BaseModel):
    to_address: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=320)
    subject: str = Field(default="", max_length=300)
    body: str = Text
    status: Literal["draft", "outbox"] = "draft"


class ChatIn(BaseModel):
    content: str = Field(min_length=1, max_length=20_000)


def db(request: Request) -> Database:
    return request.app.state.db


def _get(d: Database, table: str, rid: int) -> dict:
    row = d.one(f"SELECT * FROM {table} WHERE id = ?", (rid,))
    if row is None:
        raise HTTPException(404, {"code": "not_found", "message": "Record not found."})
    return row


def _insert(d: Database, table: str, data: dict) -> dict:
    data = {k: v for k, v in data.items() if v is not None}
    cols = ", ".join(data)
    rid = d.execute(f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(data))})", list(data.values()))
    return _get(d, table, rid)


def _update(d: Database, table: str, rid: int, data: dict) -> dict:
    _get(d, table, rid)
    sets = ", ".join(f"{k} = ?" for k in data)
    d.execute(f"UPDATE {table} SET {sets}, updated_at = datetime('now') WHERE id = ?", [*data.values(), rid])
    return _get(d, table, rid)


def _delete(d: Database, table: str, rid: int) -> None:
    _get(d, table, rid)
    d.execute(f"DELETE FROM {table} WHERE id = ?", (rid,))


def _crud(name: str, table: str, model: type[BaseModel], order: str = "updated_at DESC") -> None:
    """Register list/get/create/update/delete routes for a top-level resource."""

    @router.get(f"/{name}", name=f"list_{name}")
    def list_(request: Request, q: str | None = Query(None, max_length=200)):
        d = db(request)
        if q:
            cols = [c for c in model.model_fields if model.model_fields[c].annotation in (str, str | None)]
            where = " OR ".join(f"{c} LIKE ?" for c in cols)
            return d.query(f"SELECT * FROM {table} WHERE {where} ORDER BY {order}", [f"%{q}%"] * len(cols))
        return d.query(f"SELECT * FROM {table} ORDER BY {order}")

    @router.get(f"/{name}/{{rid}}", name=f"get_{name}")
    def get(request: Request, rid: int):
        return _get(db(request), table, rid)

    @router.post(f"/{name}", status_code=201, name=f"create_{name}")
    def create(request: Request, body: model):  # type: ignore[valid-type]
        return _insert(db(request), table, body.model_dump())

    @router.put(f"/{name}/{{rid}}", name=f"update_{name}")
    def update(request: Request, rid: int, body: model):  # type: ignore[valid-type]
        return _update(db(request), table, rid, body.model_dump())

    @router.delete(f"/{name}/{{rid}}", status_code=204, name=f"delete_{name}")
    def delete(request: Request, rid: int):
        _delete(db(request), table, rid)


def _children(parent: str, parent_table: str, name: str, table: str, fk: str, model: type[BaseModel]) -> None:
    """Register routes for records that belong to a parent (e.g. notes on an enquiry)."""

    @router.get(f"/{parent}/{{pid}}/{name}", name=f"list_{parent}_{name}")
    def list_(request: Request, pid: int):
        _get(db(request), parent_table, pid)
        return db(request).query(f"SELECT * FROM {table} WHERE {fk} = ? ORDER BY created_at DESC, id DESC", (pid,))

    @router.post(f"/{parent}/{{pid}}/{name}", status_code=201, name=f"create_{parent}_{name}")
    def create(request: Request, pid: int, body: model):  # type: ignore[valid-type]
        _get(db(request), parent_table, pid)
        return _insert(db(request), table, {fk: pid, **body.model_dump()})

    @router.put(f"/{name}/{{rid}}", name=f"update_{name}")
    def update(request: Request, rid: int, body: model):  # type: ignore[valid-type]
        return _update(db(request), table, rid, body.model_dump(exclude_none=True))

    @router.delete(f"/{name}/{{rid}}", status_code=204, name=f"delete_{name}")
    def delete(request: Request, rid: int):
        _delete(db(request), table, rid)


_crud("enquiries", "enquiries", EnquiryIn)
_children("enquiries", "enquiries", "notes", "notes", "enquiry_id", NoteIn)
_children("enquiries", "enquiries", "interactions", "interactions", "enquiry_id", InteractionIn)
_crud("tasks", "tasks", TaskIn)
_children("tasks", "tasks", "comments", "task_comments", "task_id", NoteIn)
_crud("meetings", "meetings", MeetingIn, order="COALESCE(meeting_date, created_at) DESC")
_crud("messages", "messages", MessageIn)


@router.get("/search")
def search(request: Request, q: str = Query(..., min_length=1, max_length=200)):
    d, like = db(request), f"%{q}%"
    return {
        "enquiries": d.query(
            "SELECT id, customer_name, subject, status FROM enquiries "
            "WHERE customer_name LIKE ? OR subject LIKE ? OR description LIKE ? OR email LIKE ? LIMIT 20",
            (like, like, like, like),
        ),
        "tasks": d.query(
            "SELECT id, title, status FROM tasks WHERE title LIKE ? OR description LIKE ? LIMIT 20", (like, like)
        ),
        "meetings": d.query(
            "SELECT id, title, meeting_date FROM meetings "
            "WHERE title LIKE ? OR notes LIKE ? OR summary LIKE ? OR attendees LIKE ? LIMIT 20",
            (like, like, like, like),
        ),
    }


@router.get("/chat")
def chat_history(request: Request):
    return db(request).query("SELECT * FROM chat_messages ORDER BY id")


@router.delete("/chat", status_code=204)
def chat_clear(request: Request):
    db(request).execute("DELETE FROM chat_messages")


@router.post("/chat", status_code=201)
async def chat_send(request: Request, body: ChatIn):
    """Store the user's message and, if CHAT_API_URL is configured, ask the assistant.

    Dictation only fills the input box. The assistant is a separate step the user
    triggers by pressing Send, so speech recognition and AI text generation stay separate.
    """
    d, s = db(request), request.app.state.settings
    user_msg = _insert(d, "chat_messages", {"role": "user", "content": body.content})
    if not s.chat_api_url:
        return {"user": user_msg, "assistant": None, "assistant_configured": False}
    history = d.query("SELECT role, content FROM chat_messages ORDER BY id DESC LIMIT 20")[::-1]
    headers = {"Authorization": f"Bearer {s.chat_api_key.get_secret_value()}"} if s.chat_api_key else {}
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(
                s.chat_api_url.rstrip("/") + "/v1/chat/completions",
                json={"model": s.chat_model, "messages": history},
                headers=headers,
            )
            resp.raise_for_status()
            reply = resp.json()["choices"][0]["message"]["content"]
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
        log.warning("Assistant request failed: %s", exc)
        raise HTTPException(502, {"code": "assistant_error", "message": "The assistant is unavailable."}) from exc
    return {"user": user_msg, "assistant": _insert(d, "chat_messages", {"role": "assistant", "content": reply}),
            "assistant_configured": True}  # fmt: skip
