# -*- coding: utf-8 -*-
"""Unit tests for v2.3.0: GHCN per-element inventory, progressive search, composite gap-filling, and Historical Chronicles."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDON_PLUGINS_DIR = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if ROOT_DIR not in sys.path:
	sys.path.insert(0, ROOT_DIR)
if ADDON_PLUGINS_DIR not in sys.path:
	sys.path.insert(0, ADDON_PLUGINS_DIR)

from globalWeatherModels.ai_analyst import (  # noqa: E402
	GeminiAnalystError,
	GeminiWeatherAnalyst,
	detect_historical_chronicle_intent,
	generate_historical_chronicles_report,
)
from globalWeatherModels.ghcn_client import (  # noqa: E402
	GHCN_INVENTORY_URL,
	GHCN_STATIONS_URL,
	GhcnDailyClient,
	GhcnNoDataError,
	GhcnStationIndex,
	build_composite_ghcn_daily_payload,
	parse_ghcnd_inventory_by_element,
)
from globalWeatherModels.historical_records import (  # noqa: E402
	extract_extreme_records_from_archive,
	format_extreme_records_html,
	format_extreme_records_text,
	format_historical_day_html,
	format_historical_day_text,
	merge_extreme_daily_payloads,
)
from globalWeatherModels.weather_data import UnitPreferences  # noqa: E402


class _FakeHTTPResponse:
	def __init__(self, payload: bytes) -> None:
		self._data = payload

	def read(self) -> bytes:
		return self._data

	def __enter__(self) -> "_FakeHTTPResponse":
		return self

	def __exit__(self, exc_type, exc, tb) -> bool:
		return False


def _fmt_station_line(
	station_id: str,
	lat: float,
	lon: float,
	elev: float,
	name: str,
	state: str = "  ",
) -> str:
	return f"{station_id:<11} {lat:8.4f} {lon:9.4f} {elev:6.1f} {state:<2} {name:<30}"


def _fmt_inv_line(station_id: str, lat: float, lon: float, elem: str, y0: int, y1: int) -> str:
	return f"{station_id:<11} {lat:8.4f} {lon:9.4f} {elem:<4} {y0:4d} {y1:4d}"


class TestV230GhcnProgressiveAndComposite(unittest.TestCase):
	def test_fixed_width_inventory_by_element_and_v2_index_persistence(self) -> None:
		stations_txt = "\n".join(
			[
				_fmt_station_line("EG000062366", 30.0830, 31.2830, 36.0, "CAIRO ABBASIA"),
				_fmt_station_line("GR000016716", 37.9000, 23.7330, 15.0, "ATHENS OBSERVATORY"),
			]
		)
		inv_txt = "\n".join(
			[
				_fmt_inv_line("EG000062366", 30.0830, 31.2830, "TMAX", 1884, 1965),
				_fmt_inv_line("EG000062366", 30.0830, 31.2830, "TMIN", 1885, 1965),
				_fmt_inv_line("EG000062366", 30.0830, 31.2830, "PRCP", 1887, 1965),
				_fmt_inv_line("GR000016716", 37.9000, 23.7330, "TMAX", 1860, 1970),
				_fmt_inv_line("GR000016716", 37.9000, 23.7330, "PRCP", 1858, 1970),
			]
		)
		by_el = parse_ghcnd_inventory_by_element(inv_txt)
		self.assertEqual(by_el["EG000062366"]["TMAX"], (1884, 1965))
		self.assertEqual(by_el["EG000062366"]["TMIN"], (1885, 1965))
		self.assertEqual(by_el["EG000062366"]["PRCP"], (1887, 1965))
		self.assertEqual(by_el["GR000016716"]["PRCP"], (1858, 1970))

		def _fake_open(req, timeout=30):
			url = req.full_url if hasattr(req, "full_url") else str(req)
			if url == GHCN_STATIONS_URL:
				return _FakeHTTPResponse(stations_txt.encode("utf-8"))
			if url == GHCN_INVENTORY_URL:
				return _FakeHTTPResponse(inv_txt.encode("utf-8"))
			raise AssertionError(f"Unexpected URL: {url}")

		with tempfile.TemporaryDirectory() as tmpdir:
			idx = GhcnStationIndex(storage_dir=tmpdir, urlopen_fn=_fake_open)
			loaded = idx.ensure_loaded()
			self.assertEqual(len(loaded), 2)
			cairo = next(s for s in loaded if s.station_id == "EG000062366")
			self.assertEqual(cairo.element_years["TMAX"], (1884, 1965))
			self.assertEqual(cairo.element_years["PRCP"], (1887, 1965))
			self.assertFalse(cairo.covers_year(1875))
			self.assertTrue(cairo.covers_year(1884, elements=("TMAX",)))
			self.assertFalse(cairo.covers_year(1884, elements=("PRCP",)))

			# Reload from disk without network calls -> preserves v2 element_years
			idx2 = GhcnStationIndex(
				storage_dir=tmpdir,
				urlopen_fn=lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Should load from disk cache")),
			)
			reloaded = idx2.ensure_loaded()
			cairo2 = next(s for s in reloaded if s.station_id == "EG000062366")
			self.assertEqual(cairo2.element_years["TMIN"], (1885, 1965))

	def test_progressive_radius_expansion_finds_700km_regional_station_and_handles_no_coverage(self) -> None:
		# Cairo ~ (30.04, 31.23); regional station ~700 km away near (36.20, 31.23) (~685 km north)
		stations_txt = "\n".join(
			[
				_fmt_station_line("EG000062366", 30.0830, 31.2830, 36.0, "CAIRO ABBASIA"),
				_fmt_station_line("REG00000700", 36.2000, 31.2300, 42.0, "EAST MED REGIONAL OBS"),
			]
		)
		inv_txt = "\n".join(
			[
				_fmt_inv_line("EG000062366", 30.0830, 31.2830, "TMAX", 1884, 1960),
				_fmt_inv_line("REG00000700", 36.2000, 31.2300, "TMAX", 1870, 1950),
				_fmt_inv_line("REG00000700", 36.2000, 31.2300, "TMIN", 1870, 1950),
			]
		)
		reg_csv = "STATION,DATE,TMAX,TMIN,PRCP\nREG00000700,1878-01-15,145,52,120\n"

		def _fake_open(req, timeout=25):
			url = req.full_url if hasattr(req, "full_url") else str(req)
			if url == GHCN_STATIONS_URL:
				return _FakeHTTPResponse(stations_txt.encode("utf-8"))
			if url == GHCN_INVENTORY_URL:
				return _FakeHTTPResponse(inv_txt.encode("utf-8"))
			if "REG00000700.csv" in url:
				return _FakeHTTPResponse(reg_csv.encode("utf-8"))
			raise AssertionError(f"Should not fetch uncovered local station CSV: {url}")

		statuses = []
		with tempfile.TemporaryDirectory() as tmpdir:
			client = GhcnDailyClient(storage_dir=tmpdir, urlopen_fn=_fake_open)
			rep = client.fetch_pre1940_day(
				latitude=30.04,
				longitude=31.23,
				location_name="Cairo",
				target_date="1878-01-15",
				on_status=statuses.append,
			)
			self.assertEqual(rep.station_id, "REG00000700")
			self.assertTrue(rep.is_regional_fallback)
			self.assertGreater(rep.station_distance_km, 600.0)
			self.assertLess(rep.station_distance_km, 800.0)
			self.assertEqual(rep.temp_max_c, 14.5)
			self.assertEqual(rep.temp_min_c, 5.2)
			self.assertEqual(rep.precip_sum_mm, 12.0)
			self.assertIn("preparing_ghcn_index", statuses)
			self.assertIn("expanding_ghcn_radius", statuses)

			# Verify regional warning appears in both AR and EN reports
			txt_ar = format_historical_day_text(rep, UnitPreferences(), "ar")
			html_ar = format_historical_day_html(rep, UnitPreferences(), "ar")
			txt_en = format_historical_day_text(rep, UnitPreferences(), "en")
			self.assertIn("محطة إقليمية", txt_ar)
			self.assertIn("EAST MED REGIONAL OBS", html_ar)
			self.assertIn("nearest regional station", txt_en)

			# Query a year before ANY station (1800) -> immediate GhcnNoDataError (no hang)
			with self.assertRaises(GhcnNoDataError) as ctx:
				client.fetch_pre1940_day(
					latitude=30.04,
					longitude=31.23,
					location_name="Cairo",
					target_date="1800-06-01",
				)
			self.assertEqual(ctx.exception.max_distance_km, 2500.0)

	def test_multi_station_composite_gap_filling_and_hybrid_era5_merge(self) -> None:
		# Station A (nearest, 8 km): has day 1 & day 3 TMIN only; missing day 2 completely & day 3 TMAX/PRCP
		csv_a = (
			"STATION,DATE,TMAX,TMIN,PRCP\n"
			"STA_PRIMARY,1938-07-01,350,210,0\n"
			"STA_PRIMARY,1938-07-03,,105,\n"
		)
		# Station B (auxiliary, 42 km): supplies missing day 2 (hottest & coldest night) + day 3 TMAX (coldest high) & PRCP
		csv_b = (
			"STATION,DATE,TMAX,TMIN,PRCP\n"
			"STA_AUX_B,1938-07-01,390,190,0\n"
			"STA_AUX_B,1938-07-02,445,85,15\n"
			"STA_AUX_B,1938-07-03,110,120,620\n"
		)
		payload, participating, gap_filled = build_composite_ghcn_daily_payload(
			[
				("STA_PRIMARY", "CAIRO PRIMARY", 8.0, csv_a),
				("STA_AUX_B", "DELTA AUXILIARY", 42.0, csv_b),
			],
			start_date="1938-07-01",
			end_date="1938-07-03",
		)
		self.assertEqual(gap_filled, 2)  # July 2 (full day) + July 3 (TMAX & PRCP)
		self.assertEqual(len(participating), 2)
		self.assertEqual(participating[0]["station_name"], "CAIRO PRIMARY")
		self.assertEqual(participating[1]["station_name"], "DELTA AUXILIARY")

		# Day 1 TMAX must come from primary station (35.0), NOT auxiliary (39.0)
		daily = payload["daily"]
		self.assertEqual(daily["time"], ["1938-07-01", "1938-07-02", "1938-07-03"])
		self.assertEqual(daily["temperature_2m_max"], [35.0, 44.5, 11.0])
		self.assertEqual(daily["temperature_2m_min"], [21.0, 8.5, 10.5])
		self.assertEqual(daily["precipitation_sum"], [0.0, 1.5, 62.0])

		# Merge with post-1940 ERA5 payload and verify per-record station attribution survives
		era5_payload = {
			"daily": {
				"time": ["1940-01-01", "1940-01-02"],
				"temperature_2m_max": [22.0, 46.0],
				"temperature_2m_min": [11.0, 15.0],
				"precipitation_sum": [0.0, 5.0],
				"wind_gusts_10m_max": [40.0, 75.0],
				"wind_speed_10m_max": [25.0, 50.0],
			}
		}
		merged = merge_extreme_daily_payloads(payload, era5_payload)
		recs = extract_extreme_records_from_archive(
			payload=merged,
			location_name="Cairo",
			latitude=30.04,
			longitude=31.23,
			period_start="1938-07-01",
			period_end="1940-01-02",
			data_source="hybrid",
		)
		recs.station_id = "STA_PRIMARY"
		recs.station_name = "CAIRO PRIMARY"
		recs.station_distance_km = 8.0
		recs.participating_stations = participating
		recs.gap_filled_days = gap_filled

		# Hottest #1 is 1940-01-02 (ERA5), #2 is 1938-07-02 (DELTA AUXILIARY), #3 is 1938-07-01 (CAIRO PRIMARY)
		self.assertEqual(recs.hottest_days[0].date, "1940-01-02")
		self.assertEqual(recs.hottest_days[0].source, "era5")
		self.assertEqual(recs.hottest_days[1].date, "1938-07-02")
		self.assertEqual(recs.hottest_days[1].station_name, "DELTA AUXILIARY")
		self.assertEqual(recs.hottest_days[1].station_distance_km, 42.0)
		self.assertEqual(recs.hottest_days[2].date, "1938-07-01")
		self.assertEqual(recs.hottest_days[2].station_name, "CAIRO PRIMARY")

		# Coldest daytime high #1 is 1938-07-03 (11.0 from DELTA AUXILIARY)
		self.assertEqual(recs.coldest_daytime_maxima[0].date, "1938-07-03")
		self.assertEqual(recs.coldest_daytime_maxima[0].station_name, "DELTA AUXILIARY")

		# Coldest night #1 is 1938-07-02 (8.5 from DELTA AUXILIARY), #2 is 1938-07-03 (10.5 from CAIRO PRIMARY)
		self.assertEqual(recs.coldest_nights[0].date, "1938-07-02")
		self.assertEqual(recs.coldest_nights[0].station_name, "DELTA AUXILIARY")
		self.assertEqual(recs.coldest_nights[1].date, "1938-07-03")
		self.assertEqual(recs.coldest_nights[1].station_name, "CAIRO PRIMARY")

		# Report HTML & text include coverage %, participating stations, gap-filled days, and station names
		html_ar = format_extreme_records_html(recs, UnitPreferences(), "ar")
		txt_en = format_extreme_records_text(recs, UnitPreferences(), "en")
		self.assertIn("DELTA AUXILIARY", html_ar)
		self.assertIn("CAIRO PRIMARY", html_ar)
		self.assertIn("محطات مساعدة", html_ar)
		self.assertIn("Gap-filled days", txt_en)
		self.assertIn("%", html_ar)


class TestV230HistoricalChroniclesAI(unittest.TestCase):
	def test_chronicle_intent_detection_ar_and_en(self) -> None:
		self.assertTrue(detect_historical_chronicle_intent("ما أبرز موجات البرد أو الزلازل التاريخية التي مرت بالقاهرة عبر العصور؟"))
		self.assertTrue(detect_historical_chronicle_intent("What major medieval earthquakes and historic cold waves struck Damascus throughout history?"))
		self.assertFalse(detect_historical_chronicle_intent("هل ستمطر غدًا في القاهرة؟"))
		self.assertFalse(detect_historical_chronicle_intent("What is the temperature tomorrow?"))

	def test_chronicles_uses_google_search_grounding_and_falls_back_on_http400(self) -> None:
		captured_payloads = []

		def _urlopen_with_search_fallback(req, timeout=30):
			body = json.loads(req.data.decode("utf-8"))
			captured_payloads.append(body)
			if "tools" in body:
				raise urllib.error.HTTPError(
					req.full_url,
					400,
					"Bad Request",
					hdrs=None,
					fp=io.BytesIO(b'{"error": "google_search tool not supported"}'),
				)
			return _FakeHTTPResponse(
				json.dumps(
					{
						"id": "chron-1",
						"output_text": "## العصور الوسطى\nزلزال القاهرة عام 1303 م (702 هـ) الموثق في حوليات المقريزي.\n\n## القرن التاسع عشر\nموجة برد نادرة في شتاء 1850 وصفت تاريخيًا دون قياسات رقمية آلية.",
					}
				).encode("utf-8")
			)

		plain, html_doc = generate_historical_chronicles_report(
			location_name="Cairo",
			latitude=30.04,
			longitude=31.23,
			api_key="test-gemini-key",
			topic="all",
			era="all_ages",
			lang_preference="ar",
			urlopen_fn=_urlopen_with_search_fallback,
		)
		# First attempt sent google_search tool; second attempt retried without tools
		self.assertEqual(len(captured_payloads), 2)
		self.assertEqual(captured_payloads[0].get("tools"), [{"google_search": {}}])
		self.assertNotIn("tools", captured_payloads[1])
		self.assertIn("يُمنع منعًا باتًا اختلاق", captured_payloads[0]["system_instruction"])
		self.assertIn("تنويه مهم", plain)
		self.assertIn("role=\"note\"", html_doc)
		self.assertIn("المقريزي", html_doc)

	def test_chronicles_missing_api_key_raises_clean_error(self) -> None:
		with self.assertRaises(GeminiAnalystError):
			generate_historical_chronicles_report(
				location_name="Cairo",
				latitude=30.04,
				longitude=31.23,
				api_key="",
			)


if __name__ == "__main__":
	unittest.main()
