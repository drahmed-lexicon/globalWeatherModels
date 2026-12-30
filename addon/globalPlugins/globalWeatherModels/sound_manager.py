# -*- coding: utf-8 -*-
"""Weather sound effects mapping, duration trimming, PCM volume scaling, and immediate stop control."""

from __future__ import annotations

from array import array
import math
import os
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple
import wave

try:
	import nvwave  # type: ignore
	HAS_NVWAVE = True
except ImportError:
	nvwave = None  # type: ignore
	HAS_NVWAVE = False

SOUNDS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")

SOUND_CATEGORIES: Tuple[str, ...] = (
	"sunny",
	"clear_night",
	"cloudy",
	"fog",
	"rain",
	"heavy_rain",
	"thunderstorm",
	"snow",
	"windy",
	"marine",
	"dust",
	"alert",
	"astronomy",
	"eclipse",
	"historical",
	"earthquake",
	"flood",
	"disaster",
	"metar",
	"space_weather",
	"iss",
	"twilight",
	"prayer",
)

CATEGORY_ALIASES: Dict[str, str] = {
	"ocean": "marine",
}

VOLUME_FACTORS: Dict[str, float] = {
	"low": 0.45,
	"medium": 1.00,
	"high": 1.45,
}

DURATION_PRESETS_SECONDS: Dict[str, float] = {
	"short": 3.0,
	"medium": 6.0,
	"long": 10.0,
	"full": 20.0,
}

# WMO weather code groups
_THUNDERSTORM_CODES = frozenset({95, 96, 99})
_HEAVY_RAIN_CODES = frozenset({65, 67, 82})
_RAIN_CODES = frozenset({51, 53, 55, 56, 57, 61, 63, 66, 80, 81})
_SNOW_CODES = frozenset({71, 73, 75, 77, 85, 86})
_FOG_CODES = frozenset({45, 48})
_CLOUDY_CODES = frozenset({2, 3})
_CLEAR_CODES = frozenset({0, 1})


def select_weather_sound_category(
	weather_code: Optional[int],
	is_day: Optional[bool] = True,
	wind_speed_kmh: Optional[float] = None,
	wind_threshold_kmh: float = 35.0,
) -> str:
	"""Maps WMO weather code, day/night flag, and wind speed to one of the 9 sound categories."""
	base_category = "cloudy"
	if weather_code is not None:
		try:
			code = int(weather_code)
		except (TypeError, ValueError):
			code = -1

		if code in _THUNDERSTORM_CODES:
			base_category = "thunderstorm"
		elif code in _HEAVY_RAIN_CODES:
			base_category = "heavy_rain"
		elif code in _RAIN_CODES:
			base_category = "rain"
		elif code in _SNOW_CODES:
			base_category = "snow"
		elif code in _FOG_CODES:
			base_category = "fog"
		elif code in _CLOUDY_CODES:
			base_category = "cloudy"
		elif code in _CLEAR_CODES:
			base_category = "clear_night" if is_day is False else "sunny"

	if (
		wind_speed_kmh is not None
		and float(wind_speed_kmh) >= float(wind_threshold_kmh)
		and base_category not in ("thunderstorm", "heavy_rain")
	):
		return "windy"

	return base_category


def select_weather_sound_filename(
	weather_code: Optional[int],
	is_day: Optional[bool] = True,
	wind_speed_kmh: Optional[float] = None,
	wind_threshold_kmh: float = 35.0,
) -> str:
	"""Returns the WAV filename (e.g. 'rain.wav') for the given atmospheric conditions."""
	category = select_weather_sound_category(
		weather_code=weather_code,
		is_day=is_day,
		wind_speed_kmh=wind_speed_kmh,
		wind_threshold_kmh=wind_threshold_kmh,
	)
	return f"{category}.wav"


def render_wav_variant(
	source_path: str,
	dest_path: str,
	gain: float = 1.0,
	max_duration_seconds: Optional[float] = None,
	tail_fade_seconds: float = 0.85,
) -> float:
	"""Trims (with smooth cosine fade-out) and scales a PCM WAV file using standard library only.

	Returns the resulting audio duration in seconds.
	"""
	with wave.open(source_path, "rb") as src:
		nchannels = src.getnchannels()
		sampwidth = src.getsampwidth()
		framerate = src.getframerate()
		total_frames = src.getnframes()

		if max_duration_seconds is not None and max_duration_seconds > 0:
			target_frames = min(total_frames, int(round(max_duration_seconds * framerate)))
		else:
			target_frames = total_frames

		trimmed = target_frames < total_frames
		raw_frames = src.readframes(target_frames)

	actual_duration = target_frames / float(max(1, framerate))
	need_gain = abs(gain - 1.0) >= 1e-3

	if not need_gain and not trimmed:
		scaled_bytes = raw_frames
	elif sampwidth == 2:
		samples = array("h")
		samples.frombytes(raw_frames)
		if sys.byteorder != "little":
			samples.byteswap()

		fade_frames = min(target_frames // 2, int(tail_fade_seconds * framerate)) if trimmed else 0
		fade_start_frame = target_frames - fade_frames
		cos = math.cos
		tanh = math.tanh
		pi = math.pi
		# Stereo-linked soft-knee ceiling (~ -0.5 dBFS = 30900) prevents clipping on High volume
		# while preserving 100% L/R stereo balance and phase coherence across 44.1/48 kHz streams
		knee = 24500.0
		ceiling = 31800.0
		span = ceiling - knee

		if nchannels == 2:
			# Fast stereo-linked frame processor (2 channels: Left & Right)
			body_end = fade_start_frame if (trimmed and fade_frames > 0) else target_frames
			if need_gain:
				if gain <= 1.0:
					for f_idx in range(body_end):
						base = f_idx * 2
						samples[base] = int(round(samples[base] * gain))
						samples[base + 1] = int(round(samples[base + 1] * gain))
				else:
					for f_idx in range(body_end):
						base = f_idx * 2
						l_val = samples[base] * gain
						r_val = samples[base + 1] * gain
						pk = abs(l_val) if abs(l_val) >= abs(r_val) else abs(r_val)
						if pk > knee:
							lim_g = (knee + span * tanh((pk - knee) / span)) / pk
							l_val *= lim_g
							r_val *= lim_g
						samples[base] = int(round(l_val))
						samples[base + 1] = int(round(r_val))

			if trimmed and fade_frames > 0:
				inv_fade = pi / float(fade_frames)
				for f_idx in range(fade_start_frame, target_frames):
					rem = target_frames - 1 - f_idx
					fg = gain * 0.5 * (1.0 - cos(rem * inv_fade))
					base = f_idx * 2
					l_val = samples[base] * fg
					r_val = samples[base + 1] * fg
					pk = abs(l_val) if abs(l_val) >= abs(r_val) else abs(r_val)
					if pk > knee:
						lim_g = (knee + span * tanh((pk - knee) / span)) / pk
						l_val *= lim_g
						r_val *= lim_g
					samples[base] = int(round(l_val))
					samples[base + 1] = int(round(r_val))
				if target_frames > 0:
					last_base = (target_frames - 1) * 2
					samples[last_base] = 0
					samples[last_base + 1] = 0
		else:
			# Mono or multi-channel frame-accurate processor
			n_ch = max(1, nchannels)
			for f_idx in range(target_frames):
				fg = gain
				if trimmed and fade_frames > 0 and f_idx >= fade_start_frame:
					rem = target_frames - 1 - f_idx
					fg *= 0.5 * (1.0 - cos(pi * (rem / float(fade_frames))))
				base = f_idx * n_ch
				pk = 0.0
				for c in range(n_ch):
					av = abs(samples[base + c] * fg)
					if av > pk:
						pk = av
				lim_g = ((knee + span * tanh((pk - knee) / span)) / pk) if pk > knee else 1.0
				eff_g = fg * lim_g
				for c in range(n_ch):
					val = int(round(samples[base + c] * eff_g))
					samples[base + c] = -32760 if val < -32760 else (32760 if val > 32760 else val)

		if sys.byteorder != "little":
			samples.byteswap()
		scaled_bytes = samples.tobytes()
	elif sampwidth == 1:
		out = bytearray(len(raw_frames))
		fade_frames = min(target_frames // 2, int(tail_fade_seconds * framerate)) if trimmed else 0
		fade_start_frame = target_frames - fade_frames
		for idx, b in enumerate(raw_frames):
			frame_idx = idx // max(1, nchannels)
			g = gain
			if trimmed and fade_frames > 0 and frame_idx >= fade_start_frame:
				rem = target_frames - 1 - frame_idx
				g *= 0.5 * (1.0 - math.cos(math.pi * (rem / float(fade_frames))))
			val = int(round((b - 128) * g + 128))
			out[idx] = 0 if val < 0 else (255 if val > 255 else val)
		scaled_bytes = bytes(out)
	elif sampwidth == 4:
		samples32 = array("i")
		samples32.frombytes(raw_frames)
		if sys.byteorder != "little":
			samples32.byteswap()
		limit = 2147483647
		fade_frames = min(target_frames // 2, int(tail_fade_seconds * framerate)) if trimmed else 0
		fade_start_frame = target_frames - fade_frames
		for idx in range(len(samples32)):
			frame_idx = idx // max(1, nchannels)
			g = gain
			if trimmed and fade_frames > 0 and frame_idx >= fade_start_frame:
				rem = target_frames - 1 - frame_idx
				g *= 0.5 * (1.0 - math.cos(math.pi * (rem / float(fade_frames))))
			val = int(round(samples32[idx] * g))
			samples32[idx] = -limit if val < -limit else (limit if val > limit else val)
		if sys.byteorder != "little":
			samples32.byteswap()
		scaled_bytes = samples32.tobytes()
	else:
		scaled_bytes = raw_frames

	os.makedirs(os.path.dirname(dest_path), exist_ok=True)
	tmp_path = f"{dest_path}.tmp.{threading.get_ident()}"
	with wave.open(tmp_path, "wb") as dst:
		dst.setnchannels(nchannels)
		dst.setsampwidth(sampwidth)
		dst.setframerate(framerate)
		dst.writeframes(scaled_bytes)
	os.replace(tmp_path, dest_path)
	return actual_duration


def compute_stereo_pan_gains(azimuth_deg: float) -> Tuple[float, float]:
	"""Computes constant-power `(left_gain, right_gain)` from a 0..360 deg azimuth (`sin(azimuth)`).

	- 0 deg (North) & 180 deg (South): balanced center (`~1.0, ~1.0`)
	- 90 deg (East): strong right speaker bias
	- 270 deg (West): strong left speaker bias
	"""
	pan = max(-1.0, min(1.0, math.sin(math.radians(float(azimuth_deg)))))
	# Keep subtle 15% cross-channel bleed so mono-leaning ears remain comfortable on headphones
	eff = 0.85 * pan
	angle = (eff + 1.0) * (math.pi * 0.25)
	norm = math.sqrt(2.0)
	return round(math.cos(angle) * norm, 4), round(math.sin(angle) * norm, 4)


def render_panned_wav(
	source_path: str,
	dest_path: str,
	azimuth_deg: float,
	gain: float = 1.0,
	max_duration_seconds: Optional[float] = None,
	tail_fade_seconds: float = 0.85,
) -> float:
	"""Applies stereo directional panning (`sin(azimuth_deg)`) to a 16-bit PCM WAV using Python stdlib only."""
	left_pan, right_pan = compute_stereo_pan_gains(azimuth_deg)
	l_mult = float(gain) * left_pan
	r_mult = float(gain) * right_pan

	with wave.open(source_path, "rb") as src:
		nchannels = src.getnchannels()
		sampwidth = src.getsampwidth()
		framerate = src.getframerate()
		total_frames = src.getnframes()

		if sampwidth != 2:
			return render_wav_variant(
				source_path=source_path,
				dest_path=dest_path,
				gain=gain,
				max_duration_seconds=max_duration_seconds,
				tail_fade_seconds=tail_fade_seconds,
			)

		if max_duration_seconds is not None and max_duration_seconds > 0:
			target_frames = min(total_frames, int(round(max_duration_seconds * framerate)))
		else:
			target_frames = total_frames
		trimmed = target_frames < total_frames
		raw_frames = src.readframes(target_frames)

	actual_duration = target_frames / float(max(1, framerate))
	src_samples = array("h")
	src_samples.frombytes(raw_frames)
	if sys.byteorder != "little":
		src_samples.byteswap()

	out_samples = array("h", [0]) * (target_frames * 2)
	fade_frames = min(target_frames // 2, int(tail_fade_seconds * framerate)) if trimmed else 0
	fade_start = target_frames - fade_frames
	cos = math.cos
	tanh = math.tanh
	pi = math.pi
	knee = 24500.0
	ceiling = 31800.0
	span = ceiling - knee

	for f_idx in range(target_frames):
		if nchannels >= 2:
			base_in = f_idx * nchannels
			s_l = float(src_samples[base_in])
			s_r = float(src_samples[base_in + 1])
		else:
			s_l = s_r = float(src_samples[f_idx])

		fg = 1.0
		if trimmed and fade_frames > 0 and f_idx >= fade_start:
			rem = target_frames - 1 - f_idx
			fg = 0.5 * (1.0 - cos(pi * (rem / float(fade_frames))))

		l_val = s_l * l_mult * fg
		r_val = s_r * r_mult * fg
		pk = abs(l_val) if abs(l_val) >= abs(r_val) else abs(r_val)
		if pk > knee:
			lim_g = (knee + span * tanh((pk - knee) / span)) / pk
			l_val *= lim_g
			r_val *= lim_g

		base_out = f_idx * 2
		out_samples[base_out] = int(round(l_val))
		out_samples[base_out + 1] = int(round(r_val))

	if trimmed and fade_frames > 0 and target_frames > 0:
		out_samples[(target_frames - 1) * 2] = 0
		out_samples[(target_frames - 1) * 2 + 1] = 0

	if sys.byteorder != "little":
		out_samples.byteswap()

	os.makedirs(os.path.dirname(dest_path), exist_ok=True)
	tmp_path = f"{dest_path}.tmp.{threading.get_ident()}"
	with wave.open(tmp_path, "wb") as dst:
		dst.setnchannels(2)
		dst.setsampwidth(2)
		dst.setframerate(framerate)
		dst.writeframes(out_samples.tobytes())
	os.replace(tmp_path, dest_path)
	return actual_duration


def scale_wav_pcm(source_path: str, dest_path: str, gain: float) -> bool:
	"""Backwards-compatible helper scaling WAV amplitude by `gain`."""
	render_wav_variant(source_path, dest_path, gain=gain, max_duration_seconds=None)
	return True


def _measure_wav_duration(filepath: str) -> float:
	try:
		with wave.open(filepath, "rb") as wf:
			return wf.getnframes() / float(max(1, wf.getframerate()))
	except Exception:
		return 0.0


class WeatherSoundManager:
	"""Manages resolution, duration trimming, volume scaling, immediate stopping, and nvwave playback."""

	def __init__(
		self,
		sounds_dir: str = SOUNDS_DIR,
		temp_cache_dir: Optional[str] = None,
		play_wave_fn: Optional[Callable[..., Any]] = None,
		stop_wave_fn: Optional[Callable[[], None]] = None,
		clock: Callable[[], float] = time.monotonic,
	) -> None:
		self.sounds_dir = sounds_dir
		self._cache_dir = temp_cache_dir or os.path.join(
			tempfile.gettempdir(),
			"nvda_globalWeatherModels_sounds_v12",
		)
		self._play_fn = play_wave_fn
		self._stop_fn = stop_wave_fn
		self._clock = clock
		self._lock = threading.RLock()
		# Cache key: (category, volume_level, duration_preset) -> (source_mtime_ns, cached_filepath, duration_sec)
		self._variant_cache: Dict[Tuple[str, str, str], Tuple[int, str, float]] = {}
		self._playing_until: float = 0.0
		self._silence_path: Optional[str] = None

	def get_sound_path(self, category: str) -> str:
		low_cat = category.lower()
		clean_cat = category[:-4] if (low_cat.endswith(".wav") or low_cat.endswith(".mp3")) else category
		clean_cat = CATEGORY_ALIASES.get(clean_cat, clean_cat)
		search_dirs = []
		if os.path.abspath(self.sounds_dir) == os.path.abspath(SOUNDS_DIR):
			try:
				from .audio_packs import get_sfx_pack_dir

				pack_dir = get_sfx_pack_dir()
				if os.path.isdir(pack_dir):
					search_dirs.append(pack_dir)
			except Exception:
				pass
		search_dirs.append(self.sounds_dir)

		for directory in search_dirs:
			wav_path = os.path.join(directory, f"{clean_cat}.wav")
			if os.path.isfile(wav_path):
				return wav_path
			mp3_path = os.path.join(directory, f"{clean_cat}.mp3")
			if os.path.isfile(mp3_path):
				return mp3_path
		return os.path.join(self.sounds_dir, f"{clean_cat}.wav")

	def _ensure_wav_source(self, src_path: Optional[str]) -> Optional[str]:
		"""Returns a playable `.wav` path, decoding `.mp3` inputs into cache via Windows ACM if needed."""
		if not src_path or not os.path.isfile(src_path):
			return None
		if not src_path.lower().endswith(".mp3"):
			return src_path

		try:
			st = os.stat(src_path)
			mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000))
			fsize = st.st_size
		except OSError:
			mtime_ns = 0
			fsize = 0

		cache_key = (f"__mp3_decoded__:{src_path}", str(fsize), "wav")
		with self._lock:
			cached = self._variant_cache.get(cache_key)
			if cached is not None and cached[0] == mtime_ns and os.path.isfile(cached[1]):
				return cached[1]

		try:
			try:
				from .music_bed_manager import _decode_mp3_via_windows_acm
			except ImportError:
				from music_bed_manager import _decode_mp3_via_windows_acm
			pcm, sr, n_ch = _decode_mp3_via_windows_acm(src_path)
			if len(pcm) == 0 or sr <= 0 or n_ch <= 0:
				return None
			if sys.byteorder != "little":
				pcm_le = array("h", pcm)
				pcm_le.byteswap()
				raw_pcm = pcm_le.tobytes()
			else:
				raw_pcm = pcm.tobytes()

			import hashlib
			stem = os.path.splitext(os.path.basename(src_path))[0]
			digest = hashlib.sha1(os.path.abspath(src_path).encode("utf-8", errors="replace")).hexdigest()[:10]
			dest_wav = os.path.join(self._cache_dir, f"{stem}_{digest}_src.wav")
			os.makedirs(self._cache_dir, exist_ok=True)
			tmp_wav = f"{dest_wav}.tmp.{threading.get_ident()}"
			with wave.open(tmp_wav, "wb") as wf:
				wf.setnchannels(int(n_ch))
				wf.setsampwidth(2)
				wf.setframerate(int(sr))
				wf.writeframes(raw_pcm)
			os.replace(tmp_wav, dest_wav)
			dur = (len(pcm) // max(1, int(n_ch))) / float(max(1, int(sr)))
			with self._lock:
				self._variant_cache[cache_key] = (mtime_ns, dest_wav, dur)
			return dest_wav
		except Exception:
			return None

	def get_wav_sound_path(self, category: str) -> Optional[str]:
		"""Resolves `category` and returns a `.wav` file path (decoding `.mp3` if needed)."""
		return self._ensure_wav_source(self.get_sound_path(category))

	@property
	def is_playing(self) -> bool:
		with self._lock:
			return self._clock() < self._playing_until

	def _ensure_silence_wav(self) -> Optional[str]:
		"""Creates a tiny 10ms stereo silent PCM WAV used to preempt nvwave.playWaveFile cleanly."""
		with self._lock:
			if self._silence_path and os.path.isfile(self._silence_path):
				return self._silence_path
			try:
				os.makedirs(self._cache_dir, exist_ok=True)
				sil_path = os.path.join(self._cache_dir, "_silence_stop_stereo.wav")
				if not os.path.isfile(sil_path):
					with wave.open(sil_path, "wb") as wf:
						wf.setnchannels(2)
						wf.setsampwidth(2)
						wf.setframerate(44100)
						wf.writeframes(b"\x00\x00\x00\x00" * 441)  # 10 ms stereo silence
				self._silence_path = sil_path
				return sil_path
			except Exception:
				return None

	def stop(self) -> bool:
		"""Immediately stops any currently playing weather sound effect. Returns True if stopped."""
		with self._lock:
			was_playing = self._clock() < self._playing_until
			self._playing_until = 0.0

		if not was_playing:
			return False

		try:
			if self._stop_fn is not None:
				self._stop_fn()
				return True

			# 1. If running inside NVDA and nvwave exposes its internal fileWavePlayer.stop(), invoke it
			if HAS_NVWAVE and nvwave is not None and self._play_fn is None:
				for attr_name in ("fileWavePlayer", "_globalWavePlayer"):
					player_obj = getattr(nvwave, attr_name, None)
					if player_obj is not None and hasattr(player_obj, "stop"):
						try:
							player_obj.stop()
							return True
						except Exception:
							pass

			# 2. Universal nvwave preemption fallback: playing a 10ms silent WAV immediately interrupts active playback
			player = self._play_fn
			if player is None and HAS_NVWAVE and nvwave is not None:
				player = nvwave.playWaveFile
			if player is not None:
				sil_path = self._ensure_silence_wav()
				if sil_path:
					try:
						player(sil_path, asynchronous=True)
					except TypeError:
						player(sil_path)
					return True
		except Exception:
			pass
		return True

	def _resolve_playable_path(
		self,
		category: str,
		volume: str = "medium",
		duration_preset: str = "long",
	) -> Tuple[Optional[str], float]:
		low_cat = category.lower()
		clean_cat = category[:-4] if (low_cat.endswith(".wav") or low_cat.endswith(".mp3")) else category
		clean_cat = CATEGORY_ALIASES.get(clean_cat, clean_cat)
		src_path = self._ensure_wav_source(self.get_sound_path(clean_cat))
		if not src_path or not os.path.isfile(src_path):
			return None, 0.0

		vol_key = volume if volume in VOLUME_FACTORS else "medium"
		dur_key = duration_preset if duration_preset in DURATION_PRESETS_SECONDS else "long"
		max_sec = DURATION_PRESETS_SECONDS[dur_key]
		src_dur = _measure_wav_duration(src_path)

		# Fast path: medium volume and source already fits within target duration preset
		if vol_key == "medium" and (src_dur <= max_sec + 0.15):
			return src_path, src_dur

		gain = VOLUME_FACTORS[vol_key]
		try:
			mtime_ns = os.stat(src_path).st_mtime_ns
		except OSError:
			return src_path, src_dur

		cache_key = (clean_cat, vol_key, dur_key)
		with self._lock:
			cached = self._variant_cache.get(cache_key)
			if cached is not None and cached[0] == mtime_ns and os.path.isfile(cached[1]):
				return cached[1], cached[2]

			dest_path = os.path.join(self._cache_dir, f"{clean_cat}_{vol_key}_{dur_key}.wav")
			try:
				out_dur = render_wav_variant(
					source_path=src_path,
					dest_path=dest_path,
					gain=gain,
					max_duration_seconds=max_sec,
				)
				self._variant_cache[cache_key] = (mtime_ns, dest_path, out_dur)
				return dest_path, out_dur
			except Exception:
				return src_path, src_dur

	def play_category(
		self,
		category: str,
		volume: str = "medium",
		duration_preset: str = "medium",
		fallback_category: Optional[str] = None,
	) -> bool:
		"""Stops any prior active sound and plays the requested sound asynchronously via nvwave."""
		try:
			if self.is_playing:
				self.stop()

			target_path, play_dur = self._resolve_playable_path(
				category,
				volume=volume,
				duration_preset=duration_preset,
			)
			if (not target_path or not os.path.isfile(target_path)) and fallback_category and fallback_category != category:
				target_path, play_dur = self._resolve_playable_path(
					fallback_category,
					volume=volume,
					duration_preset=duration_preset,
				)
			if not target_path or not os.path.isfile(target_path):
				return False

			player = self._play_fn
			if player is None and HAS_NVWAVE and nvwave is not None:
				player = nvwave.playWaveFile

			if player is None:
				return False

			try:
				player(target_path, asynchronous=True)
			except TypeError:
				player(target_path)

			with self._lock:
				self._playing_until = self._clock() + max(0.5, play_dur)
			return True
		except Exception:
			return False

	def play_panned_category(
		self,
		category: str,
		azimuth_deg: float,
		volume: str = "medium",
		duration_preset: str = "medium",
		fallback_category: Optional[str] = None,
	) -> bool:
		"""Plays a weather sound panned spatially in stereo according to compass `azimuth_deg`."""
		try:
			low_cat = category.lower()
			clean_cat = category[:-4] if (low_cat.endswith(".wav") or low_cat.endswith(".mp3")) else category
			clean_cat = CATEGORY_ALIASES.get(clean_cat, clean_cat)
			raw_path = self.get_sound_path(clean_cat)
			if not os.path.isfile(raw_path) and fallback_category and fallback_category != clean_cat:
				clean_cat = CATEGORY_ALIASES.get(fallback_category, fallback_category)
				raw_path = self.get_sound_path(clean_cat)
			src_path = self._ensure_wav_source(raw_path)
			if not src_path or not os.path.isfile(src_path):
				return False

			# If near dead-center (North/South/Overhead within 10 deg), use normal playback
			if abs(math.sin(math.radians(float(azimuth_deg)))) < 0.17:
				return self.play_category(clean_cat, volume=volume, duration_preset=duration_preset)

			if self.is_playing:
				self.stop()

			vol_key = volume if volume in VOLUME_FACTORS else "medium"
			dur_key = duration_preset if duration_preset in DURATION_PRESETS_SECONDS else "long"
			max_sec = DURATION_PRESETS_SECONDS[dur_key]
			gain = VOLUME_FACTORS[vol_key]
			az_bucket = int(round(float(azimuth_deg) / 15.0) * 15) % 360

			try:
				mtime_ns = os.stat(src_path).st_mtime_ns
			except OSError:
				mtime_ns = 0

			dest_path = os.path.join(self._cache_dir, f"{clean_cat}_pan{az_bucket}_{vol_key}_{dur_key}.wav")
			pan_key = (f"{clean_cat}:pan{az_bucket}", vol_key, dur_key)
			play_dur: Optional[float] = None
			with self._lock:
				cached = self._variant_cache.get(pan_key)
				if cached is not None and cached[0] == mtime_ns and os.path.isfile(cached[1]):
					dest_path, play_dur = cached[1], cached[2]

			if play_dur is None:
				play_dur = render_panned_wav(
					source_path=src_path,
					dest_path=dest_path,
					azimuth_deg=azimuth_deg,
					gain=gain,
					max_duration_seconds=max_sec,
				)
				with self._lock:
					self._variant_cache[pan_key] = (mtime_ns, dest_path, play_dur)

			player = self._play_fn
			if player is None and HAS_NVWAVE and nvwave is not None:
				player = nvwave.playWaveFile
			if player is None:
				return False

			try:
				player(dest_path, asynchronous=True)
			except TypeError:
				player(dest_path)

			with self._lock:
				self._playing_until = self._clock() + max(0.5, play_dur)
			return True
		except Exception:
			return self.play_category(category, volume=volume, duration_preset=duration_preset, fallback_category=fallback_category)

	def play_custom_wav(self, filepath: str, expected_duration: Optional[float] = None) -> bool:
		"""Stops any prior active sound and plays a synthesized WAV file (e.g. sonification curve) via nvwave."""
		try:
			if not filepath or not os.path.isfile(filepath):
				return False
			if self.is_playing:
				self.stop()

			player = self._play_fn
			if player is None and HAS_NVWAVE and nvwave is not None:
				player = nvwave.playWaveFile
			if player is None:
				return False

			dur = expected_duration if expected_duration is not None else _measure_wav_duration(filepath)
			try:
				player(filepath, asynchronous=True)
			except TypeError:
				player(filepath)

			with self._lock:
				self._playing_until = self._clock() + max(0.3, dur)
			return True
		except Exception:
			return False

	def play_for_weather(
		self,
		weather_code: Optional[int],
		is_day: Optional[bool] = True,
		wind_speed_kmh: Optional[float] = None,
		wind_threshold_kmh: float = 35.0,
		volume: str = "medium",
		duration_preset: str = "medium",
		enabled: bool = True,
	) -> Optional[str]:
		"""Determines and plays the matching weather sound if enabled; returns played category or None."""
		if not enabled:
			return None
		category = select_weather_sound_category(
			weather_code=weather_code,
			is_day=is_day,
			wind_speed_kmh=wind_speed_kmh,
			wind_threshold_kmh=wind_threshold_kmh,
		)
		if self.play_category(category, volume=volume, duration_preset=duration_preset):
			return category
		return None
