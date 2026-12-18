# -*- coding: utf-8 -*-
"""Unit tests for weather_data: WMO codes, unit/compass conversions, speech, HTML reports, and model comparisons."""

from __future__ import annotations

import os
import sys
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if PLUGIN_PARENT not in sys.path:
	sys.path.insert(0, PLUGIN_PARENT)

from globalWeatherModels.weather_data import (  # noqa: E402
	CurrentWeather,
	DailyForecastPoint,
	ForecastReport,
	HourlyForecastPoint,
	UnitPreferences,
	WEATHER_MODELS,
	WMO_CODES,
	convert_precipitation,
	convert_pressure,
	convert_temperature,
	convert_wind_speed,
	degrees_to_compass,
	describe_wmo_code,
	format_comparison_html,
	format_comparison_text,
	format_current_speech,
	format_full_report_html,
	get_model_label,
	get_translator,
)


def _sample_report(model_id: str = "ecmwf_ifs025", temp_c: float = 25.0, precip_mm: float = 2.0, wind_kmh: float = 18.0, press_hpa: float = 1013.2) -> ForecastReport:
	return ForecastReport(
		location_name="الرياض, منطقة الرياض, السعودية",
		latitude=24.7136,
		longitude=46.6753,
		model_id=model_id,
		timezone="Asia/Riyadh",
		elevation_m=612.0,
		fetched_at="2026-12-09T10:00:00Z",
		current=CurrentWeather(
			time="2026-12-09T13:00",
			temperature_c=temp_c,
			apparent_temperature_c=temp_c - 1.0,
			humidity_pct=42.0,
			dew_point_c=11.2,
			pressure_msl_hpa=press_hpa,
			wind_speed_kmh=wind_kmh,
			wind_gusts_kmh=wind_kmh + 10.0,
			wind_direction_deg=315.0,
			cloud_cover_pct=35.0,
			precipitation_mm=precip_mm,
			rain_mm=precip_mm,
			snowfall_cm=0.0,
			visibility_m=10000.0,
			uv_index=5.4,
			weather_code=2,
		),
		hourly=[
			HourlyForecastPoint(
				time=f"2026-12-09T{h:02d}:00",
				temperature_c=temp_c + (h % 5),
				apparent_temperature_c=temp_c + (h % 5) - 0.5,
				humidity_pct=40.0,
				dew_point_c=10.0,
				precip_prob_pct=20.0,
				precipitation_mm=0.5,
				weather_code=1,
				pressure_msl_hpa=press_hpa,
				cloud_cover_pct=25.0,
				visibility_m=12000.0,
				wind_speed_kmh=wind_kmh,
				wind_gusts_kmh=wind_kmh + 6.0,
				wind_direction_deg=90.0,
				uv_index=4.0,
			)
			for h in range(24)
		]
		+ [
			HourlyForecastPoint(
				time=f"2026-12-10T{h:02d}:00",
				temperature_c=temp_c + 1.0,
				apparent_temperature_c=temp_c,
				precip_prob_pct=10.0,
				precipitation_mm=0.0,
				weather_code=0,
				pressure_msl_hpa=press_hpa,
				cloud_cover_pct=10.0,
				visibility_m=15000.0,
				wind_speed_kmh=12.0,
				wind_gusts_kmh=18.0,
				wind_direction_deg=180.0,
				uv_index=3.0,
			)
			for h in range(24)
		],
		daily=[
			DailyForecastPoint(
				date=f"2026-12-{9 + d:02d}",
				weather_code=0 if d % 2 == 0 else 61,
				temp_max_c=temp_c + 3.0,
				temp_min_c=temp_c - 8.0,
				apparent_max_c=temp_c + 2.0,
				apparent_min_c=temp_c - 9.0,
				precip_sum_mm=precip_mm * d,
				precip_prob_max_pct=30.0,
				wind_max_kmh=wind_kmh + d,
				wind_gusts_max_kmh=wind_kmh + d + 8.0,
				wind_dir_dominant_deg=45.0,
				sunrise=f"2026-12-{9 + d:02d}T06:28",
				sunset=f"2026-12-{9 + d:02d}T17:05",
				uv_index_max=6.0,
			)
			for d in range(7)
		],
	)


class TestWeatherData(unittest.TestCase):
	def test_supported_global_models(self) -> None:
		model_ids = [mid for mid, _ in WEATHER_MODELS]
		required = {
			"best_match",
			"ecmwf_ifs025",
			"gfs_global",
			"icon_global",
			"gem_global",
			"jma_seamless",
			"ukmo_seamless",
		}
		self.assertTrue(required.issubset(set(model_ids)))
		tr_ar, _ = get_translator("ar")
		self.assertIn("ECMWF", get_model_label("ecmwf_ifs025", tr_ar))
		self.assertIn("الأوروبي", get_model_label("ecmwf_ifs025", tr_ar))

	def test_all_wmo_codes_translated(self) -> None:
		tr_ar, _ = get_translator("ar")
		tr_en, _ = get_translator("en")
		for code in WMO_CODES:
			ar_desc = describe_wmo_code(code, tr_ar)
			en_desc = describe_wmo_code(code, tr_en)
			self.assertTrue(ar_desc and ar_desc != en_desc, f"WMO code {code} not localized to Arabic")
		self.assertIn("999", describe_wmo_code(999, tr_en))
		self.assertEqual(describe_wmo_code(None, tr_en), "N/A")

	def test_unit_conversions(self) -> None:
		self.assertAlmostEqual(convert_temperature(0.0, "fahrenheit"), 32.0, places=3)
		self.assertAlmostEqual(convert_temperature(100.0, "fahrenheit"), 212.0, places=3)
		self.assertAlmostEqual(convert_temperature(25.0, "celsius"), 25.0, places=3)
		self.assertIsNone(convert_temperature(None, "fahrenheit"))

		self.assertAlmostEqual(convert_wind_speed(36.0, "ms"), 10.0, places=3)
		self.assertAlmostEqual(convert_wind_speed(18.52, "kn"), 10.0, places=2)
		self.assertAlmostEqual(convert_wind_speed(100.0, "mph"), 62.1371, places=3)

		self.assertAlmostEqual(convert_pressure(1013.25, "mmhg"), 760.0, places=1)
		self.assertAlmostEqual(convert_precipitation(25.4, "inch"), 1.0, places=4)

	def test_compass_direction_conversion(self) -> None:
		tr_ar, _ = get_translator("ar")
		tr_en, _ = get_translator("en")
		self.assertEqual(degrees_to_compass(0, tr_en), "North (0°)")
		self.assertEqual(degrees_to_compass(90, tr_en), "East (90°)")
		self.assertEqual(degrees_to_compass(180, tr_en), "South (180°)")
		self.assertEqual(degrees_to_compass(315, tr_ar), "شمال غربي (315°)")
		self.assertEqual(degrees_to_compass(-45, tr_en, include_degrees=False), "Northwest")
		self.assertEqual(degrees_to_compass(None, tr_ar), "غير متاح")

	def test_spoken_weather_brief_and_detailed(self) -> None:
		report = _sample_report()
		units = UnitPreferences(temperature="celsius", wind_speed="kmh", pressure="hpa", precipitation="mm")
		brief_ar = format_current_speech(report, units, verbosity="brief", lang_preference="ar")
		self.assertIn("الرياض", brief_ar)
		self.assertIn("غائمة جزئيًا", brief_ar)
		self.assertIn("25.0 °م", brief_ar)

		detailed_en = format_current_speech(report, units, verbosity="detailed", lang_preference="en")
		self.assertIn("Dew point", detailed_en)
		self.assertIn("Sea-level pressure", detailed_en)
		self.assertIn("UV index: 5.4", detailed_en)

	def test_full_html_report_semantic_structure_and_escaping(self) -> None:
		report = _sample_report()
		report.location_name = "Test <script>alert(1)</script> Spot"
		units_48 = UnitPreferences(
			temperature="fahrenheit",
			wind_speed="mph",
			pressure="mmhg",
			precipitation="inch",
			hourly_hours=48,
		)
		html_ar = format_full_report_html(report, units_48, lang_preference="ar")
		self.assertIn('lang="ar" dir="rtl"', html_ar)
		self.assertIn("<h1>", html_ar)
		self.assertIn("<h2>", html_ar)
		self.assertIn('<th scope="col">', html_ar)
		self.assertIn('<th scope="row">', html_ar)
		self.assertIn('id="gwm-copy-btn"', html_ar)
		self.assertNotIn("<script>alert(1)</script>", html_ar)
		self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_ar)
		self.assertIn("77.0 °ف", html_ar)  # 25°C = 77°F
		# Verify 48 hourly rows + 7 daily rows + 15 current parameter rows = 70 <th scope="row">
		self.assertEqual(html_ar.count('<th scope="row">'), 15 + 48 + 7)

	def test_model_comparison_html_and_spread_calculation(self) -> None:
		r_ecmwf = _sample_report("ecmwf_ifs025", temp_c=22.0, precip_mm=5.0, wind_kmh=20.0, press_hpa=1010.0)
		r_gfs = _sample_report("gfs_global", temp_c=26.5, precip_mm=1.0, wind_kmh=12.0, press_hpa=1014.5)
		r_icon = _sample_report("icon_global", temp_c=24.0, precip_mm=2.5, wind_kmh=15.0, press_hpa=1012.0)
		units = UnitPreferences()

		comp_html = format_comparison_html([r_ecmwf, r_gfs, r_icon], units, lang_preference="ar")
		self.assertIn("مقارنة نماذج الطقس العالمية", comp_html)
		self.assertIn("ECMWF IFS", comp_html)
		self.assertIn("NOAA GFS", comp_html)
		self.assertIn("DWD ICON", comp_html)
		# Temperature spread: 26.5 - 22.0 = 4.5 °م
		self.assertIn("4.5 °م", comp_html)
		# Precipitation spread: 5.0 - 1.0 = 4.0 مم
		self.assertIn("4.0 مم", comp_html)
		# Wind spread: 20.0 - 12.0 = 8.0 كم/س
		self.assertIn("8.0 كم/س", comp_html)
		# Pressure spread: 1014.5 - 1010.0 = 4.5 هكتوباسكال
		self.assertIn("4.5 هكتوباسكال", comp_html)

		comp_text = format_comparison_text([r_ecmwf, r_gfs, r_icon], units, lang_preference="en")
		self.assertIn("4.5 °C", comp_text)
		self.assertIn("NOAA GFS (American)", comp_text)


if __name__ == "__main__":
	unittest.main()
