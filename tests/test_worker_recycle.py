# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 4: a match worker over "worker_recycle_mb" restarts itself once idle, as one on old code does."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class Client:
    CODE_VERSION = 99
    sessions = ()


class Recycle(unittest.TestCase):
    def setUp(self):
        for name, val in (("WORKER_INDEX", 2), ("_worker_active", lambda: []), ("_log_event", lambda *a, **k: None)):
            p = mock.patch.object(lf, name, val)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(lf._WORKER, {"client": Client()})
        p.start()
        self.addCleanup(p.stop)
        saved = dict(lf._WORKER_IDLE)
        lf._WORKER_IDLE.clear()
        self.addCleanup(lambda: (lf._WORKER_IDLE.clear(), lf._WORKER_IDLE.update(saved)))

    def due(self, mb, **settings):
        with mock.patch.object(lf, "match_settings", lambda: dict(settings)), \
                mock.patch.object(lf, "_own_mb", lambda: mb):
            lf._WORKER_IDLE["ctx"] = -1e9
            first = lf._worker_restart_due(now=1000.0)
            return first or lf._worker_restart_due(now=1000.0 + lf.WORKER_RESTART_IDLE + 1)

    def test_big_and_idle_restarts(self):
        self.assertTrue(self.due(1500, worker_recycle_mb=900))

    def test_small_stays(self):
        self.assertFalse(self.due(500, worker_recycle_mb=900))

    def test_off_by_default(self):
        self.assertFalse(self.due(5000))

    def test_busy_stays(self):
        with mock.patch.object(lf, "_worker_active", lambda: [1]):
            self.assertFalse(self.due(1500, worker_recycle_mb=900))


if __name__ == "__main__":
    unittest.main()
