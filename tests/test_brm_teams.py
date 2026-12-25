# SPDX-License-Identifier: AGPL-3.0-only
"""Battle Royale's sides (a player, "can't kill
anyone"): with "brm_own_teams" everyone in a Battle Royale is shown a team
byte of their own (the game takes a shared byte as squad mates); Free For
All and everything else keep theirs."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import matchstate as ms  # noqa: E402

bots = lf.bots


class OwnTeams(unittest.TestCase):
    def setUp(self):
        saved = {k: bots._STATE.get(k) for k in ("own_teams", "own_team_of", "ffa")}

        def restore():
            for k, v in saved.items():
                if v is None:
                    bots._STATE.pop(k, None)
                else:
                    bots._STATE[k] = v
        self.addCleanup(restore)

    def test_players_each_their_own(self):
        a, b = ms.Player(b"A" * 16, 1, "a", 0x500, 0), ms.Player(b"B" * 16, 2, "b", 0x510, 1)
        a.team = b.team = lf.FFA_TEAM
        bots._STATE["own_teams"] = False
        self.assertEqual((lf.team_byte(a), lf.team_byte(b)), (2, 2))          # Free For All: as before
        bots._STATE["own_teams"] = True
        self.assertEqual((lf.team_byte(a), lf.team_byte(b)), (2, 3))
        self.assertEqual(lf.player_team(a), lf.FFA_TEAM)                      # the server's side unchanged

    def test_bots_each_their_own_and_apart_from_the_players(self):
        bots._STATE.update(own_teams=True, own_team_of={}, ffa=True)
        af = bytes(40)
        got = []
        for ent in (0x2A01, 0x2A02, 0x2A01):
            b = bytearray(af)
            struct.pack_into("<I", b, 10, ent)
            got.append(bots._place(bytes(b), 10, len(b), 1, None)[14])
        self.assertEqual(got, [bots.OWN_TEAM_BOTS, bots.OWN_TEAM_BOTS + 1, bots.OWN_TEAM_BOTS])
        self.assertGreaterEqual(bots.OWN_TEAM_BOTS, lf.OWN_TEAM_FIRST + lf.OWN_TEAM_PLAYERS)
        bots._STATE["own_teams"] = False
        b = bytearray(af)
        struct.pack_into("<I", b, 10, 0x2A03)
        self.assertEqual(bots._place(bytes(b), 10, len(b), 1, None)[14], bots.FFA_TEAM)


if __name__ == "__main__":
    unittest.main()
