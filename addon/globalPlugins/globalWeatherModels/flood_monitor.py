# -*- coding: utf-8 -*-
"""River Discharge & Flood Monitor via Open-Meteo Flood API (GloFAS) (`flood_monitor.py`).

Free, no API key, zero external dependencies. Fetches 14-day river discharge (`m³/s`) for the
nearest river cell, compares peak vs mean discharge (Normal / Elevated / Flood Warning), and
handles non-river/desert/small-island locations gracefully.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import html
import json
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.parse
import urllib.request

from .addon_meta import ADDON_VERSION
from .weather_data import _build_copy_script_and_button, get_translator

FLOOD_API_URL = "https://flood-api.open-meteo.com/v1/flood"
USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"


class FloodApiError(Exception):
	"""Raised when the Open-Meteo Flood API cannot be reached."""


@dataclass
class FloodDayPoint:
	date: str
	discharge_m3s: Optional[float] = None
	discharge_mean_m3s: Optional[float] = None
	discharge_max_m3s: Optional[float] = None


@dataclass
class FloodMonitorReport:
	location_name: str
	latitude: float
	longitude: float
	has_river_data: bool
	status_code: str = "no_river"  # "no_river" | "normal" | "elevated" | "flood_warning"
	status_ar: str = ""
	status_en: str = ""
	current_discharge_m3s: Optional[float] = None
	mean_discharge_m3s: Optional[float] = None
	peak_discharge_m3s: Optional[float] = None
	peak_date: str = ""
	peak_to_mean_ratio: Optional[float] = None
	days: List[FloodDayPoint] = field(default_factory=list)


def _to_float(val: Any) -> Optional[float]:
	if val is None or isinstance(val, bool):
		return None
	try:
		return float(val)
	except (TypeError, ValueError):
		return None


def classify_river_discharge(
	peak_m3s: Optional[float],
	mean_m3s: Optional[float],
) -> Tuple[str, str, str, Optional[float]]:
	"""Classifies 14-day river flow status -> `(code, label_ar, label_en, ratio)`."""
	if peak_m3s is None or peak_m3s <= 0.0:
		return (
			"no_river",
			"لا تتوفر بيانات مجرى نهري قريب لهذه النقطة",
			"No river discharge data available for this location",
			None,
		)
	ratio = round(peak_m3s / mean_m3s, 2) if (mean_m3s is not None and mean_m3s > 0.1) else None
	if ratio is not None and ratio >= 2.0 and peak_m3s >= 20.0:
		return (
			"flood_warning",
			"تحذير فيضان — ذروة تدفق مرتفعة جدًا مقارنة بالمتوسط",
			"Flood Warning — Very high peak river discharge vs mean",
			ratio,
		)
	if ratio is not None and ratio >= 1.35 and peak_m3s >= 5.0:
		return (
			"elevated",
			"تدفق نهري مرتفع فوق المعدل المعتاد",
			"Elevated river discharge above normal mean",
			ratio,
		)
	return (
		"normal",
		"جريان نهري طبيعي ومستقر",
		"Normal and stable river discharge",
		ratio,
	)


def parse_flood_payload(
	payload: Dict[str, Any],
	location_name: str,
	latitude: float,
	longitude: float,
) -> FloodMonitorReport:
	daily = payload.get("daily") if isinstance(payload, dict) else None
	if not isinstance(daily, dict):
		daily = {}
	times = daily.get("time") if isinstance(daily.get("time"), list) else []
	dis = daily.get("river_discharge") if isinstance(daily.get("river_discharge"), list) else []
	dis_mean = daily.get("river_discharge_mean") if isinstance(daily.get("river_discharge_mean"), list) else []
	dis_max = daily.get("river_discharge_max") if isinstance(daily.get("river_discharge_max"), list) else []

	days: List[FloodDayPoint] = []
	valid_vals: List[Tuple[float, str]] = []
	mean_vals: List[float] = []

	for idx, raw_dt in enumerate(times):
		d_str = str(raw_dt)[:10]
		v = _to_float(dis[idx]) if idx < len(dis) else None
		vm = _to_float(dis_mean[idx]) if idx < len(dis_mean) else None
		vx = _to_float(dis_max[idx]) if idx < len(dis_max) else None
		days.append(
			FloodDayPoint(
				date=d_str,
				discharge_m3s=round(v, 2) if v is not None else None,
				discharge_mean_m3s=round(vm, 2) if vm is not None else None,
				discharge_max_m3s=round(vx, 2) if vx is not None else None,
			)
		)
		eff = vx if vx is not None else v
		if eff is not None:
			valid_vals.append((eff, d_str))
		if vm is not None and vm > 0.0:
			mean_vals.append(vm)
		elif v is not None and v > 0.0:
			mean_vals.append(v)

	if not valid_vals or all(v <= 0.0 for v, _d in valid_vals):
		return FloodMonitorReport(
			location_name=location_name,
			latitude=latitude,
			longitude=longitude,
			has_river_data=False,
			status_code="no_river",
			status_ar="لا تتوفر بيانات مجرى نهري قريب لهذه النقطة (منطقة صحراوية أو جزيرة صغيرة).",
			status_en="No river discharge data available for this location (desert or small island).",
			days=days,
		)

	peak_val, peak_date = max(valid_vals, key=lambda item: item[0])
	avg_mean = round(sum(mean_vals) / len(mean_vals), 2) if mean_vals else None
	cur_val = days[0].discharge_m3s if days and days[0].discharge_m3s is not None else valid_vals[0][0]
	code, lbl_ar, lbl_en, ratio = classify_river_discharge(peak_val, avg_mean)

	return FloodMonitorReport(
		location_name=location_name,
		latitude=latitude,
		longitude=longitude,
		has_river_data=True,
		status_code=code,
		status_ar=lbl_ar,
		status_en=lbl_en,
		current_discharge_m3s=round(cur_val, 2) if cur_val is not None else None,
		mean_discharge_m3s=avg_mean,
		peak_discharge_m3s=round(peak_val, 2),
		peak_date=peak_date,
		peak_to_mean_ratio=ratio,
		days=days,
	)


class FloodMonitorClient:
	"""Fetches 14-day GloFAS river discharge forecasts from Open-Meteo Flood API."""

	def __init__(
		self,
		timeout: float = 15.0,
		cache_ttl_seconds: float = 600.0,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
	) -> None:
		self._timeout = float(timeout)
		self._ttl = float(cache_ttl_seconds)
		self._urlopen = urlopen_fn
		self._cache: Dict[str, Tuple[float, FloodMonitorReport]] = {}

	def fetch_river_discharge(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		forecast_days: int = 14,
		force_refresh: bool = False,
	) -> FloodMonitorReport:
		key = f"{round(latitude, 2)}:{round(longitude, 2)}:{forecast_days}"
		now = time.monotonic()
		if not force_refresh and key in self._cache:
			ts, cached = self._cache[key]
			if now - ts <= self._ttl:
				cached.location_name = location_name
				return cached

		params = urllib.parse.urlencode(
			{
				"latitude": f"{float(latitude):.5f}",
				"longitude": f"{float(longitude):.5f}",
				"daily": "river_discharge,river_discharge_mean,river_discharge_max",
				"forecast_days": max(1, min(14, int(forecast_days))),
			}
		)
		req = urllib.request.Request(
			f"{FLOOD_API_URL}?{params}",
			headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
		)
		try:
			with self._urlopen(req, timeout=self._timeout) as resp:
				payload = json.loads(resp.read().decode("utf-8", errors="replace"))
		except Exception as exc:
			raise FloodApiError(f"Unable to reach Open-Meteo Flood API: {exc}") from exc

		report = parse_flood_payload(payload, location_name, latitude, longitude)
		self._cache[key] = (now, report)
		return report


def format_flood_spoken(report: FloodMonitorReport, lang_preference: str = "auto") -> str:
	_tr, lang = get_translator(lang_preference)
	if not report.has_river_data:
		return report.status_ar if lang == "ar" else report.status_en
	if lang == "ar":
		return (
			f"رصد تدفق الأنهار قرب {report.location_name}: {report.status_ar}. "
			f"التدفق الحالي {report.current_discharge_m3s:.1f} متر مكعب في الثانية، "
			f"والذروة المتوقعة {report.peak_discharge_m3s:.1f} بتاريخ {report.peak_date}."
		)
	return (
		f"River discharge near {report.location_name}: {report.status_en}. "
		f"Current flow {report.current_discharge_m3s:.1f} m³/s; peak {report.peak_discharge_m3s:.1f} m³/s on {report.peak_date}."
	)


def format_flood_text(report: FloodMonitorReport, lang_preference: str = "auto") -> str:
	_tr, lang = get_translator(lang_preference)
	title = (
		f"رصد تدفق الأنهار والفيضانات (GloFAS — 14 يومًا) — {report.location_name}"
		if lang == "ar"
		else f"River Discharge & Flood Monitor (GloFAS 14-Day) — {report.location_name}"
	)
	lines = [f"=== {title} ===", format_flood_spoken(report, lang_preference), ""]
	if not report.has_river_data:
		return "\n".join(lines).strip()
	if report.mean_discharge_m3s is not None:
		ratio_s = f" ({report.peak_to_mean_ratio:.2f}x)" if report.peak_to_mean_ratio is not None else ""
		lines.append(
			f"{'متوسط التدفق' if lang == 'ar' else 'Mean Discharge'}: {report.mean_discharge_m3s:.1f} m³/s | "
			f"{'الذروة' if lang == 'ar' else 'Peak'}: {report.peak_discharge_m3s:.1f} m³/s{ratio_s}"
		)
		lines.append("")
	for dp in report.days:
		d_v = f"{dp.discharge_m3s:.1f}" if dp.discharge_m3s is not None else "-"
		m_v = f"{dp.discharge_mean_m3s:.1f}" if dp.discharge_mean_m3s is not None else "-"
		x_v = f"{dp.discharge_max_m3s:.1f}" if dp.discharge_max_m3s is not None else "-"
		lines.append(f"{dp.date}: {d_v} m³/s ({'متوسط' if lang == 'ar' else 'mean'} {m_v}, {'أقصى' if lang == 'ar' else 'max'} {x_v})")
	return "\n".join(lines).strip()


def format_flood_html(report: FloodMonitorReport, lang_preference: str = "auto") -> str:
	tr, lang = get_translator(lang_preference)
	e = html.escape
	direction = "rtl" if lang == "ar" else "ltr"
	plain = format_flood_text(report, lang_preference)
	spoken = format_flood_spoken(report, lang_preference)
	title = (
		f"رصد تدفق الأنهار والفيضانات (GloFAS — 14 يومًا) — {report.location_name}"
		if lang == "ar"
		else f"River Discharge & Flood Monitor (GloFAS 14-Day) — {report.location_name}"
	)
	if not report.has_river_data:
		return (
			f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
			f"<title>{e(title)}</title></head><body><h1>{e(title)}</h1>"
			f"<p>{e(spoken)}</p></body></html>"
		)

	rows = []
	for dp in report.days:
		c1 = f"{dp.discharge_m3s:.1f} m³/s" if dp.discharge_m3s is not None else "-"
		c2 = f"{dp.discharge_mean_m3s:.1f} m³/s" if dp.discharge_mean_m3s is not None else "-"
		c3 = f"{dp.discharge_max_m3s:.1f} m³/s" if dp.discharge_max_m3s is not None else "-"
		rows.append(f"<tr><th scope=\"row\">{e(dp.date)}</th><td>{e(c1)}</td><td>{e(c2)}</td><td>{e(c3)}</td></tr>")

	cols = (
		("التاريخ", "التدفق المتوقع", "المتوسط", "الذروة القصوى")
		if lang == "ar"
		else ("Date", "Discharge", "Mean", "Max")
	)
	ths = "".join(f"<th scope=\"col\">{e(c)}</th>" for c in cols)
	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{_build_copy_script_and_button(plain, tr)}"
		f"<p><strong>{e(spoken)}</strong></p>"
		f"<table border=\"1\"><caption>{e(title)}</caption>"
		f"<thead><tr>{ths}</tr></thead><tbody>{''.join(rows)}</tbody></table></body></html>"
	)
