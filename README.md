# Global Weather Models (NVDA Add-on) | راصد نماذج الطقس العالمية

[![Version](https://img.shields.io/badge/version-2.3.0-blue.svg)](https://github.com/drahmed-lexicon/globalWeatherModels/releases)
[![NVDA](https://img.shields.io/badge/NVDA-2024.1%E2%80%932026.1-green.svg)](https://www.nvaccess.org/)
[![License: GPL v2+](https://img.shields.io/badge/License-GPL%20v2%2B-orange.svg)](LICENSE)

**English** | [العربية](#العربية)

---

## English

**Global Weather Models** is a comprehensive, accessible NVDA screen-reader add-on (zero external runtime dependencies) for global numerical weather prediction, broadcast-style narrated bulletins, seismic monitoring, astronomy, and multi-source historical climate archives.

### Key Features

- **Global NWP Weather Models & Comparison:** Live current conditions, hourly (24/48h), and 7-day forecasts from Open-Meteo (`best_match`, `ECMWF IFS`, `NOAA GFS`, `DWD ICON`, `CMC GEM`, `JMA`, `UKMO`) with side-by-side comparison tables, run-to-run diffs, 14-day ensemble probabilities, and 10-year climate normals.
- **Broadcast Bulletins, AI Journalism & Human Voice Narrator:** TV/radio-style synoptic bulletins (surface pressure tendency, 500 hPa / 850 hPa upper air, CAPE), optional **Gemini AI** journalism and Q&A, online neural narrator voices (**Edge Neural TTS**, **Gemini TTS**, **ElevenLabs**) with **44.1/48 kHz Stereo MP3 background music** featuring Intro, Auto-Ducking, Loop, and Outro, plus MP3/WAV export.
- **Air Quality, Dust Storms, Marine & Tides:** Dust concentration and pollen alerts, Douglas sea-state waves, sea-level tide forecasts for coastal locations, and graceful inland messaging.
- **8-Direction Audio Radar Nowcasting:** Spatial stereo-panned rain/storm audio around your active location across 8 compass bearings (`N, NE, E, SE, S, SW, W, NW`).
- **Astronomy & Sky Events:** Live Moon distance, perigee/apogee status, approximate Hijri dates, lunar phases, and 48-hour solar/lunar eclipse alerts.
- **Dual-Source Earthquake & Tsunami Monitor:** Real-time local and global events from **USGS** and **EMSC** with deduplication, compass bearing/distance, tsunami alerts, and historical archive since 1900.
- **Historical Weather Archives (Since the 19th Century) & Chronicles:**
  - Single-day lookup and customizable extreme-record periods (including **Top 5 Coldest Daytime Highs**) merging **ERA5 (1940–yesterday)** with **NOAA GHCN-Daily** ground stations before 1940.
  - Per-element `ghcnd-inventory.txt` indexing, **progressive radius expansion** (`150 → 400 → 800 → 1500 → 2500 km`) with explicit regional fallback alerts, and **multi-station composite gap-filling** (3–5 nearest stations).
  - **Historical Climate & Seismic Chronicles Across the Ages** via Gemini AI with Google Search Grounding, strict anti-fabrication rules for pre-instrumental eras, and source citations.
- **Daily Utility & Accessibility:** Driving, allergy/breathing, and outdoor activity indexes; automatic Morning Briefings; multi-city Travel Planner; audio curve sonification; searchable **Command Hub**; 6-tab localized NVDA Settings panel; JSON profile backup; and SHA-256-verified **GitHub Releases self-updater**.
- **High-Fidelity Compact Audio:** All 16 ambient SFX and 10 broadcast music tracks are encoded as ~256 kbps CBR MP3 (44.1/48 kHz, Stereo preserved) and decoded natively on Windows via `msacm32.dll`, keeping the add-on package around **48 MB**.

### Quick Command Layer Shortcuts (`NVDA+W`)

Press **`NVDA+W`** once to enter the command layer (plays a short ready tone), then press a single key:

| Key | Action |
| :--- | :--- |
| **`Tab`** | Open the searchable **Command Hub** |
| **`W` / `Space` / `Enter`** | Speak current weather (with accompanying weather sound) |
| **`D`** | Open detailed hourly & 7-day forecast report |
| **`C`** | Compare global weather models side-by-side |
| **`Z`** | 8-direction stereo **Audio Weather Radar** |
| **`B`** | Broadcast synoptic weather bulletin (text/HTML) |
| **`V` / `Shift+V`** | Listen to broadcast bulletin / current weather with human narrator & music |
| **`P` / `X`** | Pause/resume narrator & music / Stop all audio immediately |
| **`A` / `O`** | Air Quality & Dust / Marine Waves & Tides |
| **`Y`** | Astronomy, Moon distance, Hijri date & Eclipses |
| **`U`** | Historical Weather Archive (ERA5, Pre-1940 GHCN-Daily, Custom Period & Chronicles) |
| **`Shift+E` / `E`** | Earthquake & Tsunami Monitor / Severe Weather & Eclipse Alerts |
| **`J` / `T` / `Q`** | Activity Indexes / Travel Planner / Gemini AI Weather Q&A |
| **`N` / `I` / `G`** | 14-day Ensembles / Run Diffs & Climate Normals / Audio Sonification |
| **`M` / `L` / `←` `→` / `R`** | Cycle model / Manage locations / Switch location / Force refresh |
| **`H` / `F1` / `Escape`** | Layer help / Open localized **`readme.html`** guide / Cancel |

### Installation & Updates

1. Download the latest `globalWeatherModels-2.3.0.nvda-addon` package from [GitHub Releases](https://github.com/drahmed-lexicon/globalWeatherModels/releases).
2. Double-click the `.nvda-addon` file (or open **NVDA Menu → Tools → Manage add-ons → Install…**) and confirm installation.
3. Restart NVDA when prompted.
4. Check for future updates anytime from **NVDA Settings → Global Weather Models → Backup & Updates**. Updates are verified against the release asset's SHA-256 digest before installation.

### Building from Source

```bash
python -m unittest discover -s tests -v
python build_addon.py
```

The build script compiles `.po` translation catalogs to `.mo` using pure Python and produces `globalWeatherModels-<version>.nvda-addon`.

### License & Credits

- Source code: **GNU General Public License v2.0 or later** (`LICENSE`).
- Weather & seismic data: [Open-Meteo](https://open-meteo.com/), [NOAA GHCN-Daily](https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily), [USGS](https://earthquake.usgs.gov/), and [EMSC](https://www.seismicportal.eu/).
- Third-party bundled stock audio credits: see `THIRD_PARTY_NOTICES.md`.

---

## العربية

<div dir="rtl">

**راصد نماذج الطقس العالمية (Global Weather Models)** إضافة شاملة ومتاحة كليًا لقارئ الشاشة **NVDA** (دون أي اعتماديات خارجية وقت التشغيل)، لرصد الطقس العالمي عبر نماذج التنبؤ العددية، والنشرات الإخبارية الإذاعية، والزلازل، والفلك، والأرشيف المناخي التاريخي متعدد المصادر.

### أبرز المزايا

- **نماذج الطقس العالمية والمقارنة:** رصد الحالة الحالية والتنبؤ الساعي (24/48 ساعة) واليومي (7 أيام) عبر Open-Meteo (`best_match`، `ECMWF IFS`، `NOAA GFS`، `DWD ICON`، `CMC GEM`، `JMA`، `UKMO`)، مع جداول مقارنة بين النماذج، وفروق التحديث الأخير، وتوقعات المجموعات لـ 14 يومًا، والمعدل المناخي لعشر سنوات.
- **النشرة الجوية الإخبارية، الذكاء الاصطناعي، والمذيع البشري:** نشرات سينوبتيكية بأسلوب التلفزيون والإذاعة (ميل الضغط الجوي، طبقات 500/850 هكتوباسكال، `CAPE`)، وصياغة اختيارية عبر **Gemini AI**، مع أصوات عصبية بشرية (**Edge Neural TTS**، **Gemini TTS**، **ElevenLabs**) وموسيقى خلفية مجسّمة (**44.1/48 kHz Stereo MP3**) بنظام الشارة الافتتاحية والخفض التلقائي (Auto-Ducking) والتكرار والخاتمة، مع إمكانية التصدير إلى MP3/WAV.
- **جودة الهواء والغبار والنشرة البحرية والمد والجزر:** تتبّع العواصف الترابية وحبوب اللقاح، وحالة البحر وفق مقياس دوغلاس، وتقديرات المد والجزر للمدن الساحلية، مع رسائل مهذبة للمناطق الداخلية.
- **رادار الطقس الاتجاهي المجسّم:** رصد الهطول والعواصف في 8 اتجاهات حول المدينة مع توجيه صوتي مجسّم بين السماعة اليمنى واليسرى.
- **الرصد الفلكي:** المسافة الحية للقمر (الحضيض/الأوج)، التاريخ الهجري التقريبي، أطوار القمر، وتنبيهات الخسوف والكسوف خلال 48 ساعة.
- **راصد الزلازل والتسونامي ثنائي المصدر:** رصد محلي وعالمي من **USGS** و**EMSC** مع إزالة التكرار، وحساب المسافة والاتجاه بالبوصلة، وتنبيهات التسونامي، والأرشيف الزلزالي منذ عام 1900.
- **الأرشيف المناخي التاريخي (منذ القرن التاسع عشر) والوقائع عبر العصور:**
  - البحث عن يوم تاريخي محدد وتخصيص الفترة الزمنية للأرقام القياسية (بما فيها **أبرد 5 درجات عظمى نهارية**) بالدمج الهجين بين **ERA5 (من 1940)** ومحطات **NOAA GHCN-Daily** قبل 1940.
  - فهرسة سنوات التغطية لكل عنصر عبر `ghcnd-inventory.txt`، و**التوسيع التدريجي لنطاق البحث** (`150 ← 400 ← 800 ← 1500 ← 2500 كم`) مع تنبيه صريح عند استخدام محطة إقليمية، و**الدمج الهجين متعدد المحطات** (3–5 محطات) لسد فجوات الأيام المفقودة.
  - قسم **«الوقائع المناخية والزلزالية عبر العصور»** عبر Gemini AI مع Google Search Grounding وقواعد صارمة تمنع اختلاق الأرقام لحقب ما قبل الأجهزة وتوثّق المصادر التاريخية.
- **أدوات يومية وتخصيص كامل:** مؤشرات القيادة والتنفس والأنشطة الخارجية، موجز الصباح التلقائي، مخطط السفر، التمثيل الصوتي للمنحنيات، **مركز القيادة الموحّد** القابل للبحث، لوحة إعدادات معرّبة بالكامل من 6 تبويبات، نسخ احتياطي JSON، ومحدّث تلقائي عبر GitHub Releases مع التحقق من بصمة SHA-256.
- **صوت عالي النقاء بحجم مدمج:** جميع المؤثرات الصوتية (16 ملفًا) ومقطوعات الموسيقى (10 مقطوعات) مرمّزة بصيغة MP3 ثابتة المعدل (~256 kbps، تردد 44.1/48 kHz، ستيريو) مع فك ترميز فوري مدمج في ويندوز عبر `msacm32.dll`، ليصل حجم الحزمة إلى نحو **48 ميجابايت** فقط.

### أهم اختصارات طبقة الأوامر (`NVDA+W`)

اضغط **`NVDA+W`** مرة واحدة لتفعيل طبقة الأوامر، ثم اضغط مفتاحًا واحدًا فقط:

| المفتاح | الوظيفة |
| :--- | :--- |
| **`Tab`** | فتح **مركز القيادة الموحّد** القابل للبحث |
| **`W` / `Space` / `Enter`** | نطق الطقس الحالي مع صوت الطقس المرافق |
| **`D`** | فتح التقرير التفصيلي (الساعي واليومي لـ 7 أيام) |
| **`C`** | مقارنة النماذج العالمية جنبًا إلى جنب |
| **`Z`** | **رادار الطقس الاتجاهي** الصوتي المجسّم |
| **`B`** | النشرة الجوية الإخبارية المفصلة (نص/HTML) |
| **`V` / `Shift+V`** | الاستماع للنشرة أو الطقس الحالي بصوت المذيع البشري والموسيقى |
| **`P` / `X`** | إيقاف مؤقت/استئناف المذيع والموسيقى / إيقاف كل الأصوات فورًا |
| **`A` / `O`** | جودة الهواء والغبار / النشرة البحرية والأمواج والمد والجزر |
| **`Y`** | الرصد الفلكي وبُعد القمر والتاريخ الهجري والخسوف والكسوف |
| **`U`** | الأرشيف التاريخي (ERA5، محطات GHCN-Daily، فترة مخصصة، والوقائع عبر العصور) |
| **`Shift+E` / `E`** | راصد الزلازل والتسونامي / التنبيهات القاسية والخسوف |
| **`J` / `T` / `Q`** | مؤشرات الأنشطة / مخطط السفر / الأسئلة الذكية عبر Gemini |
| **`N` / `I` / `G`** | توقعات المجموعات (14 يومًا) / فروق التحديث والمعدل المناخي / التمثيل الصوتي |
| **`M` / `L` / `←` `→` / `R`** | تبديل النموذج / إدارة المناطق / التنقل بين المناطق / تحديث فوري |
| **`H` / `F1` / `Escape`** | مساعدة الطبقة / فتح دليل **`readme.html`** المترجم / إلغاء |

### طريقة التثبيت والتحديث التلقائي

1. حمّل أحدث ملف `globalWeatherModels-2.3.0.nvda-addon` من صفحة [إصدارات GitHub](https://github.com/drahmed-lexicon/globalWeatherModels/releases).
2. اضغط مرتين على الملف (أو من **قائمة NVDA ← أدوات ← إدارة الإضافات ← تثبيت…**) ووافق على التثبيت.
3. أعد تشغيل NVDA عند الطلب.
4. يمكنك التحقق من التحديثات في أي وقت من **إعدادات NVDA ← راصد نماذج الطقس العالمية ← النسخ الاحتياطي والتحديثات**، حيث يتم التحقق من بصمة SHA-256 لحزمة التحديث تلقائيًا قبل التثبيت.

### الترخيص والمصادر

- شيفرة الإضافة مرخّصة بموجب **رخصة جنو العمومية GPL v2.0 أو أحدث** (`LICENSE`).
- مصادر البيانات: Open-Meteo، وNOAA GHCN-Daily، وUSGS، وEMSC.
- تراخيص المقاطع الصوتية الخارجية: راجع ملف `THIRD_PARTY_NOTICES.md`.

</div>
