# SPDX-License-Identifier: AGPL-3.0-only
"""A tester's original-UI PC test, Dec 17: a Battle Royale's place on the results ("#0" -> "#1"), a Gun Game /
Team Gungame room's time limit, Battle Royale picked in the room dialogs on Rust, and the Gun Game bots' rush."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, brm  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

# a Team Deathmatch room block from the test server (test_room_times.py); Gun Game's has the same one named value
TDM = bytes.fromhex("01010000803f00c82f4900002041000000c8420000803f000002000000e803000000000000ffb80b"
                    "00000000000000000000000000000000000000000000000003000000")


def with_time(block, ms):
    b = bytearray(block)
    struct.pack_into("<f", b, 6, float(ms))
    return bytes(b)


def settings(**kw):
    real = lf.match_settings
    return mock.patch.object(lf, "match_settings", lambda: dict(real(), **kw))


class _BrState(unittest.TestCase):
    def setUp(self):
        saved = dict(brm.S)
        self.addCleanup(lambda: (brm.S.clear(), brm.S.update(saved)))
        brm.reset(True, 1022)


class BrPlaces(_BrState):
    A, B, C, D = ("pid", 1), ("pid", 2), ("pid", 3), ("pid", 4)

    def test_last_one_standing_is_first(self):
        brm.decide([(self.A, 0, 100.0), (self.B, 1, 100.0), (self.C, 2, 100.0), (self.D, 0, 100.0)])
        brm.decide([(self.A, 0, 100.0), (self.B, 1, 100.0), (self.C, 3, 100.0)])           # D out first
        brm.decide([(self.A, 0, 100.0), (self.C, 4, 100.0)])                                # then B
        self.assertEqual(brm.decide([(self.A, 0, 100.0)]), self.A)                         # C out: A won idle
        self.assertEqual([brm.place_of(k) for k in (self.A, self.C, self.B, self.D)], [1, 2, 3, 4])
        self.assertEqual(brm.place_of(("pid", 99)), 0)                                     # never in it

    def test_at_the_clock(self):
        brm.decide([(self.A, 0, 100.0), (self.B, 1, 50.0), (self.C, 3, 20.0), (self.D, 1, 90.0)])
        brm.decide([(self.A, 0, 100.0), (self.B, 1, 50.0), (self.C, 3, 20.0)])              # D out
        self.assertEqual(brm.at_time([(self.A, 0, 100.0), (self.B, 1, 50.0), (self.C, 3, 20.0)]), self.C)
        self.assertEqual([brm.place_of(k) for k in (self.C, self.B, self.A, self.D)], [1, 2, 3, 4])

    def test_the_results_record_carries_it(self):
        rec = lf._result_record(1, "me", place=1)
        self.assertEqual(rec[4 + 0x5B], 1)                    # the u8 after the stats block (+0x7AB0 on the client)
        self.assertEqual(rec[4 + 0x5B + 1:4 + 0x5B + 3], b"\x00\x00")
        self.assertEqual(lf._result_record(1, "me")[4 + 0x5B], 0)
        self.assertEqual(len(lf._result_record(1, "me", place=3)), len(lf._result_record(1, "me")))

    def test_only_in_battle_royale(self):
        brm.decide([(("pid", 7), 0, 100.0), (("pid", 8), 0, 100.0)])
        brm.decide([(("pid", 7), 0, 100.0)])
        with mock.patch.object(lf, "_brm_alive", return_value=[(("pid", 7), 0, 100.0)]):
            with mock.patch.object(lf, "_result_mode", return_value=lf.BR_MODE):
                place = lf._br_place_hook(7)
                self.assertEqual((place(7), place(8)), (1, 2))
                with settings(brm_result_place=False):
                    self.assertEqual(lf._br_place_hook(7)(7), 0)
            with mock.patch.object(lf, "_result_mode", return_value=2):
                self.assertEqual(lf._br_place_hook(7)(7), 0)        # Free For All: nothing there, as before


class GunGameRoomTime(unittest.TestCase):
    def test_the_rooms_time_limit(self):
        with settings(room_times=True):
            for mode in lf.GUNGAME_MODES:
                self.assertEqual(lf.room_times(with_time(TDM, 180000), mode), {"time_ms": 180000})
                self.assertEqual(lf.room_times(with_time(TDM, 10.0), mode), {})            # out of range
            self.assertEqual(lf._room_times_asked({"mode": 56, "time_ms": 180000}), {"time_ms": 180000})
            self.assertIsNone(lf._room_times_asked({"mode": 56, "time_ms": 600000}))     # the mode's own
            with settings(room_times=True, room_times_gungame=False):
                self.assertEqual(lf.room_times(with_time(TDM, 180000), 56), {})           # as before

    def test_the_match_plays_to_it(self):
        saved = bots._STATE.get("room_times")
        self.addCleanup(bots._STATE.__setitem__, "room_times", saved)
        bots._STATE["room_times"] = {"time_ms": 180000}
        with settings(bot_match_seconds=0):
            self.assertEqual(lf.bot_match_ms(56), 180000)


class RoomDialogBattleRoyale(unittest.TestCase):
    def mode_for(self, mode, map_id, **kw):
        with settings(**dict({"brm_royale": True}, **kw)):
            return lf.custom_room_mode({"c": mode, "map": map_id})

    def test_battle_royale_on_rust_stays(self):
        self.assertEqual(self.mode_for(45, 1022), 45)
        self.assertEqual(self.mode_for(45, 1021), 45)

    def test_elsewhere_or_off_the_stand_in(self):
        stand_in = lf.STAND_IN_MODES.get(45, 1)
        self.assertEqual(self.mode_for(45, 1006), stand_in)                                  # Mart: not a BR map
        self.assertEqual(self.mode_for(45, 1022, brm_royale=False), stand_in)                # its rules off
        self.assertEqual(self.mode_for(45, 1022, room_dialog_raw_modes=False), stand_in)     # as before
        self.assertEqual(self.mode_for(1, 1022), 1)                                          # others as before

    def test_resource_takeover_needs_its_zones(self):
        with mock.patch.object(lf.takeover, "has_map", side_effect=lambda m: m == 1004):
            self.assertEqual(self.mode_for(23, 1004, takeover_waves=True), 23)
            self.assertEqual(self.mode_for(23, 1005, takeover_waves=True), lf.STAND_IN_MODES.get(23, 1))


class GunGameRush(unittest.TestCase):
    def setUp(self):
        saved = {k: bots._STATE.get(k) for k in ("hunt_all", "bots", "ffa", "bot_hold_spots", "hold_spots",
                                                  "no_weapon_drops")}
        saved_gg = dict(lf.gungame.S)
        self.addCleanup(lambda: (lf.gungame.S.clear(), lf.gungame.S.update(saved_gg)))
        saved_players = dict(bots._PLAYERS)
        self.addCleanup(lambda: (bots._STATE.update(saved), bots._PLAYERS.clear(), bots._PLAYERS.update(saved_players)))
        bots._PLAYERS.clear()
        self.me = {"pos": [0.0, 0.0, 0.0], "hp": 100, "team": 0}
        far = {"pos": [5000.0, 0.0, 0.0], "hp": 100, "team": 1}
        near = {"pos": [800.0, 0.0, 0.0], "hp": 100, "team": 1}
        bots._STATE["bots"] = {1: self.me, 2: far, 3: near}
        bots._STATE["ffa"] = True

    def test_the_nearest_enemy(self):
        bots._STATE["hunt_all"] = True
        for _ in range(10):
            self.assertEqual(bots._enemy_position(self.me, nearest=True), [800.0, 0.0, 0.0])

    def test_no_hold_spots(self):
        bots._STATE["bot_hold_spots"] = True
        bots._STATE["hold_spots"] = [[0, 0, 0, 0, 0, 5]]
        bots._STATE["hunt_all"] = True
        self.assertFalse(bots._try_hold_spot(dict(self.me, path=[1]), 100.0, __import__("random")))

    def test_set_at_the_match_opening(self):
        with mock.patch.object(lf.gungame, "active", return_value=True), \
                mock.patch.object(lf, "_rewrite_bot_blocks", return_value=0):
            with settings(gungame=True, gungame_bot_rush=True):
                lf._gungame_setup(55, True)
                self.assertTrue(bots._STATE["hunt_all"])
            with settings(gungame=True):
                lf._gungame_setup(56, True)
                self.assertFalse(bots._STATE["hunt_all"])          # off by default
            with settings(gungame=True, gungame_bot_rush=True):
                lf._gungame_setup(1, True)
                self.assertFalse(bots._STATE["hunt_all"])          # Team Deathmatch: never


if __name__ == "__main__":
    unittest.main()
