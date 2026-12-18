# -*- coding: utf-8 -*-
"""10-Year Historical Climate Normals & Anomaly Analyzer (`climate_normals.py`) + Unified `I` Report (v1.7.0).

Queries Open-Meteo Historical Weather Archive API (`https://archive-api.open-meteo.com/v1/archive`)
across the preceding 10 years for the current 7-day calendar window, caches computed normals
locally in JSON keyed by `(location + ISO week)` so the network is queried at most once per week
per location, and compares current & 7-day forecast temperatures against the 10-year baseline.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date as dt_date, timedelta
import html
import json
import os
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .run_diff import RunDiffResult
from .weather_data import (
	ForecastReport,
	UnitPreferences,
	_build_copy_script_and_button,
	format_temp,
	get_model_label,
	get_translator,
)

HISTORICAL_ARCHIVE_API_URL = "https://archive-api.open-meteo.com/v1/archive"
CLIMATE_YEARS_SPAN = 10


@dataclass
class CalendarDayNormal:
	"""10-year historical temperature averages for a calendar date (`MM-DD`)."""

	mm_dd: str
	years_sampled: int
	normal_mean_c: float
	normal_max_c: float
	normal_min_c: float


@dataclass
class ForecastDayAnomaly:
	"""Comparison of a single forecast day against its 10-year historical normal."""

	date: str
	forecast_max_c: float
	forecast_min_c: float
	forecast_mean_c: float
	normal_max_c: float
	normal_min_c: float
	normal_mean_c: float
	anomaly_mean_c: float
	anomaly_max_c: float
	category: str  # "much_warmer" | "warmer" | "near_normal" | "cooler" | "much_cooler"


@dataclass
class ClimateAnomalyReport:
	"""10-year historical climate comparison for today and the 7-day forecast window."""

	location_name: str
	latitude: float
	longitude: float
	years_sampled: int
	today_anomaly_c: Optional[float]
	weekly_mean_anomaly_c: Optional[float]
	weekly_category: str
	days: List[ForecastDayAnomaly] = field(default_factory=list)


def classify_anomaly_c(delta_c: float) -> str:
	if delta_c >= 3.5:
		return "much_warmer"
	if delta_c >= 1.2:
		return "warmer"
	if delta_c <= -3.5:
		return "much_cooler"
	if delta_c <= -1.2:
		return "cooler"
	return "near_normal"


def describe_anomaly(delta_c: float, units: UnitPreferences, tr: Callable[[str], str], lang: str) -> str:
	mag = abs(delta_c) * (1.8 if units.temperature == "fahrenheit" else 1.0)
	u_lbl = tr("°F") if units.temperature == "fahrenheit" else tr("°C")
	if abs(delta_c) < 0.4:
		return (
			"حول المعدل المناخي الطبيعي تمامًا لهذا الوقت من العام"
			if lang == "ar"
			else "right at the 10-year historical average for this time of year"
		)
	if lang == "ar":
		direction = "أعلى من المعدل المناخي" if delta_c > 0 else "أقل من المعدل المناخي"
		return f"{direction} لهذا الوقت من العام بـ {mag:.1f} {u_lbl}"
	direction_en = "above" if delta_c > 0 else "below"
	return f"{mag:.1f} {u_lbl} {direction_en} the 10-year climate normal for this time of year"


def build_archive_date_range(reference_date: dt_date, years_back: int = CLIMATE_YEARS_SPAN) -> Tuple[str, str]:
	"""Returns `(start_date_iso, end_date_iso)` covering the past `years_back` completed calendar windows."""
	start_year = reference_date.year - max(1, int(years_back))
	end_year = reference_date.year - 1
	try:
		start_dt = dt_date(start_year, reference_date.month, reference_date.day) - timedelta(days=2)
	except ValueError:
		start_dt = dt_date(start_year, 2, 27)
	end_ref = reference_date + timedelta(days=8)
	try:
		end_dt = dt_date(end_year, end_ref.month, end_ref.day)
	except ValueError:
		end_dt = dt_date(end_year, 2, 28)
	if end_dt < start_dt:
		end_dt = start_dt + timedelta(days=365)
	return start_dt.isoformat(), end_dt.isoformat()


def compute_calendar_normals_from_archive(
	archive_payload: Dict[str, Any],
	target_dates: Sequence[str],
) -> Dict[str, CalendarDayNormal]:
	"""Computes 10-year historical normals for each `YYYY-MM-DD` in `target_dates` (±1 day window)."""
	daily = archive_payload.get("daily") or {}
	times = daily.get("time") if isinstance(daily.get("time"), list) else []
	t_mean = daily.get("temperature_2m_mean") if isinstance(daily.get("temperature_2m_mean"), list) else []
	t_max = daily.get("temperature_2m_max") if isinstance(daily.get("temperature_2m_max"), list) else []
	t_min = daily.get("temperature_2m_min") if isinstance(daily.get("temperature_2m_min"), list) else []

	# Index archive records by `(month, day)` -> list of `(year, mean_c, max_c, min_c)`
	by_mmdd: Dict[Tuple[int, int], List[Tuple[int, float, float, float]]] = {}
	for i, d_raw in enumerate(times):
		d_str = str(d_raw)
		if len(d_str) < 10:
			continue
		try:
			yr = int(d_str[0:4])
			mo = int(d_str[5:7])
			da = int(d_str[8:10])
		except ValueError:
			continue
		hi = float(t_max[i]) if (i < len(t_max) and t_max[i] is not None) else None
		lo = float(t_min[i]) if (i < len(t_min) and t_min[i] is not None) else None
		mn = float(t_mean[i]) if (i < len(t_mean) and t_mean[i] is not None) else None
		if mn is None and hi is not None and lo is not None:
			mn = 0.5 * (hi + lo)
		if hi is None and mn is not None:
			hi = mn
		if lo is None and mn is not None:
			lo = mn
		if mn is None or hi is None or lo is None:
			continue
		by_mmdd.setdefault((mo, da), []).append((yr, mn, hi, lo))

	normals: Dict[str, CalendarDayNormal] = {}
	for td_str in target_dates:
		try:
			y, m, d = (int(x) for x in td_str.split("-")[:3])
			base_dt = dt_date(y, m, d)
		except Exception:
			continue

		mm_dd_key = f"{m:02d}-{d:02d}"
		# Gather exact calendar day plus ±1 adjacent calendar day for robust 10-year climatology
		samples: List[Tuple[int, float, float, float]] = []
		for offset in (-1, 0, 1):
			cand = base_dt + timedelta(days=offset)
			samples.extend(by_mmdd.get((cand.month, cand.day), ()))

		if not samples:
			continue

		distinct_years = len({s[0] for s in samples})
		avg_mean = sum(s[1] for s in samples) / len(samples)
		avg_max = sum(s[2] for s in samples) / len(samples)
		avg_min = sum(s[3] for s in samples) / len(samples)
		normals[mm_dd_key] = CalendarDayNormal(
			mm_dd=mm_dd_key,
			years_sampled=distinct_years,
			normal_mean_c=round(avg_mean, 2),
			normal_max_c=round(avg_max, 2),
			normal_min_c=round(avg_min, 2),
		)
	return normals


def analyze_climate_anomaly(
	report: ForecastReport,
	normals_by_mmdd: Dict[str, CalendarDayNormal],
) -> ClimateAnomalyReport:
	"""Compares `report.daily` (7 days) against 10-year `normals_by_mmdd`."""
	day_anomalies: List[ForecastDayAnomaly] = []
	years_counts: List[int] = []

	for dp in report.daily[:7]:
		if not dp.date or len(dp.date) < 10 or dp.temp_max_c is None or dp.temp_min_c is None:
			continue
		mm_dd = dp.date[5:10]
		norm = normals_by_mmdd.get(mm_dd)
		if norm is None:
			continue
		f_mean = 0.5 * (dp.temp_max_c + dp.temp_min_c)
		anom_mean = f_mean - norm.normal_mean_c
		anom_max = dp.temp_max_c - norm.normal_max_c
		years_counts.append(norm.years_sampled)
		day_anomalies.append(
			ForecastDayAnomaly(
				date=dp.date,
				forecast_max_c=round(dp.temp_max_c, 1),
				forecast_min_c=round(dp.temp_min_c, 1),
				forecast_mean_c=round(f_mean, 1),
				normal_max_c=round(norm.normal_max_c, 1),
				normal_min_c=round(norm.normal_min_c, 1),
				normal_mean_c=round(norm.normal_mean_c, 1),
				anomaly_mean_c=round(anom_mean, 1),
				anomaly_max_c=round(anom_max, 1),
				category=classify_anomaly_c(anom_mean),
			)
		)

	today_anom = day_anomalies[0].anomaly_mean_c if day_anomalies else None
	weekly_anom = (
		round(sum(d.anomaly_mean_c for d in day_anomalies) / len(day_anomalies), 1)
		if day_anomalies
		else None
	)
	weekly_cat = classify_anomaly_c(weekly_anom) if weekly_anom is not None else "near_normal"

	return ClimateAnomalyReport(
		location_name=report.location_name,
		latitude=report.latitude,
		longitude=report.longitude,
		years_sampled=max(years_counts) if years_counts else 0,
		today_anomaly_c=today_anom,
		weekly_mean_anomaly_c=weekly_anom,
		weekly_category=weekly_cat,
		days=day_anomalies,
	)


class ClimateNormalsCache:
	"""Weekly persistent JSON cache (`location + ISO year-week`) for 10-year climate normals."""

	FILENAME = "globalWeatherModels_climate_normals.json"

	def __init__(self, storage_dir: Optional[str] = None) -> None:
		self._storage_dir = storage_dir
		self._lock = threading.RLock()
		self._data: Dict[str, Dict[str, Dict[str, Any]]] = {}
		self._load()

	@property
	def file_path(self) -> Optional[str]:
		if not self._storage_dir:
			return None
		return os.path.join(self._storage_dir, self.FILENAME)

	@staticmethod
	def make_week_key(latitude: float, longitude: float, ref_date: dt_date) -> str:
		iso_y, iso_w, _ = ref_date.isocalendar()
		return f"{round(float(latitude), 2):.2f},{round(float(longitude), 2):.2f}|{iso_y}-W{iso_w:02d}"

	def _load(self) -> None:
		with self._lock:
			path = self.file_path
			if not path or not os.path.isfile(path):
				self._data = {}
				return
			try:
				with open(path, "r", encoding="utf-8") as fp:
					raw = json.load(fp)
				self._data = raw if isinstance(raw, dict) else {}
			except Exception:
				self._data = {}

	def _save(self) -> None:
		with self._lock:
			path = self.file_path
			if not path:
				return
			try:
				os.makedirs(os.path.dirname(path), exist_ok=True)
				tmp = f"{path}.tmp.{threading.get_ident()}"
				with open(tmp, "w", encoding="utf-8") as fp:
					json.dump(self._data, fp, ensure_ascii=False, indent=2)
				os.replace(tmp, path)
			except Exception:
				pass

	def get(self, latitude: float, longitude: float, ref_date: dt_date) -> Optional[Dict[str, CalendarDayNormal]]:
		key = self.make_week_key(latitude, longitude, ref_date)
		with self._lock:
			entry = self._data.get(key)
			if not isinstance(entry, dict) or not entry:
				return None
			out: Dict[str, CalendarDayNormal] = {}
			for mm_dd, item in entry.items():
				if isinstance(item, dict):
					out[mm_dd] = CalendarDayNormal(
						mm_dd=str(item.get("mm_dd") or mm_dd),
						years_sampled=int(item.get("years_sampled") or CLIMATE_YEARS_SPAN),
						normal_mean_c=float(item["normal_mean_c"]),
						normal_max_c=float(item["normal_max_c"]),
						normal_min_c=float(item["normal_min_c"]),
					)
			return out if out else None

	def put(
		self,
		latitude: float,
		longitude: float,
		ref_date: dt_date,
		normals: Dict[str, CalendarDayNormal],
	) -> None:
		key = self.make_week_key(latitude, longitude, ref_date)
		with self._lock:
			# Keep at most 40 location-week entries to prevent unbounded file growth
			if len(self._data) >= 40 and key not in self._data:
				oldest_key = next(iter(self._data.keys()))
				self._data.pop(oldest_key, None)
			self._data[key] = {k: asdict(v) for k, v in normals.items()}
			self._save()


def format_diff_and_climate_text(
	report: ForecastReport,
	diff_result: RunDiffResult,
	climate_report: Optional[ClimateAnomalyReport],
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	model_lbl = get_model_label(report.model_id, tr)
	title = (
		f"تقرير تغيرات التحديث الأخير والمقارنة بالمعدل المناخي - {report.location_name}"
		if lang == "ar"
		else f"Model Run-to-Run Diff & 10-Year Climate Anomaly Report - {report.location_name}"
	)
	lines: List[str] = [f"=== {title} ===", f"{tr('Weather Model')}: {model_lbl}", ""]

	# Section 1: Run-to-Run Diff
	lines.append(
		"--- أولاً: تغيرات التحديث الأخير للنموذج (Run-to-Run Diff) ---"
		if lang == "ar"
		else "--- 1. Latest Model Update Changes (Run-to-Run Diff) ---"
	)
	if not diff_result.has_previous_snapshot:
		lines.append(
			"تم حفظ اللقطة المرجعية الأولى لهذا الموقع والنموذج الآن. ستظهر فروق التحديثات تلقائيًا عند الجلب القادم بعد مرور 3 ساعات على الأقل."
			if lang == "ar"
			else "Initial baseline snapshot saved for this location and model. Run-to-run changes will appear once at least 3 hours have elapsed."
		)
	elif not diff_result.enough_time_elapsed:
		lines.append(
			f"مضى أقل من 3 ساعات على اللقطة المرجعية المحفوظة ({diff_result.elapsed_hours:.1f} ساعة)؛ يُحتسب فرق التحديث بعد مرور 3 ساعات على الأقل."
			if lang == "ar"
			else f"Less than 3 hours have elapsed since the reference snapshot ({diff_result.elapsed_hours:.1f} h); diffs activate after >= 3 hours."
		)
	elif not diff_result.items:
		lines.append(
			f"لا توجد تغيرات جوهرية في مخرجات {model_lbl} مقارنةً بتحديث قبل {max(3, int(round(diff_result.elapsed_hours)))} ساعة (ثبات عالٍ في التوقعات)."
			if lang == "ar"
			else f"No significant forecast shifts in {model_lbl} compared to the snapshot from {max(3, int(round(diff_result.elapsed_hours)))} hours ago (high run-to-run stability)."
		)
	else:
		for it in diff_result.items:
			lines.append(f"* {it.text_ar if lang == 'ar' else it.text_en}")
	lines.append("")

	# Section 2: 10-Year Climate Anomaly
	lines.append(
		"--- ثانيًا: المقارنة بالمعدل المناخي التاريخي (آخر 10 سنوات) ---"
		if lang == "ar"
		else "--- 2. Comparison Against 10-Year Historical Climate Normals ---"
	)
	if climate_report is None or not climate_report.days:
		lines.append(
			"تعذّر جلب بيانات الأرشيف المناخي العشري حاليًا."
			if lang == "ar"
			else "10-year historical climate archive data is currently unavailable."
		)
	else:
		if climate_report.today_anomaly_c is not None:
			today_desc = describe_anomaly(climate_report.today_anomaly_c, units, tr, lang)
			lines.append(
				f"حرارة اليوم: {today_desc}."
				if lang == "ar"
				else f"Today's temperature: {today_desc}."
			)
		if climate_report.weekly_mean_anomaly_c is not None:
			wk_desc = describe_anomaly(climate_report.weekly_mean_anomaly_c, units, tr, lang)
			lines.append(
				f"متوسط الأسبوع القادم: {wk_desc}."
				if lang == "ar"
				else f"7-day average: {wk_desc}."
			)
		for da in climate_report.days:
			sign = "+" if da.anomaly_mean_c >= 0 else "-"
			anom_str = f"{sign}{abs(da.anomaly_mean_c) * (1.8 if units.temperature == 'fahrenheit' else 1.0):.1f} {tr('°F') if units.temperature == 'fahrenheit' else tr('°C')}"
			lines.append(
				f"- {da.date}: {format_temp(da.forecast_max_c, units, tr)} / {format_temp(da.forecast_min_c, units, tr)} "
				f"({'المعدل' if lang == 'ar' else 'Normal'}: {format_temp(da.normal_max_c, units, tr)} / {format_temp(da.normal_min_c, units, tr)} | "
				f"{'الشذوذ' if lang == 'ar' else 'Anomaly'}: {anom_str})"
			)

	return "\n".join(lines).strip()


def format_diff_and_climate_html(
	report: ForecastReport,
	diff_result: RunDiffResult,
	climate_report: Optional[ClimateAnomalyReport],
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	plain = format_diff_and_climate_text(report, diff_result, climate_report, units, lang_preference)
	model_lbl = get_model_label(report.model_id, tr)

	title = (
		f"تغيرات التحديث الأخير والمعدل المناخي: {report.location_name}"
		if lang == "ar"
		else f"Run-to-Run Diff & Climate Normals: {report.location_name}"
	)
	h_diff = "تغيرات التحديث الأخير للنموذج (Run-to-Run Diff)" if lang == "ar" else "Latest Model Cycle Changes (Run-to-Run Diff)"
	h_clim = "المقارنة بالمعدل المناخي التاريخي (10 سنوات)" if lang == "ar" else "10-Year Historical Climate Anomaly"

	if not diff_result.has_previous_snapshot:
		diff_html = (
			"<p>تم حفظ اللقطة المرجعية الأولى لهذا الموقع والنموذج الآن. ستظهر فروق التحديثات تلقائيًا عند الجلب القادم بعد مرور 3 ساعات على الأقل.</p>"
			if lang == "ar"
			else "<p>Initial baseline snapshot saved for this location and model. Run-to-run changes will appear once at least 3 hours have elapsed.</p>"
		)
	elif not diff_result.enough_time_elapsed:
		diff_html = (
			f"<p>مضى أقل من 3 ساعات على اللقطة المرجعية المحفوظة ({diff_result.elapsed_hours:.1f} ساعة)؛ يُحتسب فرق التحديث بعد مرور 3 ساعات على الأقل.</p>"
			if lang == "ar"
			else f"<p>Less than 3 hours have elapsed since the reference snapshot ({diff_result.elapsed_hours:.1f} hours); diffs activate after at least 3 hours.</p>"
		)
	elif not diff_result.items:
		diff_html = (
			f"<p>لا توجد تغيرات جوهرية في مخرجات {e(model_lbl)} مقارنةً بتحديث قبل {max(3, int(round(diff_result.elapsed_hours)))} ساعة (ثبات عالٍ في مسار التوقعات).</p>"
			if lang == "ar"
			else f"<p>No significant shifts in {e(model_lbl)} compared to {max(3, int(round(diff_result.elapsed_hours)))} hours ago (high forecast consistency).</p>"
		)
	else:
		lis = "".join(f"<li>{e(it.text_ar if lang == 'ar' else it.text_en)}</li>" for it in diff_result.items)
		diff_html = f"<ul>{lis}</ul>"

	if climate_report is None or not climate_report.days:
		clim_html = (
			"<p>تعذّر جلب بيانات الأرشيف المناخي العشري حاليًا.</p>"
			if lang == "ar"
			else "<p>10-year historical climate archive data is currently unavailable.</p>"
		)
	else:
		summary_ps: List[str] = []
		if climate_report.today_anomaly_c is not None:
			td = describe_anomaly(climate_report.today_anomaly_c, units, tr, lang)
			summary_ps.append(
				f"<p><strong>{'حرارة اليوم مقارنة بالمعدل' if lang == 'ar' else 'Today vs Normal'}:</strong> {e(td)}.</p>"
			)
		if climate_report.weekly_mean_anomaly_c is not None:
			wd = describe_anomaly(climate_report.weekly_mean_anomaly_c, units, tr, lang)
			summary_ps.append(
				f"<p><strong>{'متوسط الـ 7 أيام القادمة' if lang == 'ar' else '7-Day Mean Anomaly'}:</strong> {e(wd)}.</p>"
			)

		if lang == "ar":
			cols = ("التاريخ", "العظمى / الصغرى المتوقعة", "المعدل التاريخي (10 سنوات)", "الشذوذ الحراري (الفرق)")
		else:
			cols = ("Date", "Forecast High / Low", "10-Year Historical Normal", "Temperature Anomaly")
		ths = "".join(f"<th scope=\"col\">{e(c)}</th>" for c in cols)
		rows: List[str] = []
		u_lbl = tr("°F") if units.temperature == "fahrenheit" else tr("°C")
		scale = 1.8 if units.temperature == "fahrenheit" else 1.0
		for da in climate_report.days:
			sign = "+" if da.anomaly_mean_c >= 0 else "-"
			anom_cell = f"{sign}{abs(da.anomaly_mean_c) * scale:.1f} {u_lbl} ({describe_anomaly(da.anomaly_mean_c, units, tr, lang)})"
			rows.append(
				f"<tr><th scope=\"row\">{e(da.date)}</th>"
				f"<td>{e(format_temp(da.forecast_max_c, units, tr))} / {e(format_temp(da.forecast_min_c, units, tr))}</td>"
				f"<td>{e(format_temp(da.normal_max_c, units, tr))} / {e(format_temp(da.normal_min_c, units, tr))}</td>"
				f"<td>{e(anom_cell)}</td></tr>"
			)
		clim_html = (
			"".join(summary_ps)
			+ f"<table border=\"1\"><caption>{e(h_clim)}</caption>"
			+ f"<thead><tr>{ths}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
		)

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{_build_copy_script_and_button(plain, tr)}"
		f"<p><strong>{e(tr('Weather Model'))}:</strong> {e(model_lbl)}</p>"
		f"<h2>{e(h_diff)}</h2>{diff_html}"
		f"<h2>{e(h_clim)}</h2>{clim_html}"
		"</body></html>"
	)
