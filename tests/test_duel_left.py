# SPDX-License-Identifier: AGPL-3.0-only
"""A Duel left before its end counts as a lost one (Nov 5)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import progress  # noqa: E402


class P:
    account_id = 777001
    launch_id = b"\x07" * 16
    entity = 0x2001


class SyncThread:
    def __init__(self, target=None, daemon=None, name=None):
        self.target = target

    def start(self):
        self.target()


class LeftDuel(unittest.TestCase):
    def setUp(self):
        self.calls, self.settings = [], {}
        for name, value in (("progress_change", lambda aid, op, args: self.calls.append((aid, op, dict(args))) or {}),
                            ("match_settings", lambda: dict(self.settings)),
                            ("current_map", lambda: 1101),
                            ("_log_event", lambda *a, **k: None)):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        self.addCleanup(setattr, lf.threading, "Thread", lf.threading.Thread)
        lf.threading.Thread = SyncThread
        self.addCleanup(setattr, progress, "enabled", progress.enabled)
        progress.enabled = lambda aid, ms=None: True
        self.addCleanup(lf._PROG_JOIN.pop, P.account_id, None)
        lf._PROG_JOIN[P.account_id] = {"token": 0, "gen": None, "score": 0, "kills": 0, "deaths": 0,
                                       "awarded": False}

    def test_a_left_duel_is_a_lost_one(self):
        lf._record_left(P(), lf.DUEL)
        self.assertEqual(len(self.calls), 1)
        aid, op, args = self.calls[0]
        self.assertEqual((aid, op, args["mode"], args["map"]), (P.account_id, "left", lf.DUEL, 1101))
        lf._record_left(P(), lf.DUEL)                    # once per match
        self.assertEqual(len(self.calls), 1)

    def test_the_new_record_goes_to_the_game(self):
        # Nov 7, a player: the VS screen showed the loss only hours later (the
        # lobby had the old record by the time the change came back)
        st = {"rev": 2}
        lf.progress_change = lambda aid, op, args: {"state": st, "result": {"ok": True}}
        pushed, frames_for = [], []
        for name, value in (("_push_aid", lambda aid, msgs: pushed.append((aid, list(msgs)))),
                            ("record_frames", lambda aid, s=None: frames_for.append(s) or [b"\x28rec", b"\x72\x02"])):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        lf._record_left(P(), lf.DUEL)
        self.assertEqual(frames_for, [st])                  # from the state the change returned
        self.assertEqual(pushed, [(P.account_id, [b"\x28rec", b"\x72\x02"])])

    def test_not_after_the_award(self):
        lf._PROG_JOIN[P.account_id]["awarded"] = True
        lf._record_left(P(), lf.DUEL)
        self.assertEqual(self.calls, [])

    def test_other_modes_as_before(self):
        lf._record_left(P(), 1)                          # Team Deathmatch
        self.assertEqual(self.calls, [])

    def test_setting(self):
        self.settings["left_counts_lost"] = []
        lf._record_left(P(), lf.DUEL)
        self.assertEqual(self.calls, [])

    def test_the_record(self):
        st = {}
        progress.add_record(st, lf.DUEL, 1101, True)
        progress.add_record(st, lf.DUEL, 1101, True)
        progress.add_record(st, lf.DUEL, 1101, False)     # what op "left" adds
        row = st["record"]["modes"][str(lf.DUEL)]
        self.assertEqual((row["matches"], row["wins"], row["win_streak"], row["lose_streak"]), (3, 2, 0, 1))
        self.assertIn("left", lf.REGION_PROGRESS_OPS)


    def test_main_server_op(self):
        st = {}
        self.addCleanup(setattr, progress, "update", progress.update)
        self.addCleanup(setattr, progress, "peek", progress.peek)
        progress.update = lambda aid, run: run(st)
        progress.peek = lambda aid: st
        out = lf.progress_apply(5, "left", {"mode": 50, "map": 1101, "kills": 2, "deaths": 3, "seconds": 90})
        self.assertEqual(out["result"], {"ok": True})
        row = st["record"]["modes"]["50"]
        self.assertEqual((row["matches"], row["wins"], row["lose_streak"], row["kills"]), (1, 0, 1, 2))
        self.assertNotIn("gp", st)                       # no rewards

if __name__ == "__main__":
    unittest.main()
