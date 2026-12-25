# SPDX-License-Identifier: AGPL-3.0-only
"""Build a player package that points at this server.

The launcher hash-pins its endpoint file twice: in ``MANIFEST.sha256`` and as a
constant inside ``scripts/IronsightEndpointProfiles.psm1``. Changing the file
therefore means rewriting both, which this module does on a *copy* of the
package. It never touches the original.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil

ENDPOINTS_PATH = "client/ironsight-endpoints.json"
PSM1_PATH = "scripts/IronsightEndpointProfiles.psm1"
MANIFEST_NAME = "MANIFEST.sha256"
_PSM1_CONSTANT = re.compile(
    r"(\$script:ExpectedEndpointManifestSha256 = \(\s*')([A-F0-9]{64})(')"
)
_MANIFEST_LINE = re.compile(r"^([A-F0-9]{64}) \*(.+)$")


def build_endpoints(
    *,
    public_host: str,
    auth_port: int,
    auth_pin: str,
    primary_port: int,
    channel_port: int,
    udp_port: int,
    lane_pin: str,
    tls_name: str = "game.sightline.internal",
    region: str = "nae",
    display_name: str = "Self-hosted",
) -> dict:
    """Return an endpoint document the launcher's validator accepts.

    Constraints taken from ``IronsightEndpointProfiles.psm1``: the profile must
    be named ``Public``, hosts cannot be loopback or wildcard, the four ports
    must be distinct, and pins are 64 hex characters.
    """

    return {
        "schema_version": 4,
        "default_profile": "Public",
        "profiles": {
            "Public": {
                "enabled": True,
                "auth_host": public_host,
                "auth_port": auth_port,
                "auth_certificate_sha256": auth_pin,
                "transport_security": "tls-aead-v2",
                "default_region": region,
                "information": {
                    "host": public_host,
                    "primary_tcp_port": primary_port,
                    "channel_tcp_port": channel_port,
                    "tcp_certificate_sha256": [lane_pin],
                    "tls_server_name": tls_name,
                },
                "regions": {
                    region: {
                        "enabled": True,
                        "display_name": display_name,
                        "host": public_host,
                        "primary_tcp_port": primary_port,
                        "channel_tcp_port": channel_port,
                        "gameplay_udp_port": udp_port,
                        "tcp_certificate_sha256": [lane_pin],
                        "tls_server_name": tls_name,
                    }
                },
            }
        },
    }


def _sha256_upper(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


class PackageError(Exception):
    """make_dev_package can't go on: a sentence for whoever typed the command."""


def make_dev_package(package_dir: str | Path, out_dir: str | Path, endpoints: dict,
                     *, overrides: dict | None = None, additions: dict | None = None) -> Path:
    """Copy the package and retarget it. Returns the new package root."""

    package_dir, out_dir = Path(package_dir), Path(out_dir)
    if not (package_dir / MANIFEST_NAME).is_file() or not (package_dir / PSM1_PATH).is_file():
        raise PackageError(f"There is no unpacked Ironsight Original in {package_dir}.")
    if out_dir.exists():
        raise PackageError(f"The folder {out_dir} is there already. Delete it, or take another name after --out.")
    for rel in additions or ():
        if (package_dir / rel).exists():                 # (before anything is copied)
            raise PackageError(f"{rel} is in the package already. Is --classic-launcher missing?")
    # (Python's leftovers, once the package's own scripts ran there: the installer refuses files its list doesn't have)
    shutil.copytree(package_dir, out_dir, ignore=shutil.ignore_patterns("__pycache__"))

    endpoints_bytes = (json.dumps(endpoints, indent=2) + "\n").encode("utf-8")
    (out_dir / ENDPOINTS_PATH).write_bytes(endpoints_bytes)
    new_endpoint_hash = _sha256_upper(endpoints_bytes)

    psm1_path = out_dir / PSM1_PATH
    psm1_text = psm1_path.read_bytes().decode("utf-8")
    if len(_PSM1_CONSTANT.findall(psm1_text)) != 1:
        raise RuntimeError("could not find the endpoint hash constant exactly once")
    psm1_text = _PSM1_CONSTANT.sub(
        lambda m: m.group(1) + new_endpoint_hash + m.group(3), psm1_text
    )
    psm1_path.write_bytes(psm1_text.encode("utf-8"))

    new_hashes = {
        ENDPOINTS_PATH: new_endpoint_hash,
        PSM1_PATH: _sha256_upper(psm1_path.read_bytes()),
    }
    # Replacement launcher files (e.g. another launcher window,
    # scripts/Launch-IronsightGui.ps1): only files the package already lists,
    # so the installer's integrity check still sees exactly the same file set.
    for rel, data in (overrides or {}).items():
        target = out_dir / rel
        if not target.is_file():
            raise RuntimeError(f"override target not in package: {rel}")
        target.write_bytes(data)
        new_hashes[rel] = _sha256_upper(data)
    # New files (e.g. an icon in client/): written and appended to
    # the manifest so the installer copies and verifies them like the rest.
    added = {}
    for rel, data in (additions or {}).items():
        target = out_dir / rel
        if target.exists():
            raise RuntimeError(f"addition already in package: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        added[rel] = _sha256_upper(data)
    manifest_path = out_dir / MANIFEST_NAME
    lines = manifest_path.read_bytes().decode("utf-8").splitlines(keepends=True)
    seen: set[str] = set()
    rewritten = []
    for line in lines:
        body = line.rstrip("\r\n")
        ending = line[len(body):]
        match = _MANIFEST_LINE.match(body)
        if match and match.group(2) in new_hashes:
            seen.add(match.group(2))
            line = f"{new_hashes[match.group(2)]} *{match.group(2)}{ending}"
        rewritten.append(line)
    if seen != set(new_hashes):
        raise RuntimeError("manifest is missing an expected entry")
    if added:
        ending = "\r\n" if rewritten and rewritten[-1].endswith("\r\n") else "\n"
        if rewritten and not rewritten[-1].endswith(("\n", "\r")):
            rewritten[-1] += ending
        rewritten += [f"{h} *{rel}{ending}" for rel, h in sorted(added.items())]
    manifest_path.write_bytes("".join(rewritten).encode("utf-8"))
    return out_dir


def verify_manifest(package_root: str | Path) -> list[str]:
    """Return a list of manifest problems (empty when the package is consistent)."""

    root = Path(package_root)
    problems = []
    expected = {}
    for line in (root / MANIFEST_NAME).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        match = _MANIFEST_LINE.match(line)
        if not match:
            problems.append(f"malformed line: {line[:40]}")
            continue
        expected[match.group(2)] = match.group(1)
    actual = {
        p.relative_to(root).as_posix(): p
        for p in root.rglob("*")
        if p.is_file() and p.name != MANIFEST_NAME
    }
    for rel in sorted(set(expected) - set(actual)):
        problems.append(f"missing: {rel}")
    for rel in sorted(set(actual) - set(expected)):
        problems.append(f"unexpected: {rel}")
    for rel in sorted(set(actual) & set(expected)):
        if _sha256_upper(actual[rel].read_bytes()) != expected[rel]:
            problems.append(f"hash mismatch: {rel}")
    return problems
