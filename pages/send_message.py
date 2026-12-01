"""Public message form: people offering or needing help send one free-text message (mobile first).

Shows only the sender's own reply. No dashboard, no other people's messages.
"""

import streamlit as st

from puente.intake import MAX_CHARS, process_message
from puente.settings import load_api_key

MAX_MESSAGES_PER_SESSION = 5

st.set_page_config(page_title="Puente · Send a message", page_icon="🌉", layout="centered")
load_api_key()

st.title("Puente")
st.error("**Life in danger? Call 112 first.**  ·  ¿Peligro de muerte? Llama al 112.  ·  Perill de mort? Truca al 112.")
st.write("Offer help or ask for help during the flood. A coordinator reads every message.  \n"
         "Ofrece o pide ayuda. Un coordinador lee todos los mensajes.")

sent = st.session_state.setdefault("sent_count", 0)

if sent >= MAX_MESSAGES_PER_SESSION:
    st.warning("You have sent the maximum number of messages for now. If a life is in danger, call 112.  \n"
               "Has enviado el máximo de mensajes por ahora. Si hay una vida en peligro, llama al 112.")
else:
    with st.form("message", clear_on_submit=True):
        message = st.text_area("Your message / Tu mensaje", max_chars=MAX_CHARS, height=140,
                               placeholder="e.g. I have a van with 4 seats in Paiporta, free until 18:00")
        name = st.text_input("Name (optional) / Nombre (opcional)", max_chars=60)
        phone = st.text_input("Phone (optional, don't enter a real number during the demo)", max_chars=20)
        st.caption("Your phone number is only shown to the coordinator, and to the other person only after "
                   "a coordinator approves a match.")
        submitted = st.form_submit_button("Send / Enviar", type="primary", use_container_width=True)

    if submitted:
        if not message.strip():
            st.warning("Please write a message. / Escribe un mensaje.")
        else:
            st.session_state["sent_count"] = sent + 1
            with st.spinner("Sending… / Enviando…"):
                try:
                    outcome = process_message(message, name, phone)
                    st.session_state["last_replies"] = outcome["replies"]
                except Exception:  # never crash for the public: the message may not be saved
                    st.session_state["last_replies"] = [
                        ("error", "Sorry, something went wrong and your message may not have been saved. "
                                  "Please try again in a minute. If a life is in danger, call 112."),
                    ]

for style, text in st.session_state.get("last_replies", []):
    {"error": st.error, "warning": st.warning, "info": st.info, "success": st.success}[style](text)
