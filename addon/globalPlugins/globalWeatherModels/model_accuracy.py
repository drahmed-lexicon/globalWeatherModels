# -*- coding: utf-8 -*-
"""Model Accuracy Lab (`model_accuracy.py`): local forecast verification, MAE, Bias, and model leaderboard.

Zero external dependencies: records at most one forecast snapshot per day per location/model in a
persistent JSON store, verifies past forecasts against nearest-airport METAR or Open-Meteo actuals,
computes Mean Absolute Error (MAE), warm/cool Bias, and accuracy percentage over 7-day and 30-day
windows, and optionally recommends the most accurate model once >= 5 verified days exist.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone as dt_timezone
import html
import json
import os
import threading
from typing import Any, Dict, List, Optional, Sequence

from .weather_data import (
	ForecastReport,
	_build_copy_script_and_button,
	get_model_label,
	get_translator,
)

SUPPORTED_VERIFICATION_MODELS = (
	"ecmwf_ifs025",
	"gfs_global",
	"icon_global",
	"gem_global",
	"jma_seamless",
	"ukmo_seamless",
)

MIN_VERIFIED_DAYS_FOR_AUTO_SELECT = 5
MAX_STORED_RECORDS = 1500


@dataclass
class VerificationRecord:
	location_key: str
	location_name: str
	model_id: str
	target_date: str  # YYYY-MM-DD (tomorrow's forecast or today's snapshot date)
	recorded_date: str  # YYYY-MM-DD when forecast was stored
	predicted_max_c: Optional[float] = None
	predicted_min_c: Optional[float] = None
	predicted_current_c: Optional[float] = None
	actual_max_c: Optional[float] = None
	actual_min_c: Optional[float] = None
	actual_current_c: Optional[float] = None
	verification_source: str = ""  # "metar" | "open_meteo" | ""

	@property
	def is_verified(self) -> bool:
		return self.abs_error_c() is not None

	def signed_error_c(self) -> Optional[float]:
		"""Returns `predicted - actual` (positive = warm bias, negative = cool bias)."""
		diffs: List[float] = []
		if self.predicted_max_c is not None and self.actual_max_c is not None:
			diffs.append(float(self.predicted_max_c) - float(self.actual_max_c))
		if self.predicted_min_c is not None and self.actual_min_c is not None:
			diffs.append(float(self.predicted_min_c) - float(self.actual_min_c))
		if not diffs and self.predicted_current_c is not None and self.actual_current_c is not None:
			diffs.append(float(self.predicted_current_c) - float(self.actual_current_c))
		if not diffs:
			return None
		return sum(diffs) / len(diffs)

	def abs_error_c(self) -> Optional[float]:
		diffs: List[float] = []
		if self.predicted_max_c is not None and self.actual_max_c is not None:
			diffs.append(abs(float(self.predicted_max_c) - float(self.actual_max_c)))
		if self.predicted_min_c is not None and self.actual_min_c is not None:
			diffs.append(abs(float(self.predicted_min_c) - float(self.actual_min_c)))
		if not diffs and self.predicted_current_c is not None and self.actual_current_c is not None:
			diffs.append(abs(float(self.predicted_current_c) - float(self.actual_current_c)))
		if not diffs:
			return None
		return sum(diffs) / len(diffs)


@dataclass
class ModelAccuracyStats:
	model_id: str
	verified_days: int
	mae_c: float
	bias_c: float
	accuracy_pct: float
	bias_label_ar: str
	bias_label_en: str


@dataclass
class ModelAccuracyReport:
	location_key: str
	location_name: str
	window_days: int
	stats: List[ModelAccuracyStats] = field(default_factory=list)
	verified_records_count: int = 0
	pending_records_count: int = 0
	recommended_model_id: Optional[str] = None


def make_location_key(latitude: float, longitude: float) -> str:
	return f"{float(latitude):.2f},{float(longitude):.2f}"


def _classify_bias(bias_c: float) -> tuple[str, str]:
	if bias_c >= 0.6:
		return f"يميل للتسخين (+{bias_c:.1f}°)", f"Warm bias (+{bias_c:.1f}°C)"
	if bias_c <= -0.6:
		return f"يميل للتبريد ({bias_c:.1f}°)", f"Cool bias ({bias_c:.1f}°C)"
	return "متوازن تقريبًا", "Well balanced"


def _accuracy_score_from_mae(mae_c: float) -> float:
	# 0°C error -> 100%, 10°C error -> 0%
	return round(max(0.0, min(100.0, 100.0 - mae_c * 10.0)), 1)


class ModelAccuracyStore:
	"""Thread-safe persistent JSON store for daily forecast snapshots and ground-truth verification."""

	def __init__(self, storage_dir: Optional[str] = None) -> None:
		self._path: Optional[str] = (
			os.path.join(storage_dir, "model_accuracy.json")
			if storage_dir
			else None
		)
		self._lock = threading.RLock()
		self._records: List[VerificationRecord] = []
		self._load()

	def _load(self) -> None:
		with self._lock:
			if not self._path or not os.path.isfile(self._path):
				self._records = []
				return
			try:
				with open(self._path, "r", encoding="utf-8") as fp:
					raw = json.load(fp)
				items = raw.get("records", []) if isinstance(raw, dict) else []
				loaded: List[VerificationRecord] = []
				for item in items:
					if isinstance(item, dict) and item.get("location_key") and item.get("model_id"):
						loaded.append(
							VerificationRecord(
								location_key=str(item["location_key"]),
								location_name=str(item.get("location_name") or ""),
								model_id=str(item["model_id"]),
								target_date=str(item.get("target_date") or ""),
								recorded_date=str(item.get("recorded_date") or ""),
								predicted_max_c=item.get("predicted_max_c"),
								predicted_min_c=item.get("predicted_min_c"),
								predicted_current_c=item.get("predicted_current_c"),
								actual_max_c=item.get("actual_max_c"),
								actual_min_c=item.get("actual_min_c"),
								actual_current_c=item.get("actual_current_c"),
								verification_source=str(item.get("verification_source") or ""),
							)
						)
				self._records = loaded[-MAX_STORED_RECORDS:]
			except Exception:
				self._records = []

	def _save(self) -> None:
		with self._lock:
			if not self._path:
				return
			try:
				os.makedirs(os.path.dirname(self._path), exist_ok=True)
				payload = {
					"version": 1,
					"records": [asdict(r) for r in self._records[-MAX_STORED_RECORDS:]],
				}
				tmp = self._path + ".tmp"
				with open(tmp, "w", encoding="utf-8") as fp:
					json.dump(payload, fp, ensure_ascii=False, indent=2)
				os.replace(tmp, self._path)
			except Exception:
				pass

	def record_forecast_snapshot(
		self,
		report: ForecastReport,
		today_iso: Optional[str] = None,
	) -> bool:
		"""Records at most one forecast snapshot per day per `(location_key, model_id, target_date)`.

		Stores tomorrow's daily max/min forecast (if available) plus today's current temp.
		Returns True if a new snapshot was saved, False if already recorded today.
		"""
		model_id = (report.model_id or "").strip()
		if not model_id or model_id == "best_match":
			return False
		loc_key = make_location_key(report.latitude, report.longitude)
		rec_day = today_iso or datetime.now(dt_timezone.utc).strftime("%Y-%m-%d")

		target_day = rec_day
		pred_max: Optional[float] = None
		pred_min: Optional[float] = None
		if len(report.daily) >= 2 and report.daily[1].date:
			target_day = report.daily[1].date[:10]
			pred_max = report.daily[1].temp_max_c
			pred_min = report.daily[1].temp_min_c
		elif report.daily and report.daily[0].date:
			target_day = report.daily[0].date[:10]
			pred_max = report.daily[0].temp_max_c
			pred_min = report.daily[0].temp_min_c

		pred_cur = report.current.temperature_c

		with self._lock:
			for existing in self._records:
				if (
					existing.location_key == loc_key
					and existing.model_id == model_id
					and existing.target_date == target_day
					and existing.recorded_date == rec_day
				):
					return False

			self._records.append(
				VerificationRecord(
					location_key=loc_key,
					location_name=report.location_name,
					model_id=model_id,
					target_date=target_day,
					recorded_date=rec_day,
					predicted_max_c=pred_max,
					predicted_min_c=pred_min,
					predicted_current_c=pred_cur,
				)
			)
			self._records = self._records[-MAX_STORED_RECORDS:]
			self._save()
			return True

	def verify_actuals(
		self,
		location_key: str,
		target_date: str,
		actual_max_c: Optional[float] = None,
		actual_min_c: Optional[float] = None,
		actual_current_c: Optional[float] = None,
		source: str = "metar",
	) -> int:
		"""Fills ground-truth actuals into matching pending records. Returns count updated."""
		updated = 0
		with self._lock:
			for rec in self._records:
				if rec.location_key != location_key or rec.target_date != target_date:
					continue
				changed = False
				if actual_max_c is not None and rec.actual_max_c is None:
					rec.actual_max_c = float(actual_max_c)
					changed = True
				if actual_min_c is not None and rec.actual_min_c is None:
					rec.actual_min_c = float(actual_min_c)
					changed = True
				if actual_current_c is not None and rec.actual_current_c is None:
					rec.actual_current_c = float(actual_current_c)
					changed = True
				if changed:
					rec.verification_source = source
					updated += 1
			if updated:
				self._save()
		return updated

	def compute_leaderboard(
		self,
		location_key: str,
		location_name: str = "",
		window_days: int = 30,
		reference_date: Optional[date] = None,
	) -> ModelAccuracyReport:
		ref = reference_date or datetime.now(dt_timezone.utc).date()
		cutoff = (ref - timedelta(days=max(1, int(window_days)))).isoformat()

		by_model_abs: Dict[str, List[float]] = {}
		by_model_signed: Dict[str, List[float]] = {}
		verified_count = 0
		pending_count = 0

		with self._lock:
			for rec in self._records:
				if rec.location_key != location_key:
					continue
				if rec.target_date < cutoff:
					continue
				if not location_name and rec.location_name:
					location_name = rec.location_name
				err_abs = rec.abs_error_c()
				err_signed = rec.signed_error_c()
				if err_abs is not None and err_signed is not None:
					verified_count += 1
					by_model_abs.setdefault(rec.model_id, []).append(err_abs)
					by_model_signed.setdefault(rec.model_id, []).append(err_signed)
				else:
					pending_count += 1

		stats: List[ModelAccuracyStats] = []
		for model_id, abs_list in by_model_abs.items():
			signed_list = by_model_signed[model_id]
			mae = round(sum(abs_list) / len(abs_list), 2)
			bias = round(sum(signed_list) / len(signed_list), 2)
			b_ar, b_en = _classify_bias(bias)
			stats.append(
				ModelAccuracyStats(
					model_id=model_id,
					verified_days=len(abs_list),
					mae_c=mae,
					bias_c=bias,
					accuracy_pct=_accuracy_score_from_mae(mae),
					bias_label_ar=b_ar,
					bias_label_en=b_en,
				)
			)

		stats.sort(key=lambda s: (s.mae_c, -s.verified_days, s.model_id))

		eligible = [s for s in stats if s.verified_days >= MIN_VERIFIED_DAYS_FOR_AUTO_SELECT]
		recommended = eligible[0].model_id if eligible else None

		return ModelAccuracyReport(
			location_key=location_key,
			location_name=location_name or location_key,
			window_days=window_days,
			stats=stats,
			verified_records_count=verified_count,
			pending_records_count=pending_count,
			recommended_model_id=recommended,
		)


def format_accuracy_spoken(report: ModelAccuracyReport, lang_preference: str = "auto") -> str:
	tr, lang = get_translator(lang_preference)
	if not report.stats:
		if lang == "ar":
			return (
				f"مختبر دقة النماذج لـ {report.location_name}: السجل ما زال يجمع عيناته الأولى "
				f"({report.pending_records_count} لقطات توقع بانتظار التحقق الفعلي)."
			)
		return (
			f"Model Accuracy Lab for {report.location_name}: still collecting initial samples "
			f"({report.pending_records_count} forecast snapshots pending verification)."
		)
	top = report.stats[0]
	top_lbl = get_model_label(top.model_id, tr)
	if lang == "ar":
		return (
			f"أدق نموذج حاليًا لـ {report.location_name} خلال آخر {report.window_days} يومًا هو {top_lbl} "
			f"بمتوسط خطأ {top.mae_c:.1f} درجة مئوية ودقة {top.accuracy_pct:.0f}% ({top.verified_days} أيام تحقق)."
		)
	return (
		f"Most accurate model for {report.location_name} over the last {report.window_days} days: {top_lbl}, "
		f"MAE {top.mae_c:.1f}°C, accuracy {top.accuracy_pct:.0f}% ({top.verified_days} verified days)."
	)


def format_accuracy_text(report: ModelAccuracyReport, lang_preference: str = "auto") -> str:
	tr, lang = get_translator(lang_preference)
	title = (
		f"مختبر دقة النماذج العالمية (أيهما أدق لمدينتك؟) — {report.location_name}"
		if lang == "ar"
		else f"Model Accuracy Lab (Which Model Is Most Accurate?) — {report.location_name}"
	)
	lines = [f"=== {title} ===", format_accuracy_spoken(report, lang_preference), ""]
	if not report.stats:
		lines.append(
			"نصيحة: يتم حفظ لقطات التوقعات تلقائيًا يوميًا ومقارنتها برصد أقرب مطار (METAR) أو التحقق اليومي في اليوم التالي."
			if lang == "ar"
			else "Tip: Forecast snapshots are saved daily and verified against nearest-airport METAR or daily actuals the next day."
		)
		return "\n".join(lines)

	for rank, st in enumerate(report.stats, 1):
		lbl = get_model_label(st.model_id, tr)
		b_txt = st.bias_label_ar if lang == "ar" else st.bias_label_en
		if lang == "ar":
			lines.append(
				f"{rank}. {lbl}: متوسط الخطأ MAE {st.mae_c:.2f}°C | الدقة {st.accuracy_pct:.1f}% | "
				f"الانحياز {st.bias_c:+.2f}°C ({b_txt}) | {st.verified_days} يوم تحقق"
			)
		else:
			lines.append(
				f"{rank}. {lbl}: MAE {st.mae_c:.2f}°C | Accuracy {st.accuracy_pct:.1f}% | "
				f"Bias {st.bias_c:+.2f}°C ({b_txt}) | {st.verified_days} verified days"
			)
	return "\n".join(lines)


def format_accuracy_html(report: ModelAccuracyReport, lang_preference: str = "auto") -> str:
	tr, lang = get_translator(lang_preference)
	direction = "rtl" if lang == "ar" else "ltr"
	e = html.escape
	title = (
		f"مختبر دقة النماذج العالمية — {report.location_name}"
		if lang == "ar"
		else f"Global Model Accuracy Lab — {report.location_name}"
	)
	plain = format_accuracy_text(report, lang_preference)
	parts = [
		f"<h1>{e(title)}</h1>",
		f"<p><strong>{e(format_accuracy_spoken(report, lang_preference))}</strong></p>",
		_build_copy_script_and_button(plain, tr),
	]
	if report.stats:
		rows = []
		for rank, st in enumerate(report.stats, 1):
			lbl = get_model_label(st.model_id, tr)
			b_txt = st.bias_label_ar if lang == "ar" else st.bias_label_en
			rows.append(
				"<tr>"
				f"<td>{rank}</td>"
				f"<th scope=\"row\">{e(lbl)}</th>"
				f"<td>{st.mae_c:.2f} °C</td>"
				f"<td>{st.accuracy_pct:.1f}%</td>"
				f"<td>{st.bias_c:+.2f} °C ({e(b_txt)})</td>"
				f"<td>{st.verified_days}</td>"
				"</tr>"
			)
		parts.append(
			f"<table border=\"1\"><caption>{'لوحة ترتيب النماذج' if lang == 'ar' else 'Model Accuracy Leaderboard'} ({report.window_days}d)</caption>"
			"<thead><tr>"
			f"<th scope=\"col\">{'الترتيب' if lang == 'ar' else 'Rank'}</th>"
			f"<th scope=\"col\">{'النموذج' if lang == 'ar' else 'Model'}</th>"
			f"<th scope=\"col\">{'متوسط الخطأ (MAE)' if lang == 'ar' else 'MAE'}</th>"
			f"<th scope=\"col\">{'الدقة' if lang == 'ar' else 'Accuracy'}</th>"
			f"<th scope=\"col\">{'الانحياز (Bias)' if lang == 'ar' else 'Bias'}</th>"
			f"<th scope=\"col\">{'أيام التحقق' if lang == 'ar' else 'Verified Days'}</th>"
			f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
		)
	else:
		note = (
			"لم تكتمل بعد عينات التحقق (يُحفظ توقع الغد تلقائيًا يوميًا ويُقارن بالرصد الفعلي عند حلوله). "
			"يمكنك أيضًا تسجيل لقطة تحقق فورية من مركز القيادة أو اختصار Shift+A."
			if lang == "ar"
			else "Verification samples are still being collected (tomorrow's forecast is recorded daily and verified against actuals). "
			"You can also capture an immediate verification snapshot anytime."
		)
		parts.append(f"<p>{e(note)}</p>")

	return (
		f"<!DOCTYPE html><html lang=\"{lang}\" dir=\"{direction}\"><head><meta charset=\"utf-8\">"
		f"<title>{e(title)}</title></head><body>{''.join(parts)}</body></html>"
	)
