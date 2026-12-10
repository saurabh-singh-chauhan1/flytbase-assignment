"""Simulated drone telemetry + video frames (frames are text descriptions)."""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

BASE_LAT, BASE_LON = 18.5204, 73.8567  # arbitrary site origin
DAY = datetime(2026, 12, 8)

# Zone -> (x, y) metres from dock
ZONES: dict[str, tuple[float, float]] = {
    "dock": (0, 0),
    "main gate": (0, 120),
    "parking lot": (60, 90),
    "garage": (90, 40),
    "warehouse": (-80, 60),
    "back fence": (-60, -90),
    "perimeter road": (40, 150),
}
RESTRICTED_ZONES = {"back fence", "warehouse"}
# fixed site sensors: zone -> what is installed there (door contacts and motion detectors)
SENSORS: dict[str, tuple[str, ...]] = {
    "main gate": ("gate contact", "motion"),
    "parking lot": ("motion",),
    "garage": ("door contact", "motion"),
    "warehouse": ("side door contact", "motion"),
    "back fence": ("motion",),
}


def xy_to_latlon(x: float, y: float) -> tuple[float, float]:
    return BASE_LAT + y / 111_320, BASE_LON + x / (111_320 * 0.948)


@dataclass
class Telemetry:
    ts: datetime
    zone: str
    x: float
    y: float
    altitude_m: float
    battery_pct: float
    heading_deg: float = 0.0
    drone_id: str = "drone-1"

    @property
    def lat(self) -> float:
        return xy_to_latlon(self.x, self.y)[0]

    @property
    def lon(self) -> float:
        return xy_to_latlon(self.x, self.y)[1]


@dataclass
class Frame:
    frame_id: int
    ts: datetime
    telemetry: Telemetry
    description: str
    meta: dict = field(default_factory=dict)


@dataclass
class SensorEvent:
    """One trip of a fixed site sensor. The agent fills verdict/detail when it checks the drone's view of the zone."""
    ts: datetime
    zone: str
    what: str            # "side door opened", "motion"
    kind: str = ""       # "door" | "motion"; inferred from `what` when empty
    verdict: str = "pending"  # confirmed | animal | clear | unverified
    detail: str = ""
    frame_id: int | None = None
    entity_id: str | None = None

    def __post_init__(self) -> None:
        self.zone = self.zone.lower()
        if not self.kind:
            self.kind = "door" if re.search(r"\b(door|gate|window|shutter|lock)\b", self.what.lower()) else "motion"

    @property
    def sensor(self) -> str:
        return f"{self.zone} {self.kind} sensor"

    @property
    def label(self) -> str:
        return f"{self.what} at {self.zone}"

    @property
    def verdict_text(self) -> str:
        text = {"confirmed": "confirmed by the drone", "animal": "explained by an animal", "clear": "nothing in view",
                "unverified": "no drone view of the zone within 2 min", "pending": "waiting for the drone"}[self.verdict]
        return f"{text} ({self.detail})" if self.verdict in ("confirmed", "animal", "clear") and self.detail else text


def _telemetry(ts: datetime, zone: str, battery: float, alt: float = 40.0, rng: random.Random | None = None,
               drone_id: str = "drone-1") -> Telemetry:
    rng = rng or random.Random(0)
    x, y = ZONES.get(zone, (0, 0))
    return Telemetry(ts, zone, x + rng.uniform(-3, 3), y + rng.uniform(-3, 3), alt, round(battery, 1), rng.uniform(0, 360),
                     drone_id)


# (HH:MM, zone, description, altitude override or None)
SCRIPT: list[tuple[str, str, str, float | None]] = [
    ("00:00", "main gate", "Empty road at main gate, gate closed", None),
    ("00:01", "main gate", "Person in black hoodie standing near main gate", None),
    ("00:02", "main gate", "Person in black hoodie standing near main gate, looking at the lock", None),
    ("00:03", "main gate", "Person in black hoodie walking along main gate", None),
    ("00:04", "main gate", "Person in black hoodie standing at main gate", None),
    ("00:06", "perimeter road", "Person in black hoodie walking away on perimeter road", None),
    ("02:30", "back fence", "Person in grey jacket climbing back fence", None),
    ("02:31", "back fence", "Person in grey jacket crouching near back fence", None),
    ("02:33", "warehouse", "Person in grey jacket near warehouse side door", None),
    ("02:36", "back fence", "No activity at back fence", None),
    ("06:30", "parking lot", "Parking lot empty, lights off", None),
    ("07:45", "main gate", "Person in blue uniform opening main gate", None),
    ("08:15", "main gate", "Blue Ford F150 truck entering through main gate", None),
    ("08:17", "parking lot", "Blue Ford F150 truck parked in parking lot", None),
    ("09:10", "main gate", "White delivery van entering through main gate", None),
    ("09:12", "warehouse", "White delivery van parked at warehouse, person in brown uniform unloading boxes", None),
    ("09:25", "main gate", "White delivery van leaving through main gate", None),
    ("10:40", "parking lot", "Red Toyota Camry car parked in parking lot", None),
    ("11:58", "parking lot", "Blue Ford F150 truck leaving parking lot", None),
    ("12:00", "garage", "Blue Ford F150 truck spotted at garage", None),
    ("12:20", "garage", "Blue Ford F150 truck parked at garage, person in blue uniform walking", None),
    ("13:05", "main gate", "Blue Ford F150 truck leaving through main gate", None),
    ("14:30", "parking lot", "Dog running across parking lot", None),
    ("15:10", "main gate", "Silver Honda Civic car entering through main gate", None),
    ("15:40", "main gate", "Silver Honda Civic car leaving through main gate", None),
    ("16:05", "main gate", "Silver Honda Civic car entering through main gate", None),
    ("16:30", "main gate", "Silver Honda Civic car leaving through main gate", None),
    ("17:40", "main gate", "Blue Ford F150 truck entering through main gate", None),
    ("17:42", "garage", "Blue Ford F150 truck parked at garage", None),
    ("18:15", "main gate", "Silver Honda Civic car entering through main gate", None),
    ("18:20", "parking lot", "Silver Honda Civic car parked in parking lot, person in red jacket walking", None),
    ("18:50", "main gate", "Silver Honda Civic car leaving through main gate", None),
    ("19:30", "dock", "Drone returning to dock for charging", 10.0),
    ("20:30", "perimeter road", "Black motorcycle stopped on perimeter road near main gate", 135.0),
    ("20:32", "perimeter road", "Black motorcycle leaving on perimeter road", None),
    ("23:10", "parking lot", "Parking lot quiet, Red Toyota Camry car still parked", None),
    ("23:45", "main gate", "Person in black hoodie standing near main gate", None),
    ("23:47", "main gate", "Person in black hoodie standing near main gate, holding a phone", None),
    ("23:50", "main gate", "Person in black hoodie walking away from main gate", None),
]


# (HH:MM, zone, what the sensor reports): one of each verdict the agent can reach
SENSOR_SCRIPT: list[tuple[str, str, str]] = [
    ("00:01", "main gate", "motion"),            # drone sees the hooded person: confirmed (its own rules already alert)
    ("02:29", "back fence", "motion"),           # confirmed a minute later by the climbing person
    ("02:33", "warehouse", "side door opened"),  # door + person in view after hours: break-in confirmed
    ("03:50", "back fence", "motion"),           # no drone view within 2 min: send the drone
    ("07:45", "main gate", "gate opened"),       # staff at opening time: logged only
    ("14:31", "parking lot", "motion"),          # the dog: explained by an animal
    ("21:15", "garage", "door opened"),          # after hours, nobody looked: fly to the garage
    ("23:10", "parking lot", "motion"),          # drone sees only a parked car: nothing in view
]


def scripted_sensors(day: datetime = DAY) -> list[SensorEvent]:
    out = []
    for hhmm, zone, what in SENSOR_SCRIPT:
        h, m = map(int, hhmm.split(":"))
        out.append(SensorEvent(day + timedelta(hours=h, minutes=m), zone, what))
    return out


def scripted_day(day: datetime = DAY) -> list[Frame]:
    """A hand-written day covering normal traffic, repeat visitors, intrusions and drone faults."""
    rng = random.Random(42)
    frames: list[Frame] = []
    battery = 100.0
    for i, (hhmm, zone, desc, alt) in enumerate(SCRIPT, start=1):
        h, m = map(int, hhmm.split(":"))
        ts = day + timedelta(hours=h, minutes=m)
        if zone == "dock":
            battery = 100.0
        else:
            battery -= 2.6  # patrol drain per frame
        tel = _telemetry(ts, zone, battery, alt if alt is not None else 40.0, rng)
        frames.append(Frame(i, ts, tel, desc))
    return frames


_COLORS = ["blue", "white", "red", "black", "silver", "grey"]
_VEHICLES = [("Ford F150", "truck"), ("Toyota Camry", "car"), ("Honda Civic", "car"), ("", "van"), ("", "motorcycle")]
_PEOPLE = ["black hoodie", "red jacket", "blue uniform", "grey jacket", "yellow vest"]


def random_day(n: int = 500, seed: int = 7, day: datetime = DAY, drones: int = 1) -> list[Frame]:
    """Procedurally generated frames for load / scale testing. With drones > 1, frames alternate between drones,
    each with its own battery."""
    rng = random.Random(seed)
    zones = [z for z in ZONES if z != "dock"]
    step = 86_400 / max(n, 1)
    frames, batteries = [], [100.0] * max(drones, 1)
    for i in range(n):
        ts = day + timedelta(seconds=int(i * step))
        zone = rng.choice(zones)
        d = i % len(batteries)
        battery = batteries[d] = 100.0 if batteries[d] < 15 else batteries[d] - rng.uniform(0.2, 1.5)
        roll = rng.random()
        if roll < 0.35:
            make, vtype = rng.choice(_VEHICLES)
            action = rng.choice(["entering through", "parked in", "leaving through", "spotted at"])
            desc = f"{rng.choice(_COLORS).capitalize()} {make + ' ' if make else ''}{vtype} {action} {zone}"
        elif roll < 0.6:
            action = rng.choice(["walking near", "standing near", "standing at"])
            desc = f"Person in {rng.choice(_PEOPLE)} {action} {zone}"
        elif roll < 0.65:
            desc = f"Dog running across {zone}"
        else:
            desc = f"No activity at {zone}"
        frames.append(Frame(i + 1, ts, _telemetry(ts, zone, battery, 40.0, rng, f"drone-{d + 1}"), desc))
    return frames


def random_sensors(frames: list[Frame], seed: int = 7, false_rate: float = 0.04) -> list[SensorEvent]:
    """Sensor trips for a random day: most people walking past a sensor trip it shortly before the drone's frame,
    and a few trips have no cause at all (wind, birds), to exercise every verdict at scale."""
    rng = random.Random(seed + 1000)
    out = []
    for f in frames:
        z = f.telemetry.zone
        if z not in SENSORS:
            continue
        day0 = f.ts.replace(hour=0, minute=0, second=0, microsecond=0)
        if f.description.lower().startswith("person") and rng.random() < 0.5:
            what = "door opened" if z in ("warehouse", "garage") and rng.random() < 0.4 else "motion"
            out.append(SensorEvent(max(day0, f.ts - timedelta(seconds=rng.randint(5, 60))), z, what))
        elif rng.random() < false_rate:
            out.append(SensorEvent(max(day0, f.ts + timedelta(seconds=rng.randint(-600, 600))), z, "motion"))
    return sorted(out, key=lambda e: e.ts)


def parse_custom_frames(text: str, day: datetime = DAY) -> list[Frame]:
    """Frames only (sensor lines skipped); see parse_custom."""
    return parse_custom(text, day)[0]


def parse_custom(text: str, day: datetime = DAY) -> tuple[list[Frame], list[SensorEvent]]:
    """Parse lines like `00:01 | main gate | Person loitering at gate [| alt=40 | battery=55 | drone=drone-2]`.
    A line whose description starts with `sensor:` is a site sensor trip: `02:33 | warehouse | sensor: side door opened`."""
    rng = random.Random(1)
    frames, batteries, sensors = [], {}, []
    for line in text.strip().splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 3:
            raise ValueError(f"Bad line (need 'HH:MM | zone | description'): {line!r}")
        try:
            h, m = map(int, parts[0].split(":")[:2])
        except ValueError:
            raise ValueError(f"Bad time (need HH:MM): {line!r}") from None
        if not (0 <= h < 24 and 0 <= m < 60):
            raise ValueError(f"Bad time (need 00:00-23:59): {line!r}")
        zone = parts[1].lower()
        if parts[2].lower().startswith("sensor:"):
            what = parts[2].split(":", 1)[1].strip() or "motion"
            sensors.append(SensorEvent(day + timedelta(hours=h, minutes=m), zone, what))
            continue
        extras = dict(p.split("=", 1) for p in parts[3:] if "=" in p)
        drone = extras.get("drone", "drone-1").strip() or "drone-1"
        battery = batteries[drone] = float(extras.get("battery", batteries.get(drone, 100.0) - 2))
        alt = float(extras.get("alt", 40))
        ts = day + timedelta(hours=h, minutes=m)
        frames.append(Frame(len(frames) + 1, ts, _telemetry(ts, zone, battery, alt, rng, drone), parts[2]))
    # lines may be typed in any order: process them in time order, within one day
    frames.sort(key=lambda f: f.ts)
    for i, f in enumerate(frames, 1):
        f.frame_id = i
    sensors.sort(key=lambda e: e.ts)
    return frames, sensors
