# SPDX-License-Identifier: AGPL-3.0-only
"""Where the tests find the recorded match 17.rep (Nov 18: the upload they
pointed at went with the Nov 16 workspace reset, and 307 tests had been
skipped since). The repo keeps it in data-files/17.rep."""
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_OLD = "game/replay/17.rep"
_CANDIDATES = (os.path.join(_HERE, "..", "data-files", "17.rep"),          # a checkout with data-files beside
               os.path.join(_HERE, "..", "..", "data-files", "17.rep"),    # the server repo (server/sightline_dev)
               "data-files/17.rep",                 # a workspace
               _OLD)
REPLAY_17 = next((os.path.normpath(p) for p in _CANDIDATES if os.path.isfile(p)), _OLD)

# The update scripts: in the server repo beside the
# tests; the dev copy has none, so a checkout of the repo
_DEPLOYS = (os.path.join(_HERE, "..", "..", "deploy"), "deploy")
DEPLOY = next((os.path.normpath(p) for p in _DEPLOYS if os.path.isfile(os.path.join(p, "update_server.py"))),
              os.path.normpath(_DEPLOYS[0]))

# tests/corpus/: one complete official recording per mode (Nov 18, from
# a player's 99 recordings), in the server repo's tests/
_CORPORA = (os.path.join(_HERE, "..", "..", "tests", "corpus"), os.path.join(_HERE, "..", "tests", "corpus"),
            "tests/corpus")
CORPUS = next((os.path.normpath(p) for p in _CORPORA if os.path.isdir(p)), os.path.normpath(_CORPORA[0]))
