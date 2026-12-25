# SPDX-License-Identifier: AGPL-3.0-only
"""(Dec 17, the 100% list: "Clan Match challenges can't count (custom-room clan battles give no progress)").
Two causes: (1) a Search and Destroy clan battle (the Clan Match queue's room is Search and Destroy Classic, 59) started
while another match was on went to a match worker, where no clan battle is set up (_room_is_clan_battle took team
modes only); (2) the queue's room is a custom room, so an earlier decision gave its players nothing but clan_match_awards.
With match_settings clan_queue_progress a queue-made match counts as the game's matchmade Clan Match (35)."""
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import progress  # noqa: E402

CLANS = {1: {"id": 10}, 2: {"id": 20}, 3: {"id": 10}, 9: None}


class SearchAndDestroyClanBattleStaysHere(unittest.TestCase):
    def check(self, mode, members):
        with mock.patch.object(lf.clans, "clan_of", lambda a: CLANS.get(a)):
            return lf._room_is_clan_battle({"mode": mode, "members": members})

    def test_bomb_modes_are_clan_battles(self):
        for mode in (5, 59, 60):
            with self.subTest(mode=mode):
                self.assertTrue(self.check(mode, [1, 2, 3]))      # was False: such a room went to a worker

    def test_still_not_one(self):
        self.assertFalse(self.check(59, [1, 3]))                 # one clan
        self.assertFalse(self.check(59, [1, 9]))                 # a player without a clan
        self.assertFalse(self.check(2, [1, 2]))                  # Free For All


class Base(unittest.TestCase):
    ROOM_ID = 41

    def setUp(self):
        self.settings = {"clans": True, "custom_rooms": True, "clan_queue_progress": True,
                         "progression": {"accounts": "all"}}
        self.room = {"id": self.ROOM_ID, "mode": 59, "members": [1, 2, 3]}
        self.calls = []
        for obj, name, value in (
                (lf, "match_settings", lambda: dict(self.settings)),
                (lf, "progress_change", lambda aid, op, args: self.calls.append((aid, op, dict(args))) or {}),
                (lf, "_push_aid", lambda aid, msgs: None),
                (lf.custom_rooms, "room_of", lambda aid: self.room if aid in self.room["members"] else None),
                (lf.clans, "clan_of", lambda aid: CLANS.get(aid))):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, value)
        lf._CLAN_QUEUE_ROOMS[self.ROOM_ID] = time.monotonic()
        lf._CLAN_BATTLES[self.ROOM_ID] = {"teams": {"10": 1, "20": 0}, "done": []}
        for a in (1, 2, 3):
            lf._CUSTOM_MATCH.add(a)
        self.addCleanup(lf._CLAN_QUEUE_ROOMS.pop, self.ROOM_ID, None)
        self.addCleanup(lf._CLAN_BATTLES.pop, self.ROOM_ID, None)
        self.addCleanup(lambda: [lf._CUSTOM_MATCH.discard(a) for a in (1, 2, 3)])

    def wait(self, n):
        end = time.time() + 2.0
        while len(self.calls) < n and time.time() < end:
            time.sleep(0.01)
        time.sleep(0.05)


class QueueMatchCounts(Base):
    def test_a_queue_match_counts(self):
        self.assertTrue(lf._clan_queue_match(1))
        self.assertTrue(lf._progress_counts(1))
        self.assertFalse(lf._boost_clock_pauses(1))       # it gives progress: no boost time back

    def test_only_the_queues_room(self):
        self.settings["clan_queue_progress"] = False
        self.assertFalse(lf._clan_queue_match(1))
        self.assertFalse(lf._progress_counts(1))          # An earlier decision, as before
        self.settings["clan_queue_progress"] = True
        lf._CLAN_QUEUE_ROOMS.pop(self.ROOM_ID)
        self.assertFalse(lf._progress_counts(1))          # a room a player made
        lf._CLAN_QUEUE_ROOMS[self.ROOM_ID] = time.monotonic()
        self.room["mode"] = 1
        self.assertFalse(lf._progress_counts(1))          # the master switched the room to another mode
        self.room["mode"] = 59
        lf._CLAN_BATTLES.pop(self.ROOM_ID)
        self.assertFalse(lf._progress_counts(1))          # no clan battle running in it

    def test_the_award_is_mode_35(self):
        player = mock.Mock(account_id=1, launch_id=501)
        lf._PROG_JOIN.pop(1, None)
        with mock.patch.dict(lf._match_mode, {501: 59}), \
                mock.patch.object(lf, "_prog_earned", lambda a, j: (300, 4)), \
                mock.patch.object(lf, "_prog_deaths", lambda a, j: 2), \
                mock.patch.object(lf, "_team_mvp", lambda p, m: False), \
                mock.patch.object(lf, "_played_in_party", lambda a: True), \
                mock.patch.object(lf, "_after_award", lambda *a, **k: None), \
                mock.patch.object(lf, "_log_progress", lambda *a: None), \
                mock.patch.object(lf, "current_map", lambda: 1001):
            lf._award_progress(player, True)
            self.wait(1)
        lf._PROG_JOIN.pop(1, None)
        self.assertEqual([(a, op, args["mode"]) for a, op, args in self.calls], [(1, "match", 35)])

    def test_clan_boxes_without_counting_the_challenge_twice(self):
        self.settings["clan_match_awards"] = True
        lf._clan_match_award(1, True)
        self.wait(1)
        self.assertEqual([(op, args.get("challenges")) for _a, op, args in self.calls], [("clan_match", False)])
        # a clan battle in a room a player made: as before (the challenge with the boxes)
        lf._CLAN_QUEUE_ROOMS.pop(self.ROOM_ID)
        lf._clan_match_award(2, True)
        self.wait(2)
        self.assertNotIn("challenges", self.calls[1][2])


class ClanMatchAsMode35(unittest.TestCase):
    def test_the_match_counts_clan_match_join_once(self):
        st = {}
        out = progress.apply_match(st, {"mode": 35, "map": 1001, "won": True, "score": 300, "kills": 4,
                                        "events": [["kill", {"gun": 1, "headshot": False, "mode": 35, "map": 1001}]]})
        self.assertEqual(st["challenges"]["count"].get("8617"), 1)
        boxes = progress.clan_match(st, True, "2026-12-17", challenges=False)
        self.assertEqual(st["challenges"]["count"].get("8617"), 1)     # not twice
        self.assertEqual(boxes["missions"], [])
        self.assertEqual((out["xp"], out["gp"]), (0, 0))               # gamemode_info.xml gives mode 35 no numbers

    def test_boxes_still_paid_without_the_challenge(self):
        st = {}
        for _ in range(3):
            got = progress.clan_match(st, True, "p", challenges=False)
        self.assertEqual([e["goods"] for e in got["storage"]], [95543001])
        self.assertNotIn("8617", (st.get("challenges") or {}).get("count", {}))


if __name__ == "__main__":
    unittest.main()
