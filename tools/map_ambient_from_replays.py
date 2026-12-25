# SPDX-License-Identifier: AGPL-3.0-only
"""Build map_ambient.json: the map scripts the official server ran on its own
while a round went on (Titan's rocket test with its blast every 73 s, the
Biolab and Station trains, Dam's water and cranes, Outpost's fences...), per
map. Mart and Airport have none: the official TDM sent nothing on its own
after the opening.

  python3 tools/map_ambient_from_replays.py REPLAY_LIST OUT.json

Every replay that saw the round start (98 main_start_trg) gives each of its
server trigger events (98, and the small c4 trigger states sent with them) a
time from that start. Kept: events nobody caused (player field 0, not a map
trigger chain or a walk-through door, not the mode's own events) whose name
shows up in at least KEEP_SHARE of those replays. The longest such replay is
the tape: [ms from the round start, payload hex]. "period" (the most common
cycle, ms) lets a round that outlasts the tape go round again.
"""
import collections
import json
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import protocol_diff as pd          # noqa: E402
import nav_from_replays as nv       # noqa: E402

KEEP_SHARE = 0.5
C4_NEAR_MS = 40
OPENING_MS = 2000
MODE = ("dom_", "install", "defuse", "dem_", "bomb", "outline", "flag_", "trigger_recove",
        "trigger_goalin", "_send", "goal", "start_trg", "destructible_inst", "gen_domination",
        "_inst_")     # S&D's planted-bomb loops (main_inst_b_lp...): Island's whole tape, Nov 1
PLAYER_NAMES = re.compile(r"(^death\d+$|_die\d*$|_enter$|_leave$)")
SERVER_TRIGGERS = os.path.join(HERE, "..", "sightline_dev", "map_triggers.json")
# Secure Point's zones (scp.OBJECTS) and its markers' object: the recordings'
# round starts set them, and in a tape they put the zones up in every mode
# (Oct 31: extra "Move" markers in Capture the Flag on Station)
MODE_OBJECTS = {"00000000403e8254", "00000040403e8254", "00000080403e8254", "c02348e414019394"}


def chain_names():
    out = collections.defaultdict(set)
    try:
        with open(SERVER_TRIGGERS, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return out
    for mp, trs in data.items():
        for tpl in trs.values():
            for _t, h in tpl["events"]:
                p = bytes.fromhex(h)
                if p[0] == 0x98:
                    out[mp].add(p[2:2 + p[1]].decode("latin1"))
    return out


def chain_objects():
    """The c4 objects a player's press switches (the buttons themselves):
    a recorded press's c4 that fell near a kept event got into the tape and
    switched Dam's gate 1 button off in every round (Oct 31)."""
    out = collections.defaultdict(set)
    try:
        with open(SERVER_TRIGGERS, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return out
    for mp, trs in data.items():
        for tpl in trs.values():
            for _t, h in tpl["events"]:
                if h.startswith("c4"):
                    out[mp].add(h[2:18])
    return out


def ambient(name: str, body: bytes, chains: set) -> bool:
    return (not any(s in name for s in MODE) and not PLAYER_NAMES.search(name)
            and name not in chains and not name.startswith("input_")
            and body[:4] == b"\0\0\0\0")


def collect(listing):
    chains = chain_names()
    buttons = chain_objects()
    runs = collections.defaultdict(list)      # map -> [(length ms, [(ms, name or None, hex)])]
    for path in open(listing).read().split():
        mp = nv.map_of(path)
        if mp is None:
            continue
        for m in pd.official_matches([path]):
            t0 = next((t for t, d, op, p in m["msgs"] if d == "S" and op == 0x98 and len(p) > 2
                       and p[2:2 + p[1]] == b"main_start_trg"), None)
            if t0 is None:
                continue
            # one round: up to the next round start. A Search and Destroy
            # recording goes on into its next rounds, whose map resets
            # (mission layers off, doors, props: snd_round_reset.json) then
            # looked like a script repeating every round, and the tapes of
            # Mart and Airport were nothing else (Nov 1: sent every 65 / 57 s
            # in every mode; the official TDM sent them once, at the start)
            t1 = next((t for t, d, op, p in m["msgs"] if t > t0 + 1000 and d == "S" and op == 0x98
                       and len(p) > 2 and p[2:2 + p[1]] == b"main_start_trg"), None)
            evs = []
            for t, d, op, p in m["msgs"]:
                if d != "S" or t < t0 - 1000 or (t1 is not None and t >= t1):
                    continue
                if op == 0x98 and len(p) > 2:
                    name = p[2:2 + p[1]].decode("latin1", "replace")
                    if ambient(name, p[2 + p[1]:], chains[str(mp)]):
                        evs.append((max(0, t - t0), name, p.hex()))
                elif op == 0xC4 and len(p) < 100:
                    if t - t0 > 0 and p.hex()[2:18] in buttons[str(mp)]:
                        continue          # a player's press, not the map's own script
                    if p.hex()[2:18] in MODE_OBJECTS:
                        continue          # a mode's (Secure Point's zones), not the map's
                    evs.append((max(0, t - t0), None, p.hex()))
            runs[mp].append(((t1 if t1 is not None else m["msgs"][-1][0]) - t0, evs))
    return runs


def build(runs):
    out = {}
    for mp, lst in sorted(runs.items()):
        seen = collections.Counter()
        for _len, evs in lst:
            for name in {n for _t, n, _h in evs if n}:
                seen[name] += 1
        keep = {n for n, c in seen.items() if c >= KEEP_SHARE * len(lst)}
        if not keep:
            continue
        length, evs = max(lst, key=lambda r: r[0])
        named = [(t, n, h) for t, n, h in evs if n in keep]
        times = [t for t, _n, _h in named]
        tape = []
        for t, n, h in evs:
            if n in keep or (n is None and any(abs(t - x) <= C4_NEAR_MS for x in times)):
                tape.append([int(t), h])
        if all(t <= OPENING_MS for t, _h in tape):
            # only the round's opening (the map reset, which the server
            # sends itself): nothing on this map runs on its own
            print(mp, "replays", len(lst), "nothing after the opening: no tape")
            continue
        gaps = collections.defaultdict(list)
        last = {}
        for t, n, _h in named:
            if n in last and t - last[n] > 5000:
                gaps[n].append(t - last[n])
            last[n] = t
        common = max(gaps, key=lambda n: len(gaps[n]), default=None)
        period = int(statistics.median(gaps[common])) if common else None
        out[str(mp)] = {"events": tape, "period": period, "end": int(length),
                        "names": sorted(keep), "replays": len(lst)}
        print(mp, "replays", len(lst), "kept names", len(keep), "tape", len(tape), "events over",
              round(length / 1000), "s, period", period and round(period / 1000, 1))
    return out


def main(listing, out_path):
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(build(collect(listing)), fh, indent=0)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
