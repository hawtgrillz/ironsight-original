# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17: the Ranking screen's other tabs, read from ironsight.exe. Only the Ranked Match
tab asks with 4e 00; the Clan Match, Duel, mode and Ranking tabs ask with 4e 04 <u32 from> <u32 from + 20>
<u32 mode> (0x1401f62c0) and get the same 4e 03 list. The plain Ranking tab (254) lists every player with a
finished match by level (match_settings "ranking_tab"). Clan EXP and level move by match_settings "clan_exp"."""
from pathlib import Path
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import clans, progress, ratings, shared  # noqa: E402

A, B, C = 41, 42, 43


def wstr(p, o):
    n = p[o]
    return p[o + 1:o + 1 + n].decode("utf-16-le"), o + 1 + n


def parse(msg):
    """The client's 4e 03 parser (0x1402df090) as Python."""
    assert msg[:2] == b"\x4e\x03"
    kind = msg[2]
    _a, key, count = struct.unpack_from("<III", msg, 3)
    o, rows = 15, []
    for _ in range(count):
        rid = struct.unpack_from("<I", msg, o)[0]; o += 4
        name, o = wstr(msg, o)
        clan, o = wstr(msg, o)
        _country, o = wstr(msg, o)
        score, place, k, d, a, matches, wins = struct.unpack_from("<fIIIIII", msg, o); o += 28
        o += 6
        rows.append(dict(id=rid, name=name, clan=clan, score=score, place=place, kills=k, deaths=d, assists=a,
                         matches=matches, wins=wins))
    if kind == 1:
        o += 72                             # the player's own record (tests/test_ranking_own_row.py)
    assert o == len(msg)
    return kind, key, rows


class S:
    account_id = B


def ask04(mode, first=0):
    """What the tab click (0x1401f30d2) and the page buttons (0x1401f3739...) send."""
    return lf.ranking_msg(S(), b"\x4e\x04" + struct.pack("<III", first, first + 20, mode))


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
        self.settings = {"ranked": True, "clans": True}
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: dict(self.settings)
        self.addCleanup(lf._account_handle.pop, A, None)
        self.addCleanup(lf._account_handle.pop, B, None)
        self.addCleanup(lf._account_handle.pop, C, None)

    def played(self, aid, xp, kills, deaths, won=True, name=None):
        st = self.store.get(aid)
        st["xp"] = xp
        progress.add_record(st, 1, 1, won, kills=kills, deaths=deaths)
        if name:
            lf._account_handle[aid] = name


class FourEFour(Base):
    def test_duel_tab_answers_4e04(self):
        self.settings = {"ranked": True, "duel_rating": True, "ranking_own_row": False}   # kind 1: an earlier change's tests
        ratings.rate_match("d1", {1: [A], 0: [B]}, 0, {A: "Alpha", B: "Bravo"}, table="duel")
        out = ask04(lf.DUEL)
        self.assertEqual(len(out), 1)
        kind, _key, rows = parse(out[0])
        self.assertEqual(kind, 0)
        self.assertEqual([(r["place"], r["name"]) for r in rows], [(1, "Bravo"), (2, "Alpha")])

    def test_clan_tab_answers_4e04(self):
        a, _ = clans.create(1, "Alpha", "AAAA")
        b, _ = clans.create(2, "Bravo", "BBBB")
        clans.add_result(a["id"], True, 0)
        clans.add_result(b["id"], False, 0)
        _k, _key, rows = parse(ask04(35)[0])
        self.assertEqual([(r["place"], r["clan"], r["wins"], r["matches"]) for r in rows],
                         [(1, "AAAA", 1, 1), (2, "BBBB", 0, 1)])

    def test_pages_are_20_rows(self):
        self.settings = {"ranked": True, "duel_rating": True}
        for i in range(45):
            ratings.rate_match(("d", i), {1: [1000 + i], 0: [2000 + i]}, 1, table="duel")
        self.assertEqual(len(parse(ask04(lf.DUEL, 0)[0])[2]), 20)
        page3 = parse(ask04(lf.DUEL, 80)[0])[2]          # the last page the buttons ask for (80)
        self.assertEqual([r["place"] for r in page3][:1], [81])
        self.assertEqual(len(page3), 10)                   # 90 players, 81-90

    def test_unknown_mode_and_short_request(self):
        self.assertEqual(parse(ask04(7)[0])[2], [])
        self.assertEqual(lf.ranking_msg(S(), b"\x4e\x04\x00\x00"), [])
        # 4e 00 unchanged: the Ranked tab still answers there
        ratings.rate_match("m1", {1: [A], 0: [B]}, 1, {A: "Alpha", B: "Bravo"})
        out = lf.ranking_msg(S(), b"\x4e\x00" + struct.pack("<IIII", 0, 19, 48, 18) + b"\x01")
        self.assertEqual(len(out), 2)

    def test_main_server_away(self):
        def away(*a, **k):
            raise shared.Unreachable("away")
        self.settings = {"ranked": True, "duel_rating": True}
        from unittest import mock
        with mock.patch.object(lf.ratings, "board", away):
            self.assertEqual(parse(ask04(lf.DUEL)[0])[2], [])


class RankingTab(Base):
    def test_by_level(self):
        self.played(A, 0, 30, 10, name="Alpha")          # level 1, most kills
        self.played(B, 50_000, 5, 5, won=False, name="Bravo")
        self.store.get(C)                                  # no match yet: not listed
        _k, _key, rows = parse(ask04(lf.RANKING_TAB)[0])
        lb = progress.level_for(50_000)
        self.assertGreater(lb, 1)
        self.assertEqual([(r["place"], r["name"], r["score"]) for r in rows], [(1, "Bravo", float(lb)), (2, "Alpha", 1.0)])
        self.assertEqual((rows[1]["kills"], rows[1]["deaths"], rows[1]["matches"], rows[1]["wins"]), (30, 10, 1, 1))
        self.assertEqual((rows[0]["matches"], rows[0]["wins"]), (1, 0))

    def test_by_kills_and_off(self):
        self.played(A, 0, 30, 10, name="Alpha")
        self.played(B, 50_000, 5, 5, name="Bravo")
        self.settings["ranking_tab"] = "kills"
        rows = parse(ask04(lf.RANKING_TAB)[0])[2]
        self.assertEqual([(r["name"], r["score"]) for r in rows], [("Alpha", 30.0), ("Bravo", 5.0)])
        self.settings["ranking_tab"] = "off"
        self.assertEqual(parse(ask04(lf.RANKING_TAB)[0])[2], [])

    def test_clan_name_and_offline_name(self):
        self.played(A, 0, 1, 1)
        clans.create(A, "Alpha", "AAAA")
        lf._account_handle.pop(A, None)

        class Store:
            import threading
            _lock = threading.Lock()

            class _db:
                @staticmethod
                def execute(sql, args):
                    class R:
                        @staticmethod
                        def fetchone():
                            return ("Offline",) if args == (A,) else None
                    return R()
        old = lf._KEEP.get("store")
        lf._KEEP["store"] = Store()
        self.addCleanup(lf._KEEP.__setitem__, "store", old)
        rows = parse(ask04(lf.RANKING_TAB)[0])[2]
        self.assertEqual((rows[0]["name"], rows[0]["clan"]), ("Offline", "AAAA"))

    def test_name_hook_survives_a_reload(self):
        import importlib
        hook = progress.NAME_OF
        self.assertIsNotNone(hook)
        importlib.reload(progress)
        self.addCleanup(setattr, progress, "STORE", progress.STORE)
        self.assertIs(progress.NAME_OF, hook)

    def test_rows_kept_a_minute(self):
        self.played(A, 0, 1, 1, name="Alpha")
        self.assertEqual(len(progress.player_board(10)), 1)
        self.played(B, 0, 1, 1, name="Bravo")
        self.assertEqual(len(progress.player_board(10)), 1)    # the minute's rows
        progress._BOARD_MEMO.clear()
        self.assertEqual(len(progress.player_board(10)), 2)

    def test_shared_call_allowed(self):
        self.assertIn("player_board", shared.ALLOWED["progress"])
        self.assertIn("player_board", shared.READS["progress"])
        self.played(A, 0, 1, 1, name="Alpha")
        out = shared.serve("eu", "progress", "player_board", [5, "level"], {})
        self.assertEqual(shared._back("progress", "player_board", out)[0][:2], (1, A))


class ClanExp(Base):
    CFG = {"win": 100, "loss": 30, "levels": [200, 500]}

    def test_off_by_default(self):
        a, _ = clans.create(1, "Alpha", "AAAA")
        clans.add_result(a["id"], True, 0)
        c = clans.get(a["id"])
        self.assertEqual((c["exp"], c["level"]), (0, 1))

    def test_win_and_loss_and_levels(self):
        a, _ = clans.create(1, "Alpha", "AAAA")
        for won in (True, True, False):
            clans.add_result(a["id"], won, 0, exp=self.CFG)
        c = clans.get(a["id"])
        self.assertEqual((c["exp"], c["level"]), (230, 2))
        for _ in range(3):
            clans.add_result(a["id"], True, 0, exp=self.CFG)
        self.assertEqual(clans.get(a["id"])["level"], 3)
        self.assertEqual(clans.clan_level_for(10_000, self.CFG["levels"]), 3)     # no level past the list

    def test_info_message_carries_it(self):
        a, _ = clans.create(1, "Alpha", "AAAA")
        clans.add_result(a["id"], True, 0, exp=self.CFG)
        msg = clans.info_msg(clans.get(a["id"]))
        name, o = wstr(msg, 6)
        _leader, o = wstr(msg, o + 4)
        exp, level = struct.unpack_from("<IH", msg, o)
        self.assertEqual((exp, level), (100, 1))

    def test_battle_end_uses_the_setting(self):
        from unittest import mock
        seen = []
        self.settings = {"clans": True, "rooms": True, "clan_exp": self.CFG}
        a, _ = clans.create(A, "Alpha", "AAAA")
        with mock.patch.object(lf, "rooms_on", lambda: True), \
                mock.patch.object(lf.custom_rooms, "room_of", lambda aid: {"id": 9}), \
                mock.patch.dict(lf._CLAN_BATTLES, {9: {"teams": {str(a["id"]): 0, "77": 1}, "done": []}}), \
                mock.patch.object(lf.clans, "add_result", lambda *x, **k: seen.append(k)):
            lf._clan_battle_result(A, True)
        self.assertEqual(seen, [{"exp": self.CFG}])


if __name__ == "__main__":
    unittest.main()
