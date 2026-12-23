# -*- coding: utf-8 -*-
"""Open-Meteo Geocoding and Global NWP Forecast API client using Python standard library only."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date as dt_date, datetime, timedelta, timezone as dt_timezone
import json
import re
import socket
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import urllib.error
import urllib.parse
import urllib.request

from .addon_meta import ADDON_VERSION
from .weather_data import (
	AirQualityHourPoint,
	AirQualityReport,
	CurrentWeather,
	DailyForecastPoint,
	ForecastReport,
	HourlyForecastPoint,
	MarineDailyPoint,
	MarineHourPoint,
	MarineReport,
	SpatialPressureGrid,
	SynopticDataset,
	WEATHER_MODEL_MAP,
)

GEOCODING_API_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_API_URL = "https://api.open-meteo.com/v1/forecast"
AIR_QUALITY_API_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
MARINE_API_URL = "https://marine-api.open-meteo.com/v1/marine"
DEFAULT_TIMEOUT_SECONDS = 15
CACHE_TTL_SECONDS = 600  # 10 minutes
SPATIAL_OFFSET_DEGREES = 4.0
USER_AGENT = f"NVDA-GlobalWeatherModels-Addon/{ADDON_VERSION} (+https://open-meteo.com/)"

AIR_QUALITY_CORE_VARIABLES = (
	"european_aqi,"
	"us_aqi,"
	"pm10,"
	"pm2_5,"
	"dust,"
	"uv_index,"
	"aerosol_optical_depth"
)

AIR_QUALITY_POLLEN_VARIABLES = (
	"grass_pollen,"
	"olive_pollen,"
	"birch_pollen"
)

MARINE_HOURLY_VARIABLES = (
	"wave_height,"
	"wave_direction,"
	"wave_period,"
	"wind_wave_height,"
	"swell_wave_height,"
	"sea_surface_temperature,"
	"sea_level_height_msl"
)

MARINE_WAVE_ONLY_VARIABLES = (
	"wave_height,"
	"wave_direction,"
	"wave_period,"
	"wind_wave_height,"
	"swell_wave_height,"
	"sea_surface_temperature"
)

MARINE_DAILY_VARIABLES = (
	"wave_height_max,"
	"wave_direction_dominant,"
	"wave_period_max,"
	"wind_wave_height_max,"
	"swell_wave_height_max"
)

CURRENT_VARIABLES = (
	"temperature_2m,"
	"relative_humidity_2m,"
	"apparent_temperature,"
	"is_day,"
	"precipitation,"
	"rain,"
	"snowfall,"
	"weather_code,"
	"cloud_cover,"
	"pressure_msl,"
	"wind_speed_10m,"
	"wind_direction_10m,"
	"wind_gusts_10m,"
	"dew_point_2m,"
	"visibility,"
	"uv_index"
)

HOURLY_VARIABLES = (
	"temperature_2m,"
	"relative_humidity_2m,"
	"dew_point_2m,"
	"apparent_temperature,"
	"precipitation_probability,"
	"precipitation,"
	"rain,"
	"snowfall,"
	"weather_code,"
	"pressure_msl,"
	"cloud_cover,"
	"visibility,"
	"wind_speed_10m,"
	"wind_direction_10m,"
	"wind_gusts_10m,"
	"uv_index,"
	"is_day"
)

UPPER_AIR_HOURLY_VARIABLES = (
	"geopotential_height_500hPa,"
	"temperature_850hPa,"
	"cape"
)

DAILY_VARIABLES = (
	"weather_code,"
	"temperature_2m_max,"
	"temperature_2m_min,"
	"apparent_temperature_max,"
	"apparent_temperature_min,"
	"sunrise,"
	"sunset,"
	"uv_index_max,"
	"precipitation_sum,"
	"precipitation_probability_max,"
	"wind_speed_10m_max,"
	"wind_gusts_10m_max,"
	"wind_direction_10m_dominant"
)


class WeatherApiError(Exception):
	"""Raised when Open-Meteo network, HTTP, timeout, or payload errors occur."""

	def __init__(self, message: str, kind: str = "network", status_code: Optional[int] = None) -> None:
		super().__init__(message)
		self.kind = kind  # "network" | "timeout" | "http" | "parse" | "api"
		self.status_code = status_code


@dataclass
class GeocodingResult:
	"""Represents a single place returned by Open-Meteo Geocoding API."""

	id: str
	name: str
	latitude: float
	longitude: float
	country: str = ""
	country_code: str = ""
	admin1: str = ""
	elevation: Optional[float] = None
	timezone: str = "auto"

	def display_label(self) -> str:
		parts = [self.name]
		if self.admin1 and self.admin1 != self.name:
			parts.append(self.admin1)
		if self.country:
			parts.append(self.country)
		place = ", ".join(p for p in parts if p)
		return f"{place} ({self.latitude:.4f}, {self.longitude:.4f})"


def _parse_allowed_archive_end_date(error_text: str) -> Optional[dt_date]:
	"""Extracts the upper `end_date` bound from an Open-Meteo 'out of allowed range' message."""
	m = re.search(r"to\s+(\d{4}-\d{2}-\d{2})", str(error_text or ""))
	if not m:
		return None
	try:
		cand = dt_date.fromisoformat(m.group(1))
		if cand >= dt_date(1940, 1, 2):
			return cand
	except ValueError:
		pass
	return None


def _merge_daily_archive_payloads(payloads: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
	"""Merges multiple chronological Open-Meteo `daily` archive JSON chunks into one payload."""
	valid = [p for p in payloads if isinstance(p, dict) and isinstance(p.get("daily"), dict)]
	if not valid:
		return {"daily": {"time": []}}

	merged_daily: Dict[str, List[Any]] = {"time": []}
	var_names: List[str] = []
	for p in valid:
		for k in p["daily"].keys():
			if k != "time" and k not in var_names:
				var_names.append(k)
	for vn in var_names:
		merged_daily[vn] = []

	seen_dates: set[str] = set()
	for p in valid:
		d_obj = p["daily"]
		times = d_obj.get("time") if isinstance(d_obj.get("time"), list) else []
		for idx, raw_dt in enumerate(times):
			dt_s = str(raw_dt)
			if dt_s in seen_dates:
				continue
			seen_dates.add(dt_s)
			merged_daily["time"].append(dt_s)
			for vn in var_names:
				arr = d_obj.get(vn)
				merged_daily[vn].append(arr[idx] if isinstance(arr, list) and idx < len(arr) else None)

	out = dict(valid[0])
	out["daily"] = merged_daily
	return out


class TTLCache:
	"""Thread-safe in-memory TTL cache for weather reports."""

	def __init__(self, ttl_seconds: float = CACHE_TTL_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
		self._ttl = float(ttl_seconds)
		self._clock = clock
		self._lock = threading.Lock()
		self._store: Dict[Tuple[float, float, str], Tuple[float, ForecastReport]] = {}

	@staticmethod
	def make_key(latitude: float, longitude: float, model_id: str) -> Tuple[float, float, str]:
		return (round(float(latitude), 4), round(float(longitude), 4), str(model_id))

	def get(self, latitude: float, longitude: float, model_id: str) -> Optional[ForecastReport]:
		key = self.make_key(latitude, longitude, model_id)
		now = self._clock()
		with self._lock:
			entry = self._store.get(key)
			if entry is None:
				return None
			expires_at, report = entry
			if now >= expires_at:
				del self._store[key]
				return None
			return report

	def set(self, latitude: float, longitude: float, model_id: str, report: ForecastReport) -> None:
		key = self.make_key(latitude, longitude, model_id)
		with self._lock:
			self._store[key] = (self._clock() + self._ttl, report)

	def invalidate(self, latitude: float, longitude: float, model_id: Optional[str] = None) -> None:
		lat_r = round(float(latitude), 4)
		lon_r = round(float(longitude), 4)
		with self._lock:
			if model_id is not None:
				self._store.pop((lat_r, lon_r, model_id), None)
			else:
				keys = [k for k in self._store if k[0] == lat_r and k[1] == lon_r]
				for k in keys:
					del self._store[k]

	def clear(self) -> None:
		with self._lock:
			self._store.clear()


def _to_float(value: Any) -> Optional[float]:
	if value is None:
		return None
	try:
		return float(value)
	except (TypeError, ValueError):
		return None


def _to_int(value: Any) -> Optional[int]:
	if value is None:
		return None
	try:
		return int(round(float(value)))
	except (TypeError, ValueError):
		return None


def _to_is_day(value: Any) -> Optional[bool]:
	if value is None:
		return None
	if isinstance(value, bool):
		return value
	try:
		return int(round(float(value))) != 0
	except (TypeError, ValueError):
		return None


def _infer_is_day_from_clock(cur_time: str, sunrise: str = "", sunset: str = "") -> bool:
	"""Fallback day/night inference when an NWP payload omits `is_day`."""
	cur_hm = cur_time.split("T", 1)[1][:5] if "T" in cur_time else ""
	sr_hm = sunrise.split("T", 1)[1][:5] if "T" in sunrise else ""
	ss_hm = sunset.split("T", 1)[1][:5] if "T" in sunset else ""
	if len(cur_hm) == 5 and len(sr_hm) == 5 and len(ss_hm) == 5:
		return sr_hm <= cur_hm < ss_hm
	if len(cur_hm) >= 2 and cur_hm[:2].isdigit():
		hour = int(cur_hm[:2])
		return 6 <= hour < 18
	return True


def _extract_field(section: Dict[str, Any], field_name: str, model_id: str) -> Any:
	"""Extracts a field from an Open-Meteo response block, supporting both plain and model-suffixed keys."""
	if field_name in section and section[field_name] is not None:
		return section[field_name]
	suffixed = f"{field_name}_{model_id}"
	if suffixed in section:
		return section[suffixed]
	if field_name in section:
		return section[field_name]
	return None


def _list_at(seq: Any, idx: int) -> Any:
	if isinstance(seq, list) and 0 <= idx < len(seq):
		return seq[idx]
	return None


def parse_forecast_payload(
	payload: Dict[str, Any],
	location_name: str,
	latitude: float,
	longitude: float,
	model_id: str,
) -> ForecastReport:
	"""Parses Open-Meteo /v1/forecast JSON dictionary into a normalized ForecastReport."""
	if not isinstance(payload, dict):
		raise WeatherApiError("Invalid forecast payload format.", kind="parse")
	if payload.get("error"):
		reason = str(payload.get("reason") or "Unknown API error")
		raise WeatherApiError(reason, kind="api")

	cur_raw = payload.get("current") or {}
	hourly_raw = payload.get("hourly") or {}
	daily_raw = payload.get("daily") or {}

	hourly_times = hourly_raw.get("time") if isinstance(hourly_raw.get("time"), list) else []
	hourly_points: List[HourlyForecastPoint] = []
	for i, t_str in enumerate(hourly_times):
		hourly_points.append(
			HourlyForecastPoint(
				time=str(t_str),
				temperature_c=_to_float(_list_at(_extract_field(hourly_raw, "temperature_2m", model_id), i)),
				apparent_temperature_c=_to_float(
					_list_at(_extract_field(hourly_raw, "apparent_temperature", model_id), i)
				),
				humidity_pct=_to_float(
					_list_at(_extract_field(hourly_raw, "relative_humidity_2m", model_id), i)
				),
				dew_point_c=_to_float(_list_at(_extract_field(hourly_raw, "dew_point_2m", model_id), i)),
				precip_prob_pct=_to_float(
					_list_at(_extract_field(hourly_raw, "precipitation_probability", model_id), i)
				),
				precipitation_mm=_to_float(
					_list_at(_extract_field(hourly_raw, "precipitation", model_id), i)
				),
				weather_code=_to_int(_list_at(_extract_field(hourly_raw, "weather_code", model_id), i)),
				pressure_msl_hpa=_to_float(
					_list_at(_extract_field(hourly_raw, "pressure_msl", model_id), i)
				),
				cloud_cover_pct=_to_float(_list_at(_extract_field(hourly_raw, "cloud_cover", model_id), i)),
				visibility_m=_to_float(_list_at(_extract_field(hourly_raw, "visibility", model_id), i)),
				wind_speed_kmh=_to_float(
					_list_at(_extract_field(hourly_raw, "wind_speed_10m", model_id), i)
				),
				wind_gusts_kmh=_to_float(
					_list_at(_extract_field(hourly_raw, "wind_gusts_10m", model_id), i)
				),
				wind_direction_deg=_to_float(
					_list_at(_extract_field(hourly_raw, "wind_direction_10m", model_id), i)
				),
				uv_index=_to_float(_list_at(_extract_field(hourly_raw, "uv_index", model_id), i)),
				is_day=_to_is_day(_list_at(_extract_field(hourly_raw, "is_day", model_id), i)),
				geopotential_height_500hpa=_to_float(
					_list_at(_extract_field(hourly_raw, "geopotential_height_500hPa", model_id), i)
				),
				temperature_850hpa=_to_float(
					_list_at(_extract_field(hourly_raw, "temperature_850hPa", model_id), i)
				),
				cape_jkg=_to_float(_list_at(_extract_field(hourly_raw, "cape", model_id), i)),
			)
		)

	cur_time = str(cur_raw.get("time") or "")
	fallback_hour: Optional[HourlyForecastPoint] = None
	if hourly_points:
		hour_prefix = cur_time[:13] if len(cur_time) >= 13 else ""
		for hp in hourly_points:
			if hour_prefix and hp.time.startswith(hour_prefix):
				fallback_hour = hp
				break
		if fallback_hour is None:
			fallback_hour = hourly_points[0]

	def _cur_or_hourly(cur_key: str, hourly_attr: str, caster: Callable[[Any], Any] = _to_float) -> Any:
		val = caster(_extract_field(cur_raw, cur_key, model_id))
		if val is None and fallback_hour is not None:
			return getattr(fallback_hour, hourly_attr, None)
		return val

	current = CurrentWeather(
		time=cur_time or (fallback_hour.time if fallback_hour else ""),
		temperature_c=_cur_or_hourly("temperature_2m", "temperature_c"),
		apparent_temperature_c=_cur_or_hourly("apparent_temperature", "apparent_temperature_c"),
		humidity_pct=_cur_or_hourly("relative_humidity_2m", "humidity_pct"),
		dew_point_c=_cur_or_hourly("dew_point_2m", "dew_point_c"),
		pressure_msl_hpa=_cur_or_hourly("pressure_msl", "pressure_msl_hpa"),
		wind_speed_kmh=_cur_or_hourly("wind_speed_10m", "wind_speed_kmh"),
		wind_gusts_kmh=_cur_or_hourly("wind_gusts_10m", "wind_gusts_kmh"),
		wind_direction_deg=_cur_or_hourly("wind_direction_10m", "wind_direction_deg"),
		cloud_cover_pct=_cur_or_hourly("cloud_cover", "cloud_cover_pct"),
		precipitation_mm=_cur_or_hourly("precipitation", "precipitation_mm"),
		rain_mm=_to_float(_extract_field(cur_raw, "rain", model_id)),
		snowfall_cm=_to_float(_extract_field(cur_raw, "snowfall", model_id)),
		visibility_m=_cur_or_hourly("visibility", "visibility_m"),
		uv_index=_cur_or_hourly("uv_index", "uv_index"),
		weather_code=_cur_or_hourly("weather_code", "weather_code", _to_int),
		is_day=_cur_or_hourly("is_day", "is_day", _to_is_day),
	)

	daily_dates = daily_raw.get("time") if isinstance(daily_raw.get("time"), list) else []
	daily_points: List[DailyForecastPoint] = []
	for i, d_str in enumerate(daily_dates):
		sunrise_val = _list_at(_extract_field(daily_raw, "sunrise", model_id), i)
		sunset_val = _list_at(_extract_field(daily_raw, "sunset", model_id), i)
		daily_points.append(
			DailyForecastPoint(
				date=str(d_str),
				weather_code=_to_int(_list_at(_extract_field(daily_raw, "weather_code", model_id), i)),
				temp_max_c=_to_float(
					_list_at(_extract_field(daily_raw, "temperature_2m_max", model_id), i)
				),
				temp_min_c=_to_float(
					_list_at(_extract_field(daily_raw, "temperature_2m_min", model_id), i)
				),
				apparent_max_c=_to_float(
					_list_at(_extract_field(daily_raw, "apparent_temperature_max", model_id), i)
				),
				apparent_min_c=_to_float(
					_list_at(_extract_field(daily_raw, "apparent_temperature_min", model_id), i)
				),
				precip_sum_mm=_to_float(
					_list_at(_extract_field(daily_raw, "precipitation_sum", model_id), i)
				),
				precip_prob_max_pct=_to_float(
					_list_at(_extract_field(daily_raw, "precipitation_probability_max", model_id), i)
				),
				wind_max_kmh=_to_float(
					_list_at(_extract_field(daily_raw, "wind_speed_10m_max", model_id), i)
				),
				wind_gusts_max_kmh=_to_float(
					_list_at(_extract_field(daily_raw, "wind_gusts_10m_max", model_id), i)
				),
				wind_dir_dominant_deg=_to_float(
					_list_at(_extract_field(daily_raw, "wind_direction_10m_dominant", model_id), i)
				),
				sunrise=str(sunrise_val or ""),
				sunset=str(sunset_val or ""),
				uv_index_max=_to_float(_list_at(_extract_field(daily_raw, "uv_index_max", model_id), i)),
			)
		)

	if current.is_day is None:
		sr0 = daily_points[0].sunrise if daily_points else ""
		ss0 = daily_points[0].sunset if daily_points else ""
		current.is_day = _infer_is_day_from_clock(current.time, sr0, ss0)

	now_iso = datetime.now(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
	return ForecastReport(
		location_name=location_name,
		latitude=float(payload.get("latitude", latitude)),
		longitude=float(payload.get("longitude", longitude)),
		model_id=model_id,
		timezone=str(payload.get("timezone") or "UTC"),
		elevation_m=_to_float(payload.get("elevation")),
		fetched_at=now_iso,
		current=current,
		hourly=hourly_points,
		daily=daily_points,
		utc_offset_seconds=_to_int(payload.get("utc_offset_seconds")),
	)


class OpenMeteoClient:
	"""Zero-dependency HTTP JSON client for Open-Meteo Geocoding and Forecast endpoints."""

	def __init__(
		self,
		timeout: int = DEFAULT_TIMEOUT_SECONDS,
		cache: Optional[TTLCache] = None,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
		ghcn_client: Optional[Any] = None,
	) -> None:
		self.timeout = int(timeout)
		self.cache = cache if cache is not None else TTLCache()
		self.synoptic_cache = TTLCache(ttl_seconds=CACHE_TTL_SECONDS)
		self.air_quality_cache = TTLCache(ttl_seconds=CACHE_TTL_SECONDS)
		self.marine_cache = TTLCache(ttl_seconds=CACHE_TTL_SECONDS)
		self.ensemble_cache = TTLCache(ttl_seconds=CACHE_TTL_SECONDS)
		self.historical_day_cache = TTLCache(ttl_seconds=3600)
		self.radar_cache = TTLCache(ttl_seconds=300)
		self._urlopen = urlopen_fn
		self.ghcn_client = ghcn_client

	def _get_json_raw(
		self,
		base_url: str,
		params: Dict[str, Any],
		timeout_override: Optional[float] = None,
	) -> Any:
		query_string = urllib.parse.urlencode(params, safe=",")
		url = f"{base_url}?{query_string}"
		req = urllib.request.Request(
			url,
			headers={
				"User-Agent": USER_AGENT,
				"Accept": "application/json",
			},
			method="GET",
		)
		eff_timeout = float(timeout_override) if timeout_override is not None else self.timeout
		try:
			with self._urlopen(req, timeout=eff_timeout) as resp:
				raw_bytes = resp.read()
		except urllib.error.HTTPError as exc:
			detail = ""
			try:
				body = exc.read().decode("utf-8", errors="replace")
				parsed_err = json.loads(body)
				if isinstance(parsed_err, dict) and parsed_err.get("reason"):
					detail = f": {parsed_err['reason']}"
			except Exception:
				detail = ""
			finally:
				try:
					exc.close()
				except Exception:
					pass
			raise WeatherApiError(
				f"HTTP {exc.code}{detail}",
				kind="http",
				status_code=exc.code,
			) from exc
		except (socket.timeout, TimeoutError) as exc:
			raise WeatherApiError("Connection timed out while contacting Open-Meteo.", kind="timeout") from exc
		except urllib.error.URLError as exc:
			if isinstance(getattr(exc, "reason", None), (socket.timeout, TimeoutError)):
				raise WeatherApiError("Connection timed out while contacting Open-Meteo.", kind="timeout") from exc
			raise WeatherApiError(f"Network error: {exc.reason}", kind="network") from exc
		except OSError as exc:
			raise WeatherApiError(f"Network error: {exc}", kind="network") from exc

		try:
			decoded = raw_bytes.decode("utf-8")
			data = json.loads(decoded)
		except Exception as exc:
			raise WeatherApiError("Failed to parse JSON response from Open-Meteo.", kind="parse") from exc

		if isinstance(data, dict) and data.get("error"):
			raise WeatherApiError(str(data.get("reason") or "Open-Meteo API error"), kind="api")
		return data

	def _get_json(
		self,
		base_url: str,
		params: Dict[str, Any],
		timeout_override: Optional[float] = None,
	) -> Dict[str, Any]:
		data = self._get_json_raw(base_url, params, timeout_override=timeout_override)
		if not isinstance(data, dict):
			raise WeatherApiError("Unexpected JSON payload root type.", kind="parse")
		return data

	def search_locations(
		self,
		query: str,
		language: str = "ar",
		count: int = 10,
	) -> List[GeocodingResult]:
		"""Searches global cities and regions by name in any language via Open-Meteo Geocoding API."""
		clean_q = (query or "").strip()
		if not clean_q:
			return []
		params = {
			"name": clean_q,
			"count": max(1, min(int(count), 50)),
			"language": (language or "en").strip()[:2].lower(),
			"format": "json",
		}
		data = self._get_json(GEOCODING_API_URL, params)
		raw_results = data.get("results")
		if not isinstance(raw_results, list):
			return []

		results: List[GeocodingResult] = []
		for item in raw_results:
			if not isinstance(item, dict):
				continue
			lat = _to_float(item.get("latitude"))
			lon = _to_float(item.get("longitude"))
			if lat is None or lon is None:
				continue
			results.append(
				GeocodingResult(
					id=str(item.get("id") or f"{lat:.4f},{lon:.4f}"),
					name=str(item.get("name") or clean_q),
					latitude=lat,
					longitude=lon,
					country=str(item.get("country") or ""),
					country_code=str(item.get("country_code") or ""),
					admin1=str(item.get("admin1") or ""),
					elevation=_to_float(item.get("elevation")),
					timezone=str(item.get("timezone") or "auto"),
				)
			)
		return results

	def fetch_forecast(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		model_id: str = "best_match",
		timezone: str = "auto",
		forecast_days: int = 7,
		force_refresh: bool = False,
	) -> ForecastReport:
		"""Fetches current, hourly, and 7-day forecast for a single global NWP model (cached for 10 min)."""
		if model_id not in WEATHER_MODEL_MAP:
			raise ValueError(f"Unsupported global weather model: {model_id}")

		if not force_refresh:
			cached = self.cache.get(latitude, longitude, model_id)
			if cached is not None:
				if cached.location_name != location_name:
					cached.location_name = location_name
				return cached

		params: Dict[str, Any] = {
			"latitude": round(float(latitude), 5),
			"longitude": round(float(longitude), 5),
			"current": CURRENT_VARIABLES,
			"hourly": HOURLY_VARIABLES,
			"daily": DAILY_VARIABLES,
			"temperature_unit": "celsius",
			"wind_speed_unit": "kmh",
			"precipitation_unit": "mm",
			"timezone": timezone or "auto",
			"forecast_days": max(1, min(int(forecast_days), 16)),
		}
		if model_id != "best_match":
			params["models"] = model_id

		payload = self._get_json(FORECAST_API_URL, params)
		report = parse_forecast_payload(
			payload=payload,
			location_name=location_name,
			latitude=latitude,
			longitude=longitude,
			model_id=model_id,
		)
		self.cache.set(latitude, longitude, model_id, report)
		return report

	def fetch_multiple_models(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		model_ids: Sequence[str],
		timezone: str = "auto",
		force_refresh: bool = False,
	) -> Tuple[List[ForecastReport], Dict[str, WeatherApiError]]:
		"""Fetches multiple global NWP models concurrently for comparison, preserving model order."""
		ordered_models = [m for m in model_ids if m in WEATHER_MODEL_MAP]
		results: Dict[str, ForecastReport] = {}
		errors: Dict[str, WeatherApiError] = {}
		lock = threading.Lock()

		def _worker(mid: str) -> None:
			try:
				rep = self.fetch_forecast(
					latitude=latitude,
					longitude=longitude,
					location_name=location_name,
					model_id=mid,
					timezone=timezone,
					force_refresh=force_refresh,
				)
				with lock:
					results[mid] = rep
			except WeatherApiError as exc:
				with lock:
					errors[mid] = exc
			except Exception as exc:
				with lock:
					errors[mid] = WeatherApiError(str(exc), kind="network")

		threads = [threading.Thread(target=_worker, args=(m,), daemon=True) for m in ordered_models]
		for t in threads:
			t.start()
		for t in threads:
			t.join(timeout=self.timeout + 5)

		ordered_reports = [results[m] for m in ordered_models if m in results]
		return ordered_reports, errors

	def fetch_spatial_pressure_grid(
		self,
		latitude: float,
		longitude: float,
		model_id: str = "best_match",
		step_degrees: float = SPATIAL_OFFSET_DEGREES,
	) -> Optional[SpatialPressureGrid]:
		"""Fetches sea-level pressure at user location and 4 cardinal points (~4 deg away) in one API call."""
		lat0 = round(float(latitude), 4)
		lon0 = round(float(longitude), 4)
		delta = float(step_degrees)
		lat_n = round(min(89.5, lat0 + delta), 4)
		lat_s = round(max(-89.5, lat0 - delta), 4)
		lon_e = round(((lon0 + delta + 180.0) % 360.0) - 180.0, 4)
		lon_w = round(((lon0 - delta + 180.0) % 360.0) - 180.0, 4)

		params: Dict[str, Any] = {
			"latitude": f"{lat0},{lat_n},{lat_s},{lat0},{lat0}",
			"longitude": f"{lon0},{lon0},{lon0},{lon_e},{lon_w}",
			"current": "pressure_msl",
		}
		if model_id != "best_match":
			params["models"] = model_id

		raw = self._get_json_raw(FORECAST_API_URL, params)
		if not isinstance(raw, list) or len(raw) < 5:
			return None

		pressures: List[Optional[float]] = []
		for item in raw[:5]:
			if not isinstance(item, dict):
				pressures.append(None)
				continue
			cur = item.get("current") or {}
			pressures.append(_to_float(_extract_field(cur, "pressure_msl", model_id)))

		if all(p is None for p in pressures):
			return None
		return SpatialPressureGrid(
			center_hpa=pressures[0],
			north_hpa=pressures[1],
			south_hpa=pressures[2],
			east_hpa=pressures[3],
			west_hpa=pressures[4],
			step_degrees=delta,
		)

	def fetch_synoptic_data(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		model_id: str = "best_match",
		timezone: str = "auto",
		force_refresh: bool = False,
	) -> SynopticDataset:
		"""Fetches past-12h + future-48h surface/upper-air data and 5-point spatial pressure concurrently."""
		if model_id not in WEATHER_MODEL_MAP:
			raise ValueError(f"Unsupported global weather model: {model_id}")

		if not force_refresh:
			cached_syn = self.synoptic_cache.get(latitude, longitude, model_id)
			if isinstance(cached_syn, SynopticDataset):  # type: ignore
				cached_syn.report.location_name = location_name
				return cached_syn

		base_params: Dict[str, Any] = {
			"latitude": round(float(latitude), 5),
			"longitude": round(float(longitude), 5),
			"current": CURRENT_VARIABLES,
			"hourly": f"{HOURLY_VARIABLES},{UPPER_AIR_HOURLY_VARIABLES}",
			"daily": DAILY_VARIABLES,
			"temperature_unit": "celsius",
			"wind_speed_unit": "kmh",
			"precipitation_unit": "mm",
			"timezone": timezone or "auto",
			"past_days": 1,
			"forecast_days": 3,
		}
		if model_id != "best_match":
			base_params["models"] = model_id

		spatial_holder: List[Optional[SpatialPressureGrid]] = [None]

		def _fetch_spatial() -> None:
			try:
				spatial_holder[0] = self.fetch_spatial_pressure_grid(
					latitude=latitude,
					longitude=longitude,
					model_id=model_id,
				)
			except Exception:
				spatial_holder[0] = None

		spatial_thread = threading.Thread(target=_fetch_spatial, daemon=True)
		spatial_thread.start()

		try:
			payload = self._get_json(FORECAST_API_URL, base_params)
		except WeatherApiError as exc:
			# Automatic fallback if a specific model rejects upper-air pressure-level variables
			if exc.kind in ("http", "api"):
				fallback_params = dict(base_params)
				fallback_params["hourly"] = HOURLY_VARIABLES
				payload = self._get_json(FORECAST_API_URL, fallback_params)
			else:
				spatial_thread.join(timeout=1.0)
				raise

		spatial_thread.join(timeout=self.timeout)
		report = parse_forecast_payload(
			payload=payload,
			location_name=location_name,
			latitude=latitude,
			longitude=longitude,
			model_id=model_id,
		)

		# Locate current timestamp index inside past+future hourly series
		cur_idx = 0
		cur_prefix = report.current.time[:13] if len(report.current.time) >= 13 else ""
		for idx, hp in enumerate(report.hourly):
			if cur_prefix and hp.time.startswith(cur_prefix):
				cur_idx = idx
				break
		else:
			if len(report.hourly) >= 24:
				cur_idx = 24

		has_upper = any(
			hp.geopotential_height_500hpa is not None or hp.temperature_850hpa is not None
			for hp in report.hourly
		)

		spatial_grid = spatial_holder[0]
		if spatial_grid is not None and spatial_grid.center_hpa is None:
			spatial_grid.center_hpa = report.current.pressure_msl_hpa

		dataset = SynopticDataset(
			report=report,
			current_hour_index=cur_idx,
			spatial_pressure=spatial_grid,
			has_upper_air=has_upper,
		)
		self.synoptic_cache.set(latitude, longitude, model_id, dataset)  # type: ignore
		return dataset

	def fetch_air_quality(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		timezone: str = "auto",
		force_refresh: bool = False,
	) -> AirQualityReport:
		"""Fetches current and 48-hour air quality, dust, AOD, UV, and optional pollen data."""
		if not force_refresh:
			cached_aq = self.air_quality_cache.get(latitude, longitude, "air_quality")
			if isinstance(cached_aq, AirQualityReport):  # type: ignore
				cached_aq.location_name = location_name
				return cached_aq

		full_vars = f"{AIR_QUALITY_CORE_VARIABLES},{AIR_QUALITY_POLLEN_VARIABLES}"
		params: Dict[str, Any] = {
			"latitude": round(float(latitude), 5),
			"longitude": round(float(longitude), 5),
			"current": full_vars,
			"hourly": full_vars,
			"timezone": timezone or "auto",
			"forecast_days": 2,
		}
		try:
			payload = self._get_json(AIR_QUALITY_API_URL, params)
		except WeatherApiError as exc:
			if exc.kind in ("http", "api"):
				fallback_params = dict(params)
				fallback_params["current"] = AIR_QUALITY_CORE_VARIABLES
				fallback_params["hourly"] = AIR_QUALITY_CORE_VARIABLES
				payload = self._get_json(AIR_QUALITY_API_URL, fallback_params)
			else:
				raise

		cur_raw = payload.get("current") or {}
		hourly_raw = payload.get("hourly") or {}
		times = hourly_raw.get("time") if isinstance(hourly_raw.get("time"), list) else []

		hourly_pts: List[AirQualityHourPoint] = []
		for i, t_str in enumerate(times):
			hourly_pts.append(
				AirQualityHourPoint(
					time=str(t_str),
					dust_ugm3=_to_float(_list_at(hourly_raw.get("dust"), i)),
					pm10_ugm3=_to_float(_list_at(hourly_raw.get("pm10"), i)),
					pm2_5_ugm3=_to_float(_list_at(hourly_raw.get("pm2_5"), i)),
					european_aqi=_to_int(_list_at(hourly_raw.get("european_aqi"), i)),
					us_aqi=_to_int(_list_at(hourly_raw.get("us_aqi"), i)),
					uv_index=_to_float(_list_at(hourly_raw.get("uv_index"), i)),
					aerosol_optical_depth=_to_float(_list_at(hourly_raw.get("aerosol_optical_depth"), i)),
					grass_pollen=_to_float(_list_at(hourly_raw.get("grass_pollen"), i)),
					olive_pollen=_to_float(_list_at(hourly_raw.get("olive_pollen"), i)),
					birch_pollen=_to_float(_list_at(hourly_raw.get("birch_pollen"), i)),
				)
			)

		cur_time = str(cur_raw.get("time") or "")
		fb_pt: Optional[AirQualityHourPoint] = None
		if hourly_pts:
			prefix = cur_time[:13] if len(cur_time) >= 13 else ""
			for hp in hourly_pts:
				if prefix and hp.time.startswith(prefix):
					fb_pt = hp
					break
			if fb_pt is None:
				fb_pt = hourly_pts[0]

		def _aq_cur(key: str, attr: str, caster: Callable[[Any], Any] = _to_float) -> Any:
			v = caster(cur_raw.get(key))
			if v is None and fb_pt is not None:
				return getattr(fb_pt, attr, None)
			return v

		current_pt = AirQualityHourPoint(
			time=cur_time or (fb_pt.time if fb_pt else ""),
			dust_ugm3=_aq_cur("dust", "dust_ugm3"),
			pm10_ugm3=_aq_cur("pm10", "pm10_ugm3"),
			pm2_5_ugm3=_aq_cur("pm2_5", "pm2_5_ugm3"),
			european_aqi=_aq_cur("european_aqi", "european_aqi", _to_int),
			us_aqi=_aq_cur("us_aqi", "us_aqi", _to_int),
			uv_index=_aq_cur("uv_index", "uv_index"),
			aerosol_optical_depth=_aq_cur("aerosol_optical_depth", "aerosol_optical_depth"),
			grass_pollen=_aq_cur("grass_pollen", "grass_pollen"),
			olive_pollen=_aq_cur("olive_pollen", "olive_pollen"),
			birch_pollen=_aq_cur("birch_pollen", "birch_pollen"),
		)

		now_iso = datetime.now(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
		report = AirQualityReport(
			location_name=location_name,
			latitude=float(payload.get("latitude", latitude)),
			longitude=float(payload.get("longitude", longitude)),
			timezone=str(payload.get("timezone") or "UTC"),
			fetched_at=now_iso,
			current=current_pt,
			hourly=hourly_pts,
		)
		self.air_quality_cache.set(latitude, longitude, "air_quality", report)  # type: ignore
		return report

	def fetch_marine_weather(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		timezone: str = "auto",
		force_refresh: bool = False,
	) -> MarineReport:
		"""Fetches current, 48h hourly, and 5-day marine wave data, gracefully flagging inland locations."""
		if not force_refresh:
			cached_mar = self.marine_cache.get(latitude, longitude, "marine")
			if isinstance(cached_mar, MarineReport):  # type: ignore
				cached_mar.location_name = location_name
				return cached_mar

		params: Dict[str, Any] = {
			"latitude": round(float(latitude), 5),
			"longitude": round(float(longitude), 5),
			"current": MARINE_HOURLY_VARIABLES,
			"hourly": MARINE_HOURLY_VARIABLES,
			"daily": MARINE_DAILY_VARIABLES,
			"timezone": timezone or "auto",
			"forecast_days": 3,
		}
		now_iso = datetime.now(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
		try:
			payload = self._get_json(MARINE_API_URL, params)
		except WeatherApiError as exc:
			if exc.kind in ("http", "api") and "sea_level_height_msl" in str(exc).lower():
				fallback_params = dict(params)
				fallback_params["current"] = MARINE_WAVE_ONLY_VARIABLES
				fallback_params["hourly"] = MARINE_WAVE_ONLY_VARIABLES
				payload = self._get_json(MARINE_API_URL, fallback_params)
			elif exc.kind in ("http", "api") and (
				exc.status_code == 400 or "no data" in str(exc).lower() or "land" in str(exc).lower()
			):
				inland_rep = MarineReport(
					location_name=location_name,
					latitude=float(latitude),
					longitude=float(longitude),
					fetched_at=now_iso,
					is_inland=True,
				)
				self.marine_cache.set(latitude, longitude, "marine", inland_rep)  # type: ignore
				return inland_rep
			else:
				raise

		cur_raw = payload.get("current") or {}
		hourly_raw = payload.get("hourly") or {}
		daily_raw = payload.get("daily") or {}

		times = hourly_raw.get("time") if isinstance(hourly_raw.get("time"), list) else []
		hourly_pts: List[MarineHourPoint] = []
		for i, t_str in enumerate(times):
			hourly_pts.append(
				MarineHourPoint(
					time=str(t_str),
					wave_height_m=_to_float(_list_at(hourly_raw.get("wave_height"), i)),
					wave_direction_deg=_to_float(_list_at(hourly_raw.get("wave_direction"), i)),
					wave_period_s=_to_float(_list_at(hourly_raw.get("wave_period"), i)),
					wind_wave_height_m=_to_float(_list_at(hourly_raw.get("wind_wave_height"), i)),
					swell_wave_height_m=_to_float(_list_at(hourly_raw.get("swell_wave_height"), i)),
					sea_surface_temp_c=_to_float(_list_at(hourly_raw.get("sea_surface_temperature"), i)),
					sea_level_height_msl_m=_to_float(_list_at(hourly_raw.get("sea_level_height_msl"), i)),
				)
			)

		d_times = daily_raw.get("time") if isinstance(daily_raw.get("time"), list) else []
		daily_pts: List[MarineDailyPoint] = []
		for i, d_str in enumerate(d_times):
			daily_pts.append(
				MarineDailyPoint(
					date=str(d_str),
					wave_height_max_m=_to_float(_list_at(daily_raw.get("wave_height_max"), i)),
					wave_direction_dominant_deg=_to_float(_list_at(daily_raw.get("wave_direction_dominant"), i)),
					wave_period_max_s=_to_float(_list_at(daily_raw.get("wave_period_max"), i)),
					wind_wave_height_max_m=_to_float(_list_at(daily_raw.get("wind_wave_height_max"), i)),
					swell_wave_height_max_m=_to_float(_list_at(daily_raw.get("swell_wave_height_max"), i)),
				)
			)

		cur_time = str(cur_raw.get("time") or "")
		fb_pt: Optional[MarineHourPoint] = None
		if hourly_pts:
			prefix = cur_time[:13] if len(cur_time) >= 13 else ""
			for hp in hourly_pts:
				if prefix and hp.time.startswith(prefix):
					fb_pt = hp
					break
			if fb_pt is None:
				fb_pt = hourly_pts[0]

		def _mar_cur(key: str, attr: str) -> Optional[float]:
			v = _to_float(cur_raw.get(key))
			if v is None and fb_pt is not None:
				return getattr(fb_pt, attr, None)
			return v

		current_pt = MarineHourPoint(
			time=cur_time or (fb_pt.time if fb_pt else ""),
			wave_height_m=_mar_cur("wave_height", "wave_height_m"),
			wave_direction_deg=_mar_cur("wave_direction", "wave_direction_deg"),
			wave_period_s=_mar_cur("wave_period", "wave_period_s"),
			wind_wave_height_m=_mar_cur("wind_wave_height", "wind_wave_height_m"),
			swell_wave_height_m=_mar_cur("swell_wave_height", "swell_wave_height_m"),
			sea_surface_temp_c=_mar_cur("sea_surface_temperature", "sea_surface_temp_c"),
			sea_level_height_msl_m=_mar_cur("sea_level_height_msl", "sea_level_height_msl_m"),
		)

		has_any_wave = (
			current_pt.wave_height_m is not None
			or current_pt.sea_level_height_msl_m is not None
			or any(hp.wave_height_m is not None or hp.sea_level_height_msl_m is not None for hp in hourly_pts)
			or any(dp.wave_height_max_m is not None for dp in daily_pts)
		)

		report = MarineReport(
			location_name=location_name,
			latitude=float(payload.get("latitude", latitude)),
			longitude=float(payload.get("longitude", longitude)),
			timezone=str(payload.get("timezone") or "UTC"),
			fetched_at=now_iso,
			is_inland=(not has_any_wave),
			current=current_pt,
			hourly=hourly_pts,
			daily=daily_pts,
		)
		self.marine_cache.set(latitude, longitude, "marine", report)  # type: ignore
		return report

	def fetch_ensemble_forecast(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		ensemble_model_id: str = "ecmwf_ifs025",
		timezone: str = "auto",
		forecast_days: int = 14,
		force_refresh: bool = False,
	) -> Any:
		"""Fetches 14-day multi-member probabilistic forecast from Open-Meteo Ensemble API."""
		from .ensemble_analyzer import ENSEMBLE_API_URL, parse_ensemble_payload

		cache_key = f"ens:{ensemble_model_id}:{int(forecast_days)}"
		if not force_refresh:
			cached = self.ensemble_cache.get(latitude, longitude, cache_key)
			if cached is not None:
				cached.location_name = location_name  # type: ignore[attr-defined]
				return cached

		base_params: Dict[str, Any] = {
			"latitude": round(float(latitude), 5),
			"longitude": round(float(longitude), 5),
			"daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max",
			"models": ensemble_model_id,
			"temperature_unit": "celsius",
			"wind_speed_unit": "kmh",
			"precipitation_unit": "mm",
			"timezone": timezone or "auto",
			"forecast_days": max(7, min(int(forecast_days), 16)),
		}
		actual_model = ensemble_model_id
		try:
			payload = self._get_json(ENSEMBLE_API_URL, base_params)
		except WeatherApiError as exc:
			if exc.kind in ("http", "api"):
				# Fallback 1: hourly ensemble aggregation if daily is unsupported for this model
				hourly_params = dict(base_params)
				hourly_params.pop("daily", None)
				hourly_params["hourly"] = "temperature_2m,precipitation,wind_speed_10m"
				try:
					payload = self._get_json(ENSEMBLE_API_URL, hourly_params)
				except WeatherApiError:
					if ensemble_model_id != "gfs_seamless":
						actual_model = "gfs_seamless"
						fb_params = dict(base_params)
						fb_params["models"] = actual_model
						payload = self._get_json(ENSEMBLE_API_URL, fb_params)
					else:
						raise
			else:
				raise

		ens_report = parse_ensemble_payload(
			payload=payload,
			location_name=location_name,
			latitude=latitude,
			longitude=longitude,
			ensemble_model_id=actual_model,
		)
		self.ensemble_cache.set(latitude, longitude, cache_key, ens_report)  # type: ignore[arg-type]
		return ens_report

	def fetch_climate_anomaly(
		self,
		report: ForecastReport,
		climate_cache: Any,
		force_refresh: bool = False,
	) -> Any:
		"""Fetches (or loads from weekly JSON cache) 10-year historical normals and computes anomaly."""
		from datetime import date as dt_date
		from .climate_normals import (
			CLIMATE_YEARS_SPAN,
			HISTORICAL_ARCHIVE_API_URL,
			analyze_climate_anomaly,
			build_archive_date_range,
			compute_calendar_normals_from_archive,
		)

		target_dates = [dp.date for dp in report.daily[:7] if dp.date]
		if target_dates:
			try:
				y, m, d = (int(p) for p in target_dates[0].split("-")[:3])
				ref_date = dt_date(y, m, d)
			except Exception:
				ref_date = datetime.now(dt_timezone.utc).date()
		else:
			ref_date = datetime.now(dt_timezone.utc).date()

		normals = None if force_refresh else climate_cache.get(report.latitude, report.longitude, ref_date)
		if not normals or not all(dt_s[5:10] in normals for dt_s in target_dates if len(dt_s) >= 10):
			start_iso, end_iso = build_archive_date_range(ref_date, years_back=CLIMATE_YEARS_SPAN)
			params: Dict[str, Any] = {
				"latitude": round(float(report.latitude), 5),
				"longitude": round(float(report.longitude), 5),
				"start_date": start_iso,
				"end_date": end_iso,
				"daily": "temperature_2m_mean,temperature_2m_max,temperature_2m_min",
				"temperature_unit": "celsius",
				"timezone": report.timezone or "auto",
			}
			payload = self._get_json(HISTORICAL_ARCHIVE_API_URL, params)
			normals = compute_calendar_normals_from_archive(payload, target_dates)
			if normals:
				climate_cache.put(report.latitude, report.longitude, ref_date, normals)

		return analyze_climate_anomaly(report, normals or {})

	def fetch_historical_spatial_pressure(
		self,
		latitude: float,
		longitude: float,
		target_date: str,
		timezone: str = "auto",
		step_degrees: float = SPATIAL_OFFSET_DEGREES,
	) -> Tuple[Optional[SpatialPressureGrid], Optional[float]]:
		"""Fetches 5-point sea-level pressure around `target_date` & previous-day mean pressure in one call."""
		from .climate_normals import HISTORICAL_ARCHIVE_API_URL

		try:
			dt_obj = dt_date.fromisoformat(target_date)
			prev_date = (dt_obj - timedelta(days=1)).isoformat()
		except ValueError:
			return None, None

		lat0 = round(float(latitude), 4)
		lon0 = round(float(longitude), 4)
		delta = float(step_degrees)
		lat_n = round(min(89.5, lat0 + delta), 4)
		lat_s = round(max(-89.5, lat0 - delta), 4)
		lon_e = round(((lon0 + delta + 180.0) % 360.0) - 180.0, 4)
		lon_w = round(((lon0 - delta + 180.0) % 360.0) - 180.0, 4)

		params: Dict[str, Any] = {
			"latitude": f"{lat0},{lat_n},{lat_s},{lat0},{lat0}",
			"longitude": f"{lon0},{lon0},{lon0},{lon_e},{lon_w}",
			"start_date": prev_date,
			"end_date": target_date,
			"hourly": "pressure_msl",
			"timezone": timezone or "auto",
		}
		try:
			raw = self._get_json_raw(HISTORICAL_ARCHIVE_API_URL, params, timeout_override=20.0)
		except Exception:
			return None, None

		if not isinstance(raw, list) or len(raw) < 5:
			return None, None

		# Extract previous-day mean pressure & target-day indices at center point
		center_hourly = (raw[0].get("hourly") or {}) if isinstance(raw[0], dict) else {}
		c_times = center_hourly.get("time") if isinstance(center_hourly.get("time"), list) else []
		c_press = center_hourly.get("pressure_msl") if isinstance(center_hourly.get("pressure_msl"), list) else []

		prev_vals: List[float] = []
		target_indices: List[int] = []
		target_min_idx: Optional[int] = None
		target_min_p: Optional[float] = None
		for idx, t_raw in enumerate(c_times):
			t_str = str(t_raw)
			p_val = _to_float(_list_at(c_press, idx))
			if t_str.startswith(prev_date) and p_val is not None:
				prev_vals.append(p_val)
			elif t_str.startswith(target_date):
				target_indices.append(idx)
				if p_val is not None and (target_min_p is None or p_val < target_min_p):
					target_min_p = p_val
					target_min_idx = idx

		prev_mean = round(sum(prev_vals) / len(prev_vals), 1) if prev_vals else None

		# Sample spatial points at minimum-pressure hour (when deep low) or average over target_date
		point_pressures: List[Optional[float]] = []
		for item in raw[:5]:
			if not isinstance(item, dict):
				point_pressures.append(None)
				continue
			h_obj = item.get("hourly") or {}
			h_arr = h_obj.get("pressure_msl") if isinstance(h_obj.get("pressure_msl"), list) else []
			if target_min_idx is not None and target_min_p is not None and target_min_p <= 1012.5:
				p_at_min = _to_float(_list_at(h_arr, target_min_idx))
				if p_at_min is not None:
					point_pressures.append(p_at_min)
					continue
			if target_indices:
				vals = [
					v for v in (_to_float(_list_at(h_arr, i)) for i in target_indices)
					if v is not None
				]
				point_pressures.append(round(sum(vals) / len(vals), 1) if vals else None)
			else:
				all_vals = [v for v in (_to_float(x) for x in h_arr) if v is not None]
				point_pressures.append(round(sum(all_vals) / len(all_vals), 1) if all_vals else None)

		if any(p is None for p in point_pressures[1:5]):
			return None, prev_mean

		grid = SpatialPressureGrid(
			center_hpa=point_pressures[0],
			north_hpa=point_pressures[1],
			south_hpa=point_pressures[2],
			east_hpa=point_pressures[3],
			west_hpa=point_pressures[4],
			step_degrees=delta,
		)
		return grid, prev_mean

	def fetch_historical_day(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		target_date: str,
		timezone: str = "auto",
		climate_cache: Optional[Any] = None,
		force_refresh: bool = False,
		include_cause: bool = True,
		event_hint: Optional[str] = None,
	) -> Any:
		"""Fetches daily + 24h hourly ERA5 reanalysis data for any date since 1940-01-01 + cause analysis."""
		from .climate_normals import (
			CLIMATE_YEARS_SPAN,
			HISTORICAL_ARCHIVE_API_URL,
			build_archive_date_range,
			compute_calendar_normals_from_archive,
		)
		from .historical_records import (
			HISTORICAL_DAY_CORE_HOURLY_VARS,
			HISTORICAL_DAY_DAILY_VARS,
			HISTORICAL_DAY_HOURLY_VARS,
			analyze_historical_cause,
			normalize_historical_date_input,
			parse_historical_day_payload,
		)

		dt_obj = normalize_historical_date_input(target_date, allow_pre_1940=False)
		date_iso = dt_obj.isoformat()
		cache_key = f"hist_day:{date_iso}:{'cause' if include_cause else 'base'}:{event_hint or ''}"
		if not force_refresh:
			cached = self.historical_day_cache.get(latitude, longitude, cache_key)
			if cached is not None:
				cached.location_name = location_name  # type: ignore[attr-defined]
				return cached

		spatial_holder: List[Tuple[Optional[SpatialPressureGrid], Optional[float]]] = [(None, None)]
		spatial_thread: Optional[threading.Thread] = None
		if include_cause:
			def _fetch_spatial() -> None:
				spatial_holder[0] = self.fetch_historical_spatial_pressure(
					latitude=latitude,
					longitude=longitude,
					target_date=date_iso,
					timezone=timezone,
				)

			spatial_thread = threading.Thread(target=_fetch_spatial, daemon=True)
			spatial_thread.start()

		params: Dict[str, Any] = {
			"latitude": round(float(latitude), 5),
			"longitude": round(float(longitude), 5),
			"start_date": date_iso,
			"end_date": date_iso,
			"daily": HISTORICAL_DAY_DAILY_VARS,
			"hourly": HISTORICAL_DAY_HOURLY_VARS,
			"temperature_unit": "celsius",
			"wind_speed_unit": "kmh",
			"precipitation_unit": "mm",
			"timezone": timezone or "auto",
		}
		try:
			payload = self._get_json(HISTORICAL_ARCHIVE_API_URL, params, timeout_override=25.0)
		except WeatherApiError as exc:
			if exc.kind in ("http", "api"):
				fb_params = dict(params)
				fb_params["hourly"] = HISTORICAL_DAY_CORE_HOURLY_VARS
				payload = self._get_json(HISTORICAL_ARCHIVE_API_URL, fb_params, timeout_override=25.0)
			else:
				if spatial_thread is not None:
					spatial_thread.join(timeout=1.0)
				raise

		if spatial_thread is not None:
			spatial_thread.join(timeout=20.0)

		# Optional comparison against 10-year calendar normal for `MM-DD`
		cal_normal = None
		mm_dd = date_iso[5:10]
		try:
			today_dt = datetime.now(dt_timezone.utc).date()
			ref_cal_dt = dt_date(today_dt.year, dt_obj.month, 28 if (dt_obj.month == 2 and dt_obj.day == 29) else dt_obj.day)
			normals_map = climate_cache.get(latitude, longitude, ref_cal_dt) if climate_cache is not None else None
			if not normals_map or mm_dd not in normals_map:
				s_iso, e_iso = build_archive_date_range(ref_cal_dt, years_back=CLIMATE_YEARS_SPAN)
				norm_payload = self._get_json(
					HISTORICAL_ARCHIVE_API_URL,
					{
						"latitude": round(float(latitude), 5),
						"longitude": round(float(longitude), 5),
						"start_date": s_iso,
						"end_date": e_iso,
						"daily": "temperature_2m_mean,temperature_2m_max,temperature_2m_min",
						"temperature_unit": "celsius",
						"timezone": timezone or "auto",
					},
					timeout_override=20.0,
				)
				normals_map = compute_calendar_normals_from_archive(norm_payload, [ref_cal_dt.isoformat()])
				if normals_map and climate_cache is not None:
					climate_cache.put(latitude, longitude, ref_cal_dt, normals_map)
			if normals_map:
				cal_normal = normals_map.get(mm_dd)
		except Exception:
			cal_normal = None

		report = parse_historical_day_payload(
			payload=payload,
			location_name=location_name,
			latitude=latitude,
			longitude=longitude,
			target_date=date_iso,
			calendar_normal=cal_normal,
		)
		if include_cause:
			s_grid, prev_p = spatial_holder[0]
			report.cause_analysis = analyze_historical_cause(
				report=report,
				spatial_pressure=s_grid,
				prev_day_pressure_mean_hpa=prev_p,
				event_hint=event_hint,
			)
		self.historical_day_cache.set(latitude, longitude, cache_key, report)  # type: ignore[arg-type]
		return report

	def populate_extreme_record_causes(
		self,
		records: Any,
		timezone: str = "auto",
		extreme_cache: Optional[Any] = None,
		cache_source: Optional[str] = None,
	) -> Any:
		"""Populates synoptic cause analyses for the #1 hottest, coldest-daytime, coldest-night, and wettest records."""
		targets: List[Tuple[str, str, str]] = []
		if getattr(records, "hottest_days", None):
			targets.append(("hottest", records.hottest_days[0].date, "heatwave"))
		if getattr(records, "coldest_daytime_maxima", None):
			targets.append(("coldest_daytime", records.coldest_daytime_maxima[0].date, "cold_wave"))
		if getattr(records, "coldest_nights", None):
			targets.append(("coldest", records.coldest_nights[0].date, "cold_wave"))
		if getattr(records, "wettest_days", None):
			targets.append(("wettest", records.wettest_days[0].date, "rainstorm"))

		missing = [t for t in targets if t[0] not in records.top_record_causes]
		if not missing:
			return records

		# Query top-record cause analyses sequentially to respect Open-Meteo concurrency limits
		for key, date_iso, hint in missing:
			try:
				day_rep = self.fetch_historical_day(
					latitude=records.latitude,
					longitude=records.longitude,
					location_name=records.location_name,
					target_date=date_iso,
					timezone=timezone,
					climate_cache=None,
					force_refresh=False,
					include_cause=True,
					event_hint=hint,
				)
				if day_rep.cause_analysis is not None:
					records.top_record_causes[key] = day_rep.cause_analysis
			except Exception:
				continue

		if extreme_cache is not None and records.top_record_causes:
			try:
				extreme_cache.put(
					records.latitude,
					records.longitude,
					records,
					source=cache_source or records.data_source,
				)
			except Exception:
				pass
		return records

	def _fetch_extreme_era5_payload(
		self,
		latitude: float,
		longitude: float,
		start_dt: dt_date,
		end_dt: dt_date,
		timezone: str = "auto",
	) -> Dict[str, Any]:
		"""Fetches and chunks an Open-Meteo ERA5 archive daily payload for `[start_dt, end_dt]` (1940+)."""
		from .climate_normals import HISTORICAL_ARCHIVE_API_URL
		from .historical_records import ERA5_MIN_DATE, EXTREME_ARCHIVE_DAILY_VARS

		req_start_dt = max(start_dt, ERA5_MIN_DATE)
		if end_dt < req_start_dt:
			raise ValueError("ERA5 portion of the requested extreme-record period is empty.")

		req_start_iso = req_start_dt.isoformat()
		req_end_iso = end_dt.isoformat()
		daily_vars = EXTREME_ARCHIVE_DAILY_VARS
		core_daily_vars = "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max"
		base_params: Dict[str, Any] = {
			"latitude": round(float(latitude), 5),
			"longitude": round(float(longitude), 5),
			"start_date": req_start_iso,
			"end_date": req_end_iso,
			"daily": daily_vars,
			"temperature_unit": "celsius",
			"wind_speed_unit": "kmh",
			"precipitation_unit": "mm",
			"timezone": timezone or "auto",
		}

		payload: Optional[Dict[str, Any]] = None
		last_err: Optional[WeatherApiError] = None
		try:
			payload = self._get_json(HISTORICAL_ARCHIVE_API_URL, base_params, timeout_override=55.0)
		except WeatherApiError as exc:
			last_err = exc
			if exc.kind in ("http", "api", "timeout"):
				retry_params = dict(base_params)
				changed = False
				low_err = str(exc).lower()
				if "out of allowed range" in low_err or "end_date" in low_err:
					parsed_end = _parse_allowed_archive_end_date(str(exc)) or (end_dt - timedelta(days=7))
					if ERA5_MIN_DATE <= parsed_end < end_dt and parsed_end >= req_start_dt:
						end_dt = parsed_end
						retry_params["end_date"] = end_dt.isoformat()
						changed = True
				if "wind_gusts" in low_err:
					daily_vars = core_daily_vars
					retry_params["daily"] = daily_vars
					changed = True
				if changed:
					try:
						payload = self._get_json(HISTORICAL_ARCHIVE_API_URL, retry_params, timeout_override=55.0)
						last_err = None
					except WeatherApiError as exc2:
						last_err = exc2

		# Chunked multi-decade fallback if the single request hit 429/weight/timeout
		if payload is None and last_err is not None and last_err.kind in ("http", "api", "timeout"):
			chunk_payloads: List[Dict[str, Any]] = []
			chunk_err: Optional[WeatherApiError] = None
			year_cur = req_start_dt.year
			chunk_span = 22
			while year_cur <= end_dt.year:
				c_start = max(req_start_dt, dt_date(year_cur, 1, 1))
				c_end = min(end_dt, dt_date(year_cur + chunk_span - 1, 12, 31))
				if c_start > c_end:
					year_cur += chunk_span
					continue
				c_params = dict(base_params)
				c_params["start_date"] = c_start.isoformat()
				c_params["end_date"] = c_end.isoformat()
				c_params["daily"] = daily_vars
				try:
					chunk_payloads.append(
						self._get_json(HISTORICAL_ARCHIVE_API_URL, c_params, timeout_override=35.0)
					)
				except WeatherApiError as c_exc:
					if c_exc.kind in ("http", "api") and "wind_gusts" in str(c_exc).lower():
						daily_vars = core_daily_vars
						c_params["daily"] = daily_vars
						try:
							chunk_payloads.append(
								self._get_json(HISTORICAL_ARCHIVE_API_URL, c_params, timeout_override=35.0)
							)
							c_exc = None  # type: ignore[assignment]
						except WeatherApiError as c_exc2:
							c_exc = c_exc2
					if c_exc is not None and c_exc.status_code == 429:
						time.sleep(0.8)
						try:
							chunk_payloads.append(
								self._get_json(HISTORICAL_ARCHIVE_API_URL, c_params, timeout_override=35.0)
							)
							c_exc = None  # type: ignore[assignment]
						except WeatherApiError as c_exc3:
							c_exc = c_exc3
					if c_exc is not None:
						chunk_err = c_exc
				year_cur += chunk_span

			if chunk_payloads:
				payload = _merge_daily_archive_payloads(chunk_payloads)
				last_err = None
			elif chunk_err is not None:
				last_err = chunk_err

		if payload is None:
			assert last_err is not None
			raise last_err
		return payload

	def fetch_city_extreme_records(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		timezone: str = "auto",
		extreme_cache: Optional[Any] = None,
		force_refresh: bool = False,
		include_top_causes: bool = False,
		start_date: str = "",
		end_date: str = "",
		ghcn_client: Optional[Any] = None,
		on_status: Optional[Callable[[str], None]] = None,
	) -> Any:
		"""Fetches (or loads from a period+source isolated local JSON cache) city extreme records.

		Supports:
		  - Entirely pre-1940 periods via the nearest covering NOAA GHCN-Daily station.
		  - Hybrid periods crossing 1940: GHCN-Daily `start_date..1939-12-31` is merged into one
		    daily series with ERA5 `1940-01-01..end_date` BEFORE Top-N extraction. Missing GHCN
		    coverage falls back to ERA5 1940+ with an explicit warning on the report.
		  - Entirely 1940+ periods via ERA5 (preserving daily chunked retrieval and lag handling).
		"""
		from .historical_records import (
			ERA5_MIN_DATE,
			HistoricalPeriodError,
			extract_extreme_records_from_archive,
			extreme_period_source,
			latest_available_archive_date,
			merge_extreme_daily_payloads,
			merge_extreme_record_catalogs,
			validate_historical_period,
		)

		# ERA5 archive normally lags live clock by 2-5 days; stay safely inside the lag window
		today_utc = datetime.now(dt_timezone.utc).date()
		lag_safe_end = min(latest_available_archive_date(today_utc), today_utc - timedelta(days=5))
		if lag_safe_end < ERA5_MIN_DATE:
			lag_safe_end = latest_available_archive_date(today_utc)

		if (start_date or "").strip() or (end_date or "").strip():
			raw_start = (start_date or "").strip() or ERA5_MIN_DATE.isoformat()
			raw_end = (end_date or "").strip() or latest_available_archive_date(today_utc).isoformat()
			try:
				req_start_dt, req_end_dt = validate_historical_period(
					raw_start,
					raw_end,
					today=today_utc,
					allow_pre_1940=True,
				)
			except HistoricalPeriodError as exc:
				raise ValueError(str(exc)) from exc
		else:
			req_start_dt = ERA5_MIN_DATE
			req_end_dt = lag_safe_end

		req_start_iso = req_start_dt.isoformat()
		req_end_iso = req_end_dt.isoformat()
		if req_start_dt > req_end_dt:
			raise ValueError("Start date must be on or before the end date.")

		source_mode = extreme_period_source(req_start_dt, req_end_dt)

		if not force_refresh and extreme_cache is not None:
			cached = extreme_cache.get(
				latitude,
				longitude,
				location_name=location_name,
				start_date=req_start_iso,
				end_date=req_end_iso,
				source=source_mode,
			)
			if cached is not None:
				if include_top_causes and not cached.top_record_causes:
					return self.populate_extreme_record_causes(
						cached,
						timezone=timezone,
						extreme_cache=extreme_cache,
						cache_source=source_mode,
					)
				return cached

		use_ghcn = ghcn_client if ghcn_client is not None else getattr(self, "ghcn_client", None)

		# Entirely pre-1940: fetch the complete requested period directly from GHCN-Daily.
		if source_mode == "ghcn_daily":
			if use_ghcn is None or not hasattr(use_ghcn, "fetch_pre1940_extreme_records"):
				raise ValueError(
					"A GHCN-Daily client is required to fetch entirely pre-1940 extreme records."
				)
			records = use_ghcn.fetch_pre1940_extreme_records(
				latitude=latitude,
				longitude=longitude,
				location_name=location_name,
				start_date=req_start_iso,
				end_date=req_end_iso,
				on_status=on_status,
				force_refresh=force_refresh,
			)
			records.start_date = req_start_iso
			records.end_date = req_end_iso
			if not getattr(records, "effective_start_date", ""):
				all_dates = [
					e.date
					for attr in (
						"hottest_days",
						"coldest_daytime_maxima",
						"coldest_nights",
						"wettest_days",
						"windiest_days",
					)
					for e in (getattr(records, attr, None) or [])
				]
				records.effective_start_date = min(all_dates) if all_dates else req_start_iso
				records.effective_end_date = max(all_dates) if all_dates else req_end_iso
			if not getattr(records, "pre_1940_days_fetched", 0):
				records.pre_1940_days_fetched = int(getattr(records, "total_days_analyzed", 0) or 0)
			records.pre1940_unavailable = False
			if extreme_cache is not None:
				try:
					extreme_cache.put(latitude, longitude, records, source=source_mode)
				except Exception:
					pass
			return records

		# Hybrid period: pre-1940 GHCN rows are merged with 1940+ ERA5 before Top-N extraction.
		if source_mode == "hybrid":
			pre_start_iso = req_start_iso
			pre_end_iso = (ERA5_MIN_DATE - timedelta(days=1)).isoformat()
			hybrid_series: Any = None
			ghcn_records_fallback: Any = None
			ghcn_unavailable_detail = ""

			if use_ghcn is None:
				ghcn_unavailable_detail = "No GHCN-Daily client configured."
			else:
				try:
					if hasattr(use_ghcn, "fetch_pre1940_extreme_series"):
						series_res = use_ghcn.fetch_pre1940_extreme_series(
							latitude=latitude,
							longitude=longitude,
							location_name=location_name,
							start_date=pre_start_iso,
							end_date=pre_end_iso,
							on_status=on_status,
							force_refresh=force_refresh,
						)
						series_payload = getattr(series_res, "payload", None)
						if isinstance(series_payload, dict) and series_payload:
							hybrid_series = series_res
						else:
							ghcn_unavailable_detail = "GHCN-Daily returned no pre-1940 daily series."
					elif hasattr(use_ghcn, "fetch_pre1940_extreme_records"):
						ghcn_records_fallback = use_ghcn.fetch_pre1940_extreme_records(
							latitude=latitude,
							longitude=longitude,
							location_name=location_name,
							start_date=pre_start_iso,
							end_date=pre_end_iso,
							on_status=on_status,
							force_refresh=force_refresh,
						)
					else:
						ghcn_unavailable_detail = "GHCN-Daily client exposes no pre-1940 fetch method."
				except Exception as exc:
					ghcn_unavailable_detail = str(exc) or exc.__class__.__name__
					hybrid_series = None
					ghcn_records_fallback = None

			era5_payload = self._fetch_extreme_era5_payload(
				latitude=latitude,
				longitude=longitude,
				start_dt=ERA5_MIN_DATE,
				end_dt=req_end_dt,
				timezone=timezone,
			)

			if hybrid_series is not None:
				merged_payload = merge_extreme_daily_payloads(
					getattr(hybrid_series, "payload", None),
					era5_payload,
					era5_cutoff=ERA5_MIN_DATE,
				)
				records = extract_extreme_records_from_archive(
					payload=merged_payload,
					location_name=location_name,
					latitude=latitude,
					longitude=longitude,
					period_start=req_start_iso,
					period_end=req_end_iso,
					data_source="hybrid",
				)
				records.station_id = str(getattr(hybrid_series, "station_id", "") or "")
				records.station_name = str(getattr(hybrid_series, "station_name", "") or "")
				records.station_distance_km = getattr(hybrid_series, "station_distance_km", None)
				records.participating_stations = list(getattr(hybrid_series, "participating_stations", []) or [])
				records.gap_filled_days = int(getattr(hybrid_series, "gap_filled_days", 0) or 0)
				records.regional_fallback_used = bool(getattr(hybrid_series, "regional_fallback_used", False))
				records.pre1940_unavailable = False
				records.pre1940_unavailable_detail = ""
			elif ghcn_records_fallback is not None and int(
				getattr(ghcn_records_fallback, "total_days_analyzed", 0) or 0
			) > 0:
				era5_records = extract_extreme_records_from_archive(
					payload=era5_payload,
					location_name=location_name,
					latitude=latitude,
					longitude=longitude,
					period_start=req_start_iso,
					period_end=req_end_iso,
					data_source="era5",
				)
				records = merge_extreme_record_catalogs(
					ghcn_records=ghcn_records_fallback,
					era5_records=era5_records,
					location_name=location_name,
					latitude=latitude,
					longitude=longitude,
					period_start=req_start_iso,
					period_end=req_end_iso,
				)
				records.pre1940_unavailable = False
				records.pre1940_unavailable_detail = ""
			else:
				records = extract_extreme_records_from_archive(
					payload=era5_payload,
					location_name=location_name,
					latitude=latitude,
					longitude=longitude,
					period_start=req_start_iso,
					period_end=req_end_iso,
					data_source="era5",
				)
				records.pre1940_days_fetched = 0
				records.pre1940_unavailable = True
				records.pre1940_unavailable_detail = ghcn_unavailable_detail
				records.station_id = ""
				records.station_name = ""
				records.station_distance_km = None
		else:
			era5_payload = self._fetch_extreme_era5_payload(
				latitude=latitude,
				longitude=longitude,
				start_dt=req_start_dt,
				end_dt=req_end_dt,
				timezone=timezone,
			)
			records = extract_extreme_records_from_archive(
				payload=era5_payload,
				location_name=location_name,
				latitude=latitude,
				longitude=longitude,
				period_start=req_start_iso,
				period_end=req_end_iso,
				data_source="era5",
			)

		if extreme_cache is not None:
			try:
				extreme_cache.put(latitude, longitude, records, source=source_mode)
			except Exception:
				pass
		if include_top_causes:
			records = self.populate_extreme_record_causes(
				records,
				timezone=timezone,
				extreme_cache=extreme_cache,
				cache_source=source_mode,
			)
		return records

	def fetch_radar_nowcast(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		timezone: str = "auto",
		radius_km: float = 40.0,
		force_refresh: bool = False,
	) -> Any:
		"""Fetches 9-point directional radar ring (Center + 8 compass sectors at ~40 km) in one API call."""
		from .radar_nowcast import (
			RADAR_HOURLY_VARIABLES,
			RADAR_MINUTELY_VARIABLES,
			compute_radar_ring_coordinates,
			parse_and_analyze_radar_payload,
		)

		cache_key = f"radar:{round(float(radius_km), 1)}"
		if not force_refresh:
			cached = self.radar_cache.get(latitude, longitude, cache_key)
			if cached is not None:
				cached.location_name = location_name  # type: ignore[attr-defined]
				return cached

		ring = compute_radar_ring_coordinates(latitude, longitude, radius_km=radius_km)
		lats = ",".join(str(pt[2]) for pt in ring)
		lons = ",".join(str(pt[3]) for pt in ring)

		params: Dict[str, Any] = {
			"latitude": lats,
			"longitude": lons,
			"minutely_15": RADAR_MINUTELY_VARIABLES,
			"hourly": RADAR_HOURLY_VARIABLES,
			"wind_speed_unit": "kmh",
			"precipitation_unit": "mm",
			"timezone": timezone or "auto",
			"forecast_days": 1,
		}
		try:
			raw = self._get_json_raw(FORECAST_API_URL, params, timeout_override=20.0)
		except WeatherApiError as exc:
			if exc.kind in ("http", "api") and "minutely_15" in str(exc).lower():
				fb = dict(params)
				fb.pop("minutely_15", None)
				raw = self._get_json_raw(FORECAST_API_URL, fb, timeout_override=20.0)
			else:
				raise

		if isinstance(raw, dict):
			raw = [raw]
		if not isinstance(raw, list) or len(raw) < 9:
			raise WeatherApiError("Incomplete 8-direction radar response from Open-Meteo.", kind="parse")

		report = parse_and_analyze_radar_payload(
			raw_list=raw,
			location_name=location_name,
			latitude=latitude,
			longitude=longitude,
			radius_km=radius_km,
		)
		self.radar_cache.set(latitude, longitude, cache_key, report)  # type: ignore[arg-type]
		return report
