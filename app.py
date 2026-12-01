"""Puente coordinator dashboard (AGENTS.md, Users and screens). Protected by COORDINATOR_PIN.

UI only: all logic lives in puente/ (store, seed, matcher). The live part refreshes every 5 seconds
so messages from the public form appear without reloading.
"""

import hashlib
import hmac
import html
import json

import folium
import streamlit as st
from streamlit_folium import st_folium

from puente import matcher, seed, store
from puente.config import DEMO_NOW, ROOT
from puente.settings import get_secret, load_api_key
from puente.tools.geocode import distance_km

SEED_RUN = ROOT / "eval" / "results" / "extractor_run3.json"
URGENCY_COLOURS = {"red": "red", "orange": "orange", "green": "green"}
BOARD_COLOURS = {"Needed": "#c62828", "OK": "#f9a825", "Enough": "#2e7d32"}
MAP_CENTRE = [39.445, -0.385]  # Valencia city and l'Horta Sud; Chiva and Utiel are reachable by zooming out
MAP_ZOOM = 12

st.set_page_config(page_title="Puente · Coordinator", page_icon="🌉", layout="wide")
load_api_key()


# --- Access ---

def require_pin() -> None:
    """Simple coordinator PIN, remembered for this browser session."""
    pin = get_secret("COORDINATOR_PIN")
    if not pin:
        st.error("Dashboard locked: COORDINATOR_PIN is not configured.")
        st.stop()
    if st.session_state.get("coordinator"):
        return
    st.title("Puente")
    with st.form("pin"):
        entered = st.text_input("Coordinator PIN", type="password")
        if st.form_submit_button("Open dashboard"):
            if hmac.compare_digest(entered.encode(), pin.encode()):
                st.session_state["coordinator"] = True
                st.rerun()
            st.error("Wrong PIN.")
    st.stop()


# --- Small views ---

def jitter(item_id: int) -> tuple[float, float]:
    """Display-only offset (about 100 m) so pins in the same town do not stack. Stored data is unchanged."""
    digest = hashlib.md5(str(item_id).encode()).digest()
    return (digest[0] - 128) / 128 * 0.001, (digest[1] - 128) / 128 * 0.0013


def phone(number: str | None) -> str:
    """Phone numbers are masked (last 3 digits) unless the coordinator turns on "Show contacts"."""
    if not number:
        return "-"
    if st.session_state.get("show_contacts"):
        return number
    digits = [c for c in number if c.isdigit()]
    return "••• ••• " + "".join(digits[-3:]) if digits else "•••"


def label(what: str, quantity, unit) -> str:
    qty = "" if quantity is None else f" ×{quantity:g}"
    return f"{what.replace('_', ' ')}{qty}{f' {unit}' if unit and quantity is not None else ''}"


def build_map(items: list[dict]) -> folium.Map:
    # scrollWheelZoom off: scrolling the dashboard over the map must not zoom it (use the +/- buttons)
    fmap = folium.Map(location=MAP_CENTRE, zoom_start=MAP_ZOOM, tiles="OpenStreetMap", scrollWheelZoom=False)
    for it in sorted(items, key=lambda i: i["id"]):
        dlat, dlon = jitter(it["id"])
        is_need = it["type"] == "need"
        colour = URGENCY_COLOURS.get(it["urgency"], "gray") if is_need else "blue"
        title = f"{'NEED' if is_need else 'OFFER'}: {label(it['what'], it['quantity'], it['unit'])}"
        flags = ", ".join(json.loads(it["flags"] or "[]")) or "-"
        left = "" if is_need else f"<br><b>Left:</b> {it['capacity_total'] - it['capacity_used']:g}"
        verify = "<br><b>Needs verification</b>" if it["needs_verification"] and not it["verified"] else ""
        popup = (f"<b>{html.escape(title)}</b> ({html.escape(it['message_id'])}, {html.escape(it['urgency'])})"
                 f"<br><i>{html.escape(it['text'] or '')}</i><br><b>Where:</b> {html.escape(it['location_text'] or '')}"
                 f"<br><b>Conditions:</b> {html.escape(it['conditions'] or '-')}<br><b>Flags:</b> {html.escape(flags)}"
                 f"{left}{verify}")
        folium.Marker(
            [it["lat"] + dlat, it["lon"] + dlon],
            tooltip=html.escape(title),
            popup=folium.Popup(popup, max_width=320),
            icon=folium.Icon(color=colour, icon="exclamation-sign" if is_need else "ok-sign"),
        ).add_to(fmap)
    return fmap


def red_alert_card(conn, alert: dict) -> None:
    source = "keyword safety net" if (alert["urgency_reason"] or "").startswith("safety net") else "model"
    with st.container(border=True):
        st.markdown(f"#### 🚨 RED ALERT · {alert['id']} · {alert['timestamp'] or ''}")
        st.text(alert["text"])
        st.markdown(f"**Where:** {html.escape(alert['location_text'] or 'unknown, ask the sender')}  \n"
                    f"**Why red ({source}):** {html.escape(alert['urgency_reason'] or '')}  \n"
                    f"**Contact:** {html.escape(alert['sender_name'] or '-')} · {html.escape(phone(alert['sender_phone']))}")
        if alert["follow_up_question"]:
            st.caption(f"Follow-up asked: {alert['follow_up_question']}")
        for offer in alert["offers"]:
            st.info(f"This message also offers help: **{label(offer['what'], offer['quantity'], offer['unit'])}**"
                    f" ({offer['conditions'] or 'no conditions'}). Never auto-matched: use it directly.")
        if st.button("Handled", key=f"handled_{alert['id']}", type="primary"):
            store.mark_handled(conn, alert["id"])
            st.rerun(scope="fragment")


def needs_board_strip(board: dict[str, dict]) -> None:
    chips = " ".join(
        f"<span style='background:{BOARD_COLOURS[b['level']]};color:white;padding:3px 9px;border-radius:12px;"
        f"margin:2px;display:inline-block;font-size:0.85rem'>{w.replace('_', ' ')}: {b['level']} "
        f"({b['offer_left']:g}/{b['open_need']:g})</span>"
        for w, b in sorted(board.items(), key=lambda kv: (list(BOARD_COLOURS).index(kv[1]["level"]), kv[0])))
    st.markdown(f"**Needs board** (offered / needed) &nbsp; {chips or 'no items yet'}", unsafe_allow_html=True)


def match_queue(conn) -> None:
    st.subheader("Match queue")
    notice = st.session_state.pop("queue_notice", None)  # survives the fragment rerun after a click
    if notice:
        (st.success if notice[0] == "ok" else st.warning)(notice[1])
    pending = store.pending_matches(conn)
    if not pending:
        st.caption("No proposed matches. Press **Run matcher** to propose some.")
    for m in pending:
        km = distance_km((m["need_lat"], m["need_lon"]), (m["offer_lat"], m["offer_lon"]))
        with st.container(border=True):
            st.markdown(
                f"**Need** {m['need_message']}: {label(m['need_what'], m['need_quantity'], m['need_unit'])}"
                f" · {html.escape(m['need_location'] or '')}  \n"
                f"**Offer** {m['offer_message']}: {label(m['offer_what'], m['offer_left'], m['offer_unit'])} left"
                f" · {html.escape(m['offer_location'] or '')}  \n"
                f"_{html.escape(m['reason'] or '')}_ · {km:.1f} km · match {m['quantity']:g}")
            approve, reject = st.columns(2)
            if approve.button("Approve", key=f"approve_{m['id']}", type="primary", use_container_width=True):
                try:
                    qty = store.approve_match(conn, m["id"])
                    st.session_state["queue_notice"] = (
                        "ok", f"Approved {m['need_message']} ← {m['offer_message']}: {qty:g} matched. "
                              f"Contacts are shared below.")
                except ValueError as err:
                    st.session_state["queue_notice"] = ("warn", f"Could not approve: {err}. Run the matcher again.")
                st.rerun(scope="fragment")
            if reject.button("Reject", key=f"reject_{m['id']}", use_container_width=True):
                store.reject_match(conn, m["id"])
                st.rerun(scope="fragment")

    approved = store.approved_matches(conn)
    if approved:
        st.subheader("Approved (contacts shared)")
        for m in approved:
            st.markdown(
                f"✅ {m['need_message']} {label(m['need_what'], m['quantity'], m['need_unit'])} ← {m['offer_message']}"
                f"  \nNeed: {html.escape(m['need_name'] or '-')} · {html.escape(phone(m['need_phone']))}"
                f" · Offer: {html.escape(m['offer_name'] or '-')} · {html.escape(phone(m['offer_phone']))}")


@st.fragment(run_every=5)
def live_panel() -> None:
    """Everything that changes when new messages arrive. Refreshes every 5 seconds."""
    conn = store.connect()
    try:
        counts = store.counters(conn)
        a, b, c = st.columns(3)
        a.metric("New messages", counts["new"])
        b.metric("Red alerts", counts["red"])
        c.metric("Pending matches", counts["pending"])

        for alert in store.red_alerts(conn):
            red_alert_card(conn, alert)

        needs_board_strip(store.needs_board(conn))

        left, right = st.columns([3, 2])
        with left:
            items = store.map_items(conn)
            st.caption(f"{sum(i['type'] == 'need' for i in items)} needs (red / orange / green) · "
                       f"{sum(i['type'] == 'offer' for i in items)} offers (blue). Pins are spread slightly "
                       f"so pins in the same town don't stack.")
            st_folium(build_map(items), key="map", height=560, use_container_width=True, returned_objects=[])
        with right:
            match_queue(conn)
    finally:
        conn.close()


def review_list() -> None:
    conn = store.connect()
    try:
        waiting, unverified = store.review_messages(conn), store.unverified_volunteers(conn)
        with st.expander(f"Review list ({len(waiting)} messages, {len(unverified)} to verify)"):
            for msg in waiting:
                flags = ", ".join(json.loads(msg["flags"] or "[]")) or "-"
                st.markdown(f"**{msg['id']}** · `{msg['status']}` · flags: {flags} · urgency {msg['urgency']}")
                st.text(msg["text"])
                if msg["follow_up_question"]:
                    st.caption(f"Follow-up question: {msg['follow_up_question']}")
                st.divider()
            for item in unverified:
                col_text, col_button = st.columns([4, 1])
                col_text.markdown(f"**{item['message_id']}** · {label(item['what'], item['quantity'], item['unit'])}"
                                  f" · {html.escape(item['conditions'] or '')} · {html.escape(item['location_text'] or '')}")
                if col_button.button("Mark verified", key=f"verify_{item['id']}"):
                    store.mark_verified(conn, item["id"])
                    st.rerun()
    finally:
        conn.close()


# --- Page ---

require_pin()

head, load_col, run_col = st.columns([4, 1, 1])
head.title("Puente")
head.caption(f"Coordinator dashboard · demo clock {DEMO_NOW:%Y-%m-%d %H:%M} · fictional flood drill, Valencia")
head.toggle("Show contacts", key="show_contacts",
            help="Phone numbers are masked to the last 3 digits until you turn this on.")

if load_col.button("Load seed messages", use_container_width=True):
    conn = store.connect()
    try:
        with st.spinner("Loading seed messages…"):
            count = seed.load_run(conn, SEED_RUN)
        st.toast(f"Loaded {count} seed messages (no model calls).")
    finally:
        conn.close()

if run_col.button("Run matcher", use_container_width=True, type="primary"):
    conn = store.connect()
    try:
        with st.spinner("Proposing matches for all open needs…"):
            summary = matcher.run_for_open_needs(conn)
        st.toast(f"{summary['proposals']} proposals for {summary['needs']} open needs "
                 f"({summary['llm_calls']} model calls).")
    finally:
        conn.close()

live_panel()
review_list()
