# -*- coding: utf-8 -*-
"""Unit tests for v2.5.1: 7 new MP3 sound assets, sound mapping, and daily prayer/twilight alerts."""

from __future__ import annotations

from datetime import date
from pathlib import Path
import sys
import unittest

ROOT_DIR = Path(__file__).resolve().parent.parent
ADDON_PKG_PARENT = ROOT_DIR / "addon" / "globalPlugins"
if str(ADDON_PKG_PARENT) not in sys.path:
	sys.path.insert(0, str(ADDON_PKG_PARENT))

from globalWeatherModels.alert_monitor import (
	AlertDeduplicator,
	SevereWeatherAlert,
	evaluate_prayer_and_twilight_alerts,
	select_alert_sound_category,
)
from globalWeatherModels.prayer_twilight import calculate_prayer_and_twilight
from globalWeatherModels.sound_manager import SOUND_CATEGORIES, SOUNDS_DIR


NEW_SOUNDS_V251 = ("flood", "disaster", "metar", "space_weather", "iss", "twilight", "prayer")


class TestV251SoundsAndAlerts(unittest.TestCase):
	"""Verifies the 7 new MP3 sound files, alert category routing, and prayer/twilight alerts."""

	def test_all_seven_new_sounds_registered_and_present_as_mp3(self) -> None:
		for cat in NEW_SOUNDS_V251:
			self.assertIn(cat, SOUND_CATEGORIES)
			mp3_path = Path(SOUNDS_DIR) / f"{cat}.mp3"
			self.assertTrue(mp3_path.is_file(), f"Missing sound file: {mp3_path}")
			self.assertGreater(mp3_path.stat().st_size, 10_000, f"Sound file too small: {mp3_path}")

	def test_select_alert_sound_category_routes_new_kinds(self) -> None:
		mk = lambda kind: SevereWeatherAlert("l1", "Cairo", kind, 50.0, "12:00", "ar", "en", "dar", "den")
		self.assertEqual(select_alert_sound_category([mk("disaster_gdacs_1")]), "disaster")
		self.assertEqual(select_alert_sound_category([mk("flood_glofas_1")]), "flood")
		self.assertEqual(select_alert_sound_category([mk("space_weather_g2")]), "space_weather")
		self.assertEqual(select_alert_sound_category([mk("prayer_2026-12-27_fajr")]), "prayer")
		self.assertEqual(select_alert_sound_category([mk("twilight_2026-12-27_astro_dawn")]), "twilight")

	def test_prayer_and_twilight_alert_trigger_lead_time_and_dedup(self) -> None:
		pt = calculate_prayer_and_twilight(
			"Cairo",
			30.0444,
			31.2357,
			target_date=date(2026, 12, 27),
			utc_offset_seconds=7200,
			method_id="egypt",
		)
		fh, fm = (int(x) for x in pt.fajr.split(":"))
		fajr_min = fh * 60 + fm

		# Lead time = 5 min -> triggers at fajr_min - 5
		alerts = evaluate_prayer_and_twilight_alerts(
			location_id="cairo",
			location_name="Cairo",
			prayer_times=pt,
			now_local_minutes=fajr_min - 5,
			target_date="2026-12-27",
			prayer_enabled=True,
			prayer_lead_minutes=5,
			twilight_enabled=False,
		)
		self.assertEqual(len(alerts), 1)
		self.assertEqual(alerts[0].kind, "prayer_2026-12-27_fajr")
		self.assertIn("5", alerts[0].title_ar)

		# Deduplicator must suppress repeat alerts for the same prayer on the same day
		clock_val = [100.0]
		dedup = AlertDeduplicator(cooldown_seconds=3600.0, clock=lambda: clock_val[0])
		self.assertEqual(len(dedup.filter_new_or_escalated(alerts)), 1)
		clock_val[0] += 7200.0  # 2 hours later, still within 20h daily prayer cooldown
		self.assertEqual(len(dedup.filter_new_or_escalated(alerts)), 0)

		# Twilight alert at astro_dawn
		ah, am = (int(x) for x in pt.astro_dawn.split(":"))
		tw_alerts = evaluate_prayer_and_twilight_alerts(
			location_id="cairo",
			location_name="Cairo",
			prayer_times=pt,
			now_local_minutes=ah * 60 + am,
			target_date="2026-12-27",
			prayer_enabled=False,
			twilight_enabled=True,
		)
		self.assertEqual(len(tw_alerts), 1)
		self.assertEqual(tw_alerts[0].kind, "twilight_2026-12-27_astro_dawn")


if __name__ == "__main__":
	unittest.main()
