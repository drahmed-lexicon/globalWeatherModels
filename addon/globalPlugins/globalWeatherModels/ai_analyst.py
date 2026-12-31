# -*- coding: utf-8 -*-
"""Gemini AI Meteorological Analyst & Interactive Weather Q&A (`ai_analyst.py`) for NVDA (v1.7.0).

Reuses the DPAPI-encrypted Gemini API key configured in the add-on via pure-stdlib
`urllib.request` against the official Gemini Interactions REST API:

    POST https://generativelanguage.googleapis.com/v1beta/interactions
    headers:
        x-goog-api-key: <API key>
        Api-Revision: 2026-05-20

Capabilities:
  1. Journalistic Broadcast Weather Bulletin & Scientific Model-Divergence Synthesis
     strictly grounded in real fetched Open-Meteo surface, upper-air (500/850 hPa),
     multi-model comparison, and run-to-run diff data — with instant silent fallback
     to local `bulletin_generator.py` whenever offline, unconfigured, or rate-limited.
  2. Interactive Weather Q&A (`NVDA+W` -> `Q`) supporting multi-turn follow-up questions
     (`previous_interaction_id`) grounded in the active location's live atmospheric dataset.
"""

from __future__ import annotations

import html
import json
import re
import socket
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import urllib.error
import urllib.request

from .bulletin_generator import (
	analyze_synoptic_situation,
	bearing_to_cardinal_8,
	generate_bulletin_html,
	generate_bulletin_text,
)
from .earthquakes import (
	EarthquakeReport,
	detect_earthquake_query_intent,
)
from .historical_records import (
	CityExtremeRecords,
	HistoricalDayReport,
	detect_historical_query_intent,
	pre1940_unavailable_warning,
)
from .outlook_analyzer import WeeklyOutlookResult, consensus_label
from .run_diff import RunDiffResult, format_run_diff_bulletin_paragraph
from .weather_data import (
	AirQualityReport,
	ForecastReport,
	N_,
	SynopticDataset,
	UnitPreferences,
	_build_copy_script_and_button,
	degrees_to_compass,
	describe_wmo_code,
	format_pct,
	format_precip,
	format_pressure,
	format_temp,
	format_visibility,
	format_wind_speed,
	get_model_label,
	get_translator,
)

INTERACTIONS_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
API_REVISION = "2026-05-20"

DEFAULT_ANALYST_MODEL = "gemini-3.8-flash"
VALID_ANALYST_MODELS: Tuple[Tuple[str, str], ...] = (
	("gemini-3.8-flash", N_("Gemini 3.8 Flash (Fast & Balanced Broadcast Analyst - Recommended)")),
	("gemini-3.5-flash-lite", N_("Gemini 3.5 Flash-Lite (Ultra-Fast & Lowest Cost)")),
	("gemini-4-argon", N_("Gemini 4 Argon (Deepest Scientific Synoptic Reasoning)")),
)

QUICK_QUESTIONS_AR: Tuple[str, ...] = (
	"هل يناسب الجو السفر والتنقل على الطرق غدًا؟",
	"متى تكون ذروة نشاط الرياح أو الغبار أو فرص الأمطار؟",
	"اشرح لي علميًا أسباب الحالة الجوية الحالية ومدى اتفاق النماذج العالمية.",
	"ما أحدث الزلازل أو الهزات القريبة من هذه المدينة وما مدى خطورتها؟",
	"ما الملابس والاحتياطات اليومية المناسبة لنهار اليوم وهذه الليلة؟",
	"ما أحر وأبرد يوم وأغزر مطر مرّ في تاريخ هذه المدينة منذ عام 1940؟",
	"كيف كان الطقس في هذه المنطقة يوم 15 يوليو 1925 وفق سجلات المحطات التاريخية؟",
)

QUICK_QUESTIONS_EN: Tuple[str, ...] = (
	"Is tomorrow's weather suitable for road travel and outdoor plans?",
	"When is the peak wind, dust, or precipitation expected?",
	"Explain scientifically what is driving the current weather and model agreement.",
	"Are there any recent earthquakes or aftershocks near this city?",
	"What clothing and practical precautions are best for today and tonight?",
	"What are the all-time hottest, coldest, and wettest days in this city since 1940?",
	"What was the weather like in this area on July 15, 1925 in historical station records?",
)


class GeminiAnalystError(Exception):
	"""Raised when a Gemini analyst request fails (caught for silent fallback in bulletins)."""


def normalize_gemini_text_model(model_id: str) -> str:
	"""Ensures a current Interactions-compatible Gemini model, substituting deprecated 1.5/2.0/2.5 IDs."""
	cleaned = (model_id or "").strip()
	if not cleaned or cleaned.startswith(("gemini-2.5-", "gemini-2.0-", "gemini-1.5-")):
		return DEFAULT_ANALYST_MODEL
	valid_ids = {m_id for m_id, _lbl in VALID_ANALYST_MODELS}
	return cleaned if cleaned in valid_ids else DEFAULT_ANALYST_MODEL


def _strip_markdown_noise(text: str) -> str:
	"""Cleans raw Markdown symbols (`**`, `###`, backticks) so NVDA and TTS read clean prose."""
	out = (text or "").replace("\r\n", "\n").strip()
	out = re.sub(r"\*\*(.+?)\*\*", r"\1", out)
	out = re.sub(r"__(.+?)__", r"\1", out)
	out = re.sub(r"`([^`]+)`", r"\1", out)
	return out.strip()


def build_grounding_context(
	report: ForecastReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
	synoptic: Optional[SynopticDataset] = None,
	outlook: Optional[WeeklyOutlookResult] = None,
	run_diff: Optional[RunDiffResult] = None,
	air_quality: Optional[AirQualityReport] = None,
	historical_day: Optional[HistoricalDayReport] = None,
	extreme_records: Optional[CityExtremeRecords] = None,
	hijri_date_str: Optional[str] = None,
	historical_notice: Optional[str] = None,
	earthquake_report: Optional[EarthquakeReport] = None,
) -> Dict[str, Any]:
	"""Serializes verified Open-Meteo metrics in the user's chosen units for strict AI grounding."""
	tr, lang = get_translator(lang_preference)
	cur = report.current

	ctx: Dict[str, Any] = {
		"location": report.location_name,
		"coordinates": {"latitude": round(report.latitude, 4), "longitude": round(report.longitude, 4)},
		"timezone": report.timezone,
		"primary_model": get_model_label(report.model_id, tr),
		"observation_time": cur.time or report.fetched_at,
	}
	if hijri_date_str:
		ctx["hijri_date_approximate"] = hijri_date_str
	ctx["current_conditions"] = {
		"condition": describe_wmo_code(cur.weather_code, tr),
		"temperature": format_temp(cur.temperature_c, units, tr),
		"feels_like": format_temp(cur.apparent_temperature_c, units, tr),
		"humidity": format_pct(cur.humidity_pct, tr),
		"dew_point": format_temp(cur.dew_point_c, units, tr),
		"sea_level_pressure": format_pressure(cur.pressure_msl_hpa, units, tr),
		"wind_speed": format_wind_speed(cur.wind_speed_kmh, units, tr),
		"wind_gusts": format_wind_speed(cur.wind_gusts_kmh, units, tr),
		"wind_direction": degrees_to_compass(cur.wind_direction_deg, tr),
		"cloud_cover": format_pct(cur.cloud_cover_pct, tr),
		"precipitation": format_precip(cur.precipitation_mm, units, tr),
		"visibility": format_visibility(cur.visibility_m, tr),
		"uv_index": cur.uv_index,
	}

	if synoptic is not None:
		diag = analyze_synoptic_situation(synoptic)
		ctx["synoptic_diagnostics"] = {
			"dominant_pressure_system": diag.system_type,
			"pressure_tendency_12h_hpa": round(diag.pressure_tendency_12h_hpa, 1)
			if diag.pressure_tendency_12h_hpa is not None
			else None,
			"pressure_tendency_24h_hpa": round(diag.pressure_tendency_24h_hpa, 1)
			if diag.pressure_tendency_24h_hpa is not None
			else None,
			"low_pressure_direction": bearing_to_cardinal_8(diag.low_center_bearing_deg, lang)
			if diag.low_center_bearing_deg is not None
			else None,
			"high_pressure_direction": bearing_to_cardinal_8(diag.high_center_bearing_deg, lang)
			if diag.high_center_bearing_deg is not None
			else None,
			"upper_500hpa_regime": diag.upper_500_regime,
			"upper_500hpa_geopotential_m": round(diag.upper_500_height_m, 0)
			if diag.upper_500_height_m is not None
			else None,
			"temp_850hpa": format_temp(diag.temp_850_c, units, tr) if diag.temp_850_c is not None else None,
			"air_mass_classification": diag.air_mass_category,
			"max_cape_24h_jkg": round(diag.cape_max_24h_jkg, 0) if diag.cape_max_24h_jkg is not None else None,
			"next_24h_total_precip": format_precip(diag.total_precip_24h_mm, units, tr),
			"next_24h_max_wind": format_wind_speed(diag.max_wind_24h_kmh, units, tr),
			"next_24h_max_gusts": format_wind_speed(diag.max_gusts_24h_kmh, units, tr),
		}

	# Next 24h sampled every 3 hours for temporal resolution (peak wind/rain/temp timing)
	sampled_hourly: List[Dict[str, Any]] = []
	start_idx = synoptic.current_hour_index if synoptic is not None else 0
	for hp in report.hourly[start_idx : start_idx + 25 : 3]:
		sampled_hourly.append(
			{
				"time": hp.time,
				"condition": describe_wmo_code(hp.weather_code, tr),
				"temp": format_temp(hp.temperature_c, units, tr),
				"precip_prob": format_pct(hp.precip_prob_pct, tr),
				"precip": format_precip(hp.precipitation_mm, units, tr),
				"wind": format_wind_speed(hp.wind_speed_kmh, units, tr),
				"gusts": format_wind_speed(hp.wind_gusts_kmh, units, tr),
			}
		)
	if sampled_hourly:
		ctx["hourly_next_24h_3hr_steps"] = sampled_hourly

	daily_list: List[Dict[str, Any]] = []
	for dp in report.daily[:7]:
		daily_list.append(
			{
				"date": dp.date,
				"condition": describe_wmo_code(dp.weather_code, tr),
				"max_temp": format_temp(dp.temp_max_c, units, tr),
				"min_temp": format_temp(dp.temp_min_c, units, tr),
				"precip_sum": format_precip(dp.precip_sum_mm, units, tr),
				"precip_prob_max": format_pct(dp.precip_prob_max_pct, tr),
				"max_wind": format_wind_speed(dp.wind_max_kmh, units, tr),
				"sunrise": dp.sunrise,
				"sunset": dp.sunset,
			}
		)
	ctx["daily_7_days"] = daily_list

	if outlook is not None and outlook.days:
		comp_days: List[Dict[str, Any]] = []
		for ds in outlook.days[:7]:
			comp_days.append(
				{
					"date": ds.date,
					"consensus": consensus_label(ds.consensus_tier, lang),
					"max_temp_spread_c": round(ds.spread_max_c, 1),
					"warmest_model": get_model_label(ds.warmest_model_id, tr) if ds.warmest_model_id else "",
					"coolest_model": get_model_label(ds.coolest_model_id, tr) if ds.coolest_model_id else "",
					"precip_spread_mm": round(ds.spread_precip_mm, 1),
					"wet_models": f"{ds.wet_models_count}/{ds.models_count}",
					"wettest_model": get_model_label(ds.wettest_model_id, tr) if ds.wettest_model_id else "",
					"driest_model": get_model_label(ds.driest_model_id, tr) if ds.driest_model_id else "",
				}
			)
		ctx["multi_model_comparison"] = {
			"models_compared": [get_model_label(m, tr) for m in outlook.model_ids],
			"daily_agreement": comp_days,
		}

	if run_diff is not None and run_diff.has_significant_changes:
		ctx["latest_model_run_changes"] = [
			(it.text_ar if lang == "ar" else it.text_en) for it in run_diff.items[:5]
		]

	if air_quality is not None:
		peak_dust = max((hp.dust_ugm3 or 0.0 for hp in air_quality.hourly[:48]), default=0.0)
		peak_dust_time = ""
		for hp in air_quality.hourly[:48]:
			if (hp.dust_ugm3 or 0.0) == peak_dust and peak_dust > 0:
				peak_dust_time = hp.time
				break
		ctx["air_quality_and_dust"] = {
			"current_dust_ugm3": air_quality.current.dust_ugm3,
			"current_pm10_ugm3": air_quality.current.pm10_ugm3,
			"current_us_aqi": air_quality.current.us_aqi,
			"peak_48h_dust_ugm3": round(peak_dust, 1),
			"peak_48h_dust_time": peak_dust_time,
		}

	if historical_day is not None:
		hist_ctx: Dict[str, Any] = {
			"date": historical_day.date,
			"data_source": historical_day.data_source,
			"max_temperature": format_temp(historical_day.temp_max_c, units, tr),
			"min_temperature": format_temp(historical_day.temp_min_c, units, tr),
			"mean_temperature": format_temp(historical_day.temp_mean_c, units, tr),
			"total_precipitation": format_precip(historical_day.precip_sum_mm, units, tr),
		}
		if historical_day.data_source == "ghcn_daily":
			hist_ctx["station_id"] = historical_day.station_id
			hist_ctx["station_name"] = historical_day.station_name
			hist_ctx["station_distance_km"] = historical_day.station_distance_km
			hist_ctx["station_elevation_m"] = historical_day.station_elevation_m
			if historical_day.snowfall_mm is not None:
				hist_ctx["snowfall_mm"] = historical_day.snowfall_mm
			if historical_day.snow_depth_mm is not None:
				hist_ctx["snow_depth_mm"] = historical_day.snow_depth_mm
		else:
			hist_ctx.update(
				{
					"condition": describe_wmo_code(historical_day.weather_code, tr),
					"max_wind_speed": format_wind_speed(historical_day.wind_max_kmh, units, tr),
					"max_wind_gusts": format_wind_speed(historical_day.wind_gusts_max_kmh, units, tr),
					"dominant_wind_direction": degrees_to_compass(historical_day.wind_dir_dominant_deg, tr),
					"mean_sea_level_pressure": format_pressure(historical_day.pressure_mean_hpa, units, tr),
					"mean_relative_humidity": format_pct(historical_day.humidity_mean_pct, tr),
					"normal_max_temp": format_temp(historical_day.normal_max_c, units, tr)
					if historical_day.normal_max_c is not None
					else None,
					"normal_min_temp": format_temp(historical_day.normal_min_c, units, tr)
					if historical_day.normal_min_c is not None
					else None,
					"anomaly_vs_normal_c": historical_day.anomaly_mean_c,
				}
			)
		if historical_day.cause_analysis is not None:
			ca = historical_day.cause_analysis
			hist_ctx["historical_cause_reconstruction"] = {
				"event_category": ca.event_category,
				"mechanism": ca.mechanism_code,
				"headline": ca.headline(lang),
				"summary": ca.summary(lang),
				"physical_factors": ca.factors(lang),
				"diagnostics": ca.diagnostics.to_dict(),
			}
		ctx["historical_day_reanalysis"] = hist_ctx

	if historical_notice:
		ctx["historical_archive_notice"] = historical_notice

	if extreme_records is not None:
		ds = getattr(extreme_records, "data_source", "era5")

		def _entry_source(entry: Any) -> str:
			raw = str(getattr(entry, "source", "") or "").strip().lower()
			if raw in ("ghcn", "ghcn_daily", "ghcn-daily"):
				return "GHCN"
			if raw == "era5":
				return "ERA5"
			if ds in ("ghcn", "ghcn_daily"):
				return "GHCN"
			if ds == "hybrid":
				return "GHCN" if str(getattr(entry, "date", "")) < "1940-01-01" else "ERA5"
			return "ERA5"

		eff_start = getattr(extreme_records, "effective_start_date", "") or extreme_records.start_date
		eff_end = getattr(extreme_records, "effective_end_date", "") or extreme_records.end_date
		ext_ctx: Dict[str, Any] = {
			"archive_span": f"{extreme_records.start_date} to {extreme_records.end_date}",
			"actual_available_span": f"{eff_start} to {eff_end}",
			"data_source": ds,
			"pre_1940_days_fetched": int(getattr(extreme_records, "pre_1940_days_fetched", 0) or 0),
			"pre1940_data_unavailable": bool(getattr(extreme_records, "pre1940_unavailable", False)),
			"total_days_analyzed": extreme_records.total_days_analyzed,
			"missing_days": getattr(extreme_records, "missing_days", 0),
			"top_5_hottest_days": [
				{"rank": e.rank, "date": e.date, "max_temp": format_temp(e.value, units, tr), "source": _entry_source(e)}
				for e in extreme_records.hottest_days
			],
			"top_5_coldest_daytime_highs": [
				{
					"rank": e.rank,
					"date": e.date,
					"daytime_max_temp": format_temp(e.value, units, tr),
					"source": _entry_source(e),
				}
				for e in getattr(extreme_records, "coldest_daytime_maxima", [])
			],
			"top_5_coldest_nights": [
				{"rank": e.rank, "date": e.date, "min_temp": format_temp(e.value, units, tr), "source": _entry_source(e)}
				for e in extreme_records.coldest_nights
			],
			"top_5_wettest_days": [
				{
					"rank": e.rank,
					"date": e.date,
					"precipitation": format_precip(e.value, units, tr),
					"source": _entry_source(e),
				}
				for e in extreme_records.wettest_days
			],
			"top_5_windiest_days": [
				{
					"rank": e.rank,
					"date": e.date,
					"max_wind_or_gust": format_wind_speed(e.value, units, tr),
					"source": _entry_source(e),
				}
				for e in extreme_records.windiest_days
			],
		}
		if getattr(extreme_records, "pre1940_unavailable", False):
			ext_ctx["data_warning"] = pre1940_unavailable_warning(lang_preference)
		if getattr(extreme_records, "station_name", "") or getattr(extreme_records, "station_id", ""):
			ext_ctx["ghcn_station"] = {
				"station_id": getattr(extreme_records, "station_id", ""),
				"station_name": getattr(extreme_records, "station_name", ""),
				"distance_km": getattr(extreme_records, "station_distance_km", None),
			}
		if extreme_records.top_record_causes:
			ext_ctx["top_record_causes"] = {
				k: {"headline": v.headline(lang), "summary": v.summary(lang)}
				for k, v in extreme_records.top_record_causes.items()
			}
		ctx["city_all_time_extreme_records_since_1940"] = ext_ctx

	if earthquake_report is not None:
		ctx["recent_earthquake_activity"] = {
			"source_mode": earthquake_report.source_mode,
			"search_radius_km": earthquake_report.radius_km,
			"total_events_found": len(earthquake_report.events),
			"events": [
				{
					"magnitude": ev.magnitude,
					"mag_type": ev.mag_type,
					"place": ev.place,
					"distance_km": ev.distance_km,
					"direction": ev.direction_ar if lang == "ar" else ev.direction_en,
					"depth_km": ev.depth_km,
					"time_utc": ev.time_iso,
					"tsunami": ev.tsunami,
					"source": ev.source,
				}
				for ev in earthquake_report.events[:15]
			],
		}

	return ctx


def resolve_earthquake_context_for_question(
	question: str,
	eq_client: Any,
	latitude: float,
	longitude: float,
	location_name: str,
	radius_km: float = 500.0,
	source_mode: str = "both",
	timezone_name: str = "UTC",
	utc_offset_seconds: Optional[int] = None,
) -> Optional[EarthquakeReport]:
	"""Fetches recent nearby earthquake data when the Q&A prompt asks about seismic activity."""
	if eq_client is None or not detect_earthquake_query_intent(question):
		return None
	try:
		return eq_client.fetch_nearby(
			latitude=latitude,
			longitude=longitude,
			location_name=location_name,
			radius_km=radius_km,
			min_magnitude=2.0,
			days=30,
			source_mode=source_mode,
			limit=25,
			timezone_name=timezone_name,
			utc_offset_seconds=utc_offset_seconds,
			force_refresh=False,
		)
	except Exception:
		return None


def resolve_historical_context_for_question(
	question: str,
	client: Any,
	latitude: float,
	longitude: float,
	location_name: str,
	timezone: str = "auto",
	climate_cache: Optional[Any] = None,
	extreme_cache: Optional[Any] = None,
	ghcn_client: Optional[Any] = None,
	on_status: Optional[Callable[[str], None]] = None,
	notice_out: Optional[List[str]] = None,
) -> Tuple[Optional[HistoricalDayReport], Optional[CityExtremeRecords]]:
	"""Inspects `question` for historical dates (<1940 GHCN-Daily or >=1940 ERA5) or extreme records."""
	intent = detect_historical_query_intent(question)
	if not intent.is_historical:
		return None, None

	hist_day: Optional[HistoricalDayReport] = None
	ext_rec: Optional[CityExtremeRecords] = None

	if intent.target_date is not None:
		if intent.is_pre_1940:
			if ghcn_client is not None and hasattr(ghcn_client, "fetch_pre1940_day"):
				try:
					hist_day = ghcn_client.fetch_pre1940_day(
						latitude=latitude,
						longitude=longitude,
						location_name=location_name,
						target_date=intent.target_date,
						timezone=timezone,
						on_status=on_status,
						force_refresh=False,
					)
				except Exception as exc:
					hist_day = None
					if notice_out is not None:
						notice_out.append(str(exc))
		elif hasattr(client, "fetch_historical_day"):
			try:
				hist_day = client.fetch_historical_day(
					latitude=latitude,
					longitude=longitude,
					location_name=location_name,
					target_date=intent.target_date,
					timezone=timezone,
					climate_cache=climate_cache,
					force_refresh=False,
					include_cause=True,
				)
			except Exception:
				hist_day = None

	if intent.wants_extremes:
		range_start = intent.start_date or ""
		range_end = intent.end_date or ""
		if range_start and range_end and range_end < "1940-01-01":
			if ghcn_client is not None and hasattr(ghcn_client, "fetch_pre1940_extreme_records"):
				try:
					cached_ghcn = None
					if extreme_cache is not None:
						try:
							cached_ghcn = extreme_cache.get(
								latitude,
								longitude,
								location_name=location_name,
								start_date=range_start,
								end_date=range_end,
								source="ghcn_daily",
							)
						except Exception:
							cached_ghcn = None
					if cached_ghcn is not None:
						ext_rec = cached_ghcn
					else:
						ext_rec = ghcn_client.fetch_pre1940_extreme_records(
							latitude=latitude,
							longitude=longitude,
							location_name=location_name,
							start_date=range_start,
							end_date=range_end,
							on_status=on_status,
							force_refresh=False,
						)
						if extreme_cache is not None:
							try:
								extreme_cache.put(latitude, longitude, ext_rec)
							except Exception:
								pass
				except Exception as exc:
					ext_rec = None
					if notice_out is not None:
						notice_out.append(str(exc))
		elif hasattr(client, "fetch_city_extreme_records"):
			try:
				extreme_kwargs: Dict[str, Any] = {
					"latitude": latitude,
					"longitude": longitude,
					"location_name": location_name,
					"timezone": timezone,
					"extreme_cache": extreme_cache,
					"force_refresh": False,
					"include_top_causes": True,
					"start_date": range_start,
					"end_date": range_end,
				}
				if ghcn_client is not None:
					extreme_kwargs["ghcn_client"] = ghcn_client
				if on_status is not None:
					extreme_kwargs["on_status"] = on_status
				ext_rec = client.fetch_city_extreme_records(**extreme_kwargs)
			except Exception as exc:
				ext_rec = None
				if notice_out is not None:
					notice_out.append(str(exc))

	return hist_day, ext_rec


class GeminiWeatherAnalyst:
	"""Pure-stdlib Gemini Interactions API client for grounded weather journalism and Q&A."""

	def __init__(
		self,
		api_key: str,
		model: str = DEFAULT_ANALYST_MODEL,
		timeout: float = 22.0,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
	) -> None:
		self.api_key = (api_key or "").strip()
		self.model = normalize_gemini_text_model(model)
		self.timeout = float(timeout)
		self._urlopen = urlopen_fn

	@staticmethod
	def _extract_output_text(resp_obj: Dict[str, Any]) -> str:
		if not isinstance(resp_obj, dict):
			return ""
		direct = resp_obj.get("output_text")
		if isinstance(direct, str) and direct.strip():
			return direct.strip()

		steps = resp_obj.get("steps")
		if isinstance(steps, list):
			chunks: List[str] = []
			for step in steps:
				if isinstance(step, dict) and step.get("type") == "model_output":
					for part in step.get("content") or []:
						if isinstance(part, dict) and part.get("type") == "text":
							txt = str(part.get("text") or "").strip()
							if txt:
								chunks.append(txt)
			if chunks:
				return "\n\n".join(chunks).strip()
		return ""

	def _create_interaction(
		self,
		system_instruction: str,
		user_prompt: str,
		store: bool = False,
		previous_interaction_id: Optional[str] = None,
		use_google_search: bool = False,
	) -> Tuple[str, str]:
		"""Calls `POST /v1beta/interactions` and returns `(cleaned_text, interaction_id)`.

		When `use_google_search=True`, sends `\"tools\": [{\"google_search\": {}}]` and falls back
		safely to a standard request without `tools` if the model rejects the tool payload.
		"""
		if not self.api_key:
			raise GeminiAnalystError("Gemini API key is not configured.")

		def _send(with_search: bool) -> bytes:
			payload: Dict[str, Any] = {
				"model": self.model,
				"system_instruction": system_instruction,
				"input": [
					{
						"type": "user_input",
						"content": [{"type": "text", "text": user_prompt}],
					}
				],
				"store": bool(store),
			}
			if store and previous_interaction_id:
				payload["previous_interaction_id"] = previous_interaction_id
			if with_search:
				payload["tools"] = [{"google_search": {}}]

			raw_body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
			req = urllib.request.Request(
				INTERACTIONS_ENDPOINT,
				data=raw_body,
				method="POST",
				headers={
					"Content-Type": "application/json; charset=utf-8",
					"x-goog-api-key": self.api_key,
					"Api-Revision": API_REVISION,
				},
			)
			with self._urlopen(req, timeout=self.timeout) as resp:
				return resp.read()

		try:
			resp_bytes = _send(with_search=bool(use_google_search))
		except urllib.error.HTTPError as exc:
			detail = ""
			try:
				detail = exc.read().decode("utf-8", "replace")[:300]
			except Exception:
				pass
			finally:
				try:
					exc.close()
				except Exception:
					pass
			if use_google_search and exc.code in (400, 404, 422, 501):
				try:
					resp_bytes = _send(with_search=False)
				except urllib.error.HTTPError as exc2:
					detail2 = ""
					try:
						detail2 = exc2.read().decode("utf-8", "replace")[:300]
					except Exception:
						pass
					finally:
						try:
							exc2.close()
						except Exception:
							pass
					raise GeminiAnalystError(f"Gemini HTTP {exc2.code}: {detail2 or exc2.reason}") from exc2
				except (socket.timeout, TimeoutError, urllib.error.URLError, OSError) as exc2:
					raise GeminiAnalystError(f"Gemini network error: {exc2}") from exc2
			else:
				raise GeminiAnalystError(f"Gemini HTTP {exc.code}: {detail or exc.reason}") from exc
		except (socket.timeout, TimeoutError, urllib.error.URLError, OSError) as exc:
			raise GeminiAnalystError(f"Gemini network error: {exc}") from exc

		try:
			parsed = json.loads(resp_bytes.decode("utf-8"))
		except Exception as exc:
			raise GeminiAnalystError(f"Invalid JSON from Gemini: {exc}") from exc

		text = _strip_markdown_noise(self._extract_output_text(parsed))
		if not text:
			raise GeminiAnalystError("Gemini returned an empty text response.")
		interaction_id = str(parsed.get("id") or "")
		return text, interaction_id

	def generate_broadcast_bulletin(
		self,
		dataset: SynopticDataset,
		units: UnitPreferences,
		lang_preference: str = "auto",
		outlook: Optional[WeeklyOutlookResult] = None,
		run_diff: Optional[RunDiffResult] = None,
		hijri_date_str: Optional[str] = None,
	) -> Tuple[str, str]:
		"""Generates `(plain_text, semantic_html)` journalistic weather bulletin strictly from verified data."""
		tr, lang = get_translator(lang_preference)
		if not hijri_date_str:
			try:
				from .astronomy import format_hijri_for_report
				hijri_date_str = format_hijri_for_report(dataset.report, lang=lang, include_note=True)
			except Exception:
				hijri_date_str = None
		grounding = build_grounding_context(
			report=dataset.report,
			units=units,
			lang_preference=lang,
			synoptic=dataset,
			outlook=outlook,
			run_diff=run_diff,
			hijri_date_str=hijri_date_str,
		)
		grounding_json = json.dumps(grounding, ensure_ascii=False, indent=2)

		if lang == "ar":
			sys_inst = (
				"أنت كبير محرري الأرصاد الجوية ومذيع نشرات جوية تلفزيونية وإذاعية باللغة العربية الفصحى السلسة. "
				"قواعد صارمة لا يجوز مخالفتها إطلاقًا:\n"
				"1) التزم التزامًا حرفيًا بجميع الأرقام والتواريخ والوحدات والاتجاهات الواردة في بيانات JSON المرفقة فقط؛ يُمنع منعًا باتًا اختلاق أو تقدير أي رقم غير موجود في البيانات.\n"
				"2) قسّم النشرة إلى أربعة أقسام مسبوقة بعلامة '## ' للعنوان فقط دون نجوم Markdown:\n"
				"   ## الملخص العام والأجواء الراهنة\n"
				"   ## التحليل السينوبتيكي وأسباب الحالة وتباين النماذج\n"
				"   ## مسار الطقس خلال الأربع والعشرين ساعة والأيام المقبلة\n"
				"   ## التنبيهات والتوصيات العملية\n"
				"3) إذا أظهرت بيانات مقارنة النماذج أو فروق التحديث الأخير تباينًا، اشرح سببه العلمي بلغة رصينة وواضحة (مثل اختلاف تموضع الأخدود العلوي 500 هكتوباسكال أو تدفق الرطوبة أو الكتلة الهوائية في طبقة 850 هكتوباسكال).\n"
				"4) صُغ النص ليكون مريحًا جدًا لقارئ الشاشة NVDA وللمذيع الصوتي دون رموز زخرفية."
			)
			user_msg = f"صُغ النشرة الجوية الإخبارية المفصلة استنادًا حصريًا إلى البيانات التالية:\n{grounding_json}"
		else:
			lang_names = {"es": "Spanish (Español)", "fr": "French (Français)", "tr": "Turkish (Türkçe)", "en": "English"}
			target_lang = lang_names.get(lang, "English")
			sys_inst = (
				f"You are a Chief Broadcast Meteorologist writing a television and radio weather bulletin in {target_lang}. "
				"Strict rules:\n"
				"1) Use ONLY the exact numbers, dates, units, and directions present in the attached JSON payload. Never invent or extrapolate any figures.\n"
				f"2) Write the ENTIRE bulletin (including the four '## ' section headings) exclusively in natural {target_lang} with no Markdown bold asterisks.\n"
				"3) Whenever multi-model comparison or run-to-run diff data shows divergence or shifts, explain the meteorological cause scientifically (e.g., 500 hPa trough phase/amplitude, 850 hPa thermal advection, or convective moisture).\n"
				"4) Write clean, fluent prose optimized for NVDA screen-reader users and broadcast voice narration."
			)
			user_msg = f"Write the detailed broadcast weather bulletin in {target_lang} strictly grounded in this JSON dataset:\n{grounding_json}"

		ai_text, _inter_id = self._create_interaction(sys_inst, user_msg, store=False)
		return _format_ai_bulletin_outputs(
			ai_raw_text=ai_text,
			location_name=dataset.report.location_name,
			tr=tr,
			lang=lang,
		)

	def ask_question(
		self,
		question: str,
		report: ForecastReport,
		units: UnitPreferences,
		lang_preference: str = "auto",
		synoptic: Optional[SynopticDataset] = None,
		outlook: Optional[WeeklyOutlookResult] = None,
		run_diff: Optional[RunDiffResult] = None,
		air_quality: Optional[AirQualityReport] = None,
		historical_day: Optional[HistoricalDayReport] = None,
		extreme_records: Optional[CityExtremeRecords] = None,
		previous_interaction_id: Optional[str] = None,
		historical_notice: Optional[str] = None,
		earthquake_report: Optional[EarthquakeReport] = None,
	) -> Tuple[str, str]:
		"""Answers a user's natural-language weather question -> `(answer_text, interaction_id)`."""
		clean_q = (question or "").strip()
		if not clean_q:
			raise GeminiAnalystError("Question cannot be empty.")

		_tr, lang = get_translator(lang_preference)
		grounding = build_grounding_context(
			report=report,
			units=units,
			lang_preference=lang,
			synoptic=synoptic,
			outlook=outlook,
			run_diff=run_diff,
			air_quality=air_quality,
			historical_day=historical_day,
			extreme_records=extreme_records,
			historical_notice=historical_notice,
			earthquake_report=earthquake_report,
		)
		grounding_json = json.dumps(grounding, ensure_ascii=False, indent=2)

		is_chronicle_q = detect_historical_chronicle_intent(clean_q)
		if lang == "ar":
			sys_inst = (
				"أنت مستشار أرصاد جوية خبير تجيب عن أسئلة مستخدم قارئ الشاشة NVDA باللغة العربية الفصحى الواضحة والمباشرة. "
				"اعتمد حصريًا على أرقام وتوقعات ملف JSON المرفق دون اختلاق أي بيانات من خارجه، وقدّم إجابة عملية منظمة وسهلة السماع دون نجوم أو رموز Markdown."
			)
			if is_chronicle_q:
				sys_inst += (
					" ولأن سؤال المستخدم يتناول وقائع تاريخية قديمة عبر العصور قد لا تغطيها محطات الرصد الحديثة: "
					"اذكر فقط أبرز الوقائع المناخية أو الزلزالية الموثّقة في كتب التاريخ والحوليات والكتالوجات العلمية للمدينة أو إقليمها، "
					"مع ذكر التاريخ الميلادي والهجري والمصدر التاريخي قدر الإمكان، ويُمنع منعًا باتًا اختلاق درجات حرارة رقمية دقيقة لحقب ما قبل أجهزة القياس، "
					"مع التنويه في بداية إجابتك أن هذه المعلومات مستخلصة من المصادر التاريخية وليس من محطة رصد مباشرة."
				)
			prompt = f"بيانات الرصد والتوقعات الموثقة للمنطقة:\n{grounding_json}\n\nسؤال المستخدم: {clean_q}"
		else:
			lang_names = {"es": "Spanish (Español)", "fr": "French (Français)", "tr": "Turkish (Türkçe)", "en": "English"}
			target_lang = lang_names.get(lang, "English")
			sys_inst = (
				f"You are an expert meteorological advisor answering an NVDA screen-reader user's question in clear, direct {target_lang}. "
				"Rely strictly on the attached verified JSON forecast data without inventing any numbers, and avoid Markdown formatting symbols."
			)
			if is_chronicle_q:
				sys_inst += (
					" Because the user is asking about historical climate or seismic chronicles across the ages beyond modern station records: "
					"report only well-documented historical events for the city or its region with Gregorian (and Hijri where relevant) dates and historical sources/catalogs. "
					"NEVER fabricate exact numeric temperatures for pre-instrumental eras; clearly distinguish qualitative historical accounts from modern measurements, "
					"and note upfront that these accounts come from historical sources rather than direct weather station telemetry."
				)
			prompt = f"Verified atmospheric dataset for active location:\n{grounding_json}\n\nUser question (answer in {target_lang}): {clean_q}"

		return self._create_interaction(
			system_instruction=sys_inst,
			user_prompt=prompt,
			store=True,
			previous_interaction_id=previous_interaction_id,
			use_google_search=is_chronicle_q,
		)

	def generate_historical_chronicles(
		self,
		location_name: str,
		latitude: float,
		longitude: float,
		topic: str = "all",
		era: str = "all_ages",
		lang_preference: str = "auto",
	) -> Tuple[str, str]:
		"""Synthesizes documented historical climate & seismic chronicles across the ages via Gemini + Google Search."""
		tr, lang = get_translator(lang_preference)
		topic_key, topic_ar, topic_en = resolve_chronicle_topic(topic)
		era_key, era_ar, era_en = resolve_chronicle_era(era)

		if lang == "ar":
			sys_inst = (
				"أنت مؤرخ علمي متخصص في تاريخ المناخ والزلازل تكتب تقريرًا موثّقًا لمستخدم قارئ الشاشة NVDA بالعربية الفصحى السلسة. "
				"قواعد صارمة لا يجوز مخالفتها إطلاقًا:\n"
				"1) اذكر فقط أبرز الوقائع المناخية والزلزالية الموثّقة تاريخيًا أو علميًا لهذه المدينة أو إقليمها التاريخي، مرتّبة زمنيًا من الأقدم إلى الأحدث.\n"
				"2) اذكر التاريخ الميلادي (والتاريخ الهجري الموافق إن أمكن) لكل واقعة.\n"
				"3) اذكر المصادر التاريخية أو المراجع العلمية المعروفة لكل واقعة (مثل كتب الحوليات كالمقريزي والسيوطي وابن تغري بردي وابن كثير، أو سجلات المراصد القديمة، أو كتالوجات الزلازل التاريخية المعتمدة).\n"
				"4) يُمنع منعًا باتًا اختلاق أو تخمين أي درجات حرارة رقمية دقيقة لحقب ما قبل اختراع أجهزة القياس الآلي، مع التفريق الصريح بين الوصف النوعي التاريخي (مثل تجمد المياه أو تساقط الثلج أو الجفاف الشديد) والقياسات الآلية الحديثة.\n"
				"5) نظّم التقرير بعناوين واضحة تبدأ بـ '## ' فقط دون رموز Markdown زخرفية أو نجوم."
			)
			user_msg = (
				f"المدينة / الإقليم: {location_name} (إحداثيات تقريبية: {latitude:.3f}, {longitude:.3f}).\n"
				f"نوع البحث: {topic_ar}.\n"
				f"الحقبة الزمنية المطلوبة: {era_ar}.\n"
				"أعدّ تقريرًا تاريخيًا موثّقًا بأبرز الوقائع المناخية والزلزالية الكبرى وفق القواعد الصارمة أعلاه."
			)
		else:
			sys_inst = (
				"You are a scientific historian specializing in historical climatology and historical seismology, writing an accessible report for an NVDA screen-reader user. "
				"Strict non-negotiable rules:\n"
				"1) Report ONLY well-documented major climate and seismic events for this city or its historical region, ordered chronologically from earliest to most recent.\n"
				"2) Include the Gregorian date (and corresponding Hijri date where historically relevant) for each event.\n"
				"3) Cite known historical chronicles, classical annals, observatory logs, or scholarly historical earthquake catalogs for each event.\n"
				"4) STRICTLY FORBIDDEN to fabricate or guess exact numeric temperatures for pre-instrumental eras; explicitly distinguish qualitative historical descriptions from modern instrumental measurements.\n"
				"5) Organize the report with clean '## ' section headings only, without decorative Markdown symbols or asterisks."
			)
			user_msg = (
				f"City / Region: {location_name} (approx. coordinates: {latitude:.3f}, {longitude:.3f}).\n"
				f"Topic focus: {topic_en}.\n"
				f"Time era: {era_en}.\n"
				"Prepare a well-documented chronological report of major historical events strictly following the rules above."
			)

		ai_text, _iid = self._create_interaction(
			system_instruction=sys_inst,
			user_prompt=user_msg,
			store=False,
			use_google_search=True,
		)
		return format_historical_chronicles_outputs(
			ai_raw_text=ai_text,
			location_name=location_name,
			topic=topic_key,
			era=era_key,
			tr=tr,
			lang=lang,
		)

	def enrich_historical_cause(
		self,
		report: HistoricalDayReport,
		units: UnitPreferences,
		lang_preference: str = "auto",
	) -> str:
		"""Produces a concise scientific explanation of a historical day's meteorological cause strictly from diagnostics."""
		if report.cause_analysis is None:
			raise GeminiAnalystError("No cause analysis attached to historical report.")

		tr, lang = get_translator(lang_preference)
		ca = report.cause_analysis
		payload_obj: Dict[str, Any] = {
			"location": report.location_name,
			"date": report.date,
			"latitude": round(report.latitude, 4),
			"longitude": round(report.longitude, 4),
			"condition": describe_wmo_code(report.weather_code, tr),
			"max_temp": format_temp(report.temp_max_c, units, tr),
			"min_temp": format_temp(report.temp_min_c, units, tr),
			"mean_temp": format_temp(report.temp_mean_c, units, tr),
			"precip_sum": format_precip(report.precip_sum_mm, units, tr),
			"anomaly_mean_c": report.anomaly_mean_c,
			"event_category": ca.event_category,
			"mechanism_code": ca.mechanism_code,
			"local_cause_summary": ca.summary(lang),
			"physical_diagnostics": ca.diagnostics.to_dict(),
		}
		data_json = json.dumps(payload_obj, ensure_ascii=False, indent=2)

		if lang == "ar":
			sys_inst = (
				"أنت عالم أرصاد جوية تشرح باختصار ورصانة علمية سبب الظاهرة الجوية التاريخية لقارئ الشاشة NVDA. "
				"التزم التزامًا صارمًا بالأرقام والاتجاهات الواردة في ملف JSON فقط ولا تختلق أي رقم أو تاريخ أو منخفض من خارج البيانات، "
				"واكتب فقرتين متماسكتين بالعربية الفصحى دون علامات Markdown."
			)
			user_msg = f"فسّر علميًا سبب الحالة الجوية التاريخية استنادًا حصريًا إلى المعطيات الفيزيائية التالية:\n{data_json}"
		else:
			sys_inst = (
				"You are a research meteorologist explaining the synoptic and physical cause of a historical weather event concisely for an NVDA user. "
				"Strictly cite only the numbers and bearings provided in the JSON payload; never invent extra measurements, and write two clean paragraphs without Markdown formatting."
			)
			user_msg = f"Explain scientifically why this historical weather event occurred based strictly on these physical diagnostics:\n{data_json}"

		ai_text, _iid = self._create_interaction(sys_inst, user_msg, store=False)
		return ai_text


def _format_ai_bulletin_outputs(
	ai_raw_text: str,
	location_name: str,
	tr: Callable[[str], str],
	lang: str,
) -> Tuple[str, str]:
	"""Converts `## Heading` structured AI prose into `(plain_text, semantic_html)`."""
	sections: List[Tuple[str, List[str]]] = []
	default_heading = "التحليل الجوي الذكي" if lang == "ar" else "Smart Meteorological Bulletin"
	cur_heading = default_heading
	cur_paras: List[str] = []

	for raw_line in ai_raw_text.splitlines():
		line = raw_line.strip()
		if not line:
			continue
		if line.startswith("#"):
			heading_txt = line.lstrip("#").strip()
			if heading_txt:
				if cur_paras:
					sections.append((cur_heading, cur_paras))
					cur_paras = []
				cur_heading = heading_txt
			continue
		cleaned_bullet = line.lstrip("*-• ").strip() if line.startswith(("*", "-", "•")) else line
		if cleaned_bullet:
			cur_paras.append(cleaned_bullet)

	if cur_paras:
		sections.append((cur_heading, cur_paras))
	if not sections:
		sections.append((default_heading, [ai_raw_text.strip()]))

	title = (
		f"النشرة الجوية الإخبارية الذكية (Gemini) - {location_name}"
		if lang == "ar"
		else f"Smart Broadcast Weather Bulletin (Gemini) - {location_name}"
	)
	plain_lines: List[str] = [f"=== {title} ===", ""]
	for heading, paras in sections:
		plain_lines.append(f"--- {heading} ---")
		for p in paras:
			plain_lines.append(p)
		plain_lines.append("")
	plain_out = "\n".join(plain_lines).strip()

	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	body_parts: List[str] = [
		f"<h1>{e(title)}</h1>",
		_build_copy_script_and_button(plain_out, tr),
	]
	for heading, paras in sections:
		body_parts.append(f"<h2>{e(heading)}</h2>")
		for p in paras:
			body_parts.append(f"<p>{e(p)}</p>")

	html_out = (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>{''.join(body_parts)}</body></html>"
	)
	return plain_out, html_out


def generate_smart_bulletin_with_fallback(
	dataset: SynopticDataset,
	units: UnitPreferences,
	lang_preference: str = "auto",
	ai_enabled: bool = False,
	api_key: str = "",
	ai_model: str = DEFAULT_ANALYST_MODEL,
	outlook: Optional[WeeklyOutlookResult] = None,
	run_diff: Optional[RunDiffResult] = None,
	include_run_diff: bool = True,
	urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> Tuple[str, str, bool]:
	"""Returns `(plain_text, html_doc, used_gemini)` with silent instant fallback to local `bulletin_generator`."""
	_tr, lang = get_translator(lang_preference)
	diff_para = (
		format_run_diff_bulletin_paragraph(run_diff, lang=lang)
		if (include_run_diff and run_diff is not None)
		else None
	)

	if ai_enabled and (api_key or "").strip():
		try:
			analyst = GeminiWeatherAnalyst(
				api_key=api_key,
				model=ai_model,
				urlopen_fn=urlopen_fn,
			)
			plain_ai, html_ai = analyst.generate_broadcast_bulletin(
				dataset=dataset,
				units=units,
				lang_preference=lang_preference,
				outlook=outlook,
				run_diff=run_diff if include_run_diff else None,
			)
			return plain_ai, html_ai, True
		except Exception:
			pass

	plain_local = generate_bulletin_text(
		dataset=dataset,
		units=units,
		lang_preference=lang_preference,
		run_diff_paragraph=diff_para,
	)
	html_local = generate_bulletin_html(
		dataset=dataset,
		units=units,
		lang_preference=lang_preference,
		run_diff_paragraph=diff_para,
	)
	return plain_local, html_local, False


def enrich_historical_day_cause_with_fallback(
	report: HistoricalDayReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
	ai_enabled: bool = False,
	api_key: str = "",
	ai_model: str = DEFAULT_ANALYST_MODEL,
	urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> bool:
	"""Optionally enriches `report.ai_cause_narrative` via Gemini when enabled; silently no-ops on error."""
	if (
		not ai_enabled
		or not (api_key or "").strip()
		or report.data_source == "ghcn_daily"
		or report.cause_analysis is None
	):
		return False
	try:
		analyst = GeminiWeatherAnalyst(
			api_key=api_key,
			model=ai_model,
			urlopen_fn=urlopen_fn,
		)
		narrative = analyst.enrich_historical_cause(
			report=report,
			units=units,
			lang_preference=lang_preference,
		)
		if narrative:
			report.ai_cause_narrative = narrative
			return True
	except Exception:
		pass
	return False


CHRONICLE_TOPICS: Tuple[Tuple[str, str, str], ...] = (
	("all", "شامل: طقس وزلازل", "Comprehensive (Weather & Earthquakes)"),
	("heat_drought", "موجات حر وجفاف", "Heatwaves & Droughts"),
	("cold_snow", "موجات برد وثلوج نادرة", "Cold Waves & Rare Snowfall"),
	("floods", "فيضانات وسيول", "Floods & Torrential Rains"),
	("earthquakes", "زلازل تاريخية عنيفة", "Major Historical Earthquakes"),
)

CHRONICLE_ERAS: Tuple[Tuple[str, str, str], ...] = (
	("all_ages", "عبر كل العصور", "Across All Ages"),
	("ancient", "العصور القديمة", "Ancient Era"),
	("medieval", "العصور الوسطى والإسلامية", "Medieval Era"),
	("early_modern", "العصر الحديث المبكر (1500–1800)", "Early Modern Era (1500–1800)"),
	("19th_century", "القرن التاسع عشر (1800–1900)", "19th Century (1800–1900)"),
	("20th_century", "القرن العشرون (1900–2000)", "20th Century (1900–2000)"),
)

_CHRONICLE_KEYWORDS_AR: Tuple[str, ...] = (
	"عبر العصور",
	"عبر التاريخ",
	"كتب التاريخ",
	"الحوليات",
	"العصور الوسطى",
	"العصور القديمة",
	"التاريخ القديم",
	"في التاريخ القديم",
	"الزلازل التاريخية",
	"زلازل تاريخية",
	"زلزال تاريخي",
	"موجات البرد التاريخية",
	"موجات الحر التاريخية",
	"الفيضانات التاريخية",
	"فيضان تاريخي",
	"وقائع تاريخية",
	"الوقائع المناخية",
	"القرن الثامن عشر",
	"القرن السابع عشر",
	"القرن السادس عشر",
	"القرن الخامس عشر",
	"القرن الرابع عشر",
	"القرن التاسع عشر",
	"المقريزي",
	"السيوطي",
)

_CHRONICLE_KEYWORDS_EN: Tuple[str, ...] = (
	"across the ages",
	"through the ages",
	"throughout history",
	"historical chronicles",
	"historical annals",
	"medieval",
	"ancient era",
	"ancient history",
	"historical earthquakes",
	"historic earthquakes",
	"centuries ago",
	"18th century",
	"17th century",
	"16th century",
	"15th century",
	"14th century",
	"19th century",
	"before modern records",
)


def resolve_chronicle_topic(topic: str) -> Tuple[str, str, str]:
	key = (topic or "all").strip().lower()
	for item in CHRONICLE_TOPICS:
		if item[0] == key:
			return item
	return CHRONICLE_TOPICS[0]


def resolve_chronicle_era(era: str) -> Tuple[str, str, str]:
	key = (era or "all_ages").strip().lower()
	for item in CHRONICLE_ERAS:
		if item[0] == key:
			return item
	return CHRONICLE_ERAS[0]


def detect_historical_chronicle_intent(question: str) -> bool:
	"""Returns True when `question` asks about historical chronicles across the ages beyond station data."""
	q = (question or "").strip()
	if not q:
		return False
	low_q = q.lower()
	if any(kw in q for kw in _CHRONICLE_KEYWORDS_AR):
		return True
	if any(kw in low_q for kw in _CHRONICLE_KEYWORDS_EN):
		return True
	return False


def format_historical_chronicles_outputs(
	ai_raw_text: str,
	location_name: str,
	topic: str,
	era: str,
	tr: Callable[[str], str],
	lang: str,
) -> Tuple[str, str]:
	"""Formats AI-synthesized historical chronicles into `(plain_text, semantic_html)` with clear disclaimer."""
	_t_key, topic_ar, topic_en = resolve_chronicle_topic(topic)
	_e_key, era_ar, era_en = resolve_chronicle_era(era)

	sections: List[Tuple[str, List[str]]] = []
	default_heading = "الوقائع التاريخية الموثّقة" if lang == "ar" else "Documented Historical Chronicles"
	cur_heading = default_heading
	cur_paras: List[str] = []

	for raw_line in (ai_raw_text or "").splitlines():
		line = raw_line.strip()
		if not line:
			continue
		if line.startswith("#"):
			heading_txt = line.lstrip("#").strip()
			if heading_txt:
				if cur_paras:
					sections.append((cur_heading, cur_paras))
					cur_paras = []
				cur_heading = heading_txt
			continue
		cleaned_bullet = line.lstrip("*-• ").strip() if line.startswith(("*", "-", "•")) else line
		if cleaned_bullet:
			cur_paras.append(cleaned_bullet)

	if cur_paras:
		sections.append((cur_heading, cur_paras))
	if not sections:
		sections.append((default_heading, [(ai_raw_text or "").strip()]))

	if lang == "ar":
		title = f"الوقائع المناخية والزلزالية عبر العصور: {location_name}"
		meta_line = f"نوع البحث: {topic_ar} | الحقبة: {era_ar}"
		disclaimer = (
			"تنويه مهم: هذا التقرير مستخلص بالذكاء الاصطناعي (Gemini) من المصادر والكتب والكتالوجات التاريخية، "
			"وليس قراءات مباشرة من محطات رصد جوي آلية."
		)
	else:
		title = f"Historical Climate & Seismic Chronicles Across the Ages: {location_name}"
		meta_line = f"Topic: {topic_en} | Era: {era_en}"
		disclaimer = (
			"Important notice: This report is synthesized by AI (Gemini) from historical chronicles, annals, "
			"and scholarly catalogs, and does NOT represent direct instrumental weather station telemetry."
		)

	plain_lines: List[str] = [f"=== {title} ===", meta_line, disclaimer, ""]
	for heading, paras in sections:
		plain_lines.append(f"--- {heading} ---")
		for p in paras:
			plain_lines.append(p)
		plain_lines.append("")
	plain_out = "\n".join(plain_lines).strip()

	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	body_parts: List[str] = [
		f"<h1>{e(title)}</h1>",
		f"<p role=\"note\"><strong>{e(disclaimer)}</strong></p>",
		f"<p>{e(meta_line)}</p>",
		_build_copy_script_and_button(plain_out, tr),
	]
	for heading, paras in sections:
		body_parts.append(f"<h2>{e(heading)}</h2>")
		for p in paras:
			body_parts.append(f"<p>{e(p)}</p>")

	html_out = (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>{''.join(body_parts)}</body></html>"
	)
	return plain_out, html_out


def generate_historical_chronicles_report(
	location_name: str,
	latitude: float,
	longitude: float,
	api_key: str,
	topic: str = "all",
	era: str = "all_ages",
	lang_preference: str = "auto",
	ai_model: str = DEFAULT_ANALYST_MODEL,
	urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> Tuple[str, str]:
	"""High-level entry point for Historical Chronicles; raises `GeminiAnalystError` if API key is missing."""
	clean_key = (api_key or "").strip()
	if not clean_key:
		raise GeminiAnalystError("Gemini API key is required for Historical Chronicles across the ages.")
	analyst = GeminiWeatherAnalyst(
		api_key=clean_key,
		model=ai_model,
		timeout=30.0,
		urlopen_fn=urlopen_fn,
	)
	return analyst.generate_historical_chronicles(
		location_name=location_name,
		latitude=latitude,
		longitude=longitude,
		topic=topic,
		era=era,
		lang_preference=lang_preference,
	)


def _format_regional_facts_for_prompt(
	analysis: Any,
	units: UnitPreferences,
	lang: str,
) -> str:
	"""Serializes verified `RegionalSynopticAnalysis` facts for anti-hallucination prompting."""
	from datetime import datetime
	from .astronomy import format_hijri_date, gregorian_to_hijri

	tr, _resolved = get_translator(lang)
	region_name = analysis.preset.name_ar if lang == "ar" else analysis.preset.name_en
	model_id = getattr(analysis, "model_id", "best_match")
	model_lbl = get_model_label(model_id, tr)
	dt = datetime.now()
	g_date = dt.strftime("%Y-%m-%d")
	hijri = format_hijri_date(gregorian_to_hijri(dt.date()), lang=lang, include_note=False)
	lines: List[str] = [
		f"Region/Country: {region_name} (kind={analysis.preset.kind}, period={analysis.period})",
		f"Date: {g_date} | Hijri: {hijri}",
		f"Weather Model: {model_lbl} ({model_id})",
	]
	if analysis.lowest_pressure_city is not None:
		lp = analysis.lowest_pressure_city
		cname = lp.city.name_ar if lang == "ar" else lp.city.name_en
		lines.append(
			f"Lowest MSL Pressure: {cname} ({format_pressure(lp.pressure_msl_hpa, units, tr)})"
		)
	if analysis.highest_pressure_city is not None:
		hp = analysis.highest_pressure_city
		cname = hp.city.name_ar if lang == "ar" else hp.city.name_en
		lines.append(
			f"Highest MSL Pressure: {cname} ({format_pressure(hp.pressure_msl_hpa, units, tr)})"
		)
	if analysis.hottest_city is not None:
		hc = analysis.hottest_city
		cname = hc.city.name_ar if lang == "ar" else hc.city.name_en
		hv = hc.tomorrow_max_c if analysis.period == "tomorrow" else (hc.today_max_c or hc.temp_c)
		lines.append(f"Hottest City: {cname} ({format_temp(hv, units, tr)})")
	if analysis.coolest_city is not None:
		cc = analysis.coolest_city
		cname = cc.city.name_ar if lang == "ar" else cc.city.name_en
		cv = cc.tomorrow_max_c if analysis.period == "tomorrow" else (cc.today_max_c or cc.temp_c)
		lines.append(f"Coolest City: {cname} ({format_temp(cv, units, tr)})")
	if getattr(analysis, "north_south_delta_c", None) is not None:
		lines.append(f"South-North Thermal Contrast: {analysis.north_south_delta_c:+.1f} C")

	lines.append(
		"Warnings: "
		f"thunder={analysis.thunder_warning_cities}, "
		f"rain={analysis.rain_warning_cities}, "
		f"wind={analysis.wind_warning_cities}, "
		f"dust={analysis.dust_warning_cities}, "
		f"fog={analysis.fog_warning_cities}, "
		f"extreme_temp={getattr(analysis, 'heat_cold_warning_cities', [])}"
	)
	lines.append("Cities by Subregion (VERIFIED DATA ONLY):")
	for sub_name, sub_cities in analysis.by_subregion.items():
		lines.append(f"[{sub_name}]")
		for c in sub_cities:
			cname = c.city.name_ar if lang == "ar" else c.city.name_en
			cond_today = describe_wmo_code(c.today_wmo if c.today_wmo is not None else c.weather_code, tr)
			cond_tmrw = describe_wmo_code(c.tomorrow_wmo, tr) if c.tomorrow_wmo is not None else "N/A"
			wind_dir = degrees_to_compass(c.wind_dir_deg, tr) if c.wind_dir_deg is not None else "N/A"
			lines.append(
				f"  - {cname}: now={format_temp(c.temp_c, units, tr)}, "
				f"today={format_temp(c.today_max_c, units, tr)}/{format_temp(c.today_min_c, units, tr)} ({cond_today}, rain={format_precip(c.today_precip_mm, units, tr)}), "
				f"tomorrow={format_temp(c.tomorrow_max_c, units, tr)}/{format_temp(c.tomorrow_min_c, units, tr)} ({cond_tmrw}, rain={format_precip(c.tomorrow_precip_mm, units, tr)}), "
				f"pressure={format_pressure(c.pressure_msl_hpa, units, tr)}, "
				f"wind={format_wind_speed(c.wind_speed_kmh, units, tr)} {wind_dir} (gust {format_wind_speed(c.wind_gusts_kmh, units, tr)}), "
				f"humidity={format_pct(c.humidity_pct, tr)}, "
				f"dust={round(c.dust_ugm3, 1) if c.dust_ugm3 is not None else 'N/A'} ug/m3"
			)
	return "\n".join(lines)


def generate_regional_broadcast_via_gemini(
	analysis: Any,
	units: UnitPreferences,
	api_key: str,
	model: str = DEFAULT_ANALYST_MODEL,
	lang_preference: str = "auto",
	urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> str:
	"""Generates a journalistic TV/radio national or regional broadcast bulletin strictly from verified data."""
	clean_key = (api_key or "").strip()
	if not clean_key:
		raise GeminiAnalystError("Gemini API key is required.")
	_tr, lang = get_translator(lang_preference)
	facts_block = _format_regional_facts_for_prompt(analysis, units, lang)

	if lang == "ar":
		system_instruction = (
			"أنت كبير خبراء الأرصاد ومقدم النشرة الجوية الرئيسية في قناة إخبارية عربية مرموقة. "
			"اكتب نشرة جوية وطنية أو إقليمية متماسكة ومشوقة ومناسبة للقراءة الإذاعية وقارئ الشاشة NVDA. "
			"قواعد صارمة لا يجوز مخالفتها:\n"
			"1. التزم حصريًا بالأرقام والمدن والحالات الواردة في البيانات الموثّقة أدناه، ولا تخترع أي رقم أو مدينة أو تحذير غير موجود.\n"
			"2. قسّم النشرة إلى فقرات واضحة وسلسة بدون رموز Markdown (لا نجمات ** ولا عناوين # ولا شرطات قوائم): "
			"الافتتاحية والوضع العام والأنظمة الضغطية، ثم التوزيع الجغرافي حسب الأقاليم والمدن مع دمج الأرقام بسلاسة، "
			"ثم التحذيرات الجوية والملاحة والغبار إن وجدت، ثم التوقعات للغد وخاتمة إذاعية لطيفة.\n"
			"3. اكتب بأسلوب عربي فصيح واضح وسهل النطق صوتيًا."
		)
		user_prompt = (
			"صُغ النشرة الجوية الإخبارية الشاملة اعتمادًا فقط على البيانات الموثّقة التالية:\n\n"
			f"{facts_block}"
		)
	else:
		lang_names = {"es": "Spanish (Español)", "fr": "French (Français)", "tr": "Turkish (Türkçe)", "en": "English"}
		target_lang_name = lang_names.get(lang, "English")
		system_instruction = (
			f"You are the Chief Meteorologist anchoring the main national/regional TV weather broadcast in {target_lang_name}. "
			f"Write the ENTIRE broadcast exclusively in natural, idiomatic {target_lang_name} suitable for radio and NVDA screen reader. "
			"Strict anti-hallucination rules:\n"
			"1. Use ONLY the verified cities, temperatures, pressures, winds, dust, and warnings provided below. Never invent any number or hazard.\n"
			"2. Organize into smooth spoken paragraphs with NO Markdown symbols (no **, #, or bullet asterisks): "
			"opening headline & pressure/synoptic overview, subregion-by-subregion city roundup, active weather warnings, tomorrow outlook, and a warm sign-off.\n"
			"3. Keep phrasing natural, clear, and authoritative for spoken narration."
		)
		user_prompt = (
			f"Compose the national/regional broadcast weather bulletin in {target_lang_name} using ONLY these verified observations and model outputs:\n\n"
			f"{facts_block}"
		)

	primary_model = normalize_gemini_text_model(model)
	models_to_try: List[str] = [primary_model]
	if primary_model != "gemini-3.5-flash-lite":
		models_to_try.append("gemini-3.5-flash-lite")

	last_exc: Optional[Exception] = None
	for candidate_model in models_to_try:
		analyst = GeminiWeatherAnalyst(
			api_key=clean_key,
			model=candidate_model,
			timeout=60.0 if candidate_model == primary_model else 35.0,
			urlopen_fn=urlopen_fn,
		)
		try:
			text, _interaction_id = analyst._create_interaction(
				system_instruction=system_instruction,
				user_prompt=user_prompt,
				store=False,
			)
			cleaned = _strip_markdown_noise(text)
			if cleaned:
				return cleaned
		except Exception as exc:
			last_exc = exc
			err_s = str(exc).lower()
			is_transient = any(tok in err_s for tok in ("503", "429", "500", "timed out", "timeout", "unavailable", "high demand"))
			if not is_transient or candidate_model == models_to_try[-1]:
				raise
	if last_exc is not None:
		raise last_exc
	raise GeminiAnalystError("Gemini returned an empty regional broadcast.")
