# SPDX-License-Identifier: AGPL-3.0-only
"""F5-F7 emotes: an empty one is filled from the loadout the player has
picked, whose emote names the game shows (Nov 12: after a loadout
switch F7 played Rest, from the loadout they had spawned with)."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402


class P:
    account_id = 48
    entity = 0x3301


class Fill(unittest.TestCase):
    def setUp(self):
        for name in ("loadout_block", "life_loadout_block", "parse_loadout_block", "match_settings"):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        lf.loadout_block = lambda aid: b"PICKED"
        lf.life_loadout_block = lambda player: b"SPAWNED"
        emotes = {b"PICKED": [(0, 10501), (0, 10502), (0, 10531), None],     # ... Verge of Tears
                  b"SPAWNED": [(0, 10501), (0, 10502), (0, 10520), None]}    # ... Rest
        lf.parse_loadout_block = lambda block, off: ({"emotes": emotes[block]}, 0)
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)

    def a0(self, radio):
        return b"\xa0\x00\x00" + struct.pack("<III", radio, P.entity, 0)

    def test_the_picked_loadouts_emote(self):
        out = lf._emote_filled(P(), self.a0(16))
        self.assertEqual(struct.unpack_from("<I", out, 11)[0], 10531)
        self.assertEqual(struct.unpack_from("<I", lf._emote_filled(P(), self.a0(14)), 11)[0], 10501)

    def test_the_old_way_by_setting(self):
        self.settings["emote_fill_life"] = True
        self.assertEqual(struct.unpack_from("<I", lf._emote_filled(P(), self.a0(16)), 11)[0], 10520)

    def test_a_filled_one_is_left_alone(self):
        msg = b"\xa0\x00\x00" + struct.pack("<III", 16, P.entity, 10777)
        self.assertEqual(lf._emote_filled(P(), msg), msg)


if __name__ == "__main__":
    unittest.main()
