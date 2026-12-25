# SPDX-License-Identifier: AGPL-3.0-only
"""The Tutorial's clear counts (Achievements "A Prepared Mercenary", challenge 123, tto_clear: "Clear the
tutorial once"). The game's Tutorial 22 02 = cleared (0x1402da740 / 0x140306790); match setting
"tutorial_clear_counts" (default on): it counts once per account, and only for an account this server sent the
Tutorial at login (23 00, tutorial_login). Self-contained: every patch restored."""
import os
import struct
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import progress as pg  # noqa: E402

AID = 7


class Session:
    def __init__(self, aid):
        self.account_id = aid


class Clear(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.settings = {"tutorial_replay": True}
        self.pushed, self.calls = [], []
        self.st = pg.new_state()

        def change(aid, op, args):
            self.calls.append((aid, op, dict(args)))
            return {"result": lf._tutorial_clear_main(self.st)}
        for name, value in (("match_settings", lambda: dict(self.settings)),
                            ("TUTORIAL_PATH", os.path.join(tmp.name, "tutorial_replay.json")),
                            ("progress_change", change),
                            ("_push_aid", lambda aid, msgs: self.pushed.append((aid, list(msgs)))),
                            ("_tutorial_bg", lambda fn: fn())):
            p = mock.patch.object(lf, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(lf._TUTORIAL_OFFERED, {}, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def offered(self):
        lf.tutorial_lines(Session(AID))                         # !tutorial
        self.assertEqual(lf.tutorial_login(AID), [b"\x23\x00"])   # its login: the Tutorial

    def cc(self):
        return [m for _a, msgs in self.pushed for m in msgs if m[:1] == b"\xcc"]

    def test_the_challenge_and_its_reward(self):
        c = pg.data()["_challenges"][lf.TUTORIAL_CHALLENGE]
        self.assertEqual(c["action"], "tto_clear")
        self.assertIn(lf.TUTORIAL_CHALLENGE, pg.active_challenges(self.st))
        out = lf._tutorial_clear_main(self.st)
        self.assertTrue(out["ok"])
        self.assertIn(lf.TUTORIAL_CHALLENGE, self.st["challenges"]["done"])
        self.assertEqual([e["goods"] for e in out["storage"]], [g for g in c["reward"]])    # 142070001
        again = lf._tutorial_clear_main(self.st)
        self.assertEqual((again["ok"], again["reason"]), (False, "already"))                 # once per account

    def test_cleared_after_this_servers_tutorial(self):
        self.offered()
        self.assertEqual(lf.tutorial_answer(Session(AID), b"\x22\x02"), [b"\x22\x00"])
        self.assertEqual([op for _a, op, _x in self.calls], ["tutorial_clear"])
        recs = self.cc()
        self.assertEqual(len(recs), 1)
        cid, cnt, done = struct.unpack_from("<IIB", recs[0], 1)
        self.assertEqual((cid, cnt, done), (lf.TUTORIAL_CHALLENGE, 1, 1))
        self.assertTrue(any(m[:1] != b"\xcc" for _a, msgs in self.pushed for m in msgs))     # the reward's Storage
        self.assertEqual(lf.tutorial_answer(Session(AID), b"\x22\x02"), [b"\x22\x00"])        # a second 22 02
        self.assertEqual(len(self.calls), 1)

    def test_a_hand_sent_22_02_counts_nothing(self):
        self.assertEqual(lf.tutorial_answer(Session(AID), b"\x22\x02"), [b"\x22\x00"])
        self.assertEqual((self.calls, self.pushed), ([], []))
        self.offered()
        self.assertEqual(lf.tutorial_answer(Session(8), b"\x22\x02"), [b"\x22\x00"])         # another account
        self.assertEqual(self.calls, [])

    def test_declined_or_not_cleared_counts_nothing(self):
        self.offered()
        lf.tutorial_answer(Session(AID), b"\x22\x03")
        self.assertEqual(self.calls, [])
        lf.tutorial_answer(Session(AID), b"\x22\x02")                                         # still this login's
        self.assertEqual(len(self.calls), 1)

    def test_an_old_offer_runs_out(self):
        self.offered()
        lf._TUTORIAL_OFFERED[AID] = time.monotonic() - lf.TUTORIAL_CLEAR_WINDOW - 1
        lf.tutorial_answer(Session(AID), b"\x22\x02")
        self.assertEqual(self.calls, [])

    def test_off(self):
        self.settings["tutorial_clear_counts"] = False
        self.offered()
        lf.tutorial_answer(Session(AID), b"\x22\x02")
        self.assertEqual(self.calls, [])
        line = b"".join(lf.tutorial_lines(Session(AID))).replace(b"\x00", b"")
        self.assertIn(b"It gives no rewards", line)

    def test_the_lines_fit(self):
        self.assertLessEqual(len(lf.TUTORIAL_REWARD_LINE), lf.SERVER_LINE_MAX)
        self.assertIn("tutorial_clear", lf.REGION_PROGRESS_OPS)        # a regional server may ask the main one


if __name__ == "__main__":
    unittest.main()
