# SPDX-License-Identifier: AGPL-3.0-only
"""The tests never touch the server's own data (sightline_dev/datadir.py), and what the server writes there is its user's.

Dec 23, a stranger's look at the public copy: a report in a folder that somebody plays from
changed the players' accounts and left a settings file with one line in it.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sightline_dev import datadir   # noqa: E402

BAD = '''import os, sqlite3, subprocess, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sightline_dev import datadir
class T(unittest.TestCase):
    def test_quiet(self):
        """Every way to change the real data, each one swallowed."""
        f = os.path.join(datadir.REAL, "clans.json")
        for go in (lambda: open(f, "w"), lambda: open(f, "a"), lambda: os.remove(f), lambda: os.rename(f, f + "x"),
                   lambda: os.replace(__file__, f), lambda: os.mkdir(datadir.REAL + "/new"), lambda: os.truncate(f, 0),
                   lambda: sqlite3.connect(os.path.join(datadir.REAL, "accounts.sqlite3"))):
            try:
                go()
            except AssertionError:
                pass
        assert open(f).read() == "{}"          # reading is no harm
    def test_child(self):
        subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r)\\nfrom sightline_dev import datadir\\n"
                        "open(datadir.path('child.json'), 'w').close()" % os.path.dirname(datadir.HERE)], check=True)
        assert os.path.exists(datadir.path("child.json"))
'''
GOOD = BAD.replace('os.path.join(datadir.REAL, "clans.json")', 'datadir.path("clans.json")').replace("datadir.REAL", "datadir.DATA") \
    .replace("(lambda: open(f, \"w\"),", "(lambda: open(f, \"w\").write(\"{}\"),").replace("lambda: os.remove(f), lambda: os.rename(f, f + \"x\"),", "") \
    .replace("lambda: os.replace(__file__, f), ", "").replace("lambda: os.truncate(f, 0),", "")


class Guard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.server, self.data = Path(tmp.name) / "server", Path(tmp.name) / "data"
        (self.server / "sightline_dev").mkdir(parents=True)
        (self.server / "tests").mkdir()
        self.data.mkdir()
        (self.data / "clans.json").write_text("{}")
        (self.server / "sightline_dev" / "__init__.py").write_text("")
        shutil.copy(datadir.__file__, self.server / "sightline_dev" / "datadir.py")

    def run_py(self, *args):
        env = {k: v for k, v in os.environ.items() if k != datadir.TEST_VARIABLE}
        return subprocess.run([sys.executable, *args], cwd=self.server, env=env, capture_output=True, text=True, timeout=60)

    def real(self):
        return {p.name: p.read_bytes() for p in self.data.iterdir()}

    def test_these_tests_have_a_folder_of_their_own(self):
        self.assertEqual(datadir.DATA, datadir.TESTS)
        self.assertNotEqual(os.path.realpath(datadir.DATA), os.path.realpath(datadir.REAL))

    def test_a_test_that_goes_for_the_real_data_fails_the_run_however_it_is_started(self):
        test = self.server / "tests" / "test_x.py"
        for body, code in ((GOOD, 0), (BAD, 99)):
            test.write_text(body + '\nif __name__ == "__main__":\n    unittest.main()\n')
            for how in (("-m", "unittest", "discover", "-s", "tests"), ("-m", "unittest", "tests.test_x"), (str(test),)):
                with self.subTest(code=code, how=how):
                    r = self.run_py(*how)
                    self.assertEqual(r.returncode, code, r.stderr)
                    self.assertEqual(self.real(), {"clans.json": b"{}"})
                    if code:
                        self.assertRegex(r.stderr, r"(?m)^ERROR: the tests tried to change the server's own data \(8 times")

    def test_a_server_uses_the_real_one(self):
        (self.server / "run_server.py").write_text("from sightline_dev import datadir\nopen(datadir.path('new.json'), 'w').close()\n"
                                                   "print(datadir.TESTS)")
        r = self.run_py("run_server.py")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "None"), r.stderr)
        self.assertIn("new.json", self.real())


@unittest.skipUnless(os.name == "posix", "Linux and macOS")
class Rights(unittest.TestCase):
    def test_what_the_server_writes_is_its_own_users(self):
        import run_server
        from unittest import mock
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.umask, os.umask(0o022))
        data = Path(tmp.name) / "data"
        data.mkdir(mode=0o755)
        old, other = data / "accounts.sqlite3", data / "match_settings.json"
        old.write_text("")
        other.write_text("{}")

        def mode(p):
            return p.stat().st_mode & 0o777
        self.assertEqual((mode(data), mode(old)), (0o755, 0o644))
        with mock.patch.object(run_server, "DATA_DIR", data):
            run_server._own_files_only(str(data))
        new = data / "events.jsonl"
        new.write_text("")
        self.assertEqual((mode(data), mode(old), mode(new)), (0o700, 0o600, 0o600))
        elsewhere = Path(tmp.name) / "mine"          # a folder that was named with --data keeps its own rights
        elsewhere.mkdir()
        os.chmod(elsewhere, 0o750)
        run_server._own_files_only(str(elsewhere))
        self.assertEqual(mode(elsewhere), 0o750)
        run_server._own_files_only(str(Path(tmp.name) / "not there"))


HOST = Path(os.environ.get("IRONSIGHT_HOST_SCRIPT") or ROOT / "launcher" / "src" / "ironsight_host.py")


@unittest.skipUnless(HOST.is_file(), "the launcher's part isn't here")
class HostLog(unittest.TestCase):
    """The host window's server.log has an end, and a full pipe never stops the server."""

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("ironsight_host_under_test", HOST)
        self.host = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.host)
        self.host.LOG_MAX = 100_000
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def talk(self, code, log):
        child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(child.stdout.close)
        log.follow(child)
        self.assertEqual(child.wait(30), 0)
        log.close()

    def test_it_starts_again_at_its_limit(self):
        self.talk("import sys\nfor i in range(5000): print('line', i, 'x' * 60)\nsys.stdout.flush()\nprint('last words', file=sys.stderr)",
                  self.host.ServerLog(str(self.base)))
        now, old = self.base / "server.log", self.base / "server.old.log"
        self.assertEqual(sorted(p.name for p in self.base.iterdir()), ["server.log", "server.old.log"])
        for p in (now, old):
            self.assertLessEqual(p.stat().st_size, 100_000)
        self.assertTrue(now.read_text().rstrip().endswith("last words"))

    def test_the_server_goes_on_when_the_file_can_not_be_written(self):
        log = self.host.ServerLog(str(self.base))

        def full(_data):
            raise OSError(28, "No space left on device")
        log.write = full
        self.talk("print('x' * 1_000_000)", log)


if __name__ == "__main__":
    unittest.main()
