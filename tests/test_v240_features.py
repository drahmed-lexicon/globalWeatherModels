# -*- coding: utf-8 -*-
"""Comprehensive offline unit tests for Global Weather Models v2.4.0 features:
1. Two-tier Auto Location (Windows Location + IP fallback + BigDataCloud reverse geocoding)
2. Live Airport METAR Ground Truth (AviationWeather.gov parsing, nearest selection, model delta)
3. Smart Best-Time Finder (2-3h optimal + non-overlapping runner-up windows for outdoor & road travel)
4. Space Weather (NOAA SWPC Kp & G/S/R scales + alerts), Bright Planets & Meteor Showers
5. Seismic Swarms (>=4 quakes / 24h / <=50 km), USGS PAGER levels, & 14-day River Flood Monitor (GloFAS)
6. Layer Shortcuts (Shift+L, Shift+M, Shift+B, Shift+O), Command Hub search, & CI/Release workflow hygiene
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
ADDON_PKG_PARENT = ROOT_DIR / "addon" / "globalPlugins"
if str(ADDON_PKG_PARENT) not in sys.path:
	sys.path.insert(0, str(ADDON_PKG_PARENT))

from globalWeatherModels import resolve_layer_action
from globalWeatherModels.alert_monitor import (
	evaluate_earthquake_alerts,
	evaluate_space_weather_alerts,
)
from globalWeatherModels.astronomy import (
	build_astronomy_report,
	compute_visible_planets,
	find_next_meteor_shower,
	format_astronomy_report_html,
	format_astronomy_report_text,
)
from globalWeatherModels.auto_location import (
	AutoLocationError,
	detect_current_location,
	detect_windows_location,
	format_detected_location_announcement,
)
from globalWeatherModels.best_time_finder import (
	find_best_time_windows,
	format_best_time_html,
	format_best_time_spoken,
	format_best_time_text,
)
from globalWeatherModels.earthquakes import (
	EarthquakeEvent,
	EarthquakeReport,
	describe_pager_alert,
	detect_seismic_swarms,
	format_earthquake_html,
	format_earthquake_text,
)
from globalWeatherModels.flood_monitor import (
	FloodMonitorClient,
	classify_river_discharge,
	format_flood_html,
	format_flood_spoken,
	format_flood_text,
	parse_flood_payload,
)
from globalWeatherModels.metar_client import (
	MetarClient,
	MetarComparisonReport,
	describe_flight_category,
	format_metar_html,
	format_metar_spoken_summary,
	format_metar_text,
	parse_metar_entry,
)
from globalWeatherModels.space_weather import (
	SpaceWeatherClient,
	SpaceWeatherReport,
	classify_space_weather,
	parse_noaa_kp_payload,
	parse_noaa_scales_payload,
)
from globalWeatherModels.weather_data import (
	AirQualityHourPoint,
	AirQualityReport,
	CurrentWeather,
	ForecastReport,
	HourlyForecastPoint,
	UnitPreferences,
)
from globalWeatherModels.weather_hub import build_hub_catalog, filter_hub_commands


class _FakeHttpResponse:
	"""Minimal context-manager HTTP response for offline `urlopen_fn` mocking."""

	def __init__(self, payload_obj) -> None:
		self._raw = json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")

	def read(self) -> bytes:
		return self._raw

	def __enter__(self):
		return self

	def __exit__(self, exc_type, exc, tb) -> bool:
		return False


def _make_urlopen(handler):
	def _fake_urlopen(req, timeout=10.0):
		url = req.full_url if hasattr(req, "full_url") else str(req)
		return _FakeHttpResponse(handler(url))

	return _fake_urlopen


class TestV240AutoLocation(unittest.TestCase):
	"""Track 1: Windows Location + BigDataCloud reverse geocode + IP fallback."""

	def test_windows_location_tier1_with_reverse_geocode(self) -> None:
		def fake_run(cmd, **kwargs):
			return SimpleNamespace(
				returncode=0,
				stdout='{"latitude": 30.0444, "longitude": 31.2357, "accuracy_m": 25.0}\n',
			)

		def fake_handler(url: str):
			self.assertIn("reverse-geocode-client", url)
			return {
				"locality": "الزمالك",
				"city": "القاهرة",
				"principalSubdivision": "محافظة القاهرة",
				"countryName": "مصر",
			}

		loc = detect_current_location(
			lang_preference="ar",
			run_fn=fake_run,
			urlopen_fn=_make_urlopen(fake_handler),
		)
		self.assertTrue(loc.is_precise)
		self.assertEqual(loc.source, "windows_location")
		self.assertAlmostEqual(loc.latitude, 30.0444, places=4)
		self.assertAlmostEqual(loc.longitude, 31.2357, places=4)
		self.assertIn("الزمالك", loc.name)
		self.assertIn("دقيقة", loc.precision_label("ar"))
		spoken = format_detected_location_announcement(loc, "ar")
		self.assertIn("الزمالك", spoken)
		self.assertIn("خدمة موقع ويندوز", spoken)

	def test_ip_fallback_when_windows_location_fails(self) -> None:
		def fake_run(cmd, **kwargs):
			return SimpleNamespace(returncode=1, stdout="")

		def fake_handler(url: str):
			self.assertIn("ipwho.is", url)
			return {
				"success": True,
				"latitude": 24.7136,
				"longitude": 46.6753,
				"city": "Riyadh",
				"region": "Riyadh Region",
				"country": "Saudi Arabia",
				"timezone": {"id": "Asia/Riyadh"},
			}

		loc = detect_current_location(
			lang_preference="en",
			run_fn=fake_run,
			urlopen_fn=_make_urlopen(fake_handler),
		)
		self.assertFalse(loc.is_precise)
		self.assertEqual(loc.source, "ip_fallback")
		self.assertEqual(loc.name, "Riyadh")
		self.assertEqual(loc.timezone, "Asia/Riyadh")
		self.assertIn("Approximate (via IP)", loc.precision_label("en"))

	def test_both_tiers_fail_raises_error(self) -> None:
		def fake_run(cmd, **kwargs):
			raise TimeoutError("timed out")

		self.assertIsNone(detect_windows_location(run_fn=fake_run))
		with self.assertRaises(AutoLocationError):
			detect_current_location(
				lang_preference="en",
				run_fn=fake_run,
				urlopen_fn=_make_urlopen(lambda url: {"success": False, "message": "quota"}),
			)


class TestV240AirportMetar(unittest.TestCase):
	"""Track 2: Live Airport METAR Ground-Truth client & model comparison."""

	def test_nearest_airport_selection_and_model_comparison(self) -> None:
		sample_entries = [
			{
				"icaoId": "HEAX",
				"name": "Alexandria Intl",
				"lat": 31.1839,
				"lon": 29.9489,
				"temp": 24.0,
				"dewp": 18.0,
				"wdir": 330,
				"wspd": 12,
				"wgst": 20,
				"altim": 1014.2,
				"visib": "10+",
				"fltCat": "VFR",
				"rawOb": "HEAX 261200Z 33012G20KT 9999 FEW025 24/18 Q1014",
			},
			{
				"icaoId": "HECA",
				"name": "Cairo Intl Airport",
				"lat": 30.1219,
				"lon": 31.4056,
				"temp": 29.0,
				"dewp": 11.0,
				"wdir": 20,
				"wspd": 10,
				"altim": 1012.5,
				"visib": "6",
				"fltCat": "MVFR",
				"rawOb": "HECA 261200Z 02010KT 9999 SCT030 29/11 Q1012",
				"clouds": [{"cover": "SCT", "base": 3000}],
			},
		]

		client = MetarClient(urlopen_fn=_make_urlopen(lambda url: sample_entries))
		obs = client.fetch_nearest_metar(30.0444, 31.2357)
		self.assertEqual(obs.icao_id, "HECA")
		self.assertIsNotNone(obs.distance_km)
		self.assertLess(obs.distance_km, 25.0)
		self.assertAlmostEqual(obs.temp_c, 29.0)
		self.assertAlmostEqual(obs.wind_speed_kmh, 18.5, places=1)
		self.assertIn("MVFR", describe_flight_category("MVFR", "en"))

		comp = MetarComparisonReport(
			location_name="Cairo",
			observation=obs,
			model_id="ecmwf_ifs025",
			model_temp_c=27.5,
		)
		self.assertAlmostEqual(comp.temp_diff_c, 1.5, places=1)
		spoken_ar = format_metar_spoken_summary(comp, UnitPreferences(), "ar")
		self.assertIn("HECA", spoken_ar)
		self.assertIn("Cairo Intl Airport", spoken_ar)
		txt_en = format_metar_text(comp, UnitPreferences(), "en")
		self.assertIn("HECA 261200Z", txt_en)
		html_ar = format_metar_html(comp, UnitPreferences(), "ar")
		self.assertIn("<table", html_ar)
		self.assertIn("HECA", html_ar)

	def test_parse_metar_entry_rejects_invalid_coords(self) -> None:
		self.assertIsNone(parse_metar_entry({"icaoId": "XXXX"}))


class TestV240BestTimeFinder(unittest.TestCase):
	"""Track 3: Smart Best-Time Finder for outdoor walking/sports and road travel."""

	def test_picks_clean_afternoon_and_non_overlapping_runner_up(self) -> None:
		hourly = []
		aq_hourly = []
		for h in range(30):
			day = 26 + (h // 24)
			hr = h % 24
			ts = f"2026-12-{day:02d}T{hr:02d}:00"
			if 0 <= h <= 5:
				t, w, g, p, vis, wmo, dust = 12.0, 35.0, 55.0, 8.0, 800.0, 95, 20.0
			elif 10 <= h <= 13:
				t, w, g, p, vis, wmo, dust = 22.0, 8.0, 14.0, 0.0, 20000.0, 1, 15.0
			elif 14 <= h <= 18:
				t, w, g, p, vis, wmo, dust = 39.0, 40.0, 62.0, 0.0, 2500.0, 2, 260.0
			elif 20 <= h <= 23:
				t, w, g, p, vis, wmo, dust = 20.0, 10.0, 16.0, 0.0, 18000.0, 0, 20.0
			else:
				t, w, g, p, vis, wmo, dust = 17.0, 18.0, 28.0, 1.5, 9000.0, 61, 45.0

			hourly.append(
				HourlyForecastPoint(
					time=ts,
					temperature_c=t,
					apparent_temperature_c=t,
					wind_speed_kmh=w,
					wind_gusts_kmh=g,
					precipitation_mm=p,
					precip_prob_pct=80.0 if p > 0 else 5.0,
					visibility_m=vis,
					uv_index=3.0 if 10 <= hr <= 15 else 0.0,
					weather_code=wmo,
				)
			)
			aq_hourly.append(AirQualityHourPoint(time=ts, dust_ugm3=dust))

		fc = ForecastReport(
			location_name="Cairo",
			latitude=30.04,
			longitude=31.23,
			model_id="ecmwf_ifs025",
			timezone="Africa/Cairo",
			fetched_at="2026-12-26T00:00",
			current=CurrentWeather(time="2026-12-26T00:00", temperature_c=12.0),
			hourly=hourly,
		)
		aq = AirQualityReport(
			location_name="Cairo",
			latitude=30.04,
			longitude=31.23,
			timezone="Africa/Cairo",
			fetched_at="2026-12-26T00:00",
			current=aq_hourly[0],
			hourly=aq_hourly,
		)

		report = find_best_time_windows(fc, air_quality=aq, window_hours=3)
		self.assertIsNotNone(report.outdoor_best)
		self.assertIsNotNone(report.outdoor_alt)
		self.assertIsNotNone(report.travel_best)
		self.assertGreaterEqual(report.outdoor_best.score, 90)
		self.assertIn("T10:00", report.outdoor_best.start_time)
		self.assertNotEqual(report.outdoor_best.start_time, report.outdoor_alt.start_time)
		self.assertGreater(report.travel_best.score, 85)

		spoken = format_best_time_spoken(report, "ar")
		self.assertIn("Cairo", spoken)
		txt = format_best_time_text(report, UnitPreferences(), "en")
		self.assertIn("Outdoor", txt)
		html_out = format_best_time_html(report, UnitPreferences(), "ar")
		self.assertIn("<table", html_out)


class TestV240SpaceWeatherAndAstronomy(unittest.TestCase):
	"""Track 4: NOAA SWPC Space Weather, Bright Planets & Meteor Showers."""

	def test_noaa_kp_and_scales_parsing_and_storm_alert(self) -> None:
		kp_payload = [
			["time_tag", "Kp", "a_running", "station_count"],
			["2026-12-26 09:00:00.000", "3.33", "18", "8"],
			["2026-12-26 12:00:00.000", "6.33", "94", "8"],
		]
		scales_payload = {
			"0": {
				"G": {"Scale": "2", "Text": "moderate"},
				"S": {"Scale": "1", "Text": "minor"},
				"R": {"Scale": "0", "Text": "none"},
			}
		}
		kp, kp_t = parse_noaa_kp_payload(kp_payload)
		self.assertAlmostEqual(kp, 6.33)
		self.assertIn("2026-12-26", kp_t)

		g, g_txt, s, s_txt, r, r_txt = parse_noaa_scales_payload(scales_payload)
		self.assertEqual((g, s, r), (2, 1, 0))
		self.assertEqual(g_txt, "moderate")

		code, ar_lbl, en_lbl = classify_space_weather(kp, g)
		self.assertEqual(code, "storm")
		self.assertIn("G2", ar_lbl)
		self.assertIn("G2", en_lbl)

		sw_client = SpaceWeatherClient(
			urlopen_fn=_make_urlopen(lambda url: kp_payload if "k-index" in url else scales_payload)
		)
		sw_rep = sw_client.fetch_space_weather(force_refresh=True)
		self.assertTrue(sw_rep.is_geomagnetic_storm)
		self.assertTrue(sw_rep.is_alert_worthy)

		alerts = evaluate_space_weather_alerts(sw_rep)
		self.assertEqual(len(alerts), 1)
		self.assertTrue(alerts[0].kind.startswith("space_weather_"))

	def test_planets_meteor_showers_and_astronomy_report_integration(self) -> None:
		dt = datetime(2026, 8, 10, 21, 0, tzinfo=dt_timezone.utc)
		planets = compute_visible_planets(dt)
		self.assertEqual(len(planets), 4)
		self.assertEqual({p.name_en for p in planets}, {"Venus", "Mars", "Jupiter", "Saturn"})

		shower = find_next_meteor_shower(dt.date())
		self.assertEqual(shower.name_en, "Perseids")
		self.assertLessEqual(shower.days_until_peak, 3)

		sw_rep = SpaceWeatherReport(
			kp_index=2.33,
			kp_time_utc="2026-08-10 21:00:00",
			g_scale=0,
			s_scale=0,
			r_scale=0,
			status_code="quiet",
			status_ar="هادئ",
			status_en="Quiet",
		)
		fc = ForecastReport(
			location_name="Cairo",
			latitude=30.0444,
			longitude=31.2357,
			model_id="ecmwf_ifs025",
			timezone="Africa/Cairo",
			fetched_at="2026-08-10T21:00:00Z",
			current=CurrentWeather(time="2026-08-10T21:00", cloud_cover_pct=10.0),
		)
		astro = build_astronomy_report(fc, reference_utc=dt, space_weather=sw_rep)
		self.assertEqual(len(astro.visible_planets), 4)
		self.assertIsNotNone(astro.next_meteor_shower)
		self.assertIsNotNone(astro.space_weather)

		txt_ar = format_astronomy_report_text(astro, "ar")
		self.assertIn("البرشاويات", txt_ar)
		self.assertIn("طقس الفضاء", txt_ar)
		html_en = format_astronomy_report_html(astro, "en")
		self.assertIn("Perseids", html_en)
		self.assertIn("Kp-Index", html_en)


class TestV240SeismicSwarmsAndRiverFlood(unittest.TestCase):
	"""Track 5: Seismic Swarms, USGS PAGER alerts, & 14-day GloFAS River Flood Monitor."""

	def test_seismic_swarm_detection_pager_and_alert_emission(self) -> None:
		base_dt = datetime(2026, 12, 26, 8, 0, tzinfo=dt_timezone.utc)
		events = [
			EarthquakeEvent(
				event_id=f"us_sw_{i}",
				source="USGS",
				magnitude=3.8 + i * 0.2,
				mag_type="ml",
				place="Dodecanese Islands, Greece",
				latitude=36.50 + i * 0.03,
				longitude=27.10 + i * 0.02,
				depth_km=10.0,
				time_utc=base_dt + timedelta(hours=i),
				time_iso=(base_dt + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
				pager_alert="orange" if i == 3 else "green",
			)
			for i in range(4)
		]
		swarms = detect_seismic_swarms(events, min_count=4, window_hours=24.0, max_radius_km=50.0)
		self.assertEqual(len(swarms), 1)
		self.assertEqual(swarms[0].count, 4)
		self.assertAlmostEqual(swarms[0].max_magnitude, 4.4, places=1)
		self.assertIn("Orange", describe_pager_alert("orange", "en"))
		self.assertIn("برتقالي", describe_pager_alert("orange", "ar"))

		eq_report = EarthquakeReport(
			mode="nearby_7d",
			location_name="Athens",
			latitude=37.98,
			longitude=23.72,
			radius_km=500.0,
			min_magnitude=3.0,
			source_mode="both",
			fetched_at="2026-12-26T12:00:00Z",
			events=events,
		)
		txt = format_earthquake_text(eq_report, "ar")
		self.assertIn("سرب زلزالي", txt)
		self.assertIn("PAGER", txt)
		html_en = format_earthquake_html(eq_report, "en")
		self.assertIn("Seismic Swarm", html_en)

		alerts = evaluate_earthquake_alerts(
			location_id="loc_ath",
			location_name="Athens",
			latitude=37.98,
			longitude=23.72,
			nearby_events=events,
			min_nearby_mag=3.5,
		)
		self.assertTrue(any(a.kind.startswith("earthquake_swarm_") for a in alerts))

	def test_river_flood_monitor_classification_and_non_river_handling(self) -> None:
		code, _ar, _en, ratio = classify_river_discharge(420.0, 150.0)
		self.assertEqual(code, "flood_warning")
		self.assertAlmostEqual(ratio, 2.8, places=2)

		code_norm, _, _, _ = classify_river_discharge(120.0, 110.0)
		self.assertEqual(code_norm, "normal")

		payload = {
			"daily": {
				"time": ["2026-12-26", "2026-12-27", "2026-12-28"],
				"river_discharge": [180.0, 410.0, 320.0],
				"river_discharge_mean": [150.0, 155.0, 150.0],
				"river_discharge_max": [210.0, 500.0, 390.0],
			}
		}
		client = FloodMonitorClient(urlopen_fn=_make_urlopen(lambda url: payload))
		rep = client.fetch_river_discharge(30.04, 31.23, "Cairo")
		self.assertTrue(rep.has_river_data)
		self.assertEqual(rep.status_code, "flood_warning")
		self.assertEqual(rep.peak_date, "2026-12-27")
		self.assertIn("تحذير فيضان", format_flood_spoken(rep, "ar"))
		self.assertIn("410.0", format_flood_text(rep, "en"))
		self.assertIn("<table", format_flood_html(rep, "ar"))

		empty_rep = parse_flood_payload(
			{"daily": {"time": ["2026-12-26"], "river_discharge": [None]}},
			"Desert",
			23.0,
			25.0,
		)
		self.assertFalse(empty_rep.has_river_data)
		self.assertEqual(empty_rep.status_code, "no_river")


class TestV240ShortcutsHubAndWorkflow(unittest.TestCase):
	"""Track 6: Layer shortcuts, Command Hub discoverability, and GitHub Actions CI/Release workflow."""

	def test_new_v240_layer_shortcuts_english_arabic_and_vk(self) -> None:
		g = lambda ident, vk=None: SimpleNamespace(identifiers=[ident], vkCode=vk)
		self.assertEqual(resolve_layer_action(g("kb:shift+l")), "auto_detect_location")
		self.assertEqual(resolve_layer_action(g("kb:shift+م")), "auto_detect_location")
		self.assertEqual(resolve_layer_action(g("kb:shift+m")), "metar_airport")
		self.assertEqual(resolve_layer_action(g("kb:shift+b")), "best_time_finder")
		self.assertEqual(resolve_layer_action(g("kb:shift+o")), "flood_monitor")
		# VK fallback when non-Latin keyboard sends unmapped symbol with Shift modifier
		self.assertEqual(resolve_layer_action(g("kb:shift+/", ord("L"))), "auto_detect_location")
		self.assertEqual(resolve_layer_action(g("kb:shift+’", ord("M"))), "metar_airport")
		self.assertEqual(resolve_layer_action(g("kb:shift+لآ", ord("B"))), "best_time_finder")
		self.assertEqual(resolve_layer_action(g("kb:shift+×", ord("O"))), "flood_monitor")

	def test_command_hub_includes_all_v240_tools(self) -> None:
		catalog = build_hub_catalog()
		ids = {a.action_id for a in catalog}
		for expected in (
			"auto_detect_location",
			"metar_airport",
			"best_time_finder",
			"space_weather_planets",
			"flood_monitor",
		):
			self.assertIn(expected, ids)
		self.assertTrue(any(a.action_id == "metar_airport" for a in filter_hub_commands(catalog, "METAR")))
		self.assertTrue(any(a.action_id == "flood_monitor" for a in filter_hub_commands(catalog, "فيضان")))

	def test_github_actions_ci_release_workflow_exists(self) -> None:
		wf_path = ROOT_DIR / ".github" / "workflows" / "ci-release.yml"
		self.assertTrue(wf_path.is_file(), f"Missing workflow file: {wf_path}")
		content = wf_path.read_text(encoding="utf-8")
		self.assertIn("windows-latest", content)
		self.assertIn("python -m unittest discover -s tests -v", content)
		self.assertIn("python build_addon.py", content)
		self.assertIn("refs/tags/v", content)
		self.assertIn("gh release create", content)


if __name__ == "__main__":
	unittest.main()
