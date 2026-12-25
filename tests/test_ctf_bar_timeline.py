# SPDX-License-Identifier: AGPL-3.0-only
"""The Capture the Flag pick-up / return bar, end to end on a clock (the Dec 16 fixes waiting for a player's
re-check, a player's).

A player's own game runs the bar while they stand on a lying flag and asks for the flag (GetFieldObject b3) when it is
full. Anything the server does to that flag in between restarts or breaks the bar: a new resting spot (CE), the flag
taken or returned by someone else, the server's own pickup. The official servers' timeline, from the CTF recordings
(notes/ctf_return.txt: 35 b3 on dropped flags in 13 recordings):
  - a dropped flag's last resting CE came at most 615 ms after its drop (median 250 ms);
  - nobody asked for a dropped flag sooner than 2.0 s after the drop (DROP_PICKUP_LOCK 1.0 s);
  - a player's b3 came a median 1.85 s after they reached the flag (p10 0.71 s, p90 2.19 s, max 3.59 s).
This drives ctf.tick, the settle timers and the bots on a fake clock: a bot carrier dies with the team's flag, a player
of that team reaches it 1 s later with two of their own team's bots beside it, and stands there. Through the official
bar's whole span nothing may touch the flag; their game's b3 then returns it. With the Dec 16 settings off, the old
timeline breaks the bar, so the test can tell. Self-contained: every piece of shared state is restored."""
import os
import struct
import sys
import types
import time as _time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, ctf  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
try:
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401  (its loop ends a flag match with nobody in it)
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

GAS = 1028
ME, CARRIER, MATE1, MATE2 = 0x501, 0x2101, 0x2001, 0x2002
LAST_SETTLE_MAX = 0.615          # s after the drop (official max)
BAR_REACH_TO_B3 = (0.71, 1.85, 2.19, 3.59)    # p10, median, p90, max (official, s)
STEP = 0.05


class Player:
    def __init__(self, entity):
        self.entity = entity


class BarTimeline(unittest.TestCase):
    def setUp(self):
        self.clock = [5000.0]
        fake = types.SimpleNamespace(**{k: getattr(_time, k) for k in dir(_time) if not k.startswith("_")})
        fake.monotonic = lambda: self.clock[0]
        self.settings = {"ctf_bot_roles": True, "ctf_server_pickup": True}
        self.sent = []
        saved_s = dict(ctf.S)
        saved_state = {k: bots._STATE.get(k) for k in ("bots", "drop_broadcast", "sight3d", "timers", "objectives")}
        saved = (dict(bots._PLAYERS), dict(bots._PIDS), dict(bots._STATS))

        def restore():
            ctf.S.clear()
            ctf.S.update(saved_s)
            for d, s in zip((bots._PLAYERS, bots._PIDS, bots._STATS), saved):
                d.clear()
                d.update(s)
            for k, v in saved_state.items():
                if v is None:
                    bots._STATE.pop(k, None)
                else:
                    bots._STATE[k] = v
        self.addCleanup(restore)
        for p in (mock.patch.object(ctf, "time", fake),
                  mock.patch.object(lf, "match_settings", lambda: dict(self.settings))):
            p.start()
            self.addCleanup(p.stop)
        bots._STATE["bots"] = {}
        bots._STATE["timers"] = []
        bots._STATE["sight3d"] = None
        bots._STATE["drop_broadcast"] = lambda msgs: self.sent.extend(("settle", self.clock[0], m) for m in msgs)
        bots._PLAYERS.clear()
        ctf.S.clear()
        ctf.S.update(phase="live", map=GAS, score={0: 0, 1: 0}, flags={0: {}, 1: {}})
        for team in (0, 1):
            ctf.S["flags"][team].update(state="home", carrier=None, pos=ctf._home(team), obj=100 + team)

    # ------------------------------------------------------------------
    def run_to(self, t_end):
        """Advance the clock: the server's timers that are due, then ctf.tick, every STEP."""
        while self.clock[0] < t_end - 1e-9:
            self.clock[0] = round(self.clock[0] + STEP, 6)
            due = [x for x in bots._STATE["timers"] if x[0] <= self.clock[0]]
            bots._STATE["timers"][:] = [x for x in bots._STATE["timers"] if x[0] > self.clock[0]]
            for _t, fn in sorted(due, key=lambda x: x[0]):
                fn()
            for m in ctf.tick([Player(ME)] if ME in bots._PLAYERS else []):
                self.sent.append(("tick", self.clock[0], m))

    def drop_by_bot(self):
        """An enemy bot carrying team 0's flag dies at P: the flag drops there."""
        at = (1000.0, 0.0, 1000.0)
        bots._STATE["bots"][CARRIER] = {"team": 1, "hp": 0, "pos": list(at), "path": [], "id": struct.pack("<I", CARRIER)}
        ctf.S["flags"][0].update(state="carried", carrier=CARRIER)
        self.t_drop = self.clock[0]
        out = ctf.on_death(CARRIER, 0)
        self.sent += [("drop", self.clock[0], m) for m in out]
        f = ctf.S["flags"][0]
        self.assertEqual(f["state"], "dropped")
        return f["obj"], list(f["pos"])

    def arrive(self, pos):
        bots._STATE["bots"][MATE1] = {"team": 0, "hp": 100, "pos": [pos[0] + 120, pos[1], pos[2]], "path": [1, 2], "id": struct.pack("<I", MATE1)}
        bots._STATE["bots"][MATE2] = {"team": 0, "hp": 100, "pos": [pos[0], pos[1], pos[2] - 90], "path": [1, 2], "id": struct.pack("<I", MATE2)}
        bots._PLAYERS[ME] = {"team": 0, "pos": [pos[0] + 20, pos[1], pos[2]], "dead": False}
        self.t_reach = self.clock[0]

    def touches(self, obj, since):
        """Everything after `since` that moves the flag or changes who has it."""
        bad = []
        for kind, t, m in self.sent:
            if t <= since + 1e-9:
                continue
            if kind == "settle":
                bad.append((round(t - self.t_drop, 2), "resting CE"))
            elif kind == "tick":
                bad.append((round(t - self.t_drop, 2), m[:1].hex()))
        f = ctf.S["flags"][0]
        if f.get("obj") != obj or f.get("state") != "dropped":
            bad.append(("state", f.get("state")))
        return bad

    # ------------------------------------------------------------------
    def test_the_bar_runs_undisturbed_to_the_players_b3(self):
        obj, pos = self.drop_by_bot()
        self.run_to(self.t_drop + 1.0)
        settles = [t - self.t_drop for kind, t, _m in self.sent if kind == "settle"]
        self.assertTrue(settles)
        self.assertLessEqual(max(settles), LAST_SETTLE_MAX + STEP)       # every CE within the official 615 ms
        self.arrive(ctf.S["flags"][0]["pos"])
        b3_at = self.t_reach + BAR_REACH_TO_B3[2]                       # the slow end of the official bar (p90)
        self.run_to(b3_at)
        self.assertEqual(self.touches(obj, self.t_reach), [])            # nothing touched the flag meanwhile
        self.assertNotIn(0, ctf.S.get("return_hold", {}))               # no bot was holding to return it
        self.assertGreaterEqual(b3_at - self.t_drop, 2.0)               # as officially: never before 2.0 s
        out = ctf.on_pickup(ME, b"\xb3" + struct.pack("<I", obj))
        self.assertEqual(ctf.S["flags"][0]["state"], "home")             # their game's b3 returns it
        self.assertTrue(any(m[:1] == b"\x98" and b"trigger_recove" in m for m in out))

    def test_a_game_that_never_asks_gets_the_fallback_after_the_bar(self):
        obj, pos = self.drop_by_bot()
        self.run_to(self.t_drop + 1.0)
        self.arrive(ctf.S["flags"][0]["pos"])
        self.run_to(self.t_reach + BAR_REACH_TO_B3[1])                  # the official median bar: still lying
        self.assertEqual(ctf.S["flags"][0]["state"], "dropped")
        self.run_to(self.t_reach + ctf.ASSIST_RETURN_HOLD + 0.2)        # then the server returns it for them
        self.assertEqual(ctf.S["flags"][0]["state"], "home")
        returned = [t - self.t_reach for kind, t, m in self.sent if kind == "tick" and b"trigger_recove" in m]
        self.assertTrue(returned)
        self.assertGreater(returned[0], BAR_REACH_TO_B3[2])            # after the official p90 bar

    def test_the_old_timeline_breaks_the_bar(self):
        self.settings.update(ctf_flag_settle_official=False, ctf_bots_keep_off=False, ctf_bots_yield=False)
        obj, pos = self.drop_by_bot()
        self.run_to(self.t_drop + 1.0)
        self.arrive(ctf.S["flags"][0]["pos"])
        self.run_to(self.t_reach + BAR_REACH_TO_B3[2])
        self.assertNotEqual(self.touches(obj, self.t_reach), [])        # a late CE or a bot's return in the bar


if __name__ == "__main__":
    unittest.main()
