# SPDX-License-Identifier: AGPL-3.0-only
"""Ironsight Original: your own server with a double-click ("Play alone.cmd", "Host a server.cmd").

    runtime\\python.exe -I -B -X utf8 src\\ironsight_host.py alone | host | password | gift
    <installed launcher>\\runtime\\python.exe -I -B -X utf8 OwnServer\\ironsight_host.py again     (the desktop shortcut)

What it does, in this order (everything it writes goes under %LOCALAPPDATA%\\IronsightOriginal\\OwnServer, nothing into this
folder, nothing is downloaded, no administrator rights, no firewall change):

1. finds the game (Steam's libraries, else it asks), and checks it is the build this launcher is made for;
2. checks that the server's ports are free, or that the program on them is this same server;
3. copies the package's server\\ folder to OwnServer\\server (its data stays next to it, in OwnServer\\data);
4. makes the launcher for this PC's server with the server's own tool (run_server.py make-package, 127.0.0.1) and
   installs it with the package's own installer (Prepare may ask for administrator approval, as it always does);
   "host" also makes a ZIP for friends with this PC's network address;
5. asks for a name and a password the first time, and makes that account in the server's own account file;
6. starts the server, waits until it answers with its own certificate, opens the launcher, and stays open while the
   server runs. Closing the window stops the server.

The desktop shortcut of that launcher starts "again": the same server and launcher as last time, from OwnServer and the
installed launcher, so it works when the downloaded folder is gone. (The launcher alone only said Offline.)

Only Python's standard library here; the server's parts run in processes of their own.
"""
from __future__ import annotations

import getpass
import hashlib
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import zipfile

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = {"auth": 31446, "primary": 31443, "channel": 31444, "udp": 31445}
MANIFEST = "MANIFEST.sha256"
# in this download only: a friend's package and the installed launcher don't carry them
OWN_FILES = ("Play alone.cmd", "Host a server.cmd", "Give coins or chips.cmd", "Getting started.html", "Hosting guide.html",
             "Admin guide.html", "docs/local_server.html", "src/ironsight_host.py")
OWN_FOLDER = "server/"
LAUNCHER_PORT = 443                       # the launcher's own relay needs it while the game runs
WINDOWS = sys.platform == "win32"
FRIENDS_TOP = "Ironsight for friends"
EVENTS_MAX = 100 * 1024 * 1024            # the server's own log: start a new one past this size
LOG_MAX = 20 * 1024 * 1024                # server.log: past this size it becomes server.old.log, in place of the one before


class Stop(Exception):
    """A message for the player; the window stays open after it."""


AGAIN = "\n" + ("Start this file again. If it stays like this, restart the PC. Still the same? Open an issue on the project's Issues page "
                "with a screenshot of this window.")
KEEP = "\n" + "Don't delete the data folder: your accounts are in it."


def say(text: str = "") -> None:
    print(text, flush=True)


def ask(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        raise Stop("No answer was typed, so nothing was changed.") from None


def base_dir() -> str:
    local = os.environ.get("LOCALAPPDATA")
    if not local or not os.path.isdir(local):
        raise Stop("Windows did not say where this user's private folder (LOCALAPPDATA) is.")
    return os.path.join(local, "IronsightOriginal", "OwnServer")


def releases_dir() -> str:
    return os.path.join(os.environ["LOCALAPPDATA"], "IronsightOriginal", "PlayerClient", "releases")


def sha_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest().upper()


# ---------------------------------------------------------------- state
class State(dict):
    def __init__(self, path: str) -> None:
        super().__init__()
        self.path = path
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                self.update(data)
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self, fh, indent=1)
        os.replace(tmp, self.path)


# ---------------------------------------------------------------- the package
def read_manifest(root: str) -> dict:
    try:
        with open(os.path.join(root, MANIFEST), encoding="utf-8", newline="") as fh:
            lines = fh.read().split("\r\n")
    except OSError:
        raise Stop("This folder is not complete. Right-click the ZIP you downloaded, choose Extract All, and start "
                   "this file again from the extracted folder.") from None
    out = {}
    for line in lines:
        m = re.match(r"([A-F0-9]{64}) \*(.+)$", line)
        if m:
            name = m.group(2)
            if "\\" in name or ":" in name or name.startswith("/") or ".." in name.split("/"):
                raise Stop("The list of files (MANIFEST.sha256) names a wrong path. Extract the ZIP again with Extract All.")
            out[name] = m.group(1)
    return out


def check_own_files(manifest: dict) -> None:
    bad = []
    for rel, want in manifest.items():
        if rel.startswith(OWN_FOLDER):
            path = os.path.join(PKG, *rel.split("/"))
            if not os.path.isfile(path) or sha_file(path) != want:
                bad.append(rel)
    if bad or not any(r == OWN_FOLDER + "run_server.py" for r in manifest):
        raise Stop("Some server files are missing or changed" + (f" ({bad[0]})" if bad else "") + ". Your antivirus "
                   "may have removed them.\nDelete this folder, extract the ZIP again with Extract All, and retry.")


def server_stamp(manifest: dict) -> str:
    lines = sorted(f"{h} {r}" for r, h in manifest.items() if r.startswith(OWN_FOLDER))
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def copy_server(base: str, manifest: dict, state: State) -> None:
    """The server runs from OwnServer\\server: it keeps its data one folder up, and this package stays as it is."""
    stamp, dst = server_stamp(manifest), os.path.join(base, "server")
    if state.get("server") == stamp and os.path.isfile(os.path.join(dst, "run_server.py")):
        return
    say("Copying the server...")
    new = dst + ".new"
    shutil.rmtree(new, ignore_errors=True)
    for rel in manifest:
        if rel.startswith(OWN_FOLDER):
            target = os.path.join(new, *rel[len(OWN_FOLDER):].split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(PKG, *rel.split("/")), target)
    try:
        if os.path.isdir(dst):
            shutil.rmtree(dst)
        os.rename(new, dst)
    except OSError as exc:
        raise Stop(f"The old server files are in use ({exc.strerror}). Restart the PC and try again.") from None
    state["server"] = stamp
    state.save()


def prune_package(root: str) -> str:
    """Take the server, its double-click files and its guides out of a made package; returns its manifest's SHA-256."""
    shutil.rmtree(os.path.join(root, OWN_FOLDER.rstrip("/")), ignore_errors=True)
    for rel in OWN_FILES:
        try:
            os.remove(os.path.join(root, *rel.split("/")))
        except FileNotFoundError:
            pass
    try:
        os.rmdir(os.path.join(root, "docs"))                      # only if nothing else is in it
    except OSError:
        pass
    path = os.path.join(root, MANIFEST)
    with open(path, encoding="utf-8", newline="") as fh:
        lines = fh.read().split("\r\n")
    keep = [ln for ln in lines if not (" *" in ln and (ln.split(" *", 1)[1] in OWN_FILES
                                                       or ln.split(" *", 1)[1].startswith(OWN_FOLDER)))]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("\r\n".join(keep))
    return sha_file(path)


# ---------------------------------------------------------------- the server's own command line
def server_python(base: str) -> list:
    # isolated and UTF-8 whatever Windows' language is; compiled files go to OwnServer\cache, not into the package
    return [sys.executable, "-I", "-X", "utf8", "-X", "pycache_prefix=" + os.path.join(base, "cache")]


def server_env(base: str) -> dict:
    env = dict(os.environ)
    # the server's packaged match template, never a recording this player's own game saved as replay\17.rep
    env["IRONSIGHT_REPLAY"] = os.path.join(base, "server", "sightline_dev", "match_template.bin")
    return env


def server_args(base: str, command: str) -> list:
    return server_python(base) + [
        os.path.join(base, "server", "run_server.py"), command, "--data", os.path.join(base, "data"),
        "--auth-port", str(PORTS["auth"]), "--primary-port", str(PORTS["primary"]),
        "--channel-port", str(PORTS["channel"]), "--udp-port", str(PORTS["udp"])]


def make_package(base: str, host: str, name: str) -> tuple:
    """run_server.py make-package for this server at `host`; returns (folder, manifest SHA-256)."""
    out = os.path.join(base, "packages", name)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    shutil.rmtree(out, ignore_errors=True)
    run = subprocess.run(server_args(base, "make-package") + [
        "--public-host", host, "--package", PKG, "--out", out, "--classic-launcher"],
        cwd=base, env=server_env(base), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if run.returncode != 0:
        raise Stop("The launcher for your server could not be made:\n  " + last_lines(run.stdout + run.stderr, 6) + AGAIN)
    return out, prune_package(out)


def last_lines(text: str, count: int) -> str:
    return "\n  ".join([ln for ln in text.splitlines() if ln.strip()][-count:]) or "(no message)"


ACCOUNT_CODE = """
import json, os, sys
job = json.loads(sys.stdin.buffer.read().decode("utf-8"))
sys.path.insert(0, job["server"])
from sightline_dev.store import AccountStore
os.makedirs(job["data"], exist_ok=True)
store = AccountStore(os.path.join(job["data"], "accounts.sqlite3"))
out = {}
try:
    if job["do"] == "list":
        out["names"] = [row["username"] for row in store.list_accounts()]
    elif job["do"] == "players":
        from sightline_dev import progress
        kept = progress.Store(os.path.join(job["data"], "progress.json"), readonly=True)
        out["players"] = []
        for row in store.list_accounts():
            state = kept.get(row["id"], create=False) or {}
            out["players"].append([row["handle"], row["username"], int(state.get("gp", 0)), int(state.get("chips", 0))])
    elif job["do"] == "create":
        out["handle"] = store.register(job["name"], job["password"], job["name"]).handle
    elif job["do"] == "password":
        store.reset_password(job["name"], job["password"])
except ValueError as exc:
    out["error"] = str(exc)
finally:
    store.close()
print(json.dumps(out))
"""


def accounts(base: str, do: str, **more) -> dict:
    """The server's own account file, through its own code. The password goes in by stdin, never on a command line."""
    job = {"do": do, "server": os.path.join(base, "server"), "data": os.path.join(base, "data"), **more}
    run = subprocess.run(server_python(base) + ["-c", ACCOUNT_CODE], input=json.dumps(job).encode("utf-8"),
                         cwd=base, env=server_env(base), capture_output=True)
    try:
        return json.loads(run.stdout.decode("utf-8").strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Stop("The server's account file could not be opened:\n  "
                   + last_lines(run.stderr.decode("utf-8", "replace"), 4) + AGAIN
                   + KEEP) from None


def ask_password() -> str:
    while True:
        one = getpass.getpass("  Password (8 or more characters; it stays hidden as you type): ")
        if len(one) < 8:
            say("  That's too short: use 8 or more characters.")
        elif len(one.encode("utf-8")) > 1024 or any(ch in one for ch in "\r\n\x00"):
            say("  That password can't be used. Try another one.")
        elif getpass.getpass("  The same password again: ") != one:
            say("  The two passwords are not the same. Try again.")
        else:
            return one


def first_account(base: str) -> str | None:
    names = accounts(base, "list").get("names")
    if names is None:
        raise Stop("The server's account file could not be read." + AGAIN + KEEP)
    if names:
        return None
    say()
    say("Make your account. It is kept on this PC only.")
    while True:
        name = ask("  Name (4 to 16 letters or numbers; you sign in and play with it): ")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{4,16}", name):
            say("  Use 4 to 16 letters or numbers (. _ - are fine too, no spaces).")
            continue
        made = accounts(base, "create", name=name, password=ask_password())
        if "error" not in made:
            say(f"  Account {name} is ready.")
            return name
        say(f"  That didn't work: {made['error']}. Try another name.")


def new_password(base: str) -> int:
    if not os.path.isfile(os.path.join(base, "server", "run_server.py")):
        raise Stop("There is no server on this PC yet. Start Play alone.cmd first.")
    names = accounts(base, "list").get("names") or []
    if not names:
        raise Stop("This server has no accounts yet. Start Play alone.cmd first.")
    say("Accounts on this server: " + ", ".join(names))
    name = ask("  Whose password do you want to change? ")
    if name not in names:
        raise Stop("There is no account with that exact name.")
    done = accounts(base, "password", name=name, password=ask_password())
    if "error" in done:
        raise Stop(f"That didn't work: {done['error']}.")
    say(f"  The password of {name} is changed.")
    return 0


def players(base: str) -> list:
    """[[in-game name, account name, GP, CHIP]], the oldest account first."""
    if not os.path.isfile(os.path.join(base, "server", "run_server.py")):
        raise Stop("There is no server on this PC yet. Start Play alone.cmd first, then start this file again.")
    found = accounts(base, "players").get("players")
    if found is None:
        raise Stop("The server's account file could not be read." + AGAIN + KEEP)
    if not found:
        raise Stop("This server has no accounts yet. Start Play alone.cmd first, then start this file again.")
    return found


def show_players(rows: list, money: bool) -> None:
    say(f"  {'In-game name':<18}" + (f"{'GP':>15}{'CHIP':>15}" if money else "") + "   Account name")
    for handle, name, gp, chips in rows:
        say(f"  {plain(handle):<18}" + (f"{gp:>15,}{chips:>15,}" if money else "") + "   " + plain(name))


def plain(text: str) -> str:
    return "".join(c if c.isprintable() else "?" for c in str(text))


def gift(base: str) -> int:
    """Give coins or chips.cmd: the players of this server, and GP or CHIP for one of them (run_server.py gift: the same limits
    as !gift in the game). Only while the server is off: a running one keeps the players' money in its memory."""
    say("IRONSIGHT: give a player GP (coins) or CHIP, on the server of this PC")
    say()
    rows = players(base)
    lock = Lock(os.path.join(base, "own_server.lock"))
    running = not lock.held
    lock.close()
    say("The players on this server:")
    show_players(rows, not running)
    say()
    if running:
        raise Stop("YOUR SERVER IS RUNNING. Close its black window first, then start this file again.\n"
                   "(It keeps the players' money in its memory and would write over what is given here.)\n"
                   "While it runs, an admin can give it in the game's chat:  !gift " + plain(rows[0][0]) + " gp 10000\n"
                   "\"Admin guide.html\" says how to become an admin.")
    given = False
    while True:
        wanted = ask("Who gets something? Type the in-game name" + (", or press Enter to finish: " if given
                                                                     else " (just Enter: nobody, stop here): "))
        if not wanted:
            say("Done. Start your server again: it is there when the player signs in." if given else "Nothing was changed.")
            return 0
        row = next((r for r in rows if r[0].lower() == wanted.lower()), None)
        if row is None:
            say("  There is no player with that in-game name. The names are in the first column of the list above.")
            continue
        kind = ""
        while not kind:
            said = ask("GP (coins) or CHIP? Type 1 for GP, 2 for CHIP: ").lower()
            kind = "gp" if said in ("1", "gp", "coin", "coins") else "chips" if said in ("2", "chip", "chips") else ""
        amount = ""
        while not amount:
            said = ask("How much? ").replace(",", "").replace(" ", "")
            amount = said if re.fullmatch(r"[0-9]{1,12}", said) and int(said) > 0 else ""
            if not amount:
                say("  Type a whole number, for example 10000.")
        lock = Lock(os.path.join(base, "own_server.lock"))       # nobody starts the server just now
        try:
            if not lock.held:
                raise Stop("Your server was started in the meantime. Nothing was given. Close its black window, then start this "
                           "file again.")
            run = subprocess.run(server_python(base) + [os.path.join(base, "server", "run_server.py"), "gift", "--data",
                                                        os.path.join(base, "data"), "--", row[0], kind, amount],
                                 cwd=base, env=server_env(base), capture_output=True, text=True, encoding="utf-8", errors="replace")
        finally:
            lock.close()
        say("  " + last_lines(run.stdout + run.stderr, 3))
        if run.returncode == 0:
            given = True
        else:
            say("  Nothing was given.")
        say()


# ---------------------------------------------------------------- the game
def steam_libraries() -> list:
    roots = []
    if WINDOWS:
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam")):
            for value in ("SteamPath", "InstallPath"):
                try:
                    with winreg.OpenKey(hive, key) as h:
                        roots.append(str(winreg.QueryValueEx(h, value)[0]).replace("/", "\\"))
                except OSError:
                    pass
        roots.append(r"C:\Program Files (x86)\Steam")
    for root in list(roots):
        try:
            with open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="replace") as fh:
                roots += [m.replace("\\\\", "\\") for m in re.findall(r'"path"\s+"([^"]+)"', fh.read())]
        except OSError:
            pass
    seen, out = set(), []
    for root in roots:
        key = os.path.normcase(os.path.abspath(root))
        if key not in seen:
            seen.add(key)
            out.append(root)
    return out


def known_exes() -> set:
    """The ironsight.exe hashes the package's own installer accepts."""
    with open(os.path.join(PKG, "scripts", "Install-IronsightPlayer.ps1"), encoding="utf-8") as fh:
        text = fh.read()
    a, b = text.index("$expectedExeHash"), text.index("$expectedProxyHash")
    return set(re.findall(r"'([0-9A-F]{64})'", text[a:b]))


def retail_beside(folder: str) -> bool:
    """The game's untouched program lies beside a changed one. Every launcher of ours keeps it there before it changes
    ironsight.exe, and makes its own from it: so any of their versions is fine, without a list of them."""
    with open(os.path.join(PKG, "scripts", "Install-IronsightPlayer.ps1"), encoding="utf-8") as fh:
        retail = re.search(r"\$expectedExeHash = \(\s*'([0-9A-F]{64})'", fh.read()).group(1)
    kept = os.path.join(folder, "ironsight.exe.retail")
    return os.path.isfile(kept) and sha_file(kept) == retail


def game_problem(folder: str) -> str | None:
    if not os.path.isfile(os.path.join(folder, "ironsight.exe")):
        return "there is no ironsight.exe in it"
    if not os.path.isfile(os.path.join(folder, "data", "script.wpg")):
        return "its data folder has no script.wpg"
    if sha_file(os.path.join(folder, "ironsight.exe")) not in known_exes() and not retail_beside(folder):
        return ("its ironsight.exe is not the version this launcher is made for. In Steam: right-click Ironsight > "
                "Properties > Installed Files > Verify integrity of game files, then try again")
    return None


def find_game(state: State) -> str:
    saved = state.get("game")
    if isinstance(saved, str) and game_problem(saved) is None:
        return saved
    problems = []
    for library in steam_libraries():
        common = os.path.join(library, "steamapps", "common")
        try:
            names = sorted(os.listdir(common))
        except OSError:
            continue
        for name in names:
            folder = os.path.join(common, name)
            if not os.path.isfile(os.path.join(folder, "ironsight.exe")):
                continue
            problem = game_problem(folder)
            if problem is None:
                state["game"] = folder
                state.save()
                return folder
            problems.append(f"{folder}: {problem}.")
    if problems:
        say("Ironsight was found, but it can't be used:")
        for problem in problems:
            say("  " + problem)
    else:
        say("Ironsight was not found in Steam's folders. You need your own copy of the game's files on this PC:")
        say("from Steam, if Ironsight is in your library, or a folder you still have.")
    say("If you have it in another folder, drag that folder (the one with ironsight.exe) into this window")
    folder = ask("and press Enter. Or just press Enter to stop: ").strip('"').rstrip("\\/")
    if not folder:
        raise Stop("Nothing was changed. If Ironsight is in your Steam library, install it from there. Then start this file again.")
    problem = game_problem(folder)
    if problem:
        raise Stop(f"That folder can't be used: {problem}.")
    state["game"] = os.path.abspath(folder)
    state.save()
    return state["game"]


def game_running() -> bool:
    return WINDOWS and "ironsight.exe" in quiet_output(
        ["tasklist", "/FI", "IMAGENAME eq ironsight.exe", "/FO", "CSV", "/NH"]).lower()


def quiet_output(args: list) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=20).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def game_mark(game: str) -> list:
    """Changes when something else (another launcher, a Steam check) changed the prepared files."""
    out = []
    for rel in ("ironsight.exe", "EOSSDK-Win64-Shipping.dll", "data/script.wpg", "data/ui.wpg"):
        try:
            st = os.stat(os.path.join(game, *rel.split("/")))
            out.append([rel, st.st_size, int(st.st_mtime)])
        except OSError:
            out.append([rel, None, None])
    return out


# ---------------------------------------------------------------- ports
def port_problem(port: int, udp: bool, address: str) -> str | None:
    """None when `port` can be opened on `address`; else "used" or "blocked"."""
    if not udp and tcp_open(port):
        return "used"
    # Windows lets one program take a port on 127.0.0.1 and another on 0.0.0.0, so both are checked. For this PC alone
    # 0.0.0.0 is only looked up, never opened: opening it makes Windows' firewall ask to let others in.
    if udp and address == "127.0.0.1" and udp_on_all_addresses(port):
        return "used"
    for where in dict.fromkeys((address, "127.0.0.1")):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM)
        try:
            if not WINDOWS and not udp:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((where, port))
        except OSError as exc:
            return "blocked" if getattr(exc, "winerror", None) == 10013 or exc.errno == 13 else "used"
        finally:
            s.close()
    return None


def udp_on_all_addresses(port: int) -> bool:
    """A program has this UDP port on 0.0.0.0, as Windows' own netstat says. (Elsewhere opening 127.0.0.1 fails then.)"""
    return WINDOWS and any(line.split()[:2] == ["UDP", f"0.0.0.0:{port}"]
                           for line in quiet_output(["netstat", "-ano", "-p", "UDP"]).splitlines())


def port_user(port: int, udp: bool) -> str:
    """The program on a port, as Windows' own netstat and tasklist say; "" when they don't."""
    if not WINDOWS:
        return ""
    for line in quiet_output(["netstat", "-ano", "-p", "UDP" if udp else "TCP"]).splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[1].endswith(f":{port}") and (udp or parts[2].endswith(":0")):
            m = re.match(r'"([^"]+)"', quiet_output(["tasklist", "/FI", f"PID eq {parts[-1]}", "/FO", "CSV", "/NH"]).strip())
            return m.group(1) if m else f"process {parts[-1]}"
    return ""


def check_ports(address: str) -> None:
    lines = []
    for name, port in PORTS.items():
        udp = name == "udp"
        problem = port_problem(port, udp, address)
        if problem is None:
            continue
        kind = "UDP" if udp else "TCP"
        if problem == "blocked":
            lines.append(f"  {kind} port {port} is blocked by Windows (reserved, or used by a protected program).")
        else:
            who = port_user(port, udp)
            lines.append(f"  {kind} port {port} is used by {who or 'another program'}.")
    if lines:
        raise Stop("Your server can't start, because it needs these ports:\n" + "\n".join(lines)
                   + "\nClose that program (or restart the PC), then start this file again.")
    if port_problem(LAUNCHER_PORT, False, "127.0.0.1") == "used" and not game_running():
        who = port_user(LAUNCHER_PORT, False)
        if who.lower() not in ("python.exe", "pythonw.exe"):       # an earlier game's relays: the launcher closes them
            say(f"Note: {who or 'another program'} uses port {LAUNCHER_PORT}, which the launcher needs while you play. "
                "If the game doesn't start, close that program.")


def server_pin(base: str) -> str:
    try:
        with open(os.path.join(base, "data", "certs", "auth.crt.pem"), encoding="ascii") as fh:
            return hashlib.sha256(ssl.PEM_cert_to_DER_cert(fh.read())).hexdigest().upper()
    except (OSError, ValueError):
        return ""


def answers_as(pin: str) -> bool:
    """The account service on this PC answers with this server's own certificate."""
    if not pin:
        return False
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE        # the certificate is compared with its pin
    try:
        with socket.create_connection(("127.0.0.1", PORTS["auth"]), timeout=3) as raw:
            with ctx.wrap_socket(raw) as conn:
                return hashlib.sha256(conn.getpeercert(True) or b"").hexdigest().upper() == pin
    except (OSError, ValueError):
        return False


def tcp_open(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=2).close()
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- the network address, for friends
def own_addresses() -> list:
    found = []
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))              # sends nothing: only asks Windows which address it would use
        found.append(probe.getsockname()[0])
    except OSError:
        pass
    finally:
        probe.close()
    try:
        found += [a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    return [a for a in dict.fromkeys(found) if not a.startswith(("127.", "169.254.", "0."))]


def address_problem(text: str) -> str | None:
    if re.fullmatch(r"[0-9.]+", text):
        parts = text.split(".")
        if len(parts) != 4 or not all(p.isdigit() and int(p) <= 255 for p in parts):
            return "that is not a complete address (four numbers with dots)"
        if parts[0] in ("0", "127"):
            return "friends can't reach that address; use this PC's own network address"
        return None
    if text.lower() == "localhost" or not re.fullmatch(
            r"(?=.{1,253}\Z)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*"
            r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", text):
        return "that is not an address"
    return None


def ask_address(state: State) -> str:
    found = own_addresses()
    last = state.get("address")
    typed = state.get("address_typed") and last
    first = last if typed else (found[0] if found else "")
    say()
    say("Which address do your friends connect to?")
    if first:
        say(f"  {first}  " + ("(the one you typed last time)" if typed else "(this PC on your home network)"))
    for other in found:
        if other != first:
            say(f"  {other}  (this PC too)")
    while True:
        text = ask(f"  Press Enter to use {first}, or type another one: " if first else "  Type this PC's address: ")
        chosen = text or first
        problem = address_problem(chosen) if chosen else "an address is needed"
        if problem is None:
            state["address_typed"] = bool(text and text not in found) or bool(typed and not text)
            state["address"] = chosen.lower()
            state.save()
            return chosen.lower()
        say(f"  {problem[0].upper()}{problem[1:]}.")


def friends_zip(base: str, address: str, base_stamp: str, state: State) -> str:
    folder = os.path.join(base, "for friends")
    path = os.path.join(folder, "Ironsight-for-friends.zip")
    key = [address, base_stamp, server_pin(base)]
    if state.get("friends") == key and os.path.isfile(path):
        say(f"The ZIP for your friends is the same as last time ({address}).")
        return path
    say("Making the ZIP for your friends (about a minute)...")
    made, _ = make_package(base, address, "friends")
    os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for dirpath, dirnames, filenames in os.walk(made):
            dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
            for name in sorted(filenames):
                full = os.path.join(dirpath, name)
                zf.write(full, FRIENDS_TOP + "/" + os.path.relpath(full, made).replace(os.sep, "/"))
    os.replace(tmp, path)
    shutil.rmtree(made, ignore_errors=True)
    changed = state.get("friends") is not None
    state["friends"] = key
    state.save()
    if changed:
        say("The address or the version changed: send your friends this new ZIP.")
    return path


# ---------------------------------------------------------------- the launcher
def powershell() -> str:
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                        "powershell.exe")


def run_installer(package: str, game: str) -> int:
    return subprocess.run([powershell(), "-NoLogo", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File",
                           os.path.join(package, "scripts", "Install-IronsightPlayer.ps1"),
                           "-SourceGameRoot", game, "-Quiet"], cwd=package).returncode


def keep_host(base: str) -> None:
    """This file beside the server, before the installer runs: the shortcut it makes starts this copy ("again")."""
    target = os.path.join(base, "ironsight_host.py")
    if os.path.abspath(__file__) != os.path.abspath(target):
        shutil.copyfile(os.path.abspath(__file__), target + ".tmp")
        os.replace(target + ".tmp", target)


def last_release(base: str, state: State) -> str:
    """The installed launcher of the last Play alone or Host a server, for the shortcut."""
    play = state.get("play") if isinstance(state.get("play"), dict) else {}
    release = os.path.join(releases_dir(), str(play.get("manifest", ""))[:20].lower())
    if not play.get("manifest") or not os.path.isfile(os.path.join(release, MANIFEST)) \
            or not os.path.isfile(os.path.join(base, "server", "run_server.py")) or not whole(release):
        raise Stop("Your server or its launcher is not on this PC any more, or not all of it. Start Play alone.cmd from the folder you "
                   "downloaded (or download it again): your accounts and progress are kept.")
    return release


def whole(release: str) -> bool:
    """Every file on the installed launcher's list is there and right (an antivirus program may have taken one)."""
    try:
        return all(sha_file(os.path.join(release, *rel.split("/"))) == want for rel, want in read_manifest(release).items())
    except (OSError, Stop):
        return False


def install_launcher(base: str, game: str, base_stamp: str, state: State) -> str:
    """The installed launcher for this PC's server; made and installed only when something changed."""
    key = [base_stamp, server_pin(base)]
    play = state.get("play") if isinstance(state.get("play"), dict) else {}
    release = os.path.join(releases_dir(), str(play.get("manifest", ""))[:20].lower())
    installed = bool(play.get("manifest")) and play.get("key") == key and bool(key[1]) \
        and os.path.isfile(os.path.join(release, MANIFEST)) \
        and sha_file(os.path.join(release, MANIFEST)) == play["manifest"]
    if installed and PKG != release and not whole(release):
        say("Some of the launcher's files are missing or changed. Your antivirus may have removed them.")
        installed = False
    if installed and state.get("game_mark") == game_mark(game):
        return release
    if game_running():
        raise Stop("Ironsight is running. Close the game, then start this file again.")
    made = None
    if installed:
        say("Another Ironsight launcher was used last, or Steam checked the game's files. They are being prepared for this one")
        say("again. That takes a minute or two and is only needed after such a change. Your accounts, keys and settings stay.")
        package = release
    else:
        say("Making your launcher...")
        made, manifest = make_package(base, "127.0.0.1", "play")
        play = {"manifest": manifest, "key": [base_stamp, server_pin(base)]}
        release = os.path.join(releases_dir(), manifest[:20].lower())
        package = made
        say("Installing it. Windows may ask for approval once: the game's files are prepared then, and every file")
        say("that changes is backed up.")
    code = run_installer(package, game)
    if code != 0 or not os.path.isfile(os.path.join(release, "scripts", "start_ironsight.pyw")):
        raise Stop("The launcher was not installed. The reason is in the text above.\n"
                   "If you said No to the Windows question, start this file again and say Yes.")
    if made:
        shutil.rmtree(made, ignore_errors=True)
    state["play"], state["game_mark"] = play, game_mark(game)
    state.save()
    return release


def owner_name(base: str) -> str:
    """The first account on this server, the one made here: friends' accounts come after it. "" when it can't be read."""
    try:
        names = accounts(base, "list").get("names") or []
    except Stop:
        return ""
    return names[0] if names and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", names[0]) else ""


def open_launcher(release: str, game: str, name: str = "") -> None:
    """name: the launcher opens on SIGN IN with it, unless it has a sign-in of its own saved (Launch-IronsightGui.ps1)."""
    env = {k: v for k, v in os.environ.items() if k.upper() != "IRONSIGHT_ACCOUNT_NAME"}
    if name:
        env["IRONSIGHT_ACCOUNT_NAME"] = name
    subprocess.Popen([os.path.join(release, "runtime", "pythonw.exe"),
                      os.path.join(release, "scripts", "start_ironsight.pyw"), "-GameRoot", game], cwd=release, env=env)


# ---------------------------------------------------------------- one at a time
class Lock:
    """Held while this window is open, so a second double-click doesn't start a second server."""

    def __init__(self, path: str) -> None:
        self.fh = open(path, "a+b")
        try:
            if WINDOWS:
                import msvcrt
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.held = True
        except OSError:
            self.held = False

    def close(self) -> None:
        self.fh.close()


# ---------------------------------------------------------------- the server
class ServerLog:
    """server.log, written here from what the server prints, so that it has an end: a server that runs for weeks, or a
    player who makes it complain all day, must not fill the disk. Two files of LOG_MAX at most."""

    def __init__(self, base: str) -> None:
        self.path = os.path.join(base, "server.log")
        self.fh = None
        self.size = 0
        self._open()
        self.write(time.strftime("\r\n==== %Y-%m-%d %H:%M:%S\r\n").encode())

    def _open(self) -> None:
        self.fh = open(self.path, "ab", buffering=0)
        self.size = os.path.getsize(self.path)

    def write(self, data: bytes) -> None:
        if self.size + len(data) > LOG_MAX and self.size:
            self.fh.close()
            try:
                os.replace(self.path, os.path.join(os.path.dirname(self.path), "server.old.log"))
            except OSError:                    # somebody has it open (Windows): begin it again instead
                try:
                    os.truncate(self.path, 0)
                except OSError:
                    pass
            self._open()
        if self.size + len(data) <= LOG_MAX:   # (neither worked: what comes now is left out)
            self.fh.write(data)
            self.size += len(data)

    def follow(self, child) -> None:
        """Until the server ends. The pipe is emptied whatever happens to the file: a full one would stop the server."""
        def run() -> None:
            while True:
                data = child.stdout.read1(65536)
                if not data:
                    return
                try:
                    self.write(data)
                except (OSError, ValueError):  # a full disk, or the file closed: lines are lost, not the match
                    pass
        self.thread = threading.Thread(target=run, daemon=True, name="server.log")
        self.thread.start()
        child.log_thread = self.thread

    def close(self) -> None:
        thread = getattr(self, "thread", None)
        if thread is not None:
            thread.join(3)                     # its last words
        self.fh.close()


def start_server(base: str, bind: str, game: str) -> tuple:
    events = os.path.join(base, "data", "events.jsonl")
    try:
        if os.path.getsize(events) > EVENTS_MAX:
            os.replace(events, os.path.join(base, "data", "events.old.jsonl"))
    except OSError:
        pass
    # to a file, not this window: a click in the window would pause the server at its next line
    log = ServerLog(base)
    child = subprocess.Popen(server_args(base, "serve") + [
        "--bind", bind, "--game-config", os.path.join(game, "config.ini")],
        cwd=base, env=server_env(base), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log.follow(child)
    return child, log


def log_tail(base: str, count: int = 8) -> str:
    try:
        with open(os.path.join(base, "server.log"), "rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 8000))
            return last_lines(fh.read().decode("utf-8", "replace"), count)
    except OSError:
        return "(no log)"


def wait_ready(base: str, child, seconds: float = 180) -> None:
    end, shown = time.monotonic() + seconds, False
    while time.monotonic() < end:
        if child.poll() is not None:
            if getattr(child, "log_thread", None) is not None:
                child.log_thread.join(3)       # its last words
            raise Stop("The server stopped while starting. Its last lines:\n  " + log_tail(base) + AGAIN)
        if answers_as(server_pin(base)) and tcp_open(PORTS["primary"]) and tcp_open(PORTS["channel"]):
            return
        if not shown and time.monotonic() > end - seconds + 10:
            say("  (the first start takes longer)")
            shown = True
        time.sleep(0.5)
    raise Stop("The server did not answer in time. Its last lines:\n  " + log_tail(base) + AGAIN)


def firewall_text() -> str:
    p = PORTS
    return (
        "If friends can't connect:\n"
        "  - The first time, Windows may ask about python.exe. Tick Private networks, then Allow.\n"
        "  - If it didn't ask, or you said no: Windows Security > Firewall & network protection > Allow an app\n"
        f"    through firewall, and allow this program on Private networks:\n    {sys.executable}\n"
        f"    It uses TCP ports {p['primary']}, {p['channel']}, {p['auth']} and UDP port {p['udp']}.\n"
        "  - Friends in another house: your router has to forward those four ports to this PC, and the address in\n"
        "    the ZIP has to be your public one. Only do that for people you trust.\n"
        "  - \"Hosting guide.html\" in the folder you extracted goes through it step by step.\n"
        "This program changes none of that for you.")


def run(mode: str) -> int:
    global PKG
    if not WINDOWS and not os.environ.get("IRONSIGHT_HOST_ANY_OS"):
        raise Stop("This runs on Windows.")
    base = base_dir()
    os.makedirs(os.path.join(base, "data"), exist_ok=True)
    if mode == "password":
        return new_password(base)
    if mode == "gift":
        return gift(base)
    say("IRONSIGHT: " + ("host a server for friends" if mode == "host" else "play alone, on your own server"))
    say()
    state = State(os.path.join(base, "own_server.json"))
    if mode == "again":
        PKG = last_release(base, state)                # its installer and its hashes; it has no server folder
        if state.get("running") == "host":
            say("This is for you alone. If friends want to join, close this and start Host a server.cmd instead.")
            say()
    manifest = read_manifest(PKG)
    lock = Lock(os.path.join(base, "own_server.lock"))
    child = None
    try:
        if not lock.held:
            if not answers_as(server_pin(base)):
                raise Stop("Your server is already starting in another window. Look for it on the taskbar.")
            if mode == "host" and state.get("running") != "host":
                raise Stop("Your server is running for this PC only. Close its window, then start Host a server.cmd "
                           "again.")
            say("Your server is already running in another window. Opening the launcher.")
            play = state.get("play") or {}
            open_launcher(os.path.join(releases_dir(), str(play.get("manifest", ""))[:20].lower()), state["game"],
                          owner_name(base))
            return 0
        bind = "0.0.0.0" if mode == "host" else "127.0.0.1"
        check_ports(bind)
        if mode != "again":
            check_own_files(manifest)
        game = find_game(state)
        say(f"Game: {game}")
        if mode == "again":
            base_stamp = state["play"]["key"][0]
        else:
            copy_server(base, manifest, state)
            keep_host(base)
            base_stamp = sha_file(os.path.join(PKG, MANIFEST))
        address = ask_address(state) if mode == "host" else ""
        release = install_launcher(base, game, base_stamp, state)
        zip_path = friends_zip(base, address, base_stamp, state) if mode == "host" else ""
        name = first_account(base) or owner_name(base)
        say()
        say("Starting the server...")
        state["running"] = "alone" if mode == "again" else mode
        state.save()
        opened = False
        while True:
            child, log = start_server(base, bind, game)
            try:
                wait_ready(base, child)
                if not opened:
                    opened = True
                    open_launcher(release, game, name)
                    say("The server is running, and the launcher is opening.")
                    say("In the launcher, type your password and press PLAY."
                        + (f" Your account here: {name}." if name else ""))
                    if mode == "host":
                        say()
                        say(f"Your friends install the launcher in this ZIP, then press CREATE ACCOUNT:\n  {zip_path}")
                        if WINDOWS:
                            subprocess.Popen(["explorer.exe", "/select,", zip_path])
                        say(firewall_text())
                    say()
                    say("KEEP THIS WINDOW OPEN while you play. Close it to stop the server.")
                code = child.wait()
            finally:
                log.close()
            if code != 3:                              # 3: the server asks for a restart (run_server.py)
                break
            say("Restarting the server...")
        if code:
            raise Stop(f"The server stopped (code {code}). Its last lines:\n  " + log_tail(base)
                       + f"\nThe whole log: {os.path.join(base, 'server.log')}" + AGAIN)
        say("The server stopped.")
        return 0
    finally:
        if child is not None and child.poll() is None:
            try:
                child.wait(5)                          # Ctrl+C reached the server too: it saves and stops
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                child.terminate()
        lock.close()


def wait_to_close(mode: str, code: int) -> int:
    """The shortcut has no .cmd around it that keeps the window open: the message would be gone at once."""
    if mode == "again":
        say()
        try:
            input("Press Enter to close this window.")
        except (EOFError, KeyboardInterrupt):
            pass
    return code


def main(argv: list) -> int:
    mode = (argv[-1] if argv else "").lower()
    if mode not in ("alone", "host", "password", "again", "gift"):
        say("Double-click Play alone.cmd or Host a server.cmd.")
        return 2
    try:
        return run(mode)
    except Stop as stop:
        say()
        say(str(stop))
        return wait_to_close(mode, 1)
    except KeyboardInterrupt:
        say()
        say("Stopped.")
        return 0
    except OSError as exc:
        say()
        say(f"Windows refused something this needs: {exc}{AGAIN}")
        return wait_to_close(mode, 1)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
