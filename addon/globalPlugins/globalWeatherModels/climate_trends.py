# -*- coding: utf-8 -*-
"""City Climate Change Trends Analyzer across Decades (`climate_trends.py`, 1940–present).

Zero external dependencies (pure Python OLS linear regression, no numpy):
  - Fetches daily Open-Meteo ERA5 reanalysis (`temperature_2m_mean`, `temperature_2m_max`,
    `temperature_2m_min`, `precipitation_sum`) from 1940-01-01 to the end of the last completed year.
  - Computes per-decade averages (1940s..2020s): annual mean, summer (Jun–Aug), winter (Dec–Feb),
    annual precipitation, and extreme-day counts (`>=35°C`, `>=40°C`, `<=5°C`).
  - Calculates Ordinary Least Squares (OLS) linear warming trend in `°C / decade` and total change.
  - Compares annual precipitation change (%) between 1940–1979 and 1980–present.
  - Persists computed decade summaries in a permanent local JSON cache per city.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone as dt_timezone
import html
import json
import os
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import urllib.parse
import urllib.request

from .addon_meta import ADDON_VERSION
from .weather_data import _build_copy_script_and_button, get_translator

ERA5_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"


class ClimateTrendsError(Exception):
	"""Raised when ERA5 long-term climate archive cannot be fetched or analyzed."""


@dataclass
class DecadeClimateSummary:
	decade_start: int  # 1940, 1950, ..., 2020
	label: str  # "1940s", "1950s", ...
	years_count: int
	annual_mean_c: Optional[float] = None
	summer_mean_c: Optional[float] = None  # Jun-Aug
	winter_mean_c: Optional[float] = None  # Dec-Feb
	annual_precip_mm: Optional[float] = None
	days_ge_35c_per_yr: float = 0.0
	days_ge_40c_per_yr: float = 0.0
	nights_le_5c_per_yr: float = 0.0


@dataclass
class ClimateTrendsReport:
	location_key: str
	location_name: str
	latitude: float
	longitude: float
	start_year: int
	end_year: int
	decades: List[DecadeClimateSummary] = field(default_factory=list)
	annual_slope_c_per_decade: Optional[float] = None
	summer_slope_c_per_decade: Optional[float] = None
	winter_slope_c_per_decade: Optional[float] = None
	annual_total_change_c: Optional[float] = None
	summer_total_change_c: Optional[float] = None
	winter_total_change_c: Optional[float] = None
	precip_first_half_mm: Optional[float] = None  # 1940-1979
	precip_second_half_mm: Optional[float] = None  # 1980-present
	precip_change_pct: Optional[float] = None
	cached: bool = False


def compute_ols_slope_per_decade(points: Sequence[Tuple[float, float]]) -> Optional[float]:
	"""Computes Ordinary Least Squares linear slope (units per 10 years) in pure Python."""
	n = len(points)
	if n < 2:
		return None
	mean_x = sum(x for x, _ in points) / n
	mean_y = sum(y for _, y in points) / n
	num = sum((x - mean_x) * (y - mean_y) for x, y in points)
	den = sum((x - mean_x) ** 2 for x, _ in points)
	if den <= 1e-12:
		return None
	slope_per_year = num / den
	return round(slope_per_year * 10.0, 3)


def analyze_daily_climate_trends(
	daily_payload: Dict[str, Any],
	location_name: str,
	latitude: float,
	longitude: float,
) -> ClimateTrendsReport:
	"""Analyzes Open-Meteo ERA5 daily arrays into decade summaries and OLS warming trends."""
	daily = daily_payload.get("daily") if isinstance(daily_payload, dict) else None
	if not isinstance(daily, dict):
		raise ClimateTrendsError("Invalid ERA5 daily climate payload.")

	times = daily.get("time") or []
	t_mean = daily.get("temperature_2m_mean") or []
	t_max = daily.get("temperature_2m_max") or []
	t_min = daily.get("temperature_2m_min") or []
	prcp = daily.get("precipitation_sum") or []

	if not times:
		raise ClimateTrendsError("Empty ERA5 daily time series.")

	# Accumulate per-year statistics
	yr_tmean: Dict[int, List[float]] = {}
	yr_summer: Dict[int, List[float]] = {}
	yr_winter: Dict[int, List[float]] = {}
	yr_prcp: Dict[int, float] = {}
	yr_prcp_days: Dict[int, int] = {}
	yr_ge35: Dict[int, int] = {}
	yr_ge40: Dict[int, int] = {}
	yr_le5: Dict[int, int] = {}

	def _f(arr: list, idx: int) -> Optional[float]:
		if idx >= len(arr) or arr[idx] is None:
			return None
		try:
			return float(arr[idx])
		except (TypeError, ValueError):
			return None

	for idx, raw_dt in enumerate(times):
		s = str(raw_dt)[:10]
		if len(s) < 10:
			continue
		try:
			yr = int(s[0:4])
			mo = int(s[5:7])
		except ValueError:
			continue

		tm = _f(t_mean, idx)
		tx = _f(t_max, idx)
		tn = _f(t_min, idx)
		pr = _f(prcp, idx)

		if tm is None and tx is not None and tn is not None:
			tm = (tx + tn) / 2.0

		if tm is not None:
			yr_tmean.setdefault(yr, []).append(tm)
			if mo in (6, 7, 8):
				yr_summer.setdefault(yr, []).append(tm)
			elif mo in (12, 1, 2):
				yr_winter.setdefault(yr, []).append(tm)

		if pr is not None:
			yr_prcp[yr] = yr_prcp.get(yr, 0.0) + max(0.0, pr)
			yr_prcp_days[yr] = yr_prcp_days.get(yr, 0) + 1

		if tx is not None:
			if tx >= 35.0:
				yr_ge35[yr] = yr_ge35.get(yr, 0) + 1
			if tx >= 40.0:
				yr_ge40[yr] = yr_ge40.get(yr, 0) + 1
		if tn is not None and tn <= 5.0:
			yr_le5[yr] = yr_le5.get(yr, 0) + 1

	all_years = sorted(yr_tmean.keys())
	if not all_years:
		raise ClimateTrendsError("No valid temperature observations in ERA5 payload.")

	# Per-year means for OLS linear regression
	annual_pts: List[Tuple[float, float]] = []
	summer_pts: List[Tuple[float, float]] = []
	winter_pts: List[Tuple[float, float]] = []
	precip_first: List[float] = []
	precip_second: List[float] = []

	for yr in all_years:
		if len(yr_tmean[yr]) >= 250:
			annual_pts.append((float(yr), sum(yr_tmean[yr]) / len(yr_tmean[yr])))
		if yr in yr_summer and len(yr_summer[yr]) >= 60:
			summer_pts.append((float(yr), sum(yr_summer[yr]) / len(yr_summer[yr])))
		if yr in yr_winter and len(yr_winter[yr]) >= 60:
			winter_pts.append((float(yr), sum(yr_winter[yr]) / len(yr_winter[yr])))
		if yr_prcp_days.get(yr, 0) >= 250:
			if yr <= 1979:
				precip_first.append(yr_prcp[yr])
			else:
				precip_second.append(yr_prcp[yr])

	# Group into decades
	decade_starts = sorted({(yr // 10) * 10 for yr in all_years})
	decades: List[DecadeClimateSummary] = []
	for d_start in decade_starts:
		d_years = [yr for yr in all_years if d_start <= yr <= d_start + 9]
		if not d_years:
			continue
		a_vals = [sum(yr_tmean[y]) / len(yr_tmean[y]) for y in d_years if yr_tmean.get(y)]
		s_vals = [sum(yr_summer[y]) / len(yr_summer[y]) for y in d_years if yr_summer.get(y)]
		w_vals = [sum(yr_winter[y]) / len(yr_winter[y]) for y in d_years if yr_winter.get(y)]
		p_vals = [yr_prcp[y] for y in d_years if yr_prcp_days.get(y, 0) >= 200]
		n_y = len(d_years)
		decades.append(
			DecadeClimateSummary(
				decade_start=d_start,
				label=f"{d_start}s",
				years_count=n_y,
				annual_mean_c=round(sum(a_vals) / len(a_vals), 2) if a_vals else None,
				summer_mean_c=round(sum(s_vals) / len(s_vals), 2) if s_vals else None,
				winter_mean_c=round(sum(w_vals) / len(w_vals), 2) if w_vals else None,
				annual_precip_mm=round(sum(p_vals) / len(p_vals), 1) if p_vals else None,
				days_ge_35c_per_yr=round(sum(yr_ge35.get(y, 0) for y in d_years) / n_y, 1),
				days_ge_40c_per_yr=round(sum(yr_ge40.get(y, 0) for y in d_years) / n_y, 1),
				nights_le_5c_per_yr=round(sum(yr_le5.get(y, 0) for y in d_years) / n_y, 1),
			)
		)

	ann_slope = compute_ols_slope_per_decade(annual_pts)
	sum_slope = compute_ols_slope_per_decade(summer_pts)
	win_slope = compute_ols_slope_per_decade(winter_pts)

	span_decades = max(0.0, (all_years[-1] - all_years[0]) / 10.0)
	ann_total = round(ann_slope * span_decades, 2) if ann_slope is not None else None
	sum_total = round(sum_slope * span_decades, 2) if sum_slope is not None else None
	win_total = round(win_slope * span_decades, 2) if win_slope is not None else None

	p1 = round(sum(precip_first) / len(precip_first), 1) if precip_first else None
	p2 = round(sum(precip_second) / len(precip_second), 1) if precip_second else None
	p_pct = round(((p2 - p1) / p1) * 100.0, 1) if (p1 is not None and p2 is not None and p1 > 1.0) else None

	return ClimateTrendsReport(
		location_key=f"{float(latitude):.2f},{float(longitude):.2f}",
		location_name=location_name,
		latitude=float(latitude),
		longitude=float(longitude),
		start_year=all_years[0],
		end_year=all_years[-1],
		decades=decades,
		annual_slope_c_per_decade=ann_slope,
		summer_slope_c_per_decade=sum_slope,
		winter_slope_c_per_decade=win_slope,
		annual_total_change_c=ann_total,
		summer_total_change_c=sum_total,
		winter_total_change_c=win_total,
		precip_first_half_mm=p1,
		precip_second_half_mm=p2,
		precip_change_pct=p_pct,
		cached=False,
	)


class ClimateTrendsClient:
	"""Fetches ERA5 1940–present daily data and caches decade summaries permanently per city."""

	def __init__(
		self,
		storage_dir: Optional[str] = None,
		timeout: float = 45.0,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
	) -> None:
		self._path = os.path.join(storage_dir, "climate_trends_cache.json") if storage_dir else None
		self._timeout = float(timeout)
		self._urlopen = urlopen_fn
		self._lock = threading.RLock()
		self._cache: Dict[str, Dict[str, Any]] = {}
		self._load()

	def _load(self) -> None:
		with self._lock:
			if not self._path or not os.path.isfile(self._path):
				return
			try:
				with open(self._path, "r", encoding="utf-8") as fp:
					raw = json.load(fp)
				if isinstance(raw, dict):
					self._cache = raw
			except Exception:
				self._cache = {}

	def _save(self) -> None:
		with self._lock:
			if not self._path:
				return
			try:
				os.makedirs(os.path.dirname(self._path), exist_ok=True)
				tmp = self._path + ".tmp"
				with open(tmp, "w", encoding="utf-8") as fp:
					json.dump(self._cache, fp, ensure_ascii=False, indent=2)
				os.replace(tmp, self._path)
			except Exception:
				pass

	def fetch_climate_trends(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		force_refresh: bool = False,
	) -> ClimateTrendsReport:
		end_year = max(2020, datetime.now(dt_timezone.utc).year - 1)
		loc_key = f"{float(latitude):.2f},{float(longitude):.2f}"
		cache_key = f"{loc_key}:1940:{end_year}"

		if not force_refresh:
			with self._lock:
				cached_raw = self._cache.get(cache_key)
			if isinstance(cached_raw, dict):
				try:
					decades = [DecadeClimateSummary(**d) for d in cached_raw.get("decades", [])]
					rep = ClimateTrendsReport(
						location_key=loc_key,
						location_name=location_name,
						latitude=float(latitude),
						longitude=float(longitude),
						start_year=int(cached_raw["start_year"]),
						end_year=int(cached_raw["end_year"]),
						decades=decades,
						annual_slope_c_per_decade=cached_raw.get("annual_slope_c_per_decade"),
						summer_slope_c_per_decade=cached_raw.get("summer_slope_c_per_decade"),
						winter_slope_c_per_decade=cached_raw.get("winter_slope_c_per_decade"),
						annual_total_change_c=cached_raw.get("annual_total_change_c"),
						summer_total_change_c=cached_raw.get("summer_total_change_c"),
						winter_total_change_c=cached_raw.get("winter_total_change_c"),
						precip_first_half_mm=cached_raw.get("precip_first_half_mm"),
						precip_second_half_mm=cached_raw.get("precip_second_half_mm"),
						precip_change_pct=cached_raw.get("precip_change_pct"),
						cached=True,
					)
					return rep
				except Exception:
					pass

		params = urllib.parse.urlencode(
			{
				"latitude": f"{float(latitude):.5f}",
				"longitude": f"{float(longitude):.5f}",
				"start_date": "1940-01-01",
				"end_date": f"{end_year}-12-31",
				"daily": "temperature_2m_mean,temperature_2m_max,temperature_2m_min,precipitation_sum",
				"timezone": "UTC",
			}
		)
		req = urllib.request.Request(
			f"{ERA5_ARCHIVE_URL}?{params}",
			headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
		)
		try:
			with self._urlopen(req, timeout=self._timeout) as resp:
				payload = json.loads(resp.read().decode("utf-8", errors="replace"))
		except Exception as exc:
			raise ClimateTrendsError(f"Unable to fetch ERA5 climate archive: {exc}") from exc

		rep = analyze_daily_climate_trends(payload, location_name, latitude, longitude)
		with self._lock:
			self._cache[cache_key] = asdict(rep)
			self._save()
		return rep


def format_climate_trends_spoken(report: ClimateTrendsReport, lang_preference: str = "auto") -> str:
	_tr, lang = get_translator(lang_preference)
	years_span = max(1, report.end_year - report.start_year)
	if lang == "ar":
		parts = [f"تحليل التغير المناخي لـ {report.location_name} ({report.start_year}–{report.end_year}):"]
		if report.annual_total_change_c is not None and report.annual_slope_c_per_decade is not None:
			direction = "ارتفع" if report.annual_total_change_c >= 0 else "انخفض"
			parts.append(
				f"{direction} المتوسط السنوي للحرارة بمقدار {report.annual_total_change_c:+.1f} درجة مئوية "
				f"خلال {years_span} عامًا بمعدل {report.annual_slope_c_per_decade:+.2f} درجة لكل عقد."
			)
		if report.summer_total_change_c is not None:
			parts.append(f"تغيّر الصيف: {report.summer_total_change_c:+.1f} درجة.")
		if report.precip_change_pct is not None:
			parts.append(f"تغيّر الأمطار منذ 1980 مقارنة بـ 1940–1979: {report.precip_change_pct:+.1f}%.")
		return " ".join(parts)

	parts_en = [f"Climate Change Trends for {report.location_name} ({report.start_year}–{report.end_year}):"]
	if report.annual_total_change_c is not None and report.annual_slope_c_per_decade is not None:
		parts_en.append(
			f"Annual mean temperature changed by {report.annual_total_change_c:+.1f}°C over {years_span} years "
			f"({report.annual_slope_c_per_decade:+.2f}°C per decade)."
		)
	if report.summer_total_change_c is not None:
		parts_en.append(f"Summer change: {report.summer_total_change_c:+.1f}°C.")
	if report.precip_change_pct is not None:
		parts_en.append(f"Annual precipitation change (1980+ vs 1940–1979): {report.precip_change_pct:+.1f}%.")
	return " ".join(parts_en)


def format_climate_trends_text(report: ClimateTrendsReport, lang_preference: str = "auto") -> str:
	_tr, lang = get_translator(lang_preference)
	title = (
		f"محلل التغير المناخي عبر العقود ({report.start_year}–{report.end_year}) — {report.location_name}"
		if lang == "ar"
		else f"City Climate Change Trends Across Decades ({report.start_year}–{report.end_year}) — {report.location_name}"
	)
	lines = [f"=== {title} ===", format_climate_trends_spoken(report, lang_preference), ""]
	for d in report.decades:
		ann = f"{d.annual_mean_c:.1f}°C" if d.annual_mean_c is not None else "-"
		su = f"{d.summer_mean_c:.1f}°C" if d.summer_mean_c is not None else "-"
		wi = f"{d.winter_mean_c:.1f}°C" if d.winter_mean_c is not None else "-"
		pr = f"{d.annual_precip_mm:.0f} mm" if d.annual_precip_mm is not None else "-"
		if lang == "ar":
			lines.append(
				f"* {d.label}: سنوي {ann} | صيف {su} | شتاء {wi} | أمطار {pr} | "
				f"أيام >=35°: {d.days_ge_35c_per_yr:.1f} | >=40°: {d.days_ge_40c_per_yr:.1f} | ليالٍ <=5°: {d.nights_le_5c_per_yr:.1f}"
			)
		else:
			lines.append(
				f"* {d.label}: Annual {ann} | Summer {su} | Winter {wi} | Precip {pr} | "
				f"Days>=35C: {d.days_ge_35c_per_yr:.1f} | >=40C: {d.days_ge_40c_per_yr:.1f} | Nights<=5C: {d.nights_le_5c_per_yr:.1f}"
			)
	return "\n".join(lines)


def format_climate_trends_html(report: ClimateTrendsReport, lang_preference: str = "auto") -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	title = (
		f"محلل التغير المناخي عبر العقود — {report.location_name}"
		if lang == "ar"
		else f"City Climate Change Trends Across Decades — {report.location_name}"
	)
	plain = format_climate_trends_text(report, lang_preference)
	rows = []
	for d in report.decades:
		ann = f"{d.annual_mean_c:.2f} °C" if d.annual_mean_c is not None else "-"
		su = f"{d.summer_mean_c:.2f} °C" if d.summer_mean_c is not None else "-"
		wi = f"{d.winter_mean_c:.2f} °C" if d.winter_mean_c is not None else "-"
		pr = f"{d.annual_precip_mm:.0f} mm" if d.annual_precip_mm is not None else "-"
		rows.append(
			"<tr>"
			f"<th scope=\"row\">{e(d.label)}</th>"
			f"<td>{e(ann)}</td>"
			f"<td>{e(su)}</td>"
			f"<td>{e(wi)}</td>"
			f"<td>{e(pr)}</td>"
			f"<td>{d.days_ge_35c_per_yr:.1f}</td>"
			f"<td>{d.days_ge_40c_per_yr:.1f}</td>"
			f"<td>{d.nights_le_5c_per_yr:.1f}</td>"
			"</tr>"
		)

	headers = (
		("العقد", "المتوسط السنوي", "متوسط الصيف", "متوسط الشتاء", "الأمطار السنوية", "أيام ≥35°", "أيام ≥40°", "ليالٍ ≤5°")
		if lang == "ar"
		else ("Decade", "Annual Mean", "Summer Mean", "Winter Mean", "Annual Precip", "Days ≥35°C", "Days ≥40°C", "Nights ≤5°C")
	)
	ths = "".join(f"<th scope=\"col\">{e(h)}</th>" for h in headers)
	body = (
		f"<h1>{e(title)} ({report.start_year}–{report.end_year})</h1>"
		f"<p><strong>{e(format_climate_trends_spoken(report, lang_preference))}</strong></p>"
		f"{_build_copy_script_and_button(plain, tr)}"
		f"<table border=\"1\"><caption>{e(title)}</caption>"
		f"<thead><tr>{ths}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
	)
	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>{body}</body></html>"
	)
