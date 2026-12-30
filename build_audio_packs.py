# -*- coding: utf-8 -*-
"""Builds standalone downloadable Audio Packs (`gwm-sfx-pack-v1.zip` & `gwm-music-pack-v1.zip`)
and generates `audio-packs-catalog.json` with exact SHA-256 digests and sizes.

Zero external dependencies (Python stdlib only).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from typing import Any, Dict, List, Tuple
import zipfile

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
ADDON_PKG_DIR = os.path.join(ROOT_DIR, "addon", "globalPlugins", "globalWeatherModels")
SOUNDS_DIR = os.path.join(ADDON_PKG_DIR, "sounds")
MUSIC_DIR = os.path.join(SOUNDS_DIR, "music")

if ADDON_PKG_DIR not in sys.path:
	sys.path.insert(0, ADDON_PKG_DIR)

from addon_meta import ADDON_GITHUB_URL  # noqa: E402

AUDIO_PACKS_RELEASE_TAG = "audio-packs-v1"
AUDIO_PACKS_VERSION = "1.0.0"


def _sha256_file(filepath: str) -> str:
	h = hashlib.sha256()
	with open(filepath, "rb") as fp:
		for chunk in iter(lambda: fp.read(65536), b""):
			h.update(chunk)
	return h.hexdigest().lower()


def _build_pack_zip(source_dir: str, dest_zip: str, extensions: Tuple[str, ...] = (".mp3",)) -> Tuple[int, str, int]:
	if not os.path.isdir(source_dir):
		raise FileNotFoundError(f"Audio source directory not found: {source_dir}")
	files = sorted(
		f for f in os.listdir(source_dir)
		if os.path.isfile(os.path.join(source_dir, f)) and f.lower().endswith(extensions)
	)
	if not files:
		raise RuntimeError(f"No {extensions} files found in {source_dir}")

	os.makedirs(os.path.dirname(os.path.abspath(dest_zip)), exist_ok=True)
	with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_STORED) as zf:
		for fname in files:
			zf.write(os.path.join(source_dir, fname), arcname=fname, compress_type=zipfile.ZIP_STORED)

	# Verify archive integrity
	with zipfile.ZipFile(dest_zip, "r") as zf:
		corrupt = zf.testzip()
		if corrupt is not None:
			raise RuntimeError(f"Corrupt zip entry in {dest_zip}: {corrupt}")

	size_bytes = os.path.getsize(dest_zip)
	digest = _sha256_file(dest_zip)
	return size_bytes, digest, len(files)


def build_all_audio_packs(output_dir: str = ROOT_DIR) -> Dict[str, Any]:
	"""Builds `gwm-sfx-pack-v1.zip`, `gwm-music-pack-v1.zip`, and `audio-packs-catalog.json`."""
	sfx_name = "gwm-sfx-pack-v1.zip"
	music_name = "gwm-music-pack-v1.zip"
	sfx_zip = os.path.join(output_dir, sfx_name)
	music_zip = os.path.join(output_dir, music_name)

	sfx_size, sfx_sha, sfx_count = _build_pack_zip(SOUNDS_DIR, sfx_zip)
	music_size, music_sha, music_count = _build_pack_zip(MUSIC_DIR, music_zip)

	base_url = f"{ADDON_GITHUB_URL}/releases/download/{AUDIO_PACKS_RELEASE_TAG}"
	catalog: Dict[str, Any] = {
		"schema_version": 1,
		"release_tag": AUDIO_PACKS_RELEASE_TAG,
		"packs": [
			{
				"id": "sfx",
				"name": "Weather, Astronomy, Seismic & Prayer Sound Effects Pack",
				"name_ar": "حزمة المؤثرات الصوتية الجوية والفلكية والزلزالية والصلاة",
				"version": AUDIO_PACKS_VERSION,
				"filename": sfx_name,
				"size_bytes": sfx_size,
				"file_count": sfx_count,
				"sha256": sfx_sha,
				"download_url": f"{base_url}/{sfx_name}",
				"target_subdir": "sfx",
			},
			{
				"id": "music",
				"name": "Broadcast Background Music Bed Pack (44.1/48 kHz Stereo)",
				"name_ar": "حزمة الموسيقى الخلفية الإذاعية للنشرات الموسعة (ستيريو عالي النقاء)",
				"version": AUDIO_PACKS_VERSION,
				"filename": music_name,
				"size_bytes": music_size,
				"file_count": music_count,
				"sha256": music_sha,
				"download_url": f"{base_url}/{music_name}",
				"target_subdir": "music",
			},
		],
	}

	root_catalog_path = os.path.join(output_dir, "audio-packs-catalog.json")
	with open(root_catalog_path, "w", encoding="utf-8", newline="\n") as fp:
		json.dump(catalog, fp, ensure_ascii=False, indent=2)

	if os.path.abspath(output_dir) == os.path.abspath(ROOT_DIR):
		embedded_catalog_path = os.path.join(ADDON_PKG_DIR, "audio-packs-catalog.json")
		with open(embedded_catalog_path, "w", encoding="utf-8", newline="\n") as fp:
			json.dump(catalog, fp, ensure_ascii=False, indent=2)

	print(f"Built {sfx_name}: {sfx_count} files, {sfx_size / (1024 * 1024):.2f} MB, SHA256={sfx_sha}")
	print(f"Built {music_name}: {music_count} files, {music_size / (1024 * 1024):.2f} MB, SHA256={music_sha}")
	print(f"Wrote catalog: {root_catalog_path}")
	return catalog


if __name__ == "__main__":
	build_all_audio_packs()
