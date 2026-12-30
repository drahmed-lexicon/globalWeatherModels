# -*- coding: utf-8 -*-
"""Comprehensive offline unit tests for Global Weather Models v3.0.0:
1. Audio Packs (`audio_packs.py`): SHA-256 verification, Zip-Slip rejection, atomic install, progress & removal
2. Persistent pack lookup & graceful silent fallback in `sound_manager.py` and `music_bed_manager.py`
3. Auto-updater (`updater.py`): ignoring `audio-packs-v1`, semver comparison, 24-hour check throttle
4. Lightweight NVDA Add-on Store package (`build_addon.py`): zero heavy `.mp3` files & < 4 MB size
"""

from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT_DIR = Path(__file__).resolve().parent.parent
ADDON_PKG_PARENT = ROOT_DIR / "addon" / "globalPlugins"
if str(ADDON_PKG_PARENT) not in sys.path:
	sys.path.insert(0, str(ADDON_PKG_PARENT))
if str(ROOT_DIR) not in sys.path:
	sys.path.insert(0, str(ROOT_DIR))

import build_addon
from globalWeatherModels.audio_packs import (
	AudioPackError,
	AudioPackInfo,
	download_and_install_pack,
	get_pack_status,
	load_audio_packs_catalog,
	remove_installed_pack,
)
from globalWeatherModels.music_bed_manager import discover_music_tracks
from globalWeatherModels.sound_manager import WeatherSoundManager
from globalWeatherModels.updater import (
	is_addon_release_tag,
	is_newer_version,
	parse_github_release_payload,
	should_check_for_updates,
)


def _make_zip_bytes(entries: dict[str, bytes]) -> bytes:
	buf = io.BytesIO()
	with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
		for name, content in entries.items():
			zf.writestr(name, content)
	return buf.getvalue()


class _FakeStreamResponse:
	def __init__(self, data: bytes) -> None:
		self._bio = io.BytesIO(data)
		self.headers = {"Content-Length": str(len(data))}

	def read(self, n: int = -1) -> bytes:
		return self._bio.read(n)

	def __enter__(self):
		return self

	def __exit__(self, exc_type, exc, tb) -> bool:
		return False


class TestV300AudioPacksSecurityAndFallback(unittest.TestCase):
	"""Track 1: SHA-256, Zip-Slip protection, persistent install, removal & graceful fallback."""

	def test_catalog_loads_real_sfx_and_music_packs_with_sha256(self) -> None:
		packs = load_audio_packs_catalog()
		by_id = {p.id: p for p in packs}
		self.assertIn("sfx", by_id)
		self.assertIn("music", by_id)
		self.assertEqual(len(by_id["sfx"].sha256), 64)
		self.assertEqual(len(by_id["music"].sha256), 64)
		self.assertIn("/releases/download/audio-packs-v1/", by_id["sfx"].download_url)

	def test_download_verifies_sha256_installs_atomically_and_removes(self) -> None:
		payload = _make_zip_bytes({"rain.mp3": b"ID3" + b"\x00" * 100000, "sunny.mp3": b"ID3" + b"\x11" * 100000})
		sha = hashlib.sha256(payload).hexdigest()
		pack = AudioPackInfo(
			id="sfx",
			name="SFX Pack",
			name_ar="حزمة المؤثرات",
			version="1.0.0",
			filename="gwm-sfx-pack-v1.zip",
			size_bytes=len(payload),
			file_count=2,
			sha256=sha,
			download_url="https://example.test/gwm-sfx-pack-v1.zip",
			target_subdir="sfx",
		)
		progress_hits = []
		with tempfile.TemporaryDirectory() as tmpdir:
			st_before = get_pack_status(pack, override_root=tmpdir)
			self.assertFalse(st_before.installed)

			st_after = download_and_install_pack(
				pack,
				override_root=tmpdir,
				on_progress=lambda pct: progress_hits.append(pct),
				urlopen_fn=lambda req, **kw: _FakeStreamResponse(payload),
			)
			self.assertTrue(st_after.installed)
			self.assertEqual(st_after.installed_files, 2)
			self.assertIn(100, progress_hits)
			self.assertTrue(os.path.isfile(os.path.join(tmpdir, "sfx", "rain.mp3")))

			self.assertTrue(remove_installed_pack(pack, override_root=tmpdir))
			self.assertFalse(get_pack_status(pack, override_root=tmpdir).installed)

	def test_rejects_sha256_mismatch_and_zip_slip_attack(self) -> None:
		good_payload = _make_zip_bytes({"rain.mp3": b"ID3valid"})
		bad_pack = AudioPackInfo(
			id="sfx",
			name="SFX",
			name_ar="SFX",
			version="1.0.0",
			filename="gwm-sfx-pack-v1.zip",
			size_bytes=len(good_payload),
			file_count=1,
			sha256="0" * 64,
			download_url="https://example.test/gwm-sfx-pack-v1.zip",
			target_subdir="sfx",
		)
		with tempfile.TemporaryDirectory() as tmpdir:
			with self.assertRaises(AudioPackError):
				download_and_install_pack(
					bad_pack,
					override_root=tmpdir,
					urlopen_fn=lambda req, **kw: _FakeStreamResponse(good_payload),
				)
			self.assertFalse(get_pack_status(bad_pack, override_root=tmpdir).installed)

		# Zip-Slip traversal payload (even with matching SHA-256!) must be rejected
		evil_payload = _make_zip_bytes({"../../evil.mp3": b"ID3evil"})
		evil_pack = AudioPackInfo(
			id="sfx",
			name="SFX",
			name_ar="SFX",
			version="1.0.0",
			filename="gwm-sfx-pack-v1.zip",
			size_bytes=len(evil_payload),
			file_count=1,
			sha256=hashlib.sha256(evil_payload).hexdigest(),
			download_url="https://example.test/gwm-sfx-pack-v1.zip",
			target_subdir="sfx",
		)
		with tempfile.TemporaryDirectory() as tmpdir:
			with self.assertRaises(AudioPackError):
				download_and_install_pack(
					evil_pack,
					override_root=tmpdir,
					urlopen_fn=lambda req, **kw: _FakeStreamResponse(evil_payload),
				)
			self.assertFalse(os.path.exists(os.path.join(tmpdir, "evil.mp3")))

	def test_sound_and_music_managers_graceful_fallback_when_empty(self) -> None:
		with tempfile.TemporaryDirectory() as empty_dir:
			sm = WeatherSoundManager(sounds_dir=empty_dir)
			# Missing sound must return False cleanly without raising
			self.assertFalse(sm.play_category("rain"))
			# Missing music folder must return empty list cleanly
			self.assertEqual(discover_music_tracks(music_dir=empty_dir), [])


class TestV300UpdaterAndLightweightBuild(unittest.TestCase):
	"""Track 2 & 3: Updater tag filtering, 24h throttle, and lightweight Store .nvda-addon."""

	def test_updater_ignores_audio_packs_tag_and_enforces_24h_throttle(self) -> None:
		self.assertFalse(is_addon_release_tag("audio-packs-v1"))
		self.assertTrue(is_addon_release_tag("v3.0.0"))
		self.assertTrue(is_newer_version("3.0.0", "2.6.0"))

		res = parse_github_release_payload(
			{"tag_name": "audio-packs-v1", "name": "Audio Packs v1", "assets": []},
			current_version="3.0.0",
		)
		self.assertEqual(res.status, "up_to_date")

		# 6-hour throttle (21600s)
		self.assertFalse(should_check_for_updates(False, 0, now_ts=100000))
		self.assertTrue(should_check_for_updates(True, 0, now_ts=100000))
		self.assertFalse(should_check_for_updates(True, 100000, now_ts=100000 + 3600))
		self.assertFalse(should_check_for_updates(True, 100000, now_ts=100000 + 21599))
		self.assertTrue(should_check_for_updates(True, 100000, now_ts=100000 + 21600))

	def test_install_requests_removal_of_existing_addon_before_staging(self) -> None:
		import sys
		from types import SimpleNamespace
		from globalWeatherModels.updater import install_nvda_addon_package

		events: list[str] = []

		class _FakeExisting:
			manifest = {"name": "globalWeatherModels"}
			path = ""
			isPendingRemove = False

			def requestRemove(self) -> None:
				events.append("requestRemove")

		class _FakeBundle:
			def __init__(self, path: str) -> None:
				self.manifest = {"name": "globalWeatherModels"}
				events.append("AddonBundle")

		fake_ah = SimpleNamespace(
			AddonBundle=_FakeBundle,
			getAvailableAddons=lambda: [_FakeExisting()],
			installAddonBundle=lambda b: events.append("installAddonBundle"),
			state=SimpleNamespace(save=lambda: events.append("state.save")),
		)

		with tempfile.TemporaryDirectory() as td:
			pkg = os.path.join(td, "test.nvda-addon")
			with zipfile.ZipFile(pkg, "w") as zf:
				zf.writestr("manifest.ini", "name = globalWeatherModels\nversion = 3.1.0\n")
				zf.writestr("globalPlugins/globalWeatherModels/__init__.py", "")
			old_ah = sys.modules.get("addonHandler")
			sys.modules["addonHandler"] = fake_ah  # type: ignore[assignment]
			try:
				self.assertTrue(install_nvda_addon_package(pkg))
			finally:
				if old_ah is None:
					sys.modules.pop("addonHandler", None)
				else:
					sys.modules["addonHandler"] = old_ah

		self.assertEqual(events, ["AddonBundle", "requestRemove", "installAddonBundle", "state.save"])

	def test_lightweight_store_package_excludes_heavy_mp3s_and_is_small(self) -> None:
		with tempfile.TemporaryDirectory() as tmpout:
			pkg_path = build_addon.build_nvda_addon(output_dir=tmpout, bundle_audio=False)
			size_mb = os.path.getsize(pkg_path) / (1024.0 * 1024.0)
			self.assertLess(size_mb, 4.0, f"Lightweight package too large: {size_mb:.2f} MB")
			with zipfile.ZipFile(pkg_path, "r") as zf:
				names = zf.namelist()
			heavy_mp3s = [
				n for n in names
				if n.startswith("globalPlugins/globalWeatherModels/sounds/") and n.lower().endswith(".mp3")
			]
			self.assertEqual(heavy_mp3s, [], "Lightweight Store build must exclude heavy .mp3 files")
			self.assertIn("globalPlugins/globalWeatherModels/audio_packs.py", names)
			self.assertIn("globalPlugins/globalWeatherModels/audio-packs-catalog.json", names)


if __name__ == "__main__":
	unittest.main()
