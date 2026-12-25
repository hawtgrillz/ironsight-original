# SPDX-License-Identifier: AGPL-3.0-only
"""A Mission in the match (login_flow's Mission section): match_settings
"mission_scripts" plays Mission: EMP / Demolition from the maps' trigger
scripts (mission.py) instead of as AI Team Deathmatch."""
from pathlib import Path
import struct
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import mission  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id, self.account_id = launch_id, account_id
        self.pushed = []
        self.push = self.pushed.append


@unittest.skipUnless(REPLAY.exists() and mission.DATA, "needs the recorded replay")
class InTheMatch(unittest.TestCase):
    MODE, MAP = 29, 1017

    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        settings = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", settings)
        login_flow.match_settings = lambda: dict(settings(), mission_scripts=True, raw_modes=True)
        current = login_flow.current_map
        self.addCleanup(setattr, login_flow, "current_map", current)
        login_flow.current_map = lambda: self.MAP
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        self.addCleanup(login_flow._mission_reset, None)
        saved = {k: login_flow.bots._STATE.get(k) for k in ("finished", "live_at")}
        saved_bots = dict(login_flow.bots._STATE["bots"])
        saved_info = dict(login_flow._MATCH_INFO)
        saved_timers = list(login_flow.bots._STATE["timers"])
        b = login_flow.bots
        saved_rules = (b.PLAYER_RESPAWN_SECONDS, b.BOT_RESPAWN_SECONDS, b.SPAWN_PROTECT_SECONDS,
                       b.RESPAWN_DELAY_SECONDS, b._STATE.get("no_regen"), b.TEAM_BOTS)
        login_flow._MATCH_INFO.clear()
        saved_enabled = b.BOTS_ENABLED
        b.BOTS_ENABLED = True                     # (tests.test_match leaves it off)
        self.addCleanup(setattr, b, "BOTS_ENABLED", saved_enabled)

        def restore():
            for k, v in saved.items():
                if v is None:
                    login_flow.bots._STATE.pop(k, None)
                else:
                    login_flow.bots._STATE[k] = v
            login_flow.bots._STATE["bots"].clear()
            login_flow.bots._STATE["bots"].update(saved_bots)
            login_flow.bots._PLAYERS.clear()
            for t in (login_flow._round_clock, login_flow._round_started):
                t.clear()
            login_flow._MATCH_INFO.clear()
            login_flow._MATCH_INFO.update(saved_info)
            login_flow.bots._STATE["timers"][:] = saved_timers
            (b.PLAYER_RESPAWN_SECONDS, b.BOT_RESPAWN_SECONDS, b.SPAWN_PROTECT_SECONDS,
             b.RESPAWN_DELAY_SECONDS, b._STATE["no_regen"], b.TEAM_BOTS) = saved_rules
        self.addCleanup(restore)
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["finished"] = False
        for t in (login_flow._round_clock, login_flow._round_started):
            t.clear()
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"M" * 16, 41)
        login_flow._match_mode[self.a.launch_id] = self.MODE
        self.addCleanup(login_flow._match_mode.pop, self.a.launch_id, None)
        self.out = list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000370000000000"))))
        self.pa = matchstate.MATCH.by_launch(self.a.launch_id)
        login_flow._round_clock[self.a.launch_id] = time.monotonic()

    def sent(self):
        return [m for msgs in self.a.pushed for m in (msgs if isinstance(msgs, list) else [msgs])
                if isinstance(m, (bytes, bytearray))]

    def names(self):
        return [m[2:2 + m[1]].decode("latin1") for m in self.sent() if m[:1] == b"\x98"]

    def test_the_mission_runs_and_its_waves_come(self):
        run = login_flow._MISSION.get("run")
        self.assertIsNotNone(run)
        self.assertEqual(login_flow.bots.TEAM_BOTS, {0: 0, 1: 0})        # no bot teams, only its waves
        self.a.pushed.clear()
        login_flow._mission_tick()
        self.assertFalse(login_flow._MISSION["started"])                 # not before the countdown ends
        login_flow.bots._STATE["live_at"] = time.monotonic() - 0.5
        login_flow._mission_tick()
        self.assertTrue(login_flow._MISSION["started"])
        self.assertIn("main_start_mis1", self.names())
        # 12 s later the allies and the first enemies (start_delay_sec 8-11) are in
        run.started_at -= 12.0
        for r in run.rows:
            if r["next_at"] is not None:
                r["next_at"] -= 12.0
        self.a.pushed.clear()
        login_flow._mission_tick()
        afs = [m for m in self.sent() if m[:1] == b"\xaf"]
        self.assertGreaterEqual(len(afs), 3)
        rows = dict(login_flow._MISSION["rows"])
        teams = {login_flow.bots._STATE["bots"][e]["team"] for e in rows}
        self.assertIn(login_flow.takeover.NPC_TEAM, teams)                # enemies
        self.assertIn(login_flow.player_team(self.pa), teams)             # allies on the player's side
        # an enemy down is counted by its wave row
        enemy = next(e for e, r in rows.items() if run.rows[r]["team"] == "yellow")
        row = rows[enemy]
        out = []
        login_flow.bots._kill_bot(enemy, self.pa.entity, 101, time.monotonic(), out, lambda m: None)
        self.assertEqual(run.rows[row]["dead"], 1)
        self.assertNotIn(enemy, login_flow._MISSION["rows"])

    def test_behaviours(self):
        """mis_sniper / mis_siege stand and shoot (sentry), mis_bomber runs at you (bomber)."""
        run = login_flow._MISSION["run"]
        got = {}
        for i, r in enumerate(run.rows):
            if r["count"] and r["prop"] in ("AI_mis_Snipe", "AI_mis_bomber_s", "AI_mis_rifle_s") and r["prop"] not in got:
                login_flow._mission_spawn(run, i, r["prop"], run.nodes[r["at"]], r["team"])
                ent = next(e for e, row in login_flow._MISSION["rows"].items() if row == i)
                got[r["prop"]] = login_flow.bots._STATE["bots"][ent]
        self.assertTrue(got["AI_mis_Snipe"].get("sentry"))
        self.assertTrue(got["AI_mis_bomber_s"].get("bomber"))
        self.assertFalse(got["AI_mis_rifle_s"].get("sentry") or got["AI_mis_rifle_s"].get("bomber"))
        self.assertEqual(got["AI_mis_rifle_s"]["hp"], 100.0)

    def test_an_unfinished_mission_is_logged_at_the_next_reset(self):
        """Dec 6: 3 of the first 5 Quick Play missions left no end at all; the next match's reset says how far one
        got and whether a player was still in it."""
        login_flow.bots._STATE["live_at"] = time.monotonic() - 0.5
        login_flow._mission_tick()
        self.assertTrue(login_flow._MISSION["started"])
        seen = []
        orig = login_flow._log_event
        self.addCleanup(setattr, login_flow, "_log_event", orig)
        login_flow._log_event = lambda ev, **kw: seen.append((ev, kw))
        login_flow._mission_reset(None)
        ends = [kw for ev, kw in seen if ev == "mission_unfinished"]
        self.assertEqual(len(ends), 1)
        self.assertEqual(ends[0]["mode"], self.MODE)
        self.assertIn("players_last", ends[0])
        seen.clear()
        login_flow._mission_reset(None)                 # nothing running: nothing logged
        self.assertEqual([ev for ev, _ in seen if ev == "mission_unfinished"], [])

    def test_won_and_lost(self):
        run = login_flow._MISSION["run"]
        team = login_flow.player_team(self.pa)
        self.assertEqual(login_flow._team_scores(self.MODE), {0: 0, 1: 0})
        self.assertFalse(login_flow._score_reached(self.MODE))
        run.result = "naf"
        self.assertTrue(login_flow._score_reached(self.MODE))
        self.assertEqual(login_flow._team_scores(self.MODE)[team], 1)
        run.result = "eden"
        self.assertEqual(login_flow._team_scores(self.MODE)[team], 0)
        self.assertEqual(login_flow._team_scores(self.MODE)[1 - team], 1)

    def test_a_players_report_runs_the_server_half(self):
        """Mart's bomb: the game reports install_01 -> main_f_end1 (here on
        Airport: its own F press input_f_f_use1 after the script turned it on)."""
        login_flow.bots._STATE["live_at"] = time.monotonic() - 0.5
        login_flow._mission_tick()
        run = login_flow._MISSION["run"]
        self.a.pushed.clear()
        raw = b"input_f_f_use1"
        took = login_flow._mission_act(self.a, b"\x98" + bytes([len(raw)]) + raw + struct.pack("<I", self.pa.entity))
        self.assertTrue(took)
        self.assertIn("input_f_f_use1", run.acted)

    def test_off_by_default(self):
        login_flow.match_settings = lambda: dict(login_flow.match_settings.__wrapped__()
                                                 if hasattr(login_flow.match_settings, "__wrapped__") else {},
                                                 mission_scripts=False)
        self.assertFalse(login_flow._mission_on(self.MODE))

    def test_only_on_its_own_map(self):
        login_flow.current_map = lambda: 1024
        self.assertFalse(login_flow._mission_on(self.MODE))


if __name__ == "__main__":
    unittest.main()
