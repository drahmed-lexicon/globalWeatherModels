# -*- coding: utf-8 -*-
"""Research CSV Data Exporter (`data_exporter.py`) with UTF-8 BOM (`utf-8-sig`) for Excel compatibility.

Zero external dependencies: exports Climate Trends, Historical Archive / Extreme Records,
Model Comparison, and 14-Day Ensemble tables cleanly with Arabic and English headers intact.
"""

from __future__ import annotations

import csv
import os
from typing import Any, List, Sequence

from .weather_data import ForecastReport, UnitPreferences, get_model_label, get_translator


def write_csv_utf8_bom(
	filepath: str,
	headers: Sequence[str],
	rows: Sequence[Sequence[Any]],
) -> str:
	"""Writes a UTF-8 with BOM (`utf-8-sig`) CSV file so Arabic renders cleanly in Microsoft Excel."""
	parent = os.path.dirname(os.path.abspath(filepath))
	if parent:
		os.makedirs(parent, exist_ok=True)
	with open(filepath, "w", encoding="utf-8-sig", newline="") as fp:
		writer = csv.writer(fp)
		writer.writerow(list(headers))
		for row in rows:
			writer.writerow([("" if v is None else v) for v in row])
	return filepath


def export_climate_trends_csv(
	report: Any,
	filepath: str,
	lang_preference: str = "auto",
) -> str:
	_tr, lang = get_translator(lang_preference)
	headers = (
		["العقد", "عدد السنوات", "المتوسط السنوي (°C)", "متوسط الصيف (°C)", "متوسط الشتاء (°C)", "الأمطار السنوية (مم)", "أيام >=35°", "أيام >=40°", "ليالٍ <=5°"]
		if lang == "ar"
		else ["Decade", "Years", "Annual Mean (°C)", "Summer Mean (°C)", "Winter Mean (°C)", "Annual Precip (mm)", "Days >=35°C", "Days >=40°C", "Nights <=5°C"]
	)
	rows = [
		[
			d.label,
			d.years_count,
			d.annual_mean_c,
			d.summer_mean_c,
			d.winter_mean_c,
			d.annual_precip_mm,
			d.days_ge_35c_per_yr,
			d.days_ge_40c_per_yr,
			d.nights_le_5c_per_yr,
		]
		for d in getattr(report, "decades", [])
	]
	return write_csv_utf8_bom(filepath, headers, rows)


def export_model_comparison_csv(
	reports: Sequence[ForecastReport],
	units: UnitPreferences,
	filepath: str,
	lang_preference: str = "auto",
) -> str:
	tr, lang = get_translator(lang_preference)
	headers = (
		["النموذج", "الحرارة (°C)", "المحسوسة (°C)", "الرطوبة (%)", "الرياح (كم/س)", "الضغط (hPa)", "الهطول (مم)"]
		if lang == "ar"
		else ["Model", "Temp (°C)", "Feels Like (°C)", "Humidity (%)", "Wind (km/h)", "Pressure (hPa)", "Precip (mm)"]
	)
	rows: List[List[Any]] = []
	for rep in reports:
		c = rep.current
		rows.append(
			[
				get_model_label(rep.model_id, tr),
				c.temperature_c,
				c.apparent_temperature_c,
				c.humidity_pct,
				c.wind_speed_kmh,
				c.pressure_msl_hpa,
				c.precipitation_mm,
			]
		)
	return write_csv_utf8_bom(filepath, headers, rows)


def export_ensemble_csv(
	ens_report: Any,
	filepath: str,
	lang_preference: str = "auto",
) -> str:
	_tr, lang = get_translator(lang_preference)
	headers = (
		["التاريخ", "العظمى الأدنى (°C)", "العظمى الوسيط (°C)", "العظمى الأعلى (°C)", "احتمال المطر (%)", "الثقة"]
		if lang == "ar"
		else ["Date", "Max Temp Min (°C)", "Max Temp Median (°C)", "Max Temp Max (°C)", "Rain Probability (%)", "Confidence"]
	)
	rows = []
	for d in getattr(ens_report, "days", []):
		rows.append(
			[
				getattr(d, "date", ""),
				getattr(d, "temp_max_min_c", None),
				getattr(d, "temp_max_median_c", None),
				getattr(d, "temp_max_max_c", None),
				getattr(d, "precip_prob_pct", None),
				getattr(d, "confidence_ar" if lang == "ar" else "confidence_en", ""),
			]
		)
	return write_csv_utf8_bom(filepath, headers, rows)


def export_extreme_records_csv(
	records_report: Any,
	filepath: str,
	lang_preference: str = "auto",
) -> str:
	_tr, lang = get_translator(lang_preference)
	headers = (
		["الفئة", "الترتيب", "التاريخ", "القيمة", "المصدر"]
		if lang == "ar"
		else ["Category", "Rank", "Date", "Value", "Source"]
	)
	cats = [
		("hottest_days", "أحر الأيام" if lang == "ar" else "Hottest Days"),
		("coldest_daytime_highs", "أبرد الدرجات العظمى النهارية" if lang == "ar" else "Coldest Daytime Highs"),
		("coldest_nights", "أبرد الليالي" if lang == "ar" else "Coldest Nights"),
		("wettest_days", "أغزر الأيام مطرًا" if lang == "ar" else "Wettest Days"),
		("windiest_days", "أشد الأيام رياحًا" if lang == "ar" else "Windiest Days"),
	]
	rows: List[List[Any]] = []
	for attr, label in cats:
		items = getattr(records_report, attr, None) or []
		for idx, item in enumerate(items, 1):
			rows.append(
				[
					label,
					idx,
					getattr(item, "date", ""),
					getattr(item, "value", None),
					getattr(item, "source", ""),
				]
			)
	return write_csv_utf8_bom(filepath, headers, rows)
