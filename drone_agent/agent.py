"""SecurityAgent: orchestrates analyze -> track -> index -> rules -> logs/alerts, plus summary and Q&A."""
from __future__ import annotations

import bisect
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .analyzer import Analyzer, Detection
from .index import FrameIndex
from .rules import (SENSOR_RULES, SENSOR_WINDOW, SEVERITY_ORDER, Rule, RuleContext, SiteConfig, after_hours,
                    judge_sensor, make_rules)
from .simulator import ZONES, Frame, SensorEvent
from .tracker import SAME_VISIT_GAP, EntityTracker

VERBS = {
    "entering": "entered via", "leaving": "leaving via", "parked": "parked at", "stopped": "stopped at",
    "standing": "standing at", "walking": "walking near", "running": "running across", "climbing": "climbing",
    "crouching": "crouching at", "loitering": "loitering at", "unloading": "unloading at", "opening": "opening",
    "tampering": "tampering at", "passing": "passing through", "seen": "spotted at", None: "spotted at",
}


PLURAL = {"vehicle": "Vehicles", "person": "People", "animal": "Animals"}

_TIME_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b|\b(\d{1,2}):(\d{2})\b")


def _parse_times(text: str) -> list[tuple[int, int]]:
    """Clock times in a question, in order: '23:00', '10 pm', '7:30am'. Returns (hour, minute) pairs."""
    out = []
    for h12, m12, ampm, h24, m24 in _TIME_RE.findall(text):
        if ampm:
            h = int(h12) % 12 + (12 if ampm == "pm" else 0)
            if h12 and int(h12) <= 12:
                out.append((h, int(m12 or 0)))
        elif int(h24) < 24 and int(m24) < 60:
            out.append((int(h24), int(m24)))
    return out


@dataclass
class Alert:
    ts: datetime
    frame_id: int
    rule: str
    severity: str
    message: str
    recommendation: str
    entity_id: str | None
    zone: str
    drone_id: str = "drone-1"
    actions: tuple[str, ...] = ()  # drone / dispatch commands (simulated)
    sensor: str | None = None      # site sensor that raised it, e.g. "warehouse door sensor"

    def __str__(self) -> str:
        return f"[{self.severity}] {self.message}"


@dataclass
class FrameResult:
    frame: Frame
    detections: list[Detection] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    alerts: list[Alert] = field(default_factory=list)


@dataclass
class _View:
    """The drone's latest look at a zone: what a sensor trip there is checked against."""
    frame: Frame
    res: FrameResult
    seen: list  # (Detection, Entity) pairs


VERDICT_RANK = {"unverified": 0, "clear": 1, "animal": 2, "confirmed": 3}
VERDICT_TEXT = {"confirmed": "confirmed by the drone", "animal": "explained by an animal", "clear": "nothing in view",
                "unverified": "no drone view in time", "pending": "waiting for the drone"}


@dataclass
class _Check:
    """A sensor trip waiting (at most SENSOR_WINDOW) for the drone's view of its zone."""
    ev: SensorEvent
    verdict: str = "unverified"
    view: _View | None = None
    ent: object = None
    detail: str = ""


# Alerts on the same subject closer than this are one incident. It must exceed the rules' 30-min cooldown, or an
# ongoing situation that re-fires after its cooldown opens a new incident. Same as the tracker's "same visit" gap.
INCIDENT_GAP = SAME_VISIT_GAP


@dataclass
class Incident:
    """What an operator acts on: consecutive alerts about one subject (an object, or the drone itself)."""
    incident_id: str
    subject: str
    entity_id: str | None
    alerts: list[Alert] = field(default_factory=list)
    related: str | None = None  # earlier incident about the same subject, e.g. a returning suspect

    @property
    def start(self) -> datetime:
        return self.alerts[0].ts

    @property
    def end(self) -> datetime:
        return self.alerts[-1].ts

    @property
    def top(self) -> Alert:
        """Most severe alert (earliest on ties): its message and recommendation lead the incident."""
        return min(self.alerts, key=lambda a: (SEVERITY_ORDER[a.severity], a.ts))

    @property
    def severity(self) -> str:
        return self.top.severity

    @property
    def zones(self) -> list[str]:
        return sorted({a.zone for a in self.alerts})


@dataclass
class Answer:
    text: str
    rows: list[dict] = field(default_factory=list)
    intent: str = ""


class SecurityAgent:
    def __init__(self, analyzer: Analyzer | None = None, rules: list[Rule] | None = None, db_path: str = ":memory:",
                 config: SiteConfig | None = None):
        self.analyzer = analyzer or Analyzer()
        self.config = config or SiteConfig()
        self.rules = rules if rules is not None else make_rules(self.config)
        self.index = FrameIndex(db_path)
        self.tracker = EntityTracker()
        self.alerts: list[Alert] = []
        self.logs: list[tuple[datetime, str]] = []
        self.frames: list[Frame] = []
        self.sensor_events: list[SensorEvent] = []
        self._last_fired: dict[tuple, datetime] = {}
        self._views: dict[str, _View] = {}      # zone -> drone's latest look at it
        self._pending: list[_Check] = []        # sensor trips still waiting for a look
        self._false_trips: dict[str, int] = {}  # sensor -> trips with nothing in view

    # ------------------------------------------------------------------ ingest
    def process(self, frame: Frame) -> FrameResult:
        self._expire_sensors(frame.ts)
        res = FrameResult(frame)
        self.frames.append(frame)
        dets = (self.analyzer.analyze_frame(frame) if hasattr(self.analyzer, "analyze_frame")
                else self.analyzer.analyze(frame.description))
        res.detections = dets
        self.index.add_frame(frame, self.analyzer.name, len(dets))
        zone, hhmm, drone = frame.telemetry.zone, frame.ts.strftime("%H:%M"), frame.telemetry.drone_id
        seen = []

        for det in dets:
            ent, is_new, prev = self.tracker.observe(det, frame.ts, frame.frame_id, zone, drone)
            seen.append((det, ent))
            note = self.tracker.note
            self.index.add_detection(frame, det, ent.entity_id)
            # log only meaningful changes: new object, action change, zone change, or re-appearance
            changed = is_new or prev is None or prev.zone != zone or prev.action != det.action \
                or frame.ts - prev.ts > timedelta(minutes=30)
            if changed:
                msg = f"{ent.label} {VERBS.get(det.action) or str(det.action) + ' at'} {zone}, {hhmm}."
                if det.label != ent.label and not note:  # attribute-less detection attached to a recent entity
                    msg = msg[:-1] + f" (\"{det.label.lower()}\" matched to {ent.entity_id} by zone and time)."
                if note:
                    msg = msg[:-1] + f" ({note})."
                if prev is not None and prev.drone_id != drone:
                    msg = msg[:-1] + f" (handed over from {prev.drone_id} to {drone})."
                if det.category == "vehicle" and det.action == "entering" and ent.entries > 1:
                    msg = msg[:-1] + f" (entry #{ent.entries} today)."
                elif not is_new and prev and frame.ts - prev.ts > timedelta(hours=1):
                    msg = msg[:-1] + f" (seen before at {ent.first_seen:%H:%M})."
                res.logs.append(msg)
                self.logs.append((frame.ts, msg))
                self.index.add_event(frame.ts, frame.frame_id, ent.entity_id, "new" if is_new else "update", msg)
            ctx = RuleContext(frame, det, ent, is_new, prev)
            # rules are ordered by severity; once one fires for this detection, skip the rest (one alert per sighting)
            for rule in self.rules:
                if rule.kind == "detection" and self._eval(rule, ctx, ent.entity_id, res):
                    break
        ctx = RuleContext(frame)
        for rule in self.rules:
            if rule.kind == "frame":
                self._eval(rule, ctx, None, res)
        # this frame is the drone's look at its zone: settle sensor trips there that were waiting for one
        self._views[zone] = view = _View(frame, res, seen)
        waiting = []
        for chk in self._pending:
            if chk.ev.zone == zone and frame.ts - chk.ev.ts <= SENSOR_WINDOW:
                self._apply_view(chk, view)
                if chk.verdict == "confirmed":
                    self._resolve(chk)
                    continue
            waiting.append(chk)
        self._pending = waiting
        self.index.commit()
        return res

    def _eval(self, rule: Rule, ctx: RuleContext, entity_id: str | None, res: FrameResult) -> bool:
        out = rule.fn(ctx)
        if not out:
            return False
        # detection rules: one cooldown per object, whichever drone sees it; frame rules: one per drone
        key = (rule.name, entity_id or ctx.zone) if rule.kind == "detection" else (rule.name, ctx.frame.telemetry.drone_id)
        msg, rec = out
        return self._raise(rule.name, rule.severity, rule.cooldown, key, ctx.frame.ts, ctx.frame.frame_id, msg, rec,
                           ctx.entity, ctx.zone, ctx.frame.telemetry.drone_id, rule.actions, res)

    def _raise(self, name: str, severity: str, cooldown: timedelta, key: tuple, ts: datetime, frame_id: int, msg: str,
               rec: str, entity, zone: str, drone: str, actions: tuple[str, ...], res: FrameResult | None,
               sensor: str | None = None) -> bool:
        last = self._last_fired.get(key)
        if last is not None and ts - last < cooldown:
            return False
        self._last_fired[key] = ts
        a = Alert(ts, frame_id, name, severity, msg, rec, entity.entity_id if entity else None, zone, drone, actions, sensor)
        bisect.insort(self.alerts, a, key=lambda x: x.ts)  # a sensor alert can be settled after later frames
        if res is not None:
            res.alerts.append(a)
        self.index.add_alert(a.ts, a.frame_id, a.rule, a.severity, a.entity_id, a.zone, msg, rec, a.drone_id,
                             "; ".join(a.actions))
        if entity is not None and severity in ("CRITICAL", "HIGH"):
            entity.flagged = True
        return True

    # ------------------------------------------------------------------ site sensors
    def process_sensor(self, ev: SensorEvent) -> None:
        """A door contact or motion detector tripped: check it against the drone's view of that zone, from up to
        SENSOR_WINDOW before (the drone's last look) to SENSOR_WINDOW after (the next frame there)."""
        self._expire_sensors(ev.ts)
        self.sensor_events.append(ev)
        chk = _Check(ev)
        view = self._views.get(ev.zone)
        if view is not None and abs(ev.ts - view.frame.ts) <= SENSOR_WINDOW:
            self._apply_view(chk, view)
        if chk.verdict == "confirmed":
            self._resolve(chk)
        else:
            self._pending.append(chk)
        self.index.commit()

    @staticmethod
    def _apply_view(chk: _Check, view: _View) -> None:
        moving = [e for d, e in view.seen if d.category == "person" or (d.category == "vehicle" and d.action != "parked")]
        animals = [e for d, e in view.seen if d.category == "animal"]
        if moving:
            verdict, ent, detail = "confirmed", moving[0], f"drone sees {moving[0].label}"
        elif animals:
            verdict, ent, detail = "animal", animals[0], f"drone sees {animals[0].label}"
        else:
            parked = [e.label for _, e in view.seen]
            verdict, ent, detail = "clear", None, ("drone sees only parked " + ", ".join(parked)) if parked else "drone saw no one"
        if VERDICT_RANK[verdict] > VERDICT_RANK[chk.verdict]:
            chk.verdict, chk.view, chk.ent, chk.detail = verdict, view, ent, detail

    def _expire_sensors(self, now: datetime) -> None:
        if not self._pending:
            return
        waiting = []
        for chk in self._pending:
            if now - chk.ev.ts > SENSOR_WINDOW:
                self._resolve(chk)
            else:
                waiting.append(chk)
        self._pending = waiting

    def flush_sensors(self) -> None:
        """End of stream: settle every sensor trip still waiting for the drone."""
        for chk in self._pending:
            self._resolve(chk)
        self._pending = []
        self.index.commit()

    def _resolve(self, chk: _Check) -> None:
        ev = chk.ev
        ev.verdict, ev.detail = chk.verdict, chk.detail or "no drone view of the zone within 2 min"
        ev.frame_id = chk.view.frame.frame_id if chk.view else None
        ev.entity_id = chk.ent.entity_id if chk.ent else None
        if ev.verdict == "clear" and ev.kind == "motion":
            self._false_trips[ev.sensor] = self._false_trips.get(ev.sensor, 0) + 1
        out = judge_sensor(ev, chk.ent.label if chk.ent else None, self._false_trips.get(ev.sensor, 0))
        tail = {"confirmed": f"confirmed, {ev.detail}", "animal": f"explained, {ev.detail}",
                "clear": ev.detail + (", likely a false trip" if ev.kind == "motion" else ""),
                "unverified": ev.detail}[ev.verdict]
        msg = f"Sensor: {ev.label}, {ev.ts:%H:%M}: {tail}{f' (frame {ev.frame_id})' if ev.frame_id else ''}."
        if out is None and not after_hours(ev.ts):
            msg += " Business hours: logged only."
        bisect.insort(self.logs, (ev.ts, msg), key=lambda x: x[0])
        if chk.view is not None:
            chk.view.res.logs.append(msg)
        self.index.add_event(ev.ts, ev.frame_id, ev.entity_id, "sensor", msg)
        self.index.add_sensor_event(ev)
        if out:
            rule, text, rec = out
            spec = SENSOR_RULES[rule]
            drone = (chk.view.frame.telemetry.drone_id if chk.view else
                     self.frames[-1].telemetry.drone_id if self.frames else "drone-1")
            self._raise(rule, spec.severity, spec.cooldown, (rule, ev.sensor), ev.ts, ev.frame_id or 0, text, rec,
                        chk.ent, ev.zone, drone, tuple(a.format(zone=ev.zone) for a in spec.actions),
                        chk.view.res if chk.view else None, sensor=ev.sensor)

    def run(self, frames: list[Frame], sensors: list[SensorEvent] | None = None) -> list[FrameResult]:
        """Process frames in order, with sensor trips merged in by time (a trip at the same time as a frame first)."""
        evs, k, out = sorted(sensors or [], key=lambda e: e.ts), 0, []
        for f in frames:
            while k < len(evs) and evs[k].ts <= f.ts:
                self.process_sensor(evs[k])
                k += 1
            out.append(self.process(f))
        for ev in evs[k:]:
            self.process_sensor(ev)
        self.flush_sensors()
        return out

    # ------------------------------------------------------------------ incidents
    @property
    def drones(self) -> list[str]:
        return sorted({f.telemetry.drone_id for f in self.frames})

    def incidents(self, gap: timedelta = INCIDENT_GAP) -> list[Incident]:
        """Group alerts into incidents: same subject, each alert within `gap` of the previous one.
        An object seen by two drones is one subject. Drone-safety alerts (no object) group per drone."""
        out: list[Incident] = []
        open_: dict[str, Incident] = {}
        last_of: dict[str, Incident] = {}
        multi = len(self.drones) > 1
        for a in sorted(self.alerts, key=lambda a: a.ts):
            key = a.entity_id or (f"sensor:{a.sensor}" if a.sensor else f"drone:{a.drone_id}")
            inc = open_.get(key)
            if inc is None or a.ts - inc.end > gap:
                ent = self.tracker.entities.get(a.entity_id) if a.entity_id else None
                prior = last_of.get(key)
                subject = (ent.label if ent else a.sensor[:1].upper() + a.sensor[1:] if a.sensor else
                           f"Drone {a.drone_id}" if multi else "Drone")
                inc = Incident(f"INC{len(out) + 1}", subject, a.entity_id,
                               related=prior.incident_id if prior else None)
                out.append(inc)
                open_[key] = last_of[key] = inc
            inc.alerts.append(a)
        return out

    # ------------------------------------------------------------------ summary
    def summary(self) -> str:
        if not self.frames:
            return "No frames processed yet."
        ents = list(self.tracker.entities.values())
        vehicles = [e for e in ents if e.category == "vehicle"]
        t0, t1 = min(f.ts for f in self.frames), max(f.ts for f in self.frames)
        fmt = "%H:%M:%S" if t0.replace(second=0) == t1.replace(second=0) and t0 != t1 else "%H:%M"
        span = f"{t0:{fmt}}-{t1:{fmt}}"
        # breakdown covers every category, so it always adds up to the dashboard's "Unique objects" count
        counts: dict[str, int] = {}
        for e in ents:
            counts[e.category] = counts.get(e.category, 0) + 1
        nouns = {"vehicle": ("vehicle", "vehicles"), "person": ("person", "people"), "animal": ("animal", "animals")}
        breakdown = ", ".join(f"{n} {nouns.get(c, (c, c + 's'))[n != 1]}" for c, n in counts.items())
        repeat = sorted((e for e in vehicles if e.visits >= 2), key=lambda e: -e.visits)[:2]
        rep = ("repeat visits: " + ", ".join(f"{e.label} {e.visits}x" for e in repeat)) if repeat else ""
        detail = f" ({'; '.join(p for p in (breakdown, rep) if p)})" if ents else ""
        worst = sorted(self.alerts, key=lambda a: (SEVERITY_ORDER[a.severity], a.ts))
        crit = f"; top concern: {worst[0].message.lower()}" if worst else "; no alerts"
        def n_of(n: int, word: str) -> str:
            return f"{n} {word}{'s' if n != 1 else ''}"
        inc = f" in {n_of(len(self.incidents()), 'incident')}" if self.alerts else ""
        nd = len(self.drones)
        who = "the drone" if nd <= 1 else f"{dict(enumerate(['', '', 'two', 'three', 'four', 'five'])).get(nd) or nd} drones"
        sens = ""
        if self.sensor_events:
            vs = Counter(e.verdict for e in self.sensor_events)
            parts = [f"{vs[v]} {VERDICT_TEXT[v]}" for v in ("confirmed", "unverified", "clear", "animal") if vs[v]]
            sens = (f", checked {n_of(len(self.sensor_events), 'sensor trip')} against {"the drone's" if len(self.drones) <= 1 else "the drones'"} view "
                    f"({', '.join(parts)})")
        return (f"Between {span} {who} indexed {n_of(len(self.frames), 'frame')} and tracked "
                f"{n_of(len(ents), 'unique object')}{detail}{sens}, raising {n_of(len(self.alerts), 'alert')}{inc}{crit}.")

    # ------------------------------------------------------------------ memory for LLM grounding
    def context(self, max_lines: int = 250) -> str:
        """Compact, bounded text view of everything the agent knows (for LLM Q&A)."""
        out = [f"SUMMARY: {self.summary()}", "ENTITIES:"]
        for e in self.tracker.entities.values():
            path = ", ".join(f"{s.ts:%H:%M} {s.zone} {s.action or 'seen'}" for s in e.sightings[:12])
            out.append(f"- {e.entity_id} {e.label} ({e.category}); entries={e.entries}; flagged={e.flagged}; sightings: {path}")
        out.append("ALERTS:")
        out += [f"- {a.ts:%H:%M} frame {a.frame_id} {a.drone_id} [{a.severity}] {a.message}" for a in self.alerts]
        if self.sensor_events:
            out.append("SENSOR TRIPS (door contacts / motion detectors, checked against the drone's view):")
            out += [f"- {e.ts:%H:%M} {e.label}: {e.verdict_text}" for e in self.sensor_events]
        out.append("EVENT LOG:")
        out += [f"- {m}" for _, m in self.logs]
        out.append("FRAMES:")
        out += [f"- frame {f.frame_id} {f.ts:%H:%M} {f.telemetry.drone_id} {f.telemetry.zone} alt={f.telemetry.altitude_m:.0f}m "
                f"batt={f.telemetry.battery_pct:.0f}%: {f.description}" for f in self.frames]
        return "\n".join(out[:max_lines])

    # ------------------------------------------------------------------ Q&A
    def ask(self, q: str) -> Answer:
        ql = q.lower().strip()
        day = self.frames[0].ts.replace(hour=0, minute=0) if self.frames else datetime(2026, 1, 1)

        # time window
        times = _parse_times(ql)
        win = None
        if len(times) >= 2:
            (h1, m1), (h2, m2) = times[:2]
            win = (day + timedelta(hours=h1, minutes=m1), day + timedelta(hours=h2, minutes=m2))
        elif len(times) == 1:
            t = day + timedelta(hours=times[0][0], minutes=times[0][1])
            first, last = (self.frames[0].ts, self.frames[-1].ts) if self.frames else (day, t)
            if re.search(r"\b(after|since|from)\b", ql):
                win = (t, max(last, t))
            elif re.search(r"\b(before|until|till)\b", ql):
                win = (min(first, t), t)
            else:
                win = (t - timedelta(minutes=5), t + timedelta(minutes=5))
        elif "midnight" in ql:
            win = (day, day + timedelta(minutes=30))
        elif "night" in ql:
            win = None  # handled below
        elif "morning" in ql:
            win = (day + timedelta(hours=6), day + timedelta(hours=12))
        elif "afternoon" in ql:
            win = (day + timedelta(hours=12), day + timedelta(hours=17))
        elif "evening" in ql:
            win = (day + timedelta(hours=17), day + timedelta(hours=22))

        if re.search(r"\b(summar|what happened today|overview|tl;?dr)", ql) and not win:
            return Answer(self.summary(), intent="summary")

        if re.search(r"\bincidents?\b", ql):
            incs = self.incidents()
            if win:
                incs = [i for i in incs if i.end >= win[0] and i.start <= win[1]]
            if not incs:
                return Answer("No incidents.", intent="incidents")
            lines = [f"- {i.incident_id} {i.start:%H:%M}-{i.end:%H:%M} [{i.severity}] {i.subject}: {i.top.message} "
                     f"({len(i.alerts)} alert{'s' if len(i.alerts) != 1 else ''}"
                     f"{', follows ' + i.related if i.related else ''}). Recommend: {i.top.recommendation}" for i in incs]
            return Answer(f"{len(incs)} incident(s) from {len(self.alerts)} alerts:\n" + "\n".join(lines), intent="incidents")

        if re.search(r"\bsensors?\b|\bmotion\b|\bdoors? (?:was |were )?open", ql):
            evs = self.sensor_events
            if win:
                evs = [e for e in evs if win[0] <= e.ts <= win[1]]
            zone_q = next((z for z in ZONES if z in ql), None)
            if zone_q:
                evs = [e for e in evs if e.zone == zone_q]
            if "night" in ql:
                evs = [e for e in evs if e.ts.hour >= 22 or e.ts.hour < 5]
            if not evs:
                return Answer("No sensor trips match that." if self.sensor_events else "This feed has no site sensors.",
                              intent="sensors")
            lines = [f"- {e.ts:%H:%M} {e.label}: {e.verdict_text}" for e in evs[:50]]
            return Answer(f"{len(evs)} sensor trip(s), each checked against the drone's view:\n" + "\n".join(lines),
                          intent="sensors")

        if re.search(r"\balert|alarm|threat|suspicious|concern|risk", ql):
            rows = [a for a in self.index.alerts()]
            sev = next((s for s in SEVERITY_ORDER if s.lower() in ql), None)
            if sev:
                rows = [r for r in rows if r["severity"] == sev]
            if win:
                rows = [r for r in rows if win[0].isoformat(sep=" ") <= r["ts"] <= win[1].isoformat(sep=" ")]
            if "night" in ql:
                rows = [r for r in rows if r["ts"][11:13] >= "22" or r["ts"][11:13] < "05"]
            if not rows:
                return Answer("No matching alerts.", intent="alerts")
            lines = [f"- {r['ts'][11:16]} [{r['severity']}] {r['message']}. Recommend: {r['recommendation']}" for r in rows]
            return Answer(f"{len(rows)} alert(s):\n" + "\n".join(lines), rows, "alerts")

        if re.search(r"\b(battery|altitude|drone|telemetry|where was)", ql):
            rows = self.index.query_frames(*(win or (None, None)))
            if not rows:
                return Answer("No telemetry in that window.", intent="telemetry")
            if win:
                mid = win[0] + (win[1] - win[0]) / 2
                r = min(rows, key=lambda r: abs(datetime.fromisoformat(r["ts"]) - mid))
            else:
                r = min(rows, key=lambda r: r["battery"])
            label = "At" if win else "Lowest battery at"
            return Answer(f"{label} {r['ts'][11:16]} the drone was over {r['zone']} at {r['altitude']:.0f} m, "
                          f"battery {r['battery']:.0f}% ({r['lat']:.5f}, {r['lon']:.5f}).", rows, "telemetry")

        ents = self.tracker.find(ql)
        if re.search(r"how many times|how often|how many visits|enter(ed)? .*times|count", ql) and ents:
            e = ents[0]
            times_ = [s.ts.strftime("%H:%M") for s in e.sightings if s.action == "entering"]
            return Answer(f"{e.label} entered {e.entries} time(s) today ({', '.join(times_) or 'no gate entry seen'}); "
                          f"seen in {len(e.sightings)} frames across {', '.join(e.zones)}.", intent="count")
        if re.search(r"^(when|where)", ql) and ents:
            e = ents[0]
            path = "; ".join(f"{s.ts:%H:%M} {s.zone} ({s.action or 'seen'})" for s in e.sightings)
            return Answer(f"{e.label} sightings: {path}.", intent="entity")

        if re.search(r"what (objects|things|did you see)|list (objects|everything)|which objects|objects (were|in)", ql):
            ents_all = list(self.tracker.entities.values())
            if win:
                ents_all = [e for e in ents_all if any(win[0] <= s.ts <= win[1] for s in e.sightings)]
            by: dict[str, list[str]] = {}
            for e in ents_all:
                n = len(e.sightings)
                by.setdefault(e.category, []).append(f"{e.label} ({n} frame{'s' if n != 1 else ''})")
            if not by:
                return Answer("No objects detected in that window.", intent="objects")
            return Answer("Objects seen:\n" + "\n".join(f"- {PLURAL[k]}: {', '.join(v)}" for k, v in by.items()),
                          intent="objects")

        # object / event query: "show all truck events", "people at the gate"
        obj = None
        for word in ["truck", "car", "van", "motorcycle", "dog", "person", "people", "vehicle", "ford", "toyota", "honda",
                     "f150", "camry", "civic"]:
            if re.search(rf"\b{word}s?\b", ql):
                obj = word
                break
        zone = next((z for z in ZONES if z in ql), None)
        color = next((c for c in ["blue", "white", "red", "black", "silver", "grey"] if c in ql.split()), None)
        if obj or zone or win or ents:
            category = "vehicle" if obj == "vehicle" else None
            # a specific entity ("person in black hoodie") beats a generic word ("person") in the same
            # question, but only an entity of that category ("blue vehicle" must not pick the blue-uniform person)
            generic = {"person": "person", "people": "person", "vehicle": "vehicle"}.get(obj)
            if generic:
                ents = [e for e in ents if e.category == generic]
            if ents and (not obj or generic):
                rows = self.index.query_detections(entity_id=ents[0].entity_id,
                                                   start=win[0] if win else None, end=win[1] if win else None)
            else:
                rows = self.index.query_detections(obj=None if category else obj, category=category, color=color, zone=zone,
                                                   start=win[0] if win else None, end=win[1] if win else None)
            if "night" in ql:
                rows = [r for r in rows if r["ts"][11:13] >= "22" or r["ts"][11:13] < "05"]
            if not rows:
                return Answer("Nothing in the index matches that.", intent="index")
            lines = [f"- {r['ts'][11:16]} frame {r['frame_id']}: {r['label']} {r['action'] or 'seen'} at {r['zone']}" for r in rows[:50]]
            return Answer(f"{len(rows)} matching detection(s):\n" + "\n".join(lines), rows, "index")

        # last resort: full-text search over frame descriptions
        words = [w for w in re.findall(r"[a-z0-9]+", ql) if len(w) > 2 and w not in
                 {"the", "and", "show", "what", "was", "were", "any", "all", "did", "there", "for", "with", "you", "see"}]
        rows = self.index.query_frames(text=" ".join(words)) if words else []
        if rows:
            lines = [f"- {r['ts'][11:16]} frame {r['frame_id']} ({r['zone']}): {r['description']}" for r in rows[:30]]
            return Answer(f"Full-text matches ({len(rows)}):\n" + "\n".join(lines), rows, "search")
        return Answer("I couldn't answer that from the index. Try: 'show all truck events', 'alerts at night', "
                      "'how many times did the blue Ford F150 enter', 'what objects were seen', 'what happened at 00:01'.",
                      intent="fallback")
