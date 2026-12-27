# -*- coding: utf-8 -*-
"""Global Natural Disasters Monitor (`disasters_monitor.py`): NASA EONET v3 + GDACS RSS XML.

Free, zero API keys, zero external dependencies (`urllib.request`, `json`, `xml.etree.ElementTree`).
Tracks open cyclones/severe storms, volcanoes, wildfires, floods, and droughts, computes Haversine
distance & compass bearing from the active location, and splits into Nearby (<=1500 km) & Global.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import html
import json
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.request
import xml.etree.ElementTree as ET

from .addon_meta import ADDON_VERSION
from .earthquakes import bearing_to_compass_pair, haversine_km, initial_bearing_deg
from .weather_data import _build_copy_script_and_button, get_translator

NASA_EONET_URL = "https://eonet.gsfc.nasa.gov/api/v3/events?status=open&limit=50"
GDACS_RSS_URL = "https://www.gdacs.org/xml/rss.xml"
USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"
DEFAULT_NEARBY_RADIUS_KM = 1500.0

_EONET_ALLOWED_CATS = {
	"severestorms": ("cyclone", "عاصفة شديدة / إعصار", "Severe Storm / Cyclone"),
	"volcanoes": ("volcano", "بركان نشط", "Active Volcano"),
	"wildfires": ("wildfire", "حريق غابات", "Wildfire"),
	"floods": ("flood", "فيضان", "Flood"),
	"drought": ("drought", "جفاف", "Drought"),
}

_GDACS_TYPE_MAP = {
	"TC": ("cyclone", "إعصار مداري", "Tropical Cyclone"),
	"VO": ("volcano", "بركان", "Volcano"),
	"FL": ("flood", "فيضان", "Flood"),
	"DR": ("drought", "جفاف", "Drought"),
	"WF": ("wildfire", "حريق غابات", "Wildfire"),
	"EQ": ("earthquake", "زلزال", "Earthquake"),
}

_ALERT_RANK = {"red": 3, "orange": 2, "green": 1, "": 0}


class DisastersApiError(Exception):
	"""Raised when both NASA EONET and GDACS fail."""


@dataclass
class DisasterEvent:
	event_id: str
	source: str  # "NASA EONET" | "GDACS"
	category: str  # "cyclone" | "volcano" | "wildfire" | "flood" | "drought" | "earthquake" | "other"
	category_ar: str
	category_en: str
	title: str
	alert_level: str = ""  # "red" | "orange" | "green" | ""
	latitude: Optional[float] = None
	longitude: Optional[float] = None
	date_iso: str = ""
	link: str = ""
	distance_km: Optional[float] = None
	direction_ar: str = ""
	direction_en: str = ""


@dataclass
class DisastersReport:
	location_name: str
	latitude: float
	longitude: float
	nearby_radius_km: float = DEFAULT_NEARBY_RADIUS_KM
	nearby_events: List[DisasterEvent] = field(default_factory=list)
	global_events: List[DisasterEvent] = field(default_factory=list)
	source_notes: List[str] = field(default_factory=list)


def describe_alert_level(level: str, lang: str = "ar") -> str:
	lvl = (level or "").strip().lower()
	mapping = {
		"red": ("إنذار أحمر (خطير جدًا)", "Red Alert (Severe)"),
		"orange": ("إنذار برتقالي (متوسط/مرتفع)", "Orange Alert (Moderate/High)"),
		"green": ("إنذار أخضر (منخفض)", "Green Alert (Low)"),
	}
	pair = mapping.get(lvl)
	if pair is None:
		return ""
	return pair[0] if lang == "ar" else pair[1]


def _extract_eonet_coords(geom: Dict[str, Any]) -> Tuple[Optional[float], Optional[float]]:
	coords = geom.get("coordinates")
	gtype = str(geom.get("type") or "").lower()
	if gtype == "point" and isinstance(coords, list) and len(coords) >= 2:
		try:
			return float(coords[1]), float(coords[0])
		except (TypeError, ValueError):
			return None, None
	if gtype == "polygon" and isinstance(coords, list) and coords and isinstance(coords[0], list) and coords[0]:
		pts = coords[0]
		lats, lons = [], []
		for pt in pts:
			if isinstance(pt, list) and len(pt) >= 2:
				try:
					lons.append(float(pt[0]))
					lats.append(float(pt[1]))
				except (TypeError, ValueError):
					continue
		if lats and lons:
			return sum(lats) / len(lats), sum(lons) / len(lons)
	return None, None


def _attach_distance(ev: DisasterEvent, ref_lat: float, ref_lon: float) -> None:
	if ev.latitude is not None and ev.longitude is not None:
		ev.distance_km = round(haversine_km(ref_lat, ref_lon, ev.latitude, ev.longitude), 1)
		bearing = initial_bearing_deg(ref_lat, ref_lon, ev.latitude, ev.longitude)
		ev.direction_ar, ev.direction_en = bearing_to_compass_pair(bearing)


def parse_eonet_payload(
	payload: Any,
	ref_lat: float,
	ref_lon: float,
) -> List[DisasterEvent]:
	"""Parses NASA EONET API v3 JSON payload into normalized `DisasterEvent` objects."""
	if not isinstance(payload, dict):
		return []
	raw_events = payload.get("events")
	if not isinstance(raw_events, list):
		return []

	out: List[DisasterEvent] = []
	for item in raw_events:
		if not isinstance(item, dict):
			continue
		cats = item.get("categories") or []
		matched = None
		for c in cats:
			if isinstance(c, dict):
				cid = str(c.get("id") or "").strip().lower()
				if cid in _EONET_ALLOWED_CATS:
					matched = _EONET_ALLOWED_CATS[cid]
					break
		if matched is None:
			continue

		geoms = item.get("geometry") or []
		lat, lon, dt_iso = None, None, ""
		if isinstance(geoms, list) and geoms:
			latest_g = geoms[-1] if isinstance(geoms[-1], dict) else {}
			lat, lon = _extract_eonet_coords(latest_g)
			dt_iso = str(latest_g.get("date") or "").strip()

		ev = DisasterEvent(
			event_id=f"eonet_{item.get('id') or len(out)}",
			source="NASA EONET",
			category=matched[0],
			category_ar=matched[1],
			category_en=matched[2],
			title=str(item.get("title") or "").strip() or matched[2],
			alert_level="",
			latitude=lat,
			longitude=lon,
			date_iso=dt_iso,
			link=str(item.get("link") or "").strip(),
		)
		_attach_distance(ev, ref_lat, ref_lon)
		out.append(ev)
	return out


def _strip_ns(tag: str) -> str:
	return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def parse_gdacs_rss(
	xml_text: str,
	ref_lat: float,
	ref_lon: float,
) -> List[DisasterEvent]:
	"""Safely parses GDACS RSS XML using Python stdlib `xml.etree.ElementTree`."""
	if not (xml_text or "").strip():
		return []
	try:
		root = ET.fromstring(xml_text)
	except Exception:
		return []

	out: List[DisasterEvent] = []
	for item in root.iter():
		if _strip_ns(item.tag) != "item":
			continue
		title = ""
		link = ""
		pub_date = ""
		alert_level = ""
		event_type = ""
		event_id = ""
		lat: Optional[float] = None
		lon: Optional[float] = None

		for child in item:
			name = _strip_ns(child.tag)
			txt = (child.text or "").strip()
			if name == "title":
				title = txt
			elif name == "link":
				link = txt
			elif name == "pubdate":
				pub_date = txt
			elif name == "alertlevel":
				alert_level = txt.lower()
			elif name == "eventtype":
				event_type = txt.upper()
			elif name == "eventid":
				event_id = txt
			elif name == "lat":
				try:
					lat = float(txt)
				except ValueError:
					pass
			elif name in ("long", "lon"):
				try:
					lon = float(txt)
				except ValueError:
					pass
			elif name == "point" and " " in txt and (lat is None or lon is None):
				parts = txt.split()
				if len(parts) >= 2:
					try:
						lat = float(parts[0])
						lon = float(parts[1])
					except ValueError:
						pass

		if not title:
			continue
		cat_key, cat_ar, cat_en = _GDACS_TYPE_MAP.get(
			event_type, ("other", "كارثة طبيعية", "Natural Disaster")
		)
		ev = DisasterEvent(
			event_id=f"gdacs_{event_type}_{event_id or len(out)}",
			source="GDACS",
			category=cat_key,
			category_ar=cat_ar,
			category_en=cat_en,
			title=title,
			alert_level=alert_level if alert_level in ("red", "orange", "green") else "",
			latitude=lat,
			longitude=lon,
			date_iso=pub_date,
			link=link,
		)
		_attach_distance(ev, ref_lat, ref_lon)
		out.append(ev)
	return out


class DisastersClient:
	"""Fetches and merges NASA EONET v3 and GDACS RSS alerts with 10-minute caching."""

	def __init__(
		self,
		timeout: float = 15.0,
		cache_ttl_seconds: float = 600.0,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
	) -> None:
		self._timeout = float(timeout)
		self._ttl = float(cache_ttl_seconds)
		self._urlopen = urlopen_fn
		self._cache: Dict[str, Tuple[float, DisastersReport]] = {}

	def _fetch_text(self, url: str) -> str:
		req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
		with self._urlopen(req, timeout=self._timeout) as resp:
			return resp.read().decode("utf-8", errors="replace")

	def fetch_disasters(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		nearby_radius_km: float = DEFAULT_NEARBY_RADIUS_KM,
		force_refresh: bool = False,
	) -> DisastersReport:
		key = f"{round(latitude, 1)}:{round(longitude, 1)}:{int(nearby_radius_km)}"
		now = time.monotonic()
		if not force_refresh and key in self._cache:
			ts, cached = self._cache[key]
			if now - ts <= self._ttl:
				cached.location_name = location_name
				return cached

		all_events: List[DisasterEvent] = []
		notes: List[str] = []
		eonet_ok = False
		gdacs_ok = False

		try:
			raw_eonet = self._fetch_text(NASA_EONET_URL)
			all_events.extend(parse_eonet_payload(json.loads(raw_eonet), latitude, longitude))
			eonet_ok = True
		except Exception as exc:
			notes.append(f"NASA EONET unavailable: {exc}")

		try:
			raw_gdacs = self._fetch_text(GDACS_RSS_URL)
			all_events.extend(parse_gdacs_rss(raw_gdacs, latitude, longitude))
			gdacs_ok = True
		except Exception as exc:
			notes.append(f"GDACS unavailable: {exc}")

		if not eonet_ok and not gdacs_ok:
			raise DisastersApiError("; ".join(notes) or "Unable to reach NASA EONET or GDACS.")

		nearby = [
			ev for ev in all_events
			if ev.distance_km is not None and ev.distance_km <= float(nearby_radius_km)
		]
		nearby.sort(key=lambda e: (-_ALERT_RANK.get(e.alert_level, 0), e.distance_km or 99999.0))

		nearby_ids = {ev.event_id for ev in nearby}
		glob = [ev for ev in all_events if ev.event_id not in nearby_ids]
		glob.sort(
			key=lambda e: (
				-_ALERT_RANK.get(e.alert_level, 0),
				e.distance_km if e.distance_km is not None else 99999.0,
			)
		)

		report = DisastersReport(
			location_name=location_name,
			latitude=latitude,
			longitude=longitude,
			nearby_radius_km=float(nearby_radius_km),
			nearby_events=nearby[:25],
			global_events=glob[:30],
			source_notes=notes,
		)
		self._cache[key] = (now, report)
		return report


def format_disasters_spoken(report: DisastersReport, lang_preference: str = "auto") -> str:
	_tr, lang = get_translator(lang_preference)
	n_near = len(report.nearby_events)
	red_count = sum(1 for e in (report.nearby_events + report.global_events) if e.alert_level == "red")
	if lang == "ar":
		if n_near:
			top = report.nearby_events[0]
			return (
				f"راصد الكوارث الطبيعية حول {report.location_name}: {n_near} أحداث إقليمية ضمن "
				f"{int(report.nearby_radius_km)} كم، أقربها {top.category_ar}: {top.title} "
				f"على بُعد {top.distance_km:.0f} كم {top.direction_ar}. إنذارات حمراء عالمية: {red_count}."
			)
		return (
			f"لا توجد كوارث طبيعية نشطة ضمن {int(report.nearby_radius_km)} كم من {report.location_name}. "
			f"إجمالي الأحداث العالمية المرصودة: {len(report.global_events)} (إنذارات حمراء: {red_count})."
		)
	if n_near:
		top = report.nearby_events[0]
		return (
			f"Global Disasters Monitor near {report.location_name}: {n_near} regional events within "
			f"{int(report.nearby_radius_km)} km; nearest is {top.category_en}: {top.title} "
			f"({top.distance_km:.0f} km {top.direction_en}). Global Red Alerts: {red_count}."
		)
	return (
		f"No active natural disasters within {int(report.nearby_radius_km)} km of {report.location_name}. "
		f"Global active events tracked: {len(report.global_events)} (Red Alerts: {red_count})."
	)


def format_disasters_text(report: DisastersReport, lang_preference: str = "auto") -> str:
	_tr, lang = get_translator(lang_preference)
	title = (
		f"راصد الكوارث الطبيعية العالمية والأعاصير والبراكين — {report.location_name}"
		if lang == "ar"
		else f"Global Natural Disasters, Cyclones & Volcanoes Monitor — {report.location_name}"
	)
	lines = [f"=== {title} ===", format_disasters_spoken(report, lang_preference), ""]

	def _append_section(hdr: str, items: List[DisasterEvent]) -> None:
		lines.append(f"--- {hdr} ({len(items)}) ---")
		if not items:
			lines.append("لا توجد أحداث مرصودة." if lang == "ar" else "No active events detected.")
			lines.append("")
			return
		for ev in items:
			cat = ev.category_ar if lang == "ar" else ev.category_en
			al = describe_alert_level(ev.alert_level, lang)
			al_str = f" [{al}]" if al else ""
			dist_str = (
				f" | {ev.distance_km:.0f} {'كم' if lang == 'ar' else 'km'} {ev.direction_ar if lang == 'ar' else ev.direction_en}"
				if ev.distance_km is not None
				else ""
			)
			lines.append(f"* {cat}{al_str}: {ev.title}{dist_str} ({ev.source})")
		lines.append("")

	_append_section(
		f"الأحداث الإقليمية القريبة (ضمن {int(report.nearby_radius_km)} كم)"
		if lang == "ar"
		else f"Nearby Regional Events (within {int(report.nearby_radius_km)} km)",
		report.nearby_events,
	)
	_append_section(
		"أبرز الكوارث العالمية النشطة" if lang == "ar" else "Major Active Global Disasters",
		report.global_events,
	)
	return "\n".join(lines).strip()


def format_disasters_html(report: DisastersReport, lang_preference: str = "auto") -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	title = (
		f"راصد الكوارث الطبيعية العالمية — {report.location_name}"
		if lang == "ar"
		else f"Global Natural Disasters Monitor — {report.location_name}"
	)
	plain = format_disasters_text(report, lang_preference)
	parts = [
		f"<h1>{e(title)}</h1>",
		f"<p><strong>{e(format_disasters_spoken(report, lang_preference))}</strong></p>",
		_build_copy_script_and_button(plain, tr),
	]
	if report.source_notes:
		parts.append(f"<p><em>{e('; '.join(report.source_notes))}</em></p>")

	def _render_table(heading: str, items: List[DisasterEvent]) -> str:
		if not items:
			empty = "لا توجد أحداث نشطة في هذا النطاق." if lang == "ar" else "No active events in this section."
			return f"<h2>{e(heading)}</h2><p>{e(empty)}</p>"
		rows = []
		for ev in items:
			cat = ev.category_ar if lang == "ar" else ev.category_en
			al = describe_alert_level(ev.alert_level, lang) or "-"
			dist = (
				f"{ev.distance_km:.0f} {'كم' if lang == 'ar' else 'km'} {ev.direction_ar if lang == 'ar' else ev.direction_en}"
				if ev.distance_km is not None
				else "-"
			)
			rows.append(
				"<tr>"
				f"<th scope=\"row\">{e(cat)}</th>"
				f"<td>{e(ev.title)}</td>"
				f"<td>{e(al)}</td>"
				f"<td>{e(dist)}</td>"
				f"<td>{e(ev.source)}</td>"
				"</tr>"
			)
		return (
			f"<h2>{e(heading)} ({len(items)})</h2>"
			f"<table border=\"1\"><caption>{e(heading)}</caption><thead><tr>"
			f"<th scope=\"col\">{'النوع' if lang == 'ar' else 'Category'}</th>"
			f"<th scope=\"col\">{'الحدث' if lang == 'ar' else 'Event'}</th>"
			f"<th scope=\"col\">{'مستوى الإنذار' if lang == 'ar' else 'Alert Level'}</th>"
			f"<th scope=\"col\">{'البُعد والاتجاه' if lang == 'ar' else 'Distance & Direction'}</th>"
			f"<th scope=\"col\">{'المصدر' if lang == 'ar' else 'Source'}</th>"
			f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
		)

	parts.append(
		_render_table(
			f"الأحداث الإقليمية القريبة (ضمن {int(report.nearby_radius_km)} كم)"
			if lang == "ar"
			else f"Nearby Regional Events (within {int(report.nearby_radius_km)} km)",
			report.nearby_events,
		)
	)
	parts.append(
		_render_table(
			"أبرز الكوارث العالمية النشطة" if lang == "ar" else "Major Active Global Disasters",
			report.global_events,
		)
	)

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>{''.join(parts)}</body></html>"
	)
