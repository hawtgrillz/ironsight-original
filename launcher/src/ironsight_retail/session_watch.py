# SPDX-License-Identifier: AGPL-3.0-only
"""Watch one game session and report how it ended.

Started (hidden, with pythonw) by Start-RetailLab.ps1 right after the game:

  runtime\\pythonw.exe -B -m ironsight_retail.session_watch --pid PID --run-dir DIR
      --host H --version V [--user NAME] [--game-root DIR] [--package-root DIR]

When the game process ends it:
1. waits a few seconds for Windows to finish a crash dump of it
   (%LOCALAPPDATA%\\CrashDumps\\ironsight.exe.<pid>.dmp), and reads only its
   summary: the error code, where it happened, the game's own call stack
   and the names of the modules that were loaded (file names, no folders);
2. takes the last lines of this run's eos-proxy.log, and what the local
   UDP relays refused during the session (udp-relay-<port>.json in
   AccountLaunch: counts and the refused datagrams' sizes and headers);
3. sends that report to the game server over TLS (https://H:32449/report,
   checked against the sign-in certificate pin in client\\ironsight-endpoints.json;
   Dec 7, a player: it used to go over plain HTTP) and keeps a
   copy in the run folder; a report it can't send waits in
   AccountLaunch\\pending-reports and goes with the next session's;
4. leaves a note for the launcher window and opens the launcher again.

It never reads or sends passwords, the saved login, or whole files, and it
does nothing to the game itself.
"""
from __future__ import annotations

import argparse
import datetime
import gzip
import hashlib
import http.client
import json
import os
import re
import platform
import socket
import ssl
import struct
import sys
import threading
import time
import urllib.request
from ironsight_retail.state_dir import state_dir

REPORT_PORT = 32447
REPORT_TLS_PORT = 32449
# Crash summaries name only the game's own modules (game and launcher folders) and these common overlays and hooks,
# which often cause crashes; any other program's module is only counted (Dec 7: the full list could show what else
# a player has installed).
KNOWN_HOOKS = frozenset(n.lower() for n in (
    "gameoverlayrenderer64.dll", "gameoverlayrenderer.dll", "discordhook64.dll", "discordhook.dll",
    "rtsshooks64.dll", "rtsshooks.dll", "graphics-hook64.dll", "graphics-hook32.dll", "nvspcap64.dll",
    "nvd3dumx.dll", "nvwgf2umx.dll", "nvldumdx.dll", "amdxx64.dll", "atidxx64.dll", "aticfx64.dll",
    "igdumdim64.dll", "igd10iumd64.dll", "easyanticheat_x64.dll", "easyanticheat.dll", "eossdk-win64-shipping.dll",
    "reshade64.dll", "d3d11.dll", "dxgi.dll", "dinput8.dll"))
LOG_TAIL_BYTES = 256 * 1024
LOG_TAIL_LINES = 400
LOG_TAIL_MAX_CHARS = 150_000
DUMP_WAIT_SECONDS = 20.0
MAX_PENDING = 10
GAME_IMAGE = "ironsight.exe"


# --- the game's region ping check ---------------------------------------------
# The lobby pings each region at the address the server lists (127.0.0.1:
# 30431): an ICMP echo first, then an 8-byte UDP datagram, waiting up to 1 s
# for anything back; nothing back = 999 ms, and a region at 999 holds back
# Quick Match. With the port closed, Windows
# answers "port unreachable", but some firewalls and antiviruses swallow that
# (Nov 2, a player: "[nae / 999]" at random times). While the game runs,
# this answers those datagrams itself, so the check always hears back.
PING_PORT = 30431
_PING_ANSWERS = [0]


def answer_region_pings(port: int = PING_PORT) -> threading.Thread | None:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", port))
    except OSError:
        return None          # taken: the closed-port answer still works on most PCs

    def run() -> None:
        while True:
            try:
                data, peer = sock.recvfrom(256)
            except ConnectionResetError:
                continue     # an earlier answer's peer had gone (Windows reports it here)
            except OSError:
                return
            if peer[0] != "127.0.0.1" or len(data) > 64:
                continue
            try:
                sock.sendto(data, peer)
                _PING_ANSWERS[0] += 1
            except OSError:
                pass

    thread = threading.Thread(target=run, name="region-ping", daemon=True)
    thread.start()
    return thread


# --- crash dump summary ------------------------------------------------------

def _module_names(names, keep_dirs=()) -> tuple[list, int]:
    """(names to report, how many others): modules from the game's or launcher's folder, or a known hook, by name;
    Windows' own are left out as before; any other program's module is only counted."""
    dirs = [d.replace("/", "\\").rstrip("\\").lower() + "\\" for d in keep_dirs if d]
    keep, other = set(), 0
    for nm in names:
        full = nm.replace("/", "\\").lower()
        base = os.path.basename(nm.replace("\\", "/"))
        if full.startswith("c:\\windows"):
            continue
        if any(full.startswith(d) for d in dirs) or base.lower() in KNOWN_HOOKS:
            keep.add(base)
        else:
            other += 1
    return sorted(keep), other


def dump_summary(path: str, keep_dirs=()) -> dict | None:
    """Exception code, faulting module + offset, game return addresses found
    on the faulting thread's stack, and loaded module names of a minidump."""
    try:
        with open(path, "rb") as fh:
            b = fh.read()
    except OSError:
        return None
    if b[:4] != b"MDMP":
        return {"error": "not a minidump", "bytes": len(b)}
    try:
        n, rva = struct.unpack_from("<II", b, 8)
        streams = {}
        for i in range(n):
            t, size, r = struct.unpack_from("<III", b, rva + i * 12)
            streams[t] = (size, r)

        def mstr(r: int) -> str:
            ln = struct.unpack_from("<I", b, r)[0]
            return b[r + 4:r + 4 + ln].decode("utf-16le", "replace")

        mods = []
        if 4 in streams:
            r = streams[4][1]
            cnt = struct.unpack_from("<I", b, r)[0]
            for i in range(cnt):
                o = r + 4 + i * 108
                base, size = struct.unpack_from("<QI", b, o)
                mods.append((base, size, mstr(struct.unpack_from("<I", b, o + 20)[0])))

        def where(a: int) -> str | None:
            for base, size, name in mods:
                if base <= a < base + size:
                    return "%s+%x" % (os.path.basename(name.replace("\\", "/")), a - base)
            return None

        names, others = _module_names([nm for _b, _s, nm in mods], keep_dirs)
        out = {"bytes": len(b), "modules": names, "other_modules": others}
        if 6 not in streams:
            return out
        r = streams[6][1]
        code, flags, _rec, addr, nparam = struct.unpack_from("<IIQQI", b, r + 8)
        params = struct.unpack_from("<15Q", b, r + 8 + 32)[:min(nparam, 15)]
        out.update(code="0x%08x" % code, address=where(addr) or "0x%x" % addr,
                   params=["0x%x" % p for p in params])
        ctx_size, ctx_rva = struct.unpack_from("<II", b, r + 8 + 152)
        ctx = b[ctx_rva:ctx_rva + ctx_size]
        if len(ctx) >= 0x100:
            rsp = struct.unpack_from("<Q", ctx, 0x98)[0]
            mem = []
            if 9 in streams:
                r9 = streams[9][1]
                cnt, off = struct.unpack_from("<QQ", b, r9)
                for i in range(cnt):
                    st, sz = struct.unpack_from("<QQ", b, r9 + 16 + i * 16)
                    mem.append((st, sz, off))
                    off += sz
            if 5 in streams:
                r5 = streams[5][1]
                cnt = struct.unpack_from("<I", b, r5)[0]
                for i in range(cnt):
                    st, sz, rv = struct.unpack_from("<QII", b, r5 + 4 + i * 16)
                    mem.append((st, sz, rv))
            frames = []
            for st, sz, off in mem:
                if st <= rsp < st + sz:
                    for a in range(rsp, min(st + sz, rsp + 0x4000), 8):
                        w = where(struct.unpack_from("<Q", b, off + a - st)[0])
                        if w and (w.lower().startswith(GAME_IMAGE) or "eossdk" in w.lower()):
                            frames.append(w)
                            if len(frames) >= 24:
                                break
                    break
            out["stack"] = frames
        return out
    except (struct.error, IndexError) as exc:
        return {"error": "unreadable dump: %s" % exc, "bytes": len(b)}


# --- log tail -----------------------------------------------------------------

def log_tail(path: str) -> str:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - LOG_TAIL_BYTES))
            data = fh.read()
    except OSError:
        return ""
    lines = data.decode("utf-8", "replace").splitlines()
    if size > LOG_TAIL_BYTES and lines:
        lines = lines[1:]                     # the first one is cut
    text = "\n".join(lines[-LOG_TAIL_LINES:])
    return text[-LOG_TAIL_MAX_CHARS:]


_VEH_CRASH = re.compile(r"(?:VEH )?crash#\d+ .*")       # (from the new EOS library on without "VEH")


def veh_crashes(path: str, keep: int = 5) -> tuple[int, list]:
    """(how many "VEH crash" lines this run's eos-proxy.log has, the last few of them): faults inside the game that
    our proxy saw. With one of them and exit code 1 Windows writes no crash dump (Dec 22, a wrong Mission page)."""
    count, last = 0, []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = _VEH_CRASH.search(line)
                if m:
                    count += 1
                    last = (last + [m.group(0).strip()[:200]])[-keep:]
    except OSError:
        pass
    return count, last


def write_crash_note(run_dir: str, report: dict, veh: tuple[int, list]) -> None:
    """crash-note.json next to the run's log, for "Report a problem": a player posts it on Discord, so no account name
    and nothing of the connection (session-report.json has those)."""
    note = {k: report.get(k) for k in ("launcher", "kind", "exit_code", "started", "ended", "seconds", "dump")}
    note["veh_crashes"], note["veh_last"] = veh
    try:
        with open(os.path.join(run_dir, "crash-note.json"), "w", encoding="utf-8") as fh:
            json.dump(note, fh, indent=1)
    except OSError:
        pass


# --- waiting for the game -------------------------------------------------------

def wait_for_exit(pid: int) -> int | None:
    """Exit code of the process, or None if it can't be watched."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    synchronize, query_limited = 0x00100000, 0x1000
    h = k32.OpenProcess(synchronize | query_limited, False, pid)
    if not h:
        return None
    try:
        k32.WaitForSingleObject(h, 0xFFFFFFFF)
        code = wintypes.DWORD()
        if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
            return None
        return code.value
    finally:
        k32.CloseHandle(h)


def find_dump(pid: int, since: float, wait: float = DUMP_WAIT_SECONDS) -> str | None:
    """Windows writes ironsight.exe.<pid>.dmp a moment after a crash."""
    folder = os.path.join(os.environ.get("LOCALAPPDATA", ""), "CrashDumps")
    path = os.path.join(folder, "%s.%d.dmp" % (GAME_IMAGE, pid))
    deadline = time.time() + wait
    last = None
    while time.time() < deadline:
        try:
            st = os.stat(path)
            if st.st_mtime >= since - 5:
                if last == st.st_size and st.st_size > 0:
                    return path
                last = st.st_size
        except OSError:
            pass
        time.sleep(1.0)
    return path if last else None


# --- sending ----------------------------------------------------------------------

def state_root() -> str:
    return state_dir() or os.path.join("IronsightOriginal", "AccountLaunch")


def report_pin(package_root: str) -> str:
    """The sign-in certificate pin (client\\ironsight-endpoints.json, default profile), or ""."""
    try:
        with open(os.path.join(package_root, "client", "ironsight-endpoints.json"), encoding="utf-8-sig") as fh:
            doc = json.load(fh)
        prof = doc["profiles"][doc.get("default_profile") or "Public"]
        pin = str(prof.get("auth_certificate_sha256") or "").strip().lower()
        return pin if len(pin) == 64 and all(c in "0123456789abcdef" for c in pin) else ""
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ""


def send_tls(host: str, body: bytes, headers: dict, pin: str, timeout: float = 15.0) -> bool:
    """POST /report over TLS; the server must show exactly the pinned certificate (checked before anything is sent)."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE           # trust is the exact pin below, as for sign-in
    conn = http.client.HTTPSConnection(host, REPORT_TLS_PORT, timeout=timeout, context=ctx)
    try:
        conn.connect()
        der = conn.sock.getpeercert(binary_form=True) or b""
        if hashlib.sha256(der).hexdigest() != pin:
            return False
        conn.request("POST", "/report", body=body, headers=headers)
        resp = conn.getresponse()
        resp.read()
        return 200 <= resp.status < 300
    finally:
        conn.close()


def send(host: str, report: dict, timeout: float = 15.0, pin: str = "") -> bool:
    body = gzip.compress(json.dumps(report, separators=(",", ":")).encode("utf-8"))
    headers = {"Content-Type": "application/json", "Content-Encoding": "gzip",
               "User-Agent": "IronsightLauncher/%s" % report.get("launcher", "?")}
    if pin:
        for attempt in range(3):
            try:
                if send_tls(host, body, headers, pin, timeout):
                    return True
            except Exception:
                pass
            time.sleep(2.0 * (attempt + 1))
        return False                         # kept for the next session; never sent in the clear
    req = urllib.request.Request(
        "http://%s:%d/report" % (host, REPORT_PORT), data=body, method="POST",
        headers={"Content-Type": "application/json", "Content-Encoding": "gzip",
                 "User-Agent": "IronsightLauncher/%s" % report.get("launcher", "?")})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return 200 <= resp.status < 300
        except Exception:
            time.sleep(2.0 * (attempt + 1))
    return False


def send_pending(host: str, pin: str = "") -> None:
    folder = os.path.join(state_root(), "pending-reports")
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json"))
    except OSError:
        return
    for name in names:
        path = os.path.join(folder, name)
        try:
            with open(path, encoding="utf-8") as fh:
                report = json.load(fh)
        except (OSError, ValueError):
            report = None
        if report is None or send(host, report, pin=pin):
            try:
                os.remove(path)
            except OSError:
                pass


def keep_pending(report: dict) -> None:
    folder = os.path.join(state_root(), "pending-reports")
    try:
        os.makedirs(folder, exist_ok=True)
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json"))
        for old in names[:max(0, len(names) - MAX_PENDING + 1)]:
            os.remove(os.path.join(folder, old))
        with open(os.path.join(folder, "%d.json" % int(time.time())), "w", encoding="utf-8") as fh:
            json.dump(report, fh)
    except OSError:
        pass


# --- the launcher again ---------------------------------------------------------------

def game_running() -> bool:
    if os.name != "nt":
        return False
    import subprocess
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq %s" % GAME_IMAGE, "/NH"],
                             capture_output=True, text=True, timeout=10,
                             creationflags=0x08000000).stdout
        return GAME_IMAGE in out.lower()
    except Exception:
        return False


def own_server(package_root: str) -> bool | None:
    """Is the server that a double-click started on this PC still on? None: this launcher isn't the one for it.
    (Dec 24, a tester: left the game, closed the server's black window, and it came back. The shortcut of that launcher
    starts the server too, so it is not the way back from a game.)"""
    try:
        with open(os.path.join(package_root, "client", "product.json"), encoding="utf-8") as fh:
            product = json.load(fh)
        with open(os.path.join(package_root, "client", "ironsight-endpoints.json"), encoding="utf-8") as fh:
            public = json.load(fh)["profiles"]["Public"]
        host = os.path.join(os.environ["LOCALAPPDATA"], product["data_folder"], "OwnServer", "ironsight_host.py")
        if not product["loopback_server"] or public["auth_host"] != "127.0.0.1" or not os.path.isfile(host):
            return None
        port = int(public["auth_port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    try:
        socket.create_connection(("127.0.0.1", port), timeout=3).close()
        return True
    except OSError:
        return False


def reopen_launcher(package_root: str, game_root: str) -> None:
    if os.name != "nt" or game_running():
        return
    import subprocess
    here = own_server(package_root)
    if here is False:                 # the player closed it: nothing comes back by itself
        return
    desktop = None
    try:
        import ctypes
        from ctypes import wintypes
        buf = ctypes.create_unicode_buffer(260)
        if here is None and ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0:   # CSIDL_DESKTOPDIRECTORY
            desktop = buf.value
    except Exception:
        pass
    shortcut = os.path.join(desktop, "Ironsight Original.lnk") if desktop else None
    if shortcut and os.path.isfile(shortcut):
        os.startfile(shortcut)        # the installed (newest) launcher
        return
    gui = os.path.join(package_root, "scripts", "Launch-IronsightGui.ps1")
    ps = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                      r"System32\WindowsPowerShell\v1.0\powershell.exe")
    if os.path.isfile(gui) and os.path.isfile(ps):
        args = [ps, "-NoLogo", "-NoProfile", "-NonInteractive", "-STA", "-WindowStyle", "Hidden",
                "-ExecutionPolicy", "Bypass", "-File", gui]
        if game_root:
            args += ["-GameRoot", game_root]
        subprocess.Popen(args, creationflags=0x08000000, close_fds=True)


# --- one session ------------------------------------------------------------------------

# The game crashes the same way every time it is closed (all six dumps on
# the owner's PC on Oct 23, every one at a quit): a destructor at
# ironsight.exe+34c732 frees memory through tbbmalloc and writes to 0x10.
# It happens after the player has left, so the launcher doesn't say "closed
# with an error" for it; the report still goes out, marked quit_crash.
QUIT_CRASH = ("tbbmalloc.dll+d773", "ironsight.exe+34c732")


def relay_summaries(since: float, root: str | None = None, limit: int = 12) -> list:
    """The local UDP relays' summaries written during this session
    (udp_forwarder.write_reject_file, 2026.10.30.1), newest first.

    Every one of them (Nov 19, a player): the launcher runs a relay for
    each of the five game regions, and a limit of 4 dropped the one written
    least recently, often the relay the player had used: their three reports
    that evening had the North America, the test server and Asia relays and
    never Europe's, the one carrying their matches."""
    root = root or state_root()
    out = []
    try:
        names = [n for n in os.listdir(root) if n.startswith("udp-relay-") and n.endswith(".json")]
    except OSError:
        return out
    paths = []
    for name in names:
        path = os.path.join(root, name)
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if mtime >= since - 600:
            paths.append((mtime, path))
    for _mtime, path in sorted(paths, reverse=True)[:limit]:
        try:
            with open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict):
            out.append(doc)
    return out


NOTES_LINES = 80
_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def relay_notes(since: float, root: str | None = None) -> str:
    """The end of this run's relay notes (regional_relay_cli: relay-notes.log), addresses taken out, or ""."""
    path = os.path.join(root or state_root(), "relay-notes.log")
    try:
        if os.path.getmtime(path) < since - 600:
            return ""
    except OSError:
        return ""
    text = log_tail(path)
    lines = [_IPV4.sub("<ip>", ln) for ln in text.splitlines()]
    return "\n".join(lines[-NOTES_LINES:])


def classify(exit_code: int | None, dump: dict | None) -> str:
    if dump is not None:
        if (dump.get("address"), (dump.get("stack") or [None])[0]) == QUIT_CRASH:
            return "quit_crash"
        return "crash"
    if exit_code is None:
        return "unknown"
    return "closed" if exit_code == 0 else "crash"


def build_report(args, started: float, ended: float, exit_code, dump, tail: str) -> dict:
    iso = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat(timespec="seconds")
    return {
        "v": 1, "launcher": args.version, "user": args.user or None,
        "pid": args.pid, "run": os.path.basename(os.path.normpath(args.run_dir)) if args.run_dir else None,
        "started": iso(started), "ended": iso(ended), "seconds": round(ended - started, 1),
        "exit_code": None if exit_code is None else "0x%08x" % (exit_code & 0xFFFFFFFF),
        "kind": classify(exit_code, dump), "dump": dump,
        "windows": platform.platform(), "log_tail": tail,
        "relays": relay_summaries(started),
        "relay_notes": relay_notes(started),
    }


def write_notice(report: dict, sent: bool, veh_count: int = 0) -> None:
    try:
        os.makedirs(state_root(), exist_ok=True)
        path = os.path.join(state_root(), "last-session.json")
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"kind": report["kind"], "exit_code": report["exit_code"], "ended": report["ended"],
                       "seconds": report["seconds"], "sent": sent,
                       "veh_crash": veh_count > 0, "run": report.get("run")}, fh)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--host", required=True)
    ap.add_argument("--version", default="?")
    ap.add_argument("--user", default="")
    ap.add_argument("--game-root", default="")
    ap.add_argument("--package-root", default="")
    ap.add_argument("--no-reopen", action="store_true")
    ap.add_argument("--no-report", action="store_true", help="nothing is sent (client/product.json session_report); the run folder keeps its copy")
    args = ap.parse_args(argv)
    started = time.time()
    pin = report_pin(args.package_root) if args.package_root else ""
    try:
        answer_region_pings()
    except Exception:
        pass
    try:
        if not args.no_report:
            send_pending(args.host, pin)
    except Exception:
        pass
    exit_code = wait_for_exit(args.pid)
    ended = time.time()
    path = find_dump(args.pid, started) if exit_code != 0 else find_dump(args.pid, started, wait=4.0)
    dump = dump_summary(path, (args.game_root, args.package_root)) if path else None
    tail = log_tail(os.path.join(args.run_dir, "eos-proxy.log")) if args.run_dir else ""
    report = build_report(args, started, ended, exit_code, dump, tail)
    report["ping_answers"] = _PING_ANSWERS[0]
    if args.run_dir:
        try:
            with open(os.path.join(args.run_dir, "session-report.json"), "w", encoding="utf-8") as fh:
                json.dump(report, fh, indent=1)
        except OSError:
            pass
    veh = veh_crashes(os.path.join(args.run_dir, "eos-proxy.log")) if args.run_dir else (0, [])
    if args.run_dir and report["kind"] == "crash":
        write_crash_note(args.run_dir, report, veh)
    sent = False
    try:
        sent = not args.no_report and send(args.host, report, pin=pin)
    except Exception:
        sent = False
    if not sent and not args.no_report:
        keep_pending(report)
    write_notice(report, sent, veh[0])
    if not args.no_reopen:
        try:
            reopen_launcher(args.package_root, args.game_root)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
