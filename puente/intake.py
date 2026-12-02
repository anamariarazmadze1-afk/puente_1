"""Process one message from the public form: extract, flag, save, geocode, reply (AGENTS.md, Architecture).

Kept out of the page so the UI holds no business logic.
"""

from uuid import uuid4

from puente import guardrails, replies, seed, store
from puente.config import DEMO_NOW
from puente.extractor import extract

MAX_CHARS = 500


def new_message_id() -> str:
    return f"w{DEMO_NOW:%m%d}-{uuid4().hex[:6]}"


def red_first(text: str, name: str | None = None, phone: str | None = None,
              language: str | None = None) -> dict | None:
    """Life-safety path: keyword safety net BEFORE any AI call (AGENTS.md rule 3).

    If a danger keyword fires, save the message as red right away (the coordinator alert is raised
    with no model or geocoding call) and return the 112 outcome for the page to show at once.
    `language` is a hint for the reply (the page's ES/EN switch). process_message() later replaces
    this stub with the full extraction under the same message_id. Returns None if no keyword fires.
    """
    text = text.strip()[:MAX_CHARS]
    keyword = guardrails.keyword_red(text)
    if not keyword:
        return None
    lang = language if language in ("es", "ca", "en") else None
    stub = {
        "message_id": new_message_id(), "language": lang, "items": [], "location_text": None,
        "available_from": None, "available_until": None, "urgency": "red",
        "urgency_reason": f"safety net: keyword '{keyword}' (AI extraction still running)",
        "needs_verification": False, "flags": [], "follow_up_question": None, "confidence": None,
        "status": "new", "urgency_source": "keyword", "safety_net_keyword": keyword,
    }
    conn = store.connect()
    try:
        store.save_extraction(conn, stub, text, (name or "").strip() or None, (phone or "").strip() or None,
                              DEMO_NOW.isoformat(timespec="minutes"))
    finally:
        conn.close()
    return {"message_id": stub["message_id"], "result": stub, "replies": [("error", replies.text("red", lang))],
            "pending_extraction": True}


def process_message(text: str, name: str | None = None, phone: str | None = None,
                    message_id: str | None = None) -> dict:
    """Handle one public message end to end. Never raises for model or geocoding problems.

    message_id: pass the id from red_first() to replace its stub with the full extraction.
    Returns {"message_id", "result", "replies"}; replies is a list of (style, text), red first.
    """
    text = text.strip()[:MAX_CHARS]
    message_id = message_id or new_message_id()
    result = extract(text, message_id)  # includes guardrails and the keyword safety net

    conn = store.connect()
    try:
        board = store.needs_board(conn)
        result = guardrails.flag_surplus(result, board)
        old = conn.execute("SELECT status FROM messages WHERE id = ?", (message_id,)).fetchone()
        store.save_extraction(conn, result, text, (name or "").strip() or None, (phone or "").strip() or None,
                              DEMO_NOW.isoformat(timespec="minutes"))
        seed.locate(conn, result, quick=True)  # never waits long; failure means needs_follow_up
        if old and old[0] == "closed":  # the coordinator already handled the early red alert
            with conn:
                conn.execute("UPDATE messages SET status = 'closed' WHERE id = ?", (message_id,))
        if store.flag_if_duplicate(conn, message_id):
            result["flags"] = result["flags"] + ["duplicate_suspect"]
    finally:
        conn.close()
    return {"message_id": message_id, "result": result, "replies": replies.for_message(result, board)}
