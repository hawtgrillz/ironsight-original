# SPDX-License-Identifier: AGPL-3.0-only
"""LeaveRoom 32's answer (Nov 9: Esc, Confirm in a Quick Play waiting
room went to the lobby's main screen, not back to the Play menu)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf, matchstate  # noqa: E402

LAUNCH = b"L" * 16


class S:
    launch_id, account_id = LAUNCH, 4242


class LeaveRoomReply(unittest.TestCase):
    def setUp(self):
        real = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", real)
        self.addCleanup(matchstate.MATCH.players.pop, LAUNCH, None)
        self.addCleanup(lf._round_clock.pop, LAUNCH, None)

    def test_as_official_by_default(self):
        lf.match_settings = lambda: {}
        self.assertEqual(lf._leave_room_reply(S(), b"SL"), [bytes.fromhex("320100000000"), b"\x2e", b"SL"])

    def test_trial_waiting_room_gets_no_enter_lobby(self):
        lf.match_settings = lambda: {"room_leave_lobby": False}
        self.assertEqual(lf._leave_room_reply(S(), b"SL"), [bytes.fromhex("320100000000"), b"SL"])
        matchstate.MATCH.players[LAUNCH] = matchstate.Player(LAUNCH, 4242, "x", 0x777, 1)
        lf._round_clock[LAUNCH] = 1.0                    # in a match: as official
        self.assertEqual(lf._leave_room_reply(S(), b"SL"), [bytes.fromhex("320100000000"), b"\x2e", b"SL"])

    def test_quick_play_waiting_room_gets_the_result_its_view_leaves_on(self):
        """Nov 10, a player: 32 01 kept the waiting room open (its view stays on 1)."""
        lf.match_settings = lambda: {}
        self.assertEqual(lf._leave_room_reply(S(), b"SL", qp_wait=True),
                         [bytes.fromhex("320200000000"), b"\x2e", b"SL"])
        lf.match_settings = lambda: {"qp_leave_result": 1}
        self.assertEqual(lf._leave_room_reply(S(), b"SL", qp_wait=True)[0], bytes.fromhex("320100000000"))

    def test_leave_room_tells_a_waiting_room_from_a_match(self):
        lf.match_settings = lambda: {}
        qp = {"mode": 1, "members": {LAUNCH: (S(), "x")}}
        saved = dict(lf._QP)
        self.addCleanup(lambda: (lf._QP.clear(), lf._QP.update(saved)))
        lf._QP["room"] = qp
        out = lf.leave_room(S(), lambda s: b"SL")
        self.assertEqual(out[0], bytes.fromhex("320200000000"))      # the waiting room's view leaves
        self.assertNotIn(LAUNCH, qp["members"])
        out = lf.leave_room(S(), lambda s: b"SL")                       # no room now: as official
        self.assertEqual(out[0], bytes.fromhex("320100000000"))
        lf._QP["room"] = {"mode": 1, "members": {LAUNCH: (S(), "x")}}
        lf._round_clock[LAUNCH] = 1.0                                   # in the match
        self.assertEqual(lf.leave_room(S(), lambda s: b"SL")[0], bytes.fromhex("320100000000"))

if __name__ == "__main__":
    unittest.main()
