# -*- coding: utf-8 -*-
"""7-Day Multi-Model Weather Outlook analyzer: automatic event detection and NWP consensus scoring."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date as dt_date
import html
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .weather_data import (
	DailyForecastPoint,
	ForecastReport,
	UnitPreferences,
	WEATHER_MODEL_MAP,
	_build_copy_script_and_button,
	describe_wmo_code,
	format_precip,
	format_temp,
	format_wind_speed,
	get_model_label,
	get_translator,
)

DEFAULT_OUTLOOK_MODELS: Tuple[str, ...] = (
	"ecmwf_ifs025",
	"gfs_global",
	"icon_global",
	"gem_global",
	"ukmo_seamless",
)

_WEEKDAYS_AR = (
	"الاثنين",
	"الثلاثاء",
	"الأربعاء",
	"الخميس",
	"الجمعة",
	"السبت",
	"الأحد",
)

_WEEKDAYS_EN = (
	"Monday",
	"Tuesday",
	"Wednesday",
	"Thursday",
	"Friday",
	"Saturday",
	"Sunday",
)


def resolve_outlook_models(user_comparison_models: Sequence[str]) -> List[str]:
	"""Resolves the global NWP models list used for the 7-day weekly outlook."""
	cleaned = [m for m in user_comparison_models if m in WEATHER_MODEL_MAP and m != "best_match"]
	# If user kept the default 3 comparison models, expand to the 5 major global NWP centers
	if tuple(cleaned) == ("ecmwf_ifs025", "gfs_global", "icon_global") or len(cleaned) < 2:
		return list(DEFAULT_OUTLOOK_MODELS)
	return cleaned


def _format_date_with_weekday(iso_date: str, lang: str) -> str:
	try:
		parts = [int(x) for x in iso_date.split("-")[:3]]
		d_obj = dt_date(parts[0], parts[1], parts[2])
		w_idx = d_obj.weekday()
		day_name = _WEEKDAYS_AR[w_idx] if lang == "ar" else _WEEKDAYS_EN[w_idx]
		return f"{day_name} {iso_date}"
	except Exception:
		return iso_date


@dataclass
class DayConsensusSummary:
	"""Aggregated multi-model metrics and agreement level for a single forecast day."""

	date: str
	models_count: int
	representative_wmo_code: Optional[int] = None
	mean_max_c: Optional[float] = None
	min_max_c: Optional[float] = None
	max_max_c: Optional[float] = None
	spread_max_c: float = 0.0
	warmest_model_id: str = ""
	coolest_model_id: str = ""
	mean_min_c: Optional[float] = None
	min_min_c: Optional[float] = None
	max_min_c: Optional[float] = None
	spread_min_c: float = 0.0
	precip_by_model: List[Tuple[str, float]] = field(default_factory=list)
	wet_models_count: int = 0
	mean_precip_mm: float = 0.0
	max_precip_mm: float = 0.0
	min_precip_mm: float = 0.0
	spread_precip_mm: float = 0.0
	wettest_model_id: str = ""
	driest_model_id: str = ""
	mean_wind_kmh: Optional[float] = None
	max_wind_kmh: Optional[float] = None
	windiest_model_id: str = ""
	thunder_models_count: int = 0
	consensus_tier: str = "high"  # "high" | "moderate" | "divergent"


@dataclass
class DetectedWeatherEvent:
	"""Represents a notable upcoming weather event across the 7-day multi-model window."""

	date: str
	kind: str  # "rain_system" | "temp_drop" | "temp_rise" | "heat_wave" | "cold_wave" | "wind_or_thunder"
	consensus_tier: str  # "high" | "moderate" | "divergent"
	summary_ar: str
	summary_en: str


@dataclass
class WeeklyOutlookResult:
	"""Complete 7-day multi-model analysis output."""

	location_name: str
	latitude: float
	longitude: float
	model_ids: List[str]
	days: List[DayConsensusSummary]
	events: List[DetectedWeatherEvent]


def _classify_consensus(
	models_count: int,
	spread_max_c: float,
	wet_models_count: int,
	spread_precip_mm: float,
) -> str:
	"""Scores inter-model agreement into 'high', 'moderate', or 'divergent'."""
	if models_count < 2:
		return "high"

	wet_ratio = wet_models_count / float(models_count)
	# Strong split on whether rain occurs at all (e.g. 40%-60% of models wet with significant amount)
	rain_split = 0.28 <= wet_ratio <= 0.72 and spread_precip_mm >= 3.5

	if spread_max_c > 4.5 or spread_precip_mm > 10.0 or rain_split:
		return "divergent"
	if spread_max_c > 2.5 or spread_precip_mm > 4.0 or (0 < wet_models_count < models_count):
		return "moderate"
	return "high"


def consensus_label(tier: str, lang: str) -> str:
	if lang == "ar":
		return {
			"high": "اتفاق مرتفع",
			"moderate": "اتفاق متوسط",
			"divergent": "تباين ملحوظ بين النماذج",
		}.get(tier, "اتفاق متوسط")
	return {
		"high": "High Agreement",
		"moderate": "Moderate Agreement",
		"divergent": "Notable Model Divergence",
	}.get(tier, "Moderate Agreement")


def _choose_representative_wmo(codes: Sequence[int]) -> Optional[int]:
	if not codes:
		return None
	# Count frequencies; break ties toward more meteorologically significant code
	counts: Dict[int, int] = {}
	for c in codes:
		counts[c] = counts.get(c, 0) + 1
	return max(counts.keys(), key=lambda c: (counts[c], c))


def analyze_weekly_outlook(
	reports: Sequence[ForecastReport],
	units: Optional[UnitPreferences] = None,
) -> WeeklyOutlookResult:
	"""Analyzes 7-day daily forecasts across multiple global NWP models."""
	unit_prefs = units or UnitPreferences()
	tr_ar, _ = get_translator("ar")
	tr_en, _ = get_translator("en")

	if not reports:
		return WeeklyOutlookResult(
			location_name="",
			latitude=0.0,
			longitude=0.0,
			model_ids=[],
			days=[],
			events=[],
		)

	first = reports[0]
	model_ids = [r.model_id for r in reports]
	all_dates: List[str] = []
	for r in reports:
		for d in r.daily[:7]:
			if d.date and d.date not in all_dates:
				all_dates.append(d.date)
	target_dates = all_dates[:7]

	daily_lookup: List[Dict[str, DailyForecastPoint]] = [
		{d.date: d for d in r.daily} for r in reports
	]

	day_summaries: List[DayConsensusSummary] = []
	for date_str in target_dates:
		max_pairs: List[Tuple[str, float]] = []
		min_pairs: List[Tuple[str, float]] = []
		precip_pairs: List[Tuple[str, float]] = []
		wind_pairs: List[Tuple[str, float]] = []
		codes: List[int] = []
		wet_count = 0
		thunder_count = 0
		active_models_for_day = 0

		for m_idx, r in enumerate(reports):
			dp = daily_lookup[m_idx].get(date_str)
			if dp is None:
				continue
			active_models_for_day += 1
			mid = r.model_id
			if dp.weather_code is not None:
				codes.append(dp.weather_code)
				if dp.weather_code in (95, 96, 99):
					thunder_count += 1
			if dp.temp_max_c is not None:
				max_pairs.append((mid, dp.temp_max_c))
			if dp.temp_min_c is not None:
				min_pairs.append((mid, dp.temp_min_c))

			p_mm = float(dp.precip_sum_mm or 0.0)
			p_prob = float(dp.precip_prob_max_pct or 0.0)
			precip_pairs.append((mid, p_mm))
			if p_mm >= 2.0 or p_prob >= 60.0:
				wet_count += 1

			if dp.wind_max_kmh is not None:
				wind_pairs.append((mid, dp.wind_max_kmh))

		mean_max = (sum(v for _, v in max_pairs) / len(max_pairs)) if max_pairs else None
		warmest = max(max_pairs, key=lambda x: x[1]) if max_pairs else ("", 0.0)
		coolest = min(max_pairs, key=lambda x: x[1]) if max_pairs else ("", 0.0)
		spread_max = (warmest[1] - coolest[1]) if len(max_pairs) >= 2 else 0.0

		mean_min = (sum(v for _, v in min_pairs) / len(min_pairs)) if min_pairs else None
		hi_min = max(min_pairs, key=lambda x: x[1])[1] if min_pairs else None
		lo_min = min(min_pairs, key=lambda x: x[1])[1] if min_pairs else None
		spread_min = ((hi_min - lo_min) if (hi_min is not None and lo_min is not None and len(min_pairs) >= 2) else 0.0)

		wettest = max(precip_pairs, key=lambda x: x[1]) if precip_pairs else ("", 0.0)
		driest = min(precip_pairs, key=lambda x: x[1]) if precip_pairs else ("", 0.0)
		mean_precip = (sum(v for _, v in precip_pairs) / len(precip_pairs)) if precip_pairs else 0.0
		spread_precip = (wettest[1] - driest[1]) if len(precip_pairs) >= 2 else 0.0

		mean_wind = (sum(v for _, v in wind_pairs) / len(wind_pairs)) if wind_pairs else None
		windiest = max(wind_pairs, key=lambda x: x[1]) if wind_pairs else ("", 0.0)

		tier = _classify_consensus(
			models_count=max(1, active_models_for_day),
			spread_max_c=spread_max,
			wet_models_count=wet_count,
			spread_precip_mm=spread_precip,
		)

		day_summaries.append(
			DayConsensusSummary(
				date=date_str,
				models_count=active_models_for_day,
				representative_wmo_code=_choose_representative_wmo(codes),
				mean_max_c=mean_max,
				min_max_c=coolest[1] if max_pairs else None,
				max_max_c=warmest[1] if max_pairs else None,
				spread_max_c=spread_max,
				warmest_model_id=warmest[0],
				coolest_model_id=coolest[0],
				mean_min_c=mean_min,
				min_min_c=lo_min,
				max_min_c=hi_min,
				spread_min_c=spread_min,
				precip_by_model=precip_pairs,
				wet_models_count=wet_count,
				mean_precip_mm=mean_precip,
				max_precip_mm=wettest[1] if precip_pairs else 0.0,
				min_precip_mm=driest[1] if precip_pairs else 0.0,
				spread_precip_mm=spread_precip,
				wettest_model_id=wettest[0],
				driest_model_id=driest[0],
				mean_wind_kmh=mean_wind,
				max_wind_kmh=windiest[1] if wind_pairs else None,
				windiest_model_id=windiest[0],
				thunder_models_count=thunder_count,
				consensus_tier=tier,
			)
		)

	# --- Automatic Event Detection across the 7-day window ---
	events: List[DetectedWeatherEvent] = []
	base_max = day_summaries[0].mean_max_c if day_summaries else None
	base_min = day_summaries[0].mean_min_c if day_summaries else None
	reported_baseline_shift = False

	for idx, ds in enumerate(day_summaries):
		day_ar = _format_date_with_weekday(ds.date, "ar")
		day_en = _format_date_with_weekday(ds.date, "en")
		cons_ar = consensus_label(ds.consensus_tier, "ar")
		cons_en = consensus_label(ds.consensus_tier, "en")

		# 1. Rainy / Low-Pressure Precipitation Event
		if ds.wet_models_count >= 1 and ds.max_precip_mm >= 2.0:
			wet_lbl_ar = get_model_label(ds.wettest_model_id, tr_ar)
			dry_lbl_ar = get_model_label(ds.driest_model_id, tr_ar)
			wet_lbl_en = get_model_label(ds.wettest_model_id, tr_en)
			dry_lbl_en = get_model_label(ds.driest_model_id, tr_en)

			max_p_ar = format_precip(ds.max_precip_mm, unit_prefs, tr_ar)
			min_p_ar = format_precip(ds.min_precip_mm, unit_prefs, tr_ar)
			max_p_en = format_precip(ds.max_precip_mm, unit_prefs, tr_en)
			min_p_en = format_precip(ds.min_precip_mm, unit_prefs, tr_en)

			if ds.spread_precip_mm >= 2.0 and ds.wettest_model_id != ds.driest_model_id:
				extremes_ar = f"يتصدر {wet_lbl_ar} التوقعات بكمية {max_p_ar} مقابل {min_p_ar} لدى {dry_lbl_ar}"
				extremes_en = f"{wet_lbl_en} leads rainfall projections at {max_p_en} versus {min_p_en} in {dry_lbl_en}"
			else:
				extremes_ar = f"بمتوسط هطول متوقع يقارب {format_precip(ds.mean_precip_mm, unit_prefs, tr_ar)}"
				extremes_en = f"with ensemble mean precipitation near {format_precip(ds.mean_precip_mm, unit_prefs, tr_en)}"

			events.append(
				DetectedWeatherEvent(
					date=ds.date,
					kind="rain_system",
					consensus_tier=ds.consensus_tier,
					summary_ar=(
						f"{day_ar} — حالة ماطرة مرتقبة ({ds.wet_models_count} من {ds.models_count} نماذج ترصد الهطول، {cons_ar}): "
						f"{extremes_ar}."
					),
					summary_en=(
						f"{day_en} — Upcoming Rain Event ({ds.wet_models_count}/{ds.models_count} models indicate rain, {cons_en}): "
						f"{extremes_en}."
					),
				)
			)

		# 2. Sharp Temperature Shifts (>= 5°C day-over-day or vs start of week) & Heat/Cold extremes
		shift_triggered = False
		if idx > 0:
			prev = day_summaries[idx - 1]
			d_max_step = (
				(ds.mean_max_c - prev.mean_max_c)
				if (ds.mean_max_c is not None and prev.mean_max_c is not None)
				else 0.0
			)
			d_min_step = (
				(ds.mean_min_c - prev.mean_min_c)
				if (ds.mean_min_c is not None and prev.mean_min_c is not None)
				else 0.0
			)
			step_delta = d_max_step if abs(d_max_step) >= abs(d_min_step) else d_min_step
			if abs(step_delta) >= 5.0:
				shift_triggered = True
				is_rise = step_delta > 0
				kind_code = "temp_rise" if is_rise else "temp_drop"
				delta_disp_ar = (
					f"{abs(step_delta) * 1.8:.1f} {tr_ar('°F')}"
					if unit_prefs.temperature == "fahrenheit"
					else f"{abs(step_delta):.1f} {tr_ar('°C')}"
				)
				delta_disp_en = (
					f"{abs(step_delta) * 1.8:.1f} {tr_en('°F')}"
					if unit_prefs.temperature == "fahrenheit"
					else f"{abs(step_delta):.1f} {tr_en('°C')}"
				)
				lead_id = ds.warmest_model_id if is_rise else ds.coolest_model_id
				lead_val = ds.max_max_c if is_rise else ds.min_max_c
				word_ar = "ارتفاع حراري حاد" if is_rise else "انخفاض حراري حاد وكتلة أبرد"
				word_en = "Sharp Warming Surge" if is_rise else "Sharp Cooling Drop"
				events.append(
					DetectedWeatherEvent(
						date=ds.date,
						kind=kind_code,
						consensus_tier=ds.consensus_tier,
						summary_ar=(
							f"{day_ar} — {word_ar} بمقدار {delta_disp_ar} خلال 24 ساعة ({cons_ar}): "
							f"يبلغ متوسط العظمى {format_temp(ds.mean_max_c, unit_prefs, tr_ar)} "
							f"(الأكثر تطرفًا {get_model_label(lead_id, tr_ar)} عند {format_temp(lead_val, unit_prefs, tr_ar)})."
						),
						summary_en=(
							f"{day_en} — {word_en} of {delta_disp_en} in 24h ({cons_en}): "
							f"ensemble mean high reaches {format_temp(ds.mean_max_c, unit_prefs, tr_en)} "
							f"(led by {get_model_label(lead_id, tr_en)} at {format_temp(lead_val, unit_prefs, tr_en)})."
						),
					)
				)

		if not shift_triggered and not reported_baseline_shift and idx >= 2 and base_max is not None and ds.mean_max_c is not None:
			cum_delta = ds.mean_max_c - base_max
			cum_min_delta = (ds.mean_min_c - base_min) if (ds.mean_min_c is not None and base_min is not None) else 0.0
			best_cum = cum_delta if abs(cum_delta) >= abs(cum_min_delta) else cum_min_delta
			if abs(best_cum) >= 5.0:
				reported_baseline_shift = True
				is_rise = best_cum > 0
				delta_disp_ar = (
					f"{abs(best_cum) * 1.8:.1f} {tr_ar('°F')}"
					if unit_prefs.temperature == "fahrenheit"
					else f"{abs(best_cum):.1f} {tr_ar('°C')}"
				)
				delta_disp_en = (
					f"{abs(best_cum) * 1.8:.1f} {tr_en('°F')}"
					if unit_prefs.temperature == "fahrenheit"
					else f"{abs(best_cum):.1f} {tr_en('°C')}"
				)
				word_ar = "موجة دفء تدريجية ملموسة" if is_rise else "موجة تبريد ملموسة مقارنةً ببداية الأسبوع"
				word_en = "Notable Multi-Day Warming Trend" if is_rise else "Notable Multi-Day Cooling Trend"
				events.append(
					DetectedWeatherEvent(
						date=ds.date,
						kind="heat_wave" if is_rise else "cold_wave",
						consensus_tier=ds.consensus_tier,
						summary_ar=(
							f"{day_ar} — {word_ar} بفارق {delta_disp_ar} ({cons_ar}): "
							f"متوسط العظمى {format_temp(ds.mean_max_c, unit_prefs, tr_ar)} والصغرى {format_temp(ds.mean_min_c, unit_prefs, tr_ar)}."
						),
						summary_en=(
							f"{day_en} — {word_en} of {delta_disp_en} vs. week start ({cons_en}): "
							f"mean high {format_temp(ds.mean_max_c, unit_prefs, tr_en)}, low {format_temp(ds.mean_min_c, unit_prefs, tr_en)}."
						),
					)
				)

		# 3. Strong Winds or Thunderstorms
		if ds.thunder_models_count >= 1 or (ds.max_wind_kmh is not None and ds.max_wind_kmh >= 42.0):
			w_lbl_ar = get_model_label(ds.windiest_model_id, tr_ar)
			w_lbl_en = get_model_label(ds.windiest_model_id, tr_en)
			if ds.thunder_models_count >= 1:
				events.append(
					DetectedWeatherEvent(
						date=ds.date,
						kind="wind_or_thunder",
						consensus_tier=ds.consensus_tier,
						summary_ar=(
							f"{day_ar} — نشاط عواصف رعدية محتمل ({ds.thunder_models_count}/{ds.models_count} نماذج، {cons_ar}) "
							f"مع رياح تصل إلى {format_wind_speed(ds.max_wind_kmh, unit_prefs, tr_ar)} وفق {w_lbl_ar}."
						),
						summary_en=(
							f"{day_en} — Potential Thunderstorm Activity ({ds.thunder_models_count}/{ds.models_count} models, {cons_en}) "
							f"with peak winds up to {format_wind_speed(ds.max_wind_kmh, unit_prefs, tr_en)} in {w_lbl_en}."
						),
					)
				)
			else:
				events.append(
					DetectedWeatherEvent(
						date=ds.date,
						kind="wind_or_thunder",
						consensus_tier=ds.consensus_tier,
						summary_ar=(
							f"{day_ar} — نشاط رياح قوية ({cons_ar}): متوسط أقصى سرعة للرياح "
							f"{format_wind_speed(ds.mean_wind_kmh, unit_prefs, tr_ar)} وتبلغ ذروتها "
							f"{format_wind_speed(ds.max_wind_kmh, unit_prefs, tr_ar)} لدى {w_lbl_ar}."
						),
						summary_en=(
							f"{day_en} — Strong Wind Episode ({cons_en}): ensemble mean peak wind "
							f"{format_wind_speed(ds.mean_wind_kmh, unit_prefs, tr_en)}, peaking at "
							f"{format_wind_speed(ds.max_wind_kmh, unit_prefs, tr_en)} in {w_lbl_en}."
						),
					)
				)

	return WeeklyOutlookResult(
		location_name=first.location_name,
		latitude=first.latitude,
		longitude=first.longitude,
		model_ids=model_ids,
		days=day_summaries,
		events=events,
	)


def _short_model_tag(model_id: str) -> str:
	tags = {
		"ecmwf_ifs025": "ECMWF",
		"gfs_global": "GFS",
		"icon_global": "ICON",
		"gem_global": "GEM",
		"jma_seamless": "JMA",
		"ukmo_seamless": "UKMO",
		"best_match": "BestMatch",
	}
	return tags.get(model_id, model_id)


def format_weekly_outlook_text(
	outlook: WeeklyOutlookResult,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	"""Plain-text 7-day multi-model outlook report for clipboard export."""
	tr, lang = get_translator(lang_preference)
	model_names = [get_model_label(m, tr) for m in outlook.model_ids]
	title = (
		f"توقعات النماذج العالمية للحالات المقبلة خلال أسبوع: {outlook.location_name}"
		if lang == "ar"
		else f"7-Day Global Weather Models Outlook: {outlook.location_name}"
	)
	sec1_title = (
		"ملخص أبرز الحالات الجوية المرتقبة خلال الأسبوع"
		if lang == "ar"
		else "Summary of Key Upcoming Weather Events This Week"
	)
	sec2_title = (
		"جدول التوقعات اليومية ومقارنة النماذج لـ 7 أيام"
		if lang == "ar"
		else "7-Day Multi-Model Daily Outlook and Consensus"
	)

	lines: List[str] = [
		f"=== {title} ===",
		f"{tr('Models Compared')}: {', '.join(model_names)}",
		"",
		f"--- {sec1_title} ---",
	]
	if outlook.events:
		for ev in outlook.events:
			lines.append(f"* {ev.summary_ar if lang == 'ar' else ev.summary_en}")
	else:
		calm_msg = (
			"تشير النماذج العالمية باتفاق جيد إلى استقرار الأجواء السائدة خلال الأيام السبعة القادمة دون رصد منخفضات ماطرة مؤثرة أو تقلبات حرارية حادة."
			if lang == "ar"
			else "Global NWP models show good agreement on predominantly tranquil, settled weather over the next 7 days with no major storms or sharp thermal swings detected."
		)
		lines.append(f"* {calm_msg}")

	lines.append("")
	lines.append(f"--- {sec2_title} ---")
	for ds in outlook.days:
		day_lbl = _format_date_with_weekday(ds.date, lang)
		cond = describe_wmo_code(ds.representative_wmo_code, tr)
		precip_breakdown = ", ".join(
			f"{_short_model_tag(mid)}: {format_precip(val, units, tr)}"
			for mid, val in ds.precip_by_model
		)
		lines.append(
			f"{day_lbl} | {cond} | "
			f"{format_temp(ds.mean_max_c, units, tr)} / {format_temp(ds.mean_min_c, units, tr)} | "
			f"{tr('Precipitation')}: [{precip_breakdown}] | "
			f"{tr('Max Wind')}: {format_wind_speed(ds.max_wind_kmh, units, tr)} | "
			f"{consensus_label(ds.consensus_tier, lang)}"
		)
	return "\n".join(lines)


def format_weekly_outlook_html(
	outlook: WeeklyOutlookResult,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	"""Generates accessible semantic HTML for the 7-day multi-model weekly outlook (H, T, Ctrl+Alt+Arrows)."""
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	plain_text = format_weekly_outlook_text(outlook, units, lang_preference)
	model_names = [get_model_label(m, tr) for m in outlook.model_ids]

	title = (
		f"توقعات النماذج العالمية للحالات المقبلة خلال أسبوع: {outlook.location_name}"
		if lang == "ar"
		else f"7-Day Global Weather Models Outlook: {outlook.location_name}"
	)
	sec1_title = (
		"ملخص أبرز الحالات الجوية المرتقبة خلال الأسبوع"
		if lang == "ar"
		else "Summary of Key Upcoming Weather Events This Week"
	)
	sec2_title = (
		"جدول التوقعات اليومية ومقارنة النماذج لـ 7 أيام"
		if lang == "ar"
		else "7-Day Multi-Model Daily Outlook Table"
	)

	if outlook.events:
		events_html = (
			"<ul>"
			+ "".join(
				f"<li>{e(ev.summary_ar if lang == 'ar' else ev.summary_en)}</li>"
				for ev in outlook.events
			)
			+ "</ul>"
		)
	else:
		calm_msg = (
			"تشير النماذج العالمية باتفاق جيد إلى استقرار الأجواء السائدة خلال الأيام السبعة القادمة دون رصد منخفضات ماطرة مؤثرة أو تقلبات حرارية حادة."
			if lang == "ar"
			else "Global NWP models indicate predominantly settled weather across the next 7 days with no major rain systems or abrupt temperature shifts detected."
		)
		events_html = f"<p>{e(calm_msg)}</p>"

	col_day = "التاريخ واليوم" if lang == "ar" else "Date & Day"
	col_cond = "الحالة المتوقعة" if lang == "ar" else "Expected Condition"
	col_temp = "متوسط العظمى / الصغرى ونطاق النماذج" if lang == "ar" else "Avg Max / Min & Model Range"
	col_precip = "كمية الهطول المتوقعة لكل نموذج" if lang == "ar" else "Precipitation by Model"
	col_wind = "أقصى رياح" if lang == "ar" else "Peak Wind"
	col_cons = "مستوى الاتفاق والثقة" if lang == "ar" else "Model Consensus"

	rows_html: List[str] = []
	for ds in outlook.days:
		day_lbl = _format_date_with_weekday(ds.date, lang)
		cond = describe_wmo_code(ds.representative_wmo_code, tr)
		spread_disp = (
			f"{ds.spread_max_c * 1.8:.1f} {tr('°F')}"
			if units.temperature == "fahrenheit"
			else f"{ds.spread_max_c:.1f} {tr('°C')}"
		)
		range_lbl = "المدى" if lang == "ar" else "spread"
		temp_cell = (
			f"{format_temp(ds.mean_max_c, units, tr)} / {format_temp(ds.mean_min_c, units, tr)} "
			f"({range_lbl}: {spread_disp})"
		)
		precip_cell = " | ".join(
			f"{_short_model_tag(mid)}: {format_precip(val, units, tr)}"
			for mid, val in ds.precip_by_model
		)
		wind_cell = format_wind_speed(ds.max_wind_kmh, units, tr)
		cons_cell = consensus_label(ds.consensus_tier, lang)

		rows_html.append(
			"<tr>"
			f"<th scope=\"row\">{e(day_lbl)}</th>"
			f"<td>{e(cond)}</td>"
			f"<td>{e(temp_cell)}</td>"
			f"<td>{e(precip_cell)}</td>"
			f"<td>{e(wind_cell)}</td>"
			f"<td>{e(cons_cell)}</td>"
			"</tr>"
		)

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		"<ul>"
		f"<li><strong>{e(tr('Location'))}:</strong> {e(outlook.location_name)} ({outlook.latitude:.4f}, {outlook.longitude:.4f})</li>"
		f"<li><strong>{e(tr('Models Compared'))}:</strong> {e(', '.join(model_names))}</li>"
		"</ul>"
		f"{_build_copy_script_and_button(plain_text, tr)}"
		f"<h2>{e(sec1_title)}</h2>"
		f"{events_html}"
		f"<h2>{e(sec2_title)}</h2>"
		f"<table border=\"1\"><caption>{e(sec2_title)}</caption>"
		"<thead><tr>"
		f"<th scope=\"col\">{e(col_day)}</th>"
		f"<th scope=\"col\">{e(col_cond)}</th>"
		f"<th scope=\"col\">{e(col_temp)}</th>"
		f"<th scope=\"col\">{e(col_precip)}</th>"
		f"<th scope=\"col\">{e(col_wind)}</th>"
		f"<th scope=\"col\">{e(col_cons)}</th>"
		f"</tr></thead><tbody>{''.join(rows_html)}</tbody></table>"
		"</body></html>"
	)
