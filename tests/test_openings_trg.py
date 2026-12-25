# SPDX-License-Identifier: AGPL-3.0-only
"""The match openings of the maps whose Secure Point opening is by rule (Dec 18), against
their own trigger files (the install's map_ironwork.wpg / map_tower.wpg). ironwork.trg: main_start_trg is its one
trigger live from the start, and the 14 it sets off (the start's hide layer, the two cranes' first moves) all send a
packet; our opening (Team Deathmatch's recorded rows, which Secure Point sends too) holds every one and nothing else
of the map's beside the outlines. tower.trg has no start chain (26 triggers: the centre's F button chain, camera shakes,
death zones): its opening is the 30 outlines."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

IRONWORK_START = {"main_start_trg", "act_trg_start_trgat1", "act_trg_start_trgat2", "act_trg_start_trgat4",
                  "main_start_hide", "on_off_start_hideon2", "on_off_start_hideon3", "on_off_start_hideon4",
                  "main_wp_ani1_1", "main_wp_ani2_1", "mov_obj_wp_ani1_1mo1", "mov_obj_wp_ani2_1mo1",
                  "on_off_wp_ani1_1on1", "on_off_wp_ani2_1on1"}      # ironwork.trg, from main_start_trg


def names(map_id, mode):
    return {r[2:2 + r[1]].decode("latin1") for r in lf.tdm_map_reset(map_id, mode) if r[0] == 0x98}


def own(ns):
    return {n for n in ns if not n.startswith(("explosive_outline", "switch_outline"))}


class Openings(unittest.TestCase):
    def test_ironwork_sends_its_whole_start_chain(self):
        for mode in (1, 14, 5):
            self.assertEqual(own(names(1008, mode)), IRONWORK_START, mode)

    def test_tower_has_no_start_chain(self):
        for mode in (1, 14, 64):
            ns = names(1019, mode)
            self.assertEqual(own(ns), set(), mode)
            self.assertEqual(len(ns), 30, mode)

    def test_broadcast_has_none_either(self):
        """ broadcast.trg is empty (22 bytes) and Broadcast's map script sets nothing for these modes: its
        opening is the 30 outlines in every mode, and nothing stops them between rounds (its Secure Point between-rounds
        reset, recorded: 40). on the current build's files: the trigger file is still empty; broadcast.lua
        (missing from the 2019 build) only sets barrier_max_size, for Battle Royal, which the game doesn't list
        Broadcast under; no init_trigger_restart_round."""
        for mode in (1, 14, 58):
            ns = names(1013, mode)
            self.assertEqual(own(ns), set(), mode)
            self.assertEqual(len(ns), 30, mode)
        self.assertEqual(len(lf.scp.SCP_MAPS["1013"]["round_reset"]), 40)


if __name__ == "__main__":
    unittest.main()
