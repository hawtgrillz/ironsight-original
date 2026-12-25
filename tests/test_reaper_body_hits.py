# SPDX-License-Identifier: AGPL-3.0-only
"""A piloted Metal Reaper takes damage (Oct 27). While a player drives it, the other games hit
it as a character: HitInfo 90 for bullets, Melee 91 for knives, target the
Reaper's object (Oct 27-28), never C 97. The official server answered
them with S 97 <reaper> ... <HP left> <shooter> <gun>, as for any drone."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, drones, login_flow, matchstate  # noqa: E402
from tests import test_drones  # noqa: E402  (its MetalReaper, not its tests, here)

OWNER, ENEMY, MATE = 0x7D2, 0x7E2, 0x7E3

# Oct 28 (gun 34 on Reaper 24498): its three
# vectors and the bytes after them, as sent
HIT90_BODY = bytes.fromhex(
    "71451ec50b341144685330c5" "0fc01f3e7dbb14bcd9da7c3f" "c5c0843d0ea4d53e5c0e68bf"
    "1a01" "4d388244" "00" "000c24d138d170" "99a5fd03" "00ed320000")
# Oct 27 (Karambit 197 on Reaper 23788): Melee 91 after
# target and attacker
MELEE91_BODY = bytes.fromhex(
    "c6a338c249851d432cc69b44" "41f3823e42f6833e20876ebf" "e0fe983ce47f7dbff07b0dbe"
    "1a06" "752ed142" "00" "000c24d138d170" "01" "c500" "95e0cc03" "692f0000")


class FakeSession:
    def __init__(self, launch_id):
        self.launch_id = launch_id
        self.pushed = []
        self.push = self.pushed.append


def hit90(target, attacker, gun=34):
    return b"\x90" + struct.pack("<IIH", target, attacker, gun) + HIT90_BODY


def melee91(target, attacker):
    return b"\x91" + struct.pack("<II", target, attacker) + MELEE91_BODY


class PilotedReaper(unittest.TestCase):
    def setUp(self):
        # MetalReaper's call of a Reaper from 40.rep (its own tests stay there)
        reaper = test_drones.MetalReaper("test_the_walker_comes_when_the_carrier_drops_it")
        reaper.setUp()
        self.addCleanup(reaper.tearDown)
        saved = dict(matchstate.MATCH.players)
        matchstate.MATCH.players.clear()
        self.addCleanup(lambda: (matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved)))
        self.sessions = {}
        for ent, team, acct in ((OWNER, 0, 61), (ENEMY, 1, 62), (MATE, 0, 63)):
            s = FakeSession(bytes([acct]) * 16)
            p = matchstate.Player(s.launch_id, acct, f"p{acct}", ent, acct, s)
            p.team = team
            matchstate.MATCH.players[s.launch_id] = p
            self.sessions[ent] = s
        saved_ffa = bots._STATE.get("ffa")
        bots._STATE["ffa"] = False
        self.addCleanup(bots._STATE.__setitem__, "ffa", saved_ffa)
        self.sent = []
        saved_bc = login_flow._broadcast
        login_flow._broadcast = lambda msgs, *a, **k: self.sent.extend(msgs or [])
        self.addCleanup(setattr, login_flow, "_broadcast", saved_bc)
        self.mech = reaper.called(now=5007.0)
        drones.activated(OWNER, b"\xd1" + struct.pack("<I", self.mech) + bytes(50))
        self.assertEqual(drones.switch_control(OWNER, b"\x9e" + struct.pack("<I", self.mech), now=5008.0),
                         [b"\x9e" + struct.pack("<II", OWNER, self.mech)])

    def s97(self):
        out = [m for m in self.sent if m[:1] == b"\x97"]
        self.assertTrue(out, self.sent)
        obj, = struct.unpack_from("<I", out[-1], 1)
        hp, shooter, gun, flags = struct.unpack_from("<fIHI", out[-1], 29)
        return obj, hp, shooter, gun, flags

    def test_a_bullet(self):
        self.assertTrue(login_flow.drone_body_hit(self.sessions[ENEMY], hit90(self.mech, ENEMY)))
        obj, hp, shooter, gun, flags = self.s97()
        dist = struct.unpack_from("<f", HIT90_BODY, 38)[0]
        want = 1800.0 - login_flow._drone_hit_damage(34, dist)
        self.assertEqual((obj, shooter, gun, flags), (self.mech, ENEMY, 34, 0))
        self.assertAlmostEqual(hp, want, places=3)
        self.assertLess(hp, 1800.0)
        # where it hit and the direction, from the hit
        self.assertEqual(self.sent[-1][5:29], HIT90_BODY[:24])

    def test_a_knife_takes_500(self):
        hit = bots.melee_as_hit(melee91(self.mech, ENEMY))
        self.assertTrue(login_flow.drone_body_hit(self.sessions[ENEMY], hit))
        self.assertEqual(self.s97()[:4], (self.mech, 1300.0, ENEMY, 197))

    def test_through_the_udp_messages(self):
        """The same with the inner messages as they come (udp_handler's 90 / 91)."""
        hit = bots.melee_as_hit(melee91(self.mech, ENEMY))
        login_flow.drone_body_hit(self.sessions[ENEMY], hit) or self.fail("not handled")
        login_flow.drone_body_hit(self.sessions[ENEMY], bots.melee_as_hit(melee91(self.mech, ENEMY)))
        login_flow.drone_body_hit(self.sessions[ENEMY], bots.melee_as_hit(melee91(self.mech, ENEMY)))
        self.assertEqual(self.s97()[1], 300.0)
        self.sent.clear()
        login_flow.drone_body_hit(self.sessions[ENEMY], bots.melee_as_hit(melee91(self.mech, ENEMY)))
        obj, hp, *_ = self.s97()
        self.assertEqual(hp, 0.0)
        # down: the driver is back in their body
        self.assertIn(b"\x9e" + struct.pack("<II", self.mech, OWNER), self.sent)
        self.assertTrue(drones.is_destroyed(self.mech))
        # hits on the wreck: handled, nothing more
        self.sent.clear()
        self.assertTrue(login_flow.drone_body_hit(self.sessions[ENEMY], hit90(self.mech, ENEMY)))
        self.assertEqual([m for m in self.sent if m[:1] == b"\x97"], [])

    def test_no_friendly_fire(self):
        self.assertTrue(login_flow.drone_body_hit(self.sessions[MATE], hit90(self.mech, MATE)))
        self.assertEqual([m for m in self.sent if m[:1] == b"\x97"], [])
        self.assertEqual(drones._OBJ[self.mech]["hp"], 1800.0)

    def test_only_for_the_sender(self):
        # a hit naming someone else as the shooter counts for nothing
        login_flow.drone_body_hit(self.sessions[ENEMY], hit90(self.mech, MATE))
        self.assertEqual(drones._OBJ[self.mech]["hp"], 1800.0)

    def test_players_and_bots_are_not_drones(self):
        self.assertFalse(login_flow.drone_body_hit(self.sessions[ENEMY], hit90(OWNER, ENEMY)))
        self.assertFalse(login_flow.drone_body_hit(self.sessions[ENEMY], hit90(0x12345, ENEMY)))
        # an entity id that is also a drone's object: the character wins
        drones._OBJ[MATE] = dict(drones._OBJ[self.mech])
        self.assertFalse(login_flow.drone_body_hit(self.sessions[ENEMY], hit90(MATE, ENEMY)))

    def test_the_mechs_own_gun_on_another_mech(self):
        """Reaper on Reaper: 90 <their mech> <my mech> 9101 from my game."""
        theirs = 0x5151
        drones._OBJ[theirs] = {"owner": ENEMY, "slot": 2, "drone": 14, "called": True, "hp": 1800.0}
        self.assertTrue(login_flow.drone_body_hit(self.sessions[OWNER], hit90(theirs, self.mech, gun=9101)))
        obj, hp, shooter, gun, _f = self.s97()
        self.assertEqual((obj, shooter, gun), (theirs, OWNER, 9101))
        self.assertLess(hp, 1800.0)


if __name__ == "__main__":
    unittest.main()
