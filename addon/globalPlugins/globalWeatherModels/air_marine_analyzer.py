# -*- coding: utf-8 -*-
"""Air Quality, Dust Storm Detection, and Marine Weather (Douglas Sea Scale) analyzer and HTML/text formatters."""

from __future__ import annotations

from dataclasses import dataclass, field
import html
from typing import Callable, List, Optional, Tuple

from .weather_data import (
	AirQualityHourPoint,
	AirQualityReport,
	MarineReport,
	UnitPreferences,
	_build_copy_script_and_button,
	_short_time,
	degrees_to_compass,
	format_temp,
	format_uv,
	get_translator,
)


def classify_aqi(
	us_aqi: Optional[int] = None,
	european_aqi: Optional[int] = None,
) -> Tuple[str, str, str]:
	"""Classifies air quality into 6 tiers: returns (tier_key, arabic_label, english_label)."""
	if us_aqi is not None:
		val = int(us_aqi)
		if val <= 30:
			return ("excellent", "ممتاز", "Excellent")
		if val <= 50:
			return ("good", "جيد", "Good")
		if val <= 100:
			return ("moderate", "متوسط", "Moderate")
		if val <= 150:
			return ("sensitive", "غير صحي للفئات الحساسة", "Unhealthy for Sensitive Groups")
		if val <= 250:
			return ("unhealthy", "غير صحي", "Unhealthy")
		return ("hazardous", "خطير", "Hazardous")

	if european_aqi is not None:
		val = int(european_aqi)
		if val <= 20:
			return ("excellent", "ممتاز", "Excellent")
		if val <= 40:
			return ("good", "جيد", "Good")
		if val <= 60:
			return ("moderate", "متوسط", "Moderate")
		if val <= 80:
			return ("sensitive", "غير صحي للفئات الحساسة", "Unhealthy for Sensitive Groups")
		if val <= 100:
			return ("unhealthy", "غير صحي", "Unhealthy")
		return ("hazardous", "خطير", "Hazardous")

	return ("unknown", "غير متاح", "N/A")


@dataclass
class DustForecastAnalysis:
	"""Summary of current air quality and upcoming 48-hour desert dust / sandstorm episodes."""

	aqi_tier: str
	aqi_label_ar: str
	aqi_label_en: str
	has_notable_dust: bool = False
	has_dust_storm: bool = False
	onset_time: str = ""
	peak_time: str = ""
	peak_dust_ugm3: float = 0.0
	dust_hours_count: int = 0
	has_pollen_data: bool = False
	guidance_ar: List[str] = field(default_factory=list)
	guidance_en: List[str] = field(default_factory=list)


def analyze_air_quality(report: AirQualityReport) -> DustForecastAnalysis:
	"""Analyzes current AQI and scans the 48-hour forecast for dust waves (>=100) and dust storms (>=200)."""
	cur = report.current
	tier, lbl_ar, lbl_en = classify_aqi(cur.us_aqi, cur.european_aqi)

	window = report.hourly[:48]
	dust_pts = [(hp.time, float(hp.dust_ugm3)) for hp in window if hp.dust_ugm3 is not None]

	elevated = [(t, v) for t, v in dust_pts if v >= 100.0]
	severe = [(t, v) for t, v in dust_pts if v >= 200.0]

	onset = elevated[0][0] if elevated else ""
	if dust_pts:
		peak_t, peak_val = max(dust_pts, key=lambda pair: pair[1])
	else:
		peak_t, peak_val = (cur.time, float(cur.dust_ugm3 or 0.0))

	has_pollen = any(
		v is not None
		for v in (cur.grass_pollen, cur.olive_pollen, cur.birch_pollen)
	) or any(
		(hp.grass_pollen is not None or hp.olive_pollen is not None or hp.birch_pollen is not None)
		for hp in window
	)

	guid_ar: List[str] = []
	guid_en: List[str] = []

	if severe or (cur.dust_ugm3 is not None and cur.dust_ugm3 >= 200.0):
		guid_ar.append(
			"تحذير من عاصفة ترابية أو أتربة كثيفة: يُنصح بإحكام إغلاق النوافذ، وارتداء الكمامة الواقية عند الخروج، وتجنب التعرض المباشر لمرضى الربو والحساسية الصدرية."
		)
		guid_en.append(
			"Dust storm / heavy dust warning: keep windows closed, wear a protective mask outdoors, and avoid exposure if you have asthma or respiratory sensitivity."
		)
	elif elevated or (cur.dust_ugm3 is not None and cur.dust_ugm3 >= 100.0):
		guid_ar.append(
			"تنبيه من موجة غبار ملحوظة وعوالق ترابية: يُستحسن تقليل الجهد البدني المطوّل في الهواء الطلق للفئات الحساسة ومرضى الجهاز التنفسي."
		)
		guid_en.append(
			"Notable dust wave advisory: sensitive groups and individuals with respiratory conditions should limit prolonged outdoor exertion."
		)

	if tier in ("unhealthy", "hazardous"):
		guid_ar.append(
			"مؤشر جودة الهواء في نطاق غير صحي؛ يُفضّل البقاء في الأماكن المغلقة وتشغيل منقيات الهواء إن توفرت."
		)
		guid_en.append(
			"Air quality index is in an unhealthy range; staying indoors with clean air filtration is recommended."
		)
	elif tier == "sensitive" and not guid_ar:
		guid_ar.append(
			"الهواء قد يؤثر على الفئات الحساسة كالأطفال وكبار السن ومرضى الحساسية؛ يُنصح بتخفيف النشاط الخارجي المكثف."
		)
		guid_en.append(
			"Air quality may affect sensitive groups (children, seniors, allergy/asthma patients); reduce heavy outdoor activity."
		)

	if has_pollen:
		max_pollen = max(
			val
			for val in (cur.grass_pollen, cur.olive_pollen, cur.birch_pollen)
			if val is not None
		) if any(v is not None for v in (cur.grass_pollen, cur.olive_pollen, cur.birch_pollen)) else 0.0
		if max_pollen >= 30.0:
			guid_ar.append(
				"تركيز حبوب اللقاح مرتفع نسبيًا؛ يُنصح مرضى الحساسية الموسمية باتخاذ الاحتياطات الوقائية."
			)
			guid_en.append(
				"Elevated airborne pollen levels detected; seasonal allergy sufferers should take precautions."
			)

	if not guid_ar:
		guid_ar.append(
			"جودة الهواء جيدة ومستويات الغبار منخفضة وملائمة لمختلف الأنشطة الخارجية المعتادة."
		)
		guid_en.append(
			"Air quality is clean with low dust concentrations, suitable for normal outdoor activities."
		)

	return DustForecastAnalysis(
		aqi_tier=tier,
		aqi_label_ar=lbl_ar,
		aqi_label_en=lbl_en,
		has_notable_dust=bool(elevated) or (cur.dust_ugm3 or 0.0) >= 100.0,
		has_dust_storm=bool(severe) or (cur.dust_ugm3 or 0.0) >= 200.0,
		onset_time=onset,
		peak_time=peak_t,
		peak_dust_ugm3=peak_val,
		dust_hours_count=len(elevated),
		has_pollen_data=has_pollen,
		guidance_ar=guid_ar,
		guidance_en=guid_en,
	)


def select_air_quality_sound(report: AirQualityReport, analysis: Optional[DustForecastAnalysis] = None) -> str:
	"""Selects the accompanying ambient sound category for an air quality report."""
	diag = analysis or analyze_air_quality(report)
	if (
		diag.has_dust_storm
		or diag.has_notable_dust
		or (report.current.dust_ugm3 or 0.0) >= 50.0
		or (report.current.pm10_ugm3 or 0.0) >= 100.0
		or diag.aqi_tier in ("sensitive", "unhealthy", "hazardous")
	):
		return "dust"
	return "sunny"


def _fmt_ugm3(val: Optional[float], lang: str) -> str:
	if val is None:
		return "غير متاح" if lang == "ar" else "N/A"
	unit = "ميكروغرام/م³" if lang == "ar" else "µg/m³"
	return f"{val:.1f} {unit}"


def _fmt_aod(val: Optional[float], lang: str) -> str:
	if val is None:
		return "غير متاح" if lang == "ar" else "N/A"
	return f"{val:.2f}"


def _fmt_int(val: Optional[int], lang: str) -> str:
	if val is None:
		return "غير متاح" if lang == "ar" else "N/A"
	return str(int(val))


def format_air_quality_speech(report: AirQualityReport, lang_preference: str = "auto") -> str:
	"""Concise spoken summary of current air quality and dust conditions."""
	_tr, lang = get_translator(lang_preference)
	diag = analyze_air_quality(report)
	c = report.current
	if lang == "ar":
		base = (
			f"جودة الهواء في {report.location_name}: {diag.aqi_label_ar} "
			f"(المؤشر الأمريكي {_fmt_int(c.us_aqi, 'ar')}، الأوروبي {_fmt_int(c.european_aqi, 'ar')})، "
			f"تركيز الغبار {_fmt_ugm3(c.dust_ugm3, 'ar')}، والجسيمات الدقيقة PM2.5 {_fmt_ugm3(c.pm2_5_ugm3, 'ar')}."
		)
		if diag.has_dust_storm:
			base += f" تحذير: عاصفة ترابية مرتقبة تبلغ ذروتها {diag.peak_dust_ugm3:.0f} ميكروغرام/م³ عند {_short_time(diag.peak_time)}."
		elif diag.has_notable_dust:
			base += f" تنبيه: موجة غبار ملحوظة تبلغ ذروتها {diag.peak_dust_ugm3:.0f} ميكروغرام/م³."
		return base

	base_en = (
		f"Air quality in {report.location_name}: {diag.aqi_label_en} "
		f"(US AQI {_fmt_int(c.us_aqi, 'en')}, European AQI {_fmt_int(c.european_aqi, 'en')}), "
		f"Dust {_fmt_ugm3(c.dust_ugm3, 'en')}, PM2.5 {_fmt_ugm3(c.pm2_5_ugm3, 'en')}."
	)
	if diag.has_dust_storm:
		base_en += f" Warning: dust storm peaking at {diag.peak_dust_ugm3:.0f} µg/m³ around {_short_time(diag.peak_time)}."
	elif diag.has_notable_dust:
		base_en += f" Advisory: notable dust wave peaking at {diag.peak_dust_ugm3:.0f} µg/m³."
	return base_en


def format_air_quality_text(report: AirQualityReport, lang_preference: str = "auto") -> str:
	"""Plain-text Air Quality & Dust report for clipboard export."""
	tr, lang = get_translator(lang_preference)
	diag = analyze_air_quality(report)
	c = report.current
	title = (
		f"تقرير جودة الهواء والغبار والعواصف الترابية: {report.location_name}"
		if lang == "ar"
		else f"Air Quality & Dust Report: {report.location_name}"
	)
	aqi_lbl = diag.aqi_label_ar if lang == "ar" else diag.aqi_label_en
	lines: List[str] = [
		f"=== {title} ===",
		f"{'التصنيف العام' if lang == 'ar' else 'Air Quality Rating'}: {aqi_lbl}",
		f"{'مؤشر جودة الهواء الأمريكي (US AQI)' if lang == 'ar' else 'US AQI'}: {_fmt_int(c.us_aqi, lang)}",
		f"{'مؤشر جودة الهواء الأوروبي (EU AQI)' if lang == 'ar' else 'European AQI'}: {_fmt_int(c.european_aqi, lang)}",
		f"{'تركيز الغبار الصحراوي (Dust)' if lang == 'ar' else 'Desert Dust'}: {_fmt_ugm3(c.dust_ugm3, lang)}",
		f"{'الجسيمات العالقة (PM10)' if lang == 'ar' else 'PM10 Particulate Matter'}: {_fmt_ugm3(c.pm10_ugm3, lang)}",
		f"{'الجسيمات الدقيقة (PM2.5)' if lang == 'ar' else 'PM2.5 Fine Particulate'}: {_fmt_ugm3(c.pm2_5_ugm3, lang)}",
		f"{'العمق البصري للهباء الجوي (AOD)' if lang == 'ar' else 'Aerosol Optical Depth (AOD)'}: {_fmt_aod(c.aerosol_optical_depth, lang)}",
		f"{tr('UV Index')}: {format_uv(c.uv_index, tr)}",
	]
	if c.grass_pollen is not None:
		lines.append(f"{'حبوب لقاح الأعشاب' if lang == 'ar' else 'Grass Pollen'}: {c.grass_pollen:.1f}")
	if c.olive_pollen is not None:
		lines.append(f"{'حبوب لقاح الزيتون' if lang == 'ar' else 'Olive Pollen'}: {c.olive_pollen:.1f}")
	if c.birch_pollen is not None:
		lines.append(f"{'حبوب لقاح البتولا' if lang == 'ar' else 'Birch Pollen'}: {c.birch_pollen:.1f}")

	lines.append("")
	lines.append(f"--- {'تحليل موجات الغبار والإرشادات الصحية (48 ساعة)' if lang == 'ar' else '48-Hour Dust Wave Analysis & Health Guidance'} ---")
	if diag.has_dust_storm or diag.has_notable_dust:
		kind_txt = (
			("عاصفة ترابية / غبار كثيف" if diag.has_dust_storm else "موجة غبار ملحوظة")
			if lang == "ar"
			else ("Dust Storm / Heavy Dust" if diag.has_dust_storm else "Notable Dust Wave")
		)
		if lang == "ar":
			lines.append(
				f"الحالة المرصودة: {kind_txt} | البداية: {_short_time(diag.onset_time or c.time)} | "
				f"الذروة: {_short_time(diag.peak_time)} ({_fmt_ugm3(diag.peak_dust_ugm3, 'ar')}) | "
				f"عدد ساعات الغبار المرتفع: {diag.dust_hours_count}"
			)
		else:
			lines.append(
				f"Detected Episode: {kind_txt} | Onset: {_short_time(diag.onset_time or c.time)} | "
				f"Peak: {_short_time(diag.peak_time)} ({_fmt_ugm3(diag.peak_dust_ugm3, 'en')}) | "
				f"Elevated Hours: {diag.dust_hours_count}"
			)
	for g in (diag.guidance_ar if lang == "ar" else diag.guidance_en):
		lines.append(f"* {g}")

	return "\n".join(lines)


def format_air_quality_html(report: AirQualityReport, lang_preference: str = "auto") -> str:
	"""Generates accessible semantic HTML report for Air Quality & Dust (48h)."""
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	diag = analyze_air_quality(report)
	c = report.current
	plain_text = format_air_quality_text(report, lang_preference)

	title = (
		f"تقرير جودة الهواء والغبار والعواصف الترابية: {report.location_name}"
		if lang == "ar"
		else f"Air Quality & Dust Report: {report.location_name}"
	)
	aqi_lbl = diag.aqi_label_ar if lang == "ar" else diag.aqi_label_en

	cur_rows: List[Tuple[str, str]] = [
		("التصنيف الصحي العام" if lang == "ar" else "Overall Air Quality Rating", aqi_lbl),
		("مؤشر جودة الهواء الأمريكي (US AQI)" if lang == "ar" else "US Air Quality Index (US AQI)", _fmt_int(c.us_aqi, lang)),
		("مؤشر جودة الهواء الأوروبي (EU AQI)" if lang == "ar" else "European Air Quality Index (EU AQI)", _fmt_int(c.european_aqi, lang)),
		("تركيز الغبار الصحراوي (Dust)" if lang == "ar" else "Desert Dust Concentration", _fmt_ugm3(c.dust_ugm3, lang)),
		("الجسيمات العالقة (PM10)" if lang == "ar" else "Particulate Matter PM10", _fmt_ugm3(c.pm10_ugm3, lang)),
		("الجسيمات الدقيقة (PM2.5)" if lang == "ar" else "Fine Particulate Matter PM2.5", _fmt_ugm3(c.pm2_5_ugm3, lang)),
		("العمق البصري للهباء الجوي (AOD)" if lang == "ar" else "Aerosol Optical Depth (AOD)", _fmt_aod(c.aerosol_optical_depth, lang)),
		(tr("UV Index"), format_uv(c.uv_index, tr)),
	]
	pollen_unit = "حبة/م³" if lang == "ar" else "grains/m³"
	if c.grass_pollen is not None:
		cur_rows.append(("حبوب لقاح الأعشاب" if lang == "ar" else "Grass Pollen", f"{c.grass_pollen:.1f} {pollen_unit}"))
	if c.olive_pollen is not None:
		cur_rows.append(("حبوب لقاح الزيتون" if lang == "ar" else "Olive Pollen", f"{c.olive_pollen:.1f} {pollen_unit}"))
	if c.birch_pollen is not None:
		cur_rows.append(("حبوب لقاح البتولا" if lang == "ar" else "Birch Pollen", f"{c.birch_pollen:.1f} {pollen_unit}"))

	cur_trs = "".join(
		f"<tr><th scope=\"row\">{e(k)}</th><td>{e(v)}</td></tr>" for k, v in cur_rows
	)

	dust_sec_title = (
		"رصد موجات الغبار والإرشادات الصحية (48 ساعة)"
		if lang == "ar"
		else "48-Hour Dust Wave Detection & Health Guidance"
	)
	dust_summary_p = ""
	if diag.has_dust_storm or diag.has_notable_dust:
		if lang == "ar":
			ep_name = "عاصفة ترابية / أتربة كثيفة" if diag.has_dust_storm else "موجة غبار ملحوظة"
			dust_summary_p = (
				f"<p><strong>تنبيه غبار:</strong> رُصدت {e(ep_name)} تبدأ عند {e(_short_time(diag.onset_time or c.time))} "
				f"وتبلغ ذروتها عند {e(_short_time(diag.peak_time))} بتركيز {e(_fmt_ugm3(diag.peak_dust_ugm3, 'ar'))} "
				f"(إجمالي {diag.dust_hours_count} ساعة من الغبار المرتفع).</p>"
			)
		else:
			ep_name = "Dust Storm / Heavy Dust" if diag.has_dust_storm else "Notable Dust Wave"
			dust_summary_p = (
				f"<p><strong>Dust Alert:</strong> {e(ep_name)} detected starting at {e(_short_time(diag.onset_time or c.time))} "
				f"and peaking at {e(_short_time(diag.peak_time))} with {e(_fmt_ugm3(diag.peak_dust_ugm3, 'en'))} "
				f"({diag.dust_hours_count} hours of elevated dust).</p>"
			)
	else:
		no_dust = (
			f"لا تُظهر التوقعات موجات غبار كثيفة خلال الـ 48 ساعة القادمة (أقصى تركيز متوقع {e(_fmt_ugm3(diag.peak_dust_ugm3, 'ar'))})."
			if lang == "ar"
			else f"No dense dust waves detected over the next 48 hours (peak forecast dust {e(_fmt_ugm3(diag.peak_dust_ugm3, 'en'))})."
		)
		dust_summary_p = f"<p>{no_dust}</p>"

	guidance_ul = (
		"<ul>"
		+ "".join(
			f"<li>{e(item)}</li>"
			for item in (diag.guidance_ar if lang == "ar" else diag.guidance_en)
		)
		+ "</ul>"
	)

	hourly_title = (
		"التوقعات الساعية لجودة الهواء والغبار (48 ساعة)"
		if lang == "ar"
		else "48-Hour Hourly Air Quality & Dust Forecast"
	)
	hourly_trs_list: List[str] = []
	for hp in report.hourly[:48]:
		_, h_ar, h_en = classify_aqi(hp.us_aqi, hp.european_aqi)
		h_cat = h_ar if lang == "ar" else h_en
		hourly_trs_list.append(
			"<tr>"
			f"<th scope=\"row\">{e(_short_time(hp.time))}</th>"
			f"<td>{e(h_cat)}</td>"
			f"<td>{e(_fmt_int(hp.us_aqi, lang))} / {e(_fmt_int(hp.european_aqi, lang))}</td>"
			f"<td>{e(_fmt_ugm3(hp.dust_ugm3, lang))}</td>"
			f"<td>{e(_fmt_ugm3(hp.pm10_ugm3, lang))}</td>"
			f"<td>{e(_fmt_ugm3(hp.pm2_5_ugm3, lang))}</td>"
			f"<td>{e(_fmt_aod(hp.aerosol_optical_depth, lang))}</td>"
			f"<td>{e(format_uv(hp.uv_index, tr))}</td>"
			"</tr>"
		)

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{_build_copy_script_and_button(plain_text, tr)}"
		f"<h2>{'المؤشرات الحالية لجودة الهواء والغبار' if lang == 'ar' else 'Current Air Quality & Dust Indicators'}</h2>"
		f"<table border=\"1\"><caption>{e(title)}</caption>"
		f"<thead><tr><th scope=\"col\">{e(tr('Parameter'))}</th><th scope=\"col\">{e(tr('Value'))}</th></tr></thead>"
		f"<tbody>{cur_trs}</tbody></table>"
		f"<h2>{e(dust_sec_title)}</h2>"
		f"{dust_summary_p}{guidance_ul}"
		f"<h2>{e(hourly_title)}</h2>"
		f"<table border=\"1\"><caption>{e(hourly_title)}</caption>"
		"<thead><tr>"
		f"<th scope=\"col\">{e(tr('Time'))}</th>"
		f"<th scope=\"col\">{'التصنيف' if lang == 'ar' else 'Category'}</th>"
		f"<th scope=\"col\">US / EU AQI</th>"
		f"<th scope=\"col\">{'الغبار' if lang == 'ar' else 'Dust'}</th>"
		f"<th scope=\"col\">PM10</th>"
		f"<th scope=\"col\">PM2.5</th>"
		f"<th scope=\"col\">AOD</th>"
		f"<th scope=\"col\">UV</th>"
		f"</tr></thead><tbody>{''.join(hourly_trs_list)}</tbody></table>"
		"</body></html>"
	)


# =====================================================================
# Marine Weather & Douglas Sea Scale
# =====================================================================

def classify_douglas_sea_state(wave_height_m: Optional[float]) -> Tuple[int, str, str, str, str]:
	"""Classifies significant wave height (m) on the Douglas Sea Scale.

	Returns (degree, state_ar, state_en, advisory_ar, advisory_en).
	"""
	if wave_height_m is None:
		return (
			-1,
			"غير متاح",
			"N/A",
			"لا تتوفر قراءات حالية لارتفاع الموج.",
			"Current wave height readings are unavailable.",
		)
	h = float(wave_height_m)
	if h < 0.10:
		return (
			0,
			"هادئ جدًا (زجاجي)",
			"Calm (Glassy)",
			"البحر هادئ تمامًا ومثالي للسباحة والغوص وكافة القوارب الصغيرة.",
			"Sea is glassy calm; ideal for swimming, diving, and all small craft.",
		)
	if h < 0.50:
		return (
			2,
			"هادئ إلى خفيف الموج",
			"Calm to Smooth",
			"أجواء بحرية هادئة وملائمة جدًا للملاحة الساحلية والنزهات البحرية والسباحة.",
			"Smooth sea conditions; very favorable for coastal boating, swimming, and marine leisure.",
		)
	if h < 1.25:
		return (
			3,
			"خفيف الموج",
			"Slight",
			"البحر خفيف الموج وملائم للملاحة، مع أخذ الحيطة المعتادة للقوارب الصغيرة جدًا.",
			"Slight waves; suitable for general boating with normal caution for very small craft.",
		)
	if h < 2.50:
		return (
			4,
			"معتدل الموج",
			"Moderate",
			"البحر معتدل الموج؛ يُنصح بالحذر لمرتادي القوارب الصغيرة والسباحة قرب الشواطئ المفتوحة.",
			"Moderate sea state; exercise caution with small boats and open-beach swimming.",
		)
	if h < 4.00:
		return (
			5,
			"مضطرب",
			"Rough",
			"البحر مضطرب؛ يُنصح بتجنب الإبحار بالقوارب الصغيرة والامتناع عن السباحة.",
			"Rough sea state; small craft should remain in port and swimming is not advised.",
		)
	if h < 6.00:
		return (
			6,
			"هائج",
			"Very Rough",
			"تحذير بحري: البحر هائج والأمواج مرتفعة؛ خطر على الملاحة الساحلية والقوارب المتوسطة والصغيرة.",
			"Marine warning: very rough sea with high waves; hazardous for coastal navigation and small/medium vessels.",
		)
	return (
		7,
		"شديد الهيجان",
		"High / Phenomenal",
		"تحذير بحري شديد: البحر شديد الهيجان؛ يُحظر ارتياد البحر والأنشطة البحرية كافة.",
		"Severe marine warning: high dangerous seas; suspend marine navigation and coastal activities.",
	)


def format_marine_inland_message(lang_preference: str = "auto") -> str:
	"""Polite localized message when a selected location is landlocked/inland."""
	_tr, lang = get_translator(lang_preference)
	if lang == "ar":
		return "الموقع المحدد منطقة داخلية ولا تتوفر له بيانات بحرية."
	return "The selected location is an inland area and no marine data is available."


def select_marine_sound(report: MarineReport) -> str:
	"""Selects marine surf sound (or windy sound when waves are rough >= 3.0 m)."""
	if report.current.wave_height_m is not None and report.current.wave_height_m >= 3.0:
		return "windy"
	return "marine"


def _fmt_wave_m(val: Optional[float], tr: Callable[[str], str]) -> str:
	if val is None:
		return tr("N/A")
	return f"{val:.2f} {tr('m')}"


def _fmt_period_s(val: Optional[float], lang: str) -> str:
	if val is None:
		return "غير متاح" if lang == "ar" else "N/A"
	unit = "ثانية" if lang == "ar" else "s"
	return f"{val:.1f} {unit}"


def _fmt_signed_msl_m(val: Optional[float], tr: Callable[[str], str]) -> str:
	if val is None:
		return tr("N/A")
	sign = "+" if val > 0 else ""
	return f"{sign}{val:.2f} {tr('m')}"


@dataclass
class TideExtremum:
	"""A detected local High Tide (`'high'`) or Low Tide (`'low'`) event."""

	kind: str  # "high" | "low"
	time: str
	height_msl_m: float


@dataclass
class TideAnalysis:
	"""Current tidal trend and upcoming 48-hour High/Low Tide schedule."""

	available: bool
	current_height_msl_m: Optional[float] = None
	trend_key: str = "steady"  # "rising" | "falling" | "high_slack" | "low_slack" | "steady"
	trend_ar: str = ""
	trend_en: str = ""
	extrema: List[TideExtremum] = field(default_factory=list)


def analyze_tides(report: MarineReport, horizon_hours: int = 48) -> TideAnalysis:
	"""Extracts current tidal trend (rising vs falling) and 48h High/Low Tide peaks from `sea_level_height_msl_m`."""
	if report.is_inland or not report.hourly:
		return TideAnalysis(available=False)

	valid_series: List[Tuple[int, str, float]] = [
		(idx, hp.time, float(hp.sea_level_height_msl_m))
		for idx, hp in enumerate(report.hourly[:72])
		if hp.sea_level_height_msl_m is not None
	]
	if len(valid_series) < 3:
		return TideAnalysis(available=False)

	# Locate current hour index in `valid_series`
	cur_time_prefix = (report.current.time or "")[:13]
	cur_pos = 0
	if cur_time_prefix:
		for pos, (_orig_i, t_str, _h_val) in enumerate(valid_series):
			if t_str.startswith(cur_time_prefix):
				cur_pos = pos
				break

	cur_h = (
		report.current.sea_level_height_msl_m
		if report.current.sea_level_height_msl_m is not None
		else valid_series[cur_pos][2]
	)

	prev_h = valid_series[cur_pos - 1][2] if cur_pos > 0 else None
	next_h = valid_series[cur_pos + 1][2] if (cur_pos + 1) < len(valid_series) else None

	eps = 0.008  # 8 mm threshold for slack water detection
	if prev_h is not None and next_h is not None:
		d_prev = cur_h - prev_h
		d_next = next_h - cur_h
		if d_prev >= eps and d_next <= -eps:
			t_key = "high_slack"
			t_ar = "قرب ذروة المد الأعلى (بداية التحول نحو الجزر)"
			t_en = "Near High Tide Peak (turning to ebb)"
		elif d_prev <= -eps and d_next >= eps:
			t_key = "low_slack"
			t_ar = "قرب قاع الجزر الأدنى (بداية التحول نحو المد)"
			t_en = "Near Low Tide Trough (turning to flood)"
		elif (next_h - prev_h) > eps or d_next > eps:
			t_key = "rising"
			t_ar = "في حالة مد (ارتفاع تدريجي لمستوى سطح البحر)"
			t_en = "Rising Tide (Flooding / Sea Level Rising)"
		elif (next_h - prev_h) < -eps or d_next < -eps:
			t_key = "falling"
			t_ar = "في حالة جزر (انحسار تدريجي لمستوى سطح البحر)"
			t_en = "Falling Tide (Ebbing / Sea Level Falling)"
		else:
			t_key = "steady"
			t_ar = "مستوى البحر شبه مستقر حاليًا"
			t_en = "Sea level currently steady (slack tide)"
	elif next_h is not None:
		if (next_h - cur_h) > eps:
			t_key, t_ar, t_en = "rising", "في حالة مد (ارتفاع تدريجي لمستوى سطح البحر)", "Rising Tide (Flooding)"
		elif (next_h - cur_h) < -eps:
			t_key, t_ar, t_en = "falling", "في حالة جزر (انحسار تدريجي لمستوى سطح البحر)", "Falling Tide (Ebbing)"
		else:
			t_key, t_ar, t_en = "steady", "مستوى البحر شبه مستقر حاليًا", "Sea level currently steady"
	else:
		t_key, t_ar, t_en = "steady", "مستوى البحر شبه مستقر حاليًا", "Sea level currently steady"

	# Collapse adjacent equal-height plateau points to detect flat-topped High/Low Tides cleanly
	window = valid_series[cur_pos : cur_pos + max(6, int(horizon_hours) + 1)]
	compressed: List[Tuple[str, float]] = []
	for _orig_i, t_str, h_val in window:
		if compressed and abs(h_val - compressed[-1][1]) < 1e-4:
			continue
		compressed.append((t_str, h_val))

	raw_extrema: List[TideExtremum] = []
	for i in range(1, len(compressed) - 1):
		t_i, h_i = compressed[i]
		h_prev = compressed[i - 1][1]
		h_next = compressed[i + 1][1]
		if h_i > h_prev and h_i > h_next:
			raw_extrema.append(TideExtremum(kind="high", time=t_i, height_msl_m=round(h_i, 2)))
		elif h_i < h_prev and h_i < h_next:
			raw_extrema.append(TideExtremum(kind="low", time=t_i, height_msl_m=round(h_i, 2)))

	# Filter out tiny numerical micro-jitter (< 2 cm swing between consecutive extrema)
	filtered: List[TideExtremum] = []
	for ev in raw_extrema:
		if not filtered:
			filtered.append(ev)
			continue
		last = filtered[-1]
		if last.kind == ev.kind:
			if (ev.kind == "high" and ev.height_msl_m > last.height_msl_m) or (
				ev.kind == "low" and ev.height_msl_m < last.height_msl_m
			):
				filtered[-1] = ev
		elif abs(ev.height_msl_m - last.height_msl_m) >= 0.02:
			filtered.append(ev)

	return TideAnalysis(
		available=True,
		current_height_msl_m=round(float(cur_h), 2),
		trend_key=t_key,
		trend_ar=t_ar,
		trend_en=t_en,
		extrema=filtered[:16],
	)


_TIDE_DISCLAIMER_AR = (
	"تنبيه ملاحي: تقديرات المد والجزر مستمدة من نموذج محيطات عالمي تقريبي (نسبةً لمتوسط سطح البحر MSL)، "
	"وهي للاسترشاد العام وليست بديلًا عن جداول الموانئ الرسمية عند الملاحة الدقيقة."
)
_TIDE_DISCLAIMER_EN = (
	"Navigation Notice: Tidal heights and times are approximate global ocean-model estimates (relative to Mean Sea Level) "
	"and are not a substitute for official harbor tide tables in precision navigation."
)


def format_marine_text(
	report: MarineReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	"""Plain-text Marine Weather Bulletin for clipboard export."""
	if report.is_inland:
		return format_marine_inland_message(lang_preference)
	tr, lang = get_translator(lang_preference)
	c = report.current
	_deg, st_ar, st_en, adv_ar, adv_en = classify_douglas_sea_state(c.wave_height_m)
	tides = analyze_tides(report, horizon_hours=48)

	title = (
		f"النشرة البحرية وحالة الأمواج والمد والجزر: {report.location_name}"
		if lang == "ar"
		else f"Marine Weather, Wave & Tide Bulletin: {report.location_name}"
	)
	lines: List[str] = [f"=== {title} ==="]

	if tides.available:
		lines.append("")
		lines.append(f"--- {'حالة المد والجزر (48 ساعة القادمة)' if lang == 'ar' else 'Tidal State & High/Low Tides (Next 48 Hours)'} ---")
		lines.append(
			f"{'اتجاه البحر الحالي' if lang == 'ar' else 'Current Tide State'}: {tides.trend_ar if lang == 'ar' else tides.trend_en} "
			f"({_fmt_signed_msl_m(tides.current_height_msl_m, tr)})"
		)
		for ev in tides.extrema:
			ev_lbl = (
				("المد الأعلى" if ev.kind == "high" else "الجزر الأدنى")
				if lang == "ar"
				else ("High Tide" if ev.kind == "high" else "Low Tide")
			)
			lines.append(f"* {ev_lbl}: {_short_time(ev.time)} ({_fmt_signed_msl_m(ev.height_msl_m, tr)})")
		lines.append(_TIDE_DISCLAIMER_AR if lang == "ar" else _TIDE_DISCLAIMER_EN)
		lines.append("")

	lines.extend(
		[
			f"{'حالة البحر (مقياس دوغلاس)' if lang == 'ar' else 'Sea State (Douglas Scale)'}: {st_ar if lang == 'ar' else st_en}",
			f"{'ارتفاع الموج الكلي' if lang == 'ar' else 'Significant Wave Height'}: {_fmt_wave_m(c.wave_height_m, tr)}",
			f"{'اتجاه الموج' if lang == 'ar' else 'Wave Direction'}: {degrees_to_compass(c.wave_direction_deg, tr)}",
			f"{'فترة الموج' if lang == 'ar' else 'Wave Period'}: {_fmt_period_s(c.wave_period_s, lang)}",
			f"{'ارتفاع موج الرياح' if lang == 'ar' else 'Wind Wave Height'}: {_fmt_wave_m(c.wind_wave_height_m, tr)}",
			f"{'ارتفاع الأمواج المنتفخة (Swell)' if lang == 'ar' else 'Swell Wave Height'}: {_fmt_wave_m(c.swell_wave_height_m, tr)}",
			f"{'حرارة سطح البحر' if lang == 'ar' else 'Sea Surface Temperature'}: {format_temp(c.sea_surface_temp_c, units, tr)}",
			f"{'توصية الملاحة' if lang == 'ar' else 'Marine Advisory'}: {adv_ar if lang == 'ar' else adv_en}",
			"",
			f"--- {'التوقعات البحرية اليومية' if lang == 'ar' else 'Daily Marine Outlook'} ---",
		]
	)
	for dp in report.daily[:5]:
		_, d_ar, d_en, _, _ = classify_douglas_sea_state(dp.wave_height_max_m)
		lines.append(
			f"{dp.date} | {d_ar if lang == 'ar' else d_en} | "
			f"{_fmt_wave_m(dp.wave_height_max_m, tr)} | "
			f"{degrees_to_compass(dp.wave_direction_dominant_deg, tr, False)} | "
			f"{_fmt_period_s(dp.wave_period_max_s, lang)}"
		)
	return "\n".join(lines)


def format_marine_html(
	report: MarineReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	"""Generates accessible semantic HTML Marine Weather Bulletin (current + 48h hourly + 5-day daily)."""
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape

	if report.is_inland:
		msg = format_marine_inland_message(lang_preference)
		return (
			f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
			f"<title>{e(report.location_name)}</title></head><body><p>{e(msg)}</p></body></html>"
		)

	c = report.current
	plain_text = format_marine_text(report, units, lang_preference)
	_deg, st_ar, st_en, adv_ar, adv_en = classify_douglas_sea_state(c.wave_height_m)
	tides = analyze_tides(report, horizon_hours=48)

	title = (
		f"النشرة البحرية وحالة الأمواج والمد والجزر: {report.location_name}"
		if lang == "ar"
		else f"Marine Weather, Wave & Tide Bulletin: {report.location_name}"
	)

	tides_html_block = ""
	if tides.available:
		tide_sec_title = (
			"حالة المد والجزر (48 ساعة القادمة)"
			if lang == "ar"
			else "Tidal State & High/Low Tides (Next 48 Hours)"
		)
		trend_lbl = tides.trend_ar if lang == "ar" else tides.trend_en
		cur_msl_str = _fmt_signed_msl_m(tides.current_height_msl_m, tr)
		tide_rows: List[str] = []
		for ev in tides.extrema:
			ev_lbl = (
				("المد الأعلى (High Tide)" if ev.kind == "high" else "الجزر الأدنى (Low Tide)")
				if lang == "ar"
				else ("High Tide" if ev.kind == "high" else "Low Tide")
			)
			tide_rows.append(
				"<tr>"
				f"<th scope=\"row\">{e(ev_lbl)}</th>"
				f"<td>{e(_short_time(ev.time))}</td>"
				f"<td>{e(_fmt_signed_msl_m(ev.height_msl_m, tr))}</td>"
				"</tr>"
			)
		tide_table = ""
		if tide_rows:
			th_type = "الظاهرة" if lang == "ar" else "Tide Phase"
			th_time = tr("Time")
			th_h = "المستوى نسبةً لسطح البحر (MSL)" if lang == "ar" else "Sea Level Height (MSL)"
			tide_table = (
				f"<table border=\"1\"><caption>{e(tide_sec_title)}</caption>"
				f"<thead><tr><th scope=\"col\">{e(th_type)}</th><th scope=\"col\">{e(th_time)}</th>"
				f"<th scope=\"col\">{e(th_h)}</th></tr></thead>"
				f"<tbody>{''.join(tide_rows)}</tbody></table>"
			)
		tides_html_block = (
			f"<h2>{e(tide_sec_title)}</h2>"
			f"<p><strong>{'اتجاه البحر الآن' if lang == 'ar' else 'Current Tide Trend'}:</strong> "
			f"{e(trend_lbl)} — {'المستوى الحالي' if lang == 'ar' else 'Current MSL'}: {e(cur_msl_str)}.</p>"
			f"{tide_table}"
			f"<p><em>{e(_TIDE_DISCLAIMER_AR if lang == 'ar' else _TIDE_DISCLAIMER_EN)}</em></p>"
		)
	cur_rows = [
		("حالة البحر (مقياس دوغلاس)" if lang == "ar" else "Sea State (Douglas Scale)", st_ar if lang == "ar" else st_en),
		("ارتفاع الموج الكلي" if lang == "ar" else "Significant Wave Height", _fmt_wave_m(c.wave_height_m, tr)),
		("اتجاه الموج" if lang == "ar" else "Wave Direction", degrees_to_compass(c.wave_direction_deg, tr)),
		("فترة الموج" if lang == "ar" else "Wave Period", _fmt_period_s(c.wave_period_s, lang)),
		("ارتفاع موج الرياح" if lang == "ar" else "Wind Wave Height", _fmt_wave_m(c.wind_wave_height_m, tr)),
		("الأمواج المنتفخة / البعيدة (Swell)" if lang == "ar" else "Swell Wave Height", _fmt_wave_m(c.swell_wave_height_m, tr)),
	]
	if c.sea_surface_temp_c is not None:
		cur_rows.append(
			("درجة حرارة سطح البحر" if lang == "ar" else "Sea Surface Temperature", format_temp(c.sea_surface_temp_c, units, tr))
		)

	cur_trs = "".join(
		f"<tr><th scope=\"row\">{e(k)}</th><td>{e(v)}</td></tr>" for k, v in cur_rows
	)

	hourly_title = (
		"التوقعات الساعية للأمواج (48 ساعة)"
		if lang == "ar"
		else "48-Hour Hourly Marine Forecast"
	)
	hourly_trs: List[str] = []
	for hp in report.hourly[:48]:
		_, h_ar, h_en, _, _ = classify_douglas_sea_state(hp.wave_height_m)
		hourly_trs.append(
			"<tr>"
			f"<th scope=\"row\">{e(_short_time(hp.time))}</th>"
			f"<td>{e(h_ar if lang == 'ar' else h_en)}</td>"
			f"<td>{e(_fmt_wave_m(hp.wave_height_m, tr))}</td>"
			f"<td>{e(degrees_to_compass(hp.wave_direction_deg, tr, False))}</td>"
			f"<td>{e(_fmt_period_s(hp.wave_period_s, lang))}</td>"
			f"<td>{e(_fmt_wave_m(hp.wind_wave_height_m, tr))}</td>"
			f"<td>{e(_fmt_wave_m(hp.swell_wave_height_m, tr))}</td>"
			f"<td>{e(format_temp(hp.sea_surface_temp_c, units, tr))}</td>"
			"</tr>"
		)

	daily_title = (
		"التوقعات البحرية اليومية (5 أيام)"
		if lang == "ar"
		else "5-Day Daily Marine Forecast"
	)
	daily_trs: List[str] = []
	for dp in report.daily[:5]:
		_, d_ar, d_en, _, _ = classify_douglas_sea_state(dp.wave_height_max_m)
		daily_trs.append(
			"<tr>"
			f"<th scope=\"row\">{e(dp.date)}</th>"
			f"<td>{e(d_ar if lang == 'ar' else d_en)}</td>"
			f"<td>{e(_fmt_wave_m(dp.wave_height_max_m, tr))}</td>"
			f"<td>{e(degrees_to_compass(dp.wave_direction_dominant_deg, tr, False))}</td>"
			f"<td>{e(_fmt_period_s(dp.wave_period_max_s, lang))}</td>"
			f"<td>{e(_fmt_wave_m(dp.wind_wave_height_max_m, tr))}</td>"
			f"<td>{e(_fmt_wave_m(dp.swell_wave_height_max_m, tr))}</td>"
			"</tr>"
		)

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{_build_copy_script_and_button(plain_text, tr)}"
		f"{tides_html_block}"
		f"<h2>{'الحالة البحرية الراهنة وتوصية الملاحة' if lang == 'ar' else 'Current Sea State & Navigation Advisory'}</h2>"
		f"<p><strong>{'التوصية البحرية' if lang == 'ar' else 'Navigation Advisory'}:</strong> {e(adv_ar if lang == 'ar' else adv_en)}</p>"
		f"<table border=\"1\"><caption>{e(title)}</caption>"
		f"<thead><tr><th scope=\"col\">{e(tr('Parameter'))}</th><th scope=\"col\">{e(tr('Value'))}</th></tr></thead>"
		f"<tbody>{cur_trs}</tbody></table>"
		f"<h2>{e(hourly_title)}</h2>"
		f"<table border=\"1\"><caption>{e(hourly_title)}</caption>"
		"<thead><tr>"
		f"<th scope=\"col\">{e(tr('Time'))}</th>"
		f"<th scope=\"col\">{'حالة البحر' if lang == 'ar' else 'Sea State'}</th>"
		f"<th scope=\"col\">{'ارتفاع الموج' if lang == 'ar' else 'Wave Height'}</th>"
		f"<th scope=\"col\">{'الاتجاه' if lang == 'ar' else 'Direction'}</th>"
		f"<th scope=\"col\">{'الفترة' if lang == 'ar' else 'Period'}</th>"
		f"<th scope=\"col\">{'موج الرياح' if lang == 'ar' else 'Wind Wave'}</th>"
		f"<th scope=\"col\">Swell</th>"
		f"<th scope=\"col\">{'حرارة البحر' if lang == 'ar' else 'Sea Temp'}</th>"
		f"</tr></thead><tbody>{''.join(hourly_trs)}</tbody></table>"
		f"<h2>{e(daily_title)}</h2>"
		f"<table border=\"1\"><caption>{e(daily_title)}</caption>"
		"<thead><tr>"
		f"<th scope=\"col\">{e(tr('Date'))}</th>"
		f"<th scope=\"col\">{'حالة البحر' if lang == 'ar' else 'Sea State'}</th>"
		f"<th scope=\"col\">{'أقصى موج' if lang == 'ar' else 'Max Wave'}</th>"
		f"<th scope=\"col\">{'الاتجاه السائد' if lang == 'ar' else 'Dominant Dir'}</th>"
		f"<th scope=\"col\">{'أقصى فترة' if lang == 'ar' else 'Max Period'}</th>"
		f"<th scope=\"col\">{'أقصى موج رياح' if lang == 'ar' else 'Max Wind Wave'}</th>"
		f"<th scope=\"col\">Max Swell</th>"
		f"</tr></thead><tbody>{''.join(daily_trs)}</tbody></table>"
		"</body></html>"
	)
