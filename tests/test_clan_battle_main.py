# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 18: clan battles with main's settings now that clan_match_awards is on there.
Driven end to end: two clans (clans.py), a custom room with players of both (custom_rooms), the room's Start
(_clan_battle_setup), each player's match end (_award_match: the clan result, then the clan boxes), Storage's Receive
(receive_storage) and the Ranking screen's Clan Match tab rows (ranking_rows 35: W / L)."""
import json
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sightline_dev import progress as pg, login_flow as lf, clans, custom_rooms  # noqa: E402

# main's settings as far as this goes (read key by key from main's override: clan_match_awards true, clans, custom
# rooms, ranked, progression for every account; clan_match_box_period unset = per UTC day)
MAIN = {"progression": {"accounts": "all"}, "clans": True, "custom_rooms": True, "ranked": True,
        "clan_match_awards": True, "clan_queue_progress": True, "clan_match_queue": True}
A1, A2, B1, B2 = 101, 102, 201, 202
SUPPLY, RARE = 95543001, 95553001


class P:
    def __init__(self, aid):
        self.account_id = aid
        self.launch_id = b"cl%06d" % aid


class Sess:
    def __init__(self, aid):
        self.account_id = aid
        self.launch_id = b"cl%06d" % aid


class ClanBattles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        self.doc = json.loads(json.dumps(MAIN))
        self.pushed = []
        for obj, name, value in ((pg, "STORE", self.store),
                                 (pg, "_match_settings", lambda: self.doc),
                                 (lf, "match_settings", lambda: dict(self.doc)),
                                 (lf, "progress_state", lambda aid, cached_only=False, fresh=False:
                                  pg.peek(aid, self.store)),
                                 (lf, "_push_aid", lambda aid, msgs: self.pushed.append((aid, list(msgs)))),
                                 (lf, "_rate_finished_match", lambda player: {})):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, value)
        self.addCleanup(lambda: pg._SETTINGS_KEPT.__setitem__(slice(None), [None, None, None]))
        pg._SETTINGS_KEPT[:] = [None, None, None]
        self.addCleanup(lf._KEEP.__setitem__, "progress_remote", lf._KEEP.get("progress_remote"))
        lf._KEEP["progress_remote"] = None
        clans.use_path(os.path.join(self.tmp, "clans.json"))
        self.addCleanup(clans.use_path, None)
        custom_rooms.reset()
        self.addCleanup(custom_rooms.reset)
        self.addCleanup(lf._CLAN_BATTLES.clear)
        for aid in (A1, A2, B1, B2):
            self.store.get(aid)
        self.a, _ = clans.create(A1, "Alpha1", "AlphaClan")
        self.b, _ = clans.create(B1, "Bravo1", "BravoClan")
        clans.join(self.a["id"], A2, "Alpha2")
        clans.join(self.b["id"], B2, "Bravo2")
        saved = set(lf._CUSTOM_MATCH)
        self.addCleanup(lambda: (lf._CUSTOM_MATCH.clear(), lf._CUSTOM_MATCH.update(saved)))

    def battle(self, alpha_won: bool):
        """One clan battle: a TDM room with both clans, its Start, every player's match end."""
        room = custom_rooms.create(A1, {"name": "clan war", "mode": 1, "map": 1001, "max": 8, "score": 100})
        for aid in (A2, B1, B2):
            custom_rooms.join(aid, room["id"])
        teams = lf._clan_battle_setup(custom_rooms.get(room["id"]))
        self.assertEqual(sorted(teams), sorted([self.a["id"], self.b["id"]]))
        lf._CUSTOM_MATCH.update({A1, A2, B1, B2})          # a custom room's match (no XP / GP)
        for aid in (A1, A2, B1, B2):
            lf._award_match(P(aid), alpha_won == (aid in (A1, A2)))
        for t in [t for t in threading.enumerate() if t.name == "clan-match-award"]:
            t.join(3)
        for aid in (A1, A2, B1, B2):
            custom_rooms.leave(aid)

    def boxes(self, aid):
        return sorted(int(e["goods"]) for e in pg.peek(aid, self.store).get("storage", [])
                      if int(e["goods"]) in (SUPPLY, RARE))

    def clan_tab(self):
        """{clan name: (matches, wins)} from the Clan Match tab's rows (row tail: f32 score, u32 place, kills,
        deaths, assists, matches, wins, then 3 x u16)."""
        out = {}
        for row in lf.ranking_rows(35, 0, 19):
            score, place, _k, _d, _a, matches, wins = struct.unpack_from("<fIIIIII", row, len(row) - 6 - 28)
            name = "AlphaClan" if "AlphaClan".encode("utf-16-le") in row else "BravoClan"
            out[name] = (matches, wins, place)
        return out

    def test_boxes_at_3_and_6_and_the_tab(self):
        for n in range(1, 7):
            self.battle(alpha_won=n % 3 != 0)              # Alpha wins 4, Bravo 2
            want = [g for need, g in pg.CLAN_MATCH_BOXES if n >= need]
            for aid in (A1, A2, B1, B2):
                self.assertEqual(self.boxes(aid), sorted(want), (n, aid))
        tab = self.clan_tab()
        self.assertEqual(tab["AlphaClan"][:2], (6, 4))     # 6 matches: 4 Win / 2 Lost
        self.assertEqual(tab["BravoClan"][:2], (6, 2))
        self.assertEqual(tab["AlphaClan"][2], 1)           # first place
        # each player's boxes open from Storage
        for aid in (A1, B2):
            for e in list(pg.peek(aid, self.store)["storage"]):
                self.assertTrue(lf.receive_storage(Sess(aid), b"\xb7" + struct.pack("<QI", int(e["suid"]), 0) + b"\x00"))
            self.assertEqual(self.boxes(aid), [])
        # the 7th battle today: no third box
        self.battle(alpha_won=True)
        self.assertEqual(self.boxes(A2), sorted([SUPPLY, RARE]))   # A2's two still unopened, nothing new

    def test_without_the_setting_no_boxes_but_the_tab_counts(self):
        self.doc["clan_match_awards"] = False
        for _ in range(3):
            self.battle(alpha_won=True)
        self.assertEqual(self.boxes(A1), [])
        self.assertEqual(self.clan_tab()["AlphaClan"][:2], (3, 3))


if __name__ == "__main__":
    unittest.main()
