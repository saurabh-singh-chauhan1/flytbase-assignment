"""Entity memory: re-identifies the same object across frames and keeps its history."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .analyzer import Detection

SAME_VISIT_GAP = timedelta(minutes=45)
DWELL_GAP = timedelta(minutes=5)
ASSOC_GAP = timedelta(minutes=2)  # an attribute-less detection may join an entity seen this recently, same zone


def _has_identity(det: Detection) -> bool:
    """True if the detection carries attributes that re-identify it (outfit, colour, make or model)."""
    if det.category == "person":
        return bool(det.attributes.get("outfit"))
    return bool(det.color or det.make or det.model)


@dataclass
class Sighting:
    ts: datetime
    frame_id: int
    zone: str
    action: str | None
    drone_id: str = "drone-1"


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
        self.note: str | None = None  # why the last observe() did not merge, for the event log

    def _recent_in_zone(self, det: Detection, ts: datetime, zone: str, frame_id: int) -> list[str]:
        """Entities of the same kind last seen in the same zone within ASSOC_GAP (and not already in this frame)."""
        out = []
        for e in self.entities.values():
            last = e.sightings[-1]
            if (e.category == det.category and (det.category == "person" or e.obj_type == det.obj_type)
                    and last.zone == zone and timedelta(0) <= ts - last.ts <= ASSOC_GAP and last.frame_id != frame_id):
                out.append(e.entity_id)
        return out

    def _same_vehicle_less_detail(self, det: Detection, ts: datetime, frame_id: int) -> list[str]:
        """Vehicles seen within ASSOC_GAP with the same colour and type, where the only difference is a make or
        model that one of the two descriptions did not name ("silver Peugeot" then "silver car")."""
        out = []
        for e in self.entities.values():
            if e.category != "vehicle":
                continue
            _, color, make, model, otype = e.signature.split("#")[0].split(":")
            last = e.sightings[-1]
            if (otype == det.obj_type and color == (det.color or "?") and color != "?"
                    and "?" in (make, det.make or "?") and "?" in (model, det.model or "?")
                    and (make, model) != (det.make or "?", det.model or "?")
                    and timedelta(0) <= ts - last.ts <= ASSOC_GAP and last.frame_id != frame_id):
                out.append(e.entity_id)
        return out

    def _by_signature(self, det: Detection, frame_id: int) -> tuple[str | None, str, int]:
        """Entity for this signature that is not already in this frame. Two identical objects in one frame
        (two blue F150s) cannot be the same entity, so the second gets its own signature "sig#2"."""
        k = 1
        while True:
            sig = det.signature if k == 1 else f"{det.signature}#{k}"
            eid = self._by_sig.get(sig)
            if eid is None or self.entities[eid].sightings[-1].frame_id != frame_id:
                return eid, sig, k
            k += 1

    def observe(self, det: Detection, ts: datetime, frame_id: int, zone: str,
                drone_id: str = "drone-1") -> tuple[Entity, bool, Sighting | None]:
        """Returns (entity, is_new, previous_sighting)."""
        self.note = None
        eid, sig, k = self._by_signature(det, frame_id)
        if eid is None and k == 1 and not _has_identity(det):
            # e.g. a thermal frame that only says "person": attach it to whoever was just here, instead of
            # inventing a second, anonymous person (and a second alert) for the same subject. If two
            # candidates fit, do not guess: keep it as its own entity.
            cands = self._recent_in_zone(det, ts, zone, frame_id)
            if len(cands) == 1:
                eid = cands[0]
            elif cands:
                self.note = f"{len(cands)} candidates in zone, not merged"
        elif eid is None and k == 1 and det.category == "vehicle":
            cands = self._same_vehicle_less_detail(det, ts, frame_id)
            if len(cands) == 1:
                eid = cands[0]
                self.note = f"matched to {eid}: same colour and type, make or model not named"
        is_new = eid is None
        if is_new:
            eid = f"E{len(self.entities) + 1}"
            self._by_sig[sig] = eid
            label = det.label if k == 1 else f"{det.label} #{k}"
            self.entities[eid] = Entity(eid, sig, label, det.category, det.obj_type)
            if k > 1:
                self.note = f"same frame as {self._by_sig[det.signature]}, kept apart"
        ent = self.entities[eid]
        prev = ent.sightings[-1] if ent.sightings else None
        ent.sightings.append(Sighting(ts, frame_id, zone, det.action, drone_id))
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
