# -*- coding: utf-8 -*-
"""Directional Weather Nowcast Radar for Blind Users (`radar_nowcast.py`) (v2.0.0).

Pure Python standard-library analyzer providing an auditory & text alternative
to visual precipitation/storm radar maps around the active location:
  1. Single 9-point Open-Meteo multi-coordinate ring: Center + 8 compass directions
     (N, NE, E, SE, S, SW, W, NW) at `~40 km` radius with `cos(latitude)` longitude scaling.
  2. Prefers high-resolution 15-minute data (`minutely_15`) over the next 3–6 hours,
     with seamless fallback to `hourly` where `minutely_15` is unavailable.
  3. Detects active precipitation/thunder sectors, determines storm motion (`overhead`,
     `approaching`, `receding`, `skirting`, `clear`) from temporal intensity shifts and
     wind-steering alignment, and estimates storm ETA in minutes.
  4. Outputs stereo audio panning azimuth (`0..360 deg`) so storms East/West sound
     spatially in the right/left speaker via `sound_manager.play_panned_category`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone as dt_timezone
import html
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .weather_data import (
	UnitPreferences,
	_build_copy_script_and_button,
	degrees_to_compass,
	describe_wmo_code,
	format_precip,
	format_wind_speed,
	get_translator,
)

RADAR_RADIUS_KM = 40.0
_KM_PER_DEG_LAT = 111.195

RADAR_MINUTELY_VARIABLES = "precipitation,weather_code,wind_speed_10m,wind_direction_10m"
RADAR_HOURLY_VARIABLES = "precipitation,weather_code,wind_speed_10m,wind_direction_10m"

# 8 compass sectors: (code, azimuth_deg, label_ar, label_en)
RADAR_SECTORS: Tuple[Tuple[str, float, str, str], ...] = (
	("N", 0.0, "الشمال", "North"),
	("NE", 45.0, "الشمال الشرقي", "Northeast"),
	("E", 90.0, "الشرق", "East"),
	("SE", 135.0, "الجنوب الشرقي", "Southeast"),
	("S", 180.0, "الجنوب", "South"),
	("SW", 225.0, "الجنوب الغربي", "Southwest"),
	("W", 270.0, "الغرب", "West"),
	("NW", 315.0, "الشمال الغربي", "Northwest"),
)

_PRECIP_WMO_CODES = frozenset(
	{51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 71, 73, 75, 77, 80, 81, 82, 85, 86, 95, 96, 99}
)
_THUNDER_WMO_CODES = frozenset({95, 96, 99})
_SNOW_WMO_CODES = frozenset({71, 73, 75, 77, 85, 86})


def _to_float(val: Any) -> Optional[float]:
	if val is None:
		return None
	try:
		return float(val)
	except (TypeError, ValueError):
		return None


def _to_int(val: Any) -> Optional[int]:
	if val is None:
		return None
	try:
		return int(round(float(val)))
	except (TypeError, ValueError):
		return None


def _list_at(seq: Any, idx: int) -> Any:
	if isinstance(seq, list) and 0 <= idx < len(seq):
		return seq[idx]
	return None


def _sector_labels(code: str) -> Tuple[str, str]:
	if code == "CENTER":
		return ("المركز (المدينة)", "Center (City)")
	for s_code, _az, ar, en in RADAR_SECTORS:
		if s_code == code:
			return ar, en
	return code, code


def compute_radar_ring_coordinates(
	latitude: float,
	longitude: float,
	radius_km: float = RADAR_RADIUS_KM,
) -> List[Tuple[str, float, float, float]]:
	"""Returns 9 tuples `(sector_code, azimuth_deg, lat, lon)` for Center + 8 surrounding sectors."""
	lat0 = float(latitude)
	lon0 = float(longitude)
	r_km = max(5.0, float(radius_km))

	coords: List[Tuple[str, float, float, float]] = [
		("CENTER", 0.0, round(lat0, 5), round(lon0, 5))
	]
	cos_lat = max(0.05, math.cos(math.radians(lat0)))
	for code, az_deg, _ar, _en in RADAR_SECTORS:
		az_rad = math.radians(az_deg)
		d_north_km = r_km * math.cos(az_rad)
		d_east_km = r_km * math.sin(az_rad)

		dlat = d_north_km / _KM_PER_DEG_LAT
		dlon = d_east_km / (_KM_PER_DEG_LAT * cos_lat)

		n_lat = max(-89.5, min(89.5, lat0 + dlat))
		n_lon = ((lon0 + dlon + 180.0) % 360.0) - 180.0
		coords.append((code, az_deg, round(n_lat, 5), round(n_lon, 5)))
	return coords


@dataclass
class RadarSectorStatus:
	"""Nowcast precipitation & wind status for either CENTER or one of the 8 surrounding sectors."""

	sector_code: str
	azimuth_deg: float
	distance_km: float
	label_ar: str
	label_en: str
	latitude: float
	longitude: float
	current_precip_mm: float = 0.0
	next_hour_precip_mm: float = 0.0
	later_precip_mm: float = 0.0
	peak_precip_mm: float = 0.0
	peak_time: str = ""
	weather_code: Optional[int] = None
	wind_speed_kmh: Optional[float] = None
	wind_direction_deg: Optional[float] = None
	is_active_now_or_1h: bool = False
	has_thunder: bool = False


@dataclass
class RadarNowcastReport:
	"""Complete 8-direction weather radar analysis & spatial audio panning directive."""

	location_name: str
	latitude: float
	longitude: float
	timezone: str
	radius_km: float
	resolution_used: str  # "minutely_15" | "hourly"
	fetched_at: str
	center: RadarSectorStatus
	sectors: List[RadarSectorStatus] = field(default_factory=list)
	motion_status: str = "clear"  # "overhead" | "approaching" | "receding" | "skirting" | "clear"
	primary_sector_code: str = "CENTER"
	primary_azimuth_deg: float = 0.0
	arrival_minutes: Optional[int] = None
	sound_category: str = "sunny"
	pan_azimuth_deg: float = 0.0
	summary_ar: str = ""
	summary_en: str = ""


def _pick_severe_wmo(codes: Sequence[Optional[int]]) -> Optional[int]:
	valid = [c for c in codes if c is not None]
	if not valid:
		return None
	for c in valid:
		if c in _THUNDER_WMO_CODES:
			return c
	return max(valid)


def _wind_steering_toward_center_alignment(
	sector_azimuth_deg: float,
	wind_from_deg: Optional[float],
) -> Optional[float]:
	"""Returns cos(wind_from - sector_azimuth) in [-1, 1]; >0.45 means wind blows FROM sector INTO center."""
	if wind_from_deg is None:
		return None
	return math.cos(math.radians(float(wind_from_deg) - float(sector_azimuth_deg)))


def _parse_single_point(
	point_obj: Dict[str, Any],
	code: str,
	az_deg: float,
	dist_km: float,
	lat: float,
	lon: float,
) -> Tuple[RadarSectorStatus, str, Optional[int]]:
	"""Extracts 0..4h precipitation profile for a single ring point -> `(status, resolution, onset_minutes)`."""
	ar_lbl, en_lbl = _sector_labels(code)
	m15 = point_obj.get("minutely_15") or {}
	hr = point_obj.get("hourly") or {}

	m_times = m15.get("time") if isinstance(m15.get("time"), list) else []
	m_prec = m15.get("precipitation") if isinstance(m15.get("precipitation"), list) else []

	if len(m_times) >= 4 and any(_to_float(x) is not None for x in m_prec[:16]):
		resolution = "minutely_15"
		times = m_times[:24]  # 6 hours of 15-min steps
		precips = [max(0.0, _to_float(_list_at(m_prec, i)) or 0.0) for i in range(len(times))]
		wcodes = [_to_int(_list_at(m15.get("weather_code"), i)) for i in range(len(times))]
		wspeeds = [_to_float(_list_at(m15.get("wind_speed_10m"), i)) for i in range(len(times))]
		wdirs = [_to_float(_list_at(m15.get("wind_direction_10m"), i)) for i in range(len(times))]
		step_min = 15
		h1_count = 4
	else:
		resolution = "hourly"
		h_times = hr.get("time") if isinstance(hr.get("time"), list) else []
		times = h_times[:6]
		h_prec = hr.get("precipitation") if isinstance(hr.get("precipitation"), list) else []
		precips = [max(0.0, _to_float(_list_at(h_prec, i)) or 0.0) for i in range(len(times))]
		wcodes = [_to_int(_list_at(hr.get("weather_code"), i)) for i in range(len(times))]
		wspeeds = [_to_float(_list_at(hr.get("wind_speed_10m"), i)) for i in range(len(times))]
		wdirs = [_to_float(_list_at(hr.get("wind_direction_10m"), i)) for i in range(len(times))]
		step_min = 60
		h1_count = 1

	cur_p = precips[0] if precips else 0.0
	h1_slice = precips[: max(1, h1_count)]
	later_slice = precips[max(1, h1_count) :]
	h1_sum = sum(h1_slice)
	later_sum = sum(later_slice)

	peak_idx = 0
	peak_val = 0.0
	for idx, val in enumerate(precips):
		if val > peak_val:
			peak_val = val
			peak_idx = idx
	peak_time = str(times[peak_idx]) if (times and peak_idx < len(times)) else ""

	dom_code = _pick_severe_wmo(wcodes[: max(2, h1_count + 1)])
	if dom_code is None and wcodes:
		dom_code = wcodes[0]

	w_spd = next((v for v in wspeeds if v is not None), None)
	w_dir = next((v for v in wdirs if v is not None), None)

	has_thunder = any(c in _THUNDER_WMO_CODES for c in wcodes[: max(2, h1_count + 1)] if c is not None)
	is_active = (
		cur_p >= 0.05
		or h1_sum >= 0.15
		or (dom_code in _PRECIP_WMO_CODES if dom_code is not None else False)
	)

	onset_min: Optional[int] = None
	for idx, val in enumerate(precips):
		c_val = wcodes[idx] if idx < len(wcodes) else None
		if val >= 0.10 or (c_val in _PRECIP_WMO_CODES if c_val is not None else False):
			onset_min = idx * step_min
			break

	status = RadarSectorStatus(
		sector_code=code,
		azimuth_deg=az_deg,
		distance_km=round(dist_km, 1),
		label_ar=ar_lbl,
		label_en=en_lbl,
		latitude=lat,
		longitude=lon,
		current_precip_mm=round(cur_p, 2),
		next_hour_precip_mm=round(h1_sum, 2),
		later_precip_mm=round(later_sum, 2),
		peak_precip_mm=round(peak_val, 2),
		peak_time=peak_time,
		weather_code=dom_code,
		wind_speed_kmh=round(w_spd, 1) if w_spd is not None else None,
		wind_direction_deg=round(w_dir, 1) if w_dir is not None else None,
		is_active_now_or_1h=is_active,
		has_thunder=has_thunder,
	)
	return status, resolution, onset_min


def _choose_weather_sound(wcode: Optional[int], peak_precip: float, has_thunder: bool) -> str:
	if has_thunder or (wcode in _THUNDER_WMO_CODES if wcode is not None else False):
		return "thunderstorm"
	if wcode in _SNOW_WMO_CODES if wcode is not None else False:
		return "snow"
	if peak_precip >= 5.0 or wcode in (65, 67, 82):
		return "heavy_rain"
	if peak_precip >= 0.05 or (wcode in _PRECIP_WMO_CODES if wcode is not None else False):
		return "rain"
	return "sunny"


def parse_and_analyze_radar_payload(
	raw_list: Sequence[Dict[str, Any]],
	location_name: str,
	latitude: float,
	longitude: float,
	radius_km: float = RADAR_RADIUS_KM,
	units: Optional[UnitPreferences] = None,
	lang_preference: str = "auto",
) -> RadarNowcastReport:
	"""Analyzes Open-Meteo 9-point radar payload into motion, ETA, stereo pan azimuth, and text."""
	ring = compute_radar_ring_coordinates(latitude, longitude, radius_km=radius_km)
	if len(raw_list) < len(ring):
		raise ValueError(f"Expected 9 radar ring points from Open-Meteo, got {len(raw_list)}.")

	parsed_statuses: List[RadarSectorStatus] = []
	resolutions: List[str] = []
	center_onset_min: Optional[int] = None

	for idx, ((code, az_deg, pt_lat, pt_lon), pt_obj) in enumerate(zip(ring, raw_list[:9])):
		dist = 0.0 if code == "CENTER" else radius_km
		st, res_name, onset_m = _parse_single_point(pt_obj, code, az_deg, dist, pt_lat, pt_lon)
		parsed_statuses.append(st)
		resolutions.append(res_name)
		if idx == 0:
			center_onset_min = onset_m

	center_st = parsed_statuses[0]
	ring_sectors = parsed_statuses[1:]
	resolution_used = "minutely_15" if "minutely_15" in resolutions else "hourly"
	tz_name = str(raw_list[0].get("timezone") or "UTC")
	now_iso = datetime.now(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

	active_ring = [s for s in ring_sectors if s.is_active_now_or_1h]

	# Rank strongest active ring sector (thunder + intensity priority)
	def _sector_score(st: RadarSectorStatus) -> Tuple[int, float, float]:
		return (1 if st.has_thunder else 0, st.peak_precip_mm, st.next_hour_precip_mm)

	best_ring = max(active_ring, key=_sector_score) if active_ring else None

	# Check approaching rain/storms arriving in center later if center is currently dry
	motion = "clear"
	primary_code = "CENTER"
	primary_az = 0.0
	eta_min: Optional[int] = None

	if center_st.is_active_now_or_1h:
		motion = "overhead"
		if best_ring is not None and best_ring.peak_precip_mm > center_st.peak_precip_mm * 1.15:
			primary_code = best_ring.sector_code
			primary_az = best_ring.azimuth_deg
		else:
			primary_code = "CENTER"
			primary_az = 0.0
		sound_cat = _choose_weather_sound(
			best_ring.weather_code if (best_ring and best_ring.has_thunder and not center_st.has_thunder) else center_st.weather_code,
			max(center_st.peak_precip_mm, best_ring.peak_precip_mm if best_ring else 0.0),
			center_st.has_thunder or (best_ring.has_thunder if best_ring else False),
		)
	elif active_ring and best_ring is not None:
		primary_code = best_ring.sector_code
		primary_az = best_ring.azimuth_deg
		sound_cat = _choose_weather_sound(best_ring.weather_code, best_ring.peak_precip_mm, best_ring.has_thunder)

		# Determine approaching vs receding vs skirting using wind alignment and center future precipitation
		approaching_candidates: List[RadarSectorStatus] = []
		receding_candidates: List[RadarSectorStatus] = []
		for sec in active_ring:
			align = _wind_steering_toward_center_alignment(
				sec.azimuth_deg,
				sec.wind_direction_deg if sec.wind_direction_deg is not None else center_st.wind_direction_deg,
			)
			if center_onset_min is not None and center_onset_min > 0:
				if align is None or align >= 0.25:
					approaching_candidates.append(sec)
			elif align is not None and align >= 0.45:
				approaching_candidates.append(sec)
			elif align is not None and align <= -0.35:
				receding_candidates.append(sec)

		if approaching_candidates or (center_onset_min is not None and center_onset_min > 0):
			motion = "approaching"
			if approaching_candidates:
				lead = max(approaching_candidates, key=_sector_score)
				primary_code = lead.sector_code
				primary_az = lead.azimuth_deg
				sound_cat = _choose_weather_sound(lead.weather_code, lead.peak_precip_mm, lead.has_thunder)
			if center_onset_min is not None and center_onset_min > 0:
				eta_min = int(center_onset_min)
			else:
				spd = float(
					(best_ring.wind_speed_kmh if best_ring.wind_speed_kmh is not None else center_st.wind_speed_kmh)
					or 28.0
				)
				eta_min = max(15, min(240, int(round((radius_km / max(12.0, spd)) * 60.0))))
		elif receding_candidates and len(receding_candidates) >= len(active_ring):
			motion = "receding"
		elif center_st.later_precip_mm >= 0.25:
			motion = "approaching"
			eta_min = center_onset_min or 90
		elif any(s.next_hour_precip_mm > s.later_precip_mm * 1.4 and s.later_precip_mm < 0.1 for s in active_ring):
			motion = "receding"
		else:
			motion = "skirting"
	elif center_st.later_precip_mm >= 0.25:
		motion = "approaching"
		eta_min = center_onset_min or 120
		sound_cat = _choose_weather_sound(center_st.weather_code, center_st.peak_precip_mm, center_st.has_thunder)
	else:
		motion = "clear"
		sound_cat = "sunny"

	u = units or UnitPreferences()
	tr_ar, _ = get_translator("ar")
	tr_en, _ = get_translator("en")

	active_dirs_ar = "، ".join(s.label_ar for s in active_ring)
	active_dirs_en = ", ".join(s.label_en for s in active_ring)
	lead_lbl_ar, lead_lbl_en = _sector_labels(primary_code)
	dist_km_int = int(round(radius_km))

	if motion == "clear":
		sum_ar = (
			f"الرادار الاتجاهي في {location_name}: الأجواء صافية ومستقرة دون رصد أمطار أو خلايا رعدية "
			f"في المدينة أو ضمن نطاق {dist_km_int} كيلومترًا في الجهات الثماني خلال الساعات القادمة."
		)
		sum_en = (
			f"Directional Radar for {location_name}: Skies are dry with no rain or thunderstorm cells "
			f"detected over the city or within a {dist_km_int} km ring across all 8 directions."
		)
	elif motion == "overhead":
		ring_note_ar = f" كما تمتد السحب الماطرة نحو {active_dirs_ar}." if active_ring else ""
		ring_note_en = f" Active echoes also extend toward {active_dirs_en}." if active_ring else ""
		cond_ar = describe_wmo_code(center_st.weather_code, tr_ar)
		cond_en = describe_wmo_code(center_st.weather_code, tr_en)
		sum_ar = (
			f"الرادار الاتجاهي في {location_name}: هطول أو خلايا جوية نشطة فوق المدينة حاليًا ({cond_ar}، "
			f"ذروة متوقعة {format_precip(center_st.peak_precip_mm, u, tr_ar)}).{ring_note_ar}"
		)
		sum_en = (
			f"Directional Radar for {location_name}: Active precipitation directly over the city ({cond_en}, "
			f"peak {format_precip(center_st.peak_precip_mm, u, tr_en)}).{ring_note_en}"
		)
	elif motion == "approaching":
		eta_ar = f" (وصول متوقع خلال نحو {eta_min} دقيقة)" if eta_min else ""
		eta_en = f" (estimated arrival in ~{eta_min} minutes)" if eta_min else ""
		lead_obj = next((s for s in active_ring if s.sector_code == primary_code), best_ring)
		is_storm = bool(lead_obj and lead_obj.has_thunder)
		phenom_ar = "خلايا رعدية ماطرة" if is_storm else "سحب ماطرة"
		phenom_en = "thunderstorms" if is_storm else "rain bands"
		sum_ar = (
			f"الرادار الاتجاهي في {location_name}: رصد {phenom_ar} تقترب نحو المدينة من جهة {lead_lbl_ar} "
			f"على بُعد نحو {dist_km_int} كيلومترًا{eta_ar}."
		)
		sum_en = (
			f"Directional Radar for {location_name}: {phenom_en.capitalize()} approaching from {lead_lbl_en} "
			f"at ~{dist_km_int} km distance{eta_en}."
		)
	elif motion == "receding":
		sum_ar = (
			f"الرادار الاتجاهي في {location_name}: بقايا سحب ماطرة في جهة {active_dirs_ar} على بُعد {dist_km_int} كم، "
			f"تتحرك مبتعدة عن المدينة مع تحسن تدريجي في الأجواء."
		)
		sum_en = (
			f"Directional Radar for {location_name}: Precipitation echoes toward {active_dirs_en} (~{dist_km_int} km) "
			f"are moving away from the city with improving conditions."
		)
	else:  # skirting
		sum_ar = (
			f"الرادار الاتجاهي في {location_name}: رصد أمطار في محيط المدينة جهة {active_dirs_ar} على بُعد ~{dist_km_int} كم، "
			f"تمر محاذية دون توجه مباشر لمركز المدينة."
		)
		sum_en = (
			f"Directional Radar for {location_name}: Precipitation echoes detected toward {active_dirs_en} (~{dist_km_int} km), "
			f"tracking laterally past the city."
		)

	return RadarNowcastReport(
		location_name=location_name,
		latitude=float(latitude),
		longitude=float(longitude),
		timezone=tz_name,
		radius_km=float(radius_km),
		resolution_used=resolution_used,
		fetched_at=now_iso,
		center=center_st,
		sectors=ring_sectors,
		motion_status=motion,
		primary_sector_code=primary_code,
		primary_azimuth_deg=float(primary_az),
		arrival_minutes=eta_min,
		sound_category=sound_cat,
		pan_azimuth_deg=float(primary_az),
		summary_ar=sum_ar,
		summary_en=sum_en,
	)


def format_radar_spoken(
	report: RadarNowcastReport,
	units: Optional[UnitPreferences] = None,
	lang_preference: str = "auto",
) -> str:
	_tr, lang = get_translator(lang_preference)
	return report.summary_ar if lang == "ar" else report.summary_en


def format_radar_text(
	report: RadarNowcastReport,
	units: Optional[UnitPreferences] = None,
	lang_preference: str = "auto",
) -> str:
	u = units or UnitPreferences()
	tr, lang = get_translator(lang_preference)
	title = (
		f"رادار الطقس الاتجاهي حول {report.location_name} (نطاق {report.radius_km:.0f} كم)"
		if lang == "ar"
		else f"Directional Weather Radar Around {report.location_name} ({report.radius_km:.0f} km Ring)"
	)
	summary = report.summary_ar if lang == "ar" else report.summary_en
	res_lbl = (
		("كل 15 دقيقة (عالي الدقة)" if report.resolution_used == "minutely_15" else "ساعي (بديل)")
		if lang == "ar"
		else ("15-Minute Nowcast" if report.resolution_used == "minutely_15" else "Hourly Fallback")
	)
	lines: List[str] = [
		f"=== {title} ===",
		f"{'الدقة الزمنية' if lang == 'ar' else 'Temporal Resolution'}: {res_lbl}",
		summary,
		"",
		"--- تفصيل المركز والجهات الثماني ---" if lang == "ar" else "--- Center & 8 Compass Sectors ---",
	]
	for st in [report.center, *report.sectors]:
		lbl = st.label_ar if lang == "ar" else st.label_en
		dist_s = ("المركز" if lang == "ar" else "0 km") if st.sector_code == "CENTER" else f"{st.distance_km:.0f} {'كم' if lang == 'ar' else 'km'}"
		cond_s = describe_wmo_code(st.weather_code, tr)
		wind_s = f"{format_wind_speed(st.wind_speed_kmh, u, tr)} ({degrees_to_compass(st.wind_direction_deg, tr, include_degrees=False)})"
		lines.append(
			f"{lbl} ({dist_s}): {cond_s} | "
			f"{'الحالي' if lang == 'ar' else 'Now'}: {format_precip(st.current_precip_mm, u, tr)} | "
			f"{'الساعة القادمة' if lang == 'ar' else 'Next 1h'}: {format_precip(st.next_hour_precip_mm, u, tr)} | "
			f"{'لاحقًا' if lang == 'ar' else 'Later'}: {format_precip(st.later_precip_mm, u, tr)} | {wind_s}"
		)
	return "\n".join(lines).strip()


def format_radar_html(
	report: RadarNowcastReport,
	units: Optional[UnitPreferences] = None,
	lang_preference: str = "auto",
) -> str:
	u = units or UnitPreferences()
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	plain = format_radar_text(report, u, lang_preference)
	title = (
		f"رادار الطقس الاتجاهي: {report.location_name}"
		if lang == "ar"
		else f"Directional Weather Radar: {report.location_name}"
	)
	summary = report.summary_ar if lang == "ar" else report.summary_en
	res_lbl = (
		("رصد كل 15 دقيقة (minutely_15)" if report.resolution_used == "minutely_15" else "رصد ساعي (hourly fallback)")
		if lang == "ar"
		else ("15-Minute Nowcast (minutely_15)" if report.resolution_used == "minutely_15" else "Hourly Fallback")
	)

	motion_map_ar = {
		"overhead": "فوق المدينة مباشرة",
		"approaching": "تقترب نحو المدينة",
		"receding": "تبتعد عن المدينة",
		"skirting": "تمر بمحاذاة المدينة",
		"clear": "أجواء صافية",
	}
	motion_map_en = {
		"overhead": "Overhead",
		"approaching": "Approaching City",
		"receding": "Receding Away",
		"skirting": "Skirting Nearby",
		"clear": "All Clear",
	}
	motion_str = (motion_map_ar if lang == "ar" else motion_map_en).get(report.motion_status, report.motion_status)

	rows: List[str] = []
	for st in [report.center, *report.sectors]:
		lbl = st.label_ar if lang == "ar" else st.label_en
		dist_s = ("0" if st.sector_code == "CENTER" else f"{st.distance_km:.0f}") + (" كم" if lang == "ar" else " km")
		cond_s = describe_wmo_code(st.weather_code, tr)
		active_flag = ("نعم" if lang == "ar" else "Yes") if st.is_active_now_or_1h else ("لا" if lang == "ar" else "No")
		wind_s = f"{format_wind_speed(st.wind_speed_kmh, u, tr)} ({degrees_to_compass(st.wind_direction_deg, tr, include_degrees=False)})"
		rows.append(
			"<tr>"
			f"<th scope=\"row\">{e(lbl)}</th>"
			f"<td>{e(dist_s)}</td>"
			f"<td>{e(active_flag)}</td>"
			f"<td>{e(cond_s)}</td>"
			f"<td>{e(format_precip(st.current_precip_mm, u, tr))}</td>"
			f"<td>{e(format_precip(st.next_hour_precip_mm, u, tr))}</td>"
			f"<td>{e(format_precip(st.later_precip_mm, u, tr))}</td>"
			f"<td>{e(wind_s)}</td>"
			"</tr>"
		)

	h_sec = "خريطة الرصد النصية للجهات الثماني (نطاق ~40 كم)" if lang == "ar" else "8-Direction Ring Nowcast (~40 km Radius)"
	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{_build_copy_script_and_button(plain, tr)}"
		"<ul>"
		f"<li><strong>{'حالة الرادار والحركة' if lang == 'ar' else 'Radar Motion Status'}:</strong> {e(motion_str)}</li>"
		f"<li><strong>{'الدقة الزمنية' if lang == 'ar' else 'Resolution'}:</strong> {e(res_lbl)}</li>"
		f"<li><strong>{'نصف قطر المسح' if lang == 'ar' else 'Scan Radius'}:</strong> {report.radius_km:.0f} {'كم' if lang == 'ar' else 'km'}</li>"
		"</ul>"
		f"<p><strong>{'الخلاصة الاتجاهية' if lang == 'ar' else 'Directional Summary'}:</strong> {e(summary)}</p>"
		f"<h2>{e(h_sec)}</h2>"
		f"<table border=\"1\"><caption>{e(h_sec)}</caption><thead><tr>"
		f"<th scope=\"col\">{'الجهة' if lang == 'ar' else 'Sector'}</th>"
		f"<th scope=\"col\">{'البعد' if lang == 'ar' else 'Distance'}</th>"
		f"<th scope=\"col\">{'هطول نشط' if lang == 'ar' else 'Active'}</th>"
		f"<th scope=\"col\">{e(tr('Condition'))}</th>"
		f"<th scope=\"col\">{'الهطول الآن' if lang == 'ar' else 'Now'}</th>"
		f"<th scope=\"col\">{'خلال ساعة' if lang == 'ar' else 'Next 1h'}</th>"
		f"<th scope=\"col\">{'الساعات التالية' if lang == 'ar' else 'Later'}</th>"
		f"<th scope=\"col\">{e(tr('Wind'))}</th>"
		f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
		"</body></html>"
	)
