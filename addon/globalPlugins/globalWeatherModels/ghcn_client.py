# -*- coding: utf-8 -*-
"""Pre-1940 Historical Weather Records client via NOAA GHCN-Daily (`ghcn_client.py`) (v1.9.0).

Pure Python standard-library implementation (zero external dependencies) providing:
  1. Fixed-width parsing of NOAA `ghcnd-stations.txt` & `ghcnd-inventory.txt`.
  2. On-demand download and compact local JSON caching of the global station index.
  3. Haversine spatial matching within a configurable search radius (default 150 km)
     filtered by active observation years.
  4. Individual station CSV retrieval (`{STATION_ID}.csv`) with tenths-of-unit
     conversion (`TMAX`, `TMIN`, `TAVG`, `PRCP` / 10.0; `SNOW`, `SNWD` in mm) and
     graceful missing-value (`-9999` / empty) handling.
"""

from __future__ import annotations

from collections import OrderedDict
import csv
from dataclasses import dataclass
from datetime import date as dt_date
import io
import json
import math
import os
import socket
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple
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
GHCN_DEFAULT_MAX_DISTANCE_KM = 150.0
USER_AGENT = f"NVDA-GlobalWeatherModels-Addon/{ADDON_VERSION} (+https://www.ncei.noaa.gov/)"

_EARTH_RADIUS_KM = 6371.0088
_RELEVANT_INVENTORY_ELEMENTS = frozenset({"TMAX", "TMIN", "TAVG", "PRCP", "SNOW", "SNWD"})
_MAX_CSV_CACHE_ENTRIES = 8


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


def parse_ghcnd_inventory_text(text: str) -> Dict[str, Tuple[int, int]]:
	"""Parses `ghcnd-inventory.txt` fixed-width lines -> `{station_id: (min_first_year, max_last_year)}`."""
	coverage: Dict[str, Tuple[int, int]] = {}
	for line in (text or "").splitlines():
		raw = line.rstrip("\r\n")
		if len(raw) < 45:
			continue
		station_id = raw[0:11].strip()
		element = raw[31:35].strip()
		if not station_id or element not in _RELEVANT_INVENTORY_ELEMENTS:
			continue
		try:
			first_yr = int(raw[36:40].strip())
			last_yr = int(raw[41:45].strip())
		except ValueError:
			continue
		if first_yr > last_yr:
			first_yr, last_yr = last_yr, first_yr
		prev = coverage.get(station_id)
		if prev is None:
			coverage[station_id] = (first_yr, last_yr)
		else:
			coverage[station_id] = (min(prev[0], first_yr), max(prev[1], last_yr))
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
				out.append(
					GhcnStation(
						station_id=str(row[0]),
						latitude=float(row[1]),
						longitude=float(row[2]),
						elevation_m=float(row[3]) if row[3] is not None else None,
						name=str(row[4]),
						first_year=int(row[5]) if (len(row) > 5 and row[5] is not None) else None,
						last_year=int(row[6]) if (len(row) > 6 and row[6] is not None) else None,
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
			compact_rows = [
				[
					st.station_id,
					round(st.latitude, 4),
					round(st.longitude, 4),
					round(st.elevation_m, 1) if st.elevation_m is not None else None,
					st.name,
					st.first_year,
					st.last_year,
				]
				for st in stations
			]
			tmp = f"{path}.tmp.{threading.get_ident()}"
			with open(tmp, "w", encoding="utf-8") as fp:
				json.dump({"version": 1, "stations": compact_rows}, fp, ensure_ascii=False, separators=(",", ":"))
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

		inventory_map: Dict[str, Tuple[int, int]] = {}
		try:
			inv_text = self._download_text(GHCN_INVENTORY_URL)
			inventory_map = parse_ghcnd_inventory_text(inv_text)
		except Exception:
			inventory_map = {}

		if inventory_map:
			for st in stations:
				yr_span = inventory_map.get(st.station_id)
				if yr_span is not None:
					st.first_year, st.last_year = yr_span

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
				if target_year < st.first_year or target_year > st.last_year:
					continue
				yr_priority = 0
			else:
				yr_priority = 1

			dist = haversine_km(lat0, lon0, st.latitude, st.longitude)
			if dist <= radius:
				candidates.append((yr_priority, dist, st))

		candidates.sort(key=lambda item: (item[0], item[1]))
		return [(st, dist) for _prio, dist, st in candidates[: max(1, int(limit))]]


class GhcnDailyClient:
	"""High-level client fetching pre-1940 daily station observations from NOAA GHCN-Daily."""

	def __init__(
		self,
		storage_dir: Optional[str] = None,
		urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
		timeout: float = 25.0,
	) -> None:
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

	def _fetch_station_csv(self, station_id: str, force_refresh: bool = False) -> Optional[str]:
		sid = (station_id or "").strip()
		if not sid:
			return None
		with self._lock:
			if not force_refresh and sid in self._csv_cache:
				self._csv_cache.move_to_end(sid)
				return self._csv_cache[sid]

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
		max_distance_km: float = GHCN_DEFAULT_MAX_DISTANCE_KM,
		on_status: Optional[Callable[[str], None]] = None,
		force_refresh: bool = False,
	) -> Any:
		"""Fetches pre-1940 daily observations for `target_date` from nearest active NOAA GHCN station."""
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

		try:
			nearest = self.index.find_nearest_stations(
				latitude=latitude,
				longitude=longitude,
				target_year=dt_obj.year,
				max_distance_km=max_distance_km,
				limit=12,
				on_status=on_status,
			)
		except (urllib.error.URLError, urllib.error.HTTPError, socket.timeout, TimeoutError, OSError):
			raise

		if not nearest:
			raise GhcnNoDataError(
				location_name=location_name,
				target_date=date_iso,
				max_distance_km=max_distance_km,
				stations_checked=0,
			)

		checked = 0
		for station, dist_km in nearest:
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
				station_distance_km=round(dist_km, 1),
				station_elevation_m=station.elevation_m,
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

		first_st, first_dist = nearest[0]
		raise GhcnNoDataError(
			location_name=location_name,
			target_date=date_iso,
			max_distance_km=max_distance_km,
			stations_checked=checked,
			nearest_station_name=first_st.name,
			nearest_distance_km=round(first_dist, 1),
		)
