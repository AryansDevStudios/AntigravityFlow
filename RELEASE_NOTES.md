## AntigravityFlow v2.2.0

**Major Feature Release: Default Hinglish / Devanagari / English Translation for Hindi Speech, Built-In Dashboard AI Chat, Draggable Live-Caption Equalizer Pill, Instant Hybrid TTS, Unlimited Vault Retention & Accessibility Polish.**

---

### ✨ Highlights & New Features in v2.2.0

- **🗣️ Hindi Speech Output Modes — Hinglish Default, Devanagari & English Translation (`prompts.py`, `formatter.py`, `llm_refiner.py`, `daemon.py`, `retranscribe.py`)**:
  - When speaking Hindi, Google Antigravity listens in Devanagari and AntigravityFlow now automatically outputs casual conversational **Hinglish** by default (`dictation_hindi_mode: "hinglish"`), while preserving English terms and technical vocabulary cleanly.
  - Switch anytime between **Hinglish (Default)**, **Devanagari Script (देवनागरी)**, and **Translate to English** across **Dictation & Voice Studio**, **AI Policy**, **Quick Setup Step 4**, and the **Floating AI Panel**, backed by a deterministic offline Devanagari-to-Hinglish transliterator fallback (`transliterate_devanagari_to_hinglish()`).
- **💬 Full In-App AI Chat Workspace & Decluttered Floating Panel (`ui/index.html`, `ui/assistant.html`)**:
  - Added a persistent **AI Chat & Conversations** tab directly inside the main Dashboard, synced with the floating AI panel's SQLite threads.
  - Simplified the floating AI composer (`Ctrl+V` clipboard image paste, voice dictation button next to Send, automatic web search, dynamic per-model thinking effort levels, and dynamic Gemini Flash Lite default model selection).
- **🎙️ Dictation & Voice Studio + Instant Hybrid TTS (`edge_tts_service.py`, `offline_fallback.py`, `ui/index.html`, `ui/assistant.html`)**:
  - Removed artificial token-streaming UI delays so AI answers render immediately, paired with Microsoft Edge Neural character voices and an instant (~30ms) on-device Windows `System.Speech` SAPI option + fallback with automatic playback previews on selection.
- **✨ Draggable Auto-Orient Indicator Pill & Subtle Live Caption (`pill.py`, `daemon.py`)**:
  - Drag the floating equalizer indicator anywhere along screen edges with automatic horizontal/vertical re-orientation and an optional subtle translucent real-time transcription caption beside the bar.
- **♾️ Unlimited Dictation History, Retention Rules & 8-Step Quick Setup (`db.py`, `ui/index.html`)**:
  - Removed the 500-item history cap cleanly, added chronological date dividers, introduced **History & Storage** age/count pruning controls and on-device encrypted vault usage metrics, added **Quiet / Standard / Noisy Room** mic noise presets, clarified DPAPI SQLite Text Vault behavior, set command timeout to unlimited (`0` default), added monitor-aware `720p`-default screenshot resolution presets, and expanded First-Launch onboarding to 8 fast guided steps.
- **🎨 In-App Toasts, Text Scale & Keyboard/ARIA Polish (`ui/index.html`, `ui/assistant.html`)**:
  - Replaced native `alert()` / `confirm()` popups with translucent toasts and themed confirmation dialogs, added instant `Saved` / copy checkmark / `150ms` row deletion transitions, floating `↓ Latest` scroll buttons, 3-level Dashboard Text Scale (`Ctrl` + `+`/`-`/`0`), `@media (prefers-reduced-motion: reduce)`, consistent `:focus-visible` focus rings, keyboard shortcuts (`Esc`, `Ctrl+F`, `Ctrl+1..8`), and ARIA tablist/live-region support.

### 🔧 Stability, Security & UI Fixes

- **Startup, Auth & Deletion Polish (`ui/main.js`, `daemon.py`)**: Implemented daemon-first instant startup handling, eliminated false Google Antigravity sign-out alerts on transient connection glitches, added 1-click Antigravity desktop launch from auth notices, enabled instant 1-click dictation deletion, fixed corner shadow and caption overlap glitches on transparent overlays, unified `AryansDevStudios` About branding, and resolved `Tcl_AsyncDelete` multi-threaded Tkinter cleanup in `tests/run_all_checks.py`.

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-2.2.0-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.2.0/AntigravityFlow-Installer-2.2.0-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-2.2.0-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.2.0/AntigravityFlow-Setup-2.2.0-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-2.2.0-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.2.0/AntigravityFlow-Setup-2.2.0-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-2.2.0-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.2.0/AntigravityFlow-Setup-2.2.0-x32.exe)**: Windows 32-bit (x86 PCs)
