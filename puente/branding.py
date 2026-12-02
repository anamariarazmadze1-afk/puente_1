"""Shared look for the dashboard and the public pages: the Puente logo (v1.6) and the 112 banner (v1.7)."""

import html

RED = "#B42318"

_LINK_PATH = ("M3.9 12c0-1.71 1.39-3.1 3.1-3.1h4V7H7c-2.76 0-5 2.24-5 5s2.24 5 5 5h4v-1.9H7c-1.71 0-3.1-1.39-3.1-3.1z"
              "M8 13h8v-2H8v2zm9-6h-4v1.9h4c1.71 0 3.1 1.39 3.1 3.1s-1.39 3.1-3.1 3.1h-4V17h4c2.76 0 5-2.24 5-5s-2.24-5-5-5z")

# Drill mode: the 112 banner never dials. Catalan and other languages fall back to Spanish.
DRILL_TEXT = {
    "es": "Simulacro: en una emergencia real, esto llamaría al 112",
    "en": "Drill: in a real emergency, this would call 112",
}


def logo_svg(fill: str = "#FFFFFF", size: int = 24) -> str:
    """Material "link" icon used as the Puente mark (white on the teal tile by default)."""
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="{fill}" aria-hidden="true">'
            f'<path d="{_LINK_PATH}"/></svg>')


def drill_text(lang: str | None) -> str:
    """The drill notice in the page language (es, en); anything else gets Spanish."""
    return DRILL_TEXT.get((lang or "es").lower(), DRILL_TEXT["es"])


def call_112_html(lang: str | None, drill: bool, label: str, sub: str = "", light: bool = False) -> str:
    """The one place that builds a 112 banner. In drill mode: the drill notice and no link at all.

    Only with drill off is it a real tap-to-call `tel:112` link. light=True: white box on the red screen.
    """
    bg, fg = ("#FFFFFF", RED) if light else (RED, "#FFFFFF")
    size = 22 if light else 18
    style = (f"display:block;background:{bg};color:{fg};text-decoration:none;"
             f"border-radius:12px;padding:14px 16px;text-align:center;font-size:{size}px;font-weight:700;"
             f"margin:4px 0 8px;")
    if drill:
        return (f'<div class="pf-112 pf-drill" role="note" style="{style}">'
                f'<span style="color:{fg}">{html.escape(drill_text(lang))}</span></div>')
    small = (f'<small style="display:block;font-size:13px;font-weight:500;opacity:.9;color:{fg}">'
             f'{html.escape(sub)}</small>') if sub else ""
    return (f'<a class="pf-112" href="tel:112" style="{style}">'
            f'<span style="color:{fg}">📞 {html.escape(label)}</span>{small}</a>')
