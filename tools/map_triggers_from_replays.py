# SPDX-License-Identifier: AGPL-3.0-only
"""Build map_triggers.json: what the official server sent after a player
pressed a map object's trigger (C 98 input_*), per map and trigger.

  python3 tools/map_triggers_from_replays.py REPLAY_LIST OUT.json [TRG_DIR]

For every press in the replays, the server's 98 (trigger events) and c4
(trigger state) messages in the next WINDOW ms are collected (stopping at the
next press). Events of other things that happened to fall in the window are
dropped by consensus: an event (name + its n-th repeat) is kept when it shows
up in at least KEEP_SHARE of the presses of that trigger (with others'
presses in, also at about the same time after each: STEADY_MS, median
deviation) (all of them when
there are fewer than 3, and then the chain ends at its first quiet spell of
QUIET_GAP). The kept events of the press that has most of them become the
template: [ms after the press, payload hex].

Presses by the other players in the match are in the replays too, as the
server's answer only: a burst of 98/c4 at one moment whose last 98 is
main_<X> with that player's id, with no input_ from the recording player
before it. Each such burst counts as a press of input_f_<X> (the name the
game's .trg files give the key trigger of object <X>) INFER_LATENCY_MS
before the burst, for triggers the recording players pressed fewer than
INFER_BELOW times themselves (Station's elevators: none of the 16 Station
replays has an own press, 60 have someone else's).
"""
import collections
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import protocol_diff as pd          # noqa: E402
import nav_from_replays as nv       # noqa: E402

WINDOW = 32000
KEEP_SHARE = 0.6
QUIET_GAP = 10000     # ms
STEADY_MS = 750       # a chain's event comes at the same time after every press (median deviation)
TAIL_GAP_MS = 8000    # after the last finish, a chain ends at its first quiet spell this long
NOT_CHAINS = ("sw_crane",)   # Dam's crane switches cycle on their own, at no fixed time after a gate press
INFER_BELOW = 3
INFER_LATENCY_MS = 22   # official: the answer came 15-70 ms after the press (median ~22)
BURST_MS = 30
SKIP = ("dom_", "install", "defuse", "dem_", "bomb",   # SND / Secure Point events of the mode
        "_enter", "_leave")   # walk-through doors (map_zones.json): someone passing by


def name_of(op, p):
    return p[2:2 + p[1]].decode("latin1", "replace") if op == 0x98 else "c4:" + p[1:9].hex()


def collect(msgs, start, t, keys=None):
    """The server's 98/c4 from msgs[start:] within WINDOW ms of t, up to the
    recording player's next press (and, with keys, up to the burst of anyone
    else's next press of a key trigger)."""
    seq, seen = [], collections.Counter()
    for x in msgs[start:start + 6000]:
        if x[0] - t > WINDOW:
            break
        if x[1] == "C" and x[2] == 0x98 and x[3][2:2 + x[3][1]].startswith(b"input_"):
            break
        if keys is not None and seq and x[1] == "S" and x[2] == 0x98 and x[0] - t > BURST_MS + INFER_LATENCY_MS:
            nm = name_of(x[2], x[3])
            q = x[3]
            if (nm.startswith("main_") and "input_f_" + nm[5:] in keys
                    and q[2 + q[1]:2 + q[1] + 4] != bytes(4)):
                # someone pressed again: drop that press's burst, already collected
                seq = [e for e in seq if e[0] < x[0] - t - BURST_MS]
                break
        if x[1] == "S" and x[2] in (0x98, 0xC4):
            nm = name_of(x[2], x[3])
            if any(s in nm for s in SKIP):
                continue
            seen[nm] += 1
            seq.append((int(x[0] - t), "%s#%d" % (nm, seen[nm]), x[3].hex()))
    return seq


def first_delay(msgs, start, t):
    for x in msgs[start:start + 200]:
        if x[1] == "S" and x[2] in (0x98, 0xC4):
            return x[0] - t
    return WINDOW


def tidy(events, keys=None):
    """A template's events without what doesn't belong to its press:
    another press of a key trigger in the window (its main_ burst on), a
    moving object starting again after its finish (moved by someone else),
    what comes long after the last finish (a round reset 26 s later on
    Island), and events of things that run on their own (NOT_CHAINS)."""
    def name(h):
        p = bytes.fromhex(h)
        return p[2:2 + p[1]].decode("latin1", "replace") if p[0] == 0x98 else ""
    events = [e for e in events if not any(x in name(e[1]) for x in NOT_CHAINS)]
    if not events:
        return events
    t0 = events[0][0]
    for t, h in events:
        nm = name(h)
        if (t > t0 + BURST_MS and nm.startswith("main_") and keys is not None
                and "input_f_" + nm[5:] in keys):
            events = [e for e in events if e[0] < t - BURST_MS]
            break
    # an object that starts again after its finish: someone moved it again
    # (Cruise's bar on another button's press)
    done = {}
    for t, h in events:
        nm = name(h)
        obj = bytes.fromhex(h)[2 + bytes.fromhex(h)[1] + 4:][:8] if nm else None
        if nm.startswith(("fin_mov_", "fin_ani_")):
            done.setdefault(obj, t)
        elif nm.startswith(("mov_obj_", "run_ani_")) and obj in done and t > done[obj]:
            events = [e for e in events if e[0] < t - BURST_MS]
            break
    fins = [t for t, h in events if name(h).startswith(("fin_mov_", "fin_ani_"))]
    if fins:
        last = max(fins)
        prev = last
        for k, (t, _h) in enumerate(events):
            if t <= last:
                continue
            if t - prev > TAIL_GAP_MS:
                events = events[:k]
                break
            prev = t
    return events


def key_triggers(trg_dir):
    """Names of the triggers the game sends when F is pressed on an object."""
    names = set()
    if not trg_dir:
        return None
    for fn in os.listdir(trg_dir):
        if fn.endswith(".trg"):
            text = open(os.path.join(trg_dir, fn), encoding="utf-8", errors="replace").read()
            names.update(re.findall(r'<trigger name="([^"]+)" stand="client"[^>]*type="usekey"', text))
    return names


def main(listing, out_path, trg_dir=None):
    keys = key_triggers(trg_dir)
    occ = collections.defaultdict(list)
    inferred = collections.defaultdict(list)
    for path in open(listing).read().split():
        mp = nv.map_of(path)
        if mp is None:
            continue
        for m in pd.official_matches([path]):
            msgs = m["msgs"]
            last_input = -10 ** 9
            for i, (t, d, op, p) in enumerate(msgs):
                if not (op == 0x98 and len(p) > 6):
                    continue
                name = p[2:2 + p[1]].decode("latin1", "replace")
                if d == "C":
                    if not name.startswith("input_"):
                        continue
                    last_input = t
                    presser = p[2 + p[1]:2 + p[1] + 4]
                    occ[(mp, name)].append({"presser": presser.hex(), "seq": collect(msgs, i + 1, t),
                                            "delay": first_delay(msgs, i + 1, t)})
                    continue
                # someone else's press: the last 98 of a burst is main_<X> with a player
                if not name.startswith("main_") or any(x in name for x in SKIP):
                    continue
                player = p[2 + p[1]:2 + p[1] + 4]
                if player == bytes(4) or t - last_input < 2000:
                    continue
                if any(x[1] == "S" and x[2] == 0x98 and x[0] - t <= 1 for x in msgs[i + 1:i + 3]):
                    continue
                # the burst's first 98/c4 (other messages can sit in between)
                j = k = i
                while k > 0 and t - msgs[k - 1][0] <= BURST_MS:
                    k -= 1
                    if msgs[k][1] == "S" and msgs[k][2] in (0x98, 0xC4):
                        j = k
                t0 = msgs[j][0] - INFER_LATENCY_MS
                inferred[(mp, "input_f_" + name[len("main_"):])].append(
                    {"presser": player.hex(), "seq": collect(msgs, j, t0, keys or set()),
                     "delay": INFER_LATENCY_MS, "inferred": True})
    for key, presses in inferred.items():
        if keys is not None and key[1] not in keys:
            continue
        if len(occ.get(key, [])) < INFER_BELOW and len(presses) >= 2:
            occ[key].extend(presses)
    out = {}
    for (mp, name), presses in sorted(occ.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        n = len(presses)
        need = n if n < 3 else math.ceil(KEEP_SHARE * n)
        count = collections.Counter(lbl for o in presses for lbl in {e[1] for e in o["seq"]})
        keep = {lbl for lbl, c in count.items() if c >= need}
        if n >= 3 and any(o.get("inferred") for o in presses):
            # what runs on its own (Station's train every 32 s) or someone
            # else's press falls in the window at any time; the chain's own
            # events come at the same time after every press
            at = collections.defaultdict(list)
            for o in presses:
                first = {}
                for t, lbl, _h in o["seq"]:
                    first.setdefault(lbl, t)
                for lbl, t in first.items():
                    at[lbl].append(t)
            def spread(v):
                v = sorted(v)
                mid = v[len(v) // 2]
                dev = sorted(abs(x - mid) for x in v)
                return dev[len(dev) // 2]
            keep = {lbl for lbl in keep if spread(at[lbl]) <= STEADY_MS}
            mid = {lbl: sorted(v)[len(v) // 2] for lbl, v in at.items()}
            def score(o):
                return sum(1 for t, lbl, _h in o["seq"] if lbl in keep and abs(t - mid[lbl]) <= STEADY_MS)
        else:
            def score(o):
                return sum(1 for e in o["seq"] if e[1] in keep)
        if not keep:
            continue
        best = max(presses, key=lambda o: (score(o), -len(o["seq"]), -o.get("delay", WINDOW)))
        events = [[t, h] for t, lbl, h in best["seq"] if lbl in keep
                  and (not any(o.get("inferred") for o in presses) or n < 3
                       or abs(t - mid[lbl]) <= STEADY_MS)]
        if any(o.get("inferred") for o in presses):
            # ends where the next press of a key trigger begins
            for k, (t, h) in enumerate(events):
                p = bytes.fromhex(h)
                nm = p[2:2 + p[1]].decode("latin1", "replace") if p[0] == 0x98 else ""
                if k and t > events[0][0] + BURST_MS and nm.startswith("main_") \
                        and (keys is None or "input_f_" + nm[5:] in keys):
                    events = [e for e in events if e[0] < t - BURST_MS]
                    break
        out.setdefault(str(mp), {})[name] = {"presser": best["presser"], "presses": n,
                                             "events": tidy(events, keys)}
    # Too few presses to tell a chain from whatever else happened: it lasts
    # as long as its closest well-recorded sibling on the map (the most
    # letters in common: input_f_t_bar2_1f -> input_f_t_bar1_1f), plus a
    # second; with no sibling it ends at its first quiet spell.
    for mp, triggers in out.items():
        good = {k: v for k, v in triggers.items() if v["presses"] >= 3 and v["events"]}
        for name, v in triggers.items():
            if v["presses"] >= 3:
                continue
            def common(a, b=name):
                k = 0
                while k < min(len(a), len(b)) and a[k] == b[k]:
                    k += 1
                return k
            sib = max(good, key=common) if good else None
            ev = v["events"]
            if sib is not None:
                limit = good[sib]["events"][-1][0] + 1000
                v["events"] = [e for e in ev if e[0] <= limit]
                v["like"] = sib
                if len(v["events"]) > 1.5 * len(good[sib]["events"]):
                    v["events"] = []      # mostly other things: better nothing than noise
            else:
                for k in range(1, len(ev)):
                    if ev[k][0] - ev[k - 1][0] > QUIET_GAP:
                        v["events"] = ev[:k]
                        break
    for mp in list(out):
        out[mp] = {k: v for k, v in out[mp].items() if v["events"]}
    for mp, triggers in sorted(out.items()):
        for name, v in sorted(triggers.items()):
            ev = v["events"]
            print(mp, name, "presses", v["presses"], "events", len(ev), "lasts", ev[-1][0] if ev else 0, "ms",
                  "(like %s)" % v["like"] if "like" in v else "")
    json.dump(out, open(out_path, "w"), indent=0)
    return


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
