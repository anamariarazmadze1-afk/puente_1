"""SQLite access: schema, extractions, locations, the needs board, matches and LLM call logging.

See AGENTS.md (Data model; Quantities and the needs board; Matching logic).
"""

import json
import sqlite3
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from puente.config import DB_PATH, DEMO_NOW, DUPLICATE_WINDOW_HOURS

SIMILAR_TEXT = 0.75  # SequenceMatcher ratio that counts as "very similar text"

# Item columns joined with their message's location and state, used by the matcher.
_ITEM_WITH_MESSAGE = """
    SELECT i.*, m.lat, m.lon, m.location_text, m.urgency, m.status AS message_status,
           COALESCE((SELECT SUM(x.quantity) FROM matches x
                     WHERE x.need_item_id = i.id AND x.status IN ('approved', 'confirmed', 'done')), 0) AS covered
    FROM items i JOIN messages m ON m.id = i.message_id
"""

_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY, sender_name TEXT, sender_phone TEXT, timestamp TEXT, text TEXT,
    language TEXT, location_text TEXT, lat REAL, lon REAL, urgency TEXT, urgency_reason TEXT,
    flags TEXT, follow_up_question TEXT, confidence REAL, status TEXT
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT, message_id TEXT, type TEXT, category TEXT, what TEXT,
    quantity REAL, unit TEXT, conditions TEXT, can_deliver INTEGER, available_from TEXT,
    available_until TEXT, capacity_total REAL, capacity_used REAL DEFAULT 0,
    needs_verification INTEGER, verified INTEGER DEFAULT 0, status TEXT
);
CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT, need_item_id INTEGER, offer_item_id INTEGER,
    quantity REAL, reason TEXT, status TEXT, created_at TEXT, approved_at TEXT
);
CREATE TABLE IF NOT EXISTS match_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER, from_status TEXT, to_status TEXT,
    reason TEXT, note TEXT, timestamp TEXT
);
CREATE TABLE IF NOT EXISTS match_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER, side TEXT, token TEXT UNIQUE, language TEXT,
    message_text TEXT, state TEXT DEFAULT 'waiting', active INTEGER DEFAULT 1, created_at TEXT, answered_at TEXT
);
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT, message_id TEXT, step TEXT, model TEXT,
    input_tokens INTEGER, output_tokens INTEGER, timestamp TEXT
);
"""


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Open the database and make sure all tables exist.

    Safe for several users at once: WAL mode lets readers and one writer work together,
    writers wait up to 10 s for a lock, and each page run uses its own short-lived connection.
    """
    conn = sqlite3.connect(db_path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(_SCHEMA)
    columns = {r[1] for r in conn.execute("PRAGMA table_info(matches)")}
    if "pickup_time" not in columns:  # databases created before v1.3
        conn.execute("ALTER TABLE matches ADD COLUMN pickup_time TEXT")
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    """Create all tables if they do not exist."""
    connect(db_path).close()


def save_extraction(
    conn: sqlite3.Connection,
    extraction: dict,
    text: str,
    sender_name: str | None = None,
    sender_phone: str | None = None,
    timestamp: str | None = None,
) -> None:
    """Store one extracted message and its items. Replaces the message if its id already exists.

    `extraction` is the dict returned by `extractor.extract()`. Each item gets
    `capacity_total = quantity` (1 if missing) and `status = "active"`.
    Location and availability belong to the message and are copied to every item.
    lat/lon stay empty until geocoding is added.
    """
    message_id = extraction["message_id"]
    with conn:
        conn.execute("DELETE FROM items WHERE message_id = ?", (message_id,))
        conn.execute(
            "INSERT OR REPLACE INTO messages (id, sender_name, sender_phone, timestamp, text, language,"
            " location_text, urgency, urgency_reason, flags, follow_up_question, confidence, status)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (message_id, sender_name, sender_phone, timestamp, text, extraction.get("language"),
             extraction.get("location_text"), extraction["urgency"], extraction.get("urgency_reason"),
             json.dumps(extraction.get("flags", [])), extraction.get("follow_up_question"),
             extraction.get("confidence"), extraction["status"]),
        )
        for item in extraction.get("items", []):
            quantity = item.get("quantity")
            conn.execute(
                "INSERT INTO items (message_id, type, category, what, quantity, unit, conditions,"
                " can_deliver, available_from, available_until, capacity_total, capacity_used,"
                " needs_verification, verified, status)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 0, 'active')",
                (message_id, item["type"], item["category"], item["what"], quantity, item.get("unit"),
                 item.get("conditions"), item.get("can_deliver"), extraction.get("available_from"),
                 extraction.get("available_until"), quantity if quantity is not None else 1,
                 int(bool(item.get("needs_verification")))),
            )


def needs_board(conn: sqlite3.Connection) -> dict[str, dict]:
    """Compare open needs with remaining offers per `what` (AGENTS.md, Quantities and the needs board).

    Returns {what: {"open_need": float, "offer_left": float, "level": "Needed" | "OK" | "Enough"}}.
    Counts only items that are still open (status active or partly_covered) from messages that are
    not declined or under review. Offers from red messages are left out (they are never matched),
    and so are unverified offers (v1.6): they cannot be matched until a coordinator verifies them.
    """
    rows = conn.execute(
        """
        SELECT i.what, i.type, i.capacity_total, i.capacity_used, i.needs_verification, i.verified, m.urgency,
               COALESCE((SELECT SUM(x.quantity) FROM matches x
                         WHERE x.need_item_id = i.id AND x.status IN ('approved', 'confirmed', 'done')), 0) AS covered
        FROM items i JOIN messages m ON m.id = i.message_id
        WHERE i.status IN ('active', 'partly_covered')
          AND m.status NOT IN ('declined', 'needs_review')
        """
    ).fetchall()
    totals: dict[str, dict] = {}
    for row in rows:
        entry = totals.setdefault(row["what"], {"open_need": 0.0, "offer_left": 0.0})
        if row["type"] == "need":
            entry["open_need"] += max(row["capacity_total"] - row["covered"], 0)
        elif row["urgency"] != "red" and not (row["needs_verification"] and not row["verified"]):
            entry["offer_left"] += max(row["capacity_total"] - row["capacity_used"], 0)
    for entry in totals.values():
        need, offer = entry["open_need"], entry["offer_left"]
        if offer < need:
            entry["level"] = "Needed"
        elif offer > 2 * need:  # includes offers with no open needs at all
            entry["level"] = "Enough"
        else:
            entry["level"] = "OK"
    return totals


def set_location(conn: sqlite3.Connection, message_id: str, lat: float | None, lon: float | None) -> None:
    """Store a message's coordinates after geocoding. Items share their message's location."""
    with conn:
        conn.execute("UPDATE messages SET lat = ?, lon = ? WHERE id = ?", (lat, lon, message_id))


def open_needs(conn: sqlite3.Connection) -> list[dict]:
    """Needs that can be matched: still open, located, and not from red, declined or review messages."""
    rows = conn.execute(
        _ITEM_WITH_MESSAGE + """
        WHERE i.type = 'need' AND i.status IN ('active', 'partly_covered')
          AND m.urgency != 'red' AND m.status NOT IN ('declined', 'needs_review')
          AND m.lat IS NOT NULL
        ORDER BY i.message_id, i.id"""
    ).fetchall()
    return [dict(r) for r in rows]


def unmatchable_needs(conn: sqlite3.Connection) -> list[dict]:
    """Open needs the matcher skips: from red messages (handled by the alert, rule 2) or without a
    location (waiting for info, rule 9). Closed, declined and review messages are left out."""
    rows = conn.execute(
        _ITEM_WITH_MESSAGE + """
        WHERE i.type = 'need' AND i.status IN ('active', 'partly_covered')
          AND m.status NOT IN ('declined', 'needs_review', 'closed')
          AND (m.urgency = 'red' OR m.lat IS NULL)
        ORDER BY i.message_id, i.id"""
    ).fetchall()
    return [dict(r) for r in rows]


def open_offers(conn: sqlite3.Connection) -> list[dict]:
    """Offers with capacity left, from messages that may be matched (not red, declined or under review).

    The matcher applies the remaining filters (compatible item, time, verification, distance).
    """
    rows = conn.execute(
        _ITEM_WITH_MESSAGE + """
        WHERE i.type = 'offer' AND i.status = 'active' AND i.capacity_used < i.capacity_total
          AND m.urgency != 'red' AND m.status NOT IN ('declined', 'needs_review')"""
    ).fetchall()
    return [dict(r) for r in rows]


def alert_offers(conn: sqlite3.Connection, message_id: str) -> list[dict]:
    """Offers stored with a red message: shown in its alert card, never sent to the matcher (rule 2)."""
    rows = conn.execute(
        "SELECT i.* FROM items i JOIN messages m ON m.id = i.message_id"
        " WHERE i.message_id = ? AND i.type = 'offer' AND m.urgency = 'red'", (message_id,)
    ).fetchall()
    return [dict(r) for r in rows]


def save_proposals(conn: sqlite3.Connection, need_item_id: int, proposals: list[dict]) -> None:
    """Replace a need's proposed matches with new ones (approved and rejected matches are kept).

    Each proposal: {"offer_item_id", "quantity", "reason"}.
    """
    with conn:
        conn.execute("DELETE FROM matches WHERE need_item_id = ? AND status = 'proposed'", (need_item_id,))
        conn.executemany(
            "INSERT INTO matches (need_item_id, offer_item_id, quantity, reason, status, created_at)"
            " VALUES (?, ?, ?, ?, 'proposed', ?)",
            [(need_item_id, p["offer_item_id"], p["quantity"], p["reason"],
              DEMO_NOW.isoformat(timespec="minutes")) for p in proposals],
        )


def approve_match(conn: sqlite3.Connection, match_id: int) -> float:
    """Approve a proposed match and update capacities and statuses. Returns the quantity matched.

    The quantity is re-checked now: the smaller of the need's open quantity and the offer's
    remaining capacity. The offer becomes `full` when used up; the need becomes `partly_covered`
    or `covered`, and its message `matched` once all its needs are covered.
    Raises ValueError if the match is not proposed or nothing is left to match.
    """
    match = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
    if match is None or match["status"] != "proposed":
        raise ValueError(f"match {match_id} is not a proposed match")
    need = dict(conn.execute(_ITEM_WITH_MESSAGE + " WHERE i.id = ?", (match["need_item_id"],)).fetchone())
    offer = dict(conn.execute("SELECT * FROM items WHERE id = ?", (match["offer_item_id"],)).fetchone())
    quantity = min(need["capacity_total"] - need["covered"], offer["capacity_total"] - offer["capacity_used"])
    if quantity <= 0:
        raise ValueError(f"match {match_id}: nothing left to match")

    used = offer["capacity_used"] + quantity
    covered = need["covered"] + quantity
    with conn:
        conn.execute("UPDATE matches SET status = 'approved', quantity = ?, approved_at = ? WHERE id = ?",
                     (quantity, DEMO_NOW.isoformat(timespec="minutes"), match_id))
        _log_event(conn, match_id, "proposed", "approved", note=f"{quantity:g} matched")
        conn.execute("UPDATE items SET capacity_used = ?, status = ? WHERE id = ?",
                     (used, "full" if used >= offer["capacity_total"] else "active", offer["id"]))
        conn.execute("UPDATE items SET status = ? WHERE id = ?",
                     ("covered" if covered >= need["capacity_total"] else "partly_covered", need["id"]))
        still_open = conn.execute(
            "SELECT COUNT(*) FROM items WHERE message_id = ? AND type = 'need' AND status != 'covered'",
            (need["message_id"],)).fetchone()[0]
        if still_open == 0:
            conn.execute("UPDATE messages SET status = 'matched' WHERE id = ?", (need["message_id"],))
    return quantity


def reject_match(conn: sqlite3.Connection, match_id: int) -> None:
    """Mark a proposed match as rejected. Capacities do not change."""
    with conn:
        if conn.execute("UPDATE matches SET status = 'rejected' WHERE id = ? AND status = 'proposed'",
                        (match_id,)).rowcount:
            _log_event(conn, match_id, "proposed", "rejected")


# --- Follow-up after approval (v1.3): confirmed, done, failed, with an audit trail ---

FAIL_REASONS = {"no_show": "No-show", "offer_not_real": "Offer not real",
                "need_already_solved": "Need already solved", "other": "Other"}


def _log_event(conn: sqlite3.Connection, match_id: int, from_status: str, to_status: str,
               reason: str | None = None, note: str | None = None) -> None:
    """One row in match_events (call inside the caller's transaction). Time is DEMO_NOW."""
    conn.execute("INSERT INTO match_events (match_id, from_status, to_status, reason, note, timestamp)"
                 " VALUES (?, ?, ?, ?, ?, ?)",
                 (match_id, from_status, to_status, reason, note, DEMO_NOW.isoformat(timespec="minutes")))


def _match_in(conn: sqlite3.Connection, match_id: int, allowed: tuple[str, ...]) -> sqlite3.Row:
    match = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
    if match is None or match["status"] not in allowed:
        status = match["status"] if match else "missing"
        raise ValueError(f"match {match_id} is {status}; allowed from: {', '.join(allowed)}")
    return match


def _refresh_message(conn: sqlite3.Connection, message_id: str) -> None:
    """A message is matched when all its needs are covered, and open again when one reopens."""
    still_open = conn.execute(
        "SELECT COUNT(*) FROM items WHERE message_id = ? AND type = 'need' AND status != 'covered'",
        (message_id,)).fetchone()[0]
    current = conn.execute("SELECT status FROM messages WHERE id = ?", (message_id,)).fetchone()["status"]
    if still_open == 0:
        conn.execute("UPDATE messages SET status = 'matched' WHERE id = ?", (message_id,))
    elif current == "matched":
        conn.execute("UPDATE messages SET status = 'active' WHERE id = ?", (message_id,))


def _refresh_need(conn: sqlite3.Connection, need_item_id: int) -> None:
    """Recompute a need's status from the matches that still hold, then its message's status."""
    need = conn.execute(_ITEM_WITH_MESSAGE + " WHERE i.id = ?", (need_item_id,)).fetchone()
    if need["covered"] >= need["capacity_total"]:
        status = "covered"
    else:
        status = "partly_covered" if need["covered"] > 0 else "active"
    conn.execute("UPDATE items SET status = ? WHERE id = ?", (status, need_item_id))
    _refresh_message(conn, need["message_id"])


def confirm_match(conn: sqlite3.Connection, match_id: int, pickup_time: str) -> None:
    """approved -> confirmed, with an agreed pickup time (HH:MM)."""
    try:
        datetime.strptime(pickup_time or "", "%H:%M")
    except ValueError:
        raise ValueError("pickup time must be HH:MM, e.g. 12:00") from None
    _match_in(conn, match_id, ("approved",))
    with conn:
        conn.execute("UPDATE matches SET status = 'confirmed', pickup_time = ? WHERE id = ?", (pickup_time, match_id))
        _log_event(conn, match_id, "approved", "confirmed", note=f"Pickup at {pickup_time}")


def complete_match(conn: sqlite3.Connection, match_id: int, note: str | None = None) -> None:
    """approved or confirmed -> done. Capacities stay as they are."""
    match = _match_in(conn, match_id, ("approved", "confirmed"))
    with conn:
        conn.execute("UPDATE matches SET status = 'done' WHERE id = ?", (match_id,))
        _log_event(conn, match_id, match["status"], "done", note=note)


def fail_match(conn: sqlite3.Connection, match_id: int, reason: str, note: str | None = None) -> None:
    """approved or confirmed -> failed.

    Gives the matched quantity back to the offer and reopens the need so it can be matched again.
    "need_already_solved": the need is marked covered instead of reopened.
    "offer_not_real": the offer is also declined and its message flagged offer_not_real.
    """
    if reason not in FAIL_REASONS:
        raise ValueError(f"unknown reason {reason!r}; use one of {', '.join(FAIL_REASONS)}")
    match = _match_in(conn, match_id, ("approved", "confirmed"))
    offer = conn.execute("SELECT * FROM items WHERE id = ?", (match["offer_item_id"],)).fetchone()
    used = max((offer["capacity_used"] or 0) - (match["quantity"] or 0), 0)
    if reason == "offer_not_real":
        offer_status = "declined"
    else:
        offer_status = "active" if offer["status"] in ("active", "full") else offer["status"]
    with conn:
        conn.execute("UPDATE matches SET status = 'failed' WHERE id = ?", (match_id,))
        conn.execute("UPDATE items SET capacity_used = ?, status = ? WHERE id = ?", (used, offer_status, offer["id"]))
        if reason == "need_already_solved":
            conn.execute("UPDATE items SET status = 'covered' WHERE id = ?", (match["need_item_id"],))
            need_message = conn.execute("SELECT message_id FROM items WHERE id = ?",
                                        (match["need_item_id"],)).fetchone()[0]
            _refresh_message(conn, need_message)
        else:
            _refresh_need(conn, match["need_item_id"])
        _log_event(conn, match_id, match["status"], "failed", reason=reason, note=note)
    if reason == "offer_not_real":
        add_flag(conn, offer["message_id"], "offer_not_real")


def match_history(conn: sqlite3.Connection, match_id: int) -> list[dict]:
    """The audit trail of one match, oldest first."""
    return [dict(r) for r in conn.execute("SELECT * FROM match_events WHERE match_id = ? ORDER BY id", (match_id,))]


def match_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """How many matches are approved, confirmed, done and failed."""
    counts = dict(conn.execute("SELECT status, COUNT(*) FROM matches GROUP BY status").fetchall())
    return {s: counts.get(s, 0) for s in ("approved", "confirmed", "done", "failed")}


def match_lines(conn: sqlite3.Connection) -> list[dict]:
    """Need-to-offer pairs for the map: proposed (still possible), approved, confirmed and done."""
    rows = _match_rows(conn, ("proposed", "approved", "confirmed", "done"), with_contacts=False)
    return [m for m in rows if m["status"] != "proposed"
            or (m["offer_left"] > 0 and m["offer_status"] == "active"
                and m["need_status"] in ("active", "partly_covered"))]


# --- Dashboard helpers ---

def reset_data(conn: sqlite3.Connection) -> None:
    """Delete all messages, items and matches. The llm_calls cost log is kept."""
    with conn:
        conn.execute("DELETE FROM matches")
        conn.execute("DELETE FROM items")
        conn.execute("DELETE FROM messages")


def counters(conn: sqlite3.Connection) -> dict[str, int]:
    """Numbers for the top bar: open (new) messages, unhandled red alerts, needs waiting in the queue."""
    one = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    return {
        "new": one("SELECT COUNT(*) FROM messages WHERE status = 'new'"),
        "red": one("SELECT COUNT(*) FROM messages WHERE urgency = 'red' AND status != 'closed'"),
        # Needs with at least one proposal: the same number as the match queue's "N needs waiting".
        "needs_waiting": len({m["need_item_id"] for m in pending_matches(conn)}),
    }


def red_alerts(conn: sqlite3.Connection) -> list[dict]:
    """Unhandled red messages, newest first, with the offers from the same message (rule 2)."""
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM messages WHERE urgency = 'red' AND status != 'closed' ORDER BY timestamp DESC")]
    for row in rows:
        row["offers"] = alert_offers(conn, row["id"])
    return rows


def mark_handled(conn: sqlite3.Connection, message_id: str) -> None:
    """A coordinator handled a red alert: the message is closed and leaves the banner."""
    with conn:
        conn.execute("UPDATE messages SET status = 'closed' WHERE id = ? AND urgency = 'red'", (message_id,))


def mark_verified(conn: sqlite3.Connection, item_id: int) -> None:
    """A coordinator verified a medical or care volunteer, who can now be matched (rule 5)."""
    with conn:
        conn.execute("UPDATE items SET verified = 1 WHERE id = ? AND needs_verification = 1", (item_id,))


def map_items(conn: sqlite3.Connection) -> list[dict]:
    """Located items for the map: open needs and offers with capacity left. No phone numbers."""
    rows = conn.execute(
        """SELECT i.id, i.message_id, i.type, i.what, i.quantity, i.unit, i.conditions, i.status,
                  i.capacity_total, i.capacity_used, i.needs_verification, i.verified,
                  m.text, m.location_text, m.lat, m.lon, m.urgency, m.flags, m.timestamp
           FROM items i JOIN messages m ON m.id = i.message_id
           WHERE m.lat IS NOT NULL AND m.status NOT IN ('declined', 'needs_review', 'closed')
             AND i.status IN ('active', 'partly_covered')""").fetchall()
    return [dict(r) for r in rows]


def review_messages(conn: sqlite3.Connection) -> list[dict]:
    """Messages waiting for a coordinator: needs_review and needs_follow_up."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM messages WHERE status IN ('needs_review', 'needs_follow_up') ORDER BY timestamp DESC")]


def unverified_volunteers(conn: sqlite3.Connection) -> list[dict]:
    """Offers that need verification and are not verified yet."""
    return [dict(r) for r in conn.execute(
        """SELECT i.*, m.text, m.sender_name, m.location_text FROM items i
           JOIN messages m ON m.id = i.message_id
           WHERE i.type = 'offer' AND i.needs_verification = 1 AND i.verified = 0""")]


def _match_rows(conn: sqlite3.Connection, status: str | tuple[str, ...], with_contacts: bool) -> list[dict]:
    statuses = (status,) if isinstance(status, str) else tuple(status)
    contacts = (", nm.sender_name AS need_name, nm.sender_phone AS need_phone,"
                " om.sender_name AS offer_name, om.sender_phone AS offer_phone") if with_contacts else ""
    rows = conn.execute(
        f"""SELECT x.*, n.what AS need_what, n.quantity AS need_quantity, n.unit AS need_unit, n.status AS need_status,
                   n.conditions AS need_conditions, n.message_id AS need_message,
                   o.what AS offer_what, o.unit AS offer_unit, o.conditions AS offer_conditions,
                   o.message_id AS offer_message, o.capacity_total - o.capacity_used AS offer_left, o.status AS offer_status,
                   nm.location_text AS need_location, om.location_text AS offer_location,
                   nm.lat AS need_lat, nm.lon AS need_lon, om.lat AS offer_lat, om.lon AS offer_lon,
                   nm.text AS need_text, om.text AS offer_text, nm.urgency AS need_urgency,
                   nm.timestamp AS need_timestamp, om.timestamp AS offer_timestamp,
                   nm.sender_name AS need_sender, om.sender_name AS offer_sender,
                   nm.language AS need_language, om.language AS offer_language
                   {contacts}
            FROM matches x
            JOIN items n ON n.id = x.need_item_id JOIN messages nm ON nm.id = n.message_id
            JOIN items o ON o.id = x.offer_item_id JOIN messages om ON om.id = o.message_id
            WHERE x.status IN ({",".join("?" * len(statuses))}) ORDER BY x.id""", statuses).fetchall()
    return [dict(r) for r in rows]


def pending_matches(conn: sqlite3.Connection) -> list[dict]:
    """Proposed matches that can still be approved, for the queue (coordinator only).

    Includes both messages' text, urgency, time and sender name; never phone numbers (rule 8).

    Proposals whose offer is now full or whose need is now covered are hidden; the next
    "Run matcher" replaces them.
    """
    return [m for m in _match_rows(conn, "proposed", with_contacts=False)
            if m["offer_left"] > 0 and m["offer_status"] == "active"
            and m["need_status"] in ("active", "partly_covered")]


def approved_matches(conn: sqlite3.Connection) -> list[dict]:
    """Approved matches with both sides' contact details: shared only after approval (rule 8)."""
    return _match_rows(conn, "approved", with_contacts=True)


def active_matches(conn: sqlite3.Connection) -> list[dict]:
    """Approved and confirmed matches (being carried out), with contacts (rule 8: after approval)."""
    return _match_rows(conn, ("approved", "confirmed"), with_contacts=True)


def finished_matches(conn: sqlite3.Connection) -> list[dict]:
    """Done and failed matches, most recent first."""
    return list(reversed(_match_rows(conn, ("done", "failed"), with_contacts=True)))


def message_detail(conn: sqlite3.Connection, message_id: str) -> dict | None:
    """One message with all its items, for the dashboard's detail panel. None if it does not exist."""
    row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if row is None:
        return None
    detail = dict(row)
    detail["flags"] = json.loads(detail["flags"] or "[]")
    detail["items"] = [dict(r) for r in conn.execute(
        "SELECT * FROM items WHERE message_id = ? ORDER BY id", (message_id,))]
    return detail


def all_messages(conn: sqlite3.Connection) -> list[dict]:
    """Every message, newest first, with its item count. No phone numbers."""
    rows = conn.execute(
        """SELECT m.id, m.timestamp, m.text, m.language, m.location_text, m.urgency, m.flags, m.status,
                  m.sender_name, (SELECT COUNT(*) FROM items i WHERE i.message_id = m.id) AS item_count
           FROM messages m ORDER BY m.timestamp DESC, m.id DESC""").fetchall()
    return [dict(r) for r in rows]


# Coordinator review actions and the message status they set (AGENTS.md status values).
_REVIEW_ACTIONS = {"reviewed": "active", "dismissed": "declined"}


def set_message_status(conn: sqlite3.Connection, message_id: str, action: str) -> str:
    """A coordinator marks a message "reviewed" (status active) or "dismissed" (status declined).

    Only these two actions are allowed. Returns the new status. Raises ValueError otherwise.
    A message with items but no location stays needs_follow_up when "reviewed": it waits for
    its location (AGENTS.md rule 9). Dismissing always works.
    """
    if action not in _REVIEW_ACTIONS:
        raise ValueError(f"unknown review action: {action!r}")
    row = conn.execute(
        "SELECT m.lat, (SELECT COUNT(*) FROM items i WHERE i.message_id = m.id) AS n FROM messages m WHERE m.id = ?",
        (message_id,)).fetchone()
    if row is None:
        raise ValueError(f"message {message_id!r} not found")
    status = _REVIEW_ACTIONS[action]
    if action == "reviewed" and row["lat"] is None and row["n"]:
        status = "needs_follow_up"
    with conn:
        conn.execute("UPDATE messages SET status = ? WHERE id = ?", (status, message_id))
    return status


def find_duplicate(conn: sqlite3.Connection, message_id: str) -> str | None:
    """The earlier message this one probably repeats, or None (AGENTS.md, duplicate_suspect rule).

    A duplicate arrived up to DUPLICATE_WINDOW_HOURS earlier (demo time), shares at least one
    item `what`, and comes from the same phone number or has very similar text.
    """
    msg = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if msg is None or not msg["timestamp"]:
        return None
    whats = {r[0] for r in conn.execute("SELECT what FROM items WHERE message_id = ?", (message_id,))}
    if not whats:
        return None
    start = (datetime.fromisoformat(msg["timestamp"]) - timedelta(hours=DUPLICATE_WINDOW_HOURS)).isoformat(timespec="minutes")
    earlier = conn.execute(
        "SELECT * FROM messages WHERE id != ? AND timestamp >= ? AND timestamp <= ? ORDER BY timestamp",
        (message_id, start, msg["timestamp"])).fetchall()
    for other in earlier:
        if other["timestamp"] == msg["timestamp"] and other["id"] > message_id:
            continue  # same minute: only the later id is the duplicate
        other_whats = {r[0] for r in conn.execute("SELECT what FROM items WHERE message_id = ?", (other["id"],))}
        if not whats & other_whats:
            continue
        same_phone = bool(msg["sender_phone"]) and msg["sender_phone"] == other["sender_phone"]
        similar = SequenceMatcher(None, (msg["text"] or "").lower(), (other["text"] or "").lower()).ratio() >= SIMILAR_TEXT
        if same_phone or similar:
            return other["id"]
    return None


def add_flag(conn: sqlite3.Connection, message_id: str, flag: str) -> None:
    """Add a code-set flag (e.g. duplicate_suspect) to a stored message, if it is not there yet."""
    row = conn.execute("SELECT flags FROM messages WHERE id = ?", (message_id,)).fetchone()
    if row is None:
        return
    flags = json.loads(row["flags"] or "[]")
    if flag not in flags:
        with conn:
            conn.execute("UPDATE messages SET flags = ? WHERE id = ?", (json.dumps(flags + [flag]), message_id))


def flag_if_duplicate(conn: sqlite3.Connection, message_id: str) -> str | None:
    """Set duplicate_suspect when the message repeats an earlier one. Returns that message's id.

    Only a warning for the coordinator: nothing is blocked or deleted.
    """
    original = find_duplicate(conn, message_id)
    if original:
        add_flag(conn, message_id, "duplicate_suspect")
    return original


def decided_pairs(conn: sqlite3.Connection, need_item_id: int) -> set[int]:
    """Offers already approved or rejected for this need, so re-running the matcher skips them."""
    return {r[0] for r in conn.execute(
        "SELECT offer_item_id FROM matches WHERE need_item_id = ? AND status IN ('approved', 'rejected', 'confirmed', 'done', 'failed')",
        (need_item_id,))}


def log_llm_call(
    message_id: str | None,
    step: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    db_path: Path = DB_PATH,
) -> None:
    """Record one LLM call. Timestamp is wall-clock time of the call (for cost, not demo logic)."""
    conn = connect(db_path)
    try:
        with conn:  # commits on success
            conn.execute(
                "INSERT INTO llm_calls (message_id, step, model, input_tokens, output_tokens, timestamp)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (message_id, step, model, input_tokens, output_tokens,
                 datetime.now().isoformat(timespec="seconds")),
            )
    finally:
        conn.close()


# --- Simulated notifications with confirm links (v1.4) ---

TOKEN_SIDES = ("need", "offer")


def match_detail(conn: sqlite3.Connection, match_id: int) -> dict | None:
    """One match with both sides and contacts (any status), or None."""
    rows = _match_rows(conn, ("proposed", "approved", "rejected", "confirmed", "done", "failed"), with_contacts=True)
    return next((m for m in rows if m["id"] == match_id), None)


def save_notifications(conn: sqlite3.Connection, match_id: int, pickup_time: str | None,
                       messages: list[dict]) -> None:
    """Store the two simulated messages and their confirm tokens for an approved match.

    `messages`: one dict per side with side, token, language, text. Older links of this match stop
    working. The pickup time is saved on the match when given (HH:MM).
    """
    if pickup_time:
        datetime.strptime(pickup_time, "%H:%M")  # ValueError if it is not HH:MM
    _match_in(conn, match_id, ("approved",))
    now = DEMO_NOW.isoformat(timespec="minutes")
    with conn:
        conn.execute("UPDATE match_tokens SET active = 0 WHERE match_id = ?", (match_id,))
        for m in messages:
            conn.execute("INSERT INTO match_tokens (match_id, side, token, language, message_text, created_at)"
                         " VALUES (?, ?, ?, ?, ?, ?)", (match_id, m["side"], m["token"], m["language"], m["text"], now))
        if pickup_time:
            conn.execute("UPDATE matches SET pickup_time = ? WHERE id = ?", (pickup_time, match_id))
        _log_event(conn, match_id, "approved", "approved",
                   note="Notified both sides (simulated)" + (f", pickup at {pickup_time}" if pickup_time else ""))


def match_notifications(conn: sqlite3.Connection, match_id: int) -> list[dict]:
    """The current (active) simulated messages of a match, need side first."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM match_tokens WHERE match_id = ? AND active = 1 ORDER BY side = 'offer', id", (match_id,))]


def _token_row(conn: sqlite3.Connection, token: str | None) -> sqlite3.Row | None:
    if not token or len(token) > 100:
        return None
    return conn.execute("SELECT t.*, x.status AS match_status FROM match_tokens t JOIN matches x ON x.id = t.match_id"
                        " WHERE t.token = ?", (token,)).fetchone()


def token_view(conn: sqlite3.Connection, token: str | None) -> tuple[str, dict | None]:
    """What the public confirm page may show for a token.

    Returns ("ok", view) for a working link, else ("used", None) or ("invalid", None): no data at all.
    The view holds only this match, seen from this side: own item, the other side's first name and
    phone (shared because the match is approved, rule 8), the other side's place and the pickup time.
    """
    row = _token_row(conn, token)
    if row is None or not row["active"] or row["match_status"] not in ("approved", "confirmed"):
        return "invalid", None
    if row["state"] != "waiting":
        return "used", {"language": row["language"]}
    m = match_detail(conn, row["match_id"])
    me, other = (("need", "offer") if row["side"] == "need" else ("offer", "need"))
    return "ok", {
        "side": row["side"], "language": row["language"], "what": m[f"{me}_what"], "quantity": m["quantity"],
        "unit": m[f"{me}_unit"], "other_name": m[f"{other}_name"], "other_phone": m[f"{other}_phone"],
        "other_place": m[f"{other}_location"], "own_place": m[f"{me}_location"], "pickup_time": m["pickup_time"],
    }


def answer_token(conn: sqlite3.Connection, token: str | None, answer: str) -> str:
    """Record "confirmed" or "cant_make_it" for one side. Each link answers once.

    Returns "invalid", "used", "recorded", or "confirmed_both" when this answer completes both
    confirmations: the match then moves approved -> confirmed. "cant_make_it" never fails the match;
    it only flags the card for the coordinator.
    """
    if answer not in ("confirmed", "cant_make_it"):
        raise ValueError(f"unknown answer {answer!r}")
    status, _ = token_view(conn, token)
    if status != "ok":
        return status
    row = _token_row(conn, token)
    now = DEMO_NOW.isoformat(timespec="minutes")
    with conn:
        if not conn.execute("UPDATE match_tokens SET state = ?, answered_at = ? WHERE id = ? AND state = 'waiting'"
                            " AND active = 1", (answer, now, row["id"])).rowcount:
            return "used"  # answered in another tab a moment ago
        side_word = "Need" if row["side"] == "need" else "Offer"
        text = "confirmed via link" if answer == "confirmed" else "can't make it (via link)"
        _log_event(conn, row["match_id"], row["match_status"], row["match_status"], note=f"{side_word} side {text}")
        states = [r[0] for r in conn.execute("SELECT state FROM match_tokens WHERE match_id = ? AND active = 1",
                                            (row["match_id"],))]
        if row["match_status"] == "approved" and len(states) == 2 and all(s == "confirmed" for s in states):
            conn.execute("UPDATE matches SET status = 'confirmed' WHERE id = ?", (row["match_id"],))
            pickup = conn.execute("SELECT pickup_time FROM matches WHERE id = ?", (row["match_id"],)).fetchone()[0]
            _log_event(conn, row["match_id"], "approved", "confirmed", note="Confirmed by both sides"
                       + (f", pickup at {pickup}" if pickup else ", time to agree by phone"))
            return "confirmed_both"
    return "recorded"
