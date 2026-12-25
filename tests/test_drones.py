# SPDX-License-Identifier: AGPL-3.0-only
"""Drones in a match: battle points, reserve, call, field object, removal."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402

drones = login_flow.drones
REPLAY = Path(_REPLAY_17)
# 04.rep: the spy drone call (a2) as the client sent it
A2_BODY = bytes.fromhex("022fb244b3fd8bc21ca158456ebca4c0d7cb04c300000000a8163b3fb3c3b7bd1f392dbf00")


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


class DronePoints(unittest.TestCase):
    def setUp(self):
        drones.reset()
        drones.SPEED[0] = 1.0
        drones.join(0x401, [(1, 5501, 0x0C1D721A), (5, 5505, 0x0C1D721B), (3, 5502, 0x0C1D721C)], now=0.0)

    def c9(self, msg):
        return [struct.unpack_from("<HIB", msg, 1 + 7 * i) for i in range(3)]

    def test_points_grow_and_cap(self):
        self.assertEqual(drones.points(0x401, 300, now=4.2), [10, 10, 10])   # first score seen = baseline
        self.assertEqual(drones.points(0x401, 400, now=4.2), [110, 110, 110])  # a kill: +100
        self.assertEqual(drones.points(0x401, 300, now=1000.0), [1000, 1200, 1400])
        rows = self.c9(drones.drone_point(0x401, 300, now=1000.0))
        self.assertEqual([r[0] for r in rows], [1000, 1200, 1400])
        self.assertEqual(rows[0][1], 0)                            # full: no charge time

    def test_drone_perk_lowers_the_cost(self):
        """Oct 29 (a player): perk 86 (friends_of_drone) charges drones to 90%
        of their points in the player's game; ours wanted the full points
        and turned their calls down."""
        rates = drones.perk_rates([86, 12])
        self.assertEqual(rates, {"callpoint": 0.9, "duration": 1.1, "hp": 1.1})
        drones.join(0x402, [(1, 5501, 1), (5, 5505, 2), (3, 5502, 3)], now=0.0, rates=rates)
        self.assertEqual(drones.points(0x402, 0, now=1000.0), [900, 1080, 1260])   # capped at 90%
        self.assertEqual(drones.ready(0x402, 0, now=1000.0), [1, 1, 1])
        self.assertEqual(drones.reserve(0x402, 0, 0, now=377.0), ([], []))         # 897 points: not yet
        to_all, mine = drones.reserve(0x402, 0, 0, now=379.0)                      # 902 of 900: yes
        self.assertTrue(mine)
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        to_all, _ = drones.call(0x402, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=902.0)
        self.assertAlmostEqual(struct.unpack_from("<f", to_all[1], 55)[0], 110.0, places=3)   # HP x1.1
        self.assertAlmostEqual(drones.duration_s(drones._OBJ[obj]), drones.DRONES[1][4] / 1000.0 * 1.1)
        c9 = self.c9(drones.drone_point(0x402, 0, now=1000.0))
        self.assertEqual(c9[1][1], 0)                                # slot 1 full at 1,080 (of 1,200)

    def test_without_the_perk_nothing_changes(self):
        self.assertEqual(drones.perk_rates([12, 87]), {})
        self.assertEqual(drones.reserve(0x401, 0, 0, now=419.0), ([], []))       # 997 of 1,000

    def test_a_class_switch_brings_its_drones(self):
        """Oct 29 (a player): a class picked at a spawn plays its own drones;
        the points charged so far and the slots used this cycle stay."""
        self.assertEqual(drones.points(0x401, 0, now=500.0), [1000, 1190, 1190])
        st = drones._P[0x401]
        st["used"][2] = True                                       # slot 2 called this cycle
        cycle = st["cycle"]
        refs = [(3, 6001, 7), (5, 5505, 0x0C1D721B), None]
        self.assertTrue(drones.refresh(0x401, refs, rates=drones.perk_rates([86])))
        self.assertEqual([s["drone"] if s else None for s in st["slots"]], [3, 5, None])
        self.assertEqual(drones.points(0x401, 0, now=500.0), [1190, 1080, 0])      # 1,260 and 1,080 caps
        self.assertEqual(st["used"], [False, False, True])
        self.assertEqual(st["cycle"], cycle)
        self.assertFalse(drones.refresh(0x401, refs, rates=drones.perk_rates([86])))   # nothing new
        self.assertFalse(drones.refresh(0x999, [(3, 1, 1)]))                       # not in a match

    def test_reserve_needs_points(self):
        self.assertEqual(drones.reserve(0x401, 0, 0, now=10.0), ([], []))
        to_all, mine = drones.reserve(0x401, 0, 0, now=500.0)
        self.assertEqual(to_all[0][:8], bytes.fromhex("b501040000072823"))   # gun 9000 in slot 7
        self.assertEqual(len(to_all[0]), 23)
        self.assertEqual(mine[0][:6], bytes.fromhex("d30104000000"))
        # the controller's one deploy (official 9c after the d3: 1,260 of 1,330
        # calls, e.g. 9caa0500000000000000000000282301000000)
        self.assertEqual(mine[1], bytes.fromhex("9c01040000" + "00" * 8 + "2823" + "0100" + "0000"))
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        to_all, mine = drones.call(0x401, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=501.0)
        # official order (04.rep): DronePacket d2 with the drone still ready, then the a1
        self.assertEqual([m[:1] for m in to_all], [b"\xd2", b"\xa1"])
        self.assertEqual(list(to_all[0][6:9]), [1, 0, 0])          # 1,192 points: only the first
        a1 = to_all[1]
        self.assertEqual(len(a1), 63)
        self.assertEqual(a1[:7], b"\xa1\x01\x00" + struct.pack("<I", obj))
        self.assertEqual(struct.unpack_from("<f", a1, 55)[0], 100.0)
        self.assertEqual(mine, [])                                  # nothing until the d1
        mine = drones.activated(0x401, b"\xd1" + struct.pack("<I", obj))
        # after the d1: d2 with the slot no longer ready, then its release
        self.assertEqual(mine[0][:2], b"\xd2\x00")
        self.assertEqual(list(mine[0][6:9]), [0, 0, 0])
        self.assertEqual(mine[1], b"\xd3" + struct.pack("<IBI", 0x401, 0, 0))
        self.assertEqual(self.c9(mine[2])[0], (0, 0, 1))          # slot used
        # its first movement update with the drone announces it
        part = b"\x02" + struct.pack("<I", obj) + bytes.fromhex("10440600c7ebdb633d") + bytes(range(12)) + bytes(4)
        own = b"\x02" + struct.pack("<I", 0x401) + bytes(25)
        b1 = drones.note_state(0x401, b"\x84\x01" + own + part, now=502.0)
        self.assertEqual(len(b1[0]), 64)
        self.assertEqual(b1[0][:6], bytes.fromhex("b10301007d15"))
        self.assertEqual(b1[0][18:30], bytes(range(12)))
        self.assertEqual(drones.note_state(0x401, b"\x84\x01" + part, now=503.0), [])   # only once
        echo = drones.object_state(b"\x99\x01" + struct.pack("<II", obj, 5))
        self.assertEqual(echo[0][:14], b"\x99\x01" + struct.pack("<III", obj, 5, 0))
        gone = drones.object_activate(b"\x8f" + struct.pack("<I", obj) + b"\x03" + bytes(10))
        self.assertEqual(gone, [b"\xb8" + struct.pack("<IBf", obj, 3, 100.0)])

    def test_the_official_order(self):
        """drone_official_order (Nov 8): before the a1 only the
        a1 (no d2: 292 of 318 official UAV calls); after the d1: d3 first,
        then c9 d2 c9 d2 (263 of 318 UAVs, 20 of 20 Observers)."""
        to_all, mine = drones.reserve(0x401, 0, 0, now=500.0)
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        to_all, mine = drones.call(0x401, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=501.0,
                                   official_order=True)
        self.assertEqual([m[:1] for m in to_all], [b"\xa1"])
        mine = drones.activated(0x401, b"\xd1" + struct.pack("<I", obj))
        self.assertEqual([m[:1] for m in mine], [b"\xd3", b"\xc9", b"\xd2", b"\xc9", b"\xd2"])
        self.assertEqual(mine[0], b"\xd3" + struct.pack("<IBI", 0x401, 0, 0))
        self.assertEqual(list(mine[2][6:9]), [0, 0, 0])            # the called slot no longer ready
        self.assertEqual(self.c9(mine[1])[0], (0, 0, 1))          # slot used

    def test_the_official_order_when_the_cycle_starts_again(self):
        drones._P[0x401]["used"][1] = drones._P[0x401]["used"][2] = True      # the others used this cycle
        to_all, mine = drones.reserve(0x401, 0, 0, now=500.0)
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x401, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=501.0, official_order=True)
        self.assertEqual(drones._P[0x401]["used"], [False, False, False])
        mine = drones.activated(0x401, b"\xd1" + struct.pack("<I", obj))
        self.assertEqual([m[:1] for m in mine], [b"\xd3", b"\xc9", b"\xd2", b"\xc9", b"\xd2"])
        self.assertEqual(self.c9(mine[1])[0], (0, 0, 1))          # used, then the new cycle
        self.assertEqual(self.c9(mine[3])[0][2], 0)

    def test_sentry_stays_when_put_down(self):
        """Owner 8f 03 with 0x86 = a deployable put down (official 13.rep
        RWLC: 99 01 <drone> 1 and 8f <drone> <where> <0 yaw 0> <HP> 00);
        it stays until the 8f with 0x00."""
        drones.join(0x402, [(35, 5535, 0x0C1D7300), None, None], now=0.0)
        to_all, mine = drones.reserve(0x402, 0, 0, now=1000.0)
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x402, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=1001.0)

        def eight_f(kind, slot):
            return (b"\x8f" + struct.pack("<IB", obj, 3) + bytes.fromhex("3e79240a")
                    + struct.pack("<III", 0x12, 0x44, kind) + bytes.fromhex("48040000") + bytes([0, slot])
                    + bytes(4) + struct.pack("<3f", 3822.7, 396.7, 123.5) + struct.pack("<3f", 0.0, 17.19, 0.0)
                    + bytes(4))
        put = drones.placed(eight_f(0x86, 0x7F), 0x402)
        self.assertEqual(put[0][:14], b"\x99\x01" + struct.pack("<III", obj, 1, 0))
        self.assertEqual(len(put[1]), 34)
        x, y, z, p, yaw, r, hp = struct.unpack_from("<3f3ff", put[1], 5)
        self.assertAlmostEqual(x, 3822.7, 1)
        self.assertAlmostEqual(yaw, 17.19, 2)
        self.assertEqual((p, r, hp), (0.0, 0.0, 800.0))
        self.assertTrue(drones.is_drone_object(obj))               # still there
        down = drones.destroyed_msgs(obj, (1.0, 2.0, 3.0))[1]          # shot down: falls where it stood
        x, y, z, p, yaw = struct.unpack_from("<3f2f", down, 5)
        self.assertEqual((x, y, z), (3822.0, 396.0, 123.0))
        self.assertAlmostEqual(yaw, 17.19, 1)
        self.assertEqual(drones.placed(eight_f(0x86, 0), 0x402), [])     # the second one: nothing
        self.assertIsNone(drones.placed(eight_f(0x86, 0x7F), 0x403))    # not the owner
        self.assertIsNone(drones.placed(eight_f(0x00, 0), 0x402))       # its end is not a placement
        # its end: 99 01 <drone> 1 and the 34-byte 8f where the owner's game
        # says, with its HP (official: no Hydra end ever got a b8)
        gone = drones.object_activate(eight_f(0x00, 0))
        self.assertEqual(gone[0][:14], b"\x99\x01" + struct.pack("<III", obj, 1, 0))
        self.assertEqual(len(gone[1]), 34)
        x, y, z, p, yaw, r, hp = struct.unpack_from("<3f3ff", gone[1], 5)
        self.assertAlmostEqual(x, 3822.7, 1)
        self.assertAlmostEqual(yaw, 17.19, 2)
        self.assertEqual((p, r, hp, gone[1][-1]), (0.0, 0.0, 800.0, 0))
        self.assertFalse(drones.is_drone_object(obj))
        self.assertEqual(drones.object_activate(eight_f(0x00, 0)), [])    # the next report: nothing

    def _end_report(self, obj, pos, direction, kind=0):
        return (b"\x8f" + struct.pack("<IB", obj, 3) + bytes(4) + struct.pack("<III", 0x08, 0x44, kind)
                + bytes(10) + struct.pack("<3f", *pos) + struct.pack("<3f", *direction) + bytes(4))

    def test_observer_shot_down_ends_with_its_blast(self):
        """Official (102 Observer ends): 99 01 + 8f when it ends early (shot
        down), b8 only once its 30 s have run out (Oct 27)."""
        import time as _t
        for age, blast in ((5.0, True), (30.4, False)):
            drones.reset()
            base = _t.monotonic() - age - 2000.0
            drones.join(0x404, [(7, 5530, 0x0C1D7300), None, None], now=base)
            _all, mine = drones.reserve(0x404, 0, 0, now=base + 1999.0)
            obj = struct.unpack_from("<I", mine[0], 6)[0]
            drones.call(0x404, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=base + 2000.0)
            gone = drones.object_activate(self._end_report(obj, (1511.0, 1116.0, 2456.0), (175.0, -25.0, -179.0)), 0x404)
            if blast:
                self.assertEqual(gone[-2][:14], b"\x99\x01" + struct.pack("<III", obj, 1, 0))
                self.assertEqual(struct.unpack_from("<3f", gone[-1], 5), (1511.0, 1116.0, 2456.0))
            else:
                self.assertEqual(gone[-1][:6], b"\xb8" + struct.pack("<IB", obj, 3))
            self.assertFalse(drones.is_drone_object(obj))

    def test_a_drone_already_shot_down_is_not_ended_again(self):
        """Oct 27, a player's report: shot down, the server sent its end; the owner's late 8f 03
        then got a second 99 01 + 8f, at the report's place."""
        import time as _t
        drones.reset()
        base = _t.monotonic() - 2005.0
        drones.join(0x404, [(7, 5530, 0x0C1D7300), None, None], now=base)
        _all, mine = drones.reserve(0x404, 0, 0, now=base + 1999.0)
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x404, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=base + 2000.0)
        with drones._lock:
            drones._OBJ[obj]["destroyed"] = True
        gone = drones.object_activate(self._end_report(obj, (1511.0, 1116.0, 2456.0), (175.0, -25.0, -179.0)), 0x404)
        # official: the owner's confirmation of a drone the server shot down
        # gets no answer at all (no 99 01 + 8f again, no b8)
        self.assertEqual(gone, [])
        self.assertFalse(drones.is_drone_object(obj))

    def test_crawler_goes_off_where_it_is_when_its_owner_respawns(self):
        """Nov 4, a player: a Crawler out when they died came back with them and
        blew up under them after the respawn. Official (63.rep), it lived out
        its 5 s and went off where it stood: 99 01 <crawler> 1, 8f there."""
        import time as _t
        drones.reset()
        base = _t.monotonic() - 2005.0
        drones.join(0x404, [(20, 5577, 0x0C1D7300), (7, 5530, 0x0C1D7301), None], now=base)
        objs = []
        for slot in (0, 1):
            _all, mine = drones.reserve(0x404, slot, 0, now=base + 1999.0)
            obj = struct.unpack_from("<I", mine[0], 6)[0]
            drones.call(0x404, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=base + 2000.0)
            objs.append(obj)
        crawler, observer = objs
        with drones._lock:
            drones._OBJ[crawler]["last12"] = struct.pack("<3h3h", 100, 200, -300, 0, 0, 0)
        out = drones.left_behind(0x404)
        self.assertEqual(len(out), 1)
        owner, gun, obj, pos, msgs = out[0]
        self.assertEqual((owner, gun, obj, pos), (0x404, 9102, crawler, (100.0, 200.0, -300.0)))
        self.assertEqual(msgs[0][:14], b"\x99\x01" + struct.pack("<III", crawler, 1, 0))
        self.assertEqual(struct.unpack_from("<3f", msgs[1], 5), (100.0, 200.0, -300.0))
        self.assertFalse(drones.is_drone_object(crawler))
        self.assertTrue(drones.is_drone_object(observer))       # other drones stay out
        self.assertEqual(drones.left_behind(0x404), [])
        # the owner's late report of it finds nothing to answer
        report = (b"\x8f" + struct.pack("<IB", crawler, 3) + bytes(4) + struct.pack("<III", 0x08, 0x44, 6)
                  + bytes(10) + struct.pack("<3f", 1.0, 2.0, 3.0) + bytes(16))
        self.assertIsNone(drones.blow_up(report, 0x404))

    def test_a_deployable_still_in_hand_ends_when_its_owner_respawns(self):
        """Nov 6, a player: dying with a stationary drone in hand, before putting
        it down, the new life came back with it, glitched. A placed one, and
        other drones, stay out."""
        import time as _t
        drones.reset()
        base = _t.monotonic() - 2005.0
        drones.join(0x404, [(35, 5590, 0x0C1D7400), (19, 5589, 0x0C1D7401), (7, 5530, 0x0C1D7402)], now=base)
        objs = []
        for slot in (0, 1, 2):
            _all, mine = drones.reserve(0x404, slot, 0, now=base + 1999.0)
            obj = struct.unpack_from("<I", mine[0], 6)[0]
            drones.call(0x404, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=base + 2000.0)
            objs.append(obj)
        rwlc, sentry, observer = objs
        with drones._lock:
            drones._OBJ[sentry]["placed"] = True
        out = drones.unplaced_left_behind(0x404)
        self.assertEqual(out, [b"\xb8" + struct.pack("<IBf", rwlc, 3, 0.0)])
        self.assertFalse(drones.is_drone_object(rwlc))
        self.assertTrue(drones.is_drone_object(sentry))
        self.assertTrue(drones.is_drone_object(observer))
        self.assertEqual(drones.unplaced_left_behind(0x404), [])

    def test_a_deployable_left_in_hand_comes_back_with_refund(self):
        """Nov 23, a player: dying with a stationary drone in hand, never put down, it can be called again after the
        respawn (deployable_refund_at_respawn): its slot unused again, still charged."""
        import time as _t
        drones.reset()
        base = _t.monotonic() - 2005.0
        drones.join(0x404, [(35, 5590, 0x0C1D7400), (19, 5589, 0x0C1D7401), (7, 5530, 0x0C1D7402)], now=base)
        _all, mine = drones.reserve(0x404, 0, 0, now=base + 1999.0)
        rwlc = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x404, b"\xa2" + struct.pack("<I", rwlc) + A2_BODY, 0, now=base + 2000.0)
        self.assertEqual(drones.ready(0x404, 0, now=base + 2001.0)[0], 0)
        self.assertEqual(drones.unplaced_left_behind(0x404, refund=True), [b"\xb8" + struct.pack("<IBf", rwlc, 3, 0.0)])
        self.assertEqual(drones.ready(0x404, 0, now=base + 2001.0)[0], 1)

    def test_no_refund_by_default(self):
        import time as _t
        drones.reset()
        base = _t.monotonic() - 2005.0
        drones.join(0x404, [(35, 5590, 0x0C1D7400), (19, 5589, 0x0C1D7401), (7, 5530, 0x0C1D7402)], now=base)
        _all, mine = drones.reserve(0x404, 0, 0, now=base + 1999.0)
        rwlc = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x404, b"\xa2" + struct.pack("<I", rwlc) + A2_BODY, 0, now=base + 2000.0)
        drones.unplaced_left_behind(0x404)
        self.assertEqual(drones.ready(0x404, 0, now=base + 2001.0)[0], 0)

    def test_a_deployable_put_down_says_so_with_state_4(self):
        """Nov 9, a player (Cruise CTF): their Flytrap, LAWS and RWLC went off
        at their respawn. Their game said 99 01 <obj> 3, then 4 when it put each
        one down (as every official one did), never the 8f 0x86 we waited for."""
        import time as _t
        drones.reset()
        base = _t.monotonic() - 2005.0
        drones.join(0x404, [(35, 5590, 0x0C1D7400), (34, 5589, 0x0C1D7401), None], now=base)
        objs = []
        for slot in (0, 1):
            _all, mine = drones.reserve(0x404, slot, 0, now=base + 1999.0)
            obj = struct.unpack_from("<I", mine[0], 6)[0]
            drones.call(0x404, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=base + 2000.0)
            objs.append(obj)
        rwlc, flytrap = objs
        for state in (3, 4):
            drones.object_state(b"\x99\x01" + struct.pack("<II", rwlc, state), 0x404)
        drones.object_state(b"\x99\x01" + struct.pack("<II", flytrap, 4), 0x999)    # not its owner
        self.assertEqual(drones.unplaced_left_behind(0x404), [b"\xb8" + struct.pack("<IBf", flytrap, 3, 0.0)])
        self.assertTrue(drones.is_drone_object(rwlc))                                # down: it stays

    def test_zeus_ends_with_its_blast_not_a_removal(self):
        """Official (41.rep, 53.rep): the owner's 8f 03 as the Zeus climbs
        away is answered with 99 01 <zeus> 1 and 8f <zeus> <where> <0 90 0>
        <HP left> 00; with a b8 the game kept it in the sky."""
        drones.join(0x404, [(12, 5574, 0x0C1D7300), None, None], now=0.0)
        _all, mine = drones.reserve(0x404, 0, 0, now=3000.0)      # 4400 points
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x404, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=3001.0)
        gone = drones.object_activate(self._end_report(obj, (766.0, 14840.0, -1342.0), (0.0, 90.0, 0.0)), 0x404)
        self.assertEqual(gone[-2][:14], b"\x99\x01" + struct.pack("<III", obj, 1, 0))
        self.assertEqual(gone[-1][:5], b"\x8f" + struct.pack("<I", obj))
        self.assertEqual(struct.unpack_from("<3f3ff", gone[-1], 5), (766.0, 14840.0, -1342.0, 0.0, 90.0, 0.0, 2400.0))
        self.assertFalse(drones.is_drone_object(obj))

    def test_spy_drone_still_removed_with_b8(self):
        drones.join(0x405, [(1, 5574, 0x0C1D7300), None, None], now=0.0)
        _all, mine = drones.reserve(0x405, 0, 0, now=1000.0)
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x405, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=1001.0)
        gone = drones.object_activate(self._end_report(obj, (1.0, 2.0, 3.0), (0.0, 0.0, 0.0), kind=6), 0x405)
        self.assertEqual(gone[-1], b"\xb8" + struct.pack("<IBf", obj, 3, 100.0))

    def test_uav_announced_without_movement(self):
        _all, mine = drones.reserve(0x401, 2, 0, now=1000.0)
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x401, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=1000.0)
        self.assertEqual(drones.due_announcements(now=1000.5), [])
        b1 = drones.due_announcements(now=1002.0)
        self.assertEqual(b1[0][:4], bytes.fromhex("b1030300"))
        # up in the air, as the official server placed UAVs (37.7 m above the call point)
        self.assertEqual(struct.unpack_from("<3h", b1[0], 18), (1425, -70 + 3770, 3466))
        self.assertEqual(drones.due_announcements(now=1003.0), [])

    def test_cycle_restarts_after_all_three(self):
        objs = []
        for slot in range(3):
            _all, mine = drones.reserve(0x401, slot, 0, now=1000.0)
            obj = struct.unpack_from("<I", mine[0], 6)[0]
            drones.call(0x401, b"\xa2" + struct.pack("<I", obj) + A2_BODY, 0, now=1000.0)
            mine = drones.activated(0x401, b"\xd1" + struct.pack("<I", obj))
            objs.append(obj)
        self.assertEqual(self.c9(mine[-1]), [(0, 0, 0)] * 3)
        self.assertEqual(drones.points(0x401, 0, now=1004.2), [10, 10, 10])


class DroneReadyFlags(unittest.TestCase):
    """DronePacket d2 says which drones are ready to call (official replays:
    1 from the moment a slot's points reach its cost until it is used).
    Oct 25, a player: used drones lit up after every kill, the old ones
    flashed up with the radio call after the cycle restarted, and a ready
    drone could not be called after a kill or a death."""

    def setUp(self):
        drones.reset()
        drones.SPEED[0] = 1.0
        # costs 1000, 1200, 1400
        drones.join(0x401, [(1, 5501, 1), (5, 5505, 2), (3, 5502, 3)], now=0.0)
        drones.points(0x401, 0, now=0.0)                          # score baseline 0

    def flags(self, score, now):
        msg = drones.drone_packet(0x401, 0x7069A, score, now=now)
        self.assertEqual(msg[:6], b"\xd2\x00" + struct.pack("<I", 0x7069A))
        return list(msg[6:9])

    def use(self, slot, now, score=0):
        _all, mine = drones.reserve(0x401, slot, score, now=now)
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x401, b"\xa2" + struct.pack("<I", obj) + A2_BODY, score, now=now)
        drones.activated(0x401, b"\xd1" + struct.pack("<I", obj))
        return obj

    def test_ready_when_charged_and_not_after_use(self):
        self.assertEqual(self.flags(0, now=10.0), [0, 0, 0])
        self.assertEqual(self.flags(1000, now=10.0), [1, 0, 0])     # a kill takes slot 0 to its cost
        self.assertEqual(self.flags(1200, now=10.0), [1, 1, 0])     # the next kill: still ready, and slot 1
        self.use(0, now=11.0, score=1200)
        # a used drone that is still out is not "ready" again at later kills
        self.assertEqual(self.flags(1300, now=12.0), [0, 1, 0])
        self.assertEqual(self.flags(1400, now=13.0), [0, 1, 1])

    def test_nothing_flashes_after_the_cycle_restarts(self):
        for slot in range(3):
            self.use(slot, now=1000.0)              # all three used: the cycle starts over
        self.assertEqual(self.flags(0, now=1001.0), [0, 0, 0])
        self.assertEqual(self.flags(100, now=1002.0), [0, 0, 0])   # kills after it: none ready yet

    def test_a_ready_drone_stays_callable_after_a_kill_or_a_respawn(self):
        self.assertEqual(self.flags(1000, now=10.0), [1, 0, 0])
        self.assertEqual(self.flags(1100, now=11.0), [1, 0, 0])     # another kill
        drones.rekey(0x401, 0x402)                                   # died and respawned
        msg = drones.drone_packet(0x402, 0x7069A, 1100, now=15.0)
        self.assertEqual(list(msg[6:9]), [1, 0, 0])
        _all, mine = drones.reserve(0x402, 0, 1100, now=16.0)
        self.assertTrue(mine)                                        # and it can be called

    def test_charged_by_time_alone_lights_up_without_a_kill(self):
        """Oct 26, a player: a drone that filled up without a kill couldn't be
        called until the next kill (official: a d2 of its own then)."""
        self.assertIsNone(drones.ready_update(0x401, 0x7069A, 0, now=1.0))
        late = 3000.0                                                # every slot charged by time
        msg = drones.ready_update(0x401, 0x7069A, 0, now=late)
        self.assertEqual(msg, b"\xd2\x00" + struct.pack("<I", 0x7069A) + bytes([1, 1, 1]))
        self.assertIsNone(drones.ready_update(0x401, 0x7069A, 0, now=late + 1))   # once
        self.use(0, now=late + 2)
        self.assertIsNone(drones.ready_update(0x401, 0x7069A, 0, now=late + 3))   # the call said it

    def test_a_turned_down_reserve_puts_the_drone_away(self):
        """Oct 26, a player: a d3 we didn't answer left the drone in hand."""
        _all, mine = drones.reserve(0x401, 0, 0, now=1.0)         # not charged
        self.assertEqual(mine, [])
        out = drones.refused(0x401, 0, 0x7069A, 0, now=1.0)
        self.assertEqual([m[:1] for m in out], [b"\xd2", b"\xd3", b"\xc9"])
        self.assertEqual(out[0][6:9], bytes([0, 0, 0]))
        self.assertEqual(out[1], b"\xd3" + struct.pack("<IBI", 0x401, 0, 0))
        self.assertEqual(drones.refused(0x401, 0, 0x7069A, 0, now=1.5), [])       # the held key's repeats
        self.assertEqual(len(drones.refused(0x401, 0, 0x7069A, 0, now=3.5)), 3)
        self.assertEqual(drones.refused(0x999, 0, 9, 0, now=1.0), [])

    def test_a_kill_d2_counts_as_sent(self):
        self.assertEqual(self.flags(1000, now=10.0), [1, 0, 0])     # the kill's d2
        self.assertIsNone(drones.ready_update(0x401, 0x7069A, 1000, now=10.5))

    def test_empty_slots_and_unknown_players(self):
        self.assertIsNone(drones.ready_update(0x999, 9, 5000, now=1.0))
        drones.join(0x403, [(1, 5501, 1), None, None], now=0.0)
        drones.points(0x403, 0, now=0.0)
        self.assertEqual(list(drones.drone_packet(0x403, 9, 5000, now=1.0)[6:9]), [1, 0, 0])
        self.assertEqual(list(drones.drone_packet(0x999, 9, 5000, now=1.0)[6:9]), [0, 0, 0])


# 22.rep: a LAWS (drone 15, slot 2) called by the recording player 0x763
LAWS_A2 = bytes.fromhex("a28c07000093cd08c5ffff8bc253a1ee4483057ec0188beb4200000000eef761bf4ac28dbd69feedbe00")
LAWS_D1 = bytes.fromhex("d18c07000072e616021000000044000000ffff000048040000000200000000"
                        "fed014c50000c8c23dfae14483057ec0188beb4200000000")
LAWS_B1 = bytes.fromhex("b1030f00a315ae0a6a0c000000008c070000b3f69cff0f072cfdbf530000030f23778044"
                        "630700000000000000000000000002000000ffffffff000000000000")


def _with_obj(msg: bytes, obj: int, at: int = 1) -> bytes:
    return msg[:at] + struct.pack("<I", obj) + msg[at + 4:]


class OfficialLaws(unittest.TestCase):
    """The AddFieldObject for a LAWS as the official server sent it (Oct 24,
    the owner: LAWS and Hydra went down with no animation and did nothing, and
    the one being placed stayed on screen in the way of the sights)."""

    def setUp(self):
        drones.reset()
        drones.SPEED[0] = 1.0
        drones.join(0x763, [None, None, (15, 0x15A3, 0x0C6A0AAE)], now=0.0)
        _all, mine = drones.reserve(0x763, 2, 0, now=1000.0)
        self.obj = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x763, _with_obj(LAWS_A2, self.obj), 0, now=1000.0, player_id=0x6CC66)

    def test_b1_on_the_d1_as_official(self):
        d1 = _with_obj(LAWS_D1, self.obj)
        mine = drones.activated(0x763, d1)
        self.assertEqual(mine[0], b"\xd2\x00" + struct.pack("<I", 0x6CC66) + bytes(3))
        self.assertEqual(mine[1], b"\xd3" + struct.pack("<IBI", 0x763, 2, 0))
        b1 = drones.announce_active(0x763, d1)
        want = _with_obj(LAWS_B1, self.obj, 14)
        self.assertEqual(len(b1), 1)
        self.assertEqual(len(b1[0]), 64)
        # everything as official but the pitch: -722 here, -724 there (0.01 degrees)
        self.assertEqual(b1[0][:24], want[:24])
        self.assertLessEqual(abs(struct.unpack_from("<h", b1[0], 24)[0] - (-724)), 2)
        self.assertEqual(b1[0][26:], want[26:])
        # the owner, then 10 zero bytes, u32 2, u32 -1, u8 0, u8 0, u32 0
        self.assertEqual(b1[0][36:], struct.pack("<I", 0x763) + bytes(10)
                         + bytes.fromhex("02000000ffffffff0000") + bytes(4))
        self.assertEqual(drones.announce_active(0x763, d1), [])          # once
        self.assertEqual(drones.note_state(0x763, b"\x84\x01"), [])
        self.assertEqual(drones.due_announcements(now=1010.0), [])

    def test_only_the_owner_announces(self):
        self.assertEqual(drones.announce_active(0x764, _with_obj(LAWS_D1, self.obj)), [])
        self.assertEqual(drones.announce_active(0x763, _with_obj(LAWS_D1, self.obj)[:40]), [])

    def test_84_waits_for_the_d1(self):
        part = b"\x02" + struct.pack("<I", self.obj) + bytes.fromhex("10440600c7ebdb633d") + bytes(range(12)) + bytes(4)
        self.assertEqual(drones.note_state(0x763, b"\x84\x01" + part, now=1000.1), [])
        b1 = drones.note_state(0x763, b"\x84\x01" + part, now=1000.5)
        self.assertEqual(b1[0][18:30], bytes(range(12)))
        self.assertEqual(b1[0][30:36], _with_obj(LAWS_B1, self.obj, 14)[30:36])   # the a2's direction

    def test_pick_up_and_put_down_again(self):
        """Oct 26, a player's report. Official (52.rep, 44 of 44): the
        5 gets b5 <owner> 07 2823 ffff + tail to everyone, then its echo."""
        pick = b"\x99\x01" + struct.pack("<II", self.obj, 5)
        self.assertEqual(drones.object_state(pick, 0x764), [])           # not theirs
        out = drones.object_state(pick, 0x763)
        self.assertEqual(out[0], bytes.fromhex("b563070000072823ffff00000000000000000001000000"))
        self.assertEqual(out[1][:14], pick + bytes(4))
        for state in (6, 3, 4):                                           # carried, then down again
            out = drones.object_state(b"\x99\x01" + struct.pack("<II", self.obj, state), 0x763)
            self.assertEqual([m[:1] for m in out], [b"\x99"])

    def test_a_hacked_drone_follows_its_hacker_into_the_next_life(self):
        """Nov 16, a player (Secure Point): a Hydra they had hacked couldn't
        be moved. The hacker's respawn gave them a new entity, but the
        drone's side kept the old one, so their pick-up was refused."""
        self.assertTrue(drones.hack(self.obj, 0x764))
        drones.rekey(0x764, 0x765)                                        # the hacker died and respawned
        self.assertEqual(drones.controller_of(self.obj), 0x765)
        pick = b"\x99\x01" + struct.pack("<II", self.obj, 5)
        self.assertEqual(drones.object_state(pick, 0x764), [])           # the old life: gone
        self.assertEqual(drones.object_state(pick, 0x763), [])           # the first owner: not theirs now
        out = drones.object_state(pick, 0x765)
        self.assertEqual(out[0][:5], b"\xb5" + struct.pack("<I", 0x765))

    def test_lock_on_echo_is_ten_bytes(self):
        lock = b"\x99\x00" + struct.pack("<II", self.obj, 0x778)
        self.assertEqual(drones.object_state(lock), [lock])
        st = drones.object_state(b"\x99\x01" + struct.pack("<II", self.obj, 3))
        self.assertEqual(len(st[0]), 18)

    def test_laws_shoots_down_an_enemy_blade(self):
        drones.join(0x768, [(8, 5512, 0x0C1D7400), None, None], now=0.0)
        _all, mine = drones.reserve(0x768, 0, 0, now=1000.0)
        blade = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x768, b"\xa2" + struct.pack("<I", blade) + A2_BODY, 0, now=1000.0)
        hit = bytes.fromhex("978c070000ac0700009323f4fc57c5b6e22c42741af844a6821a3e0cda443fe6091fbf"
                            "03622dbfb3e2e2be9b59163fcb1ecd4500000c24d138d17000")
        hit = hit[:1] + struct.pack("<II", self.obj, blade) + hit[9:]
        out = drones.shot(hit, lambda w, d: 1.0, 0x763, lambda a, b: True)
        self.assertEqual(out[0][:5], b"\x97" + struct.pack("<I", blade))
        hp, shooter, weapon = struct.unpack_from("<fIH", out[0], 29)
        self.assertEqual((hp, shooter, weapon), (0.0, 0x763, 9107))          # as 22.rep: the owner
        self.assertEqual(out[1][:14], b"\x99\x01" + struct.pack("<III", blade, 1, 0))
        # not someone else's LAWS, not a gun the LAWS does not have
        drones.reset()
        self.setUp()
        self.assertEqual(drones.shot(hit, lambda w, d: 1.0, 0x764, lambda a, b: True), [])
        bad = hit[:9] + struct.pack("<H", 9101) + hit[11:]
        self.assertEqual(drones.shot(bad, lambda w, d: 1.0, 0x763, lambda a, b: True), [])

    def test_the_shooter_is_told_when_it_goes_down(self):
        """Oct 25, a player: no "+points" popup for a downed drone."""
        drones.join(0x768, [(8, 5512, 0x0C1D7400), None, None], now=0.0)
        _all, mine = drones.reserve(0x768, 0, 0, now=1000.0)
        blade = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x768, b"\xa2" + struct.pack("<I", blade) + A2_BODY, 0, now=1000.0)
        hit = bytes.fromhex("978c070000ac0700009323f4fc57c5b6e22c42741af844a6821a3e0cda443fe6091fbf"
                            "03622dbfb3e2e2be9b59163fcb1ecd4500000c24d138d17000")
        hit = hit[:1] + struct.pack("<II", self.obj, blade) + hit[9:]
        downs = []
        out = drones.shot(hit, lambda w, d: 1.0, 0x763, lambda a, b: True,
                          lambda shooter, drone, weapon, by: downs.append((shooter, drone, by)) or [b"\xadX"])
        self.assertEqual(downs, [(0x763, 8, 15)])          # shot by the owner's LAWS (drone 15)
        self.assertEqual(out[-1], b"\xadX")
        self.assertEqual(drones.down_points(8), 100)          # official: a blade, +100
        self.assertEqual(drones.down_points(35), 200)         # a hydra
        self.assertEqual(drones.down_points(1), 50)           # a spy

    def test_laws_takes_100_off_a_big_drone(self):
        """Oct 30 (a player): the Shield drone died to one LAWS hit. Official:
        100 HP a hit (402 of 425 hits); a Storm Shield (1600) took 16."""
        drones.join(0x768, [(11, 5512, 0x0C1D7400), None, None], now=0.0)
        _all, mine = drones.reserve(0x768, 0, 0, now=100000.0)
        shield = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x768, b"\xa2" + struct.pack("<I", shield) + A2_BODY, 0, now=100000.0)
        hit = bytes.fromhex("978c070000ac0700009323f4fc57c5b6e22c42741af844a6821a3e0cda443fe6091fbf"
                            "03622dbfb3e2e2be9b59163fcb1ecd4500000c24d138d17000")
        hit = hit[:1] + struct.pack("<II", self.obj, shield) + hit[9:]
        out = drones.shot(hit, lambda w, d: 1.0, 0x763, lambda a, b: True)
        hp = struct.unpack_from("<f", out[0], 29)[0]
        self.assertEqual(hp, float(drones.DRONES[11][2]) - 100.0)
        self.assertEqual(len(out), 1)                       # still up

    def test_only_the_laws_laser_is_lethal(self):
        """A drone with no gun list of its own (the blade) naming 9107 does
        its damage, not a one-shot (review, Oct 24: a crafted 97 from a UAV
        took a Zeus to 0)."""
        drones.join(0x768, [(8, 5512, 0x0C1D7400), None, None], now=0.0)
        _all, mine = drones.reserve(0x768, 0, 0, now=1000.0)
        blade = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x768, b"\xa2" + struct.pack("<I", blade) + A2_BODY, 0, now=1000.0)
        hit = bytes.fromhex("978c070000ac0700009323f4fc57c5b6e22c42741af844a6821a3e0cda443fe6091fbf"
                            "03622dbfb3e2e2be9b59163fcb1ecd4500000c24d138d17000")
        hit = hit[:1] + struct.pack("<II", blade, self.obj) + hit[9:]
        out = drones.shot(hit, lambda w, d: 1.0, 0x768, lambda a, b: True)
        hp = struct.unpack_from("<f", out[0], 29)[0]
        self.assertGreater(hp, 0.0)

    def test_a_player_whose_id_is_a_drones(self):
        """Entity and object ids overlap after hours: a player's own shot
        is theirs, not the drone's with the same id."""
        drones.join(0x768, [(8, 5512, 0x0C1D7400), None, None], now=0.0)
        _all, mine = drones.reserve(0x768, 0, 0, now=1000.0)
        blade = struct.unpack_from("<I", mine[0], 6)[0]
        drones.call(0x768, b"\xa2" + struct.pack("<I", blade) + A2_BODY, 0, now=1000.0)
        hit = bytes.fromhex("978c070000ac0700009323f4fc57c5b6e22c42741af844a6821a3e0cda443fe6091fbf"
                            "03622dbfb3e2e2be9b59163fcb1ecd4500000c24d138d17000")
        hit = hit[:1] + struct.pack("<II", self.obj, blade) + struct.pack("<H", 1) + hit[11:]
        # player 0x...= the LAWS's id, shooting the blade with a gun (weapon 1)
        out = drones.shot(hit, lambda w, d: 5.0, self.obj, lambda a, b: True)
        self.assertEqual(struct.unpack_from("<I", out[0], 33)[0], self.obj)

    def tearDown(self):
        drones.reset()


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class DroneMessages(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["finished"] = False
        drones.reset()
        kit = mock.patch.object(login_flow, "_recorded_drone_uids", lambda: [None] * 3)     # the recorded player's own drones
        kit.start()
        self.addCleanup(kit.stop)
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"A" * 16, 1)
        self.b = FakeSession(b"B" * 16, 2)
        for s in (self.a, self.b):
            login_flow._match_mode[s.launch_id] = 1
            list(self.handler(s, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        self.pa = matchstate.MATCH.by_launch(self.a.launch_id)

    def test_loadout_drones_and_reserve(self):
        st = drones._P[self.pa.entity]
        self.assertEqual([s["drone"] for s in st["slots"]], [12, 35, 15])   # the recorded kit
        st["cycle"] -= 100000                       # plenty of points
        self.a.pushed.clear(); self.b.pushed.clear()
        list(self.handler(self.a, Frame(0, b"\xd3\x01")))
        self.assertTrue(any(p[:1] == b"\xb5" for p in self.b.pushed))        # others see the tablet
        d3 = next(p for p in self.a.pushed if p[:1] == b"\xd3")
        obj = struct.unpack_from("<I", d3, 6)[0]
        self.a.pushed.clear(); self.b.pushed.clear()
        list(self.handler(self.a, Frame(0, b"\xa2" + struct.pack("<I", obj) + A2_BODY)))
        a1 = next(p for p in self.b.pushed if p[:1] == b"\xa1")
        self.assertEqual(struct.unpack_from("<H", a1, 1)[0], 35)
        # the slot is released once the owner's game has the drone (d1)
        self.assertFalse(any(p[:1] in (b"\xc9", b"\xd3") for p in self.a.pushed))
        self.a.pushed.clear()
        list(self.handler(self.a, Frame(0, b"\xd1" + struct.pack("<I", obj) + bytes(50))))
        self.assertEqual(self.a.pushed[0][:2], b"\xd2\x00")                   # not ready any more
        self.assertEqual(self.a.pushed[1], b"\xd3" + struct.pack("<IBI", self.pa.entity, 1, 0))
        self.assertTrue(any(p[:1] == b"\xc9" for p in self.a.pushed))
        self.a.pushed.clear()
        list(self.handler(self.a, Frame(0, b"\xd1" + struct.pack("<I", obj) + bytes(50))))
        self.assertFalse(any(p[:1] == b"\xd3" for p in self.a.pushed))           # once

    def test_own_drone_end_still_answered_after_the_finish(self):
        """Nov 5, (a player): a Zeus called just before
        the end; the owner's game asked for its end as the final killcam
        began (8f 03 at +12 s), the answer was held back with the rest of
        the fight, and they sat in the Zeus view on the podium. The answer
        goes to the owner alone; the other finished players get nothing."""
        st = drones._P[self.pa.entity]
        st["cycle"] -= 100000
        list(self.handler(self.a, Frame(0, b"\xd3\x00")))                      # slot 0: the Zeus
        d3 = next(p for p in self.a.pushed if p[:1] == b"\xd3")
        obj = struct.unpack_from("<I", d3, 6)[0]
        list(self.handler(self.a, Frame(0, b"\xa2" + struct.pack("<I", obj) + A2_BODY)))
        list(self.handler(self.a, Frame(0, b"\xd1" + struct.pack("<I", obj) + bytes(50))))
        self.assertEqual(drones._OBJ[obj]["drone"], 12)
        for s in (self.a, self.b):
            login_flow._finished.add(s.launch_id)
            self.addCleanup(login_flow._finished.discard, s.launch_id)
        self.a.pushed.clear(); self.b.pushed.clear()
        # the owner's report as it came, with this drone's object
        real = bytes.fromhex("8f1422000003241ccb010800000044000000000000004804000000000000000000"
                             "80be4306deab4500c0b3c4000000000000b44200000000")
        report = real[:1] + struct.pack("<I", obj) + real[5:]
        self.assertEqual(len(report), 56)
        list(self.handler(self.a, Frame(0, report)))
        ends = [m for m in self.a.pushed if m[:1] in (b"\x99", b"\x8f", b"\xb8")]
        self.assertEqual([m[:5] for m in ends], [b"\x99\x01" + struct.pack("<I", obj)[:3], b"\x8f" + struct.pack("<I", obj)])
        self.assertEqual(ends[0][:6], b"\x99\x01" + struct.pack("<I", obj))
        self.assertEqual(struct.unpack_from("<3f", ends[1], 5), (381.0, 5499.7529296875, -1438.0))
        self.assertFalse([m for m in self.b.pushed if m[:1] in (b"\x99", b"\x8f", b"\xb8")])
        self.assertFalse(drones.is_drone_object(obj))

    def test_d1_announces_and_laws_events_reach_everyone(self):
        st = drones._P[self.pa.entity]
        st["cycle"] -= 100000
        list(self.handler(self.a, Frame(0, b"\xd3\x02")))
        d3 = next(p for p in self.a.pushed if p[:1] == b"\xd3")
        obj = struct.unpack_from("<I", d3, 6)[0]
        list(self.handler(self.a, Frame(0, _with_obj(LAWS_A2, obj))))
        self.a.pushed.clear(); self.b.pushed.clear()
        list(self.handler(self.a, Frame(0, _with_obj(LAWS_D1, obj))))
        b1 = [p for p in self.b.pushed if p[:2] == b"\xb1\x03"]
        self.assertEqual(len(b1), 1)
        self.assertEqual(struct.unpack_from("<3h", b1[0], 18), (-2381, -100, 1807))
        # not to the owner: its game has the drone from the a1, and a b1 03
        # builds a second copy that stays in its hands (Oct 25, the ghost)
        self.assertFalse(any(p[:2] == b"\xb1\x03" for p in self.a.pushed))
        self.assertTrue(any(p[:1] == b"\xd3" for p in self.a.pushed))       # its slot is released
        self.a.pushed.clear(); self.b.pushed.clear()
        trig = b"\xf0" + struct.pack("<I", obj) + bytes.fromhex("010000000000000000")
        list(self.handler(self.a, Frame(0, trig)))
        self.assertIn(trig[:10], self.b.pushed)
        self.assertIn(trig[:10], self.a.pushed)
        sub = b"\xf3" + struct.pack("<I", obj) + b"\x03\x00"
        list(self.handler(self.a, Frame(0, sub)))
        self.assertIn(sub, self.b.pushed)
        # someone else's drone object: not passed on
        self.b.pushed.clear()
        list(self.handler(self.b, Frame(0, b"\xf3" + struct.pack("<I", obj) + b"\x04\x00")))
        self.assertNotIn(b"\xf3" + struct.pack("<I", obj) + b"\x04\x00", self.a.pushed)

    def test_a_uav_is_announced_to_everyone_else_only(self):
        """Oct 26: sent to its owner too, the owner's game flew a second
        copy of the UAV (a second d1)."""
        st = drones._P[self.pa.entity]
        st["cycle"] -= 100000
        st["slots"][0] = dict(st["slots"][0], drone=3)          # UAV recon
        list(self.handler(self.a, Frame(0, b"\xd3\x00")))
        d3 = next(p for p in self.a.pushed if p[:1] == b"\xd3")
        obj = struct.unpack_from("<I", d3, 6)[0]
        list(self.handler(self.a, Frame(0, b"\xa2" + struct.pack("<I", obj) + A2_BODY)))
        self.a.pushed.clear(); self.b.pushed.clear()
        d1 = (b"\xd1" + struct.pack("<I", obj) + bytes(26)
              + struct.pack("<3f3f", 12177.99, 4000.0, -11530.2, 0.0, 20.0, 0.0) + bytes(8))
        list(self.handler(self.a, Frame(0, d1)))
        login_flow.bots._STATE["timers"][:] = [(0.0, fn) for _t, fn in login_flow.bots._STATE["timers"]]
        login_flow.bots.run_timers()
        self.assertFalse([p for p in self.a.pushed if p[:2] == b"\xb1\x03"])
        b1 = [p for p in self.b.pushed if p[:2] == b"\xb1\x03"]
        self.assertEqual(len(b1), 1)
        self.assertEqual(struct.unpack_from("<3h", b1[0], 18), (12177, 4000, -11530))

    def tearDown(self):
        drones.reset()


if __name__ == "__main__":
    unittest.main()


class MetalReaper(unittest.TestCase):
    """The Metal Reaper comes down from an Orca carrier, then the player
    drives it (official 40, 49, 50, 67, 87.rep): d3 and a2 call the carrier
    (drone 23, strike layout); as it gets there the owner's game sends a1
    <slot> and the walker's a1 (drone 14) goes out; then
    SwitchControlCharacter 9e. Ours sent the Reaper for the a2: it stood
    there and the game never asked to drive it (Oct 25)."""
    # 40.rep: the recording player (0x7d2, player id 0x60d7d) calls the
    # Reaper in slot 2: C a2 <object> <these 37 bytes>, then 6.6 s later C a1
    A2_BODY = bytes.fromhex("58ed7dc4ad1a94c3d0f866c40000000080e006c000000000e5a0163d058b9933abd37f3f00")
    A1 = bytes.fromhex("a1026f4c7dc400b0df45d0f866c40000000080e006c00000000002a0163d00000000acd37f3f00")
    PID = 0x60D7D

    def setUp(self):
        drones.reset()
        drones.SPEED[0] = 1.0
        drones.join(0x7D2, [None, None, (14, 3011, 0x0D9C36C5)], now=0.0)

    def tearDown(self):
        drones.reset()

    def carrier(self):
        to_all, mine = drones.reserve(0x7D2, 2, 0, now=5000.0)
        self.assertEqual(to_all[0][:8], bytes.fromhex("b5d2070000072923"))   # the Reaper's controller, 9001
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        to_all, mine = drones.call(0x7D2, b"\xa2" + struct.pack("<I", obj) + self.A2_BODY, 0, now=5000.5,
                                   player_id=self.PID)
        # official: a1 1700 <object> <the a2's 36 bytes> <target: the a2's
        # position> f32 0 <player id>
        self.assertEqual(to_all[-1], b"\xa1\x17\x00" + struct.pack("<I", obj) + self.A2_BODY[:36]
                         + self.A2_BODY[:12] + struct.pack("<fI", 0.0, self.PID))
        return obj

    def called(self, now=5007.1):
        carrier = self.carrier()
        mine = drones.activated(0x7D2, b"\xd1" + struct.pack("<I", carrier) + bytes(50))
        # the slot's release: the game's next call for it is an a1 <slot>
        self.assertIn(b"\xd3" + struct.pack("<IBI", 0x7D2, 2, 0), mine)
        to_all, mine = drones.direct_call(0x7D2, self.A1, 0, now=now, player_id=self.PID)
        self.assertEqual(mine, [])
        self.assertEqual(len(to_all), 1)
        a1 = to_all[0]
        obj = struct.unpack_from("<I", a1, 3)[0]
        self.assertNotEqual(obj, carrier)
        # official 40.rep: a10e00f6070000 <the a1's 37 bytes> 11 x 00 0000e144 7d0d0600
        self.assertEqual(a1, b"\xa1\x0e\x00" + struct.pack("<I", obj) + self.A1[2:39] + bytes(11)
                         + bytes.fromhex("0000e144") + struct.pack("<I", self.PID))
        return obj

    def test_the_cycle_starts_again_at_the_drop(self):
        """Nov 10, a player: with the Reaper their last drone, the cycle started
        again at the Orca's d1 and their game never asked for the drop."""
        carrier = self.carrier()
        st = drones._P[0x7D2]
        self.assertTrue(st["used"][2])                       # not restarted while the Orca flies
        self.assertEqual(st["reset_at_drop"][0], 2)
        drones.activated(0x7D2, b"\xd1" + struct.pack("<I", carrier) + bytes(50))
        self.assertTrue(st["used"][2])
        to_all, _mine = drones.direct_call(0x7D2, self.A1, 0, now=5007.1, player_id=self.PID)
        self.assertEqual(to_all[0][:3], b"\xa1\x0e\x00")    # the Reaper
        self.assertEqual(st["used"], [False] * 3)            # now it starts again
        self.assertNotIn("reset_at_drop", st)

    def test_the_cycle_starts_again_if_the_carrier_never_drops(self):
        self.carrier()
        st = drones._P[0x7D2]
        drones.tick(0x7D2, 0, now=5000.5 + drones.DROP_WAIT - 1)
        self.assertTrue(st["used"][2])
        drones.tick(0x7D2, 0, now=5000.5 + drones.DROP_WAIT + 1)
        self.assertEqual(st["used"], [False] * 3)
        self.assertNotIn("reset_at_drop", st)

    def test_the_carrier_is_announced_as_drone_23(self):
        carrier = self.carrier()
        d1 = (b"\xd1" + struct.pack("<I", carrier) + bytes(26)
              + struct.pack("<3f3f", -29409.0, 7158.0, -923.0, 0.0, -90.0, 0.0))
        b1 = drones.announce_active(0x7D2, d1)[0]
        self.assertEqual(b1[:6], bytes.fromhex("b1031700ffff"))       # official: drone 23, item ffff
        self.assertEqual(struct.unpack_from("<Q", b1, 6)[0], 0x0D9C36C5)

    def test_the_walker_comes_when_the_carrier_drops_it(self):
        obj = self.called()
        mine = drones.activated(0x7D2, b"\xd1" + struct.pack("<I", obj) + bytes(50))
        self.assertTrue(mine)
        self.assertFalse([m for m in mine if m[:1] == b"\xd3"])        # nothing was reserved
        self.assertEqual(mine[0], b"\xd2\x00" + struct.pack("<I", self.PID) + bytes(3))   # not ready now
        self.assertTrue(all(m[:1] == b"\xc9" for m in mine[1:]))
        d1 = b"\xd1" + struct.pack("<I", obj) + bytes(26) + struct.pack("<3f3f", -1013.0, 7158.0, -923.0, 0, 0, 0)
        b1 = drones.announce_active(0x7D2, d1)[0]
        self.assertEqual(b1[:6], bytes.fromhex("b1030e00c615"))       # official: drone 14, item 5574
        # one walker per carrier
        self.assertEqual(drones.direct_call(0x7D2, self.A1, 0, now=5008.0), ([], []))

    def test_the_switch_back_echo_waits_for_the_d1(self):
        """Nov 8 (m55): official, all 16 carriers called by the recording
        player: the caller's f0 1 / f0 0 / 85 00 1404 echoes reached its game
        after the d3 that answered its d1. Ours echoed the 85 between the a1
        and the d1, and the owner's game built the carrier twice."""
        carrier = self.carrier()
        echo = [b"\x85" + struct.pack("<I", 0x7D2) + bytes.fromhex("001404000000")]
        self.assertTrue(drones.hold_own_echo(0x7D2, echo, now=5000.6))
        self.assertFalse(drones.hold_own_echo(0x7D2, echo, now=5000.7))      # once per call
        mine = drones.activated(0x7D2, b"\xd1" + struct.pack("<I", carrier) + bytes(50))
        ops = [m[:1] for m in mine]
        d3 = ops.index(b"\xd3")
        self.assertEqual(mine[d3 + 1], b"\xf0" + struct.pack("<IBI", 0x7D2, 1, 0))
        self.assertEqual(mine[d3 + 2], b"\xf0" + struct.pack("<IBI", 0x7D2, 0, 0))
        self.assertEqual(mine[-1], echo[0])                                   # the switch back, last

    def test_the_d3_with_the_a1_when_asked(self):
        """Nov 9 (m55 trial, "carrier_after_with_a1"): official, the d3 and
        the rest reached the owner with the a1 (0-5 ms, 18 of 18 Orcas)."""
        carrier = self.carrier()
        now = drones.release_with_a1(0x7D2, carrier)
        ops = [m[:1] for m in now]
        d3 = ops.index(b"\xd3")
        self.assertEqual(now[d3 + 1], b"\xf0" + struct.pack("<IBI", 0x7D2, 1, 0))
        self.assertEqual(now[d3 + 2], b"\xf0" + struct.pack("<IBI", 0x7D2, 0, 0))
        self.assertIn(b"\xc9", ops)
        # nothing left for the d1, and the switch-back echo isn't held
        self.assertEqual(drones.activated(0x7D2, b"\xd1" + struct.pack("<I", carrier) + bytes(50)), [])
        echo = [b"\x85" + struct.pack("<I", 0x7D2) + bytes.fromhex("001404000000")]
        self.assertFalse(drones.hold_own_echo(0x7D2, echo, now=5000.6))
        self.assertEqual(drones.release_with_a1(0x7D2, carrier), [])          # once
        self.assertEqual(drones.release_with_a1(0x7D3, carrier), [])          # owner only

    def test_the_echo_goes_anyway_without_a_d1(self):
        self.carrier()
        echo = [b"\x85" + struct.pack("<I", 0x7D2) + bytes.fromhex("001404000000")]
        self.assertTrue(drones.hold_own_echo(0x7D2, echo, now=5000.6))
        late = drones.tick(0x7D2, 0, now=5000.5 + drones.ACTIVE_WAIT + 0.1)
        self.assertIn(echo[0], late)

    def test_the_tablet_trigger_echo_goes_after_the_a1_and_d3(self):
        """Nov 10, a player on the test server ("It never drops"): their game built
        each Orca twice. Ours echoed their f3 03 / f0 1 / f0 0 at once, before
        the a1, and f0 1 / f0 0 again after the d3; official, once, after the
        d3 (21 of 21 own Orca calls)."""
        ent = struct.pack("<I", 0x7D2)
        to_all, mine = drones.reserve(0x7D2, 2, 0, now=5000.0)
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        fire = [b"\xf3" + ent + b"\x03\x00", b"\xf0" + ent + struct.pack("<BI", 1, 0),
                b"\xf0" + ent + struct.pack("<BI", 0, 0)]
        self.assertFalse(drones.hold_carrier_echo(0x7D2, b"\xf3" + ent + b"\x12\x00", now=5000.1))  # tablet up
        for m in fire:
            self.assertTrue(drones.hold_carrier_echo(0x7D2, m, now=5000.4))
        drones.call(0x7D2, b"\xa2" + struct.pack("<I", obj) + self.A2_BODY, 0, now=5000.5, player_id=self.PID)
        later = b"\xf3" + ent + b"\x12\x00"
        self.assertTrue(drones.hold_carrier_echo(0x7D2, later, now=5000.51))  # after the a2: waits for the d1
        echo = [b"\x85" + ent + bytes.fromhex("001404000000")]
        self.assertTrue(drones.hold_own_echo(0x7D2, echo, now=5000.52))
        mine = drones.activated(0x7D2, b"\xd1" + struct.pack("<I", obj) + bytes(50))
        d3 = [m[:1] for m in mine].index(b"\xd3")
        self.assertEqual(mine[d3 + 1:d3 + 4], fire)
        self.assertEqual(sum(1 for m in mine if m[:1] == b"\xf0"), 2)        # the trigger once
        self.assertIn(later, mine)
        self.assertEqual(mine[-1], echo[0])

    def test_a_held_trigger_with_no_call_goes_out(self):
        ent = struct.pack("<I", 0x7D2)
        drones.reserve(0x7D2, 2, 0, now=5000.0)
        f0 = b"\xf0" + ent + struct.pack("<BI", 1, 0)
        self.assertTrue(drones.hold_carrier_echo(0x7D2, f0, now=5000.4))
        self.assertNotIn(f0, drones.tick(0x7D2, 0, now=5000.5))
        self.assertIn(f0, drones.tick(0x7D2, 0, now=5000.4 + drones.CARRIER_FIRE_HOLD + 0.05))
        # long after the reservation, guns' echoes go at once
        self.assertFalse(drones.hold_carrier_echo(0x7D2, f0, now=5000.0 + drones.RESERVE_HOLD + 1))

    def test_other_drones_echo_at_once(self):
        self.assertFalse(drones.hold_own_echo(0x7D2, [b"\x85"], now=1.0))     # nothing called
        drones.join(0x7D3, [(8, 3001, 0x10)], now=0.0)
        drones.SPEED[0] = 1.0
        drones.reserve(0x7D3, 0, 0, now=5000.0)
        self.assertFalse(drones.hold_carrier_echo(0x7D3, b"\xf0" + struct.pack("<IBI", 0x7D3, 1, 0), now=5000.4))

    def test_a_drop_long_after_the_call_is_not_taken(self):
        self.carrier()
        self.assertEqual(drones.direct_call(0x7D2, self.A1, 0, now=5000.5 + drones.DROP_WAIT + 1), ([], []))

    def test_a_call_with_no_reservation_sends_the_carrier(self):
        # a game that never got its d3 answer calls with a1 <slot>
        to_all, mine = drones.direct_call(0x7D2, self.A1, 0, now=5000.0, player_id=self.PID)
        self.assertEqual(to_all[-1][:3], b"\xa1\x17\x00")
        self.assertEqual(to_all[-1][43:55], self.A1[2:14])              # it flies to that point

    def test_in_and_out(self):
        obj = self.called()
        self.assertEqual(drones.switch_control(0x7D3, b"\x9e" + struct.pack("<I", obj)), [])   # not theirs
        into = drones.switch_control(0x7D2, b"\x9e" + struct.pack("<I", obj), now=5009.0)
        self.assertEqual(into, [b"\x9e" + struct.pack("<II", 0x7D2, obj)])
        back = drones.switch_control(0x7D2, b"\x9e" + struct.pack("<I", 0x7D2))
        # a walker its driver leaves blows up first (Nov 10; official:
        # every walker drive ended 99 01 + 8f, then 9e)
        self.assertEqual(back[0][:6], b"\x99\x01" + struct.pack("<I", obj))
        self.assertEqual(back[-1], b"\x9e" + struct.pack("<II", obj, 0x7D2))
        self.assertEqual(drones.switch_control(0x7D2, b"\x9e" + struct.pack("<I", 0x7D2)), [])  # once

    def test_control_comes_back_when_it_is_destroyed_or_its_time_is_up(self):
        obj = self.called(now=5007.0)
        drones.switch_control(0x7D2, b"\x9e" + struct.pack("<I", obj), now=5009.0)
        self.assertEqual(drones.control_timeouts(now=5017.0), [])
        self.assertEqual(drones.control_timeouts(now=5007.0 + 30.0 + drones.CONTROL_GRACE + 0.1),
                         [b"\x9e" + struct.pack("<II", obj, 0x7D2)])
        drones.switch_control(0x7D2, b"\x9e" + struct.pack("<I", obj), now=5010.0)
        gone = drones.object_activate(b"\x8f" + struct.pack("<IB", obj, 3) + bytes(30))
        self.assertEqual(gone[0], b"\x9e" + struct.pack("<II", obj, 0x7D2))
        self.assertEqual(gone[1][:1], b"\xb8")


class MetalReaperEnds(MetalReaper):
    """Oct 27, a player's report. The owner's game never reports a walker's end; the official
    server ended it 30.0 s after its a1 (68 of 68): 99 01, 8f <mech> <its
    last place> <HP left>, then 9e back to the driver."""

    def test_leaving_it_blows_it_up(self):
        """Nov 10, a player's report"""
        obj = self.called(now=5007.0)
        drones.switch_control(0x7D2, b"\x9e" + struct.pack("<I", obj), now=5009.0)
        drones._OBJ[obj]["last12"] = struct.pack("<3h3h", 2239, 152, -1398, 0, 16384, 0)
        drones._OBJ[obj]["hp"] = 230.0
        out = drones.switch_control(0x7D2, b"\x9e" + struct.pack("<I", 0x7D2), now=5012.0)
        self.assertEqual(out[0][:6], b"\x99\x01" + struct.pack("<I", obj))
        self.assertEqual(out[1][:5], b"\x8f" + struct.pack("<I", obj))
        self.assertEqual(out[-1], b"\x9e" + struct.pack("<II", obj, 0x7D2))
        self.assertNotIn(obj, drones._OBJ)
        # no way back in, and its time running out later sends nothing more
        self.assertEqual(drones.switch_control(0x7D2, b"\x9e" + struct.pack("<I", obj), now=5014.0), [])
        self.assertEqual(drones.duration_ends(now=5007.0 + 31.0), [])

    def test_its_time_is_up(self):
        obj = self.called(now=5007.0)
        drones.switch_control(0x7D2, b"\x9e" + struct.pack("<I", obj), now=5009.0)
        drones._OBJ[obj]["last12"] = struct.pack("<3h3h", 2239, 152, -1398, 0, 16384, 0)
        drones._OBJ[obj]["hp"] = 230.0
        self.assertEqual(drones.duration_ends(now=5007.0 + 29.9), [])
        out = drones.duration_ends(now=5007.0 + 30.05)
        self.assertEqual([m[:1] for m in out], [b"\x99", b"\x8f", b"\x9e"])
        self.assertEqual(out[0][:6], b"\x99\x01" + struct.pack("<I", obj))
        x, y, z, rp, ry, rr, hp, tail = struct.unpack_from("<3f3ffB", out[1], 5)
        self.assertEqual((x, y, z, round(ry), hp, tail, len(out[1])), (2239.0, 152.0, -1398.0, 90, 230.0, 0, 34))
        self.assertEqual(out[2], b"\x9e" + struct.pack("<II", obj, 0x7D2))
        self.assertEqual(drones.duration_ends(now=5100.0), [])            # once
        self.assertFalse(drones.is_drone_object(obj))

    def test_other_drones_wait_for_their_owner(self):
        # until 8 s past their time (Oct 31: a LAWS whose end never
        # came stayed for the rest of the match; see test_drone_overdue)
        drones._OBJ[0x7777] = {"owner": 0x7D2, "slot": 0, "drone": 15, "called": True, "called_at": 0.0}
        self.assertEqual(drones.duration_ends(now=60.0 + drones.OVERDUE_SECONDS - 0.5), [])
        self.assertEqual(len(drones.duration_ends(now=60.0 + drones.OVERDUE_SECONDS + 0.5)), 2)


class Escort(unittest.TestCase):
    """The Escort Drone back (Oct 26 evening, the owner): its states are echoed
    once a step, as official (every game asks ~7 times until the echo)."""

    def setUp(self):
        drones.reset()
        drones.join(0x501, [(13, 5538, 0x0C1D7500), None, None], now=0.0)
        drones._OBJ[0x7001] = {"owner": 0x501, "slot": 0, "drone": 13, "called": True}

    def test_each_step_once(self):
        ask = b"\x99\x01" + struct.pack("<II", 0x7001, 6)
        self.assertEqual(len(drones.object_state(ask)), 1)
        self.assertEqual(drones.object_state(ask), [])
        self.assertEqual(drones.object_state(ask), [])
        self.assertEqual(len(drones.object_state(b"\x99\x01" + struct.pack("<II", 0x7001, 3))), 1)
        self.assertEqual(len(drones.object_state(ask)), 1)

    def test_the_owner_gets_its_field_object(self):
        self.assertTrue(drones.owner_sees_field_object(b"\xb1" + struct.pack("<I", 0x7001)))

    def test_other_drones_unchanged(self):
        drones._OBJ[0x7002] = {"owner": 0x501, "slot": 0, "drone": 1, "called": True}
        ask = b"\x99\x01" + struct.pack("<II", 0x7002, 4)
        self.assertEqual(len(drones.object_state(ask)), 1)
        self.assertEqual(len(drones.object_state(ask)), 1)
