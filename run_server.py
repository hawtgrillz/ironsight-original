#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Command line for the self-hosted Ironsight stand-in server.

  python3 run_server.py serve --public-host 192.168.1.50 --bind 0.0.0.0
  python3 run_server.py make-package --package <player package dir> \\
      --out <new dir> --public-host 192.168.1.50
  python3 run_server.py create-account NAME PASSWORD HANDLE
"""

from __future__ import annotations

import argparse
from pathlib import Path
import os
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))


def _windows_clock(resolution: float) -> bool:
    """Python before 3.13 on Windows counts time.monotonic() in 15.6 ms steps, half a movement state: the bots'
    33 ms steps came out as 31 or 47 ms. The fine clock instead, before the server's modules are loaded."""
    if resolution < 0.002:
        return False
    time.monotonic = time.perf_counter
    return True


def _patient_replace(replace=os.replace, tries: int = 40, wait: float = 0.025):
    """os.replace for Windows, which refuses it while any thread (or an antivirus) has the old file open: the
    server's settings, progress and loadouts are saved that way, so try again for up to a second."""
    def patient(src, dst, **kw):
        for left in range(tries, -1, -1):
            try:
                return replace(src, dst, **kw)
            except PermissionError:
                if not left:
                    raise
                time.sleep(wait)
    return patient


if os.name == "nt":
    _windows_clock(time.get_clock_info("monotonic").resolution)
    os.replace = _patient_replace()

try:
    import cryptography  # noqa: E402,F401
except ImportError:
    raise SystemExit("One Python package is missing. Install it with this command, then try again:\n\n"
                     f"  \"{sys.executable}\" -m pip install cryptography\n") from None

from ironsight_retail.relay_identity import RelayLane  # noqa: E402
from sightline_dev.auth_server import AuthServer  # noqa: E402
from sightline_dev.certs import ensure_certificate  # noqa: E402
from sightline_dev.eventlog import EventLog  # noqa: E402
from sightline_dev.lanes import TCPLane, UDPLane  # noqa: E402
from sightline_dev import datadir  # noqa: E402
from sightline_dev.hotreload import HotHandler, HotUDPHandler  # noqa: E402
from sightline_dev.configguard import ConfigGuard, DEFAULT_GAME_CONFIG  # noqa: E402
from sightline_dev.profile import PackageError, build_endpoints, make_dev_package  # noqa: E402
from sightline_dev.store import AccountStore  # noqa: E402


# Where the server's accounts, progress and settings live: the data folder beside this one. The rules' own files
# (match_settings.json, progress.json ...) are always there; the accounts and the log went to "data" wherever the
# command was typed, so a server started from inside its own folder had half of its data in each (Dec 21).
DATA_DIR = Path(datadir.DATA)


# Regional servers (sightline_dev/regionlink.py) are our own servers' only: the public copy comes without that file.
HAS_REGIONS = (Path(__file__).resolve().parent / "sightline_dev" / "regionlink.py").is_file()
REGION_OPTIONS = {"region_api_port", "region_trust", "main_api", "main_pin", "region_name", "no_auth", "sandbox",
                  "own_loadouts"}


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--data", default=str(DATA_DIR),
                        help="accounts, certificates and log (default: the data folder beside this one)")
    parser.add_argument("--public-host", default=None,
                        help="the address players connect to (127.0.0.1: only this PC)")
    parser.add_argument("--auth-port", type=int, default=32446)
    parser.add_argument("--primary-port", type=int, default=32443)
    parser.add_argument("--channel-port", type=int, default=32444)
    parser.add_argument("--udp-port", type=int, default=32445)


def _certs(args):
    hosts = (args.public_host,) if args.public_host else ()
    auth = ensure_certificate(Path(args.data) / "certs", "auth", hosts)
    lanes = ensure_certificate(Path(args.data) / "certs", "lanes", hosts)
    return auth, lanes


def _own_files_only(data) -> None:
    """On Linux and macOS: what the server writes (password hashes, sign-ins, chat, addresses) is for its own user alone, the
    files from before too (Dec 23, the security audit). On Windows a folder in the user's own profile is that already."""
    if os.name != "posix":
        return
    os.umask(0o077)
    folder = Path(data)
    try:
        if folder.resolve() == DATA_DIR.resolve() and folder.is_dir():
            os.chmod(folder, 0o700)
        for name in ("accounts.sqlite3", "accounts.sqlite3-wal", "accounts.sqlite3-shm", "events.jsonl", "events.jsonl.old"):
            if (folder / name).is_file():
                os.chmod(folder / name, 0o600)
    except OSError as exc:                 # another user's folder: it runs all the same
        print(f"the data folder's rights could not be set: {type(exc).__name__}", file=sys.stderr)


def _seed_original_settings(dst: Path | None = None, src: Path | None = None) -> bool:
    """Dec 17 (the owner: a server that isn't ours plays the original game): a server started with no
    match_settings.json gets sightline_dev/original_settings.json, once (tools/original_settings.py says what is in
    it). Our own servers have their file already and are never touched."""
    import shutil
    here = Path(__file__).resolve().parent / "sightline_dev"
    dst = dst or DATA_DIR / "match_settings.json"
    src = src or here / "original_settings.json"
    if dst.exists():
        return _new_original_settings(dst, src)
    if not src.is_file():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    print(f"first start: the original game's settings -> {dst}", file=sys.stderr)
    return True


def _new_original_settings(dst: Path, src: Path) -> bool:
    """(Dec 22) A newer version of the server brings settings the first start couldn't write yet (the store without W
    Coin goods was one): on a server that isn't ours ("self_hosted") they are added. Nothing its owner has in the file is
    changed; the file as it was is kept beside it (.before-update)."""
    import json
    import shutil
    try:
        mine, new = (json.loads(f.read_text(encoding="utf-8")) for f in (dst, src))
        if not isinstance(mine, dict) or mine.get("self_hosted") is not True:
            return False
        missing = {k: v for k, v in new.items() if k not in mine}
        inside, news = mine.get("progression"), new.get("progression")
        if isinstance(inside, dict) and isinstance(news, dict):      # (Dec 23) and the ones in that block
            more = {k: v for k, v in news.items() if k not in inside}
            if more:
                missing["progression"] = {**inside, **more}
        if not missing:
            return False
        shutil.copyfile(dst, str(dst) + ".before-update")
        tmp = dst.with_suffix(".tmp")
        tmp.write_text(json.dumps({**mine, **missing}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, dst)
    except (OSError, ValueError):
        return False                       # (a mistake in the file is said just after: _settings_mistake)
    print(f"new settings of this version added: {', '.join(sorted(missing))}", file=sys.stderr)
    return False


def _start_settings(path: Path | None = None) -> dict:
    """data/match_settings.json as the server starts (what only a start can use)."""
    import json
    path = path or DATA_DIR / "match_settings.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _number(value) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else 0.0


def _settings_mistake(path: Path | None = None) -> str:
    """What is wrong with data/match_settings.json, or "". A server started over a file with a typing mistake would
    run on the code's own defaults (our servers' rules), without a word."""
    import json
    path = path or DATA_DIR / "match_settings.json"
    try:
        if not isinstance(json.loads(path.read_text(encoding="utf-8")), dict):
            return "it has to start with { and end with }"
    except FileNotFoundError:
        return ""
    except json.JSONDecodeError as exc:
        return f"line {exc.lineno}: {exc.msg}"
    except (OSError, ValueError) as exc:
        return str(exc)
    return ""


def _taken_ports(args, tcp: tuple, udp: tuple) -> list[str]:
    """The ports this server needs that another program holds, as text: a plain message before anything starts,
    not a Python error halfway."""
    import errno
    import socket
    out = []
    for kind, ports, sock in (("TCP", tcp, socket.SOCK_STREAM), ("UDP", udp, socket.SOCK_DGRAM)):
        for port in ports:
            s = socket.socket(socket.AF_INET, sock)
            try:
                if os.name != "nt" and sock == socket.SOCK_STREAM:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind((args.bind, port))
            except OSError as exc:
                if exc.errno == errno.EADDRINUSE or getattr(exc, "winerror", None) in (10013, 10048):
                    out.append(f"{kind} {port}")
            finally:
                s.close()
    return out


def _gift(args) -> int:
    """Give a player GP (coins) or CHIPs on this server, straight in the account's progress file. It uses the same
    grant and the same limits as the in-game admin command !gift. Meant for the server's own owner."""
    from sightline_dev import datalock, progress
    kind = "chips" if args.kind == "chips" else "gp"          # "coins" is another word for GP
    unit = "CHIP" if kind == "chips" else "GP"
    cap = progress.GIFT_CHIPS_MAX if kind == "chips" else progress.GIFT_GP_MAX
    try:
        amount = int(str(args.amount).replace(",", ""))
    except ValueError:
        print(f"The amount must be a whole number, for example:  gift {args.handle} {args.kind} 10000")
        return 1
    if amount <= 0:
        print("The amount must be more than 0.")
        return 1
    if amount > cap:
        print(f"That is more than one gift can give ({cap:,} {unit}). Give it in a few steps, "
              f"or type it in the game as an admin:  !gift {args.handle} {kind} {cap}")
        return 1

    accounts = AccountStore(Path(args.data) / "accounts.sqlite3")
    rows = [a for a in accounts.list_accounts() if str(a["handle"]).lower() == args.handle.lower()]
    if not rows:
        print(f"No player with the in-game name {args.handle!r} on this server.")
        print("See the names (the 'in-game name' column) with:")
        print(f'  "{sys.executable}" "{Path(__file__).name}" list-accounts')
        return 1
    account_id, handle = rows[0]["id"], rows[0]["handle"]

    if datalock.busy(args.data) is True:
        print("A server is running on this data. It keeps players' progress in memory, so a change made here would be "
              "lost when it saves. Stop that server first, or give it in the game as an admin:")
        print(f"  !gift {handle} {kind} {amount}")
        return 1

    store = progress.Store(str(Path(args.data) / "progress.json"))
    result = progress.update(account_id, lambda st: progress.gift(st, kind, amount), store=store)
    if not result.get("ok"):
        if result.get("reason") == "wallet":
            print(f"That would put {handle} over the most a wallet can hold ({progress.WALLET_MAX:,} {unit}).")
        else:
            print(f"That amount can't be gifted (up to {cap:,} {unit} at a time).")
        return 1
    new = store.get(account_id, create=False) or {}
    print(f"Gave {handle} {amount:,} {unit}; new balance {int(new.get(kind, 0)):,} {unit}.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run auth, TCP lanes and the UDP lane")
    _common(serve)
    serve.add_argument("--bind", default="127.0.0.1",
                       help="address to listen on (0.0.0.0 for the LAN)")
    serve.add_argument("--closed", action="store_true", help="disable self-registration")
    serve.add_argument("--greeting-hex", default="2600",
                       help="payload sent first on the primary lane ('' for none)")
    serve.add_argument("--game-config", default=str(DEFAULT_GAME_CONFIG),
                       help="game config.ini whose [login] id is kept at 'local' ('' to disable)")
    serve.add_argument("--game-dir", default="", help=argparse.SUPPRESS)    # (not needed any more; still accepted)
    # main server: the API regional servers use (sightline_dev/regionlink.py)
    serve.add_argument("--region-api-port", type=int, default=0,
                       help="main server: serve the region API on this port (0 = off)")
    serve.add_argument("--region-trust", default="",
                       help="main server: regions.json listing each regional server's api_key")
    # regional server: accounts and loadouts come from the main server
    serve.add_argument("--main-api", default="",
                       help="regional server: the main server's region API, host:port")
    serve.add_argument("--main-pin", default="",
                       help="regional server: SHA-256 of the main server's lanes certificate")
    serve.add_argument("--region-name", default="",
                       help="regional server: its name in regions.json (e.g. eu)")
    serve.add_argument("--no-auth", action="store_true",
                       help="do not run the account service (regional servers)")
    # several matches at once (sightline_dev/workers.py): this process keeps
    # the lobby and its own match, N more processes play one match each
    serve.add_argument("--match-workers", type=int, default=0,
                       help="extra match processes on this machine (0 = one match at a time)")
    serve.add_argument("--lab-folder", default="", help=argparse.SUPPRESS)      # sightline_dev/testlab.py
    serve.add_argument("--worker-index", type=int, default=0, help=argparse.SUPPRESS)
    serve.add_argument("--worker-socket", default="", help=argparse.SUPPRESS)
    serve.add_argument("--sandbox", action="store_true",
                       help="regional server whose play changes nothing on the main server: "
                            "progress kept here, loadouts taken once and never sent back "
                            "(the test server)")
    serve.add_argument("--own-loadouts", action="store_true",
                       help="regional server with its own loadout set on the main server (the PUG servers): "
                            "progress as any region, loadouts kept apart from the players' own")

    pkg = sub.add_parser("make-package", help="copy a player package, retargeted here")
    pkg.add_argument("--classic-launcher", action="store_true",
                     help=argparse.SUPPRESS)               # nothing any more; still accepted
    _common(pkg)
    pkg.add_argument("--package", required=True)
    pkg.add_argument("--out", required=True)

    acct = sub.add_parser("create-account", help="create an account directly")
    _common(acct)
    acct.add_argument("username")
    acct.add_argument("password")
    acct.add_argument("handle")

    lst = sub.add_parser("list-accounts", help="list player accounts (no passwords)")
    _common(lst)

    rst = sub.add_parser("reset-password", help="give an account a new password")
    _common(rst)
    rst.add_argument("username")
    rst.add_argument("password", nargs="?", help="new password (default: a random one, printed)")

    gift = sub.add_parser("gift", help="give a player GP (coins) or CHIPs on this server")
    _common(gift)
    gift.add_argument("handle", help="the player's in-game name (call sign), as list-accounts shows it")
    gift.add_argument("kind", choices=("gp", "coins", "chips"), help="gp or coins for coins, chips for CHIPs")
    gift.add_argument("amount", help="how many (a whole number)")

    if not HAS_REGIONS:
        for action in serve._actions:
            if action.dest in REGION_OPTIONS:
                action.help = argparse.SUPPRESS
    args = parser.parse_args()
    if not HAS_REGIONS and args.command == "serve" and (args.main_api or args.region_api_port or args.sandbox
                                                        or args.own_loadouts):
        parser.error("this copy of the server has no regional servers")
    try:
        Path(args.data).mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"The server can't start: the data folder {args.data} can't be made ({exc.strerror or exc}).\n"
              "Move the server to a folder of your own, or give another one with --data.", file=sys.stderr)
        return 1
    _own_files_only(args.data)

    if args.command == "create-account":
        import re
        if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,16}", args.handle):       # the launcher starts the game for no other
            print("The account was not made: the in-game name can have 1 to 16 letters, digits, _ . or -, no spaces.")
            return 1
        store = AccountStore(Path(args.data) / "accounts.sqlite3")
        try:
            account = store.register(args.username, args.password, args.handle)
        except ValueError as exc:            # (store.AccountError too)
            print(f"The account was not made: {exc}")
            return 1
        print(f"created account {account.account_id} ({account.handle})")
        return 0

    if args.command == "list-accounts":
        store = AccountStore(Path(args.data) / "accounts.sqlite3")
        rows = store.list_accounts()
        print(f"{len(rows)} account(s)")
        print(f"{'id':>4}  {'account name':<24} {'in-game name':<18} created")
        for r in rows:
            made = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["created_at"]))
            name, handle = ("".join(c if c.isprintable() else ascii(c)[1:-1] for c in r[k]) for k in ("username", "handle"))
            print(f"{r['id']:>4}  {name:<24} {handle:<18} {made}")
        return 0

    if args.command == "reset-password":
        import secrets as _secrets
        store = AccountStore(Path(args.data) / "accounts.sqlite3")
        new_password = args.password or _secrets.token_urlsafe(9)
        try:
            account_id = store.reset_password(args.username, new_password)
        except ValueError as exc:
            print(f"Could not reset it: {exc}")
            return 1
        print(f"account {account_id} ({args.username}): password changed, old sessions ended")
        if not args.password:
            print(f"new password: {new_password}")
            print("Send it to the player privately; they can keep using it.")
        return 0

    if args.command == "gift":
        return _gift(args)

    (auth_cert, auth_key, auth_pin), (lane_cert, lane_key, lane_pin) = _certs(args)

    if args.command == "make-package":
        if not args.public_host:
            parser.error("--public-host is required")
        endpoints = build_endpoints(
            public_host=args.public_host, auth_port=args.auth_port, auth_pin=auth_pin,
            primary_port=args.primary_port, channel_port=args.channel_port,
            udp_port=args.udp_port, lane_pin=lane_pin,
        )
        overrides, additions = {}, {}
        try:
            out = make_dev_package(args.package, args.out, endpoints, overrides=overrides, additions=additions)
        except PackageError as exc:
            print(f"The launcher was not made: {exc}")
            return 1
        print(f"wrote {out}\nauth pin  {auth_pin}\nlane pin  {lane_pin}")
        return 0

    # the bots' sight grids are unpacked once into <data>/sight_cache and mapped from there by every process
    # (sightline_dev/sight3d.py)
    os.environ.setdefault("IRONSIGHT_SIGHT_CACHE", str(Path(args.data).resolve() / "sight_cache"))
    regional = bool(args.main_api)
    if not regional and not args.sandbox:
        _seed_original_settings()
        wrong = _settings_mistake()
        if wrong:
            print(f"There is a mistake in {DATA_DIR / 'match_settings.json'}\n  {wrong}\n"
                  "Often it is a missing comma or quote on that line or the one above it. Correct it, or delete the "
                  "file to get the original game's settings again.", file=sys.stderr)
            return 1
    start = _start_settings()
    events = Path(args.data) / "events.jsonl"
    if args.lab_folder:
        try:
            from sightline_dev import testlab
            testlab.open_lab(args.lab_folder, args.bind, args.worker_index, start)
        except (ImportError, ValueError) as exc:
            print(f"The test lab doesn't start: {exc}", file=sys.stderr)
            return 1
        testlab.S["data"] = str(args.data)
        events = Path(testlab.worker_log(str(args.data), args.worker_index))
    # not echoed to the system's log (it filled /var/log/syslog, Oct 27); IRONSIGHT_ECHO_EVENTS=1 for a run in a terminal
    log = EventLog(events, echo=os.environ.get("IRONSIGHT_ECHO_EVENTS") == "1",
                   max_mb=_number(start.get("events_max_mb")))
    if start.get("connection_limits") is True:
        from sightline_dev import tlsserver
        tlsserver.PER_ADDRESS_SHARE = 0.25
    if regional:
        from sightline_dev import regionlink
        if not (args.main_pin and args.region_name):
            parser.error("--main-api needs --main-pin and --region-name")
        host, _, port = args.main_api.rpartition(":")
        region_key = regionlink.load_or_make_key(Path(args.data) / "certs" / "region_api.key")
        print(f"region {args.region_name} api_key {regionlink.public_hex(region_key)}", file=sys.stderr)
        main = regionlink.MainServer(host, int(port), args.main_pin, args.region_name, region_key)
        store = regionlink.MirrorStore(Path(args.data) / "accounts.sqlite3", main, log)
        store.sandbox = bool(args.sandbox)
        store.own_loadouts = bool(getattr(args, "own_loadouts", False))
        if not args.sandbox:
            # progress (levels, GP, owned guns, missions) stays on the main server
            store.progress = regionlink.ProgressRemote(main, log)
            from sightline_dev import matchstate as _ms
            _ms.__dict__.setdefault("LOGIN_FLOW_STATE", {})["progress_remote"] = store.progress
        # clans and ratings too: one set for every region (sightline_dev/shared.py)
        from sightline_dev import shared as _shared
        _shared.set_remote(regionlink.SharedRemote(main, log))
    else:
        store = AccountStore(Path(args.data) / "accounts.sqlite3")
    if args.worker_index:
        return _run_worker(args, store, log)
    if args.match_workers > 0:
        import socket
        if not hasattr(socket, "AF_UNIX") and not args.lab_folder:
            print("--match-workers needs Linux. On Windows the server plays one match at a time.", file=sys.stderr)
            return 1
    auth_here = not args.no_auth and not regional
    taken = _taken_ports(args, ((args.auth_port,) if auth_here else ()) + (args.primary_port, args.channel_port),
                         (args.udp_port,))
    if taken:
        print("The server can't start: another program uses " + ", ".join(taken) + ".\n"
              "Is the server already running in another window? If not, close that program or restart the PC.",
              file=sys.stderr)
        return 1
    from sightline_dev import datalock
    data_lock = datalock.hold(args.data)                     # so "gift" by hand knows a server is running on this data
    servers = []
    if auth_here:
        servers.append(AuthServer(store, str(auth_cert), str(auth_key), args.bind, args.auth_port, log,
                                  registration_open=not args.closed))
    servers += [
        TCPLane(store, RelayLane.PRIMARY, str(lane_cert), str(lane_key), args.bind,
                args.primary_port, log, HotHandler(store, log),
                greeting=bytes.fromhex(args.greeting_hex) if args.greeting_hex else None),
        TCPLane(store, RelayLane.CHANNEL, str(lane_cert), str(lane_key), args.bind,
                args.channel_port, log, HotHandler(store, log)),
        UDPLane(store, args.bind, args.udp_port, log, HotUDPHandler(log)),
    ]
    if regional:
        # a sandbox's changes go to the test server's shared set (Nov 16)
        servers.append(regionlink.LoadoutSync(store, log=log))
        servers.append(regionlink.LivePush(main, str(Path(args.data) / "live_status.json")))
    if args.region_api_port:
        from sightline_dev import regionlink
        if not args.region_trust:
            parser.error("--region-api-port needs --region-trust")
        servers.append(regionlink.RegionAPI(store, str(lane_cert), str(lane_key), args.bind,
                                            args.region_api_port, args.region_trust,
                                            str(Path(args.data) / "region_live"), log))
    if args.game_config and Path(args.game_config).is_file():
        servers.append(ConfigGuard(args.game_config, log))
        print(f"keeping [login] id=local in {args.game_config}", file=sys.stderr)
    for server in servers:
        server.start()
    if not regional:
        _progress_in_background()
    if args.match_workers > 0:
        servers.append(_start_router(args, log))
    print(f"listening on {args.bind}: auth {args.auth_port}, primary {args.primary_port}, "
          f"channel {args.channel_port}, udp {args.udp_port}", file=sys.stderr)
    print(f"events are written to {events}", file=sys.stderr)
    # Restart on request: a file data/restart.request makes the server stop
    # with exit code 3, and the script or service that runs it starts it
    # again (lets code that only loads at startup, like lanes.py, go live
    # unattended).
    restart_flag = Path(args.data) / "restart.request"
    try:
        restart_flag.unlink()
    except OSError:
        pass
    exit_code = 0
    try:
        while True:
            time.sleep(2.0)
            if restart_flag.exists():
                try:
                    restart_flag.unlink()
                except OSError:
                    pass
                log.write("server_restart_requested")
                print("restart requested: stopping (the loop script starts the server again)",
                      file=sys.stderr)
                exit_code = 3
                break
    except KeyboardInterrupt:
        pass
    finally:
        _flush_progress()
        for server in servers:
            server.close()
        store.close()
        log.close()
        if data_lock is not None:
            data_lock.close()
    return exit_code


def _flush_progress() -> None:
    try:
        from sightline_dev import progress
        progress.STORE.flush()
    except Exception as exc:          # never in the way of stopping
        print(f"progress flush: {exc}", file=sys.stderr)


def _progress_in_background() -> None:
    """Nov 9: the main server saves players' progress from one writer
    thread (progress.Store.start_writer: on disk within SAVE_DELAY, ~1 s)
    instead of in every change (~80 ms each, lock held, inside every
    region's POST /progress). A stop (systemctl restart, deploys, the
    scheduled restart: SIGTERM) writes what's waiting first."""
    import signal
    from sightline_dev import progress
    progress.STORE.start_writer()

    def stop(signum, _frame):
        _flush_progress()
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)
    signal.signal(signal.SIGTERM, stop)


def _start_router(args, log):
    """The main process's side of the match workers (workers.py)."""
    from sightline_dev import hotreload, lanes, workers
    argv = [sys.executable, str(Path(__file__).resolve())]
    skip = False
    for a in sys.argv[1:]:
        if skip:
            skip = False
            continue
        if a == "--match-workers":
            skip = True
            continue
        if a.startswith("--match-workers="):
            continue
        argv.append(a)
    router = workers.Router(args.match_workers, str(Path(args.data).resolve() / "workers.sock"), argv, log)

    def udp_push(launch_id, payload):
        lane = lanes.ACTIVE_UDP_LANE
        if lane is not None:
            lane.push(launch_id, payload)

    def on_message(index, kind, header, payload):
        module, _gen = hotreload._current_module(log)
        hook = getattr(module, "worker_router_message", None)
        if hook is not None:
            hook(index, kind, header, payload)
    router.udp_push = udp_push
    router.on_message = on_message
    lanes.ROUTER = router
    print(f"starting {args.match_workers} match worker(s)", file=sys.stderr)
    return router.start()


def _run_worker(args, store, log) -> int:
    """A match worker: no listening ports; the main process relays its
    players' match links and UDP over a local socket (workers.py)."""
    from sightline_dev import hotreload, lanes, workers
    tcp, udp = HotHandler(store, log), HotUDPHandler(log)
    client = workers.WorkerClient(args.worker_index, args.worker_socket, tcp, udp, log)
    pipe = workers.PipeUDP(client)
    pipe._log = log                      # login_flow logs through the active UDP lane
    lanes.ACTIVE_UDP_LANE = pipe

    def on_message(kind, header, payload):
        module, _gen = hotreload._current_module(log)
        hook = getattr(module, "worker_message", None)
        if hook is not None:
            hook(kind, header, payload)

    def status():
        module, _gen = hotreload._current_module(log)
        hook = getattr(module, "worker_status", None)
        return hook() if hook is not None else {}
    client.on_message, client.status_fn = on_message, status
    module, _gen = hotreload._current_module(log)
    attach = getattr(module, "worker_attach", None)
    if attach is not None:
        attach(client)
    client.connect()
    log.write("worker_up", worker=args.worker_index, pid=os.getpid())
    print(f"match worker {args.worker_index} up", file=sys.stderr)
    try:
        client.run()
    finally:
        log.write("worker_down", worker=args.worker_index)
        store.close()
        log.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
