# -*- coding: utf-8 -*-
"""Weather models definitions, WMO codes, unit/compass conversions, and accessible report formatters."""

from __future__ import annotations

from dataclasses import dataclass, field
import gettext
import html
import locale
import os
from typing import Callable, Dict, List, Optional, Sequence, Tuple

_ADDON_GETTEXT: Optional[Callable[[str], str]] = None
try:
	import addonHandler  # type: ignore
	addonHandler.initTranslation()
	_installed_underscore = globals().get("_")
	if callable(_installed_underscore):
		_ADDON_GETTEXT = _installed_underscore
except Exception:
	_ADDON_GETTEXT = None

try:
	import languageHandler  # type: ignore
	HAS_LANGUAGE_HANDLER = True
except ImportError:
	languageHandler = None  # type: ignore
	HAS_LANGUAGE_HANDLER = False

LOCALE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "locale"))
_MO_CACHE: Dict[str, Optional[gettext.NullTranslations]] = {}


def N_(msg: str) -> str:
	"""No-op deferred translation marker so module-level constants stay untranslated until UI display."""
	return msg

# Built-in Arabic fallback dictionary used whenever compiled .mo files are not yet built
# or when running standalone tests, while full gettext .po/.mo files remain primary.
AR_FALLBACK: Dict[str, str] = {
	"Global Weather Models": "راصد نماذج الطقس العالمية",
	"Best Match (Auto)": "أفضل تطابق تلقائي (Best Match)",
	"ECMWF IFS (European)": "النموذج الأوروبي (ECMWF IFS)",
	"NOAA GFS (American)": "النموذج الأمريكي (NOAA GFS)",
	"DWD ICON (German)": "النموذج الألماني (DWD ICON)",
	"CMC GEM (Canadian)": "النموذج الكندي (CMC GEM)",
	"JMA Seamless (Japanese)": "النموذج الياباني (JMA)",
	"Met Office UKMO (British)": "النموذج البريطاني (Met Office UKMO)",
	# WMO Weather interpretation codes
	"Clear sky": "سماء صافية",
	"Mainly clear": "صافية غالبًا",
	"Partly cloudy": "غائمة جزئيًا",
	"Overcast": "غائمة كليًا",
	"Fog": "ضباب",
	"Depositing rime fog": "ضباب متجمد",
	"Light drizzle": "رذاذ خفيف",
	"Moderate drizzle": "رذاذ معتدل",
	"Dense drizzle": "رذاذ كثيف",
	"Light freezing drizzle": "رذاذ متجمد خفيف",
	"Dense freezing drizzle": "رذاذ متجمد كثيف",
	"Slight rain": "مطر خفيف",
	"Moderate rain": "مطر معتدل",
	"Heavy rain": "مطر غزير",
	"Light freezing rain": "مطر متجمد خفيف",
	"Heavy freezing rain": "مطر متجمد غزير",
	"Slight snow fall": "تساقط ثلوج خفيف",
	"Moderate snow fall": "تساقط ثلوج معتدل",
	"Heavy snow fall": "تساقط ثلوج كثيف",
	"Snow grains": "حبيبات ثلجية",
	"Slight rain showers": "زخات مطر خفيفة",
	"Moderate rain showers": "زخات مطر معتدلة",
	"Violent rain showers": "زخات مطر غزيرة جدًا",
	"Slight snow showers": "زخات ثلجية خفيفة",
	"Heavy snow showers": "زخات ثلجية كثيفة",
	"Thunderstorm": "عاصفة رعدية",
	"Thunderstorm with slight hail": "عاصفة رعدية مع بَرَد خفيف",
	"Thunderstorm with heavy hail": "عاصفة رعدية مع بَرَد كثيف",
	"Unknown weather condition": "حالة جوية غير معروفة",
	# Compass directions
	"North": "شمال",
	"North-Northeast": "شمال شمالي شرقي",
	"Northeast": "شمال شرقي",
	"East-Northeast": "شرق شمالي شرقي",
	"East": "شرق",
	"East-Southeast": "شرق جنوبي شرقي",
	"Southeast": "جنوب شرقي",
	"South-Southeast": "جنوب جنوبي شرقي",
	"South": "جنوب",
	"South-Southwest": "جنوب جنوبي غربي",
	"Southwest": "جنوب غربي",
	"West-Southwest": "غرب جنوبي غربي",
	"West": "غرب",
	"West-Northwest": "غرب شمالي غربي",
	"Northwest": "شمال غربي",
	"North-Northwest": "شمال شمالي غربي",
	"Calm / Variable": "هادئة / متقلبة",
	# Units
	"°C": "°م",
	"°F": "°ف",
	"km/h": "كم/س",
	"m/s": "م/ث",
	"knots": "عقدة",
	"mph": "ميل/س",
	"hPa": "هكتوباسكال",
	"mmHg": "مم زئبق",
	"mm": "مم",
	"inch": "بوصة",
	"km": "كم",
	"m": "م",
	"cm": "سم",
	"N/A": "غير متاح",
	# Report labels
	"Weather Forecast Report": "تقرير حالة الطقس والتنبؤات",
	"Global Weather Models Comparison": "مقارنة نماذج الطقس العالمية",
	"Directional Weather Radar": "رادار الطقس الاتجاهي",
	"Daily Activity Indexes": "مؤشرات الأنشطة اليومية",
	"Earthquake Monitor": "راصد الزلازل",
	"Location": "المنطقة",
	"Coordinates": "الإحداثيات",
	"Elevation": "الارتفاع",
	"Weather Model": "النموذج العددي",
	"Observation Time": "وقت الرصد",
	"Current Weather": "الطقس الحالي",
	"Parameter": "العنصر الجوي",
	"Value": "القيمة",
	"Condition": "الحالة الجوية",
	"Temperature": "درجة الحرارة",
	"Feels Like": "الحرارة المحسوسة",
	"Relative Humidity": "الرطوبة النسبية",
	"Dew Point": "نقطة الندى",
	"Sea-Level Pressure": "الضغط الجوي عند سطح البحر",
	"Wind": "الرياح",
	"Wind Speed": "سرعة الرياح",
	"Wind Gusts": "هبات الرياح",
	"Wind Direction": "اتجاه الرياح",
	"Cloud Cover": "الغطاء السحابي",
	"Precipitation": "الهطول",
	"Rain": "الأمطار",
	"Snowfall": "الثلوج",
	"Visibility": "مدى الرؤية",
	"UV Index": "مؤشر الأشعة فوق البنفسجية",
	"Hourly Forecast": "التنبؤ الساعي",
	"Next {hours} Hours": "خلال الـ {hours} ساعة القادمة",
	"Time": "الوقت",
	"Precip. Prob.": "احتمال الهطول",
	"7-Day Daily Forecast": "التنبؤ اليومي لـ 7 أيام",
	"Date": "التاريخ",
	"Max Temp": "العظمى",
	"Min Temp": "الصغرى",
	"Total Precip.": "مجموع الهطول",
	"Max Wind": "أقصى رياح",
	"Sunrise": "الشروق",
	"Sunset": "الغروب",
	"Max UV": "أقصى أشعة UV",
	"Copy Report to Clipboard": "نسخ التقرير إلى الحافظة",
	"Report copied to clipboard.": "تم نسخ التقرير إلى الحافظة.",
	"Current Conditions Across Models": "مقارنة الطقس الحالي بين النماذج",
	"Model Differences Summary (Max - Min Spread)": "ملخص الفروق بين النماذج (المدى بين الأعلى والأدنى)",
	"Range / Spread": "المدى (الفرق)",
	"Lowest Model": "الأدنى",
	"Highest Model": "الأعلى",
	"7-Day Forecast Comparison Across Models": "مقارنة التنبؤات اليومية لـ 7 أيام بين النماذج",
	"Daily Max / Min Temp": "الحرارة العظمى / الصغرى",
	"Models Compared": "النماذج المقارنة",
	"gusts": "الهبات",
	# Sound effects & Command layer
	"Weather sound effects enabled.": "تم تفعيل الأصوات المرافقة للطقس.",
	"Weather sound effects disabled.": "تم تعطيل الأصوات المرافقة للطقس.",
	"Sunny (Day)": "مشمس / صافٍ نهارًا",
	"Clear Night": "سماء صافية ليلًا",
	"Cloudy": "غائم",
	"Foggy": "ضباب",
	"Rain": "أمطار خفيفة / متوسطة",
	"Heavy Rain": "أمطار غزيرة",
	"Thunderstorm": "عاصفة رعدية",
	"Snow": "ثلوج",
	"Windy": "رياح نشطة / قوية",
	"No saved locations yet. Press NVDA+W then L to search and add a location.": "لا توجد مناطق محفوظة بعد. اضغط NVDA+W ثم L للبحث عن منطقة وإضافتها.",
	"Broadcast Weather Bulletin": "النشرة الجوية الإخبارية المفصلة",
	"7-Day Global Weather Models Outlook": "توقعات النماذج العالمية للحالات المقبلة خلال أسبوع",
	"Weather sound stopped.": "تم إيقاف صوت الطقس.",
	"No weather sound is currently playing.": "لا يوجد صوت طقس قيد التشغيل حاليًا.",
	"Weather layer commands: W or Space or Enter for current weather, B for broadcast weather bulletin, F for 7-day global models outlook, D for detailed report, C to compare models, M to switch model, L to manage locations, Left or Right arrow to switch locations, R to force refresh, S to toggle weather sounds, X to stop playing sound, H for help, Escape to cancel.": "أوامر طبقة الطقس: W أو المسافة أو الإدخال للطقس الحالي، B للنشرة الجوية الإخبارية المفصلة، F لتوقعات النماذج العالمية لأسبوع، D للتقرير التفصيلي، C لمقارنة النماذج، M لتغيير النموذج، L لإدارة المناطق، السهم الأيمن أو الأيسر للتنقل بين المناطق، R للتحديث الفوري، S لتشغيل أو إيقاف أصوات الطقس، X لإيقاف الصوت الجاري، H للمساعدة، وEscape للإلغاء.",
	"Air Quality & Dust Report": "تقرير جودة الهواء والغبار والعواصف الترابية",
	"Marine Weather & Wave Bulletin": "النشرة البحرية وحالة الأمواج",
	"Active Severe Weather & Air Quality Alerts": "التنبيهات والظواهر الجوية القاسية النشطة",
	"Atmospheric Pressure": "الضغط الجوي",
	"Precipitation / Rain": "الأمطار / الهطول",
	"Dust Concentration": "تركيز الغبار",
	"Next 7 days": "الـ 7 أيام القادمة",
	"Weather layer commands: W or Space or Enter for current weather, B for broadcast weather bulletin, F for 7-day global models outlook, A for air quality and dust, O for marine weather, E for severe weather alerts, G for audio curve sonification, D for detailed report, C to compare models, M to switch model, L to manage locations, Left or Right arrow to switch locations, R to force refresh, S to toggle weather sounds, X to stop playing sound, H for help, Escape to cancel.": "أوامر طبقة الطقس: W أو المسافة أو الإدخال للطقس الحالي، B للنشرة الجوية الإخبارية المفصلة، F لتوقعات النماذج العالمية لأسبوع، A لجودة الهواء والغبار، O للنشرة البحرية وحالة الأمواج، E لفحص وعرض التنبيهات الجوية القاسية، G لسماع المنحنيات الجوية صوتيًا، D للتقرير التفصيلي، C لمقارنة النماذج، M لتغيير النموذج، L لإدارة المناطق، السهم الأيمن أو الأيسر للتنقل بين المناطق، R للتحديث الفوري، S لتشغيل أو إيقاف أصوات الطقس، X لإيقاف الصوت الجاري، H للمساعدة، وEscape للإلغاء.",
	"Weather layer commands: W or Space or Enter for current weather, V to listen to broadcast bulletin with human voice, Shift+V for current weather with human voice, P to pause or resume narrator, K to save last audio bulletin as MP3, B for broadcast weather bulletin text, F for 7-day global models outlook, A for air quality and dust, O for marine weather, E for severe weather alerts, G for audio curve sonification, D for detailed report, C to compare models, M to switch model, L to manage locations, Left or Right arrow to switch locations, R to force refresh, S to toggle weather sounds, X to stop narrator and sound, H for help, Escape to cancel.": "أوامر طبقة الطقس: W أو المسافة أو الإدخال للطقس الحالي، V لسماع النشرة الإخبارية بصوت المذيع البشري، Shift+V لسماع الطقس الحالي بصوت المذيع البشري، P لإيقاف أو استئناف المذيع، K لحفظ آخر نشرة صوتية بصيغة MP3، B لعرض نص النشرة الجوية الإخبارية، F لتوقعات النماذج العالمية لأسبوع، A لجودة الهواء والغبار، O للنشرة البحرية وحالة الأمواج، E للتنبيهات الجوية القاسية، G لسماع المنحنيات الجوية صوتيًا، D للتقرير التفصيلي، C لمقارنة النماذج، M لتغيير النموذج، L لإدارة المناطق، السهم الأيمن أو الأيسر للتنقل بين المناطق، R للتحديث الفوري، S لتشغيل أو إيقاف أصوات الطقس، X لإيقاف المذيع والصوت الجاري، H للمساعدة، وEscape للإلغاء.",
	"Neural voice service is currently unavailable; reading with NVDA instead.": "خدمة الصوت البشري غير متاحة حاليًا؛ ستتم القراءة عبر قارئ الشاشة NVDA.",
	"Human voice narrator is disabled in settings; reading with NVDA instead.": "المذيع بالصوت البشري معطّل في الإعدادات؛ ستتم القراءة عبر NVDA.",
	"Narrator paused.": "تم إيقاف المذيع مؤقتًا.",
	"No active weather narration to pause.": "لا توجد قراءة نشطة للمذيع لإيقافها مؤقتًا.",
	"14-Day Ensemble & Probabilistic Forecast": "توقعات المجموعات والاحتمالات لـ 14 يومًا",
	"Run-to-Run Diff & Climate Normals": "تغيرات التحديث الأخير والمعدل المناخي",
	"City Comparison & Travel Weather Planner": "مقارنة المدن وتقرير السفر الجوي",
	"Astronomy, Moon Phase & Night-Sky Report": "تقرير الرصد الفلكي وحالة القمر والسماء الليلية",
	"Historical Weather Archive": "أرشيف الطقس التاريخي",
	"Historical Extreme Weather Records Since 1940": "سجل الحالات التاريخية القياسية منذ 1940",
	"Latest Model Update Changes": "تغيرات التحديث الأخير للنموذج",
	"Weather layer commands: W or Space or Enter for current weather, V to listen to broadcast bulletin with human voice, Shift+V for current weather with human voice, P to pause or resume narrator, K to save last audio bulletin, B for broadcast weather bulletin text, F for 7-day global models outlook, N for 14-day ensemble probabilities, I for latest model run changes and 10-year climate normals, Q to ask Gemini AI about the weather, T for travel planner and multi-city comparison, Y for astronomy moon distance Hijri date and eclipses, U for historical weather archive since 1940 and extreme records, A for air quality and dust, O for marine weather waves and tides, E for severe weather and eclipse alerts, G for audio curve sonification, D for detailed report, C to compare models, M to switch model, L to manage locations, Left or Right arrow to switch locations, R to force refresh, S to toggle weather sounds, X to stop narrator and sound, H for help, Escape to cancel.": "أوامر طبقة الطقس: W أو المسافة أو الإدخال للطقس الحالي، V لسماع النشرة الإخبارية بصوت المذيع البشري، Shift+V لسماع الطقس الحالي بصوت المذيع البشري، P لإيقاف أو استئناف المذيع، K لحفظ آخر نشرة صوتية، B لعرض نص النشرة الجوية الإخبارية، F لتوقعات النماذج العالمية لأسبوع، N لتوقعات المجموعات والاحتمالات لـ 14 يومًا، I لتغيرات التحديث الأخير والمقارنة بالمعدل المناخي العشري، Q لسؤال المساعد الذكي Gemini عن الطقس، T لمقارنة المدن وتقرير السفر، Y للرصد الفلكي وبُعد القمر والتاريخ الهجري والخسوف والكسوف، U لأرشيف الطقس التاريخي منذ 1940 والأرقام القياسية، A لجودة الهواء والغبار، O للنشرة البحرية والأمواج والمد والجزر، E للتنبيهات الجوية القاسية وتنبيهات الخسوف والكسوف، G لسماع المنحنيات الجوية صوتيًا، D للتقرير التفصيلي، C لمقارنة النماذج، M لتغيير النموذج، L لإدارة المناطق، السهم الأيمن أو الأيسر للتنقل بين المناطق، R للتحديث الفوري، S لتشغيل أو إيقاف أصوات الطقس، X لإيقاف المذيع والصوت الجاري، H للمساعدة، وEscape للإلغاء.",
	"Weather layer commands: W or Space or Enter for current weather, V to listen to broadcast bulletin with human voice, Shift+V for current weather with human voice, P to pause or resume narrator, K to save last audio bulletin, B for broadcast weather bulletin text, F for 7-day global models outlook, N for 14-day ensemble probabilities, I for latest model run changes and 10-year climate normals, Q to ask Gemini AI about the weather, T for travel planner and multi-city comparison, Y for astronomy moon phase and night-sky score, A for air quality and dust, O for marine weather, E for severe weather alerts, G for audio curve sonification, D for detailed report, C to compare models, M to switch model, L to manage locations, Left or Right arrow to switch locations, R to force refresh, S to toggle weather sounds, X to stop narrator and sound, H for help, Escape to cancel.": "أوامر طبقة الطقس: W أو المسافة أو الإدخال للطقس الحالي، V لسماع النشرة الإخبارية بصوت المذيع البشري، Shift+V لسماع الطقس الحالي بصوت المذيع البشري، P لإيقاف أو استئناف المذيع، K لحفظ آخر نشرة صوتية، B لعرض نص النشرة الجوية الإخبارية، F لتوقعات النماذج العالمية لأسبوع، N لتوقعات المجموعات والاحتمالات لـ 14 يومًا، I لتغيرات التحديث الأخير والمقارنة بالمعدل المناخي العشري، Q لسؤال المساعد الذكي Gemini عن الطقس، T لمقارنة المدن وتقرير السفر، Y لتقرير الرصد الفلكي وطور القمر والسماء الليلية، A لجودة الهواء والغبار، O للنشرة البحرية وحالة الأمواج، E للتنبيهات الجوية القاسية، G لسماع المنحنيات الجوية صوتيًا، D للتقرير التفصيلي، C لمقارنة النماذج، M لتغيير النموذج، L لإدارة المناطق، السهم الأيمن أو الأيسر للتنقل بين المناطق، R للتحديث الفوري، S لتشغيل أو إيقاف أصوات الطقس، X لإيقاف المذيع والصوت الجاري، H للمساعدة، وEscape للإلغاء.",
}


def _is_arabic_locale_tag(tag: str) -> bool:
	low = (tag or "").strip().lower().replace("-", "_")
	return low == "ar" or low.startswith(("ar_", "arabic"))


def _get_nvda_ui_language_tag() -> str:
	"""Returns NVDA's active UI language tag (e.g. 'ar', 'ar_SA', 'en'), falling back to OS locale."""
	nvda_lang = ""
	if HAS_LANGUAGE_HANDLER and languageHandler is not None:
		try:
			nvda_lang = str(languageHandler.getLanguage() or "").strip()
		except Exception:
			nvda_lang = ""
	if not nvda_lang:
		try:
			nvda_lang = str(locale.getlocale()[0] or "").strip()
		except Exception:
			nvda_lang = "en"
	return nvda_lang or "en"


def _load_local_mo_catalog(lang_tag: str) -> Optional[gettext.NullTranslations]:
	"""Loads and caches `addon/locale/<lang>/LC_MESSAGES/nvda.mo` via stdlib `gettext.GNUTranslations`."""
	norm = (lang_tag or "").strip().replace("-", "_")
	if not norm:
		return None
	if norm in _MO_CACHE:
		return _MO_CACHE[norm]

	candidates: List[str] = [norm]
	if _is_arabic_locale_tag(norm):
		if "ar" not in candidates:
			candidates.append("ar")
	else:
		base = norm.split("_", 1)[0].lower()
		if base and base not in candidates:
			candidates.append(base)

	mo_trans: Optional[gettext.NullTranslations] = None
	if os.path.isdir(LOCALE_DIR):
		for cand in candidates:
			mo_file = os.path.join(LOCALE_DIR, cand, "LC_MESSAGES", "nvda.mo")
			if os.path.isfile(mo_file):
				try:
					with open(mo_file, "rb") as fp:
						mo_trans = gettext.GNUTranslations(fp)
					break
				except Exception:
					mo_trans = None
	_MO_CACHE[norm] = mo_trans
	return mo_trans


def clear_translation_cache() -> None:
	"""Clears cached `.mo` instances (useful when switching UI languages in tests)."""
	_MO_CACHE.clear()


SUPPORTED_REPORT_LANGUAGES: Tuple[str, ...] = ("ar", "en", "es", "fr", "tr")


def resolve_language_code(lang_preference: str = "auto") -> str:
	"""Resolves 'auto' or an explicit code ('ar', 'en', 'es', 'fr', 'tr') into a concrete 2-letter code."""
	pref = (lang_preference or "auto").strip().lower()
	if pref in SUPPORTED_REPORT_LANGUAGES:
		return pref
	nvda_lang = _get_nvda_ui_language_tag()
	if _is_arabic_locale_tag(nvda_lang):
		return "ar"
	base = (nvda_lang or "").strip().replace("-", "_").split("_", 1)[0].lower()
	if base in SUPPORTED_REPORT_LANGUAGES:
		return base
	return "en"


def get_translator(lang_preference: str = "auto") -> Tuple[Callable[[str], str], str]:
	"""Returns a (translate_fn, resolved_lang_code) pair honoring report language settings."""
	lang = resolve_language_code(lang_preference)
	mo_trans = _load_local_mo_catalog(lang)

	def _translate(msg: str) -> str:
		if not msg:
			return msg
		if mo_trans is not None:
			translated = mo_trans.gettext(msg)
			if translated != msg:
				return translated
		if lang == "ar" and msg in AR_FALLBACK:
			return AR_FALLBACK[msg]
		return msg

	return _translate, lang


def translate_ui(msg: str, addon_gettext: Optional[Callable[[str], str]] = None) -> str:
	"""Translates an NVDA UI string using the add-on's own `initTranslation()` catalog + local `nvda.mo`.

	IMPORTANT: Never delegates to `builtins._` because in NVDA `builtins._` is NVDA Core's catalog,
	which lacks add-on messages and would return untranslated English strings.
	"""
	if not msg:
		return msg
	primary = addon_gettext or _ADDON_GETTEXT
	if primary is not None and primary is not translate_ui and primary is not _:
		try:
			res = primary(msg)
			if isinstance(res, str) and res != msg:
				return res
		except Exception:
			pass

	ui_tag = _get_nvda_ui_language_tag()
	mo_trans = _load_local_mo_catalog(ui_tag)
	if mo_trans is not None:
		translated = mo_trans.gettext(msg)
		if translated != msg:
			return translated
	if _is_arabic_locale_tag(ui_tag) and msg in AR_FALLBACK:
		return AR_FALLBACK[msg]
	return msg


def _(msg: str) -> str:
	"""Default UI translation entry point for `weather_data.py`."""
	return translate_ui(msg, _ADDON_GETTEXT)


# Global NWP Models definition (ID -> deferred English msgid key; translated at display time)
WEATHER_MODELS: Tuple[Tuple[str, str], ...] = (
	("best_match", N_("Best Match (Auto)")),
	("ecmwf_ifs025", N_("ECMWF IFS (European)")),
	("gfs_global", N_("NOAA GFS (American)")),
	("icon_global", N_("DWD ICON (German)")),
	("gem_global", N_("CMC GEM (Canadian)")),
	("jma_seamless", N_("JMA Seamless (Japanese)")),
	("ukmo_seamless", N_("Met Office UKMO (British)")),
)

WEATHER_MODEL_MAP: Dict[str, str] = dict(WEATHER_MODELS)

# Complete WMO Weather interpretation codes (WW) — deferred keys translated at display time
WMO_CODES: Dict[int, str] = {
	0: N_("Clear sky"),
	1: N_("Mainly clear"),
	2: N_("Partly cloudy"),
	3: N_("Overcast"),
	45: N_("Fog"),
	48: N_("Depositing rime fog"),
	51: N_("Light drizzle"),
	53: N_("Moderate drizzle"),
	55: N_("Dense drizzle"),
	56: N_("Light freezing drizzle"),
	57: N_("Dense freezing drizzle"),
	61: N_("Slight rain"),
	63: N_("Moderate rain"),
	65: N_("Heavy rain"),
	66: N_("Light freezing rain"),
	67: N_("Heavy freezing rain"),
	71: N_("Slight snow fall"),
	73: N_("Moderate snow fall"),
	75: N_("Heavy snow fall"),
	77: N_("Snow grains"),
	80: N_("Slight rain showers"),
	81: N_("Moderate rain showers"),
	82: N_("Violent rain showers"),
	85: N_("Slight snow showers"),
	86: N_("Heavy snow showers"),
	95: N_("Thunderstorm"),
	96: N_("Thunderstorm with slight hail"),
	99: N_("Thunderstorm with heavy hail"),
}

COMPASS_16: Tuple[str, ...] = (
	N_("North"),
	N_("North-Northeast"),
	N_("Northeast"),
	N_("East-Northeast"),
	N_("East"),
	N_("East-Southeast"),
	N_("Southeast"),
	N_("South-Southeast"),
	N_("South"),
	N_("South-Southwest"),
	N_("Southwest"),
	N_("West-Southwest"),
	N_("West"),
	N_("West-Northwest"),
	N_("Northwest"),
	N_("North-Northwest"),
)


def get_model_label(model_id: str, tr: Optional[Callable[[str], str]] = None) -> str:
	translate = tr or _
	raw = WEATHER_MODEL_MAP.get(model_id, model_id)
	return translate(raw)


def describe_wmo_code(code: Optional[int], tr: Optional[Callable[[str], str]] = None) -> str:
	translate = tr or _
	if code is None:
		return translate("N/A")
	try:
		key = WMO_CODES.get(int(code))
	except (TypeError, ValueError):
		key = None
	if key is None:
		return f"{translate('Unknown weather condition')} ({code})"
	return translate(key)


def degrees_to_compass(
	degrees: Optional[float],
	tr: Optional[Callable[[str], str]] = None,
	include_degrees: bool = True,
) -> str:
	"""Converts meteorological wind direction degrees (0-360) to localized 16-point compass text."""
	translate = tr or _
	if degrees is None:
		return translate("N/A")
	norm = float(degrees) % 360.0
	index = int((norm + 11.25) // 22.5) % 16
	direction_name = translate(COMPASS_16[index])
	if include_degrees:
		return f"{direction_name} ({round(norm)}°)"
	return direction_name


@dataclass
class UnitPreferences:
	"""User-selected measurement units for formatting weather data."""

	temperature: str = "celsius"  # "celsius" | "fahrenheit"
	wind_speed: str = "kmh"  # "kmh" | "ms" | "kn" | "mph"
	pressure: str = "hpa"  # "hpa" | "mmhg"
	precipitation: str = "mm"  # "mm" | "inch"
	hourly_hours: int = 24


def convert_temperature(celsius: Optional[float], unit: str = "celsius") -> Optional[float]:
	if celsius is None:
		return None
	val = float(celsius)
	if unit == "fahrenheit":
		return val * 9.0 / 5.0 + 32.0
	return val


def convert_wind_speed(kmh: Optional[float], unit: str = "kmh") -> Optional[float]:
	if kmh is None:
		return None
	val = float(kmh)
	if unit == "ms":
		return val / 3.6
	if unit == "kn":
		return val / 1.852
	if unit == "mph":
		return val * 0.621371192
	return val


def convert_pressure(hpa: Optional[float], unit: str = "hpa") -> Optional[float]:
	if hpa is None:
		return None
	val = float(hpa)
	if unit == "mmhg":
		return val * 0.75006156
	return val


def convert_precipitation(mm: Optional[float], unit: str = "mm") -> Optional[float]:
	if mm is None:
		return None
	val = float(mm)
	if unit == "inch":
		return val / 25.4
	return val


def format_temp(celsius: Optional[float], units: UnitPreferences, tr: Callable[[str], str]) -> str:
	converted = convert_temperature(celsius, units.temperature)
	if converted is None:
		return tr("N/A")
	sym = tr("°F") if units.temperature == "fahrenheit" else tr("°C")
	return f"{converted:.1f} {sym}"


def format_wind_speed(kmh: Optional[float], units: UnitPreferences, tr: Callable[[str], str]) -> str:
	converted = convert_wind_speed(kmh, units.wind_speed)
	if converted is None:
		return tr("N/A")
	unit_labels = {
		"kmh": tr("km/h"),
		"ms": tr("m/s"),
		"kn": tr("knots"),
		"mph": tr("mph"),
	}
	sym = unit_labels.get(units.wind_speed, tr("km/h"))
	return f"{converted:.1f} {sym}"


def format_pressure(hpa: Optional[float], units: UnitPreferences, tr: Callable[[str], str]) -> str:
	converted = convert_pressure(hpa, units.pressure)
	if converted is None:
		return tr("N/A")
	sym = tr("mmHg") if units.pressure == "mmhg" else tr("hPa")
	return f"{converted:.1f} {sym}"


def format_precip(mm: Optional[float], units: UnitPreferences, tr: Callable[[str], str]) -> str:
	converted = convert_precipitation(mm, units.precipitation)
	if converted is None:
		return tr("N/A")
	if units.precipitation == "inch":
		return f"{converted:.2f} {tr('inch')}"
	return f"{converted:.1f} {tr('mm')}"


def format_visibility(meters: Optional[float], tr: Callable[[str], str]) -> str:
	if meters is None:
		return tr("N/A")
	val = float(meters)
	if val >= 1000.0:
		return f"{val / 1000.0:.1f} {tr('km')}"
	return f"{val:.0f} {tr('m')}"


def format_pct(pct: Optional[float], tr: Callable[[str], str]) -> str:
	if pct is None:
		return tr("N/A")
	return f"{float(pct):.0f}%"


def format_uv(uv: Optional[float], tr: Callable[[str], str]) -> str:
	if uv is None:
		return tr("N/A")
	return f"{float(uv):.1f}"


@dataclass
class CurrentWeather:
	"""Canonical metric snapshot of current surface weather conditions."""

	time: str = ""
	temperature_c: Optional[float] = None
	apparent_temperature_c: Optional[float] = None
	humidity_pct: Optional[float] = None
	dew_point_c: Optional[float] = None
	pressure_msl_hpa: Optional[float] = None
	wind_speed_kmh: Optional[float] = None
	wind_gusts_kmh: Optional[float] = None
	wind_direction_deg: Optional[float] = None
	cloud_cover_pct: Optional[float] = None
	precipitation_mm: Optional[float] = None
	rain_mm: Optional[float] = None
	snowfall_cm: Optional[float] = None
	visibility_m: Optional[float] = None
	uv_index: Optional[float] = None
	weather_code: Optional[int] = None
	is_day: Optional[bool] = None


@dataclass
class HourlyForecastPoint:
	"""Canonical metric snapshot of a single hourly forecast step."""

	time: str = ""
	temperature_c: Optional[float] = None
	apparent_temperature_c: Optional[float] = None
	humidity_pct: Optional[float] = None
	dew_point_c: Optional[float] = None
	precip_prob_pct: Optional[float] = None
	precipitation_mm: Optional[float] = None
	weather_code: Optional[int] = None
	pressure_msl_hpa: Optional[float] = None
	cloud_cover_pct: Optional[float] = None
	visibility_m: Optional[float] = None
	wind_speed_kmh: Optional[float] = None
	wind_gusts_kmh: Optional[float] = None
	wind_direction_deg: Optional[float] = None
	uv_index: Optional[float] = None
	is_day: Optional[bool] = None
	geopotential_height_500hpa: Optional[float] = None
	temperature_850hpa: Optional[float] = None
	cape_jkg: Optional[float] = None


@dataclass
class DailyForecastPoint:
	"""Canonical metric snapshot of a single daily forecast step."""

	date: str = ""
	weather_code: Optional[int] = None
	temp_max_c: Optional[float] = None
	temp_min_c: Optional[float] = None
	apparent_max_c: Optional[float] = None
	apparent_min_c: Optional[float] = None
	precip_sum_mm: Optional[float] = None
	precip_prob_max_pct: Optional[float] = None
	wind_max_kmh: Optional[float] = None
	wind_gusts_max_kmh: Optional[float] = None
	wind_dir_dominant_deg: Optional[float] = None
	sunrise: str = ""
	sunset: str = ""
	uv_index_max: Optional[float] = None


@dataclass
class ForecastReport:
	"""Full normalized weather report for a location and NWP model."""

	location_name: str
	latitude: float
	longitude: float
	model_id: str
	timezone: str = "UTC"
	elevation_m: Optional[float] = None
	fetched_at: str = ""
	current: CurrentWeather = field(default_factory=CurrentWeather)
	hourly: List[HourlyForecastPoint] = field(default_factory=list)
	daily: List[DailyForecastPoint] = field(default_factory=list)
	utc_offset_seconds: Optional[int] = None


@dataclass
class SpatialPressureGrid:
	"""Sea-level pressure values (hPa) at user location and 4 surrounding cardinal points (~4 deg offset)."""

	center_hpa: Optional[float] = None
	north_hpa: Optional[float] = None
	south_hpa: Optional[float] = None
	east_hpa: Optional[float] = None
	west_hpa: Optional[float] = None
	step_degrees: float = 4.0


@dataclass
class SynopticDataset:
	"""Combined temporal (past 12h + future 48h), upper-air (500/850hPa, CAPE), and spatial pressure data."""

	report: ForecastReport
	current_hour_index: int = 0
	spatial_pressure: Optional[SpatialPressureGrid] = None
	has_upper_air: bool = False


@dataclass
class AirQualityHourPoint:
	"""Single hourly air quality, dust, aerosol, UV, and optional pollen record."""

	time: str = ""
	dust_ugm3: Optional[float] = None
	pm10_ugm3: Optional[float] = None
	pm2_5_ugm3: Optional[float] = None
	european_aqi: Optional[int] = None
	us_aqi: Optional[int] = None
	uv_index: Optional[float] = None
	aerosol_optical_depth: Optional[float] = None
	grass_pollen: Optional[float] = None
	olive_pollen: Optional[float] = None
	birch_pollen: Optional[float] = None


@dataclass
class AirQualityReport:
	"""Normalized current and 48-hour air quality and dust report from Open-Meteo."""

	location_name: str
	latitude: float
	longitude: float
	timezone: str = "UTC"
	fetched_at: str = ""
	current: AirQualityHourPoint = field(default_factory=AirQualityHourPoint)
	hourly: List[AirQualityHourPoint] = field(default_factory=list)


@dataclass
class MarineHourPoint:
	"""Single hourly marine wave, tide sea-level height, and sea surface temperature record."""

	time: str = ""
	wave_height_m: Optional[float] = None
	wave_direction_deg: Optional[float] = None
	wave_period_s: Optional[float] = None
	wind_wave_height_m: Optional[float] = None
	swell_wave_height_m: Optional[float] = None
	sea_surface_temp_c: Optional[float] = None
	sea_level_height_msl_m: Optional[float] = None


@dataclass
class MarineDailyPoint:
	"""Single daily marine wave summary record."""

	date: str = ""
	wave_height_max_m: Optional[float] = None
	wave_direction_dominant_deg: Optional[float] = None
	wave_period_max_s: Optional[float] = None
	wind_wave_height_max_m: Optional[float] = None
	swell_wave_height_max_m: Optional[float] = None


@dataclass
class MarineReport:
	"""Normalized current, 48h hourly, and 5-day daily marine weather report."""

	location_name: str
	latitude: float
	longitude: float
	timezone: str = "UTC"
	fetched_at: str = ""
	is_inland: bool = False
	current: MarineHourPoint = field(default_factory=MarineHourPoint)
	hourly: List[MarineHourPoint] = field(default_factory=list)
	daily: List[MarineDailyPoint] = field(default_factory=list)


def _short_time(iso_str: str) -> str:
	if "T" in iso_str:
		date_part, time_part = iso_str.split("T", 1)
		return f"{date_part} {time_part[:5]}"
	return iso_str


def _clock_only(iso_str: str) -> str:
	if "T" in iso_str:
		return iso_str.split("T", 1)[1][:5]
	return iso_str


def format_current_speech(
	report: ForecastReport,
	units: UnitPreferences,
	verbosity: str = "brief",
	lang_preference: str = "auto",
) -> str:
	"""Formats spoken announcement for NVDA+Alt+W in brief or detailed verbosity."""
	tr, lang = get_translator(lang_preference)
	c = report.current
	model_label = get_model_label(report.model_id, tr)
	condition = describe_wmo_code(c.weather_code, tr)
	temp_str = format_temp(c.temperature_c, units, tr)
	feels_str = format_temp(c.apparent_temperature_c, units, tr)
	wind_str = format_wind_speed(c.wind_speed_kmh, units, tr)
	wind_dir_str = degrees_to_compass(c.wind_direction_deg, tr, include_degrees=False)

	if verbosity != "detailed":
		if lang == "ar":
			parts = [
				f"{report.location_name} ({model_label}): {condition}",
				f"الحرارة {temp_str}، المحسوسة {feels_str}",
				f"الرياح {wind_dir_str} بسرعة {wind_str}",
			]
			if c.humidity_pct is not None:
				parts.append(f"الرطوبة {format_pct(c.humidity_pct, tr)}")
			if c.precipitation_mm is not None and c.precipitation_mm > 0:
				parts.append(f"الهطول {format_precip(c.precipitation_mm, units, tr)}")
			return "، ".join(parts) + "."
		if lang == "en":
			parts = [
				f"{report.location_name} ({model_label}): {condition}",
				f"Temperature {temp_str}, feels like {feels_str}",
				f"Wind {wind_dir_str} at {wind_str}",
			]
			if c.humidity_pct is not None:
				parts.append(f"Humidity {format_pct(c.humidity_pct, tr)}")
			if c.precipitation_mm is not None and c.precipitation_mm > 0:
				parts.append(f"Precipitation {format_precip(c.precipitation_mm, units, tr)}")
			return ", ".join(parts) + "."
		parts = [
			f"{report.location_name} ({model_label}): {condition}",
			f"{tr('Temperature')} {temp_str}, {tr('Feels Like')} {feels_str}",
			f"{tr('Wind')} {wind_dir_str} {wind_str}",
		]
		if c.humidity_pct is not None:
			parts.append(f"{tr('Relative Humidity')} {format_pct(c.humidity_pct, tr)}")
		if c.precipitation_mm is not None and c.precipitation_mm > 0:
			parts.append(f"{tr('Precipitation')} {format_precip(c.precipitation_mm, units, tr)}")
		return ", ".join(parts) + "."

	# Detailed spoken mode
	gust_str = format_wind_speed(c.wind_gusts_kmh, units, tr)
	dew_str = format_temp(c.dew_point_c, units, tr)
	press_str = format_pressure(c.pressure_msl_hpa, units, tr)
	cloud_str = format_pct(c.cloud_cover_pct, tr)
	precip_str = format_precip(c.precipitation_mm, units, tr)
	vis_str = format_visibility(c.visibility_m, tr)
	uv_str = format_uv(c.uv_index, tr)
	wind_full_dir = degrees_to_compass(c.wind_direction_deg, tr, include_degrees=True)

	if lang == "ar":
		return (
			f"{report.location_name}، النموذج: {model_label}. "
			f"الحالة الجوية: {condition}. "
			f"درجة الحرارة: {temp_str}، المحسوسة: {feels_str}، نقطة الندى: {dew_str}. "
			f"الرطوبة النسبية: {format_pct(c.humidity_pct, tr)}. "
			f"الضغط الجوي: {press_str}. "
			f"الرياح: {wind_full_dir} بسرعة {wind_str}، والهبات {gust_str}. "
			f"الغطاء السحابي: {cloud_str}، الهطول: {precip_str}. "
			f"مدى الرؤية: {vis_str}، مؤشر الأشعة فوق البنفسجية: {uv_str}."
		)
	if lang == "en":
		return (
			f"{report.location_name}, Model: {model_label}. "
			f"Condition: {condition}. "
			f"Temperature: {temp_str}, Feels like: {feels_str}, Dew point: {dew_str}. "
			f"Relative humidity: {format_pct(c.humidity_pct, tr)}. "
			f"Sea-level pressure: {press_str}. "
			f"Wind: {wind_full_dir} at {wind_str}, gusts {gust_str}. "
			f"Cloud cover: {cloud_str}, Precipitation: {precip_str}. "
			f"Visibility: {vis_str}, UV index: {uv_str}."
		)
	return (
		f"{report.location_name}, {tr('Weather Model')}: {model_label}. "
		f"{tr('Condition')}: {condition}. "
		f"{tr('Temperature')}: {temp_str}, {tr('Feels Like')}: {feels_str}, {tr('Dew Point')}: {dew_str}. "
		f"{tr('Relative Humidity')}: {format_pct(c.humidity_pct, tr)}. "
		f"{tr('Sea-Level Pressure')}: {press_str}. "
		f"{tr('Wind')}: {wind_full_dir} {wind_str}, {tr('gusts')} {gust_str}. "
		f"{tr('Cloud Cover')}: {cloud_str}, {tr('Precipitation')}: {precip_str}. "
		f"{tr('Visibility')}: {vis_str}, {tr('UV Index')}: {uv_str}."
	)


SPEECH_TEMPLATE_PRESETS: Dict[str, Dict[str, str]] = {
	"ultra_brief": {
		"ar": "{city}: {temp}، {condition}.",
		"en": "{city}: {temp}, {condition}.",
		"es": "{city}: {temp}, {condition}.",
		"fr": "{city} : {temp}, {condition}.",
		"tr": "{city}: {temp}, {condition}.",
	},
	"balanced": {
		"ar": "{city} ({model}): {condition}، الحرارة {temp} والمحسوسة {feels_like}، الرياح {wind}، الرطوبة {humidity}.",
		"en": "{city} ({model}): {condition}, {temp} (feels like {feels_like}), wind {wind}, humidity {humidity}.",
		"es": "{city} ({model}): {condition}, {temp} (sensación térmica {feels_like}), viento {wind}, humedad {humidity}.",
		"fr": "{city} ({model}) : {condition}, {temp} (ressenti {feels_like}), vent {wind}, humidité {humidity}.",
		"tr": "{city} ({model}): {condition}, {temp} (hissedilen {feels_like}), rüzgâr {wind}, nem {humidity}.",
	},
	"detailed": {
		"ar": "{city} ({model}): {condition}، الحرارة {temp}، المحسوسة {feels_like}، الرطوبة {humidity}، الرياح {wind}، الضغط {pressure}، الغبار {dust}.",
		"en": "{city} ({model}): {condition}, {temp}, feels like {feels_like}, humidity {humidity}, wind {wind}, pressure {pressure}, dust {dust}.",
		"es": "{city} ({model}): {condition}, {temp}, sensación {feels_like}, humedad {humidity}, viento {wind}, presión {pressure}, polvo {dust}.",
		"fr": "{city} ({model}) : {condition}, {temp}, ressenti {feels_like}, humidité {humidity}, vent {wind}, pression {pressure}, poussière {dust}.",
		"tr": "{city} ({model}): {condition}, {temp}, hissedilen {feels_like}, nem {humidity}, rüzgâr {wind}, basınç {pressure}, toz {dust}.",
	},
	"meteorological": {
		"ar": "{city} | النموذج {model} | {condition} | حرارة {temp} (محسوسة {feels_like}) | ضغط {pressure} | رياح {wind} | رطوبة {humidity} | غبار {dust}.",
		"en": "{city} | {model} | {condition} | T {temp} (FL {feels_like}) | P {pressure} | Wind {wind} | RH {humidity} | Dust {dust}.",
		"es": "{city} | {model} | {condition} | T {temp} (ST {feels_like}) | P {pressure} | Viento {wind} | HR {humidity} | Polvo {dust}.",
		"fr": "{city} | {model} | {condition} | T {temp} (R {feels_like}) | P {pressure} | Vent {wind} | HR {humidity} | Poussière {dust}.",
		"tr": "{city} | {model} | {condition} | S {temp} (H {feels_like}) | B {pressure} | Rüzgâr {wind} | Nem {humidity} | Toz {dust}.",
	},
}


class _SafeTemplateDict(dict):
	def __missing__(self, key: str) -> str:
		return "{" + key + "}"


def format_current_speech_with_template(
	report: ForecastReport,
	units: UnitPreferences,
	preset: str = "balanced",
	custom_template: str = "",
	lang_preference: str = "auto",
	dust_ugm3: Optional[float] = None,
) -> str:
	"""Formats quick-speech weather using a preset (`ultra_brief`/`balanced`/`detailed`/`meteorological`/`custom`)."""
	tr, lang = get_translator(lang_preference)
	c = report.current
	model_label = get_model_label(report.model_id, tr)
	condition = describe_wmo_code(c.weather_code, tr)
	temp_str = format_temp(c.temperature_c, units, tr)
	feels_str = format_temp(c.apparent_temperature_c, units, tr)
	wind_dir_str = degrees_to_compass(c.wind_direction_deg, tr, include_degrees=False)
	wind_str = f"{wind_dir_str} {format_wind_speed(c.wind_speed_kmh, units, tr)}"
	hum_str = format_pct(c.humidity_pct, tr)
	press_str = format_pressure(c.pressure_msl_hpa, units, tr)
	dust_str = (
		f"{dust_ugm3:.0f} {'ميكروغرام/م³' if lang == 'ar' else 'µg/m³'}"
		if dust_ugm3 is not None
		else tr("N/A")
	)

	tokens = _SafeTemplateDict(
		city=report.location_name,
		condition=condition,
		temp=temp_str,
		feels_like=feels_str,
		humidity=hum_str,
		wind=wind_str,
		pressure=press_str,
		dust=dust_str,
		model=model_label,
	)

	p = (preset or "balanced").strip().lower()
	if p == "custom" and (custom_template or "").strip():
		tpl = custom_template.strip()
	else:
		if p == "brief":
			p = "ultra_brief"
		pair = SPEECH_TEMPLATE_PRESETS.get(p) or SPEECH_TEMPLATE_PRESETS["balanced"]
		tpl = pair.get(lang) or pair["en"]

	try:
		return tpl.format_map(tokens)
	except Exception:
		return format_current_speech(report, units, verbosity="brief", lang_preference=lang_preference)


def format_compact_braille(
	report: ForecastReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	"""Generates a dense, short weather line optimized for refreshable Braille displays.

	Example AR: `القاهرة 24° صافي ر:15 ض:1016`
	Example EN: `Cairo 24° Clear W:15 P:1016`
	"""
	tr, lang = get_translator(lang_preference)
	c = report.current
	city = (report.location_name or "").split(",")[0].strip()
	t_val = convert_temperature(c.temperature_c, units.temperature)
	t_txt = f"{round(t_val)}°" if t_val is not None else "--°"
	cond = describe_wmo_code(c.weather_code, tr)
	w_val = convert_wind_speed(c.wind_speed_kmh, units.wind_speed)
	w_txt = f"{round(w_val)}" if w_val is not None else "-"
	p_val = convert_pressure(c.pressure_msl_hpa, units.pressure)
	p_txt = f"{round(p_val)}" if p_val is not None else "-"

	if lang == "ar":
		return f"{city} {t_txt} {cond} ر:{w_txt} ض:{p_txt}"
	return f"{city} {t_txt} {cond} W:{w_txt} P:{p_txt}"


def format_full_report_text(
	report: ForecastReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
	activity_section_text: Optional[str] = None,
) -> str:
	"""Plain-text version of the full forecast report for clipboard copying."""
	tr, _lang = get_translator(lang_preference)
	c = report.current
	model_label = get_model_label(report.model_id, tr)
	lines: List[str] = [
		f"=== {tr('Weather Forecast Report')}: {report.location_name} ===",
		f"{tr('Weather Model')}: {model_label}",
		f"{tr('Coordinates')}: {report.latitude:.4f}, {report.longitude:.4f}",
		f"{tr('Observation Time')}: {_short_time(c.time or report.fetched_at)} ({report.timezone})",
		"",
		f"--- {tr('Current Weather')} ---",
		f"{tr('Condition')}: {describe_wmo_code(c.weather_code, tr)}",
		f"{tr('Temperature')}: {format_temp(c.temperature_c, units, tr)}",
		f"{tr('Feels Like')}: {format_temp(c.apparent_temperature_c, units, tr)}",
		f"{tr('Relative Humidity')}: {format_pct(c.humidity_pct, tr)}",
		f"{tr('Dew Point')}: {format_temp(c.dew_point_c, units, tr)}",
		f"{tr('Sea-Level Pressure')}: {format_pressure(c.pressure_msl_hpa, units, tr)}",
		f"{tr('Wind Speed')}: {format_wind_speed(c.wind_speed_kmh, units, tr)}",
		f"{tr('Wind Gusts')}: {format_wind_speed(c.wind_gusts_kmh, units, tr)}",
		f"{tr('Wind Direction')}: {degrees_to_compass(c.wind_direction_deg, tr)}",
		f"{tr('Cloud Cover')}: {format_pct(c.cloud_cover_pct, tr)}",
		f"{tr('Precipitation')}: {format_precip(c.precipitation_mm, units, tr)}",
		f"{tr('Visibility')}: {format_visibility(c.visibility_m, tr)}",
		f"{tr('UV Index')}: {format_uv(c.uv_index, tr)}",
		"",
		f"--- {tr('Hourly Forecast')} ({tr('Next {hours} Hours').format(hours=units.hourly_hours)}) ---",
	]
	for h in report.hourly[: units.hourly_hours]:
		lines.append(
			f"{_short_time(h.time)} | {describe_wmo_code(h.weather_code, tr)} | "
			f"{format_temp(h.temperature_c, units, tr)} | "
			f"{tr('Precip. Prob.')}: {format_pct(h.precip_prob_pct, tr)} ({format_precip(h.precipitation_mm, units, tr)}) | "
			f"{tr('Wind')}: {format_wind_speed(h.wind_speed_kmh, units, tr)} {degrees_to_compass(h.wind_direction_deg, tr, False)}"
		)
	lines.append("")
	lines.append(f"--- {tr('7-Day Daily Forecast')} ---")
	for d in report.daily[:7]:
		lines.append(
			f"{d.date} | {describe_wmo_code(d.weather_code, tr)} | "
			f"{tr('Max Temp')}: {format_temp(d.temp_max_c, units, tr)} | "
			f"{tr('Min Temp')}: {format_temp(d.temp_min_c, units, tr)} | "
			f"{tr('Total Precip.')}: {format_precip(d.precip_sum_mm, units, tr)} ({format_pct(d.precip_prob_max_pct, tr)}) | "
			f"{tr('Max Wind')}: {format_wind_speed(d.wind_max_kmh, units, tr)} | "
			f"{tr('Sunrise')}: {_clock_only(d.sunrise)} | {tr('Sunset')}: {_clock_only(d.sunset)}"
		)
	if activity_section_text:
		lines.append("")
		lines.append(activity_section_text)
	return "\n".join(lines)


def _build_copy_script_and_button(plain_text: str, tr: Callable[[str], str]) -> str:
	escaped_text = html.escape(plain_text)
	btn_label = html.escape(tr("Copy Report to Clipboard"))
	copied_msg = html.escape(tr("Report copied to clipboard."))
	return (
		'<div style="margin: 0.75em 0;">'
		f'<button type="button" id="gwm-copy-btn" onclick="'
		"var ta=document.getElementById('gwm-plain-report');"
		"ta.style.display='block';ta.select();"
		"try{document.execCommand('copy');}catch(e){}"
		"if(navigator.clipboard){try{navigator.clipboard.writeText(ta.value);}catch(e){}}"
		"ta.style.display='none';"
		"var st=document.getElementById('gwm-copy-status');"
		f"st.innerText='{copied_msg}';"
		f'">{btn_label}</button>'
		'<span id="gwm-copy-status" role="status" aria-live="polite" style="margin-inline-start:0.75em;"></span>'
		f'<textarea id="gwm-plain-report" aria-hidden="true" style="display:none;">{escaped_text}</textarea>'
		"</div>"
	)


def format_full_report_html(
	report: ForecastReport,
	units: UnitPreferences,
	lang_preference: str = "auto",
	activity_section_text: Optional[str] = None,
	activity_section_html: Optional[str] = None,
) -> str:
	"""Generates clean semantic HTML report optimized for NVDA Browse Mode navigation (H, T, Ctrl+Alt+Arrows)."""
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	c = report.current
	model_label = get_model_label(report.model_id, tr)
	plain_text = format_full_report_text(report, units, lang_preference, activity_section_text=activity_section_text)

	e = html.escape
	elev_item = (
		f"<li><strong>{e(tr('Elevation'))}:</strong> {report.elevation_m:.0f} {e(tr('m'))}</li>"
		if report.elevation_m is not None
		else ""
	)
	snow_val = f"{c.snowfall_cm:.1f} {tr('cm')}" if c.snowfall_cm is not None else tr("N/A")

	current_rows = [
		(tr("Condition"), describe_wmo_code(c.weather_code, tr)),
		(tr("Temperature"), format_temp(c.temperature_c, units, tr)),
		(tr("Feels Like"), format_temp(c.apparent_temperature_c, units, tr)),
		(tr("Relative Humidity"), format_pct(c.humidity_pct, tr)),
		(tr("Dew Point"), format_temp(c.dew_point_c, units, tr)),
		(tr("Sea-Level Pressure"), format_pressure(c.pressure_msl_hpa, units, tr)),
		(tr("Wind Speed"), format_wind_speed(c.wind_speed_kmh, units, tr)),
		(tr("Wind Gusts"), format_wind_speed(c.wind_gusts_kmh, units, tr)),
		(tr("Wind Direction"), degrees_to_compass(c.wind_direction_deg, tr)),
		(tr("Cloud Cover"), format_pct(c.cloud_cover_pct, tr)),
		(tr("Precipitation"), format_precip(c.precipitation_mm, units, tr)),
		(tr("Rain"), format_precip(c.rain_mm, units, tr)),
		(tr("Snowfall"), snow_val),
		(tr("Visibility"), format_visibility(c.visibility_m, tr)),
		(tr("UV Index"), format_uv(c.uv_index, tr)),
	]
	current_trs = "".join(
		f"<tr><th scope=\"row\">{e(label)}</th><td>{e(val)}</td></tr>" for label, val in current_rows
	)

	hourly_trs_list: List[str] = []
	for h in report.hourly[: units.hourly_hours]:
		wind_cell = (
			f"{format_wind_speed(h.wind_speed_kmh, units, tr)} "
			f"({degrees_to_compass(h.wind_direction_deg, tr, include_degrees=False)}, "
			f"{tr('gusts')}: {format_wind_speed(h.wind_gusts_kmh, units, tr)})"
		)
		hourly_trs_list.append(
			"<tr>"
			f"<th scope=\"row\">{e(_short_time(h.time))}</th>"
			f"<td>{e(describe_wmo_code(h.weather_code, tr))}</td>"
			f"<td>{e(format_temp(h.temperature_c, units, tr))}</td>"
			f"<td>{e(format_temp(h.apparent_temperature_c, units, tr))}</td>"
			f"<td>{e(format_pct(h.precip_prob_pct, tr))}</td>"
			f"<td>{e(format_precip(h.precipitation_mm, units, tr))}</td>"
			f"<td>{e(wind_cell)}</td>"
			f"<td>{e(format_pressure(h.pressure_msl_hpa, units, tr))}</td>"
			f"<td>{e(format_pct(h.cloud_cover_pct, tr))}</td>"
			f"<td>{e(format_visibility(h.visibility_m, tr))}</td>"
			f"<td>{e(format_uv(h.uv_index, tr))}</td>"
			"</tr>"
		)
	hourly_trs = "".join(hourly_trs_list)

	daily_trs_list: List[str] = []
	for d in report.daily[:7]:
		wind_daily = (
			f"{format_wind_speed(d.wind_max_kmh, units, tr)} "
			f"({degrees_to_compass(d.wind_dir_dominant_deg, tr, include_degrees=False)})"
		)
		daily_trs_list.append(
			"<tr>"
			f"<th scope=\"row\">{e(d.date)}</th>"
			f"<td>{e(describe_wmo_code(d.weather_code, tr))}</td>"
			f"<td>{e(format_temp(d.temp_max_c, units, tr))}</td>"
			f"<td>{e(format_temp(d.temp_min_c, units, tr))}</td>"
			f"<td>{e(format_precip(d.precip_sum_mm, units, tr))}</td>"
			f"<td>{e(format_pct(d.precip_prob_max_pct, tr))}</td>"
			f"<td>{e(wind_daily)}</td>"
			f"<td>{e(_clock_only(d.sunrise))}</td>"
			f"<td>{e(_clock_only(d.sunset))}</td>"
			f"<td>{e(format_uv(d.uv_index_max, tr))}</td>"
			"</tr>"
		)
	daily_trs = "".join(daily_trs_list)

	hourly_heading = f"{tr('Hourly Forecast')} - {tr('Next {hours} Hours').format(hours=units.hourly_hours)}"

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(tr('Weather Forecast Report'))} - {e(report.location_name)}</title></head><body>"
		f"<h1>{e(tr('Weather Forecast Report'))}: {e(report.location_name)}</h1>"
		"<ul>"
		f"<li><strong>{e(tr('Weather Model'))}:</strong> {e(model_label)}</li>"
		f"<li><strong>{e(tr('Coordinates'))}:</strong> {report.latitude:.4f}, {report.longitude:.4f}</li>"
		f"{elev_item}"
		f"<li><strong>{e(tr('Observation Time'))}:</strong> {e(_short_time(c.time or report.fetched_at))} ({e(report.timezone)})</li>"
		"</ul>"
		f"{_build_copy_script_and_button(plain_text, tr)}"
		f"<h2>{e(tr('Current Weather'))}</h2>"
		f"<table border=\"1\"><caption>{e(tr('Current Weather'))} - {e(model_label)}</caption>"
		f"<thead><tr><th scope=\"col\">{e(tr('Parameter'))}</th><th scope=\"col\">{e(tr('Value'))}</th></tr></thead>"
		f"<tbody>{current_trs}</tbody></table>"
		f"<h2>{e(hourly_heading)}</h2>"
		f"<table border=\"1\"><caption>{e(hourly_heading)}</caption>"
		"<thead><tr>"
		f"<th scope=\"col\">{e(tr('Time'))}</th>"
		f"<th scope=\"col\">{e(tr('Condition'))}</th>"
		f"<th scope=\"col\">{e(tr('Temperature'))}</th>"
		f"<th scope=\"col\">{e(tr('Feels Like'))}</th>"
		f"<th scope=\"col\">{e(tr('Precip. Prob.'))}</th>"
		f"<th scope=\"col\">{e(tr('Precipitation'))}</th>"
		f"<th scope=\"col\">{e(tr('Wind'))}</th>"
		f"<th scope=\"col\">{e(tr('Sea-Level Pressure'))}</th>"
		f"<th scope=\"col\">{e(tr('Cloud Cover'))}</th>"
		f"<th scope=\"col\">{e(tr('Visibility'))}</th>"
		f"<th scope=\"col\">{e(tr('UV Index'))}</th>"
		f"</tr></thead><tbody>{hourly_trs}</tbody></table>"
		f"<h2>{e(tr('7-Day Daily Forecast'))}</h2>"
		f"<table border=\"1\"><caption>{e(tr('7-Day Daily Forecast'))}</caption>"
		"<thead><tr>"
		f"<th scope=\"col\">{e(tr('Date'))}</th>"
		f"<th scope=\"col\">{e(tr('Condition'))}</th>"
		f"<th scope=\"col\">{e(tr('Max Temp'))}</th>"
		f"<th scope=\"col\">{e(tr('Min Temp'))}</th>"
		f"<th scope=\"col\">{e(tr('Total Precip.'))}</th>"
		f"<th scope=\"col\">{e(tr('Precip. Prob.'))}</th>"
		f"<th scope=\"col\">{e(tr('Max Wind'))}</th>"
		f"<th scope=\"col\">{e(tr('Sunrise'))}</th>"
		f"<th scope=\"col\">{e(tr('Sunset'))}</th>"
		f"<th scope=\"col\">{e(tr('Max UV'))}</th>"
		f"</tr></thead><tbody>{daily_trs}</tbody></table>"
		f"{activity_section_html or ''}"
		"</body></html>"
	)


def _compute_spread(
	values_by_model: Sequence[Tuple[str, Optional[float]]],
	converter: Callable[[Optional[float]], Optional[float]],
	unit_symbol: str,
	decimals: int,
	tr: Callable[[str], str],
) -> Tuple[str, str, str]:
	"""Returns (spread_str, lowest_str, highest_str) across available models."""
	converted_pairs: List[Tuple[str, float]] = []
	for model_label, raw_val in values_by_model:
		conv = converter(raw_val)
		if conv is not None:
			converted_pairs.append((model_label, float(conv)))
	if len(converted_pairs) < 2:
		na = tr("N/A")
		return na, na, na
	lowest = min(converted_pairs, key=lambda item: item[1])
	highest = max(converted_pairs, key=lambda item: item[1])
	diff = highest[1] - lowest[1]
	fmt = f"{{:.{decimals}f}}"
	return (
		f"{fmt.format(diff)} {unit_symbol}",
		f"{lowest[0]} ({fmt.format(lowest[1])} {unit_symbol})",
		f"{highest[0]} ({fmt.format(highest[1])} {unit_symbol})",
	)


def format_comparison_text(
	reports: Sequence[ForecastReport],
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	"""Plain-text version of multi-model weather comparison for clipboard copying."""
	if not reports:
		return ""
	tr, _lang = get_translator(lang_preference)
	first = reports[0]
	model_names = [get_model_label(r.model_id, tr) for r in reports]
	lines: List[str] = [
		f"=== {tr('Global Weather Models Comparison')}: {first.location_name} ===",
		f"{tr('Coordinates')}: {first.latitude:.4f}, {first.longitude:.4f}",
		f"{tr('Models Compared')}: {', '.join(model_names)}",
		"",
		f"--- {tr('Current Conditions Across Models')} ---",
	]
	for r in reports:
		c = r.current
		lines.append(
			f"{get_model_label(r.model_id, tr)}: {describe_wmo_code(c.weather_code, tr)} | "
			f"{tr('Temperature')}: {format_temp(c.temperature_c, units, tr)} | "
			f"{tr('Precipitation')}: {format_precip(c.precipitation_mm, units, tr)} | "
			f"{tr('Wind')}: {format_wind_speed(c.wind_speed_kmh, units, tr)} {degrees_to_compass(c.wind_direction_deg, tr, False)} | "
			f"{tr('Sea-Level Pressure')}: {format_pressure(c.pressure_msl_hpa, units, tr)}"
		)

	lines.append("")
	lines.append(f"--- {tr('Model Differences Summary (Max - Min Spread)')} ---")
	temp_sym = tr("°F") if units.temperature == "fahrenheit" else tr("°C")
	wind_syms = {"kmh": tr("km/h"), "ms": tr("m/s"), "kn": tr("knots"), "mph": tr("mph")}
	wind_sym = wind_syms.get(units.wind_speed, tr("km/h"))
	press_sym = tr("mmHg") if units.pressure == "mmhg" else tr("hPa")
	precip_sym = tr("inch") if units.precipitation == "inch" else tr("mm")
	precip_dec = 2 if units.precipitation == "inch" else 1

	spread_specs = [
		(
			tr("Temperature"),
			[(get_model_label(r.model_id, tr), r.current.temperature_c) for r in reports],
			lambda v: convert_temperature(v, units.temperature),
			temp_sym,
			1,
		),
		(
			tr("Precipitation"),
			[(get_model_label(r.model_id, tr), r.current.precipitation_mm) for r in reports],
			lambda v: convert_precipitation(v, units.precipitation),
			precip_sym,
			precip_dec,
		),
		(
			tr("Wind Speed"),
			[(get_model_label(r.model_id, tr), r.current.wind_speed_kmh) for r in reports],
			lambda v: convert_wind_speed(v, units.wind_speed),
			wind_sym,
			1,
		),
		(
			tr("Sea-Level Pressure"),
			[(get_model_label(r.model_id, tr), r.current.pressure_msl_hpa) for r in reports],
			lambda v: convert_pressure(v, units.pressure),
			press_sym,
			1,
		),
	]
	for label, pairs, conv_fn, sym, dec in spread_specs:
		spread_s, low_s, high_s = _compute_spread(pairs, conv_fn, sym, dec, tr)
		lines.append(f"{label}: {tr('Range / Spread')} = {spread_s} | {tr('Lowest Model')}: {low_s} | {tr('Highest Model')}: {high_s}")

	return "\n".join(lines)


def format_comparison_html(
	reports: Sequence[ForecastReport],
	units: UnitPreferences,
	lang_preference: str = "auto",
) -> str:
	"""Generates accessible semantic HTML comparing multiple NWP models side-by-side with spread statistics."""
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	if not reports:
		return f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><body><p>{e(tr('N/A'))}</p></body></html>"

	first = reports[0]
	plain_text = format_comparison_text(reports, units, lang_preference)
	model_labels = [get_model_label(r.model_id, tr) for r in reports]
	model_headers = "".join(f"<th scope=\"col\">{e(lbl)}</th>" for lbl in model_labels)

	temp_sym = tr("°F") if units.temperature == "fahrenheit" else tr("°C")
	wind_syms = {"kmh": tr("km/h"), "ms": tr("m/s"), "kn": tr("knots"), "mph": tr("mph")}
	wind_sym = wind_syms.get(units.wind_speed, tr("km/h"))
	press_sym = tr("mmHg") if units.pressure == "mmhg" else tr("hPa")
	precip_sym = tr("inch") if units.precipitation == "inch" else tr("mm")
	precip_dec = 2 if units.precipitation == "inch" else 1

	# 1. Spread summary table
	spread_rows_data = [
		(
			tr("Temperature"),
			[(get_model_label(r.model_id, tr), r.current.temperature_c) for r in reports],
			lambda v: convert_temperature(v, units.temperature),
			temp_sym,
			1,
		),
		(
			tr("Precipitation"),
			[(get_model_label(r.model_id, tr), r.current.precipitation_mm) for r in reports],
			lambda v: convert_precipitation(v, units.precipitation),
			precip_sym,
			precip_dec,
		),
		(
			tr("Wind Speed"),
			[(get_model_label(r.model_id, tr), r.current.wind_speed_kmh) for r in reports],
			lambda v: convert_wind_speed(v, units.wind_speed),
			wind_sym,
			1,
		),
		(
			tr("Sea-Level Pressure"),
			[(get_model_label(r.model_id, tr), r.current.pressure_msl_hpa) for r in reports],
			lambda v: convert_pressure(v, units.pressure),
			press_sym,
			1,
		),
	]
	spread_trs_list: List[str] = []
	for param_label, pairs, conv_fn, sym, dec in spread_rows_data:
		spread_s, low_s, high_s = _compute_spread(pairs, conv_fn, sym, dec, tr)
		spread_trs_list.append(
			"<tr>"
			f"<th scope=\"row\">{e(param_label)}</th>"
			f"<td>{e(spread_s)}</td>"
			f"<td>{e(low_s)}</td>"
			f"<td>{e(high_s)}</td>"
			"</tr>"
		)
	spread_trs = "".join(spread_trs_list)

	# 2. Side-by-side current weather table
	current_metric_extractors: List[Tuple[str, Callable[[CurrentWeather], str]]] = [
		(tr("Condition"), lambda c: describe_wmo_code(c.weather_code, tr)),
		(tr("Temperature"), lambda c: format_temp(c.temperature_c, units, tr)),
		(tr("Feels Like"), lambda c: format_temp(c.apparent_temperature_c, units, tr)),
		(tr("Precipitation"), lambda c: format_precip(c.precipitation_mm, units, tr)),
		(tr("Wind Speed"), lambda c: format_wind_speed(c.wind_speed_kmh, units, tr)),
		(tr("Wind Gusts"), lambda c: format_wind_speed(c.wind_gusts_kmh, units, tr)),
		(tr("Wind Direction"), lambda c: degrees_to_compass(c.wind_direction_deg, tr)),
		(tr("Sea-Level Pressure"), lambda c: format_pressure(c.pressure_msl_hpa, units, tr)),
		(tr("Relative Humidity"), lambda c: format_pct(c.humidity_pct, tr)),
		(tr("Dew Point"), lambda c: format_temp(c.dew_point_c, units, tr)),
		(tr("Cloud Cover"), lambda c: format_pct(c.cloud_cover_pct, tr)),
		(tr("Visibility"), lambda c: format_visibility(c.visibility_m, tr)),
	]
	current_comp_trs: List[str] = []
	for row_title, extractor in current_metric_extractors:
		cells = "".join(f"<td>{e(extractor(r.current))}</td>" for r in reports)
		current_comp_trs.append(f"<tr><th scope=\"row\">{e(row_title)}</th>{cells}</tr>")

	# 3. 7-Day Daily Comparison table across all models (Temp Max/Min, Precip, Wind, Pressure/Condition + Spread)
	all_dates: List[str] = []
	for r in reports:
		for d in r.daily[:7]:
			if d.date and d.date not in all_dates:
				all_dates.append(d.date)

	daily_by_model: List[Dict[str, DailyForecastPoint]] = [
		{d.date: d for d in r.daily} for r in reports
	]

	daily_comp_trs: List[str] = []
	for date_str in all_dates[:7]:
		cells_list: List[str] = []
		max_temps: List[Tuple[str, Optional[float]]] = []
		precip_sums: List[Tuple[str, Optional[float]]] = []
		wind_maxes: List[Tuple[str, Optional[float]]] = []

		for idx, r in enumerate(reports):
			lbl = model_labels[idx]
			dp = daily_by_model[idx].get(date_str)
			if dp is None:
				cells_list.append(f"<td>{e(tr('N/A'))}</td>")
				continue
			max_temps.append((lbl, dp.temp_max_c))
			precip_sums.append((lbl, dp.precip_sum_mm))
			wind_maxes.append((lbl, dp.wind_max_kmh))
			summary_cell = (
				f"{describe_wmo_code(dp.weather_code, tr)} | "
				f"{format_temp(dp.temp_max_c, units, tr)} / {format_temp(dp.temp_min_c, units, tr)} | "
				f"{tr('Precipitation')}: {format_precip(dp.precip_sum_mm, units, tr)} | "
				f"{tr('Wind')}: {format_wind_speed(dp.wind_max_kmh, units, tr)}"
			)
			cells_list.append(f"<td>{e(summary_cell)}</td>")

		t_spread, _, _ = _compute_spread(
			max_temps, lambda v: convert_temperature(v, units.temperature), temp_sym, 1, tr
		)
		p_spread, _, _ = _compute_spread(
			precip_sums, lambda v: convert_precipitation(v, units.precipitation), precip_sym, precip_dec, tr
		)
		w_spread, _, _ = _compute_spread(
			wind_maxes, lambda v: convert_wind_speed(v, units.wind_speed), wind_sym, 1, tr
		)
		spread_cell = f"ΔT: {t_spread} | ΔP: {p_spread} | ΔW: {w_spread}"
		daily_comp_trs.append(
			f"<tr><th scope=\"row\">{e(date_str)}</th>{''.join(cells_list)}<td>{e(spread_cell)}</td></tr>"
		)

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(tr('Global Weather Models Comparison'))} - {e(first.location_name)}</title></head><body>"
		f"<h1>{e(tr('Global Weather Models Comparison'))}: {e(first.location_name)}</h1>"
		"<ul>"
		f"<li><strong>{e(tr('Location'))}:</strong> {e(first.location_name)} ({first.latitude:.4f}, {first.longitude:.4f})</li>"
		f"<li><strong>{e(tr('Models Compared'))}:</strong> {e(', '.join(model_labels))}</li>"
		"</ul>"
		f"{_build_copy_script_and_button(plain_text, tr)}"
		f"<h2>{e(tr('Model Differences Summary (Max - Min Spread)'))}</h2>"
		f"<table border=\"1\"><caption>{e(tr('Model Differences Summary (Max - Min Spread)'))}</caption>"
		"<thead><tr>"
		f"<th scope=\"col\">{e(tr('Parameter'))}</th>"
		f"<th scope=\"col\">{e(tr('Range / Spread'))}</th>"
		f"<th scope=\"col\">{e(tr('Lowest Model'))}</th>"
		f"<th scope=\"col\">{e(tr('Highest Model'))}</th>"
		f"</tr></thead><tbody>{spread_trs}</tbody></table>"
		f"<h2>{e(tr('Current Conditions Across Models'))}</h2>"
		f"<table border=\"1\"><caption>{e(tr('Current Conditions Across Models'))}</caption>"
		f"<thead><tr><th scope=\"col\">{e(tr('Parameter'))}</th>{model_headers}</tr></thead>"
		f"<tbody>{''.join(current_comp_trs)}</tbody></table>"
		f"<h2>{e(tr('7-Day Forecast Comparison Across Models'))}</h2>"
		f"<table border=\"1\"><caption>{e(tr('7-Day Forecast Comparison Across Models'))}</caption>"
		f"<thead><tr><th scope=\"col\">{e(tr('Date'))}</th>{model_headers}<th scope=\"col\">{e(tr('Range / Spread'))}</th></tr></thead>"
		f"<tbody>{''.join(daily_comp_trs)}</tbody></table>"
		"</body></html>"
	)
