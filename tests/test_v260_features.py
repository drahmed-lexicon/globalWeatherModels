# -*- coding: utf-8 -*-
"""Comprehensive offline unit tests for Global Weather Models v2.6.0:
1. City Climate Change Trends (`climate_trends.py`): decade means, OLS slope (°C/decade), extreme days, precip shift %, cache & decade sonification
2. Personal Scheduled Weather Podcast (`weather_podcast.py`): script builder, daily schedule guard, pure-MP3 generation without ffmpeg, & episode pruning
3. Research CSV Data Exporter (`data_exporter.py`): UTF-8 BOM (`utf-8-sig`) encoding and Arabic/English columns
4. Layer shortcuts (`Shift+C`, `Shift+K`) & Command Hub discoverability
"""

from __future__ import annotations

import codecs
import csv
from datetime import date, datetime, timedelta
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest

ROOT_DIR = Path(__file__).resolve().parent.parent
ADDON_PKG_PARENT = ROOT_DIR / "addon" / "globalPlugins"
if str(ADDON_PKG_PARENT) not in sys.path:
	sys.path.insert(0, str(ADDON_PKG_PARENT))

from globalWeatherModels import resolve_layer_action
from globalWeatherModels.climate_trends import (
	analyze_daily_climate_trends,
	compute_ols_slope_per_decade,
	format_climate_trends_html,
	format_climate_trends_spoken,
	format_climate_trends_text,
)
from globalWeatherModels.data_exporter import (
	export_climate_trends_csv,
	export_model_comparison_csv,
)
from globalWeatherModels.sonification import build_climate_decades_sonification_series
from globalWeatherModels.weather_data import CurrentWeather, ForecastReport, UnitPreferences
from globalWeatherModels.weather_hub import build_hub_catalog, filter_hub_commands
from globalWeatherModels.weather_podcast import (
	build_podcast_script,
	generate_podcast_episode,
	prune_old_podcast_episodes,
	should_run_scheduled_podcast,
)


def _build_synthetic_era5_payload():
	"""Builds synthetic daily data for 1940-2025 with +0.25 C/decade warming & -20% precip shift after 1980."""
	times, t_mean, t_max, t_min, prcp = [], [], [], [], []
	# Use 300 representative days per year across 1940, 1950, ..., 2020 (fast & clean)
	for yr in (1940, 1950, 1960, 1970, 1980, 1990, 2000, 2010, 2020):
		warming = ((yr - 1940) / 10.0) * 0.25
		daily_rain = 1.0 if yr <= 1979 else 0.8
		start = date(yr, 1, 1)
		for d_idx in range(365):
			dt = start + timedelta(days=d_idx)
			mo = dt.month
			if mo in (6, 7, 8):
				base = 28.0 + warming
				hi = 36.0 + warming * 2.0  # crosses 35 and 40 in later decades
				lo = 20.0 + warming
			elif mo in (12, 1, 2):
				base = 12.0 + warming
				hi = 17.0 + warming
				lo = 4.0 + warming  # <= 5C nights decline in later decades
			else:
				base = 20.0 + warming
				hi = 26.0 + warming
				lo = 14.0 + warming
			times.append(dt.isoformat())
			t_mean.append(round(base, 2))
			t_max.append(round(hi, 2))
			t_min.append(round(lo, 2))
			prcp.append(daily_rain)
	return {
		"daily": {
			"time": times,
			"temperature_2m_mean": t_mean,
			"temperature_2m_max": t_max,
			"temperature_2m_min": t_min,
			"precipitation_sum": prcp,
		}
	}


class TestV260ClimateTrends(unittest.TestCase):
	"""Track 1: Pure-Python OLS slope, decade averages, extremes, precip shift & sonification."""

	def test_ols_slope_exact_and_full_decade_analysis(self) -> None:
		slope = compute_ols_slope_per_decade([(1940, 20.0), (1950, 20.3), (1960, 20.6), (1970, 20.9)])
		self.assertAlmostEqual(slope, 0.3, places=3)

		payload = _build_synthetic_era5_payload()
		rep = analyze_daily_climate_trends(payload, "Cairo", 30.04, 31.23)
		self.assertEqual(len(rep.decades), 9)
		self.assertEqual(rep.decades[0].label, "1940s")
		self.assertEqual(rep.decades[-1].label, "2020s")
		self.assertAlmostEqual(rep.annual_slope_c_per_decade, 0.25, places=2)
		self.assertAlmostEqual(rep.annual_total_change_c, 2.0, places=1)
		self.assertAlmostEqual(rep.precip_change_pct, -20.0, places=1)
		# Extreme >=40C days increase in 2020s vs 1940s; <=5C nights drop
		self.assertGreater(rep.decades[-1].days_ge_40c_per_yr, rep.decades[0].days_ge_40c_per_yr)
		self.assertLess(rep.decades[-1].nights_le_5c_per_yr, rep.decades[0].nights_le_5c_per_yr)

		self.assertIn("Cairo", format_climate_trends_spoken(rep, "ar"))
		self.assertIn("1940s", format_climate_trends_text(rep, "en"))
		self.assertIn("<table", format_climate_trends_html(rep, "ar"))

		series = build_climate_decades_sonification_series(rep, "ar")
		self.assertIsNotNone(series)
		self.assertEqual(len(series.frequencies_hz), 9)
		self.assertGreater(series.frequencies_hz[-1], series.frequencies_hz[0])


class TestV260WeatherPodcast(unittest.TestCase):
	"""Track 2: Podcast script, daily schedule guard, MP3 generation without ffmpeg, & pruning."""

	def test_script_schedule_guard_generation_and_pruning(self) -> None:
		script = build_podcast_script(
			location_name="القاهرة",
			bulletin_text="أجواء معتدلة نهارًا وباردة ليلًا.",
			weekly_summary="استقرار عام خلال الأسبوع.",
			alert_summary="نشاط رياح خفيف.",
			target_dt=datetime(2026, 12, 28, 7, 15),
			lang_preference="ar",
		)
		self.assertIn("القاهرة", script)
		self.assertIn("2026-12-28", script)
		self.assertIn("صباح الخير", script)

		# Schedule guard: fires once at/after 07:00, never twice on same day
		self.assertFalse(should_run_scheduled_podcast(False, "07:00", "", datetime(2026, 12, 28, 8, 0)))
		self.assertFalse(should_run_scheduled_podcast(True, "07:00", "", datetime(2026, 12, 28, 6, 45)))
		self.assertTrue(should_run_scheduled_podcast(True, "07:00", "", datetime(2026, 12, 28, 7, 5)))
		self.assertFalse(should_run_scheduled_podcast(True, "07:00", "2026-12-28", datetime(2026, 12, 28, 9, 0)))

		with tempfile.TemporaryDirectory() as tmpdir:
			# Pre-create 4 older episodes so max_episodes=3 prunes 2 after adding the new one
			for idx in range(4):
				p = os.path.join(tmpdir, f"gwm_podcast_2026-12-2{idx}_Cairo.mp3")
				with open(p, "wb") as fp:
					fp.write(b"ID3old")
				os.utime(p, (1_700_000_000 + idx * 60, 1_700_000_000 + idx * 60))

			res = generate_podcast_episode(
				script_text=script,
				location_name="Cairo",
				output_dir=tmpdir,
				synthesize_chunk_fn=lambda chunk: b"ID3fake_mp3_bytes",
				include_music=True,
				music_track_path=None,
				max_episodes=3,
				lang_preference="ar",
				episode_dt=datetime(2026, 12, 28, 7, 15),
				ffmpeg_lookup_fn=lambda name: None,
			)
			self.assertTrue(os.path.isfile(res.filepath))
			self.assertFalse(res.mixed_with_music)
			self.assertEqual(res.pruned_count, 2)
			remaining = [f for f in os.listdir(tmpdir) if f.endswith(".mp3")]
			self.assertEqual(len(remaining), 3)
			self.assertEqual(prune_old_podcast_episodes(tmpdir, max_episodes=2), 1)

	def test_plugin_shift_k_end_to_end_wiring(self) -> None:
		from unittest.mock import MagicMock, patch
		import globalWeatherModels as gwm_pkg
		from globalWeatherModels.weather_data import SynopticDataset

		plugin = gwm_pkg._ActiveGlobalPlugin()
		try:
			with tempfile.TemporaryDirectory() as tmpdir:
				plugin.store.add_location(name="Cairo", latitude=30.04, longitude=31.23, activate=True)
				plugin.store.podcast_output_dir = tmpdir
				plugin.store.podcast_include_music = False
				plugin.store.report_language = "ar"

				fake_fc = ForecastReport(
					location_name="Cairo",
					latitude=30.04,
					longitude=31.23,
					model_id="best_match",
					current=CurrentWeather(time="2026-12-28T10:00", temperature_c=21.0, weather_code=0),
				)
				fake_ds = SynopticDataset(report=fake_fc)
				plugin.client.fetch_synoptic_data = MagicMock(return_value=fake_ds)

				fake_provider = MagicMock()
				fake_provider.id = "edge"
				fake_provider.audio_ext = "mp3"
				fake_provider.needs_api_key = False
				fake_provider.has_credentials.return_value = True
				fake_provider.default_voice.return_value = "ar-SA-HamedNeural"
				fake_provider.synthesize.return_value = b"ID3valid_mp3"
				plugin._build_tts_provider = MagicMock(return_value=fake_provider)

				messages = []
				with patch.object(gwm_pkg, "ui", SimpleNamespace(message=lambda m: messages.append(m))):
					# Execute synchronously by replacing _run_async
					plugin._run_async = lambda fn, announce_fetching=None: fn()
					plugin._generate_weather_podcast_episode(scheduled=False)

				mp3s = [f for f in os.listdir(tmpdir) if f.endswith(".mp3")]
				self.assertEqual(len(mp3s), 1)
				fake_provider.synthesize.assert_called()
				self.assertTrue(any(".mp3" in m for m in messages))
		finally:
			plugin.terminate()


class TestV260CsvExporterAndShortcuts(unittest.TestCase):
	"""Track 3 & 4: UTF-8 BOM CSV exporter, Shift+C/Shift+K shortcuts & Command Hub."""

	def test_utf8_bom_csv_export_for_arabic_excel_compatibility(self) -> None:
		rep = analyze_daily_climate_trends(_build_synthetic_era5_payload(), "القاهرة", 30.04, 31.23)
		with tempfile.TemporaryDirectory() as tmpdir:
			out_csv = os.path.join(tmpdir, "trends.csv")
			export_climate_trends_csv(rep, out_csv, lang_preference="ar")
			raw = Path(out_csv).read_bytes()
			self.assertTrue(raw.startswith(codecs.BOM_UTF8), "CSV must start with UTF-8 BOM for Excel")
			with open(out_csv, "r", encoding="utf-8-sig", newline="") as fp:
				rows = list(csv.reader(fp))
			self.assertEqual(rows[0][0], "العقد")
			self.assertEqual(len(rows), 10)  # header + 9 decades

			comp_csv = os.path.join(tmpdir, "comp.csv")
			fc = ForecastReport("القاهرة", 30.04, 31.23, "ecmwf_ifs025", current=CurrentWeather(temperature_c=23.5))
			export_model_comparison_csv([fc], UnitPreferences(), comp_csv, lang_preference="ar")
			self.assertTrue(Path(comp_csv).read_bytes().startswith(codecs.BOM_UTF8))

	def test_v260_shortcuts_and_command_hub(self) -> None:
		g = lambda ident, vk=None: SimpleNamespace(identifiers=[ident], vkCode=vk)
		self.assertEqual(resolve_layer_action(g("kb:shift+c")), "climate_trends")
		self.assertEqual(resolve_layer_action(g("kb:shift+k")), "generate_podcast")
		self.assertEqual(resolve_layer_action(g("kb:shift+x", ord("C"))), "climate_trends")
		self.assertEqual(resolve_layer_action(g("kb:shift+x", ord("K"))), "generate_podcast")

		catalog = build_hub_catalog()
		ids = {item.action_id for item in catalog}
		for expected in ("climate_trends", "generate_podcast", "export_latest_csv"):
			self.assertIn(expected, ids)
		self.assertTrue(any(i.action_id == "generate_podcast" for i in filter_hub_commands(catalog, "بودكاست")))
		self.assertTrue(any(i.action_id == "climate_trends" for i in filter_hub_commands(catalog, "احترار")))


if __name__ == "__main__":
	unittest.main()
