# SPDX-License-Identifier: AGPL-3.0-only
"""A custom room's settings block has the shape of the room's mode (Dec 22): read in another mode's shape, the Max HP came out as 0 and the
game showed no health bar and no blood (Boxing, Firefly War, Countdown, Ranked Match). "room_block_shape", off unless set."""
import struct
import unittest
from unittest import mock

from sightline_dev import custom_rooms, login_flow as lf

TDM, SND = lf.PUG_ROOM_BLOCKS[1], lf.PUG_ROOM_BLOCKS[5]


def read(block: bytes, mode: int) -> dict:
    """As the game reads it (0x140348AA0): the mode's named values, then the fixed fields."""
    keys = lf.room_block_keys(mode)
    o = 6 + 4 * len(keys) + 5
    return dict(zip(keys, struct.unpack_from(f"<{len(keys)}f", block, 6)), max_hp=struct.unpack_from("<f", block, o)[0],
                respawn=struct.unpack_from("<I", block, o + 10)[0], left=len(block) - o - lf.ROOM_OPTS_TAIL)


class RoomBlockShape(unittest.TestCase):
    def test_the_fault(self):
        self.assertEqual(720000.0, struct.unpack_from("<f", TDM, 6)[0])
        self.assertNotEqual(100.0, read(TDM, 52)["max_hp"])

    def test_every_mode_reads_its_max_hp(self):
        for block, respawn in ((TDM, 2), (SND, 1)):
            for mode in range(1, 73):
                got = read(lf.shape_room_block(block, mode), mode)
                self.assertEqual((100.0, respawn, 4), (got["max_hp"], got["respawn"], got["left"]), mode)

    def test_values_as_made(self):
        self.assertEqual({"demolition_bomb_act_time": 40000.0, "round_time": 120000.0},
                         {k: v for k, v in read(lf.shape_room_block(TDM, 5), 5).items() if k.endswith("_time")})
        self.assertEqual(720000.0, read(lf.shape_room_block(SND, 1), 1)["game_limit_time"])

    def test_the_right_shape_and_what_is_no_block_stay(self):
        for block, mode in ((TDM, 1), (TDM, 25), (SND, 5), (TDM[:-4], 1), (b"\x00", 52), (b"", 52), (TDM[:20], 52)):
            self.assertEqual(block, lf.shape_room_block(block, mode))
        own = lf.shape_room_block(TDM, 2)
        self.assertEqual(own, lf.shape_room_block(own, 2))

    def test_the_rooms_own_options_stay(self):
        at = len(TDM) - 4 - lf.ROOM_OPTS_TAIL
        block = TDM[:at] + struct.pack("<f", 250.0) + TDM[at + 4:]
        self.assertEqual(lf.room_options(block, 4), lf.room_options(lf.shape_room_block(block, 52), 4))
        self.assertEqual(250, lf.room_options(lf.shape_room_block(block, 52), 4)["max_hp"])

    def test_both_room_messages_and_the_setting(self):
        room = {"id": 3, "mode": 52, "name": "Room", "map": 1001, "status": 0, "max": 12, "score": 5, "sub_type": 0, "settings": TDM}
        for on in (False, True):
            with mock.patch.object(lf, "match_settings", return_value={"room_block_shape": on}):
                want = lf.shape_room_block(TDM, 52) if on else TDM
                for msg in (custom_rooms.enter_room_msg(room), custom_rooms.setting_msg(room)):
                    self.assertTrue(msg.endswith(struct.pack("<I", 0) + want))
        self.assertEqual(TDM, room["settings"])

    def test_a_ranked_room_told_as_classic_has_classics_shape(self):
        for on, told in ((False, 48), (True, 59)):
            with mock.patch.object(lf, "match_settings", return_value={"room_block_shape": True, "ranked_as_classic": on}), \
                    mock.patch.object(lf.snd, "_setting", lambda k, d=None: on if k == "ranked_as_classic" else d):
                for block in (TDM, SND, lf.shape_room_block(SND, 48)):
                    got = read(lf._room_block_out(block, 48), told)
                    self.assertEqual((100.0, 4), (got["max_hp"], got["left"]), told)
                if on:
                    self.assertEqual((40000.0, 120000.0), (got["demolition_bomb_act_time"], got["round_time"]))


if __name__ == "__main__":
    unittest.main()
