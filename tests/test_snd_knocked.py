# SPDX-License-Identifier: AGPL-3.0-only
# (named after test_snd: importing test_snd changes module state that test_bot_knife needs untouched, so this file sorts after it)
"""A knocked-down bot does nothing with the bomb (Search and Destroy Hardcore's knock-down; snd._can_act, match
setting "snd_knocked_no_actions"): no plant (one under way is let go), no defuse (one under way is let go), no pickup."""
from pathlib import Path
import struct
import sys
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest  # noqa: E402
import test_snd as T  # noqa: E402
from test_snd import CHECK_START, CHECK_FINISH, names, snd, bots, login_flow  # noqa: E402
try:
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

KNOCKED = {"t": 0.0, "by": 0x401, "weapon": 1, "revive": {}, "sent": 0.0}


class KnockedBots(unittest.TestCase):
    def setUp(self):
        # its harness, not its tests; bots' state put back after, so later files (test_bot_knife) start clean
        import copy
        saved = copy.copy(bots._STATE)
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(saved)))
        self.addCleanup(snd.reset)
        T.SndRounds.setUp(self)
    tick = T.SndRounds.tick

    def settings(self, **kw):
        real = login_flow.match_settings
        return mock.patch.object(login_flow, "match_settings", lambda: dict(real(), **kw))

    def plant_setup(self):
        bots._PLAYERS[0x401]["team"] = 1
        bots._STATE["bots"][0x2001].update(id=struct.pack("<I", 0x7701), pos=[0, 400, 0])
        self.sites = {"a": [1000, 400, 2000], "b": [-3000, 400, 0]}
        p = mock.patch.dict(snd.SND_MAPS, {"1017": dict(snd.SND_MAPS.get("1017", {}), sites=self.sites)})
        p.start()
        self.addCleanup(p.stop)
        snd.start_match(self.players, now=0.0)
        self.assertEqual(snd.S["carrier"], 0x2001)
        return self.sites[snd.S["bot_site"]], snd.S["bot_site"]

    def test_a_knocked_carrier_doesnt_plant(self):
        spot, site = self.plant_setup()
        b = bots._STATE["bots"][0x2001]
        b["pos"] = [spot[0] + 100, spot[1], spot[2]]
        b["knocked"] = dict(KNOCKED)
        self.assertNotIn("start_install_dem_" + site, names(self.tick(10.0)))
        self.assertEqual(snd.S["carrier"], 0x2001)                     # it keeps the bomb
        b["knocked"] = None                                            # revived
        self.assertIn("start_install_dem_" + site, names(self.tick(11.0)))

    def test_knocked_while_planting_lets_go(self):
        spot, site = self.plant_setup()
        b = bots._STATE["bots"][0x2001]
        b["pos"] = [spot[0] + 100, spot[1], spot[2]]
        self.assertIn("start_install_dem_" + site, names(self.tick(10.0)))
        b["knocked"] = dict(KNOCKED)
        r = self.tick(12.0)
        self.assertTrue([n for n in names(r) if n.startswith("cancel_install_dem_" + site)], names(r))
        self.assertNotIn("install_dem_" + site, names(self.tick(16.0)))
        self.assertIsNone(snd.S["planted_at"])

    def test_setting_off_as_before(self):
        spot, site = self.plant_setup()
        b = bots._STATE["bots"][0x2001]
        b["pos"] = [spot[0] + 100, spot[1], spot[2]]
        b["knocked"] = dict(KNOCKED)
        with self.settings(snd_knocked_no_actions=False):
            self.assertIn("start_install_dem_" + site, names(self.tick(10.0)))

    def defuse_setup(self):
        bots._PIDS[0x401] = 0x065B14
        self.addCleanup(bots._PIDS.pop, 0x401, None)
        bots._PLAYERS[0x401]["pos"] = [1000, 400, 2000]
        bots._STATE["bots"][0x2002].update(id=struct.pack("<I", 0x7702), pos=[1000, 400, 2100])
        snd.start_match(self.players, now=0.0)
        snd.on_trigger(CHECK_START, now=10.0)
        snd.on_trigger(CHECK_FINISH, now=15.0)

    def test_a_knocked_defender_doesnt_defuse(self):
        self.defuse_setup()
        bots._STATE["bots"][0x2002]["knocked"] = dict(KNOCKED)
        self.assertEqual(names(self.tick(16.0)), [])
        self.assertIsNone(snd.S["bot_defuser"])

    def test_knocked_while_defusing_lets_go(self):
        self.defuse_setup()
        self.assertEqual(names(self.tick(16.0)), ["start_defuse_bomb_a"])
        bots._STATE["bots"][0x2002]["knocked"] = dict(KNOCKED)
        self.assertEqual(names(self.tick(18.0)), ["cancel_defuse_bomb_a"])
        self.assertNotIn("defuse_bomb_a", names(self.tick(24.0)))

    def test_a_knocked_bot_doesnt_pick_up_the_dropped_bomb(self):
        self.plant_setup()
        c = 0x2001
        bots._STATE["bots"][c]["pos"] = [10, 400, 10]
        bots._STATE["bots"][c]["hp"] = 0
        bots._STATE["bots"][0x2003] = {"hp": 100, "team": 0, "block": None, "id": struct.pack("<I", 0x7703),
                                       "pos": [60, 400, 60], "knocked": dict(KNOCKED)}
        snd.on_death(c, 0x401)
        self.tick(1.5)
        self.assertIsNone(snd.S["carrier"])
        bots._STATE["bots"][0x2003]["knocked"] = None
        self.tick(2.0)
        self.assertEqual(snd.S["carrier"], 0x2003)

