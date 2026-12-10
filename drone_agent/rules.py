"""Declarative security + safety alert rules.

Each rule is a small function over a RuleContext. Add a rule by appending to RULES.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Callable

from .analyzer import Detection
from .simulator import RESTRICTED_ZONES, Frame, SensorEvent
from .tracker import Entity, Sighting

NIGHT_START, NIGHT_END = time(22, 0), time(5, 0)
BUSINESS_START, BUSINESS_END = time(7, 0), time(19, 0)
LOW_BATTERY = 20.0
ALT_MIN, ALT_MAX = 20.0, 120.0

SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "WARNING": 3, "INFO": 4}


@dataclass
class RuleContext:
    frame: Frame
    det: Detection | None = None
    entity: Entity | None = None
    is_new: bool = False
    prev: Sighting | None = None

    @property
    def zone(self) -> str:
        return self.frame.telemetry.zone

    @property
    def hhmm(self) -> str:
        return self.frame.ts.strftime("%H:%M")


@dataclass
class AlertSpec:
    rule: str
    severity: str
    message: str
    recommendation: str


@dataclass
class Rule:
    name: str
    severity: str
    kind: str  # "detection" (runs per detection) | "frame" (runs once per frame)
    fn: Callable[[RuleContext], tuple[str, str] | None]
    cooldown: timedelta = timedelta(minutes=30)
    actions: tuple[str, ...] = ()  # drone / dispatch commands sent with the alert (simulated in this prototype)


def is_night(t: datetime) -> bool:
    tt = t.time()
    return tt >= NIGHT_START or tt < NIGHT_END


def after_hours(t: datetime) -> bool:
    tt = t.time()
    return not (BUSINESS_START <= tt < BUSINESS_END)


# Uniformed police / security on site are responders, not suspects: being there at night or
# standing still is their job. Intrusion and tampering still fire, since a uniform can be faked.
RESPONDER = re.compile(r"\b(police|security|guard|officer|patrol|sheriff|deputy|trooper)s?\b", re.I)


def is_responder(det: Detection) -> bool:
    return det.category == "person" and bool(RESPONDER.search(det.attributes.get("outfit") or ""))


# ---- detection rules ------------------------------------------------------

def r_night_person(c: RuleContext):
    if c.det.category == "person" and is_night(c.frame.ts) and not c.entity.flagged and not is_responder(c.det):
        return (f"{c.entity.label} detected at {c.zone} at night, {c.hhmm}",
                "Track subject with drone camera and keep recording; escalate if they approach the property.")
    return None


def r_tampering(c: RuleContext):
    if c.det.category == "person" and c.det.action == "tampering":
        return (f"{c.entity.label} appears to be tampering with {c.zone} lock, {c.hhmm}",
                "Dispatch security now and save the clip as evidence.")
    return None


def r_restricted(c: RuleContext):
    if c.det.category != "person":
        return None
    if c.det.action == "climbing" or (c.zone in RESTRICTED_ZONES and after_hours(c.frame.ts)):
        verb = "climbing" if c.det.action == "climbing" else "in restricted area"
        return (f"Intrusion: {c.entity.label} {verb} at {c.zone}, {c.hhmm}",
                "Call police and security, sound the siren, keep the subject in view.")
    return None


def r_returning_suspect(c: RuleContext):
    if (c.det.category == "person" and c.entity.flagged and c.prev is not None
            and c.frame.ts - c.prev.ts > timedelta(hours=1)):
        return (f"Previously flagged {c.entity.label} is back at {c.zone}, {c.hhmm} "
                f"(first seen {c.entity.first_seen:%H:%M})",
                "Repeat suspect: treat as reconnaissance, escalate to guard, and share both clips.")
    return None


def r_vehicle_after_hours(c: RuleContext):
    if c.det.category == "vehicle" and c.det.action in ("stopped", "parked", "entering") \
            and c.zone in ("perimeter road", "main gate") and (c.frame.ts.time() >= time(20, 0) or c.frame.ts.time() < time(6, 0)):
        return (f"{c.entity.label} {c.det.action} near {c.zone} after hours, {c.hhmm}",
                "Zoom on the plate and log it; alert the guard if it stays more than 5 minutes.")
    return None


# ---- frame / drone-safety rules ------------------------------------------

def r_low_battery(c: RuleContext):
    b = c.frame.telemetry.battery_pct
    if b < LOW_BATTERY and c.zone != "dock":
        return (f"Drone battery low ({b:.0f}%) at {c.zone}, {c.hhmm}",
                "Return to dock now; the next patrol leg would drain the reserve.")
    return None


def r_altitude(c: RuleContext):
    a = c.frame.telemetry.altitude_m
    if c.zone != "dock" and not (ALT_MIN <= a <= ALT_MAX):
        return (f"Drone altitude {a:.0f} m outside the {ALT_MIN:.0f}-{ALT_MAX:.0f} m safe band at {c.zone}, {c.hhmm}",
                "Correct altitude; check the airspace ceiling and geofence config.")
    return None


@dataclass(frozen=True)
class SiteConfig:
    """Per-site thresholds an operator can tune (e.g. after marking false alarms)."""
    loiter_min: float = 3.0       # minutes in one zone before "loitering"
    repeat_visits: int = 3        # gate entries in a day before "repeat vehicle"
    cooldown_scale: float = 1.0   # multiplies every rule's cooldown


def make_rules(cfg: SiteConfig = SiteConfig()) -> list[Rule]:
    """The rule set for one site. The default config reproduces RULES exactly."""
    def loiter(c: RuleContext):
        if c.det.category != "person" or c.det.action in ("leaving", "walking", "unloading", "opening") \
                or is_responder(c.det):
            return None
        if c.entity.dwell(c.zone, c.frame.ts) >= timedelta(minutes=cfg.loiter_min) or c.det.action == "loitering":
            dwell = c.entity.dwell(c.zone, c.frame.ts)
            start = c.entity.dwell_start(c.zone) or c.frame.ts
            return (f"{c.entity.label} loitering at {c.zone} since {start:%H:%M} ({int(dwell.total_seconds() // 60)} min)",
                    "Hover drone over subject, turn on spotlight + speaker warning, notify guard.")
        return None

    def repeat(c: RuleContext):
        if c.det.category == "vehicle" and c.det.action == "entering" and c.entity.entries >= cfg.repeat_visits:
            return (f"{c.entity.label} entered {c.entity.entries} times today (latest {c.hhmm})",
                    "Unusual repeat visits: check the plate against the visitor/staff list.")
        return None

    cd = lambda **kw: timedelta(**kw) * cfg.cooldown_scale  # noqa: E731
    return [
        Rule("intrusion", "CRITICAL", "detection", r_restricted, cd(minutes=30),
             ("hover over subject", "spotlight on", "siren", "SMS police + guard")),
        Rule("tampering", "CRITICAL", "detection", r_tampering, cd(minutes=10),
             ("hover over subject", "spotlight on", "speaker warning", "SMS guard")),
        Rule("returning_suspect", "HIGH", "detection", r_returning_suspect, cd(hours=2),
             ("follow subject", "push both clips to guard app")),
        Rule("loitering", "HIGH", "detection", loiter, cd(minutes=30),
             ("hover over subject", "spotlight on", "speaker warning")),
        Rule("night_person", "HIGH", "detection", r_night_person, cd(minutes=30), ("follow subject", "record")),
        Rule("repeat_vehicle", "MEDIUM", "detection", repeat, cd(minutes=1), ("zoom on plate",)),
        Rule("vehicle_after_hours", "MEDIUM", "detection", r_vehicle_after_hours, cd(minutes=30), ("zoom on plate",)),
        Rule("low_battery", "WARNING", "frame", r_low_battery, cd(minutes=60), ("return to dock",)),
        Rule("altitude", "WARNING", "frame", r_altitude, cd(minutes=10), ("return to safe altitude band",)),
    ]


RULES: list[Rule] = make_rules()


# ---- site sensors fused with the drone's view -------------------------------
# A door contact or motion detector alone cannot tell a burglar from a fox, and the drone alone only sees where it
# is. Each sensor trip is checked against the drone's view of the same zone within SENSOR_WINDOW (before or after).
# The agent sets the verdict (confirmed: person or moving vehicle in view; animal; clear: the drone looked and saw
# no one; unverified: the drone did not look in time), and judge_sensor turns it into an alert or a log line.
SENSOR_WINDOW = timedelta(minutes=2)
FALSE_TRIPS = 3  # a motion sensor that trips this often with nothing in view needs checking


@dataclass(frozen=True)
class SensorRule:
    severity: str
    cooldown: timedelta
    actions: tuple[str, ...] = ()  # "{zone}" is filled in


SENSOR_RULES: dict[str, SensorRule] = {
    "door_breach": SensorRule("CRITICAL", timedelta(minutes=10), ("hover over subject", "spotlight on", "siren",
                                                                  "SMS police + guard")),
    "door_unseen": SensorRule("HIGH", timedelta(minutes=10), ("hover over {zone} exits", "SMS guard")),
    "door_unverified": SensorRule("HIGH", timedelta(minutes=10), ("fly to {zone}", "record")),
    "motion_unverified": SensorRule("MEDIUM", timedelta(minutes=10), ("fly to {zone}", "record")),
    "sensor_fault": SensorRule("WARNING", timedelta(hours=24)),
}


def judge_sensor(ev: SensorEvent, subject: str | None, false_trips: int) -> tuple[str, str, str] | None:
    """(rule, message, recommendation) for a sensor event whose verdict is set, or None when a log line is enough:
    during business hours (staff open doors all day) and for motion the drone has confirmed (its own rules alert on
    the subject)."""
    hh, what = f"{ev.ts:%H:%M}", ev.what[:1].upper() + ev.what[1:]
    if ev.kind == "motion" and ev.verdict == "clear" and false_trips >= FALSE_TRIPS:
        return ("sensor_fault", f"{ev.sensor[:1].upper() + ev.sensor[1:]} tripped {false_trips} times today with nothing "
                f"in view (latest {hh})", "Inspect the sensor (wind, plants, alignment) or lower its sensitivity; "
                "the drone covers the zone meanwhile.")
    if not after_hours(ev.ts):
        return None
    if ev.kind == "door":
        if ev.verdict == "confirmed":
            return ("door_breach", f"Break-in confirmed: {ev.what} at {ev.zone}, {hh}, and the drone sees {subject} there",
                    "Sensor and camera agree: dispatch security and police now, keep the drone on the subject.")
        if ev.verdict in ("clear", "animal"):
            return ("door_unseen", f"{what} at {ev.zone}, {hh}, but the drone sees no one outside",
                    "Someone may already be inside: send the guard to check, keep the drone over the exits.")
        return ("door_unverified", f"{what} at {ev.zone}, {hh}, with no drone view of {ev.zone} within 2 min",
                f"Send the drone to {ev.zone} to look before dispatching anyone.")
    if ev.verdict == "unverified":
        return ("motion_unverified", f"{what} at {ev.zone}, {hh}, with no drone view of {ev.zone} within 2 min",
                f"Send the drone to {ev.zone} to look; treat it as unconfirmed until seen.")
    return None
