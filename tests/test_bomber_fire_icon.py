# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 20, a player's report.
With bots._STATE "bomber_fire_icon" a Takeover Bomber's blast kills, its own death included, name 0xFFFF (a barrel's
fire icon); its damage stays gun 203's."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402
from tests.test_bot_ai import make_bot  # noqa: E402


class FireIcon(unittest.TestCase):
    def setUp(self):
        saved_bots = dict(bots._STATE["bots"])
        saved = {k: bots._STATE.get(k) for k in ("bomber_fire_icon", "grenade_player_hook", "drone_blast_hook",
                                                 "bomber_throw")}
        kill = bots._kill_bot

        def restore():
            bots._STATE["bots"].clear()
            bots._STATE["bots"].update(saved_bots)
            for k, v in saved.items():
                if v is None:
                    bots._STATE.pop(k, None)
                else:
                    bots._STATE[k] = v
            bots._kill_bot = kill
        self.addCleanup(restore)
        self.kills = []
        bots._kill_bot = lambda victim, killer, weapon, *a, **kw: self.kills.append((victim, weapon))
        self.hook_kw = {}
        bots._STATE["grenade_player_hook"] = lambda *a, **kw: (self.hook_kw.update(kw), [])[1]
        bots._STATE.pop("drone_blast_hook", None)

    def blast(self, on):
        bots._STATE["bomber_fire_icon"] = on
        bomber = make_bot(0x2401, 3, (0, 0, 0))
        victim = make_bot(0x2402, 1, (0, 0, 100))
        victim["hp"] = 10.0
        bots._STATE["bots"].clear()
        bots._STATE["bots"].update({0x2401: bomber, 0x2402: victim})
        with bots._STATE["lock"]:
            bots._bomber_blast(0x2401, bomber, 0.0, [], [], lambda m: None)
        return dict(self.kills)

    def test_on_the_fire_icon(self):
        kills = self.blast(True)
        self.assertEqual(kills.get(0x2402), 0xFFFF)          # its victim
        self.assertEqual(kills.get(0x2401), 0xFFFF)          # itself
        self.assertEqual(self.hook_kw.get("kill_weapon"), 0xFFFF)

    def test_off_its_gun(self):
        kills = self.blast(False)
        self.assertEqual(kills.get(0x2402), bots.BOMBER_GUN)
        self.assertEqual(kills.get(0x2401), bots.BOMBER_GUN)
        self.assertNotIn("kill_weapon", self.hook_kw)


if __name__ == "__main__":
    unittest.main()
