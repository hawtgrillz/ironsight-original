# SPDX-License-Identifier: AGPL-3.0-only
"""The career record (progress.add_record, records.py): the profile's record
view and the results screen's point log show the player's own matches."""

from pathlib import Path
import os
import struct
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import progress as pg  # noqa: E402
from sightline_dev import records  # noqa: E402


REPLAY = _REPLAY_17   # as test_match
TDM, FFA = 1, 23
AIRPORT, OCEAN = 1017, 1007


def season_entries(msg: bytes) -> list[dict]:
    """The reader 0x14036c720: 76-byte entries after 72 <sub>."""
    names = ("kind", "key", "kills", "deaths", "assists", "most_kills", "x1c", "x20", "minutes",
             "matches", "wins", "x30", "h34", "h36", "map", "x3c", "x40", "f54", "best_kdr",
             "x44", "x48", "h4c")
    body = msg[2:]
    assert len(body) % 76 == 0, len(body)
    return [dict(zip(names, records.SEASON_ENTRY.unpack_from(body, o))) for o in range(0, len(body), 76)]


def view_record(msg: bytes) -> dict:
    """ViewRecord 28 as 0x14026d530 reads it."""
    head = struct.unpack_from("<fIIIBIII9f", msg, 1)
    mode, n = struct.unpack_from("<BH", msg, 66)
    assert len(msg) == 69 + 16 * n
    rows = [struct.unpack_from("<4I", msg, 69 + 16 * i) for i in range(n)]
    return {"kdr": head[0], "kills": head[1], "deaths": head[2], "assists": head[3],
            "wins": head[6], "losses": head[7], "winrate": head[8], "mode": mode, "rows": rows}


class Bookkeeping(unittest.TestCase):
    def test_matches_add_up_per_mode_and_map(self):
        st = {}
        pg.add_record(st, TDM, AIRPORT, True, kills=20, deaths=5, assists=3, headshots=4, seconds=600, xp=900, gp=800)
        pg.add_record(st, TDM, OCEAN, False, kills=7, deaths=0, seconds=59, xp=300, gp=200)
        pg.add_record(st, FFA, AIRPORT, False, kills=12, deaths=12, seconds=300)
        tdm = st["record"]["modes"][str(TDM)]
        self.assertEqual((tdm["kills"], tdm["deaths"], tdm["assists"], tdm["matches"], tdm["wins"]),
                         (27, 5, 3, 2, 1))
        self.assertEqual(tdm["most_kills"], 20)
        self.assertEqual(tdm["best_kdr"], 7.0)            # 7 kills, no deaths: 7 / 1
        self.assertEqual(st["record"]["maps"][str(AIRPORT)]["matches"], 2)
        total = pg.record_totals(st=st)
        self.assertEqual((total["kills"], total["matches"], total["wins"], total["seconds"]), (39, 3, 1, 959))
        self.assertEqual(st["record"]["recent"][str(TDM)], [[20, 5, 800, 900], [7, 0, 200, 300]])
        self.assertEqual(st["record"]["last_mode"], FFA)

    def test_only_the_last_ten_matches_of_a_mode(self):
        st = {}
        for i in range(14):
            pg.add_record(st, TDM, AIRPORT, False, kills=i)
        recent = st["record"]["recent"][str(TDM)]
        self.assertEqual(len(recent), pg.RECENT_KEEP)
        self.assertEqual([r[0] for r in recent], list(range(4, 14)))     # oldest first

    def test_apply_match_counts_the_record(self):
        st = pg.new_state()
        events = [["kill", {"gun": 1, "headshot": True}], ["kill", {"gun": 1}], ["assist", {}]]
        res = pg.apply_match(st, {"mode": TDM, "map": AIRPORT, "won": True, "score": 1000, "kills": 2,
                                  "deaths": 3, "seconds": 420, "events": events})
        row = st["record"]["modes"][str(TDM)]
        self.assertEqual((row["kills"], row["deaths"], row["assists"], row["headshots"], row["seconds"]),
                         (2, 3, 1, 1, 420))
        self.assertEqual(st["record"]["recent"][str(TDM)], [[2, 3, res["gp"], res["xp"]]])

    def test_odd_numbers_from_a_region_are_held_in(self):
        st = pg.new_state()
        pg.apply_match(st, {"mode": TDM, "map": "x", "won": False, "kills": 10 ** 9, "deaths": -4,
                            "seconds": "soon"})
        row = st["record"]["modes"][str(TDM)]
        self.assertEqual((row["kills"], row["deaths"], row["seconds"]), (999, 0, 0))
        self.assertNotIn("maps", st["record"])                    # no map number: no map row


class Messages(unittest.TestCase):
    def setUp(self):
        self.st = {}
        pg.add_record(self.st, TDM, AIRPORT, True, kills=20, deaths=5, assists=3, headshots=4,
                      seconds=600, xp=900, gp=800)
        pg.add_record(self.st, FFA, OCEAN, False, kills=6, deaths=12, seconds=330, xp=100, gp=90)
        self.rec, self.total = self.st["record"], pg.record_totals(st=self.st)

    def test_totals_in_kind_2_for_the_record_view(self):
        sub2, sub3, sub4 = records.season_msgs(self.rec, self.total)
        self.assertEqual(sub2[:2], b"\x72\x02")
        kinds = season_entries(sub2)
        self.assertEqual([e["kind"] for e in kinds], [1, 2, 4])           # as the official 72 02
        t = kinds[1]
        self.assertEqual((t["kills"], t["deaths"], t["assists"], t["most_kills"], t["matches"], t["wins"]),
                         (26, 17, 3, 20, 2, 1))
        self.assertEqual(t["minutes"], 15)                                 # 930 s
        self.assertAlmostEqual(t["best_kdr"], 4.0)
        self.assertEqual(kinds[0]["kills"] + kinds[2]["kills"], 0)

    def test_one_entry_per_mode_and_per_map(self):
        _sub2, sub3, sub4 = records.season_msgs(self.rec, self.total)
        modes = season_entries(sub3)
        self.assertEqual([(e["kind"], e["key"], e["kills"]) for e in modes], [(2, TDM, 20), (2, FFA, 6)])
        maps = season_entries(sub4)
        self.assertEqual([(e["map"], e["kills"]) for e in maps], [(OCEAN, 6), (AIRPORT, 20)])

    def test_new_account_sends_empty_lists(self):
        sub2, sub3, sub4 = records.season_msgs({}, pg.record_totals(st={}))
        self.assertEqual(len(season_entries(sub2)), 3)
        self.assertEqual((sub3, sub4), (b"\x72\x03", b"\x72\x04"))
        v = view_record(records.view_record({}, pg.record_totals(st={})))
        self.assertEqual((v["kills"], v["rows"], v["winrate"]), (0, [], 0.0))

    def test_view_record_and_point_log(self):
        v = view_record(records.view_record(self.rec, self.total))
        self.assertEqual((v["kills"], v["deaths"], v["assists"], v["wins"], v["losses"]), (26, 17, 3, 1, 1))
        self.assertAlmostEqual(v["kdr"], 26 / 17, places=5)
        self.assertAlmostEqual(v["winrate"], 0.5)
        self.assertEqual(v["mode"], FFA)                                   # the mode played last
        self.assertEqual(v["rows"], [(6, 12, 90, 100)])
        tdm = view_record(records.view_record(self.rec, self.total, mode=TDM))
        self.assertEqual(tdm["rows"], [(20, 5, 800, 900)])


class Server(unittest.TestCase):
    """login_flow with progression on for account 1 (as test_progress)."""

    class S:
        def __init__(self, aid):
            self.account_id, self.launch_id, self.entity = aid, bytes([aid]) * 16, 0x401
            self.pushed = []
            self.push = self.pushed.append
            self.session = self

    def setUp(self):
        from sightline_dev import bots, login_flow
        self.lf, self.bots = login_flow, bots
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        for mod, name, value in ((pg, "settings", lambda ms=None: dict(pg.DEFAULTS, accounts=[1])),
                                 (pg, "MISSIONS_PATH", os.path.join(self.tmp, "missions.json")),
                                 (pg, "STORE", self.store),
                                 (login_flow, "match_settings", lambda: {"progression": {"accounts": [1]}})):
            self.addCleanup(setattr, mod, name, getattr(mod, name))
            setattr(mod, name, value)
        login_flow._OWNED_CACHE.clear()
        saved = dict(bots._STATS)
        self.addCleanup(lambda: (bots._STATS.clear(), bots._STATS.update(saved)))
        login_flow._PROG_JOIN.pop(1, None)
        login_flow._PROG_RESULTS.pop(1, None)
        if os.path.exists(REPLAY):
            self.addCleanup(setattr, login_flow, "REPLAY_PATH", login_flow.REPLAY_PATH)
            login_flow.REPLAY_PATH = REPLAY

    def award(self, p, won=True):
        self.lf._award_match(p, won)
        for t in threading.enumerate():              # the result is there before its messages are sent: wait for both
            if t.name == "award-match":
                t.join(5)
        return self.lf.match_result_for(1)


@unittest.skipUnless(os.path.exists(REPLAY), "needs the lobby recording")
class Lobby(Server):
    def test_lobby_has_the_players_own_record(self):
        lf = self.lf
        pg.update(1, lambda st: pg.add_record(st, TDM, AIRPORT, True, kills=33, deaths=11), store=self.store)
        lf._lobby_sent.discard(self.S(1).launch_id)
        out = lf.enter_lobby_reply(self.S(1))
        views = [m for m in out if m[:1] == b"\x28"]
        self.assertEqual(len(views), 1)
        self.assertEqual(view_record(views[0])["kills"], 33)
        totals = [m for m in out if m[:2] == b"\x72\x02"]
        self.assertEqual(len(totals), 1)
        self.assertEqual(season_entries(totals[0])[1]["kills"], 33)
        self.assertEqual(len([m for m in out if m[:1] == b"\x72"]), 3)

    def test_without_progression_the_lobby_is_as_before(self):
        lf = self.lf
        lf._lobby_sent.discard(self.S(2).launch_id)
        out = lf.enter_lobby_reply(self.S(2))
        recorded = [m for m in lf.lobby_data(2) if m[:1] in (b"\x28", b"\x72")]
        self.assertEqual([m for m in out if m[:1] in (b"\x28", b"\x72")], recorded)


class RecordViewRequest(Server):
    def test_the_record_view_gets_the_season_records(self):
        lf = self.lf
        pg.update(1, lambda st: pg.add_record(st, TDM, AIRPORT, True, kills=5, deaths=2), store=self.store)
        handler = lf.make_login_handler(None)

        class F:
            payload = b"\x72\x0d"
        out = list(handler(self.S(1), F()))
        self.assertEqual([m[:2] for m in out], [b"\x72\x02", b"\x72\x03", b"\x72\x04"])
        self.assertEqual(season_entries(out[0])[1]["kills"], 5)
        self.assertEqual(list(handler(self.S(2), F())), [])            # progression off: no answer


class EndOfMatch(Server):
    def test_the_finished_match_is_in_the_record(self):
        lf, p = self.lf, self.S(1)
        self.bots._STATS[("pid", 1)] = {"score": 0, "kills": 0, "deaths": 0}
        lf._prog_joined(1)
        lf._PROG_JOIN[1]["joined"] -= 300
        self.bots._STATS[("pid", 1)] = {"score": 1200, "kills": 12, "deaths": 4}
        self.award(p)
        st = self.store.get(1)
        mode = lf._match_mode.get(p.launch_id, lf.RECORDED_MODE)
        row = st["record"]["modes"][str(mode)]
        self.assertEqual((row["kills"], row["deaths"], row["matches"], row["wins"]), (12, 4, 1, 1))
        self.assertGreaterEqual(row["seconds"], 300)
        # official order: de 00, then ViewRecord and the three SeasonRecords
        i = p.pushed.index(b"\xde\x00")
        self.assertEqual([m[:1] for m in p.pushed[i + 1:]], [b"\x28", b"\x72", b"\x72", b"\x72"])
        self.assertEqual(view_record(p.pushed[i + 1])["rows"][-1][:2], (12, 4))


if __name__ == "__main__":
    unittest.main()
