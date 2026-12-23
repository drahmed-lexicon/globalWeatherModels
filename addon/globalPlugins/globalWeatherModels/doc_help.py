# -*- coding: utf-8 -*-
"""Central user-guide launcher and F1 binding helper for Global Weather Models.

The add-on guide (`readme.html`) is always resolved through NVDA's
`addonHandler.Addon.getDocFilePath("readme.html")` when running inside NVDA, which
selects the current NVDA UI language and falls back to English automatically.  A
pure-filesystem fallback keeps the helper testable (and usable in source checkouts)
without NVDA, while still preferring Arabic/English UI languages.
"""

from __future__ import annotations

import locale
import os
import webbrowser
from typing import Callable, Iterable, List, Optional

DOC_FILE_NAME = "readme.html"


def _translate(message: str) -> str:
	try:
		from .weather_data import translate_ui

		return translate_ui(message)
	except Exception:
		return message


def _safe_language_token(value: Optional[str]) -> Optional[str]:
	raw = (value or "").strip()
	if not raw or len(raw) > 35:
		return None
	if any(sep in raw for sep in ("/", "\\", "..", ":")):
		return None
	if not all(ch.isalnum() or ch in ("_", "-") for ch in raw):
		return None
	return raw


def language_candidates(language: Optional[str] = None) -> List[str]:
	"""Returns ordered unique doc language folders to try (UI language -> base -> en)."""
	raw_values: List[Optional[str]] = []
	if language:
		raw_values.append(language)
	else:
		try:
			import languageHandler  # type: ignore

			raw_values.append(languageHandler.getLanguage())
		except Exception:
			pass
		try:
			raw_values.append(locale.getlocale()[0])
		except Exception:
			pass
		try:
			raw_values.append(os.environ.get("LANG") or os.environ.get("LC_ALL"))
		except Exception:
			pass

	out: List[str] = []

	def _add(token: Optional[str]) -> None:
		safe = _safe_language_token(token)
		if not safe:
			return
		norm = safe.replace("-", "_")
		if norm not in out:
			out.append(norm)
		base = norm.split("_", 1)[0]
		if base and base not in out:
			out.append(base)

	for val in raw_values:
		_add(val)
	if "en" not in out:
		out.append("en")
	return out


def default_doc_root() -> str:
	"""Resolves `<add-on root>/doc` from this module's path (installed or source checkout)."""
	plugin_dir = os.path.dirname(os.path.abspath(__file__))
	return os.path.normpath(os.path.join(plugin_dir, "..", "..", "doc"))


def find_doc_file(
	doc_root: str,
	doc_file_name: str = DOC_FILE_NAME,
	languages: Optional[Iterable[str]] = None,
) -> Optional[str]:
	"""Finds a localized documentation file inside `doc_root`, falling back to English."""
	raw_name = doc_file_name or DOC_FILE_NAME
	if not raw_name or os.path.basename(raw_name) != raw_name:
		return None
	name = raw_name
	for lang in languages or language_candidates():
		safe = _safe_language_token(lang)
		if not safe:
			continue
		candidate = os.path.join(doc_root, safe, name)
		if os.path.isfile(candidate):
			return candidate
	en_candidate = os.path.join(doc_root, "en", name)
	if os.path.isfile(en_candidate):
		return en_candidate
	return None


def resolve_doc_path(
	addon: Optional[object] = None,
	language: Optional[str] = None,
	doc_root: Optional[str] = None,
	doc_file_name: str = DOC_FILE_NAME,
) -> Optional[str]:
	"""Resolves the localized add-on guide path with a safe English fallback.

	Resolution order:
	  1. `addon.getDocFilePath(doc_file_name)` (NVDA's canonical localized lookup).
	  2. `<addon.path>/doc/<language>/...` or `<module>/../../doc/<language>/...`.
	  3. The same roots in English (`doc/en/readme.html`).
	"""
	if addon is None:
		try:
			import addonHandler  # type: ignore

			addon = addonHandler.getCodeAddon()
		except Exception:
			addon = None

	if addon is not None and language is None:
		getter = getattr(addon, "getDocFilePath", None)
		if callable(getter):
			try:
				path = getter(doc_file_name)
			except Exception:
				path = None
			if path and os.path.isfile(path):
				return os.path.abspath(path)

	if doc_root:
		langs = language_candidates(language)
		found = find_doc_file(doc_root, doc_file_name, langs)
		return os.path.abspath(found) if found else None

	roots: List[str] = []
	addon_path = getattr(addon, "path", None) if addon is not None else None
	if addon_path:
		roots.append(os.path.join(str(addon_path), "doc"))
	roots.append(default_doc_root())

	langs = language_candidates(language)
	seen_roots = set()
	for root in roots:
		norm_root = os.path.normpath(root)
		if norm_root in seen_roots:
			continue
		seen_roots.add(norm_root)
		found = find_doc_file(norm_root, doc_file_name, langs)
		if found:
			return os.path.abspath(found)
	return None


def _default_opener(path: str) -> object:
	startfile = getattr(os, "startfile", None)
	if callable(startfile):
		startfile(path)
		return None
	return webbrowser.open(path)


def open_addon_documentation(
	addon: Optional[object] = None,
	language: Optional[str] = None,
	doc_root: Optional[str] = None,
	opener: Optional[Callable[[str], None]] = None,
	notifier: Optional[Callable[[str], None]] = None,
) -> bool:
	"""Opens the localized add-on user guide in the default browser or system viewer."""
	def _notify(message: str) -> None:
		if notifier is not None:
			notifier(message)
			return
		try:
			import ui  # type: ignore

			ui.message(message)
		except Exception:
			pass

	path = resolve_doc_path(addon=addon, language=language, doc_root=doc_root)
	if not path:
		_notify(_translate("Could not find the add-on user guide (readme.html)."))
		return False

	open_fn = opener or _default_opener
	try:
		result = open_fn(path)
		if result is False:
			raise RuntimeError("the default viewer could not launch the file")
	except Exception as exc:
		_notify(
			_translate("Could not open the add-on user guide: {error}").format(error=str(exc))
		)
		return False
	return True


def bind_f1_help(
	window: object,
	is_active: Optional[Callable[[], bool]] = None,
	bind_top_level: bool = False,
) -> None:
	"""Binds F1 inside an add-on window (never globally) to open the add-on guide.

	When `bind_top_level` is True (used by the NVDA Settings panel), a second handler
	is attached to the hosting top-level dialog after creation.  That handler only
	acts while `is_active()` reports the add-on panel is visible, so F1 in other
	NVDA Settings pages keeps its normal NVDA behavior.
	"""
	try:
		import wx  # type: ignore
	except Exception:
		return

	def _handler(event: object) -> None:
		try:
			key_code = event.GetKeyCode()  # type: ignore[attr-defined]
		except Exception:
			key_code = None
		if key_code == wx.WXK_F1:
			if is_active is None or is_active():
				open_addon_documentation()
				return
		event.Skip()  # type: ignore[attr-defined]

	try:
		window.Bind(wx.EVT_CHAR_HOOK, _handler)  # type: ignore[attr-defined]
	except Exception:
		return

	if bind_top_level:
		def _bind_top() -> None:
			try:
				top = wx.GetTopLevelParent(window)
			except Exception:
				top = None
			if top is None or top is window:
				return

			def _top_handler(event: object) -> None:
				try:
					key_code = event.GetKeyCode()  # type: ignore[attr-defined]
				except Exception:
					key_code = None
				if key_code == wx.WXK_F1 and (is_active is None or is_active()):
					open_addon_documentation()
					return
				event.Skip()  # type: ignore[attr-defined]

			try:
				top.Bind(wx.EVT_CHAR_HOOK, _top_handler)
			except Exception:
				pass

		try:
			wx.CallAfter(_bind_top)
		except Exception:
			pass
