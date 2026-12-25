# SPDX-License-Identifier: AGPL-3.0-only
"""Long project netcode (Nov 26): the server's match openings spent 1-6 s in "opening: bot setup" (p50 1.5 s) against
0.1-0.3 s on a quiet copy. The setup now times its parts on their own (slow_frame "steps", with the map), and the
proc rows carry the machine's own load, to tell a busy box from slow code."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import bots, login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)


class HostLoad(unittest.TestCase):
    def test_load_and_shares(self):
        saved = login_flow._PROC.get("host")
        self.addCleanup(lambda: login_flow._PROC.__setitem__("host", saved) if saved is not None
                        else login_flow._PROC.pop("host", None))
        login_flow._PROC.pop("host", None)
        first = login_flow._host_load()
        if not Path("/proc/stat").exists():
            self.skipTest("no /proc/stat")
        self.assertIn("load1", first)
        self.assertGreaterEqual(first["cores"], 1)
        self.assertNotIn("host_busy_pct", first)       # needs a previous sample
        login_flow._PROC["host"] = [0] * 8              # an old sample: every tick since counts
        second = login_flow._host_load()
        for k in ("host_busy_pct", "host_iowait_pct", "host_steal_pct"):
            self.assertTrue(0.0 <= second[k] <= 100.0, k)

    def test_top_processes(self):
        if not Path("/proc/stat").exists():
            self.skipTest("no /proc")
        saved = dict(login_flow._PROC)
        self.addCleanup(lambda: (login_flow._PROC.clear(), login_flow._PROC.update(saved)))
        login_flow._PROC.pop("pids", None)
        self.assertEqual(login_flow._top_processes(1000), [])          # needs a previous sample
        login_flow._PROC["pids"] = {pid: 0 for pid in login_flow._PROC["pids"]}
        top = login_flow._top_processes(10 ** 9)
        self.assertTrue(top and all(isinstance(t[0], str) and t[1] >= 0 for t in top))
        self.assertNotIn("=", " ".join(t[0] for t in top))


class ServiceCpu(unittest.TestCase):
    """Day 2: the CPU of short programs (the sync's git and python runs) shows under their service."""
    def setUp(self):
        import tempfile
        saved = dict(login_flow._PROC)
        self.addCleanup(lambda: (login_flow._PROC.clear(), login_flow._PROC.update(saved)))
        login_flow._PROC.pop("units", None)
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.dir, True)
        self.root = mock.patch.object(login_flow, "CGROUP_ROOT", str(self.dir))
        self.root.start()
        self.addCleanup(self.root.stop)

    def write(self, name, usec):
        d = self.dir / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "cpu.stat").write_text(f"usage_usec {usec}\nuser_usec 1\n")

    def test_shares_between_rows(self):
        self.write("system.slice/other.service", 0)
        self.write("system.slice/ironsight.service", 0)
        self.write("system.slice/quiet.service", 5)
        self.write("user.slice", 0)
        clock = iter([100.0, 110.0])
        # login_flow.time is the time module itself: other threads' monotonic() calls took this test's
        # two readings (StopIteration now and then); only this thread gets the fake clock
        import threading
        import time as _time
        me, real = threading.get_ident(), _time.monotonic
        with mock.patch.object(login_flow.time, "monotonic",
                               lambda: next(clock) if threading.get_ident() == me else real()), \
                mock.patch.object(login_flow.os, "cpu_count", lambda: 2):
            self.assertEqual(login_flow._unit_cpu(), [])                 # needs a previous row
            self.write("system.slice/other.service", 8_000_000)   # 8 s of 20 core-seconds
            self.write("system.slice/ironsight.service", 2_000_000)
            got = login_flow._unit_cpu()
        self.assertEqual(got, [["other.service", 40.0], ["ironsight.service", 10.0]])

    def test_memory(self):
        m = login_flow._host_memory()
        if not Path("/proc/meminfo").exists():
            self.skipTest("no /proc/meminfo")
        self.assertGreater(m["host_mem_total_mb"], 0)
        self.assertIn("host_swap_used_mb", m)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class SetupSteps(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        self.saved = (bots.BOTS_ENABLED, login_flow.match_settings)
        bots.BOTS_ENABLED = False
        login_flow.match_settings = lambda: {"map": 1017, "wallbang_icon": True}

    def tearDown(self):
        bots.BOTS_ENABLED, login_flow.match_settings = self.saved

    def test_parts_are_timed(self):
        tl = login_flow._main_calls()
        tl.step_t, tl.steps = None, []
        login_flow.new_match()
        with mock.patch.object(login_flow.walls, "walls_for", wraps=login_flow.walls.walls_for) as wf:
            login_flow.match_opening(5, mode=1)
        names = [s[0] for s in tl.steps]
        for n in ("bot setup: map files", "bot setup: sight grid", "bot setup: path checks",
                  "bot setup: map resets", "bot setup: modes, spawns",
                  "bot setup: bots' lock wait", "bot setup: bots placed", "opening: bot setup"):
            self.assertIn(n, names)
        self.assertTrue(wf.called)                      # the wall mesh read before the match goes live
        tl.step_t, tl.steps = None, []

    def test_slow_frame_names_the_map(self):
        got = []
        tl = login_flow._main_calls()
        with mock.patch.object(login_flow, "_log_event", lambda ev, **kw: got.append((ev, kw))), \
                mock.patch.object(login_flow, "SLOW_FRAME_MS", 0.0):
            login_flow._note_slow_frame(None, b"\x77\x00", 0.0)
        self.assertEqual(got[0][0], "slow_frame")
        self.assertEqual(got[0][1]["map"], 1017)
        tl.step_t, tl.steps = None, []



class SlowRegionCall(unittest.TestCase):
    def test_names_the_progress_op(self):
        got = []
        tl = login_flow._main_calls()
        tl.route_op = "login_rewards"
        self.addCleanup(setattr, tl, "route_op", None)
        with mock.patch.object(login_flow, "_log_event", lambda ev, **kw: got.append((ev, kw))), \
                mock.patch.object(login_flow, "match_settings", lambda: {"region_api_slow_ms": 0}):
            login_flow._region_api_slow_log("POST", "/progress/123", 300.0, 280.0)
        self.assertEqual(got[0][1]["op"], "login_rewards")
        self.assertEqual(got[0][1]["call"], "POST /progress/#")

class OwnEquipsWrite(unittest.TestCase):
    """lock_held: a loadout change here no longer makes the next apply_equips parse equips.json again."""
    def setUp(self):
        import tempfile
        d = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, d, True)
        self.path = str(d / "equips.json")
        Path(self.path).write_text('{"1": {"a": "b"}}')
        for p in (mock.patch.object(login_flow, "EQUIP_PATH", self.path),
                  mock.patch.object(login_flow, "match_settings", lambda: self.settings)):
            p.start()
            self.addCleanup(p.stop)
        self.settings = {}
        self.addCleanup(lambda: (login_flow._JSON_CACHE.pop(self.path, None),
                                 login_flow._JSON_CHECKED.pop(self.path, None)))

    def parses(self):
        n = []
        real = login_flow._load_json
        return n, mock.patch.object(login_flow, "_load_json", lambda p, d: (n.append(p), real(p, d))[1])

    def test_own_write_is_the_cache(self):
        data = login_flow._load_equips_for_update()
        data["2"] = {"c": "d"}
        login_flow._write_equips(data)
        n, patch = self.parses()
        with patch:
            got = login_flow._load_json_cached(self.path, {})
        self.assertIs(got, data)
        self.assertEqual(n, [])
        self.assertEqual(login_flow._equips_cached_copy(), data)

    def test_other_process_write_is_read(self):
        login_flow._write_equips(login_flow._load_equips_for_update())
        import os
        import time as _t
        _t.sleep(0.01)
        tmp = self.path + ".other"
        Path(tmp).write_text('{"9": {}}')
        os.replace(tmp, self.path)
        self.assertEqual(login_flow._load_json_cached(self.path, {}), {"9": {}})

    def test_off(self):
        self.settings = {"equips_cache_own_writes": False}
        data = login_flow._load_equips_for_update()
        login_flow._write_equips(data)
        n, patch = self.parses()
        with patch:
            got = login_flow._load_json_cached(self.path, {})
        self.assertEqual(got, data)
        self.assertIsNot(got, data)
        self.assertEqual(n, [self.path])


ROOT = Path(__file__).resolve().parents[1] / "sightline_dev"


@unittest.skipUnless((ROOT / "map_nav.json").exists(), "no path data")
class GangwayLinks(unittest.TestCase):
    """hazards._walkway_links now works out each gangway's links once per path set (lock_held: the walk over
    every link every 0.5 s was the bots' lock's biggest holder): the same links as the walk."""

    def walk(self, nodes, edges, t, timed):
        from sightline_dev import hazards
        out = set()
        for name, g in hazards._gangways(1007, timed):
            ids = hazards._gangway_nodes(1007, nodes, name, g)
            if not ids or t < float(g.get("enter_close", 58.0)):
                continue
            gone = t >= float(g.get("gone", 68.0))
            for u, es in enumerate(edges):
                for v in es:
                    if v in ids and (gone or u not in ids):
                        out.add((u, v))
                    if gone and u in ids:
                        out.add((u, v))
        return out

    def test_same_links(self):
        import json
        from sightline_dev import hazards
        nav = json.loads((ROOT / "map_nav.json").read_text())["oceanfront"]
        nodes, edges = [list(n) for n in nav["nodes"]], [list(e) for e in nav["edges"]]
        hazards._ship_links_cache.clear()
        self.addCleanup(hazards._ship_links_cache.clear)
        saved_s = dict(hazards._S)
        self.addCleanup(lambda: (hazards._S.clear(), hazards._S.update(saved_s)))
        seen = 0
        for timed in (False, True):
            for t in (None, 0.0, 30.0, 57.9, 58.0, 60.0, 67.9, 68.0, 75.0, 200.0):
                want = set() if t is None else self.walk(nodes, edges, t, timed)
                self.assertEqual(hazards._walkway_links(1007, nodes, edges, t, timed), want, (t, timed))
                seen += len(want)
        self.assertGreater(seen, 0)
        hazards.reset(1007)
        self.assertNotIn("gangway_links", hazards._ship_links_cache)


if __name__ == "__main__":
    unittest.main()
