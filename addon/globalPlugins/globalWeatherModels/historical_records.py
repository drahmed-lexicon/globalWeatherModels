# -*- coding: utf-8 -*-
"""Historical Weather Archive (ERA5 since 1940 & NOAA GHCN-Daily pre-1940), City Extreme Records,
and Meteorological Cause Reconstruction (`historical_records.py`) (v1.9.0).

Capabilities:
  1. Single Historical Day Lookup (`1940-01-01` through yesterday via ERA5, or `1763`..`1939`
     automatically routed to NOAA GHCN-Daily ground stations in `ghcn_client.py`).
  2. Physical & Synoptic Cause Reconstruction (`historical_cause_analyzer` / `analyze_historical_cause`):
     analyzes surface pressure trends, 5-point spatial pressure gradients (Low/High center direction),
     winds, dew point spread, low/mid/high cloud layers, and shortwave solar radiation to explain
     *why* a heatwave, cold wave, rainstorm, or windstorm occurred.
  3. City Extreme Records Archive (`1940-01-01` through yesterday via ERA5, or entirely pre-1940
     ranges via NOAA GHCN-Daily): Top-5 hottest days, coldest daytime highs, coldest nights,
     wettest days, and windiest days with a customizable period, period-isolated local JSON
     caching, missing-day accounting, and top-record cause explanations.
  4. Natural-Language Historical Query Detection for Gemini Weather Q&A (`NVDA+W` -> `Q`),
     covering ERA5 (`>= 1940`), NOAA GHCN-Daily (`< 1940`), and custom year ranges.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date as dt_date, datetime, timedelta, timezone as dt_timezone
import heapq
import html
import json
import math
import os
import re
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from .bulletin_generator import _compute_spatial_gradient, bearing_to_cardinal_8
from .climate_normals import CalendarDayNormal, describe_anomaly
from .weather_data import (
	SpatialPressureGrid,
	UnitPreferences,
	_build_copy_script_and_button,
	_short_time,
	degrees_to_compass,
	describe_wmo_code,
	format_pct,
	format_precip,
	format_pressure,
	format_temp,
	format_wind_speed,
	get_translator,
)

ERA5_MIN_YEAR = 1940
ERA5_MIN_DATE = dt_date(1940, 1, 1)

HISTORICAL_MIN_YEAR = 1763
HISTORICAL_MIN_DATE = dt_date(1763, 1, 1)

# Historical extreme-records period presets (keys are stable; labels live in dialogs.py).
PERIOD_PRESET_FULL = "full"
PERIOD_PRESET_LAST10 = "last10"
PERIOD_PRESET_LAST30 = "last30"
PERIOD_PRESET_1961_1990 = "ref1961_1990"
PERIOD_PRESET_1991_2020 = "ref1991_2020"
PERIOD_PRESET_CUSTOM = "custom"
HISTORICAL_PERIOD_PRESETS: Tuple[str, ...] = (
	PERIOD_PRESET_FULL,
	PERIOD_PRESET_LAST10,
	PERIOD_PRESET_LAST30,
	PERIOD_PRESET_1961_1990,
	PERIOD_PRESET_1991_2020,
	PERIOD_PRESET_CUSTOM,
)


class HistoricalPeriodError(ValueError):
	"""Validation error for a custom historical period with a stable machine-readable code."""

	def __init__(self, code: str, message: str = "") -> None:
		self.code = code
		super().__init__(message or code)

HISTORICAL_DAY_DAILY_VARS = (
	"weather_code,"
	"temperature_2m_max,"
	"temperature_2m_min,"
	"temperature_2m_mean,"
	"precipitation_sum,"
	"wind_speed_10m_max,"
	"wind_gusts_10m_max,"
	"wind_direction_10m_dominant,"
	"sunrise,"
	"sunset"
)

HISTORICAL_DAY_CORE_HOURLY_VARS = (
	"temperature_2m,"
	"relative_humidity_2m,"
	"pressure_msl,"
	"precipitation,"
	"wind_speed_10m,"
	"wind_gusts_10m,"
	"wind_direction_10m,"
	"weather_code"
)

HISTORICAL_DAY_HOURLY_VARS = (
	"temperature_2m,"
	"relative_humidity_2m,"
	"dew_point_2m,"
	"pressure_msl,"
	"precipitation,"
	"wind_speed_10m,"
	"wind_gusts_10m,"
	"wind_direction_10m,"
	"cloud_cover_low,"
	"cloud_cover_mid,"
	"cloud_cover_high,"
	"shortwave_radiation,"
	"weather_code"
)

EXTREME_ARCHIVE_DAILY_VARS = (
	"temperature_2m_max,"
	"temperature_2m_min,"
	"precipitation_sum,"
	"wind_gusts_10m_max,"
	"wind_speed_10m_max"
)

_ARABIC_DIGITS_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

_MONTH_NAME_TO_NUM: Dict[str, int] = {
	# Arabic Gregorian & Levantine month names
	"يناير": 1, "كانون الثاني": 1, "كانون ثاني": 1,
	"فبراير": 2, "شباط": 2,
	"مارس": 3, "آذار": 3, "اذار": 3,
	"أبريل": 4, "ابريل": 4, "إبريل": 4, "نيسان": 4,
	"مايو": 5, "أيار": 5, "ايار": 5,
	"يونيو": 6, "حزيران": 6, "يونيه": 6,
	"يوليو": 7, "تموز": 7, "يوليه": 7,
	"أغسطس": 8, "اغسطس": 8, "آب": 8, "اب": 8,
	"سبتمبر": 9, "أيلول": 9, "ايلول": 9,
	"أكتوبر": 10, "اكتوبر": 10, "تشرين الأول": 10, "تشرين الاول": 10, "تشرين أول": 10,
	"نوفمبر": 11, "تشرين الثاني": 11, "تشرين ثاني": 11,
	"ديسمبر": 12, "كانون الأول": 12, "كانون الاول": 12, "كانون أول": 12,
	# English full & abbreviated month names
	"january": 1, "jan": 1,
	"february": 2, "feb": 2,
	"march": 3, "mar": 3,
	"april": 4, "apr": 4,
	"may": 5,
	"june": 6, "jun": 6,
	"july": 7, "jul": 7,
	"august": 8, "aug": 8,
	"september": 9, "sept": 9, "sep": 9,
	"october": 10, "oct": 10,
	"november": 11, "nov": 11,
	"december": 12, "dec": 12,
}

_EXTREME_KEYWORDS_AR: Tuple[str, ...] = (
	"أشد موجة", "اشد موجة", "أبرد", "ابرد", "أحر ", "احر ", "أعلى حرارة", "اعلى حرارة",
	"أعلى درجة", "اعلى درجة", "أدنى حرارة", "ادنى حرارة", "أدنى درجة", "ادنى درجة",
	"أغزر", "اغزر", "أقوى رياح", "اقوى رياح", "أعنف رياح", "أشد رياح",
	"الرقم القياسي", "الأرقام القياسية", "الارقام القياسية", "قياسي", "قياسية",
	"في تاريخ المدينة", "في تاريخ ", "تاريخيًا", "تاريخيا", "منذ 1940", "أكبر عاصفة",
)

_EXTREME_KEYWORDS_EN: Tuple[str, ...] = (
	"hottest", "coldest", "wettest", "windiest", "record high", "record low",
	"all-time", "all time", "extreme record", "historical record", "highest temperature ever",
	"lowest temperature ever", "heaviest rain", "strongest wind", "strongest gust", "since 1940",
)


def _to_float(val: Any) -> Optional[float]:
	if val is None:
		return None
	try:
		return float(val)
	except (TypeError, ValueError):
		return None


def _to_int(val: Any) -> Optional[int]:
	if val is None:
		return None
	try:
		return int(round(float(val)))
	except (TypeError, ValueError):
		return None


def _list_at(seq: Any, idx: int) -> Any:
	if isinstance(seq, list) and 0 <= idx < len(seq):
		return seq[idx]
	return None


def latest_available_archive_date(today: Optional[dt_date] = None) -> dt_date:
	"""Returns yesterday's UTC date as the latest complete historical reanalysis day."""
	ref = today or datetime.now(dt_timezone.utc).date()
	return ref - timedelta(days=1)


def select_historical_sound(sounds_dir: Optional[str] = None) -> Optional[str]:
	"""Returns `'historical'` safely only if `historical.wav` or `historical.mp3` currently exists on disk."""
	try:
		target_dir = sounds_dir or os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")
		if os.path.isfile(os.path.join(target_dir, "historical.wav")) or os.path.isfile(
			os.path.join(target_dir, "historical.mp3")
		):
			return "historical"
	except Exception:
		pass
	return None


def parse_historical_date_input(raw_date: str) -> dt_date:
	"""Parses `YYYY-MM-DD`, `YYYY/MM/DD`, `YYYY.MM.DD`, `DD/MM/YYYY`, or `DD-MM-YYYY` (Arabic digits allowed)."""
	cleaned = (raw_date or "").strip().translate(_ARABIC_DIGITS_MAP)
	cleaned = cleaned.replace("/", "-").replace(".", "-")
	parts = [p.strip() for p in cleaned.split("-") if p.strip()]
	if len(parts) != 3:
		raise ValueError("Invalid date format; expected YYYY-MM-DD.")

	try:
		if len(parts[0]) == 4:
			year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
		elif len(parts[2]) == 4:
			day, month, year = int(parts[0]), int(parts[1]), int(parts[2])
		else:
			raise ValueError("Invalid year in date; expected 4-digit year (e.g. 1992-08-15).")
		return dt_date(year, month, day)
	except HistoricalPeriodError:
		raise
	except ValueError as exc:
		raise ValueError(str(exc)) from exc


def normalize_historical_date_input(
	raw_date: str,
	today: Optional[dt_date] = None,
	allow_pre_1940: bool = True,
) -> dt_date:
	"""Parses a date input and validates it against the historical archive bounds."""
	parsed = parse_historical_date_input(raw_date)
	min_dt = HISTORICAL_MIN_DATE if allow_pre_1940 else ERA5_MIN_DATE
	max_dt = latest_available_archive_date(today)
	if parsed < min_dt or parsed > max_dt:
		raise ValueError(f"Date out of historical archive range ({min_dt.isoformat()} to {max_dt.isoformat()}).")
	return parsed


def validate_historical_period(
	start_date: str,
	end_date: str,
	today: Optional[dt_date] = None,
	allow_pre_1940: bool = True,
) -> Tuple[dt_date, dt_date]:
	"""Validates a custom start/end period (inclusive); end may not exceed yesterday.

	Raises `HistoricalPeriodError` with a stable `.code`:
	  - `invalid_date`: malformed or non-existent calendar date.
	  - `before_min`: start/end earlier than 1763-01-01 (or 1940-01-01 when `allow_pre_1940=False`).
	  - `end_in_future`: start or end later than yesterday.
	  - `start_after_end`: start date is after the end date.
	"""
	try:
		start_dt = parse_historical_date_input(start_date)
		end_dt = parse_historical_date_input(end_date)
	except ValueError as exc:
		raise HistoricalPeriodError("invalid_date", str(exc)) from exc

	min_dt = HISTORICAL_MIN_DATE if allow_pre_1940 else ERA5_MIN_DATE
	max_dt = latest_available_archive_date(today)
	if start_dt < min_dt or end_dt < min_dt:
		raise HistoricalPeriodError(
			"before_min",
			f"Period must not start before {min_dt.isoformat()}.",
		)
	if start_dt > max_dt or end_dt > max_dt:
		raise HistoricalPeriodError(
			"end_in_future",
			f"Period must not end after {max_dt.isoformat()}.",
		)
	if start_dt > end_dt:
		raise HistoricalPeriodError(
			"start_after_end",
			"Start date must be on or before the end date.",
		)
	return start_dt, end_dt


def _replace_year_safe(value: dt_date, year: int) -> dt_date:
	try:
		return value.replace(year=year)
	except ValueError:
		# Feb 29 -> Feb 28 in non-leap years.
		return value.replace(year=year, day=28)


def period_preset_dates(preset_key: str, today: Optional[dt_date] = None) -> Tuple[str, str]:
	"""Returns inclusive ISO `(start_date, end_date)` for a named historical period preset."""
	key = (preset_key or "").strip().lower()
	end_dt = latest_available_archive_date(today)
	if key == PERIOD_PRESET_FULL:
		return ERA5_MIN_DATE.isoformat(), end_dt.isoformat()
	if key == PERIOD_PRESET_LAST10:
		start_dt = _replace_year_safe(end_dt, end_dt.year - 10) + timedelta(days=1)
		return max(start_dt, ERA5_MIN_DATE).isoformat(), end_dt.isoformat()
	if key == PERIOD_PRESET_LAST30:
		start_dt = _replace_year_safe(end_dt, end_dt.year - 30) + timedelta(days=1)
		return max(start_dt, ERA5_MIN_DATE).isoformat(), end_dt.isoformat()
	if key == PERIOD_PRESET_1961_1990:
		return "1961-01-01", "1990-12-31"
	if key == PERIOD_PRESET_1991_2020:
		return "1991-01-01", "2020-12-31"
	raise ValueError(f"Unknown historical period preset: {preset_key!r}")


def extreme_period_source(start_date: Any, end_date: Any) -> str:
	"""Classifies an inclusive extreme-records period for fetching and cache isolation.

	Returns:
	  - `"ghcn_daily"` when the entire period ends before 1940-01-01 (NOAA GHCN-Daily only).
	  - `"hybrid"` when the period starts before 1940-01-01 and reaches it or later
	    (GHCN-Daily before 1940 merged with ERA5 from 1940 onward).
	  - `"era5"` when the entire period is on/after 1940-01-01 (ERA5 only).
	"""
	def _as_date(value: Any) -> dt_date:
		if isinstance(value, dt_date):
			return value
		return parse_historical_date_input(str(value))

	try:
		start_dt = _as_date(start_date)
		end_dt = _as_date(end_date)
	except ValueError:
		return "era5"
	if end_dt < ERA5_MIN_DATE:
		return "ghcn_daily"
	if start_dt < ERA5_MIN_DATE <= end_dt:
		return "hybrid"
	return "era5"


PRE1940_UNAVAILABLE_WARNING_AR = (
	"لم تتوفر بيانات محطات GHCN-Daily قبل 1940 لهذه المدينة، "
	"لذا عُرضت البيانات المتاحة من 1940 فقط."
)
PRE1940_UNAVAILABLE_WARNING_EN = (
	"No GHCN-Daily station data before 1940 were available for this city, "
	"so only the available data from 1940 onward are shown."
)


def pre1940_unavailable_warning(lang_preference: str = "auto") -> str:
	"""Returns the localized explicit warning shown/spoken when pre-1940 GHCN data is unavailable."""
	_tr, lang = get_translator(lang_preference)
	return PRE1940_UNAVAILABLE_WARNING_AR if lang == "ar" else PRE1940_UNAVAILABLE_WARNING_EN


@dataclass
class HistoricalHourRecord:
	"""Single hourly reanalysis observation for a historical date."""

	time: str
	temperature_c: Optional[float] = None
	humidity_pct: Optional[float] = None
	dew_point_c: Optional[float] = None
	pressure_msl_hpa: Optional[float] = None
	precipitation_mm: Optional[float] = None
	wind_speed_kmh: Optional[float] = None
	wind_gusts_kmh: Optional[float] = None
	wind_direction_deg: Optional[float] = None
	cloud_cover_low_pct: Optional[float] = None
	cloud_cover_mid_pct: Optional[float] = None
	cloud_cover_high_pct: Optional[float] = None
	shortwave_radiation_wm2: Optional[float] = None
	weather_code: Optional[int] = None


@dataclass
class HistoricalCauseDiagnostics:
	"""Physical & synoptic diagnostics extracted for a historical weather event."""

	pressure_mean_hpa: Optional[float] = None
	pressure_min_hpa: Optional[float] = None
	pressure_max_hpa: Optional[float] = None
	pressure_change_24h_hpa: Optional[float] = None
	pressure_gradient_hpa_100km: Optional[float] = None
	low_center_bearing_deg: Optional[float] = None
	high_center_bearing_deg: Optional[float] = None
	low_center_direction_ar: str = ""
	low_center_direction_en: str = ""
	high_center_direction_ar: str = ""
	high_center_direction_en: str = ""
	dominant_wind_dir_deg: Optional[float] = None
	wind_mean_kmh: Optional[float] = None
	wind_max_kmh: Optional[float] = None
	wind_gusts_max_kmh: Optional[float] = None
	dew_point_mean_c: Optional[float] = None
	dew_point_depression_c: Optional[float] = None
	humidity_mean_pct: Optional[float] = None
	cloud_low_mean_pct: Optional[float] = None
	cloud_mid_mean_pct: Optional[float] = None
	cloud_high_mean_pct: Optional[float] = None
	shortwave_peak_wm2: Optional[float] = None

	def to_dict(self) -> Dict[str, Any]:
		return asdict(self)

	@classmethod
	def from_dict(cls, raw: Dict[str, Any]) -> "HistoricalCauseDiagnostics":
		return cls(
			pressure_mean_hpa=_to_float(raw.get("pressure_mean_hpa")),
			pressure_min_hpa=_to_float(raw.get("pressure_min_hpa")),
			pressure_max_hpa=_to_float(raw.get("pressure_max_hpa")),
			pressure_change_24h_hpa=_to_float(raw.get("pressure_change_24h_hpa")),
			pressure_gradient_hpa_100km=_to_float(raw.get("pressure_gradient_hpa_100km")),
			low_center_bearing_deg=_to_float(raw.get("low_center_bearing_deg")),
			high_center_bearing_deg=_to_float(raw.get("high_center_bearing_deg")),
			low_center_direction_ar=str(raw.get("low_center_direction_ar") or ""),
			low_center_direction_en=str(raw.get("low_center_direction_en") or ""),
			high_center_direction_ar=str(raw.get("high_center_direction_ar") or ""),
			high_center_direction_en=str(raw.get("high_center_direction_en") or ""),
			dominant_wind_dir_deg=_to_float(raw.get("dominant_wind_dir_deg")),
			wind_mean_kmh=_to_float(raw.get("wind_mean_kmh")),
			wind_max_kmh=_to_float(raw.get("wind_max_kmh")),
			wind_gusts_max_kmh=_to_float(raw.get("wind_gusts_max_kmh")),
			dew_point_mean_c=_to_float(raw.get("dew_point_mean_c")),
			dew_point_depression_c=_to_float(raw.get("dew_point_depression_c")),
			humidity_mean_pct=_to_float(raw.get("humidity_mean_pct")),
			cloud_low_mean_pct=_to_float(raw.get("cloud_low_mean_pct")),
			cloud_mid_mean_pct=_to_float(raw.get("cloud_mid_mean_pct")),
			cloud_high_mean_pct=_to_float(raw.get("cloud_high_mean_pct")),
			shortwave_peak_wm2=_to_float(raw.get("shortwave_peak_wm2")),
		)


@dataclass
class HistoricalCauseAnalysis:
	"""Scientific cause reconstruction for an ERA5 historical day or city extreme record."""

	event_category: str
	mechanism_code: str
	headline_ar: str
	headline_en: str
	summary_ar: str
	summary_en: str
	factors_ar: List[str] = field(default_factory=list)
	factors_en: List[str] = field(default_factory=list)
	diagnostics: HistoricalCauseDiagnostics = field(default_factory=HistoricalCauseDiagnostics)

	def headline(self, lang: str = "ar") -> str:
		return self.headline_ar if lang == "ar" else self.headline_en

	def summary(self, lang: str = "ar") -> str:
		return self.summary_ar if lang == "ar" else self.summary_en

	def factors(self, lang: str = "ar") -> List[str]:
		return self.factors_ar if lang == "ar" else self.factors_en

	def to_dict(self) -> Dict[str, Any]:
		return {
			"event_category": self.event_category,
			"mechanism_code": self.mechanism_code,
			"headline_ar": self.headline_ar,
			"headline_en": self.headline_en,
			"summary_ar": self.summary_ar,
			"summary_en": self.summary_en,
			"factors_ar": list(self.factors_ar),
			"factors_en": list(self.factors_en),
			"diagnostics": self.diagnostics.to_dict(),
		}

	@classmethod
	def from_dict(cls, raw: Dict[str, Any]) -> "HistoricalCauseAnalysis":
		diag_raw = raw.get("diagnostics") if isinstance(raw.get("diagnostics"), dict) else {}
		return cls(
			event_category=str(raw.get("event_category") or "normal_day"),
			mechanism_code=str(raw.get("mechanism_code") or "transitional_pattern"),
			headline_ar=str(raw.get("headline_ar") or ""),
			headline_en=str(raw.get("headline_en") or ""),
			summary_ar=str(raw.get("summary_ar") or ""),
			summary_en=str(raw.get("summary_en") or ""),
			factors_ar=[str(x) for x in (raw.get("factors_ar") or [])],
			factors_en=[str(x) for x in (raw.get("factors_en") or [])],
			diagnostics=HistoricalCauseDiagnostics.from_dict(diag_raw),
		)


@dataclass
class HistoricalDayReport:
	"""Complete meteorological summary for a specific historical date (ERA5 >=1940 or GHCN-Daily <1940)."""

	location_name: str
	latitude: float
	longitude: float
	timezone: str
	date: str
	weather_code: Optional[int] = None
	temp_max_c: Optional[float] = None
	temp_min_c: Optional[float] = None
	temp_mean_c: Optional[float] = None
	precip_sum_mm: Optional[float] = None
	wind_max_kmh: Optional[float] = None
	wind_gusts_max_kmh: Optional[float] = None
	wind_dir_dominant_deg: Optional[float] = None
	pressure_mean_hpa: Optional[float] = None
	pressure_min_hpa: Optional[float] = None
	pressure_max_hpa: Optional[float] = None
	humidity_mean_pct: Optional[float] = None
	humidity_min_pct: Optional[float] = None
	humidity_max_pct: Optional[float] = None
	sunrise: str = ""
	sunset: str = ""
	normal_mean_c: Optional[float] = None
	normal_max_c: Optional[float] = None
	normal_min_c: Optional[float] = None
	anomaly_mean_c: Optional[float] = None
	data_source: str = "era5"
	station_id: Optional[str] = None
	station_name: Optional[str] = None
	station_distance_km: Optional[float] = None
	station_elevation_m: Optional[float] = None
	is_regional_fallback: bool = False
	snowfall_mm: Optional[float] = None
	snow_depth_mm: Optional[float] = None
	cause_analysis: Optional[HistoricalCauseAnalysis] = None
	ai_cause_narrative: Optional[str] = None
	hourly: List[HistoricalHourRecord] = field(default_factory=list)


@dataclass
class ExtremeRecordEntry:
	"""A single ranked all-time extreme day for a city, tagged with its data source and station."""

	rank: int
	date: str
	value: float
	source: str = ""
	station_name: str = ""
	station_distance_km: Optional[float] = None


@dataclass
class CityExtremeRecords:
	"""Top-5 meteorological records for a city over a customizable inclusive period."""

	location_name: str
	latitude: float
	longitude: float
	start_date: str
	end_date: str
	total_days_analyzed: int
	fetched_at: str
	hottest_days: List[ExtremeRecordEntry] = field(default_factory=list)
	coldest_daytime_maxima: List[ExtremeRecordEntry] = field(default_factory=list)
	coldest_nights: List[ExtremeRecordEntry] = field(default_factory=list)
	wettest_days: List[ExtremeRecordEntry] = field(default_factory=list)
	windiest_days: List[ExtremeRecordEntry] = field(default_factory=list)
	top_record_causes: Dict[str, HistoricalCauseAnalysis] = field(default_factory=dict)
	data_source: str = "era5"
	station_id: str = ""
	station_name: str = ""
	station_distance_km: Optional[float] = None
	participating_stations: List[Dict[str, Any]] = field(default_factory=list)
	gap_filled_days: int = 0
	regional_fallback_used: bool = False
	effective_start_date: str = ""
	effective_end_date: str = ""
	pre_1940_days_fetched: int = 0
	pre1940_unavailable: bool = False
	pre1940_unavailable_detail: str = ""

	@property
	def coverage_pct(self) -> float:
		"""Percentage of calendar days in the requested period covered by valid observations."""
		expected = self.expected_days
		if expected <= 0:
			return 0.0
		return round(min(100.0, (100.0 * max(0, int(self.total_days_analyzed))) / float(expected)), 1)

	@property
	def expected_days(self) -> int:
		"""Number of calendar days in the requested inclusive period (0 if unknown)."""
		try:
			start_dt = parse_historical_date_input(self.start_date)
			end_dt = parse_historical_date_input(self.end_date)
		except ValueError:
			return 0
		if end_dt < start_dt:
			return 0
		return (end_dt - start_dt).days + 1

	@property
	def missing_days(self) -> int:
		"""Count of calendar days in the period with no valid analyzed observation."""
		expected = self.expected_days
		if expected <= 0:
			return 0
		return max(0, expected - max(0, int(self.total_days_analyzed)))

	@property
	def available_start_date(self) -> str:
		"""First date actually available in the analyzed series (falls back to requested start)."""
		return self.effective_start_date or self.start_date

	@property
	def available_end_date(self) -> str:
		"""Last date actually available in the analyzed series (falls back to requested end)."""
		return self.effective_end_date or self.end_date

	@property
	def has_ghcn_station(self) -> bool:
		"""True when any GHCN-Daily station metadata is attached to this record set."""
		return bool(self.station_name or self.station_id or self.station_distance_km is not None)

	def to_dict(self) -> Dict[str, Any]:
		return {
			"location_name": self.location_name,
			"latitude": self.latitude,
			"longitude": self.longitude,
			"start_date": self.start_date,
			"end_date": self.end_date,
			"total_days_analyzed": self.total_days_analyzed,
			"fetched_at": self.fetched_at,
			"hottest_days": [asdict(e) for e in self.hottest_days],
			"coldest_daytime_maxima": [asdict(e) for e in self.coldest_daytime_maxima],
			"coldest_nights": [asdict(e) for e in self.coldest_nights],
			"wettest_days": [asdict(e) for e in self.wettest_days],
			"windiest_days": [asdict(e) for e in self.windiest_days],
			"top_record_causes": {k: v.to_dict() for k, v in self.top_record_causes.items()},
			"data_source": self.data_source,
			"station_id": self.station_id,
			"station_name": self.station_name,
			"station_distance_km": self.station_distance_km,
			"participating_stations": list(self.participating_stations),
			"gap_filled_days": int(self.gap_filled_days),
			"regional_fallback_used": bool(self.regional_fallback_used),
			"effective_start_date": self.effective_start_date,
			"effective_end_date": self.effective_end_date,
			"pre_1940_days_fetched": self.pre_1940_days_fetched,
			"pre1940_unavailable": self.pre1940_unavailable,
			"pre1940_unavailable_detail": self.pre1940_unavailable_detail,
		}

	@classmethod
	def from_dict(cls, raw: Dict[str, Any]) -> "CityExtremeRecords":
		def _parse_entries(key: str) -> List[ExtremeRecordEntry]:
			arr = raw.get(key)
			if not isinstance(arr, list):
				return []
			out: List[ExtremeRecordEntry] = []
			for idx, item in enumerate(arr, start=1):
				if isinstance(item, dict) and item.get("date") is not None and item.get("value") is not None:
					raw_edist = item.get("station_distance_km")
					try:
						edist = float(raw_edist) if raw_edist is not None else None
					except (TypeError, ValueError):
						edist = None
					out.append(
						ExtremeRecordEntry(
							rank=int(item.get("rank") or idx),
							date=str(item["date"]),
							value=float(item["value"]),
							source=str(item.get("source") or ""),
							station_name=str(item.get("station_name") or ""),
							station_distance_km=edist,
						)
					)
			return out

		causes_raw = raw.get("top_record_causes")
		parsed_causes: Dict[str, HistoricalCauseAnalysis] = {}
		if isinstance(causes_raw, dict):
			for k, val in causes_raw.items():
				if isinstance(val, dict):
					parsed_causes[str(k)] = HistoricalCauseAnalysis.from_dict(val)

		raw_dist = raw.get("station_distance_km")
		try:
			station_distance = float(raw_dist) if raw_dist is not None else None
		except (TypeError, ValueError):
			station_distance = None
		data_source = str(raw.get("data_source") or "era5")
		try:
			total_days = int(raw.get("total_days_analyzed") or 0)
		except (TypeError, ValueError):
			total_days = 0
		raw_pre = raw.get("pre_1940_days_fetched")
		try:
			pre_days = int(raw_pre) if raw_pre is not None else (total_days if data_source == "ghcn_daily" else 0)
		except (TypeError, ValueError):
			pre_days = 0
		return cls(
			location_name=str(raw.get("location_name") or ""),
			latitude=float(raw.get("latitude") or 0.0),
			longitude=float(raw.get("longitude") or 0.0),
			start_date=str(raw.get("start_date") or "1940-01-01"),
			end_date=str(raw.get("end_date") or ""),
			total_days_analyzed=total_days,
			fetched_at=str(raw.get("fetched_at") or ""),
			hottest_days=_parse_entries("hottest_days"),
			coldest_daytime_maxima=_parse_entries("coldest_daytime_maxima"),
			coldest_nights=_parse_entries("coldest_nights"),
			wettest_days=_parse_entries("wettest_days"),
			windiest_days=_parse_entries("windiest_days"),
			top_record_causes=parsed_causes,
			data_source=data_source,
			station_id=str(raw.get("station_id") or ""),
			station_name=str(raw.get("station_name") or ""),
			station_distance_km=station_distance,
			participating_stations=[
				dict(st) for st in (raw.get("participating_stations") or []) if isinstance(st, dict)
			],
			gap_filled_days=max(0, int(raw.get("gap_filled_days") or 0)),
			regional_fallback_used=bool(raw.get("regional_fallback_used", False)),
			effective_start_date=str(raw.get("effective_start_date") or ""),
			effective_end_date=str(raw.get("effective_end_date") or ""),
			pre_1940_days_fetched=max(0, pre_days),
			pre1940_unavailable=bool(raw.get("pre1940_unavailable", False)),
			pre1940_unavailable_detail=str(raw.get("pre1940_unavailable_detail") or ""),
		)


class ExtremeRecordsCache:
	"""Permanent local JSON cache (`globalWeatherModels_extreme_records.json`) for city extreme records.

	Cache keys isolate every requested period and source:
	`(location_key, start_date, end_date, source)`.  Legacy latitude/longitude-only
	entries are migrated to the new key format on load, while a no-period `get()`
	still returns the preferred cached ERA5 record for backwards compatibility.
	"""

	FILENAME = "globalWeatherModels_extreme_records.json"

	def __init__(self, storage_dir: Optional[str] = None) -> None:
		self._storage_dir = storage_dir
		self._lock = threading.RLock()
		self._mem: Dict[str, CityExtremeRecords] = {}
		self._loaded = False

	@property
	def file_path(self) -> Optional[str]:
		if not self._storage_dir:
			return None
		return os.path.join(self._storage_dir, self.FILENAME)

	@staticmethod
	def make_location_key(latitude: float, longitude: float) -> str:
		return f"{round(float(latitude), 2):.2f},{round(float(longitude), 2):.2f}"

	@staticmethod
	def make_key(
		latitude: float,
		longitude: float,
		start_date: str = "",
		end_date: str = "",
		source: str = "era5",
	) -> str:
		base = ExtremeRecordsCache.make_location_key(latitude, longitude)
		start_s = (start_date or "").strip()
		end_s = (end_date or "").strip()
		source_s = (source or "era5").strip().lower() or "era5"
		if start_s or end_s:
			return f"{base}:{start_s}:{end_s}:{source_s}"
		return base

	def _ensure_loaded(self) -> None:
		with self._lock:
			if self._loaded:
				return
			self._loaded = True
			path = self.file_path
			if not path or not os.path.isfile(path):
				return
			try:
				with open(path, "r", encoding="utf-8") as fp:
					raw = json.load(fp)
				if isinstance(raw, dict):
					for k, item in raw.items():
						if not isinstance(item, dict):
							continue
						rec = CityExtremeRecords.from_dict(item)
						key_s = str(k)
						if ":" not in key_s:
							# Migrate legacy lat/lon-only key to period+source key.
							key_s = self.make_key(
								rec.latitude,
								rec.longitude,
								rec.start_date,
								rec.end_date,
								rec.data_source or "era5",
							)
						self._mem[key_s] = rec
			except Exception:
				self._mem = {}

	def _persist(self) -> None:
		with self._lock:
			path = self.file_path
			if not path:
				return
			try:
				os.makedirs(os.path.dirname(path), exist_ok=True)
				tmp = f"{path}.tmp.{threading.get_ident()}"
				payload = {k: rec.to_dict() for k, rec in self._mem.items()}
				with open(tmp, "w", encoding="utf-8") as fp:
					json.dump(payload, fp, ensure_ascii=False, indent=2)
				os.replace(tmp, path)
			except Exception:
				pass

	def get(
		self,
		latitude: float,
		longitude: float,
		location_name: str = "",
		start_date: str = "",
		end_date: str = "",
		source: str = "era5",
	) -> Optional[CityExtremeRecords]:
		self._ensure_loaded()
		base = self.make_location_key(latitude, longitude)
		has_period = bool((start_date or "").strip() or (end_date or "").strip())
		key = self.make_key(latitude, longitude, start_date, end_date, source)
		with self._lock:
			rec = self._mem.get(key)
			if rec is None and not has_period:
				source_s = (source or "era5").strip().lower() or "era5"
				candidates: List[CityExtremeRecords] = []
				for k, item in self._mem.items():
					if k == base or k.startswith(base + ":"):
						item_source = (item.data_source or "era5").strip().lower() or "era5"
						if item_source == source_s:
							candidates.append(item)
				if candidates:
					# Prefer the default full 1940+ ERA5 archive, then the newest record.
					candidates.sort(
						key=lambda r: (
							r.start_date == ERA5_MIN_DATE.isoformat(),
							r.end_date,
							r.fetched_at,
						),
						reverse=True,
					)
					rec = candidates[0]
			if rec is None:
				return None
			if location_name and rec.location_name != location_name:
				rec.location_name = location_name
			return rec

	def put(
		self,
		latitude: float,
		longitude: float,
		records: CityExtremeRecords,
		start_date: Optional[str] = None,
		end_date: Optional[str] = None,
		source: Optional[str] = None,
	) -> None:
		self._ensure_loaded()
		start_s = records.start_date if start_date is None else start_date
		end_s = records.end_date if end_date is None else end_date
		source_s = (records.data_source or "era5") if source is None else source
		key = self.make_key(latitude, longitude, start_s, end_s, source_s)
		base = self.make_location_key(latitude, longitude)
		with self._lock:
			# Drop an unmigrated legacy key for this location to avoid stale duplicates.
			if base in self._mem:
				del self._mem[base]
			self._mem[key] = records
			self._persist()

	def invalidate(
		self,
		latitude: float,
		longitude: float,
		start_date: str = "",
		end_date: str = "",
		source: str = "",
	) -> None:
		self._ensure_loaded()
		base = self.make_location_key(latitude, longitude)
		start_s = (start_date or "").strip()
		end_s = (end_date or "").strip()
		source_s = (source or "").strip().lower()
		with self._lock:
			keys: List[str] = []
			if start_s and end_s and source_s:
				key = self.make_key(latitude, longitude, start_s, end_s, source_s)
				if key in self._mem:
					keys = [key]
			else:
				for k, rec in self._mem.items():
					if k != base and not k.startswith(base + ":"):
						continue
					if start_s and rec.start_date != start_s:
						continue
					if end_s and rec.end_date != end_s:
						continue
					if source_s and ((rec.data_source or "era5").strip().lower() or "era5") != source_s:
						continue
					keys.append(k)
			removed = bool(keys)
			for k in keys:
				self._mem.pop(k, None)
			if removed:
				self._persist()


def _mean_or_none(vals: List[Optional[float]]) -> Optional[float]:
	clean = [v for v in vals if v is not None]
	return (sum(clean) / len(clean)) if clean else None


def _compute_vector_wind_dir(hourly: List[HistoricalHourRecord], fallback: Optional[float]) -> Optional[float]:
	sum_sin = 0.0
	sum_cos = 0.0
	count = 0
	for h in hourly:
		if h.wind_direction_deg is None:
			continue
		wt = max(1.0, float(h.wind_speed_kmh or 1.0))
		rad = math.radians(float(h.wind_direction_deg))
		sum_sin += wt * math.sin(rad)
		sum_cos += wt * math.cos(rad)
		count += 1
	if count == 0 or (abs(sum_sin) < 1e-6 and abs(sum_cos) < 1e-6):
		return fallback
	return round((math.degrees(math.atan2(sum_sin, sum_cos)) + 360.0) % 360.0, 1)


def _is_warm_advection_sector(deg: Optional[float], latitude: float) -> bool:
	if deg is None:
		return False
	d = float(deg) % 360.0
	if float(latitude) >= 0.0:
		# Northern Hemisphere: East-Southeast -> South -> West-Southwest carries warm/desert continental air
		return 100.0 <= d <= 255.0
	# Southern Hemisphere: Equatorward (Northwest -> North -> Northeast)
	return d >= 285.0 or d <= 75.0


def _is_cold_advection_sector(deg: Optional[float], latitude: float) -> bool:
	if deg is None:
		return False
	d = float(deg) % 360.0
	if float(latitude) >= 0.0:
		# Northern Hemisphere: Northwest -> North -> Northeast carries polar/continental cold air
		return d >= 285.0 or d <= 75.0
	# Southern Hemisphere: Poleward (Southeast -> South -> Southwest)
	return 105.0 <= d <= 255.0


def analyze_historical_cause(
	report: HistoricalDayReport,
	spatial_pressure: Optional[SpatialPressureGrid] = None,
	prev_day_pressure_mean_hpa: Optional[float] = None,
	event_hint: Optional[str] = None,
	units: Optional[UnitPreferences] = None,
	lang_preference: str = "auto",
) -> HistoricalCauseAnalysis:
	"""Reconstructs the synoptic and physical causes behind an ERA5 historical weather day."""
	u = units or UnitPreferences()
	tr_ar, _ = get_translator("ar")
	tr_en, _ = get_translator("en")

	hourly = report.hourly or []
	press_vals = [h.pressure_msl_hpa for h in hourly if h.pressure_msl_hpa is not None]
	wind_vals = [h.wind_speed_kmh for h in hourly if h.wind_speed_kmh is not None]
	gust_vals = [h.wind_gusts_kmh for h in hourly if h.wind_gusts_kmh is not None]
	dew_vals = [h.dew_point_c for h in hourly if h.dew_point_c is not None]
	low_clouds = [h.cloud_cover_low_pct for h in hourly if h.cloud_cover_low_pct is not None]
	mid_clouds = [h.cloud_cover_mid_pct for h in hourly if h.cloud_cover_mid_pct is not None]
	high_clouds = [h.cloud_cover_high_pct for h in hourly if h.cloud_cover_high_pct is not None]
	rad_vals = [h.shortwave_radiation_wm2 for h in hourly if h.shortwave_radiation_wm2 is not None]

	p_mean = report.pressure_mean_hpa if report.pressure_mean_hpa is not None else (_mean_or_none(press_vals) if press_vals else None)
	p_min = report.pressure_min_hpa if report.pressure_min_hpa is not None else (min(press_vals) if press_vals else p_mean)
	p_max = report.pressure_max_hpa if report.pressure_max_hpa is not None else (max(press_vals) if press_vals else p_mean)

	p_change_24h: Optional[float] = None
	if prev_day_pressure_mean_hpa is not None and p_min is not None and p_mean is not None:
		# Use deeper of mean shift or drop to minimum pressure when examining storm passages
		ref_p = p_min if (p_mean - prev_day_pressure_mean_hpa) <= -1.5 or p_min <= 1010.0 else p_mean
		p_change_24h = round(ref_p - prev_day_pressure_mean_hpa, 1)
	elif len(press_vals) >= 4:
		p_change_24h = round(press_vals[-1] - press_vals[0], 1)

	grad_mag, low_bearing, high_bearing = _compute_spatial_gradient(spatial_pressure, report.latitude)
	low_dir_ar = bearing_to_cardinal_8(low_bearing, "ar") if low_bearing is not None else ""
	low_dir_en = bearing_to_cardinal_8(low_bearing, "en") if low_bearing is not None else ""
	high_dir_ar = bearing_to_cardinal_8(high_bearing, "ar") if high_bearing is not None else ""
	high_dir_en = bearing_to_cardinal_8(high_bearing, "en") if high_bearing is not None else ""

	wind_dir = _compute_vector_wind_dir(hourly, report.wind_dir_dominant_deg)
	wind_mean = round(sum(wind_vals) / len(wind_vals), 1) if wind_vals else (
		round(0.72 * report.wind_max_kmh, 1) if report.wind_max_kmh is not None else None
	)
	wind_max = report.wind_max_kmh if report.wind_max_kmh is not None else (round(max(wind_vals), 1) if wind_vals else None)
	gust_max = report.wind_gusts_max_kmh if report.wind_gusts_max_kmh is not None else (round(max(gust_vals), 1) if gust_vals else None)

	dew_mean = round(sum(dew_vals) / len(dew_vals), 1) if dew_vals else None
	dew_spread: Optional[float] = None
	if dew_mean is not None and report.temp_mean_c is not None:
		dew_spread = round(report.temp_mean_c - dew_mean, 1)
	elif dew_mean is not None and report.temp_max_c is not None:
		dew_spread = round(report.temp_max_c - dew_mean, 1)

	cloud_low_mean = round(sum(low_clouds) / len(low_clouds), 0) if low_clouds else None
	cloud_mid_mean = round(sum(mid_clouds) / len(mid_clouds), 0) if mid_clouds else None
	cloud_high_mean = round(sum(high_clouds) / len(high_clouds), 0) if high_clouds else None
	rad_peak = round(max(rad_vals), 0) if rad_vals else None

	diag = HistoricalCauseDiagnostics(
		pressure_mean_hpa=round(p_mean, 1) if p_mean is not None else None,
		pressure_min_hpa=round(p_min, 1) if p_min is not None else None,
		pressure_max_hpa=round(p_max, 1) if p_max is not None else None,
		pressure_change_24h_hpa=p_change_24h,
		pressure_gradient_hpa_100km=grad_mag,
		low_center_bearing_deg=low_bearing,
		high_center_bearing_deg=high_bearing,
		low_center_direction_ar=low_dir_ar,
		low_center_direction_en=low_dir_en,
		high_center_direction_ar=high_dir_ar,
		high_center_direction_en=high_dir_en,
		dominant_wind_dir_deg=wind_dir,
		wind_mean_kmh=wind_mean,
		wind_max_kmh=wind_max,
		wind_gusts_max_kmh=gust_max,
		dew_point_mean_c=dew_mean,
		dew_point_depression_c=dew_spread,
		humidity_mean_pct=report.humidity_mean_pct,
		cloud_low_mean_pct=cloud_low_mean,
		cloud_mid_mean_pct=cloud_mid_mean,
		cloud_high_mean_pct=cloud_high_mean,
		shortwave_peak_wm2=rad_peak,
	)

	# 1. Classify event category
	psum = float(report.precip_sum_mm or 0.0)
	tmax = report.temp_max_c
	tmin = report.temp_min_c
	anom = report.anomaly_mean_c
	wcode = report.weather_code

	hint = (event_hint or "").strip().lower()
	if hint in ("heatwave", "cold_wave", "rainstorm", "windstorm"):
		category = hint
	elif psum >= 10.0 or wcode in {63, 65, 67, 73, 75, 81, 82, 86, 95, 96, 99}:
		category = "rainstorm"
	elif tmax is not None and (tmax >= 35.0 or (anom is not None and anom >= 4.5 and tmax >= 27.0)) and psum < 3.0:
		category = "heatwave"
	elif tmin is not None and (tmin <= 4.0 or (anom is not None and anom <= -4.5)):
		category = "cold_wave"
	elif (gust_max is not None and gust_max >= 55.0) or (wind_max is not None and wind_max >= 42.0):
		category = "windstorm"
	else:
		category = "normal_day"

	# Helpers for readable values in both languages
	compass_ar = degrees_to_compass(wind_dir, tr_ar, include_degrees=False) if wind_dir is not None else "متقلبة الاتجاه"
	compass_en = degrees_to_compass(wind_dir, tr_en, include_degrees=False) if wind_dir is not None else "variable"

	factors_ar: List[str] = []
	factors_en: List[str] = []
	if p_mean is not None:
		p_str_ar = format_pressure(p_mean, u, tr_ar)
		p_str_en = format_pressure(p_mean, u, tr_en)
		chg_ar = ""
		chg_en = ""
		if p_change_24h is not None and abs(p_change_24h) >= 0.4:
			sign = "+" if p_change_24h > 0 else ""
			chg_ar = f" (تغيّر 24 ساعة: {sign}{p_change_24h:.1f} هكتوباسكال)"
			chg_en = f" (24h change: {sign}{p_change_24h:.1f} hPa)"
		factors_ar.append(f"متوسط الضغط الجوي: {p_str_ar} (الأدنى {format_pressure(p_min, u, tr_ar)}){chg_ar}.")
		factors_en.append(f"Mean sea-level pressure: {p_str_en} (min {format_pressure(p_min, u, tr_en)}){chg_en}.")

	if low_bearing is not None and grad_mag is not None and grad_mag >= 0.20:
		factors_ar.append(
			f"التدرج المكاني للضغط الجوي ({grad_mag:.2f} هكتوباسكال/100 كم): أقل ضغط يتمركز إلى {low_dir_ar} وأعلى ضغط إلى {high_dir_ar}."
		)
		factors_en.append(
			f"Spatial pressure gradient ({grad_mag:.2f} hPa/100 km): lowest pressure centered toward {low_dir_en}, highest pressure toward {high_dir_en}."
		)

	if wind_max is not None:
		w_str_ar = f"{compass_ar} (متوسط {format_wind_speed(wind_mean, u, tr_ar)}، أقصى {format_wind_speed(wind_max, u, tr_ar)}"
		w_str_en = f"{compass_en} winds (mean {format_wind_speed(wind_mean, u, tr_en)}, max {format_wind_speed(wind_max, u, tr_en)}"
		if gust_max is not None:
			w_str_ar += f"، وهبات {format_wind_speed(gust_max, u, tr_ar)}"
			w_str_en += f", gusts {format_wind_speed(gust_max, u, tr_en)}"
		factors_ar.append(w_str_ar + ").")
		factors_en.append(w_str_en + ").")

	if dew_mean is not None or report.humidity_mean_pct is not None:
		dp_ar = format_temp(dew_mean, u, tr_ar) if dew_mean is not None else "-"
		dp_en = format_temp(dew_mean, u, tr_en) if dew_mean is not None else "-"
		rh_ar = format_pct(report.humidity_mean_pct, tr_ar) if report.humidity_mean_pct is not None else "-"
		rh_en = format_pct(report.humidity_mean_pct, tr_en) if report.humidity_mean_pct is not None else "-"
		spr_ar = f"، وفارق نقطة الندى {dew_spread:.1f}°م" if dew_spread is not None else ""
		spr_en = f", dew-point depression {dew_spread:.1f}°C" if dew_spread is not None else ""
		factors_ar.append(f"الرطوبة ونقطة الندى: متوسط نقطة الندى {dp_ar}، ومتوسط الرطوبة النسبية {rh_ar}{spr_ar}.")
		factors_en.append(f"Moisture & dew point: mean dew point {dp_en}, mean RH {rh_en}{spr_en}.")

	if cloud_low_mean is not None or cloud_mid_mean is not None or cloud_high_mean is not None:
		cl_ar = format_pct(cloud_low_mean, tr_ar) if cloud_low_mean is not None else "-"
		cm_ar = format_pct(cloud_mid_mean, tr_ar) if cloud_mid_mean is not None else "-"
		ch_ar = format_pct(cloud_high_mean, tr_ar) if cloud_high_mean is not None else "-"
		factors_ar.append(f"الغطاء السحابي الطبقي: سحب منخفضة {cl_ar}، متوسطة {cm_ar}، وعالية {ch_ar}.")
		cl_en = format_pct(cloud_low_mean, tr_en) if cloud_low_mean is not None else "-"
		cm_en = format_pct(cloud_mid_mean, tr_en) if cloud_mid_mean is not None else "-"
		ch_en = format_pct(cloud_high_mean, tr_en) if cloud_high_mean is not None else "-"
		factors_en.append(f"Cloud layers: low {cl_en}, mid {cm_en}, high {ch_en}.")

	if rad_peak is not None:
		factors_ar.append(f"ذروة الإشعاع الشمسي القصير الموجة: {rad_peak:.0f} واط/م².")
		factors_en.append(f"Peak shortwave solar radiation: {rad_peak:.0f} W/m².")

	# 2. Reconstruct physical cause mechanism per event category
	if category == "heatwave":
		khamasin_score = 0
		dome_score = 0
		if _is_warm_advection_sector(wind_dir, report.latitude):
			khamasin_score += 2
		if wind_mean is not None and wind_mean >= 15.0:
			khamasin_score += 2
		elif wind_mean is not None and wind_mean <= 11.0:
			dome_score += 2
		if (p_min is not None and p_min <= 1012.5) or (p_change_24h is not None and p_change_24h <= -1.5):
			khamasin_score += 2
		elif p_mean is not None and p_mean >= 1015.5:
			dome_score += 2
		if low_bearing is not None and (200.0 <= low_bearing <= 330.0):
			khamasin_score += 1
		if dew_spread is not None and dew_spread >= 16.0:
			khamasin_score += 1
		if (cloud_low_mean is not None and cloud_low_mean <= 20.0) and (rad_peak is None or rad_peak >= 650.0):
			dome_score += 1

		if khamasin_score > dome_score:
			mech = "khamasin_desert_advection"
			low_loc_ar = f" مع تمركز منخفض حراري/سطحي إلى {low_dir_ar}" if low_dir_ar else ""
			low_loc_en = f" drawn by a thermal/surface low positioned toward {low_dir_en}" if low_dir_en else ""
			headline_ar = "تدفق رياح صحراوية/جنوبية حارة وجافة (خماسينية) مع منخفض حراري"
			headline_en = "Hot Dry Desert / Khamasin Wind Advection Driven by a Thermal Low"
			summary_ar = (
				f"تفسّر المعطيات موجة الحر هذه بتأثر المنطقة برياح {compass_ar} حارة وجافة نشطة"
				f"{low_loc_ar}، إذ دفعت الكتلة الهوائية القارية الجافة (فارق نقطة الندى "
				f"{f'{dew_spread:.1f}°م' if dew_spread is not None else 'مرتفع'}) درجات الحرارة إلى الارتفاع الحاد "
				f"وصولًا إلى {format_temp(tmax, u, tr_ar)}."
			)
			summary_en = (
				f"Physical diagnostics attribute this heatwave to active hot, dry {compass_en} desert advection"
				f"{low_loc_en}. Dry continental air (dew-point depression "
				f"{f'{dew_spread:.1f}°C' if dew_spread is not None else 'wide'}) drove surface temperatures rapidly upward to {format_temp(tmax, u, tr_en)}."
			)
		else:
			mech = "heat_dome_subsidence"
			high_loc_ar = f" يمتد مركزه نحو {high_dir_ar}" if high_dir_ar else ""
			high_loc_en = f" centered toward {high_dir_en}" if high_dir_en else ""
			headline_ar = "سيطرة مرتفع جوي وقبة حرارية مع سماء صافية وإشعاع شمسي قوي"
			headline_en = "Persistent High-Pressure Heat Dome & Solar Subsidence Heating"
			summary_ar = (
				f"تعود موجة الحر هذه إلى سيطرة مرتفع جوي (قبة حرارية)"
				f"{f' بمتوسط ضغط {format_pressure(p_mean, u, tr_ar)}' if p_mean is not None else ''}{high_loc_ar} "
				f"أدى إلى هبوط الهواء وتسخينه ذاتيًا وركود الرياح"
				f"{f' (متوسط {format_wind_speed(wind_mean, u, tr_ar)})' if wind_mean is not None else ''}، "
				f"تحت سماء شبه خالية من السحب سمحت بوصول إشعاع شمسي قوي"
				f"{f' بلغت ذروته {rad_peak:.0f} واط/م²' if rad_peak is not None else ''} فارتفعت العظمى إلى {format_temp(tmax, u, tr_ar)}."
			)
			summary_en = (
				f"This heatwave resulted from a subsiding high-pressure heat dome"
				f"{f' (mean pressure {format_pressure(p_mean, u, tr_en)})' if p_mean is not None else ''}{high_loc_en}. "
				f"Sinking air, light stagnant winds"
				f"{f' (mean {format_wind_speed(wind_mean, u, tr_en)})' if wind_mean is not None else ''}, "
				f"and clear skies maximized solar heating"
				f"{f' (peak {rad_peak:.0f} W/m²)' if rad_peak is not None else ''}, pushing highs to {format_temp(tmax, u, tr_en)}."
			)

	elif category == "cold_wave":
		adv_score = 0
		rad_score = 0
		if _is_cold_advection_sector(wind_dir, report.latitude):
			adv_score += 2
		if wind_mean is not None and wind_mean >= 14.0:
			adv_score += 2
		elif wind_mean is not None and wind_mean <= 11.5:
			rad_score += 2
		if (cloud_low_mean is not None and cloud_low_mean <= 25.0) and (cloud_mid_mean is None or cloud_mid_mean <= 30.0):
			rad_score += 2
		if p_mean is not None and p_mean >= 1018.0 and (wind_mean is None or wind_mean <= 13.0):
			rad_score += 1
		if high_bearing is not None and (p_mean is not None and p_mean >= 1017.0) and (wind_mean is not None and wind_mean >= 14.0):
			adv_score += 1

		if rad_score > adv_score:
			mech = "radiative_night_cooling"
			headline_ar = "تبريد إشعاعي ليلي حاد تحت سماء صافية ورياح ساكنة"
			headline_en = "Intense Nocturnal Radiative Cooling Under Clear Skies & Calm Winds"
			summary_ar = (
				f"تشير العناصر الفيزيائية إلى أن البرودة القاسية ({format_temp(tmin, u, tr_ar)}) نتجت أساسًا عن التبريد الإشعاعي الليلي الحاد؛ "
				f"فقد اجتمعت السماء الصافية"
				f"{f' (سحب منخفضة {format_pct(cloud_low_mean, tr_ar)} فقط)' if cloud_low_mean is not None else ''} "
				f"مع هدوء الرياح السطحية{f' (متوسط {format_wind_speed(wind_mean, u, tr_ar)})' if wind_mean is not None else ''} "
				f"واستقرار الضغط{f' عند {format_pressure(p_mean, u, tr_ar)}' if p_mean is not None else ''}، "
				f"ما سمح بتسرب الحرارة من السطح إلى الفضاء بسرعة كبيرة طوال الليل."
			)
			summary_en = (
				f"Physical diagnostics show this extreme chill ({format_temp(tmin, u, tr_en)}) was driven primarily by intense nocturnal radiative cooling. "
				f"Clear skies{f' (low cloud cover only {format_pct(cloud_low_mean, tr_en)})' if cloud_low_mean is not None else ''}, "
				f"calm/light surface winds{f' (mean {format_wind_speed(wind_mean, u, tr_en)})' if wind_mean is not None else ''}, "
				f"and stable pressure{f' ({format_pressure(p_mean, u, tr_en)})' if p_mean is not None else ''} allowed rapid surface heat loss overnight."
			)
		else:
			mech = "polar_continental_advection"
			high_loc_ar = f" بالترافق مع امتداد مرتفع جوي قاري/سيبيري نحو {high_dir_ar}" if high_dir_ar else ""
			high_loc_en = f" reinforced by a cold continental/Siberian high centered toward {high_dir_en}" if high_dir_en else ""
			headline_ar = "تدفق كتلة هوائية قطبية/قارية باردة وجافة مع رياح نشطة"
			headline_en = "Polar / Continental Cold Air Mass Advection with Active Winds"
			summary_ar = (
				f"يرجع هذا الانخفاض الحاد في الحرارة إلى {format_temp(tmin, u, tr_ar)} إلى اندفاع كتلة هوائية باردة وجافة "
				f"حملتها رياح {compass_ar} نشطة{f' (أقصى سرعة {format_wind_speed(wind_max, u, tr_ar)})' if wind_max is not None else ''}"
				f"{high_loc_ar}، ما أدى إلى هبوط حاد في درجات الحرارة وشعور أقوى بالبرودة."
			)
			summary_en = (
				f"This cold wave ({format_temp(tmin, u, tr_en)}) was caused by an outbreak of cold polar/continental air carried by active "
				f"{compass_en} winds{f' (peaking at {format_wind_speed(wind_max, u, tr_en)})' if wind_max is not None else ''}"
				f"{high_loc_en}, sharply lowering both air temperatures and wind chill."
			)

	elif category == "rainstorm":
		is_cyclone = (
			(p_change_24h is not None and p_change_24h <= -2.8)
			or (p_min is not None and p_min <= 1011.5)
			or (low_bearing is not None and grad_mag is not None and grad_mag >= 0.45)
		)
		if is_cyclone:
			mech = "deep_cyclone_frontal_rain"
			low_loc_ar = f" متمركز إلى {low_dir_ar}" if low_dir_ar else ""
			low_loc_en = f" centered toward {low_dir_en}" if low_dir_en else ""
			drop_ar = f" مع هبوط في الضغط بلغ {abs(p_change_24h):.1f} هكتوباسكال خلال 24 ساعة" if (p_change_24h is not None and p_change_24h < -0.5) else ""
			drop_en = f" with a 24-hour pressure drop of {abs(p_change_24h):.1f} hPa" if (p_change_24h is not None and p_change_24h < -0.5) else ""
			headline_ar = "منخفض جوي عميق وجبهة هوائية مصحوبة بتدفق رطوبة عالية وسحب ممطرة"
			headline_en = "Approaching Deep Cyclone & Frontal System with Rich Moisture Supply"
			summary_ar = (
				f"تسبّب في هذه العاصفة المطرية ({format_precip(psum, u, tr_ar)}) اقتراب وتعمّق منخفض جوي{low_loc_ar}"
				f" (أدنى ضغط {format_pressure(p_min, u, tr_ar)}{drop_ar}). "
				f"وقد غذّت المنظومةَ رطوبةٌ وفيرة{f' (نقطة الندى {format_temp(dew_mean, u, tr_ar)})' if dew_mean is not None else ''} "
				f"وتكوّنُ سحب كثيفة منخفضة ومتوسطة مع هبات رياح نشطة وصلت إلى {format_wind_speed(gust_max or wind_max, u, tr_ar)}."
			)
			summary_en = (
				f"This major rainstorm ({format_precip(psum, u, tr_en)}) was driven by a deepening low-pressure system{low_loc_en}"
				f" (minimum pressure {format_pressure(p_min, u, tr_en)}{drop_en}). "
				f"Abundant moisture{f' (dew point {format_temp(dew_mean, u, tr_en)})' if dew_mean is not None else ''}, "
				f"dense low/mid cloud decks, and brisk gusts up to {format_wind_speed(gust_max or wind_max, u, tr_en)} fueled sustained heavy rainfall."
			)
		else:
			mech = "convective_humid_rain"
			headline_ar = "حالة عدم استقرار رطبة وتكوّنات ركامية غزيرة الأمطار"
			headline_en = "Humid Convective Instability & Moisture Convergence"
			summary_ar = (
				f"نتج الهطول الغزير ({format_precip(psum, u, tr_ar)}) عن حالة عدم استقرار جوي وتدفق رطوبة مرتفعة في الطبقات المنخفضة والمتوسطة "
				f"دون هبوط سطحي عميق جدًا في الضغط الجوي{f' ({format_pressure(p_mean, u, tr_ar)})' if p_mean is not None else ''}، "
				f"ما غذّى سحبًا ركامية ممطرة فوق المنطقة."
			)
			summary_en = (
				f"Heavy rainfall ({format_precip(psum, u, tr_en)}) resulted from convective atmospheric instability and rich low/mid-level moisture "
				f"even without a deep surface cyclone fall{f' (pressure {format_pressure(p_mean, u, tr_en)})' if p_mean is not None else ''}."
			)

	elif category == "windstorm":
		mech = "steep_gradient_windstorm"
		low_loc_ar = f" مع وجود مركز ضغط منخفض إلى {low_dir_ar} ومرتفع إلى {high_dir_ar}" if (low_dir_ar and high_dir_ar) else ""
		low_loc_en = f" between a low toward {low_dir_en} and a high toward {high_dir_en}" if (low_dir_en and high_dir_en) else ""
		headline_ar = "تدرج ضغطي حاد وتنشيط قوي للرياح والهبات"
		headline_en = "Steep Spatial Pressure Gradient Driving Severe Winds & Gusts"
		summary_ar = (
			f"يعود نشاط الرياح العاتية ({compass_ar}، هبات {format_wind_speed(gust_max or wind_max, u, tr_ar)}) إلى اشتداد التدرج الضغطي الأفقي"
			f"{f' ({grad_mag:.2f} هكتوباسكال/100 كم)' if grad_mag is not None else ''}{low_loc_ar}."
		)
		summary_en = (
			f"Strong {compass_en} winds (gusts up to {format_wind_speed(gust_max or wind_max, u, tr_en)}) were produced by a tight pressure gradient"
			f"{f' ({grad_mag:.2f} hPa/100 km)' if grad_mag is not None else ''}{low_loc_en}."
		)

	else:
		if p_mean is not None and p_mean >= 1016.0 and psum < 1.0:
			mech = "high_pressure_stability"
			headline_ar = "استقرار جوي تحت تأثير امتداد مرتفع جوي"
			headline_en = "Stable Atmospheric Conditions Under High-Pressure Dominance"
			summary_ar = (
				f"ساد استقرار جوي عام بفضل امتداد مرتفع جوي ({format_pressure(p_mean, u, tr_ar)})، "
				f"مع رياح {compass_ar} معتدلة وإشعاع شمسي طبيعي خلال ساعات النهار."
			)
			summary_en = (
				f"Generally settled weather prevailed under high atmospheric pressure ({format_pressure(p_mean, u, tr_en)}), "
				f"accompanied by {compass_en} winds and typical daytime solar heating."
			)
		elif (p_min is not None and p_min <= 1011.0) or (p_change_24h is not None and p_change_24h <= -2.5) or psum >= 1.5:
			mech = "low_pressure_unsettled"
			headline_ar = "تأثر بمنخفض جوي أو أخدود سطحي وتقلبات في السحب والرياح"
			headline_en = "Passing Surface Trough / Low Pressure Bringing Cloud & Wind Shifts"
			summary_ar = (
				f"مرّت المنطقة بحالة عدم استقرار نسبي وتغيّر في قيم الضغط"
				f"{f' ({format_pressure(p_min or p_mean, u, tr_ar)})' if (p_min or p_mean) is not None else ''}، "
				f"ترافق مع رياح {compass_ar} ونشاط للسحب وفرص هطول."
			)
			summary_en = (
				f"A weak surface trough or low-pressure wave"
				f"{f' ({format_pressure(p_min or p_mean, u, tr_en)})' if (p_min or p_mean) is not None else ''} "
				f"crossed the area, bringing {compass_en} winds and variable cloudiness."
			)
		else:
			mech = "transitional_pattern"
			headline_ar = "أجواء انتقالية متوازنة الضغط والرياح"
			headline_en = "Transitional Synoptic Pattern with Moderate Gradients"
			summary_ar = (
				f"اتسم ذلك اليوم بتوازن نسبي في منظومة الضغط الجوي والكتل الهوائية، "
				f"مع هيمنة رياح {compass_ar} دون اضطرابات ضغطية حادة."
			)
			summary_en = (
				f"That historical date featured balanced synoptic pressure and {compass_en} flow without sharp cyclonic or thermal extremes."
			)

	return HistoricalCauseAnalysis(
		event_category=category,
		mechanism_code=mech,
		headline_ar=headline_ar,
		headline_en=headline_en,
		summary_ar=summary_ar,
		summary_en=summary_en,
		factors_ar=factors_ar,
		factors_en=factors_en,
		diagnostics=diag,
	)


historical_cause_analyzer = analyze_historical_cause


def parse_historical_day_payload(
	payload: Dict[str, Any],
	location_name: str,
	latitude: float,
	longitude: float,
	target_date: str,
	calendar_normal: Optional[CalendarDayNormal] = None,
) -> HistoricalDayReport:
	"""Parses an Open-Meteo `/v1/archive` single-day JSON payload into `HistoricalDayReport`."""
	daily_raw = payload.get("daily") or {}
	hourly_raw = payload.get("hourly") or {}
	timezone = str(payload.get("timezone") or "UTC")

	h_times = hourly_raw.get("time") if isinstance(hourly_raw.get("time"), list) else []
	hourly_records: List[HistoricalHourRecord] = []
	for i, t_raw in enumerate(h_times):
		hourly_records.append(
			HistoricalHourRecord(
				time=str(t_raw),
				temperature_c=_to_float(_list_at(hourly_raw.get("temperature_2m"), i)),
				humidity_pct=_to_float(_list_at(hourly_raw.get("relative_humidity_2m"), i)),
				dew_point_c=_to_float(_list_at(hourly_raw.get("dew_point_2m"), i)),
				pressure_msl_hpa=_to_float(_list_at(hourly_raw.get("pressure_msl"), i)),
				precipitation_mm=_to_float(_list_at(hourly_raw.get("precipitation"), i)),
				wind_speed_kmh=_to_float(_list_at(hourly_raw.get("wind_speed_10m"), i)),
				wind_gusts_kmh=_to_float(_list_at(hourly_raw.get("wind_gusts_10m"), i)),
				wind_direction_deg=_to_float(_list_at(hourly_raw.get("wind_direction_10m"), i)),
				cloud_cover_low_pct=_to_float(_list_at(hourly_raw.get("cloud_cover_low"), i)),
				cloud_cover_mid_pct=_to_float(_list_at(hourly_raw.get("cloud_cover_mid"), i)),
				cloud_cover_high_pct=_to_float(_list_at(hourly_raw.get("cloud_cover_high"), i)),
				shortwave_radiation_wm2=_to_float(_list_at(hourly_raw.get("shortwave_radiation"), i)),
				weather_code=_to_int(_list_at(hourly_raw.get("weather_code"), i)),
			)
		)

	h_temps = [h.temperature_c for h in hourly_records if h.temperature_c is not None]
	h_press = [h.pressure_msl_hpa for h in hourly_records if h.pressure_msl_hpa is not None]
	h_hums = [h.humidity_pct for h in hourly_records if h.humidity_pct is not None]
	h_precip = [h.precipitation_mm for h in hourly_records if h.precipitation_mm is not None]
	h_winds = [h.wind_speed_kmh for h in hourly_records if h.wind_speed_kmh is not None]
	h_gusts = [h.wind_gusts_kmh for h in hourly_records if h.wind_gusts_kmh is not None]

	tmax = _to_float(_list_at(daily_raw.get("temperature_2m_max"), 0))
	if tmax is None and h_temps:
		tmax = max(h_temps)
	tmin = _to_float(_list_at(daily_raw.get("temperature_2m_min"), 0))
	if tmin is None and h_temps:
		tmin = min(h_temps)
	tmean = _to_float(_list_at(daily_raw.get("temperature_2m_mean"), 0))
	if tmean is None:
		if h_temps:
			tmean = sum(h_temps) / len(h_temps)
		elif tmax is not None and tmin is not None:
			tmean = 0.5 * (tmax + tmin)

	psum = _to_float(_list_at(daily_raw.get("precipitation_sum"), 0))
	if psum is None and h_precip:
		psum = sum(h_precip)

	wmax = _to_float(_list_at(daily_raw.get("wind_speed_10m_max"), 0))
	if wmax is None and h_winds:
		wmax = max(h_winds)
	gmax = _to_float(_list_at(daily_raw.get("wind_gusts_10m_max"), 0))
	if gmax is None and h_gusts:
		gmax = max(h_gusts)

	wdir = _to_float(_list_at(daily_raw.get("wind_direction_10m_dominant"), 0))
	if wdir is None:
		wdir = _compute_vector_wind_dir(hourly_records, None)

	wcode = _to_int(_list_at(daily_raw.get("weather_code"), 0))
	if wcode is None:
		codes = [h.weather_code for h in hourly_records if h.weather_code is not None]
		if codes:
			wcode = max(codes)

	d_times = daily_raw.get("time") if isinstance(daily_raw.get("time"), list) else []
	date_iso = str(d_times[0]) if d_times else target_date
	sunrise_s = str(_list_at(daily_raw.get("sunrise"), 0) or "")
	sunset_s = str(_list_at(daily_raw.get("sunset"), 0) or "")

	norm_mean: Optional[float] = None
	norm_max: Optional[float] = None
	norm_min: Optional[float] = None
	anom_mean: Optional[float] = None
	if calendar_normal is not None:
		norm_mean = round(calendar_normal.normal_mean_c, 1)
		norm_max = round(calendar_normal.normal_max_c, 1)
		norm_min = round(calendar_normal.normal_min_c, 1)
		if tmean is not None:
			anom_mean = round(tmean - calendar_normal.normal_mean_c, 1)

	return HistoricalDayReport(
		location_name=location_name,
		latitude=float(payload.get("latitude", latitude)),
		longitude=float(payload.get("longitude", longitude)),
		timezone=timezone,
		date=date_iso,
		weather_code=wcode,
		temp_max_c=round(tmax, 1) if tmax is not None else None,
		temp_min_c=round(tmin, 1) if tmin is not None else None,
		temp_mean_c=round(tmean, 1) if tmean is not None else None,
		precip_sum_mm=round(psum, 1) if psum is not None else None,
		wind_max_kmh=round(wmax, 1) if wmax is not None else None,
		wind_gusts_max_kmh=round(gmax, 1) if gmax is not None else None,
		wind_dir_dominant_deg=wdir,
		pressure_mean_hpa=round(sum(h_press) / len(h_press), 1) if h_press else None,
		pressure_min_hpa=round(min(h_press), 1) if h_press else None,
		pressure_max_hpa=round(max(h_press), 1) if h_press else None,
		humidity_mean_pct=round(sum(h_hums) / len(h_hums), 0) if h_hums else None,
		humidity_min_pct=round(min(h_hums), 0) if h_hums else None,
		humidity_max_pct=round(max(h_hums), 0) if h_hums else None,
		sunrise=sunrise_s,
		sunset=sunset_s,
		normal_mean_c=norm_mean,
		normal_max_c=norm_max,
		normal_min_c=norm_min,
		anomaly_mean_c=anom_mean,
		data_source="era5",
		hourly=hourly_records,
	)


_EXTREME_DAILY_SERIES_KEYS = (
	"temperature_2m_max",
	"temperature_2m_min",
	"precipitation_sum",
	"wind_gusts_10m_max",
	"wind_speed_10m_max",
)


def _normalize_entry_source(raw_source: Any, fallback: str = "era5") -> str:
	"""Normalizes source names to the compact per-entry codes `ghcn` / `era5`."""
	val = str(raw_source or "").strip().lower()
	if val in ("ghcn", "ghcn_daily", "ghcn-daily"):
		return "ghcn"
	if val in ("era5", "era5_land"):
		return "era5"
	return "era5" if fallback != "ghcn" else "ghcn"


def _normalize_dataset_source(raw_source: Any) -> str:
	val = str(raw_source or "").strip().lower()
	if val in ("ghcn", "ghcn_daily", "ghcn-daily"):
		return "ghcn_daily"
	if val == "hybrid":
		return "hybrid"
	return "era5"


def build_extreme_daily_payload_from_rows(
	rows: List[Dict[str, Any]],
	source: str = "ghcn",
) -> Dict[str, Any]:
	"""Builds an Open-Meteo-compatible daily payload from normalized per-day observation rows.

	Each row may provide `date`, `temperature_2m_max`, `temperature_2m_min`,
	`precipitation_sum`, `wind_gusts_10m_max`, and `wind_speed_10m_max`.
	Rows are sorted by date, deduplicated (first valid row per date), and tagged with `_sources`.
	"""
	src_code = _normalize_entry_source(source, fallback="ghcn")
	daily: Dict[str, Any] = {key: [] for key in _EXTREME_DAILY_SERIES_KEYS}
	daily["time"] = []
	daily["_sources"] = []
	seen: set[str] = set()
	normalized_rows: List[Tuple[str, Dict[str, Any]]] = []
	for row in rows or []:
		if not isinstance(row, dict):
			continue
		date_s = str(row.get("date") or "").strip()[:10]
		if len(date_s) != 10 or date_s in seen:
			continue
		try:
			dt_date.fromisoformat(date_s)
		except ValueError:
			continue
		vals = {key: _to_float(row.get(key)) for key in _EXTREME_DAILY_SERIES_KEYS}
		if src_code == "ghcn":
			# GHCN-Daily CSV has no wind speed/gusts; wind records always come from ERA5.
			vals["wind_gusts_10m_max"] = None
			vals["wind_speed_10m_max"] = None
		if all(v is None for v in vals.values()):
			continue
		seen.add(date_s)
		normalized_rows.append((date_s, vals))
	normalized_rows.sort(key=lambda item: item[0])
	for date_s, vals in normalized_rows:
		daily["time"].append(date_s)
		daily["_sources"].append(src_code)
		for key in _EXTREME_DAILY_SERIES_KEYS:
			daily[key].append(vals[key])
	return {"daily": daily}


def merge_extreme_daily_payloads(
	ghcn_payload: Optional[Dict[str, Any]],
	era5_payload: Optional[Dict[str, Any]],
	era5_cutoff: dt_date = ERA5_MIN_DATE,
) -> Dict[str, Any]:
	"""Merges pre-1940 GHCN-Daily rows and post-1940 ERA5 rows into one unified daily series.

	The merge happens *before* Top-N extraction so every category is ranked across the complete
	requested period. GHCN rows never overwrite ERA5 wind values (GHCN wind stays missing),
	but their TMAX/TMIN/PRCP values are preserved for all thermal/rainfall categories.
	"""
	cutoff_iso = (era5_cutoff or ERA5_MIN_DATE).isoformat()
	merged: Dict[str, Dict[str, Any]] = {}
	_var_attr_keys = ("temperature_2m_max", "temperature_2m_min", "precipitation_sum")
	for payload, src_code in ((ghcn_payload, "ghcn"), (era5_payload, "era5")):
		if not isinstance(payload, dict):
			continue
		daily = payload.get("daily")
		if not isinstance(daily, dict):
			continue
		times = daily.get("time") if isinstance(daily.get("time"), list) else []
		raw_sources = daily.get("_sources")
		if not isinstance(raw_sources, list):
			raw_sources = daily.get("sources")
		raw_st_names = daily.get("_station_names") if isinstance(daily.get("_station_names"), list) else []
		raw_st_dists = daily.get("_station_dists") if isinstance(daily.get("_station_dists"), list) else []
		raw_names_by_var = daily.get("_station_names_by_var") if isinstance(daily.get("_station_names_by_var"), dict) else {}
		raw_dists_by_var = daily.get("_station_dists_by_var") if isinstance(daily.get("_station_dists_by_var"), dict) else {}
		for idx, raw_dt in enumerate(times):
			date_s = str(raw_dt or "").strip()[:10]
			if len(date_s) != 10:
				continue
			try:
				dt_date.fromisoformat(date_s)
			except ValueError:
				continue
			if src_code == "ghcn" and date_s >= cutoff_iso:
				continue
			if src_code == "era5" and date_s < cutoff_iso:
				continue
			row_source = src_code
			if isinstance(raw_sources, list) and idx < len(raw_sources):
				row_source = _normalize_entry_source(raw_sources[idx], fallback=src_code)
			# Enforce source boundaries regardless of any payload tag.
			row_source = "ghcn" if date_s < cutoff_iso else "era5"
			vals = {key: _to_float(_list_at(daily.get(key), idx)) for key in _EXTREME_DAILY_SERIES_KEYS}
			if row_source == "ghcn":
				vals["wind_gusts_10m_max"] = None
				vals["wind_speed_10m_max"] = None
			if all(v is None for v in vals.values()):
				continue
			st_name = str(raw_st_names[idx]) if (row_source == "ghcn" and idx < len(raw_st_names)) else ""
			st_dist = _to_float(raw_st_dists[idx]) if (row_source == "ghcn" and idx < len(raw_st_dists)) else None
			var_st_names: Dict[str, str] = {}
			var_st_dists: Dict[str, Optional[float]] = {}
			if row_source == "ghcn":
				for vk in _var_attr_keys:
					vn_list = raw_names_by_var.get(vk)
					vd_list = raw_dists_by_var.get(vk)
					var_st_names[vk] = str(vn_list[idx]) if (isinstance(vn_list, list) and idx < len(vn_list)) else st_name
					var_st_dists[vk] = _to_float(vd_list[idx]) if (isinstance(vd_list, list) and idx < len(vd_list)) else st_dist
			# Later ERA5 post-cutoff rows win only on overlapping dates; partitions are disjoint.
			merged[date_s] = {
				"source": row_source,
				"station_name": st_name,
				"station_dist": st_dist,
				"var_st_names": var_st_names,
				"var_st_dists": var_st_dists,
				**vals,
			}
	ordered_dates = sorted(merged.keys())
	daily_out: Dict[str, Any] = {key: [] for key in _EXTREME_DAILY_SERIES_KEYS}
	daily_out["time"] = []
	daily_out["_sources"] = []
	daily_out["_station_names"] = []
	daily_out["_station_dists"] = []
	daily_out["_station_names_by_var"] = {vk: [] for vk in _var_attr_keys}
	daily_out["_station_dists_by_var"] = {vk: [] for vk in _var_attr_keys}
	for date_s in ordered_dates:
		row = merged[date_s]
		daily_out["time"].append(date_s)
		daily_out["_sources"].append(str(row["source"]))
		daily_out["_station_names"].append(str(row.get("station_name") or ""))
		daily_out["_station_dists"].append(row.get("station_dist"))
		for vk in _var_attr_keys:
			daily_out["_station_names_by_var"][vk].append(str((row.get("var_st_names") or {}).get(vk) or ""))
			daily_out["_station_dists_by_var"][vk].append((row.get("var_st_dists") or {}).get(vk))
		for key in _EXTREME_DAILY_SERIES_KEYS:
			daily_out[key].append(row.get(key))
	out: Dict[str, Any] = {"daily": daily_out}
	if isinstance(era5_payload, dict):
		for meta_key in ("latitude", "longitude", "timezone", "elevation"):
			if meta_key in era5_payload:
				out[meta_key] = era5_payload[meta_key]
	return out


def _merge_ranked_entries(
	sources_and_entries: List[Tuple[str, List[ExtremeRecordEntry]]],
	descending: bool,
	top_n: int = 5,
) -> List[ExtremeRecordEntry]:
	by_date: Dict[str, Tuple[float, str]] = {}
	for src_code, entries in sources_and_entries:
		for ent in entries or []:
			if ent.date in by_date:
				continue
			by_date[ent.date] = (float(ent.value), _normalize_entry_source(ent.source or src_code, fallback=src_code))
	items = [(val, dt_s, src) for dt_s, (val, src) in by_date.items()]
	ordered = (
		heapq.nlargest(max(1, int(top_n)), items, key=lambda x: (x[0], x[1]))
		if descending
		else heapq.nsmallest(max(1, int(top_n)), items, key=lambda x: (x[0], x[1]))
	)
	return [
		ExtremeRecordEntry(rank=i, date=dt_s, value=round(val, 1), source=src)
		for i, (val, dt_s, src) in enumerate(ordered, start=1)
	]


def merge_extreme_record_catalogs(
	ghcn_records: CityExtremeRecords,
	era5_records: CityExtremeRecords,
	location_name: str = "",
	latitude: Optional[float] = None,
	longitude: Optional[float] = None,
	period_start: str = "",
	period_end: str = "",
) -> CityExtremeRecords:
	"""Merges two already-ranked record sets when a GHCN client only exposes top-N aggregates."""
	ghcn_src = "ghcn"
	era5_src = "era5"
	pairs = ((ghcn_src, ghcn_records), (era5_src, era5_records))
	start_iso = period_start or ghcn_records.start_date or era5_records.start_date
	end_iso = period_end or era5_records.end_date or ghcn_records.end_date
	effective_candidates_start = [
		str(r.effective_start_date or r.start_date)
		for r in (ghcn_records, era5_records)
		if (r.effective_start_date or r.start_date)
	]
	effective_candidates_end = [
		str(r.effective_end_date or r.end_date)
		for r in (ghcn_records, era5_records)
		if (r.effective_end_date or r.end_date)
	]
	effective_start = min(effective_candidates_start) if effective_candidates_start else ""
	effective_end = max(effective_candidates_end) if effective_candidates_end else ""
	merged = CityExtremeRecords(
		location_name=location_name or era5_records.location_name or ghcn_records.location_name,
		latitude=float(latitude if latitude is not None else (era5_records.latitude or ghcn_records.latitude)),
		longitude=float(longitude if longitude is not None else (era5_records.longitude or ghcn_records.longitude)),
		start_date=start_iso,
		end_date=end_iso,
		total_days_analyzed=int(ghcn_records.total_days_analyzed or 0) + int(era5_records.total_days_analyzed or 0),
		fetched_at=datetime.now(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
		hottest_days=_merge_ranked_entries([(s, getattr(r, "hottest_days", [])) for s, r in pairs], True),
		coldest_daytime_maxima=_merge_ranked_entries(
			[(s, getattr(r, "coldest_daytime_maxima", [])) for s, r in pairs], False
		),
		coldest_nights=_merge_ranked_entries([(s, getattr(r, "coldest_nights", [])) for s, r in pairs], False),
		wettest_days=_merge_ranked_entries([(s, getattr(r, "wettest_days", [])) for s, r in pairs], True),
		windiest_days=_merge_ranked_entries([(s, getattr(r, "windiest_days", [])) for s, r in pairs], True),
		top_record_causes=dict(getattr(era5_records, "top_record_causes", {}) or {}),
		data_source="hybrid",
		station_id=str(getattr(ghcn_records, "station_id", "") or ""),
		station_name=str(getattr(ghcn_records, "station_name", "") or ""),
		station_distance_km=getattr(ghcn_records, "station_distance_km", None),
		effective_start_date=effective_start,
		effective_end_date=effective_end,
		pre_1940_days_fetched=int(
			getattr(ghcn_records, "pre_1940_days_fetched", 0)
			or ghcn_records.total_days_analyzed
			or 0
		),
		pre1940_unavailable=False,
	)
	return merged


def extract_extreme_records_from_archive(
	payload: Dict[str, Any],
	location_name: str,
	latitude: float,
	longitude: float,
	top_n: int = 5,
	period_start: str = "",
	period_end: str = "",
	data_source: Optional[str] = None,
) -> CityExtremeRecords:
	"""Extracts Top-N hottest days, coldest daytime highs, coldest nights, wettest days, and windiest days.

	When the payload carries a per-date `daily._sources` list (GHCN + ERA5 hybrid series),
	every ranked entry is tagged with its source (`ghcn` or `era5`) and the day is never duplicated.
	"""
	daily = payload.get("daily") or {}
	times = daily.get("time") if isinstance(daily.get("time"), list) else []
	t_max = daily.get("temperature_2m_max") if isinstance(daily.get("temperature_2m_max"), list) else []
	t_min = daily.get("temperature_2m_min") if isinstance(daily.get("temperature_2m_min"), list) else []
	precip = daily.get("precipitation_sum") if isinstance(daily.get("precipitation_sum"), list) else []
	gusts = daily.get("wind_gusts_10m_max") if isinstance(daily.get("wind_gusts_10m_max"), list) else []
	winds = daily.get("wind_speed_10m_max") if isinstance(daily.get("wind_speed_10m_max"), list) else []
	raw_sources = daily.get("_sources")
	if not isinstance(raw_sources, list):
		raw_sources = daily.get("sources")
	if not isinstance(raw_sources, list):
		raw_sources = []
	raw_st_names = daily.get("_station_names") if isinstance(daily.get("_station_names"), list) else []
	raw_st_dists = daily.get("_station_dists") if isinstance(daily.get("_station_dists"), list) else []
	raw_names_by_var = daily.get("_station_names_by_var") if isinstance(daily.get("_station_names_by_var"), dict) else {}
	raw_dists_by_var = daily.get("_station_dists_by_var") if isinstance(daily.get("_station_dists_by_var"), dict) else {}
	explicit_dataset_source = _normalize_dataset_source(data_source) if data_source else ""
	cutoff_iso = ERA5_MIN_DATE.isoformat()

	# Per-date maps guarantee each calendar day appears at most once per category.
	hot_map: Dict[str, float] = {}
	cold_day_map: Dict[str, float] = {}
	cold_night_map: Dict[str, float] = {}
	wet_map: Dict[str, float] = {}
	wind_map: Dict[str, float] = {}
	date_source: Dict[str, str] = {}
	date_station_by_var: Dict[str, Dict[str, Tuple[str, Optional[float]]]] = {
		"temperature_2m_max": {},
		"temperature_2m_min": {},
		"precipitation_sum": {},
	}

	def _resolve_var_station(var_key: str, idx: int) -> Tuple[str, Optional[float]]:
		vn_list = raw_names_by_var.get(var_key)
		vd_list = raw_dists_by_var.get(var_key)
		st_n = str(vn_list[idx]) if (isinstance(vn_list, list) and idx < len(vn_list) and vn_list[idx]) else ""
		st_d = _to_float(vd_list[idx]) if (isinstance(vd_list, list) and idx < len(vd_list)) else None
		if not st_n and idx < len(raw_st_names) and raw_st_names[idx]:
			st_n = str(raw_st_names[idx])
		if st_d is None and idx < len(raw_st_dists):
			st_d = _to_float(raw_st_dists[idx])
		return st_n, st_d

	date_has_data: Dict[str, bool] = {}
	date_order: List[str] = []
	for idx, raw_dt in enumerate(times):
		d_full = str(raw_dt)
		if len(d_full) < 10:
			continue
		d_str = d_full[:10]
		if d_str not in date_has_data:
			date_order.append(d_str)
			date_has_data[d_str] = False
		raw_src = raw_sources[idx] if idx < len(raw_sources) else None
		if raw_src is not None:
			date_source[d_str] = _normalize_entry_source(raw_src, fallback="era5")
		elif explicit_dataset_source == "ghcn_daily":
			date_source[d_str] = "ghcn"
		elif explicit_dataset_source == "hybrid":
			date_source[d_str] = "ghcn" if d_str < cutoff_iso else "era5"
		else:
			date_source[d_str] = "era5"

		hi = _to_float(t_max[idx]) if idx < len(t_max) else None
		if hi is not None:
			if d_str not in hot_map:
				hot_map[d_str] = hi
				cold_day_map[d_str] = hi
				date_station_by_var["temperature_2m_max"][d_str] = _resolve_var_station("temperature_2m_max", idx)
			date_has_data[d_str] = True

		lo = _to_float(t_min[idx]) if idx < len(t_min) else None
		if lo is not None:
			if d_str not in cold_night_map:
				cold_night_map[d_str] = lo
				date_station_by_var["temperature_2m_min"][d_str] = _resolve_var_station("temperature_2m_min", idx)
			date_has_data[d_str] = True

		pr = _to_float(precip[idx]) if idx < len(precip) else None
		if pr is not None:
			date_has_data[d_str] = True
			if pr > 0.0 and d_str not in wet_map:
				wet_map[d_str] = pr
				date_station_by_var["precipitation_sum"][d_str] = _resolve_var_station("precipitation_sum", idx)

		wg = _to_float(gusts[idx]) if idx < len(gusts) else None
		wg_valid = wg is not None
		if wg is None:
			wg = _to_float(winds[idx]) if idx < len(winds) else None
			wg_valid = wg is not None
		if wg_valid:
			date_has_data[d_str] = True
			if wg > 0.0:
				wind_map.setdefault(d_str, wg)

	# A calendar day is "valid" only when at least one daily variable is present.
	valid_dates = [d for d in date_order if date_has_data[d]]

	hot_pairs = [(val, dt_s) for dt_s, val in hot_map.items()]
	cold_day_pairs = [(val, dt_s) for dt_s, val in cold_day_map.items()]
	cold_night_pairs = [(val, dt_s) for dt_s, val in cold_night_map.items()]
	wet_pairs = [(val, dt_s) for dt_s, val in wet_map.items()]
	wind_pairs = [(val, dt_s) for dt_s, val in wind_map.items()]

	k = max(1, int(top_n))
	top_hot = heapq.nlargest(k, hot_pairs, key=lambda x: (x[0], x[1]))
	top_cold_day = heapq.nsmallest(k, cold_day_pairs, key=lambda x: (x[0], x[1]))
	top_cold_night = heapq.nsmallest(k, cold_night_pairs, key=lambda x: (x[0], x[1]))
	top_wet = heapq.nlargest(k, wet_pairs, key=lambda x: (x[0], x[1]))
	top_wind = heapq.nlargest(k, wind_pairs, key=lambda x: (x[0], x[1]))

	start_iso = period_start or (valid_dates[0] if valid_dates else ERA5_MIN_DATE.isoformat())
	end_iso = period_end or (valid_dates[-1] if valid_dates else latest_available_archive_date().isoformat())
	now_iso = datetime.now(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

	if explicit_dataset_source:
		resolved_source = explicit_dataset_source
	else:
		used_sources = {date_source.get(d, "era5") for d in valid_dates}
		if len(used_sources) > 1:
			resolved_source = "hybrid"
		elif used_sources == {"ghcn"}:
			resolved_source = "ghcn_daily"
		else:
			resolved_source = "era5"
	effective_start = min(valid_dates) if valid_dates else ""
	effective_end = max(valid_dates) if valid_dates else ""
	pre_1940_days = sum(
		1 for d in valid_dates if d < cutoff_iso and date_source.get(d, "era5") == "ghcn"
	)

	def _entry_list(pairs: List[Tuple[float, str]], var_key: Optional[str] = None) -> List[ExtremeRecordEntry]:
		st_lookup = date_station_by_var.get(var_key, {}) if var_key else {}
		out_entries: List[ExtremeRecordEntry] = []
		for i, (val, dt_s) in enumerate(pairs, start=1):
			st_n, st_d = st_lookup.get(dt_s, ("", None))
			out_entries.append(
				ExtremeRecordEntry(
					rank=i,
					date=dt_s,
					value=round(val, 1),
					source=date_source.get(dt_s, "era5" if resolved_source != "ghcn_daily" else "ghcn"),
					station_name=st_n,
					station_distance_km=st_d,
				)
			)
		return out_entries

	return CityExtremeRecords(
		location_name=location_name,
		latitude=float(payload.get("latitude", latitude)),
		longitude=float(payload.get("longitude", longitude)),
		start_date=start_iso,
		end_date=end_iso,
		total_days_analyzed=len(valid_dates),
		fetched_at=now_iso,
		hottest_days=_entry_list(top_hot, "temperature_2m_max"),
		coldest_daytime_maxima=_entry_list(top_cold_day, "temperature_2m_max"),
		coldest_nights=_entry_list(top_cold_night, "temperature_2m_min"),
		wettest_days=_entry_list(top_wet, "precipitation_sum"),
		windiest_days=_entry_list(top_wind, None),
		data_source=resolved_source,
		effective_start_date=effective_start,
		effective_end_date=effective_end,
		pre_1940_days_fetched=pre_1940_days,
		pre1940_unavailable=False,
	)


@dataclass
class HistoricalQueryIntent:
	"""Detected historical date (since 1763), custom year range, or extreme-records intent."""

	target_date: Optional[str] = None
	wants_extremes: bool = False
	start_date: Optional[str] = None
	end_date: Optional[str] = None

	@property
	def is_historical(self) -> bool:
		return self.target_date is not None or self.wants_extremes or bool(self.start_date and self.end_date)

	@property
	def has_period_range(self) -> bool:
		return bool(self.start_date and self.end_date)

	@property
	def is_pre_1940(self) -> bool:
		if not self.target_date or len(self.target_date) < 4:
			return False
		try:
			return int(self.target_date[:4]) < ERA5_MIN_YEAR
		except ValueError:
			return False


def detect_historical_query_intent(
	question: str,
	today: Optional[dt_date] = None,
) -> HistoricalQueryIntent:
	"""Detects historical date references (both pre-1940 GHCN and >=1940 ERA5) or extreme-record queries."""
	norm_q = (question or "").strip().translate(_ARABIC_DIGITS_MAP)
	if not norm_q:
		return HistoricalQueryIntent()

	low_q = norm_q.lower()
	max_dt = latest_available_archive_date(today)
	detected_date: Optional[dt_date] = None

	# 1. Explicit numeric date: YYYY-MM-DD or YYYY/MM/DD
	m_iso = re.search(r"\b(1[789]\d{2}|20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b", norm_q)
	if m_iso:
		try:
			cand = dt_date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
			if HISTORICAL_MIN_DATE <= cand <= max_dt:
				detected_date = cand
		except ValueError:
			pass

	# 2. Explicit numeric date: DD/MM/YYYY or DD-MM-YYYY
	if detected_date is None:
		m_dmy = re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](1[789]\d{2}|20\d{2})\b", norm_q)
		if m_dmy:
			try:
				cand = dt_date(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)))
				if HISTORICAL_MIN_DATE <= cand <= max_dt:
					detected_date = cand
			except ValueError:
				pass

	# 3. Natural language date: "12 أكتوبر 1992", "15 يوليو 1925", "July 15, 1925"
	if detected_date is None:
		sorted_months = sorted(_MONTH_NAME_TO_NUM.items(), key=lambda kv: len(kv[0]), reverse=True)
		for m_name, m_num in sorted_months:
			if m_name in low_q:
				esc = re.escape(m_name)
				pat_a = re.search(rf"\b(\d{{1,2}})\s+{esc}[،,\s]+(1[789]\d{{2}}|20\d{{2}})\b", low_q)
				if pat_a:
					try:
						cand = dt_date(int(pat_a.group(2)), m_num, int(pat_a.group(1)))
						if HISTORICAL_MIN_DATE <= cand <= max_dt:
							detected_date = cand
							break
					except ValueError:
						pass
				pat_b = re.search(rf"\b{esc}\s+(\d{{1,2}})[،,\s]+(1[789]\d{{2}}|20\d{{2}})\b", low_q)
				if pat_b:
					try:
						cand = dt_date(int(pat_b.group(2)), m_num, int(pat_b.group(1)))
						if HISTORICAL_MIN_DATE <= cand <= max_dt:
							detected_date = cand
							break
					except ValueError:
						pass

	range_start_iso: Optional[str] = None
	range_end_iso: Optional[str] = None
	m_range = re.search(
		r"(?<!\d)(1[789]\d{2}|20\d{2})\s*(?:-|–|—|to|through|until|and|و|إلى|الى|حتى)\s*"
		r"(?:(?:عام|عامي|عامين|سنة|سنتي)\s+)?(1[789]\d{2}|20\d{2})(?!\d)",
		norm_q,
		flags=re.IGNORECASE,
	)
	if m_range:
		try:
			y1, y2 = int(m_range.group(1)), int(m_range.group(2))
			if y1 > y2:
				y1, y2 = y2, y1
			start_cand = dt_date(max(HISTORICAL_MIN_YEAR, y1), 1, 1)
			end_cand = min(dt_date(y2, 12, 31), max_dt)
			if HISTORICAL_MIN_DATE <= start_cand <= end_cand:
				range_start_iso = start_cand.isoformat()
				range_end_iso = end_cand.isoformat()
		except ValueError:
			pass

	wants_ext = (
		any(kw in norm_q for kw in _EXTREME_KEYWORDS_AR)
		or any(kw in low_q for kw in _EXTREME_KEYWORDS_EN)
		or range_start_iso is not None
	)

	if not wants_ext and detected_date is None:
		m_yr = re.search(r"\b(19[4-9]\d|20[0-2]\d)\b", norm_q)
		if m_yr:
			yr = int(m_yr.group(1))
			if ERA5_MIN_YEAR <= yr < max_dt.year:
				wants_ext = True

	return HistoricalQueryIntent(
		target_date=detected_date.isoformat() if detected_date is not None else None,
		wants_extremes=wants_ext,
		start_date=range_start_iso,
		end_date=range_end_iso,
	)


def _format_hijri_inline(iso_date: str, lang: str) -> str:
	"""Formats corresponding Hijri date if `astronomy.gregorian_to_hijri` is available."""
	try:
		from .astronomy import format_hijri_date, gregorian_to_hijri
		y, m, d = (int(p) for p in iso_date.split("-")[:3])
		h_dt = gregorian_to_hijri(dt_date(y, m, d))
		return format_hijri_date(h_dt, lang=lang, include_note=False)
	except Exception:
		return ""


def _format_snow_mm(val_mm: Optional[float], lang: str) -> str:
	if val_mm is None:
		return "-"
	return f"{val_mm:.1f} مم" if lang == "ar" else f"{val_mm:.1f} mm"


def format_historical_day_narration(
	report: HistoricalDayReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	"""Composes a natural broadcast narrative of a historical day (ERA5 or GHCN-Daily pre-1940)."""
	tr, lang = get_translator(lang_preference)
	hijri_txt = _format_hijri_inline(report.date, lang)

	if report.data_source == "ghcn_daily":
		st_name = report.station_name or report.station_id or "-"
		dist_s = f"{report.station_distance_km:.1f}" if report.station_distance_km is not None else "-"
		if lang == "ar":
			hijri_clause = f" الموافق تقديريًا {hijri_txt}" if hijri_txt else ""
			parts = [
				f"السجل المناخي التاريخي لما قبل عام 1940 لمنطقة {report.location_name} ليوم {report.date}{hijri_clause} من شبكة المحطات الأرضية التاريخية NOAA GHCN-Daily.",
				f"البيانات مرصودة من محطة {st_name} على بُعد {dist_s} كيلومترًا من المنطقة المطلوبة.",
			]
			t_segs = []
			if report.temp_max_c is not None:
				t_segs.append(f"العظمى {format_temp(report.temp_max_c, units, tr)}")
			if report.temp_min_c is not None:
				t_segs.append(f"والصغرى {format_temp(report.temp_min_c, units, tr)}")
			if report.temp_mean_c is not None and report.temp_max_c is None and report.temp_min_c is None:
				t_segs.append(f"المتوسط اليومي {format_temp(report.temp_mean_c, units, tr)}")
			if t_segs:
				parts.append("سُجلت درجة الحرارة " + " ".join(t_segs) + ".")
			if report.precip_sum_mm is not None:
				if report.precip_sum_mm > 0.0:
					parts.append(f"وبلغ مجموع الهطول المسجل {format_precip(report.precip_sum_mm, units, tr)}.")
				else:
					parts.append("ولم تُسجل هطولات مطرية في ذلك اليوم.")
			if report.snowfall_mm is not None and report.snowfall_mm > 0.0:
				parts.append(f"كما سُجل تساقط ثلوج بسماكة {report.snowfall_mm:.1f} مليمتر.")
			return " ".join(parts)

		hijri_en = f" (corresponding approximately to {hijri_txt})" if hijri_txt else ""
		parts_en = [
			f"Pre-1940 historical station record for {report.location_name} on {report.date}{hijri_en} from NOAA GHCN-Daily.",
			f"Recorded at station {st_name}, located {dist_s} kilometers from the requested location.",
		]
		t_segs_en = []
		if report.temp_max_c is not None:
			t_segs_en.append(f"a high of {format_temp(report.temp_max_c, units, tr)}")
		if report.temp_min_c is not None:
			t_segs_en.append(f"and a low of {format_temp(report.temp_min_c, units, tr)}")
		if t_segs_en:
			parts_en.append("Temperatures reached " + " ".join(t_segs_en) + ".")
		elif report.temp_mean_c is not None:
			parts_en.append(f"Daily mean temperature was {format_temp(report.temp_mean_c, units, tr)}.")
		if report.precip_sum_mm is not None:
			if report.precip_sum_mm > 0.0:
				parts_en.append(f"Recorded daily precipitation totaled {format_precip(report.precip_sum_mm, units, tr)}.")
			else:
				parts_en.append("No measurable precipitation was recorded at the station.")
		if report.snowfall_mm is not None and report.snowfall_mm > 0.0:
			parts_en.append(f"Snowfall totaled {report.snowfall_mm:.1f} millimeters.")
		return " ".join(parts_en)

	cond = describe_wmo_code(report.weather_code, tr)
	tmax = format_temp(report.temp_max_c, units, tr)
	tmin = format_temp(report.temp_min_c, units, tr)
	tmean = format_temp(report.temp_mean_c, units, tr)
	precip = format_precip(report.precip_sum_mm, units, tr)
	wmax = format_wind_speed(report.wind_max_kmh, units, tr)
	gmax = format_wind_speed(report.wind_gusts_max_kmh, units, tr)
	wdir = degrees_to_compass(report.wind_dir_dominant_deg, tr, include_degrees=False)

	if lang == "ar":
		hijri_clause = f" الموافق تقديريًا {hijri_txt}" if hijri_txt else ""
		parts = [
			f"السجل الجوي التاريخي لمنطقة {report.location_name} ليوم {report.date}{hijri_clause} من أرشيف إعادة التحليل المناخي العالمي.",
			f"سادت في ذلك اليوم أجواء {cond}، حيث بلغت درجة الحرارة العظمى {tmax}، والصغرى {tmin}، بمتوسط يومي قدره {tmean}.",
		]
		if report.anomaly_mean_c is not None:
			parts.append(
				f"وبالمقارنة مع المعدل المناخي لمثل هذا اليوم، كانت الحرارة {describe_anomaly(report.anomaly_mean_c, units, tr, 'ar')}."
			)
		if (report.precip_sum_mm or 0.0) > 0.0:
			parts.append(f"وسُجلت هطولات مطرية بمجموع يومي بلغ {precip}.")
		else:
			parts.append("ولم تُسجل هطولات مطرية تُذكر خلال ذلك اليوم.")
		parts.append(f"أما الرياح فكانت أغلبها {wdir} بسرعة قصوى بلغت {wmax} وهبات وصلت إلى {gmax}.")
		if report.pressure_mean_hpa is not None and report.humidity_mean_pct is not None:
			parts.append(
				f"وبلغ متوسط الضغط الجوي عند مستوى سطح البحر {format_pressure(report.pressure_mean_hpa, units, tr)}، ومتوسط الرطوبة النسبية {format_pct(report.humidity_mean_pct, tr)}."
			)
		if report.ai_cause_narrative:
			parts.append(report.ai_cause_narrative)
		elif report.cause_analysis is not None:
			parts.append(f"التحليل السببي للحالة الجوية: {report.cause_analysis.headline_ar}. {report.cause_analysis.summary_ar}")
		return " ".join(parts)

	hijri_en = f" (corresponding approximately to {hijri_txt})" if hijri_txt else ""
	parts_en = [
		f"Historical weather archive report for {report.location_name} on {report.date}{hijri_en}, based on ERA5 global reanalysis.",
		f"Conditions that day were {cond.lower()}, with a daytime high of {tmax}, a low of {tmin}, and a daily mean temperature of {tmean}.",
	]
	if report.anomaly_mean_c is not None:
		parts_en.append(
			f"Compared with the climate normal for this calendar date, temperatures were {describe_anomaly(report.anomaly_mean_c, units, tr, 'en')}."
		)
	if (report.precip_sum_mm or 0.0) > 0.0:
		parts_en.append(f"Total daily precipitation reached {precip}.")
	else:
		parts_en.append("No measurable precipitation was recorded that day.")
	parts_en.append(f"Prevailing {wdir} winds peaked at {wmax}, with maximum gusts of {gmax}.")
	if report.pressure_mean_hpa is not None and report.humidity_mean_pct is not None:
		parts_en.append(
			f"Mean sea-level pressure averaged {format_pressure(report.pressure_mean_hpa, units, tr)} with mean relative humidity at {format_pct(report.humidity_mean_pct, tr)}."
		)
	if report.ai_cause_narrative:
		parts_en.append(report.ai_cause_narrative)
	elif report.cause_analysis is not None:
		parts_en.append(f"Meteorological Cause Analysis: {report.cause_analysis.headline_en}. {report.cause_analysis.summary_en}")
	return " ".join(parts_en)


def format_historical_day_text(
	report: HistoricalDayReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	hijri_txt = _format_hijri_inline(report.date, lang)
	title = (
		f"أرشيف الطقس التاريخي: {report.location_name} — {report.date}"
		if lang == "ar"
		else f"Historical Weather Archive: {report.location_name} — {report.date}"
	)
	lines: List[str] = [f"=== {title} ==="]
	if hijri_txt:
		lines.append(f"{'التاريخ الهجري الموافق (تقديريًا)' if lang == 'ar' else 'Approximate Hijri Date'}: {hijri_txt}")

	if report.data_source == "ghcn_daily":
		if getattr(report, "is_regional_fallback", False) and report.station_name:
			lines.append(
				format_regional_fallback_warning(
					report.station_name,
					report.station_distance_km,
					lang,
				)
			)
		src_lbl = "NOAA GHCN-Daily (محطات الرصد الأرضي لما قبل 1940)" if lang == "ar" else "NOAA GHCN-Daily (Pre-1940 Ground Station Archive)"
		lines.append(f"{'مصدر البيانات' if lang == 'ar' else 'Data Source'}: {src_lbl}")
		st_name = f"{report.station_name or '-'} ({report.station_id or '-'})"
		lines.append(f"{'المحطة التاريخية' if lang == 'ar' else 'Historical Station'}: {st_name}")
		if report.station_distance_km is not None:
			lines.append(
				f"{'المسافة عن المدينة' if lang == 'ar' else 'Distance from Location'}: {report.station_distance_km:.1f} {'كم' if lang == 'ar' else 'km'}"
			)
		if report.station_elevation_m is not None:
			lines.append(
				f"{'الارتفاع عن سطح البحر' if lang == 'ar' else 'Station Elevation'}: {report.station_elevation_m:.1f} {'م' if lang == 'ar' else 'm'}"
			)
		if report.temp_max_c is not None or report.temp_min_c is not None or report.temp_mean_c is not None:
			lines.append(
				f"{tr('Max Temp')}: {format_temp(report.temp_max_c, units, tr)} | "
				f"{tr('Min Temp')}: {format_temp(report.temp_min_c, units, tr)} | "
				f"{'المتوسط اليومي' if lang == 'ar' else 'Daily Mean'}: {format_temp(report.temp_mean_c, units, tr)}"
			)
		if report.precip_sum_mm is not None:
			lines.append(f"{tr('Total Precip.')}: {format_precip(report.precip_sum_mm, units, tr)}")
		if report.snowfall_mm is not None:
			lines.append(f"{'تساقط الثلوج' if lang == 'ar' else 'Snowfall'}: {_format_snow_mm(report.snowfall_mm, lang)}")
		if report.snow_depth_mm is not None:
			lines.append(f"{'عمق الثلج' if lang == 'ar' else 'Snow Depth'}: {_format_snow_mm(report.snow_depth_mm, lang)}")
		return "\n".join(lines).strip()

	lines.extend(
		[
			f"{tr('Condition')}: {describe_wmo_code(report.weather_code, tr)}",
			f"{tr('Max Temp')}: {format_temp(report.temp_max_c, units, tr)} | {tr('Min Temp')}: {format_temp(report.temp_min_c, units, tr)} | {'المتوسط اليومي' if lang == 'ar' else 'Daily Mean'}: {format_temp(report.temp_mean_c, units, tr)}",
			f"{tr('Total Precip.')}: {format_precip(report.precip_sum_mm, units, tr)}",
			f"{tr('Max Wind')}: {format_wind_speed(report.wind_max_kmh, units, tr)} ({degrees_to_compass(report.wind_dir_dominant_deg, tr)}) | {tr('Wind Gusts')}: {format_wind_speed(report.wind_gusts_max_kmh, units, tr)}",
			f"{tr('Sea-Level Pressure')}: {format_pressure(report.pressure_mean_hpa, units, tr)} ({format_pressure(report.pressure_min_hpa, units, tr)} – {format_pressure(report.pressure_max_hpa, units, tr)})",
			f"{tr('Relative Humidity')}: {format_pct(report.humidity_mean_pct, tr)} ({format_pct(report.humidity_min_pct, tr)} – {format_pct(report.humidity_max_pct, tr)})",
		]
	)
	if report.anomaly_mean_c is not None:
		anom_desc = describe_anomaly(report.anomaly_mean_c, units, tr, lang)
		lines.append(
			f"{'المقارنة بالمعدل المناخي لمثل هذا اليوم' if lang == 'ar' else 'Comparison vs Calendar Climate Normal'}: {anom_desc} "
			f"({format_temp(report.normal_max_c, units, tr)} / {format_temp(report.normal_min_c, units, tr)})"
		)

	if report.cause_analysis is not None:
		ca = report.cause_analysis
		lines.append("")
		lines.append("--- التحليل السببي للحالة الجوية ---" if lang == "ar" else "--- Meteorological Cause Analysis ---")
		lines.append(ca.headline(lang))
		lines.append(ca.summary(lang))
		for fac in ca.factors(lang):
			lines.append(f"- {fac}")
	if report.ai_cause_narrative:
		lines.append("")
		lines.append("--- التفسير العلمي المتعمق (Gemini) ---" if lang == "ar" else "--- AI Scientific Cause Synthesis (Gemini) ---")
		lines.append(report.ai_cause_narrative)

	if report.hourly:
		lines.append("")
		lines.append("--- الرصد الساعي على مدار اليوم ---" if lang == "ar" else "--- 24-Hour Historical Breakdown ---")
		for hp in report.hourly:
			lines.append(
				f"{_short_time(hp.time)} | {describe_wmo_code(hp.weather_code, tr)} | "
				f"{format_temp(hp.temperature_c, units, tr)} | "
				f"{format_precip(hp.precipitation_mm, units, tr)} | "
				f"{format_wind_speed(hp.wind_speed_kmh, units, tr)} | "
				f"{format_pressure(hp.pressure_msl_hpa, units, tr)}"
			)
	return "\n".join(lines).strip()


def format_historical_day_html(
	report: HistoricalDayReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	plain = format_historical_day_text(report, units, lang_preference)
	narration = format_historical_day_narration(report, units, lang_preference)
	hijri_txt = _format_hijri_inline(report.date, lang)

	title = (
		f"أرشيف الطقس التاريخي ({report.date}): {report.location_name}"
		if lang == "ar"
		else f"Historical Weather Report ({report.date}): {report.location_name}"
	)
	summary_rows: List[Tuple[str, str]] = []
	if hijri_txt:
		summary_rows.append(
			("التاريخ الهجري الموافق (تقديريًا)" if lang == "ar" else "Approximate Hijri Date", hijri_txt)
		)

	if report.data_source == "ghcn_daily":
		src_lbl = "NOAA GHCN-Daily (محطات الرصد الأرضي لما قبل 1940)" if lang == "ar" else "NOAA GHCN-Daily (Pre-1940 Ground Station Archive)"
		dist_lbl = f"{report.station_distance_km:.1f} {'كم' if lang == 'ar' else 'km'}" if report.station_distance_km is not None else "-"
		summary_rows.extend(
			[
				("مصدر البيانات" if lang == "ar" else "Data Source", src_lbl),
				("اسم المحطة التاريخية" if lang == "ar" else "Historical Station Name", report.station_name or "-"),
				("معرّف المحطة (GHCN ID)" if lang == "ar" else "Station ID (GHCN)", report.station_id or "-"),
				("المسافة عن المدينة" if lang == "ar" else "Distance from City", dist_lbl),
			]
		)
		if report.station_elevation_m is not None:
			summary_rows.append(
				("ارتفاع المحطة" if lang == "ar" else "Station Elevation", f"{report.station_elevation_m:.1f} {'م' if lang == 'ar' else 'm'}")
			)
		if report.temp_max_c is not None:
			summary_rows.append((tr("Max Temp"), format_temp(report.temp_max_c, units, tr)))
		if report.temp_min_c is not None:
			summary_rows.append((tr("Min Temp"), format_temp(report.temp_min_c, units, tr)))
		if report.temp_mean_c is not None:
			summary_rows.append(
				("المتوسط الحراري اليومي" if lang == "ar" else "Daily Mean Temperature", format_temp(report.temp_mean_c, units, tr))
			)
		if report.precip_sum_mm is not None:
			summary_rows.append((tr("Total Precip."), format_precip(report.precip_sum_mm, units, tr)))
		if report.snowfall_mm is not None:
			summary_rows.append(("تساقط الثلوج" if lang == "ar" else "Snowfall", _format_snow_mm(report.snowfall_mm, lang)))
		if report.snow_depth_mm is not None:
			summary_rows.append(("عمق الثلج" if lang == "ar" else "Snow Depth", _format_snow_mm(report.snow_depth_mm, lang)))

		h_sum = "بيانات المحطة الأرضية التاريخية" if lang == "ar" else "Historical Ground Station Observations"
		sum_trs = "".join(f"<tr><th scope=\"row\">{e(k)}</th><td>{e(v)}</td></tr>" for k, v in summary_rows)
		return (
			f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
			f"<title>{e(title)}</title></head><body>"
			f"<h1>{e(title)}</h1>"
			f"{_build_copy_script_and_button(plain, tr)}"
			f"<p>{e(narration)}</p>"
			f"<h2>{e(h_sum)}</h2>"
			f"<table border=\"1\"><caption>{e(h_sum)}</caption>"
			f"<thead><tr><th scope=\"col\">{e(tr('Parameter'))}</th><th scope=\"col\">{e(tr('Value'))}</th></tr></thead>"
			f"<tbody>{sum_trs}</tbody></table>"
			"</body></html>"
		)

	summary_rows.extend(
		[
			(tr("Condition"), describe_wmo_code(report.weather_code, tr)),
			(tr("Max Temp"), format_temp(report.temp_max_c, units, tr)),
			(tr("Min Temp"), format_temp(report.temp_min_c, units, tr)),
			("المتوسط الحراري اليومي" if lang == "ar" else "Daily Mean Temperature", format_temp(report.temp_mean_c, units, tr)),
			(tr("Total Precip."), format_precip(report.precip_sum_mm, units, tr)),
			(tr("Max Wind"), f"{format_wind_speed(report.wind_max_kmh, units, tr)} ({degrees_to_compass(report.wind_dir_dominant_deg, tr)})"),
			(tr("Wind Gusts"), format_wind_speed(report.wind_gusts_max_kmh, units, tr)),
			(
				tr("Sea-Level Pressure"),
				f"{format_pressure(report.pressure_mean_hpa, units, tr)} ({format_pressure(report.pressure_min_hpa, units, tr)} – {format_pressure(report.pressure_max_hpa, units, tr)})",
			),
			(
				tr("Relative Humidity"),
				f"{format_pct(report.humidity_mean_pct, tr)} ({format_pct(report.humidity_min_pct, tr)} – {format_pct(report.humidity_max_pct, tr)})",
			),
		]
	)
	if report.sunrise or report.sunset:
		summary_rows.append(
			(
				f"{tr('Sunrise')} / {tr('Sunset')}",
				f"{_short_time(report.sunrise) or '-'} / {_short_time(report.sunset) or '-'}",
			)
		)
	if report.anomaly_mean_c is not None:
		anom_txt = (
			f"{describe_anomaly(report.anomaly_mean_c, units, tr, lang)} "
			f"({'المعدل المعتاد' if lang == 'ar' else 'Normal'}: {format_temp(report.normal_max_c, units, tr)} / {format_temp(report.normal_min_c, units, tr)})"
		)
		summary_rows.append(
			("المقارنة بالمعدل المناخي لمثل هذا اليوم" if lang == "ar" else "Comparison vs Calendar Climate Normal", anom_txt)
		)

	sum_trs = "".join(
		f"<tr><th scope=\"row\">{e(k)}</th><td>{e(v)}</td></tr>" for k, v in summary_rows
	)

	cause_html = ""
	if report.cause_analysis is not None:
		ca = report.cause_analysis
		c_head = "التحليل السببي للحالة الجوية" if lang == "ar" else "Meteorological Cause Analysis"
		fac_lis = "".join(f"<li>{e(f)}</li>" for f in ca.factors(lang))
		ai_sub = ""
		if report.ai_cause_narrative:
			ai_title = "التفسير العلمي المتعمق (Gemini)" if lang == "ar" else "AI Scientific Cause Synthesis (Gemini)"
			ai_sub = f"<h3>{e(ai_title)}</h3><p>{e(report.ai_cause_narrative)}</p>"
		cause_html = (
			f"<h2>{e(c_head)}</h2>"
			f"<p><strong>{e(ca.headline(lang))}</strong></p>"
			f"<p>{e(ca.summary(lang))}</p>"
			f"{f'<ul>{fac_lis}</ul>' if fac_lis else ''}"
			f"{ai_sub}"
		)

	hourly_html = ""
	if report.hourly:
		h_sec = "تفاصيل الساعات الأربع والعشرين لذلك اليوم" if lang == "ar" else "24-Hour Reanalysis Breakdown"
		h_rows: List[str] = []
		for hp in report.hourly:
			h_rows.append(
				"<tr>"
				f"<th scope=\"row\">{e(_short_time(hp.time))}</th>"
				f"<td>{e(describe_wmo_code(hp.weather_code, tr))}</td>"
				f"<td>{e(format_temp(hp.temperature_c, units, tr))}</td>"
				f"<td>{e(format_pct(hp.humidity_pct, tr))}</td>"
				f"<td>{e(format_precip(hp.precipitation_mm, units, tr))}</td>"
				f"<td>{e(format_wind_speed(hp.wind_speed_kmh, units, tr))} ({e(format_wind_speed(hp.wind_gusts_kmh, units, tr))})</td>"
				f"<td>{e(format_pressure(hp.pressure_msl_hpa, units, tr))}</td>"
				"</tr>"
			)
		hourly_html = (
			f"<h2>{e(h_sec)}</h2>"
			f"<table border=\"1\"><caption>{e(h_sec)}</caption>"
			"<thead><tr>"
			f"<th scope=\"col\">{e(tr('Time'))}</th>"
			f"<th scope=\"col\">{e(tr('Condition'))}</th>"
			f"<th scope=\"col\">{e(tr('Temperature'))}</th>"
			f"<th scope=\"col\">{e(tr('Humidity'))}</th>"
			f"<th scope=\"col\">{e(tr('Precipitation'))}</th>"
			f"<th scope=\"col\">{e(tr('Wind'))} ({e(tr('gusts'))})</th>"
			f"<th scope=\"col\">{e(tr('Sea-Level Pressure'))}</th>"
			f"</tr></thead><tbody>{''.join(h_rows)}</tbody></table>"
		)

	reg_warn_html = ""
	if report.data_source == "ghcn_daily" and getattr(report, "is_regional_fallback", False) and report.station_name:
		rw_txt = format_regional_fallback_warning(report.station_name, report.station_distance_km, lang)
		rw_lbl = "تنبيه محطة إقليمية" if lang == "ar" else "Regional Station Notice"
		reg_warn_html = f"<p role=\"alert\"><strong>{e(rw_lbl)}:</strong> {e(rw_txt)}</p>"

	h_sum = "الملخص اليومي والمقارنة المناخية" if lang == "ar" else "Daily Summary & Climate Normal Comparison"
	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{reg_warn_html}"
		f"{_build_copy_script_and_button(plain, tr)}"
		f"<p>{e(narration)}</p>"
		f"<h2>{e(h_sum)}</h2>"
		f"<table border=\"1\"><caption>{e(h_sum)}</caption>"
		f"<thead><tr><th scope=\"col\">{e(tr('Parameter'))}</th><th scope=\"col\">{e(tr('Value'))}</th></tr></thead>"
		f"<tbody>{sum_trs}</tbody></table>"
		f"{cause_html}"
		f"{hourly_html}"
		"</body></html>"
	)


def _entry_source_code(records: CityExtremeRecords, entry: ExtremeRecordEntry) -> str:
	raw = str(getattr(entry, "source", "") or "").strip().lower()
	if raw in ("ghcn", "ghcn_daily", "ghcn-daily"):
		return "ghcn"
	if raw == "era5":
		return "era5"
	ds = str(records.data_source or "era5").strip().lower()
	if ds in ("ghcn", "ghcn_daily"):
		return "ghcn"
	if ds == "hybrid":
		return "ghcn" if str(entry.date) < ERA5_MIN_DATE.isoformat() else "era5"
	return "era5"


def format_regional_fallback_warning(
	station_name: str,
	distance_km: Optional[float],
	lang: str = "ar",
) -> str:
	st = (station_name or "").strip() or "GHCN-Daily"
	dist_str = f"{float(distance_km):.1f}" if distance_km is not None else "?"
	if lang == "ar":
		return (
			f"لم تتوفر محطة رصد محلية لهذه الفترة؛ تم الاستعانة بأقرب محطة إقليمية متوفرة: "
			f"{st} على بُعد {dist_str} كم."
		)
	return (
		f"No local weather station was available for this period; using the nearest regional station: "
		f"{st} ({dist_str} km away)."
	)


def _entry_source_label(records: CityExtremeRecords, entry: ExtremeRecordEntry, lang: str = "ar") -> str:
	if _entry_source_code(records, entry) != "ghcn":
		return "ERA5"
	st_name = (getattr(entry, "station_name", "") or "").strip()
	st_dist = getattr(entry, "station_distance_km", None)
	if not st_name and records.station_name:
		st_name = records.station_name
		st_dist = records.station_distance_km if st_dist is None else st_dist
	if st_name:
		if st_dist is not None:
			unit_km = "كم" if lang == "ar" else "km"
			return f"GHCN — {st_name} ({st_dist:.1f} {unit_km})"
		return f"GHCN — {st_name}"
	return "GHCN"


def _record_source_label(records: CityExtremeRecords, lang: str) -> str:
	ds = (records.data_source or "era5").strip().lower()
	if ds in ("ghcn", "ghcn_daily"):
		st = records.station_name or records.station_id or "GHCN-Daily"
		if lang == "ar":
			dist = (
				f" على بُعد {records.station_distance_km:.1f} كم"
				if records.station_distance_km is not None
				else ""
			)
			return f"محطة NOAA GHCN-Daily: {st}{dist}"
		dist_en = (
			f" ({records.station_distance_km:.1f} km away)"
			if records.station_distance_km is not None
			else ""
		)
		return f"NOAA GHCN-Daily station: {st}{dist_en}"
	if ds == "hybrid":
		st = records.station_name or records.station_id
		if lang == "ar":
			st_clause = ""
			if st:
				dist = (
					f" على بُعد {records.station_distance_km:.1f} كم"
					if records.station_distance_km is not None
					else ""
				)
				st_clause = f" (المحطة: {st}{dist})"
			return f"نموذج هجين: محطات NOAA GHCN-Daily قبل 1940{st_clause} + إعادة تحليل ERA5 الشبكية من 1940"
		st_clause_en = ""
		if st:
			dist_en = (
				f", {records.station_distance_km:.1f} km away"
				if records.station_distance_km is not None
				else ""
			)
			st_clause_en = f" (station: {st}{dist_en})"
		return (
			"Hybrid: NOAA GHCN-Daily station data before 1940"
			f"{st_clause_en} + ERA5 gridded reanalysis from 1940 onward"
		)
	return "إعادة تحليل ERA5 الشبكية" if lang == "ar" else "ERA5 gridded reanalysis"


def _period_summary_lines(records: CityExtremeRecords, lang: str) -> List[str]:
	missing = records.missing_days
	eff_start = records.effective_start_date or records.start_date
	eff_end = records.effective_end_date or records.end_date
	pre_days = max(0, int(records.pre_1940_days_fetched or 0))
	cov_pct = records.coverage_pct
	gap_filled = max(0, int(getattr(records, "gap_filled_days", 0) or 0))
	if lang == "ar":
		lines = [
			f"الفترة المطلوبة: {records.start_date} إلى {records.end_date} | "
			f"الفترة الفعلية المتوفرة: {eff_start} إلى {eff_end}",
			f"إجمالي الأيام الصالحة: {records.total_days_analyzed} ({cov_pct:.1f}%) | "
			f"الأيام المفقودة: {missing} | "
			f"عدد أيام ما قبل 1940 التي جُلبت: {pre_days}",
		]
		if gap_filled > 0:
			lines.append(f"أيام جرى سد فجواتها عبر محطات مساعدة: {gap_filled}")
		return lines
	lines_en = [
		f"Requested period: {records.start_date} to {records.end_date} | "
		f"Actual available period: {eff_start} to {eff_end}",
		f"Valid days analyzed: {records.total_days_analyzed} ({cov_pct:.1f}%) | "
		f"Missing days: {missing} | "
		f"Pre-1940 days fetched: {pre_days}",
	]
	if gap_filled > 0:
		lines_en.append(f"Gap-filled days via auxiliary stations: {gap_filled}")
	return lines_en


def _period_summary_line(records: CityExtremeRecords, lang: str) -> str:
	return " | ".join(_period_summary_lines(records, lang))


def _station_summary_line(records: CityExtremeRecords, lang: str) -> str:
	parts_list = getattr(records, "participating_stations", None) or []
	if len(parts_list) > 1:
		formatted_items: List[str] = []
		for item in parts_list:
			sname = str(item.get("station_name") or item.get("station_id") or "")
			dist = item.get("distance_km")
			days_c = item.get("days_contributed")
			if lang == "ar":
				d_txt = f"{float(dist):.1f} كم" if dist is not None else ""
				c_txt = f"، {int(days_c)} يوم" if days_c is not None else ""
				formatted_items.append(f"{sname} ({d_txt}{c_txt})")
			else:
				d_txt = f"{float(dist):.1f} km" if dist is not None else ""
				c_txt = f", {int(days_c)} days" if days_c is not None else ""
				formatted_items.append(f"{sname} ({d_txt}{c_txt})")
		prefix = "المحطات المشاركة (دمج متعدد المحطات): " if lang == "ar" else "Participating GHCN stations (multi-station composite): "
		return prefix + "؛ ".join(formatted_items) if lang == "ar" else prefix + "; ".join(formatted_items)

	name = records.station_name or records.station_id
	if not name:
		return ""
	sid_part = f" ({records.station_id})" if records.station_id and records.station_id != name else ""
	if lang == "ar":
		dist = (
			f" | البُعد عن المدينة: {records.station_distance_km:.1f} كم"
			if records.station_distance_km is not None
			else ""
		)
		return f"محطة GHCN-Daily: {name}{sid_part}{dist}"
	dist_en = (
		f" | Distance from city: {records.station_distance_km:.1f} km"
		if records.station_distance_km is not None
		else ""
	)
	return f"GHCN-Daily station: {name}{sid_part}{dist_en}"


def _warning_lines(records: CityExtremeRecords, lang: str) -> List[str]:
	lines: List[str] = []
	if getattr(records, "regional_fallback_used", False) and (records.station_name or records.station_id):
		prefix = "تنبيه محطة إقليمية: " if lang == "ar" else "Regional Station Notice: "
		lines.append(
			prefix
			+ format_regional_fallback_warning(
				records.station_name or records.station_id,
				records.station_distance_km,
				lang,
			)
		)
	if getattr(records, "pre1940_unavailable", False):
		base = PRE1940_UNAVAILABLE_WARNING_AR if lang == "ar" else PRE1940_UNAVAILABLE_WARNING_EN
		prefix = "تنبيه: " if lang == "ar" else "Warning: "
		lines.append(prefix + base)
		detail = str(getattr(records, "pre1940_unavailable_detail", "") or "").strip()
		if detail:
			label = "سبب عدم توفر بيانات ما قبل 1940" if lang == "ar" else "Pre-1940 data unavailability reason"
			lines.append(f"{label}: {detail[:300]}")
	return lines


def format_extreme_records_narration(
	records: CityExtremeRecords,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	"""Composes a concise broadcast spoken summary of the #1 extreme records for the chosen period."""
	tr, lang = get_translator(lang_preference)
	eff_start = records.effective_start_date or records.start_date
	eff_end = records.effective_end_date or records.end_date
	pre_days = max(0, int(records.pre_1940_days_fetched or 0))
	if lang == "ar":
		missing_txt = f"، الأيام المفقودة: {records.missing_days}"
		parts: List[str] = []
		if records.pre1940_unavailable:
			parts.append("تنبيه: " + PRE1940_UNAVAILABLE_WARNING_AR)
		parts.append(
			f"سجل الحالات التاريخية القياسية لمنطقة {records.location_name} للفترة المطلوبة من {records.start_date} إلى {records.end_date} "
			f"(الفترة الفعلية المتوفرة من {eff_start} إلى {eff_end}؛ {records.total_days_analyzed} يومًا صالحًا مرصودًا؛ "
			f"عدد أيام ما قبل 1940 التي جُلبت: {pre_days}{missing_txt})، وفق {_record_source_label(records, lang)}."
		)
		if records.hottest_days:
			top = records.hottest_days[0]
			parts.append(f"أحر يوم في السجل كان بتاريخ {top.date} بحرارة عظمى بلغت {format_temp(top.value, units, tr)}.")
		if records.coldest_daytime_maxima:
			top = records.coldest_daytime_maxima[0]
			parts.append(f"وأبرد نهار سُجّل بتاريخ {top.date} بحرارة عظمى نهارية لم تتجاوز {format_temp(top.value, units, tr)}.")
		if records.coldest_nights:
			top = records.coldest_nights[0]
			parts.append(f"وأبرد ليلة سُجلت بتاريخ {top.date} بحرارة صغرى هبطت إلى {format_temp(top.value, units, tr)}.")
		if records.wettest_days:
			top = records.wettest_days[0]
			parts.append(f"وأغزر يوم مطرًا كان بتاريخ {top.date} بكمية هطول بلغت {format_precip(top.value, units, tr)}.")
		if records.windiest_days:
			top = records.windiest_days[0]
			parts.append(f"وأشد يوم رياحًا وهبات سُجل بتاريخ {top.date} بسرعة بلغت {format_wind_speed(top.value, units, tr)}.")
		return " ".join(parts)

	missing_en = f"; missing days: {records.missing_days}"
	parts_en: List[str] = []
	if records.pre1940_unavailable:
		parts_en.append("Warning: " + PRE1940_UNAVAILABLE_WARNING_EN)
	parts_en.append(
		f"Historical extreme weather records for {records.location_name} for the requested period {records.start_date} through {records.end_date} "
		f"(actual available period {eff_start} through {eff_end}; {records.total_days_analyzed} valid days analyzed; "
		f"pre-1940 days fetched: {pre_days}{missing_en}), based on {_record_source_label(records, lang)}."
	)
	if records.hottest_days:
		top = records.hottest_days[0]
		parts_en.append(f"The hottest recorded day occurred on {top.date} at {format_temp(top.value, units, tr)}.")
	if records.coldest_daytime_maxima:
		top = records.coldest_daytime_maxima[0]
		parts_en.append(
			f"The coldest recorded daytime high occurred on {top.date}, reaching only {format_temp(top.value, units, tr)}."
		)
	if records.coldest_nights:
		top = records.coldest_nights[0]
		parts_en.append(f"The coldest recorded night occurred on {top.date} at {format_temp(top.value, units, tr)}.")
	if records.wettest_days:
		top = records.wettest_days[0]
		parts_en.append(f"The wettest day on record was {top.date} with {format_precip(top.value, units, tr)}.")
	if records.windiest_days:
		top = records.windiest_days[0]
		parts_en.append(f"Peak wind gusts reached {format_wind_speed(top.value, units, tr)} on {top.date}.")
	return " ".join(parts_en)


def _cause_record_label(key: str, records: CityExtremeRecords, lang: str) -> str:
	date_str = ""
	if key == "hottest" and records.hottest_days:
		date_str = records.hottest_days[0].date
		base = "سبب أحر يوم قياسي" if lang == "ar" else "Cause of #1 Hottest Day"
	elif key == "coldest" and records.coldest_nights:
		date_str = records.coldest_nights[0].date
		base = "سبب أبرد ليلة قياسية" if lang == "ar" else "Cause of #1 Coldest Night"
	elif key == "coldest_daytime" and records.coldest_daytime_maxima:
		date_str = records.coldest_daytime_maxima[0].date
		base = "سبب أبرد نهار قياسي (درجة عظمى نهارية)" if lang == "ar" else "Cause of #1 Coldest Daytime High"
	elif key == "wettest" and records.wettest_days:
		date_str = records.wettest_days[0].date
		base = "سبب أغزر عاصفة مطرية قياسية" if lang == "ar" else "Cause of #1 Wettest Rainstorm"
	elif key == "windiest" and records.windiest_days:
		date_str = records.windiest_days[0].date
		base = "سبب أشد يوم رياحًا قياسيًا" if lang == "ar" else "Cause of #1 Strongest Wind Day"
	else:
		base = key
	return f"{base} ({date_str})" if date_str else base


def format_extreme_records_text(
	records: CityExtremeRecords,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	title = (
		f"سجل الحالات التاريخية القياسية: {records.location_name}"
		if lang == "ar"
		else f"Historical Extreme Weather Records: {records.location_name}"
	)
	lines: List[str] = [f"=== {title} ==="]
	lines.extend(_warning_lines(records, lang))
	lines.extend(_period_summary_lines(records, lang))
	station_line = _station_summary_line(records, lang)
	if station_line:
		lines.append(station_line)
	lines.extend(
		[
			f"{'مصدر البيانات' if lang == 'ar' else 'Data Source'}: {_record_source_label(records, lang)}",
			"",
		]
	)

	sections = [
		(
			"أحر 5 أيام (موجات الحر القياسية)" if lang == "ar" else "Top 5 Hottest Days (Record Heatwaves)",
			records.hottest_days,
			lambda v: format_temp(v, units, tr),
		),
		(
			"أبرد 5 درجات عظمى نهارية" if lang == "ar" else "Top 5 Coldest Daytime Highs (Coldest Days)",
			records.coldest_daytime_maxima,
			lambda v: format_temp(v, units, tr),
		),
		(
			"أبرد 5 ليالٍ (درجات صغرى)" if lang == "ar" else "Top 5 Coldest Nights (Nighttime Lows)",
			records.coldest_nights,
			lambda v: format_temp(v, units, tr),
		),
		(
			"أغزر 5 أيام مطرًا في تاريخ السجل" if lang == "ar" else "Top 5 Wettest Days on Record",
			records.wettest_days,
			lambda v: format_precip(v, units, tr),
		),
		(
			"أشد 5 أيام رياحًا وهبات في تاريخ السجل" if lang == "ar" else "Top 5 Strongest Wind & Gust Days",
			records.windiest_days,
			lambda v: format_wind_speed(v, units, tr),
		),
	]
	for sec_title, entries, fmt_fn in sections:
		lines.append(f"--- {sec_title} ---")
		if not entries:
			lines.append("لا توجد حالات مسجلة لهذه الفئة ضمن الفترة المحددة." if lang == "ar" else "No records found for this category in the selected period.")
		else:
			for ent in entries:
				hijri_s = _format_hijri_inline(ent.date, lang)
				h_part = f" ({hijri_s})" if hijri_s else ""
				src_code = "GHCN" if _entry_source_code(records, ent) == "ghcn" else "ERA5"
				st_lbl = _entry_source_label(records, ent, lang)
				st_extra = st_lbl[len("GHCN"):] if (src_code == "GHCN" and st_lbl.startswith("GHCN")) else ""
				lines.append(
					f"{ent.rank}. {ent.date}{h_part}: {fmt_fn(ent.value)} [{src_code}]{st_extra}"
				)
		lines.append("")

	if records.top_record_causes:
		lines.append(
			"--- التحليل السببي لأبرز الحالات القياسية ---"
			if lang == "ar"
			else "--- Meteorological Cause Analysis of Top Extreme Records ---"
		)
		for key in ("hottest", "coldest_daytime", "coldest", "wettest", "windiest"):
			ca = records.top_record_causes.get(key)
			if ca is None:
				continue
			lines.append(f"* {_cause_record_label(key, records, lang)}: {ca.headline(lang)}")
			lines.append(f"  {ca.summary(lang)}")
		lines.append("")

	return "\n".join(lines).strip()


def format_extreme_records_html(
	records: CityExtremeRecords,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	plain = format_extreme_records_text(records, units, lang_preference)
	narration = format_extreme_records_narration(records, units, lang_preference)

	title = (
		f"سجل الحالات التاريخية القياسية: {records.location_name}"
		if lang == "ar"
		else f"Historical Extreme Weather Records: {records.location_name}"
	)
	missing = records.missing_days
	eff_start = records.effective_start_date or records.start_date
	eff_end = records.effective_end_date or records.end_date
	pre_days = max(0, int(records.pre_1940_days_fetched or 0))
	warn_html_parts: List[str] = []
	if getattr(records, "regional_fallback_used", False) and (records.station_name or records.station_id):
		rw_lbl = "تنبيه محطة إقليمية" if lang == "ar" else "Regional Station Notice"
		rw_msg = format_regional_fallback_warning(
			records.station_name or records.station_id,
			records.station_distance_km,
			lang,
		)
		warn_html_parts.append(f"<p role=\"alert\"><strong>{e(rw_lbl)}:</strong> {e(rw_msg)}</p>")
	if records.pre1940_unavailable:
		w = PRE1940_UNAVAILABLE_WARNING_AR if lang == "ar" else PRE1940_UNAVAILABLE_WARNING_EN
		w_lbl = "تنبيه" if lang == "ar" else "Warning"
		block = f"<p role=\"alert\"><strong>{e(w_lbl)}:</strong> {e(w)}"
		detail = str(records.pre1940_unavailable_detail or "").strip()
		if detail:
			label = "سبب عدم توفر بيانات ما قبل 1940" if lang == "ar" else "Pre-1940 data unavailability reason"
			block += f"<br><strong>{e(label)}:</strong> {e(detail[:300])}"
		block += "</p>"
		warn_html_parts.append(block)
	warn_html = "".join(warn_html_parts)

	cov_pct = records.coverage_pct
	gap_filled = max(0, int(getattr(records, "gap_filled_days", 0) or 0))
	meta_parts = [
		f"<strong>{'الفترة المطلوبة' if lang == 'ar' else 'Requested Period'}:</strong> "
		f"{e(records.start_date)} – {e(records.end_date)}",
		f"<strong>{'الفترة الفعلية المتوفرة' if lang == 'ar' else 'Actual Available Period'}:</strong> "
		f"{e(eff_start)} – {e(eff_end)}",
		f"<strong>{'إجمالي الأيام الصالحة' if lang == 'ar' else 'Valid days analyzed'}:</strong> "
		f"{records.total_days_analyzed} ({cov_pct:.1f}%)",
		f"<strong>{'الأيام المفقودة' if lang == 'ar' else 'Missing days'}:</strong> {missing}",
		f"<strong>{'عدد أيام ما قبل 1940 التي جُلبت' if lang == 'ar' else 'Pre-1940 days fetched'}:</strong> "
		f"{pre_days}",
		f"<strong>{'مصدر البيانات' if lang == 'ar' else 'Data source'}:</strong> "
		f"{e(_record_source_label(records, lang))}",
	]
	if gap_filled > 0:
		meta_parts.append(
			f"<strong>{'أيام مسدودة عبر محطات مساعدة' if lang == 'ar' else 'Gap-filled days (auxiliary stations)'}:</strong> "
			f"{gap_filled}"
		)
	meta_p = f"<p>{' | '.join(meta_parts)}</p>"
	station_line = _station_summary_line(records, lang)
	if station_line:
		meta_p += f"<p>{e(station_line)}</p>"
	meta_p += f"<p>{e(narration)}</p>"

	sections = [
		(
			"أحر 5 أيام (موجات الحر القياسية)" if lang == "ar" else "Top 5 Hottest Days (Record Heatwaves)",
			records.hottest_days,
			lambda v: format_temp(v, units, tr),
		),
		(
			"أبرد 5 درجات عظمى نهارية" if lang == "ar" else "Top 5 Coldest Daytime Highs (Coldest Days)",
			records.coldest_daytime_maxima,
			lambda v: format_temp(v, units, tr),
		),
		(
			"أبرد 5 ليالٍ (درجات صغرى)" if lang == "ar" else "Top 5 Coldest Nights (Nighttime Lows)",
			records.coldest_nights,
			lambda v: format_temp(v, units, tr),
		),
		(
			"أغزر 5 أيام مطرًا في تاريخ المدينة" if lang == "ar" else "Top 5 Wettest Days in City History",
			records.wettest_days,
			lambda v: format_precip(v, units, tr),
		),
		(
			"أشد 5 أيام رياحًا وهبات في تاريخ المدينة" if lang == "ar" else "Top 5 Strongest Wind & Gust Days",
			records.windiest_days,
			lambda v: format_wind_speed(v, units, tr),
		),
	]

	col_rank = "المرتبة" if lang == "ar" else "Rank"
	col_date = "التاريخ الميلادي" if lang == "ar" else "Gregorian Date"
	col_hijri = "التاريخ الهجري (تقديري)" if lang == "ar" else "Approx. Hijri Date"
	col_val = "القيمة القياسية" if lang == "ar" else "Recorded Value"
	col_source = "المصدر" if lang == "ar" else "Source"
	col_station = "المحطة المصدرية" if lang == "ar" else "Station"
	show_station_col = bool(records.has_ghcn_station or getattr(records, "participating_stations", None))

	sec_blocks: List[str] = []
	for sec_title, entries, fmt_fn in sections:
		sec_blocks.append(f"<h2>{e(sec_title)}</h2>")
		if not entries:
			sec_blocks.append(f"<p>{'لا توجد حالات مسجلة.' if lang == 'ar' else 'No records found.'}</p>")
			continue
		rows = []
		for ent in entries:
			src_tag = "GHCN" if _entry_source_code(records, ent) == "ghcn" else "ERA5"
			station_cell = ""
			if show_station_col:
				if src_tag == "GHCN":
					st_full = _entry_source_label(records, ent, lang)
					st_only = st_full[len("GHCN — "):] if st_full.startswith("GHCN — ") else "-"
				else:
					st_only = "-"
				station_cell = f"<td>{e(st_only)}</td>"
			rows.append(
				"<tr>"
				f"<th scope=\"row\">{ent.rank}</th>"
				f"<td>{e(ent.date)}</td>"
				f"<td>{e(_format_hijri_inline(ent.date, lang) or '-')}</td>"
				f"<td>{e(fmt_fn(ent.value))}</td>"
				f"<td>{e(src_tag)}</td>"
				f"{station_cell}"
				"</tr>"
			)
		st_th = f"<th scope=\"col\">{e(col_station)}</th>" if show_station_col else ""
		sec_blocks.append(
			f"<table border=\"1\"><caption>{e(sec_title)}</caption>"
			f"<thead><tr><th scope=\"col\">{e(col_rank)}</th><th scope=\"col\">{e(col_date)}</th>"
			f"<th scope=\"col\">{e(col_hijri)}</th><th scope=\"col\">{e(col_val)}</th>"
			f"<th scope=\"col\">{e(col_source)}</th>{st_th}</tr></thead>"
			f"<tbody>{''.join(rows)}</tbody></table>"
		)

	cause_sec = ""
	if records.top_record_causes:
		c_head = (
			"التحليل السببي لأبرز الحالات القياسية"
			if lang == "ar"
			else "Meteorological Cause Analysis of Top Extreme Records"
		)
		c_items: List[str] = []
		for key in ("hottest", "coldest_daytime", "coldest", "wettest", "windiest"):
			ca = records.top_record_causes.get(key)
			if ca is None:
				continue
			lbl = _cause_record_label(key, records, lang)
			fac_lis = "".join(f"<li>{e(f)}</li>" for f in ca.factors(lang)[:4])
			c_items.append(
				f"<h3>{e(lbl)}</h3>"
				f"<p><strong>{e(ca.headline(lang))}</strong></p>"
				f"<p>{e(ca.summary(lang))}</p>"
				f"{f'<ul>{fac_lis}</ul>' if fac_lis else ''}"
			)
		if c_items:
			cause_sec = f"<h2>{e(c_head)}</h2>{''.join(c_items)}"

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{warn_html}"
		f"{_build_copy_script_and_button(plain, tr)}"
		f"{meta_p}"
		f"{''.join(sec_blocks)}"
		f"{cause_sec}"
		"</body></html>"
	)
