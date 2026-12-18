# -*- coding: utf-8 -*-
"""Unit tests for v1.4.0 Online Human Neural Weather Narrator:
  - tts_normalizer.py (units, sub-zero negative temperatures, NWP acronyms, HTML stripping, sentence chunking)
  - lib/edge_tts_lite (Sec-MS-GEC v2 token generation, clock-skew recovery, voice formatting)
  - voice_narrator.py (pipelined chunk playback, gwm_voice_cache caching & cleanup, speech.cancelSpeech,
    15% radio ambience bed, Pause/Resume/Stop, MP3 export, and graceful offline NVDA speech fallback)
  - Command layer shortcuts V, Shift+V, P, K (English & Arabic keyboard layouts).
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import threading
import time
import types
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if PLUGIN_PARENT not in sys.path:
	sys.path.insert(0, PLUGIN_PARENT)

from globalWeatherModels import GlobalPlugin, resolve_layer_action  # noqa: E402
from globalWeatherModels.config_store import ConfigStore  # noqa: E402
from globalWeatherModels.sound_manager import SOUNDS_DIR, WeatherSoundManager  # noqa: E402
from globalWeatherModels.tts_normalizer import (  # noqa: E402
	normalize_for_broadcast_tts,
	split_into_broadcast_chunks,
)
from globalWeatherModels.voice_narrator import (  # noqa: E402
	DRM,
	EdgeTTSError,
	NeuralVoiceNarrator,
	VoiceAudioCache,
	generate_sec_ms_gec_v2,
)


class _FakeMp3Backend:
	"""Deterministic test backend recording MP3 playback, pause/resume, stop, and 15% ambient bed."""

	def __init__(self, chunk_delay_sec: float = 0.04) -> None:
		self.chunk_delay_sec = chunk_delay_sec
		self.played_paths: list[str] = []
		self.bed_paths: list[str] = []
		self.paused = False
		self.stopped_count = 0
		self.bed_stopped_count = 0
		self.first_chunk_event = threading.Event()

	def play_chunk_blocking(
		self,
		mp3_path: str,
		volume_pct: int,
		session_cancel: threading.Event,
	) -> bool:
		self.played_paths.append(mp3_path)
		self.first_chunk_event.set()
		deadline = time.monotonic() + self.chunk_delay_sec
		while time.monotonic() < deadline:
			if session_cancel.is_set():
				return False
			while self.paused and not session_cancel.is_set():
				time.sleep(0.01)
			time.sleep(0.01)
		return not session_cancel.is_set()

	def start_bed(self, wav_path: str) -> None:
		self.bed_paths.append(wav_path)

	def stop_bed(self) -> None:
		self.bed_stopped_count += 1

	def pause(self) -> bool:
		self.paused = True
		return True

	def resume(self) -> bool:
		self.paused = False
		return True

	def stop(self) -> None:
		self.paused = False
		self.stopped_count += 1

	def shutdown(self) -> None:
		self.stop()


class _FakeTTSClient:
	def __init__(self, fail: bool = False, delay_per_call: float = 0.01) -> None:
		self.fail = fail
		self.delay_per_call = delay_per_call
		self.calls: list[tuple[str, str, int]] = []

	def synthesize_mp3(
		self,
		text: str,
		voice: str = "ar-SA-HamedNeural",
		rate_pct: int = 0,
		cancel_check=None,
	) -> bytes:
		self.calls.append((text, voice, rate_pct))
		if self.delay_per_call > 0:
			time.sleep(self.delay_per_call)
		if self.fail:
			raise EdgeTTSError("Simulated offline network failure")
		# Valid-sized fake CBR MP3 frame payload (> 64 bytes)
		header = b"\xff\xf3\x64\xc4"
		body = text.encode("utf-8")[:40].ljust(80, b"\x55")
		return header + body


class TestBroadcastTtsNormalizer(unittest.TestCase):
	def test_arabic_units_models_acronyms_html_and_negative_temperatures(self) -> None:
		raw_ar = (
			"<h1>نشرة الطقس (Asia/Riyadh)</h1>"
			"<p>استنادًا إلى النموذج الأوروبي (ECMWF IFS) ومقارنة مع GFS، "
			"تسجل الحرارة الآن -3°C (وفي المرتفعات -1.0 °م و-2°C و-12°C نهارًا 25.0°C و77°F)، "
			"والضغط 1014.0 hPa، والرياح 38 km/h، والأمطار 12.5 mm، "
			"والرطوبة 82%، والغبار 165 µg/m³، مع ارتفاع CAPE إلى 1200 J/kg.</p>"
		)
		norm = normalize_for_broadcast_tts(raw_ar, language="ar")

		self.assertNotIn("<h1>", norm)
		self.assertNotIn("Asia/Riyadh", norm)
		self.assertNotIn("ECMWF", norm)
		self.assertNotIn("GFS", norm)
		self.assertNotIn("CAPE", norm)

		# Units
		self.assertIn("25 درجة مئوية", norm)
		self.assertIn("77 فهرنهايت", norm)
		self.assertIn("1014 هكتوباسكال", norm)
		self.assertIn("38 كيلومتر في الساعة", norm)
		self.assertIn("12.5 مليمتر", norm)
		self.assertIn("82 في المئة", norm)
		self.assertIn("165 ميكروغرام لكل متر مكعب", norm)
		self.assertIn("1200 جول لكل كيلوغرام", norm)

		# Negative sub-zero temperatures
		self.assertIn("ثلاث درجات تحت الصفر", norm)
		self.assertIn("درجة واحدة تحت الصفر", norm)
		self.assertIn("درجتان تحت الصفر", norm)
		self.assertIn("12 درجة مئوية تحت الصفر", norm)

		# Acronyms without redundant parenthetical duplication
		self.assertIn("النموذج الأوروبي", norm)
		self.assertNotIn("النموذج الأوروبي (النموذج الأوروبي)", norm)
		self.assertIn("النموذج الأمريكي", norm)
		self.assertIn("طاقة الحمل الحراري", norm)

	def test_english_units_and_negative_temperatures(self) -> None:
		raw_en = "=== Bulletin ===\nTemp is -3°C (feels -5°F, high 22.0°C), pressure 1012 hPa, wind 25 km/h, rain 4 mm, dust 90 µg/m³, humidity 65%."
		norm_en = normalize_for_broadcast_tts(raw_en, language="en")
		self.assertNotIn("===", norm_en)
		self.assertIn("3 degrees Celsius below zero", norm_en)
		self.assertIn("5 degrees Fahrenheit below zero", norm_en)
		self.assertIn("22 degrees Celsius", norm_en)
		self.assertIn("1012 hectopascals", norm_en)
		self.assertIn("25 kilometers per hour", norm_en)
		self.assertIn("4 millimeters", norm_en)
		self.assertIn("90 micrograms per cubic meter", norm_en)
		self.assertIn("65 percent", norm_en)

	def test_sentence_chunking_for_long_bulletins(self) -> None:
		long_ar = " ".join(
			[
				f"الجملة الأرصادية رقم {i} تشرح مسار المنخفض الجوي السطحي وتطور الرياح والأمطار خلال الساعات القادمة بدقة."
				for i in range(1, 22)
			]
		)
		chunks = split_into_broadcast_chunks(long_ar, max_chars=480)
		self.assertGreaterEqual(len(chunks), 4)
		for idx, ch in enumerate(chunks):
			self.assertLessEqual(len(ch), 480, f"Chunk {idx} exceeded max_chars=480")
		# Verify first chunk is compact for instant first-word playback
		self.assertLessEqual(len(chunks[0]), 340)
		# Verify zero content loss across chunks
		rejoined = " ".join(chunks)
		self.assertIn("الجملة الأرصادية رقم 1", rejoined)
		self.assertIn("الجملة الأرصادية رقم 21", rejoined)


class TestBundledEdgeTtsDrmAndVoiceNarrator(unittest.TestCase):
	def test_sec_ms_gec_v2_token_format_and_clock_skew_adjustment(self) -> None:
		tok = generate_sec_ms_gec_v2(1735689600.0)
		self.assertIsNotNone(re.fullmatch(r"^[0-9A-F]{16}-[0-9A-F]{64}$", tok))
		# Timestamps within the same 5-minute (300s) window yield the exact same token
		tok_same_win = generate_sec_ms_gec_v2(1735689600.0 + 179.0)
		self.assertEqual(tok, tok_same_win)

		orig_skew = DRM.clock_skew_seconds
		try:
			DRM.clock_skew_seconds = 0.0
			adjusted = DRM.adjust_from_response_headers({"Date": "Fri, 12 Dec 2026 16:00:00 GMT"})
			self.assertTrue(adjusted)
			self.assertNotEqual(DRM.clock_skew_seconds, 0.0)
		finally:
			DRM.clock_skew_seconds = orig_skew

	def test_pipelined_narration_caching_ambience_bed_mp3_export_and_cleanup(self) -> None:
		with tempfile.TemporaryDirectory() as tmpdir:
			cache_dir = os.path.join(tmpdir, "gwm_voice_cache")
			cache = VoiceAudioCache(cache_dir=cache_dir)
			fake_tts = _FakeTTSClient(fail=False, delay_per_call=0.01)
			fake_player = _FakeMp3Backend(chunk_delay_sec=0.03)
			cancelled_speech_calls = [0]

			snd_mgr = WeatherSoundManager(
				sounds_dir=SOUNDS_DIR,
				temp_cache_dir=os.path.join(tmpdir, "snd_cache"),
				play_wave_fn=lambda p, asynchronous=True: None,
			)
			done_ev = threading.Event()
			narrator = NeuralVoiceNarrator(
				sound_manager=snd_mgr,
				tts_client=fake_tts,  # type: ignore
				player_backend=fake_player,
				cache=cache,
				cancel_speech_fn=lambda: cancelled_speech_calls.__setitem__(0, cancelled_speech_calls[0] + 1),
				max_chunk_chars=220,
				intro_seconds=0.0,
			)

			bulletin_script = (
				"نحييكم في النشرة الجوية لمدينة الرياض حيث تسجل الحرارة 24°C والضغط 1016 hPa. "
				"تتأثر المنطقة بمرتفع جوي سطحي مع رياح شمالية معتدلة بسرعة 22 km/h. "
				"تبقى الأجواء مستقرة ومشمسة خلال الساعات الأربع والعشرين القادمة بمشيئة الله."
			)

			started = narrator.narrate_text(
				raw_text=bulletin_script,
				language_pref="ar",
				arabic_voice="ar-SA-HamedNeural",
				rate_pct=5,
				volume_pct=85,
				ambience_mode="bed",
				weather_sound_category="sunny",
				title_slug="bulletin_riyadh",
				on_complete=done_ev.set,
			)
			self.assertTrue(started)
			self.assertTrue(done_ev.wait(timeout=3.0), "Pipelined narration did not complete in time")

			# Speech cancelled before narrator spoke, chunks played, and 15% soft bed started & stopped
			self.assertGreaterEqual(cancelled_speech_calls[0], 1)
			num_chunks = len(fake_player.played_paths)
			self.assertGreaterEqual(num_chunks, 2)
			self.assertEqual(len(fake_tts.calls), num_chunks)
			self.assertEqual(len(fake_player.bed_paths), 1)
			self.assertEqual(fake_player.bed_stopped_count, 1)

			# Second playback of the exact same script+voice+rate hits disk cache (0 new network calls!)
			done_ev2 = threading.Event()
			narrator.narrate_text(
				raw_text=bulletin_script,
				language_pref="ar",
				arabic_voice="ar-SA-HamedNeural",
				rate_pct=5,
				volume_pct=85,
				ambience_mode="none",
				on_complete=done_ev2.set,
			)
			self.assertTrue(done_ev2.wait(timeout=3.0))
			self.assertEqual(len(fake_tts.calls), num_chunks, "Expected 100% cache hit on replay")

			# Export last narration to .mp3 (`NVDA+W` -> `K`)
			exported_mp3 = os.path.join(tmpdir, "saved_bulletin.mp3")
			narrator.export_last_mp3(exported_mp3)
			self.assertTrue(os.path.isfile(exported_mp3))
			self.assertGreater(os.path.getsize(exported_mp3), 120)

			# terminate() purges gwm_voice_cache cleanly
			self.assertTrue(os.path.isdir(cache_dir))
			narrator.terminate()
			self.assertFalse(os.path.exists(cache_dir))

	def test_pause_resume_stop_and_offline_fallback(self) -> None:
		with tempfile.TemporaryDirectory() as tmpdir:
			# 1. Pause / Resume / Stop while active
			slow_player = _FakeMp3Backend(chunk_delay_sec=0.6)
			narrator = NeuralVoiceNarrator(
				tts_client=_FakeTTSClient(fail=False, delay_per_call=0.0),  # type: ignore
				player_backend=slow_player,
				cache=VoiceAudioCache(os.path.join(tmpdir, "cache1")),
				intro_seconds=0.0,
			)
			try:
				narrator.narrate_text("طقس معتدل وحرارة 22°C.", language_pref="ar")
				self.assertTrue(slow_player.first_chunk_event.wait(timeout=1.5))
				self.assertTrue(narrator.is_active)
				self.assertEqual(narrator.toggle_pause(), True)
				self.assertTrue(narrator.is_paused)
				self.assertEqual(narrator.toggle_pause(), False)
				self.assertFalse(narrator.is_paused)
				self.assertTrue(narrator.stop())
				self.assertFalse(narrator.is_active)
			finally:
				narrator.terminate()

			# 2. Offline fallback triggers polite callback with normalized script without hanging
			fallback_ev = threading.Event()
			fallback_payload: list[tuple[str, str]] = []
			offline_narrator = NeuralVoiceNarrator(
				tts_client=_FakeTTSClient(fail=True, delay_per_call=0.0),  # type: ignore
				player_backend=_FakeMp3Backend(chunk_delay_sec=0.01),
				cache=VoiceAudioCache(os.path.join(tmpdir, "cache2")),
				intro_seconds=0.0,
			)
			try:
				offline_narrator.narrate_text(
					"الحرارة الآن -3°C والضغط 1015 hPa.",
					language_pref="ar",
					on_fallback=lambda err, txt: (fallback_payload.append((err, txt)), fallback_ev.set()),
				)
				self.assertTrue(fallback_ev.wait(timeout=2.0), "Offline fallback callback was not triggered")
				self.assertIn("ثلاث درجات تحت الصفر", fallback_payload[0][1])
				self.assertIn("1015 هكتوباسكال", fallback_payload[0][1])
			finally:
				offline_narrator.terminate()


class TestNarratorLayerShortcutsAndConfig(unittest.TestCase):
	def test_config_store_narrator_settings_and_layer_keys_v_shift_v_p_k(self) -> None:
		with tempfile.TemporaryDirectory() as tmpdir:
			store = ConfigStore(storage_dir=tmpdir, use_nvda_conf=False)
			self.assertTrue(store.narrator_enabled)
			self.assertEqual(store.narrator_voice_ar, "ar-SA-HamedNeural")
			self.assertEqual(store.narrator_voice_en, "en-US-AndrewNeural")
			self.assertEqual(store.narrator_rate_pct, 0)
			self.assertEqual(store.narrator_ambience_mode, "intro")

			store.narrator_voice_ar = "ar-SA-ZariyahNeural"
			store.narrator_voice_en = "en-GB-SoniaNeural"
			store.narrator_rate_pct = 15
			store.narrator_volume_pct = 80
			store.narrator_ambience_mode = "bed"
			self.assertEqual(store.narrator_voice_ar, "ar-SA-ZariyahNeural")
			self.assertEqual(store.narrator_voice_en, "en-GB-SoniaNeural")
			self.assertEqual(store.narrator_rate_pct, 15)
			self.assertEqual(store.narrator_volume_pct, 80)
			self.assertEqual(store.narrator_ambience_mode, "bed")

		g_v = types.SimpleNamespace(identifiers=["kb:v"], vkCode=0x56)
		g_v_ar = types.SimpleNamespace(identifiers=["kb:ر"], vkCode=0x56)
		g_shift_v = types.SimpleNamespace(identifiers=["kb:shift+v"], vkCode=0x56)
		g_shift_v_ar = types.SimpleNamespace(identifiers=["kb:shift+ر"], vkCode=0x56)
		g_shift_v_vk = types.SimpleNamespace(identifiers=["kb:shift+unknown"], vkCode=0x56)
		g_p = types.SimpleNamespace(identifiers=["kb:p"], vkCode=0x50)
		g_p_ar = types.SimpleNamespace(identifiers=["kb:ح"], vkCode=0x50)
		g_k = types.SimpleNamespace(identifiers=["kb:k"], vkCode=0x4B)
		g_k_ar = types.SimpleNamespace(identifiers=["kb:ن"], vkCode=0x4B)

		self.assertEqual(resolve_layer_action(g_v), "narrate_bulletin")
		self.assertEqual(resolve_layer_action(g_v_ar), "narrate_bulletin")
		self.assertEqual(resolve_layer_action(g_shift_v), "narrate_current")
		self.assertEqual(resolve_layer_action(g_shift_v_ar), "narrate_current")
		self.assertEqual(resolve_layer_action(g_shift_v_vk), "narrate_current")
		self.assertEqual(resolve_layer_action(g_p), "pause_narrator")
		self.assertEqual(resolve_layer_action(g_p_ar), "pause_narrator")
		self.assertEqual(resolve_layer_action(g_k), "save_mp3")
		self.assertEqual(resolve_layer_action(g_k_ar), "save_mp3")

		plugin = GlobalPlugin()
		try:
			called: list[str] = []
			plugin.script_narrateWeatherBulletin = lambda g: called.append("V")  # type: ignore
			plugin.script_narrateCurrentWeather = lambda g: called.append("Shift+V")  # type: ignore
			plugin.script_toggleNarratorPause = lambda g: called.append("P")  # type: ignore
			plugin.script_saveLastNarrationMp3 = lambda g: called.append("K")  # type: ignore

			for gest, expected in (
				(g_v, "V"),
				(g_shift_v_ar, "Shift+V"),
				(g_p_ar, "P"),
				(g_k, "K"),
			):
				plugin.script_activateCommandLayer(None)
				handler = plugin.getScript(gest)
				self.assertIsNotNone(handler)
				handler(gest)  # type: ignore
				self.assertEqual(called[-1], expected)
		finally:
			plugin.terminate()


if __name__ == "__main__":
	unittest.main()
