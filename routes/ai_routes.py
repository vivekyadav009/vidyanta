"""AI Tutor routes with SQLite persistence for users, temporary store for guests, and user isolation."""

import json
import time
from collections import defaultdict, deque
from flask import Blueprint, current_app, jsonify, request
from models import AIConversation, AIMessage, AppSettings, PYQ, db, utcnow
from services.ai_service import MODE_INSTRUCTIONS, get_ai_provider, get_effective_ai_config
from services.auth_helpers import (
    get_current_user,
    get_guest_id,
    is_guest_session,
    require_platform_access,
    resolve_user_semester,
    user_filter,
)
from services.guest_store import get_guest_workspace, next_id, now_iso

ai_bp = Blueprint("ai", __name__, url_prefix="/api/ai")

_RATE_BUCKETS: dict = defaultdict(deque)
RATE_LIMIT_MAX = 20
RATE_LIMIT_WINDOW_SEC = 60


@ai_bp.before_request
def _check_access():
    return require_platform_access()


def _is_rate_limited(client_ip: str) -> bool:
    if current_app.config.get("TESTING"):
        return False
    now = time.monotonic()
    bucket = _RATE_BUCKETS[client_ip]
    while bucket and (now - bucket[0]) > RATE_LIMIT_WINDOW_SEC:
        bucket.popleft()
    if len(bucket) >= RATE_LIMIT_MAX:
        return True
    bucket.append(now)
    return False


def _get_guest_ai_limit() -> int:
    raw = AppSettings.get_value("guest_ai_limit", "5").strip()
    try:
        return max(0, min(1000, int(raw)))
    except ValueError:
        return 5


def _hydrate_cited_pyqs(cited_ids_json: str, guest_ws=None) -> list:
    try:
        ids = json.loads(cited_ids_json or "[]")
    except json.JSONDecodeError:
        ids = []
    if not ids:
        return []
    if guest_ws is not None:
        by_id = {q["id"]: q for q in guest_ws["pyqs"] if q["id"] in ids}
        return [
            {
                "id": by_id[qid]["id"],
                "subject_code": by_id[qid]["subject_code"],
                "year": by_id[qid]["year"],
                "unit": by_id[qid]["unit"],
                "marks": by_id[qid]["marks"],
                "topic": by_id[qid]["topic"],
                "question_text": by_id[qid]["question_text"],
            }
            for qid in ids
            if qid in by_id
        ]

    rows = PYQ.query.filter(PYQ.id.in_(ids)).all()
    by_id = {q.id: q for q in rows}
    ordered = []
    for qid in ids:
        q = by_id.get(qid)
        if q:
            ordered.append(
                {
                    "id": q.id,
                    "subject_code": q.subject_code,
                    "year": q.year,
                    "unit": q.unit,
                    "marks": q.marks,
                    "topic": q.topic,
                    "question_text": q.question_text,
                }
            )
    return ordered


@ai_bp.get("/conversations")
def list_conversations():
    """List saved AI Tutor conversations for the current user."""
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        convs = sorted(ws["ai_conversations"], key=lambda c: c["id"], reverse=True)
        return jsonify({"conversations": [{k: v for k, v in c.items() if k != "messages"} for c in convs]})

    user = get_current_user()
    convs = (
        AIConversation.query.filter(user_filter(AIConversation, user))
        .order_by(AIConversation.updated_at.desc(), AIConversation.id.desc())
        .all()
    )
    return jsonify({"conversations": [c.to_dict() for c in convs]})


@ai_bp.post("/conversations")
def create_conversation():
    """Create a new empty AI Tutor conversation."""
    data = request.get_json(silent=True) or {}
    title = str(data.get("title") or "New Study Doubt").strip()[:200]
    subject_code = str(data.get("subject_code") or "").strip().upper() or None
    mode = str(data.get("mode") or "Simple Explanation").strip()
    if mode not in MODE_INSTRUCTIONS:
        mode = "Simple Explanation"

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        conv = {
            "id": next_id(ws),
            "title": title,
            "subject_code": subject_code,
            "mode": mode,
            "updated_at": now_iso(),
            "messages": [],
        }
        ws["ai_conversations"].append(conv)
        return jsonify({"conversation": conv}), 201

    user = get_current_user()
    sem_id, _active_sem, _course = resolve_user_semester(user)
    conv = AIConversation(
        user_id=user.id if user else None,
        semester_id=sem_id,
        title=title,
        subject_code=subject_code,
        mode=mode,
    )
    db.session.add(conv)
    db.session.commit()
    return jsonify({"conversation": conv.to_dict(include_messages=True)}), 201


@ai_bp.get("/conversations/<int:conv_id>")
def get_conversation(conv_id: int):
    """Fetch a conversation with all messages and cited PYQs."""
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        conv = next((c for c in ws["ai_conversations"] if c["id"] == conv_id), None)
        if conv is None:
            return jsonify({"error": "Conversation not found."}), 404
        out = {**conv}
        out["messages"] = [
            {**m, "cited_pyqs": _hydrate_cited_pyqs(m.get("cited_pyq_ids_json", "[]"), guest_ws=ws)}
            for m in conv.get("messages", [])
        ]
        return jsonify({"conversation": out})

    user = get_current_user()
    conv = AIConversation.query.filter(
        user_filter(AIConversation, user), AIConversation.id == conv_id
    ).first()
    if conv is None:
        return jsonify({"error": "Conversation not found."}), 404

    data = conv.to_dict(include_messages=False)
    messages_out = []
    for m in conv.messages:
        md = m.to_dict()
        md["cited_pyqs"] = _hydrate_cited_pyqs(m.cited_pyq_ids_json)
        messages_out.append(md)
    data["messages"] = messages_out
    return jsonify({"conversation": data})


@ai_bp.delete("/conversations/<int:conv_id>")
def delete_conversation(conv_id: int):
    """Delete a conversation."""
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        before = len(ws["ai_conversations"])
        ws["ai_conversations"] = [c for c in ws["ai_conversations"] if c["id"] != conv_id]
        if len(ws["ai_conversations"]) == before:
            return jsonify({"error": "Conversation not found."}), 404
        return jsonify({"deleted": True})

    user = get_current_user()
    conv = AIConversation.query.filter(
        user_filter(AIConversation, user), AIConversation.id == conv_id
    ).first()
    if conv is None:
        return jsonify({"error": "Conversation not found."}), 404
    db.session.delete(conv)
    db.session.commit()
    return jsonify({"deleted": True})


@ai_bp.post("/ask")
def ask_ai_tutor():
    """Ask Study AI Tutor grounded in active semester's uploaded PYQs."""
    client_ip = request.remote_addr or "127.0.0.1"
    if _is_rate_limited(client_ip):
        return jsonify(
            {"error": "Rate limit exceeded (max 20 questions/minute). Please wait briefly."}
        ), 429

    data = request.get_json(silent=True) or {}
    prompt = str(data.get("prompt") or "").strip()
    if len(prompt) < 2 or len(prompt) > 2500:
        return jsonify({"error": "Prompt must be between 2 and 2500 characters."}), 400

    mode = str(data.get("mode") or "Simple Explanation").strip()
    if mode not in MODE_INSTRUCTIONS:
        mode = "Simple Explanation"

    subject_code = str(data.get("subject_code") or "").strip().upper() or None
    conv_id = data.get("conversation_id")

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        eff = get_effective_ai_config()
        limit = _get_guest_ai_limit()
        if eff["source"] == "admin_for_guest" and limit > 0 and ws["ai_questions_used"] >= limit:
            return jsonify(
                {
                    "error": f"Guest AI limit reached ({limit} questions). Register/Sign In with your own API key or ask Admin to increase the guest limit."
                }
            ), 429

        conv = next((c for c in ws["ai_conversations"] if c["id"] == conv_id), None) if conv_id else None
        if conv is None:
            short_title = prompt[:68] + ("..." if len(prompt) > 68 else "")
            conv = {
                "id": next_id(ws),
                "title": short_title,
                "subject_code": subject_code,
                "mode": mode,
                "updated_at": now_iso(),
                "messages": [],
            }
            ws["ai_conversations"].append(conv)
        else:
            conv["mode"] = mode
            conv["subject_code"] = subject_code
            conv["updated_at"] = now_iso()

        history = [{"role": m["role"], "content": m["content"]} for m in conv["messages"]]
        user_msg = {
            "id": next_id(ws),
            "conversation_id": conv["id"],
            "role": "user",
            "content": prompt,
            "answer_mode": mode,
            "model_used": "",
            "cited_pyq_ids_json": "[]",
            "created_at": now_iso(),
        }
        conv["messages"].append(user_msg)

        provider = get_ai_provider()
        result = provider.ask(
            question=prompt,
            mode=mode,
            subject_code=subject_code,
            history=history,
            guest_ws=ws,
        )
        if result.get("available") and eff["source"] == "admin_for_guest":
            ws["ai_questions_used"] += 1

        cited_ids = result.get("cited_pyq_ids", [])
        assistant_msg = {
            "id": next_id(ws),
            "conversation_id": conv["id"],
            "role": "assistant",
            "content": result["answer"],
            "answer_mode": mode,
            "model_used": result.get("model_used", ""),
            "cited_pyq_ids_json": json.dumps(cited_ids),
            "cited_pyqs": result.get("cited_pyqs", []),
            "created_at": now_iso(),
        }
        conv["messages"].append(assistant_msg)
        return jsonify(
            {
                "conversation": {k: v for k, v in conv.items() if k != "messages"},
                "user_message": user_msg,
                "assistant_message": assistant_msg,
                "available": bool(result.get("available", False)),
                "provider": result.get("provider", "Google Gemini"),
                "model": result.get("model", ""),
            }
        )

    user = get_current_user()
    sem_id, _active_sem, _course = resolve_user_semester(user)
    conv = None
    if conv_id:
        conv = AIConversation.query.filter(
            user_filter(AIConversation, user), AIConversation.id == int(conv_id)
        ).first()
    if conv is None:
        short_title = prompt[:68] + ("..." if len(prompt) > 68 else "")
        conv = AIConversation(
            user_id=user.id if user else None,
            semester_id=sem_id,
            title=short_title,
            subject_code=subject_code,
            mode=mode,
        )
        db.session.add(conv)
        db.session.flush()
    else:
        conv.mode = mode
        conv.subject_code = subject_code
        conv.updated_at = utcnow()

    history = [{"role": m.role, "content": m.content} for m in conv.messages]
    user_msg = AIMessage(
        conversation_id=conv.id,
        role="user",
        content=prompt,
        answer_mode=mode,
        cited_pyq_ids_json="[]",
    )
    db.session.add(user_msg)
    db.session.flush()

    provider = get_ai_provider()
    result = provider.ask(
        question=prompt,
        mode=mode,
        subject_code=subject_code,
        history=history,
    )

    cited_ids = result.get("cited_pyq_ids", [])
    assistant_msg = AIMessage(
        conversation_id=conv.id,
        role="assistant",
        content=result["answer"],
        answer_mode=mode,
        model_used=result.get("model_used", ""),
        cited_pyq_ids_json=json.dumps(cited_ids),
    )
    db.session.add(assistant_msg)
    db.session.commit()

    assistant_dict = assistant_msg.to_dict()
    assistant_dict["cited_pyqs"] = result.get("cited_pyqs", [])

    return jsonify(
        {
            "conversation": conv.to_dict(),
            "user_message": user_msg.to_dict(),
            "assistant_message": assistant_dict,
            "available": bool(result.get("available", False)),
            "provider": result.get("provider", "Google Gemini"),
            "model": result.get("model", ""),
        }
    )
