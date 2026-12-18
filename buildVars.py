# -*- coding: UTF-8 -*-
"""NVDA add-on build variables for Global Weather Models."""

import importlib.util
import os

_ADDON_META_PATH = os.path.join(
	os.path.dirname(os.path.abspath(__file__)),
	"addon",
	"globalPlugins",
	"globalWeatherModels",
	"addon_meta.py",
)
_ADDON_META_SPEC = importlib.util.spec_from_file_location("_gwm_addon_meta", _ADDON_META_PATH)
_addon_meta = importlib.util.module_from_spec(_ADDON_META_SPEC)
_ADDON_META_SPEC.loader.exec_module(_addon_meta)


def _(arg):
	return arg


addon_info = {
	"addon_name": _addon_meta.ADDON_NAME,
	"addon_summary": _("Global Weather Models"),
	"addon_description": _(
		"Monitor worldwide weather and local/global earthquakes: 8-direction audio radar nowcasting, "
		"dual-source USGS & EMSC earthquake & tsunami monitor with historical archive since 1900, "
		"daily activity indexes, a searchable Command Hub, ERA5 Historical Weather Archives since 1940 "
		"(with synoptic cause reconstruction), Pre-1940 NOAA GHCN-Daily ground station records, "
		"coastal Tides and Marine Waves, live Moon Distance, Hijri Calendar dates, Solar & Lunar Eclipses, "
		"TV/radio-grade broadcast bulletins with online human neural & AI announcer voices "
		"(Edge TTS, Gemini 3.8 TTS, ElevenLabs) and 44.1/48 kHz Stereo background music, "
		"14-day Ensembles, Run-to-Run model diffs & 10-year climate normals, "
		"Gemini AI weather journalism & Q&A, automatic Morning Briefings, "
		"Travel Route Planner, air quality & dust storms, severe alerts, "
		"and musical audio curve sonification via Open-Meteo."
	),
	"addon_version": _addon_meta.ADDON_VERSION,
	"addon_author": "Global Weather Models Contributors",
	"addon_url": _addon_meta.ADDON_GITHUB_URL,
	"addon_sourceURL": _addon_meta.ADDON_GITHUB_URL,
	"addon_docFileName": "readme.html",
	"addon_minimumNVDAVersion": "2024.1.0",
	"addon_lastTestedNVDAVersion": "2026.1.0",
	"addon_updateChannel": None,
	"addon_license": "GPL v2",
	"addon_licenseURL": "https://www.gnu.org/licenses/gpl-2.0.html",
}

pythonSources = [
	"addon/globalPlugins/globalWeatherModels/*.py",
]

i18nSources = pythonSources + ["buildVars.py"]

excludedFiles = []

baseLanguage = "en"

markdownExtensions = [
	"markdown.extensions.tables",
	"markdown.extensions.toc",
	"markdown.extensions.nl2br",
	"markdown.extensions.attr_list",
]
