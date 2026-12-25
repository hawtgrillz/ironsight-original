# SPDX-License-Identifier: AGPL-3.0-only
"""The bomber warning (Nov 15): a suicide
bomber that starts running at a player warns that player in their chat,
once per bomber and target (takeover_bomber_warning).
bots._bomber_go / login_flow._takeover_bomber_warnings."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import matchstate  # noqa: E402


class Session:
    def __init__(self):
        self.got = []

    def push(self, m):
        self.got.append(m)


class Player:
    def __init__(self, ent):
        self.entity, self.launch_id, self.account_id, self.session = ent, bytes([ent % 256]) * 16, ent, Session()


class BomberWarning(unittest.TestCase):
    def setUp(self):
        for name in ("_trigger", "_melee_route"):
            self.addCleanup(setattr, bots, name, getattr(bots, name))
        bots._trigger = lambda *a, **k: None
        bots._melee_route = lambda bot, tpos: []
        self.addCleanup(bots._STATE.pop, "bomber_warns", None)
        bots._STATE.pop("bomber_warns", None)
        self.addCleanup(setattr, lf, "match_settings", lf.match_settings)
        self.settings = {"takeover_bomber_warning": True}
        lf.match_settings = lambda: dict(self.settings)
        self.p = Player(0x501)
        saved = dict(matchstate.MATCH.players)
        self.addCleanup(lambda: (matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved)))
        matchstate.MATCH.players.clear()
        matchstate.MATCH.players[self.p.launch_id] = self.p

    def run_at(self, bot, target, kind="player"):
        bots._bomber_go(77, bot, kind, target, (1000.0, 0.0, 0.0), 1.0, [], [], None)

    def test_once_per_target_then_told(self):
        bot = {"pos": (0.0, 0.0, 0.0)}
        self.run_at(bot, self.p.entity)
        self.run_at(bot, self.p.entity)                      # still the same one: no second warning
        self.run_at(bot, 0x999, kind="bot")                  # bots aren't warned
        self.assertEqual(bots._STATE["bomber_warns"], [(self.p.entity, 77)])
        lf._takeover_bomber_warnings()
        self.assertEqual(self.p.session.got, [lf._server_line(lf.BOMBER_WARNING)])
        self.assertEqual(bots._STATE["bomber_warns"], [])

    def test_setting_off_says_nothing(self):
        self.settings = {}
        self.run_at({"pos": (0.0, 0.0, 0.0)}, self.p.entity)
        lf._takeover_bomber_warnings()
        self.assertEqual(self.p.session.got, [])
        self.assertEqual(bots._STATE["bomber_warns"], [])


if __name__ == "__main__":
    unittest.main()
