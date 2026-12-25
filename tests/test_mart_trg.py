# SPDX-License-Identifier: AGPL-3.0-only
"""Mart's own trigger file (Dec 18, "Mart doors and moving parts"; read from
map_mart.wpg's mart.trg, 789 triggers). The PvP opening is main_start_trg -> main_mis_tr_off, which hides the
Mission's targets, blockades, bombs and walk-in zones and runs main_hud_on_off, main_mis_bl_off and main_mis_no_off.
Everything else is Mission: Demolition's own: its 31 walk-in zones (HUD, captions, weapons, the Orca), its moving
parts (the Orca's animations, an effect moving between two waypoints at the end), its 24 destructibles (the bomb
targets and the Mission's windows) and its door panels mis_obj_07..23 (main_mis_obj_on, from the Mission's start).
There is no F button (no input_ trigger) and no door, vent or shutter a PvP match opens. So our servers send Mart
its opening (tdm_map_reset), play nothing on it in PvP (map_triggers has no Mart), and close the door panels for the
bots only in the Mission (mission_doors.json)."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf, map_triggers as mt  # noqa: E402

DEV = Path(__file__).resolve().parents[1] / "sightline_dev"
OPENING = ("main_start_trg", "act_trg_start_trgat1", "main_mis_tr_off", "main_hud_on_off", "main_mis_bl_off",
           "main_mis_no_off")                       # mart.trg's start chain
DOOR_PANELS = {f"mis_obj_{i:02d}" for i in range(7, 24)}    # mart.trg main_mis_obj_on, the Mission's start only


class MartTrg(unittest.TestCase):
    def test_the_opening_is_marts_own_start_chain(self):
        names = {r[2:2 + r[1]].decode("latin1") for r in lf.tdm_map_reset(1006, 1) if r[0] == 0x98}
        for n in OPENING:
            self.assertIn(n, names)

    def test_nothing_to_press_in_pvp(self):
        self.assertIsNone(mt.DATA.get("1006"))
        self.assertNotIn(1006, mt.ELEVATORS)

    def test_the_door_panels_close_for_the_mission_only(self):
        d = json.loads((DEV / "mission_doors.json").read_text(encoding="utf-8"))
        m = (d.get("maps") or d)["1006"]
        self.assertEqual({x[0] for x in m["doors"]}, DOOR_PANELS)
        self.assertEqual(m["modes"], [32])


if __name__ == "__main__":
    unittest.main()
