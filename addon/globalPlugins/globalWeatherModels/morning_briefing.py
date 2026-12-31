# -*- coding: utf-8 -*-
"""Automatic Daily Morning Weather Briefing (`morning_briefing.py`) for NVDA (v1.7.0).

Delivers a concise, friendly morning weather summary once per calendar day when NVDA
starts during the user's configured morning window (e.g. 05:00–11:00), via:
  - Fast NVDA synthesizer speech (`nvda`)
  - Online human neural/AI announcer voice without music (`narrator`)
  - Full radio morning broadcast with human announcer + gentle background music (`narrator_music`)
"""

from __future__ import annotations

from datetime import datetime
import threading
from typing import Any, Callable, List, Optional

from .activity_indexes import (
	ACTIVITY_INDEX_KEYS,
	compute_activity_indexes,
	format_activity_indexes_brief_summary,
)
from .alert_monitor import evaluate_severe_alerts
from .astronomy import (
	HIJRI_SIGHTING_NOTE_AR,
	HIJRI_SIGHTING_NOTE_EN,
	format_hijri_for_report,
)
from .weather_data import (
	AirQualityReport,
	ForecastReport,
	UnitPreferences,
	describe_wmo_code,
	format_precip,
	format_temp,
	format_wind_speed,
	get_translator,
)

MORNING_DELIVERY_MODES = ("nvda", "narrator", "narrator_music")


def should_trigger_morning_briefing(
	enabled: bool,
	now_dt: datetime,
	start_hour: int,
	end_hour: int,
	last_briefing_date: str,
) -> bool:
	"""Returns True if morning briefing is enabled, `now_dt` falls inside `[start_hour, end_hour)`,
	and no briefing has been delivered yet on `now_dt`'s calendar date (`YYYY-MM-DD`).
	"""
	if not enabled:
		return False
	s_hr = max(0, min(23, int(start_hour)))
	e_hr = max(1, min(24, int(end_hour)))
	if e_hr <= s_hr:
		e_hr = min(24, s_hr + 1)

	today_iso = now_dt.strftime("%Y-%m-%d")
	if (last_briefing_date or "").strip() == today_iso:
		return False

	return s_hr <= now_dt.hour < e_hr


def compose_morning_briefing_script(
	report: ForecastReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
	air_quality: Optional[AirQualityReport] = None,
	activity_summary: Optional[str] = None,
) -> str:
	"""Composes a crisp, natural morning weather briefing with today's highs/lows and top alert."""
	tr, lang = get_translator(lang_preference)
	cur = report.current
	today = report.daily[0] if report.daily else None

	cond_now = describe_wmo_code(cur.weather_code, tr)
	temp_now = format_temp(cur.temperature_c, units, tr)

	today_cond = describe_wmo_code(today.weather_code, tr) if (today and today.weather_code is not None) else cond_now
	tmax_str = format_temp(today.temp_max_c, units, tr) if today else temp_now
	tmin_str = format_temp(today.temp_min_c, units, tr) if today else temp_now
	wind_str = format_wind_speed(
		(today.wind_max_kmh if (today and today.wind_max_kmh is not None) else cur.wind_speed_kmh),
		units,
		tr,
	)

	alerts = evaluate_severe_alerts(
		location_id="morning_default",
		location_name=report.location_name,
		forecast_report=report,
		air_quality_report=air_quality,
		units=units,
	)

	if lang == "ar":
		hijri_ar = format_hijri_for_report(report, lang="ar", include_note=False)
		parts: List[str] = [
			f"صباح الخير، وأهلاً بكم في الموجز الجوي الصباحي لمنطقة {report.location_name} ليوم {hijri_ar} ({HIJRI_SIGHTING_NOTE_AR})",
			f"تسجّل الحرارة الآن {temp_now} مع أجواء {cond_now}، ومن المتوقع أن تسود اليوم أجواء {today_cond} "
			f"بحرارة عظمى تبلغ {tmax_str} وصغرى {tmin_str}، مع سرعة رياح تصل إلى {wind_str}.",
		]
		if today and (today.precip_sum_mm or 0.0) >= 0.8:
			p_str = format_precip(today.precip_sum_mm, units, tr)
			prob_clause = (
				f" باحتمال {today.precip_prob_max_pct:.0f}%"
				if today.precip_prob_max_pct is not None
				else ""
			)
			parts.append(f"وتشير التوقعات إلى فرص هطول أمطار اليوم بكمية تقارب {p_str}{prob_clause}.")
		if alerts:
			parts.append(f"تنبيه جوي مهم لهذا اليوم: {alerts[0].title_ar} — {alerts[0].detail_ar}")
		else:
			parts.append("لا توجد تنبيهات جوية قاسية مسجّلة اليوم؛ نتمنى لكم يومًا موفقًا وآمنًا.")
		if activity_summary:
			parts.append(activity_summary)
		return " ".join(parts)

	hijri_en = format_hijri_for_report(report, lang="en", include_note=False)
	parts_en: List[str] = [
		f"Good morning! Here is your daily weather briefing for {report.location_name}, corresponding to {hijri_en} ({HIJRI_SIGHTING_NOTE_EN})",
		f"It is currently {temp_now} with {cond_now}. Today's forecast calls for {today_cond}, "
		f"with a daytime high of {tmax_str}, an overnight low of {tmin_str}, and peak winds near {wind_str}.",
	]
	if today and (today.precip_sum_mm or 0.0) >= 0.8:
		p_en = format_precip(today.precip_sum_mm, units, tr)
		prob_en = f" ({today.precip_prob_max_pct:.0f}% probability)" if today.precip_prob_max_pct is not None else ""
		parts_en.append(f"Expected precipitation today totals around {p_en}{prob_en}.")
	if alerts:
		parts_en.append(f"Important weather advisory: {alerts[0].title_en} — {alerts[0].detail_en}")
	else:
		parts_en.append("No severe weather alerts are in effect today. Wishing you a pleasant and safe day.")
	if activity_summary:
		parts_en.append(activity_summary)
	return " ".join(parts_en)


class MorningBriefingManager:
	"""Background scheduler that safely runs the once-a-day morning briefing after NVDA settles."""

	def __init__(
		self,
		store: Any,
		client: Any,
		deliver_callback: Callable[[str, ForecastReport, str], None],
		startup_delay_seconds: float = 8.0,
		now_fn: Callable[[], datetime] = datetime.now,
	) -> None:
		self._store = store
		self._client = client
		self._deliver_cb = deliver_callback
		self._startup_delay = max(0.0, float(startup_delay_seconds))
		self._now_fn = now_fn
		self._stop_ev = threading.Event()
		self._thread: Optional[threading.Thread] = None
		self._lock = threading.RLock()

	def start_if_eligible(self) -> bool:
		"""Checks time window, quiet hours & date stamp; if eligible, launches non-blocking delayed worker."""
		now_dt = self._now_fn()
		from .quiet_hours import should_suppress_morning_briefing

		if should_suppress_morning_briefing(
			enabled=bool(getattr(self._store, "quiet_hours_enabled", False)),
			start_hm=str(getattr(self._store, "quiet_hours_start", "23:00")),
			end_hm=str(getattr(self._store, "quiet_hours_end", "07:00")),
			now_dt=now_dt,
		):
			return False
		if not should_trigger_morning_briefing(
			enabled=self._store.morning_briefing_enabled,
			now_dt=now_dt,
			start_hour=self._store.morning_start_hour,
			end_hour=self._store.morning_end_hour,
			last_briefing_date=self._store.last_morning_briefing_date,
		):
			return False

		if self._store.get_default_location() is None and self._store.get_active_location() is None:
			return False

		with self._lock:
			if self._thread is not None and self._thread.is_alive():
				return False
			self._stop_ev.clear()
			t = threading.Thread(
				target=self._auto_worker,
				name="GWM-MorningBriefing",
				daemon=True,
			)
			self._thread = t
			t.start()
			return True

	def stop(self) -> None:
		self._stop_ev.set()
		with self._lock:
			th = self._thread
			self._thread = None
		if th is not None and th.is_alive() and th is not threading.current_thread():
			th.join(timeout=1.0)

	def _fetch_and_compose(self, force_refresh: bool = False) -> Optional[tuple[str, ForecastReport]]:
		loc = self._store.get_default_location() or self._store.get_active_location()
		if loc is None:
			return None
		report = self._client.fetch_forecast(
			latitude=loc.latitude,
			longitude=loc.longitude,
			location_name=loc.display_name(),
			model_id=self._store.default_model,
			timezone=loc.timezone,
			force_refresh=force_refresh,
		)
		aq_rep = None
		try:
			aq_rep = self._client.fetch_air_quality(
				latitude=loc.latitude,
				longitude=loc.longitude,
				location_name=loc.display_name(),
				timezone=loc.timezone,
				force_refresh=force_refresh,
			)
		except Exception:
			aq_rep = None

		units = UnitPreferences(
			temperature=self._store.temperature_unit,
			wind_speed=self._store.wind_speed_unit,
			pressure=self._store.pressure_unit,
			precipitation=self._store.precipitation_unit,
		)
		act_summary: Optional[str] = None
		if getattr(self._store, "include_activity_in_morning", True):
			enabled_keys = getattr(self._store, "activity_indexes_in_reports", list(ACTIVITY_INDEX_KEYS))
			if enabled_keys:
				act_rep = compute_activity_indexes(report, aq_rep)
				act_summary = format_activity_indexes_brief_summary(
					act_rep, enabled_keys=enabled_keys, lang_preference=self._store.report_language
				)

		script = compose_morning_briefing_script(
			report=report,
			units=units,
			lang_preference=self._store.report_language,
			air_quality=aq_rep,
			activity_summary=act_summary or None,
		)
		return script, report

	def _auto_worker(self) -> None:
		if self._stop_ev.wait(timeout=self._startup_delay):
			return
		now_dt = self._now_fn()
		if not should_trigger_morning_briefing(
			enabled=self._store.morning_briefing_enabled,
			now_dt=now_dt,
			start_hour=self._store.morning_start_hour,
			end_hour=self._store.morning_end_hour,
			last_briefing_date=self._store.last_morning_briefing_date,
		):
			return
		try:
			built = self._fetch_and_compose(force_refresh=False)
		except Exception:
			return
		if built is None or self._stop_ev.is_set():
			return

		script_txt, rep = built
		# Stamp today's date so automatic morning briefing never repeats today
		self._store.last_morning_briefing_date = now_dt.strftime("%Y-%m-%d")
		self._deliver_cb(script_txt, rep, self._store.morning_delivery_mode)

	def trigger_preview_now(
		self,
		delivery_mode_override: Optional[str] = None,
		on_error: Optional[Callable[[str], None]] = None,
	) -> None:
		"""Immediately fetches & plays a preview of the morning briefing without stamping today's date."""
		mode = delivery_mode_override or self._store.morning_delivery_mode

		def _preview_worker() -> None:
			try:
				built = self._fetch_and_compose(force_refresh=False)
			except Exception as exc:
				if on_error is not None:
					on_error(str(exc))
				return
			if built is None:
				if on_error is not None:
					on_error("no_location")
				return
			script_txt, rep = built
			self._deliver_cb(script_txt, rep, mode)

		threading.Thread(target=_preview_worker, name="GWM-MorningPreview", daemon=True).start()
