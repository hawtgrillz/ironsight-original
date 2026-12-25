# SPDX-License-Identifier: AGPL-3.0-only
"""A bot on its route's first leg goes on along it (Dec 18; "bot_on_leg_start", default off).

The headless smoke sweep found Melee and Boxing on Observatory stalling: a knife bot
works its route out every tick, and on a leg the official players took over a railing (238 -> 456) the line to the
leg's end is never walk-clear, so _from_here kept the start point and the bot turned back to it, 45 cm off it for
good. With the setting, 8 Melee rounds on Observatory had no frozen bots (6 of 8 before) and half again the kills."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

NODES = [[610.0, 713.0, 480.0], [353.0, 579.0, 483.0], [133.0, 403.0, 380.0]]   # Observatory 238 -> 456 -> 201


class Railing:
    """A 3D grid with a railing on every line (nothing is walk-clear)."""

    def clear(self, *_a, **_k):
        return False


class FromHere(unittest.TestCase):
    def setUp(self):
        saved_nav, saved = dict(bots._NAV), {k: bots._STATE.get(k) for k in ("sight3d", "on_leg_start",
                                                                              "walk_clear_start")}
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved_nav)))
        self.addCleanup(lambda: [bots._STATE.__setitem__(k, v) for k, v in saved.items()])
        bots._NAV.update(nodes=NODES, edges=[[1], [0, 2], [1]])
        bots._STATE["sight3d"] = Railing()
        bots._STATE["walk_clear_start"] = True

    def test_on_the_first_leg_it_goes_on(self):
        bots._STATE["on_leg_start"] = True
        self.assertEqual(bots._from_here([565.0, 713.0, 481.0], [0, 1, 2]), [1, 2])    # 45 cm along the leg

    def test_off_as_before(self):
        bots._STATE["on_leg_start"] = False
        self.assertEqual(bots._from_here([565.0, 713.0, 481.0], [0, 1, 2]), [0, 1, 2])

    def test_not_on_the_leg_it_goes_to_the_start(self):
        bots._STATE["on_leg_start"] = True
        self.assertEqual(bots._from_here([700.0, 713.0, 480.0], [0, 1, 2]), [0, 1, 2])   # behind the start point
        self.assertEqual(bots._from_here([500.0, 713.0, 700.0], [0, 1, 2]), [0, 1, 2])   # 2 m off its line
        self.assertEqual(bots._from_here([480.0, 300.0, 481.0], [0, 1, 2]), [0, 1, 2])   # far under it

    def test_the_setting(self):
        state, extras = dict(bots._STATE), dict(bots.EXTRAS)       # set_extras sets much else: all put back after
        self.addCleanup(lambda: (bots._STATE.update(state), bots.EXTRAS.clear(), bots.EXTRAS.update(extras)))
        bots.set_extras({"bot_on_leg_start": True})
        self.assertTrue(bots._STATE["on_leg_start"])
        bots.set_extras({})
        self.assertFalse(bots._STATE["on_leg_start"])


if __name__ == "__main__":
    unittest.main()
