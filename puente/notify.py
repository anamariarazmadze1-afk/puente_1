"""Simulated notifications for an approved match (v1.4): one message per side with a confirm link.

Nothing is sent: the texts are stored and shown on the coordinator's card, marked as simulated.
Each side gets its own random token; the public page pages/confirm.py reads it from ?t=<token>.
Languages: es, ca, en (the language of that person's own message); unknown: Spanish and English.
"""

import secrets

from puente import store
from puente.settings import get_secret

DEFAULT_BASE_URL = "http://localhost:8501"

_TEXT = {
    "need": {
        "es": "Simulacro Puente: {name} ({phone}) puede ayudarte con {item}. Está en: {place}. Hora: {time}. "
              "Confirma aquí: {link}",
        "ca": "Simulacre Puente: {name} ({phone}) et pot ajudar amb {item}. És a: {place}. Hora: {time}. "
              "Confirma aquí: {link}",
        "en": "Puente flood drill: {name} ({phone}) can help you with {item}. They are at: {place}. Time: {time}. "
              "Please confirm: {link}",
    },
    "offer": {
        "es": "Simulacro Puente: ¡gracias! {name} ({phone}) necesita {item}. Dónde: {place}. Hora: {time}. "
              "Confirma aquí: {link}",
        "ca": "Simulacre Puente: gràcies! {name} ({phone}) necessita {item}. On: {place}. Hora: {time}. "
              "Confirma aquí: {link}",
        "en": "Puente flood drill: thank you! {name} ({phone}) needs {item}. Where: {place}. Time: {time}. "
              "Please confirm: {link}",
    },
}
_NO_TIME = {"es": "a acordar por teléfono", "ca": "a acordar per telèfon", "en": "to agree by phone"}
_NO_NAME = {"es": "Una persona", "ca": "Una persona", "en": "Someone"}
_NO_PHONE = {"es": "sin teléfono", "ca": "sense telèfon", "en": "no phone given"}
_NO_PLACE = {"es": "lugar por confirmar", "ca": "lloc per confirmar", "en": "place to be confirmed"}
ITEM_NAMES = {
    "es": {"water": "agua", "food": "comida", "blankets": "mantas", "clothes": "ropa",
           "baby_supplies": "productos para bebés", "shovels": "palas", "cleaning_supplies": "material de limpieza",
           "generator": "un generador", "van": "una furgoneta", "car": "un coche", "bed": "alojamiento",
           "storage": "almacenaje", "volunteer_general": "voluntariado", "volunteer_medical": "ayuda sanitaria",
           "volunteer_electrician": "un electricista", "other": "ayuda"},
    "ca": {"water": "aigua", "food": "menjar", "blankets": "mantes", "clothes": "roba",
           "baby_supplies": "productes per a nadons", "shovels": "pales", "cleaning_supplies": "material de neteja",
           "generator": "un generador", "van": "una furgoneta", "car": "un cotxe", "bed": "allotjament",
           "storage": "emmagatzematge", "volunteer_general": "voluntariat", "volunteer_medical": "ajuda sanitària",
           "volunteer_electrician": "un electricista", "other": "ajuda"},
    "en": {"water": "water", "food": "food", "blankets": "blankets", "clothes": "clothes",
           "baby_supplies": "baby supplies", "shovels": "shovels", "cleaning_supplies": "cleaning supplies",
           "generator": "a generator", "van": "a van", "car": "a car", "bed": "a place to stay",
           "storage": "storage", "volunteer_general": "volunteers", "volunteer_medical": "medical help",
           "volunteer_electrician": "an electrician", "other": "help"},
}


def base_url() -> str:
    """Where the confirm links point: PUBLIC_BASE_URL (Streamlit secrets or .env), else localhost."""
    return (get_secret("PUBLIC_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")


def first_name(name: str | None) -> str | None:
    return name.split()[0].rstrip(",") if name and name.split() else None


def item_text(what: str, quantity: float | None, unit: str | None, lang: str) -> str:
    name = ITEM_NAMES[lang].get(what, what.replace("_", " "))
    if quantity and quantity > 1:  # units are English words from the extractor: only shown in English
        return f"{name} ({quantity:g} {unit})" if unit and lang == "en" else f"{name} ({quantity:g})"
    return name


def _one(side: str, lang: str, m: dict, pickup_time: str | None, link: str) -> str:
    other = "offer" if side == "need" else "need"
    return _TEXT[side][lang].format(
        name=first_name(m[f"{other}_name"]) or _NO_NAME[lang], phone=m[f"{other}_phone"] or _NO_PHONE[lang],
        item=item_text(m[f"{side}_what"], m["quantity"], m[f"{side}_unit"], lang),
        place=m[f"{other}_location"] or _NO_PLACE[lang], time=pickup_time or _NO_TIME[lang], link=link)


def message_text(side: str, language: str | None, m: dict, pickup_time: str | None, link: str) -> str:
    """One side's message in its language, or Spanish + English when the language is not es/ca/en."""
    if language in _TEXT[side]:
        return _one(side, language, m, pickup_time, link)
    return " / ".join(_one(side, lang, m, pickup_time, link) for lang in ("es", "en"))


def notify_both(conn, match_id: int, pickup_time: str | None = None, base: str | None = None) -> list[dict]:
    """Create both simulated messages with fresh confirm links (older links stop working).

    Only for approved matches (store raises ValueError otherwise). Returns the stored messages.
    """
    m = store.match_detail(conn, match_id)
    if m is None:
        raise ValueError(f"match {match_id} does not exist")
    base = (base or base_url()).rstrip("/")
    messages = []
    for side in store.TOKEN_SIDES:
        token = secrets.token_urlsafe(16)
        language = m[f"{side}_language"]
        messages.append({"side": side, "token": token, "language": language,
                         "text": message_text(side, language, m, pickup_time, f"{base}/confirm?t={token}")})
    store.save_notifications(conn, match_id, pickup_time, messages)
    return store.match_notifications(conn, match_id)
