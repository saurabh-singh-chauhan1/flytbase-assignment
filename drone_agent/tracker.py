"""Entity memory: re-identifies the same object across frames and keeps its history."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .analyzer import Detection

SAME_VISIT_GAP = timedelta(minutes=45)
DWELL_GAP = timedelta(minutes=5)


@dataclass
class Sighting:
    ts: datetime
    frame_id: int
    zone: str
    action: str | None


@dataclass
class Entity:
    entity_id: str
    signature: str
    label: str
    category: str
    obj_type: str
    sightings: list[Sighting] = field(default_factory=list)
    entries: int = 0
    exits: int = 0
    flagged: bool = False  # had a security alert before

    @property
    def first_seen(self) -> datetime:
        return self.sightings[0].ts

    @property
    def last_seen(self) -> datetime:
        return self.sightings[-1].ts

    @property
    def visits(self) -> int:
        """Entries if we saw the gate, else count of sighting clusters separated by long gaps."""
        clusters = 1
        for a, b in zip(self.sightings, self.sightings[1:]):
            if b.ts - a.ts > SAME_VISIT_GAP:
                clusters += 1
        return max(self.entries, clusters if self.entries == 0 else self.entries)

    @property
    def zones(self) -> list[str]:
        return sorted({s.zone for s in self.sightings})

    def dwell(self, zone: str, now: datetime) -> timedelta:
        """Continuous time this entity has been around `zone` up to `now`."""
        start = None
        prev = None
        for s in reversed(self.sightings):
            if s.zone != zone or (prev is not None and prev - s.ts > DWELL_GAP):
                break
            start, prev = s.ts, s.ts
        return (now - start) if start else timedelta(0)

    def dwell_start(self, zone: str) -> datetime | None:
        start, prev = None, None
        for s in reversed(self.sightings):
            if s.zone != zone or (prev is not None and prev - s.ts > DWELL_GAP):
                break
            start, prev = s.ts, s.ts
        return start


class EntityTracker:
    def __init__(self) -> None:
        self.entities: dict[str, Entity] = {}
        self._by_sig: dict[str, str] = {}

    def observe(self, det: Detection, ts: datetime, frame_id: int, zone: str) -> tuple[Entity, bool, Sighting | None]:
        """Returns (entity, is_new, previous_sighting)."""
        eid = self._by_sig.get(det.signature)
        is_new = eid is None
        if is_new:
            eid = f"E{len(self.entities) + 1}"
            self._by_sig[det.signature] = eid
            self.entities[eid] = Entity(eid, det.signature, det.label, det.category, det.obj_type)
        ent = self.entities[eid]
        prev = ent.sightings[-1] if ent.sightings else None
        ent.sightings.append(Sighting(ts, frame_id, zone, det.action))
        if det.action == "entering":
            ent.entries += 1
        elif det.action == "leaving":
            ent.exits += 1
        return ent, is_new, prev

    def find(self, text: str) -> list[Entity]:
        t = text.lower()
        out = []
        for e in self.entities.values():
            words = [w for w in e.label.lower().split() if w not in ("person", "in")]
            if e.label.lower() in t or (words and all(w in t for w in words)):
                out.append(e)
        if not out:  # looser: any distinctive word
            for e in self.entities.values():
                if any(w in t.split() for w in e.label.lower().split() if len(w) > 3 and w not in ("person",)):
                    out.append(e)
        return out
