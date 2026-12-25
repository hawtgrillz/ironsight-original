# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 28, a player (Cyborg): a Cyborg human
has the role's drones (cyborg.HUMAN_DRONES) at every respawn too, and a block with more drone slots still shows them."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

cyborg = lf.cyborg
OWN = [(5, 0xFFFF, 0), (6, 0xFFFF, 0), (7, 0xFFFF, 0)]


class CyborgDrones(unittest.TestCase):
    def patch(self, on=True, human=True, settings=None):
        for name, value in (("_cyborg_on", lambda mode: on), ("_cyborg_loot_on", lambda: True),
                            ("_account_mode", lambda aid: 54),
                            ("match_settings", lambda: dict(settings or {}))):
            p = mock.patch.object(lf, name, value)
            p.start()
            self.addCleanup(p.stop)
        for name, value in (("active", lambda: on), ("is_cyborg", lambda key: not human)):
            p = mock.patch.object(cyborg, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_human_gets_the_roles_drones_on_respawn(self):
        self.patch()
        got = []
        with mock.patch.object(lf, "apply_equips", lambda d, aid: {"drones": list(OWN)}), \
                mock.patch.object(lf, "_recorded_block", lambda: {}), \
                mock.patch.object(lf, "_perks_of", lambda aid: []), \
                mock.patch.object(lf.drones, "refresh", lambda ent, refs, rates=None: got.append(refs) or False):
            lf._drone_refresh(0x401, 77)
        self.assertEqual(got, [[tuple(r) for r in cyborg.HUMAN_DRONES]])

    def test_cyborg_and_other_modes_keep_theirs(self):
        self.patch(human=False)
        self.assertEqual(lf._cyborg_drones(77, OWN, respawn=True), OWN)
        self.patch(on=False)
        self.assertEqual(lf._cyborg_drones(77, OWN, respawn=True), OWN)

    def test_setting_off(self):
        self.patch(settings={"cyborg_respawn_drones": False})
        self.assertEqual(lf._cyborg_drones(77, OWN, respawn=True), OWN)
        self.assertEqual(lf._cyborg_drones(77, OWN), [tuple(r) for r in cyborg.HUMAN_DRONES])

    def test_block_with_four_slots(self):
        d = {"weapons": [None] * 13, "drones": OWN + [(8, 0xFFFF, 0)]}
        with mock.patch.object(lf, "match_settings", lambda: {}):
            out = lf._cyborg_block(d, cyborg.ROLE_HUMAN)
        self.assertEqual(out["drones"][:3], [tuple(r) for r in cyborg.HUMAN_DRONES])
        self.assertIsNone(out["drones"][3])
        with mock.patch.object(lf, "match_settings", lambda: {}):
            out = lf._cyborg_block(dict(d), cyborg.ROLE_CYBORG)
        self.assertEqual(out["drones"], [None] * 4)


if __name__ == "__main__":
    unittest.main()
