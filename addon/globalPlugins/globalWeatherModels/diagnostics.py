# -*- coding: utf-8 -*-
"""Data Sources Health Diagnostics (`diagnostics.py`): parallel endpoint & credential checker.

Checks Open-Meteo (Forecast, Air Quality, Marine, Flood), AviationWeather METAR, USGS, EMSC,
NOAA SWPC, NASA EONET, GDACS, WhereTheISS, Windows Location, and configured Gemini/ElevenLabs
API keys concurrently in background threads, reporting status and response time in milliseconds.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
import html
import time
from typing import Any, Callable, List, Optional, Tuple
import urllib.request

from .addon_meta import ADDON_VERSION
from .auto_location import detect_windows_location_with_reason
from .weather_data import _build_copy_script_and_button, get_translator

USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"
SLOW_THRESHOLD_MS = 2500


@dataclass
class SourceCheckResult:
	source_id: str
	name_ar: str
	name_en: str
	status: str  # "ok" | "slow" | "offline" | "not_configured"
	latency_ms: Optional[int] = None
	detail: str = ""


@dataclass
class DiagnosticsReport:
	results: List[SourceCheckResult] = field(default_factory=list)
	total_ms: int = 0

	@property
	def ok_count(self) -> int:
		return sum(1 for r in self.results if r.status in ("ok", "slow"))

	@property
	def offline_count(self) -> int:
		return sum(1 for r in self.results if r.status == "offline")


def _probe_http(
	source_id: str,
	name_ar: str,
	name_en: str,
	url: str,
	timeout: float,
	urlopen_fn: Callable[..., Any],
) -> SourceCheckResult:
	t0 = time.monotonic()
	req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
	try:
		with urlopen_fn(req, timeout=timeout) as resp:
			_ = resp.read(256)
			code = getattr(resp, "status", 200) or 200
		elapsed = int(round((time.monotonic() - t0) * 1000.0))
		status = "slow" if elapsed >= SLOW_THRESHOLD_MS else "ok"
		return SourceCheckResult(
			source_id=source_id,
			name_ar=name_ar,
			name_en=name_en,
			status=status,
			latency_ms=elapsed,
			detail=f"HTTP {code}",
		)
	except Exception as exc:
		elapsed = int(round((time.monotonic() - t0) * 1000.0))
		return SourceCheckResult(
			source_id=source_id,
			name_ar=name_ar,
			name_en=name_en,
			status="offline",
			latency_ms=elapsed,
			detail=str(exc)[:120],
		)


def run_sources_diagnostics(
	latitude: float = 30.0444,
	longitude: float = 31.2357,
	gemini_api_key: str = "",
	elevenlabs_api_key: str = "",
	timeout: float = 8.0,
	urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
	windows_loc_fn: Callable[..., Tuple[Optional[dict], str]] = detect_windows_location_with_reason,
) -> DiagnosticsReport:
	"""Runs all health checks concurrently and returns a sorted `DiagnosticsReport`."""
	t_all = time.monotonic()
	http_targets = [
		(
			"open_meteo_forecast",
			"Open-Meteo (التوقعات العالمية)",
			"Open-Meteo Forecast",
			f"https://api.open-meteo.com/v1/forecast?latitude={latitude:.2f}&longitude={longitude:.2f}&current=temperature_2m",
		),
		(
			"open_meteo_aq",
			"Open-Meteo (جودة الهواء والغبار)",
			"Open-Meteo Air Quality",
			f"https://air-quality-api.open-meteo.com/v1/air-quality?latitude={latitude:.2f}&longitude={longitude:.2f}&current=dust",
		),
		(
			"open_meteo_marine",
			"Open-Meteo (النشرة البحرية)",
			"Open-Meteo Marine",
			"https://marine-api.open-meteo.com/v1/marine?latitude=31.25&longitude=29.90&current=wave_height",
		),
		(
			"open_meteo_flood",
			"Open-Meteo (الأنهار والفيضانات GloFAS)",
			"Open-Meteo Flood (GloFAS)",
			f"https://flood-api.open-meteo.com/v1/flood?latitude={latitude:.2f}&longitude={longitude:.2f}&daily=river_discharge&forecast_days=1",
		),
		(
			"metar",
			"AviationWeather (رصد المطارات METAR)",
			"AviationWeather METAR",
			"https://aviationweather.gov/api/data/metar?ids=HECA&format=json",
		),
		(
			"usgs",
			"USGS (الزلازل العالمية)",
			"USGS Earthquakes",
			"https://earthquake.usgs.gov/fdsnws/event/1/query?format=geojson&limit=1",
		),
		(
			"emsc",
			"EMSC (الزلازل الأورومتوسطية)",
			"EMSC SeismicPortal",
			"https://www.seismicportal.eu/fdsnws/event/1/query?format=json&limit=1",
		),
		(
			"noaa_swpc",
			"NOAA SWPC (طقس الفضاء)",
			"NOAA SWPC Space Weather",
			"https://services.swpc.noaa.gov/products/noaa-scales.json",
		),
		(
			"nasa_eonet",
			"NASA EONET (الكوارث الطبيعية)",
			"NASA EONET Disasters",
			"https://eonet.gsfc.nasa.gov/api/v3/events?status=open&limit=1",
		),
		(
			"gdacs",
			"GDACS (إنذارات الكوارث العالمية)",
			"GDACS Alerts RSS",
			"https://www.gdacs.org/xml/rss.xml",
		),
		(
			"iss",
			"WhereTheISS (محطة الفضاء الدولية)",
			"WhereTheISS Live",
			"https://api.wheretheiss.at/v1/satellites/25544",
		),
	]

	results_map = {}

	def _check_win_loc() -> SourceCheckResult:
		t0 = time.monotonic()
		try:
			coords, reason = windows_loc_fn(timeout_seconds=min(6.0, timeout))
			elapsed = int(round((time.monotonic() - t0) * 1000.0))
			if coords is not None:
				return SourceCheckResult(
					"windows_location",
					"خدمة موقع ويندوز (Windows Location)",
					"Windows Location Service",
					"slow" if elapsed >= SLOW_THRESHOLD_MS else "ok",
					elapsed,
					str(coords.get("provider") or "winrt"),
				)
			return SourceCheckResult(
				"windows_location",
				"خدمة موقع ويندوز (Windows Location)",
				"Windows Location Service",
				"offline",
				elapsed,
				reason or "NO_FIX",
			)
		except Exception as exc:
			return SourceCheckResult(
				"windows_location",
				"خدمة موقع ويندوز (Windows Location)",
				"Windows Location Service",
				"offline",
				int(round((time.monotonic() - t0) * 1000.0)),
				str(exc)[:100],
			)

	with ThreadPoolExecutor(max_workers=8) as pool:
		futs = {
			pool.submit(_probe_http, sid, nar, nen, url, timeout, urlopen_fn): sid
			for sid, nar, nen, url in http_targets
		}
		futs[pool.submit(_check_win_loc)] = "windows_location"
		for fut in as_completed(futs):
			res = fut.result()
			results_map[res.source_id] = res

	ordered = [results_map[sid] for sid, _, _, _ in http_targets if sid in results_map]
	if "windows_location" in results_map:
		ordered.append(results_map["windows_location"])

	# Credential checks (never send secrets in logs or URLs)
	ordered.append(
		SourceCheckResult(
			"gemini_key",
			"مفتاح Google Gemini (AI / TTS)",
			"Google Gemini API Key",
			"ok" if (gemini_api_key or "").strip() else "not_configured",
			None,
			"Configured" if (gemini_api_key or "").strip() else "Not set",
		)
	)
	ordered.append(
		SourceCheckResult(
			"elevenlabs_key",
			"مفتاح ElevenLabs (المذيع الصوتي)",
			"ElevenLabs API Key",
			"ok" if (elevenlabs_api_key or "").strip() else "not_configured",
			None,
			"Configured" if (elevenlabs_api_key or "").strip() else "Not set",
		)
	)

	return DiagnosticsReport(
		results=ordered,
		total_ms=int(round((time.monotonic() - t_all) * 1000.0)),
	)


def _status_label(status: str, lang: str) -> str:
	mapping = {
		"ok": ("متصل", "Connected"),
		"slow": ("بطيء", "Slow"),
		"offline": ("غير متصل", "Offline"),
		"not_configured": ("غير مهيأ", "Not Configured"),
	}
	pair = mapping.get(status, (status, status))
	return pair[0] if lang == "ar" else pair[1]


def format_diagnostics_spoken(report: DiagnosticsReport, lang_preference: str = "auto") -> str:
	_tr, lang = get_translator(lang_preference)
	if lang == "ar":
		return (
			f"فحص صحة المصادر: {report.ok_count} مصدر متصل، {report.offline_count} غير متصل "
			f"من أصل {len(report.results)}، خلال {report.total_ms} ملي ثانية."
		)
	return (
		f"Sources health check: {report.ok_count} connected, {report.offline_count} offline "
		f"out of {len(report.results)}, completed in {report.total_ms} ms."
	)


def format_diagnostics_text(report: DiagnosticsReport, lang_preference: str = "auto") -> str:
	_tr, lang = get_translator(lang_preference)
	title = (
		"تقرير فحص صحة مصادر البيانات والخدمات"
		if lang == "ar"
		else "Data Sources & Services Health Diagnostics"
	)
	lines = [f"=== {title} ===", format_diagnostics_spoken(report, lang_preference), ""]
	for r in report.results:
		name = r.name_ar if lang == "ar" else r.name_en
		st = _status_label(r.status, lang)
		ms = f"{r.latency_ms} ms" if r.latency_ms is not None else "-"
		det = f" ({r.detail})" if r.detail else ""
		lines.append(f"* {name}: {st} | {ms}{det}")
	return "\n".join(lines)


def format_diagnostics_html(report: DiagnosticsReport, lang_preference: str = "auto") -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	title = (
		"فحص صحة المصادر والخدمات"
		if lang == "ar"
		else "Data Sources Health Diagnostics"
	)
	plain = format_diagnostics_text(report, lang_preference)
	rows = []
	for r in report.results:
		name = r.name_ar if lang == "ar" else r.name_en
		st = _status_label(r.status, lang)
		ms = f"{r.latency_ms} ms" if r.latency_ms is not None else "-"
		rows.append(
			"<tr>"
			f"<th scope=\"row\">{e(name)}</th>"
			f"<td>{e(st)}</td>"
			f"<td>{e(ms)}</td>"
			f"<td>{e(r.detail or '-')}</td>"
			"</tr>"
		)
	body = (
		f"<h1>{e(title)}</h1>"
		f"<p><strong>{e(format_diagnostics_spoken(report, lang_preference))}</strong></p>"
		f"{_build_copy_script_and_button(plain, tr)}"
		f"<table border=\"1\"><caption>{e(title)}</caption><thead><tr>"
		f"<th scope=\"col\">{'المصدر' if lang == 'ar' else 'Source'}</th>"
		f"<th scope=\"col\">{'الحالة' if lang == 'ar' else 'Status'}</th>"
		f"<th scope=\"col\">{'الاستجابة' if lang == 'ar' else 'Latency'}</th>"
		f"<th scope=\"col\">{'التفاصيل' if lang == 'ar' else 'Details'}</th>"
		f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
	)
	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>{body}</body></html>"
	)
