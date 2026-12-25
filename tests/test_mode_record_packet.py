# SPDX-License-Identifier: AGPL-3.0-only
"""(Dec 17, the 100% list's "Ranked end-of-match packet (4d 0b)"): RankMatch 4d 0b, the
player's record for one mode, read from ironsight.exe (handler 0x1402de430 case 0x0b: u32 mode, then 72 bytes into
the per-mode record table at 0x140361630). Sent after a rated match, behind match_settings ranked_end_packet."""
from pathlib import Path
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402


def parse(msg: bytes) -> dict:
    """The fields at the offsets the game's screens read (the record's own offsets, mode excluded)."""
    assert msg[:2] == b"\x4d\x0b"
    mode = struct.unpack_from("<I", msg, 2)[0]
    rec = msg[6:]
    return {"mode": mode, "len": len(rec), "rating": struct.unpack_from("<f", rec, 0x08)[0],
            "place": struct.unpack_from("<I", rec, 0x14)[0], "matches": struct.unpack_from("<I", rec, 0x20)[0],
            "wins": struct.unpack_from("<I", rec, 0x24)[0], "streak": struct.unpack_from("<I", rec, 0x30)[0],
            "kda": struct.unpack_from("<III", rec, 0x34), "rest": struct.unpack_from("<Q", rec, 0x40)[0]}


class ModeRecordMessage(unittest.TestCase):
    def test_layout(self):
        msg = lf.mode_record_msg(50, 1234.5, 3, 20, 12, 4, 100, 80, 7)
        self.assertEqual(len(msg), 78)            # the official servers' 78 bytes
        self.assertEqual(parse(msg), {"mode": 50, "len": 72, "rating": 1234.5, "place": 3, "matches": 20,
                                      "wins": 12, "streak": 4, "kda": (100, 80, 7), "rest": 0})

    def test_a_losing_streak_and_odd_numbers(self):
        f = parse(lf.mode_record_msg(48, 1100.0, 0, 3, 9, -2))
        self.assertEqual((f["place"], f["wins"], f["streak"]), (0, 3, 0))   # wins never above matches


class SentAfterARatedMatch(unittest.TestCase):
    def setUp(self):
        self.settings = {"ranked": True, "duel_rating": True}
        self.pushed = []
        rows = {("duel", 1): {"rating": 1216.0, "games": 1, "wins": 1, "streak": 1},
                ("duel", 2): {"rating": 1184.0, "games": 1, "wins": 0, "streak": -1},
                ("players", 1): {"rating": 1216.0, "games": 6, "wins": 4, "streak": 2}}
        for obj, name, value in (
                (lf, "match_settings", lambda: dict(self.settings)),
                (lf, "_push_aid", lambda aid, msgs: self.pushed.append((aid, list(msgs)))),
                (lf, "_record_kda", lambda aid: (10, 5, 2)),
                (lf.ratings, "get", lambda aid, table="players": dict(rows[(table, aid)])),
                (lf.ratings, "place_of", lambda aid, table="players": (aid, 2))):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, value)

    def wait(self, n):
        end = time.time() + 2.0
        while len(self.pushed) < n and time.time() < end:
            time.sleep(0.01)
        time.sleep(0.05)

    def records(self):
        return [(aid, parse(m)) for aid, msgs in self.pushed for m in msgs if m[:2] == b"\x4d\x0b"]

    def test_duel(self):
        lf._send_mode_records([1, 2], lf.DUEL, "duel")
        self.wait(2)
        got = dict(self.records())
        self.assertEqual(got[1]["mode"], 50)
        self.assertEqual((got[1]["rating"], got[1]["place"], got[1]["matches"], got[1]["wins"], got[1]["streak"]),
                         (1216.0, 1, 1, 1, 1))
        self.assertEqual((got[2]["place"], got[2]["streak"]), (2, 0))
        self.assertEqual(got[2]["kda"], (10, 5, 2))

    def test_rate_finished_match_sends_them(self):
        player = mock.Mock(account_id=1, launch_id=7)
        changes = {1: (1200.0, 1216.0), 2: (1200.0, 1184.0)}
        with mock.patch.dict(lf._match_mode, {7: lf.DUEL}), \
                mock.patch.object(lf, "_RATING_TEAMS", {}), \
                mock.patch.object(lf, "_rating_teams", lambda p: ({1: [1], 0: [2]}, {})), \
                mock.patch.object(lf, "_team_scores", lambda mode: {1: 15, 0: 9}), \
                mock.patch.object(lf.ratings, "rate_match", lambda *a, **k: dict(changes)):
            lf._rate_finished_match(player)
            self.wait(4)
        self.assertEqual(sorted((aid, f["mode"]) for aid, f in self.records()), [(1, 50), (2, 50)])

    def test_not_after_a_ranked_mode(self):
        """the game sent it in the leaderboard modes; the ranked modes have the panel's 4d 02"""
        player = mock.Mock(account_id=1, launch_id=7)
        with mock.patch.dict(lf._match_mode, {7: 57}), \
                mock.patch.object(lf, "_RATING_TEAMS", {}), \
                mock.patch.object(lf, "_rating_teams", lambda p: ({1: [1], 0: [2]}, {})), \
                mock.patch.object(lf, "_team_scores", lambda mode: {1: 70, 0: 50}), \
                mock.patch.object(lf.ratings, "rate_match", lambda *a, **k: {1: (1200.0, 1216.0)}):
            lf._rate_finished_match(player)
            self.wait(2)
        self.assertEqual(self.records(), [])

    def test_off(self):
        self.settings["ranked_end_packet"] = False
        player = mock.Mock(account_id=1, launch_id=7)
        with mock.patch.dict(lf._match_mode, {7: lf.DUEL}), \
                mock.patch.object(lf, "_RATING_TEAMS", {}), \
                mock.patch.object(lf, "_rating_teams", lambda p: ({1: [1], 0: [2]}, {})), \
                mock.patch.object(lf, "_team_scores", lambda mode: {1: 15, 0: 9}), \
                mock.patch.object(lf.ratings, "rate_match", lambda *a, **k: {1: (1200.0, 1216.0)}):
            lf._rate_finished_match(player)
            self.wait(2)
        self.assertEqual(self.records(), [])


if __name__ == "__main__":
    unittest.main()
