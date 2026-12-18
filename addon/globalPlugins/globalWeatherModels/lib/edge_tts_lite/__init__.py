# -*- coding: utf-8 -*-
"""Self-contained pure-Python Microsoft Edge Read-Aloud Neural TTS client library.

Bundled inside `addon/globalPlugins/globalWeatherModels/lib/edge_tts_lite/` so end-users
never need to install external packages or binary wheels on their system.
"""

from .client import (
	ARABIC_NEURAL_VOICES,
	DEFAULT_ARABIC_VOICE,
	DEFAULT_ENGLISH_VOICE,
	ENGLISH_NEURAL_VOICES,
	EdgeNeuralTTSClient,
	EdgeTTSError,
	format_rate_str,
	format_volume_str,
)
from .drm import DRM, generate_sec_ms_gec_v2

__all__ = [
	"ARABIC_NEURAL_VOICES",
	"DEFAULT_ARABIC_VOICE",
	"DEFAULT_ENGLISH_VOICE",
	"DRM",
	"ENGLISH_NEURAL_VOICES",
	"EdgeNeuralTTSClient",
	"EdgeTTSError",
	"format_rate_str",
	"format_volume_str",
	"generate_sec_ms_gec_v2",
]
