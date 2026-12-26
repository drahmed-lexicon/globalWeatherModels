# -*- coding: utf-8 -*-
"""Unit tests for v2.4.1 Windows Location bug fix (WinRT Geolocator + GeoCoordinateWatcher + clear error codes)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
ADDON_PKG_PARENT = ROOT_DIR / "addon" / "globalPlugins"
if str(ADDON_PKG_PARENT) not in sys.path:
	sys.path.insert(0, str(ADDON_PKG_PARENT))

from globalWeatherModels.auto_location import (
	DEFAULT_WINDOWS_TIMEOUT_SECONDS,
	WINDOWS_LOCATION_SETTINGS_URI,
	detect_current_location,
	detect_windows_location_with_reason,
	format_detected_location_announcement,
	open_windows_location_settings,
)


class _FakeHttpResponse:
	def __init__(self, payload_obj) -> None:
		self._raw = json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")

	def read(self) -> bytes:
		return self._raw

	def __enter__(self):
		return self

	def __exit__(self, exc_type, exc, tb) -> bool:
		return False


def _make_urlopen(handler):
	def _fake_urlopen(req, timeout=10.0):
		url = req.full_url if hasattr(req, "full_url") else str(req)
		return _FakeHttpResponse(handler(url))

	return _fake_urlopen


class TestV241AutoLocationFix(unittest.TestCase):
	"""Covers WinRT STA invocation, GeoWatcher fallback, reason codes, and settings URI."""

	def test_winrt_success_invokes_sta_powershell_with_15s_timeout(self) -> None:
		captured = {}

		def fake_run(cmd, **kwargs):
			captured["cmd"] = cmd
			captured["timeout"] = kwargs.get("timeout")
			return SimpleNamespace(
				returncode=0,
				stdout='{"ok": true, "latitude": 30.05, "longitude": 31.24, "accuracy_m": 18.4, "provider": "winrt"}\n',
				stderr="",
			)

		self.assertGreaterEqual(DEFAULT_WINDOWS_TIMEOUT_SECONDS, 15.0)
		res, reason = detect_windows_location_with_reason(run_fn=fake_run)
		self.assertEqual(reason, "")
		self.assertIsNotNone(res)
		self.assertEqual(res["provider"], "winrt")
		self.assertAlmostEqual(res["latitude"], 30.05)
		self.assertAlmostEqual(res["accuracy_m"], 18.4)
		self.assertIn("-STA", captured["cmd"])
		self.assertIn("-ExecutionPolicy", captured["cmd"])
		self.assertIn("Bypass", captured["cmd"])
		self.assertEqual(captured["timeout"], 15.0)

	def test_geowatcher_fallback_json_is_accepted(self) -> None:
		def fake_run(cmd, **kwargs):
			return SimpleNamespace(
				returncode=0,
				stdout='{"ok": true, "latitude": 24.71, "longitude": 46.68, "accuracy_m": 42.0, "provider": "geowatcher"}\n',
				stderr="",
			)

		res, reason = detect_windows_location_with_reason(run_fn=fake_run)
		self.assertEqual(reason, "")
		self.assertIsNotNone(res)
		self.assertEqual(res["provider"], "geowatcher")

	def test_access_denied_falls_back_to_ip_with_clear_message(self) -> None:
		def fake_run(cmd, **kwargs):
			return SimpleNamespace(
				returncode=2,
				stdout='{"ok": false, "error_code": "ACCESS_DENIED"}\n',
				stderr="",
			)

		def fake_http(url: str):
			if "ipwho.is" in url:
				return {
					"success": True,
					"latitude": 30.0444,
					"longitude": 31.2357,
					"city": "Cairo",
					"region": "Cairo",
					"country": "Egypt",
					"timezone": {"id": "Africa/Cairo"},
				}
			return {"city": "القاهرة", "countryName": "مصر"}

		loc = detect_current_location(
			lang_preference="ar",
			run_fn=fake_run,
			urlopen_fn=_make_urlopen(fake_http),
		)
		self.assertEqual(loc.source, "ip_fallback")
		self.assertEqual(loc.fallback_reason, "ACCESS_DENIED")
		msg_ar = format_detected_location_announcement(loc, "ar")
		self.assertIn("معطّلة في إعدادات ويندوز", msg_ar)
		self.assertIn("IP", msg_ar)
		msg_en = format_detected_location_announcement(loc, "en")
		self.assertIn("disabled in Windows settings", msg_en)

	def test_disabled_and_timeout_reason_codes(self) -> None:
		def fake_disabled(cmd, **kwargs):
			return SimpleNamespace(
				returncode=2,
				stdout='{"ok": false, "error_code": "DISABLED"}\n',
				stderr="",
			)

		res, reason = detect_windows_location_with_reason(run_fn=fake_disabled)
		self.assertIsNone(res)
		self.assertEqual(reason, "DISABLED")

		def fake_timeout(cmd, **kwargs):
			raise subprocess.TimeoutExpired(cmd=cmd, timeout=15.0)

		res_t, reason_t = detect_windows_location_with_reason(run_fn=fake_timeout)
		self.assertIsNone(res_t)
		self.assertEqual(reason_t, "TIMEOUT")

	def test_service_disabled_code_and_clear_announcement(self) -> None:
		def fake_svc_disabled(cmd, **kwargs):
			return SimpleNamespace(
				returncode=2,
				stdout='{"ok": false, "error_code": "SERVICE_DISABLED"}\n',
				stderr="",
			)

		def fake_http(url: str):
			if "ipwho.is" in url:
				return {
					"success": True,
					"latitude": 30.0444,
					"longitude": 31.2357,
					"city": "Cairo",
					"region": "Cairo",
					"country": "Egypt",
					"timezone": {"id": "Africa/Cairo"},
				}
			return {"city": "القاهرة", "countryName": "مصر"}

		loc = detect_current_location(
			lang_preference="ar",
			run_fn=fake_svc_disabled,
			urlopen_fn=_make_urlopen(fake_http),
		)
		self.assertEqual(loc.fallback_reason, "SERVICE_DISABLED")
		msg_ar = format_detected_location_announcement(loc, "ar")
		self.assertIn("lfsvc", msg_ar)
		self.assertIn("services.msc", msg_ar)
		msg_en = format_detected_location_announcement(loc, "en")
		self.assertIn("Geolocation Service (lfsvc)", msg_en)

	def test_open_windows_location_settings_uri(self) -> None:
		self.assertEqual(WINDOWS_LOCATION_SETTINGS_URI, "ms-settings:privacy-location")
		with patch("globalWeatherModels.auto_location.os.startfile", create=True) as mock_start:
			ok = open_windows_location_settings()
			self.assertTrue(ok)
			mock_start.assert_called_once_with("ms-settings:privacy-location")


if __name__ == "__main__":
	unittest.main()
