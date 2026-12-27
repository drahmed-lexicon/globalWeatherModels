# -*- coding: utf-8 -*-
"""Pure-Python Astronomical Twilight & Five Daily Prayer Times calculator (`prayer_twilight.py`).

Zero external dependencies, works 100% offline using high-precision solar declination &
Equation of Time (NOAA / Jean Meeus):
  - Civil (-6°), Nautical (-12°), and Astronomical (-18°) twilight (morning & evening)
  - Fajr, Sunrise, Dhuhr, Asr (Standard/Shafi'i or Hanafi), Maghrib, and Isha
  - Supported authorities: Egyptian General Authority of Survey (default 19.5°/17.5°),
    Umm al-Qura (18.5°/90m), Muslim World League (18°/17°), and ISNA (15°/15°).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone as dt_timezone
import html
import math
from typing import Any, Dict, List, Optional, Tuple

from .weather_data import _build_copy_script_and_button, get_translator

PRAYER_METHODS: Dict[str, Dict[str, Any]] = {
	"egypt": {
		"name_ar": "الهيئة المصرية العامة للمساحة (19.5° / 17.5°)",
		"name_en": "Egyptian General Authority of Survey (19.5° / 17.5°)",
		"fajr_angle": 19.5,
		"isha_angle": 17.5,
		"isha_minutes": None,
	},
	"umm_al_qura": {
		"name_ar": "أم القرى — مكة المكرمة (18.5° / 90 دقيقة)",
		"name_en": "Umm al-Qura University, Makkah (18.5° / 90 min)",
		"fajr_angle": 18.5,
		"isha_angle": None,
		"isha_minutes": 90.0,
	},
	"mwl": {
		"name_ar": "رابطة العالم الإسلامي (18° / 17°)",
		"name_en": "Muslim World League (18° / 17°)",
		"fajr_angle": 18.0,
		"isha_angle": 17.0,
		"isha_minutes": None,
	},
	"isna": {
		"name_ar": "الجمعية الإسلامية لأمريكا الشمالية ISNA (15° / 15°)",
		"name_en": "ISNA — North America (15° / 15°)",
		"fajr_angle": 15.0,
		"isha_angle": 15.0,
		"isha_minutes": None,
	},
}

ASR_MADHHABS: Dict[str, Tuple[str, str, int]] = {
	"standard": ("الجمهور (الشافعي/المالكي/الحنبلي)", "Standard (Shafi'i / Maliki / Hanbali)", 1),
	"hanafi": ("المذهب الحنفي", "Hanafi", 2),
}


@dataclass
class PrayerAndTwilightTimes:
	location_name: str
	target_date: str
	latitude: float
	longitude: float
	utc_offset_hours: float
	method_id: str
	method_ar: str
	method_en: str
	asr_madhhab: str
	# Prayer times ("HH:MM" local 24h or "--:--")
	fajr: str
	sunrise: str
	dhuhr: str
	asr: str
	maghrib: str
	isha: str
	# Twilight times ("HH:MM" local 24h or "--:--")
	astro_dawn: str
	nautical_dawn: str
	civil_dawn: str
	civil_dusk: str
	nautical_dusk: str
	astro_dusk: str


def _julian_day_noon(d: date) -> float:
	y, m, day = d.year, d.month, d.day
	if m <= 2:
		y -= 1
		m += 12
	a = y // 100
	b = 2 - a + (a // 4)
	return int(365.25 * (y + 4716)) + int(30.6001 * (m + 1)) + day + b - 1524.5


def _solar_position(jd: float) -> Tuple[float, float]:
	"""Returns `(declination_deg, equation_of_time_hours)` for Julian Day `jd`."""
	d = jd - 2451545.0
	g = math.radians((357.529 + 0.98560028 * d) % 360.0)
	q = (280.459 + 0.98564736 * d) % 360.0
	lam = math.radians((q + 1.915 * math.sin(g) + 0.020 * math.sin(2.0 * g)) % 360.0)
	eps = math.radians(23.439 - 0.00000036 * d)

	ra_deg = math.degrees(math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))) % 360.0
	ra_hrs = ra_deg / 15.0
	decl_deg = math.degrees(math.asin(max(-1.0, min(1.0, math.sin(eps) * math.sin(lam)))))

	eqt = (q / 15.0) - ra_hrs
	while eqt > 12.0:
		eqt -= 24.0
	while eqt < -12.0:
		eqt += 24.0
	return decl_deg, eqt


def _hour_angle_hours(latitude_deg: float, decl_deg: float, altitude_deg: float) -> Optional[float]:
	lat_r = math.radians(latitude_deg)
	dec_r = math.radians(decl_deg)
	alt_r = math.radians(altitude_deg)
	denom = math.cos(lat_r) * math.cos(dec_r)
	if abs(denom) < 1e-12:
		return None
	cos_h = (math.sin(alt_r) - math.sin(lat_r) * math.sin(dec_r)) / denom
	if cos_h < -1.0 or cos_h > 1.0:
		return None
	return math.degrees(math.acos(cos_h)) / 15.0


def _format_local_hours(hours_val: Optional[float]) -> str:
	if hours_val is None or math.isnan(hours_val):
		return "--:--"
	norm = hours_val % 24.0
	total_min = int(round(norm * 60.0)) % (24 * 60)
	hh, mm = divmod(total_min, 60)
	return f"{hh:02d}:{mm:02d}"


def calculate_prayer_and_twilight(
	location_name: str,
	latitude: float,
	longitude: float,
	target_date: Optional[date] = None,
	utc_offset_seconds: Optional[int] = None,
	method_id: str = "egypt",
	asr_madhhab: str = "standard",
) -> PrayerAndTwilightTimes:
	"""Calculates local solar twilight and the 5 daily Islamic prayer times offline."""
	d = target_date or datetime.now(dt_timezone.utc).date()
	m_id = method_id if method_id in PRAYER_METHODS else "egypt"
	meta = PRAYER_METHODS[m_id]
	madh = asr_madhhab if asr_madhhab in ASR_MADHHABS else "standard"
	shadow_factor = ASR_MADHHABS[madh][2]

	if utc_offset_seconds is not None:
		tz_hours = float(utc_offset_seconds) / 3600.0
	else:
		tz_hours = round(float(longitude) / 15.0)

	jd_base = _julian_day_noon(d) + 0.5 - (float(longitude) / 360.0)
	decl_deg, eqt_hrs = _solar_position(jd_base)
	dhuhr_h = 12.0 + tz_hours - (float(longitude) / 15.0) - eqt_hrs

	def _morning_event(alt_deg: float) -> Optional[float]:
		ha = _hour_angle_hours(latitude, decl_deg, alt_deg)
		return (dhuhr_h - ha) if ha is not None else None

	def _evening_event(alt_deg: float) -> Optional[float]:
		ha = _hour_angle_hours(latitude, decl_deg, alt_deg)
		return (dhuhr_h + ha) if ha is not None else None

	sunrise_h = _morning_event(-0.833)
	maghrib_h = _evening_event(-0.833)
	fajr_h = _morning_event(-float(meta["fajr_angle"]))

	# Asr altitude: acot(shadow_factor + tan(|lat - decl|))
	asr_alt_deg = math.degrees(
		math.atan(1.0 / (shadow_factor + math.tan(math.radians(abs(float(latitude) - decl_deg)))))
	)
	asr_h = _evening_event(asr_alt_deg)

	if meta["isha_minutes"] is not None:
		isha_h = (maghrib_h + float(meta["isha_minutes"]) / 60.0) if maghrib_h is not None else None
	else:
		isha_h = _evening_event(-float(meta["isha_angle"]))

	return PrayerAndTwilightTimes(
		location_name=location_name,
		target_date=d.isoformat(),
		latitude=float(latitude),
		longitude=float(longitude),
		utc_offset_hours=tz_hours,
		method_id=m_id,
		method_ar=meta["name_ar"],
		method_en=meta["name_en"],
		asr_madhhab=madh,
		fajr=_format_local_hours(fajr_h),
		sunrise=_format_local_hours(sunrise_h),
		dhuhr=_format_local_hours(dhuhr_h),
		asr=_format_local_hours(asr_h),
		maghrib=_format_local_hours(maghrib_h),
		isha=_format_local_hours(isha_h),
		astro_dawn=_format_local_hours(_morning_event(-18.0)),
		nautical_dawn=_format_local_hours(_morning_event(-12.0)),
		civil_dawn=_format_local_hours(_morning_event(-6.0)),
		civil_dusk=_format_local_hours(_evening_event(-6.0)),
		nautical_dusk=_format_local_hours(_evening_event(-12.0)),
		astro_dusk=_format_local_hours(_evening_event(-18.0)),
	)


def format_prayer_twilight_lines(pt: PrayerAndTwilightTimes, lang: str = "ar") -> List[str]:
	if lang == "ar":
		madh_lbl = ASR_MADHHABS.get(pt.asr_madhhab, ASR_MADHHABS["standard"])[0]
		return [
			f"مواقيت الصلاة ({pt.method_ar} | العصر: {madh_lbl}):",
			f"  الفجر: {pt.fajr} | الشروق: {pt.sunrise} | الظهر: {pt.dhuhr} | العصر: {pt.asr} | المغرب: {pt.maghrib} | العشاء: {pt.isha}",
			"أوقات الشفق (صباحًا / مساءً):",
			f"  الشفق الفلكي (-18°): {pt.astro_dawn} / {pt.astro_dusk}",
			f"  الشفق البحري (-12°): {pt.nautical_dawn} / {pt.nautical_dusk}",
			f"  الشفق المدني (-6°): {pt.civil_dawn} / {pt.civil_dusk}",
		]
	madh_lbl = ASR_MADHHABS.get(pt.asr_madhhab, ASR_MADHHABS["standard"])[1]
	return [
		f"Prayer Times ({pt.method_en} | Asr: {madh_lbl}):",
		f"  Fajr: {pt.fajr} | Sunrise: {pt.sunrise} | Dhuhr: {pt.dhuhr} | Asr: {pt.asr} | Maghrib: {pt.maghrib} | Isha: {pt.isha}",
		"Astronomical Twilight (Morning / Evening):",
		f"  Astronomical (-18°): {pt.astro_dawn} / {pt.astro_dusk}",
		f"  Nautical (-12°): {pt.nautical_dawn} / {pt.nautical_dusk}",
		f"  Civil (-6°): {pt.civil_dawn} / {pt.civil_dusk}",
	]


def format_prayer_twilight_spoken(pt: PrayerAndTwilightTimes, iss_summary: str = "", lang_preference: str = "auto") -> str:
	_tr, lang = get_translator(lang_preference)
	if lang == "ar":
		base = (
			f"مواقيت الصلاة في {pt.location_name}: الفجر {pt.fajr}، الشروق {pt.sunrise}، الظهر {pt.dhuhr}، "
			f"العصر {pt.asr}، المغرب {pt.maghrib}، العشاء {pt.isha}."
		)
	else:
		base = (
			f"Prayer times for {pt.location_name}: Fajr {pt.fajr}, Sunrise {pt.sunrise}, Dhuhr {pt.dhuhr}, "
			f"Asr {pt.asr}, Maghrib {pt.maghrib}, Isha {pt.isha}."
		)
	return f"{base} {iss_summary}".strip() if iss_summary else base


def format_prayer_twilight_iss_html(
	pt: PrayerAndTwilightTimes,
	iss_report: Optional[Any] = None,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	title = (
		f"مواقيت الصلاة والشفق الفلكي ومحطة الفضاء الدولية — {pt.location_name}"
		if lang == "ar"
		else f"Prayer Times, Twilight & International Space Station — {pt.location_name}"
	)
	text_lines = [f"=== {title} ({pt.target_date}) ===", *format_prayer_twilight_lines(pt, lang)]
	if iss_report is not None:
		from .iss_tracker import format_iss_lines

		text_lines.append("")
		text_lines.extend(format_iss_lines(iss_report, lang))
	plain = "\n".join(text_lines)

	prayer_rows = [
		("الفجر" if lang == "ar" else "Fajr", pt.fajr),
		("الشروق" if lang == "ar" else "Sunrise", pt.sunrise),
		("الظهر" if lang == "ar" else "Dhuhr", pt.dhuhr),
		("العصر" if lang == "ar" else "Asr", pt.asr),
		("المغرب" if lang == "ar" else "Maghrib", pt.maghrib),
		("العشاء" if lang == "ar" else "Isha", pt.isha),
	]
	p_html = "".join(f"<tr><th scope=\"row\">{e(k)}</th><td>{e(v)}</td></tr>" for k, v in prayer_rows)

	twilight_rows = [
		("الشفق الفلكي (-18°)" if lang == "ar" else "Astronomical (-18°)", pt.astro_dawn, pt.astro_dusk),
		("الشفق البحري (-12°)" if lang == "ar" else "Nautical (-12°)", pt.nautical_dawn, pt.nautical_dusk),
		("الشفق المدني (-6°)" if lang == "ar" else "Civil (-6°)", pt.civil_dawn, pt.civil_dusk),
	]
	t_html = "".join(
		f"<tr><th scope=\"row\">{e(k)}</th><td>{e(m)}</td><td>{e(ev)}</td></tr>"
		for k, m, ev in twilight_rows
	)

	iss_html = ""
	if iss_report is not None:
		from .iss_tracker import format_iss_lines

		iss_items = "".join(f"<li>{e(ln)}</li>" for ln in format_iss_lines(iss_report, lang))
		iss_h = "الموقع الحي لمحطة الفضاء الدولية (ISS)" if lang == "ar" else "Live International Space Station (ISS)"
		iss_html = f"<h2>{e(iss_h)}</h2><ul>{iss_items}</ul>"

	method_note = pt.method_ar if lang == "ar" else pt.method_en
	body = (
		f"<h1>{e(title)}</h1>"
		f"<p><strong>{e(pt.target_date)}</strong> — {e(method_note)}</p>"
		f"{_build_copy_script_and_button(plain, tr)}"
		f"<h2>{'مواقيت الصلوات الخمس' if lang == 'ar' else 'Five Daily Prayer Times'}</h2>"
		f"<table border=\"1\"><thead><tr><th scope=\"col\">{'الصلاة' if lang == 'ar' else 'Prayer'}</th>"
		f"<th scope=\"col\">{'الوقت المحلي' if lang == 'ar' else 'Local Time'}</th></tr></thead>"
		f"<tbody>{p_html}</tbody></table>"
		f"<h2>{'أوقات الشفق الفلكي' if lang == 'ar' else 'Twilight Times'}</h2>"
		f"<table border=\"1\"><thead><tr><th scope=\"col\">{'النوع' if lang == 'ar' else 'Type'}</th>"
		f"<th scope=\"col\">{'صباحًا (الفجر)' if lang == 'ar' else 'Dawn'}</th>"
		f"<th scope=\"col\">{'مساءً (الغسق)' if lang == 'ar' else 'Dusk'}</th></tr></thead>"
		f"<tbody>{t_html}</tbody></table>"
		f"{iss_html}"
	)
	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>{body}</body></html>"
	)
