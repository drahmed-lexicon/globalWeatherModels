# -*- coding: utf-8 -*-
"""Background severe weather alert monitor with smart cooldown deduplication and clean NVDA lifecycle."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone
import html
import threading
import time
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .api import OpenMeteoClient
from .config_store import ConfigStore, SavedLocation
from .earthquakes import (
	EarthquakeClient,
	EarthquakeEvent,
	bearing_to_compass_pair,
	haversine_km,
	initial_bearing_deg,
)
from .sound_manager import WeatherSoundManager
from .disasters_monitor import DisastersClient, DisastersReport
from .space_weather import SpaceWeatherClient
from .weather_data import (
	AirQualityReport,
	ForecastReport,
	HourlyForecastPoint,
	SynopticDataset,
	UnitPreferences,
	_build_copy_script_and_button,
	_short_time,
	format_precip,
	format_temp,
	format_wind_speed,
	get_translator,
)

DEFAULT_COOLDOWN_SECONDS = 4.0 * 3600.0  # 4 hours smart deduplication window
DEFAULT_INITIAL_DELAY_SECONDS = 20.0
DEFAULT_PRAYER_POLL_INTERVAL_SECONDS = 30.0


@dataclass
class AlertThresholds:
	"""Scientific meteorological thresholds triggering severe weather alerts."""

	pressure_drop_6h_hpa: float = 5.0
	wind_gusts_kmh: float = 55.0
	precip_hourly_mm: float = 10.0
	precip_24h_mm: float = 25.0
	cape_jkg: float = 1000.0
	dust_ugm3: float = 150.0
	pm10_ugm3: float = 150.0
	us_aqi: int = 151
	extreme_heat_c: float = 42.0
	frost_temp_c: float = 0.0


@dataclass
class SevereWeatherAlert:
	"""Represents a detected severe weather or air-quality hazard for a saved location."""

	location_id: str
	location_name: str
	kind: str
	severity_score: float
	peak_time: str
	title_ar: str
	title_en: str
	detail_ar: str
	detail_en: str


def _slice_active_24h(
	report: ForecastReport,
	cur_index_hint: Optional[int] = None,
) -> Tuple[int, List[HourlyForecastPoint]]:
	hourly = report.hourly
	if not hourly:
		return 0, []
	if cur_index_hint is not None and 0 <= cur_index_hint < len(hourly):
		start = cur_index_hint
	else:
		start = 0
		prefix = report.current.time[:13] if len(report.current.time) >= 13 else ""
		for idx, hp in enumerate(hourly):
			if prefix and hp.time.startswith(prefix):
				start = idx
				break
	return start, hourly[start : start + 24]


def evaluate_severe_alerts(
	location_id: str,
	location_name: str,
	forecast_report: Optional[ForecastReport],
	air_quality_report: Optional[AirQualityReport] = None,
	cur_hour_index: Optional[int] = None,
	thresholds: Optional[AlertThresholds] = None,
	units: Optional[UnitPreferences] = None,
) -> List[SevereWeatherAlert]:
	"""Evaluates surface, upper-air, and air-quality data against severe hazard criteria."""
	th = thresholds or AlertThresholds()
	u_prefs = units or UnitPreferences()
	tr_ar, _ = get_translator("ar")
	tr_en, _ = get_translator("en")
	alerts: List[SevereWeatherAlert] = []

	if forecast_report is not None:
		cur = forecast_report.current
		all_hourly = forecast_report.hourly
		start_idx, next_24 = _slice_active_24h(forecast_report, cur_hour_index)

		# 1. Rapid 6-hour barometric pressure drop (>= 5 hPa in 6 hours)
		worst_drop = 0.0
		drop_time = cur.time
		check_start = max(0, start_idx - 6)
		check_end = min(len(all_hourly), start_idx + 19)
		for i in range(check_start, check_end):
			j = i + 6
			if j < len(all_hourly):
				p_a = all_hourly[i].pressure_msl_hpa
				p_b = all_hourly[j].pressure_msl_hpa
				if p_a is not None and p_b is not None:
					diff = p_b - p_a
					if diff <= -th.pressure_drop_6h_hpa and abs(diff) > worst_drop:
						worst_drop = abs(diff)
						drop_time = all_hourly[j].time

		if worst_drop >= th.pressure_drop_6h_hpa:
			p_disp_ar = (
				f"{worst_drop * 0.75006156:.1f} {tr_ar('mmHg')}"
				if u_prefs.pressure == "mmhg"
				else f"{worst_drop:.1f} {tr_ar('hPa')}"
			)
			p_disp_en = (
				f"{worst_drop * 0.75006156:.1f} {tr_en('mmHg')}"
				if u_prefs.pressure == "mmhg"
				else f"{worst_drop:.1f} {tr_en('hPa')}"
			)
			alerts.append(
				SevereWeatherAlert(
					location_id=location_id,
					location_name=location_name,
					kind="pressure_drop",
					severity_score=worst_drop,
					peak_time=drop_time,
					title_ar="هبوط حاد في الضغط الجوي",
					title_en="Rapid Barometric Pressure Drop",
					detail_ar=f"انخفاض سريع في الضغط بمقدار {p_disp_ar} خلال 6 ساعات (حول {_short_time(drop_time)}) مما ينذر باقتراب منخفض جوي نشط أو جبهة هوائية.",
					detail_en=f"Pressure falling by {p_disp_en} over 6 hours (near {_short_time(drop_time)}), indicating an approaching active low or frontal boundary.",
				)
			)

		# 2. Extreme wind gusts (>= 55 km/h)
		gust_candidates: List[Tuple[str, float]] = []
		if cur.wind_gusts_kmh is not None:
			gust_candidates.append((cur.time, cur.wind_gusts_kmh))
		for hp in next_24:
			if hp.wind_gusts_kmh is not None:
				gust_candidates.append((hp.time, hp.wind_gusts_kmh))
		if gust_candidates:
			g_time, max_gust = max(gust_candidates, key=lambda x: x[1])
			if max_gust >= th.wind_gusts_kmh:
				alerts.append(
					SevereWeatherAlert(
						location_id=location_id,
						location_name=location_name,
						kind="extreme_wind",
						severity_score=max_gust,
						peak_time=g_time,
						title_ar="رياح وهبات عاتية",
						title_en="Severe Wind Gusts",
						detail_ar=f"هبات رياح قوية تصل إلى {format_wind_speed(max_gust, u_prefs, tr_ar)} عند {_short_time(g_time)}.",
						detail_en=f"Strong wind gusts reaching {format_wind_speed(max_gust, u_prefs, tr_en)} around {_short_time(g_time)}.",
					)
				)

		# 3. Heavy rain (>= 10 mm in 1h or >= 25 mm in 24h)
		hourly_precips: List[Tuple[str, float]] = []
		if cur.precipitation_mm is not None:
			hourly_precips.append((cur.time, cur.precipitation_mm))
		for hp in next_24:
			if hp.precipitation_mm is not None:
				hourly_precips.append((hp.time, hp.precipitation_mm))
		sum_24h = sum((hp.precipitation_mm or 0.0) for hp in next_24)
		peak_p_time, max_1h = max(hourly_precips, key=lambda x: x[1]) if hourly_precips else (cur.time, 0.0)
		if max_1h >= th.precip_hourly_mm or sum_24h >= th.precip_24h_mm:
			score = max(max_1h * 2.5, sum_24h)
			alerts.append(
				SevereWeatherAlert(
					location_id=location_id,
					location_name=location_name,
					kind="heavy_rain",
					severity_score=score,
					peak_time=peak_p_time,
					title_ar="أمطار غزيرة",
					title_en="Heavy Rainfall",
					detail_ar=(
						f"هطول مطري غزير: ذروة ساعية {format_precip(max_1h, u_prefs, tr_ar)} "
						f"ومجموع 24 ساعة {format_precip(sum_24h, u_prefs, tr_ar)} (الذروة عند {_short_time(peak_p_time)})."
					),
					detail_en=(
						f"Heavy rainfall expected: peak hourly rate {format_precip(max_1h, u_prefs, tr_en)} "
						f"and 24h total {format_precip(sum_24h, u_prefs, tr_en)} (peaking near {_short_time(peak_p_time)})."
					),
				)
			)

		# 4. Severe thunderstorms (WMO 95/96/99 or CAPE >= 1000 J/kg with precipitation)
		thunder_time = ""
		max_cape = 0.0
		has_wmo_thunder = cur.weather_code in (95, 96, 99)
		if has_wmo_thunder:
			thunder_time = cur.time
		for hp in next_24:
			if hp.weather_code in (95, 96, 99) and not thunder_time:
				has_wmo_thunder = True
				thunder_time = hp.time
			if hp.cape_jkg is not None and hp.cape_jkg > max_cape:
				max_cape = hp.cape_jkg
				if hp.cape_jkg >= th.cape_jkg and (hp.precipitation_mm or 0.0) > 0.2 and not thunder_time:
					thunder_time = hp.time

		if has_wmo_thunder or (max_cape >= th.cape_jkg and (sum_24h >= 1.0 or (cur.precipitation_mm or 0.0) > 0.2)):
			cape_note_ar = f" (طاقة الحمل الحراري CAPE تبلغ {max_cape:.0f} جول/كجم)" if max_cape >= th.cape_jkg else ""
			cape_note_en = f" (CAPE reaching {max_cape:.0f} J/kg)" if max_cape >= th.cape_jkg else ""
			alerts.append(
				SevereWeatherAlert(
					location_id=location_id,
					location_name=location_name,
					kind="severe_thunderstorm",
					severity_score=max(1000.0, max_cape),
					peak_time=thunder_time or cur.time,
					title_ar="عاصفة رعدية قوية",
					title_en="Severe Thunderstorm",
					detail_ar=f"نشاط رعدي قوي مرصود حول {_short_time(thunder_time or cur.time)}{cape_note_ar}.",
					detail_en=f"Strong thunderstorm activity indicated around {_short_time(thunder_time or cur.time)}{cape_note_en}.",
				)
			)

		# 5. Extreme heat (>= 42°C) or frost/freezing (<= 0°C)
		temp_pts: List[Tuple[str, float]] = []
		if cur.temperature_c is not None:
			temp_pts.append((cur.time, cur.temperature_c))
		for hp in next_24:
			if hp.temperature_c is not None:
				temp_pts.append((hp.time, hp.temperature_c))
		if temp_pts:
			hot_t, max_t = max(temp_pts, key=lambda x: x[1])
			cold_t, min_t = min(temp_pts, key=lambda x: x[1])
			if max_t >= th.extreme_heat_c:
				alerts.append(
					SevereWeatherAlert(
						location_id=location_id,
						location_name=location_name,
						kind="extreme_heat",
						severity_score=max_t,
						peak_time=hot_t,
						title_ar="حرارة قصوى شديدة",
						title_en="Extreme Heat Warning",
						detail_ar=f"ارتفاع شديد في درجة الحرارة يصل إلى {format_temp(max_t, u_prefs, tr_ar)} عند {_short_time(hot_t)}.",
						detail_en=f"Extreme high temperature reaching {format_temp(max_t, u_prefs, tr_en)} around {_short_time(hot_t)}.",
					)
				)
			if min_t <= th.frost_temp_c:
				alerts.append(
					SevereWeatherAlert(
						location_id=location_id,
						location_name=location_name,
						kind="frost_freeze",
						severity_score=abs(min_t) + 40.0,
						peak_time=cold_t,
						title_ar="صقيع أو انجماد",
						title_en="Frost / Freezing Alert",
						detail_ar=f"تدني درجة الحرارة إلى ما دون التجمد ({format_temp(min_t, u_prefs, tr_ar)}) عند {_short_time(cold_t)}.",
						detail_en=f"Sub-freezing temperature ({format_temp(min_t, u_prefs, tr_en)}) expected around {_short_time(cold_t)}.",
					)
				)

	# 6. Dust storm / unhealthy air quality (dust >= 150 or pm10 >= 150 or us_aqi >= 151)
	if air_quality_report is not None:
		aq_pts = [air_quality_report.current, *air_quality_report.hourly[:24]]
		max_dust = 0.0
		max_pm10 = 0.0
		max_aqi = 0
		peak_aq_time = air_quality_report.current.time
		for pt in aq_pts:
			d_val = float(pt.dust_ugm3 or 0.0)
			p_val = float(pt.pm10_ugm3 or 0.0)
			a_val = int(pt.us_aqi or 0)
			if d_val > max_dust or p_val > max_pm10 or a_val > max_aqi:
				if max(d_val, p_val, float(a_val)) > max(max_dust, max_pm10, float(max_aqi)):
					peak_aq_time = pt.time
				max_dust = max(max_dust, d_val)
				max_pm10 = max(max_pm10, p_val)
				max_aqi = max(max_aqi, a_val)

		if max_dust >= th.dust_ugm3 or max_pm10 >= th.pm10_ugm3 or max_aqi >= th.us_aqi:
			score = max(max_dust, max_pm10, float(max_aqi))
			alerts.append(
				SevereWeatherAlert(
					location_id=location_id,
					location_name=location_name,
					kind="dust_storm",
					severity_score=score,
					peak_time=peak_aq_time,
					title_ar="موجة غبار كثيفة أو تلوث هوائي مرتفع",
					title_en="Dust Wave / Unhealthy Air Quality",
					detail_ar=(
						f"تركيز الغبار يصل إلى {max_dust:.0f} ميكروغرام/م³ (PM10: {max_pm10:.0f}، US AQI: {max_aqi}) "
						f"عند {_short_time(peak_aq_time)}."
					),
					detail_en=(
						f"Dust concentration reaching {max_dust:.0f} µg/m³ (PM10: {max_pm10:.0f}, US AQI: {max_aqi}) "
						f"around {_short_time(peak_aq_time)}."
					),
				)
			)

	return alerts


ECLIPSE_ALERT_COOLDOWN_SECONDS = 48.0 * 3600.0  # Emit once per 48-hour pre-eclipse window
EARTHQUAKE_ALERT_COOLDOWN_SECONDS = 7.0 * 24.0 * 3600.0


def select_alert_sound_category(alerts: Sequence[SevereWeatherAlert]) -> str:
	"""Selects the most expressive alert sound (`earthquake`, `disaster`, `flood`, `space_weather`, `dust`, `eclipse`, `prayer`, `twilight`, or `alert`)."""
	if any(a.kind.startswith(("earthquake_", "tsunami_")) for a in alerts):
		return "earthquake"
	if any(a.kind.startswith("disaster_") for a in alerts):
		return "disaster"
	if any(a.kind.startswith("flood_") for a in alerts):
		return "flood"
	if any(a.kind.startswith("space_weather_") for a in alerts):
		return "space_weather"
	if any(a.kind == "dust_storm" for a in alerts):
		return "dust"
	if any(a.kind.startswith("eclipse_") for a in alerts):
		return "eclipse"
	if any(a.kind.startswith("prayer_") for a in alerts):
		return "prayer"
	if any(a.kind.startswith("twilight_") for a in alerts):
		return "twilight"
	return "alert"


def evaluate_earthquake_alerts(
	location_id: str,
	location_name: str,
	latitude: float,
	longitude: float,
	nearby_events: Sequence[EarthquakeEvent] = (),
	global_events: Sequence[EarthquakeEvent] = (),
	min_nearby_mag: float = 3.5,
	global_min_mag: float = 6.5,
	include_nearby: bool = True,
	include_global_tsunami: bool = True,
) -> List[SevereWeatherAlert]:
	"""Converts recent seismic detections into SevereWeatherAlert notifications without duplicates."""
	out: List[SevereWeatherAlert] = []
	seen_ids: set[str] = set()

	if include_nearby:
		for ev in nearby_events:
			if ev.magnitude < float(min_nearby_mag):
				continue
			if ev.event_id in seen_ids:
				continue
			seen_ids.add(ev.event_id)

			dist = ev.distance_km
			d_ar = ev.direction_ar
			d_en = ev.direction_en
			if dist is None:
				dist = round(haversine_km(latitude, longitude, ev.latitude, ev.longitude), 1)
				d_ar, d_en = bearing_to_compass_pair(
					initial_bearing_deg(latitude, longitude, ev.latitude, ev.longitude)
				)
			depth_ar = f"وبعمق {ev.depth_km:.1f} كم" if ev.depth_km is not None else "بعمق غير محدد"
			depth_en = f"at depth {ev.depth_km:.1f} km" if ev.depth_km is not None else "depth unknown"
			ts_ar = " — مع تحذير تسونامي!" if ev.tsunami else ""
			ts_en = " — TSUNAMI WARNING!" if ev.tsunami else ""
			kind_prefix = "tsunami" if ev.tsunami else "earthquake"

			out.append(
				SevereWeatherAlert(
					location_id=location_id,
					location_name=location_name,
					kind=f"{kind_prefix}_{ev.event_id}",
					severity_score=ev.magnitude * (20.0 if ev.tsunami else 12.0),
					peak_time=ev.time_iso,
					title_ar=(
						f"تحذير تسونامي وزلزال قريب (قوة {ev.magnitude:.1f})"
						if ev.tsunami
						else f"زلزال قريب بقوة {ev.magnitude:.1f} ريختر"
					),
					title_en=(
						f"Nearby Earthquake & Tsunami Alert (M {ev.magnitude:.1f})"
						if ev.tsunami
						else f"Nearby Earthquake M {ev.magnitude:.1f}"
					),
					detail_ar=(
						f"رُصد زلزال بقوة {ev.magnitude:.1f} ريختر على بُعد {dist:.0f} كم {d_ar} "
						f"من {location_name} ({ev.place})، {depth_ar}{ts_ar}."
					),
					detail_en=(
						f"Magnitude {ev.magnitude:.1f} earthquake detected {dist:.0f} km {d_en} "
						f"of {location_name} ({ev.place}), {depth_en}{ts_en}."
					),
				)
			)

	if include_nearby:
		try:
			from .earthquakes import detect_seismic_swarms
			for sw in detect_seismic_swarms(nearby_events):
				out.append(
					SevereWeatherAlert(
						location_id=location_id,
						location_name=location_name,
						kind=f"earthquake_swarm_{sw.center_lat:.1f}_{sw.center_lon:.1f}",
						severity_score=sw.max_magnitude * 14.0 + sw.count * 2.0,
						peak_time=sw.latest_time_iso,
						title_ar=f"نشاط سرب زلزالي ملحوظ ({sw.count} هزات خلال 24 ساعة)",
						title_en=f"Notable Seismic Swarm Activity ({sw.count} quakes in 24h)",
						detail_ar=(
							f"رُصد نشاط سرب زلزالي مكوّن من {sw.count} هزات خلال {int(sw.window_hours)} ساعة "
							f"ضمن نطاق {int(sw.radius_km)} كم قرب {sw.place_label} (أقواها M{sw.max_magnitude:.1f})."
						),
						detail_en=(
							f"Seismic swarm of {sw.count} earthquakes detected within {int(sw.window_hours)}h "
							f"and {int(sw.radius_km)} km near {sw.place_label} (max M{sw.max_magnitude:.1f})."
						),
					)
				)
		except Exception:
			pass

	if include_global_tsunami:
		for ev in global_events:
			if ev.event_id in seen_ids:
				continue
			if not (ev.magnitude >= float(global_min_mag) or ev.tsunami):
				continue
			seen_ids.add(ev.event_id)

			depth_ar = f"وبعمق {ev.depth_km:.1f} كم" if ev.depth_km is not None else "بعمق غير محدد"
			depth_en = f"depth {ev.depth_km:.1f} km" if ev.depth_km is not None else "depth unknown"
			ts_ar = " — مع تحذير تسونامي فعّال!" if ev.tsunami else ""
			ts_en = " — ACTIVE TSUNAMI WARNING!" if ev.tsunami else ""
			kind_prefix = "tsunami" if ev.tsunami else "earthquake"

			out.append(
				SevereWeatherAlert(
					location_id="global",
					location_name=ev.place,
					kind=f"{kind_prefix}_{ev.event_id}",
					severity_score=ev.magnitude * (22.0 if ev.tsunami else 15.0),
					peak_time=ev.time_iso,
					title_ar=(
						f"تحذير تسونامي عالمي (قوة {ev.magnitude:.1f})"
						if ev.tsunami
						else f"زلزال عالمي كبير بقوة {ev.magnitude:.1f} ريختر"
					),
					title_en=(
						f"Global Tsunami Warning (M {ev.magnitude:.1f})"
						if ev.tsunami
						else f"Major Global Earthquake M {ev.magnitude:.1f}"
					),
					detail_ar=f"زلزال عالمي كبير في {ev.place} بقوة {ev.magnitude:.1f} ريختر، {depth_ar}{ts_ar}.",
					detail_en=f"Major global earthquake near {ev.place}, magnitude {ev.magnitude:.1f}, {depth_en}{ts_en}.",
				)
			)

	return out


def evaluate_space_weather_alerts(
	sw_report: Any,
) -> List[SevereWeatherAlert]:
	"""Emits a geomagnetic storm alert when NOAA SWPC reports Kp >= 5 or G2+."""
	if sw_report is None or not getattr(sw_report, "is_alert_worthy", False):
		return []
	kp_val = getattr(sw_report, "kp_index", None)
	g_scale = int(getattr(sw_report, "g_scale", 0) or 0)
	kp_s = f"{kp_val:.1f}" if kp_val is not None else "-"
	return [
		SevereWeatherAlert(
			location_id="space",
			location_name="Earth / NOAA SWPC",
			kind=f"space_weather_g{g_scale}",
			severity_score=max(float(kp_val or 5.0) * 10.0, float(g_scale * 20.0)),
			peak_time=str(getattr(sw_report, "kp_time_utc", "") or ""),
			title_ar=f"تنبيه طقس الفضاء: {getattr(sw_report, 'status_ar', 'عاصفة جيومغناطيسية')}",
			title_en=f"Space Weather Alert: {getattr(sw_report, 'status_en', 'Geomagnetic Storm')}",
			detail_ar=f"رصدت NOAA SWPC نشاطًا جيومغناطيسيًا مرتفعًا (Kp={kp_s}، مقياس G{g_scale}).",
			detail_en=f"NOAA SWPC detected elevated geomagnetic storm activity (Kp={kp_s}, scale G{g_scale}).",
		)
	]


def evaluate_disaster_alerts(
	location_id: str,
	location_name: str,
	disasters_report: Optional[DisastersReport],
) -> List[SevereWeatherAlert]:
	"""Emits deduplicated alerts for nearby regional disasters (<=1500 km) or global Red Alerts."""
	if disasters_report is None:
		return []
	out: List[SevereWeatherAlert] = []
	seen: set[str] = set()
	for ev in disasters_report.nearby_events[:5]:
		if ev.event_id in seen:
			continue
		seen.add(ev.event_id)
		dist_ar = f" على بُعد {ev.distance_km:.0f} كم {ev.direction_ar}" if ev.distance_km is not None else ""
		dist_en = f" ({ev.distance_km:.0f} km {ev.direction_en})" if ev.distance_km is not None else ""
		out.append(
			SevereWeatherAlert(
				location_id=location_id,
				location_name=location_name,
				kind=f"disaster_{ev.event_id}",
				severity_score=90.0 if ev.alert_level == "red" else 65.0,
				peak_time=ev.date_iso,
				title_ar=f"كارثة طبيعية إقليمية: {ev.category_ar}",
				title_en=f"Regional Natural Disaster: {ev.category_en}",
				detail_ar=f"{ev.title}{dist_ar} ({ev.source}).",
				detail_en=f"{ev.title}{dist_en} ({ev.source}).",
			)
		)
	for ev in disasters_report.global_events:
		if ev.alert_level != "red" or ev.event_id in seen:
			continue
		seen.add(ev.event_id)
		out.append(
			SevereWeatherAlert(
				location_id="global",
				location_name=ev.title,
				kind=f"disaster_red_{ev.event_id}",
				severity_score=95.0,
				peak_time=ev.date_iso,
				title_ar=f"إنذار أحمر عالمي: {ev.category_ar}",
				title_en=f"Global Red Alert: {ev.category_en}",
				detail_ar=f"{ev.title} ({ev.source}).",
				detail_en=f"{ev.title} ({ev.source}).",
			)
		)
	return out


def _hm_to_minutes(hm: str) -> Optional[int]:
	if not hm or ":" not in hm or hm.startswith("-"):
		return None
	try:
		hh, mm = hm.split(":", 1)
		return int(hh) * 60 + int(mm)
	except ValueError:
		return None


def evaluate_prayer_and_twilight_alerts(
	location_id: str,
	location_name: str,
	prayer_times: Any,
	now_local_minutes: int,
	target_date: str,
	prayer_enabled: bool = False,
	prayer_lead_minutes: int = 0,
	twilight_enabled: bool = False,
	match_window_minutes: int = 2,
) -> List[SevereWeatherAlert]:
	"""Emits daily prayer-time and astronomical twilight alerts when local time enters the alert window."""
	out: List[SevereWeatherAlert] = []
	if prayer_times is None or (not prayer_enabled and not twilight_enabled):
		return out

	lead = max(0, int(prayer_lead_minutes))
	win = max(0, int(match_window_minutes))

	if prayer_enabled:
		prayers = (
			("fajr", prayer_times.fajr, "الفجر", "Fajr"),
			("dhuhr", prayer_times.dhuhr, "الظهر", "Dhuhr"),
			("asr", prayer_times.asr, "العصر", "Asr"),
			("maghrib", prayer_times.maghrib, "المغرب", "Maghrib"),
			("isha", prayer_times.isha, "العشاء", "Isha"),
		)
		for p_key, p_hm, ar_name, en_name in prayers:
			p_min = _hm_to_minutes(p_hm)
			if p_min is None:
				continue
			trigger_min = p_min - lead
			if trigger_min <= now_local_minutes <= trigger_min + win:
				if lead > 0:
					t_ar = f"تنبيه صلاة {ar_name} بعد {lead} دقائق"
					t_en = f"{en_name} prayer in {lead} minutes"
				else:
					t_ar = f"حان الآن موعد صلاة {ar_name}"
					t_en = f"It is now time for {en_name} prayer"
				out.append(
					SevereWeatherAlert(
						location_id=location_id,
						location_name=location_name,
						kind=f"prayer_{target_date}_{p_key}",
						severity_score=45.0,
						peak_time=p_hm,
						title_ar=t_ar,
						title_en=t_en,
						detail_ar=f"{t_ar} ({p_hm}) بتوقيت {location_name}.",
						detail_en=f"{t_en} ({p_hm}) local time in {location_name}.",
					)
				)

	if twilight_enabled:
		twilights = (
			("astro_dawn", prayer_times.astro_dawn, "الشفق الفلكي صباحًا (الفجر الفلكي)", "Astronomical Dawn"),
			("astro_dusk", prayer_times.astro_dusk, "الشفق الفلكي مساءً (نهاية الغسق)", "Astronomical Dusk"),
		)
		for tw_key, tw_hm, ar_name, en_name in twilights:
			tw_min = _hm_to_minutes(tw_hm)
			if tw_min is None:
				continue
			if tw_min <= now_local_minutes <= tw_min + win:
				out.append(
					SevereWeatherAlert(
						location_id=location_id,
						location_name=location_name,
						kind=f"twilight_{target_date}_{tw_key}",
						severity_score=35.0,
						peak_time=tw_hm,
						title_ar=f"دخول {ar_name}",
						title_en=f"{en_name} has begun",
						detail_ar=f"دخول وقت {ar_name} ({tw_hm}) بتوقيت {location_name}.",
						detail_en=f"{en_name} ({tw_hm}) local time in {location_name}.",
					)
				)

	return out


def evaluate_eclipse_alerts(
	location_id: str,
	location_name: str,
	latitude: float,
	longitude: float,
	timezone_name: str = "UTC",
	utc_offset_seconds: Optional[int] = None,
	now_utc: Optional[datetime] = None,
	horizon_hours: float = 48.0,
) -> List[SevereWeatherAlert]:
	"""Checks if any Solar or Lunar Eclipse visible at `(latitude, longitude)` occurs within `horizon_hours`."""
	from .astronomy import find_imminent_visible_eclipses

	ref_dt = now_utc or datetime.now(dt_timezone.utc)
	if ref_dt.tzinfo is None:
		ref_dt = ref_dt.replace(tzinfo=dt_timezone.utc)

	upcoming = find_imminent_visible_eclipses(
		latitude=latitude,
		longitude=longitude,
		now_utc=ref_dt,
		horizon_hours=horizon_hours,
		timezone_name=timezone_name,
		utc_offset_seconds=utc_offset_seconds,
	)
	out: List[SevereWeatherAlert] = []
	for vis_ec in upcoming:
		hours_left = max(0.0, (vis_ec.event.peak_utc - ref_dt).total_seconds() / 3600.0)
		hrs_txt_ar = f"خلال نحو {max(1, int(round(hours_left)))} ساعة" if hours_left >= 0.8 else "قريبًا جدًا"
		hrs_txt_en = f"in about {max(1, int(round(hours_left)))} hours" if hours_left >= 0.8 else "very soon"
		out.append(
			SevereWeatherAlert(
				location_id=location_id,
				location_name=location_name,
				kind=f"eclipse_{vis_ec.event.id}",
				severity_score=50.0,
				peak_time=vis_ec.peak_local_str,
				title_ar=f"حدث فلكي مرئي قريبًا: {vis_ec.type_label_ar}",
				title_en=f"Upcoming Visible Astronomical Event: {vis_ec.type_label_en}",
				detail_ar=(
					f"ستشهد سماء المنطقة {vis_ec.type_label_ar} {hrs_txt_ar}، ويبلغ ذروته عند {vis_ec.peak_local_str} "
					f"({vis_ec.hijri_date_ar}). {vis_ec.visibility_note_ar}"
				),
				detail_en=(
					f"A {vis_ec.type_label_en} will be visible {hrs_txt_en}, peaking at {vis_ec.peak_local_str} "
					f"({vis_ec.hijri_date_en}). {vis_ec.visibility_note_en}"
				),
			)
		)
	return out


class AlertDeduplicator:
	"""Prevents duplicate alert spam within a cooldown window unless hazard severity escalates (>=20%)."""

	def __init__(
		self,
		cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
		clock: Callable[[], float] = time.monotonic,
	) -> None:
		self.cooldown_seconds = float(cooldown_seconds)
		self._clock = clock
		self._lock = threading.Lock()
		# (location_id, kind) -> (emitted_timestamp, severity_score)
		self._history: Dict[Tuple[str, str], Tuple[float, float]] = {}
		self._alerted_event_ids: set[str] = set()

	def filter_new_or_escalated(self, alerts: Sequence[SevereWeatherAlert]) -> List[SevereWeatherAlert]:
		now = self._clock()
		emitted: List[SevereWeatherAlert] = []
		with self._lock:
			for alert in alerts:
				if alert.kind.startswith(("earthquake_", "tsunami_")):
					ev_id = alert.kind.split("_", 1)[1]
					if ev_id in self._alerted_event_ids:
						continue
					self._alerted_event_ids.add(ev_id)
					emitted.append(alert)
					continue

				key = (alert.location_id, alert.kind)
				prev = self._history.get(key)
				if prev is None:
					self._history[key] = (now, alert.severity_score)
					emitted.append(alert)
					continue

				prev_time, prev_score = prev
				eff_cooldown = (
					max(self.cooldown_seconds, ECLIPSE_ALERT_COOLDOWN_SECONDS)
					if alert.kind.startswith("eclipse_")
					else (
						max(self.cooldown_seconds, 20.0 * 3600.0)
						if alert.kind.startswith(("prayer_", "twilight_"))
						else self.cooldown_seconds
					)
				)
				if (now - prev_time) >= eff_cooldown:
					self._history[key] = (now, alert.severity_score)
					emitted.append(alert)
				elif alert.severity_score >= prev_score * 1.20 and (alert.severity_score - prev_score) >= 2.0:
					# Hazard escalated significantly during cooldown -> re-alert user
					self._history[key] = (now, alert.severity_score)
					emitted.append(alert)
		return emitted

	def clear(self) -> None:
		with self._lock:
			self._history.clear()
			self._alerted_event_ids.clear()


def format_alerts_spoken(alerts: Sequence[SevereWeatherAlert], lang_preference: str = "auto") -> str:
	"""Concise spoken summary for background notification or immediate status check."""
	_tr, lang = get_translator(lang_preference)
	if not alerts:
		return (
			"لا توجد تنبيهات جوية قاسية مرصودة حاليًا للمنطقة المحددة."
			if lang == "ar"
			else "No severe weather alerts are currently active for the monitored location."
		)
	if lang == "ar":
		items = [f"{a.location_name}: {a.title_ar} ({a.detail_ar})" for a in alerts[:3]]
		prefix = f"تنبيه جوي ({len(alerts)}): "
		return prefix + " | ".join(items)
	items_en = [f"{a.location_name}: {a.title_en} ({a.detail_en})" for a in alerts[:3]]
	return f"Severe Weather Alert ({len(alerts)}): " + " | ".join(items_en)


def format_alerts_text(alerts: Sequence[SevereWeatherAlert], lang_preference: str = "auto") -> str:
	"""Plain-text severe weather alerts report for clipboard export."""
	_tr, lang = get_translator(lang_preference)
	header = (
		"سجل التنبيهات والظواهر الجوية القاسية النشطة"
		if lang == "ar"
		else "Active Severe Weather & Air Quality Alerts"
	)
	lines = [f"=== {header} ===", ""]
	if not alerts:
		lines.append(format_alerts_spoken(alerts, lang_preference))
		return "\n".join(lines)

	for a in alerts:
		if lang == "ar":
			lines.append(f"* [{a.location_name}] {a.title_ar}: {a.detail_ar}")
		else:
			lines.append(f"* [{a.location_name}] {a.title_en}: {a.detail_en}")
	return "\n".join(lines)


def format_alerts_html(alerts: Sequence[SevereWeatherAlert], lang_preference: str = "auto") -> str:
	"""Accessible semantic HTML report of active severe weather alerts."""
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	plain_text = format_alerts_text(alerts, lang_preference)
	title = (
		"التنبيهات والظواهر الجوية القاسية النشطة"
		if lang == "ar"
		else "Active Severe Weather & Air Quality Alerts"
	)

	if not alerts:
		msg = e(format_alerts_spoken(alerts, lang_preference))
		body = f"<h1>{e(title)}</h1><p>{msg}</p>"
	else:
		rows = []
		for a in alerts:
			t_lbl = a.title_ar if lang == "ar" else a.title_en
			d_lbl = a.detail_ar if lang == "ar" else a.detail_en
			rows.append(
				"<tr>"
				f"<th scope=\"row\">{e(a.location_name)}</th>"
				f"<td>{e(t_lbl)}</td>"
				f"<td>{e(_short_time(a.peak_time))}</td>"
				f"<td>{e(d_lbl)}</td>"
				"</tr>"
			)
		body = (
			f"<h1>{e(title)} ({len(alerts)})</h1>"
			f"{_build_copy_script_and_button(plain_text, tr)}"
			f"<table border=\"1\"><caption>{e(title)}</caption>"
			"<thead><tr>"
			f"<th scope=\"col\">{e(tr('Location'))}</th>"
			f"<th scope=\"col\">{'نوع التنبيه' if lang == 'ar' else 'Alert Type'}</th>"
			f"<th scope=\"col\">{'وقت الذروة' if lang == 'ar' else 'Peak Time'}</th>"
			f"<th scope=\"col\">{'التفاصيل' if lang == 'ar' else 'Details'}</th>"
			f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
		)

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>{body}</body></html>"
	)


def _resolve_location_utc_offset_seconds(
	loc: SavedLocation,
	cached_report: Optional[ForecastReport] = None,
	now_utc: Optional[datetime] = None,
) -> int:
	"""Resolves the location's current UTC offset without requiring a network call."""
	if cached_report is not None and cached_report.utc_offset_seconds is not None:
		return int(cached_report.utc_offset_seconds)
	tz_name = (getattr(loc, "timezone", "") or "").strip()
	ref_utc = now_utc or datetime.now(dt_timezone.utc)
	if tz_name and tz_name.lower() != "auto":
		try:
			from zoneinfo import ZoneInfo

			off = ref_utc.astimezone(ZoneInfo(tz_name)).utcoffset()
			if off is not None:
				return int(off.total_seconds())
		except Exception:
			pass
	if not tz_name or tz_name.lower() == "auto":
		try:
			local_off = ref_utc.astimezone().utcoffset()
			if local_off is not None:
				return int(local_off.total_seconds())
		except Exception:
			pass
	return int(round(float(loc.longitude) / 15.0) * 3600)


class SevereWeatherAlertMonitor:
	"""Clean-shutdown background monitor polling saved locations for severe weather hazards and prayer/twilight times."""

	def __init__(
		self,
		store: ConfigStore,
		client: OpenMeteoClient,
		sound_manager: WeatherSoundManager,
		on_alert_callback: Callable[[List[SevereWeatherAlert]], None],
		deduplicator: Optional[AlertDeduplicator] = None,
		initial_delay_seconds: float = DEFAULT_INITIAL_DELAY_SECONDS,
		earthquake_client: Optional[EarthquakeClient] = None,
		space_weather_client: Optional[SpaceWeatherClient] = None,
		disasters_client: Optional[DisastersClient] = None,
		prayer_poll_interval_seconds: float = DEFAULT_PRAYER_POLL_INTERVAL_SECONDS,
		on_scheduled_podcast_callback: Optional[Callable[[], None]] = None,
	) -> None:
		self.store = store
		self.client = client
		self.sound_manager = sound_manager
		self._on_alert = on_alert_callback
		self._on_scheduled_podcast = on_scheduled_podcast_callback
		self.deduplicator = deduplicator or AlertDeduplicator()
		self._initial_delay = float(initial_delay_seconds)
		self._prayer_poll_interval = max(0.05, float(prayer_poll_interval_seconds))
		self.earthquake_client = earthquake_client or EarthquakeClient()
		self.space_weather_client = space_weather_client or SpaceWeatherClient()
		self.disasters_client = disasters_client or DisastersClient()

		self._stop_event = threading.Event()
		self._wake_event = threading.Event()
		self._lock = threading.Lock()
		self._thread: Optional[threading.Thread] = None
		self._latest_active_alerts: List[SevereWeatherAlert] = []

	@property
	def is_running(self) -> bool:
		t = self._thread
		return bool(t is not None and t.is_alive() and not self._stop_event.is_set())

	def get_latest_alerts(self) -> List[SevereWeatherAlert]:
		with self._lock:
			return list(self._latest_active_alerts)

	def start(self) -> None:
		with self._lock:
			if self._thread is not None and self._thread.is_alive():
				return
			self._stop_event.clear()
			self._wake_event.clear()
			t = threading.Thread(target=self._run_loop, name="GWM-SevereAlertMonitor", daemon=True)
			self._thread = t
			t.start()

	def stop(self, timeout: float = 1.5) -> None:
		"""Signals immediate shutdown and joins background thread safely for NVDA termination."""
		self._stop_event.set()
		self._wake_event.set()
		with self._lock:
			t = self._thread
			self._thread = None
		if t is not None and t.is_alive() and t is not threading.current_thread():
			t.join(timeout=timeout)

	def notify_settings_changed(self) -> None:
		self._wake_event.set()

	def _target_locations(self) -> List[SavedLocation]:
		if self.store.alert_scope == "all":
			return self.store.list_locations()
		active = self.store.get_active_location()
		return [active] if active is not None else []

	def scan_locations(
		self,
		locations: Optional[Sequence[SavedLocation]] = None,
		force_refresh: bool = False,
	) -> List[SevereWeatherAlert]:
		"""Synchronously scans the specified (or configured) locations and returns all active alerts."""
		targets = list(locations) if locations is not None else self._target_locations()
		if not targets:
			return []

		units = UnitPreferences(
			temperature=self.store.temperature_unit,
			wind_speed=self.store.wind_speed_unit,
			pressure=self.store.pressure_unit,
			precipitation=self.store.precipitation_unit,
			hourly_hours=self.store.hourly_hours,
		)
		model_id = self.store.active_model
		found: List[SevereWeatherAlert] = []
		eq_nearby_on = bool(getattr(self.store, "earthquake_nearby_alerts_enabled", True))
		eq_global_on = bool(getattr(self.store, "earthquake_global_alerts_enabled", True))
		eq_radius = float(getattr(self.store, "earthquake_radius_km", 500))
		eq_min_mag = float(getattr(self.store, "earthquake_min_alert_mag", 3.5))
		eq_source = str(getattr(self.store, "earthquake_source", "both") or "both")
		global_eq_checked = False

		for loc in targets:
			if self._stop_event.is_set():
				break
			syn_ds: Optional[SynopticDataset] = None
			fc_rep: Optional[ForecastReport] = None
			cur_idx: Optional[int] = None
			try:
				syn_ds = self.client.fetch_synoptic_data(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					model_id=model_id,
					timezone=loc.timezone,
					force_refresh=force_refresh,
				)
				fc_rep = syn_ds.report
				cur_idx = syn_ds.current_hour_index
			except Exception:
				try:
					fc_rep = self.client.fetch_forecast(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						model_id=model_id,
						timezone=loc.timezone,
						force_refresh=force_refresh,
					)
				except Exception:
					fc_rep = None

			if self._stop_event.is_set():
				break

			aq_rep: Optional[AirQualityReport] = None
			try:
				aq_rep = self.client.fetch_air_quality(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					timezone=loc.timezone,
					force_refresh=force_refresh,
				)
			except Exception:
				aq_rep = None

			loc_alerts = evaluate_severe_alerts(
				location_id=loc.id,
				location_name=loc.display_name(),
				forecast_report=fc_rep,
				air_quality_report=aq_rep,
				cur_hour_index=cur_idx,
				units=units,
			)
			if getattr(self.store, "eclipse_alerts_enabled", True):
				try:
					ec_alerts = evaluate_eclipse_alerts(
						location_id=loc.id,
						location_name=loc.display_name(),
						latitude=loc.latitude,
						longitude=loc.longitude,
						timezone_name=(fc_rep.timezone if fc_rep is not None else loc.timezone),
						utc_offset_seconds=(fc_rep.utc_offset_seconds if fc_rep is not None else None),
					)
					loc_alerts.extend(ec_alerts)
				except Exception:
					pass

			if eq_nearby_on or (eq_global_on and not global_eq_checked):
				try:
					check_glob_now = eq_global_on and not global_eq_checked
					nearby_eqs, global_eqs = self.earthquake_client.fetch_recent_for_alerts(
						latitude=loc.latitude,
						longitude=loc.longitude,
						radius_km=eq_radius,
						min_nearby_mag=eq_min_mag,
						check_nearby=eq_nearby_on,
						check_global=check_glob_now,
						global_min_mag=6.5,
						source_mode=eq_source,
						lookback_hours=2.0,
					)
					if check_glob_now:
						global_eq_checked = True
					loc_alerts.extend(
						evaluate_earthquake_alerts(
							location_id=loc.id,
							location_name=loc.display_name(),
							latitude=loc.latitude,
							longitude=loc.longitude,
							nearby_events=nearby_eqs,
							global_events=global_eqs,
							min_nearby_mag=eq_min_mag,
							global_min_mag=6.5,
							include_nearby=eq_nearby_on,
							include_global_tsunami=check_glob_now,
						)
					)
				except Exception:
					pass

			if getattr(self.store, "prayer_alerts_enabled", False) or getattr(
				self.store, "twilight_alerts_enabled", False
			):
				try:
					from .prayer_twilight import calculate_prayer_and_twilight

					utc_off = _resolve_location_utc_offset_seconds(loc, fc_rep)
					now_utc = datetime.now(dt_timezone.utc)
					local_sec = int(now_utc.timestamp()) + utc_off
					local_dt = datetime.fromtimestamp(local_sec, tz=dt_timezone.utc)
					pt = calculate_prayer_and_twilight(
						location_name=loc.display_name(),
						latitude=loc.latitude,
						longitude=loc.longitude,
						target_date=local_dt.date(),
						utc_offset_seconds=utc_off,
						method_id=getattr(self.store, "prayer_method", "egypt"),
						asr_madhhab=getattr(self.store, "prayer_asr_madhhab", "standard"),
					)
					loc_alerts.extend(
						evaluate_prayer_and_twilight_alerts(
							location_id=loc.id,
							location_name=loc.display_name(),
							prayer_times=pt,
							now_local_minutes=local_dt.hour * 60 + local_dt.minute,
							target_date=local_dt.date().isoformat(),
							prayer_enabled=bool(getattr(self.store, "prayer_alerts_enabled", False)),
							prayer_lead_minutes=int(getattr(self.store, "prayer_alert_lead_minutes", 0)),
							twilight_enabled=bool(getattr(self.store, "twilight_alerts_enabled", False)),
						)
					)
				except Exception:
					pass

			found.extend(loc_alerts)

		if (
			not self._stop_event.is_set()
			and getattr(self.store, "space_weather_alerts_enabled", False)
			and targets
		):
			try:
				sw_report = self.space_weather_client.fetch_space_weather(force_refresh=force_refresh)
				found.extend(evaluate_space_weather_alerts(sw_report))
			except Exception:
				pass

		if (
			not self._stop_event.is_set()
			and getattr(self.store, "disaster_alerts_enabled", False)
			and targets
		):
			try:
				primary_loc = targets[0]
				dis_rep = self.disasters_client.fetch_disasters(
					latitude=primary_loc.latitude,
					longitude=primary_loc.longitude,
					location_name=primary_loc.display_name(),
					force_refresh=force_refresh,
				)
				found.extend(
					evaluate_disaster_alerts(
						location_id=primary_loc.id,
						location_name=primary_loc.display_name(),
						disasters_report=dis_rep,
					)
				)
			except Exception:
				pass

		with self._lock:
			self._latest_active_alerts = list(found)
		return found

	def scan_prayer_and_twilight_only(
		self,
		locations: Optional[Sequence[SavedLocation]] = None,
		now_utc: Optional[datetime] = None,
	) -> List[SevereWeatherAlert]:
		"""Fast, 100%-offline check for daily prayer times & astronomical twilight (no network calls)."""
		prayer_on = bool(getattr(self.store, "prayer_alerts_enabled", False))
		twilight_on = bool(getattr(self.store, "twilight_alerts_enabled", False))
		if not prayer_on and not twilight_on:
			return []
		targets = list(locations) if locations is not None else self._target_locations()
		if not targets:
			return []

		from .prayer_twilight import calculate_prayer_and_twilight

		ref_utc = now_utc or datetime.now(dt_timezone.utc)
		lead_min = int(getattr(self.store, "prayer_alert_lead_minutes", 0))
		method_id = getattr(self.store, "prayer_method", "egypt")
		madhhab = getattr(self.store, "prayer_asr_madhhab", "standard")
		found: List[SevereWeatherAlert] = []

		for loc in targets:
			if self._stop_event.is_set():
				break
			try:
				cached_fc = self.client.cache.get(loc.latitude, loc.longitude, self.store.active_model)
			except Exception:
				cached_fc = None
			try:
				utc_off = _resolve_location_utc_offset_seconds(
					loc,
					cached_fc if isinstance(cached_fc, ForecastReport) else None,
					now_utc=ref_utc,
				)
				local_dt = datetime.fromtimestamp(int(ref_utc.timestamp()) + utc_off, tz=dt_timezone.utc)
				pt = calculate_prayer_and_twilight(
					location_name=loc.display_name(),
					latitude=loc.latitude,
					longitude=loc.longitude,
					target_date=local_dt.date(),
					utc_offset_seconds=utc_off,
					method_id=method_id,
					asr_madhhab=madhhab,
				)
				found.extend(
					evaluate_prayer_and_twilight_alerts(
						location_id=loc.id,
						location_name=loc.display_name(),
						prayer_times=pt,
						now_local_minutes=local_dt.hour * 60 + local_dt.minute,
						target_date=local_dt.date().isoformat(),
						prayer_enabled=prayer_on,
						prayer_lead_minutes=lead_min,
						twilight_enabled=twilight_on,
					)
				)
			except Exception:
				continue
		return found

	def _wait_interruptible(self, seconds: float) -> bool:
		"""Waits up to `seconds`, returning True if stop was requested."""
		self._wake_event.wait(timeout=max(0.0, seconds))
		self._wake_event.clear()
		return self._stop_event.is_set()

	def _run_loop(self) -> None:
		if self._initial_delay > 0:
			if self._wait_interruptible(self._initial_delay):
				return

		next_weather_scan_at = 0.0
		while not self._stop_event.is_set():
			now_mono = time.monotonic()
			prayer_or_twilight_on = bool(
				getattr(self.store, "prayer_alerts_enabled", False)
				or getattr(self.store, "twilight_alerts_enabled", False)
			)
			podcast_on = bool(getattr(self.store, "podcast_enabled", False)) and (
				self._on_scheduled_podcast is not None
			)

			# 1. Heavy network weather/earthquake/disaster scan every alert_interval_minutes
			if self.store.alerts_enabled and now_mono >= next_weather_scan_at:
				try:
					active_alerts = self.scan_locations(force_refresh=False)
					if not self._stop_event.is_set() and active_alerts:
						new_alerts = self.deduplicator.filter_new_or_escalated(active_alerts)
						from .quiet_hours import filter_alerts_for_quiet_hours

						new_alerts = filter_alerts_for_quiet_hours(
							new_alerts,
							enabled=bool(getattr(self.store, "quiet_hours_enabled", False)),
							start_hm=str(getattr(self.store, "quiet_hours_start", "23:00")),
							end_hm=str(getattr(self.store, "quiet_hours_end", "07:00")),
							allow_critical=bool(getattr(self.store, "quiet_hours_allow_critical", True)),
							mute_prayer=bool(getattr(self.store, "quiet_hours_mute_prayer", False)),
						)
						if new_alerts:
							self._on_alert(new_alerts)
				except Exception:
					pass
				interval_sec = float(self.store.alert_interval_minutes) * 60.0
				next_weather_scan_at = time.monotonic() + interval_sec
			elif prayer_or_twilight_on:
				# 2. Fast offline 30-second prayer/twilight check (independent of severe weather alerts)
				try:
					pt_alerts = self.scan_prayer_and_twilight_only()
					if not self._stop_event.is_set() and pt_alerts:
						new_pt = self.deduplicator.filter_new_or_escalated(pt_alerts)
						from .quiet_hours import filter_alerts_for_quiet_hours

						new_pt = filter_alerts_for_quiet_hours(
							new_pt,
							enabled=bool(getattr(self.store, "quiet_hours_enabled", False)),
							start_hm=str(getattr(self.store, "quiet_hours_start", "23:00")),
							end_hm=str(getattr(self.store, "quiet_hours_end", "07:00")),
							allow_critical=bool(getattr(self.store, "quiet_hours_allow_critical", True)),
							mute_prayer=bool(getattr(self.store, "quiet_hours_mute_prayer", False)),
						)
						if new_pt:
							self._on_alert(new_pt)
				except Exception:
					pass

			if podcast_on and not self._stop_event.is_set():
				try:
					from .weather_podcast import should_run_scheduled_podcast

					if should_run_scheduled_podcast(
						enabled=True,
						scheduled_hm=getattr(self.store, "podcast_time_hm", "07:00"),
						last_podcast_date=getattr(self.store, "last_podcast_date", ""),
					):
						self._on_scheduled_podcast()  # type: ignore[misc]
				except Exception:
					pass

			if prayer_or_twilight_on or podcast_on:
				sleep_sec = self._prayer_poll_interval
				if self.store.alerts_enabled and next_weather_scan_at > 0.0:
					rem = max(0.05, next_weather_scan_at - time.monotonic())
					sleep_sec = min(sleep_sec, rem)
			else:
				interval_sec = float(self.store.alert_interval_minutes) * 60.0
				sleep_sec = max(0.05, next_weather_scan_at - time.monotonic()) if (self.store.alerts_enabled and next_weather_scan_at > 0.0) else interval_sec

			if self._wait_interruptible(sleep_sec):
				return
