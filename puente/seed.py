"""Build a database from a saved extraction run (no LLM calls), then geocode every message.

Used by the eval and the matcher test so their data is reproducible; the dashboard's
"Load seed messages" button can reuse it.
"""

import json
import sqlite3
from pathlib import Path

from puente import store
from puente.tools.geocode import geocode


def locate(conn: sqlite3.Connection, extraction: dict) -> dict | None:
    """Geocode one stored message and save lat/lon. Items without a location become needs_follow_up."""
    place = geocode(extraction.get("location_text"))
    if place:
        store.set_location(conn, extraction["message_id"], place["lat"], place["lon"])
    elif extraction.get("items") and extraction["status"] == "new":
        with conn:
            conn.execute("UPDATE messages SET status = 'needs_follow_up' WHERE id = ?", (extraction["message_id"],))
    return place


def build_from_run(db_path: Path, run_json: Path) -> sqlite3.Connection:
    """Create a fresh database at db_path from a saved extractor run (e.g. extractor_run3.json)."""
    db_path.unlink(missing_ok=True)
    conn = store.connect(db_path)
    for row in json.loads(run_json.read_text(encoding="utf-8"))["results"]:
        seed, extraction = row["seed"], row["extraction"]
        store.save_extraction(conn, extraction, seed["text"], seed["sender_name"],
                              seed["sender_phone"], seed["timestamp"])
        locate(conn, extraction)
    return conn
