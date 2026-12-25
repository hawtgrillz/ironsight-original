# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17 (original-100%): a custom room's Secure Point / Capture the Flag score is the match's goal when it is one of
the game's own choices (gamemode_info.xml custom_score_list), behind match_settings "room_objective_goal"."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sightline_dev import login_flow as lf  # noqa: E402
try:  # the round thread off: it pumps (and resets) the match state these tests set up by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401


class RoomObjectiveGoal(unittest.TestCase):
    def setUp(self):
        self.settings = {"room_objective_goal": True}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        old = lf.bots._STATE.get("room_goal")
        self.addCleanup(lf.bots._STATE.__setitem__, "room_goal", old)

    def test_the_games_choices(self):
        self.assertEqual(lf.ROOM_GOAL_CHOICES[14], (2, 3, 5, 7))
        self.assertEqual(lf.ROOM_GOAL_CHOICES[53], (3, 5, 7, 9))

    def test_secure_point_room_keeps_a_choice(self):
        for asked in (2, 3, 5, 7):
            self.assertEqual(lf.room_goal(14, asked), asked)
            self.assertEqual(lf.room_goal(64, asked), asked)
        self.assertEqual(lf.room_goal(14, 4), 3)                  # not a choice: the mode's own
        self.assertEqual(lf.room_goal(14, 100), 3)                # a TDM room switched to Secure Point
        self.assertEqual(lf.room_goal(58, 5), 3)                  # Secure Point Rank: 3 only
        self.assertEqual(lf.room_goal(64, 9), 2)

    def test_ctf_room_keeps_a_choice(self):
        self.assertEqual(lf.room_goal(53, 7), 7)
        self.assertEqual(lf.room_goal(68, 9), 9)
        self.assertEqual(lf.room_goal(53, 100), lf.ctf.WIN_SCORE)

    def test_off_is_as_before(self):
        self.settings = {}
        self.assertEqual(lf.room_goal(14, 5), 3)
        self.assertEqual(lf.room_goal(53, 7), lf.ctf.WIN_SCORE)
        self.assertIsNone(lf._room_goal_asked({"mode": 14, "score": 5}))

    def test_the_room_carries_it_to_its_match(self):
        self.assertEqual(lf._room_goal_asked({"mode": 14, "score": 5}), 5)
        self.assertEqual(lf._room_goal_asked({"mode": 53, "score": 9}), 9)
        self.assertIsNone(lf._room_goal_asked({"mode": 14, "score": 3}))     # the mode's own: nothing to carry
        self.assertIsNone(lf._room_goal_asked({"mode": 14, "score": 4}))
        self.assertEqual(lf._room_goal_asked({"mode": 1, "score": 50}), 50)  # other modes as before

    def test_match_goal_and_the_secure_point_start(self):
        lf.bots._STATE["room_goal"] = 5
        self.assertEqual(lf.match_goal(14), 5)
        got = {}
        with mock.patch.object(lf.scp, "start_match", lambda map_id, win, mode, round_ms: got.update(win=win) or []), \
                mock.patch.object(lf.scp, "mode_info", lambda *a: b""), \
                mock.patch.object(lf, "tdm_map_reset", lambda *a, **k: []), \
                mock.patch.object(lf, "room_value", lambda k: None):
            lf.scp_round_start(False, 14)
            self.assertEqual(got["win"], 5)
            lf.bots._STATE["room_goal"] = 4                         # not a choice
            lf.scp_round_start(False, 14)
            self.assertEqual(got["win"], 3)
            self.settings = {}
            lf.bots._STATE["room_goal"] = 5
            lf.scp_round_start(False, 14)
            self.assertEqual(got["win"], 3)

    def test_original_copy_has_it_on(self):
        with open(ROOT / "sightline_dev" / "original_settings.json", encoding="utf-8") as fh:
            self.assertIs(json.load(fh).get("room_objective_goal"), True)


if __name__ == "__main__":
    unittest.main()
