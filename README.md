# Global Weather Models (NVDA Add-on) | راصد نماذج الطقس العالمية

[![Version](https://img.shields.io/badge/version-3.2.0-blue.svg)](https://github.com/drahmed-lexicon/globalWeatherModels/releases)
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
- **Two-Host Radio Dialogue, On This Day (`Shift+Y`), First-Run Wizard, Quiet Hours (`Shift+Q`) & Global Languages (`es`/`fr`/`tr`):** Optional two-voice radio dialogue (Host + Meteorologist via Gemini AI or local fallback with pipelined playback and MP3 podcast export), ERA5 **On This Day** comparison (1, 10 & 50 years ago), 3-step keyboard-accessible **First-Run Setup Wizard** (shown once only for brand-new users), midnight-aware **Quiet Hours** with critical emergency and prayer overrides, plus Spanish (`es`), French (`fr`), and Turkish (`tr`) interface translations and `check_i18n.py` placeholder verification.
- **National & Regional Broadcast Weather Bulletin (`Shift+N`):** TV/radio-style country and world-region bulletins covering 13 detailed Arab countries (including 13-city / 5-subregion Egypt), 7 world regions (Middle East, North Africa, Arabian Gulf, Levant, Europe, East Asia, North America), and free-text resolution for any country on Earth—fetched in a single multi-coordinate Open-Meteo call with deterministic synoptic analysis, optional **Gemini AI** journalism, accessible HTML city table, human narrator + music playback, and MP3 podcast export.
- **Lightweight NVDA Add-on Store Package & Downloadable Audio Packs:** The base `.nvda-addon` package is now **under 1 MB** for instant downloads and Store compliance. High-fidelity SFX (23 clips) and Broadcast Music (10 tracks) are downloadable in one click from Settings with SHA-256 & Zip-Slip verification and stored persistently in `<NVDA configPath>/globalWeatherModels/audio_packs/` so they survive future updates.
- **Seamless Automatic Updates:** Background 24-hour GitHub Releases check (30s after startup, ignoring non-addon tags like `audio-packs-v1`), Skip This Version support, SHA-256 verification, direct `addonHandler.installAddonBundle` installation, and one-click NVDA restart.
- **City Climate Change Trends Across Decades (`Shift+C`):** Pure-Python ERA5 (1940–present) decade analyzer computing OLS linear warming rate (`°C/decade`), summer/winter shifts, extreme heat/cold days (`>=35°C`, `>=40°C`, `<=5°C`), precipitation % change, decade audio sonification, and permanent local caching.
- **Personal Scheduled Weather Podcast (`Shift+K`):** Generates daily or on-demand human-voice `.mp3` podcast episodes (with optional ffmpeg `-22 dB` background music mixing, configurable folder, auto-pruning of oldest episodes, and ready announcements).
- **Research CSV Data Exporter:** Exports Climate Trends, Model Comparison, 14-Day Ensemble, and Historical Extreme Records tables to `UTF-8 with BOM (utf-8-sig)` CSV files that open cleanly in Microsoft Excel with Arabic intact.
- **Model Accuracy Lab (`Shift+A`):** Logs daily forecast snapshots and verifies them against nearest-airport METAR and actuals to rank global NWP models by MAE and warm/cool Bias (with optional auto-selection after 5+ verified days).
- **Global Natural Disasters Monitor (`Shift+D`):** Real-time open cyclones, volcanoes, wildfires, and floods from **NASA EONET v3** and **GDACS RSS** with distance/bearing from your city and optional Red Alert notifications.
- **Prayer Times, Astronomical Twilight & Live ISS (`Shift+P` & `Y`):** Pure-Python offline five daily prayer times (Egyptian Survey, Umm al-Qura, MWL, ISNA; Standard/Hanafi Asr), Civil/Nautical/Astronomical twilight, and live **WhereTheISS** orbital tracking with country/ocean lookup.
- **NVDA Pro UX (`Shift+H`):** Customizable quick-speech templates (`{city}`, `{temp}`, `{wind}`, `{pressure}`, `{dust}`, etc.), compact **Braille display** mode, and parallel **Data Sources Health Diagnostics** with latency in ms.
- **Auto Precise Location & Live Airport METAR Ground Truth:** Hybrid two-tier auto-location (**Windows Location** down to neighborhood precision + BigDataCloud reverse geocoding, with transparent **HTTPS IP** fallback) and live **AviationWeather.gov METAR** station comparison against the active global NWP model.
- **Smart Best-Time Finder:** Scans the next 24–48 hours to recommend the optimal 2–3 hour windows (plus non-overlapping runner-up) for outdoor walking/sports and road travel.
- **Space Weather, Bright Planets & Meteor Showers:** Live **NOAA SWPC** geomagnetic Kp-index and G/S/R storm scales (with optional `Kp >= 5 / G2+` alerts), tonight's visible bright planets (Venus, Mars, Jupiter, Saturn), and upcoming major annual meteor showers with Moon interference assessment.
- **Seismic Swarms, PAGER & 14-Day River Flood Monitor:** Automatic detection of seismic swarms (`>= 4` earthquakes in 24h within 50 km), USGS PAGER impact levels, and 14-day **Open-Meteo GloFAS** river discharge and flood alerts.
- **Astronomy & Sky Events:** Live Moon distance, perigee/apogee status, approximate Hijri dates, lunar phases, bright planets, meteor showers, NOAA space weather, and 48-hour solar/lunar eclipse alerts.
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
| **`Shift+N`** | **National & Regional Broadcast Weather Bulletin** (Country / World Region, AI + Narrator + MP3) |
| **`Shift+Y` / `Shift+Q`** | **On This Day (1, 10 & 50 Years Ago)** / **Toggle Quiet Hours (Do Not Disturb)** |
| **`V` / `Shift+V`** | Listen to broadcast bulletin / current weather with human narrator & music |
| **`P` / `X`** | Pause/resume narrator & music / Stop all audio immediately |
| **`A` / `O`** | Air Quality & Dust / Marine Waves & Tides |
| **`Y`** | Astronomy, Moon distance, Hijri date & Eclipses |
| **`U`** | Historical Weather Archive (ERA5, Pre-1940 GHCN-Daily, Custom Period & Chronicles) |
| **`Shift+C` / `Shift+K`** | **City Climate Trends (1940–Present)** / **Generate Weather Podcast (MP3)** |
| **`Shift+A` / `Shift+D`** | **Model Accuracy Lab** (MAE/Bias leaderboard) / **Global Disasters** (NASA EONET + GDACS) |
| **`Shift+P` / `Shift+H`** | **Prayer Times, Twilight & Live ISS** / **Data Sources Health Diagnostics** |
| **`Shift+L` / `Shift+M`** | Auto-detect precise location / Live nearest airport **METAR** verification |
| **`Shift+B` / `Shift+O`** | **Best Time** for outdoor & travel / **River Flood Monitor** (GloFAS 14-day) |
| **`Shift+E` / `E`** | Earthquake & Tsunami Monitor (with Swarms & PAGER) / Severe, Space & Eclipse Alerts |
| **`J` / `T` / `Q`** | Activity Indexes / Travel Planner / Gemini AI Weather Q&A |
| **`N` / `I` / `G`** | 14-day Ensembles / Run Diffs & Climate Normals / Audio Sonification |
| **`M` / `L` / `←` `→` / `R`** | Cycle model / Manage locations / Switch location / Force refresh |
| **`H` / `F1` / `Escape`** | Layer help / Open localized **`readme.html`** guide / Cancel |

### Installation & Updates

1. Download the latest `globalWeatherModels-3.2.0.nvda-addon` package from [GitHub Releases](https://github.com/drahmed-lexicon/globalWeatherModels/releases).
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
- **الحوار الإذاعي الثنائي، «في مثل هذا اليوم» (`Shift+Y`)، معالج أول تشغيل، ساعات الهدوء (`Shift+Q`)، والتوسع اللغوي (`es`/`fr`/`tr`):** تحويل النشرات والبودكاست اختياريًا إلى حوار إذاعي بين صوتين (مقدّم + خبير أرصاد)، مقارنة طقس اليوم بمثله قبل 1 و10 و50 عامًا عبر ERA5، معالج إعداد ترحيبي من 3 خطوات للمستخدمين الجدد فقط، ساعات هدوء تدعم منتصف الليل مع استثناء الطوارئ القصوى ومواقيت الصلاة، وإضافة الواجهة بالإسبانية والفرنسية والتركية مع أداة التدقيق `check_i18n.py`.
- **النشرة الجوية الوطنية والإقليمية الشاملة (`Shift+N`):** نشرة إخبارية تلفزيونية وإذاعية شاملة لـ 13 دولة عربية بتغطية داخلية مفصلة (منها مصر بـ 13 مدينة و5 أقاليم جغرافية)، و7 أقاليم عالمية (الشرق الأوسط، شمال أفريقيا، الخليج العربي، بلاد الشام، أوروبا، شرق آسيا، أمريكا الشمالية)، بالإضافة إلى دعم كتابة اسم أي دولة في العالم — عبر طلب واحد متعدد الإحداثيات مع تحليل سينوبتيكي للضغط والتحذيرات، وصياغة اختيارية بـ **Gemini AI**، وجدول مدن متاح بالكامل، والاستماع بصوت المذيع والموسيقى أو الحفظ كبودكاست MP3.
- **حزمة خفيفة جاهزة لمتجر NVDA وحزم صوتية قابلة للتنزيل بضغطة زر:** تم تصغير حجم ملف `.nvda-addon` الأساسي إلى **أقل من 1 ميجابايت**! ويمكن تنزيل حزمة المؤثرات الصوتية (23 صوتًا) وحزمة الموسيقى الخلفية (10 مقطوعات) بضغطة زر من الإعدادات مع التحقق من بصمة `SHA-256` وحفظها في مجلد دائم لا يُمسح عند تحديث الإضافة.
- **تحديث تلقائي سلس داخل NVDA:** فحص خلفي كل 24 ساعة بعد 30 ثانية من بدء التشغيل مع تجاهل وسوم الصوتيات، وخيار «تخطي هذا الإصدار»، وتثبيت فوري عبر `addonHandler.installAddonBundle` وطلب إعادة تشغيل NVDA.
- **محلل التغير المناخي لمدينتك عبر العقود (`Shift+C`):** تحليل محلي بلغة Python الصافية لبيانات ERA5 منذ 1940 يحسب معدل الاحترار الخطي (`°C/عقد`) ومتوسطات الصيف والشتاء والأيام المتطرفة (`>=35°` و`>=40°` و`<=5°`) وتغير الأمطار مع تمثيل صوتي لمنحنى العقود وتخزين مؤقت دائم.
- **البودكاست الجوي الشخصي المجدول (`Shift+K`):** يولّد يوميًا أو فوريًا حلقة بودكاست جوي بالصوت البشري بصيغة `MP3` (مع مزج اختياري للموسيقى الخلفية عبر `ffmpeg`، ومجلد حفظ مخصص، وحذف تلقائي للحلقات الأقدم).
- **تصدير الجداول البحثية إلى CSV:** تصدير جداول التغير المناخي ومقارنة النماذج والمجموعات والأرشيف التاريخي بترميز `UTF-8 with BOM` لفتح العربية بسلاسة في Microsoft Excel.
- **مختبر دقة النماذج (`Shift+A`):** يسجّل توقعات الغد يوميًا ويقارنها بالرصد الفعلي من أقرب مطار (`METAR`) لترتيب النماذج حسب متوسط الخطأ `MAE` والانحياز (`Bias`) مع خيار اختيار الأدق تلقائيًا بعد 5 أيام تحقق.
- **راصد الكوارث الطبيعية العالمية (`Shift+D`):** متابعة الأعاصير والبراكين وحرائق الغابات والفيضانات النشطة من **NASA EONET v3** و**GDACS RSS** مع حساب البُعد والاتجاه وتنبيهات الإنذار الأحمر الاختيارية.
- **مواقيت الصلاة والشفق الفلكي ومحطة الفضاء (`Shift+P` و`Y`):** حساب محلي دون إنترنت للصلوات الخمس (الهيئة المصرية، أم القرى، رابطة العالم الإسلامي، ISNA؛ العصر الشافعي/الحنفي) وأوقات الشفق المدني والبحري والفلكي، مع الموقع الحي لمحطة الفضاء الدولية (`WhereTheISS`).
- **تجربة NVDA الاحترافية (`Shift+H`):** قوالب نطق مخصصة، ووضع سطر **برايل** المختصر، ونافذة **فحص صحة المصادر** بالتوازي مع زمن الاستجابة بالملي ثانية.
- **تحديد الموقع الدقيق تلقائيًا ورصد المطارات الفعلي (METAR):** نظام هجين من طبقتين (**خدمة موقع ويندوز** حتى مستوى الحي + تسمية عكسية عبر BigDataCloud، مع تراجع آمن وشفاف عبر **IP**)، ومقارنة حية لبيانات أقرب مطار من **AviationWeather.gov** بتوقعات النموذج العالمي النشط.
- **مقتَرِح أفضل وقت للخروج والسفر:** يفحص الساعات الـ 24–48 القادمة ليقترح أفضل نافذة زمنية (2–3 ساعات) مع خيار بديل للمشي والرياضة الخارجية والسفر البري.
- **طقس الفضاء والكواكب اللامعة وزخات الشهب:** متابعة العواصف المغناطيسية (`Kp` ومقاييس `G/S/R`) من **NOAA SWPC** (مع تنبيهات اختيارية عند `Kp >= 5 / G2+`)، والكواكب المرئية الليلة (الزهرة، المريخ، المشتري، زحل)، وزخة الشهب القادمة وتأثير القمر.
- **الأسراب الزلزالية وPAGER وراصد فيضانات الأنهار:** كشف تلقائي للأسراب الزلزالية (`4` هزات فأكثر خلال 24 ساعة ضمن 50 كم)، ومستوى أثر `USGS PAGER`، وراصد تصريف الأنهار والفيضانات لـ 14 يومًا عبر **Open-Meteo GloFAS**.
- **الرصد الفلكي:** المسافة الحية للقمر (الحضيض/الأوج)، التاريخ الهجري التقريبي، أطوار القمر، الكواكب اللامعة، زخات الشهب، طقس الفضاء، وتنبيهات الخسوف والكسوف خلال 48 ساعة.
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
| **`Shift+N`** | **النشرة الجوية الوطنية والإقليمية الشاملة** (دولة أو إقليم — نص، مذيع وموسيقى، أو بودكاست MP3) |
| **`Shift+Y` / `Shift+Q`** | **في مثل هذا اليوم (قبل 1 و10 و50 عامًا)** / **تفعيل أو تعطيل ساعات الهدوء** |
| **`V` / `Shift+V`** | الاستماع للنشرة أو الطقس الحالي بصوت المذيع البشري والموسيقى |
| **`P` / `X`** | إيقاف مؤقت/استئناف المذيع والموسيقى / إيقاف كل الأصوات فورًا |
| **`A` / `O`** | جودة الهواء والغبار / النشرة البحرية والأمواج والمد والجزر |
| **`Y`** | الرصد الفلكي وبُعد القمر والتاريخ الهجري والخسوف والكسوف |
| **`U`** | الأرشيف التاريخي (ERA5، محطات GHCN-Daily، فترة مخصصة، والوقائع عبر العصور) |
| **`Shift+C` / `Shift+K`** | **محلل التغير المناخي عبر العقود** / **توليد البودكاست الجوي الشخصي (MP3)** |
| **`Shift+A` / `Shift+D`** | **مختبر دقة النماذج** (MAE/Bias) / **راصد الكوارث العالمية** (NASA EONET + GDACS) |
| **`Shift+P` / `Shift+H`** | **مواقيت الصلاة والشفق ومحطة الفضاء** / **فحص صحة المصادر** |
| **`Shift+L` / `Shift+M`** | تحديد موقعي الدقيق تلقائيًا / الرصد الحي لأقرب مطار (**METAR**) |
| **`Shift+B` / `Shift+O`** | **أفضل وقت** للخروج والسفر / **راصد تصريف الأنهار والفيضانات** (GloFAS) |
| **`Shift+E` / `E`** | راصد الزلازل والأسراب والتسونامي / التنبيهات القاسية وطقس الفضاء والخسوف |
| **`J` / `T` / `Q`** | مؤشرات الأنشطة / مخطط السفر / الأسئلة الذكية عبر Gemini |
| **`N` / `I` / `G`** | توقعات المجموعات (14 يومًا) / فروق التحديث والمعدل المناخي / التمثيل الصوتي |
| **`M` / `L` / `←` `→` / `R`** | تبديل النموذج / إدارة المناطق / التنقل بين المناطق / تحديث فوري |
| **`H` / `F1` / `Escape`** | مساعدة الطبقة / فتح دليل **`readme.html`** المترجم / إلغاء |

### طريقة التثبيت والتحديث التلقائي

1. حمّل أحدث ملف `globalWeatherModels-3.2.0.nvda-addon` من صفحة [إصدارات GitHub](https://github.com/drahmed-lexicon/globalWeatherModels/releases).
2. اضغط مرتين على الملف (أو من **قائمة NVDA ← أدوات ← إدارة الإضافات ← تثبيت…**) ووافق على التثبيت.
3. أعد تشغيل NVDA عند الطلب.
4. يمكنك التحقق من التحديثات في أي وقت من **إعدادات NVDA ← راصد نماذج الطقس العالمية ← النسخ الاحتياطي والتحديثات**، حيث يتم التحقق من بصمة SHA-256 لحزمة التحديث تلقائيًا قبل التثبيت.

### الترخيص والمصادر

- شيفرة الإضافة مرخّصة بموجب **رخصة جنو العمومية GPL v2.0 أو أحدث** (`LICENSE`).
- مصادر البيانات: Open-Meteo، وNOAA GHCN-Daily، وUSGS، وEMSC.
- تراخيص المقاطع الصوتية الخارجية: راجع ملف `THIRD_PARTY_NOTICES.md`.

</div>
