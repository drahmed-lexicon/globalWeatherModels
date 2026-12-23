# -*- coding: utf-8 -*-
"""Release hygiene tests: single-source version metadata, publishing metadata, placeholder repo handling,
and SHA-256 authenticated self-updater downloads."""

from __future__ import annotations

import hashlib
import io
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDON_PKG_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if ROOT_DIR not in sys.path:
	sys.path.insert(0, ROOT_DIR)
if ADDON_PKG_PARENT not in sys.path:
	sys.path.insert(0, ADDON_PKG_PARENT)

import build_addon  # noqa: E402
import buildVars  # noqa: E402
from globalWeatherModels import addon_meta, api, earthquakes, ghcn_client, profile_backup, updater  # noqa: E402
from globalWeatherModels.config_store import ConfigStore  # noqa: E402


class _FakeHTTPResponse:
	def __init__(self, payload: bytes) -> None:
		self._payload = payload

	def read(self) -> bytes:
		return self._payload

	def __enter__(self) -> "_FakeHTTPResponse":
		return self

	def __exit__(self, *_exc: object) -> None:
		return None


class TestSingleSourceVersionAndPublishingMetadata(unittest.TestCase):
	def test_addon_meta_is_the_only_hardcoded_version(self) -> None:
		version = addon_meta.ADDON_VERSION
		self.assertRegex(version, r"^\d+\.\d+\.\d+$")
		self.assertEqual(buildVars.addon_info["addon_version"], version)
		self.assertEqual(buildVars.addon_info["addon_name"], addon_meta.ADDON_NAME)
		self.assertEqual(updater.CURRENT_ADDON_VERSION, version)
		for ua in (api.USER_AGENT, earthquakes.USER_AGENT, ghcn_client.USER_AGENT, updater.USER_AGENT):
			self.assertIn(f"/{version}", ua)

	def test_manifest_matches_build_vars_and_publishing_metadata(self) -> None:
		manifest = build_addon.parse_manifest(build_addon.MANIFEST_PATH)
		self.assertEqual(manifest["version"], addon_meta.ADDON_VERSION)
		self.assertEqual(manifest["name"], addon_meta.ADDON_NAME)
		for key in ("addon_url", "addon_sourceURL"):
			self.assertEqual(buildVars.addon_info[key], addon_meta.ADDON_GITHUB_URL)
		self.assertEqual(manifest["url"], addon_meta.ADDON_GITHUB_URL)
		self.assertTrue(manifest["url"].startswith("https://github.com/"))
		self.assertTrue(manifest["url"].endswith(addon_meta.ADDON_GITHUB_REPO))
		# updateChannel = None is the NVDA template value for stable releases.
		self.assertIsNone(buildVars.addon_info["addon_updateChannel"])
		self.assertEqual(manifest.get("updateChannel"), "None")

	def test_profile_backup_defaults_follow_addon_version(self) -> None:
		with tempfile.TemporaryDirectory() as tmpdir:
			store = ConfigStore(storage_dir=tmpdir, use_nvda_conf=False)
			payload = profile_backup.export_profile_to_dict(store)
			self.assertEqual(payload["addonVersion"], addon_meta.ADDON_VERSION)

	def test_gettext_po_headers_are_synced_to_addon_version(self) -> None:
		build_addon.compile_all_translations()
		for lang in ("ar", "en"):
			po_path = os.path.join(build_addon.ADDON_DIR, "locale", lang, "LC_MESSAGES", "nvda.po")
			with open(po_path, "r", encoding="utf-8") as fp:
				header = fp.read(600)
			self.assertIn(f'"Project-Id-Version: globalWeatherModels {addon_meta.ADDON_VERSION}\\n"', header)


class TestPlaceholderPublishingRepo(unittest.TestCase):
	def test_default_repo_is_configured_and_placeholder_reported_unconfigured(self) -> None:
		self.assertEqual(updater.DEFAULT_GITHUB_REPO, "drahmed-lexicon/globalWeatherModels")
		self.assertEqual(updater.DEFAULT_GITHUB_REPO, addon_meta.ADDON_GITHUB_REPO)
		self.assertFalse(addon_meta.is_placeholder_github_repo(updater.DEFAULT_GITHUB_REPO))
		self.assertTrue(addon_meta.is_placeholder_github_repo("https://github.com/OWNER/globalWeatherModels"))
		for repo in ("OWNER/globalWeatherModels", "https://github.com/OWNER/globalWeatherModels"):
			res = updater.check_github_latest_release(repo, updater.CURRENT_ADDON_VERSION)
			self.assertEqual(res.status, "unconfigured", repo)

	def test_invalid_repo_still_reports_error(self) -> None:
		res = updater.check_github_latest_release("not a repo", updater.CURRENT_ADDON_VERSION)
		self.assertEqual(res.status, "error")


class TestUpdaterDigestVerification(unittest.TestCase):
	def _payload(self, payload_bytes: bytes, digest: str = "") -> dict:
		return {
			"tag_name": "v9.9.9",
			"name": "v9.9.9",
			"html_url": "https://github.com/org/gwm/releases/tag/v9.9.9",
			"body": "- notes",
			"assets": [
				{
					"name": "globalWeatherModels-9.9.9.nvda-addon",
					"browser_download_url": "https://github.com/org/gwm/releases/download/v9.9.9/globalWeatherModels-9.9.9.nvda-addon",
					"digest": digest,
				}
			],
		}

	def test_release_payload_exposes_normalized_sha256_digest(self) -> None:
		hex_digest = "ab" * 32
		res = updater.parse_github_release_payload(
			self._payload(b"x", digest="SHA256:" + hex_digest.upper()), current_version="2.0.0"
		)
		self.assertEqual(res.status, "update_available")
		self.assertEqual(res.asset_sha256, hex_digest)
		self.assertEqual(updater.normalize_sha256_digest("sha256:" + hex_digest), hex_digest)
		self.assertEqual(updater.normalize_sha256_digest(hex_digest), hex_digest)
		for bad in ("", "md5:" + hex_digest, "sha256:1234", "sha256:" + "zz" * 32, None):
			self.assertEqual(updater.normalize_sha256_digest(bad), "")

	def test_release_payload_without_digest_reports_empty_sha256(self) -> None:
		res = updater.parse_github_release_payload(self._payload(b"x"), current_version="2.0.0")
		self.assertEqual(res.status, "update_available")
		self.assertEqual(res.asset_sha256, "")

	def test_download_succeeds_with_matching_sha256(self) -> None:
		data = b"PK fake addon payload"
		expected = hashlib.sha256(data).hexdigest()
		with tempfile.TemporaryDirectory() as tmpdir:
			with patch.object(updater.urllib.request, "urlopen", return_value=_FakeHTTPResponse(data)) as mocked:
				path = updater.download_addon_package(
					"https://example.com/globalWeatherModels-9.9.9.nvda-addon",
					dest_dir=tmpdir,
					filename="globalWeatherModels-9.9.9.nvda-addon",
					expected_sha256="sha256:" + expected,
				)
			mocked.assert_called_once()
			self.assertTrue(os.path.isfile(path))
			with open(path, "rb") as fp:
				self.assertEqual(fp.read(), data)
			self.assertEqual(os.listdir(tmpdir), ["globalWeatherModels-9.9.9.nvda-addon"])

	def test_download_rejects_mismatching_sha256_without_writing_file(self) -> None:
		data = b"tampered addon payload"
		wrong = "0" * 64
		with tempfile.TemporaryDirectory() as tmpdir:
			with patch.object(updater.urllib.request, "urlopen", return_value=_FakeHTTPResponse(data)):
				with self.assertRaises(ValueError) as ctx:
					updater.download_addon_package(
						"https://example.com/globalWeatherModels-9.9.9.nvda-addon",
						dest_dir=tmpdir,
						filename="globalWeatherModels-9.9.9.nvda-addon",
						expected_sha256=wrong,
					)
			self.assertIn("SHA-256", str(ctx.exception))
			self.assertEqual(os.listdir(tmpdir), [])

	def test_download_refuses_missing_or_invalid_sha256_before_network_access(self) -> None:
		with tempfile.TemporaryDirectory() as tmpdir:
			with patch.object(updater.urllib.request, "urlopen") as mocked:
				for bad in ("", "not-a-digest", "md5:" + "a" * 32):
					with self.assertRaises(ValueError):
						updater.download_addon_package(
							"https://example.com/globalWeatherModels-9.9.9.nvda-addon",
							dest_dir=tmpdir,
							filename="globalWeatherModels-9.9.9.nvda-addon",
							expected_sha256=bad,
						)
				mocked.assert_not_called()
			self.assertEqual(os.listdir(tmpdir), [])

	def test_installer_rejects_non_addon_files(self) -> None:
		with tempfile.TemporaryDirectory() as tmpdir:
			not_zip = os.path.join(tmpdir, "fake.nvda-addon")
			with open(not_zip, "wb") as fp:
				fp.write(b"this is not a zip archive")
			no_manifest = os.path.join(tmpdir, "no_manifest.nvda-addon")
			with zipfile.ZipFile(no_manifest, "w") as zf:
				zf.writestr("globalPlugins/other.py", "x = 1")
			valid = os.path.join(tmpdir, "valid.nvda-addon")
			with zipfile.ZipFile(valid, "w") as zf:
				zf.writestr("manifest.ini", "name = globalWeatherModels")
				zf.writestr("globalPlugins/globalWeatherModels/__init__.py", "")
			self.assertFalse(updater.is_valid_addon_package(not_zip))
			self.assertFalse(updater.is_valid_addon_package(no_manifest))
			self.assertFalse(updater.is_valid_addon_package(os.path.join(tmpdir, "missing.nvda-addon")))
			self.assertTrue(updater.is_valid_addon_package(valid))
			with patch.object(updater.os, "startfile", create=True) as startfile:
				self.assertFalse(updater.install_nvda_addon_package(not_zip))
				startfile.assert_not_called()


if __name__ == "__main__":
	unittest.main()
