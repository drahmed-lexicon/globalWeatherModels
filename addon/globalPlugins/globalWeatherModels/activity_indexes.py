# -*- coding: utf-8 -*-
"""Daily Practical Activity Indexes (Driving, Respiratory/Allergy, Outdoor/Sports) (v2.0.0).

Computes 0–100 actionable comfort/safety scores for Today and Tomorrow from
already-fetched forecast and optional air-quality data (zero extra API calls
when caches are warm, zero external runtime dependencies).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import html
from typing import Dict, List, Optional, Sequence, Tuple

from .weather_data import (
	AirQualityHourPoint,
	AirQualityReport,
	DailyForecastPoint,
	ForecastReport,
	HourlyForecastPoint,
	UnitPreferences,
	_build_copy_script_and_button,
	get_translator,
)

ACTIVITY_INDEX_KEYS: Tuple[str, ...] = ("driving", "respiratory", "outdoor")

_FOG_CODES = frozenset({45, 48})
_FREEZING_CODES = frozenset({56, 57, 66, 67})
_SNOW_CODES = frozenset({71, 73, 75, 77, 85, 86})
_THUNDER_CODES = frozenset({95, 96, 99})


def clamp_score(val: float) -> int:
	return max(0, min(100, int(round(val))))


def classify_index_score(score: int) -> Tuple[str, str, str]:
	"""Returns `(tier_key, arabic_rating, english_rating)` for a `0..100` activity score."""
	s = clamp_score(score)
	if s >= 85:
		return ("excellent", "ممتاز", "Excellent")
	if s >= 70:
		return ("good", "جيد", "Good")
	if s >= 50:
		return ("fair", "متوسط / مقبول", "Fair / Moderate")
	if s >= 30:
		return ("poor", "منخفض / يتطلب حذرًا", "Poor / Caution")
	return ("hazardous", "غير ملائم / خطير", "Hazardous / Unfavorable")


def index_display_name(key: str, lang: str) -> str:
	names_ar = {
		"driving": "القيادة والسفر البري",
		"respiratory": "الحساسية والتنفس",
		"outdoor": "الأنشطة الخارجية والرياضة",
	}
	names_en = {
		"driving": "Driving & Road Travel",
		"respiratory": "Allergy & Respiratory",
		"outdoor": "Outdoor & Sports",
	}
	return (names_ar if lang == "ar" else names_en).get(key, key)


@dataclass
class ActivityIndexScore:
	"""Score (`0..100`), rating tier, contributing factors, and practical advice."""

	key: str
	score: int
	tier_key: str
	rating_ar: str
	rating_en: str
	advice_ar: str
	advice_en: str
	factors_ar: List[str] = field(default_factory=list)
	factors_en: List[str] = field(default_factory=list)


@dataclass
class DailyActivitySummary:
	"""Activity index bundle for a single forecast day (Today or Tomorrow)."""

	date: str
	day_label_ar: str
	day_label_en: str
	indexes: Dict[str, ActivityIndexScore] = field(default_factory=dict)


@dataclass
class ActivityIndexesReport:
	"""Complete Today & Tomorrow Daily Activity Indexes report for a location."""

	location_name: str
	has_air_quality_data: bool
	days: List[DailyActivitySummary] = field(default_factory=list)


def _hourly_slice_for_day(
	hours: Sequence[HourlyForecastPoint],
	date_iso: str,
	day_idx: int,
) -> List[HourlyForecastPoint]:
	matched = [hp for hp in hours if date_iso and hp.time.startswith(date_iso)]
	if matched:
		return matched
	start = day_idx * 24
	return list(hours[start : start + 24])


def _aq_slice_for_day(
	aq_report: Optional[AirQualityReport],
	date_iso: str,
	day_idx: int,
) -> List[AirQualityHourPoint]:
	if aq_report is None:
		return []
	matched = [hp for hp in aq_report.hourly if date_iso and hp.time.startswith(date_iso)]
	if matched:
		return matched
	start = day_idx * 24
	return list(aq_report.hourly[start : start + 24])


def _compute_driving_score(
	day_pt: Optional[DailyForecastPoint],
	h_slice: Sequence[HourlyForecastPoint],
	aq_slice: Sequence[AirQualityHourPoint],
	cur_report: ForecastReport,
	day_idx: int,
) -> ActivityIndexScore:
	score = 100.0
	f_ar: List[str] = []
	f_en: List[str] = []

	vis_vals = [hp.visibility_m for hp in h_slice if hp.visibility_m is not None]
	if day_idx == 0 and cur_report.current.visibility_m is not None:
		vis_vals.append(cur_report.current.visibility_m)
	min_vis = min(vis_vals) if vis_vals else None
	if min_vis is not None:
		if min_vis < 250.0:
			score -= 55.0
			f_ar.append(f"تدني حاد جدًا في الرؤية الأفقية ({min_vis:.0f} م)")
			f_en.append(f"Severe visibility drop ({min_vis:.0f} m)")
		elif min_vis < 600.0:
			score -= 42.0
			f_ar.append(f"رؤية متدنية جدًا ({min_vis:.0f} م)")
			f_en.append(f"Very low visibility ({min_vis:.0f} m)")
		elif min_vis < 1200.0:
			score -= 28.0
			f_ar.append(f"انخفاض ملحوظ في الرؤية ({min_vis / 1000.0:.1f} كم)")
			f_en.append(f"Reduced visibility ({min_vis / 1000.0:.1f} km)")
		elif min_vis < 3500.0:
			score -= 14.0
			f_ar.append(f"رؤية محدودة نسبيًا ({min_vis / 1000.0:.1f} كم)")
			f_en.append(f"Moderate visibility reduction ({min_vis / 1000.0:.1f} km)")

	codes = {hp.weather_code for hp in h_slice if hp.weather_code is not None}
	if day_pt and day_pt.weather_code is not None:
		codes.add(day_pt.weather_code)
	if day_idx == 0 and cur_report.current.weather_code is not None:
		codes.add(cur_report.current.weather_code)

	if codes & _THUNDER_CODES:
		score -= 25.0
		f_ar.append("عواصف رعدية محتملة على الطرق")
		f_en.append("Thunderstorm risk along travel routes")
	if codes & _FREEZING_CODES:
		score -= 32.0
		f_ar.append("خطر أمطار متجمدة وانزلاق الطرق")
		f_en.append("Freezing rain / slippery road hazard")
	elif codes & _SNOW_CODES:
		score -= 26.0
		f_ar.append("تساقط ثلوج وتأثير على تماسك الإطارات")
		f_en.append("Snowfall impacting road traction")
	if codes & _FOG_CODES:
		score -= 20.0
		f_ar.append("فرص تشكل ضباب يؤثر على السفر")
		f_en.append("Fog patches expected")

	gusts = [hp.wind_gusts_kmh for hp in h_slice if hp.wind_gusts_kmh is not None]
	if day_idx == 0 and cur_report.current.wind_gusts_kmh is not None:
		gusts.append(cur_report.current.wind_gusts_kmh)
	max_gust = max(gusts) if gusts else (day_pt.wind_max_kmh if day_pt else None)
	if max_gust is not None:
		if max_gust >= 75.0:
			score -= 32.0
			f_ar.append(f"هبات رياح جانبية عاتية ({max_gust:.0f} كم/س)")
			f_en.append(f"Severe crosswind gusts ({max_gust:.0f} km/h)")
		elif max_gust >= 55.0:
			score -= 20.0
			f_ar.append(f"هبات رياح قوية ({max_gust:.0f} كم/س)")
			f_en.append(f"Strong wind gusts ({max_gust:.0f} km/h)")
		elif max_gust >= 42.0:
			score -= 10.0

	precips = [hp.precipitation_mm for hp in h_slice if hp.precipitation_mm is not None]
	max_1h_p = max(precips) if precips else 0.0
	day_p = float(day_pt.precip_sum_mm) if (day_pt and day_pt.precip_sum_mm is not None) else sum(precips)
	if max_1h_p >= 10.0 or day_p >= 25.0:
		score -= 22.0
		f_ar.append(f"غزارة هطول عالية ({day_p:.1f} مم)")
		f_en.append(f"Heavy rain accumulation ({day_p:.1f} mm)")
	elif max_1h_p >= 3.0 or day_p >= 8.0:
		score -= 11.0
		f_ar.append(f"طرق رطبة بسبب الأمطار ({day_p:.1f} مم)")
		f_en.append(f"Wet roads from rain ({day_p:.1f} mm)")

	max_dust = max((float(p.dust_ugm3 or 0.0) for p in aq_slice), default=0.0)
	if max_dust >= 220.0:
		score -= 24.0
		f_ar.append(f"أتربة مثارة وغبار كثيف ({max_dust:.0f} ميكروغرام/م³)")
		f_en.append(f"Dense blowing dust ({max_dust:.0f} µg/m³)")
	elif max_dust >= 120.0:
		score -= 12.0

	final_s = clamp_score(score)
	tier, r_ar, r_en = classify_index_score(final_s)
	if final_s >= 80:
		adv_ar = "الظروف ممتازة وآمنة للقيادة والسفر البري."
		adv_en = "Conditions are clear and safe for driving and highway travel."
	elif final_s >= 55:
		adv_ar = "القيادة متاحة مع الانتباه لتقلبات الرياح أو الرؤية في بعض الساعات."
		adv_en = "Driving is feasible with caution during brief gusts or reduced visibility."
	else:
		adv_ar = "يُنصح بتأجيل السفر غير الضروري أو توخي أقصى درجات الحذر وترك مسافة أمان مضاعفة."
		adv_en = "Consider postponing non-essential travel or drive with extreme caution and extra following distance."

	if not f_ar:
		f_ar.append("رؤية واضحة وطرق جافة ورياح معتدلة")
		f_en.append("Good visibility, dry roads, and manageable winds")

	return ActivityIndexScore(
		key="driving",
		score=final_s,
		tier_key=tier,
		rating_ar=r_ar,
		rating_en=r_en,
		advice_ar=adv_ar,
		advice_en=adv_en,
		factors_ar=f_ar,
		factors_en=f_en,
	)


def _compute_respiratory_score(
	day_pt: Optional[DailyForecastPoint],
	h_slice: Sequence[HourlyForecastPoint],
	aq_slice: Sequence[AirQualityHourPoint],
	aq_report: Optional[AirQualityReport],
	cur_report: ForecastReport,
	day_idx: int,
) -> ActivityIndexScore:
	score = 100.0
	f_ar: List[str] = []
	f_en: List[str] = []

	pts: List[AirQualityHourPoint] = list(aq_slice)
	if day_idx == 0 and aq_report is not None:
		pts.append(aq_report.current)

	max_dust = max((float(p.dust_ugm3 or 0.0) for p in pts), default=0.0)
	max_pm25 = max((float(p.pm2_5_ugm3 or 0.0) for p in pts), default=0.0)
	max_pm10 = max((float(p.pm10_ugm3 or 0.0) for p in pts), default=0.0)
	max_aqi = max((int(p.us_aqi or 0) for p in pts), default=0)
	max_pollen = 0.0
	for p in pts:
		for pol in (p.grass_pollen, p.olive_pollen, p.birch_pollen):
			if pol is not None and float(pol) > max_pollen:
				max_pollen = float(pol)

	if max_dust >= 250.0:
		score -= 46.0
		f_ar.append(f"عاصفة ترابية / غبار كثيف ({max_dust:.0f} ميكروغرام/م³)")
		f_en.append(f"Severe dust load ({max_dust:.0f} µg/m³)")
	elif max_dust >= 150.0:
		score -= 32.0
		f_ar.append(f"غبار مرتفع ({max_dust:.0f} ميكروغرام/م³)")
		f_en.append(f"Elevated dust ({max_dust:.0f} µg/m³)")
	elif max_dust >= 75.0:
		score -= 18.0
		f_ar.append(f"عوالق ترابية ملحوظة ({max_dust:.0f} ميكروغرام/م³)")
		f_en.append(f"Notable dust particulates ({max_dust:.0f} µg/m³)")
	elif max_dust >= 40.0:
		score -= 7.0

	if max_pm25 >= 55.0:
		score -= 28.0
		f_ar.append(f"جسيمات دقيقة PM2.5 مرتفعة ({max_pm25:.0f} ميكروغرام/م³)")
		f_en.append(f"High PM2.5 concentration ({max_pm25:.0f} µg/m³)")
	elif max_pm25 >= 30.0:
		score -= 16.0
	elif max_pm25 >= 15.0:
		score -= 7.0

	if max_pm10 >= 150.0:
		score -= 18.0
	elif max_pm10 >= 85.0:
		score -= 9.0

	if max_aqi >= 200:
		score -= 28.0
		f_ar.append(f"مؤشر جودة الهواء الأمريكي مرتفع جدًا ({max_aqi})")
		f_en.append(f"Very unhealthy US AQI ({max_aqi})")
	elif max_aqi >= 151:
		score -= 20.0
		f_ar.append(f"جودة هواء غير صحية ({max_aqi} US AQI)")
		f_en.append(f"Unhealthy US AQI ({max_aqi})")
	elif max_aqi >= 101:
		score -= 11.0
		f_ar.append(f"جودة هواء حساسة ({max_aqi} US AQI)")
		f_en.append(f"Sensitive US AQI ({max_aqi})")

	if max_pollen >= 60.0:
		score -= 20.0
		f_ar.append("تركيز عالٍ لحبوب اللقاح")
		f_en.append("High pollen concentration")
	elif max_pollen >= 25.0:
		score -= 10.0
		f_ar.append("نشاط متوسط لحبوب اللقاح")
		f_en.append("Moderate airborne pollen")

	temps = [hp.temperature_c for hp in h_slice if hp.temperature_c is not None]
	tmax = day_pt.temp_max_c if (day_pt and day_pt.temp_max_c is not None) else (max(temps) if temps else None)
	tmin = day_pt.temp_min_c if (day_pt and day_pt.temp_min_c is not None) else (min(temps) if temps else None)
	if tmax is not None and tmin is not None:
		swing = tmax - tmin
		if swing >= 18.0:
			score -= 15.0
			f_ar.append(f"تقلب حراري حاد خلال 24 ساعة ({swing:.1f}°م)")
			f_en.append(f"Sharp diurnal temperature swing ({swing:.1f}°C)")
		elif swing >= 13.0:
			score -= 8.0
	if tmin is not None and tmin <= 0.0:
		score -= 8.0
		f_ar.append("هواء بارد جدًا قد يهيّج الشعب الهوائية")
		f_en.append("Freezing air may irritate airways")

	hums = [hp.humidity_pct for hp in h_slice if hp.humidity_pct is not None]
	if hums and min(hums) < 15.0:
		score -= 5.0

	final_s = clamp_score(score)
	tier, r_ar, r_en = classify_index_score(final_s)
	if final_s >= 80:
		adv_ar = "الهواء نقي ومريح جدًا لمرضى الحساسية والربو."
		adv_en = "Air quality is clean and comfortable for allergy and asthma sufferers."
	elif final_s >= 55:
		adv_ar = "راحة تنفسية متوسطة؛ يُستحسن تجنب المجهود الطويل بالخارج للفئات شديدة الحساسية."
		adv_en = "Moderate respiratory comfort; sensitive individuals should avoid prolonged outdoor exertion."
	else:
		adv_ar = "تنبيه صحي: أبقِ النوافذ مغلقة، واستخدم الكمامة الواقية عند الضرورة مع حمل بخاخ الربو."
		adv_en = "Health advisory: keep windows closed, wear a protective mask outdoors, and carry rescue medication if prescribed."

	if not f_ar:
		f_ar.append("مستويات غبار وجسيمات منخفضة وتوازن حراري مريح" if aq_report else "عدم رصد تقلبات حرارية حادة (مؤشر الهواء التفصيلي غير مجلوب بعد)")
		f_en.append("Low dust & particulates with steady temperatures" if aq_report else "Mild thermal range (fetch Air Quality A for dust/AQI details)")

	return ActivityIndexScore(
		key="respiratory",
		score=final_s,
		tier_key=tier,
		rating_ar=r_ar,
		rating_en=r_en,
		advice_ar=adv_ar,
		advice_en=adv_en,
		factors_ar=f_ar,
		factors_en=f_en,
	)


def _compute_outdoor_score(
	day_pt: Optional[DailyForecastPoint],
	h_slice: Sequence[HourlyForecastPoint],
	cur_report: ForecastReport,
	day_idx: int,
) -> ActivityIndexScore:
	score = 100.0
	f_ar: List[str] = []
	f_en: List[str] = []

	day_app = [
		hp.apparent_temperature_c
		for hp in h_slice
		if hp.apparent_temperature_c is not None and hp.is_day is not False
	]
	if day_idx == 0 and cur_report.current.apparent_temperature_c is not None:
		day_app.append(cur_report.current.apparent_temperature_c)

	peak_feel = max(day_app) if day_app else (day_pt.temp_max_c if day_pt else None)
	min_feel = min(day_app) if day_app else (day_pt.temp_min_c if day_pt else None)

	if peak_feel is not None:
		if peak_feel >= 42.0:
			score -= 52.0
			f_ar.append(f"إجهاد حراري خطير ({peak_feel:.1f}°م محسوسة)")
			f_en.append(f"Dangerous heat stress ({peak_feel:.1f}°C feels-like)")
		elif peak_feel >= 36.0:
			score -= 34.0
			f_ar.append(f"أجواء شديدة الحرارة ({peak_feel:.1f}°م محسوسة)")
			f_en.append(f"Very hot outdoor conditions ({peak_feel:.1f}°C feels-like)")
		elif peak_feel >= 31.0:
			score -= 17.0
			f_ar.append(f"حر نسبي خلال الظهيرة ({peak_feel:.1f}°م محسوسة)")
			f_en.append(f"Warm midday heat ({peak_feel:.1f}°C feels-like)")
		elif peak_feel <= 0.0:
			score -= 42.0
			f_ar.append(f"برودة قارسـة دون الصفر ({peak_feel:.1f}°م محسوسة)")
			f_en.append(f"Freezing outdoor wind-chill ({peak_feel:.1f}°C)")
		elif peak_feel <= 6.0:
			score -= 24.0
			f_ar.append(f"أجواء باردة جدًا ({peak_feel:.1f}°م)")
			f_en.append(f"Cold outdoor conditions ({peak_feel:.1f}°C)")
		elif peak_feel <= 11.0:
			score -= 11.0
	elif min_feel is not None and min_feel <= 2.0:
		score -= 22.0

	uv_vals = [hp.uv_index for hp in h_slice if hp.uv_index is not None]
	max_uv = day_pt.uv_index_max if (day_pt and day_pt.uv_index_max is not None) else (max(uv_vals) if uv_vals else cur_report.current.uv_index)
	if max_uv is not None:
		if max_uv >= 10.0:
			score -= 20.0
			f_ar.append(f"أشعة فوق بنفسجية شديدة جدًا (UV {max_uv:.0f})")
			f_en.append(f"Extreme UV radiation (UV {max_uv:.0f})")
		elif max_uv >= 8.0:
			score -= 12.0
			f_ar.append(f"أشعة فوق بنفسجية مرتفعة (UV {max_uv:.0f})")
			f_en.append(f"Very high UV index (UV {max_uv:.0f})")
		elif max_uv >= 6.0:
			score -= 5.0

	day_p = float(day_pt.precip_sum_mm) if (day_pt and day_pt.precip_sum_mm is not None) else sum((hp.precipitation_mm or 0.0) for hp in h_slice)
	p_prob = day_pt.precip_prob_max_pct if (day_pt and day_pt.precip_prob_max_pct is not None) else max((hp.precip_prob_pct or 0.0 for hp in h_slice), default=0.0)
	if day_p >= 15.0:
		score -= 36.0
		f_ar.append(f"أمطار غزيرة تعيق النشاط الخارجي ({day_p:.1f} مم)")
		f_en.append(f"Heavy rain disrupting outdoor plans ({day_p:.1f} mm)")
	elif day_p >= 3.0:
		score -= 20.0
		f_ar.append(f"أمطار متوقعة ({day_p:.1f} مم)")
		f_en.append(f"Expected rain ({day_p:.1f} mm)")
	elif day_p >= 0.8 or p_prob >= 65.0:
		score -= 10.0

	codes = {hp.weather_code for hp in h_slice if hp.weather_code is not None}
	if day_pt and day_pt.weather_code is not None:
		codes.add(day_pt.weather_code)
	if codes & _THUNDER_CODES:
		score -= 34.0
		f_ar.append("خطر صواعق وعواصف رعدية")
		f_en.append("Thunderstorm lightning hazard outdoors")

	winds = [hp.wind_speed_kmh for hp in h_slice if hp.wind_speed_kmh is not None]
	max_wind = day_pt.wind_max_kmh if (day_pt and day_pt.wind_max_kmh is not None) else (max(winds) if winds else cur_report.current.wind_speed_kmh)
	if max_wind is not None:
		if max_wind >= 48.0:
			score -= 26.0
			f_ar.append(f"رياح قوية ({max_wind:.0f} كم/س)")
			f_en.append(f"Strong winds ({max_wind:.0f} km/h)")
		elif max_wind >= 33.0:
			score -= 14.0

	final_s = clamp_score(score)
	tier, r_ar, r_en = classify_index_score(final_s)
	if final_s >= 80:
		adv_ar = "طقس مثالي للمشي والرياضة والأنشطة الخارجية."
		adv_en = "Ideal weather for walking, sports, and outdoor recreation."
	elif final_s >= 55:
		adv_ar = "مناسب للأنشطة الخارجية مع اختيار ساعات الصباح الباكر أو المساء وتجنب ذروة الشمس."
		adv_en = "Suitable for outdoor activity; prefer morning or evening hours to avoid midday peak conditions."
	else:
		adv_ar = "يُفضّل ممارسة الرياضة داخل الصالات المغلقة وتجنب البقاء الطويل في العراء."
		adv_en = "Indoor exercise is recommended; avoid prolonged outdoor exposure."

	if not f_ar:
		f_ar.append("حرارة معتدلة وأشعة شمس آمنة وجفاف نسبي")
		f_en.append("Comfortable apparent temperature, mild UV, and dry conditions")

	return ActivityIndexScore(
		key="outdoor",
		score=final_s,
		tier_key=tier,
		rating_ar=r_ar,
		rating_en=r_en,
		advice_ar=adv_ar,
		advice_en=adv_en,
		factors_ar=f_ar,
		factors_en=f_en,
	)


def compute_activity_indexes(
	forecast_report: ForecastReport,
	air_quality_report: Optional[AirQualityReport] = None,
) -> ActivityIndexesReport:
	"""Computes Driving, Respiratory, and Outdoor activity scores (0–100) for Today and Tomorrow."""
	days_out: List[DailyActivitySummary] = []
	daily_list = forecast_report.daily[:2]
	if not daily_list:
		date0 = (forecast_report.current.time or "")[:10] or "Today"
		daily_list = [DailyForecastPoint(date=date0)]

	labels_ar = ("اليوم", "غدًا")
	labels_en = ("Today", "Tomorrow")

	for idx, dp in enumerate(daily_list):
		h_slice = _hourly_slice_for_day(forecast_report.hourly, dp.date, idx)
		aq_slice = _aq_slice_for_day(air_quality_report, dp.date, idx)
		driving = _compute_driving_score(dp, h_slice, aq_slice, forecast_report, idx)
		respiratory = _compute_respiratory_score(dp, h_slice, aq_slice, air_quality_report, forecast_report, idx)
		outdoor = _compute_outdoor_score(dp, h_slice, forecast_report, idx)
		days_out.append(
			DailyActivitySummary(
				date=dp.date,
				day_label_ar=labels_ar[idx] if idx < len(labels_ar) else dp.date,
				day_label_en=labels_en[idx] if idx < len(labels_en) else dp.date,
				indexes={
					"driving": driving,
					"respiratory": respiratory,
					"outdoor": outdoor,
				},
			)
		)

	return ActivityIndexesReport(
		location_name=forecast_report.location_name,
		has_air_quality_data=air_quality_report is not None,
		days=days_out,
	)


def format_activity_indexes_brief_summary(
	report: ActivityIndexesReport,
	enabled_keys: Sequence[str] = ACTIVITY_INDEX_KEYS,
	lang_preference: str = "auto",
) -> str:
	"""One crisp sentence summarizing Today's enabled activity indexes (used in Morning Briefing & Detailed Reports)."""
	_tr, lang = get_translator(lang_preference)
	if not report.days:
		return ""
	today = report.days[0]
	keys = [k for k in ACTIVITY_INDEX_KEYS if k in enabled_keys and k in today.indexes]
	if not keys:
		return ""
	if lang == "ar":
		parts = [
			f"{index_display_name(k, 'ar')}: {today.indexes[k].score} من 100 ({today.indexes[k].rating_ar})"
			for k in keys
		]
		return "مؤشرات الأنشطة اليوم: " + "، ".join(parts) + "."
	parts_en = [
		f"{index_display_name(k, 'en')}: {today.indexes[k].score}/100 ({today.indexes[k].rating_en})"
		for k in keys
	]
	return "Today's activity indexes: " + "; ".join(parts_en) + "."


def format_activity_indexes_section_html(
	report: ActivityIndexesReport,
	enabled_keys: Sequence[str] = ACTIVITY_INDEX_KEYS,
	lang_preference: str = "auto",
) -> str:
	"""Semantic HTML section for embedding selected activity indexes inside the Detailed Forecast Report."""
	_tr, lang = get_translator(lang_preference)
	if not report.days:
		return ""
	today = report.days[0]
	keys = [k for k in ACTIVITY_INDEX_KEYS if k in enabled_keys and k in today.indexes]
	if not keys:
		return ""
	e = html.escape
	heading = "مؤشرات الأنشطة اليومية" if lang == "ar" else "Daily Activity Indexes"
	rows: List[str] = []
	for k in keys:
		sc = today.indexes[k]
		rating = sc.rating_ar if lang == "ar" else sc.rating_en
		advice = sc.advice_ar if lang == "ar" else sc.advice_en
		rows.append(
			f"<tr><th scope=\"row\">{e(index_display_name(k, lang))}</th>"
			f"<td>{sc.score}/100</td><td>{e(rating)}</td><td>{e(advice)}</td></tr>"
		)
	return (
		f"<h2>{e(heading)} ({e(today.date)})</h2>"
		f"<table border=\"1\"><caption>{e(heading)}</caption>"
		f"<thead><tr>"
		f"<th scope=\"col\">{'المؤشر' if lang == 'ar' else 'Index'}</th>"
		f"<th scope=\"col\">{'الدرجة' if lang == 'ar' else 'Score'}</th>"
		f"<th scope=\"col\">{'التقييم' if lang == 'ar' else 'Rating'}</th>"
		f"<th scope=\"col\">{'التوصية' if lang == 'ar' else 'Recommendation'}</th>"
		f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
	)


def format_activity_indexes_text(
	report: ActivityIndexesReport,
	units: Optional[UnitPreferences] = None,
	lang_preference: str = "auto",
) -> str:
	_tr, lang = get_translator(lang_preference)
	title = (
		f"مؤشرات الأنشطة اليومية: {report.location_name}"
		if lang == "ar"
		else f"Daily Activity Indexes: {report.location_name}"
	)
	lines: List[str] = [f"=== {title} ===", ""]
	for day in report.days:
		day_lbl = f"{day.day_label_ar} ({day.date})" if lang == "ar" else f"{day.day_label_en} ({day.date})"
		lines.append(f"--- {day_lbl} ---")
		for k in ACTIVITY_INDEX_KEYS:
			sc = day.indexes.get(k)
			if sc is None:
				continue
			name = index_display_name(k, lang)
			rating = sc.rating_ar if lang == "ar" else sc.rating_en
			advice = sc.advice_ar if lang == "ar" else sc.advice_en
			lines.append(f"* {name}: {sc.score}/100 ({rating}) — {advice}")
		lines.append("")
	return "\n".join(lines).strip()


def format_activity_indexes_html(
	report: ActivityIndexesReport,
	units: Optional[UnitPreferences] = None,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	plain = format_activity_indexes_text(report, units, lang_preference)
	title = (
		f"مؤشرات الأنشطة اليومية: {report.location_name}"
		if lang == "ar"
		else f"Daily Activity Indexes: {report.location_name}"
	)

	day_blocks: List[str] = []
	for day in report.days:
		d_head = f"{day.day_label_ar} ({day.date})" if lang == "ar" else f"{day.day_label_en} ({day.date})"
		rows: List[str] = []
		for k in ACTIVITY_INDEX_KEYS:
			sc = day.indexes.get(k)
			if sc is None:
				continue
			rating = sc.rating_ar if lang == "ar" else sc.rating_en
			advice = sc.advice_ar if lang == "ar" else sc.advice_en
			factors = "؛ ".join(sc.factors_ar) if lang == "ar" else "; ".join(sc.factors_en)
			rows.append(
				"<tr>"
				f"<th scope=\"row\">{e(index_display_name(k, lang))}</th>"
				f"<td>{sc.score} / 100</td>"
				f"<td>{e(rating)}</td>"
				f"<td>{e(factors)}</td>"
				f"<td>{e(advice)}</td>"
				"</tr>"
			)
		day_blocks.append(
			f"<h2>{e(d_head)}</h2>"
			f"<table border=\"1\"><caption>{e(d_head)}</caption><thead><tr>"
			f"<th scope=\"col\">{'المؤشر' if lang == 'ar' else 'Activity Index'}</th>"
			f"<th scope=\"col\">{'التقييم الرقمي' if lang == 'ar' else 'Score'}</th>"
			f"<th scope=\"col\">{'التصنيف' if lang == 'ar' else 'Rating'}</th>"
			f"<th scope=\"col\">{'أبرز العوامل' if lang == 'ar' else 'Key Factors'}</th>"
			f"<th scope=\"col\">{'التوصية العملية' if lang == 'ar' else 'Practical Advice'}</th>"
			f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
		)

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{_build_copy_script_and_button(plain, tr)}"
		f"{''.join(day_blocks)}"
		"</body></html>"
	)
