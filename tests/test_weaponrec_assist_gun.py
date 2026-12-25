# SPDX-License-Identifier: AGPL-3.0-only
"""Weapon Records: an assist made with the Ballistic Shield's handgun goes on the shield's record, like
its kills and deaths (Records > Weapons lists the shield, 209, not its handgun, 210: block word 18 = item +0xa8)."""
from pathlib import Path
import sys
import unittest
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import weaponrec as wr  # noqa: E402


class AssistGun(unittest.TestCase):
    def test_shield_assist(self):
        wr.drop(7); wr.drop(8); wr.drop(9)
        aids = {1: 7, 2: 8, 3: 9}
        hands = {2: lf.SHIELD_PISTOL, 3: 10}
        with mock.patch.object(lf, "_aid_of_entity", lambda e: aids.get(e)), \
                mock.patch.object(lf, "_gun_in_hand", lambda e: hands.get(e)):
            lf._record_kill(victim=2, killer=1, weapon=10, headshot=False, helpers=[3])
            lf._record_kill(victim=1, killer=3, weapon=10, headshot=False, helpers=[2])
        got = wr.take(8)
        self.assertEqual(got.get(str(lf.SHIELD_GUN), {}).get("assists"), 1)
        self.assertNotIn(str(lf.SHIELD_PISTOL), got)
        self.assertEqual(got[str(lf.SHIELD_GUN)]["deaths"], 1)
        wr.drop(7); wr.drop(9)


if __name__ == "__main__":
    unittest.main()
