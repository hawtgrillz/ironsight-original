# SPDX-License-Identifier: AGPL-3.0-only
"""Front Line's 5-minute extension against gamemode_frn.lua (Dec 18).

start_regen_domination_point(play_time, object_limit_time): the new limit is the old one + DEF_VALUE_2ND_TIME_LIMIT
(300 s), or, when point A was taken in extra time (play_time >= the limit), play_time + 300 s. check_timeout_game
looks at point A's score flag until point B opens (g_game_progress_state 2ST at complete_regen_domination_point), so
the 20 s while B gets ready can't end the match, even past the limit. test_frn covers A taken in time and the extra
time on A."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_frn import Base, frn, names, obj, scp  # noqa: E402


class LateCapture(Base):
    def take_a_late(self):
        self.run_until(290.0, step=0.5)
        for i in range(3):
            self.put(0x401 + i, 0, "a", 70 + i, dx=40 * i)
        return self.run_until(25.0, step=0.5)                       # 40,000 at x2: 20 s, taken at ~310 s

    def test_taken_in_extra_time_gets_300_s_from_the_capture(self):
        out = self.take_a_late()
        self.assertIn("check_complete_dom_a", names(out))
        regen = [m for m in out if m[0] == 0x98 and names([m]) == ["start_regen_dom_trg"]]
        self.assertEqual(len(regen), 1)
        _k, _t, _o, _s, play, limit, _e, _n = obj(regen[0])
        self.assertGreater(play, frn.STAGE_MS)                       # past the first limit
        self.assertEqual(limit, play + frn.STAGE_MS)                 # not 600 s: the capture + 300 s
        self.assertEqual(scp.S["limit_ms"], limit)

    def test_no_timeout_while_point_b_gets_ready(self):
        self.take_a_late()
        for i in range(3):
            self.leave(0x401 + i)
        out = self.run_until(18.0, step=0.5)                         # B opens 20 s after A was taken
        self.assertEqual(scp.S["phase"], "live")
        self.assertNotIn("ck_timeout_game_trg", names(out))


if __name__ == "__main__":
    import unittest
    unittest.main()
