# -*- coding: utf-8 -*-
"""Studio-grade zero-dependency DSP audio synthesizer for Global Weather Models v1.2.0.

Generates 9 realistic, ear-friendly 44100 Hz / 16-bit PCM mono WAV files (6.8s - 7.8s each)
with smooth raised-cosine fade-in (0.6s) and fade-out (1.2s) envelopes, normalized around
-14 dBFS RMS (with soft-limited peaks <= -6 dBFS) so NVDA speech remains crystal-clear:
  - sunny.wav         : Warm daytime air + gentle acoustic harmonics + natural distant bird chirps
  - clear_night.wav   : Calm nocturnal breeze + soft natural night crickets
  - cloudy.wav        : Open-sky gentle filtered pink-noise airflow
  - fog.wav           : Deep hushed mist layer with warm low-frequency atmospheric breath
  - rain.wav          : Multi-band biquad-filtered pink/brown rainfall + multi-depth droplets
  - heavy_rain.wav    : Richer multi-band downpour texture with dense droplet transients
  - thunderstorm.wav  : Natural rain bed + rolling 40-140 Hz thunder rumble with realistic decay
  - snow.wav          : Hushed winter air + soft crystalline acoustic shimmer
  - windy.wav         : Slowly modulated resonant bandpass wind gusts
"""

from __future__ import annotations

from array import array
import math
import os
import random
from typing import Callable, Dict, List, Tuple
import wave

SAMPLE_RATE = 44100
TWO_PI = 2.0 * math.pi
FADE_IN_SECONDS = 0.6
FADE_OUT_SECONDS = 1.2
TARGET_RMS_DBFS = -14.5  # Calibrated around -14 dBFS true RMS with peaks safely below -5.5 dBFS
MAX_PEAK_LINEAR = 0.52   # ~ -5.7 dBFS soft-limiter ceiling so transients never clip or mask NVDA speech

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SOUNDS_DIR = os.path.join(
	ROOT_DIR,
	"addon",
	"globalPlugins",
	"globalWeatherModels",
	"sounds",
)

SOUND_FILENAMES = (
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
)


class BiquadFilter:
	"""RBJ Audio EQ Cookbook second-order IIR biquad filter (Direct Form II Transposed)."""

	def __init__(self, b0: float, b1: float, b2: float, a1: float, a2: float) -> None:
		self.b0 = b0
		self.b1 = b1
		self.b2 = b2
		self.a1 = a1
		self.a2 = a2
		self.z1 = 0.0
		self.z2 = 0.0

	@classmethod
	def lowpass(cls, cutoff_hz: float, q: float = 0.7071, fs: int = SAMPLE_RATE) -> "BiquadFilter":
		w0 = TWO_PI * max(10.0, min(cutoff_hz, fs * 0.48)) / fs
		cos_w0 = math.cos(w0)
		alpha = math.sin(w0) / (2.0 * max(0.1, q))
		b0 = (1.0 - cos_w0) * 0.5
		b1 = 1.0 - cos_w0
		b2 = (1.0 - cos_w0) * 0.5
		a0 = 1.0 + alpha
		return cls(b0 / a0, b1 / a0, b2 / a0, (-2.0 * cos_w0) / a0, (1.0 - alpha) / a0)

	@classmethod
	def highpass(cls, cutoff_hz: float, q: float = 0.7071, fs: int = SAMPLE_RATE) -> "BiquadFilter":
		w0 = TWO_PI * max(10.0, min(cutoff_hz, fs * 0.48)) / fs
		cos_w0 = math.cos(w0)
		alpha = math.sin(w0) / (2.0 * max(0.1, q))
		b0 = (1.0 + cos_w0) * 0.5
		b1 = -(1.0 + cos_w0)
		b2 = (1.0 + cos_w0) * 0.5
		a0 = 1.0 + alpha
		return cls(b0 / a0, b1 / a0, b2 / a0, (-2.0 * cos_w0) / a0, (1.0 - alpha) / a0)

	@classmethod
	def bandpass(cls, center_hz: float, q: float = 1.2, fs: int = SAMPLE_RATE) -> "BiquadFilter":
		w0 = TWO_PI * max(15.0, min(center_hz, fs * 0.48)) / fs
		cos_w0 = math.cos(w0)
		alpha = math.sin(w0) / (2.0 * max(0.1, q))
		b0 = alpha
		b1 = 0.0
		b2 = -alpha
		a0 = 1.0 + alpha
		return cls(b0 / a0, b1 / a0, b2 / a0, (-2.0 * cos_w0) / a0, (1.0 - alpha) / a0)

	@classmethod
	def notch(cls, center_hz: float, q: float = 1.4, fs: int = SAMPLE_RATE) -> "BiquadFilter":
		w0 = TWO_PI * max(20.0, min(center_hz, fs * 0.48)) / fs
		cos_w0 = math.cos(w0)
		alpha = math.sin(w0) / (2.0 * max(0.1, q))
		b0 = 1.0
		b1 = -2.0 * cos_w0
		b2 = 1.0
		a0 = 1.0 + alpha
		return cls(b0 / a0, b1 / a0, b2 / a0, (-2.0 * cos_w0) / a0, (1.0 - alpha) / a0)

	def process_buffer(self, buf: array) -> None:
		b0, b1, b2, a1, a2 = self.b0, self.b1, self.b2, self.a1, self.a2
		z1, z2 = self.z1, self.z2
		for i in range(len(buf)):
			x = buf[i]
			y = b0 * x + z1
			z1 = b1 * x - a1 * y + z2
			z2 = b2 * x - a2 * y
			buf[i] = y
		self.z1, self.z2 = z1, z2


def _generate_pink_noise(num_samples: int, seed: int) -> array:
	"""Paul Kellet's refined 7-state pink noise generator (-3 dB/octave natural spectrum)."""
	rng = random.Random(seed)
	uniform = rng.uniform
	out = array("d", [0.0]) * num_samples
	b0 = b1 = b2 = b3 = b4 = b5 = b6 = 0.0
	for i in range(num_samples):
		white = uniform(-1.0, 1.0)
		b0 = 0.99886 * b0 + white * 0.0555179
		b1 = 0.99332 * b1 + white * 0.0750759
		b2 = 0.96900 * b2 + white * 0.1538520
		b3 = 0.86650 * b3 + white * 0.3104856
		b4 = 0.55000 * b4 + white * 0.5329522
		b5 = -0.7616 * b5 - white * 0.0168980
		pink = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + white * 0.5362) * 0.11
		b6 = white * 0.115926
		out[i] = pink
	return out


def _generate_brown_noise(num_samples: int, seed: int) -> array:
	"""Leaky-integrator Brownian noise (-6 dB/octave deep natural rumble spectrum)."""
	rng = random.Random(seed)
	uniform = rng.uniform
	out = array("d", [0.0]) * num_samples
	acc = 0.0
	for i in range(num_samples):
		acc = 0.996 * acc + uniform(-1.0, 1.0) * 0.045
		out[i] = acc
	return out


def _apply_fade_envelope(
	buf: array,
	fade_in_sec: float = FADE_IN_SECONDS,
	fade_out_sec: float = FADE_OUT_SECONDS,
) -> None:
	"""Applies smooth raised-cosine fade-in (0.6s) and fade-out (1.2s) in-place."""
	n = len(buf)
	if n == 0:
		return
	fi_samples = min(n // 2, int(fade_in_sec * SAMPLE_RATE))
	fo_samples = min(n // 2, int(fade_out_sec * SAMPLE_RATE))
	pi = math.pi
	cos = math.cos
	for i in range(fi_samples):
		gain = 0.5 * (1.0 - cos(pi * (i / float(fi_samples))))
		buf[i] *= gain
	start_fo = n - fo_samples
	for j in range(fo_samples):
		rem = fo_samples - 1 - j
		gain = 0.5 * (1.0 - cos(pi * (rem / float(fo_samples))))
		buf[start_fo + j] *= gain
	buf[0] = 0.0
	buf[-1] = 0.0


def _write_normalized_wav(
	filepath: str,
	buf: array,
	target_rms_dbfs: float = TARGET_RMS_DBFS,
	max_peak: float = MAX_PEAK_LINEAR,
) -> None:
	"""Two-pass RMS + soft-knee peak normalizer around -14 dBFS with 0.6s/1.2s fades and 16-bit WAV output."""
	os.makedirs(os.path.dirname(filepath), exist_ok=True)
	_apply_fade_envelope(buf)

	n = len(buf)
	target_rms = 10.0 ** (target_rms_dbfs / 20.0)
	tanh = math.tanh
	inv_peak = 1.0 / max_peak

	# Two-pass soft-knee RMS calibration so high-crest sounds (birds/crickets/thunder) achieve true target RMS
	for _pass in range(2):
		sum_sq = 0.0
		for s in buf:
			sum_sq += s * s
		rms = math.sqrt(sum_sq / max(1, n))
		gain = (target_rms / rms) if rms > 1e-8 else 1.0
		for i in range(n):
			scaled = buf[i] * gain
			if abs(scaled) > max_peak * 0.70:
				scaled = max_peak * tanh(scaled * inv_peak)
			buf[i] = scaled

	_apply_fade_envelope(buf)
	pcm = array("h", [0]) * n
	for i in range(n):
		val = int(round(buf[i] * 32767.0))
		pcm[i] = -32767 if val < -32767 else (32767 if val > 32767 else val)

	pcm[0] = 0
	pcm[-1] = 0
	with wave.open(filepath, "wb") as wf:
		wf.setnchannels(1)
		wf.setsampwidth(2)
		wf.setframerate(SAMPLE_RATE)
		wf.writeframes(pcm.tobytes())


def _add_water_droplets(
	buf: array,
	rng: random.Random,
	count: int,
	freq_range: Tuple[float, float],
	amp_scale: float,
	duration_ms: float = 26.0,
) -> None:
	"""Adds realistic multi-depth water droplet bubble-resonance impacts into buf."""
	n = len(buf)
	drop_samples = int((duration_ms / 1000.0) * SAMPLE_RATE)
	margin = int(0.35 * SAMPLE_RATE)
	sin = math.sin
	exp = math.exp
	for _ in range(count):
		start = rng.randint(margin, max(margin + 1, n - margin - drop_samples))
		base_freq = rng.uniform(freq_range[0], freq_range[1])
		# Depth factor: distant droplets are quieter and lower-pitched
		depth = rng.uniform(0.2, 1.0) ** 1.4
		amp = amp_scale * depth
		decay_rate = rng.uniform(115.0, 185.0)
		phase = 0.0
		dt_step = 1.0 / SAMPLE_RATE
		for k in range(drop_samples):
			t = k * dt_step
			# Minnaert bubble upward pitch chirp characteristic of real raindrops on water/foliage
			inst_freq = base_freq * (1.0 + 3.6 * t)
			phase += TWO_PI * inst_freq * dt_step
			att = (t / 0.0025) if t < 0.0025 else 1.0
			env = att * exp(-decay_rate * t)
			buf[start + k] += amp * env * sin(phase)


def _gen_rain() -> Tuple[array, float]:
	"""7.4s natural gentle rain: multi-band biquad pink noise + speech-clarity notch + soft droplets."""
	duration = 7.4
	n = int(duration * SAMPLE_RATE)
	rng = random.Random(202601)

	bed = _generate_pink_noise(n, seed=1101)
	# Band-shape: remove sub-140Hz boom, soften >3.4kHz hiss, and carve subtle 2.2kHz speech clarity pocket
	BiquadFilter.highpass(145.0, q=0.7).process_buffer(bed)
	BiquadFilter.lowpass(3300.0, q=0.75).process_buffer(bed)
	BiquadFilter.notch(2200.0, q=1.2).process_buffer(bed)

	# Warm low-mid foliage/ground body layer
	body = _generate_pink_noise(n, seed=1102)
	BiquadFilter.bandpass(480.0, q=0.9).process_buffer(body)

	out = array("d", [0.0]) * n
	sin = math.sin
	for i in range(n):
		t = i / float(SAMPLE_RATE)
		# Subtle natural rainfall intensity undulation
		wave_mod = 0.88 + 0.12 * sin(TWO_PI * 0.14 * t) * sin(TWO_PI * 0.05 * t + 0.7)
		out[i] = wave_mod * (0.68 * bed[i] + 0.32 * body[i])

	# Distant soft droplets + closer delicate droplets
	_add_water_droplets(out, rng, count=145, freq_range=(680.0, 1450.0), amp_scale=0.11, duration_ms=30.0)
	_add_water_droplets(out, rng, count=75, freq_range=(1450.0, 2550.0), amp_scale=0.075, duration_ms=22.0)

	# Final gentle lowpass polish so droplets blend organically into rain bed
	BiquadFilter.lowpass(4200.0, q=0.707).process_buffer(out)
	return out, -15.5


def _gen_heavy_rain() -> Tuple[array, float]:
	"""7.6s rich steady downpour: brown+pink multi-band biquad rainfall + abundant droplet texture."""
	duration = 7.6
	n = int(duration * SAMPLE_RATE)
	rng = random.Random(202602)

	pink = _generate_pink_noise(n, seed=2201)
	BiquadFilter.highpass(110.0, q=0.7).process_buffer(pink)
	BiquadFilter.lowpass(4100.0, q=0.8).process_buffer(pink)
	BiquadFilter.notch(2300.0, q=1.1).process_buffer(pink)

	brown = _generate_brown_noise(n, seed=2202)
	BiquadFilter.bandpass(310.0, q=0.85).process_buffer(brown)

	out = array("d", [0.0]) * n
	sin = math.sin
	for i in range(n):
		t = i / float(SAMPLE_RATE)
		swell = 0.86 + 0.14 * sin(TWO_PI * 0.19 * t + 0.3)
		out[i] = swell * (0.65 * pink[i] + 0.42 * brown[i])

	_add_water_droplets(out, rng, count=280, freq_range=(600.0, 1600.0), amp_scale=0.14, duration_ms=28.0)
	_add_water_droplets(out, rng, count=140, freq_range=(1600.0, 2900.0), amp_scale=0.09, duration_ms=20.0)
	BiquadFilter.lowpass(4600.0, q=0.707).process_buffer(out)
	return out, -14.5


def _gen_thunderstorm() -> Tuple[array, float]:
	"""7.8s atmospheric thunderstorm: soft rain bed + rolling 40-140 Hz distant thunder echoes."""
	duration = 7.8
	n = int(duration * SAMPLE_RATE)
	rng = random.Random(202603)

	# Soft steady rain base
	rain = _generate_pink_noise(n, seed=3301)
	BiquadFilter.highpass(140.0, q=0.7).process_buffer(rain)
	BiquadFilter.lowpass(3200.0, q=0.75).process_buffer(rain)
	BiquadFilter.notch(2200.0, q=1.3).process_buffer(rain)

	# Deep Brownian + low-passed pink thunder source (40 Hz - 140 Hz)
	thunder_raw = _generate_brown_noise(n, seed=3302)
	thunder_tex = _generate_pink_noise(n, seed=3303)
	for i in range(n):
		thunder_raw[i] = 0.70 * thunder_raw[i] + 0.30 * thunder_tex[i]
	BiquadFilter.highpass(38.0, q=0.75).process_buffer(thunder_raw)
	BiquadFilter.lowpass(138.0, q=0.95).process_buffer(thunder_raw)
	BiquadFilter.lowpass(155.0, q=0.707).process_buffer(thunder_raw)

	# Multi-crest rolling acoustic thunder envelope (main roll at 1.4s + reflections at 2.35s, 3.6s, 5.0s)
	crests = (
		(1.35, 0.22, 1.15, 1.00),
		(2.30, 0.35, 1.30, 0.72),
		(3.55, 0.45, 1.50, 0.48),
		(4.95, 0.55, 1.65, 0.28),
	)
	out = array("d", [0.0]) * n
	exp = math.exp
	sin = math.sin
	for i in range(n):
		t = i / float(SAMPLE_RATE)
		th_env = 0.0
		for t0, rise, decay_tau, weight in crests:
			dt = t - (t0 - rise)
			if dt > 0.0:
				att = (dt / rise) ** 1.6 if dt < rise else 1.0
				dec = exp(-max(0.0, t - t0) / decay_tau)
				th_env += weight * att * dec
		# Subtle acoustic crackle tremor during thunder roll
		trem = 0.85 + 0.15 * sin(TWO_PI * 6.5 * t)
		out[i] = 0.38 * rain[i] + 2.35 * thunder_raw[i] * th_env * trem

	_add_water_droplets(out, rng, count=120, freq_range=(750.0, 1900.0), amp_scale=0.075, duration_ms=25.0)
	return out, -14.2


def _gen_windy() -> Tuple[array, float]:
	"""7.4s natural wind gusts: slowly modulated dual resonant bandpass filters over soft airflow."""
	duration = 7.4
	n = int(duration * SAMPLE_RATE)
	src1 = _generate_pink_noise(n, seed=4401)
	src2 = _generate_pink_noise(n, seed=4402)
	air = _generate_brown_noise(n, seed=4403)
	BiquadFilter.bandpass(180.0, q=0.7).process_buffer(air)

	out = array("d", [0.0]) * n
	# Two time-varying Chamberlin state-variable bandpass resonators for organic wind whistling
	low1 = band1 = 0.0
	low2 = band2 = 0.0
	q_damp1 = 0.14
	q_damp2 = 0.19
	sin = math.sin
	pi = math.pi
	for i in range(n):
		t = i / float(SAMPLE_RATE)
		# Smooth multi-sine gust curve (two natural gusts across 7.4s)
		gust = (
			0.50
			+ 0.32 * sin(TWO_PI * 0.17 * t - 0.8)
			+ 0.18 * sin(TWO_PI * 0.31 * t + 0.4)
		)
		gust = max(0.12, min(1.0, gust))

		fc1 = 270.0 + 290.0 * gust + 18.0 * sin(TWO_PI * 0.85 * t)
		f1 = 2.0 * sin(pi * fc1 / SAMPLE_RATE)
		low1 += f1 * band1
		high1 = src1[i] - low1 - q_damp1 * band1
		band1 += f1 * high1

		fc2 = 460.0 + 380.0 * (gust ** 1.2) - 22.0 * sin(TWO_PI * 0.62 * t)
		f2 = 2.0 * sin(pi * fc2 / SAMPLE_RATE)
		low2 += f2 * band2
		high2 = src2[i] - low2 - q_damp2 * band2
		band2 += f2 * high2

		amp_env = 0.45 + 0.55 * gust
		out[i] = amp_env * (0.52 * band1 + 0.30 * band2 + 0.35 * air[i])

	BiquadFilter.lowpass(2400.0, q=0.707).process_buffer(out)
	return out, -15.0


def _add_bird_chirp_phrase(
	buf: array,
	start_sec: float,
	syllables: Sequence[Tuple[float, float, float, float]],
	amp: float,
) -> None:
	"""Synthesizes a soft, realistic distant songbird syrinx phrase (smooth frequency-swept pure tones)."""
	n = len(buf)
	cursor_t = start_sec
	sin = math.sin
	cos = math.cos
	pi = math.pi
	for f_start, f_end, syl_dur, gap_dur in syllables:
		s_idx = int(cursor_t * SAMPLE_RATE)
		syl_len = int(syl_dur * SAMPLE_RATE)
		e_idx = min(n, s_idx + syl_len)
		phase = 0.0
		for idx in range(s_idx, e_idx):
			u = (idx - s_idx) / float(max(1, syl_len))
			# Smooth curved syrinx pitch glide + subtle vibrato
			freq = f_start + (f_end - f_start) * (u ** 0.75) + 28.0 * sin(TWO_PI * 24.0 * u * syl_dur)
			phase += TWO_PI * freq / SAMPLE_RATE
			env = sin(pi * u) ** 1.5
			buf[idx] += amp * env * (0.88 * sin(phase) + 0.12 * cos(2.0 * phase))
		cursor_t += syl_dur + gap_dur


from typing import Sequence  # noqa: E402


def _gen_sunny() -> Tuple[array, float]:
	"""7.2s warm daytime ambience: soft warm major-9th air pad + gentle, well-spaced natural bird chirps."""
	duration = 7.2
	n = int(duration * SAMPLE_RATE)

	# Ultra-gentle warm outdoor air
	breeze = _generate_pink_noise(n, seed=5501)
	BiquadFilter.bandpass(360.0, q=0.8).process_buffer(breeze)

	out = array("d", [0.0]) * n
	sin = math.sin
	exp = math.exp
	# Soft warm harmonic chord bed (C4, G4, D5, E5 at very gentle level)
	chord_freqs = ((261.63, 0.24), (392.00, 0.18), (587.33, 0.11), (659.25, 0.10))
	for i in range(n):
		t = i / float(SAMPLE_RATE)
		breath = 0.75 + 0.25 * sin(TWO_PI * 0.13 * t)
		harm = 0.0
		for freq, weight in chord_freqs:
			harm += weight * sin(TWO_PI * freq * t) * exp(-0.18 * t)
		out[i] = 0.22 * breeze[i] * breath + 0.26 * harm * breath

	# Three distant, gentle, natural bird phrases spaced comfortably apart
	_add_bird_chirp_phrase(
		out,
		start_sec=1.15,
		syllables=((2450.0, 2950.0, 0.085, 0.045), (2850.0, 2350.0, 0.105, 0.04), (2500.0, 3050.0, 0.09, 0.0)),
		amp=0.11,
	)
	_add_bird_chirp_phrase(
		out,
		start_sec=3.35,
		syllables=((2200.0, 2680.0, 0.095, 0.055), (2620.0, 2980.0, 0.08, 0.045), (2900.0, 2400.0, 0.115, 0.0)),
		amp=0.095,
	)
	_add_bird_chirp_phrase(
		out,
		start_sec=5.25,
		syllables=((2600.0, 3120.0, 0.08, 0.05), (2750.0, 2320.0, 0.11, 0.0)),
		amp=0.085,
	)

	BiquadFilter.lowpass(4400.0, q=0.707).process_buffer(out)
	return out, -16.5


def _gen_clear_night() -> Tuple[array, float]:
	"""7.4s serene clear night: ultra-quiet nocturnal breeze + soft distant night crickets."""
	duration = 7.4
	n = int(duration * SAMPLE_RATE)

	night_air = _generate_pink_noise(n, seed=6601)
	BiquadFilter.bandpass(250.0, q=0.85).process_buffer(night_air)

	out = array("d", [0.0]) * n
	sin = math.sin
	pi = math.pi
	for i in range(n):
		t = i / float(SAMPLE_RATE)
		# Very soft warm nocturnal fifth (A3 + E4)
		pad = 0.16 * sin(TWO_PI * 220.0 * t) + 0.09 * sin(TWO_PI * 329.63 * t)
		swell = 0.72 + 0.28 * sin(TWO_PI * 0.11 * t)
		out[i] = (0.24 * night_air[i] + pad) * swell

	# Soft, natural distant crickets (4 pulses per chirp at ~3.85 kHz, spaced every ~1.35s)
	chirp_times = (0.95, 2.30, 3.75, 5.10, 6.20)
	for idx_c, c_start in enumerate(chirp_times):
		carrier_hz = 3820.0 + (idx_c % 2) * 95.0
		amp = 0.060 if idx_c % 2 == 0 else 0.045
		for pulse in range(4):
			p_start = c_start + pulse * 0.044
			p_dur = 0.028
			s_idx = int(p_start * SAMPLE_RATE)
			p_len = int(p_dur * SAMPLE_RATE)
			e_idx = min(n, s_idx + p_len)
			for idx in range(s_idx, e_idx):
				u = (idx - s_idx) / float(max(1, p_len))
				env = sin(pi * u) ** 1.6
				t = idx / float(SAMPLE_RATE)
				out[idx] += amp * env * sin(TWO_PI * carrier_hz * t)

	BiquadFilter.lowpass(4600.0, q=0.707).process_buffer(out)
	return out, -17.0


def _gen_cloudy() -> Tuple[array, float]:
	"""7.0s calm overcast/cloudy sky: smooth dual-band gentle open-air breeze."""
	duration = 7.0
	n = int(duration * SAMPLE_RATE)
	low_air = _generate_pink_noise(n, seed=7701)
	BiquadFilter.bandpass(230.0, q=0.75).process_buffer(low_air)

	mid_air = _generate_pink_noise(n, seed=7702)
	BiquadFilter.bandpass(520.0, q=0.9).process_buffer(mid_air)

	out = array("d", [0.0]) * n
	sin = math.sin
	for i in range(n):
		t = i / float(SAMPLE_RATE)
		w1 = 0.65 + 0.35 * sin(TWO_PI * 0.14 * t)
		w2 = 0.55 + 0.45 * sin(TWO_PI * 0.19 * t + 1.2)
		out[i] = 0.65 * low_air[i] * w1 + 0.35 * mid_air[i] * w2
	return out, -16.5


def _gen_fog() -> Tuple[array, float]:
	"""7.4s hushed atmospheric fog: deep low-passed mist layer + subtle warm low drone."""
	duration = 7.4
	n = int(duration * SAMPLE_RATE)
	mist = _generate_brown_noise(n, seed=8801)
	BiquadFilter.highpass(45.0, q=0.7).process_buffer(mist)
	BiquadFilter.lowpass(240.0, q=0.85).process_buffer(mist)

	soft_air = _generate_pink_noise(n, seed=8802)
	BiquadFilter.bandpass(190.0, q=1.1).process_buffer(soft_air)

	out = array("d", [0.0]) * n
	sin = math.sin
	for i in range(n):
		t = i / float(SAMPLE_RATE)
		breath = 0.70 + 0.30 * sin(TWO_PI * 0.10 * t)
		drone = 0.18 * sin(TWO_PI * 110.0 * t) + 0.11 * sin(TWO_PI * 164.81 * t + 0.5)
		out[i] = breath * (0.55 * mist[i] + 0.25 * soft_air[i] + drone)
	return out, -16.5


def _gen_snow() -> Tuple[array, float]:
	"""7.2s quiet winter snowfall: soft cold airy breeze + delicate crystalline harmonic shimmer."""
	duration = 7.2
	n = int(duration * SAMPLE_RATE)
	winter_air = _generate_pink_noise(n, seed=9901)
	BiquadFilter.bandpass(410.0, q=0.8).process_buffer(winter_air)

	frost_sheen = _generate_pink_noise(n, seed=9902)
	BiquadFilter.bandpass(1850.0, q=1.5).process_buffer(frost_sheen)

	out = array("d", [0.0]) * n
	chimes = (
		(0.85, 1046.50, 0.12),   # C6
		(2.15, 1318.51, 0.10),   # E6
		(3.55, 1567.98, 0.09),   # G6
		(4.90, 1174.66, 0.10),   # D6
		(6.00, 1318.51, 0.08),   # E6
	)
	sin = math.sin
	exp = math.exp
	for i in range(n):
		t = i / float(SAMPLE_RATE)
		swell = 0.72 + 0.28 * sin(TWO_PI * 0.16 * t)
		val = swell * (0.48 * winter_air[i] + 0.12 * frost_sheen[i])
		for start_t, freq, amp in chimes:
			dt = t - start_t
			if 0.0 <= dt < 1.8:
				att = 0.5 * (1.0 - math.cos(math.pi * min(1.0, dt / 0.04)))
				dec = exp(-2.4 * dt)
				val += amp * att * dec * sin(TWO_PI * freq * dt)
		out[i] = val
	return out, -16.5


def _gen_dust() -> Tuple[array, float]:
	"""7.2s desert dust & sandstorm texture: dry mid-high sand-grain shimmer over warm low desert wind."""
	duration = 7.2
	n = int(duration * SAMPLE_RATE)
	sand_grains = _generate_pink_noise(n, seed=10101)
	BiquadFilter.bandpass(1350.0, q=0.95).process_buffer(sand_grains)
	BiquadFilter.notch(2250.0, q=1.3).process_buffer(sand_grains)

	desert_wind = _generate_brown_noise(n, seed=10102)
	BiquadFilter.bandpass(290.0, q=0.8).process_buffer(desert_wind)

	out = array("d", [0.0]) * n
	sin = math.sin
	for i in range(n):
		t = i / float(SAMPLE_RATE)
		gust = 0.52 + 0.30 * sin(TWO_PI * 0.21 * t - 0.5) + 0.18 * sin(TWO_PI * 0.37 * t + 0.9)
		shimmer = 0.65 + 0.35 * sin(TWO_PI * 0.44 * t)
		out[i] = gust * (0.58 * desert_wind[i] + 0.42 * shimmer * sand_grains[i])
	BiquadFilter.lowpass(3600.0, q=0.707).process_buffer(out)
	return out, -15.0


def _gen_ocean() -> Tuple[array, float]:
	"""7.6s rhythmic coastal ocean waves: two natural surf crests washing ashore and receding."""
	duration = 7.6
	n = int(duration * SAMPLE_RATE)
	surf_pink = _generate_pink_noise(n, seed=11101)
	BiquadFilter.highpass(90.0, q=0.7).process_buffer(surf_pink)
	BiquadFilter.lowpass(2800.0, q=0.75).process_buffer(surf_pink)

	deep_swell = _generate_brown_noise(n, seed=11102)
	BiquadFilter.bandpass(160.0, q=0.75).process_buffer(deep_swell)

	out = array("d", [0.0]) * n
	sin = math.sin
	exp = math.exp
	# Two gentle ocean wave surges peaking around 1.9s and 5.3s
	wave_crests = ((1.85, 0.75, 1.35), (5.25, 0.80, 1.45))
	for i in range(n):
		t = i / float(SAMPLE_RATE)
		foam_env = 0.18
		for t_peak, rise_w, fall_tau in wave_crests:
			if t < t_peak:
				dt = (t_peak - t) / rise_w
				foam_env += 0.78 * exp(-0.5 * dt * dt)
			else:
				foam_env += 0.78 * exp(-(t - t_peak) / fall_tau)
		swell_mod = 0.65 + 0.35 * sin(TWO_PI * 0.26 * t)
		out[i] = foam_env * 0.65 * surf_pink[i] + swell_mod * 0.40 * deep_swell[i]
	return out, -15.0


def _gen_alert() -> Tuple[array, float]:
	"""5.4s non-jarring broadcast meteorological alert chime: warm two-tone marimba fifths + soft ambient tail."""
	duration = 5.4
	n = int(duration * SAMPLE_RATE)
	air = _generate_pink_noise(n, seed=12101)
	BiquadFilter.bandpass(320.0, q=0.9).process_buffer(air)

	# Broadcast weather alert motif: two clear warm chimes (F5 -> C6, repeated gently) with smooth decay
	chimes = (
		(0.62, 587.33, 0.55),   # D5
		(0.84, 880.00, 0.62),   # A5
		(1.85, 587.33, 0.45),   # D5 (echo motif)
		(2.07, 880.00, 0.52),   # A5
		(2.32, 1174.66, 0.36),  # D6 gentle resolution
	)
	out = array("d", [0.0]) * n
	sin = math.sin
	exp = math.exp
	cos = math.cos
	pi = math.pi
	for i in range(n):
		t = i / float(SAMPLE_RATE)
		pad = 0.14 * sin(TWO_PI * 293.66 * t) * exp(-0.35 * t) + 0.12 * air[i]
		bell = 0.0
		for start_t, freq, amp in chimes:
			dt = t - start_t
			if 0.0 <= dt < 2.6:
				att = 0.5 * (1.0 - cos(pi * min(1.0, dt / 0.018)))
				dec = exp(-2.3 * dt)
				bell += amp * att * dec * (sin(TWO_PI * freq * dt) + 0.20 * sin(TWO_PI * freq * 2.0 * dt))
		out[i] = pad + bell
	return out, -14.5


GENERATORS: Dict[str, Callable[[], Tuple[array, float]]] = {
	"sunny.wav": _gen_sunny,
	"clear_night.wav": _gen_clear_night,
	"cloudy.wav": _gen_cloudy,
	"fog.wav": _gen_fog,
	"rain.wav": _gen_rain,
	"heavy_rain.wav": _gen_heavy_rain,
	"thunderstorm.wav": _gen_thunderstorm,
	"snow.wav": _gen_snow,
	"windy.wav": _gen_windy,
	"marine.wav": _gen_ocean,
	"dust.wav": _gen_dust,
	"alert.wav": _gen_alert,
}


def _needs_upgrade(filepath: str) -> bool:
	"""Checks whether an existing built-in WAV needs upgrading to v1.2.0 44.1kHz / 5-8s specs."""
	if not os.path.isfile(filepath):
		return True
	try:
		with wave.open(filepath, "rb") as wf:
			dur = wf.getnframes() / float(max(1, wf.getframerate()))
			return wf.getframerate() < 44100 or dur < 5.0
	except Exception:
		return True


def generate_all_sounds(
	output_dir: str = DEFAULT_SOUNDS_DIR,
	overwrite: bool = True,
	upgrade_legacy: bool = False,
) -> List[str]:
	"""Generates all 9 studio-grade weather WAV files in output_dir and returns their paths."""
	os.makedirs(output_dir, exist_ok=True)
	generated: List[str] = []
	for filename in SOUND_FILENAMES:
		target_path = os.path.join(output_dir, filename)
		if not overwrite and not (upgrade_legacy and _needs_upgrade(target_path)) and os.path.isfile(target_path):
			generated.append(target_path)
			continue
		buf, target_dbfs = GENERATORS[filename]()
		_write_normalized_wav(target_path, buf, target_rms_dbfs=target_dbfs)
		generated.append(target_path)
	return generated


if __name__ == "__main__":
	paths = generate_all_sounds(DEFAULT_SOUNDS_DIR, overwrite=True)
	print(f"Generated {len(paths)} high-definition weather sound effect(s) in {DEFAULT_SOUNDS_DIR}:")
	for p in paths:
		with wave.open(p, "rb") as wf:
			dur = wf.getnframes() / float(wf.getframerate())
			size_kb = os.path.getsize(p) / 1024.0
			print(f"  - {os.path.basename(p):18s} | {dur:.2f}s | {wf.getframerate()} Hz | {size_kb:.1f} KB")
