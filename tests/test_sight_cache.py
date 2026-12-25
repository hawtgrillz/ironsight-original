# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 29: sight grids unpacked once into a cache folder and mapped from there
(sight3d._mapped), so a match start no longer unpacks a 20-60 MB grid in every process."""
from pathlib import Path
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import sight3d  # noqa: E402


class SightCache(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.src = os.path.join(self.dir, "duel.bin")
        shutil.copy(os.path.join(sight3d.SIGHT_DIR, "duel.bin"), self.src)
        self.cache = os.path.join(self.dir, "cache")

    def test_mapped_matches_unpacked(self):
        plain = sight3d.read(self.src, cache=False)
        with mock.patch.object(sight3d, "CACHE_DIR", self.cache):
            first = sight3d.read(self.src)
            files = os.listdir(self.cache)
            second = sight3d.read(self.src)              # from the cache file
        self.assertEqual(len(files), 1)
        self.assertIsNotNone(getattr(second, "mapped", None))
        self.assertEqual(bytes(second.bits), bytes(plain.bits))
        self.assertEqual(bytes(second.blocks), bytes(plain.blocks))
        self.assertEqual(bytes(first.bits[:1000]), bytes(plain.bits[:1000]))
        p = (plain.ox + 300, plain.oy + 150, plain.oz + 300)
        self.assertEqual(second.solid_at(p), plain.solid_at(p))

    def test_last_load_says_how(self):
        # Nov 29 (netcode follow-up 2): the match_map event tells kept / mapped / made / unpacked apart
        with mock.patch.object(sight3d, "CACHE_DIR", self.cache), mock.patch.object(sight3d, "SIGHT_DIR", self.dir), \
                mock.patch.dict(sight3d._loaded, clear=True), mock.patch.dict(sight3d.LAST_LOAD, clear=True):
            sight3d.grid_for("duel")
            self.assertEqual(sight3d.LAST_LOAD["duel"][0], "made")
            sight3d.grid_for("duel")
            self.assertEqual(sight3d.LAST_LOAD["duel"], ("kept", 0))
            sight3d._loaded.clear()
            sight3d.grid_for("duel")
            self.assertEqual(sight3d.LAST_LOAD["duel"][0], "mapped")
        with mock.patch.object(sight3d, "CACHE_DIR", None), mock.patch.dict(os.environ, {"IRONSIGHT_SIGHT_CACHE": ""}), \
                mock.patch.object(sight3d, "SERVER_LAYOUT", False), mock.patch.object(sight3d, "SIGHT_DIR", self.dir), \
                mock.patch.dict(sight3d._loaded, clear=True), mock.patch.dict(sight3d.LAST_LOAD, clear=True):
            sight3d.grid_for("duel")
            self.assertEqual(sight3d.LAST_LOAD["duel"][0], "unpacked")
        with open(os.path.join(os.path.dirname(sight3d.__file__), "login_flow.py"), encoding="utf-8") as fh:
            self.assertIn("sight_load=", fh.read())

    def test_a_changed_grid_replaces_its_cache(self):
        with mock.patch.object(sight3d, "CACHE_DIR", self.cache):
            sight3d.read(self.src)
            before = set(os.listdir(self.cache))
            shutil.copy(os.path.join(sight3d.SIGHT_DIR, "airport_duel.bin"), self.src)    # another grid, same name
            sight3d.read(self.src)
            after = set(os.listdir(self.cache))
        self.assertEqual(len(after), 1)
        self.assertNotEqual(before, after)

    def test_off_without_a_folder(self):
        with mock.patch.object(sight3d, "CACHE_DIR", None), mock.patch.dict(os.environ, {"IRONSIGHT_SIGHT_CACHE": ""}), \
                mock.patch.object(sight3d, "DATA_DIR", os.path.join(self.dir, "no-data-here")):
            g = sight3d.read(self.src)
        self.assertIsNone(getattr(g, "mapped", None))

    def test_next_to_the_servers_data_without_the_variable(self):
        # (Nov 29) the servers load new code without a restart: run_server's variable can be missing
        data = os.path.join(self.dir, "data")
        os.makedirs(data)
        with mock.patch.object(sight3d, "CACHE_DIR", None), mock.patch.dict(os.environ, {"IRONSIGHT_SIGHT_CACHE": ""}), \
                mock.patch.object(sight3d, "DATA_DIR", data), mock.patch.object(sight3d, "SERVER_LAYOUT", True):
            g = sight3d.read(self.src)
        self.assertIsNotNone(getattr(g, "mapped", None))
        self.assertTrue(os.listdir(os.path.join(data, "sight_cache")))

    def test_unwritable_cache_falls_back(self):
        with mock.patch.object(sight3d, "CACHE_DIR", os.path.join(self.dir, "missing", "\0bad")):
            g = sight3d.read(self.src)
        self.assertIsNone(getattr(g, "mapped", None))
        self.assertGreater(len(g.bits), 0)


if __name__ == "__main__":
    unittest.main()
