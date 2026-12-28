# SPDX-License-Identifier: AGPL-3.0-only
"""Kill kinds and reward points as the game's own reward script gives them
(reward_trigger.lua kill_character; Nov 4, from a player's drone kill report)."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

A, B, C = 0x7A001, 0x7A002, 0x7A003


class KillRewards(unittest.TestCase):
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("reward_hook", "ffa", "record_hook", "kill_score_hook",
                                                      "death_hooks", "team_point_hook")}
        self.extras = dict(bots.EXTRAS)
        bots.EXTRAS.update(rewards=True, respawn=False)
        self.rewards = []
        bots._STATE["reward_hook"] = lambda killer, kind, weapon, points: self.rewards.append((killer, kind, points))
        bots._STATE["ffa"] = False
        bots._STATE["death_hooks"] = {}
        for e, team in ((A, 1), (B, 0), (C, 0)):
            bots._PLAYERS[e] = {"team": team, "hp": 100.0}
        bots._STREAKS.clear()
        for e in (A, B, C):
            bots._STATS.pop(bots._stat_key(e), None)

    def tearDown(self):
        bots._STATE.update(self.saved)
        bots.EXTRAS.clear()
        bots.EXTRAS.update(self.extras)
        for e in (A, B, C):
            bots._PLAYERS.pop(e, None)
            bots._STATS.pop(bots._stat_key(e), None)
            bots._LAST_PART.pop(e, None)
        bots._STREAKS.clear()

    def ae_kind(self, msgs):
        ae = [m for m in msgs if m[:1] == b"\xae"][0]
        return struct.unpack_from("<H", ae, 2 + 4 + 4 + 2 + 2 + 4)[0]

    def test_a_drones_kill(self):
        msgs = bots.kill_msgs(B, A, 9119, via=0x5555)
        self.assertEqual(self.ae_kind(msgs), 0x0B)
        self.assertEqual(self.rewards, [(A, 0x0B, 50)])

    def test_a_grenade_kill_is_a_plain_kill(self):
        msgs = bots.kill_msgs(B, A, 220)            # frag grenade
        self.assertEqual(self.ae_kind(msgs), 0x01)
        self.assertEqual(self.rewards, [(A, 0x01, 100)])

    def test_close_call(self):
        bots._PLAYERS[A]["hp"] = 6.0
        bots.kill_msgs(B, A, 1)
        self.assertEqual(self.rewards, [(A, 0x07, 100)])

    def test_king_slayer(self):
        bots._STATS[bots._stat_key(B)] = {"kills": 3, "deaths": 0, "score": 300}
        bots._STATS[bots._stat_key(C)] = {"kills": 1, "deaths": 0, "score": 100}
        msgs = bots.kill_msgs(B, A, 1)
        self.assertEqual(self.ae_kind(msgs), 0x0D)
        self.assertEqual(self.rewards, [(A, 0x0D, 150)])

    def test_the_chain_count_and_its_end_at_death(self):
        """The last byte of KillPlayer, as in the official recordings: the chain's count, back to 1 after the killer's own
        death however soon the next kill comes (8 of 8), 0 for a self-kill."""
        combo = lambda msgs: [m for m in msgs if m[:1] == b"\xae"][0][-1]          # noqa: E731
        self.assertEqual([combo(bots.kill_msgs(v, A, 1)) for v in (B, C, B)], [1, 2, 3])
        self.assertEqual(combo(bots.kill_msgs(A, B, 1)), 1)
        self.assertEqual(combo(bots.kill_msgs(C, A, 1)), 1)          # A died since: a new chain
        self.assertEqual(combo(bots.kill_msgs(A, A, 220)), 0)
        self.assertEqual(combo(bots.kill_msgs(B, A, 1)), 1)          # and after a self-kill

    def test_no_headshot_bit_on_a_revenge(self):
        bots._STATS[bots._stat_key(C)] = {"kills": 5, "deaths": 0, "score": 500}   # C tops B's side
        bots.kill_msgs(A, B, 1)                     # B kills A ...
        self.rewards.clear()
        bots._LAST_PART[B] = 0
        msgs = bots.kill_msgs(B, A, 1)              # ... and A pays it back with a headshot
        self.assertEqual(self.ae_kind(msgs), 0x0A)
        bots._STATS[bots._stat_key(B)]["score"] = 900   # now B tops it: C is no king
        bots._LAST_PART[C] = 0
        msgs = bots.kill_msgs(C, A, 1)              # a headshot double kill keeps the bit
        self.assertEqual(self.ae_kind(msgs), 0x8003)

    def test_the_chains_own_popup_too(self):
        """Nov 22, a player: a Quadra Kill on a player with a 4 streak showed
        only the +150 (reward_trigger.lua lets the shutdown take its place).
        "reward_combo_too": the chain's own popup too (combo_reward_hook)."""
        saved = {k: bots._STATE.get(k) for k in ("combo_reward_too", "combo_reward_hook")}
        self.addCleanup(lambda: bots._STATE.update(saved))
        combos = []
        bots._STATE.update(combo_reward_too=True,
                           combo_reward_hook=lambda killer, kind, weapon: combos.append((killer, kind)))
        bots.kill_msgs(C, A, 1)                         # a kill
        bots._STREAKS[bots._stat_key(B)] = {"streak": 4, "chain": 0, "last": -1e9, "killed_by": None}
        bots._LAST_PART[B] = 0
        msgs = bots.kill_msgs(B, A, 1)                  # a headshot double kill on a 4 streak
        self.assertEqual(self.ae_kind(msgs), 0x0F)      # the shutdown, as the game's script has it
        self.assertEqual(self.rewards[-1], (A, 0x0F, 150))
        self.assertEqual(combos, [(A, 0x8003)])         # and the double kill (a headshot), after it
        bots._STATE["combo_reward_too"] = False
        bots._STREAKS[bots._stat_key(B)] = {"streak": 4, "chain": 0, "last": -1e9, "killed_by": None}
        bots.kill_msgs(B, A, 1)
        self.assertEqual(combos, [(A, 0x8003)])         # off: as before

    def test_no_combo_popup_without_a_chain(self):
        saved = {k: bots._STATE.get(k) for k in ("combo_reward_too", "combo_reward_hook")}
        self.addCleanup(lambda: bots._STATE.update(saved))
        combos = []
        bots._STATE.update(combo_reward_too=True, combo_reward_hook=lambda *a: combos.append(a))
        bots._STREAKS[bots._stat_key(B)] = {"streak": 4, "chain": 0, "last": -1e9, "killed_by": None}
        bots.kill_msgs(B, A, 1)                         # a shutdown, first kill: nothing else
        self.assertEqual(combos, [])

    def test_a_drones_double_kill_keeps_its_50(self):
        bots.kill_msgs(B, A, 9119, via=0x5555)
        bots.kill_msgs(C, A, 9119, via=0x5555)
        self.assertEqual(self.rewards, [(A, 0x0B, 50), (A, 0x03, 50)])


if __name__ == "__main__":
    unittest.main()
