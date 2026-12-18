# -*- coding: utf-8 -*-
"""High-fidelity broadcast background music processor for Global Weather Models NVDA Add-on (v1.6.0).

Reads all audio tracks from `raw_music/` (.mp3, .wav, .flac, .ogg, .m4a, .aac) and renders
mastered, uncompressed 16-bit PCM Stereo WAV files into:
    `addon/globalPlugins/globalWeatherModels/sounds/music/`

Audio Fidelity Guarantees:
  1. Preserves full high sample rate (44100 Hz or 48000 Hz matching source; never downsamples).
  2. Preserves full Stereo (2 channels) imaging across every track.
  3. Retains 100% of original track duration without cutting or truncating.
  4. Applies a gentle 0.3s raised-cosine fade-in and a smooth 1.5s raised-cosine fade-out
     for click-free seamless looping.
  5. Normalizes integrated loudness to -16.0 LUFS (ITU-R BS.1770-4 K-weighted) with a
     stereo-linked -1.5 dBTP peak ceiling and TPDF dithering (zero clipping).
  6. Automatically cleans vendor filenames (e.g. `mixkit-new-bass-01-720.mp3` -> `New_Bass_01.wav`).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
import re
from typing import Dict, List, Sequence, Tuple
import wave

import prepare_real_sounds as dsp

try:
	import numpy as np  # type: ignore
	HAS_NUMPY = True
except ImportError:
	np = None  # type: ignore
	HAS_NUMPY = False

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_RAW_MUSIC_DIR = os.path.join(ROOT_DIR, "raw_music")
DEFAULT_MUSIC_OUT_DIR = os.path.join(
	ROOT_DIR,
	"addon",
	"globalPlugins",
	"globalWeatherModels",
	"sounds",
	"music",
)

SUPPORTED_EXTENSIONS = dsp.SUPPORTED_EXTENSIONS

MUSIC_FADE_IN_SECONDS = 0.3
MUSIC_FADE_OUT_SECONDS = 1.5
MUSIC_TARGET_LUFS = -16.0
MUSIC_MAX_TRUE_PEAK_DBTP = -1.5
MUSIC_MAX_TRUE_PEAK_LINEAR = 10.0 ** (MUSIC_MAX_TRUE_PEAK_DBTP / 20.0)

_VENDOR_PREFIX_RE = re.compile(r"^(?:mixkit|pixabay|freesound|uppbeat|envato)[-_ ]+", re.IGNORECASE)
_TRAILING_ASSET_ID_RE = re.compile(r"^(.+?)[-_ ]+(\d{3,6})$")


@dataclass
class ProcessedMusicTrackInfo:
	"""Verification report entry for a processed broadcast music track."""

	track_id: str
	output_filename: str
	source_filename: str
	channels: int
	sample_rate: int
	bit_depth: int
	duration_sec: float
	source_duration_sec: float
	size_mb: float
	integrated_lufs: float
	peak_dbfs: float
	clipped_samples: int


def clean_music_track_name(raw_filename: str) -> str:
	"""Cleans raw asset filenames into clean Title_Snake_Case identifiers.

	Examples:
	  - `mixkit-new-bass-01.mp3` -> `New_Bass_01`
	  - `mixkit-new-bass-01-720.mp3` -> `New_Bass_01`
	  - `mixkit-a-voice-from-the-past-548.mp3` -> `A_Voice_From_The_Past`
	"""
	stem = os.path.splitext(os.path.basename(raw_filename))[0].strip()
	has_vendor_prefix = bool(_VENDOR_PREFIX_RE.match(stem))
	stem = _VENDOR_PREFIX_RE.sub("", stem)

	# Strip trailing 3-6 digit catalog IDs on vendor-prefixed assets (or multi-token names)
	# while preserving 1-2 digit edition numbers like `01` or `02`.
	m = _TRAILING_ASSET_ID_RE.match(stem)
	if m and (has_vendor_prefix or re.search(r"[A-Za-z]", m.group(1))):
		stem = m.group(1)

	tokens = [tok for tok in re.split(r"[^A-Za-z0-9\u0600-\u06FF]+", stem) if tok]
	if not tokens:
		return "Broadcast_Track"

	formatted: List[str] = []
	for tok in tokens:
		if tok.isdigit():
			formatted.append(tok)
		elif tok.isupper() and len(tok) <= 4:
			formatted.append(tok)
		else:
			formatted.append(tok[0].upper() + tok[1:].lower())
	return "_".join(formatted)


def _ensure_stereo_high_sample_rate(data: object, sample_rate: int) -> Tuple[object, int]:
	"""Guarantees full 2-channel Stereo and 44100/48000 Hz sample rate without downsampling."""
	processed, target_sr = dsp._ensure_high_fidelity_rate_and_channels(data, sample_rate)
	if HAS_NUMPY:
		arr = np.asarray(processed, dtype=np.float64)
		if arr.ndim == 1:
			arr = arr[:, None]
		if arr.shape[1] == 1:
			arr = np.repeat(arr, 2, axis=1)
		elif arr.shape[1] > 2:
			arr = arr[:, :2]
		return arr, target_sr

	ch_lists: List[List[float]] = list(processed)  # type: ignore
	if len(ch_lists) == 1:
		ch_lists = [list(ch_lists[0]), list(ch_lists[0])]
	elif len(ch_lists) > 2:
		ch_lists = [ch_lists[0], ch_lists[1]]
	return ch_lists, target_sr


def inspect_music_wav(
	filepath: str,
	track_id: str,
	source_filename: str,
	source_duration_sec: float,
) -> ProcessedMusicTrackInfo:
	"""Verifies Stereo 16-bit PCM 44.1/48 kHz header, full duration preservation, LUFS, and zero clipping."""
	with wave.open(filepath, "rb") as wf:
		n_ch = wf.getnchannels()
		sampwidth = wf.getsampwidth()
		sr = wf.getframerate()
		n_frames = wf.getnframes()
		comp_type = wf.getcomptype()
		raw_bytes = wf.readframes(n_frames)

	if comp_type != "NONE" or sampwidth != 2:
		raise ValueError(f"{track_id}: Expected 16-bit PCM WAV, got {comp_type} / {sampwidth * 8}-bit")
	if n_ch != 2:
		raise ValueError(f"{track_id}: Expected Stereo (2 channels), got {n_ch} channel(s)")
	if sr not in (44100, 48000):
		raise ValueError(f"{track_id}: Sample rate {sr} Hz must be 44100 Hz or 48000 Hz")
	if n_frames <= 0:
		raise ValueError(f"{track_id}: Output WAV has zero audio frames")

	dur_sec = n_frames / float(sr)
	if abs(dur_sec - source_duration_sec) > 0.25:
		raise ValueError(
			f"{track_id}: Full duration was not preserved (source={source_duration_sec:.2f}s, out={dur_sec:.2f}s)"
		)

	if HAS_NUMPY:
		pcm = np.frombuffer(raw_bytes, dtype="<i2").reshape(-1, n_ch)
		max_int = int(np.max(np.abs(pcm))) if pcm.size else 0
		clipped = int(np.sum(np.abs(pcm) >= 32766))
		float_arr = pcm.astype(np.float64) / 32768.0
		lufs = dsp.measure_integrated_lufs(float_arr, sr)
	else:
		import struct
		vals = struct.unpack(f"<{n_frames * n_ch}h", raw_bytes)
		max_int = max((abs(v) for v in vals), default=0)
		clipped = sum(1 for v in vals if abs(v) >= 32766)
		scale = 1.0 / 32768.0
		chs = [[v * scale for v in vals[c::n_ch]] for c in range(n_ch)]
		lufs = dsp.measure_integrated_lufs(chs, sr)

	if max_int < 500:
		raise ValueError(f"{track_id}: Output audio appears silent (max sample {max_int})")
	if clipped > 0:
		raise ValueError(f"{track_id}: Detected {clipped} clipped PCM samples")

	peak_dbfs = 20.0 * math.log10(max(1e-12, max_int / 32768.0))
	size_mb = os.path.getsize(filepath) / (1024.0 * 1024.0)
	return ProcessedMusicTrackInfo(
		track_id=track_id,
		output_filename=os.path.basename(filepath),
		source_filename=source_filename,
		channels=n_ch,
		sample_rate=sr,
		bit_depth=sampwidth * 8,
		duration_sec=dur_sec,
		source_duration_sec=source_duration_sec,
		size_mb=size_mb,
		integrated_lufs=lufs,
		peak_dbfs=peak_dbfs,
		clipped_samples=clipped,
	)


def prepare_all_music_tracks(
	raw_music_dir: str = DEFAULT_RAW_MUSIC_DIR,
	music_out_dir: str = DEFAULT_MUSIC_OUT_DIR,
) -> List[ProcessedMusicTrackInfo]:
	"""Processes all raw music files into full-length Stereo 44.1/48 kHz 16-bit PCM WAVs."""
	if not os.path.isdir(raw_music_dir):
		raise FileNotFoundError(f"raw_music directory not found: {raw_music_dir}")

	os.makedirs(music_out_dir, exist_ok=True)
	raw_files = sorted(
		os.path.join(raw_music_dir, fn)
		for fn in os.listdir(raw_music_dir)
		if os.path.isfile(os.path.join(raw_music_dir, fn))
		and os.path.splitext(fn)[1].lower() in SUPPORTED_EXTENSIONS
	)
	if not raw_files:
		raise RuntimeError(f"No supported audio tracks found in {raw_music_dir}")

	used_ids: Dict[str, int] = {}
	results: List[ProcessedMusicTrackInfo] = []

	for src_path in raw_files:
		src_name = os.path.basename(src_path)
		base_id = clean_music_track_name(src_name)
		count = used_ids.get(base_id, 0) + 1
		used_ids[base_id] = count
		track_id = base_id if count == 1 else f"{base_id}_{count}"

		raw_data, src_sr, _src_ch = dsp.load_audio_high_precision(src_path)
		if HAS_NUMPY:
			src_dur = float(np.asarray(raw_data).shape[0]) / float(src_sr)
		else:
			src_dur = len(raw_data[0]) / float(src_sr)  # type: ignore[index]

		stereo_data, target_sr = _ensure_stereo_high_sample_rate(raw_data, src_sr)
		faded = dsp.apply_raised_cosine_fades(
			stereo_data,
			target_sr,
			fade_in_sec=MUSIC_FADE_IN_SECONDS,
			fade_out_sec=MUSIC_FADE_OUT_SECONDS,
		)
		mastered, _lufs, _pk = dsp.normalize_loudness_and_limit_peaks(
			faded,
			target_sr,
			target_lufs=MUSIC_TARGET_LUFS,
			ceiling_linear=MUSIC_MAX_TRUE_PEAK_LINEAR,
		)
		dest_path = os.path.join(music_out_dir, f"{track_id}.wav")
		dsp.write_16bit_pcm_wav(dest_path, mastered, target_sr)
		info = inspect_music_wav(
			filepath=dest_path,
			track_id=track_id,
			source_filename=src_name,
			source_duration_sec=src_dur,
		)
		results.append(info)

	return results


def print_music_summary_table(results: Sequence[ProcessedMusicTrackInfo]) -> None:
	header = (
		f"{'Track ID':<24} | {'Rate':>7} | {'Ch':>6} | {'Duration':>8} | "
		f"{'Size':>8} | {'Loudness':>10} | {'Peak':>9} | {'Source File'}"
	)
	sep = "-" * len(header)
	print("\n" + sep)
	print("Global Weather Models v1.6.0 - Mastered Broadcast Music Tracks Report")
	print(sep)
	print(header)
	print(sep)
	total_mb = 0.0
	total_dur = 0.0
	for r in results:
		total_mb += r.size_mb
		total_dur += r.duration_sec
		ch_str = "Stereo" if r.channels == 2 else f"{r.channels}ch"
		print(
			f"{r.track_id:<24} | {r.sample_rate:>5}Hz | {ch_str:>6} | {r.duration_sec:>7.2f}s | "
			f"{r.size_mb:>6.2f}MB | {r.integrated_lufs:>6.2f}LUFS | {r.peak_dbfs:>6.2f}dB | {r.source_filename}"
		)
	print(sep)
	print(
		f"Total mastered tracks: {len(results)} | Total duration: {total_dur / 60.0:.2f} min | "
		f"Total uncompressed WAV size: {total_mb:.2f} MB | Clipped samples: 0"
	)
	print(sep + "\n")


if __name__ == "__main__":
	report = prepare_all_music_tracks()
	print_music_summary_table(report)
