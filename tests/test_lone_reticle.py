# SPDX-License-Identifier: AGPL-3.0-only
"""A reticle needs an optic (Oct 29): in a match a reticle on a gun with no
optic is left off; with an optic it stays."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


def first(kind):
    slots = lf._load_json_cached(lf.UNLOCK_SLOTS_PATH, {}).get("slots", [])
    for i in range(len(slots)):
        uid = lf._ITEM_UID_BASE + i
        if lf._accessory_slot(uid) == kind:
            return uid
    raise AssertionError(kind)


class LoneReticle(unittest.TestCase):
    def test_reticle_goes_without_its_optic(self):
        optic, reticle = first(lf.OPTIC_SLOT), first(lf.RETICLE_SLOT)
        ref = lambda uid: (1, 2, uid)
        alone = [ref(1), 1, [ref(reticle), None, None, None, None]]
        with_optic = [ref(2), 1, [ref(optic), ref(reticle), None, None, None]]
        d = {"weapons": [alone, with_optic] + [None] * 11}
        lf._drop_lone_reticles(d)
        self.assertEqual(d["weapons"][0][2], [None] * 5)
        self.assertEqual(d["weapons"][1][2][:2], [ref(optic), ref(reticle)])

    def test_reticle_goes_on_a_scope_that_takes_none(self):
        # Oct 31 (a player): the Viper (attachment 19, reticletype 0)
        optic, reticle = first(lf.OPTIC_SLOT), first(lf.RETICLE_SLOT)
        scope = [(1, 2, 3), 1, [(19, 19, optic), (120, 120, reticle), None, None, None]]
        d = {"weapons": [scope] + [None] * 12}
        lf._drop_lone_reticles(d)
        self.assertEqual(d["weapons"][0][2], [(19, 19, optic), None, None, None, None])


if __name__ == "__main__":
    unittest.main()
