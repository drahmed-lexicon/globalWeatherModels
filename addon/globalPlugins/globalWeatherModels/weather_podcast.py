# -*- coding: utf-8 -*-
"""Personal Scheduled Weather Podcast Builder (`weather_podcast.py`).

Generates ready-to-listen `.mp3` weather podcast episodes combining:
  - Greeting, Gregorian & Hijri date
  - Current weather & detailed broadcast bulletin (synoptic or Gemini AI)
  - 7-day highlights & top active weather/dust/astronomical alert
  - Human neural voice synthesis (Edge Neural / Gemini / ElevenLabs)
  - Optional ffmpeg intro + `-22 dB` background music bed mixing (gracefully saves pure MP3 if ffmpeg is absent)
  - Daily schedule guard (`last_podcast_date`) and automatic pruning of oldest episodes beyond `max_episodes`.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
import io
import os
import shutil
import subprocess
import tempfile
from typing import Any, Callable, List, Optional
import wave

from .astronomy import format_hijri_date, gregorian_to_hijri
from .tts_normalizer import normalize_for_broadcast_tts, split_into_broadcast_chunks
from .weather_data import get_translator

DEFAULT_PODCAST_DIR_NAME = "GlobalWeatherPodcasts"


class PodcastGenerationError(Exception):
	"""Raised when podcast audio generation fails."""


@dataclass
class PodcastEpisodeResult:
	filepath: str
	location_name: str
	episode_date: str
	mixed_with_music: bool
	pruned_count: int = 0


def resolve_default_podcast_dir(custom_dir: str = "") -> str:
	if (custom_dir or "").strip():
		return os.path.abspath(os.path.expanduser(custom_dir.strip()))
	home = os.path.expanduser("~")
	docs = os.path.join(home, "Documents")
	base = docs if os.path.isdir(docs) else home
	return os.path.join(base, DEFAULT_PODCAST_DIR_NAME)


def build_podcast_script(
	location_name: str,
	bulletin_text: str,
	weekly_summary: str = "",
	alert_summary: str = "",
	target_dt: Optional[datetime] = None,
	lang_preference: str = "auto",
) -> str:
	"""Composes a crisp radio/podcast script ready for human-voice narration."""
	_tr, lang = get_translator(lang_preference)
	dt = target_dt or datetime.now()
	g_date = dt.strftime("%Y-%m-%d")
	hijri_str = format_hijri_date(gregorian_to_hijri(dt.date()), lang=lang, include_note=False)

	sections: List[str] = []
	if lang == "ar":
		greeting = "صباح الخير" if dt.hour < 12 else ("مساء الخير" if dt.hour >= 17 else "أهلاً بكم")
		sections.append(
			f"{greeting}، معكم البودكاست الجوي الشخصي لمدينة {location_name}، "
			f"ليوم {g_date} الموافق {hijri_str}."
		)
	else:
		greeting = "Good morning" if dt.hour < 12 else ("Good evening" if dt.hour >= 17 else "Welcome")
		sections.append(
			f"{greeting}. This is your personal weather podcast for {location_name}, "
			f"for {g_date} ({hijri_str})."
		)

	if (bulletin_text or "").strip():
		sections.append(bulletin_text.strip())
	if (weekly_summary or "").strip():
		hdr = "أبرز ملامح الأسبوع القادم:" if lang == "ar" else "Highlights for the week ahead:"
		sections.append(f"{hdr} {weekly_summary.strip()}")
	if (alert_summary or "").strip():
		hdr = "تنبيه مهم:" if lang == "ar" else "Important alert:"
		sections.append(f"{hdr} {alert_summary.strip()}")

	closing = (
		"كانت هذه نشرتكم الجوية الصوتية اليومية من راصد نماذج الطقس العالمية. نتمنى لكم يومًا آمنًا وموفقًا."
		if lang == "ar"
		else "That concludes your daily personal weather podcast from Global Weather Models. Stay safe and have a great day."
	)
	sections.append(closing)
	return "\n\n".join(sections)


def should_run_scheduled_podcast(
	enabled: bool,
	scheduled_hm: str,
	last_podcast_date: str,
	now_local: Optional[datetime] = None,
) -> bool:
	"""Returns True once per day when local clock reaches or passes `scheduled_hm`."""
	if not enabled:
		return False
	dt = now_local or datetime.now()
	today_iso = dt.strftime("%Y-%m-%d")
	if (last_podcast_date or "").strip() == today_iso:
		return False
	try:
		hh_s, mm_s = (scheduled_hm or "07:00").strip().split(":", 1)
		sched_min = int(hh_s) * 60 + int(mm_s)
	except Exception:
		sched_min = 7 * 60
	now_min = dt.hour * 60 + dt.minute
	return now_min >= sched_min


def prune_old_podcast_episodes(output_dir: str, max_episodes: int = 7) -> int:
	"""Deletes oldest `gwm_podcast_*.mp3` files beyond `max_episodes`. Returns deleted count."""
	keep = max(1, int(max_episodes))
	if not os.path.isdir(output_dir):
		return 0
	files = [
		os.path.join(output_dir, f)
		for f in os.listdir(output_dir)
		if f.lower().startswith("gwm_podcast_") and f.lower().endswith((".mp3", ".wav"))
	]
	if len(files) <= keep:
		return 0
	files.sort(key=lambda p: (os.path.getmtime(p), os.path.basename(p)))
	to_remove = files[: len(files) - keep]
	removed = 0
	for path in to_remove:
		try:
			os.remove(path)
			removed += 1
		except OSError:
			pass
	return removed


def _mix_podcast_with_ffmpeg(
	voice_mp3: str,
	music_path: str,
	dest_mp3: str,
	ffmpeg_bin: str,
) -> bool:
	"""Mixes short intro + `-22 dB` looped background music bed with narrator voice via ffmpeg."""
	cmd = [
		ffmpeg_bin,
		"-y",
		"-i",
		voice_mp3,
		"-stream_loop",
		"-1",
		"-i",
		music_path,
		"-filter_complex",
		"[1:a]volume=-22dB[bg];[0:a]adelay=1500|1500[v];[v][bg]amix=inputs=2:duration=first:dropout_transition=2[out]",
		"-map",
		"[out]",
		"-codec:a",
		"libmp3lame",
		"-b:a",
		"192k",
		dest_mp3,
	]
	kwargs = {"capture_output": True, "timeout": 120, "check": False}
	if os.name == "nt":
		kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
	try:
		proc = subprocess.run(cmd, **kwargs)  # type: ignore[arg-type]
		return proc.returncode == 0 and os.path.isfile(dest_mp3) and os.path.getsize(dest_mp3) > 1000
	except Exception:
		return False


def _concat_wav_chunks(wav_blobs: List[bytes], dest_wav: str) -> None:
	"""Concatenates multiple WAV byte blobs cleanly into a single valid WAV file."""
	params = None
	frames: List[bytes] = []
	for blob in wav_blobs:
		with wave.open(io.BytesIO(blob), "rb") as wf:
			if params is None:
				params = wf.getparams()
			frames.append(wf.readframes(wf.getnframes()))
	if params is None:
		raise PodcastGenerationError("No valid WAV frames synthesized.")
	with wave.open(dest_wav, "wb") as out_wf:
		out_wf.setnchannels(params.nchannels)
		out_wf.setsampwidth(params.sampwidth)
		out_wf.setframerate(params.framerate)
		out_wf.writeframes(b"".join(frames))


def generate_podcast_episode(
	script_text: str,
	location_name: str,
	output_dir: str,
	synthesize_chunk_fn: Callable[[str], bytes],
	include_music: bool = True,
	music_track_path: Optional[str] = None,
	max_episodes: int = 7,
	lang_preference: str = "auto",
	episode_dt: Optional[datetime] = None,
	ffmpeg_lookup_fn: Callable[[str], Optional[str]] = shutil.which,
	audio_ext: str = "mp3",
	max_chars_per_chunk: int = 600,
	max_workers: int = 3,
) -> PodcastEpisodeResult:
	"""Synthesizes `script_text` into a single `.mp3` (or `.wav`) episode in parallel, optionally mixed with music."""
	_tr, lang = get_translator(lang_preference)
	dt = episode_dt or datetime.now()
	ep_date = dt.strftime("%Y-%m-%d")
	safe_city = "".join(ch if ch.isalnum() else "_" for ch in (location_name or "city").split(",")[0]).strip("_") or "city"
	os.makedirs(output_dir, exist_ok=True)
	ext_clean = "wav" if (audio_ext or "").strip().lower() == "wav" else "mp3"
	dest_mp3 = os.path.join(output_dir, f"gwm_podcast_{ep_date}_{safe_city}.mp3")
	dest_path = dest_mp3 if ext_clean == "mp3" else os.path.join(output_dir, f"gwm_podcast_{ep_date}_{safe_city}.wav")

	normalized = normalize_for_broadcast_tts(script_text, language="ar" if lang == "ar" else "en")
	chunks = split_into_broadcast_chunks(normalized, max_chars=max(300, int(max_chars_per_chunk)))
	if not chunks:
		raise PodcastGenerationError("Empty podcast script.")

	# Synthesize chunks in parallel (preserving exact order) for 3x faster episode generation
	workers = max(1, min(int(max_workers), len(chunks)))
	if workers == 1:
		audio_parts = [b for b in (synthesize_chunk_fn(ch) for ch in chunks) if b]
	else:
		with ThreadPoolExecutor(max_workers=workers) as pool:
			results = list(pool.map(synthesize_chunk_fn, chunks))
		audio_parts = [b for b in results if b]

	if not audio_parts:
		raise PodcastGenerationError("TTS synthesizer produced no audio data.")

	mixed = False
	has_music = bool(include_music and music_track_path and os.path.isfile(music_track_path))
	ffmpeg_bin = ffmpeg_lookup_fn("ffmpeg") if has_music else None

	if ffmpeg_bin and music_track_path:
		tmp_suffix = f".{ext_clean}"
		with tempfile.NamedTemporaryFile(suffix=tmp_suffix, delete=False) as tf:
			tmp_voice = tf.name
		try:
			if ext_clean == "wav":
				_concat_wav_chunks(audio_parts, tmp_voice)
			else:
				with open(tmp_voice, "wb") as fp:
					fp.write(b"".join(audio_parts))
			mixed = _mix_podcast_with_ffmpeg(tmp_voice, music_track_path, dest_mp3, ffmpeg_bin)
			if mixed:
				dest_path = dest_mp3
		finally:
			try:
				os.remove(tmp_voice)
			except OSError:
				pass

	if not mixed:
		if ext_clean == "wav":
			if has_music and music_track_path:
				# Pure-Python studio mix fallback (no ffmpeg needed for Gemini WAV!)
				with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
					tmp_wav = tf.name
				try:
					_concat_wav_chunks(audio_parts, tmp_wav)
					from .music_bed_manager import export_mixed_broadcast_audio

					export_mixed_broadcast_audio(
						voice_chunk_paths=[tmp_wav],
						music_track_path=music_track_path,
						dest_wav_path=dest_path,
						intro_outro_enabled=True,
						intro_volume_pct=45,
						duck_volume_pct=12,
					)
					mixed = True
				except Exception:
					_concat_wav_chunks(audio_parts, dest_path)
				finally:
					try:
						os.remove(tmp_wav)
					except OSError:
						pass
			else:
				_concat_wav_chunks(audio_parts, dest_path)
		else:
			with open(dest_path, "wb") as fp:
				fp.write(b"".join(audio_parts))

	pruned = prune_old_podcast_episodes(output_dir, max_episodes=max_episodes)
	return PodcastEpisodeResult(
		filepath=dest_path,
		location_name=location_name,
		episode_date=ep_date,
		mixed_with_music=mixed,
		pruned_count=pruned,
	)


def generate_dialogue_podcast_episode(
	turns: List[Any],
	location_name: str,
	output_dir: str,
	synthesize_turn_fn: Callable[[str, str], bytes],
	include_music: bool = True,
	music_track_path: Optional[str] = None,
	max_episodes: int = 7,
	lang_preference: str = "auto",
	episode_dt: Optional[datetime] = None,
	ffmpeg_lookup_fn: Callable[[str], Optional[str]] = shutil.which,
	audio_ext: str = "mp3",
	max_workers: int = 2,
) -> PodcastEpisodeResult:
	"""Synthesizes a two-host dialogue (`[(speaker, text), ...]`) into a single podcast MP3/WAV."""
	_tr, lang = get_translator(lang_preference)
	dt = episode_dt or datetime.now()
	ep_date = dt.strftime("%Y-%m-%d")
	safe_city = "".join(ch if ch.isalnum() else "_" for ch in (location_name or "city").split(",")[0]).strip("_") or "city"
	os.makedirs(output_dir, exist_ok=True)
	ext_clean = "wav" if (audio_ext or "").strip().lower() == "wav" else "mp3"
	dest_mp3 = os.path.join(output_dir, f"gwm_podcast_{ep_date}_{safe_city}_dialogue.mp3")
	dest_path = dest_mp3 if ext_clean == "mp3" else os.path.join(output_dir, f"gwm_podcast_{ep_date}_{safe_city}_dialogue.wav")

	work_items: List[tuple[str, str]] = []
	for t in turns or ():
		spk = str(getattr(t, "speaker", "host") or "host").strip().lower()
		txt = str(getattr(t, "text", "") or "").strip()
		if not txt:
			continue
		norm = normalize_for_broadcast_tts(txt, language="ar" if lang == "ar" else "en")
		if norm:
			work_items.append(("analyst" if spk == "analyst" else "host", norm))
	if not work_items:
		raise PodcastGenerationError("Empty dialogue podcast script.")

	workers = max(1, min(int(max_workers), len(work_items)))
	if workers == 1:
		audio_parts = [b for b in (synthesize_turn_fn(s, tx) for s, tx in work_items) if b]
	else:
		with ThreadPoolExecutor(max_workers=workers) as pool:
			results = list(pool.map(lambda item: synthesize_turn_fn(item[0], item[1]), work_items))
		audio_parts = [b for b in results if b]
	if not audio_parts:
		raise PodcastGenerationError("Dialogue TTS synthesizer produced no audio data.")

	mixed = False
	has_music = bool(include_music and music_track_path and os.path.isfile(music_track_path))
	ffmpeg_bin = ffmpeg_lookup_fn("ffmpeg") if has_music else None

	if ffmpeg_bin and music_track_path:
		with tempfile.NamedTemporaryFile(suffix=f".{ext_clean}", delete=False) as tf:
			tmp_voice = tf.name
		try:
			if ext_clean == "wav":
				_concat_wav_chunks(audio_parts, tmp_voice)
			else:
				with open(tmp_voice, "wb") as fp:
					fp.write(b"".join(audio_parts))
			mixed = _mix_podcast_with_ffmpeg(tmp_voice, music_track_path, dest_mp3, ffmpeg_bin)
			if mixed:
				dest_path = dest_mp3
		finally:
			try:
				os.remove(tmp_voice)
			except OSError:
				pass

	if not mixed:
		if ext_clean == "wav":
			_concat_wav_chunks(audio_parts, dest_path)
		else:
			with open(dest_path, "wb") as fp:
				fp.write(b"".join(audio_parts))

	pruned = prune_old_podcast_episodes(output_dir, max_episodes=max_episodes)
	return PodcastEpisodeResult(
		filepath=dest_path,
		location_name=location_name,
		episode_date=ep_date,
		mixed_with_music=mixed,
		pruned_count=pruned,
	)
