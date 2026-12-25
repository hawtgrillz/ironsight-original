# SPDX-License-Identifier: AGPL-3.0-only
import tempfile, unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.configguard import ConfigGuard, restore_identity


class Log:
    def __init__(self): self.events = []
    def write(self, ev, **kw): self.events.append(ev)


class ConfigGuardTests(unittest.TestCase):
    def test_restores_blank_login_id_only(self):
        data = b"[voice]\r\nid=\r\n[login]\r\nid=\r\nsave=1\r\n"
        self.assertEqual(restore_identity(data),
                         b"[voice]\r\nid=\r\n[login]\r\nid=local\r\nsave=1\r\n")
        self.assertIsNone(restore_identity(b"[login]\r\nid=local\r\n"))

    def test_check_once_writes_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.ini"
            p.write_bytes(b"[login]\r\nid=\r\n")
            log = Log()
            g = ConfigGuard(p, log)
            self.assertTrue(g.check_once())
            self.assertEqual(p.read_bytes(), b"[login]\r\nid=local\r\n")
            self.assertFalse(g.check_once())
            self.assertEqual(log.events, ["config_restored"])


if __name__ == "__main__":
    unittest.main()
