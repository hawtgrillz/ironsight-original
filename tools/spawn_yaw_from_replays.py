# SPDX-License-Identifier: AGPL-3.0-only
"""Build sightline_dev/spawn_yaw.json: which way a character faces when it
spawns at each official spawn point, per map.

  python3 tools/spawn_yaw_from_replays.py OUT.json REPLAY...

Every CharacterResurrection 8d / ResurrectionOtherCharacter bd the official
server sent ends with the character's spawn: f32 HP, f32, 3 x f32 position,
f32 pitch, f32 yaw, f32 roll, 3 bytes. Kept: each point (to 25 cm) with the
yaw it was given most often."""
import collections
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import protocol_diff as pd          # noqa: E402
import nav_from_replays as nv       # noqa: E402


def collect(paths):
    pts = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    for path in paths:
        mp = nv.map_of(path)
        if mp is None:
            continue
        for m in pd.official_matches([path]):
            for _t, d, op, p in m["msgs"]:
                if d != "S" or op not in (0x8D, 0xBD) or len(p) < 60:
                    continue
                tail = p[-35:]
                hp = struct.unpack_from("<f", tail, 0)[0]
                x, y, z = struct.unpack_from("<3f", tail, 8)
                pitch, yaw, roll = struct.unpack_from("<3f", tail, 20)
                if not (0 < hp <= 1000) or abs(pitch) > 1 or abs(roll) > 1 or not -360 <= yaw <= 360:
                    continue
                if max(abs(x), abs(y), abs(z)) > 30000:
                    continue
                key = (round(x / 25) * 25, round(y / 25) * 25, round(z / 25) * 25)
                pts[mp][key][round(yaw, 1)] += 1
    out = {}
    for mp, d in sorted(pts.items()):
        out[str(mp)] = [[k[0], k[1], k[2], c.most_common(1)[0][0]] for k, c in sorted(d.items())]
    return out


def main(out_path, paths):
    data = collect(paths)
    doc = {"comment": __doc__.strip().splitlines()[0] + " [x, y, z, yaw] per map.", "maps": data}
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
    for mp, lst in data.items():
        print(mp, len(lst))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
