## AntigravityFlow v2.3.0

**Polish, Post-Dictation Cleanup, Pill Bar Controls & Reliable One-Click Updates: Always-On Deterministic Transcript Cleanup (AI On & Off), Pixel-Accurate Floating Pill Sizing, Organized Pill Bar Settings, Full AI Header Dragging & Lock-Free Silent Updater.**

---

### ✨ Highlights & New Features in v2.3.0

- **Organized Pill Bar & Windows Settings (`ui/index.html`, `ui/assistant.html`)**:
  - Added a dedicated **Pill Bar & Windows** sub-tab (`Settings -> Pill Bar & Windows`) containing full Floating Pill Bar sizing, opacity, blur, accent, live transcript width, **Reset Pill Position**, and AI Floating Window customization controls.
  - Added a **Floating Pill Bar** summary and shortcut card directly inside **Dictation Studio**, renamed the floating panel's `Indicator` drawer tab to **Pill Bar** with live transcript width & position reset controls, organized **System & Backup**, and unified scattered multi-color UI accents into a calm, cohesive professional palette.
- **Full-Width AI Panel Header Dragging (`ui/assistant.html`)**:
  - Extended window dragging (`-webkit-app-region: drag`) across the entire top header bar (including the empty center region) while keeping header buttons interactive cleanly via `no-drag`.

### 🔧 Stability, Post-Dictation Cleanup & Updater Fixes

- **Always-On Pre-AI & AI-Off Deterministic Cleanup (`llm_refiner.py`, `formatter.py`, `daemon.py`, `retranscribe.py`)**:
  - Enabled deterministic `formatter.cleanup_transcript()` directly inside `process_dictation_output()` so spoken hesitation fillers (`um`, `uh`, `er`), stutters, repeated short words, ASR pause/punctuation glitches, and spoken units/currencies are always cleaned automatically when **AI Enhancement is OFF** and cleaned **before** feeding the transcript into `polish_with_gemini()` when **AI Enhancement is ON** (while bypassing deterministic rewriting for verbatim expanded Speech Macros).
  - Hardened `clean_punctuation_and_flow()` so IPs (`127.0.0.1`), times (`12:30`), versions (`v2.3.0`), filenames (`main.py`), formatted numbers (`1,000`), and CamelCase names (`TypeScript`, `JavaScript`, `GitHub`) stay untouched.
- **Floating Pill Text-Fit & Geometry Resync (`pill.py`)**:
  - Replaced approximate character-count pill sizing with actual PIL `textbbox` font-metric width measurement (`_get_label_font_px`, `_measure_text_unscaled`, `_fit_label_for_max_width`, `_horiz_label_layout_metrics`, `_compute_dimensions`) and enforced immediate geometry resync across `set_session_type()` and `set_state()` so `Working...` and status text never clip on either compact or standard pills.
- **One-Click Silent In-App Update Installation (`ui/updater.js`, `ui/installer.nsh`)**:
  - Resolved NSIS `/S` silent update failures where **Restart & Install Update** locked `$INSTDIR` or forced manual setup clicks by running the detached PowerShell helper from `updatesDir` with `Set-Location $env:TEMP`, adding `Stop-AppLocks` + NSIS `!macro customInit` termination of `AntigravityFlowDaemon.exe`, passing `-WorkingDirectory $env:TEMP` with `apply_update.log` diagnostics, and adding a clean retry path.
- **Regression Coverage (`tests/run_all_checks.py`, `tools/verify_index_html.py`)**:
  - Added `test_pill_text_fit_and_silent_updater()` and `test_pre_polish_and_no_ai_deterministic_cleanup()`, plus updated HTML/DOM structural verification.

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-2.3.0-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.0/AntigravityFlow-Installer-2.3.0-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-2.3.0-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.0/AntigravityFlow-Setup-2.3.0-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-2.3.0-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.0/AntigravityFlow-Setup-2.3.0-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-2.3.0-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.0/AntigravityFlow-Setup-2.3.0-x32.exe)**: Windows 32-bit (x86 PCs)
