"""Declarative security + safety alert rules.

Each rule is a small function over a RuleContext. Add a rule by appending to RULES.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Callable

from .analyzer import Detection
from .simulator import RESTRICTED_ZONES, Frame
from .tracker import Entity, Sighting

NIGHT_START, NIGHT_END = time(22, 0), time(5, 0)
BUSINESS_START, BUSINESS_END = time(7, 0), time(19, 0)
LOITER_MIN = timedelta(minutes=3)
REPEAT_VISITS = 3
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


def is_night(t: datetime) -> bool:
    tt = t.time()
    return tt >= NIGHT_START or tt < NIGHT_END


def after_hours(t: datetime) -> bool:
    tt = t.time()
    return not (BUSINESS_START <= tt < BUSINESS_END)


# ---- detection rules ------------------------------------------------------

def r_loitering(c: RuleContext):
    if c.det.category != "person" or c.det.action in ("leaving", "walking", "unloading", "opening"):
        return None
    dwell = c.entity.dwell(c.zone, c.frame.ts)
    if dwell >= LOITER_MIN or c.det.action == "loitering":
        start = c.entity.dwell_start(c.zone) or c.frame.ts
        return (f"{c.entity.label} loitering at {c.zone} since {start:%H:%M} ({int(dwell.total_seconds() // 60)} min)",
                "Hover drone over subject, turn on spotlight + speaker warning, notify guard.")
    return None


def r_night_person(c: RuleContext):
    if c.det.category == "person" and is_night(c.frame.ts) and not c.entity.flagged:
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


def r_repeat_vehicle(c: RuleContext):
    if c.det.category == "vehicle" and c.det.action == "entering" and c.entity.entries >= REPEAT_VISITS:
        return (f"{c.entity.label} entered {c.entity.entries} times today (latest {c.hhmm})",
                "Unusual repeat visits: check the plate against the visitor/staff list.")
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


RULES: list[Rule] = [
    Rule("intrusion", "CRITICAL", "detection", r_restricted),
    Rule("tampering", "CRITICAL", "detection", r_tampering, timedelta(minutes=10)),
    Rule("returning_suspect", "HIGH", "detection", r_returning_suspect, timedelta(hours=2)),
    Rule("loitering", "HIGH", "detection", r_loitering),
    Rule("night_person", "HIGH", "detection", r_night_person, timedelta(minutes=30)),
    Rule("repeat_vehicle", "MEDIUM", "detection", r_repeat_vehicle, timedelta(minutes=1)),
    Rule("vehicle_after_hours", "MEDIUM", "detection", r_vehicle_after_hours),
    Rule("low_battery", "WARNING", "frame", r_low_battery, timedelta(minutes=60)),
    Rule("altitude", "WARNING", "frame", r_altitude, timedelta(minutes=10)),
]
