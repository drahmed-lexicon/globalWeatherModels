# -*- coding: utf-8 -*-
"""Unit tests for v1.2.0 Broadcast Weather Bulletin (synoptic/spatial/upper-air) and 7-Day Multi-Model Outlook."""

from __future__ import annotations

import io
import json
import os
import sys
import unittest
import urllib.error
import urllib.parse

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if PLUGIN_PARENT not in sys.path:
	sys.path.insert(0, PLUGIN_PARENT)

from globalWeatherModels.api import OpenMeteoClient  # noqa: E402
from globalWeatherModels.bulletin_generator import (  # noqa: E402
	analyze_synoptic_situation,
	bearing_to_cardinal_8,
	generate_bulletin_html,
	generate_bulletin_text,
)
from globalWeatherModels.outlook_analyzer import (  # noqa: E402
	analyze_weekly_outlook,
	format_weekly_outlook_html,
	format_weekly_outlook_text,
	resolve_outlook_models,
)
from globalWeatherModels.weather_data import (  # noqa: E402
	CurrentWeather,
	DailyForecastPoint,
	ForecastReport,
	HourlyForecastPoint,
	SpatialPressureGrid,
	SynopticDataset,
	UnitPreferences,
)


class _FakeResp:
	def __init__(self, obj: object) -> None:
		self._raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")

	def read(self) -> bytes:
		return self._raw

	def __enter__(self) -> "_FakeResp":
		return self

	def __exit__(self, exc_type, exc_val, exc_tb) -> None:
		return None


def _build_synoptic_dataset(
	p_now: float = 1005.0,
	p_past_12: float = 1011.0,
	grid: SpatialPressureGrid | None = None,
	z500: float | None = 5560.0,
	t850: float | None = 4.5,
	cape: float | None = 1250.0,
) -> SynopticDataset:
	hourly = []
	for i in range(48):
		p_val = p_past_12 if i == 0 else (p_now if i == 12 else p_now - 1.5)
		hourly.append(
			HourlyForecastPoint(
				time=f"2026-12-{11 + (i // 24):02d}T{i % 24:02d}:00",
				temperature_c=15.0 + (i % 6),
				apparent_temperature_c=14.0 + (i % 6),
				humidity_pct=82.0,
				dew_point_c=13.5,
				precip_prob_pct=85.0,
				precipitation_mm=1.2 if 12 <= i <= 24 else 0.0,
				weather_code=95 if i == 16 else 63,
				pressure_msl_hpa=p_val,
				cloud_cover_pct=90.0,
				visibility_m=3500.0,
				wind_speed_kmh=42.0,
				wind_gusts_kmh=62.0,
				wind_direction_deg=290.0,
				uv_index=4.0,
				is_day=(6 <= (i % 24) < 18),
				geopotential_height_500hpa=z500,
				temperature_850hpa=t850,
				cape_jkg=cape,
			)
		)
	rep = ForecastReport(
		location_name="الإسكندرية, مصر",
		latitude=31.2001,
		longitude=29.9187,
		model_id="ecmwf_ifs025",
		timezone="Africa/Cairo",
		current=CurrentWeather(
			time="2026-12-11T12:00",
			temperature_c=17.0,
			apparent_temperature_c=15.5,
			humidity_pct=82.0,
			dew_point_c=14.0,
			pressure_msl_hpa=p_now,
			wind_speed_kmh=40.0,
			wind_gusts_kmh=58.0,
			wind_direction_deg=300.0,
			cloud_cover_pct=88.0,
			precipitation_mm=2.4,
			visibility_m=4000.0,
			uv_index=3.5,
			weather_code=95,
			is_day=True,
		),
		hourly=hourly,
	)
	return SynopticDataset(
		report=rep,
		current_hour_index=12,
		spatial_pressure=grid,
		has_upper_air=(z500 is not None or t850 is not None),
	)


class TestBroadcastBulletinAndSynoptics(unittest.TestCase):
	def test_low_pressure_northwest_center_and_upper_trough_analysis(self) -> None:
		# Pressure lowest to the North (999 hPa) and West (1000 hPa), highest South (1012) & East (1011)
		# -> Low-pressure center must resolve to the Northwest (~310°-320°)!
		grid = SpatialPressureGrid(
			center_hpa=1005.0,
			north_hpa=999.0,
			south_hpa=1012.0,
			east_hpa=1011.0,
			west_hpa=1000.0,
			step_degrees=4.0,
		)
		ds = _build_synoptic_dataset(p_now=1005.0, p_past_12=1011.5, grid=grid, z500=5540.0, t850=5.0, cape=1300.0)
		diag = analyze_synoptic_situation(ds)

		self.assertEqual(diag.system_type, "low")
		self.assertAlmostEqual(diag.pressure_tendency_12h_hpa, -6.5, places=2)
		self.assertIsNotNone(diag.low_center_bearing_deg)
		self.assertEqual(bearing_to_cardinal_8(diag.low_center_bearing_deg, "ar"), "الشمال الغربي")
		self.assertEqual(bearing_to_cardinal_8(diag.low_center_bearing_deg, "en"), "the northwest")
		self.assertEqual(diag.upper_500_regime, "trough")
		self.assertEqual(diag.air_mass_category, "cold")
		self.assertGreater(diag.pressure_gradient_hpa_100km, 1.2)

		html_ar = generate_bulletin_html(ds, UnitPreferences(), lang_preference="ar")
		self.assertIn("<h1>", html_ar)
		self.assertIn("<h2>", html_ar)
		self.assertIn("منخفض جوي سطحي", html_ar)
		self.assertIn("الشمال الغربي", html_ar)
		self.assertIn("500 هكتوباسكال", html_ar)
		self.assertIn("850 هكتوباسكال", html_ar)
		self.assertIn("CAPE", html_ar)

		text_en = generate_bulletin_text(ds, UnitPreferences(), lang_preference="en")
		self.assertIn("low-pressure system centered toward the northwest", text_en)
		self.assertIn("500 hPa trough", text_en)

	def test_missing_upper_air_fields_fallback_gracefully_in_bulletin_and_api(self) -> None:
		# 1. Bulletin generator with None for 500hPa / 850hPa / CAPE / spatial grid
		ds_no_upper = _build_synoptic_dataset(
			p_now=1022.0,
			p_past_12=1019.0,
			grid=None,
			z500=None,
			t850=None,
			cape=None,
		)
		diag = analyze_synoptic_situation(ds_no_upper)
		self.assertEqual(diag.system_type, "high")
		self.assertEqual(diag.upper_500_regime, "unavailable")
		self.assertEqual(diag.air_mass_category, "surface_inferred")

		html_ar = generate_bulletin_html(ds_no_upper, UnitPreferences(), lang_preference="ar")
		self.assertIn("مرتفع جوي", html_ar)
		self.assertNotIn("None", html_ar)

		# 2. API automatic retry when a model returns HTTP 400 on upper-air variables + 5-point spatial parsing
		request_urls: list[str] = []

		def fake_urlopen(req, timeout=15):
			url = req.full_url
			request_urls.append(url)
			parsed = urllib.parse.urlparse(url)
			qs = urllib.parse.parse_qs(parsed.query)
			# Multi-coordinate spatial query has commas in latitude
			if "," in qs.get("latitude", [""])[0]:
				return _FakeResp(
					[
						{"current": {"pressure_msl": 1019.0}},
						{"current": {"pressure_msl": 1023.0}},
						{"current": {"pressure_msl": 1015.0}},
						{"current": {"pressure_msl": 1020.0}},
						{"current": {"pressure_msl": 1018.0}},
					]
				)
			if "geopotential_height_500hPa" in qs.get("hourly", [""])[0]:
				err_fp = io.BytesIO(b'{"error": true, "reason": "Upper-air unsupported for model"}')
				http_exc = urllib.error.HTTPError(url, 400, "Bad Request", {}, err_fp)
				raise http_exc
			return _FakeResp(
				{
					"latitude": 24.71,
					"longitude": 46.67,
					"timezone": "Asia/Riyadh",
					"current": {"time": "2026-12-11T12:00", "temperature_2m": 25.0, "pressure_msl": 1019.0, "weather_code": 0},
					"hourly": {
						"time": [f"2026-12-11T{h:02d}:00" for h in range(24)],
						"temperature_2m": [24.0] * 24,
						"pressure_msl": [1019.0] * 24,
					},
					"daily": {"time": ["2026-12-11"], "weather_code": [0], "temperature_2m_max": [27.0], "temperature_2m_min": [14.0]},
				}
			)

		client = OpenMeteoClient(urlopen_fn=fake_urlopen)
		syn = client.fetch_synoptic_data(24.71, 46.67, "Riyadh", model_id="jma_seamless")
		self.assertFalse(syn.has_upper_air)
		self.assertIsNotNone(syn.spatial_pressure)
		self.assertAlmostEqual(syn.spatial_pressure.north_hpa, 1023.0)


class TestWeeklyMultiModelOutlook(unittest.TestCase):
	@staticmethod
	def _make_model_report(
		model_id: str,
		max_temps: list[float],
		precips: list[float],
		winds: list[float],
		codes: list[int],
	) -> ForecastReport:
		return ForecastReport(
			location_name="عمّان, الأردن",
			latitude=31.9539,
			longitude=35.9106,
			model_id=model_id,
			daily=[
				DailyForecastPoint(
					date=f"2026-12-{11 + i:02d}",
					weather_code=codes[i],
					temp_max_c=max_temps[i],
					temp_min_c=max_temps[i] - 9.0,
					precip_sum_mm=precips[i],
					precip_prob_max_pct=85.0 if precips[i] >= 2.0 else 10.0,
					wind_max_kmh=winds[i],
				)
				for i in range(7)
			],
		)

	def test_event_detection_and_model_consensus_levels(self) -> None:
		# Default 3 comparison models expand to 5 flagship global NWP centers
		expanded = resolve_outlook_models(["ecmwf_ifs025", "gfs_global", "icon_global"])
		self.assertEqual(len(expanded), 5)

		# Day 0 & 1: Mild dry, high agreement (20°C)
		# Day 2: Sharp cold drop (-7°C to 13°C) + unanimous heavy rain + strong wind (50 km/h) -> High/Moderate agreement
		# Day 5: Divergent rain event (ECMWF 18mm, GFS 0mm, ICON 0.5mm) + wide temp spread (11°C vs 18°C) -> Divergent!
		r_ecmwf = self._make_model_report(
			"ecmwf_ifs025",
			max_temps=[20.0, 19.5, 12.0, 13.0, 15.0, 11.5, 16.0],
			precips=[0.0, 0.0, 14.0, 1.0, 0.0, 18.0, 0.0],
			winds=[15.0, 18.0, 52.0, 22.0, 16.0, 35.0, 14.0],
			codes=[0, 1, 95, 2, 0, 65, 1],
		)
		r_gfs = self._make_model_report(
			"gfs_global",
			max_temps=[20.5, 19.0, 13.0, 13.5, 15.5, 18.0, 16.5],
			precips=[0.0, 0.0, 12.5, 0.5, 0.0, 0.0, 0.0],
			winds=[16.0, 19.0, 48.0, 20.0, 15.0, 20.0, 15.0],
			codes=[0, 1, 95, 2, 0, 1, 1],
		)
		r_icon = self._make_model_report(
			"icon_global",
			max_temps=[20.2, 19.2, 12.5, 13.2, 15.2, 15.0, 16.2],
			precips=[0.0, 0.0, 13.2, 0.8, 0.0, 0.4, 0.0],
			winds=[14.0, 17.0, 49.0, 21.0, 15.0, 22.0, 14.0],
			codes=[0, 1, 63, 2, 0, 2, 1],
		)

		outlook = analyze_weekly_outlook([r_ecmwf, r_gfs, r_icon], UnitPreferences())
		self.assertEqual(len(outlook.days), 7)

		# Day 0 consensus is high
		self.assertEqual(outlook.days[0].consensus_tier, "high")
		# Day 2 consensus is high (all 3 agree on ~12-13°C and 12.5-14mm rain!)
		self.assertEqual(outlook.days[2].consensus_tier, "high")
		# Day 5 consensus is divergent (6.5°C spread and 18mm vs 0mm rain!)
		self.assertEqual(outlook.days[5].consensus_tier, "divergent")

		event_kinds = {ev.kind for ev in outlook.events}
		self.assertIn("rain_system", event_kinds)
		self.assertIn("temp_drop", event_kinds)
		self.assertIn("wind_or_thunder", event_kinds)

		html_ar = format_weekly_outlook_html(outlook, UnitPreferences(), lang_preference="ar")
		self.assertIn("ملخص أبرز الحالات الجوية المرتقبة خلال الأسبوع", html_ar)
		self.assertIn("جدول التوقعات اليومية ومقارنة النماذج لـ 7 أيام", html_ar)
		self.assertIn("اتفاق مرتفع", html_ar)
		self.assertIn("تباين ملحوظ بين النماذج", html_ar)
		self.assertIn('<th scope="col">', html_ar)
		self.assertIn('<th scope="row">', html_ar)

		text_en = format_weekly_outlook_text(outlook, UnitPreferences(), lang_preference="en")
		self.assertIn("High Agreement", text_en)
		self.assertIn("Notable Model Divergence", text_en)


if __name__ == "__main__":
	unittest.main()
