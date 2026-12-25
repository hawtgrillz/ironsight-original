# SPDX-License-Identifier: AGPL-3.0-only
"""The Duel's VS screen record (Nov 4, a player's screenshot: "93723396 Match /
0 Win / 93723396 Lost", "193 Winning Streak", the bot with the recorded
player's 301 / 153 / #1815)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf, progress  # noqa: E402
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

REPLAYS = [p for p in ("data-files/17.rep",
                       _REPLAY_17) if os.path.exists(p)]
DUEL_REP = "recordings/perception_in/87.rep"


def _first(path, op):
    for kind, _dt, p in lf._replay_records(path):
        if kind == 0 and p[0] == op:
            return p
    return None


@unittest.skipUnless(REPLAYS, "needs the recorded replay")
class VsRecord(unittest.TestCase):
    def setUp(self):
        self.e77 = _first(REPLAYS[0], 0x77)
        self.af = _first(REPLAYS[0], 0xAF)

    def test_own_record_where_the_game_reads_it(self):
        out = lf.vs_record(self.e77, 23, {"matches": 12, "wins": 7, "win_streak": 3, "lose_streak": 0})
        self.assertEqual(len(out), len(self.e77))
        _d, end = lf.parse_loadout_block(out, 23)
        t = out[end:]
        self.assertEqual(struct.unpack_from("<II", t, 68), (12, 7))
        self.assertEqual(struct.unpack_from("<I", t, 56)[0], 0)       # no ranking: "#-"
        self.assertEqual(struct.unpack_from("<I", t, 64)[0], 0)
        self.assertEqual((t[84], t[85]), (3, 0))
        # what the game showed before: the bytes of other fields
        _d, end0 = lf.parse_loadout_block(self.e77, 23)
        self.assertEqual(struct.unpack_from("<I", self.e77, end0 + 68)[0], 93723396)
        self.assertEqual(self.e77[end0 + 84], 193)
        # nothing else moves
        self.assertEqual(out[:end + 56], self.e77[:end0 + 56])
        self.assertEqual(out[end + 86:], self.e77[end0 + 86:])

    def test_no_record_is_all_zero(self):
        out = lf.vs_record(self.e77, 23, None)
        _d, end = lf.parse_loadout_block(out, 23)
        self.assertEqual(struct.unpack_from("<II", out, end + 68), (0, 0))
        self.assertEqual(out[end + 84:end + 86], b"\x00\x00")

    def test_wins_never_above_matches(self):
        out = lf.vs_record(self.e77, 23, {"matches": 2, "wins": 9})
        _d, end = lf.parse_loadout_block(out, 23)
        self.assertEqual(struct.unpack_from("<II", out, end + 68), (2, 2))

    def test_addplayer_fields_61_bytes_on(self):
        ent = lf._parse_add_player(self.af)
        _d, end = lf.parse_loadout_block(self.af, ent + 4)
        # the recorded player's: 301 matches, 153 wins, #1815
        self.assertEqual(struct.unpack_from("<II", self.af, end + 129), (301, 153))
        self.assertEqual(struct.unpack_from("<I", self.af, end + 117)[0], 1815)
        out = lf.vs_record(self.af, ent + 4, {"matches": 5, "wins": 4, "win_streak": 2}, lf.VS_AF_SHIFT)
        self.assertEqual(struct.unpack_from("<II", out, end + 129), (5, 4))
        self.assertEqual(struct.unpack_from("<I", out, end + 117)[0], 0)
        self.assertEqual(out[end + 145], 2)

    def test_bots_blank_the_same_fields(self):
        ent = lf._parse_add_player(self.af)
        _d, end = lf.parse_loadout_block(self.af, ent + 4)
        out = bots.vs_blank(self.af, end)
        self.assertEqual(out, lf.vs_record(self.af, ent + 4, None, lf.VS_AF_SHIFT))
        self.assertEqual(struct.unpack_from("<II", out, end + 129), (0, 0))
        offsets = {o for o, _n in bots.VS_AF_FIELDS}
        self.assertEqual(offsets, {v + lf.VS_AF_SHIFT for v in (lf.VS_RANK, lf.VS_ZERO, lf.VS_MATCHES,
                                                                lf.VS_WINS, lf.VS_STREAK, lf.VS_LOSE_STREAK)})

    def test_bots_are_level_1(self):
        # Nov 9, a player: level 1 in the lobby, the recorded player's level in game
        ent = lf._parse_add_player(self.af)
        _d, end = lf.parse_loadout_block(self.af, ent + 4)
        self.assertGreater(struct.unpack_from("<H", self.af, end)[0], 1)
        out = bots.with_level(self.af, end)
        self.assertEqual(struct.unpack_from("<H", out, end)[0], 1)
        self.assertEqual(out[:end] + out[end + 2:], self.af[:end] + self.af[end + 2:])


@unittest.skipUnless(os.path.exists(DUEL_REP), "needs an official Duel recording")
class OfficialLayout(unittest.TestCase):
    def test_official_duel_77_has_the_record_there(self):
        # 87.rep: the recording player's first Duel (1 match, 1 win, streak 1)
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
        import protocol_diff
        e77 = None
        for m in protocol_diff.official_matches([DUEL_REP]):
            for (_t, d, op, p) in m["msgs"]:
                if d == "S" and op == 0x77:
                    e77 = p
                    break
            if e77:
                break
        self.assertIsNotNone(e77)
        _d, end = lf.parse_loadout_block(e77, 23)
        self.assertEqual(struct.unpack_from("<II", e77, end + lf.VS_MATCHES), (1, 1))
        self.assertEqual(e77[end + lf.VS_STREAK], 1)


class Streaks(unittest.TestCase):
    def test_win_and_lose_streaks(self):
        st = {}
        for won in (True, True, False, True):
            progress.add_record(st, lf.DUEL, 1004, won)
        row = st["record"]["modes"][str(lf.DUEL)]
        self.assertEqual((row["matches"], row["wins"]), (4, 3))
        self.assertEqual((row["win_streak"], row["lose_streak"]), (1, 0))
        progress.add_record(st, lf.DUEL, 1004, False)
        progress.add_record(st, lf.DUEL, 1004, False)
        self.assertEqual((row["win_streak"], row["lose_streak"]), (0, 2))

    def test_duel_record_from_progress(self):
        real = lf.progress_state
        st = {}
        progress.add_record(st, lf.DUEL, 1004, True)
        lf.progress_state = lambda aid, cached_only=False, fresh=False: st
        try:
            self.assertEqual(lf.duel_record(77), {"matches": 1, "wins": 1, "win_streak": 1, "lose_streak": 0})
        finally:
            lf.progress_state = real
        self.assertEqual(lf.duel_record(None), {"matches": 0, "wins": 0, "win_streak": 0, "lose_streak": 0})


if __name__ == "__main__":
    unittest.main()
