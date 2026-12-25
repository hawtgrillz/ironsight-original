# SPDX-License-Identifier: AGPL-3.0-only
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow  # noqa: E402

# CreateRoom 30 as the client sent it (Oct 21): "the owner's Room", 12 players,
# score 100, mode 1 (Team Deathmatch), map 1022 (Rust), region "nae"
CREATE_TDM = bytes.fromhex(
    "30185a006f00720076002e0027007300200052006f006f006d000c6400000001fe0300000003000000036e616501010000803f00"
    "c82f4900002041000000c8420000803f000002000000e803000000000000ffb80b0000000000000000000000000000000000"
    "0000000000000003000000")


class Session:
    launch_id = b"\x0c" * 8
    account_id = 1
    push = None


class CustomRoom(unittest.TestCase):
    def tearDown(self):
        login_flow._match_mode.pop(Session.launch_id, None)
        login_flow._rooms.pop(Session.launch_id, None)

    def test_room_keeps_the_picked_mode(self):
        out = login_flow.create_room(Session(), CREATE_TDM, "Zorv.")
        self.assertEqual(out[0][0], 0x31)
        self.assertEqual(struct.unpack_from("<IB", out[0], 1), (1, 1))      # room 1, Team Deathmatch
        self.assertEqual(login_flow._match_mode[Session.launch_id], 1)

    def test_creator_is_listed(self):
        out = login_flow.create_room(Session(), CREATE_TDM, "Zorv.")
        ops = [m[0] for m in out]
        self.assertIn(0x3D, ops)
        users = next(m for m in out if m[0] == 0x3D)
        self.assertIn("Zorv.".encode("utf-16-le"), users)

    def test_unknown_mode_falls_back(self):
        bad = bytearray(CREATE_TDM)
        n = bad[1]
        bad[2 + n + 5] = 0xEE          # mode byte after u8 players + u32 score
        login_flow.create_room(Session(), bytes(bad), "Zorv.")
        self.assertEqual(login_flow._match_mode[Session.launch_id], login_flow.CUSTOM_ROOM_MODE)


# RoomSettingChange 39 as the client sent it (Oct 22): mode 67, map 1004,
# 12 players, score 70, region "auto"
SETTING = bytes.fromhex(
    "390043185a006f00720076002e0027007300200052006f006f006d00ec0300000c460000000000000000046175746f0101"
    "0000803f007c124900002041000000c8420000803f000002000000e803000000000000ffb80b0000000000000000000000"
    "00000000000000000000000000")


class RoomSettings(unittest.TestCase):
    def tearDown(self):
        login_flow._match_mode.pop(Session.launch_id, None)
        login_flow._rooms.pop(Session.launch_id, None)

    def test_answer_in_the_order_the_client_reads(self):
        from unittest import mock
        with mock.patch.object(login_flow, "set_map") as set_map:
            out = login_flow.room_setting(Session(), SETTING)
        a = out[0]
        self.assertEqual(a[:2], b"\x39\x00")                         # result 0
        n = a[2]
        self.assertEqual(a[3:3 + n].decode("utf-16-le"), "Zorv.'s Room")
        o = 3 + n
        self.assertEqual(struct.unpack_from("<BIBI", a, o), (0x43, 1004, 12, 70))
        o += 10
        self.assertEqual(a[o:o + 6], b"\x00\x00\x00\x00\x00\x00")   # u8, empty password, u32
        self.assertEqual(a[o + 6:], SETTING[SETTING.index(b"auto") + 4:])
        set_map.assert_called_with(1004)

    def test_a_room_doesnt_move_a_match_being_played(self):
        # Oct 25 (a player): a room made on another map in the middle of a
        # match moved the live match's respawns and bots to that map
        from unittest import mock
        live = {"map": 1004}
        with mock.patch.object(login_flow, "set_map") as set_map, \
                mock.patch.object(login_flow, "_live_match", lambda launch: live):
            login_flow.create_room(Session(), CREATE_TDM, "Zorv.")
            login_flow.room_setting(Session(), SETTING)
        set_map.assert_not_called()

    def test_short_frame_is_ignored(self):
        self.assertEqual(login_flow.room_setting(Session(), SETTING[:20]), [])

    def test_capture_the_flag_shows_its_own_goal(self):
        # Nov 6, a player: a room switched to CTF kept the 100 of Team
        # Deathmatch and the HUD said 100 captures to win; the server plays
        # to 5. The room's settings answer now says 5.
        from unittest import mock
        ctf_setting = bytearray(SETTING)
        ctf_setting[2] = 53
        n = ctf_setting[3]
        o = 4 + n
        struct.pack_into("<I", ctf_setting, o, 1020)               # Cruise
        struct.pack_into("<I", ctf_setting, o + 5, 100)             # the score the client kept
        with mock.patch.object(login_flow, "set_map"):
            out = login_flow.room_setting(Session(), bytes(ctf_setting))
        a = out[0]
        self.assertEqual(struct.unpack_from("<BIBI", a, 3 + a[2]), (53, 1020, 12, 5))
        self.assertEqual(login_flow.room_goal(1, 100), 100)       # Team Deathmatch keeps its pick

    def test_a_ctf_room_is_created_with_its_goal(self):
        made = bytearray(CREATE_TDM)
        n = made[1]
        made[2 + n + 5] = 53                                         # the mode byte (see above)
        out = login_flow.create_room(Session(), bytes(made), "player-455bea")
        self.assertEqual(login_flow._match_mode[Session.launch_id], 53)
        self.assertEqual(login_flow._rooms[Session.launch_id]["b"], 5)
        self.assertIn(struct.pack("<I", 5), out[0])


if __name__ == "__main__":
    unittest.main()
