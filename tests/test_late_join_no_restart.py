# SPDX-License-Identifier: AGPL-3.0-only
"""Someone who joins under way doesn't get the map's own start again (Dec 22, seen in the real game on Oceanfront: the join
CA had the docked ship and the unloaded crane, then the round-start batch started both runs from the sea)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

AID, OCEAN, STATION, DAM = 4243, 1007, 1024, 1009


def names(rows):
    return [m[2:2 + m[1]].decode("latin1") for m in rows if m[:1] == b"\x98"]


class NoRestart(unittest.TestCase):
    def setUp(self):
        self.map, self.settings = OCEAN, {}
        for p in (mock.patch.object(lf, "current_map", lambda: self.map),
                  mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.dict(lf._OCEAN_CA_AT, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def got(self, mode=1):
        rows = lf.tdm_map_reset(self.map, mode)
        return rows, lf._late_reset(AID, rows)

    def joined(self, s):
        lf._OCEAN_CA_AT[AID] = (lf._MATCH_SERIAL.get("n", 0), s)

    def test_oceanfront_at_every_stage(self):
        for s in (60, 100, 150, 200, 300, 500):
            for mode in (1, 14, 53):
                self.joined(float(s))
                rows, kept = self.got(mode)
                self.assertIn("run_ani_start_anima2", names(rows))
                left = names(kept)
                for gone in ("run_ani_start_anima2", "run_ani_start_ani2ma1", "main_start_ani", "act_trg_start_aniat1"):
                    self.assertNotIn(gone, left, (s, mode))
                self.assertEqual("on_off_start_hideon1" in left, s < 73, (s, mode))    # the blockers' first state
                self.assertIn("explosive_outline_1", left)                          # the mode's own rows stay

    def test_no_join_ca_no_change(self):
        rows, kept = self.got()
        self.assertEqual(rows, kept)
        lf._OCEAN_CA_AT[AID] = (lf._MATCH_SERIAL.get("n", 0) - 1, 300.0)             # an earlier match's
        self.assertEqual(rows, lf._late_reset(AID, rows))

    def test_a_train_doesn_t_start_once_more(self):
        self.map = STATION
        rows, kept = self.got()
        self.assertEqual(sorted(set(names(rows)) - set(names(kept))),
                         ["run_ani_train_ani2ma2", "run_ani_train_anima1", "start_wait_sd_on", "start_wait_train_s"])
        self.settings["late_join_no_restart"] = "ocean"
        self.assertEqual(self.got()[1], rows)

    def test_a_pose_stays(self):
        self.map = DAM
        rows, kept = self.got(14)
        self.assertIn("run_ani_t_gate1_anma1", names(kept))
        self.assertIn("fin_ani_t_gate1_anma1", names(kept))
        self.assertNotIn("run_ani_sw_crane1ama1", names(kept))

    def test_setting_off(self):
        self.joined(300.0)
        self.settings["late_join_no_restart"] = False
        rows, kept = self.got()
        self.assertEqual(rows, kept)


if __name__ == "__main__":
    unittest.main()
