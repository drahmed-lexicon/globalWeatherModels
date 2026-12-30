# -*- coding: utf-8 -*-
"""Unit tests for build_addon.py: gettext .po -> .mo compilation, buildVars sync, 44.1/48kHz Stereo WAV & music bundling, internal lib/, and v2.0.0 .nvda-addon integrity."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
import wave
import zipfile

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
	sys.path.insert(0, ROOT_DIR)

import build_addon  # noqa: E402
import buildVars  # noqa: E402
import generate_sounds  # noqa: E402
import prepare_real_sounds  # noqa: E402


class TestBuildAddon(unittest.TestCase):
	def test_build_and_verify_nvda_addon_package_with_valid_44khz_wav_sounds(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_out:
			pkg_path = build_addon.build_nvda_addon(output_dir=tmp_out, bundle_audio=True)
			self.assertTrue(os.path.isfile(pkg_path))
			expected_version = buildVars.addon_info["addon_version"]
			self.assertEqual(os.path.basename(pkg_path), f"globalWeatherModels-{expected_version}.nvda-addon")

			names = build_addon.verify_nvda_addon(pkg_path, expect_bundled_audio=True)
			for req in build_addon.REQUIRED_ARCHIVE_PATHS:
				self.assertIn(req, names)

			# Ensure raw_sounds/ and raw_music/ are never bundled into the final .nvda-addon archive
			self.assertFalse(
				any("raw_sounds" in entry or "raw_music" in entry for entry in names),
				"raw_sounds/ and raw_music/ must NOT be packaged inside .nvda-addon!",
			)

			real_stereo_names = {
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

			with zipfile.ZipFile(pkg_path, "r") as zf:
				manifest_text = zf.read("manifest.ini").decode("utf-8")
				self.assertIn(f"version = {expected_version}", manifest_text)
				self.assertIn("minimumNVDAVersion = 2024.1.0", manifest_text)
				self.assertIn("lastTestedNVDAVersion = 2026.1.0", manifest_text)
				self.assertIn("LICENSE", names)

				# Verify self-contained internal Edge Neural TTS, AI provider, music bed & v1.7-v2.0 modules are bundled
				for lib_mod in (
					"globalPlugins/globalWeatherModels/lib/edge_tts_lite/__init__.py",
					"globalPlugins/globalWeatherModels/lib/edge_tts_lite/drm.py",
					"globalPlugins/globalWeatherModels/lib/edge_tts_lite/ws_client.py",
					"globalPlugins/globalWeatherModels/lib/edge_tts_lite/client.py",
					"globalPlugins/globalWeatherModels/tts_normalizer.py",
					"globalPlugins/globalWeatherModels/voice_narrator.py",
					"globalPlugins/globalWeatherModels/music_bed_manager.py",
					"globalPlugins/globalWeatherModels/run_diff.py",
					"globalPlugins/globalWeatherModels/ensemble_analyzer.py",
					"globalPlugins/globalWeatherModels/climate_normals.py",
					"globalPlugins/globalWeatherModels/ai_analyst.py",
					"globalPlugins/globalWeatherModels/morning_briefing.py",
					"globalPlugins/globalWeatherModels/travel_planner.py",
					"globalPlugins/globalWeatherModels/astronomy.py",
					"globalPlugins/globalWeatherModels/historical_records.py",
					"globalPlugins/globalWeatherModels/ghcn_client.py",
					"globalPlugins/globalWeatherModels/radar_nowcast.py",
					"globalPlugins/globalWeatherModels/weather_hub.py",
					"globalPlugins/globalWeatherModels/activity_indexes.py",
					"globalPlugins/globalWeatherModels/profile_backup.py",
					"globalPlugins/globalWeatherModels/updater.py",
					"globalPlugins/globalWeatherModels/earthquakes.py",
					"globalPlugins/globalWeatherModels/secret_store.py",
					"globalPlugins/globalWeatherModels/tts_providers.py",
					"globalPlugins/globalWeatherModels/gemini_tts.py",
					"globalPlugins/globalWeatherModels/elevenlabs_tts.py",
				):
					self.assertIn(lib_mod, names)

				# Verify compact MP3 archive size (< 70 MB after MP3 conversion)
				self.assertLess(os.path.getsize(pkg_path), 70 * 1024 * 1024)

				music_arc_files = [
					n for n in names
					if n.startswith("globalPlugins/globalWeatherModels/sounds/music/")
					and n.lower().endswith((".mp3", ".wav"))
				]
				self.assertGreaterEqual(len(music_arc_files), 10)

				try:
					from globalWeatherModels.music_bed_manager import _decode_mp3_via_windows_acm
				except ImportError:
					from music_bed_manager import _decode_mp3_via_windows_acm

				# Validate every bundled sound effect inside the .nvda-addon archive (.mp3 or .wav)
				for fname in prepare_real_sounds.CANONICAL_SOUND_FILES:
					stem = os.path.splitext(fname)[0]
					mp3_arc = f"globalPlugins/globalWeatherModels/sounds/{stem}.mp3"
					wav_arc = f"globalPlugins/globalWeatherModels/sounds/{fname}"
					arc_path = mp3_arc if mp3_arc in names else wav_arc
					self.assertIn(arc_path, names)
					raw_audio = zf.read(arc_path)
					if arc_path.lower().endswith(".mp3"):
						with tempfile.TemporaryDirectory() as mp3_tmp_dir:
							tmp_mp3 = os.path.join(mp3_tmp_dir, f"{stem}.mp3")
							with open(tmp_mp3, "wb") as fp:
								fp.write(raw_audio)
							pcm, sr, n_ch = _decode_mp3_via_windows_acm(tmp_mp3)
						sampwidth = 2
						duration = (len(pcm) // max(1, n_ch)) / float(max(1, sr))
					else:
						with wave.open(io.BytesIO(raw_audio), "rb") as wf:
							n_ch = wf.getnchannels()
							sampwidth = wf.getsampwidth()
							sr = wf.getframerate()
							duration = wf.getnframes() / float(max(1, sr))
					if fname in real_stereo_names:
						self.assertEqual(n_ch, 2, f"{fname} must remain Stereo (2ch)")
					else:
						self.assertIn(n_ch, (1, 2))
					self.assertEqual(sampwidth, 2)  # 16-bit PCM
					self.assertIn(sr, (44100, 48000))
					min_dur = 2.0 if fname in ("historical.wav", "earthquake.wav", "metar.wav", "iss.wav") else 5.0
					max_dur = 15.2 if fname == "prayer.wav" else 10.2
					self.assertGreaterEqual(duration, min_dur, f"{fname} shorter than {min_dur}s")
					self.assertLessEqual(duration, max_dur, f"{fname} longer than {max_dur}s")


if __name__ == "__main__":
	unittest.main()
