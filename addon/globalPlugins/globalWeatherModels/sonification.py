# -*- coding: utf-8 -*-
"""Musical Audio Sonification engine for weather & air-quality curves (240 Hz - 880 Hz)."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import math
import os
import tempfile
import threading
from typing import Callable, List, Optional, Sequence, Tuple
import wave

from .sound_manager import WeatherSoundManager
from .weather_data import (
	AirQualityReport,
	ForecastReport,
	UnitPreferences,
	convert_precipitation,
	convert_pressure,
	convert_temperature,
	get_translator,
)

MIN_FREQ_HZ = 240.0
MAX_FREQ_HZ = 880.0
MID_FREQ_HZ = math.sqrt(MIN_FREQ_HZ * MAX_FREQ_HZ)  # ~459.57 Hz geometric center
SONIFICATION_SAMPLE_RATE = 44100
TWO_PI = 2.0 * math.pi

SPEED_DURATIONS_SECONDS = {
	"fast": 3.0,
	"medium": 4.2,
}


@dataclass
class SonificationSeries:
	"""Extracted numeric curve series and localized spoken summary ready for audio playback."""

	parameter: str  # "temperature" | "pressure" | "precipitation" | "dust"
	horizon: str    # "24h" | "7d"
	raw_values: List[float]
	display_min: float
	display_max: float
	unit_symbol: str
	spoken_intro: str
	frequencies_hz: List[float]


def values_to_frequencies(
	values: Sequence[Optional[float]],
	min_hz: float = MIN_FREQ_HZ,
	max_hz: float = MAX_FREQ_HZ,
) -> List[float]:
	"""Maps a numeric series onto [min_hz, max_hz] using logarithmic pitch scaling.

	Safely handles constant/equal values (no division by zero) and interpolates/filters None entries.
	"""
	cleaned: List[float] = [float(v) for v in values if v is not None and not math.isnan(float(v))]
	if not cleaned:
		return []

	lo = min(cleaned)
	hi = max(cleaned)
	span = hi - lo
	if span < 1e-6:
		mid = round(math.sqrt(min_hz * max_hz), 2)
		return [mid for _ in cleaned]

	ratio = max_hz / min_hz
	freqs: List[float] = []
	for val in cleaned:
		norm = max(0.0, min(1.0, (val - lo) / span))
		freq = min_hz * (ratio ** norm)
		freqs.append(round(freq, 2))
	return freqs


def synthesize_sonification_wav(
	frequencies_hz: Sequence[float],
	filepath: str,
	total_duration_sec: float = 3.2,
	volume_gain: float = 1.0,
) -> float:
	"""Synthesizes a smooth musical sine+harmonic WAV file representing a sequence of frequencies."""
	os.makedirs(os.path.dirname(filepath), exist_ok=True)
	if not frequencies_hz:
		with wave.open(filepath, "wb") as wf:
			wf.setnchannels(1)
			wf.setsampwidth(2)
			wf.setframerate(SONIFICATION_SAMPLE_RATE)
			wf.writeframes(b"\x00\x00" * 441)
		return 0.01

	count = len(frequencies_hz)
	duration = max(1.2, min(6.0, float(total_duration_sec)))
	total_frames = int(round(duration * SONIFICATION_SAMPLE_RATE))
	step_frames = max(1, total_frames // count)
	total_frames = step_frames * count

	pcm = array("h", [0]) * total_frames
	phase = 0.0
	base_amp = min(0.45, 0.24 * max(0.25, min(1.8, float(volume_gain))))
	sin = math.sin
	cos = math.cos
	pi = math.pi

	for step_idx, target_freq in enumerate(frequencies_hz):
		prev_freq = frequencies_hz[step_idx - 1] if step_idx > 0 else target_freq
		start_f = step_idx * step_frames
		# Smooth attack & release per note for distinct yet gentle musical articulation
		att_frames = max(1, int(step_frames * 0.16))
		rel_frames = max(1, int(step_frames * 0.22))
		glide_frames = max(1, int(step_frames * 0.20))

		# Subtle midpoint accent (e.g. 12h mark) so the listener perceives temporal progress
		is_midpoint = count >= 8 and step_idx == (count // 2)
		note_amp = base_amp * (1.18 if is_midpoint else 1.0)

		for k in range(step_frames):
			if k < glide_frames:
				g_u = k / float(glide_frames)
				inst_freq = prev_freq + (target_freq - prev_freq) * (0.5 * (1.0 - cos(pi * g_u)))
			else:
				inst_freq = target_freq

			if k < att_frames:
				env = 0.5 * (1.0 - cos(pi * (k / float(att_frames))))
			elif k >= step_frames - rel_frames:
				rem = step_frames - 1 - k
				env = 0.25 + 0.75 * (0.5 * (1.0 - cos(pi * (rem / float(rel_frames)))))
			else:
				env = 1.0

			phase += TWO_PI * inst_freq / SONIFICATION_SAMPLE_RATE
			if phase > TWO_PI * 1024.0:
				phase -= TWO_PI * 1024.0

			# Warm fundamental + soft octave harmonic
			sample = note_amp * env * (0.86 * sin(phase) + 0.14 * sin(2.0 * phase))
			val = int(round(sample * 32767.0))
			pcm[start_f + k] = -32767 if val < -32767 else (32767 if val > 32767 else val)

	# Smooth outer fade-in (25 ms) and fade-out (60 ms) to guarantee zero clicks
	outer_in = min(total_frames // 4, int(0.025 * SONIFICATION_SAMPLE_RATE))
	outer_out = min(total_frames // 4, int(0.060 * SONIFICATION_SAMPLE_RATE))
	for i in range(outer_in):
		g = 0.5 * (1.0 - cos(pi * (i / float(outer_in))))
		pcm[i] = int(round(pcm[i] * g))
	for j in range(outer_out):
		rem = outer_out - 1 - j
		g = 0.5 * (1.0 - cos(pi * (rem / float(outer_out))))
		pcm[total_frames - outer_out + j] = int(round(pcm[total_frames - outer_out + j] * g))

	pcm[0] = 0
	pcm[-1] = 0

	tmp_path = f"{filepath}.tmp.{threading.get_ident()}"
	with wave.open(tmp_path, "wb") as wf:
		wf.setnchannels(1)
		wf.setsampwidth(2)
		wf.setframerate(SONIFICATION_SAMPLE_RATE)
		wf.writeframes(pcm.tobytes())
	os.replace(tmp_path, filepath)
	return total_frames / float(SONIFICATION_SAMPLE_RATE)


def build_sonification_series(
	parameter: str,
	horizon: str,
	units: UnitPreferences,
	lang_preference: str = "auto",
	forecast_report: Optional[ForecastReport] = None,
	air_quality_report: Optional[AirQualityReport] = None,
) -> SonificationSeries:
	"""Extracts values, converts units, computes frequencies, and builds the concise spoken reference."""
	tr, lang = get_translator(lang_preference)
	param = parameter if parameter in ("temperature", "pressure", "precipitation", "dust") else "temperature"
	hor = "7d" if (horizon == "7d" and param in ("temperature", "precipitation")) else "24h"

	converted_vals: List[float] = []
	unit_sym = ""
	param_label_ar = ""
	param_label_en = ""
	decimals = 1

	if param == "temperature":
		param_label_ar = "درجة الحرارة"
		param_label_en = "Temperature"
		unit_sym = tr("°F") if units.temperature == "fahrenheit" else tr("°C")
		if forecast_report is not None:
			raw_seq = (
				[d.temp_max_c for d in forecast_report.daily[:7]]
				if hor == "7d"
				else [h.temperature_c for h in forecast_report.hourly[:24]]
			)
			for v in raw_seq:
				c_val = convert_temperature(v, units.temperature)
				if c_val is not None:
					converted_vals.append(float(c_val))

	elif param == "pressure":
		param_label_ar = "الضغط الجوي"
		param_label_en = "Atmospheric Pressure"
		unit_sym = tr("mmHg") if units.pressure == "mmhg" else tr("hPa")
		if forecast_report is not None:
			for h in forecast_report.hourly[:24]:
				c_val = convert_pressure(h.pressure_msl_hpa, units.pressure)
				if c_val is not None:
					converted_vals.append(float(c_val))

	elif param == "precipitation":
		param_label_ar = "الهطول المطري"
		param_label_en = "Precipitation"
		unit_sym = tr("inch") if units.precipitation == "inch" else tr("mm")
		decimals = 2 if units.precipitation == "inch" else 1
		if forecast_report is not None:
			raw_seq = (
				[d.precip_sum_mm for d in forecast_report.daily[:7]]
				if hor == "7d"
				else [h.precipitation_mm for h in forecast_report.hourly[:24]]
			)
			for v in raw_seq:
				c_val = convert_precipitation(v if v is not None else 0.0, units.precipitation)
				if c_val is not None:
					converted_vals.append(float(c_val))

	elif param == "dust":
		param_label_ar = "تركيز الغبار"
		param_label_en = "Dust Concentration"
		unit_sym = "ميكروغرام/م³" if lang == "ar" else "µg/m³"
		if air_quality_report is not None:
			for h in air_quality_report.hourly[:24]:
				if h.dust_ugm3 is not None:
					converted_vals.append(float(h.dust_ugm3))

	freqs = values_to_frequencies(converted_vals)
	d_min = min(converted_vals) if converted_vals else 0.0
	d_max = max(converted_vals) if converted_vals else 0.0
	fmt = f"{{:.{decimals}f}}"

	hor_ar = "لـ 7 أيام القادمة" if hor == "7d" else "للـ 24 ساعة القادمة"
	hor_en = "for the next 7 days" if hor == "7d" else "for the next 24 hours"

	if not converted_vals:
		spoken = (
			f"لا تتوفر بيانات كافية لعزف منحنى {param_label_ar}."
			if lang == "ar"
			else f"Insufficient data available to sonify the {param_label_en.lower()} curve."
		)
	elif lang == "ar":
		spoken = (
			f"منحنى {param_label_ar} {hor_ar}: من {fmt.format(d_min)} إلى {fmt.format(d_max)} {unit_sym}."
		)
	else:
		spoken = (
			f"{param_label_en} curve {hor_en}: from {fmt.format(d_min)} to {fmt.format(d_max)} {unit_sym}."
		)

	return SonificationSeries(
		parameter=param,
		horizon=hor,
		raw_values=converted_vals,
		display_min=d_min,
		display_max=d_max,
		unit_symbol=unit_sym,
		spoken_intro=spoken,
		frequencies_hz=freqs,
	)


class SonificationPlayer:
	"""Plays weather curve sonifications asynchronously via WeatherSoundManager (with cancellable beep fallback)."""

	def __init__(
		self,
		sound_manager: WeatherSoundManager,
		beep_fn: Optional[Callable[[int, int], None]] = None,
		temp_dir: Optional[str] = None,
	) -> None:
		self.sound_manager = sound_manager
		self._beep_fn = beep_fn
		self._temp_dir = temp_dir or os.path.join(
			tempfile.gettempdir(),
			"nvda_globalWeatherModels_sonification",
		)
		self._stop_beep_event = threading.Event()
		self._beep_thread: Optional[threading.Thread] = None

	@property
	def is_playing(self) -> bool:
		t = self._beep_thread
		return bool(self.sound_manager.is_playing or (t is not None and t.is_alive()))

	def stop(self) -> bool:
		self._stop_beep_event.set()
		stopped_wave = self.sound_manager.stop()
		t = self._beep_thread
		if t is not None and t.is_alive():
			return True
		return stopped_wave

	def play_series(
		self,
		series: SonificationSeries,
		speed: str = "fast",
		volume: str = "medium",
	) -> bool:
		"""Synthesizes and plays the curve asynchronously (~3-4s); returns True if started."""
		if not series.frequencies_hz:
			return False

		self.stop()
		duration = SPEED_DURATIONS_SECONDS.get(speed, 3.0)
		vol_gain = {"low": 0.55, "medium": 1.0, "high": 1.45}.get(volume, 1.0)
		wav_path = os.path.join(self._temp_dir, f"curve_{series.parameter}_{series.horizon}.wav")

		try:
			actual_dur = synthesize_sonification_wav(
				frequencies_hz=series.frequencies_hz,
				filepath=wav_path,
				total_duration_sec=duration,
				volume_gain=vol_gain,
			)
			if self.sound_manager.play_custom_wav(wav_path, expected_duration=actual_dur):
				return True
		except Exception:
			pass

		# Fallback to cancellable background tones.beep sequence if nvwave is unavailable
		if self._beep_fn is None:
			return False

		self._stop_beep_event.clear()
		freqs = list(series.frequencies_hz)
		step_ms = max(45, int((duration * 1000.0) / max(1, len(freqs))))

		def _beep_worker() -> None:
			for f_hz in freqs:
				if self._stop_beep_event.is_set():
					break
				try:
					self._beep_fn(int(round(f_hz)), max(35, step_ms - 12))  # type: ignore
				except Exception:
					return
				if self._stop_beep_event.wait(step_ms / 1000.0):
					break

		t = threading.Thread(target=_beep_worker, name="GWM-SonificationBeep", daemon=True)
		self._beep_thread = t
		t.start()
		return True


def build_climate_decades_sonification_series(
	trends_report: Any,
	lang_preference: str = "auto",
) -> Optional[SonificationSeries]:
	"""Builds a musical pitch curve representing decade-by-decade annual mean temperatures (1940s–2020s)."""
	_tr, lang = get_translator(lang_preference)
	decades = getattr(trends_report, "decades", None) or []
	vals = [d.annual_mean_c for d in decades if getattr(d, "annual_mean_c", None) is not None]
	if len(vals) < 2:
		return None
	freqs = values_to_frequencies(vals)
	d_min, d_max = min(vals), max(vals)
	if lang == "ar":
		intro = (
			f"التمثيل الصوتي لتغير حرارة {trends_report.location_name} عبر {len(vals)} عقود "
			f"({decades[0].label} إلى {decades[-1].label}): من {d_min:.1f} إلى {d_max:.1f} درجة مئوية."
		)
	else:
		intro = (
			f"Audio sonification of {trends_report.location_name} climate across {len(vals)} decades "
			f"({decades[0].label} to {decades[-1].label}): {d_min:.1f} to {d_max:.1f} °C."
		)
	return SonificationSeries(
		parameter="climate_decades",
		horizon=f"{trends_report.start_year}-{trends_report.end_year}",
		raw_values=vals,
		display_min=round(d_min, 1),
		display_max=round(d_max, 1),
		unit_symbol="°C",
		spoken_intro=intro,
		frequencies_hz=freqs,
	)
