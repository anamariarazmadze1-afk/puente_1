"""Resolve place names to latitude/longitude with OpenStreetMap Nominatim, cached in data/geocode_cache.json.

Contract (AGENTS.md, Tool contracts):
    geocode(location_text) -> {"lat": float, "lon": float, "display_name": str} | None
    distance_km(a, b) -> float   (straight-line, haversine)

Messy locations ("near the bridge, Paiporta") often do not resolve as a whole, so geocode() tries
the full text first, then the text without words like "near", then shorter endings of it, then the
known town it mentions. The extra key "precision" says which one worked: "full", "partial" or "town".

Sanity check: a result more than MAX_KM_FROM_TOWN from the town the text names (Valencia if none)
is rejected, so "school in La Torre, Valencia" cannot land on another school 100 km away.
"""

import json
import math
import os
import re
import threading
import time

import requests

from puente.config import DATA_DIR, KNOWN_TOWNS
from puente.guardrails import normalise

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "puente-esade-student-project"
CACHE_PATH = DATA_DIR / "geocode_cache.json"
MIN_INTERVAL_S = 1.1  # Nominatim policy: max 1 request per second
MAX_KM_FROM_TOWN = 12.0  # reject results this far from the town the text names
# Prefer results in the Valencia area (lon/lat: left, top, right, bottom). A bias, not a limit:
# Utiel and other far places still resolve. Without it "calle Colón, Valencia" matched Alicante.
VIEWBOX = "-0.80,39.65,-0.20,39.25"
_LEADING_WORDS = re.compile(
    r"^(near|next to|close to|around|by|cerca de(l)?|al lado de(l)?|junto a(l)?|prop de(l)?|"
    r"al costat de(l)?|a prop de(l)?)\s+", re.IGNORECASE)

_lock = threading.Lock()  # one Nominatim request at a time, across all users of this process
_cache_lock = threading.Lock()
_last_request = 0.0
QUICK_MAX_LOOKUPS = 2  # public form: never wait on more than 2 network lookups
QUICK_LOCK_WAIT_S = 3.0


class _Busy(Exception):
    """Quick mode gave up waiting for the rate limit or its lookup budget."""


def _load_cache() -> dict:
    if CACHE_PATH.exists():
        return json.loads(CACHE_PATH.read_text(encoding="utf-8") or "{}")
    return {}


def _save_cache(cache: dict) -> None:
    CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                          encoding="utf-8")


def _with_town(text: str) -> str:
    """Append ', Valencia, Spain' when the text names none of the known towns."""
    norm = normalise(text)
    if any(normalise(town) in norm for town in KNOWN_TOWNS):
        return f"{text}, Spain"
    return f"{text}, Valencia, Spain"


def _nominatim(query: str, lock_wait: float | None = None) -> dict | None:
    """One rate-limited Nominatim lookup. Returns the first result or None.

    Raises requests.RequestException on network errors, _Busy if the lock is not free within lock_wait.
    """
    global _last_request
    if not _lock.acquire(timeout=-1 if lock_wait is None else lock_wait):
        raise _Busy()
    try:
        wait = MIN_INTERVAL_S - (time.monotonic() - _last_request)
        if wait > 0:
            time.sleep(wait)
        try:
            response = requests.get(
                NOMINATIM_URL,
                params={"q": query, "format": "json", "limit": 1, "countrycodes": "es", "viewbox": VIEWBOX,
                        "addressdetails": 1},
                headers={"User-Agent": USER_AGENT},
                timeout=15,
            )
        finally:
            _last_request = time.monotonic()
    finally:
        _lock.release()
    response.raise_for_status()
    results = response.json()
    if not results:
        return None
    top = results[0]
    address = top.get("address") or {}
    municipality = next((address[k] for k in ("city", "town", "village", "municipality") if address.get(k)), None)
    return {"lat": float(top["lat"]), "lon": float(top["lon"]), "display_name": top["display_name"],
            "municipality": municipality}


def _lookup(query: str, cache: dict, budget: list[int] | None = None) -> dict | None:
    """Cached lookup. Misses are cached as null too, so we never ask Nominatim twice for the same text.

    Normal mode: network errors are retried once and never cached; raises if the retry also fails.
    Quick mode (budget given): no retry, at most budget[0] network lookups, short lock wait.
    """
    if query in cache:
        return cache[query]
    if budget is not None:
        if budget[0] <= 0:
            raise _Busy()
        budget[0] -= 1
        result = _nominatim(query, lock_wait=QUICK_LOCK_WAIT_S)
    else:
        try:
            result = _nominatim(query)
        except requests.RequestException:
            time.sleep(3)
            result = _nominatim(query)
    cache[query] = result
    _save_cache(cache)
    return result


def _named_town(location_text: str) -> str:
    """The known town the text names, or Valencia if it names none."""
    norm = normalise(location_text)
    return next((town for town in KNOWN_TOWNS if normalise(town) in norm), "Valencia")


def _mentions_town(location_text: str) -> bool:
    """True if the text itself names a known town (Valencia included)."""
    norm = normalise(location_text)
    return any(normalise(town) in norm for town in KNOWN_TOWNS)


def _in_town(result: dict, town: str) -> bool:
    """Is the result inside the named municipality? Unknown (older cache entries) counts as yes."""
    municipality = result.get("municipality")
    if not municipality:
        return True
    names = {normalise(n.strip()) for n in municipality.split("/")}  # "Alboraia / Alboraya", "València"
    return normalise(town) in names or any(normalise(town) in n for n in names)


def _attempts(location_text: str) -> list[tuple[str, str]]:
    """Queries to try, most precise first: full text, without leading words, shorter endings, the town.

    The town-centre fallback is used only when the text names that town; otherwise unknown text
    ("zzqx nowhereville") would land on Valencia's centre instead of returning None.
    """
    stripped = _LEADING_WORDS.sub("", location_text).strip()
    parts = [p.strip() for p in stripped.split(",") if p.strip()]
    attempts = [(_with_town(location_text), "full"), (_with_town(stripped), "full")]
    for start in range(1, len(parts)):
        attempts.append((_with_town(_LEADING_WORDS.sub("", ", ".join(parts[start:]))), "partial"))
    if _mentions_town(location_text):
        attempts.append((f"{_named_town(location_text)}, Valencia, Spain", "town"))
    seen, unique = set(), []
    for query, precision in attempts:
        if query not in seen:
            seen.add(query)
            unique.append((query, precision))
    return unique


def geocode(location_text: str | None, quick: bool = False) -> dict | None:
    """Return {"lat", "lon", "display_name", "precision"} or None. Never raises.

    quick=True (public form): cache first, at most QUICK_MAX_LOOKUPS network lookups, no retry
    wait. If the budget runs out and the text names a known town, the town centre is used.
    """
    if not location_text or not location_text.strip():
        return None
    text = location_text.strip()
    cache = _load_cache()
    budget = [QUICK_MAX_LOOKUPS] if quick else None
    names_town = _mentions_town(text)
    anchor = None
    try:
        anchor = _lookup(f"{_named_town(text)}, Valencia, Spain", cache, budget)
        for query, precision in _attempts(text):
            result = _lookup(query, cache, budget)
            if not result:
                continue
            if anchor and distance_km((anchor["lat"], anchor["lon"]),
                                      (result["lat"], result["lon"])) > MAX_KM_FROM_TOWN:
                continue  # implausible: far from the town the message names
            if precision != "town" and names_town and not _in_town(result, _named_town(text)):
                continue  # a street of the same name in a neighbouring town: use the named town instead
            return {**result, "precision": precision}
    except (_Busy, requests.RequestException):
        if quick and anchor and names_town:
            return {**anchor, "precision": "town"}  # good enough to match; never block the sender
        return None  # not cached; the caller saves the message as needs_follow_up
    return None


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Straight-line (haversine) distance in km between two (lat, lon) points."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))
