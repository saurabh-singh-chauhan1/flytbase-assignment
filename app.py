"""Streamlit dashboard for the Drone Security Analyst Agent."""
from __future__ import annotations

import json
import time
from collections import Counter
from datetime import timedelta
from html import escape as esc
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from drone_agent import SecurityAgent, random_day, scripted_day
from drone_agent.simulator import (DAY, RESTRICTED_ZONES, SENSORS, ZONES, parse_custom, random_sensors,
                                   scripted_sensors)
from drone_agent.vlm import GeminiError, VLMAnalyzer, describe_video, llm_answer, video_to_frames
from video_player import frame_items, player_html, youtube_id

DATA = Path(__file__).parent / "data"
DEMO_VIDEO = DATA / "demo_video.json"   # the clip the experiments use
DEFAULT_YT = "https://www.youtube.com/watch?v=SITydDEocp0"


def cached_analysis(yt_id: str | None) -> dict | None:
    """Gemini's analysis of a clip, if stored in the repo: data/videos/<id>.json, or the experiments' clip."""
    if not yt_id:
        return None
    p = DATA / "videos" / f"{yt_id}.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    demo = json.loads(DEMO_VIDEO.read_text(encoding="utf-8")) if DEMO_VIDEO.exists() else {}
    return demo if youtube_id(demo.get("source", "")) == yt_id else None


@st.cache_data(show_spinner=False, persist="disk")
def gemini_once(url: str, _key: str) -> dict:
    """The default clip, analysed once per server when it is not stored in the repo."""
    return describe_video(_key, youtube_url=url)


@st.cache_data(show_spinner=False)
def yolo_boxes(yt_id: str | None) -> dict | None:
    """YOLO + ByteTrack boxes computed offline by tools/yolo_boxes.py (data/yolo/<id>.json)."""
    p = DATA / "yolo" / f"{yt_id}.json"
    return json.loads(p.read_text(encoding="utf-8")) if yt_id and p.exists() else None


def gemini_key() -> str | None:
    try:
        return st.secrets.get("GEMINI_API_KEY") or None
    except Exception:
        return None


st.set_page_config(page_title="Drone Security Analyst Agent", page_icon="🛸", layout="wide",
                   initial_sidebar_state="expanded")

SEV_COLOR = {"CRITICAL": "#DC2626", "HIGH": "#EA580C", "MEDIUM": "#CA8A04", "WARNING": "#0284C7", "INFO": "#64748B"}
CAT_COLOR = {"vehicle": "#2563EB", "person": "#F97316", "animal": "#16A34A"}
CAT_ICON = {"vehicle": "🚗", "person": "🧍", "animal": "🐕"}
KPI_COLORS = ["#2563EB", "#7C3AED", "#0891B2", "#EA580C", "#DB2777", "#DC2626", "#0D9488", "#16A34A"]
# sensor verdicts: (icon, colour, short label)
VERDICT = {"confirmed": ("✅", "#16A34A", "Confirmed by the drone"),
           "unverified": ("🛸", "#EA580C", "Drone not there: sent to look"),
           "clear": ("🌬️", "#64748B", "Nothing in view"),
           "animal": ("🐾", "#0891B2", "Explained by an animal"),
           "pending": ("⏳", "#94A3B8", "Waiting for the drone")}
ZONE_ICON = {"dock": "🔌", "main gate": "🚧", "parking lot": "🅿️", "garage": "🏠", "warehouse": "🏭",
             "back fence": "🧱", "perimeter road": "🛣️"}

st.markdown("""
<style>
.block-container {padding-top: 3rem; max-width: 1440px;}
[data-testid="stCaptionContainer"] {opacity: 1 !important;}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {color: #334155 !important; font-size: .97rem !important;}
/* sidebar */
section[data-testid="stSidebar"] {background: linear-gradient(180deg, #DCE7FF 0%, #EEF3FF 40%, #FFFFFF 100%);
                                  border-right: 1px solid #E2E8F0;}
.brand {font-weight: 800; font-size: 1.3rem; line-height: 1.2;
        background: linear-gradient(90deg, #1D4ED8, #7C3AED); -webkit-background-clip: text; background-clip: text;
        color: transparent;}
.brand-sub {color: #475569; font-size: .88rem; margin: .1rem 0 .6rem;}
section[data-testid="stSidebar"] [data-testid="stRadioOption"] {background: #fff; border: 1px solid #E2E8F0;
        border-radius: 10px; padding: .35rem .6rem; margin-bottom: .3rem; width: 100%;
        transition: border-color .15s, background .15s;}
section[data-testid="stSidebar"] [data-testid="stRadioOption"]:hover {border-color: #93C5FD;}
section[data-testid="stSidebar"] [data-testid="stRadioOption"][data-selected="true"] {border-color: #2563EB;
        background: #EFF6FF; box-shadow: 0 0 0 1px #2563EB inset;}
.pipe {display: flex; flex-wrap: wrap; gap: .25rem; margin-top: .3rem;}
.pipe span {background: #fff; border: 1px solid #C7D2FE; color: #3730A3; border-radius: 999px; padding: 0 .5rem;
            font-size: .8rem;}
/* hero */
.hero {background: linear-gradient(110deg, #1D4ED8 0%, #4F46E5 55%, #0EA5E9 100%); color: #fff; border-radius: 18px;
       padding: 1.1rem 1.5rem; margin-bottom: .9rem; box-shadow: 0 10px 28px rgba(37, 99, 235, .28);
       position: relative; overflow: hidden;}
.hero:after {content: "🛸"; position: absolute; right: 1.6rem; top: .4rem; font-size: 5.2rem; opacity: .22;
             transform: rotate(-12deg);}
.hero h1 {color: #fff; font-size: 2rem; margin: 0; padding: 0;}
.hero .sub {opacity: .92; font-size: .98rem; margin-top: .15rem;}
.hero .badge {display: inline-block; background: rgba(255,255,255,.18); border: 1px solid rgba(255,255,255,.35);
              border-radius: 999px; padding: .1rem .7rem; font-size: .82rem; margin-right: .4rem; margin-top: .55rem;}
.summary {background: #fff; border: 1px solid #E2E8F0; border-left: 5px solid #2563EB; padding: .8rem 1.1rem;
          border-radius: 12px; font-size: 1rem; box-shadow: 0 2px 8px rgba(15, 23, 42, .05); margin-bottom: .6rem;}
.summary.video {border-left-color: #7C3AED;}
/* KPI cards */
.st-key-kpis [data-testid="stMetric"] {background: #fff; border: 1px solid #E2E8F0; border-top: 4px solid var(--k, #2563EB);
          border-radius: 12px; padding: .55rem .8rem; box-shadow: 0 2px 8px rgba(15, 23, 42, .05);}
.st-key-kpis [data-testid="stMetricValue"] {color: var(--k, #0F172A);}
""" + "".join(f'.st-key-kpis [data-testid="stColumn"]:nth-child({k + 1}) [data-testid="stMetric"] {{--k: {c};}}'
              for k, c in enumerate(KPI_COLORS)) + """
/* tabs as pills */
[data-testid="stTab"] {background: #EEF2FA; border-radius: 999px; padding: .3rem 1rem !important; margin-right: .4rem;
                       transition: background .15s;}
[data-testid="stTab"]:hover {background: #E0E7FF;}
[data-testid="stTab"] p {font-size: 1.02rem !important; color: #1E293B; font-weight: 500;}
[data-testid="stTab"][aria-selected="true"] {background: linear-gradient(90deg, #2563EB, #4F46E5);
                                             box-shadow: 0 4px 12px rgba(37, 99, 235, .3);}
[data-testid="stTab"][aria-selected="true"] p {color: #fff !important; font-weight: 600;}
[data-testid="stTab"] .react-aria-SelectionIndicator {display: none;}
/* severity chips in the filter */
""" + "".join(f'[data-tag][aria-label="{s}"] {{background: {c} !important; color: #fff !important;}}'
              f'[data-tag][aria-label="{s}"] * {{color: #fff !important;}}' for s, c in SEV_COLOR.items()) + """
/* section headers */
.sec {display: flex; align-items: center; gap: .55rem; font-weight: 700; font-size: 1.18rem; color: #0F172A;
      margin: .7rem 0 .45rem;}
.sec:before {content: ""; width: 6px; height: 1.25rem; border-radius: 3px; background: linear-gradient(#2563EB, #7C3AED);}
.sec .n {background: #EEF2FF; color: #3730A3; border-radius: 999px; font-size: .78rem; padding: .05rem .55rem;
         font-weight: 600;}
/* alerts */
.alert-card {border-left: 5px solid var(--c); background: color-mix(in srgb, var(--c) 7%, #fff); border-radius: 10px;
             padding: .6rem .85rem; margin-bottom: .5rem; box-shadow: 0 1px 4px rgba(15, 23, 42, .05);}
.alert-card .t {color: #475569; font-size: .86rem;}
.alert-card .sev {display: inline-block; background: var(--c); color: #fff; border-radius: 6px; padding: 0 .45rem;
                  font-size: .75rem; font-weight: 700; margin-right: .35rem; letter-spacing: .02em;}
.alert-card .rec {color: #1E293B; font-size: .9rem; margin-top: .2rem;}
.alert-card .act {color: #3730A3; font-size: .88rem; margin-top: .1rem;}
/* event log */
.ev {display: flex; gap: .5rem; align-items: flex-start; padding: .34rem .15rem; border-bottom: 1px solid #EEF2F7;
     font-size: .94rem; color: #0F172A; line-height: 1.4;}
.ev .tm {flex: none; font-family: ui-monospace, Consolas, monospace; font-size: .8rem; background: #EEF2FF;
         color: #3730A3; border-radius: 6px; padding: .05rem .4rem; margin-top: .08rem;}
.ev .ic {flex: none; width: 1.2rem; text-align: center;}
.ev.sensor .tm {background: #CCFBF1; color: #0F766E;}
.ev.sensor {background: #F0FDFA;}
/* frame replay */
.frame-card {background: #fff; border: 1px solid #E2E8F0; border-radius: 14px; padding: .8rem 1rem;
             box-shadow: 0 2px 8px rgba(15, 23, 42, .05); margin-bottom: .7rem;}
.chip {display: inline-block; border-radius: 999px; padding: .05rem .6rem; font-size: .78rem; font-weight: 600;
       margin: 0 .3rem .2rem 0; background: #EEF2FF; color: #312E81;}
.desc {font-size: 1.06rem; color: #0F172A; margin: .5rem 0 .4rem; border-left: 4px solid #93C5FD; padding-left: .7rem;}
.obj {display: inline-block; border-radius: 8px; padding: .15rem .55rem; margin: .15rem .3rem .15rem 0; font-size: .83rem;
      background: color-mix(in srgb, var(--c) 12%, #fff); border: 1px solid color-mix(in srgb, var(--c) 40%, #fff);
      color: #0F172A;}
.obj b {color: var(--c);}
.muted {color: #475569; font-size: .95rem;}
/* sensor verdict cards */
.vcard {background: #fff; border: 1px solid #E2E8F0; border-left: 5px solid var(--c); border-radius: 12px;
        padding: .55rem .85rem; box-shadow: 0 2px 8px rgba(15, 23, 42, .05);}
.vcard .n {font-size: 1.7rem; font-weight: 700; color: var(--c); line-height: 1.1;}
.vcard .l {font-size: .9rem; color: #334155;}
.stButton button {border-radius: 10px;}
.foot {color: #475569; font-size: .9rem; text-align: center; margin: 1.6rem 0 .4rem;}
</style>""", unsafe_allow_html=True)

PRESETS = {
    "Night intruder at the gate": """# HH:MM | zone | frame description [| battery=NN | alt=NN | drone=drone-2]
21:58 | main gate | Grey Toyota Camry car stopped near main gate
22:05 | main gate | Person in black hoodie standing near main gate
22:07 | main gate | Person in black hoodie standing at main gate, looking at the lock
22:09 | main gate | Person in black hoodie standing at main gate
22:12 | back fence | Person in black hoodie climbing back fence | battery=18
22:14 | warehouse | Person in black hoodie near warehouse side door | alt=150
22:16 | perimeter road | Person in black hoodie running on perimeter road | drone=drone-2
""",
    "Door and motion sensors": """# "sensor:" lines are door contacts / motion detectors; each is checked against the drone's view (2 min)
22:30 | main gate | sensor: motion
22:31 | main gate | No activity at main gate
22:50 | main gate | sensor: motion
22:51 | main gate | No activity at main gate
23:02 | back fence | sensor: motion
23:03 | back fence | Person in black hoodie climbing back fence
23:05 | warehouse | sensor: side door opened
23:05 | warehouse | Person in black hoodie near warehouse side door
23:20 | garage | sensor: door opened
23:40 | parking lot | sensor: motion
23:41 | parking lot | Cat running across parking lot
23:55 | main gate | sensor: motion
23:56 | main gate | No activity at main gate
""",
    "Vehicle casing the property": """# the same car keeps coming back in the evening, then parks after hours
18:40 | main gate | Silver Honda Civic entering via main gate
18:52 | perimeter road | Silver Honda Civic leaving via perimeter road
19:35 | main gate | Silver Honda Civic entering via main gate
19:50 | perimeter road | Silver Honda Civic leaving via perimeter road
20:40 | main gate | Silver Honda Civic entering via main gate
22:20 | main gate | Silver Honda Civic stopped near main gate
22:24 | main gate | Person in grey jacket walking near main gate
""",
    "Two drones hand over a suspect": """# drone-1 spots the intruder, drone-2 keeps them in view
23:10 | back fence | Person in red jacket climbing back fence | drone=drone-1
23:12 | warehouse | Person in red jacket near warehouse side door | drone=drone-1
23:14 | warehouse | Person in red jacket running near warehouse | drone=drone-2
23:17 | perimeter road | Person in red jacket running on perimeter road | drone=drone-2
""",
    "Low battery during a chase": """# the drone tracks a suspect while its battery drains
01:20 | perimeter road | Person in dark hoodie walking on perimeter road | battery=26
01:22 | back fence | Person in dark hoodie crouching at back fence | battery=22
01:24 | back fence | Person in dark hoodie climbing back fence | battery=18
01:26 | dock | Drone landing at dock | battery=15
""",
    "Normal working day (should stay quiet)": """# deliveries and staff during business hours: no alerts expected
08:05 | main gate | White van entering via main gate
08:10 | warehouse | Person in brown uniform unloading at warehouse
08:25 | main gate | White van leaving via main gate
12:30 | parking lot | Blue Ford F150 parked at parking lot
14:00 | garage | Person in blue uniform walking near garage
""",
}
CONFIG = "in this site's `SiteConfig`"
TUNE = {"loitering": f"raise `loiter_min` {CONFIG}", "repeat_vehicle": f"raise `repeat_visits` {CONFIG}",
        "sensor_fault": "inspect or re-aim that sensor", "door_breach": "check the door contact",
        "door_unseen": "check the door contact", "door_unverified": "add the zone to the patrol route",
        "motion_unverified": "add the zone to the patrol route"}


@st.cache_resource(show_spinner=False)
def build(source: str, n: int, seed: int, custom: str, video_json: str = "", start_hhmm: str = "23:58",
          drones: int = 1, sensors_on: bool = True) -> tuple[SecurityAgent, list, float]:
    analyzer, sensors = None, []
    if source == "Scripted day (curated)":
        frames = scripted_day()
        sensors = scripted_sensors() if sensors_on else []
    elif source == "Random day (scale test)":
        frames = random_day(n, seed, drones=drones)
        sensors = random_sensors(frames, seed) if sensors_on else []
    elif source == "Real video (Gemini VLM)":
        h, m = map(int, start_hhmm.split(":"))
        frames = video_to_frames(json.loads(video_json), DAY.replace(hour=h, minute=m))
        analyzer = VLMAnalyzer()
    else:
        frames, sensors = parse_custom(custom)
    agent = SecurityAgent(analyzer=analyzer)
    t0 = time.perf_counter()
    results = agent.run(frames, sensors)
    return agent, results, time.perf_counter() - t0


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("<div style='display:flex;align-items:center;gap:.4rem'><span style='font-size:1.5rem'>🛸</span>"
                "<span class='brand'>Drone Security Agent</span></div>"
                "<div class='brand-sub'>Docked drone · fixed property · site sensors · simulated feed</div>",
                unsafe_allow_html=True)
    source = st.radio("Feed", ["Scripted day (curated)", "Real video (Gemini VLM)", "Random day (scale test)",
                               "Custom frames (your input)"])
    n, seed, custom, video_json, start_hhmm, drones, sensors_on = 0, 0, "", "", "23:58", 1, True
    if source == "Real video (Gemini VLM)":
        if "video" not in st.session_state:
            default = cached_analysis(youtube_id(DEFAULT_YT))
            if default is None and gemini_key():
                with st.spinner("Gemini is watching the default clip (first visit only, 30-90 s)…"):
                    try:
                        default = gemini_once(DEFAULT_YT, gemini_key())
                    except GeminiError as e:
                        st.warning(f"Gemini could not analyse the default clip ({e}); showing the stored clip instead.")
            if default is None and DEMO_VIDEO.exists():
                default = json.loads(DEMO_VIDEO.read_text(encoding="utf-8"))
            if default is not None:
                st.session_state["video"] = default
        st.caption("Gemini watches the clip and writes frame descriptions + objects; the agent does the rest.")
        yt = st.text_input("YouTube URL", DEFAULT_YT, help="The default clip has YOLO boxes ready. Paste another "
                           "link and click Analyse to have Gemini watch it.")
        up = st.file_uploader("…or upload a clip (<19 MB)", type=["mp4", "mov", "webm"])
        start_hhmm = st.text_input("Wall-clock start of clip (HH:MM)", "23:58")
        key = gemini_key() or st.text_input("Gemini API key", type="password")
        if st.button("Analyse video with Gemini", type="primary", disabled=not (yt or up)):
            if not key:
                st.error("Add GEMINI_API_KEY in the app's secrets.")
            else:
                with st.spinner("Gemini is watching the video… (30-90 s)"):
                    try:
                        st.session_state["video"] = describe_video(
                            key, youtube_url=yt or None, video_bytes=up.getvalue() if up else None,
                            mime=up.type if up else "video/mp4")
                        st.session_state["video_file"] = (up.getvalue(), up.type) if (up and not yt) else None
                    except GeminiError as e:
                        st.error(str(e))
        if "video" not in st.session_state:
            st.info("Paste a YouTube link and click Analyse.")
            st.stop()
        video_json = json.dumps(st.session_state["video"])
    if source == "Random day (scale test)":
        n = st.slider("Frames", 100, 20000, 2000, step=100)
        seed = st.number_input("Seed", 0, 9999, 7)
        drones = st.slider("Drones", 1, 3, 1, help="Frames alternate between drones; each has its own battery.")
    if source in ("Scripted day (curated)", "Random day (scale test)"):
        sensors_on = st.toggle("📡 Site sensors (door + motion)", value=True,
                               help="Door contacts and motion detectors around the site. The agent checks every trip "
                                    "against the drone's view of that zone (2 min before or after).")
    if source == "Custom frames (your input)":
        preset = st.selectbox("Scenario", list(PRESETS), help="Start from a ready-made scenario, then edit the lines.")
        custom = st.text_area("Frames", PRESETS[preset], height=280, key=f"custom:{preset}",
                              help="One line per frame, in any order: they are sorted by time within one day. "
                                   "A line like `23:05 | warehouse | sensor: side door opened` is a site sensor trip.")
    st.divider()
    st.markdown("<div class='muted'>Pipeline</div><div class='pipe'><span>simulator</span><span>analyzer</span>"
                "<span>entity tracker</span><span>rules</span><span>sensor fusion</span><span>SQLite + FTS5</span>"
                "<span>Q&amp;A</span></div>", unsafe_allow_html=True)

try:
    agent, results, elapsed = build(source, n, int(seed), custom, video_json, start_hhmm, drones, sensors_on)
except ValueError as e:
    st.error(str(e))
    st.stop()

frames = agent.frames
alerts = agent.alerts
sensor_evs = agent.sensor_events
multi = len(agent.drones) > 1


def drone_tag(a) -> str:
    return f" · {a.drone_id}" if multi else ""


def actions_html(a) -> str:
    return f"<div class='act'>🛸 drone (simulated): {esc(' · '.join(a.actions))}</div>" if a.actions else ""


def alert_card(a, meta: str = "") -> str:
    col = SEV_COLOR[a.severity]
    head = f"<span class='t'>{meta}</span><br>" if meta else ""
    icon = "📡 " if a.sensor else ""
    return (f"<div class='alert-card' style='--c:{col}'>{head}<span class='sev'>{a.severity}</span>{icon}{esc(a.message)}"
            f"<div class='rec'>→ {esc(a.recommendation)}</div>{actions_html(a)}</div>")


def frame_ref(a) -> str:
    return f"frame {a.frame_id}" if a.frame_id else "sensor only, no frame"


def sec(title: str, count: str | int | None = None) -> None:
    n_html = f"<span class='n'>{count}</span>" if count is not None else ""
    st.markdown(f"<div class='sec'>{title}{n_html}</div>", unsafe_allow_html=True)


# longest label first, so "Person in black hoodie" wins over "Person"
LABELS = sorted(((e.label, e.category) for e in agent.tracker.entities.values()), key=lambda x: -len(x[0]))


def log_html(ts, msg: str) -> str:
    cls = ""
    if msg.startswith("Sensor: "):
        icon, cls, msg = "📡", " sensor", msg[8:]
        msg = msg[:1].upper() + msg[1:]
    else:
        icon = next((CAT_ICON.get(c, "•") for label, c in LABELS if msg.startswith(label)), "•")
    msg = msg.replace(f", {ts:%H:%M}", "", 1)
    return f"<div class='ev{cls}'><span class='tm'>{ts:%H:%M}</span><span class='ic'>{icon}</span><span>{esc(msg)}</span></div>"


if not frames:
    st.warning("No frames to process.")
    st.stop()

# ---------------------------------------------------------------- header
video = st.session_state.get("video") if source == "Real video (Gemini VLM)" else None
drone_txt = ", ".join(agent.drones)
sensor_badge = f"<span class='badge'>📡 {len(sensor_evs)} sensor trips</span>" if sensor_evs else ""
st.markdown(
    f"<div class='hero'><h1>🛸 Drone Security Analyst Agent</h1>"
    f"<div class='sub'>Turns drone telemetry, video and site sensors into logged events, real-time alerts and a "
    f"searchable memory of the day.</div>"
    f"<span class='badge'>Feed: {esc(source)}</span><span class='badge'>🛸 {esc(drone_txt)}</span>"
    f"<span class='badge'>🕒 {frames[0].ts:%H:%M}–{frames[-1].ts:%H:%M}</span>{sensor_badge}</div>",
    unsafe_allow_html=True)
if video:
    st.markdown(f"<div class='summary video'>🎥 <b>AI video summary ({esc(video.get('model', 'Gemini'))}):</b> "
                f"{esc(video['summary'])}</div>", unsafe_allow_html=True)
st.markdown(f"<div class='summary'>🧠 <b>Agent summary:</b> {esc(agent.summary())}</div>", unsafe_allow_html=True)
incidents = agent.incidents()
with st.container(key="kpis"):
    kpis = [("Frames", f"{len(frames):,}", "Frames indexed in SQLite."),
            ("Detections", f"{sum(len(r.detections) for r in results):,}", None),
            ("Objects", f"{len(agent.tracker.entities):,}", "Unique objects in the entity memory."),
            ("Alerts", f"{len(alerts):,}", None),
            ("Incidents", f"{len(incidents):,}",
             "Alerts about the same object (or the drone, or one sensor) less than 45 min apart form one incident."),
            ("Critical", f"{sum(a.severity == 'CRITICAL' for a in alerts):,}", None)]
    if sensor_evs:
        kpis.append(("Sensors", f"{len(sensor_evs):,}", "Door and motion sensor trips, each checked against the drone's view."))
    kpis.append(("ms / frame", f"{elapsed * 1000 / len(frames):.2f}", "Processing time per frame."))
    for col, (label, value, hlp) in zip(st.columns(len(kpis)), kpis):
        col.metric(label, value, help=hlp)

names = (["📊 Overview"] + (["🎬 Video + detections"] if video else []) + ["▶️ Frame replay"]
         + (["📡 Sensors + drone"] if sensor_evs else []) + ["🗂️ Index search", "💬 Ask the agent", "🏗️ How it works"])
TAB = dict(zip(names, st.tabs(names)))

# ---------------------------------------------------------------- overview
with TAB["📊 Overview"]:
    left, right = st.columns([3, 2], gap="large")
    with left:
        sec("🚨 Alerts", f"{len(alerts)} alerts · {len(incidents)} incidents")
        view = st.radio("View", ["Incidents", "All alerts"], horizontal=True, label_visibility="collapsed",
                        help="Incidents group alerts about the same object (or the drone) that are less than 45 min apart.")
        sev_filter = st.multiselect("Severity", list(SEV_COLOR), default=list(SEV_COLOR)[:4], label_visibility="collapsed")
        if view == "Incidents":
            inc_shown = [i for i in incidents if i.severity in sev_filter]
            if not inc_shown:
                st.info("No incidents at this severity.")
            for i in inc_shown[:200]:
                span = f"{i.start:%H:%M}" + (f"-{i.end:%H:%M}" if i.end != i.start else "")
                k = len(i.alerts)
                follows = f" · follows {i.related}" if i.related else ""
                st.markdown(alert_card(i.top, f"{i.incident_id} · {span} · {esc(i.subject)} · {k} alert{'s' if k != 1 else ''}{follows}"),
                            unsafe_allow_html=True)
                if k > 1:
                    with st.expander(f"{k} alerts in {i.incident_id}"):
                        for a in i.alerts:
                            st.markdown(f"`{a.ts:%H:%M}` **{a.severity}** {a.message}")
            if incidents:
                with st.expander("Operator feedback: mark false alarms"):
                    fb = st.session_state.setdefault(f"feedback:{source}", {})
                    table = pd.DataFrame([{"incident": i.incident_id, "subject": i.subject, "rule": i.top.rule,
                                           "severity": i.severity, "verdict": fb.get(i.incident_id, "unreviewed")}
                                          for i in incidents[:100]])
                    edited = st.data_editor(
                        table, hide_index=True, width="stretch", key=f"editor:{source}",
                        disabled=["incident", "subject", "rule", "severity"],
                        column_config={"verdict": st.column_config.SelectboxColumn(
                            "verdict", options=["unreviewed", "confirmed", "false alarm"], required=True)})
                    fb.update(dict(zip(edited["incident"], edited["verdict"])))
                    fa = edited.loc[edited["verdict"] == "false alarm", "rule"].value_counts()
                    for rule, k in fa.items():
                        st.markdown(f"- **{rule}**: {k} false alarm{'s' if k != 1 else ''}. Suggested: "
                                    f"{TUNE.get(rule, 'raise `cooldown_scale` ' + CONFIG)}.")
                    if fa.empty:
                        st.caption("Feedback is kept for this session. False alarms are counted per rule, with the setting to change.")
        shown = [a for a in alerts if a.severity in sev_filter] if view == "All alerts" else []
        if view == "All alerts" and not shown:
            st.info("No alerts at this severity.")
        for a in shown[:200]:
            st.markdown(alert_card(a, f"{a.ts:%H:%M} · {frame_ref(a)}{drone_tag(a)} · {a.rule}"), unsafe_allow_html=True)
    with right:
        sec("📜 Event log", f"{len(agent.logs):,} entries")
        box = st.container(height=560)
        box.markdown("".join(log_html(ts, msg) for ts, msg in agent.logs[-500:]), unsafe_allow_html=True)

    sec("📈 Activity timeline")
    det_rows = agent.index.query_detections(limit=100000)
    if det_rows:
        df = pd.DataFrame(det_rows)
        df["ts"] = pd.to_datetime(df["ts"])
        names_of = {eid: e.label for eid, e in agent.tracker.entities.items()}
        df["label"] = df["entity_id"].map(names_of).fillna(df["label"])
        fig = px.scatter(df, x="ts", y="label", color="category", hover_data=["zone", "action", "frame_id"],
                         color_discrete_map=CAT_COLOR, template="plotly_white")
        fig.update_traces(marker=dict(size=9, line=dict(width=1, color="#fff")))
        if sensor_evs:
            fig.add_trace(go.Scatter(
                x=[e.ts for e in sensor_evs], y=["📡 site sensors"] * len(sensor_evs), mode="markers", name="sensor trip",
                marker=dict(symbol="star", size=12, color=[VERDICT[e.verdict][1] for e in sensor_evs],
                            line=dict(width=1, color="#fff")),
                hovertext=[f"{e.label}: {e.verdict_text}" for e in sensor_evs], hoverinfo="text+x"))
        # one line per alert, added in a single call (add_vline per alert is quadratic: minutes on a 20k-frame day)
        lines = [dict(type="line", xref="x", yref="paper", x0=a.ts, x1=a.ts, y0=0, y1=1, opacity=.45,
                      line=dict(color=SEV_COLOR[a.severity], width=1.5)) for a in alerts]
        n_rows = df["label"].nunique() + bool(sensor_evs)
        fig.update_layout(shapes=lines, height=max(300, 26 * n_rows + 150), margin=dict(l=0, r=0, t=40, b=0),
                          yaxis_title=None, xaxis_title=None, legend_title=None,
                          legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
                          plot_bgcolor="#fff", paper_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig, width="stretch")
        st.caption("Dots are detections per tracked object; vertical lines are alerts, coloured by severity"
                   + ("; stars are sensor trips, coloured by verdict." if sensor_evs else "."))

    sec("🧠 Tracked objects (entity memory)", len(agent.tracker.entities))
    ents = [{"id": e.entity_id, "object": f"{CAT_ICON.get(e.category, '')} {e.label}", "category": e.category,
             "first seen": e.first_seen.strftime("%H:%M"), "last seen": e.last_seen.strftime("%H:%M"),
             "frames": len(e.sightings), "entries": e.entries, "visits": e.visits, "zones": ", ".join(e.zones),
             "flagged": "⚠️" if e.flagged else ""}
            for e in agent.tracker.entities.values()]
    st.dataframe(pd.DataFrame(ents), hide_index=True, width="stretch")

# ---------------------------------------------------------------- video + detections
if video:
    with TAB["🎬 Video + detections"]:
        yt_id = youtube_id(str(video.get("source", "")))
        vf = st.session_state.get("video_file")
        if yt_id or vf:
            st.caption("Left: the clip with YOLO + ByteTrack boxes (run offline on this clip, drawn in step with playback). "
                       "Right: what the agent saw at that moment: Gemini's description, the objects, the agent log and any "
                       "alert. Marks under the video are Gemini's frames; coloured ones raised an alert.")
            html = player_html(frame_items(frames, results, SEV_COLOR), youtube=yt_id, yolo=yolo_boxes(yt_id),
                               video_bytes=vf[0] if vf else None, mime=vf[1] if vf else "video/mp4")
            # st.iframe replaces components.html in newer Streamlit; the frame data is JSON-escaped and HTML-escaped in JS
            if hasattr(st, "iframe"):
                st.iframe(html, height=500)
            else:
                components.html(html, height=500, scrolling=True)
        else:
            st.info("The source clip is not available in this session. Upload it again to play it here.")


# ---------------------------------------------------------------- replay
def site_map(upto: int):
    f = frames[upto]
    here, cur = f.telemetry.zone, f.telemetry
    fig = go.Figure()
    shapes = [dict(type="rect", x0=-118, y0=-122, x1=122, y1=136, layer="below", fillcolor="#F0FDF4",
                   line=dict(color="#86EFAC", width=2, dash="dot")),
              dict(type="line", x0=-140, y0=152, x1=150, y1=152, layer="below", line=dict(color="#E2E8F0", width=16))]
    zs = list(ZONES)
    xs, ys = [ZONES[z][0] for z in zs], [ZONES[z][1] for z in zs]
    fig.add_trace(go.Scatter(
        x=xs, y=ys, mode="markers", hoverinfo="text", showlegend=False,
        hovertext=[f"{z}{' (restricted)' if z in RESTRICTED_ZONES else ''}" for z in zs],
        marker=dict(symbol="square", size=[40 if z == here else 32 for z in zs],
                    color=["#FEE2E2" if z in RESTRICTED_ZONES else "#E0E7FF" for z in zs],
                    line=dict(width=[3 if z == here else 1.5 for z in zs],
                              color=["#2563EB" if z == here else "#F87171" if z in RESTRICTED_ZONES else "#A5B4FC"
                                     for z in zs]))))
    fig.add_trace(go.Scatter(x=xs, y=ys, mode="text", text=[ZONE_ICON.get(z, "") for z in zs], textfont=dict(size=16),
                             showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=xs, y=[y + 22 if z == "perimeter road" else y - 22 for z, y in zip(zs, ys)], mode="text",
                             text=zs, showlegend=False, hoverinfo="skip",
                             textfont=dict(size=11, color=["#1D4ED8" if z == here else "#334155" for z in zs])))
    # site sensors: grey when idle, coloured by verdict when they tripped within 5 min of this frame
    near = {}
    for e in sensor_evs:
        if abs(e.ts - f.ts) <= timedelta(minutes=5):
            near[e.zone] = e
    if sensor_evs:
        sz = [z for z in SENSORS if z in ZONES]
        fig.add_trace(go.Scatter(
            x=[ZONES[z][0] + 21 for z in sz], y=[ZONES[z][1] + 15 for z in sz], mode="markers", showlegend=False,
            marker=dict(symbol="circle", size=[16 if z in near else 10 for z in sz],
                        color=[VERDICT[near[z].verdict][1] if z in near else "#CBD5E1" for z in sz],
                        line=dict(width=2, color="#fff")),
            hovertext=[f"📡 {z}: {', '.join(SENSORS[z])}" + (f"<br>{near[z].label}: {near[z].verdict_text}" if z in near else "")
                       for z in sz], hoverinfo="text"))
    me = cur.drone_id
    path = [p for p in frames[max(0, upto - 30):upto + 1] if p.telemetry.drone_id == me][-15:]
    fig.add_trace(go.Scatter(x=[p.telemetry.x for p in path], y=[p.telemetry.y for p in path], mode="lines",
                             line=dict(color="#7C3AED", width=2, dash="dot"), showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=[cur.x], y=[cur.y], mode="markers+text", text=["🛸"], textposition="top right",
                             marker=dict(size=16, color="#7C3AED", symbol="diamond", line=dict(width=2, color="#fff")),
                             showlegend=False, hovertext=f"{cur.drone_id} · {cur.altitude_m:.0f} m · {cur.battery_pct:.0f}%",
                             hoverinfo="text"))
    fig.update_layout(height=400, margin=dict(l=0, r=0, t=0, b=0), shapes=shapes,
                      xaxis=dict(visible=False, range=[-145, 155]),
                      yaxis=dict(visible=False, scaleanchor="x", range=[-135, 185]),
                      plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
    return fig


IDX = f"replay:{source}"       # the slider widget
CUR = f"replay_cur:{source}"   # the frame on screen; the slider follows it, so a Pause click racing the timer
PLAY = "replay_playing"        # cannot leave the slider one frame ahead of the content
st.session_state.setdefault(PLAY, False)


def toggle_play() -> None:
    if not st.session_state[PLAY] and st.session_state.get(CUR, 1) >= len(frames):
        st.session_state[CUR] = 1  # at the end: play again from the start
    st.session_state[PLAY] = not st.session_state[PLAY]


def on_slide() -> None:
    st.session_state[CUR] = st.session_state[IDX]


def replay_view() -> None:
    total = len(frames)
    cur = st.session_state.get(CUR, 1)
    if not 1 <= cur <= total:
        cur = 1
    if st.session_state[PLAY] and total > 1:
        if cur + 1 > total:
            st.session_state[PLAY] = False
            st.rerun()  # whole app: stops the timer and resets the Play button
        cur += 1
    st.session_state[CUR] = st.session_state[IDX] = cur
    i = (st.slider("Frame", 1, total, key=IDX, format="%d", on_change=on_slide) if total > 1 else 1) - 1
    f, r = frames[i], results[i]
    t = f.telemetry
    a, b = st.columns([2, 3], gap="large")
    with a:
        st.plotly_chart(site_map(i), width="stretch", key="sitemap", config={"displayModeBar": False})
        m = st.columns(3)
        m[0].metric("Time", f.ts.strftime("%H:%M"))
        m[1].metric("Altitude", f"{t.altitude_m:.0f} m")
        m[2].metric("Battery", f"{t.battery_pct:.0f}%")
        st.caption(f"**{t.drone_id}** · zone **{t.zone}** · lat {t.lat:.5f}, lon {t.lon:.5f} · heading {t.heading_deg:.0f}°")
    with b:
        st.markdown(f"#### 🎞️ Frame {f.frame_id} of {total}")
        objs = "".join(f"<span class='obj' style='--c:{CAT_COLOR.get(d.category, '#64748B')}'>{CAT_ICON.get(d.category, '')} "
                       f"<b>{esc(d.label)}</b> · {esc(d.action or 'seen')} · {d.confidence:.2f}</span>" for d in r.detections)
        offset = f"<span class='chip'>🎥 video {esc(str(f.meta['t']))}</span>" if f.meta.get("t") else ""
        st.markdown(f"<div class='frame-card'><span class='chip'>🕒 {f.ts:%H:%M}</span><span class='chip'>📍 {esc(t.zone)}</span>"
                    f"<span class='chip'>🛸 {esc(t.drone_id)}</span>{offset}<div class='desc'>{esc(f.description)}</div>"
                    f"{objs or '<span class=muted>Nothing detected.</span>'}</div>", unsafe_allow_html=True)
        if r.detections:
            with st.expander("Detection details"):
                st.dataframe(pd.DataFrame([{"object": d.label, "category": d.category, "type": d.obj_type, "color": d.color,
                                            "make": d.make, "action": d.action, "conf": d.confidence} for d in r.detections]),
                             hide_index=True, width="stretch")
        st.markdown("**Agent log**")
        st.markdown("".join(log_html(f.ts, msg) for msg in r.logs) or "<span class='muted'>(no change)</span>",
                    unsafe_allow_html=True)
        st.markdown("**Alerts raised on this frame**")
        for al in r.alerts or []:
            st.markdown(alert_card(al), unsafe_allow_html=True)
        if not r.alerts:
            st.markdown("<span class='muted'>None.</span>", unsafe_allow_html=True)
        so_far = sum(x.ts <= f.ts for x in alerts)
        known = sum(e.first_seen <= f.ts for e in agent.tracker.entities.values())
        st.caption(f"Context so far: {so_far} alert{'s' if so_far != 1 else ''}, {known} object{'s' if known != 1 else ''} known.")


with TAB["▶️ Frame replay"]:
    if len(frames) > 1:
        p1, p2, _ = st.columns([1, 1.4, 5])
        p1.button("⏸ Pause" if st.session_state[PLAY] else "▶ Play", on_click=toggle_play, type="primary", width="stretch")
        speed = p2.select_slider("Speed", ["slow", "normal", "fast"], value="normal", label_visibility="collapsed")
        every = {"slow": 2.0, "normal": 1.0, "fast": 0.5}[speed]
    else:
        every = None
    st.fragment(run_every=every if st.session_state[PLAY] else None)(replay_view)()

# ---------------------------------------------------------------- sensors
if sensor_evs:
    with TAB["📡 Sensors + drone"]:
        st.caption("A door contact or motion detector alone cannot tell a burglar from a fox, and the drone only sees where "
                   "it is. Every trip is matched with the drone's view of the same zone within 2 minutes, and the verdict "
                   "decides the alert. Rules stay deterministic: no LLM in this step.")
        counts = Counter(e.verdict for e in sensor_evs)
        for col, v in zip(st.columns(4), ["confirmed", "unverified", "clear", "animal"]):
            icon, colr, label = VERDICT[v]
            col.markdown(f"<div class='vcard' style='--c:{colr}'><div class='n'>{icon} {counts[v]:,}</div>"
                         f"<div class='l'>{label}</div></div>", unsafe_allow_html=True)

        sec("🗺️ Sensor trips vs drone views, per zone")
        sz = [z for z in SENSORS if z in ZONES]
        looks = [p for p in frames if p.telemetry.zone in SENSORS]
        Trace = go.Scattergl if len(looks) > 3000 else go.Scatter
        fig = go.Figure(Trace(x=[p.ts for p in looks], y=[p.telemetry.zone for p in looks], mode="markers",
                              name="🛸 drone frame", marker=dict(size=7, color="#C7D2FE", line=dict(width=0)),
                              hovertext=[p.description for p in looks], hoverinfo="text+x"))
        for v in ["confirmed", "unverified", "clear", "animal"]:
            evs = [e for e in sensor_evs if e.verdict == v]
            if evs:
                fig.add_trace(go.Scatter(
                    x=[e.ts for e in evs], y=[e.zone for e in evs], mode="markers", name=f"{VERDICT[v][0]} {VERDICT[v][2]}",
                    marker=dict(size=15, color=VERDICT[v][1], symbol=["square" if e.kind == "door" else "circle" for e in evs],
                                line=dict(width=2, color="#fff")),
                    hovertext=[f"{e.label}: {e.verdict_text}" for e in evs], hoverinfo="text+x"))
        fig.update_layout(template="plotly_white", height=150 + 48 * len(sz), margin=dict(l=0, r=0, t=30, b=0),
                          yaxis=dict(categoryorder="array", categoryarray=sz[::-1], title=None), xaxis_title=None,
                          legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0), plot_bgcolor="#fff",
                          paper_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        st.caption("Squares are door contacts, circles are motion detectors; light dots are the drone's frames in that zone.")

        sec("📋 Every trip and what the agent decided", len(sensor_evs))
        by_trip = {(a.sensor, a.ts): a for a in alerts if a.sensor}
        rows = []
        for e in sensor_evs:
            al = by_trip.get((e.sensor, e.ts))
            rows.append({"time": e.ts.strftime("%H:%M"), "zone": e.zone, "sensor": e.kind, "reported": e.what,
                         "verdict": f"{VERDICT[e.verdict][0]} {VERDICT[e.verdict][2]}", "drone saw": e.detail,
                         "frame": str(e.frame_id or "–"), "alert": f"{al.severity} · {al.rule}" if al else "logged only"})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=min(420, 38 + 35 * len(rows)))
        with st.expander("Fusion rules (deterministic)"):
            st.markdown("""
| Sensor (after hours) | Drone sees a person or moving vehicle | Only an animal | Nobody | Drone not there within 2 min |
|---|---|---|---|---|
| **Door contact** | 🔴 CRITICAL break-in confirmed | 🟠 HIGH someone may be inside | 🟠 HIGH someone may be inside | 🟠 HIGH fly the drone there |
| **Motion detector** | logged (the drone's own rules alert on the subject) | logged as explained | logged as a false trip; the 3rd in a day raises 🔵 WARNING check the sensor | 🟡 MEDIUM fly the drone there |

During business hours (07:00-19:00) trips are logged only, since staff open doors all day.
""")

# ---------------------------------------------------------------- index
with TAB["🗂️ Index search"]:
    st.caption("Every frame is stored in SQLite with telemetry, detections (one row per object) and an FTS5 full-text index.")
    q1, q2, q3, q4 = st.columns(4)
    obj = q1.text_input("Object (truck, person, Ford, van…)", "truck")
    color = q2.selectbox("Color", ["", "blue", "white", "red", "black", "silver", "grey"])
    zone = q3.selectbox("Zone", [""] + list(ZONES))
    trange = q4.slider("Time", 0, 24, (0, 24), format="%d:00")
    start, end = DAY + timedelta(hours=trange[0]), DAY + timedelta(hours=trange[1]) - timedelta(seconds=1)
    rows = agent.index.query_detections(obj=obj or None, color=color or None, zone=zone or None, start=start, end=end)
    sec("🔎 Detections", len(rows))
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=320)
    sec("📝 Full-text search over frame descriptions")
    txt = st.text_input("Search", "gate")
    if txt:
        st.dataframe(pd.DataFrame(agent.index.query_frames(text=txt, start=start, end=end)), hide_index=True,
                     width="stretch", height=260)
    if sensor_evs:
        with st.expander("Sensor trips table"):
            st.dataframe(pd.DataFrame(agent.index.sensor_events()), hide_index=True, width="stretch")
    with st.expander("Raw frames table"):
        st.dataframe(pd.DataFrame(agent.index.frames()), hide_index=True, width="stretch")

# ---------------------------------------------------------------- Q&A
with TAB["💬 Ask the agent"]:
    st.caption("Ask follow-up questions. The agent answers from its entity memory, alert history, sensor trips and the frame index.")
    examples = ["What objects were in the video?" if video else "What objects were seen?", "Show all truck events",
                "How many times did the blue Ford F150 enter?", "Any alerts at night?", "What happened at 00:01?",
                "When was the person in black hoodie seen?", "Where was the drone at 12:00?", "Show incidents"]
    if sensor_evs:
        examples += ["Show sensor events", "Was the garage door opened?", "Any motion at the back fence?",
                     "Show critical alerts"]
    cols = st.columns(4)
    for k, ex in enumerate(examples):
        if cols[k % 4].button(ex, width="stretch"):
            st.session_state.setdefault("chat", []).append(("user", ex))
            st.session_state["chat"].append(("assistant", agent.ask(ex).text))
    key = gemini_key()
    use_llm = st.toggle("Use Gemini reasoning for open questions", value=bool(key), disabled=not key,
                        help="Rule-based router answers first; Gemini answers anything it can't, grounded on the agent's memory.")
    if prompt := st.chat_input("Ask the security agent…"):
        st.session_state.setdefault("chat", []).append(("user", prompt))
        ans = agent.ask(prompt)
        text = ans.text
        if use_llm and key and (ans.intent in ("fallback", "search") or prompt.lower().startswith(("why", "should", "what should", "is ", "explain", "recommend"))):
            try:
                text = "🤖 " + llm_answer(key, prompt, agent.context())
            except GeminiError as e:
                text = f"{ans.text}\n\n_(Gemini unavailable: {e})_"
        st.session_state["chat"].append(("assistant", text))
    for role, msg in st.session_state.get("chat", [])[-20:]:
        with st.chat_message(role, avatar="🧑" if role == "user" else "🛸"):
            st.markdown(msg)

# ---------------------------------------------------------------- arch
with TAB["🏗️ How it works"]:
    st.image(str(Path(__file__).parent / "docs" / "architecture.png"), width=820)
    st.markdown("""
- **Perception** turns a frame into structured objects (type, colour, make/model, outfit, action): a lexical parser for text frames, Gemini for real video. Both return the same `Detection`, so YOLO can slot in later without touching anything downstream.
- **Entity tracker** gives the agent memory across the whole video. It knows the F150 at 17:40 is the same truck as at 08:15, and that tonight's hooded person was flagged at midnight. Two identical objects in one frame stay two entities, and an anonymous "person" that fits two candidates is not guessed.
- **Rules** are small, ordered, deterministic functions with per-entity cooldowns: intrusion, tampering, returning suspect, loitering, night presence, repeat vehicle, after-hours vehicle, low battery, altitude band. Each alert carries a recommendation and simulated drone commands (spotlight, siren, follow, return to dock).
- **Sensor fusion**: door contacts and motion detectors are checked against the drone's view of the same zone within 2 minutes. A door opening with a person in view is a confirmed break-in; a trip the drone did not see sends the drone to look; a motion sensor that keeps tripping with nothing in view is flagged for maintenance.
- **Multi-drone**: every frame and alert has a `drone_id`. An intruder seen by two drones is one entity and one incident; battery and altitude alerts are per drone.
- **Per-site tuning**: thresholds live in a per-site `SiteConfig` (loitering minutes, repeat-vehicle entries, cooldown scale). Operators mark incidents as false alarms, and the agent suggests which setting to change.
- **Index** is one row per frame plus one row per detected object (and one per sensor trip), queryable by time, object, attribute, zone, drone or full text.
- **Scale path**: per-drone streams (Kafka/MQTT) feed stateless perception workers (YOLO gating the VLM) and a shared entity store (Redis). Storage moves to Postgres/Timescale with pgvector for CLIP embeddings, raw frames go to object storage, and summaries roll up hierarchically (minute, hour, day) so LLM context stays bounded.
""")

st.markdown("<div class='foot'>Drone Security Analyst Agent · prototype · alerts are deterministic rules; "
            "Gemini only describes video and answers open questions</div>", unsafe_allow_html=True)
