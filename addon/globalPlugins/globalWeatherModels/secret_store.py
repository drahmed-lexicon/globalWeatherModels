# -*- coding: utf-8 -*-
"""Per-user secret storage for API keys using Windows DPAPI (64-bit & 32-bit safe).

NVDA's `nvda.ini` is plain text: anything written directly to `config.conf` can be
read if the configuration file is copied or backed up elsewhere. Windows DPAPI
(`CryptProtectData` bound to the current Windows user logon credentials plus add-on
entropy) ensures stored ciphertexts can only be decrypted by the same Windows user
on the same computer.
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import os
from typing import Optional

_ENTROPY = b"globalWeatherModels.narrator.v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


class DATA_BLOB(ctypes.Structure):
	_fields_ = [
		("cbData", wintypes.DWORD),
		("pbData", ctypes.POINTER(ctypes.c_char)),
	]


_HAS_DPAPI = os.name == "nt" and hasattr(ctypes, "windll")

if _HAS_DPAPI:
	_crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
	_kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]

	_cryptProtectData = _crypt32.CryptProtectData
	_cryptProtectData.argtypes = [
		ctypes.POINTER(DATA_BLOB),
		wintypes.LPCWSTR,
		ctypes.POINTER(DATA_BLOB),
		ctypes.c_void_p,
		ctypes.c_void_p,
		wintypes.DWORD,
		ctypes.POINTER(DATA_BLOB),
	]
	_cryptProtectData.restype = wintypes.BOOL

	_cryptUnprotectData = _crypt32.CryptUnprotectData
	_cryptUnprotectData.argtypes = [
		ctypes.POINTER(DATA_BLOB),
		ctypes.c_void_p,
		ctypes.POINTER(DATA_BLOB),
		ctypes.c_void_p,
		ctypes.c_void_p,
		wintypes.DWORD,
		ctypes.POINTER(DATA_BLOB),
	]
	_cryptUnprotectData.restype = wintypes.BOOL

	_localFree = _kernel32.LocalFree
	_localFree.argtypes = [ctypes.c_void_p]
	_localFree.restype = ctypes.c_void_p
else:  # pragma: no cover
	_cryptProtectData = None
	_cryptUnprotectData = None
	_localFree = None


def _to_blob(data: bytes):
	buffer_ = ctypes.create_string_buffer(data, len(data))
	blob = DATA_BLOB(len(data), ctypes.cast(buffer_, ctypes.POINTER(ctypes.c_char)))
	return blob, buffer_


def is_available() -> bool:
	return bool(_HAS_DPAPI and _cryptProtectData is not None and _cryptUnprotectData is not None)


def protect_secret(plain: str) -> str:
	"""Encrypts `plain` for the current Windows user; returns ASCII base64 text."""
	if not plain or not is_available():
		return ""
	data_in, _buf_in = _to_blob(plain.encode("utf-8"))
	entropy, _buf_ent = _to_blob(_ENTROPY)
	data_out = DATA_BLOB()
	ok = _cryptProtectData(  # type: ignore[misc]
		ctypes.byref(data_in),
		None,
		ctypes.byref(entropy),
		None,
		None,
		_CRYPTPROTECT_UI_FORBIDDEN,
		ctypes.byref(data_out),
	)
	if not ok:
		raise OSError("CryptProtectData failed")
	try:
		blob = ctypes.string_at(data_out.pbData, data_out.cbData)
	finally:
		ptr = ctypes.cast(data_out.pbData, ctypes.c_void_p).value
		if ptr and _localFree is not None:
			_localFree(ptr)
	return base64.b64encode(blob).decode("ascii")


def unprotect_secret(encoded: str) -> str:
	"""Decrypts a blob produced by `protect_secret`; returns '' on any failure."""
	if not encoded or not is_available():
		return ""
	try:
		raw = base64.b64decode(encoded)
	except Exception:
		return ""
	data_in, _buf_in = _to_blob(raw)
	entropy, _buf_ent = _to_blob(_ENTROPY)
	data_out = DATA_BLOB()
	ok = _cryptUnprotectData(  # type: ignore[misc]
		ctypes.byref(data_in),
		None,
		ctypes.byref(entropy),
		None,
		None,
		_CRYPTPROTECT_UI_FORBIDDEN,
		ctypes.byref(data_out),
	)
	if not ok:
		return ""
	try:
		return ctypes.string_at(data_out.pbData, data_out.cbData).decode("utf-8", "replace")
	finally:
		ptr = ctypes.cast(data_out.pbData, ctypes.c_void_p).value
		if ptr and _localFree is not None:
			_localFree(ptr)


def mask(secret: str) -> str:
	"""Short redacted display form, e.g. 'AIza...7f2c'."""
	if not secret:
		return ""
	if len(secret) <= 8:
		return "*" * len(secret)
	return f"{secret[:4]}...{secret[-4:]}"


def looks_like_google_key(value: Optional[str]) -> bool:
	value = (value or "").strip()
	return value.startswith("AIza") and len(value) >= 30
