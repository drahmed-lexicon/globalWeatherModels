# -*- coding: utf-8 -*-
"""Comprehensive unit tests for Version 1.7.0 features:
- Track 1: Run-to-Run Diff (`run_diff.py`), 14-Day Ensembles (`ensemble_analyzer.py`), 10-Year Climate Normals (`climate_normals.py`)
- Track 2: Gemini AI Meteorological Analyst & Weather Q&A (`ai_analyst.py`) with strict grounding & silent fallback
- Track 3: Automatic Morning Briefing (`morning_briefing.py`), Travel Planner (`travel_planner.py`), Astronomy (`astronomy.py`)
- NVDA+W Command Layer (`N`, `I`, `Q`, `T`, `Y`) and ConfigStore v1.7.0 persistence.
"""

from __future__ import annotations

from datetime import date as dt_date, datetime, timezone as dt_timezone
import io
import json
import os
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
import urllib.error

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if PLUGIN_PARENT not in sys.path:
	sys.path.insert(0, PLUGIN_PARENT)

from globalWeatherModels import resolve_layer_action  # noqa: E402
from globalWeatherModels.ai_analyst import (  # noqa: E402
	API_REVISION,
	DEFAULT_ANALYST_MODEL,
	GeminiWeatherAnalyst,
	generate_smart_bulletin_with_fallback,
	normalize_gemini_text_model,
)
from globalWeatherModels.api import OpenMeteoClient  # noqa: E402
from globalWeatherModels.astronomy import (  # noqa: E402
	build_astronomy_report,
	compute_moon_ephemeris,
	compute_night_sky_score,
	compute_sun_daylight,
	format_astronomy_report_html,
)
from globalWeatherModels.climate_normals import (  # noqa: E402
	ClimateNormalsCache,
	analyze_climate_anomaly,
	compute_calendar_normals_from_archive,
	format_diff_and_climate_html,
)
from globalWeatherModels.config_store import ConfigStore, SavedLocation  # noqa: E402
from globalWeatherModels.ensemble_analyzer import (  # noqa: E402
	format_ensemble_report_html,
	parse_ensemble_payload,
	resolve_ensemble_model_id,
)
from globalWeatherModels.morning_briefing import (  # noqa: E402
	MorningBriefingManager,
	compose_morning_briefing_script,
	should_trigger_morning_briefing,
)
from globalWeatherModels.run_diff import (  # noqa: E402
	RunSnapshotStore,
	format_run_diff_bulletin_paragraph,
)
from globalWeatherModels.travel_planner import (  # noqa: E402
	CityTravelSnapshot,
	build_travel_comparison,
	fetch_city_snapshots_parallel,
	format_travel_report_html,
)
from globalWeatherModels.weather_data import (  # noqa: E402
	AirQualityHourPoint,
	AirQualityReport,
	CurrentWeather,
	DailyForecastPoint,
	ForecastReport,
	HourlyForecastPoint,
	SpatialPressureGrid,
	SynopticDataset,
	UnitPreferences,
)


def _make_sample_report(
	location_name: str = "الرياض",
	lat: float = 24.7136,
	lon: float = 46.6753,
	model_id: str = "ecmwf_ifs025",
	temp_now: float = 24.0,
	pressure_hpa: float = 1014.0,
	weather_code: int = 0,
	visibility_m: float = 20000.0,
	wind_kmh: float = 18.0,
	day0_max: float = 28.0,
	day0_min: float = 16.0,
	day0_precip: float = 0.0,
	night_cloud_pct: float = 5.0,
) -> ForecastReport:
	daily = []
	for i in range(7):
		d_str = f"2026-12-{14 + i:02d}"
		daily.append(
			DailyForecastPoint(
				date=d_str,
				weather_code=weather_code if i == 0 else 1,
				temp_max_c=day0_max + i * 0.5,
				temp_min_c=day0_min + i * 0.3,
				precip_sum_mm=day0_precip if i == 0 else (1.5 if i == 3 else 0.0),
				precip_prob_max_pct=20.0 if i != 3 else 65.0,
				wind_max_kmh=wind_kmh + 6.0,
				wind_gusts_max_kmh=wind_kmh + 14.0,
				wind_dir_dominant_deg=315.0,
				sunrise=f"{d_str}T06:30",
				sunset=f"{d_str}T17:06",
				uv_index_max=6.0,
			)
		)
	hourly = []
	for hr in range(24):
		is_day = 6 <= hr < 17
		hourly.append(
			HourlyForecastPoint(
				time=f"2026-12-14T{hr:02d}:00",
				temperature_c=temp_now - (4.0 if not is_day else 0.0),
				apparent_temperature_c=temp_now - (4.0 if not is_day else 0.0),
				humidity_pct=40.0 if is_day else 52.0,
				dew_point_c=9.0,
				pressure_msl_hpa=pressure_hpa,
				wind_speed_kmh=wind_kmh,
				wind_gusts_kmh=wind_kmh + 8.0,
				wind_direction_deg=310.0,
				cloud_cover_pct=15.0 if is_day else night_cloud_pct,
				precipitation_mm=0.0,
				precip_prob_pct=5.0,
				visibility_m=visibility_m,
				weather_code=weather_code,
				is_day=is_day,
			)
		)
	return ForecastReport(
		location_name=location_name,
		latitude=lat,
		longitude=lon,
		model_id=model_id,
		timezone="Asia/Riyadh",
		elevation_m=612.0,
		fetched_at="2026-12-14T08:00:00Z",
		current=CurrentWeather(
			time="2026-12-14T08:00",
			temperature_c=temp_now,
			apparent_temperature_c=temp_now - 0.5,
			humidity_pct=38.0,
			dew_point_c=8.5,
			pressure_msl_hpa=pressure_hpa,
			wind_speed_kmh=wind_kmh,
			wind_gusts_kmh=wind_kmh + 10.0,
			wind_direction_deg=320.0,
			cloud_cover_pct=10.0,
			precipitation_mm=0.0,
			snowfall_cm=0.0,
			visibility_m=visibility_m,
			uv_index=5.0,
			weather_code=weather_code,
			is_day=True,
		),
		hourly=hourly,
		daily=daily,
	)


class _FakeHTTPResponse:
	def __init__(self, payload_obj: object) -> None:
		self._raw = json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")

	def read(self) -> bytes:
		return self._raw

	def __enter__(self) -> "_FakeHTTPResponse":
		return self

	def __exit__(self, exc_type, exc, tb) -> None:
		return None


class TestV17RunDiff(unittest.TestCase):
	def test_run_diff_ignores_close_updates_and_minor_noise_then_detects_major_shifts(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			clock = {"t": 1_700_000_000.0}
			store = RunSnapshotStore(storage_dir=tmp_dir, clock=lambda: clock["t"])
			units = UnitPreferences()

			rep1 = _make_sample_report(day0_max=26.0, day0_precip=1.0, pressure_hpa=1016.0)
			first = store.record_and_diff(rep1, units=units)
			self.assertFalse(first.has_previous_snapshot)
			self.assertFalse(first.has_significant_changes)

			# 1 hour later (< 3h threshold) even with big change -> suppressed
			clock["t"] += 3600.0
			rep_1h = _make_sample_report(day0_max=20.0, day0_precip=15.0, pressure_hpa=1008.0)
			too_soon = store.record_and_diff(rep_1h, units=units)
			self.assertTrue(too_soon.has_previous_snapshot)
			self.assertFalse(too_soon.enough_time_elapsed)
			self.assertFalse(too_soon.has_significant_changes)

			# 6 hours after initial baseline, minor noise (+0.4°C, +0.5 mm) -> no significant changes
			clock["t"] = 1_700_000_000.0 + 6 * 3600.0
			rep_minor = _make_sample_report(day0_max=26.4, day0_precip=1.5, pressure_hpa=1015.5)
			minor_res = store.record_and_diff(rep_minor, units=units)
			self.assertTrue(minor_res.enough_time_elapsed)
			self.assertEqual(minor_res.items, [])
			self.assertIsNone(format_run_diff_bulletin_paragraph(minor_res, lang="ar"))

			# 12 hours after baseline promotion, major rain surge (+9.5 mm) and temp drop (-3.0°C)
			clock["t"] += 12 * 3600.0
			rep_major = _make_sample_report(day0_max=23.4, day0_precip=11.0, pressure_hpa=1011.0)
			major_res = store.record_and_diff(rep_major, units=units)
			self.assertTrue(major_res.has_significant_changes)
			metrics = {it.metric for it in major_res.items}
			self.assertIn("precip", metrics)
			self.assertIn("temp_max", metrics)
			self.assertIn("pressure", metrics)

			para_ar = format_run_diff_bulletin_paragraph(major_res, lang="ar")
			self.assertIsNotNone(para_ar)
			assert para_ar is not None
			self.assertIn("النموذج الأوروبي", para_ar)
			self.assertIn("9.5", para_ar)


class TestV17EnsembleAnalyzer(unittest.TestCase):
	def test_51_member_rain_probability_temperature_spread_and_confidence(self) -> None:
		dates = [f"2026-12-{14 + i:02d}" for i in range(14)]
		daily_payload: dict = {"time": dates}

		# Build 51 members:
		# - On Day 0: 38 of 51 members have >= 1.0 mm rain (~74.5% -> 75%), tight temp spread (22..24°C -> high confidence)
		# - On Day 10 (Week 2): wide temp spread (12..25°C -> 13°C spread -> low confidence)
		for m in range(51):
			suffix = "" if m == 0 else f"_member{m:02d}"
			pr_series = []
			tmax_series = []
			tmin_series = []
			wind_series = []
			for d_idx in range(14):
				if d_idx == 0:
					pr_series.append(4.5 if m < 38 else 0.1)
					tmax_series.append(22.0 + (m / 50.0) * 2.0)
					tmin_series.append(13.0 + (m / 50.0) * 1.5)
				elif d_idx >= 7:
					pr_series.append(0.0)
					tmax_series.append(12.0 + (m / 50.0) * 13.0)
					tmin_series.append(4.0 + (m / 50.0) * 9.0)
				else:
					pr_series.append(0.2)
					tmax_series.append(21.0 + (m / 50.0) * 3.0)
					tmin_series.append(11.0 + (m / 50.0) * 2.0)
				wind_series.append(18.0 + (m % 7))
			daily_payload[f"precipitation_sum{suffix}"] = pr_series
			daily_payload[f"temperature_2m_max{suffix}"] = tmax_series
			daily_payload[f"temperature_2m_min{suffix}"] = tmin_series
			daily_payload[f"wind_speed_10m_max{suffix}"] = wind_series

		payload = {"timezone": "Asia/Riyadh", "daily": daily_payload}
		report = parse_ensemble_payload(
			payload=payload,
			location_name="الرياض",
			latitude=24.7136,
			longitude=46.6753,
			ensemble_model_id="ecmwf_ifs025",
		)

		self.assertEqual(report.members_count, 51)
		self.assertEqual(len(report.days), 14)

		d0 = report.days[0]
		self.assertEqual(d0.rain_members_1mm, 38)
		self.assertAlmostEqual(d0.rain_prob_1mm_pct, (38 / 51.0) * 100.0, places=1)
		self.assertAlmostEqual(d0.tmax_min_c or 0.0, 22.0, places=1)
		self.assertAlmostEqual(d0.tmax_median_c or 0.0, 23.0, places=1)
		self.assertAlmostEqual(d0.tmax_max_c or 0.0, 24.0, places=1)
		self.assertEqual(d0.confidence, "high")

		d10 = report.days[10]
		self.assertAlmostEqual(d10.tmax_spread_c, 13.0, places=1)
		self.assertEqual(d10.confidence, "low")

		self.assertEqual(resolve_ensemble_model_id("auto", "gfs_global"), "gfs_seamless")
		self.assertEqual(resolve_ensemble_model_id("auto", "icon_global"), "icon_seamless")

		html_doc = format_ensemble_report_html(report, UnitPreferences(), lang_preference="ar")
		self.assertIn("38/51", html_doc)
		self.assertIn("<table", html_doc)


class TestV17ClimateNormals(unittest.TestCase):
	def test_ten_year_climate_anomaly_and_weekly_json_cache(self) -> None:
		# Build 10 years of historical archive records around Dec 14..20 with mean=17.0°C (max=22°C, min=12°C)
		times = []
		t_mean = []
		t_max = []
		t_min = []
		for yr in range(2016, 2026):
			for day in range(12, 23):
				times.append(f"{yr}-12-{day:02d}")
				t_mean.append(17.0)
				t_max.append(22.0)
				t_min.append(12.0)
		archive_payload = {
			"daily": {
				"time": times,
				"temperature_2m_mean": t_mean,
				"temperature_2m_max": t_max,
				"temperature_2m_min": t_min,
			}
		}

		# Forecast report with day0 max=27.3°C, min=15.3°C -> forecast mean = 21.3°C -> +4.3°C anomaly!
		fc_report = _make_sample_report(day0_max=27.3, day0_min=15.3)
		target_dates = [dp.date for dp in fc_report.daily]
		normals = compute_calendar_normals_from_archive(archive_payload, target_dates)
		self.assertIn("12-14", normals)
		self.assertEqual(normals["12-14"].years_sampled, 10)

		anom = analyze_climate_anomaly(fc_report, normals)
		self.assertAlmostEqual(anom.today_anomaly_c or 0.0, 4.3, places=1)
		self.assertEqual(anom.days[0].category, "much_warmer")

		# Verify weekly cache prevents duplicate network calls within the same ISO week
		with tempfile.TemporaryDirectory() as tmp_dir:
			calls = {"n": 0}

			def _fake_urlopen(req, timeout=15):
				calls["n"] += 1
				return _FakeHTTPResponse(archive_payload)

			client = OpenMeteoClient(urlopen_fn=_fake_urlopen)
			cache = ClimateNormalsCache(storage_dir=tmp_dir)

			res1 = client.fetch_climate_anomaly(fc_report, climate_cache=cache)
			res2 = client.fetch_climate_anomaly(fc_report, climate_cache=cache)
			self.assertEqual(calls["n"], 1, "Historical archive API must only be called once per location per week!")
			self.assertAlmostEqual(res1.today_anomaly_c or 0.0, 4.3, places=1)
			self.assertAlmostEqual(res2.today_anomaly_c or 0.0, 4.3, places=1)

			store = RunSnapshotStore(storage_dir=tmp_dir)
			diff = store.record_and_diff(fc_report)
			html_doc = format_diff_and_climate_html(fc_report, diff, res2, UnitPreferences(), "ar")
			self.assertIn("4.3", html_doc)
			self.assertIn("<table", html_doc)


class TestV17GeminiAnalystAndFallback(unittest.TestCase):
	def test_gemini_interactions_api_grounding_and_silent_fallback(self) -> None:
		rep = _make_sample_report()
		dataset = SynopticDataset(
			report=rep,
			current_hour_index=8,
			spatial_pressure=SpatialPressureGrid(
				center_hpa=1014.0,
				north_hpa=1009.0,
				south_hpa=1016.0,
				east_hpa=1015.0,
				west_hpa=1012.0,
			),
			has_upper_air=False,
		)
		units = UnitPreferences()

		# 1. Missing API key -> instant silent fallback to local bulletin_generator
		plain_fb1, html_fb1, used_ai1 = generate_smart_bulletin_with_fallback(
			dataset=dataset,
			units=units,
			lang_preference="ar",
			ai_enabled=True,
			api_key="",
		)
		self.assertFalse(used_ai1)
		self.assertIn("الرياض", plain_fb1)
		self.assertIn("<h1>", html_fb1)

		# 2. Network / HTTP failure -> instant silent fallback without raising
		def _failing_urlopen(req, timeout=20):
			raise urllib.error.URLError("Simulated offline network")

		plain_fb2, html_fb2, used_ai2 = generate_smart_bulletin_with_fallback(
			dataset=dataset,
			units=units,
			lang_preference="ar",
			ai_enabled=True,
			api_key="AIzaFakeKey123",
			ai_model="gemini-2.5-flash",  # Legacy ID auto-upgraded to gemini-3.8-flash
			urlopen_fn=_failing_urlopen,
		)
		self.assertFalse(used_ai2)
		self.assertIn("الرياض", plain_fb2)
		self.assertIn("<h2>", html_fb2)

		# 3. Successful grounded Gemini Interactions response + multi-turn Q&A
		captured_requests: list[dict] = []

		def _ok_urlopen(req, timeout=20):
			headers_low = {k.lower(): v for k, v in req.header_items()}
			body = json.loads(req.data.decode("utf-8"))
			captured_requests.append({"url": req.full_url, "headers": headers_low, "body": body})
			return _FakeHTTPResponse(
				{
					"id": f"inter_{len(captured_requests)}",
					"output_text": (
						"## الملخص العام والأجواء الراهنة\n"
						"تسود أجواء صافية في الرياض بحرارة 24.0 درجة مئوية وضغط جوي 1014.0 هكتوباسكال.\n"
						"## التحليل السينوبتيكي وأسباب الحالة وتباين النماذج\n"
						"يميل الضغط الجوي للانخفاض التدريجي شمالًا مع اتساق واضح في مسار الكتلة الهوائية."
					),
				}
			)

		self.assertEqual(normalize_gemini_text_model("gemini-2.5-flash"), DEFAULT_ANALYST_MODEL)
		plain_ai, html_ai, used_ai3 = generate_smart_bulletin_with_fallback(
			dataset=dataset,
			units=units,
			lang_preference="ar",
			ai_enabled=True,
			api_key="AIzaTestValidKey",
			ai_model="gemini-2.5-flash",
			urlopen_fn=_ok_urlopen,
		)
		self.assertTrue(used_ai3)
		self.assertEqual(captured_requests[0]["headers"]["api-revision"], API_REVISION)
		self.assertEqual(captured_requests[0]["body"]["model"], "gemini-3.8-flash")
		self.assertIn("24.0", plain_ai)
		self.assertIn("<h2>الملخص العام والأجواء الراهنة</h2>", html_ai)

		analyst = GeminiWeatherAnalyst(api_key="AIzaTestValidKey", urlopen_fn=_ok_urlopen)
		ans, iid = analyst.ask_question(
			question="هل الجو مناسب للسفر غدًا؟",
			report=rep,
			units=units,
			lang_preference="ar",
			previous_interaction_id="inter_prev_01",
		)
		self.assertEqual(iid, "inter_2")
		self.assertTrue(captured_requests[1]["body"]["store"])
		self.assertEqual(captured_requests[1]["body"]["previous_interaction_id"], "inter_prev_01")
		self.assertTrue(len(ans) > 10)


class TestV17MorningBriefing(unittest.TestCase):
	def test_morning_window_and_once_per_day_deduplication(self) -> None:
		dt_morning = datetime(2026, 12, 14, 7, 30)
		dt_afternoon = datetime(2026, 12, 14, 14, 15)

		self.assertFalse(should_trigger_morning_briefing(False, dt_morning, 5, 11, ""))
		self.assertFalse(should_trigger_morning_briefing(True, dt_afternoon, 5, 11, ""))
		self.assertTrue(should_trigger_morning_briefing(True, dt_morning, 5, 11, ""))
		self.assertFalse(should_trigger_morning_briefing(True, dt_morning, 5, 11, "2026-12-14"))
		self.assertTrue(should_trigger_morning_briefing(True, datetime(2026, 12, 15, 6, 45), 5, 11, "2026-12-14"))

		# End-to-end manager test with zero startup delay: triggers once, stamps date, refuses second run same day
		rep = _make_sample_report()
		script_ar = compose_morning_briefing_script(rep, UnitPreferences(), lang_preference="ar")
		self.assertIn("صباح الخير", script_ar)
		self.assertIn("الرياض", script_ar)

		fake_store = ConfigStore(use_nvda_conf=False)
		fake_store.replace_locations(
			[SavedLocation(id="riyadh", name="الرياض", latitude=24.71, longitude=46.67, is_default=True)]
		)
		fake_store.morning_briefing_enabled = True
		fake_store.morning_start_hour = 5
		fake_store.morning_end_hour = 11
		fake_store.morning_delivery_mode = "nvda"

		class _StubClient:
			def fetch_forecast(self, **kwargs):
				return rep

			def fetch_air_quality(self, **kwargs):
				return None

		delivered: list[tuple[str, str]] = []
		done_ev = threading.Event()

		def _on_deliver(txt: str, _r: ForecastReport, mode: str) -> None:
			delivered.append((txt, mode))
			done_ev.set()

		mgr = MorningBriefingManager(
			store=fake_store,
			client=_StubClient(),
			deliver_callback=_on_deliver,
			startup_delay_seconds=0.01,
			now_fn=lambda: dt_morning,
		)
		try:
			self.assertTrue(mgr.start_if_eligible())
			self.assertTrue(done_ev.wait(timeout=3.0))
			self.assertEqual(len(delivered), 1)
			self.assertEqual(fake_store.last_morning_briefing_date, "2026-12-14")
			# Calling again on the same day MUST return False and not repeat!
			self.assertFalse(mgr.start_if_eligible())
		finally:
			mgr.stop()


class TestV17TravelPlannerAndAstronomy(unittest.TestCase):
	def test_travel_route_temperature_contrast_fog_and_dust_advisories(self) -> None:
		orig_rep = _make_sample_report(location_name="جدة", temp_now=31.0, day0_max=33.0, day0_min=24.0)
		dest_rep = _make_sample_report(
			location_name="أبها",
			temp_now=14.0,
			day0_max=17.0,
			day0_min=8.0,
			weather_code=45,  # Fog
			visibility_m=800.0,
		)
		dusty_aq = AirQualityReport(
			location_name="أبها",
			latitude=18.21,
			longitude=42.50,
			timezone="Asia/Riyadh",
			fetched_at="2026-12-14T08:00:00Z",
			current=AirQualityHourPoint(time="2026-12-14T08:00", dust_ugm3=230.0, pm10_ugm3=240.0, us_aqi=165.0),
			hourly=[AirQualityHourPoint(time="2026-12-14T09:00", dust_ugm3=245.0)],
		)

		snaps = [
			CityTravelSnapshot(name="جدة", latitude=21.54, longitude=39.17, report=orig_rep),
			CityTravelSnapshot(name="أبها", latitude=18.21, longitude=42.50, report=dest_rep, air_quality=dusty_aq),
		]
		comp = build_travel_comparison(snaps, mode="route", units=UnitPreferences())
		joined_ar = " ".join(comp.advisories_ar)
		self.assertIn("أبرد", joined_ar)  # Clothing advice for 17°C drop
		self.assertIn("ضباب", joined_ar)  # Fog driving warning
		self.assertIn("عاصفة ترابية", joined_ar)  # >= 200 µg/m³ dust storm

		html_travel = format_travel_report_html(comp, UnitPreferences(), lang_preference="ar")
		self.assertIn("جدة", html_travel)
		self.assertIn("أبها", html_travel)
		self.assertIn("<table", html_travel)

		# Parallel city fetcher preserves order
		class _ParallelStubClient:
			def fetch_forecast(self, latitude, longitude, location_name, **kwargs):
				return orig_rep if "جدة" in location_name else dest_rep

			def fetch_air_quality(self, **kwargs):
				return dusty_aq

		locs = [
			SavedLocation(id="1", name="جدة", latitude=21.54, longitude=39.17),
			SavedLocation(id="2", name="أبها", latitude=18.21, longitude=42.50),
		]
		fetched = fetch_city_snapshots_parallel(_ParallelStubClient(), locs)
		self.assertEqual([c.name for c in fetched], [locs[0].display_name(), locs[1].display_name()])

	def test_astronomy_moon_ephemeris_daylight_and_night_sky_score(self) -> None:
		# 1. Known New Moon: 2000-01-06 18:14 UTC
		nm = compute_moon_ephemeris(datetime(2000, 1, 6, 18, 14, tzinfo=dt_timezone.utc))
		self.assertEqual(nm.phase_key, "new_moon")
		self.assertLess(nm.illumination_pct, 2.0)

		# 2. Known Full Moon: 2000-01-21 04:40 UTC
		fm = compute_moon_ephemeris(datetime(2000, 1, 21, 4, 40, tzinfo=dt_timezone.utc))
		self.assertEqual(fm.phase_key, "full_moon")
		self.assertGreater(fm.illumination_pct, 98.0)

		# 3. Known First Quarter (~2000-01-14 13:34 UTC)
		fq = compute_moon_ephemeris(datetime(2000, 1, 14, 13, 34, tzinfo=dt_timezone.utc))
		self.assertEqual(fq.phase_key, "first_quarter")
		self.assertTrue(40.0 <= fq.illumination_pct <= 60.0)

		# 4. Daylight duration (06:30 to 17:06 = 636 min = 10h 36m) & Night-Sky Score
		clear_rep = _make_sample_report(night_cloud_pct=2.0, visibility_m=24000.0)
		sun = compute_sun_daylight(clear_rep)
		self.assertEqual(sun.daylight_minutes, 10 * 60 + 36)

		dark_sky = compute_night_sky_score(clear_rep.hourly, moon_illumination_pct=3.0)
		self.assertGreaterEqual(dark_sky.score_out_of_100, 88)

		overcast_rep = _make_sample_report(night_cloud_pct=98.0, visibility_m=2000.0)
		poor_sky = compute_night_sky_score(overcast_rep.hourly, moon_illumination_pct=95.0)
		self.assertLessEqual(poor_sky.score_out_of_100, 25)

		astro = build_astronomy_report(
			clear_rep,
			reference_utc=datetime(2026, 12, 14, 20, 0, tzinfo=dt_timezone.utc),
		)
		html_astro = format_astronomy_report_html(astro, lang_preference="ar")
		self.assertIn("10 ساعة و36 دقيقة", html_astro)
		self.assertIn("<table", html_astro)


class TestV17CommandLayerAndConfig(unittest.TestCase):
	def test_new_v17_layer_shortcuts_and_config_store_fields(self) -> None:
		cases = [
			(["kb:n"], 0x4E, "ensemble_forecast"),
			(["kb:ى"], 0x4E, "ensemble_forecast"),
			(["kb:i"], 0x49, "run_diff_climate"),
			(["kb:ه"], 0x49, "run_diff_climate"),
			(["kb:q"], 0x51, "weather_qa"),
			(["kb:ض"], 0x51, "weather_qa"),
			(["kb:t"], 0x54, "travel_planner"),
			(["kb:ف"], 0x54, "travel_planner"),
			(["kb:y"], 0x59, "astronomy_report"),
			(["kb:غ"], 0x59, "astronomy_report"),
		]
		for idents, vk, expected in cases:
			g_ident = SimpleNamespace(identifiers=idents, vkCode=None)
			self.assertEqual(resolve_layer_action(g_ident), expected)
			g_vk = SimpleNamespace(identifiers=["kb:unknown"], vkCode=vk)
			self.assertEqual(resolve_layer_action(g_vk), expected)

		store = ConfigStore(use_nvda_conf=False)
		store.ensemble_model = "gfs_seamless"
		store.include_run_diff_in_bulletin = False
		store.ai_analyst_enabled = True
		store.ai_analyst_model = "gemini-4-argon"
		store.morning_briefing_enabled = True
		store.morning_start_hour = 6
		store.morning_end_hour = 10
		store.morning_delivery_mode = "narrator"

		self.assertEqual(store.ensemble_model, "gfs_seamless")
		self.assertFalse(store.include_run_diff_in_bulletin)
		self.assertTrue(store.ai_analyst_enabled)
		self.assertEqual(store.ai_analyst_model, "gemini-4-argon")
		self.assertTrue(store.morning_briefing_enabled)
		self.assertEqual(store.morning_start_hour, 6)
		self.assertEqual(store.morning_end_hour, 10)
		self.assertEqual(store.morning_delivery_mode, "narrator")


if __name__ == "__main__":
	unittest.main()
