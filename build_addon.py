# -*- coding: utf-8 -*-
"""Build and verification script for Global Weather Models NVDA add-on.

Compiles GNU gettext .po catalogs into binary .mo files using Python's standard
library only, validates Python sources and manifest.ini, packages the add-on into
globalWeatherModels-<version>.nvda-addon, and verifies the resulting archive structure.
"""

from __future__ import annotations

import ast
import gettext
import io
import os
import re
import struct
import sys
from typing import Dict, List, Optional, Tuple
import wave
import zipfile

import buildVars
import generate_sounds
import prepare_real_sounds

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
ADDON_DIR = os.path.join(ROOT_DIR, "addon")
MANIFEST_PATH = os.path.join(ROOT_DIR, "manifest.ini")
LICENSE_PATH = os.path.join(ROOT_DIR, "LICENSE")
THIRD_PARTY_NOTICES_PATH = os.path.join(ROOT_DIR, "THIRD_PARTY_NOTICES.md")

ADDON_PKG_DIR = os.path.join(ADDON_DIR, "globalPlugins", "globalWeatherModels")
if ADDON_PKG_DIR not in sys.path:
	sys.path.insert(0, ADDON_PKG_DIR)

from music_bed_manager import _probe_mp3_header  # noqa: E402

REQUIRED_SOUND_STEMS = tuple(
	os.path.splitext(fname)[0]
	for fname in prepare_real_sounds.CANONICAL_SOUND_FILES
)

REQUIRED_SOUND_ARCHIVE_PATHS = tuple(
	f"globalPlugins/globalWeatherModels/sounds/{stem}.mp3"
	for stem in REQUIRED_SOUND_STEMS
)

REQUIRED_ARCHIVE_PATHS = (
	"manifest.ini",
	"LICENSE",
	"THIRD_PARTY_NOTICES.md",
	"globalPlugins/globalWeatherModels/__init__.py",
	"globalPlugins/globalWeatherModels/addon_meta.py",
	"globalPlugins/globalWeatherModels/api.py",
	"globalPlugins/globalWeatherModels/weather_data.py",
	"globalPlugins/globalWeatherModels/config_store.py",
	"globalPlugins/globalWeatherModels/dialogs.py",
	"globalPlugins/globalWeatherModels/doc_help.py",
	"globalPlugins/globalWeatherModels/sound_manager.py",
	"globalPlugins/globalWeatherModels/bulletin_generator.py",
	"globalPlugins/globalWeatherModels/outlook_analyzer.py",
	"globalPlugins/globalWeatherModels/air_marine_analyzer.py",
	"globalPlugins/globalWeatherModels/alert_monitor.py",
	"globalPlugins/globalWeatherModels/sonification.py",
	"globalPlugins/globalWeatherModels/tts_normalizer.py",
	"globalPlugins/globalWeatherModels/voice_narrator.py",
	"globalPlugins/globalWeatherModels/music_bed_manager.py",
	"globalPlugins/globalWeatherModels/run_diff.py",
	"globalPlugins/globalWeatherModels/ensemble_analyzer.py",
	"globalPlugins/globalWeatherModels/climate_normals.py",
	"globalPlugins/globalWeatherModels/ai_analyst.py",
	"globalPlugins/globalWeatherModels/morning_briefing.py",
	"globalPlugins/globalWeatherModels/travel_planner.py",
	"globalPlugins/globalWeatherModels/astronomy.py",
	"globalPlugins/globalWeatherModels/historical_records.py",
	"globalPlugins/globalWeatherModels/ghcn_client.py",
	"globalPlugins/globalWeatherModels/radar_nowcast.py",
	"globalPlugins/globalWeatherModels/weather_hub.py",
	"globalPlugins/globalWeatherModels/activity_indexes.py",
	"globalPlugins/globalWeatherModels/profile_backup.py",
	"globalPlugins/globalWeatherModels/updater.py",
	"globalPlugins/globalWeatherModels/earthquakes.py",
	"globalPlugins/globalWeatherModels/auto_location.py",
	"globalPlugins/globalWeatherModels/metar_client.py",
	"globalPlugins/globalWeatherModels/best_time_finder.py",
	"globalPlugins/globalWeatherModels/space_weather.py",
	"globalPlugins/globalWeatherModels/flood_monitor.py",
	"globalPlugins/globalWeatherModels/model_accuracy.py",
	"globalPlugins/globalWeatherModels/disasters_monitor.py",
	"globalPlugins/globalWeatherModels/prayer_twilight.py",
	"globalPlugins/globalWeatherModels/iss_tracker.py",
	"globalPlugins/globalWeatherModels/diagnostics.py",
	"globalPlugins/globalWeatherModels/climate_trends.py",
	"globalPlugins/globalWeatherModels/weather_podcast.py",
	"globalPlugins/globalWeatherModels/data_exporter.py",
	"globalPlugins/globalWeatherModels/audio_packs.py",
	"globalPlugins/globalWeatherModels/audio-packs-catalog.json",
	"globalPlugins/globalWeatherModels/regional_gazetteer.py",
	"globalPlugins/globalWeatherModels/regional_bulletin.py",
	"globalPlugins/globalWeatherModels/quiet_hours.py",
	"globalPlugins/globalWeatherModels/on_this_day.py",
	"globalPlugins/globalWeatherModels/two_host_broadcast.py",
	"globalPlugins/globalWeatherModels/first_run_wizard.py",
	"globalPlugins/globalWeatherModels/secret_store.py",
	"globalPlugins/globalWeatherModels/tts_providers.py",
	"globalPlugins/globalWeatherModels/gemini_tts.py",
	"globalPlugins/globalWeatherModels/elevenlabs_tts.py",
	"globalPlugins/globalWeatherModels/lib/edge_tts_lite/__init__.py",
	"globalPlugins/globalWeatherModels/lib/edge_tts_lite/drm.py",
	"globalPlugins/globalWeatherModels/lib/edge_tts_lite/ws_client.py",
	"globalPlugins/globalWeatherModels/lib/edge_tts_lite/client.py",
	"locale/ar/manifest.ini",
	"locale/ar/LC_MESSAGES/nvda.po",
	"locale/ar/LC_MESSAGES/nvda.mo",
	"locale/en/LC_MESSAGES/nvda.po",
	"locale/en/LC_MESSAGES/nvda.mo",
	"locale/es/LC_MESSAGES/nvda.po",
	"locale/es/LC_MESSAGES/nvda.mo",
	"locale/fr/LC_MESSAGES/nvda.po",
	"locale/fr/LC_MESSAGES/nvda.mo",
	"locale/tr/LC_MESSAGES/nvda.po",
	"locale/tr/LC_MESSAGES/nvda.mo",
	"doc/ar/readme.html",
	"doc/en/readme.html",
)


def sync_manifest_from_build_vars(manifest_path: str = MANIFEST_PATH) -> Dict[str, str]:
	"""Synchronizes manifest.ini fields from buildVars.addon_info."""
	info = dict(buildVars.addon_info)
	summary = str(info["addon_summary"]).replace('"', '\\"')
	author = str(info["addon_author"]).replace('"', '\\"')
	desc = str(info["addon_description"]).replace('"""', '\\"\\"\\"')
	update_ch = info.get("addon_updateChannel")
	update_str = "None" if update_ch is None else str(update_ch)
	lines = [
		f"name = {info['addon_name']}",
		f'summary = "{summary}"',
		f'description = """{desc}"""',
		f'author = "{author}"',
		f"url = {info['addon_url']}",
		f"version = {info['addon_version']}",
		f"docFileName = {info['addon_docFileName']}",
		f"minimumNVDAVersion = {info['addon_minimumNVDAVersion']}",
		f"lastTestedNVDAVersion = {info['addon_lastTestedNVDAVersion']}",
		f"updateChannel = {update_str}",
	]
	with open(manifest_path, "w", encoding="utf-8", newline="\n") as fp:
		fp.write("\n".join(lines) + "\n")
	return parse_manifest(manifest_path)


def parse_manifest(manifest_path: str) -> Dict[str, str]:
	"""Parses NVDA manifest.ini (ConfigObj-compatible key = value / triple-quoted strings)."""
	if not os.path.isfile(manifest_path):
		raise FileNotFoundError(f"manifest.ini not found at {manifest_path}")
	with open(manifest_path, "r", encoding="utf-8") as fp:
		content = fp.read()

	result: Dict[str, str] = {}
	lines = content.splitlines()
	idx = 0
	while idx < len(lines):
		line = lines[idx].strip()
		idx += 1
		if not line or line.startswith("#") or "=" not in line:
			continue
		key, val = line.split("=", 1)
		key = key.strip()
		val = val.strip()
		if val.startswith('"""'):
			if val.endswith('"""') and len(val) >= 6:
				result[key] = val[3:-3]
			else:
				parts = [val[3:]]
				while idx < len(lines):
					sub = lines[idx]
					idx += 1
					if sub.rstrip().endswith('"""'):
						parts.append(sub.rstrip()[:-3])
						break
					parts.append(sub)
				result[key] = "\n".join(parts)
		elif (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
			result[key] = val[1:-1]
		else:
			result[key] = val
	return result


def parse_po_file(po_path: str, require_non_empty: bool = False) -> Dict[str, str]:
	"""Parses a UTF-8 GNU gettext .po file into a {msgid: msgstr} catalog (pure Python, zero external tools).

	Supports standard `msgid`/`msgstr`, multi-line string continuations, optional `msgctxt` (encoded
	with `\\x04` per GNU MO spec), `msgid_plural` / `msgstr[n]` (encoded with `\\x00`), and skips `#, fuzzy`.
	"""
	messages: Dict[str, str] = {}
	current_msgctxt: Optional[List[str]] = None
	current_msgid: List[str] = []
	current_msgid_plural: Optional[List[str]] = None
	current_msgstrs: Dict[int, List[str]] = {}
	section: str = ""
	current_plural_idx: int = 0
	is_fuzzy: bool = False

	def _commit() -> None:
		nonlocal current_msgctxt, current_msgid, current_msgid_plural, current_msgstrs
		nonlocal section, current_plural_idx, is_fuzzy
		if section.startswith("msgstr") and not is_fuzzy:
			msgid_base = "".join(current_msgid)
			if current_msgctxt is not None:
				ctx_str = "".join(current_msgctxt)
				key = f"{ctx_str}\x04{msgid_base}"
			else:
				key = msgid_base
			if current_msgid_plural is not None:
				plural_str = "".join(current_msgid_plural)
				full_key = f"{key}\x00{plural_str}"
				ordered_vals = ["".join(current_msgstrs.get(i, [])) for i in sorted(current_msgstrs)]
				val = "\x00".join(ordered_vals)
				has_translation = all(bool(v.strip()) for v in ordered_vals) and bool(ordered_vals)
			else:
				full_key = key
				val = "".join(current_msgstrs.get(0, []))
				has_translation = bool(val.strip())

			if full_key in messages:
				raise ValueError(f"Duplicate msgid in {po_path}: {full_key!r}")
			if require_non_empty and msgid_base != "" and not has_translation:
				raise ValueError(f"Empty msgstr in {po_path} for msgid: {msgid_base!r}")
			if has_translation or msgid_base == "":
				messages[full_key] = val

		current_msgctxt = None
		current_msgid = []
		current_msgid_plural = None
		current_msgstrs = {}
		section = ""
		current_plural_idx = 0
		is_fuzzy = False

	with open(po_path, "r", encoding="utf-8-sig") as fp:
		for line_no, raw_line in enumerate(fp, start=1):
			line = raw_line.strip()
			if not line:
				continue
			if line.startswith("#"):
				if line.startswith("#,") and "fuzzy" in [f.strip() for f in line[2:].split(",")]:
					if section.startswith("msgstr"):
						_commit()
					is_fuzzy = True
				continue
			if line.startswith("msgctxt "):
				_commit()
				section = "msgctxt"
				current_msgctxt = [ast.literal_eval(line[8:].strip())]
			elif line.startswith("msgid_plural "):
				if section not in ("msgid", "msgctxt"):
					raise ValueError(f"Unexpected msgid_plural at {po_path}:{line_no}")
				section = "msgid_plural"
				current_msgid_plural = [ast.literal_eval(line[13:].strip())]
			elif line.startswith("msgid "):
				if section != "msgctxt":
					_commit()
				section = "msgid"
				current_msgid.append(ast.literal_eval(line[6:].strip()))
			elif line.startswith("msgstr["):
				close_bracket = line.find("]")
				if close_bracket == -1:
					raise ValueError(f"Malformed plural msgstr at {po_path}:{line_no}")
				current_plural_idx = int(line[7:close_bracket])
				section = "msgstr_plural"
				current_msgstrs.setdefault(current_plural_idx, []).append(
					ast.literal_eval(line[close_bracket + 1 :].strip())
				)
			elif line.startswith("msgstr "):
				if section not in ("msgid", "msgid_plural"):
					raise ValueError(f"Unexpected msgstr at {po_path}:{line_no}")
				section = "msgstr"
				current_plural_idx = 0
				current_msgstrs.setdefault(0, []).append(ast.literal_eval(line[7:].strip()))
			elif line.startswith('"') and line.endswith('"'):
				val = ast.literal_eval(line)
				if section == "msgctxt" and current_msgctxt is not None:
					current_msgctxt.append(val)
				elif section == "msgid":
					current_msgid.append(val)
				elif section == "msgid_plural" and current_msgid_plural is not None:
					current_msgid_plural.append(val)
				elif section in ("msgstr", "msgstr_plural"):
					current_msgstrs.setdefault(current_plural_idx, []).append(val)
				else:
					raise ValueError(f"Orphan string literal at {po_path}:{line_no}")
			else:
				raise ValueError(f"Unsupported .po syntax at {po_path}:{line_no}: {line}")
	_commit()
	return messages


def compile_po_to_mo(po_path: str, mo_path: str) -> int:
	"""Pure-Python GNU `msgfmt` compiler: compiles a UTF-8 `.po` file into a binary `.mo` file."""
	is_arabic_catalog = os.path.normpath(po_path).replace("\\", "/").endswith("/ar/LC_MESSAGES/nvda.po")
	messages = parse_po_file(po_path, require_non_empty=is_arabic_catalog)
	# Sort by encoded UTF-8 bytes of msgid as required by GNU gettext binary search
	sorted_items: List[Tuple[bytes, bytes]] = sorted(
		((k.encode("utf-8"), v.encode("utf-8")) for k, v in messages.items()),
		key=lambda pair: pair[0],
	)

	count = len(sorted_items)
	header_size = 7 * 4  # 28 bytes
	orig_table_offset = header_size
	trans_table_offset = orig_table_offset + count * 8
	strings_offset = trans_table_offset + count * 8

	orig_descriptors: List[Tuple[int, int]] = []
	trans_descriptors: List[Tuple[int, int]] = []
	orig_blob = bytearray()
	trans_blob = bytearray()

	current_offset = strings_offset
	for msgid_bytes, _ in sorted_items:
		orig_descriptors.append((len(msgid_bytes), current_offset))
		orig_blob.extend(msgid_bytes + b"\x00")
		current_offset += len(msgid_bytes) + 1

	for _, msgstr_bytes in sorted_items:
		trans_descriptors.append((len(msgstr_bytes), current_offset))
		trans_blob.extend(msgstr_bytes + b"\x00")
		current_offset += len(msgstr_bytes) + 1

	output = bytearray()
	output.extend(
		struct.pack(
			"<Iiiiiii",
			0x950412DE,  # GNU MO little-endian magic
			0,  # format revision
			count,
			orig_table_offset,
			trans_table_offset,
			0,  # hash table size
			0,  # hash table offset
		)
	)
	for length, offset in orig_descriptors:
		output.extend(struct.pack("<ii", length, offset))
	for length, offset in trans_descriptors:
		output.extend(struct.pack("<ii", length, offset))
	output.extend(orig_blob)
	output.extend(trans_blob)

	os.makedirs(os.path.dirname(mo_path), exist_ok=True)
	with open(mo_path, "wb") as fp:
		fp.write(output)

	# Verify readability via standard library gettext.GNUTranslations
	with open(mo_path, "rb") as fp:
		catalog = gettext.GNUTranslations(fp)
		if catalog.info().get("content-type", "").lower().find("utf-8") == -1:
			raise ValueError(f"Compiled MO catalog {mo_path} is missing UTF-8 charset header.")
	return count


def sync_po_header_version(po_path: str, version: str) -> bool:
	"""Keeps the gettext `Project-Id-Version` header in sync with `buildVars.addon_info["addon_version"]`."""
	if not version:
		return False
	with open(po_path, "rb") as fp:
		raw = fp.read()
	new_line = f'"Project-Id-Version: globalWeatherModels {version}\\n"'.encode("utf-8")
	updated, count = re.subn(rb'"Project-Id-Version: [^"\r\n]*\\n"', lambda _m: new_line, raw, count=1)
	if count and updated != raw:
		with open(po_path, "wb") as fp:
			fp.write(updated)
		return True
	return False


def compile_all_translations() -> List[Tuple[str, int]]:
	"""Finds all .po files under addon/locale, syncs their version header, and compiles them to .mo files."""
	compiled: List[Tuple[str, int]] = []
	version = str(buildVars.addon_info["addon_version"])
	locale_root = os.path.join(ADDON_DIR, "locale")
	for dirpath, _dirnames, filenames in os.walk(locale_root):
		for fname in filenames:
			if fname.endswith(".po"):
				po_full = os.path.join(dirpath, fname)
				sync_po_header_version(po_full, version)
				mo_full = os.path.splitext(po_full)[0] + ".mo"
				entry_count = compile_po_to_mo(po_full, mo_full)
				compiled.append((os.path.relpath(mo_full, ROOT_DIR), entry_count))
	return compiled


def validate_python_sources() -> List[str]:
	"""Compiles all Python modules under addon/ to catch any syntax issues before packaging."""
	checked: List[str] = []
	for dirpath, dirnames, filenames in os.walk(ADDON_DIR):
		dirnames[:] = [d for d in dirnames if d != "__pycache__"]
		for fname in filenames:
			if fname.endswith(".py"):
				full_path = os.path.join(dirpath, fname)
				with open(full_path, "r", encoding="utf-8") as fp:
					src = fp.read()
				compile(src, full_path, "exec")
				checked.append(os.path.relpath(full_path, ROOT_DIR))
	return checked


def build_nvda_addon(output_dir: str = ROOT_DIR, bundle_audio: bool = False) -> str:
	"""Builds and verifies globalWeatherModels-<version>.nvda-addon.

	By default (`bundle_audio=False`), excludes heavy `.mp3`/`.wav` assets under `sounds/`
	so the base NVDA Add-on Store package stays lightweight (< 2 MB) while users can install
	official SFX and Music packs in one click from Settings. Pass `bundle_audio=True` (or
	`--bundle-audio` on CLI) to build an offline full-audio bundle.
	"""
	manifest = sync_manifest_from_build_vars(MANIFEST_PATH)
	required_keys = (
		"name",
		"summary",
		"description",
		"author",
		"version",
		"minimumNVDAVersion",
		"lastTestedNVDAVersion",
	)
	for key in required_keys:
		if not manifest.get(key):
			raise ValueError(f"Missing required manifest field: {key}")

	generated_sounds: List[str] = []
	if bundle_audio:
		# Ensure built-in 44.1 kHz sound effects exist when neither .mp3 nor .wav is already present
		sounds_dir = generate_sounds.DEFAULT_SOUNDS_DIR
		os.makedirs(sounds_dir, exist_ok=True)
		for wav_name in generate_sounds.SOUND_FILENAMES:
			stem = os.path.splitext(wav_name)[0]
			wav_path = os.path.join(sounds_dir, f"{stem}.wav")
			mp3_path = os.path.join(sounds_dir, f"{stem}.mp3")
			if os.path.isfile(mp3_path):
				continue
			if os.path.isfile(wav_path) and not generate_sounds._needs_upgrade(wav_path):
				continue
			buf, target_dbfs = generate_sounds.GENERATORS[wav_name]()
			generate_sounds._write_normalized_wav(wav_path, buf, target_rms_dbfs=target_dbfs)
			generated_sounds.append(wav_path)

	compiled_mos = compile_all_translations()
	checked_pys = validate_python_sources()

	addon_name = manifest["name"]
	addon_version = manifest["version"]
	package_filename = f"{addon_name}-{addon_version}.nvda-addon"
	package_path = os.path.join(output_dir, package_filename)

	with zipfile.ZipFile(
		package_path,
		"w",
		compression=zipfile.ZIP_DEFLATED,
		compresslevel=6,
	) as zf:
		zf.write(MANIFEST_PATH, arcname="manifest.ini", compress_type=zipfile.ZIP_DEFLATED)
		if os.path.isfile(LICENSE_PATH):
			zf.write(LICENSE_PATH, arcname="LICENSE", compress_type=zipfile.ZIP_DEFLATED)
		if os.path.isfile(THIRD_PARTY_NOTICES_PATH):
			zf.write(THIRD_PARTY_NOTICES_PATH, arcname="THIRD_PARTY_NOTICES.md", compress_type=zipfile.ZIP_DEFLATED)
		for dirpath, dirnames, filenames in os.walk(ADDON_DIR):
			dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
			for fname in sorted(filenames):
				if fname.endswith((".pyc", ".pyo")):
					continue
				full_path = os.path.join(dirpath, fname)
				rel_path = os.path.relpath(full_path, ADDON_DIR).replace("\\", "/")
				if not bundle_audio and rel_path.startswith("globalPlugins/globalWeatherModels/sounds/") and fname.lower().endswith((".mp3", ".wav")):
					continue
				comp = zipfile.ZIP_STORED if fname.lower().endswith(".mp3") else zipfile.ZIP_DEFLATED
				zf.write(full_path, arcname=rel_path, compress_type=comp)

	verify_nvda_addon(package_path, expect_bundled_audio=bundle_audio)

	pkg_mb = os.path.getsize(package_path) / (1024.0 * 1024.0)
	print(f"Compiled {len(compiled_mos)} translation catalog(s):")
	for mo_rel, count in compiled_mos:
		print(f"  - {mo_rel} ({count} entries)")
	if bundle_audio:
		print(f"Verified {len(REQUIRED_SOUND_STEMS)} weather/astronomy/historical sound effect file(s) (fallback WAVs generated: {len(generated_sounds)}).")
	else:
		print("Lightweight Store build: excluded heavy .mp3/.wav audio assets (downloadable via Audio Packs).")
	print(f"Validated {len(checked_pys)} Python source file(s).")
	print(f"Successfully packaged and verified: {package_path} ({pkg_mb:.2f} MB)")
	return package_path


def verify_nvda_addon(package_path: str, expect_bundled_audio: bool = False) -> List[str]:
	"""Verifies archive CRC integrity, required NVDA add-on paths, and optional bundled audio."""
	if not os.path.isfile(package_path):
		raise FileNotFoundError(f"Package not found: {package_path}")
	with zipfile.ZipFile(package_path, "r") as zf:
		corrupt = zf.testzip()
		if corrupt is not None:
			raise RuntimeError(f"Corrupt entry inside archive: {corrupt}")
		names = zf.namelist()
		if any(n.startswith("raw_sounds/") or "/raw_sounds/" in n for n in names):
			raise RuntimeError("Archive must NOT bundle the raw_sounds/ directory!")
		if any(n.startswith("raw_music/") or "/raw_music/" in n for n in names):
			raise RuntimeError("Archive must NOT bundle the raw_music/ directory!")

		missing = [req for req in REQUIRED_ARCHIVE_PATHS if req not in names]
		if missing:
			raise RuntimeError(f"Archive is missing required NVDA add-on files: {missing}")

		# Verify packaged Arabic binary MO catalog loads cleanly via GNUTranslations & translates UI
		ar_mo_bytes = zf.read("locale/ar/LC_MESSAGES/nvda.mo")
		ar_trans = gettext.GNUTranslations(io.BytesIO(ar_mo_bytes))
		if "utf-8" not in ar_trans.info().get("content-type", "").lower():
			raise RuntimeError("Bundled Arabic nvda.mo is missing UTF-8 Content-Type header!")
		if not ar_trans.info().get("plural-forms"):
			raise RuntimeError("Bundled Arabic nvda.mo is missing Plural-Forms header!")
		for probe_key in ("Global Weather Models", "General & Units", "Sounds, Music & Narrator"):
			tr_val = ar_trans.gettext(probe_key)
			if not tr_val or tr_val == probe_key:
				raise RuntimeError(f"Bundled Arabic nvda.mo failed to translate UI key: {probe_key!r}")

		if not expect_bundled_audio:
			heavy_audio = [
				n for n in names
				if n.startswith("globalPlugins/globalWeatherModels/sounds/")
				and n.lower().endswith((".mp3", ".wav"))
			]
			if heavy_audio:
				raise RuntimeError(
					f"Lightweight Store build must NOT bundle heavy audio files: {heavy_audio[:5]}"
				)
			return names

		music_entries = [
			n for n in names
			if n.startswith("globalPlugins/globalWeatherModels/sounds/music/")
			and n.lower().endswith((".wav", ".mp3"))
		]
		if not music_entries:
			raise RuntimeError("Archive is missing mastered broadcast music tracks in sounds/music/!")

		sfx_entries: List[str] = []
		for stem in REQUIRED_SOUND_STEMS:
			mp3_arc = f"globalPlugins/globalWeatherModels/sounds/{stem}.mp3"
			wav_arc = f"globalPlugins/globalWeatherModels/sounds/{stem}.wav"
			if mp3_arc in names:
				sfx_entries.append(mp3_arc)
			elif wav_arc in names:
				sfx_entries.append(wav_arc)
			else:
				raise RuntimeError(f"Archive is missing required sound effect for '{stem}' (.mp3 or .wav)!")

		for arcname in (*sfx_entries, *music_entries):
			is_music = "/sounds/music/" in arcname
			expected_channels = (2,) if is_music else (1, 2)
			raw_audio = zf.read(arcname)
			if arcname.lower().endswith(".wav"):
				with wave.open(io.BytesIO(raw_audio), "rb") as wf:
					if (
						wf.getnframes() <= 0
						or wf.getframerate() not in (44100, 48000)
						or wf.getsampwidth() != 2
						or wf.getnchannels() not in expected_channels
					):
						raise RuntimeError(f"Invalid WAV audio stream inside archive: {arcname}")
			else:
				sr, ch, br = _probe_mp3_header(raw_audio)
				if len(raw_audio) < 4096 or sr not in (44100, 48000) or ch not in expected_channels or br < 128:
					raise RuntimeError(
						f"Invalid MP3 audio stream inside archive: {arcname} (sr={sr}, ch={ch}, br={br})"
					)
		return names


if __name__ == "__main__":
	try:
		build_nvda_addon(bundle_audio="--bundle-audio" in sys.argv)
	except Exception as exc:
		print(f"BUILD FAILED: {exc}", file=sys.stderr)
		sys.exit(1)
