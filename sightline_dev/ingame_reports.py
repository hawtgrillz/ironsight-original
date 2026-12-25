# SPDX-License-Identifier: AGPL-3.0-only
"""!report in the game's chat (Nov 18, the owner's yes): a bug
report filed from inside the match, with what the server knows about it.

The player types; the server they play on adds
where they are (server, map, mode, room, position) and when, and files it
on the main server (on a regional server through the shared region API:
shared.py "reports"). The main server's Discord bot turns each filed report
into a post, which then gets its R-number and the server
logs around its time like any other post (discord_bot._ingame_reports).

Kept small: one report per account per REPORT_GAP seconds, REPORTS_PER_DAY
a day, text REPORT_MIN..REPORT_MAX characters, no @-mentions.

(Dec 22) "!bug" (login_flow.bug_lines) files the same way, its text may be
empty, and it brings the player's flight record (flightrec.py) along as
context "record": kept beside the context, cleaned again here. post_lines()
is the short public part; the bot posts it with the last SHORT_SECONDS as a
file and keeps the whole record in the report's folder (save_record). On
somebody else's server (self_hosted) file_here() writes all of it into
data/bug_reports/ instead.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

from . import datadir
from . import flightrec
from .shared import shared

FOLDER = datadir.path("ingame_reports")
HERE = datadir.path("bug_reports")     # self_hosted
REPORT_MIN = 8
REPORT_MAX = 300
REPORT_GAP = 60.0
REPORTS_PER_DAY = 10
_LOCK = threading.Lock()
# what the server adds to a report; "kind": "player" (the report button, login_flow.user_report) with the
# reported player ("target" account, "target_handle"), the popup's "reason" and "entity", the match's "players"
CONTEXT_KEYS = ("server", "map", "mode", "room", "pos", "in_match",
                "cmd", "after_s",         # !bug / !report with a record; s since the match they mean ended
                "kind", "target", "target_handle", "reason", "entity", "players")
_CONTROL = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u2028-\u202e\u2066-\u2069]")


def clean_text(text: str) -> str:
    """One line, no control or direction marks, mentions and links defused."""
    text = _CONTROL.sub(" ", str(text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    text = text.replace("@", "@\u200b")              # no @everyone / @role pings
    text = re.sub(r"(?i)\b(https?)://", r"\1[:]//", text)   # no clickable links
    return text[:REPORT_MAX]


_ADDRESS = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?(?![\w.])|(?<![\w:])(?:[0-9a-fA-F]{1,4}:){3,7}[0-9a-fA-F]{0,4}(?![\w:])"
                      r"|[\w.+-]+@\u200b?[\w-]+\.[\w.]+")


def public_text(text: str) -> str:
    """What the player typed, without network and e-mail addresses: it goes into a public post."""
    return _ADDRESS.sub("[address removed]", str(text or ""))


def _book_path(folder: str) -> str:
    return os.path.join(folder, "_book.json")


@shared("reports")
def file(account: int, handle: str, text: str, context: dict | None = None, region: str | None = None,
         folder: str | None = None, now: float | None = None) -> dict:
    """File one report: {"ok": True, "id": <file id>} or {"ok": False, "why": "short" | "wait" | "day"}."""
    return _file(folder or FOLDER, _write_doc, account, handle, text, context, region, now)


def _write_doc(folder: str, rid: str, doc: dict) -> None:
    tmp = os.path.join(folder, f".{rid}.json")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False)
    os.replace(tmp, os.path.join(folder, f"{rid}.json"))


def file_here(account: int, handle: str, text: str, context: dict | None = None, folder: str | None = None,
              now: float | None = None) -> dict:
    """(self_hosted: no Discord) The same report as a text file and a json in data/bug_reports/ on this PC."""
    def write(folder, rid, doc):
        name = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(doc["time"])) + f"_{doc['account']}"
        lines = post_lines(doc, doc["handle"], plain=True)
        with open(os.path.join(folder, name + ".txt"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines + ["", *_record_text(doc)]) + "\n")
        with open(os.path.join(folder, name + ".json"), "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, indent=1)
    return _file(folder or HERE, write, account, handle, text, context, None, now)


def _file(folder: str, write, account, handle, text, context, region, now) -> dict:
    now = time.time() if now is None else float(now)
    text = clean_text(text)
    ctx = context if isinstance(context, dict) else {}
    if len(text) < REPORT_MIN and ctx.get("cmd") != "bug":
        return {"ok": False, "why": "short"}
    account = int(account)
    with _LOCK:
        os.makedirs(folder, exist_ok=True)
        try:
            with open(_book_path(folder), encoding="utf-8") as fh:
                book = json.load(fh)
        except (OSError, ValueError):
            book = {}
        mine = [t for t in book.get(str(account), []) if now - t < 86400]
        if mine and now - max(mine) < REPORT_GAP:
            return {"ok": False, "why": "wait", "seconds": int(REPORT_GAP - (now - max(mine))) + 1}
        if len(mine) >= REPORTS_PER_DAY:
            return {"ok": False, "why": "day"}
        rid = f"{int(now * 1000)}_{account}"
        doc = {"id": rid, "time": now, "account": account, "handle": clean_text(handle)[:40],
               "text": text, "region": re.sub(r"[^a-z0-9_]", "", str(region or ctx.get("region") or ""))[:16],
               "context": {k: ctx[k] for k in CONTEXT_KEYS
                           if k in ctx and isinstance(ctx[k], (str, int, float, bool, list))}}
        record = flightrec.clean_record(ctx.get("record"))
        if record is not None:
            doc["record"] = record
        write(folder, rid, doc)
        book = {a: [t for t in ts if now - t < 86400] for a, ts in book.items()}
        book[str(account)] = mine + [now]
        with open(_book_path(folder) + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(book, fh)
        os.replace(_book_path(folder) + ".tmp", _book_path(folder))
    return {"ok": True, "id": rid}


def title(doc: dict) -> str:
    text = public_text(doc.get("text") or "")
    if text:
        return text[:90]
    if (doc.get("context") or {}).get("cmd") != "bug":
        return "In-game report"
    m = (doc.get("record") or {}).get("match") or {}
    where = f" on {flightrec.map_name(m['map'])}" if m.get("map") and (
        flightrec.in_match_now(doc["record"]) or flightrec.since_match(doc["record"]) is not None) else ""
    return "Something just broke" + where


def post_lines(doc: dict, who: str, plain: bool = False) -> list[str]:
    """The short part of a !bug / !report with a record, for a public post. who: how the reporter is named there."""
    ctx = doc.get("context") or {}
    text = public_text(doc.get("text") or "") or "(no text: something just broke, look at the log)"
    when = int(doc.get("time") or 0)
    lines = [(f"Reported in game by {who}" if plain else f"**Reported in game** by {who}") + f" with !{ctx.get('cmd') or 'bug'}",
             f"\"{text}\"" if plain else f"> {text}"]
    lines += flightrec.facts(doc.get("record"), str(ctx.get("server") or doc.get("region") or ""))
    if ctx.get("room"):
        lines.append("In a custom room")
    lines.append("When: " + (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when)) if plain else f"<t:{when}:f>"))
    return lines


def short_text(doc: dict) -> str:
    """The last minute and a half, for the file under the public post; "" without a record."""
    rows = flightrec.timeline(doc.get("record") or {}, short=True)
    if not rows:
        return ""
    since = "the match's end" if flightrec.since_match(doc["record"]) is not None else "the report"
    return (f"What the server saw this player do, oldest first (minutes:seconds, counted from {since}).\n"
            "Other players are never named here.\n\n" + "\n".join(rows) + "\n")


def _record_text(doc: dict) -> list[str]:
    """The whole record as one text, with the server's clock (UTC, as in the logs) and the ids."""
    record = doc.get("record") or {}
    m = record.get("match") or {}
    head = [f"Report {doc.get('id')}, filed {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(float(doc.get('time') or 0)))} UTC"
            f", account {doc.get('account')}, server {(doc.get('context') or {}).get('server') or doc.get('region') or '?'}"
            f", process {'worker ' + str(m['worker']) if m.get('worker') else 'main'}",
            f"Match: map {m.get('map')} ({m.get('map_id')}), mode {m.get('mode')}"
            + "".join(f", {k} {time.strftime('%H:%M:%S', time.gmtime(float(m[v])))}"
                      for k, v in (("joined", "t0"), ("live", "live"), ("last seen", "last"), ("over", "end")) if m.get(v))
            + (f" ({m['how']})" if m.get("how") else ""), ""]
    rows = flightrec.timeline(record, private=True)
    return head + (rows or ["(the server had no record of this player)"])


def save_record(doc: dict, folder: str) -> str | None:
    """The whole record into a report's private folder: flight.txt to read, flight.json for tools. The text's path."""
    if not doc.get("record"):
        return None
    path = os.path.join(folder, "flight.txt")
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"\"{doc.get('text') or ''}\"\n" + "\n".join(_record_text(doc)) + "\n")
    with open(os.path.join(folder, "flight.json"), "w", encoding="utf-8") as fh:
        json.dump(doc["record"], fh, separators=(",", ":"))
    return path


def pending(folder: str | None = None) -> list:
    """Filed reports the bot hasn't posted yet, oldest first."""
    folder = folder or FOLDER
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json") and not n.startswith(("_", ".")))
    except OSError:
        return []
    out = []
    for n in names:
        try:
            with open(os.path.join(folder, n), encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict) and not doc.get("posted"):
            doc["_file"] = os.path.join(folder, n)
            out.append(doc)
    return out


def mark_posted(doc: dict, post: dict) -> None:
    """Remember the bot's post for a filed report (kept, not deleted)."""
    path = doc.get("_file")
    if not path:
        return
    keep = {k: v for k, v in doc.items() if k != "_file"}
    keep["posted"] = post
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(keep, fh, ensure_ascii=False)
    os.replace(path + ".tmp", path)
