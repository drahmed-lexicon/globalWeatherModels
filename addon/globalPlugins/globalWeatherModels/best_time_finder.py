# -*- coding: utf-8 -*-
"""Best Time Finder (`best_time_finder.py`): identifies optimal 2-3 hour windows over the next 24-48 hours.

Reuses already-fetched hourly ForecastReport (and optional AirQualityReport) to recommend:
  1. Best window for Outdoor Walking / Sports (comfortable apparent temp, dry, low dust, calm wind, moderate UV).
  2. Best window for Road Travel / Driving (high visibility, fog/storm-free, low gusts, dry roads).
"""

from __future__ import annotations

from dataclasses import dataclass
import html
from typing import Dict, List, Optional, Tuple

from .weather_data import (
	AirQualityReport,
	ForecastReport,
	HourlyForecastPoint,
	UnitPreferences,
	_build_copy_script_and_button,
	_short_time,
	format_precip,
	format_temp,
	format_wind_speed,
	get_translator,
)

_STORM_WMO_CODES = frozenset({65, 67, 75, 82, 86, 95, 96, 99})
_FOG_WMO_CODES = frozenset({45, 48})


@dataclass
class TimeWindowCandidate:
	activity: str  # "outdoor" | "travel"
	start_time: str
	end_time: str
	hours_count: int
	score: int
	avg_apparent_c: Optional[float] = None
	avg_wind_kmh: Optional[float] = None
	max_gust_kmh: Optional[float] = None
	total_precip_mm: float = 0.0
	max_dust_ugm3: Optional[float] = None
	min_visibility_km: Optional[float] = None
	max_uv: Optional[float] = None
	reason_ar: str = ""
	reason_en: str = ""


@dataclass
class BestTimeReport:
	location_name: str
	model_id: str
	hours_scanned: int
	outdoor_best: Optional[TimeWindowCandidate] = None
	outdoor_alt: Optional[TimeWindowCandidate] = None
	travel_best: Optional[TimeWindowCandidate] = None
	travel_alt: Optional[TimeWindowCandidate] = None


def _hour_of_day(iso_str: str) -> Optional[int]:
	if "T" in iso_str:
		try:
			return int(iso_str.split("T", 1)[1][:2])
		except ValueError:
			return None
	return None


def _score_outdoor_window(
	window: List[HourlyForecastPoint],
	dust_by_time: Dict[str, Optional[float]],
) -> TimeWindowCandidate:
	score = 100.0
	app_vals: List[float] = []
	wind_vals: List[float] = []
	gust_vals: List[float] = []
	dust_vals: List[float] = []
	uv_vals: List[float] = []
	precip_sum = 0.0
	storm_hit = False

	for hp in window:
		t_app = hp.apparent_temperature_c if hp.apparent_temperature_c is not None else hp.temperature_c
		if t_app is not None:
			app_vals.append(t_app)
			if 16.0 <= t_app <= 26.0:
				pass
			elif t_app < 16.0:
				score -= min(35.0, (16.0 - t_app) * 2.2)
			else:
				score -= min(40.0, (t_app - 26.0) * 2.6)

		if hp.precipitation_mm is not None and hp.precipitation_mm > 0.0:
			precip_sum += hp.precipitation_mm
			score -= min(35.0, 12.0 + hp.precipitation_mm * 6.0)
		if hp.precip_prob_pct is not None and hp.precip_prob_pct >= 40.0:
			score -= min(20.0, (hp.precip_prob_pct - 30.0) * 0.28)

		if hp.wind_speed_kmh is not None:
			wind_vals.append(hp.wind_speed_kmh)
			if hp.wind_speed_kmh > 20.0:
				score -= min(22.0, (hp.wind_speed_kmh - 20.0) * 0.7)
		if hp.wind_gusts_kmh is not None:
			gust_vals.append(hp.wind_gusts_kmh)
			if hp.wind_gusts_kmh > 35.0:
				score -= min(18.0, (hp.wind_gusts_kmh - 35.0) * 0.45)

		if hp.uv_index is not None:
			uv_vals.append(hp.uv_index)
			if hp.uv_index > 6.0:
				score -= min(18.0, (hp.uv_index - 6.0) * 3.5)

		dust_v = dust_by_time.get(hp.time)
		if dust_v is not None:
			dust_vals.append(dust_v)
			if dust_v >= 50.0:
				score -= min(30.0, (dust_v - 40.0) * 0.25)

		if hp.weather_code in _STORM_WMO_CODES:
			storm_hit = True
			score -= 30.0

		hr = _hour_of_day(hp.time)
		if hr is not None and (hr < 6 or hr >= 22):
			score -= 10.0  # Slight preference for daytime/evening over deep night

	avg_app = round(sum(app_vals) / len(app_vals), 1) if app_vals else None
	avg_wind = round(sum(wind_vals) / len(wind_vals), 1) if wind_vals else None
	max_gust = round(max(gust_vals), 1) if gust_vals else None
	max_dust = round(max(dust_vals), 1) if dust_vals else None
	max_uv = round(max(uv_vals), 1) if uv_vals else None

	reasons_ar: List[str] = []
	reasons_en: List[str] = []
	if avg_app is not None and 16.0 <= avg_app <= 26.0:
		reasons_ar.append("حرارة محسوسة معتدلة")
		reasons_en.append("comfortable apparent temperature")
	if precip_sum <= 0.05 and not storm_hit:
		reasons_ar.append("أجواء جافة بلا أمطار")
		reasons_en.append("dry conditions")
	if avg_wind is not None and avg_wind <= 20.0:
		reasons_ar.append("رياح هادئة")
		reasons_en.append("calm winds")
	if max_dust is not None and max_dust < 50.0:
		reasons_ar.append("غبار منخفض")
		reasons_en.append("low dust")
	if max_uv is not None and max_uv <= 6.0:
		reasons_ar.append("أشعة فوق بنفسجية معتدلة")
		reasons_en.append("moderate UV")
	if not reasons_ar:
		reasons_ar.append("أفضل توازن متاح خلال الفترة القادمة")
		reasons_en.append("best available balance in the upcoming period")

	return TimeWindowCandidate(
		activity="outdoor",
		start_time=window[0].time,
		end_time=window[-1].time,
		hours_count=len(window),
		score=max(0, min(100, int(round(score)))),
		avg_apparent_c=avg_app,
		avg_wind_kmh=avg_wind,
		max_gust_kmh=max_gust,
		total_precip_mm=round(precip_sum, 1),
		max_dust_ugm3=max_dust,
		max_uv=max_uv,
		reason_ar="، ".join(reasons_ar),
		reason_en=", ".join(reasons_en),
	)


def _score_travel_window(
	window: List[HourlyForecastPoint],
	dust_by_time: Dict[str, Optional[float]],
) -> TimeWindowCandidate:
	score = 100.0
	vis_vals: List[float] = []
	wind_vals: List[float] = []
	gust_vals: List[float] = []
	dust_vals: List[float] = []
	precip_sum = 0.0
	fog_hit = False
	storm_hit = False

	for hp in window:
		if hp.visibility_m is not None:
			vis_km = hp.visibility_m / 1000.0
			vis_vals.append(vis_km)
			if vis_km < 8.0:
				score -= min(38.0, (8.0 - vis_km) * 5.0)
		if hp.weather_code in _FOG_WMO_CODES:
			fog_hit = True
			score -= 30.0
		if hp.weather_code in _STORM_WMO_CODES:
			storm_hit = True
			score -= 35.0
		if hp.precipitation_mm is not None and hp.precipitation_mm > 0.0:
			precip_sum += hp.precipitation_mm
			score -= min(28.0, hp.precipitation_mm * 5.0)
		if hp.wind_speed_kmh is not None:
			wind_vals.append(hp.wind_speed_kmh)
		if hp.wind_gusts_kmh is not None:
			gust_vals.append(hp.wind_gusts_kmh)
			if hp.wind_gusts_kmh > 35.0:
				score -= min(28.0, (hp.wind_gusts_kmh - 35.0) * 0.7)
		dust_v = dust_by_time.get(hp.time)
		if dust_v is not None:
			dust_vals.append(dust_v)
			if dust_v >= 100.0:
				score -= min(25.0, (dust_v - 80.0) * 0.2)

	min_vis = round(min(vis_vals), 1) if vis_vals else None
	avg_wind = round(sum(wind_vals) / len(wind_vals), 1) if wind_vals else None
	max_gust = round(max(gust_vals), 1) if gust_vals else None
	max_dust = round(max(dust_vals), 1) if dust_vals else None

	reasons_ar: List[str] = []
	reasons_en: List[str] = []
	if not fog_hit and (min_vis is None or min_vis >= 8.0):
		reasons_ar.append("رؤية أفقية عالية وخلو من الضباب")
		reasons_en.append("high visibility and fog-free")
	if not storm_hit and precip_sum <= 0.2:
		reasons_ar.append("طرق جافة بلا عواصف")
		reasons_en.append("dry storm-free roads")
	if max_gust is None or max_gust <= 35.0:
		reasons_ar.append("هبات رياح جانبية منخفضة")
		reasons_en.append("low crosswind gusts")
	if not reasons_ar:
		reasons_ar.append("أكثر الساعات أمانًا للقيادة ضمن التوقعات")
		reasons_en.append("safest available driving window in the forecast")

	return TimeWindowCandidate(
		activity="travel",
		start_time=window[0].time,
		end_time=window[-1].time,
		hours_count=len(window),
		score=max(0, min(100, int(round(score)))),
		avg_wind_kmh=avg_wind,
		max_gust_kmh=max_gust,
		total_precip_mm=round(precip_sum, 1),
		max_dust_ugm3=max_dust,
		min_visibility_km=min_vis,
		reason_ar="، ".join(reasons_ar),
		reason_en=", ".join(reasons_en),
	)


def _pick_best_and_alt(
	candidates: List[Tuple[int, TimeWindowCandidate]],
	window_size: int,
) -> Tuple[Optional[TimeWindowCandidate], Optional[TimeWindowCandidate]]:
	if not candidates:
		return None, None
	ranked = sorted(candidates, key=lambda item: (-item[1].score, item[0]))
	best_idx, best = ranked[0]
	alt: Optional[TimeWindowCandidate] = None
	for idx, cand in ranked[1:]:
		if abs(idx - best_idx) >= window_size:
			alt = cand
			break
	return best, alt


def find_best_time_windows(
	report: ForecastReport,
	air_quality: Optional[AirQualityReport] = None,
	window_hours: int = 3,
	max_horizon_hours: int = 48,
) -> BestTimeReport:
	"""Finds the best (and runner-up) 2-3 hour windows for outdoor activity and road travel."""
	cur_time = (report.current.time or "")[:13]
	hourly = list(report.hourly or [])
	if cur_time:
		upcoming = [hp for hp in hourly if hp.time[:13] >= cur_time]
		if len(upcoming) >= 2:
			hourly = upcoming
	hourly = hourly[: max(2, int(max_horizon_hours))]

	dust_by_time: Dict[str, Optional[float]] = {}
	if air_quality is not None:
		for aq_pt in air_quality.hourly or []:
			dust_by_time[aq_pt.time] = aq_pt.dust_ugm3

	win_len = max(2, min(3, int(window_hours)))
	if len(hourly) < win_len:
		win_len = max(1, len(hourly))

	outdoor_cands: List[Tuple[int, TimeWindowCandidate]] = []
	travel_cands: List[Tuple[int, TimeWindowCandidate]] = []
	if win_len >= 1 and hourly:
		for start_idx in range(0, len(hourly) - win_len + 1):
			sl = hourly[start_idx : start_idx + win_len]
			outdoor_cands.append((start_idx, _score_outdoor_window(sl, dust_by_time)))
			travel_cands.append((start_idx, _score_travel_window(sl, dust_by_time)))

	out_best, out_alt = _pick_best_and_alt(outdoor_cands, win_len)
	trv_best, trv_alt = _pick_best_and_alt(travel_cands, win_len)

	return BestTimeReport(
		location_name=report.location_name,
		model_id=report.model_id,
		hours_scanned=len(hourly),
		outdoor_best=out_best,
		outdoor_alt=out_alt,
		travel_best=trv_best,
		travel_alt=trv_alt,
	)


def _fmt_span(cand: TimeWindowCandidate) -> str:
	d0 = cand.start_time[:10]
	t0 = _short_time(cand.start_time)
	t1 = _short_time(cand.end_time)
	return f"{d0} ({t0} – {t1})"


def format_best_time_spoken(
	res: BestTimeReport,
	lang_preference: str = "auto",
) -> str:
	_tr, lang = get_translator(lang_preference)
	if lang == "ar":
		parts = [f"أفضل الأوقات المقترحة لمنطقة {res.location_name}:"]
		if res.outdoor_best:
			parts.append(
				f"للخروج والمشي: {_fmt_span(res.outdoor_best)} (تقييم {res.outdoor_best.score}/100، {res.outdoor_best.reason_ar})."
			)
		if res.travel_best:
			parts.append(
				f"وللسفر والقيادة: {_fmt_span(res.travel_best)} (تقييم {res.travel_best.score}/100، {res.travel_best.reason_ar})."
			)
		return " ".join(parts)

	parts_en = [f"Best recommended windows for {res.location_name}:"]
	if res.outdoor_best:
		parts_en.append(
			f"Outdoor & walking: {_fmt_span(res.outdoor_best)} ({res.outdoor_best.score}/100, {res.outdoor_best.reason_en})."
		)
	if res.travel_best:
		parts_en.append(
			f"Road travel & driving: {_fmt_span(res.travel_best)} ({res.travel_best.score}/100, {res.travel_best.reason_en})."
		)
	return " ".join(parts_en)


def format_best_time_text(
	res: BestTimeReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	title = (
		f"مُكتشف أفضل وقت للخروج والسفر — {res.location_name}"
		if lang == "ar"
		else f"Best Time for Outdoor & Road Travel — {res.location_name}"
	)
	lines = [
		f"=== {title} ===",
		f"{'الساعات المحلّلة' if lang == 'ar' else 'Hours Analyzed'}: {res.hours_scanned}",
		"",
	]

	def _append_section(sec_ar: str, sec_en: str, best: Optional[TimeWindowCandidate], alt: Optional[TimeWindowCandidate]) -> None:
		lines.append(f"--- {sec_ar if lang == 'ar' else sec_en} ---")
		if best is None:
			lines.append("لا توجد بيانات ساعية كافية." if lang == "ar" else "Not enough hourly data.")
			lines.append("")
			return
		for tag_ar, tag_en, cand in (("الأفضل", "Best Window", best), ("بديل ثانٍ", "Alternative", alt)):
			if cand is None:
				continue
			reason = cand.reason_ar if lang == "ar" else cand.reason_en
			lines.append(f"* {tag_ar if lang == 'ar' else tag_en}: {_fmt_span(cand)} — {cand.score}/100 ({reason})")
			details: List[str] = []
			if cand.avg_apparent_c is not None:
				details.append(f"{tr('Feels Like')}: {format_temp(cand.avg_apparent_c, units, tr)}")
			if cand.avg_wind_kmh is not None:
				details.append(f"{tr('Wind')}: {format_wind_speed(cand.avg_wind_kmh, units, tr)}")
			if cand.max_gust_kmh is not None:
				details.append(f"{tr('Wind Gusts')}: {format_wind_speed(cand.max_gust_kmh, units, tr)}")
			details.append(f"{tr('Precipitation')}: {format_precip(cand.total_precip_mm, units, tr)}")
			if cand.min_visibility_km is not None:
				details.append(f"{tr('Visibility')}: {cand.min_visibility_km:.1f} {'كم' if lang == 'ar' else 'km'}")
			if cand.max_dust_ugm3 is not None:
				details.append(f"{'الغبار' if lang == 'ar' else 'Dust'}: {cand.max_dust_ugm3:.0f} µg/m³")
			lines.append("  " + " | ".join(details))
		lines.append("")

	_append_section("الخروج والمشي والرياضة", "Outdoor Walking & Sports", res.outdoor_best, res.outdoor_alt)
	_append_section("السفر والقيادة البرية", "Road Travel & Driving", res.travel_best, res.travel_alt)
	return "\n".join(lines).strip()


def format_best_time_html(
	res: BestTimeReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	e = html.escape
	direction = "rtl" if lang == "ar" else "ltr"
	plain = format_best_time_text(res, units, lang_preference)
	spoken = format_best_time_spoken(res, lang_preference)
	title = (
		f"مُكتشف أفضل وقت للخروج والسفر — {res.location_name}"
		if lang == "ar"
		else f"Best Time for Outdoor & Road Travel — {res.location_name}"
	)

	def _sec_html(sec_title: str, best: Optional[TimeWindowCandidate], alt: Optional[TimeWindowCandidate]) -> str:
		if best is None:
			return f"<h2>{e(sec_title)}</h2><p>{'لا توجد بيانات ساعية كافية.' if lang == 'ar' else 'Not enough hourly data.'}</p>"
		rows = []
		for lbl, cand in (
			("أفضل نافذة" if lang == "ar" else "Best Window", best),
			("البديل الثاني" if lang == "ar" else "Alternative", alt),
		):
			if cand is None:
				continue
			reason = cand.reason_ar if lang == "ar" else cand.reason_en
			rows.append(
				"<tr>"
				f"<th scope=\"row\">{e(lbl)}</th>"
				f"<td>{e(_fmt_span(cand))}</td>"
				f"<td>{cand.score}/100</td>"
				f"<td>{e(reason)}</td>"
				f"<td>{e(format_precip(cand.total_precip_mm, units, tr))}</td>"
				f"<td>{e(format_wind_speed(cand.avg_wind_kmh, units, tr))}</td>"
				"</tr>"
			)
		return (
			f"<h2>{e(sec_title)}</h2>"
			f"<table border=\"1\"><caption>{e(sec_title)}</caption>"
			f"<thead><tr>"
			f"<th scope=\"col\">{e('الخيار' if lang == 'ar' else 'Option')}</th>"
			f"<th scope=\"col\">{e('النافذة الزمنية' if lang == 'ar' else 'Time Window')}</th>"
			f"<th scope=\"col\">{e('التقييم' if lang == 'ar' else 'Score')}</th>"
			f"<th scope=\"col\">{e('السبب' if lang == 'ar' else 'Reason')}</th>"
			f"<th scope=\"col\">{e(tr('Precipitation'))}</th>"
			f"<th scope=\"col\">{e(tr('Wind'))}</th>"
			f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
		)

	out_html = _sec_html("الخروج والمشي والرياضة" if lang == "ar" else "Outdoor Walking & Sports", res.outdoor_best, res.outdoor_alt)
	trv_html = _sec_html("السفر والقيادة البرية" if lang == "ar" else "Road Travel & Driving", res.travel_best, res.travel_alt)
	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{_build_copy_script_and_button(plain, tr)}"
		f"<p>{e(spoken)}</p>"
		f"{out_html}{trv_html}</body></html>"
	)
