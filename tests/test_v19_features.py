# -*- coding: utf-8 -*-
"""Comprehensive unit tests for Global Weather Models v1.9.0:
  - Fixed-width NOAA `ghcnd-stations.txt` & `ghcnd-inventory.txt` parsing (negative coords, spaces)
  - On-demand local JSON caching & Haversine nearest-station filtering
  - GHCN-Daily CSV tenths conversion, missing `-9999`/empty handling, & fallback
  - Historical Cause Reconstruction (Khamasin vs Heat Dome, Polar vs Radiative, Deep Cyclone)
  - Multi-coordinate spatial pressure fetching, Extreme Record Causes, Gemini enrichment, & pre-1940 Q&A
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from typing import Any
import unittest
import urllib.error
import urllib.parse

ADDON_PKG_DIR = os.path.join(
	os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
	"addon",
	"globalPlugins",
	"globalWeatherModels",
)
PARENT_DIR = os.path.dirname(ADDON_PKG_DIR)
if PARENT_DIR not in sys.path:
	sys.path.insert(0, PARENT_DIR)

from globalWeatherModels.ai_analyst import (  # noqa: E402
	build_grounding_context,
	enrich_historical_day_cause_with_fallback,
	resolve_historical_context_for_question,
)
from globalWeatherModels.api import OpenMeteoClient  # noqa: E402
from globalWeatherModels.ghcn_client import (  # noqa: E402
	GhcnDailyClient,
	GhcnNoDataError,
	GhcnStationIndex,
	haversine_km,
	parse_ghcn_csv_for_date,
	parse_ghcnd_inventory_text,
	parse_ghcnd_station_line,
	parse_ghcnd_stations_text,
)
from globalWeatherModels.historical_records import (  # noqa: E402
	ExtremeRecordsCache,
	HistoricalDayReport,
	HistoricalHourRecord,
	analyze_historical_cause,
	detect_historical_query_intent,
	format_extreme_records_html,
	format_historical_day_html,
	format_historical_day_narration,
	normalize_historical_date_input,
)
from globalWeatherModels.weather_data import (  # noqa: E402
	CurrentWeather,
	ForecastReport,
	SpatialPressureGrid,
	UnitPreferences,
)


class _FakeHttpResponse:
	def __init__(self, body: Any) -> None:
		if isinstance(body, (dict, list)):
			self._data = json.dumps(body).encode("utf-8")
		elif isinstance(body, bytes):
			self._data = body
		else:
			self._data = str(body).encode("utf-8")

	def read(self) -> bytes:
		return self._data

	def __enter__(self) -> "_FakeHttpResponse":
		return self

	def __exit__(self, *args: object) -> None:
		return None


def _fmt_station_line(
	sid: str,
	lat: float,
	lon: float,
	elev: float,
	state: str,
	name: str,
) -> str:
	"""Constructs an exact official NOAA fixed-width `ghcnd-stations.txt` record."""
	return f"{sid:<11} {lat:8.4f} {lon:9.4f} {elev:6.1f} {state:<2} {name:<30}"


def _fmt_inv_line(sid: str, lat: float, lon: float, elem: str, y1: int, y2: int) -> str:
	return f"{sid:<11} {lat:8.4f} {lon:9.4f} {elem:<4} {y1:4d} {y2:4d}"


class TestV19GhcnFixedWidthAndCsv(unittest.TestCase):
	def test_fixed_width_station_parsing_negative_coords_and_names_with_spaces(self) -> None:
		line_cairo = _fmt_station_line("EGM00062366", 30.0800, 31.2800, 34.0, "", "CAIRO ABBASSIA OBS")
		line_neg = _fmt_station_line("AR000875850", -34.5833, -58.4167, -999.9, "", "BUENOS AIRES OBSERVATORIO")
		line_uk = _fmt_station_line("UKE00105915", 51.4778, -0.0014, 46.2, "LN", "GREENWICH ROYAL OBSERVATORY")

		st_c = parse_ghcnd_station_line(line_cairo)
		self.assertIsNotNone(st_c)
		assert st_c is not None
		self.assertEqual(st_c.station_id, "EGM00062366")
		self.assertAlmostEqual(st_c.latitude, 30.08, places=4)
		self.assertAlmostEqual(st_c.longitude, 31.28, places=4)
		self.assertEqual(st_c.elevation_m, 34.0)
		self.assertEqual(st_c.name, "CAIRO ABBASSIA OBS")

		st_neg = parse_ghcnd_station_line(line_neg)
		self.assertIsNotNone(st_neg)
		assert st_neg is not None
		self.assertEqual(st_neg.station_id, "AR000875850")
		self.assertAlmostEqual(st_neg.latitude, -34.5833, places=4)
		self.assertAlmostEqual(st_neg.longitude, -58.4167, places=4)
		self.assertIsNone(st_neg.elevation_m)  # -999.9 treated as missing
		self.assertEqual(st_neg.name, "BUENOS AIRES OBSERVATORIO")

		st_uk = parse_ghcnd_station_line(line_uk)
		self.assertIsNotNone(st_uk)
		assert st_uk is not None
		self.assertAlmostEqual(st_uk.longitude, -0.0014, places=4)
		self.assertEqual(st_uk.state, "LN")
		self.assertEqual(st_uk.name, "GREENWICH ROYAL OBSERVATORY")

		all_st = parse_ghcnd_stations_text("\n".join([line_cairo, line_neg, "SHORT", line_uk]))
		self.assertEqual(len(all_st), 3)

		inv_txt = "\n".join(
			[
				_fmt_inv_line("EGM00062366", 30.08, 31.28, "TMAX", 1905, 1985),
				_fmt_inv_line("EGM00062366", 30.08, 31.28, "PRCP", 1900, 1990),
				_fmt_inv_line("AR000875850", -34.5833, -58.4167, "TMIN", 1908, 2020),
			]
		)
		cov = parse_ghcnd_inventory_text(inv_txt)
		self.assertEqual(cov["EGM00062366"], (1900, 1990))
		self.assertEqual(cov["AR000875850"], (1908, 2020))

	def test_ghcn_csv_tenths_conversion_and_missing_values(self) -> None:
		csv_body = (
			"STATION,DATE,LATITUDE,LONGITUDE,ELEVATION,NAME,PRCP,SNOW,SNWD,TMAX,TMIN,TAVG\n"
			"EGM00062366,1925-07-14,30.08,31.28,34.0,CAIRO ABBASSIA,0,,,370,220,\n"
			"EGM00062366,1925-07-15,30.08,31.28,34.0,CAIRO ABBASSIA,125,0,,392,248,\n"
			"UKE00105915,1910-01-20,51.47,-0.00,46.0,GREENWICH,45,35,60,-12,-9999,\n"
			"UKE00105915,1910-01-21,51.47,-0.00,46.0,GREENWICH,,,,,,\n"
		)
		row_cairo = parse_ghcn_csv_for_date(csv_body, "1925-07-15")
		self.assertIsNotNone(row_cairo)
		assert row_cairo is not None
		self.assertAlmostEqual(row_cairo["temp_max_c"] or 0.0, 39.2, places=1)
		self.assertAlmostEqual(row_cairo["temp_min_c"] or 0.0, 24.8, places=1)
		self.assertAlmostEqual(row_cairo["temp_mean_c"] or 0.0, 32.0, places=1)
		self.assertAlmostEqual(row_cairo["precip_sum_mm"] or 0.0, 12.5, places=1)

		row_uk = parse_ghcn_csv_for_date(csv_body, "1910-01-20")
		self.assertIsNotNone(row_uk)
		assert row_uk is not None
		self.assertAlmostEqual(row_uk["temp_max_c"] or 0.0, -1.2, places=1)
		self.assertIsNone(row_uk["temp_min_c"])  # -9999 ignored
		self.assertAlmostEqual(row_uk["precip_sum_mm"] or 0.0, 4.5, places=1)
		self.assertAlmostEqual(row_uk["snowfall_mm"] or 0.0, 35.0, places=1)  # whole mm, NOT /10
		self.assertAlmostEqual(row_uk["snow_depth_mm"] or 0.0, 60.0, places=1)

		# Completely empty observation row -> None
		self.assertIsNone(parse_ghcn_csv_for_date(csv_body, "1910-01-21"))

	def test_ghcn_on_demand_cache_nearest_station_fallback_and_report_formatting(self) -> None:
		stations_txt = "\n".join(
			[
				# Nearest (~4 km) but only operated starting 1955 -> excluded for 1925 & 1898
				_fmt_station_line("EGMODERN055", 30.0500, 31.2400, 25.0, "", "CAIRO AIRPORT MODERN"),
				# Second (~7 km) operated 1915..1950, simulate 404 CSV in 1925 -> triggers fallback
				_fmt_station_line("EGMISS01925", 30.0600, 31.2600, 30.0, "", "HELIOPOLIS OLD OBS"),
				# Third (~18 km) operated 1900..1995 and has 1925 CSV observation
				_fmt_station_line("EGM00062366", 30.1800, 31.3200, 34.0, "", "CAIRO ABBASSIA OBS"),
			]
		)
		inv_txt = "\n".join(
			[
				_fmt_inv_line("EGMODERN055", 30.05, 31.24, "TMAX", 1955, 2025),
				_fmt_inv_line("EGMISS01925", 30.06, 31.26, "TMAX", 1915, 1950),
				_fmt_inv_line("EGM00062366", 30.18, 31.32, "TMAX", 1900, 1995),
			]
		)
		csv_abbassia = (
			"STATION,DATE,PRCP,TMAX,TMIN\n"
			"EGM00062366,1925-07-15,0,415,254\n"
		)

		calls: list[str] = []

		def _urlopen_mock(req, timeout=25):
			url = req.full_url
			calls.append(url)
			if url.endswith("ghcnd-stations.txt"):
				return _FakeHttpResponse(stations_txt)
			if url.endswith("ghcnd-inventory.txt"):
				return _FakeHttpResponse(inv_txt)
			if "EGMISS01925.csv" in url:
				raise urllib.error.HTTPError(url, 404, "Not Found", hdrs=None, fp=None)  # type: ignore[arg-type]
			if "EGM00062366.csv" in url:
				return _FakeHttpResponse(csv_abbassia)
			raise AssertionError(f"Unexpected URL: {url}")

		with tempfile.TemporaryDirectory() as tmp_dir:
			statuses: list[str] = []
			client = GhcnDailyClient(storage_dir=tmp_dir, urlopen_fn=_urlopen_mock)
			rep = client.fetch_pre1940_day(
				latitude=30.0444,
				longitude=31.2357,
				location_name="القاهرة",
				target_date="1925-07-15",
				on_status=statuses.append,
			)
			self.assertIn("preparing_ghcn_index", statuses)
			self.assertTrue(os.path.isfile(os.path.join(tmp_dir, GhcnStationIndex.FILENAME)))
			self.assertEqual(rep.data_source, "ghcn_daily")
			self.assertEqual(rep.station_id, "EGM00062366")
			self.assertEqual(rep.station_name, "CAIRO ABBASSIA OBS")
			self.assertAlmostEqual(
				rep.station_distance_km or 0.0,
				round(haversine_km(30.0444, 31.2357, 30.18, 31.32), 1),
				places=1,
			)
			self.assertAlmostEqual(rep.temp_max_c or 0.0, 41.5, places=1)
			self.assertAlmostEqual(rep.temp_min_c or 0.0, 25.4, places=1)

			html_doc = format_historical_day_html(rep, UnitPreferences(), "ar")
			self.assertIn("CAIRO ABBASSIA OBS", html_doc)
			self.assertIn("NOAA GHCN-Daily", html_doc)
			self.assertIn("1925-07-15", html_doc)

			narr = format_historical_day_narration(rep, UnitPreferences(), "en")
			self.assertIn("CAIRO ABBASSIA OBS", narr)
			self.assertIn("41.5", narr)

			# Second client sharing disk cache must NOT re-download ghcnd-stations.txt
			calls.clear()
			client2 = GhcnDailyClient(storage_dir=tmp_dir, urlopen_fn=_urlopen_mock)
			statuses2: list[str] = []
			rep2 = client2.fetch_pre1940_day(
				latitude=30.0444,
				longitude=31.2357,
				location_name="القاهرة",
				target_date="1925-07-15",
				on_status=statuses2.append,
			)
			self.assertEqual(statuses2, [])
			self.assertFalse(any("ghcnd-stations.txt" in u for u in calls))
			self.assertEqual(rep2.station_id, "EGM00062366")

			# Missing date in all stations raises GhcnNoDataError cleanly
			with self.assertRaises(GhcnNoDataError):
				client2.fetch_pre1940_day(
					latitude=30.0444,
					longitude=31.2357,
					location_name="القاهرة",
					target_date="1898-02-10",
				)


class TestV19HistoricalCauseReconstruction(unittest.TestCase):
	def _build_hourly(
		self,
		wind_dir: float,
		wind_spd: float,
		gusts: float,
		press_start: float,
		press_end: float,
		dew: float,
		cl_low: float,
		cl_mid: float,
		rad_peak: float,
		temp: float,
	) -> list[HistoricalHourRecord]:
		out: list[HistoricalHourRecord] = []
		for hr in range(24):
			p = press_start + (press_end - press_start) * (hr / 23.0)
			rad = rad_peak if 10 <= hr <= 15 else 0.0
			out.append(
				HistoricalHourRecord(
					time=f"1990-05-01T{hr:02d}:00",
					temperature_c=temp,
					humidity_pct=20.0 if (temp - dew) >= 18 else 82.0,
					dew_point_c=dew,
					pressure_msl_hpa=p,
					precipitation_mm=0.0,
					wind_speed_kmh=wind_spd,
					wind_gusts_kmh=gusts,
					wind_direction_deg=wind_dir,
					cloud_cover_low_pct=cl_low,
					cloud_cover_mid_pct=cl_mid,
					cloud_cover_high_pct=10.0,
					shortwave_radiation_wm2=rad,
					weather_code=0,
				)
			)
		return out

	def test_heatwave_khamasin_vs_heat_dome_and_coldwave_polar_vs_radiative(self) -> None:
		# 1A. Heatwave: Khamasin hot dry desert advection + low pressure to west
		rep_khamasin = HistoricalDayReport(
			location_name="القاهرة",
			latitude=30.04,
			longitude=31.23,
			timezone="Africa/Cairo",
			date="1998-05-05",
			weather_code=0,
			temp_max_c=44.5,
			temp_min_c=27.0,
			temp_mean_c=36.0,
			precip_sum_mm=0.0,
			wind_max_kmh=34.0,
			wind_gusts_max_kmh=52.0,
			wind_dir_dominant_deg=175.0,
			pressure_mean_hpa=1007.5,
			pressure_min_hpa=1005.8,
			pressure_max_hpa=1010.2,
			humidity_mean_pct=15.0,
			hourly=self._build_hourly(
				wind_dir=175.0, wind_spd=24.0, gusts=52.0,
				press_start=1010.0, press_end=1006.0, dew=6.0,
				cl_low=5.0, cl_mid=10.0, rad_peak=820.0, temp=36.0,
			),
		)
		grid_west_low = SpatialPressureGrid(
			center_hpa=1007.5, north_hpa=1010.0, south_hpa=1008.0, east_hpa=1012.0, west_hpa=1003.5
		)
		ca_kham = analyze_historical_cause(rep_khamasin, spatial_pressure=grid_west_low, prev_day_pressure_mean_hpa=1013.0)
		self.assertEqual(ca_kham.event_category, "heatwave")
		self.assertEqual(ca_kham.mechanism_code, "khamasin_desert_advection")
		self.assertIn("خماسين", ca_kham.headline_ar)

		# 1B. Heatwave: Persistent Heat Dome (High pressure, stagnant air, clear skies, high solar radiation)
		rep_dome = HistoricalDayReport(
			location_name="بغداد",
			latitude=33.31,
			longitude=44.36,
			timezone="Asia/Baghdad",
			date="2020-07-28",
			weather_code=0,
			temp_max_c=49.0,
			temp_min_c=32.0,
			temp_mean_c=40.5,
			precip_sum_mm=0.0,
			wind_max_kmh=10.0,
			wind_gusts_max_kmh=16.0,
			wind_dir_dominant_deg=290.0,
			pressure_mean_hpa=1020.0,
			pressure_min_hpa=1019.0,
			pressure_max_hpa=1021.5,
			humidity_mean_pct=18.0,
			hourly=self._build_hourly(
				wind_dir=290.0, wind_spd=7.0, gusts=16.0,
				press_start=1019.5, press_end=1020.5, dew=10.0,
				cl_low=0.0, cl_mid=0.0, rad_peak=950.0, temp=40.5,
			),
		)
		ca_dome = analyze_historical_cause(rep_dome, prev_day_pressure_mean_hpa=1018.5)
		self.assertEqual(ca_dome.event_category, "heatwave")
		self.assertEqual(ca_dome.mechanism_code, "heat_dome_subsidence")
		self.assertIn("قبة حرارية", ca_dome.headline_ar)

		# 2A. Cold wave: Polar/Continental Advection (Northerly strong dry flow)
		rep_polar = HistoricalDayReport(
			location_name="عمّان",
			latitude=31.95,
			longitude=35.91,
			timezone="Asia/Amman",
			date="1992-02-25",
			weather_code=2,
			temp_max_c=3.0,
			temp_min_c=-4.5,
			temp_mean_c=-0.5,
			precip_sum_mm=0.0,
			wind_max_kmh=32.0,
			wind_gusts_max_kmh=48.0,
			wind_dir_dominant_deg=15.0,
			pressure_mean_hpa=1024.0,
			pressure_min_hpa=1022.0,
			pressure_max_hpa=1026.0,
			humidity_mean_pct=45.0,
			hourly=self._build_hourly(
				wind_dir=15.0, wind_spd=24.0, gusts=48.0,
				press_start=1022.0, press_end=1025.0, dew=-9.0,
				cl_low=35.0, cl_mid=40.0, rad_peak=350.0, temp=-0.5,
			),
		)
		ca_polar = analyze_historical_cause(rep_polar)
		self.assertEqual(ca_polar.event_category, "cold_wave")
		self.assertEqual(ca_polar.mechanism_code, "polar_continental_advection")

		# 2B. Cold wave: Nocturnal Radiative Cooling (clear + calm winds + stable high)
		rep_rad = HistoricalDayReport(
			location_name="تورونتو",
			latitude=43.65,
			longitude=-79.38,
			timezone="America/Toronto",
			date="1994-01-19",
			weather_code=0,
			temp_max_c=-5.0,
			temp_min_c=-19.0,
			temp_mean_c=-12.0,
			precip_sum_mm=0.0,
			wind_max_kmh=8.0,
			wind_gusts_max_kmh=12.0,
			wind_dir_dominant_deg=260.0,
			pressure_mean_hpa=1025.0,
			pressure_min_hpa=1024.0,
			pressure_max_hpa=1026.0,
			humidity_mean_pct=60.0,
			hourly=self._build_hourly(
				wind_dir=260.0, wind_spd=5.0, gusts=12.0,
				press_start=1024.5, press_end=1025.5, dew=-18.0,
				cl_low=5.0, cl_mid=5.0, rad_peak=260.0, temp=-12.0,
			),
		)
		ca_rad = analyze_historical_cause(rep_rad)
		self.assertEqual(ca_rad.event_category, "cold_wave")
		self.assertEqual(ca_rad.mechanism_code, "radiative_night_cooling")
		self.assertIn("تبريد إشعاعي", ca_rad.headline_ar)

	def test_rainstorm_deep_cyclone_spatial_pressure_api_and_gemini_enrichment(self) -> None:
		# Mock Open-Meteo archive single-day + 5-point previous-day/target-day spatial pressure + Gemini
		prev_times = [f"1994-11-01T{h:02d}:00" for h in range(24)]
		targ_times = [f"1994-11-02T{h:02d}:00" for h in range(24)]
		both_times = prev_times + targ_times

		day_payload = {
			"latitude": 31.2,
			"longitude": 29.9,
			"timezone": "Africa/Cairo",
			"daily": {
				"time": ["1994-11-02"],
				"weather_code": [95],
				"temperature_2m_max": [21.0],
				"temperature_2m_min": [14.0],
				"temperature_2m_mean": [17.5],
				"precipitation_sum": [68.4],
				"wind_speed_10m_max": [46.0],
				"wind_gusts_10m_max": [72.0],
				"wind_direction_10m_dominant": [300.0],
			},
			"hourly": {
				"time": targ_times,
				"temperature_2m": [17.5] * 24,
				"relative_humidity_2m": [88.0] * 24,
				"dew_point_2m": [15.5] * 24,
				"pressure_msl": [1004.0 - (0.2 * h) for h in range(24)],
				"precipitation": [2.85] * 24,
				"wind_speed_10m": [38.0] * 24,
				"wind_gusts_10m": [72.0] * 24,
				"wind_direction_10m": [300.0] * 24,
				"cloud_cover_low": [88.0] * 24,
				"cloud_cover_mid": [92.0] * 24,
				"cloud_cover_high": [65.0] * 24,
				"shortwave_radiation": [120.0] * 24,
				"weather_code": [95] * 24,
			},
		}
		# 5-point multi-coord response showing NW low pressure center (North & West much lower than South & East)
		spatial_list = [
			{"hourly": {"time": both_times, "pressure_msl": [1014.0] * 24 + [1002.0] * 24}},  # center
			{"hourly": {"time": both_times, "pressure_msl": [1012.0] * 24 + [996.0] * 24}},   # north (lower)
			{"hourly": {"time": both_times, "pressure_msl": [1016.0] * 24 + [1009.0] * 24}},  # south (higher)
			{"hourly": {"time": both_times, "pressure_msl": [1015.0] * 24 + [1008.0] * 24}},  # east (higher)
			{"hourly": {"time": both_times, "pressure_msl": [1011.0] * 24 + [995.0] * 24}},   # west (lower -> Low in NW!)
		]

		def _router(req, timeout=20):
			qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
			if "," in qs.get("latitude", [""])[0]:
				return _FakeHttpResponse(spatial_list)
			if qs.get("start_date") == ["1994-11-02"]:
				return _FakeHttpResponse(day_payload)
			return _FakeHttpResponse({"daily": {"time": []}})

		client = OpenMeteoClient(urlopen_fn=_router)
		rep = client.fetch_historical_day(
			latitude=31.2,
			longitude=29.9,
			location_name="الإسكندرية",
			target_date="1994-11-02",
			timezone="Africa/Cairo",
			include_cause=True,
		)
		self.assertIsNotNone(rep.cause_analysis)
		assert rep.cause_analysis is not None
		self.assertEqual(rep.cause_analysis.event_category, "rainstorm")
		self.assertEqual(rep.cause_analysis.mechanism_code, "deep_cyclone_frontal_rain")
		self.assertLess(rep.cause_analysis.diagnostics.pressure_change_24h_hpa or 0.0, -5.0)
		self.assertEqual(rep.cause_analysis.diagnostics.low_center_direction_ar, "الشمال الغربي")

		# Optional Gemini cause enrichment + silent fallback
		ok = enrich_historical_day_cause_with_fallback(
			report=rep,
			units=UnitPreferences(),
			lang_preference="ar",
			ai_enabled=True,
			api_key="test-key",
			urlopen_fn=lambda req, timeout=22: _FakeHttpResponse(
				{"id": "int-1", "output_text": "تعمق منخفض جوي فوق البحر المتوسط تزامن مع تدفق رطوبة مدارية واضحة."}
			),
		)
		self.assertTrue(ok)
		self.assertIn("منخفض جوي", rep.ai_cause_narrative or "")

		html_doc = format_historical_day_html(rep, UnitPreferences(), "ar")
		self.assertIn("التحليل السببي للحالة الجوية", html_doc)
		self.assertIn("Gemini", html_doc)
		self.assertIn("الشمال الغربي", html_doc)


class TestV19ExtremeCausesAndPre1940Qa(unittest.TestCase):
	def test_extreme_records_top_causes_cache_persistence_and_pre1940_qa_grounding(self) -> None:
		archive_payload = {
			"daily": {
				"time": ["1985-01-10", "1998-06-15", "2003-11-20"],
				"temperature_2m_max": [14.0, 46.2, 22.0],
				"temperature_2m_min": [-2.5, 29.0, 12.0],
				"precipitation_sum": [0.0, 0.0, 74.5],
				"wind_gusts_10m_max": [20.0, 45.0, 68.0],
				"wind_speed_10m_max": [14.0, 30.0, 44.0],
			}
		}

		def _day_payload_for(d: str) -> dict:
			if d == "1998-06-15":
				return {
					"daily": {"time": [d], "temperature_2m_max": [46.2], "temperature_2m_min": [29.0], "precipitation_sum": [0.0], "wind_speed_10m_max": [30.0], "wind_gusts_10m_max": [45.0], "wind_direction_10m_dominant": [170.0], "weather_code": [0]},
					"hourly": {"time": [f"{d}T{h:02d}:00" for h in range(24)], "temperature_2m": [38.0] * 24, "dew_point_2m": [7.0] * 24, "pressure_msl": [1008.0] * 24, "wind_speed_10m": [25.0] * 24, "wind_gusts_10m": [45.0] * 24, "wind_direction_10m": [170.0] * 24, "cloud_cover_low": [2.0] * 24, "shortwave_radiation": [890.0] * 24},
				}
			if d == "1985-01-10":
				return {
					"daily": {"time": [d], "temperature_2m_max": [14.0], "temperature_2m_min": [-2.5], "precipitation_sum": [0.0], "wind_speed_10m_max": [8.0], "wind_gusts_10m_max": [12.0], "wind_direction_10m_dominant": [300.0], "weather_code": [0]},
					"hourly": {"time": [f"{d}T{h:02d}:00" for h in range(24)], "temperature_2m": [4.0] * 24, "dew_point_2m": [-5.0] * 24, "pressure_msl": [1024.0] * 24, "wind_speed_10m": [6.0] * 24, "wind_gusts_10m": [12.0] * 24, "wind_direction_10m": [300.0] * 24, "cloud_cover_low": [5.0] * 24, "cloud_cover_mid": [5.0] * 24},
				}
			return {
				"daily": {"time": [d], "temperature_2m_max": [22.0], "temperature_2m_min": [12.0], "precipitation_sum": [74.5], "wind_speed_10m_max": [44.0], "wind_gusts_10m_max": [68.0], "wind_direction_10m_dominant": [290.0], "weather_code": [95]},
				"hourly": {"time": [f"{d}T{h:02d}:00" for h in range(24)], "temperature_2m": [16.0] * 24, "relative_humidity_2m": [90.0] * 24, "dew_point_2m": [14.5] * 24, "pressure_msl": [1006.0] * 24, "precipitation": [3.1] * 24, "wind_speed_10m": [36.0] * 24, "wind_gusts_10m": [68.0] * 24, "wind_direction_10m": [290.0] * 24, "cloud_cover_low": [85.0] * 24},
			}

		def _router(req, timeout=20):
			qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
			if "," in qs.get("latitude", [""])[0]:
				return _FakeHttpResponse({"error": True, "reason": "skip spatial in compact test"})
			sd = qs.get("start_date", [""])[0]
			ed = qs.get("end_date", [""])[0]
			if sd == "1940-01-01":
				return _FakeHttpResponse(archive_payload)
			if sd == ed and sd in ("1998-06-15", "1985-01-10", "2003-11-20"):
				return _FakeHttpResponse(_day_payload_for(sd))
			return _FakeHttpResponse({"daily": {"time": []}})

		with tempfile.TemporaryDirectory() as tmp_dir:
			cache = ExtremeRecordsCache(storage_dir=tmp_dir)
			client = OpenMeteoClient(urlopen_fn=_router)
			records = client.fetch_city_extreme_records(
				latitude=30.04,
				longitude=31.23,
				location_name="القاهرة",
				extreme_cache=cache,
				include_top_causes=True,
			)
			self.assertIn("hottest", records.top_record_causes)
			self.assertIn("coldest", records.top_record_causes)
			self.assertIn("wettest", records.top_record_causes)
			self.assertEqual(records.top_record_causes["hottest"].mechanism_code, "khamasin_desert_advection")
			self.assertEqual(records.top_record_causes["coldest"].mechanism_code, "radiative_night_cooling")
			self.assertEqual(records.top_record_causes["wettest"].mechanism_code, "deep_cyclone_frontal_rain")

			# Verify reload from permanent JSON preserves top_record_causes
			reloaded = ExtremeRecordsCache(storage_dir=tmp_dir).get(30.04, 31.23)
			self.assertIsNotNone(reloaded)
			assert reloaded is not None
			self.assertEqual(reloaded.top_record_causes["wettest"].mechanism_code, "deep_cyclone_frontal_rain")

			html_ext = format_extreme_records_html(reloaded, UnitPreferences(), "ar")
			self.assertIn("التحليل السببي لأبرز الحالات القياسية", html_ext)

			# Pre-1940 intent detection + Q&A routing into GhcnDailyClient
			dt_1925 = normalize_historical_date_input("1925-07-15", allow_pre_1940=True)
			self.assertEqual(dt_1925.year, 1925)
			intent_1925 = detect_historical_query_intent("كيف كان طقس القاهرة يوم 15 يوليو 1925؟")
			self.assertEqual(intent_1925.target_date, "1925-07-15")
			self.assertTrue(intent_1925.is_pre_1940)

			stations_txt = _fmt_station_line("EGM00062366", 30.08, 31.28, 34.0, "", "CAIRO ABBASSIA OBS")
			inv_txt = _fmt_inv_line("EGM00062366", 30.08, 31.28, "TMAX", 1900, 1995)
			csv_txt = "STATION,DATE,PRCP,TMAX,TMIN\nEGM00062366,1925-07-15,0,402,241\n"

			def _ghcn_http(req, timeout=25):
				u = req.full_url
				if u.endswith("ghcnd-stations.txt"):
					return _FakeHttpResponse(stations_txt)
				if u.endswith("ghcnd-inventory.txt"):
					return _FakeHttpResponse(inv_txt)
				return _FakeHttpResponse(csv_txt)

			ghcn = GhcnDailyClient(storage_dir=tmp_dir, urlopen_fn=_ghcn_http)
			hist_day, _ext = resolve_historical_context_for_question(
				question="كيف كان طقس القاهرة يوم 15 يوليو 1925؟",
				client=client,
				latitude=30.0444,
				longitude=31.2357,
				location_name="القاهرة",
				ghcn_client=ghcn,
			)
			self.assertIsNotNone(hist_day)
			assert hist_day is not None
			self.assertEqual(hist_day.data_source, "ghcn_daily")
			self.assertAlmostEqual(hist_day.temp_max_c or 0.0, 40.2, places=1)

			live_rep = ForecastReport(
				location_name="القاهرة",
				latitude=30.0444,
				longitude=31.2357,
				model_id="best_match",
				timezone="Africa/Cairo",
				elevation_m=23.0,
				fetched_at="2026-12-14T12:00:00Z",
				current=CurrentWeather(time="2026-12-14T12:00", temperature_c=21.0, weather_code=0),
			)
			ctx = build_grounding_context(
				report=live_rep,
				units=UnitPreferences(),
				lang_preference="ar",
				historical_day=hist_day,
			)
			self.assertEqual(ctx["historical_day_reanalysis"]["data_source"], "ghcn_daily")
			self.assertEqual(ctx["historical_day_reanalysis"]["station_name"], "CAIRO ABBASSIA OBS")

	def test_extreme_records_end_date_lag_retry_and_chunked_fallback(self) -> None:
		# 1. End-date lag error ('out of allowed range ... to YYYY-MM-DD') retries safely
		seen_end_dates: list[str] = []

		def _urlopen_end_lag(req, timeout=45):
			qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
			ed = qs.get("end_date", [""])[0]
			seen_end_dates.append(ed)
			if len(seen_end_dates) == 1:
				body = json.dumps({"error": True, "reason": "Parameter 'end_date' is out of allowed range from 1940-01-01 to 2026-12-01."}).encode("utf-8")
				raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", None, io.BytesIO(body))
			return _FakeHttpResponse(
				{
					"daily": {
						"time": ["1998-06-15", "1985-01-10"],
						"temperature_2m_max": [46.2, 13.0],
						"temperature_2m_min": [27.0, 2.1],
						"precipitation_sum": [0.0, 12.0],
						"wind_gusts_10m_max": [55.0, 40.0],
						"wind_speed_10m_max": [38.0, 26.0],
					}
				}
			)

		c1 = OpenMeteoClient(urlopen_fn=_urlopen_end_lag)
		rec1 = c1.fetch_city_extreme_records(30.04, 31.23, "Cairo")
		self.assertEqual(len(seen_end_dates), 2)
		self.assertEqual(seen_end_dates[1], "2026-12-01")
		self.assertAlmostEqual(rec1.hottest_days[0].value, 46.2)

		# 2. HTTP 429 on full 86-year query triggers sequential ~22-year chunks & merges Top-5 accurately
		chunk_calls: list[tuple[str, str]] = []

		def _urlopen_chunked(req, timeout=45):
			qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
			sd = qs.get("start_date", [""])[0]
			ed = qs.get("end_date", [""])[0]
			chunk_calls.append((sd, ed))
			if sd == "1940-01-01" and int(ed[:4]) >= 2000:
				raise urllib.error.HTTPError(
					req.full_url,
					429,
					"Too Many Requests",
					None,
					io.BytesIO(b'{"error":true,"reason":"Minutely API request limit exceeded"}'),
				)
			yr = sd[:4]
			if yr == "1940":
				return _FakeHttpResponse(
					{
						"daily": {
							"time": ["1951-08-05"],
							"temperature_2m_max": [44.0],
							"temperature_2m_min": [25.0],
							"precipitation_sum": [0.0],
							"wind_gusts_10m_max": [30.0],
							"wind_speed_10m_max": [20.0],
						}
					}
				)
			if yr == "1962":
				return _FakeHttpResponse(
					{
						"daily": {
							"time": ["1978-06-20"],
							"temperature_2m_max": [48.5],
							"temperature_2m_min": [28.0],
							"precipitation_sum": [0.0],
							"wind_gusts_10m_max": [42.0],
							"wind_speed_10m_max": [30.0],
						}
					}
				)
			return _FakeHttpResponse(
				{
					"daily": {
						"time": [f"{yr}-01-12"],
						"temperature_2m_max": [20.0],
						"temperature_2m_min": [1.2 if yr == "1984" else 8.0],
						"precipitation_sum": [74.0 if yr == "2006" else 2.0],
						"wind_gusts_10m_max": [88.0 if yr == "2006" else 25.0],
						"wind_speed_10m_max": [55.0 if yr == "2006" else 18.0],
					}
				}
			)

		with tempfile.TemporaryDirectory() as tmp_dir:
			cache = ExtremeRecordsCache(storage_dir=tmp_dir)
			c2 = OpenMeteoClient(urlopen_fn=_urlopen_chunked)
			rec2 = c2.fetch_city_extreme_records(30.04, 31.23, "Cairo", extreme_cache=cache)
			self.assertGreaterEqual(len(chunk_calls), 5)
			self.assertAlmostEqual(rec2.hottest_days[0].value, 48.5)
			self.assertEqual(rec2.hottest_days[0].date, "1978-06-20")
			self.assertAlmostEqual(rec2.coldest_nights[0].value, 1.2)
			self.assertAlmostEqual(rec2.wettest_days[0].value, 74.0)
			self.assertIsNotNone(ExtremeRecordsCache(storage_dir=tmp_dir).get(30.04, 31.23))


if __name__ == "__main__":
	unittest.main()
