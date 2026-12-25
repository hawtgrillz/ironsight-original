# SPDX-License-Identifier: AGPL-3.0-only
"""The bots' tables of all maps are held packed, one entry a map (Dec 24, login_flow._PerMap): the same content as the files."""
import json
import unittest

from sightline_dev import login_flow as lf


class Packed(unittest.TestCase):
    def setUp(self):
        for path in (lf.NAV_PATH, lf.CLIMBS_PATH, lf.HEAT_PATH):
            lf._JSON_CACHE.pop(path, None)

    def test_every_map_is_what_the_file_has(self):
        for path, inside in ((lf.NAV_PATH, None), (lf.CLIMBS_PATH, "maps"), (lf.HEAT_PATH, "maps")):
            with open(path, encoding="utf-8") as fh:
                file = json.load(fh)
            doc = lf._load_json_cached(path, {})
            if inside:
                self.assertEqual({k: v for k, v in file.items() if k != inside}, {k: v for k, v in doc.items() if k != inside})
                file, doc = file[inside], doc[inside]
            self.assertEqual(list(file), list(doc))
            for name in file:
                self.assertEqual(json.dumps(file[name]), json.dumps(doc[name]), (path, name))       # (order and 1 / 1.0 too)

    def test_the_paths_stay_one_object(self):
        doc = lf._load_json_cached(lf.NAV_PATH, {})
        self.assertIs(doc.get("tower"), lf._load_json_cached(lf.NAV_PATH, {}).get("tower"))
        self.assertIsNone(doc.get("no such map"))
        self.assertNotIn("no such map", doc)


if __name__ == "__main__":
    unittest.main()
