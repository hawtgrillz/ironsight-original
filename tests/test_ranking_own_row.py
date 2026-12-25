# SPDX-License-Identifier: AGPL-3.0-only
"""Read from ironsight.exe: the Ranking screen's own row. 4e 03 kind 1 is the list plus
the player's 72-byte per-mode record (0x1402df73a -> 0x140361630, the same table and layout as 4d 0b), filed under
the u32 after the kind (the mode's low byte). The Duel tab draws "my rank score" from mode 50's record and the
Ranking tab from 254's (0x1401f3fb0): +0x08 the score, +0x14 the place. match_settings "ranking_own_row"."""
from pathlib import Path
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import clans, progress, ratings, shared  # noqa: E402

A, B, C = 51, 52, 53


def wstr(p, o):
    n = p[o]
    return p[o + 1:o + 1 + n].decode("utf-16-le"), o + 1 + n


def parse(msg):
    """The client's 4e 03 reader (0x1402df090): kind, mode, rows, and kind 1's record."""
    assert msg[:2] == b"\x4e\x03"
    kind = msg[2]
    mode, _key, count = struct.unpack_from("<III", msg, 3)
    o, rows = 15, []
    for _ in range(count):
        o += 4
        name, o = wstr(msg, o)
        _clan, o = wstr(msg, o)
        _country, o = wstr(msg, o)
        score, place = struct.unpack_from("<fI", msg, o)
        o += 28 + 6
        rows.append((place, name, score))
    rec = None
    if kind == 1:
        rec = msg[o:o + 72]
        o += 72
    assert o == len(msg)
    return kind, mode, rows, rec


def fields(rec):
    """The record's fields the screens read (offsets in the 72 bytes)."""
    rating, = struct.unpack_from("<f", rec, 0x08)
    place, = struct.unpack_from("<I", rec, 0x14)
    matches, wins, streak, k, d, a = struct.unpack_from("<IIxxxxxxxxIIII", rec, 0x20)
    return dict(rating=rating, place=place, matches=matches, wins=wins, streak=streak, kills=k, deaths=d, assists=a)


class S:
    def __init__(self, aid):
        self.account_id = aid


def ask04(aid, mode, first=0):
    return lf.ranking_msg(S(aid), b"\x4e\x04" + struct.pack("<III", first, first + 20, mode))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        ratings.use_path(os.path.join(self.tmp, "ratings.json"))
        self.addCleanup(ratings.use_path, None)
        clans.use_path(os.path.join(self.tmp, "clans.json"))
        self.addCleanup(clans.use_path, None)
        self.store = progress.Store(os.path.join(self.tmp, "progress.json"))
        self.addCleanup(setattr, progress, "STORE", progress.STORE)
        progress.STORE = self.store
        progress._BOARD_MEMO.clear()
        self.addCleanup(progress._BOARD_MEMO.clear)
        self.settings = {"ranked": True, "duel_rating": True, "clans": True}
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: dict(self.settings)
        for aid in (A, B, C):
            self.addCleanup(lf._account_handle.pop, aid, None)

    def played(self, aid, xp, kills, deaths, won=True, name=None):
        st = self.store.get(aid)
        st["xp"] = xp
        progress.add_record(st, 1, 1, won, kills=kills, deaths=deaths)
        if name:
            lf._account_handle[aid] = name


class Duel(Base):
    def test_own_row_after_a_duel(self):
        ratings.rate_match("d1", {1: [A], 0: [B]}, 0, {A: "Alpha", B: "Bravo"}, table="duel")
        kind, mode, rows, rec = parse(ask04(A, lf.DUEL)[0])
        self.assertEqual((kind, mode), (1, lf.DUEL))
        self.assertEqual([r[:2] for r in rows], [(1, "Bravo"), (2, "Alpha")])
        f = fields(rec)
        mine = ratings.get(A, table="duel")
        self.assertAlmostEqual(f["rating"], mine["rating"], places=3)
        self.assertEqual((f["place"], f["matches"], f["wins"]), (2, 1, 0))
        # the same 72 bytes 4d 0b sends after a Duel (mode_record_msg minus its 6-byte head)
        self.assertEqual(rec, lf.mode_record_msg(lf.DUEL, mine["rating"], 2, 1, 0, int(mine.get("streak", 0)),
                                                 *lf._record_kda(A))[6:])

    def test_no_duel_yet(self):
        kind, _mode, rows, rec = parse(ask04(C, lf.DUEL)[0])
        self.assertEqual((kind, rows), (1, []))
        self.assertEqual((fields(rec)["place"], fields(rec)["matches"]), (0, 0))   # no place: shown blank

    def test_off_and_no_duel_rating(self):
        ratings.rate_match("d1", {1: [A], 0: [B]}, 0, table="duel")
        self.settings["ranking_own_row"] = False
        self.assertEqual(parse(ask04(A, lf.DUEL)[0])[0], 0)
        self.settings = {"ranked": True}
        self.assertEqual(parse(ask04(A, lf.DUEL)[0])[:3], (0, 0, []))

    def test_main_server_away_for_the_own_row(self):
        ratings.rate_match("d1", {1: [A], 0: [B]}, 0, table="duel")

        def away(*a, **k):
            raise shared.Unreachable("away")
        with mock.patch.object(lf.ratings, "get", away):
            kind, _m, rows, _r = parse(ask04(A, lf.DUEL)[0])
        self.assertEqual((kind, len(rows)), (0, 2))       # the list still comes, without the own row

    def test_other_tabs_stay_kind_0(self):
        self.assertEqual(parse(ask04(A, 35)[0])[0], 0)    # Clan Match: the clan's own place comes in 6a 02 / 6a 1c
        self.assertEqual(parse(ask04(A, 7)[0])[0], 0)     # the mode tab: no board on our server


class RankingTab(Base):
    def test_by_level(self):
        self.played(A, 0, 30, 10, name="Alpha")
        self.played(B, 50_000, 5, 5, won=False, name="Bravo")
        kind, mode, rows, rec = parse(ask04(A, lf.RANKING_TAB)[0])
        self.assertEqual((kind, mode), (1, 0xFE))
        f = fields(rec)
        self.assertEqual((f["place"], f["rating"], f["kills"], f["deaths"], f["matches"], f["wins"]),
                         (2, 1.0, 30, 10, 1, 1))

    def test_by_kills(self):
        self.played(A, 0, 30, 10, name="Alpha")
        self.played(B, 50_000, 5, 5, name="Bravo")
        self.settings["ranking_tab"] = "kills"
        f = fields(parse(ask04(B, lf.RANKING_TAB)[0])[3])
        self.assertEqual((f["place"], f["rating"]), (2, 5.0))

    def test_not_on_the_board_and_off(self):
        self.played(A, 0, 30, 10, name="Alpha")
        self.store.get(C)                                # no finished match: not on the board
        with mock.patch.object(lf, "progress_state", lambda aid, cached_only=False: self.store.get(aid)):
            kind, _m, _rows, rec = parse(ask04(C, lf.RANKING_TAB)[0])
        self.assertEqual((kind, fields(rec)["place"], fields(rec)["rating"]), (1, 0, 1.0))
        self.settings["ranking_tab"] = "off"
        self.assertEqual(parse(ask04(A, lf.RANKING_TAB)[0])[:3], (0, 0, []))


if __name__ == "__main__":
    unittest.main()
