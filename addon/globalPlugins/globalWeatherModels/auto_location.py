# -*- coding: utf-8 -*-
"""Two-tier automatic location detection engine (Windows Location + HTTPS IP fallback + Reverse Geocoding).

Zero external runtime dependencies: uses PowerShell `System.Device.Location.GeoCoordinateWatcher`
(with `CREATE_NO_WINDOW` and strict timeout), falls back to `https://ipwho.is/`, and resolves
human-readable neighborhood/city names via BigDataCloud's free reverse geocoding endpoint.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import subprocess
from typing import Any, Callable, Dict, Optional
import urllib.parse
import urllib.request

from .addon_meta import ADDON_VERSION
from .weather_data import get_translator

USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"
IPWHO_URL = "https://ipwho.is/"
BIGDATACLOUD_REVERSE_URL = "https://api.bigdatacloud.net/data/reverse-geocode-client"

_PS_LOCATION_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Device
$watcher = New-Object System.Device.Location.GeoCoordinateWatcher([System.Device.Location.GeoPositionAccuracy]::High)
$watcher.Start()
$deadline = (Get-Date).AddSeconds(6)
while (($watcher.Status -ne 'Ready' -or $watcher.Position.Location.IsUnknown) -and (Get-Date) -lt $deadline) {
    if ($watcher.Permission -eq 'Denied') { break }
    Start-Sleep -Milliseconds 150
}
$loc = $watcher.Position.Location
$watcher.Stop()
$watcher.Dispose()
if ($loc -and -not $loc.IsUnknown) {
    $acc = if ([double]::IsNaN($loc.HorizontalAccuracy)) { $null } else { [math]::Round($loc.HorizontalAccuracy, 1) }
    @{ latitude = [math]::Round($loc.Latitude, 6); longitude = [math]::Round($loc.Longitude, 6); accuracy_m = $acc } | ConvertTo-Json -Compress
}
""".strip()


class AutoLocationError(Exception):
	"""Raised when both Windows Location and IP geolocation fail."""


@dataclass
class DetectedLocation:
	latitude: float
	longitude: float
	name: str
	admin1: str = ""
	country: str = ""
	timezone: str = "auto"
	accuracy_m: Optional[float] = None
	source: str = "windows_location"  # "windows_location" | "ip_fallback"

	@property
	def is_precise(self) -> bool:
		return self.source == "windows_location"

	def precision_label(self, lang: str = "ar") -> str:
		if self.is_precise:
			if lang == "ar":
				acc = f" (~{int(round(self.accuracy_m))} م)" if self.accuracy_m is not None else ""
				return f"دقيقة (خدمة موقع ويندوز){acc}"
			acc_en = f" (~{int(round(self.accuracy_m))} m)" if self.accuracy_m is not None else ""
			return f"Precise (Windows Location){acc_en}"
		return "تقريبية (عبر IP)" if lang == "ar" else "Approximate (via IP)"

	def display_name(self) -> str:
		parts = [p for p in (self.name, self.admin1, self.country) if p]
		seen = []
		for p in parts:
			if p not in seen:
				seen.append(p)
		return ", ".join(seen) if seen else f"{self.latitude:.4f}, {self.longitude:.4f}"


def detect_windows_location(
	timeout_seconds: float = 8.0,
	run_fn: Callable[..., Any] = subprocess.run,
) -> Optional[Dict[str, Any]]:
	"""Queries Windows Location via PowerShell `GeoCoordinateWatcher` without flashing a console window."""
	if os.name != "nt" and run_fn is subprocess.run:
		return None
	kwargs: Dict[str, Any] = {
		"capture_output": True,
		"text": True,
		"timeout": max(2.0, float(timeout_seconds)),
		"check": False,
	}
	if os.name == "nt":
		kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

	try:
		proc = run_fn(
			["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _PS_LOCATION_SCRIPT],
			**kwargs,
		)
	except Exception:
		return None

	if getattr(proc, "returncode", 1) != 0:
		return None
	stdout = (getattr(proc, "stdout", "") or "").strip()
	if not stdout:
		return None
	# Take the last JSON line in case PowerShell emitted warnings
	json_line = ""
	for line in reversed(stdout.splitlines()):
		s = line.strip()
		if s.startswith("{") and s.endswith("}"):
			json_line = s
			break
	if not json_line:
		return None
	try:
		data = json.loads(json_line)
		lat = float(data["latitude"])
		lon = float(data["longitude"])
		if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
			return None
		acc_raw = data.get("accuracy_m")
		acc = float(acc_raw) if acc_raw is not None else None
		return {"latitude": lat, "longitude": lon, "accuracy_m": acc}
	except Exception:
		return None


def detect_ip_location(
	timeout_seconds: float = 10.0,
	urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> Optional[Dict[str, Any]]:
	"""Fallback approximate geolocation via `https://ipwho.is/`."""
	req = urllib.request.Request(
		IPWHO_URL,
		headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
	)
	try:
		with urlopen_fn(req, timeout=timeout_seconds) as resp:
			raw = resp.read().decode("utf-8", errors="replace")
		data = json.loads(raw)
		if not isinstance(data, dict) or data.get("success") is False:
			return None
		lat = float(data["latitude"])
		lon = float(data["longitude"])
		if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
			return None
		tz_obj = data.get("timezone")
		tz_id = str(tz_obj.get("id") or "auto") if isinstance(tz_obj, dict) else "auto"
		return {
			"latitude": lat,
			"longitude": lon,
			"name": str(data.get("city") or "").strip(),
			"admin1": str(data.get("region") or "").strip(),
			"country": str(data.get("country") or "").strip(),
			"timezone": tz_id or "auto",
		}
	except Exception:
		return None


def reverse_geocode_coordinates(
	latitude: float,
	longitude: float,
	lang: str = "ar",
	timeout_seconds: float = 10.0,
	urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> Dict[str, str]:
	"""Resolves coordinates into localized neighborhood/locality, city, region, and country via BigDataCloud."""
	loc_lang = "ar" if (lang or "").lower().startswith("ar") else "en"
	params = urllib.parse.urlencode(
		{
			"latitude": f"{float(latitude):.6f}",
			"longitude": f"{float(longitude):.6f}",
			"localityLanguage": loc_lang,
		}
	)
	req = urllib.request.Request(
		f"{BIGDATACLOUD_REVERSE_URL}?{params}",
		headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
	)
	try:
		with urlopen_fn(req, timeout=timeout_seconds) as resp:
			raw = resp.read().decode("utf-8", errors="replace")
		data = json.loads(raw)
		if not isinstance(data, dict):
			return {}
		locality = str(data.get("locality") or "").strip()
		city = str(data.get("city") or "").strip()
		admin1 = str(data.get("principalSubdivision") or "").strip()
		country = str(data.get("countryName") or "").strip()
		if locality and city and locality.lower() != city.lower():
			name = f"{locality} - {city}"
		else:
			name = locality or city or admin1
		return {
			"name": name,
			"admin1": admin1 if admin1.lower() != name.lower() else "",
			"country": country,
		}
	except Exception:
		return {}


def detect_current_location(
	lang_preference: str = "auto",
	timeout_windows: float = 8.0,
	timeout_http: float = 10.0,
	run_fn: Callable[..., Any] = subprocess.run,
	urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> DetectedLocation:
	"""Detects user's current location using Tier 1 (Windows Location) with Tier 2 (IP) fallback."""
	_tr, lang = get_translator(lang_preference)

	win_res = detect_windows_location(timeout_seconds=timeout_windows, run_fn=run_fn)
	if win_res is not None:
		lat = float(win_res["latitude"])
		lon = float(win_res["longitude"])
		geo = reverse_geocode_coordinates(
			lat, lon, lang=lang, timeout_seconds=timeout_http, urlopen_fn=urlopen_fn
		)
		name = geo.get("name") or (f"موقعي ({lat:.3f}, {lon:.3f})" if lang == "ar" else f"My Location ({lat:.3f}, {lon:.3f})")
		return DetectedLocation(
			latitude=lat,
			longitude=lon,
			name=name,
			admin1=geo.get("admin1", ""),
			country=geo.get("country", ""),
			timezone="auto",
			accuracy_m=win_res.get("accuracy_m"),
			source="windows_location",
		)

	ip_res = detect_ip_location(timeout_seconds=timeout_http, urlopen_fn=urlopen_fn)
	if ip_res is not None:
		lat = float(ip_res["latitude"])
		lon = float(ip_res["longitude"])
		name = ip_res.get("name") or ""
		admin1 = ip_res.get("admin1") or ""
		country = ip_res.get("country") or ""
		if lang == "ar":
			geo = reverse_geocode_coordinates(
				lat, lon, lang="ar", timeout_seconds=timeout_http, urlopen_fn=urlopen_fn
			)
			if geo.get("name"):
				name = geo["name"]
				admin1 = geo.get("admin1", admin1)
				country = geo.get("country", country)
		if not name:
			name = f"موقعي ({lat:.3f}, {lon:.3f})" if lang == "ar" else f"My Location ({lat:.3f}, {lon:.3f})"
		return DetectedLocation(
			latitude=lat,
			longitude=lon,
			name=name,
			admin1=admin1,
			country=country,
			timezone=ip_res.get("timezone") or "auto",
			accuracy_m=None,
			source="ip_fallback",
		)

	raise AutoLocationError(
		"Unable to detect your location via Windows Location service or IP geolocation."
	)


def format_detected_location_announcement(loc: DetectedLocation, lang_preference: str = "auto") -> str:
	_tr, lang = get_translator(lang_preference)
	prec = loc.precision_label(lang)
	if lang == "ar":
		return f"تم رصد موقعك الحالي: {loc.display_name()}. الدقة: {prec}."
	return f"Detected current location: {loc.display_name()}. Accuracy: {prec}."
