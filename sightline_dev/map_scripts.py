# SPDX-License-Identifier: AGPL-3.0-only
"""PvP maps whose moving parts run from the map's own trigger script (Dec 17).

Downtown (1021) has no official recording to replay (map_triggers.py replays recorded chains for the other maps), so
its trams run from downtown.trg itself through mission.py's trigger engine (map_scripts.json, tools/map_scripts.py):
a player presses one of the four tram switches t_tram1..4 (F: the game sends ActTrigger input_f_t_tramN), the switch
lamps change, the wait timer on_wait_tram_ani runs a second, then tram01 plays vehicle_02\\tram_ani.bea (701
frames at 30 a second, 23.4 s) and finishes; a press while the tram is moving does nothing (the script's own
is_playing_animation check).
"""
from __future__ import annotations

import json
import os

from . import mission

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "map_scripts.json")
# each map's animation length (the one animated object of its script): Downtown's tram_ani.bea
ANIM_S = {1021: 701 / 30.0}


def _load() -> dict:
    try:
        with open(PATH, encoding="utf-8") as fh:
            return json.load(fh).get("maps", {})
    except (OSError, ValueError):
        return {}


DATA = _load()


def has(map_id) -> bool:
    try:
        return str(int(map_id)) in DATA
    except (TypeError, ValueError):
        return False


def new_run(map_id, now: float, obj_clock=None):
    """A trigger-script run for the map, or None. obj_clock (the match clock, ms; login_flow's
    "map_script_obj_state"): the tram's finish stamps tram_ani's state too, so the next run event carries the
    flag that sends the tram back (mission.Run.obj_clock)."""
    if not has(map_id):
        return None
    mid = int(map_id)
    run = mission.Run(mid, now, anim_s=ANIM_S.get(mid, mission.ANIM_S), data=DATA[str(mid)])
    run.obj_clock = obj_clock
    return run
