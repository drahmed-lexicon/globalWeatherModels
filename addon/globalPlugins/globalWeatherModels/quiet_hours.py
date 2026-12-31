# -*- coding: utf-8 -*-
"""Quiet Hours & Do Not Disturb filtering (`quiet_hours.py`) for Global Weather Models (v3.2.0).

Supports both midnight-crossing schedules (e.g. 23:00 -> 07:00) and daytime schedules
(e.g. 13:00 -> 15:00), with configurable bypasses for critical emergencies (strong
earthquakes, tsunami warnings, GDACS Red Alerts) and optional prayer time alerts.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, List, Optional, Sequence, Tuple

DEFAULT_QUIET_START_HM = "23:00"
DEFAULT_QUIET_END_HM = "07:00"

_CRITICAL_EMERGENCY_KINDS = frozenset(
	{
		"tsunami",
		"earthquake_tsunami",
		"earthquake_global",
		"earthquake_nearby",
		"earthquake_swarm",
		"earthquake",
		"disaster",
		"disaster_red",
	}
)


def parse_hhmm(value: str, fallback: Tuple[int, int] = (23, 0)) -> Tuple[int, int]:
	"""Parses an `HH:MM` 24-hour string into `(hour, minute)` clamped to valid ranges."""
	raw = str(value or "").strip()
	if ":" not in raw:
		return fallback
	parts = raw.split(":", 1)
	try:
		hh = int(parts[0].strip())
		mm = int(parts[1].strip())
	except (TypeError, ValueError):
		return fallback
	if 0 <= hh <= 23 and 0 <= mm <= 59:
		return hh, mm
	return fallback


def normalize_hhmm(value: str, fallback: str = DEFAULT_QUIET_START_HM) -> str:
	fb_h, fb_m = parse_hhmm(fallback, (23, 0))
	hh, mm = parse_hhmm(value, (fb_h, fb_m))
	return f"{hh:02d}:{mm:02d}"


def is_within_quiet_hours(
	enabled: bool,
	start_hm: str = DEFAULT_QUIET_START_HM,
	end_hm: str = DEFAULT_QUIET_END_HM,
	now_dt: Optional[datetime] = None,
) -> bool:
	"""Returns True when Quiet Hours is enabled and `now_dt` falls inside `[start, end)`.

	Accurately handles midnight-crossing windows (e.g. `23:00` to `07:00`) as well as
	same-day windows (e.g. `13:00` to `15:00`). Equal start and end disables suppression.
	"""
	if not enabled:
		return False
	dt = now_dt or datetime.now()
	sh, sm = parse_hhmm(start_hm, (23, 0))
	eh, em = parse_hhmm(end_hm, (7, 0))
	start_min = sh * 60 + sm
	end_min = eh * 60 + em
	if start_min == end_min:
		return False
	now_min = dt.hour * 60 + dt.minute
	if start_min < end_min:
		return start_min <= now_min < end_min
	# Crosses midnight (e.g., 23:00 -> 07:00)
	return now_min >= start_min or now_min < end_min


def is_prayer_alert(alert: Any) -> bool:
	kind = str(getattr(alert, "kind", "") or "").strip().lower()
	return kind == "prayer" or kind.startswith("prayer_")


def is_critical_emergency_alert(alert: Any) -> bool:
	"""Returns True only for life-safety emergencies allowed to bypass Quiet Hours:
	strong earthquakes, tsunami advisories, or Red Alert natural disasters.
	"""
	kind = str(getattr(alert, "kind", "") or "").strip().lower()
	severity = str(getattr(alert, "severity", "") or "").strip().lower()
	title_en = str(getattr(alert, "title_en", "") or "").strip().lower()
	detail_en = str(getattr(alert, "detail_en", "") or "").strip().lower()

	if "tsunami" in kind or "tsunami" in title_en or "tsunami" in detail_en:
		return True
	if kind in ("disaster", "disaster_red") and (
		severity == "critical" or "red alert" in title_en or "red alert" in detail_en
	):
		return True
	if kind in ("earthquake", "earthquake_nearby", "earthquake_global", "earthquake_swarm"):
		if severity == "critical":
			return True
	return False


def filter_alerts_for_quiet_hours(
	alerts: Sequence[Any],
	*,
	enabled: bool,
	start_hm: str = DEFAULT_QUIET_START_HM,
	end_hm: str = DEFAULT_QUIET_END_HM,
	allow_critical: bool = True,
	mute_prayer: bool = False,
	now_dt: Optional[datetime] = None,
) -> List[Any]:
	"""Filters background alerts during active Quiet Hours according to user preferences."""
	if not alerts:
		return []
	if not is_within_quiet_hours(enabled=enabled, start_hm=start_hm, end_hm=end_hm, now_dt=now_dt):
		return list(alerts)

	kept: List[Any] = []
	for alert in alerts:
		if is_prayer_alert(alert):
			if not mute_prayer:
				kept.append(alert)
			continue
		if allow_critical and is_critical_emergency_alert(alert):
			kept.append(alert)
	return kept


def should_suppress_morning_briefing(
	enabled: bool,
	start_hm: str = DEFAULT_QUIET_START_HM,
	end_hm: str = DEFAULT_QUIET_END_HM,
	now_dt: Optional[datetime] = None,
) -> bool:
	"""Returns True when automatic Morning Briefing falls inside active Quiet Hours."""
	return is_within_quiet_hours(enabled=enabled, start_hm=start_hm, end_hm=end_hm, now_dt=now_dt)
