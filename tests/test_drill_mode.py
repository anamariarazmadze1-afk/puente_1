"""Offline tests for DRILL_MODE (v1.7): in drill mode no 112 banner or button ever dials.

No API calls and no network. Renders the public pages with Streamlit's AppTest.
Run:  python tests/test_drill_mode.py
"""

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from streamlit.testing.v1 import AppTest  # noqa: E402

from puente import branding, settings  # noqa: E402

ES = "Simulacro: en una emergencia real, esto llamaría al 112"
EN = "Drill: in a real emergency, this would call 112"
passed = failed = 0


def check(name: str, got, expected) -> None:
    global passed, failed
    if got == expected:
        passed += 1
    else:
        failed += 1
        print(f"FAIL {name}: got {got!r}, expected {expected!r}")


def set_drill(value: str | None) -> None:
    if value is None:
        os.environ.pop("DRILL_MODE", None)
    else:
        os.environ["DRILL_MODE"] = value


def page_html(page: str, state: dict | None = None) -> str:
    """Run a public page and return all its markdown output joined together."""
    at = AppTest.from_file(str(ROOT / "pages" / page), default_timeout=30)
    for key, value in (state or {}).items():
        at.session_state[key] = value
    at.run()
    check(f"{page} runs without exceptions", [e.value for e in at.exception], [])
    return "\n".join(m.value for m in at.markdown)


RED_RESULT = {"result": {"urgency": "red", "language": "es", "follow_up_question": None},
              "replies": [("error", "Llama al 112 ahora. Se ha avisado a un coordinador.")],
              "message_id": "m_test", "sent": "10:00", "text": "atrapado", "phone": False}

# 1. The setting: on unless clearly switched off (a missing or misspelled value stays safe).
for value, expected in [(None, True), ("", True), ("true", True), ("1", True), ("yes please", True),
                        ("false", False), ("FALSE", False), ("0", False), ("off", False), (" No ", False)]:
    set_drill(value)
    check(f"DRILL_MODE={value!r}", settings.drill_mode(), expected)

# 2. The helper: drill text in the selected language, never a link; real link only with drill off.
check("drill es text", ES in branding.call_112_html("es", True, "Call 112"), True)
check("drill ES (page code) text", ES in branding.call_112_html("ES", True, "Call 112"), True)
check("drill en text", EN in branding.call_112_html("EN", True, "Call 112"), True)
check("drill ca falls back to es", ES in branding.call_112_html("ca", True, "Call 112"), True)
check("drill None falls back to es", ES in branding.call_112_html(None, True, "Call 112"), True)
for lang in ("es", "en", "ca", None):
    for light in (False, True):
        check(f"drill {lang} light={light} has no link", "tel:" in branding.call_112_html(lang, True, "x", "y", light),
              False)
check("drill off is a tel:112 link", 'href="tel:112"' in branding.call_112_html("es", False, "Call 112"), True)
check("drill off shows no drill text", ES in branding.call_112_html("es", False, "Call 112"), False)

# 3. Source check: no page builds its own tel: link (all 112 links go through branding.call_112_html).
for path in [ROOT / "app.py", *sorted((ROOT / "pages").glob("*.py"))]:
    check(f"no tel: literal in {path.name}", bool(re.search(r"tel:", path.read_text(encoding="utf-8"))), False)

# 4. Rendered pages, drill on (default): form, red result screen, confirm page. No tel:, drill text shown.
set_drill(None)
for name, page, state, text in [
    ("form ES", "send_message.py", None, ES),
    ("form EN", "send_message.py", {"ui_lang": "EN"}, EN),
    ("red screen ES", "send_message.py", {"result": RED_RESULT}, ES),
    ("red screen EN", "send_message.py", {"result": RED_RESULT, "ui_lang": "EN"}, EN),
    ("confirm page", "confirm.py", None, ES),
]:
    out = page_html(page, state)
    check(f"{name}: no tel: link", "tel:" in out, False)
    check(f"{name}: drill text shown", text in out, True)

# 5. Drill off: the real tap-to-call link comes back on the same screens.
set_drill("off")
for name, page, state in [("form", "send_message.py", None), ("red screen", "send_message.py", {"result": RED_RESULT}),
                          ("confirm page", "confirm.py", None)]:
    out = page_html(page, state)
    check(f"drill off, {name}: tel:112 link", 'href="tel:112"' in out, True)
    check(f"drill off, {name}: no drill text", ES in out or EN in out, False)
set_drill(None)

total = passed + failed
print(f"{passed}/{total} checks pass" if not failed else f"{failed} of {total} checks FAILED")
sys.exit(1 if failed else 0)
