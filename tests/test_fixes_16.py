# SPDX-License-Identifier: AGPL-3.0-only
"""A custom room's Battle Points Distribution Ratio on every battle point: kills, assists, the
objectives' rewards and the points over time, so a x5 room shows five times the points on the end screen
("room_bp_rate_all", on). Highlight Used / Unused is the game's own (the room settings we echo); a test pins that
the byte reaches the room's members unchanged."""
import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, custom_rooms, ctf, drones, login_flow as lf, scp, snd  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402

KILLER, HELPER, VICTIM = 0x2101, 0x2102, 0x2103


def room(rate_pct=None):
    """The match's room values as _room_respawn_regen_hp reads them (room_value: bots._STATE["room_times"])."""
    return {"bp_rate_pct": rate_pct} if rate_pct else {}


class Setup(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        saved = dict(bots._STATE)
        room_saved, scp_saved = dict(drones.ROOM), dict(scp.ROOM)

        def back():
            for k in set(bots._STATE) - set(saved):
                bots._STATE.pop(k, None)
            bots._STATE.update(saved)
            drones.ROOM.clear(); drones.ROOM.update(room_saved)
            scp.ROOM.clear(); scp.ROOM.update(scp_saved)
        self.addCleanup(back)
        p = mock.patch.object(lf, "match_settings", lambda: self.settings)
        p.start()
        self.addCleanup(p.stop)

    def open_match(self, rate_pct=None):
        bots._STATE["room_times"] = room(rate_pct)
        lf._room_respawn_regen_hp()

    def test_a_x5_room(self):
        self.open_match(500)
        self.assertEqual(bots.room_point_rate(), 5.0)
        self.assertEqual(bots.room_points(100), 500)
        self.assertTrue(drones.ROOM.get("score_scaled"))

    def test_x2_5(self):
        self.open_match(250)
        self.assertEqual(bots.room_points(10), 25)

    def test_no_room_or_x1(self):
        for pct in (None, 100):
            self.open_match(pct)
            self.assertEqual(bots.room_point_rate(), 1.0)
            self.assertEqual(bots.room_points(100), 100)
            self.assertFalse(drones.ROOM.get("score_scaled"))

    def test_setting_off_is_the_drone_bar_alone(self):
        self.settings["room_bp_rate_all"] = False
        self.open_match(500)
        self.assertEqual(bots.room_point_rate(), 1.0)
        self.assertEqual(drones.ROOM.get("rate"), 5.0)              # the bar as before
        self.assertFalse(drones.ROOM.get("score_scaled"))


class Kills(BotCase):
    def setUp(self):
        super().setUp()
        bots._STATE["bots"] = {KILLER: make_bot(KILLER, 1, (0, 0, 0)), HELPER: make_bot(HELPER, 1, (0, 0, 100)),
                               VICTIM: make_bot(VICTIM, 0, (0, 0, 900))}
        for e, b in bots._STATE["bots"].items():
            b["id"] = struct.pack("<I", e + 0x100)
        self.b16 = {k: bots._STATE.get(k) for k in ("room_bp_all", "room_point_rate", "point_rate_on",
                                                     "mode_point_rate", "reward_hook")}
        self.stats16 = dict(bots._STATS)
        self.popups = []
        bots._STATE["reward_hook"] = lambda k, kind, w, pts: self.popups.append(pts)

    def tearDown(self):
        bots._STATS.clear(); bots._STATS.update(self.stats16)
        bots._STATE.update(self.b16)
        super().tearDown()

    def kill(self):
        for e in (KILLER, HELPER):
            bots._STATS.pop(bots._stat_key(e), None)
        bots._STREAKS.clear()
        bots.note_damage(VICTIM, HELPER)
        bots.kill_msgs(VICTIM, KILLER, 1)
        return bots._STATS[bots._stat_key(KILLER)]["score"], bots._STATS[bots._stat_key(HELPER)]["score"]

    def test_x5_room_kill_and_assist(self):
        bots._STATE.update(room_bp_all=True, room_point_rate=5.0, point_rate_on=False)
        self.assertEqual(self.kill(), (500, 250))
        if self.popups:
            self.assertEqual(self.popups[-1], 500)                  # the "+500" popup

    def test_with_the_modes_rate(self):
        bots._STATE.update(room_bp_all=True, room_point_rate=5.0, point_rate_on=True, mode_point_rate=2.0)
        self.assertEqual(self.kill(), (1000, 500))                  # S&D x2, room x5

    def test_plain(self):
        bots._STATE.update(room_bp_all=False, room_point_rate=5.0, point_rate_on=False)
        self.assertEqual(self.kill(), (100, 50))


class Objectives(unittest.TestCase):
    def setUp(self):
        self.saved = ({k: bots._STATE.get(k) for k in ("room_bp_all", "room_point_rate", "capture_reward_hook", "bots")},
                      dict(bots._STATS), dict(bots._PLAYERS), dict(bots._PIDS))
        bots._STATE.update(room_bp_all=True, room_point_rate=5.0, bots={})
        self.got = []
        bots._STATE["capture_reward_hook"] = lambda e, m: self.got.append(struct.unpack_from("<IHHI", m, 1))
        bots._PLAYERS[0x3001] = {"team": 1}
        bots._PIDS[0x3001] = 77

    def tearDown(self):
        state, stats, players, pids = self.saved
        bots._STATE.update(state)
        for d, s in ((bots._STATS, stats), (bots._PLAYERS, players), (bots._PIDS, pids)):
            d.clear(); d.update(s)

    def score(self):
        return bots._STATS[bots._stat_key(0x3001)]["score"]

    def test_secure_point_capture(self):
        scp._capture_points(0x3001, 10)
        self.assertEqual(self.score(), 50)
        self.assertEqual(self.got[-1][3], 50)

    def test_capture_the_flag(self):
        ctf._reward_parts(0x3001, ctf.REWARD_TAKE, 50)
        self.assertEqual(self.score(), 250)

    def test_search_and_destroy_plant(self):
        with mock.patch.object(snd, "_setting", lambda k, d=None: True):
            snd._team_points(1, snd.REWARD_TEAM_PLANT, planter_pid=77)
            self.assertEqual(self.score(), snd.PLANTER_POINTS * 5)
            snd._demolition_points(77)
            self.assertEqual(self.score(), snd.PLANTER_POINTS * 5 + snd.DEMOLITION_POINTS * 5)

    def test_x1_unchanged(self):
        bots._STATE["room_bp_all"] = False
        scp._capture_points(0x3001, 10)
        self.assertEqual(self.score(), 10)


class DroneBar(unittest.TestCase):
    """drones.points: with the scores already scaled, only the points over time are multiplied here."""

    def setUp(self):
        saved_room, saved_p = dict(drones.ROOM), dict(drones._P)

        def back():
            drones.ROOM.clear(); drones.ROOM.update(saved_room)
            drones._P.clear(); drones._P.update(saved_p)
        self.addCleanup(back)
        for p in (mock.patch.object(drones, "SPEED", [1.0]), mock.patch.object(drones, "MS_MODE", {})):
            p.start()
            self.addCleanup(p.stop)
        drones._P.clear()
        drones.ROOM.clear()
        drones.ROOM["rate"] = 5.0
        self.now = 1000.0
        drones._P[1] = {"slots": [{"drone": 1}, None, None], "used": [False] * 3, "cycle": self.now - 4.2,
                        "bonus": 0, "score0": 0, "last": 0.0, "pending": {}, "pos": None, "rates": {}}

    def test_time_x5_score_as_given(self):
        drones.ROOM["score_scaled"] = True
        # 4.2 s at 420 ms a point (operation) = 10 points over time, x5 = 50; plus 100 score already scaled
        self.assertEqual(drones.points(1, score=100, now=self.now)[0], 150)

    def test_before_the_whole_sum_x5(self):
        self.assertEqual(drones.points(1, score=100, now=self.now)[0], 550)

    def test_headshot_bonus_scaled(self):
        drones.ROOM.update(score_scaled=True, headshot=20)
        drones._P[2] = dict(drones._P[1], bonus=0)
        drones.on_kill(2, 3, True, now=self.now)
        self.assertEqual(drones._P[2]["bonus"], 100)


class Highlight(unittest.TestCase):
    def test_the_rooms_highlight_byte_reaches_its_members(self):
        settings = bytearray(80)
        settings[60] = 1                                           # some byte of the block: passed on as is
        r = {"id": 7, "mode": 1, "name": "x", "map": 1001, "max": 8, "score": 100, "sub_type": 0,
             "settings": bytes(settings), "password": ""}
        self.assertTrue(custom_rooms.enter_room_msg(r).endswith(bytes(settings)))
        self.assertTrue(custom_rooms.setting_msg(r).endswith(bytes(settings)))


if __name__ == "__main__":
    unittest.main()
