"""Public confirm page for a simulated notification (v1.4): /confirm?t=<token>.

The token is the only key: the page shows this person's own match summary and two buttons,
"I confirm" and "I can't make it". A wrong, old or used link shows a friendly message and no data.
Hidden from page navigation (showSidebarNavigation = false), like the public form.
"""

import re

import streamlit as st

from puente import notify, store
from puente.settings import drill_mode
from puente.branding import call_112_html, logo_svg

UI = {
    "en": {
        "title": "Please confirm", "need": "Help is coming", "offer": "Thank you for helping",
        "what_need": "You will get", "what_offer": "You are giving", "with": "With", "where": "Where",
        "when": "When", "no_time": "time to agree by phone", "confirm": "I confirm", "cant": "I can't make it",
        "done_ok": "Thank you, you confirmed. A coordinator will follow up.",
        "done_cant": "Thank you for telling us. A coordinator will contact you.",
        "used": "You already answered this link. Thank you. If something changed, call the coordinator.",
        "invalid": "This link is not valid any more. If you need help, send a new message or call the coordinator. "
                   "If a life is in danger, call 112.",
        "drill": "Flood drill: this is a simulation.",
        "call112": "Life in danger? Call 112", "tap": "Tap to call",
    },
    "es": {
        "title": "Confirma, por favor", "need": "La ayuda está en camino", "offer": "Gracias por ayudar",
        "what_need": "Vas a recibir", "what_offer": "Vas a dar", "with": "Con", "where": "Dónde",
        "when": "Cuándo", "no_time": "hora a acordar por teléfono", "confirm": "Confirmo",
        "cant": "No puedo ir", "done_ok": "Gracias, has confirmado. Un coordinador hará el seguimiento.",
        "done_cant": "Gracias por avisar. Un coordinador se pondrá en contacto contigo.",
        "used": "Ya respondiste a este enlace. Gracias. Si algo ha cambiado, llama al coordinador.",
        "invalid": "Este enlace ya no es válido. Si necesitas ayuda, envía un mensaje nuevo o llama al coordinador. "
                   "Si hay una vida en peligro, llama al 112.",
        "drill": "Simulacro de inundación: esto es una simulación.",
        "call112": "¿Peligro de muerte? Llama al 112", "tap": "Pulsa para llamar",
    },
    "ca": {
        "title": "Confirma, si us plau", "need": "L'ajuda és en camí", "offer": "Gràcies per ajudar",
        "what_need": "Rebràs", "what_offer": "Donaràs", "with": "Amb", "where": "On",
        "when": "Quan", "no_time": "hora a acordar per telèfon", "confirm": "Confirmo",
        "cant": "No hi puc anar", "done_ok": "Gràcies, has confirmat. Un coordinador en farà el seguiment.",
        "done_cant": "Gràcies per avisar. Un coordinador es posarà en contacte amb tu.",
        "used": "Ja has respost aquest enllaç. Gràcies. Si alguna cosa ha canviat, truca al coordinador.",
        "invalid": "Aquest enllaç ja no és vàlid. Si necessites ajuda, envia un missatge nou o truca al coordinador. "
                   "Si hi ha una vida en perill, truca al 112.",
        "drill": "Simulacre d'inundació: això és una simulació.",
        "call112": "Perill de mort? Truca al 112", "tap": "Prem per trucar",
    },
}

CSS = """
<style>
.block-container { max-width: 430px; padding-top: 3rem; }
.pf-brand { display: flex; align-items: center; gap: 10px; font-size: 22px; font-weight: 700; }
.pf-logo { width: 32px; height: 32px; border-radius: 8px; background: #0B6E69;
  display: flex; align-items: center; justify-content: center; }
</style>
"""


def plain(text: str | None) -> str:
    """User-written text shown as plain text (no HTML, no markdown)."""
    safe = (text or "").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|~:])", r"\\\1", safe)


st.set_page_config(page_title="Puente | Confirm", page_icon="🌉", layout="centered")
st.markdown(CSS, unsafe_allow_html=True)
st.markdown(f'<div class="pf-brand"><div class="pf-logo">{logo_svg("#FFFFFF", 20)}</div>Puente</div>',
            unsafe_allow_html=True)
st.divider()

token = st.query_params.get("t")
answered = st.session_state.get("answered", {})

conn = store.connect()
try:
    status, view = store.token_view(conn, token)
    lang = (view or {}).get("language")
    t = UI.get(lang, UI["es"])  # Spanish by default on public pages (v1.6)

    if token in answered:  # this browser just answered: say thanks
        st.success(t["done_ok"] if answered[token] == "confirmed" else t["done_cant"], icon=":material/check:")
    elif status == "used":
        st.info(t["used"], icon=":material/task_alt:")
    elif status != "ok":
        st.info(UI["es"]["invalid"] + "\n\n" + UI["en"]["invalid"], icon=":material/link_off:")
    else:
        st.markdown(f"## {t[view['side']]}")
        st.caption(t["drill"])
        with st.container(border=True):
            what_label = t["what_need"] if view["side"] == "need" else t["what_offer"]
            item = notify.item_text(view["what"], view["quantity"], view["unit"], lang if lang in UI else "es")
            name = notify.first_name(view["other_name"]) or "-"
            st.markdown(f"**{what_label}:** {plain(item)}  \n"
                        f"**{t['with']}:** {plain(name)} ({plain(view['other_phone'] or '-')})  \n"
                        f"**{t['where']}:** {plain(view['other_place'] or '-')}  \n"
                        f"**{t['when']}:** {plain(view['pickup_time'] or t['no_time'])}")
        st.markdown(f"#### {t['title']}")
        if st.button(t["confirm"], type="primary", icon=":material/check:", width="stretch"):
            result = store.answer_token(conn, token, "confirmed")
            if result in ("recorded", "confirmed_both"):
                st.session_state["answered"] = {**answered, token: "confirmed"}
            st.rerun()
        if st.button(t["cant"], icon=":material/event_busy:", width="stretch"):
            result = store.answer_token(conn, token, "cant_make_it")
            if result == "recorded":
                st.session_state["answered"] = {**answered, token: "cant_make_it"}
            st.rerun()
    st.divider()  # 112 banner on every state of the page; drill mode (default) never dials
    st.markdown(call_112_html(lang, drill_mode(), t["call112"], t["tap"]), unsafe_allow_html=True)
finally:
    conn.close()
