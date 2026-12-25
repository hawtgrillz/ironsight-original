# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 21 (the public release): a fresh copy starts with no recording, no admin of ours, and needs
nothing but its own folder."""
import contextlib
import argparse
import io
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import run_server
from sightline_dev import datadir, lanes, login_flow, testpaths

TEMPLATE = str(ROOT / "sightline_dev" / "match_template.bin")


class Template(unittest.TestCase):
    def test_used_when_there_is_no_recording(self):
        with mock.patch.dict(os.environ, {"IRONSIGHT_REPLAY": ""}), \
                mock.patch.object(login_flow.os.path, "isfile", return_value=False):
            self.assertEqual(os.path.basename(login_flow._find_replay()), "match_template.bin")

    def test_made_up_names_only(self):
        for kind, _dt, p in login_flow._replay_records(TEMPLATE):
            self.assertEqual(kind, 0)
            if p[0] == 0xAF:
                self.assertTrue(p[6:6 + p[5]].decode("utf-16-le").startswith("P"))

    def test_bots_can_move(self):
        """Every opening player has a first movement state: a bot is built on one, and without it never moved."""
        recs = login_flow._replay_records(TEMPLATE)
        ents = [struct.unpack_from("<I", p, login_flow._parse_add_player(p))[0] for _k, _dt, p in recs if p[0] == 0xAF]
        states = login_flow._recorded_states(recs)
        self.assertEqual(len(ents), 4)
        for e in ents:
            self.assertEqual(len(states[e]), 31)
        ops = [p[0] for _k, _dt, p in recs]             # sent neither with the opening nor with the lobby
        self.assertTrue(ops.index(0x78) < ops.index(0xC7) < ops.index(0x2E))

    def test_same_as_the_recording(self):
        rep = next((c for c in testpaths._CANDIDATES if os.path.isfile(c)), None)
        if rep is None:
            self.skipTest("no recording here")

        def read(path):
            with mock.patch.object(login_flow, "REPLAY_PATH", path), \
                    mock.patch.dict(login_flow._TEMPLATE, clear=True), \
                    mock.patch.dict(login_flow._BLOCK_CACHE, clear=True), \
                    mock.patch.dict(login_flow._RECORDED_UIDS, clear=True), \
                    mock.patch.dict(login_flow._RECORDED_DRONES, clear=True):
                t = login_flow._templates()
                return (login_flow._recorded_block(), login_flow.recorded_uid_map(), login_flow._recorded_drone_uids(),
                        t["c3"], len(t["af"]), login_flow.lobby_data(7), self.opening_states(path))
        a, b = read(rep), read(TEMPLATE)
        for x, y in zip(a, b):
            self.assertEqual(x, y)


    @staticmethod
    def opening_states(path):
        recs = login_flow._replay_records(path)
        states, out = login_flow._recorded_states(recs), []
        for _k, _dt, p in recs[next(i for i, r in enumerate(recs) if r[2][0] == 0x77):]:
            if p[0] == 0x78:
                return out
            if p[0] == 0xAF:
                out.append(states.get(struct.unpack_from("<I", p, login_flow._parse_add_player(p))[0]))


class Admins(unittest.TestCase):
    def test_nobody_by_default(self):
        self.assertEqual(tuple(login_flow.DEFAULT_ADMINS), ())
        self.assertEqual(tuple(login_flow.DEFAULT_GIFT_UNLIMITED), ())


class NothingElseNeeded(unittest.TestCase):
    """The server reads its own folder and data/ only: no file of the game's, no recording, nothing of our machines."""

    def test_no_file_of_the_game(self):
        with open(login_flow.__file__, encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn("steamapps", src)          # (a player's own replay\\17.rep was taken as the template)
        self.assertEqual(datadir.REAL, str(ROOT.parent / "data"))
        self.assertEqual((str(run_server.DATA_DIR), login_flow.SETTINGS_PATH), (datadir.DATA, datadir.path("match_settings.json")))

    def test_default_ports_are_not_the_launchers(self):
        """The launcher's relays hold 443, 30444 and 30447-30460 on the PC it runs on."""
        p = argparse.ArgumentParser()
        run_server._common(p)
        a = p.parse_args([])
        used = {a.auth_port, a.primary_port, a.channel_port, a.udp_port}
        self.assertEqual(len(used), 4)
        self.assertFalse(used & ({443} | set(range(30443, 30461))))

    def test_a_taken_port_is_named(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen(1)
            port = s.getsockname()[1]
            args = argparse.Namespace(bind="127.0.0.1")
            self.assertEqual(run_server._taken_ports(args, (port,), ()), [f"TCP {port}"])
        self.assertEqual(run_server._taken_ports(args, (port,), ()), [])


class SelfHosted(unittest.TestCase):
    """match_settings "self_hosted": none of our names, links or commands on somebody else's server."""
    OURS = ("discord", "revival", "test server", "bug-report", "#", "pug", "zorv", "north america")

    def setUp(self):
        with open(ROOT / "sightline_dev" / "original_settings.json", encoding="utf-8") as fh:
            self.settings = json.load(fh)
        p = mock.patch.object(login_flow, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)

    def texts(self, frames):
        return [login_flow._read_wstr(f, login_flow._read_wstr(f, 2)[1])[0] for f in frames]

    def neutral(self, lines):
        for t in lines:
            for word in self.OURS:
                self.assertNotIn(word, t.lower())

    def test_settings(self):
        self.assertIs(self.settings["self_hosted"], True)
        self.assertNotIn("admins", self.settings)
        self.assertNotIn("gift_unlimited", self.settings)

    def test_help_and_lines(self):
        lines = self.texts(login_flow.help_lines(None))
        self.assertTrue(any(t.startswith("!bots") for t in lines))
        self.neutral(lines + [login_flow._plain_line(login_flow.UDP_NEVER_LINE), login_flow._banned_text(),
                              login_flow._plain_line(login_flow.UDP_SILENT_LINE), login_flow.quick_room_title(),
                              login_flow._slur_text()])
        self.assertEqual(login_flow.commands_on_join(5, b"x"), [])

    def test_our_commands_are_chat(self):
        for said in ("!link", "!report it broke here", "!pugrules on", "!robots all", "!drones"):
            self.assertTrue(login_flow._not_a_command_here(said), said)
        for said in ("!help", "!bots 4", "!name New", "link", "hello !link", "!"):
            self.assertFalse(login_flow._not_a_command_here(said), said)
        self.settings["drones_command"] = True
        self.assertFalse(login_flow._not_a_command_here("!drones"))

    def test_server_name(self):
        self.assertEqual(login_flow.region_label("nae"), "Ironsight server")
        self.settings["server_name"] = "  Sam's   place, the one with the very long name "
        self.assertEqual(login_flow.region_label("nae"), "Sam's place, the one wit")
        self.assertEqual(login_flow.start_game_info(None, 0), ("", 0))

    def test_no_discord_sign_in(self):
        with mock.patch.object(login_flow, "discord_signin_user", side_effect=AssertionError("asked Discord")):
            self.assertEqual(login_flow.auth_discord(None, {"discord_token": "x"}),
                             (None, {"ok": False, "error": "discord_signin_invalid"}))

    def test_ours_unchanged(self):
        self.settings = {}
        self.assertEqual(login_flow.region_label("nae"), "North America")
        self.assertTrue(any("!link" in t for t in self.texts(login_flow.help_lines(None))))
        self.assertFalse(login_flow._not_a_command_here("!link"))
        self.assertEqual(login_flow._plain_line(login_flow.UDP_NEVER_LINE), login_flow.UDP_NEVER_LINE)
        self.assertIsNotNone(login_flow.name_problem("Zorvfan"))


class SettingsFile(unittest.TestCase):
    """data/match_settings.json is its owner's to edit."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "match_settings.json")
        for p in (mock.patch.object(login_flow, "SETTINGS_PATH", self.path),
                  mock.patch.dict(login_flow._MAP_OVERRIDE, clear=True), mock.patch.dict(login_flow._JSON_CACHE),
                  mock.patch.dict(login_flow._JSON_CHECKED), mock.patch.object(login_flow, "JSON_TRUST_SECONDS", 0.0)):
            p.start()
            self.addCleanup(p.stop)

    def write(self, text):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_a_match_does_not_rewrite_it(self):
        text = '{\n "self_hosted": true,\n "bots_per_team": 2\n}\n'
        self.write(text)
        login_flow.set_map(1022)
        self.assertEqual(login_flow.current_map(), 1022)
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), text)

    def test_a_typing_mistake_keeps_the_last_good_settings(self):
        self.write('{"self_hosted": true, "bots_per_team": 2}')
        self.assertEqual(login_flow.match_settings()["bots_per_team"], 2)
        self.write('{"self_hosted": true "bots_per_team": 4}')
        with mock.patch.object(sys, "stderr", io.StringIO()) as err:
            self.assertEqual(login_flow.match_settings()["bots_per_team"], 2)
            login_flow.match_settings()
        self.assertEqual(err.getvalue().count("can't be read"), 1)
        self.write('{"self_hosted": true, "bots_per_team": 5}')
        self.assertEqual(login_flow.match_settings()["bots_per_team"], 5)

    def test_said_at_the_start(self):
        self.assertEqual(run_server._settings_mistake(Path(self.path)), "")
        self.write('{\n "a": 1\n "b": 2\n}')
        self.assertIn("line 3", run_server._settings_mistake(Path(self.path)))
        self.write("[]")
        self.assertTrue(run_server._settings_mistake(Path(self.path)))
        self.write('{"a": 1}')
        self.assertEqual(run_server._settings_mistake(Path(self.path)), "")


class OnWindows(unittest.TestCase):
    """A PC's own server runs on Windows; ours run on Linux."""

    def test_a_player_who_quit_does_not_stop_the_udp_lane(self):
        """Windows reports a datagram sent to a closed game as an error on the next recvfrom (WinError 10054)."""
        lane = lanes.UDPLane.__new__(lanes.UDPLane)
        lane._closed, got = threading.Event(), []

        class Sock:
            steps = [ConnectionResetError(10054, "x"), OSError(10052, "x"), (b"hi", ("127.0.0.1", 9))]

            def recvfrom(self, _n):
                step = self.steps.pop(0)
                if isinstance(step, Exception):
                    raise step
                return step

            def fileno(self):
                return 5

        def datagram(data, addr):
            got.append(data)
            lane._closed.set()
        lane._sock, lane._datagram = Sock(), datagram
        lane._loop()
        self.assertEqual(got, [b"hi"])

    def test_a_closed_lane_ends(self):
        lane = lanes.UDPLane.__new__(lanes.UDPLane)
        lane._closed = threading.Event()
        lane._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        lane._sock.close()
        lane._loop()                 # returns

    def test_replace_waits_for_a_reader(self):
        calls = []

        def busy(src, dst):
            calls.append((src, dst))
            if len(calls) < 3:
                raise PermissionError(13, "in use")
            return "done"
        self.assertEqual(run_server._patient_replace(busy, wait=0.0)("a", "b"), "done")
        self.assertEqual(len(calls), 3)
        with self.assertRaises(PermissionError):
            run_server._patient_replace(lambda s, d: (_ for _ in ()).throw(PermissionError(13, "x")), 2, 0.0)("a", "b")

    def test_fine_clock(self):
        with mock.patch.object(run_server.time, "monotonic", run_server.time.monotonic):
            self.assertFalse(run_server._windows_clock(1e-9))
            self.assertTrue(run_server._windows_clock(0.015625))
            self.assertIs(run_server.time.monotonic, run_server.time.perf_counter)


class NewerVersion(unittest.TestCase):
    """(Dec 22) A self-hosted server gets a newer version's settings; its owner's own stay, and ours are never touched."""
    def run_on(self, mine):
        import json
        import tempfile
        d = Path(tempfile.mkdtemp())
        (d / "a.json").write_text(json.dumps(mine), encoding="utf-8")
        (d / "o.json").write_text(json.dumps({"self_hosted": True, "bots_per_team": 6, "showcase_sold_only": True}), encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertFalse(run_server._seed_original_settings(d / "a.json", d / "o.json"))
        return json.loads((d / "a.json").read_text(encoding="utf-8"))

    def test_missing_ones_are_added(self):
        self.assertEqual(self.run_on({"self_hosted": True, "bots_per_team": 3, "admins": ["Me"]}),
                         {"self_hosted": True, "bots_per_team": 3, "admins": ["Me"], "showcase_sold_only": True})

    def test_ours_are_left_alone(self):
        self.assertEqual(self.run_on({"bots_per_team": 3}), {"bots_per_team": 3})


if __name__ == "__main__":
    unittest.main()
