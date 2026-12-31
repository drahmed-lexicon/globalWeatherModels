# -*- coding: utf-8 -*-
"""Global Weather Models NVDA GlobalPlugin entrypoint, NVDA+W command layer, AI analyst, ensembles, travel, and astronomy."""

from __future__ import annotations

import threading
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

_PLUGIN_ADDON_GETTEXT: Optional[Callable[[str], str]] = None
try:
	import addonHandler  # type: ignore
	import api  # type: ignore
	try:
		import braille  # type: ignore
	except Exception:
		braille = None  # type: ignore
	import globalPluginHandler  # type: ignore
	import globalVars  # type: ignore
	import gui  # type: ignore
	from gui import settingsDialogs  # type: ignore
	import scriptHandler  # type: ignore
	from scriptHandler import script  # type: ignore
	import tones  # type: ignore
	import ui  # type: ignore
	import wx  # type: ignore

	addonHandler.initTranslation()
	_installed_plugin_underscore = globals().get("_")
	if callable(_installed_plugin_underscore):
		_PLUGIN_ADDON_GETTEXT = _installed_plugin_underscore
	HAS_NVDA_RUNTIME = True
except ImportError:
	addonHandler = None  # type: ignore
	api = None  # type: ignore
	braille = None  # type: ignore
	globalPluginHandler = None  # type: ignore
	globalVars = None  # type: ignore
	gui = None  # type: ignore
	settingsDialogs = None  # type: ignore
	scriptHandler = None  # type: ignore
	tones = None  # type: ignore
	ui = None  # type: ignore
	wx = None  # type: ignore
	HAS_NVDA_RUNTIME = False

	def script(*args: Any, **kwargs: Any) -> Callable[[Any], Any]:  # type: ignore
		def _decorator(fn: Any) -> Any:
			return fn
		return _decorator

from .ai_analyst import (
	GeminiAnalystError,
	GeminiWeatherAnalyst,
	enrich_historical_day_cause_with_fallback,
	generate_historical_chronicles_report,
	generate_smart_bulletin_with_fallback,
	resolve_earthquake_context_for_question,
	resolve_historical_context_for_question,
)
from .activity_indexes import (
	ActivityIndexesReport,
	compute_activity_indexes,
	format_activity_indexes_brief_summary,
	format_activity_indexes_html,
	format_activity_indexes_section_html,
	format_activity_indexes_text,
)
from .air_marine_analyzer import (
	format_air_quality_html,
	format_air_quality_text,
	format_marine_html,
	format_marine_inland_message,
	format_marine_text,
	select_air_quality_sound,
	select_marine_sound,
)
from .alert_monitor import (
	SevereWeatherAlert,
	SevereWeatherAlertMonitor,
	format_alerts_html,
	format_alerts_spoken,
	format_alerts_text,
	select_alert_sound_category,
)
from .api import OpenMeteoClient, WeatherApiError
from .astronomy import (
	AstronomyReport,
	build_astronomy_report,
	format_astronomy_report_html,
	format_astronomy_report_text,
)
from .auto_location import (
	AutoLocationError,
	DetectedLocation,
	detect_current_location,
	format_detected_location_announcement,
)
from .best_time_finder import (
	BestTimeReport,
	find_best_time_windows,
	format_best_time_html,
	format_best_time_spoken,
	format_best_time_text,
)
from .flood_monitor import (
	FloodApiError,
	FloodMonitorClient,
	FloodMonitorReport,
	format_flood_html,
	format_flood_spoken,
	format_flood_text,
)
from .metar_client import (
	MetarApiError,
	MetarClient,
	MetarComparisonReport,
	format_metar_html,
	format_metar_spoken_summary,
	format_metar_text,
)
from .space_weather import SpaceWeatherClient, SpaceWeatherReport
from .bulletin_generator import generate_bulletin_html, generate_bulletin_text
from .climate_normals import (
	ClimateAnomalyReport,
	ClimateNormalsCache,
	format_diff_and_climate_html,
	format_diff_and_climate_text,
)
from .config_store import ConfigStore, SavedLocation, register_nvda_config_spec
from .dialogs import (
	EarthquakeMonitorDialog,
	GlobalWeatherSettingsPanel,
	HistoricalWeatherDialog,
	RegionalBulletinDialog,
	SonificationDialog,
	TravelPlannerDialog,
	UpdateAvailableDialog,
	WeatherManagerDialog,
	WeatherQADialog,
)
from .regional_bulletin import (
	RegionalBulletinClient,
	RegionalBulletinError,
	format_regional_bulletin_html,
	generate_smart_regional_bulletin,
)
from .regional_gazetteer import (
	get_preset_by_id,
	list_all_presets,
	resolve_custom_country_preset,
)
from .first_run_wizard import FirstRunWizardDialog, should_show_first_run_wizard
from .on_this_day import (
	OnThisDayClient,
	OnThisDayError,
	format_on_this_day_html,
	format_on_this_day_summary,
	format_on_this_day_text,
)
from .two_host_broadcast import (
	format_dialogue_html,
	format_dialogue_text,
	generate_smart_two_host_dialogue,
)
from .weather_podcast import generate_dialogue_podcast_episode
from .doc_help import bind_f1_help, open_addon_documentation
from .earthquakes import (
	EarthquakeApiError,
	EarthquakeClient,
	EarthquakeReport,
	format_earthquake_html,
	format_earthquake_spoken_summary,
	format_earthquake_text,
)
from .ensemble_analyzer import (
	EnsembleForecastReport,
	format_ensemble_report_html,
	format_ensemble_report_text,
	resolve_ensemble_model_id,
)
from .ghcn_client import GhcnDailyClient, GhcnNoDataError
from .historical_records import (
	ERA5_MIN_YEAR,
	CityExtremeRecords,
	ExtremeRecordsCache,
	HistoricalDayReport,
	HistoricalPeriodError,
	format_extreme_records_html,
	format_extreme_records_narration,
	format_extreme_records_text,
	format_historical_day_html,
	format_historical_day_narration,
	format_historical_day_text,
	format_regional_fallback_warning,
	extreme_period_source,
	latest_available_archive_date,
	pre1940_unavailable_warning,
	select_historical_sound,
	validate_historical_period,
)
from .morning_briefing import MorningBriefingManager
from .music_bed_manager import resolve_effective_music_track
from .outlook_analyzer import (
	WeeklyOutlookResult,
	analyze_weekly_outlook,
	format_weekly_outlook_html,
	format_weekly_outlook_text,
	resolve_outlook_models,
)
from .radar_nowcast import (
	RadarNowcastReport,
	format_radar_html,
	format_radar_spoken,
	format_radar_text,
)
from .run_diff import RunDiffResult, RunSnapshotStore
from .sonification import (
	SonificationPlayer,
	build_climate_decades_sonification_series,
	build_sonification_series,
)
from .weather_podcast import (
	PodcastGenerationError,
	build_podcast_script,
	generate_podcast_episode,
	resolve_default_podcast_dir,
)
from .sound_manager import WeatherSoundManager, select_weather_sound_category
from .travel_planner import (
	TravelComparisonReport,
	build_travel_comparison,
	fetch_city_snapshots_parallel,
	format_travel_report_html,
	format_travel_report_text,
)
from .tts_providers import build_provider
from .updater import (
	CURRENT_ADDON_VERSION,
	UpdateCheckResult,
	check_github_latest_release,
	should_check_for_updates,
)
from .voice_narrator import NeuralVoiceNarrator
from .weather_hub import WeatherCommandHubDialog
from .climate_trends import (
	ClimateTrendsClient,
	ClimateTrendsError,
	ClimateTrendsReport,
	format_climate_trends_html,
	format_climate_trends_spoken,
	format_climate_trends_text,
)
from .data_exporter import (
	export_climate_trends_csv,
	export_ensemble_csv,
	export_extreme_records_csv,
	export_model_comparison_csv,
)
from .diagnostics import (
	DiagnosticsReport,
	format_diagnostics_html,
	format_diagnostics_spoken,
	format_diagnostics_text,
	run_sources_diagnostics,
)
from .disasters_monitor import (
	DisastersApiError,
	DisastersClient,
	DisastersReport,
	format_disasters_html,
	format_disasters_spoken,
	format_disasters_text,
)
from .iss_tracker import (
	IssPositionReport,
	IssTrackerClient,
	format_iss_summary_spoken,
)
from .model_accuracy import (
	ModelAccuracyReport,
	ModelAccuracyStore,
	format_accuracy_html,
	format_accuracy_spoken,
	format_accuracy_text,
	make_location_key,
)
from .prayer_twilight import (
	PrayerAndTwilightTimes,
	calculate_prayer_and_twilight,
	format_prayer_twilight_iss_html,
	format_prayer_twilight_spoken,
)
from .weather_data import (
	AirQualityReport,
	CurrentWeather,
	ForecastReport,
	MarineReport,
	N_,
	SynopticDataset,
	UnitPreferences,
	WEATHER_MODELS,
	format_compact_braille,
	format_comparison_html,
	format_comparison_text,
	format_current_speech,
	format_current_speech_with_template,
	format_full_report_html,
	format_full_report_text,
	get_model_label,
	get_translator,
	translate_ui,
)


def _(msg: str) -> str:
	"""Translates UI & script strings in `__init__.py` via `addonHandler.initTranslation()` + local `nvda.mo`."""
	return translate_ui(msg, _PLUGIN_ADDON_GETTEXT)


class _LocalizedCategoryProperty:
	"""Descriptor evaluating `_(msgid)` dynamically whenever `scriptCategory` is read."""

	def __init__(self, msgid: str) -> None:
		self._msgid = msgid

	def __get__(self, obj: Any, objtype: Any = None) -> str:
		return _(self._msgid)


# Translators: Input gestures category name in NVDA Input Gestures dialog.
SCRCAT_GLOBAL_WEATHER = N_("Global Weather Models")

LAYER_READY_BEEP = (660, 40)
LAYER_CLOSE_BEEP = (330, 40)
LAYER_INVALID_BEEP = (240, 45)
DEFAULT_LAYER_TIMEOUT_SECONDS = 4.0

# Key token -> logical layer action (supports both English and Arabic keyboard layouts)
_LAYER_KEY_MAP: Dict[str, str] = {
	"w": "speak_weather",
	"ص": "speak_weather",
	"nvda+w": "speak_weather",
	"nvda+ص": "speak_weather",
	"space": "speak_weather",
	"enter": "speak_weather",
	"numpadenter": "speak_weather",
	"return": "speak_weather",
	"b": "weather_bulletin",
	"لا": "weather_bulletin",
	"v": "narrate_bulletin",
	"ر": "narrate_bulletin",
	"shift+v": "narrate_current",
	"shift+ر": "narrate_current",
	"}": "narrate_current",
	"shift+}": "narrate_current",
	"p": "pause_narrator",
	"ح": "pause_narrator",
	"k": "save_mp3",
	"ن": "save_mp3",
	"f": "weekly_outlook",
	"ب": "weekly_outlook",
	"a": "air_quality",
	"ش": "air_quality",
	"o": "marine_weather",
	"خ": "marine_weather",
	"e": "severe_alerts",
	"ث": "severe_alerts",
	"shift+e": "earthquake_monitor",
	"shift+ث": "earthquake_monitor",
	"\u064f": "earthquake_monitor",
	"shift+\u064f": "earthquake_monitor",
	"shift+l": "auto_detect_location",
	"shift+م": "auto_detect_location",
	"shift+m": "metar_airport",
	"shift+ة": "metar_airport",
	"shift+b": "best_time_finder",
	"shift+لا": "best_time_finder",
	"shift+o": "flood_monitor",
	"shift+خ": "flood_monitor",
	"shift+a": "model_accuracy_lab",
	"shift+ش": "model_accuracy_lab",
	"shift+d": "disasters_monitor",
	"shift+ي": "disasters_monitor",
	"shift+p": "prayer_twilight_iss",
	"shift+ح": "prayer_twilight_iss",
	"shift+h": "sources_diagnostics",
	"shift+أ": "sources_diagnostics",
	"shift+ا": "sources_diagnostics",
	"shift+c": "climate_trends",
	"shift+ؤ": "climate_trends",
	"shift+k": "generate_podcast",
	"shift+ن": "generate_podcast",
	"shift+n": "regional_bulletin",
	"shift+ى": "regional_bulletin",
	"shift+آ": "regional_bulletin",
	"shift+y": "on_this_day",
	"shift+غ": "on_this_day",
	"shift+إ": "on_this_day",
	"shift+q": "toggle_quiet_hours",
	"shift+ض": "toggle_quiet_hours",
	"shift+\u064e": "toggle_quiet_hours",
	"g": "sonification",
	"ل": "sonification",
	"لأ": "sonification",
	"n": "ensemble_forecast",
	"ى": "ensemble_forecast",
	"i": "run_diff_climate",
	"ه": "run_diff_climate",
	"q": "weather_qa",
	"ض": "weather_qa",
	"t": "travel_planner",
	"ف": "travel_planner",
	"y": "astronomy_report",
	"غ": "astronomy_report",
	"u": "historical_archive",
	"ع": "historical_archive",
	"d": "detailed_report",
	"ي": "detailed_report",
	"c": "compare_models",
	"ؤ": "compare_models",
	"m": "cycle_model",
	"ة": "cycle_model",
	"l": "manage_locations",
	"م": "manage_locations",
	"leftarrow": "prev_location",
	"rightarrow": "next_location",
	"r": "force_refresh",
	"ق": "force_refresh",
	"s": "toggle_sounds",
	"س": "toggle_sounds",
	"x": "stop_sound",
	"ء": "stop_sound",
	"h": "layer_help",
	"أ": "layer_help",
	"ا": "layer_help",
	"f1": "open_help",
	"z": "radar_nowcast",
	"ئ": "radar_nowcast",
	"j": "activity_indexes",
	"ت": "activity_indexes",
	"tab": "command_hub",
	"escape": "cancel",
}

# Windows Virtual-Key fallback so physical keys work regardless of active keyboard layout
_LAYER_VK_MAP: Dict[int, str] = {
	0x57: "speak_weather",    # VK_W
	0x20: "speak_weather",    # VK_SPACE
	0x0D: "speak_weather",    # VK_RETURN
	0x42: "weather_bulletin",  # VK_B
	0x56: "narrate_bulletin",  # VK_V (Shift+VK_V -> narrate_current)
	0x50: "pause_narrator",    # VK_P
	0x4B: "save_mp3",          # VK_K
	0x46: "weekly_outlook",   # VK_F
	0x41: "air_quality",      # VK_A
	0x4F: "marine_weather",   # VK_O
	0x45: "severe_alerts",    # VK_E
	0x47: "sonification",     # VK_G
	0x4E: "ensemble_forecast",  # VK_N
	0x49: "run_diff_climate",   # VK_I
	0x51: "weather_qa",         # VK_Q
	0x54: "travel_planner",     # VK_T
	0x59: "astronomy_report",   # VK_Y
	0x55: "historical_archive",  # VK_U
	0x44: "detailed_report",  # VK_D
	0x43: "compare_models",   # VK_C
	0x4D: "cycle_model",      # VK_M
	0x4C: "manage_locations",  # VK_L
	0x25: "prev_location",    # VK_LEFT
	0x27: "next_location",    # VK_RIGHT
	0x52: "force_refresh",    # VK_R
	0x53: "toggle_sounds",    # VK_S
	0x58: "stop_sound",       # VK_X
	0x48: "layer_help",       # VK_H
	0x70: "open_help",        # VK_F1 (only while NVDA+W layer is active)
	0x5A: "radar_nowcast",    # VK_Z
	0x4A: "activity_indexes",  # VK_J
	0x09: "command_hub",      # VK_TAB
	0x1B: "cancel",           # VK_ESCAPE
}


def _weather_script(description: str, gesture: Optional[str] = None) -> Callable[[Any], Any]:
	"""Registers an NVDA script with speakOnDemand=True when supported (NVDA 2024.1+)."""
	kwargs: Dict[str, Any] = {"description": description, "speakOnDemand": True}
	if gesture:
		kwargs["gesture"] = gesture
	try:
		return script(**kwargs)
	except TypeError:
		kwargs.pop("speakOnDemand", None)
		return script(**kwargs)


def _is_secure_mode() -> bool:
	app_args = getattr(globalVars, "appArgs", None)
	return bool(getattr(app_args, "secure", False))


def _safe_beep(freq: int, length: int) -> None:
	if tones is not None:
		try:
			tones.beep(freq, length)
		except Exception:
			pass


def _call_on_ui(fn: Callable[..., Any], *args: Any) -> None:
	if wx is not None and hasattr(wx, "CallAfter"):
		wx.CallAfter(fn, *args)
	else:
		fn(*args)


def resolve_layer_action(gesture: Any) -> str:
	"""Resolves an NVDA InputGesture pressed during active command layer into an action name."""
	identifiers = getattr(gesture, "identifiers", None) or ()
	for raw_id in identifiers:
		low = str(raw_id).strip().lower()
		if ":" in low:
			_prefix, key_part = low.split(":", 1)
		else:
			key_part = low
		if key_part in _LAYER_KEY_MAP:
			return _LAYER_KEY_MAP[key_part]
		if "+" in key_part:
			continue

	vk_code = getattr(gesture, "vkCode", None)
	if isinstance(vk_code, int):
		has_other_mod = any(
			any(mod in str(ident).lower() for mod in ("control+", "alt+", "windows+"))
			for ident in identifiers
		)
		has_shift_mod = any("shift+" in str(ident).lower() for ident in identifiers)
		if not has_other_mod:
			if has_shift_mod and vk_code == 0x56:
				return "narrate_current"
			if has_shift_mod and vk_code == 0x45:
				return "earthquake_monitor"
			if has_shift_mod and vk_code == 0x4C:
				return "auto_detect_location"
			if has_shift_mod and vk_code == 0x4D:
				return "metar_airport"
			if has_shift_mod and vk_code == 0x42:
				return "best_time_finder"
			if has_shift_mod and vk_code == 0x4F:
				return "flood_monitor"
			if has_shift_mod and vk_code == 0x41:
				return "model_accuracy_lab"
			if has_shift_mod and vk_code == 0x44:
				return "disasters_monitor"
			if has_shift_mod and vk_code == 0x50:
				return "prayer_twilight_iss"
			if has_shift_mod and vk_code == 0x48:
				return "sources_diagnostics"
			if has_shift_mod and vk_code == 0x43:
				return "climate_trends"
			if has_shift_mod and vk_code == 0x4B:
				return "generate_podcast"
			if has_shift_mod and vk_code == 0x4E:
				return "regional_bulletin"
			if has_shift_mod and vk_code == 0x59:
				return "on_this_day"
			if has_shift_mod and vk_code == 0x51:
				return "toggle_quiet_hours"
			if not has_shift_mod and vk_code in _LAYER_VK_MAP:
				return _LAYER_VK_MAP[vk_code]

	return "unknown"


class _WaitTonePlayer:
	"""Plays subtle non-blocking waiting tones while a background network request is active."""

	def __init__(self, enabled: bool) -> None:
		self._enabled = enabled
		self._stop_event = threading.Event()
		self._thread: Optional[threading.Thread] = None

	def start(self) -> None:
		if not self._enabled:
			return
		self._thread = threading.Thread(target=self._loop, daemon=True)
		self._thread.start()

	def _loop(self) -> None:
		freq = 440
		while not self._stop_event.is_set():
			_safe_beep(freq, 35)
			freq = 520 if freq == 440 else 440
			if self._stop_event.wait(1.1):
				break

	def stop(self) -> None:
		self._stop_event.set()


_BaseGlobalPlugin = (
	globalPluginHandler.GlobalPlugin if HAS_NVDA_RUNTIME and globalPluginHandler is not None else object
)


class _ActiveGlobalPlugin(_BaseGlobalPlugin):  # type: ignore
	"""NVDA GlobalPlugin providing worldwide weather monitoring, broadcast bulletins, 7-day NWP outlooks, and studio sounds."""

	scriptCategory = _LocalizedCategoryProperty(SCRCAT_GLOBAL_WEATHER)  # type: ignore[assignment]
	layerTimeoutSeconds: float = DEFAULT_LAYER_TIMEOUT_SECONDS

	def __init__(self) -> None:
		super().__init__()
		register_nvda_config_spec()
		self.store = ConfigStore()
		self.client = OpenMeteoClient()
		self.sound_manager = WeatherSoundManager()
		self.voice_narrator = NeuralVoiceNarrator(
			sound_manager=self.sound_manager,
			provider_factory=self._build_tts_provider,
		)
		self.sonification_player = SonificationPlayer(self.sound_manager, beep_fn=_safe_beep)
		self.run_snapshot_store = RunSnapshotStore(storage_dir=self.store.storage_dir)
		self.climate_cache = ClimateNormalsCache(storage_dir=self.store.storage_dir)
		self.extreme_records_cache = ExtremeRecordsCache(storage_dir=self.store.storage_dir)
		self.ghcn_client = GhcnDailyClient(storage_dir=self.store.storage_dir)
		self.earthquake_client = EarthquakeClient()
		self.metar_client = MetarClient()
		self.space_weather_client = SpaceWeatherClient()
		self.flood_client = FloodMonitorClient()
		self.disasters_client = DisastersClient()
		self.iss_client = IssTrackerClient()
		self.accuracy_store = ModelAccuracyStore(storage_dir=self.store.storage_dir)
		self.climate_trends_client = ClimateTrendsClient(storage_dir=self.store.storage_dir)
		self.regional_bulletin_client = RegionalBulletinClient()
		self.on_this_day_client = OnThisDayClient(storage_dir=self.store.storage_dir)
		self._last_csv_export_spec: Optional[Tuple[str, Any]] = None
		self.alert_monitor = SevereWeatherAlertMonitor(
			store=self.store,
			client=self.client,
			sound_manager=self.sound_manager,
			on_alert_callback=self._on_background_severe_alerts,
			earthquake_client=self.earthquake_client,
			space_weather_client=self.space_weather_client,
			disasters_client=self.disasters_client,
			on_scheduled_podcast_callback=self._on_scheduled_podcast_trigger,
		)
		self.morning_briefing = MorningBriefingManager(
			store=self.store,
			client=self.client,
			deliver_callback=self._deliver_morning_briefing,
		)
		self._last_report_text: str = ""
		self._manager_dlg: Optional[WeatherManagerDialog] = None
		self._sonif_dlg: Optional[SonificationDialog] = None
		self._qa_dlg: Optional[WeatherQADialog] = None
		self._travel_dlg: Optional[TravelPlannerDialog] = None
		self._historical_dlg: Optional[HistoricalWeatherDialog] = None
		self._earthquake_dlg: Optional[EarthquakeMonitorDialog] = None
		self._regional_dlg: Optional[RegionalBulletinDialog] = None
		self._wizard_dlg: Optional[Any] = None
		self._hub_dlg: Optional[WeatherCommandHubDialog] = None
		self._update_dlg: Optional[UpdateAvailableDialog] = None
		self._startup_update_timer: Optional[threading.Timer] = None
		self._startup_location_timer: Optional[threading.Timer] = None
		self._tools_menu: Optional[wx.Menu] = None
		self._menu_item: Optional[wx.MenuItem] = None
		self._hub_menu_item: Optional[wx.MenuItem] = None

		# Command layer state
		self._layer_lock = threading.RLock()
		self._layer_active: bool = False
		self._layer_token: int = 0
		self._layer_timer: Optional[threading.Timer] = None

		if GlobalWeatherSettingsPanel is not None:
			GlobalWeatherSettingsPanel.store_instance = self.store
			GlobalWeatherSettingsPanel.client_instance = self.client
			GlobalWeatherSettingsPanel.sound_manager_instance = self.sound_manager
			GlobalWeatherSettingsPanel.alert_monitor_instance = self.alert_monitor
			GlobalWeatherSettingsPanel.wizard_launcher_cb = self._open_first_run_wizard
			GlobalWeatherSettingsPanel.narrator_instance = self.voice_narrator
			GlobalWeatherSettingsPanel.morning_briefing_instance = self.morning_briefing
			GlobalWeatherSettingsPanel.addon_version = CURRENT_ADDON_VERSION
			if (
				settingsDialogs is not None
				and GlobalWeatherSettingsPanel not in settingsDialogs.NVDASettingsDialog.categoryClasses
			):
				settingsDialogs.NVDASettingsDialog.categoryClasses.append(GlobalWeatherSettingsPanel)

		if HAS_NVDA_RUNTIME:
			self.alert_monitor.start()
			self.morning_briefing.start_if_eligible()
			self._schedule_startup_update_check()
			if self.store.auto_detect_location_on_startup:
				self._schedule_startup_auto_location()
			if should_show_first_run_wizard(
				self.store.first_run_completed, len(self.store.list_locations())
			):
				t_wiz = threading.Timer(5.0, lambda: _call_on_ui(self._open_first_run_wizard))
				t_wiz.daemon = True
				t_wiz.start()

		if wx is not None:
			wx.CallAfter(self._register_tools_menu_item)

	@property
	def is_layer_active(self) -> bool:
		with self._layer_lock:
			return self._layer_active

	def _register_tools_menu_item(self) -> None:
		try:
			self._tools_menu = gui.mainFrame.sysTrayIcon.toolsMenu
			self._menu_item = self._tools_menu.Append(
				wx.ID_ANY,
				# Translators: Tools menu item label in NVDA system tray menu.
				_("Global &Weather Models..."),
				# Translators: Help text for the Tools menu item.
				_("Manage global locations and compare numerical weather prediction models"),
			)
			gui.mainFrame.sysTrayIcon.Bind(wx.EVT_MENU, self._on_tools_menu, self._menu_item)
			self._hub_menu_item = self._tools_menu.Append(
				wx.ID_ANY,
				# Translators: Tools menu item label for opening Command Hub.
				_("Weather Command &Hub (NVDA+W, Tab)..."),
				# Translators: Help text for Command Hub menu item.
				_("Search and launch any Global Weather Models tool from one unified list"),
			)
			gui.mainFrame.sysTrayIcon.Bind(wx.EVT_MENU, self._on_hub_tools_menu, self._hub_menu_item)
		except Exception:
			self._tools_menu = None
			self._menu_item = None
			self._hub_menu_item = None

	def _schedule_startup_auto_location(self, delay_seconds: float = 12.0) -> None:
		"""Opt-in background auto-location refresh on NVDA startup (disabled by default)."""
		if not self.store.auto_detect_location_on_startup:
			return

		def _fire() -> None:
			try:
				self._auto_detect_current_location(silent=True)
			except Exception:
				pass

		timer = threading.Timer(max(1.0, float(delay_seconds)), _fire)
		timer.daemon = True
		self._startup_location_timer = timer
		timer.start()

	def terminate(self) -> None:
		self._deactivate_layer(play_tone=False)
		for timer_attr in ("_startup_update_timer", "_startup_location_timer"):
			t_obj = getattr(self, timer_attr, None)
			if t_obj is not None:
				try:
					t_obj.cancel()
				except Exception:
					pass
				setattr(self, timer_attr, None)
		self.morning_briefing.stop()
		self.alert_monitor.stop()
		self.voice_narrator.terminate()
		self.sonification_player.stop()
		self.sound_manager.stop()
		if (
			settingsDialogs is not None
			and GlobalWeatherSettingsPanel is not None
			and GlobalWeatherSettingsPanel in settingsDialogs.NVDASettingsDialog.categoryClasses
		):
			settingsDialogs.NVDASettingsDialog.categoryClasses.remove(GlobalWeatherSettingsPanel)
		if self._tools_menu is not None:
			for m_item in (self._menu_item, self._hub_menu_item):
				if m_item is not None:
					try:
						self._tools_menu.Remove(m_item)
					except Exception:
						pass
		for attr_name in (
			"_sonif_dlg",
			"_qa_dlg",
			"_travel_dlg",
			"_historical_dlg",
			"_earthquake_dlg",
			"_regional_dlg",
			"_wizard_dlg",
			"_manager_dlg",
			"_hub_dlg",
			"_update_dlg",
		):
			dlg_obj = getattr(self, attr_name, None)
			if dlg_obj is not None:
				try:
					dlg_obj.Destroy()
				except Exception:
					pass
				setattr(self, attr_name, None)
		if hasattr(super(), "terminate"):
			super().terminate()

	# --- Command Layer Mechanics ---

	def _activate_layer(self) -> None:
		with self._layer_lock:
			if self._layer_timer is not None:
				self._layer_timer.cancel()
			self._layer_token += 1
			token = self._layer_token
			self._layer_active = True
			timer = threading.Timer(self.layerTimeoutSeconds, self._on_layer_timeout, args=(token,))
			timer.daemon = True
			self._layer_timer = timer
			timer.start()
		_safe_beep(*LAYER_READY_BEEP)

	def _deactivate_layer(self, play_tone: bool = False, invalid: bool = False) -> bool:
		with self._layer_lock:
			was_active = self._layer_active
			self._layer_active = False
			self._layer_token += 1
			if self._layer_timer is not None:
				self._layer_timer.cancel()
				self._layer_timer = None
		if was_active and play_tone:
			_safe_beep(*(LAYER_INVALID_BEEP if invalid else LAYER_CLOSE_BEEP))
		return was_active

	def _on_layer_timeout(self, token: int) -> None:
		expired = False
		with self._layer_lock:
			if self._layer_active and self._layer_token == token:
				self._layer_active = False
				self._layer_timer = None
				expired = True
		if expired:
			_safe_beep(*LAYER_CLOSE_BEEP)

	def getScript(self, gesture: Any) -> Optional[Callable[[Any], None]]:
		"""Intercepts single-key layer commands while the NVDA+W command layer is active."""
		if not self.is_layer_active:
			if hasattr(super(), "getScript"):
				return super().getScript(gesture)  # type: ignore
			return None

		if getattr(gesture, "isModifier", False):
			return None

		action = resolve_layer_action(gesture)
		action_dispatch: Dict[str, Callable[[Any], None]] = {
			"speak_weather": self.script_speakCurrentWeather,
			"weather_bulletin": self.script_showWeatherBulletin,
			"narrate_bulletin": self.script_narrateWeatherBulletin,
			"narrate_current": self.script_narrateCurrentWeather,
			"pause_narrator": self.script_toggleNarratorPause,
			"save_mp3": self.script_saveLastNarrationMp3,
			"weekly_outlook": self.script_showWeeklyOutlook,
			"air_quality": self.script_showAirQuality,
			"marine_weather": self.script_showMarineWeather,
			"severe_alerts": self.script_checkSevereAlerts,
			"earthquake_monitor": self.script_openEarthquakeMonitor,
			"auto_detect_location": self.script_autoDetectLocation,
			"metar_airport": self.script_showAirportMetar,
			"best_time_finder": self.script_showBestTimeWindows,
			"flood_monitor": self.script_showRiverFloodMonitor,
			"model_accuracy_lab": self.script_showModelAccuracyLab,
			"disasters_monitor": self.script_showDisastersMonitor,
			"prayer_twilight_iss": self.script_showPrayerTwilightIss,
			"sources_diagnostics": self.script_showSourcesDiagnostics,
			"climate_trends": self.script_showClimateTrends,
			"generate_podcast": self.script_generateWeatherPodcast,
			"regional_bulletin": self.script_openRegionalBulletinDialog,
			"on_this_day": self.script_showOnThisDay,
			"toggle_quiet_hours": self.script_toggleQuietHours,
			"sonification": self.script_openSonificationDialog,
			"ensemble_forecast": self.script_showEnsembleForecast,
			"run_diff_climate": self.script_showRunDiffAndClimate,
			"weather_qa": self.script_openWeatherQADialog,
			"travel_planner": self.script_openTravelPlannerDialog,
			"astronomy_report": self.script_showAstronomyReport,
			"historical_archive": self.script_openHistoricalArchiveDialog,
			"detailed_report": self.script_showDetailedReport,
			"compare_models": self.script_compareModels,
			"cycle_model": self.script_cycleWeatherModel,
			"manage_locations": self.script_openLocationsDialog,
			"prev_location": self.script_previousLocation,
			"next_location": self.script_nextLocation,
			"force_refresh": self.script_forceRefresh,
			"toggle_sounds": self.script_toggleWeatherSounds,
			"stop_sound": self.script_stopWeatherSound,
			"radar_nowcast": self.script_showRadarNowcast,
			"activity_indexes": self.script_showActivityIndexes,
			"command_hub": self.script_openCommandHub,
			"layer_help": self.script_announceLayerHelp,
			"open_help": self.script_openAddonHelp,
		}

		if action == "cancel":
			def _cancel_script(g: Any) -> None:
				if (
					self.voice_narrator.is_active
					or self.sonification_player.is_playing
					or self.sound_manager.is_playing
				):
					self.voice_narrator.stop()
					self.sonification_player.stop()
				self._deactivate_layer(play_tone=True, invalid=False)
			_cancel_script.speakOnDemand = True  # type: ignore
			return _cancel_script

		target_fn = action_dispatch.get(action)
		if target_fn is not None:
			def _exec_layer_cmd(g: Any) -> None:
				self._deactivate_layer(play_tone=False)
				target_fn(g)
			_exec_layer_cmd.speakOnDemand = True  # type: ignore
			return _exec_layer_cmd

		def _unknown_key_script(g: Any) -> None:
			self._deactivate_layer(play_tone=True, invalid=True)
		_unknown_key_script.speakOnDemand = True  # type: ignore
		return _unknown_key_script

	# --- Core Weather Actions & Sound Integration ---

	def _on_tools_menu(self, event: Any) -> None:
		self._open_manager_dialog()

	def _on_hub_tools_menu(self, event: Any) -> None:
		self._open_command_hub_dialog()

	def _unit_preferences(self) -> UnitPreferences:
		return UnitPreferences(
			temperature=self.store.temperature_unit,
			wind_speed=self.store.wind_speed_unit,
			pressure=self.store.pressure_unit,
			precipitation=self.store.precipitation_unit,
			hourly_hours=self.store.hourly_hours,
		)

	def _require_active_location(self) -> Optional[SavedLocation]:
		loc = self.store.get_active_location()
		if loc is None:
			ui.message(
				_(
					"No saved locations yet. Press NVDA+W then L to search and add a location."
				)
			)
			return None
		return loc

	def _play_weather_sound_for_report(self, report: ForecastReport) -> Optional[str]:
		return self.sound_manager.play_for_weather(
			weather_code=report.current.weather_code,
			is_day=report.current.is_day,
			wind_speed_kmh=report.current.wind_speed_kmh,
			wind_threshold_kmh=float(self.store.wind_sound_threshold_kmh),
			volume=self.store.weather_sound_volume,
			duration_preset=self.store.weather_sound_duration,
			enabled=self.store.weather_sounds_enabled,
		)

	def _format_api_error(self, error: WeatherApiError) -> str:
		if error.kind == "timeout":
			return _("Weather request timed out. Please check your internet connection and try again.")
		if error.kind == "network":
			return _("Unable to connect to the weather service. Please check your internet connection.")
		if error.kind == "http":
			return _("Weather service returned an HTTP error ({detail}).").format(detail=str(error))
		return _("Failed to retrieve weather data: {detail}").format(detail=str(error))

	def _run_async(
		self,
		task_fn: Callable[[], None],
		announce_fetching: Optional[str] = None,
	) -> None:
		if announce_fetching:
			ui.message(announce_fetching)
		tone_player = _WaitTonePlayer(enabled=self.store.play_wait_tones)

		def _runner() -> None:
			tone_player.start()
			try:
				task_fn()
			finally:
				tone_player.stop()

		threading.Thread(target=_runner, daemon=True).start()

	def _record_run_snapshot_safe(self, report: ForecastReport) -> Optional[RunDiffResult]:
		try:
			return self.run_snapshot_store.record_and_diff(report, self._unit_preferences())
		except Exception:
			return None

	def _build_outlook_for_analyst(
		self,
		loc: SavedLocation,
		units: UnitPreferences,
		fetch_if_missing: bool = False,
	) -> Optional[WeeklyOutlookResult]:
		"""Collects multi-model comparison data for Gemini scientific divergence synthesis."""
		model_ids = resolve_outlook_models(self.store.comparison_models)
		cached_reports: List[ForecastReport] = []
		for mid in model_ids:
			rep = self.client.cache.get(loc.latitude, loc.longitude, mid)
			if isinstance(rep, ForecastReport):
				cached_reports.append(rep)
		if len(cached_reports) >= 2:
			return analyze_weekly_outlook(cached_reports, units=units)
		if fetch_if_missing:
			try:
				fetched_reports, _errs = self.client.fetch_multiple_models(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					model_ids=model_ids,
					timezone=loc.timezone,
					force_refresh=False,
				)
				for r in fetched_reports:
					self._record_run_snapshot_safe(r)
				if len(fetched_reports) >= 2:
					return analyze_weekly_outlook(fetched_reports, units=units)
			except Exception:
				return None
		return None

	def _fetch_and_present_weather(
		self,
		full_report: bool = False,
		force_refresh: bool = False,
	) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		model_id = self.store.active_model
		if force_refresh:
			self.client.synoptic_cache.invalidate(loc.latitude, loc.longitude)
			self.client.air_quality_cache.invalidate(loc.latitude, loc.longitude)
			self.client.marine_cache.invalidate(loc.latitude, loc.longitude)
			self.client.ensemble_cache.invalidate(loc.latitude, loc.longitude)
		cached = None if force_refresh else self.client.cache.get(loc.latitude, loc.longitude, model_id)
		wait_msg = None
		if cached is None:
			if force_refresh:
				wait_msg = _("Refreshing weather data...")
			else:
				wait_msg = _("Fetching weather data...")

		def _worker() -> None:
			try:
				report = self.client.fetch_forecast(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					model_id=model_id,
					timezone=loc.timezone,
					force_refresh=force_refresh,
				)
				self._record_run_snapshot_safe(report)
				_call_on_ui(self._present_single_report, report, full_report)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		if cached is not None:
			cached.location_name = loc.display_name()
			self._present_single_report(cached, full_report=full_report)
		else:
			self._run_async(_worker, announce_fetching=wait_msg)

	def _present_single_report(self, report: ForecastReport, full_report: bool) -> None:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		act_text = ""
		act_html = ""
		if self.store.include_activity_in_detailed and self.store.activity_indexes_in_reports:
			try:
				aq_cached = self.client.air_quality_cache.get(
					report.latitude,
					report.longitude,
					"air_quality",
				)
				act_rep = compute_activity_indexes(
					report,
					aq_cached if isinstance(aq_cached, AirQualityReport) else None,
				)
				act_text = format_activity_indexes_brief_summary(
					act_rep,
					enabled_keys=self.store.activity_indexes_in_reports,
					lang_preference=lang_pref,
				)
				act_html = format_activity_indexes_section_html(
					act_rep,
					enabled_keys=self.store.activity_indexes_in_reports,
					lang_preference=lang_pref,
				)
			except Exception:
				act_text = ""
				act_html = ""
		self._last_report_text = format_full_report_text(
			report,
			units,
			lang_pref,
			activity_section_text=act_text,
		)
		self._play_weather_sound_for_report(report)
		if full_report:
			tr, _lang = get_translator(lang_pref)
			html_doc = format_full_report_html(
				report,
				units,
				lang_pref,
				activity_section_html=act_html,
			)
			title = f"{tr('Weather Forecast Report')} - {report.location_name} ({get_model_label(report.model_id, tr)})"
			ui.browseableMessage(html_doc, title=title, isHtml=True)
		else:
			try:
				self.accuracy_store.record_forecast_snapshot(report)
			except Exception:
				pass
			aq_cached = self.client.air_quality_cache.get(
				report.latitude,
				report.longitude,
				"air_quality",
			)
			dust_val = (
				aq_cached.current.dust_ugm3
				if isinstance(aq_cached, AirQualityReport) and aq_cached.current is not None
				else None
			)
			spoken = format_current_speech_with_template(
				report=report,
				units=units,
				preset=self.store.speech_template_preset,
				custom_template=self.store.custom_speech_template,
				lang_preference=lang_pref,
				dust_ugm3=dust_val,
			)
			ui.message(spoken)
			if self.store.braille_compact_mode and braille is not None:
				try:
					handler = getattr(braille, "handler", None)
					if handler is not None and getattr(handler, "enabled", False):
						handler.message(format_compact_braille(report, units, lang_pref))
				except Exception:
					pass

	def _compose_bulletin_outputs(
		self,
		loc: SavedLocation,
		dataset: SynopticDataset,
		allow_network_for_ai: bool,
	) -> Tuple[str, str]:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		run_diff = self.run_snapshot_store.get_latest_diff(dataset.report, units)
		ai_enabled = bool(self.store.ai_analyst_enabled) and bool(self.store.gemini_api_key.strip())
		outlook = (
			self._build_outlook_for_analyst(loc, units, fetch_if_missing=allow_network_for_ai)
			if ai_enabled
			else None
		)
		plain_txt, html_doc, _used_ai = generate_smart_bulletin_with_fallback(
			dataset=dataset,
			units=units,
			lang_preference=lang_pref,
			ai_enabled=ai_enabled and allow_network_for_ai,
			api_key=self.store.gemini_api_key,
			ai_model=self.store.ai_analyst_model,
			outlook=outlook,
			run_diff=run_diff,
			include_run_diff=self.store.include_run_diff_in_bulletin,
		)
		return plain_txt, html_doc

	def _fetch_and_present_bulletin(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		model_id = self.store.active_model
		ai_active = bool(self.store.ai_analyst_enabled) and bool(self.store.gemini_api_key.strip())
		cached_syn = (
			None
			if force_refresh
			else self.client.synoptic_cache.get(loc.latitude, loc.longitude, model_id)
		)
		if isinstance(cached_syn, SynopticDataset) and not ai_active:
			cached_syn.report.location_name = loc.display_name()
			plain_txt, html_doc = self._compose_bulletin_outputs(
				loc, cached_syn, allow_network_for_ai=False
			)
			self._present_bulletin_rendered(cached_syn, plain_txt, html_doc)
			return

		wait_msg = _("Generating detailed broadcast weather bulletin, please wait...")

		def _worker() -> None:
			try:
				if isinstance(cached_syn, SynopticDataset):
					dataset = cached_syn
					dataset.report.location_name = loc.display_name()
				else:
					dataset = self.client.fetch_synoptic_data(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						model_id=model_id,
						timezone=loc.timezone,
						force_refresh=force_refresh,
					)
					self._record_run_snapshot_safe(dataset.report)
				plain_txt, html_doc = self._compose_bulletin_outputs(
					loc, dataset, allow_network_for_ai=True
				)
				_call_on_ui(self._present_bulletin_rendered, dataset, plain_txt, html_doc)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_bulletin(self, dataset: SynopticDataset) -> None:
		loc = self.store.get_active_location()
		if loc is not None:
			plain_txt, html_doc = self._compose_bulletin_outputs(loc, dataset, allow_network_for_ai=False)
		else:
			units = self._unit_preferences()
			lang_pref = self.store.report_language
			plain_txt = generate_bulletin_text(dataset, units, lang_pref)
			html_doc = generate_bulletin_html(dataset, units, lang_pref)
		self._present_bulletin_rendered(dataset, plain_txt, html_doc)

	def _present_bulletin_rendered(
		self,
		dataset: SynopticDataset,
		plain_txt: str,
		html_doc: str,
	) -> None:
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		self._last_report_text = plain_txt
		self._play_weather_sound_for_report(dataset.report)
		title = f"{tr('Broadcast Weather Bulletin')} - {dataset.report.location_name}"
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _fetch_and_present_weekly_outlook(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		model_ids = resolve_outlook_models(self.store.comparison_models)
		wait_msg = _("Analyzing 7-day global weather models outlook, please wait...")

		def _worker() -> None:
			reports, errors = self.client.fetch_multiple_models(
				latitude=loc.latitude,
				longitude=loc.longitude,
				location_name=loc.display_name(),
				model_ids=model_ids,
				timezone=loc.timezone,
				force_refresh=force_refresh,
			)
			if not reports:
				first_err = next(iter(errors.values()), WeatherApiError("All models failed"))
				wx.CallAfter(ui.message, self._format_api_error(first_err))
				return
			wx.CallAfter(self._present_weekly_outlook, reports)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_weekly_outlook(self, reports: list) -> None:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		outlook = analyze_weekly_outlook(reports, units=units)
		self._last_report_text = format_weekly_outlook_text(outlook, units, lang_pref)
		if reports:
			self._play_weather_sound_for_report(reports[0])
		html_doc = format_weekly_outlook_html(outlook, units, lang_pref)
		title = f"{tr('7-Day Global Weather Models Outlook')} - {outlook.location_name}"
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _fetch_and_compare_models(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		model_ids = self.store.comparison_models
		wait_msg = _("Comparing global weather models, please wait...")

		def _worker() -> None:
			reports, errors = self.client.fetch_multiple_models(
				latitude=loc.latitude,
				longitude=loc.longitude,
				location_name=loc.display_name(),
				model_ids=model_ids,
				timezone=loc.timezone,
				force_refresh=force_refresh,
			)
			if not reports:
				first_err = next(iter(errors.values()), WeatherApiError("All models failed"))
				wx.CallAfter(ui.message, self._format_api_error(first_err))
				return
			wx.CallAfter(self._present_comparison_report, reports)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_comparison_report(self, reports: list) -> None:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		self._last_report_text = format_comparison_text(reports, units, lang_pref)
		self._last_csv_export_spec = ("comparison", (reports, units))
		if reports:
			self._play_weather_sound_for_report(reports[0])
		html_doc = format_comparison_html(reports, units, lang_pref)
		title = f"{tr('Global Weather Models Comparison')} - {reports[0].location_name}"
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _fetch_and_present_air_quality(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		cached = (
			None
			if force_refresh
			else self.client.air_quality_cache.get(loc.latitude, loc.longitude, "air_quality")
		)
		if isinstance(cached, AirQualityReport):
			cached.location_name = loc.display_name()
			self._present_air_quality(cached)
			return

		wait_msg = _("Fetching air quality and dust forecast, please wait...")

		def _worker() -> None:
			try:
				report = self.client.fetch_air_quality(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					timezone=loc.timezone,
					force_refresh=force_refresh,
				)
				_call_on_ui(self._present_air_quality, report)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_air_quality(self, report: AirQualityReport) -> None:
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		self._last_report_text = format_air_quality_text(report, lang_pref)
		if self.store.weather_sounds_enabled:
			snd_cat = select_air_quality_sound(report)
			self.sound_manager.play_category(
				snd_cat,
				volume=self.store.weather_sound_volume,
				duration_preset=self.store.weather_sound_duration,
			)
		html_doc = format_air_quality_html(report, lang_pref)
		title = f"{tr('Air Quality & Dust Report')} - {report.location_name}"
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _fetch_and_present_marine(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		cached = (
			None
			if force_refresh
			else self.client.marine_cache.get(loc.latitude, loc.longitude, "marine")
		)
		if isinstance(cached, MarineReport):
			cached.location_name = loc.display_name()
			self._present_marine(cached)
			return

		wait_msg = _("Fetching marine weather and wave forecast, please wait...")

		def _worker() -> None:
			try:
				report = self.client.fetch_marine_weather(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					timezone=loc.timezone,
					force_refresh=force_refresh,
				)
				_call_on_ui(self._present_marine, report)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_marine(self, report: MarineReport) -> None:
		lang_pref = self.store.report_language
		if report.is_inland:
			msg = format_marine_inland_message(lang_pref)
			self._last_report_text = msg
			ui.message(msg)
			return

		units = self._unit_preferences()
		tr, _lang = get_translator(lang_pref)
		self._last_report_text = format_marine_text(report, units, lang_pref)
		if self.store.weather_sounds_enabled:
			snd_cat = select_marine_sound(report)
			self.sound_manager.play_category(
				snd_cat,
				volume=self.store.weather_sound_volume,
				duration_preset=self.store.weather_sound_duration,
			)
		html_doc = format_marine_html(report, units, lang_pref)
		title = f"{tr('Marine Weather & Wave Bulletin')} - {report.location_name}"
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _play_alert_chime(self, alerts: Optional[Sequence[SevereWeatherAlert]] = None) -> None:
		played = False
		snd_cat = select_alert_sound_category(alerts or ())
		is_prayer_or_twilight = snd_cat in ("prayer", "twilight")
		if self.store.weather_sounds_enabled or is_prayer_or_twilight:
			if snd_cat == "prayer":
				dur_preset = "full"
			elif snd_cat == "alert":
				dur_preset = "short"
			else:
				dur_preset = self.store.weather_sound_duration
			played = self.sound_manager.play_category(
				snd_cat,
				volume=self.store.weather_sound_volume,
				duration_preset=dur_preset,
				fallback_category="alert",
			)
		if not played:
			_safe_beep(587, 65)
			_safe_beep(880, 85)

	def _on_background_severe_alerts(self, alerts: list[SevereWeatherAlert]) -> None:
		if not alerts:
			return
		self._play_alert_chime(alerts)
		spoken = format_alerts_spoken(alerts, self.store.report_language)
		if ui is not None:
			_call_on_ui(ui.message, spoken)

	def _check_and_present_severe_alerts(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		wait_msg = _("Checking severe weather and dust alerts, please wait...")

		def _worker() -> None:
			try:
				alerts = self.alert_monitor.scan_locations(force_refresh=force_refresh)
				_call_on_ui(self._present_severe_alerts, alerts)
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_severe_alerts(self, alerts: list[SevereWeatherAlert]) -> None:
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		self._last_report_text = format_alerts_text(alerts, lang_pref)
		if not alerts:
			ui.message(format_alerts_spoken([], lang_pref))
			return
		self._play_alert_chime(alerts)
		html_doc = format_alerts_html(alerts, lang_pref)
		title = tr("Active Severe Weather & Air Quality Alerts")
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _play_sonification_curve(self, loc: SavedLocation, parameter: str, horizon: str) -> None:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		model_id = self.store.active_model

		if parameter == "dust":
			cached_aq = self.client.air_quality_cache.get(loc.latitude, loc.longitude, "air_quality")
			if isinstance(cached_aq, AirQualityReport):
				series = build_sonification_series(
					parameter=parameter,
					horizon=horizon,
					units=units,
					lang_preference=lang_pref,
					air_quality_report=cached_aq,
				)
				if ui is not None:
					ui.message(series.spoken_intro)
				self.sonification_player.play_series(
					series,
					speed=self.store.sonification_speed,
					volume=self.store.weather_sound_volume,
				)
				return

			def _aq_worker() -> None:
				try:
					aq_rep = self.client.fetch_air_quality(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						timezone=loc.timezone,
					)
					series = build_sonification_series(
						parameter=parameter,
						horizon=horizon,
						units=units,
						lang_preference=lang_pref,
						air_quality_report=aq_rep,
					)
					_call_on_ui(self._start_sonification_series, series)
				except WeatherApiError as exc:
					_call_on_ui(ui.message, self._format_api_error(exc))

			self._run_async(_aq_worker, announce_fetching=_("Preparing audio curve..."))
			return

		cached_fc = self.client.cache.get(loc.latitude, loc.longitude, model_id)
		if isinstance(cached_fc, ForecastReport):
			series = build_sonification_series(
				parameter=parameter,
				horizon=horizon,
				units=units,
				lang_preference=lang_pref,
				forecast_report=cached_fc,
			)
			self._start_sonification_series(series)
			return

		def _fc_worker() -> None:
			try:
				fc_rep = self.client.fetch_forecast(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					model_id=model_id,
					timezone=loc.timezone,
				)
				series = build_sonification_series(
					parameter=parameter,
					horizon=horizon,
					units=units,
					lang_preference=lang_pref,
					forecast_report=fc_rep,
				)
				_call_on_ui(self._start_sonification_series, series)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))

		self._run_async(_fc_worker, announce_fetching=_("Preparing audio curve..."))

	def _start_sonification_series(self, series: Any) -> None:
		if ui is not None:
			ui.message(series.spoken_intro)
		self.sonification_player.play_series(
			series,
			speed=self.store.sonification_speed,
			volume=self.store.weather_sound_volume,
		)

	def _open_sonification_dialog(self) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		if SonificationDialog is None or gui is None or wx is None:
			self._play_sonification_curve(loc, "temperature", "24h")
			return

		def _show_sonif() -> None:
			if self._sonif_dlg is not None and self._sonif_dlg.IsShown():
				self._sonif_dlg.Raise()
				self._sonif_dlg.SetFocus()
				return
			gui.mainFrame.prePopup()
			try:
				dlg = SonificationDialog(
					parent=gui.mainFrame,
					location_name=loc.display_name(),
					on_play=lambda param, hor: self._play_sonification_curve(loc, param, hor),
					on_stop=lambda: self.sonification_player.stop(),
				)
				self._sonif_dlg = dlg
				dlg.ShowModal()
				dlg.Destroy()
				self._sonif_dlg = None
			finally:
				gui.mainFrame.postPopup()

		wx.CallAfter(_show_sonif)

	def _copy_last_or_active_report(self) -> None:
		if self._last_report_text:
			if api.copyToClip(self._last_report_text):
				ui.message(_("Report copied to clipboard."))
			else:
				ui.message(_("Failed to copy report to clipboard."))
			return

		loc = self._require_active_location()
		if loc is None:
			return
		model_id = self.store.active_model

		def _worker() -> None:
			try:
				report = self.client.fetch_forecast(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					model_id=model_id,
					timezone=loc.timezone,
				)
				text = format_full_report_text(
					report,
					self._unit_preferences(),
					self.store.report_language,
				)
				self._last_report_text = text
				wx.CallAfter(self._finish_copy, text)
			except WeatherApiError as exc:
				wx.CallAfter(ui.message, self._format_api_error(exc))

		self._run_async(_worker, announce_fetching=_("Preparing report for clipboard..."))

	@staticmethod
	def _finish_copy(text: str) -> None:
		if api.copyToClip(text):
			ui.message(_("Report copied to clipboard."))
		else:
			ui.message(_("Failed to copy report to clipboard."))

	def _weather_sound_category_for_report(self, report: ForecastReport) -> str:
		return select_weather_sound_category(
			weather_code=report.current.weather_code,
			is_day=report.current.is_day,
			wind_speed_kmh=report.current.wind_speed_kmh,
			wind_threshold_kmh=float(self.store.wind_sound_threshold_kmh),
		)

	def _build_tts_provider(self):
		"""Builds the active speech provider (Edge, Gemini 3.8 TTS, or ElevenLabs) from ConfigStore."""
		return build_provider(
			self.store.narrator_provider,
			gemini_api_key=self.store.gemini_api_key,
			gemini_model=self.store.gemini_model,
			gemini_voice_ar=self.store.gemini_voice_ar,
			gemini_voice_en=self.store.gemini_voice_en,
			gemini_style=self.store.gemini_style,
			elevenlabs_api_key=self.store.elevenlabs_api_key,
			elevenlabs_voice_id=self.store.elevenlabs_voice_id,
			elevenlabs_model=self.store.elevenlabs_model,
		)

	def _on_narrator_notice(self, code: str) -> None:
		"""Announces a translated notice when the narrator switches back to free Edge Neural TTS."""

		def _speak() -> None:
			if ui is None:
				return
			if code == "provider_no_key":
				ui.message(_("No API key is set for this voice provider; using the Edge neural voice instead."))
			elif code == "elevenlabs_missing_voice":
				ui.message(_("No ElevenLabs Voice ID is configured; using the Edge neural voice instead."))
			elif code == "provider_failed":
				ui.message(_("The selected voice provider failed; continuing with the Edge neural voice."))

		_call_on_ui(_speak)

	def _active_provider_voices(self) -> Tuple[str, str]:
		pid = self.store.narrator_provider
		if pid == "gemini":
			return self.store.gemini_voice_ar, self.store.gemini_voice_en
		if pid == "elevenlabs":
			vid = self.store.elevenlabs_voice_id
			return vid, vid
		return self.store.narrator_voice_ar, self.store.narrator_voice_en

	def _resolve_bulletin_music_filepath(
		self,
		report: Optional[ForecastReport],
		raw_text: str,
		force_morning_music: bool = False,
	) -> Optional[str]:
		has_alerts = False
		try:
			if self.alert_monitor is not None and hasattr(self.alert_monitor, "get_active_alerts"):
				has_alerts = len(self.alert_monitor.get_active_alerts()) > 0
		except Exception:
			has_alerts = False
		effective_mode = self.store.music_mode
		if force_morning_music and effective_mode == "off":
			effective_mode = "calm" if not has_alerts else "smart"
		_preset, track = resolve_effective_music_track(
			music_mode=effective_mode,
			news_track_id=self.store.music_track_news,
			calm_track_id=self.store.music_track_calm,
			severe_track_id=self.store.music_track_severe,
			report=report,
			raw_text=raw_text,
			has_active_alerts=has_alerts,
		)
		return track.filepath if track is not None else None

	def _launch_neural_narration(
		self,
		raw_text: str,
		report: Optional[ForecastReport],
		title_slug: str,
		is_extended_bulletin: bool = False,
		force_morning_music: bool = False,
	) -> None:
		self._last_report_text = raw_text
		lang_pref = self.store.report_language
		if not self.store.narrator_enabled:
			if ui is not None:
				ui.message(_("Human voice narrator is disabled in settings; reading with NVDA instead."))
				ui.message(raw_text)
			return

		snd_cat = (
			self._weather_sound_category_for_report(report)
			if (report is not None and self.store.weather_sounds_enabled)
			else None
		)

		music_filepath: Optional[str] = None
		eff_ambience = self.store.narrator_ambience_mode
		if is_extended_bulletin:
			music_filepath = self._resolve_bulletin_music_filepath(
				report,
				raw_text,
				force_morning_music=force_morning_music,
			)
			if music_filepath:
				eff_ambience = "intro" if self.store.music_weather_intro_enabled else "none"

		def _on_fallback(_err_reason: str, normalized_text: str) -> None:
			def _speak_fallback() -> None:
				if ui is not None:
					ui.message(_("Neural voice service is currently unavailable; reading with NVDA instead."))
					ui.message(normalized_text or raw_text)
			_call_on_ui(_speak_fallback)

		ar_voice, en_voice = self._active_provider_voices()
		if is_extended_bulletin and self.store.broadcast_style == "dialogue":
			def _dialogue_worker() -> None:
				turns, _used_ai = generate_smart_two_host_dialogue(
					bulletin_text=raw_text,
					source_title=title_slug,
					lang_preference=lang_pref,
					ai_enabled=self.store.ai_analyst_enabled,
					api_key=self.store.gemini_api_key,
					ai_model=self.store.ai_analyst_model,
				)
				self.voice_narrator.narrate_dialogue(
					turns=turns,
					language_pref=lang_pref,
					host_arabic_voice=ar_voice,
					analyst_arabic_voice=self.store.dialogue_analyst_voice_ar,
					host_english_voice=en_voice,
					analyst_english_voice=self.store.dialogue_analyst_voice_en,
					edge_host_ar=self.store.narrator_voice_ar,
					edge_analyst_ar=self.store.dialogue_analyst_voice_ar,
					edge_host_en=self.store.narrator_voice_en,
					edge_analyst_en=self.store.dialogue_analyst_voice_en,
					rate_pct=self.store.narrator_rate_pct,
					volume_pct=self.store.narrator_volume_pct,
					ambience_mode=eff_ambience,
					weather_sound_category=snd_cat,
					weather_sound_volume=self.store.weather_sound_volume,
					music_track_path=music_filepath,
					music_intro_outro_enabled=self.store.music_intro_outro_enabled,
					music_intro_volume_pct=self.store.music_intro_volume_pct,
					music_duck_volume_pct=self.store.music_duck_volume_pct,
					title_slug=title_slug,
					on_fallback=_on_fallback,
					on_notice=self._on_narrator_notice,
				)

			threading.Thread(target=_dialogue_worker, daemon=True, name="GWM-DialoguePrep").start()
			return
		self.voice_narrator.narrate_text(
			raw_text=raw_text,
			language_pref=lang_pref,
			arabic_voice=ar_voice,
			english_voice=en_voice,
			edge_arabic_voice=self.store.narrator_voice_ar,
			edge_english_voice=self.store.narrator_voice_en,
			rate_pct=self.store.narrator_rate_pct,
			volume_pct=self.store.narrator_volume_pct,
			ambience_mode=eff_ambience,
			weather_sound_category=snd_cat,
			weather_sound_volume=self.store.weather_sound_volume,
			music_track_path=music_filepath,
			music_intro_outro_enabled=self.store.music_intro_outro_enabled,
			music_intro_volume_pct=self.store.music_intro_volume_pct,
			music_duck_volume_pct=self.store.music_duck_volume_pct,
			title_slug=title_slug,
			on_fallback=_on_fallback,
			on_notice=self._on_narrator_notice,
		)

	def _narrate_broadcast_bulletin(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		model_id = self.store.active_model
		ai_active = bool(self.store.ai_analyst_enabled) and bool(self.store.gemini_api_key.strip())
		cached_syn = (
			None
			if force_refresh
			else self.client.synoptic_cache.get(loc.latitude, loc.longitude, model_id)
		)
		if isinstance(cached_syn, SynopticDataset) and not ai_active:
			cached_syn.report.location_name = loc.display_name()
			text, _html = self._compose_bulletin_outputs(
				loc, cached_syn, allow_network_for_ai=False
			)
			self._launch_neural_narration(
				text,
				cached_syn.report,
				title_slug=f"bulletin_{loc.name}",
				is_extended_bulletin=True,
			)
			return

		wait_msg = _("Preparing human-voice broadcast weather bulletin...")

		def _worker() -> None:
			try:
				if isinstance(cached_syn, SynopticDataset):
					dataset = cached_syn
					dataset.report.location_name = loc.display_name()
				else:
					dataset = self.client.fetch_synoptic_data(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						model_id=model_id,
						timezone=loc.timezone,
						force_refresh=force_refresh,
					)
					self._record_run_snapshot_safe(dataset.report)
				text, _html = self._compose_bulletin_outputs(
					loc, dataset, allow_network_for_ai=True
				)
				_call_on_ui(
					self._launch_neural_narration,
					text,
					dataset.report,
					f"bulletin_{loc.name}",
					True,
				)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _narrate_current_weather(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		model_id = self.store.active_model
		cached = None if force_refresh else self.client.cache.get(loc.latitude, loc.longitude, model_id)
		if isinstance(cached, ForecastReport):
			cached.location_name = loc.display_name()
			spoken_script = format_current_speech(
				report=cached,
				units=self._unit_preferences(),
				verbosity="detailed",
				lang_preference=self.store.report_language,
			)
			self._launch_neural_narration(spoken_script, cached, title_slug=f"current_{loc.name}")
			return

		wait_msg = _("Preparing human-voice current weather report...")

		def _worker() -> None:
			try:
				report = self.client.fetch_forecast(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					model_id=model_id,
					timezone=loc.timezone,
					force_refresh=force_refresh,
				)
				self._record_run_snapshot_safe(report)
				spoken_script = format_current_speech(
					report=report,
					units=self._unit_preferences(),
					verbosity="detailed",
					lang_preference=self.store.report_language,
				)
				_call_on_ui(self._launch_neural_narration, spoken_script, report, f"current_{loc.name}")
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _deliver_morning_briefing(
		self,
		script_txt: str,
		report: ForecastReport,
		delivery_mode: str,
	) -> None:
		"""Delivers the automatic or previewed daily morning weather briefing on the UI thread."""
		self._record_run_snapshot_safe(report)

		def _present_on_ui() -> None:
			self._last_report_text = script_txt
			if delivery_mode == "nvda" or not self.store.narrator_enabled:
				self._play_weather_sound_for_report(report)
				if ui is not None:
					ui.message(script_txt)
				return
			with_music = delivery_mode == "narrator_music"
			self._launch_neural_narration(
				raw_text=script_txt,
				report=report,
				title_slug=f"morning_{report.location_name}",
				is_extended_bulletin=with_music,
				force_morning_music=with_music,
			)

		_call_on_ui(_present_on_ui)

	def _fetch_and_present_ensemble(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		ens_model = resolve_ensemble_model_id(self.store.ensemble_model, self.store.active_model)
		cache_key = f"ens:{ens_model}:14"
		cached = (
			None
			if force_refresh
			else self.client.ensemble_cache.get(loc.latitude, loc.longitude, cache_key)
		)
		if isinstance(cached, EnsembleForecastReport):
			cached.location_name = loc.display_name()
			self._present_ensemble(cached)
			return

		wait_msg = _("Fetching 14-day ensemble probabilistic forecast, please wait...")

		def _worker() -> None:
			try:
				ens_report = self.client.fetch_ensemble_forecast(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					ensemble_model_id=ens_model,
					timezone=loc.timezone,
					forecast_days=14,
					force_refresh=force_refresh,
				)
				_call_on_ui(self._present_ensemble, ens_report)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_ensemble(self, ens_report: EnsembleForecastReport) -> None:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		self._last_report_text = format_ensemble_report_text(ens_report, units, lang_pref)
		if self.store.weather_sounds_enabled:
			cached_fc = self.client.cache.get(
				ens_report.latitude, ens_report.longitude, self.store.active_model
			)
			if isinstance(cached_fc, ForecastReport):
				self._play_weather_sound_for_report(cached_fc)
			else:
				wet_soon = any(d.rain_prob_1mm_pct >= 55.0 for d in ens_report.days[:3])
				self.sound_manager.play_category(
					"rain" if wet_soon else "cloudy",
					volume=self.store.weather_sound_volume,
					duration_preset=self.store.weather_sound_duration,
				)
		html_doc = format_ensemble_report_html(ens_report, units, lang_pref)
		title = f"{tr('14-Day Ensemble & Probabilistic Forecast')} - {ens_report.location_name}"
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _fetch_and_present_diff_and_climate(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		model_id = self.store.active_model
		wait_msg = _("Analyzing latest model cycle changes and 10-year climate normals, please wait...")

		def _worker() -> None:
			try:
				report = self.client.fetch_forecast(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					model_id=model_id,
					timezone=loc.timezone,
					force_refresh=force_refresh,
				)
				diff_res = self.run_snapshot_store.record_and_diff(report, self._unit_preferences())
				climate_rep: Optional[ClimateAnomalyReport] = None
				try:
					climate_rep = self.client.fetch_climate_anomaly(
						report=report,
						climate_cache=self.climate_cache,
						force_refresh=force_refresh,
					)
				except Exception:
					climate_rep = None
				_call_on_ui(self._present_diff_and_climate, report, diff_res, climate_rep)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_diff_and_climate(
		self,
		report: ForecastReport,
		diff_res: RunDiffResult,
		climate_rep: Optional[ClimateAnomalyReport],
	) -> None:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		self._last_report_text = format_diff_and_climate_text(
			report, diff_res, climate_rep, units, lang_pref
		)
		self._play_weather_sound_for_report(report)
		html_doc = format_diff_and_climate_html(
			report, diff_res, climate_rep, units, lang_pref
		)
		title = f"{tr('Run-to-Run Diff & Climate Normals')} - {report.location_name}"
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _open_weather_qa_dialog(self) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		if WeatherQADialog is None or gui is None or wx is None:
			return

		def _ask_async(
			question: str,
			prev_interaction_id: Optional[str],
			on_ok: Callable[[str, str], None],
			on_err: Callable[[str], None],
		) -> None:
			tone_player = _WaitTonePlayer(enabled=self.store.play_wait_tones)

			def _qa_worker() -> None:
				tone_player.start()
				try:
					model_id = self.store.active_model
					units = self._unit_preferences()
					report = self.client.fetch_forecast(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						model_id=model_id,
						timezone=loc.timezone,
						force_refresh=False,
					)
					run_diff = self.run_snapshot_store.get_latest_diff(report, units)
					synoptic = self.client.synoptic_cache.get(loc.latitude, loc.longitude, model_id)
					if not isinstance(synoptic, SynopticDataset):
						synoptic = None
					air_q = self.client.air_quality_cache.get(loc.latitude, loc.longitude, "air_quality")
					if not isinstance(air_q, AirQualityReport):
						air_q = None
					outlook = self._build_outlook_for_analyst(loc, units, fetch_if_missing=False)
					qa_notices: List[str] = []

					def _qa_status(code: str) -> None:
						if code == "preparing_ghcn_index":
							_call_on_ui(
								ui.message,
								_(
									"Preparing global NOAA GHCN-Daily historical station index for the first time, please wait a few seconds..."
								),
							)

					hist_day, ext_rec = resolve_historical_context_for_question(
						question=question,
						client=self.client,
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						timezone=loc.timezone,
						climate_cache=self.climate_cache,
						extreme_cache=self.extreme_records_cache,
						ghcn_client=self.ghcn_client,
						on_status=_qa_status,
						notice_out=qa_notices,
					)
					eq_rep = resolve_earthquake_context_for_question(
						question=question,
						eq_client=self.earthquake_client,
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						radius_km=float(self.store.earthquake_radius_km),
						source_mode=self.store.earthquake_source,
						timezone_name=report.timezone,
						utc_offset_seconds=report.utc_offset_seconds,
					)
					analyst = GeminiWeatherAnalyst(
						api_key=self.store.gemini_api_key,
						model=self.store.ai_analyst_model,
					)
					ans, iid = analyst.ask_question(
						question=question,
						report=report,
						units=units,
						lang_preference=self.store.report_language,
						synoptic=synoptic,
						outlook=outlook,
						run_diff=run_diff,
						air_quality=air_q,
						historical_day=hist_day,
						extreme_records=ext_rec,
						previous_interaction_id=prev_interaction_id,
						historical_notice=qa_notices[0] if qa_notices else None,
						earthquake_report=eq_rep,
					)
					on_ok(ans, iid)
				except WeatherApiError as exc:
					on_err(self._format_api_error(exc))
				except Exception as exc:
					on_err(str(exc))
				finally:
					tone_player.stop()

			threading.Thread(target=_qa_worker, daemon=True).start()

		def _narrate_answer(answer_text: str) -> None:
			cached_fc = self.client.cache.get(loc.latitude, loc.longitude, self.store.active_model)
			if not isinstance(cached_fc, ForecastReport):
				cached_fc = ForecastReport(
					location_name=loc.display_name(),
					latitude=loc.latitude,
					longitude=loc.longitude,
					model_id=self.store.active_model,
					timezone=loc.timezone,
					elevation_m=None,
					fetched_at="",
					current=CurrentWeather(time=""),
					hourly=[],
					daily=[],
				)
			self._launch_neural_narration(
				raw_text=answer_text,
				report=cached_fc,
				title_slug=f"qa_{loc.name}",
				is_extended_bulletin=False,
			)

		def _show_qa() -> None:
			if self._qa_dlg is not None and self._qa_dlg.IsShown():
				self._qa_dlg.Raise()
				self._qa_dlg.SetFocus()
				return
			gui.mainFrame.prePopup()
			try:
				dlg = WeatherQADialog(
					parent=gui.mainFrame,
					location_label=loc.display_name(),
					lang_preference=self.store.report_language,
					has_api_key=bool(self.store.gemini_api_key.strip()),
					ask_async_fn=_ask_async,
					narrate_answer_fn=_narrate_answer,
					stop_narrator_fn=lambda: self.voice_narrator.stop(),
				)
				self._qa_dlg = dlg
				dlg.ShowModal()
				dlg.Destroy()
				self._qa_dlg = None
			finally:
				gui.mainFrame.postPopup()

		wx.CallAfter(_show_qa)

	def _open_travel_planner_dialog(self) -> None:
		if TravelPlannerDialog is None or gui is None or wx is None:
			saved = self.store.list_locations()
			if len(saved) >= 2:
				self._run_travel_comparison("dashboard", saved)
			else:
				ui.message(
					_("Please save at least two locations first to compare cities.")
				)
			return

		def _show_travel() -> None:
			if self._travel_dlg is not None and self._travel_dlg.IsShown():
				self._travel_dlg.Raise()
				self._travel_dlg.SetFocus()
				return
			gui.mainFrame.prePopup()
			try:
				dlg = TravelPlannerDialog(
					parent=gui.mainFrame,
					store=self.store,
					client=self.client,
					on_run_comparison=self._run_travel_comparison,
				)
				self._travel_dlg = dlg
				dlg.ShowModal()
				dlg.Destroy()
				self._travel_dlg = None
			finally:
				gui.mainFrame.postPopup()

		wx.CallAfter(_show_travel)

	def _run_travel_comparison(self, mode_key: str, chosen_locations: List[SavedLocation]) -> None:
		if len(chosen_locations) < 2:
			return
		model_id = self.store.active_model
		wait_msg = _("Comparing cities and analyzing travel weather conditions, please wait...")

		def _worker() -> None:
			try:
				snapshots = fetch_city_snapshots_parallel(
					client=self.client,
					locations=chosen_locations,
					model_id=model_id,
					include_air_quality=True,
					force_refresh=False,
				)
				if not snapshots:
					_call_on_ui(
						ui.message,
						_("Unable to connect to the weather service. Please check your internet connection."),
					)
					return
				for snap in snapshots:
					self._record_run_snapshot_safe(snap.report)
				comparison = build_travel_comparison(
					cities=snapshots,
					mode=mode_key,
					units=self._unit_preferences(),
				)
				_call_on_ui(self._present_travel_comparison, comparison)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_travel_comparison(self, comparison: TravelComparisonReport) -> None:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		self._last_report_text = format_travel_report_text(comparison, units, lang_pref)
		if comparison.cities:
			target_rep = (
				comparison.cities[1].report
				if (comparison.mode == "route" and len(comparison.cities) >= 2)
				else comparison.cities[0].report
			)
			self._play_weather_sound_for_report(target_rep)
		html_doc = format_travel_report_html(comparison, units, lang_pref)
		title = tr("City Comparison & Travel Weather Planner")
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _fetch_and_present_astronomy(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		model_id = self.store.active_model
		cached = None if force_refresh else self.client.cache.get(loc.latitude, loc.longitude, model_id)

		wait_msg = _("Calculating lunar phase, planets, meteor showers, and space weather, please wait...")

		def _worker() -> None:
			try:
				if isinstance(cached, ForecastReport):
					report = cached
					report.location_name = loc.display_name()
				else:
					report = self.client.fetch_forecast(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						model_id=model_id,
						timezone=loc.timezone,
						force_refresh=force_refresh,
					)
					self._record_run_snapshot_safe(report)
				sw_rep: Optional[SpaceWeatherReport] = None
				try:
					sw_rep = self.space_weather_client.fetch_space_weather(force_refresh=force_refresh)
				except Exception:
					sw_rep = None
				iss_rep: Optional[IssPositionReport] = None
				try:
					_tr, lang_code = get_translator(self.store.report_language)
					iss_rep = self.iss_client.fetch_live_position(
						ref_lat=loc.latitude,
						ref_lon=loc.longitude,
						lang=lang_code,
						force_refresh=force_refresh,
					)
				except Exception:
					iss_rep = None
				_call_on_ui(self._present_astronomy, report, sw_rep, iss_rep)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _auto_detect_current_location(self, silent: bool = False) -> None:
		wait_msg = None if silent else _("Detecting your precise location, please wait...")

		def _worker() -> None:
			try:
				detected: DetectedLocation = detect_current_location(
					lang_preference=self.store.report_language,
				)
				self.store.add_location(
					name=detected.name,
					latitude=detected.latitude,
					longitude=detected.longitude,
					country=detected.country,
					admin1=detected.admin1,
					timezone=detected.timezone,
					set_as_default=False,
					activate=True,
				)
				if not silent:
					msg = format_detected_location_announcement(detected, self.store.report_language)
					_call_on_ui(ui.message, msg)
			except AutoLocationError as exc:
				if not silent:
					_call_on_ui(
						ui.message,
						_("Could not automatically detect your location: {error}").format(error=str(exc)),
					)
			except Exception as exc:
				if not silent:
					_call_on_ui(
						ui.message,
						_("Unexpected error while detecting location: {error}").format(error=str(exc)),
					)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _fetch_and_present_metar(self, icao_code: str = "", force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		model_id = self.store.active_model
		wait_msg = _("Fetching live airport METAR ground-truth observation, please wait...")

		def _worker() -> None:
			try:
				if (icao_code or "").strip():
					obs = self.metar_client.fetch_metar_by_icao(
						icao_code.strip(),
						ref_lat=loc.latitude,
						ref_lon=loc.longitude,
						force_refresh=force_refresh,
					)
				else:
					obs = self.metar_client.fetch_nearest_metar(
						loc.latitude,
						loc.longitude,
						force_refresh=force_refresh,
					)
				model_temp: Optional[float] = None
				cached_fc = self.client.cache.get(loc.latitude, loc.longitude, model_id)
				if isinstance(cached_fc, ForecastReport):
					model_temp = cached_fc.current.temperature_c
				else:
					try:
						fc = self.client.fetch_forecast(
							latitude=loc.latitude,
							longitude=loc.longitude,
							location_name=loc.display_name(),
							model_id=model_id,
							timezone=loc.timezone,
						)
						model_temp = fc.current.temperature_c
					except Exception:
						model_temp = None
				comp = MetarComparisonReport(
					location_name=loc.display_name(),
					observation=obs,
					model_id=model_id,
					model_temp_c=model_temp,
				)
				_call_on_ui(self._present_metar, comp)
			except MetarApiError as exc:
				_call_on_ui(ui.message, _("Airport METAR error: {error}").format(error=str(exc)))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_metar(self, comp: MetarComparisonReport) -> None:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		self._last_report_text = format_metar_text(comp, units, lang_pref)
		if self.store.weather_sounds_enabled:
			self.sound_manager.play_category(
				"metar",
				volume=self.store.weather_sound_volume,
				duration_preset=self.store.weather_sound_duration,
				fallback_category="cloudy",
			)
		ui.message(format_metar_spoken_summary(comp, units, lang_pref))
		html_doc = format_metar_html(comp, units, lang_pref)
		title = _("Live Airport METAR Ground Truth - {location}").format(location=comp.location_name)
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _fetch_and_present_best_time(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		model_id = self.store.active_model
		cached_fc = None if force_refresh else self.client.cache.get(loc.latitude, loc.longitude, model_id)
		cached_aq = None if force_refresh else self.client.air_quality_cache.get(loc.latitude, loc.longitude, "air_quality")
		if isinstance(cached_fc, ForecastReport) and len(cached_fc.hourly) >= 6:
			cached_fc.location_name = loc.display_name()
			self._present_best_time(
				find_best_time_windows(cached_fc, cached_aq if isinstance(cached_aq, AirQualityReport) else None)
			)
			return

		wait_msg = _("Analyzing upcoming hourly windows to find the best time to go out or travel, please wait...")

		def _worker() -> None:
			try:
				fc = self.client.fetch_forecast(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					model_id=model_id,
					timezone=loc.timezone,
					force_refresh=force_refresh,
				)
				aq = cached_aq if isinstance(cached_aq, AirQualityReport) else None
				if aq is None:
					try:
						aq = self.client.fetch_air_quality(
							latitude=loc.latitude,
							longitude=loc.longitude,
							location_name=loc.display_name(),
							timezone=loc.timezone,
						)
					except Exception:
						aq = None
				res = find_best_time_windows(fc, aq)
				_call_on_ui(self._present_best_time, res)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_best_time(self, res: BestTimeReport) -> None:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		self._last_report_text = format_best_time_text(res, units, lang_pref)
		ui.message(format_best_time_spoken(res, lang_pref))
		html_doc = format_best_time_html(res, units, lang_pref)
		title = _("Best Time for Outdoor & Road Travel - {location}").format(location=res.location_name)
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _fetch_and_present_flood_monitor(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		wait_msg = _("Fetching 14-day river discharge and flood forecast (GloFAS), please wait...")

		def _worker() -> None:
			try:
				rep = self.flood_client.fetch_river_discharge(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					force_refresh=force_refresh,
				)
				_call_on_ui(self._present_flood_monitor, rep)
			except FloodApiError as exc:
				_call_on_ui(ui.message, _("River flood monitor error: {error}").format(error=str(exc)))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_flood_monitor(self, rep: FloodMonitorReport) -> None:
		lang_pref = self.store.report_language
		self._last_report_text = format_flood_text(rep, lang_pref)
		if self.store.weather_sounds_enabled:
			self.sound_manager.play_category(
				"flood",
				volume=self.store.weather_sound_volume,
				duration_preset=self.store.weather_sound_duration,
				fallback_category="marine",
			)
		ui.message(format_flood_spoken(rep, lang_pref))
		if not rep.has_river_data:
			return
		html_doc = format_flood_html(rep, lang_pref)
		title = _("River Discharge & Flood Monitor (GloFAS) - {location}").format(location=rep.location_name)
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _schedule_startup_update_check(self) -> None:
		if not should_check_for_updates(
			auto_enabled=self.store.auto_check_updates,
			last_check_ts=self.store.last_update_check_ts,
		):
			try:
				from logHandler import log as _nvda_log  # type: ignore

				_nvda_log.info(
					f"GlobalWeatherModels: Skipping startup update check (enabled={self.store.auto_check_updates}, last_ts={self.store.last_update_check_ts})."
				)
			except Exception:
				pass
			return
		repo = self.store.update_github_repo

		def _run_startup_check() -> None:
			import time as _t

			self.store.last_update_check_ts = int(_t.time())
			res = check_github_latest_release(repo, current_version=CURRENT_ADDON_VERSION)
			if (
				res.status == "update_available"
				and res.latest_version
				and res.latest_version != self.store.skipped_update_version
			):
				_call_on_ui(self._present_startup_update_result, res)
			elif res.status == "update_available":
				try:
					from logHandler import log as _nvda_log  # type: ignore

					_nvda_log.info(
						f"GlobalWeatherModels: Update v{res.latest_version} available but skipped by user preference."
					)
				except Exception:
					pass

		timer = threading.Timer(30.0, lambda: threading.Thread(target=_run_startup_check, daemon=True).start())
		timer.daemon = True
		self._startup_update_timer = timer
		timer.start()

	def _check_updates_interactive(self) -> None:
		wait_msg = _("Checking GitHub Releases for Global Weather Models updates, please wait...")

		def _worker() -> None:
			import time as _t

			self.store.last_update_check_ts = int(_t.time())
			res = check_github_latest_release(
				self.store.update_github_repo,
				current_version=CURRENT_ADDON_VERSION,
			)
			if res.status == "update_available":
				_call_on_ui(self._present_startup_update_result, res)
			elif res.status == "up_to_date":
				_call_on_ui(
					ui.message,
					_("You are already running the latest version (v{version}).").format(
						version=CURRENT_ADDON_VERSION
					),
				)
			else:
				_call_on_ui(
					ui.message,
					_("Unable to check for updates: {error}").format(error=res.error_message),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_startup_update_result(self, result: UpdateCheckResult) -> None:
		if UpdateAvailableDialog is None or gui is None or wx is None:
			ui.message(
				_(
					"A new update for Global Weather Models (v{version}) is available in Settings."
				).format(version=result.latest_version)
			)
			return
		if self._update_dlg is not None and self._update_dlg.IsShown():
			return
		gui.mainFrame.prePopup()
		try:
			dlg = UpdateAvailableDialog(
				gui.mainFrame,
				result,
				on_skip_version=lambda ver: setattr(self.store, "skipped_update_version", ver),
			)
			self._update_dlg = dlg
			dlg.ShowModal()
			dlg.Destroy()
			self._update_dlg = None
		finally:
			gui.mainFrame.postPopup()

	def _fetch_and_present_radar_nowcast(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		radius_km = float(self.store.radar_radius_km)
		cached = (
			None
			if force_refresh
			else self.client.radar_cache.get(loc.latitude, loc.longitude, f"radar:{round(float(radius_km), 1)}")
		)
		wait_msg = _("Scanning directional radar around {location}, please wait...").format(
			location=loc.display_name()
		)

		def _worker() -> None:
			try:
				rep = self.client.fetch_radar_nowcast(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					timezone=loc.timezone,
					radius_km=radius_km,
					force_refresh=force_refresh,
				)
				rep.location_name = loc.display_name()
				_call_on_ui(self._present_radar_nowcast, rep)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while scanning directional radar: {error}").format(error=str(exc)),
				)

		if isinstance(cached, RadarNowcastReport):
			cached.location_name = loc.display_name()
			self._present_radar_nowcast(cached)
		else:
			self._run_async(_worker, announce_fetching=wait_msg)

	def _present_radar_nowcast(self, report: RadarNowcastReport) -> None:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		self._last_report_text = format_radar_text(report, units, lang_pref)
		if self.store.weather_sounds_enabled:
			snd_cat = report.sound_category or "sunny"
			if report.pan_azimuth_deg is not None:
				self.sound_manager.play_panned_category(
					snd_cat,
					azimuth_deg=float(report.pan_azimuth_deg),
					volume=self.store.weather_sound_volume,
					duration_preset=self.store.weather_sound_duration,
					fallback_category="rain",
				)
			else:
				self.sound_manager.play_category(
					snd_cat,
					volume=self.store.weather_sound_volume,
					duration_preset=self.store.weather_sound_duration,
					fallback_category="sunny",
				)
		spoken = format_radar_spoken(report, units, lang_pref)
		ui.message(spoken)
		html_doc = format_radar_html(report, units, lang_pref)
		title = f"{tr('Directional Weather Radar')} - {report.location_name}"
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _fetch_and_present_activity_indexes(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		model_id = self.store.active_model
		cached_fc = None if force_refresh else self.client.cache.get(loc.latitude, loc.longitude, model_id)
		cached_aq = (
			None
			if force_refresh
			else self.client.air_quality_cache.get(loc.latitude, loc.longitude, "air_quality")
		)
		wait_msg = _("Calculating daily activity indexes for {location}, please wait...").format(
			location=loc.display_name()
		)

		def _worker() -> None:
			try:
				fc_rep = self.client.fetch_forecast(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					model_id=model_id,
					timezone=loc.timezone,
					force_refresh=force_refresh,
				)
				aq_rep: Optional[AirQualityReport] = None
				try:
					aq_rep = self.client.fetch_air_quality(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						timezone=loc.timezone,
						force_refresh=force_refresh,
					)
				except Exception:
					aq_rep = None
				fc_rep.location_name = loc.display_name()
				act_rep = compute_activity_indexes(fc_rep, aq_rep)
				_call_on_ui(self._present_activity_indexes, act_rep)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while computing activity indexes: {error}").format(error=str(exc)),
				)

		if isinstance(cached_fc, ForecastReport) and isinstance(cached_aq, AirQualityReport):
			cached_fc.location_name = loc.display_name()
			self._present_activity_indexes(compute_activity_indexes(cached_fc, cached_aq))
		else:
			self._run_async(_worker, announce_fetching=wait_msg)

	def _present_activity_indexes(self, report: ActivityIndexesReport) -> None:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		self._last_report_text = format_activity_indexes_text(report, units, lang_pref)
		brief = format_activity_indexes_brief_summary(
			report,
			enabled_keys=self.store.activity_indexes_in_reports or ["driving", "respiratory", "outdoor"],
			lang_preference=lang_pref,
		)
		if brief:
			ui.message(brief)
		html_doc = format_activity_indexes_html(report, units, lang_pref)
		title = f"{tr('Daily Activity Indexes')} - {report.location_name}"
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _execute_hub_action(self, action_id: str) -> None:
		dispatch: Dict[str, Callable[[], None]] = {
			"speak_weather": lambda: self._fetch_and_present_weather(full_report=False, force_refresh=False),
			"detailed_report": lambda: self._fetch_and_present_weather(full_report=True, force_refresh=False),
			"weekly_outlook": lambda: self._fetch_and_present_weekly_outlook(force_refresh=False),
			"ensemble_forecast": lambda: self._fetch_and_present_ensemble(force_refresh=False),
			"compare_models": lambda: self._fetch_and_compare_models(force_refresh=False),
			"run_diff_climate": lambda: self._fetch_and_present_diff_and_climate(force_refresh=False),
			"radar_nowcast": lambda: self._fetch_and_present_radar_nowcast(force_refresh=False),
			"activity_indexes": lambda: self._fetch_and_present_activity_indexes(force_refresh=False),
			"air_quality": lambda: self._fetch_and_present_air_quality(force_refresh=False),
			"marine_weather": lambda: self._fetch_and_present_marine(force_refresh=False),
			"astronomy_report": lambda: self._fetch_and_present_astronomy(force_refresh=False),
			"severe_alerts": lambda: self._check_and_present_severe_alerts(force_refresh=False),
			"earthquake_monitor": self._open_earthquake_dialog,
			"auto_detect_location": lambda: self._auto_detect_current_location(silent=False),
			"metar_airport": lambda: self._fetch_and_present_metar(force_refresh=False),
			"best_time_finder": lambda: self._fetch_and_present_best_time(force_refresh=False),
			"space_weather_planets": lambda: self._fetch_and_present_astronomy(force_refresh=False),
			"flood_monitor": lambda: self._fetch_and_present_flood_monitor(force_refresh=False),
			"model_accuracy_lab": lambda: self._fetch_and_present_model_accuracy(force_refresh=False),
			"disasters_monitor": lambda: self._fetch_and_present_disasters(force_refresh=False),
			"prayer_twilight_iss": lambda: self._fetch_and_present_prayer_twilight_iss(force_refresh=False),
			"sources_diagnostics": lambda: self._fetch_and_present_diagnostics(),
			"climate_trends": lambda: self._fetch_and_present_climate_trends(force_refresh=False),
			"generate_podcast": lambda: self._generate_weather_podcast_episode(scheduled=False),
			"regional_bulletin": self._open_regional_bulletin_dialog,
			"on_this_day": lambda: self._fetch_and_present_on_this_day(force_refresh=False),
			"toggle_quiet_hours": lambda: self._toggle_quiet_hours(),
			"rerun_first_run_wizard": self._open_first_run_wizard,
			"export_latest_csv": self._prompt_export_latest_csv,
			"weather_bulletin": lambda: self._fetch_and_present_bulletin(force_refresh=False),
			"narrate_bulletin": lambda: self._narrate_broadcast_bulletin(force_refresh=False),
			"narrate_current": lambda: self._narrate_current_weather(force_refresh=False),
			"weather_qa": self._open_weather_qa_dialog,
			"sonification": self._open_sonification_dialog,
			"pause_narrator": lambda: self.script_toggleNarratorPause(None),
			"stop_sound": lambda: self.script_stopWeatherSound(None),
			"save_mp3": self._prompt_and_save_last_narration_mp3,
			"toggle_sounds": lambda: self.script_toggleWeatherSounds(None),
			"historical_archive": self._open_historical_archive_dialog,
			"travel_planner": self._open_travel_planner_dialog,
			"manage_locations": self._open_manager_dialog,
			"cycle_model": lambda: self.script_cycleWeatherModel(None),
			"force_refresh": lambda: self._fetch_and_present_weather(full_report=False, force_refresh=True),
			"copy_last_report": self._copy_last_or_active_report,
			"open_settings": self._open_settings_panel,
			"check_updates": self._check_updates_interactive,
			"open_help": lambda: self.script_openAddonHelp(None),
		}
		fn = dispatch.get(action_id)
		if fn is not None:
			fn()

	def _open_command_hub_dialog(self) -> None:
		if WeatherCommandHubDialog is None or gui is None or wx is None:
			self._open_manager_dialog()
			return

		def _show_hub() -> None:
			if self._hub_dlg is not None and self._hub_dlg.IsShown():
				self._hub_dlg.Raise()
				self._hub_dlg.SetFocus()
				return
			gui.mainFrame.prePopup()
			try:
				dlg = WeatherCommandHubDialog(
					parent=gui.mainFrame,
					store=self.store,
					on_execute_action=self._execute_hub_action,
					on_open_settings=self._open_settings_panel,
				)
				self._hub_dlg = dlg
				dlg.ShowModal()
				dlg.Destroy()
				self._hub_dlg = None
			finally:
				gui.mainFrame.postPopup()

		wx.CallAfter(_show_hub)

	def _format_earthquake_error(self, error: EarthquakeApiError) -> str:
		if error.kind == "timeout":
			return _("Earthquake service request timed out. Please check your internet connection.")
		if error.kind == "network":
			return _("Unable to reach the earthquake monitoring service. Please check your internet connection.")
		if error.kind == "http":
			return _("Earthquake service returned an HTTP error ({detail}).").format(detail=str(error))
		return _("Failed to retrieve earthquake data: {detail}").format(detail=str(error))

	def _open_earthquake_dialog(self) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		if EarthquakeMonitorDialog is None or gui is None or wx is None:
			self._fetch_and_present_earthquakes(loc, mode="nearby_7d", force_refresh=False)
			return

		def _show_eq() -> None:
			if self._earthquake_dlg is not None and self._earthquake_dlg.IsShown():
				self._earthquake_dlg.Raise()
				self._earthquake_dlg.SetFocus()
				return
			gui.mainFrame.prePopup()
			try:
				dlg = EarthquakeMonitorDialog(
					parent=gui.mainFrame,
					location_label=loc.display_name(),
					radius_km=self.store.earthquake_radius_km,
					source_mode=self.store.earthquake_source,
					on_view_report=lambda mode_key: self._fetch_and_present_earthquakes(
						loc, mode=mode_key, force_refresh=False
					),
				)
				self._earthquake_dlg = dlg
				dlg.ShowModal()
				dlg.Destroy()
				self._earthquake_dlg = None
			finally:
				gui.mainFrame.postPopup()

		wx.CallAfter(_show_eq)

	def _fetch_and_present_earthquakes(
		self,
		loc: SavedLocation,
		mode: str = "nearby_7d",
		force_refresh: bool = False,
	) -> None:
		radius_km = float(self.store.earthquake_radius_km)
		source_mode = self.store.earthquake_source
		wait_msg = _("Fetching seismic monitoring data from USGS and EMSC, please wait...")

		def _worker() -> None:
			try:
				cached_fc = self.client.cache.get(loc.latitude, loc.longitude, self.store.active_model)
				tz_name = cached_fc.timezone if isinstance(cached_fc, ForecastReport) else loc.timezone
				utc_off = cached_fc.utc_offset_seconds if isinstance(cached_fc, ForecastReport) else None
				if mode == "nearby_30d":
					rep = self.earthquake_client.fetch_nearby(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						radius_km=radius_km,
						min_magnitude=2.0,
						days=30,
						source_mode=source_mode,
						timezone_name=tz_name,
						utc_offset_seconds=utc_off,
						force_refresh=force_refresh,
					)
				elif mode == "global_24h":
					rep = self.earthquake_client.fetch_global_significant(
						location_name=loc.display_name(),
						latitude=loc.latitude,
						longitude=loc.longitude,
						min_magnitude=5.0,
						days=1,
						source_mode=source_mode,
						timezone_name=tz_name,
						utc_offset_seconds=utc_off,
						force_refresh=force_refresh,
					)
				elif mode == "global_7d":
					rep = self.earthquake_client.fetch_global_significant(
						location_name=loc.display_name(),
						latitude=loc.latitude,
						longitude=loc.longitude,
						min_magnitude=5.0,
						days=7,
						source_mode=source_mode,
						timezone_name=tz_name,
						utc_offset_seconds=utc_off,
						force_refresh=force_refresh,
					)
				elif mode == "historical":
					rep = self.earthquake_client.fetch_historical_archive(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						radius_km=radius_km,
						min_magnitude=5.0,
						start_date="1900-01-01",
						timezone_name=tz_name,
						utc_offset_seconds=utc_off,
						force_refresh=force_refresh,
					)
				else:
					rep = self.earthquake_client.fetch_nearby(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						radius_km=radius_km,
						min_magnitude=2.0,
						days=7,
						source_mode=source_mode,
						timezone_name=tz_name,
						utc_offset_seconds=utc_off,
						force_refresh=force_refresh,
					)
				_call_on_ui(self._present_earthquakes, rep)
			except EarthquakeApiError as exc:
				_call_on_ui(ui.message, self._format_earthquake_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching earthquake data: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_earthquakes(self, report: EarthquakeReport) -> None:
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		self._last_report_text = format_earthquake_text(report, lang_pref)
		if self.store.weather_sounds_enabled and report.events:
			played = self.sound_manager.play_category(
				"earthquake",
				volume=self.store.weather_sound_volume,
				duration_preset=self.store.weather_sound_duration,
				fallback_category="alert",
			)
			if not played:
				_safe_beep(220, 120)
		spoken = format_earthquake_spoken_summary(report, lang_pref)
		ui.message(spoken)
		html_doc = format_earthquake_html(report, lang_pref)
		title = f"{tr('Earthquake Monitor')} - {report.location_name}"
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _present_astronomy(
		self,
		report: ForecastReport,
		space_weather: Optional[SpaceWeatherReport] = None,
		iss_position: Optional[IssPositionReport] = None,
	) -> None:
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		astro: AstronomyReport = build_astronomy_report(
			report,
			space_weather=space_weather,
			prayer_method=self.store.prayer_method,
			prayer_asr_madhhab=self.store.prayer_asr_madhhab,
			iss_position=iss_position,
		)
		self._last_report_text = format_astronomy_report_text(astro, lang_pref)
		if self.store.weather_sounds_enabled:
			if space_weather is not None and getattr(space_weather, "is_geomagnetic_storm", False):
				snd_cat = "space_weather"
			else:
				snd_cat = "astronomy"
			fallback_cat = "clear_night" if astro.night_sky.score_out_of_100 >= 60 else "cloudy"
			self.sound_manager.play_category(
				snd_cat,
				volume=self.store.weather_sound_volume,
				duration_preset=self.store.weather_sound_duration,
				fallback_category=fallback_cat,
			)
		html_doc = format_astronomy_report_html(astro, lang_pref)
		title = f"{tr('Astronomy, Moon Phase & Night-Sky Report')} - {report.location_name}"
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _stub_report_for_location(self, loc: SavedLocation, weather_code: Optional[int] = None) -> ForecastReport:
		cached_fc = self.client.cache.get(loc.latitude, loc.longitude, self.store.active_model)
		if isinstance(cached_fc, ForecastReport):
			return cached_fc
		return ForecastReport(
			location_name=loc.display_name(),
			latitude=loc.latitude,
			longitude=loc.longitude,
			model_id=self.store.active_model,
			timezone=loc.timezone,
			elevation_m=None,
			fetched_at="",
			current=CurrentWeather(time="", weather_code=weather_code, is_day=True),
			hourly=[],
			daily=[],
		)

	def _fetch_and_present_historical_day(
		self,
		loc: SavedLocation,
		target_date_iso: str,
		narrate_only: bool = False,
		event_hint: Optional[str] = None,
	) -> None:
		try:
			is_pre_1940 = int(target_date_iso[:4]) < ERA5_MIN_YEAR
		except Exception:
			is_pre_1940 = False

		wait_msg = (
			_("Searching pre-1940 NOAA GHCN-Daily historical station archive for {date}, please wait...").format(
				date=target_date_iso
			)
			if is_pre_1940
			else _("Fetching historical weather archive for {date}, please wait...").format(
				date=target_date_iso
			)
		)

		def _on_ghcn_status(code: str) -> None:
			if code == "preparing_ghcn_index":
				_call_on_ui(
					ui.message,
					_(
						"Preparing global NOAA GHCN-Daily historical station index for the first time, please wait a few seconds..."
					),
				)
			elif code == "searching_ghcn_stations":
				_call_on_ui(ui.message, _("Searching for nearest historical weather stations..."))
			elif code == "expanding_ghcn_radius":
				_call_on_ui(
					ui.message,
					_("No local historical station found; expanding search to neighboring regions..."),
				)

		def _worker() -> None:
			try:
				if is_pre_1940:
					hist_rep: HistoricalDayReport = self.ghcn_client.fetch_pre1940_day(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						target_date=target_date_iso,
						timezone=loc.timezone,
						on_status=_on_ghcn_status,
						force_refresh=False,
					)
				else:
					hist_rep = self.client.fetch_historical_day(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						target_date=target_date_iso,
						timezone=loc.timezone,
						climate_cache=self.climate_cache,
						force_refresh=False,
						include_cause=True,
						event_hint=event_hint,
					)
					enrich_historical_day_cause_with_fallback(
						report=hist_rep,
						units=self._unit_preferences(),
						lang_preference=self.store.report_language,
						ai_enabled=bool(self.store.ai_analyst_enabled),
						api_key=self.store.gemini_api_key,
						ai_model=self.store.ai_analyst_model,
					)
				if narrate_only:
					script_txt = format_historical_day_narration(
						hist_rep,
						self._unit_preferences(),
						self.store.report_language,
					)
					stub_fc = self._stub_report_for_location(loc, weather_code=hist_rep.weather_code)
					_call_on_ui(
						self._launch_neural_narration,
						script_txt,
						stub_fc,
						f"historical_{loc.name}_{hist_rep.date}",
						False,
					)
				else:
					_call_on_ui(self._present_historical_day, loc, hist_rep)
			except GhcnNoDataError as exc:
				_call_on_ui(
					ui.message,
					_(
						"No NOAA GHCN-Daily historical station within {km} km has recorded observations for {location} on {date}."
					).format(
						km=int(exc.max_distance_km),
						location=loc.display_name(),
						date=exc.target_date,
					),
				)
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_historical_day(self, loc: SavedLocation, hist_rep: HistoricalDayReport) -> None:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		self._last_report_text = format_historical_day_text(hist_rep, units, lang_pref)
		if getattr(hist_rep, "is_regional_fallback", False) and hist_rep.station_name:
			ui.message(
				format_regional_fallback_warning(
					hist_rep.station_name,
					hist_rep.station_distance_km,
					_lang,
				)
			)
		if self.store.weather_sounds_enabled:
			hist_cat = select_historical_sound(self.sound_manager.sounds_dir)
			played_hist = bool(
				hist_cat
				and self.sound_manager.play_category(
					hist_cat,
					volume=self.store.weather_sound_volume,
					duration_preset=self.store.weather_sound_duration,
				)
			)
			if not played_hist:
				self.sound_manager.play_for_weather(
					weather_code=hist_rep.weather_code,
					is_day=True,
					wind_speed_kmh=hist_rep.wind_max_kmh,
					wind_threshold_kmh=float(self.store.wind_sound_threshold_kmh),
					volume=self.store.weather_sound_volume,
					duration_preset=self.store.weather_sound_duration,
					enabled=True,
				)
		html_doc = format_historical_day_html(hist_rep, units, lang_pref)
		title = f"{tr('Historical Weather Archive')} ({hist_rep.date}) - {hist_rep.location_name}"
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _show_period_error(self, code: str) -> None:
		if code == "start_after_end":
			ui.message(_("Invalid historical period: the start date must be on or before the end date."))
		elif code == "end_in_future":
			ui.message(_("Invalid historical period: the end date cannot be later than yesterday."))
		else:
			ui.message(
				_(
					"Invalid historical period. Choose a start and end date between 1763-01-01 and yesterday."
				)
			)

	def _fetch_and_present_extreme_records(
		self,
		loc: SavedLocation,
		force_refresh: bool = False,
		narrate_only: bool = False,
		start_date: str = "",
		end_date: str = "",
	) -> None:
		start_raw = (start_date or "").strip() or "1940-01-01"
		end_raw = (end_date or "").strip() or latest_available_archive_date().isoformat()
		try:
			start_dt, end_dt = validate_historical_period(start_raw, end_raw, allow_pre_1940=True)
		except HistoricalPeriodError as exc:
			self._show_period_error(exc.code)
			return
		source = extreme_period_source(start_dt, end_dt)
		start_iso = start_dt.isoformat()
		end_iso = end_dt.isoformat()

		cached = (
			None
			if force_refresh
			else self.extreme_records_cache.get(
				loc.latitude,
				loc.longitude,
				location_name=loc.display_name(),
				start_date=start_iso,
				end_date=end_iso,
				source=source,
			)
		)
		if isinstance(cached, CityExtremeRecords) and (
			narrate_only or source == "ghcn_daily" or cached.top_record_causes
		):
			if narrate_only:
				script_txt = format_extreme_records_narration(
					cached,
					self._unit_preferences(),
					self.store.report_language,
				)
				self._launch_neural_narration(
					script_txt,
					self._stub_report_for_location(loc),
					title_slug=f"extremes_{loc.name}",
					is_extended_bulletin=False,
				)
			else:
				self._present_extreme_records(cached)
			return

		wait_msg = _(
			"Analyzing historical extreme weather records for the selected period and their synoptic causes, please wait..."
		)

		def _on_ghcn_status(code: str) -> None:
			if code == "preparing_ghcn_index":
				_call_on_ui(
					ui.message,
					_(
						"Preparing global NOAA GHCN-Daily historical station index for the first time, please wait a few seconds..."
					),
				)
			elif code == "searching_ghcn_stations":
				_call_on_ui(ui.message, _("Searching for nearest historical weather stations..."))
			elif code == "expanding_ghcn_radius":
				_call_on_ui(
					ui.message,
					_("No local historical station found; expanding search to neighboring regions..."),
				)

		def _worker() -> None:
			try:
				if source == "ghcn_daily":
					records: CityExtremeRecords = self.ghcn_client.fetch_pre1940_extreme_records(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						start_date=start_iso,
						end_date=end_iso,
						on_status=_on_ghcn_status,
						force_refresh=force_refresh,
					)
					try:
						self.extreme_records_cache.put(loc.latitude, loc.longitude, records, source=source)
					except Exception:
						pass
				else:
					records = self.client.fetch_city_extreme_records(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						timezone=loc.timezone,
						extreme_cache=self.extreme_records_cache,
						force_refresh=force_refresh,
						include_top_causes=True,
						start_date=start_iso,
						end_date=end_iso,
						ghcn_client=self.ghcn_client,
						on_status=_on_ghcn_status,
					)
				if narrate_only:
					script_txt = format_extreme_records_narration(
						records,
						self._unit_preferences(),
						self.store.report_language,
					)
					_call_on_ui(
						self._launch_neural_narration,
						script_txt,
						self._stub_report_for_location(loc),
						f"extremes_{loc.name}",
						False,
					)
				else:
					_call_on_ui(self._present_extreme_records, records)
			except GhcnNoDataError as exc:
				_call_on_ui(ui.message, str(exc))
			except WeatherApiError as exc:
				_call_on_ui(ui.message, self._format_api_error(exc))
			except ValueError as exc:
				_call_on_ui(ui.message, str(exc))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_extreme_records(self, records: CityExtremeRecords) -> None:
		units = self._unit_preferences()
		lang_pref = self.store.report_language
		tr, _lang = get_translator(lang_pref)
		self._last_report_text = format_extreme_records_text(records, units, lang_pref)
		if getattr(records, "regional_fallback_used", False) and (records.station_name or records.station_id):
			ui.message(
				format_regional_fallback_warning(
					records.station_name or records.station_id,
					records.station_distance_km,
					_lang,
				)
			)
		if getattr(records, "pre1940_unavailable", False):
			warn_prefix = "تنبيه: " if _lang == "ar" else "Warning: "
			ui.message(warn_prefix + pre1940_unavailable_warning(lang_pref))
		if self.store.weather_sounds_enabled:
			hist_cat = select_historical_sound(self.sound_manager.sounds_dir) or "windy"
			self.sound_manager.play_category(
				hist_cat,
				volume=self.store.weather_sound_volume,
				duration_preset=self.store.weather_sound_duration,
				fallback_category="windy",
			)
		html_doc = format_extreme_records_html(records, units, lang_pref)
		title = (
			f"{_('Historical Extreme Weather Records')} ({records.start_date} – {records.end_date}) - {records.location_name}"
		)
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _fetch_and_present_historical_chronicles(
		self,
		loc: SavedLocation,
		topic: str = "all",
		era: str = "all_ages",
		narrate_only: bool = False,
	) -> None:
		api_key = (self.store.gemini_api_key or "").strip()
		if not api_key:
			ui.message(
				_(
					"Historical Chronicles across the ages require a free Gemini API key. Open NVDA Settings > Global Weather Models to add your Gemini API key."
				)
			)
			return

		wait_msg = _(
			"Researching documented historical climate and seismic chronicles across the ages via Gemini AI, please wait..."
		)

		def _worker() -> None:
			try:
				plain_txt, html_doc = generate_historical_chronicles_report(
					location_name=loc.display_name(),
					latitude=loc.latitude,
					longitude=loc.longitude,
					api_key=api_key,
					topic=topic,
					era=era,
					lang_preference=self.store.report_language,
					ai_model=self.store.ai_analyst_model,
				)
				if narrate_only:
					_call_on_ui(
						self._launch_neural_narration,
						plain_txt,
						self._stub_report_for_location(loc),
						f"chronicles_{loc.name}_{topic}",
						False,
					)
				else:
					def _present() -> None:
						self._last_report_text = plain_txt
						if self.store.weather_sounds_enabled:
							hist_cat = select_historical_sound(self.sound_manager.sounds_dir) or "windy"
							self.sound_manager.play_category(
								hist_cat,
								volume=self.store.weather_sound_volume,
								duration_preset=self.store.weather_sound_duration,
								fallback_category="windy",
							)
						title = _("Historical Climate & Seismic Chronicles Across the Ages - {location}").format(
							location=loc.display_name()
						)
						ui.browseableMessage(html_doc, title=title, isHtml=True)

					_call_on_ui(_present)
			except GeminiAnalystError as exc:
				_call_on_ui(
					ui.message,
					_("Unable to generate historical chronicles via Gemini: {error}").format(error=str(exc)),
				)
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching weather: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _open_historical_archive_dialog(self) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		cached_ext = self.extreme_records_cache.get(
			loc.latitude, loc.longitude, location_name=loc.display_name()
		)
		if HistoricalWeatherDialog is None or gui is None or wx is None:
			self._fetch_and_present_historical_day(
				loc,
				latest_available_archive_date().isoformat(),
				narrate_only=False,
			)
			return

		def _show_hist() -> None:
			if self._historical_dlg is not None and self._historical_dlg.IsShown():
				self._historical_dlg.Raise()
				self._historical_dlg.SetFocus()
				return
			gui.mainFrame.prePopup()
			try:
				dlg = HistoricalWeatherDialog(
					parent=gui.mainFrame,
					location_label=loc.display_name(),
					on_view_day=lambda iso: self._fetch_and_present_historical_day(loc, iso, narrate_only=False),
					on_narrate_day=lambda iso: self._fetch_and_present_historical_day(loc, iso, narrate_only=True),
					on_view_extremes=lambda force, start_iso="", end_iso="": self._fetch_and_present_extreme_records(
						loc,
						force_refresh=force,
						narrate_only=False,
						start_date=start_iso,
						end_date=end_iso,
					),
					on_narrate_extremes=lambda start_iso="", end_iso="": self._fetch_and_present_extreme_records(
						loc,
						force_refresh=False,
						narrate_only=True,
						start_date=start_iso,
						end_date=end_iso,
					),
					on_stop_audio=lambda: self.voice_narrator.stop(),
					cached_extremes=cached_ext,
					on_inspect_extreme=lambda iso, hint: self._fetch_and_present_historical_day(
						loc, iso, narrate_only=False, event_hint=hint
					),
					on_view_chronicles=lambda topic, era: self._fetch_and_present_historical_chronicles(
						loc, topic=topic, era=era, narrate_only=False
					),
					on_narrate_chronicles=lambda topic, era: self._fetch_and_present_historical_chronicles(
						loc, topic=topic, era=era, narrate_only=True
					),
				)
				self._historical_dlg = dlg
				dlg.ShowModal()
				dlg.Destroy()
				self._historical_dlg = None
			finally:
				gui.mainFrame.postPopup()

		wx.CallAfter(_show_hist)

	def _prompt_and_save_last_narration_mp3(self) -> None:
		if not self.voice_narrator.has_exportable_narration:
			if ui is not None:
				ui.message(
					_(
						"No narrated weather bulletin yet. Press NVDA+W then V to listen to a bulletin first."
					)
				)
			return

		if wx is None or gui is None or not hasattr(wx, "FileDialog"):
			return

		def _show_save_dlg() -> None:
			raw_slug = self.voice_narrator.last_title_slug or "weather_bulletin"
			safe_slug = "".join(ch if (ch.isalnum() or ch in ("_", "-")) else "_" for ch in raw_slug).strip("_") or "weather_bulletin"

			last_music = self.voice_narrator.last_music_track_path
			fallback_music = last_music or self._resolve_bulletin_music_filepath(None, self._last_report_text)
			export_with_music = False

			gui.mainFrame.prePopup()
			try:
				if fallback_music and hasattr(wx, "SingleChoiceDialog"):
					mode_choices = [
						_("Full broadcast bulletin mixed with background music (WAV)"),
						_("Narrator voice only (without background music)"),
					]
					mode_dlg = wx.SingleChoiceDialog(
						gui.mainFrame,
						_("Choose how you would like to export the narrated weather bulletin:"),
						_("Export Weather Bulletin Audio"),
						mode_choices,
					)
					mode_dlg.SetSelection(0 if last_music else 1)
					try:
						if mode_dlg.ShowModal() != wx.ID_OK:
							return
						export_with_music = mode_dlg.GetSelection() == 0
					finally:
						mode_dlg.Destroy()

				audio_ext = "wav" if export_with_music else self.voice_narrator.last_audio_extension
				is_wav = audio_ext == "wav"
				dlg_title = _("Save Weather Narration as WAV") if is_wav else _("Save Weather Narration as MP3")
				wildcard = _("WAV Audio (*.wav)|*.wav") if is_wav else _("MP3 Audio (*.mp3)|*.mp3")
				suffix_slug = f"{safe_slug}_broadcast_mix" if export_with_music else safe_slug

				dlg = wx.FileDialog(
					gui.mainFrame,
					message=dlg_title,
					defaultFile=f"{suffix_slug}.{audio_ext}",
					wildcard=wildcard,
					style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
				)
				try:
					if dlg.ShowModal() != wx.ID_OK:
						return
					dest_path = dlg.GetPath()
				finally:
					dlg.Destroy()
			finally:
				gui.mainFrame.postPopup()

			if not dest_path:
				return
			if not dest_path.lower().endswith(f".{audio_ext}"):
				dest_path += f".{audio_ext}"

			def _export_worker() -> None:
				try:
					if export_with_music and fallback_music:
						saved = self.voice_narrator.export_last_broadcast_mix(
							dest_path,
							music_track_path=fallback_music,
							intro_outro_enabled=self.store.music_intro_outro_enabled,
							intro_volume_pct=self.store.music_intro_volume_pct,
							duck_volume_pct=self.store.music_duck_volume_pct,
						)
					else:
						saved = self.voice_narrator.export_last_mp3(dest_path)
					saved_msg = (
						_("Weather narration saved as WAV: {path}").format(path=saved)
						if saved.lower().endswith(".wav")
						else _("Weather narration saved as MP3: {path}").format(path=saved)
					)
					_call_on_ui(ui.message, saved_msg)
				except Exception as exc:
					err_msg = (
						_("Failed to save WAV file: {error}").format(error=str(exc))
						if is_wav
						else _("Failed to save MP3 file: {error}").format(error=str(exc))
					)
					_call_on_ui(ui.message, err_msg)

			wait_msg = (
				_("Mixing and saving full broadcast audio bulletin...")
				if export_with_music
				else (_("Saving WAV audio bulletin...") if is_wav else _("Saving MP3 audio bulletin..."))
			)
			self._run_async(_export_worker, announce_fetching=wait_msg)

		wx.CallAfter(_show_save_dlg)

	def _open_settings_panel(self) -> None:
		try:
			gui.mainFrame.popupSettingsDialog(
				settingsDialogs.NVDASettingsDialog,
				GlobalWeatherSettingsPanel,
			)
		except AttributeError:
			gui.mainFrame._popupSettingsDialog(
				settingsDialogs.NVDASettingsDialog,
				GlobalWeatherSettingsPanel,
			)

	def _open_manager_dialog(self) -> None:
		def _show() -> None:
			if self._manager_dlg is not None and self._manager_dlg.IsShown():
				self._manager_dlg.Raise()
				self._manager_dlg.SetFocus()
				return
			gui.mainFrame.prePopup()
			try:
				dlg = WeatherManagerDialog(
					parent=gui.mainFrame,
					store=self.store,
					client=self.client,
					on_speak_weather=lambda: self._fetch_and_present_weather(full_report=False),
					on_show_full_report=lambda: self._fetch_and_present_weather(full_report=True),
					on_compare_models=lambda: self._fetch_and_compare_models(force_refresh=False),
					on_copy_report=self._copy_last_or_active_report,
					on_force_refresh=lambda: self._fetch_and_present_weather(
						full_report=False, force_refresh=True
					),
					on_open_settings=self._open_settings_panel,
					on_show_bulletin=lambda: self._fetch_and_present_bulletin(force_refresh=False),
					on_show_weekly_outlook=lambda: self._fetch_and_present_weekly_outlook(force_refresh=False),
					on_show_air_quality=lambda: self._fetch_and_present_air_quality(force_refresh=False),
					on_show_marine=lambda: self._fetch_and_present_marine(force_refresh=False),
					on_show_alerts=lambda: self._check_and_present_severe_alerts(force_refresh=False),
					on_open_sonification=self._open_sonification_dialog,
					on_narrate_bulletin=lambda: self._narrate_broadcast_bulletin(force_refresh=False),
					on_save_mp3=self._prompt_and_save_last_narration_mp3,
					on_auto_detect_location=lambda: self._auto_detect_current_location(silent=False),
				)
				self._manager_dlg = dlg
				dlg.ShowModal()
				dlg.Destroy()
				self._manager_dlg = None
			finally:
				gui.mainFrame.postPopup()

		wx.CallAfter(_show)

	# --- Input Gestures & Assignable Scripts ---

	@_weather_script(
		# Translators: Input help message for NVDA+W command layer entry shortcut.
		description=_(
			"Activates the Global Weather Models command layer (then press Tab for Command Hub, W for current weather, Z for directional radar, J for activity indexes, Shift+N for national & regional broadcast weather bulletin, Shift+L to auto-detect your precise location, Shift+M for live airport METAR verification, Shift+B for best outdoor & travel time windows, Shift+O for river discharge & flood monitor, Shift+A for model accuracy lab, Shift+D for global natural disasters, Shift+P for prayer times, twilight & live ISS, Shift+H for data sources health diagnostics, Shift+C for city climate change trends across decades, Shift+K to generate a personal weather podcast MP3, Shift+E for earthquake monitor, V for human-voice bulletin, Shift+V for human-voice current weather, B for broadcast bulletin, F for 7-day outlook, N for 14-day ensemble probabilities, I for run-to-run diff & climate normals, Q to ask Gemini about weather, T for travel & city comparison, Y for astronomy, bright planets, meteor showers, space weather, prayer times, ISS, Hijri date & eclipses, U for historical weather archive and period-customizable extreme records, A for air quality & dust, O for marine weather & tides, E for severe alerts, G for audio sonification, D for detailed report, C to compare models, H for help, F1 for the add-on user guide)."
		),
		gesture="kb:NVDA+w",
	)
	def script_activateCommandLayer(self, gesture: Any) -> None:
		self._activate_layer()

	@_weather_script(
		# Translators: Input help message for Earthquake Monitor & Seismic Archive.
		description=_(
			"Opens the Earthquake Monitor (USGS & EMSC) for nearby tremors, major global earthquakes, tsunami flags, and historical archive since 1900."
		),
	)
	def script_openEarthquakeMonitor(self, gesture: Any) -> None:
		self._open_earthquake_dialog()

	@_weather_script(
		# Translators: Input help message for auto-detecting precise user location.
		description=_(
			"Detects your precise current location using Windows Location (with IP fallback) and sets it as the active location."
		),
	)
	def script_autoDetectLocation(self, gesture: Any) -> None:
		self._auto_detect_current_location(silent=False)

	@_weather_script(
		# Translators: Input help message for fetching live airport METAR observation.
		description=_(
			"Fetches live measured airport weather (METAR) from the nearest station and compares it with the active global weather model."
		),
	)
	def script_showAirportMetar(self, gesture: Any) -> None:
		self._fetch_and_present_metar(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for finding best 2-3 hour windows for outdoor and travel.
		description=_(
			"Finds the best upcoming 2 to 3 hour time windows for outdoor walking/sports and road travel over the next 24 to 48 hours."
		),
	)
	def script_showBestTimeWindows(self, gesture: Any) -> None:
		self._fetch_and_present_best_time(force_refresh=False)

	def _fetch_and_present_model_accuracy(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		wait_msg = _("Evaluating global weather model accuracy for your city, please wait...")

		def _worker() -> None:
			try:
				from datetime import datetime, timezone as dt_timezone

				loc_key = make_location_key(loc.latitude, loc.longitude)
				today_iso = datetime.now(dt_timezone.utc).strftime("%Y-%m-%d")
				# Record today's snapshot for active model if cached or fetchable
				try:
					cur_rep = self.client.fetch_forecast(
						latitude=loc.latitude,
						longitude=loc.longitude,
						location_name=loc.display_name(),
						model_id=self.store.active_model,
						timezone=loc.timezone,
						force_refresh=force_refresh,
					)
					self.accuracy_store.record_forecast_snapshot(cur_rep, today_iso=today_iso)
					if cur_rep.daily and cur_rep.daily[0].date:
						self.accuracy_store.verify_actuals(
							location_key=loc_key,
							target_date=cur_rep.daily[0].date[:10],
							actual_max_c=cur_rep.daily[0].temp_max_c,
							actual_min_c=cur_rep.daily[0].temp_min_c,
							actual_current_c=cur_rep.current.temperature_c,
							source="open_meteo",
						)
				except Exception:
					pass
				# Also verify today's current temp from nearest airport METAR when available
				try:
					obs = self.metar_client.fetch_nearest_metar(loc.latitude, loc.longitude, force_refresh=force_refresh)
					if obs.temp_c is not None:
						self.accuracy_store.verify_actuals(
							location_key=loc_key,
							target_date=today_iso,
							actual_current_c=obs.temp_c,
							source="metar",
						)
				except Exception:
					pass

				acc_rep = self.accuracy_store.compute_leaderboard(
					location_key=loc_key,
					location_name=loc.display_name(),
					window_days=30,
				)
				if (
					self.store.auto_select_accurate_model
					and acc_rep.recommended_model_id
					and acc_rep.recommended_model_id != self.store.active_model
				):
					self.store.active_model = acc_rep.recommended_model_id
				_call_on_ui(self._present_model_accuracy, acc_rep)
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while computing model accuracy: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_model_accuracy(self, report: ModelAccuracyReport) -> None:
		lang_pref = self.store.report_language
		self._last_report_text = format_accuracy_text(report, lang_pref)
		ui.message(format_accuracy_spoken(report, lang_pref))
		html_doc = format_accuracy_html(report, lang_pref)
		title = _("Model Accuracy Lab - {location}").format(location=report.location_name)
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _fetch_and_present_disasters(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		wait_msg = _("Fetching global natural disasters from NASA EONET and GDACS, please wait...")

		def _worker() -> None:
			try:
				rep = self.disasters_client.fetch_disasters(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					force_refresh=force_refresh,
				)
				_call_on_ui(self._present_disasters, rep)
			except DisastersApiError as exc:
				_call_on_ui(ui.message, _("Global disasters monitor error: {error}").format(error=str(exc)))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while fetching disasters: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_disasters(self, rep: DisastersReport) -> None:
		lang_pref = self.store.report_language
		self._last_report_text = format_disasters_text(rep, lang_pref)
		if self.store.weather_sounds_enabled:
			self.sound_manager.play_category(
				"disaster",
				volume=self.store.weather_sound_volume,
				duration_preset=self.store.weather_sound_duration,
				fallback_category="alert",
			)
		ui.message(format_disasters_spoken(rep, lang_pref))
		html_doc = format_disasters_html(rep, lang_pref)
		title = _("Global Natural Disasters Monitor - {location}").format(location=rep.location_name)
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _fetch_and_present_prayer_twilight_iss(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		wait_msg = _("Calculating prayer times, twilight, and live ISS location, please wait...")

		def _worker() -> None:
			try:
				_tr, lang_code = get_translator(self.store.report_language)
				utc_off: Optional[int] = None
				cached_fc = self.client.cache.get(loc.latitude, loc.longitude, self.store.active_model)
				if isinstance(cached_fc, ForecastReport):
					utc_off = cached_fc.utc_offset_seconds
				pt = calculate_prayer_and_twilight(
					location_name=loc.display_name(),
					latitude=loc.latitude,
					longitude=loc.longitude,
					utc_offset_seconds=utc_off,
					method_id=self.store.prayer_method,
					asr_madhhab=self.store.prayer_asr_madhhab,
				)
				iss_rep: Optional[IssPositionReport] = None
				try:
					iss_rep = self.iss_client.fetch_live_position(
						ref_lat=loc.latitude,
						ref_lon=loc.longitude,
						lang=lang_code,
						force_refresh=force_refresh,
					)
				except Exception:
					iss_rep = None
				_call_on_ui(self._present_prayer_twilight_iss, pt, iss_rep)
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while calculating prayer and ISS data: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_prayer_twilight_iss(
		self,
		pt: PrayerAndTwilightTimes,
		iss_rep: Optional[IssPositionReport],
	) -> None:
		lang_pref = self.store.report_language
		_tr, lang_code = get_translator(lang_pref)
		if self.store.weather_sounds_enabled:
			snd_cat = "prayer" if self.store.prayer_alerts_enabled else "twilight"
			self.sound_manager.play_category(
				snd_cat,
				volume=self.store.weather_sound_volume,
				duration_preset=self.store.weather_sound_duration,
				fallback_category="iss" if iss_rep is not None else "astronomy",
			)
		iss_spoken = format_iss_summary_spoken(iss_rep, lang_code) if iss_rep is not None else ""
		ui.message(format_prayer_twilight_spoken(pt, iss_summary=iss_spoken, lang_preference=lang_pref))
		html_doc = format_prayer_twilight_iss_html(pt, iss_report=iss_rep, lang_preference=lang_pref)
		title = _("Prayer Times, Twilight & Live ISS - {location}").format(location=pt.location_name)
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _fetch_and_present_diagnostics(self) -> None:
		loc = self.store.get_active_location()
		lat = loc.latitude if loc is not None else 30.0444
		lon = loc.longitude if loc is not None else 31.2357
		wait_msg = _("Running parallel health check across all data sources, please wait...")

		def _worker() -> None:
			try:
				rep = run_sources_diagnostics(
					latitude=lat,
					longitude=lon,
					gemini_api_key=self.store.gemini_api_key,
					elevenlabs_api_key=self.store.elevenlabs_api_key,
				)
				_call_on_ui(self._present_diagnostics, rep)
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Diagnostics check failed: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_diagnostics(self, rep: DiagnosticsReport) -> None:
		lang_pref = self.store.report_language
		self._last_report_text = format_diagnostics_text(rep, lang_pref)
		ui.message(format_diagnostics_spoken(rep, lang_pref))
		html_doc = format_diagnostics_html(rep, lang_pref)
		title = _("Data Sources Health Diagnostics")
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	@_weather_script(
		# Translators: Input help message for river discharge and flood monitoring.
		description=_(
			"Opens the 14-day River Discharge and Flood Monitor (Open-Meteo GloFAS) for the active location."
		),
	)
	def script_showRiverFloodMonitor(self, gesture: Any) -> None:
		self._fetch_and_present_flood_monitor(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for Model Accuracy Lab.
		description=_(
			"Opens the Model Accuracy Lab leaderboard ranking global weather models by verified MAE and bias for your city."
		),
	)
	def script_showModelAccuracyLab(self, gesture: Any) -> None:
		self._fetch_and_present_model_accuracy(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for Global Natural Disasters Monitor.
		description=_(
			"Opens the Global Natural Disasters Monitor (NASA EONET & GDACS) for cyclones, volcanoes, wildfires, and floods."
		),
	)
	def script_showDisastersMonitor(self, gesture: Any) -> None:
		self._fetch_and_present_disasters(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for Prayer Times, Twilight & Live ISS.
		description=_(
			"Shows offline five daily prayer times, civil/nautical/astronomical twilight, and live International Space Station position."
		),
	)
	def script_showPrayerTwilightIss(self, gesture: Any) -> None:
		self._fetch_and_present_prayer_twilight_iss(force_refresh=False)

	def _fetch_and_present_climate_trends(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		wait_msg = _("Analyzing city climate change trends across decades (1940–present), please wait...")

		def _worker() -> None:
			try:
				rep = self.climate_trends_client.fetch_climate_trends(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					force_refresh=force_refresh,
				)
				_call_on_ui(self._present_climate_trends, rep)
			except ClimateTrendsError as exc:
				_call_on_ui(ui.message, _("Climate trends error: {error}").format(error=str(exc)))
			except Exception as exc:
				_call_on_ui(
					ui.message,
					_("Unexpected error while analyzing climate trends: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _present_climate_trends(self, rep: ClimateTrendsReport) -> None:
		lang_pref = self.store.report_language
		self._last_report_text = format_climate_trends_text(rep, lang_pref)
		self._last_csv_export_spec = ("climate_trends", rep)
		if self.store.weather_sounds_enabled:
			series = build_climate_decades_sonification_series(rep, lang_pref)
			if series is not None:
				self.sonification_player.play_series(
					series,
					speed="medium",
					volume=self.store.weather_sound_volume,
				)
		ui.message(format_climate_trends_spoken(rep, lang_pref))
		html_doc = format_climate_trends_html(rep, lang_pref)
		title = _("City Climate Change Trends (1940–Present) - {location}").format(location=rep.location_name)
		ui.browseableMessage(html_doc, title=title, isHtml=True)

	def _on_scheduled_podcast_trigger(self) -> None:
		self._generate_weather_podcast_episode(scheduled=True)

	def _generate_weather_podcast_episode(self, scheduled: bool = False) -> None:
		loc = self.store.get_active_location() if scheduled else self._require_active_location()
		if loc is None:
			return
		wait_msg = None if scheduled else _("Generating your personal weather podcast MP3 episode, please wait...")

		def _worker() -> None:
			try:
				from datetime import datetime

				today_iso = datetime.now().strftime("%Y-%m-%d")
				if scheduled:
					self.store.last_podcast_date = today_iso

				dataset = self.client.fetch_synoptic_data(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					model_id=self.store.active_model,
					timezone=loc.timezone,
					force_refresh=False,
				)
				bulletin_txt, _html = self._compose_bulletin_outputs(
					loc, dataset, allow_network_for_ai=True
				)
				alert_txt = ""
				try:
					latest_alerts = self.alert_monitor.get_latest_alerts()
					if latest_alerts:
						alert_txt = format_alerts_spoken(latest_alerts[:1], self.store.report_language)
				except Exception:
					alert_txt = ""

				script_txt = build_podcast_script(
					location_name=loc.display_name(),
					bulletin_text=bulletin_txt,
					alert_summary=alert_txt,
					lang_preference=self.store.report_language,
				)

				_tr, lang_code = get_translator(self.store.report_language)
				provider = self._build_tts_provider()
				if provider.needs_api_key and not provider.has_credentials():
					from .tts_providers import EdgeProvider

					provider = EdgeProvider()

				if provider.id == "gemini":
					voice_id = (
						self.store.gemini_voice_ar if lang_code == "ar" else self.store.gemini_voice_en
					) or provider.default_voice(lang_code)
				elif provider.id == "elevenlabs":
					voice_id = self.store.elevenlabs_voice_id or provider.default_voice(lang_code)
				else:
					voice_id = (
						self.store.narrator_voice_ar if lang_code == "ar" else self.store.narrator_voice_en
					) or provider.default_voice(lang_code)

				_resolved_mode, music_track = resolve_effective_music_track(
					music_mode=self.store.music_mode,
					news_track_id=self.store.music_track_news,
					calm_track_id=self.store.music_track_calm,
					severe_track_id=self.store.music_track_severe,
					report=dataset.report,
					raw_text=script_txt,
				)
				music_path = music_track.filepath if music_track is not None else None
				out_dir = resolve_default_podcast_dir(self.store.podcast_output_dir)

				active_ext = getattr(provider, "audio_ext", "mp3") or "mp3"
				# Gemini TTS handles ~1800 chars/call cleanly (1-2 fast calls instead of 6-8 slow calls)
				chunk_limit = 1800 if provider.id == "gemini" else (900 if provider.id == "elevenlabs" else 600)
				# Avoid Gemini burst 429 by using up to 2 concurrent workers for Gemini, 3 for others
				worker_count = 2 if provider.id == "gemini" else 3

				def _synth_chunk(chunk: str) -> bytes:
					try:
						return provider.synthesize(
							text=chunk,
							voice=voice_id,
							rate_pct=self.store.narrator_rate_pct,
						)
					except Exception:
						# Single brief retry for transient API hiccups before falling back
						import time as _t

						_t.sleep(1.0)
						return provider.synthesize(
							text=chunk,
							voice=voice_id,
							rate_pct=self.store.narrator_rate_pct,
						)

				used_fallback_edge = False
				try:
					res = generate_podcast_episode(
						script_text=script_txt,
						location_name=loc.display_name(),
						output_dir=out_dir,
						synthesize_chunk_fn=_synth_chunk,
						include_music=self.store.podcast_include_music,
						music_track_path=music_path,
						max_episodes=self.store.podcast_max_episodes,
						lang_preference=self.store.report_language,
						audio_ext=active_ext,
						max_chars_per_chunk=chunk_limit,
						max_workers=worker_count,
					)
				except Exception as primary_exc:
					if provider.id == "edge":
						raise
					try:
						from logHandler import log as _nvda_log  # type: ignore

						_nvda_log.warning(
							f"GlobalWeatherModels: Podcast provider '{provider.id}' failed ({primary_exc}); falling back to Edge Neural TTS."
						)
					except Exception:
						pass
					used_fallback_edge = True
					from .tts_providers import EdgeProvider

					fallback_provider = EdgeProvider()
					fb_voice = (
						self.store.narrator_voice_ar if lang_code == "ar" else self.store.narrator_voice_en
					) or fallback_provider.default_voice(lang_code)
					res = generate_podcast_episode(
						script_text=script_txt,
						location_name=loc.display_name(),
						output_dir=out_dir,
						synthesize_chunk_fn=lambda chunk: fallback_provider.synthesize(
							text=chunk,
							voice=fb_voice,
							rate_pct=self.store.narrator_rate_pct,
						),
						include_music=self.store.podcast_include_music,
						music_track_path=music_path,
						max_episodes=self.store.podcast_max_episodes,
						lang_preference=self.store.report_language,
						audio_ext="mp3",
						max_chars_per_chunk=600,
						max_workers=3,
					)
				self.store.last_podcast_date = res.episode_date
				if not scheduled or self.store.podcast_notify_on_ready:
					if used_fallback_edge:
						_call_on_ui(
							ui.message,
							_("Selected AI voice provider failed; saved today's weather podcast using Edge Neural voice to: {path}").format(
								path=res.filepath
							),
						)
					else:
						_call_on_ui(
							ui.message,
							_("Today's weather podcast has been saved to: {path}").format(path=res.filepath),
						)
			except PodcastGenerationError as exc:
				if not scheduled:
					_call_on_ui(ui.message, _("Podcast generation error: {error}").format(error=str(exc)))
			except Exception as exc:
				if not scheduled:
					_call_on_ui(
						ui.message,
						_("Unexpected error while generating podcast: {error}").format(error=str(exc)),
					)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _open_regional_bulletin_dialog(self) -> None:
		if RegionalBulletinDialog is None or gui is None or wx is None:
			self._fetch_and_present_regional_bulletin(
				preset_id=self.store.last_regional_preset_id,
				custom_country="",
				period=self.store.last_regional_period,
				output_mode="view",
			)
			return

		_tr, lang_code = get_translator(self.store.report_language)

		def _show_regional() -> None:
			if self._regional_dlg is not None and self._regional_dlg.IsShown():
				self._regional_dlg.Raise()
				self._regional_dlg.SetFocus()
				return
			gui.mainFrame.prePopup()
			try:
				dlg = RegionalBulletinDialog(
					parent=gui.mainFrame,
					presets=list_all_presets(),
					lang_code=lang_code,
					initial_preset_id=self.store.last_regional_preset_id,
					initial_period=self.store.last_regional_period,
					on_run=self._fetch_and_present_regional_bulletin,
					on_stop_audio=lambda: self.voice_narrator.stop(),
				)
				self._regional_dlg = dlg
				dlg.ShowModal()
				dlg.Destroy()
				self._regional_dlg = None
			finally:
				gui.mainFrame.postPopup()

		wx.CallAfter(_show_regional)

	def _fetch_and_present_regional_bulletin(
		self,
		preset_id: str,
		custom_country: str,
		period: str,
		output_mode: str = "view",
	) -> None:
		self.store.last_regional_period = period
		if not custom_country.strip():
			self.store.last_regional_preset_id = preset_id

		wait_msg = (
			_("Preparing the national/regional weather podcast MP3, please wait...")
			if output_mode == "podcast"
			else _("Fetching national/regional weather data across major cities, please wait...")
		)

		def _worker() -> None:
			try:
				_tr, lang_code = get_translator(self.store.report_language)
				if custom_country.strip():
					preset = resolve_custom_country_preset(custom_country.strip(), language=lang_code)
					if preset is None:
						_call_on_ui(
							ui.message,
							_("Could not find major cities for '{country}'. Try another spelling or pick a preset.").format(
								country=custom_country.strip()
							),
						)
						return
				else:
					preset = get_preset_by_id(preset_id)
					if preset is None:
						preset = list_all_presets()[0]

				analysis = self.regional_bulletin_client.fetch_regional_analysis(
					preset=preset,
					model_id=self.store.active_model,
					period=period,
					force_refresh=False,
					lang_preference=self.store.report_language,
				)
				units = self._unit_preferences()
				bulletin_txt, used_ai = generate_smart_regional_bulletin(
					analysis=analysis,
					units=units,
					lang_preference=self.store.report_language,
					ai_enabled=self.store.ai_analyst_enabled,
					api_key=self.store.gemini_api_key,
					ai_model=self.store.ai_analyst_model,
				)
				region_name = preset.name_ar if lang_code == "ar" else preset.name_en
				self._last_report_text = bulletin_txt

				if output_mode == "narrate":
					_call_on_ui(
						self._launch_neural_narration,
						bulletin_txt,
						None,
						f"regional_{preset.id}",
						True,
					)
					return

				if output_mode == "podcast":
					provider = self._build_tts_provider()
					if provider.needs_api_key and not provider.has_credentials():
						from .tts_providers import EdgeProvider

						provider = EdgeProvider()

					if provider.id == "gemini":
						voice_id = (
							self.store.gemini_voice_ar if lang_code == "ar" else self.store.gemini_voice_en
						) or provider.default_voice(lang_code)
					elif provider.id == "elevenlabs":
						voice_id = self.store.elevenlabs_voice_id or provider.default_voice(lang_code)
					else:
						voice_id = (
							self.store.narrator_voice_ar
							if lang_code == "ar"
							else (self.store.narrator_voice_en if lang_code == "en" else provider.default_voice(lang_code))
						) or provider.default_voice(lang_code)

					out_dir = self.store.podcast_output_dir or resolve_default_podcast_dir()
					music_path = (
						self._resolve_bulletin_music_filepath(None, bulletin_txt)
						if self.store.podcast_include_music
						else None
					)
					active_ext = getattr(provider, "audio_ext", "mp3") or "mp3"
					chunk_limit = 1800 if provider.id == "gemini" else (900 if provider.id == "elevenlabs" else 600)
					worker_count = 2 if provider.id == "gemini" else 3

					def _synth_chunk(chunk: str) -> bytes:
						return provider.synthesize(
							text=chunk,
							voice=voice_id,
							rate_pct=self.store.narrator_rate_pct,
						)

					try:
						res = generate_podcast_episode(
							script_text=bulletin_txt,
							location_name=region_name,
							output_dir=out_dir,
							synthesize_chunk_fn=_synth_chunk,
							include_music=self.store.podcast_include_music,
							music_track_path=music_path,
							max_episodes=self.store.podcast_max_episodes,
							lang_preference=self.store.report_language,
							audio_ext=active_ext,
							max_chars_per_chunk=chunk_limit,
							max_workers=worker_count,
						)
					except Exception:
						if provider.id == "edge":
							raise
						from .tts_providers import EdgeProvider

						fb = EdgeProvider()
						fb_voice = (
							self.store.narrator_voice_ar
							if lang_code == "ar"
							else (self.store.narrator_voice_en if lang_code == "en" else fb.default_voice(lang_code))
						) or fb.default_voice(lang_code)
						res = generate_podcast_episode(
							script_text=bulletin_txt,
							location_name=region_name,
							output_dir=out_dir,
							synthesize_chunk_fn=lambda chunk: fb.synthesize(
								text=chunk,
								voice=fb_voice,
								rate_pct=self.store.narrator_rate_pct,
							),
							include_music=self.store.podcast_include_music,
							music_track_path=music_path,
							max_episodes=self.store.podcast_max_episodes,
							lang_preference=self.store.report_language,
							audio_ext="mp3",
							max_chars_per_chunk=600,
							max_workers=3,
						)

					_call_on_ui(
						ui.message,
						_("Regional weather podcast saved to: {path}").format(path=res.filepath),
					)
					return

				html_doc = format_regional_bulletin_html(
					analysis=analysis,
					bulletin_text=bulletin_txt,
					units=units,
					lang_preference=self.store.report_language,
					used_ai=used_ai,
				)
				title = _("National & Regional Weather Bulletin - {region}").format(region=region_name)
				_call_on_ui(ui.browseableMessage, html_doc, title, True)
			except RegionalBulletinError as exc:
				try:
					from logHandler import log as _nvda_log  # type: ignore

					_nvda_log.warning(f"GlobalWeatherModels: Regional bulletin error: {exc}")
				except Exception:
					pass
				_call_on_ui(ui.message, _("Regional weather bulletin error: {error}").format(error=str(exc)))
			except Exception as exc:
				try:
					from logHandler import log as _nvda_log  # type: ignore

					_nvda_log.exception("GlobalWeatherModels: Unexpected error while generating regional weather bulletin")
				except Exception:
					pass
				_call_on_ui(
					ui.message,
					_("Unexpected error while generating regional weather bulletin: {error}").format(error=str(exc)),
				)

		self._run_async(_worker, announce_fetching=wait_msg)

	def _fetch_and_present_on_this_day(self, force_refresh: bool = False) -> None:
		loc = self._require_active_location()
		if loc is None:
			return
		wait_msg = _("Comparing today's weather with 1, 10, and 50 years ago, please wait...")

		def _worker() -> None:
			try:
				today_max = None
				today_min = None
				try:
					cached = self.client.cache.get(loc.latitude, loc.longitude, self.store.active_model)
					if cached is not None and cached.daily:
						today_max = cached.daily[0].temp_max_c
						today_min = cached.daily[0].temp_min_c
				except Exception:
					pass
				rep = self.on_this_day_client.fetch_on_this_day(
					latitude=loc.latitude,
					longitude=loc.longitude,
					location_name=loc.display_name(),
					today_max_c=today_max,
					today_min_c=today_min,
					force_refresh=force_refresh,
				)
				units = self._unit_preferences()
				lang_pref = self.store.report_language
				self._last_report_text = format_on_this_day_text(rep, units, lang_pref)
				summary = format_on_this_day_summary(rep, units, lang_pref)
				html_doc = format_on_this_day_html(rep, units, lang_pref)
				title = _("On This Day - {location}").format(location=loc.display_name())
				_call_on_ui(ui.message, summary)
				_call_on_ui(ui.browseableMessage, html_doc, title, True)
			except OnThisDayError as exc:
				_call_on_ui(ui.message, _("On This Day error: {error}").format(error=str(exc)))
			except Exception as exc:
				_call_on_ui(ui.message, _("Unexpected error in On This Day: {error}").format(error=str(exc)))

		self._run_async(_worker, announce_fetching=wait_msg)

	def _toggle_quiet_hours(self) -> None:
		new_state = not self.store.quiet_hours_enabled
		self.store.quiet_hours_enabled = new_state
		if self.alert_monitor is not None and hasattr(self.alert_monitor, "notify_settings_changed"):
			self.alert_monitor.notify_settings_changed()
		if new_state:
			ui.message(
				_("Quiet Hours enabled ({start} to {end}). Non-critical alerts are muted.").format(
					start=self.store.quiet_hours_start,
					end=self.store.quiet_hours_end,
				)
			)
		else:
			ui.message(_("Quiet Hours disabled. All configured weather alerts are active."))

	def _open_first_run_wizard(self) -> None:
		if FirstRunWizardDialog is None or gui is None or wx is None:
			return
		if self._wizard_dlg is not None and self._wizard_dlg.IsShown():
			self._wizard_dlg.Raise()
			self._wizard_dlg.SetFocus()
			return

		def _download_pack_cb(pack_id: str, on_status: Callable[[str], None]) -> None:
			def _dl() -> None:
				try:
					from .audio_packs import download_and_install_audio_pack, load_audio_packs_catalog

					cat = {p.id: p for p in load_audio_packs_catalog()}
					pack = cat.get(pack_id)
					if pack is None:
						on_status(_("Audio pack not found in catalog."))
						return
					on_status(_("Downloading {name}...").format(name=pack.name))
					download_and_install_audio_pack(pack)
					on_status(_("Installed {name} successfully!").format(name=pack.name))
				except Exception as exc:
					on_status(_("Download failed: {error}").format(error=str(exc)))

			threading.Thread(target=_dl, daemon=True).start()

		gui.mainFrame.prePopup()
		try:
			dlg = FirstRunWizardDialog(
				parent=gui.mainFrame,
				store=self.store,
				client=self.client,
				on_auto_detect=lambda: self._auto_detect_current_location(silent=False),
				on_download_pack=_download_pack_cb,
			)
			self._wizard_dlg = dlg
			dlg.ShowModal()
			dlg.Destroy()
			self._wizard_dlg = None
		finally:
			gui.mainFrame.postPopup()

	def _prompt_export_latest_csv(self) -> None:
		if self._last_csv_export_spec is None:
			ui.message(
				_(
					"No exportable table is loaded yet. Open Climate Trends (Shift+C), Model Comparison (C), or 14-Day Ensemble (N) first."
				)
			)
			return
		kind, payload = self._last_csv_export_spec
		lang_pref = self.store.report_language

		def _show_csv_dlg() -> None:
			if wx is None or gui is None:
				return
			gui.mainFrame.prePopup()
			try:
				dlg = wx.FileDialog(
					gui.mainFrame,
					message=_("Export Weather Table to CSV (UTF-8 Excel)"),
					defaultFile=f"gwm_{kind}.csv",
					wildcard=_("CSV Files (*.csv)|*.csv"),
					style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
				)
				try:
					if dlg.ShowModal() != wx.ID_OK:
						return
					dest = dlg.GetPath()
				finally:
					dlg.Destroy()
			finally:
				gui.mainFrame.postPopup()

			if not dest:
				return
			try:
				if kind == "climate_trends":
					saved = export_climate_trends_csv(payload, dest, lang_pref)
				elif kind == "comparison":
					reps, units = payload
					saved = export_model_comparison_csv(reps, units, dest, lang_pref)
				elif kind == "ensemble":
					saved = export_ensemble_csv(payload, dest, lang_pref)
				else:
					saved = export_extreme_records_csv(payload, dest, lang_pref)
				ui.message(_("Table exported to CSV: {path}").format(path=saved))
			except Exception as exc:
				ui.message(_("Failed to export CSV: {error}").format(error=str(exc)))

		wx.CallAfter(_show_csv_dlg)

	@_weather_script(
		# Translators: Input help message for Data Sources Health Diagnostics.
		description=_(
			"Runs a parallel health and latency check across all weather, seismic, disaster, ISS, Windows Location, and AI data sources."
		),
	)
	def script_showSourcesDiagnostics(self, gesture: Any) -> None:
		self._fetch_and_present_diagnostics()

	@_weather_script(
		# Translators: Input help message for City Climate Change Trends Across Decades.
		description=_(
			"Analyzes your city's climate change trends across decades since 1940 (OLS warming rate, summer/winter means, extreme days, precipitation shift, and audio curve)."
		),
	)
	def script_showClimateTrends(self, gesture: Any) -> None:
		self._fetch_and_present_climate_trends(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for generating a personal weather podcast MP3 episode.
		description=_(
			"Generates and saves a ready-to-listen personal weather podcast MP3 episode (with optional background music) to your podcast folder."
		),
	)
	def script_generateWeatherPodcast(self, gesture: Any) -> None:
		self._generate_weather_podcast_episode(scheduled=False)

	@_weather_script(
		# Translators: Input help message for opening the National & Regional Broadcast Weather Bulletin dialog.
		description=_(
			"Opens the National & Regional Broadcast Weather Bulletin dialog to generate a comprehensive TV/radio-style bulletin for any country or world region (text, narrator with music, or MP3 podcast)."
		),
	)
	def script_openRegionalBulletinDialog(self, gesture: Any) -> None:
		self._open_regional_bulletin_dialog()

	@_weather_script(
		# Translators: Input help message for 'On This Day' historical comparison.
		description=_(
			"Compares today's weather with the exact same calendar date 1, 10, and 50 years ago using ERA5 historical data."
		),
	)
	def script_showOnThisDay(self, gesture: Any) -> None:
		self._fetch_and_present_on_this_day(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for toggling Quiet Hours (Do Not Disturb).
		description=_(
			"Toggles Quiet Hours (Do Not Disturb) on or off to mute non-critical background alerts while allowing critical emergencies."
		),
	)
	def script_toggleQuietHours(self, gesture: Any) -> None:
		self._toggle_quiet_hours()

	@_weather_script(
		# Translators: Input help message for opening the Unified Command Hub.
		description=_(
			"Opens the Unified Weather Command Hub with instant Arabic/English search across all tools and reports."
		),
	)
	def script_openCommandHub(self, gesture: Any) -> None:
		self._open_command_hub_dialog()

	@_weather_script(
		# Translators: Input help message for Directional Weather Radar Nowcast.
		description=_(
			"Scans the 8 compass directions (~40 km) around the active location for rain or storms with stereo audio direction and arrival ETA."
		),
	)
	def script_showRadarNowcast(self, gesture: Any) -> None:
		self._fetch_and_present_radar_nowcast(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for Daily Activity Indexes report.
		description=_(
			"Calculates and displays 0-100 scores for Road Driving, Allergy & Respiratory Comfort, and Outdoor Sports for today and tomorrow."
		),
	)
	def script_showActivityIndexes(self, gesture: Any) -> None:
		self._fetch_and_present_activity_indexes(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for speaking current weather.
		description=_("Speaks current weather for the active location and model with accompanying weather sound."),
	)
	def script_speakCurrentWeather(self, gesture: Any) -> None:
		self._fetch_and_present_weather(full_report=False, force_refresh=False)

	@_weather_script(
		# Translators: Input help message for generating the detailed broadcast weather bulletin.
		description=_(
			"Generates a detailed broadcast-style weather bulletin explaining pressure systems and atmospheric causes in Browse Mode."
		),
	)
	def script_showWeatherBulletin(self, gesture: Any) -> None:
		self._fetch_and_present_bulletin(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for listening to the detailed broadcast weather bulletin with human neural voice.
		description=_(
			"Narrates the detailed broadcast weather bulletin aloud using an online human neural announcer voice."
		),
	)
	def script_narrateWeatherBulletin(self, gesture: Any) -> None:
		self._narrate_broadcast_bulletin(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for listening to current weather conditions with human neural voice.
		description=_(
			"Narrates current weather conditions for the active location using an online human neural announcer voice."
		),
	)
	def script_narrateCurrentWeather(self, gesture: Any) -> None:
		self._narrate_current_weather(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for pausing or resuming the human neural weather narrator.
		description=_("Pauses or resumes the human neural voice weather narrator."),
	)
	def script_toggleNarratorPause(self, gesture: Any) -> None:
		state = self.voice_narrator.toggle_pause()
		if state is True:
			ui.message(_("Narrator paused."))
		elif state is None:
			ui.message(_("No active weather narration to pause."))

	@_weather_script(
		# Translators: Input help message for saving the latest human-voice weather bulletin as an MP3 file.
		description=_("Saves the last human-voice narrated weather bulletin as an MP3 audio file."),
	)
	def script_saveLastNarrationMp3(self, gesture: Any) -> None:
		self._prompt_and_save_last_narration_mp3()

	@_weather_script(
		# Translators: Input help message for displaying the 7-day global models outlook.
		description=_(
			"Displays the 7-day global weather models outlook with automatic event detection and model consensus in Browse Mode."
		),
	)
	def script_showWeeklyOutlook(self, gesture: Any) -> None:
		self._fetch_and_present_weekly_outlook(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for displaying air quality and desert dust forecast.
		description=_(
			"Displays the air quality index, PM2.5/PM10 particulates, and 48-hour dust storm forecast in Browse Mode."
		),
	)
	def script_showAirQuality(self, gesture: Any) -> None:
		self._fetch_and_present_air_quality(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for displaying marine weather and Douglas sea state bulletin.
		description=_(
			"Displays the marine weather bulletin, wave heights, swell, and Douglas Sea Scale state in Browse Mode."
		),
	)
	def script_showMarineWeather(self, gesture: Any) -> None:
		self._fetch_and_present_marine(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for checking active severe weather and dust alerts.
		description=_(
			"Scans and displays active severe weather, pressure drop, wind, thunderstorm, and dust storm alerts."
		),
	)
	def script_checkSevereAlerts(self, gesture: Any) -> None:
		self._check_and_present_severe_alerts(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for opening the audio sonification dialog.
		description=_(
			"Opens the Audio Sonification dialog to listen to temperature, pressure, rain, and dust curves musically."
		),
	)
	def script_openSonificationDialog(self, gesture: Any) -> None:
		self._open_sonification_dialog()

	@_weather_script(
		# Translators: Input help message for displaying 14-day ensemble probabilistic forecast.
		description=_(
			"Displays the 14-day ensemble probabilistic forecast with member agreement percentages and temperature spread in Browse Mode."
		),
	)
	def script_showEnsembleForecast(self, gesture: Any) -> None:
		self._fetch_and_present_ensemble(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for displaying run-to-run model changes and 10-year climate anomaly.
		description=_(
			"Displays latest NWP run-to-run forecast changes and 10-year historical climate normal anomaly in Browse Mode."
		),
	)
	def script_showRunDiffAndClimate(self, gesture: Any) -> None:
		self._fetch_and_present_diff_and_climate(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for opening interactive Gemini Weather Q&A dialog.
		description=_(
			"Opens the interactive Ask About Weather (Gemini AI) dialog to ask natural-language questions about the active location."
		),
	)
	def script_openWeatherQADialog(self, gesture: Any) -> None:
		self._open_weather_qa_dialog()

	@_weather_script(
		# Translators: Input help message for opening City Comparison and Travel Weather Planner dialog.
		description=_(
			"Opens the City Comparison and Travel Weather Planner dialog to compare routes or all saved locations."
		),
	)
	def script_openTravelPlannerDialog(self, gesture: Any) -> None:
		self._open_travel_planner_dialog()

	@_weather_script(
		# Translators: Input help message for displaying Astronomy, Moon Phase, and Night-Sky Observing report.
		description=_(
			"Displays the Astronomy, Moon Distance, Hijri Date, Solar/Lunar Eclipses, and Night-Sky Observing Quality report in Browse Mode."
		),
	)
	def script_showAstronomyReport(self, gesture: Any) -> None:
		self._fetch_and_present_astronomy(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for opening Historical Weather Archive dialog.
		description=_(
			"Opens the Historical Weather Archive dialog (ERA5 since 1940 with synoptic cause analysis, pre-1940 NOAA GHCN-Daily station records, and city extreme records with a customizable period including coldest daytime highs)."
		),
	)
	def script_openHistoricalArchiveDialog(self, gesture: Any) -> None:
		self._open_historical_archive_dialog()

	@_weather_script(
		# Translators: Input help message for opening the detailed forecast report.
		description=_("Opens the detailed hourly and 7-day forecast report in Browse Mode."),
	)
	def script_showDetailedReport(self, gesture: Any) -> None:
		self._fetch_and_present_weather(full_report=True, force_refresh=False)

	@_weather_script(
		# Translators: Input help message for opening the locations manager dialog.
		description=_("Opens the Global Weather Models manager to search and manage saved locations."),
	)
	def script_openLocationsDialog(self, gesture: Any) -> None:
		self._open_manager_dialog()

	@_weather_script(
		# Translators: Input help message for cycling global weather models.
		description=_("Cycles through global numerical weather prediction (NWP) models and announces the active model."),
	)
	def script_cycleWeatherModel(self, gesture: Any) -> None:
		new_model = self.store.cycle_model(step=1)
		tr, _lang = get_translator(self.store.report_language)
		ui.message(
			_("Active weather model: {model}.").format(model=get_model_label(new_model, tr))
		)

	@_weather_script(
		# Translators: Input help message for comparing global weather models.
		description=_("Compares global weather models side-by-side for the active location in Browse Mode."),
	)
	def script_compareModels(self, gesture: Any) -> None:
		self._fetch_and_compare_models(force_refresh=False)

	@_weather_script(
		# Translators: Input help message for switching to previous saved location.
		description=_("Switches to the previous saved location."),
	)
	def script_previousLocation(self, gesture: Any) -> None:
		loc = self.store.cycle_location(step=-1)
		if loc is None:
			ui.message(_("No saved locations yet. Press NVDA+W then L to search and add a location."))
			return
		ui.message(_("Active location: {location}.").format(location=loc.display_name()))

	@_weather_script(
		# Translators: Input help message for switching to next saved location.
		description=_("Switches to the next saved location."),
	)
	def script_nextLocation(self, gesture: Any) -> None:
		loc = self.store.cycle_location(step=1)
		if loc is None:
			ui.message(_("No saved locations yet. Press NVDA+W then L to search and add a location."))
			return
		ui.message(_("Active location: {location}.").format(location=loc.display_name()))

	@_weather_script(
		# Translators: Input help message for forcing immediate weather refresh.
		description=_("Forces an immediate weather data refresh bypassing the 10-minute cache."),
	)
	def script_forceRefresh(self, gesture: Any) -> None:
		self._fetch_and_present_weather(full_report=False, force_refresh=True)

	@_weather_script(
		# Translators: Input help message for toggling weather sound effects.
		description=_("Toggles accompanying weather sound effects on or off."),
	)
	def script_toggleWeatherSounds(self, gesture: Any) -> None:
		enabled = self.store.toggle_weather_sounds()
		if enabled:
			self.sound_manager.play_category(
				"sunny",
				volume=self.store.weather_sound_volume,
				duration_preset="short",
			)
			ui.message(_("Weather sound effects enabled."))
		else:
			self.sound_manager.stop()
			ui.message(_("Weather sound effects disabled."))

	@_weather_script(
		# Translators: Input help message for immediately stopping active weather sound playback.
		description=_(
			"Immediately stops any currently playing human voice narrator, weather sound effect, or audio sonification curve."
		),
	)
	def script_stopWeatherSound(self, gesture: Any) -> None:
		stopped_narrator = self.voice_narrator.stop()
		stopped_sound = self.sonification_player.stop()
		if stopped_narrator or stopped_sound:
			ui.message(_("Weather sound stopped."))
		else:
			ui.message(_("No weather sound is currently playing."))

	@_weather_script(
		# Translators: Input help message for announcing command layer help.
		description=_("Announces the list of single-key commands available after pressing NVDA+W."),
	)
	def script_announceLayerHelp(self, gesture: Any) -> None:
		ui.message(
			_(
				"Weather layer commands: Tab for searchable Command Hub, W or Space or Enter for current weather, Z for 8-direction audio weather radar, J for driving allergy and outdoor activity indexes, Shift+N for national and regional broadcast weather bulletin, Shift+L to auto-detect your precise location, Shift+M for live nearest airport METAR observation, Shift+B for best 2 to 3 hour outdoor and travel windows, Shift+O for river discharge and flood monitor, Shift+A for model accuracy lab, Shift+D for global natural disasters monitor, Shift+P for prayer times twilight and live ISS, Shift+H for data sources health diagnostics, Shift+C for city climate change trends across decades, Shift+K to generate a personal weather podcast MP3, Shift+E for global and local earthquake monitor, V to listen to broadcast bulletin with human voice, Shift+V for current weather with human voice, P to pause or resume narrator, K to save last audio bulletin, B for broadcast weather bulletin text, F for 7-day global models outlook, N for 14-day ensemble probabilities, I for latest model run changes and 10-year climate normals, Q to ask Gemini AI about the weather, T for travel planner and multi-city comparison, Y for astronomy bright planets meteor showers space weather prayer times ISS Hijri date and eclipses, U for historical weather archive with customizable period and five extreme record categories including coldest daytime highs, A for air quality and dust, O for marine weather waves and tides, E for severe weather and eclipse alerts, G for audio curve sonification, D for detailed report, C to compare models, M to switch model, L to manage locations, Left or Right arrow to switch locations, R to force refresh, S to toggle weather sounds, X to stop narrator and sound, H for help, F1 to open the add-on user guide, Escape to cancel."
			)
		)

	@_weather_script(
		# Translators: Input help message for opening the add-on user guide (readme.html) in the default browser.
		description=_(
			"Opens the Global Weather Models user guide (readme.html) in your default browser or viewer. You can assign any shortcut to this command from NVDA Input Gestures."
		),
	)
	def script_openAddonHelp(self, gesture: Any) -> None:
		open_addon_documentation()

	@_weather_script(
		# Translators: Input help message for copying the latest report to clipboard.
		description=_("Copies the latest weather or model comparison report to the clipboard."),
	)
	def script_copyLastReport(self, gesture: Any) -> None:
		self._copy_last_or_active_report()


if not HAS_NVDA_RUNTIME:
	GlobalPlugin = _ActiveGlobalPlugin
elif _is_secure_mode():
	GlobalPlugin = globalPluginHandler.GlobalPlugin
else:
	GlobalPlugin = _ActiveGlobalPlugin
