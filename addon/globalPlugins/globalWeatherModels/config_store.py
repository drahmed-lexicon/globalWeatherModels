# -*- coding: utf-8 -*-
"""Configuration and saved locations persistence for Global Weather Models NVDA add-on."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
import threading
import uuid
from typing import Any, Dict, List, Optional

try:
	import config  # type: ignore
	import globalVars  # type: ignore
	HAS_NVDA_CONFIG = True
except ImportError:
	config = None  # type: ignore
	globalVars = None  # type: ignore
	HAS_NVDA_CONFIG = False

try:
	from .secret_store import protect_secret, unprotect_secret
except Exception:  # pragma: no cover
	def protect_secret(value: str) -> str:  # type: ignore
		return ""

	def unprotect_secret(value: str) -> str:  # type: ignore
		return ""

CONF_SECTION = "globalWeatherModels"

CONF_SPEC: Dict[str, str] = {
	"defaultModel": 'string(default="best_match")',
	"activeModel": 'string(default="best_match")',
	"comparisonModels": 'string(default="ecmwf_ifs025,gfs_global,icon_global")',
	"temperatureUnit": 'option("celsius", "fahrenheit", default="celsius")',
	"windSpeedUnit": 'option("kmh", "ms", "kn", "mph", default="kmh")',
	"pressureUnit": 'option("hpa", "mmhg", default="hpa")',
	"precipitationUnit": 'option("mm", "inch", default="mm")',
	"hourlyHours": "integer(default=24, min=24, max=48)",
	"speechVerbosity": 'option("brief", "detailed", default="brief")',
	"playWaitTones": "boolean(default=True)",
	"weatherSoundsEnabled": "boolean(default=True)",
	"weatherSoundVolume": 'option("low", "medium", "high", default="medium")',
	"weatherSoundDuration": 'option("short", "medium", "long", default="medium")',
	"windSoundThresholdKmh": "integer(default=35, min=10, max=150)",
	"alertsEnabled": "boolean(default=True)",
	"alertIntervalMinutes": "integer(default=60, min=30, max=180)",
	"alertScope": 'option("active", "all", default="active")',
	"sonificationSpeed": 'option("fast", "medium", default="fast")',
	"narratorEnabled": "boolean(default=True)",
	"narratorVoiceAr": 'string(default="ar-SA-HamedNeural")',
	"narratorVoiceEn": 'string(default="en-US-AndrewNeural")',
	"narratorRatePct": "integer(default=0, min=-20, max=40)",
	"narratorVolumePct": "integer(default=90, min=10, max=100)",
	"narratorAmbienceMode": 'option("none", "intro", "bed", default="intro")',
	"narratorProvider": 'option("edge", "gemini", "elevenlabs", default="edge")',
	"geminiApiKeyProtected": 'string(default="")',
	"geminiModel": 'string(default="gemini-3.8-flash-tts")',
	"geminiVoice": 'string(default="Kore")',
	"geminiVoiceAr": 'string(default="Kore")',
	"geminiVoiceEn": 'string(default="Kore")',
	"geminiStyle": 'string(default="broadcast")',
	"elevenLabsApiKeyProtected": 'string(default="")',
	"elevenLabsVoiceId": 'string(default="")',
	"elevenLabsModel": 'string(default="eleven_multilingual_v2")',
	"musicMode": 'option("off", "news", "calm", "severe", "smart", default="smart")',
	"musicTrackNews": 'string(default="Placeit_World_01")',
	"musicTrackCalm": 'string(default="Serene_View")',
	"musicTrackSevere": 'string(default="Vastness")',
	"musicIntroVolumePct": "integer(default=50, min=15, max=90)",
	"musicDuckVolumePct": "integer(default=12, min=3, max=40)",
	"musicIntroOutroEnabled": "boolean(default=True)",
	"musicWeatherIntroEnabled": "boolean(default=True)",
	"ensembleModel": 'option("auto", "ecmwf_ifs025", "gfs_seamless", "icon_seamless", "gem_global", default="auto")',
	"includeRunDiffInBulletin": "boolean(default=True)",
	"aiAnalystEnabled": "boolean(default=False)",
	"aiAnalystModel": 'string(default="gemini-3.8-flash")',
	"morningBriefingEnabled": "boolean(default=False)",
	"morningStartHour": "integer(default=5, min=0, max=23)",
	"morningEndHour": "integer(default=11, min=1, max=24)",
	"morningDeliveryMode": 'option("nvda", "narrator", "narrator_music", default="narrator_music")',
	"lastMorningBriefingDate": 'string(default="")',
	"eclipseAlertsEnabled": "boolean(default=True)",
	"activityIndexesInReports": 'string(default="driving,respiratory,outdoor")',
	"includeActivityInMorning": "boolean(default=True)",
	"includeActivityInDetailed": "boolean(default=True)",
	"radarRadiusKm": "integer(default=40, min=20, max=80)",
	"autoCheckUpdates": "boolean(default=True)",
	"updateGithubRepo": 'string(default="")',
	"lastUpdateCheckTs": "integer(default=0, min=0)",
	"skippedUpdateVersion": 'string(default="")',
	"earthquakeSource": 'option("both", "usgs", "emsc", default="both")',
	"earthquakeRadiusKm": "integer(default=500, min=50, max=2000)",
	"earthquakeNearbyAlertsEnabled": "boolean(default=True)",
	"earthquakeMinAlertMag": 'string(default="3.5")',
	"earthquakeGlobalAlertsEnabled": "boolean(default=True)",
	"autoDetectLocationOnStartup": "boolean(default=False)",
	"spaceWeatherAlertsEnabled": "boolean(default=False)",
	"autoSelectAccurateModel": "boolean(default=False)",
	"disasterAlertsEnabled": "boolean(default=False)",
	"prayerMethod": 'option("egypt", "umm_al_qura", "mwl", "isna", default="egypt")',
	"prayerAsrMadhhab": 'option("standard", "hanafi", default="standard")',
	"speechTemplatePreset": 'option("ultra_brief", "balanced", "detailed", "meteorological", "custom", default="balanced")',
	"customSpeechTemplate": 'string(default="{city}: {condition}, {temp}, {wind}, {humidity}")',
	"brailleCompactMode": "boolean(default=True)",
	"prayerAlertsEnabled": "boolean(default=False)",
	"prayerAlertLeadMinutes": "integer(default=0, min=0, max=10)",
	"twilightAlertsEnabled": "boolean(default=False)",
	"podcastEnabled": "boolean(default=False)",
	"podcastTimeHm": 'string(default="07:00")',
	"podcastOutputDir": 'string(default="")',
	"podcastIncludeMusic": "boolean(default=True)",
	"podcastMaxEpisodes": "integer(default=7, min=1, max=60)",
	"podcastNotifyOnReady": "boolean(default=True)",
	"lastPodcastDate": 'string(default="")',
	"lastRegionalPresetId": 'string(default="egypt")',
	"lastRegionalPeriod": 'option("today", "tomorrow", "today_tomorrow", default="today_tomorrow")',
	"broadcastStyle": 'option("single", "dialogue", default="single")',
	"dialogueAnalystVoiceAr": 'string(default="ar-SA-ZariyahNeural")',
	"dialogueAnalystVoiceEn": 'string(default="en-US-AvaNeural")',
	"includeOnThisDayInBulletin": "boolean(default=True)",
	"includeOnThisDayInMorning": "boolean(default=True)",
	"firstRunCompleted": "boolean(default=False)",
	"quietHoursEnabled": "boolean(default=False)",
	"quietHoursStart": 'string(default="23:00")',
	"quietHoursEnd": 'string(default="07:00")',
	"quietHoursAllowCritical": "boolean(default=True)",
	"quietHoursMutePrayer": "boolean(default=False)",
	"reportLanguage": 'option("auto", "ar", "en", "es", "fr", "tr", default="auto")',
	"activeLocationId": 'string(default="")',
}

DEFAULTS: Dict[str, Any] = {
	"defaultModel": "best_match",
	"activeModel": "best_match",
	"comparisonModels": "ecmwf_ifs025,gfs_global,icon_global",
	"temperatureUnit": "celsius",
	"windSpeedUnit": "kmh",
	"pressureUnit": "hpa",
	"precipitationUnit": "mm",
	"hourlyHours": 24,
	"speechVerbosity": "brief",
	"playWaitTones": True,
	"weatherSoundsEnabled": True,
	"weatherSoundVolume": "medium",
	"weatherSoundDuration": "medium",
	"windSoundThresholdKmh": 35,
	"alertsEnabled": True,
	"alertIntervalMinutes": 60,
	"alertScope": "active",
	"sonificationSpeed": "fast",
	"narratorEnabled": True,
	"narratorVoiceAr": "ar-SA-HamedNeural",
	"narratorVoiceEn": "en-US-AndrewNeural",
	"narratorRatePct": 0,
	"narratorVolumePct": 90,
	"narratorAmbienceMode": "intro",
	"narratorProvider": "edge",
	"geminiApiKeyProtected": "",
	"geminiModel": "gemini-3.8-flash-tts",
	"geminiVoice": "Kore",
	"geminiVoiceAr": "Kore",
	"geminiVoiceEn": "Kore",
	"geminiStyle": "broadcast",
	"elevenLabsApiKeyProtected": "",
	"elevenLabsVoiceId": "",
	"elevenLabsModel": "eleven_multilingual_v2",
	"musicMode": "smart",
	"musicTrackNews": "Placeit_World_01",
	"musicTrackCalm": "Serene_View",
	"musicTrackSevere": "Vastness",
	"musicIntroVolumePct": 50,
	"musicDuckVolumePct": 12,
	"musicIntroOutroEnabled": True,
	"musicWeatherIntroEnabled": True,
	"ensembleModel": "auto",
	"includeRunDiffInBulletin": True,
	"aiAnalystEnabled": False,
	"aiAnalystModel": "gemini-3.8-flash",
	"morningBriefingEnabled": False,
	"morningStartHour": 5,
	"morningEndHour": 11,
	"morningDeliveryMode": "narrator_music",
	"lastMorningBriefingDate": "",
	"eclipseAlertsEnabled": True,
	"activityIndexesInReports": "driving,respiratory,outdoor",
	"includeActivityInMorning": True,
	"includeActivityInDetailed": True,
	"radarRadiusKm": 40,
	"autoCheckUpdates": True,
	"updateGithubRepo": "",
	"lastUpdateCheckTs": 0,
	"skippedUpdateVersion": "",
	"earthquakeSource": "both",
	"earthquakeRadiusKm": 500,
	"earthquakeNearbyAlertsEnabled": True,
	"earthquakeMinAlertMag": "3.5",
	"earthquakeGlobalAlertsEnabled": True,
	"autoDetectLocationOnStartup": False,
	"spaceWeatherAlertsEnabled": False,
	"autoSelectAccurateModel": False,
	"disasterAlertsEnabled": False,
	"prayerMethod": "egypt",
	"prayerAsrMadhhab": "standard",
	"speechTemplatePreset": "balanced",
	"customSpeechTemplate": "{city}: {condition}, {temp}, {wind}, {humidity}",
	"brailleCompactMode": True,
	"prayerAlertsEnabled": False,
	"prayerAlertLeadMinutes": 0,
	"twilightAlertsEnabled": False,
	"podcastEnabled": False,
	"podcastTimeHm": "07:00",
	"podcastOutputDir": "",
	"podcastIncludeMusic": True,
	"podcastMaxEpisodes": 7,
	"podcastNotifyOnReady": True,
	"lastPodcastDate": "",
	"lastRegionalPresetId": "egypt",
	"lastRegionalPeriod": "today_tomorrow",
	"broadcastStyle": "single",
	"dialogueAnalystVoiceAr": "ar-SA-ZariyahNeural",
	"dialogueAnalystVoiceEn": "en-US-AvaNeural",
	"includeOnThisDayInBulletin": True,
	"includeOnThisDayInMorning": True,
	"firstRunCompleted": False,
	"quietHoursEnabled": False,
	"quietHoursStart": "23:00",
	"quietHoursEnd": "07:00",
	"quietHoursAllowCritical": True,
	"quietHoursMutePrayer": False,
	"reportLanguage": "auto",
	"activeLocationId": "",
}

VALID_ARABIC_VOICES = (
	"ar-SA-HamedNeural",
	"ar-SA-ZariyahNeural",
	"ar-EG-ShakirNeural",
	"ar-EG-SalmaNeural",
)

VALID_ENGLISH_VOICES = (
	"en-US-AndrewNeural",
	"en-US-AvaNeural",
	"en-GB-RyanNeural",
	"en-GB-SoniaNeural",
)

VALID_GEMINI_VOICES = (
	"Kore",
	"Charon",
	"Aoede",
	"Puck",
	"Fenrir",
	"Leda",
	"Orus",
	"Zephyr",
	"Schedar",
	"Sadaltager",
)

VALID_GEMINI_MODELS = (
	"gemini-3.8-flash-tts",
	"gemini-3.8-flash-lite-tts",
)

VALID_GEMINI_STYLES = (
	"neutral",
	"broadcast",
	"energetic",
	"calm",
)

VALID_ELEVENLABS_MODELS = (
	"eleven_multilingual_v2",
	"eleven_flash_v2_5",
)

VALID_MUSIC_MODES = (
	"off",
	"news",
	"calm",
	"severe",
	"smart",
)

VALID_ENSEMBLE_MODELS = (
	"auto",
	"ecmwf_ifs025",
	"gfs_seamless",
	"icon_seamless",
	"gem_global",
)

VALID_AI_ANALYST_MODELS = (
	"gemini-3.8-flash",
	"gemini-3.5-flash-lite",
	"gemini-4-argon",
)

VALID_MORNING_DELIVERY_MODES = (
	"nvda",
	"narrator",
	"narrator_music",
)

VALID_MODELS = (
	"best_match",
	"ecmwf_ifs025",
	"gfs_global",
	"icon_global",
	"gem_global",
	"jma_seamless",
	"ukmo_seamless",
)


@dataclass
class SavedLocation:
	"""Represents a saved geographic location (from geocoding search or manual coordinates)."""

	id: str
	name: str
	latitude: float
	longitude: float
	country: str = ""
	admin1: str = ""
	timezone: str = "auto"
	is_default: bool = False

	def display_name(self, include_coords: bool = False) -> str:
		parts = [self.name.strip()]
		if self.admin1 and self.admin1.strip() and self.admin1.strip() != self.name.strip():
			parts.append(self.admin1.strip())
		if self.country and self.country.strip():
			parts.append(self.country.strip())
		label = ", ".join(p for p in parts if p)
		if include_coords or (not self.admin1 and not self.country):
			return f"{label} ({self.latitude:.4f}, {self.longitude:.4f})"
		return label

	def to_dict(self) -> Dict[str, Any]:
		return asdict(self)

	@classmethod
	def from_dict(cls, data: Dict[str, Any]) -> "SavedLocation":
		return cls(
			id=str(data.get("id") or uuid.uuid4().hex[:12]),
			name=str(data.get("name") or "Location").strip(),
			latitude=float(data["latitude"]),
			longitude=float(data["longitude"]),
			country=str(data.get("country") or "").strip(),
			admin1=str(data.get("admin1") or "").strip(),
			timezone=str(data.get("timezone") or "auto").strip() or "auto",
			is_default=bool(data.get("is_default", False)),
		)


def register_nvda_config_spec() -> None:
	"""Registers the globalWeatherModels section into NVDA's config.conf.spec."""
	if HAS_NVDA_CONFIG and config is not None:
		config.conf.spec[CONF_SECTION] = CONF_SPEC


def _resolve_default_storage_dir() -> Optional[str]:
	if HAS_NVDA_CONFIG and globalVars is not None:
		app_args = getattr(globalVars, "appArgs", None)
		cfg_path = getattr(app_args, "configPath", None)
		if cfg_path and os.path.isdir(cfg_path):
			return str(cfg_path)
	if HAS_NVDA_CONFIG and config is not None and hasattr(config, "getUserDefaultConfigPath"):
		try:
			cfg_path = config.getUserDefaultConfigPath()
			if cfg_path and os.path.isdir(cfg_path):
				return str(cfg_path)
		except Exception:
			pass
	return None


class ConfigStore:
	"""Manages add-on settings via NVDA config.conf (with test fallback) and UTF-8 JSON location storage."""

	LOCATIONS_FILENAME = "globalWeatherModels_locations.json"

	def __init__(self, storage_dir: Optional[str] = None, use_nvda_conf: Optional[bool] = None) -> None:
		self._lock = threading.RLock()
		self._use_nvda_conf = HAS_NVDA_CONFIG if use_nvda_conf is None else (use_nvda_conf and HAS_NVDA_CONFIG)
		if self._use_nvda_conf:
			register_nvda_config_spec()
		self._memory_conf: Dict[str, Any] = dict(DEFAULTS)
		self._storage_dir = storage_dir if storage_dir is not None else _resolve_default_storage_dir()
		self._locations: List[SavedLocation] = []
		self._load_locations()
		self._ensure_active_and_default_consistency()

	@property
	def storage_dir(self) -> Optional[str]:
		return self._storage_dir

	@property
	def locations_file_path(self) -> Optional[str]:
		if not self._storage_dir:
			return None
		return os.path.join(self._storage_dir, self.LOCATIONS_FILENAME)

	def _section(self) -> Any:
		if self._use_nvda_conf and config is not None:
			register_nvda_config_spec()
			return config.conf[CONF_SECTION]
		return self._memory_conf

	def get(self, key: str) -> Any:
		with self._lock:
			sec = self._section()
			try:
				val = sec[key]
			except Exception:
				val = DEFAULTS.get(key)
			expected = DEFAULTS.get(key)
			if isinstance(expected, bool) and not isinstance(val, bool):
				return str(val).lower() in ("true", "1", "yes")
			if isinstance(expected, int) and not isinstance(expected, bool):
				try:
					return int(val)
				except (TypeError, ValueError):
					return expected
			return val

	def set(self, key: str, value: Any) -> None:
		with self._lock:
			sec = self._section()
			sec[key] = value

	# --- Model preferences ---

	@property
	def default_model(self) -> str:
		val = str(self.get("defaultModel") or "best_match")
		return val if val in VALID_MODELS else "best_match"

	@default_model.setter
	def default_model(self, model_id: str) -> None:
		if model_id not in VALID_MODELS:
			raise ValueError(f"Unsupported weather model: {model_id}")
		self.set("defaultModel", model_id)

	@property
	def active_model(self) -> str:
		val = str(self.get("activeModel") or self.default_model)
		return val if val in VALID_MODELS else self.default_model

	@active_model.setter
	def active_model(self, model_id: str) -> None:
		if model_id not in VALID_MODELS:
			raise ValueError(f"Unsupported weather model: {model_id}")
		self.set("activeModel", model_id)

	def cycle_model(self, step: int = 1) -> str:
		with self._lock:
			current = self.active_model
			idx = VALID_MODELS.index(current) if current in VALID_MODELS else 0
			new_model = VALID_MODELS[(idx + step) % len(VALID_MODELS)]
			self.active_model = new_model
			return new_model

	@property
	def comparison_models(self) -> List[str]:
		raw = str(self.get("comparisonModels") or "")
		models = [m.strip() for m in raw.split(",") if m.strip() in VALID_MODELS]
		seen: List[str] = []
		for m in models:
			if m not in seen:
				seen.append(m)
		if len(seen) < 2:
			return ["ecmwf_ifs025", "gfs_global", "icon_global"]
		return seen

	@comparison_models.setter
	def comparison_models(self, models: List[str]) -> None:
		valid = []
		for m in models:
			if m in VALID_MODELS and m not in valid:
				valid.append(m)
		if len(valid) < 2:
			raise ValueError("At least two models are required for model comparison.")
		self.set("comparisonModels", ",".join(valid))

	# --- Unit and UX preferences ---

	@property
	def temperature_unit(self) -> str:
		val = str(self.get("temperatureUnit") or "celsius")
		return val if val in ("celsius", "fahrenheit") else "celsius"

	@temperature_unit.setter
	def temperature_unit(self, value: str) -> None:
		if value not in ("celsius", "fahrenheit"):
			raise ValueError(f"Invalid temperature unit: {value}")
		self.set("temperatureUnit", value)

	@property
	def wind_speed_unit(self) -> str:
		val = str(self.get("windSpeedUnit") or "kmh")
		return val if val in ("kmh", "ms", "kn", "mph") else "kmh"

	@wind_speed_unit.setter
	def wind_speed_unit(self, value: str) -> None:
		if value not in ("kmh", "ms", "kn", "mph"):
			raise ValueError(f"Invalid wind speed unit: {value}")
		self.set("windSpeedUnit", value)

	@property
	def pressure_unit(self) -> str:
		val = str(self.get("pressureUnit") or "hpa")
		return val if val in ("hpa", "mmhg") else "hpa"

	@pressure_unit.setter
	def pressure_unit(self, value: str) -> None:
		if value not in ("hpa", "mmhg"):
			raise ValueError(f"Invalid pressure unit: {value}")
		self.set("pressureUnit", value)

	@property
	def precipitation_unit(self) -> str:
		val = str(self.get("precipitationUnit") or "mm")
		return val if val in ("mm", "inch") else "mm"

	@precipitation_unit.setter
	def precipitation_unit(self, value: str) -> None:
		if value not in ("mm", "inch"):
			raise ValueError(f"Invalid precipitation unit: {value}")
		self.set("precipitationUnit", value)

	@property
	def hourly_hours(self) -> int:
		val = int(self.get("hourlyHours") or 24)
		return 48 if val >= 48 else 24

	@hourly_hours.setter
	def hourly_hours(self, value: int) -> None:
		self.set("hourlyHours", 48 if int(value) >= 48 else 24)

	@property
	def speech_verbosity(self) -> str:
		val = str(self.get("speechVerbosity") or "brief")
		return val if val in ("brief", "detailed") else "brief"

	@speech_verbosity.setter
	def speech_verbosity(self, value: str) -> None:
		if value not in ("brief", "detailed"):
			raise ValueError(f"Invalid speech verbosity: {value}")
		self.set("speechVerbosity", value)

	@property
	def play_wait_tones(self) -> bool:
		return bool(self.get("playWaitTones"))

	@play_wait_tones.setter
	def play_wait_tones(self, value: bool) -> None:
		self.set("playWaitTones", bool(value))

	@property
	def weather_sounds_enabled(self) -> bool:
		return bool(self.get("weatherSoundsEnabled"))

	@weather_sounds_enabled.setter
	def weather_sounds_enabled(self, value: bool) -> None:
		self.set("weatherSoundsEnabled", bool(value))

	def toggle_weather_sounds(self) -> bool:
		with self._lock:
			new_state = not self.weather_sounds_enabled
			self.weather_sounds_enabled = new_state
			return new_state

	@property
	def weather_sound_volume(self) -> str:
		val = str(self.get("weatherSoundVolume") or "medium")
		return val if val in ("low", "medium", "high") else "medium"

	@weather_sound_volume.setter
	def weather_sound_volume(self, value: str) -> None:
		if value not in ("low", "medium", "high"):
			raise ValueError(f"Invalid weather sound volume: {value}")
		self.set("weatherSoundVolume", value)

	@property
	def weather_sound_duration(self) -> str:
		val = str(self.get("weatherSoundDuration") or "medium")
		return val if val in ("short", "medium", "long") else "medium"

	@weather_sound_duration.setter
	def weather_sound_duration(self, value: str) -> None:
		if value not in ("short", "medium", "long"):
			raise ValueError(f"Invalid weather sound duration: {value}")
		self.set("weatherSoundDuration", value)

	@property
	def wind_sound_threshold_kmh(self) -> int:
		try:
			val = int(self.get("windSoundThresholdKmh") or 35)
		except (TypeError, ValueError):
			val = 35
		return max(10, min(150, val))

	@wind_sound_threshold_kmh.setter
	def wind_sound_threshold_kmh(self, value: int) -> None:
		val = int(value)
		if not (10 <= val <= 150):
			raise ValueError("Wind sound threshold must be between 10 and 150 km/h.")
		self.set("windSoundThresholdKmh", val)

	@property
	def alerts_enabled(self) -> bool:
		return bool(self.get("alertsEnabled"))

	@alerts_enabled.setter
	def alerts_enabled(self, value: bool) -> None:
		self.set("alertsEnabled", bool(value))

	@property
	def alert_interval_minutes(self) -> int:
		try:
			val = int(self.get("alertIntervalMinutes") or 60)
		except (TypeError, ValueError):
			val = 60
		return val if val in (30, 60, 120, 180) else 60

	@alert_interval_minutes.setter
	def alert_interval_minutes(self, value: int) -> None:
		val = int(value)
		if val not in (30, 60, 120, 180):
			raise ValueError(f"Unsupported alert check interval: {val}")
		self.set("alertIntervalMinutes", val)

	@property
	def alert_scope(self) -> str:
		val = str(self.get("alertScope") or "active")
		return val if val in ("active", "all") else "active"

	@alert_scope.setter
	def alert_scope(self, value: str) -> None:
		if value not in ("active", "all"):
			raise ValueError(f"Invalid alert scope: {value}")
		self.set("alertScope", value)

	@property
	def sonification_speed(self) -> str:
		val = str(self.get("sonificationSpeed") or "fast")
		return val if val in ("fast", "medium") else "fast"

	@sonification_speed.setter
	def sonification_speed(self, value: str) -> None:
		if value not in ("fast", "medium"):
			raise ValueError(f"Invalid sonification speed: {value}")
		self.set("sonificationSpeed", value)

	@property
	def narrator_enabled(self) -> bool:
		return bool(self.get("narratorEnabled"))

	@narrator_enabled.setter
	def narrator_enabled(self, value: bool) -> None:
		self.set("narratorEnabled", bool(value))

	@property
	def narrator_voice_ar(self) -> str:
		val = str(self.get("narratorVoiceAr") or "ar-SA-HamedNeural")
		return val if val in VALID_ARABIC_VOICES else "ar-SA-HamedNeural"

	@narrator_voice_ar.setter
	def narrator_voice_ar(self, value: str) -> None:
		if value not in VALID_ARABIC_VOICES:
			raise ValueError(f"Unsupported Edge Arabic neural voice: {value}")
		self.set("narratorVoiceAr", value)

	@property
	def narrator_voice_en(self) -> str:
		val = str(self.get("narratorVoiceEn") or "en-US-AndrewNeural")
		return val if val in VALID_ENGLISH_VOICES else "en-US-AndrewNeural"

	@narrator_voice_en.setter
	def narrator_voice_en(self, value: str) -> None:
		if value not in VALID_ENGLISH_VOICES:
			raise ValueError(f"Unsupported Edge English neural voice: {value}")
		self.set("narratorVoiceEn", value)

	@property
	def narrator_rate_pct(self) -> int:
		try:
			val = int(self.get("narratorRatePct"))
		except (TypeError, ValueError):
			val = 0
		return max(-20, min(40, val))

	@narrator_rate_pct.setter
	def narrator_rate_pct(self, value: int) -> None:
		val = int(value)
		if not (-20 <= val <= 40):
			raise ValueError("Narrator reading speed must be between -20% and +40%.")
		self.set("narratorRatePct", val)

	@property
	def narrator_volume_pct(self) -> int:
		try:
			val = int(self.get("narratorVolumePct"))
		except (TypeError, ValueError):
			val = 90
		return max(10, min(100, val))

	@narrator_volume_pct.setter
	def narrator_volume_pct(self, value: int) -> None:
		val = int(value)
		if not (10 <= val <= 100):
			raise ValueError("Narrator volume must be between 10% and 100%.")
		self.set("narratorVolumePct", val)

	@property
	def narrator_ambience_mode(self) -> str:
		val = str(self.get("narratorAmbienceMode") or "intro")
		return val if val in ("none", "intro", "bed") else "intro"

	@narrator_ambience_mode.setter
	def narrator_ambience_mode(self, value: str) -> None:
		if value not in ("none", "intro", "bed"):
			raise ValueError(f"Invalid narrator ambience mode: {value}")
		self.set("narratorAmbienceMode", value)

	# --- Speech provider selection (Edge / Gemini / ElevenLabs) ---

	@property
	def narrator_provider(self) -> str:
		val = str(self.get("narratorProvider") or "edge")
		return val if val in ("edge", "gemini", "elevenlabs") else "edge"

	@narrator_provider.setter
	def narrator_provider(self, value: str) -> None:
		if value not in ("edge", "gemini", "elevenlabs"):
			raise ValueError(f"Unsupported speech provider: {value}")
		self.set("narratorProvider", value)

	@property
	def gemini_api_key(self) -> str:
		return unprotect_secret(str(self.get("geminiApiKeyProtected") or ""))

	def set_gemini_api_key(self, plain: str) -> None:
		self.set("geminiApiKeyProtected", protect_secret((plain or "").strip()))

	@property
	def gemini_model(self) -> str:
		val = str(self.get("geminiModel") or "gemini-3.8-flash-tts").strip()
		return val if val in VALID_GEMINI_MODELS else "gemini-3.8-flash-tts"

	@gemini_model.setter
	def gemini_model(self, value: str) -> None:
		val = str(value or "").strip()
		if val not in VALID_GEMINI_MODELS:
			raise ValueError(f"Unsupported Gemini TTS model: {value}")
		self.set("geminiModel", val)

	@property
	def gemini_voice(self) -> str:
		return self.gemini_voice_ar

	@gemini_voice.setter
	def gemini_voice(self, value: str) -> None:
		self.gemini_voice_ar = value

	@property
	def gemini_voice_ar(self) -> str:
		val = str(self.get("geminiVoiceAr") or self.get("geminiVoice") or "Kore").strip()
		return val if val in VALID_GEMINI_VOICES else "Kore"

	@gemini_voice_ar.setter
	def gemini_voice_ar(self, value: str) -> None:
		val = str(value or "Kore").strip()
		val = val if val in VALID_GEMINI_VOICES else "Kore"
		self.set("geminiVoiceAr", val)
		self.set("geminiVoice", val)

	@property
	def gemini_voice_en(self) -> str:
		val = str(self.get("geminiVoiceEn") or self.get("geminiVoice") or "Kore").strip()
		return val if val in VALID_GEMINI_VOICES else "Kore"

	@gemini_voice_en.setter
	def gemini_voice_en(self, value: str) -> None:
		val = str(value or "Kore").strip()
		val = val if val in VALID_GEMINI_VOICES else "Kore"
		self.set("geminiVoiceEn", val)

	@property
	def gemini_style(self) -> str:
		val = str(self.get("geminiStyle") or "broadcast").strip()
		return val if val in VALID_GEMINI_STYLES else "broadcast"

	@gemini_style.setter
	def gemini_style(self, value: str) -> None:
		val = str(value or "broadcast").strip()
		if val not in VALID_GEMINI_STYLES:
			raise ValueError(f"Unsupported Gemini voice style: {value}")
		self.set("geminiStyle", val)

	@property
	def elevenlabs_api_key(self) -> str:
		return unprotect_secret(str(self.get("elevenLabsApiKeyProtected") or ""))

	def set_elevenlabs_api_key(self, plain: str) -> None:
		self.set("elevenLabsApiKeyProtected", protect_secret((plain or "").strip()))

	@property
	def elevenlabs_voice_id(self) -> str:
		return str(self.get("elevenLabsVoiceId") or "").strip()

	@elevenlabs_voice_id.setter
	def elevenlabs_voice_id(self, value: str) -> None:
		self.set("elevenLabsVoiceId", (value or "").strip())

	@property
	def elevenlabs_model(self) -> str:
		val = str(self.get("elevenLabsModel") or "eleven_multilingual_v2").strip()
		return val if val in VALID_ELEVENLABS_MODELS else "eleven_multilingual_v2"

	@elevenlabs_model.setter
	def elevenlabs_model(self, value: str) -> None:
		val = str(value or "").strip()
		if val not in VALID_ELEVENLABS_MODELS:
			raise ValueError(f"Unsupported ElevenLabs model: {value}")
		self.set("elevenLabsModel", val)

	# --- Broadcast Bulletin Background Music (v1.6.0) ---

	@property
	def music_mode(self) -> str:
		val = str(self.get("musicMode") or "smart").strip().lower()
		return val if val in VALID_MUSIC_MODES else "smart"

	@music_mode.setter
	def music_mode(self, value: str) -> None:
		val = str(value or "").strip().lower()
		if val not in VALID_MUSIC_MODES:
			raise ValueError(f"Invalid broadcast music mode: {value}")
		self.set("musicMode", val)

	@property
	def music_track_news(self) -> str:
		return str(self.get("musicTrackNews") or "Placeit_World_01").strip() or "Placeit_World_01"

	@music_track_news.setter
	def music_track_news(self, value: str) -> None:
		self.set("musicTrackNews", str(value or "Placeit_World_01").strip() or "Placeit_World_01")

	@property
	def music_track_calm(self) -> str:
		return str(self.get("musicTrackCalm") or "Serene_View").strip() or "Serene_View"

	@music_track_calm.setter
	def music_track_calm(self, value: str) -> None:
		self.set("musicTrackCalm", str(value or "Serene_View").strip() or "Serene_View")

	@property
	def music_track_severe(self) -> str:
		return str(self.get("musicTrackSevere") or "Vastness").strip() or "Vastness"

	@music_track_severe.setter
	def music_track_severe(self, value: str) -> None:
		self.set("musicTrackSevere", str(value or "Vastness").strip() or "Vastness")

	@property
	def music_intro_volume_pct(self) -> int:
		try:
			val = int(self.get("musicIntroVolumePct"))
		except (TypeError, ValueError):
			val = 50
		return max(15, min(90, val))

	@music_intro_volume_pct.setter
	def music_intro_volume_pct(self, value: int) -> None:
		val = int(value)
		if not (15 <= val <= 90):
			raise ValueError("Music intro volume must be between 15% and 90%.")
		self.set("musicIntroVolumePct", val)

	@property
	def music_duck_volume_pct(self) -> int:
		try:
			val = int(self.get("musicDuckVolumePct"))
		except (TypeError, ValueError):
			val = 12
		return max(3, min(40, val))

	@music_duck_volume_pct.setter
	def music_duck_volume_pct(self, value: int) -> None:
		val = int(value)
		if not (3 <= val <= 40):
			raise ValueError("Music ducking volume must be between 3% and 40%.")
		self.set("musicDuckVolumePct", val)

	@property
	def music_intro_outro_enabled(self) -> bool:
		return bool(self.get("musicIntroOutroEnabled"))

	@music_intro_outro_enabled.setter
	def music_intro_outro_enabled(self, value: bool) -> None:
		self.set("musicIntroOutroEnabled", bool(value))

	@property
	def music_weather_intro_enabled(self) -> bool:
		return bool(self.get("musicWeatherIntroEnabled"))

	@music_weather_intro_enabled.setter
	def music_weather_intro_enabled(self, value: bool) -> None:
		self.set("musicWeatherIntroEnabled", bool(value))

	# --- v1.7.0 Advanced Ensembles, Gemini AI Analyst & Morning Briefing ---

	@property
	def ensemble_model(self) -> str:
		val = str(self.get("ensembleModel") or "auto").strip()
		return val if val in VALID_ENSEMBLE_MODELS else "auto"

	@ensemble_model.setter
	def ensemble_model(self, value: str) -> None:
		val = str(value or "auto").strip()
		if val not in VALID_ENSEMBLE_MODELS:
			raise ValueError(f"Unsupported ensemble model: {value}")
		self.set("ensembleModel", val)

	@property
	def include_run_diff_in_bulletin(self) -> bool:
		return bool(self.get("includeRunDiffInBulletin"))

	@include_run_diff_in_bulletin.setter
	def include_run_diff_in_bulletin(self, value: bool) -> None:
		self.set("includeRunDiffInBulletin", bool(value))

	@property
	def eclipse_alerts_enabled(self) -> bool:
		val = self.get("eclipseAlertsEnabled")
		return True if val is None else bool(val)

	@eclipse_alerts_enabled.setter
	def eclipse_alerts_enabled(self, value: bool) -> None:
		self.set("eclipseAlertsEnabled", bool(value))

	@property
	def ai_analyst_enabled(self) -> bool:
		return bool(self.get("aiAnalystEnabled"))

	@ai_analyst_enabled.setter
	def ai_analyst_enabled(self, value: bool) -> None:
		self.set("aiAnalystEnabled", bool(value))

	@property
	def ai_analyst_model(self) -> str:
		val = str(self.get("aiAnalystModel") or "gemini-3.8-flash").strip()
		if val.startswith(("gemini-2.5-", "gemini-2.0-", "gemini-1.5-")):
			return "gemini-3.8-flash"
		return val if val in VALID_AI_ANALYST_MODELS else "gemini-3.8-flash"

	@ai_analyst_model.setter
	def ai_analyst_model(self, value: str) -> None:
		val = str(value or "gemini-3.8-flash").strip()
		if val.startswith(("gemini-2.5-", "gemini-2.0-", "gemini-1.5-")):
			val = "gemini-3.8-flash"
		if val not in VALID_AI_ANALYST_MODELS:
			raise ValueError(f"Unsupported Gemini analyst model: {value}")
		self.set("aiAnalystModel", val)

	@property
	def morning_briefing_enabled(self) -> bool:
		return bool(self.get("morningBriefingEnabled"))

	@morning_briefing_enabled.setter
	def morning_briefing_enabled(self, value: bool) -> None:
		self.set("morningBriefingEnabled", bool(value))

	@property
	def morning_start_hour(self) -> int:
		try:
			val = int(self.get("morningStartHour"))
		except (TypeError, ValueError):
			val = 5
		return max(0, min(23, val))

	@morning_start_hour.setter
	def morning_start_hour(self, value: int) -> None:
		val = int(value)
		if not (0 <= val <= 23):
			raise ValueError("Morning start hour must be between 0 and 23.")
		self.set("morningStartHour", val)

	@property
	def morning_end_hour(self) -> int:
		try:
			val = int(self.get("morningEndHour"))
		except (TypeError, ValueError):
			val = 11
		return max(1, min(24, val))

	@morning_end_hour.setter
	def morning_end_hour(self, value: int) -> None:
		val = int(value)
		if not (1 <= val <= 24):
			raise ValueError("Morning end hour must be between 1 and 24.")
		self.set("morningEndHour", val)

	@property
	def morning_delivery_mode(self) -> str:
		val = str(self.get("morningDeliveryMode") or "narrator_music").strip()
		return val if val in VALID_MORNING_DELIVERY_MODES else "narrator_music"

	@morning_delivery_mode.setter
	def morning_delivery_mode(self, value: str) -> None:
		val = str(value or "").strip()
		if val not in VALID_MORNING_DELIVERY_MODES:
			raise ValueError(f"Invalid morning briefing delivery mode: {value}")
		self.set("morningDeliveryMode", val)

	@property
	def last_morning_briefing_date(self) -> str:
		return str(self.get("lastMorningBriefingDate") or "").strip()

	@last_morning_briefing_date.setter
	def last_morning_briefing_date(self, value: str) -> None:
		self.set("lastMorningBriefingDate", str(value or "").strip())

	@property
	def report_language(self) -> str:
		val = str(self.get("reportLanguage") or "auto")
		return val if val in ("auto", "ar", "en", "es", "fr", "tr") else "auto"

	@report_language.setter
	def report_language(self, value: str) -> None:
		if value not in ("auto", "ar", "en", "es", "fr", "tr"):
			raise ValueError(f"Invalid report language: {value}")
		self.set("reportLanguage", value)

	# --- Activity Indexes, Radar & Self-Updater (v2.0.0) ---

	@property
	def activity_indexes_in_reports(self) -> List[str]:
		raw = str(self.get("activityIndexesInReports") or "driving,respiratory,outdoor")
		valid = ("driving", "respiratory", "outdoor")
		selected = [part.strip() for part in raw.split(",") if part.strip() in valid]
		return selected

	@activity_indexes_in_reports.setter
	def activity_indexes_in_reports(self, values: List[str]) -> None:
		valid = ("driving", "respiratory", "outdoor")
		cleaned = []
		for v in values or ():
			k = str(v).strip()
			if k in valid and k not in cleaned:
				cleaned.append(k)
		self.set("activityIndexesInReports", ",".join(cleaned))

	@property
	def include_activity_in_morning(self) -> bool:
		val = self.get("includeActivityInMorning")
		return True if val is None else bool(val)

	@include_activity_in_morning.setter
	def include_activity_in_morning(self, value: bool) -> None:
		self.set("includeActivityInMorning", bool(value))

	@property
	def include_activity_in_detailed(self) -> bool:
		val = self.get("includeActivityInDetailed")
		return True if val is None else bool(val)

	@include_activity_in_detailed.setter
	def include_activity_in_detailed(self, value: bool) -> None:
		self.set("includeActivityInDetailed", bool(value))

	@property
	def radar_radius_km(self) -> int:
		try:
			val = int(self.get("radarRadiusKm"))
		except (TypeError, ValueError):
			val = 40
		return max(20, min(80, val))

	@radar_radius_km.setter
	def radar_radius_km(self, value: int) -> None:
		val = max(20, min(80, int(value)))
		self.set("radarRadiusKm", val)

	@property
	def auto_check_updates(self) -> bool:
		val = self.get("autoCheckUpdates")
		return True if val is None else bool(val)

	@auto_check_updates.setter
	def auto_check_updates(self, value: bool) -> None:
		self.set("autoCheckUpdates", bool(value))

	@property
	def update_github_repo(self) -> str:
		return str(self.get("updateGithubRepo") or "").strip()

	@update_github_repo.setter
	def update_github_repo(self, value: str) -> None:
		self.set("updateGithubRepo", str(value or "").strip())

	# --- Earthquake Monitoring & Alerts (v2.1.0) ---

	@property
	def earthquake_source(self) -> str:
		val = str(self.get("earthquakeSource") or "both").strip().lower()
		return val if val in ("both", "usgs", "emsc") else "both"

	@earthquake_source.setter
	def earthquake_source(self, value: str) -> None:
		val = str(value or "").strip().lower()
		if val not in ("both", "usgs", "emsc"):
			raise ValueError(f"Unsupported earthquake data source: {value}")
		self.set("earthquakeSource", val)

	@property
	def earthquake_radius_km(self) -> int:
		try:
			val = int(self.get("earthquakeRadiusKm"))
		except (TypeError, ValueError):
			val = 500
		return max(50, min(2000, val))

	@earthquake_radius_km.setter
	def earthquake_radius_km(self, value: int) -> None:
		val = max(50, min(2000, int(value)))
		self.set("earthquakeRadiusKm", val)

	@property
	def earthquake_nearby_alerts_enabled(self) -> bool:
		val = self.get("earthquakeNearbyAlertsEnabled")
		return True if val is None else bool(val)

	@earthquake_nearby_alerts_enabled.setter
	def earthquake_nearby_alerts_enabled(self, value: bool) -> None:
		self.set("earthquakeNearbyAlertsEnabled", bool(value))

	@property
	def earthquake_min_alert_mag(self) -> float:
		try:
			val = float(str(self.get("earthquakeMinAlertMag") or "3.5").strip())
		except (TypeError, ValueError):
			val = 3.5
		return max(2.0, min(8.0, val))

	@earthquake_min_alert_mag.setter
	def earthquake_min_alert_mag(self, value: float) -> None:
		val = max(2.0, min(8.0, float(value)))
		self.set("earthquakeMinAlertMag", f"{val:.1f}")

	@property
	def earthquake_global_alerts_enabled(self) -> bool:
		val = self.get("earthquakeGlobalAlertsEnabled")
		return True if val is None else bool(val)

	@earthquake_global_alerts_enabled.setter
	def earthquake_global_alerts_enabled(self, value: bool) -> None:
		self.set("earthquakeGlobalAlertsEnabled", bool(value))

	# --- Saved Locations Management ---

	def _load_locations(self) -> None:
		with self._lock:
			path = self.locations_file_path
			if not path or not os.path.isfile(path):
				self._locations = []
				return
			try:
				with open(path, "r", encoding="utf-8") as fp:
					raw = json.load(fp)
				if isinstance(raw, list):
					self._locations = [SavedLocation.from_dict(item) for item in raw if isinstance(item, dict)]
				else:
					self._locations = []
			except Exception:
				self._locations = []

	def _save_locations(self) -> None:
		with self._lock:
			path = self.locations_file_path
			if not path:
				return
			os.makedirs(os.path.dirname(path), exist_ok=True)
			tmp_path = path + ".tmp"
			with open(tmp_path, "w", encoding="utf-8") as fp:
				json.dump([loc.to_dict() for loc in self._locations], fp, ensure_ascii=False, indent=2)
			os.replace(tmp_path, path)

	def _ensure_active_and_default_consistency(self) -> None:
		with self._lock:
			if not self._locations:
				self.set("activeLocationId", "")
				return
			defaults = [loc for loc in self._locations if loc.is_default]
			if not defaults:
				self._locations[0].is_default = True
				default_loc = self._locations[0]
			else:
				default_loc = defaults[0]
				for extra in defaults[1:]:
					extra.is_default = False
			active_id = str(self.get("activeLocationId") or "")
			if not any(loc.id == active_id for loc in self._locations):
				self.set("activeLocationId", default_loc.id)

	def list_locations(self) -> List[SavedLocation]:
		with self._lock:
			return [SavedLocation.from_dict(loc.to_dict()) for loc in self._locations]

	def get_default_location(self) -> Optional[SavedLocation]:
		with self._lock:
			for loc in self._locations:
				if loc.is_default:
					return SavedLocation.from_dict(loc.to_dict())
			return SavedLocation.from_dict(self._locations[0].to_dict()) if self._locations else None

	def get_active_location(self) -> Optional[SavedLocation]:
		with self._lock:
			if not self._locations:
				return None
			active_id = str(self.get("activeLocationId") or "")
			for loc in self._locations:
				if loc.id == active_id:
					return SavedLocation.from_dict(loc.to_dict())
			return self.get_default_location()

	def set_active_location(self, location_id: str) -> Optional[SavedLocation]:
		with self._lock:
			for loc in self._locations:
				if loc.id == location_id:
					self.set("activeLocationId", loc.id)
					return SavedLocation.from_dict(loc.to_dict())
			return None

	def add_location(
		self,
		name: str,
		latitude: float,
		longitude: float,
		country: str = "",
		admin1: str = "",
		timezone: str = "auto",
		set_as_default: bool = False,
		activate: bool = True,
	) -> SavedLocation:
		clean_name = name.strip()
		if not clean_name:
			raise ValueError("Location name cannot be empty.")
		lat = float(latitude)
		lon = float(longitude)
		if not (-90.0 <= lat <= 90.0):
			raise ValueError("Latitude must be between -90 and 90.")
		if not (-180.0 <= lon <= 180.0):
			raise ValueError("Longitude must be between -180 and 180.")

		with self._lock:
			for existing in self._locations:
				if (
					abs(existing.latitude - lat) < 1e-4
					and abs(existing.longitude - lon) < 1e-4
					and existing.name.lower() == clean_name.lower()
				):
					if set_as_default:
						self.set_default_location(existing.id)
					if activate:
						self.set("activeLocationId", existing.id)
					return SavedLocation.from_dict(existing.to_dict())

			is_first = len(self._locations) == 0
			make_default = set_as_default or is_first
			if make_default:
				for loc in self._locations:
					loc.is_default = False

			new_loc = SavedLocation(
				id=uuid.uuid4().hex[:12],
				name=clean_name,
				latitude=round(lat, 5),
				longitude=round(lon, 5),
				country=country.strip(),
				admin1=admin1.strip(),
				timezone=timezone.strip() or "auto",
				is_default=make_default,
			)
			self._locations.append(new_loc)
			if activate or is_first:
				self.set("activeLocationId", new_loc.id)
			self._ensure_active_and_default_consistency()
			self._save_locations()
			return SavedLocation.from_dict(new_loc.to_dict())

	@property
	def auto_detect_location_on_startup(self) -> bool:
		return bool(self.get("autoDetectLocationOnStartup"))

	@auto_detect_location_on_startup.setter
	def auto_detect_location_on_startup(self, value: bool) -> None:
		self.set("autoDetectLocationOnStartup", bool(value))

	@property
	def space_weather_alerts_enabled(self) -> bool:
		return bool(self.get("spaceWeatherAlertsEnabled"))

	@space_weather_alerts_enabled.setter
	def space_weather_alerts_enabled(self, value: bool) -> None:
		self.set("spaceWeatherAlertsEnabled", bool(value))

	@property
	def auto_select_accurate_model(self) -> bool:
		return bool(self.get("autoSelectAccurateModel"))

	@auto_select_accurate_model.setter
	def auto_select_accurate_model(self, value: bool) -> None:
		self.set("autoSelectAccurateModel", bool(value))

	@property
	def disaster_alerts_enabled(self) -> bool:
		return bool(self.get("disasterAlertsEnabled"))

	@disaster_alerts_enabled.setter
	def disaster_alerts_enabled(self, value: bool) -> None:
		self.set("disasterAlertsEnabled", bool(value))

	@property
	def prayer_method(self) -> str:
		val = str(self.get("prayerMethod") or "egypt")
		return val if val in ("egypt", "umm_al_qura", "mwl", "isna") else "egypt"

	@prayer_method.setter
	def prayer_method(self, value: str) -> None:
		self.set("prayerMethod", value if value in ("egypt", "umm_al_qura", "mwl", "isna") else "egypt")

	@property
	def prayer_asr_madhhab(self) -> str:
		val = str(self.get("prayerAsrMadhhab") or "standard")
		return val if val in ("standard", "hanafi") else "standard"

	@prayer_asr_madhhab.setter
	def prayer_asr_madhhab(self, value: str) -> None:
		self.set("prayerAsrMadhhab", value if value in ("standard", "hanafi") else "standard")

	@property
	def speech_template_preset(self) -> str:
		val = str(self.get("speechTemplatePreset") or "balanced")
		return val if val in ("ultra_brief", "balanced", "detailed", "meteorological", "custom") else "balanced"

	@speech_template_preset.setter
	def speech_template_preset(self, value: str) -> None:
		valid = ("ultra_brief", "balanced", "detailed", "meteorological", "custom")
		self.set("speechTemplatePreset", value if value in valid else "balanced")

	@property
	def custom_speech_template(self) -> str:
		return str(self.get("customSpeechTemplate") or "{city}: {condition}, {temp}, {wind}, {humidity}")

	@custom_speech_template.setter
	def custom_speech_template(self, value: str) -> None:
		self.set("customSpeechTemplate", str(value or "").strip() or "{city}: {condition}, {temp}, {wind}, {humidity}")

	@property
	def braille_compact_mode(self) -> bool:
		return bool(self.get("brailleCompactMode"))

	@braille_compact_mode.setter
	def braille_compact_mode(self, value: bool) -> None:
		self.set("brailleCompactMode", bool(value))

	@property
	def prayer_alerts_enabled(self) -> bool:
		return bool(self.get("prayerAlertsEnabled"))

	@prayer_alerts_enabled.setter
	def prayer_alerts_enabled(self, value: bool) -> None:
		self.set("prayerAlertsEnabled", bool(value))

	@property
	def prayer_alert_lead_minutes(self) -> int:
		val = int(self.get("prayerAlertLeadMinutes") or 0)
		return val if val in (0, 5, 10) else 0

	@prayer_alert_lead_minutes.setter
	def prayer_alert_lead_minutes(self, value: int) -> None:
		val = int(value)
		self.set("prayerAlertLeadMinutes", val if val in (0, 5, 10) else 0)

	@property
	def twilight_alerts_enabled(self) -> bool:
		return bool(self.get("twilightAlertsEnabled"))

	@twilight_alerts_enabled.setter
	def twilight_alerts_enabled(self, value: bool) -> None:
		self.set("twilightAlertsEnabled", bool(value))

	@property
	def podcast_enabled(self) -> bool:
		return bool(self.get("podcastEnabled"))

	@podcast_enabled.setter
	def podcast_enabled(self, value: bool) -> None:
		self.set("podcastEnabled", bool(value))

	@property
	def podcast_time_hm(self) -> str:
		val = str(self.get("podcastTimeHm") or "07:00").strip()
		return val if (":" in val and len(val) == 5) else "07:00"

	@podcast_time_hm.setter
	def podcast_time_hm(self, value: str) -> None:
		val = str(value or "07:00").strip()
		self.set("podcastTimeHm", val if (":" in val and len(val) == 5) else "07:00")

	@property
	def podcast_output_dir(self) -> str:
		return str(self.get("podcastOutputDir") or "").strip()

	@podcast_output_dir.setter
	def podcast_output_dir(self, value: str) -> None:
		self.set("podcastOutputDir", str(value or "").strip())

	@property
	def podcast_include_music(self) -> bool:
		return bool(self.get("podcastIncludeMusic"))

	@podcast_include_music.setter
	def podcast_include_music(self, value: bool) -> None:
		self.set("podcastIncludeMusic", bool(value))

	@property
	def podcast_max_episodes(self) -> int:
		try:
			return max(1, min(60, int(self.get("podcastMaxEpisodes") or 7)))
		except (TypeError, ValueError):
			return 7

	@podcast_max_episodes.setter
	def podcast_max_episodes(self, value: int) -> None:
		self.set("podcastMaxEpisodes", max(1, min(60, int(value))))

	@property
	def podcast_notify_on_ready(self) -> bool:
		return bool(self.get("podcastNotifyOnReady"))

	@podcast_notify_on_ready.setter
	def podcast_notify_on_ready(self, value: bool) -> None:
		self.set("podcastNotifyOnReady", bool(value))

	@property
	def last_podcast_date(self) -> str:
		return str(self.get("lastPodcastDate") or "").strip()

	@last_podcast_date.setter
	def last_podcast_date(self, value: str) -> None:
		self.set("lastPodcastDate", str(value or "").strip())

	@property
	def last_regional_preset_id(self) -> str:
		val = str(self.get("lastRegionalPresetId") or "egypt").strip()
		return val or "egypt"

	@last_regional_preset_id.setter
	def last_regional_preset_id(self, value: str) -> None:
		self.set("lastRegionalPresetId", str(value or "egypt").strip() or "egypt")

	@property
	def last_regional_period(self) -> str:
		val = str(self.get("lastRegionalPeriod") or "today_tomorrow").strip()
		return val if val in ("today", "tomorrow", "today_tomorrow") else "today_tomorrow"

	@last_regional_period.setter
	def last_regional_period(self, value: str) -> None:
		val = str(value or "today_tomorrow").strip()
		self.set("lastRegionalPeriod", val if val in ("today", "tomorrow", "today_tomorrow") else "today_tomorrow")

	@property
	def broadcast_style(self) -> str:
		val = str(self.get("broadcastStyle") or "single").strip().lower()
		return "dialogue" if val == "dialogue" else "single"

	@broadcast_style.setter
	def broadcast_style(self, value: str) -> None:
		val = str(value or "single").strip().lower()
		self.set("broadcastStyle", "dialogue" if val == "dialogue" else "single")

	@property
	def dialogue_analyst_voice_ar(self) -> str:
		val = str(self.get("dialogueAnalystVoiceAr") or "ar-SA-ZariyahNeural").strip()
		return val or "ar-SA-ZariyahNeural"

	@dialogue_analyst_voice_ar.setter
	def dialogue_analyst_voice_ar(self, value: str) -> None:
		self.set("dialogueAnalystVoiceAr", str(value or "ar-SA-ZariyahNeural").strip() or "ar-SA-ZariyahNeural")

	@property
	def dialogue_analyst_voice_en(self) -> str:
		val = str(self.get("dialogueAnalystVoiceEn") or "en-US-AvaNeural").strip()
		return val or "en-US-AvaNeural"

	@dialogue_analyst_voice_en.setter
	def dialogue_analyst_voice_en(self, value: str) -> None:
		self.set("dialogueAnalystVoiceEn", str(value or "en-US-AvaNeural").strip() or "en-US-AvaNeural")

	@property
	def include_on_this_day_in_bulletin(self) -> bool:
		return bool(self.get("includeOnThisDayInBulletin"))

	@include_on_this_day_in_bulletin.setter
	def include_on_this_day_in_bulletin(self, value: bool) -> None:
		self.set("includeOnThisDayInBulletin", bool(value))

	@property
	def include_on_this_day_in_morning(self) -> bool:
		return bool(self.get("includeOnThisDayInMorning"))

	@include_on_this_day_in_morning.setter
	def include_on_this_day_in_morning(self, value: bool) -> None:
		self.set("includeOnThisDayInMorning", bool(value))

	@property
	def first_run_completed(self) -> bool:
		return bool(self.get("firstRunCompleted"))

	@first_run_completed.setter
	def first_run_completed(self, value: bool) -> None:
		self.set("firstRunCompleted", bool(value))

	@property
	def quiet_hours_enabled(self) -> bool:
		return bool(self.get("quietHoursEnabled"))

	@quiet_hours_enabled.setter
	def quiet_hours_enabled(self, value: bool) -> None:
		self.set("quietHoursEnabled", bool(value))

	@property
	def quiet_hours_start(self) -> str:
		from .quiet_hours import normalize_hhmm

		return normalize_hhmm(str(self.get("quietHoursStart") or "23:00"), "23:00")

	@quiet_hours_start.setter
	def quiet_hours_start(self, value: str) -> None:
		from .quiet_hours import normalize_hhmm

		self.set("quietHoursStart", normalize_hhmm(str(value or "23:00"), "23:00"))

	@property
	def quiet_hours_end(self) -> str:
		from .quiet_hours import normalize_hhmm

		return normalize_hhmm(str(self.get("quietHoursEnd") or "07:00"), "07:00")

	@quiet_hours_end.setter
	def quiet_hours_end(self, value: str) -> None:
		from .quiet_hours import normalize_hhmm

		self.set("quietHoursEnd", normalize_hhmm(str(value or "07:00"), "07:00"))

	@property
	def quiet_hours_allow_critical(self) -> bool:
		return bool(self.get("quietHoursAllowCritical"))

	@quiet_hours_allow_critical.setter
	def quiet_hours_allow_critical(self, value: bool) -> None:
		self.set("quietHoursAllowCritical", bool(value))

	@property
	def quiet_hours_mute_prayer(self) -> bool:
		return bool(self.get("quietHoursMutePrayer"))

	@quiet_hours_mute_prayer.setter
	def quiet_hours_mute_prayer(self, value: bool) -> None:
		self.set("quietHoursMutePrayer", bool(value))

	@property
	def last_update_check_ts(self) -> int:
		try:
			return max(0, int(self.get("lastUpdateCheckTs") or 0))
		except (TypeError, ValueError):
			return 0

	@last_update_check_ts.setter
	def last_update_check_ts(self, value: int) -> None:
		self.set("lastUpdateCheckTs", max(0, int(value)))

	@property
	def skipped_update_version(self) -> str:
		return str(self.get("skippedUpdateVersion") or "").strip()

	@skipped_update_version.setter
	def skipped_update_version(self, value: str) -> None:
		self.set("skippedUpdateVersion", str(value or "").strip())

	def set_default_location(self, location_id: str) -> Optional[SavedLocation]:
		with self._lock:
			target = None
			for loc in self._locations:
				if loc.id == location_id:
					loc.is_default = True
					target = loc
				else:
					loc.is_default = False
			if target is not None:
				self.set("activeLocationId", target.id)
				self._save_locations()
				return SavedLocation.from_dict(target.to_dict())
			return None

	def remove_location(self, location_id: str) -> bool:
		with self._lock:
			before = len(self._locations)
			self._locations = [loc for loc in self._locations if loc.id != location_id]
			if len(self._locations) == before:
				return False
			self._ensure_active_and_default_consistency()
			self._save_locations()
			return True

	def replace_locations(self, locations: List[SavedLocation]) -> None:
		with self._lock:
			self._locations = [SavedLocation.from_dict(loc.to_dict()) for loc in locations]
			self._ensure_active_and_default_consistency()
			self._save_locations()

	def cycle_location(self, step: int = 1) -> Optional[SavedLocation]:
		with self._lock:
			if not self._locations:
				return None
			active_id = str(self.get("activeLocationId") or "")
			idx = 0
			for i, loc in enumerate(self._locations):
				if loc.id == active_id:
					idx = i
					break
			next_loc = self._locations[(idx + step) % len(self._locations)]
			self.set("activeLocationId", next_loc.id)
			return SavedLocation.from_dict(next_loc.to_dict())
