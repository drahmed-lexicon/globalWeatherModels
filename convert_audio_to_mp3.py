# -*- coding: utf-8 -*-
"""Build-time audio converter: converts mastered `.wav` SFX & music tracks to high-fidelity CBR MP3.

Preserves:
  - Full sample rate (44100 Hz / 48000 Hz)
  - Full channel layout (Stereo stays Stereo; Mono stays Mono)
  - ~256 kbps CBR MPEG Layer-III encoding via `.venv` `soundfile` (`libsndfile 1.2+`)
  - Runtime Windows ACM (`msacm32.dll`) decodability verification before removing each `.wav`

Source folders `raw_sounds/` and `raw_music/` in repo root are never modified.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
import sys
from typing import List, Tuple
import wave

import soundfile as sf  # type: ignore

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
ADDON_PKG_DIR = os.path.join(ROOT_DIR, "addon", "globalPlugins", "globalWeatherModels")
SOUNDS_DIR = os.path.join(ADDON_PKG_DIR, "sounds")
MUSIC_DIR = os.path.join(SOUNDS_DIR, "music")

if ADDON_PKG_DIR not in sys.path:
	sys.path.insert(0, ADDON_PKG_DIR)

from music_bed_manager import _decode_mp3_via_windows_acm  # noqa: E402


@dataclass
class ConversionResult:
	group: str
	filename: str
	channels: int
	sample_rate: int
	duration_sec: float
	wav_bytes: int
	mp3_bytes: int
	bitrate_kbps: float


def _convert_wav_file(wav_path: str, group: str, compression_level: float = 0.2) -> ConversionResult:
	if not os.path.isfile(wav_path):
		raise FileNotFoundError(wav_path)

	with wave.open(wav_path, "rb") as wf:
		src_ch = wf.getnchannels()
		src_sr = wf.getframerate()
		src_frames = wf.getnframes()
		src_dur = src_frames / float(max(1, src_sr))

	wav_size = os.path.getsize(wav_path)
	stem = os.path.splitext(wav_path)[0]
	mp3_path = f"{stem}.mp3"
	tmp_mp3 = f"{stem}.converting.mp3"

	data, sr = sf.read(wav_path, dtype="float32", always_2d=False)
	if sr != src_sr:
		raise RuntimeError(f"Sample rate mismatch reading {wav_path}: {sr} != {src_sr}")

	try:
		sf.write(
			tmp_mp3,
			data,
			sr,
			format="MP3",
			subtype="MPEG_LAYER_III",
			bitrate_mode="CONSTANT",
			compression_level=compression_level,
		)

		pcm, dec_sr, dec_ch = _decode_mp3_via_windows_acm(tmp_mp3)
		if len(pcm) == 0:
			raise RuntimeError(f"Windows ACM decoded 0 PCM samples for {mp3_path}")
		if dec_sr != src_sr:
			raise RuntimeError(f"Sample rate changed after MP3 decode for {mp3_path}: {dec_sr} != {src_sr}")
		if dec_ch != src_ch:
			raise RuntimeError(f"Channel count changed after MP3 decode for {mp3_path}: {dec_ch} != {src_ch}")
		dec_dur = (len(pcm) // max(1, dec_ch)) / float(max(1, dec_sr))
		if abs(dec_dur - src_dur) > 0.35:
			raise RuntimeError(f"Duration drift for {mp3_path}: src={src_dur:.2f}s dec={dec_dur:.2f}s")

		os.replace(tmp_mp3, mp3_path)
	except Exception:
		if os.path.exists(tmp_mp3):
			try:
				os.remove(tmp_mp3)
			except OSError:
				pass
		raise

	mp3_size = os.path.getsize(mp3_path)
	bitrate_kbps = (mp3_size * 8.0) / max(0.01, src_dur) / 1000.0
	os.remove(wav_path)

	return ConversionResult(
		group=group,
		filename=os.path.basename(mp3_path),
		channels=dec_ch,
		sample_rate=dec_sr,
		duration_sec=src_dur,
		wav_bytes=wav_size,
		mp3_bytes=mp3_size,
		bitrate_kbps=bitrate_kbps,
	)


def convert_directory(directory: str, group: str, compression_level: float = 0.2) -> List[ConversionResult]:
	if not os.path.isdir(directory):
		return []
	results: List[ConversionResult] = []
	for fname in sorted(os.listdir(directory)):
		if not fname.lower().endswith(".wav"):
			continue
		if fname.lower() == "silence.wav":
			continue
		full_path = os.path.join(directory, fname)
		if os.path.isfile(full_path):
			results.append(_convert_wav_file(full_path, group=group, compression_level=compression_level))
	return results


def convert_all_audio(compression_level: float = 0.2) -> Tuple[List[ConversionResult], List[ConversionResult]]:
	sfx_results = convert_directory(SOUNDS_DIR, group="SFX", compression_level=compression_level)
	music_results = convert_directory(MUSIC_DIR, group="MUSIC", compression_level=compression_level)
	return sfx_results, music_results


if __name__ == "__main__":
	sfx_res, music_res = convert_all_audio(compression_level=0.2)
	all_res = [*sfx_res, *music_res]
	if not all_res:
		print("No .wav files found to convert in sounds/ or sounds/music/.")
		sys.exit(0)

	print(f"Converted {len(all_res)} audio file(s) to high-fidelity CBR MP3:")
	for r in all_res:
		ch_lbl = "Stereo" if r.channels == 2 else "Mono"
		wav_mb = r.wav_bytes / (1024.0 * 1024.0)
		mp3_mb = r.mp3_bytes / (1024.0 * 1024.0)
		print(
			f"  [{r.group:5s}] {r.filename:36s} | {r.sample_rate}Hz {ch_lbl:6s} | "
			f"{r.duration_sec:6.2f}s | {r.bitrate_kbps:5.1f} kbps | "
			f"{wav_mb:6.2f} MB -> {mp3_mb:5.2f} MB"
		)

	sfx_wav = sum(r.wav_bytes for r in sfx_res) / (1024.0 * 1024.0)
	sfx_mp3 = sum(r.mp3_bytes for r in sfx_res) / (1024.0 * 1024.0)
	mus_wav = sum(r.wav_bytes for r in music_res) / (1024.0 * 1024.0)
	mus_mp3 = sum(r.mp3_bytes for r in music_res) / (1024.0 * 1024.0)
	tot_wav = sfx_wav + mus_wav
	tot_mp3 = sfx_mp3 + mus_mp3
	print(f"SFX total:   {sfx_wav:6.2f} MB -> {sfx_mp3:5.2f} MB ({len(sfx_res)} files)")
	print(f"Music total: {mus_wav:6.2f} MB -> {mus_mp3:5.2f} MB ({len(music_res)} files)")
	print(f"Combined:    {tot_wav:6.2f} MB -> {tot_mp3:5.2f} MB (saved {tot_wav - tot_mp3:.2f} MB)")
