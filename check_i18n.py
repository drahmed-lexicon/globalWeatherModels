# -*- coding: utf-8 -*-
"""i18n coverage and format-placeholder auditor (`check_i18n.py`) for Global Weather Models.

Scans all `_("...")` and `N_("...")` source strings, audits every locale catalog under
`addon/locale/*/LC_MESSAGES/nvda.po`, prints coverage percentages, and verifies that
`{field}` and `%s` / `%(name)s` format placeholders match between `msgid` and `msgstr`.
"""

from __future__ import annotations

import ast
import glob
import os
import re
import sys
from typing import Dict, List, Set, Tuple

import build_addon

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
PKG_DIR = os.path.join(ROOT_DIR, "addon", "globalPlugins", "globalWeatherModels")
LOCALE_DIR = os.path.join(ROOT_DIR, "addon", "locale")

_BRACE_PLACEHOLDER_RE = re.compile(r"(?<!\{)\{([A-Za-z0-9_]+)(?:![rsa])?(?::[^{}]*)?\}(?!\})")
_PRINTF_PLACEHOLDER_RE = re.compile(r"%(?:\([A-Za-z0-9_]+\))?[#0\- +]?(?:\d+|\*)?(?:\.(?:\d+|\*))?[diouxXeEfFgGcrs]")


def extract_source_msgids(pkg_dir: str = PKG_DIR) -> Set[str]:
	msgids: Set[str] = set()
	for py_path in sorted(glob.glob(os.path.join(pkg_dir, "*.py"))):
		with open(py_path, "r", encoding="utf-8") as fp:
			tree = ast.parse(fp.read(), filename=py_path)
		for node in ast.walk(tree):
			if (
				isinstance(node, ast.Call)
				and isinstance(node.func, ast.Name)
				and node.func.id in ("_", "N_")
				and node.args
				and isinstance(node.args[0], ast.Constant)
				and isinstance(node.args[0].value, str)
				and node.args[0].value
			):
				msgids.add(node.args[0].value)
	return msgids


def extract_placeholders(text: str) -> Tuple[Set[str], List[str]]:
	brace_keys = set(_BRACE_PLACEHOLDER_RE.findall(text or ""))
	printf_tokens = _PRINTF_PLACEHOLDER_RE.findall(text or "")
	return brace_keys, printf_tokens


def audit_locale_po(po_path: str, source_msgids: Set[str]) -> Dict[str, object]:
	catalog = build_addon.parse_po_file(po_path, require_non_empty=False)
	translated_source = [
		m for m in source_msgids if m in catalog and bool(catalog[m].strip())
	]
	format_errors: List[str] = []
	for msgid, msgstr in catalog.items():
		if not msgid or not msgstr.strip():
			continue
		src_braces, src_printf = extract_placeholders(msgid)
		dst_braces, dst_printf = extract_placeholders(msgstr)
		if src_braces != dst_braces:
			format_errors.append(
				f"Brace mismatch for {msgid!r}: expected {sorted(src_braces)}, got {sorted(dst_braces)}"
			)
		if sorted(src_printf) != sorted(dst_printf):
			format_errors.append(
				f"Printf mismatch for {msgid!r}: expected {src_printf}, got {dst_printf}"
			)

	total = max(1, len(source_msgids))
	cov_pct = (len(translated_source) / total) * 100.0
	return {
		"po_path": po_path,
		"total_source": len(source_msgids),
		"translated_source": len(translated_source),
		"catalog_entries": len([k for k in catalog if k]),
		"coverage_pct": round(cov_pct, 1),
		"format_errors": format_errors,
	}


def audit_all_locales() -> Dict[str, Dict[str, object]]:
	source_msgids = extract_source_msgids()
	results: Dict[str, Dict[str, object]] = {}
	for lang_dir in sorted(os.listdir(LOCALE_DIR)):
		po_path = os.path.join(LOCALE_DIR, lang_dir, "LC_MESSAGES", "nvda.po")
		if os.path.isfile(po_path):
			results[lang_dir] = audit_locale_po(po_path, source_msgids)
	return results


def main() -> int:
	results = audit_all_locales()
	has_errors = False
	print(f"Audited {len(results)} locale(s):")
	for lang, info in results.items():
		errs = info["format_errors"]
		status = "OK" if not errs else f"ERRORS({len(errs)})"
		print(
			f"  - {lang}: {info['translated_source']}/{info['total_source']} "
			f"({info['coverage_pct']:.1f}%, catalog={info['catalog_entries']}) [{status}]"
		)
		for err in errs:  # type: ignore[union-attr]
			has_errors = True
			print(f"      ! {err}")
	return 1 if has_errors else 0


if __name__ == "__main__":
	sys.exit(main())
