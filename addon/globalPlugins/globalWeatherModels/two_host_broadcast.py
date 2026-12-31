# -*- coding: utf-8 -*-
"""Two-Host Radio Dialogue Weather Broadcast (`two_host_broadcast.py`) for Global Weather Models (v3.2.0).

Transforms any single-location broadcast bulletin (`B`), regional/national bulletin (`Shift+N`),
or daily weather podcast (`Shift+K`) into a lively, scientifically grounded two-host radio
dialogue between:
  - `host`: opens the broadcast, asks concise anchor questions, and closes the segment.
  - `analyst`: answers strictly from verified meteorological figures (zero fabrication).

Supports Gemini AI JSON generation (with automatic transient fallback to `gemini-3.5-flash-lite`)
plus a deterministic, natural local dialogue builder whenever offline or unconfigured.
"""

from __future__ import annotations

from dataclasses import dataclass
import html
import json
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import urllib.request

from .weather_data import _build_copy_script_and_button, get_translator

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


@dataclass(frozen=True)
class DialogueTurn:
	speaker: str  # "host" | "analyst"
	text: str


def parse_dialogue_json(raw_text: str) -> List[DialogueTurn]:
	"""Parses a JSON array of `{\"speaker\": \"host\"|\"analyst\", \"text\": \"...\"}` turns."""
	cleaned = _CODE_FENCE_RE.sub("", (raw_text or "").strip()).strip()
	if not cleaned:
		return []
	# Extract first JSON array if wrapped in prose
	start = cleaned.find("[")
	end = cleaned.rfind("]")
	if start != -1 and end != -1 and end > start:
		cleaned = cleaned[start : end + 1]
	data = json.loads(cleaned)
	if not isinstance(data, list):
		return []
	turns: List[DialogueTurn] = []
	for item in data:
		if not isinstance(item, dict):
			continue
		raw_spk = str(item.get("speaker") or "").strip().lower()
		if raw_spk in ("host", "anchor", "presenter", "المقدم", "المذيع"):
			spk = "host"
		elif raw_spk in ("analyst", "expert", "meteorologist", "خبير", "الخبير", "المحلل"):
			spk = "analyst"
		else:
			spk = "host" if (len(turns) % 2 == 0) else "analyst"
		txt = str(item.get("text") or "").strip()
		txt = re.sub(r"\*\*(.+?)\*\*", r"\1", txt)
		txt = re.sub(r"`([^`]+)`", r"\1", txt)
		if txt:
			turns.append(DialogueTurn(speaker=spk, text=txt))
	return turns


def build_local_two_host_dialogue(
	bulletin_text: str,
	source_title: str = "",
	lang_preference: str = "auto",
) -> List[DialogueTurn]:
	"""Deterministically converts a verified weather bulletin into a 6–8 turn Host/Analyst radio dialogue."""
	_tr, lang = get_translator(lang_preference)
	paragraphs = [p.strip() for p in re.split(r"\n\s*\n", (bulletin_text or "").strip()) if p.strip()]
	if not paragraphs:
		paragraphs = [(bulletin_text or "").strip() or (source_title or "Weather update")]

	p0 = paragraphs[0]
	p1 = paragraphs[1] if len(paragraphs) > 1 else ""
	p2 = paragraphs[2] if len(paragraphs) > 2 else ""
	p_rest = " ".join(paragraphs[3:]) if len(paragraphs) > 3 else ""

	title_lbl = (source_title or "").strip()
	if lang == "ar":
		turns: List[DialogueTurn] = [
			DialogueTurn(
				"host",
				f"أهلًا بكم مستمعينا الكرام في هذه النشرة الجوية الحوارية"
				+ (f" حول {title_lbl}" if title_lbl else "")
				+ ". ينضم إلينا الآن خبير الأرصاد الجوية؛ ما الصورة العامة والأنظمة الضغطية المسيطرة اليوم؟",
			),
			DialogueTurn("analyst", p0),
		]
		if p1:
			turns.append(
				DialogueTurn("host", "جميل جدًا؛ وما تفاصيل التوزيع الجغرافي ودرجات الحرارة وحركة الرياح؟")
			)
			turns.append(DialogueTurn("analyst", p1))
		if p2:
			turns.append(
				DialogueTurn("host", "هل هناك أي تحذيرات جوية أو تنبيهات مهمة ينبغي الانتباه لها؟")
			)
			turns.append(DialogueTurn("analyst", p2))
		if p_rest:
			turns.append(DialogueTurn("host", "وماذا عن التوقعات القادمة والملخص النهائي للمستمعين؟"))
			turns.append(DialogueTurn("analyst", p_rest))
		turns.append(
			DialogueTurn(
				"host",
				"شكرًا جزيلًا لخبير الأرصاد على هذه القراءة الواضحة، ونتمنى لكم جميعًا السلامة ويومًا سعيدًا.",
			)
		)
		return turns

	turns_en: List[DialogueTurn] = [
		DialogueTurn(
			"host",
			"Welcome to our two-host weather broadcast"
			+ (f" for {title_lbl}" if title_lbl else "")
			+ ". Joining us now is our Chief Meteorologist. What is the big synoptic picture today?",
		),
		DialogueTurn("analyst", p0),
	]
	if p1:
		turns_en.append(
			DialogueTurn("host", "How do temperatures, winds, and regional conditions break down across the area?")
		)
		turns_en.append(DialogueTurn("analyst", p1))
	if p2:
		turns_en.append(
			DialogueTurn("host", "Are there any active weather warnings or hazards listeners should prepare for?")
		)
		turns_en.append(DialogueTurn("analyst", p2))
	if p_rest:
		turns_en.append(DialogueTurn("host", "And what is the key takeaway looking ahead?"))
		turns_en.append(DialogueTurn("analyst", p_rest))
	turns_en.append(
		DialogueTurn(
			"host",
			"Thank you for that detailed briefing, and thank you all for listening. Stay safe!",
		)
	)
	return turns_en


def generate_two_host_dialogue_via_gemini(
	bulletin_text: str,
	source_title: str,
	api_key: str,
	model: str = "gemini-3.8-flash",
	lang_preference: str = "auto",
	urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> List[DialogueTurn]:
	"""Uses Gemini Interactions API to produce a verified 6–10 turn Host/Analyst JSON dialogue."""
	from .ai_analyst import GeminiAnalystError, GeminiWeatherAnalyst, normalize_gemini_text_model

	clean_key = (api_key or "").strip()
	if not clean_key:
		raise GeminiAnalystError("Gemini API key is required.")
	_tr, lang = get_translator(lang_preference)

	if lang == "ar":
		system_instruction = (
			"أنت مخرج إذاعي محترف لنشرة جوية حوارية بين شخصين: "
			"\"host\" (المقدّم الذي يفتتح ويسأل ويختم) و\"analyst\" (خبير الأرصاد الذي يجيب علميًا). "
			"قواعد صارمة:\n"
			"1. التزم حصريًا بالأرقام والمدن والحالات الواردة في النص الموثّق أدناه؛ يُمنع اختلاق أي رقم أو مدينة أو تحذير.\n"
			"2. أعد النتيجة حصريًا كمصفوفة JSON صالحة فقط بدون أي نص خارجها، بهذا الشكل:\n"
			"[{\"speaker\": \"host\", \"text\": \"...\"}, {\"speaker\": \"analyst\", \"text\": \"...\"}]\n"
			"3. اجعل الحوار بين 6 إلى 10 تبادلات شيقة وموجزة وواضحة النطق باللغة العربية الفصحى، بلا رموز Markdown."
		)
		user_prompt = f"العنوان: {source_title}\n\nالبيانات الموثّقة:\n{bulletin_text}"
	else:
		lang_names = {"es": "Spanish (Español)", "fr": "French (Français)", "tr": "Turkish (Türkçe)", "en": "English"}
		target_lang_name = lang_names.get(lang, "English")
		system_instruction = (
			f"You are a radio broadcast producer writing a lively two-host weather dialogue in {target_lang_name} between "
			"\"host\" (opens, asks crisp questions, signs off) and \"analyst\" (chief meteorologist giving scientific answers). "
			"Strict rules:\n"
			f"1. Write ALL dialogue turns exclusively in natural {target_lang_name}. Use ONLY the verified numbers, cities, and hazards provided below. Never invent any figure.\n"
			"2. Return ONLY a valid JSON array with no extra text outside the JSON:\n"
			"[{\"speaker\": \"host\", \"text\": \"...\"}, {\"speaker\": \"analyst\", \"text\": \"...\"}]\n"
			"3. Produce 6 to 10 natural spoken turns with NO Markdown symbols."
		)
		user_prompt = f"Title: {source_title}\n\nVerified data:\n{bulletin_text}"

	primary = normalize_gemini_text_model(model)
	models_to_try = [primary]
	if primary != "gemini-3.5-flash-lite":
		models_to_try.append("gemini-3.5-flash-lite")

	last_exc: Optional[Exception] = None
	for candidate in models_to_try:
		analyst = GeminiWeatherAnalyst(
			api_key=clean_key,
			model=candidate,
			timeout=55.0 if candidate == primary else 35.0,
			urlopen_fn=urlopen_fn,
		)
		try:
			raw_out, _iid = analyst._create_interaction(
				system_instruction=system_instruction,
				user_prompt=user_prompt,
				store=False,
			)
			turns = parse_dialogue_json(raw_out)
			if len(turns) >= 2:
				return turns
			raise GeminiAnalystError("Gemini dialogue JSON contained fewer than 2 valid turns.")
		except Exception as exc:
			last_exc = exc
			err_s = str(exc).lower()
			is_transient = any(tok in err_s for tok in ("503", "429", "500", "timed out", "timeout", "unavailable", "high demand"))
			if not is_transient or candidate == models_to_try[-1]:
				raise
	if last_exc is not None:
		raise last_exc
	raise GeminiAnalystError("Failed to generate two-host dialogue.")


def generate_smart_two_host_dialogue(
	bulletin_text: str,
	source_title: str = "",
	lang_preference: str = "auto",
	ai_enabled: bool = False,
	api_key: str = "",
	ai_model: str = "gemini-3.8-flash",
	ai_generator_fn: Optional[Callable[..., List[DialogueTurn]]] = None,
) -> Tuple[List[DialogueTurn], bool]:
	"""Returns `(turns, used_ai)` trying Gemini first when enabled and falling back locally."""
	if ai_enabled and (api_key or "").strip():
		try:
			gen = ai_generator_fn or generate_two_host_dialogue_via_gemini
			turns = gen(
				bulletin_text=bulletin_text,
				source_title=source_title,
				api_key=api_key.strip(),
				model=ai_model,
				lang_preference=lang_preference,
			)
			if turns and len(turns) >= 2:
				return list(turns), True
		except Exception as exc:
			try:
				from logHandler import log as _nvda_log  # type: ignore

				_nvda_log.warning(
					f"GlobalWeatherModels: Gemini two-host dialogue failed ({exc}); falling back locally."
				)
			except Exception:
				pass
	return build_local_two_host_dialogue(bulletin_text, source_title=source_title, lang_preference=lang_preference), False


def speaker_display_name(speaker: str, lang: str) -> str:
	if lang == "ar":
		return "المقدّم" if speaker == "host" else "خبير الأرصاد"
	return "Host" if speaker == "host" else "Meteorologist"


def format_dialogue_text(turns: Sequence[DialogueTurn], lang_preference: str = "auto") -> str:
	_tr, lang = get_translator(lang_preference)
	return "\n\n".join(f"{speaker_display_name(t.speaker, lang)}: {t.text}" for t in turns if t.text.strip())


def format_dialogue_html(
	turns: Sequence[DialogueTurn],
	title: str,
	lang_preference: str = "auto",
	used_ai: bool = False,
) -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	plain = format_dialogue_text(turns, lang_preference)
	badge = (
		("حوار إذاعي ثنائي — Gemini AI" if used_ai else "حوار إذاعي ثنائي — محلي")
		if lang == "ar"
		else ("Two-Host Radio Dialogue — Gemini AI" if used_ai else "Two-Host Radio Dialogue — Local")
	)
	items = "".join(
		f"<p><strong>{e(speaker_display_name(t.speaker, lang))}:</strong> {e(t.text)}</p>"
		for t in turns
		if t.text.strip()
	)
	copy_html = _build_copy_script_and_button(plain, tr)
	return (
		f"<!DOCTYPE html><html lang='{lang}' dir='{direction}'><head><meta charset='utf-8'>"
		f"<title>{e(title)}</title></head><body>"
		f"<h1>{e(title)}</h1>"
		f"<p><em>{e(badge)}</em></p>"
		f"{copy_html}"
		f"{items}"
		f"</body></html>"
	)
