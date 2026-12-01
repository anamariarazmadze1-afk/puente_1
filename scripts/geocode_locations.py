"""Geocode every location in the saved seed extraction and eval run, fill the cache, and report.

Usage:  python scripts/geocode_locations.py
Reads eval/results/extractor_run3.json (seeds) and the latest eval_run*.json (eval cases).
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from puente.tools.geocode import distance_km, geocode  # noqa: E402

VALENCIA_CENTRE = (39.4699, -0.3763)


def main() -> None:
    results = ROOT / "eval" / "results"
    rows = [(r["seed"]["id"], r["extraction"]["location_text"])
            for r in json.loads((results / "extractor_run3.json").read_text(encoding="utf-8"))["results"]]
    latest_eval = sorted(results.glob("eval_run[0-9].json"))[-1]
    rows += [(c["id"], c["output"]["location_text"])
             for c in json.loads(latest_eval.read_text(encoding="utf-8"))["cases"]]

    failed = []
    print("| id | location_text | precision | km from Valencia centre | resolved to |")
    print("|---|---|---|---|---|")
    for rid, loc in rows:
        if not loc:
            print(f"| {rid} | (none) | - | - | no location in the message |")
            continue
        g = geocode(loc)
        if g is None:
            failed.append((rid, loc))
            print(f"| {rid} | {loc} | **FAILED** | - | - |")
            continue
        km = distance_km(VALENCIA_CENTRE, (g["lat"], g["lon"]))
        print(f"| {rid} | {loc} | {g['precision']} | {km:.1f} | {g['display_name'][:70]} |")
    print(f"\nFailed: {len(failed)}" + ("".join(f"\n- {rid}: {loc}" for rid, loc in failed)))


if __name__ == "__main__":
    main()
