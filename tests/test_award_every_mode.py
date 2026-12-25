# SPDX-License-Identifier: AGPL-3.0-only
"""Every mode on every map of its pool, a won match with three kills through the server's own paths (the join, the kills,
the match's award): the map's and the mode's win achievements, the kills, weapon EXP, XP, GP, battle pass points and the
record all move (Dec 24, a player)."""
import collections
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sightline_dev import bots, login_flow as lf, matchstate, progress as pg  # noqa: E402

AID, GUN = 7, 1
MODES = (1, 2, 3, 5, 14, 23, 45, 48, 49, 50, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 64, 65, 67, 68, 69, 70, 71)
# our servers' own settings where they are at hand (the map pools are in them), else the defaults
LIVE = ROOT / "deploy" / "match_settings.override.json"


def live_settings() -> dict:
    try:
        doc = json.loads(LIVE.read_text(encoding="utf-8"))
        doc = doc.get("settings", doc)
    except (OSError, ValueError):
        doc = {}
    return dict(doc, progression=dict(doc.get("progression") or {}, accounts="all", unlock_all_accounts=[], ranked_as_snd=1,
                                   second_mission_challenge=1))


class P:
    def __init__(self):
        self.account_id, self.launch_id, self.entity, self.slot, self.team = AID, b"M" * 16, 0x401, 0, 0
        self.pushed = []
        self.push = self.pushed.append
        self.session = self


class EveryMode(unittest.TestCase):
    def setUp(self):
        self.doc = live_settings()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = pg.Store(os.path.join(tmp.name, "progress.json"))
        for obj, name, value in ((pg, "STORE", self.store), (pg, "_match_settings", lambda: self.doc),
                                 (lf, "match_settings", lambda: dict(self.doc))):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, value)
        saved = (dict(matchstate.MATCH.players), dict(lf._MAP_OVERRIDE), dict(bots._STATS), lf._KEEP.get("progress_remote"))

        def restore():
            for d, v in ((matchstate.MATCH.players, saved[0]), (lf._MAP_OVERRIDE, saved[1]), (bots._STATS, saved[2])):
                d.clear()
                d.update(v)
            lf._KEEP["progress_remote"] = saved[3]
            pg._SETTINGS_KEPT[:] = [None, None, None]
            for d in (lf._PROG_JOIN, lf._PROG_RESULTS, lf._PROG_EVENTS, lf._RESULT_MODE):
                d.pop(AID, None)
            lf._match_mode.pop(b"M" * 16, None)
        self.addCleanup(restore)
        lf._KEEP["progress_remote"] = None
        pg._SETTINGS_KEPT[:] = [None, None, None]

    def play(self, mode, mp, won=True):
        """(the match's result, the account's state)"""
        p = P()
        matchstate.MATCH.players.clear()
        matchstate.MATCH.players[p.launch_id] = p
        lf._match_mode[p.launch_id] = mode
        lf._MAP_OVERRIDE["map"] = mp
        bots._STATS[("pid", AID)] = {"score": 0, "kills": 0}
        lf._prog_joined(AID)
        bots._STATS[("pid", AID)] = {"score": 900, "kills": 3}
        for _ in range(3):
            lf._kill_progress(p.entity, 0, GUN, p)
        lf._award_match(p, won)
        for t in threading.enumerate():
            if t.name == "award-match":
                t.join(5)
        return lf.match_result_for(AID), pg.peek(AID, self.store)

    def test_every_map_of_every_pool(self):
        ch = pg.data()["_challenges"]
        words = {c["action"] for c in ch.values() if c["category"] in ("map", "operation")}
        for mode in MODES:
            for mp in sorted(set(lf.mode_maps(mode))):
                with self.subTest(mode=mode, map=mp):
                    self.store._doc = {"v": 1, "accounts": {}, "season": pg.FRESH_START}
                    r, st = self.play(mode, mp)
                    moved = collections.Counter()
                    for i, n in st["challenges"]["count"].items():
                        moved[ch[int(i)]["action"]] = max(n, moved[ch[int(i)]["action"]])
                    self.assertEqual(moved["kill"], 3)
                    for word in (f"{pg.MAP_KEYS.get(mp)}_win", f"{pg.mode_key(mode)}_mode_win_count"):
                        if word in words:
                            self.assertEqual(moved[word], 1, word)
                    self.assertGreater(r["xp"], 0)
                    self.assertGreater(r["gp"], 0)
                    self.assertGreater(r["weapons"][str(GUN)]["gain"], 0)
                    self.assertGreater(r["pass"]["gain"], 0)
                    for table, key in (("modes", mode), ("maps", mp)):
                        row = st["record"][table][str(key)]
                        self.assertEqual((row["wins"], row["matches"], row["kills"]), (1, 1, 3))

    def test_the_two_missions(self):
        ch = pg.data()["_challenges"]
        for mode, mp, word in ((29, 1017, "epr_mode_win_count"), (32, 1006, "des_mode_win_count")):
            r, st = self.play(mode, mp)
            self.assertEqual([n for i, n in st["challenges"]["count"].items() if ch[int(i)]["action"] == word], [1])
            self.assertGreater(r["xp"], 0)

    def test_a_ranked_match_pays_as_search_and_destroy_only_when_asked(self):
        r, st = self.play(48, 1004)
        self.assertEqual((r["xp"], r["gp"]), pg.match_reward(59, 900, True))
        self.doc["progression"]["ranked_as_snd"] = 0
        pg._SETTINGS_KEPT[:] = [None, None, None]
        self.assertEqual(pg.match_reward(48, 900, True), (0, 0))
        self.assertIsNone(pg.mode_key(48))

    def test_a_finished_match_is_there_after_a_restart(self):
        _r, st = self.play(1, 1007)
        self.play(1, 1007, won=False)
        self.store.flush()
        again = pg.Store(self.store.path)                       # a new process reads the file
        now = again.get(AID)
        row = now["record"]["maps"]["1007"]
        self.assertEqual((row["matches"], row["wins"], row["kills"]), (2, 1, 6))
        self.assertGreater(now["xp"], st["xp"])
        self.assertEqual(max(n for i, n in now["challenges"]["count"].items()
                             if pg.data()["_challenges"][int(i)]["action"] == "oceanfront_win"), 1)


if __name__ == "__main__":
    unittest.main()
