"""Public message form: people offering or needing help send one free-text message (mobile first).

Layout follows the Figma frames "Public form" (form, thanks, red, surplus). Result screens replace
the form via st.session_state. Shows only the sender's own reply: no dashboard, no other messages.
"""

import html
import re

import streamlit as st

from puente import replies, store
from puente.branding import logo_svg
from puente.config import DEMO_NOW
from puente.intake import MAX_CHARS, process_message, red_first
from puente.settings import load_api_key

MAX_MESSAGES_PER_SESSION = 5
RED = "#B42318"

# Page wording in the two languages of the switch. Replies themselves follow the message's language.
UI = {
    "EN": {
        "title": "Ask for help or offer help", "sub": "A real person reads every message.",
        "message": "Your message", "placeholder": "What do you need or what can you offer? Include where you are.",
        "example": 'Example: "I have a van with 6 seats in Benetússer"',
        "name": "Name (optional)", "name_ph": "e.g. Ana",
        "phone": "Phone (optional, don't enter a real number during the demo)", "phone_ph": "e.g. 600 000 000",
        "phone_note": "Only the coordinator sees your phone number.", "send": "Send message",
        "call112": "Life in danger? Call 112 first", "empty": "Please write a message.",
        "limit": "You have sent the maximum number of messages for now. If a life is in danger, call 112.",
        "your_message": "Your message", "reference": "Reference", "sent": "Sent",
        "call_back": "If we need more details, we will call the phone number you gave.",
        "another": "Send another message", "offer_else": "Offer something else",
        "we_need": "We need | Necesitamos", "saved": "We saved your offer in case it is needed later.",
        "enough": "We have enough of this right now.",
    },
    "ES": {
        "title": "Pide ayuda u ofrece ayuda", "sub": "Una persona real lee cada mensaje.",
        "message": "Tu mensaje", "placeholder": "¿Qué necesitas o qué puedes ofrecer? Di dónde estás.",
        "example": 'Ejemplo: "Tengo una furgoneta de 6 plazas en Benetússer"',
        "name": "Nombre (opcional)", "name_ph": "p. ej. Ana",
        "phone": "Teléfono (opcional, no pongas un número real durante la demo)", "phone_ph": "p. ej. 600 000 000",
        "phone_note": "Solo el coordinador ve tu teléfono.", "send": "Enviar mensaje",
        "call112": "¿Peligro de muerte? Llama primero al 112", "empty": "Escribe un mensaje.",
        "limit": "Has enviado el máximo de mensajes por ahora. Si hay una vida en peligro, llama al 112.",
        "your_message": "Tu mensaje", "reference": "Referencia", "sent": "Enviado",
        "call_back": "Si necesitamos más detalles, te llamaremos al teléfono que diste.",
        "another": "Enviar otro mensaje", "offer_else": "Ofrecer otra cosa",
        "we_need": "Necesitamos | We need", "saved": "Hemos guardado tu oferta por si hace falta más adelante.",
        "enough": "Ahora mismo tenemos suficiente.",
    },
}

CSS = f"""
<style>
.block-container {{ max-width: 430px; padding-top: 3rem; }}
.block-container h2 {{ font-size: 28px; }}
/* Keep the brand and the ES/EN switch on one row on phones (Streamlit stacks columns below 640 px). */
.st-key-topbar [data-testid="stHorizontalBlock"] {{ flex-wrap: nowrap; }}
.st-key-topbar [data-testid="stColumn"] {{ min-width: 0 !important; width: auto !important; flex: 1 1 0 !important; }}
.st-key-topbar [data-testid="stColumn"]:last-child {{ display: flex; justify-content: flex-end; }}
.pf-brand {{ display: flex; align-items: center; gap: 10px; font-size: 22px; font-weight: 700; }}
.pf-logo {{ width: 32px; height: 32px; border-radius: 8px; background: #0B6E69;
  display: flex; align-items: center; justify-content: center; }}
.pf-hero {{ text-align: center; }}
.pf-icon {{ width: 72px; height: 72px; border-radius: 999px; margin: 8px auto 12px; display: flex;
  align-items: center; justify-content: center; font-size: 34px; }}
.pf-112 {{ display: block; background: {RED}; color: #FFFFFF !important; text-decoration: none !important;
  border-radius: 12px; padding: 14px 16px; text-align: center; font-size: 18px; font-weight: 700; margin: 4px 0 8px; }}
.pf-112 small {{ display: block; font-size: 13px; font-weight: 500; opacity: .9; }}
[class*="st-key-msgbox"], [class*="st-key-needbox"] {{ background: #EEF1F4; border-radius: 12px; padding: 12px 16px; }}
</style>
"""

RED_SCREEN_CSS = f"""
<style>
[data-testid="stApp"], [data-testid="stHeader"] {{ background: {RED}; }}
[data-testid="stMarkdownContainer"], [data-testid="stMarkdownContainer"] * {{ color: #FFFFFF; }}
.pf-logo {{ background: #FFFFFF; }}
[class*="st-key-call112"] a {{ background: #FFFFFF !important; border-color: #FFFFFF !important; min-height: 64px; }}
[class*="st-key-call112"] a, [class*="st-key-call112"] a * {{ color: {RED} !important; font-size: 24px; font-weight: 700; }}
[class*="st-key-waitbox"] {{ border: 1px solid #FFFFFF; border-radius: 12px; padding: 12px 16px; }}
</style>
"""

st.set_page_config(page_title="Puente | Send a message", page_icon="🌉", layout="centered")
load_api_key()
st.markdown(CSS, unsafe_allow_html=True)

result = st.session_state.get("result")
is_red = bool(result and result["result"].get("urgency") == "red")
if is_red:
    st.markdown(RED_SCREEN_CSS, unsafe_allow_html=True)

# --- Top bar: brand + language switch ---
with st.container(key="topbar"):
    brand, switch = st.columns([2, 1.2], vertical_alignment="center")
brand.markdown(f'<div class="pf-brand"><div class="pf-logo">{logo_svg(RED if is_red else "#FFFFFF", 20)}'
               f'</div>Puente</div>', unsafe_allow_html=True)
lang = switch.segmented_control("Language", ["ES", "EN"], default="ES", key="ui_lang",
                                label_visibility="collapsed") or "ES"
t = UI[lang]
st.divider()


def call_112_banner() -> None:
    """Red tap-to-call banner at the top of every non-red screen (the red screen has its own big button)."""
    tap = "Pulsa para llamar" if lang == "ES" else "Tap to call"
    st.markdown(f'<a class="pf-112" href="tel:112">📞 {t["call112"]}<small>{tap}</small></a>',
                unsafe_allow_html=True)


def reset() -> None:
    st.session_state.pop("result", None)


def quote(text: str) -> str:
    safe = text.replace("<", "&lt;").replace(">", "&gt;")  # no raw HTML; apostrophes stay readable
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|~:])", r"\\\1", safe)


def needed_pairs() -> list[tuple[str, str]]:
    """Supplies marked Needed on the board, as (English, Spanish) names. Read-only."""
    conn = store.connect()
    try:
        board = store.needs_board(conn)
    finally:
        conn.close()
    english = [n for n in replies.needed_list(board, "en").split(", ") if n]
    spanish = [n for n in replies.needed_list(board, "es").split(", ") if n]
    return list(zip(english, spanish))


def thanks_screen(outcome: dict) -> None:
    res, kind = outcome["result"], outcome["replies"]
    st.markdown('<div class="pf-hero"><div class="pf-icon" style="background:#E6F2F1;color:#0B6E69">✓</div></div>',
                unsafe_allow_html=True)
    main_reply = next((text for style, text in kind if style in ("success", "info", "warning")), "")
    st.markdown(f"<h2 style='text-align:center;margin:0'>{html.escape(main_reply)}</h2>", unsafe_allow_html=True)
    if not res.get("extraction_failed") and main_reply == replies.text("thanks", res.get("language")):
        other = replies.text("thanks", "en" if res.get("language") == "es" else "es")
        st.markdown(f"<p style='text-align:center;color:#4A5563'>{html.escape(other)}</p>", unsafe_allow_html=True)
    with st.container(key="msgbox"):
        st.markdown(f"**{t['your_message']}**  \n“{quote(outcome['text'])}”")
        st.caption(f"{t['reference']} {outcome['message_id']} | {t['sent']} {outcome['sent']}")
    if res.get("follow_up_question"):
        st.info(res["follow_up_question"], icon=":material/help:")
    if outcome["phone"]:
        st.caption(t["call_back"])
    st.button(t["another"], icon=":material/chat:", width="stretch", on_click=reset)


def red_screen(outcome: dict) -> None:
    res = outcome["result"]
    first = outcome["replies"][0][1]  # rule 2: the 112 reply in the sender's language comes first
    second = replies.text("red", "en" if res.get("language") == "es" else "es")
    st.markdown(f'<div class="pf-hero"><div class="pf-icon" style="background:#FFFFFF;color:{RED}">⚠</div>'
                f'<h1 style="margin:0">{html.escape(first.split(".")[0])}.</h1>'
                f'<h3 style="margin:4px 0 12px">{html.escape(second.split(".")[0])}.</h3>'
                f'<p>{html.escape(". ".join(first.split(". ")[1:]))}<br>{html.escape(". ".join(second.split(". ")[1:]))}'
                f'</p></div>', unsafe_allow_html=True)
    with st.container(key="call112"):
        st.link_button("Call 112", "tel:112", icon=":material/call:", width="stretch")
    st.markdown("<p style='text-align:center;font-size:14px'>Tap to call | Pulsa para llamar</p>",
                unsafe_allow_html=True)
    with st.container(key="waitbox"):
        st.markdown("**While you wait | Mientras esperas**  \n"
                    "Go to the highest floor. Stay out of garages, basements and underpasses.  \n"
                    "Sube a la planta más alta. No bajes a garajes, sótanos ni pasos subterráneos.")
    if res.get("follow_up_question"):  # shown only after the 112 reply (AGENTS.md rule 2)
        st.markdown(f"**{html.escape(res['follow_up_question'])}**")
    st.markdown(f"<p style='text-align:center;font-size:14px;margin-top:24px'>{t['sent']} {outcome['sent']} | "
                f"{t['reference']} {outcome['message_id']}</p>", unsafe_allow_html=True)


def surplus_screen(outcome: dict) -> None:
    res = outcome["result"]
    item = next((i["what"] for i in res.get("items", []) if i["type"] == "offer"), "this").replace("_", " ")
    st.markdown('<div class="pf-hero"><div class="pf-icon" style="background:#EEF1F4">📦</div>'
                '<h2 style="margin:0">Thank you! ¡Gracias!</h2>'
                f'<p style="font-size:18px;margin:6px 0 2px">We have enough {html.escape(item)} right now.</p>'
                '<p style="color:#4A5563">Ahora mismo tenemos suficiente.</p></div>', unsafe_allow_html=True)
    with st.container(key="needbox"):
        st.markdown(f"**{t['we_need']}**")
        for english, spanish in needed_pairs():
            st.markdown(f":primary-badge[:material/add_circle: **{english.capitalize()} | {spanish}** Needed]")
    st.caption(t["saved"])
    st.button(t["offer_else"], icon=":material/add_circle:", type="primary", width="stretch",
              on_click=reset)


def form_screen() -> None:
    st.markdown(f"## {t['title']}")
    st.markdown(f":gray[{t['sub']}]")
    sent = st.session_state.get("sent_count", 0)
    if sent >= MAX_MESSAGES_PER_SESSION:
        st.warning(t["limit"])
        return
    message = st.text_area(t["message"], max_chars=MAX_CHARS, height=150, placeholder=t["placeholder"])
    st.caption(t["example"])
    name = st.text_input(t["name"], max_chars=60, placeholder=t["name_ph"])
    phone = st.text_input(t["phone"], max_chars=20, placeholder=t["phone_ph"])
    st.caption(f":material/lock: {t['phone_note']}")
    if st.button(t["send"], type="primary", icon=":material/send:", width="stretch"):
        if not message.strip():
            st.warning(t["empty"])
            return
        st.session_state["sent_count"] = sent + 1
        meta = {"text": message.strip()[:MAX_CHARS], "phone": bool(phone.strip()), "sent": f"{DEMO_NOW:%H:%M}"}
        early = red_first(message, name, phone, lang.lower())  # keywords only: no AI, no tool, no waiting
        if early:
            st.session_state["result"] = {**early, **meta}
            st.session_state["pending"] = {"text": message, "name": name, "phone": phone,
                                           "message_id": early["message_id"]}
            st.rerun()  # show the 112 screen now; the extraction runs after it is drawn
        with st.spinner("…"):
            try:
                outcome = process_message(message, name, phone)
            except Exception:  # never crash for the public: the message may not be saved
                st.error("Sorry, something went wrong and your message may not have been saved. Please try again "
                         "in a minute. If a life is in danger, call 112.")
                return
        outcome.update(meta)
        st.session_state["result"] = outcome
        st.rerun()


if not is_red:
    call_112_banner()

if result is None:
    form_screen()
elif is_red:
    red_screen(result)
    pending = st.session_state.get("pending")
    if pending and result.get("pending_extraction"):  # 112 screen already drawn above
        st.session_state.pop("pending")
        outcome = None
        try:
            with st.spinner("…"):
                outcome = process_message(pending["text"], pending["name"], pending["phone"], pending["message_id"])
        except Exception:  # the red alert is already saved; keep the 112 screen as it is
            outcome = None
        if outcome and outcome["result"].get("urgency") == "red":  # always: the safety net keeps it red
            st.session_state["result"] = {**result, **outcome, "pending_extraction": False}
            st.rerun()  # adds the follow-up question, if any, under the 112 reply
else:
    if "surplus" in result["result"].get("flags", []):
        surplus_screen(result)
    else:
        thanks_screen(result)  # normal, money, unsafe donation, or failed extraction
