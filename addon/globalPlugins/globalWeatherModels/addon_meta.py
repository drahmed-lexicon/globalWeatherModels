# -*- coding: utf-8 -*-
"""Single source of truth for Global Weather Models version & publishing metadata.

Bump `ADDON_VERSION` here only. Everything else derives from this module:
- `buildVars.py` -> `manifest.ini`, package filename and `.po` header sync
- HTTP `User-Agent` strings (Open-Meteo, USGS/EMSC, NOAA GHCN, GitHub updater)
- profile backup metadata
- the GitHub Releases self-updater
"""

from __future__ import annotations

import re

ADDON_NAME = "globalWeatherModels"
ADDON_VERSION = "2.1.0"

# TODO(publish): replace the placeholder GitHub owner with the real account or
# organization that hosts the repository, then cut a release. While the owner
# stays "OWNER", the self-updater reports "unconfigured" instead of querying GitHub.
ADDON_GITHUB_REPO = "OWNER/globalWeatherModels"
ADDON_GITHUB_URL = f"https://github.com/{ADDON_GITHUB_REPO}"
_PLACEHOLDER_GITHUB_OWNERS = frozenset({"owner"})


_GITHUB_URL_OWNER_RE = re.compile(r"^https?://(?:www\.)?github\.com/([^/]+)", re.IGNORECASE)


def is_placeholder_github_repo(repo_value: str) -> bool:
	"""Returns True when `repo_value` (slug or GitHub URL) is empty or still uses the placeholder owner."""
	raw = (repo_value or "").strip()
	match = _GITHUB_URL_OWNER_RE.match(raw)
	owner = match.group(1) if match else raw.split("/", 1)[0]
	return not owner or owner.lower() in _PLACEHOLDER_GITHUB_OWNERS
