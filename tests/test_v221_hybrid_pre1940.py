# -*- coding: utf-8 -*-
"""Tests for Global Weather Models v2.2.1 pre-1940 / hybrid extreme-record fixes.

Covers:
  - Entirely pre-1940 periods (e.g. 1910-01-01..1935-12-31) served fully by GHCN.
  - Nearest-station selection that skips stations lacking valid pre-1940 CSV rows
    and automatically chooses the next covering station within 200 km.
  - Hybrid periods (e.g. 1900-01-01..1950-12-31): GHCN pre-1940 rows are merged
    with ERA5 1940+ rows BEFORE Top-5 extraction; pre-1940 records can rank and
    every entry is tagged GHCN/ERA5.
  - Missing pre-1940 coverage in a hybrid period: explicit warning in text/HTML/
    narration, actual period starts in 1940, and cache is keyed by the requested
    period + hybrid source.
"""

from __future__ import annotations

from datetime import date as dt_date
import json
import os
import sys
import tempfile
from typing import Any
import unittest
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

from globalWeatherModels.ai_analyst import build_grounding_context  # noqa: E402
from globalWeatherModels.api import OpenMeteoClient  # noqa: E402
from globalWeatherModels.ghcn_client import (  # noqa: E402
	GhcnDailyClient,
	GhcnExtremeSeries,
	GhcnNoDataError,
	haversine_km,
)
from globalWeatherModels.historical_records import (  # noqa: E402
	ERA5_MIN_DATE,
	ExtremeRecordsCache,
	PRE1940_UNAVAILABLE_WARNING_AR,
	PRE1940_UNAVAILABLE_WARNING_EN,
	build_extreme_daily_payload_from_rows,
	format_extreme_records_html,
	format_extreme_records_narration,
	format_extreme_records_text,
)
from globalWeatherModels.weather_data import ForecastReport, UnitPreferences  # noqa: E402


class _FakeHttpResponse:
	def __init__(self, body: Any) -> None:
		self._data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")

	def read(self) -> bytes:
		return self._data

	def __enter__(self) -> "_FakeHttpResponse":
		return self

	def __exit__(self, *args: object) -> None:
		return None


def _station_line(sid: str, lat: float, lon: float, elev: float, name: str) -> str:
	return f"{sid:<11} {lat:8.4f} {lon:9.4f} {elev:6.1f} {'EG':<2} {name:<30}"


def _inventory_line(sid: str, lat: float, lon: float, element: str, first: int, last: int) -> str:
	return f"{sid:<11} {lat:8.4f} {lon:9.4f} {element:<4} {first:4d} {last:4d}"


def _era5_hybrid_payload() -> dict[str, Any]:
	return {
		"daily": {
			"time": ["1940-01-01", "1940-06-15", "1950-12-31"],
			"temperature_2m_max": [43.0, 41.0, 40.0],
			"temperature_2m_min": [20.0, 18.0, 15.0],
			"precipitation_sum": [0.0, 12.0, 3.0],
			"wind_gusts_10m_max": [62.0, 75.0, 55.0],
			"wind_speed_10m_max": [30.0, 40.0, 25.0],
		}
	}


class _GoodFakeGhcn:
	"""GHCN client stub returning a verified pre-1940 daily series."""

	def __init__(self) -> None:
		self.series_calls: list[dict[str, Any]] = []

	def fetch_pre1940_extreme_series(self, **kwargs: Any) -> GhcnExtremeSeries:
		self.series_calls.append(dict(kwargs))
		rows = [
			{
				"date": "1905-07-01",
				"temperature_2m_max": 47.0,
				"temperature_2m_min": 25.0,
				"precipitation_sum": 0.0,
			},
			{
				"date": "1920-07-15",
				"temperature_2m_max": 44.0,
				"temperature_2m_min": 20.0,
				"precipitation_sum": 10.0,
			},
			{
				"date": "1935-01-10",
				"temperature_2m_max": 8.0,
				"temperature_2m_min": -5.0,
				"precipitation_sum": 30.0,
			},
			{
				"date": "1939-12-31",
				"temperature_2m_max": 15.0,
				"temperature_2m_min": 2.0,
				"precipitation_sum": 0.0,
			},
		]
		payload = build_extreme_daily_payload_from_rows(rows, source="ghcn")
		return GhcnExtremeSeries(
			payload=payload,
			station_id="TEST000001",
			station_name="Delta Historic Station",
			station_distance_km=18.4,
			station_elevation_m=22.0,
			valid_days=len(rows),
		)


class _MissingFakeGhcn:
	"""GHCN client stub simulating a station search with no valid pre-1940 rows."""

	def __init__(self) -> None:
		self.series_calls: list[dict[str, Any]] = []

	def fetch_pre1940_extreme_series(self, **kwargs: Any) -> GhcnExtremeSeries:
		self.series_calls.append(dict(kwargs))
		raise GhcnNoDataError(
			location_name=str(kwargs.get("location_name") or ""),
			target_date=f"{kwargs.get('start_date')}..{kwargs.get('end_date')}",
			max_distance_km=200.0,
			stations_checked=2,
			nearest_station_name="Nearby Station",
			nearest_distance_km=5.0,
		)


class TestV221GhcnStationSelectionAndPre1940(unittest.TestCase):
	def test_pure_pre1940_period_skips_uncovered_stations_and_fetches_full_range(self) -> None:
		stations_text = "\n".join(
			[
				_station_line("EG000000001", 30.0410, 31.2300, 25.0, "Nearby Modern Station"),
				_station_line("EG000000002", 30.1000, 31.2300, 28.0, "Empty Pre1940 Station"),
				_station_line("EG000000003", 30.7500, 31.2300, 35.0, "Historic Delta Station"),
			]
		)
		# Station 1's inventory does not overlap 1910..1935 (excluded using ghcnd-inventory).
		# Station 2's inventory overlaps but its CSV carries only a 1945 row (skipped after CSV verification).
		inventory_lines = [
			_inventory_line("EG000000001", 30.0410, 31.2300, "TMAX", 1940, 1960),
			_inventory_line("EG000000001", 30.0410, 31.2300, "TMIN", 1940, 1960),
			_inventory_line("EG000000001", 30.0410, 31.2300, "PRCP", 1940, 1960),
			_inventory_line("EG000000002", 30.1000, 31.2300, "TMAX", 1900, 1960),
			_inventory_line("EG000000002", 30.1000, 31.2300, "TMIN", 1900, 1960),
			_inventory_line("EG000000002", 30.1000, 31.2300, "PRCP", 1900, 1960),
			_inventory_line("EG000000003", 30.7500, 31.2300, "TMAX", 1900, 1950),
			_inventory_line("EG000000003", 30.7500, 31.2300, "TMIN", 1900, 1950),
			_inventory_line("EG000000003", 30.7500, 31.2300, "PRCP", 1900, 1950),
		]
		inventory_text = "\n".join(inventory_lines)
		csv_by_id = {
			"EG000000002": (
				"STATION,DATE,PRCP,TMAX,TMIN\n"
				"EG000000002,1945-01-01,0,200,100\n"
			),
			"EG000000003": (
				"STATION,DATE,PRCP,TMAX,TMIN\n"
				"EG000000003,1910-01-15,0,145,20\n"
				"EG000000003,1920-07-10,0,470,280\n"
				"EG000000003,1935-12-20,50,110,-30\n"
				"EG000000003,1935-12-21,-9999,-9999,\n"
				"EG000000003,1936-01-01,0,500,300\n"
			),
		}
		fetched_station_ids: list[str] = []

		def ghcn_router(req: Any, timeout: int = 15) -> _FakeHttpResponse:
			url = req.full_url
			if "ghcnd-stations.txt" in url:
				return _FakeHttpResponse(stations_text.encode("utf-8"))
			if "ghcnd-inventory.txt" in url:
				return _FakeHttpResponse(inventory_text.encode("utf-8"))
			for sid, csv_text in csv_by_id.items():
				if f"/access/{sid}.csv" in url:
					fetched_station_ids.append(sid)
					return _FakeHttpResponse(csv_text.encode("utf-8"))
			if "/access/" in url:
				fetched_station_ids.append(url.rsplit("/", 1)[-1].replace(".csv", ""))
				raise AssertionError("Station excluded by inventory must not be fetched")
			raise AssertionError(f"Unexpected GHCN URL: {url}")

		def no_era5_router(req: Any, timeout: int = 15) -> _FakeHttpResponse:
			raise AssertionError("ERA5 must not be requested for an entirely pre-1940 period")

		with tempfile.TemporaryDirectory() as tmp:
			ghcn = GhcnDailyClient(storage_dir=tmp, urlopen_fn=ghcn_router)
			cache = ExtremeRecordsCache(storage_dir=tmp)
			client = OpenMeteoClient(urlopen_fn=no_era5_router, ghcn_client=ghcn)
			rec = client.fetch_city_extreme_records(
				30.04,
				31.23,
				"Cairo",
				extreme_cache=cache,
				start_date="1910-01-01",
				end_date="1935-12-31",
			)

			self.assertEqual(fetched_station_ids, ["EG000000002", "EG000000003"])
			self.assertEqual(rec.start_date, "1910-01-01")
			self.assertEqual(rec.end_date, "1935-12-31")
			self.assertEqual(rec.effective_start_date, "1910-01-15")
			self.assertEqual(rec.effective_end_date, "1935-12-20")
			self.assertEqual(rec.total_days_analyzed, 3)
			self.assertEqual(rec.pre_1940_days_fetched, 3)
			self.assertEqual(rec.data_source, "ghcn_daily")
			self.assertFalse(rec.pre1940_unavailable)
			self.assertEqual(rec.station_id, "EG000000003")
			self.assertEqual(rec.station_name, "Historic Delta Station")
			expected_dist = round(haversine_km(30.04, 31.23, 30.75, 31.23), 1)
			self.assertEqual(rec.station_distance_km, expected_dist)
			self.assertLessEqual(rec.station_distance_km, 200.0)

			self.assertEqual(rec.hottest_days[0].date, "1920-07-10")
			self.assertEqual(rec.hottest_days[0].value, 47.0)
			self.assertEqual(rec.coldest_daytime_maxima[0].value, 11.0)
			self.assertEqual(rec.coldest_nights[0].value, -3.0)
			self.assertEqual(rec.wettest_days[0].value, 5.0)
			self.assertEqual(rec.windiest_days, [])
			for entries in (
				rec.hottest_days,
				rec.coldest_daytime_maxima,
				rec.coldest_nights,
				rec.wettest_days,
			):
				for ent in entries:
					self.assertEqual(ent.source, "ghcn")

			text_ar = format_extreme_records_text(rec, UnitPreferences(), "ar")
			self.assertNotIn(PRE1940_UNAVAILABLE_WARNING_AR, text_ar)
			self.assertIn("الفترة المطلوبة: 1910-01-01 إلى 1935-12-31", text_ar)
			self.assertIn("الفترة الفعلية المتوفرة: 1910-01-15 إلى 1935-12-20", text_ar)
			self.assertIn("عدد أيام ما قبل 1940 التي جُلبت: 3", text_ar)
			self.assertIn("Historic Delta Station", text_ar)
			self.assertIn(f"{expected_dist:.1f} كم", text_ar)
			self.assertIn("[GHCN]", text_ar)

			html_ar = format_extreme_records_html(rec, UnitPreferences(), "ar")
			self.assertNotIn(PRE1940_UNAVAILABLE_WARNING_AR, html_ar)
			self.assertIn("Historic Delta Station", html_ar)
			self.assertIn("<td>GHCN</td>", html_ar)
			self.assertIn("1910-01-15", html_ar)

			cached = cache.get(
				30.04,
				31.23,
				start_date="1910-01-01",
				end_date="1935-12-31",
				source="ghcn_daily",
			)
			self.assertIsNotNone(cached)
			self.assertEqual(cached.station_name, "Historic Delta Station")
			self.assertIsNone(
				cache.get(
					30.04,
					31.23,
					start_date="1910-01-01",
					end_date="1935-12-31",
					source="hybrid",
				)
			)

			# Exact requested-period cache hit avoids any additional GHCN/CSV request.
			fetched_before = list(fetched_station_ids)
			rec_again = client.fetch_city_extreme_records(
				30.04,
				31.23,
				"Cairo",
				extreme_cache=cache,
				start_date="1910-01-01",
				end_date="1935-12-31",
			)
			self.assertEqual(rec_again.start_date, "1910-01-01")
			self.assertEqual(fetched_station_ids, fetched_before)


class TestV221HybridMergeAndMissingCoverage(unittest.TestCase):
	def test_hybrid_period_merges_ghcn_and_era5_before_top5_and_tags_sources(self) -> None:
		requests: list[dict[str, list[str]]] = []

		def era5_router(req: Any, timeout: int = 15) -> _FakeHttpResponse:
			qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
			requests.append(qs)
			return _FakeHttpResponse(_era5_hybrid_payload())

		ghcn = _GoodFakeGhcn()
		with tempfile.TemporaryDirectory() as tmp:
			cache = ExtremeRecordsCache(storage_dir=tmp)
			client = OpenMeteoClient(urlopen_fn=era5_router, ghcn_client=ghcn)
			rec = client.fetch_city_extreme_records(
				30.04,
				31.23,
				"Cairo",
				extreme_cache=cache,
				start_date="1900-01-01",
				end_date="1950-12-31",
			)

			self.assertEqual(len(ghcn.series_calls), 1)
			self.assertEqual(ghcn.series_calls[0]["start_date"], "1900-01-01")
			self.assertEqual(ghcn.series_calls[0]["end_date"], "1939-12-31")
			self.assertEqual(len(requests), 1)
			self.assertEqual(requests[0]["start_date"], ["1940-01-01"])
			self.assertEqual(requests[0]["end_date"], ["1950-12-31"])

			self.assertEqual(rec.data_source, "hybrid")
			self.assertEqual(rec.start_date, "1900-01-01")
			self.assertEqual(rec.end_date, "1950-12-31")
			self.assertEqual(rec.effective_start_date, "1905-07-01")
			self.assertEqual(rec.effective_end_date, "1950-12-31")
			self.assertEqual(rec.total_days_analyzed, 7)
			self.assertEqual(rec.pre_1940_days_fetched, 4)
			self.assertFalse(rec.pre1940_unavailable)
			self.assertEqual(rec.station_id, "TEST000001")
			self.assertEqual(rec.station_name, "Delta Historic Station")
			self.assertEqual(rec.station_distance_km, 18.4)

			# The GHCN 1905 record (47 C) ranks #1 across the merged 1900..1950 series.
			self.assertEqual([e.date for e in rec.hottest_days[:2]], ["1905-07-01", "1920-07-15"])
			self.assertEqual(rec.hottest_days[0].value, 47.0)
			self.assertEqual(rec.hottest_days[0].source, "ghcn")
			self.assertEqual(
				[e.source for e in rec.hottest_days],
				["ghcn", "ghcn", "era5", "era5", "era5"],
			)
			self.assertEqual(
				[e.source for e in rec.coldest_nights[:2]],
				["ghcn", "ghcn"],
			)
			self.assertEqual(rec.wettest_days[0].date, "1935-01-10")
			self.assertEqual(rec.wettest_days[0].source, "ghcn")
			# GHCN rows carry no wind; wind extremes come from ERA5 only.
			self.assertEqual(len(rec.windiest_days), 3)
			self.assertTrue(all(e.source == "era5" for e in rec.windiest_days))

			text_ar = format_extreme_records_text(rec, UnitPreferences(), "ar")
			self.assertNotIn(PRE1940_UNAVAILABLE_WARNING_AR, text_ar)
			self.assertIn("الفترة المطلوبة: 1900-01-01 إلى 1950-12-31", text_ar)
			self.assertIn("الفترة الفعلية المتوفرة: 1905-07-01 إلى 1950-12-31", text_ar)
			self.assertIn("عدد أيام ما قبل 1940 التي جُلبت: 4", text_ar)
			self.assertIn("Delta Historic Station", text_ar)
			self.assertIn("18.4 كم", text_ar)
			self.assertIn("1905-07-01", text_ar)
			self.assertIn("[GHCN]", text_ar)
			self.assertIn("[ERA5]", text_ar)

			html_ar = format_extreme_records_html(rec, UnitPreferences(), "ar")
			self.assertNotIn(PRE1940_UNAVAILABLE_WARNING_AR, html_ar)
			self.assertIn("Delta Historic Station", html_ar)
			self.assertIn("18.4 كم", html_ar)
			self.assertIn("<td>GHCN</td>", html_ar)
			self.assertIn("<td>ERA5</td>", html_ar)
			self.assertIn("1905-07-01", html_ar)

			narration_ar = format_extreme_records_narration(rec, UnitPreferences(), "ar")
			self.assertNotIn(PRE1940_UNAVAILABLE_WARNING_AR, narration_ar)
			self.assertIn("نموذج هجين", narration_ar)
			self.assertIn("1905-07-01", narration_ar)
			self.assertIn("1950-12-31", narration_ar)

			cached_hybrid = cache.get(
				30.04,
				31.23,
				start_date="1900-01-01",
				end_date="1950-12-31",
				source="hybrid",
			)
			self.assertIsNotNone(cached_hybrid)
			self.assertEqual(cached_hybrid.hottest_days[0].source, "ghcn")
			self.assertIsNone(
				cache.get(
					30.04,
					31.23,
					start_date="1900-01-01",
					end_date="1950-12-31",
					source="era5",
				)
			)
			self.assertIsNone(
				cache.get(
					30.04,
					31.23,
					start_date="1940-01-01",
					end_date="1950-12-31",
					source="hybrid",
				)
			)

			# Exact requested-period + source cache hit avoids any further network work.
			rec_again = client.fetch_city_extreme_records(
				30.04,
				31.23,
				"Cairo",
				extreme_cache=cache,
				start_date="1900-01-01",
				end_date="1950-12-31",
			)
			self.assertEqual(rec_again.start_date, "1900-01-01")
			self.assertEqual(len(requests), 1)
			self.assertEqual(len(ghcn.series_calls), 1)

			# Gemini grounding context exposes the merged provenance and actual available span.
			stub_fc = ForecastReport(location_name="Cairo", latitude=30.04, longitude=31.23, model_id="best_match")
			ctx = build_grounding_context(stub_fc, UnitPreferences(), "ar", extreme_records=rec)
			ext_ctx = ctx["city_all_time_extreme_records_since_1940"]
			self.assertEqual(ext_ctx["archive_span"], "1900-01-01 to 1950-12-31")
			self.assertEqual(ext_ctx["actual_available_span"], "1905-07-01 to 1950-12-31")
			self.assertEqual(ext_ctx["pre_1940_days_fetched"], 4)
			self.assertEqual(ext_ctx["top_5_hottest_days"][0]["source"], "GHCN")
			self.assertEqual(ext_ctx["top_5_hottest_days"][2]["source"], "ERA5")
			self.assertEqual(ext_ctx["top_5_windiest_days"][0]["source"], "ERA5")
			self.assertEqual(ext_ctx["ghcn_station"]["station_name"], "Delta Historic Station")
			self.assertFalse(ext_ctx["pre1940_data_unavailable"])

	def test_hybrid_missing_pre1940_coverage_warns_and_caches_under_requested_period(self) -> None:
		requests: list[dict[str, list[str]]] = []
		payload = _era5_hybrid_payload()

		def era5_router(req: Any, timeout: int = 15) -> _FakeHttpResponse:
			qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
			requests.append(qs)
			return _FakeHttpResponse(payload)

		ghcn = _MissingFakeGhcn()
		with tempfile.TemporaryDirectory() as tmp:
			cache = ExtremeRecordsCache(storage_dir=tmp)
			client = OpenMeteoClient(urlopen_fn=era5_router, ghcn_client=ghcn)
			rec = client.fetch_city_extreme_records(
				30.04,
				31.23,
				"Cairo",
				extreme_cache=cache,
				start_date="1895-01-01",
				end_date="1950-12-31",
			)

			self.assertEqual(len(ghcn.series_calls), 1)
			self.assertEqual(ghcn.series_calls[0]["start_date"], "1895-01-01")
			self.assertEqual(ghcn.series_calls[0]["end_date"], "1939-12-31")
			self.assertEqual(len(requests), 1)
			self.assertEqual(requests[0]["start_date"], ["1940-01-01"])
			self.assertEqual(requests[0]["end_date"], ["1950-12-31"])

			self.assertTrue(rec.pre1940_unavailable)
			self.assertEqual(rec.data_source, "era5")
			self.assertEqual(rec.start_date, "1895-01-01")
			self.assertEqual(rec.end_date, "1950-12-31")
			self.assertEqual(rec.effective_start_date, "1940-01-01")
			self.assertEqual(rec.effective_end_date, "1950-12-31")
			self.assertEqual(rec.pre_1940_days_fetched, 0)
			self.assertEqual(rec.station_name, "")
			self.assertEqual(rec.total_days_analyzed, 3)
			expected_days = (dt_date(1950, 12, 31) - dt_date(1895, 1, 1)).days + 1
			self.assertEqual(rec.missing_days, expected_days - 3)

			text_ar = format_extreme_records_text(rec, UnitPreferences(), "ar")
			self.assertIn(PRE1940_UNAVAILABLE_WARNING_AR, text_ar)
			self.assertLess(
				text_ar.index(PRE1940_UNAVAILABLE_WARNING_AR),
				text_ar.index("الفترة المطلوبة: 1895-01-01 إلى 1950-12-31"),
			)
			self.assertIn("الفترة الفعلية المتوفرة: 1940-01-01 إلى 1950-12-31", text_ar)
			self.assertIn("عدد أيام ما قبل 1940 التي جُلبت: 0", text_ar)
			self.assertIn("ERA5", text_ar)

			text_en = format_extreme_records_text(rec, UnitPreferences(), "en")
			self.assertIn(PRE1940_UNAVAILABLE_WARNING_EN, text_en)
			self.assertIn("Pre-1940 days fetched: 0", text_en)

			html_ar = format_extreme_records_html(rec, UnitPreferences(), "ar")
			self.assertIn('role="alert"', html_ar)
			self.assertIn(PRE1940_UNAVAILABLE_WARNING_AR, html_ar)
			self.assertLess(
				html_ar.index(PRE1940_UNAVAILABLE_WARNING_AR),
				html_ar.index("<table"),
			)
			self.assertIn("1940-01-01", html_ar)
			self.assertIn("1895-01-01", html_ar)

			narration_ar = format_extreme_records_narration(rec, UnitPreferences(), "ar")
			self.assertIn(PRE1940_UNAVAILABLE_WARNING_AR, narration_ar)
			self.assertIn("1940-01-01", narration_ar)
			narration_en = format_extreme_records_narration(rec, UnitPreferences(), "en")
			self.assertIn(PRE1940_UNAVAILABLE_WARNING_EN, narration_en)

			# Stored under key `hybrid` for the exact requested period, not clamped to 1940 and not `era5`.
			cached = cache.get(
				30.04,
				31.23,
				start_date="1895-01-01",
				end_date="1950-12-31",
				source="hybrid",
			)
			self.assertIsNotNone(cached)
			self.assertTrue(cached.pre1940_unavailable)
			self.assertIsNone(
				cache.get(
					30.04,
					31.23,
					start_date="1895-01-01",
					end_date="1950-12-31",
					source="era5",
				)
			)
			self.assertIsNone(
				cache.get(
					30.04,
					31.23,
					start_date="1940-01-01",
					end_date="1950-12-31",
					source="hybrid",
				)
			)

			# Same requested period hits cache without hitting GHCN or ERA5 again.
			rec_again = client.fetch_city_extreme_records(
				30.04,
				31.23,
				"Cairo",
				extreme_cache=cache,
				start_date="1895-01-01",
				end_date="1950-12-31",
			)
			self.assertEqual(rec_again.start_date, "1895-01-01")
			self.assertTrue(rec_again.pre1940_unavailable)
			self.assertEqual(len(requests), 1)
			self.assertEqual(len(ghcn.series_calls), 1)

			# A different pre-1940 start date must not reuse the clamped 1940+ cache entry.
			rec_second = client.fetch_city_extreme_records(
				30.04,
				31.23,
				"Cairo",
				extreme_cache=cache,
				start_date="1900-01-01",
				end_date="1950-12-31",
			)
			self.assertEqual(rec_second.start_date, "1900-01-01")
			self.assertTrue(rec_second.pre1940_unavailable)
			self.assertEqual(len(requests), 2)
			self.assertEqual(len(ghcn.series_calls), 2)
			self.assertEqual(ghcn.series_calls[1]["start_date"], "1900-01-01")

			stub_fc = ForecastReport(location_name="Cairo", latitude=30.04, longitude=31.23, model_id="best_match")
			ctx = build_grounding_context(stub_fc, UnitPreferences(), "ar", extreme_records=rec)
			ext_ctx = ctx["city_all_time_extreme_records_since_1940"]
			self.assertEqual(ext_ctx["actual_available_span"], "1940-01-01 to 1950-12-31")
			self.assertEqual(ext_ctx["pre_1940_days_fetched"], 0)
			self.assertTrue(ext_ctx["pre1940_data_unavailable"])
			self.assertEqual(ext_ctx["data_warning"], PRE1940_UNAVAILABLE_WARNING_AR)

	def test_hybrid_without_any_ghcn_client_uses_era5_with_warning(self) -> None:
		requests: list[dict[str, list[str]]] = []

		def era5_router(req: Any, timeout: int = 15) -> _FakeHttpResponse:
			qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
			requests.append(qs)
			return _FakeHttpResponse(
				{
					"daily": {
						"time": ["1940-01-01", "1950-12-31"],
						"temperature_2m_max": [41.0, 39.0],
						"temperature_2m_min": [21.0, 17.0],
						"precipitation_sum": [0.0, 4.0],
						"wind_gusts_10m_max": [60.0, 65.0],
						"wind_speed_10m_max": [25.0, 28.0],
					}
				}
			)

		client = OpenMeteoClient(urlopen_fn=era5_router)
		rec = client.fetch_city_extreme_records(
			30.04,
			31.23,
			"Cairo",
			start_date="1890-01-01",
			end_date="1950-12-31",
		)
		self.assertEqual(requests[0]["start_date"], ["1940-01-01"])
		self.assertEqual(rec.start_date, "1890-01-01")
		self.assertEqual(rec.end_date, "1950-12-31")
		self.assertEqual(rec.effective_start_date, "1940-01-01")
		self.assertTrue(rec.pre1940_unavailable)
		self.assertEqual(rec.pre_1940_days_fetched, 0)
		self.assertEqual(rec.data_source, "era5")
		self.assertIn(
			PRE1940_UNAVAILABLE_WARNING_AR,
			format_extreme_records_text(rec, UnitPreferences(), "ar"),
		)


if __name__ == "__main__":
	unittest.main()
