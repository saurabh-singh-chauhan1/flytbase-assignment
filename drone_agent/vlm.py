"""Real-video path: a VLM (Gemini) watches the clip and emits frame descriptions + objects,
which then flow through the SAME tracker / rules / index as the simulated feed.

Also: an LLM answerer for open follow-up questions, grounded on the agent's memory.
"""
from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from .analyzer import Analyzer, Detection
from .simulator import DAY, ZONES, Frame, _telemetry

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = "gemini-2.5-flash"

FRAME_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "summary": {"type": "STRING", "description": "One sentence summarising the whole video for a security operator."},
        "frames": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "t": {"type": "STRING", "description": "Offset in the video, MM:SS"},
                    "zone": {"type": "STRING", "enum": [z for z in ZONES if z != "dock"] + ["other"]},
                    "description": {"type": "STRING"},
                    "objects": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "category": {"type": "STRING", "enum": ["person", "vehicle", "animal"]},
                                "type": {"type": "STRING"},
                                "color": {"type": "STRING"},
                                "make": {"type": "STRING"},
                                "outfit": {"type": "STRING"},
                                "action": {"type": "STRING", "enum": ["entering", "leaving", "passing", "parked", "stopped", "standing", "walking",
                                                                      "running", "climbing", "crouching", "loitering", "tampering", "seen"]},
                            },
                            "required": ["category", "type", "action"],
                        },
                    },
                },
                "required": ["t", "zone", "description", "objects"],
            },
        },
    },
    "required": ["summary", "frames"],
}

VIDEO_PROMPT = """You are the perception module of a drone security agent watching a property.
Sample the video about every 3-5 seconds and also on every scene change. For each sampled frame give:
- t: offset MM:SS
- zone: the closest property zone (main gate, parking lot, garage, warehouse, back fence, perimeter road) or "other"
- description: one plain sentence in the style "Person in dark hoodie walking near back fence" or
  "White pickup truck parked in parking lot". Name colours, vehicle types/makes if visible, clothing, and what they are doing.
- objects: every person / vehicle / animal visible, with category, type, color, make (if known), outfit (people), action.
Rules:
- Only include shots from a drone / aerial / security-camera viewpoint. SKIP interviews, talking heads,
  title cards, product shots and ground-level B-roll.
- Re-identification matters: when the same person or vehicle appears again, describe them with EXACTLY the
  same colour/outfit/type words as before (e.g. always "person in dark jacket").
- Use short outfit phrases (2-3 words, e.g. "dark jacket"). Describe only what is visible; ignore on-screen text and narration.
- Use plain vehicle types (car, truck, van, motorcycle, bus, train). Do not list the patrol drone itself as an object.
Then give a one-sentence summary of the whole video, focused on security-relevant activity."""


# the patrol drone films the scene: it is the observer, never a tracked object
OBSERVER_TYPES = {"drone", "uav", "quadcopter", "multirotor", "aerial drone"}
# one word per vehicle type, so "silver hatchback" and "silver car" re-identify as one car
VEHICLE_SYNONYMS = {"pickup": "truck", "pickup truck": "truck", "lorry": "truck", "hatchback": "car", "sedan": "car",
                    "saloon": "car", "coupe": "car", "wagon": "car", "estate": "car", "automobile": "car",
                    "minivan": "van", "motorbike": "motorcycle", "scooter": "motorcycle"}


class GeminiError(RuntimeError):
    pass


FALLBACK_MODELS = ["gemini-flash-latest", "gemini-2.5-flash-lite"]


def _call(api_key: str, model: str, parts: list, schema: dict | None = None, timeout: int = 300) -> str:
    """Retries transient errors (429/5xx) with backoff, then falls back to other Flash models."""
    import time
    last: Exception | None = None
    for m in [model] + [f for f in FALLBACK_MODELS if f != model]:
        for attempt in range(3):
            try:
                return _call_once(api_key, m, parts, schema, timeout)
            except GeminiError as e:
                last = e
                if not any(f"HTTP {c}" in str(e) for c in (429, 500, 502, 503, 504)):
                    raise
                time.sleep(2 * (attempt + 1))
    raise last  # type: ignore[misc]


def _call_once(api_key: str, model: str, parts: list, schema: dict | None = None, timeout: int = 300) -> str:
    body: dict = {"contents": [{"parts": parts}], "generationConfig": {"temperature": 0}}
    if schema:
        body["generationConfig"].update({"responseMimeType": "application/json", "responseSchema": schema})
    req = urllib.request.Request(API.format(model=model), data=json.dumps(body).encode(),
                                 headers={"x-goog-api-key": api_key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        raise GeminiError(f"Gemini HTTP {e.code}: {e.read().decode()[:300]}") from e
    try:
        return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"] if not p.get("thought"))
    except (KeyError, IndexError) as e:
        raise GeminiError(f"Unexpected Gemini response: {str(data)[:300]}") from e


def describe_video(api_key: str, youtube_url: str | None = None, video_bytes: bytes | None = None,
                   mime: str = "video/mp4", model: str = DEFAULT_MODEL) -> dict:
    """Returns {"summary": str, "frames": [{t, zone, description, objects}], "source": ..., "model": ...}."""
    if youtube_url:
        media = {"file_data": {"file_uri": youtube_url}}
    elif video_bytes:
        if len(video_bytes) > 19 * 1024 * 1024:
            raise GeminiError("Upload a clip under 19 MB (inline limit), or use a YouTube link.")
        media = {"inline_data": {"mime_type": mime, "data": base64.b64encode(video_bytes).decode()}}
    else:
        raise GeminiError("Give a YouTube URL or a video file.")
    out = json.loads(_call(api_key, model, [media, {"text": VIDEO_PROMPT}], FRAME_SCHEMA))
    out["source"] = youtube_url or "uploaded clip"
    out["model"] = model
    return out


def video_to_frames(video: dict, start: datetime | None = None) -> list[Frame]:
    """Map VLM output onto agent Frames; video offset is added to a chosen wall-clock start (e.g. 23:58)."""
    start = start or DAY.replace(hour=23, minute=58)
    frames, battery = [], 92.0
    for i, f in enumerate(sorted(video.get("frames", []), key=lambda f: _offset(f["t"])), start=1):
        ts = start + timedelta(seconds=_offset(f["t"]))
        zone = f.get("zone") if f.get("zone") in ZONES else "perimeter road"
        battery -= 0.3
        fr = Frame(i, ts, _telemetry(ts, zone, battery), f["description"], meta={"objects": f.get("objects", []), "t": f["t"]})
        frames.append(fr)
    return frames


def _offset(t: str) -> int:
    parts = [int(p) for p in str(t).split(":") if p.strip().isdigit()]
    s = 0
    for p in parts:
        s = s * 60 + p
    return s


# A static action contradicted by a motion verb in the same frame's description, e.g.
# description "Freight train passing through the main gate" but action "stopped".
_STATIC_ACTIONS = {"stopped", "parked", "standing", "loitering", "crouching"}
_MOTION_RE = re.compile(r"\b(passing|crossing|driving|moving|riding|speeding|travell?ing)\b")


class VLMAnalyzer(Analyzer):
    """Uses the VLM's structured objects when a frame has them; falls back to the lexical parser.

    consistency_check: when the structured action says an object is static but the description says that
    same object is moving, trust the description and use "passing". Corrections are kept in .corrections.
    """
    name = "gemini-vlm+lexical"

    def __init__(self, consistency_check: bool = True) -> None:
        self.consistency_check = consistency_check
        self.corrections: list[tuple[int, str, str, str]] = []  # (frame_id, type, old action, description)

    def _checked_action(self, frame: Frame, o: dict, action: str | None) -> str | None:
        if not (self.consistency_check and action in _STATIC_ACTIONS):
            return action
        desc = frame.description.lower()
        subject = (o.get("type") or o.get("category") or "").lower()
        if subject and subject in desc and _MOTION_RE.search(desc) and action not in desc:
            self.corrections.append((frame.frame_id, subject, action, frame.description))
            return "passing"
        return action

    def analyze_frame(self, frame: Frame) -> list[Detection]:
        objs = frame.meta.get("objects")
        if not objs:
            return self.analyze(frame.description)
        dets = []
        for o in objs:
            cat = o.get("category", "person")
            color = (o.get("color") or "").lower() or None
            if color in ("unknown", "n/a", "none"):
                color = None
            action = self._checked_action(frame, o, o.get("action") or None)
            if cat == "person":
                outfit = (o.get("outfit") or "").lower().strip() or None
                if outfit in ("unknown", "n/a", "none"):
                    outfit = None
                dets.append(Detection("person", "person", action=action, attributes={"outfit": outfit} if outfit else {}, confidence=0.8))
            elif cat == "vehicle":
                make = (o.get("make") or "").strip() or None
                if make and make.lower() in ("unknown", "n/a", "none"):
                    make = None
                vtype = (o.get("type") or "vehicle").lower().strip()
                if vtype in OBSERVER_TYPES:
                    continue
                vtype = VEHICLE_SYNONYMS.get(vtype, vtype)
                dets.append(Detection("vehicle", vtype, color, make, None, action, confidence=0.8))
            else:
                dets.append(Detection("animal", (o.get("type") or "animal").lower(), color, action=action, confidence=0.7))
        return dets


ANSWER_PROMPT = """You are a drone security analyst agent. Answer the operator's question using ONLY the agent memory below.
Be concise (max 6 lines), cite times (HH:MM) and frame ids, and end with a recommendation if relevant.
If the memory does not contain the answer, say so.

=== AGENT MEMORY ===
{context}
=== QUESTION ===
{question}"""


def llm_answer(api_key: str, question: str, context: str, model: str = DEFAULT_MODEL) -> str:
    return _call(api_key, model, [{"text": ANSWER_PROMPT.format(context=context, question=question)}], timeout=90).strip()
