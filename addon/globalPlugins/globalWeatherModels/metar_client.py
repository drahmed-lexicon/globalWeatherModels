# -*- coding: utf-8 -*-
"""Live airport METAR ground-truth client via AviationWeather.gov (`metar_client.py`).

Fetches real-time measured airport observations (free, no API key) by bounding box or ICAO code,
decodes flight category (VFR/MVFR/IFR/LIFR), converts aviation units, and compares measured
airport temperature against the active global NWP model forecast.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone
import html
import json
import math
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.error
import urllib.parse
import urllib.request

from .addon_meta import ADDON_VERSION
from .weather_data import (
	UnitPreferences,
	_build_copy_script_and_button,
	degrees_to_compass,
	format_pressure,
	format_temp,
	format_visibility,
	format_wind_speed,
	get_model_label,
	get_translator,
)

METAR_API_URL = "https://aviationweather.gov/api/data/metar"
USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"
_EARTH_RADIUS_KM = 6371.0088

FLIGHT_CAT_LABELS: Dict[str, Tuple[str, str]] = {
	"VFR": ("طيران بصري صافٍ (VFR)", "Visual Flight Rules — Clear (VFR)"),
	"MVFR": ("طيران بصري هامشي (MVFR)", "Marginal Visual Flight Rules (MVFR)"),
	"IFR": ("طيران آلي — رؤية/سحب منخفضة (IFR)", "Instrument Flight Rules — Low ceiling/visibility (IFR)"),
	"LIFR": ("طيران آلي منخفض جدًا — رؤية محدودة جدًا (LIFR)", "Low Instrument Flight Rules — Very restricted visibility (LIFR)"),
}


class MetarApiError(Exception):
	"""Raised when live METAR retrieval fails or no airport station is found."""


@dataclass
class MetarObservation:
	icao_id: str
	station_name: str
	latitude: float
	longitude: float
	distance_km: Optional[float] = None
	obs_time_iso: str = ""
	raw_metar: str = ""
	temp_c: Optional[float] = None
	dewpoint_c: Optional[float] = None
	wind_dir_deg: Optional[float] = None
	wind_speed_kmh: Optional[float] = None
	wind_gust_kmh: Optional[float] = None
	altimeter_hpa: Optional[float] = None
	visibility_km: Optional[float] = None
	flight_category: str = ""
	clouds_summary: str = ""


@dataclass
class MetarComparisonReport:
	location_name: str
	observation: MetarObservation
	model_id: str = ""
	model_temp_c: Optional[float] = None

	@property
	def temp_diff_c(self) -> Optional[float]:
		if self.observation.temp_c is None or self.model_temp_c is None:
			return None
		return round(self.observation.temp_c - self.model_temp_c, 1)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
	p1, p2 = math.radians(lat1), math.radians(lat2)
	dp = math.radians(lat2 - lat1)
	dl = math.radians(lon2 - lon1)
	a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
	return _EARTH_RADIUS_KM * 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _to_float(val: Any) -> Optional[float]:
	if val is None or isinstance(val, bool):
		return None
	try:
		return float(val)
	except (TypeError, ValueError):
		return None


def _parse_visibility_km(raw_vis: Any) -> Optional[float]:
	if raw_vis is None:
		return None
	s = str(raw_vis).strip().upper()
	if not s:
		return None
	if s.endswith("+"):
		s = s[:-1].strip()
	val = _to_float(s)
	if val is None:
		return None
	return round(val * 1.60934, 1)


def _parse_obs_time(item: Dict[str, Any]) -> str:
	rep_time = item.get("reportTime") or item.get("receiptTime")
	if isinstance(rep_time, str) and rep_time.strip():
		return rep_time.strip()
	obs_epoch = _to_float(item.get("obsTime"))
	if obs_epoch is not None:
		try:
			return datetime.fromtimestamp(obs_epoch, tz=dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
		except Exception:
			pass
	return ""


def _parse_clouds_summary(clouds: Any) -> str:
	if not isinstance(clouds, list) or not clouds:
		return ""
	parts: List[str] = []
	for layer in clouds[:3]:
		if not isinstance(layer, dict):
			continue
		cov = str(layer.get("cover") or "").strip().upper()
		base = _to_float(layer.get("base"))
		if cov:
			parts.append(f"{cov}@{int(base)}ft" if base is not None else cov)
	return ", ".join(parts)


def parse_metar_entry(
	item: Dict[str, Any],
	ref_lat: Optional[float] = None,
	ref_lon: Optional[float] = None,
) -> Optional[MetarObservation]:
	if not isinstance(item, dict):
		return None
	icao = str(item.get("icaoId") or item.get("stationId") or "").strip().upper()
	lat = _to_float(item.get("lat"))
	lon = _to_float(item.get("lon"))
	if not icao or lat is None or lon is None:
		return None

	dist_km: Optional[float] = None
	if ref_lat is not None and ref_lon is not None:
		dist_km = round(_haversine_km(ref_lat, ref_lon, lat, lon), 1)

	wdir_raw = item.get("wdir")
	wdir = None if str(wdir_raw or "").strip().upper() == "VRB" else _to_float(wdir_raw)
	wspd_kt = _to_float(item.get("wspd"))
	wgst_kt = _to_float(item.get("wgst"))
	altim_raw = _to_float(item.get("altim"))
	altim_hpa = None
	if altim_raw is not None:
		altim_hpa = round(altim_raw * 33.8639, 1) if altim_raw < 100.0 else round(altim_raw, 1)

	return MetarObservation(
		icao_id=icao,
		station_name=str(item.get("name") or icao).strip(),
		latitude=lat,
		longitude=lon,
		distance_km=dist_km,
		obs_time_iso=_parse_obs_time(item),
		raw_metar=str(item.get("rawOb") or "").strip(),
		temp_c=_to_float(item.get("temp")),
		dewpoint_c=_to_float(item.get("dewp")),
		wind_dir_deg=wdir,
		wind_speed_kmh=round(wspd_kt * 1.852, 1) if wspd_kt is not None else None,
		wind_gust_kmh=round(wgst_kt * 1.852, 1) if wgst_kt is not None else None,
		altimeter_hpa=altim_hpa,
		visibility_km=_parse_visibility_km(item.get("visib")),
		flight_category=str(item.get("fltCat") or "").strip().upper(),
		clouds_summary=_parse_clouds_summary(item.get("clouds")),
	)


class MetarClient:
	"""Fetches live METAR observations from AviationWeather.gov with 5-minute caching."""

	def __init__(
		self,
		timeout: float = 15.0,
		cache_ttl_seconds: float = 300.0,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
	) -> None:
		self._timeout = float(timeout)
		self._ttl = float(cache_ttl_seconds)
		self._urlopen = urlopen_fn
		self._cache: Dict[str, Tuple[float, MetarObservation]] = {}

	def _get_json(self, params: Dict[str, str]) -> List[Dict[str, Any]]:
		url = f"{METAR_API_URL}?{urllib.parse.urlencode(params)}"
		req = urllib.request.Request(
			url,
			headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
		)
		try:
			with self._urlopen(req, timeout=self._timeout) as resp:
				raw = resp.read().decode("utf-8", errors="replace").strip()
		except urllib.error.HTTPError as exc:
			code = exc.code
			try:
				exc.close()
			except Exception:
				pass
			if code == 204:
				return []
			raise MetarApiError(f"AviationWeather HTTP {code}") from exc
		except Exception as exc:
			raise MetarApiError(f"Unable to reach AviationWeather METAR service: {exc}") from exc

		if not raw:
			return []
		try:
			parsed = json.loads(raw)
		except Exception as exc:
			raise MetarApiError(f"Invalid METAR JSON payload: {exc}") from exc
		return parsed if isinstance(parsed, list) else []

	def fetch_nearest_metar(
		self,
		latitude: float,
		longitude: float,
		radius_deg: float = 1.5,
		force_refresh: bool = False,
	) -> MetarObservation:
		key = f"bbox:{round(latitude, 2)}:{round(longitude, 2)}:{radius_deg}"
		now = time.monotonic()
		if not force_refresh and key in self._cache:
			ts, cached = self._cache[key]
			if now - ts <= self._ttl:
				return cached

		lat0, lon0 = float(latitude), float(longitude)
		d = max(0.5, float(radius_deg))
		min_lat = max(-90.0, lat0 - d)
		max_lat = min(90.0, lat0 + d)
		min_lon = max(-180.0, lon0 - d)
		max_lon = min(180.0, lon0 + d)
		entries = self._get_json(
			{
				"bbox": f"{min_lat:.4f},{min_lon:.4f},{max_lat:.4f},{max_lon:.4f}",
				"format": "json",
			}
		)
		parsed: List[MetarObservation] = []
		for item in entries:
			obs = parse_metar_entry(item, ref_lat=lat0, ref_lon=lon0)
			if obs is not None:
				parsed.append(obs)
		if not parsed:
			raise MetarApiError("No live airport METAR station found near this location.")
		parsed.sort(key=lambda o: (o.distance_km if o.distance_km is not None else 99999.0))
		nearest = parsed[0]
		self._cache[key] = (now, nearest)
		return nearest

	def fetch_metar_by_icao(
		self,
		icao_code: str,
		ref_lat: Optional[float] = None,
		ref_lon: Optional[float] = None,
		force_refresh: bool = False,
	) -> MetarObservation:
		code = (icao_code or "").strip().upper()
		if len(code) < 3 or len(code) > 5 or not code.isalnum():
			raise MetarApiError(f"Invalid ICAO airport code: {icao_code}")
		key = f"icao:{code}"
		now = time.monotonic()
		if not force_refresh and key in self._cache:
			ts, cached = self._cache[key]
			if now - ts <= self._ttl:
				return cached

		entries = self._get_json({"ids": code, "format": "json"})
		for item in entries:
			obs = parse_metar_entry(item, ref_lat=ref_lat, ref_lon=ref_lon)
			if obs is not None:
				self._cache[key] = (now, obs)
				return obs
		raise MetarApiError(f"No live METAR observation found for airport {code}.")


def describe_flight_category(flt_cat: str, lang: str = "ar") -> str:
	pair = FLIGHT_CAT_LABELS.get((flt_cat or "").upper())
	if pair is None:
		return flt_cat or ("غير محدد" if lang == "ar" else "Unknown")
	return pair[0] if lang == "ar" else pair[1]


def format_metar_spoken_summary(
	comp: MetarComparisonReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	obs = comp.observation
	temp_s = format_temp(obs.temp_c, units, tr)
	dist_s = f" ({obs.distance_km:.1f} {'كم' if lang == 'ar' else 'km'})" if obs.distance_km is not None else ""
	diff = comp.temp_diff_c
	if lang == "ar":
		diff_part = ""
		if diff is not None:
			sign = "+" if diff > 0 else ""
			diff_part = f" الفارق عن النموذج النشط: {sign}{diff:.1f} درجة مئوية."
		return f"الرصد الحي من مطار {obs.station_name} ({obs.icao_id}){dist_s}: الحرارة المقاسة {temp_s}.{diff_part}"
	diff_en = ""
	if diff is not None:
		sign = "+" if diff > 0 else ""
		diff_en = f" Difference vs active model: {sign}{diff:.1f}°C."
	return f"Live airport METAR from {obs.station_name} ({obs.icao_id}){dist_s}: measured temperature {temp_s}.{diff_en}"


def format_metar_text(
	comp: MetarComparisonReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	obs = comp.observation
	title = (
		f"الرصد الحي من أقرب مطار (METAR) — {comp.location_name}"
		if lang == "ar"
		else f"Live Airport METAR Ground Truth — {comp.location_name}"
	)
	lines = [
		f"=== {title} ===",
		f"{'المطار' if lang == 'ar' else 'Airport'}: {obs.station_name} ({obs.icao_id})",
	]
	if obs.distance_km is not None:
		lines.append(f"{'البُعد عن المدينة' if lang == 'ar' else 'Distance'}: {obs.distance_km:.1f} {'كم' if lang == 'ar' else 'km'}")
	if obs.obs_time_iso:
		lines.append(f"{'وقت الرصد' if lang == 'ar' else 'Observation Time'}: {obs.obs_time_iso}")
	lines.append(f"{'الحرارة المقاسة فعليًا' if lang == 'ar' else 'Measured Temperature'}: {format_temp(obs.temp_c, units, tr)}")
	if comp.model_temp_c is not None:
		m_lbl = get_model_label(comp.model_id, tr) if comp.model_id else ("النموذج النشط" if lang == "ar" else "Active Model")
		diff = comp.temp_diff_c
		sign = "+" if (diff is not None and diff > 0) else ""
		diff_s = f"{sign}{diff:.1f} °C" if diff is not None else "-"
		lines.append(
			f"{'حرارة النموذج النشط' if lang == 'ar' else 'Active Model Forecast'} ({m_lbl}): "
			f"{format_temp(comp.model_temp_c, units, tr)} | {'الفارق (المطار - النموذج)' if lang == 'ar' else 'Delta (Airport - Model)'}: {diff_s}"
		)
	lines.append(f"{tr('Dew Point')}: {format_temp(obs.dewpoint_c, units, tr)}")
	wind_dir = degrees_to_compass(obs.wind_dir_deg, tr) if obs.wind_dir_deg is not None else ("متغيرة" if lang == "ar" else "Variable")
	gust_part = f" | {tr('Wind Gusts')}: {format_wind_speed(obs.wind_gust_kmh, units, tr)}" if obs.wind_gust_kmh is not None else ""
	lines.append(f"{tr('Wind')}: {format_wind_speed(obs.wind_speed_kmh, units, tr)} ({wind_dir}){gust_part}")
	lines.append(f"{tr('Sea-Level Pressure')}: {format_pressure(obs.altimeter_hpa, units, tr)}")
	vis_m = obs.visibility_km * 1000.0 if obs.visibility_km is not None else None
	lines.append(f"{tr('Visibility')}: {format_visibility(vis_m, tr)}")
	lines.append(f"{'حالة الطيران' if lang == 'ar' else 'Flight Category'}: {describe_flight_category(obs.flight_category, lang)}")
	if obs.clouds_summary:
		lines.append(f"{'طبقات السحب' if lang == 'ar' else 'Cloud Layers'}: {obs.clouds_summary}")
	if obs.raw_metar:
		lines.append(f"METAR: {obs.raw_metar}")
	return "\n".join(lines)


def format_metar_html(
	comp: MetarComparisonReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	obs = comp.observation
	e = html.escape
	direction = "rtl" if lang == "ar" else "ltr"
	plain = format_metar_text(comp, units, lang_preference)
	spoken = format_metar_spoken_summary(comp, units, lang_preference)
	title = (
		f"الرصد الحي من أقرب مطار (METAR) — {comp.location_name}"
		if lang == "ar"
		else f"Live Airport METAR Ground Truth — {comp.location_name}"
	)
	vis_m = obs.visibility_km * 1000.0 if obs.visibility_km is not None else None
	wind_dir = degrees_to_compass(obs.wind_dir_deg, tr) if obs.wind_dir_deg is not None else ("متغيرة" if lang == "ar" else "Variable")
	rows: List[Tuple[str, str]] = [
		("المطار (ICAO)" if lang == "ar" else "Airport (ICAO)", f"{obs.station_name} ({obs.icao_id})"),
		("البُعد عن المدينة" if lang == "ar" else "Distance", f"{obs.distance_km:.1f} {'كم' if lang == 'ar' else 'km'}" if obs.distance_km is not None else "-"),
		("وقت الرصد" if lang == "ar" else "Observation Time", obs.obs_time_iso or "-"),
		("الحرارة المقاسة فعليًا" if lang == "ar" else "Measured Temperature", format_temp(obs.temp_c, units, tr)),
	]
	if comp.model_temp_c is not None:
		m_lbl = get_model_label(comp.model_id, tr) if comp.model_id else ("النموذج النشط" if lang == "ar" else "Active Model")
		diff = comp.temp_diff_c
		sign = "+" if (diff is not None and diff > 0) else ""
		rows.append((f"{'حرارة النموذج' if lang == 'ar' else 'Model Forecast'} ({m_lbl})", format_temp(comp.model_temp_c, units, tr)))
		rows.append(("الفارق (المطار − النموذج)" if lang == "ar" else "Difference (Airport - Model)", f"{sign}{diff:.1f} °C" if diff is not None else "-"))
	rows.extend(
		[
			(tr("Dew Point"), format_temp(obs.dewpoint_c, units, tr)),
			(tr("Wind"), f"{format_wind_speed(obs.wind_speed_kmh, units, tr)} ({wind_dir})"),
			(tr("Wind Gusts"), format_wind_speed(obs.wind_gust_kmh, units, tr) if obs.wind_gust_kmh is not None else "-"),
			(tr("Sea-Level Pressure"), format_pressure(obs.altimeter_hpa, units, tr)),
			(tr("Visibility"), format_visibility(vis_m, tr)),
			("حالة الطيران" if lang == "ar" else "Flight Category", describe_flight_category(obs.flight_category, lang)),
		]
	)
	if obs.clouds_summary:
		rows.append(("طبقات السحب" if lang == "ar" else "Cloud Layers", obs.clouds_summary))
	if obs.raw_metar:
		rows.append(("رسالة METAR الخام" if lang == "ar" else "Raw METAR", obs.raw_metar))

	trs = "".join(f"<tr><th scope=\"row\">{e(k)}</th><td>{e(v)}</td></tr>" for k, v in rows)
	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{_build_copy_script_and_button(plain, tr)}"
		f"<p>{e(spoken)}</p>"
		f"<table border=\"1\"><caption>{e(title)}</caption>"
		f"<thead><tr><th scope=\"col\">{e(tr('Parameter'))}</th><th scope=\"col\">{e(tr('Value'))}</th></tr></thead>"
		f"<tbody>{trs}</tbody></table></body></html>"
	)
