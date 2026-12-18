# -*- coding: utf-8 -*-
"""Comprehensive v1.3.0 unit tests: Air Quality & Dust, Marine Weather, Background Severe Alert Monitor, Audio Sonification, and Layer Commands."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import wave

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if PLUGIN_PARENT not in sys.path:
	sys.path.insert(0, PLUGIN_PARENT)

from globalWeatherModels import GlobalPlugin, resolve_layer_action  # noqa: E402
from globalWeatherModels.air_marine_analyzer import (  # noqa: E402
	analyze_air_quality,
	classify_aqi,
	classify_douglas_sea_state,
	format_air_quality_html,
	format_air_quality_speech,
	format_marine_html,
	format_marine_inland_message,
	select_air_quality_sound,
	select_marine_sound,
)
from globalWeatherModels.alert_monitor import (  # noqa: E402
	AlertDeduplicator,
	SevereWeatherAlertMonitor,
	evaluate_severe_alerts,
	format_alerts_html,
	format_alerts_spoken,
)
from globalWeatherModels.api import OpenMeteoClient  # noqa: E402
from globalWeatherModels.config_store import ConfigStore  # noqa: E402
from globalWeatherModels.sonification import (  # noqa: E402
	MAX_FREQ_HZ,
	MID_FREQ_HZ,
	MIN_FREQ_HZ,
	SonificationPlayer,
	build_sonification_series,
	synthesize_sonification_wav,
	values_to_frequencies,
)
from globalWeatherModels.sound_manager import WeatherSoundManager  # noqa: E402
from globalWeatherModels.weather_data import (  # noqa: E402
	CurrentWeather,
	DailyForecastPoint,
	ForecastReport,
	HourlyForecastPoint,
	UnitPreferences,
)


class _FakeHttpResponse:
	def __init__(self, payload: object) -> None:
		self._bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

	def read(self) -> bytes:
		return self._bytes

	def __enter__(self) -> "_FakeHttpResponse":
		return self

	def __exit__(self, exc_type, exc_val, exc_tb) -> None:
		return None


def _sample_air_quality_payload(peak_dust: float = 240.0, include_pollen_null: bool = True) -> dict:
	times = [f"2026-12-12T{h % 24:02d}:00" for h in range(48)]
	dust_series = [35.0] * 48
	dust_series[6] = 120.0
	dust_series[7] = peak_dust
	dust_series[8] = 165.0
	return {
		"latitude": 24.7136,
		"longitude": 46.6753,
		"timezone": "Asia/Riyadh",
		"current": {
			"time": "2026-12-12T00:00",
			"dust": 45.0,
			"pm10": 62.0,
			"pm2_5": 24.5,
			"european_aqi": 48,
			"us_aqi": 78,
			"uv_index": 6.2,
			"aerosol_optical_depth": 0.42,
			"grass_pollen": None if include_pollen_null else 12.4,
			"olive_pollen": None,
			"birch_pollen": None,
		},
		"hourly": {
			"time": times,
			"dust": dust_series,
			"pm10": [d * 1.15 for d in dust_series],
			"pm2_5": [d * 0.35 for d in dust_series],
			"european_aqi": [50 if d < 100 else 95 for d in dust_series],
			"us_aqi": [80 if d < 100 else 168 for d in dust_series],
			"uv_index": [5.0] * 48,
			"aerosol_optical_depth": [0.35 if d < 100 else 0.95 for d in dust_series],
			"grass_pollen": [None] * 48 if include_pollen_null else [8.0] * 48,
			"olive_pollen": [None] * 48,
			"birch_pollen": [None] * 48,
		},
	}


def _sample_marine_payload(inland_null: bool = False) -> dict:
	times = [f"2026-12-12T{h % 24:02d}:00" for h in range(48)]
	days = [f"2026-12-{12 + d:02d}" for d in range(5)]
	if inland_null:
		return {
			"latitude": 24.7136,
			"longitude": 46.6753,
			"timezone": "Asia/Riyadh",
			"current": {
				"time": "2026-12-12T00:00",
				"wave_height": None,
				"wave_direction": None,
				"wave_period": None,
				"wind_wave_height": None,
				"swell_wave_height": None,
				"sea_surface_temperature": None,
			},
			"hourly": {
				"time": times,
				"wave_height": [None] * 48,
				"wave_direction": [None] * 48,
				"wave_period": [None] * 48,
				"wind_wave_height": [None] * 48,
				"swell_wave_height": [None] * 48,
				"sea_surface_temperature": [None] * 48,
			},
			"daily": {
				"time": days,
				"wave_height_max": [None] * 5,
				"wave_direction_dominant": [None] * 5,
				"wave_period_max": [None] * 5,
				"wind_wave_height_max": [None] * 5,
				"swell_wave_height_max": [None] * 5,
			},
		}

	return {
		"latitude": 31.2001,
		"longitude": 29.9187,
		"timezone": "Africa/Cairo",
		"current": {
			"time": "2026-12-12T12:00",
			"wave_height": 1.85,
			"wave_direction": 315.0,
			"wave_period": 7.4,
			"wind_wave_height": 1.20,
			"swell_wave_height": 1.35,
			"sea_surface_temperature": 21.6,
		},
		"hourly": {
			"time": times,
			"wave_height": [1.85] * 48,
			"wave_direction": [315.0] * 48,
			"wave_period": [7.4] * 48,
			"wind_wave_height": [1.20] * 48,
			"swell_wave_height": [1.35] * 48,
			"sea_surface_temperature": [21.6] * 48,
		},
		"daily": {
			"time": days,
			"wave_height_max": [1.9, 2.6, 3.2, 1.4, 0.8],
			"wave_direction_dominant": [315.0, 300.0, 290.0, 320.0, 340.0],
			"wave_period_max": [7.5, 8.2, 9.0, 6.8, 5.5],
			"wind_wave_height_max": [1.3, 2.0, 2.5, 0.9, 0.5],
			"swell_wave_height_max": [1.4, 1.7, 2.1, 1.1, 0.6],
		},
	}


def _build_severe_test_forecast(
	pressure_drop_hpa: float = 7.0,
	gust_kmh: float = 68.0,
	precip_1h_mm: float = 14.0,
	wmo_code: int = 95,
	temp_c: float = 43.5,
) -> ForecastReport:
	hourly = []
	for i in range(24):
		p_val = 1016.0 - (pressure_drop_hpa if i >= 6 else 0.0)
		hourly.append(
			HourlyForecastPoint(
				time=f"2026-12-12T{i:02d}:00",
				temperature_c=temp_c if i == 4 else 24.0,
				apparent_temperature_c=24.0,
				humidity_pct=50.0,
				dew_point_c=11.0,
				pressure_msl_hpa=p_val,
				wind_speed_kmh=28.0,
				wind_gusts_kmh=gust_kmh if i == 5 else 25.0,
				wind_direction_deg=270.0,
				cloud_cover_pct=75.0,
				precipitation_mm=precip_1h_mm if i == 3 else 0.0,
				precip_prob_pct=85.0 if i == 3 else 10.0,
				visibility_m=8000.0,
				uv_index=5.0,
				weather_code=wmo_code if i == 3 else 2,
				cape_jkg=1350.0 if i == 3 else 120.0,
			)
		)
	cur = CurrentWeather(
		time="2026-12-12T00:00",
		temperature_c=24.0,
		apparent_temperature_c=24.0,
		humidity_pct=50.0,
		dew_point_c=11.0,
		pressure_msl_hpa=1016.0,
		wind_speed_kmh=22.0,
		wind_gusts_kmh=30.0,
		wind_direction_deg=270.0,
		cloud_cover_pct=60.0,
		precipitation_mm=0.0,
		rain_mm=0.0,
		snowfall_cm=0.0,
		visibility_m=9000.0,
		uv_index=5.0,
		weather_code=2,
		is_day=True,
	)
	daily = [
		DailyForecastPoint(
			date=f"2026-12-{12 + d:02d}",
			weather_code=2,
			temp_max_c=24.0 + d,
			temp_min_c=14.0 + d * 0.5,
			apparent_max_c=24.0 + d,
			apparent_min_c=14.0,
			precip_sum_mm=float(d),
			precip_prob_max_pct=20.0,
			wind_max_kmh=22.0,
			wind_gusts_max_kmh=32.0,
			wind_dir_dominant_deg=280.0,
			sunrise=f"2026-12-{12 + d:02d}T06:30",
			sunset=f"2026-12-{12 + d:02d}T17:05",
			uv_index_max=6.0,
		)
		for d in range(7)
	]
	return ForecastReport(
		location_name="الرياض",
		latitude=24.7136,
		longitude=46.6753,
		elevation_m=612.0,
		timezone="Asia/Riyadh",
		model_id="ecmwf_ifs025",
		current=cur,
		hourly=hourly,
		daily=daily,
	)


class TestAirQualityAndMarine(unittest.TestCase):
	def test_air_quality_parsing_dust_storm_detection_and_null_pollen_handling(self) -> None:
		client = OpenMeteoClient(
			urlopen_fn=lambda req, timeout=15: _FakeHttpResponse(
				_sample_air_quality_payload(peak_dust=245.0, include_pollen_null=True)
			)
		)
		report = client.fetch_air_quality(24.7136, 46.6753, "الرياض")
		self.assertAlmostEqual(report.current.dust_ugm3, 45.0)
		self.assertIsNone(report.current.grass_pollen)
		self.assertEqual(len(report.hourly), 48)

		analysis = analyze_air_quality(report)
		self.assertEqual(analysis.aqi_tier, "moderate")
		self.assertTrue(analysis.has_notable_dust)
		self.assertTrue(analysis.has_dust_storm)
		self.assertFalse(analysis.has_pollen_data)
		self.assertEqual(analysis.onset_time, "2026-12-12T06:00")
		self.assertEqual(analysis.peak_time, "2026-12-12T07:00")
		self.assertAlmostEqual(analysis.peak_dust_ugm3, 245.0)
		self.assertEqual(select_air_quality_sound(report, analysis), "dust")

		# Verify 6-tier AQI classifier
		self.assertEqual(classify_aqi(us_aqi=20)[0], "excellent")
		self.assertEqual(classify_aqi(us_aqi=45)[0], "good")
		self.assertEqual(classify_aqi(us_aqi=85)[0], "moderate")
		self.assertEqual(classify_aqi(us_aqi=130)[0], "sensitive")
		self.assertEqual(classify_aqi(us_aqi=190)[0], "unhealthy")
		self.assertEqual(classify_aqi(us_aqi=310)[0], "hazardous")

		# Verify Arabic & English HTML and spoken output omit missing pollen cleanly
		html_ar = format_air_quality_html(report, "ar")
		self.assertIn("عاصفة ترابية", html_ar)
		self.assertNotIn("حبوب لقاح", html_ar)
		spoken_ar = format_air_quality_speech(report, "ar")
		self.assertIn("245", spoken_ar)

	def test_marine_weather_coastal_douglas_scale_and_inland_null_or_http400(self) -> None:
		# 1. Coastal location with valid wave data
		coastal_client = OpenMeteoClient(
			urlopen_fn=lambda req, timeout=15: _FakeHttpResponse(_sample_marine_payload(inland_null=False))
		)
		coastal = coastal_client.fetch_marine_weather(31.2001, 29.9187, "الإسكندرية")
		self.assertFalse(coastal.is_inland)
		self.assertAlmostEqual(coastal.current.wave_height_m, 1.85)
		deg, st_ar, st_en, _adv_ar, _adv_en = classify_douglas_sea_state(coastal.current.wave_height_m)
		self.assertEqual(deg, 4)
		self.assertEqual(st_ar, "معتدل الموج")
		self.assertEqual(st_en, "Moderate")
		self.assertEqual(select_marine_sound(coastal), "marine")
		html_coastal = format_marine_html(coastal, UnitPreferences(), "ar")
		self.assertIn("مقياس دوغلاس", html_coastal)
		self.assertIn("1.85", html_coastal)

		# 2. Inland location returning all-null wave values
		inland_null_client = OpenMeteoClient(
			urlopen_fn=lambda req, timeout=15: _FakeHttpResponse(_sample_marine_payload(inland_null=True))
		)
		inland_rep = inland_null_client.fetch_marine_weather(24.7136, 46.6753, "الرياض")
		self.assertTrue(inland_rep.is_inland)
		self.assertEqual(
			format_marine_inland_message("ar"),
			"الموقع المحدد منطقة داخلية ولا تتوفر له بيانات بحرية.",
		)

		# 3. Inland location where Open-Meteo Marine returns HTTP 400 "No data is available for this location"
		def raise_inland_400(req, timeout=15):
			body = io.BytesIO(b'{"error": true, "reason": "No data is available for this location"}')
			raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, body)

		inland_400_client = OpenMeteoClient(urlopen_fn=raise_inland_400)
		inland_rep2 = inland_400_client.fetch_marine_weather(24.7136, 46.6753, "الرياض")
		self.assertTrue(inland_rep2.is_inland)


class TestAlertMonitorAndDeduplication(unittest.TestCase):
	def test_severe_weather_criteria_and_4hour_smart_deduplication(self) -> None:
		fc_report = _build_severe_test_forecast()
		aq_client = OpenMeteoClient(
			urlopen_fn=lambda req, timeout=15: _FakeHttpResponse(_sample_air_quality_payload(peak_dust=210.0))
		)
		aq_report = aq_client.fetch_air_quality(24.7136, 46.6753, "الرياض")

		alerts = evaluate_severe_alerts(
			location_id="riyadh",
			location_name="الرياض",
			forecast_report=fc_report,
			air_quality_report=aq_report,
			cur_hour_index=0,
		)
		kinds = {a.kind for a in alerts}
		self.assertIn("pressure_drop", kinds)
		self.assertIn("extreme_wind", kinds)
		self.assertIn("heavy_rain", kinds)
		self.assertIn("severe_thunderstorm", kinds)
		self.assertIn("dust_storm", kinds)
		self.assertIn("extreme_heat", kinds)

		# Verify frost alert (<= 0°C) as well
		frost_fc = _build_severe_test_forecast(temp_c=-2.0)
		frost_kinds = {a.kind for a in evaluate_severe_alerts("riyadh", "الرياض", frost_fc, None, 0)}
		self.assertIn("frost_freeze", frost_kinds)

		# Test 4-hour smart cooldown deduplication + escalation override
		fake_clock = [1000.0]
		dedup = AlertDeduplicator(cooldown_seconds=4 * 3600.0, clock=lambda: fake_clock[0])

		first_emit = dedup.filter_new_or_escalated(alerts)
		self.assertEqual(len(first_emit), len(alerts))

		# Within 1 hour with identical severity -> suppressed (0 alerts)
		fake_clock[0] += 3600.0
		second_emit = dedup.filter_new_or_escalated(alerts)
		self.assertEqual(second_emit, [])

		# Escalate wind gusts by >=20% within cooldown -> re-emits extreme_wind alert!
		escalated_fc = _build_severe_test_forecast(gust_kmh=92.0)
		escalated_alerts = evaluate_severe_alerts("riyadh", "الرياض", escalated_fc, aq_report, 0)
		third_emit = dedup.filter_new_or_escalated(escalated_alerts)
		self.assertEqual([a.kind for a in third_emit], ["extreme_wind"])

		# After 4 hours expire -> full alerts eligible again
		fake_clock[0] += 4 * 3600.0 + 10.0
		fourth_emit = dedup.filter_new_or_escalated(escalated_alerts)
		self.assertEqual(len(fourth_emit), len(escalated_alerts))

		html_alerts = format_alerts_html(alerts, "ar")
		self.assertIn("هبوط حاد في الضغط الجوي", html_alerts)
		self.assertIn("الرياض", format_alerts_spoken(alerts, "ar"))

	def test_background_monitor_thread_lifecycle_and_clean_stop(self) -> None:
		with tempfile.TemporaryDirectory() as tmpdir:
			store = ConfigStore(storage_dir=tmpdir, use_nvda_conf=False)
			store.add_location("الرياض", 24.7136, 46.6753)
			store.alerts_enabled = True

			def fake_urlopen(req, timeout=15):
				url = req.full_url
				if "air-quality-api" in url:
					return _FakeHttpResponse(_sample_air_quality_payload(peak_dust=220.0))
				# Return simple forecast with 68 km/h wind gusts
				fc = _build_severe_test_forecast(pressure_drop_hpa=1.0, precip_1h_mm=0.0, wmo_code=1, temp_c=28.0)
				return _FakeHttpResponse(
					{
						"latitude": 24.7136,
						"longitude": 46.6753,
						"timezone": "Asia/Riyadh",
						"current": {
							"time": "2026-12-12T00:00",
							"temperature_2m": 28.0,
							"weather_code": 1,
							"wind_speed_10m": 25.0,
							"wind_gusts_10m": 68.0,
							"pressure_msl": 1014.0,
						},
						"hourly": {
							"time": [h.time for h in fc.hourly],
							"temperature_2m": [h.temperature_c for h in fc.hourly],
							"wind_gusts_10m": [h.wind_gusts_kmh for h in fc.hourly],
							"pressure_msl": [h.pressure_msl_hpa for h in fc.hourly],
							"precipitation": [0.0 for _ in fc.hourly],
							"weather_code": [1 for _ in fc.hourly],
						},
						"daily": {"time": []},
					}
				)

			client = OpenMeteoClient(urlopen_fn=fake_urlopen)
			received_event = threading.Event()
			received_batches: list = []

			def on_alert(batch) -> None:
				received_batches.append(batch)
				received_event.set()

			monitor = SevereWeatherAlertMonitor(
				store=store,
				client=client,
				sound_manager=WeatherSoundManager(play_wave_fn=lambda p: None),
				on_alert_callback=on_alert,
				initial_delay_seconds=0.02,
			)
			monitor.start()
			self.assertTrue(monitor.is_running)
			self.assertTrue(received_event.wait(timeout=6.0), "Background monitor did not fire alert callback")
			self.assertGreaterEqual(len(received_batches[0]), 1)

			t0 = time.monotonic()
			monitor.stop(timeout=1.5)
			elapsed = time.monotonic() - t0
			self.assertFalse(monitor.is_running)
			self.assertLess(elapsed, 0.5, "Monitor thread took too long to stop")


class TestAudioSonificationAndLayerKeys(unittest.TestCase):
	def test_sonification_frequency_mapping_flat_values_and_wav_playback(self) -> None:
		# 1. Increasing series maps smoothly from 240 Hz to 880 Hz
		freqs = values_to_frequencies([10.0, 20.0, 30.0])
		self.assertEqual(len(freqs), 3)
		self.assertAlmostEqual(freqs[0], MIN_FREQ_HZ, places=1)
		self.assertAlmostEqual(freqs[-1], MAX_FREQ_HZ, places=1)
		self.assertLess(freqs[0], freqs[1])
		self.assertLess(freqs[1], freqs[2])

		# 2. Constant / equal values do NOT divide by zero and map to geometric center (~459.57 Hz)
		flat_freqs = values_to_frequencies([1013.25, 1013.25, 1013.25, 1013.25])
		self.assertEqual(len(flat_freqs), 4)
		for f_val in flat_freqs:
			self.assertAlmostEqual(f_val, MID_FREQ_HZ, places=1)

		# 3. Empty / None values return empty list safely
		self.assertEqual(values_to_frequencies([None, None]), [])

		# 4. Build series for temperature (24h & 7d), pressure, precipitation, and dust
		fc = _build_severe_test_forecast()
		units = UnitPreferences()
		temp_series = build_sonification_series("temperature", "24h", units, "ar", forecast_report=fc)
		self.assertIn("منحنى درجة الحرارة", temp_series.spoken_intro)
		self.assertEqual(len(temp_series.frequencies_hz), 24)

		temp_7d = build_sonification_series("temperature", "7d", units, "en", forecast_report=fc)
		self.assertIn("Temperature curve for the next 7 days", temp_7d.spoken_intro)
		self.assertEqual(len(temp_7d.frequencies_hz), 7)

		# 5. Synthesize WAV and play/stop via SonificationPlayer
		played_files: list[str] = []
		snd_mgr = WeatherSoundManager(play_wave_fn=lambda path: played_files.append(path))
		with tempfile.TemporaryDirectory() as tmpdir:
			wav_file = os.path.join(tmpdir, "test_curve.wav")
			dur = synthesize_sonification_wav(temp_series.frequencies_hz, wav_file, total_duration_sec=3.0)
			self.assertGreater(dur, 2.5)
			with wave.open(wav_file, "rb") as wf:
				self.assertEqual(wf.getframerate(), 44100)
				self.assertEqual(wf.getsampwidth(), 2)

			player = SonificationPlayer(snd_mgr, temp_dir=tmpdir)
			self.assertTrue(player.play_series(temp_series, speed="fast", volume="medium"))
			self.assertEqual(len(played_files), 1)
			self.assertTrue(player.is_playing)
			self.assertTrue(player.stop())
			self.assertFalse(player.is_playing)

	def test_command_layer_shortcuts_a_o_e_g_english_and_arabic(self) -> None:
		g_a = types.SimpleNamespace(identifiers=["kb:a"], vkCode=0x41)
		g_a_ar = types.SimpleNamespace(identifiers=["kb:ش"], vkCode=0x41)
		g_o = types.SimpleNamespace(identifiers=["kb:o"], vkCode=0x4F)
		g_o_ar = types.SimpleNamespace(identifiers=["kb:خ"], vkCode=0x4F)
		g_e = types.SimpleNamespace(identifiers=["kb:e"], vkCode=0x45)
		g_e_ar = types.SimpleNamespace(identifiers=["kb:ث"], vkCode=0x45)
		g_g = types.SimpleNamespace(identifiers=["kb:g"], vkCode=0x47)
		g_g_ar = types.SimpleNamespace(identifiers=["kb:ل"], vkCode=0x47)

		self.assertEqual(resolve_layer_action(g_a), "air_quality")
		self.assertEqual(resolve_layer_action(g_a_ar), "air_quality")
		self.assertEqual(resolve_layer_action(g_o), "marine_weather")
		self.assertEqual(resolve_layer_action(g_o_ar), "marine_weather")
		self.assertEqual(resolve_layer_action(g_e), "severe_alerts")
		self.assertEqual(resolve_layer_action(g_e_ar), "severe_alerts")
		self.assertEqual(resolve_layer_action(g_g), "sonification")
		self.assertEqual(resolve_layer_action(g_g_ar), "sonification")

		plugin = GlobalPlugin()
		try:
			invoked: list[str] = []
			plugin.script_showAirQuality = lambda g: invoked.append("A")  # type: ignore
			plugin.script_showMarineWeather = lambda g: invoked.append("O")  # type: ignore
			plugin.script_checkSevereAlerts = lambda g: invoked.append("E")  # type: ignore
			plugin.script_openSonificationDialog = lambda g: invoked.append("G")  # type: ignore

			for gesture_obj, expected in (
				(g_a, "A"),
				(g_o_ar, "O"),
				(g_e, "E"),
				(g_g_ar, "G"),
			):
				plugin.script_activateCommandLayer(None)
				self.assertTrue(plugin.is_layer_active)
				handler = plugin.getScript(gesture_obj)
				self.assertIsNotNone(handler)
				handler(gesture_obj)  # type: ignore
				self.assertFalse(plugin.is_layer_active)
				self.assertEqual(invoked[-1], expected)
		finally:
			plugin.terminate()

	def test_prepare_real_sounds_preserves_missing_files_and_48khz_stereo_fidelity(self) -> None:
		if ROOT_DIR not in sys.path:
			sys.path.insert(0, ROOT_DIR)
		import math
		import shutil
		from array import array
		import prepare_real_sounds

		with tempfile.TemporaryDirectory() as tmpdir:
			raw_sub = os.path.join(tmpdir, "raw_sounds")
			out_sub = os.path.join(tmpdir, "sounds")
			os.makedirs(raw_sub, exist_ok=True)
			os.makedirs(out_sub, exist_ok=True)

			# Seed a real fog.wav fallback in sounds/ (not present in raw_sounds/)
			existing_fog = os.path.join(
				ROOT_DIR, "addon", "globalPlugins", "globalWeatherModels", "sounds", "fog.wav"
			)
			if os.path.isfile(existing_fog):
				shutil.copy2(existing_fog, os.path.join(out_sub, "fog.wav"))
			else:
				fog_wav_src = WeatherSoundManager(
					temp_cache_dir=os.path.join(tmpdir, "cache")
				).get_wav_sound_path("fog")
				self.assertIsNotNone(fog_wav_src)
				shutil.copy2(fog_wav_src, os.path.join(out_sub, "fog.wav"))

			# Create a 12-second 48000 Hz Stereo WAV in raw_sounds/ for rain
			raw_rain = os.path.join(raw_sub, "custom-light-rain-48k.wav")
			sr = 48000
			n_frames = sr * 12
			pcm = array("h", [0]) * (n_frames * 2)
			for i in range(n_frames):
				pcm[i * 2] = int(6000 * math.sin(2.0 * math.pi * 320.0 * i / sr))
				pcm[i * 2 + 1] = int(5200 * math.sin(2.0 * math.pi * 480.0 * i / sr))
			with wave.open(raw_rain, "wb") as wf:
				wf.setnchannels(2)
				wf.setsampwidth(2)
				wf.setframerate(sr)
				wf.writeframes(pcm.tobytes())

			results = prepare_real_sounds.prepare_all_real_sounds(
				raw_dir=raw_sub,
				sounds_dir=out_sub,
				verbose=False,
			)
			by_name = {r.canonical_name: r for r in results}
			self.assertEqual(by_name["rain.wav"].status, "updated")
			self.assertEqual(by_name["rain.wav"].channels, 2)
			self.assertEqual(by_name["rain.wav"].sample_rate, 48000)
			self.assertEqual(by_name["rain.wav"].bit_depth, 16)
			self.assertTrue(8.0 <= by_name["rain.wav"].duration_sec <= 10.0)
			self.assertEqual(by_name["rain.wav"].clipped_samples, 0)

			# Verify fog.wav was preserved untouched
			self.assertEqual(by_name["fog.wav"].status, "preserved")
			self.assertTrue(os.path.isfile(os.path.join(out_sub, "fog.wav")))


if __name__ == "__main__":
	unittest.main()
