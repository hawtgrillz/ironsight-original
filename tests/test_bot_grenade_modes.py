# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 3, a player: bots threw frags in Team Sniper and Gun Game. Bot grenades only in the modes where players carry
frags (bots.BOT_GRENADE_MODES, or match_settings "bot_grenade_modes")."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402

bots = login_flow.bots


class GrenadeModes(unittest.TestCase):
    def test_default_list(self):
        for m in (1, 2, 5, 14, 53):
            self.assertIn(m, bots.BOT_GRENADE_MODES)
        for m in (55, 56, 61, 62, 64, 65, 67, 68, 69, 70, 71, 25):
            self.assertNotIn(m, bots.BOT_GRENADE_MODES)

    def test_gate_without_mode(self):
        saved = dict(bots._STATE)
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(saved)))
        bots._STATE["bot_grenades"] = True
        bots._STATE["grenade_mode"] = False
        bot = {"hp": 100, "pos": [0.0, 0.0, 0.0], "team": 0}
        self.assertFalse(bots._bot_grenade(1, bot, 2, [1000.0, 0.0, 0.0], 1000.0, 100.0, lambda m: None))
        self.assertNotIn("grenade_ready", bot)          # left before rolling at all


if __name__ == "__main__":
    unittest.main()
