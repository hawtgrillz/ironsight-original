# SPDX-License-Identifier: AGPL-3.0-only
"""An update that needs a restart waits for the players.

(Dec 23: a restart for new code threw players out of running matches, most of them on the test server: nobody asked
those whether a match was on.) The update script writes data/restart.wanted.json and asks
every minute; this file answers in data/restart.state.json, every few seconds:

* Nobody is in a match, on the way into one or in a waiting room that is counting down: no new match starts any more,
  everyone here reads that the server updates now, those on their results get RESULTS_SECONDS, and then it is "clear": the
  script restarts within its next minute. When it doesn't come, play goes on after GIVE_UP_SECONDS.
* Somebody is: it waits. After "hold_after" seconds (45 minutes) no new match starts, so the running ones are the last.
* A server for PUGs ("kind": "pug") never holds a match back: it is clear only with nobody on it and no PUG set up.

Without the script's file nothing here does anything. The counts are in the live status too ("humans").
"""
from __future__ import annotations

import json
import os
import time

WANTED, STATE = "restart.wanted.json", "restart.state.json"
WANTED_FRESH = 300.0           # the script says it again every minute; silent for this long: it wants nothing any more
RESULTS_SECONDS = 45.0         # a decided match's players may look at their results this long
CLEAR_AFTER = 10.0             # between the chat line and the restart at the least
GIVE_UP_SECONDS, PAUSE_SECONDS = 300.0, 600.0
ON_THE_WAY_SECONDS = 60.0
LINE_NOW = "The server updates now. It's back in about a minute."
LINE_LAST = "This server updates as soon as the last match on it is over. New matches start after that."
LINE_WAIT = "The server is about to update, so no new match starts right now. It's back in about a minute."
LINE_WAIT_LAST = ("The server updates as soon as the running matches are over, so no new match starts right now. "
                  "It's back about a minute after that.")


def _kept(lf) -> dict:
    return lf._KEEP.setdefault("restart_gate", {"held": False, "since": None, "pause": 0.0, "told": set(), "ticked": 0.0,
                                                "ended": {}, "playing": set(), "token": None, "late": False,
                                                "heard": set(),
                                                "born": time.time()})


def people(lf, now: float | None = None) -> dict:
    """account -> "match", "starting", "countdown" or "results", for every human this server would throw out of
    something. (The bots are no players of the match state.)"""
    now = time.monotonic() if now is None else now
    out: dict = {}
    ended = _kept(lf)["ended"]
    over_here = lf._match_over()
    seen = set()

    def note(aid, launch, finished) -> None:
        if not finished:
            ended.pop(launch, None)
            out[aid] = "match"
            return
        seen.add(launch)
        if now - ended.setdefault(launch, now) < RESULTS_SECONDS and out.get(aid) is None:
            out[aid] = "results"
    sessions = [s for s in lf._channel_sessions() if getattr(s, "push", None) is not None]
    online = {s.account_id for s in sessions}
    for p in list(lf.matchstate.MATCH.players.values()):
        if getattr(p.session, "push", None) is not None:
            note(p.account_id, p.launch_id, over_here or p.launch_id in lf._finished)
    router = lf._router()
    for index, st in (router.ready() if router is not None else []):
        for x in st.get("players") or []:
            note(x.get("a"), (index, x.get("a")), bool(st.get("over") or x.get("fin")))
    for launch in [k for k in ended if k not in seen]:
        del ended[launch]
    for aid in lf._coming():
        if aid in online:
            out.setdefault(aid, "starting")
    for aid, placed in list(lf._PLACED.items()):
        if aid in online and now - placed[0] < ON_THE_WAY_SECONDS:
            out.setdefault(aid, "starting")
    for s in sessions:
        if s.launch_id in lf._standby_started and out.get(s.account_id) in (None, "results"):
            out[s.account_id] = "countdown"
    return out


def humans(lf) -> dict:
    """The counts, for the live status and the script."""
    kinds = list(people(lf).values())
    return {**{k: kinds.count(k) for k in ("match", "starting", "countdown", "results")},
            "online": len({s.account_id for s in lf._channel_sessions() if getattr(s, "push", None) is not None}),
            "pugs": len(lf._PUG.get("rooms") or {})}


def _read(path: str):
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def _say(lf, aids, line: str) -> None:
    for aid in aids:
        try:
            lf._push_aid(aid, lf._server_lines(line))
        except Exception:
            pass                       # one player's connection never keeps the others from hearing it


def tick(lf, now: float | None = None, wall: float | None = None) -> dict | None:
    """Every few seconds, in the main process. What it wrote, or None."""
    now = time.monotonic() if now is None else now
    wall = time.time() if wall is None else wall
    kept = _kept(lf)
    kept.setdefault("heard", set())                # (one kept from before this was here)
    folder = os.path.dirname(lf.SETTINGS_PATH)
    want = _read(os.path.join(folder, WANTED))
    if want is not None and float(want.get("seen") or 0) < kept["born"]:
        want = None                    # that restart was this one
        for name in (WANTED, STATE):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
    if want is None or wall - float(want.get("seen") or 0) > WANTED_FRESH:
        if kept["token"] is not None:
            kept.update(held=False, since=None, token=None, late=False, told=set(), playing=set(), pause=0.0)
            try:
                os.remove(os.path.join(folder, STATE))
            except OSError:
                pass
        return None
    if want.get("token") != kept["token"]:
        kept.update(token=want.get("token"), since=None, told=set(), pause=0.0)
    who = people(lf, now)
    counts = humans(lf)
    pug = want.get("kind") == "pug"
    hold_after = float(want.get("hold_after") or 0)
    late = kept["late"] = bool(not pug and not counts["pugs"] and hold_after > 0
                               and wall - float(want.get("since") or wall) >= hold_after)
    # (once nothing new starts, a waiting room's countdown leads nowhere)
    busy = [a for a, k in who.items() if k in ("match", "starting") or (k == "countdown" and not (late or kept["held"]))]
    playing = {a for a, k in who.items() if k == "match"}
    if pug:
        free = not who and not counts["online"] and not counts["pugs"]
    else:
        free = not busy and not counts["pugs"]
    if not free:
        kept["since"] = None
        kept["held"] = late
        if late:
            done = (kept["playing"] - playing) - kept["told"]
            _say(lf, done, LINE_LAST)
            kept["told"] |= done
    elif now >= kept["pause"]:
        if kept["since"] is None:
            kept["since"] = now
            kept["heard"] = set()
            if not pug:
                lf._log_event("restart_ready", humans=counts)
        if not pug:                     # everybody here, and whoever signs in while it is about to happen
            fresh = {s.launch_id: s.account_id for s in lf._channel_sessions() if s.launch_id not in kept["heard"]}
            _say(lf, set(fresh.values()), LINE_NOW)
            kept["heard"] |= set(fresh)
        kept["held"] = not pug
        if now - kept["since"] > GIVE_UP_SECONDS:
            kept.update(held=False, since=None, pause=now + PAUSE_SECONDS)
    else:
        kept["held"] = False
    kept["playing"], kept["ticked"] = playing, now
    clear = kept["since"] is not None and now - kept["since"] >= CLEAR_AFTER and "results" not in who.values()
    doc = {"time": round(wall, 1), "token": kept["token"], "clear": clear, "held": kept["held"], "humans": counts}
    tmp = os.path.join(folder, STATE + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
    os.replace(tmp, os.path.join(folder, STATE))
    return doc


def held(lf, now: float | None = None) -> str | None:
    """No new match may start now: the line that says so, else None."""
    kept = _kept(lf)
    now = time.monotonic() if now is None else now
    if not kept["held"] or now - kept["ticked"] > 30.0:
        return None
    return LINE_WAIT if kept["since"] is not None else LINE_WAIT_LAST
