# -*- coding: utf-8 -*-
"""Google Gemini 3.8 TTS client for Global Weather Models (pure stdlib, zero external deps).

Uses the official Gemini Interactions REST API directly via `urllib.request`:

    POST https://generativelanguage.googleapis.com/v1beta/interactions
    headers:
        x-goog-api-key: <API key>
        Api-Revision: 2026-05-20
        Content-Type: application/json; charset=utf-8
    body:
        {
          "model": "gemini-3.8-flash-tts",
          "input": [{
            "type": "user_input",
            "content": [{
              "type": "text",
              "text": "...",
              "annotations": [{"type": "speech_metadata", "style": "..."}]
            }]
          }],
          "response_format": {"type": "audio", "mime_type": "audio/l16", "sample_rate": 24000},
          "generation_config": {"speech_config": [{"voice": "Kore"}]}
        }

Both headerless 24 kHz 16-bit PCM (`audio/l16`) and RIFF WAV (`audio/wav`) responses
are normalized cleanly into a single 24 kHz mono 16-bit RIFF WAV container.
"""

from __future__ import annotations

import base64
import json
import struct
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from .weather_data import N_

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
API_REVISION = "2026-05-20"

DEFAULT_MODEL = "gemini-3.8-flash-tts"
LITE_MODEL = "gemini-3.8-flash-lite-tts"
GEMINI_MODELS: Tuple[str, ...] = (DEFAULT_MODEL, LITE_MODEL)

DEFAULT_VOICE = "Kore"
SAMPLE_RATE = 24000

GEMINI_PREBUILT_VOICES: Tuple[Tuple[str, str], ...] = (
	("Kore", N_("Kore (Firm / Clear Anchor)")),
	("Charon", N_("Charon (Informative / Deep Broadcast)")),
	("Aoede", N_("Aoede (Warm / Breezy Presenter)")),
	("Puck", N_("Puck (Upbeat / Lively Presenter)")),
	("Fenrir", N_("Fenrir (Dynamic / Energetic)")),
	("Leda", N_("Leda (Clear / Youthful)")),
	("Orus", N_("Orus (Steady / Authoritative)")),
	("Zephyr", N_("Zephyr (Bright / Articulate)")),
	("Schedar", N_("Schedar (Even / Measured)")),
	("Sadaltager", N_("Sadaltager (Knowledgeable / Calm)")),
)

STYLE_PRESETS: Tuple[Tuple[str, str], ...] = (
	("neutral", ""),
	("broadcast", "warm, authoritative weather bulletin anchor, steady measured pace, clear articulation"),
	("energetic", "lively radio weather presenter, bright and upbeat, brisk pace"),
	("calm", "calm, reassuring late-evening bulletin voice, unhurried pace"),
)


class GeminiTTSError(Exception):
	"""Raised when Gemini TTS synthesis fails (network, quota, invalid key, or empty audio)."""


def pcm_to_wav(pcm: bytes, sample_rate: int = SAMPLE_RATE, channels: int = 1, sampwidth: int = 2) -> bytes:
	"""Wraps headerless signed little-endian PCM frames in a standard 44-byte RIFF/WAVE header."""
	if len(pcm) % 2 == 1:
		pcm = pcm[:-1]
	byte_rate = sample_rate * channels * sampwidth
	block_align = channels * sampwidth
	header = (
		b"RIFF"
		+ struct.pack("<I", 36 + len(pcm))
		+ b"WAVEfmt "
		+ struct.pack("<IHHIIHH", 16, 1, channels, sample_rate, byte_rate, block_align, sampwidth * 8)
		+ b"data"
		+ struct.pack("<I", len(pcm))
	)
	return header + pcm


def wav_to_pcm(wav_bytes: bytes) -> bytes:
	"""Extracts raw PCM frames if a RIFF/WAVE header is present, otherwise returns input bytes."""
	if wav_bytes[:4] == b"RIFF" and wav_bytes[8:12] == b"WAVE":
		idx = wav_bytes.find(b"data")
		if idx >= 0 and len(wav_bytes) >= idx + 8:
			(size,) = struct.unpack("<I", wav_bytes[idx + 4 : idx + 8])
			start = idx + 8
			return wav_bytes[start : start + size] if size else wav_bytes[start:]
	return wav_bytes


def style_for_rate(style: str, rate_pct: int) -> str:
	"""Combines delivery style preset with spoken pacing instructions."""
	parts: List[str] = []
	if style and style.strip():
		parts.append(style.strip())
	if rate_pct >= 12:
		parts.append("brisk, energetic news pace")
	elif rate_pct >= 4:
		parts.append("slightly faster than conversational pace")
	elif rate_pct <= -8:
		parts.append("slow, deliberate pace")
	return ", ".join(parts)


class GeminiTTSClient:
	"""Pure-stdlib client for Gemini 3.8 TTS via the Interactions REST API."""

	def __init__(
		self,
		api_key: str,
		model: str = DEFAULT_MODEL,
		voice: str = DEFAULT_VOICE,
		style: str = "",
		timeout: float = 45.0,
		max_retries: int = 1,
	) -> None:
		self.api_key = (api_key or "").strip()
		self.model = (model or DEFAULT_MODEL).strip() or DEFAULT_MODEL
		self.voice = (voice or DEFAULT_VOICE).strip() or DEFAULT_VOICE
		self.style = style or ""
		self.timeout = float(timeout)
		self.max_retries = max(0, int(max_retries))

	def _post(self, payload: Dict[str, Any]) -> Dict[str, Any]:
		if not self.api_key:
			raise GeminiTTSError("Gemini API key is empty. Add it in the narrator settings.")
		data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
		req = urllib.request.Request(
			ENDPOINT,
			data=data,
			method="POST",
			headers={
				"Content-Type": "application/json; charset=utf-8",
				"x-goog-api-key": self.api_key,
				"Api-Revision": API_REVISION,
			},
		)
		with urllib.request.urlopen(req, timeout=self.timeout) as resp:
			raw = resp.read()
		try:
			return json.loads(raw.decode("utf-8"))
		except Exception as exc:
			raise GeminiTTSError(f"Gemini returned a non-JSON response: {exc}") from exc

	def _build_payload(
		self,
		text: str,
		voice: str,
		style: str,
		explicit_l16: bool = True,
	) -> Dict[str, Any]:
		content_item: Dict[str, Any] = {
			"type": "text",
			"text": text,
		}
		if style:
			content_item["annotations"] = [{"type": "speech_metadata", "style": style}]
		resp_fmt: Dict[str, Any] = (
			{"type": "audio", "mime_type": "audio/l16", "sample_rate": SAMPLE_RATE}
			if explicit_l16
			else {"type": "audio"}
		)
		return {
			"model": self.model,
			"input": [
				{
					"type": "user_input",
					"content": [content_item],
				}
			],
			"response_format": resp_fmt,
			"generation_config": {"speech_config": [{"voice": (voice or self.voice).strip() or DEFAULT_VOICE}]},
		}

	@staticmethod
	def _find_audio_data(obj: Any) -> Optional[str]:
		"""Depth-first extraction of the base64 audio payload from an Interactions REST response."""
		best: Optional[str] = None
		if isinstance(obj, dict):
			data = obj.get("data")
			mime = str(obj.get("mime_type") or obj.get("mimeType") or "")
			kind = str(obj.get("type") or "")
			if isinstance(data, str) and len(data) > 128 and (
				mime.startswith("audio") or kind == "audio" or "audio" in kind
			):
				return data
			for value in obj.values():
				found = GeminiTTSClient._find_audio_data(value)
				if found and (best is None or len(found) > len(best)):
					best = found
		elif isinstance(obj, list):
			for value in obj:
				found = GeminiTTSClient._find_audio_data(value)
				if found and (best is None or len(found) > len(best)):
					best = found
		return best

	def synthesize_wav(
		self,
		text: str,
		voice: str = "",
		rate_pct: int = 0,
		cancel_check: Optional[Callable[[], bool]] = None,
		style: Optional[str] = None,
	) -> bytes:
		"""Synthesizes `text` and returns a complete 24 kHz mono 16-bit PCM WAV file."""
		cleaned = (text or "").strip()
		if not cleaned:
			raise GeminiTTSError("Cannot synthesize empty text.")
		effective_style = style if style is not None else self.style
		combined_style = style_for_rate(effective_style, int(rate_pct))

		models_to_try: List[str] = [self.model]
		if self.model != LITE_MODEL:
			models_to_try.append(LITE_MODEL)

		last_err: Optional[Exception] = None
		for candidate_model in models_to_try:
			prev_model = self.model
			self.model = candidate_model
			try:
				hit_quota_or_busy = False
				for explicit_l16 in (True, False):
					payload = self._build_payload(cleaned, voice, combined_style, explicit_l16=explicit_l16)
					retry_with_default_wav = False
					for attempt in range(self.max_retries + 1):
						if callable(cancel_check) and cancel_check():
							raise GeminiTTSError("Synthesis cancelled")
						try:
							result = self._post(payload)
						except urllib.error.HTTPError as exc:
							body = ""
							try:
								body = exc.read().decode("utf-8", "replace")[:400]
							except Exception:
								pass
							finally:
								try:
									exc.close()
								except Exception:
									pass
							last_err = GeminiTTSError(f"HTTP {exc.code} from Gemini: {body or exc.reason}")
							if explicit_l16 and exc.code == 400 and ("response_format" in body or "sample_rate" in body):
								retry_with_default_wav = True
								break
							if exc.code in (429, 503):
								hit_quota_or_busy = True
								if candidate_model != models_to_try[-1]:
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

						encoded = self._find_audio_data(result)
						if not encoded:
							last_err = GeminiTTSError("Gemini response contained no audio block.")
							break
						try:
							audio = base64.b64decode(encoded)
						except Exception as exc:
							last_err = GeminiTTSError(f"Could not decode Gemini audio: {exc}")
							break
						if len(audio) < 64:
							last_err = GeminiTTSError("Gemini returned an empty audio stream.")
							break
						return pcm_to_wav(wav_to_pcm(audio))

					if not retry_with_default_wav:
						break
				if not hit_quota_or_busy:
					break
			finally:
				self.model = prev_model

		raise GeminiTTSError(f"Gemini TTS synthesis failed: {last_err}") from last_err
