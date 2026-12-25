# SPDX-License-Identifier: AGPL-3.0-only
"""KillPlayer ae's team point (the u16 after the weapon). Official: 1 in
Team Deathmatch, Free For All and Search and Destroy; 0 in Secure Point,
Capture the Flag, GunGame and for every self-kill (kind 0x15). The game adds
the 1s to the team score at the top of the screen (Oct 29: Capture
the Flag at 16/5, remote bomb suicides raising the team score)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots


def ae_of(msgs):
    return next(m for m in msgs if m[:2] == b"\xae\x00")


def team_point(ae):
    return struct.unpack_from("<H", ae, 12)[0]


class KillTeamPoint(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(lf.scp.S), dict(lf.ctf.S), dict(lf.gungame.S))
        self.addCleanup(self.restore)
        lf.scp.S["phase"] = "off"
        lf.ctf.S["phase"] = "off"
        lf.gungame.S["active"] = False

    def restore(self):
        for mod, saved in zip((lf.scp, lf.ctf, lf.gungame), self.saved):
            mod.S.clear()
            mod.S.update(saved)

    def test_team_deathmatch_kill_is_a_point(self):
        self.assertEqual(team_point(ae_of(bots.kill_msgs(0x2A01, 0x4B1, 1))), 1)

    def test_self_kill_is_no_point(self):
        ae = ae_of(bots.kill_msgs(0x4B1, 0x4B1, 220))
        self.assertEqual(team_point(ae), 0)
        self.assertEqual(struct.unpack_from("<H", ae, 18)[0], bots.KILL_SUICIDE)

    def test_capture_the_flag_and_secure_point_kills_are_no_points(self):
        lf.ctf.S["phase"] = "live"
        self.assertEqual(team_point(ae_of(bots.kill_msgs(0x2A01, 0x4B1, 1))), 0)
        lf.ctf.S["phase"] = "off"
        lf.scp.S["phase"] = "live"
        self.assertEqual(team_point(ae_of(bots.kill_msgs(0x2A01, 0x4B1, 1))), 0)

    def test_how_the_kill_was_made(self):
        """The u32 after the team point (official: 0x8 explosions, 0x20 drones,
        0x400 thrown; a barrel kill with weapon 0xffff showed a blank in the
        kill feed)."""
        flags = lambda ae: struct.unpack_from("<I", ae, 14)[0]
        self.assertEqual(flags(ae_of(bots.kill_msgs(0x2A01, 0x4B1, 1))), 0)          # AK-12
        self.assertEqual(flags(ae_of(bots.kill_msgs(0x2A01, 0x4B1, 220))), 0x8)      # frag grenade
        barrel = ae_of(bots.kill_msgs(0x2A01, 0x4B1, 0xFFFF))
        self.assertEqual(flags(barrel), 0x8)                                         # a barrel
        self.assertEqual(struct.unpack_from("<H", barrel, 18)[0], bots.KILL_BARREL)   # official kind 0x0C
        self.assertEqual(flags(ae_of(bots.kill_msgs(0x2A01, 0x4B1, 226))), 0x400)    # throwing knife
        self.assertEqual(flags(ae_of(bots.kill_msgs(0x2A01, 0x4B1, 9105, via=0x3001))), 0x28)   # FireFly

    def test_the_shown_score_counts_only_team_points(self):
        launch = b"tp" * 4
        self.addCleanup(lf._SHOWN_SCORE.pop, launch, None)
        bots._PLAYERS.setdefault(0x4B1, {})["team"] = 1
        lf._SHOWN_SCORE[launch] = {0: 0, 1: 0}
        lf._note_shown_score(launch, bots.kill(0x2A01, 0x4B1, 1))
        lf._note_shown_score(launch, bots.kill(0x2A01, 0x4B1, 1, team_point=0))
        self.assertEqual(lf._SHOWN_SCORE[launch], {0: 0, 1: 1})


if __name__ == "__main__":
    unittest.main()
