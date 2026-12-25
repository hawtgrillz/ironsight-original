# SPDX-License-Identifier: AGPL-3.0-only
"""The launcher's folder for its sign-ins, settings and notes (scripts/IronsightEndpointProfiles.psm1,
Get-IronsightStateRoot): one per server that isn't ours, named by IRONSIGHT_STATE_FOLDER in the processes it starts."""

from __future__ import annotations

import os
import re

ROOT = "IronsightOriginal"


def state_dir() -> str | None:
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return None
    name = os.environ.get("IRONSIGHT_STATE_FOLDER", "")
    if not re.fullmatch(r"AccountLaunch(-[0-9a-f]{12})?", name):
        name = "AccountLaunch"
    return os.path.join(base, ROOT, name)
