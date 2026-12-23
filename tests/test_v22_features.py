# -*- coding: utf-8 -*-
"""Tests for Global Weather Models v2.2.0 features:
  - Central localized user-guide resolution/opening and F1 layer action
  - Custom historical extreme-records periods, presets, validation, and GHCN pre-1940 support
  - Coldest daytime highs (TMAX ascending) and period/source-isolated cache keys
  - Gemini grounding context enrichment for custom periods and coldest daytime highs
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

import globalWeatherModels as plugin_module  # noqa: E402
from globalWeatherModels.ai_analyst import (  # noqa: E402
	build_grounding_context,
	resolve_historical_context_for_question,
)
from globalWeatherModels.api import OpenMeteoClient  # noqa: E402
from globalWeatherModels.doc_help import (  # noqa: E402
	find_doc_file,
	open_addon_documentation,
	resolve_doc_path,
)
from globalWeatherModels.ghcn_client import (  # noqa: E402
	extract_extreme_records_from_ghcn_csv,
)
from globalWeatherModels.historical_records import (  # noqa: E402
	CityExtremeRecords,
	ERA5_MIN_DATE,
	ExtremeRecordEntry,
	ExtremeRecordsCache,
	HistoricalPeriodError,
	PERIOD_PRESET_1961_1990,
	PERIOD_PRESET_1991_2020,
	PERIOD_PRESET_FULL,
	PERIOD_PRESET_LAST10,
	PERIOD_PRESET_LAST30,
	detect_historical_query_intent,
	extract_extreme_records_from_archive,
	format_extreme_records_html,
	format_extreme_records_text,
	period_preset_dates,
	validate_historical_period,
)
from globalWeatherModels.weather_data import ForecastReport, UnitPreferences  # noqa: E402


class _FakeHttpResponse:
	def __init__(self, body: Any) -> None:
		self._data = json.dumps(body).encode("utf-8")

	def read(self) -> bytes:
		return self._data

	def __enter__(self) -> "_FakeHttpResponse":
		return self

	def __exit__(self, *args: object) -> None:
		return None


def _make_record(
	start_date: str,
	end_date: str,
	source: str = "era5",
	location: str = "Cairo",
	hot: float = 45.0,
	cold_day: float = 5.0,
) -> CityExtremeRecords:
	return CityExtremeRecords(
		location_name=location,
		latitude=30.04,
		longitude=31.23,
		start_date=start_date,
		end_date=end_date,
		total_days_analyzed=10,
		fetched_at="2026-01-01T00:00:00Z",
		hottest_days=[ExtremeRecordEntry(1, "1980-06-01", hot)],
		coldest_daytime_maxima=[ExtremeRecordEntry(1, "1980-01-10", cold_day)],
		coldest_nights=[ExtremeRecordEntry(1, "1980-01-11", -2.0)],
		wettest_days=[ExtremeRecordEntry(1, "1980-11-05", 50.0)],
		windiest_days=[ExtremeRecordEntry(1, "1980-03-02", 80.0)],
		data_source=source,
	)


class TestV22DocHelp(unittest.TestCase):
	def test_localized_resolution_uses_getDocFilePath_and_falls_back_to_english(self) -> None:
		with tempfile.TemporaryDirectory() as tmp:
			ar_dir = os.path.join(tmp, "doc", "ar")
			en_dir = os.path.join(tmp, "doc", "en")
			os.makedirs(ar_dir)
			os.makedirs(en_dir)
			ar_path = os.path.join(ar_dir, "readme.html")
			en_path = os.path.join(en_dir, "readme.html")
			with open(ar_path, "w", encoding="utf-8") as fp:
				fp.write("<html lang='ar'>دليل</html>")
			with open(en_path, "w", encoding="utf-8") as fp:
				fp.write("<html lang='en'>Guide</html>")

			class _AddonWithLocalized:
				path = tmp

				def getDocFilePath(self, fileName: str = "readme.html") -> str:
					return ar_path

			self.assertEqual(resolve_doc_path(addon=_AddonWithLocalized()), os.path.abspath(ar_path))

			class _AddonWithMissingDocs:
				path = tmp

				def getDocFilePath(self, fileName: str = "readme.html") -> None:
					return None

			# Requested unavailable language falls back to English.
			self.assertEqual(
				resolve_doc_path(addon=_AddonWithMissingDocs(), language="fr"),
				os.path.abspath(en_path),
			)
			self.assertIsNone(find_doc_file(tmp, "../readme.html", ["ar"]))

	def test_open_reports_missing_or_failed_opener_and_succeeds_when_opened(self) -> None:
		with tempfile.TemporaryDirectory() as tmp:
			notices: list[str] = []
			self.assertFalse(
				open_addon_documentation(
					language="ar",
					doc_root=tmp,
					opener=lambda _p: None,
					notifier=notices.append,
				)
			)
			self.assertTrue(notices and notices[-1])

			en_dir = os.path.join(tmp, "en")
			os.makedirs(en_dir)
			en_path = os.path.join(en_dir, "readme.html")
			with open(en_path, "w", encoding="utf-8") as fp:
				fp.write("<html></html>")

			opened: list[str] = []
			self.assertTrue(
				open_addon_documentation(
					language="ar",
					doc_root=tmp,
					opener=opened.append,
					notifier=notices.append,
				)
			)
			self.assertEqual(opened, [os.path.abspath(en_path)])

			notices.clear()
			self.assertFalse(
				open_addon_documentation(
					language="ar",
					doc_root=tmp,
					opener=lambda _p: (_ for _ in ()).throw(RuntimeError("boom")),
					notifier=notices.append,
				)
			)
			self.assertIn("boom", notices[-1])

	def test_layer_f1_resolves_to_open_help_without_global_gesture(self) -> None:
		class _Gesture:
			def __init__(self, identifiers: list[str], vk_code: int = 0) -> None:
				self.identifiers = identifiers
				self.vkCode = vk_code
				self.isModifier = False

		self.assertEqual(plugin_module.resolve_layer_action(_Gesture(["kb:f1"], 0x70)), "open_help")
		self.assertEqual(plugin_module.resolve_layer_action(_Gesture([], 0x70)), "open_help")


class TestV22PeriodValidationAndPresets(unittest.TestCase):
	def test_validation_rejects_future_reversed_before_min_and_invalid_dates(self) -> None:
		today = dt_date(2026, 6, 15)  # yesterday = 2026-06-14
		start, end = validate_historical_period("1961-01-01", "1990-12-31", today=today)
		self.assertEqual((start, end), (dt_date(1961, 1, 1), dt_date(1990, 12, 31)))

		with self.assertRaises(HistoricalPeriodError) as ctx:
			validate_historical_period("1991-01-01", "1990-12-31", today=today)
		self.assertEqual(ctx.exception.code, "start_after_end")

		with self.assertRaises(HistoricalPeriodError) as ctx:
			validate_historical_period("2020-01-01", "2026-06-15", today=today)
		self.assertEqual(ctx.exception.code, "end_in_future")

		with self.assertRaises(HistoricalPeriodError) as ctx:
			validate_historical_period("1700-01-01", "1710-12-31", today=today)
		self.assertEqual(ctx.exception.code, "before_min")

		with self.assertRaises(HistoricalPeriodError) as ctx:
			validate_historical_period("2020-02-31", "2020-03-01", today=today)
		self.assertEqual(ctx.exception.code, "invalid_date")

	def test_period_presets_are_deterministic_and_include_required_windows(self) -> None:
		today = dt_date(2026, 6, 15)
		self.assertEqual(period_preset_dates(PERIOD_PRESET_FULL, today), ("1940-01-01", "2026-06-14"))
		self.assertEqual(period_preset_dates(PERIOD_PRESET_LAST10, today), ("2016-06-15", "2026-06-14"))
		self.assertEqual(period_preset_dates(PERIOD_PRESET_LAST30, today), ("1996-06-15", "2026-06-14"))
		self.assertEqual(period_preset_dates(PERIOD_PRESET_1961_1990, today), ("1961-01-01", "1990-12-31"))
		self.assertEqual(period_preset_dates(PERIOD_PRESET_1991_2020, today), ("1991-01-01", "2020-12-31"))
		with self.assertRaises(ValueError):
			period_preset_dates("not-a-preset", today)


class TestV22ColdestDaytimeAndCache(unittest.TestCase):
	def test_extraction_ranks_coldest_daytime_highs_ascending_without_none_or_duplicates(self) -> None:
		payload = {
			"daily": {
				"time": [
					"1990-01-01",
					"1990-01-02",
					"1990-01-03",
					"1990-01-04",
					"1990-01-05",
					"1990-01-06",  # all-None day must not count as a valid analyzed day
					"1990-01-05",  # duplicate date should not produce a duplicate entry
				],
				"temperature_2m_max": [12.0, None, 4.5, 12.0, 7.0, None, 7.0],
				"temperature_2m_min": [3.0, None, -1.0, 4.0, 0.0, None, 0.0],
				"precipitation_sum": [0.0, 5.0, 0.0, 20.0, 1.0, None, 1.0],
				"wind_gusts_10m_max": [20.0, 30.0, None, 40.0, 25.0, None, 25.0],
				"wind_speed_10m_max": [10.0, 10.0, 10.0, 10.0, 10.0, None, 10.0],
			}
		}
		rec = extract_extreme_records_from_archive(
			payload,
			"Cairo",
			30.04,
			31.23,
			period_start="1990-01-01",
			period_end="1990-01-07",
		)
		self.assertEqual(rec.total_days_analyzed, 5)
		self.assertEqual(rec.missing_days, 2)
		self.assertEqual([e.value for e in rec.coldest_daytime_maxima], [4.5, 7.0, 12.0, 12.0])
		self.assertEqual(
			[e.date for e in rec.coldest_daytime_maxima],
			["1990-01-03", "1990-01-05", "1990-01-01", "1990-01-04"],
		)
		self.assertEqual(len({e.date for e in rec.hottest_days}), len(rec.hottest_days))
		self.assertEqual(len({e.date for e in rec.coldest_daytime_maxima}), len(rec.coldest_daytime_maxima))
		self.assertEqual(rec.data_source, "era5")

		text_ar = format_extreme_records_text(rec, UnitPreferences(), "ar")
		self.assertIn("أبرد 5 درجات عظمى نهارية", text_ar)
		self.assertIn("أبرد 5 ليالٍ (درجات صغرى)", text_ar)
		self.assertIn("1990-01-01", text_ar)
		self.assertIn("1990-01-07", text_ar)
		self.assertIn("الأيام المفقودة: 2", text_ar)
		html_ar = format_extreme_records_html(rec, UnitPreferences(), "ar")
		self.assertIn("أبرد 5 درجات عظمى نهارية", html_ar)
		self.assertIn("الأيام المفقودة", html_ar)

	def test_cache_keys_isolate_period_and_source_and_migrate_legacy_entries(self) -> None:
		with tempfile.TemporaryDirectory() as tmp:
			cache = ExtremeRecordsCache(storage_dir=tmp)
			rec_1961 = _make_record("1961-01-01", "1990-12-31", hot=44.0)
			rec_1991 = _make_record("1991-01-01", "2020-12-31", hot=47.0)
			rec_ghcn = _make_record("1930-01-01", "1939-12-31", source="ghcn_daily", hot=39.0)
			cache.put(30.04, 31.23, rec_1961)
			cache.put(30.04, 31.23, rec_1991)
			cache.put(30.04, 31.23, rec_ghcn)

			key_1961 = ExtremeRecordsCache.make_key(30.04, 31.23, "1961-01-01", "1990-12-31", "era5")
			key_1991 = ExtremeRecordsCache.make_key(30.04, 31.23, "1991-01-01", "2020-12-31", "era5")
			key_ghcn = ExtremeRecordsCache.make_key(30.04, 31.23, "1930-01-01", "1939-12-31", "ghcn_daily")
			self.assertEqual(len({key_1961, key_1991, key_ghcn}), 3)

			reloaded = ExtremeRecordsCache(storage_dir=tmp)
			self.assertEqual(
				reloaded.get(30.04, 31.23, start_date="1961-01-01", end_date="1990-12-31", source="era5").hottest_days[0].value,
				44.0,
			)
			self.assertEqual(
				reloaded.get(30.04, 31.23, start_date="1991-01-01", end_date="2020-12-31", source="era5").hottest_days[0].value,
				47.0,
			)
			ghcn = reloaded.get(30.04, 31.23, start_date="1930-01-01", end_date="1939-12-31", source="ghcn_daily")
			self.assertEqual(ghcn.data_source, "ghcn_daily")
			# Missing-period compatibility call returns preferred ERA5 record, not GHCN.
			preferred = reloaded.get(30.04, 31.23, source="era5")
			self.assertEqual(preferred.data_source, "era5")
			reloaded.invalidate(30.04, 31.23, start_date="1961-01-01", end_date="1990-12-31", source="era5")
			self.assertIsNone(
				reloaded.get(30.04, 31.23, start_date="1961-01-01", end_date="1990-12-31", source="era5")
			)
			self.assertIsNotNone(
				reloaded.get(30.04, 31.23, start_date="1991-01-01", end_date="2020-12-31", source="era5")
			)

	def test_ghcn_csv_extracts_coldest_daytime_tmax_and_skips_missing_values(self) -> None:
		csv_text = (
			"STATION,DATE,PRCP,TMAX,TMIN\n"
			"TEST,1935-01-01,0,150,-50\n"
			"TEST,1935-01-02,0,50,-100\n"
			"TEST,1935-01-03,-9999,-9999,\n"
			"TEST,1935-01-04,0,120,0\n"
			"TEST,1935-01-04,0,120,0\n"
			"TEST,1935-01-05,0,120,0\n"
			"TEST,1936-01-01,0,10,0\n"
		)
		rec = extract_extreme_records_from_ghcn_csv(
			csv_text,
			"Cairo",
			30.04,
			31.23,
			"1935-01-01",
			"1935-01-05",
			station_id="TEST",
			station_name="Cairo Test Station",
			station_distance_km=4.2,
		)
		self.assertEqual(rec.data_source, "ghcn_daily")
		self.assertEqual(rec.total_days_analyzed, 4)
		self.assertEqual(rec.missing_days, 1)
		self.assertEqual([e.value for e in rec.coldest_daytime_maxima], [5.0, 12.0, 12.0, 15.0])
		self.assertEqual([e.date for e in rec.coldest_daytime_maxima[:3]], ["1935-01-02", "1935-01-04", "1935-01-05"])
		self.assertEqual(rec.station_name, "Cairo Test Station")
		self.assertEqual(rec.station_distance_km, 4.2)


class TestV22ApiAndAiIntegration(unittest.TestCase):
	def test_api_fetch_uses_custom_period_and_isolates_cache_by_period(self) -> None:
		requests: list[dict[str, list[str]]] = []

		def _router(req: Any, timeout: int = 15) -> _FakeHttpResponse:
			qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
			requests.append(qs)
			return _FakeHttpResponse(
				{
					"daily": {
						"time": ["1961-01-01", "1975-05-05"],
						"temperature_2m_max": [30.0, 42.0],
						"temperature_2m_min": [15.0, 25.0],
						"precipitation_sum": [0.0, 12.0],
						"wind_gusts_10m_max": [20.0, 55.0],
						"wind_speed_10m_max": [10.0, 30.0],
					}
				}
			)

		with tempfile.TemporaryDirectory() as tmp:
			cache = ExtremeRecordsCache(storage_dir=tmp)
			client = OpenMeteoClient(urlopen_fn=_router)
			rec_a = client.fetch_city_extreme_records(
				30.04,
				31.23,
				"Cairo",
				extreme_cache=cache,
				start_date="1961-01-01",
				end_date="1990-12-31",
			)
			self.assertEqual(rec_a.start_date, "1961-01-01")
			self.assertEqual(rec_a.end_date, "1990-12-31")
			rec_b = client.fetch_city_extreme_records(
				30.04,
				31.23,
				"Cairo",
				extreme_cache=cache,
				start_date="1991-01-01",
				end_date="2020-12-31",
			)
			self.assertEqual(rec_b.start_date, "1991-01-01")
			self.assertEqual(len(requests), 2)
			self.assertEqual(requests[0]["start_date"], ["1961-01-01"])
			self.assertEqual(requests[0]["end_date"], ["1990-12-31"])
			self.assertEqual(requests[1]["start_date"], ["1991-01-01"])
			self.assertEqual(requests[1]["end_date"], ["2020-12-31"])
			# Exact period cache hit avoids a third network call.
			rec_a_again = client.fetch_city_extreme_records(
				30.04,
				31.23,
				"Cairo",
				extreme_cache=cache,
				start_date="1961-01-01",
				end_date="1990-12-31",
			)
			self.assertEqual(rec_a_again.start_date, "1961-01-01")
			self.assertEqual(len(requests), 2)

			with self.assertRaises(ValueError):
				client.fetch_city_extreme_records(
					30.04,
					31.23,
					"Cairo",
					start_date="1930-01-01",
					end_date="1939-12-31",
				)

	def test_ai_grounding_and_range_queries_include_coldest_daytime_highs(self) -> None:
		intent = detect_historical_query_intent("ما أبرد نهار بين عامي 1961 و 1990؟")
		self.assertTrue(intent.has_period_range)
		self.assertEqual(intent.start_date, "1961-01-01")
		self.assertEqual(intent.end_date, "1990-12-31")
		self.assertTrue(intent.wants_extremes)

		captured: dict[str, Any] = {}

		class _FakeClient:
			def fetch_city_extreme_records(self, **kwargs: Any) -> CityExtremeRecords:
				captured.update(kwargs)
				return _make_record(kwargs["start_date"], kwargs["end_date"], cold_day=1.5)

		hist_day, ext = resolve_historical_context_for_question(
			question="ما أبرد نهار بين عامي 1961 و 1990؟",
			client=_FakeClient(),
			latitude=30.04,
			longitude=31.23,
			location_name="Cairo",
		)
		self.assertIsNone(hist_day)
		self.assertIsNotNone(ext)
		self.assertEqual(captured["start_date"], "1961-01-01")
		self.assertEqual(captured["end_date"], "1990-12-31")

		stub_fc = ForecastReport(location_name="Cairo", latitude=30.04, longitude=31.23, model_id="best_match")
		ctx = build_grounding_context(stub_fc, UnitPreferences(), "ar", extreme_records=ext)
		ext_ctx = ctx["city_all_time_extreme_records_since_1940"]
		self.assertEqual(ext_ctx["archive_span"], "1961-01-01 to 1990-12-31")
		self.assertIn("top_5_coldest_daytime_highs", ext_ctx)
		self.assertEqual(ext_ctx["top_5_coldest_daytime_highs"][0]["daytime_max_temp"], "1.5 °م")
		self.assertIn("coldest_daytime_maxima", ext.to_dict())

	def test_ai_routes_entirely_pre1940_extreme_period_to_ghcn(self) -> None:
		ghcn_calls: dict[str, Any] = {}

		class _FakeGhcn:
			def fetch_pre1940_extreme_records(self, **kwargs: Any) -> CityExtremeRecords:
				ghcn_calls.update(kwargs)
				return _make_record(kwargs["start_date"], kwargs["end_date"], source="ghcn_daily")

		class _NoEra5Client:
			def fetch_city_extreme_records(self, **kwargs: Any) -> CityExtremeRecords:
				raise AssertionError("ERA5 must not be called for an entirely pre-1940 period")

		_hist, ext = resolve_historical_context_for_question(
			question="ما أبرد نهار بين عامي 1930 و 1939؟",
			client=_NoEra5Client(),
			latitude=30.04,
			longitude=31.23,
			location_name="Cairo",
			ghcn_client=_FakeGhcn(),
		)
		self.assertIsNotNone(ext)
		self.assertEqual(ghcn_calls["start_date"], "1930-01-01")
		self.assertEqual(ghcn_calls["end_date"], "1939-12-31")
		self.assertEqual(ext.data_source, "ghcn_daily")


if __name__ == "__main__":
	unittest.main()
