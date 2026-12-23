# -*- coding: utf-8 -*-
"""Comprehensive tests for v2.0.0 features: Radar Nowcast, Stereo Panning, Command Hub, Activity Indexes, Backup, Updater & buildVars."""

from __future__ import annotations

import io
import json
import math
import os
import struct
import sys
import tempfile
import unittest
import urllib.error
import wave

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDON_PKG_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if ROOT_DIR not in sys.path:
	sys.path.insert(0, ROOT_DIR)
if ADDON_PKG_PARENT not in sys.path:
	sys.path.insert(0, ADDON_PKG_PARENT)

import buildVars  # noqa: E402
import build_addon  # noqa: E402
from globalWeatherModels import resolve_layer_action  # noqa: E402
from globalWeatherModels.addon_meta import ADDON_VERSION as GWM_ADDON_VERSION  # noqa: E402
from globalWeatherModels.activity_indexes import (  # noqa: E402
	ACTIVITY_INDEX_KEYS,
	compute_activity_indexes,
	format_activity_indexes_brief_summary,
	format_activity_indexes_html,
	format_activity_indexes_section_html,
	format_activity_indexes_text,
)
from globalWeatherModels.api import OpenMeteoClient  # noqa: E402
from globalWeatherModels.config_store import ConfigStore  # noqa: E402
from globalWeatherModels.profile_backup import (  # noqa: E402
	SECRET_CONFIG_KEYS,
	export_profile_to_dict,
	export_profile_to_file,
	import_profile_from_dict,
	import_profile_from_file,
)
from globalWeatherModels.radar_nowcast import (  # noqa: E402
	compute_radar_ring_coordinates,
	format_radar_html,
	format_radar_spoken,
	format_radar_text,
	parse_and_analyze_radar_payload,
)
from globalWeatherModels.sound_manager import (  # noqa: E402
	WeatherSoundManager,
	compute_stereo_pan_gains,
	render_panned_wav,
)
from globalWeatherModels.updater import (  # noqa: E402
	CURRENT_ADDON_VERSION,
	check_github_latest_release,
	is_newer_version,
	normalize_github_repo,
	parse_github_release_payload,
	parse_semver,
)
from globalWeatherModels.weather_data import (  # noqa: E402
	AirQualityHourPoint,
	AirQualityReport,
	CurrentWeather,
	DailyForecastPoint,
	ForecastReport,
	HourlyForecastPoint,
	UnitPreferences,
)
from globalWeatherModels.weather_hub import (  # noqa: E402
	build_hub_catalog,
	filter_hub_commands,
)


class _FakeHTTPResponse:
	def __init__(self, payload: object) -> None:
		self._raw = json.dumps(payload).encode("utf-8")

	def read(self) -> bytes:
		return self._raw

	def __enter__(self) -> "_FakeHTTPResponse":
		return self

	def __exit__(self, *args: object) -> None:
		return None


class _MockGesture:
	def __init__(self, identifiers, vk_code=None):
		self.identifiers = identifiers
		self.vkCode = vk_code


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
	r = 6371.0
	p1, p2 = math.radians(lat1), math.radians(lat2)
	dp = math.radians(lat2 - lat1)
	dl = math.radians(lon2 - lon1)
	a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
	return 2 * r * math.asin(math.sqrt(a))


class TestV20RadarNowcastAndStereoPanning(unittest.TestCase):
	def test_radar_ring_coordinates_cover_9_points_with_cos_lat_scaling(self) -> None:
		coords = compute_radar_ring_coordinates(60.0, 10.0, radius_km=40.0)
		self.assertEqual(len(coords), 9)
		self.assertEqual(coords[0][0], "CENTER")
		for code, _az, lat, lon in coords[1:]:
			dist = _haversine_km(60.0, 10.0, lat, lon)
			self.assertAlmostEqual(dist, 40.0, delta=0.6, msg=f"Sector {code} radius off: {dist}")

		east = next(c for c in coords if c[0] == "E")
		north = next(c for c in coords if c[0] == "N")
		# At 60N, 1 deg longitude is half as wide as 1 deg latitude
		dlon_east = east[3] - 10.0
		dlat_north = north[2] - 60.0
		self.assertAlmostEqual(dlon_east, dlat_north * 2.0, delta=0.05)

	def test_radar_analysis_detects_approaching_storm_in_east_and_sets_eta(self) -> None:
		coords = compute_radar_ring_coordinates(30.04, 31.23, radius_km=40.0)
		times = [
			"2026-12-15T12:00",
			"2026-12-15T12:15",
			"2026-12-15T12:30",
			"2026-12-15T12:45",
			"2026-12-15T13:00",
			"2026-12-15T13:15",
			"2026-12-15T13:30",
			"2026-12-15T13:45",
		]
		payload_list = []
		for code, _az, lat, lon in coords:
			if code == "E":
				# Thunderstorm right now to the East
				precip = [2.4, 1.8, 0.9, 0.3, 0.0, 0.0, 0.0, 0.0]
				codes = [95, 95, 80, 61, 3, 3, 2, 1]
			elif code == "CENTER":
				# Currently dry over Center (+0..60m); storm from East arrives at +75 min (13:15)
				precip = [0.0, 0.0, 0.0, 0.0, 0.0, 1.4, 2.0, 1.1]
				codes = [2, 2, 3, 3, 3, 95, 95, 80]
			else:
				precip = [0.0] * len(times)
				codes = [1] * len(times)
			payload_list.append(
				{
					"latitude": lat,
					"longitude": lon,
					"minutely_15": {
						"time": times,
						"precipitation": precip,
						"weather_code": codes,
						"wind_speed_10m": [28.0] * len(times),
						"wind_direction_10m": [90.0] * len(times),
					},
				}
			)

		rep = parse_and_analyze_radar_payload(
			payload_list,
			location_name="Cairo",
			latitude=30.04,
			longitude=31.23,
			radius_km=40.0,
			units=UnitPreferences(),
			lang_preference="ar",
		)
		self.assertEqual(rep.resolution_used, "minutely_15")
		self.assertEqual(rep.motion_status, "approaching")
		self.assertEqual(rep.primary_sector_code, "E")
		self.assertEqual(rep.sound_category, "thunderstorm")
		self.assertAlmostEqual(rep.pan_azimuth_deg or 0.0, 90.0, delta=1.0)
		self.assertIsNotNone(rep.arrival_minutes)
		spoken_ar = format_radar_spoken(rep, lang_preference="ar")
		self.assertIn("الشرق", spoken_ar)
		html_en = format_radar_html(rep, lang_preference="en")
		self.assertIn("East", html_en)
		txt_en = format_radar_text(rep, lang_preference="en")
		self.assertIn("Directional Weather Radar", txt_en)

	def test_api_fetch_radar_nowcast_falls_back_to_hourly_when_minutely15_rejected(self) -> None:
		calls = []

		def _urlopen(req, timeout=15):
			url = req.full_url if hasattr(req, "full_url") else str(req)
			calls.append(url)
			if "minutely_15=" in url:
				raise urllib.error.HTTPError(url, 400, "Bad Request", None, io.BytesIO(b'{"error":true,"reason":"minutely_15 unsupported"}'))
			coords = compute_radar_ring_coordinates(30.0, 31.0, radius_km=40.0)
			hourly_times = ["2026-12-15T12:00", "2026-12-15T13:00", "2026-12-15T14:00"]
			return _FakeHTTPResponse(
				[
					{
						"latitude": lat,
						"longitude": lon,
						"hourly": {
							"time": hourly_times,
							"precipitation": [0.0, 0.0, 0.0],
							"weather_code": [0, 0, 1],
							"wind_speed_10m": [10.0, 12.0, 11.0],
							"wind_direction_10m": [0.0, 10.0, 20.0],
						},
					}
					for _c, _az, lat, lon in coords
				]
			)

		client = OpenMeteoClient(urlopen_fn=_urlopen)
		rep = client.fetch_radar_nowcast(30.0, 31.0, "Cairo", radius_km=40.0)
		self.assertEqual(len(calls), 2)
		self.assertEqual(rep.resolution_used, "hourly")
		self.assertEqual(rep.motion_status, "clear")

	def test_stereo_pan_gains_and_render_panned_wav_asymmetry(self) -> None:
		l_east, r_east = compute_stereo_pan_gains(90.0)
		self.assertGreater(r_east, l_east * 2.5)
		l_west, r_west = compute_stereo_pan_gains(270.0)
		self.assertGreater(l_west, r_west * 2.5)
		l_north, r_north = compute_stereo_pan_gains(0.0)
		self.assertAlmostEqual(l_north, r_north, delta=1e-6)

		# Create a balanced stereo sine wave WAV and pan it East (90 deg)
		with tempfile.TemporaryDirectory() as tmpdir:
			src_wav = os.path.join(tmpdir, "src.wav")
			dst_wav = os.path.join(tmpdir, "east.wav")
			sr = 44100
			n_frames = 22050  # 0.5s
			frames = bytearray()
			for i in range(n_frames):
				s = int(12000 * math.sin(2.0 * math.pi * 440.0 * (i / sr)))
				frames.extend(struct.pack("<hh", s, s))
			with wave.open(src_wav, "wb") as wf:
				wf.setnchannels(2)
				wf.setsampwidth(2)
				wf.setframerate(sr)
				wf.writeframes(bytes(frames))

			dur = render_panned_wav(src_wav, dst_wav, azimuth_deg=90.0, gain=0.8)
			self.assertGreater(dur, 0.4)
			self.assertTrue(os.path.isfile(dst_wav))
			with wave.open(dst_wav, "rb") as wf:
				self.assertEqual(wf.getnchannels(), 2)
				self.assertEqual(wf.getsampwidth(), 2)
				raw = wf.readframes(wf.getnframes())
			total_l = 0
			total_r = 0
			for l_val, r_val in struct.iter_unpack("<hh", raw):
				total_l += abs(l_val)
				total_r += abs(r_val)
			self.assertGreater(total_r, total_l * 2.5)


class TestV20CommandHubAndShortcuts(unittest.TestCase):
	def test_command_hub_catalog_and_bilingual_filtering(self) -> None:
		catalog = build_hub_catalog()
		self.assertGreaterEqual(len(catalog), 25)
		action_ids = {item.action_id for item in catalog}
		for required_id in (
			"radar_nowcast",
			"activity_indexes",
			"marine_weather",
			"historical_archive",
			"astronomy_report",
			"open_settings",
		):
			self.assertIn(required_id, action_ids)

		# Arabic filter tests (including un-hamzated Arabic)
		radar_hits = filter_hub_commands(catalog, "رادار")
		self.assertEqual(radar_hits[0].action_id, "radar_nowcast")
		marine_hits = filter_hub_commands(catalog, "بحر")
		self.assertTrue(any(item.action_id == "marine_weather" for item in marine_hits))
		# English filter tests
		en_hits = filter_hub_commands(catalog, "allergy")
		self.assertTrue(any(item.action_id == "activity_indexes" for item in en_hits))

	def test_v20_layer_shortcuts_english_arabic_and_vk_codes(self) -> None:
		self.assertEqual(resolve_layer_action(_MockGesture(["kb:z"])), "radar_nowcast")
		self.assertEqual(resolve_layer_action(_MockGesture(["kb:ئ"])), "radar_nowcast")
		self.assertEqual(resolve_layer_action(_MockGesture(["kb:x"], vk_code=0x5A)), "stop_sound")  # direct char matches first
		self.assertEqual(resolve_layer_action(_MockGesture([], vk_code=0x5A)), "radar_nowcast")
		self.assertEqual(resolve_layer_action(_MockGesture(["kb:j"])), "activity_indexes")
		self.assertEqual(resolve_layer_action(_MockGesture(["kb:ت"])), "activity_indexes")
		self.assertEqual(resolve_layer_action(_MockGesture([], vk_code=0x4A)), "activity_indexes")
		self.assertEqual(resolve_layer_action(_MockGesture(["kb:tab"])), "command_hub")
		self.assertEqual(resolve_layer_action(_MockGesture([], vk_code=0x09)), "command_hub")


class TestV20ActivityIndexesBackupUpdaterAndBuildVars(unittest.TestCase):
	def _sample_forecast_and_aq(self):
		fc_good = ForecastReport(
			location_name="Alexandria",
			latitude=31.2,
			longitude=29.9,
			model_id="ecmwf_ifs025",
			timezone="Africa/Cairo",
			elevation_m=10.0,
			fetched_at="2026-12-15T08:00Z",
			current=CurrentWeather(
				time="2026-12-15T09:00",
				temperature_c=21.0,
				apparent_temperature_c=21.0,
				humidity_pct=55.0,
				dew_point_c=11.0,
				pressure_msl_hpa=1018.0,
				wind_speed_kmh=12.0,
				wind_gusts_kmh=18.0,
				wind_direction_deg=320.0,
				cloud_cover_pct=15.0,
				precipitation_mm=0.0,
				rain_mm=0.0,
				snowfall_cm=0.0,
				weather_code=1,
				visibility_m=18000.0,
				uv_index=3.0,
				is_day=True,
			),
			hourly=[
				HourlyForecastPoint(
					time=f"2026-12-{day}T{hr:02d}:00",
					temperature_c=21.0,
					apparent_temperature_c=21.0,
					humidity_pct=55.0,
					precip_prob_pct=5.0,
					precipitation_mm=0.0,
					weather_code=1,
					pressure_msl_hpa=1018.0,
					cloud_cover_pct=15.0,
					wind_speed_kmh=12.0,
					wind_gusts_kmh=18.0,
					wind_direction_deg=320.0,
					visibility_m=18000.0,
					uv_index=3.0,
				)
				for day in (15, 16)
				for hr in (6, 12, 18)
			],
			daily=[
				DailyForecastPoint(
					date="2026-12-15",
					weather_code=1,
					temp_max_c=22.0,
					temp_min_c=14.0,
					precip_sum_mm=0.0,
					precip_prob_max_pct=5.0,
					wind_max_kmh=14.0,
					wind_gusts_max_kmh=20.0,
					wind_dir_dominant_deg=320.0,
					sunrise="2026-12-15T06:45",
					sunset="2026-12-15T17:00",
					uv_index_max=3.5,
				),
				DailyForecastPoint(
					date="2026-12-16",
					weather_code=2,
					temp_max_c=23.0,
					temp_min_c=15.0,
					precip_sum_mm=0.0,
					precip_prob_max_pct=10.0,
					wind_max_kmh=15.0,
					wind_gusts_max_kmh=22.0,
					wind_dir_dominant_deg=315.0,
					sunrise="2026-12-16T06:46",
					sunset="2026-12-16T17:01",
					uv_index_max=4.0,
				),
			],
		)
		aq_bad = AirQualityReport(
			location_name="Alexandria",
			latitude=31.2,
			longitude=29.9,
			timezone="Africa/Cairo",
			fetched_at="2026-12-15T08:00Z",
			current=AirQualityHourPoint(
				time="2026-12-15T09:00",
				dust_ugm3=280.0,
				pm10_ugm3=210.0,
				pm2_5_ugm3=65.0,
				us_aqi=215,
				european_aqi=120,
			),
			hourly=[
				AirQualityHourPoint(
					time="2026-12-15T12:00",
					dust_ugm3=300.0,
					pm10_ugm3=220.0,
					pm2_5_ugm3=70.0,
					us_aqi=220,
					european_aqi=130,
				)
			],
		)
		return fc_good, aq_bad

	def test_activity_indexes_scores_and_penalties(self) -> None:
		fc_good, aq_bad = self._sample_forecast_and_aq()
		rep_clean = compute_activity_indexes(fc_good, air_quality_report=None)
		self.assertEqual(len(rep_clean.days), 2)
		for k in ACTIVITY_INDEX_KEYS:
			sc = rep_clean.days[0].indexes[k].score
			self.assertTrue(0 <= sc <= 100)
			self.assertGreaterEqual(sc, 75)

		# Severe dust & PM2.5 must sharply drop Respiratory index today
		rep_dusty = compute_activity_indexes(fc_good, air_quality_report=aq_bad)
		self.assertLess(
			rep_dusty.days[0].indexes["respiratory"].score,
			rep_clean.days[0].indexes["respiratory"].score - 40,
		)

		brief_ar = format_activity_indexes_brief_summary(rep_dusty, lang_preference="ar")
		self.assertIn("من 100", brief_ar)
		html_doc = format_activity_indexes_html(rep_dusty, lang_preference="en")
		self.assertIn("Allergy", html_doc)
		sec_html = format_activity_indexes_section_html(rep_dusty, lang_preference="en")
		self.assertIn("Daily Activity Indexes", sec_html)
		txt = format_activity_indexes_text(rep_dusty, lang_preference="ar")
		self.assertIn("مؤشرات الأنشطة اليومية", txt)

	def test_profile_backup_excludes_api_keys_by_default_and_preserves_existing_keys(self) -> None:
		with tempfile.TemporaryDirectory() as tmpdir:
			src_store = ConfigStore(storage_dir=os.path.join(tmpdir, "src"), use_nvda_conf=False)
			src_store.temperature_unit = "fahrenheit"
			src_store.radar_radius_km = 65
			src_store.set("geminiApiKeyProtected", "SECRET_GEMINI_TOKEN")
			src_store.set("elevenLabsApiKeyProtected", "SECRET_11_TOKEN")
			src_store.add_location("Cairo", 30.0444, 31.2357, country="Egypt", set_as_default=True)

			bkp_path = os.path.join(tmpdir, "backup.json")
			export_profile_to_file(src_store, bkp_path, exclude_api_keys=True)
			with open(bkp_path, "r", encoding="utf-8") as fp:
				raw_dict = json.load(fp)
			self.assertFalse(raw_dict["includesApiKeys"])
			for sec_k in SECRET_CONFIG_KEYS:
				self.assertNotIn(sec_k, raw_dict["settings"])

			# Import into destination store that already has its own API keys -> keys preserved!
			dst_store = ConfigStore(storage_dir=os.path.join(tmpdir, "dst"), use_nvda_conf=False)
			dst_store.set("geminiApiKeyProtected", "EXISTING_DST_GEMINI")
			stats = import_profile_from_file(dst_store, bkp_path)
			self.assertEqual(stats["locations_imported"], 1)
			self.assertEqual(dst_store.temperature_unit, "fahrenheit")
			self.assertEqual(dst_store.radar_radius_km, 65)
			self.assertEqual(dst_store.get("geminiApiKeyProtected"), "EXISTING_DST_GEMINI")
			self.assertEqual(dst_store.list_locations()[0].name, "Cairo")

			# Export WITH keys when explicitly requested
			full_dict = export_profile_to_dict(src_store, exclude_api_keys=False)
			self.assertTrue(full_dict["includesApiKeys"])
			self.assertEqual(full_dict["settings"]["geminiApiKeyProtected"], "SECRET_GEMINI_TOKEN")
			import_profile_from_dict(dst_store, full_dict)
			self.assertEqual(dst_store.get("geminiApiKeyProtected"), "SECRET_GEMINI_TOKEN")

	def test_updater_semver_repo_normalization_and_github_release_parsing(self) -> None:
		self.assertEqual(parse_semver("v2.1.0"), (2, 1, 0))
		self.assertTrue(is_newer_version("2.1.0", "2.0.0"))
		self.assertFalse(is_newer_version("2.0.0", "2.0.0"))
		self.assertFalse(is_newer_version("1.9.1", "2.0.0"))

		self.assertEqual(normalize_github_repo("owner/repo"), "owner/repo")
		self.assertEqual(normalize_github_repo("https://github.com/owner/repo.git"), "owner/repo")
		with self.assertRaises(ValueError):
			normalize_github_repo("not a repo")

		unconf = check_github_latest_release("OWNER/globalWeatherModels", CURRENT_ADDON_VERSION)
		self.assertEqual(unconf.status, "unconfigured")

		rel = parse_github_release_payload(
			{
				"tag_name": "v2.1.0",
				"name": "v2.1.0",
				"published_at": "2026-12-20T10:00:00Z",
				"html_url": "https://github.com/org/gwm/releases/tag/v2.1.0",
				"body": "- Better radar",
				"assets": [
					{
						"name": "globalWeatherModels-2.1.0.nvda-addon",
						"browser_download_url": "https://example.com/globalWeatherModels-2.1.0.nvda-addon",
					}
				],
			},
			current_version="2.0.0",
		)
		self.assertEqual(rel.status, "update_available")
		self.assertEqual(rel.latest_version, "2.1.0")
		self.assertTrue(rel.download_url.endswith(".nvda-addon"))

	def test_build_vars_and_manifest_sync(self) -> None:
		self.assertEqual(buildVars.addon_info["addon_version"], GWM_ADDON_VERSION)
		manifest = build_addon.parse_manifest(build_addon.MANIFEST_PATH)
		self.assertEqual(manifest["version"], buildVars.addon_info["addon_version"])
		self.assertEqual(manifest["name"], buildVars.addon_info["addon_name"])


class TestV20PluginShortcutJAndCacheRegression(unittest.TestCase):
	def test_layer_j_and_detailed_report_and_radar_cache_work_end_to_end(self) -> None:
		import time
		import types
		from unittest.mock import patch
		import globalWeatherModels as gwm_pkg
		from globalWeatherModels.radar_nowcast import RadarNowcastReport, RadarSectorStatus

		messages: list[str] = []
		browseable: list[tuple[str, str, bool]] = []
		fake_ui = types.SimpleNamespace(
			message=lambda txt: messages.append(str(txt)),
			browseableMessage=lambda doc, title="", isHtml=False: browseable.append((title, doc, bool(isHtml))),
		)

		fc = TestV20ActivityIndexesBackupUpdaterAndBuildVars()._sample_forecast_and_aq()[0]
		aq = TestV20ActivityIndexesBackupUpdaterAndBuildVars()._sample_forecast_and_aq()[1]

		with tempfile.TemporaryDirectory() as tmpdir, patch.object(gwm_pkg, "ui", fake_ui):
			plugin = gwm_pkg._ActiveGlobalPlugin()
			try:
				plugin.store = ConfigStore(storage_dir=tmpdir, use_nvda_conf=False)
				loc = plugin.store.add_location("Alexandria", 31.2, 29.9, country="Egypt", set_as_default=True)
				plugin.store.report_language = "ar"
				plugin.client.fetch_forecast = lambda **kw: fc  # type: ignore[method-assign]
				plugin.client.fetch_air_quality = lambda **kw: aq  # type: ignore[method-assign]

				# 1. Empty caches -> triggers background worker cleanly via NVDA+W -> J
				plugin._activate_layer()
				script_j = plugin.getScript(_MockGesture(["kb:j"]))
				self.assertIsNotNone(script_j)
				script_j(None)
				for _ in range(50):
					if browseable:
						break
					time.sleep(0.02)
				self.assertEqual(len(browseable), 1)
				self.assertTrue(browseable[0][2])
				self.assertIn("الحساسية والتنفس", browseable[0][1])

				# 2. Populated caches -> synchronous path for J (regression check for 3-arg cache.get)
				browseable.clear()
				plugin.client.cache.set(loc.latitude, loc.longitude, plugin.store.active_model, fc)
				plugin.client.air_quality_cache.set(loc.latitude, loc.longitude, "air_quality", aq)  # type: ignore[arg-type]
				plugin._activate_layer()
				plugin.getScript(_MockGesture(["kb:j"]))(None)
				self.assertEqual(len(browseable), 1)
				self.assertIn("Alexandria", browseable[0][0])

				# 3. Detailed report (D) includes Activity Indexes section using cached Air Quality
				browseable.clear()
				plugin._present_single_report(fc, full_report=True)
				self.assertEqual(len(browseable), 1)
				self.assertIn("مؤشرات الأنشطة اليومية", browseable[0][1])

				# 4. Radar cache lookup matches `radar:<radius>` key written by fetch_radar_nowcast
				browseable.clear()
				dummy_radar = RadarNowcastReport(
					location_name=loc.display_name(),
					latitude=loc.latitude,
					longitude=loc.longitude,
					radius_km=float(plugin.store.radar_radius_km),
					timezone="Africa/Cairo",
					fetched_at="2026-12-15T08:00Z",
					resolution_used="hourly",
					center=RadarSectorStatus("CENTER", 0.0, 0.0, "المركز", "Center", loc.latitude, loc.longitude),
					sectors=[],
					motion_status="clear",
					sound_category="sunny",
				)
				cache_key = f"radar:{round(float(plugin.store.radar_radius_km), 1)}"
				plugin.client.radar_cache.set(loc.latitude, loc.longitude, cache_key, dummy_radar)  # type: ignore[arg-type]
				plugin.store.weather_sounds_enabled = False
				plugin._fetch_and_present_radar_nowcast(force_refresh=False)
				self.assertEqual(len(browseable), 1)
			finally:
				plugin.terminate()


if __name__ == "__main__":
	unittest.main()
