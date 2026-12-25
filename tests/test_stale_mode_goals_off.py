# SPDX-License-Identifier: AGPL-3.0-only
"""A new Secure Point or Search and Destroy match ends a decided Capture the Flag match's bot goals and a left Front
Line guard ring (Dec 13: in Secure Point one team's bots walked around the map while the other team's
captured). match_settings "stale_mode_goals_off"."""
import unittest

from sightline_dev import bots, ctf, login_flow


class StaleModeGoalsOff(unittest.TestCase):
    def setUp(self):
        saved_ctf = dict(ctf.S)
        saved = {k: bots._STATE.get(k) for k in ("objectives", "objective_guard", "ctf_objectives")}
        saved_ms = login_flow.match_settings
        saved_log = login_flow._log_event

        def restore():
            ctf.S.clear()
            ctf.S.update(saved_ctf)
            for k, v in saved.items():
                bots._STATE[k] = v
            login_flow.match_settings = saved_ms
            login_flow._log_event = saved_log
        self.addCleanup(restore)
        self.ms = saved_ms
        self.logged = []
        login_flow._log_event = lambda ev, **kw: self.logged.append((ev, kw))
        bots._STATE["ctf_objectives"] = True
        # a decided Capture the Flag match, still live
        ctf.S.clear()
        ctf.S.update(phase="live", map=1, win=3, score={0: 3, 1: 1},
                     flags={0: {"state": "home", "pos": [100.0, 0.0, 100.0]},
                            1: {"state": "home", "pos": [9000.0, 0.0, 9000.0]}})
        bots._STATE["objective_guard"] = {"team": 1, "near": 750.0, "far": 1600.0, "inside": 1, "at": [1.0, 2.0, 3.0]}

    def _settings(self, **kw):
        login_flow.match_settings = lambda: dict(self.ms(), **kw)

    def test_ctf_goals_come_back_every_tick_without_it(self):
        # the old behaviour: clearing once at the start lasts one tick
        self._settings(stale_mode_goals_off=False, scp_clear_bot_roles=True)
        login_flow._scp_clear_bot_roles()
        self.assertTrue(ctf.active())
        ctf._bot_objectives()
        self.assertEqual(sorted(bots._STATE["objectives"]), [0, 1])

    def test_secure_point_start_ends_them(self):
        self._settings(stale_mode_goals_off=True, scp_clear_bot_roles=True)
        login_flow._scp_clear_bot_roles()
        self.assertFalse(ctf.active())
        self.assertEqual(bots._STATE["objectives"], {})
        self.assertIsNone(bots._STATE["objective_guard"])
        self.assertEqual(ctf.tick([]), [])          # nothing more from the old match
        self.assertEqual(self.logged[0][0], "stale_mode_goals_off")
        self.assertEqual(self.logged[0][1]["what"], ["ctf", "guard"])

    def test_guard_ring_gone_for_a_zone_on_the_same_spot(self):
        self._settings(stale_mode_goals_off=True)
        bots._STATE["objective"] = [1.0, 2.0, 3.0]
        login_flow._stale_mode_goals_off()
        self.assertEqual(bots._guard_ring({"team": 1}, [1.0, 2.0, 3.0], [[1000.0, 2.0, 3.0]]), [])

    def test_nothing_stale_logs_nothing(self):
        self._settings(stale_mode_goals_off=True)
        ctf.reset()
        bots._STATE["objective_guard"] = None
        login_flow._stale_mode_goals_off()
        self.assertEqual(self.logged, [])

    def test_off_keeps_both(self):
        self._settings(stale_mode_goals_off=False)
        login_flow._stale_mode_goals_off()
        self.assertTrue(ctf.active())
        self.assertIsNotNone(bots._STATE["objective_guard"])


if __name__ == "__main__":
    unittest.main()
