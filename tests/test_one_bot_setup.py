# SPDX-License-Identifier: AGPL-3.0-only
"""One bot setup per match (Nov 18: the bots stood still for
a whole Dam match). Two players of a party came into a new match 0.1 s apart;
both openings set the bots up, the second replaced the bots the first
player's game had been given. Now the second opening of the same match keeps
the bots as they are, whichever order the two finish in."""
from pathlib import Path
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import login_flow  # noqa: E402

bots = login_flow.bots
REPLAY = Path(_REPLAY_17)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class OneSetup(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        self.calls = 0
        self.ids = []
        real_ids = bots.bot_player_ids

        def fake_setup(*a, **k):
            self.calls += 1
            self.ids = [7000 + self.calls]
            return list(self.ids)
        for p in (mock.patch.object(bots, "setup", side_effect=fake_setup),
                  mock.patch.object(bots, "bot_player_ids", side_effect=lambda: list(self.ids)),
                  mock.patch.dict(login_flow._MATCH_SERIAL, {"n": 500}),
                  mock.patch.dict(bots._STATE, {"setup_serial": None})):
            p.start()
            self.addCleanup(p.stop)
        self.real_ids = real_ids

    def opening(self, others=()):
        return login_flow.match_opening(41, login_flow.matchstate.FIRST_ENTITY, others, 1)

    def test_the_second_opening_of_a_match_keeps_its_bots(self):
        self.opening()
        self.assertEqual(self.calls, 1)
        self.opening()                       # the other party member, no round started yet
        self.assertEqual(self.calls, 1)
        self.assertEqual(bots._STATE["setup_serial"], (500, 1))

    def test_a_new_match_sets_them_up_again(self):
        self.opening()
        login_flow.new_match()               # the first player into an empty match
        self.opening()
        self.assertEqual(self.calls, 2)

    def test_another_mode_sets_them_up_again(self):
        self.opening()
        login_flow.match_opening(41, login_flow.matchstate.FIRST_ENTITY, (), 14)
        self.assertEqual(self.calls, 2)

    def test_the_old_way_when_switched_off(self):
        with mock.patch.object(login_flow, "match_settings", return_value={"one_bot_setup": False}):
            self.assertFalse(login_flow._bots_set_up_for_this_match())

    def test_two_at_once_set_up_once(self):
        errors = []

        def go():
            try:
                self.opening()
            except Exception as exc:          # pragma: no cover
                errors.append(exc)
        ts = [threading.Thread(target=go) for _ in range(2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(30)
        self.assertEqual(errors, [])
        self.assertEqual(self.calls, 1)


if __name__ == "__main__":
    unittest.main()
