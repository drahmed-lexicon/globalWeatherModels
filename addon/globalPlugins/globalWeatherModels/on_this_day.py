# -*- coding: utf-8 -*-
"""'On This Day' historical comparison (`on_this_day.py`) via Open-Meteo ERA5 (v3.2.0).

Compares today's calendar date (`MM-DD`) against 1 year ago, 10 years ago, and 50 years ago
in parallel HTTP calls with permanent per-day caching keyed by `(city_key, MM-DD, current_year)`.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import date
import html
import json
import os
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.parse
import urllib.request

from .addon_meta import ADDON_VERSION
from .weather_data import (
	UnitPreferences,
	_build_copy_script_and_button,
	describe_wmo_code,
	format_precip,
	format_temp,
	get_translator,
)

ERA5_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"
DEFAULT_YEAR_OFFSETS: Tuple[int, ...] = (1, 10, 50)
CACHE_FILENAME = "on_this_day_cache.json"


class OnThisDayError(Exception):
	"""Raised when 'On This Day' historical lookup fails completely."""


@dataclass
class HistoricalYearSnapshot:
	years_ago: int
	target_date: str
	temp_max_c: Optional[float] = None
	temp_min_c: Optional[float] = None
	precip_mm: Optional[float] = None
	weather_code: Optional[int] = None

	def to_dict(self) -> Dict[str, Any]:
		return asdict(self)

	@classmethod
	def from_dict(cls, data: Dict[str, Any]) -> "HistoricalYearSnapshot":
		return cls(
			years_ago=int(data.get("years_ago") or 0),
			target_date=str(data.get("target_date") or ""),
			temp_max_c=data.get("temp_max_c"),
			temp_min_c=data.get("temp_min_c"),
			precip_mm=data.get("precip_mm"),
			weather_code=data.get("weather_code"),
		)


@dataclass
class OnThisDayReport:
	location_name: str
	latitude: float
	longitude: float
	month_day: str  # "MM-DD"
	reference_year: int
	today_max_c: Optional[float] = None
	today_min_c: Optional[float] = None
	snapshots: List[HistoricalYearSnapshot] = field(default_factory=list)

	def to_dict(self) -> Dict[str, Any]:
		return {
			"location_name": self.location_name,
			"latitude": self.latitude,
			"longitude": self.longitude,
			"month_day": self.month_day,
			"reference_year": self.reference_year,
			"today_max_c": self.today_max_c,
			"today_min_c": self.today_min_c,
			"snapshots": [s.to_dict() for s in self.snapshots],
		}

	@classmethod
	def from_dict(cls, data: Dict[str, Any]) -> "OnThisDayReport":
		return cls(
			location_name=str(data.get("location_name") or ""),
			latitude=float(data.get("latitude") or 0.0),
			longitude=float(data.get("longitude") or 0.0),
			month_day=str(data.get("month_day") or ""),
			reference_year=int(data.get("reference_year") or 0),
			today_max_c=data.get("today_max_c"),
			today_min_c=data.get("today_min_c"),
			snapshots=[
				HistoricalYearSnapshot.from_dict(item)
				for item in (data.get("snapshots") or [])
				if isinstance(item, dict)
			],
		)


def make_on_this_day_cache_key(latitude: float, longitude: float, month_day: str, ref_year: int) -> str:
	city_key = f"{round(float(latitude), 2):.2f},{round(float(longitude), 2):.2f}"
	return f"{city_key}|{month_day}|{int(ref_year)}"


def _safe_historical_date(ref_date: date, years_ago: int) -> date:
	target_year = max(1940, ref_date.year - int(years_ago))
	try:
		return date(target_year, ref_date.month, ref_date.day)
	except ValueError:
		# Handle Feb 29 on non-leap years
		return date(target_year, ref_date.month, 28)


def _to_float(val: Any) -> Optional[float]:
	if val is None or isinstance(val, bool):
		return None
	try:
		return float(val)
	except (TypeError, ValueError):
		return None


def _to_int(val: Any) -> Optional[int]:
	f = _to_float(val)
	return int(round(f)) if f is not None else None


class OnThisDayClient:
	"""Fetches and caches ERA5 'On This Day' comparisons (1, 10, 50 years ago)."""

	def __init__(
		self,
		storage_dir: str = "",
		timeout: float = 15.0,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
	) -> None:
		self._storage_dir = storage_dir
		self._timeout = float(timeout)
		self._urlopen = urlopen_fn
		self._lock = threading.RLock()
		self._mem_cache: Dict[str, OnThisDayReport] = {}

	def _cache_path(self) -> str:
		if not self._storage_dir:
			return ""
		return os.path.join(self._storage_dir, CACHE_FILENAME)

	def _load_disk_cache(self) -> Dict[str, Any]:
		path = self._cache_path()
		if not path or not os.path.isfile(path):
			return {}
		try:
			with open(path, "r", encoding="utf-8") as fh:
				data = json.load(fh)
			return data if isinstance(data, dict) else {}
		except Exception:
			return {}

	def _save_disk_cache(self, payload: Dict[str, Any]) -> None:
		path = self._cache_path()
		if not path:
			return
		try:
			os.makedirs(os.path.dirname(path), exist_ok=True)
			# Keep cache compact (latest 120 entries)
			if len(payload) > 120:
				keys = list(payload.keys())[-120:]
				payload = {k: payload[k] for k in keys}
			tmp = path + ".tmp"
			with open(tmp, "w", encoding="utf-8") as fh:
				json.dump(payload, fh, ensure_ascii=False, indent=2)
			os.replace(tmp, path)
		except Exception:
			pass

	def _fetch_single_day(self, latitude: float, longitude: float, target_dt: date, years_ago: int) -> HistoricalYearSnapshot:
		iso = target_dt.isoformat()
		params = urllib.parse.urlencode(
			{
				"latitude": f"{latitude:.4f}",
				"longitude": f"{longitude:.4f}",
				"start_date": iso,
				"end_date": iso,
				"daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,weather_code",
				"timezone": "auto",
			}
		)
		req = urllib.request.Request(
			f"{ERA5_ARCHIVE_URL}?{params}",
			headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
		)
		with self._urlopen(req, timeout=self._timeout) as resp:
			data = json.loads(resp.read().decode("utf-8", errors="replace"))
		daily = data.get("daily") if isinstance(data, dict) else None
		if not isinstance(daily, dict):
			return HistoricalYearSnapshot(years_ago=years_ago, target_date=iso)

		def _first(key: str) -> Any:
			arr = daily.get(key)
			return arr[0] if isinstance(arr, list) and arr else None

		return HistoricalYearSnapshot(
			years_ago=years_ago,
			target_date=iso,
			temp_max_c=_to_float(_first("temperature_2m_max")),
			temp_min_c=_to_float(_first("temperature_2m_min")),
			precip_mm=_to_float(_first("precipitation_sum")),
			weather_code=_to_int(_first("weather_code")),
		)

	def fetch_on_this_day(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		today_max_c: Optional[float] = None,
		today_min_c: Optional[float] = None,
		today_date: Optional[date] = None,
		year_offsets: Tuple[int, ...] = DEFAULT_YEAR_OFFSETS,
		force_refresh: bool = False,
	) -> OnThisDayReport:
		ref_date = today_date or date.today()
		month_day = f"{ref_date.month:02d}-{ref_date.day:02d}"
		cache_key = make_on_this_day_cache_key(latitude, longitude, month_day, ref_date.year)

		if not force_refresh:
			with self._lock:
				if cache_key in self._mem_cache:
					cached = self._mem_cache[cache_key]
					if today_max_c is not None:
						cached.today_max_c = today_max_c
					if today_min_c is not None:
						cached.today_min_c = today_min_c
					return cached
				disk = self._load_disk_cache()
				raw_entry = disk.get(cache_key)
				if isinstance(raw_entry, dict):
					rep = OnThisDayReport.from_dict(raw_entry)
					rep.location_name = location_name or rep.location_name
					if today_max_c is not None:
						rep.today_max_c = today_max_c
					if today_min_c is not None:
						rep.today_min_c = today_min_c
					self._mem_cache[cache_key] = rep
					return rep

		targets = [(offset, _safe_historical_date(ref_date, offset)) for offset in year_offsets]
		snapshots: List[HistoricalYearSnapshot] = []
		errors: List[str] = []

		with ThreadPoolExecutor(max_workers=max(1, min(3, len(targets)))) as pool:
			futures = [
				(offset, pool.submit(self._fetch_single_day, latitude, longitude, dt_obj, offset))
				for offset, dt_obj in targets
			]
			for _offset, fut in futures:
				try:
					snap = fut.result()
					if snap.temp_max_c is not None or snap.temp_min_c is not None:
						snapshots.append(snap)
				except Exception as exc:
					errors.append(str(exc))

		if not snapshots:
			raise OnThisDayError(
				f"Unable to retrieve ERA5 'On This Day' data: {errors[0] if errors else 'no data returned'}"
			)

		snapshots.sort(key=lambda s: s.years_ago)
		report = OnThisDayReport(
			location_name=location_name,
			latitude=latitude,
			longitude=longitude,
			month_day=month_day,
			reference_year=ref_date.year,
			today_max_c=today_max_c,
			today_min_c=today_min_c,
			snapshots=snapshots,
		)
		with self._lock:
			self._mem_cache[cache_key] = report
			disk = self._load_disk_cache()
			disk[cache_key] = report.to_dict()
			self._save_disk_cache(disk)
		return report


def _years_label(years_ago: int, lang: str) -> str:
	if lang == "ar":
		if years_ago == 1:
			return "قبل عام واحد"
		if years_ago == 2:
			return "قبل عامين"
		if 3 <= years_ago <= 10:
			return f"قبل {years_ago} أعوام"
		return f"قبل {years_ago} عامًا"
	if lang == "es":
		return "hace 1 año" if years_ago == 1 else f"hace {years_ago} años"
	if lang == "fr":
		return "il y a 1 an" if years_ago == 1 else f"il y a {years_ago} ans"
	if lang == "tr":
		return f"{years_ago} yıl önce"
	return "1 year ago" if years_ago == 1 else f"{years_ago} years ago"


def _delta_clause(snap_max: Optional[float], today_max: Optional[float], lang: str) -> str:
	if snap_max is None or today_max is None:
		return ""
	diff = round(snap_max - today_max, 1)
	if abs(diff) < 0.4:
		return {
			"ar": "، وهو مماثل تقريبًا لحرارة اليوم",
			"es": ", casi igual que hoy",
			"fr": ", presque identique à aujourd'hui",
			"tr": ", neredeyse bugünle aynı",
		}.get(lang, ", nearly identical to today")
	if diff > 0:
		return {
			"ar": f"، وهو أحرّ من اليوم بـ {abs(diff):.1f}°",
			"es": f", {abs(diff):.1f}° más cálido que hoy",
			"fr": f", {abs(diff):.1f}° plus chaud qu'aujourd'hui",
			"tr": f", bugünden {abs(diff):.1f}° daha sıcak",
		}.get(lang, f", {abs(diff):.1f}° warmer than today")
	return {
		"ar": f"، وهو أبرد من اليوم بـ {abs(diff):.1f}°",
		"es": f", {abs(diff):.1f}° más fresco que hoy",
		"fr": f", {abs(diff):.1f}° plus frais qu'aujourd'hui",
		"tr": f", bugünden {abs(diff):.1f}° daha serin",
	}.get(lang, f", {abs(diff):.1f}° cooler than today")


def format_on_this_day_summary(
	report: OnThisDayReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	"""Returns a crisp, radio-friendly summary paragraph for Morning Briefing or Broadcast Bulletins."""
	tr, lang = get_translator(lang_preference)
	if not report.snapshots:
		return ""
	sentences: List[str] = []
	for snap in report.snapshots:
		y_lbl = _years_label(snap.years_ago, lang)
		hi = format_temp(snap.temp_max_c, units, tr)
		cond = describe_wmo_code(snap.weather_code, tr) if snap.weather_code is not None else ""
		rain_txt = ""
		if snap.precip_mm is not None and snap.precip_mm >= 0.5:
			p_str = format_precip(snap.precip_mm, units, tr)
			rain_txt = {
				"ar": f" وهطول {p_str}",
				"es": f" con {p_str} de precipitación",
				"fr": f" avec {p_str} de précipitations",
				"tr": f" ve {p_str} yağış",
			}.get(lang, f" with {p_str} precipitation")
		delta = _delta_clause(snap.temp_max_c, report.today_max_c, lang)
		if lang == "ar":
			cond_part = f" مع أجواء {cond}" if cond else ""
			sentences.append(
				f"في مثل هذا اليوم {y_lbl} ({snap.target_date}) سجلت {report.location_name} عظمى {hi}{cond_part}{rain_txt}{delta}."
			)
		elif lang == "es":
			cond_part = f" con {cond}" if cond else ""
			sentences.append(
				f"Tal día como hoy {y_lbl} ({snap.target_date}), {report.location_name} registró una máxima de {hi}{cond_part}{rain_txt}{delta}."
			)
		elif lang == "fr":
			cond_part = f" avec {cond}" if cond else ""
			sentences.append(
				f"Ce jour-là {y_lbl} ({snap.target_date}), {report.location_name} a enregistré une maximale de {hi}{cond_part}{rain_txt}{delta}."
			)
		elif lang == "tr":
			cond_part = f", {cond}" if cond else ""
			sentences.append(
				f"Tarihte bugün {y_lbl} ({snap.target_date}), {report.location_name} için en yüksek sıcaklık {hi}{cond_part}{rain_txt}{delta}."
			)
		else:
			cond_part = f" with {cond}" if cond else ""
			sentences.append(
				f"On this day {y_lbl} ({snap.target_date}), {report.location_name} recorded a high of {hi}{cond_part}{rain_txt}{delta}."
			)
	return " ".join(sentences)


def format_on_this_day_text(
	report: OnThisDayReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	title = (
		f"في مثل هذا اليوم ({report.month_day}) — {report.location_name}"
		if lang == "ar"
		else f"On This Day ({report.month_day}) — {report.location_name}"
	)
	lines = [title, "=" * len(title)]
	if report.today_max_c is not None or report.today_min_c is not None:
		t_hi = format_temp(report.today_max_c, units, tr)
		t_lo = format_temp(report.today_min_c, units, tr)
		lines.append(
			f"اليوم ({report.reference_year}-{report.month_day}): العظمى {t_hi} / الصغرى {t_lo}"
			if lang == "ar"
			else f"Today ({report.reference_year}-{report.month_day}): High {t_hi} / Low {t_lo}"
		)
	lines.append("")
	lines.append(format_on_this_day_summary(report, units, lang_preference))
	return "\n".join(lines)


def format_on_this_day_html(
	report: OnThisDayReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	title = (
		f"في مثل هذا اليوم ({report.month_day}) — {report.location_name}"
		if lang == "ar"
		else f"On This Day ({report.month_day}) — {report.location_name}"
	)
	summary = format_on_this_day_summary(report, units, lang_preference)
	plain_txt = format_on_this_day_text(report, units, lang_preference)

	rows = []
	for snap in report.snapshots:
		y_lbl = _years_label(snap.years_ago, lang)
		cond = describe_wmo_code(snap.weather_code, tr) if snap.weather_code is not None else "—"
		hi = format_temp(snap.temp_max_c, units, tr)
		lo = format_temp(snap.temp_min_c, units, tr)
		pr = format_precip(snap.precip_mm, units, tr)
		rows.append(
			f"<tr><th scope='row'>{e(y_lbl)} ({e(snap.target_date)})</th>"
			f"<td>{e(hi)}</td><td>{e(lo)}</td><td>{e(pr)}</td><td>{e(cond)}</td></tr>"
		)

	headers = (
		("الفترة والتاريخ", "العظمى", "الصغرى", "الهطول", "الحالة الجوية")
		if lang == "ar"
		else ("Period & Date", "High", "Low", "Precipitation", "Condition")
	)
	th_html = "".join(f"<th scope='col'>{e(h)}</th>" for h in headers)
	copy_html = _build_copy_script_and_button(plain_txt, tr)

	return (
		f"<!DOCTYPE html><html lang='{lang}' dir='{direction}'><head><meta charset='utf-8'>"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{copy_html}"
		f"<p>{e(summary)}</p>"
		f"<table border='1'><thead><tr>{th_html}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
		f"</body></html>"
	)
