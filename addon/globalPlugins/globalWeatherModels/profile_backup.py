"""Settings & saved locations JSON backup and restore for Global Weather Models."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from typing import Any, Dict, List, Optional

from .addon_meta import ADDON_VERSION
from .config_store import CONF_SPEC, DEFAULTS, ConfigStore, SavedLocation

BACKUP_SCHEMA_VERSION = 1
SECRET_CONFIG_KEYS = ("geminiApiKeyProtected", "elevenLabsApiKeyProtected")


def _coerce_value_for_spec(key: str, value: Any) -> Any:
	spec = CONF_SPEC.get(key, "")
	default_val = DEFAULTS.get(key)
	if spec.startswith("boolean("):
		if isinstance(value, bool):
			return value
		if isinstance(value, str):
			low = value.strip().lower()
			if low in ("true", "1", "yes", "on"):
				return True
			if low in ("false", "0", "no", "off"):
				return False
		return bool(value)
	if spec.startswith("integer("):
		try:
			num = int(value)
		except (TypeError, ValueError):
			return int(default_val) if default_val is not None else 0
		return num
	if value is None:
		return default_val if default_val is not None else ""
	return str(value)


def export_profile_to_dict(
	store: ConfigStore,
	exclude_api_keys: bool = True,
	addon_version: str = ADDON_VERSION,
) -> Dict[str, Any]:
	"""Serializes all Global Weather Models settings and saved locations to a dict."""
	settings_out: Dict[str, Any] = {}
	for key in CONF_SPEC:
		if exclude_api_keys and key in SECRET_CONFIG_KEYS:
			continue
		settings_out[key] = store.get(key)

	locations_out = [loc.to_dict() for loc in store.list_locations()]
	return {
		"schemaVersion": BACKUP_SCHEMA_VERSION,
		"addonName": "globalWeatherModels",
		"addonVersion": str(addon_version or ADDON_VERSION),
		"exportedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
		"includesApiKeys": not bool(exclude_api_keys),
		"settings": settings_out,
		"locations": locations_out,
	}


def export_profile_to_file(
	store: ConfigStore,
	file_path: str,
	exclude_api_keys: bool = True,
	addon_version: str = ADDON_VERSION,
) -> str:
	"""Writes a UTF-8 JSON backup file and returns its normalized path."""
	target = os.path.abspath(file_path)
	parent = os.path.dirname(target)
	if parent:
		os.makedirs(parent, exist_ok=True)
	payload = export_profile_to_dict(
		store,
		exclude_api_keys=exclude_api_keys,
		addon_version=addon_version,
	)
	with open(target, "w", encoding="utf-8") as fh:
		json.dump(payload, fh, ensure_ascii=False, indent=2)
	return target


def import_profile_from_dict(
	store: ConfigStore,
	payload: Dict[str, Any],
	overwrite_api_keys: Optional[bool] = None,
) -> Dict[str, int]:
	"""Restores settings and saved locations from a backup dictionary."""
	if not isinstance(payload, dict):
		raise ValueError("Invalid backup format: root JSON object expected.")

	raw_settings = payload.get("settings")
	raw_locations = payload.get("locations")
	if raw_settings is None and raw_locations is None:
		raise ValueError("Invalid backup file: missing both 'settings' and 'locations'.")

	# Snapshot existing secrets so backups exported without API keys never wipe them
	existing_secrets = {k: store.get(k) for k in SECRET_CONFIG_KEYS}
	includes_keys = bool(payload.get("includesApiKeys", False))

	settings_applied = 0
	api_keys_restored = 0

	if isinstance(raw_settings, dict):
		for key, val in raw_settings.items():
			if key not in CONF_SPEC:
				continue
			if key in SECRET_CONFIG_KEYS:
				if overwrite_api_keys is False:
					continue
				coerced_secret = str(val or "")
				if coerced_secret and (includes_keys or overwrite_api_keys is True or key in raw_settings):
					store.set(key, coerced_secret)
					api_keys_restored += 1
				continue
			coerced = _coerce_value_for_spec(key, val)
			try:
				store.set(key, coerced)
				settings_applied += 1
			except Exception:
				continue

	# Restore preserved secrets if they were absent or empty in the import
	if overwrite_api_keys is not True and api_keys_restored == 0:
		for key, orig_val in existing_secrets.items():
			if orig_val:
				store.set(key, orig_val)

	locations_imported = 0
	if isinstance(raw_locations, list):
		parsed_locations: List[SavedLocation] = []
		for item in raw_locations:
			if not isinstance(item, dict):
				continue
			try:
				parsed_locations.append(SavedLocation.from_dict(item))
			except Exception:
				continue
		store.replace_locations(parsed_locations)
		locations_imported = len(parsed_locations)

	return {
		"settings_applied": settings_applied,
		"locations_imported": locations_imported,
		"api_keys_restored": api_keys_restored,
	}


def import_profile_from_file(
	store: ConfigStore,
	file_path: str,
	overwrite_api_keys: Optional[bool] = None,
) -> Dict[str, int]:
	"""Reads a JSON backup file and imports its settings and saved locations."""
	with open(file_path, "r", encoding="utf-8") as fh:
		payload = json.load(fh)
	return import_profile_from_dict(store, payload, overwrite_api_keys=overwrite_api_keys)
