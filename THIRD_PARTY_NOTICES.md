# Third-Party Audio Notices — Global Weather Models NVDA Add-on

The add-on **source code** is licensed under the GNU General Public License v2.0 or later (see `LICENSE`).
Some bundled **audio assets** were produced from free stock files published by **Mixkit** (<https://mixkit.co/>).
Those audio items remain subject to the Mixkit licenses below and are **not** covered by the GPL.

## 1. Background music tracks (`sounds/music/*.mp3`)

Source files in `raw_music/` (not shipped in the add-on package) → bundled track:

| Source file (Mixkit) | Bundled track |
|---|---|
| `mixkit-a-voice-from-the-past-548.mp3` | `A_Voice_From_The_Past.mp3` |
| `mixkit-close-up-1167.mp3` | `Close_Up.mp3` |
| `mixkit-digital-clouds-175.mp3` | `Digital_Clouds.mp3` |
| `mixkit-echoes-188.mp3` | `Echoes.mp3` |
| `mixkit-forest-mist-whispers-148.mp3` | `Forest_Mist_Whispers.mp3` |
| `mixkit-infinity-440.mp3` | `Infinity.mp3` |
| `mixkit-new-bass-01-720.mp3` | `New_Bass_01.mp3` |
| `mixkit-placeit-world-01-724.mp3` | `Placeit_World_01.mp3` |
| `mixkit-serene-view-443.mp3` | `Serene_View.mp3` |
| `mixkit-vastness-184.mp3` | `Vastness.mp3` |

**License:** Mixkit Stock Music Free License — <https://mixkit.co/license/#musicFree>

- **Allowed:** free use in commercial and non-commercial projects; download, copy, modify, distribute and publicly perform the music items on web or social-media platforms, including internet-based video-on-demand services, podcasts and advertisements (YouTube videos, educational purposes, online marketing ads).
- **Not allowed:** use in CDs or DVDs, TV or radio broadcasts, video games; remixing them or incorporating them in a music-only track; claiming them as your own; registering them on any rights-management service.

> **Publishing note:** before distributing the add-on publicly (e.g. via the NVDA Add-on Store), review whether bundling the complete music tracks inside the add-on package is acceptable under the Mixkit Stock Music Free License, which does not explicitly list software redistribution. If in doubt, replace these tracks with self-produced or CC0/public-domain music, or obtain written permission from Mixkit.

## 2. Weather sound effects (`sounds/*.mp3`)

The following ambient sound effects were produced by trimming, fading, loudness-normalizing and re-encoding recordings downloaded from Mixkit (`raw_sounds/mixkit-*.wav`, not shipped in the add-on package):

| Source file (Mixkit) | Bundled effect |
|---|---|
| `mixkit-blizzard-cold-winds-1153.wav` | `snow.mp3` |
| `mixkit-crickets-and-insects-in-the-wild-ambience-39.wav` | `clear_night.mp3` |
| `mixkit-heavy-rain-drops-2399.wav` | `heavy_rain.mp3` |
| `mixkit-light-rain-loop-1253.wav` | `rain.mp3` |
| `mixkit-morning-birds-2472.wav` | `sunny.mp3` |
| `mixkit-sea-waves-with-birds-loop-1185.wav` | `marine.mp3` |
| `mixkit-strong-wild-wind-in-a-storm-2407.wav` | `windy.mp3` |
| `mixkit-thunder-rumble-during-a-storm-2395.wav` | `thunderstorm.mp3` |

**License:** Mixkit Sound Effects Free License — <https://mixkit.co/license/#sfxFree>

- **Allowed:** use in commercial and non-commercial projects as part of a larger End Product that incorporates the item alongside other things (YouTube videos, social-media posts, online marketing ads, educational purposes, music videos, filmmaking, video games, TV & radio broadcasts, CDs & DVDs).
- **Not allowed:** redistribute the item on its own, as stock, in a tool or template, or with source files; claim it as your own; register it on any rights-management service.

The remaining bundled effects (`alert.mp3`, `astronomy.mp3`, `cloudy.mp3`, `dust.mp3`, `eclipse.mp3`, `earthquake.mp3`, `fog.mp3`, `historical.mp3`) are synthesized or processed locally by the project's own scripts (`generate_sounds.py`, `prepare_real_sounds.py`).

## 3. Edge Neural TTS client (`lib/edge_tts_lite/`)

`lib/edge_tts_lite/drm.py` states that it is adapted from the open-source `edge-tts` 7.4.2 DRM specification and re-implemented with the Python standard library only. `edge-tts` is distributed under LGPL-3.0; keep this attribution when redistributing and review the upstream license before publishing.

## 4. Online services

Weather, earthquake, archive, geocoding and AI/TTS endpoints (Open-Meteo, USGS, EMSC, NOAA NCEI, GitHub, Microsoft Edge Read-Aloud, Google Gemini, ElevenLabs) are third-party services accessed at runtime and are governed by their own terms of use. API keys entered by the user are stored encrypted with Windows DPAPI and are never bundled.

---

# إشعارات الأصول الصوتية الخارجية — إضافة Global Weather Models لـ NVDA

شيفرة الإضافة مرخّصة بموجب رخصة GNU GPL v2.0 أو أحدث (انظر `LICENSE`). أما بعض الملفات الصوتية المضمّنة فقد أُنتجت من ملفات مجانية منشورة على **Mixkit** (<https://mixkit.co/>)، وتبقى خاضعة لتراخيص Mixkit التالية ولا تغطيها رخصة GPL:

- **مقاطع الموسيقى الخلفية (`sounds/music/*.mp3`):** عشرة مقاطع مُشتقّة من ملفات `raw_music/mixkit-*.mp3` وفق **Mixkit Stock Music Free License** (<https://mixkit.co/license/#musicFree>). تسمح الرخصة بالاستخدام في المشاريع التجارية وغير التجارية والبث عبر الويب ووسائل التواصل والبودكاست والإعلانات، وتمنع الاستخدام في الأقراص المدمجة أو البث التلفزيوني والإذاعي أو ألعاب الفيديو، وإعادة المزج أو الدمج في مقطع موسيقي فقط، ونسبتها إلى نفسك أو تسجيلها لدى جهات إدارة الحقوق.
- **المؤثرات الصوتية الجوية (`sounds/*.mp3`):** ثمانية مؤثرات مُعالَجة من ملفات `raw_sounds/mixkit-*.wav` وفق **Mixkit Sound Effects Free License** (<https://mixkit.co/license/#sfxFree>)، وتسمح باستخدامها ضمن منتج نهائي أكبر ولا تسمح بإعادة توزيعها منفردة أو كملفات مصدر.
- بقية المؤثرات (`alert` و`astronomy` و`cloudy` و`dust` و`eclipse` و`earthquake` و`fog` و`historical`) مُولَّدة أو مُعالَجة محليًا بواسطة سكربتات المشروع (`generate_sounds.py` و`prepare_real_sounds.py`).

> **ملاحظة قبل النشر العام:** راجع مدى توافق تضمين مقاطع الموسيقى الكاملة داخل حزمة الإضافة مع Mixkit Stock Music Free License، أو استبدلها بموسيقى من إنتاجك أو برخصة CC0/الملك العام، أو احصل على إذن كتابي من Mixkit. التفاصيل الكاملة وجدول الملفات في `THIRD_PARTY_NOTICES.md`.
