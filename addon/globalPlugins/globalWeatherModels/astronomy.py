# -*- coding: utf-8 -*-
"""Local Astronomical Ephemeris, Lunar Distance, Hijri Calendar, Solar/Lunar Eclipses (2025–2040) & Night-Sky Analyzer (`astronomy.py`) (v1.8.0).

Computes all astronomical quantities locally in pure Python (`math`, `datetime`, `zoneinfo`)
with zero external runtime dependencies:
  - Moon Phase (8 phases), Lunar Age, Disk Illumination (0%–100%), and Live Center-to-Center
    Earth–Moon Distance in km (Meeus Ch. 47 periodic series) with Perigee (<363,300 km) &
    Apogee (>405,000 km) classification.
  - Accurate Gregorian-to-Hijri Calendar Conversion (full Arabic & English Hijri month names
    with local crescent-sighting note).
  - Authoritative 2025–2040 Solar & Lunar Eclipse Catalog with coordinate-based local visibility
    solver (lunar horizon altitude & solar geographic footprint), city local-time conversion,
    and 48-hour pre-eclipse background alert detection.
  - Solar Sunrise, Sunset, Solar Noon, Daylight Duration, and 0–100 Night-Sky Observing Score.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date as dt_date, datetime, timedelta, timezone as dt_timezone
import html
import math
from typing import Callable, List, Optional, Sequence, Tuple

try:
	from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
	ZoneInfo = None  # type: ignore

from .weather_data import (
	ForecastReport,
	HourlyForecastPoint,
	_build_copy_script_and_button,
	_short_time,
	format_pct,
	format_visibility,
	get_translator,
)

SYNODIC_MONTH_DAYS = 29.530588853
KNOWN_NEW_MOON_JD = 2451550.259722

PERIGEE_THRESHOLD_KM = 363_300.0
APOGEE_THRESHOLD_KM = 405_000.0

HIJRI_MONTHS_AR: Tuple[str, ...] = (
	"محرم",
	"صفر",
	"ربيع الأول",
	"ربيع الآخر",
	"جمادى الأولى",
	"جمادى الآخرة",
	"رجب",
	"شعبان",
	"رمضان",
	"شوال",
	"ذو القعدة",
	"ذو الحجة",
)

HIJRI_MONTHS_EN: Tuple[str, ...] = (
	"Muharram",
	"Safar",
	"Rabi' al-Awwal",
	"Rabi' al-Thani",
	"Jumada al-Ula",
	"Jumada al-Akhirah",
	"Rajab",
	"Sha'ban",
	"Ramadan",
	"Shawwal",
	"Dhu al-Qi'dah",
	"Dhu al-Hijjah",
)

HIJRI_SIGHTING_NOTE_AR = "ملاحظة: قد يختلف دخول الشهر الهجري بيوم واحد تبعًا للرؤية الشرعية المحلية."
HIJRI_SIGHTING_NOTE_EN = "Note: Hijri month start dates may vary by one day depending on local crescent sighting."


@dataclass
class HijriDate:
	"""Converted Islamic (Hijri) calendar date."""

	year: int
	month: int
	day: int
	month_name_ar: str
	month_name_en: str


def _gregorian_to_jdn(year: int, month: int, day: int) -> int:
	a = (14 - month) // 12
	y2 = year + 4800 - a
	m2 = month + 12 * a - 3
	return (
		day
		+ (153 * m2 + 2) // 5
		+ 365 * y2
		+ y2 // 4
		- y2 // 100
		+ y2 // 400
		- 32045
	)


def gregorian_to_hijri(g_date: dt_date) -> HijriDate:
	"""Converts a Gregorian `date` (or `datetime`) into an accurate civil/tabular `HijriDate`."""
	if isinstance(g_date, datetime):
		g_date = g_date.date()
	jdn = _gregorian_to_jdn(g_date.year, g_date.month, g_date.day)
	l_val = jdn - 1948440 + 10632
	n_cyc = (l_val - 1) // 10631
	l_val = l_val - 10631 * n_cyc + 354
	j_yr = ((10985 - l_val) // 5316) * ((50 * l_val) // 17719) + (l_val // 5670) * ((43 * l_val) // 15238)
	l_val = l_val - ((30 - j_yr) // 15) * ((17719 * j_yr) // 50) - (j_yr // 16) * ((15238 * j_yr) // 43) + 29
	h_month = max(1, min(12, (24 * l_val) // 709))
	h_day = max(1, min(30, l_val - (709 * h_month) // 24))
	h_year = 30 * n_cyc + j_yr - 30
	return HijriDate(
		year=h_year,
		month=h_month,
		day=h_day,
		month_name_ar=HIJRI_MONTHS_AR[h_month - 1],
		month_name_en=HIJRI_MONTHS_EN[h_month - 1],
	)


def format_hijri_date(hijri: HijriDate, lang: str = "ar", include_note: bool = False) -> str:
	"""Formats a `HijriDate` in Arabic (`4 رجب 1448 هـ`) or English (`4 Rajab 1448 AH`)."""
	if lang == "ar":
		base = f"{hijri.day} {hijri.month_name_ar} {hijri.year} هـ"
		return f"{base} ({HIJRI_SIGHTING_NOTE_AR})" if include_note else base
	base_en = f"{hijri.day} {hijri.month_name_en} {hijri.year} AH"
	return f"{base_en} ({HIJRI_SIGHTING_NOTE_EN})" if include_note else base_en


def extract_report_local_date(report: ForecastReport) -> dt_date:
	"""Extracts the active local calendar `date` from `report`."""
	for cand in (
		report.current.time[:10] if report.current.time else "",
		report.daily[0].date if report.daily else "",
		report.fetched_at[:10] if report.fetched_at else "",
	):
		if len(cand) == 10:
			try:
				y, m, d = (int(x) for x in cand.split("-"))
				return dt_date(y, m, d)
			except Exception:
				continue
	return datetime.now(dt_timezone.utc).date()


def format_hijri_for_report(report: ForecastReport, lang: str = "ar", include_note: bool = False) -> str:
	"""Convenience helper returning the formatted Hijri date string for `report`'s local date."""
	g_dt = extract_report_local_date(report)
	return format_hijri_date(gregorian_to_hijri(g_dt), lang=lang, include_note=include_note)


@dataclass
class MoonEphemeris:
	"""Calculated lunar orbital, distance, and illumination parameters for a given UTC instant."""

	phase_key: str
	phase_name_ar: str
	phase_name_en: str
	lunar_age_days: float
	illumination_pct: float
	elongation_deg: float
	is_waxing: bool
	distance_km: float = 384400.0
	distance_status: str = "mean"  # "perigee" | "mean" | "apogee"
	distance_status_ar: str = "في مسافة مدارية متوسطة"
	distance_status_en: str = "Average Orbital Distance"


@dataclass
class SunDaylightInfo:
	"""Sunrise, sunset, solar noon, and total daylight duration."""

	sunrise_hm: str
	sunset_hm: str
	solar_noon_hm: str
	daylight_minutes: Optional[int]
	daylight_change_tomorrow_min: Optional[int]


@dataclass
class NightSkyAssessment:
	"""0–100 astronomical night-sky observing quality score and recommendations."""

	score_out_of_100: int
	rating_ar: str
	rating_en: str
	mean_night_cloud_pct: float
	min_night_cloud_pct: float
	best_window_time: str
	mean_night_humidity_pct: Optional[float]
	mean_night_visibility_m: Optional[float]
	recommendation_ar: str
	recommendation_en: str


@dataclass(frozen=True)
class EclipseEvent:
	"""Verified astronomical Solar or Lunar Eclipse entry (2025–2040)."""

	id: str
	category: str  # "solar" | "lunar"
	eclipse_type: str  # "total" | "annular" | "hybrid" | "partial" | "penumbral"
	peak_utc_iso: str  # "YYYY-MM-DDTHH:MM:SSZ"
	duration_minutes: int
	region_ar: str
	region_en: str
	# Geographic bounding boxes `(lat_min, lat_max, lon_min, lon_max)` for Solar Eclipse partial+central footprint
	visibility_boxes: Tuple[Tuple[float, float, float, float], ...] = ()

	@property
	def peak_utc(self) -> datetime:
		return datetime.fromisoformat(self.peak_utc_iso.rstrip("Z")).replace(tzinfo=dt_timezone.utc)


@dataclass
class EclipseVisibilityResult:
	"""Visibility diagnosis and local timings of an `EclipseEvent` for a specific city."""

	event: EclipseEvent
	is_visible_locally: bool
	visibility_mode: str  # "full_peak" | "partial_horizon" | "not_visible"
	peak_local_str: str
	peak_utc_str: str
	hijri_date_ar: str
	hijri_date_en: str
	type_label_ar: str
	type_label_en: str
	visibility_note_ar: str
	visibility_note_en: str
	body_altitude_at_peak_deg: float


@dataclass
class PlanetVisibility:
	"""Visibility assessment for a bright naked-eye planet (Venus, Mars, Jupiter, Saturn)."""

	key: str
	name_ar: str
	name_en: str
	elongation_deg: float  # signed -180..+180 (+ east/evening, - west/morning)
	visibility_code: str  # "all_night" | "evening" | "morning" | "near_sun"
	visibility_ar: str
	visibility_en: str


@dataclass
class MeteorShowerInfo:
	"""Next upcoming major annual meteor shower with peak date and lunar interference."""

	key: str
	name_ar: str
	name_en: str
	peak_date: str
	days_until_peak: int
	zhr: int
	moon_illumination_at_peak_pct: float
	moon_impact_ar: str
	moon_impact_en: str


@dataclass
class AstronomyReport:
	"""Complete astronomy, Hijri date, lunar distance, eclipses, planets, meteors, space weather, and night-sky report."""

	location_name: str
	observation_date: str
	hijri: HijriDate
	moon: MoonEphemeris
	sun: SunDaylightInfo
	night_sky: NightSkyAssessment
	next_local_eclipse: Optional[EclipseVisibilityResult] = None
	next_global_eclipse: Optional[EclipseVisibilityResult] = None
	upcoming_days: List[Tuple[str, str, str, str, float]] = field(default_factory=list)
	visible_planets: List[PlanetVisibility] = field(default_factory=list)
	next_meteor_shower: Optional[MeteorShowerInfo] = None
	space_weather: Optional[Any] = None
	prayer_twilight: Optional[Any] = None
	iss_position: Optional[Any] = None


_MOON_PHASES: Tuple[Tuple[str, str, str], ...] = (
	("new_moon", "محاق (القمر الجديد)", "New Moon"),
	("waxing_crescent", "هلال متزايد", "Waxing Crescent"),
	("first_quarter", "تربيع أول", "First Quarter"),
	("waxing_gibbous", "أحدب متزايد", "Waxing Gibbous"),
	("full_moon", "بدر مكتمل", "Full Moon"),
	("waning_gibbous", "أحدب متناقص", "Waning Gibbous"),
	("last_quarter", "تربيع ثانٍ (أخير)", "Last Quarter"),
	("waning_crescent", "هلال متناقص", "Waning Crescent"),
)


def datetime_to_julian_day(dt_utc: datetime) -> float:
	"""Converts a UTC `datetime` to astronomical Julian Day (JD)."""
	if dt_utc.tzinfo is not None:
		dt_utc = dt_utc.astimezone(dt_timezone.utc).replace(tzinfo=None)
	y = dt_utc.year
	m = dt_utc.month
	day_frac = (
		dt_utc.day
		+ (dt_utc.hour + (dt_utc.minute + dt_utc.second / 60.0) / 60.0) / 24.0
	)
	if m <= 2:
		y -= 1
		m += 12
	a = y // 100
	b = 2 - a + (a // 4)
	jd = (
		math.floor(365.25 * (y + 4716))
		+ math.floor(30.6001 * (m + 1))
		+ day_frac
		+ b
		- 1524.5
	)
	return float(jd)


def _classify_phase_from_elongation(elong_deg: float) -> Tuple[str, str, str]:
	"""Maps geocentric lunar elongation `[0, 360)` degrees to one of the 8 standard phases."""
	e = elong_deg % 360.0
	if e < 11.0 or e >= 349.0:
		idx = 0
	elif e < 79.0:
		idx = 1
	elif e < 101.0:
		idx = 2
	elif e < 169.0:
		idx = 3
	elif e < 191.0:
		idx = 4
	elif e < 259.0:
		idx = 5
	elif e < 281.0:
		idx = 6
	else:
		idx = 7
	return _MOON_PHASES[idx]


def classify_lunar_distance(distance_km: float) -> Tuple[str, str, str]:
	"""Classifies Earth–Moon center-to-center distance (km) into Perigee, Apogee, or Average."""
	if distance_km < PERIGEE_THRESHOLD_KM:
		return (
			"perigee",
			"قريب من الحضيض (أقرب نقطة للأرض / قمر عملاق)",
			"Near Perigee (Closest Orbital Approach / Supermoon Zone)",
		)
	if distance_km > APOGEE_THRESHOLD_KM:
		return (
			"apogee",
			"قريب من الأوج (أبعد نقطة عن الأرض)",
			"Near Apogee (Farthest Orbital Point / Micromoon Zone)",
		)
	return (
		"mean",
		"في مسافة مدارية متوسطة",
		"Average Orbital Distance",
	)


def _lunar_and_solar_ecliptic(dt_utc: datetime) -> Tuple[float, float, float, float, float, float]:
	"""Returns `(jd, sun_true_lon_deg, moon_true_lon_deg, moon_lat_deg, moon_dist_km, sun_dist_km)` via Meeus Ch. 47."""
	jd = datetime_to_julian_day(dt_utc)
	t = (jd - 2451545.0) / 36525.0
	rad = math.radians

	l0 = (280.46646 + 36000.76983 * t + 0.0003032 * t * t) % 360.0
	m_sun = (357.52911 + 35999.05029 * t - 0.0001537 * t * t) % 360.0
	c_sun = (
		(1.914602 - 0.004817 * t) * math.sin(rad(m_sun))
		+ 0.019993 * math.sin(rad(2.0 * m_sun))
		+ 0.000289 * math.sin(rad(3.0 * m_sun))
	)
	sun_true_lon = (l0 + c_sun) % 360.0

	l_moon = (218.3164477 + 481267.88123421 * t - 0.0015786 * t * t + t * t * t / 538841.0) % 360.0
	d_elon = (297.8501921 + 445267.1114034 * t - 0.0018819 * t * t + t * t * t / 545868.0) % 360.0
	m_moon = (134.9633964 + 477198.8675055 * t + 0.0087414 * t * t + t * t * t / 69699.0) % 360.0
	f_lat = (93.2720950 + 483202.0175233 * t - 0.0036539 * t * t - t * t * t / 3526000.0) % 360.0
	e_ecc = 1.0 - 0.002516 * t - 0.0000074 * t * t

	dlon = (
		6.288774 * math.sin(rad(m_moon))
		+ 1.274027 * math.sin(rad(2.0 * d_elon - m_moon))
		+ 0.658314 * math.sin(rad(2.0 * d_elon))
		+ 0.213618 * math.sin(rad(2.0 * m_moon))
		- 0.185116 * e_ecc * math.sin(rad(m_sun))
		- 0.114332 * math.sin(rad(2.0 * f_lat))
		+ 0.058793 * math.sin(rad(2.0 * d_elon - 2.0 * m_moon))
		+ 0.057066 * e_ecc * math.sin(rad(2.0 * d_elon - m_sun - m_moon))
		+ 0.053322 * math.sin(rad(2.0 * d_elon + m_moon))
		+ 0.045758 * e_ecc * math.sin(rad(2.0 * d_elon - m_sun))
		- 0.040923 * e_ecc * math.sin(rad(m_sun - m_moon))
		- 0.034720 * math.sin(rad(d_elon))
		- 0.030383 * e_ecc * math.sin(rad(m_sun + m_moon))
	)
	moon_true_lon = (l_moon + dlon) % 360.0

	moon_lat = (
		5.128122 * math.sin(rad(f_lat))
		+ 0.280602 * math.sin(rad(m_moon + f_lat))
		+ 0.277693 * math.sin(rad(m_moon - f_lat))
		+ 0.173237 * math.sin(rad(2.0 * d_elon - f_lat))
		+ 0.055413 * math.sin(rad(2.0 * d_elon + f_lat - m_moon))
		+ 0.046271 * math.sin(rad(2.0 * d_elon - f_lat - m_moon))
	)

	# Meeus Table 47.A 15 principal periodic terms for center-to-center distance (km)
	moon_dist_km = (
		385000.56
		- 20905.355 * math.cos(rad(m_moon))
		- 3699.111 * math.cos(rad(2.0 * d_elon - m_moon))
		- 2955.968 * math.cos(rad(2.0 * d_elon))
		- 569.925 * math.cos(rad(2.0 * m_moon))
		+ 48.888 * e_ecc * math.cos(rad(m_sun))
		- 3.149 * math.cos(rad(2.0 * f_lat))
		+ 246.158 * math.cos(rad(2.0 * d_elon - 2.0 * m_moon))
		- 152.138 * e_ecc * math.cos(rad(2.0 * d_elon - m_sun - m_moon))
		- 170.733 * math.cos(rad(2.0 * d_elon + m_moon))
		- 204.586 * e_ecc * math.cos(rad(2.0 * d_elon - m_sun))
		- 129.620 * e_ecc * math.cos(rad(m_moon - m_sun))
		+ 108.743 * math.cos(rad(d_elon))
		+ 104.755 * e_ecc * math.cos(rad(m_moon + m_sun))
		+ 10.321 * math.cos(rad(2.0 * d_elon - 2.0 * f_lat))
		+ 79.661 * math.cos(rad(m_moon - 2.0 * f_lat))
	)
	sun_dist_km = 149597870.7 * (1.00014 - 0.01671 * math.cos(rad(m_sun)))
	return jd, sun_true_lon, moon_true_lon, moon_lat, moon_dist_km, sun_dist_km


def compute_moon_ephemeris(dt_utc: Optional[datetime] = None) -> MoonEphemeris:
	"""Computes accurate lunar phase, age, illumination, and center-to-center distance (km)."""
	target_dt = dt_utc or datetime.now(dt_timezone.utc)
	_jd, sun_true_lon, moon_true_lon, moon_lat, moon_dist_km, sun_dist_km = _lunar_and_solar_ecliptic(target_dt)
	rad = math.radians

	elong = (moon_true_lon - sun_true_lon) % 360.0
	cos_psi = max(-1.0, min(1.0, math.cos(rad(moon_lat)) * math.cos(rad(elong))))
	psi_deg = math.degrees(math.acos(cos_psi))

	phase_angle_rad = math.atan2(
		sun_dist_km * math.sin(rad(psi_deg)),
		moon_dist_km - sun_dist_km * math.cos(rad(psi_deg)),
	)
	illum_pct = max(0.0, min(100.0, 0.5 * (1.0 + math.cos(phase_angle_rad)) * 100.0))

	lunar_age = (elong / 360.0) * SYNODIC_MONTH_DAYS
	p_key, p_ar, p_en = _classify_phase_from_elongation(elong)
	d_status, d_ar, d_en = classify_lunar_distance(moon_dist_km)

	return MoonEphemeris(
		phase_key=p_key,
		phase_name_ar=p_ar,
		phase_name_en=p_en,
		lunar_age_days=round(lunar_age, 1),
		illumination_pct=round(illum_pct, 1),
		elongation_deg=round(elong, 1),
		is_waxing=(elong < 180.0),
		distance_km=round(moon_dist_km, 0),
		distance_status=d_status,
		distance_status_ar=d_ar,
		distance_status_en=d_en,
	)


def _ecliptic_to_altitude_deg(
	jd: float,
	ecl_lon_deg: float,
	ecl_lat_deg: float,
	observer_lat_deg: float,
	observer_lon_deg: float,
) -> float:
	"""Converts ecliptic `(lon, lat)` at `jd` to observer horizon altitude in degrees."""
	rad = math.radians
	t = (jd - 2451545.0) / 36525.0
	eps = 23.439291 - 0.0130042 * t

	lam = rad(ecl_lon_deg)
	bet = rad(ecl_lat_deg)
	eps_r = rad(eps)

	sin_dec = math.sin(bet) * math.cos(eps_r) + math.cos(bet) * math.sin(eps_r) * math.sin(lam)
	dec_r = math.asin(max(-1.0, min(1.0, sin_dec)))
	ra_deg = math.degrees(
		math.atan2(
			math.sin(lam) * math.cos(eps_r) - math.tan(bet) * math.sin(eps_r),
			math.cos(lam),
		)
	) % 360.0

	# Greenwich Mean Sidereal Time (Meeus Eq. 12.4)
	gmst_deg = (
		280.46061837
		+ 360.98564736629 * (jd - 2451545.0)
		+ 0.000387933 * t * t
		- t * t * t / 38710000.0
	) % 360.0

	hour_angle_r = rad((gmst_deg + observer_lon_deg - ra_deg) % 360.0)
	phi_r = rad(observer_lat_deg)
	sin_alt = math.sin(phi_r) * math.sin(dec_r) + math.cos(phi_r) * math.cos(dec_r) * math.cos(hour_angle_r)
	return math.degrees(math.asin(max(-1.0, min(1.0, sin_alt))))


def compute_lunar_altitude_deg(dt_utc: datetime, latitude: float, longitude: float) -> float:
	"""Computes the Moon's topocentric horizon altitude (degrees, corrected for ~0.95° parallax/refraction)."""
	jd, _sun_lon, moon_lon, moon_lat, moon_dist_km, _sun_dist = _lunar_and_solar_ecliptic(dt_utc)
	geo_alt = _ecliptic_to_altitude_deg(jd, moon_lon, moon_lat, latitude, longitude)
	# Horizontal parallax ~ asin(6378.14 / r) * cos(alt) minus standard horizon refraction (-0.57°)
	parallax_deg = math.degrees(math.asin(min(1.0, 6378.14 / max(300000.0, moon_dist_km))))
	topo_alt = geo_alt - parallax_deg * math.cos(math.radians(max(-10.0, min(89.9, geo_alt)))) + 0.57
	return round(topo_alt, 2)


def compute_solar_altitude_deg(dt_utc: datetime, latitude: float, longitude: float) -> float:
	"""Computes the Sun's apparent horizon altitude (degrees, including atmospheric refraction)."""
	jd, sun_lon, _moon_lon, _moon_lat, _md, _sd = _lunar_and_solar_ecliptic(dt_utc)
	geo_alt = _ecliptic_to_altitude_deg(jd, sun_lon, 0.0, latitude, longitude)
	return round(geo_alt + 0.57, 2)


# =====================================================================
# Verified NASA GSFC Solar & Lunar Eclipse Catalog (2025–2040)
# =====================================================================

ECLIPSE_CATALOG_2025_2040: Tuple[EclipseEvent, ...] = (
	EclipseEvent(
		"2025-03-14-lunar-total", "lunar", "total", "2025-03-14T06:58:47Z", 360,
		"الأمريكتان وغرب أوروبا وغرب أفريقيا والمحيط الهادئ",
		"Americas, Western Europe, Western Africa, Pacific",
	),
	EclipseEvent(
		"2025-03-29-solar-partial", "solar", "partial", "2025-03-29T10:47:27Z", 233,
		"أوروبا وشمال غرب أفريقيا (المغرب العربي) وشمال شرق أمريكا الشمالية وشمال روسيا",
		"Europe, Northwestern Africa, Northeastern North America, Northern Russia",
		((20.0, 85.0, -75.0, 65.0),),
	),
	EclipseEvent(
		"2025-09-07-lunar-total", "lunar", "total", "2025-09-07T18:11:43Z", 327,
		"العالم العربي والشرق الأوسط وأفريقيا وأوروبا وآسيا وأستراليا",
		"Middle East, Arab World, Africa, Europe, Asia, Australia",
	),
	EclipseEvent(
		"2025-09-21-solar-partial", "solar", "partial", "2025-09-21T19:41:59Z", 264,
		"نيوزيلندا وجنوب المحيط الهادئ والقارة القطبية الجنوبية",
		"New Zealand, South Pacific, Antarctica",
		((-90.0, -20.0, 145.0, 180.0), (-90.0, -25.0, -180.0, -120.0)),
	),
	EclipseEvent(
		"2026-02-17-solar-annular", "solar", "annular", "2026-02-17T12:12:06Z", 268,
		"القارة القطبية الجنوبية وأقصى جنوب أفريقيا وجنوب أمريكا الجنوبية",
		"Antarctica, Southern Tip of Africa & South America",
		((-90.0, -18.0, -80.0, 60.0),),
	),
	EclipseEvent(
		"2026-03-03-lunar-total", "lunar", "total", "2026-03-03T11:33:38Z", 339,
		"شرق آسيا وأستراليا والمحيط الهادئ والأمريكتان",
		"East Asia, Australia, Pacific, Americas",
	),
	EclipseEvent(
		"2026-08-12-solar-total", "solar", "total", "2026-08-12T17:46:06Z", 265,
		"إسبانيا وأيسلندا وعموم أوروبا والمغرب العربي وشمال شرق أمريكا الشمالية والقطب الشمالي",
		"Spain, Iceland, Europe, North Africa (Maghreb), Arctic, NE North America",
		((20.0, 90.0, -85.0, 35.0),),
	),
	EclipseEvent(
		"2026-08-28-lunar-partial", "lunar", "partial", "2026-08-28T04:12:53Z", 338,
		"الأمريكتان وأوروبا وأفريقيا وغرب الشرق الأوسط",
		"Americas, Europe, Africa, Western Middle East",
	),
	EclipseEvent(
		"2027-02-06-solar-annular", "solar", "annular", "2027-02-06T15:59:45Z", 367,
		"أمريكا الجنوبية وغرب وجنوب أفريقيا",
		"South America, Western & Southern Africa",
		((-65.0, 22.0, -85.0, 32.0),),
	),
	EclipseEvent(
		"2027-02-20-lunar-penumbral", "lunar", "penumbral", "2027-02-20T23:12:50Z", 241,
		"أفريقيا وأوروبا والعالم العربي وآسيا والأمريكتان",
		"Africa, Europe, Middle East, Asia, Americas",
	),
	EclipseEvent(
		"2027-07-18-lunar-penumbral", "lunar", "penumbral", "2027-07-18T16:03:04Z", 225,
		"شرق آسيا وأستراليا والمحيط الهادئ وغرب الأمريكتين",
		"East Asia, Australia, Pacific, Western Americas",
	),
	EclipseEvent(
		"2027-08-02-solar-total", "solar", "total", "2027-08-02T10:06:39Z", 318,
		"كسوف القرن الكلي: المغرب والجزائر وتونس وليبيا ومصر والسعودية واليمن والصومال (وجزئي في عموم الشرق الأوسط وأوروبا وأفريقيا وجنوب آسيا)",
		"Total across Morocco, Algeria, Tunisia, Libya, Egypt, Saudi Arabia, Yemen & Somalia (Partial across Europe, Middle East, Africa & South Asia)",
		((-5.0, 66.0, -25.0, 92.0),),
	),
	EclipseEvent(
		"2028-01-12-lunar-partial", "lunar", "partial", "2028-01-12T04:13:02Z", 249,
		"الأمريكتان وأوروبا وأفريقيا وغرب العالم العربي",
		"Americas, Europe, Africa, Western Middle East",
	),
	EclipseEvent(
		"2028-01-26-solar-annular", "solar", "annular", "2028-01-26T15:07:58Z", 355,
		"أمريكا الجنوبية وإسبانيا والبرتغال والمغرب وغرب أفريقيا وشرق أمريكا الشمالية",
		"South America, Iberia, Morocco, West Africa, Eastern North America",
		((-45.0, 55.0, -100.0, 18.0),),
	),
	EclipseEvent(
		"2028-07-06-lunar-partial", "lunar", "partial", "2028-07-06T18:19:40Z", 210,
		"العالم العربي وأفريقيا وأوروبا وآسيا وأستراليا",
		"Middle East, Africa, Europe, Asia, Australia",
	),
	EclipseEvent(
		"2028-07-22-solar-total", "solar", "total", "2028-07-22T02:55:19Z", 304,
		"أستراليا ونيوزيلندا وجنوب شرق آسيا",
		"Australia, New Zealand, Southeast Asia",
		((-55.0, 22.0, 92.0, 180.0),),
	),
	EclipseEvent(
		"2028-12-31-lunar-total", "lunar", "total", "2028-12-31T16:52:00Z", 336,
		"آسيا وأستراليا والعالم العربي وأوروبا وأفريقيا",
		"Asia, Australia, Middle East, Europe, Africa",
	),
	EclipseEvent(
		"2029-01-14-solar-partial", "solar", "partial", "2029-01-14T17:12:26Z", 219,
		"أمريكا الشمالية والوسطى",
		"North & Central America",
		((8.0, 82.0, -155.0, -48.0),),
	),
	EclipseEvent(
		"2029-06-12-solar-partial", "solar", "partial", "2029-06-12T04:05:17Z", 175,
		"القطب الشمالي والدول الإسكندنافية وشمال روسيا وألاسكا وكندا",
		"Arctic, Scandinavia, Northern Russia, Alaska, Canada",
		((50.0, 90.0, -170.0, 120.0),),
	),
	EclipseEvent(
		"2029-06-26-lunar-total", "lunar", "total", "2029-06-26T03:22:11Z", 335,
		"الأمريكتان وأوروبا وأفريقيا وغرب الشرق الأوسط",
		"Americas, Europe, Africa, Western Middle East",
	),
	EclipseEvent(
		"2029-12-20-lunar-total", "lunar", "total", "2029-12-20T22:42:08Z", 338,
		"أوروبا وأفريقيا والعالم العربي وآسيا والأمريكتان",
		"Europe, Africa, Middle East, Asia, Americas",
	),
	EclipseEvent(
		"2030-06-01-solar-annular", "solar", "annular", "2030-06-01T06:28:01Z", 329,
		"الجزائر وتونس وليبيا واليونان وتركيا وروسيا واليابان (وجزئي في عموم العالم العربي وأوروبا وآسيا)",
		"Annular across Algeria, Tunisia, Libya, Greece, Turkey, Russia & Japan (Partial across Arab World, Europe & Asia)",
		((12.0, 85.0, -18.0, 155.0),),
	),
	EclipseEvent(
		"2030-06-15-lunar-partial", "lunar", "partial", "2030-06-15T18:33:25Z", 275,
		"العالم العربي وأفريقيا وأوروبا وآسيا وأستراليا",
		"Middle East, Africa, Europe, Asia, Australia",
	),
	EclipseEvent(
		"2030-11-25-solar-total", "solar", "total", "2030-11-25T06:50:22Z", 312,
		"جنوب أفريقيا والمحيط الهندي وأستراليا",
		"Southern Africa, Indian Ocean, Australia",
		((-60.0, 5.0, 8.0, 158.0),),
	),
	EclipseEvent(
		"2030-12-09-lunar-penumbral", "lunar", "penumbral", "2030-12-09T22:27:32Z", 269,
		"أوروبا وأفريقيا والعالم العربي وآسيا والأمريكتان",
		"Europe, Africa, Middle East, Asia, Americas",
	),
	EclipseEvent(
		"2031-05-07-lunar-penumbral", "lunar", "penumbral", "2031-05-07T03:51:10Z", 126,
		"الأمريكتان وغرب أوروبا وغرب أفريقيا",
		"Americas, Western Europe, Western Africa",
	),
	EclipseEvent(
		"2031-05-21-solar-annular", "solar", "annular", "2031-05-21T07:15:04Z", 352,
		"جنوب الهند وسريلانكا وجنوب شرق آسيا (وجزئي في شرق أفريقيا وشبه الجزيرة العربية وجنوب آسيا وأستراليا)",
		"Southern India, Sri Lanka, SE Asia (Partial in East Africa, Arabian Peninsula, South Asia & Australia)",
		((-28.0, 38.0, 28.0, 148.0),),
	),
	EclipseEvent(
		"2031-10-30-lunar-penumbral", "lunar", "penumbral", "2031-10-30T07:45:23Z", 239,
		"الأمريكتان والمحيط الهادئ وشرق آسيا وأستراليا",
		"Americas, Pacific, East Asia, Australia",
	),
	EclipseEvent(
		"2031-11-14-solar-hybrid", "solar", "hybrid", "2031-11-14T21:06:34Z", 315,
		"المحيط الهادئ وبنما وأمريكا الوسطى والشمالية والجنوبية",
		"Pacific Ocean, Panama, Central/North/South America",
		((-35.0, 42.0, -175.0, -60.0),),
	),
	EclipseEvent(
		"2032-04-25-lunar-total", "lunar", "total", "2032-04-25T15:13:20Z", 330,
		"آسيا وأستراليا وشرق أفريقيا والعالم العربي وشرق أوروبا",
		"Asia, Australia, East Africa, Middle East, Eastern Europe",
	),
	EclipseEvent(
		"2032-05-09-solar-annular", "solar", "annular", "2032-05-09T13:25:48Z", 304,
		"جنوب المحيط الأطلسي وجنوب أفريقيا وجنوب أمريكا الجنوبية",
		"South Atlantic, Southern Africa, Southern South America",
		((-65.0, -5.0, -70.0, 42.0),),
	),
	EclipseEvent(
		"2032-10-18-lunar-total", "lunar", "total", "2032-10-18T19:02:34Z", 325,
		"العالم العربي وأوروبا وأفريقيا وآسيا وأستراليا",
		"Middle East, Europe, Africa, Asia, Australia",
	),
	EclipseEvent(
		"2032-11-03-solar-partial", "solar", "partial", "2032-11-03T05:33:26Z", 250,
		"آسيا وشرق أوروبا وشمال شرق الشرق الأوسط",
		"Asia, Eastern Europe, Northeastern Middle East",
		((15.0, 82.0, 32.0, 155.0),),
	),
	EclipseEvent(
		"2033-03-30-solar-total", "solar", "total", "2033-03-30T18:01:30Z", 263,
		"ألاسكا والقطب الشمالي وأمريكا الشمالية وشمال شرق روسيا",
		"Alaska, Arctic, North America, NE Russia",
		((18.0, 90.0, -180.0, -55.0), (50.0, 90.0, 135.0, 180.0)),
	),
	EclipseEvent(
		"2033-04-14-lunar-total", "lunar", "total", "2033-04-14T19:12:44Z", 350,
		"أوروبا وأفريقيا والعالم العربي وآسيا",
		"Europe, Africa, Middle East, Asia",
	),
	EclipseEvent(
		"2033-10-08-lunar-total", "lunar", "total", "2033-10-08T10:55:24Z", 334,
		"الأمريكتان والمحيط الهادئ وشرق آسيا وأستراليا",
		"Americas, Pacific, East Asia, Australia",
	),
	EclipseEvent(
		"2034-03-20-solar-total", "solar", "total", "2034-03-20T10:17:45Z", 318,
		"كسوف كلي عبر نيجيريا وتشاد والسودان ومصر والسعودية وإيران وباكستان والصين (وجزئي في عموم أفريقيا والعالم العربي وأوروبا وغرب آسيا)",
		"Total across Nigeria, Chad, Sudan, Egypt, Saudi Arabia, Iran, Pakistan & China (Partial across Africa, Arab World, Europe & Asia)",
		((-12.0, 62.0, -22.0, 112.0),),
	),
	EclipseEvent(
		"2034-04-03-lunar-penumbral", "lunar", "penumbral", "2034-04-03T19:05:45Z", 225,
		"العالم العربي وأفريقيا وأوروبا وآسيا وأستراليا",
		"Middle East, Africa, Europe, Asia, Australia",
	),
	EclipseEvent(
		"2034-09-12-solar-annular", "solar", "annular", "2034-09-12T16:18:10Z", 347,
		"أمريكا الجنوبية (تشيلي والأرجنتين وبوليفيا والبرازيل)",
		"South America (Chile, Argentina, Bolivia, Brazil)",
		((-58.0, 15.0, -95.0, -28.0),),
	),
	EclipseEvent(
		"2034-09-28-lunar-partial", "lunar", "partial", "2034-09-28T02:46:24Z", 268,
		"الأمريكتان وأوروبا وأفريقيا وغرب العالم العربي",
		"Americas, Europe, Africa, Western Middle East",
	),
	EclipseEvent(
		"2035-02-22-lunar-penumbral", "lunar", "penumbral", "2035-02-22T09:05:10Z", 244,
		"الأمريكتان والمحيط الهادئ وشرق آسيا وأستراليا",
		"Americas, Pacific, East Asia, Australia",
	),
	EclipseEvent(
		"2035-03-09-solar-annular", "solar", "annular", "2035-03-09T23:04:40Z", 342,
		"نيوزيلندا والمحيط الهادئ والمكسيك وغرب الولايات المتحدة",
		"New Zealand, Pacific, Mexico, Western USA",
		((-50.0, 40.0, 160.0, 180.0), (-45.0, 42.0, -180.0, -95.0)),
	),
	EclipseEvent(
		"2035-08-19-lunar-partial", "lunar", "partial", "2035-08-19T01:11:15Z", 236,
		"أوروبا وأفريقيا والعالم العربي وغرب آسيا والأمريكتان",
		"Europe, Africa, Middle East, Western Asia, Americas",
	),
	EclipseEvent(
		"2035-09-02-solar-total", "solar", "total", "2035-09-02T01:55:30Z", 310,
		"الصين وكوريا واليابان والمحيط الهادئ",
		"China, Korea, Japan, Pacific",
		((8.0, 65.0, 82.0, 180.0),),
	),
	EclipseEvent(
		"2036-02-11-lunar-total", "lunar", "total", "2036-02-11T22:11:36Z", 344,
		"أوروبا وأفريقيا والعالم العربي وآسيا",
		"Europe, Africa, Middle East, Asia",
	),
	EclipseEvent(
		"2036-08-07-lunar-total", "lunar", "total", "2036-08-07T02:51:42Z", 352,
		"الأمريكتان وأوروبا وأفريقيا وغرب العالم العربي",
		"Americas, Europe, Africa, Western Middle East",
	),
	EclipseEvent(
		"2036-08-21-solar-partial", "solar", "partial", "2036-08-21T17:24:50Z", 222,
		"كندا وغرينلاند والقطب الشمالي وغرب أوروبا",
		"Canada, Greenland, Arctic, Western Europe",
		((35.0, 90.0, -125.0, 18.0),),
	),
	EclipseEvent(
		"2037-01-16-solar-partial", "solar", "partial", "2037-01-16T09:47:30Z", 242,
		"أوروبا وشمال أفريقيا والشرق الأوسط وغرب آسيا",
		"Europe, North Africa, Middle East, Western Asia",
		((18.0, 78.0, -15.0, 78.0),),
	),
	EclipseEvent(
		"2037-01-31-lunar-total", "lunar", "total", "2037-01-31T14:00:15Z", 334,
		"آسيا وأستراليا وشرق أوروبا وشرق أفريقيا والعالم العربي",
		"Asia, Australia, Eastern Europe, East Africa, Middle East",
	),
	EclipseEvent(
		"2037-07-13-solar-total", "solar", "total", "2037-07-13T02:39:42Z", 298,
		"أستراليا ونيوزيلندا",
		"Australia, New Zealand",
		((-52.0, -5.0, 108.0, 180.0),),
	),
	EclipseEvent(
		"2037-07-27-lunar-partial", "lunar", "partial", "2037-07-27T04:08:30Z", 262,
		"الأمريكتان وغرب أوروبا وغرب أفريقيا",
		"Americas, Western Europe, Western Africa",
	),
	EclipseEvent(
		"2038-01-05-solar-annular", "solar", "annular", "2038-01-05T13:46:20Z", 348,
		"الكاريبي وغرب وشمال أفريقيا وجنوب أوروبا وشرق الأمريكتين",
		"Caribbean, West & North Africa, Southern Europe, Eastern Americas",
		((-5.0, 48.0, -90.0, 32.0),),
	),
	EclipseEvent(
		"2038-01-21-lunar-penumbral", "lunar", "penumbral", "2038-01-21T03:48:45Z", 244,
		"الأمريكتان وأوروبا وأفريقيا وغرب الشرق الأوسط",
		"Americas, Europe, Africa, Western Middle East",
	),
	EclipseEvent(
		"2038-06-17-lunar-penumbral", "lunar", "penumbral", "2038-06-17T02:43:15Z", 185,
		"الأمريكتان وأوروبا وأفريقيا",
		"Americas, Europe, Africa",
	),
	EclipseEvent(
		"2038-07-02-solar-annular", "solar", "annular", "2038-07-02T13:31:55Z", 356,
		"شمال أمريكا الجنوبية والمغرب العربي والسودان والقرن الأفريقي وشبه الجزيرة العربية وجنوب أوروبا",
		"Northern South America, North/East Africa, Sudan, Horn of Africa, Arabian Peninsula, Southern Europe",
		((-12.0, 45.0, -82.0, 56.0),),
	),
	EclipseEvent(
		"2038-12-11-lunar-penumbral", "lunar", "penumbral", "2038-12-11T17:44:25Z", 264,
		"العالم العربي وأوروبا وأفريقيا وآسيا وأستراليا",
		"Middle East, Europe, Africa, Asia, Australia",
	),
	EclipseEvent(
		"2038-12-26-solar-total", "solar", "total", "2038-12-26T00:59:10Z", 308,
		"أستراليا ونيوزيلندا وجنوب المحيط الهادئ",
		"Australia, New Zealand, South Pacific",
		((-58.0, -8.0, 110.0, 180.0),),
	),
	EclipseEvent(
		"2039-06-06-lunar-partial", "lunar", "partial", "2039-06-06T18:52:40Z", 278,
		"العالم العربي وأفريقيا وأوروبا وآسيا وأستراليا",
		"Middle East, Africa, Europe, Asia, Australia",
	),
	EclipseEvent(
		"2039-06-21-solar-annular", "solar", "annular", "2039-06-21T17:11:35Z", 318,
		"ألاسكا وكندا والقطب الشمالي والدول الإسكندنافية وأوروبا وشمال روسيا",
		"Alaska, Canada, Arctic, Scandinavia, Europe, Northern Russia",
		((32.0, 90.0, -165.0, 65.0),),
	),
	EclipseEvent(
		"2039-11-30-lunar-partial", "lunar", "partial", "2039-11-30T16:55:15Z", 292,
		"آسيا وأستراليا والعالم العربي وأوروبا وأفريقيا",
		"Asia, Australia, Middle East, Europe, Africa",
	),
	EclipseEvent(
		"2040-05-11-solar-partial", "solar", "partial", "2040-05-11T03:42:30Z", 220,
		"أستراليا ونيوزيلندا والقارة القطبية الجنوبية",
		"Australia, New Zealand, Antarctica",
		((-85.0, -12.0, 112.0, 180.0),),
	),
	EclipseEvent(
		"2040-05-26-lunar-total", "lunar", "total", "2040-05-26T11:45:10Z", 332,
		"المحيط الهادئ وأستراليا وشرق آسيا وغرب الأمريكتين",
		"Pacific, Australia, East Asia, Western Americas",
	),
	EclipseEvent(
		"2040-11-04-solar-partial", "solar", "partial", "2040-11-04T08:01:20Z", 228,
		"أمريكا الشمالية والوسطى والكاريبي",
		"North & Central America, Caribbean",
		((10.0, 78.0, -135.0, -52.0),),
	),
	EclipseEvent(
		"2040-11-18-lunar-total", "lunar", "total", "2040-11-18T19:03:25Z", 342,
		"العالم العربي وأوروبا وأفريقيا وآسيا وأستراليا وشرق الأمريكتين",
		"Middle East, Europe, Africa, Asia, Australia, Eastern Americas",
	),
)


def _eclipse_type_labels(category: str, eclipse_type: str) -> Tuple[str, str]:
	if category == "solar":
		mapping = {
			"total": ("كسوف شمس كلي", "Total Solar Eclipse"),
			"annular": ("كسوف شمس حلقي", "Annular Solar Eclipse"),
			"hybrid": ("كسوف شمس هجين (حلقي/كلي)", "Hybrid Solar Eclipse"),
			"partial": ("كسوف شمس جزئي", "Partial Solar Eclipse"),
		}
		return mapping.get(eclipse_type, ("كسوف شمس", "Solar Eclipse"))
	mapping_l = {
		"total": ("خسوف قمر كلي", "Total Lunar Eclipse"),
		"partial": ("خسوف قمر جزئي", "Partial Lunar Eclipse"),
		"penumbral": ("خسوف قمر شبه ظل", "Penumbral Lunar Eclipse"),
	}
	return mapping_l.get(eclipse_type, ("خسوف قمر", "Lunar Eclipse"))


def _convert_utc_to_city_local(
	dt_utc: datetime,
	timezone_name: str = "UTC",
	utc_offset_seconds: Optional[int] = None,
	longitude: float = 0.0,
) -> Tuple[datetime, str]:
	"""Converts `dt_utc` to the city's local time using IANA `ZoneInfo`, `utc_offset_seconds`, or longitude fallback."""
	tz_clean = (timezone_name or "").strip()
	if ZoneInfo is not None and tz_clean and tz_clean.lower() not in ("auto", "utc"):
		try:
			loc_dt = dt_utc.astimezone(ZoneInfo(tz_clean))
			off = loc_dt.utcoffset()
			if off is not None:
				tot_m = int(off.total_seconds() // 60)
				sign = "+" if tot_m >= 0 else "-"
				am = abs(tot_m)
				tz_tag = f"UTC{sign}{am // 60:02d}:{am % 60:02d}"
			else:
				tz_tag = tz_clean
			return loc_dt, f"{loc_dt.strftime('%Y-%m-%d %H:%M')} ({tz_tag})"
		except Exception:
			pass

	if utc_offset_seconds is not None:
		tz_fixed = dt_timezone(timedelta(seconds=int(utc_offset_seconds)))
		loc_dt = dt_utc.astimezone(tz_fixed)
		tot_m = int(utc_offset_seconds) // 60
		sign = "+" if tot_m >= 0 else "-"
		am = abs(tot_m)
		return loc_dt, f"{loc_dt.strftime('%Y-%m-%d %H:%M')} (UTC{sign}{am // 60:02d}:{am % 60:02d})"

	if tz_clean.lower() == "utc":
		return dt_utc, f"{dt_utc.strftime('%Y-%m-%d %H:%M')} (UTC)"

	approx_hours = int(round(float(longitude) / 15.0))
	tz_approx = dt_timezone(timedelta(hours=approx_hours))
	loc_dt = dt_utc.astimezone(tz_approx)
	sign = "+" if approx_hours >= 0 else "-"
	return loc_dt, f"{loc_dt.strftime('%Y-%m-%d %H:%M')} (~UTC{sign}{abs(approx_hours):02d}:00)"


def evaluate_eclipse_visibility(
	event: EclipseEvent,
	latitude: float,
	longitude: float,
	timezone_name: str = "UTC",
	utc_offset_seconds: Optional[int] = None,
) -> EclipseVisibilityResult:
	"""Evaluates whether `event` is visible from `(latitude, longitude)` and formats local timings."""
	peak_dt = event.peak_utc
	half_dur = timedelta(minutes=max(30, event.duration_minutes // 2))
	start_dt = peak_dt - half_dur
	end_dt = peak_dt + half_dur

	loc_dt, peak_local_str = _convert_utc_to_city_local(
		peak_dt,
		timezone_name=timezone_name,
		utc_offset_seconds=utc_offset_seconds,
		longitude=longitude,
	)
	peak_utc_str = peak_dt.strftime("%Y-%m-%d %H:%M UTC")
	hijri = gregorian_to_hijri(loc_dt.date())
	h_ar = format_hijri_date(hijri, "ar", include_note=False)
	h_en = format_hijri_date(hijri, "en", include_note=False)
	t_ar, t_en = _eclipse_type_labels(event.category, event.eclipse_type)

	if event.category == "lunar":
		alt_peak = compute_lunar_altitude_deg(peak_dt, latitude, longitude)
		alt_start = compute_lunar_altitude_deg(start_dt, latitude, longitude)
		alt_end = compute_lunar_altitude_deg(end_dt, latitude, longitude)
		if alt_peak > -0.5:
			vis = True
			v_mode = "full_peak"
			note_ar = f"مرئي بوضوح في مدينتك وقت الذروة (ارتفاع القمر فوق الأفق {max(0.5, alt_peak):.0f}°)."
			note_en = f"Clearly visible from your location at peak eclipse (Moon altitude {max(0.5, alt_peak):.0f}° above horizon)."
		elif alt_start > -0.5 or alt_end > -0.5:
			vis = True
			v_mode = "partial_horizon"
			phase_word_ar = "غروب القمر" if alt_start > alt_end else "شروق القمر"
			phase_word_en = "moonset" if alt_start > alt_end else "moonrise"
			note_ar = f"مرئي جزئيًا في مدينتك قبيل {phase_word_ar} (بعض مراحل الخسوف تقع والقمر فوق الأفق)."
			note_en = f"Partially visible from your location around {phase_word_en} (part of the eclipse occurs while the Moon is above the horizon)."
		else:
			vis = False
			v_mode = "not_visible"
			note_ar = "غير مرئي في مدينتك (القمر تحت الأفق طوال فترة الخسوف)."
			note_en = "Not visible from your location (Moon remains below the horizon during the eclipse)."
		body_alt = alt_peak
	else:
		alt_peak = compute_solar_altitude_deg(peak_dt, latitude, longitude)
		alt_start = compute_solar_altitude_deg(start_dt, latitude, longitude)
		alt_end = compute_solar_altitude_deg(end_dt, latitude, longitude)
		in_box = any(
			(lat_min <= latitude <= lat_max) and (lon_min <= longitude <= lon_max)
			for (lat_min, lat_max, lon_min, lon_max) in event.visibility_boxes
		)
		if in_box and (alt_peak > -0.5 or alt_start > 1.0 or alt_end > 1.0):
			vis = True
			v_mode = "full_peak" if alt_peak > 0.0 else "partial_horizon"
			note_ar = (
				f"مرئي من نطاق منطقتك (ارتفاع الشمس وقت الذروة {max(0.0, alt_peak):.0f}°) — يُحذر بشدة من النظر للشمس دون نظارات كسوف معتمدة."
			)
			note_en = (
				f"Visible from your geographic region (Sun altitude {max(0.0, alt_peak):.0f}° at peak) — always use certified solar eclipse eyewear."
			)
		else:
			vis = False
			v_mode = "not_visible"
			note_ar = "خارج نطاق الرؤية الجغرافي لمدينتك."
			note_en = "Outside the geographic visibility path for your city."
		body_alt = alt_peak

	return EclipseVisibilityResult(
		event=event,
		is_visible_locally=vis,
		visibility_mode=v_mode,
		peak_local_str=peak_local_str,
		peak_utc_str=peak_utc_str,
		hijri_date_ar=h_ar,
		hijri_date_en=h_en,
		type_label_ar=t_ar,
		type_label_en=t_en,
		visibility_note_ar=note_ar,
		visibility_note_en=note_en,
		body_altitude_at_peak_deg=body_alt,
	)


def find_upcoming_eclipses(
	latitude: float,
	longitude: float,
	after_utc: Optional[datetime] = None,
	timezone_name: str = "UTC",
	utc_offset_seconds: Optional[int] = None,
) -> Tuple[Optional[EclipseVisibilityResult], Optional[EclipseVisibilityResult]]:
	"""Returns `(next_local_visible_eclipse, next_global_eclipse)` occurring after `after_utc`."""
	ref_dt = after_utc or datetime.now(dt_timezone.utc)
	if ref_dt.tzinfo is None:
		ref_dt = ref_dt.replace(tzinfo=dt_timezone.utc)

	next_local: Optional[EclipseVisibilityResult] = None
	next_global: Optional[EclipseVisibilityResult] = None

	for ev in ECLIPSE_CATALOG_2025_2040:
		# Keep an eclipse listed until its end contact has passed
		end_dt = ev.peak_utc + timedelta(minutes=max(30, ev.duration_minutes // 2))
		if end_dt < ref_dt:
			continue
		evaluated = evaluate_eclipse_visibility(
			ev,
			latitude=latitude,
			longitude=longitude,
			timezone_name=timezone_name,
			utc_offset_seconds=utc_offset_seconds,
		)
		if next_global is None:
			next_global = evaluated
		if evaluated.is_visible_locally and next_local is None:
			next_local = evaluated
		if next_global is not None and next_local is not None:
			# If next_global IS next_local, find the next distinct global eclipse so user gets two rich entries
			if next_global.event.id == next_local.event.id:
				next_global = None
				continue
			break

	if next_global is None:
		next_global = next_local
	return next_local, next_global


def find_imminent_visible_eclipses(
	latitude: float,
	longitude: float,
	now_utc: Optional[datetime] = None,
	horizon_hours: float = 48.0,
	timezone_name: str = "UTC",
	utc_offset_seconds: Optional[int] = None,
) -> List[EclipseVisibilityResult]:
	"""Returns any locally visible solar/lunar eclipses peaking within `(0, horizon_hours]` of `now_utc`."""
	ref_dt = now_utc or datetime.now(dt_timezone.utc)
	if ref_dt.tzinfo is None:
		ref_dt = ref_dt.replace(tzinfo=dt_timezone.utc)
	max_delta = timedelta(hours=max(1.0, float(horizon_hours)))

	matches: List[EclipseVisibilityResult] = []
	for ev in ECLIPSE_CATALOG_2025_2040:
		delta = ev.peak_utc - ref_dt
		if timedelta(minutes=-45) <= delta <= max_delta:
			res = evaluate_eclipse_visibility(
				ev,
				latitude=latitude,
				longitude=longitude,
				timezone_name=timezone_name,
				utc_offset_seconds=utc_offset_seconds,
			)
			if res.is_visible_locally:
				matches.append(res)
	return matches


def _extract_hm(iso_str: str) -> str:
	"""Extracts `'HH:MM'` from ISO timestamps like `'2026-12-14T06:30'` or `'2026-12-14 06:30'`."""
	s = (iso_str or "").strip()
	if "T" in s:
		s = s.split("T", 1)[1]
	elif " " in s:
		s = s.split(" ", 1)[1]
	if len(s) >= 5 and s[2] == ":":
		return s[:5]
	return _short_time(iso_str)


def _parse_iso_minutes_of_day(iso_str: str) -> Optional[int]:
	hm = _extract_hm(iso_str)
	if len(hm) == 5 and hm[2] == ":":
		try:
			return int(hm[:2]) * 60 + int(hm[3:5])
		except ValueError:
			return None
	return None


def _minutes_to_hm(total_min: int) -> str:
	m = total_min % (24 * 60)
	return f"{m // 60:02d}:{m % 60:02d}"


def compute_sun_daylight(report: ForecastReport) -> SunDaylightInfo:
	"""Extracts sunrise, sunset, solar noon, and daylight duration from `report.daily`."""
	if not report.daily:
		return SunDaylightInfo(
			sunrise_hm="--:--",
			sunset_hm="--:--",
			solar_noon_hm="--:--",
			daylight_minutes=None,
			daylight_change_tomorrow_min=None,
		)

	d0 = report.daily[0]
	sr_m = _parse_iso_minutes_of_day(d0.sunrise)
	ss_m = _parse_iso_minutes_of_day(d0.sunset)
	sr_hm = _extract_hm(d0.sunrise) if d0.sunrise else "--:--"
	ss_hm = _extract_hm(d0.sunset) if d0.sunset else "--:--"

	day_min: Optional[int] = None
	noon_hm = "--:--"
	if sr_m is not None and ss_m is not None and ss_m > sr_m:
		day_min = ss_m - sr_m
		noon_hm = _minutes_to_hm((sr_m + ss_m) // 2)

	diff_tom: Optional[int] = None
	if day_min is not None and len(report.daily) >= 2:
		d1 = report.daily[1]
		sr1 = _parse_iso_minutes_of_day(d1.sunrise)
		ss1 = _parse_iso_minutes_of_day(d1.sunset)
		if sr1 is not None and ss1 is not None and ss1 > sr1:
			diff_tom = (ss1 - sr1) - day_min

	return SunDaylightInfo(
		sunrise_hm=sr_hm,
		sunset_hm=ss_hm,
		solar_noon_hm=noon_hm,
		daylight_minutes=day_min,
		daylight_change_tomorrow_min=diff_tom,
	)


def compute_night_sky_score(
	hourly: Sequence[HourlyForecastPoint],
	moon_illumination_pct: float,
	fallback_cloud_pct: Optional[float] = None,
	fallback_visibility_m: Optional[float] = None,
	fallback_humidity_pct: Optional[float] = None,
) -> NightSkyAssessment:
	"""Computes a 0–100 Night-Sky Observing Score from evening/night clouds, visibility, humidity & moonlight."""
	night_pts = [hp for hp in hourly[:30] if hp.is_day is False]
	if not night_pts:
		for hp in hourly[:30]:
			m = _parse_iso_minutes_of_day(hp.time)
			if m is not None and (m >= 19 * 60 or m < 5 * 60):
				night_pts.append(hp)

	clouds = [hp.cloud_cover_pct for hp in night_pts if hp.cloud_cover_pct is not None]
	vis_list = [hp.visibility_m for hp in night_pts if hp.visibility_m is not None]
	hum_list = [hp.humidity_pct for hp in night_pts if hp.humidity_pct is not None]
	precip_list = [hp.precipitation_mm for hp in night_pts if hp.precipitation_mm is not None]

	mean_cloud = (sum(clouds) / len(clouds)) if clouds else float(fallback_cloud_pct if fallback_cloud_pct is not None else 35.0)
	min_cloud = min(clouds) if clouds else mean_cloud
	mean_vis = (sum(vis_list) / len(vis_list)) if vis_list else fallback_visibility_m
	mean_hum = (sum(hum_list) / len(hum_list)) if hum_list else fallback_humidity_pct
	total_night_precip = sum(precip_list) if precip_list else 0.0

	best_time = ""
	if night_pts:
		best_hp = min(
			night_pts,
			key=lambda hp: (
				float(hp.cloud_cover_pct if hp.cloud_cover_pct is not None else 50.0),
				float(hp.humidity_pct if hp.humidity_pct is not None else 50.0),
			),
		)
		best_time = _extract_hm(best_hp.time)

	score_f = 100.0
	score_f -= 0.65 * max(0.0, min(100.0, mean_cloud))

	if mean_vis is not None:
		if mean_vis < 3000.0:
			score_f -= 16.0
		elif mean_vis < 8000.0:
			score_f -= 10.0
		elif mean_vis < 15000.0:
			score_f -= 4.0

	if mean_hum is not None and mean_hum > 70.0:
		score_f -= min(8.0, (mean_hum - 70.0) * 0.27)

	score_f -= 0.14 * max(0.0, min(100.0, moon_illumination_pct))

	if total_night_precip >= 0.3:
		score_f -= 25.0

	score = max(0, min(100, int(round(score_f))))

	if score >= 80:
		r_ar, r_en = "ممتازة جدًا للرصد الفلكي والتصوير الليلي", "Excellent for Stargazing & Astrophotography"
		rec_ar = "سماء صافية وشفافية جوية عالية جدًا؛ ليلة مثالية لرصد السدم والمجرات الخافتة وتصوير درب التبانة."
		rec_en = "Crisp, transparent night sky—ideal conditions for deep-sky nebulae, galaxies, and Milky Way astrophotography."
	elif score >= 62:
		r_ar, r_en = "جيدة لرصد النجوم والكواكب", "Good for Stargazing & Planetary Observing"
		if moon_illumination_pct >= 65.0 and mean_cloud < 25.0:
			rec_ar = "السماء صافية لكن سطوع القمر المرتفع يخفّض تباين المجرات الخافتة؛ ليلة ممتازة جدًا لرصد فوهات القمر والكواكب اللامعة والتجمعات النجمية."
			rec_en = "Skies are clear though bright moonlight washes out faint nebulae; superb night for lunar craters, planets, and bright star clusters."
		else:
			rec_ar = "ظروف مناسبة للرصد البصري والتصوير الليلي خاصةً خلال نافذة الصفاء الأفضل."
			rec_en = "Favorable conditions for visual stargazing and night photography, especially around the clearest window."
	elif score >= 40:
		r_ar, r_en = "متوسطة / محدودة بسحب عابرة أو عوالق", "Fair / Partially Obstructed"
		rec_ar = "تتخلل السماء سحب جزئية أو رطوبة/عوالق؛ يُنصح بالاكتفاء برصد القمر والكواكب اللامعة بين فجوات السحب."
		rec_en = "Partial cloudiness or atmospheric haze expected; stick to bright planets and the Moon through cloud breaks."
	else:
		r_ar, r_en = "ضعيفة وغير ملائمة للرصد الفلكي", "Poor / Unfavorable for Astronomy"
		rec_ar = "كثافة الغطاء السحابي أو تدني الرؤية/الهطول تحجب الرصد الفلكي الليلة؛ يُفضّل تأجيل جلسات التصوير الليلي."
		rec_en = "Heavy cloud cover, precipitation, or poor visibility obstructs astronomical observing tonight."

	return NightSkyAssessment(
		score_out_of_100=score,
		rating_ar=r_ar,
		rating_en=r_en,
		mean_night_cloud_pct=round(mean_cloud, 1),
		min_night_cloud_pct=round(min_cloud, 1),
		best_window_time=best_time,
		mean_night_humidity_pct=round(mean_hum, 1) if mean_hum is not None else None,
		mean_night_visibility_m=round(mean_vis, 0) if mean_vis is not None else None,
		recommendation_ar=rec_ar,
		recommendation_en=rec_en,
	)


def _parse_report_utc_instant(report: ForecastReport) -> datetime:
	raw_ts = (report.fetched_at or report.current.time or "").strip()
	if raw_ts:
		try:
			clean = raw_ts.rstrip("Z")
			dt = datetime.fromisoformat(clean)
			return dt.replace(tzinfo=dt_timezone.utc) if dt.tzinfo is None else dt.astimezone(dt_timezone.utc)
		except Exception:
			pass
	return datetime.now(dt_timezone.utc)


# Simplified J2000.0 Keplerian mean orbital elements (Meeus / JPL low-precision) for bright planets:
# (key, name_ar, name_en, a_AU, e, L0_deg, n_deg_per_day, varpi_deg)
_PLANET_ELEMENTS: Tuple[Tuple[str, str, str, float, float, float, float, float], ...] = (
	("venus", "الزهرة", "Venus", 0.723332, 0.006773, 181.9798, 1.60213034, 131.5637),
	("mars", "المريخ", "Mars", 1.523679, 0.093405, 355.4330, 0.52403295, 336.0602),
	("jupiter", "المشتري", "Jupiter", 5.202603, 0.048498, 34.3515, 0.08309121, 14.3312),
	("saturn", "زحل", "Saturn", 9.554909, 0.055546, 50.0774, 0.03345965, 93.0572),
)

# Built-in major annual meteor showers: (key, name_ar, name_en, peak_month, peak_day, zhr)
ANNUAL_METEOR_SHOWERS: Tuple[Tuple[str, str, str, int, int, int], ...] = (
	("quadrantids", "زخة شهب الرباعيات (Quadrantids)", "Quadrantids", 1, 3, 120),
	("lyrids", "زخة شهب القيثاريات (Lyrids)", "Lyrids", 4, 22, 18),
	("eta_aquariids", "زخة شهب إيتا الدلويات (Eta Aquariids)", "Eta Aquariids", 5, 6, 50),
	("perseids", "زخة شهب البرشاويات (Perseids)", "Perseids", 8, 12, 100),
	("orionids", "زخة شهب الجباريات (Orionids)", "Orionids", 10, 21, 20),
	("leonids", "زخة شهب الأسديات (Leonids)", "Leonids", 11, 17, 15),
	("geminids", "زخة شهب التوأميات (Geminids)", "Geminids", 12, 14, 120),
)


def _heliocentric_xy(a: float, e: float, l0_deg: float, n_deg: float, varpi_deg: float, d_j2000: float) -> Tuple[float, float]:
	mean_lon = (l0_deg + n_deg * d_j2000) % 360.0
	m_rad = math.radians((mean_lon - varpi_deg) % 360.0)
	# 2nd-order equation of center
	nu = m_rad + (2.0 * e - 0.25 * (e ** 3)) * math.sin(m_rad) + 1.25 * (e ** 2) * math.sin(2.0 * m_rad)
	r = a * (1.0 - e * e) / (1.0 + e * math.cos(nu))
	lon_rad = nu + math.radians(varpi_deg)
	return r * math.cos(lon_rad), r * math.sin(lon_rad)


def compute_visible_planets(
	dt_utc: Optional[datetime] = None,
	latitude: float = 0.0,
	longitude: float = 0.0,
) -> List[PlanetVisibility]:
	"""Computes tonight's visibility (evening/morning/all-night/near-sun) for Venus, Mars, Jupiter, Saturn."""
	instant = dt_utc or datetime.now(dt_timezone.utc)
	jd = datetime_to_julian_day(instant)
	d = jd - 2451545.0
	# Earth heliocentric position (J2000)
	ex, ey = _heliocentric_xy(1.000001, 0.016709, 100.4664, 0.98560910, 102.9373, d)
	sun_lon = math.degrees(math.atan2(-ey, -ex)) % 360.0

	results: List[PlanetVisibility] = []
	for key, name_ar, name_en, a, e, l0, n_deg, varpi in _PLANET_ELEMENTS:
		px, py = _heliocentric_xy(a, e, l0, n_deg, varpi, d)
		geo_lon = math.degrees(math.atan2(py - ey, px - ex)) % 360.0
		# Signed elongation: positive = east of Sun (evening sky), negative = west of Sun (morning sky)
		elong = ((geo_lon - sun_lon + 180.0) % 360.0) - 180.0
		abs_el = abs(elong)
		if abs_el < 15.0:
			code = "near_sun"
			vis_ar = "قريب من الشمس (غير مرئي حاليًا)"
			vis_en = "Near the Sun (not currently visible)"
		elif abs_el >= 135.0:
			code = "all_night"
			vis_ar = "مرئي معظم الليل (قرب التقابل — ممتاز للرصد)"
			vis_en = "Visible most of the night (near opposition — prime viewing)"
		elif elong > 0.0:
			code = "evening"
			vis_ar = f"مرئي مساءً بعد الغروب في الأفق الغربي (استطالة {abs_el:.0f}° شرق الشمس)"
			vis_en = f"Visible in the evening after sunset in the western sky ({abs_el:.0f}° east of Sun)"
		else:
			code = "morning"
			vis_ar = f"مرئي فجرًا قبل الشروق في الأفق الشرقي (استطالة {abs_el:.0f}° غرب الشمس)"
			vis_en = f"Visible before dawn in the eastern sky ({abs_el:.0f}° west of Sun)"

		results.append(
			PlanetVisibility(
				key=key,
				name_ar=name_ar,
				name_en=name_en,
				elongation_deg=round(elong, 1),
				visibility_code=code,
				visibility_ar=vis_ar,
				visibility_en=vis_en,
			)
		)
	return results


def find_next_meteor_shower(after_date: Optional[dt_date] = None) -> MeteorShowerInfo:
	"""Returns the next upcoming major annual meteor shower with peak date and lunar illumination impact."""
	ref = after_date or datetime.now(dt_timezone.utc).date()
	best_cand: Optional[Tuple[int, dt_date, Tuple[str, str, str, int, int, int]]] = None
	for item in ANNUAL_METEOR_SHOWERS:
		_k, _ar, _en, mo, dy, _zhr = item
		for yr in (ref.year, ref.year + 1):
			cand_dt = dt_date(yr, mo, dy)
			delta = (cand_dt - ref).days
			if delta >= 0:
				if best_cand is None or delta < best_cand[0]:
					best_cand = (delta, cand_dt, item)
				break
	assert best_cand is not None
	days_left, peak_dt, (key, name_ar, name_en, _mo, _dy, zhr) = best_cand
	peak_instant = datetime(peak_dt.year, peak_dt.month, peak_dt.day, 23, 0, tzinfo=dt_timezone.utc)
	moon_at_peak = compute_moon_ephemeris(peak_instant)
	ill = moon_at_peak.illumination_pct
	if ill <= 25.0:
		imp_ar = f"ممتازة للرصد (إضاءة القمر {ill:.0f}% فقط — سماء مظلمة)"
		imp_en = f"Excellent viewing ({ill:.0f}% Moon illumination — dark skies)"
	elif ill <= 60.0:
		imp_ar = f"متوسطة (إضاءة القمر {ill:.0f}% قد تحجب الشهب الخافتة)"
		imp_en = f"Moderate viewing ({ill:.0f}% Moon illumination may wash out fainter meteors)"
	else:
		imp_ar = f"متأثرة بضوء القمر الساطع (إضاءة القمر {ill:.0f}% — تُرى الشهب اللامعة فقط)"
		imp_en = f"Affected by bright moonlight ({ill:.0f}% Moon illumination — brightest meteors only)"

	return MeteorShowerInfo(
		key=key,
		name_ar=name_ar,
		name_en=name_en,
		peak_date=peak_dt.isoformat(),
		days_until_peak=days_left,
		zhr=zhr,
		moon_illumination_at_peak_pct=ill,
		moon_impact_ar=imp_ar,
		moon_impact_en=imp_en,
	)


def build_astronomy_report(
	report: ForecastReport,
	reference_utc: Optional[datetime] = None,
	space_weather: Optional[Any] = None,
	prayer_method: str = "egypt",
	prayer_asr_madhhab: str = "standard",
	iss_position: Optional[Any] = None,
) -> AstronomyReport:
	"""Builds the complete `AstronomyReport` (including Hijri date, lunar distance, eclipses, planets, meteors, space weather)."""
	dt_utc = reference_utc or _parse_report_utc_instant(report)
	local_dt = extract_report_local_date(report)
	hijri = gregorian_to_hijri(local_dt)
	moon = compute_moon_ephemeris(dt_utc)
	sun = compute_sun_daylight(report)
	night_sky = compute_night_sky_score(
		hourly=report.hourly,
		moon_illumination_pct=moon.illumination_pct,
		fallback_cloud_pct=report.current.cloud_cover_pct,
		fallback_visibility_m=report.current.visibility_m,
		fallback_humidity_pct=report.current.humidity_pct,
	)
	next_local_ec, next_global_ec = find_upcoming_eclipses(
		latitude=report.latitude,
		longitude=report.longitude,
		after_utc=dt_utc,
		timezone_name=report.timezone,
		utc_offset_seconds=report.utc_offset_seconds,
	)
	planets = compute_visible_planets(dt_utc=dt_utc, latitude=report.latitude, longitude=report.longitude)
	meteor_shower = find_next_meteor_shower(after_date=local_dt)
	prayer_tw = None
	try:
		from .prayer_twilight import calculate_prayer_and_twilight

		prayer_tw = calculate_prayer_and_twilight(
			location_name=report.location_name,
			latitude=report.latitude,
			longitude=report.longitude,
			target_date=local_dt,
			utc_offset_seconds=report.utc_offset_seconds,
			method_id=prayer_method,
			asr_madhhab=prayer_asr_madhhab,
		)
	except Exception:
		prayer_tw = None

	upcoming: List[Tuple[str, str, str, str, float]] = []
	for dp in report.daily[:7]:
		if not dp.date:
			continue
		try:
			d_dt = datetime.fromisoformat(f"{dp.date}T20:00:00").replace(tzinfo=dt_timezone.utc)
		except Exception:
			d_dt = dt_utc
		m_day = compute_moon_ephemeris(d_dt)
		upcoming.append(
			(
				dp.date,
				_extract_hm(dp.sunrise) if dp.sunrise else "--:--",
				_extract_hm(dp.sunset) if dp.sunset else "--:--",
				f"{m_day.phase_name_ar}||{m_day.phase_name_en}",
				m_day.illumination_pct,
			)
		)

	obs_date = local_dt.isoformat()
	return AstronomyReport(
		location_name=report.location_name,
		observation_date=obs_date,
		hijri=hijri,
		moon=moon,
		sun=sun,
		night_sky=night_sky,
		next_local_eclipse=next_local_ec,
		next_global_eclipse=next_global_ec,
		upcoming_days=upcoming,
		visible_planets=planets,
		next_meteor_shower=meteor_shower,
		space_weather=space_weather,
		prayer_twilight=prayer_tw,
		iss_position=iss_position,
	)


def _format_daylight_duration(minutes: Optional[int], lang: str) -> str:
	if minutes is None or minutes <= 0:
		return "غير متاح" if lang == "ar" else "N/A"
	hrs = minutes // 60
	mins = minutes % 60
	if lang == "ar":
		return f"{hrs} ساعة و{mins} دقيقة"
	return f"{hrs}h {mins}m"


def _format_duration_hm(minutes: int, lang: str) -> str:
	hrs = minutes // 60
	mins = minutes % 60
	if lang == "ar":
		return f"{hrs} ساعة و{mins} دقيقة" if hrs > 0 else f"{mins} دقيقة"
	return f"{hrs}h {mins}m" if hrs > 0 else f"{mins}m"


def _format_eclipse_lines(ec: EclipseVisibilityResult, lang: str) -> List[str]:
	ev = ec.event
	dur = _format_duration_hm(ev.duration_minutes, lang)
	if lang == "ar":
		return [
			f"النوع: {ec.type_label_ar}",
			f"وقت الذروة بالتوقيت المحلي للمدينة: {ec.peak_local_str} (الموافق {ec.peak_utc_str})",
			f"التاريخ الهجري الموافق: {ec.hijri_date_ar}",
			f"إجمالي مدة الظاهرة: {dur}",
			f"حالة الرؤية في مدينتك: {ec.visibility_note_ar}",
			f"نطاق الرؤية العالمي: {ev.region_ar}",
		]
	return [
		f"Eclipse Type: {ec.type_label_en}",
		f"Greatest Eclipse (City Local Time): {ec.peak_local_str} ({ec.peak_utc_str})",
		f"Corresponding Hijri Date: {ec.hijri_date_en}",
		f"Total Duration: {dur}",
		f"Local Visibility: {ec.visibility_note_en}",
		f"Global Visibility Footprint: {ev.region_en}",
	]


def format_astronomy_report_text(
	astro: AstronomyReport,
	lang_preference: str = "auto",
) -> str:
	_tr, lang = get_translator(lang_preference)
	title = (
		f"تقرير الرصد الفلكي والقمر والتاريخ الهجري والخسوف والكسوف - {astro.location_name}"
		if lang == "ar"
		else f"Astronomy, Moon Distance, Hijri Date & Eclipses Report - {astro.location_name}"
	)
	m = astro.moon
	s = astro.sun
	ns = astro.night_sky
	day_len = _format_daylight_duration(s.daylight_minutes, lang)
	dist_fmt = f"{int(round(m.distance_km)):,}"

	if lang == "ar":
		lines = [
			f"=== {title} ({astro.observation_date}) ===",
			f"التاريخ الهجري: {format_hijri_date(astro.hijri, 'ar', include_note=False)}",
			HIJRI_SIGHTING_NOTE_AR,
			"",
			"--- طور القمر وبُعده الحي عن الأرض ---",
			f"طور القمر الليلة: {m.phase_name_ar}",
			f"نسبة إضاءة القمر: {m.illumination_pct:.1f}%",
			f"العمر القمري: {m.lunar_age_days:.1f} يومًا (من أصل 29.5 يومًا)",
			f"بُعد القمر عن الأرض الآن: {dist_fmt} كم — {m.distance_status_ar}",
			"",
			"--- الشمس وساعات النهار ---",
			f"شروق الشمس: {s.sunrise_hm} | الظهر الشمسي: {s.solar_noon_hm} | غروب الشمس: {s.sunset_hm}",
			f"طول النهار: {day_len}",
			"",
			"--- مؤشر جودة الرصد الفلكي والسماء الليلية ---",
			f"التقييم الليلي: {ns.score_out_of_100} من 100 ({ns.rating_ar})",
			f"متوسط الغطاء السحابي ليلاً: {ns.mean_night_cloud_pct:.0f}% (أدنى تغطية {ns.min_night_cloud_pct:.0f}%)",
		]
		if ns.best_window_time:
			lines.append(f"أفضل وقت مقترح للرصد الليلة: حوالي الساعة {ns.best_window_time}")
		lines.append(f"التوصية الفلكية: {ns.recommendation_ar}")
		lines.append("")
		lines.append("--- رصد الخسوف والكسوف المرتقب (2025–2040) ---")
		if astro.next_local_eclipse is not None:
			lines.append("* أقرب خسوف أو كسوف مرئي في مدينتك:")
			for ln in _format_eclipse_lines(astro.next_local_eclipse, "ar"):
				lines.append(f"  - {ln}")
		else:
			lines.append("* لا يوجد خسوف أو كسوف مرئي محليًا ضمن الفترة المتبقية من السجل.")
		if astro.next_global_eclipse is not None and (
			astro.next_local_eclipse is None
			or astro.next_global_eclipse.event.id != astro.next_local_eclipse.event.id
		):
			lines.append("* أقرب ظاهرة خسوف أو كسوف عالميًا:")
			for ln in _format_eclipse_lines(astro.next_global_eclipse, "ar"):
				lines.append(f"  - {ln}")
		if astro.space_weather is not None:
			try:
				from .space_weather import format_space_weather_lines
				lines.append("")
				lines.append("--- طقس الفضاء والعواصف الشمسية (NOAA SWPC) ---")
				lines.extend(format_space_weather_lines(astro.space_weather, "ar"))
			except Exception:
				pass
		if astro.visible_planets:
			lines.append("")
			lines.append("--- الكواكب اللامعة المرئية الليلة ---")
			for pl in astro.visible_planets:
				lines.append(f"* {pl.name_ar}: {pl.visibility_ar}")
		if astro.next_meteor_shower is not None:
			ms = astro.next_meteor_shower
			lines.append("")
			lines.append("--- أقرب زخة شهب سنوية قادمة ---")
			lines.append(f"* {ms.name_ar}: الذروة بتاريخ {ms.peak_date} (بعد {ms.days_until_peak} يومًا، ~{ms.zhr} شهاب/ساعة) — {ms.moon_impact_ar}")
		return "\n".join(lines).strip()

	lines_en = [
		f"=== {title} ({astro.observation_date}) ===",
		f"Hijri Date: {format_hijri_date(astro.hijri, 'en', include_note=False)}",
		HIJRI_SIGHTING_NOTE_EN,
		"",
		"--- Lunar Phase & Live Earth-Moon Distance ---",
		f"Moon Phase Tonight: {m.phase_name_en}",
		f"Lunar Illumination: {m.illumination_pct:.1f}%",
		f"Lunar Age: {m.lunar_age_days:.1f} days (of 29.53-day synodic cycle)",
		f"Live Earth-Moon Distance: {dist_fmt} km — {m.distance_status_en}",
		"",
		"--- Solar & Daylight Timings ---",
		f"Sunrise: {s.sunrise_hm} | Solar Noon: {s.solar_noon_hm} | Sunset: {s.sunset_hm}",
		f"Daylight Duration: {day_len}",
		"",
		"--- Night-Sky Observing Quality Score ---",
		f"Observing Score: {ns.score_out_of_100} / 100 ({ns.rating_en})",
		f"Mean Nighttime Cloud Cover: {ns.mean_night_cloud_pct:.0f}% (minimum {ns.min_night_cloud_pct:.0f}%)",
	]
	if ns.best_window_time:
		lines_en.append(f"Best Observing Window Tonight: around {ns.best_window_time}")
	lines_en.append(f"Recommendation: {ns.recommendation_en}")
	lines_en.append("")
	lines_en.append("--- Upcoming Solar & Lunar Eclipses (2025–2040) ---")
	if astro.next_local_eclipse is not None:
		lines_en.append("* Next Eclipse Visible in Your City:")
		for ln in _format_eclipse_lines(astro.next_local_eclipse, "en"):
			lines_en.append(f"  - {ln}")
	else:
		lines_en.append("* No remaining locally visible eclipses in the 2025–2040 catalog.")
	if astro.next_global_eclipse is not None and (
		astro.next_local_eclipse is None
		or astro.next_global_eclipse.event.id != astro.next_local_eclipse.event.id
	):
		lines_en.append("* Next Eclipse Globally:")
		for ln in _format_eclipse_lines(astro.next_global_eclipse, "en"):
			lines_en.append(f"  - {ln}")
	if astro.space_weather is not None:
		try:
			from .space_weather import format_space_weather_lines
			lines_en.append("")
			lines_en.append("--- Space Weather & Solar Storms (NOAA SWPC) ---")
			lines_en.extend(format_space_weather_lines(astro.space_weather, "en"))
		except Exception:
			pass
	if astro.visible_planets:
		lines_en.append("")
		lines_en.append("--- Bright Planets Visibility Tonight ---")
		for pl in astro.visible_planets:
			lines_en.append(f"* {pl.name_en}: {pl.visibility_en}")
	if astro.next_meteor_shower is not None:
		ms = astro.next_meteor_shower
		lines_en.append("")
		lines_en.append("--- Next Major Annual Meteor Shower ---")
		lines_en.append(f"* {ms.name_en}: Peak {ms.peak_date} (in {ms.days_until_peak} days, ZHR ~{ms.zhr}/hr) — {ms.moon_impact_en}")
	if astro.prayer_twilight is not None:
		try:
			from .prayer_twilight import format_prayer_twilight_lines
			lines_en.append("")
			lines_en.append("--- Prayer Times & Astronomical Twilight ---")
			lines_en.extend(format_prayer_twilight_lines(astro.prayer_twilight, "en"))
		except Exception:
			pass
	if astro.iss_position is not None:
		try:
			from .iss_tracker import format_iss_lines
			lines_en.append("")
			lines_en.append("--- Live International Space Station (ISS) ---")
			lines_en.extend(format_iss_lines(astro.iss_position, "en"))
		except Exception:
			pass
	return "\n".join(lines_en).strip()


def format_astronomy_report_html(
	astro: AstronomyReport,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	plain = format_astronomy_report_text(astro, lang_preference)
	m = astro.moon
	s = astro.sun
	ns = astro.night_sky
	day_len = _format_daylight_duration(s.daylight_minutes, lang)
	dist_fmt = f"{int(round(m.distance_km)):,}"

	title = (
		f"الرصد الفلكي والقمر والتاريخ الهجري والخسوف والكسوف: {astro.location_name}"
		if lang == "ar"
		else f"Astronomy, Moon Distance, Hijri Date & Eclipses: {astro.location_name}"
	)
	h_hijri = "التقويم الهجري والميلادي" if lang == "ar" else "Hijri & Gregorian Calendar"
	h_moon = "طور القمر والإضاءة وبُعده الحي عن الأرض" if lang == "ar" else "Moon Phase, Illumination & Live Earth-Moon Distance"
	h_ec = "أقرب ظواهر الخسوف والكسوف (2025–2040)" if lang == "ar" else "Upcoming Solar & Lunar Eclipses (2025–2040)"
	h_sun = "الشمس وساعات النهار" if lang == "ar" else "Sun & Daylight Duration"
	h_sky = "مؤشر جودة الرصد الفلكي الليلي" if lang == "ar" else "Night-Sky Observing Quality Score"
	h_wk = "جدول الشمس والقمر خلال الـ 7 أيام القادمة" if lang == "ar" else "7-Day Solar & Lunar Ephemeris"

	if lang == "ar":
		hijri_items = [
			f"التاريخ الميلادي: {astro.observation_date}.",
			f"التاريخ الهجري: {format_hijri_date(astro.hijri, 'ar', include_note=False)}.",
			HIJRI_SIGHTING_NOTE_AR,
		]
		moon_items = [
			f"طور القمر الحالي: {m.phase_name_ar} ({'متزايد النور' if m.is_waxing else 'متناقص النور'}).",
			f"نسبة إضاءة قرص القمر: {m.illumination_pct:.1f}%.",
			f"العمر القمري منذ المحاق: {m.lunar_age_days:.1f} يومًا (زاوية الاستطالة {m.elongation_deg:.1f}°).",
			f"المسافة الحالية بين مركزي الأرض والقمر: {dist_fmt} كيلومتر — {m.distance_status_ar}.",
		]
		diff_clause = ""
		if s.daylight_change_tomorrow_min is not None and s.daylight_change_tomorrow_min != 0:
			more_less = "يزداد" if s.daylight_change_tomorrow_min > 0 else "يتناقص"
			diff_clause = f" ({more_less} غدًا بمقدار {abs(s.daylight_change_tomorrow_min)} دقيقة)"
		sun_items = [
			f"شروق الشمس: {s.sunrise_hm} — الظهر الشمسي: {s.solar_noon_hm} — غروب الشمس: {s.sunset_hm}.",
			f"إجمالي طول النهار اليوم: {day_len}{diff_clause}.",
		]
		sky_items = [
			f"تقييم جودة السماء الليلية: {ns.score_out_of_100} من 100 — {ns.rating_ar}.",
			f"متوسط الغطاء السحابي الليلي: {ns.mean_night_cloud_pct:.0f}% (أدنى تغطية {ns.min_night_cloud_pct:.0f}%).",
		]
		if ns.mean_night_visibility_m is not None:
			sky_items.append(f"متوسط مدى الرؤية الليلية: {format_visibility(ns.mean_night_visibility_m, tr)}.")
		if ns.mean_night_humidity_pct is not None:
			sky_items.append(f"متوسط الرطوبة النسبية ليلاً: {format_pct(ns.mean_night_humidity_pct, tr)}.")
		if ns.best_window_time:
			sky_items.append(f"أفضل نافذة مقترحة للرصد الليلة: حوالي الساعة {ns.best_window_time}.")
		sky_items.append(f"التوصية العملية: {ns.recommendation_ar}")
		cols = ("التاريخ", "شروق الشمس", "غروب الشمس", "طور القمر مساءً", "نسبة إضاءة القمر")
	else:
		hijri_items = [
			f"Gregorian Date: {astro.observation_date}.",
			f"Hijri Date: {format_hijri_date(astro.hijri, 'en', include_note=False)}.",
			HIJRI_SIGHTING_NOTE_EN,
		]
		moon_items = [
			f"Current Moon Phase: {m.phase_name_en} ({'Waxing' if m.is_waxing else 'Waning'}).",
			f"Disk Illumination: {m.illumination_pct:.1f}%.",
			f"Lunar Age: {m.lunar_age_days:.1f} days since New Moon (elongation {m.elongation_deg:.1f}°).",
			f"Live Earth-Moon Center-to-Center Distance: {dist_fmt} km — {m.distance_status_en}.",
		]
		diff_en = ""
		if s.daylight_change_tomorrow_min is not None and s.daylight_change_tomorrow_min != 0:
			sign = "+" if s.daylight_change_tomorrow_min > 0 else "-"
			diff_en = f" ({sign}{abs(s.daylight_change_tomorrow_min)} min tomorrow)"
		sun_items = [
			f"Sunrise: {s.sunrise_hm} — Solar Noon: {s.solar_noon_hm} — Sunset: {s.sunset_hm}.",
			f"Total Daylight Duration: {day_len}{diff_en}.",
		]
		sky_items = [
			f"Night-Sky Observing Score: {ns.score_out_of_100} / 100 — {ns.rating_en}.",
			f"Mean Nighttime Cloud Cover: {ns.mean_night_cloud_pct:.0f}% (minimum {ns.min_night_cloud_pct:.0f}%).",
		]
		if ns.mean_night_visibility_m is not None:
			sky_items.append(f"Mean Nighttime Visibility: {format_visibility(ns.mean_night_visibility_m, tr)}.")
		if ns.mean_night_humidity_pct is not None:
			sky_items.append(f"Mean Nighttime Humidity: {format_pct(ns.mean_night_humidity_pct, tr)}.")
		if ns.best_window_time:
			sky_items.append(f"Best Observing Window Tonight: around {ns.best_window_time}.")
		sky_items.append(f"Observer Recommendation: {ns.recommendation_en}")
		cols = ("Date", "Sunrise", "Sunset", "Evening Moon Phase", "Illumination")

	def _ul(items: Sequence[str]) -> str:
		return "<ul>" + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul>"

	ec_parts: List[str] = []
	if astro.next_local_eclipse is not None:
		sub_loc = "أقرب خسوف أو كسوف مرئي في مدينتك" if lang == "ar" else "Next Eclipse Visible in Your City"
		ec_parts.append(f"<h3>{e(sub_loc)}</h3>{_ul(_format_eclipse_lines(astro.next_local_eclipse, lang))}")
	else:
		no_loc = (
			"لا توجد ظاهرة خسوف أو كسوف مرئية محليًا في مدينتك ضمن المتبقي من سجل 2025–2040."
			if lang == "ar"
			else "No remaining solar or lunar eclipses are locally visible from your city in the 2025–2040 catalog."
		)
		ec_parts.append(f"<p>{e(no_loc)}</p>")

	if astro.next_global_eclipse is not None and (
		astro.next_local_eclipse is None
		or astro.next_global_eclipse.event.id != astro.next_local_eclipse.event.id
	):
		sub_glb = "أقرب خسوف أو كسوف عالميًا" if lang == "ar" else "Next Eclipse Globally"
		ec_parts.append(f"<h3>{e(sub_glb)}</h3>{_ul(_format_eclipse_lines(astro.next_global_eclipse, lang))}")

	ths = "".join(f"<th scope=\"col\">{e(c)}</th>" for c in cols)
	rows: List[str] = []
	for dt_s, sr_s, ss_s, ph_pair, ill in astro.upcoming_days:
		ph_ar, ph_en = ph_pair.split("||", 1) if "||" in ph_pair else (ph_pair, ph_pair)
		ph_lbl = ph_ar if lang == "ar" else ph_en
		rows.append(
			f"<tr><th scope=\"row\">{e(dt_s)}</th>"
			f"<td>{e(sr_s)}</td><td>{e(ss_s)}</td>"
			f"<td>{e(ph_lbl)}</td><td>{ill:.1f}%</td></tr>"
		)

	extra_sec_html = ""
	if astro.space_weather is not None:
		try:
			from .space_weather import format_space_weather_lines
			sw_lines = format_space_weather_lines(astro.space_weather, lang)
			h_sw = "طقس الفضاء والعواصف الشمسية (NOAA SWPC)" if lang == "ar" else "Space Weather & Solar Storms (NOAA SWPC)"
			extra_sec_html += f"<h2>{e(h_sw)}</h2>{_ul(sw_lines)}"
		except Exception:
			pass

	if astro.visible_planets:
		h_pl = "الكواكب اللامعة المرئية الليلة" if lang == "ar" else "Bright Planets Visibility Tonight"
		pl_items = [
			f"{pl.name_ar}: {pl.visibility_ar}" if lang == "ar" else f"{pl.name_en}: {pl.visibility_en}"
			for pl in astro.visible_planets
		]
		extra_sec_html += f"<h2>{e(h_pl)}</h2>{_ul(pl_items)}"

	if astro.next_meteor_shower is not None:
		ms = astro.next_meteor_shower
		h_ms = "أقرب زخة شهب سنوية قادمة" if lang == "ar" else "Next Major Annual Meteor Shower"
		if lang == "ar":
			ms_items = [
				f"الزخة القادمة: {ms.name_ar}",
				f"تاريخ الذروة: {ms.peak_date} (بعد {ms.days_until_peak} يومًا، معدل تقريبى حتى {ms.zhr} شهابًا/ساعة)",
				f"تأثير إضاءة القمر: {ms.moon_impact_ar}",
			]
		else:
			ms_items = [
				f"Upcoming Shower: {ms.name_en}",
				f"Peak Date: {ms.peak_date} (in {ms.days_until_peak} days, ZHR ~{ms.zhr}/hr)",
				f"Moonlight Impact: {ms.moon_impact_en}",
			]
		extra_sec_html += f"<h2>{e(h_ms)}</h2>{_ul(ms_items)}"

	if astro.prayer_twilight is not None:
		try:
			from .prayer_twilight import format_prayer_twilight_lines
			h_pt = "مواقيت الصلاة وأوقات الشفق الفلكي" if lang == "ar" else "Prayer Times & Astronomical Twilight"
			extra_sec_html += f"<h2>{e(h_pt)}</h2>{_ul(format_prayer_twilight_lines(astro.prayer_twilight, lang))}"
		except Exception:
			pass

	if astro.iss_position is not None:
		try:
			from .iss_tracker import format_iss_lines
			h_iss = "الموقع الحي لمحطة الفضاء الدولية (ISS)" if lang == "ar" else "Live International Space Station (ISS)"
			extra_sec_html += f"<h2>{e(h_iss)}</h2>{_ul(format_iss_lines(astro.iss_position, lang))}"
		except Exception:
			pass

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{_build_copy_script_and_button(plain, tr)}"
		f"<h2>{e(h_hijri)}</h2>{_ul(hijri_items)}"
		f"<h2>{e(h_moon)}</h2>{_ul(moon_items)}"
		f"{extra_sec_html}"
		f"<h2>{e(h_ec)}</h2>{''.join(ec_parts)}"
		f"<h2>{e(h_sun)}</h2>{_ul(sun_items)}"
		f"<h2>{e(h_sky)}</h2>{_ul(sky_items)}"
		f"<h2>{e(h_wk)}</h2>"
		f"<table border=\"1\"><caption>{e(h_wk)}</caption>"
		f"<thead><tr>{ths}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
		"</body></html>"
	)
