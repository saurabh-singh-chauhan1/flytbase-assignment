"""Streamlit dashboard for the Drone Security Analyst Agent."""
from __future__ import annotations

import json
import time
from datetime import timedelta
from html import escape as esc
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from drone_agent import SecurityAgent, parse_custom_frames, random_day, scripted_day
from drone_agent.rules import SiteConfig
from drone_agent.simulator import DAY, RESTRICTED_ZONES, ZONES
from drone_agent.vlm import GeminiError, VLMAnalyzer, describe_video, llm_answer, video_to_frames
from video_player import frame_items, player_html, youtube_id

DEMO_VIDEO = Path(__file__).parent / "data" / "demo_video.json"


def gemini_key() -> str | None:
    try:
        return st.secrets.get("GEMINI_API_KEY") or None
    except Exception:
        return None


st.set_page_config(page_title="Drone Security Analyst Agent", page_icon="🛸", layout="wide")

SEV_COLOR = {"CRITICAL": "#DC2626", "HIGH": "#EA580C", "MEDIUM": "#CA8A04", "WARNING": "#0284C7", "INFO": "#64748B"}
CAT_COLOR = {"vehicle": "#2563EB", "person": "#F97316", "animal": "#16A34A"}
KPI_COLORS = ["#2563EB", "#7C3AED", "#0891B2", "#EA580C", "#DB2777", "#DC2626", "#16A34A"]
st.markdown("""
<style>
.block-container {padding-top: 3.4rem;}
section[data-testid="stSidebar"] {background: linear-gradient(180deg, #E8F0FF 0%, #F4F7FD 55%, #FFFFFF 100%);}
.hero {background: linear-gradient(110deg, #1D4ED8 0%, #4F46E5 55%, #0EA5E9 100%); color: #fff; border-radius: 16px;
       padding: 1.1rem 1.5rem; margin-bottom: .9rem; box-shadow: 0 8px 24px rgba(37, 99, 235, .25);}
.hero h1 {color: #fff; font-size: 2rem; margin: 0; padding: 0;}
.hero .sub {opacity: .92; font-size: .98rem; margin-top: .15rem;}
.hero .badge {display: inline-block; background: rgba(255,255,255,.18); border: 1px solid rgba(255,255,255,.35);
              border-radius: 999px; padding: .1rem .7rem; font-size: .82rem; margin-right: .4rem; margin-top: .5rem;}
.summary {background: #fff; border: 1px solid #E2E8F0; border-left: 5px solid #2563EB; padding: .8rem 1.1rem;
          border-radius: 12px; font-size: 1rem; box-shadow: 0 2px 8px rgba(15, 23, 42, .05); margin-bottom: .6rem;}
.summary.video {border-left-color: #7C3AED;}
.st-key-kpis [data-testid="stMetric"] {background: #fff; border: 1px solid #E2E8F0; border-top: 4px solid var(--k, #2563EB);
          border-radius: 12px; padding: .55rem .8rem; box-shadow: 0 2px 8px rgba(15, 23, 42, .05);}
""" + "".join(f'.st-key-kpis [data-testid="stColumn"]:nth-child({k + 1}) [data-testid="stMetric"] {{--k: {c};}}'
              for k, c in enumerate(KPI_COLORS)) + """
.alert-card {border-left: 5px solid var(--c); background: color-mix(in srgb, var(--c) 7%, #fff); border-radius: 10px;
             padding: .6rem .85rem; margin-bottom: .5rem; box-shadow: 0 1px 4px rgba(15, 23, 42, .05);}
.alert-card .t {color: #64748B; font-size: .8rem;}
.alert-card .sev {display: inline-block; background: var(--c); color: #fff; border-radius: 6px; padding: 0 .45rem;
                  font-size: .75rem; font-weight: 700; margin-right: .35rem; letter-spacing: .02em;}
.alert-card .rec {color: #334155; font-size: .84rem; margin-top: .2rem;}
.alert-card .act {color: #4338CA; font-size: .82rem; margin-top: .1rem;}
.log-line {font-family: ui-monospace, Consolas, monospace; font-size: .84rem; padding: .12rem 0; color: #1E293B;
           border-bottom: 1px dashed #E2E8F0;}
.stTabs [data-baseweb="tab-list"] {gap: .3rem;}
.stTabs [data-baseweb="tab"] {background: #EEF2FA; border-radius: 10px 10px 0 0; padding: .4rem .9rem;}
.stTabs [aria-selected="true"] {background: #fff; box-shadow: 0 -2px 0 #2563EB inset;}
h3 {color: #1E293B;}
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
TUNE = {"loitering": "raise `loiter_min`", "repeat_vehicle": "raise `repeat_visits`"}


@st.cache_resource(show_spinner=False)
def build(source: str, n: int, seed: int, custom: str, video_json: str = "", start_hhmm: str = "23:58",
          drones: int = 1, cfg: SiteConfig = SiteConfig()) -> tuple[SecurityAgent, list, float]:
    analyzer = None
    if source == "Scripted day (curated)":
        frames = scripted_day()
    elif source == "Random day (scale test)":
        frames = random_day(n, seed, drones=drones)
    elif source == "Real video (Gemini VLM)":
        h, m = map(int, start_hhmm.split(":"))
        frames = video_to_frames(json.loads(video_json), DAY.replace(hour=h, minute=m))
        analyzer = VLMAnalyzer()
    else:
        frames = parse_custom_frames(custom)
    agent = SecurityAgent(analyzer=analyzer, config=cfg)
    t0 = time.perf_counter()
    results = agent.run(frames)
    return agent, results, time.perf_counter() - t0


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("## 🛸 Drone Security Agent")
    st.caption("Docked drone · fixed property · simulated feed")
    source = st.radio("Feed", ["Scripted day (curated)", "Real video (Gemini VLM)", "Random day (scale test)",
                               "Custom frames (your input)"])
    n, seed, custom, video_json, start_hhmm, drones = 0, 0, "", "", "23:58", 1
    if source == "Real video (Gemini VLM)":
        if "video" not in st.session_state and DEMO_VIDEO.exists():
            st.session_state["video"] = json.loads(DEMO_VIDEO.read_text())
        st.caption("Gemini watches the clip and writes frame descriptions + objects; the agent does the rest.")
        yt = st.text_input("YouTube URL", placeholder="https://www.youtube.com/watch?v=…")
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
    if source == "Custom frames (your input)":
        preset = st.selectbox("Scenario", list(PRESETS), help="Start from a ready-made scenario, then edit the lines.")
        custom = st.text_area("Frames", PRESETS[preset], height=260, key=f"custom:{preset}",
                              help="One line per frame, in any order: they are sorted by time within one day.")
    st.divider()
    st.caption("Pipeline: simulator → analyzer → entity tracker → rules → SQLite/FTS5 index → Q&A")

try:
    agent, results, elapsed = build(source, n, int(seed), custom, video_json, start_hhmm, drones)
except ValueError as e:
    st.error(str(e))
    st.stop()

frames = agent.frames
alerts = agent.alerts
multi = len(agent.drones) > 1


def drone_tag(a) -> str:
    return f" · {a.drone_id}" if multi else ""


def actions_html(a) -> str:
    return f"<div class='act'>🛸 drone (simulated): {esc(' · '.join(a.actions))}</div>" if a.actions else ""


def alert_card(a, meta: str = "") -> str:
    col = SEV_COLOR[a.severity]
    head = f"<span class='t'>{meta}</span><br>" if meta else ""
    return (f"<div class='alert-card' style='--c:{col}'>{head}<span class='sev'>{a.severity}</span>{esc(a.message)}"
            f"<div class='rec'>→ {esc(a.recommendation)}</div>{actions_html(a)}</div>")


if not frames:
    st.warning("No frames to process.")
    st.stop()

# ---------------------------------------------------------------- header
video = st.session_state.get("video") if source == "Real video (Gemini VLM)" else None
drone_txt = ", ".join(agent.drones)
st.markdown(
    f"<div class='hero'><h1>🛸 Drone Security Analyst Agent</h1>"
    f"<div class='sub'>Turns drone telemetry and video into logged events, real-time alerts and a searchable memory of the day.</div>"
    f"<span class='badge'>Feed: {esc(source)}</span><span class='badge'>{esc(drone_txt)}</span>"
    f"<span class='badge'>{frames[0].ts:%H:%M}–{frames[-1].ts:%H:%M}</span></div>", unsafe_allow_html=True)
if video:
    st.markdown(f"<div class='summary video'>🎥 <b>AI video summary ({esc(video.get('model', 'Gemini'))}):</b> "
                f"{esc(video['summary'])}</div>", unsafe_allow_html=True)
st.markdown(f"<div class='summary'>🧠 <b>Agent summary:</b> {esc(agent.summary())}</div>", unsafe_allow_html=True)
incidents = agent.incidents()
with st.container(key="kpis"):
    c = st.columns(7)
    c[0].metric("Frames indexed", f"{len(frames):,}")
    c[1].metric("Detections", f"{sum(len(r.detections) for r in results):,}")
    c[2].metric("Unique objects", len(agent.tracker.entities))
    c[3].metric("Alerts", f"{len(alerts):,}")
    c[4].metric("Incidents", f"{len(incidents):,}", help="Alerts about the same object (or the drone) less than 45 min apart form one incident.")
    c[5].metric("Critical", sum(a.severity == "CRITICAL" for a in alerts))
    c[6].metric("ms per frame", f"{elapsed * 1000 / len(frames):.2f}")

tabs = ["📊 Overview", "▶️ Frame replay", "🗂️ Index search", "💬 Ask the agent", "🏗️ How it works"]
if video:
    tabs.insert(1, "🎬 Video + detections")
tab_objs = st.tabs(tabs)
tab_over, tab_replay, tab_index, tab_ask, tab_arch = [tab_objs[k] for k in ([0, 2, 3, 4, 5] if video else range(5))]

# ---------------------------------------------------------------- overview
with tab_over:
    left, right = st.columns([3, 2])
    with left:
        st.subheader("Alerts")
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
                                    f"{TUNE.get(rule, 'raise `cooldown_scale`')} in this site's `SiteConfig`.")
                    if fa.empty:
                        st.caption("Feedback is kept for this session. False alarms are counted per rule, with the setting to change.")
        shown = [a for a in alerts if a.severity in sev_filter] if view == "All alerts" else []
        if view == "All alerts" and not shown:
            st.info("No alerts at this severity.")
        for a in shown[:200]:
            st.markdown(alert_card(a, f"{a.ts:%H:%M} · frame {a.frame_id}{drone_tag(a)} · {a.rule}"), unsafe_allow_html=True)
    with right:
        st.subheader("Event log")
        box = st.container(height=520)
        for ts, msg in agent.logs[-500:]:
            box.markdown(f"<div class='log-line'>{esc(msg)}</div>", unsafe_allow_html=True)

    st.subheader("Activity timeline")
    det_rows = agent.index.query_detections(limit=100000)
    if det_rows:
        df = pd.DataFrame(det_rows)
        df["ts"] = pd.to_datetime(df["ts"])
        names = {eid: e.label for eid, e in agent.tracker.entities.items()}
        df["label"] = df["entity_id"].map(names).fillna(df["label"])
        fig = px.scatter(df, x="ts", y="label", color="category", hover_data=["zone", "action", "frame_id"],
                         color_discrete_map=CAT_COLOR, template="plotly_white")
        fig.update_traces(marker=dict(size=9, line=dict(width=1, color="#fff")))
        # one line per alert, added in a single call (add_vline per alert is quadratic: minutes on a 20k-frame day)
        lines = [dict(type="line", xref="x", yref="paper", x0=a.ts, x1=a.ts, y0=0, y1=1, opacity=.45,
                      line=dict(color=SEV_COLOR[a.severity], width=1.5)) for a in alerts]
        fig.update_layout(shapes=lines, height=max(300, 26 * df["label"].nunique() + 150), margin=dict(l=0, r=0, t=40, b=0),
                          yaxis_title=None, xaxis_title=None, legend_title=None,
                          legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
                          plot_bgcolor="#fff", paper_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig, width="stretch")

    st.subheader("Tracked objects (entity memory)")
    ents = [{"id": e.entity_id, "object": e.label, "category": e.category, "first seen": e.first_seen.strftime("%H:%M"),
             "last seen": e.last_seen.strftime("%H:%M"), "frames": len(e.sightings), "entries": e.entries,
             "visits": e.visits, "zones": ", ".join(e.zones), "flagged": "⚠️" if e.flagged else ""}
            for e in agent.tracker.entities.values()]
    st.dataframe(pd.DataFrame(ents), hide_index=True, width="stretch")

# ---------------------------------------------------------------- video + detections
if video:
    with tab_objs[1]:
        yt_id = youtube_id(str(video.get("source", "")))
        vf = st.session_state.get("video_file")
        if yt_id or vf:
            st.caption("Play the clip: the panel shows what the agent saw at that moment (Gemini's description, the objects, "
                       "the agent log and any alert). Marks under the video are Gemini's frames; red ones raised an alert.")
            html = player_html(frame_items(frames, results, SEV_COLOR), youtube=yt_id,
                               video_bytes=vf[0] if vf else None, mime=vf[1] if vf else "video/mp4")
            # st.iframe replaces components.html in newer Streamlit; the frame data is JSON-escaped and HTML-escaped in JS
            if hasattr(st, "iframe"):
                st.iframe(html, height=440)
            else:
                components.html(html, height=440, scrolling=True)
        else:
            st.info("The source clip is not available in this session. Upload it again to play it here.")


# ---------------------------------------------------------------- replay
def site_map(upto: int):
    fig = go.Figure()
    here = frames[upto].telemetry.zone
    for z, (x, y) in ZONES.items():
        restricted = z in RESTRICTED_ZONES
        fig.add_trace(go.Scatter(x=[x], y=[y], mode="markers+text", text=[z], textposition="top center",
                                 textfont=dict(color="#334155", size=12),
                                 marker=dict(size=34 if z == here else 26, symbol="square",
                                             color="#FCA5A5" if restricted else "#CBD5E1",
                                             line=dict(width=3 if z == here else 1, color="#2563EB" if z == here else "#fff")),
                                 showlegend=False, hoverinfo="text"))
    me = frames[upto].telemetry.drone_id
    path = [f for f in frames[max(0, upto - 30):upto + 1] if f.telemetry.drone_id == me][-15:]
    fig.add_trace(go.Scatter(x=[f.telemetry.x for f in path], y=[f.telemetry.y for f in path], mode="lines",
                             line=dict(color="#2563EB", width=2, dash="dot"), showlegend=False, hoverinfo="skip"))
    cur = frames[upto].telemetry
    fig.add_trace(go.Scatter(x=[cur.x], y=[cur.y], mode="markers", marker=dict(size=18, color="#7C3AED", symbol="diamond",
                                                                               line=dict(width=2, color="#fff")),
                             showlegend=False, hovertext=f"{cur.drone_id} · {cur.altitude_m:.0f} m · {cur.battery_pct:.0f}%"))
    fig.update_layout(height=380, margin=dict(l=0, r=0, t=0, b=0), xaxis=dict(visible=False), yaxis=dict(visible=False, scaleanchor="x"),
                      plot_bgcolor="#F8FAFF", paper_bgcolor="rgba(0,0,0,0)")
    return fig


IDX = f"replay:{source}"
PLAY = "replay_playing"
st.session_state.setdefault(PLAY, False)


def toggle_play() -> None:
    if not st.session_state[PLAY] and st.session_state.get(IDX, 1) >= len(frames):
        st.session_state[IDX] = 1  # at the end: play again from the start
    st.session_state[PLAY] = not st.session_state[PLAY]


def replay_view() -> None:
    total = len(frames)
    if not 1 <= st.session_state.get(IDX, 1) <= total:
        st.session_state[IDX] = 1
    if st.session_state[PLAY] and total > 1:
        nxt = st.session_state[IDX] + 1
        if nxt > total:
            st.session_state[PLAY] = False
            st.rerun()  # whole app: stops the timer and resets the Play button
        st.session_state[IDX] = nxt
    i = (st.slider("Frame", 1, total, key=IDX, format="%d") if total > 1 else 1) - 1
    f, r = frames[i], results[i]
    a, b = st.columns([2, 3])
    with a:
        st.plotly_chart(site_map(i), width="stretch", key="sitemap", config={"displayModeBar": False})
        t = f.telemetry
        m = st.columns(3)
        m[0].metric("Time", f.ts.strftime("%H:%M"))
        m[1].metric("Altitude", f"{t.altitude_m:.0f} m")
        m[2].metric("Battery", f"{t.battery_pct:.0f}%")
        st.caption(f"**{t.drone_id}** · zone **{t.zone}** · lat {t.lat:.5f}, lon {t.lon:.5f} · heading {t.heading_deg:.0f}°")
    with b:
        st.markdown(f"#### 🎞️ Frame {f.frame_id} of {total}")
        st.markdown(f"> {f.description}")
        if f.meta.get("t"):
            st.caption(f"Video offset {f.meta['t']} · described by Gemini")
        st.markdown("**Detections**")
        if r.detections:
            st.dataframe(pd.DataFrame([{"object": d.label, "category": d.category, "type": d.obj_type, "color": d.color,
                                        "make": d.make, "action": d.action, "conf": d.confidence} for d in r.detections]),
                         hide_index=True, width="stretch")
        else:
            st.caption("Nothing detected.")
        st.markdown("**Agent log**")
        for msg in r.logs or ["(no change)"]:
            st.markdown(f"<div class='log-line'>{esc(msg)}</div>", unsafe_allow_html=True)
        st.markdown("**Alerts raised on this frame**")
        for al in r.alerts or []:
            st.markdown(alert_card(al), unsafe_allow_html=True)
        if not r.alerts:
            st.caption("None.")
        so_far = sum(x.frame_id <= f.frame_id for x in alerts)
        known = sum(e.first_seen <= f.ts for e in agent.tracker.entities.values())
        st.caption(f"Context so far: {so_far} alerts, {known} objects known.")


with tab_replay:
    if len(frames) > 1:
        p1, p2, _ = st.columns([1, 1.4, 5])
        p1.button("⏸ Pause" if st.session_state[PLAY] else "▶ Play", on_click=toggle_play, type="primary", width="stretch")
        speed = p2.select_slider("Speed", ["slow", "normal", "fast"], value="normal", label_visibility="collapsed")
        every = {"slow": 2.0, "normal": 1.0, "fast": 0.5}[speed]
    else:
        every = None
    st.fragment(run_every=every if st.session_state[PLAY] else None)(replay_view)()

# ---------------------------------------------------------------- index
with tab_index:
    st.caption("Every frame is stored in SQLite with telemetry, detections (one row per object) and an FTS5 full-text index.")
    q1, q2, q3, q4 = st.columns(4)
    obj = q1.text_input("Object (truck, person, Ford, van…)", "truck")
    color = q2.selectbox("Color", ["", "blue", "white", "red", "black", "silver", "grey"])
    zone = q3.selectbox("Zone", [""] + list(ZONES))
    trange = q4.slider("Time", 0, 24, (0, 24), format="%d:00")
    start, end = DAY + timedelta(hours=trange[0]), DAY + timedelta(hours=trange[1]) - timedelta(seconds=1)
    rows = agent.index.query_detections(obj=obj or None, color=color or None, zone=zone or None, start=start, end=end)
    st.markdown(f"**{len(rows)} detections**")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=320)
    st.markdown("**Full-text search over frame descriptions**")
    txt = st.text_input("Search", "gate")
    if txt:
        st.dataframe(pd.DataFrame(agent.index.query_frames(text=txt, start=start, end=end)), hide_index=True,
                     width="stretch", height=260)
    with st.expander("Raw frames table"):
        st.dataframe(pd.DataFrame(agent.index.frames()), hide_index=True, width="stretch")

# ---------------------------------------------------------------- Q&A
with tab_ask:
    st.caption("Ask follow-up questions. The agent answers from its entity memory, alert history and the frame index.")
    examples = ["What objects were in the video?", "Show all truck events", "How many times did the blue Ford F150 enter?",
                "Any alerts at night?", "What happened at 00:01?", "When was the person in black hoodie seen?",
                "Where was the drone at 12:00?", "Show incidents"]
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
        with st.chat_message(role):
            st.markdown(msg)

# ---------------------------------------------------------------- arch
with tab_arch:
    st.image(str(Path(__file__).parent / "docs" / "architecture.png"), width=820)
    st.markdown("""
- **Perception** turns a frame into structured objects (type, colour, make/model, outfit, action): a lexical parser for text frames, Gemini for real video. Both return the same `Detection`, so YOLO can slot in later without touching anything downstream.
- **Entity tracker** gives the agent memory across the whole video. It knows the F150 at 17:40 is the same truck as at 08:15, and that tonight's hooded person was flagged at midnight. Two identical objects in one frame stay two entities, and an anonymous "person" that fits two candidates is not guessed.
- **Rules** are small, ordered, deterministic functions with per-entity cooldowns: intrusion, tampering, returning suspect, loitering, night presence, repeat vehicle, after-hours vehicle, low battery, altitude band. Each alert carries a recommendation and simulated drone commands (spotlight, siren, follow, return to dock).
- **Multi-drone**: every frame and alert has a `drone_id`. An intruder seen by two drones is one entity and one incident; battery and altitude alerts are per drone.
- **Per-site tuning**: thresholds live in a per-site `SiteConfig` (loitering minutes, repeat-vehicle entries, cooldown scale). Operators mark incidents as false alarms, and the agent suggests which setting to change.
- **Index** is one row per frame plus one row per detected object, queryable by time, object, attribute, zone, drone or full text.
- **Scale path**: per-drone streams (Kafka/MQTT) feed stateless perception workers (YOLO gating the VLM) and a shared entity store (Redis). Storage moves to Postgres/Timescale with pgvector for CLIP embeddings, raw frames go to object storage, and summaries roll up hierarchically (minute, hour, day) so LLM context stays bounded.
""")
