# SPDX-License-Identifier: AGPL-3.0-only
"""Tower, Outpost and Rust from their own level files (map_tower.wpg, map_outpost.wpg, map_rust.wpg from the game's
install, Dec 17).

Search and Destroy: Outpost had only site B for the bots (snd_maps.json); its level gives site A: beside the desk at
snd_tar_a (1.4 m west, as official plant spots stand 1.4-2.3 m from their desks), on the floor of the bombsite_a box.
Every stored plant spot on the three maps lies inside the level's own bomb-site box (the boxes are copied here from
the .bsn nodes: centre, rotation in degrees, scale; a trigger box is scale x 1 m, centred; world = pos + (v * scale)
@ (Rx Ry Rz), tools/bsn.py).

Secure Point: the zones scp_maps.json has for the three maps are exactly the level's scp_a/b/c. Tower and Rust get
the between-rounds reset every plain-outline map's official Secure Point sent: the same 39 rows on Observatory,
Skypark, Haruyama, Paloo and Gas Station; their trigger files have no round-start chain (tower.trg: the turning
centre runs only from its F button; rust.trg is empty). Their respawns still come from Team Deathmatch's points:
the level has no Secure Point respawn points, only recordings would."""
import json
import math
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import hazards, scp, snd  # noqa: E402

HERE = Path(__file__).resolve().parents[1] / "sightline_dev"
START_SCP = "c4c02348e414019394"

# .bsn nodes bombsite_a / bombsite_b: centre, rotation (x, y, z degrees), scale
BOXES = {
    "1011": {"a": ((-1286.4, 441.0, 1383.0), (0.0, 0.0, 0.0), (3.6, 1.0, 4.0)),
             "b": ((4163.0, -112.0, 2225.0), (180.0, -85.0, 180.0), (3.6, 1.0, 4.0))},
    "1022": {"a": ((-3649.6, 647.0, 877.0), (0.0, 0.0, 0.0), (3.6, 1.0, 4.0)),
             "b": ((775.0, 1266.8, -525.0), (0.0, 90.0, 0.0), (3.6, 1.0, 4.0))},
    "1019": {"a": ((-2795.0, 40.0, -3235.0), (0.0, 90.0, 0.0), (3.6, 1.0, 4.0)),
             "b": ((1050.0, 40.0, -3172.0), (0.0, 0.0, 0.0), (3.6, 1.0, 4.0))},
}
# .bsn nodes scp_a / scp_b / scp_c (centre)
ZONES = {"1011": {"a": (-3883.1, 92.6, 247.8), "b": (-684.5, 472.6, -138.9), "c": (2969.2, -4.4, -434.2)},
         "1022": {"a": (3263.2, 1280.0, -2742.0), "b": (-1642.6, 681.0, 1749.1), "c": (-2713.4, 799.2, 3226.4)},
         "1019": {"a": (-3800.0, -84.0, 23.0), "b": (-947.0, -147.0, 16.0), "c": (2443.0, -158.0, -11.0)}}


def _mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _rot(ax, ay, az):
    a, b, c = (math.radians(v) for v in (ax, ay, az))
    rx = [[1, 0, 0], [0, math.cos(a), math.sin(a)], [0, -math.sin(a), math.cos(a)]]
    ry = [[math.cos(b), 0, -math.sin(b)], [0, 1, 0], [math.sin(b), 0, math.cos(b)]]
    rz = [[math.cos(c), math.sin(c), 0], [-math.sin(c), math.cos(c), 0], [0, 0, 1]]
    return _mul(_mul(rx, ry), rz)


def box_local(p, box):
    """p in the box's own frame, in box sizes (inside = every coordinate within +-0.5)."""
    pos, rot, scale = box
    m = _rot(*rot)                              # orthonormal: its inverse is its transpose
    d = [p[i] - pos[i] for i in range(3)]
    v = [sum(d[k] * m[j][k] for k in range(3)) for j in range(3)]
    return [v[i] / (scale[i] * 100.0) for i in range(3)]


class SearchAndDestroySites(unittest.TestCase):
    def test_outpost_has_both_sites(self):
        sites = snd.SND_MAPS["1011"]["sites"]
        self.assertEqual(sites["a"], [-1424, 401, 1359])        # beside snd_tar_a's desk
        self.assertIn("b", sites)
        self.assertEqual(set(snd.MAP_TRIGGERS["1011"]), {"a", "b"})   # the game's plant chains for both were there

    def test_every_plant_spot_is_in_its_levels_box(self):
        for m, boxes in BOXES.items():
            for site, box in boxes.items():
                with self.subTest(map=m, site=site):
                    loc = box_local(snd.SND_MAPS[m]["sites"][site], box)
                    self.assertTrue(all(abs(v) <= 0.5 for v in loc), loc)

    def test_outpost_a_stands_beside_its_desk(self):
        p = snd.SND_MAPS["1011"]["sites"]["a"]
        desk = min(hazards.desks(1011), key=lambda b: math.hypot(b.pos[0] - p[0], b.pos[2] - p[2]))
        self.assertFalse(desk.inside((p[0], p[1] + 50, p[2])))
        self.assertLess(math.hypot(desk.pos[0] - p[0], desk.pos[2] - p[2]), 300)

    def test_outpost_sites_reachable_and_on_the_defenders_side(self):
        nav = json.loads((HERE / "map_nav.json").read_text())["outpost"]["nodes"]
        m = snd.SND_MAPS["1011"]
        att, dfn = m["spawns"]["0"]["0"][0], m["spawns"]["0"]["1"][0]
        for site, p in m["sites"].items():
            with self.subTest(site=site):
                self.assertLessEqual(min(math.dist(p, n[:3]) for n in nav), snd.BOT_PLANT_RADIUS)
                self.assertLess(math.hypot(p[0] - dfn[0], p[2] - dfn[2]), math.hypot(p[0] - att[0], p[2] - att[2]))

    def test_bots_can_pick_site_a(self):
        with mock.patch.dict(snd.S, {"map": "1011"}):
            self.assertEqual(set(snd._sites()), {"a", "b"})


class SecurePointFromTheLevel(unittest.TestCase):
    def test_zones_are_the_levels(self):
        for m, zones in ZONES.items():
            for k, p in zones.items():
                with self.subTest(map=m, zone=k):
                    self.assertEqual(tuple(scp.SCP_MAPS[m]["zones"][k]["pos"]), p)

    def test_tower_and_rust_reset_between_rounds(self):
        generic = [h for h in scp.SCP_MAPS["1027"]["round_reset"] if not h.startswith(START_SCP)]
        self.assertEqual(len(generic), 39)
        for m in ("1004", "1005", "1025", "1028"):            # the same rows on every plain-outline map
            self.assertEqual([h for h in scp.SCP_MAPS[m]["round_reset"] if not h.startswith(START_SCP)], generic)
        for m in ("1019", "1022"):
            with self.subTest(map=m), mock.patch.dict(scp.S, {"map": m}):
                rows = scp.round_reset()
                self.assertEqual(rows, [bytes.fromhex(h) for h in generic])
                self.assertFalse([r for r in rows if r[1:9] == scp.START_SCP_KEY])   # markers() sends it

    def test_respawns_still_team_deathmatchs(self):
        for m in ("1019", "1022"):
            self.assertFalse(scp.SCP_MAPS[m].get("spawns"))    # needs an official recording


if __name__ == "__main__":
    unittest.main()
