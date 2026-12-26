# -*- coding: utf-8 -*-
"""Dual-source Global & Local Earthquake Monitor (USGS + EMSC) for Global Weather Models (v2.1.0).

Pure Python standard-library seismic client supporting:
  1. USGS Earthquake API (`https://earthquake.usgs.gov/fdsnws/event/1/query`)
  2. EMSC SeismicPortal API (`https://www.seismicportal.eu/fdsnws/event/1/query`)
  3. Cross-source spatial/temporal deduplication (<= 120s, <= 50 km, <= 0.5 mag),
     prioritizing USGS tsunami & MMI intensity metadata while combining regional coverage.
  4. Three modes: Nearby (7d / 30d), Global Significant (24h / 7d), and Historical Archive (1900+).
  5. Accessible Arabic & English speech summaries, Browse Mode HTML tables, and Gemini Q&A grounding.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone as dt_timezone
import html
import json
import math
import re
import socket
import ssl
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import urllib.error
import urllib.parse
import urllib.request

from .addon_meta import ADDON_VERSION
from .weather_data import _build_copy_script_and_button, get_translator

USGS_API_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
EMSC_API_URL = "https://www.seismicportal.eu/fdsnws/event/1/query"

USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"
DEFAULT_EARTHQUAKE_TIMEOUT = 15.0
SEISMIC_CACHE_TTL_SECONDS = 180.0
_KM_PER_DEG = 111.195

VALID_EARTHQUAKE_SOURCES = ("both", "usgs", "emsc")

_EARTHQUAKE_INTENT_RE = re.compile(
	r"(زلزال|زلازل|هز[ةه]|هزات|ارتدادي[ةه]|تسونامي|ريختر|النشاط\s+الزلزالي|"
	r"earthquake|earthquakes|quake|quakes|seismic|tremor|aftershock|tsunami|richter|epicenter)",
	re.IGNORECASE,
)


class EarthquakeApiError(Exception):
	"""Raised when all active seismic data endpoints fail."""

	def __init__(
		self,
		message: str,
		kind: str = "network",
		status_code: Optional[int] = None,
	) -> None:
		super().__init__(message)
		self.kind = kind
		self.status_code = status_code


@dataclass
class EarthquakeEvent:
	"""Normalized seismic event from USGS and/or EMSC."""

	event_id: str
	source: str  # "USGS" | "EMSC" | "USGS+EMSC"
	magnitude: float
	mag_type: str
	place: str
	latitude: float
	longitude: float
	depth_km: Optional[float]
	time_utc: datetime
	time_iso: str
	tsunami: bool = False
	pager_alert: str = ""  # USGS PAGER: "green" | "yellow" | "orange" | "red" | ""
	mmi: Optional[float] = None
	felt: Optional[int] = None
	url: str = ""
	distance_km: Optional[float] = None
	bearing_deg: Optional[float] = None
	direction_ar: str = ""
	direction_en: str = ""


@dataclass
class SeismicSwarm:
	"""Cluster of >=4 earthquakes within 24 hours and <=50 km indicating notable swarm activity."""

	count: int
	max_magnitude: float
	center_lat: float
	center_lon: float
	radius_km: float
	window_hours: float
	place_label: str
	latest_time_iso: str
	event_ids: List[str] = field(default_factory=list)


@dataclass
class EarthquakeReport:
	"""Complete seismic query result prepared for speech, HTML display, or AI grounding."""

	mode: str  # "nearby_7d" | "nearby_30d" | "global_24h" | "global_7d" | "historical"
	location_name: str
	latitude: float
	longitude: float
	radius_km: float
	min_magnitude: float
	source_mode: str
	events: List[EarthquakeEvent]
	fetched_at: str
	timezone_name: str = "UTC"
	utc_offset_seconds: Optional[int] = None
	source_notes: List[str] = field(default_factory=list)


def _to_float(val: Any) -> Optional[float]:
	if val is None or val == "":
		return None
	try:
		return float(val)
	except (TypeError, ValueError):
		return None


def _to_int(val: Any) -> Optional[int]:
	if val is None or val == "":
		return None
	try:
		return int(round(float(val)))
	except (TypeError, ValueError):
		return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
	"""Returns great-circle distance in kilometers between two WGS84 points."""
	r_km = 6371.0
	p1 = math.radians(float(lat1))
	p2 = math.radians(float(lat2))
	dp = math.radians(float(lat2) - float(lat1))
	dl = math.radians(float(lon2) - float(lon1))
	a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
	c = 2.0 * math.asin(min(1.0, math.sqrt(max(0.0, a))))
	return r_km * c


def initial_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
	"""Returns forward azimuth (0..360 deg, 0=North, 90=East) from point 1 to point 2."""
	p1 = math.radians(float(lat1))
	p2 = math.radians(float(lat2))
	dl = math.radians(float(lon2) - float(lon1))
	y = math.sin(dl) * math.cos(p2)
	x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
	return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def bearing_to_compass_pair(bearing_deg: float) -> Tuple[str, str]:
	"""Maps azimuth degrees (0..360) into `(arabic_direction, english_direction)`."""
	dirs = (
		("الشمال", "North"),
		("الشمال الشرقي", "Northeast"),
		("الشرق", "East"),
		("الجنوب الشرقي", "Southeast"),
		("الجنوب", "South"),
		("الجنوب الغربي", "Southwest"),
		("الغرب", "West"),
		("الشمال الغربي", "Northwest"),
	)
	idx = int(round((float(bearing_deg) % 360.0) / 45.0)) % 8
	return dirs[idx]


def _attach_relative_geometry(
	event: EarthquakeEvent,
	ref_lat: Optional[float],
	ref_lon: Optional[float],
) -> None:
	if ref_lat is None or ref_lon is None:
		return
	dist = haversine_km(ref_lat, ref_lon, event.latitude, event.longitude)
	event.distance_km = round(dist, 1)
	if dist < 1.0:
		event.bearing_deg = 0.0
		event.direction_ar = "مباشرة أسفل الموقع"
		event.direction_en = "directly beneath location"
	else:
		brg = initial_bearing_deg(ref_lat, ref_lon, event.latitude, event.longitude)
		d_ar, d_en = bearing_to_compass_pair(brg)
		event.bearing_deg = round(brg, 1)
		event.direction_ar = d_ar
		event.direction_en = d_en


_EPOCH_UTC = datetime(1970, 1, 1, tzinfo=dt_timezone.utc)


def _utc_from_epoch_ms(time_ms: float) -> datetime:
	"""Converts epoch milliseconds (including negative pre-1970 values on Windows) safely."""
	return _EPOCH_UTC + timedelta(milliseconds=float(time_ms))


def _utc_to_epoch_seconds(dt: datetime) -> float:
	"""Converts a datetime (including pre-1970 dates on 32-bit Windows) safely to epoch seconds."""
	ref = dt if dt.tzinfo is not None else dt.replace(tzinfo=dt_timezone.utc)
	return (ref - _EPOCH_UTC).total_seconds()


def _parse_iso_utc(raw_val: Any) -> datetime:
	txt = str(raw_val or "").strip()
	if not txt:
		return datetime.now(dt_timezone.utc)
	if txt.endswith("Z"):
		txt = txt[:-1] + "+00:00"
	try:
		dt = datetime.fromisoformat(txt)
		if dt.tzinfo is None:
			dt = dt.replace(tzinfo=dt_timezone.utc)
		return dt.astimezone(dt_timezone.utc)
	except Exception:
		return datetime.now(dt_timezone.utc)


def _format_event_display_time(
	dt_utc: datetime,
	utc_offset_seconds: Optional[int] = None,
) -> str:
	if isinstance(utc_offset_seconds, int):
		tz = dt_timezone(timedelta(seconds=utc_offset_seconds))
		return dt_utc.astimezone(tz).strftime("%Y-%m-%d %H:%M")
	return dt_utc.strftime("%Y-%m-%d %H:%M UTC")


def parse_usgs_geojson(
	payload: Dict[str, Any],
	ref_lat: Optional[float] = None,
	ref_lon: Optional[float] = None,
) -> List[EarthquakeEvent]:
	"""Parses USGS FDSN GeoJSON response into normalized `EarthquakeEvent` objects."""
	if not isinstance(payload, dict):
		return []
	features = payload.get("features")
	if not isinstance(features, list):
		return []

	out: List[EarthquakeEvent] = []
	for feat in features:
		if not isinstance(feat, dict):
			continue
		props = feat.get("properties") or {}
		geom = feat.get("geometry") or {}
		coords = geom.get("coordinates") if isinstance(geom.get("coordinates"), list) else []
		if len(coords) < 2:
			continue

		mag = _to_float(props.get("mag"))
		lon = _to_float(coords[0])
		lat = _to_float(coords[1])
		depth = _to_float(coords[2]) if len(coords) >= 3 else None
		if mag is None or lon is None or lat is None:
			continue

		ev_type = str(props.get("type") or "earthquake").strip().lower()
		if ev_type and ev_type != "earthquake":
			continue

		time_ms = _to_float(props.get("time"))
		if time_ms is not None:
			dt_utc = _utc_from_epoch_ms(time_ms)
		else:
			dt_utc = datetime.now(dt_timezone.utc)

		ev_id = str(feat.get("id") or props.get("code") or f"usgs_{int(_utc_to_epoch_seconds(dt_utc))}").strip()
		place = str(props.get("place") or props.get("title") or "").strip() or f"{lat:.2f}, {lon:.2f}"
		ev = EarthquakeEvent(
			event_id=ev_id,
			source="USGS",
			magnitude=round(mag, 2),
			mag_type=str(props.get("magType") or "M").strip() or "M",
			place=place,
			latitude=round(lat, 4),
			longitude=round(lon, 4),
			depth_km=round(abs(depth), 1) if depth is not None else None,
			time_utc=dt_utc,
			time_iso=dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
			tsunami=bool(_to_int(props.get("tsunami")) or 0),
			pager_alert=str(props.get("alert") or "").strip().lower(),
			mmi=_to_float(props.get("mmi")),
			felt=_to_int(props.get("felt")),
			url=str(props.get("url") or ""),
		)
		_attach_relative_geometry(ev, ref_lat, ref_lon)
		out.append(ev)

	return out


def parse_emsc_geojson(
	payload: Dict[str, Any],
	ref_lat: Optional[float] = None,
	ref_lon: Optional[float] = None,
) -> List[EarthquakeEvent]:
	"""Parses EMSC SeismicPortal JSON/GeoJSON response into normalized `EarthquakeEvent` objects."""
	if not isinstance(payload, dict):
		return []
	features = payload.get("features")
	if not isinstance(features, list):
		return []

	out: List[EarthquakeEvent] = []
	for feat in features:
		if not isinstance(feat, dict):
			continue
		props = feat.get("properties") or {}
		geom = feat.get("geometry") or {}
		coords = geom.get("coordinates") if isinstance(geom.get("coordinates"), list) else []

		mag = _to_float(props.get("mag"))
		lat = _to_float(props.get("lat"))
		lon = _to_float(props.get("lon"))
		if (lat is None or lon is None) and len(coords) >= 2:
			lon = lon if lon is not None else _to_float(coords[0])
			lat = lat if lat is not None else _to_float(coords[1])
		if mag is None or lat is None or lon is None:
			continue

		depth = _to_float(props.get("depth"))
		if depth is None and len(coords) >= 3:
			raw_z = _to_float(coords[2])
			depth = abs(raw_z) if raw_z is not None else None

		dt_utc = _parse_iso_utc(props.get("time"))
		ev_id = str(
			props.get("unid")
			or props.get("source_id")
			or feat.get("id")
			or f"emsc_{int(_utc_to_epoch_seconds(dt_utc))}"
		).strip()
		place = str(props.get("flynn_region") or props.get("place") or "").strip() or f"{lat:.2f}, {lon:.2f}"
		src_id = str(props.get("source_id") or ev_id)
		url = (
			f"https://www.seismicportal.eu/eventdetails.html?unid={urllib.parse.quote(ev_id)}"
			if ev_id
			else ""
		)

		ev = EarthquakeEvent(
			event_id=f"emsc:{src_id}" if ":" not in ev_id and not ev_id.startswith("20") else ev_id,
			source="EMSC",
			magnitude=round(mag, 2),
			mag_type=str(props.get("magtype") or "M").strip() or "M",
			place=place.title() if place.isupper() else place,
			latitude=round(lat, 4),
			longitude=round(lon, 4),
			depth_km=round(abs(depth), 1) if depth is not None else None,
			time_utc=dt_utc,
			time_iso=dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
			tsunami=False,
			mmi=None,
			felt=_to_int(props.get("felt")),
			url=url,
		)
		_attach_relative_geometry(ev, ref_lat, ref_lon)
		out.append(ev)

	return out


def _copy_event(ev: EarthquakeEvent) -> EarthquakeEvent:
	return EarthquakeEvent(
		event_id=ev.event_id,
		source=ev.source,
		magnitude=ev.magnitude,
		mag_type=ev.mag_type,
		place=ev.place,
		latitude=ev.latitude,
		longitude=ev.longitude,
		depth_km=ev.depth_km,
		time_utc=ev.time_utc,
		time_iso=ev.time_iso,
		tsunami=ev.tsunami,
		pager_alert=ev.pager_alert,
		mmi=ev.mmi,
		felt=ev.felt,
		url=ev.url,
		distance_km=ev.distance_km,
		bearing_deg=ev.bearing_deg,
		direction_ar=ev.direction_ar,
		direction_en=ev.direction_en,
	)


def deduplicate_earthquakes(
	events: Sequence[EarthquakeEvent],
	max_time_diff_sec: float = 120.0,
	max_dist_km: float = 50.0,
	max_mag_diff: float = 0.5,
) -> List[EarthquakeEvent]:
	"""Merges duplicate detections across USGS and EMSC, preferring USGS tsunami/MMI metadata."""
	if not events:
		return []

	# Sort USGS first so primary entries keep USGS event_id, tsunami, and MMI metadata
	ordered = sorted(
		(_copy_event(e) for e in events),
		key=lambda e: (0 if "USGS" in e.source else 1, -_utc_to_epoch_seconds(e.time_utc), -e.magnitude),
	)
	merged: List[EarthquakeEvent] = []

	for cand in ordered:
		matched_primary: Optional[EarthquakeEvent] = None
		for existing in merged:
			dt_sec = abs((cand.time_utc - existing.time_utc).total_seconds())
			if dt_sec > max_time_diff_sec:
				continue
			if abs(cand.magnitude - existing.magnitude) > max_mag_diff:
				continue
			dist = haversine_km(cand.latitude, cand.longitude, existing.latitude, existing.longitude)
			if dist <= max_dist_km:
				matched_primary = existing
				break

		if matched_primary is None:
			merged.append(cand)
			continue

		# Merge complementary fields across sources without creating a duplicate row
		if cand.source != matched_primary.source and "USGS+EMSC" not in matched_primary.source:
			matched_primary.source = "USGS+EMSC"
		if cand.tsunami and not matched_primary.tsunami:
			matched_primary.tsunami = True
		if matched_primary.mmi is None and cand.mmi is not None:
			matched_primary.mmi = cand.mmi
		if matched_primary.felt is None and cand.felt is not None:
			matched_primary.felt = cand.felt
		if matched_primary.depth_km is None and cand.depth_km is not None:
			matched_primary.depth_km = cand.depth_km

	merged.sort(key=lambda e: e.time_utc, reverse=True)
	return merged


class EarthquakeClient:
	"""Zero-dependency HTTP JSON client for USGS and EMSC earthquake feeds."""

	def __init__(
		self,
		timeout: float = DEFAULT_EARTHQUAKE_TIMEOUT,
		ttl_seconds: float = SEISMIC_CACHE_TTL_SECONDS,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
		clock: Callable[[], float] = time.monotonic,
	) -> None:
		self.timeout = float(timeout)
		self._ttl = float(ttl_seconds)
		self._urlopen = urlopen_fn
		self._clock = clock
		self._lock = threading.Lock()
		self._cache: Dict[Tuple[Any, ...], Tuple[float, EarthquakeReport]] = {}

	def clear_cache(self) -> None:
		with self._lock:
			self._cache.clear()

	def _cache_get(self, key: Tuple[Any, ...]) -> Optional[EarthquakeReport]:
		now = self._clock()
		with self._lock:
			entry = self._cache.get(key)
			if entry is None:
				return None
			exp, val = entry
			if now >= exp:
				del self._cache[key]
				return None
			return val

	def _cache_set(self, key: Tuple[Any, ...], val: EarthquakeReport) -> None:
		with self._lock:
			self._cache[key] = (self._clock() + self._ttl, val)

	def _fetch_json(
		self,
		base_url: str,
		params: Dict[str, Any],
		timeout_override: Optional[float] = None,
	) -> Dict[str, Any]:
		qs = urllib.parse.urlencode(params)
		url = f"{base_url}?{qs}"
		eff_timeout = float(timeout_override) if timeout_override is not None else self.timeout
		req = urllib.request.Request(
			url,
			headers={
				"User-Agent": USER_AGENT,
				"Accept": "application/json",
			},
			method="GET",
		)

		def _read_http_err_detail(err: urllib.error.HTTPError) -> str:
			try:
				txt_err = err.read().decode("utf-8", errors="replace").strip()
				return txt_err[:180].replace("\n", " ") if txt_err else ""
			except Exception:
				return ""
			finally:
				try:
					err.close()
				except Exception:
					pass

		try:
			with self._urlopen(req, timeout=eff_timeout, context=ssl.create_default_context()) as resp:
				status = getattr(resp, "status", None)
				if status == 204:
					return {"features": []}
				raw_bytes = resp.read()
		except TypeError:
			# Support injected test callables accepting `(req, timeout=...)` without `context`
			try:
				with self._urlopen(req, timeout=eff_timeout) as resp:
					status = getattr(resp, "status", None)
					if status == 204:
						return {"features": []}
					raw_bytes = resp.read()
			except urllib.error.HTTPError as exc:
				if exc.code == 204:
					return {"features": []}
				detail = _read_http_err_detail(exc)
				msg = f"HTTP {exc.code}: {exc.reason}" + (f" ({detail})" if detail else "")
				raise EarthquakeApiError(msg, kind="http", status_code=exc.code) from exc
			except (socket.timeout, TimeoutError) as exc:
				raise EarthquakeApiError(f"Request timed out: {exc}", kind="timeout") from exc
			except urllib.error.URLError as exc:
				if isinstance(exc.reason, (socket.timeout, TimeoutError)):
					raise EarthquakeApiError(f"Request timed out: {exc.reason}", kind="timeout") from exc
				raise EarthquakeApiError(f"Network error: {exc.reason}", kind="network") from exc
			except OSError as exc:
				raise EarthquakeApiError(f"Network error: {exc}", kind="network") from exc
		except urllib.error.HTTPError as exc:
			if exc.code == 204:
				return {"features": []}
			detail = _read_http_err_detail(exc)
			msg = f"HTTP {exc.code}: {exc.reason}" + (f" ({detail})" if detail else "")
			raise EarthquakeApiError(msg, kind="http", status_code=exc.code) from exc
		except (socket.timeout, TimeoutError) as exc:
			raise EarthquakeApiError(f"Request timed out: {exc}", kind="timeout") from exc
		except urllib.error.URLError as exc:
			if isinstance(exc.reason, (socket.timeout, TimeoutError)):
				raise EarthquakeApiError(f"Request timed out: {exc.reason}", kind="timeout") from exc
			raise EarthquakeApiError(f"Network error: {exc.reason}", kind="network") from exc
		except OSError as exc:
			raise EarthquakeApiError(f"Network error: {exc}", kind="network") from exc

		txt = raw_bytes.decode("utf-8", errors="replace").strip() if isinstance(raw_bytes, bytes) else str(raw_bytes or "").strip()
		if not txt:
			return {"features": []}
		try:
			parsed = json.loads(txt)
		except Exception as exc:
			raise EarthquakeApiError(f"Invalid seismic JSON: {exc}", kind="parse") from exc
		if not isinstance(parsed, dict):
			return {"features": []}
		return parsed

	def _query_usgs(
		self,
		start_iso: str,
		end_iso: Optional[str],
		min_magnitude: float,
		limit: int,
		latitude: Optional[float] = None,
		longitude: Optional[float] = None,
		radius_km: Optional[float] = None,
		orderby: str = "time",
		timeout_override: Optional[float] = None,
	) -> List[EarthquakeEvent]:
		params: Dict[str, Any] = {
			"format": "geojson",
			"eventtype": "earthquake",
			"orderby": orderby,
			"starttime": start_iso,
			"minmagnitude": round(float(min_magnitude), 2),
			"limit": max(1, min(int(limit), 200)),
		}
		if end_iso:
			params["endtime"] = end_iso
		if latitude is not None and longitude is not None and radius_km is not None:
			params["latitude"] = round(float(latitude), 4)
			params["longitude"] = round(float(longitude), 4)
			params["maxradiuskm"] = round(max(10.0, float(radius_km)), 1)
		payload = self._fetch_json(USGS_API_URL, params, timeout_override=timeout_override)
		return parse_usgs_geojson(payload, ref_lat=latitude, ref_lon=longitude)

	def _query_emsc(
		self,
		start_iso: str,
		end_iso: str,
		min_magnitude: float,
		limit: int,
		latitude: Optional[float] = None,
		longitude: Optional[float] = None,
		radius_km: Optional[float] = None,
	) -> List[EarthquakeEvent]:
		params: Dict[str, Any] = {
			"format": "json",
			"start": start_iso,
			"end": end_iso,
			"minmag": round(float(min_magnitude), 2),
			"limit": max(1, min(int(limit), 200)),
		}
		if latitude is not None and longitude is not None and radius_km is not None:
			params["lat"] = round(float(latitude), 4)
			params["lon"] = round(float(longitude), 4)
			params["maxradius"] = round(max(0.1, float(radius_km) / _KM_PER_DEG), 4)
		payload = self._fetch_json(EMSC_API_URL, params)
		return parse_emsc_geojson(payload, ref_lat=latitude, ref_lon=longitude)

	def _query_combined(
		self,
		source_mode: str,
		start_iso: str,
		end_iso: str,
		min_magnitude: float,
		limit: int,
		latitude: Optional[float] = None,
		longitude: Optional[float] = None,
		radius_km: Optional[float] = None,
		orderby: str = "time",
	) -> Tuple[List[EarthquakeEvent], List[str]]:
		mode_norm = (source_mode or "both").strip().lower()
		if mode_norm not in VALID_EARTHQUAKE_SOURCES:
			mode_norm = "both"

		raw_events: List[EarthquakeEvent] = []
		errors: List[Tuple[str, EarthquakeApiError]] = []
		notes: List[str] = []

		if mode_norm in ("both", "usgs"):
			try:
				raw_events.extend(
					self._query_usgs(
						start_iso=start_iso,
						end_iso=end_iso,
						min_magnitude=min_magnitude,
						limit=limit,
						latitude=latitude,
						longitude=longitude,
						radius_km=radius_km,
						orderby=orderby,
					)
				)
			except EarthquakeApiError as exc:
				errors.append(("USGS", exc))
				notes.append(f"USGS unavailable ({exc})")

		if mode_norm in ("both", "emsc"):
			try:
				raw_events.extend(
					self._query_emsc(
						start_iso=start_iso,
						end_iso=end_iso,
						min_magnitude=min_magnitude,
						limit=limit,
						latitude=latitude,
						longitude=longitude,
						radius_km=radius_km,
					)
				)
			except EarthquakeApiError as exc:
				errors.append(("EMSC", exc))
				notes.append(f"EMSC unavailable ({exc})")

		expected_count = 2 if mode_norm == "both" else 1
		if len(errors) >= expected_count:
			raise errors[0][1]

		events = deduplicate_earthquakes(raw_events)
		if orderby == "magnitude":
			events.sort(key=lambda e: (-e.magnitude, -_utc_to_epoch_seconds(e.time_utc)))
		return events[:limit], notes

	def fetch_nearby(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		radius_km: float = 500.0,
		min_magnitude: float = 2.0,
		days: int = 7,
		source_mode: str = "both",
		limit: int = 50,
		timezone_name: str = "UTC",
		utc_offset_seconds: Optional[int] = None,
		force_refresh: bool = False,
	) -> EarthquakeReport:
		mode_key = "nearby_30d" if int(days) >= 20 else "nearby_7d"
		cache_key = (mode_key, round(latitude, 3), round(longitude, 3), round(radius_km, 1), round(min_magnitude, 1), int(days), source_mode)
		if not force_refresh:
			cached = self._cache_get(cache_key)
			if cached is not None:
				return cached

		now_utc = datetime.now(dt_timezone.utc)
		start_utc = now_utc - timedelta(days=max(1, int(days)))
		events, notes = self._query_combined(
			source_mode=source_mode,
			start_iso=start_utc.strftime("%Y-%m-%dT%H:%M:%S"),
			end_iso=now_utc.strftime("%Y-%m-%dT%H:%M:%S"),
			min_magnitude=min_magnitude,
			limit=limit,
			latitude=latitude,
			longitude=longitude,
			radius_km=radius_km,
			orderby="time",
		)
		rep = EarthquakeReport(
			mode=mode_key,
			location_name=location_name,
			latitude=float(latitude),
			longitude=float(longitude),
			radius_km=float(radius_km),
			min_magnitude=float(min_magnitude),
			source_mode=source_mode,
			events=events,
			fetched_at=now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
			timezone_name=timezone_name,
			utc_offset_seconds=utc_offset_seconds,
			source_notes=notes,
		)
		self._cache_set(cache_key, rep)
		return rep

	def fetch_global_significant(
		self,
		location_name: str = "",
		latitude: float = 0.0,
		longitude: float = 0.0,
		min_magnitude: float = 5.0,
		days: int = 7,
		source_mode: str = "both",
		limit: int = 50,
		timezone_name: str = "UTC",
		utc_offset_seconds: Optional[int] = None,
		force_refresh: bool = False,
	) -> EarthquakeReport:
		mode_key = "global_24h" if int(days) <= 1 else "global_7d"
		cache_key = (mode_key, round(min_magnitude, 1), int(days), source_mode)
		if not force_refresh:
			cached = self._cache_get(cache_key)
			if cached is not None:
				return cached

		now_utc = datetime.now(dt_timezone.utc)
		start_utc = now_utc - timedelta(days=max(1, int(days)))
		events, notes = self._query_combined(
			source_mode=source_mode,
			start_iso=start_utc.strftime("%Y-%m-%dT%H:%M:%S"),
			end_iso=now_utc.strftime("%Y-%m-%dT%H:%M:%S"),
			min_magnitude=min_magnitude,
			limit=limit,
			latitude=None,
			longitude=None,
			radius_km=None,
			orderby="time",
		)
		if latitude != 0.0 or longitude != 0.0:
			for ev in events:
				_attach_relative_geometry(ev, latitude, longitude)

		rep = EarthquakeReport(
			mode=mode_key,
			location_name=location_name or "Global",
			latitude=float(latitude),
			longitude=float(longitude),
			radius_km=0.0,
			min_magnitude=float(min_magnitude),
			source_mode=source_mode,
			events=events,
			fetched_at=now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
			timezone_name=timezone_name,
			utc_offset_seconds=utc_offset_seconds,
			source_notes=notes,
		)
		self._cache_set(cache_key, rep)
		return rep

	def fetch_historical_archive(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		radius_km: float = 500.0,
		min_magnitude: float = 5.0,
		start_date: str = "1900-01-01",
		limit: int = 30,
		timezone_name: str = "UTC",
		utc_offset_seconds: Optional[int] = None,
		force_refresh: bool = False,
	) -> EarthquakeReport:
		cache_key = ("historical", round(latitude, 3), round(longitude, 3), round(radius_km, 1), round(min_magnitude, 1), start_date)
		if not force_refresh:
			cached = self._cache_get(cache_key)
			if cached is not None:
				return cached

		now_utc = datetime.now(dt_timezone.utc)
		# USGS COMCAT archive holds global historical seismicity back to 1900-01-01;
		# retry with higher magnitude thresholds if a dense seismic zone hits HTTP 400 / timeout.
		mag_candidates: List[float] = [float(min_magnitude)]
		for fallback_mag in (5.5, 6.0):
			if fallback_mag > float(min_magnitude) and fallback_mag not in mag_candidates:
				mag_candidates.append(fallback_mag)

		events: List[EarthquakeEvent] = []
		used_mag = float(min_magnitude)
		notes: List[str] = []
		last_exc: Optional[EarthquakeApiError] = None
		for mag_try in mag_candidates:
			try:
				events = self._query_usgs(
					start_iso=start_date,
					end_iso=None,
					min_magnitude=mag_try,
					limit=limit,
					latitude=latitude,
					longitude=longitude,
					radius_km=radius_km,
					orderby="magnitude",
					timeout_override=max(self.timeout, 35.0),
				)
				used_mag = mag_try
				if mag_try > float(min_magnitude):
					notes.append(f"Adjusted historical magnitude filter to M {mag_try:.1f}+ for USGS server limits")
				last_exc = None
				break
			except EarthquakeApiError as exc:
				last_exc = exc
				if exc.kind not in ("http", "timeout"):
					raise

		if last_exc is not None:
			raise last_exc

		events.sort(key=lambda e: (-e.magnitude, -_utc_to_epoch_seconds(e.time_utc)))
		rep = EarthquakeReport(
			mode="historical",
			location_name=location_name,
			latitude=float(latitude),
			longitude=float(longitude),
			radius_km=float(radius_km),
			min_magnitude=used_mag,
			source_mode="usgs",
			events=events,
			fetched_at=now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
			timezone_name=timezone_name,
			utc_offset_seconds=utc_offset_seconds,
			source_notes=notes,
		)
		self._cache_set(cache_key, rep)
		return rep

	def fetch_recent_for_alerts(
		self,
		latitude: Optional[float],
		longitude: Optional[float],
		radius_km: float = 500.0,
		min_nearby_mag: float = 3.5,
		check_nearby: bool = True,
		check_global: bool = True,
		global_min_mag: float = 6.5,
		source_mode: str = "both",
		lookback_hours: float = 2.0,
	) -> Tuple[List[EarthquakeEvent], List[EarthquakeEvent]]:
		"""Lightweight 2-hour lookback returning `(nearby_events, major_or_tsunami_global_events)`."""
		now_utc = datetime.now(dt_timezone.utc)
		start_utc = now_utc - timedelta(hours=max(0.5, float(lookback_hours)))
		start_iso = start_utc.strftime("%Y-%m-%dT%H:%M:%S")
		end_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%S")

		nearby_out: List[EarthquakeEvent] = []
		global_out: List[EarthquakeEvent] = []

		if check_nearby and latitude is not None and longitude is not None:
			nearby_out, _notes = self._query_combined(
				source_mode=source_mode,
				start_iso=start_iso,
				end_iso=end_iso,
				min_magnitude=min_nearby_mag,
				limit=25,
				latitude=latitude,
				longitude=longitude,
				radius_km=radius_km,
				orderby="time",
			)

		if check_global:
			# Query USGS >= 5.5 globally so Tsunami advisories on 6.0-6.4 quakes are still caught
			probe_mag = min(5.5, float(global_min_mag))
			raw_glob, _notes_g = self._query_combined(
				source_mode="usgs" if source_mode in ("both", "usgs") else source_mode,
				start_iso=start_iso,
				end_iso=end_iso,
				min_magnitude=probe_mag,
				limit=25,
				latitude=None,
				longitude=None,
				radius_km=None,
				orderby="time",
			)
			for ev in raw_glob:
				if ev.magnitude >= float(global_min_mag) or ev.tsunami:
					global_out.append(ev)

		return nearby_out, global_out


def _mode_title(mode: str, location_name: str, radius_km: float, lang: str) -> str:
	r_int = int(round(radius_km))
	if lang == "ar":
		mapping = {
			"nearby_7d": f"الزلازل القريبة من {location_name} (آخر 7 أيام — نطاق {r_int} كم)",
			"nearby_30d": f"الزلازل القريبة من {location_name} (آخر 30 يومًا — نطاق {r_int} كم)",
			"global_24h": "أبرز الزلازل العالمية (آخر 24 ساعة — قوة 5.0 فأعلى)",
			"global_7d": "أبرز الزلازل العالمية (آخر 7 أيام — قوة 5.0 فأعلى)",
			"historical": f"الأرشيف الزلزالي التاريخي لمحيط {location_name} منذ عام 1900 (قوة 5.0 فأعلى)",
		}
		return mapping.get(mode, f"تقرير رصد الزلازل — {location_name}")
	mapping_en = {
		"nearby_7d": f"Nearby Earthquakes around {location_name} (Last 7 Days — {r_int} km)",
		"nearby_30d": f"Nearby Earthquakes around {location_name} (Last 30 Days — {r_int} km)",
		"global_24h": "Major Global Earthquakes (Last 24 Hours — M >= 5.0)",
		"global_7d": "Major Global Earthquakes (Last 7 Days — M >= 5.0)",
		"historical": f"Historical Earthquake Archive near {location_name} Since 1900 (M >= 5.0)",
	}
	return mapping_en.get(mode, f"Earthquake Report — {location_name}")


def _describe_event_sentence(ev: EarthquakeEvent, lang: str) -> str:
	if lang == "ar":
		dist_part = (
			f"على بُعد {ev.distance_km:.0f} كم باتجاه {ev.direction_ar} من مدينتك"
			if ev.distance_km is not None and ev.direction_ar
			else f"في {ev.place}"
		)
		depth_part = f"وبعمق {ev.depth_km:.1f} كم" if ev.depth_km is not None else "بعمق غير محدد"
		tsunami_part = " — مع تحذير تسونامي!" if ev.tsunami else ""
		return f"زلزال بقوة {ev.magnitude:.1f} ريختر، {dist_part} ({ev.place})، {depth_part}{tsunami_part}."
	dist_part_en = (
		f"{ev.distance_km:.0f} km {ev.direction_en} of your location"
		if ev.distance_km is not None and ev.direction_en
		else f"near {ev.place}"
	)
	depth_part_en = f"depth {ev.depth_km:.1f} km" if ev.depth_km is not None else "depth unknown"
	tsunami_part_en = " — TSUNAMI WARNING!" if ev.tsunami else ""
	return f"Magnitude {ev.magnitude:.1f} earthquake, {dist_part_en} ({ev.place}), {depth_part_en}{tsunami_part_en}."


def format_earthquake_spoken_summary(
	report: EarthquakeReport,
	lang_preference: str = "auto",
) -> str:
	"""Concise spoken summary for NVDA announcement."""
	_tr, lang = get_translator(lang_preference)
	events = report.events
	if not events:
		if report.mode.startswith("nearby"):
			r_int = int(round(report.radius_km))
			return (
				f"لم تُرصد أي هزات أرضية مسجّلة بقوة {report.min_magnitude:.1f} فأعلى ضمن نطاق {r_int} كيلومترًا حول {report.location_name}."
				if lang == "ar"
				else f"No earthquakes M {report.min_magnitude:.1f}+ were recorded within {r_int} km of {report.location_name}."
			)
		return (
			"لم تُرصد هزات أرضية مسجّلة ضمن المعايير المحددة."
			if lang == "ar"
			else "No earthquakes recorded matching the selected criteria."
		)

	strongest = max(events, key=lambda e: e.magnitude)
	latest = max(events, key=lambda e: e.time_utc)
	tsunami_cnt = sum(1 for e in events if e.tsunami)

	if lang == "ar":
		tsunami_note = f" تحذير: يوجد {tsunami_cnt} حدث يتضمن إنذار تسونامي!" if tsunami_cnt else ""
		if report.mode == "historical":
			return (
				f"يضم الأرشيف التاريخي {len(events)} زلزالًا قويًا. أعنفها: {_describe_event_sentence(strongest, 'ar')}{tsunami_note}"
			)
		lead = strongest if report.mode.startswith("global") else latest
		return (
			f"تم رصد {len(events)} زلزالًا. أحدثها أو أبرزها: {_describe_event_sentence(lead, 'ar')}{tsunami_note}"
		)

	tsunami_en = f" Warning: {tsunami_cnt} event carries a tsunami flag!" if tsunami_cnt else ""
	if report.mode == "historical":
		return f"Historical archive lists {len(events)} major earthquakes. Strongest: {_describe_event_sentence(strongest, 'en')}{tsunami_en}"
	lead_en = strongest if report.mode.startswith("global") else latest
	return f"Detected {len(events)} earthquakes. Highlight: {_describe_event_sentence(lead_en, 'en')}{tsunami_en}"


def describe_pager_alert(level: str, lang: str = "ar") -> str:
	lvl = (level or "").strip().lower()
	mapping = {
		"green": ("أخضر (تأثير محدود)", "Green (Low impact)"),
		"yellow": ("أصفر (تأثير محلي محتمل)", "Yellow (Localized impact)"),
		"orange": ("برتقالي (تأثير متوسط إلى كبير)", "Orange (Significant impact)"),
		"red": ("أحمر (تأثير واسع وخطير)", "Red (Severe/widespread impact)"),
	}
	pair = mapping.get(lvl)
	if pair is None:
		return ""
	return pair[0] if lang == "ar" else pair[1]


def detect_seismic_swarms(
	events: Sequence[EarthquakeEvent],
	min_count: int = 4,
	window_hours: float = 24.0,
	max_radius_km: float = 50.0,
) -> List[SeismicSwarm]:
	"""Detects clusters where `>= min_count` earthquakes occur within `window_hours` and `<= max_radius_km`."""
	if len(events) < max(2, int(min_count)):
		return []
	ordered = sorted(events, key=lambda e: e.time_utc, reverse=True)
	used_ids: set[str] = set()
	swarms: List[SeismicSwarm] = []
	win_sec = float(window_hours) * 3600.0
	rad = float(max_radius_km)

	for anchor in ordered:
		if anchor.event_id in used_ids:
			continue
		cluster: List[EarthquakeEvent] = []
		anchor_ts = _utc_to_epoch_seconds(anchor.time_utc)
		for cand in ordered:
			if cand.event_id in used_ids:
				continue
			dt_sec = abs(anchor_ts - _utc_to_epoch_seconds(cand.time_utc))
			if dt_sec > win_sec:
				continue
			if haversine_km(anchor.latitude, anchor.longitude, cand.latitude, cand.longitude) <= rad:
				cluster.append(cand)
		if len(cluster) >= int(min_count):
			for ev in cluster:
				used_ids.add(ev.event_id)
			max_ev = max(cluster, key=lambda e: e.magnitude)
			avg_lat = sum(e.latitude for e in cluster) / len(cluster)
			avg_lon = sum(e.longitude for e in cluster) / len(cluster)
			swarms.append(
				SeismicSwarm(
					count=len(cluster),
					max_magnitude=max_ev.magnitude,
					center_lat=round(avg_lat, 3),
					center_lon=round(avg_lon, 3),
					radius_km=rad,
					window_hours=float(window_hours),
					place_label=max_ev.place,
					latest_time_iso=cluster[0].time_iso,
					event_ids=[e.event_id for e in cluster],
				)
			)
	return swarms


def format_earthquake_text(
	report: EarthquakeReport,
	lang_preference: str = "auto",
) -> str:
	_tr, lang = get_translator(lang_preference)
	title = _mode_title(report.mode, report.location_name, report.radius_km, lang)
	lines: List[str] = [f"=== {title} ===", format_earthquake_spoken_summary(report, lang_preference), ""]
	swarms = detect_seismic_swarms(report.events) if report.mode.startswith("nearby") else []
	for sw in swarms:
		if lang == "ar":
			lines.append(
				f"تنبيه نشاط سرب زلزالي ملحوظ: رُصدت {sw.count} هزات خلال {int(sw.window_hours)} ساعة ضمن نطاق {int(sw.radius_km)} كم قرب {sw.place_label} (أقواها M{sw.max_magnitude:.1f})."
			)
		else:
			lines.append(
				f"Notable Seismic Swarm Activity: {sw.count} earthquakes detected within {int(sw.window_hours)}h and {int(sw.radius_km)} km near {sw.place_label} (max M{sw.max_magnitude:.1f})."
			)
	if swarms:
		lines.append("")
	if report.source_notes:
		lines.append(("ملاحظة المصادر: " if lang == "ar" else "Source note: ") + "; ".join(report.source_notes))
		lines.append("")

	for ev in report.events:
		t_str = _format_event_display_time(ev.time_utc, report.utc_offset_seconds)
		dist_txt = (
			f" | {ev.distance_km:.0f} {'كم' if lang == 'ar' else 'km'} {ev.direction_ar if lang == 'ar' else ev.direction_en}"
			if ev.distance_km is not None
			else ""
		)
		depth_txt = f"{ev.depth_km:.1f} {'كم' if lang == 'ar' else 'km'}" if ev.depth_km is not None else ("غير متاح" if lang == "ar" else "N/A")
		ts_flag = (" [تحذير تسونامي]" if lang == "ar" else " [TSUNAMI]") if ev.tsunami else ""
		pager_lbl = describe_pager_alert(ev.pager_alert, lang)
		pager_flag = f" [PAGER: {pager_lbl}]" if pager_lbl else ""
		lines.append(
			f"* M{ev.magnitude:.1f} ({ev.mag_type}) — {ev.place}{dist_txt} | "
			f"{'العمق' if lang == 'ar' else 'Depth'}: {depth_txt} | {t_str} | {ev.source}{ts_flag}{pager_flag}"
		)
	return "\n".join(lines).strip()


def format_earthquake_html(
	report: EarthquakeReport,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	title = _mode_title(report.mode, report.location_name, report.radius_km, lang)
	plain = format_earthquake_text(report, lang_preference)
	spoken = format_earthquake_spoken_summary(report, lang_preference)

	parts: List[str] = [
		f"<h1>{e(title)}</h1>",
		f"<p><strong>{e(spoken)}</strong></p>",
		_build_copy_script_and_button(plain, tr),
	]

	if report.source_notes:
		note_lbl = "تنبيه جزئي للمصادر:" if lang == "ar" else "Source notice:"
		parts.append(f"<p><em>{e(note_lbl)} {e('; '.join(report.source_notes))}</em></p>")

	if not report.events:
		parts.append("</body></html>")
		return (
			f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
			f"<title>{e(title)}</title></head><body>{''.join(parts)}"
		)

	tsunami_events = [ev for ev in report.events if ev.tsunami]
	if tsunami_events:
		ts_head = "تنبيه تسونامي فعّال" if lang == "ar" else "Active Tsunami Flag"
		parts.append(f"<h2>{e(ts_head)}</h2><ul>")
		for tev in tsunami_events:
			parts.append(f"<li><strong>{e(_describe_event_sentence(tev, lang))}</strong></li>")
		parts.append("</ul>")

	swarms = detect_seismic_swarms(report.events) if report.mode.startswith("nearby") else []
	if swarms:
		sw_head = "تنبيه نشاط سرب زلزالي ملحوظ" if lang == "ar" else "Notable Seismic Swarm Activity"
		parts.append(f"<h2 role=\"alert\">{e(sw_head)}</h2><ul>")
		for sw in swarms:
			if lang == "ar":
				sw_txt = f"رُصدت {sw.count} هزات خلال {int(sw.window_hours)} ساعة ضمن نطاق {int(sw.radius_km)} كم قرب {sw.place_label} (أقواها M{sw.max_magnitude:.1f})."
			else:
				sw_txt = f"{sw.count} earthquakes clustered within {int(sw.window_hours)}h and {int(sw.radius_km)} km near {sw.place_label} (max M{sw.max_magnitude:.1f})."
			parts.append(f"<li><strong>{e(sw_txt)}</strong></li>")
		parts.append("</ul>")

	rows: List[str] = []
	for ev in report.events:
		t_str = _format_event_display_time(ev.time_utc, report.utc_offset_seconds)
		if ev.distance_km is not None:
			dir_lbl = ev.direction_ar if lang == "ar" else ev.direction_en
			dist_cell = (
				f"{ev.distance_km:.1f} {'كم' if lang == 'ar' else 'km'} ({dir_lbl})"
				if dir_lbl
				else f"{ev.distance_km:.1f}"
			)
		else:
			dist_cell = f"{ev.latitude:.2f}, {ev.longitude:.2f}"
		depth_cell = f"{ev.depth_km:.1f} {'كم' if lang == 'ar' else 'km'}" if ev.depth_km is not None else ("غير متاح" if lang == "ar" else "N/A")

		extra_items: List[str] = []
		if ev.tsunami:
			extra_items.append("تحذير تسونامي" if lang == "ar" else "Tsunami Flag")
		pager_lbl = describe_pager_alert(ev.pager_alert, lang)
		if pager_lbl:
			extra_items.append(f"PAGER: {pager_lbl}")
		if ev.mmi is not None:
			extra_items.append(f"MMI {ev.mmi:.1f}")
		if ev.felt is not None and ev.felt > 0:
			extra_items.append(f"{'بلاغات الشعور' if lang == 'ar' else 'Felt'}: {ev.felt}")
		extra_cell = " | ".join(extra_items) if extra_items else ("—" if lang == "ar" else "-")

		rows.append(
			"<tr>"
			f"<th scope=\"row\">{ev.magnitude:.1f} {e(ev.mag_type)}</th>"
			f"<td>{e(ev.place)}</td>"
			f"<td>{e(dist_cell)}</td>"
			f"<td>{e(depth_cell)}</td>"
			f"<td>{e(t_str)}</td>"
			f"<td>{e(extra_cell)}</td>"
			f"<td>{e(ev.source)}</td>"
			"</tr>"
		)

	headers = (
		("القوة", "المنطقة", "البُعد والاتجاه", "العمق", "التوقيت", "الشدة والتسونامي", "المصدر")
		if lang == "ar"
		else ("Magnitude", "Location", "Distance & Direction", "Depth", "Time", "MMI / Felt / Tsunami", "Source")
	)
	th_html = "".join(f"<th scope=\"col\">{e(h)}</th>" for h in headers)
	parts.append(
		f"<table border=\"1\"><caption>{e(title)}</caption>"
		f"<thead><tr>{th_html}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
	)

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>{''.join(parts)}</body></html>"
	)


def detect_earthquake_query_intent(question: str) -> bool:
	"""Returns True when a user Q&A question asks about earthquakes, tremors, or tsunami risks."""
	return bool(_EARTHQUAKE_INTENT_RE.search((question or "").strip()))
