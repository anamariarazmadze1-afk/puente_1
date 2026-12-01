"""Propose matches between one need and nearby offers for coordinator approval (AGENTS.md, Matching logic).

Two steps:
1. candidate_offers(need, offers): code filter (compatible item, open, not expired, verified,
   located, within MATCH_RADIUS_KM), closest MAX_CANDIDATES first.
2. propose_matches(need, candidates): the LLM ranks up to 3, rejects any that break a condition
   and writes a short reason. The quantity is computed in code, never by the model.
"""

import json
from datetime import datetime
from functools import lru_cache

import anthropic
from pydantic import BaseModel, ConfigDict, ValidationError

from puente import guardrails, store
from puente.settings import get_secret
from puente.config import (
    DEMO_NOW, LLM_EFFORT, MATCH_RADIUS_KM, MATCHER_MODEL, MAX_CANDIDATES, PROMPTS_DIR,
)
from puente.tools.geocode import distance_km


MAX_PROPOSALS = 3
MAX_REASON_WORDS = 14  # "under 15 words" (asked in the prompt; not enforced by cutting)
_TRANSPORT_SWAP = {"van", "car"}
_SPECIALISTS = {"volunteer_medical", "volunteer_electrician"}


# --- Step 1: code filter ---

def compatible(need: dict, offer: dict) -> bool:
    """Is this offer the right kind of thing for this need? (AGENTS.md, Compatible `what`)"""
    nw, ow = need["what"], offer["what"]
    if nw == "other" or ow == "other":
        return need["category"] == offer["category"]  # the LLM decides if it fits
    if nw == ow:
        return True
    if nw in _TRANSPORT_SWAP and ow in _TRANSPORT_SWAP:
        return True
    if nw == "volunteer_general" and offer["category"] == "volunteers":
        return True
    return False  # includes specialist needs, which need the exact type


def _expired(offer: dict) -> bool:
    until = offer.get("available_until")
    return bool(until) and datetime.fromisoformat(until) < DEMO_NOW


def candidate_offers(need: dict, offers: list[dict]) -> list[dict]:
    """Filter `offers` (from store.open_offers) for one need; closest MAX_CANDIDATES, with distance_km."""
    if need.get("lat") is None:
        return []
    kept = []
    for offer in offers:
        if offer["type"] != "offer" or offer["message_id"] == need["message_id"]:
            continue
        if not compatible(need, offer) or _expired(offer):
            continue
        if offer["needs_verification"] and not offer["verified"]:
            continue  # rule 5: unverified medical/care skills are never proposed
        if offer.get("lat") is None:
            continue
        km = distance_km((need["lat"], need["lon"]), (offer["lat"], offer["lon"]))
        if km <= MATCH_RADIUS_KM:
            kept.append({**offer, "distance_km": round(km, 1)})
    kept.sort(key=lambda o: o["distance_km"])
    return kept[:MAX_CANDIDATES]


# --- Step 2: LLM ranking ---

class _Pick(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offer_id: int
    reason: str


class _Reject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offer_id: int
    why: str


class _Ranking(BaseModel):
    model_config = ConfigDict(extra="forbid")
    matches: list[_Pick]
    rejected: list[_Reject]
    summary: str


_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "matches": {"type": "array", "items": {
            "type": "object",
            "properties": {"offer_id": {"type": "integer"}, "reason": {"type": "string"}},
            "required": ["offer_id", "reason"], "additionalProperties": False}},
        "rejected": {"type": "array", "items": {
            "type": "object",
            "properties": {"offer_id": {"type": "integer"}, "why": {"type": "string"}},
            "required": ["offer_id", "why"], "additionalProperties": False}},
        "summary": {"type": "string"},
    },
    "required": ["matches", "rejected", "summary"],
    "additionalProperties": False,
}


@lru_cache(maxsize=1)
def _system_prompt() -> str:
    text = (PROMPTS_DIR / "matcher.md").read_text(encoding="utf-8")
    return text.replace("{{DEMO_NOW}}", DEMO_NOW.isoformat(timespec="minutes"))


@lru_cache(maxsize=1)
def _client() -> anthropic.Anthropic:
    # Key from Streamlit secrets when deployed, else .env (puente/settings.py); never logged.
    return anthropic.Anthropic(api_key=get_secret("ANTHROPIC_API_KEY"))


def _open_quantity(need: dict) -> float:
    return need["capacity_total"] - need.get("covered", 0)


def _remaining(offer: dict) -> float:
    return offer["capacity_total"] - offer["capacity_used"]


def _need_view(need: dict) -> dict:
    """What the model sees about the need: no names, phone numbers or exact addresses (rule 8)."""
    return {"what": need["what"], "category": need["category"], "quantity_needed": _open_quantity(need),
            "unit": need["unit"], "conditions": need["conditions"],
            "available_from": need["available_from"], "available_until": need["available_until"]}


def _offer_view(offer: dict) -> dict:
    return {"offer_id": offer["id"], "what": offer["what"], "remaining": _remaining(offer),
            "unit": offer["unit"], "conditions": offer["conditions"],
            "can_deliver": None if offer["can_deliver"] is None else bool(offer["can_deliver"]),
            "available_from": offer["available_from"], "available_until": offer["available_until"],
            "distance_km": offer["distance_km"]}


def _validate(ranking: _Ranking, candidate_ids: set[int]) -> None:
    """Raise ValueError if the ranking breaks the rules the schema cannot express."""
    ids = [m.offer_id for m in ranking.matches]
    if len(ids) > MAX_PROPOSALS:
        raise ValueError(f"more than {MAX_PROPOSALS} matches")
    if len(set(ids)) != len(ids):
        raise ValueError("the same offer appears twice")
    unknown = set(ids) - candidate_ids
    if unknown:
        raise ValueError(f"offer ids not in the candidates: {sorted(unknown)}")


def _tidy(reason: str) -> str:
    """Keep the reason in full (never cut mid-sentence). The prompt asks for under 15 words;
    a longer reason is kept as written rather than cut or used to drop the match."""
    return " ".join(reason.split())


def rank(need: dict, candidates: list[dict]) -> dict:
    """Run the matcher and return {"status", "proposals", "rejected", "summary"}. Never raises.

    status: "no_candidates" (no LLM call), "ok", or "failed" (invalid output after one retry).
    Each proposal: {"offer_item_id", "rank", "quantity", "reason", "distance_km"}.
    """
    if need.get("urgency") == "red":
        raise ValueError("red needs are never matched (rule 2)")
    if not candidates:
        return {"status": "no_candidates", "proposals": [], "rejected": [], "summary": "No offer within range"}
    by_id = {c["id"]: c for c in candidates}
    # Conditions and units come from untrusted messages, so tags are neutralised like message text.
    need_json = json.dumps(_need_view(need), ensure_ascii=False)
    cand_json = json.dumps([_offer_view(c) for c in candidates], ensure_ascii=False)
    content = (f"<need>{guardrails.strip_tags(need_json)}</need>\n"
               f"<candidates>{guardrails.strip_tags(cand_json)}</candidates>")
    messages = [{"role": "user", "content": content}]
    error = ""
    for _attempt in range(2):
        try:
            response = _client().messages.create(
                model=MATCHER_MODEL, max_tokens=2048, system=_system_prompt(),
                output_config={"effort": LLM_EFFORT, "format": {"type": "json_schema", "schema": _OUTPUT_SCHEMA}},
                messages=messages,
            )
        except anthropic.APIError as err:
            error = f"API error: {type(err).__name__}"
            continue
        store.log_llm_call(need["message_id"], "match", MATCHER_MODEL,
                           response.usage.input_tokens, response.usage.output_tokens)
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            if response.stop_reason in ("refusal", "max_tokens"):
                raise ValueError(f"stop_reason {response.stop_reason}")
            ranking = _Ranking.model_validate_json(text)
            _validate(ranking, set(by_id))
        except (ValidationError, ValueError) as err:
            error = str(err)[:300]
            messages = messages[:1] + [
                {"role": "assistant", "content": text or "(no output)"},
                {"role": "user", "content": f"That output was not valid: {error}. Return the corrected JSON only."},
            ]
            continue
        proposals = [{
            "offer_item_id": pick.offer_id, "rank": i + 1, "reason": _tidy(pick.reason),
            "quantity": min(_open_quantity(need), _remaining(by_id[pick.offer_id])),
            "distance_km": by_id[pick.offer_id]["distance_km"],
        } for i, pick in enumerate(ranking.matches)]
        return {"status": "ok", "proposals": proposals,
                "rejected": [r.model_dump() for r in ranking.rejected], "summary": ranking.summary}
    return {"status": "failed", "proposals": [], "rejected": [], "summary": f"matcher failed, review manually ({error})"}


def _open_need(conn, need_item_id: int) -> dict | None:
    return next((n for n in store.open_needs(conn) if n["id"] == need_item_id), None)


def run_for_need(conn, need_item_id: int) -> dict:
    """Propose matches for ONE need (the detail panel's "Find matches"). Saves its proposals.

    Returns the rank() result, or {"status": "not_open", ...} if the need cannot be matched now
    (covered, red, declined, under review, or without a location).
    """
    need = _open_need(conn, need_item_id)
    if need is None:
        return {"status": "not_open", "proposals": [], "rejected": [], "summary": "This need cannot be matched now."}
    decided = store.decided_pairs(conn, need_item_id)
    offers = [o for o in store.open_offers(conn) if o["id"] not in decided]
    result = rank(need, candidate_offers(need, offers))
    store.save_proposals(conn, need_item_id, result["proposals"])
    return result


def offer_options(conn, offer_item_id: int) -> dict:
    """Where could ONE offer go? Code only, no LLM call (the detail panel for an offer).

    Returns {"blocked": None | "unverified" | "red" | "no_location" | "full" | "not_open",
             "needs": [open needs this offer passes the code filter for, closest first,
                       each with "distance_km"]}.
    """
    item = conn.execute(
        "SELECT i.*, m.lat, m.lon, m.urgency, m.status AS message_status FROM items i "
        "JOIN messages m ON m.id = i.message_id WHERE i.id = ?", (offer_item_id,)).fetchone()
    if item is None or item["type"] != "offer":
        return {"blocked": "not_open", "needs": []}
    offer = dict(item)
    if offer["needs_verification"] and not offer["verified"]:
        return {"blocked": "unverified", "needs": []}
    if offer["urgency"] == "red":
        return {"blocked": "red", "needs": []}
    if offer["lat"] is None:
        return {"blocked": "no_location", "needs": []}
    if offer["status"] != "active" or offer["capacity_used"] >= offer["capacity_total"]:
        return {"blocked": "full", "needs": []}
    fits = []
    for need in store.open_needs(conn):
        if offer_item_id in store.decided_pairs(conn, need["id"]):
            continue
        match = candidate_offers(need, [offer])
        if match:
            fits.append({**need, "distance_km": match[0]["distance_km"]})
    return {"blocked": None, "needs": sorted(fits, key=lambda n: n["distance_km"])}


def run_for_open_needs(conn) -> dict[str, int]:
    """Propose matches for every open need (the dashboard's "Run matcher" button).

    Re-running never duplicates: each need's old *proposed* matches are replaced by the new ones;
    approved and rejected matches stay, and those offer/need pairs are not proposed again.
    Returns {"needs", "llm_calls", "proposals"}.
    """
    from concurrent.futures import ThreadPoolExecutor  # local: only the dashboard needs it

    needs, offers = store.open_needs(conn), store.open_offers(conn)
    jobs = []
    for need in needs:
        decided = store.decided_pairs(conn, need["id"])
        jobs.append((need, candidate_offers(need, [o for o in offers if o["id"] not in decided])))
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda job: rank(*job), jobs))
    for (need, _), result in zip(jobs, results):
        store.save_proposals(conn, need["id"], result["proposals"])
    summary = explain_run(conn, [(need, cands, res) for (need, cands), res in zip(jobs, results)], offers)
    return {"needs": len(needs), "llm_calls": sum(bool(c) for _, c in jobs),
            "proposals": sum(len(r["proposals"]) for r in results), "summary": summary}


def why_no_candidates(need: dict, offers: list[dict]) -> str:
    """For a need with no candidates: "needs_verification" if only unverified volunteers are in range,
    else "no_offer_in_range". Code only, no LLM."""
    unverified = [{**o, "verified": 1} for o in offers if o["needs_verification"] and not o["verified"]]
    return "needs_verification" if unverified and candidate_offers(need, unverified) else "no_offer_in_range"


def explain_run(conn, runs: list[tuple[dict, list[dict], dict]], offers: list[dict]) -> dict:
    """Why each need did or did not get options in a "Run matcher" run. Code only, no LLM.

    Returns {"checked": n, "with_options": [...], "none_fit": [...], "no_offer_in_range": [...],
    "needs_verification": [...], "waiting_for_location": [...], "red": [...]} (lists of message ids).
    """
    out = {k: [] for k in ("with_options", "none_fit", "no_offer_in_range", "needs_verification",
                           "waiting_for_location", "red")}
    for need, candidates, result in runs:
        if result["proposals"]:
            key = "with_options"
        elif candidates:
            key = "none_fit"  # the matcher looked and said nothing fits (or failed)
        else:
            key = why_no_candidates(need, offers)
        out[key].append(need["message_id"])
    for row in store.unmatchable_needs(conn):
        out["red" if row["urgency"] == "red" else "waiting_for_location"].append(row["message_id"])
    out["none_fit"] = [m for m in out["none_fit"] if m not in out["with_options"]]  # count each message once
    for key in ("no_offer_in_range", "needs_verification"):
        out[key] = [m for m in out[key] if m not in out["with_options"] + out["none_fit"]]
    checked = {need["message_id"] for need, _, _ in runs}
    return {"checked": len(checked), **{k: sorted(set(v)) for k, v in out.items()}}


def propose_matches(need: dict, candidate_offers: list[dict]) -> list[dict]:
    """Up to 3 ranked proposals for one need (AGENTS.md contract). Red needs are never passed in."""
    if need.get("urgency") == "red":
        raise ValueError("red needs are never matched (rule 2)")
    return rank(need, candidate_offers)["proposals"]
