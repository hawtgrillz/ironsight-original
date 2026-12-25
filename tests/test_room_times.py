# SPDX-License-Identifier: AGPL-3.0-only
"""A custom room's own time limits (Nov 16): the mode's named values in the room settings block (Team
Deathmatch's game_limit_time; Search and Destroy's bomb and round times) go
to the match the room starts ("room_times")."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import custom_rooms, login_flow  # noqa: E402

bots = login_flow.bots
# blocks rooms sent on the test server (Nov 15): Team Deathmatch, Search and Destroy
TDM = bytes.fromhex("01010000803f00c82f4900002041000000c8420000803f000002000000e803000000000000ffb80b"
                    "00000000000000000000000000000000000000000000000003000000")
SND = bytes.fromhex("01010000004000401c470060ea4700002041000000c8420000803f000001000000b80b000000000000"
                    "00b80b000000000000000000000000000000030000000000000000")


def with_floats(block, *vals):
    b = bytearray(block)
    for i, v in enumerate(vals):
        struct.pack_into("<f", b, 6 + 4 * i, v)
    return bytes(b)


class RoomTimes(unittest.TestCase):
    def setUp(self):
        self.settings = {"room_times": True}
        real = login_flow.match_settings
        p = mock.patch.object(login_flow, "match_settings", lambda: dict(real(), **self.settings))
        p.start()
        self.addCleanup(p.stop)
        saved = bots._STATE.get("room_times")
        self.addCleanup(lambda: bots._STATE.__setitem__("room_times", saved))

    def test_the_blocks_read(self):
        self.assertEqual(login_flow.room_times(TDM, 1), {"time_ms": 720000})
        self.assertEqual(login_flow.room_times(SND, 5), {"bomb_ms": 40000, "round_ms": 120000})
        self.assertEqual(login_flow.room_times(with_floats(TDM, 900000.0), 1), {"time_ms": 900000})
        self.assertEqual(login_flow.room_times(with_floats(SND, 30000.0, 90000.0), 5),
                         {"bomb_ms": 30000, "round_ms": 90000})
        # out of range or a layout not known: nothing
        self.assertEqual(login_flow.room_times(with_floats(TDM, 10.0), 1), {})
        self.assertEqual(login_flow.room_times(TDM, next(iter(login_flow.CTF_MODES))), {})
        self.assertEqual(login_flow.room_times(TDM, 49), {})
        self.assertEqual(login_flow.room_times(b"\x00" * 30, 1), {})

    def test_only_what_differs_is_carried(self):
        room = {"mode": 1, "time_ms": 720000}
        self.assertIsNone(login_flow._room_times_asked(room))           # the mode's own 12 minutes
        room["time_ms"] = 900000
        self.assertEqual(login_flow._room_times_asked(room), {"time_ms": 900000})
        snd = {"mode": 5, "round_ms": 90000, "bomb_ms": 40000, "time_ms": None}
        self.assertEqual(login_flow._room_times_asked(snd), {"round_ms": 90000})
        self.settings["room_times"] = False
        self.assertIsNone(login_flow._room_times_asked(room))

    def test_the_match_plays_to_them(self):
        bots._STATE["room_times"] = {"time_ms": 900000}
        with mock.patch.object(login_flow, "match_settings", lambda: {}):
            self.assertEqual(login_flow.bot_match_ms(1), 900000)
        bots._STATE["room_times"] = None
        with mock.patch.object(login_flow, "match_settings", lambda: {}):
            self.assertEqual(login_flow.bot_match_ms(1), int(login_flow.mode_rule(1).get("game_limit_time")))

    def test_the_room_keeps_them(self):
        made = custom_rooms.create(990001, {"name": "t", "mode": 5, "map": 1017, "max": 10, "score": 9,
                                            "password": "", "sub_type": custom_rooms.SUB_EVERYONE,
                                            "settings": SND})
        self.addCleanup(custom_rooms.leave, 990001)
        room = custom_rooms.set_options(990001, fixed_respawn=False, **login_flow.room_times(
            with_floats(SND, 40000.0, 90000.0), 5))
        self.assertEqual((room["round_ms"], room["bomb_ms"], room["time_ms"]), (90000, 40000, None))
        self.assertEqual(made["mode"], 5)


if __name__ == "__main__":
    unittest.main()
