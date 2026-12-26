# -*- coding: utf-8 -*-
"""Live Space Weather client via NOAA SWPC (`space_weather.py`) (zero external dependencies).

Fetches:
  - Planetary K-index (`noaa-planetary-k-index.json`)
  - NOAA Space Weather Scales G (Geomagnetic), S (Solar Radiation), R (Radio Blackout) (`noaa-scales.json`)
Classifies activity in Arabic & English and supports optional severe storm alerts (Kp >= 5 / G2+).
"""

from __future__ import annotations

from dataclasses import dataclass
import html
import json
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.request

from .addon_meta import ADDON_VERSION
from .weather_data import _build_copy_script_and_button, get_translator

NOAA_KP_URL = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json"
NOAA_SCALES_URL = "https://services.swpc.noaa.gov/products/noaa-scales.json"
USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"


class SpaceWeatherError(Exception):
	"""Raised when NOAA SWPC data cannot be fetched."""


@dataclass
class SpaceWeatherReport:
	kp_index: Optional[float] = None
	kp_time_utc: str = ""
	g_scale: int = 0
	g_text: str = "none"
	s_scale: int = 0
	s_text: str = "none"
	r_scale: int = 0
	r_text: str = "none"
	status_code: str = "quiet"  # "quiet" | "unsettled" | "storm"
	status_ar: str = "هادئ"
	status_en: str = "Quiet"
	fetched_at: str = ""

	@property
	def is_geomagnetic_storm(self) -> bool:
		return (self.kp_index is not None and self.kp_index >= 5.0) or self.g_scale >= 1

	@property
	def is_alert_worthy(self) -> bool:
		return (self.kp_index is not None and self.kp_index >= 5.0) or self.g_scale >= 2


def classify_space_weather(kp: Optional[float], g_scale: int) -> Tuple[str, str, str]:
	"""Returns `(status_code, label_ar, label_en)` from Kp-Index and NOAA G-scale."""
	eff_g = max(0, int(g_scale))
	if kp is not None:
		if kp >= 9.0:
			eff_g = max(eff_g, 5)
		elif kp >= 8.0:
			eff_g = max(eff_g, 4)
		elif kp >= 7.0:
			eff_g = max(eff_g, 3)
		elif kp >= 6.0:
			eff_g = max(eff_g, 2)
		elif kp >= 5.0:
			eff_g = max(eff_g, 1)

	if eff_g >= 5:
		return "storm", "عاصفة جيومغناطيسية شديدة جدًا (G5)", "Extreme Geomagnetic Storm (G5)"
	if eff_g == 4:
		return "storm", "عاصفة جيومغناطيسية عنيفة (G4)", "Severe Geomagnetic Storm (G4)"
	if eff_g == 3:
		return "storm", "عاصفة جيومغناطيسية قوية (G3)", "Strong Geomagnetic Storm (G3)"
	if eff_g == 2:
		return "storm", "عاصفة جيومغناطيسية متوسطة (G2)", "Moderate Geomagnetic Storm (G2)"
	if eff_g == 1:
		return "storm", "عاصفة جيومغناطيسية خفيفة (G1)", "Minor Geomagnetic Storm (G1)"
	if kp is not None and kp >= 4.0:
		return "unsettled", "نشاط جيومغناطيسي غير مستقر", "Unsettled Geomagnetic Activity"
	return "quiet", "هادئ (نشاط شمسي وجيومغناطيسي طبيعي)", "Quiet (Normal Geomagnetic Activity)"


def parse_noaa_kp_payload(payload: Any) -> Tuple[Optional[float], str]:
	"""Parses `noaa-planetary-k-index.json` (list of rows with header `['time_tag', 'Kp', ...]`)."""
	if not isinstance(payload, list) or len(payload) < 2:
		return None, ""
	header = payload[0]
	if isinstance(header, list):
		norm = [str(c).strip().lower() for c in header]
		t_idx = norm.index("time_tag") if "time_tag" in norm else 0
		k_idx = norm.index("kp") if "kp" in norm else 1
		for row in reversed(payload[1:]):
			if isinstance(row, list) and len(row) > max(t_idx, k_idx):
				try:
					kp_val = float(row[k_idx])
					return round(kp_val, 2), str(row[t_idx]).strip()
				except (TypeError, ValueError):
					continue
	elif isinstance(header, dict):
		for row in reversed(payload):
			if isinstance(row, dict):
				raw_kp = row.get("Kp") if "Kp" in row else row.get("kp")
				try:
					if raw_kp is not None:
						return round(float(raw_kp), 2), str(row.get("time_tag") or "").strip()
				except (TypeError, ValueError):
					continue
	return None, ""


def parse_noaa_scales_payload(payload: Any) -> Tuple[int, str, int, str, int, str]:
	"""Parses `noaa-scales.json` current block (`'0'`) -> `(g, g_txt, s, s_txt, r, r_txt)`."""
	if not isinstance(payload, dict):
		return 0, "none", 0, "none", 0, "none"
	cur = payload.get("0") or payload.get(0) or {}
	if not isinstance(cur, dict):
		return 0, "none", 0, "none", 0, "none"

	def _extract(key: str) -> Tuple[int, str]:
		obj = cur.get(key)
		if not isinstance(obj, dict):
			return 0, "none"
		try:
			scale = int(obj.get("Scale") or 0)
		except (TypeError, ValueError):
			scale = 0
		txt = str(obj.get("Text") or "none").strip()
		return max(0, scale), txt

	g, gt = _extract("G")
	s, st = _extract("S")
	r, rt = _extract("R")
	return g, gt, s, st, r, rt


class SpaceWeatherClient:
	"""Fetches live NOAA SWPC Kp-Index and G/S/R space weather scales with 10-minute caching."""

	def __init__(
		self,
		timeout: float = 12.0,
		cache_ttl_seconds: float = 600.0,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
	) -> None:
		self._timeout = float(timeout)
		self._ttl = float(cache_ttl_seconds)
		self._urlopen = urlopen_fn
		self._cached: Optional[Tuple[float, SpaceWeatherReport]] = None

	def _fetch_json(self, url: str) -> Any:
		req = urllib.request.Request(
			url,
			headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
		)
		with self._urlopen(req, timeout=self._timeout) as resp:
			return json.loads(resp.read().decode("utf-8", errors="replace"))

	def fetch_space_weather(self, force_refresh: bool = False) -> SpaceWeatherReport:
		now = time.monotonic()
		if not force_refresh and self._cached is not None:
			ts, rep = self._cached
			if now - ts <= self._ttl:
				return rep

		kp_val: Optional[float] = None
		kp_time = ""
		g, gt, s, st, r, rt = 0, "none", 0, "none", 0, "none"
		errors: List[str] = []

		try:
			kp_payload = self._fetch_json(NOAA_KP_URL)
			kp_val, kp_time = parse_noaa_kp_payload(kp_payload)
		except Exception as exc:
			errors.append(str(exc))

		try:
			sc_payload = self._fetch_json(NOAA_SCALES_URL)
			g, gt, s, st, r, rt = parse_noaa_scales_payload(sc_payload)
		except Exception as exc:
			errors.append(str(exc))

		if kp_val is None and len(errors) == 2:
			raise SpaceWeatherError(f"Unable to fetch NOAA SWPC space weather: {errors[0]}")

		code, lbl_ar, lbl_en = classify_space_weather(kp_val, g)
		rep = SpaceWeatherReport(
			kp_index=kp_val,
			kp_time_utc=kp_time,
			g_scale=g,
			g_text=gt,
			s_scale=s,
			s_text=st,
			r_scale=r,
			r_text=rt,
			status_code=code,
			status_ar=lbl_ar,
			status_en=lbl_en,
		)
		self._cached = (now, rep)
		return rep


def format_space_weather_lines(rep: SpaceWeatherReport, lang: str = "ar") -> List[str]:
	kp_s = f"{rep.kp_index:.2f}" if rep.kp_index is not None else "-"
	if lang == "ar":
		return [
			f"الحالة الجيومغناطيسية: {rep.status_ar}",
			f"مؤشر Kp الكوكبي: {kp_s}" + (f" (وقت الرصد UTC: {rep.kp_time_utc})" if rep.kp_time_utc else ""),
			f"مقاييس NOAA SWPC: العواصف الجيومغناطيسية G{rep.g_scale} ({rep.g_text}) | الإشعاع الشمسي S{rep.s_scale} ({rep.s_text}) | التعتيم الراديوي R{rep.r_scale} ({rep.r_text})",
		]
	return [
		f"Geomagnetic Status: {rep.status_en}",
		f"Planetary Kp-Index: {kp_s}" + (f" (UTC: {rep.kp_time_utc})" if rep.kp_time_utc else ""),
		f"NOAA SWPC Scales: Geomagnetic G{rep.g_scale} ({rep.g_text}) | Solar Radiation S{rep.s_scale} ({rep.s_text}) | Radio Blackout R{rep.r_scale} ({rep.r_text})",
	]
