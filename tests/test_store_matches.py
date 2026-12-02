"""Offline test for store.approve_match / reject_match (no LLM, no network).

Run:  python tests/test_store_matches.py
"""

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from puente import store  # noqa: E402


def message(mid: str, items: list[dict]) -> dict:
    return {"message_id": mid, "language": "en", "items": items, "location_text": "Sedaví",
            "available_from": None, "available_until": None, "urgency": "green", "urgency_reason": "test",
            "flags": [], "follow_up_question": None, "confidence": 0.9, "status": "new"}


def item(kind: str, what: str, qty: float) -> dict:
    return {"type": kind, "category": "supplies", "what": what, "quantity": qty, "unit": "units",
            "conditions": None, "can_deliver": None, "needs_verification": False}


def item_id(conn, mid: str) -> int:
    return conn.execute("SELECT id FROM items WHERE message_id = ?", (mid,)).fetchone()[0]


def row(conn, table: str, rid: int) -> dict:
    return dict(conn.execute(f"SELECT * FROM {table} WHERE id = ?", (rid,)).fetchone())


def main() -> None:
    failures = []

    def check(name: str, got, want) -> None:
        if got != want:
            failures.append(f"{name}: got {got!r}, want {want!r}")

    with tempfile.TemporaryDirectory() as tmp:
        conn = store.connect(Path(tmp) / "test.db")
        for mid, it in [("need_a", item("need", "water", 5)), ("need_b", item("need", "water", 1)),
                        ("offer_1", item("offer", "water", 3)), ("offer_2", item("offer", "water", 4))]:
            store.save_extraction(conn, message(mid, [it]), "test")
        need_a, need_b = item_id(conn, "need_a"), item_id(conn, "need_b")
        offer_1, offer_2 = item_id(conn, "offer_1"), item_id(conn, "offer_2")

        store.save_proposals(conn, need_a, [{"offer_item_id": offer_1, "quantity": 3, "reason": "t"},
                                            {"offer_item_id": offer_2, "quantity": 4, "reason": "t"}])
        store.save_proposals(conn, need_b, [{"offer_item_id": offer_2, "quantity": 1, "reason": "t"}])
        m1, m2, m3 = [r[0] for r in conn.execute("SELECT id FROM matches ORDER BY id")]

        # 1. First approval: offer 1 used up, need A partly covered.
        check("approve m1 quantity", store.approve_match(conn, m1), 3)
        check("offer 1 used", row(conn, "items", offer_1)["capacity_used"], 3)
        check("offer 1 status", row(conn, "items", offer_1)["status"], "full")
        check("need A status after m1", row(conn, "items", need_a)["status"], "partly_covered")
        check("need A message not matched yet", row(conn, "messages", "need_a")["status"], "new")

        # 2. Second approval re-checks the quantity: need A has 2 left, not the proposed 4.
        check("approve m2 quantity (re-checked)", store.approve_match(conn, m2), 2)
        check("match m2 stored quantity", row(conn, "matches", m2)["quantity"], 2)
        check("offer 2 used", row(conn, "items", offer_2)["capacity_used"], 2)
        check("offer 2 status", row(conn, "items", offer_2)["status"], "active")
        check("need A status after m2", row(conn, "items", need_a)["status"], "covered")
        check("need A message matched", row(conn, "messages", "need_a")["status"], "matched")

        # 3. Rejection changes nothing but the match.
        store.reject_match(conn, m3)
        check("m3 status", row(conn, "matches", m3)["status"], "rejected")
        check("offer 2 used after reject", row(conn, "items", offer_2)["capacity_used"], 2)
        check("need B status after reject", row(conn, "items", need_b)["status"], "active")

        # 4. Approving a rejected match, or a match with nothing left, raises.
        for name, call in [("approve rejected match raises", lambda: store.approve_match(conn, m3))]:
            try:
                call()
                failures.append(f"{name}: no error")
            except ValueError:
                pass
        store.save_proposals(conn, need_b, [{"offer_item_id": offer_1, "quantity": 1, "reason": "t"}])
        m4 = conn.execute("SELECT MAX(id) FROM matches").fetchone()[0]
        try:
            store.approve_match(conn, m4)
            failures.append("approve against a full offer: no error")
        except ValueError:
            pass

        # 5. The needs board only counts what is still open: need B 1 vs offer 2's 2 left.
        board = store.needs_board(conn)["water"]
        check("board open need", board["open_need"], 1)
        check("board offer left", board["offer_left"], 2)
        check("board level", board["level"], "OK")

        # 6. Read-only helpers for the redesigned dashboard.
        store.save_proposals(conn, need_b, [{"offer_item_id": offer_2, "quantity": 1, "reason": "t"}])
        pending = store.pending_matches(conn)
        check("pending has message texts", [(p["need_text"], p["offer_text"]) for p in pending], [("test", "test")])
        check("pending has no phone numbers", any("phone" in k for k in pending[0]), False)
        detail = store.message_detail(conn, "need_a")
        check("detail items", [(i["what"], i["status"]) for i in detail["items"]], [("water", "covered")])
        check("detail flags parsed", detail["flags"], [])
        check("detail of unknown message", store.message_detail(conn, "nope"), None)
        listed = store.all_messages(conn)
        check("all messages count", len(listed), 4)
        check("all messages item count", {m["id"]: m["item_count"] for m in listed}["offer_1"], 1)

        # 7. Review actions: only "reviewed" and "dismissed".
        #    Without a location, "reviewed" keeps the message waiting for info (rule 9).
        check("reviewed without location stays waiting",
              store.set_message_status(conn, "need_b", "reviewed"), "needs_follow_up")
        store.set_location(conn, "need_b", 39.42, -0.39)
        check("mark reviewed", store.set_message_status(conn, "need_b", "reviewed"), "active")
        check("status after reviewed", row(conn, "messages", "need_b")["status"], "active")
        check("dismiss", store.set_message_status(conn, "offer_2", "dismissed"), "declined")
        for name, action, mid in [("unknown action raises", "archived", "need_b"),
                                  ("unknown message raises", "reviewed", "nope")]:
            try:
                store.set_message_status(conn, mid, action)
                failures.append(f"{name}: no error")
            except ValueError:
                pass
        conn.close()

        # 8. Duplicates (same what within 2 h, same phone or very similar text) and offer options.
        conn = store.connect(Path(tmp) / "test2.db")
        rows = [("d1", "need", "food", "+34 000 000 001", "2026-12-04T08:00", "necesitamos comida para 5, calle X"),
                ("d2", "need", "food", "+34 000 000 001", "2026-12-04T08:30", "otra vez sin comida"),        # same phone
                ("d3", "need", "food", None, "2026-12-04T09:00", "necesitamos comida para 5, calle X!"),       # similar text
                ("d4", "need", "water", "+34 000 000 001", "2026-12-04T09:10", "agua por favor"),             # other what
                ("d5", "need", "food", "+34 000 000 001", "2026-12-04T11:30", "comida"),                      # too late
                ("o1", "offer", "food", None, "2026-12-04T09:20", "tengo comida"),
                ("o2", "offer", "volunteer_medical", None, "2026-12-04T09:25", "soy enfermera")]
        for mid, kind, what, ph, ts, text in rows:
            it = item(kind, what, 5)
            if what == "volunteer_medical":
                it.update(category="volunteers", needs_verification=True)
            store.save_extraction(conn, message(mid, [it]), text, None, ph, ts)
            store.set_location(conn, mid, 39.42, -0.39)
        check("duplicate by phone", store.find_duplicate(conn, "d2"), "d1")
        check("duplicate by similar text", store.find_duplicate(conn, "d3"), "d1")
        check("different what is not a duplicate", store.find_duplicate(conn, "d4"), None)
        check("outside the 2 h window", store.find_duplicate(conn, "d5"), None)  # window 09:30-11:30: only d4 (water)
        check("first message has no original", store.find_duplicate(conn, "d1"), None)
        check("flag_if_duplicate returns original", store.flag_if_duplicate(conn, "d2"), "d1")
        check("flag stored once", store.message_detail(conn, "d2")["flags"], ["duplicate_suspect"])
        store.flag_if_duplicate(conn, "d2")
        check("flag not doubled", store.message_detail(conn, "d2")["flags"], ["duplicate_suspect"])

        from puente import matcher  # noqa: E402  (imports the SDK client lazily; no API call here)
        o1, o2 = item_id(conn, "o1"), item_id(conn, "o2")
        opts = matcher.offer_options(conn, o1)
        check("food offer could fill the food needs", (opts["blocked"], sorted(n["message_id"] for n in opts["needs"])),
              (None, ["d1", "d2", "d3", "d5"]))
        check("unverified nurse is blocked", matcher.offer_options(conn, o2)["blocked"], "unverified")
        store.mark_verified(conn, o2)
        check("verified nurse is no longer blocked", matcher.offer_options(conn, o2)["blocked"], None)
        check("a need is not an offer", matcher.offer_options(conn, item_id(conn, "d1"))["blocked"], "not_open")

        # 9. "Add location" for a message waiting for info (geocoder replaced by a stub: no network).
        from puente import seed  # noqa: E402
        store.save_extraction(conn, message("f1", [item("need", "baby_supplies", 1)]) | {"location_text": None,
                              "status": "needs_follow_up"}, "need nappies", None, None, "2026-12-04T09:06")
        real_geocode = seed.geocode
        seed.geocode = lambda text, quick=False: (
            {"lat": 39.47, "lon": -0.37, "display_name": "Carrer de Colón, València"} if "Colón" in text else None)
        try:
            check("unknown place changes nothing", seed.add_location(conn, "f1", "nowhere at all"), None)
            check("still waiting after a failed lookup", row(conn, "messages", "f1")["status"], "needs_follow_up")
            place = seed.add_location(conn, "f1", "calle Colón, Valencia")
            check("known place returns coordinates", (place or {}).get("lat"), 39.47)
        finally:
            seed.geocode = real_geocode
        stored = row(conn, "messages", "f1")
        check("location stored", (stored["location_text"], stored["lat"], stored["status"]),
              ("calle Colón, Valencia", 39.47, "active"))
        check("need is now matchable", any(n["message_id"] == "f1" for n in store.open_needs(conn)), True)
        conn.close()

    # 10. v1.3 follow-up after approval: confirmed, done, failed (fresh database).
    with tempfile.TemporaryDirectory() as tmp:
        conn = store.connect(Path(tmp) / "follow.db")
        for mid, it in [("n1", item("need", "water", 5)), ("o1", item("offer", "water", 3)),
                        ("n2", item("need", "water", 2)), ("o2", item("offer", "water", 2)),
                        ("n3", item("need", "water", 2)), ("o3", item("offer", "water", 5)),
                        ("n4", item("need", "water", 2)), ("o4", item("offer", "water", 5))]:
            store.save_extraction(conn, message(mid, [it]), "test")
            store.set_location(conn, mid, 39.4545, -0.3860)
        ids = {mid: item_id(conn, mid) for mid in ("n1", "o1", "n2", "o2", "n3", "o3", "n4", "o4")}
        mids = {}
        for n, o, q in [("n1", "o1", 3), ("n2", "o2", 2), ("n3", "o3", 2), ("n4", "o4", 2)]:
            store.save_proposals(conn, ids[n], [{"offer_item_id": ids[o], "quantity": q, "reason": "t"}])
            mids[n] = conn.execute("SELECT id FROM matches WHERE need_item_id = ?", (ids[n],)).fetchone()[0]
            store.approve_match(conn, mids[n])

        def raises(action) -> bool:
            try:
                action()
            except ValueError:
                return True
            return False

        # Confirm needs HH:MM; covered amounts still count while confirmed.
        check("confirm rejects a bad time", raises(lambda: store.confirm_match(conn, mids["n1"], "noon")), True)
        store.confirm_match(conn, mids["n1"], "12:30")
        m = row(conn, "matches", mids["n1"])
        check("confirmed with pickup time", (m["status"], m["pickup_time"]), ("confirmed", "12:30"))
        check("confirm twice is refused", raises(lambda: store.confirm_match(conn, mids["n1"], "13:00")), True)
        check("need still partly covered while confirmed",
              next(n["covered"] for n in store.open_needs(conn) if n["id"] == ids["n1"]), 3)

        # Failed (no-show): capacity goes back to the offer, the need reopens.
        store.fail_match(conn, mids["n1"], "no_show", "nobody came")
        check("failed match restores offer capacity",
              (row(conn, "items", ids["o1"])["capacity_used"], row(conn, "items", ids["o1"])["status"]), (0, "active"))
        check("failed match reopens the need", row(conn, "items", ids["n1"])["status"], "active")
        check("failed match is final", raises(lambda: store.complete_match(conn, mids["n1"])), True)
        check("events: approved, confirmed, failed",
              [(e["to_status"], e["reason"]) for e in store.match_history(conn, mids["n1"])],
              [("approved", None), ("confirmed", None), ("failed", "no_show")])
        check("unknown reason refused", raises(lambda: store.fail_match(conn, mids["n2"], "bored")), True)

        # Done: the need stays covered and the match leaves the active list.
        store.complete_match(conn, mids["n2"])
        check("done keeps the need covered", row(conn, "items", ids["n2"])["status"], "covered")
        check("done need is not open", any(n["id"] == ids["n2"] for n in store.open_needs(conn)), False)

        # Offer not real: offer declined and flagged; the need reopens.
        store.fail_match(conn, mids["n3"], "offer_not_real")
        check("fake offer declined", row(conn, "items", ids["o3"])["status"], "declined")
        check("fake offer flagged", "offer_not_real" in row(conn, "messages", "o3")["flags"], True)
        check("need reopened after fake offer", row(conn, "items", ids["n3"])["status"], "active")

        # Need already solved: the need is covered, the offer gets its capacity back.
        store.fail_match(conn, mids["n4"], "need_already_solved")
        check("solved need is covered", row(conn, "items", ids["n4"])["status"], "covered")
        check("solved need message matched", row(conn, "messages", "n4")["status"], "matched")
        check("offer free again", row(conn, "items", ids["o4"])["capacity_used"], 0)

        check("counters", store.match_counts(conn), {"approved": 0, "confirmed": 0, "done": 1, "failed": 3})
        check("active list empty", store.active_matches(conn), [])
        check("finished list", sorted(m["id"] for m in store.finished_matches(conn)), sorted(mids.values()))
        check("map lines: only done remains", [(m["need_message"], m["status"]) for m in store.match_lines(conn)],
              [("n2", "done")])

        # Run summary (code only): unverified nurse in range, nothing in range, red, no location.
        def vol(kind: str) -> dict:
            return item(kind, "volunteer_medical", 1) | {"category": "volunteers", "needs_verification": kind == "offer"}

        store.save_extraction(conn, message("v1", [vol("need")]), "need a nurse")
        store.save_extraction(conn, message("v2", [vol("offer")]), "I am a nurse")
        store.save_extraction(conn, message("g1", [item("need", "generator", 1)]), "need a generator")
        store.save_extraction(conn, message("r1", [item("need", "water", 1)]) | {"urgency": "red"}, "trapped")
        store.save_extraction(conn, message("w1", [item("need", "water", 1)]), "no place")
        for mid in ("v1", "v2", "g1", "r1"):
            store.set_location(conn, mid, 39.4545, -0.3860)
        from puente import matcher  # noqa: E402
        offers = store.open_offers(conn)
        runs = []
        for need in store.open_needs(conn):
            cands = matcher.candidate_offers(need, offers)
            fake = {"proposals": [{"x": 1}] if need["message_id"] == "n1" else []}
            runs.append((need, cands, fake))
        summary = matcher.explain_run(conn, runs, offers)
        check("summary with options", summary["with_options"], ["n1"])
        check("summary none fit", summary["none_fit"], ["n3"])
        check("summary unverified only", summary["needs_verification"], ["v1"])
        check("summary nothing in range", summary["no_offer_in_range"], ["g1"])
        check("summary red", summary["red"], ["r1"])
        check("summary waiting for location", summary["waiting_for_location"], ["w1"])
        conn.close()

    # 11. v1.4 simulated notifications with confirm links (fresh database, no network).
    from puente import notify  # noqa: E402
    with tempfile.TemporaryDirectory() as tmp:
        conn = store.connect(Path(tmp) / "notify.db")
        for mid, it, lang, name, ph in [("a", item("need", "water", 2), "es", "Lucía Ferrer", "600 000 101"),
                                        ("b", item("offer", "water", 5), "en", "Elena P.", "600 000 202"),
                                        ("c", item("need", "food", 1), "ca", "Pau", "600 000 303"),
                                        ("d", item("offer", "food", 1), "xx", None, None)]:
            store.save_extraction(conn, message(mid, [it]) | {"language": lang}, "test", name, ph)
            store.set_location(conn, mid, 39.4545, -0.3860)
        mids = {}
        for n, o in [("a", "b"), ("c", "d")]:
            store.save_proposals(conn, item_id(conn, n), [{"offer_item_id": item_id(conn, o), "quantity": 1,
                                                           "reason": "t"}])
            mids[n] = conn.execute("SELECT id FROM matches WHERE need_item_id = ?", (item_id(conn, n),)).fetchone()[0]

        def raises(action) -> bool:
            try:
                action()
            except ValueError:
                return True
            return False

        check("no notify before approval", raises(lambda: notify.notify_both(conn, mids["a"], None, "http://x")), True)
        store.approve_match(conn, mids["a"])
        store.approve_match(conn, mids["c"])
        sent = notify.notify_both(conn, mids["a"], "12:30", "http://x")
        need_msg, offer_msg = sent
        check("two messages, need side first", [n["side"] for n in sent], ["need", "offer"])
        check("need side in Spanish with the offer's first name and phone",
              all(w in need_msg["message_text"] for w in ("Simulacro", "Elena (600 000 202)", "12:30",
                                                         "http://x/confirm?t=" + need_msg["token"])), True)
        check("offer side in English", need_msg["token"] != offer_msg["token"]
              and "Lucía (600 000 101) needs water (2 units)" in offer_msg["message_text"], True)
        check("pickup time saved", row(conn, "matches", mids["a"])["pickup_time"], "12:30")
        status, view = store.token_view(conn, need_msg["token"])
        check("need token sees its own match", (status, view["side"], view["other_name"]), ("ok", "need", "Elena P."))

        # One side confirms: still approved. Then both: confirmed, logged.
        check("first confirmation recorded", store.answer_token(conn, need_msg["token"], "confirmed"), "recorded")
        check("still approved after one side", row(conn, "matches", mids["a"])["status"], "approved")
        check("a used token shows no data", store.token_view(conn, need_msg["token"]), ("used", {"language": "es"}))
        check("a used token cannot answer again", store.answer_token(conn, need_msg["token"], "cant_make_it"), "used")
        check("second confirmation completes", store.answer_token(conn, offer_msg["token"], "confirmed"),
              "confirmed_both")
        check("both confirmed -> Confirmed", row(conn, "matches", mids["a"])["status"], "confirmed")
        check("event logged", store.match_history(conn, mids["a"])[-1]["note"], "Confirmed by both sides, pickup at 12:30")

        # Can't make it: flag only. Unknown language: Spanish + English. Re-notify kills old links.
        first = notify.notify_both(conn, mids["c"], None, "http://x")
        check("unknown language gets Spanish and English", " / Puente flood drill" in first[1]["message_text"], True)
        check("no time: agree by phone", "a acordar per telèfon" in first[0]["message_text"], True)
        again = notify.notify_both(conn, mids["c"], None, "http://x")
        check("old link stops working", store.answer_token(conn, first[0]["token"], "confirmed"), "invalid")
        check("can't make it recorded", store.answer_token(conn, again[1]["token"], "cant_make_it"), "recorded")
        check("can't make it does not fail the match", row(conn, "matches", mids["c"])["status"], "approved")
        check("card states", [n["state"] for n in store.match_notifications(conn, mids["c"])],
              ["waiting", "cant_make_it"])
        check("other confirmation alone does not confirm", (store.answer_token(conn, again[0]["token"], "confirmed"),
              row(conn, "matches", mids["c"])["status"]), ("recorded", "approved"))

        # Invalid tokens; a token never shows another match; failed match closes its links.
        check("invalid token", (store.token_view(conn, "nope"), store.answer_token(conn, "nope", "confirmed")),
              (("invalid", None), "invalid"))
        check("empty token", store.token_view(conn, None), ("invalid", None))
        _, view_c = store.token_view(conn, again[0]["token"])
        check("used token of match c has no data", view_c, {"language": "ca"})
        third = notify.notify_both(conn, mids["c"], None, "http://x")
        _, view_c = store.token_view(conn, third[0]["token"])
        check("token sees only its own match", (view_c["what"], view_c["other_name"]), ("food", None))
        store.fail_match(conn, mids["c"], "other")
        check("links close when the match fails", store.token_view(conn, third[1]["token"]), ("invalid", None))
        conn.close()

    # 12. v1.6: unverified offers are left off the needs board; "Needs waiting" counts needs, not proposals.
    with tempfile.TemporaryDirectory() as tmp:
        conn = store.connect(Path(tmp) / "test.db")
        doctor = item("offer", "volunteer_medical", 1)
        doctor.update(category="volunteers", needs_verification=True)
        store.save_extraction(conn, message("v_offer", [doctor]), "test")
        store.save_extraction(conn, message("v_need", [dict(item("need", "volunteer_medical", 1),
                                                            category="volunteers")]), "test")
        check("unverified offer not counted", store.needs_board(conn)["volunteer_medical"]["offer_left"], 0)
        check("need with only an unverified offer is Needed",
              store.needs_board(conn)["volunteer_medical"]["level"], "Needed")
        with conn:
            conn.execute("UPDATE items SET verified = 1 WHERE message_id = 'v_offer'")
        check("verified offer counted", store.needs_board(conn)["volunteer_medical"]["offer_left"], 1)

        for mid, it in [("w_need", item("need", "water", 4)), ("w_off1", item("offer", "water", 2)),
                        ("w_off2", item("offer", "water", 3))]:
            store.save_extraction(conn, message(mid, [it]), "test")
        store.save_proposals(conn, item_id(conn, "w_need"),
                             [{"offer_item_id": item_id(conn, "w_off1"), "quantity": 2, "reason": "t"},
                              {"offer_item_id": item_id(conn, "w_off2"), "quantity": 3, "reason": "t"}])
        check("two proposals, one need waiting", store.counters(conn)["needs_waiting"], 1)
        conn.close()

    total = 31 + 13 + 1 + 5 + 27 + 25 + 4
    print(f"{total - len(failures)}/{total} checks pass")
    for f in failures:
        print("FAIL", f)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
