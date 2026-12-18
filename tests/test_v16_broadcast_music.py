# -*- coding: utf-8 -*-
"""Unit tests for v1.6.0 Broadcast Background Music Layer:
  - prepare_music.py filename cleaning & mastered Stereo 44.1/48 kHz WAV verification
  - Dynamic track discovery (`discover_music_tracks`) and preset mapping in `ConfigStore`
  - Smart Auto-Select mode (`detect_smart_music_preset` & `resolve_effective_music_track`)
    switching automatically to Severe Weather Alert on warnings/deep lows
  - Broadcast state sequence: Intro -> Auto-Ducking -> Synchronized Pause/Resume -> Outro Swell & Fade -> Stop
  - Immediate cancellation (`stop()`) halting both narrator and music bed synchronously
  - Full Studio Broadcast Mix Export (`export_last_broadcast_mix`) producing unclipped Stereo WAV.
"""

from __future__ import annotations

from array import array
import math
import os
import struct
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock
import wave

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if ROOT_DIR not in sys.path:
	sys.path.insert(0, ROOT_DIR)
if PLUGIN_PARENT not in sys.path:
	sys.path.insert(0, PLUGIN_PARENT)

import prepare_music  # noqa: E402
from globalWeatherModels.config_store import ConfigStore  # noqa: E402
from globalWeatherModels.gemini_tts import pcm_to_wav  # noqa: E402
from globalWeatherModels.music_bed_manager import (  # noqa: E402
	BroadcastMusicBedController,
	MUSIC_DIR,
	detect_smart_music_preset,
	discover_music_tracks,
	resolve_effective_music_track,
)
from globalWeatherModels.tts_providers import GeminiProvider  # noqa: E402
from globalWeatherModels.voice_narrator import (  # noqa: E402
	NeuralVoiceNarrator,
	VoiceAudioCache,
)


class _RecordingMusicTransport:
	"""Deterministic test transport recording every gain ramp, pause, resume, and stop event."""

	def __init__(self) -> None:
		self.events: list[tuple] = []
		self._gain = 0.0
		self._playing = False
		self.paused = False

	@property
	def current_gain(self) -> float:
		return self._gain

	@property
	def is_playing(self) -> bool:
		return self._playing

	def start(self, filepath: str, initial_gain: float, loop: bool = True) -> bool:
		self._gain = initial_gain
		self._playing = True
		self.paused = False
		self.events.append(("start", os.path.basename(filepath), round(initial_gain, 3), loop))
		return True

	def ramp_gain(self, target_gain: float, duration_sec: float) -> None:
		self._gain = target_gain
		self.events.append(("ramp", round(target_gain, 3), round(duration_sec, 3)))

	def pause(self) -> bool:
		self.paused = True
		self.events.append(("pause",))
		return True

	def resume(self) -> bool:
		self.paused = False
		self.events.append(("resume",))
		return True

	def stop(self) -> None:
		if self._playing:
			self._playing = False
			self.events.append(("stop",))


class _RecordingVoicePlayer:
	"""Deterministic test voice player allowing synchronized Pause/Resume inspection during playback."""

	def __init__(self, chunk_delay_sec: float = 0.08) -> None:
		self.chunk_delay_sec = chunk_delay_sec
		self.events: list[str] = []
		self.paused = False
		self.first_chunk_playing = threading.Event()

	def play_chunk_blocking(self, mp3_path: str, volume_pct: int, session_cancel: threading.Event) -> bool:
		self.events.append(f"play:{os.path.basename(mp3_path)}")
		self.first_chunk_playing.set()
		deadline = time.monotonic() + self.chunk_delay_sec
		while time.monotonic() < deadline:
			if session_cancel.is_set():
				return False
			while self.paused and not session_cancel.is_set():
				time.sleep(0.01)
			time.sleep(0.01)
		return not session_cancel.is_set()

	def start_bed(self, wav_path: str) -> None:
		pass

	def stop_bed(self) -> None:
		pass

	def pause(self) -> bool:
		self.paused = True
		self.events.append("pause")
		return True

	def resume(self) -> bool:
		self.paused = False
		self.events.append("resume")
		return True

	def stop(self) -> None:
		self.paused = False
		self.events.append("stop")

	def shutdown(self) -> None:
		self.stop()


def _write_stereo_music_wav(filepath: str, duration_sec: float = 2.0, sr: int = 44100) -> None:
	n_frames = int(sr * duration_sec)
	samples = array("h")
	for i in range(n_frames):
		t = i / float(sr)
		l_val = int(9000 * math.sin(2.0 * math.pi * 220.0 * t))
		r_val = int(9000 * math.cos(2.0 * math.pi * 330.0 * t))
		samples.append(l_val)
		samples.append(r_val)
	with wave.open(filepath, "wb") as wf:
		wf.setnchannels(2)
		wf.setsampwidth(2)
		wf.setframerate(sr)
		wf.writeframes(samples.tobytes())


class TestV16MusicPreparationAndDiscovery(unittest.TestCase):
	def test_clean_music_track_name_and_bundled_mastered_stereo_tracks(self) -> None:
		self.assertEqual(prepare_music.clean_music_track_name("mixkit-new-bass-01.mp3"), "New_Bass_01")
		self.assertEqual(prepare_music.clean_music_track_name("mixkit-new-bass-01-720.mp3"), "New_Bass_01")
		self.assertEqual(
			prepare_music.clean_music_track_name("mixkit-a-voice-from-the-past-548.mp3"),
			"A_Voice_From_The_Past",
		)
		self.assertEqual(
			prepare_music.clean_music_track_name("mixkit-forest-mist-whispers-148.mp3"),
			"Forest_Mist_Whispers",
		)

		tracks = discover_music_tracks(MUSIC_DIR)
		self.assertGreaterEqual(len(tracks), 10)
		track_ids = {t.track_id for t in tracks}
		for expected_id in ("New_Bass_01", "Placeit_World_01", "Serene_View", "Vastness", "Forest_Mist_Whispers"):
			self.assertIn(expected_id, track_ids)

		from globalWeatherModels.music_bed_manager import _decode_mp3_via_windows_acm

		for tr in tracks:
			if tr.ext == "mp3":
				pcm, sr, n_ch = _decode_mp3_via_windows_acm(tr.filepath)
				sampwidth = 2
				dur = (len(pcm) // max(1, n_ch)) / float(max(1, sr))
			else:
				with wave.open(tr.filepath, "rb") as wf:
					n_ch = wf.getnchannels()
					sampwidth = wf.getsampwidth()
					sr = wf.getframerate()
					dur = wf.getnframes() / float(max(1, sr))
			self.assertEqual(n_ch, 2, f"{tr.track_id} must be Stereo (2ch)")
			self.assertEqual(sampwidth, 2, f"{tr.track_id} must be 16-bit PCM")
			self.assertIn(sr, (44100, 48000))
			self.assertGreater(dur, 60.0)

	def test_dynamic_discovery_of_user_added_tracks_and_config_store_mapping(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_music:
			_write_stereo_music_wav(os.path.join(tmp_music, "Custom_News_Theme.wav"), duration_sec=0.5)
			with open(os.path.join(tmp_music, "User_Added_Alert.mp3"), "wb") as fp:
				fp.write(b"ID3" + b"\x00" * 128)

			found = discover_music_tracks(tmp_music)
			self.assertEqual([t.track_id for t in found], ["Custom_News_Theme", "User_Added_Alert"])

			store = ConfigStore(storage_dir=None, use_nvda_conf=False)
			store.music_mode = "news"
			store.music_track_news = "Custom_News_Theme"
			store.music_track_severe = "User_Added_Alert"
			store.music_intro_volume_pct = 55
			store.music_duck_volume_pct = 14
			store.music_intro_outro_enabled = True

			preset, resolved = resolve_effective_music_track(
				music_mode=store.music_mode,
				news_track_id=store.music_track_news,
				calm_track_id=store.music_track_calm,
				severe_track_id=store.music_track_severe,
				music_dir=tmp_music,
			)
			self.assertEqual(preset, "news")
			self.assertIsNotNone(resolved)
			self.assertEqual(resolved.track_id, "Custom_News_Theme")


class TestV16SmartModeSelection(unittest.TestCase):
	def test_smart_mode_switches_to_severe_on_alerts_or_deep_low_and_calm_on_clear_morning(self) -> None:
		# 1. Calm morning report (08:00, clear sky WMO 0, light wind 10 km/h)
		calm_report = types.SimpleNamespace(
			current=types.SimpleNamespace(
				weather_code=0,
				wind_speed_kmh=10.0,
				wind_gusts_kmh=14.0,
				pressure_msl_hpa=1018.0,
				precipitation_mm=0.0,
				temperature_c=22.0,
				time_iso="2026-12-13T08:00",
				is_day=True,
			)
		)
		self.assertEqual(detect_smart_music_preset(report=calm_report, raw_text="أجواء صافية ومستقرة."), "calm")

		# 2. Routine afternoon synoptic bulletin -> News Studio
		routine_report = types.SimpleNamespace(
			current=types.SimpleNamespace(
				weather_code=3,
				wind_speed_kmh=22.0,
				wind_gusts_kmh=30.0,
				pressure_msl_hpa=1013.0,
				precipitation_mm=0.0,
				temperature_c=24.0,
				time_iso="2026-12-13T16:00",
				is_day=True,
			)
		)
		self.assertEqual(detect_smart_music_preset(report=routine_report, raw_text="أجواء غائمة جزئيًا."), "news")

		# 3. Severe weather thunderstorm / deep low / warning text -> Severe Weather Alert
		storm_report = types.SimpleNamespace(
			current=types.SimpleNamespace(
				weather_code=95,
				wind_speed_kmh=46.0,
				wind_gusts_kmh=65.0,
				pressure_msl_hpa=998.0,
				precipitation_mm=14.0,
				temperature_c=17.0,
				time_iso="2026-12-13T18:00",
				is_day=False,
			)
		)
		self.assertEqual(detect_smart_music_preset(report=storm_report), "severe")
		self.assertEqual(
			detect_smart_music_preset(
				report=routine_report,
				raw_text="تحذير من منخفض جوي عميق وهطول أمطار غزيرة ورياح عاتية الليلة.",
			),
			"severe",
		)

		preset, track = resolve_effective_music_track(
			music_mode="smart",
			news_track_id="Placeit_World_01",
			calm_track_id="Serene_View",
			severe_track_id="Vastness",
			report=storm_report,
			music_dir=MUSIC_DIR,
		)
		self.assertEqual(preset, "severe")
		self.assertIsNotNone(track)
		self.assertEqual(track.track_id, "Vastness")

	def test_mp3_music_decodes_to_cached_wav_for_waveout_and_handles_invalid_bytes(self) -> None:
		from globalWeatherModels.music_bed_manager import _ensure_decoded_mp3_music_wav

		tracks = discover_music_tracks(MUSIC_DIR)
		close_up = next((t for t in tracks if t.track_id == "Close_Up"), tracks[0])
		if close_up.ext == "mp3":
			decoded_wav = _ensure_decoded_mp3_music_wav(close_up.filepath)
			self.assertIsNotNone(decoded_wav)
			self.assertTrue(os.path.isfile(decoded_wav))
			with wave.open(decoded_wav, "rb") as wf:
				self.assertEqual(wf.getnchannels(), 2)
				self.assertEqual(wf.getsampwidth(), 2)
				self.assertIn(wf.getframerate(), (44100, 48000))
				self.assertGreater(wf.getnframes() / float(wf.getframerate()), 60.0)
			# Second call hits cached WAV immediately
			self.assertEqual(_ensure_decoded_mp3_music_wav(close_up.filepath), decoded_wav)

		# Corrupt / dummy ID3-only MP3 returns None gracefully so MCI fallback runs without error
		with tempfile.TemporaryDirectory() as tmpdir:
			fake_mp3 = os.path.join(tmpdir, "dummy.mp3")
			with open(fake_mp3, "wb") as fp:
				fp.write(b"ID3" + b"\x00" * 128)
			self.assertIsNone(_ensure_decoded_mp3_music_wav(fake_mp3))


class TestV16DuckingSynchronizationAndStudioExport(unittest.TestCase):
	def test_intro_ducking_synchronized_pause_resume_and_outro_sequence(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			music_wav = os.path.join(tmp_dir, "Test_Studio.wav")
			_write_stereo_music_wav(music_wav, duration_sec=1.5)

			music_transport = _RecordingMusicTransport()
			music_ctrl = BroadcastMusicBedController(transport_factory=lambda: music_transport)
			voice_player = _RecordingVoicePlayer(chunk_delay_sec=0.14)
			cache = VoiceAudioCache(cache_dir=os.path.join(tmp_dir, "cache"))

			prov = GeminiProvider(api_key="AIzaSyFakeKey12345678901234567890", voice_ar="Kore")
			voice_wav = pcm_to_wav(struct.pack("<1200h", *([4500, -4500] * 600)))
			prov.client.synthesize_wav = mock.MagicMock(return_value=voice_wav)  # type: ignore[method-assign]

			done = threading.Event()
			narrator = NeuralVoiceNarrator(
				player_backend=voice_player,
				cache=cache,
				max_chunk_chars=120,
				intro_seconds=0.15,
				music_controller=music_ctrl,
			)
			try:
				# Speed up outro durations slightly via monkeypatch on play_outro_and_stop for fast test execution
				orig_outro = music_ctrl.play_outro_and_stop
				music_ctrl.play_outro_and_stop = lambda cancel_event, outro_enabled=True, **kw: orig_outro(  # type: ignore[method-assign]
					cancel_event, outro_enabled=outro_enabled, swell_seconds=0.22, fade_out_seconds=0.22
				)

				text = (
					"تشير خرائط الطقس العددية إلى استقرار الأجواء السطحية نهار اليوم في معظم المناطق. "
					"وتكون الرياح شمالية خفيفة إلى معتدلة السرعة مع سماء صافية بإذن الله."
				)
				started = narrator.narrate_text(
					raw_text=text,
					language_pref="ar",
					arabic_voice="Kore",
					music_track_path=music_wav,
					music_intro_outro_enabled=True,
					music_intro_volume_pct=50,
					music_duck_volume_pct=12,
					provider=prov,
					on_complete=done.set,
				)
				self.assertTrue(started)
				self.assertTrue(voice_player.first_chunk_playing.wait(timeout=3.0))

				# Verify synchronized Pause & Resume affect BOTH voice and music simultaneously
				paused_state = narrator.toggle_pause()
				self.assertTrue(paused_state)
				self.assertTrue(voice_player.paused)
				self.assertTrue(music_transport.paused)

				resumed_state = narrator.toggle_pause()
				self.assertFalse(resumed_state)
				self.assertFalse(voice_player.paused)
				self.assertFalse(music_transport.paused)

				self.assertTrue(done.wait(timeout=5.0))

				# Validate exact broadcast music event sequence:
				# 1) start at 0.50 (Intro) -> 2) ramp down to 0.12 (Auto-Ducking) ->
				# 3) pause & resume -> 4) ramp up to 0.425 (Outro swell) -> 5) ramp to 0.0 (Outro fade) -> 6) stop
				ev_names = [e[0] for e in music_transport.events]
				self.assertEqual(music_transport.events[0][:3], ("start", "Test_Studio.wav", 0.5))
				ramp_targets = [e[1] for e in music_transport.events if e[0] == "ramp"]
				self.assertEqual(ramp_targets[0], 0.12)       # Auto-Ducking down to 12%
				self.assertGreater(ramp_targets[1], 0.35)     # Outro swell up
				self.assertEqual(ramp_targets[-1], 0.0)       # Smooth fade-out to silence
				self.assertIn("pause", ev_names)
				self.assertIn("resume", ev_names)
				self.assertEqual(ev_names[-1], "stop")

				# Test Full Broadcast Studio Mix Export (Voice + Intro + Ducked looped Stereo Music + Outro)
				mix_dest = os.path.join(tmp_dir, "full_bulletin_mix.wav")
				saved_mix = narrator.export_last_broadcast_mix(
					mix_dest,
					music_track_path=music_wav,
					intro_outro_enabled=True,
					intro_volume_pct=50,
					duck_volume_pct=12,
				)
				self.assertEqual(saved_mix, mix_dest)
				self.assertTrue(os.path.isfile(saved_mix))
				with wave.open(saved_mix, "rb") as wf:
					self.assertEqual(wf.getnchannels(), 2)
					self.assertEqual(wf.getsampwidth(), 2)
					self.assertEqual(wf.getframerate(), 44100)
					self.assertGreater(wf.getnframes(), 44100)
			finally:
				narrator.terminate()

	def test_immediate_stop_cancels_both_voice_and_music(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			music_wav = os.path.join(tmp_dir, "Test_Alert.wav")
			_write_stereo_music_wav(music_wav, duration_sec=1.0)
			music_transport = _RecordingMusicTransport()
			music_ctrl = BroadcastMusicBedController(transport_factory=lambda: music_transport)
			voice_player = _RecordingVoicePlayer(chunk_delay_sec=2.0)
			cache = VoiceAudioCache(cache_dir=os.path.join(tmp_dir, "cache"))

			prov = GeminiProvider(api_key="AIzaSyFakeKey12345678901234567890", voice_ar="Kore")
			prov.client.synthesize_wav = mock.MagicMock(  # type: ignore[method-assign]
				return_value=pcm_to_wav(struct.pack("<800h", *([2000] * 800)))
			)
			narrator = NeuralVoiceNarrator(
				player_backend=voice_player,
				cache=cache,
				intro_seconds=0.05,
				music_controller=music_ctrl,
			)
			try:
				narrator.narrate_text(
					raw_text="تحذير جوي عاجل من نشاط الرياح وهطول أمطار رعدية غزيرة.",
					language_pref="ar",
					music_track_path=music_wav,
					provider=prov,
				)
				self.assertTrue(voice_player.first_chunk_playing.wait(timeout=3.0))
				self.assertTrue(narrator.stop())
				self.assertFalse(narrator.is_active)
				self.assertFalse(music_transport.is_playing)
			finally:
				narrator.terminate()


if __name__ == "__main__":
	unittest.main()
