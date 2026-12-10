"""Experiment B: catch the VLM contradicting itself.

On the cached real-video run, Gemini described a freight train as "passing through the main gate" but set its
structured action to "stopped", so the after-hours vehicle rule fired. Root cause: the response schema's action
enum had no word for "moving through the scene", so the model had to pick a static one.

Fixes:
  1. schema: "passing" added to the action enum (for future Gemini runs)
  2. VLMAnalyzer(consistency_check=True): if the action is static but the description says the same object is
     moving, use "passing". This also repairs output that is already cached.
This script compares the cached run with the check (and the tracker's short-range re-ID) off and on.
No API key or network needed.

Run from the repo root:  python experiments/vlm_consistency.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from drone_agent import SecurityAgent  # noqa: E402
from drone_agent import tracker  # noqa: E402
from drone_agent.vlm import VLMAnalyzer, video_to_frames  # noqa: E402


def run(check: bool, short_range_reid: bool = True):
    video = json.loads((ROOT / "data" / "demo_video.json").read_text())
    analyzer = VLMAnalyzer(consistency_check=check)
    saved = tracker._has_identity
    if not short_range_reid:  # every detection counts as identifiable, so none is attached to a recent entity
        tracker._has_identity = lambda det: True
    try:
        agent = SecurityAgent(analyzer=analyzer)
        agent.run(video_to_frames(video, datetime(2026, 12, 9, 23, 58)))
    finally:
        tracker._has_identity = saved
    return agent, analyzer


def main() -> None:
    print("### Cached real-video run (31 frames): alerts with each fix on or off\n")
    print("| Consistency check | Short-range re-ID | Alerts | Unique objects |")
    print("| --- | --- | --- | --- |")
    for check, reid in [(False, False), (True, False), (False, True), (True, True)]:
        a, _ = run(check, reid)
        print(f"| {'on' if check else 'off'} | {'on' if reid else 'off'} | {len(a.alerts)} | {len(a.tracker.entities)} |")

    off, _ = run(False)
    on, an = run(True)
    n_obj = sum(len(f.meta.get("objects") or []) for f in on.frames)
    print(f"\nThe consistency check changed {len(an.corrections)} of {n_obj} Gemini objects.")

    print("\nCorrections:")
    for fid, subj, old, desc in an.corrections:
        print(f"- frame {fid}: {subj} '{old}' -> 'passing'  (\"{desc}\")")

    removed = {(a.rule, a.message) for a in off.alerts} - {(a.rule, a.message) for a in on.alerts}
    print("\nAlerts removed by the check:")
    for rule, msg in sorted(removed):
        print(f"- [{rule}] {msg}")
    print("\nAlerts kept:")
    for a in on.alerts:
        print(f"- [{a.severity}] {a.message}")


if __name__ == "__main__":
    main()
