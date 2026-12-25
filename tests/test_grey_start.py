# SPDX-License-Identifier: AGPL-3.0-only
"""The grey "Awaiting other players" view of a start (Dec 22, video of the original): "start_after_loaded_s" holds the start
that long after the last game has loaded, "mission_no_countdown" starts a Mission live at once."""
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_load_wait import REPLAY, Base, states  # noqa: E402

from sightline_dev import login_flow as lf  # noqa: E402


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class Grey(Base):
    def wait_for(self, what, seconds=2.0):
        end = time.time() + seconds
        while not what() and time.time() < end:
            time.sleep(0.01)
        return what()

    def test_the_start_comes_a_moment_after_the_last_load(self):
        self.settings.update(start_after_loaded_s=0.3, load_wait_max=5)
        lf._load_wait_join(self.a, False)
        self.assertEqual(lf.round_start_when_loaded(self.a), [])
        self.loaded(self.a)
        t0 = time.time()
        self.assertEqual(self.a.pushed, [])
        self.assertTrue(self.wait_for(lambda: self.a.pushed))
        self.assertGreater(time.time() - t0, 0.2)
        self.assertEqual(states(self.a.pushed)[:2], [b"\x94\x04", b"\x3b\x09"])

    def test_one_who_begins_to_load_meanwhile_is_waited_for(self):
        self.settings.update(start_after_loaded_s=0.15, load_wait_max=5)
        lf._load_wait_join(self.a, False)
        lf.round_start_when_loaded(self.a)
        self.loaded(self.a)
        lf._load_wait_join(self.b, False)
        time.sleep(0.3)
        self.assertEqual(self.a.pushed, [])
        lf.round_start_when_loaded(self.b)
        self.loaded(self.b)
        self.assertTrue(self.wait_for(lambda: self.a.pushed and self.b.pushed))

    def test_a_mission_has_no_countdown(self):
        lf._match_mode[self.a.launch_id] = 29
        with mock.patch.object(lf.bots, "BOTS_ENABLED", True), mock.patch.object(lf, "_live_after_countdown", return_value=True) as later:
            self.settings.update(countdown_live_wait=True, load_wait=False)
            self.assertEqual(states(lf.round_start(self.a)), [b"\x94\x04", b"\x3b\x09"])            # as before
            later.reset_mock()
            lf._round_started.discard(self.a.launch_id)
            self.settings["mission_no_countdown"] = True
            self.assertEqual(states(lf.round_start(self.a)), [b"\x94\x00", b"\x3b\x09", b"\x3b\x0a"])
            later.assert_not_called()
        self.assertEqual(lf.need_no_players(self.a), [])                                        # no second 3b 0a


if __name__ == "__main__":
    unittest.main()
