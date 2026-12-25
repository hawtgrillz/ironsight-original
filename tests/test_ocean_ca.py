# SPDX-License-Identifier: AGPL-3.0-only
"""ocean_ca: Oceanfront's late-join CA, built as the official server's."""
from pathlib import Path
import json
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import ocean_ca  # noqa: E402

TAPE = (json.load(open(Path(ocean_ca.__file__).with_name("map_ambient.json"), encoding="utf-8"))
        .get(str(ocean_ca.MAP)) or {}).get("events") or []
TR_BLOCK = ("00e069a422384b80", "00f069a422384b80")
BR_BL_1 = ("00b069e412905180", "00c069e412905180")
BR_BL_2 = ("00d069e412905180", "00e069e412905180")


@unittest.skipUnless(ocean_ca.DATA and TAPE, "no Oceanfront CA data or tape")
class OceanJoinCA(unittest.TestCase):
    def ca(self, t, bomb=False):
        return ocean_ca.parse(ocean_ca.build(t, TAPE, bomb))

    def test_none_before_the_round_or_in_a_bomb_mode(self):
        self.assertEqual(ocean_ca.build(0.0, TAPE), b"")
        self.assertEqual(ocean_ca.build(-3.0, TAPE), b"")
        self.assertEqual(ocean_ca.build(100.0, TAPE, bomb_mode=True), b"")

    def test_the_whole_message_parses_to_the_last_byte(self):
        for t in (1.0, 30.0, 45.0, 60.0, 70.0, 80.0, 150.0, 190.0, 600.0):
            ocean_ca.parse(ocean_ca.build(t, TAPE))     # raises on bytes left over

    def test_the_ship_and_crane_runs_while_they_play(self):
        s1, _s2, _s3 = self.ca(57.26)
        runs = {name: frame for _k, _slot, name, frame, _f in s1 if name}
        # as an official late join (a player 52): 1717.77 frames, both runs
        self.assertAlmostEqual(runs["run_ani_start_anima2"], 57.26 * 30, places=1)
        self.assertAlmostEqual(runs["run_ani_start_ani2ma1"], 57.26 * 30, places=1)
        s1, _s2, _s3 = self.ca(155.5)
        self.assertEqual([n for _k, _s, n, *_ in s1 if n], ["run_ani_start_ani2ma1"])
        s1, _s2, _s3 = self.ca(190.0)
        self.assertEqual([n for _k, _s, n, *_ in s1 if n], [])
        self.assertEqual(len([x for x in s1 if not x[2]]), 7)     # the looping tracks, always

    def test_placed_objects_once_the_ship_has_docked(self):
        self.assertEqual(self.ca(60.0)[1], [])
        self.assertEqual(len(self.ca(80.0)[1]), 15)
        s2 = self.ca(190.0)[1]
        self.assertEqual(len(s2), 16)
        self.assertIn(("00d2006403108293", 1), s2)                 # the crane's run done

    def test_an_ended_run_goes_as_a_run_at_its_end(self):
        """The S2 record of an ended run asks the clip for its length; not loaded yet = 0 = it plays once more."""
        gate, ship = "0000009ba6915160", "00d2006403108293"
        frames = {gate: 2190, ship: 5551}                          # lockgate.bea, oceanship.bea
        for t in (1.0, 72.9, 72.98, 73.5, 100.0, 184.95, 185.02, 200.0, 900.0):
            s1, s2, _s3 = ocean_ca.parse(ocean_ca.build(t, TAPE, ended_as_runs=True))
            at = {k: f for k, _slot, n, f, _x in s1 if n}
            self.assertEqual(set(at), {gate, ship}, t)              # both always, each once
            self.assertEqual(len(s1), 9)
            self.assertFalse({k for k, _ in s2} & {gate, ship}, t)  # S2 comes after S1 and would undo it
            for k, n in frames.items():
                self.assertLess(at[k], n - 1)
                self.assertAlmostEqual(at[k], min(t * 30, n - 1), delta=6)
            self.assertEqual(len(s2), 14 if t >= 72.98 else 0)
        # up to the lock gate's end, and in everything but these two, the message is as before
        self.assertEqual(ocean_ca.build(50.0, TAPE, ended_as_runs=True), ocean_ca.build(50.0, TAPE))
        self.assertEqual(ocean_ca.parse(ocean_ca.build(300.0, TAPE, ended_as_runs=True))[2], self.ca(300.0)[2])

    def test_blockers_follow_the_rounds_own_on_off_events(self):
        s3 = dict(self.ca(30.0)[2])
        self.assertEqual([s3.get(k) for k in TR_BLOCK], [0, 0])     # start_hide at 0 s
        self.assertNotIn(BR_BL_1[0], s3)
        s3 = dict(self.ca(45.0)[2])
        self.assertEqual([s3.get(k) for k in BR_BL_1], [0, 0])      # br_bl_1off at 41.05 s
        self.assertNotIn(BR_BL_2[0], s3)
        s3 = dict(self.ca(70.0)[2])
        self.assertEqual([s3.get(k) for k in TR_BLOCK], [1, 1])     # tr_blockon at 66.99 s
        self.assertEqual([s3.get(k) for k in BR_BL_2], [0, 0])
        self.assertEqual(len(s3), 12)
        for k in ocean_ca.DATA["s3_base"]:
            self.assertEqual(s3[k], 0)                               # bomb sites off

    def test_matches_an_official_late_join_byte_for_byte_after_the_loops(self):
        # A player 84 (Oceanfront, 155.5 s in): S2 and S3 as official
        ca = ocean_ca.build(155.5, TAPE)
        o = 1
        n = struct.unpack_from("<H", ca, o)[0]
        self.assertEqual(n, 8)                                       # 7 loops + the crane's run
        _s1, s2, s3 = ocean_ca.parse(ca)
        self.assertEqual(sorted(k for k, _ in s2), sorted(bytes.fromhex(h)[:8].hex() for h in ocean_ca.DATA["s2_docked"]))


if __name__ == "__main__":
    unittest.main()
