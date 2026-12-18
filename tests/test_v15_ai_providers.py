# -*- coding: utf-8 -*-
"""Unit tests for v1.5.0 Multi-Provider AI Voice Narration:
  - secret_store.py (Windows DPAPI 64-bit safe encryption/decryption, corrupt blob safety, redaction)
  - gemini_tts.py (Interactions API payload, Api-Revision header, speech_metadata style, PCM & WAV wrapping)
  - elevenlabs_tts.py (REST payload, speed fallback on HTTP 422, account voice discovery)
  - tts_providers.py & config_store.py (independent per-provider voice persistence, cache_variant sensitivity)
  - voice_narrator.py (3-tier fallback, mid-stream fallback unified MP3 export, Gemini multi-chunk WAV export)
  - Arabic translation catalog completeness (zero untranslated UI/spoken strings across all add-on modules).
"""

from __future__ import annotations

import ast
import base64
import glob
import io
import json
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import wave

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if ROOT_DIR not in sys.path:
	sys.path.insert(0, ROOT_DIR)
if PLUGIN_PARENT not in sys.path:
	sys.path.insert(0, PLUGIN_PARENT)

import build_addon  # noqa: E402
from globalWeatherModels.config_store import ConfigStore  # noqa: E402
from globalWeatherModels.elevenlabs_tts import ElevenLabsTTSClient, ElevenLabsTTSError  # noqa: E402
from globalWeatherModels.gemini_tts import (  # noqa: E402
	API_REVISION,
	GeminiTTSClient,
	GeminiTTSError,
	pcm_to_wav,
	wav_to_pcm,
)
from globalWeatherModels import secret_store  # noqa: E402
from globalWeatherModels.tts_providers import (  # noqa: E402
	EdgeProvider,
	ElevenLabsProvider,
	GeminiProvider,
	build_provider,
)
from globalWeatherModels.voice_narrator import (  # noqa: E402
	NeuralVoiceNarrator,
	VoiceAudioCache,
)


class _DummyPlayerBackend:
	def __init__(self) -> None:
		self.played_paths: list[str] = []

	def play_chunk_blocking(self, mp3_path: str, volume_pct: int, session_cancel: threading.Event) -> bool:
		self.played_paths.append(mp3_path)
		return not session_cancel.is_set()

	def start_bed(self, wav_path: str) -> None:
		pass

	def stop_bed(self) -> None:
		pass

	def pause(self) -> bool:
		return True

	def resume(self) -> bool:
		return True

	def stop(self) -> None:
		pass

	def shutdown(self) -> None:
		pass


class _FakeHttpResponse:
	def __init__(self, raw_bytes: bytes) -> None:
		self._raw = raw_bytes

	def read(self) -> bytes:
		return self._raw

	def __enter__(self) -> "_FakeHttpResponse":
		return self

	def __exit__(self, *args: object) -> None:
		return None


class TestV15SecretStoreAndConfig(unittest.TestCase):
	def test_dpapi_roundtrip_and_invalid_blob_safety(self) -> None:
		if not secret_store.is_available():
			self.skipTest("Windows DPAPI not available on non-Windows platform")
		sample_key = "AIzaSyD-ExampleKey_9876543210abcdefGHIJ"
		encrypted = secret_store.protect_secret(sample_key)
		self.assertTrue(encrypted)
		self.assertNotIn("AIza", encrypted)
		self.assertEqual(secret_store.unprotect_secret(encrypted), sample_key)
		self.assertEqual(secret_store.unprotect_secret(""), "")
		self.assertEqual(secret_store.unprotect_secret("not-valid-base64!!!"), "")
		self.assertTrue(secret_store.looks_like_google_key(sample_key))
		self.assertEqual(secret_store.mask(sample_key), "AIza...GHIJ")

	def test_independent_per_provider_voice_storage_in_config_store(self) -> None:
		store = ConfigStore(storage_dir=None, use_nvda_conf=False)
		store.narrator_voice_ar = "ar-EG-SalmaNeural"
		store.narrator_voice_en = "en-GB-RyanNeural"
		store.gemini_voice_ar = "Charon"
		store.gemini_voice_en = "Aoede"
		store.gemini_model = "gemini-3.8-flash-lite-tts"
		store.gemini_style = "calm"
		store.elevenlabs_voice_id = "JBFqnCBsd6RMkjVDRZzb"
		store.elevenlabs_model = "eleven_flash_v2_5"
		store.narrator_provider = "gemini"

		# Edge voice preferences must remain intact even after configuring Gemini & ElevenLabs
		self.assertEqual(store.narrator_voice_ar, "ar-EG-SalmaNeural")
		self.assertEqual(store.narrator_voice_en, "en-GB-RyanNeural")
		self.assertEqual(store.gemini_voice_ar, "Charon")
		self.assertEqual(store.gemini_voice_en, "Aoede")
		self.assertEqual(store.gemini_model, "gemini-3.8-flash-lite-tts")
		self.assertEqual(store.gemini_style, "calm")
		self.assertEqual(store.elevenlabs_voice_id, "JBFqnCBsd6RMkjVDRZzb")
		self.assertEqual(store.elevenlabs_model, "eleven_flash_v2_5")


class TestV15GeminiAndElevenLabsClients(unittest.TestCase):
	def test_gemini_interactions_payload_headers_and_wav_wrapping(self) -> None:
		captured_reqs: list[object] = []
		fake_pcm = struct.pack("<600h", *([1200, -1200] * 300))
		b64_pcm = base64.b64encode(fake_pcm).decode("ascii")
		response_json = json.dumps(
			{
				"id": "inter_123",
				"steps": [
					{
						"type": "model_output",
						"content": [{"type": "audio", "mime_type": "audio/l16", "data": b64_pcm}],
					}
				],
			}
		).encode("utf-8")

		def _fake_urlopen(req, timeout=45.0):
			captured_reqs.append(req)
			return _FakeHttpResponse(response_json)

		client = GeminiTTSClient(
			api_key="AIzaSyFakeKeyForUnitTest1234567890",
			model="gemini-3.8-flash-tts",
			voice="Kore",
			style="warm broadcast anchor",
		)
		with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
			wav_out = client.synthesize_wav("درجة الحرارة خمس وعشرون درجة مئوية.", voice="Charon", rate_pct=15)

		self.assertEqual(len(captured_reqs), 1)
		req = captured_reqs[0]
		headers_lower = {k.lower(): v for k, v in req.header_items()}
		self.assertEqual(headers_lower.get("api-revision"), API_REVISION)
		self.assertEqual(headers_lower.get("x-goog-api-key"), "AIzaSyFakeKeyForUnitTest1234567890")

		sent_body = json.loads(req.data.decode("utf-8"))
		self.assertEqual(sent_body["model"], "gemini-3.8-flash-tts")
		self.assertEqual(sent_body["generation_config"]["speech_config"], [{"voice": "Charon"}])
		annotations = sent_body["input"][0]["content"][0]["annotations"]
		self.assertEqual(annotations[0]["type"], "speech_metadata")
		self.assertIn("warm broadcast anchor", annotations[0]["style"])
		self.assertIn("brisk", annotations[0]["style"])

		with wave.open(io.BytesIO(wav_out), "rb") as wf:
			self.assertEqual(wf.getnchannels(), 1)
			self.assertEqual(wf.getsampwidth(), 2)
			self.assertEqual(wf.getframerate(), 24000)
			self.assertEqual(wf.getnframes(), 600)
		self.assertEqual(wav_to_pcm(wav_out), fake_pcm)

	def test_elevenlabs_speed_fallback_on_http_422_and_voice_listing(self) -> None:
		calls: list[dict] = []
		fake_mp3 = b"ID3" + (b"\xff\xfb\x90\x64" * 120)

		def _fake_urlopen(req, timeout=45.0):
			if req.get_method() == "GET":
				voices_json = json.dumps(
					{
						"voices": [
							{"voice_id": "v_en", "name": "Rachel", "labels": {"language": "en"}},
							{"voice_id": "v_ar", "name": "Layla", "labels": {"language": "ar"}},
						]
					}
				).encode("utf-8")
				return _FakeHttpResponse(voices_json)

			body = json.loads(req.data.decode("utf-8"))
			calls.append(body)
			if "speed" in body.get("voice_settings", {}):
				raise urllib.error.HTTPError(
					req.full_url,
					422,
					"Unprocessable Entity",
					hdrs=None,  # type: ignore[arg-type]
					fp=io.BytesIO(b'{"detail":"speed unsupported"}'),
				)
			return _FakeHttpResponse(fake_mp3)

		client = ElevenLabsTTSClient(api_key="xi_test_key", voice_id="v_ar")
		with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
			voices = client.list_voices("ar")
			audio = client.synthesize_mp3("نشرة جوية", rate_pct=15)

		self.assertEqual(voices[0][0], "v_ar")
		self.assertEqual(voices[1][0], "v_en")
		self.assertEqual(audio, fake_mp3)
		self.assertEqual(len(calls), 2)
		self.assertIn("speed", calls[0]["voice_settings"])
		self.assertNotIn("speed", calls[1]["voice_settings"])


class TestV15NarratorCacheFallbackAndExport(unittest.TestCase):
	def test_cache_key_changes_when_gemini_style_or_model_changes(self) -> None:
		p_calm = build_provider("gemini", gemini_api_key="k", gemini_style="calm", gemini_model="gemini-3.8-flash-tts")
		p_energetic = build_provider(
			"gemini", gemini_api_key="k", gemini_style="energetic", gemini_model="gemini-3.8-flash-tts"
		)
		p_lite = build_provider(
			"gemini", gemini_api_key="k", gemini_style="calm", gemini_model="gemini-3.8-flash-lite-tts"
		)

		k1 = VoiceAudioCache.make_key("مرحبا", "Kore", 0, p_calm.id, p_calm.audio_ext, p_calm.cache_variant)
		k2 = VoiceAudioCache.make_key(
			"مرحبا", "Kore", 0, p_energetic.id, p_energetic.audio_ext, p_energetic.cache_variant
		)
		k3 = VoiceAudioCache.make_key("مرحبا", "Kore", 0, p_lite.id, p_lite.audio_ext, p_lite.cache_variant)
		self.assertNotEqual(k1, k2)
		self.assertNotEqual(k1, k3)

	def test_gemini_multi_chunk_wav_narration_and_wav_export(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			cache = VoiceAudioCache(cache_dir=os.path.join(tmp_dir, "cache"))
			player = _DummyPlayerBackend()
			done = threading.Event()

			prov = GeminiProvider(api_key="AIzaSyFakeKey12345678901234567890", voice_ar="Kore", style="broadcast")
			sample_wav = pcm_to_wav(struct.pack("<400h", *([800] * 400)))
			prov.client.synthesize_wav = mock.MagicMock(return_value=sample_wav)  # type: ignore[method-assign]

			narrator = NeuralVoiceNarrator(
				player_backend=player,
				cache=cache,
				max_chunk_chars=120,
				intro_seconds=0.0,
			)
			try:
				text = (
					"تتأثر المنطقة بمنخفض جوي مصحوب بكتلة هوائية باردة وأمطار متفرقة خلال ساعات المساء. "
					"وتنشط الرياح الشمالية الغربية مع انخفاض ملموس في درجات الحرارة يوم الغد بإذن الله."
				)
				started = narrator.narrate_text(
					raw_text=text,
					language_pref="ar",
					arabic_voice="Kore",
					ambience_mode="none",
					provider=prov,
					on_complete=done.set,
				)
				self.assertTrue(started)
				self.assertTrue(done.wait(timeout=4.0))
				self.assertEqual(narrator.last_audio_extension, "wav")
				self.assertGreaterEqual(len(player.played_paths), 2)

				export_target = os.path.join(tmp_dir, "bulletin_export.wav")
				saved_path = narrator.export_last_mp3(export_target)
				self.assertEqual(saved_path, export_target)
				self.assertTrue(os.path.isfile(saved_path))
				with wave.open(saved_path, "rb") as wf:
					self.assertEqual(wf.getframerate(), 24000)
					self.assertEqual(wf.getnframes(), 400 * len(player.played_paths))
			finally:
				narrator.terminate()

	def test_missing_api_key_and_midstream_failure_fall_back_to_preferred_edge_voice(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			cache = VoiceAudioCache(cache_dir=os.path.join(tmp_dir, "cache"))
			player = _DummyPlayerBackend()
			fake_edge_mp3 = b"ID3" + (b"\xff\xfb\x90\x64" * 80)
			fake_edge_client = mock.MagicMock()
			fake_edge_client.synthesize_mp3.return_value = fake_edge_mp3

			notices: list[str] = []
			done1 = threading.Event()
			narrator = NeuralVoiceNarrator(
				tts_client=fake_edge_client,
				player_backend=player,
				cache=cache,
				max_chunk_chars=120,
				intro_seconds=0.0,
			)
			try:
				# 1. Missing API key -> immediate Edge fallback with preferred Edge voice (Salma)
				no_key_gemini = GeminiProvider(api_key="", voice_ar="Kore")
				narrator.narrate_text(
					raw_text="طقس مستقر وصافٍ في عموم المناطق.",
					language_pref="ar",
					arabic_voice="Kore",
					edge_arabic_voice="ar-EG-SalmaNeural",
					ambience_mode="none",
					provider=no_key_gemini,
					on_notice=notices.append,
					on_complete=done1.set,
				)
				self.assertTrue(done1.wait(timeout=4.0))
				self.assertIn("provider_no_key", notices)
				called_voice = fake_edge_client.synthesize_mp3.call_args.kwargs["voice"]
				self.assertEqual(called_voice, "ar-EG-SalmaNeural")
				self.assertEqual(narrator.last_audio_extension, "mp3")

				# 2. Mid-stream Gemini failure on chunk 2 -> seamless Edge continuation + unified MP3 export
				notices.clear()
				done2 = threading.Event()
				flaky_gemini = GeminiProvider(api_key="AIzaSyFakeKey12345678901234567890", voice_ar="Kore")
				chunk1_wav = pcm_to_wav(struct.pack("<300h", *([500] * 300)))
				call_counter = {"n": 0}

				def _flaky_synth(*args, **kwargs):
					call_counter["n"] += 1
					if call_counter["n"] == 1:
						return chunk1_wav
					raise GeminiTTSError("HTTP 429 quota exceeded")

				flaky_gemini.client.synthesize_wav = _flaky_synth  # type: ignore[method-assign]
				long_text = (
					"الفقرة الأولى من النشرة الجوية تتحدث عن استقرار الأجواء السطحية نهار اليوم في أغلب المدن. "
					"الفقرة الثانية تتحدث عن اقتراب منخفض جوي جديد مساء الغد مع نشاط ملحوظ للرياح وهطول أمطار."
				)
				narrator.narrate_text(
					raw_text=long_text,
					language_pref="ar",
					arabic_voice="Kore",
					edge_arabic_voice="ar-SA-ZariyahNeural",
					ambience_mode="none",
					provider=flaky_gemini,
					on_notice=notices.append,
					on_complete=done2.set,
				)
				self.assertTrue(done2.wait(timeout=4.0))
				self.assertIn("provider_failed", notices)
				self.assertEqual(narrator.last_audio_extension, "mp3")

				unified_mp3 = os.path.join(tmp_dir, "unified.mp3")
				exported = narrator.export_last_mp3(unified_mp3)
				self.assertEqual(exported, unified_mp3)
				self.assertTrue(os.path.isfile(exported))
				self.assertGreaterEqual(os.path.getsize(exported), len(fake_edge_mp3) * 2)
			finally:
				narrator.terminate()


class TestV15ArabicLocalizationCompleteness(unittest.TestCase):
	def test_all_translatable_strings_exist_in_arabic_po_catalog(self) -> None:
		po_path = os.path.join(ROOT_DIR, "addon", "locale", "ar", "LC_MESSAGES", "nvda.po")
		catalog = build_addon.parse_po_file(po_path)
		py_dir = os.path.join(ROOT_DIR, "addon", "globalPlugins", "globalWeatherModels")
		missing: list[str] = []
		for py_file in sorted(glob.glob(os.path.join(py_dir, "*.py"))):
			with open(py_file, "r", encoding="utf-8") as fp:
				tree = ast.parse(fp.read(), filename=py_file)
			for node in ast.walk(tree):
				if (
					isinstance(node, ast.Call)
					and isinstance(node.func, ast.Name)
					and node.func.id in ("_", "N_")
					and node.args
				):
					arg = node.args[0]
					if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value:
						if arg.value not in catalog or not catalog[arg.value].strip():
							missing.append(f"{os.path.basename(py_file)}:{node.lineno}: {arg.value!r}")
		self.assertEqual(missing, [], f"Untranslated Arabic strings found: {missing}")


if __name__ == "__main__":
	unittest.main()
