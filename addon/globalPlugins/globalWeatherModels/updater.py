# -*- coding: utf-8 -*-
"""GitHub Releases self-updater for Global Weather Models (stdlib only).

Update packages are authenticated by the SHA-256 digest published in the GitHub
release asset metadata (`assets[].digest`): a missing or mismatching digest
aborts the download before any file is written or opened.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import os
import re
import ssl
import tempfile
from typing import Any, Dict, Optional, Sequence, Tuple
import urllib.error
import urllib.request
import zipfile

from .addon_meta import ADDON_GITHUB_REPO, ADDON_VERSION, is_placeholder_github_repo

DEFAULT_GITHUB_REPO = ADDON_GITHUB_REPO
CURRENT_ADDON_VERSION = ADDON_VERSION
USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"

_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_GITHUB_URL_RE = re.compile(
	r"^https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git|/.*)?$",
	re.IGNORECASE,
)
_HEX_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ADDON_SEMVER_TAG_RE = re.compile(r"^[vV]?\d+\.\d+(?:\.\d+)?(?:[-+][A-Za-z0-9_.-]+)?$")
DEFAULT_UPDATE_CHECK_INTERVAL_SECONDS = 6.0 * 3600.0


def _log_info(message: str) -> None:
	try:
		from logHandler import log as _nvda_log  # type: ignore

		_nvda_log.info(f"GlobalWeatherModels.updater: {message}")
	except Exception:
		pass


def _log_warning(message: str) -> None:
	try:
		from logHandler import log as _nvda_log  # type: ignore

		_nvda_log.warning(f"GlobalWeatherModels.updater: {message}")
	except Exception:
		pass


@dataclass(frozen=True)
class UpdateCheckResult:
	status: str  # "update_available" | "up_to_date" | "unconfigured" | "error"
	current_version: str
	latest_version: str = ""
	release_name: str = ""
	changelog: str = ""
	download_url: str = ""
	asset_name: str = ""
	html_url: str = ""
	published_at: str = ""
	error_message: str = ""
	asset_sha256: str = ""


def is_addon_release_tag(tag_name: str) -> bool:
	"""Returns True only for semantic add-on release tags (e.g. `v3.0.0`), ignoring tags like `audio-packs-v1`."""
	cleaned = (tag_name or "").strip()
	return bool(_ADDON_SEMVER_TAG_RE.match(cleaned))


def should_check_for_updates(
	auto_enabled: bool,
	last_check_ts: float,
	now_ts: Optional[float] = None,
	min_interval_seconds: float = DEFAULT_UPDATE_CHECK_INTERVAL_SECONDS,
) -> bool:
	"""Returns True when automatic update check is enabled and at least 6 hours elapsed since last check."""
	if not auto_enabled:
		return False
	import time as _t

	now = float(now_ts) if now_ts is not None else _t.time()
	prev = float(last_check_ts or 0.0)
	if prev <= 0.0:
		return True
	return (now - prev) >= max(0.0, float(min_interval_seconds))


def parse_semver(version_str: str) -> Tuple[int, ...]:
	cleaned = (version_str or "").strip()
	if cleaned.startswith(("v", "V")):
		cleaned = cleaned[1:]
	if not cleaned:
		return (0, 0, 0)
	main_part = re.split(r"[-+]", cleaned, maxsplit=1)[0]
	parts: list[int] = []
	for token in main_part.split("."):
		digits = re.match(r"^(\d+)", token.strip())
		parts.append(int(digits.group(1)) if digits else 0)
	while len(parts) < 3:
		parts.append(0)
	return tuple(parts)


def is_newer_version(latest: str, current: str) -> bool:
	v_latest = parse_semver(latest)
	v_current = parse_semver(current)
	max_len = max(len(v_latest), len(v_current))
	padded_latest = v_latest + (0,) * (max_len - len(v_latest))
	padded_current = v_current + (0,) * (max_len - len(v_current))
	return padded_latest > padded_current


def normalize_github_repo(repo_value: str) -> str:
	raw = (repo_value or "").strip()
	if not raw:
		return ""
	m = _GITHUB_URL_RE.match(raw)
	if m:
		raw = m.group(1)
	raw = raw.strip("/")
	if _REPO_SLUG_RE.match(raw):
		return raw
	raise ValueError(f"Invalid GitHub repository slug: {repo_value}")


def normalize_sha256_digest(raw_digest: Any) -> str:
	"""Normalizes a GitHub asset `digest` (e.g. 'sha256:ab12...') to lowercase hex, or '' if invalid."""
	value = str(raw_digest or "").strip().lower()
	if value.startswith("sha256:"):
		value = value[7:]
	return value if _HEX_SHA256_RE.match(value) else ""


def pick_nvda_addon_asset(assets: Sequence[Dict[str, Any]]) -> Tuple[str, str, str]:
	"""Returns (download_url, asset_name, sha256_hex) for the first .nvda-addon release asset."""
	for asset in assets or ():
		if not isinstance(asset, dict):
			continue
		name = str(asset.get("name") or "")
		url = str(asset.get("browser_download_url") or "")
		if name.lower().endswith(".nvda-addon") and url:
			return url, name, normalize_sha256_digest(asset.get("digest"))
	return "", "", ""


def parse_github_release_payload(
	payload: Dict[str, Any],
	current_version: str,
) -> UpdateCheckResult:
	if not isinstance(payload, dict):
		return UpdateCheckResult(
			status="error",
			current_version=current_version,
			error_message="Invalid GitHub release payload.",
		)
	tag = str(payload.get("tag_name") or "").strip()
	if tag and not is_addon_release_tag(tag):
		# Non-addon release tag (e.g. `audio-packs-v1`) -> ignore cleanly
		return UpdateCheckResult(
			status="up_to_date",
			current_version=current_version,
			latest_version=current_version,
			release_name=str(payload.get("name") or tag).strip(),
			html_url=str(payload.get("html_url") or "").strip(),
		)
	latest_ver = tag[1:] if tag.startswith(("v", "V")) else tag
	if not latest_ver:
		latest_ver = str(payload.get("name") or "").strip()
	asset_url, asset_name, asset_sha256 = pick_nvda_addon_asset(payload.get("assets") or ())
	html_url = str(payload.get("html_url") or "").strip()
	release_name = str(payload.get("name") or latest_ver).strip()
	changelog = str(payload.get("body") or "").strip()
	published_at = str(payload.get("published_at") or "").strip()

	if is_newer_version(latest_ver, current_version):
		return UpdateCheckResult(
			status="update_available",
			current_version=current_version,
			latest_version=latest_ver,
			release_name=release_name,
			changelog=changelog,
			download_url=asset_url or html_url,
			asset_name=asset_name,
			html_url=html_url,
			published_at=published_at,
			asset_sha256=asset_sha256,
		)
	return UpdateCheckResult(
		status="up_to_date",
		current_version=current_version,
		latest_version=latest_ver or current_version,
		release_name=release_name,
		changelog=changelog,
		download_url=asset_url,
		asset_name=asset_name,
		html_url=html_url,
		published_at=published_at,
		asset_sha256=asset_sha256,
	)


def _ssl_context() -> ssl.SSLContext:
	return ssl.create_default_context()


def check_github_latest_release(
	repo: str,
	current_version: str,
	timeout_seconds: float = 12.0,
) -> UpdateCheckResult:
	clean_raw = (repo or "").strip() or DEFAULT_GITHUB_REPO
	try:
		slug = normalize_github_repo(clean_raw)
	except ValueError as exc:
		return UpdateCheckResult(
			status="error",
			current_version=current_version,
			error_message=str(exc),
		)
	if is_placeholder_github_repo(slug):
		return UpdateCheckResult(
			status="unconfigured",
			current_version=current_version,
			error_message="GitHub update repository is not configured.",
		)

	api_url = f"https://api.github.com/repos/{slug}/releases/latest"
	_log_info(f"Checking {api_url} (current={current_version})")
	req = urllib.request.Request(
		api_url,
		headers={
			"User-Agent": USER_AGENT,
			"Accept": "application/vnd.github+json",
		},
	)
	try:
		with urllib.request.urlopen(req, timeout=timeout_seconds, context=_ssl_context()) as resp:
			body = resp.read().decode("utf-8", errors="replace")
		payload = json.loads(body)
		result = parse_github_release_payload(payload, current_version=current_version)
		_log_info(
			f"Check complete: status={result.status}, latest={result.latest_version or 'n/a'}, "
			f"asset={result.asset_name or 'none'}"
		)
		return result
	except urllib.error.HTTPError as exc:
		err_msg = f"HTTP {exc.code}: {exc.reason}"
		_log_warning(f"GitHub API HTTP error: {err_msg}")
		try:
			exc.close()
		except Exception:
			pass
		return UpdateCheckResult(
			status="error",
			current_version=current_version,
			error_message=err_msg,
		)
	except Exception as exc:
		_log_warning(f"GitHub update check failed: {exc}")
		return UpdateCheckResult(
			status="error",
			current_version=current_version,
			error_message=str(exc),
		)


def download_addon_package(
	download_url: str,
	dest_dir: Optional[str] = None,
	filename: str = "",
	timeout_seconds: float = 45.0,
	expected_sha256: str = "",
) -> str:
	"""Downloads an add-on package and verifies its SHA-256 digest before writing it to disk.

	`expected_sha256` is mandatory and must come from the GitHub release asset
	metadata (`assets[].digest`). A missing or mismatching digest raises
	`ValueError` and leaves no file behind.
	"""
	if not download_url:
		raise ValueError("Download URL is empty.")
	expected = normalize_sha256_digest(expected_sha256)
	if not expected:
		raise ValueError(
			"Refusing to download update: no valid SHA-256 digest was provided by the release metadata."
		)
	target_dir = dest_dir or os.path.join(tempfile.gettempdir(), "gwm_updates")
	os.makedirs(target_dir, exist_ok=True)
	safe_name = os.path.basename((filename or "").strip()) or os.path.basename(download_url.split("?")[0])
	if not safe_name.lower().endswith(".nvda-addon"):
		safe_name = "globalWeatherModels-update.nvda-addon"
	dest_path = os.path.join(target_dir, safe_name)

	req = urllib.request.Request(download_url, headers={"User-Agent": USER_AGENT})
	with urllib.request.urlopen(req, timeout=timeout_seconds, context=_ssl_context()) as resp:
		data = resp.read()
	if not data:
		raise IOError("Downloaded update package is empty.")
	actual = hashlib.sha256(data).hexdigest()
	if not hmac.compare_digest(actual, expected):
		raise ValueError(
			f"SHA-256 verification failed for the downloaded update package "
			f"(expected {expected[:12]}..., got {actual[:12]}...)."
		)
	tmp_path = dest_path + ".part"
	try:
		with open(tmp_path, "wb") as fh:
			fh.write(data)
		os.replace(tmp_path, dest_path)
	except Exception:
		try:
			if os.path.exists(tmp_path):
				os.remove(tmp_path)
		except OSError:
			pass
		raise
	return dest_path


def is_valid_addon_package(addon_path: str) -> bool:
	"""Lightweight archive sanity check before handing a downloaded file to the installer."""
	if not addon_path or not os.path.isfile(addon_path):
		return False
	try:
		with zipfile.ZipFile(addon_path, "r") as zf:
			names = zf.namelist()
	except (OSError, zipfile.BadZipFile):
		return False
	return "manifest.ini" in names and any(n.startswith("globalPlugins/") for n in names)


def _clear_readonly_tree(root_path: str) -> None:
	"""Best-effort removal of Windows ReadOnly attributes across a directory tree."""
	import stat

	if not root_path or not os.path.isdir(root_path):
		return
	for dirpath, dirnames, filenames in os.walk(root_path):
		for name in list(dirnames) + list(filenames):
			full_path = os.path.join(dirpath, name)
			try:
				mode = os.stat(full_path).st_mode
				if not (mode & stat.S_IWRITE):
					os.chmod(full_path, mode | stat.S_IWRITE)
			except OSError:
				pass


def install_nvda_addon_package(addon_path: str) -> bool:
	"""Installs the downloaded .nvda-addon directly via NVDA's official addonHandler (with os.startfile fallback).

	Crucially calls `requestRemove()` on the currently installed version (if present)
	before `installAddonBundle()` so NVDA deletes the old folder before renaming
	`.pendingInstall` on restart—preventing Windows `PermissionError: [WinError 5]`.
	"""
	if not is_valid_addon_package(addon_path):
		return False
	try:
		import addonHandler  # type: ignore

		if hasattr(addonHandler, "AddonBundle") and hasattr(addonHandler, "installAddonBundle"):
			bundle = addonHandler.AddonBundle(addon_path)
			bundle_name = str(bundle.manifest.get("name") or "").strip().lower()
			if bundle_name and hasattr(addonHandler, "getAvailableAddons"):
				for existing in addonHandler.getAvailableAddons():
					try:
						ex_name = str(existing.manifest.get("name") or "").strip().lower()
						if ex_name != bundle_name:
							continue
						ex_path = getattr(existing, "path", "")
						if ex_path:
							_clear_readonly_tree(ex_path)
						if hasattr(existing, "requestRemove") and not getattr(existing, "isPendingRemove", False):
							_log_info(f"Requesting removal of existing addon '{ex_name}' before staging update.")
							existing.requestRemove()
					except Exception as rem_exc:
						_log_warning(f"Could not mark existing addon for removal: {rem_exc}")

			addonHandler.installAddonBundle(bundle)
			try:
				state = getattr(addonHandler, "state", None)
				if state is not None and hasattr(state, "save"):
					state.save()
			except Exception:
				pass
			_log_info(f"Staged addon update bundle '{bundle_name}' successfully for next NVDA restart.")
			return True
	except Exception as exc:
		_log_warning(f"addonHandler.installAddonBundle failed, falling back to os.startfile: {exc}")
	try:
		if hasattr(os, "startfile"):
			os.startfile(addon_path)  # type: ignore[attr-defined]
			return True
	except Exception as exc:
		_log_warning(f"os.startfile fallback failed: {exc}")
	return False
