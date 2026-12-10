"""Frame analyzer: turns a frame description into structured detections.

The baseline is a deterministic lexical parser so the prototype runs offline and is
testable. `Analyzer` is the seam where a VLM (BLIP / LLaVA / Claude vision) would plug
in for real pixels: it only has to return the same `Detection` objects.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

COLORS = ["blue", "white", "red", "black", "silver", "grey", "gray", "green", "yellow", "brown", "orange"]
MAKES = {
    "ford f150": ("Ford", "F150"), "ford f-150": ("Ford", "F150"), "f150": ("Ford", "F150"),
    "toyota camry": ("Toyota", "Camry"), "honda civic": ("Honda", "Civic"), "tesla model 3": ("Tesla", "Model 3"),
}
VEHICLE_TYPES = ["truck", "pickup", "van", "car", "suv", "motorcycle", "bike", "train", "bus"]
PERSON_WORDS = ["person", "man", "woman", "people", "intruder", "worker", "men", "women"]
ANIMAL_WORDS = ["dog", "cat", "deer"]
ACTIONS = {
    "entering": "entering", "enters": "entering", "entered": "entering",
    "leaving": "leaving", "leaves": "leaving", "exiting": "leaving", "walking away": "leaving",
    "parked": "parked", "stopped": "stopped",
    "climbing": "climbing", "jumping": "climbing",
    "loitering": "loitering", "standing": "standing", "crouching": "crouching", "lingering": "loitering",
    "walking": "walking", "running": "running", "unloading": "unloading", "opening": "opening",
    "spotted": "seen", "looking at the lock": "tampering", "tampering": "tampering", "holding a phone": "standing",
    # gaps found in Experiment D: moving objects described without one of the verbs above
    "passing": "passing", "crossing": "passing", "driving": "passing", "moving": "moving",
}
COUNTS = {"two": 2, "2": 2, "three": 3, "3": 3, "four": 4, "4": 4}
EMPTY_PATTERNS = re.compile(r"\b(empty|no activity|quiet|nothing)\b", re.I)


@dataclass
class Detection:
    category: str            # vehicle | person | animal
    obj_type: str            # truck, car, person, dog...
    color: str | None = None
    make: str | None = None
    model: str | None = None
    action: str | None = None
    attributes: dict = field(default_factory=dict)
    confidence: float = 0.9

    @property
    def label(self) -> str:
        if self.category == "person":
            outfit = self.attributes.get("outfit")
            return f"Person in {outfit}" if outfit else "Person"
        parts = [self.color.capitalize() if self.color else None, self.make, self.model]
        name = " ".join(p for p in parts if p)
        if not self.make:
            name = f"{name} {self.obj_type}".strip()
        return name[0].upper() + name[1:] if name else self.obj_type

    @property
    def signature(self) -> str:
        """Stable key for re-identification across frames."""
        if self.category == "person":
            return f"person:{self.attributes.get('outfit', 'unknown')}"
        return f"{self.category}:{self.color or '?'}:{self.make or '?'}:{self.model or '?'}:{self.obj_type}"


# "touching gate lock", "forcing the padlock", "cutting the chain": hands on a lock is tampering
TAMPER = re.compile(r"\b(?:touch|forc|pry|prying|pick|break|cut|fiddl|jiggl|mess|yank|kick)\w*\b.*\b(?:lock|padlock|latch|chain)s?\b", re.I)


def _find_action(text: str) -> str | None:
    if TAMPER.search(text):
        return "tampering"
    best, pos, blen = None, 10**9, 0
    for k, v in ACTIONS.items():
        i = text.find(k)
        if i != -1 and (i < pos or (i == pos and len(k) > blen)):
            best, pos, blen = v, i, len(k)
    return best


def _clauses(text: str) -> list[str]:
    return [c.strip() for c in re.split(r",| and (?=a |an |the |person|dog|[a-z]+ (?:car|truck|van))", text) if c.strip()]


class Analyzer:
    name = "lexical-v1"

    def analyze(self, description: str) -> list[Detection]:
        text = description.lower()
        if EMPTY_PATTERNS.search(text) and not any(w in text for w in PERSON_WORDS + VEHICLE_TYPES):
            return []
        dets: list[Detection] = []
        last: Detection | None = None
        for clause in _clauses(text):
            d = self._analyze_clause(clause)
            if d:
                dets.append(d)
                # "two blue F150 trucks": one detection per object, so the tracker can keep them apart
                n = next((v for k, v in COUNTS.items() if re.search(rf"\b{k}\b", clause)), 1)
                dets += [replace(d, attributes=dict(d.attributes)) for _ in range(n - 1)]
                last = d
            elif last is not None:
                # clause like "looking at the lock" refines previous subject
                a = _find_action(clause)
                if a in ("tampering", "climbing", "loitering"):
                    last.action = a
        return dets

    def _analyze_clause(self, c: str) -> Detection | None:
        action = _find_action(c)
        # person
        # plurals count only with a number ("two people"); "a lot full of trucks" is background, not an object
        counted = any(re.search(rf"\b{k}\b", c) for k in COUNTS)
        plural = "|people|persons|men|women|intruders|workers" if counted else ""
        m = re.search(rf"\b(person|man|woman|intruder|worker{plural})\b(?: in (?:a |an )?([a-z]+ [a-z]+|[a-z]+))?", c)
        if m:
            if action in ("moving", "passing"):
                action = "walking"
            outfit = m.group(2)
            if outfit and outfit.split()[-1] in ("standing", "walking", "near", "at"):
                outfit = None
            return Detection("person", "person", action=action, attributes={"outfit": outfit} if outfit else {})
        for a in ANIMAL_WORDS:
            if re.search(rf"\b{a}\b", c):
                return Detection("animal", a, action=action, confidence=0.8)
        if action == "moving":
            action = "passing"
        vtype = next((v for v in VEHICLE_TYPES if re.search(rf"\b{v}{'s?' if counted else ''}\b", c)), None)
        make = model = None
        for k, (mk, md) in MAKES.items():
            if k in c:
                make, model = mk, md
                break
        if vtype or make:
            if not vtype:
                vtype = "truck" if model == "F150" else "car"
            if vtype == "pickup":
                vtype = "truck"
            color = next((col for col in COLORS if re.search(rf"\b{col}\b", c)), None)
            if color == "gray":
                color = "grey"
            return Detection("vehicle", vtype, color, make, model, action)
        return None
