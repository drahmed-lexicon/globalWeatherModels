# -*- coding: utf-8 -*-
"""3-Step First-Run Setup Wizard (`first_run_wizard.py`) for Global Weather Models (v3.2.0).

Shown automatically ONCE only for brand-new installations (`firstRunCompleted == False`
and zero saved locations) so existing users upgrading are never disturbed. Also re-launchable
anytime from NVDA Settings or the Unified Command Hub (`Tab`).
"""

from __future__ import annotations

import threading
from typing import Any, Callable, List, Optional

try:
	import addonHandler  # type: ignore

	addonHandler.initTranslation()
except Exception:
	import builtins

	if "_" not in builtins.__dict__:
		def _(msg: str) -> str:
			return msg

from .doc_help import bind_f1_help
from .weather_data import translate_ui

_MODULE_ADDON_GETTEXT = _


def _(msg: str) -> str:
	return translate_ui(msg, _MODULE_ADDON_GETTEXT)


try:
	import wx  # type: ignore
	from gui import guiHelper  # type: ignore

	HAS_WX = True
except ImportError:
	wx = None  # type: ignore
	guiHelper = None  # type: ignore
	HAS_WX = False

try:
	import ui  # type: ignore
except ImportError:
	ui = None  # type: ignore


def should_show_first_run_wizard(first_run_completed: bool, saved_locations_count: int) -> bool:
	"""Returns True ONLY for brand-new users who have not completed setup and have no saved cities."""
	if first_run_completed:
		return False
	return int(saved_locations_count or 0) <= 0


if HAS_WX:

	class FirstRunWizardDialog(wx.Dialog):
		"""Keyboard-accessible 3-step Welcome & Setup Wizard with Back / Next / Skip / Finish and F1 help."""

		def __init__(
			self,
			parent: Optional[wx.Window],
			store: Any,
			client: Any,
			on_auto_detect: Optional[Callable[[], None]] = None,
			on_download_pack: Optional[Callable[[str, Callable[[str], None]], None]] = None,
		) -> None:
			super().__init__(
				parent,
				title=_("Welcome to Global Weather Models — Quick Setup Wizard"),
				style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
			)
			self._store = store
			self._client = client
			self._on_auto_detect = on_auto_detect
			self._on_download_pack = on_download_pack
			self._step = 0
			self._search_results: List[Any] = []

			root_sizer = wx.BoxSizer(wx.VERTICAL)

			self.step_header = wx.StaticText(self, label="")
			font = self.step_header.GetFont()
			font.MakeBold()
			self.step_header.SetFont(font)
			root_sizer.Add(self.step_header, flag=wx.ALL | wx.EXPAND, border=10)

			# --- Step 1 Panel: Location, Units & Language ---
			self.panel_step1 = wx.Panel(self)
			s1 = guiHelper.BoxSizerHelper(self.panel_step1, orientation=wx.VERTICAL)
			lbl1 = wx.StaticText(
				self.panel_step1,
				label=_(
					"Step 1 of 3: Choose your default location, temperature unit, and report language."
				),
			)
			lbl1.Wrap(520)
			s1.addItem(lbl1)

			if self._on_auto_detect is not None:
				self.auto_loc_btn = wx.Button(
					self.panel_step1,
					label=_("&Detect My Precise Location Automatically"),
				)
				self.auto_loc_btn.Bind(wx.EVT_BUTTON, self._on_click_auto_detect)
				s1.addItem(self.auto_loc_btn)

			self.city_query_ctrl = s1.addLabeledControl(
				_("Or &search for your city (Arabic or English):"),
				wx.TextCtrl,
			)
			self.search_btn = wx.Button(self.panel_step1, label=_("&Search City"))
			self.search_btn.Bind(wx.EVT_BUTTON, self._on_search_city)
			s1.addItem(self.search_btn)

			self.results_list = s1.addLabeledControl(
				_("Search &results (select one to add as default):"),
				wx.ListBox,
				choices=[],
			)
			self.results_list.SetMinSize((480, 90))

			self._temp_choices = [
				("celsius", _("Celsius (°C)")),
				("fahrenheit", _("Fahrenheit (°F)")),
			]
			self.temp_choice = s1.addLabeledControl(
				_("&Temperature unit:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._temp_choices],
			)
			t_keys = [k for k, _ in self._temp_choices]
			self.temp_choice.SetSelection(
				t_keys.index(self._store.temperature_unit)
				if self._store.temperature_unit in t_keys
				else 0
			)

			self._lang_choices = [
				("auto", _("Automatic (follow NVDA language)")),
				("ar", _("Arabic")),
				("en", _("English")),
				("es", _("Spanish (Español)")),
				("fr", _("French (Français)")),
				("tr", _("Turkish (Türkçe)")),
			]
			self.lang_choice = s1.addLabeledControl(
				_("Report &language:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._lang_choices],
			)
			l_keys = [k for k, _ in self._lang_choices]
			self.lang_choice.SetSelection(
				l_keys.index(self._store.report_language)
				if self._store.report_language in l_keys
				else 0
			)
			self.panel_step1.SetSizer(s1.sizer)
			root_sizer.Add(self.panel_step1, proportion=1, flag=wx.ALL | wx.EXPAND, border=10)

			# --- Step 2 Panel: Optional Audio Packs ---
			self.panel_step2 = wx.Panel(self)
			s2 = guiHelper.BoxSizerHelper(self.panel_step2, orientation=wx.VERTICAL)
			lbl2 = wx.StaticText(
				self.panel_step2,
				label=_(
					"Step 2 of 3: Global Weather Models stays lightweight (~0.5 MB) by keeping high-fidelity Sound Effects and Broadcast Music as optional one-click downloads. You can download them now or skip and install them anytime from NVDA Settings."
				),
			)
			lbl2.Wrap(520)
			s2.addItem(lbl2)

			pack_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.dl_sfx_btn = pack_btns.addButton(
				self.panel_step2, label=_("Download &Sound Effects Pack (~5.4 MB)")
			)
			self.dl_music_btn = pack_btns.addButton(
				self.panel_step2, label=_("Download Background &Music Pack (~44 MB)")
			)
			self.dl_sfx_btn.Bind(wx.EVT_BUTTON, lambda _e: self._trigger_pack("sfx"))
			self.dl_music_btn.Bind(wx.EVT_BUTTON, lambda _e: self._trigger_pack("music"))
			s2.addItem(pack_btns)

			self.pack_status_lbl = wx.StaticText(
				self.panel_step2,
				label=_("Status: Ready (optional — you can proceed without downloading)."),
			)
			self.pack_status_lbl.Wrap(520)
			s2.addItem(self.pack_status_lbl)
			self.panel_step2.SetSizer(s2.sizer)
			root_sizer.Add(self.panel_step2, proportion=1, flag=wx.ALL | wx.EXPAND, border=10)

			# --- Step 3 Panel: Broadcast Style, Morning Briefing & Quiet Hours ---
			self.panel_step3 = wx.Panel(self)
			s3 = guiHelper.BoxSizerHelper(self.panel_step3, orientation=wx.VERTICAL)
			lbl3 = wx.StaticText(
				self.panel_step3,
				label=_(
					"Step 3 of 3: Personalize your radio presentation style, morning briefing, quiet hours, and automatic updates."
				),
			)
			lbl3.Wrap(520)
			s3.addItem(lbl3)

			self._style_choices = [
				("single", _("Single Announcer (Classic Broadcast)")),
				("dialogue", _("Two-Host Radio Dialogue (Host + Meteorologist)")),
			]
			self.broadcast_style_choice = s3.addLabeledControl(
				_("&Broadcast presentation style:"),
				wx.Choice,
				choices=[lbl for _k, lbl in self._style_choices],
			)
			st_keys = [k for k, _ in self._style_choices]
			cur_style = getattr(self._store, "broadcast_style", "single")
			self.broadcast_style_choice.SetSelection(
				st_keys.index(cur_style) if cur_style in st_keys else 0
			)

			self.morning_chk = s3.addItem(
				wx.CheckBox(
					self.panel_step3,
					label=_("Enable automatic &Morning Briefing once per day"),
				)
			)
			self.morning_chk.SetValue(bool(self._store.morning_briefing_enabled))

			self.quiet_chk = s3.addItem(
				wx.CheckBox(
					self.panel_step3,
					label=_("Enable &Quiet Hours (23:00–07:00) to silence non-critical alerts"),
				)
			)
			self.quiet_chk.SetValue(bool(getattr(self._store, "quiet_hours_enabled", False)))

			self.autoupdate_chk = s3.addItem(
				wx.CheckBox(
					self.panel_step3,
					label=_("Automatically check for &add-on updates on GitHub"),
				)
			)
			self.autoupdate_chk.SetValue(bool(self._store.auto_check_updates))

			self.panel_step3.SetSizer(s3.sizer)
			root_sizer.Add(self.panel_step3, proportion=1, flag=wx.ALL | wx.EXPAND, border=10)

			# --- Navigation Buttons ---
			nav_btns = guiHelper.ButtonHelper(wx.HORIZONTAL)
			self.back_btn = nav_btns.addButton(self, label=_("< &Back"))
			self.next_btn = nav_btns.addButton(self, label=_("&Next >"))
			self.finish_btn = nav_btns.addButton(self, wx.ID_OK, label=_("&Finish"))
			self.skip_btn = nav_btns.addButton(self, wx.ID_CANCEL, label=_("S&kip Setup"))
			root_sizer.Add(nav_btns.sizer, flag=wx.ALL | wx.ALIGN_RIGHT, border=10)

			self.back_btn.Bind(wx.EVT_BUTTON, lambda _e: self._set_step(self._step - 1))
			self.next_btn.Bind(wx.EVT_BUTTON, lambda _e: self._set_step(self._step + 1))
			self.finish_btn.Bind(wx.EVT_BUTTON, self._on_finish)
			self.skip_btn.Bind(wx.EVT_BUTTON, self._on_skip)
			self.SetEscapeId(wx.ID_CANCEL)

			self.SetSizer(root_sizer)
			self._set_step(0)
			self.Fit()
			self.CentreOnScreen()
			bind_f1_help(self)

		def _set_step(self, step_idx: int) -> None:
			self._step = max(0, min(2, int(step_idx)))
			self.panel_step1.Show(self._step == 0)
			self.panel_step2.Show(self._step == 1)
			self.panel_step3.Show(self._step == 2)

			titles = (
				_("Step 1 of 3 — Your Location & Language"),
				_("Step 2 of 3 — Optional High-Fidelity Audio Packs"),
				_("Step 3 of 3 — Broadcast Style & Quiet Hours"),
			)
			self.step_header.SetLabel(titles[self._step])
			self.back_btn.Enable(self._step > 0)
			self.next_btn.Show(self._step < 2)
			self.finish_btn.Show(self._step == 2)
			if self._step < 2:
				self.next_btn.SetDefault()
			else:
				self.finish_btn.SetDefault()
			self.Layout()
			self.Fit()
			if ui is not None:
				try:
					ui.message(titles[self._step])
				except Exception:
					pass
			if self._step == 0:
				self.city_query_ctrl.SetFocus()
			elif self._step == 1:
				self.dl_sfx_btn.SetFocus()
			else:
				self.broadcast_style_choice.SetFocus()

		def _on_click_auto_detect(self, _event: wx.Event) -> None:
			if self._on_auto_detect is not None:
				self._on_auto_detect()

		def _on_search_city(self, _event: wx.Event) -> None:
			query = self.city_query_ctrl.GetValue().strip()
			if not query:
				if ui is not None:
					ui.message(_("Please enter a city name to search."))
				return
			self.search_btn.Enable(False)

			def _worker() -> None:
				try:
					results = self._client.search_locations(query, count=8)
				except Exception:
					results = []

				def _update() -> None:
					if not self:
						return
					self.search_btn.Enable(True)
					self._search_results = list(results or [])
					self.results_list.Clear()
					for item in self._search_results:
						lbl = f"{item.name}"
						if getattr(item, "admin1", ""):
							lbl += f", {item.admin1}"
						if getattr(item, "country", ""):
							lbl += f", {item.country}"
						self.results_list.Append(lbl)
					if self._search_results:
						self.results_list.SetSelection(0)
						self.results_list.SetFocus()
					elif ui is not None:
						ui.message(_("No matching cities were found."))

				wx.CallAfter(_update)

			threading.Thread(target=_worker, daemon=True).start()

		def _trigger_pack(self, pack_id: str) -> None:
			if self._on_download_pack is None:
				return

			def _on_status(msg: str) -> None:
				def _set_lbl() -> None:
					if self:
						self.pack_status_lbl.SetLabel(msg)

				wx.CallAfter(_set_lbl)

			self._on_download_pack(pack_id, _on_status)

		def _on_finish(self, _event: wx.Event) -> None:
			sel_idx = self.results_list.GetSelection()
			if 0 <= sel_idx < len(self._search_results):
				geo = self._search_results[sel_idx]
				try:
					self._store.add_location(
						name=geo.name,
						latitude=geo.latitude,
						longitude=geo.longitude,
						country=getattr(geo, "country", ""),
						admin1=getattr(geo, "admin1", ""),
						timezone=getattr(geo, "timezone", "auto"),
						set_as_default=True,
					)
				except Exception:
					pass

			t_idx = self.temp_choice.GetSelection()
			if 0 <= t_idx < len(self._temp_choices):
				self._store.temperature_unit = self._temp_choices[t_idx][0]
			l_idx = self.lang_choice.GetSelection()
			if 0 <= l_idx < len(self._lang_choices):
				self._store.report_language = self._lang_choices[l_idx][0]
			s_idx = self.broadcast_style_choice.GetSelection()
			if 0 <= s_idx < len(self._style_choices):
				self._store.broadcast_style = self._style_choices[s_idx][0]
			self._store.morning_briefing_enabled = bool(self.morning_chk.GetValue())
			self._store.quiet_hours_enabled = bool(self.quiet_chk.GetValue())
			self._store.auto_check_updates = bool(self.autoupdate_chk.GetValue())
			self._store.first_run_completed = True
			self.EndModal(wx.ID_OK)

		def _on_skip(self, _event: wx.Event) -> None:
			self._store.first_run_completed = True
			self.EndModal(wx.ID_CANCEL)

else:
	FirstRunWizardDialog = None  # type: ignore
