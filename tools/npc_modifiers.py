# SPDX-License-Identifier: AGPL-3.0-only
"""Build sightline_dev/npc_modifiers.json from the game's npc_modifier.xml: each modifier's NPC aim and gun damage.

npc_modifier.xml is a flat list of <npc_modifier> rows; a row with a <name> starts a modifier and the rows after it
without one belong to it. The values used by the server (login_flow "npc_modifiers", bots._npc_mod_diff):

- ai_accuracy min / max / to_max_time (ms) / range_min (cm) / range_min_accuracy: the share of shots that land, going
  from min to max over to_max_time on one target, and range_min_accuracy within range_min of it;
- gun_info damage / damage_sub: multipliers on the gun's damage (the Takeover tiers step x1.1 each: 0.5, 0.55,
  0.605 ...).

    python3 -I tools/npc_modifiers.py <game_script>/npc_modifier.xml sightline_dev/npc_modifiers.json
"""
from __future__ import annotations

import json
import re
import sys

KEEP = {"ai_accuracy.min": "min", "ai_accuracy.max": "max", "ai_accuracy.to_max_time": "ramp_ms",
        "ai_accuracy.range_min": "near_cm", "ai_accuracy.range_min_accuracy": "near",
        "gun_info.damage": "damage", "gun_info.damage_sub": "damage_sub"}


def parse(text: str) -> dict:
    out: dict = {}
    cur = None
    for row in re.findall(r"<npc_modifier>(.*?)</npc_modifier>", text, re.S):
        name = re.search(r"<name>(.*?)</name>", row)
        if name:
            cur = name.group(1).strip()
        ty = re.search(r"<modifier_type>(.*?)</modifier_type>", row)
        nm = re.search(r"<modifier_name>(.*?)</modifier_name>", row)
        val = re.search(r"<value>(.*?)</value>", row)
        if cur is None or not (ty and nm and val):
            continue
        key = KEEP.get(f"{ty.group(1).strip()}.{nm.group(1).strip()}")
        if key is None:
            continue
        try:
            out.setdefault(cur, {})[key] = float(val.group(1))
        except ValueError:
            continue
    return out


def main(argv: list[str]) -> int:
    with open(argv[1], encoding="utf-8", errors="replace") as fh:
        mods = parse(fh.read())
    doc = {"_about": "npc_modifier.xml's NPC aim and gun damage per modifier (tools/npc_modifiers.py)",
           "modifiers": dict(sorted(mods.items()))}
    with open(argv[2], "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, sort_keys=False)
        fh.write("\n")
    print(f"{len(mods)} modifiers -> {argv[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
