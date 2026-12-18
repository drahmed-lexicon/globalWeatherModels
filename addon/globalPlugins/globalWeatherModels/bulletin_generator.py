# -*- coding: utf-8 -*-
"""Broadcast Weather Bulletin generator with synoptic surface, spatial pressure, and upper-air analysis."""

from __future__ import annotations

from dataclasses import dataclass, field
import html
import math
from typing import Callable, List, Optional, Sequence

from .astronomy import (
	HIJRI_SIGHTING_NOTE_AR,
	HIJRI_SIGHTING_NOTE_EN,
	format_hijri_for_report,
)
from .weather_data import (
	HourlyForecastPoint,
	SpatialPressureGrid,
	SynopticDataset,
	UnitPreferences,
	_build_copy_script_and_button,
	_short_time,
	degrees_to_compass,
	describe_wmo_code,
	format_pct,
	format_precip,
	format_pressure,
	format_temp,
	format_uv,
	format_visibility,
	format_wind_speed,
	get_model_label,
	get_translator,
)

# 8-point cardinal/intercardinal directions in English & eloquent broadcast Arabic
_CARDINAL_8_EN = (
	"the north",
	"the northeast",
	"the east",
	"the southeast",
	"the south",
	"the southwest",
	"the west",
	"the northwest",
)

_CARDINAL_8_AR = (
	"الشمال",
	"الشمال الشرقي",
	"الشرق",
	"الجنوب الشرقي",
	"الجنوب",
	"الجنوب الغربي",
	"الغرب",
	"الشمال الغربي",
)


def bearing_to_cardinal_8(bearing_deg: Optional[float], lang: str = "ar") -> str:
	"""Converts a 0-360 bearing into an 8-point broadcast cardinal direction."""
	if bearing_deg is None:
		return "المناطق المجاورة" if lang == "ar" else "nearby regions"
	idx = int(((float(bearing_deg) % 360.0) + 22.5) // 45.0) % 8
	return _CARDINAL_8_AR[idx] if lang == "ar" else _CARDINAL_8_EN[idx]


@dataclass
class SynopticAnalysis:
	"""Computed meteorological diagnostics driving the broadcast weather bulletin."""

	pressure_now_hpa: Optional[float] = None
	pressure_tendency_12h_hpa: Optional[float] = None
	pressure_tendency_24h_hpa: Optional[float] = None
	pressure_gradient_hpa_100km: Optional[float] = None
	low_center_bearing_deg: Optional[float] = None
	high_center_bearing_deg: Optional[float] = None
	system_type: str = "transitional"  # "low" | "high" | "transitional"
	upper_500_height_m: Optional[float] = None
	upper_500_change_24h_m: Optional[float] = None
	upper_500_regime: str = "unavailable"  # "trough" | "ridge" | "zonal" | "unavailable"
	temp_850_c: Optional[float] = None
	temp_850_change_24h_c: Optional[float] = None
	air_mass_category: str = "surface_inferred"  # "very_cold" | "cold" | "mild" | "warm" | "hot" | "surface_inferred"
	cape_max_24h_jkg: Optional[float] = None
	dew_point_spread_c: Optional[float] = None
	day_max_temp_c: Optional[float] = None
	night_min_temp_c: Optional[float] = None
	surface_temp_change_24h_c: Optional[float] = None
	max_wind_24h_kmh: Optional[float] = None
	max_gusts_24h_kmh: Optional[float] = None
	dominant_wind_dir_deg: Optional[float] = None
	max_cloud_24h_pct: Optional[float] = None
	max_precip_prob_24h_pct: Optional[float] = None
	total_precip_24h_mm: float = 0.0
	min_visibility_24h_m: Optional[float] = None
	max_uv_24h: Optional[float] = None
	has_thunder_24h: bool = False
	has_fog_24h: bool = False
	advisories_ar: List[str] = field(default_factory=list)
	advisories_en: List[str] = field(default_factory=list)


def _first_valid(points: Sequence[HourlyForecastPoint], attr: str) -> Optional[float]:
	for p in points:
		val = getattr(p, attr, None)
		if val is not None:
			return float(val)
	return None


def _compute_spatial_gradient(
	grid: Optional[SpatialPressureGrid],
	latitude: float,
) -> tuple[Optional[float], Optional[float], Optional[float]]:
	"""Returns (gradient_hpa_per_100km, low_center_bearing_deg, high_center_bearing_deg)."""
	if grid is None:
		return None, None, None
	if any(v is None for v in (grid.north_hpa, grid.south_hpa, grid.east_hpa, grid.west_hpa)):
		return None, None, None

	delta_deg = max(0.5, float(grid.step_degrees))
	dy_km = 2.0 * delta_deg * 111.32
	cos_lat = max(0.20, math.cos(math.radians(float(latitude))))
	dx_km = 2.0 * delta_deg * 111.32 * cos_lat

	gy = (float(grid.north_hpa) - float(grid.south_hpa)) / (dy_km / 100.0)  # type: ignore
	gx = (float(grid.east_hpa) - float(grid.west_hpa)) / (dx_km / 100.0)  # type: ignore
	grad_mag = math.hypot(gx, gy)

	if grad_mag < 0.03:
		return round(grad_mag, 2), None, None

	high_bearing = (math.degrees(math.atan2(gx, gy)) + 360.0) % 360.0
	low_bearing = (math.degrees(math.atan2(-gx, -gy)) + 360.0) % 360.0
	return round(grad_mag, 2), round(low_bearing, 1), round(high_bearing, 1)


def analyze_synoptic_situation(dataset: SynopticDataset) -> SynopticAnalysis:
	"""Performs meteorological synoptic diagnosis from surface, upper-air, and spatial pressure fields."""
	rep = dataset.report
	cur = rep.current
	hourly = rep.hourly
	idx = max(0, min(dataset.current_hour_index, max(0, len(hourly) - 1)))

	next_24 = hourly[idx : idx + 25] if hourly else []
	cur_hp = hourly[idx] if idx < len(hourly) else None

	p_now = cur.pressure_msl_hpa if cur.pressure_msl_hpa is not None else (cur_hp.pressure_msl_hpa if cur_hp else None)
	p_past_12 = hourly[idx - 12].pressure_msl_hpa if (hourly and idx >= 12) else (hourly[0].pressure_msl_hpa if idx > 0 and hourly else None)
	p_fut_24 = hourly[idx + 24].pressure_msl_hpa if (hourly and idx + 24 < len(hourly)) else None

	tend_12h = (p_now - p_past_12) if (p_now is not None and p_past_12 is not None) else None
	tend_24h = (p_fut_24 - p_now) if (p_now is not None and p_fut_24 is not None) else None

	grad_mag, low_bearing, high_bearing = _compute_spatial_gradient(
		dataset.spatial_pressure,
		rep.latitude,
	)

	# Classify dominant surface pressure system
	system_type = "transitional"
	if p_now is not None:
		if p_now <= 1009.5 or (tend_12h is not None and tend_12h <= -2.2) or (tend_24h is not None and tend_24h <= -3.0 and p_now < 1015.0):
			system_type = "low"
		elif p_now >= 1017.0 or (tend_12h is not None and tend_12h >= 2.2 and p_now >= 1013.0):
			system_type = "high"

	# Upper-air 500 hPa diagnosis
	z500_now = cur_hp.geopotential_height_500hpa if cur_hp else _first_valid(next_24, "geopotential_height_500hpa")
	z500_fut = hourly[idx + 24].geopotential_height_500hpa if (hourly and idx + 24 < len(hourly)) else None
	z500_change = (z500_fut - z500_now) if (z500_now is not None and z500_fut is not None) else None

	if z500_now is None:
		upper_500_regime = "unavailable"
	elif z500_now < 5620.0 or (z500_change is not None and z500_change <= -35.0):
		upper_500_regime = "trough"
	elif z500_now >= 5820.0 or (z500_change is not None and z500_change >= 35.0):
		upper_500_regime = "ridge"
	else:
		upper_500_regime = "zonal"

	# 850 hPa air mass diagnosis
	t850_now = cur_hp.temperature_850hpa if cur_hp else _first_valid(next_24, "temperature_850hpa")
	t850_fut = hourly[idx + 24].temperature_850hpa if (hourly and idx + 24 < len(hourly)) else None
	t850_change = (t850_fut - t850_now) if (t850_now is not None and t850_fut is not None) else None

	if t850_now is None:
		air_mass = "surface_inferred"
	elif t850_now < 0.0:
		air_mass = "very_cold"
	elif t850_now < 8.0:
		air_mass = "cold"
	elif t850_now < 16.0:
		air_mass = "mild"
	elif t850_now < 23.0:
		air_mass = "warm"
	else:
		air_mass = "hot"

	# CAPE & Dew-point spread
	cape_vals = [p.cape_jkg for p in next_24 if p.cape_jkg is not None]
	cape_max = max(cape_vals) if cape_vals else None

	dew_spread = (
		(cur.temperature_c - cur.dew_point_c)
		if (cur.temperature_c is not None and cur.dew_point_c is not None)
		else None
	)

	# Next 24h statistics
	day_temps = [p.temperature_c for p in next_24 if p.temperature_c is not None and p.is_day is not False]
	night_temps = [p.temperature_c for p in next_24 if p.temperature_c is not None and p.is_day is False]
	all_temps = [p.temperature_c for p in next_24 if p.temperature_c is not None]

	day_max = max(day_temps) if day_temps else (max(all_temps) if all_temps else cur.temperature_c)
	night_min = min(night_temps) if night_temps else (min(all_temps) if all_temps else cur.temperature_c)

	surf_t_fut = hourly[idx + 24].temperature_c if (hourly and idx + 24 < len(hourly)) else None
	surf_t_change = (
		(surf_t_fut - cur.temperature_c)
		if (surf_t_fut is not None and cur.temperature_c is not None)
		else None
	)

	winds = [p.wind_speed_kmh for p in next_24 if p.wind_speed_kmh is not None]
	gusts = [p.wind_gusts_kmh for p in next_24 if p.wind_gusts_kmh is not None]
	clouds = [p.cloud_cover_pct for p in next_24 if p.cloud_cover_pct is not None]
	p_probs = [p.precip_prob_pct for p in next_24 if p.precip_prob_pct is not None]
	precips = [p.precipitation_mm for p in next_24[:24] if p.precipitation_mm is not None]
	vis_vals = [p.visibility_m for p in next_24 if p.visibility_m is not None]
	uv_vals = [p.uv_index for p in next_24 if p.uv_index is not None]
	codes_24 = {p.weather_code for p in next_24 if p.weather_code is not None}
	if cur.weather_code is not None:
		codes_24.add(cur.weather_code)

	max_wind = max(winds) if winds else cur.wind_speed_kmh
	max_gusts = max(gusts) if gusts else cur.wind_gusts_kmh
	dom_dir = cur.wind_direction_deg
	if next_24 and max_wind is not None:
		for p in next_24:
			if p.wind_speed_kmh == max_wind and p.wind_direction_deg is not None:
				dom_dir = p.wind_direction_deg
				break

	max_cloud = max(clouds) if clouds else cur.cloud_cover_pct
	max_pprob = max(p_probs) if p_probs else None
	total_precip = sum(precips) if precips else (cur.precipitation_mm or 0.0)
	min_vis = min(vis_vals) if vis_vals else cur.visibility_m
	max_uv = max(uv_vals) if uv_vals else cur.uv_index
	has_thunder = bool(codes_24.intersection({95, 96, 99})) or (cape_max is not None and cape_max >= 900.0 and total_precip >= 1.5)
	has_fog = bool(codes_24.intersection({45, 48})) or (min_vis is not None and min_vis < 1500.0)

	# Build tailored advisories
	adv_ar: List[str] = []
	adv_en: List[str] = []

	if has_thunder or total_precip >= 10.0:
		adv_ar.append(
			"يُنصح بالانتباه من غزارة الهطولات المطرية أو النشاط الرعدي وتجنب مجاري السيول والأودية والمناطق المنخفضة."
		)
		adv_en.append(
			"Exercise caution during heavy showers or thunderstorm activity and avoid low-lying flood-prone areas."
		)
	elif total_precip >= 1.5 or (max_pprob is not None and max_pprob >= 60.0):
		adv_ar.append(
			"يُستحسن اصطحاب مظلة وتوخي الحذر من انزلاق الطرقات أثناء زخات المطر المتوقعة."
		)
		adv_en.append(
			"Carry rain protection and drive carefully on potentially slick roads during expected showers."
		)

	if has_fog or (dew_spread is not None and dew_spread <= 2.0 and (cur.wind_speed_kmh or 0.0) < 15.0):
		adv_ar.append(
			"تنبيه من تدني مدى الرؤية الأفقية بسبب الضباب أو الشبورة المائية خاصةً خلال ساعات الليل المتأخرة والصباح الباكر."
		)
		adv_en.append(
			"Watch for reduced horizontal visibility due to fog or mist, especially during late night and early morning hours."
		)

	if (max_wind is not None and max_wind >= 38.0) or (max_gusts is not None and max_gusts >= 52.0):
		adv_ar.append(
			"تحذير من نشاط الرياح وهباتها القوية؛ يُنصح بتثبيت المقتنيات الخارجية والانتباه أثناء القيادة في الطرق المكشوفة."
		)
		adv_en.append(
			"Strong winds and gusts expected; secure loose outdoor items and use caution on exposed highways."
		)

	if day_max is not None and day_max >= 38.0:
		adv_ar.append(
			"أجواء شديدة الحرارة نهارًا؛ يُنصح بالإكثار من شرب المياه وتجنب التعرض المباشر لأشعة الشمس وقت الذروة."
		)
		adv_en.append(
			"High daytime heat expected; stay hydrated and limit direct midday sun exposure."
		)
	elif night_min is not None and night_min <= 5.0:
		adv_ar.append(
			"أجواء باردة بوضوح خلال الليل والصباح الباكر؛ يُنصح بارتداء ملابس شتوية دافئة."
		)
		adv_en.append(
			"Cold night and early-morning temperatures expected; dress warmly in layers."
		)

	if max_uv is not None and max_uv >= 7.0:
		adv_ar.append(
			"مؤشر الأشعة فوق البنفسجية مرتفع خلال ساعات الظهيرة؛ يُستحسن استخدام وسائل الوقاية من الشمس."
		)
		adv_en.append(
			"High midday UV index expected; sun protection is recommended outdoors."
		)

	if not adv_ar:
		adv_ar.append(
			"الأجواء مستقرة وملائمة بوجه عام لمختلف الأنشطة اليومية والتنقل الخارجي دون مخاطر جوية مؤثرة."
		)
		adv_en.append(
			"Overall weather conditions remain calm and favorable for outdoor activities and travel."
		)

	return SynopticAnalysis(
		pressure_now_hpa=p_now,
		pressure_tendency_12h_hpa=tend_12h,
		pressure_tendency_24h_hpa=tend_24h,
		pressure_gradient_hpa_100km=grad_mag,
		low_center_bearing_deg=low_bearing,
		high_center_bearing_deg=high_bearing,
		system_type=system_type,
		upper_500_height_m=z500_now,
		upper_500_change_24h_m=z500_change,
		upper_500_regime=upper_500_regime,
		temp_850_c=t850_now,
		temp_850_change_24h_c=t850_change,
		air_mass_category=air_mass,
		cape_max_24h_jkg=cape_max,
		dew_point_spread_c=dew_spread,
		day_max_temp_c=day_max,
		night_min_temp_c=night_min,
		surface_temp_change_24h_c=surf_t_change,
		max_wind_24h_kmh=max_wind,
		max_gusts_24h_kmh=max_gusts,
		dominant_wind_dir_deg=dom_dir,
		max_cloud_24h_pct=max_cloud,
		max_precip_prob_24h_pct=max_pprob,
		total_precip_24h_mm=total_precip,
		min_visibility_24h_m=min_vis,
		max_uv_24h=max_uv,
		has_thunder_24h=has_thunder,
		has_fog_24h=has_fog,
		advisories_ar=adv_ar,
		advisories_en=adv_en,
	)


def _format_pressure_delta(delta_hpa: float, units: UnitPreferences, tr: Callable[[str], str]) -> str:
	if units.pressure == "mmhg":
		return f"{abs(delta_hpa) * 0.75006156:.1f} {tr('mmHg')}"
	return f"{abs(delta_hpa):.1f} {tr('hPa')}"


def _build_sections_ar(
	dataset: SynopticDataset,
	diag: SynopticAnalysis,
	units: UnitPreferences,
	tr: Callable[[str], str],
) -> List[tuple[str, List[str]]]:
	rep = dataset.report
	cur = rep.current
	model_label = get_model_label(rep.model_id, tr)
	cond = describe_wmo_code(cur.weather_code, tr)
	obs_time = _short_time(cur.time or rep.fetched_at)

	# 1. Intro & General Summary (with Hijri date & sighting note)
	hijri_ar = format_hijri_for_report(rep, lang="ar", include_note=False)
	stability_word = (
		"غير مستقرة نسبيًا"
		if (diag.system_type == "low" or diag.total_precip_24h_mm >= 1.5 or diag.has_thunder_24h)
		else "مستقرة إجمالًا"
	)
	intro_p1 = (
		f"نحييكم في هذه النشرة الجوية المفصلة لمنطقة {rep.location_name} ليوم {hijri_ar}، استنادًا إلى أحدث مخرجات {model_label} "
		f"المسجلة عند الساعة {obs_time} بالتوقيت المحلي ({rep.timezone}). "
		f"تسود حاليًا أجواء {cond} ضمن منظومة جوية {stability_word}، حيث تسجّل درجة الحرارة السطحية "
		f"{format_temp(cur.temperature_c, units, tr)} (والمحسوسة {format_temp(cur.apparent_temperature_c, units, tr)}) "
		f"مع رطوبة نسبية تبلغ {format_pct(cur.humidity_pct, tr)}. ({HIJRI_SIGHTING_NOTE_AR})"
	)

	# 2. Synoptic Analysis & Scientific Causes
	synoptic_paras: List[str] = []
	p_str = format_pressure(diag.pressure_now_hpa, units, tr)
	low_dir = bearing_to_cardinal_8(diag.low_center_bearing_deg, "ar")
	high_dir = bearing_to_cardinal_8(diag.high_center_bearing_deg, "ar")

	tend_clause = ""
	if diag.pressure_tendency_12h_hpa is not None:
		d12 = diag.pressure_tendency_12h_hpa
		d12_str = _format_pressure_delta(d12, units, tr)
		if d12 <= -2.5:
			tend_clause = f"، مترافقًا مع هبوط سريع في الضغط الجوي بمقدار {d12_str} خلال الاثنتي عشرة ساعة الماضية مما يعكس تعمق الفعالية الجوية"
		elif d12 <= -1.0:
			tend_clause = f"، مع ميل تدريجي للانخفاض في قيم الضغط بمقدار {d12_str} خلال آخر 12 ساعة"
		elif d12 >= 2.5:
			tend_clause = f"، بالتزامن مع ارتفاع ملموس في الضغط الجوي بمقدار {d12_str} خلال آخر 12 ساعة إشارةً إلى تنامي الاستقرار الجوي"
		elif d12 >= 1.0:
			tend_clause = f"، مع ميل تدريجي لارتفاع الضغط بمقدار {d12_str} خلال الاثنتي عشرة ساعة الماضية"
		else:
			tend_clause = "، مع ثبات نسبي في مسار الضغط الجوي السطحي خلال الساعات الماضية"

	if diag.system_type == "low":
		loc_clause = f"يتمركز إلى جهة {low_dir}" if diag.low_center_bearing_deg is not None else "يؤثر على المنطقة"
		p_sys = (
			f"تُظهر خرائط الضغط السطحي تأثر المنطقة بامتداد منخفض جوي سطحي {loc_clause}، "
			f"حيث يسجّل الضغط الجوي عند مستوى سطح البحر {p_str}{tend_clause}."
		)
	elif diag.system_type == "high":
		loc_clause = f"يمتد مركزه نحو {high_dir}" if diag.high_center_bearing_deg is not None else "يبسط سيطرته على المنطقة"
		p_sys = (
			f"تُشير التحليلات السطحية إلى سيطرة امتداد مرتفع جوي {loc_clause}، "
			f"بضغط سطحي يبلغ {p_str}{tend_clause}، مما يحدّ من الحركات الهوائية الصاعدة ويعزز استقرار الأجواء."
		)
	else:
		if diag.high_center_bearing_deg is not None and diag.low_center_bearing_deg is not None:
			p_sys = (
				f"تقع المنطقة ضمن نطاق ضغطي انتقالي معتدل بقيمة {p_str}{tend_clause}، "
				f"بين قيم ضغط أعلى نحو {high_dir} وقيم ضغط أدنى باتجاه {low_dir}."
			)
		else:
			p_sys = f"يسجّل الضغط الجوي السطحي حاليًا {p_str}{tend_clause} ضمن حقل ضغطي معتدل."

	# Upper-air 500hPa + 850hPa paragraph (with graceful fallback when model omits upper levels)
	if diag.upper_500_regime != "unavailable" or diag.air_mass_category != "surface_inferred":
		upper_parts: List[str] = []
		if diag.upper_500_regime == "trough" and diag.upper_500_height_m is not None:
			upper_parts.append(
				f"وفي طبقات الجو العليا، يتزامن الوضع السطحي مع امتداد أخدود علوي بارد في طبقة 500 هكتوباسكال "
				f"(بارتفاع جيوبوتنشالي يقارب {diag.upper_500_height_m:.0f} مترًا)، وهو ما يعزز التبريد العلوي وديناميكية الهواء الصاعد"
			)
		elif diag.upper_500_regime == "ridge" and diag.upper_500_height_m is not None:
			upper_parts.append(
				f"وفي طبقات الجو العليا، يدعم هذا الاستقرار امتداد مرتفع جوي علوي (Ridge) في طبقة 500 هكتوباسكال "
				f"(بارتفاع جيوبوتنشالي يبلغ {diag.upper_500_height_m:.0f} مترًا) يعمل على تهدئة التيارات الرأسية"
			)
		elif diag.upper_500_regime == "zonal" and diag.upper_500_height_m is not None:
			upper_parts.append(
				f"أما في مستوى 500 هكتوباسكال فيسود تدفق علوي شبه مستقر بارتفاع جيوبوتنشالي يبلغ {diag.upper_500_height_m:.0f} مترًا"
			)

		mass_labels_ar = {
			"very_cold": "شديدة البرودة قطبية المنشأ",
			"cold": "باردة نسبيًا",
			"mild": "معتدلة الخصائص الحرارية",
			"warm": "دافئة",
			"hot": "حارة مدارية أو قارية",
		}
		if diag.air_mass_category in mass_labels_ar and diag.temp_850_c is not None:
			t850_str = format_temp(diag.temp_850_c, units, tr)
			adv_trend = ""
			if diag.temp_850_change_24h_c is not None:
				if diag.temp_850_change_24h_c >= 2.0:
					adv_trend = " مع تدفق هوائي أكثر دفئًا خلال الـ 24 ساعة القادمة"
				elif diag.temp_850_change_24h_c <= -2.0:
					adv_trend = " مع اندفاع تدريجي لهواء أكثر برودة خلال الـ 24 ساعة القادمة"
			upper_parts.append(
				f"كما توضح قراءات طبقة 850 هكتوباسكال ({t850_str}) تأثر المنطقة بكتلة هوائية {mass_labels_ar[diag.air_mass_category]}{adv_trend}"
			)
		synoptic_paras.append(p_sys + (" " + "، ".join(upper_parts) + "." if upper_parts else ""))
	else:
		# Graceful surface-only meteorological inference
		wind_from = degrees_to_compass(cur.wind_direction_deg, tr, include_degrees=False)
		trend_note = "مع استقرار نسبي في درجات الحرارة"
		if diag.surface_temp_change_24h_c is not None:
			if diag.surface_temp_change_24h_c >= 2.5:
				trend_note = "مع ميل واضح لارتفاع درجات الحرارة خلال الساعات الأربع والعشرين المقبلة"
			elif diag.surface_temp_change_24h_c <= -2.5:
				trend_note = "مع ميل لانخفاض درجات الحرارة خلال الساعات الأربع والعشرين المقبلة"
		synoptic_paras.append(
			f"{p_sys} وتتحكم الرياح السطحية القادمة من جهة {wind_from} في خصائص الكتلة الهوائية السطحية {trend_note}."
		)

	# Physical drivers of precipitation / thunder / fog / wind
	mech_parts: List[str] = []
	if diag.has_thunder_24h or (diag.cape_max_24h_jkg is not None and diag.cape_max_24h_jkg >= 450.0):
		cape_txt = (
			f" حيث ترتفع طاقة الحمل الحراري المتاحة (CAPE) إلى نحو {diag.cape_max_24h_jkg:.0f} جول/كجم"
			if diag.cape_max_24h_jkg is not None
			else ""
		)
		mech_parts.append(
			f"تتهيأ الفرص لنمو السحب الركامية والنشاط الرعدي نتيجة تلاقي الرطوبة السطحية مع عدم الاستقرار الحراري{cape_txt}"
		)
	elif diag.total_precip_24h_mm >= 0.5 or (diag.max_precip_prob_24h_pct or 0.0) >= 40.0:
		mech_parts.append(
			f"تُعزى فرص الهطول المطري إلى توافر الرطوبة الجوية وتكاثف السحب المصاحبة للتبريد الديناميكي، "
			f"حيث تقترب نقطة الندى السطحية من {format_temp(cur.dew_point_c, units, tr)}"
		)

	if diag.has_fog_24h or (diag.dew_point_spread_c is not None and diag.dew_point_spread_c <= 2.5):
		mech_parts.append(
			f"يقترب الهواء السطحي من حد التشبع نتيجة تقلص الفارق بين درجة الحرارة ونقطة الندى "
			f"({format_temp(cur.dew_point_c, units, tr)}) مما يرفع قابلية تشكل الشبورة المائية أو الضباب عند هدوء الرياح"
		)

	if diag.pressure_gradient_hpa_100km is not None:
		if diag.pressure_gradient_hpa_100km >= 1.1:
			mech_parts.append(
				f"يفسّر التدرج الضغطي الأفقي النشط ({diag.pressure_gradient_hpa_100km:.2f} هكتوباسكال لكل 100 كم) "
				"سرعة تدفق الرياح السطحية ونشاط الهبات المرافقة"
			)
		elif diag.pressure_gradient_hpa_100km < 0.45:
			mech_parts.append(
				f"يسهم ضعف التدرج الضغطي الأفقي ({diag.pressure_gradient_hpa_100km:.2f} هكتوباسكال لكل 100 كم) في اعتدال سرعات الرياح السطحية"
			)

	if mech_parts:
		synoptic_paras.append("ومن الناحية الفيزيائية للأرصاد: " + "، كما ".join(mech_parts) + ".")

	# 3. Next 24-Hour Evolution
	wind_dir_24 = degrees_to_compass(diag.dominant_wind_dir_deg, tr, include_degrees=False)
	precip_clause_ar = (
		f"وتصل احتمالات الهطول إلى {format_pct(diag.max_precip_prob_24h_pct, tr)} بكمية تراكمية متوقعة تقارب {format_precip(diag.total_precip_24h_mm, units, tr)}"
		if (diag.total_precip_24h_mm > 0.0 or (diag.max_precip_prob_24h_pct or 0.0) >= 20.0)
		else "مع بقاء فرص الهطول ضعيفة أو معدومة إجمالًا"
	)
	details_p = (
		f"خلال الساعات الأربع والعشرين القادمة، يُتوقع أن تسجّل درجة الحرارة العظمى نهارًا نحو "
		f"{format_temp(diag.day_max_temp_c, units, tr)}، بينما تميل الأجواء ليلًا لتسجّل الصغرى قرابة "
		f"{format_temp(diag.night_min_temp_c, units, tr)}. "
		f"وتهب رياح أغلبها {wind_dir_24} تصل سرعتها القصوى إلى {format_wind_speed(diag.max_wind_24h_kmh, units, tr)} "
		f"مع هبات تبلغ {format_wind_speed(diag.max_gusts_24h_kmh, units, tr)}. "
		f"أما الغطاء السحابي فيبلغ ذروته عند {format_pct(diag.max_cloud_24h_pct, tr)}، {precip_clause_ar}، "
		f"في حين يسجّل أدنى مدى للرؤية الأفقية نحو {format_visibility(diag.min_visibility_24h_m, tr)} "
		f"وأقصى مؤشر للأشعة فوق البنفسجية {format_uv(diag.max_uv_24h, tr)}."
	)

	return [
		("المقدمة والملخص العام", [intro_p1]),
		("التحليل الجوي وأسباب الحالة (المنخفضات والمرتفعات والكتل الهوائية)", synoptic_paras),
		("تفاصيل الأحوال الجوية خلال الـ 24 ساعة القادمة", [details_p]),
		("التنبيهات والتوصيات العملية", diag.advisories_ar),
	]


def _build_sections_en(
	dataset: SynopticDataset,
	diag: SynopticAnalysis,
	units: UnitPreferences,
	tr: Callable[[str], str],
) -> List[tuple[str, List[str]]]:
	rep = dataset.report
	cur = rep.current
	model_label = get_model_label(rep.model_id, tr)
	cond = describe_wmo_code(cur.weather_code, tr)
	obs_time = _short_time(cur.time or rep.fetched_at)

	hijri_en = format_hijri_for_report(rep, lang="en", include_note=False)
	regime_word = (
		"unsettled"
		if (diag.system_type == "low" or diag.total_precip_24h_mm >= 1.5 or diag.has_thunder_24h)
		else "predominantly stable"
	)
	intro_p1 = (
		f"Welcome to the detailed broadcast weather bulletin for {rep.location_name} (Hijri date: {hijri_en}), based on the {model_label} model "
		f"at {obs_time} ({rep.timezone}). Skies are currently {cond.lower()} under a {regime_word} synoptic pattern, "
		f"with a surface temperature of {format_temp(cur.temperature_c, units, tr)} "
		f"(feels like {format_temp(cur.apparent_temperature_c, units, tr)}) and relative humidity at {format_pct(cur.humidity_pct, tr)}. "
		f"({HIJRI_SIGHTING_NOTE_EN})"
	)

	synoptic_paras: List[str] = []
	p_str = format_pressure(diag.pressure_now_hpa, units, tr)
	low_dir = bearing_to_cardinal_8(diag.low_center_bearing_deg, "en")
	high_dir = bearing_to_cardinal_8(diag.high_center_bearing_deg, "en")

	tend_clause = ""
	if diag.pressure_tendency_12h_hpa is not None:
		d12 = diag.pressure_tendency_12h_hpa
		d12_str = _format_pressure_delta(d12, units, tr)
		if d12 <= -2.5:
			tend_clause = f", accompanied by a rapid 12-hour pressure fall of {d12_str} signaling an approaching disturbance"
		elif d12 <= -1.0:
			tend_clause = f", with barometric pressure falling gradually by {d12_str} over the past 12 hours"
		elif d12 >= 2.5:
			tend_clause = f", alongside a marked 12-hour pressure rise of {d12_str} reinforcing atmospheric stability"
		elif d12 >= 1.0:
			tend_clause = f", with pressure rising gently by {d12_str} over the last 12 hours"
		else:
			tend_clause = ", holding steady over the past 12 hours"

	if diag.system_type == "low":
		loc_clause = f"centered toward {low_dir}" if diag.low_center_bearing_deg is not None else "affecting the region"
		p_sys = (
			f"Surface synoptic charts indicate the influence of a low-pressure system {loc_clause}, "
			f"with sea-level pressure reading {p_str}{tend_clause}."
		)
	elif diag.system_type == "high":
		loc_clause = f"centered toward {high_dir}" if diag.high_center_bearing_deg is not None else "dominating the region"
		p_sys = (
			f"Surface analysis shows a high-pressure ridge {loc_clause}, with sea-level pressure at {p_str}{tend_clause}, "
			"suppressing vertical uplift and maintaining settled conditions."
		)
	else:
		if diag.high_center_bearing_deg is not None and diag.low_center_bearing_deg is not None:
			p_sys = (
				f"The region lies within a transitional barometric field at {p_str}{tend_clause}, "
				f"positioned between higher pressure toward {high_dir} and lower pressure toward {low_dir}."
			)
		else:
			p_sys = f"Sea-level barometric pressure stands at {p_str}{tend_clause} within a moderate pressure regime."

	if diag.upper_500_regime != "unavailable" or diag.air_mass_category != "surface_inferred":
		upper_parts: List[str] = []
		if diag.upper_500_regime == "trough" and diag.upper_500_height_m is not None:
			upper_parts.append(
				f"Aloft, an upper-level 500 hPa trough ({diag.upper_500_height_m:.0f} m geopotential height) provides mid-tropospheric cooling and dynamic lift."
			)
		elif diag.upper_500_regime == "ridge" and diag.upper_500_height_m is not None:
			upper_parts.append(
				f"Aloft, a 500 hPa upper-level ridge ({diag.upper_500_height_m:.0f} m geopotential height) promotes subsidence and tranquil skies."
			)
		elif diag.upper_500_regime == "zonal" and diag.upper_500_height_m is not None:
			upper_parts.append(
				f"At the 500 hPa level, quasi-zonal flow prevails near {diag.upper_500_height_m:.0f} m geopotential height."
			)

		mass_labels_en = {
			"very_cold": "a cold polar air mass",
			"cold": "a cool air mass",
			"mild": "a mild temperate air mass",
			"warm": "a warm air mass",
			"hot": "a hot subtropical/continental air mass",
		}
		if diag.air_mass_category in mass_labels_en and diag.temp_850_c is not None:
			t850_str = format_temp(diag.temp_850_c, units, tr)
			adv_en_note = ""
			if diag.temp_850_change_24h_c is not None:
				if diag.temp_850_change_24h_c >= 2.0:
					adv_en_note = " with warm air advection developing over the next 24 hours"
				elif diag.temp_850_change_24h_c <= -2.0:
					adv_en_note = " with cooler air filtering in over the next 24 hours"
			upper_parts.append(
				f"At 850 hPa ({t850_str}), {mass_labels_en[diag.air_mass_category]} governs regional temperatures{adv_en_note}."
			)
		synoptic_paras.append(" ".join([p_sys, *upper_parts]))
	else:
		wind_from = degrees_to_compass(cur.wind_direction_deg, tr, include_degrees=False)
		synoptic_paras.append(
			f"{p_sys} Surface flow from the {wind_from} regulates the local boundary-layer air mass."
		)

	mech_en: List[str] = []
	if diag.has_thunder_24h or (diag.cape_max_24h_jkg is not None and diag.cape_max_24h_jkg >= 450.0):
		cape_txt = (
			f" with Convective Available Potential Energy (CAPE) peaking near {diag.cape_max_24h_jkg:.0f} J/kg"
			if diag.cape_max_24h_jkg is not None
			else ""
		)
		mech_en.append(
			f"Convective instability{cape_txt} combines with low-level moisture to support thunderstorm or shower development."
		)
	elif diag.total_precip_24h_mm >= 0.5 or (diag.max_precip_prob_24h_pct or 0.0) >= 40.0:
		mech_en.append(
			f"Moisture convergence (surface dew point {format_temp(cur.dew_point_c, units, tr)}) supports cloud thickening and rainfall."
		)

	if diag.has_fog_24h or (diag.dew_point_spread_c is not None and diag.dew_point_spread_c <= 2.5):
		mech_en.append(
			f"A narrow temperature-dew point spread (dew point {format_temp(cur.dew_point_c, units, tr)}) increases near-surface saturation and mist/fog potential."
		)

	if diag.pressure_gradient_hpa_100km is not None:
		if diag.pressure_gradient_hpa_100km >= 1.1:
			mech_en.append(
				f"A tight horizontal pressure gradient ({diag.pressure_gradient_hpa_100km:.2f} hPa per 100 km) drives brisk winds and gusts."
			)
		elif diag.pressure_gradient_hpa_100km < 0.45:
			mech_en.append(
				f"A slack horizontal pressure gradient ({diag.pressure_gradient_hpa_100km:.2f} hPa per 100 km) keeps surface winds relatively light."
			)

	if mech_en:
		synoptic_paras.append(" ".join(mech_en))

	wind_dir_24 = degrees_to_compass(diag.dominant_wind_dir_deg, tr, include_degrees=False)
	precip_clause_en = (
		f"with precipitation probability reaching {format_pct(diag.max_precip_prob_24h_pct, tr)} and 24-hour accumulation near {format_precip(diag.total_precip_24h_mm, units, tr)}"
		if (diag.total_precip_24h_mm > 0.0 or (diag.max_precip_prob_24h_pct or 0.0) >= 20.0)
		else "with minimal precipitation risk expected"
	)
	details_p = (
		f"Over the next 24 hours, daytime highs are projected near {format_temp(diag.day_max_temp_c, units, tr)}, "
		f"cooling overnight to around {format_temp(diag.night_min_temp_c, units, tr)}. "
		f"Prevailing {wind_dir_24} winds will reach up to {format_wind_speed(diag.max_wind_24h_kmh, units, tr)} "
		f"with gusts to {format_wind_speed(diag.max_gusts_24h_kmh, units, tr)}. "
		f"Cloud cover peaks at {format_pct(diag.max_cloud_24h_pct, tr)}, {precip_clause_en}. "
		f"Minimum horizontal visibility is forecast around {format_visibility(diag.min_visibility_24h_m, tr)} "
		f"with a maximum UV index of {format_uv(diag.max_uv_24h, tr)}."
	)

	return [
		("Introduction and General Summary", [intro_p1]),
		("Synoptic Analysis and Atmospheric Drivers", synoptic_paras),
		("Detailed 24-Hour Weather Evolution", [details_p]),
		("Practical Advisories and Recommendations", diag.advisories_en),
	]


def generate_bulletin_text(
	dataset: SynopticDataset,
	units: UnitPreferences,
	lang_preference: str = "auto",
	run_diff_paragraph: Optional[str] = None,
) -> str:
	"""Generates plain-text broadcast weather bulletin for clipboard copying."""
	tr, lang = get_translator(lang_preference)
	diag = analyze_synoptic_situation(dataset)
	sections = (
		_build_sections_ar(dataset, diag, units, tr)
		if lang == "ar"
		else _build_sections_en(dataset, diag, units, tr)
	)
	if run_diff_paragraph:
		diff_heading = (
			"تغيرات التحديث العددي الأخير"
			if lang == "ar"
			else "Latest Model Run Adjustments"
		)
		sections = list(sections[:-1]) + [(diff_heading, [run_diff_paragraph]), sections[-1]]

	header = (
		f"النشرة الجوية الإخبارية المفصلة - {dataset.report.location_name}"
		if lang == "ar"
		else f"Detailed Broadcast Weather Bulletin - {dataset.report.location_name}"
	)
	lines: List[str] = [f"=== {header} ===", ""]
	for idx_s, (heading, items) in enumerate(sections):
		lines.append(f"--- {heading} ---")
		if idx_s == len(sections) - 1:
			for bullet in items:
				lines.append(f"* {bullet}")
		else:
			for para in items:
				lines.append(para)
		lines.append("")
	return "\n".join(lines).strip()


def generate_bulletin_html(
	dataset: SynopticDataset,
	units: UnitPreferences,
	lang_preference: str = "auto",
	run_diff_paragraph: Optional[str] = None,
) -> str:
	"""Generates clean semantic HTML broadcast weather bulletin optimized for NVDA SayAll and heading navigation."""
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	diag = analyze_synoptic_situation(dataset)
	sections = (
		_build_sections_ar(dataset, diag, units, tr)
		if lang == "ar"
		else _build_sections_en(dataset, diag, units, tr)
	)
	if run_diff_paragraph:
		diff_heading = (
			"تغيرات التحديث العددي الأخير"
			if lang == "ar"
			else "Latest Model Run Adjustments"
		)
		sections = list(sections[:-1]) + [(diff_heading, [run_diff_paragraph]), sections[-1]]

	plain_text = generate_bulletin_text(
		dataset,
		units,
		lang_preference,
		run_diff_paragraph=run_diff_paragraph,
	)
	e = html.escape
	title = (
		f"النشرة الجوية الإخبارية المفصلة: {dataset.report.location_name}"
		if lang == "ar"
		else f"Broadcast Weather Bulletin: {dataset.report.location_name}"
	)

	body_parts: List[str] = [
		f"<h1>{e(title)}</h1>",
		_build_copy_script_and_button(plain_text, tr),
	]
	for idx_s, (heading, items) in enumerate(sections):
		body_parts.append(f"<h2>{e(heading)}</h2>")
		if idx_s == len(sections) - 1:
			lis = "".join(f"<li>{e(item)}</li>" for item in items)
			body_parts.append(f"<ul>{lis}</ul>")
		else:
			for para in items:
				body_parts.append(f"<p>{e(para)}</p>")

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"{''.join(body_parts)}"
		"</body></html>"
	)
