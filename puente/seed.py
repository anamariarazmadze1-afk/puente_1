"""Build a database from a saved extraction run (no LLM calls), then geocode every message.

Used by the eval and the matcher test so their data is reproducible; the dashboard's
"Load seed messages" button can reuse it.
"""

import json
import sqlite3
from pathlib import Path

from puente import store
from puente.tools.geocode import geocode


def locate(conn: sqlite3.Connection, extraction: dict, quick: bool = False) -> dict | None:
    """Geocode one stored message and save lat/lon. Items without a location become needs_follow_up.

    quick=True (public form): at most 2 network lookups and no waiting on retries.
    """
    place = geocode(extraction.get("location_text"), quick=quick)
    if place:
        store.set_location(conn, extraction["message_id"], place["lat"], place["lon"])
    elif extraction.get("items") and extraction["status"] == "new":
        with conn:
            conn.execute("UPDATE messages SET status = 'needs_follow_up' WHERE id = ?", (extraction["message_id"],))
    return place


def add_location(conn: sqlite3.Connection, message_id: str, location_text: str) -> dict | None:
    """A coordinator adds the location a message was missing (the follow-up answer).

    Geocodes the text (cache first, quick mode so the dashboard never hangs). If found, stores the
    text and coordinates and moves the message from needs_follow_up to active, so its needs can be
    matched. If not found, nothing changes and None is returned.
    """
    text = (location_text or "").strip()
    if not text:
        return None
    place = geocode(text, quick=True)
    if place is None:
        return None
    with conn:
        conn.execute("UPDATE messages SET location_text = ?, lat = ?, lon = ?, "
                     "status = CASE WHEN status = 'needs_follow_up' THEN 'active' ELSE status END WHERE id = ?",
                     (text, place["lat"], place["lon"], message_id))
    return place


def load_run(conn: sqlite3.Connection, run_json: Path) -> int:
    """Replace all messages, items and matches with a saved extractor run, geocoded. Returns the count.

    No model calls. Uses the geocode cache, so it is fast once the seeds have been geocoded.
    """
    store.reset_data(conn)
    rows = json.loads(run_json.read_text(encoding="utf-8"))["results"]
    for row in rows:
        seed, extraction = row["seed"], dict(row["extraction"])
        store.save_extraction(conn, extraction, seed["text"], seed["sender_name"],
                              seed["sender_phone"], seed["timestamp"])
        locate(conn, extraction)
        store.flag_if_duplicate(conn, extraction["message_id"])  # rows are in time order
    return len(rows)


def build_from_run(db_path: Path, run_json: Path) -> sqlite3.Connection:
    """Create a fresh database at db_path from a saved extractor run (e.g. extractor_run3.json)."""
    for suffix in ("", "-wal", "-shm"):  # WAL mode keeps two companion files
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)
    conn = store.connect(db_path)
    load_run(conn, run_json)
    return conn
