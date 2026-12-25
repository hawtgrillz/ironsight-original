# SPDX-License-Identifier: AGPL-3.0-only
"""sightline_dev/item_table.json: which items of the game need a level entry (message DB, login_flow.item_stats).

Made from the game's own item list alone, script\\item_list.xml in data\\script.wpg:

    python3 -I tools/make_item_table.py <data/script.wpg or item_list.xml> [sightline_dev/item_table.json]

The rule is the game's program's (ironsight.exe of the last version, 2025):
  - 0x140271d90 reads one entry: u8 item type, u16 base index, i32 exp, i16 level. It looks type and base up in the item
    list and skips an entry the list doesn't know. The rest goes into one of 11 lists, by type (0 to 10), under its base.
  - 0x140270641 gives each item of the inventory its entry: same type (below 11), same base. An item without one keeps
    nothing there, and the screens that show a level read through it (0x140163db2, 0x14020ac9b ...): the game closes.
So the server has to send one entry for every type below 11 and every base index the item list has for it.
The official recordings hold entries of guns (type 0) only: they start in a match, after the login.

{"bases_by_type": {"<type>": [base, ...]}, "game_table": ..., "sha256": of the decrypted item_list.xml}

A launcher's changed script.wpg is refused (the Revival's own guns are added by the server: login_flow._test_gun_bases)."""
import hashlib
import json
import os
import sys
import xml.etree.ElementTree as ET

TYPES = 11                       # the program's lists: item types 0 to 10
ENTRY = "script\\item_list.xml"
GAME_SHA256 = "e21ff4d3b4e6a861213984b60792471b072d010f2da6f5b2de5b8aa36492bcab"      # the last official version's table
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sightline_dev", "item_table.json")


def bases_by_type(content: bytes) -> dict:
    """{"0": [1, 2, ...], ...}: every base index of each item type the game keeps levels for"""
    found = {t: set() for t in range(TYPES)}
    for row in ET.fromstring(content).iter("item"):
        kind, base = row.findtext("itemtype"), row.findtext("baseindex")
        if kind and base and int(kind) < TYPES:
            found[int(kind)].add(int(base))
    return {str(t): sorted(b) for t, b in found.items() if b}


def item_list(path: str) -> bytes:
    """item_list.xml, decrypted, out of a script.wpg or a file that already is it"""
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:4] != b"RPKG":
        return data
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import wpg_extract                       # (the archive reader: not in the public copy, which takes item_list.xml)
    offset, size, flags = next((o, s, f) for n, o, s, f in wpg_extract.entries(data) if n.lower() == ENTRY)
    return wpg_extract.unpack(data[offset:offset + size], flags)


def table(content: bytes) -> dict:
    return {"comment": "Item types and base indexes that get a level entry at login. Made by tools/make_item_table.py from "
                       "the game's own item list.",
            "game_table": ENTRY, "sha256": hashlib.sha256(content).hexdigest(),
            "bases_by_type": bases_by_type(content)}


def main(argv) -> int:
    if len(argv) not in (2, 3):
        print(__doc__)
        return 2
    content = item_list(argv[1])
    doc = table(content)
    if doc["sha256"] != GAME_SHA256:
        print("this is not the game's own item list (a launcher changed it, or it is another version):", doc["sha256"])
        return 1
    with open(argv[2] if len(argv) == 3 else OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(doc, fh, separators=(",", ":"))
        fh.write("\n")
    print({t: len(b) for t, b in doc["bases_by_type"].items()}, sum(map(len, doc["bases_by_type"].values())), "entries")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
