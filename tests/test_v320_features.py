# -*- coding: utf-8 -*-
"""Unit tests for v3.2.0: Two-Host Dialogue, On This Day, First-Run Wizard, Quiet Hours, and Global i18n."""

from __future__ import annotations

from datetime import date, datetime
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDON_PKG_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if ROOT_DIR not in sys.path:
	sys.path.insert(0, ROOT_DIR)
if ADDON_PKG_PARENT not in sys.path:
	sys.path.insert(0, ADDON_PKG_PARENT)

import check_i18n  # noqa: E402
from globalWeatherModels import resolve_layer_action  # noqa: E402
from globalWeatherModels.config_store import ConfigStore  # noqa: E402
from globalWeatherModels.first_run_wizard import should_show_first_run_wizard  # noqa: E402
from globalWeatherModels.on_this_day import (  # noqa: E402
	OnThisDayClient,
	format_on_this_day_html,
	format_on_this_day_summary,
)
from globalWeatherModels.quiet_hours import (  # noqa: E402
	filter_alerts_for_quiet_hours,
	is_within_quiet_hours,
	should_suppress_morning_briefing,
)
from globalWeatherModels.two_host_broadcast import (  # noqa: E402
	DialogueTurn,
	build_local_two_host_dialogue,
	format_dialogue_html,
	generate_smart_two_host_dialogue,
	parse_dialogue_json,
)
from globalWeatherModels.weather_data import UnitPreferences  # noqa: E402
from globalWeatherModels.weather_hub import build_hub_catalog  # noqa: E402
from globalWeatherModels.weather_podcast import generate_dialogue_podcast_episode  # noqa: E402


class _FakeResponse:
	def __init__(self, payload: object) -> None:
		self._raw = json.dumps(payload).encode("utf-8")

	def read(self) -> bytes:
		return self._raw

	def __enter__(self) -> "_FakeResponse":
		return self

	def __exit__(self, *args: object) -> None:
		return None


class TestV320TwoHostBroadcast(unittest.TestCase):
	def test_local_dialogue_gemini_parser_and_podcast_export(self) -> None:
		sample_bulletin = (
			"تتأثر البلاد بمنخفض سطحي معتدل الضغط.\n\n"
			"تسجل القاهرة 25 درجة والإسكندرية 21 درجة.\n\n"
			"تحذير من نشاط الرياح الشمالية الغربية."
		)
		local_turns = build_local_two_host_dialogue(sample_bulletin, source_title="القاهرة", lang_preference="ar")
		self.assertGreaterEqual(len(local_turns), 6)
		self.assertEqual(local_turns[0].speaker, "host")
		self.assertEqual(local_turns[1].speaker, "analyst")

		# Parse fenced JSON array from Gemini
		fenced = '```json\n[{"speaker":"host","text":"أهلاً بكم"},{"speaker":"analyst","text":"الحرارة 25 درجة"}]\n```'
		parsed = parse_dialogue_json(fenced)
		self.assertEqual(len(parsed), 2)
		self.assertEqual(parsed[0].speaker, "host")
		self.assertEqual(parsed[1].speaker, "analyst")

		# Smart generator uses AI when enabled and falls back cleanly on error
		ai_turns, used_ai = generate_smart_two_host_dialogue(
			sample_bulletin,
			source_title="القاهرة",
			lang_preference="ar",
			ai_enabled=True,
			api_key="test-key",
			ai_generator_fn=lambda **kw: parsed,
		)
		self.assertTrue(used_ai)
		self.assertEqual(len(ai_turns), 2)

		fb_turns, used_ai2 = generate_smart_two_host_dialogue(
			sample_bulletin,
			source_title="القاهرة",
			lang_preference="ar",
			ai_enabled=True,
			api_key="test-key",
			ai_generator_fn=lambda **kw: (_ for _ in ()).throw(RuntimeError("offline")),
		)
		self.assertFalse(used_ai2)
		self.assertGreaterEqual(len(fb_turns), 6)

		html_doc = format_dialogue_html(fb_turns, "النشرة الحوارية", lang_preference="ar", used_ai=False)
		self.assertIn("المقدّم", html_doc)
		self.assertIn("خبير الأرصاد", html_doc)

		# Podcast MP3 export preserving speaker routing
		seen_speakers: list[str] = []
		with tempfile.TemporaryDirectory() as td:
			res = generate_dialogue_podcast_episode(
				turns=[DialogueTurn("host", "Hello"), DialogueTurn("analyst", "Sunny 24C")],
				location_name="Cairo",
				output_dir=td,
				synthesize_turn_fn=lambda spk, txt: (seen_speakers.append(spk) or b"ID3FAKE"),
				include_music=False,
				lang_preference="en",
				max_workers=1,
			)
			self.assertTrue(os.path.isfile(res.filepath))
			self.assertEqual(seen_speakers, ["host", "analyst"])


class TestV320OnThisDay(unittest.TestCase):
	def test_parallel_fetch_leap_day_and_permanent_cache(self) -> None:
		calls = {"count": 0}

		def _mock_era5(req, timeout=15):
			calls["count"] += 1
			url = req.full_url if hasattr(req, "full_url") else str(req)
			if "2023-02-28" in url:
				hi, lo, pr, wmo = 22.0, 11.0, 0.0, 1
			elif "2014-02-28" in url:
				hi, lo, pr, wmo = 19.0, 9.5, 4.5, 61
			else:
				hi, lo, pr, wmo = 17.5, 8.0, 0.0, 0
			return _FakeResponse(
				{
					"daily": {
						"temperature_2m_max": [hi],
						"temperature_2m_min": [lo],
						"precipitation_sum": [pr],
						"weather_code": [wmo],
					}
				}
			)

		with tempfile.TemporaryDirectory() as td:
			client = OnThisDayClient(storage_dir=td, urlopen_fn=_mock_era5)
			# Leap day 2024-02-29 safely queries 2023-02-28, 2014-02-28, 1974-02-28
			rep = client.fetch_on_this_day(
				30.0444,
				31.2357,
				"القاهرة",
				today_max_c=23.0,
				today_min_c=12.0,
				today_date=date(2024, 2, 29),
			)
			self.assertEqual(calls["count"], 3)
			self.assertEqual([s.years_ago for s in rep.snapshots], [1, 10, 50])
			summary = format_on_this_day_summary(rep, UnitPreferences(), lang_preference="ar")
			self.assertIn("قبل 10 أعوام", summary)
			self.assertIn("قبل 50 عامًا", summary)
			html_doc = format_on_this_day_html(rep, UnitPreferences(), lang_preference="ar")
			self.assertIn("<table", html_doc)

			# New client instance hits permanent disk cache -> zero extra HTTP calls
			client2 = OnThisDayClient(storage_dir=td, urlopen_fn=_mock_era5)
			rep2 = client2.fetch_on_this_day(
				30.0444,
				31.2357,
				"القاهرة",
				today_max_c=23.0,
				today_date=date(2024, 2, 29),
			)
			self.assertEqual(calls["count"], 3)
			self.assertEqual(len(rep2.snapshots), 3)


class TestV320FirstRunWizardAndQuietHours(unittest.TestCase):
	def test_first_run_wizard_never_disturbs_existing_users(self) -> None:
		self.assertTrue(should_show_first_run_wizard(first_run_completed=False, saved_locations_count=0))
		self.assertFalse(should_show_first_run_wizard(first_run_completed=False, saved_locations_count=1))
		self.assertFalse(should_show_first_run_wizard(first_run_completed=True, saved_locations_count=0))

	def test_quiet_hours_midnight_crossing_and_overrides(self) -> None:
		# Midnight-crossing 23:00 -> 07:00
		self.assertTrue(is_within_quiet_hours(True, "23:00", "07:00", datetime(2026, 12, 31, 23, 30)))
		self.assertTrue(is_within_quiet_hours(True, "23:00", "07:00", datetime(2026, 12, 31, 3, 15)))
		self.assertFalse(is_within_quiet_hours(True, "23:00", "07:00", datetime(2026, 12, 31, 7, 0)))
		self.assertFalse(is_within_quiet_hours(True, "23:00", "07:00", datetime(2026, 12, 31, 22, 59)))

		# Daytime window 13:00 -> 15:00
		self.assertTrue(is_within_quiet_hours(True, "13:00", "15:00", datetime(2026, 12, 31, 14, 0)))
		self.assertFalse(is_within_quiet_hours(True, "13:00", "15:00", datetime(2026, 12, 31, 15, 0)))
		self.assertTrue(should_suppress_morning_briefing(True, "23:00", "07:00", datetime(2026, 12, 31, 6, 30)))

		alerts = [
			SimpleNamespace(kind="wind", severity="warning", title_en="Wind", detail_en="Gusts"),
			SimpleNamespace(kind="twilight", severity="info", title_en="Twilight", detail_en="Dawn"),
			SimpleNamespace(kind="prayer", severity="info", title_en="Fajr", detail_en="Fajr time"),
			SimpleNamespace(kind="earthquake_nearby", severity="critical", title_en="M6.2 Quake", detail_en="Strong"),
			SimpleNamespace(kind="disaster", severity="critical", title_en="GDACS Red Alert", detail_en="Cyclone"),
		]
		# Default: allow critical + allow prayer
		kept = filter_alerts_for_quiet_hours(
			alerts,
			enabled=True,
			start_hm="23:00",
			end_hm="07:00",
			allow_critical=True,
			mute_prayer=False,
			now_dt=datetime(2026, 12, 31, 4, 30),
		)
		self.assertEqual([a.kind for a in kept], ["prayer", "earthquake_nearby", "disaster"])

		# Mute prayer too
		kept2 = filter_alerts_for_quiet_hours(
			alerts,
			enabled=True,
			start_hm="23:00",
			end_hm="07:00",
			allow_critical=True,
			mute_prayer=True,
			now_dt=datetime(2026, 12, 31, 4, 30),
		)
		self.assertEqual([a.kind for a in kept2], ["earthquake_nearby", "disaster"])


class TestV320ShortcutsAndGlobalI18n(unittest.TestCase):
	def test_shift_y_and_shift_q_shortcuts_and_hub_items(self) -> None:
		self.assertEqual(resolve_layer_action(SimpleNamespace(identifiers=("kb(desktop):shift+y",), vkCode=0x59)), "on_this_day")
		self.assertEqual(resolve_layer_action(SimpleNamespace(identifiers=("kb(desktop):y",), vkCode=0x59)), "astronomy_report")
		self.assertEqual(resolve_layer_action(SimpleNamespace(identifiers=("kb(desktop):shift+q",), vkCode=0x51)), "toggle_quiet_hours")
		self.assertEqual(resolve_layer_action(SimpleNamespace(identifiers=("kb(desktop):q",), vkCode=0x51)), "weather_qa")

		by_id = {item.action_id: item for item in build_hub_catalog()}
		self.assertEqual(by_id["on_this_day"].shortcut, "Shift+Y")
		self.assertEqual(by_id["toggle_quiet_hours"].shortcut, "Shift+Q")
		self.assertIn("rerun_first_run_wizard", by_id)

		with tempfile.TemporaryDirectory() as td:
			st = ConfigStore(storage_dir=td)
			st.broadcast_style = "dialogue"
			st.quiet_hours_enabled = True
			st.quiet_hours_start = "22:30"
			st.quiet_hours_end = "06:30"
			st.first_run_completed = True
			self.assertEqual(st.broadcast_style, "dialogue")
			self.assertTrue(st.quiet_hours_enabled)
			self.assertEqual(st.quiet_hours_start, "22:30")
			self.assertEqual(st.quiet_hours_end, "06:30")
			self.assertTrue(st.first_run_completed)

	def test_check_i18n_covers_5_locales_with_zero_placeholder_errors(self) -> None:
		from globalWeatherModels.weather_data import get_translator, resolve_language_code

		results = check_i18n.audit_all_locales()
		for lang in ("ar", "en", "es", "fr", "tr"):
			self.assertIn(lang, results)
			self.assertEqual(results[lang]["format_errors"], [], f"Format errors in {lang}")
		self.assertEqual(results["ar"]["coverage_pct"], 100.0)

		with tempfile.TemporaryDirectory() as td:
			st = ConfigStore(storage_dir=td)
			for code, expected_title in (
				("es", "Modelos Meteorológicos Globales"),
				("fr", "Modèles Météorologiques Mondiaux"),
				("tr", "Küresel Hava Durumu Modelleri"),
			):
				st.report_language = code
				self.assertEqual(st.report_language, code)
				self.assertEqual(resolve_language_code(code), code)
				tr_fn, resolved = get_translator(code)
				self.assertEqual(resolved, code)
				self.assertEqual(tr_fn("Global Weather Models"), expected_title)

		# Verify actual weather speech & HTML reports render in Spanish, French, and Turkish (not English)
		from globalWeatherModels.weather_data import (
			CurrentWeather,
			ForecastReport,
			format_current_speech,
			format_current_speech_with_template,
			format_full_report_html,
		)

		sample_report = ForecastReport(
			location_name="Cairo",
			latitude=30.0444,
			longitude=31.2357,
			model_id="ecmwf_ifs025",
			current=CurrentWeather(
				temperature_c=24.0,
				apparent_temperature_c=23.5,
				humidity_pct=50.0,
				wind_speed_kmh=15.0,
				wind_direction_deg=0.0,
				weather_code=0,
			),
		)
		units = UnitPreferences()
		es_speech = format_current_speech_with_template(sample_report, units, preset="balanced", lang_preference="es")
		fr_speech = format_current_speech_with_template(sample_report, units, preset="balanced", lang_preference="fr")
		tr_speech = format_current_speech_with_template(sample_report, units, preset="balanced", lang_preference="tr")
		self.assertIn("Cielo despejado", es_speech)
		self.assertIn("sensación térmica", es_speech)
		self.assertIn("Ciel dégagé", fr_speech)
		self.assertIn("ressenti", fr_speech)
		self.assertIn("Açık gökyüzü", tr_speech)
		self.assertIn("hissedilen", tr_speech)

		self.assertIn("Temperatura", format_current_speech(sample_report, units, verbosity="brief", lang_preference="es"))
		self.assertIn("Température", format_current_speech(sample_report, units, verbosity="brief", lang_preference="fr"))
		self.assertIn("Sıcaklık", format_current_speech(sample_report, units, verbosity="brief", lang_preference="tr"))

		self.assertIn("Informe de pronóstico meteorológico", format_full_report_html(sample_report, units, lang_preference="es"))
		self.assertIn("Rapport de prévisions météorologiques", format_full_report_html(sample_report, units, lang_preference="fr"))
		self.assertIn("Hava Tahmini Raporu", format_full_report_html(sample_report, units, lang_preference="tr"))

		# Verify voice narrator routes es/fr/tr to native Edge neural voices (not Arabic/English)
		from globalWeatherModels.tts_normalizer import detect_is_arabic
		from globalWeatherModels.tts_providers import EdgeProvider
		from globalWeatherModels.voice_narrator import NeuralVoiceNarrator

		self.assertFalse(detect_is_arabic("القاهرة 24°C", "es"))
		self.assertFalse(detect_is_arabic("القاهرة 24°C", "fr"))
		self.assertFalse(detect_is_arabic("القاهرة 24°C", "tr"))

		narrator = NeuralVoiceNarrator(provider_factory=lambda: EdgeProvider())
		self.assertEqual(narrator.select_voice("Tiempo hoy", "es"), ("es-ES-AlvaroNeural", "es"))
		self.assertEqual(narrator.select_voice("Météo aujourd'hui", "fr"), ("fr-FR-HenriNeural", "fr"))
		self.assertEqual(narrator.select_voice("Bugün hava durumu", "tr"), ("tr-TR-AhmetNeural", "tr"))

		# Verify Gemini TTS automatically falls back from gemini-3.8-flash-tts (HTTP 429) to lite model
		import base64
		import urllib.error
		from globalWeatherModels.gemini_tts import GeminiTTSClient, LITE_MODEL, pcm_to_wav

		seen_models: list[str] = []

		def _fake_gemini_urlopen(req, timeout=45):
			body = json.loads(req.data.decode("utf-8"))
			m = body["model"]
			seen_models.append(m)
			if m != LITE_MODEL:
				raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", hdrs=None, fp=None)  # type: ignore[arg-type]
			wav_b64 = base64.b64encode(pcm_to_wav(b"\x00\x00" * 200)).decode("ascii")
			return _FakeResponse({"outputs": [{"type": "audio", "mime_type": "audio/wav", "data": wav_b64}]})

		from unittest.mock import patch

		gclient = GeminiTTSClient(api_key="test-key", model="gemini-3.8-flash-tts")
		with patch("urllib.request.urlopen", side_effect=_fake_gemini_urlopen):
			wav_out = gclient.synthesize_wav("Hola mundo", voice="Kore")
		self.assertTrue(wav_out.startswith(b"RIFF"))
		self.assertEqual(seen_models, ["gemini-3.8-flash-tts", LITE_MODEL])


if __name__ == "__main__":
	unittest.main()
