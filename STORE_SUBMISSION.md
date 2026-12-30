# NVDA Add-on Store Submission Guide — Global Weather Models (`v3.0.0`)

Ready-to-paste metadata for submitting **Global Weather Models** to the official [NVDA Add-on Datastore (`nvaccess/addon-datastore`)](https://github.com/nvaccess/addon-datastore):

## Submission Fields (Copy & Paste)

| Field | Value |
| :--- | :--- |
| **Add-on ID (`addonId`)** | `globalWeatherModels` |
| **Display Name (`displayName`)** | `Global Weather Models` |
| **Description (`description`)** | `Monitors worldwide weather forecasts, 7-day multi-model outlooks, broadcast bulletins with neural human announcers, directional stereo audio radar, earthquakes, global disasters, prayer/twilight & ISS tracking, and multi-century climate archives via Open-Meteo, NOAA, USGS, EMSC, NASA EONET, and GDACS.` |
| **Publisher (`publisher`)** | `drahmed-lexicon` |
| **Channel (`channel`)** | `stable` |
| **Add-on Version (`addonVersionName`)** | `3.0.0` |
| **Minimum NVDA Version (`minNVDAVersion`)** | `2024.1` |
| **Last Tested NVDA Version (`lastTestedVersion`)** | `2026.1` |
| **License (`license`)** | `GPL v2` |
| **License URL (`licenseURL`)** | `https://github.com/drahmed-lexicon/globalWeatherModels/blob/main/LICENSE` |
| **Source URL (`sourceURL`)** | `https://github.com/drahmed-lexicon/globalWeatherModels` |
| **Homepage (`homepage`)** | `https://github.com/drahmed-lexicon/globalWeatherModels` |
| **Download URL (`URL`)** | `https://github.com/drahmed-lexicon/globalWeatherModels/releases/download/v3.0.0/globalWeatherModels-3.0.0.nvda-addon` |
| **SHA-256 (`sha256`)** | `01c781a3ae16af24e7510ea83a787c87f52fcc9818b041fc43ebb6b0da8f0f62` |

## Store Compliance Checklist
- [x] Zero external runtime dependencies (Python stdlib + NVDA APIs only).
- [x] Lightweight base package (`< 2 MB`): heavy SFX & Background Music packs are distributed separately under GitHub Release `audio-packs-v1` and installed on demand inside `<NVDA configPath>/globalWeatherModels/audio_packs/` with mandatory SHA-256 & Zip-Slip verification.
- [x] Valid `manifest.ini` synced from `buildVars.py` with `docFileName = readme.html`.
- [x] Bilingual user guides included (`doc/ar/readme.html` and `doc/en/readme.html`).
- [x] Compiled gettext catalogs included (`locale/ar/LC_MESSAGES/nvda.mo` and `locale/en/LC_MESSAGES/nvda.mo`).
- [x] `LICENSE` (GPL v2.0 or later) and `THIRD_PARTY_NOTICES.md` bundled inside the archive.
- [x] Zero secrets, zero raw audio directories, zero `__pycache__`/`.pyc` files inside the archive.
