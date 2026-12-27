# -*- coding: utf-8 -*-
"""Live International Space Station (ISS) tracker (`iss_tracker.py`).

Free, HTTPS, no API key (`https://api.wheretheiss.at/v1/satellites/25544`).
Calculates distance and compass bearing from the active location and identifies the country/ocean
directly beneath the ISS using BigDataCloud reverse geocoding.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import time
from typing import Any, Callable, List, Optional, Tuple
import urllib.request

from .addon_meta import ADDON_VERSION
from .auto_location import reverse_geocode_coordinates
from .earthquakes import bearing_to_compass_pair, haversine_km, initial_bearing_deg

ISS_API_URL = "https://api.wheretheiss.at/v1/satellites/25544"
USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"


class IssApiError(Exception):
	"""Raised when live ISS coordinates cannot be fetched."""


@dataclass
class IssPositionReport:
	latitude: float
	longitude: float
	altitude_km: float
	velocity_kmh: float
	visibility: str  # "daylight" | "eclipsed"
	timestamp_epoch: int = 0
	distance_km: Optional[float] = None
	direction_ar: str = ""
	direction_en: str = ""
	flying_over_ar: str = ""
	flying_over_en: str = ""


def parse_iss_payload(
	payload: Any,
	ref_lat: Optional[float] = None,
	ref_lon: Optional[float] = None,
) -> IssPositionReport:
	if not isinstance(payload, dict) or "latitude" not in payload or "longitude" not in payload:
		raise IssApiError("Invalid ISS API JSON payload.")
	lat = round(float(payload["latitude"]), 4)
	lon = round(float(payload["longitude"]), 4)
	alt = round(float(payload.get("altitude") or 420.0), 1)
	vel = round(float(payload.get("velocity") or 27600.0), 1)
	vis = str(payload.get("visibility") or "daylight").strip().lower()
	ts = int(payload.get("timestamp") or 0)

	dist_km: Optional[float] = None
	dir_ar = ""
	dir_en = ""
	if ref_lat is not None and ref_lon is not None:
		dist_km = round(haversine_km(ref_lat, ref_lon, lat, lon), 1)
		bearing = initial_bearing_deg(ref_lat, ref_lon, lat, lon)
		dir_ar, dir_en = bearing_to_compass_pair(bearing)

	return IssPositionReport(
		latitude=lat,
		longitude=lon,
		altitude_km=alt,
		velocity_kmh=vel,
		visibility=vis,
		timestamp_epoch=ts,
		distance_km=dist_km,
		direction_ar=dir_ar,
		direction_en=dir_en,
	)


class IssTrackerClient:
	"""Fetches live ISS orbital telemetry with short 30-second cache."""

	def __init__(
		self,
		timeout: float = 10.0,
		cache_ttl_seconds: float = 30.0,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
	) -> None:
		self._timeout = float(timeout)
		self._ttl = float(cache_ttl_seconds)
		self._urlopen = urlopen_fn
		self._cached: Optional[Tuple[float, IssPositionReport]] = None

	def fetch_live_position(
		self,
		ref_lat: Optional[float] = None,
		ref_lon: Optional[float] = None,
		lang: str = "ar",
		resolve_place: bool = True,
		force_refresh: bool = False,
	) -> IssPositionReport:
		now = time.monotonic()
		if not force_refresh and self._cached is not None:
			ts, rep = self._cached
			if now - ts <= self._ttl:
				return rep

		req = urllib.request.Request(
			ISS_API_URL,
			headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
		)
		try:
			with self._urlopen(req, timeout=self._timeout) as resp:
				payload = json.loads(resp.read().decode("utf-8", errors="replace"))
		except Exception as exc:
			raise IssApiError(f"Unable to reach WhereTheISS API: {exc}") from exc

		report = parse_iss_payload(payload, ref_lat=ref_lat, ref_lon=ref_lon)
		if resolve_place:
			try:
				geo = reverse_geocode_coordinates(
					report.latitude,
					report.longitude,
					lang=lang,
					timeout_seconds=min(6.0, self._timeout),
					urlopen_fn=self._urlopen,
				)
				place = ", ".join(p for p in (geo.get("name"), geo.get("country")) if p)
				if place:
					if lang == "ar":
						report.flying_over_ar = place
					else:
						report.flying_over_en = place
			except Exception:
				pass

		self._cached = (now, report)
		return report


def format_iss_summary_spoken(report: IssPositionReport, lang: str = "ar") -> str:
	if lang == "ar":
		over = report.flying_over_ar or "فوق المحيطات أو المياه الدولية"
		vis = "في ضوء الشمس" if report.visibility == "daylight" else "في ظل الأرض"
		dist = (
			f"على بُعد {report.distance_km:.0f} كم {report.direction_ar} من مدينتك"
			if report.distance_km is not None
			else ""
		)
		return (
			f"محطة الفضاء الدولية تحلّق الآن فوق {over} ({vis}) بارتفاع {report.altitude_km:.0f} كم "
			f"وسرعة {report.velocity_kmh:.0f} كم/س"
			+ (f"، {dist}." if dist else ".")
		)
	over_en = report.flying_over_en or "over open ocean"
	vis_en = "in sunlight" if report.visibility == "daylight" else "in Earth's shadow"
	dist_en = (
		f"{report.distance_km:.0f} km {report.direction_en} of your city"
		if report.distance_km is not None
		else ""
	)
	return (
		f"The ISS is currently flying over {over_en} ({vis_en}) at {report.altitude_km:.0f} km altitude "
		f"and {report.velocity_kmh:.0f} km/h"
		+ (f", {dist_en}." if dist_en else ".")
	)


def format_iss_lines(report: IssPositionReport, lang: str = "ar") -> List[str]:
	if lang == "ar":
		over = report.flying_over_ar or "فوق المحيطات / المياه الدولية"
		vis = "في ضوء الشمس (Daylight)" if report.visibility == "daylight" else "في ظل الأرض (Eclipsed)"
		lines = [
			f"الموقع الحالي: {over} ({report.latitude:.3f}°, {report.longitude:.3f}°)",
			f"الارتفاع: {report.altitude_km:.1f} كم | السرعة المدارية: {report.velocity_kmh:.0f} كم/س | الإضاءة: {vis}",
		]
		if report.distance_km is not None:
			lines.append(f"البُعد والاتجاه من مدينتك: {report.distance_km:.0f} كم ({report.direction_ar})")
		return lines

	over_en = report.flying_over_en or "Open Ocean / International Waters"
	vis_en = "Daylight" if report.visibility == "daylight" else "In Earth's shadow (Eclipsed)"
	lines_en = [
		f"Current position: {over_en} ({report.latitude:.3f}°, {report.longitude:.3f}°)",
		f"Altitude: {report.altitude_km:.1f} km | Orbital velocity: {report.velocity_kmh:.0f} km/h | Illumination: {vis_en}",
	]
	if report.distance_km is not None:
		lines_en.append(f"Distance & bearing from your city: {report.distance_km:.0f} km ({report.direction_en})")
	return lines_en
