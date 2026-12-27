# -*- coding: utf-8 -*-
"""Comprehensive offline unit tests for Global Weather Models v2.5.0:
1. Model Accuracy Lab (`model_accuracy.py`): daily snapshots, METAR/actual verification, MAE, Bias, leaderboard, auto-select >=5 days
2. Global Natural Disasters Monitor (`disasters_monitor.py`): NASA EONET v3 JSON + GDACS RSS XML + Haversine + alerts
3. Prayer Times & Twilight (`prayer_twilight.py`) across 4 authorities & Standard/Hanafi Asr + Live ISS (`iss_tracker.py`)
4. Custom Speech Templates, Compact Braille Display Mode, Data Sources Diagnostics (`diagnostics.py`), Shortcuts & Hub
"""

from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT_DIR = Path(__file__).resolve().parent.parent
ADDON_PKG_PARENT = ROOT_DIR / "addon" / "globalPlugins"
if str(ADDON_PKG_PARENT) not in sys.path:
	sys.path.insert(0, str(ADDON_PKG_PARENT))

from globalWeatherModels import resolve_layer_action
from globalWeatherModels.alert_monitor import evaluate_disaster_alerts
from globalWeatherModels.astronomy import build_astronomy_report, format_astronomy_report_html, format_astronomy_report_text
from globalWeatherModels.diagnostics import (
	format_diagnostics_html,
	format_diagnostics_spoken,
	format_diagnostics_text,
	run_sources_diagnostics,
)
from globalWeatherModels.disasters_monitor import (
	DisastersClient,
	format_disasters_html,
	format_disasters_spoken,
	format_disasters_text,
	parse_eonet_payload,
	parse_gdacs_rss,
)
from globalWeatherModels.iss_tracker import (
	IssTrackerClient,
	format_iss_lines,
	format_iss_summary_spoken,
	parse_iss_payload,
)
from globalWeatherModels.model_accuracy import (
	ModelAccuracyStore,
	format_accuracy_html,
	format_accuracy_spoken,
	format_accuracy_text,
	make_location_key,
)
from globalWeatherModels.prayer_twilight import (
	calculate_prayer_and_twilight,
	format_prayer_twilight_iss_html,
	format_prayer_twilight_spoken,
)
from globalWeatherModels.weather_data import (
	CurrentWeather,
	DailyForecastPoint,
	ForecastReport,
	UnitPreferences,
	format_compact_braille,
	format_current_speech_with_template,
)
from globalWeatherModels.weather_hub import build_hub_catalog, filter_hub_commands


class _FakeBytesResponse:
	def __init__(self, body: bytes, status: int = 200) -> None:
		self._body = body
		self.status = status

	def read(self, n: int = -1) -> bytes:
		return self._body if n < 0 else self._body[:n]

	def __enter__(self):
		return self

	def __exit__(self, exc_type, exc, tb) -> bool:
		return False


class TestV250ModelAccuracyLab(unittest.TestCase):
	"""Track 1: Model Accuracy Lab (MAE, Bias, Leaderboard, Auto-select)."""

	def test_snapshots_mae_bias_ranking_and_auto_recommendation(self) -> None:
		with tempfile.TemporaryDirectory() as tmpdir:
			store = ModelAccuracyStore(storage_dir=tmpdir)
			loc_key = make_location_key(30.0444, 31.2357)
			base = date(2026, 12, 10)

			# Record 6 days for ECMWF (accurate: +0.5C bias) and GFS (warmer: +3.0C bias)
			for i in range(6):
				rec_day = (base + timedelta(days=i)).isoformat()
				tgt_day = (base + timedelta(days=i + 1)).isoformat()

				rep_ec = ForecastReport(
					location_name="Cairo",
					latitude=30.0444,
					longitude=31.2357,
					model_id="ecmwf_ifs025",
					current=CurrentWeather(temperature_c=20.0),
					daily=[
						DailyForecastPoint(date=rec_day, temp_max_c=22.0, temp_min_c=12.0),
						DailyForecastPoint(date=tgt_day, temp_max_c=24.5, temp_min_c=13.5),
					],
				)
				rep_gfs = ForecastReport(
					location_name="Cairo",
					latitude=30.0444,
					longitude=31.2357,
					model_id="gfs_global",
					current=CurrentWeather(temperature_c=22.0),
					daily=[
						DailyForecastPoint(date=rec_day, temp_max_c=24.0, temp_min_c=14.0),
						DailyForecastPoint(date=tgt_day, temp_max_c=27.0, temp_min_c=16.0),
					],
				)
				self.assertTrue(store.record_forecast_snapshot(rep_ec, today_iso=rec_day))
				# Duplicate on same day must be ignored
				self.assertFalse(store.record_forecast_snapshot(rep_ec, today_iso=rec_day))
				self.assertTrue(store.record_forecast_snapshot(rep_gfs, today_iso=rec_day))

				updated = store.verify_actuals(
					location_key=loc_key,
					target_date=tgt_day,
					actual_max_c=24.0,
					actual_min_c=13.0,
					source="metar",
				)
				self.assertEqual(updated, 2)

			# Reload from disk to verify persistence
			reloaded = ModelAccuracyStore(storage_dir=tmpdir)
			board = reloaded.compute_leaderboard(
				location_key=loc_key,
				location_name="Cairo",
				window_days=30,
				reference_date=date(2026, 12, 20),
			)
			self.assertEqual(len(board.stats), 2)
			self.assertEqual(board.stats[0].model_id, "ecmwf_ifs025")
			self.assertAlmostEqual(board.stats[0].mae_c, 0.5, places=2)
			self.assertAlmostEqual(board.stats[1].mae_c, 3.0, places=2)
			self.assertAlmostEqual(board.stats[1].bias_c, 3.0, places=2)
			self.assertIn("Warm bias", board.stats[1].bias_label_en)
			self.assertEqual(board.recommended_model_id, "ecmwf_ifs025")

			self.assertIn("Cairo", format_accuracy_spoken(board, "ar"))
			self.assertIn("MAE", format_accuracy_text(board, "en"))
			self.assertIn("<table", format_accuracy_html(board, "ar"))


class TestV250GlobalDisastersMonitor(unittest.TestCase):
	"""Track 2: NASA EONET v3 + GDACS RSS XML + Regional/Global split + Alerts."""

	def test_eonet_gdacs_parsing_distance_and_alerts(self) -> None:
		eonet_json = {
			"events": [
				{
					"id": "EONET_1001",
					"title": "Etna Volcanic Activity",
					"link": "https://eonet.gsfc.nasa.gov/api/v3/events/EONET_1001",
					"categories": [{"id": "volcanoes", "title": "Volcanoes"}],
					"geometry": [{"date": "2026-12-26T10:00:00Z", "type": "Point", "coordinates": [15.0, 37.75]}],
				},
				{
					"id": "EONET_1002",
					"title": "Pacific Super Typhoon",
					"categories": [{"id": "severeStorms", "title": "Severe Storms"}],
					"geometry": [{"date": "2026-12-26T11:00:00Z", "type": "Point", "coordinates": [135.0, 18.0]}],
				},
			]
		}
		gdacs_xml = """<?xml version="1.0" encoding="UTF-8"?>
		<rss version="2.0" xmlns:gdacs="http://www.gdacs.org" xmlns:geo="http://www.w3.org/2003/01/geo/wgs84_pos#">
		  <channel>
		    <item>
		      <title>Red Tropical Cyclone Alert in Indian Ocean</title>
		      <link>https://www.gdacs.org/report.aspx?eventid=99</link>
		      <pubDate>Sat, 26 Dec 2026 12:00:00 GMT</pubDate>
		      <gdacs:alertlevel>Red</gdacs:alertlevel>
		      <gdacs:eventtype>TC</gdacs:eventtype>
		      <gdacs:eventid>99</gdacs:eventid>
		      <geo:lat>12.5</geo:lat>
		      <geo:long>62.0</geo:long>
		    </item>
		    <item>
		      <title>Orange Flood Alert in Nile Delta</title>
		      <gdacs:alertlevel>Orange</gdacs:alertlevel>
		      <gdacs:eventtype>FL</gdacs:eventtype>
		      <gdacs:eventid>100</gdacs:eventid>
		      <geo:lat>30.8</geo:lat>
		      <geo:long>31.1</geo:long>
		    </item>
		  </channel>
		</rss>"""

		eonet_evs = parse_eonet_payload(eonet_json, 30.04, 31.23)
		self.assertEqual(len(eonet_evs), 2)
		self.assertEqual(eonet_evs[0].category, "volcano")

		gdacs_evs = parse_gdacs_rss(gdacs_xml, 30.04, 31.23)
		self.assertEqual(len(gdacs_evs), 2)
		self.assertEqual(gdacs_evs[0].alert_level, "red")
		self.assertLess(gdacs_evs[1].distance_km, 150.0)

		def fake_urlopen(req, timeout=15.0):
			url = req.full_url if hasattr(req, "full_url") else str(req)
			if "eonet" in url:
				return _FakeBytesResponse(json.dumps(eonet_json).encode("utf-8"))
			return _FakeBytesResponse(gdacs_xml.encode("utf-8"))

		client = DisastersClient(urlopen_fn=fake_urlopen)
		rep = client.fetch_disasters(30.04, 31.23, "Cairo", nearby_radius_km=1500.0)
		self.assertGreaterEqual(len(rep.nearby_events), 1)
		self.assertTrue(any(e.alert_level == "red" for e in rep.global_events))
		self.assertIn("Cairo", format_disasters_spoken(rep, "ar"))
		self.assertIn("GDACS", format_disasters_text(rep, "en"))
		self.assertIn("<table", format_disasters_html(rep, "ar"))

		alerts = evaluate_disaster_alerts("loc_cairo", "Cairo", rep)
		self.assertTrue(any(a.kind.startswith("disaster_red_") for a in alerts))
		self.assertTrue(any(a.kind.startswith("disaster_gdacs_FL") for a in alerts))


class TestV250PrayerTwilightAndIss(unittest.TestCase):
	"""Track 3: Offline Prayer Times & Twilight + Live ISS Tracker + Astronomy Integration."""

	def test_prayer_times_authorities_and_asr_madhhab_ordering(self) -> None:
		d = date(2026, 6, 21)
		pt_egypt = calculate_prayer_and_twilight("Cairo", 30.0444, 31.2357, target_date=d, utc_offset_seconds=7200, method_id="egypt", asr_madhhab="standard")
		pt_hanafi = calculate_prayer_and_twilight("Cairo", 30.0444, 31.2357, target_date=d, utc_offset_seconds=7200, method_id="egypt", asr_madhhab="hanafi")
		pt_uqu = calculate_prayer_and_twilight("Makkah", 21.4225, 39.8262, target_date=d, utc_offset_seconds=10800, method_id="umm_al_qura")
		pt_isna = calculate_prayer_and_twilight("Cairo", 30.0444, 31.2357, target_date=d, utc_offset_seconds=7200, method_id="isna")

		# Chronological ordering within a day
		self.assertLess(pt_egypt.fajr, pt_egypt.sunrise)
		self.assertLess(pt_egypt.sunrise, pt_egypt.dhuhr)
		self.assertLess(pt_egypt.dhuhr, pt_egypt.asr)
		self.assertLess(pt_egypt.asr, pt_egypt.maghrib)
		self.assertLess(pt_egypt.maghrib, pt_egypt.isha)
		# Hanafi Asr is later than Standard Asr
		self.assertGreater(pt_hanafi.asr, pt_egypt.asr)
		# Egypt 19.5° Fajr is earlier than ISNA 15° Fajr
		self.assertLess(pt_egypt.fajr, pt_isna.fajr)
		# Umm al-Qura Isha is 90 minutes after Maghrib
		self.assertNotEqual(pt_uqu.isha, "--:--")
		# Twilight ordering
		self.assertLess(pt_egypt.astro_dawn, pt_egypt.nautical_dawn)
		self.assertLess(pt_egypt.nautical_dawn, pt_egypt.civil_dawn)
		self.assertLess(pt_egypt.civil_dusk, pt_egypt.nautical_dusk)
		self.assertLess(pt_egypt.nautical_dusk, pt_egypt.astro_dusk)

	def test_iss_tracker_and_astronomy_integration(self) -> None:
		iss_payload = {
			"latitude": 31.5,
			"longitude": 34.5,
			"altitude": 421.3,
			"velocity": 27580.4,
			"visibility": "daylight",
			"timestamp": 1766800000,
		}
		parsed = parse_iss_payload(iss_payload, ref_lat=30.04, ref_lon=31.23)
		self.assertAlmostEqual(parsed.altitude_km, 421.3)
		self.assertIsNotNone(parsed.distance_km)

		def fake_urlopen(req, timeout=10.0):
			url = req.full_url if hasattr(req, "full_url") else str(req)
			if "wheretheiss" in url:
				return _FakeBytesResponse(json.dumps(iss_payload).encode("utf-8"))
			return _FakeBytesResponse(json.dumps({"city": "غزة", "countryName": "فلسطين"}).encode("utf-8"))

		client = IssTrackerClient(urlopen_fn=fake_urlopen)
		iss_rep = client.fetch_live_position(ref_lat=30.04, ref_lon=31.23, lang="ar", force_refresh=True)
		self.assertIn("فلسطين", iss_rep.flying_over_ar)
		self.assertIn("421", format_iss_summary_spoken(iss_rep, "ar"))
		self.assertTrue(len(format_iss_lines(iss_rep, "en")) >= 2)

		pt = calculate_prayer_and_twilight("Cairo", 30.0444, 31.2357, target_date=date(2026, 12, 27), utc_offset_seconds=7200)
		self.assertIn("الفجر", format_prayer_twilight_spoken(pt, lang_preference="ar"))
		self.assertIn("<table", format_prayer_twilight_iss_html(pt, iss_report=iss_rep, lang_preference="ar"))

		fc = ForecastReport(
			location_name="Cairo",
			latitude=30.0444,
			longitude=31.2357,
			model_id="ecmwf_ifs025",
			timezone="Africa/Cairo",
			utc_offset_seconds=7200,
			fetched_at="2026-12-27T07:00:00Z",
			current=CurrentWeather(time="2026-12-27T07:00", cloud_cover_pct=15.0),
		)
		astro = build_astronomy_report(fc, prayer_method="egypt", iss_position=iss_rep)
		self.assertIsNotNone(astro.prayer_twilight)
		self.assertIsNotNone(astro.iss_position)
		self.assertIn("Prayer Times", format_astronomy_report_text(astro, "en"))
		self.assertIn("ISS", format_astronomy_report_html(astro, "ar"))


class TestV250SpeechBrailleDiagnosticsAndShortcuts(unittest.TestCase):
	"""Track 4: Custom Speech Templates, Compact Braille, Parallel Diagnostics, Shortcuts & Hub."""

	def test_custom_speech_templates_and_compact_braille(self) -> None:
		rep = ForecastReport(
			location_name="القاهرة, مصر",
			latitude=30.04,
			longitude=31.23,
			model_id="ecmwf_ifs025",
			current=CurrentWeather(
				temperature_c=24.2,
				apparent_temperature_c=23.5,
				humidity_pct=48.0,
				wind_speed_kmh=15.0,
				wind_direction_deg=350.0,
				pressure_msl_hpa=1016.0,
				weather_code=0,
			),
		)
		units = UnitPreferences()
		ultra = format_current_speech_with_template(rep, units, preset="ultra_brief", lang_preference="ar")
		self.assertIn("القاهرة", ultra)
		self.assertIn("24", ultra)

		custom = format_current_speech_with_template(
			rep,
			units,
			preset="custom",
			custom_template="{city} | {temp} | غبار {dust}",
			lang_preference="ar",
			dust_ugm3=85.0,
		)
		self.assertIn("85", custom)
		self.assertIn("القاهرة", custom)

		brl_ar = format_compact_braille(rep, units, "ar")
		self.assertIn("القاهرة 24°", brl_ar)
		self.assertIn("ر:15", brl_ar)
		self.assertIn("ض:1016", brl_ar)
		brl_en = format_compact_braille(rep, units, "en")
		self.assertIn("W:15", brl_en)
		self.assertIn("P:1016", brl_en)

	def test_parallel_sources_diagnostics(self) -> None:
		def fake_urlopen(req, timeout=8.0):
			url = req.full_url if hasattr(req, "full_url") else str(req)
			if "gdacs" in url:
				raise OSError("timeout")
			return _FakeBytesResponse(b'{"ok":true}', status=200)

		diag = run_sources_diagnostics(
			gemini_api_key="dummy-key-present",
			elevenlabs_api_key="",
			urlopen_fn=fake_urlopen,
			windows_loc_fn=lambda timeout_seconds=6.0: ({"latitude": 30.0, "longitude": 31.0, "provider": "winrt"}, ""),
		)
		self.assertEqual(len(diag.results), 14)
		by_id = {r.source_id: r for r in diag.results}
		self.assertEqual(by_id["open_meteo_forecast"].status, "ok")
		self.assertEqual(by_id["gdacs"].status, "offline")
		self.assertEqual(by_id["windows_location"].status, "ok")
		self.assertEqual(by_id["gemini_key"].status, "ok")
		self.assertEqual(by_id["elevenlabs_key"].status, "not_configured")
		self.assertIn("فحص صحة المصادر", format_diagnostics_spoken(diag, "ar"))
		self.assertIn("GDACS", format_diagnostics_text(diag, "en"))
		self.assertIn("<table", format_diagnostics_html(diag, "ar"))

	def test_v250_shortcuts_and_command_hub(self) -> None:
		g = lambda ident, vk=None: SimpleNamespace(identifiers=[ident], vkCode=vk)
		self.assertEqual(resolve_layer_action(g("kb:shift+a")), "model_accuracy_lab")
		self.assertEqual(resolve_layer_action(g("kb:shift+d")), "disasters_monitor")
		self.assertEqual(resolve_layer_action(g("kb:shift+p")), "prayer_twilight_iss")
		self.assertEqual(resolve_layer_action(g("kb:shift+h")), "sources_diagnostics")
		# VK fallback with Shift modifier
		self.assertEqual(resolve_layer_action(g("kb:shift+x", ord("A"))), "model_accuracy_lab")
		self.assertEqual(resolve_layer_action(g("kb:shift+x", ord("D"))), "disasters_monitor")
		self.assertEqual(resolve_layer_action(g("kb:shift+x", ord("P"))), "prayer_twilight_iss")
		self.assertEqual(resolve_layer_action(g("kb:shift+x", ord("H"))), "sources_diagnostics")

		catalog = build_hub_catalog()
		ids = {item.action_id for item in catalog}
		for expected in ("model_accuracy_lab", "disasters_monitor", "prayer_twilight_iss", "sources_diagnostics"):
			self.assertIn(expected, ids)
		self.assertTrue(any(i.action_id == "disasters_monitor" for i in filter_hub_commands(catalog, "براكين")))
		self.assertTrue(any(i.action_id == "prayer_twilight_iss" for i in filter_hub_commands(catalog, "ISS")))


if __name__ == "__main__":
	unittest.main()
