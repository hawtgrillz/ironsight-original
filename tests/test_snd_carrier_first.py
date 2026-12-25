# SPDX-License-Identifier: AGPL-3.0-only
"""The bomb carrier plants first (Dec 17). With match_settings "snd_carrier_plants_first" an enemy farther than
bots.CARRIER_NEAR_CM doesn't stop the carrier on its way to the site, doesn't keep it from starting the plant and
doesn't break a plant under way; a near one does all three, as before. Off = as before."""
import struct
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402
try:  # the round thread off while this module drives SND by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

snd, bots = login_flow.snd, login_flow.bots
SPOT = [1000, 400, 2000]


class P:
    def __init__(self, entity):
        self.entity = entity


class CarrierFirst(unittest.TestCase):
    def setUp(self):
        for k in ("snd_carrier_first", "act_break_on_enemy", "snd_roles", "bots", "live_at"):
            self.addCleanup(bots._STATE.__setitem__, k, bots._STATE.get(k))
        saved_players = dict(bots._PLAYERS)
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(saved_players)))
        self.addCleanup(snd.reset)
        p = mock.patch.object(snd, "_bomb_on_ground", lambda: False)
        p.start()
        self.addCleanup(p.stop)
        bots._STATE["act_break_on_enemy"] = True
        bots._STATE["snd_roles"] = True
        bots._STATE["snd_carrier_first"] = True
        bots._STATE["bots"] = {0x2001: {"hp": 100, "team": 0, "block": None, "id": struct.pack("<I", 0x7701),
                                        "pos": [0, 400, 0]}}
        bots._PLAYERS.clear()
        bots._PLAYERS[0x401] = {"hp": 100, "team": 1, "dead": False, "pos": [0, 400, 3000], "t": time.monotonic()}
        bots._STATE["live_at"] = 0.0
        snd.start_match([P(0x401)], now=0.0)
        snd.S.update(phase="live", t0=0.0, carrier=0x2001, bot_site="a")
        p = mock.patch.object(snd, "_sites", lambda: {"a": list(SPOT)})
        p.start()
        self.addCleanup(p.stop)
        self.bot = bots._STATE["bots"][0x2001]

    def test_the_carrier_is_marked(self):
        snd._roles()
        self.assertTrue(self.bot.get("carrier_run"))
        self.assertEqual(self.bot["focus"], SPOT)
        bots._STATE["snd_carrier_first"] = False
        snd._roles()
        self.assertNotIn("carrier_run", self.bot)

    def test_far_or_near(self):
        self.bot["carrier_run"] = True
        self.assertTrue(bots.carrier_keeps_going(self.bot, [0, 400, bots.CARRIER_NEAR_CM + 50]))
        self.assertFalse(bots.carrier_keeps_going(self.bot, [0, 400, bots.CARRIER_NEAR_CM - 50]))
        bots._STATE["snd_carrier_first"] = False
        self.assertFalse(bots.carrier_keeps_going(self.bot, [0, 400, 5000]))
        bots._STATE["snd_carrier_first"] = True
        self.bot.pop("carrier_run")
        self.assertFalse(bots.carrier_keeps_going(self.bot, [0, 400, 5000]))       # any other bot: as before

    def at_site_seeing(self, enemy_dist):
        snd._roles()
        self.bot["pos"] = [SPOT[0] + 100, SPOT[1], SPOT[2]]
        self.bot["target"] = 0x401
        self.bot["last_seen"] = ([SPOT[0] + 100, SPOT[1], SPOT[2] + enemy_dist], 1.0)
        return snd._bot_plant(10.0)

    def test_plants_with_a_far_enemy_in_sight(self):
        out = self.at_site_seeing(2500)
        self.assertIn(b"start_install_dem_a", b"".join(out))
        self.assertIsNotNone(snd.S.get("bot_plant"))

    def test_fights_a_near_one_first(self):
        self.assertEqual(self.at_site_seeing(500), [])
        self.assertIsNone(snd.S.get("bot_plant"))

    def test_off_a_far_enemy_still_stops_it(self):
        bots._STATE["snd_carrier_first"] = False
        self.assertEqual(self.at_site_seeing(2500), [])


from tests.test_bot_ai import BotCase, make_bot  # noqa: E402


class OnTheWay(BotCase):
    """combat_tick: a far enemy, the carrier keeps its route (firing on the move); a near one, it stops to fight."""

    def setUp(self):
        super().setUp()
        for k in ("snd_carrier_first", "kill_hook", "sight3d"):
            self.addCleanup(bots._STATE.__setitem__, k, bots._STATE.get(k))
        timers = list(bots._STATE.get("timers") or [])
        self.addCleanup(lambda: bots._STATE["timers"].__setitem__(slice(None), timers))
        bots._STATE["kill_hook"] = None
        bots._STATE["sight3d"] = None
        bots._STATE["snd_carrier_first"] = True

    def fight(self, enemy_dist, carrier=True):
        b = make_bot(0x2007, 0, (0, 0, 0), yaw=0)
        b["carrier_run"] = carrier
        b["path"] = [[0, 0, -500], [0, 0, -1000]]           # its route to the site
        bots._STATE["bots"] = {0x2007: b}
        bots._PLAYERS.clear()
        bots._PLAYERS[0x4ED] = {"pos": [0, 0, enemy_dist], "team": 1, "t": time.monotonic(), "hp": 100.0}
        with mock.patch.object(bots, "_take_cover", lambda bot, now: False):
            bots.combat_tick(lambda m: None, lambda m: None, lambda e: [])
        return b

    def test_far_enemy_route_kept(self):
        b = self.fight(1500)
        self.assertEqual(b.get("target"), 0x4ED)
        self.assertTrue(b["push"])
        self.assertEqual(b["path"], [[0, 0, -500], [0, 0, -1000]])

    def test_near_enemy_stops_it(self):
        b = self.fight(600)
        self.assertEqual(b.get("target"), 0x4ED)
        self.assertNotEqual(b["path"], [[0, 0, -500], [0, 0, -1000]])

    def test_not_the_carrier_stops_as_before(self):
        b = self.fight(1500, carrier=False)
        self.assertNotEqual(b["path"], [[0, 0, -500], [0, 0, -1000]])


if __name__ == "__main__":
    unittest.main()
