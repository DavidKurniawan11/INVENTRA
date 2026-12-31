"""Per-user conversational assistant endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .assistant_service import jawab_pertanyaan, sanitize_question
from .database import audit_event, get_conn
from .schemas import AssistantQuestion
from .security import current_user, utc_timestamp

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


@router.get("/conversations")
def list_conversations(request: Request):
    user = current_user(request)
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT c.id_conversation, c.title, c.created_at, c.updated_at,
                   COUNT(m.id_message) AS message_count
            FROM assistant_conversations c
            LEFT JOIN assistant_messages m ON m.id_conversation = c.id_conversation
            WHERE c.id_user = ?
            GROUP BY c.id_conversation
            ORDER BY c.updated_at DESC LIMIT 100
            """,
            (user["id_user"],),
        ).fetchall()
    return [dict(row) for row in rows]


@router.get("/conversations/{id_conversation}")
def get_conversation(id_conversation: int, request: Request):
    user = current_user(request)
    with get_conn() as conn:
        conversation = conn.execute(
            """
            SELECT id_conversation, title, created_at, updated_at
            FROM assistant_conversations WHERE id_conversation = ? AND id_user = ?
            """,
            (id_conversation, user["id_user"]),
        ).fetchone()
        if conversation is None:
            raise HTTPException(404, "Percakapan tidak ditemukan.")
        messages = conn.execute(
            """
            SELECT role, content, created_at FROM assistant_messages
            WHERE id_conversation = ? ORDER BY id_message DESC LIMIT 200
            """,
            (id_conversation,),
        ).fetchall()
    return {**dict(conversation), "messages": [dict(row) for row in reversed(messages)]}


@router.post("/ask")
def ask_assistant(data: AssistantQuestion, request: Request):
    user = current_user(request)
    question = sanitize_question(data.question)
    timestamp = utc_timestamp()
    with get_conn() as conn:
        conversation_id = data.conversation_id
        if conversation_id is not None:
            conversation = conn.execute(
                """
                SELECT id_conversation FROM assistant_conversations
                WHERE id_conversation = ? AND id_user = ?
                """,
                (conversation_id, user["id_user"]),
            ).fetchone()
            if conversation is None:
                raise HTTPException(404, "Percakapan tidak ditemukan.")
        else:
            title = question[:80].strip() or "Percakapan baru"
            cursor = conn.execute(
                """
                INSERT INTO assistant_conversations (id_user, title, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (user["id_user"], title, timestamp, timestamp),
            )
            conversation_id = cursor.lastrowid

        answer = jawab_pertanyaan(conn, question)
        conn.execute(
            """
            INSERT INTO assistant_messages (id_conversation, role, content, created_at)
            VALUES (?, 'user', ?, ?)
            """,
            (conversation_id, question, timestamp),
        )
        conn.execute(
            """
            INSERT INTO assistant_messages (id_conversation, role, content, created_at)
            VALUES (?, 'assistant', ?, ?)
            """,
            (conversation_id, answer, timestamp),
        )
        conn.execute(
            "UPDATE assistant_conversations SET updated_at = ? WHERE id_conversation = ?",
            (timestamp, conversation_id),
        )
        audit_event(
            conn, id_user=user["id_user"], username=user["username"],
            action="assistant_question", entity_type="conversation",
            entity_id=conversation_id, result="answered",
        )
    return {
        "conversation_id": conversation_id,
        "question": question,
        "answer": answer,
        "provider": "rule-based",
        "generative_ai_enabled": False,
    }


@router.delete("/conversations/{id_conversation}")
def delete_conversation(id_conversation: int, request: Request):
    user = current_user(request)
    with get_conn() as conn:
        cursor = conn.execute(
            "DELETE FROM assistant_conversations WHERE id_conversation = ? AND id_user = ?",
            (id_conversation, user["id_user"]),
        )
        if cursor.rowcount == 0:
            raise HTTPException(404, "Percakapan tidak ditemukan.")
        audit_event(
            conn, id_user=user["id_user"], username=user["username"],
            action="assistant_conversation_delete", entity_type="conversation",
            entity_id=id_conversation, result="success",
        )
    return {"detail": "Percakapan dihapus."}
