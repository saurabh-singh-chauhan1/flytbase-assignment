"""Synced player: the source clip plays on the left, and the panel on the right shows what the agent
saw at that moment (Gemini's description, the objects, the agent log and any alert raised).
Works with a YouTube link (YouTube IFrame API) or an uploaded clip (HTML5 video)."""
from __future__ import annotations

import base64
import json
import re

from drone_agent.vlm import _offset


def youtube_id(url: str) -> str | None:
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([\w-]{11})", url or "")
    return m.group(1) if m else None


def frame_items(frames, results, sev_color: dict) -> list[dict]:
    items, seen = [], 0
    for f, r in zip(frames, results):
        seen += len(r.alerts)
        items.append({
            "sec": _offset(f.meta.get("t", "0")), "t": f.meta.get("t", ""), "clock": f.ts.strftime("%H:%M:%S"),
            "frame": f.frame_id, "zone": f.telemetry.zone, "desc": f.description,
            "objs": [{"label": d.label, "action": d.action or "", "cat": d.category} for d in r.detections],
            "logs": r.logs,
            "alerts": [{"sev": a.severity, "msg": a.message, "rec": a.recommendation, "color": sev_color[a.severity]}
                       for a in r.alerts],
            "so_far": seen,
        })
    return items


def player_html(items: list[dict], youtube: str | None = None, video_bytes: bytes | None = None,
                mime: str = "video/mp4") -> str:
    src = {"yt": youtube}
    if not youtube and video_bytes:
        src["file"] = f"data:{mime};base64,{base64.b64encode(video_bytes).decode()}"
    data = json.dumps(items).replace("</", "<\\/")
    return TEMPLATE.replace("__DATA__", data).replace("__SRC__", json.dumps(src))


TEMPLATE = r"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
*{box-sizing:border-box} body{margin:0;font-family:"Source Sans Pro",system-ui,"Segoe UI",sans-serif;color:#0F172A;background:transparent}
.wrap{display:grid;grid-template-columns:minmax(300px,520px) 1fr;gap:16px;align-items:start}
.stage{background:#0F172A;border-radius:12px;overflow:hidden;aspect-ratio:16/9;box-shadow:0 4px 14px rgba(15,23,42,.18)}
.stage>div,.stage iframe,.stage video{width:100%;height:100%;display:block;border:0}
.strip{position:relative;height:30px;margin-top:10px;background:#EAF0FB;border-radius:8px}
.strip .tick{position:absolute;top:7px;width:9px;height:16px;margin-left:-4px;border-radius:3px;cursor:pointer;background:#94A3B8;opacity:.85}
.strip .tick.alert{background:var(--c);height:20px;top:5px;opacity:1}
.strip .tick.on{outline:2px solid #2563EB;outline-offset:1px}
.strip .head{position:absolute;top:0;bottom:0;width:2px;background:#2563EB}
.hint{font-size:12px;color:#64748B;margin-top:4px}
.panel{background:#fff;border:1px solid #E2E8F0;border-radius:12px;padding:12px 16px;min-height:300px;box-shadow:0 2px 8px rgba(15,23,42,.06)}
.now{display:flex;gap:8px;flex-wrap:wrap;align-items:center;font-size:13px;color:#475569}
.pill{background:#EEF4FF;color:#1D4ED8;border-radius:999px;padding:2px 10px;font-weight:600}
.pill.live{background:#DCFCE7;color:#15803D}
.desc{font-size:15px;margin:10px 0;padding-left:10px;border-left:3px solid #CBD5E1;color:#1E293B}
.h{font-size:12px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:#64748B;margin:10px 0 4px}
.chip{display:inline-block;border-radius:8px;padding:3px 9px;margin:0 6px 6px 0;font-size:13px;font-weight:600}
.chip.person{background:#FFF1E6;color:#C2410C}.chip.vehicle{background:#E8F0FF;color:#1D4ED8}.chip.animal{background:#E7F8EE;color:#15803D}
.chip small{font-weight:400;opacity:.8}
.log{font-family:ui-monospace,Consolas,monospace;font-size:12.5px;color:#334155}
.al{border-left:4px solid var(--c);background:color-mix(in srgb,var(--c) 9%,#fff);border-radius:8px;padding:7px 10px;margin-bottom:6px;font-size:13.5px}
.al b{color:var(--c)} .al .rec{color:#475569;font-size:12.5px;margin-top:2px}
.none{color:#94A3B8;font-size:13px}
</style></head><body>
<div class="wrap">
  <div><div class="stage" id="stage"><div id="yt"></div></div>
    <div class="strip" id="strip"><div class="head" id="head"></div></div>
    <div class="hint" id="hint">One mark per Gemini frame, coloured if it raised an alert. Click a mark to jump there.</div></div>
  <div class="panel" id="panel"></div>
</div>
<script>
const F = __DATA__, SRC = __SRC__;
const span = Math.max(10, (F.length ? F[F.length-1].sec : 0) + 5);
// before the player is ready (or if it cannot load), clicking a mark still shows that frame in the panel
let manual = null, ready = false, getT = () => manual || 0, seek = s => { manual = s; }, cur = -2;
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const strip = document.getElementById("strip"), head = document.getElementById("head"), panel = document.getElementById("panel");
F.forEach((f, k) => {
  const d = document.createElement("div"); d.className = "tick" + (f.alerts.length ? " alert" : "");
  if (f.alerts.length) d.style.setProperty("--c", f.alerts[0].color);
  d.style.left = (100 * f.sec / span) + "%"; d.title = f.t + " · " + f.desc; d.onclick = () => seek(f.sec);
  strip.appendChild(d); f.el = d;
});
function render(k, t) {
  F.forEach((f, j) => f.el.classList.toggle("on", j === k));
  if (k < 0) { panel.innerHTML = '<div class="now"><span class="pill">' + fmt(t) + '</span></div><p class="none">Press play: the agent\'s view of each moment appears here.</p>'; return; }
  const f = F[k];
  const objs = f.objs.length ? f.objs.map(o => '<span class="chip ' + o.cat + '">' + esc(o.label) + (o.action ? ' <small>' + esc(o.action) + '</small>' : '') + '</span>').join("") : '<span class="none">Nothing detected.</span>';
  const logs = (f.logs.length ? f.logs : ["(no change)"]).map(l => '<div class="log">' + esc(l) + '</div>').join("");
  const al = f.alerts.length ? f.alerts.map(a => '<div class="al" style="--c:' + a.color + '"><b>' + a.sev + '</b> ' + esc(a.msg) + '<div class="rec">→ ' + esc(a.rec) + '</div></div>').join("") : '<span class="none">No alert on this frame · ' + f.so_far + ' alert(s) so far</span>';
  panel.innerHTML = '<div class="now"><span class="pill live">▶ ' + esc(f.t) + '</span><span class="pill">frame ' + f.frame + '</span><span>' + esc(f.zone) + ' · ' + f.clock + '</span></div>'
    + '<div class="desc">' + esc(f.desc) + '</div><div class="h">Objects</div>' + objs
    + '<div class="h">Agent log</div>' + logs + '<div class="h">Alerts</div>' + al;
}
function fmt(t) { t = Math.floor(t); return String(Math.floor(t / 60)).padStart(2, "0") + ":" + String(t % 60).padStart(2, "0"); }
function tick() {
  const t = getT() || 0; let k = -1;
  for (let j = 0; j < F.length; j++) if (F[j].sec <= t + 0.3) k = j;
  head.style.left = Math.min(100, 100 * t / span) + "%";
  if (k !== cur) { cur = k; render(k, t); }
}
render(-1, 0); setInterval(tick, 250);
// the component is a srcdoc frame: it reports origin "null", but the browser treats it as the app's origin,
// so tell YouTube the app's origin or its replies never reach the player API
function appOrigin() {
  try { return window.parent.location.origin; } catch (e) { return (location.ancestorOrigins || [])[0] || "*"; }
}
if (SRC.yt) {
  window.onYouTubeIframeAPIReady = () => {
    const p = new YT.Player("yt", {videoId: SRC.yt, playerVars: {rel: 0, playsinline: 1, modestbranding: 1, origin: appOrigin()},
      events: {onReady: () => { ready = true; getT = () => p.getCurrentTime(); seek = s => { p.seekTo(s, true); p.playVideo(); }; }}});
    window._player = p;
  };
  const s = document.createElement("script"); s.src = "https://www.youtube.com/iframe_api"; document.head.appendChild(s);
  setTimeout(() => { if (!ready) document.getElementById("hint").textContent = "The video player did not start here; click the marks to step through what the agent saw."; }, 15000);
} else if (SRC.file) {
  const v = document.createElement("video"); v.src = SRC.file; v.controls = true; v.playsInline = true;
  const st = document.getElementById("stage"); st.innerHTML = ""; st.appendChild(v);
  getT = () => v.currentTime; seek = s => { v.currentTime = s; v.play(); };
}
</script></body></html>"""
