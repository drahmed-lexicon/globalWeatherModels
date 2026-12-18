# -*- coding: utf-8 -*-
"""Comprehensive unit tests for Version 1.8.0 features:
1. ERA5 Historical Weather Archive since 1940 (`historical_records.py`), Top-5 Extreme Records & persistent JSON cache, and Gemini Q&A historical grounding.
2. Coastal Tides (`sea_level_height_msl`) High/Low Tide peak & trough extraction, rising/falling trends, and inland null handling.
3. Live Earth–Moon Distance (Perigee <363,300 km & Apogee >405,000 km), Hijri Calendar conversion across reports, and 2025–2040 Solar/Lunar Eclipse local visibility & 48-hour alerts.
"""

from __future__ import annotations

from datetime import date as dt_date, datetime, timedelta, timezone as dt_timezone
import json
import math
import os
import sys
import tempfile
from types import SimpleNamespace
import unittest
import urllib.parse

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if PLUGIN_PARENT not in sys.path:
	sys.path.insert(0, PLUGIN_PARENT)

from globalWeatherModels import resolve_layer_action  # noqa: E402
from globalWeatherModels.ai_analyst import (  # noqa: E402
	build_grounding_context,
	resolve_historical_context_for_question,
)
from globalWeatherModels.air_marine_analyzer import (  # noqa: E402
	analyze_tides,
	format_marine_html,
)
from globalWeatherModels.alert_monitor import (  # noqa: E402
	AlertDeduplicator,
	evaluate_eclipse_alerts,
)
from globalWeatherModels.api import OpenMeteoClient  # noqa: E402
from globalWeatherModels.astronomy import (  # noqa: E402
	ECLIPSE_CATALOG_2025_2040,
	build_astronomy_report,
	compute_moon_ephemeris,
	evaluate_eclipse_visibility,
	format_astronomy_report_html,
	format_hijri_date,
	gregorian_to_hijri,
)
from globalWeatherModels.bulletin_generator import generate_bulletin_text  # noqa: E402
from globalWeatherModels.climate_normals import ClimateNormalsCache  # noqa: E402
from globalWeatherModels.config_store import ConfigStore  # noqa: E402
from globalWeatherModels.historical_records import (  # noqa: E402
	ExtremeRecordsCache,
	detect_historical_query_intent,
	extract_extreme_records_from_archive,
	format_extreme_records_html,
	format_historical_day_html,
	format_historical_day_narration,
	normalize_historical_date_input,
)
from globalWeatherModels.morning_briefing import compose_morning_briefing_script  # noqa: E402
from globalWeatherModels.weather_data import (  # noqa: E402
	CurrentWeather,
	DailyForecastPoint,
	ForecastReport,
	HourlyForecastPoint,
	MarineReport,
	SynopticDataset,
	UnitPreferences,
)


class _FakeHttpResponse:
	def __init__(self, payload: object) -> None:
		self._raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")

	def read(self) -> bytes:
		return self._raw

	def __enter__(self) -> "_FakeHttpResponse":
		return self

	def __exit__(self, exc_type, exc_val, exc_tb) -> None:
		return None


class TestV18HistoricalArchiveAndExtremeRecords(unittest.TestCase):
	def test_historical_day_1992_fetch_climate_comparison_and_gemini_qa_grounding(self) -> None:
		# Validate date parser (including Arabic-Indic digits) and range enforcement
		self.assertEqual(
			normalize_historical_date_input("١٩٩٢-١٠-١٢", today=dt_date(2026, 12, 14)),
			dt_date(1992, 10, 12),
		)
		with self.assertRaises(ValueError):
			normalize_historical_date_input("1938-05-01", today=dt_date(2026, 12, 14), allow_pre_1940=False)
		with self.assertRaises(ValueError):
			normalize_historical_date_input("1750-05-01", today=dt_date(2026, 12, 14))
		with self.assertRaises(ValueError):
			normalize_historical_date_input("2026-12-14", today=dt_date(2026, 12, 14))

		# Simulated ERA5 single-day payload for Cairo on 1992-10-12 + 10-year climate normal payload
		day_payload = {
			"latitude": 30.0444,
			"longitude": 31.2357,
			"timezone": "Africa/Cairo",
			"daily": {
				"time": ["1992-10-12"],
				"weather_code": [1],
				"temperature_2m_max": [33.4],
				"temperature_2m_min": [21.2],
				"temperature_2m_mean": [27.0],
				"precipitation_sum": [0.0],
				"wind_speed_10m_max": [24.5],
				"wind_gusts_10m_max": [38.0],
				"wind_direction_10m_dominant": [340.0],
				"sunrise": ["1992-10-12T05:54"],
				"sunset": ["1992-10-12T17:29"],
			},
			"hourly": {
				"time": [f"1992-10-12T{h:02d}:00" for h in range(24)],
				"temperature_2m": [21.2 + 0.5 * h if h <= 14 else 33.4 - 0.8 * (h - 14) for h in range(24)],
				"relative_humidity_2m": [55.0] * 24,
				"pressure_msl": [1015.2] * 24,
				"precipitation": [0.0] * 24,
				"wind_speed_10m": [18.0] * 24,
				"wind_gusts_10m": [28.0] * 24,
				"wind_direction_10m": [340.0] * 24,
				"weather_code": [1] * 24,
			},
		}
		norm_dates = [f"{yr}-10-{d:02d}" for yr in range(2016, 2026) for d in (11, 12, 13)]
		norm_payload = {
			"daily": {
				"time": norm_dates,
				"temperature_2m_mean": [24.0] * len(norm_dates),
				"temperature_2m_max": [29.5] * len(norm_dates),
				"temperature_2m_min": [18.5] * len(norm_dates),
			}
		}

		def _router(req, timeout=15):
			qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
			if qs.get("start_date") == ["1992-10-12"]:
				return _FakeHttpResponse(day_payload)
			return _FakeHttpResponse(norm_payload)

		with tempfile.TemporaryDirectory() as tmp_dir:
			client = OpenMeteoClient(urlopen_fn=_router)
			clim_cache = ClimateNormalsCache(storage_dir=tmp_dir)
			rep = client.fetch_historical_day(
				latitude=30.0444,
				longitude=31.2357,
				location_name="القاهرة",
				target_date="1992-10-12",
				timezone="Africa/Cairo",
				climate_cache=clim_cache,
			)
			self.assertEqual(rep.date, "1992-10-12")
			self.assertAlmostEqual(rep.temp_max_c or 0.0, 33.4, places=1)
			self.assertAlmostEqual(rep.anomaly_mean_c or 0.0, 3.0, places=1)  # 27.0 vs 24.0 normal
			self.assertEqual(len(rep.hourly), 24)

			html_doc = format_historical_day_html(rep, UnitPreferences(), "ar")
			self.assertIn("1992-10-12", html_doc)
			self.assertIn("1413", html_doc)  # Hijri year 1413 AH
			self.assertIn("<table", html_doc)

			narration_ar = format_historical_day_narration(rep, UnitPreferences(), "ar")
			self.assertIn("القاهرة", narration_ar)
			self.assertIn("33.4", narration_ar)

			# Verify natural-language question intent detection & automatic Q&A grounding
			intent1 = detect_historical_query_intent("كيف كان طقس القاهرة يوم 12 أكتوبر 1992؟")
			self.assertEqual(intent1.target_date, "1992-10-12")
			intent2 = detect_historical_query_intent("ما أشد موجة برد مرت بها المدينة في تاريخها؟")
			self.assertTrue(intent2.wants_extremes)

			hist_day, _ext = resolve_historical_context_for_question(
				question="كيف كان طقس القاهرة يوم 12 أكتوبر 1992؟",
				client=client,
				latitude=30.0444,
				longitude=31.2357,
				location_name="القاهرة",
				climate_cache=clim_cache,
			)
			self.assertIsNotNone(hist_day)
			stub_fc = ForecastReport(location_name="القاهرة", latitude=30.0444, longitude=31.2357, model_id="best_match")
			ctx = build_grounding_context(stub_fc, UnitPreferences(), "ar", historical_day=hist_day)
			self.assertEqual(ctx["historical_day_reanalysis"]["date"], "1992-10-12")

	def test_extreme_records_top5_ranking_and_permanent_json_cache(self) -> None:
		dates = [f"1980-01-{d:02d}" for d in range(1, 21)]
		tmax = [22.0] * 20
		tmin = [10.0] * 20
		precip = [0.0] * 20
		gusts = [25.0] * 20

		# Inject distinct all-time extremes
		tmax[3], tmax[7], tmax[11], tmax[15], tmax[18] = 49.6, 48.2, 47.9, 47.1, 46.8
		tmin[1], tmin[5], tmin[9], tmin[13], tmin[17] = -5.4, -4.1, -3.2, -2.5, -1.8
		precip[2], precip[6], precip[10], precip[14], precip[19] = 94.5, 72.0, 58.3, 44.1, 39.0
		gusts[0], gusts[4], gusts[8], gusts[12], gusts[16] = 118.0, 105.5, 99.0, 94.2, 90.0

		archive_payload = {
			"latitude": 24.7136,
			"longitude": 46.6753,
			"daily": {
				"time": dates,
				"temperature_2m_max": tmax,
				"temperature_2m_min": tmin,
				"precipitation_sum": precip,
				"wind_gusts_10m_max": gusts,
			},
		}

		records = extract_extreme_records_from_archive(archive_payload, "الرياض", 24.7136, 46.6753)
		self.assertEqual(len(records.hottest_days), 5)
		self.assertEqual(records.hottest_days[0].date, "1980-01-04")
		self.assertAlmostEqual(records.hottest_days[0].value, 49.6)

		self.assertEqual(len(records.coldest_nights), 5)
		self.assertEqual(records.coldest_nights[0].date, "1980-01-02")
		self.assertAlmostEqual(records.coldest_nights[0].value, -5.4)

		self.assertEqual(len(records.wettest_days), 5)
		self.assertEqual(records.wettest_days[0].date, "1980-01-03")
		self.assertAlmostEqual(records.wettest_days[0].value, 94.5)

		self.assertEqual(len(records.windiest_days), 5)
		self.assertEqual(records.windiest_days[0].date, "1980-01-01")
		self.assertAlmostEqual(records.windiest_days[0].value, 118.0)

		with tempfile.TemporaryDirectory() as tmp_dir:
			net_calls = {"n": 0}

			def _fake_urlopen(req, timeout=45):
				net_calls["n"] += 1
				return _FakeHttpResponse(archive_payload)

			client = OpenMeteoClient(urlopen_fn=_fake_urlopen)
			ext_cache = ExtremeRecordsCache(storage_dir=tmp_dir)

			r1 = client.fetch_city_extreme_records(24.7136, 46.6753, "الرياض", extreme_cache=ext_cache)
			self.assertEqual(net_calls["n"], 1)

			# Reload a brand-new cache instance from disk -> zero network calls!
			ext_cache_reloaded = ExtremeRecordsCache(storage_dir=tmp_dir)
			r2 = client.fetch_city_extreme_records(24.7136, 46.6753, "الرياض", extreme_cache=ext_cache_reloaded)
			self.assertEqual(net_calls["n"], 1, "Permanent local JSON cache must avoid re-downloading decades of data!")
			self.assertAlmostEqual(r2.hottest_days[0].value, r1.hottest_days[0].value)

			# Explicit refresh forces network reload
			client.fetch_city_extreme_records(
				24.7136, 46.6753, "الرياض", extreme_cache=ext_cache_reloaded, force_refresh=True
			)
			self.assertEqual(net_calls["n"], 2)

			html_ext = format_extreme_records_html(r2, UnitPreferences(), "ar")
			self.assertIn("49.6", html_ext)
			self.assertIn("-5.4", html_ext)
			self.assertIn("94.5", html_ext)


class TestV18CoastalTidesAndInlandSafety(unittest.TestCase):
	def test_semidiurnal_tide_peaks_troughs_trend_and_inland_null(self) -> None:
		# Simulate realistic 72-hour semidiurnal tide (period = 12.42 hours, amplitude = 0.95 m)
		times = [
			(datetime(2026, 12, 14, 0, 0) + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00")
			for h in range(72)
		]
		# At h=2 (current time = 02:00), sin(2*pi*2/12.42) is rising toward peak at h=3!
		tide_heights = [round(0.95 * math.sin(2.0 * math.pi * h / 12.42), 3) for h in range(72)]

		coastal_payload = {
			"latitude": 21.4858,
			"longitude": 39.1925,
			"timezone": "Asia/Riyadh",
			"current": {
				"time": times[1],
				"wave_height": 0.85,
				"wave_direction": 300.0,
				"wave_period": 5.5,
				"wind_wave_height": 0.6,
				"swell_wave_height": 0.5,
				"sea_surface_temperature": 27.2,
				"sea_level_height_msl": tide_heights[1],
			},
			"hourly": {
				"time": times,
				"wave_height": [0.85] * 72,
				"wave_direction": [300.0] * 72,
				"wave_period": [5.5] * 72,
				"wind_wave_height": [0.6] * 72,
				"swell_wave_height": [0.5] * 72,
				"sea_surface_temperature": [27.2] * 72,
				"sea_level_height_msl": tide_heights,
			},
			"daily": {
				"time": ["2026-12-14", "2026-12-15", "2026-12-16"],
				"wave_height_max": [1.1, 1.2, 0.9],
				"wave_direction_dominant": [300.0, 305.0, 310.0],
				"wave_period_max": [6.0, 6.2, 5.8],
				"wind_wave_height_max": [0.8, 0.9, 0.7],
				"swell_wave_height_max": [0.6, 0.7, 0.5],
			},
		}

		client = OpenMeteoClient(urlopen_fn=lambda req, timeout=15: _FakeHttpResponse(coastal_payload))
		rep = client.fetch_marine_weather(21.4858, 39.1925, "جدة")
		self.assertFalse(rep.is_inland)

		tides = analyze_tides(rep, horizon_hours=48)
		self.assertTrue(tides.available)
		self.assertEqual(tides.trend_key, "rising")
		highs = [e for e in tides.extrema if e.kind == "high"]
		lows = [e for e in tides.extrema if e.kind == "low"]
		self.assertGreaterEqual(len(highs), 3)
		self.assertGreaterEqual(len(lows), 3)
		self.assertGreater(highs[0].height_msl_m, 0.85)
		self.assertLess(lows[0].height_msl_m, -0.85)

		html_mar = format_marine_html(rep, UnitPreferences(), "ar")
		self.assertIn("حالة المد والجزر", html_mar)
		self.assertIn("جداول الموانئ الرسمية", html_mar)
		# Ensure Tide section appears BEFORE Current Sea State section
		self.assertLess(html_mar.index("حالة المد والجزر"), html_mar.index("الحالة البحرية الراهنة"))

		# Inland report safely returns available=False
		inland_rep = MarineReport(location_name="الرياض", latitude=24.71, longitude=46.67, is_inland=True)
		self.assertFalse(analyze_tides(inland_rep).available)


class TestV18LunarDistanceHijriAndEclipses(unittest.TestCase):
	def test_lunar_distance_perigee_apogee_and_physical_bounds(self) -> None:
		# Sample across an entire anomalistic month (28 consecutive days)
		base = datetime(2026, 11, 1, 0, 0, tzinfo=dt_timezone.utc)
		for day_offset in range(29):
			ep = compute_moon_ephemeris(base + timedelta(days=day_offset))
			self.assertGreaterEqual(ep.distance_km, 355_000.0)
			self.assertLessEqual(ep.distance_km, 407_500.0)

		# Known extreme Supermoon Perigee: 2016-11-14 11:52 UTC (~356,509 km < 363,300 km)
		supermoon = compute_moon_ephemeris(datetime(2016, 11, 14, 11, 52, tzinfo=dt_timezone.utc))
		self.assertLess(supermoon.distance_km, 363_300.0)
		self.assertEqual(supermoon.distance_status, "perigee")
		self.assertIn("الحضيض", supermoon.distance_status_ar)

		# Known Apogee: 2016-10-31 19:29 UTC (~406,660 km > 405,000 km)
		apogee_moon = compute_moon_ephemeris(datetime(2016, 10, 31, 19, 29, tzinfo=dt_timezone.utc))
		self.assertGreater(apogee_moon.distance_km, 405_000.0)
		self.assertEqual(apogee_moon.distance_status, "apogee")
		self.assertIn("الأوج", apogee_moon.distance_status_ar)

	def test_hijri_conversion_and_presence_in_astronomy_bulletin_and_morning_briefing(self) -> None:
		h_ramadan_1446 = gregorian_to_hijri(dt_date(2025, 3, 1))
		self.assertEqual((h_ramadan_1446.year, h_ramadan_1446.month, h_ramadan_1446.day), (1446, 9, 1))
		self.assertEqual(h_ramadan_1446.month_name_ar, "رمضان")
		self.assertIn("رمضان 1446 هـ", format_hijri_date(h_ramadan_1446, "ar"))

		h_ramadan_1447 = gregorian_to_hijri(dt_date(2026, 2, 18))
		self.assertEqual((h_ramadan_1447.year, h_ramadan_1447.month, h_ramadan_1447.day), (1447, 9, 1))

		fc = ForecastReport(
			location_name="مكة المكرمة",
			latitude=21.3891,
			longitude=39.8579,
			model_id="ecmwf_ifs025",
			timezone="Asia/Riyadh",
			utc_offset_seconds=10800,
			fetched_at="2026-02-18T08:00:00Z",
			current=CurrentWeather(time="2026-02-18T08:00", temperature_c=25.0, weather_code=0, is_day=True),
			hourly=[HourlyForecastPoint(time="2026-02-18T21:00", cloud_cover_pct=5.0, is_day=False)],
			daily=[
				DailyForecastPoint(
					date="2026-02-18",
					weather_code=0,
					temp_max_c=31.0,
					temp_min_c=19.0,
					sunrise="2026-02-18T06:48",
					sunset="2026-02-18T18:20",
				)
			],
		)

		# 1. Astronomy report includes Hijri date, sighting note, Moon distance, and upcoming eclipses
		astro = build_astronomy_report(fc, reference_utc=datetime(2026, 2, 18, 8, 0, tzinfo=dt_timezone.utc))
		html_astro = format_astronomy_report_html(astro, "ar")
		self.assertIn("رمضان 1447 هـ", html_astro)
		self.assertIn("للرؤية الشرعية", html_astro)
		self.assertIn("كيلومتر", html_astro)
		self.assertIn("الخسوف والكسوف", html_astro)

		# 2. Broadcast Weather Bulletin includes Hijri date & sighting note
		syn = SynopticDataset(report=fc, current_hour_index=0)
		bul_txt = generate_bulletin_text(syn, UnitPreferences(), "ar")
		self.assertIn("رمضان 1447 هـ", bul_txt)
		self.assertIn("للرؤية الشرعية", bul_txt)

		# 3. Morning Briefing includes Hijri date & sighting note
		morn_txt = compose_morning_briefing_script(fc, UnitPreferences(), "ar")
		self.assertIn("رمضان 1447 هـ", morn_txt)
		self.assertIn("للرؤية الشرعية", morn_txt)

	def test_eclipse_local_visibility_and_48_hour_pre_eclipse_alert(self) -> None:
		by_id = {ev.id: ev for ev in ECLIPSE_CATALOG_2025_2040}

		# 1. 2025-09-07 18:11 UTC Total Lunar Eclipse:
		#    - Riyadh (24.71N, 46.67E, ~21:11 local): Moon high above horizon -> VISIBLE!
		#    - New York (40.71N, -74.00W, ~14:11 local afternoon): Moon below horizon -> NOT VISIBLE!
		lunar_2025 = by_id["2025-09-07-lunar-total"]
		vis_riyadh = evaluate_eclipse_visibility(lunar_2025, 24.7136, 46.6753, "Asia/Riyadh", 10800)
		self.assertTrue(vis_riyadh.is_visible_locally)
		self.assertGreater(vis_riyadh.body_altitude_at_peak_deg, 20.0)
		self.assertIn("21:11", vis_riyadh.peak_local_str)

		vis_ny = evaluate_eclipse_visibility(lunar_2025, 40.7128, -74.0060, "America/New_York", -14400)
		self.assertFalse(vis_ny.is_visible_locally)

		# 2. 2027-08-02 10:06 UTC Total Solar Eclipse ("Eclipse of the Century"):
		#    - Luxor/Cairo (30.04N, 31.23E): VISIBLE!
		#    - Sydney (-33.86S, 151.20E, ~20:06 night): NOT VISIBLE!
		solar_2027 = by_id["2027-08-02-solar-total"]
		vis_cairo = evaluate_eclipse_visibility(solar_2027, 30.0444, 31.2357, "Africa/Cairo", 10800)
		self.assertTrue(vis_cairo.is_visible_locally)
		vis_sydney = evaluate_eclipse_visibility(solar_2027, -33.8688, 151.2093, "Australia/Sydney", 36000)
		self.assertFalse(vis_sydney.is_visible_locally)

		# 3. 48-hour background alert fires 30h before 2027-08-02 eclipse in Cairo, NOT in Sydney, and deduplicates!
		t_minus_30h = datetime(2027, 8, 1, 4, 6, tzinfo=dt_timezone.utc)
		cairo_alerts = evaluate_eclipse_alerts(
			location_id="cairo",
			location_name="القاهرة",
			latitude=30.0444,
			longitude=31.2357,
			timezone_name="Africa/Cairo",
			utc_offset_seconds=10800,
			now_utc=t_minus_30h,
			horizon_hours=48.0,
		)
		self.assertEqual(len(cairo_alerts), 1)
		self.assertIn("كسوف شمس كلي", cairo_alerts[0].title_ar)

		sydney_alerts = evaluate_eclipse_alerts(
			location_id="sydney",
			location_name="سيدني",
			latitude=-33.8688,
			longitude=151.2093,
			timezone_name="Australia/Sydney",
			utc_offset_seconds=36000,
			now_utc=t_minus_30h,
			horizon_hours=48.0,
		)
		self.assertEqual(sydney_alerts, [])

		clock = {"t": 1000.0}
		dedup = AlertDeduplicator(cooldown_seconds=4 * 3600.0, clock=lambda: clock["t"])
		self.assertEqual(len(dedup.filter_new_or_escalated(cairo_alerts)), 1)
		clock["t"] += 6 * 3600.0  # 6 hours later (still within 48h eclipse cooldown!)
		self.assertEqual(dedup.filter_new_or_escalated(cairo_alerts), [])


class TestV18CommandLayerAndConfig(unittest.TestCase):
	def test_u_layer_shortcut_and_eclipse_alerts_default_enabled(self) -> None:
		for idents, vk in [(["kb:u"], 0x55), (["kb:ع"], 0x55)]:
			self.assertEqual(
				resolve_layer_action(SimpleNamespace(identifiers=idents, vkCode=None)),
				"historical_archive",
			)
			self.assertEqual(
				resolve_layer_action(SimpleNamespace(identifiers=["kb:unknown"], vkCode=vk)),
				"historical_archive",
			)

		store = ConfigStore(use_nvda_conf=False)
		self.assertTrue(store.eclipse_alerts_enabled)
		store.eclipse_alerts_enabled = False
		self.assertFalse(store.eclipse_alerts_enabled)


if __name__ == "__main__":
	unittest.main()
