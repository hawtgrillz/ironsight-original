# SPDX-License-Identifier: AGPL-3.0-only
"""The two Duel maps in the Free For All / GunGame map vote (Nov 5): match_settings
"ffa_vote_duel_maps"; off by default, and never for team modes."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

DUELS = set(lf.DUEL_MAP_IDS)


def seen(mode, settings, rounds=60):
    out = set()
    with mock.patch.object(lf, "match_settings", lambda: dict(settings)):
        for _ in range(rounds):
            out.update(lf.vote_maps(mode, count=50))
    return out


class DuelMapsInFfa(unittest.TestCase):
    def test_off_by_default(self):
        self.assertFalse(seen(2, {}) & DUELS)

    def test_free_for_all_and_gungame_with_the_setting(self):
        self.assertEqual(seen(2, {"ffa_vote_duel_maps": True}) & DUELS, DUELS)
        self.assertEqual(seen(lf.GUNGAME, {"ffa_vote_duel_maps": True}) & DUELS, DUELS)

    def test_not_team_modes(self):
        self.assertFalse(seen(1, {"ffa_vote_duel_maps": True}) & DUELS)

    def test_the_other_maps_stay(self):
        on = seen(2, {"ffa_vote_duel_maps": True})
        self.assertEqual(on - DUELS, seen(2, {}))

    def test_a_duel_map_fits_free_for_all(self):
        for m in DUELS:
            self.assertTrue(lf.map_fits_mode(2, m))


if __name__ == "__main__":
    unittest.main()
