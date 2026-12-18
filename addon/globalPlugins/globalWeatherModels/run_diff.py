# -*- coding: utf-8 -*-
"""Run-to-Run NWP Forecast Snapshot Tracker and Model Cycle Diff Analyzer (v1.7.0).

Persists compact daily forecast snapshots per `(latitude, longitude, model_id)` in a local
JSON store (`globalWeatherModels_run_snapshots.json`) and automatically computes meaningful
forecast shifts once at least 3 hours have elapsed since the previous reference snapshot.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date as dt_date, datetime, timezone as dt_timezone
import json
import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence

from .weather_data import (
	ForecastReport,
	UnitPreferences,
	format_precip,
	format_pressure,
	format_temp,
	format_wind_speed,
	get_model_label,
	get_translator,
)

MIN_DIFF_INTERVAL_SECONDS = 3 * 3600  # 3 hours minimum between compared runs
MAX_SNAPSHOT_AGE_SECONDS = 7 * 24 * 3600  # Prune snapshots older than 7 days

# Significance thresholds to suppress trivial numerical noise
TEMP_DIFF_THRESHOLD_C = 1.5
PRECIP_DIFF_THRESHOLD_MM = 2.0
WIND_DIFF_THRESHOLD_KMH = 10.0
PRESSURE_DIFF_THRESHOLD_HPA = 2.5

_WEEKDAYS_AR = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
_WEEKDAYS_EN = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _weekday_label(iso_date: str, lang: str) -> str:
	try:
		y, m, d = (int(p) for p in iso_date.split("-")[:3])
		w = dt_date(y, m, d).weekday()
		name = _WEEKDAYS_AR[w] if lang == "ar" else _WEEKDAYS_EN[w]
		return f"{name} ({iso_date})"
	except Exception:
		return iso_date


@dataclass
class DaySnapshot:
	"""Compact daily forecast metrics stored in a run snapshot."""

	date: str
	temp_max_c: Optional[float] = None
	temp_min_c: Optional[float] = None
	precip_sum_mm: Optional[float] = None
	wind_max_kmh: Optional[float] = None
	weather_code: Optional[int] = None


@dataclass
class ForecastRunSnapshot:
	"""Compact NWP run snapshot for a specific location and model."""

	epoch_sec: float
	captured_iso: str
	location_name: str
	latitude: float
	longitude: float
	model_id: str
	pressure_msl_hpa: Optional[float] = None
	days: Dict[str, DaySnapshot] = field(default_factory=dict)

	@classmethod
	def from_report(
		cls,
		report: ForecastReport,
		now_epoch: Optional[float] = None,
	) -> "ForecastRunSnapshot":
		ts = float(time.time() if now_epoch is None else now_epoch)
		iso = datetime.fromtimestamp(ts, tz=dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
		day_map: Dict[str, DaySnapshot] = {}
		for dp in report.daily[:7]:
			if not dp.date:
				continue
			day_map[dp.date] = DaySnapshot(
				date=dp.date,
				temp_max_c=round(dp.temp_max_c, 1) if dp.temp_max_c is not None else None,
				temp_min_c=round(dp.temp_min_c, 1) if dp.temp_min_c is not None else None,
				precip_sum_mm=round(dp.precip_sum_mm, 1) if dp.precip_sum_mm is not None else None,
				wind_max_kmh=round(dp.wind_max_kmh, 1) if dp.wind_max_kmh is not None else None,
				weather_code=dp.weather_code,
			)
		p_now = report.current.pressure_msl_hpa
		return cls(
			epoch_sec=ts,
			captured_iso=iso,
			location_name=report.location_name,
			latitude=round(float(report.latitude), 3),
			longitude=round(float(report.longitude), 3),
			model_id=report.model_id,
			pressure_msl_hpa=round(p_now, 1) if p_now is not None else None,
			days=day_map,
		)

	def to_dict(self) -> Dict[str, Any]:
		return {
			"epoch_sec": self.epoch_sec,
			"captured_iso": self.captured_iso,
			"location_name": self.location_name,
			"latitude": self.latitude,
			"longitude": self.longitude,
			"model_id": self.model_id,
			"pressure_msl_hpa": self.pressure_msl_hpa,
			"days": {k: asdict(v) for k, v in self.days.items()},
		}

	@classmethod
	def from_dict(cls, raw: Dict[str, Any]) -> "ForecastRunSnapshot":
		days_raw = raw.get("days") or {}
		days_parsed: Dict[str, DaySnapshot] = {}
		if isinstance(days_raw, dict):
			for dt_key, item in days_raw.items():
				if isinstance(item, dict):
					days_parsed[str(dt_key)] = DaySnapshot(
						date=str(item.get("date") or dt_key),
						temp_max_c=float(item["temp_max_c"]) if item.get("temp_max_c") is not None else None,
						temp_min_c=float(item["temp_min_c"]) if item.get("temp_min_c") is not None else None,
						precip_sum_mm=float(item["precip_sum_mm"]) if item.get("precip_sum_mm") is not None else None,
						wind_max_kmh=float(item["wind_max_kmh"]) if item.get("wind_max_kmh") is not None else None,
						weather_code=int(item["weather_code"]) if item.get("weather_code") is not None else None,
					)
		return cls(
			epoch_sec=float(raw.get("epoch_sec") or 0.0),
			captured_iso=str(raw.get("captured_iso") or ""),
			location_name=str(raw.get("location_name") or ""),
			latitude=float(raw.get("latitude") or 0.0),
			longitude=float(raw.get("longitude") or 0.0),
			model_id=str(raw.get("model_id") or "best_match"),
			pressure_msl_hpa=(
				float(raw["pressure_msl_hpa"]) if raw.get("pressure_msl_hpa") is not None else None
			),
			days=days_parsed,
		)


@dataclass
class RunDiffItem:
	"""A single significant day/parameter change between two model runs."""

	date: str
	metric: str  # "precip" | "temp_max" | "temp_min" | "wind" | "pressure"
	old_value: float
	new_value: float
	delta: float
	text_ar: str
	text_en: str


@dataclass
class RunDiffResult:
	"""Comparison outcome between the current forecast and a prior snapshot (>= 3h old)."""

	has_previous_snapshot: bool
	elapsed_hours: float
	enough_time_elapsed: bool
	model_id: str
	location_name: str
	previous_captured_iso: str
	current_captured_iso: str
	items: List[RunDiffItem] = field(default_factory=list)

	@property
	def has_significant_changes(self) -> bool:
		return self.has_previous_snapshot and self.enough_time_elapsed and len(self.items) > 0


def _format_temp_delta(delta_c: float, units: UnitPreferences, tr: Callable[[str], str]) -> str:
	mag = abs(delta_c) * (1.8 if units.temperature == "fahrenheit" else 1.0)
	unit_lbl = tr("°F") if units.temperature == "fahrenheit" else tr("°C")
	return f"{mag:.1f} {unit_lbl}"


def _format_precip_delta(delta_mm: float, units: UnitPreferences, tr: Callable[[str], str]) -> str:
	if units.precipitation == "inch":
		return f"{abs(delta_mm) * 0.0393700787:.2f} {tr('inch')}"
	return f"{abs(delta_mm):.1f} {tr('mm')}"


def _format_wind_delta(delta_kmh: float, units: UnitPreferences, tr: Callable[[str], str]) -> str:
	factors = {"kmh": (1.0, "km/h"), "ms": (1.0 / 3.6, "m/s"), "kn": (0.5399568, "knots"), "mph": (0.6213712, "mph")}
	fac, key = factors.get(units.wind_speed, (1.0, "km/h"))
	return f"{abs(delta_kmh) * fac:.1f} {tr(key)}"


def _format_pressure_delta(delta_hpa: float, units: UnitPreferences, tr: Callable[[str], str]) -> str:
	if units.pressure == "mmhg":
		return f"{abs(delta_hpa) * 0.75006156:.1f} {tr('mmHg')}"
	return f"{abs(delta_hpa):.1f} {tr('hPa')}"


def compare_run_snapshots(
	previous: ForecastRunSnapshot,
	current: ForecastRunSnapshot,
	units: Optional[UnitPreferences] = None,
	min_interval_seconds: float = MIN_DIFF_INTERVAL_SECONDS,
) -> RunDiffResult:
	"""Computes significant meteorological changes between `previous` and `current` snapshots."""
	unit_prefs = units or UnitPreferences()
	tr_ar, _ = get_translator("ar")
	tr_en, _ = get_translator("en")

	elapsed_sec = max(0.0, current.epoch_sec - previous.epoch_sec)
	elapsed_hours = elapsed_sec / 3600.0
	if elapsed_sec < float(min_interval_seconds):
		return RunDiffResult(
			has_previous_snapshot=True,
			elapsed_hours=elapsed_hours,
			enough_time_elapsed=False,
			model_id=current.model_id,
			location_name=current.location_name,
			previous_captured_iso=previous.captured_iso,
			current_captured_iso=current.captured_iso,
			items=[],
		)

	hours_label_ar = f"{max(3, int(round(elapsed_hours)))} ساعة"
	hours_label_en = f"{max(3, int(round(elapsed_hours)))} hours"
	model_ar = get_model_label(current.model_id, tr_ar)
	model_en = get_model_label(current.model_id, tr_en)

	items: List[RunDiffItem] = []

	# 1. Current sea-level pressure shift
	if previous.pressure_msl_hpa is not None and current.pressure_msl_hpa is not None:
		dp = current.pressure_msl_hpa - previous.pressure_msl_hpa
		if abs(dp) >= PRESSURE_DIFF_THRESHOLD_HPA:
			verb_ar = "خفّض" if dp < 0 else "رفع"
			verb_en = "lowered" if dp < 0 else "raised"
			dp_ar = _format_pressure_delta(dp, unit_prefs, tr_ar)
			dp_en = _format_pressure_delta(dp, unit_prefs, tr_en)
			new_p_ar = format_pressure(current.pressure_msl_hpa, unit_prefs, tr_ar)
			new_p_en = format_pressure(current.pressure_msl_hpa, unit_prefs, tr_en)
			items.append(
				RunDiffItem(
					date="current",
					metric="pressure",
					old_value=previous.pressure_msl_hpa,
					new_value=current.pressure_msl_hpa,
					delta=round(dp, 2),
					text_ar=f"{verb_ar} {model_ar} قيمة الضغط الجوي السطحي بمقدار {dp_ar} (لتصل إلى {new_p_ar}) مقارنةً بتحديث قبل {hours_label_ar}.",
					text_en=f"{model_en} {verb_en} sea-level pressure by {dp_en} (now {new_p_en}) compared to the run from {hours_label_en} ago.",
				)
			)

	# 2. Day-by-day overlapping dates comparison
	shared_dates = sorted(set(previous.days.keys()) & set(current.days.keys()))
	for d_key in shared_dates:
		old_d = previous.days[d_key]
		new_d = current.days[d_key]
		day_ar = _weekday_label(d_key, "ar")
		day_en = _weekday_label(d_key, "en")

		# Precipitation change
		if old_d.precip_sum_mm is not None and new_d.precip_sum_mm is not None:
			d_pr = new_d.precip_sum_mm - old_d.precip_sum_mm
			if abs(d_pr) >= PRECIP_DIFF_THRESHOLD_MM:
				verb_ar = "رفع" if d_pr > 0 else "خفّض"
				verb_en = "increased" if d_pr > 0 else "reduced"
				items.append(
					RunDiffItem(
						date=d_key,
						metric="precip",
						old_value=old_d.precip_sum_mm,
						new_value=new_d.precip_sum_mm,
						delta=round(d_pr, 2),
						text_ar=(
							f"{verb_ar} {model_ar} توقعات الأمطار ليوم {day_ar} بمقدار "
							f"{_format_precip_delta(d_pr, unit_prefs, tr_ar)} "
							f"(من {format_precip(old_d.precip_sum_mm, unit_prefs, tr_ar)} إلى "
							f"{format_precip(new_d.precip_sum_mm, unit_prefs, tr_ar)}) مقارنةً بتحديث قبل {hours_label_ar}."
						),
						text_en=(
							f"{model_en} {verb_en} projected precipitation for {day_en} by "
							f"{_format_precip_delta(d_pr, unit_prefs, tr_en)} "
							f"(from {format_precip(old_d.precip_sum_mm, unit_prefs, tr_en)} to "
							f"{format_precip(new_d.precip_sum_mm, unit_prefs, tr_en)}) vs {hours_label_en} ago."
						),
					)
				)

		# Max temperature change
		if old_d.temp_max_c is not None and new_d.temp_max_c is not None:
			d_tmax = new_d.temp_max_c - old_d.temp_max_c
			if abs(d_tmax) >= TEMP_DIFF_THRESHOLD_C:
				verb_ar = "رفع" if d_tmax > 0 else "خفّض"
				verb_en = "raised" if d_tmax > 0 else "lowered"
				items.append(
					RunDiffItem(
						date=d_key,
						metric="temp_max",
						old_value=old_d.temp_max_c,
						new_value=new_d.temp_max_c,
						delta=round(d_tmax, 2),
						text_ar=(
							f"{verb_ar} {model_ar} الحرارة العظمى المتوقعة ليوم {day_ar} بمقدار "
							f"{_format_temp_delta(d_tmax, unit_prefs, tr_ar)} "
							f"(إلى {format_temp(new_d.temp_max_c, unit_prefs, tr_ar)}) مقارنةً بتحديث قبل {hours_label_ar}."
						),
						text_en=(
							f"{model_en} {verb_en} the forecast high for {day_en} by "
							f"{_format_temp_delta(d_tmax, unit_prefs, tr_en)} "
							f"(to {format_temp(new_d.temp_max_c, unit_prefs, tr_en)}) vs {hours_label_en} ago."
						),
					)
				)

		# Min temperature change
		if old_d.temp_min_c is not None and new_d.temp_min_c is not None:
			d_tmin = new_d.temp_min_c - old_d.temp_min_c
			if abs(d_tmin) >= TEMP_DIFF_THRESHOLD_C:
				verb_ar = "رفع" if d_tmin > 0 else "خفّض"
				verb_en = "raised" if d_tmin > 0 else "lowered"
				items.append(
					RunDiffItem(
						date=d_key,
						metric="temp_min",
						old_value=old_d.temp_min_c,
						new_value=new_d.temp_min_c,
						delta=round(d_tmin, 2),
						text_ar=(
							f"{verb_ar} {model_ar} الحرارة الصغرى ليوم {day_ar} بمقدار "
							f"{_format_temp_delta(d_tmin, unit_prefs, tr_ar)} "
							f"(إلى {format_temp(new_d.temp_min_c, unit_prefs, tr_ar)}) مقارنةً بتحديث قبل {hours_label_ar}."
						),
						text_en=(
							f"{model_en} {verb_en} the forecast low for {day_en} by "
							f"{_format_temp_delta(d_tmin, unit_prefs, tr_en)} "
							f"(to {format_temp(new_d.temp_min_c, unit_prefs, tr_en)}) vs {hours_label_en} ago."
						),
					)
				)

		# Max wind change
		if old_d.wind_max_kmh is not None and new_d.wind_max_kmh is not None:
			d_w = new_d.wind_max_kmh - old_d.wind_max_kmh
			if abs(d_w) >= WIND_DIFF_THRESHOLD_KMH:
				verb_ar = "رفع" if d_w > 0 else "خفّض"
				verb_en = "increased" if d_w > 0 else "decreased"
				items.append(
					RunDiffItem(
						date=d_key,
						metric="wind",
						old_value=old_d.wind_max_kmh,
						new_value=new_d.wind_max_kmh,
						delta=round(d_w, 2),
						text_ar=(
							f"{verb_ar} {model_ar} سرعة الرياح القصوى ليوم {day_ar} بمقدار "
							f"{_format_wind_delta(d_w, unit_prefs, tr_ar)} "
							f"(إلى {format_wind_speed(new_d.wind_max_kmh, unit_prefs, tr_ar)})."
						),
						text_en=(
							f"{model_en} {verb_en} peak wind speed for {day_en} by "
							f"{_format_wind_delta(d_w, unit_prefs, tr_en)} "
							f"(to {format_wind_speed(new_d.wind_max_kmh, unit_prefs, tr_en)})."
						),
					)
				)

	return RunDiffResult(
		has_previous_snapshot=True,
		elapsed_hours=elapsed_hours,
		enough_time_elapsed=True,
		model_id=current.model_id,
		location_name=current.location_name,
		previous_captured_iso=previous.captured_iso,
		current_captured_iso=current.captured_iso,
		items=items,
	)


def format_run_diff_bulletin_paragraph(
	diff_result: Optional[RunDiffResult],
	lang: str = "ar",
	max_items: int = 3,
) -> Optional[str]:
	"""Returns a concise broadcast paragraph summarizing run-to-run changes, or None if none exist."""
	if diff_result is None or not diff_result.has_significant_changes:
		return None
	top_items = diff_result.items[: max(1, int(max_items))]
	if lang == "ar":
		joined = " كما ".join(it.text_ar.rstrip(".") for it in top_items) + "."
		return f"وفي مستجدات التحديث العددي الأخير للنموذج: {joined}"
	joined_en = " Additionally, ".join(it.text_en.rstrip(".") for it in top_items) + "."
	return f"Latest NWP model cycle adjustments: {joined_en}"


class RunSnapshotStore:
	"""Thread-safe persistent JSON store for NWP run snapshots and run-to-run diff computation."""

	SNAPSHOTS_FILENAME = "globalWeatherModels_run_snapshots.json"

	def __init__(
		self,
		storage_dir: Optional[str] = None,
		min_interval_seconds: float = MIN_DIFF_INTERVAL_SECONDS,
		clock: Callable[[], float] = time.time,
	) -> None:
		self._storage_dir = storage_dir
		self._min_interval = float(min_interval_seconds)
		self._clock = clock
		self._lock = threading.RLock()
		# key -> {"baseline": ForecastRunSnapshot, "latest": ForecastRunSnapshot}
		self._records: Dict[str, Dict[str, ForecastRunSnapshot]] = {}
		self._load()

	@property
	def file_path(self) -> Optional[str]:
		if not self._storage_dir:
			return None
		return os.path.join(self._storage_dir, self.SNAPSHOTS_FILENAME)

	@staticmethod
	def make_key(latitude: float, longitude: float, model_id: str) -> str:
		return f"{round(float(latitude), 2):.2f},{round(float(longitude), 2):.2f}|{model_id}"

	def _load(self) -> None:
		with self._lock:
			path = self.file_path
			if not path or not os.path.isfile(path):
				self._records = {}
				return
			try:
				with open(path, "r", encoding="utf-8") as fp:
					raw = json.load(fp)
				if not isinstance(raw, dict):
					self._records = {}
					return
				now = self._clock()
				loaded: Dict[str, Dict[str, ForecastRunSnapshot]] = {}
				for key, pair in raw.items():
					if not isinstance(pair, dict):
						continue
					base_raw = pair.get("baseline")
					lat_raw = pair.get("latest")
					entry: Dict[str, ForecastRunSnapshot] = {}
					if isinstance(base_raw, dict):
						b_snap = ForecastRunSnapshot.from_dict(base_raw)
						if (now - b_snap.epoch_sec) <= MAX_SNAPSHOT_AGE_SECONDS:
							entry["baseline"] = b_snap
					if isinstance(lat_raw, dict):
						l_snap = ForecastRunSnapshot.from_dict(lat_raw)
						if (now - l_snap.epoch_sec) <= MAX_SNAPSHOT_AGE_SECONDS:
							entry["latest"] = l_snap
					if "latest" in entry and "baseline" not in entry:
						entry["baseline"] = entry["latest"]
					if entry:
						loaded[str(key)] = entry
				self._records = loaded
			except Exception:
				self._records = {}

	def _save(self) -> None:
		with self._lock:
			path = self.file_path
			if not path:
				return
			try:
				os.makedirs(os.path.dirname(path), exist_ok=True)
				tmp = f"{path}.tmp.{threading.get_ident()}"
				serializable = {
					k: {slot: snap.to_dict() for slot, snap in slots.items()}
					for k, slots in self._records.items()
				}
				with open(tmp, "w", encoding="utf-8") as fp:
					json.dump(serializable, fp, ensure_ascii=False, indent=2)
				os.replace(tmp, path)
			except Exception:
				pass

	def record_and_diff(
		self,
		report: ForecastReport,
		units: Optional[UnitPreferences] = None,
	) -> RunDiffResult:
		"""Records `report` snapshot and computes run-to-run diff against the anchored >=3h baseline."""
		now = self._clock()
		cur_snap = ForecastRunSnapshot.from_report(report, now_epoch=now)
		key = self.make_key(report.latitude, report.longitude, report.model_id)

		with self._lock:
			existing = self._records.get(key)
			if not existing or "baseline" not in existing:
				self._records[key] = {"baseline": cur_snap, "latest": cur_snap}
				self._save()
				return RunDiffResult(
					has_previous_snapshot=False,
					elapsed_hours=0.0,
					enough_time_elapsed=False,
					model_id=report.model_id,
					location_name=report.location_name,
					previous_captured_iso="",
					current_captured_iso=cur_snap.captured_iso,
					items=[],
				)

			baseline = existing["baseline"]
			prev_latest = existing.get("latest", baseline)

			# Promote `prev_latest` to `baseline` only if `prev_latest` itself represented a completed
			# >=3h model cycle relative to `baseline` AND at least `min_interval` has elapsed since `prev_latest`.
			if (
				(prev_latest.epoch_sec - baseline.epoch_sec) >= self._min_interval
				and (now - prev_latest.epoch_sec) >= self._min_interval
			):
				baseline = prev_latest

			diff = compare_run_snapshots(
				previous=baseline,
				current=cur_snap,
				units=units,
				min_interval_seconds=self._min_interval,
			)
			self._records[key] = {"baseline": baseline, "latest": cur_snap}
			self._save()
			return diff

	def get_latest_diff(
		self,
		report: ForecastReport,
		units: Optional[UnitPreferences] = None,
	) -> RunDiffResult:
		"""Evaluates diff for `report` against stored baseline without rotating slots twice."""
		key = self.make_key(report.latitude, report.longitude, report.model_id)
		now = self._clock()
		cur_snap = ForecastRunSnapshot.from_report(report, now_epoch=now)
		with self._lock:
			existing = self._records.get(key)
			if not existing or "baseline" not in existing:
				return self.record_and_diff(report, units=units)
			baseline = existing["baseline"]
			return compare_run_snapshots(
				previous=baseline,
				current=cur_snap,
				units=units,
				min_interval_seconds=self._min_interval,
			)
