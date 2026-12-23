# -*- coding: utf-8 -*-
"""Pre-1940 Historical Weather Records client via NOAA GHCN-Daily (`ghcn_client.py`) (v1.9.0).

Pure Python standard-library implementation (zero external dependencies) providing:
  1. Fixed-width parsing of NOAA `ghcnd-stations.txt` & `ghcnd-inventory.txt`.
  2. On-demand download and compact local JSON caching of the global station index.
  3. Haversine spatial matching within a configurable search radius (default 200 km)
     filtered by active observation years.
  4. Individual station CSV retrieval (`{STATION_ID}.csv`) with tenths-of-unit
     conversion (`TMAX`, `TMIN`, `TAVG`, `PRCP` / 10.0; `SNOW`, `SNWD` in mm) and
     graceful missing-value (`-9999` / empty) handling.
"""

from __future__ import annotations

from collections import OrderedDict
import csv
from dataclasses import dataclass, field
from datetime import date as dt_date, datetime, timezone as dt_timezone
import heapq
import io
import json
import math
import os
import re
import socket
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import urllib.error
import urllib.request

from .addon_meta import ADDON_VERSION

GHCN_MIN_YEAR = 1763
GHCN_MIN_DATE = dt_date(1763, 1, 1)
ERA5_CUTOFF_DATE = dt_date(1940, 1, 1)

GHCN_STATIONS_URL = "https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-stations.txt"
GHCN_INVENTORY_URL = "https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-inventory.txt"
GHCN_CSV_URL_TEMPLATE = (
	"https://www.ncei.noaa.gov/data/global-historical-climatology-network-daily/access/{station_id}.csv"
)
GHCN_LOCAL_RADIUS_KM = 150.0
GHCN_DEFAULT_MAX_DISTANCE_KM = 200.0
GHCN_PROGRESSIVE_RADII_KM: Tuple[float, ...] = (150.0, 400.0, 800.0, 1500.0, 2500.0)
GHCN_MAX_EXPANSION_RADIUS_KM = 2500.0
GHCN_DEFAULT_STATION_POOL_SIZE = 5
USER_AGENT = f"NVDA-GlobalWeatherModels-Addon/{ADDON_VERSION} (+https://www.ncei.noaa.gov/)"

_EARTH_RADIUS_KM = 6371.0088
_RELEVANT_INVENTORY_ELEMENTS = frozenset({"TMAX", "TMIN", "TAVG", "PRCP", "SNOW", "SNWD"})
_INDEXED_ELEMENTS = ("TMAX", "TMIN", "PRCP")
_MAX_CSV_CACHE_ENTRIES = 12


class GhcnNoDataError(Exception):
	"""Raised when no GHCN-Daily station within range holds valid observations for a pre-1940 date."""

	def __init__(
		self,
		location_name: str,
		target_date: str,
		max_distance_km: float,
		stations_checked: int = 0,
		nearest_station_name: str = "",
		nearest_distance_km: Optional[float] = None,
	) -> None:
		self.location_name = location_name
		self.target_date = target_date
		self.max_distance_km = float(max_distance_km)
		self.stations_checked = int(stations_checked)
		self.nearest_station_name = nearest_station_name
		self.nearest_distance_km = nearest_distance_km
		super().__init__(
			f"No GHCN-Daily observations found for {location_name} on {target_date} "
			f"within {self.max_distance_km:.0f} km (stations checked: {self.stations_checked})."
		)


@dataclass
class GhcnStation:
	"""Metadata for a single NOAA GHCN-Daily ground observation station."""

	station_id: str
	latitude: float
	longitude: float
	elevation_m: Optional[float]
	name: str
	state: str = ""
	first_year: Optional[int] = None
	last_year: Optional[int] = None
	element_years: Dict[str, Tuple[int, int]] = field(default_factory=dict)

	def covers_year(self, target_year: int, elements: Optional[Sequence[str]] = None) -> bool:
		yr = int(target_year)
		if self.element_years:
			check_elems = tuple(elements) if elements else tuple(self.element_years.keys())
			matched_any = False
			for el in check_elems:
				span = self.element_years.get(el)
				if span is not None:
					matched_any = True
					if span[0] <= yr <= span[1]:
						return True
			if matched_any:
				return False
		if self.first_year is not None and self.last_year is not None:
			return int(self.first_year) <= yr <= int(self.last_year)
		return True

	def covers_period(self, start_year: int, end_year: int, elements: Optional[Sequence[str]] = None) -> bool:
		yr_lo = min(int(start_year), int(end_year))
		yr_hi = max(int(start_year), int(end_year))
		if self.element_years:
			check_elems = tuple(elements) if elements else tuple(self.element_years.keys())
			matched_any = False
			for el in check_elems:
				span = self.element_years.get(el)
				if span is not None:
					matched_any = True
					if not (span[1] < yr_lo or span[0] > yr_hi):
						return True
			if matched_any:
				return False
		if self.first_year is not None and self.last_year is not None:
			return not (int(self.last_year) < yr_lo or int(self.first_year) > yr_hi)
		return True


@dataclass
class GhcnExtremeSeries:
	"""A verified pre-1940 GHCN station (or multi-station composite) daily series with provenance."""

	payload: Dict[str, Any]
	station_id: str
	station_name: str
	station_distance_km: float
	station_elevation_m: Optional[float]
	valid_days: int
	participating_stations: List[Dict[str, Any]] = field(default_factory=list)
	gap_filled_days: int = 0
	regional_fallback_used: bool = False
	search_radius_km: float = GHCN_LOCAL_RADIUS_KM


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
	"""Returns great-circle distance in kilometers using mean Earth radius 6371.0088 km."""
	phi1 = math.radians(float(lat1))
	phi2 = math.radians(float(lat2))
	d_phi = math.radians(float(lat2) - float(lat1))
	d_lam = math.radians(float(lon2) - float(lon1))
	a = math.sin(d_phi * 0.5) ** 2 + math.cos(phi1) * math.cos(phi2) * (math.sin(d_lam * 0.5) ** 2)
	c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
	return _EARTH_RADIUS_KM * c


def parse_ghcnd_station_line(line: str) -> Optional[GhcnStation]:
	"""Parses one fixed-width line from `ghcnd-stations.txt` using exact NOAA column offsets.

	Official NOAA GHCN-Daily fixed-width layout (0-based Python slices):
	  ID:        0:11  (chars 1-11)
	  LATITUDE: 12:20  (chars 13-20)
	  LONGITUDE:21:30  (chars 22-30)
	  ELEVATION:31:37  (chars 32-37, `-999.9` indicates missing)
	  STATE:    38:40  (chars 39-40)
	  NAME:     41:71  (chars 42-71)
	"""
	if not line:
		return None
	raw = line.rstrip("\r\n")
	if len(raw) < 30:
		return None

	station_id = raw[0:11].strip()
	lat_str = raw[12:20].strip()
	lon_str = raw[21:30].strip()
	if not station_id or not lat_str or not lon_str:
		return None

	try:
		lat = float(lat_str)
		lon = float(lon_str)
	except ValueError:
		return None

	if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
		return None

	elev_str = raw[31:37].strip() if len(raw) >= 32 else ""
	elevation_m: Optional[float] = None
	if elev_str:
		try:
			elev_val = float(elev_str)
			if elev_val > -999.0:
				elevation_m = elev_val
		except ValueError:
			elevation_m = None

	state = raw[38:40].strip() if len(raw) >= 39 else ""
	name = raw[41:71].strip() if len(raw) >= 42 else ""
	if not name:
		name = station_id

	return GhcnStation(
		station_id=station_id,
		latitude=lat,
		longitude=lon,
		elevation_m=elevation_m,
		name=name,
		state=state,
	)


def parse_ghcnd_stations_text(text: str) -> List[GhcnStation]:
	"""Parses the full contents of `ghcnd-stations.txt` into a list of `GhcnStation`."""
	stations: List[GhcnStation] = []
	for line in (text or "").splitlines():
		st = parse_ghcnd_station_line(line)
		if st is not None:
			stations.append(st)
	return stations


def parse_ghcnd_inventory_by_element(text: str) -> Dict[str, Dict[str, Tuple[int, int]]]:
	"""Parses `ghcnd-inventory.txt` fixed-width lines -> `{station_id: {element: (first_year, last_year)}}`.

	Official NOAA fixed-width column slices (0-based):
	  ID:        0:11  (chars 1-11)
	  ELEMENT:  31:35  (chars 32-35)
	  FIRSTYEAR:36:40  (chars 37-40)
	  LASTYEAR: 41:45  (chars 42-45)
	"""
	per_station: Dict[str, Dict[str, Tuple[int, int]]] = {}
	for line in (text or "").splitlines():
		raw = line.rstrip("\r\n")
		if len(raw) < 45:
			continue
		station_id = raw[0:11].strip()
		element = raw[31:35].strip().upper()
		if not station_id or element not in _RELEVANT_INVENTORY_ELEMENTS:
			continue
		try:
			first_yr = int(raw[36:40].strip())
			last_yr = int(raw[41:45].strip())
		except ValueError:
			continue
		if first_yr > last_yr:
			first_yr, last_yr = last_yr, first_yr
		st_map = per_station.setdefault(station_id, {})
		prev = st_map.get(element)
		if prev is None:
			st_map[element] = (first_yr, last_yr)
		else:
			st_map[element] = (min(prev[0], first_yr), max(prev[1], last_yr))
	return per_station


def parse_ghcnd_inventory_text(text: str) -> Dict[str, Tuple[int, int]]:
	"""Parses `ghcnd-inventory.txt` fixed-width lines -> `{station_id: (min_first_year, max_last_year)}`."""
	by_elem = parse_ghcnd_inventory_by_element(text)
	coverage: Dict[str, Tuple[int, int]] = {}
	for station_id, elem_map in by_elem.items():
		firsts = [span[0] for span in elem_map.values()]
		lasts = [span[1] for span in elem_map.values()]
		if firsts and lasts:
			coverage[station_id] = (min(firsts), max(lasts))
	return coverage


def _parse_ghcn_csv_num(raw_val: Any) -> Optional[float]:
	if raw_val is None:
		return None
	s = str(raw_val).strip()
	if not s:
		return None
	try:
		val = float(s)
	except ValueError:
		return None
	if val <= -9990.0 or val >= 99990.0:
		return None
	return val


def parse_ghcn_csv_for_date(csv_text: str, target_date: str) -> Optional[Dict[str, Optional[float]]]:
	"""Extracts weather values for `target_date` (`YYYY-MM-DD`) from a NOAA GHCN-Daily station CSV.

	Unit conventions in NOAA GHCN-Daily CSV `/access/{STATION_ID}.csv`:
	  - `TMAX`, `TMIN`, `TAVG`: tenths of degrees Celsius -> divided by `10.0`.
	  - `PRCP`: tenths of millimeters -> divided by `10.0`.
	  - `SNOW`, `SNWD`: whole millimeters -> kept directly in mm.
	"""
	if not csv_text or not target_date:
		return None

	reader = csv.DictReader(io.StringIO(csv_text))
	if not reader.fieldnames:
		return None

	norm_map: Dict[str, str] = {}
	for fn in reader.fieldnames:
		if fn:
			norm_map[fn.strip().upper()] = fn

	date_col = norm_map.get("DATE")
	if not date_col:
		return None

	matched_row: Optional[Dict[str, Any]] = None
	for row in reader:
		if not isinstance(row, dict):
			continue
		row_date = str(row.get(date_col) or "").strip()
		if row_date == target_date:
			matched_row = row
			break

	if matched_row is None:
		return None

	def _col_val(name: str) -> Optional[float]:
		actual = norm_map.get(name)
		if not actual:
			return None
		return _parse_ghcn_csv_num(matched_row.get(actual))  # type: ignore[union-attr]

	raw_tmax = _col_val("TMAX")
	raw_tmin = _col_val("TMIN")
	raw_tavg = _col_val("TAVG")
	raw_prcp = _col_val("PRCP")
	raw_snow = _col_val("SNOW")
	raw_snwd = _col_val("SNWD")

	tmax_c = round(raw_tmax / 10.0, 1) if raw_tmax is not None else None
	tmin_c = round(raw_tmin / 10.0, 1) if raw_tmin is not None else None
	tavg_c = round(raw_tavg / 10.0, 1) if raw_tavg is not None else None
	if tavg_c is None and tmax_c is not None and tmin_c is not None:
		tavg_c = round(0.5 * (tmax_c + tmin_c), 1)
	prcp_mm = round(max(0.0, raw_prcp / 10.0), 1) if raw_prcp is not None else None
	snow_mm = round(max(0.0, raw_snow), 1) if raw_snow is not None else None
	snwd_mm = round(max(0.0, raw_snwd), 1) if raw_snwd is not None else None

	if all(v is None for v in (tmax_c, tmin_c, tavg_c, prcp_mm, snow_mm, snwd_mm)):
		return None

	return {
		"temp_max_c": tmax_c,
		"temp_min_c": tmin_c,
		"temp_mean_c": tavg_c,
		"precip_sum_mm": prcp_mm,
		"snowfall_mm": snow_mm,
		"snow_depth_mm": snwd_mm,
	}


def _parse_ghcn_extreme_rows(
	csv_text: str,
	start_date: str,
	end_date: str,
) -> List[Dict[str, Any]]:
	"""Extracts normalized daily TMAX/TMIN/PRCP rows within `[start_date, end_date]`.

	The first row carrying at least one valid (`TMAX`, `TMIN`, `PRCP`) value is kept per date;
	missing sentinel values (`-9999`, empty) are ignored safely.
	"""
	if not csv_text:
		return []
	start_iso = str(start_date)[:10]
	end_iso = str(end_date)[:10]
	reader = csv.DictReader(io.StringIO(csv_text))
	if not reader.fieldnames:
		return []
	norm_map: Dict[str, str] = {}
	for fn in reader.fieldnames:
		if fn:
			norm_map[fn.strip().upper()] = fn
	date_col = norm_map.get("DATE")
	if not date_col:
		return []

	def _val(row: Dict[str, Any], name: str) -> Optional[float]:
		actual = norm_map.get(name)
		if not actual:
			return None
		return _parse_ghcn_csv_num(row.get(actual))

	by_date: Dict[str, Dict[str, Any]] = {}
	for row in reader:
		if not isinstance(row, dict):
			continue
		date_s = str(row.get(date_col) or "").strip()[:10]
		if len(date_s) != 10 or date_s < start_iso or date_s > end_iso:
			continue
		if date_s in by_date:
			continue
		try:
			dt_date.fromisoformat(date_s)
		except ValueError:
			continue
		raw_tmax = _val(row, "TMAX")
		raw_tmin = _val(row, "TMIN")
		raw_prcp = _val(row, "PRCP")
		tmax_c = round(raw_tmax / 10.0, 1) if raw_tmax is not None else None
		tmin_c = round(raw_tmin / 10.0, 1) if raw_tmin is not None else None
		prcp_mm = round(max(0.0, raw_prcp / 10.0), 1) if raw_prcp is not None else None
		if tmax_c is None and tmin_c is None and prcp_mm is None:
			continue
		by_date[date_s] = {
			"date": date_s,
			"temperature_2m_max": tmax_c,
			"temperature_2m_min": tmin_c,
			"precipitation_sum": prcp_mm,
			"wind_gusts_10m_max": None,
			"wind_speed_10m_max": None,
		}
	return [by_date[d] for d in sorted(by_date.keys())]


def build_extreme_daily_payload_from_ghcn_csv(
	csv_text: str,
	start_date: str,
	end_date: str,
) -> Dict[str, Any]:
	"""Builds a unified daily-extreme payload from valid GHCN-Daily station rows."""
	from .historical_records import build_extreme_daily_payload_from_rows

	rows = _parse_ghcn_extreme_rows(csv_text, start_date, end_date)
	return build_extreme_daily_payload_from_rows(rows, source="ghcn")


def build_composite_ghcn_daily_payload(
	station_csv_items: Sequence[Tuple[str, str, float, str]],
	start_date: str,
	end_date: str,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], int]:
	"""Builds a multi-station composite daily payload filling per-variable gaps from nearest stations.

	`station_csv_items` must be ordered nearest -> farthest as `(station_id, station_name, distance_km, csv_text)`.
	Returns `(payload, participating_stations, gap_filled_days)`.
	"""
	from .historical_records import _EXTREME_DAILY_SERIES_KEYS

	start_iso = str(start_date)[:10]
	end_iso = str(end_date)[:10]
	# Track per-date composite values and per-variable station attribution
	# date -> {var_key: (val, st_idx, st_id, st_name, dist_km)}
	composite: Dict[str, Dict[str, Tuple[float, int, str, str, float]]] = {}
	station_meta: List[Tuple[str, str, float]] = []
	station_days_used: List[set[str]] = []

	for raw_sid, raw_name, raw_dist, csv_text in station_csv_items:
		if not csv_text:
			continue
		rows = _parse_ghcn_extreme_rows(csv_text, start_iso, end_iso)
		if not rows:
			continue
		st_idx = len(station_meta)
		sid = str(raw_sid or "").strip()
		sname = str(raw_name or sid).strip()
		dist_km = round(float(raw_dist), 1)
		station_meta.append((sid, sname, dist_km))
		station_days_used.append(set())

		for row in rows:
			d_str = str(row["date"])
			day_slots = composite.setdefault(d_str, {})
			for var_key in ("temperature_2m_max", "temperature_2m_min", "precipitation_sum"):
				val = row.get(var_key)
				if val is not None and var_key not in day_slots:
					day_slots[var_key] = (float(val), st_idx, sid, sname, dist_km)
					station_days_used[st_idx].add(d_str)

	ordered_dates = sorted(composite.keys())
	daily: Dict[str, Any] = {key: [] for key in _EXTREME_DAILY_SERIES_KEYS}
	daily["time"] = []
	daily["_sources"] = []
	daily["_station_names"] = []
	daily["_station_dists"] = []
	station_names_by_var: Dict[str, List[str]] = {
		"temperature_2m_max": [],
		"temperature_2m_min": [],
		"precipitation_sum": [],
	}
	station_dists_by_var: Dict[str, List[Optional[float]]] = {
		"temperature_2m_max": [],
		"temperature_2m_min": [],
		"precipitation_sum": [],
	}

	gap_filled_days = 0
	for d_str in ordered_dates:
		slots = composite[d_str]
		if not slots:
			continue
		daily["time"].append(d_str)
		daily["_sources"].append("ghcn")
		# Day-level primary station is the nearest station that contributed to this date
		best_slot = min(slots.values(), key=lambda item: item[1])
		daily["_station_names"].append(best_slot[3])
		daily["_station_dists"].append(best_slot[4])

		if any(item[1] > 0 for item in slots.values()):
			gap_filled_days += 1

		for var_key in _EXTREME_DAILY_SERIES_KEYS:
			slot = slots.get(var_key)
			if slot is not None:
				daily[var_key].append(slot[0])
				if var_key in station_names_by_var:
					station_names_by_var[var_key].append(slot[3])
					station_dists_by_var[var_key].append(slot[4])
			else:
				daily[var_key].append(None)
				if var_key in station_names_by_var:
					station_names_by_var[var_key].append("")
					station_dists_by_var[var_key].append(None)

	daily["_station_names_by_var"] = station_names_by_var
	daily["_station_dists_by_var"] = station_dists_by_var

	participating: List[Dict[str, Any]] = []
	for idx, (sid, sname, dist_km) in enumerate(station_meta):
		days_cnt = len(station_days_used[idx])
		if days_cnt > 0:
			participating.append(
				{
					"station_id": sid,
					"station_name": sname,
					"distance_km": dist_km,
					"days_contributed": days_cnt,
				}
			)

	return {"daily": daily}, participating, gap_filled_days


def extract_extreme_records_from_ghcn_csv(
	csv_text: str,
	location_name: str,
	latitude: float,
	longitude: float,
	start_date: str,
	end_date: str,
	top_n: int = 5,
	station_id: str = "",
	station_name: str = "",
	station_distance_km: Optional[float] = None,
) -> Any:
	"""Extracts Top-N records (including coldest daytime TMAX highs) from a GHCN-Daily station CSV.

	Used for entirely pre-1940 custom periods, where gridded ERA5 data is unavailable.
	Missing values (`-9999`, empty) are skipped safely and each date appears only once.
	Every ranked entry is tagged with `source=\"ghcn\"`.
	"""
	from .historical_records import (
		CityExtremeRecords,
		extract_extreme_records_from_archive,
	)

	start_dt = dt_date.fromisoformat(start_date)
	end_dt = dt_date.fromisoformat(end_date)
	if end_dt < start_dt:
		raise ValueError("Start date must be on or before the end date.")
	start_iso = start_dt.isoformat()
	end_iso = end_dt.isoformat()
	now_iso = datetime.now(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

	if not csv_text:
		return CityExtremeRecords(
			location_name=location_name,
			latitude=float(latitude),
			longitude=float(longitude),
			start_date=start_iso,
			end_date=end_iso,
			total_days_analyzed=0,
			fetched_at=now_iso,
			data_source="ghcn_daily",
			station_id=station_id,
			station_name=station_name,
			station_distance_km=station_distance_km,
		)

	payload = build_extreme_daily_payload_from_ghcn_csv(csv_text, start_iso, end_iso)
	records = extract_extreme_records_from_archive(
		payload=payload,
		location_name=location_name,
		latitude=latitude,
		longitude=longitude,
		top_n=top_n,
		period_start=start_iso,
		period_end=end_iso,
		data_source="ghcn_daily",
	)
	records.station_id = station_id
	records.station_name = station_name
	records.station_distance_km = station_distance_km
	records.pre1940_unavailable = False
	if not records.total_days_analyzed:
		records.fetched_at = now_iso
	return records


class GhcnStationIndex:
	"""On-demand downloader and compact local JSON index for NOAA GHCN-Daily stations."""

	FILENAME = "globalWeatherModels_ghcn_stations.json"

	def __init__(
		self,
		storage_dir: Optional[str] = None,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
		timeout: float = 35.0,
	) -> None:
		self._storage_dir = storage_dir
		self._urlopen = urlopen_fn
		self._timeout = float(timeout)
		self._lock = threading.RLock()
		self._stations: List[GhcnStation] = []
		self._loaded = False

	@property
	def file_path(self) -> Optional[str]:
		if not self._storage_dir:
			return None
		return os.path.join(self._storage_dir, self.FILENAME)

	def _download_text(self, url: str) -> str:
		req = urllib.request.Request(
			url,
			headers={"User-Agent": USER_AGENT, "Accept": "text/plain"},
		)
		with self._urlopen(req, timeout=self._timeout) as resp:
			raw_bytes = resp.read()
		return raw_bytes.decode("utf-8", "replace")

	def _load_from_disk(self) -> Optional[List[GhcnStation]]:
		path = self.file_path
		if not path or not os.path.isfile(path):
			return None
		try:
			with open(path, "r", encoding="utf-8") as fp:
				raw = json.load(fp)
			arr = raw.get("stations") if isinstance(raw, dict) else None
			if not isinstance(arr, list) or not arr:
				return None
			out: List[GhcnStation] = []
			for row in arr:
				if not isinstance(row, list) or len(row) < 5:
					continue
				elem_years: Dict[str, Tuple[int, int]] = {}
				if len(row) > 7 and isinstance(row[7], dict):
					for el_k, el_span in row[7].items():
						if isinstance(el_span, list) and len(el_span) == 2:
							try:
								elem_years[str(el_k)] = (int(el_span[0]), int(el_span[1]))
							except (TypeError, ValueError):
								pass
				out.append(
					GhcnStation(
						station_id=str(row[0]),
						latitude=float(row[1]),
						longitude=float(row[2]),
						elevation_m=float(row[3]) if row[3] is not None else None,
						name=str(row[4]),
						first_year=int(row[5]) if (len(row) > 5 and row[5] is not None) else None,
						last_year=int(row[6]) if (len(row) > 6 and row[6] is not None) else None,
						element_years=elem_years,
					)
				)
			return out if out else None
		except Exception:
			return None

	def _save_to_disk(self, stations: List[GhcnStation]) -> None:
		path = self.file_path
		if not path or not stations:
			return
		try:
			os.makedirs(os.path.dirname(path), exist_ok=True)
			compact_rows = []
			for st in stations:
				row: List[Any] = [
					st.station_id,
					round(st.latitude, 4),
					round(st.longitude, 4),
					round(st.elevation_m, 1) if st.elevation_m is not None else None,
					st.name,
					st.first_year,
					st.last_year,
				]
				if st.element_years:
					compact_elems = {
						el: [int(st.element_years[el][0]), int(st.element_years[el][1])]
						for el in _INDEXED_ELEMENTS
						if el in st.element_years
					}
					if compact_elems:
						row.append(compact_elems)
				compact_rows.append(row)
			tmp = f"{path}.tmp.{threading.get_ident()}"
			with open(tmp, "w", encoding="utf-8") as fp:
				json.dump({"version": 2, "stations": compact_rows}, fp, ensure_ascii=False, separators=(",", ":"))
			os.replace(tmp, path)
		except Exception:
			pass

	def ensure_loaded(
		self,
		on_status: Optional[Callable[[str], None]] = None,
		force_refresh: bool = False,
	) -> List[GhcnStation]:
		"""Returns the station catalog, loading from JSON cache or downloading on first pre-1940 query."""
		with self._lock:
			if self._loaded and self._stations and not force_refresh:
				return self._stations

			if not force_refresh:
				disk_stations = self._load_from_disk()
				if disk_stations:
					self._stations = disk_stations
					self._loaded = True
					return self._stations

		# Download outside lock / notify user once for first-time preparation
		if on_status is not None:
			try:
				on_status("preparing_ghcn_index")
			except Exception:
				pass

		stations_text = self._download_text(GHCN_STATIONS_URL)
		stations = parse_ghcnd_stations_text(stations_text)

		inventory_by_elem: Dict[str, Dict[str, Tuple[int, int]]] = {}
		try:
			inv_text = self._download_text(GHCN_INVENTORY_URL)
			inventory_by_elem = parse_ghcnd_inventory_by_element(inv_text)
		except Exception:
			inventory_by_elem = {}

		if inventory_by_elem:
			for st in stations:
				el_map = inventory_by_elem.get(st.station_id)
				if el_map:
					st.element_years = {
						el: el_map[el] for el in _INDEXED_ELEMENTS if el in el_map
					}
					firsts = [span[0] for span in el_map.values()]
					lasts = [span[1] for span in el_map.values()]
					st.first_year = min(firsts)
					st.last_year = max(lasts)

		with self._lock:
			self._stations = stations
			self._loaded = True
			self._save_to_disk(stations)
			return self._stations

	def find_nearest_stations(
		self,
		latitude: float,
		longitude: float,
		target_year: int,
		max_distance_km: float = GHCN_DEFAULT_MAX_DISTANCE_KM,
		limit: int = 12,
		on_status: Optional[Callable[[str], None]] = None,
	) -> List[Tuple[GhcnStation, float]]:
		"""Finds nearest GHCN-Daily stations within `max_distance_km` compatible with `target_year`."""
		stations = self.ensure_loaded(on_status=on_status)
		lat0 = float(latitude)
		lon0 = float(longitude)
		radius = max(1.0, float(max_distance_km))

		dlat_deg = (radius / 111.0) + 0.15
		cos_lat = max(0.05, math.cos(math.radians(lat0)))
		dlon_deg = (radius / (111.0 * cos_lat)) + 0.25
		wrap_lon = abs(lon0) + dlon_deg >= 179.5

		candidates: List[Tuple[int, float, GhcnStation]] = []
		for st in stations:
			if abs(st.latitude - lat0) > dlat_deg:
				continue
			if not wrap_lon and abs(st.longitude - lon0) > dlon_deg:
				continue

			# Year coverage check: exclude stations definitively known NOT to operate in `target_year`
			if st.first_year is not None and st.last_year is not None:
				if not st.covers_year(target_year):
					continue
				yr_priority = 0
			else:
				yr_priority = 1

			dist = haversine_km(lat0, lon0, st.latitude, st.longitude)
			if dist <= radius:
				candidates.append((yr_priority, dist, st))

		candidates.sort(key=lambda item: (item[0], item[1]))
		return [(st, dist) for _prio, dist, st in candidates[: max(1, int(limit))]]

	def find_stations_for_period(
		self,
		latitude: float,
		longitude: float,
		start_year: int,
		end_year: int,
		max_distance_km: float = GHCN_DEFAULT_MAX_DISTANCE_KM,
		limit: Optional[int] = None,
		on_status: Optional[Callable[[str], None]] = None,
	) -> List[Tuple[GhcnStation, float]]:
		"""Finds stations within `max_distance_km` whose inventory span overlaps `[start_year, end_year]`.

		Results are ordered strictly by geographic distance so the caller can scan station CSVs
		and automatically skip a nearer station that lacks valid pre-1940 readings in the period.
		"""
		stations = self.ensure_loaded(on_status=on_status)
		lat0 = float(latitude)
		lon0 = float(longitude)
		radius = max(1.0, float(max_distance_km))
		yr_lo = min(int(start_year), int(end_year))
		yr_hi = max(int(start_year), int(end_year))

		dlat_deg = (radius / 111.0) + 0.15
		cos_lat = max(0.05, math.cos(math.radians(lat0)))
		dlon_deg = (radius / (111.0 * cos_lat)) + 0.25
		wrap_lon = abs(lon0) + dlon_deg >= 179.5

		candidates: List[Tuple[float, GhcnStation]] = []
		for st in stations:
			if abs(st.latitude - lat0) > dlat_deg:
				continue
			if not wrap_lon and abs(st.longitude - lon0) > dlon_deg:
				continue
			# Inventory year span is only a pre-filter; CSV rows are verified by the caller.
			if st.first_year is not None and st.last_year is not None:
				if not st.covers_period(yr_lo, yr_hi):
					continue
			dist = haversine_km(lat0, lon0, st.latitude, st.longitude)
			if dist <= radius:
				candidates.append((dist, st))

		candidates.sort(key=lambda item: item[0])
		ordered = [(st, dist) for dist, st in candidates]
		if limit is not None:
			return ordered[: max(1, int(limit))]
		return ordered

	def find_stations_progressive(
		self,
		latitude: float,
		longitude: float,
		start_year: int,
		end_year: int,
		radii_km: Sequence[float] = GHCN_PROGRESSIVE_RADII_KM,
		max_distance_km: Optional[float] = None,
		min_candidates: int = 1,
		limit: Optional[int] = None,
		on_status: Optional[Callable[[str], None]] = None,
	) -> Tuple[List[Tuple[GhcnStation, float]], float]:
		"""Progressively expands search rings (`150 -> 400 -> 800 -> 1500 -> 2500 km`) until stations are found.

		Returns `(stations_ordered_by_distance, effective_radius_km)`.
		"""
		if max_distance_km is not None:
			cap = max(1.0, float(max_distance_km))
			rings = [r for r in radii_km if r < cap]
			rings.append(cap)
		else:
			rings = list(radii_km) or [GHCN_MAX_EXPANSION_RADIUS_KM]

		found: List[Tuple[GhcnStation, float]] = []
		used_radius = rings[0]
		for idx, ring in enumerate(rings):
			if idx > 0 and on_status is not None:
				try:
					on_status("expanding_ghcn_radius")
				except Exception:
					pass
			used_radius = ring
			found = self.find_stations_for_period(
				latitude=latitude,
				longitude=longitude,
				start_year=start_year,
				end_year=end_year,
				max_distance_km=ring,
				limit=limit,
				on_status=on_status if idx == 0 else None,
			)
			if len(found) >= max(1, int(min_candidates)):
				break
		return found, used_radius


class GhcnDailyClient:
	"""High-level client fetching pre-1940 daily station observations from NOAA GHCN-Daily."""

	def __init__(
		self,
		storage_dir: Optional[str] = None,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
		timeout: float = 25.0,
	) -> None:
		self._storage_dir = storage_dir
		self._urlopen = urlopen_fn
		self._timeout = float(timeout)
		self.index = GhcnStationIndex(
			storage_dir=storage_dir,
			urlopen_fn=urlopen_fn,
			timeout=max(30.0, float(timeout)),
		)
		self._lock = threading.RLock()
		self._csv_cache: "OrderedDict[str, str]" = OrderedDict()
		self._day_cache: "OrderedDict[Tuple[float, float, str], Any]" = OrderedDict()

	def _csv_cache_file_path(self, station_id: str) -> Optional[str]:
		if not self._storage_dir or not station_id:
			return None
		safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", station_id.strip())
		if not safe_id:
			return None
		return os.path.join(self._storage_dir, "ghcn_csv_cache", f"{safe_id}.csv")

	def _fetch_station_csv(self, station_id: str, force_refresh: bool = False) -> Optional[str]:
		sid = (station_id or "").strip()
		if not sid:
			return None
		with self._lock:
			if not force_refresh and sid in self._csv_cache:
				self._csv_cache.move_to_end(sid)
				return self._csv_cache[sid]

		disk_path = self._csv_cache_file_path(sid)
		if not force_refresh and disk_path and os.path.isfile(disk_path):
			try:
				with open(disk_path, "r", encoding="utf-8", errors="replace") as fp:
					csv_text = fp.read()
				if csv_text:
					with self._lock:
						self._csv_cache[sid] = csv_text
						self._csv_cache.move_to_end(sid)
						while len(self._csv_cache) > _MAX_CSV_CACHE_ENTRIES:
							self._csv_cache.popitem(last=False)
					return csv_text
			except OSError:
				pass

		url = GHCN_CSV_URL_TEMPLATE.format(station_id=sid)
		req = urllib.request.Request(
			url,
			headers={"User-Agent": USER_AGENT, "Accept": "text/csv,text/plain,*/*"},
		)
		try:
			with self._urlopen(req, timeout=self._timeout) as resp:
				csv_bytes = resp.read()
		except urllib.error.HTTPError as exc:
			try:
				exc.close()
			except Exception:
				pass
			if exc.code == 404:
				return None
			raise
		csv_text = csv_bytes.decode("utf-8", "replace")
		if disk_path and csv_text:
			try:
				os.makedirs(os.path.dirname(disk_path), exist_ok=True)
				tmp_csv = f"{disk_path}.tmp.{threading.get_ident()}"
				with open(tmp_csv, "w", encoding="utf-8") as fp:
					fp.write(csv_text)
				os.replace(tmp_csv, disk_path)
			except OSError:
				pass
		with self._lock:
			self._csv_cache[sid] = csv_text
			self._csv_cache.move_to_end(sid)
			while len(self._csv_cache) > _MAX_CSV_CACHE_ENTRIES:
				self._csv_cache.popitem(last=False)
		return csv_text

	def fetch_pre1940_day(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		target_date: str,
		timezone: str = "auto",
		max_distance_km: Optional[float] = None,
		on_status: Optional[Callable[[str], None]] = None,
		force_refresh: bool = False,
	) -> Any:
		"""Fetches pre-1940 daily observations for `target_date` with progressive radius expansion up to 2500 km."""
		from .historical_records import HistoricalDayReport, normalize_historical_date_input

		dt_obj = normalize_historical_date_input(target_date, allow_pre_1940=True)
		if dt_obj >= ERA5_CUTOFF_DATE:
			raise ValueError(f"Date {dt_obj.isoformat()} is >= 1940-01-01; use Open-Meteo ERA5 archive.")

		date_iso = dt_obj.isoformat()
		cache_key = (round(float(latitude), 3), round(float(longitude), 3), date_iso)
		if not force_refresh:
			with self._lock:
				cached = self._day_cache.get(cache_key)
				if cached is not None:
					cached.location_name = location_name
					self._day_cache.move_to_end(cache_key)
					return cached

		if max_distance_km is not None:
			cap = max(1.0, float(max_distance_km))
			rings = [r for r in GHCN_PROGRESSIVE_RADII_KM if r < cap] + [cap]
		else:
			rings = list(GHCN_PROGRESSIVE_RADII_KM)

		seen_ids: set[str] = set()
		checked = 0
		max_csv_attempts = 16
		first_candidate: Optional[Tuple[GhcnStation, float]] = None
		last_radius = rings[0]

		for ring_idx, ring_km in enumerate(rings):
			last_radius = ring_km
			if ring_idx > 0 and on_status is not None:
				try:
					on_status("expanding_ghcn_radius")
				except Exception:
					pass
			try:
				ring_stations = self.index.find_nearest_stations(
					latitude=latitude,
					longitude=longitude,
					target_year=dt_obj.year,
					max_distance_km=ring_km,
					limit=12,
					on_status=on_status if ring_idx == 0 else None,
				)
			except (urllib.error.URLError, urllib.error.HTTPError, socket.timeout, TimeoutError, OSError):
				raise

			for station, dist_km in ring_stations:
				if station.station_id in seen_ids:
					continue
				seen_ids.add(station.station_id)
				if first_candidate is None:
					first_candidate = (station, dist_km)
				if checked >= max_csv_attempts:
					break
				checked += 1
				try:
					csv_text = self._fetch_station_csv(station.station_id, force_refresh=force_refresh)
				except (urllib.error.URLError, urllib.error.HTTPError, socket.timeout, TimeoutError, OSError):
					continue
				if not csv_text:
					continue
				parsed = parse_ghcn_csv_for_date(csv_text, date_iso)
				if parsed is None:
					continue

				prcp = parsed.get("precip_sum_mm")
				snow = parsed.get("snowfall_mm")
				inferred_code: Optional[int] = None
				if snow is not None and snow > 0.0:
					inferred_code = 73  # Moderate snow fall
				elif prcp is not None and prcp >= 15.0:
					inferred_code = 65  # Heavy rain
				elif prcp is not None and prcp >= 3.0:
					inferred_code = 63  # Moderate rain
				elif prcp is not None and prcp > 0.0:
					inferred_code = 61  # Slight rain

				dist_rounded = round(dist_km, 1)
				report = HistoricalDayReport(
					location_name=location_name,
					latitude=float(latitude),
					longitude=float(longitude),
					timezone=timezone or "UTC",
					date=date_iso,
					weather_code=inferred_code,
					temp_max_c=parsed.get("temp_max_c"),
					temp_min_c=parsed.get("temp_min_c"),
					temp_mean_c=parsed.get("temp_mean_c"),
					precip_sum_mm=prcp,
					data_source="ghcn_daily",
					station_id=station.station_id,
					station_name=station.name,
					station_distance_km=dist_rounded,
					station_elevation_m=station.elevation_m,
					is_regional_fallback=(dist_km > GHCN_LOCAL_RADIUS_KM),
					snowfall_mm=snow,
					snow_depth_mm=parsed.get("snow_depth_mm"),
					hourly=[],
				)
				with self._lock:
					self._day_cache[cache_key] = report
					self._day_cache.move_to_end(cache_key)
					while len(self._day_cache) > 32:
						self._day_cache.popitem(last=False)
				return report
			if checked >= max_csv_attempts:
				break

		if first_candidate is not None:
			first_st, first_dist = first_candidate
			raise GhcnNoDataError(
				location_name=location_name,
				target_date=date_iso,
				max_distance_km=last_radius,
				stations_checked=checked,
				nearest_station_name=first_st.name,
				nearest_distance_km=round(first_dist, 1),
			)
		raise GhcnNoDataError(
			location_name=location_name,
			target_date=date_iso,
			max_distance_km=last_radius,
			stations_checked=0,
		)

	def fetch_pre1940_extreme_series(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		start_date: str,
		end_date: str,
		max_distance_km: Optional[float] = None,
		max_stations: int = GHCN_DEFAULT_STATION_POOL_SIZE,
		on_status: Optional[Callable[[str], None]] = None,
		force_refresh: bool = False,
	) -> GhcnExtremeSeries:
		"""Fetches verified pre-1940 GHCN-Daily composite daily rows from a pool of 3-5 nearest stations.

		Expands progressively through `150 -> 400 -> 800 -> 1500 -> 2500 km` when `max_distance_km` is None,
		fills missing days/variables from auxiliary stations in distance order, and records provenance.
		"""
		from .historical_records import normalize_historical_date_input

		start_dt = normalize_historical_date_input(start_date, allow_pre_1940=True)
		end_dt = normalize_historical_date_input(end_date, allow_pre_1940=True)
		if end_dt >= ERA5_CUTOFF_DATE:
			raise ValueError("GHCN pre-1940 extreme records require an end date before 1940-01-01.")
		if start_dt > end_dt:
			raise ValueError("Start date must be on or before the end date.")
		start_iso = start_dt.isoformat()
		end_iso = end_dt.isoformat()
		pool_target = max(1, min(8, int(max_stations)))

		if max_distance_km is not None:
			cap = max(1.0, float(max_distance_km))
			rings = [r for r in GHCN_PROGRESSIVE_RADII_KM if r < cap] + [cap]
		else:
			rings = list(GHCN_PROGRESSIVE_RADII_KM)

		seen_ids: set[str] = set()
		checked = 0
		max_csv_attempts = max(12, pool_target * 4)
		first_candidate: Optional[Tuple[GhcnStation, float]] = None
		last_radius = rings[0]
		matched_pool: List[Tuple[GhcnStation, float, str]] = []

		for ring_idx, ring_km in enumerate(rings):
			last_radius = ring_km
			if ring_idx > 0 and on_status is not None:
				try:
					on_status("expanding_ghcn_radius")
				except Exception:
					pass
			ring_stations = self.index.find_stations_for_period(
				latitude=latitude,
				longitude=longitude,
				start_year=start_dt.year,
				end_year=end_dt.year,
				max_distance_km=ring_km,
				on_status=on_status if ring_idx == 0 else None,
			)
			for station, dist_km in ring_stations:
				if station.station_id in seen_ids:
					continue
				seen_ids.add(station.station_id)
				if first_candidate is None:
					first_candidate = (station, dist_km)
				if checked >= max_csv_attempts or len(matched_pool) >= pool_target:
					break
				checked += 1
				try:
					csv_text = self._fetch_station_csv(station.station_id, force_refresh=force_refresh)
				except (urllib.error.URLError, urllib.error.HTTPError, socket.timeout, TimeoutError, OSError):
					continue
				if not csv_text:
					continue
				# Verify station actually has at least one valid row in `[start_iso, end_iso]`
				if not _parse_ghcn_extreme_rows(csv_text, start_iso, end_iso):
					continue
				matched_pool.append((station, dist_km, csv_text))
				if len(matched_pool) >= pool_target:
					break

			# Stop expanding rings once we have collected valid stations in the current ring
			if matched_pool:
				break
			if checked >= max_csv_attempts:
				break

		if not matched_pool:
			if first_candidate is not None:
				first_st, first_dist = first_candidate
				raise GhcnNoDataError(
					location_name=location_name,
					target_date=f"{start_iso}..{end_iso}",
					max_distance_km=last_radius,
					stations_checked=checked,
					nearest_station_name=first_st.name,
					nearest_distance_km=round(first_dist, 1),
				)
			raise GhcnNoDataError(
				location_name=location_name,
				target_date=f"{start_iso}..{end_iso}",
				max_distance_km=last_radius,
				stations_checked=0,
			)

		# Build multi-station composite payload ordered nearest -> farthest
		matched_pool.sort(key=lambda item: item[1])
		pool_inputs = [(st.station_id, st.name, dist_km, csv_txt) for st, dist_km, csv_txt in matched_pool]
		payload, participating, gap_filled_days = build_composite_ghcn_daily_payload(
			pool_inputs,
			start_iso,
			end_iso,
		)
		daily = payload.get("daily") if isinstance(payload, dict) else None
		times = daily.get("time") if isinstance(daily, dict) else None
		valid_days = len(times) if isinstance(times, list) else 0
		primary_st, primary_dist, _ = matched_pool[0]
		return GhcnExtremeSeries(
			payload=payload,
			station_id=primary_st.station_id,
			station_name=primary_st.name,
			station_distance_km=round(float(primary_dist), 1),
			station_elevation_m=primary_st.elevation_m,
			valid_days=valid_days,
			participating_stations=participating,
			gap_filled_days=gap_filled_days,
			regional_fallback_used=(primary_dist > GHCN_LOCAL_RADIUS_KM),
			search_radius_km=last_radius,
		)

	def fetch_pre1940_extreme_records(
		self,
		latitude: float,
		longitude: float,
		location_name: str,
		start_date: str,
		end_date: str,
		top_n: int = 5,
		max_distance_km: Optional[float] = None,
		max_stations: int = GHCN_DEFAULT_STATION_POOL_SIZE,
		on_status: Optional[Callable[[str], None]] = None,
		force_refresh: bool = False,
	) -> Any:
		"""Ranks Top-N records (including coldest daytime TMAX highs) from NOAA GHCN for a pre-1940 period."""
		from .historical_records import extract_extreme_records_from_archive, normalize_historical_date_input

		start_dt = normalize_historical_date_input(start_date, allow_pre_1940=True)
		end_dt = normalize_historical_date_input(end_date, allow_pre_1940=True)
		if end_dt >= ERA5_CUTOFF_DATE:
			raise ValueError("GHCN pre-1940 extreme records require an end date before 1940-01-01.")
		if start_dt > end_dt:
			raise ValueError("Start date must be on or before the end date.")
		start_iso = start_dt.isoformat()
		end_iso = end_dt.isoformat()

		series = self.fetch_pre1940_extreme_series(
			latitude=latitude,
			longitude=longitude,
			location_name=location_name,
			start_date=start_iso,
			end_date=end_iso,
			max_distance_km=max_distance_km,
			max_stations=max_stations,
			on_status=on_status,
			force_refresh=force_refresh,
		)
		records = extract_extreme_records_from_archive(
			payload=series.payload,
			location_name=location_name,
			latitude=latitude,
			longitude=longitude,
			top_n=top_n,
			period_start=start_iso,
			period_end=end_iso,
			data_source="ghcn_daily",
		)
		records.station_id = series.station_id
		records.station_name = series.station_name
		records.station_distance_km = series.station_distance_km
		records.participating_stations = list(series.participating_stations)
		records.gap_filled_days = int(series.gap_filled_days)
		records.regional_fallback_used = bool(series.regional_fallback_used)
		records.pre1940_unavailable = False
		return records
