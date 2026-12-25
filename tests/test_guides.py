# SPDX-License-Identifier: AGPL-3.0-only
"""The guides (GETTING-STARTED.md, HOSTING.md, ADMIN.md) say what is there: their links, the settings' lines, the commands."""
import json
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sightline_dev import login_flow, progress  # noqa: E402

GUIDES = ("GETTING-STARTED.md", "HOSTING.md", "KNOWN_LIMITS.md", "ADMIN.md", "README.md", "docs/local_server.md", "launcher/README.md")


def anchors(text):
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in re.findall(r"(?m)^#{1,3} (.+)$", text)}


class Guides(unittest.TestCase):
    def test_every_link_leads_somewhere(self):
        for name in GUIDES:
            path = ROOT / name
            if not path.is_file():                              # (a copy without the launcher)
                continue
            for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
                if link.startswith("https://"):
                    continue
                file, _, part = link.partition("#")
                goal = (path.parent / file.replace("%20", " ")).resolve() if file else path
                if file.startswith("launcher/") and not (ROOT / "launcher").is_dir():
                    continue
                self.assertTrue(goal.exists(), (name, link))
                if part:
                    self.assertIn(part, anchors(goal.read_text(encoding="utf-8")), (name, link))

    def test_the_settings_it_names_are_in_the_file(self):
        settings = json.loads((ROOT / "sightline_dev" / "original_settings.json").read_text(encoding="utf-8"))
        rows = re.findall(r"(?m)^\| [^|]+ \| `\"(\w+)\": ([^`]+)` \| `\"(\w+)\": ([^`]+)` \|$", (ROOT / "ADMIN.md").read_text(encoding="utf-8"))
        self.assertEqual(len(rows), 6)
        for key, value, again, other in rows:
            self.assertEqual((key, settings[key]), (again, json.loads(value)))
            self.assertIs(type(settings[key]), type(json.loads(other)))
        for key in ("admins", "new_accounts"):
            self.assertNotIn(key, settings)                     # "isn't there yet"

    def test_the_commands_it_shows_are_understood(self):
        text = (ROOT / "ADMIN.md").read_text(encoding="utf-8")
        said = re.findall(r"(?m)^python server\\run_server\.py (.+)$", text)
        self.assertEqual([s.split()[0] for s in said], ["list-accounts", "gift", "gift", "reset-password"])
        with tempfile.TemporaryDirectory() as data:
            run = lambda *a: subprocess.run([sys.executable, str(ROOT / "run_server.py"), *a, "--data", data], capture_output=True, text=True)   # noqa: E731
            run("create-account", "dave", "a-password-1", "Dave")
            for line in said:
                done = run(*line.split())
                self.assertEqual(done.returncode, 0, (line, done.stdout, done.stderr))
            self.assertIn("Dave", run("list-accounts").stdout)


class GiftInTheChat(unittest.TestCase):
    """!gift with the settings the server starts with, and the line for the admins that the guide says to add."""

    def setUp(self):
        self.settings = json.loads((ROOT / "sightline_dev" / "original_settings.json").read_text(encoding="utf-8"))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = progress.Store(folder.name + "/progress.json")
        self.pushed = []
        for target, name, value in ((login_flow, "match_settings", lambda: self.settings), (progress, "STORE", self.store),
                                    (login_flow, "_account_id_by_handle", lambda n: 2 if n.lower() == "dave" else None),
                                    (login_flow, "_friend_name", lambda aid: "Dave"),
                                    (login_flow, "_push_aid", lambda aid, frames: self.pushed.append((aid, frames)))):
            one = mock.patch.object(target, name, value)
            one.start()
            self.addCleanup(one.stop)

    def say(self, line, who="Boss"):
        payload = b"\x00\x00" + login_flow._chat_wstr(line)
        frames = login_flow.chat_command(SimpleNamespace(account_id=1, launch_id="x"), payload, lambda s: who)
        return " ".join(f.decode("utf-16le", "ignore") + f[1:].decode("utf-16le", "ignore") for f in frames)

    def purse(self):
        state = self.store.get(2, create=False) or {}
        return int(state.get("gp", 0)), int(state.get("chips", 0))

    def test_for_admins_only(self):
        self.assertIn("Only the admins can use !gift", self.say("!gift Dave gp 10000"))
        self.assertIsNone(self.store.get(2, create=False))

    def test_gp_chips_and_items(self):
        self.settings["admins"] = ["Boss"]
        gp, chips = int(self.store.get(2).get("gp", 0)), int(self.store.get(2).get("chips", 0))
        self.assertIn("Sent 10,000 GP to Dave.", self.say("!gift Dave gp 10000"))
        self.assertIn("Sent 500 CHIP to Dave.", self.say("!gift dave chips 500"))
        self.assertEqual(self.purse(), (gp + 10000, chips + 500))
        self.assertIn("Sent M4 ACC-M to Dave.", self.say("!gift Dave M4 ACC-M"))
        self.assertIn("Sent Veteran Karambit Knife to Dave.", self.say("!gift Dave item 31476"))
        self.assertTrue(self.pushed)
        self.assertIn("up to 10,000,000", self.say("!gift Dave gp 10000001"))
        self.assertIn("Type !gift", self.say("!gift"))


if __name__ == "__main__":
    unittest.main()
