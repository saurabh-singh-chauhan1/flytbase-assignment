"""Experiment B: catch the VLM contradicting itself.

On the cached real-video run, Gemini described a freight train as "passing through the main gate" but set its
structured action to "stopped", so the after-hours vehicle rule fired. Root cause: the response schema's action
enum had no word for "moving through the scene", so the model had to pick a static one.

Fixes:
  1. schema: "passing" added to the action enum (for future Gemini runs)
  2. VLMAnalyzer(consistency_check=True): if the action is static but the description says the same object is
     moving, use "passing". This also repairs output that is already cached.
This script compares the cached run with the check off and on. No API key or network needed.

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
from drone_agent.vlm import VLMAnalyzer, video_to_frames  # noqa: E402


def run(check: bool):
    video = json.loads((ROOT / "data" / "demo_video.json").read_text())
    analyzer = VLMAnalyzer(consistency_check=check)
    agent = SecurityAgent(analyzer=analyzer)
    agent.run(video_to_frames(video, datetime(2026, 12, 9, 23, 58)))
    return agent, analyzer


def main() -> None:
    off, _ = run(False)
    on, an = run(True)
    n_obj = sum(len(f.meta.get("objects") or []) for f in on.frames)

    print("### Cached real-video run (31 frames)\n")
    print("| Consistency check | Alerts | Objects corrected |")
    print("| --- | --- | --- |")
    print(f"| off | {len(off.alerts)} | - |")
    print(f"| on | {len(on.alerts)} | {len(an.corrections)} of {n_obj} |")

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
