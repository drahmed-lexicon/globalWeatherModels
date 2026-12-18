# -*- coding: utf-8 -*-
"""Comprehensive tests for v2.1.0 Earthquake Monitor (USGS + EMSC, Deduplication, Geometry, Alerts, Shortcuts, AI Q&A & Audio)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
import io
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDON_PKG_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if ROOT_DIR not in sys.path:
	sys.path.insert(0, ROOT_DIR)
if ADDON_PKG_PARENT not in sys.path:
	sys.path.insert(0, ADDON_PKG_PARENT)

from globalWeatherModels import resolve_layer_action  # noqa: E402
from globalWeatherModels.ai_analyst import (  # noqa: E402
	build_grounding_context,
	resolve_earthquake_context_for_question,
)
from globalWeatherModels.alert_monitor import (  # noqa: E402
	AlertDeduplicator,
	SevereWeatherAlertMonitor,
	evaluate_earthquake_alerts,
	select_alert_sound_category,
)
from globalWeatherModels.api import OpenMeteoClient  # noqa: E402
from globalWeatherModels.config_store import ConfigStore  # noqa: E402
from globalWeatherModels.earthquakes import (  # noqa: E402
	EarthquakeApiError,
	EarthquakeClient,
	EarthquakeEvent,
	bearing_to_compass_pair,
	deduplicate_earthquakes,
	detect_earthquake_query_intent,
	format_earthquake_html,
	format_earthquake_spoken_summary,
	format_earthquake_text,
	haversine_km,
	initial_bearing_deg,
	parse_emsc_geojson,
	parse_usgs_geojson,
)
from globalWeatherModels.sound_manager import SOUNDS_DIR, WeatherSoundManager  # noqa: E402
from globalWeatherModels.weather_data import (  # noqa: E402
	CurrentWeather,
	ForecastReport,
	UnitPreferences,
)
from globalWeatherModels.weather_hub import (  # noqa: E402
	build_hub_catalog,
	filter_hub_commands,
)


class _FakeHTTPResponse:
	def __init__(self, payload: object, status: int = 200) -> None:
		self.status = status
		self._raw = b"" if payload is None else json.dumps(payload).encode("utf-8")

	def read(self) -> bytes:
		return self._raw

	def __enter__(self) -> "_FakeHTTPResponse":
		return self

	def __exit__(self, *args: object) -> None:
		return None


class _MockGesture:
	def __init__(self, identifiers, vk_code=None) -> None:
		self.identifiers = tuple(identifiers)
		self.vkCode = vk_code


def _sample_usgs_payload(tsunami: int = 1) -> dict:
	t_ms = int(datetime(2026, 12, 15, 7, 30, 0, tzinfo=dt_timezone.utc).timestamp() * 1000)
	return {
		"type": "FeatureCollection",
		"features": [
			{
				"type": "Feature",
				"id": "us7000eq01",
				"properties": {
					"mag": 4.4,
					"magType": "mb",
					"place": "12 km NNE of Crete, Greece",
					"time": t_ms,
					"tsunami": tsunami,
					"mmi": 4.8,
					"felt": 62,
					"type": "earthquake",
					"url": "https://earthquake.usgs.gov/earthquakes/eventpage/us7000eq01",
				},
				"geometry": {
					"type": "Point",
					"coordinates": [25.25, 35.40, 12.4],
				},
			},
			{
				"type": "Feature",
				"id": "us_quarry_01",
				"properties": {
					"mag": 2.1,
					"place": "Quarry blast test",
					"time": t_ms - 60000,
					"type": "quarry blast",
				},
				"geometry": {"type": "Point", "coordinates": [25.1, 35.2, 0.0]},
			},
		],
	}


def _sample_emsc_payload() -> dict:
	# Duplicate of us7000eq01 within 45s, ~8 km, mag diff 0.1 + 1 unique local Crete tremor
	return {
		"type": "FeatureCollection",
		"features": [
			{
				"type": "Feature",
				"id": "20261215_0000010",
				"properties": {
					"source_id": "1700001",
					"unid": "20261215_0000010",
					"mag": 4.3,
					"magtype": "ML",
					"flynn_region": "CRETE, GREECE",
					"time": "2026-12-15T07:30:45.0Z",
					"depth": 10.0,
					"lat": 35.45,
					"lon": 25.30,
				},
				"geometry": {"type": "Point", "coordinates": [25.30, 35.45, -10.0]},
			},
			{
				"type": "Feature",
				"id": "20261215_0000022",
				"properties": {
					"source_id": "1700022",
					"unid": "20261215_0000022",
					"mag": 3.2,
					"magtype": "ML",
					"flynn_region": "EASTERN MEDITERRANEAN SEA",
					"time": "2026-12-15T06:00:00.0Z",
					"depth": 18.0,
					"lat": 32.10,
					"lon": 31.80,
				},
				"geometry": {"type": "Point", "coordinates": [31.80, 32.10, -18.0]},
			},
		],
	}


class TestV21EarthquakeEngine(unittest.TestCase):
	def test_geometry_distance_bearing_and_compass_direction(self) -> None:
		dist = haversine_km(30.0444, 31.2357, 31.2001, 29.9187)
		self.assertTrue(160.0 <= dist <= 195.0)
		brg_ne = initial_bearing_deg(30.0, 30.0, 31.0, 31.0)
		d_ar, d_en = bearing_to_compass_pair(brg_ne)
		self.assertEqual(d_en, "Northeast")
		self.assertEqual(d_ar, "الشمال الشرقي")

	def test_usgs_and_emsc_parsing_excludes_quarry_blast_and_deduplicates(self) -> None:
		ref_lat, ref_lon = 30.0444, 31.2357
		usgs_events = parse_usgs_geojson(_sample_usgs_payload(tsunami=1), ref_lat=ref_lat, ref_lon=ref_lon)
		emsc_events = parse_emsc_geojson(_sample_emsc_payload(), ref_lat=ref_lat, ref_lon=ref_lon)
		self.assertEqual(len(usgs_events), 1)
		self.assertEqual(len(emsc_events), 2)
		self.assertIsNotNone(usgs_events[0].distance_km)

		merged = deduplicate_earthquakes(usgs_events + emsc_events)
		# Duplicate merges into 1 USGS+EMSC event keeping tsunami/MMI metadata, plus 1 unique EMSC event = 2 total
		self.assertEqual(len(merged), 2)
		top_ev = merged[0]
		self.assertEqual(top_ev.event_id, "us7000eq01")
		self.assertEqual(top_ev.source, "USGS+EMSC")
		self.assertTrue(top_ev.tsunami)
		self.assertEqual(top_ev.mmi, 4.8)

	def test_client_dual_source_http204_and_partial_failure_resilience(self) -> None:
		seen_urls = []

		def _urlopen_partial(req, timeout=15, context=None):
			url = req.full_url if hasattr(req, "full_url") else str(req)
			seen_urls.append(url)
			if "earthquake.usgs.gov" in url:
				raise urllib.error.HTTPError(url, 503, "USGS Down", None, io.BytesIO(b"unavailable"))
			if "seismicportal.eu" in url:
				return _FakeHTTPResponse(_sample_emsc_payload())
			raise AssertionError(f"Unexpected URL: {url}")

		client = EarthquakeClient(urlopen_fn=_urlopen_partial)
		rep = client.fetch_nearby(
			latitude=30.0444,
			longitude=31.2357,
			location_name="Cairo",
			radius_km=800.0,
			min_magnitude=2.0,
			days=7,
			source_mode="both",
		)
		self.assertEqual(len(seen_urls), 2)
		self.assertEqual(len(rep.events), 2)
		self.assertEqual(len(rep.source_notes), 1)
		self.assertIn("USGS unavailable", rep.source_notes[0])

		spoken_ar = format_earthquake_spoken_summary(rep, "ar")
		self.assertIn("تم رصد", spoken_ar)
		html_ar = format_earthquake_html(rep, "ar")
		self.assertIn("<table", html_ar)
		txt_en = format_earthquake_text(rep, "en")
		self.assertIn("EMSC", txt_en)

		# Verify HTTP 204 No Content from EMSC returns empty list cleanly without error
		client_204 = EarthquakeClient(urlopen_fn=lambda req, timeout=15, context=None: _FakeHTTPResponse(None, status=204))
		rep_empty = client_204.fetch_nearby(
			latitude=30.0444,
			longitude=31.2357,
			location_name="Cairo",
			source_mode="emsc",
		)
		self.assertEqual(rep_empty.events, [])
		self.assertIn("لم تُرصد", format_earthquake_spoken_summary(rep_empty, "ar"))

	def test_historical_since_1900_queries_usgs_with_magnitude_order(self) -> None:
		captured_urls = []

		def _urlopen(req, timeout=15, context=None):
			url = req.full_url if hasattr(req, "full_url") else str(req)
			captured_urls.append(url)
			return _FakeHTTPResponse(_sample_usgs_payload(tsunami=0))

		client = EarthquakeClient(urlopen_fn=_urlopen)
		rep = client.fetch_historical_archive(30.04, 31.23, "Cairo", radius_km=500, min_magnitude=5.0)
		self.assertEqual(rep.mode, "historical")
		self.assertIn("starttime=1900-01-01", captured_urls[0])
		self.assertIn("orderby=magnitude", captured_urls[0])
		self.assertEqual(len(rep.events), 1)

	def test_historical_handles_pre_1970_negative_timestamps_and_http400_fallback(self) -> None:
		# Pre-1970 negative millisecond epoch timestamps crash datetime.fromtimestamp() on Windows
		pre1970_payload = {
			"type": "FeatureCollection",
			"features": [
				{
					"type": "Feature",
					"id": "iscgem9001",
					"properties": {
						"mag": 7.9,
						"magType": "mw",
						"place": "Historical Messina / Mediterranean",
						"time": -2010394080000,  # 1906-04-18T13:12:00Z
						"tsunami": 0,
						"type": "earthquake",
					},
					"geometry": {"type": "Point", "coordinates": [15.5, 38.2, 15.0]},
				},
				{
					"type": "Feature",
					"id": "iscgem9002",
					"properties": {
						"mag": 6.3,
						"magType": "mw",
						"place": "Off the coast of Alexandria, Egypt",
						"time": -451411200000,  # 1955-09-12T08:00:00Z
						"tsunami": 0,
						"type": "earthquake",
					},
					"geometry": {"type": "Point", "coordinates": [29.6, 32.2, 33.0]},
				},
			],
		}
		calls = []

		def _urlopen_retry(req, timeout=15, context=None):
			url = req.full_url if hasattr(req, "full_url") else str(req)
			calls.append((url, timeout))
			if "minmagnitude=5.0" in url:
				raise urllib.error.HTTPError(
					url, 400, "Bad Request", None, io.BytesIO(b"Query exceeds maximum matching events")
				)
			return _FakeHTTPResponse(pre1970_payload)

		client = EarthquakeClient(urlopen_fn=_urlopen_retry)
		rep = client.fetch_historical_archive(
			31.2, 29.9, "Alexandria", radius_km=800, min_magnitude=5.0, utc_offset_seconds=7200
		)
		self.assertEqual(len(calls), 2)
		self.assertGreaterEqual(calls[0][1], 35.0)
		self.assertEqual(rep.min_magnitude, 5.5)
		self.assertEqual(len(rep.events), 2)
		self.assertEqual(rep.events[0].time_utc.year, 1906)
		self.assertEqual(rep.events[1].time_utc.year, 1955)
		html_doc = format_earthquake_html(rep, "ar")
		self.assertIn("1906-04-18", html_doc)
		self.assertIn("1955-09-12", html_doc)
		spoken = format_earthquake_spoken_summary(rep, "ar")
		self.assertIn("الأرشيف التاريخي", spoken)


class TestV21AlertsSoundShortcutsAndGemini(unittest.TestCase):
	def test_earthquake_alerts_evaluation_sound_priority_and_strict_dedup(self) -> None:
		now = datetime(2026, 12, 15, 8, 0, 0, tzinfo=dt_timezone.utc)
		near_ev = EarthquakeEvent(
			event_id="eq_cairo_01",
			source="EMSC",
			magnitude=4.2,
			mag_type="ML",
			place="Gulf of Suez",
			latitude=29.5,
			longitude=32.5,
			depth_km=12.0,
			time_utc=now,
			time_iso=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
			tsunami=False,
			distance_km=136.0,
			bearing_deg=110.0,
			direction_ar="الشرق",
			direction_en="East",
		)
		glob_ev = EarthquakeEvent(
			event_id="us_pacific_99",
			source="USGS",
			magnitude=7.1,
			mag_type="mww",
			place="Near East Coast of Kamchatka",
			latitude=53.0,
			longitude=160.0,
			depth_km=25.0,
			time_utc=now,
			time_iso=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
			tsunami=True,
		)
		alerts = evaluate_earthquake_alerts(
			location_id="loc1",
			location_name="Cairo",
			latitude=30.04,
			longitude=31.23,
			nearby_events=[near_ev],
			global_events=[glob_ev],
			min_nearby_mag=3.5,
			global_min_mag=6.5,
			include_nearby=True,
			include_global_tsunami=True,
		)
		self.assertEqual(len(alerts), 2)
		self.assertEqual(select_alert_sound_category(alerts), "earthquake")
		self.assertIn("تسونامي", alerts[1].title_ar)

		# Strict deduplication: event ID is emitted strictly once across monitor polls
		fake_clock = [1000.0]
		dedup = AlertDeduplicator(cooldown_seconds=60.0, clock=lambda: fake_clock[0])
		first = dedup.filter_new_or_escalated(alerts)
		self.assertEqual(len(first), 2)
		fake_clock[0] += 999999.0
		second = dedup.filter_new_or_escalated(alerts)
		self.assertEqual(second, [])

	def test_earthquake_sound_category_plays_and_falls_back_cleanly(self) -> None:
		eq_wav = os.path.join(SOUNDS_DIR, "earthquake.wav")
		eq_mp3 = os.path.join(SOUNDS_DIR, "earthquake.mp3")
		self.assertTrue(os.path.isfile(eq_mp3) or os.path.isfile(eq_wav))

		played = []
		with tempfile.TemporaryDirectory() as tmpdir:
			real_mgr = WeatherSoundManager(
				sounds_dir=SOUNDS_DIR,
				temp_cache_dir=os.path.join(tmpdir, "real_cache"),
				play_wave_fn=lambda p, asynchronous=True: played.append(os.path.basename(p)),
			)
			self.assertTrue(real_mgr.play_category("earthquake", fallback_category="alert"))
			self.assertTrue(played[-1].endswith(".wav"))

			mgr = WeatherSoundManager(
				sounds_dir=tmpdir,
				temp_cache_dir=os.path.join(tmpdir, "cache"),
				play_wave_fn=lambda p, asynchronous=True: played.append(os.path.basename(p)),
			)
			# Missing both earthquake and alert fallback -> returns False cleanly, no exception
			played.clear()
			self.assertFalse(mgr.play_category("earthquake", fallback_category="alert"))
			self.assertEqual(played, [])

	def test_shift_e_shortcuts_and_command_hub_search(self) -> None:
		self.assertEqual(resolve_layer_action(_MockGesture(["kb:shift+e"])), "earthquake_monitor")
		self.assertEqual(resolve_layer_action(_MockGesture(["kb:shift+ث"])), "earthquake_monitor")
		self.assertEqual(resolve_layer_action(_MockGesture(["kb:\u064f"])), "earthquake_monitor")
		self.assertEqual(resolve_layer_action(_MockGesture(["kb:shift+e"], vk_code=0x45)), "earthquake_monitor")
		self.assertEqual(resolve_layer_action(_MockGesture(["kb:e"], vk_code=0x45)), "severe_alerts")

		catalog = build_hub_catalog()
		self.assertEqual(filter_hub_commands(catalog, "زلازل")[0].action_id, "earthquake_monitor")
		self.assertEqual(filter_hub_commands(catalog, "tsunami")[0].action_id, "earthquake_monitor")

	def test_gemini_qa_detects_seismic_intent_and_injects_context(self) -> None:
		self.assertTrue(detect_earthquake_query_intent("هل وقعت هزات أرضية أو زلازل قرب القاهرة مؤخرًا؟"))
		self.assertTrue(detect_earthquake_query_intent("Any recent earthquakes or tsunami risk?"))
		self.assertFalse(detect_earthquake_query_intent("What is the temperature tomorrow?"))

		eq_client = EarthquakeClient(
			urlopen_fn=lambda req, timeout=15, context=None: _FakeHTTPResponse(_sample_usgs_payload(tsunami=1))
		)
		eq_rep = resolve_earthquake_context_for_question(
			"ما أحدث الزلازل قرب المدينة؟",
			eq_client=eq_client,
			latitude=30.04,
			longitude=31.23,
			location_name="Cairo",
			source_mode="usgs",
		)
		self.assertIsNotNone(eq_rep)
		fc = ForecastReport(
			location_name="Cairo",
			latitude=30.04,
			longitude=31.23,
			model_id="best_match",
			current=CurrentWeather(time="2026-12-15T08:00", temperature_c=20.0),
		)
		ctx = build_grounding_context(fc, UnitPreferences(), lang_preference="ar", earthquake_report=eq_rep)
		self.assertIn("recent_earthquake_activity", ctx)
		self.assertEqual(ctx["recent_earthquake_activity"]["events"][0]["tsunami"], True)

	def test_plugin_shift_e_triggers_seismic_report(self) -> None:
		import types
		import globalWeatherModels as gwm_pkg

		messages = []
		browseable = []
		fake_ui = types.SimpleNamespace(
			message=lambda m: messages.append(str(m)),
			browseableMessage=lambda doc, title="", isHtml=False: browseable.append((title, doc, bool(isHtml))),
		)
		with tempfile.TemporaryDirectory() as tmpdir, patch.object(gwm_pkg, "ui", fake_ui):
			plugin = gwm_pkg._ActiveGlobalPlugin()
			try:
				plugin.store = ConfigStore(storage_dir=tmpdir, use_nvda_conf=False)
				loc = plugin.store.add_location("Cairo", 30.0444, 31.2357, country="Egypt", set_as_default=True)
				plugin.store.report_language = "ar"
				plugin.store.weather_sounds_enabled = False
				plugin.earthquake_client = EarthquakeClient(
					urlopen_fn=lambda req, timeout=15, context=None: _FakeHTTPResponse(_sample_emsc_payload())
				)
				plugin._fetch_and_present_earthquakes(loc, mode="nearby_7d", force_refresh=False)
				import time
				for _ in range(50):
					if browseable:
						break
					time.sleep(0.02)
				self.assertEqual(len(browseable), 1)
				self.assertTrue(browseable[0][2])
				self.assertIn("راصد الزلازل", browseable[0][0])
			finally:
				plugin.terminate()


if __name__ == "__main__":
	unittest.main()
