# -*- coding: utf-8 -*-
"""Accessible wxPython dialogs and NVDA SettingsPanel for Global Weather Models."""

from __future__ import annotations

from datetime import timedelta
import threading
from typing import Any, Callable, List, Optional, Tuple

_DIALOGS_ADDON_GETTEXT: Optional[Callable[[str], str]] = None
try:
	import addonHandler  # type: ignore
	addonHandler.initTranslation()
	_installed_dlg_underscore = globals().get("_")
	if callable(_installed_dlg_underscore):
		_DIALOGS_ADDON_GETTEXT = _installed_dlg_underscore
except Exception:
	_DIALOGS_ADDON_GETTEXT = None

try:
	import wx  # type: ignore
	import gui  # type: ignore
	from gui import guiHelper, settingsDialogs  # type: ignore
	try:
		from gui.nvdaControls import CustomCheckListBox  # type: ignore
	except Exception:
		CustomCheckListBox = wx.CheckListBox  # type: ignore
	import ui  # type: ignore
	HAS_WX = True
except ImportError:
	wx = None  # type: ignore
	gui = None  # type: ignore
	guiHelper = None  # type: ignore
	settingsDialogs = None  # type: ignore
	CustomCheckListBox = None  # type: ignore
	ui = None  # type: ignore
	HAS_WX = False

from .activity_indexes import ACTIVITY_INDEX_KEYS
from .ai_analyst import (
	QUICK_QUESTIONS_AR,
	QUICK_QUESTIONS_EN,
	VALID_ANALYST_MODELS,
)
from .api import GeocodingResult, OpenMeteoClient, WeatherApiError
from .config_store import ConfigStore, SavedLocation
from .elevenlabs_tts import ElevenLabsTTSClient, ElevenLabsTTSError
from .ensemble_analyzer import ENSEMBLE_MODELS
from .gemini_tts import GEMINI_PREBUILT_VOICES
from .doc_help import bind_f1_help, open_addon_documentation
from .historical_records import (
	CityExtremeRecords,
	ERA5_MIN_YEAR,
	HISTORICAL_MIN_YEAR,
	PERIOD_PRESET_1961_1990,
	PERIOD_PRESET_1991_2020,
	PERIOD_PRESET_CUSTOM,
	PERIOD_PRESET_FULL,
	PERIOD_PRESET_LAST10,
	PERIOD_PRESET_LAST30,
	HistoricalPeriodError,
	latest_available_archive_date,
	normalize_historical_date_input,
	period_preset_dates,
	validate_historical_period,
)
from .music_bed_manager import (
	DEFAULT_CALM_TRACK,
	DEFAULT_NEWS_TRACK,
	DEFAULT_SEVERE_TRACK,
	MusicTrack,
	discover_music_tracks,
	resolve_track_for_preset,
)
from .profile_backup import export_profile_to_file, import_profile_from_file
from .sound_manager import WeatherSoundManager
from .tts_providers import build_provider
from .updater import (
	CURRENT_ADDON_VERSION,
	UpdateCheckResult,
	check_github_latest_release,
	download_addon_package,
	install_nvda_addon_package,
	normalize_github_repo,
)
from .voice_narrator import (
	NeuralVoiceNarrator,
	SAMPLE_GREETING_AR,
	SAMPLE_GREETING_EN,
)
from .weather_data import (
	N_,
	WEATHER_MODELS,
	get_model_label,
	resolve_language_code,
	translate_ui,
)


def _(msg: str) -> str:
	"""Translates UI labels in `dialogs.py` via `addonHandler.initTranslation()` + local `nvda.mo`."""
	return translate_ui(msg, _DIALOGS_ADDON_GETTEXT)


class _LocalizedTitleProperty:
	"""Descriptor evaluating `_(msgid)` dynamically whenever `SettingsPanel.title` is accessed."""

	def __init__(self, msgid: str) -> None:
		self._msgid = msgid

	def __get__(self, obj: Any, objtype: Any = None) -> str:
		return _(self._msgid)


def _announce(msg: str) -> None:
	if ui is not None:
		try:
			ui.message(msg)
		except Exception:
			pass


def _show_error(parent: object, message: str, title: Optional[str] = None) -> None:
	if not HAS_WX:
		return
	caption = title or _("Error")
	if gui is not None and hasattr(gui, "messageBox"):
		gui.messageBox(message, caption, wx.OK | wx.ICON_ERROR, parent)
	else:
		wx.MessageBox(message, caption, wx.OK | wx.ICON_ERROR, parent)


def _show_info(parent: object, message: str, title: Optional[str] = None) -> None:
	if not HAS_WX:
		return
	caption = title or _("Global Weather Models")
	if gui is not None and hasattr(gui, "messageBox"):
		gui.messageBox(message, caption, wx.OK | wx.ICON_INFORMATION, parent)
	else:
		wx.MessageBox(message, caption, wx.OK | wx.ICON_INFORMATION, parent)


def _normalize_coord_string(raw: str) -> str:
	"""Normalizes Arabic-Indic digits and decimal separators into standard ASCII float strings."""
	arabic_digits = str.maketrans("٠١٢٣٤٥٦٧٨٩٫،", "0123456789..")
	cleaned = (raw or "").strip().translate(arabic_digits)
	if cleaned.count(",") == 1 and "." not in cleaned:
		cleaned = cleaned.replace(",", ".")
	return cleaned


if HAS_WX:

	class LocationSearchDialog(wx.Dialog):
		"""Keyboard-accessible geocoding search dialog supporting queries in any language."""

		def __init__(
			self,
			parent: wx.Window,
			client: OpenMeteoClient,
			search_language: str = "auto",
		) -> None:
			super().__init__(
				parent,
				title=_("Search Location Worldwide"),
				style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
			)
			self.client = client
			self.search_language = resolve_language_code(search_language)
			self._results: List[GeocodingResult] = []
			self.selected_result: Optional[GeocodingResult] = None
			self.make_default: bool = False
			self._search_token = 0

			main_sizer = wx.BoxSizer(wx.VERTICAL)
			s_helper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)

			# Search query row
			search_row = wx.BoxSizer(wx.HORIZONTAL)
			query_label = wx.StaticText(self, label=_("City or &region name:"))
			self.query_ctrl = wx.TextCtrl(self, style=wx.TE_PROCESS_ENTER, size=(280, -1))
			self.search_btn = wx.Button(self, label=_("&Search"))
			search_row.Add(query_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
			search_row.Add(self.query_ctrl, 1, wx.EXPAND | wx.RIGHT, 6)
			search_row.Add(self.search_btn, 0)
			s_helper.addItem(search_row, flag=wx.EXPAND)

			# Results table
			results_label = wx.StaticText(self, label=_("Search &results:"))
			self.results_list = wx.ListCtrl(
				self,
				style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN,
				size=(580, 220),
			)
			self.results_list.InsertColumn(0, _("City / Place"), width=150)
			self.results_list.InsertColumn(1, _("Region / State"), width=140)
			self.results_list.InsertColumn(2, _("Country"), width=120)
			self.results_list.InsertColumn(3, _("Latitude"), width=85)
			self.results_list.InsertColumn(4, _("Longitude"), width=85)
			s_helper.addItem(results_label)
			s_helper.addItem(self.results_list, proportion=1, flag=wx.EXPAND)

			self.default_chk = s_helper.addItem(
				wx.CheckBox(self, label=_("Set as &default location"))
			)

			# Action buttons
			btn_sizer = wx.StdDialogButtonSizer()
			self.ok_btn = wx.Button(self, wx.ID_OK, label=_("&Add Selected Location"))
			self.ok_btn.Enable(False)
			cancel_btn = wx.Button(self, wx.ID_CANCEL, label=_("&Cancel"))
			btn_sizer.AddButton(self.ok_btn)
			btn_sizer.AddButton(cancel_btn)
			btn_sizer.Realize()
			s_helper.addDialogDismissButtons(btn_sizer)

			main_sizer.Add(s_helper.sizer, 1, wx.EXPAND | wx.ALL, 12)
			self.SetSizer(main_sizer)
			main_sizer.Fit(self)
			self.SetMinSize((620, 380))
			self.CentreOnScreen()
			bind_f1_help(self)

			# Event bindings
			self.search_btn.Bind(wx.EVT_BUTTON, self._on_search)
			self.query_ctrl.Bind(wx.EVT_TEXT_ENTER, self._on_search)
			self.results_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_selection_changed)
			self.results_list.Bind(wx.EVT_LIST_ITEM_DESELECTED, self._on_selection_changed)
			self.results_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_item_activated)
			self.ok_btn.Bind(wx.EVT_BUTTON, self._on_ok)
			self.SetEscapeId(wx.ID_CANCEL)
			self.query_ctrl.SetFocus()

		def _on_search(self, event: wx.Event) -> None:
			query = self.query_ctrl.GetValue().strip()
			if not query:
				_show_error(self, _("Please enter a city or place name to search."))
				self.query_ctrl.SetFocus()
				return

			self._search_token += 1
			token = self._search_token
			self.search_btn.Enable(False)
			self.ok_btn.Enable(False)
			self.results_list.DeleteAllItems()
			self._results = []
			_announce(_("Searching locations, please wait..."))

			def _worker() -> None:
				try:
					items = self.client.search_locations(query=query, language=self.search_language, count=15)
					wx.CallAfter(self._on_search_complete, token, items, None)
				except WeatherApiError as exc:
					wx.CallAfter(self._on_search_complete, token, [], exc)
				except Exception as exc:
					wx.CallAfter(self._on_search_complete, token, [], WeatherApiError(str(exc)))

			threading.Thread(target=_worker, daemon=True).start()

		def _on_search_complete(
			self,
			token: int,
			items: List[GeocodingResult],
			error: Optional[WeatherApiError],
		) -> None:
			if not self or not self.IsShown() or token != self._search_token:
				return
			self.search_btn.Enable(True)
			if error is not None:
				_show_error(
					self,
					_("Failed to search locations: {error}").format(error=str(error)),
				)
				self.query_ctrl.SetFocus()
				return

			self._results = items
			self.results_list.DeleteAllItems()
			if not items:
				_announce(_("No matching locations found."))
				self.query_ctrl.SetFocus()
				return

			for idx, res in enumerate(items):
				self.results_list.InsertItem(idx, res.name)
				self.results_list.SetItem(idx, 1, res.admin1 or "-")
				self.results_list.SetItem(idx, 2, res.country or "-")
				self.results_list.SetItem(idx, 3, f"{res.latitude:.4f}")
				self.results_list.SetItem(idx, 4, f"{res.longitude:.4f}")

			self.results_list.Select(0)
			self.results_list.Focus(0)
			self.ok_btn.Enable(True)
			_announce(_("{count} locations found.").format(count=len(items)))
			self.results_list.SetFocus()

		def _on_selection_changed(self, event: wx.Event) -> None:
			sel = self.results_list.GetFirstSelected()
			self.ok_btn.Enable(0 <= sel < len(self._results))
			event.Skip()

		def _on_item_activated(self, event: wx.Event) -> None:
			self._confirm_selection()

		def _on_ok(self, event: wx.Event) -> None:
			self._confirm_selection()

		def _confirm_selection(self) -> None:
			sel = self.results_list.GetFirstSelected()
			if not (0 <= sel < len(self._results)):
				_show_error(self, _("Please select a location from the search results."))
				return
			self.selected_result = self._results[sel]
			self.make_default = bool(self.default_chk.GetValue())
			self.EndModal(wx.ID_OK)


	class ManualCoordinatesDialog(wx.Dialog):
		"""Keyboard-accessible dialog for adding a custom location by latitude and longitude."""

		def __init__(self, parent: wx.Window) -> None:
			super().__init__(
				parent,
				title=_("Add Location by Coordinates"),
				style=wx.DEFAULT_DIALOG_STYLE,
			)
			self.location_data: Optional[Tuple[str, float, float, bool]] = None

			main_sizer = wx.BoxSizer(wx.VERTICAL)
			s_helper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)

			self.name_ctrl = s_helper.addLabeledControl(
				_("Custom location &name:"),
				wx.TextCtrl,
				size=(300, -1),
			)
			self.lat_ctrl = s_helper.addLabeledControl(
				_("&Latitude (-90 to 90):"),
				wx.TextCtrl,
				size=(180, -1),
			)
			self.lon_ctrl = s_helper.addLabeledControl(
				_("L&ongitude (-180 to 180):"),
				wx.TextCtrl,
				size=(180, -1),
			)
			self.default_chk = s_helper.addItem(
				wx.CheckBox(self, label=_("Set as &default location"))
			)

			btn_sizer = self.CreateSeparatedButtonSizer(wx.OK | wx.CANCEL)
			ok_btn = self.FindWindowById(wx.ID_OK)
			if ok_btn is not None:
				ok_btn.SetLabel(_("&OK"))
			cancel_btn = self.FindWindowById(wx.ID_CANCEL)
			if cancel_btn is not None:
				cancel_btn.SetLabel(_("&Cancel"))
			s_helper.addDialogDismissButtons(btn_sizer, separated=False)

			main_sizer.Add(s_helper.sizer, 1, wx.EXPAND | wx.ALL, 12)
			self.SetSizer(main_sizer)
			main_sizer.Fit(self)
			self.CentreOnScreen()
			bind_f1_help(self)

			self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
			self.SetEscapeId(wx.ID_CANCEL)
			self.name_ctrl.SetFocus()

		def _on_ok(self, event: wx.Event) -> None:
			name = self.name_ctrl.GetValue().strip()
			if not name:
				_show_error(self, _("Please enter a custom name for this location."))
				self.name_ctrl.SetFocus()
				return

			try:
				lat = float(_normalize_coord_string(self.lat_ctrl.GetValue()))
				if not (-90.0 <= lat <= 90.0):
					raise ValueError("Latitude out of range")
			except ValueError:
				_show_error(self, _("Please enter a valid latitude between -90 and 90."))
				self.lat_ctrl.SetFocus()
				return

			try:
				lon = float(_normalize_coord_string(self.lon_ctrl.GetValue()))
				if not (-180.0 <= lon <= 180.0):
					raise ValueError("Longitude out of range")
			except ValueError:
				_show_error(self, _("Please enter a valid longitude between -180 and 180."))
				self.lon_ctrl.SetFocus()
				return

			self.location_data = (name, lat, lon, bool(self.default_chk.GetValue()))
			self.EndModal(wx.ID_OK)


	class SonificationDialog(wx.Dialog):
		"""Accessible keyboard dialog for listening to weather and dust curves via Audio Sonification."""

		def __init__(
			self,
			parent: wx.Window,
			location_name: str,
			on_play: Callable[[str, str], None],
			on_stop: Callable[[], None],
		) -> None:
			super().__init__(
				parent,
				title=_("Audio Sonification of Weather Curves - {location}").format(location=location_name),
				style=wx.DEFAULT_DIALOG_STYLE,
			)
			self._on_play = on_play
			self._on_stop = on_stop

			self._parameters = [
				("temperature", _("Temperature")),
				("pressure", _("Atmospheric Pressure")),
				("precipitation", _("Precipitation / Rain")),
				("dust", _("Dust Concentration")),
			]
			self._active_horizons: List[Tuple[str, str]] = []

			main_sizer = wx.BoxSizer(wx.VERTICAL)
			s_helper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)

			self.param_choice = s_helper.addLabeledControl(
				_("Weather &element to sonify:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._parameters],
			)
			self.param_choice.SetSelection(0)

			self.horizon_choice = s_helper.addLabeledControl(
				_("Forecast &period:"),
				wx.Choice,
				choices=[],
			)
			self._populate_horizons(preserve_selection=False)

			btn_helper = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.listen_btn = btn_helper.addButton(self, label=_("&Listen"))
			self.listen_btn.SetDefault()
			self.stop_btn = btn_helper.addButton(self, label=_("&Stop"))
			self.close_btn = btn_helper.addButton(self, id=wx.ID_CANCEL, label=_("&Close"))
			s_helper.addItem(btn_helper)

			main_sizer.Add(s_helper.sizer, 1, wx.EXPAND | wx.ALL, 12)
			self.SetSizer(main_sizer)
			main_sizer.Fit(self)
			self.CentreOnScreen()

			self.param_choice.Bind(wx.EVT_CHOICE, self._on_param_changed)
			self.listen_btn.Bind(wx.EVT_BUTTON, self._on_listen_clicked)
			self.stop_btn.Bind(wx.EVT_BUTTON, self._on_stop_clicked)
			self.Bind(wx.EVT_CLOSE, self._on_close)
			self.Bind(wx.EVT_BUTTON, self._on_cancel_btn, id=wx.ID_CANCEL)
			self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
			self.SetEscapeId(wx.ID_CANCEL)
			self.param_choice.SetFocus()

		def _selected_parameter(self) -> str:
			idx = self.param_choice.GetSelection()
			return self._parameters[idx][0] if 0 <= idx < len(self._parameters) else "temperature"

		def _selected_horizon(self) -> str:
			idx = self.horizon_choice.GetSelection()
			return self._active_horizons[idx][0] if 0 <= idx < len(self._active_horizons) else "24h"

		def _populate_horizons(self, preserve_selection: bool = True) -> None:
			prev_key = self._selected_horizon() if preserve_selection and self._active_horizons else "24h"
			param = self._selected_parameter()
			if param in ("temperature", "precipitation"):
				self._active_horizons = [
					("24h", _("Next 24 hours")),
					("7d", _("Next 7 days")),
				]
			else:
				self._active_horizons = [
					("24h", _("Next 24 hours")),
				]
			self.horizon_choice.Clear()
			for _k, lbl in self._active_horizons:
				self.horizon_choice.Append(lbl)
			keys = [k for k, _l in self._active_horizons]
			self.horizon_choice.SetSelection(keys.index(prev_key) if prev_key in keys else 0)

		def _on_param_changed(self, event: wx.Event) -> None:
			self._populate_horizons(preserve_selection=True)
			event.Skip()

		def _on_listen_clicked(self, event: wx.Event) -> None:
			self._on_play(self._selected_parameter(), self._selected_horizon())

		def _on_stop_clicked(self, event: wx.Event) -> None:
			self._on_stop()

		def _on_char_hook(self, event: wx.KeyEvent) -> None:
			key_code = event.GetKeyCode()
			if key_code == wx.WXK_F1:
				open_addon_documentation()
				return
			if key_code in (ord("X"), ord("x")) and not event.HasAnyModifiers():
				self._on_stop()
				return
			event.Skip()

		def _on_cancel_btn(self, event: wx.Event) -> None:
			self._on_stop()
			self.EndModal(wx.ID_CANCEL)

		def _on_close(self, event: wx.CloseEvent) -> None:
			self._on_stop()
			self.EndModal(wx.ID_CANCEL)


	class WeatherManagerDialog(wx.Dialog):
		"""Main Global Weather Models hub opened from NVDA Tools menu or NVDA+Alt+Shift+W."""

		def __init__(
			self,
			parent: wx.Window,
			store: ConfigStore,
			client: OpenMeteoClient,
			on_speak_weather: Callable[[], None],
			on_show_full_report: Callable[[], None],
			on_compare_models: Callable[[], None],
			on_copy_report: Callable[[], None],
			on_force_refresh: Callable[[], None],
			on_open_settings: Callable[[], None],
			on_show_bulletin: Optional[Callable[[], None]] = None,
			on_show_weekly_outlook: Optional[Callable[[], None]] = None,
			on_show_air_quality: Optional[Callable[[], None]] = None,
			on_show_marine: Optional[Callable[[], None]] = None,
			on_show_alerts: Optional[Callable[[], None]] = None,
			on_open_sonification: Optional[Callable[[], None]] = None,
			on_narrate_bulletin: Optional[Callable[[], None]] = None,
			on_save_mp3: Optional[Callable[[], None]] = None,
			on_auto_detect_location: Optional[Callable[[], None]] = None,
		) -> None:
			super().__init__(
				parent,
				title=_("Global Weather Models"),
				style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
			)
			self.store = store
			self.client = client
			self._on_speak_weather = on_speak_weather
			self._on_show_full_report = on_show_full_report
			self._on_compare_models = on_compare_models
			self._on_copy_report = on_copy_report
			self._on_force_refresh = on_force_refresh
			self._on_open_settings = on_open_settings
			self._on_show_bulletin = on_show_bulletin
			self._on_show_weekly_outlook = on_show_weekly_outlook
			self._on_show_air_quality = on_show_air_quality
			self._on_show_marine = on_show_marine
			self._on_show_alerts = on_show_alerts
			self._on_open_sonification = on_open_sonification
			self._on_narrate_bulletin = on_narrate_bulletin
			self._on_save_mp3 = on_save_mp3
			self._on_auto_detect_location = on_auto_detect_location
			self._locations: List[SavedLocation] = []

			main_sizer = wx.BoxSizer(wx.VERTICAL)
			s_helper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)

			# Active model selector
			self._model_ids = [m_id for m_id, _ in WEATHER_MODELS]
			model_choices = [get_model_label(m_id) for m_id in self._model_ids]
			self.model_choice = s_helper.addLabeledControl(
				_("Active &global weather model:"),
				wx.Choice,
				choices=model_choices,
			)
			active_model = self.store.active_model
			if active_model in self._model_ids:
				self.model_choice.SetSelection(self._model_ids.index(active_model))
			else:
				self.model_choice.SetSelection(0)

			# Saved locations list
			loc_label = wx.StaticText(self, label=_("Saved &locations:"))
			self.loc_list = wx.ListCtrl(
				self,
				style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN,
				size=(600, 200),
			)
			self.loc_list.InsertColumn(0, _("Location"), width=180)
			self.loc_list.InsertColumn(1, _("Region / Country"), width=170)
			self.loc_list.InsertColumn(2, _("Coordinates"), width=140)
			self.loc_list.InsertColumn(3, _("Status"), width=110)
			s_helper.addItem(loc_label)
			s_helper.addItem(self.loc_list, proportion=1, flag=wx.EXPAND)

			# Location management buttons
			loc_btn_helper = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.add_search_btn = loc_btn_helper.addButton(self, label=_("Add by &Search..."))
			self.add_coords_btn = loc_btn_helper.addButton(self, label=_("Add by &Coordinates..."))
			self.auto_detect_btn = loc_btn_helper.addButton(self, label=_("Detect My &Precise Location Now"))
			self.win_loc_settings_btn = loc_btn_helper.addButton(
				self, label=_("Open &Windows Location Settings")
			)
			self.set_active_btn = loc_btn_helper.addButton(self, label=_("Set &Active"))
			self.set_default_btn = loc_btn_helper.addButton(self, label=_("Set &Default"))
			self.delete_btn = loc_btn_helper.addButton(self, label=_("De&lete"))
			s_helper.addItem(loc_btn_helper)

			# Weather actions buttons (primary row + specialized atmospheric/marine/sonification/narrator rows)
			action_btn_helper = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.speak_btn = action_btn_helper.addButton(self, label=_("Speak &Weather"))
			self.narrate_btn = action_btn_helper.addButton(self, label=_("Narrate &Bulletin (Voice)"))
			self.save_mp3_btn = action_btn_helper.addButton(self, label=_("Save &MP3..."))
			self.bulletin_btn = action_btn_helper.addButton(self, label=_("Broadcast &Bulletin"))
			self.outlook_btn = action_btn_helper.addButton(self, label=_("7-Day &Outlook"))
			self.report_btn = action_btn_helper.addButton(self, label=_("View &Full Report"))
			self.compare_btn = action_btn_helper.addButton(self, label=_("Co&mpare Models"))
			s_helper.addItem(action_btn_helper)

			extra_btn_helper = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.air_quality_btn = extra_btn_helper.addButton(self, label=_("Air &Quality && Dust"))
			self.marine_btn = extra_btn_helper.addButton(self, label=_("Ma&rine Weather"))
			self.alerts_btn = extra_btn_helper.addButton(self, label=_("Severe A&lerts"))
			self.sonif_btn = extra_btn_helper.addButton(self, label=_("Audio So&nification..."))
			self.copy_btn = extra_btn_helper.addButton(self, label=_("Copy &Report"))
			self.refresh_btn = extra_btn_helper.addButton(self, label=_("Force &Refresh"))
			self.settings_btn = extra_btn_helper.addButton(self, label=_("S&ettings..."))
			s_helper.addItem(extra_btn_helper)

			close_sizer = wx.StdDialogButtonSizer()
			close_btn = wx.Button(self, wx.ID_CANCEL, label=_("&Close"))
			close_sizer.AddButton(close_btn)
			close_sizer.Realize()
			s_helper.addDialogDismissButtons(close_sizer)

			main_sizer.Add(s_helper.sizer, 1, wx.EXPAND | wx.ALL, 12)
			self.SetSizer(main_sizer)
			main_sizer.Fit(self)
			self.SetMinSize((650, 430))
			self.CentreOnScreen()
			bind_f1_help(self)

			# Bindings
			self.model_choice.Bind(wx.EVT_CHOICE, self._on_model_changed)
			self.loc_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_list_selection)
			self.loc_list.Bind(wx.EVT_LIST_ITEM_DESELECTED, self._on_list_selection)
			self.loc_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_activate_location)
			self.add_search_btn.Bind(wx.EVT_BUTTON, self._on_add_search)
			self.add_coords_btn.Bind(wx.EVT_BUTTON, self._on_add_coords)
			self.auto_detect_btn.Bind(wx.EVT_BUTTON, self._on_auto_detect_clicked)
			self.win_loc_settings_btn.Bind(wx.EVT_BUTTON, self._on_open_windows_location_settings)
			self.set_active_btn.Bind(wx.EVT_BUTTON, self._on_activate_location)
			self.set_default_btn.Bind(wx.EVT_BUTTON, self._on_set_default)
			self.delete_btn.Bind(wx.EVT_BUTTON, self._on_delete)

			self.speak_btn.Bind(wx.EVT_BUTTON, lambda e: self._run_action(self._on_speak_weather, close=False))
			if self._on_narrate_bulletin is not None:
				self.narrate_btn.Bind(wx.EVT_BUTTON, lambda e: self._run_action(self._on_narrate_bulletin, close=False))  # type: ignore
			if self._on_save_mp3 is not None:
				self.save_mp3_btn.Bind(wx.EVT_BUTTON, lambda e: self._run_action(self._on_save_mp3, close=False))  # type: ignore
			if self._on_show_bulletin is not None:
				self.bulletin_btn.Bind(wx.EVT_BUTTON, lambda e: self._run_action(self._on_show_bulletin, close=True))  # type: ignore
			if self._on_show_weekly_outlook is not None:
				self.outlook_btn.Bind(wx.EVT_BUTTON, lambda e: self._run_action(self._on_show_weekly_outlook, close=True))  # type: ignore
			self.report_btn.Bind(wx.EVT_BUTTON, lambda e: self._run_action(self._on_show_full_report, close=True))
			self.compare_btn.Bind(wx.EVT_BUTTON, lambda e: self._run_action(self._on_compare_models, close=True))
			if self._on_show_air_quality is not None:
				self.air_quality_btn.Bind(wx.EVT_BUTTON, lambda e: self._run_action(self._on_show_air_quality, close=True))  # type: ignore
			if self._on_show_marine is not None:
				self.marine_btn.Bind(wx.EVT_BUTTON, lambda e: self._run_action(self._on_show_marine, close=True))  # type: ignore
			if self._on_show_alerts is not None:
				self.alerts_btn.Bind(wx.EVT_BUTTON, lambda e: self._run_action(self._on_show_alerts, close=True))  # type: ignore
			if self._on_open_sonification is not None:
				self.sonif_btn.Bind(wx.EVT_BUTTON, lambda e: self._run_action(self._on_open_sonification, close=True))  # type: ignore
			self.copy_btn.Bind(wx.EVT_BUTTON, lambda e: self._run_action(self._on_copy_report, close=False))
			self.refresh_btn.Bind(wx.EVT_BUTTON, lambda e: self._run_action(self._on_force_refresh, close=False))
			self.settings_btn.Bind(wx.EVT_BUTTON, self._on_settings_clicked)
			self.SetEscapeId(wx.ID_CANCEL)

			self._refresh_locations_view()
			self.loc_list.SetFocus()

		def _refresh_locations_view(self) -> None:
			self._locations = self.store.list_locations()
			active_loc = self.store.get_active_location()
			active_id = active_loc.id if active_loc else ""
			self.loc_list.DeleteAllItems()
			selected_idx = -1

			for idx, loc in enumerate(self._locations):
				region_parts = [p for p in (loc.admin1, loc.country) if p]
				region_str = ", ".join(region_parts) if region_parts else "-"
				coords_str = f"{loc.latitude:.4f}, {loc.longitude:.4f}"
				flags: List[str] = []
				if loc.id == active_id:
					flags.append(_("Active"))
					selected_idx = idx
				if loc.is_default:
					flags.append(_("Default"))
				status_str = " / ".join(flags) if flags else "-"

				self.loc_list.InsertItem(idx, loc.name)
				self.loc_list.SetItem(idx, 1, region_str)
				self.loc_list.SetItem(idx, 2, coords_str)
				self.loc_list.SetItem(idx, 3, status_str)

			if selected_idx >= 0:
				self.loc_list.Select(selected_idx)
				self.loc_list.Focus(selected_idx)
			elif self._locations:
				self.loc_list.Select(0)
				self.loc_list.Focus(0)
			self._update_buttons()

		def _update_buttons(self) -> None:
			sel = self.loc_list.GetFirstSelected()
			has_sel = 0 <= sel < len(self._locations)
			has_any = len(self._locations) > 0
			self.set_active_btn.Enable(has_sel)
			self.set_default_btn.Enable(has_sel)
			self.delete_btn.Enable(has_sel)
			self.speak_btn.Enable(has_any)
			self.narrate_btn.Enable(has_any and self._on_narrate_bulletin is not None)
			self.save_mp3_btn.Enable(self._on_save_mp3 is not None)
			self.bulletin_btn.Enable(has_any and self._on_show_bulletin is not None)
			self.outlook_btn.Enable(has_any and self._on_show_weekly_outlook is not None)
			self.report_btn.Enable(has_any)
			self.compare_btn.Enable(has_any)
			self.air_quality_btn.Enable(has_any and self._on_show_air_quality is not None)
			self.marine_btn.Enable(has_any and self._on_show_marine is not None)
			self.alerts_btn.Enable(has_any and self._on_show_alerts is not None)
			self.sonif_btn.Enable(has_any and self._on_open_sonification is not None)
			self.refresh_btn.Enable(has_any)

		def _on_list_selection(self, event: wx.Event) -> None:
			self._update_buttons()
			event.Skip()

		def _on_model_changed(self, event: wx.Event) -> None:
			sel = self.model_choice.GetSelection()
			if 0 <= sel < len(self._model_ids):
				model_id = self._model_ids[sel]
				self.store.active_model = model_id
				_announce(
					_("Active weather model set to {model}.").format(model=get_model_label(model_id))
				)

		def _on_auto_detect_clicked(self, event: wx.Event) -> None:
			if self._on_auto_detect_location is not None:
				self.EndModal(wx.ID_OK)
				wx.CallAfter(self._on_auto_detect_location)

		def _on_open_windows_location_settings(self, event: wx.Event) -> None:
			from .auto_location import open_windows_location_settings

			if not open_windows_location_settings():
				_announce(_("Could not open Windows Location settings automatically."))

		def _on_add_search(self, event: wx.Event) -> None:
			dlg = LocationSearchDialog(self, self.client, self.store.report_language)
			if dlg.ShowModal() == wx.ID_OK and dlg.selected_result is not None:
				res = dlg.selected_result
				added = self.store.add_location(
					name=res.name,
					latitude=res.latitude,
					longitude=res.longitude,
					country=res.country,
					admin1=res.admin1,
					timezone=res.timezone,
					set_as_default=dlg.make_default,
					activate=True,
				)
				self._refresh_locations_view()
				_announce(_("Added location: {location}.").format(location=added.display_name()))
			dlg.Destroy()

		def _on_add_coords(self, event: wx.Event) -> None:
			dlg = ManualCoordinatesDialog(self)
			if dlg.ShowModal() == wx.ID_OK and dlg.location_data is not None:
				name, lat, lon, make_def = dlg.location_data
				added = self.store.add_location(
					name=name,
					latitude=lat,
					longitude=lon,
					set_as_default=make_def,
					activate=True,
				)
				self._refresh_locations_view()
				_announce(_("Added location: {location}.").format(location=added.display_name(True)))
			dlg.Destroy()

		def _on_activate_location(self, event: wx.Event) -> None:
			sel = self.loc_list.GetFirstSelected()
			if 0 <= sel < len(self._locations):
				loc = self._locations[sel]
				self.store.set_active_location(loc.id)
				self._refresh_locations_view()
				_announce(_("Active location: {location}.").format(location=loc.display_name()))

		def _on_set_default(self, event: wx.Event) -> None:
			sel = self.loc_list.GetFirstSelected()
			if 0 <= sel < len(self._locations):
				loc = self._locations[sel]
				self.store.set_default_location(loc.id)
				self._refresh_locations_view()
				_announce(_("Default location set to {location}.").format(location=loc.display_name()))

		def _on_delete(self, event: wx.Event) -> None:
			sel = self.loc_list.GetFirstSelected()
			if 0 <= sel < len(self._locations):
				loc = self._locations[sel]
				self.store.remove_location(loc.id)
				self._refresh_locations_view()
				_announce(_("Deleted location: {location}.").format(location=loc.name))

		def _run_action(self, callback: Callable[[], None], close: bool = False) -> None:
			sel = self.loc_list.GetFirstSelected()
			if 0 <= sel < len(self._locations):
				self.store.set_active_location(self._locations[sel].id)
			if close:
				self.EndModal(wx.ID_OK)
			wx.CallAfter(callback)

		def _on_settings_clicked(self, event: wx.Event) -> None:
			self.EndModal(wx.ID_OK)
			wx.CallAfter(self._on_open_settings)


	class WeatherQADialog(wx.Dialog):
		"""Accessible interactive 'Ask Gemini About the Weather' Q&A dialog (NVDA+W -> Q)."""

		def __init__(
			self,
			parent: wx.Window,
			location_label: str,
			lang_preference: str,
			has_api_key: bool,
			ask_async_fn: Callable[[str, Optional[str], Callable[[str, str], None], Callable[[str], None]], None],
			narrate_answer_fn: Callable[[str], None],
			stop_narrator_fn: Callable[[], None],
		) -> None:
			super().__init__(
				parent,
				title=_("Ask About Weather (Gemini AI) - {location}").format(location=location_label),
				style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
			)
			self._ask_async_fn = ask_async_fn
			self._narrate_fn = narrate_answer_fn
			self._stop_narrate_fn = stop_narrator_fn
			self._has_api_key = has_api_key
			self._prev_interaction_id: Optional[str] = None
			self._busy = False

			resolved_lang = resolve_language_code(lang_preference)
			self._examples = list(QUICK_QUESTIONS_AR if resolved_lang == "ar" else QUICK_QUESTIONS_EN)

			main_sizer = wx.BoxSizer(wx.VERTICAL)
			s_helper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)

			if not has_api_key:
				warn_lbl = wx.StaticText(
					self,
					label=_(
						"Note: No Gemini API key is configured yet. Open Global Weather Models Settings -> Gemini AI tab to enter your key."
					),
				)
				s_helper.addItem(warn_lbl)

			self.examples_choice = s_helper.addLabeledControl(
				_("Quick &example questions:"),
				wx.Choice,
				choices=self._examples,
			)
			self.examples_choice.SetSelection(0)
			self.examples_choice.Bind(wx.EVT_CHOICE, self._on_example_selected)

			q_row = wx.BoxSizer(wx.HORIZONTAL)
			q_lbl = wx.StaticText(self, label=_("Your &question:"))
			self.question_ctrl = wx.TextCtrl(self, value=self._examples[0], style=wx.TE_PROCESS_ENTER)
			self.ask_btn = wx.Button(self, label=_("&Ask Gemini"))
			q_row.Add(q_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
			q_row.Add(self.question_ctrl, 1, wx.RIGHT, 6)
			q_row.Add(self.ask_btn, 0)
			s_helper.addItem(q_row, flag=wx.EXPAND)

			self.answer_ctrl = s_helper.addLabeledControl(
				_("Gemini &answer:"),
				wx.TextCtrl,
				style=wx.TE_MULTILINE | wx.TE_READONLY,
				size=(540, 210),
			)

			action_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.listen_btn = action_btns.addButton(self, label=_("&Listen with Narrator"))
			self.stop_btn = action_btns.addButton(self, label=_("&Stop Audio"))
			self.close_btn = action_btns.addButton(self, id=wx.ID_CANCEL, label=_("&Close"))
			s_helper.addItem(action_btns)

			self.listen_btn.Enable(False)
			self.question_ctrl.Bind(wx.EVT_TEXT_ENTER, self._on_ask)
			self.ask_btn.Bind(wx.EVT_BUTTON, self._on_ask)
			self.listen_btn.Bind(wx.EVT_BUTTON, self._on_listen)
			self.stop_btn.Bind(wx.EVT_BUTTON, self._on_stop)
			self.close_btn.Bind(wx.EVT_BUTTON, self._on_close)
			self.Bind(wx.EVT_CLOSE, self._on_window_close)

			main_sizer.Add(s_helper.sizer, 1, wx.EXPAND | wx.ALL, 12)
			self.SetSizerAndFit(main_sizer)
			self.CentreOnScreen()
			bind_f1_help(self)
			self.question_ctrl.SetFocus()

		def _on_example_selected(self, event: wx.Event) -> None:
			idx = self.examples_choice.GetSelection()
			if 0 <= idx < len(self._examples):
				self.question_ctrl.SetValue(self._examples[idx])
			if event is not None:
				event.Skip()

		def _on_ask(self, event: wx.Event) -> None:
			if self._busy:
				return
			q_text = self.question_ctrl.GetValue().strip()
			if not q_text:
				_announce(_("Please enter a weather question first."))
				self.question_ctrl.SetFocus()
				return
			if not self._has_api_key:
				_show_error(
					self,
					_("Please add your Gemini API key in Global Weather Models Settings before using Weather Q&A."),
				)
				return

			self._busy = True
			self.ask_btn.Enable(False)
			_announce(_("Analyzing weather data and answering your question, please wait..."))

			def _on_ok(answer_txt: str, inter_id: str) -> None:
				if not self:
					return
				self._busy = False
				self.ask_btn.Enable(True)
				if inter_id:
					self._prev_interaction_id = inter_id
				self.answer_ctrl.SetValue(answer_txt)
				self.listen_btn.Enable(bool(answer_txt.strip()))
				self.answer_ctrl.SetFocus()
				_announce(answer_txt)

			def _on_err(err_msg: str) -> None:
				if not self:
					return
				self._busy = False
				self.ask_btn.Enable(True)
				msg = _("Gemini Weather Q&A failed: {error}").format(error=err_msg)
				self.answer_ctrl.SetValue(msg)
				_announce(msg)

			self._ask_async_fn(
				q_text,
				self._prev_interaction_id,
				lambda ans, iid: wx.CallAfter(_on_ok, ans, iid),
				lambda err: wx.CallAfter(_on_err, err),
			)

		def _on_listen(self, event: wx.Event) -> None:
			ans = self.answer_ctrl.GetValue().strip()
			if ans:
				self._narrate_fn(ans)

		def _on_stop(self, event: wx.Event) -> None:
			self._stop_narrate_fn()

		def _on_close(self, event: wx.Event) -> None:
			self._stop_narrate_fn()
			self.EndModal(wx.ID_CANCEL)

		def _on_window_close(self, event: wx.CloseEvent) -> None:
			self._stop_narrate_fn()
			event.Skip()


	class TravelPlannerDialog(wx.Dialog):
		"""Accessible Travel Route & Multi-City Weather Comparison dialog (NVDA+W -> T)."""

		def __init__(
			self,
			parent: wx.Window,
			store: ConfigStore,
			client: OpenMeteoClient,
			on_run_comparison: Callable[[str, List[SavedLocation]], None],
		) -> None:
			super().__init__(
				parent,
				title=_("City Comparison & Travel Weather Planner"),
				style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
			)
			self._store = store
			self._client = client
			self._on_run = on_run_comparison
			self._candidates: List[SavedLocation] = self._store.list_locations()

			main_sizer = wx.BoxSizer(wx.VERTICAL)
			s_helper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)

			self._modes = [
				("route", _("Travel route comparison (Origin city to Destination city)")),
				("dashboard", _("Compare all saved locations in one table")),
			]
			self.mode_choice = s_helper.addLabeledControl(
				_("Comparison &mode:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._modes],
			)
			self.mode_choice.SetSelection(0 if len(self._candidates) >= 2 else (1 if len(self._candidates) > 2 else 0))
			self.mode_choice.Bind(wx.EVT_CHOICE, self._on_mode_changed)

			orig_row = wx.BoxSizer(wx.HORIZONTAL)
			orig_lbl = wx.StaticText(self, label=_("&Origin city:"))
			self.origin_choice = wx.Choice(self, choices=[])
			self.search_origin_btn = wx.Button(self, label=_("Search Ori&gin..."))
			orig_row.Add(orig_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
			orig_row.Add(self.origin_choice, 1, wx.RIGHT, 6)
			orig_row.Add(self.search_origin_btn, 0)
			s_helper.addItem(orig_row, flag=wx.EXPAND)

			dest_row = wx.BoxSizer(wx.HORIZONTAL)
			dest_lbl = wx.StaticText(self, label=_("&Destination city:"))
			self.dest_choice = wx.Choice(self, choices=[])
			self.search_dest_btn = wx.Button(self, label=_("Search Des&tination..."))
			dest_row.Add(dest_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
			dest_row.Add(self.dest_choice, 1, wx.RIGHT, 6)
			dest_row.Add(self.search_dest_btn, 0)
			s_helper.addItem(dest_row, flag=wx.EXPAND)

			self.search_origin_btn.Bind(wx.EVT_BUTTON, lambda e: self._search_city(is_origin=True))
			self.search_dest_btn.Bind(wx.EVT_BUTTON, lambda e: self._search_city(is_origin=False))

			btns = self.CreateSeparatedButtonSizer(wx.OK | wx.CANCEL)
			ok_btn = self.FindWindowById(wx.ID_OK)
			if ok_btn is not None:
				ok_btn.SetLabel(_("&Show Travel Report"))
			cancel_btn = self.FindWindowById(wx.ID_CANCEL)
			if cancel_btn is not None:
				cancel_btn.SetLabel(_("&Cancel"))
			self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

			main_sizer.Add(s_helper.sizer, 1, wx.EXPAND | wx.ALL, 12)
			if btns:
				main_sizer.Add(btns, 0, wx.EXPAND | wx.ALL, 12)
			self._rebuild_city_choices(init_defaults=True)
			self._sync_route_controls()
			self.SetSizerAndFit(main_sizer)
			self.CentreOnScreen()
			bind_f1_help(self)
			self.mode_choice.SetFocus()

		def _rebuild_city_choices(self, init_defaults: bool = False) -> None:
			labels = [loc.display_name() for loc in self._candidates]
			prev_orig = self.origin_choice.GetSelection()
			prev_dest = self.dest_choice.GetSelection()
			self.origin_choice.Set(labels)
			self.dest_choice.Set(labels)
			if not labels:
				return
			if init_defaults:
				active = self._store.get_active_location()
				orig_idx = 0
				if active is not None:
					for i, loc in enumerate(self._candidates):
						if loc.id == active.id:
							orig_idx = i
							break
				self.origin_choice.SetSelection(orig_idx)
				dest_idx = (1 if orig_idx == 0 else 0) if len(labels) >= 2 else 0
				self.dest_choice.SetSelection(dest_idx)
			else:
				self.origin_choice.SetSelection(max(0, min(len(labels) - 1, prev_orig)))
				self.dest_choice.SetSelection(max(0, min(len(labels) - 1, prev_dest)))

		def _sync_route_controls(self) -> None:
			is_route = self._modes[max(0, self.mode_choice.GetSelection())][0] == "route"
			self.origin_choice.Enable(is_route and len(self._candidates) > 0)
			self.dest_choice.Enable(is_route and len(self._candidates) > 0)
			self.search_origin_btn.Enable(is_route)
			self.search_dest_btn.Enable(is_route)

		def _on_mode_changed(self, event: wx.Event) -> None:
			self._sync_route_controls()
			if event is not None:
				event.Skip()

		def _search_city(self, is_origin: bool) -> None:
			dlg = LocationSearchDialog(self, self._client, self._store.report_language)
			try:
				if dlg.ShowModal() == wx.ID_OK and dlg.selected_result is not None:
					res = dlg.selected_result
					temp_loc = SavedLocation(
						id=res.id,
						name=res.name,
						latitude=round(res.latitude, 5),
						longitude=round(res.longitude, 5),
						country=res.country,
						admin1=res.admin1,
						timezone=res.timezone,
					)
					self._candidates.append(temp_loc)
					self._rebuild_city_choices(init_defaults=False)
					new_idx = len(self._candidates) - 1
					if is_origin:
						self.origin_choice.SetSelection(new_idx)
					else:
						self.dest_choice.SetSelection(new_idx)
					self._sync_route_controls()
			finally:
				dlg.Destroy()

		def _on_ok(self, event: wx.Event) -> None:
			mode_key = self._modes[max(0, self.mode_choice.GetSelection())][0]
			if mode_key == "route":
				if len(self._candidates) < 2:
					_show_error(
						self,
						_("Please add or search for at least two cities (Origin and Destination) to compare a travel route."),
					)
					return
				o_idx = self.origin_choice.GetSelection()
				d_idx = self.dest_choice.GetSelection()
				if o_idx < 0 or d_idx < 0 or o_idx == d_idx:
					_show_error(self, _("Please select two different cities for Origin and Destination."))
					return
				chosen = [self._candidates[o_idx], self._candidates[d_idx]]
			else:
				saved = self._store.list_locations()
				if len(saved) < 2:
					_show_error(self, _("Please save at least two locations first to compare all saved cities."))
					return
				chosen = saved

			self.EndModal(wx.ID_OK)
			wx.CallAfter(self._on_run, mode_key, chosen)


	class HistoricalWeatherDialog(wx.Dialog):
		"""Accessible Historical Weather Archive (Pre-1940 NOAA GHCN & 1940+ ERA5) & Extreme Records dialog."""

		def __init__(
			self,
			parent: wx.Window,
			location_label: str,
			on_view_day: Callable[[str], None],
			on_narrate_day: Callable[[str], None],
			on_view_extremes: Callable[[bool, str, str], None],
			on_narrate_extremes: Callable[[str, str], None],
			on_stop_audio: Callable[[], None],
			cached_extremes: Optional[CityExtremeRecords] = None,
			on_inspect_extreme: Optional[Callable[[str, str], None]] = None,
			on_view_chronicles: Optional[Callable[[str, str], None]] = None,
			on_narrate_chronicles: Optional[Callable[[str, str], None]] = None,
		) -> None:
			super().__init__(
				parent,
				title=_("Historical Weather Archive (ERA5 & Pre-1940 NOAA) - {location}").format(location=location_label),
				style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
			)
			self._on_view_day = on_view_day
			self._on_narrate_day = on_narrate_day
			self._on_view_extremes = on_view_extremes
			self._on_narrate_extremes = on_narrate_extremes
			self._on_stop_audio = on_stop_audio
			self._on_inspect_extreme = on_inspect_extreme
			self._on_view_chronicles = on_view_chronicles
			self._on_narrate_chronicles = on_narrate_chronicles
			self._syncing_date = False
			self._syncing_extreme_period = False
			self._extreme_preset_keys: List[str] = [
				PERIOD_PRESET_FULL,
				PERIOD_PRESET_LAST10,
				PERIOD_PRESET_LAST30,
				PERIOD_PRESET_1961_1990,
				PERIOD_PRESET_1991_2020,
				PERIOD_PRESET_CUSTOM,
			]

			max_dt = latest_available_archive_date()
			self._max_archive_date = max_dt

			main_sizer = wx.BoxSizer(wx.VERTICAL)
			s_helper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)

			# Group 1: Specific Historical Day Lookup (1763..1939 NOAA GHCN-Daily; 1940..yesterday ERA5)
			day_box = wx.StaticBox(
				self,
				label=_("Historical Day Lookup (1763 to Yesterday: Pre-1940 NOAA GHCN & 1940+ ERA5)"),
			)
			day_group = guiHelper.BoxSizerHelper(self, sizer=wx.StaticBoxSizer(day_box, wx.VERTICAL))

			spin_row = wx.BoxSizer(wx.HORIZONTAL)
			yr_lbl = wx.StaticText(self, label=_("&Year:"))
			self.year_spin = wx.SpinCtrl(self, min=HISTORICAL_MIN_YEAR, max=max_dt.year, initial=max_dt.year)
			mo_lbl = wx.StaticText(self, label=_("&Month:"))
			self.month_spin = wx.SpinCtrl(self, min=1, max=12, initial=max_dt.month)
			da_lbl = wx.StaticText(self, label=_("&Day:"))
			self.day_spin = wx.SpinCtrl(self, min=1, max=31, initial=max_dt.day)

			spin_row.Add(yr_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
			spin_row.Add(self.year_spin, 0, wx.RIGHT, 10)
			spin_row.Add(mo_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
			spin_row.Add(self.month_spin, 0, wx.RIGHT, 10)
			spin_row.Add(da_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
			spin_row.Add(self.day_spin, 0)
			day_group.addItem(spin_row)

			self.date_text_ctrl = day_group.addLabeledControl(
				_("Or type historical &date (YYYY-MM-DD, e.g. 1992-08-15 or 1925-07-15):"),
				wx.TextCtrl,
				value=max_dt.isoformat(),
				style=wx.TE_PROCESS_ENTER,
			)

			day_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.show_day_btn = day_btns.addButton(self, label=_("&Show Historical Day Report"))
			self.show_day_btn.SetDefault()
			self.narrate_day_btn = day_btns.addButton(self, label=_("&Listen to Day Report (Narrator)"))
			day_group.addItem(day_btns)
			s_helper.addItem(day_group)

			# Group 2: City Historical Extreme Records Archive (customizable period; ERA5 1940+ or GHCN pre-1940)
			ext_box = wx.StaticBox(self, label=_("City Historical Extreme Weather Records (Customizable Period)"))
			ext_group = guiHelper.BoxSizerHelper(self, sizer=wx.StaticBoxSizer(ext_box, wx.VERTICAL))
			ext_note = wx.StaticText(
				self,
				wx.ID_ANY,
				label=_(
					"Choose a period to rank the Top 5 hottest days, coldest daytime highs, coldest nights, wettest days, and strongest wind days. ERA5 gridded data covers 1940 onward. For any custom period starting before 1940, NOAA GHCN-Daily station data before 1940 is merged with ERA5 from 1940 onward (an entirely pre-1940 period uses GHCN-Daily only)."
				),
			)
			ext_note.Wrap(720)
			ext_group.addItem(ext_note)

			preset_labels = [
				_("Full available ERA5 archive (1940 – yesterday)"),
				_("Last 10 years"),
				_("Last 30 years"),
				_("Reference period 1961–1990"),
				_("Reference period 1991–2020"),
				_("Custom period"),
			]
			self.extreme_preset_choice = ext_group.addLabeledControl(
				_("Extreme records &period preset:"),
				wx.Choice,
				choices=preset_labels,
			)
			self.extreme_preset_choice.SetSelection(0)
			self.extreme_preset_choice.Bind(wx.EVT_CHOICE, self._on_extreme_preset_changed)

			def _make_period_row(
				row_label: str,
				init_day: int,
				init_month: int,
				init_year: int,
			) -> Tuple[wx.BoxSizer, wx.SpinCtrl, wx.SpinCtrl, wx.SpinCtrl]:
				row = wx.BoxSizer(wx.HORIZONTAL)
				lbl = wx.StaticText(self, wx.ID_ANY, label=row_label)
				day_spin = wx.SpinCtrl(self, min=1, max=31, initial=init_day)
				month_spin = wx.SpinCtrl(self, min=1, max=12, initial=init_month)
				year_spin = wx.SpinCtrl(self, min=HISTORICAL_MIN_YEAR, max=max_dt.year, initial=init_year)
				row.Add(lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
				row.Add(day_spin, 0, wx.RIGHT, 6)
				row.Add(month_spin, 0, wx.RIGHT, 6)
				row.Add(year_spin, 0)
				return row, day_spin, month_spin, year_spin

			start_row, self.ext_start_day_spin, self.ext_start_month_spin, self.ext_start_year_spin = _make_period_row(
				_("Start date (&day / month / year):"),
				1,
				1,
				ERA5_MIN_YEAR,
			)
			end_row, self.ext_end_day_spin, self.ext_end_month_spin, self.ext_end_year_spin = _make_period_row(
				_("End date (day / month / &year):"),
				max_dt.day,
				max_dt.month,
				max_dt.year,
			)
			ext_group.addItem(start_row)
			ext_group.addItem(end_row)

			for _spin in (
				self.ext_start_day_spin,
				self.ext_start_month_spin,
				self.ext_start_year_spin,
				self.ext_end_day_spin,
				self.ext_end_month_spin,
				self.ext_end_year_spin,
			):
				_spin.Bind(wx.EVT_SPINCTRL, self._on_extreme_period_edited)
				_spin.Bind(wx.EVT_TEXT, self._on_extreme_period_edited)
			self._apply_extreme_period_controls("1940-01-01", max_dt.isoformat())

			ext_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.view_ext_btn = ext_btns.addButton(self, label=_("View &Extreme Records"))
			self.narrate_ext_btn = ext_btns.addButton(self, label=_("Listen to E&xtreme Records (Narrator)"))
			self.refresh_ext_btn = ext_btns.addButton(self, label=_("&Refresh Extreme Records"))
			ext_group.addItem(ext_btns)

			self._extreme_choices: List[Tuple[str, str, str]] = []
			if cached_extremes is not None and on_inspect_extreme is not None:
				for ent in cached_extremes.hottest_days:
					self._extreme_choices.append(
						(ent.date, "heatwave", _("#{rank} Hottest: {date} ({val}°C)").format(rank=ent.rank, date=ent.date, val=f"{ent.value:.1f}"))
					)
				for ent in getattr(cached_extremes, "coldest_daytime_maxima", []):
					self._extreme_choices.append(
						(
							ent.date,
							"cold_wave",
							_("#{rank} Coldest Daytime High: {date} ({val}°C)").format(
								rank=ent.rank, date=ent.date, val=f"{ent.value:.1f}"
							),
						)
					)
				for ent in cached_extremes.coldest_nights:
					self._extreme_choices.append(
						(ent.date, "cold_wave", _("#{rank} Coldest: {date} ({val}°C)").format(rank=ent.rank, date=ent.date, val=f"{ent.value:.1f}"))
					)
				for ent in cached_extremes.wettest_days:
					self._extreme_choices.append(
						(ent.date, "rainstorm", _("#{rank} Wettest: {date} ({val} mm)").format(rank=ent.rank, date=ent.date, val=f"{ent.value:.1f}"))
					)
				for ent in cached_extremes.windiest_days:
					self._extreme_choices.append(
						(ent.date, "windstorm", _("#{rank} Windiest: {date} ({val} km/h)").format(rank=ent.rank, date=ent.date, val=f"{ent.value:.1f}"))
					)

			self.extreme_inspect_choice: Optional[wx.Choice] = None
			self.inspect_ext_btn: Optional[wx.Button] = None
			if self._extreme_choices:
				insp_row = wx.BoxSizer(wx.HORIZONTAL)
				insp_lbl = wx.StaticText(self, label=_("Inspect &cause of cached extreme record:"))
				self.extreme_inspect_choice = wx.Choice(
					self, choices=[lbl for _d, _h, lbl in self._extreme_choices]
				)
				self.extreme_inspect_choice.SetSelection(0)
				self.inspect_ext_btn = wx.Button(self, label=_("Analyze &Cause of Selected Record"))
				insp_row.Add(insp_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
				insp_row.Add(self.extreme_inspect_choice, 1, wx.RIGHT, 6)
				insp_row.Add(self.inspect_ext_btn, 0)
				ext_group.addItem(insp_row, flag=wx.EXPAND)
				self.inspect_ext_btn.Bind(wx.EVT_BUTTON, self._on_inspect_selected_extreme)

			s_helper.addItem(ext_group)

			# Group 3: Historical Climate & Seismic Chronicles Across the Ages (AI Historical Sources)
			self._chronicle_topic_keys: List[str] = [
				"all",
				"heat_drought",
				"cold_snow",
				"floods",
				"earthquakes",
			]
			self._chronicle_era_keys: List[str] = [
				"all_ages",
				"ancient",
				"medieval",
				"early_modern",
				"19th_century",
				"20th_century",
			]
			chron_box = wx.StaticBox(
				self,
				label=_("Historical Climate & Seismic Chronicles Across the Ages (Historical Sources)"),
			)
			chron_group = guiHelper.BoxSizerHelper(self, sizer=wx.StaticBoxSizer(chron_box, wx.VERTICAL))
			chron_row = wx.BoxSizer(wx.HORIZONTAL)
			topic_lbl = wx.StaticText(self, label=_("Chronicle &topic:"))
			self.chronicle_topic_choice = wx.Choice(
				self,
				choices=[
					_("Comprehensive (Weather & Earthquakes)"),
					_("Heatwaves & Droughts"),
					_("Cold Waves & Rare Snowfall"),
					_("Floods & Torrential Rains"),
					_("Major Historical Earthquakes"),
				],
			)
			self.chronicle_topic_choice.SetSelection(0)
			era_lbl = wx.StaticText(self, label=_("Time &era:"))
			self.chronicle_era_choice = wx.Choice(
				self,
				choices=[
					_("Across All Ages"),
					_("Ancient Era"),
					_("Medieval Era"),
					_("Early Modern Era (1500–1800)"),
					_("19th Century (1800–1900)"),
					_("20th Century (1900–2000)"),
				],
			)
			self.chronicle_era_choice.SetSelection(0)
			chron_row.Add(topic_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
			chron_row.Add(self.chronicle_topic_choice, 1, wx.RIGHT, 10)
			chron_row.Add(era_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
			chron_row.Add(self.chronicle_era_choice, 1)
			chron_group.addItem(chron_row, flag=wx.EXPAND)

			chron_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.view_chronicles_btn = chron_btns.addButton(
				self, label=_("View Historical C&hronicles (AI)")
			)
			self.narrate_chronicles_btn = chron_btns.addButton(
				self, label=_("Listen to Historical Ch&ronicles (Narrator)")
			)
			chron_group.addItem(chron_btns)
			s_helper.addItem(chron_group)

			bottom_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.stop_btn = bottom_btns.addButton(self, label=_("St&op Audio"))
			self.close_btn = bottom_btns.addButton(self, id=wx.ID_CANCEL, label=_("&Close"))
			s_helper.addItem(bottom_btns)

			self.year_spin.Bind(wx.EVT_SPINCTRL, self._on_spins_changed)
			self.month_spin.Bind(wx.EVT_SPINCTRL, self._on_spins_changed)
			self.day_spin.Bind(wx.EVT_SPINCTRL, self._on_spins_changed)
			self.date_text_ctrl.Bind(wx.EVT_TEXT, self._on_date_text_edited)
			self.date_text_ctrl.Bind(wx.EVT_TEXT_ENTER, self._on_show_day)
			self.show_day_btn.Bind(wx.EVT_BUTTON, self._on_show_day)
			self.narrate_day_btn.Bind(wx.EVT_BUTTON, self._on_narrate_day_clicked)
			self.view_ext_btn.Bind(wx.EVT_BUTTON, lambda e: self._trigger_extremes(force_refresh=False))
			self.refresh_ext_btn.Bind(wx.EVT_BUTTON, lambda e: self._trigger_extremes(force_refresh=True))
			self.narrate_ext_btn.Bind(wx.EVT_BUTTON, self._on_narrate_ext_clicked)
			self.view_chronicles_btn.Bind(wx.EVT_BUTTON, self._on_view_chronicles_clicked)
			self.narrate_chronicles_btn.Bind(wx.EVT_BUTTON, self._on_narrate_chronicles_clicked)
			self.stop_btn.Bind(wx.EVT_BUTTON, lambda e: self._on_stop_audio())
			self.Bind(wx.EVT_BUTTON, self._on_cancel, id=wx.ID_CANCEL)
			self.Bind(wx.EVT_CLOSE, self._on_window_close)
			self.SetEscapeId(wx.ID_CANCEL)

			main_sizer.Add(s_helper.sizer, 1, wx.EXPAND | wx.ALL, 12)
			self.SetSizerAndFit(main_sizer)
			self.CentreOnScreen()
			bind_f1_help(self)
			self.date_text_ctrl.SetFocus()

		def _on_spins_changed(self, event: wx.Event) -> None:
			if not self._syncing_date:
				self._syncing_date = True
				try:
					iso = f"{int(self.year_spin.GetValue()):04d}-{int(self.month_spin.GetValue()):02d}-{int(self.day_spin.GetValue()):02d}"
					self.date_text_ctrl.SetValue(iso)
				finally:
					self._syncing_date = False
			if event is not None:
				event.Skip()

		def _on_date_text_edited(self, event: wx.Event) -> None:
			if not self._syncing_date:
				raw = self.date_text_ctrl.GetValue().strip()
				try:
					dt = normalize_historical_date_input(raw, allow_pre_1940=True)
					self._syncing_date = True
					try:
						self.year_spin.SetValue(dt.year)
						self.month_spin.SetValue(dt.month)
						self.day_spin.SetValue(dt.day)
					finally:
						self._syncing_date = False
				except Exception:
					pass
			if event is not None:
				event.Skip()

		def _validated_date_iso(self) -> Optional[str]:
			raw = self.date_text_ctrl.GetValue().strip()
			try:
				dt = normalize_historical_date_input(raw, allow_pre_1940=True)
				return dt.isoformat()
			except ValueError:
				max_iso = latest_available_archive_date().isoformat()
				_show_error(
					self,
					_(
						"Please enter a valid historical date between 1763-01-01 and {yesterday} (for example 1992-08-15 or 1925-07-15)."
					).format(yesterday=max_iso),
				)
				self.date_text_ctrl.SetFocus()
				return None

		def _on_show_day(self, event: wx.Event) -> None:
			iso = self._validated_date_iso()
			if not iso:
				return
			self.EndModal(wx.ID_OK)
			wx.CallAfter(self._on_view_day, iso)

		def _on_narrate_day_clicked(self, event: wx.Event) -> None:
			iso = self._validated_date_iso()
			if not iso:
				return
			self._on_narrate_day(iso)

		def _apply_extreme_period_controls(self, start_iso: str, end_iso: str) -> None:
			try:
				start_dt = normalize_historical_date_input(start_iso, allow_pre_1940=True)
				end_dt = normalize_historical_date_input(end_iso, allow_pre_1940=True)
			except ValueError:
				return
			self._syncing_extreme_period = True
			try:
				self.ext_start_day_spin.SetValue(start_dt.day)
				self.ext_start_month_spin.SetValue(start_dt.month)
				self.ext_start_year_spin.SetValue(start_dt.year)
				self.ext_end_day_spin.SetValue(end_dt.day)
				self.ext_end_month_spin.SetValue(end_dt.month)
				self.ext_end_year_spin.SetValue(end_dt.year)
			finally:
				self._syncing_extreme_period = False

		def _on_extreme_preset_changed(self, event: wx.Event) -> None:
			idx = self.extreme_preset_choice.GetSelection()
			if 0 <= idx < len(self._extreme_preset_keys):
				key = self._extreme_preset_keys[idx]
				if key != PERIOD_PRESET_CUSTOM:
					try:
						# Anchor presets to the dialog's "yesterday" so the UI stays consistent.
						start_iso, end_iso = period_preset_dates(
							key,
							self._max_archive_date + timedelta(days=1),
						)
						self._apply_extreme_period_controls(start_iso, end_iso)
					except ValueError:
						pass
			if event is not None:
				event.Skip()

		def _on_extreme_period_edited(self, event: wx.Event) -> None:
			if not self._syncing_extreme_period:
				self._syncing_extreme_period = True
				try:
					self.extreme_preset_choice.SetSelection(len(self._extreme_preset_keys) - 1)
				finally:
					self._syncing_extreme_period = False
			if event is not None:
				event.Skip()

		def _read_extreme_period_raw(self) -> Tuple[str, str]:
			start_raw = (
				f"{int(self.ext_start_year_spin.GetValue()):04d}-"
				f"{int(self.ext_start_month_spin.GetValue()):02d}-"
				f"{int(self.ext_start_day_spin.GetValue()):02d}"
			)
			end_raw = (
				f"{int(self.ext_end_year_spin.GetValue()):04d}-"
				f"{int(self.ext_end_month_spin.GetValue()):02d}-"
				f"{int(self.ext_end_day_spin.GetValue()):02d}"
			)
			return start_raw, end_raw

		def _validated_extreme_period(self) -> Optional[Tuple[str, str]]:
			start_raw, end_raw = self._read_extreme_period_raw()
			try:
				start_dt, end_dt = validate_historical_period(
					start_raw,
					end_raw,
					allow_pre_1940=True,
				)
			except HistoricalPeriodError as exc:
				if exc.code == "start_after_end":
					msg = _("The start date must be on or before the end date.")
				elif exc.code == "end_in_future":
					msg = _("The end date cannot be later than yesterday ({yesterday}).").format(
						yesterday=self._max_archive_date.isoformat()
					)
				elif exc.code == "before_min":
					msg = _("Dates must be on or after 1763-01-01.")
				else:
					msg = _("Please enter a valid calendar date in the start and end date fields.")
				_show_error(self, msg)
				return None
			return start_dt.isoformat(), end_dt.isoformat()

		def _trigger_extremes(self, force_refresh: bool) -> None:
			period = self._validated_extreme_period()
			if period is None:
				return
			self.EndModal(wx.ID_OK)
			wx.CallAfter(self._on_view_extremes, force_refresh, period[0], period[1])

		def _on_inspect_selected_extreme(self, event: wx.Event) -> None:
			if self.extreme_inspect_choice is None or self._on_inspect_extreme is None:
				return
			sel = self.extreme_inspect_choice.GetSelection()
			if 0 <= sel < len(self._extreme_choices):
				date_iso, hint, _lbl = self._extreme_choices[sel]
				self.EndModal(wx.ID_OK)
				wx.CallAfter(self._on_inspect_extreme, date_iso, hint)

		def _on_narrate_ext_clicked(self, event: wx.Event) -> None:
			period = self._validated_extreme_period()
			if period is None:
				return
			self._on_narrate_extremes(period[0], period[1])

		def _selected_chronicle_params(self) -> Tuple[str, str]:
			t_idx = self.chronicle_topic_choice.GetSelection()
			e_idx = self.chronicle_era_choice.GetSelection()
			topic_key = self._chronicle_topic_keys[t_idx] if 0 <= t_idx < len(self._chronicle_topic_keys) else "all"
			era_key = self._chronicle_era_keys[e_idx] if 0 <= e_idx < len(self._chronicle_era_keys) else "all_ages"
			return topic_key, era_key

		def _on_view_chronicles_clicked(self, event: wx.Event) -> None:
			if self._on_view_chronicles is None:
				return
			topic_key, era_key = self._selected_chronicle_params()
			self.EndModal(wx.ID_OK)
			wx.CallAfter(self._on_view_chronicles, topic_key, era_key)

		def _on_narrate_chronicles_clicked(self, event: wx.Event) -> None:
			if self._on_narrate_chronicles is None:
				return
			topic_key, era_key = self._selected_chronicle_params()
			self._on_narrate_chronicles(topic_key, era_key)

		def _on_cancel(self, event: wx.Event) -> None:
			self.EndModal(wx.ID_CANCEL)

		def _on_window_close(self, event: wx.CloseEvent) -> None:
			self.EndModal(wx.ID_CANCEL)


	class UpdateAvailableDialog(wx.Dialog):
		"""Accessible release notes & self-update installer dialog."""

		def __init__(
			self,
			parent: Optional[wx.Window],
			result: UpdateCheckResult,
			on_skip_version: Optional[Callable[[str], None]] = None,
		) -> None:
			super().__init__(
				parent,
				title=_("Global Weather Models Update Available"),
				style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
			)
			self._result = result
			self._on_skip_version = on_skip_version

			main_sizer = wx.BoxSizer(wx.VERTICAL)
			pad = 10

			summary_text = _(
				"A new version of Global Weather Models is available: v{latest} (installed: v{current})."
			).format(
				latest=result.latest_version or result.release_name,
				current=result.current_version,
			)
			main_sizer.Add(wx.StaticText(self, label=summary_text), 0, wx.ALL, pad)

			if result.published_at:
				pub_lbl = _("Published: {date}").format(date=result.published_at[:10])
				main_sizer.Add(wx.StaticText(self, label=pub_lbl), 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, pad)

			main_sizer.Add(wx.StaticText(self, label=_("Release notes:")), 0, wx.LEFT | wx.RIGHT, pad)
			self.changelog_ctrl = wx.TextCtrl(
				self,
				value=result.changelog or _("No release notes provided."),
				style=wx.TE_MULTILINE | wx.TE_READONLY,
				size=(520, 220),
			)
			main_sizer.Add(self.changelog_ctrl, 1, wx.EXPAND | wx.ALL, pad)

			btn_row = wx.BoxSizer(wx.HORIZONTAL)
			has_addon_asset = bool(
				result.download_url
				and result.asset_name.lower().endswith(".nvda-addon")
				and result.asset_sha256
			)
			self.install_btn = wx.Button(
				self,
				wx.ID_OK,
				label=_("&Update && Install Now") if has_addon_asset else _("Open &Download Page"),
			)
			self.install_btn.SetDefault()
			self.skip_btn = wx.Button(self, label=_("S&kip This Version"))
			self.later_btn = wx.Button(self, wx.ID_CANCEL, label=_("&Later"))
			btn_row.Add(self.install_btn, 0, wx.RIGHT, 8)
			if has_addon_asset and result.html_url:
				self.page_btn = wx.Button(self, label=_("Open &Release Page"))
				btn_row.Add(self.page_btn, 0, wx.RIGHT, 8)
				self.page_btn.Bind(wx.EVT_BUTTON, self._on_open_release_page)
			else:
				self.page_btn = None
			btn_row.AddStretchSpacer()
			btn_row.Add(self.skip_btn, 0, wx.RIGHT, 8)
			btn_row.Add(self.later_btn, 0)
			main_sizer.Add(btn_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, pad)

			self.SetSizerAndFit(main_sizer)
			self.CentreOnParent()
			bind_f1_help(self)

			self.install_btn.Bind(wx.EVT_BUTTON, self._on_install_clicked)
			self.skip_btn.Bind(wx.EVT_BUTTON, self._on_skip_clicked)
			self.later_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CANCEL))
			self.Bind(wx.EVT_CLOSE, lambda _e: self.EndModal(wx.ID_CANCEL))

		def _on_skip_clicked(self, event: wx.Event) -> None:
			if self._on_skip_version is not None and self._result.latest_version:
				try:
					self._on_skip_version(self._result.latest_version)
				except Exception:
					pass
			_announce(
				_("Skipped Global Weather Models v{version}.").format(
					version=self._result.latest_version or ""
				)
			)
			self.EndModal(wx.ID_CANCEL)

		def _on_open_release_page(self, event: wx.Event) -> None:
			if self._result.html_url:
				try:
					wx.LaunchDefaultBrowser(self._result.html_url)
				except Exception:
					pass

		def _on_install_clicked(self, event: wx.Event) -> None:
			has_addon_asset = bool(
				self._result.download_url
				and self._result.asset_name.lower().endswith(".nvda-addon")
				and self._result.asset_sha256
			)
			if not has_addon_asset:
				url = self._result.html_url or self._result.download_url
				if url:
					try:
						wx.LaunchDefaultBrowser(url)
					except Exception:
						pass
				self.EndModal(wx.ID_OK)
				return

			url = self._result.download_url
			fname = self._result.asset_name
			expected_sha256 = self._result.asset_sha256
			self.EndModal(wx.ID_OK)
			_announce(_("Downloading Global Weather Models update package..."))

			def _worker() -> None:
				try:
					pkg_path = download_addon_package(url, filename=fname, expected_sha256=expected_sha256)

					def _finish() -> None:
						if not install_nvda_addon_package(pkg_path):
							_announce(
								_("Update downloaded to {path}. Open it manually to install.").format(path=pkg_path)
							)
							return
						_announce(_("Global Weather Models update installed. Restart NVDA to apply changes."))
						try:
							import core  # type: ignore

							if hasattr(core, "restart"):
								ans = wx.MessageBox(
									_(
										"Global Weather Models update has been installed successfully. Would you like to restart NVDA now?"
									),
									_("Restart NVDA"),
									wx.YES_NO | wx.ICON_QUESTION,
								)
								if ans == wx.YES:
									core.restart()
						except Exception:
							pass

					wx.CallAfter(_finish)
				except Exception as exc:
					wx.CallAfter(
						_announce,
						_("Failed to download update: {error}").format(error=str(exc)),
					)

			t = threading.Thread(target=_worker, daemon=True)
			t.start()


	class EarthquakeMonitorDialog(wx.Dialog):
		"""Accessible mode selector for nearby, global major, and historical earthquake reports."""

		def __init__(
			self,
			parent: Optional[wx.Window],
			location_label: str,
			radius_km: int,
			source_mode: str,
			on_view_report: Callable[[str], None],
		) -> None:
			super().__init__(
				parent,
				title=_("Earthquake Monitor & Seismic Archive"),
				style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
			)
			self._on_view_report = on_view_report

			main_sizer = wx.BoxSizer(wx.VERTICAL)
			pad = 10

			src_labels = {
				"both": _("USGS + EMSC Combined"),
				"usgs": _("USGS Only"),
				"emsc": _("EMSC Only"),
			}
			info_txt = _(
				"Active location: {location} | Radius: {radius} km | Source: {source}"
			).format(
				location=location_label,
				radius=int(radius_km),
				source=src_labels.get(source_mode, source_mode),
			)
			main_sizer.Add(wx.StaticText(self, label=info_txt), 0, wx.ALL, pad)

			self._modes = [
				("nearby_7d", _("Nearby earthquakes (Last 7 days, M 2.0+)")),
				("nearby_30d", _("Nearby earthquakes (Last 30 days, M 2.0+)")),
				("global_24h", _("Major global earthquakes (Last 24 hours, M 5.0+)")),
				("global_7d", _("Major global earthquakes (Last 7 days, M 5.0+)")),
				("historical", _("Historical seismic archive around location since 1900 (M 5.0+)")),
			]
			main_sizer.Add(wx.StaticText(self, label=_("Select &earthquake report view:")), 0, wx.LEFT | wx.RIGHT, pad)
			self.mode_choice = wx.Choice(self, choices=[lbl for _k, lbl in self._modes])
			self.mode_choice.SetSelection(0)
			main_sizer.Add(self.mode_choice, 0, wx.EXPAND | wx.ALL, pad)

			btn_row = wx.BoxSizer(wx.HORIZONTAL)
			self.view_btn = wx.Button(self, wx.ID_OK, label=_("&View Seismic Report"))
			self.view_btn.SetDefault()
			self.close_btn = wx.Button(self, wx.ID_CANCEL, label=_("&Close"))
			btn_row.Add(self.view_btn, 0, wx.RIGHT, 8)
			btn_row.AddStretchSpacer()
			btn_row.Add(self.close_btn, 0)
			main_sizer.Add(btn_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, pad)

			self.SetSizerAndFit(main_sizer)
			self.CentreOnParent()
			bind_f1_help(self)

			self.view_btn.Bind(wx.EVT_BUTTON, self._on_view_clicked)
			self.close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CANCEL))
			self.Bind(wx.EVT_CLOSE, lambda _e: self.EndModal(wx.ID_CANCEL))
			wx.CallAfter(self.mode_choice.SetFocus)

		def _on_view_clicked(self, event: wx.Event) -> None:
			idx = self.mode_choice.GetSelection()
			mode_key = self._modes[idx][0] if 0 <= idx < len(self._modes) else "nearby_7d"
			self.EndModal(wx.ID_OK)
			wx.CallAfter(self._on_view_report, mode_key)


	class GlobalWeatherSettingsPanel(settingsDialogs.SettingsPanel):
		"""Tabbed NVDA Settings panel category for Global Weather Models (v2.0.0)."""

		# Translators: Title of the settings panel in NVDA Settings dialog.
		title = _LocalizedTitleProperty(N_("Global Weather Models"))  # type: ignore[assignment]

		# Bound by GlobalPlugin during initialization
		store_instance: Optional[ConfigStore] = None
		client_instance: Optional[OpenMeteoClient] = None
		sound_manager_instance: Optional[WeatherSoundManager] = None
		alert_monitor_instance: Optional[Any] = None
		narrator_instance: Optional[NeuralVoiceNarrator] = None
		morning_briefing_instance: Optional[Any] = None
		addon_version: str = CURRENT_ADDON_VERSION

		def makeSettings(self, settingsSizer: wx.Sizer) -> None:
			self._store = self.store_instance or ConfigStore()
			self._client = self.client_instance or OpenMeteoClient()
			self._sound_manager = self.sound_manager_instance or WeatherSoundManager()
			self._narrator = self.narrator_instance or NeuralVoiceNarrator(sound_manager=self._sound_manager)
			self._staged_locations: List[SavedLocation] = self._store.list_locations()

			self.settings_notebook = wx.Notebook(self)
			settingsSizer.Add(self.settings_notebook, 1, wx.EXPAND | wx.ALL, 4)

			def _make_tab(tab_title: str) -> Tuple[wx.Panel, Any]:
				panel = wx.Panel(self.settings_notebook)
				outer = wx.BoxSizer(wx.VERTICAL)
				helper = guiHelper.BoxSizerHelper(panel, orientation=wx.VERTICAL)
				panel._outer_sizer = outer  # type: ignore[attr-defined]
				panel._box_helper = helper  # type: ignore[attr-defined]
				self.settings_notebook.AddPage(panel, tab_title)
				return panel, helper

			def _finalize_tab(panel: wx.Panel, helper: Any) -> None:
				panel._outer_sizer.Add(helper.sizer, 1, wx.EXPAND | wx.ALL, 8)  # type: ignore[attr-defined]
				panel.SetSizer(panel._outer_sizer)  # type: ignore[attr-defined]

			# ==========================================================
			# Tab 1: General, Locations & Units
			# ==========================================================
			tab_gen, gen_helper = _make_tab(_("General & Units"))

			loc_box = wx.StaticBox(tab_gen, label=_("Saved Locations"))
			loc_group = guiHelper.BoxSizerHelper(tab_gen, sizer=wx.StaticBoxSizer(loc_box, wx.VERTICAL))
			self.loc_list = loc_group.addLabeledControl(
				_("Saved &locations:"),
				wx.ListCtrl,
				style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN,
				size=(470, 125),
			)
			self.loc_list.InsertColumn(0, _("Location"), width=145)
			self.loc_list.InsertColumn(1, _("Region / Country"), width=135)
			self.loc_list.InsertColumn(2, _("Coordinates"), width=115)
			self.loc_list.InsertColumn(3, _("Default"), width=70)

			loc_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.add_search_btn = loc_btns.addButton(tab_gen, label=_("Add by &Search..."))
			self.add_coords_btn = loc_btns.addButton(tab_gen, label=_("Add by &Coordinates..."))
			self.set_def_btn = loc_btns.addButton(tab_gen, label=_("Set as &Default"))
			self.remove_loc_btn = loc_btns.addButton(tab_gen, label=_("&Remove"))
			loc_group.addItem(loc_btns)
			gen_helper.addItem(loc_group)

			self.add_search_btn.Bind(wx.EVT_BUTTON, self._on_add_search)
			self.add_coords_btn.Bind(wx.EVT_BUTTON, self._on_add_coords)
			self.set_def_btn.Bind(wx.EVT_BUTTON, self._on_set_default)
			self.remove_loc_btn.Bind(wx.EVT_BUTTON, self._on_remove_location)

			self._lang_choices = [
				("auto", _("Automatic (match NVDA language)")),
				("ar", _("Arabic (العربية)")),
				("en", _("English")),
				("es", _("Spanish (Español)")),
				("fr", _("French (Français)")),
				("tr", _("Turkish (Türkçe)")),
			]
			self.lang_choice = gen_helper.addLabeledControl(
				_("Report display &language:"),
				wx.Choice,
				choices=[lbl for _, lbl in self._lang_choices],
			)
			self._select_key(self.lang_choice, self._lang_choices, self._store.report_language)

			self._temp_units = [("celsius", _("Celsius (°C)")), ("fahrenheit", _("Fahrenheit (°F)"))]
			self.temp_choice = gen_helper.addLabeledControl(
				_("&Temperature unit:"),
				wx.Choice,
				choices=[lbl for _, lbl in self._temp_units],
			)
			self._select_key(self.temp_choice, self._temp_units, self._store.temperature_unit)

			self._wind_units = [
				("kmh", _("Kilometers per hour (km/h)")),
				("ms", _("Meters per second (m/s)")),
				("kn", _("Knots (kn)")),
				("mph", _("Miles per hour (mph)")),
			]
			self.wind_choice = gen_helper.addLabeledControl(
				_("&Wind speed unit:"),
				wx.Choice,
				choices=[lbl for _, lbl in self._wind_units],
			)
			self._select_key(self.wind_choice, self._wind_units, self._store.wind_speed_unit)

			self._press_units = [
				("hpa", _("Hectopascals (hPa)")),
				("mmhg", _("Millimeters of mercury (mmHg)")),
			]
			self.press_choice = gen_helper.addLabeledControl(
				_("&Atmospheric pressure unit:"),
				wx.Choice,
				choices=[lbl for _, lbl in self._press_units],
			)
			self._select_key(self.press_choice, self._press_units, self._store.pressure_unit)

			self._precip_units = [
				("mm", _("Millimeters (mm)")),
				("inch", _("Inches (inch)")),
			]
			self.precip_choice = gen_helper.addLabeledControl(
				_("P&recipitation unit:"),
				wx.Choice,
				choices=[lbl for _, lbl in self._precip_units],
			)
			self._select_key(self.precip_choice, self._precip_units, self._store.precipitation_unit)

			self._hourly_choices = [
				(24, _("Next 24 hours")),
				(48, _("Next 48 hours")),
			]
			self.hourly_choice = gen_helper.addLabeledControl(
				_("&Hourly forecast horizon:"),
				wx.Choice,
				choices=[lbl for _, lbl in self._hourly_choices],
			)
			self._select_key(self.hourly_choice, self._hourly_choices, self._store.hourly_hours)

			self._verbosity_choices = [
				("brief", _("Brief (condition, temperature, feels like, wind)")),
				("detailed", _("Detailed (all atmospheric parameters)")),
			]
			self.verbosity_choice = gen_helper.addLabeledControl(
				_("&Quick speech verbosity:"),
				wx.Choice,
				choices=[lbl for _, lbl in self._verbosity_choices],
			)
			self._select_key(self.verbosity_choice, self._verbosity_choices, self._store.speech_verbosity)

			self.wait_tones_chk = gen_helper.addItem(
				wx.CheckBox(tab_gen, label=_("Play &waiting audio tones while fetching weather data"))
			)
			self.wait_tones_chk.SetValue(self._store.play_wait_tones)
			_finalize_tab(tab_gen, gen_helper)

			# ==========================================================
			# Tab 2: Sounds, Music & Voice Narrator
			# ==========================================================
			tab_audio, aud_helper = _make_tab(_("Sounds, Music & Narrator"))

			snd_box = wx.StaticBox(tab_audio, label=_("Weather Sound Effects"))
			snd_group = guiHelper.BoxSizerHelper(tab_audio, sizer=wx.StaticBoxSizer(snd_box, wx.VERTICAL))
			self.weather_sounds_chk = snd_group.addItem(
				wx.CheckBox(
					tab_audio,
					label=_("Enable &weather sound effects when announcing or opening reports"),
				)
			)
			self.weather_sounds_chk.SetValue(self._store.weather_sounds_enabled)

			self._sound_vol_choices = [
				("low", _("Low")),
				("medium", _("Medium")),
				("high", _("High")),
			]
			self.sound_vol_choice = snd_group.addLabeledControl(
				_("Weather sound effects &volume:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._sound_vol_choices],
			)
			self._select_key(self.sound_vol_choice, self._sound_vol_choices, self._store.weather_sound_volume)

			self._sound_dur_choices = [
				("short", _("Short (3 seconds)")),
				("medium", _("Medium (6 seconds)")),
				("long", _("Long (8 seconds)")),
			]
			self.sound_dur_choice = snd_group.addLabeledControl(
				_("Weather sound &duration:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._sound_dur_choices],
			)
			self._select_key(self.sound_dur_choice, self._sound_dur_choices, self._store.weather_sound_duration)

			self.wind_thresh_spin = snd_group.addLabeledControl(
				_("Wind speed &threshold for wind sound (km/h):"),
				wx.SpinCtrl,
				min=10,
				max=150,
				initial=self._store.wind_sound_threshold_kmh,
			)

			self._preview_sounds = [
				("sunny", _("Sunny (Day)")),
				("clear_night", _("Clear Night")),
				("cloudy", _("Cloudy")),
				("fog", _("Foggy")),
				("rain", _("Rain")),
				("heavy_rain", _("Heavy Rain")),
				("thunderstorm", _("Thunderstorm")),
				("snow", _("Snow")),
				("windy", _("Windy")),
				("dust", _("Dust / Sandstorm")),
				("marine", _("Marine / Ocean Waves")),
				("astronomy", _("Astronomy & Night Sky")),
				("eclipse", _("Solar / Lunar Eclipse Alert")),
				("historical", _("Historical Weather Archive")),
				("alert", _("Severe Weather Alert Tone")),
			]
			preview_row = wx.BoxSizer(wx.HORIZONTAL)
			preview_lbl = wx.StaticText(tab_audio, label=_("Sample weather &sound:"))
			self.preview_sound_choice = wx.Choice(
				tab_audio,
				choices=[lbl for _k, lbl in self._preview_sounds],
			)
			self.preview_sound_choice.SetSelection(4)
			self.test_sound_btn = wx.Button(tab_audio, label=_("Test &Sound"))
			self.stop_sound_btn = wx.Button(tab_audio, label=_("St&op Sound"))
			preview_row.Add(preview_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
			preview_row.Add(self.preview_sound_choice, 1, wx.RIGHT, 6)
			preview_row.Add(self.test_sound_btn, 0, wx.RIGHT, 6)
			preview_row.Add(self.stop_sound_btn, 0)
			snd_group.addItem(preview_row, flag=wx.EXPAND)
			self.test_sound_btn.Bind(wx.EVT_BUTTON, self._on_test_sound)
			self.stop_sound_btn.Bind(wx.EVT_BUTTON, self._on_stop_sound)
			aud_helper.addItem(snd_group)

			narrator_box = wx.StaticBox(tab_audio, label=_("Human Neural Voice Weather Narrator"))
			narrator_group = guiHelper.BoxSizerHelper(tab_audio, sizer=wx.StaticBoxSizer(narrator_box, wx.VERTICAL))

			self.narrator_enabled_chk = narrator_group.addItem(
				wx.CheckBox(
					tab_audio,
					label=_("Enable &human neural voice weather narrator (online)"),
				)
			)
			self.narrator_enabled_chk.SetValue(self._store.narrator_enabled)

			self._provider_choices = [
				("edge", _("Edge neural - free")),
				("gemini", _("Gemini TTS - cheap, needs an API key")),
				("elevenlabs", _("ElevenLabs - best quality, most expensive, needs an API key")),
			]
			self._key_buffer = {
				"gemini": self._store.gemini_api_key,
				"elevenlabs": self._store.elevenlabs_api_key,
			}
			self._edge_ar_voices = [
				("ar-SA-HamedNeural", _("Hamed - Standard Arabic Male (ar-SA-HamedNeural)")),
				("ar-SA-ZariyahNeural", _("Zariyah - Standard Arabic Female (ar-SA-ZariyahNeural)")),
				("ar-EG-ShakirNeural", _("Shakir - Egyptian Arabic Male (ar-EG-ShakirNeural)")),
				("ar-EG-SalmaNeural", _("Salma - Egyptian Arabic Female (ar-EG-SalmaNeural)")),
			]
			self._edge_en_voices = [
				("en-US-AndrewNeural", _("Andrew - US English Male (en-US-AndrewNeural)")),
				("en-US-AvaNeural", _("Ava - US English Female (en-US-AvaNeural)")),
				("en-GB-RyanNeural", _("Ryan - British English Male (en-GB-RyanNeural)")),
				("en-GB-SoniaNeural", _("Sonia - British English Female (en-GB-SoniaNeural)")),
			]
			self._gemini_voices = [(v_id, _(v_lbl)) for v_id, v_lbl in GEMINI_PREBUILT_VOICES]
			self._eleven_loaded_voices: List[Tuple[str, str]] = []
			self._voice_ar_buffer = {
				"edge": self._store.narrator_voice_ar,
				"gemini": self._store.gemini_voice_ar,
			}
			self._voice_en_buffer = {
				"edge": self._store.narrator_voice_en,
				"gemini": self._store.gemini_voice_en,
			}
			self._updating_provider_widgets = False

			self.narrator_provider_choice = narrator_group.addLabeledControl(
				_("Speech &provider:"),
				wx.Choice,
				choices=[self._provider_label(key, label) for key, label in self._provider_choices],
			)
			self._select_key(
				self.narrator_provider_choice,
				self._provider_choices,
				self._store.narrator_provider,
			)
			self._key_provider = self._selected_provider_id()
			self.narrator_provider_choice.Bind(wx.EVT_CHOICE, self._on_provider_changed)

			self.gemini_key_ctrl = narrator_group.addLabeledControl(
				_("API &key for the selected provider (stored on this computer only, encrypted for your Windows user):"),
				wx.TextCtrl,
				style=wx.TE_PASSWORD,
			)
			self.gemini_key_ctrl.SetValue(self._key_buffer.get(self._key_provider, ""))
			self.gemini_key_ctrl.Bind(wx.EVT_TEXT, self._on_key_text_changed)
			self.gemini_key_ctrl.Bind(wx.EVT_KILL_FOCUS, self._on_key_focus_lost)

			self._gemini_model_choices = [
				("gemini-3.8-flash-tts", _("Gemini 3.8 Flash TTS (high expressive quality)")),
				("gemini-3.8-flash-lite-tts", _("Gemini 3.8 Flash-Lite TTS (faster and lower cost)")),
			]
			self.gemini_model_choice = narrator_group.addLabeledControl(
				_("Gemini TTS &model:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._gemini_model_choices],
			)
			self._select_key(self.gemini_model_choice, self._gemini_model_choices, self._store.gemini_model)

			self._style_choices = [
				("neutral", _("Neutral")),
				("broadcast", _("Broadcast anchor (recommended)")),
				("energetic", _("Energetic radio presenter")),
				("calm", _("Calm evening bulletin")),
			]
			self.gemini_style_choice = narrator_group.addLabeledControl(
				_("Gemini voice &style:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._style_choices],
			)
			self._select_key(self.gemini_style_choice, self._style_choices, self._store.gemini_style)

			self._eleven_model_choices = [
				("eleven_multilingual_v2", _("Eleven Multilingual v2 (best Arabic and English quality)")),
				("eleven_flash_v2_5", _("Eleven Flash v2.5 (ultra-low latency)")),
			]
			self.eleven_model_choice = narrator_group.addLabeledControl(
				_("ElevenLabs TTS mo&del:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._eleven_model_choices],
			)
			self._select_key(self.eleven_model_choice, self._eleven_model_choices, self._store.elevenlabs_model)

			self.eleven_voice_ctrl = narrator_group.addLabeledControl(
				_("ElevenLabs &voice ID (copy it from your ElevenLabs account):"),
				wx.TextCtrl,
			)
			self.eleven_voice_ctrl.SetValue(self._store.elevenlabs_voice_id)
			self.eleven_voice_ctrl.Bind(wx.EVT_TEXT, self._on_eleven_voice_text_changed)

			eleven_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.load_eleven_voices_btn = eleven_btns.addButton(
				tab_audio,
				label=_("Load &ElevenLabs Account Voices"),
			)
			narrator_group.addItem(eleven_btns)
			self.load_eleven_voices_btn.Bind(wx.EVT_BUTTON, self._on_load_eleven_voices)

			self.provider_note = narrator_group.addItem(wx.StaticText(tab_audio, label=""))

			self._ar_voice_choices: List[Tuple[str, str]] = []
			self._en_voice_choices: List[Tuple[str, str]] = []
			self.narrator_ar_choice = narrator_group.addLabeledControl(
				_("&Arabic narrator voice:"),
				wx.Choice,
				choices=[],
			)
			self.narrator_en_choice = narrator_group.addLabeledControl(
				_("&English narrator voice:"),
				wx.Choice,
				choices=[],
			)
			self.narrator_ar_choice.Bind(wx.EVT_CHOICE, self._on_voice_choice_changed)
			self.narrator_en_choice.Bind(wx.EVT_CHOICE, self._on_voice_choice_changed)

			self._broadcast_style_choices = [
				("single", _("Single Announcer (Classic Broadcast)")),
				("dialogue", _("Two-Host Radio Dialogue (Host + Meteorologist)")),
			]
			self.broadcast_style_choice = narrator_group.addLabeledControl(
				_("&Broadcast presentation style:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._broadcast_style_choices],
			)
			self._select_key(
				self.broadcast_style_choice,
				self._broadcast_style_choices,
				self._store.broadcast_style,
			)

			self._analyst_ar_choices = [
				("ar-SA-ZariyahNeural", "ar-SA-ZariyahNeural (Arabic Female)"),
				("ar-SA-HamedNeural", "ar-SA-HamedNeural (Arabic Male)"),
				("ar-EG-SalmaNeural", "ar-EG-SalmaNeural (Egyptian Female)"),
				("ar-EG-ShakirNeural", "ar-EG-ShakirNeural (Egyptian Male)"),
			]
			self.analyst_ar_choice = narrator_group.addLabeledControl(
				_("Dialogue meteorologist voice (&Arabic):"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._analyst_ar_choices],
			)
			self._select_key(
				self.analyst_ar_choice,
				self._analyst_ar_choices,
				self._store.dialogue_analyst_voice_ar,
			)

			self._analyst_en_choices = [
				("en-US-AvaNeural", "en-US-AvaNeural (US Female)"),
				("en-US-AndrewNeural", "en-US-AndrewNeural (US Male)"),
				("en-GB-SoniaNeural", "en-GB-SoniaNeural (UK Female)"),
				("en-GB-RyanNeural", "en-GB-RyanNeural (UK Male)"),
			]
			self.analyst_en_choice = narrator_group.addLabeledControl(
				_("Dialogue meteorologist voice (&English):"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._analyst_en_choices],
			)
			self._select_key(
				self.analyst_en_choice,
				self._analyst_en_choices,
				self._store.dialogue_analyst_voice_en,
			)

			self.on_this_day_bulletin_chk = narrator_group.addItem(
				wx.CheckBox(
					tab_audio,
					label=_("Include 'On This Day' historical comparison in &bulletins & morning briefing"),
				)
			)
			self.on_this_day_bulletin_chk.SetValue(self._store.include_on_this_day_in_bulletin)

			self.narrator_rate_spin = narrator_group.addLabeledControl(
				_("Narrator reading &speed (-20% to +40%):"),
				wx.SpinCtrl,
				min=-20,
				max=40,
				initial=self._store.narrator_rate_pct,
			)

			self.narrator_vol_spin = narrator_group.addLabeledControl(
				_("Narrator voice &volume (10% to 100%):"),
				wx.SpinCtrl,
				min=10,
				max=100,
				initial=self._store.narrator_volume_pct,
			)

			self._ambience_choices = [
				("none", _("No background sound")),
				("intro", _("Short radio intro only (3 seconds)")),
				("bed", _("Continuous soft background (15%)")),
			]
			self.narrator_amb_choice = narrator_group.addLabeledControl(
				_("Broadcast &background ambience with narrator:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._ambience_choices],
			)
			self._select_key(
				self.narrator_amb_choice,
				self._ambience_choices,
				self._store.narrator_ambience_mode,
			)

			narrator_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.test_narrator_btn = narrator_btns.addButton(tab_audio, label=_("Test &Narrator Voice"))
			self.stop_narrator_btn = narrator_btns.addButton(tab_audio, label=_("Stop Na&rrator"))
			narrator_group.addItem(narrator_btns)
			self.test_narrator_btn.Bind(wx.EVT_BUTTON, self._on_test_narrator_voice)
			self.stop_narrator_btn.Bind(wx.EVT_BUTTON, self._on_stop_narrator_voice)
			aud_helper.addItem(narrator_group)

			music_box = wx.StaticBox(tab_audio, label=_("Broadcast Bulletin Background Music"))
			music_group = guiHelper.BoxSizerHelper(tab_audio, sizer=wx.StaticBoxSizer(music_box, wx.VERTICAL))

			self._music_mode_choices = [
				("smart", _("Smart Auto-Select (News or Calm normally, Severe on weather alerts)")),
				("news", _("News Studio (official broadcast theme)")),
				("calm", _("Calm / Morning (gentle atmospheric bed)")),
				("severe", _("Severe Weather Alert (dramatic warning bed)")),
				("off", _("No music (narrator voice only)")),
			]
			self.music_mode_choice = music_group.addLabeledControl(
				_("Extended bulletin &music mode:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._music_mode_choices],
			)
			self._select_key(self.music_mode_choice, self._music_mode_choices, self._store.music_mode)
			self.music_mode_choice.Bind(wx.EVT_CHOICE, self._on_music_mode_changed)

			self._discovered_music: List[MusicTrack] = discover_music_tracks()
			self._music_track_choices: List[Tuple[str, str]] = (
				[(t.track_id, t.display_name) for t in self._discovered_music]
				if self._discovered_music
				else [("", _("No music tracks found in sounds/music"))]
			)
			self._music_path_by_id = {t.track_id: t.filepath for t in self._discovered_music}

			news_resolved = resolve_track_for_preset(
				self._store.music_track_news, DEFAULT_NEWS_TRACK, self._discovered_music
			)
			calm_resolved = resolve_track_for_preset(
				self._store.music_track_calm, DEFAULT_CALM_TRACK, self._discovered_music
			)
			severe_resolved = resolve_track_for_preset(
				self._store.music_track_severe, DEFAULT_SEVERE_TRACK, self._discovered_music
			)

			self.music_news_choice = music_group.addLabeledControl(
				_("Track for &News Studio mode:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._music_track_choices],
			)
			self._select_key(
				self.music_news_choice,
				self._music_track_choices,
				news_resolved.track_id if news_resolved else self._store.music_track_news,
			)
			self.music_news_choice.Bind(wx.EVT_CHOICE, self._on_preset_track_selected)

			self.music_calm_choice = music_group.addLabeledControl(
				_("Track for &Calm / Morning mode:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._music_track_choices],
			)
			self._select_key(
				self.music_calm_choice,
				self._music_track_choices,
				calm_resolved.track_id if calm_resolved else self._store.music_track_calm,
			)
			self.music_calm_choice.Bind(wx.EVT_CHOICE, self._on_preset_track_selected)

			self.music_severe_choice = music_group.addLabeledControl(
				_("Track for Se&vere Weather Alert mode:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._music_track_choices],
			)
			self._select_key(
				self.music_severe_choice,
				self._music_track_choices,
				severe_resolved.track_id if severe_resolved else self._store.music_track_severe,
			)
			self.music_severe_choice.Bind(wx.EVT_CHOICE, self._on_preset_track_selected)

			self.music_intro_vol_spin = music_group.addLabeledControl(
				_("Music intro / outro &volume (15% to 90%):"),
				wx.SpinCtrl,
				min=15,
				max=90,
				initial=self._store.music_intro_volume_pct,
			)

			self.music_duck_vol_spin = music_group.addLabeledControl(
				_("Auto-&ducking music volume during speech (3% to 40%):"),
				wx.SpinCtrl,
				min=3,
				max=40,
				initial=self._store.music_duck_volume_pct,
			)

			self.music_intro_outro_chk = music_group.addItem(
				wx.CheckBox(
					tab_audio,
					label=_("Enable broadcast music &intro (3s) and outro swell/fade"),
				)
			)
			self.music_intro_outro_chk.SetValue(self._store.music_intro_outro_enabled)

			self.music_weather_intro_chk = music_group.addItem(
				wx.CheckBox(
					tab_audio,
					label=_("Include short weather atmosphere sound in music bulletin intro"),
				)
			)
			self.music_weather_intro_chk.SetValue(self._store.music_weather_intro_enabled)

			self.music_preview_choice = music_group.addLabeledControl(
				_("Music track to &preview:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._music_track_choices],
			)
			self._select_key(
				self.music_preview_choice,
				self._music_track_choices,
				news_resolved.track_id if news_resolved else "",
			)

			music_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.preview_music_btn = music_btns.addButton(tab_audio, label=_("Pre&view Music Track"))
			self.stop_music_btn = music_btns.addButton(tab_audio, label=_("Stop Music Previe&w"))
			music_group.addItem(music_btns)
			self.preview_music_btn.Bind(wx.EVT_BUTTON, self._on_preview_music_track)
			self.stop_music_btn.Bind(wx.EVT_BUTTON, self._on_stop_music_preview)
			aud_helper.addItem(music_group)

			# Downloadable Audio Packs Manager (SFX + Music stored in persistent config dir)
			packs_box = wx.StaticBox(tab_audio, label=_("Downloadable Audio Packs (SFX && Background Music)"))
			packs_group = guiHelper.BoxSizerHelper(tab_audio, sizer=wx.StaticBoxSizer(packs_box, wx.VERTICAL))
			self.audio_packs_status_lbl = packs_group.addItem(
				wx.StaticText(tab_audio, label="")
			)
			packs_btns_row1 = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.dl_sfx_pack_btn = packs_btns_row1.addButton(tab_audio, label=_("Download &Sound Effects Pack"))
			self.dl_music_pack_btn = packs_btns_row1.addButton(tab_audio, label=_("Download Background &Music Pack"))
			packs_group.addItem(packs_btns_row1)

			packs_btns_row2 = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.dl_all_packs_btn = packs_btns_row2.addButton(tab_audio, label=_("Download &All Audio Packs"))
			self.rm_packs_btn = packs_btns_row2.addButton(tab_audio, label=_("R&emove Installed Audio Packs"))
			packs_group.addItem(packs_btns_row2)

			self.dl_sfx_pack_btn.Bind(wx.EVT_BUTTON, lambda _e: self._start_audio_packs_download(["sfx"]))
			self.dl_music_pack_btn.Bind(wx.EVT_BUTTON, lambda _e: self._start_audio_packs_download(["music"]))
			self.dl_all_packs_btn.Bind(wx.EVT_BUTTON, lambda _e: self._start_audio_packs_download(["sfx", "music"]))
			self.rm_packs_btn.Bind(wx.EVT_BUTTON, self._on_remove_audio_packs)
			self._refresh_audio_packs_status()
			aud_helper.addItem(packs_group)

			_finalize_tab(tab_audio, aud_helper)

			# ==========================================================
			# Tab 3: Alerts & Morning Briefing
			# ==========================================================
			tab_alerts, al_helper = _make_tab(_("Alerts & Morning Briefing"))

			alerts_box = wx.StaticBox(tab_alerts, label=_("Background Severe Weather Alerts"))
			alerts_group = guiHelper.BoxSizerHelper(tab_alerts, sizer=wx.StaticBoxSizer(alerts_box, wx.VERTICAL))

			self.alerts_enabled_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Enable &background severe weather and dust alerts"),
				)
			)
			self.alerts_enabled_chk.SetValue(self._store.alerts_enabled)

			self._alert_interval_choices = [
				(30, _("Every 30 minutes")),
				(60, _("Every hour")),
				(120, _("Every 2 hours")),
				(180, _("Every 3 hours")),
			]
			self.alert_interval_choice = alerts_group.addLabeledControl(
				_("Alert check &interval:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._alert_interval_choices],
			)
			self._select_key(
				self.alert_interval_choice,
				self._alert_interval_choices,
				self._store.alert_interval_minutes,
			)

			self._alert_scope_choices = [
				("active", _("Active location only")),
				("all", _("All saved locations")),
			]
			self.alert_scope_choice = alerts_group.addLabeledControl(
				_("Alert monitoring &scope:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._alert_scope_choices],
			)
			self._select_key(self.alert_scope_choice, self._alert_scope_choices, self._store.alert_scope)

			self.eclipse_alerts_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_(
						"Enable astronomical alerts 48 hours before a solar or lunar &eclipse visible in your area"
					),
				)
			)
			self.eclipse_alerts_chk.SetValue(self._store.eclipse_alerts_enabled)

			self.space_weather_alerts_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_(
						"Enable geomagnetic space weather &storm alerts (Kp >= 5 or G2+)"
					),
				)
			)
			self.space_weather_alerts_chk.SetValue(self._store.space_weather_alerts_enabled)

			self.auto_detect_startup_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_(
						"Auto-detect my precise location on NVDA startup (opt-in)"
					),
				)
			)
			self.auto_detect_startup_chk.SetValue(self._store.auto_detect_location_on_startup)

			self.disaster_alerts_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_(
						"Enable regional natural disaster & global Red Alert notifications (NASA EONET / GDACS)"
					),
				)
			)
			self.disaster_alerts_chk.SetValue(self._store.disaster_alerts_enabled)

			self.auto_select_model_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_(
						"Automatically select the most accurate global model for my city after 5+ verified days"
					),
				)
			)
			self.auto_select_model_chk.SetValue(self._store.auto_select_accurate_model)

			self._prayer_method_choices = [
				("egypt", _("Egyptian General Authority of Survey (19.5° / 17.5°)")),
				("umm_al_qura", _("Umm al-Qura University, Makkah (18.5° / 90 min)")),
				("mwl", _("Muslim World League (18° / 17°)")),
				("isna", _("ISNA — North America (15° / 15°)")),
			]
			self.prayer_method_choice = alerts_group.addLabeledControl(
				_("Prayer times calculation &authority:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._prayer_method_choices],
			)
			self._select_key(self.prayer_method_choice, self._prayer_method_choices, self._store.prayer_method)

			self._prayer_madhhab_choices = [
				("standard", _("Standard (Shafi'i / Maliki / Hanbali)")),
				("hanafi", _("Hanafi")),
			]
			self.prayer_madhhab_choice = alerts_group.addLabeledControl(
				_("Asr juristic &method:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._prayer_madhhab_choices],
			)
			self._select_key(
				self.prayer_madhhab_choice, self._prayer_madhhab_choices, self._store.prayer_asr_madhhab
			)

			self._speech_preset_choices = [
				("ultra_brief", _("Ultra-brief")),
				("balanced", _("Balanced (Default)")),
				("detailed", _("Detailed")),
				("meteorological", _("Meteorological")),
				("custom", _("Custom template")),
			]
			self.speech_preset_choice = alerts_group.addLabeledControl(
				_("Quick speech &template preset:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._speech_preset_choices],
			)
			self._select_key(
				self.speech_preset_choice, self._speech_preset_choices, self._store.speech_template_preset
			)

			self.custom_speech_ctrl = alerts_group.addLabeledControl(
				_("Custom speech template ({city}, {condition}, {temp}, {feels_like}, {humidity}, {wind}, {pressure}, {dust}, {model}):"),
				wx.TextCtrl,
			)
			self.custom_speech_ctrl.SetValue(self._store.custom_speech_template)

			self.braille_compact_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Send compact short summary to &Braille display"),
				)
			)
			self.braille_compact_chk.SetValue(self._store.braille_compact_mode)

			self.prayer_alerts_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Enable audio alert at the five daily &prayer times"),
				)
			)
			self.prayer_alerts_chk.SetValue(self._store.prayer_alerts_enabled)

			self._prayer_lead_choices = [
				("0", _("At exact prayer time (0 min)")),
				("5", _("5 minutes before prayer")),
				("10", _("10 minutes before prayer")),
			]
			self.prayer_lead_choice = alerts_group.addLabeledControl(
				_("Prayer alert lead &time:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._prayer_lead_choices],
			)
			self._select_key(
				self.prayer_lead_choice,
				self._prayer_lead_choices,
				str(self._store.prayer_alert_lead_minutes),
			)

			self.twilight_alerts_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Enable audio alert at astronomical &twilight (dawn/dusk)"),
				)
			)
			self.twilight_alerts_chk.SetValue(self._store.twilight_alerts_enabled)

			self.quiet_hours_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Enable &Quiet Hours (Do Not Disturb) for background alerts"),
				)
			)
			self.quiet_hours_chk.SetValue(self._store.quiet_hours_enabled)

			self.quiet_start_ctrl = alerts_group.addLabeledControl(
				_("Quiet Hours &start time (HH:MM, e.g. 23:00):"),
				wx.TextCtrl,
			)
			self.quiet_start_ctrl.SetValue(self._store.quiet_hours_start)

			self.quiet_end_ctrl = alerts_group.addLabeledControl(
				_("Quiet Hours &end time (HH:MM, e.g. 07:00):"),
				wx.TextCtrl,
			)
			self.quiet_end_ctrl.SetValue(self._store.quiet_hours_end)

			self.quiet_allow_critical_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Allow &critical emergencies (strong earthquakes, tsunami, Red Alerts) to bypass Quiet Hours"),
				)
			)
			self.quiet_allow_critical_chk.SetValue(self._store.quiet_hours_allow_critical)

			self.quiet_mute_prayer_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Also &mute daily prayer alerts during Quiet Hours"),
				)
			)
			self.quiet_mute_prayer_chk.SetValue(self._store.quiet_hours_mute_prayer)

			self.podcast_enabled_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Enable daily scheduled personal weather &podcast (MP3)"),
				)
			)
			self.podcast_enabled_chk.SetValue(self._store.podcast_enabled)

			self.podcast_time_ctrl = alerts_group.addLabeledControl(
				_("Daily podcast generation time (HH:MM):"),
				wx.TextCtrl,
			)
			self.podcast_time_ctrl.SetValue(self._store.podcast_time_hm)

			self.podcast_dir_ctrl = alerts_group.addLabeledControl(
				_("Podcast output folder (blank = Documents\\GlobalWeatherPodcasts):"),
				wx.TextCtrl,
			)
			self.podcast_dir_ctrl.SetValue(self._store.podcast_output_dir)

			self.podcast_browse_btn = alerts_group.addItem(
				wx.Button(tab_alerts, label=_("Browse Podcast &Folder..."))
			)
			self.podcast_browse_btn.Bind(wx.EVT_BUTTON, self._on_browse_podcast_folder)

			self.podcast_music_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Include background music in weather podcast (requires ffmpeg)"),
				)
			)
			self.podcast_music_chk.SetValue(self._store.podcast_include_music)

			self.podcast_max_spin = alerts_group.addLabeledControl(
				_("Maximum saved podcast episodes (auto-prune oldest):"),
				wx.SpinCtrl,
				min=1,
				max=60,
				initial=self._store.podcast_max_episodes,
			)

			self.podcast_notify_chk = alerts_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Announce when today's weather podcast episode is ready"),
				)
			)
			self.podcast_notify_chk.SetValue(self._store.podcast_notify_on_ready)

			self.test_alert_btn = alerts_group.addItem(
				wx.Button(tab_alerts, label=_("Test &Alert Sound"))
			)
			self.test_alert_btn.Bind(wx.EVT_BUTTON, self._on_test_alert_sound)
			al_helper.addItem(alerts_group)

			morn_box = wx.StaticBox(tab_alerts, label=_("Automatic Morning Weather Briefing"))
			morn_group = guiHelper.BoxSizerHelper(tab_alerts, sizer=wx.StaticBoxSizer(morn_box, wx.VERTICAL))

			self.morning_enabled_chk = morn_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Enable automatic &morning weather briefing once per day on NVDA startup"),
				)
			)
			self.morning_enabled_chk.SetValue(self._store.morning_briefing_enabled)

			self.morning_start_spin = morn_group.addLabeledControl(
				_("Morning window &start hour (0 to 23):"),
				wx.SpinCtrl,
				min=0,
				max=23,
				initial=self._store.morning_start_hour,
			)
			self.morning_end_spin = morn_group.addLabeledControl(
				_("Morning window &end hour (1 to 24):"),
				wx.SpinCtrl,
				min=1,
				max=24,
				initial=self._store.morning_end_hour,
			)

			self._morning_delivery_choices = [
				("narrator_music", _("Human voice narrator with gentle morning music")),
				("narrator", _("Human voice narrator without background music")),
				("nvda", _("Quick speech via NVDA screen reader")),
			]
			self.morning_delivery_choice = morn_group.addLabeledControl(
				_("Morning briefing &delivery style:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._morning_delivery_choices],
			)
			self._select_key(
				self.morning_delivery_choice,
				self._morning_delivery_choices,
				self._store.morning_delivery_mode,
			)

			morn_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.test_morning_btn = morn_btns.addButton(tab_alerts, label=_("&Test Morning Briefing Now"))
			self.stop_morning_btn = morn_btns.addButton(tab_alerts, label=_("St&op Briefing"))
			morn_group.addItem(morn_btns)
			self.test_morning_btn.Bind(wx.EVT_BUTTON, self._on_test_morning_briefing)
			self.stop_morning_btn.Bind(wx.EVT_BUTTON, self._on_stop_narrator_voice)
			al_helper.addItem(morn_group)

			act_box = wx.StaticBox(tab_alerts, label=_("Daily Activity Indexes (NVDA+W then J)"))
			act_group = guiHelper.BoxSizerHelper(tab_alerts, sizer=wx.StaticBoxSizer(act_box, wx.VERTICAL))
			self._activity_index_choices = [
				("driving", _("Driving & Road Travel Index")),
				("respiratory", _("Allergy & Respiratory Comfort Index")),
				("outdoor", _("Outdoor & Sports Comfort Index")),
			]
			self.activity_indexes_list = act_group.addLabeledControl(
				_("Activity indexes included in summaries:"),
				CustomCheckListBox,
				choices=[lbl for _k, lbl in self._activity_index_choices],
			)
			selected_act = set(self._store.activity_indexes_in_reports)
			self.activity_indexes_list.SetCheckedItems(
				[i for i, (k, _lbl) in enumerate(self._activity_index_choices) if k in selected_act]
			)
			self.activity_in_morning_chk = act_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Include selected activity indexes in automatic &morning briefing"),
				)
			)
			self.activity_in_morning_chk.SetValue(self._store.include_activity_in_morning)
			self.activity_in_detailed_chk = act_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Include selected activity indexes in &detailed forecast reports"),
				)
			)
			self.activity_in_detailed_chk.SetValue(self._store.include_activity_in_detailed)
			al_helper.addItem(act_group)

			eq_box = wx.StaticBox(tab_alerts, label=_("Earthquake Monitoring & Alerts (NVDA+W then Shift+E)"))
			eq_group = guiHelper.BoxSizerHelper(tab_alerts, sizer=wx.StaticBoxSizer(eq_box, wx.VERTICAL))
			self._eq_source_choices = [
				("both", _("USGS Global + EMSC Euro-Mediterranean combined (Recommended)")),
				("usgs", _("USGS Earthquake API only (Global)")),
				("emsc", _("EMSC SeismicPortal only (Middle East, Mediterranean & Europe)")),
			]
			self.eq_source_choice = eq_group.addLabeledControl(
				_("Earthquake data &source:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._eq_source_choices],
			)
			self._select_key(self.eq_source_choice, self._eq_source_choices, self._store.earthquake_source)

			self.eq_radius_spin = eq_group.addLabeledControl(
				_("Nearby earthquake monitoring &radius (km, 50 to 2000):"),
				wx.SpinCtrl,
				min=50,
				max=2000,
				initial=self._store.earthquake_radius_km,
			)

			self.eq_nearby_alerts_chk = eq_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Alert on new &nearby earthquakes exceeding magnitude threshold"),
				)
			)
			self.eq_nearby_alerts_chk.SetValue(self._store.earthquake_nearby_alerts_enabled)

			self._eq_mag_choices = [
				("2.5", _("M 2.5+ (Very sensitive — light tremors)")),
				("3.0", _("M 3.0+ (Light earthquakes)")),
				("3.5", _("M 3.5+ (Default — widely felt locally)")),
				("4.0", _("M 4.0+ (Moderate earthquakes)")),
				("4.5", _("M 4.5+ (Significant tremors)")),
				("5.0", _("M 5.0+ (Strong earthquakes)")),
				("5.5", _("M 5.5+ (Major earthquakes)")),
			]
			self.eq_min_mag_choice = eq_group.addLabeledControl(
				_("Minimum &magnitude for nearby alerts:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._eq_mag_choices],
			)
			self._select_key(
				self.eq_min_mag_choice,
				self._eq_mag_choices,
				f"{self._store.earthquake_min_alert_mag:.1f}",
			)

			self.eq_global_alerts_chk = eq_group.addItem(
				wx.CheckBox(
					tab_alerts,
					label=_("Alert on major global earthquakes (M 6.5+) and &tsunami alerts"),
				)
			)
			self.eq_global_alerts_chk.SetValue(self._store.earthquake_global_alerts_enabled)
			al_helper.addItem(eq_group)
			_finalize_tab(tab_alerts, al_helper)

			# ==========================================================
			# Tab 4: Gemini AI Analyst
			# ==========================================================
			tab_ai, ai_helper = _make_tab(_("Gemini AI"))

			ai_box = wx.StaticBox(tab_ai, label=_("Gemini Smart Meteorological Analyst & Weather Q&A"))
			ai_group = guiHelper.BoxSizerHelper(tab_ai, sizer=wx.StaticBoxSizer(ai_box, wx.VERTICAL))

			self.ai_analyst_chk = ai_group.addItem(
				wx.CheckBox(
					tab_ai,
					label=_(
						"Enable smart journalistic &bulletin writing & scientific model-divergence explanation via Gemini"
					),
				)
			)
			self.ai_analyst_chk.SetValue(self._store.ai_analyst_enabled)

			self._ai_model_choices = [
				(m_id, _(lbl)) for m_id, lbl in VALID_ANALYST_MODELS
			]
			self.ai_model_choice = ai_group.addLabeledControl(
				_("Gemini analyst text &model:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._ai_model_choices],
			)
			self._select_key(self.ai_model_choice, self._ai_model_choices, self._store.ai_analyst_model)

			self.ai_tab_gemini_key_ctrl = ai_group.addLabeledControl(
				_("Shared &Gemini API key (used for Gemini Analyst, Weather Q&A, and Gemini TTS):"),
				wx.TextCtrl,
				style=wx.TE_PASSWORD,
			)
			self.ai_tab_gemini_key_ctrl.SetValue(self._key_buffer.get("gemini", ""))
			self.ai_tab_gemini_key_ctrl.Bind(wx.EVT_TEXT, self._on_ai_tab_gemini_key_changed)

			ai_note = wx.StaticText(
				tab_ai,
				label=_(
					"Strict grounding is enforced: Gemini uses only real fetched Open-Meteo numbers, and falls back automatically to the built-in local bulletin engine if offline or unavailable."
				),
			)
			ai_group.addItem(ai_note)
			ai_helper.addItem(ai_group)
			_finalize_tab(tab_ai, ai_helper)

			# ==========================================================
			# Tab 5: Weather Models & Advanced Meteorology
			# ==========================================================
			tab_adv, adv_helper = _make_tab(_("Advanced Models"))

			self._model_ids = [m_id for m_id, _ in WEATHER_MODELS]
			model_labels = [get_model_label(m_id) for m_id in self._model_ids]

			self.default_model_choice = adv_helper.addLabeledControl(
				_("&Default global weather model:"),
				wx.Choice,
				choices=model_labels,
			)
			def_model = self._store.default_model
			self.default_model_choice.SetSelection(
				self._model_ids.index(def_model) if def_model in self._model_ids else 0
			)

			self.comp_models_list = adv_helper.addLabeledControl(
				_("Models participating in &comparison mode (check at least 2):"),
				CustomCheckListBox,
				choices=model_labels,
			)
			selected_comp = set(self._store.comparison_models)
			checked_indices = [i for i, mid in enumerate(self._model_ids) if mid in selected_comp]
			self.comp_models_list.SetCheckedItems(checked_indices)

			self._ensemble_choices = [
				("auto", _("Automatic (match active global model or ECMWF 51-member)")),
				*[(m_id, _(lbl_en)) for m_id, lbl_en, _lbl_ar in ENSEMBLE_MODELS],
			]
			self.ensemble_model_choice = adv_helper.addLabeledControl(
				_("14-day probabilistic &ensemble system (NVDA+W then N):"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._ensemble_choices],
			)
			self._select_key(self.ensemble_model_choice, self._ensemble_choices, self._store.ensemble_model)

			self.run_diff_bulletin_chk = adv_helper.addItem(
				wx.CheckBox(
					tab_adv,
					label=_("Include latest model &run-to-run changes paragraph in broadcast bulletins"),
				)
			)
			self.run_diff_bulletin_chk.SetValue(self._store.include_run_diff_in_bulletin)

			self._sonif_speed_choices = [
				("fast", _("Fast (~3 seconds)")),
				("medium", _("Medium (~4 seconds)")),
			]
			self.sonif_speed_choice = adv_helper.addLabeledControl(
				_("Audio so&nification curve speed:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._sonif_speed_choices],
			)
			self._select_key(self.sonif_speed_choice, self._sonif_speed_choices, self._store.sonification_speed)

			self.radar_radius_spin = adv_helper.addLabeledControl(
				_("Directional weather radar scan &radius (km, 20 to 80):"),
				wx.SpinCtrl,
				min=20,
				max=80,
				initial=self._store.radar_radius_km,
			)
			_finalize_tab(tab_adv, adv_helper)

			# ==========================================================
			# Tab 6: Backup & Updates
			# ==========================================================
			tab_upd, upd_helper = _make_tab(_("Backup & Updates"))

			bkp_box = wx.StaticBox(tab_upd, label=_("Settings & Saved Locations Backup (JSON)"))
			bkp_group = guiHelper.BoxSizerHelper(tab_upd, sizer=wx.StaticBoxSizer(bkp_box, wx.VERTICAL))

			self.backup_exclude_keys_chk = bkp_group.addItem(
				wx.CheckBox(
					tab_upd,
					label=_("Exclude &API keys (Gemini / ElevenLabs) from exported backup (recommended)"),
				)
			)
			self.backup_exclude_keys_chk.SetValue(True)

			bkp_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.export_backup_btn = bkp_btns.addButton(tab_upd, label=_("&Export Settings & Locations..."))
			self.import_backup_btn = bkp_btns.addButton(tab_upd, label=_("&Import Settings..."))
			bkp_group.addItem(bkp_btns)
			self.export_backup_btn.Bind(wx.EVT_BUTTON, self._on_export_backup)
			self.import_backup_btn.Bind(wx.EVT_BUTTON, self._on_import_backup)

			bkp_note = wx.StaticText(
				tab_upd,
				label=_(
					"Existing encrypted API keys are kept untouched when importing a backup created without API keys."
				),
			)
			bkp_group.addItem(bkp_note)
			upd_helper.addItem(bkp_group)

			gh_box = wx.StaticBox(tab_upd, label=_("GitHub Releases Self-Updater"))
			gh_group = guiHelper.BoxSizerHelper(tab_upd, sizer=wx.StaticBoxSizer(gh_box, wx.VERTICAL))

			self.auto_check_updates_chk = gh_group.addItem(
				wx.CheckBox(
					tab_upd,
					label=_("Automatically check GitHub Releases for &updates when NVDA starts"),
				)
			)
			self.auto_check_updates_chk.SetValue(self._store.auto_check_updates)

			self.github_repo_ctrl = gh_group.addLabeledControl(
				_("GitHub &repository (owner/repo or full URL, leave empty to disable):"),
				wx.TextCtrl,
			)
			self.github_repo_ctrl.SetValue(self._store.update_github_repo)

			gh_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.check_updates_btn = gh_btns.addButton(tab_upd, label=_("Check for &Updates Now"))
			self.rerun_wizard_btn = gh_btns.addButton(tab_upd, label=_("Rerun Quick Setup &Wizard"))
			gh_group.addItem(gh_btns)
			self.check_updates_btn.Bind(wx.EVT_BUTTON, self._on_check_updates_now)
			self.rerun_wizard_btn.Bind(wx.EVT_BUTTON, self._on_rerun_wizard)
			upd_helper.addItem(gh_group)
			_finalize_tab(tab_upd, upd_helper)

			# Initialize dynamic states
			self._rebuild_voice_lists()
			self._sync_provider_controls()
			self._sync_music_controls()
			self._refresh_staged_locations()
			bind_f1_help(
				self,
				is_active=lambda: self.IsShownOnScreen(),
				bind_top_level=True,
			)

		@staticmethod
		def _select_key(choice_ctrl: wx.Choice, pairs: list, current_key: object) -> None:
			keys = [k for k, _ in pairs]
			choice_ctrl.SetSelection(keys.index(current_key) if current_key in keys else 0)

		@staticmethod
		def _current_choice_key(ctrl: wx.Choice, choices: List[Tuple[str, str]]) -> str:
			try:
				idx = ctrl.GetSelection()
			except Exception:
				idx = 0
			if 0 <= idx < len(choices):
				return choices[idx][0]
			return choices[0][0] if choices else ""

		def _provider_label(self, key: str, base: str) -> str:
			if key == "edge":
				return base
			has_key = bool((self._key_buffer.get(key) or "").strip())
			if has_key:
				return base
			return base + " - " + _("no API key yet")

		def _refresh_provider_choice_labels(self) -> None:
			pid = self._selected_provider_id()
			self.narrator_provider_choice.Set(
				[self._provider_label(key, label) for key, label in self._provider_choices]
			)
			self._select_key(self.narrator_provider_choice, self._provider_choices, pid)

		def _selected_provider_id(self) -> str:
			return self._current_choice_key(self.narrator_provider_choice, self._provider_choices) or "edge"

		def _style_key(self) -> str:
			return self._current_choice_key(self.gemini_style_choice, self._style_choices) or "broadcast"

		def _gemini_model_key(self) -> str:
			return (
				self._current_choice_key(self.gemini_model_choice, self._gemini_model_choices)
				or "gemini-3.8-flash-tts"
			)

		def _eleven_model_key(self) -> str:
			return (
				self._current_choice_key(self.eleven_model_choice, self._eleven_model_choices)
				or "eleven_multilingual_v2"
			)

		def _current_provider(self):
			pid = self._selected_provider_id()
			return build_provider(
				pid,
				gemini_api_key=self._key_buffer.get("gemini", ""),
				gemini_model=self._gemini_model_key(),
				gemini_voice_ar=self._voice_ar_buffer.get("gemini", "Kore"),
				gemini_voice_en=self._voice_en_buffer.get("gemini", "Kore"),
				gemini_style=self._style_key(),
				elevenlabs_api_key=self._key_buffer.get("elevenlabs", ""),
				elevenlabs_voice_id=self.eleven_voice_ctrl.GetValue().strip(),
				elevenlabs_model=self._eleven_model_key(),
			)

		def _sync_provider_controls(self) -> None:
			pid = self._selected_provider_id()
			is_gemini = pid == "gemini"
			is_eleven = pid == "elevenlabs"
			needs_key = is_gemini or is_eleven

			self.gemini_key_ctrl.Enable(needs_key)
			self.gemini_model_choice.Enable(is_gemini)
			self.gemini_style_choice.Enable(is_gemini)
			self.eleven_model_choice.Enable(is_eleven)
			self.eleven_voice_ctrl.Enable(is_eleven)
			self.load_eleven_voices_btn.Enable(is_eleven)

			has_eleven_choices = bool(self._eleven_loaded_voices or self.eleven_voice_ctrl.GetValue().strip())
			self.narrator_ar_choice.Enable((not is_eleven) or has_eleven_choices)
			self.narrator_en_choice.Enable((not is_eleven) or has_eleven_choices)
			self._update_provider_note()

		def _on_provider_changed(self, event: wx.Event) -> None:
			if self._key_provider in ("gemini", "elevenlabs"):
				self._key_buffer[self._key_provider] = self.gemini_key_ctrl.GetValue().strip()
			self._key_provider = self._selected_provider_id()
			self._updating_provider_widgets = True
			try:
				if self._key_provider in ("gemini", "elevenlabs"):
					self.gemini_key_ctrl.SetValue(self._key_buffer.get(self._key_provider, ""))
				else:
					self.gemini_key_ctrl.SetValue("")
			finally:
				self._updating_provider_widgets = False
			self._refresh_provider_choice_labels()
			self._rebuild_voice_lists()
			self._sync_provider_controls()
			if event is not None:
				event.Skip()

		def _on_key_text_changed(self, event: wx.Event) -> None:
			if not self._updating_provider_widgets and self._key_provider in ("gemini", "elevenlabs"):
				val = self.gemini_key_ctrl.GetValue().strip()
				self._key_buffer[self._key_provider] = val
				if self._key_provider == "gemini" and hasattr(self, "ai_tab_gemini_key_ctrl"):
					self._updating_provider_widgets = True
					try:
						self.ai_tab_gemini_key_ctrl.SetValue(val)
					finally:
						self._updating_provider_widgets = False
				self._update_provider_note()
			if event is not None:
				event.Skip()

		def _on_ai_tab_gemini_key_changed(self, event: wx.Event) -> None:
			if not self._updating_provider_widgets:
				val = self.ai_tab_gemini_key_ctrl.GetValue().strip()
				self._key_buffer["gemini"] = val
				if self._key_provider == "gemini":
					self._updating_provider_widgets = True
					try:
						self.gemini_key_ctrl.SetValue(val)
					finally:
						self._updating_provider_widgets = False
				self._refresh_provider_choice_labels()
				self._update_provider_note()
			if event is not None:
				event.Skip()

		def _on_test_morning_briefing(self, event: wx.Event) -> None:
			if not self._staged_locations and self._store.get_default_location() is None:
				_announce(_("Please add at least one saved location first."))
				return
			delivery = (
				self._current_choice_key(self.morning_delivery_choice, self._morning_delivery_choices)
				or "narrator_music"
			)
			if self.morning_briefing_instance is not None and hasattr(
				self.morning_briefing_instance, "trigger_preview_now"
			):
				_announce(_("Preparing morning weather briefing preview, please wait..."))
				self.morning_briefing_instance.trigger_preview_now(
					delivery_mode_override=delivery,
					on_error=lambda err: wx.CallAfter(
						_announce,
						_("Unable to preview morning briefing: {error}").format(error=err),
					),
				)

		def _on_key_focus_lost(self, event: wx.Event) -> None:
			if self._key_provider in ("gemini", "elevenlabs"):
				self._key_buffer[self._key_provider] = self.gemini_key_ctrl.GetValue().strip()
				self._refresh_provider_choice_labels()
				self._update_provider_note()
			if event is not None:
				event.Skip()

		def _on_eleven_voice_text_changed(self, event: wx.Event) -> None:
			if not self._updating_provider_widgets and self._selected_provider_id() == "elevenlabs":
				self._rebuild_voice_lists()
				self._sync_provider_controls()
			if event is not None:
				event.Skip()

		def _on_voice_choice_changed(self, event: wx.Event) -> None:
			pid = self._selected_provider_id()
			ar_selected = self._current_choice_key(self.narrator_ar_choice, self._ar_voice_choices)
			en_selected = self._current_choice_key(self.narrator_en_choice, self._en_voice_choices)
			if pid in ("edge", "gemini"):
				if ar_selected:
					self._voice_ar_buffer[pid] = ar_selected
				if en_selected:
					self._voice_en_buffer[pid] = en_selected
			elif pid == "elevenlabs" and ar_selected:
				self._updating_provider_widgets = True
				try:
					self.eleven_voice_ctrl.SetValue(ar_selected)
				finally:
					self._updating_provider_widgets = False
			if event is not None:
				event.Skip()

		def _on_load_eleven_voices(self, event: wx.Event) -> None:
			api_key = (self._key_buffer.get("elevenlabs") or self.gemini_key_ctrl.GetValue()).strip()
			if not api_key:
				_announce(_("Please enter your ElevenLabs API key first."))
				self.gemini_key_ctrl.SetFocus()
				return

			self.load_eleven_voices_btn.Enable(False)
			_announce(_("Loading voices from your ElevenLabs account, please wait..."))

			def _worker() -> None:
				try:
					client = ElevenLabsTTSClient(api_key=api_key, timeout=20.0)
					voices = client.list_voices("ar")
				except (ElevenLabsTTSError, Exception) as exc:
					err_txt = str(exc)

					def _on_err() -> None:
						if not self:
							return
						self.load_eleven_voices_btn.Enable(self._selected_provider_id() == "elevenlabs")
						_announce(_("Could not load ElevenLabs voices: {error}").format(error=err_txt))

					wx.CallAfter(_on_err)
					return

				def _on_done() -> None:
					if not self:
						return
					self._eleven_loaded_voices = list(voices)
					if voices and not self.eleven_voice_ctrl.GetValue().strip():
						self._updating_provider_widgets = True
						try:
							self.eleven_voice_ctrl.SetValue(voices[0][0])
						finally:
							self._updating_provider_widgets = False
					self._rebuild_voice_lists()
					self._sync_provider_controls()
					_announce(_("Loaded {count} voices from ElevenLabs.").format(count=len(voices)))

				wx.CallAfter(_on_done)

			threading.Thread(target=_worker, name="GWM-ElevenLabsVoices", daemon=True).start()

		def _update_provider_note(self) -> None:
			pid = self._selected_provider_id()
			if pid == "edge":
				text = _("Edge is free and needs no key. About 24 kHz audio.")
			elif pid == "gemini":
				text = _("Gemini is billed per second of audio: about 5 US cents for a 500-word bulletin.")
			else:
				text = _("ElevenLabs is billed per character: about 24 US cents for a 500-word bulletin.")
			try:
				self.provider_note.SetLabel(text)
			except Exception:
				pass

		def _rebuild_voice_lists(self, *_args) -> None:
			pid = self._selected_provider_id()
			if pid == "edge":
				self._ar_voice_choices = list(self._edge_ar_voices)
				self._en_voice_choices = list(self._edge_en_voices)
				cur_ar = self._voice_ar_buffer.get("edge", self._store.narrator_voice_ar)
				cur_en = self._voice_en_buffer.get("edge", self._store.narrator_voice_en)
			elif pid == "gemini":
				self._ar_voice_choices = list(self._gemini_voices)
				self._en_voice_choices = list(self._gemini_voices)
				cur_ar = self._voice_ar_buffer.get("gemini", self._store.gemini_voice_ar)
				cur_en = self._voice_en_buffer.get("gemini", self._store.gemini_voice_en)
			else:
				typed_id = self.eleven_voice_ctrl.GetValue().strip()
				items: List[Tuple[str, str]] = list(self._eleven_loaded_voices)
				if typed_id and not any(k == typed_id for k, _lbl in items):
					items.insert(0, (typed_id, typed_id))
				if not items:
					placeholder = ("", _("Enter an ElevenLabs Voice ID or load account voices"))
					items = [placeholder]
				self._ar_voice_choices = list(items)
				self._en_voice_choices = list(items)
				cur_ar = typed_id
				cur_en = typed_id

			for ctrl, choices, current in (
				(self.narrator_ar_choice, self._ar_voice_choices, cur_ar),
				(self.narrator_en_choice, self._en_voice_choices, cur_en),
			):
				ctrl.Set([lbl for _k, lbl in choices])
				self._select_key(ctrl, choices, current)
			self._update_provider_note()

		def _refresh_staged_locations(self) -> None:
			self.loc_list.DeleteAllItems()
			for idx, loc in enumerate(self._staged_locations):
				region = ", ".join(p for p in (loc.admin1, loc.country) if p) or "-"
				coords = f"{loc.latitude:.4f}, {loc.longitude:.4f}"
				def_mark = _("Yes") if loc.is_default else "-"
				self.loc_list.InsertItem(idx, loc.name)
				self.loc_list.SetItem(idx, 1, region)
				self.loc_list.SetItem(idx, 2, coords)
				self.loc_list.SetItem(idx, 3, def_mark)
			if self._staged_locations:
				self.loc_list.Select(0)
			has_any = len(self._staged_locations) > 0
			self.set_def_btn.Enable(has_any)
			self.remove_loc_btn.Enable(has_any)

		def _on_auto_detect_clicked(self, event: wx.Event) -> None:
			if self._on_auto_detect_location is not None:
				self.EndModal(wx.ID_OK)
				wx.CallAfter(self._on_auto_detect_location)

		def _on_open_windows_location_settings(self, event: wx.Event) -> None:
			from .auto_location import open_windows_location_settings

			if not open_windows_location_settings():
				_announce(_("Could not open Windows Location settings automatically."))

		def _on_add_search(self, event: wx.Event) -> None:
			lang_idx = self.lang_choice.GetSelection()
			lang_code = self._lang_choices[lang_idx][0] if 0 <= lang_idx < len(self._lang_choices) else "auto"
			dlg = LocationSearchDialog(self, self._client, lang_code)
			if dlg.ShowModal() == wx.ID_OK and dlg.selected_result is not None:
				res = dlg.selected_result
				make_def = dlg.make_default or not self._staged_locations
				if make_def:
					for item in self._staged_locations:
						item.is_default = False
				self._staged_locations.append(
					SavedLocation(
						id=res.id,
						name=res.name,
						latitude=round(res.latitude, 5),
						longitude=round(res.longitude, 5),
						country=res.country,
						admin1=res.admin1,
						timezone=res.timezone,
						is_default=make_def,
					)
				)
				self._refresh_staged_locations()
			dlg.Destroy()

		def _on_add_coords(self, event: wx.Event) -> None:
			dlg = ManualCoordinatesDialog(self)
			if dlg.ShowModal() == wx.ID_OK and dlg.location_data is not None:
				name, lat, lon, make_def = dlg.location_data
				is_def = make_def or not self._staged_locations
				if is_def:
					for item in self._staged_locations:
						item.is_default = False
				import uuid
				self._staged_locations.append(
					SavedLocation(
						id=uuid.uuid4().hex[:12],
						name=name,
						latitude=round(lat, 5),
						longitude=round(lon, 5),
						is_default=is_def,
					)
				)
				self._refresh_staged_locations()
			dlg.Destroy()

		def _on_set_default(self, event: wx.Event) -> None:
			sel = self.loc_list.GetFirstSelected()
			if 0 <= sel < len(self._staged_locations):
				for idx, loc in enumerate(self._staged_locations):
					loc.is_default = idx == sel
				self._refresh_staged_locations()

		def _on_remove_location(self, event: wx.Event) -> None:
			sel = self.loc_list.GetFirstSelected()
			if 0 <= sel < len(self._staged_locations):
				removed = self._staged_locations.pop(sel)
				if removed.is_default and self._staged_locations:
					self._staged_locations[0].is_default = True
				self._refresh_staged_locations()

		def _on_test_sound(self, event: wx.Event) -> None:
			snd_idx = self.preview_sound_choice.GetSelection()
			category = self._preview_sounds[snd_idx][0] if 0 <= snd_idx < len(self._preview_sounds) else "rain"
			vol_idx = self.sound_vol_choice.GetSelection()
			volume = self._sound_vol_choices[vol_idx][0] if 0 <= vol_idx < len(self._sound_vol_choices) else "medium"
			dur_idx = self.sound_dur_choice.GetSelection()
			duration = self._sound_dur_choices[dur_idx][0] if 0 <= dur_idx < len(self._sound_dur_choices) else "medium"
			if not self._sound_manager.play_category(category, volume=volume, duration_preset=duration):
				_announce(_("Unable to play sample sound file."))

		def _on_stop_sound(self, event: wx.Event) -> None:
			self._sound_manager.stop()

		def _refresh_audio_packs_status(self) -> None:
			from .audio_packs import format_size_mb, get_pack_status, load_audio_packs_catalog

			try:
				packs = load_audio_packs_catalog()
				lines: List[str] = []
				for pack in packs:
					st = get_pack_status(pack)
					if st.installed:
						lines.append(
							_("{name}: Installed ({size}, {count} files)").format(
								name=pack.name,
								size=format_size_mb(st.installed_bytes, "en"),
								count=st.installed_files,
							)
						)
					else:
						lines.append(
							_("{name}: Not installed (expected ~{size})").format(
								name=pack.name,
								size=format_size_mb(pack.size_bytes, "en"),
							)
						)
				self.audio_packs_status_lbl.SetLabel("\n".join(lines))
			except Exception:
				pass

		def _refresh_music_track_choices(self) -> None:
			self._discovered_music = discover_music_tracks()
			self._music_track_choices = (
				[(t.track_id, t.display_name) for t in self._discovered_music]
				if self._discovered_music
				else [("", _("No music tracks found in sounds/music"))]
			)
			self._music_path_by_id = {t.track_id: t.filepath for t in self._discovered_music}
			labels = [lbl for _k, lbl in self._music_track_choices]
			for ctrl, pref, fallback in (
				(self.music_news_choice, self._store.music_track_news, DEFAULT_NEWS_TRACK),
				(self.music_calm_choice, self._store.music_track_calm, DEFAULT_CALM_TRACK),
				(self.music_severe_choice, self._store.music_track_severe, DEFAULT_SEVERE_TRACK),
				(self.music_preview_choice, self._store.music_track_news, DEFAULT_NEWS_TRACK),
			):
				ctrl.SetItems(labels)
				resolved = resolve_track_for_preset(pref, fallback, self._discovered_music)
				self._select_key(ctrl, self._music_track_choices, resolved.track_id if resolved else pref)

		def _start_audio_packs_download(self, pack_ids: List[str]) -> None:
			from .audio_packs import download_and_install_pack, load_audio_packs_catalog

			catalog = {p.id: p for p in load_audio_packs_catalog()}
			targets = [catalog[pid] for pid in pack_ids if pid in catalog]
			if not targets:
				_announce(_("No matching audio packs found in catalog."))
				return

			for btn in (self.dl_sfx_pack_btn, self.dl_music_pack_btn, self.dl_all_packs_btn, self.rm_packs_btn):
				btn.Enable(False)
			_announce(_("Starting audio pack download in background, please wait..."))

			def _worker() -> None:
				errors: List[str] = []
				for pack in targets:
					try:
						def _prog(pct: int, pname: str = pack.name) -> None:
							if pct in (25, 50, 75):
								wx.CallAfter(
									_announce,
									_("Downloading {name}: {pct}%").format(name=pname, pct=pct),
								)

						download_and_install_pack(pack, on_progress=_prog)
					except Exception as exc:
						errors.append(f"{pack.name}: {exc}")

				def _done() -> None:
					for btn in (self.dl_sfx_pack_btn, self.dl_music_pack_btn, self.dl_all_packs_btn, self.rm_packs_btn):
						try:
							btn.Enable(True)
						except Exception:
							pass
					self._refresh_audio_packs_status()
					self._refresh_music_track_choices()
					if errors:
						_announce(
							_("Audio pack installation completed with errors: {error}").format(
								error="; ".join(errors)
							)
						)
					else:
						_announce(_("Audio packs installed successfully and ready to use immediately!"))

				wx.CallAfter(_done)

			threading.Thread(target=_worker, daemon=True).start()

		def _on_remove_audio_packs(self, event: wx.Event) -> None:
			from .audio_packs import load_audio_packs_catalog, remove_installed_pack

			removed_any = False
			for pack in load_audio_packs_catalog():
				if remove_installed_pack(pack):
					removed_any = True
			self._refresh_audio_packs_status()
			self._refresh_music_track_choices()
			if removed_any:
				_announce(_("Installed audio packs removed to free disk space."))
			else:
				_announce(_("No downloadable audio packs are currently installed."))

		def _on_browse_podcast_folder(self, event: wx.Event) -> None:
			from .weather_podcast import resolve_default_podcast_dir

			start_dir = resolve_default_podcast_dir(self.podcast_dir_ctrl.GetValue())
			dlg = wx.DirDialog(
				self,
				message=_("Select Podcast Output Folder"),
				defaultPath=start_dir if os.path.isdir(start_dir) else os.path.expanduser("~"),
			)
			try:
				if dlg.ShowModal() == wx.ID_OK:
					self.podcast_dir_ctrl.SetValue(dlg.GetPath())
			finally:
				dlg.Destroy()

		def _on_test_alert_sound(self, event: wx.Event) -> None:
			vol_idx = self.sound_vol_choice.GetSelection()
			volume = self._sound_vol_choices[vol_idx][0] if 0 <= vol_idx < len(self._sound_vol_choices) else "medium"
			if not self._sound_manager.play_category("alert", volume=volume, duration_preset="short"):
				_announce(_("Unable to play sample sound file."))

		def _sync_music_controls(self) -> None:
			has_tracks = bool(self._discovered_music)
			mode_key = self._current_choice_key(self.music_mode_choice, self._music_mode_choices)
			active = has_tracks and mode_key != "off"
			self.music_news_choice.Enable(active)
			self.music_calm_choice.Enable(active)
			self.music_severe_choice.Enable(active)
			self.music_intro_vol_spin.Enable(active)
			self.music_duck_vol_spin.Enable(active)
			self.music_intro_outro_chk.Enable(active)
			self.music_weather_intro_chk.Enable(active)
			self.music_preview_choice.Enable(has_tracks)
			self.preview_music_btn.Enable(has_tracks)
			self.stop_music_btn.Enable(has_tracks)

		def _on_music_mode_changed(self, event: wx.Event) -> None:
			mode_key = self._current_choice_key(self.music_mode_choice, self._music_mode_choices)
			if mode_key == "calm":
				tid = self._current_choice_key(self.music_calm_choice, self._music_track_choices)
			elif mode_key == "severe":
				tid = self._current_choice_key(self.music_severe_choice, self._music_track_choices)
			else:
				tid = self._current_choice_key(self.music_news_choice, self._music_track_choices)
			if tid:
				self._select_key(self.music_preview_choice, self._music_track_choices, tid)
			self._sync_music_controls()
			if event is not None:
				event.Skip()

		def _on_preset_track_selected(self, event: wx.Event) -> None:
			src_ctrl = event.GetEventObject() if event is not None else None
			if isinstance(src_ctrl, wx.Choice):
				tid = self._current_choice_key(src_ctrl, self._music_track_choices)
				if tid:
					self._select_key(self.music_preview_choice, self._music_track_choices, tid)
			if event is not None:
				event.Skip()

		def _selected_test_music_filepath(self) -> Optional[str]:
			mode_key = self._current_choice_key(self.music_mode_choice, self._music_mode_choices)
			if mode_key == "off" or not self._discovered_music:
				return None
			if mode_key == "calm":
				tid = self._current_choice_key(self.music_calm_choice, self._music_track_choices)
			elif mode_key == "severe":
				tid = self._current_choice_key(self.music_severe_choice, self._music_track_choices)
			else:
				tid = self._current_choice_key(self.music_news_choice, self._music_track_choices)
			return self._music_path_by_id.get(tid)

		def _on_preview_music_track(self, event: wx.Event) -> None:
			tid = self._current_choice_key(self.music_preview_choice, self._music_track_choices)
			track_path = self._music_path_by_id.get(tid)
			if not track_path:
				_announce(_("No music track available to preview."))
				return
			vol_pct = int(self.music_intro_vol_spin.GetValue())
			self._narrator.stop()
			if not self._narrator.music_controller.preview_track(track_path, volume_pct=vol_pct):
				_announce(_("Unable to play selected music track."))

		def _on_stop_music_preview(self, event: wx.Event) -> None:
			self._narrator.music_controller.stop()

		def _on_test_narrator_voice(self, event: wx.Event) -> None:
			pid = self._selected_provider_id()
			if pid in ("gemini", "elevenlabs"):
				self._key_buffer[pid] = self.gemini_key_ctrl.GetValue().strip()

			lang_idx = self.lang_choice.GetSelection()
			lang_pref = self._lang_choices[lang_idx][0] if 0 <= lang_idx < len(self._lang_choices) else "auto"
			resolved_lang = resolve_language_code(lang_pref)

			if pid == "elevenlabs":
				ar_voice = self.eleven_voice_ctrl.GetValue().strip()
				en_voice = ar_voice
			else:
				ar_voice = self._current_choice_key(self.narrator_ar_choice, self._ar_voice_choices)
				en_voice = self._current_choice_key(self.narrator_en_choice, self._en_voice_choices)
				if pid in ("edge", "gemini"):
					if ar_voice:
						self._voice_ar_buffer[pid] = ar_voice
					if en_voice:
						self._voice_en_buffer[pid] = en_voice

			rate_pct = int(self.narrator_rate_spin.GetValue())
			vol_pct = int(self.narrator_vol_spin.GetValue())
			amb_idx = self.narrator_amb_choice.GetSelection()
			amb_mode = self._ambience_choices[amb_idx][0] if 0 <= amb_idx < len(self._ambience_choices) else "none"
			snd_vol_idx = self.sound_vol_choice.GetSelection()
			snd_vol = self._sound_vol_choices[snd_vol_idx][0] if 0 <= snd_vol_idx < len(self._sound_vol_choices) else "medium"
			prov = self._current_provider()

			def _on_test_notice(code: str) -> None:
				if code == "provider_no_key":
					wx.CallAfter(
						_announce,
						_("No API key is set for this voice provider; using the Edge neural voice instead."),
					)
				elif code == "elevenlabs_missing_voice":
					wx.CallAfter(
						_announce,
						_("No ElevenLabs Voice ID is configured; using the Edge neural voice instead."),
					)
				elif code == "provider_failed":
					wx.CallAfter(
						_announce,
						_("The selected voice provider failed; continuing with the Edge neural voice."),
					)

			sample_text = SAMPLE_GREETING_AR if resolved_lang == "ar" else SAMPLE_GREETING_EN
			test_music_path = self._selected_test_music_filepath()
			eff_amb = amb_mode
			if test_music_path:
				eff_amb = "intro" if self.music_weather_intro_chk.GetValue() else "none"

			self._narrator.narrate_text(
				raw_text=sample_text,
				language_pref=resolved_lang,
				arabic_voice=ar_voice or "ar-SA-HamedNeural",
				english_voice=en_voice or "en-US-AndrewNeural",
				edge_arabic_voice=self._voice_ar_buffer.get("edge", self._store.narrator_voice_ar),
				edge_english_voice=self._voice_en_buffer.get("edge", self._store.narrator_voice_en),
				rate_pct=rate_pct,
				volume_pct=vol_pct,
				ambience_mode=eff_amb,
				weather_sound_category="sunny",
				weather_sound_volume=snd_vol,
				music_track_path=test_music_path,
				music_intro_outro_enabled=bool(self.music_intro_outro_chk.GetValue()),
				music_intro_volume_pct=int(self.music_intro_vol_spin.GetValue()),
				music_duck_volume_pct=int(self.music_duck_vol_spin.GetValue()),
				title_slug="narrator_test",
				provider=prov,
				on_notice=_on_test_notice,
				on_fallback=lambda _reason, fallback_txt: wx.CallAfter(
					_announce,
					_("Neural voice service is currently unavailable; reading with NVDA instead.") + " " + fallback_txt,
				),
			)

		def _on_stop_narrator_voice(self, event: wx.Event) -> None:
			self._narrator.stop()

		def _reload_controls_from_store(self) -> None:
			"""Refreshes panel controls from ConfigStore after importing a JSON backup."""
			self._staged_locations = self._store.list_locations()
			self._refresh_staged_locations()
			self._select_key(self.temp_choice, self._temp_units, self._store.temperature_unit)
			self._select_key(self.wind_choice, self._wind_units, self._store.wind_speed_unit)
			self._select_key(self.press_choice, self._press_units, self._store.pressure_unit)
			self._select_key(self.precip_choice, self._precip_units, self._store.precipitation_unit)
			self._select_key(self.hourly_choice, self._hourly_choices, self._store.hourly_hours)
			self._select_key(self.verbosity_choice, self._verbosity_choices, self._store.speech_verbosity)
			self._select_key(self.lang_choice, self._lang_choices, self._store.report_language)
			self.wait_tones_chk.SetValue(self._store.play_wait_tones)
			self.weather_sounds_chk.SetValue(self._store.weather_sounds_enabled)
			self._select_key(self.sound_vol_choice, self._sound_vol_choices, self._store.weather_sound_volume)
			self._select_key(self.sound_dur_choice, self._sound_dur_choices, self._store.weather_sound_duration)
			self.wind_thresh_spin.SetValue(self._store.wind_sound_threshold_kmh)
			self.alerts_enabled_chk.SetValue(self._store.alerts_enabled)
			self._select_key(self.alert_interval_choice, self._alert_interval_choices, self._store.alert_interval_minutes)
			self._select_key(self.alert_scope_choice, self._alert_scope_choices, self._store.alert_scope)
			self.eclipse_alerts_chk.SetValue(self._store.eclipse_alerts_enabled)
			self.morning_enabled_chk.SetValue(self._store.morning_briefing_enabled)
			self.morning_start_spin.SetValue(self._store.morning_start_hour)
			self.morning_end_spin.SetValue(self._store.morning_end_hour)
			self._select_key(self.morning_delivery_choice, self._morning_delivery_choices, self._store.morning_delivery_mode)
			selected_act = set(self._store.activity_indexes_in_reports)
			self.activity_indexes_list.SetCheckedItems(
				[i for i, (k, _lbl) in enumerate(self._activity_index_choices) if k in selected_act]
			)
			self.activity_in_morning_chk.SetValue(self._store.include_activity_in_morning)
			self.activity_in_detailed_chk.SetValue(self._store.include_activity_in_detailed)
			self._select_key(self.eq_source_choice, self._eq_source_choices, self._store.earthquake_source)
			self.eq_radius_spin.SetValue(self._store.earthquake_radius_km)
			self.eq_nearby_alerts_chk.SetValue(self._store.earthquake_nearby_alerts_enabled)
			self._select_key(
				self.eq_min_mag_choice,
				self._eq_mag_choices,
				f"{self._store.earthquake_min_alert_mag:.1f}",
			)
			self.eq_global_alerts_chk.SetValue(self._store.earthquake_global_alerts_enabled)
			self.ai_analyst_chk.SetValue(self._store.ai_analyst_enabled)
			self._select_key(self.ai_model_choice, self._ai_model_choices, self._store.ai_analyst_model)
			def_model = self._store.default_model
			self.default_model_choice.SetSelection(
				self._model_ids.index(def_model) if def_model in self._model_ids else 0
			)
			selected_comp = set(self._store.comparison_models)
			self.comp_models_list.SetCheckedItems([i for i, mid in enumerate(self._model_ids) if mid in selected_comp])
			self._select_key(self.ensemble_model_choice, self._ensemble_choices, self._store.ensemble_model)
			self.run_diff_bulletin_chk.SetValue(self._store.include_run_diff_in_bulletin)
			self._select_key(self.sonif_speed_choice, self._sonif_speed_choices, self._store.sonification_speed)
			self.radar_radius_spin.SetValue(self._store.radar_radius_km)
			self.auto_check_updates_chk.SetValue(self._store.auto_check_updates)
			self.github_repo_ctrl.SetValue(self._store.update_github_repo)

			self._key_buffer["gemini"] = self._store.gemini_api_key
			self._key_buffer["elevenlabs"] = self._store.elevenlabs_api_key
			self._voice_ar_buffer["edge"] = self._store.narrator_voice_ar
			self._voice_en_buffer["edge"] = self._store.narrator_voice_en
			self._voice_ar_buffer["gemini"] = self._store.gemini_voice_ar
			self._voice_en_buffer["gemini"] = self._store.gemini_voice_en
			self._select_key(self.narrator_provider_choice, self._provider_choices, self._store.narrator_provider)
			self.narrator_enabled_chk.SetValue(self._store.narrator_enabled)
			self.narrator_rate_spin.SetValue(self._store.narrator_rate_pct)
			self.narrator_vol_spin.SetValue(self._store.narrator_volume_pct)
			self._select_key(self.narrator_amb_choice, self._ambience_choices, self._store.narrator_ambience_mode)
			self._select_key(self.music_mode_choice, self._music_mode_choices, self._store.music_mode)
			self.music_intro_vol_spin.SetValue(self._store.music_intro_volume_pct)
			self.music_duck_vol_spin.SetValue(self._store.music_duck_volume_pct)
			self.music_intro_outro_chk.SetValue(self._store.music_intro_outro_enabled)
			self.music_weather_intro_chk.SetValue(self._store.music_weather_intro_enabled)
			self.ai_tab_gemini_key_ctrl.ChangeValue(self._key_buffer.get("gemini", ""))
			self._rebuild_voice_lists()
			self._sync_provider_controls()
			self._sync_music_controls()

		def _on_export_backup(self, event: wx.Event) -> None:
			if not hasattr(wx, "FileDialog"):
				return
			dlg = wx.FileDialog(
				self,
				message=_("Export Global Weather Models Settings & Locations"),
				defaultFile="globalWeatherModels-backup.json",
				wildcard=_("JSON files (*.json)|*.json"),
				style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
			)
			try:
				if dlg.ShowModal() != wx.ID_OK:
					return
				dest = dlg.GetPath()
			finally:
				dlg.Destroy()
			if not dest:
				return
			if not dest.lower().endswith(".json"):
				dest += ".json"
			exclude_keys = bool(self.backup_exclude_keys_chk.GetValue())
			try:
				saved = export_profile_to_file(
					self._store,
					dest,
					exclude_api_keys=exclude_keys,
					addon_version=self.addon_version,
				)
				_show_info(
					self,
					_("Settings and saved locations exported to:\n{path}").format(path=saved),
				)
			except Exception as exc:
				_show_error(self, _("Failed to export backup: {error}").format(error=str(exc)))

		def _on_import_backup(self, event: wx.Event) -> None:
			if not hasattr(wx, "FileDialog"):
				return
			dlg = wx.FileDialog(
				self,
				message=_("Import Global Weather Models Settings & Locations"),
				wildcard=_("JSON files (*.json)|*.json"),
				style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
			)
			try:
				if dlg.ShowModal() != wx.ID_OK:
					return
				src = dlg.GetPath()
			finally:
				dlg.Destroy()
			if not src:
				return
			try:
				stats = import_profile_from_file(self._store, src)
				self._reload_controls_from_store()
				_show_info(
					self,
					_("Backup restored: {settings} settings and {locations} locations imported.").format(
						settings=stats.get("settings_applied", 0),
						locations=stats.get("locations_imported", 0),
					),
				)
			except Exception as exc:
				_show_error(self, _("Failed to import backup: {error}").format(error=str(exc)))

		def _on_check_updates_now(self, event: wx.Event) -> None:
			raw_repo = self.github_repo_ctrl.GetValue().strip()
			if not raw_repo:
				_show_info(
					self,
					_("Please enter a GitHub repository (owner/repo or URL) first."),
				)
				self.github_repo_ctrl.SetFocus()
				return
			try:
				repo = normalize_github_repo(raw_repo)
			except ValueError as exc:
				_show_error(self, _("Invalid GitHub repository format: {error}").format(error=str(exc)))
				self.github_repo_ctrl.SetFocus()
				return

			self.check_updates_btn.Enable(False)
			_announce(_("Checking GitHub Releases for updates..."))

			def _worker() -> None:
				res = check_github_latest_release(repo, current_version=self.addon_version)

				def _done() -> None:
					try:
						self.check_updates_btn.Enable(True)
					except Exception:
						pass
					if res.status == "update_available":
						upd_dlg = UpdateAvailableDialog(self, res)
						try:
							upd_dlg.ShowModal()
						finally:
							upd_dlg.Destroy()
					elif res.status == "up_to_date":
						_show_info(
							self,
							_("You are already running the latest version (v{version}).").format(
								version=res.latest_version or self.addon_version
							),
						)
					else:
						_show_error(
							self,
							_("Update check failed: {error}").format(error=res.error_message),
						)

				wx.CallAfter(_done)

			t = threading.Thread(target=_worker, daemon=True)
			t.start()

		def onDiscard(self) -> None:
			try:
				self._narrator.music_controller.stop()
			except Exception:
				pass

		def isValid(self) -> bool:
			checked = list(self.comp_models_list.GetCheckedItems())
			if len(checked) < 2:
				_show_error(
					self,
					_("Please select at least two global weather models for comparison mode."),
				)
				try:
					self.settings_notebook.SetSelection(4)
				except Exception:
					pass
				self.comp_models_list.SetFocus()
				return False
			if int(self.morning_end_spin.GetValue()) <= int(self.morning_start_spin.GetValue()):
				_show_error(
					self,
					_("Morning briefing end hour must be greater than start hour."),
				)
				try:
					self.settings_notebook.SetSelection(2)
				except Exception:
					pass
				self.morning_end_spin.SetFocus()
				return False
			raw_repo = self.github_repo_ctrl.GetValue().strip()
			if raw_repo:
				try:
					normalize_github_repo(raw_repo)
				except ValueError:
					_show_error(
						self,
						_("GitHub repository must be in the format owner/repo or a valid https://github.com/owner/repo URL."),
					)
					try:
						self.settings_notebook.SetSelection(5)
					except Exception:
						pass
					self.github_repo_ctrl.SetFocus()
					return False
			return True

		def _on_rerun_wizard(self, _event: wx.Event) -> None:
			cb = getattr(GlobalWeatherSettingsPanel, "wizard_launcher_cb", None)
			if callable(cb):
				wx.CallAfter(cb)

		def onSave(self) -> None:
			old_default = self._store.default_model
			def_idx = self.default_model_choice.GetSelection()
			new_default = self._model_ids[def_idx] if 0 <= def_idx < len(self._model_ids) else "best_match"
			self._store.default_model = new_default
			if self._store.active_model == old_default:
				self._store.active_model = new_default

			checked_indices = list(self.comp_models_list.GetCheckedItems())
			self._store.comparison_models = [self._model_ids[i] for i in checked_indices]

			self._store.temperature_unit = self._temp_units[self.temp_choice.GetSelection()][0]
			self._store.wind_speed_unit = self._wind_units[self.wind_choice.GetSelection()][0]
			self._store.pressure_unit = self._press_units[self.press_choice.GetSelection()][0]
			self._store.precipitation_unit = self._precip_units[self.precip_choice.GetSelection()][0]
			self._store.hourly_hours = int(self._hourly_choices[self.hourly_choice.GetSelection()][0])
			self._store.speech_verbosity = self._verbosity_choices[self.verbosity_choice.GetSelection()][0]
			self._store.play_wait_tones = bool(self.wait_tones_chk.GetValue())
			self._store.weather_sounds_enabled = bool(self.weather_sounds_chk.GetValue())
			self._store.weather_sound_volume = self._sound_vol_choices[self.sound_vol_choice.GetSelection()][0]
			self._store.weather_sound_duration = self._sound_dur_choices[self.sound_dur_choice.GetSelection()][0]
			self._store.wind_sound_threshold_kmh = int(self.wind_thresh_spin.GetValue())
			self._store.alerts_enabled = bool(self.alerts_enabled_chk.GetValue())
			self._store.alert_interval_minutes = int(
				self._alert_interval_choices[self.alert_interval_choice.GetSelection()][0]
			)
			self._store.alert_scope = self._alert_scope_choices[self.alert_scope_choice.GetSelection()][0]
			self._store.eclipse_alerts_enabled = bool(self.eclipse_alerts_chk.GetValue())
			self._store.space_weather_alerts_enabled = bool(self.space_weather_alerts_chk.GetValue())
			self._store.auto_detect_location_on_startup = bool(self.auto_detect_startup_chk.GetValue())
			self._store.disaster_alerts_enabled = bool(self.disaster_alerts_chk.GetValue())
			self._store.auto_select_accurate_model = bool(self.auto_select_model_chk.GetValue())
			self._store.prayer_method = self._prayer_method_choices[
				self.prayer_method_choice.GetSelection()
			][0]
			self._store.prayer_asr_madhhab = self._prayer_madhhab_choices[
				self.prayer_madhhab_choice.GetSelection()
			][0]
			self._store.speech_template_preset = self._speech_preset_choices[
				self.speech_preset_choice.GetSelection()
			][0]
			self._store.custom_speech_template = self.custom_speech_ctrl.GetValue().strip()
			self._store.braille_compact_mode = bool(self.braille_compact_chk.GetValue())
			self._store.prayer_alerts_enabled = bool(self.prayer_alerts_chk.GetValue())
			self._store.prayer_alert_lead_minutes = int(
				self._prayer_lead_choices[self.prayer_lead_choice.GetSelection()][0]
			)
			self._store.twilight_alerts_enabled = bool(self.twilight_alerts_chk.GetValue())
			self._store.quiet_hours_enabled = bool(self.quiet_hours_chk.GetValue())
			self._store.quiet_hours_start = self.quiet_start_ctrl.GetValue().strip()
			self._store.quiet_hours_end = self.quiet_end_ctrl.GetValue().strip()
			self._store.quiet_hours_allow_critical = bool(self.quiet_allow_critical_chk.GetValue())
			self._store.quiet_hours_mute_prayer = bool(self.quiet_mute_prayer_chk.GetValue())
			self._store.broadcast_style = (
				self._current_choice_key(self.broadcast_style_choice, self._broadcast_style_choices)
				or "single"
			)
			self._store.dialogue_analyst_voice_ar = (
				self._current_choice_key(self.analyst_ar_choice, self._analyst_ar_choices)
				or "ar-SA-ZariyahNeural"
			)
			self._store.dialogue_analyst_voice_en = (
				self._current_choice_key(self.analyst_en_choice, self._analyst_en_choices)
				or "en-US-AvaNeural"
			)
			self._store.include_on_this_day_in_bulletin = bool(self.on_this_day_bulletin_chk.GetValue())
			self._store.include_on_this_day_in_morning = bool(self.on_this_day_bulletin_chk.GetValue())
			self._store.podcast_enabled = bool(self.podcast_enabled_chk.GetValue())
			self._store.podcast_time_hm = self.podcast_time_ctrl.GetValue().strip()
			self._store.podcast_output_dir = self.podcast_dir_ctrl.GetValue().strip()
			self._store.podcast_include_music = bool(self.podcast_music_chk.GetValue())
			self._store.podcast_max_episodes = int(self.podcast_max_spin.GetValue())
			self._store.podcast_notify_on_ready = bool(self.podcast_notify_chk.GetValue())
			act_indices = list(self.activity_indexes_list.GetCheckedItems())
			self._store.activity_indexes_in_reports = [self._activity_index_choices[i][0] for i in act_indices]
			self._store.include_activity_in_morning = bool(self.activity_in_morning_chk.GetValue())
			self._store.include_activity_in_detailed = bool(self.activity_in_detailed_chk.GetValue())
			self._store.earthquake_source = self._eq_source_choices[self.eq_source_choice.GetSelection()][0]
			self._store.earthquake_radius_km = int(self.eq_radius_spin.GetValue())
			self._store.earthquake_nearby_alerts_enabled = bool(self.eq_nearby_alerts_chk.GetValue())
			self._store.earthquake_min_alert_mag = float(
				self._eq_mag_choices[self.eq_min_mag_choice.GetSelection()][0]
			)
			self._store.earthquake_global_alerts_enabled = bool(self.eq_global_alerts_chk.GetValue())
			self._store.sonification_speed = self._sonif_speed_choices[self.sonif_speed_choice.GetSelection()][0]
			self._store.radar_radius_km = int(self.radar_radius_spin.GetValue())
			self._store.auto_check_updates = bool(self.auto_check_updates_chk.GetValue())
			raw_repo = self.github_repo_ctrl.GetValue().strip()
			self._store.update_github_repo = normalize_github_repo(raw_repo) if raw_repo else ""
			self._store.narrator_enabled = bool(self.narrator_enabled_chk.GetValue())
			provider_id = self._selected_provider_id()
			if provider_id in ("gemini", "elevenlabs"):
				self._key_buffer[provider_id] = self.gemini_key_ctrl.GetValue().strip()
			if provider_id in ("edge", "gemini"):
				cur_ar = self._current_choice_key(self.narrator_ar_choice, self._ar_voice_choices)
				cur_en = self._current_choice_key(self.narrator_en_choice, self._en_voice_choices)
				if cur_ar:
					self._voice_ar_buffer[provider_id] = cur_ar
				if cur_en:
					self._voice_en_buffer[provider_id] = cur_en

			self._store.narrator_provider = provider_id
			self._store.narrator_voice_ar = self._voice_ar_buffer.get("edge", "ar-SA-HamedNeural")
			self._store.narrator_voice_en = self._voice_en_buffer.get("edge", "en-US-AndrewNeural")
			self._store.gemini_voice_ar = self._voice_ar_buffer.get("gemini", "Kore")
			self._store.gemini_voice_en = self._voice_en_buffer.get("gemini", "Kore")
			self._store.gemini_model = self._gemini_model_key()
			self._store.gemini_style = self._style_key()
			self._store.set_gemini_api_key(self._key_buffer.get("gemini", ""))
			self._store.set_elevenlabs_api_key(self._key_buffer.get("elevenlabs", ""))
			self._store.elevenlabs_model = self._eleven_model_key()
			self._store.elevenlabs_voice_id = self.eleven_voice_ctrl.GetValue().strip()
			self._store.narrator_rate_pct = int(self.narrator_rate_spin.GetValue())
			self._store.narrator_volume_pct = int(self.narrator_vol_spin.GetValue())
			self._store.narrator_ambience_mode = self._ambience_choices[self.narrator_amb_choice.GetSelection()][0]

			self._narrator.music_controller.stop()
			self._store.music_mode = (
				self._current_choice_key(self.music_mode_choice, self._music_mode_choices) or "smart"
			)
			if self._discovered_music:
				news_id = self._current_choice_key(self.music_news_choice, self._music_track_choices)
				calm_id = self._current_choice_key(self.music_calm_choice, self._music_track_choices)
				severe_id = self._current_choice_key(self.music_severe_choice, self._music_track_choices)
				if news_id:
					self._store.music_track_news = news_id
				if calm_id:
					self._store.music_track_calm = calm_id
				if severe_id:
					self._store.music_track_severe = severe_id
			self._store.music_intro_volume_pct = int(self.music_intro_vol_spin.GetValue())
			self._store.music_duck_volume_pct = int(self.music_duck_vol_spin.GetValue())
			self._store.music_intro_outro_enabled = bool(self.music_intro_outro_chk.GetValue())
			self._store.music_weather_intro_enabled = bool(self.music_weather_intro_chk.GetValue())

			# v1.7.0 settings: Morning Briefing, Gemini AI Analyst, Ensembles & Run Diffs
			self._store.morning_briefing_enabled = bool(self.morning_enabled_chk.GetValue())
			self._store.morning_start_hour = int(self.morning_start_spin.GetValue())
			self._store.morning_end_hour = int(self.morning_end_spin.GetValue())
			self._store.morning_delivery_mode = (
				self._current_choice_key(self.morning_delivery_choice, self._morning_delivery_choices)
				or "narrator_music"
			)
			self._store.ai_analyst_enabled = bool(self.ai_analyst_chk.GetValue())
			self._store.ai_analyst_model = (
				self._current_choice_key(self.ai_model_choice, self._ai_model_choices)
				or "gemini-3.8-flash"
			)
			self._store.ensemble_model = (
				self._current_choice_key(self.ensemble_model_choice, self._ensemble_choices)
				or "auto"
			)
			self._store.include_run_diff_in_bulletin = bool(self.run_diff_bulletin_chk.GetValue())

			self._store.report_language = self._lang_choices[self.lang_choice.GetSelection()][0]

			self._store.replace_locations(self._staged_locations)
			if self.alert_monitor_instance is not None and hasattr(
				self.alert_monitor_instance, "notify_settings_changed"
			):
				self.alert_monitor_instance.notify_settings_changed()

	class RegionalBulletinDialog(wx.Dialog):
		"""Accessible dialog to choose a Country or World Region and generate a National/Regional Weather Bulletin."""

		def __init__(
			self,
			parent: Optional[wx.Window],
			presets: Sequence[Any],
			lang_code: str,
			initial_preset_id: str,
			initial_period: str,
			on_run: Callable[[str, str, str, str], None],
			on_stop_audio: Callable[[], None],
		) -> None:
			super().__init__(
				parent,
				title=_("National & Regional Broadcast Weather Bulletin"),
				style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
			)
			self._presets = list(presets)
			self._lang = "ar" if lang_code == "ar" else "en"
			self._on_run = on_run
			self._on_stop_audio = on_stop_audio

			main_sizer = wx.BoxSizer(wx.VERTICAL)
			s_helper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)

			intro_lbl = wx.StaticText(
				self,
				label=_(
					"Select a ready-made country or world region (or enter any country name below) to generate a complete TV/radio-style broadcast bulletin across major cities."
				),
			)
			intro_lbl.Wrap(520)
			s_helper.addItem(intro_lbl)

			self._preset_ids: List[str] = []
			preset_labels: List[str] = []
			for p in self._presets:
				self._preset_ids.append(p.id)
				kind_lbl = _("Country") if p.kind == "country" else _("Region")
				pname = p.name_ar if self._lang == "ar" else p.name_en
				preset_labels.append(f"[{kind_lbl}] {pname} ({len(p.cities)})")

			self.preset_choice = s_helper.addLabeledControl(
				_("&Country or Region preset:"),
				wx.Choice,
				choices=preset_labels,
			)
			if initial_preset_id in self._preset_ids:
				self.preset_choice.SetSelection(self._preset_ids.index(initial_preset_id))
			elif preset_labels:
				self.preset_choice.SetSelection(0)

			self.custom_country_ctrl = s_helper.addLabeledControl(
				_("Or &enter any other country name (optional, overrides preset):"),
				wx.TextCtrl,
			)

			self._period_choices: List[Tuple[str, str]] = [
				("today_tomorrow", _("Today and Tomorrow (Recommended)")),
				("today", _("Today Only")),
				("tomorrow", _("Tomorrow Only")),
			]
			self.period_choice = s_helper.addLabeledControl(
				_("Forecast &period:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._period_choices],
			)
			p_keys = [k for k, _lbl in self._period_choices]
			self.period_choice.SetSelection(
				p_keys.index(initial_period) if initial_period in p_keys else 0
			)

			action_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.view_btn = action_btns.addButton(self, label=_("View &Text Bulletin"))
			self.narrate_btn = action_btns.addButton(self, label=_("&Listen with Narrator & Music"))
			self.podcast_btn = action_btns.addButton(self, label=_("&Save as MP3 Podcast"))
			s_helper.addItem(action_btns)

			bottom_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.stop_btn = bottom_btns.addButton(self, label=_("St&op Audio"))
			self.close_btn = bottom_btns.addButton(self, wx.ID_CLOSE, label=_("&Close"))
			s_helper.addItem(bottom_btns)

			self.view_btn.SetDefault()
			self.view_btn.Bind(wx.EVT_BUTTON, lambda _e: self._dispatch("view"))
			self.narrate_btn.Bind(wx.EVT_BUTTON, lambda _e: self._dispatch("narrate"))
			self.podcast_btn.Bind(wx.EVT_BUTTON, lambda _e: self._dispatch("podcast"))
			self.stop_btn.Bind(wx.EVT_BUTTON, lambda _e: self._on_stop_audio())
			self.close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))
			self.SetEscapeId(wx.ID_CLOSE)

			main_sizer.Add(s_helper.sizer, proportion=1, flag=wx.ALL | wx.EXPAND, border=10)
			self.SetSizerAndFit(main_sizer)
			self.CentreOnScreen()
			self.preset_choice.SetFocus()
			bind_f1_help(self)

		def _selected_preset_id(self) -> str:
			idx = self.preset_choice.GetSelection()
			if 0 <= idx < len(self._preset_ids):
				return self._preset_ids[idx]
			return "egypt"

		def _selected_period(self) -> str:
			idx = self.period_choice.GetSelection()
			if 0 <= idx < len(self._period_choices):
				return self._period_choices[idx][0]
			return "today_tomorrow"

		def _dispatch(self, mode: str) -> None:
			preset_id = self._selected_preset_id()
			custom_country = self.custom_country_ctrl.GetValue().strip()
			period = self._selected_period()
			self._on_run(preset_id, custom_country, period, mode)
			if mode == "view":
				self.EndModal(wx.ID_OK)

else:
	LocationSearchDialog = None  # type: ignore
	ManualCoordinatesDialog = None  # type: ignore
	SonificationDialog = None  # type: ignore
	WeatherManagerDialog = None  # type: ignore
	WeatherQADialog = None  # type: ignore
	TravelPlannerDialog = None  # type: ignore
	HistoricalWeatherDialog = None  # type: ignore
	UpdateAvailableDialog = None  # type: ignore
	EarthquakeMonitorDialog = None  # type: ignore
	RegionalBulletinDialog = None  # type: ignore
	GlobalWeatherSettingsPanel = None  # type: ignore
