"""Offline tests for the v1.5 geocode tool loop and the public form's red-first path.

No API calls and no network: the Anthropic client, geocode() and the database are replaced with fakes.
Run:  python tests/test_extractor_tool.py
"""

import json
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from puente import extractor, intake, seed, store  # noqa: E402
from puente.tools import geocode_tool  # noqa: E402

PAIPORTA = {"lat": 39.4283, "lon": -0.4172, "display_name": "Calle Mayor, Paiporta, Valencia", "precision": "street"}


def final_json(location: str | None = "Calle Mayor, Paiporta", urgency: str = "green",
               follow_up: str | None = None) -> str:
    return json.dumps({
        "language": "es", "items": [{"type": "offer", "category": "transport", "what": "van", "quantity": 6,
                                     "unit": "seats", "conditions": None, "can_deliver": True}],
        "location_text": location, "available_from": None, "available_until": None, "urgency": urgency,
        "urgency_reason": "test", "needs_verification": False, "flags": [], "follow_up_question": follow_up,
        "confidence": 0.9})


def text_response(text: str):
    return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)],
                           usage=SimpleNamespace(input_tokens=100, output_tokens=50))


def tool_response(n: int, place: str = "Calle Mayor, Paiporta"):
    block = SimpleNamespace(type="tool_use", id=f"toolu_{n}", name="geocode_location", input={"location_text": place})
    return SimpleNamespace(stop_reason="tool_use", content=[block],
                           usage=SimpleNamespace(input_tokens=90, output_tokens=20))


class FakeClient:
    """Plays back a script: a function of (request number, request kwargs) -> response."""

    def __init__(self, script):
        self.script, self.requests = script, []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        return self.script(len(self.requests), kwargs)


def main() -> None:
    failures: list[str] = []
    checked: list[str] = []

    def check(name: str, got, want) -> None:
        checked.append(name)
        if got != want:
            failures.append(f"{name}: got {got!r}, want {want!r}")

    logged: list[tuple[str, str]] = []
    geocode_calls: list[tuple[str, bool]] = []
    places = {"Calle Mayor, Paiporta": PAIPORTA}

    def fake_geocode(text, quick=False):
        geocode_calls.append((text, quick))
        return places.get(text)

    originals = (extractor._client, store.log_llm_call, geocode_tool.geocode, seed.geocode, store.connect,
                 intake.extract)
    store.log_llm_call = lambda mid, step, *a, **k: logged.append((mid, step))
    geocode_tool.geocode = fake_geocode
    seed.geocode = fake_geocode

    def use(script) -> FakeClient:
        client = FakeClient(script)
        extractor._client = lambda: client
        logged.clear()
        geocode_calls.clear()
        return client

    try:
        # 1. Tool loop: the model calls the tool, gets coordinates back, then returns the JSON.
        client = use(lambda n, kw: tool_response(1) if n == 1 else text_response(final_json()))
        result = extractor.extract("Tengo una furgoneta de 6 plazas, Calle Mayor, Paiporta", "t1")
        check("1 requests", len(client.requests), 2)
        check("1 tool offered", client.requests[0]["tools"][0]["name"], "geocode_location")
        check("1 tool_choice auto", client.requests[0]["tool_choice"], {"type": "auto"})
        check("1 JSON format kept", client.requests[0]["output_config"]["format"]["type"], "json_schema")
        check("1 geocode called in quick mode", geocode_calls, [("Calle Mayor, Paiporta", True)])
        sent = client.requests[1]["messages"][-1]["content"][0]
        check("1 tool_result type", sent["type"], "tool_result")
        check("1 tool_result id", sent["tool_use_id"], "toolu_1")
        check("1 tool_result coordinates", json.loads(sent["content"])["lat"], 39.4283)
        check("1 tool_result not an error", sent["is_error"], False)
        check("1 logged steps", [s for _, s in logged], ["extract_tool", "extract"])
        check("1 extraction ok", (result["status"], result["location_text"]), ("new", "Calle Mayor, Paiporta"))
        check("1 caller messages untouched", len(client.requests[0]["messages"]), 1)

        # 2. "not found": the tool says so and the model asks for street and town.
        client = use(lambda n, kw: tool_response(1, "zzqx nowhere") if n == 1 else
                     text_response(final_json("zzqx nowhere", follow_up="¿En qué calle y pueblo estás?")))
        result = extractor.extract("Tengo una furgoneta en zzqx nowhere", "t2")
        sent = client.requests[1]["messages"][-1]["content"][0]
        check("2 not found result", json.loads(sent["content"]), {"result": "not found"})
        check("2 not found is not an error", sent["is_error"], False)
        check("2 follow-up question kept", result["follow_up_question"], "¿En qué calle y pueblo estás?")

        # 3. Cap: a model that keeps calling the tool gets at most 2 calls, then tool_choice none.
        client = use(lambda n, kw: text_response(final_json()) if kw["tool_choice"]["type"] == "none"
                     else tool_response(n))
        result = extractor.extract("Tengo una furgoneta, Calle Mayor, Paiporta", "t3")
        check("3 geocode calls capped", len(geocode_calls), extractor.MAX_TOOL_CALLS)
        check("3 requests", len(client.requests), 3)
        check("3 last tool_choice none", client.requests[-1]["tool_choice"], {"type": "none"})
        check("3 logged steps", [s for _, s in logged], ["extract_tool", "extract_tool", "extract"])
        check("3 extraction ok", result["status"], "new")

        # 4. Bad tool input comes back as is_error, never a crash.
        check("4 empty input", geocode_tool.run_geocode_tool({"location_text": "  "})[1], True)
        check("4 long input", geocode_tool.run_geocode_tool({"location_text": "x" * 500})[1], True)
        check("4 wrong type", geocode_tool.run_geocode_tool({"location_text": 5})[1], True)

        # 5. Safety net still forces red after the tool loop, even if the model says green.
        use(lambda n, kw: tool_response(1) if n == 1 else text_response(final_json(urgency="green")))
        result = extractor.extract("Mi abuela está atrapada en casa, Calle Mayor, Paiporta", "t5")
        check("5 red by keyword", (result["urgency"], result["urgency_source"]), ("red", "keyword"))

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            db = Path(tmp) / "test.db"
            store.connect = lambda db_path=db: originals[4](db_path)

            # 6. Fallback: the model skips the tool, code still geocodes location_text afterwards.
            client = use(lambda n, kw: text_response(final_json()))
            out = intake.process_message("Tengo una furgoneta de 6 plazas, Calle Mayor, Paiporta")
            conn = store.connect()
            msg = dict(conn.execute("SELECT * FROM messages WHERE id = ?", (out["message_id"],)).fetchone())
            check("6 one model call, no tool", [s for _, s in logged], ["extract"])
            check("6 code geocoded afterwards", geocode_calls, [("Calle Mayor, Paiporta", True)])
            check("6 lat saved", msg["lat"], PAIPORTA["lat"])

            # 7. Red first: keywords only, no model and no geocode call, alert saved at once.
            def must_not_run(*a, **k):
                raise AssertionError("the extractor ran before the 112 screen")
            intake.extract = must_not_run
            geocode_calls.clear()
            started = time.perf_counter()
            early = intake.red_first("Mi abuela está atrapada en el segundo piso, Paiporta", "Ana", "600000000", "es")
            elapsed = time.perf_counter() - started
            check("7 red outcome", early["result"]["urgency"], "red")
            check("7 112 reply first", early["replies"][0], ("error", "Llama al 112 ahora. Se ha avisado a un coordinador."))
            check("7 no geocode call", geocode_calls, [])
            check("7 fast (< 1 s)", elapsed < 1.0, True)
            alerts = [a["id"] for a in store.red_alerts(conn)]
            check("7 alert raised before the AI", early["message_id"] in alerts, True)
            check("7 no keyword -> None", intake.red_first("Tengo mantas en Sedaví"), None)

            # 8. The extraction then replaces the stub under the same id and stays red.
            intake.extract = originals[5]
            use(lambda n, kw: text_response(final_json(location="Paiporta", urgency="green")))
            out = intake.process_message("Mi abuela está atrapada en el segundo piso, Paiporta", "Ana",
                                         "600000000", early["message_id"])
            rows = conn.execute("SELECT urgency FROM messages WHERE id = ?", (early["message_id"],)).fetchall()
            check("8 same message replaced", [r[0] for r in rows], ["red"])
            check("8 reply still 112 first", out["replies"][0][0], "error")

            # 9. If the coordinator already handled the early alert, it stays closed.
            early = intake.red_first("He is unconscious on Calle Mayor, Paiporta", language="en")
            store.mark_handled(conn, early["message_id"])
            intake.process_message("He is unconscious on Calle Mayor, Paiporta", message_id=early["message_id"])
            status = conn.execute("SELECT status FROM messages WHERE id = ?", (early["message_id"],)).fetchone()[0]
            check("9 handled alert stays closed", status, "closed")
            conn.close()
    finally:
        (extractor._client, store.log_llm_call, geocode_tool.geocode, seed.geocode, store.connect,
         intake.extract) = originals

    total = len(checked)
    if failures:
        print(f"FAILED {len(failures)} of {total} checks:")
        for f in failures:
            print(" -", f)
        sys.exit(1)
    print(f"OK: {total}/{total} checks passed (tool loop, not found, cap, bad input, safety net, fallback, red first)")


if __name__ == "__main__":
    main()
