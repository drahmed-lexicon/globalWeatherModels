# -*- coding: utf-8 -*-
"""Online Neural Human Weather Narrator (`voice_narrator.py`) for NVDA.

Features:
  - Multi-provider neural broadcast narration:
      * Microsoft Edge Neural TTS (free, built-in pure-Python `lib/edge_tts_lite`, MP3)
      * Google Gemini 3.8 TTS (Interactions REST API, style-controlled delivery, 24 kHz WAV)
      * ElevenLabs Multilingual TTS (REST API, 44.1 kHz MP3)
  - Automatic 3-tier fallback: Selected AI provider -> Microsoft Edge Neural -> NVDA speech.
  - Native Windows `winmm.dll` (`mciSendStringW`) MP3 & WAV player running on a dedicated
    thread-affine Win32 worker thread (Play, Pause, Resume, Stop, Volume).
  - Low-latency sentence chunking & producer-consumer pipelining (plays chunk 1 immediately
    while subsequent chunks synthesize in the background).
  - Session cache in `tempfile.gettempdir()/gwm_voice_cache` keyed by
    (provider + model/style variant + voice + rate + text) with clean shutdown purging.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
from typing import Any, Callable, List, Optional, Protocol, Tuple
import wave

# Inject bundled self-contained pure-Python library path (`lib/`)
_ADDON_PKG_DIR = os.path.dirname(os.path.abspath(__file__))
_BUNDLED_LIB_DIR = os.path.join(_ADDON_PKG_DIR, "lib")
if os.path.isdir(_BUNDLED_LIB_DIR) and _BUNDLED_LIB_DIR not in sys.path:
	sys.path.insert(0, _BUNDLED_LIB_DIR)

from edge_tts_lite import (  # type: ignore  # noqa: E402
	ARABIC_NEURAL_VOICES,
	DEFAULT_ARABIC_VOICE,
	DEFAULT_ENGLISH_VOICE,
	DRM,
	ENGLISH_NEURAL_VOICES,
	EdgeNeuralTTSClient,
	EdgeTTSError,
	format_rate_str,
	generate_sec_ms_gec_v2,
)

from .music_bed_manager import (  # noqa: E402
	BroadcastMusicBedController,
	export_mixed_broadcast_audio,
)
from .sound_manager import WeatherSoundManager, render_wav_variant  # noqa: E402
from .tts_normalizer import (  # noqa: E402
	detect_is_arabic,
	normalize_for_broadcast_tts,
	split_into_broadcast_chunks,
)
from .tts_providers import BaseProvider, EdgeProvider  # noqa: E402

try:
	import speech  # type: ignore
	HAS_NVDA_SPEECH = True
except ImportError:
	speech = None  # type: ignore
	HAS_NVDA_SPEECH = False

try:
	from logHandler import log  # type: ignore
except ImportError:
	try:
		import log  # type: ignore
	except ImportError:
		log = None  # type: ignore


VALID_ARABIC_VOICE_IDS: Tuple[str, ...] = tuple(v_id for v_id, _lbl in ARABIC_NEURAL_VOICES)
VALID_ENGLISH_VOICE_IDS: Tuple[str, ...] = tuple(v_id for v_id, _lbl in ENGLISH_NEURAL_VOICES)
VALID_AMBIENCE_MODES: Tuple[str, ...] = ("none", "intro", "bed")

SAMPLE_GREETING_AR = (
	"أهلاً بكم في راصد نماذج الطقس العالمية لقارئ الشاشة إن في دي إيه. "
	"نصحبكم بالصوت البشري الإذاعي لقراءة النشرات الجوية التفصيلية وتوقعات النماذج العددية حول العالم."
)
SAMPLE_GREETING_EN = (
	"Welcome to Global Weather Models for NVDA. "
	"Bringing you broadcast-quality meteorological bulletins and worldwide numerical weather forecasts."
)


def cancel_nvda_speech(custom_cancel_fn: Optional[Callable[[], None]] = None) -> None:
	"""Cancels active NVDA screen-reader speech immediately so it never overlaps the narrator."""
	if custom_cancel_fn is not None:
		try:
			custom_cancel_fn()
			return
		except Exception:
			pass
	if HAS_NVDA_SPEECH and speech is not None and hasattr(speech, "cancelSpeech"):
		try:
			speech.cancelSpeech()
		except Exception:
			pass


class Mp3PlaybackBackend(Protocol):
	"""Protocol allowing dependency injection of audio playback in unit tests."""

	def play_chunk_blocking(
		self,
		mp3_path: str,
		volume_pct: int,
		session_cancel: threading.Event,
	) -> bool: ...

	def start_bed(self, wav_path: str) -> None: ...

	def stop_bed(self) -> None: ...

	def pause(self) -> bool: ...

	def resume(self) -> bool: ...

	def stop(self) -> None: ...

	def shutdown(self) -> None: ...


class WinMMMp3Player:
	"""Native Windows `winmm.dll` (`mciSendStringW`) MP3, WAV & ambient bed player.

	Executes all MCI commands on a single dedicated worker thread to satisfy Win32
	MCI thread-affinity rules, supporting non-blocking Play, Pause, Resume, Stop, and Volume.
	"""

	def __init__(self) -> None:
		self._has_winmm = os.name == "nt" and hasattr(ctypes, "windll")
		self._mci_fn = ctypes.windll.winmm.mciSendStringW if self._has_winmm else None  # type: ignore
		self._cmd_queue: "queue.Queue[Tuple[str, Any, Optional[threading.Event], List[Any]]]" = queue.Queue()
		self._state_lock = threading.RLock()
		self._paused = False
		self._abort_chunk = threading.Event()
		self._shutdown_flag = threading.Event()
		self._alias_counter = 0
		self._active_voice_alias: Optional[str] = None
		self._active_bed_alias: Optional[str] = None
		self._temp_scaled_wav: Optional[str] = None

		self._worker = threading.Thread(target=self._thread_main, name="GWM-WinMM-Audio", daemon=True)
		self._worker.start()

	@property
	def is_paused(self) -> bool:
		with self._state_lock:
			return self._paused

	def _mci(self, command: str) -> Tuple[int, str]:
		if self._mci_fn is None:
			return 0, "stopped"
		buf = ctypes.create_unicode_buffer(256)
		err = int(self._mci_fn(command, buf, 255, 0))
		return err, buf.value.strip().lower()

	def _call_on_mci_thread(self, op: str, arg: Any = None, timeout: float = 2.0) -> Any:
		if self._shutdown_flag.is_set():
			return False
		done = threading.Event()
		box: List[Any] = [None]
		self._cmd_queue.put((op, arg, done, box))
		done.wait(timeout=timeout)
		return box[0]

	def _prepare_wav_with_volume(self, wav_path: str, vol_pct: int) -> str:
		"""Scales 16-bit PCM WAV gain when vol_pct < 100 since WinMM `waveaudio` ignores `setaudio volume`."""
		clamped = max(10, min(100, int(vol_pct)))
		if clamped >= 99:
			return wav_path
		try:
			scaled_path = os.path.join(
				tempfile.gettempdir(),
				f"gwm_mci_vol_{os.getpid()}_{self._alias_counter}.wav",
			)
			render_wav_variant(
				wav_path,
				scaled_path,
				gain=clamped / 100.0,
				max_duration_seconds=None,
			)
			self._temp_scaled_wav = scaled_path
			return scaled_path
		except Exception:
			return wav_path

	def _cleanup_scaled_wav(self) -> None:
		tmp = self._temp_scaled_wav
		self._temp_scaled_wav = None
		if tmp and os.path.isfile(tmp):
			try:
				os.remove(tmp)
			except OSError:
				pass

	def _thread_main(self) -> None:
		while not self._shutdown_flag.is_set():
			try:
				op, arg, done_ev, box = self._cmd_queue.get(timeout=0.04)
			except queue.Empty:
				continue

			try:
				if op == "open_voice":
					audio_path, vol_pct = arg
					self._close_voice_on_thread()
					self._alias_counter += 1
					alias = f"gwm_voice_{self._alias_counter}"
					is_wav = str(audio_path).lower().endswith(".wav")
					play_path = self._prepare_wav_with_volume(str(audio_path), int(vol_pct)) if is_wav else str(audio_path)
					device_type = "waveaudio" if is_wav else "mpegvideo"
					err, _ = self._mci(f'open "{play_path}" type {device_type} alias {alias}')
					if err != 0 and is_wav:
						err, _ = self._mci(f'open "{play_path}" type mpegvideo alias {alias}')
					if err != 0:
						self._cleanup_scaled_wav()
						box[0] = None
					else:
						if not is_wav:
							mci_vol = max(0, min(1000, int(vol_pct) * 10))
							self._mci(f"setaudio {alias} volume to {mci_vol}")
						err_play, _ = self._mci(f"play {alias}")
						if err_play != 0:
							self._mci(f"close {alias}")
							self._cleanup_scaled_wav()
							box[0] = None
						else:
							self._active_voice_alias = alias
							if self._paused:
								self._mci(f"pause {alias}")
							box[0] = alias

				elif op == "poll_voice":
					alias = self._active_voice_alias
					if not alias or alias != arg:
						box[0] = "closed"
					else:
						err, mode = self._mci(f"status {alias} mode")
						box[0] = "stopped" if err != 0 else mode

				elif op == "close_voice":
					self._close_voice_on_thread()
					box[0] = True

				elif op == "start_bed":
					wav_path = str(arg)
					self._close_bed_on_thread()
					self._alias_counter += 1
					bed_alias = f"gwm_bed_{self._alias_counter}"
					err, _ = self._mci(f'open "{wav_path}" type mpegvideo alias {bed_alias}')
					if err == 0:
						self._mci(f"setaudio {bed_alias} volume to 1000")
						p_err, _ = self._mci(f"play {bed_alias} repeat")
						if p_err != 0:
							self._mci(f"play {bed_alias}")
						self._active_bed_alias = bed_alias
					else:
						err_w, _ = self._mci(f'open "{wav_path}" type waveaudio alias {bed_alias}')
						if err_w == 0:
							self._mci(f"play {bed_alias}")
							self._active_bed_alias = bed_alias
					box[0] = self._active_bed_alias is not None

				elif op == "stop_bed":
					self._close_bed_on_thread()
					box[0] = True

				elif op == "pause":
					with self._state_lock:
						self._paused = True
					if self._active_voice_alias:
						self._mci(f"pause {self._active_voice_alias}")
					if self._active_bed_alias:
						self._mci(f"pause {self._active_bed_alias}")
					box[0] = True

				elif op == "resume":
					with self._state_lock:
						self._paused = False
					if self._active_voice_alias:
						self._mci(f"resume {self._active_voice_alias}")
					if self._active_bed_alias:
						self._mci(f"resume {self._active_bed_alias}")
					box[0] = True

				elif op == "stop_all":
					with self._state_lock:
						self._paused = False
					self._close_voice_on_thread()
					self._close_bed_on_thread()
					box[0] = True

				elif op == "shutdown":
					self._close_voice_on_thread()
					self._close_bed_on_thread()
					box[0] = True
					if done_ev is not None:
						done_ev.set()
					return
			finally:
				if done_ev is not None:
					done_ev.set()

	def _close_voice_on_thread(self) -> None:
		alias = self._active_voice_alias
		self._active_voice_alias = None
		if alias:
			self._mci(f"stop {alias}")
			self._mci(f"close {alias}")
		self._cleanup_scaled_wav()

	def _close_bed_on_thread(self) -> None:
		alias = self._active_bed_alias
		self._active_bed_alias = None
		if alias:
			self._mci(f"stop {alias}")
			self._mci(f"close {alias}")

	def play_chunk_blocking(
		self,
		mp3_path: str,
		volume_pct: int,
		session_cancel: threading.Event,
	) -> bool:
		"""Plays a single audio chunk (MP3 or WAV) until natural completion or cancellation."""
		if not self._has_winmm:
			return False
		self._abort_chunk.clear()
		alias = self._call_on_mci_thread("open_voice", (mp3_path, volume_pct), timeout=3.0)
		if not alias:
			return False

		try:
			while not session_cancel.is_set() and not self._abort_chunk.is_set() and not self._shutdown_flag.is_set():
				mode = self._call_on_mci_thread("poll_voice", alias, timeout=1.0)
				if mode in ("playing", "paused", "seeking"):
					time.sleep(0.035)
					continue
				break
			return not session_cancel.is_set() and not self._abort_chunk.is_set()
		finally:
			self._call_on_mci_thread("close_voice", None, timeout=1.5)

	def start_bed(self, wav_path: str) -> None:
		if self._has_winmm and wav_path and os.path.isfile(wav_path):
			self._call_on_mci_thread("start_bed", wav_path, timeout=2.0)

	def stop_bed(self) -> None:
		if self._has_winmm:
			self._call_on_mci_thread("stop_bed", None, timeout=1.5)

	def pause(self) -> bool:
		return bool(self._call_on_mci_thread("pause", None, timeout=1.5))

	def resume(self) -> bool:
		return bool(self._call_on_mci_thread("resume", None, timeout=1.5))

	def stop(self) -> None:
		self._abort_chunk.set()
		self._call_on_mci_thread("stop_all", None, timeout=1.5)

	def shutdown(self) -> None:
		self._abort_chunk.set()
		self._call_on_mci_thread("shutdown", None, timeout=1.5)
		self._shutdown_flag.set()


class VoiceAudioCache:
	"""Session disk cache in `tempfile.gettempdir()/gwm_voice_cache` keyed by provider, variant, voice, rate & text."""

	def __init__(self, cache_dir: Optional[str] = None) -> None:
		self.cache_dir = cache_dir or os.path.join(tempfile.gettempdir(), "gwm_voice_cache")
		self._lock = threading.RLock()

	@staticmethod
	def make_key(
		text: str,
		voice: str,
		rate_pct: int,
		provider_id: str = "edge",
		ext: str = "mp3",
		variant: str = "",
	) -> str:
		rate_str = format_rate_str(rate_pct)
		payload = f"v3|{provider_id}|{ext}|{variant}|{voice}|{rate_str}|{text.strip()}".encode("utf-8")
		return hashlib.sha256(payload).hexdigest()[:28]

	def get_path(
		self,
		text: str,
		voice: str,
		rate_pct: int,
		provider_id: str = "edge",
		ext: str = "mp3",
		variant: str = "",
	) -> Optional[str]:
		key = self.make_key(text, voice, rate_pct, provider_id, ext, variant)
		candidate = os.path.join(self.cache_dir, f"{key}.{ext}")
		with self._lock:
			if os.path.isfile(candidate) and os.path.getsize(candidate) > 64:
				return candidate
		return None

	def put_bytes(
		self,
		text: str,
		voice: str,
		rate_pct: int,
		audio_bytes: bytes,
		provider_id: str = "edge",
		ext: str = "mp3",
		variant: str = "",
	) -> str:
		key = self.make_key(text, voice, rate_pct, provider_id, ext, variant)
		with self._lock:
			os.makedirs(self.cache_dir, exist_ok=True)
			dest = os.path.join(self.cache_dir, f"{key}.{ext}")
			tmp = f"{dest}.tmp.{threading.get_ident()}"
			with open(tmp, "wb") as fp:
				fp.write(audio_bytes)
			os.replace(tmp, dest)
			return dest

	def prepare_soft_bed_wav(self, source_wav_path: str, gain: float = 0.15) -> Optional[str]:
		"""Renders a 15% soft background WAV variant inside `gwm_voice_cache` for radio bed mode."""
		if not source_wav_path or not os.path.isfile(source_wav_path):
			return None
		with self._lock:
			os.makedirs(self.cache_dir, exist_ok=True)
			base = os.path.splitext(os.path.basename(source_wav_path))[0]
			bed_dest = os.path.join(self.cache_dir, f"_bed15_{base}.wav")
			try:
				src_mtime = os.stat(source_wav_path).st_mtime_ns
				if os.path.isfile(bed_dest) and os.stat(bed_dest).st_mtime_ns >= src_mtime:
					return bed_dest
				render_wav_variant(source_wav_path, bed_dest, gain=gain, max_duration_seconds=None)
				return bed_dest
			except Exception:
				return None

	def cleanup(self) -> None:
		"""Deletes all cached voice audio and temporary ambience files upon NVDA exit."""
		with self._lock:
			if os.path.isdir(self.cache_dir):
				try:
					shutil.rmtree(self.cache_dir, ignore_errors=True)
				except Exception:
					pass


class NeuralVoiceNarrator:
	"""High-level coordinator for pipelined neural TTS narration, radio ambience, and audio export."""

	def __init__(
		self,
		sound_manager: Optional[WeatherSoundManager] = None,
		tts_client: Optional[EdgeNeuralTTSClient] = None,
		player_backend: Optional[Mp3PlaybackBackend] = None,
		cache: Optional[VoiceAudioCache] = None,
		cancel_speech_fn: Optional[Callable[[], None]] = None,
		max_chunk_chars: int = 480,
		intro_seconds: float = 2.8,
		provider_factory: Optional[Callable[..., BaseProvider]] = None,
		music_controller: Optional[BroadcastMusicBedController] = None,
	) -> None:
		self.sound_manager = sound_manager
		self.tts_client = tts_client or EdgeNeuralTTSClient()
		self._provider_factory = provider_factory
		self._static_provider: BaseProvider = EdgeProvider(client=self.tts_client)
		self._edge_provider: Optional[BaseProvider] = None
		self.player: Mp3PlaybackBackend = player_backend or WinMMMp3Player()
		self.music_controller = music_controller or BroadcastMusicBedController()
		self.cache = cache or VoiceAudioCache()
		self._cancel_speech_fn = cancel_speech_fn
		self.max_chunk_chars = max(120, int(max_chunk_chars))
		self.intro_seconds = max(0.0, float(intro_seconds))

		self._lock = threading.RLock()
		self._session_id = 0
		self._cancel_event: Optional[threading.Event] = None
		self._active = False
		self._paused = False

		# Saved state of latest narration for `NVDA+W` -> `K` (.mp3 / .wav / mixed broadcast export)
		self._last_chunks: List[str] = []
		self._last_voice: str = DEFAULT_ARABIC_VOICE
		self._last_rate_pct: int = 0
		self._last_volume_pct: int = 90
		self._last_title_slug: str = "weather_bulletin"
		self._last_provider: BaseProvider = self._static_provider
		self._last_files: List[str] = []
		self._last_music_track_path: Optional[str] = None
		self._last_music_intro_outro: bool = True
		self._last_music_intro_vol_pct: int = 50
		self._last_music_duck_vol_pct: int = 12

	@property
	def provider(self) -> BaseProvider:
		"""Active speech provider, re-evaluated on each narration so settings apply immediately."""
		if self._provider_factory is not None:
			try:
				prov = self._provider_factory()
				if prov is not None:
					return prov
			except Exception as exc:
				self._log_failure("provider factory failed", exc)
		return self._static_provider

	def edge_fallback(self) -> BaseProvider:
		"""Built-in Microsoft Edge neural fallback provider."""
		if self._edge_provider is None:
			self._edge_provider = EdgeProvider(client=self.tts_client)
		return self._edge_provider

	@staticmethod
	def _notify(on_notice: Optional[Callable[[str], None]], code: str) -> None:
		if on_notice is None:
			return
		try:
			on_notice(code)
		except Exception:
			pass

	@staticmethod
	def _log_failure(message: str, exc: Optional[BaseException] = None) -> None:
		"""Logs only the exception class name — never an API key, URL, header, or body."""
		if log is None:
			return
		try:
			detail = type(exc).__name__ if exc is not None else ""
			log.warning(f"GWM narrator: {message} {detail}".strip())
		except Exception:
			pass

	@property
	def is_active(self) -> bool:
		with self._lock:
			return self._active

	@property
	def is_paused(self) -> bool:
		with self._lock:
			return self._active and self._paused

	@property
	def has_exportable_narration(self) -> bool:
		with self._lock:
			return len(self._last_chunks) > 0

	@property
	def last_title_slug(self) -> str:
		with self._lock:
			return self._last_title_slug

	@property
	def last_audio_extension(self) -> str:
		"""Returns `'wav'` when the latest narration used a WAV provider (Gemini), otherwise `'mp3'`."""
		with self._lock:
			ext = getattr(self._last_provider, "audio_ext", "mp3")
			return "wav" if str(ext).lower() == "wav" else "mp3"

	@property
	def last_music_track_path(self) -> Optional[str]:
		with self._lock:
			return self._last_music_track_path

	def select_voice(
		self,
		text: str,
		language_pref: str,
		arabic_voice: str = DEFAULT_ARABIC_VOICE,
		english_voice: str = DEFAULT_ENGLISH_VOICE,
		provider: Optional[BaseProvider] = None,
	) -> Tuple[str, str]:
		"""Returns `(voice_id, resolved_lang)` matching the script language and active provider."""
		from .weather_data import resolve_language_code

		prov = provider or self.provider
		pref_norm = (language_pref or "auto").strip().lower()
		if pref_norm in ("es", "fr", "tr"):
			resolved_lang = pref_norm
		elif pref_norm in ("ar", "en"):
			resolved_lang = pref_norm
		else:
			is_ar = detect_is_arabic(text, language_pref)
			if is_ar:
				resolved_lang = "ar"
			else:
				auto_code = resolve_language_code("auto")
				resolved_lang = auto_code if auto_code in ("es", "fr", "tr") else "en"

		try:
			if resolved_lang == "ar":
				valid = {vid for vid, _lbl in prov.voices("ar")}
				v = arabic_voice if arabic_voice in valid else prov.default_voice("ar")
				return v, "ar"
			if resolved_lang in ("es", "fr", "tr"):
				return prov.default_voice(resolved_lang), resolved_lang
			valid_en = {vid for vid, _lbl in prov.voices("en")}
			v_en = english_voice if english_voice in valid_en else prov.default_voice("en")
			return v_en, "en"
		except Exception as exc:
			self._log_failure("voice selection failed", exc)
			return (DEFAULT_ARABIC_VOICE if resolved_lang == "ar" else DEFAULT_ENGLISH_VOICE), resolved_lang

	def _synthesize_or_get_cached(
		self,
		chunk_text: str,
		voice: str,
		rate_pct: int,
		cancel_event: Optional[threading.Event] = None,
		provider: Optional[BaseProvider] = None,
	) -> str:
		prov = provider or self.provider
		ext = getattr(prov, "audio_ext", "mp3")
		variant = getattr(prov, "cache_variant", "")
		cached_path = self.cache.get_path(chunk_text, voice, rate_pct, prov.id, ext, variant)
		if cached_path is not None:
			return cached_path

		audio_bytes = prov.synthesize(
			text=chunk_text,
			voice=voice,
			rate_pct=rate_pct,
			cancel_check=(lambda: cancel_event.is_set()) if cancel_event is not None else None,
		)
		return self.cache.put_bytes(chunk_text, voice, rate_pct, audio_bytes, prov.id, ext, variant)

	def narrate_text(
		self,
		raw_text: str,
		language_pref: str = "auto",
		arabic_voice: str = DEFAULT_ARABIC_VOICE,
		english_voice: str = DEFAULT_ENGLISH_VOICE,
		edge_arabic_voice: Optional[str] = None,
		edge_english_voice: Optional[str] = None,
		rate_pct: int = 0,
		volume_pct: int = 90,
		ambience_mode: str = "intro",
		weather_sound_category: Optional[str] = None,
		weather_sound_volume: str = "medium",
		music_track_path: Optional[str] = None,
		music_intro_outro_enabled: bool = True,
		music_intro_volume_pct: int = 50,
		music_duck_volume_pct: int = 12,
		title_slug: str = "weather_bulletin",
		on_fallback: Optional[Callable[[str, str], None]] = None,
		on_complete: Optional[Callable[[], None]] = None,
		on_notice: Optional[Callable[[str], None]] = None,
		provider: Optional[BaseProvider] = None,
	) -> bool:
		"""Starts pipelined online neural narration in background threads.

		Returns True if narration pipeline started, False if input text was empty.
		"""
		fallback_ar = edge_arabic_voice or (
			arabic_voice if arabic_voice in VALID_ARABIC_VOICE_IDS else DEFAULT_ARABIC_VOICE
		)
		fallback_en = edge_english_voice or (
			english_voice if english_voice in VALID_ENGLISH_VOICE_IDS else DEFAULT_ENGLISH_VOICE
		)

		prov = provider or self.provider
		if getattr(prov, "needs_api_key", False) and not prov.has_credentials():
			notice_code = (
				"elevenlabs_missing_voice"
				if (prov.id == "elevenlabs" and bool(getattr(getattr(prov, "client", None), "api_key", "")))
				else "provider_no_key"
			)
			self._notify(on_notice, notice_code)
			prov = self.edge_fallback()
			arabic_voice = fallback_ar
			english_voice = fallback_en

		voice_id, resolved_lang = self.select_voice(
			raw_text,
			language_pref=language_pref,
			arabic_voice=arabic_voice,
			english_voice=english_voice,
			provider=prov,
		)
		normalized = normalize_for_broadcast_tts(raw_text, language=resolved_lang)
		chunks = split_into_broadcast_chunks(normalized, max_chars=self.max_chunk_chars)
		if not chunks:
			return False

		self.stop()

		use_music_bed = bool(music_track_path and os.path.isfile(music_track_path))
		if use_music_bed:
			cancel_nvda_speech(self._cancel_speech_fn)

		cancel_ev = threading.Event()
		with self._lock:
			self._session_id += 1
			session_id = self._session_id
			self._cancel_event = cancel_ev
			self._active = True
			self._paused = False
			self._last_chunks = list(chunks)
			self._last_voice = voice_id
			self._last_rate_pct = int(rate_pct)
			self._last_volume_pct = int(volume_pct)
			self._last_title_slug = title_slug or "weather_bulletin"
			self._last_provider = prov
			self._last_files = []
			self._last_music_track_path = music_track_path if use_music_bed else None
			self._last_music_intro_outro = bool(music_intro_outro_enabled)
			self._last_music_intro_vol_pct = int(music_intro_volume_pct)
			self._last_music_duck_vol_pct = int(music_duck_volume_pct)

		amb_mode = ambience_mode if ambience_mode in VALID_AMBIENCE_MODES else "none"
		chunk_queue: "queue.Queue[Tuple[int, Optional[str], Optional[Exception]]]" = queue.Queue()

		def _producer() -> None:
			active_prov = prov
			active_voice = voice_id
			fell_back = False
			for idx, ch_txt in enumerate(chunks):
				if cancel_ev.is_set():
					break
				path: Optional[str] = None
				err: Optional[Exception] = None
				try:
					path = self._synthesize_or_get_cached(
						chunk_text=ch_txt,
						voice=active_voice,
						rate_pct=rate_pct,
						cancel_event=cancel_ev,
						provider=active_prov,
					)
				except Exception as exc:
					err = exc
					if active_prov.id != "edge" and not fell_back and not cancel_ev.is_set():
						fell_back = True
						edge_prov = self.edge_fallback()
						try:
							edge_voice, _lang = self.select_voice(
								ch_txt,
								language_pref=resolved_lang,
								arabic_voice=fallback_ar,
								english_voice=fallback_en,
								provider=edge_prov,
							)
							path = self._synthesize_or_get_cached(
								chunk_text=ch_txt,
								voice=edge_voice,
								rate_pct=rate_pct,
								cancel_event=cancel_ev,
								provider=edge_prov,
							)
							self._log_failure("provider failed, continuing with Edge", exc)
							self._notify(on_notice, "provider_failed")
							active_prov = edge_prov
							active_voice = edge_voice
							with self._lock:
								if self._session_id == session_id:
									self._last_provider = edge_prov
									self._last_voice = edge_voice
							err = None
						except Exception as exc2:
							err = exc2
				if path is None:
					chunk_queue.put((idx, None, err))
					break
				chunk_queue.put((idx, path, None))

		def _consumer() -> None:
			intro_started_at: Optional[float] = None
			music_started_at: Optional[float] = None
			music_active = False
			bed_started = False
			completed_all_chunks = False
			try:
				if use_music_bed and music_track_path:
					if self.music_controller.start_broadcast_bed(
						track_filepath=music_track_path,
						intro_enabled=bool(music_intro_outro_enabled and self.intro_seconds > 0),
						intro_volume_pct=music_intro_volume_pct,
						duck_volume_pct=music_duck_volume_pct,
					):
						music_active = True
						music_started_at = time.monotonic()

				if (
					amb_mode == "intro"
					and weather_sound_category
					and self.sound_manager is not None
					and self.intro_seconds > 0
				):
					if self.sound_manager.play_category(
						weather_sound_category,
						volume=weather_sound_volume,
						duration_preset="short",
					):
						intro_started_at = time.monotonic()

				for expected_idx in range(len(chunks)):
					if cancel_ev.is_set():
						break

					_idx, audio_path, err = chunk_queue.get()
					if cancel_ev.is_set():
						break

					if err is not None or not audio_path:
						if expected_idx == 0:
							if music_active:
								self.music_controller.stop()
								music_active = False
							if self.sound_manager is not None and self.sound_manager.is_playing:
								self.sound_manager.stop()
							if on_fallback is not None:
								on_fallback(str(err or "offline"), normalized)
						break

					if expected_idx == 0:
						if music_active and music_started_at is not None:
							self.music_controller.complete_intro_and_duck(
								started_at=music_started_at,
								cancel_event=cancel_ev,
								intro_seconds=self.intro_seconds if music_intro_outro_enabled else 0.0,
								duck_ramp_seconds=0.60,
							)
							if self.sound_manager is not None and self.sound_manager.is_playing:
								self.sound_manager.stop()
						elif intro_started_at is not None:
							elapsed = time.monotonic() - intro_started_at
							remain = self.intro_seconds - elapsed
							if remain > 0.05:
								cancel_ev.wait(timeout=remain)
							if self.sound_manager is not None and self.sound_manager.is_playing:
								self.sound_manager.stop()
						if cancel_ev.is_set():
							break

						cancel_nvda_speech(self._cancel_speech_fn)

						# Only start weather sound bed if music bed is NOT active (avoid clashing two continuous beds)
						if (
							not music_active
							and amb_mode == "bed"
							and weather_sound_category
							and self.sound_manager is not None
						):
							wav_getter = getattr(self.sound_manager, "get_wav_sound_path", None)
							src_wav = (
								wav_getter(weather_sound_category)
								if callable(wav_getter)
								else self.sound_manager.get_sound_path(weather_sound_category)
							)
							bed_wav = self.cache.prepare_soft_bed_wav(src_wav, gain=0.15) if src_wav else None
							if bed_wav:
								self.player.start_bed(bed_wav)
								bed_started = True

					ok = self.player.play_chunk_blocking(
						mp3_path=audio_path,
						volume_pct=volume_pct,
						session_cancel=cancel_ev,
					)
					if ok:
						with self._lock:
							if self._session_id == session_id:
								self._last_files.append(audio_path)
					if not ok or cancel_ev.is_set():
						break
				else:
					completed_all_chunks = True

				if music_active and completed_all_chunks and not cancel_ev.is_set():
					self.music_controller.play_outro_and_stop(
						cancel_event=cancel_ev,
						outro_enabled=bool(music_intro_outro_enabled),
						swell_seconds=2.0,
						fade_out_seconds=1.5,
					)
					music_active = False
			finally:
				if music_active:
					self.music_controller.stop()
				if bed_started:
					self.player.stop_bed()
				with self._lock:
					if self._session_id == session_id:
						self._active = False
						self._paused = False
				if on_complete is not None and not cancel_ev.is_set():
					try:
						on_complete()
					except Exception:
						pass

		threading.Thread(target=_producer, name="GWM-NarratorProducer", daemon=True).start()
		threading.Thread(target=_consumer, name="GWM-NarratorConsumer", daemon=True).start()
		return True

	def toggle_pause(self) -> Optional[bool]:
		"""Synchronously pauses or resumes both the human narrator and the broadcast music bed."""
		with self._lock:
			if not self._active:
				return None
			want_pause = not self._paused

		if want_pause:
			cancel_nvda_speech(self._cancel_speech_fn)
			self.player.pause()
			self.music_controller.pause()
			with self._lock:
				self._paused = True
			return True

		cancel_nvda_speech(self._cancel_speech_fn)
		self.player.resume()
		self.music_controller.resume()
		with self._lock:
			self._paused = False
		return False

	def stop(self) -> bool:
		"""Immediately stops active narration, broadcast background music, and radio ambience."""
		with self._lock:
			was_active = self._active
			ev = self._cancel_event
			self._active = False
			self._paused = False
			self._cancel_event = None

		if ev is not None:
			ev.set()
		self.player.stop()
		stopped_music = self.music_controller.stop()
		if (was_active or stopped_music) and self.sound_manager is not None and self.sound_manager.is_playing:
			self.sound_manager.stop()
		return bool(was_active or stopped_music)

	def export_last_mp3(self, dest_filepath: str) -> str:
		"""Exports the complete latest narration into a single unified `.mp3` or `.wav` file."""
		with self._lock:
			chunks = list(self._last_chunks)
			files = list(self._last_files)
			voice = self._last_voice
			rate_pct = self._last_rate_pct
			prov = self._last_provider

		if not chunks:
			raise EdgeTTSError("No narrated weather bulletin is available to export yet.")

		target_ext = "wav" if str(getattr(prov, "audio_ext", "mp3")).lower() == "wav" else "mp3"
		has_uniform_cached_files = (
			len(files) == len(chunks)
			and all(os.path.isfile(f) and f.lower().endswith(f".{target_ext}") for f in files)
		)
		if not has_uniform_cached_files:
			files = [
				self._synthesize_or_get_cached(ch, voice=voice, rate_pct=rate_pct, provider=prov)
				for ch in chunks
			]

		base, given_ext = os.path.splitext(dest_filepath)
		if given_ext.lower() == f".{target_ext}":
			final_dest = dest_filepath
		else:
			final_dest = f"{base}.{target_ext}"

		os.makedirs(os.path.dirname(os.path.abspath(final_dest)) or ".", exist_ok=True)
		if target_ext == "wav":
			self._concat_wav(files, final_dest)
		else:
			self._concat_bytes(files, final_dest)
		return final_dest

	@staticmethod
	def _concat_bytes(parts: List[str], dest: str) -> None:
		tmp = f"{dest}.tmp.{threading.get_ident()}"
		with open(tmp, "wb") as out_fp:
			for part in parts:
				with open(part, "rb") as in_fp:
					shutil.copyfileobj(in_fp, out_fp)
		os.replace(tmp, dest)

	@staticmethod
	def _concat_wav(parts: List[str], dest: str) -> None:
		with wave.open(parts[0], "rb") as first:
			params = first.getparams()
		tmp = f"{dest}.tmp.{threading.get_ident()}"
		with wave.open(tmp, "wb") as out:
			out.setparams(params)
			for part in parts:
				with wave.open(part, "rb") as src:
					out.writeframes(src.readframes(src.getnframes()))
		os.replace(tmp, dest)

	def export_last_broadcast_mix(
		self,
		dest_filepath: str,
		music_track_path: Optional[str] = None,
		intro_outro_enabled: Optional[bool] = None,
		intro_volume_pct: Optional[int] = None,
		duck_volume_pct: Optional[int] = None,
	) -> str:
		"""Exports the latest narration mixed with Intro, Auto-Ducked Stereo music loop, and Outro."""
		with self._lock:
			chunks = list(self._last_chunks)
			files = list(self._last_files)
			voice = self._last_voice
			rate_pct = self._last_rate_pct
			vol_pct = self._last_volume_pct
			prov = self._last_provider
			saved_track = self._last_music_track_path
			saved_io = self._last_music_intro_outro
			saved_intro_vol = self._last_music_intro_vol_pct
			saved_duck_vol = self._last_music_duck_vol_pct

		if not chunks:
			raise EdgeTTSError("No narrated weather bulletin is available to export yet.")

		track = music_track_path or saved_track
		if not track or not os.path.isfile(track):
			raise EdgeTTSError("No broadcast music track is available for mixing.")

		target_ext = "wav" if str(getattr(prov, "audio_ext", "mp3")).lower() == "wav" else "mp3"
		has_uniform_cached_files = (
			len(files) == len(chunks)
			and all(os.path.isfile(f) and f.lower().endswith(f".{target_ext}") for f in files)
		)
		if not has_uniform_cached_files:
			files = [
				self._synthesize_or_get_cached(ch, voice=voice, rate_pct=rate_pct, provider=prov)
				for ch in chunks
			]

		return export_mixed_broadcast_audio(
			voice_chunk_files=files,
			music_track_path=track,
			dest_filepath=dest_filepath,
			voice_volume_pct=vol_pct,
			intro_volume_pct=saved_intro_vol if intro_volume_pct is None else int(intro_volume_pct),
			duck_volume_pct=saved_duck_vol if duck_volume_pct is None else int(duck_volume_pct),
			intro_outro_enabled=saved_io if intro_outro_enabled is None else bool(intro_outro_enabled),
			intro_seconds=self.intro_seconds,
		)

	def terminate(self) -> None:
		"""Stops active narration and music bed, shuts down WinMM worker thread, and purges cached files."""
		self.stop()
		self.music_controller.stop()
		self.player.shutdown()
		self.cache.cleanup()

	def narrate_dialogue(
		self,
		turns: Sequence[Any],
		language_pref: str = "auto",
		host_arabic_voice: str = DEFAULT_ARABIC_VOICE,
		analyst_arabic_voice: str = "ar-SA-ZariyahNeural",
		host_english_voice: str = DEFAULT_ENGLISH_VOICE,
		analyst_english_voice: str = "en-US-AvaNeural",
		edge_host_ar: str = DEFAULT_ARABIC_VOICE,
		edge_analyst_ar: str = "ar-SA-ZariyahNeural",
		edge_host_en: str = DEFAULT_ENGLISH_VOICE,
		edge_analyst_en: str = "en-US-AvaNeural",
		rate_pct: int = 0,
		volume_pct: int = 90,
		ambience_mode: str = "intro",
		weather_sound_category: Optional[str] = None,
		weather_sound_volume: str = "medium",
		music_track_path: Optional[str] = None,
		music_intro_outro_enabled: bool = True,
		music_intro_volume_pct: int = 50,
		music_duck_volume_pct: int = 12,
		title_slug: str = "two_host_bulletin",
		on_fallback: Optional[Callable[[str, str], None]] = None,
		on_notice: Optional[Callable[[str], None]] = None,
	) -> bool:
		"""Plays a two-host dialogue with independent Host/Analyst voices, pipelining, and music ducking."""
		turn_pairs: List[Tuple[str, str]] = []
		for t in turns or ():
			spk = str(getattr(t, "speaker", "host") or "host").strip().lower()
			txt = str(getattr(t, "text", "") or "").strip()
			if txt:
				turn_pairs.append(("analyst" if spk == "analyst" else "host", txt))
		if not turn_pairs:
			return False

		full_plain = "\n\n".join(txt for _s, txt in turn_pairs)
		is_ar = detect_is_arabic(full_plain, language_pref)
		lang_code = "ar" if is_ar else "en"
		norm_pairs: List[Tuple[str, str]] = []
		for spk, txt in turn_pairs:
			norm_txt = normalize_for_broadcast_tts(txt, language=lang_code)
			for sub in split_into_broadcast_chunks(norm_txt, max_chars=520):
				if sub.strip():
					norm_pairs.append((spk, sub.strip()))
		if not norm_pairs:
			return False

		self.stop()

		active_prov = self.provider
		edge_prov = self.edge_fallback()
		if active_prov.needs_api_key and not active_prov.has_credentials():
			self._notify(on_notice, "provider_no_key")
			active_prov = edge_prov

		host_v, resolved_dlg_lang = self.select_voice(
			full_plain, language_pref, host_arabic_voice, host_english_voice, provider=active_prov
		)
		if resolved_dlg_lang in ("es", "fr", "tr"):
			avail_act = [vid for vid, _lbl in active_prov.voices(resolved_dlg_lang)]
			analyst_v = next((v for v in avail_act if v != host_v), host_v)
		else:
			analyst_v, _ = self.select_voice(
				full_plain, language_pref, analyst_arabic_voice, analyst_english_voice, provider=active_prov
			)
			if analyst_v == host_v:
				avail_act = [vid for vid, _lbl in active_prov.voices(resolved_dlg_lang)]
				analyst_v = next((v for v in avail_act if v != host_v), host_v)

		e_host_v, _ = self.select_voice(
			full_plain, language_pref, edge_host_ar, edge_host_en, provider=edge_prov
		)
		if resolved_dlg_lang in ("es", "fr", "tr"):
			avail_edge = [vid for vid, _lbl in edge_prov.voices(resolved_dlg_lang)]
			e_analyst_v = next((v for v in avail_edge if v != e_host_v), e_host_v)
		else:
			e_analyst_v, _ = self.select_voice(
				full_plain, language_pref, edge_analyst_ar, edge_analyst_en, provider=edge_prov
			)
			if e_analyst_v == e_host_v:
				avail_edge = [vid for vid, _lbl in edge_prov.voices(resolved_dlg_lang)]
				e_analyst_v = next((v for v in avail_edge if v != e_host_v), e_host_v)

		cancel_ev = threading.Event()
		with self._lock:
			self._session_id += 1
			session_id = self._session_id
			self._cancel_event = cancel_ev
			self._active = True
			self._paused = False
			self._last_chunks = [txt for _s, txt in norm_pairs]
			self._last_voice = host_v
			self._last_rate_pct = rate_pct
			self._last_volume_pct = volume_pct
			self._last_title_slug = title_slug
			self._last_provider = active_prov
			self._last_files = []
			self._last_music_track_path = music_track_path
			self._last_music_intro_outro = bool(music_intro_outro_enabled)
			self._last_music_intro_vol_pct = int(music_intro_volume_pct)
			self._last_music_duck_vol_pct = int(music_duck_volume_pct)

		use_music = bool(music_track_path and os.path.isfile(music_track_path))
		chunk_queue: "queue.Queue[Tuple[int, Optional[str], Optional[Exception]]]" = queue.Queue(maxsize=2)

		def _producer() -> None:
			nonlocal active_prov, host_v, analyst_v
			for idx, (spk, chunk_text) in enumerate(norm_pairs):
				if cancel_ev.is_set():
					break
				v_use = host_v if spk == "host" else analyst_v
				path: Optional[str] = None
				err: Optional[Exception] = None
				try:
					path = self._synthesize_or_get_cached(
						chunk_text, v_use, rate_pct, cancel_event=cancel_ev, provider=active_prov
					)
				except Exception as exc:
					err = exc
					if not cancel_ev.is_set() and active_prov.id != "edge":
						try:
							ev_use = e_host_v if spk == "host" else e_analyst_v
							path = self._synthesize_or_get_cached(
								chunk_text, ev_use, rate_pct, cancel_event=cancel_ev, provider=edge_prov
							)
							self._log_failure("dialogue provider failed, continuing with Edge", exc)
							self._notify(on_notice, "provider_failed")
							active_prov = edge_prov
							host_v, analyst_v = e_host_v, e_analyst_v
							err = None
						except Exception as exc2:
							err = exc2
				if path is None:
					chunk_queue.put((idx, None, err))
					break
				chunk_queue.put((idx, path, None))

		def _consumer() -> None:
			music_started_at: Optional[float] = None
			music_active = False
			completed = False
			try:
				if use_music and music_track_path:
					if self.music_controller.start_broadcast_bed(
						track_filepath=music_track_path,
						intro_enabled=bool(music_intro_outro_enabled and self.intro_seconds > 0),
						intro_volume_pct=music_intro_volume_pct,
						duck_volume_pct=music_duck_volume_pct,
					):
						music_active = True
						music_started_at = time.monotonic()

				for expected_idx in range(len(norm_pairs)):
					if cancel_ev.is_set():
						break
					_i, audio_path, err = chunk_queue.get()
					if cancel_ev.is_set():
						break
					if err is not None or not audio_path:
						if expected_idx == 0:
							if music_active:
								self.music_controller.stop()
								music_active = False
							if on_fallback is not None:
								on_fallback(str(err or "offline"), full_plain)
						break
					if expected_idx == 0:
						if music_active and music_started_at is not None:
							self.music_controller.complete_intro_and_duck(
								started_at=music_started_at,
								cancel_event=cancel_ev,
								intro_seconds=self.intro_seconds if music_intro_outro_enabled else 0.0,
								duck_ramp_seconds=0.60,
							)
						if cancel_ev.is_set():
							break
						cancel_nvda_speech(self._cancel_speech_fn)

					ok = self.player.play_chunk_blocking(
						mp3_path=audio_path,
						volume_pct=volume_pct,
						session_cancel=cancel_ev,
					)
					if ok:
						with self._lock:
							if self._session_id == session_id:
								self._last_files.append(audio_path)
					if not ok or cancel_ev.is_set():
						break
				else:
					completed = True

				if music_active and completed and not cancel_ev.is_set():
					self.music_controller.play_outro_and_stop(
						cancel_event=cancel_ev,
						outro_enabled=bool(music_intro_outro_enabled),
						swell_seconds=2.0,
						fade_out_seconds=1.5,
					)
					music_active = False
			finally:
				if music_active:
					self.music_controller.stop()
				with self._lock:
					if self._session_id == session_id:
						self._active = False
						self._paused = False

		threading.Thread(target=_producer, daemon=True, name="GWM-DialogueProducer").start()
		threading.Thread(target=_consumer, daemon=True, name="GWM-DialogueConsumer").start()
		return True
