# SPDX-License-Identifier: AGPL-3.0-only
"""Battle Royale's one team byte for everyone (match setting brm_team_byte, Dec 9)."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import login_flow  # noqa: E402

bots = login_flow.bots


class P:
    team, slot = 1, 3


class TeamByte(unittest.TestCase):
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("brm_team_byte", "own_teams", "ffa", "squad_bytes", "squad_of")}

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                bots._STATE.pop(k, None)
            else:
                bots._STATE[k] = v

    def _af(self):
        return struct.pack("<I", 77) + bytes([1]) + bytes(40)

    def test_one_byte_for_bots_and_players(self):
        bots._STATE.update(brm_team_byte=6, own_teams=True, ffa=True)
        self.assertEqual(bots._place(self._af(), 0, 45, 0, None)[4], 6)
        self.assertEqual(login_flow.team_byte(P()), 6)

    def test_unset_keeps_ffa_and_own_teams(self):
        bots._STATE.update(brm_team_byte=None, own_teams=False, ffa=True)
        self.assertEqual(bots._place(self._af(), 0, 45, 0, None)[4], bots.FFA_TEAM)
        self.assertEqual(login_flow.team_byte(P()), 1)


class Squads(unittest.TestCase):
    def setUp(self):
        TeamByte.setUp(self)
        self.addCleanup(TeamByte.tearDown, self)
        bots._STATE.update(squad_bytes=[0, 1, 2, 3, 4], squad_of={}, brm_team_byte=None, own_teams=False)

    def test_the_bots_come_first_and_the_player_still_has_no_mates(self):
        """Dec 24, a tester: three bots on the player's side of the scoreboard. The bots are placed before the player."""
        got = [bots.squad_byte(("bot", 100 + i)) for i in range(12)]
        self.assertEqual(login_flow.team_byte(P()), 0)
        self.assertEqual(bots.squad_byte(("player", 1)), 1)             # a second player: none of the bots' either
        self.assertEqual(set(got), {2, 4})                              # 3 is the NPCs', which the scoreboard leaves out
        self.assertEqual(bots._place(struct.pack("<I", 100) + bytes(41), 0, 45, 0, None)[4], got[0])

    def test_four_players_are_apart(self):
        self.assertEqual({bots.squad_byte(("player", i)) for i in range(4)}, {0, 1, 2, 4})

    def test_a_drop_bot_is_an_npc_not_an_enemy_on_the_board(self):
        for st in ({"squad_bytes": [0, 1, 2, 3, 4]}, {"squad_bytes": None, "ffa": True}):
            bots._STATE.update(st)
            self.assertEqual(bots._place(struct.pack("<I", 900) + bytes(41), 0, 45, 3, None)[4], 3)


if __name__ == "__main__":
    unittest.main()
