"""Unified Command Hub dialog and live command filter for Global Weather Models."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Callable, List, Optional, Sequence, Tuple

try:
	import addonHandler  # type: ignore

	addonHandler.initTranslation()
except Exception:
	import builtins

	if "_" not in builtins.__dict__:
		def _(msg: str) -> str:
			return msg

from .doc_help import bind_f1_help
from .weather_data import WEATHER_MODELS, get_model_label, translate_ui

_MODULE_ADDON_GETTEXT = _


def _(msg: str) -> str:
	return translate_ui(msg, _MODULE_ADDON_GETTEXT)


try:
	import wx  # type: ignore

	HAS_WX = True
except ImportError:
	wx = None  # type: ignore
	HAS_WX = False

_ARABIC_DIACRITICS_RE = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]")


@dataclass(frozen=True)
class HubCommandItem:
	action_id: str
	category: str
	title: str
	shortcut: str
	description: str
	search_tags: Tuple[str, ...] = ()

	def display_label(self) -> str:
		if self.shortcut:
			return f"{self.title} ({self.shortcut}) — {self.category}"
		return f"{self.title} — {self.category}"


def _normalize_search_text(text: str) -> str:
	s = _ARABIC_DIACRITICS_RE.sub("", (text or "").strip().lower())
	s = (
		s.replace("أ", "ا")
		.replace("إ", "ا")
		.replace("آ", "ا")
		.replace("ى", "ي")
		.replace("ة", "ه")
		.replace("ؤ", "و")
		.replace("ئ", "ي")
	)
	return " ".join(s.split())


def build_hub_catalog() -> List[HubCommandItem]:
	cat_forecasts = _("Current & Forecasts")
	cat_special = _("Radar, Alerts & Specialized")
	cat_audio = _("Broadcast, AI & Audio")
	cat_manage = _("History, Travel & Management")

	return [
		HubCommandItem(
			action_id="speak_weather",
			category=cat_forecasts,
			title=_("Speak Current Weather"),
			shortcut="W / Space / Enter",
			description=_("Speaks current conditions for the active location and model with weather sound."),
			search_tags=("طقس", "حالي", "نطق", "weather", "current", "speak"),
		),
		HubCommandItem(
			action_id="detailed_report",
			category=cat_forecasts,
			title=_("Detailed Hourly & 7-Day Report"),
			shortcut="D",
			description=_("Opens the full hourly (24-48h) and 7-day forecast in Browse Mode."),
			search_tags=("تفصيلي", "ساعي", "يومي", "تقرير", "detailed", "hourly", "daily", "forecast"),
		),
		HubCommandItem(
			action_id="weekly_outlook",
			category=cat_forecasts,
			title=_("7-Day Global Models Outlook"),
			shortcut="F",
			description=_("Detects major weather events and model consensus across the next 7 days."),
			search_tags=("اسبوع", "نشره اسبوعيه", "توقعات", "weekly", "outlook"),
		),
		HubCommandItem(
			action_id="ensemble_forecast",
			category=cat_forecasts,
			title=_("14-Day Ensemble Probabilities"),
			shortcut="N",
			description=_("Shows 51-member precipitation probability and temperature spread for 14 days."),
			search_tags=("مجموعات", "احتمالات", "مئويه", "14 يوم", "ensemble", "probability", "spread"),
		),
		HubCommandItem(
			action_id="regional_bulletin",
			category=cat_audio,
			title=_("National & Regional Broadcast Weather Bulletin"),
			shortcut="Shift+N",
			description=_(
				"Generates a comprehensive AI or local TV/radio-style bulletin for any country (e.g. Egypt, Saudi Arabia) or world region with narration and MP3 podcast export."
			),
			search_tags=(
				"نشره",
				"وطنيه",
				"اقليميه",
				"دوله",
				"اقليم",
				"مصر",
				"السعوديه",
				"الخليج",
				"الشرق الاوسط",
				"اوروبا",
				"national",
				"regional",
				"country",
				"broadcast",
				"bulletin",
				"egypt",
				"middle east",
			),
		),
		HubCommandItem(
			action_id="compare_models",
			category=cat_forecasts,
			title=_("Compare Global Weather Models"),
			shortcut="C",
			description=_("Compares ECMWF, GFS, ICON, GEM, JMA, and UKMO side-by-side in Browse Mode."),
			search_tags=("مقارنه", "نماذج", "اوروبي", "امريكي", "compare", "models", "ecmwf", "gfs", "icon"),
		),
		HubCommandItem(
			action_id="run_diff_climate",
			category=cat_forecasts,
			title=_("Model Run Changes & 10-Year Normals"),
			shortcut="I",
			description=_("Shows latest NWP run-to-run changes and comparison with 10-year climate normals."),
			search_tags=("تغير", "تحديث", "معدل", "مناخي", "شذوذ", "diff", "climate", "normals", "anomaly"),
		),
		HubCommandItem(
			action_id="radar_nowcast",
			category=cat_special,
			title=_("Directional Weather Radar (8 Compass Sectors)"),
			shortcut="Z",
			description=_("Scans 8 directions (~40 km) with stereo audio direction and arrival ETA."),
			search_tags=("رادار", "امطار", "عواصف", "اتجاه", "سماعه", "radar", "storm", "nowcast", "direction"),
		),
		HubCommandItem(
			action_id="auto_detect_location",
			category=cat_manage,
			title=_("Detect My Precise Location Now"),
			shortcut="Shift+L",
			description=_("Detects your current location via Windows Location (with IP fallback) and sets it active."),
			search_tags=("موقعي", "تحديد الموقع", "تلقائي", "gps", "location", "detect", "auto"),
		),
		HubCommandItem(
			action_id="metar_airport",
			category=cat_special,
			title=_("Live Airport METAR Ground Truth"),
			shortcut="Shift+M",
			description=_("Compares live AviationWeather METAR from the nearest airport against the active NWP model."),
			search_tags=("مطار", "ميتار", "رصد حي", "طيران", "metar", "airport", "icao", "aviation"),
		),
		HubCommandItem(
			action_id="best_time_finder",
			category=cat_forecasts,
			title=_("Best Time for Outdoor & Road Travel"),
			shortcut="Shift+B",
			description=_("Finds the best 2-3 hour windows over the next 24-48h for walking, sports, and road travel."),
			search_tags=("افضل وقت", "خروج", "مشي", "رياضه", "سفر", "قياده", "best time", "window", "outdoor", "travel"),
		),
		HubCommandItem(
			action_id="space_weather_planets",
			category=cat_special,
			title=_("Space Weather, Planets & Meteor Showers"),
			shortcut="Y",
			description=_("Shows NOAA SWPC Kp-Index solar storms, visible bright planets tonight, and next meteor shower."),
			search_tags=("فضاء", "شمس", "كواكب", "شهب", "فلك", "space weather", "kp", "planets", "meteor", "astronomy"),
		),
		HubCommandItem(
			action_id="flood_monitor",
			category=cat_special,
			title=_("River Discharge & Flood Monitor (GloFAS)"),
			shortcut="Shift+O",
			description=_("Monitors 14-day river discharge and flood warnings via Open-Meteo GloFAS."),
			search_tags=("انهار", "نهر", "فيضان", "سيول", "تدفق", "river", "flood", "discharge", "glofas"),
		),
		HubCommandItem(
			action_id="activity_indexes",
			category=cat_special,
			title=_("Daily Activity Indexes (Driving, Allergy, Outdoor)"),
			shortcut="J",
			description=_("Scores road driving, allergy/respiratory, and outdoor sports (0-100) for today and tomorrow."),
			search_tags=("مؤشر", "انشطه", "قياده", "سفر", "حساسيه", "ربو", "رياضه", "driving", "allergy", "outdoor", "activity"),
		),
		HubCommandItem(
			action_id="air_quality",
			category=cat_special,
			title=_("Air Quality & Dust Storm Forecast"),
			shortcut="A",
			description=_("Displays AQI, PM2.5/PM10 particulates, pollen, and 48-hour desert dust warnings."),
			search_tags=("غبار", "اتربه", "جوده الهواء", "تلوث", "عاصفه ترابيه", "dust", "air", "aqi", "pm10", "pm2.5"),
		),
		HubCommandItem(
			action_id="marine_weather",
			category=cat_special,
			title=_("Marine Weather, Waves & Coastal Tides"),
			shortcut="O",
			description=_("Shows Douglas sea state, wave height/period, swell, and high/low coastal tides."),
			search_tags=("بحر", "امواج", "مد", "جزر", "ملاحه", "شاطئ", "marine", "sea", "wave", "tide"),
		),
		HubCommandItem(
			action_id="astronomy_report",
			category=cat_special,
			title=_("Astronomy, Moon Distance, Hijri Date & Eclipses"),
			shortcut="Y",
			description=_("Shows moon phase and distance, Hijri date, upcoming eclipses, and night sky quality."),
			search_tags=("فلك", "قمر", "هلال", "هجري", "خسوف", "كسوف", "نجوم", "astronomy", "moon", "hijri", "eclipse"),
		),
		HubCommandItem(
			action_id="severe_alerts",
			category=cat_special,
			title=_("Severe Weather & Eclipse Alerts"),
			shortcut="E",
			description=_("Scans active severe storms, rapid pressure drops, wind gusts, dust, and eclipses."),
			search_tags=("تنبيه", "انذار", "عاصفه", "خطر", "alert", "severe", "warning"),
		),
		HubCommandItem(
			action_id="toggle_quiet_hours",
			category=cat_special,
			title=_("Toggle Quiet Hours (Do Not Disturb)"),
			shortcut="Shift+Q",
			description=_(
				"Quickly enables or disables Quiet Hours alert suppression while respecting critical emergency overrides."
			),
			search_tags=(
				"هدوء",
				"ساعات الهدوء",
				"عدم الازعاج",
				"كتم",
				"تنبيهات",
				"quiet",
				"quiet hours",
				"dnd",
				"do not disturb",
				"mute",
			),
		),
		HubCommandItem(
			action_id="on_this_day",
			category=cat_manage,
			title=_("On This Day (1, 10 & 50 Years Ago)"),
			shortcut="Shift+Y",
			description=_(
				"Compares today's weather with the exact same calendar date 1, 10, and 50 years ago via ERA5."
			),
			search_tags=(
				"مثل هذا اليوم",
				"تاريخ",
				"مقارنه",
				"سنوات",
				"قبل 10",
				"قبل 50",
				"on this day",
				"history",
				"years ago",
				"era5",
			),
		),
		HubCommandItem(
			action_id="rerun_first_run_wizard",
			category=cat_manage,
			title=_("Run Quick Setup Wizard"),
			shortcut="",
			description=_(
				"Re-opens the 3-step welcome wizard to configure location, optional audio packs, broadcast style, and quiet hours."
			),
			search_tags=(
				"معالج",
				"اعداد",
				"اول تشغيل",
				"ترحيب",
				"wizard",
				"setup",
				"first run",
				"welcome",
			),
		),
		HubCommandItem(
			action_id="earthquake_monitor",
			category=cat_special,
			title=_("Earthquake Monitor (USGS & EMSC + Archive)"),
			shortcut="Shift+E",
			description=_(
				"Monitors nearby, major global, and historical earthquakes since 1900 with tsunami alerts and seismic audio."
			),
			search_tags=(
				"زلزال",
				"زلازل",
				"هزه",
				"هزات",
				"تسونامي",
				"ريختر",
				"رصد الزلازل",
				"earthquake",
				"earthquakes",
				"quake",
				"seismic",
				"tsunami",
			),
		),
		HubCommandItem(
			action_id="model_accuracy_lab",
			category=cat_forecasts,
			title=_("Model Accuracy Lab (Which Model Is Most Accurate?)"),
			shortcut="Shift+A",
			description=_(
				"Ranks global NWP models by MAE and bias for your city using verified airport METAR and actual observations."
			),
			search_tags=(
				"دقه",
				"ادق",
				"مختبر",
				"نماذج",
				"انحياز",
				"accuracy",
				"mae",
				"bias",
				"leaderboard",
				"verification",
			),
		),
		HubCommandItem(
			action_id="disasters_monitor",
			category=cat_special,
			title=_("Global Natural Disasters, Cyclones & Volcanoes"),
			shortcut="Shift+D",
			description=_(
				"Tracks open cyclones, volcanoes, wildfires, and floods worldwide via NASA EONET v3 and GDACS RSS."
			),
			search_tags=(
				"كوارث",
				"اعصار",
				"اعاصير",
				"بركان",
				"براكين",
				"حرائق",
				"فيضانات",
				"disaster",
				"disasters",
				"cyclone",
				"volcano",
				"wildfire",
				"eonet",
				"gdacs",
			),
		),
		HubCommandItem(
			action_id="prayer_twilight_iss",
			category=cat_special,
			title=_("Prayer Times, Astronomical Twilight & Live ISS"),
			shortcut="Shift+P",
			description=_(
				"Shows offline five daily prayer times, civil/nautical/astronomical twilight, and live ISS location."
			),
			search_tags=(
				"صلاه",
				"مواقيت",
				"فجر",
				"مغرب",
				"شفق",
				"محطه الفضاء",
				"prayer",
				"twilight",
				"fajr",
				"maghrib",
				"iss",
				"space station",
			),
		),
		HubCommandItem(
			action_id="sources_diagnostics",
			category=cat_manage,
			title=_("Data Sources Health Diagnostics"),
			shortcut="Shift+H",
			description=_(
				"Checks all weather, seismic, disaster, ISS, Windows Location, and AI API sources in parallel with latency."
			),
			search_tags=(
				"فحص",
				"مصادر",
				"صحه",
				"تشخيص",
				"اتصال",
				"diagnostics",
				"health",
				"status",
				"latency",
				"sources",
			),
		),
		HubCommandItem(
			action_id="climate_trends",
			category=cat_manage,
			title=_("City Climate Change Trends Across Decades (1940–Present)"),
			shortcut="Shift+C",
			description=_(
				"Analyzes decade warming rate (°C/decade), summer/winter trends, extreme heat days, precipitation shift, and audio curve."
			),
			search_tags=(
				"مناخ",
				"تغير مناخي",
				"عقود",
				"احترار",
				"1940",
				"climate",
				"warming",
				"trends",
				"decades",
			),
		),
		HubCommandItem(
			action_id="generate_podcast",
			category=cat_audio,
			title=_("Generate & Save Personal Weather Podcast Now (MP3)"),
			shortcut="Shift+K",
			description=_(
				"Generates a complete human-voice MP3 weather podcast episode (with optional background music) to your podcast folder."
			),
			search_tags=(
				"بودكاست",
				"حلقه",
				"صوتي",
				"mp3",
				"podcast",
				"episode",
				"audio",
			),
		),
		HubCommandItem(
			action_id="export_latest_csv",
			category=cat_manage,
			title=_("Export Latest Table to CSV (UTF-8 Excel)"),
			shortcut="",
			description=_(
				"Exports the latest Climate Trends, Model Comparison, Ensemble, or Historical Records table to UTF-8 BOM CSV."
			),
			search_tags=(
				"تصدير",
				"اكسل",
				"جدول",
				"csv",
				"export",
				"excel",
				"table",
			),
		),
		HubCommandItem(
			action_id="weather_bulletin",
			category=cat_audio,
			title=_("Broadcast Weather Bulletin (Text)"),
			shortcut="B",
			description=_("Generates a TV/radio style synoptic bulletin with 500/850hPa and pressure analysis."),
			search_tags=("نشره", "اخباريه", "مفصله", "تقرير جوي", "bulletin", "broadcast", "synoptic"),
		),
		HubCommandItem(
			action_id="narrate_bulletin",
			category=cat_audio,
			title=_("Narrate Bulletin (Human Voice + Music)"),
			shortcut="V",
			description=_("Reads the detailed bulletin aloud using the online neural human announcer and music bed."),
			search_tags=("مذيع", "صوت بشري", "موسيقى", "استماع", "narrate", "voice", "tts", "announcer"),
		),
		HubCommandItem(
			action_id="narrate_current",
			category=cat_audio,
			title=_("Narrate Current Weather (Human Voice)"),
			shortcut="Shift+V",
			description=_("Speaks current conditions briefly with the online neural announcer voice."),
			search_tags=("مذيع", "حالي", "صوت بشري", "narrate", "current"),
		),
		HubCommandItem(
			action_id="weather_qa",
			category=cat_audio,
			title=_("Ask Gemini AI About Weather"),
			shortcut="Q",
			description=_("Opens an interactive Q&A window powered by Gemini using live and historical weather data."),
			search_tags=("سؤال", "اسال", "ذكاء", "جيميناي", "gemini", "ask", "qa", "ai"),
		),
		HubCommandItem(
			action_id="sonification",
			category=cat_audio,
			title=_("Audio Curve Sonification"),
			shortcut="G",
			description=_("Plays 24-48h temperature, pressure, rain, wind, and dust curves as musical tones."),
			search_tags=("منحنى", "الحان", "نغمات", "تمثيل صوتي", "sonification", "curve", "audio"),
		),
		HubCommandItem(
			action_id="pause_narrator",
			category=cat_audio,
			title=_("Pause / Resume Narrator & Music"),
			shortcut="P",
			description=_("Pauses or resumes the active human voice narrator and background music together."),
			search_tags=("ايقاف مؤقت", "استئناف", "pause", "resume"),
		),
		HubCommandItem(
			action_id="stop_sound",
			category=cat_audio,
			title=_("Stop All Weather Audio"),
			shortcut="X / Escape",
			description=_("Immediately stops human voice narration, background music, weather sounds, and curves."),
			search_tags=("ايقاف", "صمت", "stop", "mute"),
		),
		HubCommandItem(
			action_id="save_mp3",
			category=cat_audio,
			title=_("Save Last Broadcast Audio"),
			shortcut="K",
			description=_("Exports the latest narrated bulletin (with or without music) as WAV or MP3."),
			search_tags=("حفظ", "تصدير", "صوت", "save", "mp3", "wav"),
		),
		HubCommandItem(
			action_id="toggle_sounds",
			category=cat_audio,
			title=_("Toggle Weather Sound Effects"),
			shortcut="S",
			description=_("Quickly turns ambient weather sound effects on or off."),
			search_tags=("مؤثرات", "اصوات", "sound", "toggle"),
		),
		HubCommandItem(
			action_id="historical_archive",
			category=cat_manage,
			title=_("Historical Weather Archive (1940+ & Pre-1940)"),
			shortcut="U",
			description=_("Explore any historical date (ERA5 or NOAA GHCN pre-1940), causes, and extreme records."),
			search_tags=("تاريخ", "ارشيف", "قديم", "قياسي", "1940", "history", "historical", "archive", "ghcn"),
		),
		HubCommandItem(
			action_id="travel_planner",
			category=cat_manage,
			title=_("City Comparison & Travel Weather Planner"),
			shortcut="T",
			description=_("Compares weather across saved cities or along a multi-city travel route."),
			search_tags=("سفر", "رحله", "طريق", "مدن", "travel", "route", "cities"),
		),
		HubCommandItem(
			action_id="manage_locations",
			category=cat_manage,
			title=_("Manage & Search Locations"),
			shortcut="L",
			description=_("Search cities worldwide, enter coordinates, set default, or remove saved places."),
			search_tags=("مواقع", "مدن", "بحث", "احداثيات", "locations", "search", "manage"),
		),
		HubCommandItem(
			action_id="cycle_model",
			category=cat_manage,
			title=_("Switch Next Global Weather Model"),
			shortcut="M",
			description=_("Cycles active NWP model (Best Match, ECMWF, GFS, ICON, GEM, JMA, UKMO)."),
			search_tags=("تبديل", "نموذج", "model", "switch", "cycle"),
		),
		HubCommandItem(
			action_id="force_refresh",
			category=cat_manage,
			title=_("Force Refresh Weather Data"),
			shortcut="R",
			description=_("Bypasses the 10-minute memory cache and fetches fresh data from Open-Meteo."),
			search_tags=("تحديث", "انعاش", "refresh", "cache"),
		),
		HubCommandItem(
			action_id="copy_last_report",
			category=cat_manage,
			title=_("Copy Latest Report to Clipboard"),
			shortcut="",
			description=_("Copies the most recent weather or comparison report to the clipboard."),
			search_tags=("نسخ", "حافظه", "copy", "clipboard"),
		),
		HubCommandItem(
			action_id="open_settings",
			category=cat_manage,
			title=_("Open Add-on Settings"),
			shortcut="",
			description=_("Opens Global Weather Models settings panel inside NVDA Settings."),
			search_tags=("اعدادات", "خيارات", "تفضيلات", "تحديث", "نسخ احتياطي", "settings", "backup", "update"),
		),
		HubCommandItem(
			action_id="check_updates",
			category=cat_manage,
			title=_("Check for Add-on Updates Now"),
			shortcut="",
			description=_("Checks GitHub Releases for a newer Global Weather Models version and installs in one click."),
			search_tags=("تحديث", "تحديثات", "اصدار", "جديد", "update", "updates", "upgrade", "release"),
		),
		HubCommandItem(
			action_id="open_help",
			category=cat_manage,
			title=_("Open Add-on User Guide (F1)"),
			shortcut="F1",
			description=_("Opens the localized Global Weather Models user guide (readme.html) in your default browser."),
			search_tags=("دليل", "مساعدة", "توثيق", "readme", "help", "guide", "documentation", "f1"),
		),
	]


def filter_hub_commands(items: Sequence[HubCommandItem], query: str) -> List[HubCommandItem]:
	norm_q = _normalize_search_text(query)
	if not norm_q:
		return list(items)
	tokens = [tok for tok in norm_q.split(" ") if tok]
	matched: List[HubCommandItem] = []
	for item in items:
		haystack = _normalize_search_text(
			" ".join(
				[
					item.title,
					item.category,
					item.shortcut,
					item.description,
					" ".join(item.search_tags),
				]
			)
		)
		if all(tok in haystack for tok in tokens):
			matched.append(item)
	return matched


if HAS_WX:

	class WeatherCommandHubDialog(wx.Dialog):
		"""Accessible quick-launch Command Hub for all Global Weather Models tools."""

		def __init__(
			self,
			parent: Optional[wx.Window],
			store: Any,
			on_execute_action: Callable[[str], None],
			on_open_settings: Optional[Callable[[], None]] = None,
		) -> None:
			super().__init__(
				parent,
				title=_("Global Weather Models — Command Hub"),
				style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
			)
			self._store = store
			self._on_execute_action = on_execute_action
			self._on_open_settings = on_open_settings
			self._catalog: List[HubCommandItem] = build_hub_catalog()
			self._filtered: List[HubCommandItem] = list(self._catalog)
			self._locations = list(self._store.list_locations())
			self._model_ids = [m_id for m_id, _lbl in WEATHER_MODELS]

			main_sizer = wx.BoxSizer(wx.VERTICAL)
			pad = 10

			# Top quick-switchers for Active Location & Active Model
			quick_box = wx.StaticBox(self, label=_("Active Context"))
			quick_sizer = wx.StaticBoxSizer(quick_box, wx.HORIZONTAL)

			loc_lbl = wx.StaticText(self, label=_("Active &location:"))
			self.location_choice = wx.Choice(
				self,
				choices=[loc.display_name() for loc in self._locations]
				or [_("No saved locations")],
			)
			if self._locations:
				active_loc = self._store.get_active_location()
				active_idx = 0
				if active_loc is not None:
					for idx, loc in enumerate(self._locations):
						if loc.id == active_loc.id:
							active_idx = idx
							break
				self.location_choice.SetSelection(active_idx)
			else:
				self.location_choice.SetSelection(0)
				self.location_choice.Enable(False)

			model_lbl = wx.StaticText(self, label=_("Active &model:"))
			self.model_choice = wx.Choice(
				self,
				choices=[get_model_label(m_id) for m_id in self._model_ids],
			)
			active_model = self._store.active_model
			self.model_choice.SetSelection(
				self._model_ids.index(active_model) if active_model in self._model_ids else 0
			)

			quick_sizer.Add(loc_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
			quick_sizer.Add(self.location_choice, 1, wx.EXPAND | wx.RIGHT, 12)
			quick_sizer.Add(model_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
			quick_sizer.Add(self.model_choice, 1, wx.EXPAND)
			main_sizer.Add(quick_sizer, 0, wx.EXPAND | wx.ALL, pad)

			# Search filter input (takes initial keyboard focus)
			search_row = wx.BoxSizer(wx.HORIZONTAL)
			search_lbl = wx.StaticText(self, label=_("&Search tools (Arabic or English):"))
			self.search_ctrl = wx.TextCtrl(self, style=wx.TE_PROCESS_ENTER)
			search_row.Add(search_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
			search_row.Add(self.search_ctrl, 1, wx.EXPAND)
			main_sizer.Add(search_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, pad)

			# Categorized commands list
			list_lbl = wx.StaticText(self, label=_("&Tools & reports (press Enter to run):"))
			main_sizer.Add(list_lbl, 0, wx.LEFT | wx.RIGHT, pad)
			self.commands_list = wx.ListBox(self, size=(620, 300), style=wx.LB_SINGLE)
			main_sizer.Add(self.commands_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, pad)

			# Description readout
			self.detail_label = wx.StaticText(self, label="")
			main_sizer.Add(self.detail_label, 0, wx.EXPAND | wx.ALL, pad)

			# Action buttons
			btn_row = wx.BoxSizer(wx.HORIZONTAL)
			self.execute_btn = wx.Button(self, wx.ID_OK, label=_("&Execute Selected"))
			self.execute_btn.SetDefault()
			self.settings_btn = wx.Button(self, label=_("Se&ttings..."))
			self.close_btn = wx.Button(self, wx.ID_CANCEL, label=_("&Close"))
			btn_row.Add(self.execute_btn, 0, wx.RIGHT, 8)
			btn_row.Add(self.settings_btn, 0, wx.RIGHT, 8)
			btn_row.AddStretchSpacer()
			btn_row.Add(self.close_btn, 0)
			main_sizer.Add(btn_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, pad)

			self.SetSizerAndFit(main_sizer)
			self.SetMinSize((640, 480))
			self.CentreOnParent()
			bind_f1_help(self)

			# Event bindings
			self.location_choice.Bind(wx.EVT_CHOICE, self._on_location_changed)
			self.model_choice.Bind(wx.EVT_CHOICE, self._on_model_changed)
			self.search_ctrl.Bind(wx.EVT_TEXT, self._on_search_changed)
			self.search_ctrl.Bind(wx.EVT_TEXT_ENTER, self._on_execute_clicked)
			self.search_ctrl.Bind(wx.EVT_KEY_DOWN, self._on_search_key_down)
			self.commands_list.Bind(wx.EVT_LISTBOX, self._on_list_selection_changed)
			self.commands_list.Bind(wx.EVT_LISTBOX_DCLICK, self._on_execute_clicked)
			self.commands_list.Bind(wx.EVT_KEY_DOWN, self._on_list_key_down)
			self.execute_btn.Bind(wx.EVT_BUTTON, self._on_execute_clicked)
			self.settings_btn.Bind(wx.EVT_BUTTON, self._on_settings_clicked)
			self.close_btn.Bind(wx.EVT_BUTTON, self._on_close_clicked)
			self.Bind(wx.EVT_CLOSE, self._on_window_close)

			self._refresh_list()
			wx.CallAfter(self.search_ctrl.SetFocus)

		def _on_location_changed(self, event: wx.Event) -> None:
			idx = self.location_choice.GetSelection()
			if 0 <= idx < len(self._locations):
				self._store.set_active_location(self._locations[idx].id)

		def _on_model_changed(self, event: wx.Event) -> None:
			idx = self.model_choice.GetSelection()
			if 0 <= idx < len(self._model_ids):
				self._store.active_model = self._model_ids[idx]

		def _refresh_list(self) -> None:
			query = self.search_ctrl.GetValue()
			self._filtered = filter_hub_commands(self._catalog, query)
			self.commands_list.Set([item.display_label() for item in self._filtered])
			if self._filtered:
				self.commands_list.SetSelection(0)
				self.execute_btn.Enable(True)
			else:
				self.execute_btn.Enable(False)
			self._update_detail()

		def _update_detail(self) -> None:
			idx = self.commands_list.GetSelection()
			if 0 <= idx < len(self._filtered):
				item = self._filtered[idx]
				shortcut_part = f" [{item.shortcut}]" if item.shortcut else ""
				self.detail_label.SetLabel(f"{item.description}{shortcut_part}")
			else:
				self.detail_label.SetLabel(_("No matching tools found for this search."))

		def _on_search_changed(self, event: wx.Event) -> None:
			self._refresh_list()

		def _on_search_key_down(self, event: wx.KeyEvent) -> None:
			key = event.GetKeyCode()
			if key in (wx.WXK_DOWN, wx.WXK_UP) and self._filtered:
				cur = self.commands_list.GetSelection()
				if cur < 0:
					cur = 0
				delta = 1 if key == wx.WXK_DOWN else -1
				nxt = max(0, min(len(self._filtered) - 1, cur + delta))
				self.commands_list.SetSelection(nxt)
				self._update_detail()
				return
			event.Skip()

		def _on_list_key_down(self, event: wx.KeyEvent) -> None:
			key = event.GetKeyCode()
			if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
				self._on_execute_clicked(event)
				return
			event.Skip()

		def _on_list_selection_changed(self, event: wx.Event) -> None:
			self._update_detail()

		def _on_execute_clicked(self, event: wx.Event) -> None:
			idx = self.commands_list.GetSelection()
			if idx < 0 and self._filtered:
				idx = 0
			if not (0 <= idx < len(self._filtered)):
				return
			action_id = self._filtered[idx].action_id
			self.EndModal(wx.ID_OK)
			wx.CallAfter(self._on_execute_action, action_id)

		def _on_settings_clicked(self, event: wx.Event) -> None:
			self.EndModal(wx.ID_OK)
			if self._on_open_settings is not None:
				wx.CallAfter(self._on_open_settings)

		def _on_close_clicked(self, event: wx.Event) -> None:
			self.EndModal(wx.ID_CANCEL)

		def _on_window_close(self, event: wx.CloseEvent) -> None:
			self.EndModal(wx.ID_CANCEL)

else:
	WeatherCommandHubDialog = None  # type: ignore
