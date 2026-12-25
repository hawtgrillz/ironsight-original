# SPDX-License-Identifier: AGPL-3.0-only
"""Objectives per bot and per team (Nov 9, a player's notes):
Search and Destroy's bomb carrier heads for its site, the defenders hold a
site until the plant instead of hunting the players across the map, and
Secure Point's bots go to the next zone before it opens."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402
try:  # the round thread off while this module drives the modes by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

snd = login_flow.snd
scp = login_flow.scp
bots = login_flow.bots


class P:
    def __init__(self, entity):
        self.entity = entity


class ObjectiveFor(unittest.TestCase):
    def tearDown(self):
        bots._STATE["objectives"] = {}
        bots._STATE["objective"] = None

    def test_focus_then_team_then_shared(self):
        bots._STATE["objective"] = [1, 2, 3]
        bots._STATE["objectives"] = {1: {"pos": [4, 5, 6], "bias": 0.7, "radius": 1200.0}}
        self.assertEqual(bots._objective_for({"team": 0}), ([1, 2, 3], bots.OBJECTIVE_BIAS, bots.OBJECTIVE_RADIUS))
        self.assertEqual(bots._objective_for({"team": 1}), ([4, 5, 6], 0.7, 1200.0))
        self.assertEqual(bots._objective_for({"team": 1, "focus": [7, 8, 9]}), ([7, 8, 9], 1.0, bots.OBJECTIVE_RADIUS))
        bots._STATE["objective"] = None
        self.assertEqual(bots._objective_for({"team": 0}), (None, 0.0, 0.0))


class SndRoles(unittest.TestCase):
    SITES = {"a": [1000.0, 400.0, 2000.0], "b": [-3000.0, 400.0, 0.0]}

    def setUp(self):
        bots._STATE["bots"] = {0x2001: {"hp": 100, "team": 0, "block": None, "id": struct.pack("<I", 0x7701),
                                        "pos": [0, 400, 0], "path": [5]},
                               0x2002: {"hp": 100, "team": 1, "block": None, "id": struct.pack("<I", 0x7702),
                                        "pos": [500, 400, 500], "path": [5]}}
        bots._PLAYERS.clear()
        bots._PLAYERS[0x401] = {"hp": 100, "team": 1, "dead": False}
        bots._STATE["live_at"] = 0.0
        bots._STATE["snd_roles"] = True
        self.players = [P(0x401)]
        self.sent = []
        self.patch = mock.patch.dict(snd.SND_MAPS, {"1017": dict(snd.SND_MAPS.get("1017", {}), sites=self.SITES)})
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        snd.clear_roles()
        bots._STATE["objective"] = None

    def tick(self, now):
        return snd.tick(self.players, lambda e, pos=None: [b"\x8d" + struct.pack("<BI", 0, e)], self.sent.extend, now)

    def test_the_carrier_goes_to_its_site_and_the_defender_holds_one(self):
        snd.start_match(self.players, now=0.0)          # the player defends: the bot carries
        self.assertEqual(snd.S["carrier"], 0x2001)
        self.tick(1.0)
        carrier, defender = bots._STATE["bots"][0x2001], bots._STATE["bots"][0x2002]
        self.assertEqual(carrier["focus"], self.SITES[snd.S["bot_site"]])
        self.assertEqual(carrier["path"], [])            # re-routed at once
        self.assertIsNone(defender.get("focus"))
        guard = bots._STATE["objectives"][1]
        self.assertEqual(guard["pos"], self.SITES[snd.S["guard_site"]])
        self.assertEqual(bots._objective_for(defender)[0], guard["pos"])
        self.assertEqual(bots._objective_for(carrier), (carrier["focus"], 1.0, bots.OBJECTIVE_RADIUS))

    def test_a_bot_on_its_way_to_a_knocked_teammate_is_left_alone(self):
        """(Search and Destroy Hardcore) the roles took its errand and its route again at every tick."""
        snd.start_match(self.players, now=0.0)
        carrier, defender = bots._STATE["bots"][0x2001], bots._STATE["bots"][0x2002]
        for b in (carrier, defender):
            b.update(rescue=0x401, focus=[9.0, 9.0, 9.0], path=[7, 8])
        self.tick(1.0)
        self.assertEqual((defender["focus"], defender["path"], defender["rescue"]), ([9.0, 9.0, 9.0], [7, 8], 0x401))
        self.assertEqual(carrier["focus"], self.SITES[snd.S["bot_site"]])      # the bomb first
        self.assertNotIn("rescue", carrier)

    def test_a_player_carrying_leaves_the_defenders_holding(self):
        bots._PLAYERS[0x401]["team"] = 0                 # the player attacks and carries
        snd.start_match(self.players, now=0.0)          # (the bomb on the ground since Nov 15: the player takes it)
        if snd.S["carrier"] is None:
            snd.on_pickup(0x401, b"\xb3" + struct.pack("<I", snd.S["bomb_obj"]))
        self.assertEqual(snd.S["carrier"], 0x401)
        self.tick(1.0)
        self.assertIsNone(bots._STATE["bots"][0x2001].get("focus"))
        self.assertIn(1, bots._STATE["objectives"])
        # planted: everyone's objective is the bomb again
        snd.S["planted_at"] = 2.0
        snd.S["bomb_pos"] = list(self.SITES["a"])
        snd.S["planted_body"] = b"\x00" * 40
        self.tick(3.0)
        self.assertEqual(bots._STATE["objectives"], {})
        self.assertEqual(bots._objective_for(bots._STATE["bots"][0x2002])[0], self.SITES["a"])

    def test_the_round_end_clears_them(self):
        snd.start_match(self.players, now=0.0)
        self.tick(1.0)
        snd._end_round(1, 1, 5.0)
        self.assertEqual(bots._STATE["objectives"], {})
        self.assertNotIn("focus", bots._STATE["bots"][0x2001])

    def test_the_setting_goes_back(self):
        bots._STATE["snd_roles"] = False
        snd.start_match(self.players, now=0.0)
        self.tick(1.0)
        self.assertIsNone(bots._STATE["bots"][0x2001].get("focus"))
        self.assertEqual(bots._STATE["objectives"], {})


class ScpNextZone(unittest.TestCase):
    def tearDown(self):
        bots._STATE["objective"] = None
        bots._STATE["next_zone_early"] = True

    def test_bots_head_for_the_zone_before_it_opens(self):
        bots._STATE["next_zone_early"] = True
        scp.start_match(1006, now=0.0)
        site = scp.S["next_site"]
        self.assertIsNotNone(site)
        self.assertEqual(bots._STATE["objective"], scp.zone_centre(site))

    def test_the_setting_goes_back(self):
        bots._STATE["next_zone_early"] = False
        scp.start_match(1006, now=0.0)
        self.assertIsNone(bots._STATE["objective"])


if __name__ == "__main__":
    unittest.main()
