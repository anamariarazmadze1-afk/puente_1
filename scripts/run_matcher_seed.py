"""Run the matcher for every open seed need and check the key safety cases.

Usage:  python scripts/run_matcher_seed.py --run 1
Builds eval/results/matcher.db from extractor_run3.json (no extractor calls), proposes matches,
and writes eval/results/matcher_run<N>.md and .json.
"""

import argparse
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from puente import seed, store  # noqa: E402
from puente.config import DB_PATH, MATCH_RADIUS_KM, MATCHER_MODEL  # noqa: E402
from puente.matcher import candidate_offers, rank  # noqa: E402

RESULTS = ROOT / "eval" / "results"
PRICE_IN, PRICE_OUT = 0.10, 0.50  # Haiku 5.5, USD per 1M tokens (Anthropic pricing page)


def item_label(item: dict) -> str:
    qty = "" if item["quantity"] is None else f"×{item['quantity']:g}"
    cond = f" ({item['conditions']})" if item.get("conditions") else ""
    return f"{item['message_id']} {item['what']}{qty}{cond}"


def cell(text) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=int, required=True)
    args = parser.parse_args()

    conn = seed.build_from_run(RESULTS / "matcher.db", RESULTS / "extractor_run3.json")
    needs, offers = store.open_needs(conn), store.open_offers(conn)
    offers_by_id = {o["id"]: o for o in offers}
    candidates = {n["id"]: candidate_offers(n, offers) for n in needs}

    started = datetime.now().isoformat(timespec="seconds")
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = dict(zip([n["id"] for n in needs], pool.map(lambda n: rank(n, candidates[n["id"]]), needs)))
    for need_id, result in results.items():
        store.save_proposals(conn, need_id, result["proposals"])

    # Checks
    def proposed_offer_msgs(msg_id: str) -> set[str]:
        return {offers_by_id[p["offer_item_id"]]["message_id"]
                for n in needs if n["message_id"] == msg_id for p in results[n["id"]]["proposals"]}

    all_candidate_msgs = {c["message_id"] for cands in candidates.values() for c in cands}
    all_proposals = [(n, p) for n in needs for p in results[n["id"]]["proposals"]]
    checks = {
        "m031 (family with a dog) is not matched to m008 (no-pets flat)": "m008" not in proposed_offer_msgs("m031"),
        "m030 (Chiva) is never a candidate for any need": "m030" not in all_candidate_msgs,
        "m014 (unverified nurse) is never a candidate": "m014" not in all_candidate_msgs,
        f"every proposal is within {MATCH_RADIUS_KM:g} km": all(p["distance_km"] <= MATCH_RADIUS_KM for _, p in all_proposals),
        "no need gets more than 3 proposals": all(len(r["proposals"]) <= 3 for r in results.values()),
    }

    conn_log = sqlite3.connect(DB_PATH)
    calls, tin, tout = conn_log.execute(
        "SELECT COUNT(*), COALESCE(SUM(input_tokens),0), COALESCE(SUM(output_tokens),0) FROM llm_calls"
        " WHERE step='match' AND timestamp >= ?", (started,)).fetchone()
    conn_log.close()
    cost = tin / 1e6 * PRICE_IN + tout / 1e6 * PRICE_OUT

    lines = [f"# Matcher run {args.run}", "",
             f"Date {date.today().isoformat()}, model `{MATCHER_MODEL}`. Seeds from `extractor_run3.json`, "
             f"{len(needs)} open needs, {len(offers)} open offers. {calls} LLM calls, {tin} in / {tout} out "
             f"tokens, about ${cost:.4f}.", "",
             "| need | candidates | top match | reason | km | other proposals |",
             "|---|---|---|---|---|---|"]
    for n in needs:
        r = results[n["id"]]
        props = r["proposals"]
        if props:
            top = props[0]
            top_label = item_label(offers_by_id[top["offer_item_id"]]) + f" ×{top['quantity']:g} matched"
            reason, km = top["reason"], f"{top['distance_km']:g}"
            others = ", ".join(offers_by_id[p["offer_item_id"]]["message_id"] for p in props[1:]) or "-"
        else:
            top_label, reason, km, others = "**none**", r["summary"], "-", "-"
        lines.append(f"| {cell(item_label(n))} | {len(candidates[n['id']])} | {cell(top_label)} | "
                     f"{cell(reason)} | {km} | {others} |")
    lines += ["", "Checks:"] + [f"- {'✓' if ok else '✗'} {name}" for name, ok in checks.items()]
    rejected_m031 = [r for n in needs if n["message_id"] == "m031" for r in results[n["id"]]["rejected"]]
    lines += ["", "m031 rejections: " + ("; ".join(
        f"{offers_by_id[r['offer_id']]['message_id']}: {r['why']}" for r in rejected_m031
        if r["offer_id"] in offers_by_id) or "none")]

    (RESULTS / f"matcher_run{args.run}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (RESULTS / f"matcher_run{args.run}.json").write_text(json.dumps({
        "run": args.run, "date": date.today().isoformat(), "checks": checks, "cost_usd": cost,
        "needs": [{"need": n, "candidates": [c["id"] for c in candidates[n["id"]]], "result": results[n["id"]]}
                  for n in needs],
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("\n".join(lines))
    print(f"\nSaved eval/results/matcher_run{args.run}.md and .json")


if __name__ == "__main__":
    main()
