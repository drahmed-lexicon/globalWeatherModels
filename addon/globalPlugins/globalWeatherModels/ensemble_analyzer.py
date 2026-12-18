# -*- coding: utf-8 -*-
"""14-Day Ensemble Probabilistic Weather Analyzer (`ensemble_analyzer.py`) for NVDA (v1.7.0).

Queries Open-Meteo Ensemble API (`https://ensemble-api.open-meteo.com/v1/ensemble`) for 14-day
multi-member NWP ensembles (ECMWF IFS 51-member, NOAA GEFS 31-member, DWD ICON-EPS 40-member,
CMC GEPS 21-member) and computes member agreement percentages, percentiles/spread, and confidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date as dt_date
import html
import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .weather_data import (
	N_,
	UnitPreferences,
	_build_copy_script_and_button,
	format_precip,
	format_temp,
	format_wind_speed,
	get_translator,
)

ENSEMBLE_API_URL = "https://ensemble-api.open-meteo.com/v1/ensemble"

ENSEMBLE_MODELS: Tuple[Tuple[str, str, str], ...] = (
	("ecmwf_ifs025", N_("ECMWF IFS Ensemble (51 members)"), "مجموعة النموذج الأوروبي ECMWF (51 عضوًا)"),
	("gfs_seamless", N_("NOAA GEFS Ensemble (31 members)"), "مجموعة النموذج الأمريكي NOAA GEFS (31 عضوًا)"),
	("icon_seamless", N_("DWD ICON-EPS Ensemble (40 members)"), "مجموعة النموذج الألماني DWD ICON (40 عضوًا)"),
	("gem_global", N_("CMC GEPS Ensemble (21 members)"), "مجموعة النموذج الكندي CMC GEPS (21 عضوًا)"),
)

ENSEMBLE_MODEL_MAP_FROM_DETERMINISTIC: Dict[str, str] = {
	"ecmwf_ifs025": "ecmwf_ifs025",
	"gfs_global": "gfs_seamless",
	"icon_global": "icon_seamless",
	"gem_global": "gem_global",
}

_WEEKDAYS_AR = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
_WEEKDAYS_EN = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def resolve_ensemble_model_id(preferred_ensemble_model: str, active_deterministic_model: str = "") -> str:
	valid_ids = {m[0] for m in ENSEMBLE_MODELS}
	if preferred_ensemble_model in valid_ids:
		return preferred_ensemble_model
	if preferred_ensemble_model == "auto" and active_deterministic_model in ENSEMBLE_MODEL_MAP_FROM_DETERMINISTIC:
		return ENSEMBLE_MODEL_MAP_FROM_DETERMINISTIC[active_deterministic_model]
	if active_deterministic_model in ENSEMBLE_MODEL_MAP_FROM_DETERMINISTIC:
		return ENSEMBLE_MODEL_MAP_FROM_DETERMINISTIC[active_deterministic_model]
	return "ecmwf_ifs025"


def get_ensemble_model_label(ens_model_id: str, lang: str = "ar") -> str:
	for mid, lbl_en, lbl_ar in ENSEMBLE_MODELS:
		if mid == ens_model_id:
			return lbl_ar if lang == "ar" else lbl_en
	return ens_model_id


def _format_day_label(iso_date: str, lang: str) -> str:
	try:
		y, m, d = (int(p) for p in iso_date.split("-")[:3])
		w = dt_date(y, m, d).weekday()
		name = _WEEKDAYS_AR[w] if lang == "ar" else _WEEKDAYS_EN[w]
		return f"{name} {iso_date}"
	except Exception:
		return iso_date


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
	"""Linear interpolation percentile (`q` in `[0.0, 1.0]`) on pre-sorted values."""
	n = len(sorted_vals)
	if n == 0:
		return 0.0
	if n == 1:
		return float(sorted_vals[0])
	pos = max(0.0, min(1.0, float(q))) * (n - 1)
	i0 = int(math.floor(pos))
	i1 = min(n - 1, i0 + 1)
	frac = pos - i0
	return float(sorted_vals[i0]) * (1.0 - frac) + float(sorted_vals[i1]) * frac


@dataclass
class EnsembleDaySummary:
	"""Probabilistic statistics across all ensemble members for a single calendar day."""

	date: str
	members_count: int
	rain_members_1mm: int
	rain_prob_1mm_pct: float
	heavy_rain_members_10mm: int
	heavy_rain_prob_10mm_pct: float
	precip_min_mm: float
	precip_median_mm: float
	precip_p90_mm: float
	precip_max_mm: float
	tmax_min_c: Optional[float] = None
	tmax_p25_c: Optional[float] = None
	tmax_median_c: Optional[float] = None
	tmax_p75_c: Optional[float] = None
	tmax_max_c: Optional[float] = None
	tmax_spread_c: float = 0.0
	tmin_min_c: Optional[float] = None
	tmin_median_c: Optional[float] = None
	tmin_max_c: Optional[float] = None
	tmin_spread_c: float = 0.0
	wind_median_kmh: Optional[float] = None
	wind_max_kmh: Optional[float] = None
	confidence: str = "high"  # "high" | "moderate" | "low"


@dataclass
class EnsembleForecastReport:
	"""Complete 14-day probabilistic ensemble report."""

	location_name: str
	latitude: float
	longitude: float
	ensemble_model_id: str
	timezone: str
	members_count: int
	days: List[EnsembleDaySummary] = field(default_factory=list)


def _extract_member_arrays(section: Dict[str, Any], var_prefix: str) -> List[List[Optional[float]]]:
	"""Extracts all control & perturbed member series matching `var_prefix` from an Open-Meteo payload."""
	series_list: List[List[Optional[float]]] = []
	for key in sorted(section.keys()):
		if key == var_prefix or (
			key.startswith(var_prefix + "_")
			and ("member" in key or key.endswith("_ensemble") or not key[len(var_prefix) + 1 :].startswith(("min", "max", "mean", "sum")))
		):
			arr = section.get(key)
			if isinstance(arr, list):
				parsed: List[Optional[float]] = []
				for val in arr:
					if val is None:
						parsed.append(None)
					else:
						try:
							parsed.append(float(val))
						except (TypeError, ValueError):
							parsed.append(None)
				if any(v is not None for v in parsed):
					series_list.append(parsed)
	return series_list


def _classify_daily_confidence(
	tmax_spread_c: float,
	tmax_iqr_c: float,
	rain_prob_pct: float,
	precip_spread_mm: float,
) -> str:
	"""Determines 'high', 'moderate', or 'low' ensemble confidence from member dispersion."""
	ambiguous_rain = 25.0 <= rain_prob_pct <= 70.0 and precip_spread_mm >= 6.0
	if tmax_spread_c >= 7.5 or tmax_iqr_c >= 3.5 or precip_spread_mm >= 18.0:
		return "low"
	if tmax_spread_c >= 4.2 or tmax_iqr_c >= 2.0 or ambiguous_rain or precip_spread_mm >= 8.0:
		return "moderate"
	return "high"


def confidence_label(tier: str, lang: str) -> str:
	if lang == "ar":
		return {"high": "ثقة عالية", "moderate": "ثقة متوسطة", "low": "ثقة منخفضة (تشتت واسع)"}.get(tier, "ثقة متوسطة")
	return {"high": "High Confidence", "moderate": "Moderate Confidence", "low": "Low Confidence (Wide Spread)"}.get(
		tier, "Moderate Confidence"
	)


def parse_ensemble_payload(
	payload: Dict[str, Any],
	location_name: str,
	latitude: float,
	longitude: float,
	ensemble_model_id: str,
) -> EnsembleForecastReport:
	"""Parses Open-Meteo `/v1/ensemble` daily (or hourly fallback) JSON into an `EnsembleForecastReport`."""
	daily_raw = payload.get("daily")
	timezone = str(payload.get("timezone") or "UTC")

	# Primary path: daily member arrays
	if isinstance(daily_raw, dict) and isinstance(daily_raw.get("time"), list) and daily_raw["time"]:
		dates: List[str] = [str(d) for d in daily_raw["time"][:14]]
		tmax_members = _extract_member_arrays(daily_raw, "temperature_2m_max")
		tmin_members = _extract_member_arrays(daily_raw, "temperature_2m_min")
		precip_members = _extract_member_arrays(daily_raw, "precipitation_sum")
		wind_members = _extract_member_arrays(daily_raw, "wind_speed_10m_max")
	else:
		# Automatic aggregation fallback if endpoint returned hourly member arrays
		hourly_raw = payload.get("hourly") or {}
		h_times = hourly_raw.get("time") if isinstance(hourly_raw.get("time"), list) else []
		temp_h = _extract_member_arrays(hourly_raw, "temperature_2m")
		precip_h = _extract_member_arrays(hourly_raw, "precipitation")
		wind_h = _extract_member_arrays(hourly_raw, "wind_speed_10m")

		day_buckets: Dict[str, List[int]] = {}
		for idx, ts in enumerate(h_times):
			d_str = str(ts)[:10]
			if len(d_str) == 10:
				day_buckets.setdefault(d_str, []).append(idx)
		dates = sorted(day_buckets.keys())[:14]

		n_m_t = len(temp_h)
		tmax_members = [[] for _ in range(n_m_t)]
		tmin_members = [[] for _ in range(n_m_t)]
		precip_members = [[] for _ in range(len(precip_h))]
		wind_members = [[] for _ in range(len(wind_h))]

		for d_str in dates:
			idxs = day_buckets[d_str]
			for m_i, m_arr in enumerate(temp_h):
				vals = [m_arr[k] for k in idxs if k < len(m_arr) and m_arr[k] is not None]
				tmax_members[m_i].append(max(vals) if vals else None)  # type: ignore[arg-type]
				tmin_members[m_i].append(min(vals) if vals else None)  # type: ignore[arg-type]
			for m_i, m_arr in enumerate(precip_h):
				vals = [m_arr[k] for k in idxs if k < len(m_arr) and m_arr[k] is not None]
				precip_members[m_i].append(sum(vals) if vals else 0.0)  # type: ignore[arg-type]
			for m_i, m_arr in enumerate(wind_h):
				vals = [m_arr[k] for k in idxs if k < len(m_arr) and m_arr[k] is not None]
				wind_members[m_i].append(max(vals) if vals else None)  # type: ignore[arg-type]

	max_members_count = max(
		len(tmax_members),
		len(tmin_members),
		len(precip_members),
		len(wind_members),
		0,
	)

	day_summaries: List[EnsembleDaySummary] = []
	for d_idx, d_str in enumerate(dates):
		tmax_vals = sorted(
			float(m[d_idx]) for m in tmax_members if d_idx < len(m) and m[d_idx] is not None  # type: ignore[arg-type]
		)
		tmin_vals = sorted(
			float(m[d_idx]) for m in tmin_members if d_idx < len(m) and m[d_idx] is not None  # type: ignore[arg-type]
		)
		pr_vals = sorted(
			max(0.0, float(m[d_idx])) for m in precip_members if d_idx < len(m) and m[d_idx] is not None  # type: ignore[arg-type]
		)
		w_vals = sorted(
			max(0.0, float(m[d_idx])) for m in wind_members if d_idx < len(m) and m[d_idx] is not None  # type: ignore[arg-type]
		)

		eff_count = max(len(pr_vals), len(tmax_vals), len(tmin_vals), 1)
		rain_1mm = sum(1 for v in pr_vals if v >= 1.0)
		rain_10mm = sum(1 for v in pr_vals if v >= 10.0)
		pr_denom = max(1, len(pr_vals))
		prob_1mm = (rain_1mm * 100.0) / float(pr_denom) if pr_vals else 0.0
		prob_10mm = (rain_10mm * 100.0) / float(pr_denom) if pr_vals else 0.0

		p_min = pr_vals[0] if pr_vals else 0.0
		p_med = _percentile(pr_vals, 0.50) if pr_vals else 0.0
		p_90 = _percentile(pr_vals, 0.90) if pr_vals else 0.0
		p_max = pr_vals[-1] if pr_vals else 0.0

		tmax_min = tmax_vals[0] if tmax_vals else None
		tmax_p25 = _percentile(tmax_vals, 0.25) if tmax_vals else None
		tmax_med = _percentile(tmax_vals, 0.50) if tmax_vals else None
		tmax_p75 = _percentile(tmax_vals, 0.75) if tmax_vals else None
		tmax_max = tmax_vals[-1] if tmax_vals else None
		tmax_spread = (tmax_max - tmax_min) if (tmax_max is not None and tmax_min is not None) else 0.0
		tmax_iqr = (tmax_p75 - tmax_p25) if (tmax_p75 is not None and tmax_p25 is not None) else 0.0

		tmin_min = tmin_vals[0] if tmin_vals else None
		tmin_med = _percentile(tmin_vals, 0.50) if tmin_vals else None
		tmin_max = tmin_vals[-1] if tmin_vals else None
		tmin_spread = (tmin_max - tmin_min) if (tmin_max is not None and tmin_min is not None) else 0.0

		w_med = _percentile(w_vals, 0.50) if w_vals else None
		w_max = w_vals[-1] if w_vals else None

		conf = _classify_daily_confidence(
			tmax_spread_c=tmax_spread,
			tmax_iqr_c=tmax_iqr,
			rain_prob_pct=prob_1mm,
			precip_spread_mm=(p_max - p_min),
		)

		day_summaries.append(
			EnsembleDaySummary(
				date=d_str,
				members_count=eff_count,
				rain_members_1mm=rain_1mm,
				rain_prob_1mm_pct=round(prob_1mm, 1),
				heavy_rain_members_10mm=rain_10mm,
				heavy_rain_prob_10mm_pct=round(prob_10mm, 1),
				precip_min_mm=round(p_min, 1),
				precip_median_mm=round(p_med, 1),
				precip_p90_mm=round(p_90, 1),
				precip_max_mm=round(p_max, 1),
				tmax_min_c=round(tmax_min, 1) if tmax_min is not None else None,
				tmax_p25_c=round(tmax_p25, 1) if tmax_p25 is not None else None,
				tmax_median_c=round(tmax_med, 1) if tmax_med is not None else None,
				tmax_p75_c=round(tmax_p75, 1) if tmax_p75 is not None else None,
				tmax_max_c=round(tmax_max, 1) if tmax_max is not None else None,
				tmax_spread_c=round(tmax_spread, 1),
				tmin_min_c=round(tmin_min, 1) if tmin_min is not None else None,
				tmin_median_c=round(tmin_med, 1) if tmin_med is not None else None,
				tmin_max_c=round(tmin_max, 1) if tmin_max is not None else None,
				tmin_spread_c=round(tmin_spread, 1),
				wind_median_kmh=round(w_med, 1) if w_med is not None else None,
				wind_max_kmh=round(w_max, 1) if w_max is not None else None,
				confidence=conf,
			)
		)

	return EnsembleForecastReport(
		location_name=location_name,
		latitude=float(payload.get("latitude", latitude)),
		longitude=float(payload.get("longitude", longitude)),
		ensemble_model_id=ensemble_model_id,
		timezone=timezone,
		members_count=max_members_count,
		days=day_summaries,
	)


def _build_ensemble_highlights(
	report: EnsembleForecastReport,
	units: UnitPreferences,
	tr: Callable[[str], str],
	lang: str,
) -> List[str]:
	highlights: List[str] = []
	if not report.days:
		return highlights

	# Notable rain days (>= 25% member agreement)
	wet_days = [d for d in report.days if d.rain_prob_1mm_pct >= 25.0]
	if wet_days:
		for wd in wet_days[:5]:
			day_lbl = _format_day_label(wd.date, lang)
			med_p = format_precip(wd.precip_median_mm, units, tr)
			max_p = format_precip(wd.precip_max_mm, units, tr)
			if lang == "ar":
				heavy_note = (
					f"، بينهم {wd.heavy_rain_members_10mm} عضوًا ({wd.heavy_rain_prob_10mm_pct:.0f}%) يتوقعون أمطارًا غزيرة تتجاوز 10 مم"
					if wd.heavy_rain_members_10mm > 0
					else ""
				)
				highlights.append(
					f"{day_lbl}: {wd.rain_members_1mm} من أصل {wd.members_count} عضوًا — بنسبة {wd.rain_prob_1mm_pct:.0f}% — "
					f"يتفقون على هطول أمطار >= 1 مم (الوسيط {med_p}، وأعلى عضو {max_p}{heavy_note})."
				)
			else:
				heavy_en = (
					f", with {wd.heavy_rain_members_10mm} members ({wd.heavy_rain_prob_10mm_pct:.0f}%) projecting >= 10 mm heavy rain"
					if wd.heavy_rain_members_10mm > 0
					else ""
				)
				highlights.append(
					f"{day_lbl}: {wd.rain_members_1mm} of {wd.members_count} members ({wd.rain_prob_1mm_pct:.0f}%) "
					f"agree on precipitation >= 1 mm (median {med_p}, wettest member {max_p}{heavy_en})."
				)
	else:
		highlights.append(
			"يتفق أغلب أعضاء المجموعة على سيادة أجواء جافة خلال الـ 14 يومًا القادمة مع احتمالات هطول دون 25%."
			if lang == "ar"
			else "Ensemble members strongly favor dry conditions across the next 14 days (rain probability below 25%)."
		)

	# Week-1 vs Week-2 spread comparison
	w1 = report.days[:7]
	w2 = report.days[7:14]
	if w1 and w2:
		avg_sp_w1 = sum(d.tmax_spread_c for d in w1) / len(w1)
		avg_sp_w2 = sum(d.tmax_spread_c for d in w2) / len(w2)
		sp1_disp = avg_sp_w1 * (1.8 if units.temperature == "fahrenheit" else 1.0)
		sp2_disp = avg_sp_w2 * (1.8 if units.temperature == "fahrenheit" else 1.0)
		u_lbl = tr("°F") if units.temperature == "fahrenheit" else tr("°C")
		if lang == "ar":
			highlights.append(
				f"تشتت أعضاء المجموعة للحرارة العظمى: يبلغ متوسط المدى في الأسبوع الأول {sp1_disp:.1f} {u_lbl}، "
				f"ويتسع في الأسبوع الثاني إلى {sp2_disp:.1f} {u_lbl}."
			)
		else:
			highlights.append(
				f"Ensemble high-temperature spread averages {sp1_disp:.1f} {u_lbl} during Week 1 "
				f"and widens to {sp2_disp:.1f} {u_lbl} in Week 2."
			)
	return highlights


def format_ensemble_report_text(
	report: EnsembleForecastReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	model_lbl = get_ensemble_model_label(report.ensemble_model_id, lang)
	title = (
		f"توقعات المجموعات والاحتمالات لـ 14 يومًا - {report.location_name}"
		if lang == "ar"
		else f"14-Day Ensemble Probabilistic Forecast - {report.location_name}"
	)
	lines = [
		f"=== {title} ===",
		f"{'النموذج' if lang == 'ar' else 'Ensemble Model'}: {model_lbl} ({report.members_count} {'عضوًا' if lang == 'ar' else 'members'})",
		"",
	]
	for hl in _build_ensemble_highlights(report, units, tr, lang):
		lines.append(f"* {hl}")
	lines.append("")
	for d in report.days:
		day_lbl = _format_day_label(d.date, lang)
		tmax_med = format_temp(d.tmax_median_c, units, tr)
		tmax_rng = f"{format_temp(d.tmax_min_c, units, tr)} .. {format_temp(d.tmax_max_c, units, tr)}"
		tmin_med = format_temp(d.tmin_median_c, units, tr)
		conf_lbl = confidence_label(d.confidence, lang)
		if lang == "ar":
			lines.append(
				f"- {day_lbl}: العظمى الوسيطة {tmax_med} (النطاق {tmax_rng}) | الصغرى الوسيطة {tmin_med} | "
				f"احتمال المطر {d.rain_prob_1mm_pct:.0f}% ({d.rain_members_1mm}/{d.members_count} عضوًا، الوسيط {format_precip(d.precip_median_mm, units, tr)}) | {conf_lbl}"
			)
		else:
			lines.append(
				f"- {day_lbl}: Median High {tmax_med} (range {tmax_rng}) | Median Low {tmin_med} | "
				f"Rain >=1mm: {d.rain_prob_1mm_pct:.0f}% ({d.rain_members_1mm}/{d.members_count} members, median {format_precip(d.precip_median_mm, units, tr)}) | {conf_lbl}"
			)
	return "\n".join(lines).strip()


def format_ensemble_report_html(
	report: EnsembleForecastReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	model_lbl = get_ensemble_model_label(report.ensemble_model_id, lang)
	plain_text = format_ensemble_report_text(report, units, lang_preference)

	title = (
		f"توقعات المجموعات والاحتمالات لـ 14 يومًا: {report.location_name}"
		if lang == "ar"
		else f"14-Day Ensemble & Probabilistic Forecast: {report.location_name}"
	)
	sec1_title = "ملخص احتمالات الأعضاء وتشتت التوقعات" if lang == "ar" else "Ensemble Agreement & Spread Highlights"
	sec2_title = "جدول احتمالات الـ 14 يومًا القادمة" if lang == "ar" else "14-Day Probabilistic Breakdown"

	highlights = _build_ensemble_highlights(report, units, tr, lang)
	hl_html = "".join(f"<li>{e(h)}</li>" for h in highlights)

	if lang == "ar":
		headers = (
			"اليوم والتاريخ",
			"وسيط العظمى (النطاق بين الأعضاء)",
			"وسيط الصغرى (النطاق)",
			"احتمال الأمطار >= 1 مم",
			"كمية الهطول (وسيط / أقصى عضو)",
			"وسيط الرياح",
			"مؤشر الثقة",
		)
	else:
		headers = (
			"Day & Date",
			"Median High (Member Range)",
			"Median Low (Range)",
			"Rain Prob. (>= 1 mm)",
			"Precip (Median / Max Member)",
			"Median Wind",
			"Confidence",
		)

	th_html = "".join(f"<th scope=\"col\">{e(h)}</th>" for h in headers)
	rows_html: List[str] = []
	for d in report.days:
		day_lbl = _format_day_label(d.date, lang)
		tmax_cell = (
			f"{format_temp(d.tmax_median_c, units, tr)} "
			f"({format_temp(d.tmax_min_c, units, tr)} – {format_temp(d.tmax_max_c, units, tr)})"
		)
		tmin_cell = (
			f"{format_temp(d.tmin_median_c, units, tr)} "
			f"({format_temp(d.tmin_min_c, units, tr)} – {format_temp(d.tmin_max_c, units, tr)})"
		)
		rain_cell = f"{d.rain_prob_1mm_pct:.0f}% ({d.rain_members_1mm}/{d.members_count})"
		p_cell = f"{format_precip(d.precip_median_mm, units, tr)} / {format_precip(d.precip_max_mm, units, tr)}"
		w_cell = format_wind_speed(d.wind_median_kmh, units, tr)
		conf_cell = confidence_label(d.confidence, lang)
		rows_html.append(
			f"<tr><th scope=\"row\">{e(day_lbl)}</th>"
			f"<td>{e(tmax_cell)}</td>"
			f"<td>{e(tmin_cell)}</td>"
			f"<td>{e(rain_cell)}</td>"
			f"<td>{e(p_cell)}</td>"
			f"<td>{e(w_cell)}</td>"
			f"<td>{e(conf_cell)}</td></tr>"
		)

	meta_p = (
		f"<p><strong>{'منظومة المجموعة' if lang == 'ar' else 'Ensemble System'}:</strong> "
		f"{e(model_lbl)} — {report.members_count} {'عضوًا عدديًا' if lang == 'ar' else 'ensemble members'}</p>"
	)
	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{_build_copy_script_and_button(plain_text, tr)}"
		f"{meta_p}"
		f"<h2>{e(sec1_title)}</h2><ul>{hl_html}</ul>"
		f"<h2>{e(sec2_title)}</h2>"
		f"<table border=\"1\"><caption>{e(sec2_title)}</caption>"
		f"<thead><tr>{th_html}</tr></thead>"
		f"<tbody>{''.join(rows_html)}</tbody></table>"
		"</body></html>"
	)
