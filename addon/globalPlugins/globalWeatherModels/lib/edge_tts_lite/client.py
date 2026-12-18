# -*- coding: utf-8 -*-
"""Pure-Python Microsoft Edge Neural TTS synthesizer returning raw 24 kHz 48 kbps MP3 bytes."""

from __future__ import annotations

import re
import time
import uuid
from typing import Dict, Optional, Tuple
from xml.sax.saxutils import escape

from .drm import (
	BASE_HOST,
	BASE_PATH,
	DRM,
	SEC_MS_GEC_VERSION,
	TRUSTED_CLIENT_TOKEN,
	WSS_HEADERS,
)
from .ws_client import (
	OPCODE_BINARY,
	OPCODE_CLOSE,
	OPCODE_TEXT,
	StdlibTLSWebSocket,
	WebSocketHandshakeError,
	WebSocketTransportError,
)

DEFAULT_ARABIC_VOICE = "ar-SA-HamedNeural"
DEFAULT_ENGLISH_VOICE = "en-US-AndrewNeural"

ARABIC_NEURAL_VOICES: Tuple[Tuple[str, str], ...] = (
	("ar-SA-HamedNeural", "Hamed - Arabic Male (ar-SA-HamedNeural)"),
	("ar-SA-ZariyahNeural", "Zariyah - Arabic Female (ar-SA-ZariyahNeural)"),
	("ar-EG-ShakirNeural", "Shakir - Egyptian Male (ar-EG-ShakirNeural)"),
	("ar-EG-SalmaNeural", "Salma - Egyptian Female (ar-EG-SalmaNeural)"),
)

ENGLISH_NEURAL_VOICES: Tuple[Tuple[str, str], ...] = (
	("en-US-AndrewNeural", "Andrew - US Male (en-US-AndrewNeural)"),
	("en-US-AvaNeural", "Ava - US Female (en-US-AvaNeural)"),
	("en-GB-RyanNeural", "Ryan - UK Male (en-GB-RyanNeural)"),
	("en-GB-SoniaNeural", "Sonia - UK Female (en-GB-SoniaNeural)"),
)


class EdgeTTSError(Exception):
	"""Raised when online neural speech synthesis fails."""


def format_rate_str(rate_pct: int) -> str:
	val = max(-50, min(100, int(rate_pct)))
	return f"+{val}%" if val >= 0 else f"{val}%"


def format_volume_str(offset_pct: int = 0) -> str:
	val = max(-90, min(100, int(offset_pct)))
	return f"+{val}%" if val >= 0 else f"{val}%"


def _canonical_voice_name(voice: str) -> str:
	match = re.fullmatch(r"^([a-z]{2,})-([A-Z]{2,})-(.+Neural)$", (voice or "").strip())
	if match is not None:
		lang, region, name = match.group(1), match.group(2), match.group(3)
		if "-" in name:
			idx = name.index("-")
			region = f"{region}-{name[:idx]}"
			name = name[idx + 1 :]
		return f"Microsoft Server Speech Text to Speech Voice ({lang}-{region}, {name})"
	return voice


def _clean_control_chars(text: str) -> str:
	out = []
	for ch in text:
		code = ord(ch)
		if (0 <= code <= 8) or (11 <= code <= 12) or (14 <= code <= 31):
			out.append(" ")
		else:
			out.append(ch)
	return "".join(out)


def _date_to_edge_string() -> str:
	return time.strftime(
		"%a %b %d %Y %H:%M:%S GMT+0000 (Coordinated Universal Time)",
		time.gmtime(),
	)


def _parse_edge_headers(raw_header_bytes: bytes) -> Dict[bytes, bytes]:
	headers: Dict[bytes, bytes] = {}
	for line in raw_header_bytes.split(b"\r\n"):
		if b":" in line:
			k, v = line.split(b":", 1)
			headers[k.strip()] = v.strip()
	return headers


def _build_ssml(voice: str, text: str, rate: str = "+0%", volume: str = "+0%", pitch: str = "+0Hz") -> str:
	full_voice = _canonical_voice_name(voice)
	escaped = escape(_clean_control_chars(text))
	return (
		"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'>"
		f"<voice name='{full_voice}'>"
		f"<prosody pitch='{pitch}' rate='{rate}' volume='{volume}'>"
		f"{escaped}"
		"</prosody>"
		"</voice>"
		"</speak>"
	)


class EdgeNeuralTTSClient:
	"""Thread-safe pure-Python client synthesizing MP3 audio from Microsoft Edge Neural TTS."""

	def __init__(
		self,
		connect_timeout: float = 10.0,
		read_timeout: float = 18.0,
		max_retries: int = 1,
	) -> None:
		self.connect_timeout = float(connect_timeout)
		self.read_timeout = float(read_timeout)
		self.max_retries = max(0, int(max_retries))

	def synthesize_mp3(
		self,
		text: str,
		voice: str = DEFAULT_ARABIC_VOICE,
		rate_pct: int = 0,
		cancel_check: Optional[object] = None,
	) -> bytes:
		"""Synthesizes `text` into raw MP3 audio bytes (`audio-24khz-48kbitrate-mono-mp3`)."""
		cleaned = (text or "").strip()
		if not cleaned:
			raise EdgeTTSError("Cannot synthesize empty text.")

		rate_str = format_rate_str(rate_pct)
		ssml = _build_ssml(voice=voice, text=cleaned, rate=rate_str, volume="+0%", pitch="+0Hz")

		last_err: Optional[Exception] = None
		for attempt in range(self.max_retries + 1):
			try:
				return self._synthesize_once(ssml, cancel_check=cancel_check)
			except WebSocketHandshakeError as exc:
				last_err = exc
				if exc.status_code == 403 and attempt < self.max_retries:
					if DRM.adjust_from_response_headers(exc.headers):
						continue
				break
			except (WebSocketTransportError, OSError) as exc:
				last_err = exc
				if attempt < self.max_retries:
					time.sleep(0.35)
					continue
				break
			except Exception as exc:
				last_err = exc
				break

		raise EdgeTTSError(f"Edge Neural TTS synthesis failed: {last_err}") from last_err

	def _synthesize_once(self, ssml: str, cancel_check: Optional[object] = None) -> bytes:
		conn_id = uuid.uuid4().hex
		gec_token = DRM.generate_sec_ms_gec()
		path_query = (
			f"{BASE_PATH}?TrustedClientToken={TRUSTED_CLIENT_TOKEN}"
			f"&ConnectionId={conn_id}"
			f"&Sec-MS-GEC={gec_token}"
			f"&Sec-MS-GEC-Version={SEC_MS_GEC_VERSION}"
		)
		ws = StdlibTLSWebSocket(
			host=BASE_HOST,
			path_and_query=path_query,
			headers=DRM.headers_with_muid(WSS_HEADERS),
			connect_timeout=self.connect_timeout,
			read_timeout=self.read_timeout,
		)
		audio_buf = bytearray()
		turn_ended = False

		try:
			ws.connect()
			ts = _date_to_edge_string()
			config_msg = (
				f"X-Timestamp:{ts}\r\n"
				"Content-Type:application/json; charset=utf-8\r\n"
				"Path:speech.config\r\n\r\n"
				'{"context":{"synthesis":{"audio":{"metadataoptions":{'
				'"sentenceBoundaryEnabled":"true","wordBoundaryEnabled":"false"'
				'},"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}\r\n'
			)
			ws.send_text(config_msg)

			req_id = uuid.uuid4().hex
			ssml_msg = (
				f"X-RequestId:{req_id}\r\n"
				"Content-Type:application/ssml+xml\r\n"
				f"X-Timestamp:{_date_to_edge_string()}Z\r\n"
				"Path:ssml\r\n\r\n"
				f"{ssml}"
			)
			ws.send_text(ssml_msg)

			while True:
				if callable(cancel_check) and cancel_check():
					raise EdgeTTSError("Synthesis cancelled")

				opcode, payload = ws.recv_message()
				if opcode == OPCODE_CLOSE:
					break
				if opcode == OPCODE_TEXT:
					sep = payload.find(b"\r\n\r\n")
					hdr_part = payload[:sep] if sep >= 0 else payload
					hdrs = _parse_edge_headers(hdr_part)
					if hdrs.get(b"Path") == b"turn.end":
						turn_ended = True
						break
				elif opcode == OPCODE_BINARY:
					if len(payload) < 2:
						continue
					hdr_len = int.from_bytes(payload[:2], "big")
					if hdr_len + 2 > len(payload):
						continue
					hdrs = _parse_edge_headers(payload[2 : 2 + hdr_len])
					if hdrs.get(b"Path") == b"audio":
						ctype = hdrs.get(b"Content-Type")
						audio_slice = payload[2 + hdr_len :]
						if ctype == b"audio/mpeg" and audio_slice:
							audio_buf.extend(audio_slice)
		finally:
			ws.close()

		if not audio_buf or not turn_ended:
			raise EdgeTTSError("Incomplete or empty MP3 stream from Edge Neural TTS")
		return bytes(audio_buf)
