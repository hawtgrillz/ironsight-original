# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 29 (a player; the owner's pick: grenades): bots throw frags (bots._bot_grenade)."""
import math
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import bots  # noqa: E402


class BotGrenades(unittest.TestCase):
    def setUp(self):
        keys = ("bot_grenades", "room_bans", "timers", "audit_log_hook", "npc_grenades", "grenade_mode")
        saved = {k: (k in bots._STATE, bots._STATE.get(k)) for k in keys}
        saved_bots = dict(bots._STATE["bots"])
        saved_players = dict(bots._PLAYERS)

        def restore():
            for k, (had, v) in saved.items():
                if had:
                    bots._STATE[k] = v
                else:
                    bots._STATE.pop(k, None)
            bots._STATE["bots"].clear(); bots._STATE["bots"].update(saved_bots)
            bots._PLAYERS.clear(); bots._PLAYERS.update(saved_players)
        self.addCleanup(restore)
        bots._STATE["bot_grenades"] = True
        bots._STATE["grenade_mode"] = True     # (a mode where players carry frags; set by login_flow per match)
        bots._STATE["room_bans"] = 0
        bots._STATE["timers"] = []
        bots._STATE["audit_log_hook"] = None
        bots._STATE["bots"].clear()
        bots._PLAYERS.clear()
        self.bot = {"pos": [0.0, 0.0, 0.0], "hp": 100, "team": 1}
        bots._STATE["bots"][7001] = self.bot
        bots._PLAYERS[42] = {"pos": [1200.0, 0.0, 0.0], "team": 0}
        import random
        self.saved_rand = random.random
        random.random = lambda: 0.0
        self.addCleanup(setattr, random, "random", self.saved_rand)

    def test_the_throw_lands_at_the_feet(self):
        t = bots._grenade_throw(7001, [0.0, 0.0, 0.0], [1200.0, 0.0, 0.0])
        self.assertEqual(len(t), 64)
        self.assertEqual(struct.unpack_from("<IH", t, 2), (7001, bots.BOT_GRENADE))
        hx, hy, hz = struct.unpack_from("<3f", t, 8)
        ux, uy, uz = struct.unpack_from("<3f", t, 32)
        fuse = struct.unpack_from("<I", t, 60)[0]
        path = bots.grenade_path((hx, hy, hz), (ux, uy, uz), fuse / 1000.0)
        first_bounce = next(p for _t, p in path if p[1] <= hy + 1e-6)
        self.assertLess(abs(first_bounce[0] - 1200.0), 150.0)
        self.assertIsNone(bots._grenade_throw(7001, [0.0, 0.0, 0.0], [2500.0, 0.0, 0.0]))   # out of reach

    def test_a_frag_goes_off_on_its_own_fuse_not_on_landing(self):
        """Dec 16, a player's report: the fuse was the flight + 0.7 s
        (a 12 m throw went off ~1.7 s after it left the hand); now the frag's own 2,700 ms (gun_info durationtime)."""
        self.addCleanup(bots._STATE.pop, "bot_grenade_fuse_ms", None)
        bots._STATE.pop("bot_grenade_fuse_ms", None)
        fuse = lambda d: struct.unpack_from("<I", bots._grenade_throw(7001, [0.0, 0.0, 0.0], [d, 0.0, 0.0]), 60)[0]
        self.assertEqual(fuse(600.0), 2700)
        self.assertEqual(fuse(1200.0), 2700)
        bots._STATE["bot_grenade_fuse_ms"] = 0              # off: as before, shorter
        self.assertLess(fuse(1200.0), 2700)

    def test_throws_once_then_waits(self):
        self.assertTrue(bots._bot_grenade(7001, self.bot, 42, [1200.0, 0.0, 0.0], 1200.0, 100.0, lambda m: None))
        self.assertEqual(len(bots._STATE["timers"]), 1)
        self.assertFalse(bots._bot_grenade(7001, self.bot, 42, [1200.0, 0.0, 0.0], 1200.0, 110.0, lambda m: None))

    def test_not_near_a_teammate_nor_too_close(self):
        bots._PLAYERS[43] = {"pos": [1300.0, 0.0, 0.0], "team": 1}
        self.assertFalse(bots._bot_grenade(7001, self.bot, 42, [1200.0, 0.0, 0.0], 1200.0, 100.0, lambda m: None))
        self.assertFalse(bots._bot_grenade(7001, self.bot, 42, [400.0, 0.0, 0.0], 400.0, 200.0, lambda m: None))

    def test_a_mission_npc_throws_its_own(self):
        bots._STATE["bot_grenades"] = False
        self.bot["throws"] = 220
        self.assertTrue(bots._bot_grenade(7001, self.bot, 42, [1200.0, 0.0, 0.0], 1200.0, 100.0, lambda m: None))
        bots._STATE["npc_grenades"] = False
        self.bot["grenades_thrown"] = 0
        self.bot["grenade_ready"] = 0.0
        self.assertFalse(bots._bot_grenade(7001, self.bot, 42, [1200.0, 0.0, 0.0], 1200.0, 500.0, lambda m: None))

    def test_off_by_default(self):
        bots._STATE["bot_grenades"] = False
        self.assertFalse(bots._bot_grenade(7001, self.bot, 42, [1200.0, 0.0, 0.0], 1200.0, 100.0, lambda m: None))


if __name__ == "__main__":
    unittest.main()
