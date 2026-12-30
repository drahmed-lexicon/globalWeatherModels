# -*- coding: utf-8 -*-
"""Regional & Country Broadcast Weather Bulletin (`regional_bulletin.py`).

Fetches all representative cities of a country or world region in ONE multi-coordinate Open-Meteo
Forecast HTTP call + ONE parallel Air Quality call (15-minute cache), runs deterministic synoptic
analysis (low/high pressure centers, thermal contrast, warnings, subregion grouping), and generates
either a Gemini AI broadcast script (with strict anti-fabrication rules) or a complete local
broadcast bulletin, plus semantic HTML with a screen-reader-friendly city table.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
import html
import json
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import urllib.error
import urllib.parse
import urllib.request

from .addon_meta import ADDON_VERSION
from .astronomy import format_hijri_date, gregorian_to_hijri
from .regional_gazetteer import RegionalCity, RegionalPreset
from .weather_data import (
	UnitPreferences,
	_build_copy_script_and_button,
	describe_wmo_code,
	format_pressure,
	format_temp,
	format_wind_speed,
	get_model_label,
	get_translator,
)

FORECAST_API_URL = "https://api.open-meteo.com/v1/forecast"
AIR_QUALITY_API_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"
DEFAULT_CACHE_TTL_SECONDS = 900.0  # 15 minutes
_THUNDER_CODES = frozenset({95, 96, 99})


class RegionalBulletinError(Exception):
	"""Raised when multi-coordinate regional weather retrieval fails."""


@dataclass
class CityWeatherSnapshot:
	city: RegionalCity
	temp_c: Optional[float] = None
	apparent_c: Optional[float] = None
	humidity_pct: Optional[float] = None
	weather_code: Optional[int] = None
	wind_speed_kmh: Optional[float] = None
	wind_gusts_kmh: Optional[float] = None
	wind_dir_deg: Optional[float] = None
	pressure_msl_hpa: Optional[float] = None
	cloud_cover_pct: Optional[float] = None
	visibility_m: Optional[float] = None
	today_max_c: Optional[float] = None
	today_min_c: Optional[float] = None
	today_precip_mm: Optional[float] = None
	today_precip_prob_pct: Optional[float] = None
	today_gust_max_kmh: Optional[float] = None
	today_wmo: Optional[int] = None
	tomorrow_max_c: Optional[float] = None
	tomorrow_min_c: Optional[float] = None
	tomorrow_precip_mm: Optional[float] = None
	tomorrow_precip_prob_pct: Optional[float] = None
	tomorrow_gust_max_kmh: Optional[float] = None
	tomorrow_wmo: Optional[int] = None
	dust_ugm3: Optional[float] = None
	pm10_ugm3: Optional[float] = None
	us_aqi: Optional[int] = None


@dataclass
class RegionalSynopticAnalysis:
	preset: RegionalPreset
	model_id: str
	period: str  # "today" | "tomorrow" | "today_tomorrow"
	cities: List[CityWeatherSnapshot] = field(default_factory=list)
	lowest_pressure_city: Optional[CityWeatherSnapshot] = None
	highest_pressure_city: Optional[CityWeatherSnapshot] = None
	hottest_city: Optional[CityWeatherSnapshot] = None
	coolest_city: Optional[CityWeatherSnapshot] = None
	north_south_delta_c: Optional[float] = None
	rain_warning_cities: List[str] = field(default_factory=list)
	thunder_warning_cities: List[str] = field(default_factory=list)
	wind_warning_cities: List[str] = field(default_factory=list)
	dust_warning_cities: List[str] = field(default_factory=list)
	fog_warning_cities: List[str] = field(default_factory=list)
	heat_cold_warning_cities: List[str] = field(default_factory=list)
	by_subregion: Dict[str, List[CityWeatherSnapshot]] = field(default_factory=dict)


def _to_f(val: Any) -> Optional[float]:
	if val is None or isinstance(val, bool):
		return None
	try:
		return float(val)
	except (TypeError, ValueError):
		return None


def _to_i(val: Any) -> Optional[int]:
	f = _to_f(val)
	return int(round(f)) if f is not None else None


def _idx(arr: Any, i: int) -> Any:
	if isinstance(arr, list) and 0 <= i < len(arr):
		return arr[i]
	return None


def parse_multi_coordinate_responses(
	preset: RegionalPreset,
	forecast_payload: Any,
	aq_payload: Any = None,
) -> List[CityWeatherSnapshot]:
	"""Normalizes Open-Meteo multi-coordinate JSON (list or single dict) into `CityWeatherSnapshot` list."""
	fc_list = forecast_payload if isinstance(forecast_payload, list) else ([forecast_payload] if isinstance(forecast_payload, dict) else [])
	aq_list = aq_payload if isinstance(aq_payload, list) else ([aq_payload] if isinstance(aq_payload, dict) else [])

	snapshots: List[CityWeatherSnapshot] = []
	for i, city in enumerate(preset.cities):
		fc = fc_list[i] if i < len(fc_list) and isinstance(fc_list[i], dict) else {}
		aq = aq_list[i] if i < len(aq_list) and isinstance(aq_list[i], dict) else {}
		cur = fc.get("current") if isinstance(fc.get("current"), dict) else {}
		daily = fc.get("daily") if isinstance(fc.get("daily"), dict) else {}
		aq_cur = aq.get("current") if isinstance(aq.get("current"), dict) else {}

		snapshots.append(
			CityWeatherSnapshot(
				city=city,
				temp_c=_to_f(cur.get("temperature_2m")),
				apparent_c=_to_f(cur.get("apparent_temperature")),
				humidity_pct=_to_f(cur.get("relative_humidity_2m")),
				weather_code=_to_i(cur.get("weather_code")),
				wind_speed_kmh=_to_f(cur.get("wind_speed_10m")),
				wind_gusts_kmh=_to_f(cur.get("wind_gusts_10m")),
				wind_dir_deg=_to_f(cur.get("wind_direction_10m")),
				pressure_msl_hpa=_to_f(cur.get("pressure_msl")),
				cloud_cover_pct=_to_f(cur.get("cloud_cover")),
				visibility_m=_to_f(cur.get("visibility")),
				today_max_c=_to_f(_idx(daily.get("temperature_2m_max"), 0)),
				today_min_c=_to_f(_idx(daily.get("temperature_2m_min"), 0)),
				today_precip_mm=_to_f(_idx(daily.get("precipitation_sum"), 0)),
				today_precip_prob_pct=_to_f(_idx(daily.get("precipitation_probability_max"), 0)),
				today_gust_max_kmh=_to_f(_idx(daily.get("wind_gusts_10m_max"), 0)),
				today_wmo=_to_i(_idx(daily.get("weather_code"), 0)),
				tomorrow_max_c=_to_f(_idx(daily.get("temperature_2m_max"), 1)),
				tomorrow_min_c=_to_f(_idx(daily.get("temperature_2m_min"), 1)),
				tomorrow_precip_mm=_to_f(_idx(daily.get("precipitation_sum"), 1)),
				tomorrow_precip_prob_pct=_to_f(_idx(daily.get("precipitation_probability_max"), 1)),
				tomorrow_gust_max_kmh=_to_f(_idx(daily.get("wind_gusts_10m_max"), 1)),
				tomorrow_wmo=_to_i(_idx(daily.get("weather_code"), 1)),
				dust_ugm3=_to_f(aq_cur.get("dust")),
				pm10_ugm3=_to_f(aq_cur.get("pm10")),
				us_aqi=_to_i(aq_cur.get("us_aqi")),
			)
		)
	return snapshots


def analyze_regional_synoptics(
	preset: RegionalPreset,
	snapshots: Sequence[CityWeatherSnapshot],
	model_id: str = "best_match",
	period: str = "today_tomorrow",
	lang: str = "ar",
) -> RegionalSynopticAnalysis:
	"""Extracts verified synoptic features (pressure centers, thermal contrast, warnings, subregions)."""
	cities = list(snapshots)
	with_p = [c for c in cities if c.pressure_msl_hpa is not None]
	low_p = min(with_p, key=lambda c: c.pressure_msl_hpa) if with_p else None  # type: ignore[arg-type]
	high_p = max(with_p, key=lambda c: c.pressure_msl_hpa) if with_p else None  # type: ignore[arg-type]

	def _target_high(c: CityWeatherSnapshot) -> Optional[float]:
		if period == "tomorrow" and c.tomorrow_max_c is not None:
			return c.tomorrow_max_c
		return c.today_max_c if c.today_max_c is not None else c.temp_c

	with_t = [c for c in cities if _target_high(c) is not None]
	hottest = max(with_t, key=lambda c: _target_high(c)) if with_t else None  # type: ignore[arg-type]
	coolest = min(with_t, key=lambda c: _target_high(c)) if with_t else None  # type: ignore[arg-type]

	ns_delta: Optional[float] = None
	if len(with_t) >= 2:
		north = max(with_t, key=lambda c: c.city.latitude)
		south = min(with_t, key=lambda c: c.city.latitude)
		nt = _target_high(north)
		st = _target_high(south)
		if nt is not None and st is not None:
			ns_delta = round(st - nt, 1)

	rain_w, thunder_w, wind_w, dust_w, fog_w, ext_w = [], [], [], [], [], []
	by_sub: Dict[str, List[CityWeatherSnapshot]] = {}

	for c in cities:
		cname = c.city.name_ar if lang == "ar" else c.city.name_en
		sub = c.city.subregion_ar if lang == "ar" else c.city.subregion_en
		by_sub.setdefault(sub, []).append(c)

		pr = c.tomorrow_precip_mm if period == "tomorrow" else c.today_precip_mm
		pr_p = c.tomorrow_precip_prob_pct if period == "tomorrow" else c.today_precip_prob_pct
		wmo = c.tomorrow_wmo if period == "tomorrow" else (c.today_wmo if c.today_wmo is not None else c.weather_code)
		gust = max(filter(None, [c.wind_gusts_kmh, c.today_gust_max_kmh if period != "tomorrow" else c.tomorrow_gust_max_kmh]), default=None)
		tmax = _target_high(c)
		tmin = c.tomorrow_min_c if period == "tomorrow" else c.today_min_c

		if (pr is not None and pr >= 5.0) or (pr_p is not None and pr_p >= 60.0):
			rain_w.append(cname)
		if wmo in _THUNDER_CODES or c.weather_code in _THUNDER_CODES:
			thunder_w.append(cname)
		if gust is not None and gust >= 45.0:
			wind_w.append(cname)
		if c.dust_ugm3 is not None and c.dust_ugm3 >= 100.0:
			dust_w.append(cname)
		if c.visibility_m is not None and c.visibility_m < 2000.0:
			fog_w.append(cname)
		if (tmax is not None and tmax >= 40.0) or (tmin is not None and tmin <= 5.0):
			ext_w.append(cname)

	return RegionalSynopticAnalysis(
		preset=preset,
		model_id=model_id,
		period=period,
		cities=cities,
		lowest_pressure_city=low_p,
		highest_pressure_city=high_p,
		hottest_city=hottest,
		coolest_city=coolest,
		north_south_delta_c=ns_delta,
		rain_warning_cities=rain_w,
		thunder_warning_cities=thunder_w,
		wind_warning_cities=wind_w,
		dust_warning_cities=dust_w,
		fog_warning_cities=fog_w,
		heat_cold_warning_cities=ext_w,
		by_subregion=by_sub,
	)


class RegionalBulletinClient:
	"""Fetches multi-coordinate Forecast + Air Quality in parallel with a 15-minute memory cache."""

	def __init__(
		self,
		timeout: float = 18.0,
		cache_ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
	) -> None:
		self._timeout = float(timeout)
		self._ttl = float(cache_ttl_seconds)
		self._urlopen = urlopen_fn
		self._cache: Dict[str, Tuple[float, List[CityWeatherSnapshot]]] = {}

	def _get_json(self, url: str) -> Any:
		req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
		with self._urlopen(req, timeout=self._timeout) as resp:
			return json.loads(resp.read().decode("utf-8", errors="replace"))

	def fetch_regional_snapshots(
		self,
		preset: RegionalPreset,
		model_id: str = "best_match",
		force_refresh: bool = False,
	) -> List[CityWeatherSnapshot]:
		key = f"{preset.id}:{model_id}"
		now = time.monotonic()
		if not force_refresh and key in self._cache:
			ts, cached = self._cache[key]
			if now - ts <= self._ttl:
				return cached

		lats = ",".join(f"{c.latitude:.4f}" for c in preset.cities)
		lons = ",".join(f"{c.longitude:.4f}" for c in preset.cities)

		fc_params: Dict[str, str] = {
			"latitude": lats,
			"longitude": lons,
			"current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,wind_gusts_10m,wind_direction_10m,pressure_msl,cloud_cover,visibility",
			"daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,wind_gusts_10m_max,weather_code",
			"forecast_days": "2",
			"timezone": "auto",
		}
		if model_id and model_id != "best_match":
			fc_params["models"] = model_id

		aq_params = {
			"latitude": lats,
			"longitude": lons,
			"current": "dust,pm10,us_aqi",
			"timezone": "auto",
		}

		fc_url = f"{FORECAST_API_URL}?{urllib.parse.urlencode(fc_params)}"
		aq_url = f"{AIR_QUALITY_API_URL}?{urllib.parse.urlencode(aq_params)}"

		# Minimal fallback parameter set in case a specific NWP model rejects optional fields (HTTP 400)
		fc_minimal_params: Dict[str, str] = {
			"latitude": lats,
			"longitude": lons,
			"current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m,wind_gusts_10m,wind_direction_10m,pressure_msl",
			"daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,weather_code",
			"forecast_days": "2",
			"timezone": "auto",
		}
		if model_id and model_id != "best_match":
			fc_minimal_params["models"] = model_id
		fc_minimal_url = f"{FORECAST_API_URL}?{urllib.parse.urlencode(fc_minimal_params)}"

		fc_payload: Any = None
		aq_payload: Any = None
		with ThreadPoolExecutor(max_workers=2) as pool:
			f_fc = pool.submit(self._get_json, fc_url)
			f_aq = pool.submit(self._get_json, aq_url)
			try:
				fc_payload = f_fc.result()
			except urllib.error.HTTPError as exc:
				if exc.code == 400:
					try:
						from logHandler import log as _nvda_log  # type: ignore

						_nvda_log.warning(
							f"GlobalWeatherModels: Open-Meteo regional HTTP 400 for model '{model_id}'; retrying with minimal core fields."
						)
					except Exception:
						pass
					try:
						fc_payload = self._get_json(fc_minimal_url)
					except Exception as retry_exc:
						raise RegionalBulletinError(f"Unable to fetch regional forecast: {retry_exc}") from retry_exc
				else:
					raise RegionalBulletinError(f"Unable to fetch regional forecast: {exc}") from exc
			except Exception as exc:
				raise RegionalBulletinError(f"Unable to fetch regional forecast: {exc}") from exc
			try:
				aq_payload = f_aq.result()
			except Exception:
				aq_payload = None

		snaps = parse_multi_coordinate_responses(preset, fc_payload, aq_payload)
		self._cache[key] = (now, snaps)
		return snaps

	def fetch_regional_analysis(
		self,
		preset: RegionalPreset,
		model_id: str = "best_match",
		period: str = "today_tomorrow",
		force_refresh: bool = False,
		lang_preference: str = "auto",
	) -> RegionalSynopticAnalysis:
		"""Fetches (or reuses cached) multi-coordinate snapshots and returns `RegionalSynopticAnalysis`."""
		_tr, lang = get_translator(lang_preference)
		snaps = self.fetch_regional_snapshots(
			preset=preset,
			model_id=model_id,
			force_refresh=force_refresh,
		)
		return analyze_regional_synoptics(
			preset=preset,
			snapshots=snaps,
			model_id=model_id,
			period=period,
			lang=lang,
		)


def build_local_regional_bulletin(
	analysis: RegionalSynopticAnalysis,
	units: UnitPreferences,
	lang_preference: str = "auto",
	ai_fallback_note: bool = False,
	target_dt: Optional[datetime] = None,
) -> str:
	"""Generates a complete broadcast-style national/regional bulletin locally without AI."""
	tr, lang = get_translator(lang_preference)
	dt = target_dt or datetime.now()
	g_date = dt.strftime("%Y-%m-%d")
	hijri = format_hijri_date(gregorian_to_hijri(dt.date()), lang=lang, include_note=False)
	region_name = analysis.preset.name_ar if lang == "ar" else analysis.preset.name_en
	model_lbl = get_model_label(analysis.model_id, tr)

	def _city_name(c: CityWeatherSnapshot) -> str:
		return c.city.name_ar if lang == "ar" else c.city.name_en

	sections: List[str] = []
	if ai_fallback_note:
		sections.append(
			"ملاحظة: تعذّر الاتصال بـ Gemini AI، تم إعداد النشرة الإقليمية محليًا بالكامل من البيانات الموثّقة."
			if lang == "ar"
			else "Note: Gemini AI was unavailable; this regional bulletin was compiled locally from verified data."
		)

	# 1. Opening & Dominant Pressure Systems
	if lang == "ar":
		p_txt = ""
		if analysis.lowest_pressure_city and analysis.highest_pressure_city:
			lp = analysis.lowest_pressure_city
			hp = analysis.highest_pressure_city
			p_txt = (
				f" يسجل أدنى ضغط جوي في {_city_name(lp)} ({format_pressure(lp.pressure_msl_hpa, units, tr)}) "
				f"مقابل أعلى ضغط في {_city_name(hp)} ({format_pressure(hp.pressure_msl_hpa, units, tr)})."
			)
		t_txt = ""
		if analysis.hottest_city and analysis.coolest_city:
			hc = analysis.hottest_city
			cc = analysis.coolest_city
			h_val = hc.tomorrow_max_c if analysis.period == "tomorrow" else (hc.today_max_c or hc.temp_c)
			c_val = cc.tomorrow_max_c if analysis.period == "tomorrow" else (cc.today_max_c or cc.temp_c)
			t_txt = (
				f" وتسجل أعلى عظمى في {_city_name(hc)} ({format_temp(h_val, units, tr)}) "
				f"وأبردها في {_city_name(cc)} ({format_temp(c_val, units, tr)})."
			)
		sections.append(
			f"نشرة الأحوال الجوية الإخبارية الشاملة لـ {region_name} — {g_date} ({hijri})، "
			f"وفق مخرجات النموذج العالمي {model_lbl}.{p_txt}{t_txt}"
		)
	else:
		p_txt = ""
		if analysis.lowest_pressure_city and analysis.highest_pressure_city:
			lp = analysis.lowest_pressure_city
			hp = analysis.highest_pressure_city
			p_txt = (
				f" Lowest sea-level pressure is over {_city_name(lp)} ({format_pressure(lp.pressure_msl_hpa, units, tr)}) "
				f"while highest pressure sits over {_city_name(hp)} ({format_pressure(hp.pressure_msl_hpa, units, tr)})."
			)
		sections.append(
			f"National & Regional Broadcast Weather Bulletin for {region_name} — {g_date} ({hijri}), "
			f"powered by {model_lbl}.{p_txt}"
		)

	# 2. Subregion Breakdown
	sub_lines: List[str] = []
	for sub_name, sub_cities in analysis.by_subregion.items():
		descs = []
		for c in sub_cities:
			hi = c.tomorrow_max_c if analysis.period == "tomorrow" else c.today_max_c
			lo = c.tomorrow_min_c if analysis.period == "tomorrow" else c.today_min_c
			wmo = c.tomorrow_wmo if analysis.period == "tomorrow" else (c.today_wmo if c.today_wmo is not None else c.weather_code)
			cond = describe_wmo_code(wmo, tr)
			descs.append(
				f"{_city_name(c)} ({cond}، {format_temp(hi, units, tr)} / {format_temp(lo, units, tr)})"
				if lang == "ar"
				else f"{_city_name(c)} ({cond}, {format_temp(hi, units, tr)} / {format_temp(lo, units, tr)})"
			)
		sub_lines.append(f"- {sub_name}: " + ("؛ ".join(descs) if lang == "ar" else "; ".join(descs)) + ".")
	sections.append(
		("التوزيع الجغرافي حسب الأقاليم والمناطق:\n" if lang == "ar" else "Regional Breakdown:\n")
		+ "\n".join(sub_lines)
	)

	# 3. Warnings
	warns: List[str] = []
	if analysis.thunder_warning_cities:
		warns.append(
			("عواصف رعدية محتملة في: " if lang == "ar" else "Thunderstorm risk: ")
			+ ", ".join(analysis.thunder_warning_cities)
		)
	if analysis.rain_warning_cities:
		warns.append(
			("فرص أمطار ملحوظة في: " if lang == "ar" else "Notable rainfall expected in: ")
			+ ", ".join(analysis.rain_warning_cities)
		)
	if analysis.wind_warning_cities:
		warns.append(
			("نشاط قوي للرياح والهبات في: " if lang == "ar" else "Strong wind gusts in: ")
			+ ", ".join(analysis.wind_warning_cities)
		)
	if analysis.dust_warning_cities:
		warns.append(
			("أتربة وغبار مثار في: " if lang == "ar" else "Elevated dust in: ")
			+ ", ".join(analysis.dust_warning_cities)
		)
	if analysis.fog_warning_cities:
		warns.append(
			("انخفاض مدى الرؤية أو ضباب في: " if lang == "ar" else "Low visibility / fog in: ")
			+ ", ".join(analysis.fog_warning_cities)
		)
	if warns:
		sections.append(
			("التحذيرات والتنبيهات الجوية:\n" if lang == "ar" else "Active Weather Warnings:\n")
			+ "\n".join(f"* {w}" for w in warns)
		)
	else:
		sections.append(
			"التحذيرات والتنبيهات الجوية: لا توجد تحذيرات جوية حادة مرصودة حاليًا عبر المدن الرئيسية."
			if lang == "ar"
			else "Active Weather Warnings: No severe meteorological hazards detected across major cities."
		)

	sections.append(
		"كانت هذه النشرة الجوية الشاملة من راصد نماذج الطقس العالمية. نتمنى لكم السلامة دائمًا."
		if lang == "ar"
		else "That concludes your regional weather bulletin from Global Weather Models. Stay safe."
	)
	return "\n\n".join(sections)


def generate_smart_regional_bulletin(
	analysis: RegionalSynopticAnalysis,
	units: UnitPreferences,
	lang_preference: str = "auto",
	ai_enabled: bool = False,
	api_key: str = "",
	ai_model: str = "gemini-3.8-flash",
	ai_generator_fn: Optional[Callable[..., str]] = None,
) -> Tuple[str, bool]:
	"""Returns `(bulletin_text, used_ai)` trying Gemini AI when enabled and falling back locally."""
	if ai_enabled and (api_key or "").strip():
		try:
			gen = ai_generator_fn
			if gen is None:
				from .ai_analyst import generate_regional_broadcast_via_gemini

				gen = generate_regional_broadcast_via_gemini
			text = gen(
				analysis=analysis,
				units=units,
				api_key=api_key.strip(),
				model=ai_model,
				lang_preference=lang_preference,
			)
			if text and text.strip():
				return text.strip(), True
		except Exception as exc:
			try:
				from logHandler import log as _nvda_log  # type: ignore

				_nvda_log.warning(
					f"GlobalWeatherModels: Gemini regional broadcast failed ({exc}); falling back locally."
				)
			except Exception:
				pass
			return (
				build_local_regional_bulletin(
					analysis, units, lang_preference=lang_preference, ai_fallback_note=True
				),
				False,
			)
	return build_local_regional_bulletin(analysis, units, lang_preference=lang_preference), False


def format_regional_bulletin_html(
	analysis: RegionalSynopticAnalysis,
	bulletin_text: str,
	units: UnitPreferences,
	lang_preference: str = "auto",
	used_ai: bool = False,
) -> str:
	"""Renders accessible HTML with headings, narrative paragraphs, and a navigable cities table."""
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	region_name = analysis.preset.name_ar if lang == "ar" else analysis.preset.name_en
	title = (
		f"النشرة الجوية الشاملة — {region_name}"
		if lang == "ar"
		else f"National & Regional Weather Bulletin — {region_name}"
	)
	badge = (
		("صياغة: Gemini AI من بيانات Open-Meteo الموثّقة" if used_ai else "صياغة محلية من بيانات Open-Meteo الموثّقة")
		if lang == "ar"
		else ("Composed by Gemini AI from verified Open-Meteo data" if used_ai else "Locally compiled from verified Open-Meteo data")
	)

	paras = "".join(
		f"<p>{e(p.strip()).replace(chr(10), '<br>')}</p>"
		for p in bulletin_text.split("\n\n")
		if p.strip()
	)

	rows = []
	for c in analysis.cities:
		cname = c.city.name_ar if lang == "ar" else c.city.name_en
		sub = c.city.subregion_ar if lang == "ar" else c.city.subregion_en
		hi = c.tomorrow_max_c if analysis.period == "tomorrow" else c.today_max_c
		lo = c.tomorrow_min_c if analysis.period == "tomorrow" else c.today_min_c
		wmo = c.tomorrow_wmo if analysis.period == "tomorrow" else (c.today_wmo if c.today_wmo is not None else c.weather_code)
		cond = describe_wmo_code(wmo, tr)
		dust_s = f"{c.dust_ugm3:.0f}" if c.dust_ugm3 is not None else "-"
		rows.append(
			"<tr>"
			f"<th scope=\"row\">{e(cname)}</th>"
			f"<td>{e(sub)}</td>"
			f"<td>{e(cond)}</td>"
			f"<td>{e(format_temp(hi, units, tr))}</td>"
			f"<td>{e(format_temp(lo, units, tr))}</td>"
			f"<td>{e(format_wind_speed(c.wind_speed_kmh, units, tr))}</td>"
			f"<td>{e(format_pressure(c.pressure_msl_hpa, units, tr))}</td>"
			f"<td>{e(dust_s)}</td>"
			"</tr>"
		)

	headers = (
		("المدينة", "الإقليم الفرعي", "الحالة الجوية", "العظمى", "الصغرى", "الرياح", "الضغط", "الغبار (µg/m³)")
		if lang == "ar"
		else ("City", "Subregion", "Condition", "High", "Low", "Wind", "Pressure", "Dust (µg/m³)")
	)
	ths = "".join(f"<th scope=\"col\">{e(h)}</th>" for h in headers)
	table_heading = "جدول درجات الحرارة والطقس لأبرز المدن" if lang == "ar" else "Major Cities Weather & Temperature Table"

	body = (
		f"<h1>{e(title)}</h1>"
		f"<p><em>{e(badge)}</em></p>"
		f"{_build_copy_script_and_button(bulletin_text, tr)}"
		f"<h2>{'نص النشرة الإخبارية' if lang == 'ar' else 'Broadcast Bulletin'}</h2>"
		f"{paras}"
		f"<h2>{e(table_heading)}</h2>"
		f"<table border=\"1\"><caption>{e(table_heading)}</caption>"
		f"<thead><tr>{ths}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
	)
	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>{body}</body></html>"
	)
