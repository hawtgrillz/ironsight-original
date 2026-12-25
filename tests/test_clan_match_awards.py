# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17: a clan battle pays what the game's Clan Match (mode 35) paid: the Clan Match
challenges (clan_match_join: 8617 Clan Match Expert, 8618 Master) and the two clan boxes of game_config.lua
(Clan Supply Box 95543001 at 3, Clan Rare Supply Box 95553001 at 6). Behind match_settings clan_match_awards."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import progress  # noqa: E402

SUPPLY, RARE = 95543001, 95553001


def boxes(st):
    return [e["goods"] for e in st.get("storage", [])]


class ClanMatchProgress(unittest.TestCase):
    def test_boxes_at_three_and_six_once_per_period(self):
        st = {}
        got = [progress.clan_match(st, True, "2026-12-17")["storage"] for _ in range(7)]
        self.assertEqual([len(g) for g in got], [0, 0, 1, 0, 0, 1, 0])
        self.assertEqual(boxes(st), [SUPPLY, RARE])
        # a new period starts the count again
        progress.clan_match(st, False, "2026-12-18")
        progress.clan_match(st, False, "2026-12-18")
        self.assertEqual(progress.clan_match(st, False, "2026-12-18")["storage"][0]["goods"], SUPPLY)

    def test_the_boxes_go_in_as_boxes_not_gp(self):
        for goods in (SUPPLY, RARE):
            st = {}
            e = progress.to_storage(st, goods, progress.SOURCE_CHALLENGE)
            self.assertIsNotNone(e, goods)
            self.assertEqual(e["goods"], goods)      # a box opened from Storage, not its GP stand-in

    def test_clan_match_challenge_counts_and_nothing_else(self):
        st = {}
        out = progress.clan_match(st, True, "p")
        counts = st["challenges"]["count"]
        self.assertEqual(counts.get("8617"), 1)
        moved = {m[1] for m in out["missions"]}
        self.assertEqual(moved, {8617})
        self.assertEqual(int(st.get("xp", 0)), 0)
        self.assertEqual(int(st.get("gp", 0)), 0)

    def test_a_normal_match_still_counts_clan_only_in_mode_35(self):
        c = next(c for c in progress.data()["challenges"] if c["index"] == 8617)
        self.assertEqual(progress._matches(c, "clan_match_join", {"mode": 35}), 1)
        self.assertEqual(progress._matches(c, "match", {"mode": 59, "map": 1001, "won": True}), 0)
        self.assertEqual(progress._matches(c, "match", {"mode": 35, "map": 1001, "won": True}), 1)


class ClanMatchAward(unittest.TestCase):
    ROOM = {"id": 7, "members": [1, 2, 3]}
    CLANS = {1: {"id": 10}, 2: {"id": 20}, 3: None}

    def setUp(self):
        self.settings = {"clans": True, "custom_rooms": True, "clan_match_awards": True,
                         "progression": {"accounts": "all"}}
        self.calls = []
        for obj, name, value in (
                (lf, "match_settings", lambda: dict(self.settings)),
                (lf, "progress_change", lambda aid, op, args: self.calls.append((aid, op, dict(args))) or {}),
                (lf, "_push_aid", lambda aid, msgs: None),
                (lf.custom_rooms, "room_of", lambda aid: self.ROOM),
                (lf.clans, "clan_of", lambda aid: self.CLANS.get(aid))):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, value)
        lf._CLAN_BATTLES[7] = {"teams": {"10": 1, "20": 0}, "done": []}
        self.addCleanup(lf._CLAN_BATTLES.pop, 7, None)

    def wait(self, n):
        end = time.time() + 2.0
        while len(self.calls) < n and time.time() < end:
            time.sleep(0.01)
        time.sleep(0.05)

    def test_each_clan_player_once(self):
        lf._clan_match_award(1, True)
        lf._clan_match_award(2, False)
        lf._clan_match_award(1, True)            # the same battle again: nothing
        self.wait(2)
        self.assertEqual(sorted((a, op, args["won"]) for a, op, args in self.calls),
                         [(1, "clan_match", True), (2, "clan_match", False)])
        self.assertTrue(all(len(args["period"]) == 10 for _a, _op, args in self.calls))   # YYYY-MM-DD

    def test_off_by_default_and_outside_clan_battles(self):
        self.settings.pop("clan_match_awards")
        lf._clan_match_award(1, True)
        self.settings["clan_match_awards"] = True
        lf._clan_match_award(3, True)            # no clan
        lf._CLAN_BATTLES.pop(7)
        lf._clan_match_award(2, True)            # not a clan battle room
        self.wait(1)
        self.assertEqual(self.calls, [])

    def test_season_period(self):
        self.settings["clan_match_box_period"] = "season"
        self.assertEqual(lf._clan_match_period(lf.ranked_season()["start"] + 5),
                         "season-%d" % lf.ranked_season()["index"])

    def test_regional_servers_may_ask_for_it(self):
        self.assertIn("clan_match", lf.REGION_PROGRESS_OPS)


if __name__ == "__main__":
    unittest.main()
