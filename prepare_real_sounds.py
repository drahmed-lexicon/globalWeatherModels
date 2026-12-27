# -*- coding: utf-8 -*-
"""High-fidelity real weather audio processor for Global Weather Models NVDA Add-on.

Processes authentic recordings from `raw_sounds/` (.wav, .flac, .ogg, .mp3) into
uncompressed 16-bit PCM WAV files inside `addon/globalPlugins/globalWeatherModels/sounds/`
with strict audio-fidelity guarantees:
  1. Preserves high sample rates (44100 Hz or 48000 Hz; never downsamples to <= 22050 Hz).
  2. Preserves full Stereo (2 channels) imaging (keeps Mono only if source itself is Mono).
  3. Extracts the cleanest, most representative 8-10s segment (default 9.2s) if source > 10s,
     skipping leading/trailing silence and avoiding raw clipped spikes; keeps full duration if <= 10s.
  4. Applies smooth raised-cosine fade-in (0.5s) and fade-out (1.5s) identically across stereo channels.
  5. Normalizes integrated loudness to -14.0 LUFS (ITU-R BS.1770-4 K-weighted) with a stereo-linked
     true-peak ceiling of -1.5 dBTP and TPDF dithering into 16-bit PCM for zero clipping.
  6. Preserves any existing fallback `.wav` files in `sounds/` for categories absent from `raw_sounds/`.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
from typing import Dict, List, Optional, Sequence, Tuple
import wave

try:
	import numpy as np  # type: ignore
	HAS_NUMPY = True
except ImportError:
	np = None  # type: ignore
	HAS_NUMPY = False

try:
	import soundfile as sf  # type: ignore
	HAS_SOUNDFILE = True
except ImportError:
	sf = None  # type: ignore
	HAS_SOUNDFILE = False

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_RAW_DIR = os.path.join(ROOT_DIR, "raw_sounds")
DEFAULT_SOUNDS_DIR = os.path.join(
	ROOT_DIR,
	"addon",
	"globalPlugins",
	"globalWeatherModels",
	"sounds",
)

SUPPORTED_EXTENSIONS = (".wav", ".wave", ".flac", ".ogg", ".mp3", ".m4a", ".aac")

# Canonical sound filenames expected by sound_manager.py
CANONICAL_SOUND_FILES: Tuple[str, ...] = (
	"sunny.wav",
	"clear_night.wav",
	"cloudy.wav",
	"fog.wav",
	"rain.wav",
	"heavy_rain.wav",
	"thunderstorm.wav",
	"snow.wav",
	"windy.wav",
	"marine.wav",
	"dust.wav",
	"alert.wav",
	"astronomy.wav",
	"eclipse.wav",
	"historical.wav",
	"earthquake.wav",
	"flood.wav",
	"disaster.wav",
	"metar.wav",
	"space_weather.wav",
	"iss.wav",
	"twilight.wav",
	"prayer.wav",
)

MAX_DURATION_SECONDS = 10.0
MAX_DURATION_OVERRIDES: Dict[str, float] = {
	"prayer.wav": 15.0,
}
TARGET_CLIP_DURATION_SECONDS = 9.2  # Clean 8-10s window
FADE_IN_SECONDS = 0.5
FADE_OUT_SECONDS = 1.5
TARGET_LUFS = -14.0
MAX_TRUE_PEAK_DBTP = -1.5
MAX_TRUE_PEAK_LINEAR = 10.0 ** (MAX_TRUE_PEAK_DBTP / 20.0)  # ~0.841395 (-1.5 dBTP)

# Ordered keyword rules (most specific first) mapping raw filenames to canonical weather categories
KEYWORD_MAPPING_RULES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
	("heavy_rain.wav", ("heavy_rain", "heavy-rain", "heavyrain", "downpour", "rain-drops", "raindrops")),
	("thunderstorm.wav", ("thunderstorm", "thunder", "lightning")),
	("clear_night.wav", ("clear_night", "clear-night", "crickets", "night", "nocturnal", "insects")),
	("snow.wav", ("blizzard", "snow", "cold-winds", "winter", "frost", "hail")),
	("marine.wav", ("marine", "sea-waves", "seawaves", "sea_waves", "ocean", "waves", "surf", "beach")),
	("rain.wav", ("light-rain", "light_rain", "rain", "drizzle", "shower")),
	("sunny.wav", ("sunny", "morning-birds", "morning_birds", "birds", "daytime", "clear-sky")),
	("fog.wav", ("fog", "mist", "haze")),
	("cloudy.wav", ("cloudy", "overcast", "clouds")),
	("dust.wav", ("dust", "sandstorm", "sand-storm", "haboob")),
	("astronomy.wav", ("astronomy", "night-sky", "stargazing", "cosmos", "stars", "moon")),
	("eclipse.wav", ("eclipse", "solar-eclipse", "lunar-eclipse")),
	("historical.wav", ("historical", "archive", "history", "chronicle", "retro")),
	("earthquake.wav", ("earthquake", "quake", "seismic", "tremor")),
	("flood.wav", ("flood", "river-flood", "river_flood", "glofas")),
	("disaster.wav", ("disaster", "catastrophe", "cyclone", "volcano", "wildfire", "eonet", "gdacs")),
	("metar.wav", ("metar", "airport", "aviation", "atc")),
	("space_weather.wav", ("space_weather", "space-weather", "geomagnetic", "solar-storm", "aurora")),
	("iss.wav", ("iss", "space-station", "space_station", "orbital")),
	("twilight.wav", ("twilight", "dusk", "dawn")),
	("prayer.wav", ("prayer", "adhan", "azan", "salah")),
	("alert.wav", ("alert", "alarm", "warning", "siren", "chime")),
	("windy.wav", ("windy", "wild-wind", "strong-wind", "wind", "gale", "breeze")),
)


@dataclass
class ProcessedSoundInfo:
	"""Verification metadata for a processed or preserved WAV file in `sounds/`."""

	canonical_name: str
	status: str  # "updated" | "preserved" | "missing"
	source_file: str
	channels: int
	sample_rate: int
	bit_depth: int
	duration_sec: float
	size_kb: float
	integrated_lufs: float
	peak_dbfs: float
	clipped_samples: int


def match_raw_files_to_categories(raw_dir: str) -> Dict[str, str]:
	"""Maps canonical sound filenames (e.g. 'rain.wav') to best matching source file paths in `raw_dir`."""
	if not os.path.isdir(raw_dir):
		return {}

	candidates: List[str] = []
	for fname in sorted(os.listdir(raw_dir)):
		full = os.path.join(raw_dir, fname)
		if os.path.isfile(full) and os.path.splitext(fname)[1].lower() in SUPPORTED_EXTENSIONS:
			candidates.append(full)

	assigned: Dict[str, str] = {}
	used_paths: set[str] = set()

	# Pass 1: Exact stem match (e.g., raw_sounds/fog.mp3 -> fog.wav, raw_sounds/ocean.wav -> marine.wav)
	stem_aliases = {os.path.splitext(c)[0].lower(): c for c in CANONICAL_SOUND_FILES}
	stem_aliases["ocean"] = "marine.wav"
	for path in candidates:
		stem = os.path.splitext(os.path.basename(path))[0].lower().strip()
		if stem in stem_aliases:
			target = stem_aliases[stem]
			if target not in assigned:
				assigned[target] = path
				used_paths.add(path)

	# Pass 2: Prioritized keyword matching
	for target_wav, keywords in KEYWORD_MAPPING_RULES:
		if target_wav in assigned:
			continue
		for path in candidates:
			if path in used_paths:
				continue
			low_name = os.path.basename(path).lower()
			if any(kw in low_name for kw in keywords):
				assigned[target_wav] = path
				used_paths.add(path)
				break

	return assigned


# =====================================================================
# Pure-Python RIFF WAV + SoundFile + FFmpeg Lossless Float Decoder
# =====================================================================

def _decode_riff_wav_pure_python(filepath: str) -> Tuple[List[List[float]], int]:
	"""Decodes PCM (8/16/24/32-bit), IEEE Float (32/64-bit), and WAVE_FORMAT_EXTENSIBLE RIFF WAV files."""
	with open(filepath, "rb") as fp:
		header = fp.read(12)
		if len(header) < 12:
			raise ValueError(f"Truncated WAV header: {filepath}")
		riff, _size, wave_id = struct.unpack("<4sI4s", header)
		if riff != b"RIFF" or wave_id != b"WAVE":
			raise ValueError(f"Not a valid RIFF WAVE file: {filepath}")

		audio_fmt = 0
		nchannels = 0
		sample_rate = 0
		block_align = 0
		bits_per_sample = 0
		raw_data = b""

		while True:
			chunk_hdr = fp.read(8)
			if len(chunk_hdr) < 8:
				break
			cid, csz = struct.unpack("<4sI", chunk_hdr)
			if cid == b"fmt ":
				fmt_bytes = fp.read(csz)
				if csz % 2 == 1:
					fp.seek(1, 1)
				audio_fmt, nchannels, sample_rate, _br, block_align, bits_per_sample = struct.unpack(
					"<HHIIHH", fmt_bytes[:16]
				)
				if audio_fmt == 0xFFFE and len(fmt_bytes) >= 40:
					# WAVE_FORMAT_EXTENSIBLE: actual format tag is first uint16 of SubFormat GUID
					audio_fmt = struct.unpack("<H", fmt_bytes[24:26])[0]
			elif cid == b"data":
				raw_data = fp.read(csz)
				if csz % 2 == 1:
					fp.seek(1, 1)
			else:
				fp.seek(csz + (csz % 2), 1)

	if not raw_data or nchannels <= 0 or sample_rate <= 0:
		raise ValueError(f"Missing audio stream data in {filepath}")

	bytes_per_sample = bits_per_sample // 8
	total_frames = len(raw_data) // max(1, block_align)
	channels: List[List[float]] = [[] for _ in range(nchannels)]

	if audio_fmt == 1:  # Integer PCM
		if bytes_per_sample == 2:
			vals = struct.unpack(f"<{total_frames * nchannels}h", raw_data[: total_frames * nchannels * 2])
			scale = 1.0 / 32768.0
			for ch in range(nchannels):
				channels[ch] = [v * scale for v in vals[ch::nchannels]]
		elif bytes_per_sample == 3:
			# 24-bit signed little-endian PCM
			scale24 = 1.0 / 8388608.0
			mv = memoryview(raw_data)
			idx = 0
			for _f in range(total_frames):
				for ch in range(nchannels):
					b0 = mv[idx]
					b1 = mv[idx + 1]
					b2 = mv[idx + 2]
					idx += 3
					ival = b0 | (b1 << 8) | (b2 << 16)
					if ival & 0x800000:
						ival -= 0x1000000
					channels[ch].append(ival * scale24)
		elif bytes_per_sample == 4:
			vals32 = struct.unpack(f"<{total_frames * nchannels}i", raw_data[: total_frames * nchannels * 4])
			scale32 = 1.0 / 2147483648.0
			for ch in range(nchannels):
				channels[ch] = [v * scale32 for v in vals32[ch::nchannels]]
		elif bytes_per_sample == 1:
			for ch in range(nchannels):
				channels[ch] = [(b - 128) / 128.0 for b in raw_data[ch : total_frames * nchannels : nchannels]]
		else:
			raise ValueError(f"Unsupported PCM bit depth {bits_per_sample} in {filepath}")
	elif audio_fmt == 3:  # IEEE Float
		fmt_char = "f" if bytes_per_sample == 4 else "d"
		vals_f = struct.unpack(
			f"<{total_frames * nchannels}{fmt_char}",
			raw_data[: total_frames * nchannels * bytes_per_sample],
		)
		for ch in range(nchannels):
			channels[ch] = [float(v) for v in vals_f[ch::nchannels]]
	else:
		raise ValueError(f"Unsupported WAV format tag {audio_fmt} in {filepath}")

	return channels, sample_rate


def load_audio_high_precision(filepath: str) -> Tuple[object, int, int]:
	"""Loads any supported audio file into float64 shape (N, C) with original sample rate (44.1/48 kHz)."""
	ext = os.path.splitext(filepath)[1].lower()

	# 1. Prefer soundfile (libsndfile) when available: fast C-speed float64 decoding of WAV/24-bit/FLAC/OGG/MP3
	if HAS_SOUNDFILE and HAS_NUMPY:
		try:
			data, sr = sf.read(filepath, dtype="float64", always_2d=True)
			return data, int(sr), int(data.shape[1])
		except Exception:
			pass

	# 2. If ffmpeg is available on system PATH (especially for compressed formats without soundfile)
	ffmpeg_bin = shutil.which("ffmpeg")
	if ffmpeg_bin is not None:
		with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
			tmp_wav = tmp.name
		try:
			cmd = [
				ffmpeg_bin,
				"-y",
				"-v",
				"error",
				"-i",
				filepath,
				"-c:a",
				"pcm_f32le",
				tmp_wav,
			]
			subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
			ch_lists, sr = _decode_riff_wav_pure_python(tmp_wav)
			if HAS_NUMPY:
				arr = np.column_stack([np.asarray(ch, dtype=np.float64) for ch in ch_lists])
				return arr, sr, len(ch_lists)
			return ch_lists, sr, len(ch_lists)
		finally:
			if os.path.exists(tmp_wav):
				try:
					os.remove(tmp_wav)
				except OSError:
					pass

	# 3. Pure-Python RIFF WAV decoder (handles 16/24/32-bit PCM, IEEE Float, and WAVE_FORMAT_EXTENSIBLE)
	if ext in (".wav", ".wave"):
		ch_lists, sr = _decode_riff_wav_pure_python(filepath)
		if HAS_NUMPY:
			arr = np.column_stack([np.asarray(ch, dtype=np.float64) for ch in ch_lists])
			return arr, sr, len(ch_lists)
		return ch_lists, sr, len(ch_lists)

	raise RuntimeError(
		f"Cannot decode compressed audio file {filepath} without soundfile or ffmpeg installed."
	)


# =====================================================================
# Signal Processing: Rate/Channel Policy, Best 8-10s Window, Fades, LUFS
# =====================================================================

def _ensure_high_fidelity_rate_and_channels(
	data: object,
	sample_rate: int,
) -> Tuple[object, int]:
	"""Preserves Stereo (2ch) or Mono (1ch), and guarantees 44100 Hz or 48000 Hz sample rate."""
	if HAS_NUMPY:
		arr = np.asarray(data, dtype=np.float64)
		if arr.ndim == 1:
			arr = arr[:, None]
		# Fold >2 surround channels cleanly to Stereo while leaving 2ch Stereo & 1ch Mono untouched
		if arr.shape[1] > 2:
			left = arr[:, 0] + 0.7071 * np.sum(arr[:, 2::2], axis=1)
			right = arr[:, 1] + 0.7071 * np.sum(arr[:, 3::2], axis=1)
			arr = np.column_stack([left, right])

		target_sr = sample_rate
		if sample_rate < 44100:
			target_sr = 44100
		elif sample_rate not in (44100, 48000):
			target_sr = 48000 if sample_rate > 44100 else 44100

		if target_sr != sample_rate:
			old_len = arr.shape[0]
			new_len = max(1, int(round(old_len * (target_sr / float(sample_rate)))))
			x_old = np.linspace(0.0, 1.0, old_len, endpoint=False)
			x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
			resampled = np.column_stack(
				[np.interp(x_new, x_old, arr[:, ch]) for ch in range(arr.shape[1])]
			)
			return resampled, target_sr
		return arr, sample_rate

	# Pure-Python list-of-channels path
	ch_lists: List[List[float]] = list(data)  # type: ignore
	if len(ch_lists) > 2:
		ch_lists = [ch_lists[0], ch_lists[1]]
	target_sr = 44100 if sample_rate < 44100 else (sample_rate if sample_rate in (44100, 48000) else 48000)
	if target_sr != sample_rate:
		old_len = len(ch_lists[0])
		new_len = max(1, int(round(old_len * (target_sr / float(sample_rate)))))
		ratio = (old_len - 1) / float(max(1, new_len - 1))
		new_chs: List[List[float]] = []
		for ch in ch_lists:
			out_c: List[float] = []
			for i in range(new_len):
				pos = i * ratio
				i0 = int(pos)
				frac = pos - i0
				i1 = min(old_len - 1, i0 + 1)
				out_c.append(ch[i0] * (1.0 - frac) + ch[i1] * frac)
			new_chs.append(out_c)
		return new_chs, target_sr
	return ch_lists, sample_rate


def select_cleanest_segment(
	data: object,
	sample_rate: int,
	category_name: str,
	max_duration_sec: float = MAX_DURATION_SECONDS,
	target_clip_sec: float = TARGET_CLIP_DURATION_SECONDS,
) -> object:
	"""Trims leading silence and selects the cleanest 8-10s window if recording exceeds 10s."""
	if HAS_NUMPY:
		arr = np.asarray(data, dtype=np.float64)
		total_frames = arr.shape[0]
		total_dur = total_frames / float(sample_rate)

		# If <= 10.0s, retain full duration as requested
		if total_dur <= max_duration_sec:
			return arr.copy()

		# Compute 50ms block energy profile in dBFS to detect leading/trailing silence & clipped spikes
		block_frames = max(1, int(0.05 * sample_rate))
		n_blocks = total_frames // block_frames
		trimmed_view = arr[: n_blocks * block_frames].reshape(n_blocks, block_frames, arr.shape[1])
		block_ms = np.mean(trimmed_view ** 2, axis=(1, 2))
		block_db = 10.0 * np.log10(block_ms + 1e-12)
		block_peak = np.max(np.abs(trimmed_view), axis=(1, 2))

		overall_p90_db = float(np.percentile(block_db, 90))
		silence_thresh_db = max(-48.0, overall_p90_db - 26.0)

		active_indices = np.where(block_db >= silence_thresh_db)[0]
		if len(active_indices) > 0:
			first_active_block = int(active_indices[0])
			last_active_block = int(active_indices[-1]) + 1
		else:
			first_active_block = 0
			last_active_block = n_blocks

		active_span_sec = (last_active_block - first_active_block) * 0.05
		clip_sec = min(target_clip_sec, max(8.0, min(max_duration_sec, active_span_sec)))
		win_blocks = max(1, int(round(clip_sec / 0.05)))

		if last_active_block - first_active_block <= win_blocks:
			start_frame = max(0, min(first_active_block * block_frames, total_frames - int(8.0 * sample_rate)))
			end_frame = min(total_frames, start_frame + int(round(target_clip_sec * sample_rate)))
			return arr[start_frame:end_frame].copy()

		# Evaluate candidate windows every 0.25s (5 blocks)
		hop_blocks = 5
		best_score = -1e18
		best_start_block = first_active_block
		is_dynamic_event = "thunder" in category_name or "marine" in category_name

		for sb in range(first_active_block, last_active_block - win_blocks + 1, hop_blocks):
			eb = sb + win_blocks
			w_db = block_db[sb:eb]
			w_pk = block_peak[sb:eb]

			mean_db = float(np.mean(w_db))
			# Penalize dead gaps inside the window so ambience never drops out mid-clip
			quiet_fraction = float(np.mean(w_db < (overall_p90_db - 22.0)))
			very_quiet_fraction = float(np.mean(w_db < -45.0))
			# Penalize raw clipped spikes (>= 0.995 full scale) to guarantee pristine unclipped source audio
			clipped_blocks = int(np.sum(w_pk >= 0.995))

			# Ensure fade-in (first 0.5s) and fade-out (last 1.5s) don't swallow the main acoustic feature
			core_db = float(np.mean(w_db[10 : max(12, win_blocks - 30)]))

			score = (
				1.0 * mean_db
				+ 0.8 * core_db
				- 28.0 * quiet_fraction
				- 45.0 * very_quiet_fraction
				- 18.0 * clipped_blocks
			)
			if is_dynamic_event:
				# Favor expressive early/mid thunder roll or wave crest
				early_peak_db = float(np.percentile(w_db[6 : max(8, win_blocks - 30)], 92))
				score += 0.65 * early_peak_db

			if score > best_score:
				best_score = score
				best_start_block = sb

		start_frame = best_start_block * block_frames
		clip_frames = int(round(target_clip_sec * sample_rate))
		if start_frame + clip_frames > total_frames:
			start_frame = max(0, total_frames - clip_frames)
		return arr[start_frame : start_frame + clip_frames].copy()

	# Pure-Python fallback
	ch_lists: List[List[float]] = list(data)  # type: ignore
	total_frames = len(ch_lists[0])
	if total_frames / float(sample_rate) <= max_duration_sec:
		return [list(c) for c in ch_lists]
	clip_frames = int(round(target_clip_sec * sample_rate))
	# Skip leading frames below -42 dBFS (~0.008)
	start_f = 0
	limit_f = max(0, total_frames - clip_frames)
	while start_f < limit_f and max(abs(c[start_f]) for c in ch_lists) < 0.008:
		start_f += 1
	return [c[start_f : start_f + clip_frames] for c in ch_lists]


def apply_raised_cosine_fades(
	data: object,
	sample_rate: int,
	fade_in_sec: float = FADE_IN_SECONDS,
	fade_out_sec: float = FADE_OUT_SECONDS,
) -> object:
	"""Applies click-free 0.5s fade-in and 1.5s fade-out identically across all channels."""
	if HAS_NUMPY:
		arr = np.array(data, dtype=np.float64, copy=True)
		n_frames = arr.shape[0]
		fi = min(n_frames // 3, max(1, int(round(fade_in_sec * sample_rate))))
		fo = min(n_frames // 2, max(1, int(round(fade_out_sec * sample_rate))))

		in_curve = 0.5 * (1.0 - np.cos(np.pi * np.arange(fi, dtype=np.float64) / float(fi)))
		out_curve = 0.5 * (1.0 - np.cos(np.pi * np.arange(fo - 1, -1, -1, dtype=np.float64) / float(fo)))

		arr[:fi, :] *= in_curve[:, None]
		arr[n_frames - fo :, :] *= out_curve[:, None]
		arr[0, :] = 0.0
		arr[-1, :] = 0.0
		return arr

	ch_lists: List[List[float]] = [list(c) for c in data]  # type: ignore
	n_frames = len(ch_lists[0])
	fi = min(n_frames // 3, max(1, int(round(fade_in_sec * sample_rate))))
	fo = min(n_frames // 2, max(1, int(round(fade_out_sec * sample_rate))))
	for i in range(fi):
		g = 0.5 * (1.0 - math.cos(math.pi * (i / float(fi))))
		for c in ch_lists:
			c[i] *= g
	for j in range(fo):
		rem = fo - 1 - j
		g = 0.5 * (1.0 - math.cos(math.pi * (rem / float(fo))))
		for c in ch_lists:
			c[n_frames - fo + j] *= g
	for c in ch_lists:
		c[0] = 0.0
		c[-1] = 0.0
	return ch_lists


def _k_weighting_biquad_coeffs(sample_rate: int) -> Tuple[Tuple[float, ...], Tuple[float, ...]]:
	"""Returns ITU-R BS.1770-4 Stage 1 (high-shelf) and Stage 2 (RLB high-pass) biquad coefficients."""
	if sample_rate == 48000:
		# Exact ITU-R BS.1770-4 Table 1 & Table 2 coefficients for 48000 Hz
		stage1 = (
			1.53512485958697,
			-2.69169618940638,
			1.19839281085285,
			-1.69065929318241,
			0.73248077421585,
		)
		stage2 = (
			1.0,
			-2.0,
			1.0,
			-1.99004745483398,
			0.99007225036621,
		)
		return stage1, stage2

	# Bilinear transform of ITU-R BS.1770-4 analog prototypes for 44100 Hz (or arbitrary fs)
	fs = float(sample_rate)
	# Stage 1: High-shelf (+3.99984385397 dB, f0 = 1681.974450955533 Hz, Q = 0.7071752369554196)
	db = 3.999843853973347
	f0 = 1681.974450955533
	q1 = 0.7071752369554196
	k1 = math.tan(math.pi * f0 / fs)
	vh = 10.0 ** (db / 20.0)
	vb = vh ** 0.4996667741545416
	a0_1 = 1.0 + k1 / q1 + k1 * k1
	b0_1 = (vh + vb * k1 / q1 + k1 * k1) / a0_1
	b1_1 = 2.0 * (k1 * k1 - vh) / a0_1
	b2_1 = (vh - vb * k1 / q1 + k1 * k1) / a0_1
	a1_1 = 2.0 * (k1 * k1 - 1.0) / a0_1
	a2_1 = (1.0 - k1 / q1 + k1 * k1) / a0_1

	# Stage 2: RLB high-pass (f0 = 38.13547087602444 Hz, Q = 0.5003270373238773)
	f2 = 38.13547087602444
	q2 = 0.5003270373238773
	k2 = math.tan(math.pi * f2 / fs)
	a0_2 = 1.0 + k2 / q2 + k2 * k2
	b0_2 = 1.0 / a0_2
	b1_2 = -2.0 / a0_2
	b2_2 = 1.0 / a0_2
	a1_2 = 2.0 * (k2 * k2 - 1.0) / a0_2
	a2_2 = (1.0 - k2 / q2 + k2 * k2) / a0_2

	return (b0_1, b1_1, b2_1, a1_1, a2_1), (b0_2, b1_2, b2_2, a1_2, a2_2)


def _apply_biquad_1d(samples: Sequence[float], coeffs: Tuple[float, ...]) -> List[float]:
	b0, b1, b2, a1, a2 = coeffs
	z1 = 0.0
	z2 = 0.0
	out = [0.0] * len(samples)
	for i, x in enumerate(samples):
		y = b0 * x + z1
		z1 = b1 * x - a1 * y + z2
		z2 = b2 * x - a2 * y
		out[i] = y
	return out


def measure_integrated_lufs(data: object, sample_rate: int) -> float:
	"""Measures integrated loudness in LUFS according to ITU-R BS.1770-4 (with 400ms gating)."""
	stage1, stage2 = _k_weighting_biquad_coeffs(sample_rate)

	if HAS_NUMPY:
		arr = np.asarray(data, dtype=np.float64)
		if arr.ndim == 1:
			arr = arr[:, None]
		n_frames, n_ch = arr.shape

		try:
			from scipy.signal import lfilter  # type: ignore
			b1 = np.array([stage1[0], stage1[1], stage1[2]], dtype=np.float64)
			a1 = np.array([1.0, stage1[3], stage1[4]], dtype=np.float64)
			b2 = np.array([stage2[0], stage2[1], stage2[2]], dtype=np.float64)
			a2 = np.array([1.0, stage2[3], stage2[4]], dtype=np.float64)
			y = lfilter(b2, a2, lfilter(b1, a1, arr, axis=0), axis=0)
		except Exception:
			cols = []
			for ch in range(n_ch):
				s1 = _apply_biquad_1d(arr[:, ch].tolist(), stage1)
				s2 = _apply_biquad_1d(s1, stage2)
				cols.append(np.asarray(s2, dtype=np.float64))
			y = np.column_stack(cols)

		# Sum mean-square energy across channels (G_i = 1.0 for Left, Right, Mono)
		frame_power = np.sum(y ** 2, axis=1)
		block_len = int(round(0.400 * sample_rate))
		step_len = int(round(0.100 * sample_rate))
		if n_frames < block_len:
			mean_p = float(np.mean(frame_power))
			return -0.691 + 10.0 * math.log10(max(1e-12, mean_p))

		block_energies: List[float] = []
		for start in range(0, n_frames - block_len + 1, step_len):
			block_energies.append(float(np.mean(frame_power[start : start + block_len])))

		# Absolute gate at -70 LKFS
		abs_gate_energies = [
			e for e in block_energies if (-0.691 + 10.0 * math.log10(max(1e-12, e))) > -70.0
		]
		if not abs_gate_energies:
			return -70.0

		rel_thresh_lufs = -0.691 + 10.0 * math.log10(sum(abs_gate_energies) / len(abs_gate_energies)) - 10.0
		gated = [
			e for e in abs_gate_energies if (-0.691 + 10.0 * math.log10(max(1e-12, e))) > rel_thresh_lufs
		]
		final_e = (sum(gated) / len(gated)) if gated else (sum(abs_gate_energies) / len(abs_gate_energies))
		return -0.691 + 10.0 * math.log10(max(1e-12, final_e))

	# Pure-Python path
	ch_lists: List[List[float]] = list(data)  # type: ignore
	n_frames = len(ch_lists[0])
	weighted = [_apply_biquad_1d(_apply_biquad_1d(c, stage1), stage2) for c in ch_lists]
	total_power = 0.0
	for i in range(n_frames):
		total_power += sum(w[i] * w[i] for w in weighted)
	mean_power = total_power / float(max(1, n_frames))
	return -0.691 + 10.0 * math.log10(max(1e-12, mean_power))


def normalize_loudness_and_limit_peaks(
	data: object,
	sample_rate: int,
	target_lufs: float = TARGET_LUFS,
	ceiling_linear: float = MAX_TRUE_PEAK_LINEAR,
) -> Tuple[object, float, float]:
	"""Normalizes integrated loudness to -14 LUFS with a transparent stereo-linked -1.5 dBTP limiter."""
	current_lufs = measure_integrated_lufs(data, sample_rate)
	gain_db = max(-24.0, min(28.0, target_lufs - current_lufs))
	linear_gain = 10.0 ** (gain_db / 20.0)

	if HAS_NUMPY:
		arr = np.asarray(data, dtype=np.float64) * linear_gain

		# Stereo-linked soft-knee lookahead peak envelope limiter so transient droplets/chirps
		# never clip while keeping integrated loudness centered cleanly around -14 LUFS
		frame_abs = np.max(np.abs(arr), axis=1)
		knee = ceiling_linear * 0.86

		if float(np.max(frame_abs)) > knee:
			# Smooth 4ms attack / 45ms release gain reduction envelope (shared across L & R!)
			span = ceiling_linear - knee
			instant_gr = np.ones_like(frame_abs)
			over_mask = frame_abs > knee
			over_vals = frame_abs[over_mask]
			compressed = knee + span * np.tanh((over_vals - knee) / max(1e-6, span))
			instant_gr[over_mask] = compressed / over_vals

			# Lookahead minimum window (~2.5 ms) so zero inter-sample peaks slip past
			lookahead = max(1, int(0.0025 * sample_rate))
			try:
				from scipy.ndimage import minimum_filter1d  # type: ignore
				gr_env = minimum_filter1d(instant_gr, size=lookahead * 2 + 1, mode="nearest")
			except Exception:
				gr_env = instant_gr

			# Smooth release (~35 ms exponential one-pole) for artifact-free transparency
			rel_coeff = math.exp(-1.0 / max(1.0, 0.035 * sample_rate))
			smoothed_gr = gr_env.copy()
			cur_g = 1.0
			for i in range(len(smoothed_gr)):
				target_g = float(smoothed_gr[i])
				if target_g < cur_g:
					cur_g = target_g
				else:
					cur_g = rel_coeff * cur_g + (1.0 - rel_coeff) * target_g
				smoothed_gr[i] = cur_g

			arr *= smoothed_gr[:, None]

			# Re-trim loudness slightly if heavy transient limiting pulled LUFS down by > 0.8 LU
			post_lufs = measure_integrated_lufs(arr, sample_rate)
			if post_lufs < target_lufs - 0.8:
				headroom = ceiling_linear / max(1e-9, float(np.max(np.abs(arr))))
				makeup = min(headroom * 0.995, 10.0 ** (min(2.5, target_lufs - post_lufs) / 20.0))
				if makeup > 1.0:
					arr *= makeup

		# Final hard safety clamp at -1.5 dBTP ceiling (leave first/last sample at exact 0.0)
		np.clip(arr, -ceiling_linear, ceiling_linear, out=arr)
		arr[0, :] = 0.0
		arr[-1, :] = 0.0

		final_lufs = measure_integrated_lufs(arr, sample_rate)
		final_peak_db = 20.0 * math.log10(max(1e-12, float(np.max(np.abs(arr)))))
		return arr, final_lufs, final_peak_db

	# Pure-Python path
	ch_lists: List[List[float]] = [[x * linear_gain for x in c] for c in data]  # type: ignore
	knee = ceiling_linear * 0.86
	span = ceiling_linear - knee
	n_frames = len(ch_lists[0])
	max_abs = 1e-12
	for i in range(n_frames):
		pk = max(abs(c[i]) for c in ch_lists)
		if pk > knee:
			comp = knee + span * math.tanh((pk - knee) / max(1e-6, span))
			g = comp / pk
			for c in ch_lists:
				c[i] *= g
			pk = max(abs(c[i]) for c in ch_lists)
		if pk > max_abs:
			max_abs = pk
	for c in ch_lists:
		c[0] = 0.0
		c[-1] = 0.0
	final_lufs = measure_integrated_lufs(ch_lists, sample_rate)
	return ch_lists, final_lufs, 20.0 * math.log10(max_abs)


def write_16bit_pcm_wav(filepath: str, data: object, sample_rate: int) -> None:
	"""Writes standard uncompressed 16-bit PCM WAV with TPDF dithering (zero clipping)."""
	os.makedirs(os.path.dirname(filepath), exist_ok=True)
	tmp_path = f"{filepath}.tmp.{os.getpid()}"

	if HAS_NUMPY:
		arr = np.asarray(data, dtype=np.float64)
		if arr.ndim == 1:
			arr = arr[:, None]
		n_frames, n_ch = arr.shape

		# Deterministic TPDF dither (+/- 1 LSB triangular PDF) eliminates 24->16-bit quantization floor noise
		rng = np.random.default_rng(seed=20261212)
		dither = (rng.random((n_frames, n_ch)) - rng.random((n_frames, n_ch))) / 32768.0
		dither[0, :] = 0.0
		dither[-1, :] = 0.0

		scaled = np.rint((arr + dither) * 32767.0)
		np.clip(scaled, -32760, 32760, out=scaled)
		pcm_i16 = scaled.astype("<i2")
		pcm_i16[0, :] = 0
		pcm_i16[-1, :] = 0
		raw_bytes = pcm_i16.tobytes()
	else:
		ch_lists: List[List[float]] = list(data)  # type: ignore
		n_ch = len(ch_lists)
		n_frames = len(ch_lists[0])
		rng_py = random.Random(20261212)
		interleaved: List[int] = []
		for i in range(n_frames):
			is_edge = i == 0 or i == n_frames - 1
			for c in range(n_ch):
				d = 0.0 if is_edge else ((rng_py.random() - rng_py.random()) / 32768.0)
				v = int(round((ch_lists[c][i] + d) * 32767.0))
				v = -32760 if v < -32760 else (32760 if v > 32760 else v)
				interleaved.append(0 if is_edge else v)
		raw_bytes = struct.pack(f"<{len(interleaved)}h", *interleaved)

	with wave.open(tmp_path, "wb") as wf:
		wf.setnchannels(n_ch)
		wf.setsampwidth(2)  # Uncompressed 16-bit PCM
		wf.setframerate(sample_rate)
		wf.writeframes(raw_bytes)
	os.replace(tmp_path, filepath)


def inspect_wav_file(
	filepath: str,
	canonical_name: str,
	status: str,
	source_file: str,
) -> ProcessedSoundInfo:
	"""Programmatically verifies WAV header, bit depth, sample rate, channels, loudness, and zero clipping."""
	with wave.open(filepath, "rb") as wf:
		n_ch = wf.getnchannels()
		sampwidth = wf.getsampwidth()
		sr = wf.getframerate()
		n_frames = wf.getnframes()
		comp_type = wf.getcomptype()
		raw_bytes = wf.readframes(n_frames)

	if comp_type != "NONE" or sampwidth != 2:
		raise ValueError(f"{canonical_name}: Expected uncompressed 16-bit PCM WAV, got {comp_type} / {sampwidth*8}-bit")
	if sr not in (44100, 48000):
		raise ValueError(f"{canonical_name}: Sample rate {sr} Hz violates high-fidelity 44100/48000 Hz policy")
	if n_ch not in (1, 2):
		raise ValueError(f"{canonical_name}: Invalid channel count {n_ch}")

	if HAS_NUMPY:
		pcm = np.frombuffer(raw_bytes, dtype="<i2").reshape(-1, n_ch)
		max_int = int(np.max(np.abs(pcm))) if pcm.size else 0
		clipped_count = int(np.sum(np.abs(pcm) >= 32766))
		float_arr = pcm.astype(np.float64) / 32768.0
		lufs = measure_integrated_lufs(float_arr, sr)
	else:
		vals = struct.unpack(f"<{n_frames * n_ch}h", raw_bytes)
		max_int = max((abs(v) for v in vals), default=0)
		clipped_count = sum(1 for v in vals if abs(v) >= 32766)
		chs = [[v / 32768.0 for v in vals[c::n_ch]] for c in range(n_ch)]
		lufs = measure_integrated_lufs(chs, sr)

	if max_int < 500:
		raise ValueError(f"{canonical_name}: Audio file is silent or near-silent (max PCM={max_int})")
	if clipped_count > 0:
		raise ValueError(f"{canonical_name}: Detected {clipped_count} clipped PCM samples!")

	peak_dbfs = 20.0 * math.log10(max(1e-12, max_int / 32767.0))
	dur = n_frames / float(sr)
	size_kb = os.path.getsize(filepath) / 1024.0

	return ProcessedSoundInfo(
		canonical_name=canonical_name,
		status=status,
		source_file=source_file,
		channels=n_ch,
		sample_rate=sr,
		bit_depth=sampwidth * 8,
		duration_sec=dur,
		size_kb=size_kb,
		integrated_lufs=lufs,
		peak_dbfs=peak_dbfs,
		clipped_samples=clipped_count,
	)


def prepare_all_real_sounds(
	raw_dir: str = DEFAULT_RAW_DIR,
	sounds_dir: str = DEFAULT_SOUNDS_DIR,
	verbose: bool = True,
) -> List[ProcessedSoundInfo]:
	"""Processes all matching recordings in `raw_dir` into `sounds_dir` and preserves fallback files."""
	os.makedirs(sounds_dir, exist_ok=True)

	# Migrate legacy ocean.wav -> marine.wav if marine.wav is absent before processing
	legacy_ocean = os.path.join(sounds_dir, "ocean.wav")
	target_marine = os.path.join(sounds_dir, "marine.wav")
	if os.path.isfile(legacy_ocean) and not os.path.isfile(target_marine):
		shutil.copy2(legacy_ocean, target_marine)

	matched = match_raw_files_to_categories(raw_dir)
	results: List[ProcessedSoundInfo] = []

	for canonical_wav in CANONICAL_SOUND_FILES:
		dest_path = os.path.join(sounds_dir, canonical_wav)
		raw_source = matched.get(canonical_wav)

		if raw_source is not None:
			raw_data, raw_sr, _raw_ch = load_audio_high_precision(raw_source)
			hi_data, hi_sr = _ensure_high_fidelity_rate_and_channels(raw_data, raw_sr)
			segment = select_cleanest_segment(hi_data, hi_sr, canonical_wav)
			seg_frames = int(segment.shape[0]) if HAS_NUMPY else len(segment[0])  # type: ignore[attr-defined, arg-type]
			seg_dur = seg_frames / float(max(1, hi_sr))
			if seg_dur < 6.0:
				fade_in_sec = min(FADE_IN_SECONDS, seg_dur * 0.10)
				fade_out_sec = min(FADE_OUT_SECONDS, seg_dur * 0.22)
			else:
				fade_in_sec = FADE_IN_SECONDS
				fade_out_sec = FADE_OUT_SECONDS
			faded = apply_raised_cosine_fades(segment, hi_sr, fade_in_sec, fade_out_sec)
			norm_data, _lufs, _pk = normalize_loudness_and_limit_peaks(
				faded,
				hi_sr,
				target_lufs=TARGET_LUFS,
				ceiling_linear=MAX_TRUE_PEAK_LINEAR,
			)
			write_16bit_pcm_wav(dest_path, norm_data, hi_sr)
			info = inspect_wav_file(
				dest_path,
				canonical_name=canonical_wav,
				status="updated",
				source_file=os.path.basename(raw_source),
			)
			if info.channels != 2 and _raw_ch >= 2:
				raise RuntimeError(f"Stereo preservation failed for {canonical_wav}")
			results.append(info)
		elif os.path.isfile(dest_path):
			info = inspect_wav_file(
				dest_path,
				canonical_name=canonical_wav,
				status="preserved",
				source_file="(kept existing in sounds/)",
			)
			results.append(info)
		else:
			results.append(
				ProcessedSoundInfo(
					canonical_name=canonical_wav,
					status="missing",
					source_file="(none)",
					channels=0,
					sample_rate=0,
					bit_depth=0,
					duration_sec=0.0,
					size_kb=0.0,
					integrated_lufs=-70.0,
					peak_dbfs=-96.0,
					clipped_samples=0,
				)
			)

	# Clean up legacy ocean.wav duplicate if marine.wav is now present
	if os.path.isfile(target_marine) and os.path.isfile(legacy_ocean):
		try:
			os.remove(legacy_ocean)
		except OSError:
			pass

	if verbose:
		print_summary_report(results)
	return results


def print_summary_report(results: Sequence[ProcessedSoundInfo]) -> None:
	updated = [r for r in results if r.status == "updated"]
	preserved = [r for r in results if r.status == "preserved"]
	missing = [r for r in results if r.status == "missing"]

	print("=" * 108)
	print("Global Weather Models - Real Atmospheric Audio Mastering Report")
	print("=" * 108)
	print(
		f"{'Sound File':18s} | {'Status':9s} | {'Ch':6s} | {'Rate':8s} | {'Dur':6s} | "
		f"{'Size':9s} | {'Loudness':10s} | {'Peak':8s} | Source"
	)
	print("-" * 108)
	for r in results:
		ch_lbl = "Stereo" if r.channels == 2 else ("Mono" if r.channels == 1 else "-")
		print(
			f"{r.canonical_name:18s} | {r.status.upper():9s} | {ch_lbl:6s} | "
			f"{r.sample_rate:5d} Hz | {r.duration_sec:5.2f}s | {r.size_kb:6.1f} KB | "
			f"{r.integrated_lufs:6.1f} LUFS | {r.peak_dbfs:5.1f} dB | {r.source_file}"
		)
	print("-" * 108)
	print(
		f"Updated from raw_sounds/: {len(updated)} file(s) -> "
		+ (", ".join(r.canonical_name for r in updated) or "none")
	)
	print(
		f"Preserved existing files: {len(preserved)} file(s) -> "
		+ (", ".join(r.canonical_name for r in preserved) or "none")
	)
	if missing:
		print("Missing files: " + ", ".join(r.canonical_name for r in missing))
	total_kb = sum(r.size_kb for r in results)
	print(f"Total uncompressed 16-bit PCM sound bank size: {total_kb / 1024.0:.2f} MB ({total_kb:.1f} KB)")
	print("=" * 108)


if __name__ == "__main__":
	try:
		prepare_all_real_sounds()
	except Exception as exc:
		print(f"AUDIO PREPARATION FAILED: {exc}", file=sys.stderr)
		sys.exit(1)
