# -*- coding: utf-8 -*-
"""Two-tier automatic location detection engine (WinRT Geolocator + GeoCoordinateWatcher + HTTPS IP fallback).

Zero external runtime dependencies:
  1. Primary Windows Location: WinRT `Windows.Devices.Geolocation.Geolocator` via
     `powershell.exe -NoProfile -ExecutionPolicy Bypass -STA` with `System.Runtime.WindowsRuntime`
     `AsTask` polling loop (proper wait before reading result).
  2. Secondary Windows Location: `System.Device.Location.GeoCoordinateWatcher` (`TryStart`, up to 6s).
  3. Approximate Fallback: `https://ipwho.is/` with explicit precision & failure reason reporting.
  4. Reverse Geocoding: BigDataCloud free reverse-geocoding endpoint.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import subprocess
from typing import Any, Callable, Dict, Optional, Tuple
import urllib.parse
import urllib.request

from .addon_meta import ADDON_VERSION
from .weather_data import get_translator

try:
	from logHandler import log as _nvda_log  # type: ignore
except Exception:
	_nvda_log = None

USER_AGENT = f"NVDA-GlobalWeatherModels/{ADDON_VERSION}"
IPWHO_URL = "https://ipwho.is/"
BIGDATACLOUD_REVERSE_URL = "https://api.bigdatacloud.net/data/reverse-geocode-client"
WINDOWS_LOCATION_SETTINGS_URI = "ms-settings:privacy-location"
DEFAULT_WINDOWS_TIMEOUT_SECONDS = 15.0

_REASON_CODES = frozenset({"ACCESS_DENIED", "DISABLED", "SERVICE_DISABLED", "NO_FIX", "TIMEOUT"})

_PS_LOCATION_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$reason = 'NO_FIX'

function Emit-Error([string]$code) {
    @{ ok = $false; error_code = $code } | ConvertTo-Json -Compress
}

function Emit-Fix([double]$lat, [double]$lon, $acc, [string]$provider) {
    $accOut = if ($null -eq $acc -or [double]::IsNaN([double]$acc)) { $null } else { [math]::Round([double]$acc, 1) }
    @{
        ok = $true
        latitude = [math]::Round($lat, 6)
        longitude = [math]::Round($lon, 6)
        accuracy_m = $accOut
        provider = $provider
    } | ConvertTo-Json -Compress
}

# --- Fast pre-check: Windows Geolocation Service (lfsvc) ---
try {
    $svc = Get-Service -Name 'lfsvc' -ErrorAction SilentlyContinue
    if ($null -ne $svc -and [string]$svc.StartType -eq 'Disabled') {
        Emit-Error 'SERVICE_DISABLED'
        exit 2
    }
} catch {
    # Proceed if service query is restricted
}

# --- Tier 1: Modern WinRT Windows.Devices.Geolocation.Geolocator ---
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    [Windows.Devices.Geolocation.Geolocator, Windows.Devices.Geolocation, ContentType=WindowsRuntime] | Out-Null
    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and
        $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]

    function Wait-WinRtOp($winRtOp, [Type]$resultType, [int]$maxSeconds) {
        $asTask = $asTaskGeneric.MakeGenericMethod($resultType)
        $netTask = $asTask.Invoke($null, @($winRtOp))
        $deadline = (Get-Date).AddSeconds($maxSeconds)
        while (-not $netTask.IsCompleted -and (Get-Date) -lt $deadline) {
            Start-Sleep -Milliseconds 150
        }
        if (-not $netTask.IsCompleted) {
            return @{ timed_out = $true; value = $null }
        }
        return @{ timed_out = $false; value = $netTask.Result }
    }

    $accessRes = Wait-WinRtOp ([Windows.Devices.Geolocation.Geolocator]::RequestAccessAsync()) ([Windows.Devices.Geolocation.GeolocationAccessStatus]) 5
    if (-not $accessRes.timed_out) {
        $accessStatus = [string]$accessRes.value
        if ($accessStatus -eq 'Denied') {
            $reason = 'ACCESS_DENIED'
        } elseif ($accessStatus -eq 'Allowed') {
            $gl = New-Object Windows.Devices.Geolocation.Geolocator
            $gl.DesiredAccuracy = [Windows.Devices.Geolocation.PositionAccuracy]::Default
            if ([string]$gl.LocationStatus -eq 'Disabled') {
                $reason = 'DISABLED'
            } else {
                $posRes = Wait-WinRtOp ($gl.GetGeopositionAsync()) ([Windows.Devices.Geolocation.Geoposition]) 9
                if ($posRes.timed_out) {
                    $reason = 'TIMEOUT'
                } elseif ($null -ne $posRes.value -and $null -ne $posRes.value.Coordinate) {
                    $coord = $posRes.value.Coordinate
                    $pt = $coord.Point.Position
                    Emit-Fix $pt.Latitude $pt.Longitude $coord.Accuracy 'winrt'
                    exit 0
                }
            }
        }
    }
} catch {
    $errMsg = $_.Exception.ToString()
    if ($errMsg -match 'service cannot be started' -or $errMsg -match 'disabled') {
        Emit-Error 'SERVICE_DISABLED'
        exit 2
    }
    # WinRT unavailable or restricted; fall through to GeoCoordinateWatcher
}

# --- Tier 2: Legacy System.Device.Location.GeoCoordinateWatcher ---
try {
    Add-Type -AssemblyName System.Device
    $watcher = New-Object System.Device.Location.GeoCoordinateWatcher([System.Device.Location.GeoPositionAccuracy]::High)
    $null = $watcher.TryStart($false, [TimeSpan]::FromSeconds(4))
    $deadline = (Get-Date).AddSeconds(6)
    while (($watcher.Status -ne 'Ready' -or $watcher.Position.Location.IsUnknown) -and (Get-Date) -lt $deadline) {
        if ($watcher.Permission -eq 'Denied') {
            $reason = 'ACCESS_DENIED'
            break
        }
        if ($watcher.Status -eq 'Disabled') {
            $reason = 'DISABLED'
            break
        }
        Start-Sleep -Milliseconds 150
    }
    $loc = $watcher.Position.Location
    $perm = [string]$watcher.Permission
    $status = [string]$watcher.Status
    $watcher.Stop()
    $watcher.Dispose()
    if ($loc -and -not $loc.IsUnknown) {
        Emit-Fix $loc.Latitude $loc.Longitude $loc.HorizontalAccuracy 'geowatcher'
        exit 0
    }
    if ($perm -eq 'Denied') {
        $reason = 'ACCESS_DENIED'
    } elseif ($status -eq 'Disabled') {
        $reason = 'DISABLED'
    }
} catch {
    # Ignore and emit error code
}

Emit-Error $reason
exit 2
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
	fallback_reason: str = ""  # "" | "ACCESS_DENIED" | "DISABLED" | "NO_FIX" | "TIMEOUT"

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


def _log_warning(message: str) -> None:
	if _nvda_log is not None:
		try:
			_nvda_log.warning(message)
		except Exception:
			pass


def open_windows_location_settings() -> bool:
	"""Opens Windows Privacy > Location settings (`ms-settings:privacy-location`)."""
	try:
		if hasattr(os, "startfile"):
			os.startfile(WINDOWS_LOCATION_SETTINGS_URI)  # type: ignore[attr-defined]
			return True
	except Exception as exc:
		_log_warning(f"GlobalWeatherModels: Failed to open Windows Location settings: {exc}")
	return False


def _parse_windows_location_stdout(stdout: str) -> Tuple[Optional[Dict[str, Any]], str]:
	"""Parses the last JSON line emitted by `_PS_LOCATION_SCRIPT`."""
	text = (stdout or "").strip()
	if not text:
		return None, "NO_FIX"
	json_line = ""
	for line in reversed(text.splitlines()):
		s = line.strip()
		if s.startswith("{") and s.endswith("}"):
			json_line = s
			break
	if not json_line:
		return None, "NO_FIX"
	try:
		data = json.loads(json_line)
	except Exception:
		return None, "NO_FIX"
	if not isinstance(data, dict):
		return None, "NO_FIX"

	if data.get("ok") is False or ("latitude" not in data and "error_code" in data):
		code = str(data.get("error_code") or "NO_FIX").strip().upper()
		return None, (code if code in _REASON_CODES else "NO_FIX")

	try:
		lat = float(data["latitude"])
		lon = float(data["longitude"])
		if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
			return None, "NO_FIX"
		acc_raw = data.get("accuracy_m")
		acc = float(acc_raw) if acc_raw is not None else None
		provider = str(data.get("provider") or "winrt").strip()
		return {"latitude": lat, "longitude": lon, "accuracy_m": acc, "provider": provider}, ""
	except Exception:
		return None, "NO_FIX"


def detect_windows_location_with_reason(
	timeout_seconds: float = DEFAULT_WINDOWS_TIMEOUT_SECONDS,
	run_fn: Callable[..., Any] = subprocess.run,
) -> Tuple[Optional[Dict[str, Any]], str]:
	"""Queries Windows Location (WinRT Geolocator -> GeoCoordinateWatcher fallback).

	Returns `(coords_dict_or_None, reason_code)` where `reason_code` is one of:
	`""` (success), `"ACCESS_DENIED"`, `"DISABLED"`, `"NO_FIX"`, or `"TIMEOUT"`.
	"""
	if os.name != "nt" and run_fn is subprocess.run:
		return None, "DISABLED"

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
			[
				"powershell.exe",
				"-NoProfile",
				"-ExecutionPolicy",
				"Bypass",
				"-STA",
				"-Command",
				_PS_LOCATION_SCRIPT,
			],
			**kwargs,
		)
	except subprocess.TimeoutExpired:
		_log_warning("GlobalWeatherModels: Windows Location lookup timed out.")
		return None, "TIMEOUT"
	except TimeoutError:
		_log_warning("GlobalWeatherModels: Windows Location lookup timed out.")
		return None, "TIMEOUT"
	except Exception as exc:
		_log_warning(f"GlobalWeatherModels: Windows Location lookup error: {exc}")
		return None, "NO_FIX"

	stdout = getattr(proc, "stdout", "") or ""
	parsed, reason = _parse_windows_location_stdout(stdout)
	if parsed is not None:
		return parsed, ""

	stderr = (getattr(proc, "stderr", "") or "").strip()
	if not reason:
		reason = "NO_FIX"
	_log_warning(
		f"GlobalWeatherModels: Windows Location failed (reason={reason}, rc={getattr(proc, 'returncode', '?')})"
		+ (f": {stderr[:200]}" if stderr else "")
	)
	return None, reason


def detect_windows_location(
	timeout_seconds: float = DEFAULT_WINDOWS_TIMEOUT_SECONDS,
	run_fn: Callable[..., Any] = subprocess.run,
) -> Optional[Dict[str, Any]]:
	"""Backward-compatible wrapper returning coordinates dict or `None`."""
	res, _reason = detect_windows_location_with_reason(
		timeout_seconds=timeout_seconds,
		run_fn=run_fn,
	)
	return res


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
	timeout_windows: float = DEFAULT_WINDOWS_TIMEOUT_SECONDS,
	timeout_http: float = 10.0,
	run_fn: Callable[..., Any] = subprocess.run,
	urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> DetectedLocation:
	"""Detects user's current location using Tier 1 (Windows Location) with Tier 2 (IP) fallback."""
	_tr, lang = get_translator(lang_preference)

	win_res, win_reason = detect_windows_location_with_reason(
		timeout_seconds=timeout_windows,
		run_fn=run_fn,
	)
	if win_res is not None:
		lat = float(win_res["latitude"])
		lon = float(win_res["longitude"])
		geo = reverse_geocode_coordinates(
			lat, lon, lang=lang, timeout_seconds=timeout_http, urlopen_fn=urlopen_fn
		)
		name = geo.get("name") or (
			f"موقعي ({lat:.3f}, {lon:.3f})" if lang == "ar" else f"My Location ({lat:.3f}, {lon:.3f})"
		)
		return DetectedLocation(
			latitude=lat,
			longitude=lon,
			name=name,
			admin1=geo.get("admin1", ""),
			country=geo.get("country", ""),
			timezone="auto",
			accuracy_m=win_res.get("accuracy_m"),
			source="windows_location",
			fallback_reason="",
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
			name = (
				f"موقعي ({lat:.3f}, {lon:.3f})" if lang == "ar" else f"My Location ({lat:.3f}, {lon:.3f})"
			)
		return DetectedLocation(
			latitude=lat,
			longitude=lon,
			name=name,
			admin1=admin1,
			country=country,
			timezone=ip_res.get("timezone") or "auto",
			accuracy_m=None,
			source="ip_fallback",
			fallback_reason=win_reason,
		)

	raise AutoLocationError(
		"Unable to detect your location via Windows Location service or IP geolocation."
	)


def format_detected_location_announcement(loc: DetectedLocation, lang_preference: str = "auto") -> str:
	_tr, lang = get_translator(lang_preference)
	prec = loc.precision_label(lang)
	if loc.source == "ip_fallback" and loc.fallback_reason == "SERVICE_DISABLED":
		if lang == "ar":
			return (
				"خدمة الموقع في ويندوز (Geolocation Service / lfsvc) معطّلة من الخدمات (services.msc)؛ "
				f"تم التراجع للموقع التقريبي عبر IP: {loc.display_name()}."
			)
		return (
			"The Windows Geolocation Service (lfsvc) is disabled in Services (services.msc); "
			f"fell back to approximate IP location: {loc.display_name()}."
		)
	if loc.source == "ip_fallback" and loc.fallback_reason in ("ACCESS_DENIED", "DISABLED"):
		if lang == "ar":
			return (
				"خدمة الموقع لتطبيقات سطح المكتب معطّلة في إعدادات ويندوز؛ "
				f"تم التراجع للموقع التقريبي عبر IP: {loc.display_name()}."
			)
		return (
			"Location service for desktop apps is disabled in Windows settings; "
			f"fell back to approximate IP location: {loc.display_name()}."
		)
	if lang == "ar":
		return f"تم رصد موقعك الحالي: {loc.display_name()}. الدقة: {prec}."
	return f"Detected current location: {loc.display_name()}. Accuracy: {prec}."
