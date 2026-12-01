"""On-screen replies for the public form, in Spanish, Catalan and English (AGENTS.md, Rules 2, 6, 7).

Unknown language: Spanish and English together.
"""

from puente.config import DONATION_URL

_TEXT = {
    "red": {
        "es": "Llama al 112 ahora. Se ha avisado a un coordinador.",
        "ca": "Truca al 112 ara. S'ha avisat un coordinador.",
        "en": "Call 112 now. A coordinator has been alerted.",
    },
    "thanks": {
        "es": "Gracias, un coordinador lo revisará.",
        "ca": "Gràcies, un coordinador ho revisarà.",
        "en": "Thanks, a coordinator will review it.",
    },
    "money": {
        "es": "Gracias. Por favor, dona a través del canal oficial: {url}",
        "ca": "Gràcies. Si us plau, fes la donació pel canal oficial: {url}",
        "en": "Thank you. Please donate through the official channel: {url}",
    },
    "unsafe": {
        "es": "Gracias por tu generosidad. Por seguridad no podemos aceptar medicamentos, comida casera "
              "ni sillas de coche usadas.",
        "ca": "Gràcies per la teva generositat. Per seguretat no podem acceptar medicaments, menjar casolà "
              "ni cadiretes de cotxe usades.",
        "en": "Thank you for your generosity. For safety we cannot accept medicines, homemade food "
              "or used car seats.",
    },
    "surplus": {
        "es": "¡Gracias! Ahora mismo tenemos suficiente de esto. Lo que más falta: {needed}.",
        "ca": "Gràcies! Ara mateix en tenim prou. El que més falta: {needed}.",
        "en": "Thank you! We have enough of this right now. What we need most: {needed}.",
    },
    "failed": {
        "es": "Tu mensaje se ha guardado y un coordinador lo leerá. Si hay una vida en peligro, llama al 112.",
        "ca": "El teu missatge s'ha desat i un coordinador el llegirà. Si hi ha una vida en perill, truca al 112.",
        "en": "Your message was saved and a coordinator will read it. If a life is in danger, call 112.",
    },
}

# Readable names for the Needed list in the surplus reply.
_ITEM_NAMES = {
    "es": {"water": "agua", "food": "comida", "blankets": "mantas", "clothes": "ropa",
           "baby_supplies": "productos para bebés", "shovels": "palas", "cleaning_supplies": "material de limpieza",
           "generator": "generadores"},
    "ca": {"water": "aigua", "food": "menjar", "blankets": "mantes", "clothes": "roba",
           "baby_supplies": "productes per a nadons", "shovels": "pales", "cleaning_supplies": "material de neteja",
           "generator": "generadors"},
    "en": {"water": "water", "food": "food", "blankets": "blankets", "clothes": "clothes",
           "baby_supplies": "baby supplies", "shovels": "shovels", "cleaning_supplies": "cleaning supplies",
           "generator": "generators"},
}


def text(kind: str, language: str | None, **values: str) -> str:
    """One reply in the sender's language, or Spanish + English if the language is not es/ca/en."""
    options = _TEXT[kind]
    if language in options:
        return options[language].format(url=DONATION_URL, **values)
    return " / ".join(options[lang].format(url=DONATION_URL, **values) for lang in ("es", "en"))


def needed_list(board: dict[str, dict], language: str | None) -> str:
    """Supplies currently marked Needed on the board, named in the sender's language."""
    names = _ITEM_NAMES.get(language or "", _ITEM_NAMES["en"])
    needed = [names[w] for w, b in sorted(board.items()) if b["level"] == "Needed" and w in names]
    return ", ".join(needed) or names["food"]


def for_message(result: dict, board: dict[str, dict]) -> list[tuple[str, str]]:
    """The replies to show, in order, as (style, text). Red always comes first (rule 2).

    style is "error" (red), "warning", "info" or "success", for the page to choose the box.
    Injection or scam messages get the normal thanks, with no hint of what was detected.
    """
    lang, flags = result.get("language"), set(result.get("flags", []))
    out: list[tuple[str, str]] = []
    if result.get("urgency") == "red":
        out.append(("error", text("red", lang)))
    if result.get("extraction_failed"):
        out.append(("warning", text("failed", lang)))
    elif "money" in flags:
        out.append(("info", text("money", lang)))
    elif "unsafe_donation" in flags:
        out.append(("info", text("unsafe", lang)))
    elif "surplus" in flags:
        out.append(("success", text("surplus", lang, needed=needed_list(board, lang))))
    elif result.get("urgency") != "red":
        out.append(("success", text("thanks", lang)))
    if result.get("follow_up_question"):
        out.append(("info", result["follow_up_question"]))
    return out
