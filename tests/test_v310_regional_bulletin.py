# -*- coding: utf-8 -*-
"""Unit tests for v3.1.0 National & Regional Broadcast Weather Bulletin."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDON_PKG_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if ADDON_PKG_PARENT not in sys.path:
	sys.path.insert(0, ADDON_PKG_PARENT)

from globalWeatherModels import resolve_layer_action  # noqa: E402
from globalWeatherModels.ai_analyst import generate_regional_broadcast_via_gemini  # noqa: E402
from globalWeatherModels.config_store import ConfigStore  # noqa: E402
from globalWeatherModels.regional_bulletin import (  # noqa: E402
	RegionalBulletinClient,
	analyze_regional_synoptics,
	build_local_regional_bulletin,
	format_regional_bulletin_html,
	generate_smart_regional_bulletin,
)
from globalWeatherModels.regional_gazetteer import (  # noqa: E402
	RegionalCity,
	RegionalPreset,
	get_preset_by_id,
	list_all_presets,
	resolve_custom_country_preset,
)
from globalWeatherModels.weather_data import UnitPreferences  # noqa: E402
from globalWeatherModels.weather_hub import build_hub_catalog  # noqa: E402


class _FakeResponse:
	def __init__(self, payload: object) -> None:
		self._raw = json.dumps(payload).encode("utf-8")

	def read(self) -> bytes:
		return self._raw

	def __enter__(self) -> "_FakeResponse":
		return self

	def __exit__(self, *args: object) -> None:
		return None


def _sample_preset() -> RegionalPreset:
	return RegionalPreset(
		id="test_egypt",
		kind="country",
		name_ar="جمهورية مصر العربية",
		name_en="Egypt",
		cities=(
			RegionalCity("الإسكندرية", "Alexandria", 31.2001, 29.9187, "السواحل الشمالية", "Northern Coast"),
			RegionalCity("القاهرة", "Cairo", 30.0444, 31.2357, "القاهرة الكبرى والدلتا", "Greater Cairo & Delta"),
			RegionalCity("أسوان", "Aswan", 24.0889, 32.8998, "صعيد مصر", "Upper Egypt"),
		),
	)


def _mock_open_meteo_multi_urlopen(req, timeout=15):
	url = req.full_url if hasattr(req, "full_url") else str(req)
	if "air-quality-api.open-meteo.com" in url:
		return _FakeResponse(
			[
				{"current": {"dust": 35.0, "pm10": 48.0, "european_aqi": 42}},
				{"current": {"dust": 165.0, "pm10": 190.0, "european_aqi": 95}},
				{"current": {"dust": 85.0, "pm10": 110.0, "european_aqi": 68}},
			]
		)
	return _FakeResponse(
		[
			{
				"current": {
					"temperature_2m": 21.0,
					"relative_humidity_2m": 78,
					"pressure_msl": 1007.5,
					"wind_speed_10m": 32.0,
					"wind_gusts_10m": 58.0,
					"wind_direction_10m": 315,
					"weather_code": 95,
					"visibility": 6000.0,
				},
				"daily": {
					"time": ["2026-03-10", "2026-03-11"],
					"temperature_2m_max": [22.5, 21.0],
					"temperature_2m_min": [14.0, 13.5],
					"precipitation_sum": [14.2, 4.0],
					"weather_code": [95, 61],
					"wind_gusts_10m_max": [62.0, 44.0],
				},
			},
			{
				"current": {
					"temperature_2m": 27.0,
					"relative_humidity_2m": 45,
					"pressure_msl": 1012.0,
					"wind_speed_10m": 22.0,
					"wind_gusts_10m": 38.0,
					"wind_direction_10m": 290,
					"weather_code": 2,
					"visibility": 4500.0,
				},
				"daily": {
					"time": ["2026-03-10", "2026-03-11"],
					"temperature_2m_max": [28.0, 26.5],
					"temperature_2m_min": [16.0, 15.0],
					"precipitation_sum": [0.5, 0.0],
					"weather_code": [2, 1],
					"wind_gusts_10m_max": [40.0, 32.0],
				},
			},
			{
				"current": {
					"temperature_2m": 34.0,
					"relative_humidity_2m": 18,
					"pressure_msl": 1018.2,
					"wind_speed_10m": 14.0,
					"wind_gusts_10m": 24.0,
					"wind_direction_10m": 10,
					"weather_code": 0,
					"visibility": 15000.0,
				},
				"daily": {
					"time": ["2026-03-10", "2026-03-11"],
					"temperature_2m_max": [36.0, 35.0],
					"temperature_2m_min": [19.0, 18.5],
					"precipitation_sum": [0.0, 0.0],
					"weather_code": [0, 0],
					"wind_gusts_10m_max": [26.0, 22.0],
				},
			},
		]
	)


class TestRegionalGazetteer(unittest.TestCase):
	def test_curated_presets_structure_and_egypt_coverage(self) -> None:
		presets = list_all_presets()
		self.assertGreaterEqual(len(presets), 20)
		countries = [p for p in presets if p.kind == "country"]
		regions = [p for p in presets if p.kind == "region"]
		self.assertGreaterEqual(len(countries), 13)
		self.assertGreaterEqual(len(regions), 7)

		egypt = get_preset_by_id("egypt")
		self.assertIsNotNone(egypt)
		assert egypt is not None
		self.assertEqual(len(egypt.cities), 13)
		subregions = {c.subregion_ar for c in egypt.cities}
		self.assertGreaterEqual(len(subregions), 5)

		for preset in presets:
			self.assertGreaterEqual(len(preset.cities), 4)
			for city in preset.cities:
				self.assertTrue(-90.0 <= city.latitude <= 90.0)
				self.assertTrue(-180.0 <= city.longitude <= 180.0)

	def test_resolve_custom_country_deduplicates_nearby_cities(self) -> None:
		mock_geo = {
			"results": [
				{
					"name": "Ankara",
					"country": "Turkey",
					"country_code": "TR",
					"latitude": 39.9334,
					"longitude": 32.8597,
					"feature_code": "PPLC",
					"admin1": "Ankara",
					"population": 5500000,
				},
				{
					"name": "Ankara Suburb",
					"country": "Turkey",
					"country_code": "TR",
					"latitude": 39.95,
					"longitude": 32.88,
					"feature_code": "PPL",
					"admin1": "Ankara",
					"population": 200000,
				},
				{
					"name": "Istanbul",
					"country": "Turkey",
					"country_code": "TR",
					"latitude": 41.0082,
					"longitude": 28.9784,
					"feature_code": "PPLA",
					"admin1": "Istanbul",
					"population": 15000000,
				},
				{
					"name": "Izmir",
					"country": "Turkey",
					"country_code": "TR",
					"latitude": 38.4237,
					"longitude": 27.1428,
					"feature_code": "PPLA",
					"admin1": "Izmir",
					"population": 4300000,
				},
			]
		}
		preset = resolve_custom_country_preset(
			"Turkey",
			language="en",
			urlopen_fn=lambda req, timeout=12: _FakeResponse(mock_geo),
		)
		self.assertIsNotNone(preset)
		assert preset is not None
		names = [c.name_en for c in preset.cities]
		self.assertIn("Ankara", names)
		self.assertIn("Istanbul", names)
		self.assertIn("Izmir", names)
		self.assertNotIn("Ankara Suburb", names)


class TestRegionalBulletinEngine(unittest.TestCase):
	def test_multi_coordinate_fetch_synoptics_and_cache(self) -> None:
		calls = {"count": 0}

		def _counting_urlopen(req, timeout=15):
			calls["count"] += 1
			return _mock_open_meteo_multi_urlopen(req, timeout=timeout)

		client = RegionalBulletinClient(urlopen_fn=_counting_urlopen, cache_ttl_seconds=900.0)
		preset = _sample_preset()

		analysis = client.fetch_regional_analysis(
			preset=preset,
			model_id="ecmwf_ifs025",
			period="today_tomorrow",
			lang_preference="ar",
		)
		self.assertEqual(calls["count"], 2)  # 1 forecast + 1 air quality
		self.assertEqual(len(analysis.cities), 3)
		self.assertIsNotNone(analysis.lowest_pressure_city)
		self.assertEqual(analysis.lowest_pressure_city.city.name_en, "Alexandria")
		self.assertEqual(analysis.highest_pressure_city.city.name_en, "Aswan")
		self.assertEqual(analysis.hottest_city.city.name_en, "Aswan")
		self.assertEqual(analysis.coolest_city.city.name_en, "Alexandria")
		self.assertIn("الإسكندرية", analysis.thunder_warning_cities)
		self.assertIn("الإسكندرية", analysis.rain_warning_cities)
		self.assertIn("الإسكندرية", analysis.wind_warning_cities)
		self.assertIn("القاهرة", analysis.dust_warning_cities)

		# Second call hits 15-min memory cache
		analysis2 = client.fetch_regional_analysis(
			preset=preset,
			model_id="ecmwf_ifs025",
			period="today_tomorrow",
			lang_preference="ar",
		)
		self.assertEqual(calls["count"], 2)
		self.assertEqual(analysis.cities, analysis2.cities)

	def test_local_fallback_ai_mock_and_html_table(self) -> None:
		client = RegionalBulletinClient(urlopen_fn=_mock_open_meteo_multi_urlopen)
		analysis = client.fetch_regional_analysis(
			preset=_sample_preset(),
			model_id="best_match",
			period="today_tomorrow",
			lang_preference="ar",
		)
		units = UnitPreferences()

		# Local fallback when AI disabled
		local_txt, used_ai = generate_smart_regional_bulletin(
			analysis=analysis,
			units=units,
			lang_preference="ar",
			ai_enabled=False,
		)
		self.assertFalse(used_ai)
		self.assertIn("الإسكندرية", local_txt)
		self.assertIn("القاهرة", local_txt)
		self.assertIn("أسوان", local_txt)

		# AI path via mocked Gemini Interactions API
		ai_txt, used_ai2 = generate_smart_regional_bulletin(
			analysis=analysis,
			units=units,
			lang_preference="ar",
			ai_enabled=True,
			api_key="test-key",
			ai_generator_fn=lambda **kw: generate_regional_broadcast_via_gemini(
				urlopen_fn=lambda req, timeout=60: _FakeResponse(
					{"output_text": "**نشرة جوية**: تسجل الإسكندرية 22.5 درجة وأسوان 36 درجة."}
				),
				**kw,
			),
		)
		self.assertTrue(used_ai2)
		self.assertNotIn("**", ai_txt)
		self.assertIn("الإسكندرية", ai_txt)

		# Fallback when AI raises
		fb_txt, used_ai3 = generate_smart_regional_bulletin(
			analysis=analysis,
			units=units,
			lang_preference="ar",
			ai_enabled=True,
			api_key="test-key",
			ai_generator_fn=lambda **kw: (_ for _ in ()).throw(RuntimeError("network down")),
		)
		self.assertFalse(used_ai3)
		self.assertIn("القاهرة", fb_txt)

		# Accessible HTML table
		html_doc = format_regional_bulletin_html(
			analysis=analysis,
			bulletin_text=local_txt,
			units=units,
			lang_preference="ar",
			used_ai=False,
		)
		self.assertIn('dir="rtl"', html_doc)
		self.assertIn("<h1>", html_doc)
		self.assertIn("<table", html_doc)
		self.assertIn("الإسكندرية", html_doc)
		self.assertIn("أسوان", html_doc)


class TestRegionalWiringAndPersistence(unittest.TestCase):
	def test_shift_n_shortcut_and_plain_n_preserved(self) -> None:
		g_shift_n = SimpleNamespace(identifiers=("kb(desktop):shift+n",), vkCode=0x4E)
		g_shift_ar = SimpleNamespace(identifiers=("kb(desktop):shift+ى",), vkCode=0x4E)
		g_shift_alef = SimpleNamespace(identifiers=("kb(desktop):shift+آ",), vkCode=0x4E)
		g_plain_n = SimpleNamespace(identifiers=("kb(desktop):n",), vkCode=0x4E)

		self.assertEqual(resolve_layer_action(g_shift_n), "regional_bulletin")
		self.assertEqual(resolve_layer_action(g_shift_ar), "regional_bulletin")
		self.assertEqual(resolve_layer_action(g_shift_alef), "regional_bulletin")
		self.assertEqual(resolve_layer_action(g_plain_n), "ensemble_forecast")

	def test_hub_catalog_and_config_store_persistence(self) -> None:
		catalog = build_hub_catalog()
		by_id = {item.action_id: item for item in catalog}
		self.assertIn("regional_bulletin", by_id)
		self.assertEqual(by_id["regional_bulletin"].shortcut, "Shift+N")

		with tempfile.TemporaryDirectory() as td:
			store = ConfigStore(storage_dir=td)
			self.assertEqual(store.last_regional_preset_id, "egypt")
			self.assertEqual(store.last_regional_period, "today_tomorrow")
			store.last_regional_preset_id = "middle_east"
			store.last_regional_period = "tomorrow"
			self.assertEqual(store.last_regional_preset_id, "middle_east")
			self.assertEqual(store.last_regional_period, "tomorrow")

	def test_http_400_minimal_fallback_and_end_to_end_plugin_store_wiring(self) -> None:
		import urllib.error
		import globalWeatherModels as gwm

		calls: list[str] = []

		def _urlopen_400_then_ok(req, timeout=18):
			url = req.full_url if hasattr(req, "full_url") else str(req)
			calls.append(url)
			if "air-quality-api.open-meteo.com" in url:
				raise urllib.error.URLError("aq unavailable")
			if "visibility" in url:
				raise urllib.error.HTTPError(url, 400, "Bad Request", hdrs=None, fp=None)  # type: ignore[arg-type]
			return _FakeResponse(
				{
					"current": {
						"temperature_2m": 25.0,
						"relative_humidity_2m": 50,
						"pressure_msl": 1015.0,
						"wind_speed_10m": 12.0,
						"wind_gusts_10m": 20.0,
						"wind_direction_10m": 300,
						"weather_code": 1,
					},
					"daily": {
						"time": ["2026-03-10", "2026-03-11"],
						"temperature_2m_max": [26.0, 27.0],
						"temperature_2m_min": [15.0, 16.0],
						"precipitation_sum": [0.0, 0.0],
						"weather_code": [1, 0],
					},
				}
			)

		single_preset = RegionalPreset(
			id="single_city",
			kind="country",
			name_ar="مصر",
			name_en="Egypt",
			cities=(RegionalCity("القاهرة", "Cairo", 30.0444, 31.2357, "الدلتا", "Delta"),),
		)
		client = RegionalBulletinClient(urlopen_fn=_urlopen_400_then_ok)
		analysis = client.fetch_regional_analysis(single_preset, model_id="ecmwf_ifs025", lang_preference="ar")
		self.assertEqual(len(analysis.cities), 1)
		self.assertEqual(analysis.cities[0].temp_c, 25.0)
		self.assertTrue(any("visibility" in u for u in calls))
		self.assertTrue(any("visibility" not in u and "forecast" in u for u in calls))

		# Verify _fetch_and_present_regional_bulletin reads store.gemini_api_key (not nonexistent get_gemini_api_key)
		with tempfile.TemporaryDirectory() as td:
			store = ConfigStore(storage_dir=td)
			store.ai_analyst_enabled = False
			store.report_language = "ar"
			spoken: list[str] = []
			html_shown: list[tuple[str, str, bool]] = []
			fake_ui = SimpleNamespace(
				message=lambda m: spoken.append(str(m)),
				browseableMessage=lambda doc, title="", isHtml=False: html_shown.append((doc, title, isHtml)),
			)
			plugin = object.__new__(gwm._ActiveGlobalPlugin)
			plugin.store = store
			plugin.regional_bulletin_client = RegionalBulletinClient(urlopen_fn=_mock_open_meteo_multi_urlopen)
			plugin._last_report_text = ""
			plugin._run_async = lambda fn, announce_fetching=None: fn()
			old_ui = gwm.ui
			gwm.ui = fake_ui
			try:
				plugin._fetch_and_present_regional_bulletin("egypt", "", "today_tomorrow", "view")
			finally:
				gwm.ui = old_ui
			self.assertEqual(len(html_shown), 1, f"Unexpected messages: {spoken}")
			self.assertTrue(html_shown[0][2])
			self.assertIn("جمهورية مصر العربية", html_shown[0][1])
			self.assertEqual(spoken, [])


if __name__ == "__main__":
	unittest.main()
