# SPDX-License-Identifier: AGPL-3.0-only
"""Team Sniper / Shotgun / Pistol: the bots' AddPlayer (and respawn block)
holds the mode's gun, not the recorded players' rifles (wire test, Oct 21)."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import bots, login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class BotWeapons(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        self.saved = (bots.BOTS_ENABLED, login_flow.match_settings)
        bots.BOTS_ENABLED = True
        login_flow.match_settings = lambda: {"map": 1004, "bots_per_team": 2}

    def tearDown(self):
        bots.BOTS_ENABLED, login_flow.match_settings = self.saved
        bots.set_weapon_profile(None)

    def held(self):
        out = []
        for b in bots._STATE["bots"].values():
            d, _ = login_flow.parse_loadout_block(b["block"], 0)
            out.append(d["weapons"][0][0][0])
        return out

    def test_mode_guns(self):
        """Team Sniper and Shotgun: a class of the mode's kind each (bot
        classes, Oct 25); Pistol: the mode's gun."""
        for mode, gun in ((61, 124), (70, 191), (67, 180), (71, 124)):
            msgs = login_flow.match_opening(5, mode=mode)
            held = self.held()
            kind = bots.gun_kind(gun)
            self.assertTrue(held and all(bots.gun_kind(g) == kind for g in held), (mode, held))
            if kind == "pistol":
                self.assertTrue(all(g == gun for g in held), (mode, held))
            afs = [m for m in msgs if m[:1] == b"\xaf"]
            for b in bots._STATE["bots"].values():
                self.assertTrue(any(b["block"] in m for m in afs), mode)
                self.assertEqual(b["af"][b["ent_at"] + 4:b["ent_at"] + 4 + len(b["block"])], b["block"])

    def test_plain_tdm_is_not_forced_to_one_gun(self):
        login_flow.match_opening(5, mode=1)
        held = self.held()
        self.assertFalse(held and all(g == 124 for g in held), held)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class BotModeLateJoin(unittest.TestCase):
    """A second player joining a Bot Deathmatch under way keeps the match:
    bots, score and stats (it used to set the bots up again: wire test Oct 21)."""

    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        self.saved = (bots.BOTS_ENABLED, login_flow.match_settings)
        bots.BOTS_ENABLED = True
        login_flow.match_settings = lambda: {"map": 1001, "bots_per_team": 2}

    def tearDown(self):
        bots.BOTS_ENABLED, login_flow.match_settings = self.saved
        for lid in (b"A" * 16, b"B" * 16):
            login_flow._round_clock.pop(lid, None)
            login_flow._match_mode.pop(lid, None)
        matchstate.MATCH.players.clear()

    def test_stats_survive(self):
        import time
        first, _ = matchstate.MATCH.join(b"A" * 16, 1, "Alpha", None)
        login_flow._match_mode[first.launch_id] = 17
        login_flow.match_opening(1, first.entity, (), mode=17)
        login_flow._round_clock[first.launch_id] = time.monotonic()
        bots._STATS[bots._stat_key(first.entity)] = {"kills": 3, "deaths": 0, "score": 300}
        ents = set(bots._STATE["bots"])
        second, others = matchstate.MATCH.join(b"B" * 16, 2, "Bravo", None)
        login_flow._match_mode[second.launch_id] = 17
        login_flow.match_opening(2, second.entity, others, mode=17)
        self.assertEqual(bots._STATS.get(bots._stat_key(first.entity), {}).get("kills"), 3)
        self.assertEqual(set(bots._STATE["bots"]), ents)
