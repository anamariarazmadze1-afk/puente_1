"""Puente coordinator dashboard (AGENTS.md, Users and screens). Protected by COORDINATOR_PIN.

UI only: all logic lives in puente/ (store, seed, matcher). Layout follows the Figma frames
"Coordinator dashboard - normal / red alert", "Message detail" and "Flags - examples".
The live part refreshes every 5 seconds so messages from the public form appear without reloading.
"""

import hashlib
import hmac
import html
import json
import re
from datetime import datetime, time

import folium
import streamlit as st
from streamlit_folium import st_folium

from puente import matcher, notify, seed, store
from puente.branding import logo_svg
from puente.config import DEMO_NOW, ROOT
from puente.settings import get_secret, load_api_key
from puente.tools.geocode import distance_km

SEED_RUN = ROOT / "eval" / "results" / "extractor_run3.json"
MAP_CENTRE = [39.445, -0.385]  # Valencia city and l'Horta Sud; Chiva and Utiel are reachable by zooming out
MAP_ZOOM = 12
QUEUE_PREVIEW = 3  # matches shown before "Show N more matches"

# Design tokens (Figma variables) used by pins and the few CSS rules below.
RED, ORANGE, ORANGE_PIN, GREEN, BLUE = "#B42318", "#B54708", "#F79009", "#067647", "#1F5FBF"

# Urgency is always icon + word, never colour alone.
URGENCY = {
    "red": ("red", "warning", "Red - risk to life"),
    "orange": ("orange", "error", "Orange - soon"),
    "green": ("green", "schedule", "Green - can wait"),
}
FLAG_BADGES = {
    "injection": ("red", "block", "Injection attempt"),
    "scam": ("red", "gpp_bad", "Possible scam"),
    "money": ("gray", "euro", "Money offer"),
    "unsafe_donation": ("orange", "do_not_disturb_on", "Unsafe donation"),
    "out_of_scope": ("gray", "remove_circle", "Out of scope"),
    "surplus": ("gray", "inventory_2", "Surplus"),
    "duplicate_suspect": ("gray", "content_copy", "Possible duplicate"),
}
BOARD_CHIPS = {"Needed": ("primary", "add_circle"), "OK": ("gray", "check"), "Enough": ("gray", "done_all")}
LANGUAGES = {"es": "Spanish", "ca": "Catalan", "en": "English"}
# Statuses in plain words for the coordinator (AGENTS.md status values stay unchanged in the data).
STATUS_WORDS = {
    "new": "New", "active": "Open", "needs_follow_up": "Waiting for info", "needs_review": "Check manually",
    "declined": "Dismissed", "closed": "Handled", "matched": "Matched",
    "partly_covered": "Partly covered", "covered": "Covered", "full": "Full", "expired": "Expired",
    "proposed": "Proposed", "approved": "Approved", "rejected": "Rejected",
    "confirmed": "Confirmed", "done": "Done", "failed": "Failed",
}

CSS = f"""
<style>
/* Cards: keyed containers get a class st-key-<key>; give them the design's white surface. */
[class*="st-key-card"], [class*="st-key-counter"], [class*="st-key-alertoffer"] {{
  background: #FFFFFF; border-radius: 12px; }}
[class*="st-key-counter"] {{ border: 1px solid #D3D8DF; padding: 10px 14px; }}
/* Counter labels wrap instead of being cut off with "..." on narrower windows (v1.6). */
[class*="st-key-counter"] [data-testid="stMetricLabel"] * {{ white-space: normal !important;
  overflow: visible !important; text-overflow: clip !important; }}
[class*="st-key-counter_red_on"] {{ background: #FEF3F2; border-color: #FDA29B; }}
[class*="st-key-counter_red_on"] [data-testid="stMetricValue"] {{ color: {RED}; }}
/* Red alert banner */
[class*="st-key-alert_"] {{ background: #FEF3F2; border: 2px solid {RED} !important; border-radius: 12px; }}
[class*="st-key-alert_"] [data-testid="stBaseButton-primary"] {{ background: {RED}; border-color: {RED}; }}
/* AI reason, follow-up and quote boxes */
[class*="st-key-reason"] {{ background: #E6F2F1; border-radius: 8px; padding: 8px 12px; }}
[class*="st-key-followup"], [class*="st-key-quote"], [class*="st-key-contact"] {{
  background: #EEF1F4; border-radius: 8px; padding: 8px 12px; }}
[class*="st-key-quote"] {{ border-left: 3px solid #8B95A1; }}
/* Header pieces */
.puente-brand {{ display: flex; align-items: center; gap: 12px; }}
.puente-logo {{ width: 44px; height: 44px; border-radius: 10px; background: #0B6E69;
  display: flex; align-items: center; justify-content: center; }}
.puente-brand b {{ font-size: 30px; line-height: 1; }}
.puente-brand small {{ color: #4A5563; font-size: 15px; }}
.puente-clock {{ display: inline-flex; align-items: center; gap: 10px; background: #FFFFFF;
  border: 1px solid #D3D8DF; border-radius: 999px; padding: 8px 16px; color: #4A5563; }}
.puente-clock b {{ color: #16202C; font-size: 20px; }}
.puente-label {{ font-size: 12px; font-weight: 700; letter-spacing: 0.06em; color: #4A5563; }}
.puente-matched {{ display: flex; align-items: center; gap: 8px; color: #5F6B78; font-size: 13px; }}
.puente-matched::before, .puente-matched::after {{ content: ""; flex: 1; height: 1px; background: #D3D8DF; }}
</style>
"""

LOGO_SVG = logo_svg()  # shared with the public pages (puente/branding.py)

st.set_page_config(page_title="Puente | Coordinator", page_icon="🌉", layout="wide")
load_api_key()
store.init_db()  # first start (e.g. after a Streamlit Cloud restart): create the tables
st.markdown(CSS, unsafe_allow_html=True)


# --- Small helpers ---

def md(text: str | None) -> str:
    """Escape untrusted text for st.markdown (no links, images, HTML or badges from messages)."""
    safe = (text or "").replace("<", "&lt;").replace(">", "&gt;")  # no raw HTML; apostrophes stay readable
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|~:])", r"\\\1", safe)


def badge(color: str, icon: str, text: str) -> str:
    return f":{color}-badge[:material/{icon}: {text}]"


def urgency_badge(urgency: str | None) -> str:
    color, icon, text = URGENCY.get(urgency or "", ("gray", "help", "Unknown urgency"))
    return badge(color, icon, text)


def item_name(what: str) -> str:
    return what.replace("_", " ").replace("volunteer ", "volunteer: ").capitalize()


SINGULAR = {"people": "person", "children": "child"}


def unit_word(quantity, unit: str | None) -> str:
    """'units' -> 'unit' when the quantity is 1 (v1.6 copy fix); other quantities keep the plural."""
    unit = unit or "units"
    if quantity != 1:
        return unit
    if unit in SINGULAR:
        return SINGULAR[unit]
    return unit[:-1] if unit.endswith("s") and len(unit) > 3 else unit


def label(what: str, quantity, unit) -> str:
    if quantity is None and what.startswith("volunteer"):  # always show a count for volunteers
        quantity, unit = 1, unit or "people"
    qty = "" if quantity is None else f" ×{quantity:g}"
    return f"{item_name(what)}{qty}{f' {unit_word(quantity, unit)}' if unit and quantity is not None else ''}"


def hhmm(timestamp: str | None) -> str:
    try:
        return datetime.fromisoformat(timestamp).strftime("%H:%M")
    except (TypeError, ValueError):
        return "--:--"


def minutes_ago(timestamp: str | None) -> str:
    try:
        minutes = int((DEMO_NOW - datetime.fromisoformat(timestamp)).total_seconds() // 60)
    except (TypeError, ValueError):
        return ""
    return "just now" if minutes <= 0 else f"{minutes} min ago"


def short_name(name: str | None) -> str:
    """'Javier Moreno' -> 'Javier M.' (names are coordinator-only, phones stay masked)."""
    parts = (name or "").split()
    if not parts:
        return "Anonymous"
    return parts[0] if len(parts) == 1 else f"{parts[0]} {parts[1][0]}."


def phone(number: str | None) -> str:
    """Phone numbers are masked (last 3 digits) unless the coordinator turns on "Show contacts"."""
    if not number:
        return "-"
    if st.session_state.get("show_contacts"):
        return number
    digits = [c for c in number if c.isdigit()]
    return "••• ••• " + "".join(digits[-3:]) if digits else "•••"


def status_word(status: str | None) -> str:
    return STATUS_WORDS.get(status or "", (status or "").replace("_", " ").capitalize())


def waiting_for_location(msg: dict, has_items: bool = True) -> bool:
    """A message with items but no coordinates stays in Waiting for info until a location is added."""
    return msg.get("lat") is None and has_items and msg.get("status") not in ("declined", "closed")


def location_form(conn, message_id: str, key: str, fragment: bool) -> None:
    """"Add location" field + Save: geocodes what the coordinator types (cache first) and stores it."""
    left, right = st.columns([2.4, 1], vertical_alignment="bottom")
    text = left.text_input("Add location", key=f"loc_{key}_{message_id}",
                           placeholder="Street and town, e.g. calle Colón, Valencia")
    if right.button("Save", key=f"loc_save_{key}_{message_id}", icon=":material/add_location:",
                    width="stretch"):
        if not text.strip():
            st.error("Type a street and town first.")
            return
        with st.spinner("Looking up the place…"):
            place = seed.add_location(conn, message_id, text)
        if place is None:
            st.error("Couldn't find that place, try a street and town.")
            return
        st.session_state["queue_notice"] = ("ok", f"Location saved for {message_id}: {place['display_name'][:80]}. "
                                                  "Its needs can be matched now.")
        if fragment:
            st.rerun(scope="fragment")
        st.rerun()


def open_message(message_id: str) -> None:
    st.session_state["open_message"] = message_id


# --- Access ---

def require_pin() -> None:
    """Simple coordinator PIN, remembered for this browser session."""
    pin = get_secret("COORDINATOR_PIN")
    if not pin:
        st.error("Dashboard locked: COORDINATOR_PIN is not configured.")
        st.stop()
    if st.session_state.get("coordinator"):
        return
    _, middle, _ = st.columns([1, 1.2, 1])
    with middle, st.container(border=True, key="card_pin"):
        st.markdown(f'<div class="puente-brand"><div class="puente-logo">{LOGO_SVG}</div>'
                    '<div><b>Puente</b><br><small>Coordinator dashboard</small></div></div>', unsafe_allow_html=True)
        with st.form("pin", border=False):
            entered = st.text_input("Coordinator PIN", type="password")
            if st.form_submit_button("Open dashboard", type="primary", width="stretch"):
                if hmac.compare_digest(entered.encode(), pin.encode()):
                    st.session_state["coordinator"] = True
                    st.rerun()
                st.error("Wrong PIN.")
    st.stop()


# --- Map ---

def jitter(key: str) -> tuple[float, float]:
    """Display-only offset (about 100 m) so pins in the same town do not stack. Stored data is unchanged."""
    digest = hashlib.md5(key.encode()).digest()
    return (digest[0] - 128) / 128 * 0.001, (digest[1] - 128) / 128 * 0.0013


def marker_html(colour: str, glyph: str, round_marker: bool) -> str:
    """A small unlabelled pin (v1.6): round for needs, square for offers. The label is in the hover tooltip."""
    radius = "999px" if round_marker else "5px"
    return (f'<div style="width:22px;height:22px;border-radius:{radius};background:{colour};color:#fff;'
            f'border:2px solid #fff;box-shadow:0 1px 3px rgba(13,26,38,.35);display:flex;align-items:center;'
            f'justify-content:center;font:700 12px sans-serif;transform:translate(-11px,-11px)">{glyph}</div>')


def pin_html(colour: str, border: str, glyph: str, text: str, round_marker: bool, bold: bool = False) -> str:
    """A labelled pin like the design, kept for red alerts so they stay readable at a glance."""
    radius = "999px" if round_marker else "5px"
    weight = 700 if bold else 600
    return (f'<div style="display:inline-flex;align-items:center;gap:5px;background:#fff;border:2px solid {border};'
            f'border-radius:999px;padding:2px 9px 2px 2px;box-shadow:0 2px 3px rgba(13,26,38,.18);white-space:nowrap;'
            f'font:{weight} 12px \'Source Sans 3\',\'Source Sans Pro\',sans-serif;color:#16202C;'
            f'transform:translate(-13px,-13px)"><span style="width:20px;height:20px;border-radius:{radius};'
            f'background:{colour};color:#fff;display:inline-flex;align-items:center;justify-content:center;'
            f'font-size:12px;font-weight:700">{glyph}</span>{html.escape(text)}</div>')


LINE_STYLE = {  # dashed = proposed, solid = approved or confirmed, green = done
    "proposed": (BLUE, "6 8", 2), "approved": (BLUE, None, 4), "confirmed": (BLUE, None, 4), "done": (GREEN, None, 4),
}


def draw_lines(fmap: folium.Map, lines: list[dict]) -> None:
    """A line from each need to its offer. Clicking it shows "need -> offer, distance, status"."""
    for m in lines:
        if None in (m["need_lat"], m["need_lon"], m["offer_lat"], m["offer_lon"]):
            continue
        colour, dash, weight = LINE_STYLE[m["status"]]
        nlat, nlon = jitter(f"item{m['need_item_id']}")
        olat, olon = jitter(f"item{m['offer_item_id']}")
        km = distance_km((m["need_lat"], m["need_lon"]), (m["offer_lat"], m["offer_lon"]))
        text = (f"Match: {m['need_message']} {item_name(m['need_what'])} -> {m['offer_message']} "
                f"{item_name(m['offer_what'])}, {km:.1f} km, {status_word(m['status'])}")
        folium.PolyLine([[m["need_lat"] + nlat, m["need_lon"] + nlon], [m["offer_lat"] + olat, m["offer_lon"] + olon]],
                        color=colour, weight=weight, dash_array=dash, opacity=0.85, tooltip=text).add_to(fmap)


def visible_lines(lines: list[dict]) -> list[dict]:
    """Approved, confirmed and done lines always; proposed lines only for the need the coordinator selected
    in the queue ("Show options on map") or for the needs of the message open in the detail panel."""
    need_id, message_id = st.session_state.get("map_need"), st.session_state.get("open_message")
    return [m for m in lines if m["status"] != "proposed"
            or (need_id is not None and m["need_item_id"] == need_id)
            or (message_id is not None and m["need_message"] == message_id)]


def build_map(items: list[dict], alerts: list[dict], focus: tuple[float, float] | None,
              lines: list[dict] | None = None) -> folium.Map:
    # scrollWheelZoom off: scrolling the dashboard over the map must not zoom it (use the +/- buttons)
    fmap = folium.Map(location=list(focus) if focus else MAP_CENTRE, zoom_start=15 if focus else MAP_ZOOM,
                      tiles="OpenStreetMap", scrollWheelZoom=False)
    # Muted base map like the design (CartoDB Positron now needs an API key, so OSM tiles are softened instead).
    fmap.get_root().header.add_child(folium.Element(
        "<style>.leaflet-tile-pane{filter:grayscale(0.85) brightness(1.06) contrast(0.9);}</style>"))
    draw_lines(fmap, lines or [])  # under the pins
    red_ids = {a["id"] for a in alerts}
    for it in sorted(items, key=lambda i: i["id"]):
        if it["message_id"] in red_ids:
            continue  # a red message gets one red pin below, with its offer inside the alert
        dlat, dlon = jitter(f"item{it['id']}")
        is_need = it["type"] == "need"
        text = f"{it['message_id']} {item_name(it['what'])}"  # short labels: many pins share a town centre
        if is_need:
            urgency = it["urgency"]
            colour, border, glyph = {"orange": (ORANGE_PIN, ORANGE, "!"), "green": (GREEN, GREEN, "✓")}.get(
                urgency, (ORANGE_PIN, ORANGE, "!"))
        else:
            unverified = it["needs_verification"] and not it["verified"]
            colour, border, glyph = BLUE, BLUE, "+"
            text += " (unverified)" if unverified else ""
        folium.Marker([it["lat"] + dlat, it["lon"] + dlon], tooltip=text,
                      icon=folium.DivIcon(html=marker_html(colour, glyph, is_need), icon_size=(1, 1))
                      ).add_to(fmap)
    for alert in alerts:
        if alert["lat"] is None:
            continue
        dlat, dlon = jitter(alert["id"])
        text = f"{alert['id']} RED ALERT" + (" + offer" if alert["offers"] else "")
        folium.Marker([alert["lat"] + dlat, alert["lon"] + dlon], tooltip=text, z_index_offset=1000,
                      icon=folium.DivIcon(html=pin_html(RED, RED, "⚠", text, True, bold=True), icon_size=(1, 1))
                      ).add_to(fmap)
    return fmap


# --- Header, alerts, needs board ---

def header(counts: dict) -> None:
    brand, clock, c_new, c_red, c_pending = st.columns([2.2, 1.5, 1.1, 1.1, 1.1], vertical_alignment="center")
    brand.markdown(f'<div class="puente-brand"><div class="puente-logo">{LOGO_SVG}</div><div><b>Puente</b><br>'
                   '<small>Crisis help matcher | Valencia flood drill</small></div></div>', unsafe_allow_html=True)
    clock.markdown(f'<span class="puente-clock">🕙 Demo clock <b>{DEMO_NOW:%b} {DEMO_NOW.day}, '
                   f'{DEMO_NOW:%H:%M}</b></span>', unsafe_allow_html=True)
    with c_new, st.container(key="counter_new"):
        st.metric(":material/inbox: Open messages", counts["new"])
    with c_red, st.container(key="counter_red_on" if counts["red"] else "counter_red"):
        st.metric(":material/warning: Red alerts", counts["red"])
    with c_pending, st.container(key="counter_pending"):
        st.metric(":material/link: Needs waiting", counts["needs_waiting"])


def red_alerts_block(conn, alerts: list[dict]) -> None:
    """Newest alert in full, older ones as one-line rows that expand on click; the count is shown once."""
    if not alerts:
        return
    st.markdown(badge("red", "notifications", f"{len(alerts)} open red alert{'s' if len(alerts) != 1 else ''}")
                + " :gray[Newest first. Each stays until a coordinator clicks Handled.]")
    red_alert(conn, alerts[0])
    for alert in alerts[1:]:
        text = " ".join((alert["text"] or "").split())
        short = text[:70] + ("…" if len(text) > 70 else "")
        with st.expander(f"RED ALERT {alert['id']} | {hhmm(alert['timestamp'])} | {short}",
                         icon=":material/warning:"):
            red_alert(conn, alert)


def red_alert(conn, alert: dict) -> None:
    reason = alert["urgency_reason"] or ""
    keyword = re.match(r"safety net: keyword '(.+)'", reason)
    with st.container(border=True, key=f"alert_{alert['id']}"):
        left, right = st.columns([2.3, 1], gap="large")
        with left:
            st.markdown(f":red[**:material/warning: RED ALERT - possible risk to life**]")
            st.caption(f"Received {hhmm(alert['timestamp'])} ({minutes_ago(alert['timestamp'])}) | {alert['id']} | "
                       f"Sender was told to call 112")
            st.markdown(f"#### “{md(alert['text'])}”")
            source = (badge("red", "key", f"Keyword detected: {md(keyword.group(1))}") if keyword
                      else badge("red", "smart_toy", "AI urgency: red"))
            where = badge("gray", "location_on", md(alert["location_text"] or "Location unknown, ask the sender"))
            contact = badge("gray", "lock", f"Coordinator only: {md(alert['sender_name'] or '-')}, {md(phone(alert['sender_phone']))}")
            st.markdown(f"{where} {source} {contact}")
            if not keyword:
                st.caption(f"Why red: {reason}")
            if alert["follow_up_question"]:
                st.caption(f"Follow-up asked (after the 112 reply): {alert['follow_up_question']}")
            # Flex row: buttons keep their full label and wrap on narrow screens (v1.6 polish)
            row = st.container(horizontal=True, vertical_alignment="center", gap="small")
            handled = details = on_map = note = row
            if handled.button("Handled", key=f"handled_{alert['id']}", type="primary", icon=":material/check:"):
                store.mark_handled(conn, alert["id"])
                st.rerun(scope="fragment")
            if details.button("Open details", key=f"details_{alert['id']}"):
                open_message(alert["id"])
                st.rerun(scope="fragment")
            if on_map.button("Show on map", key=f"onmap_{alert['id']}", type="tertiary", icon=":material/map:",
                             disabled=alert["lat"] is None):
                st.session_state["map_focus"] = (alert["lat"], alert["lon"])
                st.rerun(scope="fragment")
            note.caption("Stays pinned until a coordinator clicks Handled.")
        with right:
            for offer in alert["offers"]:
                with st.container(border=True, key=f"alertoffer_{offer['id']}"):
                    st.markdown(f"{badge('blue', 'add_box', 'Offer')} This message also offers help")
                    st.markdown(f"**{label(offer['what'], offer['quantity'], offer['unit'])}**"
                                f"{', ' + md(offer['conditions']) if offer['conditions'] else ''}")
                    st.caption("Never auto-matched. Use it directly for the rescue.")


def needs_board(board: dict[str, dict]) -> None:
    order = {"Needed": 0, "OK": 1, "Enough": 2}
    chips = []
    shown = {w: b for w, b in board.items() if w != "other"}  # "Other" is not a stock item: hidden (v1.6)
    for what, b in sorted(shown.items(), key=lambda kv: (order[kv[1]["level"]], kv[0])):
        color, icon = BOARD_CHIPS[b["level"]]
        chips.append(f":{color}-badge[:material/{icon}: **{item_name(what)}** {b['level']}]")
    with st.container(border=True, key="card_board"):
        title, strip = st.columns([1, 7], vertical_alignment="center")
        title.markdown(f"**Needs board**  \n:gray[Updated {DEMO_NOW:%H:%M}]")
        strip.markdown(" ".join(chips) or ":gray[No items yet. Load seed messages to start.]")


# --- Right column: match queue or message detail ---

URGENCY_ORDER = {"red": 0, "orange": 1, "green": 2}


def duplicate_badge(conn, message_id: str) -> str:
    """"Possible duplicate of m019" when the message repeats an earlier one, else ""."""
    original = store.find_duplicate(conn, message_id)
    return badge("gray", "content_copy", f"Possible duplicate of {original}") if original else ""


def offer_counts(pending: list[dict]) -> dict[int, int]:
    counts: dict[int, int] = {}
    for m in pending:
        counts[m["offer_item_id"]] = counts.get(m["offer_item_id"], 0) + 1
    return counts


def approve_reject(conn, m: dict, key: str) -> None:
    approve, reject = st.columns(2)
    if approve.button("Approve", key=f"approve_{key}_{m['id']}", type="primary", icon=":material/check:",
                      width="stretch"):
        try:
            qty = store.approve_match(conn, m["id"])
            st.session_state["queue_notice"] = (
                "ok", f"Approved {m['need_message']} with {m['offer_message']}: {qty:g} {unit_word(qty, m['need_unit'])} "
                      f"matched. Follow it up in the Active matches tab.")
        except ValueError as err:
            st.session_state["queue_notice"] = ("warn", f"Could not approve: {err}. Find matches again.")
        st.rerun()  # full rerun: the Active matches tab below the live panel must update too
    if reject.button("Reject", key=f"reject_{key}_{m['id']}", icon=":material/close:", width="stretch"):
        store.reject_match(conn, m["id"])
        st.rerun(scope="fragment")


def option_block(conn, m: dict, rank: int, counts: dict[int, int], key: str) -> None:
    """One ranked offer for a need: who, how far, the AI reason in full, Approve / Reject."""
    km = distance_km((m["need_lat"], m["need_lon"]), (m["offer_lat"], m["offer_lon"]))
    st.markdown(f"<span class='puente-label'>OPTION {rank}</span> &nbsp;{badge('blue', 'add_box', 'Offer')} "
                f"{badge('gray', 'near_me', f'{km:.1f} km')}", unsafe_allow_html=True)
    st.markdown(f"“{md(m['offer_text'])}”")
    st.caption(f"{short_name(m['offer_sender'])}, {m['offer_location'] or ''} | {hhmm(m['offer_timestamp'])} | "
               f"{m['offer_message']} | {label(m['offer_what'], m['offer_left'], m['offer_unit'])} left")
    others = counts.get(m["offer_item_id"], 1) - 1
    if others > 0:
        st.markdown(badge("orange", "call_split", f"Also proposed for {others} other need{'s' if others != 1 else ''}"))
    with st.container(key=f"reason_{key}_{m['id']}"):
        st.markdown(f":primary[**:material/auto_awesome: AI reason**]  \n{md(m['reason'])}")
    needed = m["need_quantity"] if m["need_quantity"] is not None else 1
    unit = m["need_unit"] or ("people" if m["need_what"].startswith("volunteer") else None)
    st.caption(f"If you approve, this covers {m['quantity']:g} of the {needed:g} {unit_word(needed, unit)} needed.")
    approve_reject(conn, m, key)


def need_card(conn, group: list[dict], index: int, total: int, counts: dict[int, int],
              same_as: int | None = None) -> None:
    """One card per need, with its options ranked 1 to 3. same_as: the earlier need from the same message."""
    need = group[0]
    with st.container(border=True, key=f"card_need_{need['need_item_id']}"):
        top_l, top_r = st.columns([1.4, 1], vertical_alignment="center")
        top_l.caption(f"Need {index} of {total} | waiting since {hhmm(need['need_timestamp'])}")
        top_r.markdown(badge("gray", "format_list_numbered", f"{len(group)} option{'s' if len(group) != 1 else ''}"))
        if same_as:
            st.markdown(badge("violet", "call_merge", f"Same message as need {same_as}"))
        selected = st.session_state.get("map_need") == need["need_item_id"]
        if st.button("Hide options on map" if selected else "Show options on map", type="tertiary",
                     icon=":material/timeline:", key=f"needmap_{need['need_item_id']}"):
            if selected:
                st.session_state.pop("map_need", None)
            else:
                st.session_state["map_need"] = need["need_item_id"]
            st.rerun(scope="fragment")
        st.markdown(f"<span class='puente-label'>NEED</span> &nbsp;{urgency_badge(need['need_urgency'])} "
                    f"{duplicate_badge(conn, need['need_message'])}", unsafe_allow_html=True)
        st.markdown(f"**“{md(need['need_text'])}”**")
        st.caption(f"{label(need['need_what'], need['need_quantity'], need['need_unit'])} | "
                   f"{need['need_location'] or ''} | {hhmm(need['need_timestamp'])} | {need['need_message']}")
        for rank, m in enumerate(group, start=1):
            st.markdown("<div class='puente-matched'>option</div>", unsafe_allow_html=True)
            option_block(conn, m, rank, counts, key="q")


def group_by_need(pending: list[dict]) -> list[list[dict]]:
    """Group proposals by need: orange before green (red is never matched), then longest waiting first.

    Within a need, options keep the matcher's ranking (saved in rank order).
    """
    groups: dict[int, list[dict]] = {}
    for m in pending:
        groups.setdefault(m["need_item_id"], []).append(m)
    for options in groups.values():
        options.sort(key=lambda m: m["id"])
    return sorted(groups.values(), key=lambda g: (URGENCY_ORDER.get(g[0]["need_urgency"], 3),
                                                  g[0]["need_timestamp"] or "", g[0]["need_item_id"]))


def match_queue(conn) -> None:
    pending = store.pending_matches(conn)
    groups = group_by_need(pending)
    st.markdown(f"### Match queue &nbsp;:primary-badge[{len(groups)} need{'s' if len(groups) != 1 else ''} waiting]")
    st.caption("AI proposes, you decide. Nothing is sent until you approve. Most urgent and longest waiting first.")
    notice = st.session_state.pop("queue_notice", None)  # survives the fragment rerun after a click
    if notice:
        (st.success if notice[0] == "ok" else st.warning)(notice[1])
    if not groups:
        st.info("No proposed matches. Press **Run matcher** to propose some.", icon=":material/link_off:")
    counts = offer_counts(pending)
    show_all = st.session_state.get("show_all_matches", False)
    shown = groups if show_all else groups[:QUEUE_PREVIEW]
    first_need_of: dict[str, int] = {}  # message id -> number of its first need in the queue
    for index, group in enumerate(groups, start=1):
        first_need_of.setdefault(group[0]["need_message"], index)
    for index, group in enumerate(shown, start=1):
        first = first_need_of[group[0]["need_message"]]
        need_card(conn, group, index, len(groups), counts, same_as=first if first != index else None)
    hidden = len(groups) - len(shown)
    if hidden and st.button(f"Show {hidden} more need{'s' if hidden != 1 else ''}", type="tertiary",
                            width="stretch"):
        st.session_state["show_all_matches"] = True
        st.rerun(scope="fragment")


def detail_row(name: str, value: str) -> None:
    left, right = st.columns([1, 2.2])
    left.caption(name)
    right.markdown(value)


def need_matching(conn, msg: dict, it: dict, pending: list[dict], counts: dict[int, int]) -> None:
    """Matching for one need in the detail panel: its own options, or a clear empty state."""
    st.markdown(f"**Need: {md(label(it['what'], it['quantity'], it['unit']))}**")
    if msg["lat"] is None:
        st.info("Location unknown. Add it above (from the follow-up answer), then find matches.",
                icon=":material/location_off:")
        return
    if it["status"] == "covered":
        st.success("This need is covered by approved matches.", icon=":material/task_alt:")
        return
    if msg["status"] in ("needs_review", "declined"):
        st.info("Mark this message reviewed before matching.", icon=":material/rate_review:")
        return
    options = [m for m in pending if m["need_item_id"] == it["id"]]
    result = st.session_state.get(f"find_result_{it['id']}")
    if st.button("Find matches again" if options else "Find matches", key=f"find_need_{it['id']}",
                 type="secondary" if options else "primary", icon=":material/search:", width="stretch",
                 help="Runs the matcher for this need only (one small model call)."):
        with st.spinner("Looking for offers for this need…"):
            st.session_state[f"find_result_{it['id']}"] = matcher.run_for_need(conn, it["id"])
        st.rerun(scope="fragment")
    for rank, m in enumerate(options, start=1):
        option_block(conn, m, rank, counts, key="d")
    if not options and result:
        if result["status"] == "no_candidates":
            st.info("No offer within 10 km.", icon=":material/location_searching:")
        elif result["status"] == "failed":
            st.warning("The matcher could not answer. Try again in a minute.", icon=":material/error:")
        else:
            st.info(f"No offer fits. {result['summary']}", icon=":material/link_off:")


def offer_matching(conn, it: dict, pending: list[dict], counts: dict[int, int]) -> None:
    """Matching for one offer in the detail panel: the needs it is proposed for, or could fill."""
    st.markdown(f"**Offer: {md(label(it['what'], it['quantity'], it['unit']))}**")
    options = matcher.offer_options(conn, it["id"])
    blocked = options["blocked"]
    if blocked == "unverified":
        st.warning("Verify this volunteer before matching.", icon=":material/shield:")
        if st.button("Mark verified", key=f"detail_verify_{it['id']}", type="primary",
                     icon=":material/verified_user:", width="stretch"):
            store.mark_verified(conn, it["id"])
            st.rerun(scope="fragment")
        return
    messages = {"red": "Offer from a red message. It is never matched automatically; use it from the alert.",
                "no_location": "Location unknown. Ask the follow-up question before matching.",
                "full": "This offer is used up.", "not_open": "This offer cannot be matched now."}
    if blocked:
        st.info(messages[blocked], icon=":material/info:")
        return
    proposed = [m for m in pending if m["offer_item_id"] == it["id"]]
    if proposed:
        st.caption(f"Proposed for {len(proposed)} need{'s' if len(proposed) != 1 else ''}. Pick the best use.")
    for m in proposed:
        with st.container(border=True, key=f"card_offerfor_{m['id']}"):
            st.markdown(f"{urgency_badge(m['need_urgency'])} **“{md(m['need_text'])}”**")
            st.caption(f"{label(m['need_what'], m['need_quantity'], m['need_unit'])} | {m['need_location'] or ''} | "
                       f"{m['need_message']}")
            with st.container(key=f"reason_o_{m['id']}"):
                st.markdown(f":primary[**:material/auto_awesome: AI reason**]  \n{md(m['reason'])}")
            approve_reject(conn, m, key="o")
    proposed_needs = {m["need_item_id"] for m in proposed}
    could = [n for n in options["needs"] if n["id"] not in proposed_needs]
    if could:
        st.caption("Could also fill these open needs (within 10 km, not proposed yet):")
    for need in could[:5]:
        left, right = st.columns([2.2, 1], vertical_alignment="center")
        left.markdown(f"{urgency_badge(need['urgency'])} {md(label(need['what'], need['quantity'], need['unit']))}  \n"
                      f":gray[{md(need['location_text'] or '')} | {need['distance_km']:g} km | {need['message_id']}]")
        if right.button("Find matches", key=f"find_for_{it['id']}_{need['id']}", icon=":material/search:",
                        help="Runs the matcher for that need (one small model call)."):
            with st.spinner("Looking for offers for that need…"):
                matcher.run_for_need(conn, need["id"])
            st.rerun(scope="fragment")
    if not proposed and not could:
        st.info("No open need within 10 km.", icon=":material/location_searching:")


def message_detail(conn, message_id: str) -> None:
    if st.button("Back to match queue", icon=":material/arrow_back:", type="tertiary"):
        st.session_state.pop("open_message", None)
        st.rerun(scope="fragment")
    msg = store.message_detail(conn, message_id)
    if msg is None:
        st.warning("This message no longer exists (the seed messages may have been reloaded).")
        return
    items = msg["items"]
    with st.container(border=True, key="card_detail"):
        st.markdown(f"### Message {msg['id']}")
        kinds = sorted({i["type"] for i in items})
        type_badges = " ".join(badge("blue", "add_box", "Offer") if k == "offer" else badge("gray", "person", "Need")
                               for k in kinds)
        st.markdown(f"{urgency_badge(msg['urgency'])} {type_badges} {duplicate_badge(conn, msg['id'])}")
        source = "via public form" if msg["id"].startswith("w") else "seed message"
        st.caption(f"Received {hhmm(msg['timestamp'])} | {LANGUAGES.get(msg['language'] or '', msg['language'] or '?')} | "
                   f"{source} | {status_word(msg['status'])}")
        st.markdown("<span class='puente-label'>ORIGINAL MESSAGE</span>", unsafe_allow_html=True)
        with st.container(key="quote_detail"):
            st.markdown(f"“{md(msg['text'])}”")
        st.markdown("<span class='puente-label'>EXTRACTED CARD (AI)</span>", unsafe_allow_html=True)
        if not items:
            detail_row("Items", ":gray[None extracted]")
        for it in items:
            verify = ""
            if it["needs_verification"]:
                verify = " " + (badge("green", "verified_user", "Verified") if it["verified"]
                                else badge("gray", "shield", "Needs verification"))
            detail_row("Type", f"{'Offer' if it['type'] == 'offer' else 'Need'}, {it['category'].capitalize()}{verify}")
            conditions = f"  \n{md(it['conditions'])}" if it["conditions"] else ""
            detail_row("Item", f"**{md(label(it['what'], it['quantity'], it['unit']))}**{conditions}")
        located = "on the map" if msg["lat"] is not None else "not located yet"
        detail_row("Location", f"**{md(msg['location_text'] or 'Unknown')}**  \n:gray[{located}]")
        detail_row("Urgency", f"{urgency_badge(msg['urgency'])}  \n:gray[Reason: {md(msg['urgency_reason'])}]")
        flag_badges = [duplicate_badge(conn, msg["id"]) if f == "duplicate_suspect"
                       else badge(*FLAG_BADGES.get(f, ("gray", "flag", f))) for f in msg["flags"]]
        detail_row("Flags", " ".join(b for b in flag_badges if b) or "None")
        detail_row("Follow-up", f"**{md(msg['follow_up_question'])}**  \n:gray[Suggested question to ask the sender]"
                   if msg["follow_up_question"] else "None")
        st.markdown("<span class='puente-label'>CONTACT</span>", unsafe_allow_html=True)
        with st.container(key="contact_detail"):
            st.markdown(f":material/lock: **{md(msg['sender_name'] or 'No name given')}**  \n{md(phone(msg['sender_phone']))}")
        st.caption("Visible only to coordinators. Not shared with volunteers until you approve a match.")
        if waiting_for_location(msg, bool(items)):
            st.markdown("<span class='puente-label'>WAITING FOR INFO</span>", unsafe_allow_html=True)
            location_form(conn, msg["id"], key="detail", fragment=True)
        elif msg["status"] in ("needs_review", "needs_follow_up") and st.button(
                "Mark reviewed", icon=":material/check:", width="stretch", key="detail_reviewed"):
            store.set_message_status(conn, msg["id"], "reviewed")
            st.rerun(scope="fragment")

        st.markdown("<span class='puente-label'>MATCHING FOR THIS MESSAGE</span>", unsafe_allow_html=True)
        if msg["urgency"] == "red":
            st.info("Red messages are never matched automatically. Handle it from the red alert; any offer in it "
                    "is shown there.", icon=":material/warning:")
        elif not items:
            st.info("Nothing to match: no offer or need was extracted.", icon=":material/info:")
        else:
            pending = store.pending_matches(conn)
            counts = offer_counts(pending)
            for it in items:
                if it["type"] == "need":
                    need_matching(conn, msg, it, pending, counts)
                else:
                    offer_matching(conn, it, pending, counts)

        with st.expander("Edit extraction (read-only in this version)", icon=":material/edit:"):
            for it in items:
                st.text_input("Item", label(it["what"], it["quantity"], it["unit"]), disabled=True, key=f"ro_item_{it['id']}")
                st.text_input("Conditions", it["conditions"] or "", disabled=True, key=f"ro_cond_{it['id']}")
            st.text_input("Location", msg["location_text"] or "", disabled=True, key="ro_location")
            st.caption("Editing is not available yet. Ask the sender and re-send if the extraction is wrong.")


# --- Live panel (refreshes every 5 seconds) ---

@st.fragment(run_every=5)
def live_panel() -> None:
    conn = store.connect()
    try:
        header(store.counters(conn))
        alerts = store.red_alerts(conn)
        red_alerts_block(conn, alerts)
        run_summary_box()  # under the red alerts, which always come first
        needs_board(store.needs_board(conn))

        left, right = st.columns([2, 1], gap="large")
        with left, st.container(border=True, key="card_map"):
            title, legend = st.columns([1, 3], vertical_alignment="center")
            title.markdown("### Map")
            legend.markdown(" ".join([badge("red", "warning", "Red need"), badge("orange", "error", "Orange need"),
                                      badge("green", "schedule", "Green need"), badge("blue", "add_box", "Offer")]))
            focus = st.session_state.get("map_focus")
            clicked = st_folium(build_map(store.map_items(conn), alerts, focus, visible_lines(store.match_lines(conn))),
                                key="map", height=560,
                                use_container_width=True, returned_objects=["last_object_clicked_tooltip"])
            st.caption("Hover a pin for its label, click it to open the message. Needs are round, offers are square; "
                       "red alerts keep their label. Pins in the same town are spread slightly so they don't stack. "
                       "Lines show approved and confirmed matches (solid) and done ones (green). Proposed options "
                       "(dashed) appear for the need you pick with \"Show options on map\" or open in the detail panel. "
                       "Click a line for details.")
            if st.session_state.get("line_info"):  # the last clicked line (a popup would vanish on the rerun)
                st.info(md(st.session_state["line_info"]), icon=":material/timeline:")
            if (focus or st.session_state.get("map_need") is not None) and st.button(
                    "Reset map view", type="tertiary", icon=":material/zoom_out_map:"):
                st.session_state.pop("map_focus", None)
                st.session_state.pop("map_need", None)
                st.rerun(scope="fragment")
        tooltip = (clicked or {}).get("last_object_clicked_tooltip")
        if tooltip and tooltip != st.session_state.get("last_click"):  # a new click, not the remembered one
            st.session_state["last_click"] = tooltip
            if tooltip.startswith("Match:"):  # a line: show its details under the map
                st.session_state["line_info"] = tooltip
                st.rerun(scope="fragment")
            open_message(tooltip.split()[0])
        with right:
            if st.session_state.get("open_message"):
                message_detail(conn, st.session_state["open_message"])
            else:
                match_queue(conn)
    finally:
        conn.close()


# --- Tabs: review list, all messages, approved matches ---

def review_card(conn, msg: dict, badges: list[str], note_title: str, note: str, action: tuple | None,
                ask_location: bool = False) -> None:
    with st.container(border=True, key=f"card_review_{msg['id']}"):
        col_badges, col_text, col_note, col_actions = st.columns([1.3, 2.6, 2.6, 1.7], vertical_alignment="center")
        col_badges.markdown("  \n".join(badges))
        col_text.markdown(f"**“{md(msg['text'])}”**")
        col_text.caption(f"{hhmm(msg['timestamp'])} | {msg.get('location_text') or 'No location'} | {msg['id']}")
        with col_note, st.container(key=f"followup_{msg['id']}"):
            st.markdown(f":primary[**:material/auto_awesome: {note_title}**]  \n{md(note)}")
        if ask_location:
            with col_note:
                location_form(conn, msg["id"], key="review", fragment=False)
        open_col, act_col = col_actions.columns([1, 1.6])
        if open_col.button("Open", key=f"open_{msg['id']}"):
            open_message(msg["id"])
            st.rerun()
        if action:
            text, icon, callback = action
            if act_col.button(text, key=f"act_{msg['id']}", type="tertiary", icon=icon):
                callback()
                st.rerun()


def review_tab(conn, waiting: list[dict], unverified: list[dict]) -> None:
    st.caption("Messages the AI could not handle alone. Each one shows the follow-up question the AI suggests.")
    if not waiting and not unverified:
        st.success("Nothing to review.", icon=":material/task_alt:")
    for msg in waiting:
        flags = json.loads(msg["flags"] or "[]")
        badges = [duplicate_badge(conn, msg["id"]) or badge(*FLAG_BADGES[f]) if f == "duplicate_suspect"
                  else badge(*FLAG_BADGES[f]) for f in flags if f in FLAG_BADGES]
        if msg["status"] == "needs_follow_up":
            badges.append(badge("gray", "help", status_word("needs_follow_up")))
        elif msg["status"] == "needs_review":
            badges.append(badge("gray", "rate_review", status_word("needs_review")))
        if (msg["confidence"] or 0) < 0.5 and not flags:
            badges.append(badge("gray", "speed", "Low confidence"))
        badges.append(urgency_badge(msg["urgency"]))
        blocked = {"injection", "scam"} & set(flags)
        if blocked:
            note_title, note = "AI note", "Excluded from AI matching. Shown as plain text only. No follow-up."
            action = ("Dismiss", ":material/close:", lambda m=msg: store.set_message_status(conn, m["id"], "dismissed"))
        else:
            note_title = "AI follow-up question"
            note = msg["follow_up_question"] or "No question suggested. Open the message to check it."
            action = ("Mark reviewed", ":material/check:",
                      lambda m=msg: store.set_message_status(conn, m["id"], "reviewed"))
        has_items = bool((store.message_detail(conn, msg["id"]) or {}).get("items"))
        ask_location = not blocked and waiting_for_location(msg, has_items)
        if ask_location:
            action = None  # stays in Waiting for info until a location is added
        review_card(conn, msg, badges, note_title, note, action, ask_location)
    for item in unverified:
        source = store.message_detail(conn, item["message_id"]) or {}
        msg = {"id": item["message_id"], "text": item["text"], "timestamp": source.get("timestamp"),
               "location_text": item["location_text"]}
        badges = [badge("gray", "shield", "Needs verification"), badge("blue", "add_box", "Offer")]
        note = ("Medical and care offers are matched only after a coordinator checks them. Ask for a professional "
                "registration number or the NGO they work with.")
        action = ("Mark verified", ":material/verified_user:", lambda i=item: store.mark_verified(conn, i["id"]))
        review_card(conn, msg, badges, "Why it is flagged", note, action)


def all_messages_tab(conn, messages: list[dict]) -> None:
    rows = [{"Time": hhmm(m["timestamp"]), "ID": m["id"],
             "Urgency": URGENCY.get(m["urgency"], ("", "", m["urgency"]))[2],
             "Status": status_word(m["status"]), "Items": m["item_count"], "Location": m["location_text"] or "-",
             "Message": m["text"]} for m in messages]
    event = st.dataframe(rows, hide_index=True, width="stretch", on_select="rerun",
                         selection_mode="single-row", key="all_messages")
    st.caption("Select a row to open the message in the right column.")
    selected = event.selection.rows if event else []
    if selected and st.session_state.get("last_row") != messages[selected[0]]["id"]:
        st.session_state["last_row"] = messages[selected[0]]["id"]
        open_message(messages[selected[0]]["id"])
        st.rerun()


def next_step(m: dict, sent: dict | None = None) -> str:
    if m["status"] == "confirmed":
        if m["pickup_time"]:
            return f"Pickup at {m['pickup_time']}. Mark done once it has happened."
        return "Both sides confirmed. Agree the time by phone, then mark done once it has happened."
    if sent:
        waiting = [s for s, n in sent.items() if n["state"] == "waiting"]
        if waiting:
            who = "both sides" if len(waiting) == 2 else f"the {waiting[0]} side"
            return (f"Links sent (simulated). Waiting for {who} to answer; "
                    "it moves to Confirmed when both confirm. You can still call them.")
        return "Both sides answered. Call whoever can't make it, then notify again or mark the match failed."
    return "Call both sides and agree a pickup time, or notify both sides with a confirm link."


def history_text(conn, match_id: int) -> str:
    lines = []
    for e in store.match_history(conn, match_id):
        reason = f", {store.FAIL_REASONS.get(e['reason'], e['reason'])}" if e["reason"] else ""
        note = f" ({e['note']})" if e["note"] else ""
        if e["from_status"] == e["to_status"]:  # not a status change: a notification or a link answer
            lines.append(f"{hhmm(e['timestamp'])} {e['note'] or ''}")
            continue
        lines.append(f"{hhmm(e['timestamp'])} {status_word(e['from_status'])} -> {status_word(e['to_status'])}"
                     f"{reason}{note}")
    return "  \n".join(md(line) for line in lines) or "No events yet."


def side(label_text: str, name: str | None, what: str, quantity, unit, where: str | None, number: str | None) -> None:
    st.markdown(f"<span class='puente-label'>{label_text}</span>", unsafe_allow_html=True)
    st.markdown(f"**{md(name or 'No name given')}**  \n{md(label(what, quantity, unit))}  \n"
                f":gray[{md(where or 'No location')}]  \n:material/call: {md(phone(number))}")


def run_action(action) -> None:
    """Run a follow-up action; show the error instead of crashing (e.g. the match changed meanwhile)."""
    try:
        action()
    except ValueError as err:
        st.error(str(err))
        return
    st.rerun()


SIDE_STATE = {  # each side's answer to the confirm link
    "waiting": ("gray", "schedule", "Waiting"), "confirmed": ("green", "check_circle", "Confirmed"),
    "cant_make_it": ("red", "event_busy", "Can't make it"),
}


def masked_text(text: str, numbers: list[str | None]) -> str:
    """The simulated message as shown on the card: phone numbers masked unless Show contacts is on."""
    for number in numbers:
        if number:
            text = text.replace(number, phone(number))
    return text


def notifications_block(m: dict, sent: list[dict]) -> None:
    """Each side's answer, a warning when one can't make it, and the simulated messages."""
    if not sent:
        return
    cant = [n["side"] for n in sent if n["state"] == "cant_make_it"]
    for n in cant:
        st.warning(f"{n.capitalize()} can't make it. Call them, then notify again or mark the match failed.",
                   icon=":material/event_busy:")
    with st.expander("Messages sent (simulated, not delivered)", icon=":material/sms:"):
        st.caption("No SMS is sent in this demo. Each person would get their own confirm link.")
        for n in sent:
            st.markdown(f"<span class='puente-label'>TO {n['side'].upper()} SIDE</span>", unsafe_allow_html=True)
            st.markdown(md(masked_text(n["message_text"], [m["need_phone"], m["offer_phone"]])))


def active_card(conn, m: dict) -> None:
    km = distance_km((m["need_lat"], m["need_lon"]), (m["offer_lat"], m["offer_lon"]))
    status_badge = (badge("green", "event_available", "Confirmed") if m["status"] == "confirmed"
                    else badge("blue", "check_circle", "Approved"))
    with st.container(border=True, key=f"card_active_{m['id']}"):
        st.markdown(f"{status_badge} {badge('gray', 'near_me', f'{km:.1f} km')} "
                    f":gray[Match {m['id']} | approved {hhmm(m['approved_at'])}]")
        sent = {n["side"]: n for n in store.match_notifications(conn, m["id"])}
        need_col, offer_col = st.columns(2)
        with need_col:
            side("NEED", m["need_name"], m["need_what"], m["quantity"], m["need_unit"], m["need_location"], m["need_phone"])
        with offer_col:
            side("OFFER", m["offer_name"], m["offer_what"], m["quantity"], m["offer_unit"], m["offer_location"],
                 m["offer_phone"])
        for col, key in ((need_col, "need"), (offer_col, "offer")):
            if key in sent:
                col.markdown(badge(*SIDE_STATE[sent[key]["state"]]))
        st.info(next_step(m, sent), icon=":material/directions_run:")
        notifications_block(m, list(sent.values()))
        actions = st.columns([1.1, 1, 1.3, 1], vertical_alignment="bottom")
        if m["status"] == "approved":
            pickup = actions[0].time_input("Pickup time", value=None, step=900, key=f"pickup_{m['id']}")
            pickup_text = pickup.strftime("%H:%M") if pickup else None
            if actions[1].button("Confirm", key=f"confirm_{m['id']}", type="primary", icon=":material/event_available:",
                                 width="stretch"):
                if pickup_text:
                    run_action(lambda: store.confirm_match(conn, m["id"], pickup_text))
                else:
                    st.error("Set a pickup time first.")
            label_notify = "Notify again" if sent else "Notify both sides"
            if actions[2].button(label_notify, key=f"notify_{m['id']}", icon=":material/sms:",
                                 width="stretch", help="Simulated: creates both messages with confirm links. "
                                 "Older links stop working."):
                run_action(lambda: notify.notify_both(conn, m["id"], pickup_text))
        if actions[3].button("Done", key=f"done_{m['id']}", icon=":material/task_alt:", width="stretch",
                             type="primary" if m["status"] == "confirmed" else "secondary"):
            run_action(lambda: store.complete_match(conn, m["id"]))
        with st.expander("Mark failed", icon=":material/report:"):
            reasons = list(store.FAIL_REASONS)
            reason = st.selectbox("Reason", reasons, format_func=store.FAIL_REASONS.get, key=f"fail_reason_{m['id']}")
            note = st.text_input("Note (optional)", key=f"fail_note_{m['id']}", max_chars=200)
            if st.button("Mark failed", key=f"fail_{m['id']}", icon=":material/report:"):
                run_action(lambda: store.fail_match(conn, m["id"], reason, note.strip() or None))
        with st.expander("History", icon=":material/history:"):
            st.markdown(history_text(conn, m["id"]))


def finished_card(conn, m: dict) -> None:
    events = store.match_history(conn, m["id"])
    last = events[-1] if events else {}
    if m["status"] == "done":
        status_badge = badge("green", "task_alt", "Done")
    else:
        status_badge = badge("red", "report", f"Failed: {store.FAIL_REASONS.get(last.get('reason'), 'other')}")
    with st.container(border=True, key=f"card_finished_{m['id']}"):
        st.markdown(f"{status_badge} **{m['need_message']}** {md(label(m['need_what'], m['quantity'], m['need_unit']))} "
                    f"with **{m['offer_message']}** {md(item_name(m['offer_what']))}")
        st.caption(history_text(conn, m["id"]).replace("  \n", " | "))


def active_tab(conn, active: list[dict]) -> None:
    counts = store.match_counts(conn)
    cols = st.columns(4)
    for col, key, icon in zip(cols, ("approved", "confirmed", "done", "failed"),
                              ("check_circle", "event_available", "task_alt", "report")):
        col.metric(f":material/{icon}: {status_word(key)}", counts[key])
    st.caption("Approved matches being carried out. Contacts are shared only after approval (masked until you "
               "turn on Show contacts).")
    if not active:
        st.info("No active matches. Approve a match in the queue to follow it up here.", icon=":material/link_off:")
    for m in active:
        active_card(conn, m)
    finished = store.finished_matches(conn)
    if finished:
        with st.expander(f"Finished ({len(finished)})", icon=":material/inventory:"):
            for m in finished:
                finished_card(conn, m)


def tabs() -> None:
    conn = store.connect()
    try:
        waiting, unverified = store.review_messages(conn), store.unverified_volunteers(conn)
        messages, active = store.all_messages(conn), store.active_matches(conn)
        labels = [f"Review list ({len(waiting) + len(unverified)})", f"All messages ({len(messages)})",
                  f"Active matches ({len(active)})"]
        # The counts change the labels, which would reset the tabs to the first one after every click.
        # Remember the open tab by name (without the count) and reopen it.
        current = st.session_state.get("main_tabs")
        if current and current not in labels:
            st.session_state["main_tabs"] = next(
                (lab for lab in labels if lab.split(" (")[0] == current.split(" (")[0]), labels[0])
        review, everything, done = st.tabs(labels, key="main_tabs", on_change="rerun")
        with review:
            review_tab(conn, waiting, unverified)
        with everything:
            all_messages_tab(conn, messages)
        with done:
            active_tab(conn, active)
    finally:
        conn.close()


RUN_REASONS = [
    ("none_fit", "the AI found no offer that fits"),
    ("no_offer_in_range", "no offer within 10 km"),
    ("needs_verification", "only unverified volunteers nearby: verify them first"),
    ("waiting_for_location", "waiting for a location (not checked)"),
    ("red", "red alerts, never matched (not checked)"),
]


def run_summary_box() -> None:
    """After "Run matcher": how many needs were checked, how many got options, and why the others didn't."""
    summary = st.session_state.get("run_summary")
    if not summary:
        return
    with st.container(border=True, key="card_runsummary"):
        head, close = st.columns([6, 1], vertical_alignment="center")
        head.markdown(f":material/fact_check: **Matcher run:** {summary['checked']} messages with open needs checked, "
                      f"**{len(summary['with_options'])}** got options.")
        if close.button("Close", key="close_run_summary", type="tertiary", icon=":material/close:"):
            st.session_state.pop("run_summary", None)
            st.rerun()
        for key, text in RUN_REASONS:
            if summary[key]:
                st.markdown(f"- **{len(summary[key])}** {text}: {', '.join(summary[key])}")


# --- Page ---

require_pin()

with st.sidebar:
    st.markdown("**Demo data**")
    st.caption("Rebuild the database from the 40 seed messages (no model calls).")
    if not st.session_state.get("confirm_load"):
        if st.button("Load seed messages", icon=":material/restart_alt:", width="stretch"):
            st.session_state["confirm_load"] = True
            st.rerun()
    else:
        st.warning("This clears all messages. Continue?", icon=":material/warning:")
        yes, cancel = st.columns(2)
        if yes.button("Yes, clear", type="primary", width="stretch", key="confirm_load_yes"):
            st.session_state.pop("confirm_load", None)
            conn = store.connect()
            try:
                with st.spinner("Loading seed messages…"):
                    count = seed.load_run(conn, SEED_RUN)
                for key in ("open_message", "map_need", "map_focus", "line_info", "run_summary"):
                    st.session_state.pop(key, None)
                st.toast(f"Loaded {count} seed messages (no model calls).")
            finally:
                conn.close()
            st.rerun()
        if cancel.button("Cancel", width="stretch", key="confirm_load_no"):
            st.session_state.pop("confirm_load", None)
            st.rerun()

tools_note, run_col, contacts_col = st.columns([3.6, 1.6, 1.6], vertical_alignment="center")
tools_note.caption("Coordinator tools. Load seed messages is in the sidebar.")
if run_col.button("Run matcher", icon=":material/link:", type="primary", width="stretch"):
    conn = store.connect()
    try:
        with st.spinner("Proposing matches for all open needs…"):
            summary = matcher.run_for_open_needs(conn)
        st.session_state["run_summary"] = summary["summary"]
        st.toast(f"{summary['proposals']} proposals for {summary['needs']} open needs "
                 f"({summary['llm_calls']} model calls).")
    finally:
        conn.close()
contacts_col.toggle("Show contacts", key="show_contacts",
                    help="Phone numbers are masked to the last 3 digits until you turn this on.")

live_panel()
st.divider()
tabs()
