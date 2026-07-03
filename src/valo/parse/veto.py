"""Parse VLR.gg's one-line veto summary.

Example input:
    "PRX ban Breeze; FNC ban Icebox; PRX pick Ascent; FNC pick Lotus; PRX ban Split; FNC ban Bind; Sunset remains"
"""
from __future__ import annotations

import re
from dataclasses import dataclass

STEP = re.compile(r"^(?P<team>.+?)\s+(?P<action>ban|pick)\s+(?P<map>.+)$", re.IGNORECASE)
DECIDER = re.compile(r"^(?P<map>.+?)\s+remains$", re.IGNORECASE)


@dataclass
class VetoStep:
    step: int
    team_tag: str | None  # None for the decider
    action: str           # ban / pick / decider
    map: str


def parse_veto(text: str) -> list[VetoStep]:
    steps: list[VetoStep] = []
    for raw in (part.strip() for part in text.split(";")):
        if not raw:
            continue
        if m := DECIDER.match(raw):
            steps.append(VetoStep(len(steps) + 1, None, "decider", m["map"].strip()))
        elif m := STEP.match(raw):
            steps.append(VetoStep(len(steps) + 1, m["team"].strip(), m["action"].lower(), m["map"].strip()))
        else:
            raise ValueError(f"unrecognised veto step: {raw!r}")
    return steps


def picked_by(steps: list[VetoStep]) -> dict[str, str | None]:
    """Map name -> tag of the team that picked it (None for the decider)."""
    out: dict[str, str | None] = {}
    for s in steps:
        if s.action == "pick":
            out[s.map] = s.team_tag
        elif s.action == "decider":
            out[s.map] = None
    return out
