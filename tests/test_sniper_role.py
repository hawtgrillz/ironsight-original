# SPDX-License-Identifier: AGPL-3.0-only
"""Team Sniper / Sniper Solo loadouts as the official server built them
(3,423 + 3,041 respawn blocks): the player's bolt-action rifle, the empty
TAC-OPS, the claymore, the Karambit and the mode's role (Oct 30: the
VSS and loaded sidearms were usable)."""

from __future__ import annotations

import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402


REPLAY = Path(_REPLAY_17)


def block(primary, recorded: bool = False):
    if recorded:
        lf.REPLAY_PATH = str(REPLAY)
        d = copy.deepcopy(lf._recorded_block())
    else:
        d = {"weapons": [None] * 13, "tail": bytes(33) + b"\x00\x00"}
        d["weapons"][4] = [(214, 32130, 76), 0, []]           # the player's own Mace
        d["weapons"][9] = [(0, 0xFFFF, 0), 0, []]
    d["weapons"][0] = primary
    d["weapons"][1] = [(180, 2001, 77), 1, [None] * 5]          # an M1911 with ammo
    d["weapons"][3] = [(228, 2028, 78), 0, []]                  # a flashbang
    return d


def role_of(tail: bytes) -> bytes:
    n = tail[lf.gungame.ROLE_AT]
    return tail[lf.gungame.ROLE_AT + 1:lf.gungame.ROLE_AT + 1 + n]


class SniperRole(unittest.TestCase):
    def test_vss_becomes_the_default_dsr1(self):
        d = lf._force_mode_weapon(block([(123, 1203, 55), 1, [(30, 3024, 0), None, None, None, None]]), 61)
        w = d["weapons"]
        self.assertEqual(w[0], [(112, 0xFFFF, 0), 1, [None] * 5])
        self.assertEqual(w[1], [(181, 0xFFFF, 0), 1, [None] * 5])
        self.assertEqual(w[2], [(225, 0xFFFF, 0), 0, []])
        self.assertIsNone(w[3])
        self.assertEqual(w[4], [(197, 0xFFFF, 0), 0, []])
        self.assertEqual(role_of(d["tail"]), b"team_sniper_player")

    def test_own_bolt_action_kept_with_parts(self):
        own = [(126, 33025, 228568806), 1, [(30, 3024, 0), (37, 3031, 0), None, None, None]]
        d = lf._force_mode_weapon(block(own), 71)
        self.assertEqual(d["weapons"][0], own)
        self.assertEqual(role_of(d["tail"]), b"sniper_player_solo")

    @unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
    def test_block_round_trips(self):
        d = lf._force_mode_weapon(block([(123, 1203, 55), 1, [None] * 5], recorded=True), 61)
        raw = lf.build_loadout_block(d)
        back, end = lf.parse_loadout_block(raw, 0)
        self.assertEqual(end, len(raw))
        self.assertEqual(back["weapons"], d["weapons"])
        self.assertEqual(role_of(back["tail"]), b"team_sniper_player")

    def test_other_modes_untouched(self):
        own = [(123, 1203, 55), 1, [None] * 5]
        d = lf._force_mode_weapon(block(own), 1)
        self.assertEqual(d["weapons"][0], own)
        self.assertEqual(d["weapons"][1][0], (180, 2001, 77))


if __name__ == "__main__":
    unittest.main()
