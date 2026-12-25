# SPDX-License-Identifier: AGPL-3.0-only
"""Boxes taken out of the daily login calendar (Nov 18, the owner:
drop the Costume Box, which always pays 5,000 GP). The running cycle keeps its
draw; from cycle 1 (Nov 30) on the box is never drawn."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as pg  # noqa: E402

COSTUME_BOX = 95333001


def old_draw(cycle):
    """the draw before Nov 18 (every pool box, every cycle)"""
    days = [i + 1 for i, g in enumerate(pg.LOGIN_CALENDAR_BOXES) if g is pg.BOX_DAY]
    picks = random.Random(f"ironsight-login-calendar-{int(cycle)}").sample(sorted(pg.LOGIN_BOX_POOL), len(days))
    return dict(zip(days, picks))


class Dropped(unittest.TestCase):
    def test_the_running_cycle_keeps_its_boxes(self):
        self.assertEqual(pg.login_cycle_boxes(0), old_draw(0))

    def test_cycle_one_had_it_and_later_cycles_never_draw_it(self):
        self.assertEqual(old_draw(1).get(17), COSTUME_BOX)        # what the board card said
        for cycle in range(1, 60):
            boxes = pg.login_cycle_boxes(cycle)
            self.assertNotIn(COSTUME_BOX, boxes.values(), cycle)
            self.assertEqual(len(set(boxes.values())), 13)        # still no box twice
            self.assertTrue(set(boxes.values()) <= set(pg.LOGIN_BOX_POOL))

    def test_the_pool_for_a_cycle(self):
        self.assertIn(COSTUME_BOX, pg.login_box_pool(0))
        self.assertNotIn(COSTUME_BOX, pg.login_box_pool(1))
        self.assertEqual(len(pg.login_box_pool(1)), len(pg.LOGIN_BOX_POOL) - 1)


if __name__ == "__main__":
    unittest.main()
