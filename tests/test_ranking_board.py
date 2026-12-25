# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17: the game's Ranking screen (4e 00 -> 4e 03), read from ironsight.exe: the Ranked Match tab lists the
ratings, the Clan Match tab the clans by rank points, with the player's own Ranked row when asked."""
from pathlib import Path
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import ratings, clans  # noqa: E402

A, B = 41, 42


def wstr(p, o, cap):
    n = p[o]
    assert n + 1 <= cap or n <= cap, (n, cap)
    return p[o + 1:o + 1 + n].decode("utf-16-le"), o + 1 + n


def parse(msg):
    """The client's parser (0x1402df090) as Python."""
    assert msg[:2] == b"\x4e\x03"
    kind = msg[2]
    _a, key, count = struct.unpack_from("<III", msg, 3)
    o, rows = 15, []
    for _ in range(count):
        rid = struct.unpack_from("<I", msg, o)[0]; o += 4
        name, o = wstr(msg, o, 0x22)
        clan, o = wstr(msg, o, 0x42)
        country, o = wstr(msg, o, 6)
        score, place, k, d, a, matches, wins = struct.unpack_from("<fIIIIII", msg, o); o += 28
        o += 6
        rows.append(dict(id=rid, name=name, clan=clan, score=score, place=place, kills=k, deaths=d, assists=a,
                         matches=matches, wins=wins))
    assert o == len(msg)
    return kind, key, rows


class S:
    account_id = B


class Board(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        ratings.use_path(os.path.join(self.tmp, "ratings.json"))
        self.addCleanup(ratings.use_path, None)
        clans.use_path(os.path.join(self.tmp, "clans.json"))
        self.addCleanup(clans.use_path, None)
        self.settings = {"ranked": True, "clans": True}
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: dict(self.settings)

    def ask(self, mode, mine=0, first=0):
        return lf.ranking_msg(S(), b"\x4e\x00" + struct.pack("<IIII", first, first + 19, mode, 17) + bytes([mine]))

    def test_ranked_tab(self):
        ratings.rate_match("m1", {1: [A], 0: [B]}, 1, {A: "Alpha", B: "Bravo"})
        out = self.ask(48, mine=1)
        kind, _key, rows = parse(out[0])
        self.assertEqual(kind, 0)
        self.assertEqual([(r["place"], r["name"], r["score"], r["matches"], r["wins"]) for r in rows],
                         [(1, "Alpha", 1216.0, 1, 1), (2, "Bravo", 1184.0, 1, 0)])
        kind, key, mine = parse(out[1])
        self.assertEqual((kind, key, mine[0]["place"], mine[0]["name"]), (2, 17, 2, "Bravo"))

    def test_duel_tab_its_own_board(self):
        self.settings = {"ranked": True, "duel_rating": True}
        ratings.rate_match("d1", {1: [A], 0: [B]}, 0, {A: "Alpha", B: "Bravo"}, table="duel")
        out = self.ask(50, mine=1)
        _k, _key, rows = parse(out[0])
        self.assertEqual([(r["place"], r["name"]) for r in rows], [(1, "Bravo"), (2, "Alpha")])
        self.assertEqual(parse(out[1])[2][0]["place"], 1)
        self.assertEqual(parse(self.ask(48)[0])[2], [])          # the Ranked board has none of it

    def test_rated_modes_and_duel_table(self):
        from unittest import mock
        self.settings = {"ranked": True, "rated_modes": [48, 57, 58], "duel_rating": True}
        self.assertEqual(lf._rating_table(lf.DUEL), "duel")
        self.assertEqual(lf._rating_table(48), "players")
        seen = []
        with mock.patch.object(lf, "_match_mode", {7: 1}), \
                mock.patch.object(lf.ratings, "rate_match", lambda *a, **k: seen.append(k) or {}), \
                mock.patch.object(lf, "_rating_teams", lambda p: ({1: [A], 0: [B]}, {})), \
                mock.patch.object(lf, "_team_scores", lambda m: {1: 5, 0: 3}):
            class P:
                launch_id = 7
            self.assertEqual(lf._rate_finished_match(P()), {})       # Team Deathmatch: not rated
            lf._match_mode[7] = lf.DUEL
            lf._rate_finished_match(P())
        self.assertEqual(seen, [{"table": "duel"}])

    def test_clan_tab(self):
        a, _ = clans.create(1, "Alpha", "AAAA")
        b, _ = clans.create(2, "Bravo", "BBBB")
        clans.add_result(a["id"], True, 1200)
        clans.add_result(b["id"], False, 1200)
        clans.create(3, "Idle", "CCCC")                         # no battle yet: not listed
        _k, _key, rows = parse(self.ask(35)[0])
        self.assertEqual([(r["place"], r["clan"], r["name"], r["score"], r["wins"], r["matches"]) for r in rows],
                         [(1, "AAAA", "Alpha", 20.0, 1, 1), (2, "BBBB", "Bravo", 0.0, 0, 1)])

    def test_other_tabs_and_ranked_off_are_empty(self):
        self.assertEqual(parse(self.ask(50)[0])[2], [])               # Duel without duel_rating
        self.settings = {}
        ratings.rate_match("m1", {1: [A], 0: [B]}, 1)
        self.assertEqual(parse(self.ask(48)[0])[2], [])
        self.assertEqual(lf.ranking_msg(S(), b"\x4e\x00"), [])           # short: ignored



class RankedQuickPlay(unittest.TestCase):
    def test_a_ranked_search_plays_the_ranked_match(self):
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: {"ranked": True, "quick_raw_modes": [23, 54, 45, 48]}
        self.assertEqual(lf.pick_quick_mode([48]), 48)
        lf.match_settings = lambda: {"ranked": False, "quick_raw_modes": [23, 54, 45, 48]}
        self.assertNotEqual(lf.pick_quick_mode([48]), 48)                  # ranked off: the stand-in, as before

if __name__ == "__main__":
    unittest.main()
