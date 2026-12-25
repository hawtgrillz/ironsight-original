# SPDX-License-Identifier: AGPL-3.0-only
"""Titan's rocket blast burns whoever stands in the launch pit, as on the
official server: 5 HP every ~120 ms for ~2.7 s, a self-kill on death."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import hazards as hz  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import matchstate  # noqa: E402

bots = lf.bots
TITAN = 1001
PIT = (-925, -67, -410)
OUT = (2000, -67, 2000)
BLAST = b"\x98" + bytes([len(b"main_death_on")]) + b"main_death_on" + bytes(42)


class Module(unittest.TestCase):
    def setUp(self):
        hz.reset(TITAN)

    def test_blast_window_and_rate(self):
        self.assertFalse(hz.due(TITAN, 100.0))
        hz.on_sent(TITAN, [b"\x98\x04abcd" + bytes(42), BLAST], 100.0)
        ticks = [t / 100 for t in range(10000, 10400) if hz.due(TITAN, t / 100)]
        self.assertEqual(ticks[0], 100.0)
        self.assertAlmostEqual(len(ticks), 2.7 / 0.12, delta=1.5)
        self.assertGreater(ticks[-1], 102.5)        # officially the last ticks came 2.52 to 2.67 s in
        self.assertLess(ticks[-1], 102.7)

    def test_the_dust_after_the_burn_is_safe(self):
        # Nov 11, a player: dropped into the pit ~4.5 s after the launch,
        # in the dust, unhurt; officially nobody in the pit after ~2.7 s was
        hz.on_sent(TITAN, [BLAST], 100.0)
        self.assertTrue(hz.due(TITAN, 100.0))
        self.assertFalse(hz.due(TITAN, 104.5))
        self.assertFalse(hz.due(TITAN, 109.9))

    def test_no_double_tick_after_a_gap(self):
        hz.on_sent(TITAN, [BLAST], 100.0)
        self.assertTrue(hz.due(TITAN, 100.0))
        self.assertTrue(hz.due(TITAN, 100.5))          # a gap: one tick
        self.assertFalse(hz.due(TITAN, 100.5005))      # not a second one straight after

    def test_other_maps(self):
        hz.on_sent(1015, [BLAST], 100.0)
        self.assertFalse(hz.due(1015, 100.0))
        self.assertFalse(hz.inside(1015, PIT))

    def test_pit_shape(self):
        self.assertTrue(hz.inside(TITAN, PIT))
        self.assertTrue(hz.inside(TITAN, (-925 + 550, -67, -410)))
        self.assertFalse(hz.inside(TITAN, (-925 + 650, -67, -410)))
        self.assertFalse(hz.inside(TITAN, (-925, 300, -410)))       # above, on the walkway

    def test_official_bytes(self):
        self.assertEqual(hz.attack(0x5BA, 95.0), bytes.fromhex(
            "bfba050000020000be42ba050000ffff0000000008" + "00" * 41))
        self.assertEqual(hz.event(TITAN, 0x506DA), bytes.fromhex(
            "9806646561746831da060500000000db3101c46006000000" + "00" * 21 + "0100000000"))


STATION = 1024
TRAIN1 = b"\x98" + bytes([len(b"run_ani_train_anima1")]) + b"run_ani_train_anima1" + bytes(42)
TRAIN2 = b"\x98" + bytes([len(b"run_ani_train_ani2ma2")]) + b"run_ani_train_ani2ma2" + bytes(42)


class Trains(unittest.TestCase):
    """Oct 23 (a player): Station's trains ran but did not kill."""

    def setUp(self):
        hz.reset(STATION)

    def test_the_front_reaches_you_when_it_did_officially(self):
        hz.on_sent(STATION, [TRAIN1, TRAIN2], 100.0)
        track1 = (244, -93, 980)          # 39.rep: died 6.17 s after the start
        self.assertFalse(hz.inside(STATION, track1, 0, 105.8))
        self.assertTrue(hz.inside(STATION, track1, 0, 106.2))
        track2 = (-368, -96, 2720)        # 01.rep: died 3.95 s after the start
        self.assertFalse(hz.inside(STATION, track2, 1, 103.6))
        self.assertTrue(hz.inside(STATION, track2, 1, 104.0))
        self.assertFalse(hz.inside(STATION, track2, 0, 104.0))    # the other train

    def test_only_the_front_kills(self):
        # Oct 23 (the owner): the roof and the sides killed too. Officially players
        # rode the roof (y 351) unhurt; deaths were all at the front.
        hz.on_sent(STATION, [TRAIN1], 100.0)
        dt = 8.0
        front = -13000 + 1715 * dt + 3498
        self.assertTrue(hz.inside(STATION, (437, -93, front - 100), 0, 100 + dt))
        self.assertTrue(hz.inside(STATION, (437, -93, front + 150), 0, 100 + dt))   # pushed ahead of it
        self.assertTrue(hz.inside(STATION, (437, -93, front + 420), 0, 100 + dt))   # rammed head-on (Oct 30)
        self.assertFalse(hz.inside(STATION, (437, -93, front + 900), 0, 100 + dt))  # still well ahead
        self.assertFalse(hz.inside(STATION, (437, 351, front - 100), 0, 100 + dt))  # on the roof
        self.assertFalse(hz.inside(STATION, (437, 351, front - 3000), 0, 100 + dt))
        self.assertFalse(hz.inside(STATION, (437, -93, front - 1500), 0, 100 + dt))  # beside its middle
        self.assertFalse(hz.inside(STATION, (437 + 230, -93, front - 100), 0, 100 + dt))

    def test_official_deaths_on_their_tick(self):
        # 01.rep: fell onto track 1 in front of the train, died at 7.29 s
        # (y 228, 2 m behind the front, at 7.18 s); 33.rep: died at 5.36 s
        hz.on_sent(STATION, [TRAIN1, TRAIN2], 100.0)
        self.assertTrue(hz.inside(STATION, (511, 228, 2614), 0, 107.18))
        self.assertTrue(hz.inside(STATION, (-423, 27, 323), 1, 105.36))
        self.assertFalse(hz.inside(STATION, (-423, 27, 323), 1, 104.9))

    def test_platform_is_safe_and_it_ends(self):
        hz.on_sent(STATION, [TRAIN1], 100.0)
        self.assertFalse(hz.inside(STATION, (437 + 260, -93, 0), 0, 107.5))
        self.assertTrue(hz.due(STATION, 107.5))
        self.assertEqual(hz.due(STATION, 117.3), [])
        self.assertFalse(hz.inside(STATION, (437, -93, 0), 0, 117.3))

    def test_a_running_train_blocks_the_bots_eyes(self):
        """Oct 27 report: a bot shot a player through the moving train."""
        from sightline_dev import bots

        class Clear:
            def clear(self, a, b, *skips):
                return True
        saved = (bots._STATE.get("sight3d"), bots._STATE.get("movers_hook"))
        self.addCleanup(lambda: bots._STATE.update(sight3d=saved[0], movers_hook=saved[1]))
        bots._STATE["sight3d"] = Clear()
        hz.on_sent(STATION, [TRAIN1], 100.0)
        now = 108.0                                   # the front at -13000 + 1715 * 8 + 3498
        bots._STATE["movers_hook"] = lambda: hz.blockers(STATION, now)
        a, b = (437 - 800, -93, -1000), (437 + 800, -93, -1000)       # across track 1, beside the train
        self.assertFalse(bots.line_of_sight(a, b))
        self.assertTrue(bots.line_of_sight((437 - 800, -93, -9000), (437 + 800, -93, -9000)))  # behind it
        self.assertTrue(bots.line_of_sight((-266 - 600, -93, -1000), (-266 + 400, -93, -1000)))  # track 2: none
        self.assertTrue(bots.line_of_sight((437 - 800, 500, -1000), (437 + 800, 500, -1000)))  # over the roof
        now = 120.0                                   # it has gone
        self.assertTrue(bots.line_of_sight(a, b))

    def test_one_tick_kills(self):
        self.assertGreaterEqual(hz.damage(STATION, 0), 100)
        self.assertTrue(hz.event(STATION, 0x506DA, 1).startswith(b"\x98\x06death2"))


class Tick(unittest.TestCase):
    def setUp(self):
        self.saved = (lf._broadcast, dict(bots._STATE["bots"]), dict(bots._STATE.get("score", {})))
        self.sent = []
        lf._broadcast = self.sent.extend
        hz.reset(TITAN)
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()
        bots._STATE["bots"].clear()
        bots._STATE["score"] = {0: 0, 1: 0}
        bots._STATE["finished"] = False
        self.p = matchstate.Player(b"P" * 16, 1, "p", 0x4B1, 0)
        matchstate.MATCH.players[self.p.launch_id] = self.p
        bots._PLAYERS[0x4B1] = {"hp": 100.0, "team": 1, "dead": False, "pos": list(PIT), "t": 0.0}
        bots._STATE["bots"][0x2A01] = {"hp": 100.0, "team": 0, "pos": [PIT[0] + 100, PIT[1], PIT[2]],
                                       "id": 0x5C0A9, "record": b""}
        bots._STATE["bots"][0x2A02] = {"hp": 100.0, "team": 0, "pos": list(OUT), "id": 0x5C0AA, "record": b""}

    def tearDown(self):
        lf._broadcast = self.saved[0]
        bots._STATE["bots"].clear()
        bots._STATE["bots"].update(self.saved[1])
        bots._STATE["score"] = self.saved[2]
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()

    def run_blast(self, t0=100.0):
        hz.on_sent(TITAN, [BLAST], t0)
        n = 0
        for k in range(0, 300):
            now = t0 + k / 100
            bots._PLAYERS.get(0x4B1, {})["t"] = now
            if lf._hazard_tick(TITAN, now):
                n += 1
        return n

    def test_burns_who_is_in_the_pit(self):
        hz.on_sent(TITAN, [BLAST], 100.0)
        bots._PLAYERS[0x4B1]["t"] = 100.0
        out = lf._hazard_tick(TITAN, 100.0)
        targets = [struct.unpack_from("<I", m, 1)[0] for m in out if m[0] == 0xBF]
        self.assertIn(0x4B1, targets)
        self.assertIn(0x2A01, targets)
        self.assertNotIn(0x2A02, targets)
        self.assertEqual(bots._PLAYERS[0x4B1]["hp"], 95.0)
        self.assertEqual(bots._STATE["bots"][0x2A01]["hp"], 95.0)
        self.assertEqual(sum(1 for m in out if m[:8] == b"\x98\x06death1"), 2)

    def test_a_burn_tick_is_the_attack_and_the_event_only(self):
        """Nov 9 (a player: no burn sound, no slowdown): official burn
        ticks (46 of 46) were bf + 98 death1, never a ChangeHP b9."""
        hz.on_sent(TITAN, [BLAST], 100.0)
        bots._PLAYERS[0x4B1]["t"] = 100.0
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: {}
        out = lf._hazard_tick(TITAN, 100.0)
        mine = [m for m in out if len(m) >= 5 and struct.unpack_from("<I", m, 1)[0] == 0x4B1]
        self.assertEqual([m[0] for m in mine], [0xBF])
        self.assertFalse(any(m[0] == 0xB9 for m in out))
        lf.match_settings = lambda: {"hazard_change_hp": True}
        out = lf._hazard_tick(TITAN, 100.2)
        self.assertTrue(any(m[0] == 0xB9 and struct.unpack_from("<I", m, 1)[0] == 0x4B1 for m in out))

    def test_a_full_blast_kills_without_a_point(self):
        self.run_blast()
        self.assertTrue(bots._PLAYERS[0x4B1].get("dead") or bots._PLAYERS[0x4B1]["hp"] <= 5)
        kills = [m for m in self.sent if m[0] == 0xAE]
        for k in kills:
            # official Titan blast deaths (16 of 16): from nobody, no team
            # point, the explosion flag, kind 1, the killer's count left alone
            killer, victim, weapon, point, flags, kind, killer2 = struct.unpack_from("<IIHHIHI", k, 2)
            self.assertEqual((killer, killer2, weapon, point, flags, kind), (0, 0, 0xFFFF, 0, 0x08, 1))
            self.assertIn(victim, (0x4B1, 0x2A01))
        self.assertTrue(kills)
        self.assertEqual(bots._STATE["score"], {0: 0, 1: 0})
        self.assertEqual(bots._STATE["bots"][0x2A02]["hp"], 100.0)

    def test_train_kills_who_is_on_the_track(self):
        hz.reset(STATION)
        bots._PLAYERS[0x4B1]["pos"] = [437, -93, 0]
        bots._STATE["bots"][0x2A01]["pos"] = [437 + 300, -93, 0]
        hz.on_sent(STATION, [TRAIN1], 100.0)
        bots._PLAYERS[0x4B1]["t"] = 105.6            # the front reaches z 0 at 5.54 s
        out = lf._hazard_tick(STATION, 105.6)
        self.assertTrue(bots._PLAYERS[0x4B1].get("dead") or bots._PLAYERS[0x4B1]["hp"] <= 0)
        self.assertEqual(sum(1 for m in out if m[:8] == b"\x98\x06death1"), 1)
        # the world's icon in the kill feed, not a barrel's (Oct 31; official 20 of 20 train deaths: flags 0x40, killer 0)
        kills = [m for m in out if m[0] == 0xAE]
        self.assertEqual(len(kills), 1)
        killer, victim, weapon, point, flags, kind = struct.unpack_from("<IIHHIH", kills[0], 2)
        self.assertEqual((killer, victim, weapon, point, flags, kind), (0, 0x4B1, 0xFFFF, 0, 0x40, 1))
        self.assertEqual(bots._STATE["bots"][0x2A01]["hp"], 100.0)
        self.assertEqual(bots._STATE["score"], {0: 0, 1: 0})

    def test_a_rider_stepping_off_beside_the_front_is_spared(self):
        """Nov 15, a player's report. Their
        states (the test server): on train 2's roof 1.3 m behind
        our front, then off its side at y 300, 1.3 m behind it: killed."""
        hz.reset(STATION)
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: {}
        hz.on_sent(STATION, [TRAIN2], 100.0)
        vp = bots._PLAYERS[0x4B1]
        bots._STATE["bots"].clear()
        for t, pos in ((105.9, [-312, 351, -473]), (106.5, [-311, 351, -1508]), (107.0, [-403, 347, -2536])):
            vp.update(pos=pos, t=t)
            self.assertEqual(lf._hazard_tick(STATION, t), [])
        vp.update(pos=[-434, 300, -2589], t=107.124)
        self.assertTrue(hz.inside(STATION, vp["pos"], 1, 107.124))      # in the zone behind the front
        self.assertEqual(lf._hazard_tick(STATION, 107.124), [])
        self.assertFalse(vp.get("dead"))
        # the same spot without the ride: run over, as before
        bots._PLAYERS[0x4B2] = {"hp": 100.0, "team": 1, "dead": False, "pos": [-434, 300, -2589], "t": 107.25}
        other = matchstate.Player(b"Q" * 16, 2, "q", 0x4B2, 0)
        matchstate.MATCH.players[other.launch_id] = other
        vp["t"] = 107.25
        out = lf._hazard_tick(STATION, 107.25)          # (the next tick: 3 m behind the front)
        self.assertTrue(bots._PLAYERS[0x4B2].get("dead"))
        self.assertFalse(vp.get("dead"))
        self.assertEqual(sum(1 for m in out if m[:8] == b"\x98\x06death2"), 1)

    def test_a_rider_off_the_front_is_run_over(self):
        hz.reset(STATION)
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: {}
        hz.on_sent(STATION, [TRAIN2], 100.0)
        vp = bots._PLAYERS[0x4B1]
        bots._STATE["bots"].clear()
        vp.update(pos=[-266, 351, -500], t=105.9)
        lf._hazard_tick(STATION, 105.9)
        # 2 m ahead of the front (z -2716 at 7.124 s), down on the track
        vp.update(pos=[-266, 0, -2916], t=107.124)
        lf._hazard_tick(STATION, 107.124)
        self.assertTrue(vp.get("dead"))

    def test_riders_spared_off(self):
        hz.reset(STATION)
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        lf.match_settings = lambda: {"train_riders_spared": False}
        hz.on_sent(STATION, [TRAIN2], 100.0)
        vp = bots._PLAYERS[0x4B1]
        bots._STATE["bots"].clear()
        vp.update(pos=[-312, 351, -473], t=105.9)
        lf._hazard_tick(STATION, 105.9)
        vp.update(pos=[-434, 300, -2589], t=107.124)
        lf._hazard_tick(STATION, 107.124)
        self.assertTrue(vp.get("dead"))

    def test_quiet_without_a_blast(self):
        self.assertEqual(lf._hazard_tick(TITAN, 100.0), [])
        self.assertEqual(self.sent, [])



class OutOfBounds(unittest.TestCase):
    """Oct 24 (a player): falling off Dam, Cloud 9 or Oceanfront never ended."""

    def test_falling_under_the_map_kills(self):
        from sightline_dev import login_flow as lf, matchstate as ms
        sent = []
        saved = (lf._broadcast, dict(lf._MAP_OVERRIDE))
        lf._broadcast = sent.extend
        lf._MAP_OVERRIDE["map"] = 1009       # Dam
        ent = 0x7A1
        p = ms.Player(b"O" * 16, 9, "o", ent, 0)
        lf.bots._PLAYERS[ent] = {"hp": 100.0, "team": 1, "dead": False, "pos": [0, 0, 0]}
        try:
            lf._oob_seen.pop(ent, None)
            self.assertEqual(lf.out_of_bounds(p, (0, -300, 0), 500.0), [])        # still above the cut
            self.assertEqual(lf.out_of_bounds(p, (0, -31232, 0), 500.03), [])     # a placeholder, not a fall
            self.assertFalse(lf.bots._PLAYERS[ent]["dead"])
            out = lf.out_of_bounds(p, (0, -650, 0), 500.2)
            self.assertTrue(lf.bots._PLAYERS[ent]["dead"])
            kill = [m for m in out if m[0] == 0xAE]
            self.assertEqual(len(kill), 1)
            # as official: from nobody, the world flag, no team point (Oct 29: the kill feed showed a barrel's burn icon for a fall)
            import struct
            killer, victim, weapon, point, flags, kind, killer2 = struct.unpack_from("<IIHHIHI", kill[0], 2)
            self.assertEqual((killer, victim, weapon, point, flags, kind, killer2), (0, ent, 0xFFFF, 0, 0x40, 1, 0))
            self.assertEqual(kill[0][34], 0xFF)
            self.assertEqual(lf.out_of_bounds(p, (0, -900, 0), 500.25), [])      # once
            lf._MAP_OVERRIDE["map"] = 9999
            lf.bots._PLAYERS[ent]["dead"] = False
            self.assertEqual(lf.out_of_bounds(p, (0, -5000, 0)), [])       # a map with no cut
        finally:
            lf._broadcast = saved[0]
            lf._MAP_OVERRIDE.clear(); lf._MAP_OVERRIDE.update(saved[1])
            lf.bots._PLAYERS.pop(ent, None)
            lf.bots._STATE["timers"][:] = [t for t in lf.bots._STATE["timers"] if True]

    def test_the_sea_kills_on_island_and_oceanfront(self):
        # official: whoever went into the sea died there (Island ~-80,
        # Oceanfront last seen at y 11-257 off docks at ~450, sea floor -370)
        from sightline_dev import login_flow as lf
        self.assertEqual(lf.OOB_KILL_Y[1014], -80)
        self.assertGreater(lf.OOB_KILL_Y[1007], 257)       # before the official last sightings
        self.assertLess(lf.OOB_KILL_Y[1007], 450)          # under the docks
        self.assertGreater(lf.OOB_KILL_Y[1007], -370)      # above the sea floor

    def test_oceanfront_a_fall_into_the_sea_kills_a_stray_state_does_not(self):
        from sightline_dev import login_flow as lf, matchstate as ms
        sent = []
        saved = (lf._broadcast, dict(lf._MAP_OVERRIDE))
        lf._broadcast = sent.extend
        lf._MAP_OVERRIDE["map"] = 1007
        ent = 0x7A3
        p = ms.Player(b"Q" * 16, 11, "q", ent, 0)
        lf.bots._PLAYERS[ent] = {"hp": 100.0, "team": 1, "dead": False, "pos": [0, 0, 0]}
        lf._oob_seen.pop(ent, None)
        try:
            t = 1000.0
            self.assertEqual(lf.out_of_bounds(p, (1500, 460, -300), t), [])       # on the docks
            self.assertEqual(lf.out_of_bounds(p, (2280, 0, 0), t + 0.03), [])     # a stray state
            self.assertEqual(lf.out_of_bounds(p, (2280, 0, 0), t + 0.06), [])     # twice
            self.assertFalse(lf.bots._PLAYERS[ent]["dead"])
            # off the edge: down past the cut, a state every ~33 ms
            y, t = 460.0, t + 0.1
            out = []
            for k in range(40):
                t += 0.033
                y -= 980 * 0.033 * (k * 0.033)
                out = lf.out_of_bounds(p, (1500 + 5 * k, y, -300), t)
                if out:
                    break
            self.assertTrue(lf.bots._PLAYERS[ent]["dead"])
            self.assertGreater(y, -370)                     # before the sea floor
            self.assertEqual(sum(1 for m in out if m[0] == 0xAE), 1)
        finally:
            lf._broadcast = saved[0]
            lf._MAP_OVERRIDE.clear(); lf._MAP_OVERRIDE.update(saved[1])
            lf.bots._PLAYERS.pop(ent, None)
            lf._oob_seen.pop(ent, None)


class SofterBlast(unittest.TestCase):
    """Titan's rocket blast: 5 HP a tick as the original's, or what "titan_blast_damage" says."""
    def test_damage(self):
        from unittest import mock
        from sightline_dev import login_flow as lf
        for v, want in ((None, 5.0), (3, 3.0), (0, 5.0), (True, 5.0), ("3", 5.0)):
            with mock.patch.object(lf, "match_settings", lambda: {"titan_blast_damage": v}):
                self.assertEqual(lf._hazard_damage(1001, 0), want)
                self.assertEqual(lf._hazard_damage(1024, 0), 500.0)


if __name__ == "__main__":
    unittest.main()


class IronworkPressCrush(unittest.TestCase):
    """Oct 31 (a player): under Ironwork's press as it came down, they
    were put on top of it instead of dying. It crushes on the way down."""

    def setUp(self):
        hz.reset(1008)
        self.addCleanup(hz.reset, None)

    @staticmethod
    def ev(name):
        return b"\x98" + bytes([len(name)]) + name + bytes(30)

    @staticmethod
    def press(up: bool) -> bytes:
        name = b"run_ani_press_anima1"
        return b"\x98" + bytes([len(name)]) + name + bytes(21) + bytes([0 if up else 1]) + bytes(20)

    def test_it_crushes_on_the_way_down(self):
        under = (-1252, 171, 0)
        hz.on_sent(1008, [self.press(True)], 100.0, switches_only=True)        # up: nothing
        self.assertEqual(hz.due(1008, 100.0), [])
        self.assertFalse(hz.inside(1008, under, 0, 105.0))
        hz.on_sent(1008, [self.press(False)], 120.0, switches_only=True)       # and down
        self.assertEqual(hz.due(1008, 120.0), [0])
        self.assertFalse(hz.inside(1008, under, 0, 121.0))                     # still high above them
        self.assertTrue(hz.inside(1008, under, 0, 124.2))                      # at their head
        self.assertTrue(hz.inside(1008, (-1252, 171, 0), 0, 126.0))
        self.assertFalse(hz.inside(1008, (-1252, 171, 900), 0, 124.2))         # beside it
        self.assertFalse(hz.inside(1008, (-1252, -50, 0), 0, 124.2))           # below the bed
        self.assertGreaterEqual(hz.damage(1008, 0), 100)
        self.assertTrue(hz.event(1008, 0x1234, 0).startswith(b"\x98\x06death1"))
        self.assertFalse(hz.inside(1008, under, 0, 131.0))                     # landed: over

    def test_riding_it_down_is_safe(self):
        hz.on_sent(1008, [self.press(True)], 100.0, switches_only=True)
        hz.on_sent(1008, [self.press(False)], 120.0, switches_only=True)
        for t in (0.0, 2.0, 4.0, 5.0, 6.0, 9.0):
            top = hz.press_underside(hz.HAZARDS[1008][0], t) + 186.0
            self.assertFalse(hz.inside(1008, (-1252, top, 0), 0, 120.0 + t), t)

    def test_the_old_switches_and_repeats_do_nothing(self):
        hz.on_sent(1008, [self.ev(b"on_off_button_1fon4")], 110.0)
        self.assertEqual(hz.due(1008, 110.0), [])
        hz.on_sent(1008, [self.press(False)], 111.0, switches_only=True)       # down already (round start)
        self.assertEqual(hz.due(1008, 111.0), [])

    def test_going_back_up_stops_it(self):
        hz.on_sent(1008, [self.press(True)], 100.0, switches_only=True)
        hz.on_sent(1008, [self.press(False)], 120.0, switches_only=True)
        hz.on_sent(1008, [self.press(True)], 121.0, switches_only=True)
        self.assertFalse(hz.inside(1008, (-1252, 171, 0), 0, 124.2))


class BioLabTrain(unittest.TestCase):
    """Oct 30 (a player): Bio Lab's train never hurt anyone.
    The official deaths: (seconds into the train's run, where the player was)."""
    DEATHS = [(89.51, (-2208, -101, -3856)), (91.59, (-2524, -83, -4597)), (86.45, (-2311, -83, -1285)),
              (87.96, (-2484, -83, -4797)), (14.04, (-2438, -83, -998)), (86.46, (-2412, -82, -4195)),
              (23.44, (-2442, -83, -3893)), (21.43, (-2431, -14, 262)), (86.38, (-2253, -84, -4187)),
              (92.11, (-2506, -83, -4160)), (16.33, (-2464, -83, -2375)), (86.19, (-2361, -83, -2217)),
              (87.16, (-2557, -83, -4451)), (17.39, (-2301, -83, -799)), (86.79, (-2317, -83, -2361))]

    def setUp(self):
        hz.reset(1015)
        self.addCleanup(hz.reset, None)
        start = b"\x98\x14run_ani_train_anima1" + bytes(30)
        hz.on_sent(1015, [start], 1000.0)

    def test_the_official_deaths(self):
        for dt, pos in self.DEATHS:
            self.assertTrue(hz.inside(1015, pos, 0, 1000.0 + dt), (dt, pos))

    def test_a_standing_train_and_the_platform_are_safe(self):
        self.assertFalse(hz.inside(1015, (-2412, -83, -1667), 0, 1050.0))      # it stands at the platform
        self.assertFalse(hz.inside(1015, (-2412 + 400, 30, -998), 0, 1014.04))  # beside the track
        self.assertFalse(hz.inside(1015, (-2438, -83, -998), 0, 1030.0))       # on the track, train stopped
        self.assertTrue(hz.due(1015, 1014.0))
        self.assertTrue(hz.event(1015, 0x1234, 0).startswith(b"\x98\x0atrain_die2"))


class OutpostFan(unittest.TestCase):
    """Oct 30 (a player): Outpost's falling fan didn't kill whoever it hit.
    The official deaths: (volume, seconds after run_ani_boom_anima1, feet)."""
    DEATHS = [(0, 2.69, (2338, 129, 1768)), (1, 4.14, (1399, 212, 1928)), (2, 4.97, (16, 401, 1824)),
              (2, 5.07, (203, 401, 2150)), (2, 5.18, (223, 401, 2234))]

    def setUp(self):
        hz.reset(1011)
        self.addCleanup(hz.reset, None)
        hz.on_sent(1011, [b"\x98\x13run_ani_boom_anima1" + bytes(30)], 1000.0)

    def test_the_official_deaths(self):
        self.assertEqual(hz.due(1011, 1000.0), [0, 1, 2])
        for i, dt, pos in self.DEATHS:
            self.assertTrue(hz.inside(1011, pos, i, 1000.0 + dt), (i, dt, pos))
            self.assertTrue(hz.event(1011, 0x1234, i).startswith(b"\x98\x06death" + str(i + 1).encode()))

    def test_safe_before_the_fall_beside_it_and_after(self):
        self.assertFalse(hz.inside(1011, (2290, 140, 1383), 0, 1000.5))     # where it lands, still standing
        self.assertFalse(hz.inside(1011, (2001, 160, 879), 0, 1002.65))     # an official survivor, 3 m off
        self.assertFalse(hz.inside(1011, (2338, 129, 1768), 0, 1003.9))     # death1 is off 1 s after it lands
        self.assertTrue(hz.inside(1011, (203, 401, 2150), 2, 1005.5))
        self.assertFalse(hz.inside(1011, (203, 401, 2150), 2, 1005.7))


class StationLift(unittest.TestCase):
    """Oct 30 (a player): bots shot through Station's elevator doors."""
    UP = b"\x98\x0cmain_elv_off" + bytes(30)
    DOWN = b"\x98\x0emain_elv_off_1" + bytes(30)

    def setUp(self):
        hz.reset(1024)
        self.addCleanup(hz.reset, None)

    def shut(self, now):
        return {("lower" if b[2] < 300 else "upper") for b in hz.blockers(1024, now)
                if b[0] == 1690.0}

    def test_doors_follow_the_elevator(self):
        self.assertEqual(self.shut(100.0), {"upper"})               # a match starts with it down
        hz.on_sent(1024, [self.UP], 100.0, switches_only=True)
        self.assertEqual(self.shut(102.0), {"lower", "upper"})      # riding up
        self.assertEqual(self.shut(106.0), {"lower"})               # up there
        hz.on_sent(1024, [self.DOWN], 200.0, switches_only=True)
        self.assertEqual(self.shut(203.0), {"lower", "upper"})
        self.assertEqual(self.shut(206.0), {"upper"})

    def test_a_shut_door_blocks_sight_through_it(self):
        hz.on_sent(1024, [self.UP], 100.0, switches_only=True)
        walls = hz.blockers(1024, 110.0)
        through = ((1900.0, 150.0, 70.0), (1500.0, 150.0, 70.0))       # across the lower doorway
        self.assertTrue(any(hz.segment_hits_box(*through, w) for w in walls))
        self.assertFalse(any(hz.segment_hits_box((1900.0, 650.0, 70.0), (1500.0, 650.0, 70.0), w) for w in walls))

    def test_the_car_has_walls_of_its_own(self):
        # Dec 14, (players' deathcam): a Guard Sentinel on the upper landing, beside the shut
        # doors, shot them in the car as it came up; the grid has no car, and the shaft's side is open up there.
        side = ((1775.0, 691.0, 600.0), (1560.0, 671.0, 200.0))        # from beside the door, into the car
        door = ((1900.0, 671.0, 75.0), (1560.0, 671.0, 75.0))          # straight in through the door
        hit = lambda seg, now: any(hz.segment_hits_box(*seg, w) for w in hz.blockers(1024, now))
        hz.on_sent(1024, [self.UP], 100.0, switches_only=True)
        self.assertEqual(hz.lift_car_floor(1024, 100.5), (21.0, True))  # the doors close first
        y, riding = hz.lift_car_floor(1024, 102.65)
        self.assertTrue(riding)
        self.assertAlmostEqual(y, 271.0)                                # half way up
        self.assertTrue(hit(side, 104.5))                               # arriving, doors shut
        self.assertTrue(hit(door, 104.5))
        self.assertTrue(hit(side, 106.0))                               # up, doors open: not through the car's side
        self.assertFalse(hit(door, 106.0))                              # but through its door
        self.assertTrue(hit(((1900.0, 171.0, 75.0), (1560.0, 171.0, 75.0)), 106.0))   # the lower doorway, shut
        inside = ((1450.0, 571.0, -100.0), (1680.0, 671.0, 250.0))      # within the car: nothing in the way
        self.assertFalse(any(hz.segment_hits_box(*inside, w) for w in hz.lift_car_walls(1024, 106.0)))

    def test_other_maps_have_none(self):
        hz.reset(1001)
        self.assertEqual(hz.lift_walls(1001, 100.0), [])


class TowerCentre(unittest.TestCase):
    """Oct 30 (a player): bots shot through the walls and glass of Tower's
    turning centre, which is made of placed props the sight grid didn't have."""
    PRESS = b"\x98\x14run_ani_tr_ani_01ma1" + bytes(30)
    THROUGH = ((-1500.0, 300.0, 300.0), (1500.0, 300.0, 300.0))   # across it, 3 m up

    def setUp(self):
        hz.reset(1019)
        self.addCleanup(hz.reset, None)

    def blocked(self, now, line=THROUGH):
        return any(hz.blocks(*line, w) for w in hz.blockers(1019, now))

    def test_up_and_down_by_its_presses(self):
        self.assertEqual(hz.centre_state(1019, 100.0), "up")         # a match starts with it up
        hz.on_sent(1019, [self.PRESS], 100.0, switches_only=True)
        hz.on_sent(1019, [self.PRESS], 100.0)                        # the same press, from the ambient tick
        self.assertEqual(hz.centre_state(1019, 102.0), "down")       # moving
        self.assertEqual(hz.centre_state(1019, 110.0), "down")
        hz.on_sent(1019, [self.PRESS], 120.0, switches_only=True)
        self.assertEqual(hz.centre_state(1019, 123.0), "down")       # moving back up
        self.assertEqual(hz.centre_state(1019, 126.0), "up")
        hz.reset(1019)
        self.assertEqual(hz.centre_state(1019, 130.0), "up")
        self.assertIsNone(hz.centre_state(1001, 130.0))
        self.assertEqual(hz.blockers(1001, 130.0), [])

    def test_its_walls_block_sight_where_it_stands(self):
        self.assertTrue(self.blocked(100.0))                          # up: its upper walls
        hz.on_sent(1019, [self.PRESS], 100.0, switches_only=True)
        self.assertFalse(self.blocked(110.0))                         # down: that part sank under the line
        # nowhere near it: nothing
        self.assertFalse(self.blocked(110.0, ((3000.0, 300.0, 3000.0), (4000.0, 300.0, 3000.0))))

    def test_bots_use_it(self):
        from sightline_dev import bots
        saved = bots._STATE.get("movers_hook")
        self.addCleanup(bots._STATE.__setitem__, "movers_hook", saved)
        bots._STATE["movers_hook"] = lambda: hz.blockers(1019, 100.0)
        self.assertTrue(bots._behind_mover(*self.THROUGH, bots._movers()))


class OceanfrontShip(unittest.TestCase):
    """Oct 26 (a player): bots shot through the containers on Oceanfront's ship,
    props the sight grid never had."""
    START = b"\x98\x15run_ani_start_ani2ma1" + bytes(30)
    # across container 9 (bone 9): docked at x -2901 (top y 755, z -661 to -61),
    # at x 11082 where the ship starts
    DOCKED = ((-2901.0, 650.0, -1200.0), (-2901.0, 650.0, 500.0))
    AT_SEA = ((11082.0, 650.0, -1200.0), (11082.0, 650.0, 500.0))
    # across container 5, which the crane puts on the quay (top y 1002, z 474)
    QUAY = ((-1112.0, 900.0, -200.0), (-1112.0, 900.0, 1200.0))

    def setUp(self):
        hz.reset(1007)
        self.addCleanup(hz.reset, None)

    def blocked(self, line, now):
        return any(hz.blocks(*line, w) for w in hz.blockers(1007, now))

    def test_nothing_before_it_sets_off(self):
        self.assertEqual(hz.blockers(1007, 50.0), [])
        self.assertEqual(hz.ship_walls(1001, 50.0), [])

    def test_its_containers_come_up_the_canal(self):
        hz.on_sent(1007, [self.START], 100.0)
        hz.on_sent(1007, [self.START], 100.0, switches_only=True)    # the same start again
        self.assertTrue(self.blocked(self.AT_SEA, 100.5))
        self.assertFalse(self.blocked(self.DOCKED, 101.0))
        self.assertTrue(self.blocked(self.DOCKED, 171.0))            # docked
        self.assertTrue(self.blocked(self.DOCKED, 400.0))
        self.assertFalse(self.blocked(self.AT_SEA, 400.0))

    def test_the_ship_itself_too(self):
        # Nov 9 (a player): its bridge hides what's behind it, at sea and
        # docked; across the open deck the bots still see
        bridge = ((1200.0, 1100.0, -1200.0), (1200.0, 1100.0, 500.0))
        at_sea = tuple((p[0] + 13982.7, p[1], p[2]) for p in bridge)
        deck = ((-2100.0, 650.0, -1200.0), (-2100.0, 650.0, 500.0))
        self.assertFalse(self.blocked(bridge, 50.0))                  # not set off yet
        hz.on_sent(1007, [self.START], 100.0)
        self.assertTrue(self.blocked(at_sea, 100.5))
        self.assertFalse(self.blocked(bridge, 101.0))
        self.assertTrue(self.blocked(bridge, 400.0))
        self.assertFalse(self.blocked(deck, 400.0))

    def test_the_crane_puts_four_on_the_quays(self):
        hz.on_sent(1007, [self.START], 100.0)
        self.assertFalse(self.blocked(self.QUAY, 200.0))             # still being carried
        self.assertTrue(self.blocked(self.QUAY, 290.0))              # after 185 s
        hz.reset(1007)                                               # a new match: out at sea again
        self.assertEqual(hz.blockers(1007, 300.0), [])


class IronworkPress(unittest.TestCase):
    """Ironwork's press (Oct 30): its walls and the bots'
    nodes on it follow 98 run_ani_press_anima1 (byte 21: 0 up, 1 down)."""

    @staticmethod
    def event(up: bool) -> bytes:
        name = b"run_ani_press_anima1"
        body = bytes(5) + bytes.fromhex("d200a42411d19306") + bytes(4) + b"\x01\x02\x03\x04" + bytes([0 if up else 1])
        return b"\x98" + bytes([len(name)]) + name + body + bytes(20)

    def setUp(self):
        hz.reset(1008)
        self.addCleanup(hz.reset, None)

    def test_starts_down_then_goes_up(self):
        self.assertEqual(hz.press_state(1008, 100.0), ("down", "down"))
        hz.on_sent(1008, [self.event(True)], now=100.0, switches_only=True)
        self.assertEqual(hz.press_state(1008, 103.0), ("down", "moving"))      # first half: as it was
        self.assertEqual(hz.press_state(1008, 107.0), ("up", "moving"))
        self.assertEqual(hz.press_state(1008, 111.0), ("up", "up"))
        hz.on_sent(1008, [self.event(True)], now=111.5, switches_only=True)   # seen again: nothing new
        self.assertEqual(hz.press_state(1008, 112.0), ("up", "up"))
        hz.on_sent(1008, [self.event(False)], now=120.0, switches_only=True)
        self.assertEqual(hz.press_state(1008, 131.0), ("down", "down"))
        self.assertIsNone(hz.press_state(1019, 131.0))

    def test_walls_by_state(self):
        low = ((-500.0, 400.0, -1000.0), (-500.0, 400.0, 600.0))         # through the head, down
        high = ((-500.0, 1000.0, -1000.0), (-500.0, 1000.0, 600.0))      # through it, up
        walls = hz.press_walls(1008, 100.0)
        self.assertEqual(len(walls), 1)
        self.assertTrue(hz.blocks(*low, walls[0]))
        self.assertFalse(hz.blocks(*high, walls[0]))
        hz.on_sent(1008, [self.event(True)], now=100.0, switches_only=True)
        walls = hz.press_walls(1008, 111.0)
        self.assertFalse(hz.blocks(*low, walls[0]))
        self.assertTrue(hz.blocks(*high, walls[0]))
        self.assertIn(walls[0], hz.blockers(1008, 111.0))

    def test_plate_nodes_follow_it(self):
        nodes = [[185.0, 325.0, -35.0], [-245.0, 325.0, -530.0], [3000.0, 100.0, 0.0], [-1552.0, 317.0, -356.0]]
        self.assertEqual(hz.press_node_heights(1008, nodes, 100.0), {0: 321.0, 3: 321.0})
        hz.on_sent(1008, [self.event(True)], now=100.0, switches_only=True)
        self.assertEqual(hz.press_node_heights(1008, nodes, 105.0), {0: 321.0, 3: 321.0})   # still moving
        self.assertEqual(hz.press_node_heights(1008, nodes, 111.0), {0: 171.0, 3: 208.0})
        self.assertEqual(hz.press_node_heights(1019, nodes, 111.0), {})

    def test_bots_go_with_the_floor(self):
        from sightline_dev import bots
        saved_nav, saved_hook = dict(bots._NAV), bots._STATE.get("nav_heights_hook")
        saved_bots = bots._STATE.get("bots")
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved_nav)))
        self.addCleanup(bots._STATE.__setitem__, "nav_heights_hook", saved_hook)
        self.addCleanup(bots._STATE.__setitem__, "bots", saved_bots)
        bots.set_nav({"nodes": [[185.0, 321.0, -35.0], [3000.0, 100.0, 0.0]], "edges": [[1], [0]]})
        bots._STATE["bots"] = {0x7F0001: {"pos": [190.0, 321.0, -30.0]}, 0x7F0002: {"pos": [3000.0, 100.0, 0.0]}}
        bots._STATE["nav_heights_hook"] = lambda: {0: 171.0}
        bots._sync_nav_heights()
        self.assertEqual(bots._NAV["nodes"][0], [185.0, 171.0, -35.0])
        self.assertEqual(bots._STATE["bots"][0x7F0001]["pos"], [190.0, 171.0, -30.0])
        self.assertEqual(bots._STATE["bots"][0x7F0002]["pos"], [3000.0, 100.0, 0.0])


class PartGridsAreKept(unittest.TestCase):
    """Oct 30: the moving parts' grids went through sight3d.grid_for, which
    keeps one grid at a time, so Oceanfront's two docked grids read each
    other (and the map's own) out of it on every sight check."""

    def test_read_once_and_the_map_grid_stays(self):
        from sightline_dev import sight3d
        hz.reset(1007)
        self.addCleanup(hz.reset, None)
        hz.on_sent(1007, [OceanfrontShip.START], 100.0)
        main = sight3d.grid_for("oceanfront")
        reads = []
        real = sight3d.read
        sight3d._parts.clear()
        sight3d.read = lambda path: (reads.append(path), real(path))[1]
        self.addCleanup(setattr, sight3d, "read", real)
        for _ in range(20):
            self.assertEqual(len(hz.blockers(1007, 300.0)), 7)      # docked and unloaded + the 5 gates (Nov 30)
        self.assertEqual(len(reads), 7)
        self.assertIs(sight3d.grid_for("oceanfront"), main)


class WorldRespawn(unittest.TestCase):
    """Oct 31, a player: a death by the world was held for the 5 s timer
    and F did nothing. Official: back by itself ~1 s later (57 of 58)."""

    def test_a_fall_respawns_after_a_second(self):
        import time as _t
        from sightline_dev import login_flow as lf, matchstate as ms
        saved = (lf._broadcast, dict(lf._MAP_OVERRIDE), list(lf.bots._STATE["timers"]),
                 lf.bots._STATE.get("finished"))
        lf._broadcast = lambda msgs: None
        lf._MAP_OVERRIDE["map"] = 1009       # Dam
        lf.bots._STATE["finished"] = False
        ent = 0x7A2
        p = ms.Player(b"Q" * 16, 9, "q", ent, 0)
        lf.bots._PLAYERS[ent] = {"hp": 100.0, "team": 1, "dead": False, "pos": [0, 0, 0]}
        try:
            lf.bots._STATE["timers"].clear()
            lf._oob_seen.pop(ent, None)
            lf.out_of_bounds(p, (0, -300, 0), 500.0)
            t0 = _t.monotonic()
            lf.out_of_bounds(p, (0, -650, 0), 500.2)
            self.assertTrue(lf.bots._PLAYERS[ent]["dead"])
            due = [t for t, fn in lf.bots._STATE["timers"] if getattr(fn, "__name__", "") == "once"]
            self.assertEqual(len(due), 1)
            self.assertLess(due[0] - t0, lf.WORLD_RESPAWN_SECONDS + 0.2)
            self.assertGreater(due[0] - t0, 0.5)
        finally:
            lf._broadcast = saved[0]
            lf._MAP_OVERRIDE.clear(); lf._MAP_OVERRIDE.update(saved[1])
            lf.bots._STATE["timers"][:] = saved[2]
            lf.bots._STATE["finished"] = saved[3]
            lf.bots._PLAYERS.pop(ent, None)


class DamLifts(unittest.TestCase):
    """Oct 31, players: bots walked in the air where
    Dam's lifts would be when raised. Lift points follow the lift."""

    def setUp(self):
        hz.reset(1009)
        self.addCleanup(hz.reset, None)
        lf_ = hz.GATE_LIFTS[1009]
        # one lowered-able lift point, one closed one, of gate 1
        self.low = next(n for n in lf_["nodes"] if n[4] == 1 and n[3] is not None)
        self.closed = next(n for n in lf_["nodes"] if n[4] == 1 and n[3] is None)
        x, z, yu, yd, _g = self.low
        cx, cz, cyu, _n, _g2 = self.closed
        self.nodes = [[x, yu, z], [x + 300, yu, z], [cx, cyu, cz], [x, yd, z + 200]]
        self.edges = [[1, 2, 3], [0], [0], [0]]

    def up_event(self, gate=1, up=True):
        name = b"run_ani_t_gate%d_anma1" % gate
        body = bytes(21) + bytes([0 if up else 1]) + bytes(10)
        return b"\x98" + bytes([len(name)]) + name + body

    def test_down_at_the_start(self):
        h = hz.lift_node_heights(1009, self.nodes, now=100.0)
        self.assertEqual(h[0], float(self.low[3]))         # on the floor under it
        self.assertEqual(h[2], float(self.closed[2]))      # a closed point keeps its height
        blocked = hz.lift_blocked_links(1009, self.nodes, self.edges, now=100.0)
        self.assertIn((0, 1), blocked)                      # a fixed point high above: no
        self.assertIn((0, 2), blocked)                      # a closed point: no
        self.assertNotIn((0, 3), blocked)                   # on the floor beside it: yes

    def test_up_after_its_button_and_the_ride(self):
        hz.on_sent(1009, [self.up_event(1, True)], now=200.0, switches_only=True)
        self.assertEqual(hz.lift_node_heights(1009, self.nodes, now=205.0)[0], float(self.low[3]))   # still moving
        h = hz.lift_node_heights(1009, self.nodes, now=210.0)
        self.assertEqual(h[0], float(self.low[2]))
        self.assertEqual(hz.lift_blocked_links(1009, self.nodes, self.edges, now=210.0), set())
        hz.on_sent(1009, [self.up_event(1, False)], now=300.0, switches_only=True)
        self.assertEqual(hz.lift_node_heights(1009, self.nodes, now=320.0)[0], float(self.low[3]))

    def test_the_other_gate_doesnt_move_these(self):
        hz.on_sent(1009, [self.up_event(2, True)], now=200.0, switches_only=True)
        self.assertEqual(hz.lift_node_heights(1009, self.nodes, now=220.0)[0], float(self.low[3]))

    def test_a_reload_keeps_the_lift_points(self):
        """Nov 1 review: a hot reload mid-match emptied the module's index;
        the bots' points (kept) were already lowered, so they no longer
        matched the raised heights and were lost until the next match."""
        import importlib
        global hz
        before = hz.lift_node_heights(1009, self.nodes, now=100.0)
        for i, y in before.items():                    # what bots._sync_nav_heights does
            self.nodes[i][1] = y
        hz = importlib.reload(hz)
        self.assertEqual(set(hz.lift_node_heights(1009, self.nodes, now=100.0)), set(before))
        hz.on_sent(1009, [self.up_event(1, True)], now=200.0, switches_only=True)
        self.assertEqual(hz.lift_node_heights(1009, self.nodes, now=210.0)[0], float(self.low[2]))

    def test_a_new_round_puts_the_lifts_down(self):
        """Nov 1 review: Search and Destroy / Secure Point rounds reset the
        map's buttons but the bots kept round 1's raised lift."""
        hz.on_sent(1009, [self.up_event(1, True)], now=200.0, switches_only=True)
        self.assertEqual(hz.lift_node_heights(1009, self.nodes, now=210.0)[0], float(self.low[2]))
        from sightline_dev import scp
        saved = dict(scp.S)
        try:
            scp.S.update(map=1009, round=1, score={0: 0, 1: 0})
            scp._next_round([], lambda e, p: [], lambda m: None, 300.0)
        finally:
            scp.S.clear()
            scp.S.update(saved)
        self.assertEqual(hz.lift_node_heights(1009, self.nodes, now=310.0)[0], float(self.low[3]))


class BotsWaitForTrains(unittest.TestCase):
    """Oct 31, a player: bots should avoid oncoming trains. A bot whose next
    steps would be in a running hazard within 2 s waits."""

    def setUp(self):
        hz.reset(STATION)
        self.addCleanup(hz.reset, None)

    def test_danger_soon_sees_the_train_coming(self):
        hz.on_sent(STATION, [TRAIN1], 100.0)
        track = [437, -93, 0]                       # the front reaches z 0 at 5.54 s
        self.assertFalse(hz.danger_soon(STATION, track, now=101.0))
        self.assertTrue(hz.danger_soon(STATION, track, now=104.0))
        self.assertFalse(hz.danger_soon(STATION, [437 + 600, -93, 0], now=104.0))

    def test_no_gap_between_looks(self):
        """Nov 1 review: looked at every 0.7 s, the train (17 m/s, a kill
        window 8.5 m long) passed between two looks: at 103.7 s the looks
        at 105.1 and 105.8 both missed it (it covers z 0 from 105.25 to
        105.74). Every moment within 2.1 s of it counts now."""
        hz.on_sent(STATION, [TRAIN1], 100.0)
        track = [437, -93, 0]
        hit = [t for t in (100 + k / 100 for k in range(0, 800))
               if any(hz.inside(STATION, track, 0, t + d / 100) for d in range(0, 211))]
        self.assertTrue(hit)
        b = hz.HAZARDS[STATION][0]["box"]

        def body(t):            # the train's cars over the spot (Nov 4: they count too)
            behind = b["z0"] + b["speed"] * (t - 100) + b["z_half"] - track[2]
            return 0 <= behind <= 2 * b["z_half"] and t - 100 < hz.HAZARDS[STATION][0]["seconds"]
        for k in range(0, 800):
            t = 100 + k / 100
            self.assertEqual(hz.danger_soon(STATION, track, now=t), t in hit or body(t), t)

    def test_the_passing_cars_count_too(self):
        """Nov 4, a player: bots walked through Station's moving
        train. Its kill window is only the front; a spot the front has
        passed is still under the cars for the rest of the train."""
        hz.on_sent(STATION, [TRAIN1], 100.0)
        track = [437, -93, 0]
        # the front passes z 0 at about 5.5 s; 20 m of cars later it's still
        # covered, though nothing kills there
        t = 100.0 + 5.54 + 2000.0 / 1715.0
        self.assertFalse(hz.inside(STATION, track, 0, t))
        self.assertTrue(hz.danger_soon(STATION, track, now=t))
        # the tail has gone (70 m after the front)
        t_after = 100.0 + 5.54 + 7300.0 / 1715.0
        self.assertFalse(hz.danger_soon(STATION, track, now=t_after))
        # and next to the track, never
        self.assertFalse(hz.danger_soon(STATION, [437 + 600, -93, 0], now=t))

    def test_bio_lab_train_coming_in_fast(self):
        """Bio Lab's train runs up to 110 m/s as it comes in; looking along
        its path every 0.1 s finds every spot it sweeps."""
        BIOLAB = 1015
        hz.reset(BIOLAB)
        h = hz.HAZARDS[BIOLAB][0]
        self.addCleanup(hz.reset, None)
        hz.on_sent(BIOLAB, [b"\x98" + bytes([len(h["start"])]) + h["start"] + bytes(30)], 100.0)
        self.assertTrue(hz._S.get("on"))
        xc = h["track"][0]
        swept = 0
        for z in range(-6000, 3000, 250):
            pos = [xc, -83, z]
            for k in range(0, 1200, 7):
                t = 100 + k / 100
                fine = any(hz.inside(BIOLAB, pos, 0, t + d / 200) for d in range(0, 421))
                if fine:
                    swept += 1
                    self.assertTrue(hz.danger_soon(BIOLAB, pos, now=t), (z, t))
        self.assertGreater(swept, 100)

    def test_a_bot_waits_at_the_edge(self):
        saved = bots._STATE.get("danger_hook")
        self.addCleanup(bots._STATE.__setitem__, "danger_hook", saved)
        bots._STATE["danger_hook"] = lambda pos: abs(pos[0] - 437) < 100
        nodes = [[700, -93, 0], [437, -93, 0]]
        bot = {"path": [1]}
        self.assertTrue(bots._danger_ahead(bot, [600, -93, 0], nodes))      # the track ahead
        self.assertFalse(bots._danger_ahead(bot, [450, -93, 0], nodes))     # on it already: go on
        self.assertFalse(bots._danger_ahead({"path": []}, [600, -93, 0], nodes))


class IronworkDoors(unittest.TestCase):
    """Nov 4, a player's report. Ironwork's
    walk-up doors shut their doorways for the bots' eyes while nobody is in
    their trigger box (map_triggers.zones_tick)."""
    IRONWORK = 1008

    def setUp(self):
        from sightline_dev import map_triggers as mt
        self.mt = mt
        saved = {k: mt._S.get(k) for k in ("map", "zones")}
        self.addCleanup(mt._S.update, saved)
        mt._S["map"] = self.IRONWORK
        mt._S["zones"] = {}

    def test_all_shut_with_nobody_at_them(self):
        walls = hz.door_walls(self.IRONWORK, 100.0)
        self.assertEqual(len(walls), 6)
        # a line through iw_dr_01's doorway (z 1650) is blocked, one beside it not
        box = hz.DOOR_PANELS[self.IRONWORK]["iw_dr_01"]
        self.assertTrue(hz.blocks((-300.0, 150.0, 1500.0), (-300.0, 150.0, 1800.0), box))
        self.assertFalse(hz.blocks((-300.0, 150.0, 1500.0), (-300.0, 150.0, 1630.0), box))
        self.assertIn(box, hz.blockers(self.IRONWORK, 100.0))

    def test_open_while_someone_is_in_the_box_and_just_after(self):
        self.mt._S["zones"] = {"iw_dr_01": {"in": {0x2001: 7}, "state": (0, 0), "last": (99.0, 0)},
                               "iw_dr_02": {"in": {}, "state": (0, 1), "last": (99.5, 0)},
                               "iw_dr_03": {"in": {}, "state": (0, 1), "last": (90.0, 0)}}
        walls = hz.door_walls(self.IRONWORK, 100.0)
        panels = hz.DOOR_PANELS[self.IRONWORK]
        self.assertNotIn(panels["iw_dr_01"], walls)     # someone at it
        self.assertNotIn(panels["iw_dr_02"], walls)     # left 0.5 s ago: still closing
        self.assertIn(panels["iw_dr_03"], walls)        # left 10 s ago: shut
        self.assertEqual(len(walls), 4)

    def test_panels_sit_in_their_trigger_boxes(self):
        for door, (x0, x1, y0, y1, z0, z1) in hz.DOOR_PANELS[self.IRONWORK].items():
            zb = self.mt.ZONES[str(self.IRONWORK)][door]["box"]
            cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
            self.assertTrue(zb[0] - 100 <= cx <= zb[1] + 100 and zb[4] - 200 <= cz <= zb[5] + 200, door)

    def test_bio_lab_too(self):
        self.mt._S["map"] = 1015
        self.assertEqual(len(hz.door_walls(1015, 100.0)), 2)
        for door, (x0, x1, y0, y1, z0, z1) in hz.DOOR_PANELS[1015].items():
            zb = self.mt.ZONES["1015"][door]["box"]
            self.assertTrue(zb[0] <= (x0 + x1) / 2 <= zb[1] and zb[4] <= (z0 + z1) / 2 <= zb[5], door)

    def test_other_maps_have_none(self):
        self.mt._S["map"] = 1001
        self.assertEqual(hz.door_walls(1001, 100.0), [])
