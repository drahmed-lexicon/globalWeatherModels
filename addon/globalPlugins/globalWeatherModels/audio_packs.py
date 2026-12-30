# -*- coding: utf-8 -*-
"""Downloadable Audio Packs manager (`audio_packs.py`) for Global Weather Models v3.0.0+.

Stores downloaded SFX & Background Music packs in NVDA's persistent user config directory:
    `<configPath>/globalWeatherModels/audio_packs/sfx/`
    `<configPath>/globalWeatherModels/audio_packs/music/`
so packs survive add-on upgrades without re-downloading.

Security guarantees:
  - Mandatory SHA-256 verification against `audio-packs-catalog.json` before extraction.
  - Strict Zip-Slip path traversal protection (`validate_zip_members_safe`).
  - Atomic directory swap from temporary staging folder.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import os
import re
import shutil
import ssl
import tempfile
from typing import Any, Callable, Dict, List, Optional
import urllib.request
import zipfile

from .addon_meta import ADDON_GITHUB_URL, ADDON_VERSION

try:
	import globalVars  # type: ignore
except ImportError:
	globalVars = None  # type: ignore

USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"
CATALOG_FILENAME = "audio-packs-catalog.json"
_HEX_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ALLOWED_SUBDIRS = frozenset({"sfx", "music"})


class AudioPackError(Exception):
	"""Raised when an audio pack download, SHA-256 check, or extraction fails."""


@dataclass(frozen=True)
class AudioPackInfo:
	id: str  # "sfx" | "music"
	name: str
	name_ar: str
	version: str
	filename: str
	size_bytes: int
	file_count: int
	sha256: str
	download_url: str
	target_subdir: str  # "sfx" | "music"


@dataclass(frozen=True)
class AudioPackStatus:
	pack: AudioPackInfo
	installed: bool
	installed_files: int
	installed_bytes: int
	target_dir: str


def get_audio_packs_root(override_root: Optional[str] = None) -> str:
	"""Returns the persistent audio packs root directory that survives add-on updates."""
	if override_root:
		return os.path.abspath(override_root)
	cfg_path = ""
	if globalVars is not None:
		app_args = getattr(globalVars, "appArgs", None)
		cfg_path = str(getattr(app_args, "configPath", "") or "").strip()
	if cfg_path:
		return os.path.join(cfg_path, "globalWeatherModels", "audio_packs")
	return os.path.join(tempfile.gettempdir(), "gwm_audio_packs")


def get_sfx_pack_dir(override_root: Optional[str] = None) -> str:
	return os.path.join(get_audio_packs_root(override_root), "sfx")


def get_music_pack_dir(override_root: Optional[str] = None) -> str:
	return os.path.join(get_audio_packs_root(override_root), "music")


def _default_catalog_path() -> str:
	return os.path.join(os.path.dirname(os.path.abspath(__file__)), CATALOG_FILENAME)


def load_audio_packs_catalog(catalog_path: Optional[str] = None) -> List[AudioPackInfo]:
	"""Loads pack metadata from the bundled `audio-packs-catalog.json`."""
	path = catalog_path or _default_catalog_path()
	if os.path.isfile(path):
		try:
			with open(path, "r", encoding="utf-8") as fp:
				raw = json.load(fp)
			packs: List[AudioPackInfo] = []
			for item in raw.get("packs", []) if isinstance(raw, dict) else []:
				if not isinstance(item, dict):
					continue
				subdir = str(item.get("target_subdir") or "").strip().lower()
				if subdir not in _ALLOWED_SUBDIRS:
					continue
				packs.append(
					AudioPackInfo(
						id=str(item.get("id") or subdir),
						name=str(item.get("name") or subdir),
						name_ar=str(item.get("name_ar") or item.get("name") or subdir),
						version=str(item.get("version") or "1.0.0"),
						filename=str(item.get("filename") or f"gwm-{subdir}-pack-v1.zip"),
						size_bytes=int(item.get("size_bytes") or 0),
						file_count=int(item.get("file_count") or 0),
						sha256=str(item.get("sha256") or "").strip().lower(),
						download_url=str(item.get("download_url") or "").strip(),
						target_subdir=subdir,
					)
				)
			if packs:
				return packs
		except Exception:
			pass

	base_url = f"{ADDON_GITHUB_URL}/releases/download/audio-packs-v1"
	return [
		AudioPackInfo(
			id="sfx",
			name="Weather, Astronomy, Seismic & Prayer Sound Effects Pack",
			name_ar="حزمة المؤثرات الصوتية الجوية والفلكية والزلزالية والصلاة",
			version="1.0.0",
			filename="gwm-sfx-pack-v1.zip",
			size_bytes=5_500_000,
			file_count=23,
			sha256="",
			download_url=f"{base_url}/gwm-sfx-pack-v1.zip",
			target_subdir="sfx",
		),
		AudioPackInfo(
			id="music",
			name="Broadcast Background Music Bed Pack (44.1/48 kHz Stereo)",
			name_ar="حزمة الموسيقى الخلفية الإذاعية للنشرات الموسعة (ستيريو عالي النقاء)",
			version="1.0.0",
			filename="gwm-music-pack-v1.zip",
			size_bytes=45_000_000,
			file_count=10,
			sha256="",
			download_url=f"{base_url}/gwm-music-pack-v1.zip",
			target_subdir="music",
		),
	]


def get_pack_status(pack: AudioPackInfo, override_root: Optional[str] = None) -> AudioPackStatus:
	"""Checks whether `pack` is installed in the persistent audio packs directory."""
	target_dir = os.path.join(get_audio_packs_root(override_root), pack.target_subdir)
	if not os.path.isdir(target_dir):
		return AudioPackStatus(pack=pack, installed=False, installed_files=0, installed_bytes=0, target_dir=target_dir)

	count = 0
	total_bytes = 0
	for fname in os.listdir(target_dir):
		full = os.path.join(target_dir, fname)
		if os.path.isfile(full) and fname.lower().endswith((".mp3", ".wav")):
			count += 1
			try:
				total_bytes += os.path.getsize(full)
			except OSError:
				pass
	return AudioPackStatus(
		pack=pack,
		installed=count > 0,
		installed_files=count,
		installed_bytes=total_bytes,
		target_dir=target_dir,
	)


def validate_zip_members_safe(zf: zipfile.ZipFile, dest_dir: str) -> List[zipfile.ZipInfo]:
	"""Validates every member in `zf` against Zip-Slip path traversal before extraction."""
	real_dest = os.path.realpath(dest_dir)
	safe_infos: List[zipfile.ZipInfo] = []
	for info in zf.infolist():
		raw_name = info.filename
		if not raw_name or raw_name.endswith("/"):
			continue
		norm_slashes = raw_name.replace("\\", "/")
		if norm_slashes.startswith("/") or ":" in norm_slashes:
			raise AudioPackError(f"Unsafe archive entry path rejected (Zip-Slip): {raw_name}")
		parts = [p for p in norm_slashes.split("/") if p]
		if any(p in ("..", ".") for p in parts):
			raise AudioPackError(f"Unsafe relative path traversal rejected (Zip-Slip): {raw_name}")
		target_path = os.path.realpath(os.path.join(real_dest, *parts))
		if not (target_path == real_dest or target_path.startswith(real_dest + os.sep)):
			raise AudioPackError(f"Archive entry escapes target directory (Zip-Slip): {raw_name}")
		safe_infos.append(info)
	return safe_infos


def download_and_install_pack(
	pack: AudioPackInfo,
	override_root: Optional[str] = None,
	on_progress: Optional[Callable[[int], None]] = None,
	timeout_seconds: float = 90.0,
	urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> AudioPackStatus:
	"""Downloads, SHA-256 verifies, Zip-Slip validates, and atomically installs an audio pack."""
	if pack.target_subdir not in _ALLOWED_SUBDIRS:
		raise AudioPackError(f"Invalid audio pack target subdirectory: {pack.target_subdir}")
	if not pack.download_url:
		raise AudioPackError("Audio pack download URL is empty.")
	expected_sha = (pack.sha256 or "").strip().lower()
	if not _HEX_SHA256_RE.match(expected_sha):
		raise AudioPackError("Audio pack catalog is missing a valid SHA-256 digest.")

	root_dir = get_audio_packs_root(override_root)
	os.makedirs(root_dir, exist_ok=True)
	target_dir = os.path.join(root_dir, pack.target_subdir)

	tmp_zip_fd, tmp_zip_path = tempfile.mkstemp(prefix=f"gwm_{pack.id}_", suffix=".zip", dir=root_dir)
	os.close(tmp_zip_fd)
	staging_dir = tempfile.mkdtemp(prefix=f"gwm_stage_{pack.id}_", dir=root_dir)

	try:
		req = urllib.request.Request(pack.download_url, headers={"User-Agent": USER_AGENT})
		open_kwargs: Dict[str, Any] = {"timeout": timeout_seconds}
		if urlopen_fn is urllib.request.urlopen:
			open_kwargs["context"] = ssl.create_default_context()

		hasher = hashlib.sha256()
		downloaded = 0
		last_milestone = 0
		with urlopen_fn(req, **open_kwargs) as resp, open(tmp_zip_path, "wb") as out_fp:
			hdr_len = getattr(resp, "headers", None)
			total_expected = 0
			if hdr_len is not None:
				try:
					total_expected = int(hdr_len.get("Content-Length") or 0)
				except (TypeError, ValueError):
					total_expected = 0
			if total_expected <= 0:
				total_expected = max(1, pack.size_bytes)

			while True:
				chunk = resp.read(65536)
				if not chunk:
					break
				out_fp.write(chunk)
				hasher.update(chunk)
				downloaded += len(chunk)
				if on_progress is not None and total_expected > 0:
					pct = min(99, int((downloaded * 100) / total_expected))
					for milestone in (25, 50, 75):
						if pct >= milestone > last_milestone:
							last_milestone = milestone
							try:
								on_progress(milestone)
							except Exception:
								pass

		if downloaded == 0:
			raise AudioPackError("Downloaded audio pack file is empty.")

		actual_sha = hasher.hexdigest().lower()
		if not hmac.compare_digest(actual_sha, expected_sha):
			raise AudioPackError(
				f"SHA-256 verification failed for {pack.filename} "
				f"(expected {expected_sha[:12]}..., got {actual_sha[:12]}...)."
			)

		try:
			with zipfile.ZipFile(tmp_zip_path, "r") as zf:
				corrupt = zf.testzip()
				if corrupt is not None:
					raise AudioPackError(f"Corrupt entry inside audio pack ZIP: {corrupt}")
				safe_infos = validate_zip_members_safe(zf, staging_dir)
				if not safe_infos:
					raise AudioPackError("Audio pack ZIP contains no valid audio files.")
				for info in safe_infos:
					fname = os.path.basename(info.filename.replace("\\", "/"))
					if not fname.lower().endswith((".mp3", ".wav")):
						continue
					dest_file = os.path.join(staging_dir, fname)
					with zf.open(info, "r") as src_f, open(dest_file, "wb") as dst_f:
						shutil.copyfileobj(src_f, dst_f)
		except zipfile.BadZipFile as exc:
			raise AudioPackError(f"Invalid audio pack ZIP archive: {exc}") from exc

		# Atomic swap into persistent target directory
		backup_dir = target_dir + ".old"
		if os.path.exists(backup_dir):
			shutil.rmtree(backup_dir, ignore_errors=True)
		if os.path.exists(target_dir):
			os.replace(target_dir, backup_dir)
		try:
			os.replace(staging_dir, target_dir)
		except Exception:
			if os.path.exists(backup_dir) and not os.path.exists(target_dir):
				os.replace(backup_dir, target_dir)
			raise
		finally:
			if os.path.exists(backup_dir):
				shutil.rmtree(backup_dir, ignore_errors=True)

		if on_progress is not None:
			try:
				on_progress(100)
			except Exception:
				pass

		return get_pack_status(pack, override_root=override_root)
	finally:
		if os.path.exists(tmp_zip_path):
			try:
				os.remove(tmp_zip_path)
			except OSError:
				pass
		if os.path.exists(staging_dir):
			shutil.rmtree(staging_dir, ignore_errors=True)


def remove_installed_pack(pack: AudioPackInfo, override_root: Optional[str] = None) -> bool:
	"""Removes an installed audio pack directory to reclaim disk space."""
	target_dir = os.path.join(get_audio_packs_root(override_root), pack.target_subdir)
	if not os.path.isdir(target_dir):
		return False
	shutil.rmtree(target_dir, ignore_errors=True)
	return not os.path.exists(target_dir)


def format_size_mb(size_bytes: int, lang: str = "ar") -> str:
	mb = max(0.0, float(size_bytes) / (1024.0 * 1024.0))
	unit = "ميجابايت" if lang == "ar" else "MB"
	return f"{mb:.1f} {unit}"
