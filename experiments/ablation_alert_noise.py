"""Experiment A: how much does each noise control cut alerts, and does it lose any incident?

The agent has two noise controls:
  1. per-entity cooldowns: the same rule does not re-fire for the same object within its cooldown
  2. severity gate: rules are ordered by severity and only the most severe one fires per sighting
We switch each off and compare on the curated day and a 20,000-frame random day.
Incidents = alerts about the same object (or the drone) less than 45 min apart, as the dashboard shows them.

Run from the repo root:  python experiments/ablation_alert_noise.py
"""
from __future__ import annotations

import sys
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from drone_agent import SecurityAgent, random_day, scripted_day  # noqa: E402
from drone_agent.rules import RULES  # noqa: E402

SECURITY = {"CRITICAL", "HIGH", "MEDIUM"}


class NoSeverityGate(SecurityAgent):
    """Evaluates every rule on every sighting instead of stopping at the first (most severe) that fires."""

    def _eval(self, *args) -> bool:
        super()._eval(*args)
        return False  # the caller breaks out of the rule loop only on True


def make(variant: str) -> SecurityAgent:
    no_cd = [replace(r, cooldown=timedelta(0)) for r in RULES]
    return {
        "full (cooldown + severity gate)": lambda: SecurityAgent(),
        "no cooldown": lambda: SecurityAgent(rules=no_cd),
        "no severity gate": lambda: NoSeverityGate(),
        "neither": lambda: NoSeverityGate(rules=no_cd),
    }[variant]()


VARIANTS = ["full (cooldown + severity gate)", "no cooldown", "no severity gate", "neither"]


def pairs(agent: SecurityAgent) -> set[tuple]:
    """Distinct (rule, object) pairs. Repeats of the same pair are noise for the operator."""
    return {(a.rule, a.entity_id or a.zone) for a in agent.alerts}


def daytime_security(agent: SecurityAgent) -> int:
    return sum(a.severity in SECURITY and 8 <= a.ts.hour < 18 for a in agent.alerts)


def main() -> None:
    day = scripted_day()
    base = make(VARIANTS[0]); base.run(day)
    base_inc = pairs(base)

    print("### Curated day (39 frames)\n")
    print("| Variant | Alerts | Incidents | (rule, object) pairs | Repeats | Baseline pairs kept | Daytime security alerts | By severity |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for v in VARIANTS:
        a = make(v); a.run(day)
        inc = pairs(a)
        sev = Counter(x.severity for x in a.alerts)
        sev_s = ", ".join(f"{k} {sev[k]}" for k in ("CRITICAL", "HIGH", "MEDIUM", "WARNING") if sev[k])
        print(f"| {v} | {len(a.alerts)} | {len(a.incidents())} | {len(inc)} | {len(a.alerts) - len(inc)} | "
              f"{len(base_inc & inc)}/{len(base_inc)} | {daytime_security(a)} | {sev_s} |")

    n = 20000
    frames = random_day(n=n, seed=7)
    print(f"\n### Random day ({n:,} frames, seed 7)\n")
    print("| Variant | Alerts | Alerts per 1,000 frames | Incidents (45-min grouping) | (rule, object) pairs |")
    print("| --- | --- | --- | --- | --- |")
    for v in VARIANTS:
        a = make(v); a.run(frames)
        print(f"| {v} | {len(a.alerts):,} | {len(a.alerts) * 1000 / n:.0f} | {len(a.incidents()):,} | {len(pairs(a)):,} |")


if __name__ == "__main__":
    main()
