# -*- coding: utf-8 -*-
"""Regression and integration tests for Arabic localization of NVDA SettingsPanel, dialogs,
Input Gestures, and pure-Python `nvda.mo` compilation (`gettext.GNUTranslations`).
"""

from __future__ import annotations

import ast
import builtins
import gettext
import inspect
import os
import re
import sys
import types
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
	sys.path.insert(0, ROOT_DIR)
PLUGIN_PARENT = os.path.join(ROOT_DIR, "addon", "globalPlugins")
if PLUGIN_PARENT not in sys.path:
	sys.path.insert(0, PLUGIN_PARENT)

import build_addon  # noqa: E402
from globalWeatherModels import ai_analyst, dialogs, ensemble_analyzer, gemini_tts, weather_data  # noqa: E402
import globalWeatherModels as gwm_pkg  # noqa: E402

_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")


def _extract_translatable_literals(py_filepath: str) -> list[str]:
	with open(py_filepath, "r", encoding="utf-8") as fp:
		tree = ast.parse(fp.read(), filename=py_filepath)
	result: list[str] = []
	for node in ast.walk(tree):
		if (
			isinstance(node, ast.Call)
			and isinstance(node.func, ast.Name)
			and node.func.id in ("_", "N_")
			and node.args
		):
			arg0 = node.args[0]
			if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str) and arg0.value.strip():
				result.append(arg0.value)
	return sorted(set(result))


class TestArabicSettingsPanelAndMoLocalization(unittest.TestCase):
	@classmethod
	def setUpClass(cls) -> None:
		build_addon.compile_all_translations()
		weather_data.clear_translation_cache()

	def test_compiled_arabic_nvda_mo_exists_and_loads_via_gnu_translations(self) -> None:
		mo_path = os.path.join(ROOT_DIR, "addon", "locale", "ar", "LC_MESSAGES", "nvda.mo")
		self.assertTrue(os.path.isfile(mo_path), "addon/locale/ar/LC_MESSAGES/nvda.mo must exist")
		self.assertGreater(os.path.getsize(mo_path), 10_000)

		with open(mo_path, "rb") as fp:
			trans = gettext.GNUTranslations(fp)

		info = trans.info()
		self.assertIn("utf-8", info.get("content-type", "").lower())
		self.assertIn("nplurals=6", info.get("plural-forms", "").replace(" ", "").lower())

		# Every single UI string in dialogs.py and __init__.py MUST return a non-empty Arabic translation
		dialogs_py = os.path.join(PLUGIN_PARENT, "globalWeatherModels", "dialogs.py")
		init_py = os.path.join(PLUGIN_PARENT, "globalWeatherModels", "__init__.py")
		for src_file in (dialogs_py, init_py):
			literals = _extract_translatable_literals(src_file)
			self.assertGreater(len(literals), 20)
			for msgid in literals:
				translated = trans.gettext(msgid)
				self.assertTrue(
					bool(translated and translated.strip()),
					f"Empty translation in nvda.mo for {msgid!r}",
				)
				self.assertNotEqual(
					translated,
					msgid,
					f"Untranslated English string in nvda.mo ({os.path.basename(src_file)}): {msgid!r}",
				)
				self.assertIsNotNone(
					_ARABIC_CHAR_RE.search(translated),
					f"Translation lacks Arabic characters for {msgid!r} -> {translated!r}",
				)

	def test_dialogs_and_plugin_translate_to_arabic_even_when_nvda_core_builtins_underscore_is_english(self) -> None:
		"""Simulates live NVDA runtime where `builtins._` is NVDA Core's catalog (which returns raw English
		for add-on strings) while `languageHandler.getLanguage()` is `'ar'` or `'ar_SA'`.
		"""
		orig_builtin_underscore = getattr(builtins, "_", None)
		had_builtin_underscore = hasattr(builtins, "_")
		orig_has_lh = weather_data.HAS_LANGUAGE_HANDLER
		orig_lh = weather_data.languageHandler

		fake_lh = types.SimpleNamespace(getLanguage=lambda: "ar_SA")
		try:
			# Install NVDA Core's English-passthrough builtins._ trap!
			builtins._ = lambda msg: msg  # type: ignore[attr-defined]
			weather_data.HAS_LANGUAGE_HANDLER = True
			weather_data.languageHandler = fake_lh  # type: ignore[assignment]
			weather_data.clear_translation_cache()

			# 1. Verify SettingsPanel title & GlobalPlugin scriptCategory descriptors evaluate dynamically to Arabic
			title_prop = dialogs._LocalizedTitleProperty("Global Weather Models")
			self.assertEqual(title_prop.__get__(None, object), "راصد نماذج الطقس العالمية")
			self.assertEqual(gwm_pkg.GlobalPlugin.scriptCategory, "راصد نماذج الطقس العالمية")

			# 2. Verify all 5 NVDA Settings tabs & key group labels in dialogs.py return Arabic
			expected_tabs = {
				"General & Units": "عام والوحدات",
				"Sounds, Music & Narrator": "الأصوات والموسيقى والمذيع",
				"Alerts & Morning Briefing": "التنبيهات وموجز الصباح",
				"Gemini AI": "الذكاء الاصطناعي Gemini",
				"Advanced Models": "النماذج المتقدمة",
			}
			for en_key, expected_ar in expected_tabs.items():
				self.assertEqual(dialogs._(en_key), expected_ar)

			# 3. Verify 100% of dialogs.py strings translate to Arabic via `dialogs._()`
			dialogs_py = os.path.join(PLUGIN_PARENT, "globalWeatherModels", "dialogs.py")
			for msgid in _extract_translatable_literals(dialogs_py):
				ar_val = dialogs._(msgid)
				self.assertNotEqual(ar_val, msgid, f"dialogs._({msgid!r}) stayed in English!")
				self.assertIsNotNone(_ARABIC_CHAR_RE.search(ar_val))

			# 4. Verify deferred tuples (NWP models, Gemini voices, Gemini analyst models, Ensemble models)
			for model_id, raw_lbl in weather_data.WEATHER_MODELS:
				ar_model = weather_data.get_model_label(model_id)
				self.assertNotEqual(ar_model, raw_lbl)
				self.assertIsNotNone(_ARABIC_CHAR_RE.search(ar_model))

			for _vid, v_lbl in gemini_tts.GEMINI_PREBUILT_VOICES:
				ar_voice = dialogs._(v_lbl)
				self.assertNotEqual(ar_voice, v_lbl)
				self.assertIsNotNone(_ARABIC_CHAR_RE.search(ar_voice))

			for _mid, m_lbl in ai_analyst.VALID_ANALYST_MODELS:
				ar_analyst_m = dialogs._(m_lbl)
				self.assertNotEqual(ar_analyst_m, m_lbl)
				self.assertIsNotNone(_ARABIC_CHAR_RE.search(ar_analyst_m))

			for _eid, e_lbl_en, _e_lbl_ar in ensemble_analyzer.ENSEMBLE_MODELS:
				ar_ens = dialogs._(e_lbl_en)
				self.assertNotEqual(ar_ens, e_lbl_en)
				self.assertIsNotNone(_ARABIC_CHAR_RE.search(ar_ens))

			# 5. Verify addonHandler.initTranslation() frame injection works directly as primary source
			mo_path = os.path.join(ROOT_DIR, "addon", "locale", "ar", "LC_MESSAGES", "nvda.mo")
			with open(mo_path, "rb") as fp:
				ar_gnu = gettext.GNUTranslations(fp)

			def _mock_init_translation() -> None:
				caller = inspect.currentframe().f_back
				assert caller is not None
				caller.f_globals["_"] = ar_gnu.gettext

			ns: dict = {}
			exec(
				"init_tr()\nCAPTURED = globals().get('_')\n",
				{"init_tr": _mock_init_translation},
				ns,
			)
			# Even if languageHandler temporarily reports English, an explicit addonHandler gettext wins
			fake_lh.getLanguage = lambda: "en"
			weather_data.clear_translation_cache()
			self.assertEqual(
				weather_data.translate_ui("General & Units", addon_gettext=ns["CAPTURED"]),
				"عام والوحدات",
			)

			# And when addon_gettext is None and NVDA UI language is English, English strings return untouched
			self.assertEqual(dialogs._("General & Units"), "General & Units")
		finally:
			if had_builtin_underscore:
				builtins._ = orig_builtin_underscore  # type: ignore[attr-defined]
			elif hasattr(builtins, "_"):
				delattr(builtins, "_")
			weather_data.HAS_LANGUAGE_HANDLER = orig_has_lh
			weather_data.languageHandler = orig_lh
			weather_data.clear_translation_cache()


if __name__ == "__main__":
	unittest.main()
