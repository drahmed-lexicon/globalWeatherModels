# -*- coding: utf-8 -*-
"""ElevenLabs text-to-speech client (pure stdlib, zero external dependencies).

Endpoints:
  - Synthesis: POST https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format=mp3_44100_128
  - Account voices: GET https://api.elevenlabs.io/v1/voices
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

BASE = "https://api.elevenlabs.io/v1"
TTS_URL = BASE + "/text-to-speech/{voice_id}"
VOICES_URL = BASE + "/voices"

DEFAULT_MODEL = "eleven_multilingual_v2"
FLASH_MODEL = "eleven_flash_v2_5"
ELEVENLABS_MODELS: Tuple[str, ...] = (DEFAULT_MODEL, FLASH_MODEL)
DEFAULT_OUTPUT_FORMAT = "mp3_44100_128"


class ElevenLabsTTSError(Exception):
	"""Raised when ElevenLabs synthesis or voice listing fails."""


def _clamp(value: float, low: float, high: float) -> float:
	return max(low, min(high, value))


class ElevenLabsTTSClient:
	"""Pure-stdlib ElevenLabs TTS client returning 44.1 kHz MP3 audio."""

	def __init__(
		self,
		api_key: str,
		voice_id: str = "",
		model_id: str = DEFAULT_MODEL,
		output_format: str = DEFAULT_OUTPUT_FORMAT,
		stability: float = 0.5,
		similarity_boost: float = 0.75,
		timeout: float = 45.0,
		max_retries: int = 1,
	) -> None:
		self.api_key = (api_key or "").strip()
		self.voice_id = (voice_id or "").strip()
		self.model_id = (model_id or DEFAULT_MODEL).strip() or DEFAULT_MODEL
		self.output_format = output_format or DEFAULT_OUTPUT_FORMAT
		self.stability = _clamp(float(stability), 0.0, 1.0)
		self.similarity_boost = _clamp(float(similarity_boost), 0.0, 1.0)
		self.timeout = float(timeout)
		self.max_retries = max(0, int(max_retries))

	def _headers(self) -> Dict[str, str]:
		return {
			"xi-api-key": self.api_key,
			"Content-Type": "application/json; charset=utf-8",
			"Accept": "audio/mpeg",
		}

	def _body(self, text: str, rate_pct: int, with_speed: bool) -> Dict[str, Any]:
		settings: Dict[str, Any] = {
			"stability": self.stability,
			"similarity_boost": self.similarity_boost,
		}
		if with_speed and rate_pct:
			settings["speed"] = round(_clamp(1.0 + (int(rate_pct) / 100.0), 0.7, 1.2), 2)
		return {
			"text": text,
			"model_id": self.model_id,
			"voice_settings": settings,
		}

	def _post_once(self, url: str, payload: Dict[str, Any]) -> bytes:
		data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
		req = urllib.request.Request(url, data=data, method="POST", headers=self._headers())
		with urllib.request.urlopen(req, timeout=self.timeout) as resp:
			return resp.read()

	def synthesize_mp3(
		self,
		text: str,
		voice: str = "",
		rate_pct: int = 0,
		cancel_check: Optional[Callable[[], bool]] = None,
	) -> bytes:
		cleaned = (text or "").strip()
		if not cleaned:
			raise ElevenLabsTTSError("Cannot synthesize empty text.")
		voice_id = (voice or self.voice_id).strip()
		if not voice_id:
			raise ElevenLabsTTSError("No ElevenLabs voice ID configured.")
		if not self.api_key:
			raise ElevenLabsTTSError("ElevenLabs API key is empty.")

		safe_voice_id = urllib.parse.quote(voice_id, safe="")
		url = f"{TTS_URL.format(voice_id=safe_voice_id)}?output_format={urllib.parse.quote(self.output_format, safe='')}"
		last_err: Optional[Exception] = None
		for with_speed in (True, False):
			if not with_speed and not rate_pct:
				break
			retry_without_speed = False
			for attempt in range(self.max_retries + 1):
				if callable(cancel_check) and cancel_check():
					raise ElevenLabsTTSError("Synthesis cancelled")
				try:
					audio = self._post_once(url, self._body(cleaned, rate_pct, with_speed))
				except urllib.error.HTTPError as exc:
					body = ""
					try:
						body = exc.read().decode("utf-8", "replace")[:300]
					except Exception:
						pass
					finally:
						try:
							exc.close()
						except Exception:
							pass
					last_err = ElevenLabsTTSError(f"HTTP {exc.code} from ElevenLabs: {body or exc.reason}")
					if with_speed and rate_pct and exc.code in (400, 422):
						retry_without_speed = True
						break
					if exc.code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
						continue
					break
				except (urllib.error.URLError, OSError) as exc:
					last_err = exc
					if attempt < self.max_retries:
						continue
					break
				except Exception as exc:  # pragma: no cover
					last_err = exc
					break
				if not audio or len(audio) < 256:
					last_err = ElevenLabsTTSError("ElevenLabs returned an empty audio stream.")
					break
				return audio
			if not retry_without_speed:
				break
		raise ElevenLabsTTSError(f"ElevenLabs synthesis failed: {last_err}") from last_err

	def list_voices(self, language_prefix: str = "ar") -> List[Tuple[str, str]]:
		"""Fetches voices from the user's ElevenLabs account, prioritizing matching languages."""
		if not self.api_key:
			raise ElevenLabsTTSError("ElevenLabs API key is empty.")
		req = urllib.request.Request(VOICES_URL, headers={"xi-api-key": self.api_key})
		with urllib.request.urlopen(req, timeout=self.timeout) as resp:
			payload = json.loads(resp.read().decode("utf-8"))
		preferred: List[Tuple[str, str]] = []
		others: List[Tuple[str, str]] = []
		for item in payload.get("voices", []) or []:
			voice_id = str(item.get("voice_id") or "").strip()
			if not voice_id:
				continue
			name = str(item.get("name") or voice_id)
			labels = item.get("labels") or {}
			lang = str(labels.get("language") or "").lower()
			entry = (voice_id, f"{name} ({voice_id})")
			if language_prefix and lang.startswith(language_prefix.lower()):
				preferred.append(entry)
			else:
				others.append(entry)
		return preferred + others
