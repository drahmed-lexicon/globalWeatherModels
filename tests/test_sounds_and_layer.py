# -*- coding: utf-8 -*-
"""Unit tests for v1.2.0 44.1kHz soundscapes, duration trimming, immediate stop, and NVDA+W command layer (including B, F, X)."""

from __future__ import annotations

from array import array
import importlib
import math
import os
import sys
import tempfile
import time
import types
import unittest
import wave

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if PLUGIN_PARENT not in sys.path:
	sys.path.insert(0, PLUGIN_PARENT)
if ROOT_DIR not in sys.path:
	sys.path.insert(0, ROOT_DIR)

import generate_sounds  # noqa: E402
import prepare_real_sounds  # noqa: E402
from globalWeatherModels.air_marine_analyzer import select_air_quality_sound  # noqa: E402
from globalWeatherModels.alert_monitor import SevereWeatherAlert, select_alert_sound_category  # noqa: E402
from globalWeatherModels.historical_records import select_historical_sound  # noqa: E402
from globalWeatherModels.sound_manager import (  # noqa: E402
	SOUND_CATEGORIES,
	SOUNDS_DIR,
	WeatherSoundManager,
	select_weather_sound_category,
	select_weather_sound_filename,
)
from globalWeatherModels.weather_data import (  # noqa: E402
	AirQualityHourPoint,
	AirQualityReport,
	CurrentWeather,
	DailyForecastPoint,
	ForecastReport,
	HourlyForecastPoint,
	SpatialPressureGrid,
	SynopticDataset,
)


class _FakeGesture:
	def __init__(self, identifiers=(), vk_code=None, is_modifier=False) -> None:
		self.identifiers = tuple(identifiers)
		self.vkCode = vk_code
		self.isModifier = is_modifier


class TestWeatherSoundEffectsV12(unittest.TestCase):
	def test_wmo_day_night_and_wind_mapping_accuracy(self) -> None:
		self.assertEqual(select_weather_sound_filename(0, is_day=True, wind_speed_kmh=12.0), "sunny.wav")
		self.assertEqual(select_weather_sound_filename(0, is_day=False, wind_speed_kmh=10.0), "clear_night.wav")
		self.assertEqual(select_weather_sound_filename(2, is_day=True, wind_speed_kmh=15.0), "cloudy.wav")
		self.assertEqual(select_weather_sound_filename(45, is_day=True, wind_speed_kmh=8.0), "fog.wav")
		self.assertEqual(select_weather_sound_filename(61, is_day=True, wind_speed_kmh=20.0), "rain.wav")
		self.assertEqual(select_weather_sound_filename(65, is_day=True, wind_speed_kmh=20.0), "heavy_rain.wav")
		self.assertEqual(select_weather_sound_filename(73, is_day=False, wind_speed_kmh=14.0), "snow.wav")
		self.assertEqual(select_weather_sound_filename(95, is_day=False, wind_speed_kmh=25.0), "thunderstorm.wav")

		# Wind override above threshold except heavy_rain / thunderstorm
		self.assertEqual(
			select_weather_sound_category(1, is_day=True, wind_speed_kmh=38.0, wind_threshold_kmh=35.0),
			"windy",
		)
		self.assertEqual(
			select_weather_sound_category(65, is_day=True, wind_speed_kmh=60.0, wind_threshold_kmh=35.0),
			"heavy_rain",
		)
		self.assertEqual(
			select_weather_sound_category(99, is_day=False, wind_speed_kmh=75.0, wind_threshold_kmh=35.0),
			"thunderstorm",
		)

	def test_generated_44khz_wav_files_duration_rms_no_clipping_and_fades(self) -> None:
		real_stereo_files = {
			"sunny.wav",
			"clear_night.wav",
			"cloudy.wav",
			"fog.wav",
			"rain.wav",
			"heavy_rain.wav",
			"thunderstorm.wav",
			"snow.wav",
			"windy.wav",
			"marine.wav",
			"dust.wav",
			"astronomy.wav",
			"eclipse.wav",
			"historical.wav",
			"earthquake.wav",
		}
		from globalWeatherModels.music_bed_manager import _decode_mp3_via_windows_acm

		for fname in prepare_real_sounds.CANONICAL_SOUND_FILES:
			stem = os.path.splitext(fname)[0]
			mp3_path = os.path.join(SOUNDS_DIR, f"{stem}.mp3")
			wav_path = os.path.join(SOUNDS_DIR, fname)
			path = mp3_path if os.path.isfile(mp3_path) else wav_path
			self.assertTrue(os.path.isfile(path), f"Missing sound file (.mp3 or .wav): {path}")

			if path.lower().endswith(".mp3"):
				pcm, sr, n_ch = _decode_mp3_via_windows_acm(path)
				sampwidth = 2
				dur = (len(pcm) // max(1, n_ch)) / float(max(1, sr))
			else:
				with wave.open(path, "rb") as wf:
					n_ch = wf.getnchannels()
					sampwidth = wf.getsampwidth()
					sr = wf.getframerate()
					dur = wf.getnframes() / float(max(1, sr))
					pcm = array("h")
					pcm.frombytes(wf.readframes(wf.getnframes()))

			if fname in real_stereo_files:
				self.assertEqual(n_ch, 2, f"Expected Stereo (2ch) for real recording {fname}")
			else:
				self.assertIn(n_ch, (1, 2))
			self.assertEqual(sampwidth, 2)
			self.assertIn(sr, (44100, 48000))
			if fname in ("historical.wav", "earthquake.wav", "metar.wav", "iss.wav"):
				self.assertTrue(2.0 <= dur <= 8.0, f"{fname} duration {dur:.2f}s out of 2.0..8.0s range")
			elif fname == "prayer.wav":
				self.assertTrue(2.0 <= dur <= 15.2, f"{fname} duration {dur:.2f}s out of 2.0..15.2s range")
			elif fname in real_stereo_files:
				self.assertTrue(8.0 <= dur <= 10.0, f"{fname} duration {dur:.2f}s out of 8.0..10.0s range")
			else:
				self.assertTrue(5.0 <= dur <= 10.0, f"{fname} duration {dur:.2f}s out of 5.0..10.0s range")

			peak = max(abs(x) for x in pcm)
			# Verify non-silent, zero clipping, and balanced RMS
			self.assertGreater(peak, 2500, f"{fname} is too quiet")
			self.assertLess(peak, 32700, f"{fname} is clipping near 0 dBFS")

			sum_sq = sum((x / 32767.0) ** 2 for x in pcm)
			rms_dbfs = 20.0 * math.log10(math.sqrt(sum_sq / len(pcm)))
			self.assertTrue(-24.0 <= rms_dbfs <= -9.5, f"{fname} RMS {rms_dbfs:.1f} dBFS out of target range")

			# Smooth fade-in and fade-out start/end near silence on all channels
			boundary_tol = 500 if path.lower().endswith(".mp3") else 0
			for ch in range(n_ch):
				self.assertLessEqual(abs(pcm[ch]), boundary_tol)
				self.assertLessEqual(abs(pcm[-1 - ch]), boundary_tol)

	def test_new_v191_sound_routing_and_missing_file_fallback(self) -> None:
		for expected_cat in ("cloudy", "fog", "dust", "astronomy", "eclipse", "historical"):
			self.assertIn(expected_cat, SOUND_CATEGORIES)

		# 1. Air Quality & Dust routing (dust >= 50 or pm10 >= 100 -> 'dust')
		aq_dust55 = AirQualityReport(
			location_name="Riyadh",
			latitude=24.7,
			longitude=46.7,
			timezone="Asia/Riyadh",
			fetched_at="2026-12-15T06:00:00Z",
			current=AirQualityHourPoint(time="2026-12-15T06:00", dust_ugm3=55.0, pm10_ugm3=40.0, us_aqi=60),
		)
		self.assertEqual(select_air_quality_sound(aq_dust55), "dust")

		aq_pm110 = AirQualityReport(
			location_name="Cairo",
			latitude=30.0,
			longitude=31.2,
			timezone="Africa/Cairo",
			fetched_at="2026-12-15T06:00:00Z",
			current=AirQualityHourPoint(time="2026-12-15T06:00", dust_ugm3=12.0, pm10_ugm3=110.0, us_aqi=85),
		)
		self.assertEqual(select_air_quality_sound(aq_pm110), "dust")

		aq_clean = AirQualityReport(
			location_name="Zurich",
			latitude=47.3,
			longitude=8.5,
			timezone="Europe/Zurich",
			fetched_at="2026-12-15T06:00:00Z",
			current=AirQualityHourPoint(time="2026-12-15T06:00", dust_ugm3=4.0, pm10_ugm3=18.0, us_aqi=25),
		)
		self.assertEqual(select_air_quality_sound(aq_clean), "sunny")

		# 2. Alert monitor sound routing (dust_storm -> dust, eclipse_* -> eclipse, other -> alert)
		self.assertEqual(
			select_alert_sound_category(
				[SevereWeatherAlert("1", "Riyadh", "dust_storm", 210.0, "12:00", "عاصفة", "Dust", "", "")]
			),
			"dust",
		)
		self.assertEqual(
			select_alert_sound_category(
				[SevereWeatherAlert("1", "Cairo", "eclipse_2027-08-02-solar-total", 50.0, "13:06", "كسوف", "Eclipse", "", "")]
			),
			"eclipse",
		)
		self.assertEqual(
			select_alert_sound_category(
				[SevereWeatherAlert("1", "London", "extreme_wind", 70.0, "18:00", "رياح", "Wind", "", "")]
			),
			"alert",
		)

		# 3. Historical sound detection & safe fallback if historical.wav is deleted
		self.assertEqual(select_historical_sound(SOUNDS_DIR), "historical")
		with tempfile.TemporaryDirectory() as empty_sounds_dir:
			self.assertIsNone(select_historical_sound(empty_sounds_dir))

			# Play 'astronomy' / 'historical' when absent -> gracefully falls back without error
			import shutil
			cloudy_src = os.path.join(SOUNDS_DIR, "cloudy.wav")
			if not os.path.isfile(cloudy_src):
				cloudy_src = os.path.join(SOUNDS_DIR, "cloudy.mp3")
			shutil.copy2(cloudy_src, os.path.join(empty_sounds_dir, os.path.basename(cloudy_src)))
			played: list[str] = []
			mgr = WeatherSoundManager(
				sounds_dir=empty_sounds_dir,
				temp_cache_dir=os.path.join(empty_sounds_dir, "_cache"),
				play_wave_fn=lambda p, asynchronous=True: played.append(os.path.basename(p)),
			)
			self.assertTrue(mgr.play_category("astronomy", duration_preset="long", fallback_category="cloudy"))
			self.assertTrue(played[-1].endswith(".wav"))
			self.assertFalse(mgr.play_category("historical"))  # Missing without fallback -> False, no exception

	def test_stereo_44k_and_48k_volume_scaling_without_clipping_or_distortion(self) -> None:
		from globalWeatherModels.sound_manager import render_wav_variant

		with tempfile.TemporaryDirectory() as tmpdir:
			# 1. Test High volume (1.45x) on real Stereo marine audio -> zero clipping & stereo preserved
			marine_src = WeatherSoundManager(
				sounds_dir=SOUNDS_DIR,
				temp_cache_dir=os.path.join(tmpdir, "dec_cache"),
			).get_wav_sound_path("marine")
			self.assertIsNotNone(marine_src)
			high_out = os.path.join(tmpdir, "marine_high.wav")
			out_dur = render_wav_variant(marine_src, high_out, gain=1.45, max_duration_seconds=6.0)
			self.assertAlmostEqual(out_dur, 6.0, places=1)
			with wave.open(high_out, "rb") as wf:
				self.assertEqual(wf.getnchannels(), 2)
				self.assertEqual(wf.getsampwidth(), 2)
				self.assertEqual(wf.getframerate(), 44100)
				pcm = array("h")
				pcm.frombytes(wf.readframes(wf.getnframes()))
				self.assertLessEqual(max(abs(x) for x in pcm), 31805)
				self.assertEqual(pcm[-1], 0)
				self.assertEqual(pcm[-2], 0)

			# 2. Test 48000 Hz Stereo WAV preservation through WeatherSoundManager
			src_48k = os.path.join(tmpdir, "custom_48k_sounds", "sunny.wav")
			os.makedirs(os.path.dirname(src_48k), exist_ok=True)
			n_frames = 48000 * 4
			stereo_48k = array("h", [0]) * (n_frames * 2)
			for i in range(n_frames):
				stereo_48k[i * 2] = int(12000 * math.sin(2.0 * math.pi * 440.0 * i / 48000.0))
				stereo_48k[i * 2 + 1] = int(10000 * math.sin(2.0 * math.pi * 554.37 * i / 48000.0))
			with wave.open(src_48k, "wb") as wf48:
				wf48.setnchannels(2)
				wf48.setsampwidth(2)
				wf48.setframerate(48000)
				wf48.writeframes(stereo_48k.tobytes())

			played: list[str] = []
			mgr48 = WeatherSoundManager(
				sounds_dir=os.path.dirname(src_48k),
				temp_cache_dir=os.path.join(tmpdir, "cache48"),
				play_wave_fn=lambda p, asynchronous=True: played.append(p),
			)
			self.assertTrue(mgr48.play_category("sunny", volume="low", duration_preset="short"))
			with wave.open(played[-1], "rb") as wf_out48:
				self.assertEqual(wf_out48.getnchannels(), 2)
				self.assertEqual(wf_out48.getframerate(), 48000)
				self.assertEqual(wf_out48.getsampwidth(), 2)

	def test_sound_manager_duration_presets_volume_and_immediate_stop(self) -> None:
		played_calls: list[tuple[str, bool]] = []
		stopped_count = [0]
		fake_now = [100.0]

		def fake_play_wave(filepath: str, asynchronous: bool = False) -> None:
			played_calls.append((filepath, asynchronous))

		def fake_stop_wave() -> None:
			stopped_count[0] += 1

		with tempfile.TemporaryDirectory() as tmp_cache:
			mgr = WeatherSoundManager(
				sounds_dir=SOUNDS_DIR,
				temp_cache_dir=tmp_cache,
				play_wave_fn=fake_play_wave,
				stop_wave_fn=fake_stop_wave,
				clock=lambda: fake_now[0],
			)

			# Play short (3.0s) preset -> verifies trimmed output duration ~ 3.0s with smooth tail fade
			self.assertTrue(mgr.play_category("rain", volume="medium", duration_preset="short"))
			self.assertTrue(mgr.is_playing)
			short_path = played_calls[-1][0]
			with wave.open(short_path, "rb") as wf_s:
				short_dur = wf_s.getnframes() / float(wf_s.getframerate())
				self.assertAlmostEqual(short_dur, 3.0, places=1)
				pcm_s = array("h")
				pcm_s.frombytes(wf_s.readframes(wf_s.getnframes()))
				self.assertLessEqual(abs(pcm_s[-1]), 5)

			# Starting a new sound while one is active automatically stops the previous sound first
			self.assertTrue(mgr.play_category("thunderstorm", volume="low", duration_preset="medium"))
			self.assertEqual(stopped_count[0], 1)
			med_path = played_calls[-1][0]
			with wave.open(med_path, "rb") as wf_m:
				med_dur = wf_m.getnframes() / float(wf_m.getframerate())
				self.assertAlmostEqual(med_dur, 6.0, places=1)

			# Explicit stop() halts active playback immediately
			self.assertTrue(mgr.stop())
			self.assertFalse(mgr.is_playing)
			self.assertEqual(stopped_count[0], 2)
			# Second stop() when nothing is playing returns False
			self.assertFalse(mgr.stop())

	def test_mp3_panned_playback_and_custom_wav_override_priority(self) -> None:
		import shutil
		played_paths: list[str] = []
		with tempfile.TemporaryDirectory() as tmpdir:
			# 1. Bundled MP3 panning (East = 90 deg -> Right speaker > Left speaker)
			mgr = WeatherSoundManager(
				sounds_dir=SOUNDS_DIR,
				temp_cache_dir=os.path.join(tmpdir, "cache"),
				play_wave_fn=lambda p, asynchronous=True: played_paths.append(p),
			)
			self.assertTrue(
				mgr.play_panned_category("thunderstorm", azimuth_deg=90.0, volume="medium", duration_preset="short")
			)
			panned_wav = played_paths[-1]
			self.assertTrue(panned_wav.lower().endswith(".wav"))
			with wave.open(panned_wav, "rb") as wf:
				self.assertEqual(wf.getnchannels(), 2)
				self.assertEqual(wf.getframerate(), 44100)
				pcm = array("h")
				pcm.frombytes(wf.readframes(wf.getnframes()))
				left_sq = sum(float(pcm[i]) ** 2 for i in range(0, len(pcm), 2))
				right_sq = sum(float(pcm[i + 1]) ** 2 for i in range(0, len(pcm), 2))
				self.assertGreater(right_sq, left_sq * 2.0)

			# 2. Custom user sunny.wav takes precedence over bundled sunny.mp3
			custom_dir = os.path.join(tmpdir, "custom")
			os.makedirs(custom_dir, exist_ok=True)
			sunny_mp3 = os.path.join(SOUNDS_DIR, "sunny.mp3")
			if os.path.isfile(sunny_mp3):
				shutil.copy2(sunny_mp3, os.path.join(custom_dir, "sunny.mp3"))
			custom_wav = os.path.join(custom_dir, "sunny.wav")
			with wave.open(custom_wav, "wb") as wf:
				wf.setnchannels(2)
				wf.setsampwidth(2)
				wf.setframerate(44100)
				wf.writeframes(b"\x00\x00" * 4410)
			override_mgr = WeatherSoundManager(sounds_dir=custom_dir, temp_cache_dir=os.path.join(tmpdir, "ocache"))
			self.assertEqual(override_mgr.get_sound_path("sunny"), custom_wav)


class TestCommandLayerV12(unittest.TestCase):
	def setUp(self) -> None:
		self.beeps: list[tuple[int, int]] = []
		self.messages: list[str] = []
		self.browseable: list[tuple[str, str, bool]] = []
		self.played_waves: list[str] = []
		self._tmpdir = tempfile.TemporaryDirectory()

		self._stubs = {}
		addon_handler = types.ModuleType("addonHandler")
		addon_handler.initTranslation = lambda: None
		self._stubs["addonHandler"] = addon_handler

		api_mod = types.ModuleType("api")
		api_mod.copyToClip = lambda text: True
		self._stubs["api"] = api_mod

		nvwave_mod = types.ModuleType("nvwave")
		nvwave_mod.playWaveFile = lambda path, asynchronous=True: self.played_waves.append(path)
		self._stubs["nvwave"] = nvwave_mod

		gph = types.ModuleType("globalPluginHandler")

		class BaseGlobalPlugin:
			def getScript(self, gesture):
				return None

			def terminate(self):
				pass

		gph.GlobalPlugin = BaseGlobalPlugin
		self._stubs["globalPluginHandler"] = gph

		gv = types.ModuleType("globalVars")
		gv.appArgs = types.SimpleNamespace(secure=False, configPath=self._tmpdir.name)
		self._stubs["globalVars"] = gv

		wx_mod = types.ModuleType("wx")
		wx_mod.ID_ANY = -1
		wx_mod.EVT_MENU = object()
		wx_mod.CallAfter = lambda fn, *a, **kw: fn(*a, **kw)
		wx_mod.Dialog = object
		wx_mod.Choice = object
		wx_mod.CheckListBox = object
		wx_mod.SpinCtrl = object
		self._stubs["wx"] = wx_mod

		gui_mod = types.ModuleType("gui")
		settings_dialogs = types.ModuleType("gui.settingsDialogs")

		class FakeSettingsPanel:
			pass

		class FakeNVDASettingsDialog:
			categoryClasses = []

		settings_dialogs.SettingsPanel = FakeSettingsPanel
		settings_dialogs.NVDASettingsDialog = FakeNVDASettingsDialog
		gui_mod.settingsDialogs = settings_dialogs
		gui_mod.guiHelper = types.ModuleType("gui.guiHelper")
		gui_mod.mainFrame = types.SimpleNamespace(
			sysTrayIcon=types.SimpleNamespace(
				toolsMenu=types.SimpleNamespace(Append=lambda *a, **k: object(), Remove=lambda *a: None),
				Bind=lambda *a, **k: None,
			)
		)
		self._stubs["gui"] = gui_mod
		self._stubs["gui.settingsDialogs"] = settings_dialogs
		self._stubs["gui.guiHelper"] = gui_mod.guiHelper

		sh = types.ModuleType("scriptHandler")

		def script_decorator(description="", gesture=None, **kwargs):
			def _wrap(fn):
				fn._gesture = gesture
				fn._description = description
				return fn
			return _wrap

		sh.script = script_decorator
		self._stubs["scriptHandler"] = sh

		tones_mod = types.ModuleType("tones")
		tones_mod.beep = lambda f, d: self.beeps.append((f, d))
		self._stubs["tones"] = tones_mod

		ui_mod = types.ModuleType("ui")
		ui_mod.message = lambda msg: self.messages.append(msg)
		ui_mod.browseableMessage = lambda msg, title="", isHtml=False: self.browseable.append(
			(msg, title, isHtml)
		)
		self._stubs["ui"] = ui_mod

		self._saved_modules = {k: sys.modules.get(k) for k in self._stubs}
		sys.modules.update(self._stubs)
		for mod_name in (
			"globalWeatherModels",
			"globalWeatherModels.dialogs",
			"globalWeatherModels.sound_manager",
		):
			sys.modules.pop(mod_name, None)

		self.gwm = importlib.import_module("globalWeatherModels")
		self.plugin = self.gwm.GlobalPlugin()
		# Patch _run_async to execute synchronously in unit tests
		self.plugin._run_async = lambda task_fn, announce_fetching=None: task_fn()

	def tearDown(self) -> None:
		self.plugin.terminate()
		for k, orig in self._saved_modules.items():
			if orig is None:
				sys.modules.pop(k, None)
			else:
				sys.modules[k] = orig
		self._tmpdir.cleanup()

	def test_layer_commands_B_bulletin_F_outlook_X_stop_sound_and_H_help(self) -> None:
		loc = self.plugin.store.add_location("Riyadh", 24.7136, 46.6753, country="Saudi Arabia")
		base_rep = ForecastReport(
			location_name=loc.display_name(),
			latitude=loc.latitude,
			longitude=loc.longitude,
			model_id=self.plugin.store.active_model,
			current=CurrentWeather(
				time="2026-12-11T14:00",
				temperature_c=23.0,
				apparent_temperature_c=22.0,
				humidity_pct=35.0,
				dew_point_c=7.0,
				pressure_msl_hpa=1018.0,
				wind_speed_kmh=16.0,
				wind_gusts_kmh=24.0,
				wind_direction_deg=45.0,
				weather_code=0,
				is_day=True,
			),
			hourly=[
				HourlyForecastPoint(
					time=f"2026-12-11T{h:02d}:00",
					temperature_c=22.0,
					pressure_msl_hpa=1018.0,
					geopotential_height_500hpa=5840.0,
					temperature_850hpa=14.0,
					cape_jkg=50.0,
					is_day=(6 <= h < 18),
				)
				for h in range(24)
			],
			daily=[
				DailyForecastPoint(
					date=f"2026-12-{11 + d:02d}",
					weather_code=0,
					temp_max_c=24.0 + d,
					temp_min_c=12.0,
					precip_sum_mm=0.0,
					wind_max_kmh=18.0,
				)
				for d in range(7)
			],
		)
		syn_ds = SynopticDataset(
			report=base_rep,
			current_hour_index=14,
			spatial_pressure=SpatialPressureGrid(1018.0, 1021.0, 1015.0, 1019.0, 1017.0),
			has_upper_air=True,
		)
		self.plugin.client.synoptic_cache.set(loc.latitude, loc.longitude, self.plugin.store.active_model, syn_ds)
		for mid in ("ecmwf_ifs025", "gfs_global", "icon_global", "gem_global", "ukmo_seamless"):
			rep_copy = ForecastReport(
				location_name=loc.display_name(),
				latitude=loc.latitude,
				longitude=loc.longitude,
				model_id=mid,
				current=base_rep.current,
				daily=base_rep.daily,
			)
			self.plugin.client.cache.set(loc.latitude, loc.longitude, mid, rep_copy)

		# 1. NVDA+W -> B opens Broadcast Weather Bulletin & plays sunny sound
		self.plugin.script_activateCommandLayer(_FakeGesture(["kb:NVDA+w"]))
		cmd_b = self.plugin.getScript(_FakeGesture(["kb:b"], vk_code=0x42))
		self.assertIsNotNone(cmd_b)
		cmd_b(_FakeGesture(["kb:b"], vk_code=0x42))
		self.assertFalse(self.plugin.is_layer_active)
		self.assertEqual(len(self.browseable), 1)
		self.assertTrue(self.browseable[-1][2])
		self.assertTrue(self.plugin.sound_manager.is_playing)

		# 2. NVDA+W -> X stops the playing weather sound immediately
		self.messages.clear()
		self.plugin.script_activateCommandLayer(_FakeGesture(["kb:NVDA+w"]))
		cmd_x = self.plugin.getScript(_FakeGesture(["kb:x"], vk_code=0x58))
		self.assertIsNotNone(cmd_x)
		cmd_x(_FakeGesture(["kb:x"], vk_code=0x58))
		self.assertFalse(self.plugin.is_layer_active)
		self.assertFalse(self.plugin.sound_manager.is_playing)
		self.assertEqual(len(self.messages), 1)

		# 3. NVDA+W -> F (even via Arabic keyboard layout 'kb:ب') opens 7-Day Multi-Model Outlook
		self.plugin.script_activateCommandLayer(_FakeGesture(["kb:NVDA+w"]))
		cmd_f = self.plugin.getScript(_FakeGesture(["kb:ب"], vk_code=0x46))
		self.assertIsNotNone(cmd_f)
		cmd_f(_FakeGesture(["kb:ب"], vk_code=0x46))
		self.assertFalse(self.plugin.is_layer_active)
		self.assertEqual(len(self.browseable), 2)

		# 4. NVDA+W -> H lists B, F, and X in quick help
		self.messages.clear()
		self.plugin.script_activateCommandLayer(_FakeGesture(["kb:NVDA+w"]))
		cmd_h = self.plugin.getScript(_FakeGesture(["kb:h"]))
		cmd_h(_FakeGesture(["kb:h"]))
		self.assertIn("B", self.messages[-1])
		self.assertIn("F", self.messages[-1])
		self.assertIn("X", self.messages[-1])

	def test_layer_escape_and_auto_timeout(self) -> None:
		self.beeps.clear()
		self.plugin.layerTimeoutSeconds = 0.08
		self.plugin.script_activateCommandLayer(_FakeGesture(["kb:NVDA+w"]))
		self.assertTrue(self.plugin.is_layer_active)
		time.sleep(0.18)
		self.assertFalse(self.plugin.is_layer_active)
		self.assertEqual(self.beeps[-1], self.gwm.LAYER_CLOSE_BEEP)


if __name__ == "__main__":
	unittest.main()
