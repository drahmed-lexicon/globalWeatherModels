# -*- coding: utf-8 -*-
"""Multi-City Dashboard & Point-to-Point Travel Weather Planner (`travel_planner.py`) for NVDA (v1.7.0).

Supports two operational modes (`NVDA+W` -> `T`):
  1. `route`     - Origin-to-Destination Travel Comparison (temperature contrast, clothing advice,
                   fog/visibility hazards, rain/thunderstorms, gale winds, and desert dust alerts).
  2. `dashboard` - Unified Comparison Table across all Saved Locations simultaneously.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import html
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence

from .weather_data import (
	AirQualityReport,
	ForecastReport,
	UnitPreferences,
	_build_copy_script_and_button,
	degrees_to_compass,
	describe_wmo_code,
	format_pct,
	format_precip,
	format_pressure,
	format_temp,
	format_visibility,
	format_wind_speed,
	get_translator,
)


@dataclass
class CityTravelSnapshot:
	"""Combined meteorological and dust/air-quality snapshot for a single city."""

	name: str
	latitude: float
	longitude: float
	report: ForecastReport
	air_quality: Optional[AirQualityReport] = None

	@property
	def current_dust_ugm3(self) -> Optional[float]:
		if self.air_quality is None:
			return None
		return self.air_quality.current.dust_ugm3

	@property
	def peak_24h_dust_ugm3(self) -> Optional[float]:
		if self.air_quality is None or not self.air_quality.hourly:
			return self.current_dust_ugm3
		vals = [hp.dust_ugm3 for hp in self.air_quality.hourly[:24] if hp.dust_ugm3 is not None]
		return max(vals) if vals else self.current_dust_ugm3

	@property
	def today_max_c(self) -> Optional[float]:
		if self.report.daily and self.report.daily[0].temp_max_c is not None:
			return self.report.daily[0].temp_max_c
		return self.report.current.temperature_c

	@property
	def today_min_c(self) -> Optional[float]:
		if self.report.daily and self.report.daily[0].temp_min_c is not None:
			return self.report.daily[0].temp_min_c
		return self.report.current.temperature_c

	@property
	def today_precip_mm(self) -> float:
		if self.report.daily and self.report.daily[0].precip_sum_mm is not None:
			return float(self.report.daily[0].precip_sum_mm)
		return float(self.report.current.precipitation_mm or 0.0)

	@property
	def today_max_wind_kmh(self) -> Optional[float]:
		if self.report.daily and self.report.daily[0].wind_max_kmh is not None:
			return self.report.daily[0].wind_max_kmh
		return self.report.current.wind_speed_kmh


@dataclass
class TravelComparisonReport:
	"""Structured output for either Point-to-Point Route or All-Cities Dashboard comparison."""

	mode: str  # "route" | "dashboard"
	cities: List[CityTravelSnapshot]
	advisories_ar: List[str] = field(default_factory=list)
	advisories_en: List[str] = field(default_factory=list)


def fetch_city_snapshots_parallel(
	client: Any,
	locations: Sequence[Any],
	model_id: str = "best_match",
	include_air_quality: bool = True,
	force_refresh: bool = False,
) -> List[CityTravelSnapshot]:
	"""Fetches weather (and optional air quality/dust) concurrently for `locations`, preserving order."""
	results: Dict[int, CityTravelSnapshot] = {}
	lock = threading.Lock()

	def _worker(idx: int, loc: Any) -> None:
		name = loc.display_name() if hasattr(loc, "display_name") else str(getattr(loc, "name", "City"))
		lat = float(loc.latitude)
		lon = float(loc.longitude)
		tz = str(getattr(loc, "timezone", "auto") or "auto")
		rep = client.fetch_forecast(
			latitude=lat,
			longitude=lon,
			location_name=name,
			model_id=model_id,
			timezone=tz,
			force_refresh=force_refresh,
		)
		aq: Optional[AirQualityReport] = None
		if include_air_quality:
			try:
				aq = client.fetch_air_quality(
					latitude=lat,
					longitude=lon,
					location_name=name,
					timezone=tz,
					force_refresh=force_refresh,
				)
			except Exception:
				aq = None
		snap = CityTravelSnapshot(name=name, latitude=lat, longitude=lon, report=rep, air_quality=aq)
		with lock:
			results[idx] = snap

	threads = [
		threading.Thread(target=_worker, args=(i, loc), daemon=True)
		for i, loc in enumerate(locations)
	]
	for t in threads:
		t.start()
	for t in threads:
		t.join(timeout=25.0)

	return [results[i] for i in range(len(locations)) if i in results]


def build_travel_comparison(
	cities: Sequence[CityTravelSnapshot],
	mode: str = "route",
	units: Optional[UnitPreferences] = None,
) -> TravelComparisonReport:
	"""Analyzes hazards, temperature contrasts, and travel recommendations across `cities`."""
	unit_prefs = units or UnitPreferences()
	tr_ar, _ = get_translator("ar")
	tr_en, _ = get_translator("en")
	city_list = list(cities)
	adv_ar: List[str] = []
	adv_en: List[str] = []

	# 1. Origin vs Destination clothing & thermal contrast (in route mode or across extremes)
	if len(city_list) >= 2:
		if mode == "route":
			orig, dest = city_list[0], city_list[1]
			t_orig = orig.report.current.temperature_c
			t_dest = dest.report.current.temperature_c
			if t_orig is not None and t_dest is not None:
				diff_c = t_dest - t_orig
				if abs(diff_c) >= 6.0:
					mag_ar = f"{abs(diff_c) * (1.8 if unit_prefs.temperature == 'fahrenheit' else 1.0):.1f} {tr_ar('°F') if unit_prefs.temperature == 'fahrenheit' else tr_ar('°C')}"
					mag_en = f"{abs(diff_c) * (1.8 if unit_prefs.temperature == 'fahrenheit' else 1.0):.1f} {tr_en('°F') if unit_prefs.temperature == 'fahrenheit' else tr_en('°C')}"
					if diff_c < 0:
						adv_ar.append(
							f"فارق حراري كبير عند السفر: الوجهة ({dest.name}) أبرد من نقطة الانطلاق ({orig.name}) بمقدار {mag_ar}؛ يُنصح باصطحاب ملابس دافئة أو شتوية عند الوصول."
						)
						adv_en.append(
							f"Notable temperature drop: Destination ({dest.name}) is {mag_en} cooler than Origin ({orig.name}); pack warmer clothing layers for arrival."
						)
					else:
						adv_ar.append(
							f"فارق حراري ملحوظ عند السفر: الوجهة ({dest.name}) أدفأ من نقطة الانطلاق ({orig.name}) بمقدار {mag_ar}؛ يُنصح بارتداء ملابس أخف والحرص على الترطيب."
						)
						adv_en.append(
							f"Notable temperature rise: Destination ({dest.name}) is {mag_en} warmer than Origin ({orig.name}); lighter attire and hydration are advised."
						)
		else:
			valid_t = [c for c in city_list if c.report.current.temperature_c is not None]
			if len(valid_t) >= 2:
				warmest = max(valid_t, key=lambda c: float(c.report.current.temperature_c or 0.0))
				coolest = min(valid_t, key=lambda c: float(c.report.current.temperature_c or 0.0))
				spread_c = float(warmest.report.current.temperature_c or 0.0) - float(coolest.report.current.temperature_c or 0.0)
				if spread_c >= 6.0:
					adv_ar.append(
						f"أدفأ المناطق حاليًا هي {warmest.name} ({format_temp(warmest.report.current.temperature_c, unit_prefs, tr_ar)})، "
						f"بينما أبردها {coolest.name} ({format_temp(coolest.report.current.temperature_c, unit_prefs, tr_ar)})."
					)
					adv_en.append(
						f"Warmest saved city right now is {warmest.name} ({format_temp(warmest.report.current.temperature_c, unit_prefs, tr_en)}), "
						f"while the coolest is {coolest.name} ({format_temp(coolest.report.current.temperature_c, unit_prefs, tr_en)})."
					)

	# 2. Per-city hazard checks (fog, storms, heavy rain, high wind, dust)
	for c in city_list:
		cur = c.report.current
		wmo = cur.weather_code
		today_wmo = c.report.daily[0].weather_code if c.report.daily else None
		codes = {x for x in (wmo, today_wmo) if x is not None}

		# Fog / low visibility
		if codes.intersection({45, 48}) or (cur.visibility_m is not None and cur.visibility_m < 2000.0):
			adv_ar.append(
				f"تحذير مروري في {c.name}: ضباب أو تدنٍّ في مدى الرؤية الأفقية ({format_visibility(cur.visibility_m, tr_ar)})؛ يُرجى توخي الحذر الشديد أثناء القيادة."
			)
			adv_en.append(
				f"Visibility hazard in {c.name}: Fog or reduced visibility ({format_visibility(cur.visibility_m, tr_en)}); drive with extra caution."
			)

		# Thunderstorms or significant rain
		if codes.intersection({95, 96, 99}):
			adv_ar.append(
				f"تنبيه عواصف رعدية في {c.name}: نشاط رعدي متوقع قد يؤثر على حركة الطيران والسفر البري."
			)
			adv_en.append(
				f"Thunderstorm alert in {c.name}: Convective storm activity may affect flights and road travel."
			)
		elif c.today_precip_mm >= 5.0:
			p_ar = format_precip(c.today_precip_mm, unit_prefs, tr_ar)
			p_en = format_precip(c.today_precip_mm, unit_prefs, tr_en)
			adv_ar.append(
				f"هطولات مطرية مؤثرة في {c.name} بمجموع يقارب {p_ar} اليوم؛ يُنصح بالحذر من انزلاق الطرقات."
			)
			adv_en.append(
				f"Notable rainfall in {c.name} (~{p_en} today); expect wet and potentially slick roads."
			)

		# Strong winds / gusts
		max_w = max(float(c.today_max_wind_kmh or 0.0), float(cur.wind_gusts_kmh or 0.0))
		if max_w >= 45.0:
			w_ar = format_wind_speed(max_w, unit_prefs, tr_ar)
			w_en = format_wind_speed(max_w, unit_prefs, tr_en)
			adv_ar.append(
				f"رياح نشطة إلى قوية في {c.name} تصل سرعتها/هباتها إلى {w_ar}؛ انتبه من الرياح الجانبية على الطرق السريعة."
			)
			adv_en.append(
				f"Strong winds/gusts in {c.name} reaching {w_en}; watch for crosswinds on open highways."
			)

		# Desert dust / air quality
		pk_dust = c.peak_24h_dust_ugm3
		if pk_dust is not None and pk_dust >= 100.0:
			sev_ar = "عاصفة ترابية / غبار كثيف" if pk_dust >= 200.0 else "موجة غبار وأتربة مثارة"
			sev_en = "dense dust storm" if pk_dust >= 200.0 else "elevated airborne dust"
			adv_ar.append(
				f"تنبيه غبار في {c.name}: {sev_ar} (بتركيز يصل إلى {pk_dust:.0f} ميكروغرام/م³) قد يحد من الرؤية ويزعج مرضى الحساسية."
			)
			adv_en.append(
				f"Dust advisory in {c.name}: {sev_en} (peaking near {pk_dust:.0f} µg/m³) may reduce visibility and affect respiratory health."
			)

	if not adv_ar:
		adv_ar.append(
			"الأجواء مواتية ومستقرة إجمالًا للسفر والتنقل بين المناطق المحددة دون رصد مخاطر جوية أو ترابية حادة."
		)
		adv_en.append(
			"Overall weather and visibility conditions look favorable for travel across the selected cities with no severe hazards detected."
		)

	return TravelComparisonReport(
		mode=mode,
		cities=city_list,
		advisories_ar=adv_ar,
		advisories_en=adv_en,
	)


def format_travel_report_text(
	comparison: TravelComparisonReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	if comparison.mode == "route" and len(comparison.cities) >= 2:
		title = (
			f"تقرير السفر الجوي: من {comparison.cities[0].name} إلى {comparison.cities[1].name}"
			if lang == "ar"
			else f"Travel Weather Report: {comparison.cities[0].name} to {comparison.cities[1].name}"
		)
	else:
		title = (
			"لوحة مقارنة الطقس لجميع المناطق المحفوظة"
			if lang == "ar"
			else "Saved Locations Weather Comparison Dashboard"
		)

	lines: List[str] = [f"=== {title} ===", ""]
	advs = comparison.advisories_ar if lang == "ar" else comparison.advisories_en
	lines.append("--- توصيات وتنبيهات السفر ---" if lang == "ar" else "--- Travel Recommendations & Advisories ---")
	for a in advs:
		lines.append(f"* {a}")
	lines.append("")

	for idx, c in enumerate(comparison.cities):
		cur = c.report.current
		role = ""
		if comparison.mode == "route" and idx == 0:
			role = " [نقطة الانطلاق]" if lang == "ar" else " [Origin]"
		elif comparison.mode == "route" and idx == 1:
			role = " [الوجهة]" if lang == "ar" else " [Destination]"

		dust_val = f"{c.current_dust_ugm3:.0f} µg/m³" if c.current_dust_ugm3 is not None else tr("N/A")
		lines.append(
			f"- {c.name}{role}: {describe_wmo_code(cur.weather_code, tr)} | "
			f"{tr('Temperature')}: {format_temp(cur.temperature_c, units, tr)} "
			f"({format_temp(c.today_max_c, units, tr)} / {format_temp(c.today_min_c, units, tr)}) | "
			f"{tr('Wind')}: {format_wind_speed(cur.wind_speed_kmh, units, tr)} {degrees_to_compass(cur.wind_direction_deg, tr)} | "
			f"{tr('Precipitation')}: {format_precip(c.today_precip_mm, units, tr)} | "
			f"{'الغبار' if lang == 'ar' else 'Dust'}: {dust_val}"
		)
	return "\n".join(lines).strip()


def format_travel_report_html(
	comparison: TravelComparisonReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	plain = format_travel_report_text(comparison, units, lang_preference)

	if comparison.mode == "route" and len(comparison.cities) >= 2:
		title = (
			f"تقرير السفر الجوي: من {comparison.cities[0].name} إلى {comparison.cities[1].name}"
			if lang == "ar"
			else f"Travel Weather Planner: {comparison.cities[0].name} to {comparison.cities[1].name}"
		)
	else:
		title = (
			"لوحة مقارنة الطقس لجميع المناطق المحفوظة"
			if lang == "ar"
			else "All Saved Locations Weather Comparison"
		)

	h_adv = "توصيات وتنبيهات السفر" if lang == "ar" else "Travel Advisories & Recommendations"
	h_tbl = "جدول المقارنة الجوية بين المدن" if lang == "ar" else "City-by-City Weather & Dust Comparison"
	advs = comparison.advisories_ar if lang == "ar" else comparison.advisories_en
	adv_html = "".join(f"<li>{e(a)}</li>" for a in advs)

	if lang == "ar":
		cols = (
			"المدينة",
			"الحالة الجوية",
			"الحرارة الحالية",
			"العظمى / الصغرى اليوم",
			"الرياح والاتجاه",
			"مجموع الهطول اليوم",
			"تركيز الغبار (الحالي / الذروة)",
			"الرؤية والضغط",
		)
	else:
		cols = (
			"City",
			"Condition",
			"Current Temp",
			"Today High / Low",
			"Wind & Direction",
			"Today Precip",
			"Dust (Now / 24h Peak)",
			"Visibility & Pressure",
		)

	ths = "".join(f"<th scope=\"col\">{e(col)}</th>" for col in cols)
	rows: List[str] = []
	for idx, c in enumerate(comparison.cities):
		cur = c.report.current
		label = c.name
		if comparison.mode == "route" and idx == 0:
			label = f"{c.name} ({'الانطلاق' if lang == 'ar' else 'Origin'})"
		elif comparison.mode == "route" and idx == 1:
			label = f"{c.name} ({'الوجهة' if lang == 'ar' else 'Destination'})"

		if c.current_dust_ugm3 is not None or c.peak_24h_dust_ugm3 is not None:
			now_d = f"{c.current_dust_ugm3:.0f}" if c.current_dust_ugm3 is not None else "-"
			pk_d = f"{c.peak_24h_dust_ugm3:.0f}" if c.peak_24h_dust_ugm3 is not None else "-"
			dust_cell = f"{now_d} / {pk_d} µg/m³"
		else:
			dust_cell = tr("N/A")

		wind_cell = f"{format_wind_speed(cur.wind_speed_kmh, units, tr)} ({degrees_to_compass(cur.wind_direction_deg, tr)})"
		vis_press = f"{format_visibility(cur.visibility_m, tr)} | {format_pressure(cur.pressure_msl_hpa, units, tr)}"
		rows.append(
			f"<tr><th scope=\"row\">{e(label)}</th>"
			f"<td>{e(describe_wmo_code(cur.weather_code, tr))}</td>"
			f"<td>{e(format_temp(cur.temperature_c, units, tr))}</td>"
			f"<td>{e(format_temp(c.today_max_c, units, tr))} / {e(format_temp(c.today_min_c, units, tr))}</td>"
			f"<td>{e(wind_cell)}</td>"
			f"<td>{e(format_precip(c.today_precip_mm, units, tr))}</td>"
			f"<td>{e(dust_cell)}</td>"
			f"<td>{e(vis_press)}</td></tr>"
		)

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"{_build_copy_script_and_button(plain, tr)}"
		f"<h2>{e(h_adv)}</h2><ul>{adv_html}</ul>"
		f"<h2>{e(h_tbl)}</h2>"
		f"<table border=\"1\"><caption>{e(h_tbl)}</caption>"
		f"<thead><tr>{ths}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
		"</body></html>"
	)
