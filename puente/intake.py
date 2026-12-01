"""Process one message from the public form: extract, flag, save, geocode, reply (AGENTS.md, Architecture).

Kept out of the page so the UI holds no business logic.
"""

from uuid import uuid4

from puente import guardrails, replies, seed, store
from puente.config import DEMO_NOW
from puente.extractor import extract

MAX_CHARS = 500


def process_message(text: str, name: str | None = None, phone: str | None = None) -> dict:
    """Handle one public message end to end. Never raises for model or geocoding problems.

    Returns {"message_id", "result", "replies"}; replies is a list of (style, text), red first.
    """
    text = text.strip()[:MAX_CHARS]
    message_id = f"w{DEMO_NOW:%m%d}-{uuid4().hex[:6]}"
    result = extract(text, message_id)  # includes guardrails and the keyword safety net

    conn = store.connect()
    try:
        board = store.needs_board(conn)
        result = guardrails.flag_surplus(result, board)
        store.save_extraction(conn, result, text, (name or "").strip() or None, (phone or "").strip() or None,
                              DEMO_NOW.isoformat(timespec="minutes"))
        seed.locate(conn, result, quick=True)  # never waits long; failure means needs_follow_up
        if store.flag_if_duplicate(conn, message_id):
            result["flags"] = result["flags"] + ["duplicate_suspect"]
    finally:
        conn.close()
    return {"message_id": message_id, "result": result, "replies": replies.for_message(result, board)}
