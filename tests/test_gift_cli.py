# SPDX-License-Identifier: AGPL-3.0-only
"""The `run_server.py gift` operator command: give a player GP (coins) or CHIPs on this server, with the same limits as
the in-game !gift. Runs the real command in a temporary data folder of its own."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class GiftCommand(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        self.cli("create-account", "alice", "pw-alice-1", "Alice")

    def cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "run_server.py"), *args, "--data", self.data],
                              capture_output=True, text=True, timeout=120)

    def wallet(self, kind):
        """The one account's GP or CHIPs, or 0 before any gift has written the progress file."""
        path = Path(self.data) / "progress.json"
        if not path.exists():
            return 0
        accounts = json.loads(path.read_text()).get("accounts", {})
        if not accounts:
            return 0
        (st,) = accounts.values()
        return int(st.get(kind, 0))

    def test_grant_gp_and_chips(self):
        done = self.cli("gift", "Alice", "coins", "10000")        # "coins" is GP
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("10,000 GP", done.stdout)
        after_gp = self.wallet("gp")
        self.assertEqual(self.cli("gift", "alice", "gp", "5000").returncode, 0)   # name match ignores case
        self.assertEqual(self.wallet("gp"), after_gp + 5000)
        self.assertEqual(self.wallet("chips"), 0)
        self.assertEqual(self.cli("gift", "Alice", "chips", "500").returncode, 0)
        self.assertEqual(self.cli("gift", "Alice", "chips", "500").returncode, 0)
        self.assertEqual(self.wallet("chips"), 1000)

    def test_cap_enforced(self):
        before = self.wallet("gp")
        over = self.cli("gift", "Alice", "gp", "10000001")        # one over the 10,000,000 per-gift cap
        self.assertEqual(over.returncode, 1)
        self.assertIn("10,000,000 GP", over.stdout)
        self.assertEqual(self.wallet("gp"), before)               # nothing changed
        for bad in ("0", "-5", "nope"):
            self.assertEqual(self.cli("gift", "Alice", "gp", bad).returncode, 1)
        self.assertEqual(self.wallet("gp"), before)
        chip_cap = self.cli("gift", "Alice", "chips", "100001")
        self.assertEqual(chip_cap.returncode, 1)
        self.assertIn("100,000 CHIP", chip_cap.stdout)

    def test_unknown_name(self):
        done = self.cli("gift", "Nobody", "gp", "100")
        self.assertEqual(done.returncode, 1)
        self.assertIn("No player with the in-game name", done.stdout)
        self.assertIn("list-accounts", done.stdout)


if __name__ == "__main__":
    unittest.main()
