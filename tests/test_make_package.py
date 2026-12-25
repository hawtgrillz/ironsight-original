# SPDX-License-Identifier: AGPL-3.0-only
"""make-package says what is wrong in a sentence, and leaves nothing behind (Dec 23, a check of the public copy: it ended in
Python errors, once with 96 MB on the disk)."""
import contextlib
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_server  # noqa: E402
from sightline_dev import profile  # noqa: E402


class MakePackage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.package, self.out = self.dir / "package", self.dir / "out"
        files = {profile.ENDPOINTS_PATH: b"{}", profile.PSM1_PATH: b"", "HOW TO JOIN.txt": b"x"}
        for rel, data in files.items():
            (self.package / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.package / rel).write_bytes(data)
        (self.package / profile.MANIFEST_NAME).write_text("".join(f"{hashlib.sha256(d).hexdigest().upper()} *{r}\n" for r, d in files.items()))

    def refused(self, package, additions=None):
        with self.assertRaises(profile.PackageError) as caught:
            profile.make_dev_package(package, self.out, {}, additions=additions)
        return str(caught.exception)

    def test_no_package_there(self):
        self.assertIn("There is no unpacked Ironsight Original in", self.refused(self.dir / "nowhere"))
        self.assertFalse(self.out.exists())

    def test_the_folder_is_there_already(self):
        self.out.mkdir()
        self.assertIn("is there already. Delete it, or take another name after --out.", self.refused(self.package))

    def test_without_classic_launcher(self):
        self.assertIn("--classic-launcher", self.refused(self.package, {"HOW TO JOIN.txt": b"y"}))
        self.assertFalse(self.out.exists())                                       # nothing was copied

    def test_the_command_says_it_in_one_line(self):
        said = io.StringIO()
        with contextlib.redirect_stdout(said), mock.patch.object(sys, "argv", ["run_server.py", "make-package", "--data", str(self.dir / "data"), "--public-host", "127.0.0.1", "--classic-launcher",
                      "--package", str(self.dir / "nowhere"), "--out", str(self.out)]):
            code = run_server.main()
        self.assertEqual(code, 1)
        self.assertTrue(said.getvalue().startswith("The launcher was not made: There is no unpacked Ironsight Original in"), said.getvalue())


if __name__ == "__main__":
    unittest.main()
