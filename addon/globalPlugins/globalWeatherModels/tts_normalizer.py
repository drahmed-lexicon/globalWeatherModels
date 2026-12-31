# -*- coding: utf-8 -*-
"""Broadcast meteorological text normalizer and low-latency sentence chunker for Neural TTS.

Prepares Arabic and English weather reports and broadcast bulletins for natural,
eloquent human-announcer pronunciation by:
  - Stripping HTML tags, structural ASCII banners (===, ---, bullets), and excess punctuation.
  - Converting negative temperatures (e.g. -3°C -> 'ثلاث درجات تحت الصفر' / '3 degrees Celsius below zero').
  - Expanding meteorological units (°C, °F, hPa, mmHg, km/h, m/s, mph, knots, mm, cm, km, inch, µg/m³, J/kg, %).
  - Translating foreign NWP model and meteorological acronyms inside Arabic text (ECMWF, GFS, ICON, GEM, JMA, UKMO, CAPE, UV, AQI, AOD, PM2.5, PM10) without redundant parenthetical duplication.
  - Splitting long bulletins into natural 400-600 character sentence batches for instant pipelined playback.
"""

from __future__ import annotations

import html
import re
from typing import List, Tuple

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", flags=re.IGNORECASE | re.DOTALL)
_BANNER_HEADER_RE = re.compile(r"^\s*[=-]{2,}\s*(.*?)\s*[=-]{2,}\s*$", flags=re.MULTILINE)
_BULLET_LINE_RE = re.compile(r"^\s*[\*\-•]+\s+", flags=re.MULTILINE)
_TIMEZONE_PAREN_AR_RE = re.compile(r"\(\s*[A-Za-z_]+/[A-Za-z0-9_\-/]+\s*\)")

# Classical Arabic feminine cardinal words (1..10) for counting feminine noun "درجة" / "درجات"
_AR_DEGREES_BELOW_ZERO = {
	1: "درجة واحدة تحت الصفر",
	2: "درجتان تحت الصفر",
	3: "ثلاث درجات تحت الصفر",
	4: "أربع درجات تحت الصفر",
	5: "خمس درجات تحت الصفر",
	6: "ست درجات تحت الصفر",
	7: "سبع درجات تحت الصفر",
	8: "ثماني درجات تحت الصفر",
	9: "تسع درجات تحت الصفر",
	10: "عشر درجات تحت الصفر",
}

# Redundant parenthetical English acronyms following an already-translated Arabic meteorological term
_AR_REDUNDANT_PARENS: Tuple[Tuple[re.Pattern[str], str], ...] = (
	(re.compile(r"النموذج الأوروبي\s*\(\s*ECMWF(?:\s+IFS)?\s*\)", re.IGNORECASE), "النموذج الأوروبي"),
	(re.compile(r"النموذج الأمريكي\s*\(\s*(?:NOAA\s+)?GFS\s*\)", re.IGNORECASE), "النموذج الأمريكي"),
	(re.compile(r"النموذج الألماني\s*\(\s*(?:DWD\s+)?ICON\s*\)", re.IGNORECASE), "النموذج الألماني"),
	(re.compile(r"النموذج الكندي\s*\(\s*(?:CMC\s+)?GEM\s*\)", re.IGNORECASE), "النموذج الكندي"),
	(re.compile(r"النموذج الياباني\s*\(\s*JMA(?:\s+Seamless)?\s*\)", re.IGNORECASE), "النموذج الياباني"),
	(re.compile(r"النموذج البريطاني\s*\(\s*(?:Met\s+Office\s+)?UKMO\s*\)", re.IGNORECASE), "النموذج البريطاني"),
	(re.compile(r"أفضل تطابق تلقائي\s*\(\s*Best\s+Match\s*\)", re.IGNORECASE), "أفضل تطابق تلقائي"),
	(re.compile(r"طاقة الحمل الحراري(?:\s+المتاحة)?\s*\(\s*CAPE\s*\)", re.IGNORECASE), "طاقة الحمل الحراري المتاحة"),
	(re.compile(r"مرتفع(?:\s+جوي)?\s+علوي\s*\(\s*Ridge\s*\)", re.IGNORECASE), "مرتفع جوي علوي"),
	(re.compile(r"أخدود(?:\s+هوائي)?\s+علوي\s*\(\s*Trough\s*\)", re.IGNORECASE), "أخدود علوي"),
	(re.compile(r"الأمواج المنتفخة(?:\s*/\s*البعيدة)?\s*\(\s*Swell\s*\)", re.IGNORECASE), "الأمواج المنتفخة"),
	(re.compile(r"مؤشر جودة الهواء الأمريكي\s*\(\s*US\s+AQI\s*\)", re.IGNORECASE), "مؤشر جودة الهواء الأمريكي"),
	(re.compile(r"مؤشر جودة الهواء الأوروبي\s*\(\s*EU\s+AQI\s*\)", re.IGNORECASE), "مؤشر جودة الهواء الأوروبي"),
	(re.compile(r"العمق البصري للهباء الجوي\s*\(\s*AOD\s*\)", re.IGNORECASE), "العمق البصري للهباء الجوي"),
)

# Standalone foreign meteorological acronyms inside Arabic text
_AR_ACRONYM_REPLACEMENTS: Tuple[Tuple[re.Pattern[str], str], ...] = (
	(re.compile(r"\bECMWF(?:\s+IFS)?\b", re.IGNORECASE), "النموذج الأوروبي"),
	(re.compile(r"\b(?:NOAA\s+)?GFS\b", re.IGNORECASE), "النموذج الأمريكي"),
	(re.compile(r"\b(?:DWD\s+)?ICON\b", re.IGNORECASE), "النموذج الألماني"),
	(re.compile(r"\b(?:CMC\s+)?GEM\b", re.IGNORECASE), "النموذج الكندي"),
	(re.compile(r"\bJMA(?:\s+Seamless)?\b", re.IGNORECASE), "النموذج الياباني"),
	(re.compile(r"\b(?:Met\s+Office\s+)?UKMO\b", re.IGNORECASE), "النموذج البريطاني"),
	(re.compile(r"\bBest\s+Match\b", re.IGNORECASE), "أفضل تطابق تلقائي"),
	(re.compile(r"\bCAPE\b", re.IGNORECASE), "طاقة الحمل الحراري"),
	(re.compile(r"\bUS\s+AQI\b", re.IGNORECASE), "مؤشر جودة الهواء الأمريكي"),
	(re.compile(r"\bEU(?:ropean)?\s+AQI\b", re.IGNORECASE), "مؤشر جودة الهواء الأوروبي"),
	(re.compile(r"\bAQI\b", re.IGNORECASE), "مؤشر جودة الهواء"),
	(re.compile(r"\bAOD\b", re.IGNORECASE), "العمق البصري للهباء الجوي"),
	(re.compile(r"\bPM\s*2\.5\b", re.IGNORECASE), "الجسيمات الدقيقة اثنان فاصل خمسة"),
	(re.compile(r"\bPM\s*10\b", re.IGNORECASE), "الجسيمات العالقة عشرة"),
	(re.compile(r"أشعة\s+UV\b", re.IGNORECASE), "الأشعة فوق البنفسجية"),
	(re.compile(r"\bUV\b", re.IGNORECASE), "الأشعة فوق البنفسجية"),
	(re.compile(r"\bWMO\b", re.IGNORECASE), "المنظمة العالمية للأرصاد الجوية"),
	(re.compile(r"\bRidge\b", re.IGNORECASE), "مرتفع علوي"),
	(re.compile(r"\bTrough\b", re.IGNORECASE), "أخدود علوي"),
	(re.compile(r"\bSwell\b", re.IGNORECASE), "الأمواج المنتفخة"),
)


def strip_html_and_banners(raw_text: str) -> str:
	"""Removes HTML/script tags, banner borders (=== / ---), and bullet symbols cleanly."""
	if not raw_text:
		return ""
	txt = _SCRIPT_STYLE_RE.sub(" ", raw_text)
	# Add sentence breaks around block HTML tags before stripping
	txt = re.sub(r"</(h[1-6]|p|li|tr|div)>", ". ", txt, flags=re.IGNORECASE)
	txt = _HTML_TAG_RE.sub(" ", txt)
	txt = html.unescape(txt)

	# Convert === Title === and --- Section --- headers into clean spoken headings ending with a period
	def _heading_repl(match: re.Match[str]) -> str:
		inner = match.group(1).strip(" =-:")
		return f"{inner}." if inner else ""

	txt = _BANNER_HEADER_RE.sub(_heading_repl, txt)
	txt = _BULLET_LINE_RE.sub("", txt)
	return txt


def _format_ar_negative_temp(match: re.Match[str]) -> str:
	raw_num = match.group("num")
	unit_raw = match.group("unit")
	is_fahrenheit = unit_raw.upper().endswith("F") or "ف" in unit_raw

	try:
		val = abs(float(raw_num))
	except ValueError:
		return match.group(0)

	is_exact_int = abs(val - round(val)) < 1e-6
	int_val = int(round(val))

	if int_val == 0 and is_exact_int:
		return "صفر درجة فهرنهايت" if is_fahrenheit else "صفر درجة مئوية"

	if not is_fahrenheit and is_exact_int and int_val in _AR_DEGREES_BELOW_ZERO:
		return _AR_DEGREES_BELOW_ZERO[int_val]

	num_str = str(int_val) if is_exact_int else f"{val:.1f}".rstrip("0").rstrip(".")
	if is_fahrenheit:
		return f"{num_str} درجة فهرنهايت تحت الصفر"
	return f"{num_str} درجة مئوية تحت الصفر"


def _format_en_negative_temp(match: re.Match[str]) -> str:
	raw_num = match.group("num")
	unit_raw = match.group("unit")
	is_fahrenheit = unit_raw.upper().endswith("F") or "ف" in unit_raw
	unit_word_singular = "degree Fahrenheit" if is_fahrenheit else "degree Celsius"
	unit_word_plural = "degrees Fahrenheit" if is_fahrenheit else "degrees Celsius"

	try:
		val = abs(float(raw_num))
	except ValueError:
		return match.group(0)

	is_exact_int = abs(val - round(val)) < 1e-6
	int_val = int(round(val))
	num_str = str(int_val) if is_exact_int else f"{val:.1f}".rstrip("0").rstrip(".")

	if int_val == 0 and is_exact_int:
		return f"0 {unit_word_plural}"
	unit_word = unit_word_singular if (is_exact_int and int_val == 1) else unit_word_plural
	return f"{num_str} {unit_word} below zero"


_NEG_TEMP_RE = re.compile(
	r"(?<![0-9A-Za-z])[-−]\s*(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>°\s*[CFمف]|[℃℉])(?![A-Za-z\u0600-\u06FF])"
)

_POS_TEMP_C_RE = re.compile(
	r"(?P<num>\d+(?:\.\d+)?)\s*(?:°\s*[Cم]|℃)(?![A-Za-z\u0600-\u06FF])"
)
_POS_TEMP_F_RE = re.compile(
	r"(?P<num>\d+(?:\.\d+)?)\s*(?:°\s*[Fف]|℉)(?![A-Za-z\u0600-\u06FF])"
)


def _normalize_arabic(text: str) -> str:
	txt = _TIMEZONE_PAREN_AR_RE.sub("", text)

	# 1. Deduplicate parenthetical foreign acronyms first
	for pat, repl in _AR_REDUNDANT_PARENS:
		txt = pat.sub(repl, txt)

	# 2. Negative temperatures (e.g. -3°C -> ثلاث درجات تحت الصفر)
	txt = _NEG_TEMP_RE.sub(_format_ar_negative_temp, txt)

	# 3. Positive temperatures & standalone °C / °F symbols
	txt = _POS_TEMP_C_RE.sub(r"\g<num> درجة مئوية", txt)
	txt = _POS_TEMP_F_RE.sub(r"\g<num> فهرنهايت", txt)
	txt = re.sub(r"°\s*[Cم]|℃", " درجة مئوية", txt)
	txt = re.sub(r"°\s*[Fف]|℉", " فهرنهايت", txt)

	# 4. Meteorological units -> fluent Arabic spoken equivalents
	unit_rules_ar: Tuple[Tuple[str, str], ...] = (
		(r"(?:µ|μ|u)g\s*/\s*m(?:³|3)", " ميكروغرام لكل متر مكعب"),
		(r"ميكروغرام\s*/\s*م(?:³|3)", " ميكروغرام لكل متر مكعب"),
		(r"\bJ\s*/\s*kg\b", " جول لكل كيلوغرام"),
		(r"جول\s*/\s*كجم", " جول لكل كيلوغرام"),
		(r"\bhPa\b", " هكتوباسكال"),
		(r"\bmmHg\b", " مليمتر زئبق"),
		(r"مم\s+زئبق", " مليمتر زئبق"),
		(r"\bkm\s*/\s*h\b", " كيلومتر في الساعة"),
		(r"كم\s*/\s*س(?![\u0600-\u06FF])", " كيلومتر في الساعة"),
		(r"\bm\s*/\s*s\b", " متر في الثانية"),
		(r"م\s*/\s*ث(?![\u0600-\u06FF])", " متر في الثانية"),
		(r"\bmph\b", " ميل في الساعة"),
		(r"ميل\s*/\s*س(?![\u0600-\u06FF])", " ميل في الساعة"),
		(r"\bknots?\b|\bkn\b", " عقدة بحرية"),
		(r"(?<=\d)\s*mm\b|\bmm\b", " مليمتر"),
		(r"(?<=\d)\s*مم(?![\u0600-\u06FF])", " مليمتر"),
		(r"(?<=\d)\s*cm\b|\bcm\b", " سنتيمتر"),
		(r"(?<=\d)\s*سم(?![\u0600-\u06FF])", " سنتيمتر"),
		(r"(?<=\d)\s*km\b|\bkm\b", " كيلومتر"),
		(r"(?<=\d)\s*كم(?![\u0600-\u06FF])", " كيلومتر"),
		(r"\binch(?:es)?\b", " بوصة"),
		(r"(?<=\d)\s*(?:m|م)(?![A-Za-z\u0600-\u06FF/³3])", " متر"),
		(r"(\d+(?:\.\d+)?)\s*[%٪]", r"\1 في المئة"),
		(r"[%٪]", " في المئة"),
		(r"(\d+)\s*°", r"\1 درجة"),
	)
	for pattern, replacement in unit_rules_ar:
		txt = re.sub(pattern, replacement, txt, flags=re.IGNORECASE)

	# 5. Remaining standalone negative numbers (e.g. -4.5 -> سالب 4.5)
	txt = re.sub(r"(?<![0-9A-Za-z\u0600-\u06FF])[-−]\s*(\d+(?:\.\d+)?)", r"سالب \1", txt)

	# 6. Foreign meteorological acronyms in Arabic text
	for pat, repl in _AR_ACRONYM_REPLACEMENTS:
		txt = pat.sub(repl, txt)

	# 7. Drop redundant '.0' decimals (e.g. '24.0 درجة' -> '24 درجة') for natural human announcer cadence
	txt = re.sub(r"\b(\d+)\.0\b", r"\1", txt)

	# 8. Clean excess punctuation, pipe separators, and whitespace for smooth radio cadence
	txt = txt.replace("|", "، ")
	txt = re.sub(r"\(\s*\)", "", txt)
	# Never split decimal points inside numbers (e.g. 12.5)
	txt = re.sub(r"\s*([،؛؟!])\s*", r"\1 ", txt)
	txt = re.sub(r"(?<!\d)\s*\.\s*(?!\d)", ". ", txt)
	txt = re.sub(r"(\d)\.(?!\d)\s*", r"\1. ", txt)
	txt = re.sub(r"([،؛.])(?:\s*\1)+", r"\1 ", txt)
	txt = re.sub(r"[ \t]+", " ", txt)
	txt = re.sub(r"\n{2,}", "\n", txt)
	return txt.strip()


def _normalize_english(text: str) -> str:
	txt = _NEG_TEMP_RE.sub(_format_en_negative_temp, text)

	def _pos_c(m: re.Match[str]) -> str:
		num = m.group("num")
		try:
			is_one = abs(float(num) - 1.0) < 1e-6 and "." not in num
		except ValueError:
			is_one = False
		return f"{num} {'degree Celsius' if is_one else 'degrees Celsius'}"

	def _pos_f(m: re.Match[str]) -> str:
		num = m.group("num")
		try:
			is_one = abs(float(num) - 1.0) < 1e-6 and "." not in num
		except ValueError:
			is_one = False
		return f"{num} {'degree Fahrenheit' if is_one else 'degrees Fahrenheit'}"

	txt = _POS_TEMP_C_RE.sub(_pos_c, txt)
	txt = _POS_TEMP_F_RE.sub(_pos_f, txt)
	txt = re.sub(r"°\s*C|℃", " degrees Celsius", txt)
	txt = re.sub(r"°\s*F|℉", " degrees Fahrenheit", txt)

	unit_rules_en: Tuple[Tuple[str, str], ...] = (
		(r"(?:µ|μ|u)g\s*/\s*m(?:³|3)", " micrograms per cubic meter"),
		(r"\bJ\s*/\s*kg\b", " joules per kilogram"),
		(r"\bhPa\b", " hectopascals"),
		(r"\bmmHg\b", " millimeters of mercury"),
		(r"\bkm\s*/\s*h\b", " kilometers per hour"),
		(r"\bm\s*/\s*s\b", " meters per second"),
		(r"\bmph\b", " miles per hour"),
		(r"\bkn\b", " knots"),
		(r"(?<=\d)\s*mm\b|\bmm\b", " millimeters"),
		(r"(?<=\d)\s*cm\b|\bcm\b", " centimeters"),
		(r"(?<=\d)\s*km\b|\bkm\b", " kilometers"),
		(r"\binch\b", " inches"),
		(r"(?<=\d)\s*m\b(?![/³3])", " meters"),
		(r"(\d+(?:\.\d+)?)\s*%", r"\1 percent"),
		(r"%", " percent"),
		(r"(\d+)\s*°", r"\1 degrees"),
	)
	for pattern, replacement in unit_rules_en:
		txt = re.sub(pattern, replacement, txt)

	txt = re.sub(r"(?<![0-9A-Za-z])[-−]\s*(\d+(?:\.\d+)?)", r"minus \1", txt)

	txt = re.sub(r"\b(\d+)\.0\b", r"\1", txt)
	txt = txt.replace("|", ", ")
	txt = re.sub(r"\(\s*\)", "", txt)
	txt = re.sub(r"\s*([,;?!])\s*", r"\1 ", txt)
	txt = re.sub(r"(?<!\d)\s*\.\s*(?!\d)", ". ", txt)
	txt = re.sub(r"(\d)\.(?!\d)\s*", r"\1. ", txt)
	txt = re.sub(r"([,.])(?:\s*\1)+", r"\1 ", txt)
	txt = re.sub(r"[ \t]+", " ", txt)
	txt = re.sub(r"\n{2,}", "\n", txt)
	return txt.strip()


def detect_is_arabic(text: str, lang_hint: str = "auto") -> bool:
	hint = (lang_hint or "auto").strip().lower()
	if hint == "ar":
		return True
	if hint in ("en", "es", "fr", "tr"):
		return False
	ar_chars = sum(1 for ch in text if "\u0600" <= ch <= "\u06FF")
	en_chars = sum(1 for ch in text if ("A" <= ch <= "Z") or ("a" <= ch <= "z"))
	return ar_chars >= max(1, en_chars)


def normalize_for_broadcast_tts(raw_text: str, language: str = "auto") -> str:
	"""Normalizes raw weather text or HTML into eloquent broadcast script for Neural TTS."""
	cleaned = strip_html_and_banners(raw_text)
	if not cleaned.strip():
		return ""
	if detect_is_arabic(cleaned, language):
		return _normalize_arabic(cleaned)
	return _normalize_english(cleaned)


# Sentence splitting regex preserving terminating punctuation
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?؟؛\n])\s+")
_CLAUSE_SPLIT_RE = re.compile(r"(?<=[,،:])\s+")


def split_into_broadcast_chunks(
	text: str,
	max_chars: int = 480,
) -> List[str]:
	"""Splits broadcast script into natural sentence/paragraph batches (~400-600 chars max).

	Ensures low time-to-first-audio by keeping the opening batch concise while preserving
	complete grammatical sentences for smooth neural prosody.
	"""
	cleaned = (text or "").strip()
	if not cleaned:
		return []
	limit = max(80, int(max_chars))

	raw_sentences: List[str] = []
	for line in cleaned.splitlines():
		line_s = line.strip()
		if not line_s:
			continue
		parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(line_s) if p.strip()]
		raw_sentences.extend(parts)

	# Break any single oversized sentence along clause boundaries (, / ،) or spaces
	atomic_units: List[str] = []
	for sent in raw_sentences:
		if len(sent) <= limit:
			atomic_units.append(sent)
			continue
		clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(sent) if c.strip()]
		for cl in clauses:
			if len(cl) <= limit:
				atomic_units.append(cl)
			else:
				words = cl.split()
				cur_w: List[str] = []
				cur_len = 0
				for w in words:
					add_len = len(w) + (1 if cur_w else 0)
					if cur_w and cur_len + add_len > limit:
						atomic_units.append(" ".join(cur_w))
						cur_w = [w]
						cur_len = len(w)
					else:
						cur_w.append(w)
						cur_len += add_len
				if cur_w:
					atomic_units.append(" ".join(cur_w))

	chunks: List[str] = []
	current: List[str] = []
	current_len = 0
	# Keep first chunk slightly tighter (<= ~320 chars) so first word speaks almost instantaneously!
	first_chunk_limit = min(limit, max(120, int(limit * 0.68)))

	for unit in atomic_units:
		active_limit = first_chunk_limit if not chunks else limit
		sep_len = 1 if current else 0
		if current and (current_len + sep_len + len(unit) > active_limit):
			chunks.append(" ".join(current).strip())
			current = [unit]
			current_len = len(unit)
		else:
			current.append(unit)
			current_len += sep_len + len(unit)

	if current:
		chunks.append(" ".join(current).strip())

	return [c for c in chunks if c]
