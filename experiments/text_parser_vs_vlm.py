"""Experiment D: is the cheap text parser good enough?

The agent has two analyzers that both return Detection objects:
  - the lexical parser (offline, free, deterministic) reads a frame's text description
  - Gemini returns structured objects (category, outfit/type, action) for each frame of real video
When Gemini returns no objects for a frame, the agent falls back to the lexical parser on Gemini's own description.
Here we run the lexical parser on all 31 cached Gemini descriptions and compare it with Gemini's structured objects.
Gemini's objects are the reference, but they are not ground truth (see Experiment B), so disagreements are listed.

Run from the repo root:  python experiments/text_parser_vs_vlm.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from drone_agent.analyzer import Analyzer  # noqa: E402


def norm_outfit(s: str | None) -> str | None:
    s = (s or "").lower().strip()
    return None if s in ("", "unknown", "n/a", "none") else s


def main() -> None:
    frames = json.loads((ROOT / "data" / "demo_video.json").read_text())["frames"]
    lex = Analyzer()

    with_obj = cat_match = 0
    person_pairs = outfit_match = action_match = 0
    fallback_frames = fallback_dets = 0
    disagreements = []

    for f in frames:
        g = f.get("objects") or []
        l = lex.analyze(f["description"])
        if not g:
            if l:
                fallback_frames += 1
                fallback_dets += len(l)
                disagreements.append((f["t"], "Gemini: none", "parser: " + ", ".join(d.label for d in l), f["description"]))
            continue
        with_obj += 1
        gc, lc = Counter(o["category"] for o in g), Counter(d.category for d in l)
        if gc == lc:
            cat_match += 1
        else:
            disagreements.append((f["t"], f"Gemini: {dict(gc)}", f"parser: {dict(lc)}", f["description"]))
        gp = [o for o in g if o["category"] == "person"]
        lp = [d for d in l if d.category == "person"]
        for o, d in zip(gp, lp):
            person_pairs += 1
            outfit_match += norm_outfit(o.get("outfit")) == norm_outfit(d.attributes.get("outfit"))
            same = (o.get("action") or "seen") == (d.action or "seen")
            action_match += same
            if not same:
                disagreements.append((f["t"], f"Gemini action: {o.get('action')}", f"parser action: {d.action}", f["description"]))
        gv = [o for o in g if o["category"] == "vehicle"]
        lv = [d for d in l if d.category == "vehicle"]
        for o, d in zip(gv, lv):
            if (o.get("action") or "seen") != (d.action or "seen"):
                disagreements.append((f["t"], f"Gemini action: {o.get('action')}", f"parser action: {d.action}", f["description"]))

    pct = lambda a, b: f"{a}/{b} ({100 * a / b:.0f}%)" if b else "-"
    print(f"### Lexical parser vs Gemini structured output ({len(frames)} cached frames)\n")
    print("| Measure | Agreement |")
    print("| --- | --- |")
    print(f"| Frames where Gemini returned objects: same object categories found | {pct(cat_match, with_obj)} |")
    print(f"| Matched people: same outfit | {pct(outfit_match, person_pairs)} |")
    print(f"| Matched people: same action | {pct(action_match, person_pairs)} |")
    print(f"| Frames where Gemini returned no objects but the parser found some | "
          f"{fallback_frames} of {len(frames) - with_obj} ({fallback_dets} detections) |")
    print("\nDisagreements:")
    for t, a, b, desc in disagreements:
        print(f"- {t}: {a} vs {b}  (\"{desc}\")")


if __name__ == "__main__":
    main()
