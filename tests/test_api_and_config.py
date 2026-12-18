# -*- coding: utf-8 -*-
"""Unit tests for Open-Meteo API client, caching, network error handling, ConfigStore, and GlobalPlugin wiring."""

from __future__ import annotations

import io
import json
import os
import socket
import sys
import tempfile
import types
import unittest
import urllib.error
import urllib.parse

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if PLUGIN_PARENT not in sys.path:
	sys.path.insert(0, PLUGIN_PARENT)

from globalWeatherModels.api import (  # noqa: E402
	OpenMeteoClient,
	TTLCache,
	WeatherApiError,
)
from globalWeatherModels.config_store import ConfigStore  # noqa: E402


class _FakeHttpResponse:
	def __init__(self, payload: object) -> None:
		if isinstance(payload, bytes):
			self._bytes = payload
		else:
			self._bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

	def read(self) -> bytes:
		return self._bytes

	def __enter__(self) -> "_FakeHttpResponse":
		return self

	def __exit__(self, exc_type, exc_val, exc_tb) -> None:
		return None


def _sample_open_meteo_payload(temp: float = 21.4, include_current_uv: bool = True) -> dict:
	current = {
		"time": "2026-12-09T12:00",
		"temperature_2m": temp,
		"relative_humidity_2m": 55,
		"apparent_temperature": temp - 0.8,
		"precipitation": 0.4,
		"rain": 0.4,
		"snowfall": 0.0,
		"weather_code": 61,
		"cloud_cover": 70,
		"pressure_msl": 1015.3,
		"wind_speed_10m": 16.2,
		"wind_direction_10m": 270,
		"wind_gusts_10m": 25.0,
		"dew_point_2m": 12.0,
		"visibility": 9000.0 if include_current_uv else None,
		"uv_index": 3.2 if include_current_uv else None,
	}
	return {
		"latitude": 30.0444,
		"longitude": 31.2357,
		"elevation": 23.0,
		"timezone": "Africa/Cairo",
		"current": current,
		"hourly": {
			"time": ["2026-12-09T12:00", "2026-12-09T13:00"],
			"temperature_2m": [temp, temp + 1.0],
			"relative_humidity_2m": [55, 50],
			"dew_point_2m": [12.0, 11.5],
			"apparent_temperature": [temp - 0.8, temp + 0.2],
			"precipitation_probability": [40, 20],
			"precipitation": [0.4, 0.0],
			"rain": [0.4, 0.0],
			"snowfall": [0.0, 0.0],
			"weather_code": [61, 2],
			"pressure_msl": [1015.3, 1014.9],
			"cloud_cover": [70, 45],
			"visibility": [9500.0, 10000.0],
			"wind_speed_10m": [16.2, 18.0],
			"wind_direction_10m": [270, 280],
			"wind_gusts_10m": [25.0, 27.0],
			"uv_index": [3.8, 4.1],
		},
		"daily": {
			"time": [f"2026-12-{9 + i:02d}" for i in range(7)],
			"weather_code": [61, 2, 0, 0, 1, 3, 80],
			"temperature_2m_max": [22.0, 23.0, 24.0, 24.5, 23.5, 21.0, 20.0],
			"temperature_2m_min": [13.0, 12.5, 13.0, 14.0, 13.5, 12.0, 11.5],
			"apparent_temperature_max": [21.5, 22.5, 23.5, 24.0, 23.0, 20.5, 19.5],
			"apparent_temperature_min": [12.0, 11.5, 12.0, 13.0, 12.5, 11.0, 10.5],
			"sunrise": [f"2026-12-{9 + i:02d}T06:39" for i in range(7)],
			"sunset": [f"2026-12-{9 + i:02d}T16:56" for i in range(7)],
			"uv_index_max": [4.5, 5.0, 5.2, 5.1, 4.8, 4.0, 3.5],
			"precipitation_sum": [1.2, 0.0, 0.0, 0.0, 0.0, 0.2, 3.4],
			"precipitation_probability_max": [65, 10, 0, 0, 5, 20, 75],
			"wind_speed_10m_max": [22.0, 18.0, 15.0, 14.0, 19.0, 24.0, 28.0],
			"wind_gusts_10m_max": [34.0, 27.0, 22.0, 21.0, 29.0, 36.0, 42.0],
			"wind_direction_10m_dominant": [270, 290, 315, 0, 45, 270, 250],
		},
	}


class TestApiAndCaching(unittest.TestCase):
	def test_geocoding_search_arabic_and_empty(self) -> None:
		captured_urls: list[str] = []

		def fake_urlopen(req, timeout=15):
			captured_urls.append(req.full_url)
			return _FakeHttpResponse(
				{
					"results": [
						{
							"id": 360630,
							"name": "القاهرة",
							"latitude": 30.06263,
							"longitude": 31.24967,
							"elevation": 23.0,
							"country_code": "EG",
							"country": "مصر",
							"admin1": "محافظة القاهرة",
							"timezone": "Africa/Cairo",
						}
					]
				}
			)

		client = OpenMeteoClient(urlopen_fn=fake_urlopen)
		self.assertEqual(client.search_locations("   "), [])
		results = client.search_locations("القاهرة", language="ar", count=5)
		self.assertEqual(len(results), 1)
		self.assertEqual(results[0].name, "القاهرة")
		self.assertEqual(results[0].country, "مصر")
		self.assertAlmostEqual(results[0].latitude, 30.06263, places=4)
		self.assertIn("language=ar", captured_urls[0])

	def test_forecast_parsing_hourly_fallback_and_cache_ttl(self) -> None:
		now = [1000.0]
		calls: list[str] = []

		def fake_urlopen(req, timeout=15):
			calls.append(req.full_url)
			return _FakeHttpResponse(_sample_open_meteo_payload(temp=19.5, include_current_uv=False))

		cache = TTLCache(ttl_seconds=600, clock=lambda: now[0])
		client = OpenMeteoClient(cache=cache, urlopen_fn=fake_urlopen)

		rep1 = client.fetch_forecast(30.0444, 31.2357, "Cairo", model_id="ecmwf_ifs025")
		self.assertEqual(len(calls), 1)
		self.assertIn("models=ecmwf_ifs025", calls[0])
		self.assertAlmostEqual(rep1.current.temperature_c, 19.5)
		# Fallback from hourly when current visibility/uv_index are null for an NWP model
		self.assertAlmostEqual(rep1.current.uv_index, 3.8)
		self.assertAlmostEqual(rep1.current.visibility_m, 9500.0)
		self.assertEqual(len(rep1.daily), 7)

		# Second call within 10 minutes hits cache (no extra HTTP call)
		now[0] += 300.0
		rep2 = client.fetch_forecast(30.0444, 31.2357, "القاهرة", model_id="ecmwf_ifs025")
		self.assertEqual(len(calls), 1)
		self.assertEqual(rep2.location_name, "القاهرة")

		# Force refresh bypasses cache
		client.fetch_forecast(30.0444, 31.2357, "القاهرة", model_id="ecmwf_ifs025", force_refresh=True)
		self.assertEqual(len(calls), 2)

		# After 600s TTL expires, fetches fresh data automatically
		now[0] += 601.0
		client.fetch_forecast(30.0444, 31.2357, "القاهرة", model_id="ecmwf_ifs025")
		self.assertEqual(len(calls), 3)

	def test_network_offline_timeout_http_and_malformed_json_errors(self) -> None:
		# 1. Offline / DNS failure
		client_offline = OpenMeteoClient(
			urlopen_fn=lambda req, timeout=15: (_ for _ in ()).throw(
				urllib.error.URLError("getaddrinfo failed")
			)
		)
		with self.assertRaises(WeatherApiError) as ctx_net:
			client_offline.fetch_forecast(24.7, 46.6, "Riyadh")
		self.assertEqual(ctx_net.exception.kind, "network")

		# 2. Socket timeout
		client_timeout = OpenMeteoClient(
			urlopen_fn=lambda req, timeout=15: (_ for _ in ()).throw(socket.timeout("timed out"))
		)
		with self.assertRaises(WeatherApiError) as ctx_to:
			client_timeout.search_locations("London")
		self.assertEqual(ctx_to.exception.kind, "timeout")

		# 3. HTTP 400 error with JSON reason
		err_body = io.BytesIO(b'{"error": true, "reason": "Invalid model parameter"}')
		http_err = urllib.error.HTTPError("https://api.open-meteo.com", 400, "Bad Request", {}, err_body)
		try:
			client_http = OpenMeteoClient(urlopen_fn=lambda req, timeout=15: (_ for _ in ()).throw(http_err))
			with self.assertRaises(WeatherApiError) as ctx_http:
				client_http.fetch_forecast(24.7, 46.6, "Riyadh", model_id="gfs_global")
			self.assertEqual(ctx_http.exception.kind, "http")
			self.assertEqual(ctx_http.exception.status_code, 400)
			self.assertIn("Invalid model parameter", str(ctx_http.exception))
		finally:
			http_err.close()

		# 4. Malformed JSON
		client_bad_json = OpenMeteoClient(
			urlopen_fn=lambda req, timeout=15: _FakeHttpResponse(b"{not-valid-json")
		)
		with self.assertRaises(WeatherApiError) as ctx_parse:
			client_bad_json.fetch_forecast(24.7, 46.6, "Riyadh")
		self.assertEqual(ctx_parse.exception.kind, "parse")

	def test_parallel_multiple_models_with_partial_failure_resilience(self) -> None:
		temps_by_model = {
			"ecmwf_ifs025": 20.0,
			"gfs_global": 23.0,
		}

		def fake_urlopen(req, timeout=15):
			parsed = urllib.parse.urlparse(req.full_url)
			qs = urllib.parse.parse_qs(parsed.query)
			model = qs.get("models", ["best_match"])[0]
			if model == "icon_global":
				raise urllib.error.URLError("Temporary upstream timeout")
			return _FakeHttpResponse(_sample_open_meteo_payload(temp=temps_by_model[model]))

		client = OpenMeteoClient(urlopen_fn=fake_urlopen)
		reports, errors = client.fetch_multiple_models(
			latitude=30.0444,
			longitude=31.2357,
			location_name="Cairo",
			model_ids=["ecmwf_ifs025", "gfs_global", "icon_global"],
		)
		self.assertEqual([r.model_id for r in reports], ["ecmwf_ifs025", "gfs_global"])
		self.assertIn("icon_global", errors)


class TestConfigStoreAndPluginWiring(unittest.TestCase):
	def test_config_store_locations_persistence_and_cycling(self) -> None:
		with tempfile.TemporaryDirectory() as tmpdir:
			store = ConfigStore(storage_dir=tmpdir, use_nvda_conf=False)
			loc1 = store.add_location("الرياض", 24.7136, 46.6753, country="السعودية", admin1="الرياض")
			loc2 = store.add_location("الربع الخالي - نقطة 1", 20.5000, 51.0000)
			self.assertTrue(loc1.is_default)
			self.assertEqual(store.get_active_location().id, loc2.id)

			# Cycle locations forward & backward
			cycled = store.cycle_location(1)
			self.assertEqual(cycled.id, loc1.id)
			cycled_back = store.cycle_location(-1)
			self.assertEqual(cycled_back.id, loc2.id)

			# Reload from disk and verify UTF-8 Arabic persistence
			reloaded = ConfigStore(storage_dir=tmpdir, use_nvda_conf=False)
			saved = reloaded.list_locations()
			self.assertEqual(len(saved), 2)
			self.assertEqual(saved[0].name, "الرياض")

			# Cycle models
			initial_model = reloaded.active_model
			next_model = reloaded.cycle_model(1)
			self.assertNotEqual(initial_model, next_model)

			# Validation on comparison models (<2 raises ValueError)
			with self.assertRaises(ValueError):
				reloaded.comparison_models = ["ecmwf_ifs025"]

	def test_global_plugin_gestures_with_mocked_nvda_environment(self) -> None:
		# Install lightweight NVDA module stubs to verify GlobalPlugin entrypoint & input gestures
		stubs = {}
		addon_handler = types.ModuleType("addonHandler")
		addon_handler.initTranslation = lambda: None
		stubs["addonHandler"] = addon_handler

		api_mod = types.ModuleType("api")
		api_mod.copyToClip = lambda text: True
		stubs["api"] = api_mod

		gph = types.ModuleType("globalPluginHandler")

		class BaseGlobalPlugin:
			def terminate(self):
				pass

		gph.GlobalPlugin = BaseGlobalPlugin
		stubs["globalPluginHandler"] = gph

		gv = types.ModuleType("globalVars")
		gv.appArgs = types.SimpleNamespace(secure=False, configPath=tempfile.gettempdir())
		stubs["globalVars"] = gv

		wx_mod = types.ModuleType("wx")
		wx_mod.ID_ANY = -1
		wx_mod.EVT_MENU = object()
		wx_mod.CallAfter = lambda fn, *a, **kw: None
		wx_mod.Dialog = object
		wx_mod.Choice = object
		wx_mod.CheckListBox = object
		stubs["wx"] = wx_mod

		gui_mod = types.ModuleType("gui")
		settings_dialogs = types.ModuleType("gui.settingsDialogs")

		class FakeSettingsPanel:
			pass

		class FakeNVDASettingsDialog:
			categoryClasses = []

		settings_dialogs.SettingsPanel = FakeSettingsPanel
		settings_dialogs.NVDASettingsDialog = FakeNVDASettingsDialog
		gui_helper = types.ModuleType("gui.guiHelper")
		gui_mod.settingsDialogs = settings_dialogs
		gui_mod.guiHelper = gui_helper
		gui_mod.mainFrame = types.SimpleNamespace(
			sysTrayIcon=types.SimpleNamespace(
				toolsMenu=types.SimpleNamespace(Append=lambda *a, **k: object(), Remove=lambda *a: None),
				Bind=lambda *a, **k: None,
			)
		)
		stubs["gui"] = gui_mod
		stubs["gui.settingsDialogs"] = settings_dialogs
		stubs["gui.guiHelper"] = gui_helper

		sh = types.ModuleType("scriptHandler")
		sh.getLastScriptRepeatCount = lambda: 0

		def script_decorator(description="", gesture=None, **kwargs):
			def _wrap(fn):
				fn._gesture = gesture
				fn._description = description
				return fn
			return _wrap

		sh.script = script_decorator
		stubs["scriptHandler"] = sh

		tones_mod = types.ModuleType("tones")
		tones_mod.beep = lambda f, d: None
		stubs["tones"] = tones_mod

		ui_mod = types.ModuleType("ui")
		spoken_messages: list[str] = []
		ui_mod.message = lambda msg: spoken_messages.append(msg)
		ui_mod.browseableMessage = lambda msg, title="", isHtml=False: None
		stubs["ui"] = ui_mod

		saved_modules = {k: sys.modules.get(k) for k in stubs}
		try:
			sys.modules.update(stubs)
			sys.modules.pop("globalWeatherModels", None)
			sys.modules.pop("globalWeatherModels.dialogs", None)
			import importlib
			gwm = importlib.import_module("globalWeatherModels")
			plugin = gwm.GlobalPlugin()
			# Verify NVDA+W entry shortcut and that compound 3/4-key gestures are removed by default
			self.assertEqual(
				getattr(plugin.script_activateCommandLayer, "_gesture", None),
				"kb:NVDA+w",
			)
			assignable_scripts = (
				"script_speakCurrentWeather",
				"script_showWeatherBulletin",
				"script_narrateWeatherBulletin",
				"script_narrateCurrentWeather",
				"script_toggleNarratorPause",
				"script_saveLastNarrationMp3",
				"script_showWeeklyOutlook",
				"script_showAirQuality",
				"script_showMarineWeather",
				"script_checkSevereAlerts",
				"script_openSonificationDialog",
				"script_showDetailedReport",
				"script_openLocationsDialog",
				"script_cycleWeatherModel",
				"script_compareModels",
				"script_previousLocation",
				"script_nextLocation",
				"script_forceRefresh",
				"script_toggleWeatherSounds",
				"script_stopWeatherSound",
				"script_announceLayerHelp",
				"script_copyLastReport",
			)
			for method_name in assignable_scripts:
				method = getattr(plugin, method_name)
				self.assertIsNone(getattr(method, "_gesture", None))
				self.assertTrue(bool(getattr(method, "_description", "")))

			plugin.script_cycleWeatherModel(None)
			self.assertTrue(len(spoken_messages) >= 1)
			plugin.terminate()
		finally:
			for k, orig in saved_modules.items():
				if orig is None:
					sys.modules.pop(k, None)
				else:
					sys.modules[k] = orig


if __name__ == "__main__":
	unittest.main()
