# -*- coding: utf-8 -*-
"""Provider registry for the weather narrator (Edge, Gemini 3.8 TTS, ElevenLabs).

Each provider exposes a uniform interface consumed by `voice_narrator.py`:
  - `id`, `label`, `audio_ext` ("mp3" or "wav"), `needs_api_key`, `cache_variant`
  - `has_credentials() -> bool`
  - `voices(lang) -> List[Tuple[str, str]]`
  - `default_voice(lang) -> str`
  - `synthesize(text, voice, rate_pct, cancel_check) -> bytes`
"""

from __future__ import annotations

from dataclasses import dataclass
import os
import sys
from typing import Callable, List, Optional, Tuple

_ADDON_PKG_DIR = os.path.dirname(os.path.abspath(__file__))
_BUNDLED_LIB_DIR = os.path.join(_ADDON_PKG_DIR, "lib")
if os.path.isdir(_BUNDLED_LIB_DIR) and _BUNDLED_LIB_DIR not in sys.path:
	sys.path.insert(0, _BUNDLED_LIB_DIR)

from edge_tts_lite import (  # type: ignore  # noqa: E402
	ARABIC_NEURAL_VOICES,
	DEFAULT_ARABIC_VOICE,
	DEFAULT_ENGLISH_VOICE,
	ENGLISH_NEURAL_VOICES,
	EdgeNeuralTTSClient,
)

from .elevenlabs_tts import DEFAULT_MODEL as ELEVEN_DEFAULT_MODEL, ElevenLabsTTSClient
from .gemini_tts import (
	DEFAULT_MODEL as GEMINI_DEFAULT_MODEL,
	DEFAULT_VOICE as GEMINI_DEFAULT_VOICE,
	GEMINI_PREBUILT_VOICES,
	STYLE_PRESETS as GEMINI_STYLE_PRESETS,
	GeminiTTSClient,
)

STYLE_PRESETS: Tuple[Tuple[str, str], ...] = GEMINI_STYLE_PRESETS
PROVIDER_IDS: Tuple[str, ...] = ("edge", "gemini", "elevenlabs")


def style_text_for(key: str) -> str:
	"""Maps a preset key (e.g. 'broadcast') to the style prompt expected by Gemini."""
	key = (key or "").strip()
	for preset_key, text in STYLE_PRESETS:
		if preset_key == key:
			return text
	return key


class BaseProvider:
	id: str = "base"
	label: str = "Base"
	audio_ext: str = "mp3"
	needs_api_key: bool = False

	@property
	def cache_variant(self) -> str:
		"""Extra provider parameters (e.g. model, delivery style) included in audio cache keys."""
		return ""

	def has_credentials(self) -> bool:
		return True

	def voices(self, lang: str) -> List[Tuple[str, str]]:
		raise NotImplementedError

	def default_voice(self, lang: str) -> str:
		items = self.voices(lang)
		return items[0][0] if items else ""

	def synthesize(
		self,
		text: str,
		voice: str,
		rate_pct: int,
		cancel_check: Optional[Callable[[], bool]] = None,
	) -> bytes:
		raise NotImplementedError


SPANISH_NEURAL_VOICES: Tuple[Tuple[str, str], ...] = (
	("es-ES-AlvaroNeural", "Alvaro (Español - España)"),
	("es-ES-ElviraNeural", "Elvira (Español - España)"),
	("es-MX-JorgeNeural", "Jorge (Español - México)"),
	("es-MX-DaliaNeural", "Dalia (Español - México)"),
)
FRENCH_NEURAL_VOICES: Tuple[Tuple[str, str], ...] = (
	("fr-FR-HenriNeural", "Henri (Français - France)"),
	("fr-FR-DeniseNeural", "Denise (Français - France)"),
)
TURKISH_NEURAL_VOICES: Tuple[Tuple[str, str], ...] = (
	("tr-TR-AhmetNeural", "Ahmet (Türkçe - Türkiye)"),
	("tr-TR-EmelNeural", "Emel (Türkçe - Türkiye)"),
)

_EDGE_VOICES_BY_LANG = {
	"ar": ARABIC_NEURAL_VOICES,
	"en": ENGLISH_NEURAL_VOICES,
	"es": SPANISH_NEURAL_VOICES,
	"fr": FRENCH_NEURAL_VOICES,
	"tr": TURKISH_NEURAL_VOICES,
}


class EdgeProvider(BaseProvider):
	"""Microsoft Edge Read Aloud neural voices — free, no API key, 24 kHz MP3."""

	id = "edge"
	label = "Microsoft Edge neural"
	audio_ext = "mp3"

	def __init__(self, client: Optional[EdgeNeuralTTSClient] = None) -> None:
		self.client = client or EdgeNeuralTTSClient()

	def voices(self, lang: str) -> List[Tuple[str, str]]:
		code = (lang or "en").strip().lower()
		return list(_EDGE_VOICES_BY_LANG.get(code, ENGLISH_NEURAL_VOICES))

	def default_voice(self, lang: str) -> str:
		code = (lang or "en").strip().lower()
		if code == "ar":
			return DEFAULT_ARABIC_VOICE
		if code in _EDGE_VOICES_BY_LANG:
			return _EDGE_VOICES_BY_LANG[code][0][0]
		return DEFAULT_ENGLISH_VOICE

	def synthesize(
		self,
		text: str,
		voice: str,
		rate_pct: int,
		cancel_check: Optional[Callable[[], bool]] = None,
	) -> bytes:
		return self.client.synthesize_mp3(
			text=text,
			voice=voice,
			rate_pct=rate_pct,
			cancel_check=cancel_check,
		)


class GeminiProvider(BaseProvider):
	"""Google Gemini 3.8 TTS — API key, 24 kHz WAV output, style-controlled delivery."""

	id = "gemini"
	label = "Google Gemini TTS"
	audio_ext = "wav"
	needs_api_key = True

	def __init__(
		self,
		api_key: str,
		model: str = GEMINI_DEFAULT_MODEL,
		voice_ar: str = GEMINI_DEFAULT_VOICE,
		voice_en: str = GEMINI_DEFAULT_VOICE,
		style: str = "broadcast",
	) -> None:
		self.style_key = (style or "").strip()
		self.voice_ar = (voice_ar or GEMINI_DEFAULT_VOICE).strip() or GEMINI_DEFAULT_VOICE
		self.voice_en = (voice_en or self.voice_ar or GEMINI_DEFAULT_VOICE).strip() or GEMINI_DEFAULT_VOICE
		self.client = GeminiTTSClient(
			api_key=api_key,
			model=model or GEMINI_DEFAULT_MODEL,
			voice=self.voice_ar,
			style=style_text_for(self.style_key) if self.style_key else "",
		)

	@property
	def cache_variant(self) -> str:
		return f"{self.client.model}|{self.style_key}"

	def has_credentials(self) -> bool:
		return bool(self.client.api_key)

	def voices(self, lang: str) -> List[Tuple[str, str]]:
		return list(GEMINI_PREBUILT_VOICES)

	def default_voice(self, lang: str) -> str:
		target = self.voice_ar if lang == "ar" else self.voice_en
		valid = {vid for vid, _lbl in GEMINI_PREBUILT_VOICES}
		return target if target in valid else GEMINI_DEFAULT_VOICE

	def synthesize(
		self,
		text: str,
		voice: str,
		rate_pct: int,
		cancel_check: Optional[Callable[[], bool]] = None,
	) -> bytes:
		return self.client.synthesize_wav(
			text=text,
			voice=voice,
			rate_pct=rate_pct,
			cancel_check=cancel_check,
		)


class ElevenLabsProvider(BaseProvider):
	"""ElevenLabs Multilingual TTS — API key + Voice ID, 44.1 kHz MP3 output."""

	id = "elevenlabs"
	label = "ElevenLabs"
	audio_ext = "mp3"
	needs_api_key = True

	def __init__(
		self,
		api_key: str,
		voice_id: str = "",
		model: str = ELEVEN_DEFAULT_MODEL,
	) -> None:
		self.client = ElevenLabsTTSClient(
			api_key=api_key,
			voice_id=voice_id,
			model_id=model or ELEVEN_DEFAULT_MODEL,
		)

	@property
	def cache_variant(self) -> str:
		return self.client.model_id

	def has_credentials(self) -> bool:
		return bool(self.client.api_key and self.client.voice_id)

	def voices(self, lang: str) -> List[Tuple[str, str]]:
		voice_id = self.client.voice_id
		if not voice_id:
			return []
		return [(voice_id, voice_id)]

	def default_voice(self, lang: str) -> str:
		return self.client.voice_id

	def synthesize(
		self,
		text: str,
		voice: str,
		rate_pct: int,
		cancel_check: Optional[Callable[[], bool]] = None,
	) -> bytes:
		return self.client.synthesize_mp3(
			text=text,
			voice=voice,
			rate_pct=rate_pct,
			cancel_check=cancel_check,
		)


@dataclass
class ProviderConfig:
	"""Configuration snapshot used to instantiate the active TTS provider."""

	provider_id: str = "edge"
	gemini_api_key: str = ""
	gemini_model: str = GEMINI_DEFAULT_MODEL
	gemini_voice_ar: str = GEMINI_DEFAULT_VOICE
	gemini_voice_en: str = GEMINI_DEFAULT_VOICE
	gemini_style: str = "broadcast"
	elevenlabs_api_key: str = ""
	elevenlabs_voice_id: str = ""
	elevenlabs_model: str = ELEVEN_DEFAULT_MODEL


def build_provider(
	provider_id: str,
	gemini_api_key: str = "",
	gemini_model: str = GEMINI_DEFAULT_MODEL,
	gemini_voice: str = GEMINI_DEFAULT_VOICE,
	gemini_voice_ar: str = "",
	gemini_voice_en: str = "",
	gemini_style: str = "broadcast",
	elevenlabs_api_key: str = "",
	elevenlabs_voice_id: str = "",
	elevenlabs_model: str = ELEVEN_DEFAULT_MODEL,
	edge_client: Optional[EdgeNeuralTTSClient] = None,
) -> BaseProvider:
	if provider_id == "gemini":
		v_ar = (gemini_voice_ar or gemini_voice or GEMINI_DEFAULT_VOICE).strip() or GEMINI_DEFAULT_VOICE
		v_en = (gemini_voice_en or v_ar or GEMINI_DEFAULT_VOICE).strip() or GEMINI_DEFAULT_VOICE
		return GeminiProvider(
			api_key=gemini_api_key,
			model=gemini_model or GEMINI_DEFAULT_MODEL,
			voice_ar=v_ar,
			voice_en=v_en,
			style=gemini_style,
		)
	if provider_id == "elevenlabs":
		return ElevenLabsProvider(
			api_key=elevenlabs_api_key,
			voice_id=elevenlabs_voice_id,
			model=elevenlabs_model or ELEVEN_DEFAULT_MODEL,
		)
	return EdgeProvider(client=edge_client)


def build_provider_from_config(cfg: ProviderConfig, edge_client: Optional[EdgeNeuralTTSClient] = None) -> BaseProvider:
	return build_provider(
		cfg.provider_id,
		gemini_api_key=cfg.gemini_api_key,
		gemini_model=cfg.gemini_model,
		gemini_voice_ar=cfg.gemini_voice_ar,
		gemini_voice_en=cfg.gemini_voice_en,
		gemini_style=cfg.gemini_style,
		elevenlabs_api_key=cfg.elevenlabs_api_key,
		elevenlabs_voice_id=cfg.elevenlabs_voice_id,
		elevenlabs_model=cfg.elevenlabs_model,
		edge_client=edge_client,
	)
