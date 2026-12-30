# -*- coding: utf-8 -*-
"""Broadcast Background Music Bed Engine, Auto-Ducking Controller, Smart Mode Selector, and Studio Mixer (v1.6.0).

Features:
  - Dynamic discovery of all `.wav` and `.mp3` tracks inside `sounds/music/` (both built-in
    44.1/48 kHz Stereo mastered tracks and any custom tracks added manually by the user).
  - Real-time dual-channel broadcast music bed playback via native Windows `winmm.dll`:
      * `waveOutOpen` 40ms ring-buffer PCM streamer for `.wav` tracks with sample-accurate
        volume ramping (Intro -> Auto-Ducking -> Seamless Loop -> Outro Swell & Fade-out)
        and sub-millisecond Pause / Resume / Immediate Stop.
      * `mciSendStringW` (`mpegvideo` repeat + stepped `setaudio volume` ramps) fallback
        when a user manually adds a custom `.mp3` file to `sounds/music/`.
  - 4 Broadcast Music Modes (+ Off):
      1. `news`   - News Studio (formal broadcast theme)
      2. `calm`   - Calm / Morning (gentle atmospheric bed)
      3. `severe` - Severe Weather Alert (dramatic warning bed)
      4. `smart`  - Smart Auto-Select (switches automatically to `severe` on severe weather
                    warnings / deep lows, `calm` on peaceful mornings/clear skies, else `news`)
  - Full Broadcast Studio Exporter (`export_mixed_broadcast_audio`): mixes narrator speech
    chunks (WAV or MP3 decoded via Windows `msacm32.dll` / `ffmpeg`) with Intro, Ducked
    looped Stereo music, and Outro into a single broadcast-ready audio file.
"""

from __future__ import annotations

from array import array
import ctypes
from dataclasses import dataclass
import math
import os
import queue
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Tuple
import wave

MUSIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds", "music")
SUPPORTED_MUSIC_EXTENSIONS = (".wav", ".mp3")

MUSIC_MODES: Tuple[str, ...] = ("off", "news", "calm", "severe", "smart")

DEFAULT_NEWS_TRACK = "Placeit_World_01"
DEFAULT_CALM_TRACK = "Serene_View"
DEFAULT_SEVERE_TRACK = "Vastness"

# Severe weather WMO codes (heavy rain, freezing rain, heavy snow, thunderstorms)
SEVERE_WMO_CODES = frozenset({65, 67, 75, 82, 85, 86, 95, 96, 99})
CALM_WMO_CODES = frozenset({0, 1, 2})

_SEVERE_TEXT_KEYWORDS = (
	"تحذير",
	"تنبيه جوي",
	"عاصفة",
	"عواصف رعدية",
	"منخفض جوي عميق",
	"هبوط حاد",
	"أمطار غزيرة",
	"سيول",
	"رياح عاتية",
	"شديدة السرعة",
	"غبار كثيف",
	"عاصفة ترابية",
	"موجة حر",
	"صقيع",
	"severe",
	"warning",
	"alert",
	"thunderstorm",
	"deep low",
	"rapid pressure drop",
	"heavy rain",
	"downpour",
	"gale",
	"damaging wind",
	"dust storm",
	"extreme heat",
	"frost",
)


@dataclass(frozen=True)
class MusicTrack:
	"""Metadata for a discovered background music track in `sounds/music/`."""

	track_id: str
	display_name: str
	filepath: str
	ext: str


def format_track_display_name(track_id: str) -> str:
	"""Formats `New_Bass_01` into human-friendly `New Bass 01`."""
	cleaned = re.sub(r"[_]+", " ", track_id).strip()
	return cleaned or track_id


def discover_music_tracks(music_dir: str = MUSIC_DIR) -> List[MusicTrack]:
	"""Dynamically discovers all `.wav` and `.mp3` music tracks from persistent audio packs and `sounds/music/`."""
	search_dirs: List[str] = []
	if os.path.abspath(music_dir) == os.path.abspath(MUSIC_DIR):
		try:
			from .audio_packs import get_music_pack_dir

			pack_dir = get_music_pack_dir()
			if os.path.isdir(pack_dir):
				search_dirs.append(pack_dir)
		except Exception:
			pass
	if os.path.isdir(music_dir):
		search_dirs.append(music_dir)

	if not search_dirs:
		return []

	by_id: Dict[str, MusicTrack] = {}
	for directory in search_dirs:
		for fname in sorted(os.listdir(directory)):
			full_path = os.path.join(directory, fname)
			if not os.path.isfile(full_path):
				continue
			stem, raw_ext = os.path.splitext(fname)
			ext_low = raw_ext.lower()
			if ext_low not in SUPPORTED_MUSIC_EXTENSIONS or not stem:
				continue
			ext_clean = ext_low.lstrip(".")
			existing = by_id.get(stem)
			if existing is not None:
				# Prefer persistent pack (searched first) or lossless `.wav` within the same priority
				if os.path.dirname(existing.filepath) != directory:
					continue
				if existing.ext == "wav":
					continue
			by_id[stem] = MusicTrack(
				track_id=stem,
				display_name=format_track_display_name(stem),
				filepath=full_path,
				ext=ext_clean,
			)

	return [by_id[k] for k in sorted(by_id.keys(), key=lambda s: s.lower())]


def resolve_track_for_preset(
	preferred_track_id: str,
	fallback_default_id: str,
	tracks: Sequence[MusicTrack],
) -> Optional[MusicTrack]:
	"""Finds `preferred_track_id` among discovered tracks, falling back gracefully if absent."""
	if not tracks:
		return None
	by_id = {t.track_id: t for t in tracks}
	by_low = {t.track_id.lower(): t for t in tracks}

	for candidate in (preferred_track_id, fallback_default_id):
		cand = (candidate or "").strip()
		if not cand:
			continue
		if cand in by_id:
			return by_id[cand]
		if cand.lower() in by_low:
			return by_low[cand.lower()]
	return tracks[0]


def detect_smart_music_preset(
	report: Optional[Any] = None,
	raw_text: str = "",
	has_active_alerts: bool = False,
) -> str:
	"""Selects `'severe'`, `'calm'`, or `'news'` automatically for Smart Auto-Select mode."""
	if has_active_alerts:
		return "severe"

	if report is not None:
		current = getattr(report, "current", None)
		if current is not None:
			wmo = getattr(current, "weather_code", None)
			if wmo is not None and int(wmo) in SEVERE_WMO_CODES:
				return "severe"
			gusts = getattr(current, "wind_gusts_kmh", None)
			wind = getattr(current, "wind_speed_kmh", None)
			if (gusts is not None and float(gusts) >= 52.0) or (wind is not None and float(wind) >= 40.0):
				return "severe"
			press = getattr(current, "pressure_msl_hpa", None)
			if press is not None and float(press) <= 1002.0:
				return "severe"
			precip = getattr(current, "precipitation_mm", None)
			if precip is not None and float(precip) >= 8.0:
				return "severe"
			temp_c = getattr(current, "temperature_c", None)
			if temp_c is not None and (float(temp_c) >= 42.0 or float(temp_c) <= 0.0):
				return "severe"

	low_text = (raw_text or "").lower()
	if any(kw in low_text for kw in _SEVERE_TEXT_KEYWORDS):
		return "severe"

	if report is not None:
		current = getattr(report, "current", None)
		if current is not None:
			wmo = getattr(current, "weather_code", None)
			wind = getattr(current, "wind_speed_kmh", None)
			precip = getattr(current, "precipitation_mm", None) or 0.0
			if (
				(wmo is None or int(wmo) in CALM_WMO_CODES)
				and (wind is None or float(wind) < 20.0)
				and float(precip) <= 0.1
			):
				time_iso = str(getattr(current, "time_iso", "") or "")
				m = re.search(r"T(\d{2}):", time_iso)
				if m:
					hour = int(m.group(1))
					if 5 <= hour <= 11:
						return "calm"
				elif getattr(current, "is_day", True) is False:
					return "calm"

	return "news"


def resolve_effective_music_track(
	music_mode: str,
	news_track_id: str,
	calm_track_id: str,
	severe_track_id: str,
	report: Optional[Any] = None,
	raw_text: str = "",
	has_active_alerts: bool = False,
	music_dir: str = MUSIC_DIR,
) -> Tuple[str, Optional[MusicTrack]]:
	"""Resolves `(resolved_preset_mode, MusicTrack | None)` for the given mode and weather context."""
	mode = (music_mode or "off").strip().lower()
	if mode not in MUSIC_MODES or mode == "off":
		return "off", None

	tracks = discover_music_tracks(music_dir)
	if not tracks:
		return "off", None

	effective_preset = (
		detect_smart_music_preset(report=report, raw_text=raw_text, has_active_alerts=has_active_alerts)
		if mode == "smart"
		else mode
	)
	if effective_preset == "severe":
		return "severe", resolve_track_for_preset(severe_track_id, DEFAULT_SEVERE_TRACK, tracks)
	if effective_preset == "calm":
		return "calm", resolve_track_for_preset(calm_track_id, DEFAULT_CALM_TRACK, tracks)
	return "news", resolve_track_for_preset(news_track_id, DEFAULT_NEWS_TRACK, tracks)


# =====================================================================
# Real-Time Win32 `winmm.dll` Dual-Channel Music Bed Transport
# =====================================================================

class MusicStreamTransport(Protocol):
	"""Transport interface allowing deterministic unit-test verification of ducking & lifecycle."""

	def start(self, filepath: str, initial_gain: float, loop: bool = True) -> bool: ...

	def ramp_gain(self, target_gain: float, duration_sec: float) -> None: ...

	def pause(self) -> bool: ...

	def resume(self) -> bool: ...

	def stop(self) -> None: ...

	@property
	def current_gain(self) -> float: ...

	@property
	def is_playing(self) -> bool: ...


_HAS_WINMM = os.name == "nt" and hasattr(ctypes, "windll")

if _HAS_WINMM:
	_winmm = ctypes.windll.winmm  # type: ignore[attr-defined]

	class _WAVEFORMATEX(ctypes.Structure):
		_fields_ = [
			("wFormatTag", ctypes.c_ushort),
			("nChannels", ctypes.c_ushort),
			("nSamplesPerSec", ctypes.c_uint),
			("nAvgBytesPerSec", ctypes.c_uint),
			("nBlockAlign", ctypes.c_ushort),
			("wBitsPerSample", ctypes.c_ushort),
			("cbSize", ctypes.c_ushort),
		]

	class _WAVEHDR(ctypes.Structure):
		_fields_ = [
			("lpData", ctypes.c_void_p),
			("dwBufferLength", ctypes.c_uint),
			("dwBytesRecorded", ctypes.c_uint),
			("dwUser", ctypes.c_size_t),
			("dwFlags", ctypes.c_uint),
			("dwLoops", ctypes.c_uint),
			("lpNext", ctypes.c_void_p),
			("reserved", ctypes.c_size_t),
		]

	_winmm.waveOutOpen.argtypes = [
		ctypes.POINTER(ctypes.c_void_p),
		ctypes.c_uint,
		ctypes.POINTER(_WAVEFORMATEX),
		ctypes.c_void_p,
		ctypes.c_void_p,
		ctypes.c_uint,
	]
	_winmm.waveOutOpen.restype = ctypes.c_uint
	_winmm.waveOutPrepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), ctypes.c_uint]
	_winmm.waveOutPrepareHeader.restype = ctypes.c_uint
	_winmm.waveOutWrite.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), ctypes.c_uint]
	_winmm.waveOutWrite.restype = ctypes.c_uint
	_winmm.waveOutUnprepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), ctypes.c_uint]
	_winmm.waveOutUnprepareHeader.restype = ctypes.c_uint
	_winmm.waveOutPause.argtypes = [ctypes.c_void_p]
	_winmm.waveOutPause.restype = ctypes.c_uint
	_winmm.waveOutRestart.argtypes = [ctypes.c_void_p]
	_winmm.waveOutRestart.restype = ctypes.c_uint
	_winmm.waveOutReset.argtypes = [ctypes.c_void_p]
	_winmm.waveOutReset.restype = ctypes.c_uint
	_winmm.waveOutClose.argtypes = [ctypes.c_void_p]
	_winmm.waveOutClose.restype = ctypes.c_uint

_WHDR_DONE = 0x00000001
_WHDR_PREPARED = 0x00000002
_WAVE_MAPPER = 0xFFFFFFFF


def _scale_pcm16_ramp_inplace(
	pcm: array,
	g_start: float,
	g_end: float,
	n_channels: int,
) -> None:
	"""Applies smooth linear gain ramp across a 40ms 16-bit PCM block."""
	n_samples = len(pcm)
	if n_samples == 0:
		return
	if abs(g_start - g_end) < 1e-4:
		g = max(0.0, min(1.5, g_end))
		if abs(g - 1.0) < 1e-4:
			return
		if g <= 1e-5:
			for i in range(n_samples):
				pcm[i] = 0
			return
		for i in range(n_samples):
			v = int(pcm[i] * g)
			pcm[i] = -32766 if v < -32766 else (32766 if v > 32766 else v)
		return

	n_frames = max(1, n_samples // max(1, n_channels))
	step = (g_end - g_start) / float(n_frames)
	cur_g = g_start
	if n_channels == 2:
		for f in range(n_frames):
			g = 0.0 if cur_g < 0.0 else (1.5 if cur_g > 1.5 else cur_g)
			base = f * 2
			v0 = int(pcm[base] * g)
			v1 = int(pcm[base + 1] * g)
			pcm[base] = -32766 if v0 < -32766 else (32766 if v0 > 32766 else v0)
			pcm[base + 1] = -32766 if v1 < -32766 else (32766 if v1 > 32766 else v1)
			cur_g += step
	else:
		ch = max(1, n_channels)
		for f in range(n_frames):
			g = 0.0 if cur_g < 0.0 else (1.5 if cur_g > 1.5 else cur_g)
			base = f * ch
			for c in range(ch):
				v = int(pcm[base + c] * g)
				pcm[base + c] = -32766 if v < -32766 else (32766 if v > 32766 else v)
			cur_g += step


_MUSIC_WAV_CACHE_LOCK = threading.Lock()


def _ensure_decoded_mp3_music_wav(mp3_path: str) -> Optional[str]:
	"""Decodes an `.mp3` music bed into a cached temp `.wav` via Windows ACM for sample-accurate `waveOutOpen`."""
	if not mp3_path or not os.path.isfile(mp3_path):
		return None
	try:
		import hashlib
		import tempfile

		st = os.stat(mp3_path)
		mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000))
		fsize = int(st.st_size)
		sig = f"{os.path.abspath(mp3_path)}|{mtime_ns}|{fsize}".encode("utf-8", errors="replace")
		digest = hashlib.sha1(sig).hexdigest()[:14]
		stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.splitext(os.path.basename(mp3_path))[0]) or "track"
		cache_dir = os.path.join(tempfile.gettempdir(), "gwm_music_wav_cache")
		dest_wav = os.path.join(cache_dir, f"{stem}_{digest}.wav")

		with _MUSIC_WAV_CACHE_LOCK:
			if os.path.isfile(dest_wav) and os.path.getsize(dest_wav) > 44:
				return dest_wav
			pcm, sr, n_ch = _decode_mp3_via_windows_acm(mp3_path)
			if len(pcm) == 0 or sr <= 0 or n_ch <= 0:
				return None
			if sys.byteorder != "little":
				pcm_le = array("h", pcm)
				pcm_le.byteswap()
				raw_pcm = pcm_le.tobytes()
			else:
				raw_pcm = pcm.tobytes()
			os.makedirs(cache_dir, exist_ok=True)
			tmp_wav = f"{dest_wav}.tmp.{threading.get_ident()}"
			with wave.open(tmp_wav, "wb") as wf:
				wf.setnchannels(int(n_ch))
				wf.setsampwidth(2)
				wf.setframerate(int(sr))
				wf.writeframes(raw_pcm)
			os.replace(tmp_wav, dest_wav)
			return dest_wav
	except Exception:
		return None


class WinMMDualMusicTransport:
	"""Real-time `winmm.dll` transport supporting `.wav` (`waveOutOpen`) and custom `.mp3` (`mciSendStringW`)."""

	def __init__(self) -> None:
		self._lock = threading.RLock()
		self._stop_ev = threading.Event()
		self._thread: Optional[threading.Thread] = None
		self._hwo: Optional[ctypes.c_void_p] = None
		self._paused = False
		self._playing = False
		self._cur_gain = 0.0
		self._ramp_start_gain = 0.0
		self._ramp_target_gain = 0.0
		self._ramp_start_time = 0.0
		self._ramp_duration = 0.0
		self._mode: str = "none"  # "waveout" | "mci" | "none"
		self._mci_cmd_q: "queue.Queue[Tuple[str, Any]]" = queue.Queue()

	@property
	def current_gain(self) -> float:
		with self._lock:
			return self._evaluate_gain_locked(time.monotonic())

	@property
	def is_playing(self) -> bool:
		with self._lock:
			return self._playing

	def _evaluate_gain_locked(self, now: float) -> float:
		if self._ramp_duration <= 0.005:
			self._cur_gain = self._ramp_target_gain
			return self._cur_gain
		elapsed = now - self._ramp_start_time
		if elapsed >= self._ramp_duration:
			self._cur_gain = self._ramp_target_gain
			self._ramp_duration = 0.0
			return self._cur_gain
		progress = max(0.0, min(1.0, elapsed / self._ramp_duration))
		# Smooth raised-cosine S-curve for natural broadcast fader feel
		smooth = 0.5 * (1.0 - math.cos(math.pi * progress))
		self._cur_gain = self._ramp_start_gain + (self._ramp_target_gain - self._ramp_start_gain) * smooth
		return self._cur_gain

	def start(self, filepath: str, initial_gain: float, loop: bool = True) -> bool:
		self.stop()
		if not _HAS_WINMM or not filepath or not os.path.isfile(filepath):
			return False

		init_g = max(0.0, min(1.0, float(initial_gain)))
		self._stop_ev = threading.Event()
		stop_ev = self._stop_ev

		with self._lock:
			self._cur_gain = init_g
			self._ramp_start_gain = init_g
			self._ramp_target_gain = init_g
			self._ramp_duration = 0.0
			self._paused = False

		waveout_path: Optional[str] = filepath if filepath.lower().endswith(".wav") else None
		if waveout_path is None and filepath.lower().endswith(".mp3"):
			waveout_path = _ensure_decoded_mp3_music_wav(filepath)

		if waveout_path and os.path.isfile(waveout_path):
			ready_ev = threading.Event()
			ok_box = [False]
			t = threading.Thread(
				target=self._waveout_worker,
				args=(waveout_path, loop, stop_ev, ready_ev, ok_box),
				name="GWM-MusicWaveOut",
				daemon=True,
			)
			self._thread = t
			t.start()
			ready_ev.wait(timeout=2.5)
			return ok_box[0]

		# Custom `.mp3` fallback via MCI `mpegvideo`
		self._mci_cmd_q = queue.Queue()
		ready_ev = threading.Event()
		ok_box = [False]
		t = threading.Thread(
			target=self._mci_worker,
			args=(filepath, loop, stop_ev, ready_ev, ok_box),
			name="GWM-MusicMCI",
			daemon=True,
		)
		self._thread = t
		t.start()
		ready_ev.wait(timeout=2.5)
		return ok_box[0]

	def ramp_gain(self, target_gain: float, duration_sec: float) -> None:
		target = max(0.0, min(1.0, float(target_gain)))
		now = time.monotonic()
		with self._lock:
			cur = self._evaluate_gain_locked(now)
			self._ramp_start_gain = cur
			self._ramp_target_gain = target
			self._ramp_start_time = now
			self._ramp_duration = max(0.0, float(duration_sec))
			if self._ramp_duration <= 0.005:
				self._cur_gain = target

	def pause(self) -> bool:
		with self._lock:
			if not self._playing or self._paused:
				return False
			self._paused = True
			mode = self._mode
			hwo = self._hwo
		if mode == "waveout" and hwo is not None:
			_winmm.waveOutPause(hwo)
			return True
		if mode == "mci":
			self._mci_cmd_q.put(("pause", None))
			return True
		return False

	def resume(self) -> bool:
		with self._lock:
			if not self._playing or not self._paused:
				return False
			self._paused = False
			mode = self._mode
			hwo = self._hwo
		if mode == "waveout" and hwo is not None:
			_winmm.waveOutRestart(hwo)
			return True
		if mode == "mci":
			self._mci_cmd_q.put(("resume", None))
			return True
		return False

	def stop(self) -> None:
		with self._lock:
			ev = self._stop_ev
			th = self._thread
			hwo = self._hwo
			mode = self._mode
			self._playing = False
			self._paused = False
		ev.set()
		if mode == "waveout" and hwo is not None:
			try:
				_winmm.waveOutReset(hwo)
			except Exception:
				pass
		elif mode == "mci":
			self._mci_cmd_q.put(("stop", None))
		if th is not None and th.is_alive() and th is not threading.current_thread():
			th.join(timeout=1.2)
		with self._lock:
			self._thread = None
			self._hwo = None
			self._mode = "none"

	def _waveout_worker(
		self,
		filepath: str,
		loop: bool,
		stop_ev: threading.Event,
		ready_ev: threading.Event,
		ok_box: List[bool],
	) -> None:
		wf: Optional[wave.Wave_read] = None
		hwo = ctypes.c_void_p()
		buffers: List[ctypes.Array[ctypes.c_char]] = []
		headers: List[_WAVEHDR] = []
		opened = False
		try:
			wf = wave.open(filepath, "rb")
			n_ch = wf.getnchannels()
			sampwidth = wf.getsampwidth()
			sr = wf.getframerate()
			if sampwidth != 2 or n_ch not in (1, 2) or sr <= 0:
				ready_ev.set()
				return

			block_align = n_ch * sampwidth
			wfx = _WAVEFORMATEX(1, n_ch, sr, sr * block_align, block_align, 16, 0)
			res = _winmm.waveOutOpen(ctypes.byref(hwo), _WAVE_MAPPER, ctypes.byref(wfx), None, None, 0)
			if res != 0 or not hwo.value:
				ready_ev.set()
				return
			opened = True

			block_frames = max(512, int(sr * 0.04))  # 40 ms blocks
			block_bytes = block_frames * block_align
			n_buffers = 4
			for _ in range(n_buffers):
				cbuf = ctypes.create_string_buffer(block_bytes)
				hdr = _WAVEHDR(
					ctypes.cast(cbuf, ctypes.c_void_p).value,
					block_bytes,
					0,
					0,
					0,
					0,
					None,
					0,
				)
				if _winmm.waveOutPrepareHeader(hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR)) != 0:
					ready_ev.set()
					return
				hdr.dwFlags |= _WHDR_DONE
				buffers.append(cbuf)
				headers.append(hdr)

			with self._lock:
				self._hwo = hwo
				self._mode = "waveout"
				self._playing = True
			ok_box[0] = True
			ready_ev.set()

			block_dur = block_frames / float(sr)
			reached_eof = False

			while not stop_ev.is_set():
				with self._lock:
					is_paused = self._paused
				if is_paused:
					stop_ev.wait(timeout=0.025)
					continue

				queued_any = False
				all_done = True
				for idx in range(n_buffers):
					if stop_ev.is_set():
						break
					hdr = headers[idx]
					if not (hdr.dwFlags & _WHDR_DONE):
						all_done = False
						continue
					if reached_eof:
						continue

					raw = wf.readframes(block_frames)
					if len(raw) < block_bytes and loop:
						wf.rewind()
						need_frames = (block_bytes - len(raw)) // block_align
						raw += wf.readframes(need_frames)
					if not raw:
						reached_eof = True
						continue

					pcm = array("h")
					pcm.frombytes(raw)
					if sys.byteorder != "little":
						pcm.byteswap()

					now = time.monotonic()
					with self._lock:
						g0 = self._evaluate_gain_locked(now)
						g1 = self._evaluate_gain_locked(now + block_dur)
					_scale_pcm16_ramp_inplace(pcm, g0, g1, n_ch)
					if sys.byteorder != "little":
						pcm.byteswap()
					scaled_bytes = pcm.tobytes()

					cbuf = buffers[idx]
					ctypes.memmove(cbuf, scaled_bytes, len(scaled_bytes))
					hdr.dwBufferLength = len(scaled_bytes)
					hdr.dwFlags &= ~_WHDR_DONE
					if _winmm.waveOutWrite(hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR)) == 0:
						queued_any = True
						all_done = False

				if reached_eof and all_done:
					break
				if not queued_any:
					stop_ev.wait(timeout=0.012)
		except Exception:
			if not ready_ev.is_set():
				ready_ev.set()
		finally:
			with self._lock:
				self._playing = False
				self._hwo = None
			if opened and hwo.value:
				try:
					_winmm.waveOutReset(hwo)
				except Exception:
					pass
				for hdr in headers:
					if hdr.dwFlags & _WHDR_PREPARED:
						try:
							_winmm.waveOutUnprepareHeader(hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR))
						except Exception:
							pass
				try:
					_winmm.waveOutClose(hwo)
				except Exception:
					pass
			if wf is not None:
				try:
					wf.close()
				except Exception:
					pass

	def _mci_worker(
		self,
		filepath: str,
		loop: bool,
		stop_ev: threading.Event,
		ready_ev: threading.Event,
		ok_box: List[bool],
	) -> None:
		try:
			ctypes.windll.ole32.CoInitialize(None)  # type: ignore[attr-defined]
		except Exception:
			pass
		mci_fn = _winmm.mciSendStringW
		buf = ctypes.create_unicode_buffer(256)
		alias = f"gwm_music_mci_{threading.get_ident()}"

		def _mci(cmd: str) -> int:
			return int(mci_fn(cmd, buf, 255, 0))

		try:
			if _mci(f'open "{filepath}" type mpegvideo alias {alias}') != 0:
				ready_ev.set()
				return
			with self._lock:
				init_vol = max(0, min(1000, int(round(self._cur_gain * 1000))))
			_mci(f"setaudio {alias} volume to {init_vol}")
			play_cmd = f"play {alias} repeat" if loop else f"play {alias}"
			if _mci(play_cmd) != 0 and _mci(f"play {alias}") != 0:
				_mci(f"close {alias}")
				ready_ev.set()
				return

			with self._lock:
				self._mode = "mci"
				self._playing = True
			ok_box[0] = True
			ready_ev.set()

			last_vol = init_vol
			while not stop_ev.is_set():
				try:
					while True:
						cmd, _arg = self._mci_cmd_q.get_nowait()
						if cmd == "pause":
							_mci(f"pause {alias}")
						elif cmd == "resume":
							_mci(f"resume {alias}")
						elif cmd == "stop":
							stop_ev.set()
							break
				except queue.Empty:
					pass

				if stop_ev.is_set():
					break

				with self._lock:
					g = self._evaluate_gain_locked(time.monotonic())
				vol = max(0, min(1000, int(round(g * 1000))))
				if vol != last_vol:
					_mci(f"setaudio {alias} volume to {vol}")
					last_vol = vol
				stop_ev.wait(timeout=0.03)
		finally:
			with self._lock:
				self._playing = False
			_mci(f"stop {alias}")
			_mci(f"close {alias}")
			try:
				ctypes.windll.ole32.CoUninitialize()  # type: ignore[attr-defined]
			except Exception:
				pass


class BroadcastMusicBedController:
	"""Coordinates Intro, Auto-Ducking, Seamless Looping, Synchronous Pause/Resume, Outro, and Preview."""

	def __init__(
		self,
		transport_factory: Optional[Callable[[], MusicStreamTransport]] = None,
	) -> None:
		self._transport_factory = transport_factory or WinMMDualMusicTransport
		self._lock = threading.RLock()
		self._transport: Optional[MusicStreamTransport] = None
		self._state: str = "idle"
		self._active_track: Optional[str] = None
		self._intro_gain: float = 0.50
		self._duck_gain: float = 0.12
		self._outro_gain: float = 0.40

	@property
	def state(self) -> str:
		with self._lock:
			return self._state

	@property
	def is_active(self) -> bool:
		with self._lock:
			return self._transport is not None and self._transport.is_playing

	def start_broadcast_bed(
		self,
		track_filepath: str,
		intro_enabled: bool = True,
		intro_volume_pct: int = 50,
		duck_volume_pct: int = 12,
	) -> bool:
		"""Starts the music bed immediately (at Intro volume if intro_enabled, else at Ducking volume)."""
		self.stop()
		if not track_filepath or not os.path.isfile(track_filepath):
			return False

		intro_g = max(0.05, min(1.0, int(intro_volume_pct) / 100.0))
		duck_g = max(0.02, min(0.60, int(duck_volume_pct) / 100.0))
		outro_g = max(duck_g + 0.08, min(0.75, intro_g * 0.85))
		start_g = intro_g if intro_enabled else duck_g

		transport = self._transport_factory()
		if not transport.start(track_filepath, initial_gain=start_g, loop=True):
			return False

		with self._lock:
			self._transport = transport
			self._active_track = track_filepath
			self._intro_gain = intro_g
			self._duck_gain = duck_g
			self._outro_gain = outro_g
			self._state = "intro" if intro_enabled else "ducked"
		return True

	def complete_intro_and_duck(
		self,
		started_at: float,
		cancel_event: threading.Event,
		intro_seconds: float = 2.8,
		duck_ramp_seconds: float = 0.60,
	) -> None:
		"""Holds the remaining Intro duration, then smoothly ducks music down before the announcer's first word."""
		with self._lock:
			transport = self._transport
			state = self._state
			duck_g = self._duck_gain
		if transport is None or cancel_event.is_set():
			return

		if state == "intro":
			hold_target = max(0.0, float(intro_seconds) - float(duck_ramp_seconds) * 0.65)
			elapsed = time.monotonic() - started_at
			remain = hold_target - elapsed
			if remain > 0.02:
				cancel_event.wait(timeout=remain)
			if cancel_event.is_set():
				return
			with self._lock:
				self._state = "ducking"
			transport.ramp_gain(duck_g, duration_sec=max(0.1, float(duck_ramp_seconds)))
			cancel_event.wait(timeout=max(0.05, float(duck_ramp_seconds) * 0.85))
			with self._lock:
				if self._transport is transport and not cancel_event.is_set():
					self._state = "ducked"

	def play_outro_and_stop(
		self,
		cancel_event: threading.Event,
		outro_enabled: bool = True,
		swell_seconds: float = 2.0,
		fade_out_seconds: float = 1.5,
	) -> None:
		"""Swells music gently after the announcer's final word, then fades smoothly to silence."""
		with self._lock:
			transport = self._transport
			outro_g = self._outro_gain
		if transport is None:
			return

		try:
			if not cancel_event.is_set() and outro_enabled:
				with self._lock:
					self._state = "outro_swell"
				transport.ramp_gain(outro_g, duration_sec=0.45)
				if not cancel_event.wait(timeout=max(0.2, float(swell_seconds))):
					with self._lock:
						self._state = "outro_fade"
					transport.ramp_gain(0.0, duration_sec=max(0.2, float(fade_out_seconds)))
					cancel_event.wait(timeout=max(0.2, float(fade_out_seconds)) + 0.08)
			elif not cancel_event.is_set():
				with self._lock:
					self._state = "outro_fade"
				transport.ramp_gain(0.0, duration_sec=0.45)
				cancel_event.wait(timeout=0.50)
		finally:
			self.stop()

	def preview_track(self, track_filepath: str, volume_pct: int = 50) -> bool:
		"""Plays a music track for preview inside the NVDA Settings dialog."""
		self.stop()
		if not track_filepath or not os.path.isfile(track_filepath):
			return False
		gain = max(0.05, min(1.0, int(volume_pct) / 100.0))
		transport = self._transport_factory()
		if not transport.start(track_filepath, initial_gain=gain, loop=True):
			return False
		with self._lock:
			self._transport = transport
			self._active_track = track_filepath
			self._state = "preview"
		return True

	def pause(self) -> bool:
		with self._lock:
			transport = self._transport
			if transport is None:
				return False
			ok = transport.pause()
			if ok:
				self._state = "paused"
			return ok

	def resume(self) -> bool:
		with self._lock:
			transport = self._transport
			if transport is None:
				return False
			ok = transport.resume()
			if ok:
				self._state = "ducked"
			return ok

	def stop(self) -> bool:
		with self._lock:
			transport = self._transport
			self._transport = None
			self._active_track = None
			self._state = "idle"
		if transport is not None:
			transport.stop()
			return True
		return False


# =====================================================================
# Full Broadcast Mix Exporter (Voice + Intro + Auto-Ducked Music + Outro)
# =====================================================================

_MP3_BITRATES_MPEG1_L3 = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0)
_MP3_BITRATES_MPEG2_L3 = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)
_MP3_SR_MPEG1 = (44100, 48000, 32000, 0)
_MP3_SR_MPEG2 = (22050, 24000, 16000, 0)
_MP3_SR_MPEG25 = (11025, 12000, 8000, 0)


def _probe_mp3_header(mp3_bytes: bytes) -> Tuple[int, int, int]:
	"""Parses the first MPEG Layer III frame header -> `(sample_rate, channels, bitrate_kbps)`."""
	pos = 0
	n = len(mp3_bytes)
	# Skip ID3v2 tag if present
	if n >= 10 and mp3_bytes[:3] == b"ID3":
		tag_size = (
			((mp3_bytes[6] & 0x7F) << 21)
			| ((mp3_bytes[7] & 0x7F) << 14)
			| ((mp3_bytes[8] & 0x7F) << 7)
			| (mp3_bytes[9] & 0x7F)
		)
		pos = 10 + tag_size

	while pos + 4 <= n:
		b0 = mp3_bytes[pos]
		b1 = mp3_bytes[pos + 1]
		if b0 == 0xFF and (b1 & 0xE0) == 0xE0:
			ver_id = (b1 >> 3) & 0x03
			layer_id = (b1 >> 1) & 0x03
			if ver_id != 1 and layer_id == 1:  # Layer III
				b2 = mp3_bytes[pos + 2]
				b3 = mp3_bytes[pos + 3]
				br_idx = (b2 >> 4) & 0x0F
				sr_idx = (b2 >> 2) & 0x03
				ch_mode = (b3 >> 6) & 0x03
				if 0 < br_idx < 15 and sr_idx < 3:
					if ver_id == 3:  # MPEG-1
						sr = _MP3_SR_MPEG1[sr_idx]
						br = _MP3_BITRATES_MPEG1_L3[br_idx]
					elif ver_id == 2:  # MPEG-2
						sr = _MP3_SR_MPEG2[sr_idx]
						br = _MP3_BITRATES_MPEG2_L3[br_idx]
					else:  # MPEG-2.5
						sr = _MP3_SR_MPEG25[sr_idx]
						br = _MP3_BITRATES_MPEG2_L3[br_idx]
					channels = 1 if ch_mode == 3 else 2
					if sr > 0 and br > 0:
						return sr, channels, br
		pos += 1
	return 24000, 1, 48


def _decode_mp3_via_windows_acm(mp3_path: str) -> Tuple[array, int, int]:
	"""Decodes an MP3 file into signed 16-bit PCM (`array('h')`, sample_rate, channels) via Windows `msacm32.dll`."""
	if os.name != "nt" or not hasattr(ctypes, "windll"):
		raise RuntimeError("Windows ACM is only available on Windows.")

	with open(mp3_path, "rb") as fp:
		raw_mp3 = fp.read()
	if not raw_mp3:
		return array("h"), 24000, 1

	sr, n_ch, br_kbps = _probe_mp3_header(raw_mp3)
	# Strip leading ID3v2 metadata tag before feeding MPEG frames to ACM
	offset = 0
	if len(raw_mp3) >= 10 and raw_mp3[:3] == b"ID3":
		tag_sz = (
			((raw_mp3[6] & 0x7F) << 21)
			| ((raw_mp3[7] & 0x7F) << 14)
			| ((raw_mp3[8] & 0x7F) << 7)
			| (raw_mp3[9] & 0x7F)
		)
		offset = min(len(raw_mp3), 10 + tag_sz)
	mp3_payload = raw_mp3[offset:]

	acm = ctypes.windll.msacm32  # type: ignore[attr-defined]

	class _ACM_WFX(ctypes.Structure):
		_pack_ = 1
		_fields_ = [
			("wFormatTag", ctypes.c_ushort),
			("nChannels", ctypes.c_ushort),
			("nSamplesPerSec", ctypes.c_uint),
			("nAvgBytesPerSec", ctypes.c_uint),
			("nBlockAlign", ctypes.c_ushort),
			("wBitsPerSample", ctypes.c_ushort),
			("cbSize", ctypes.c_ushort),
		]

	class _MPEGLAYER3WFX(ctypes.Structure):
		_pack_ = 1
		_fields_ = [
			("wfx", _ACM_WFX),
			("wID", ctypes.c_ushort),
			("fdwFlags", ctypes.c_uint),
			("nBlockSize", ctypes.c_ushort),
			("nFramesPerBlock", ctypes.c_ushort),
			("nCodecDelay", ctypes.c_ushort),
		]

	class _ACMSTREAMHEADER(ctypes.Structure):
		_fields_ = [
			("cbStruct", ctypes.c_uint),
			("fdwStatus", ctypes.c_uint),
			("dwUser", ctypes.c_size_t),
			("pbSrc", ctypes.c_void_p),
			("cbSrcLength", ctypes.c_uint),
			("cbSrcLengthUsed", ctypes.c_uint),
			("dwSrcUser", ctypes.c_size_t),
			("pbDst", ctypes.c_void_p),
			("cbDstLength", ctypes.c_uint),
			("cbDstLengthUsed", ctypes.c_uint),
			("dwDstUser", ctypes.c_size_t),
			("dwReservedDriver", ctypes.c_uint * 15),
		]

	samples_per_frame = 1152 if sr >= 32000 else 576
	frame_bytes = max(1, int((samples_per_frame // 8) * (br_kbps * 1000) // max(1, sr)))
	src_fmt = _MPEGLAYER3WFX(
		_ACM_WFX(0x0055, n_ch, sr, (br_kbps * 1000) // 8, 1, 0, 12),
		1,
		2,
		frame_bytes,
		1,
		0,
	)
	dst_fmt = _ACM_WFX(1, n_ch, sr, sr * n_ch * 2, n_ch * 2, 16, 0)

	acm.acmStreamOpen.argtypes = [
		ctypes.POINTER(ctypes.c_void_p),
		ctypes.c_void_p,
		ctypes.c_void_p,
		ctypes.c_void_p,
		ctypes.c_void_p,
		ctypes.c_size_t,
		ctypes.c_size_t,
		ctypes.c_uint,
	]
	acm.acmStreamOpen.restype = ctypes.c_uint
	acm.acmStreamPrepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ACMSTREAMHEADER), ctypes.c_uint]
	acm.acmStreamPrepareHeader.restype = ctypes.c_uint
	acm.acmStreamConvert.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ACMSTREAMHEADER), ctypes.c_uint]
	acm.acmStreamConvert.restype = ctypes.c_uint
	acm.acmStreamUnprepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ACMSTREAMHEADER), ctypes.c_uint]
	acm.acmStreamUnprepareHeader.restype = ctypes.c_uint
	acm.acmStreamClose.argtypes = [ctypes.c_void_p, ctypes.c_uint]
	acm.acmStreamClose.restype = ctypes.c_uint

	has = ctypes.c_void_p()
	if acm.acmStreamOpen(ctypes.byref(has), None, ctypes.byref(src_fmt), ctypes.byref(dst_fmt), None, 0, 0, 0) != 0:
		raise RuntimeError("acmStreamOpen could not initialize MPEG Layer-3 decoder.")

	try:
		est_seconds = max(2.0, (len(mp3_payload) * 8.0) / float(max(8000, br_kbps * 1000)) + 2.0)
		dst_cap = int(est_seconds * sr * n_ch * 2 * 1.5) + 65536
		src_buf = ctypes.create_string_buffer(mp3_payload, len(mp3_payload))
		dst_buf = ctypes.create_string_buffer(dst_cap)

		ash = _ACMSTREAMHEADER()
		ctypes.memset(ctypes.byref(ash), 0, ctypes.sizeof(ash))
		ash.cbStruct = ctypes.sizeof(_ACMSTREAMHEADER)
		ash.pbSrc = ctypes.cast(src_buf, ctypes.c_void_p).value
		ash.cbSrcLength = len(mp3_payload)
		ash.pbDst = ctypes.cast(dst_buf, ctypes.c_void_p).value
		ash.cbDstLength = dst_cap

		if acm.acmStreamPrepareHeader(has, ctypes.byref(ash), 0) != 0:
			raise RuntimeError("acmStreamPrepareHeader failed")
		try:
			# ACM_STREAMCONVERTF_START (0x10) | ACM_STREAMCONVERTF_END (0x20)
			if acm.acmStreamConvert(has, ctypes.byref(ash), 0x0010 | 0x0020) != 0:
				raise RuntimeError("acmStreamConvert failed")
			used = int(ash.cbDstLengthUsed)
			raw_pcm = ctypes.string_at(ash.pbDst, used - (used % 2))
		finally:
			acm.acmStreamUnprepareHeader(has, ctypes.byref(ash), 0)
	finally:
		acm.acmStreamClose(has, 0)

	pcm = array("h")
	pcm.frombytes(raw_pcm)
	if sys.byteorder != "little":
		pcm.byteswap()
	return pcm, sr, n_ch


def _decode_audio_chunk_to_pcm(filepath: str) -> Tuple[array, int, int]:
	"""Decodes a `.wav` or `.mp3` chunk to `(pcm_int16_array, sample_rate, channels)`."""
	if filepath.lower().endswith(".wav"):
		with wave.open(filepath, "rb") as wf:
			n_ch = wf.getnchannels()
			sw = wf.getsampwidth()
			sr = wf.getframerate()
			raw = wf.readframes(wf.getnframes())
		if sw != 2:
			raise ValueError(f"Expected 16-bit PCM WAV chunk, got {sw * 8}-bit")
		pcm = array("h")
		pcm.frombytes(raw)
		if sys.byteorder != "little":
			pcm.byteswap()
		return pcm, sr, n_ch

	# Try built-in Windows ACM MP3 decoder first (zero external tools required!)
	try:
		pcm, sr, n_ch = _decode_mp3_via_windows_acm(filepath)
		if len(pcm) > 0:
			return pcm, sr, n_ch
	except Exception:
		pass

	# Fallback to `ffmpeg` if installed
	ffmpeg_bin = shutil.which("ffmpeg")
	if ffmpeg_bin:
		with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
			tmp_wav = tmp.name
		try:
			subprocess.run(
				[ffmpeg_bin, "-y", "-v", "error", "-i", filepath, "-acodec", "pcm_s16le", tmp_wav],
				check=True,
				stdout=subprocess.PIPE,
				stderr=subprocess.PIPE,
			)
			return _decode_audio_chunk_to_pcm(tmp_wav)
		finally:
			if os.path.exists(tmp_wav):
				try:
					os.remove(tmp_wav)
				except OSError:
					pass

	raise RuntimeError("Unable to decode MP3 audio chunk for broadcast mixing.")


def _resample_to_stereo_pcm(pcm: array, src_sr: int, src_ch: int, dst_sr: int) -> array:
	"""Converts mono/stereo 16-bit PCM at `src_sr` into Stereo (2ch) 16-bit PCM at `dst_sr`."""
	if len(pcm) == 0:
		return array("h")
	src_frames = len(pcm) // max(1, src_ch)
	if src_frames <= 0:
		return array("h")

	# Extract Left & Right channels at source rate
	if src_ch == 1:
		left_src = pcm
		right_src = pcm
	else:
		left_src = pcm[0 : src_frames * src_ch : src_ch]
		right_src = pcm[1 : src_frames * src_ch : src_ch]

	if src_sr == dst_sr:
		out = array("h", [0]) * (src_frames * 2)
		out[0::2] = left_src
		out[1::2] = right_src
		return out

	dst_frames = max(1, int(round(src_frames * (dst_sr / float(src_sr)))))
	ratio = (src_frames - 1) / float(max(1, dst_frames - 1))
	out = array("h", [0]) * (dst_frames * 2)
	last_idx = src_frames - 1
	for i in range(dst_frames):
		pos = i * ratio
		i0 = int(pos)
		frac = pos - i0
		i1 = i0 + 1 if i0 < last_idx else last_idx
		l_val = int(left_src[i0] + (left_src[i1] - left_src[i0]) * frac)
		r_val = int(right_src[i0] + (right_src[i1] - right_src[i0]) * frac)
		base = i * 2
		out[base] = l_val
		out[base + 1] = r_val
	return out


def export_mixed_broadcast_audio(
	voice_chunk_files: Sequence[str],
	music_track_path: str,
	dest_filepath: str,
	voice_volume_pct: int = 95,
	intro_volume_pct: int = 50,
	duck_volume_pct: int = 12,
	intro_outro_enabled: bool = True,
	intro_seconds: float = 2.8,
	outro_swell_seconds: float = 2.0,
	outro_fade_seconds: float = 1.5,
) -> str:
	"""Mixes narrator speech chunks with Intro, Auto-Ducked Stereo music loop, and Outro into WAV (or MP3 via ffmpeg)."""
	if not voice_chunk_files:
		raise ValueError("No narrator voice chunks provided for broadcast mix export.")
	if not music_track_path or not os.path.isfile(music_track_path):
		raise FileNotFoundError(f"Music track not found: {music_track_path}")

	music_pcm, music_sr, music_ch = _decode_audio_chunk_to_pcm(music_track_path)
	if music_ch != 2:
		music_pcm = _resample_to_stereo_pcm(music_pcm, music_sr, music_ch, music_sr)
	music_frames = len(music_pcm) // 2
	if music_frames <= 0:
		raise ValueError("Selected music track contains no audio frames.")

	# Assemble Stereo voice timeline at `music_sr` (44100 or 48000 Hz)
	pause_frames = int(0.16 * music_sr)
	silence_gap = array("h", [0]) * (pause_frames * 2)
	voice_stereo = array("h")
	for idx, ch_path in enumerate(voice_chunk_files):
		ch_pcm, ch_sr, ch_nch = _decode_audio_chunk_to_pcm(ch_path)
		if idx > 0 and pause_frames > 0:
			voice_stereo.extend(silence_gap)
		voice_stereo.extend(_resample_to_stereo_pcm(ch_pcm, ch_sr, ch_nch, music_sr))

	voice_frames = len(voice_stereo) // 2
	intro_frames = int(round(intro_seconds * music_sr)) if intro_outro_enabled else 0
	duck_ramp_frames = int(round(0.60 * music_sr)) if intro_outro_enabled else 0
	swell_ramp_frames = int(round(0.45 * music_sr)) if intro_outro_enabled else 0
	outro_hold_frames = int(round(outro_swell_seconds * music_sr)) if intro_outro_enabled else 0
	outro_fade_frames = int(round(outro_fade_seconds * music_sr)) if intro_outro_enabled else int(round(0.5 * music_sr))

	voice_start_f = intro_frames
	voice_end_f = voice_start_f + voice_frames
	total_frames = voice_end_f + outro_hold_frames + outro_fade_frames

	v_gain = max(0.10, min(1.25, int(voice_volume_pct) / 100.0))
	intro_g = max(0.05, min(1.0, int(intro_volume_pct) / 100.0))
	duck_g = max(0.02, min(0.60, int(duck_volume_pct) / 100.0))
	outro_g = max(duck_g + 0.08, min(0.75, intro_g * 0.85)) if intro_outro_enabled else duck_g

	duck_start_f = max(0, voice_start_f - duck_ramp_frames)
	fade_start_f = voice_end_f + outro_hold_frames

	mixed = array("h", [0]) * (total_frames * 2)
	cos = math.cos
	pi = math.pi
	ceiling = 31600

	for f in range(total_frames):
		# Determine music envelope gain at frame `f`
		if intro_outro_enabled and f < duck_start_f:
			mg = intro_g
		elif intro_outro_enabled and f < voice_start_f and duck_ramp_frames > 0:
			prog = (f - duck_start_f) / float(duck_ramp_frames)
			mg = intro_g + (duck_g - intro_g) * (0.5 * (1.0 - cos(pi * prog)))
		elif f < voice_end_f:
			mg = duck_g
		elif intro_outro_enabled and f < voice_end_f + swell_ramp_frames and swell_ramp_frames > 0:
			prog = (f - voice_end_f) / float(swell_ramp_frames)
			mg = duck_g + (outro_g - duck_g) * (0.5 * (1.0 - cos(pi * prog)))
		elif f < fade_start_f:
			mg = outro_g
		else:
			rem = max(0, total_frames - 1 - f)
			mg = outro_g * (0.5 * (1.0 - cos(pi * (rem / float(max(1, outro_fade_frames))))))

		m_idx = (f % music_frames) * 2
		l_sum = music_pcm[m_idx] * mg
		r_sum = music_pcm[m_idx + 1] * mg

		if voice_start_f <= f < voice_end_f:
			v_idx = (f - voice_start_f) * 2
			l_sum += voice_stereo[v_idx] * v_gain
			r_sum += voice_stereo[v_idx + 1] * v_gain

		li = int(l_sum)
		ri = int(r_sum)
		mixed[f * 2] = -ceiling if li < -ceiling else (ceiling if li > ceiling else li)
		mixed[f * 2 + 1] = -ceiling if ri < -ceiling else (ceiling if ri > ceiling else ri)

	if sys.byteorder != "little":
		mixed.byteswap()
	raw_out = mixed.tobytes()

	base, ext = os.path.splitext(dest_filepath)
	want_mp3 = ext.lower() == ".mp3" and shutil.which("ffmpeg") is not None
	final_path = f"{base}.mp3" if want_mp3 else f"{base}.wav"
	os.makedirs(os.path.dirname(os.path.abspath(final_path)) or ".", exist_ok=True)

	tmp_wav = f"{base}.mix_tmp_{threading.get_ident()}.wav"
	with wave.open(tmp_wav, "wb") as wf:
		wf.setnchannels(2)
		wf.setsampwidth(2)
		wf.setframerate(music_sr)
		wf.writeframes(raw_out)

	if want_mp3:
		try:
			subprocess.run(
				[
					shutil.which("ffmpeg") or "ffmpeg",
					"-y",
					"-v",
					"error",
					"-i",
					tmp_wav,
					"-codec:a",
					"libmp3lame",
					"-b:a",
					"320k",
					final_path,
				],
				check=True,
				stdout=subprocess.PIPE,
				stderr=subprocess.PIPE,
			)
		finally:
			if os.path.exists(tmp_wav):
				try:
					os.remove(tmp_wav)
				except OSError:
					pass
	else:
		os.replace(tmp_wav, final_path)

	return final_path
