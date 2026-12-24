## AntigravityFlow v2.1.1

**Patch Release: Reliable Windows Microphone Enumeration, Quick Setup Mic Calibration, HostAPI Fallback & Windows 11 Privacy Recovery.**

---

### 🔧 Stability & Microphone Access Fixes in v2.1.1

- **Quick Setup & Settings Microphone List Sync (`ui/index.html`, `ui/main.js`, `daemon.py`)**:
  - Fixed Quick Setup Step 2 showing only `System Default Microphone (Auto)` when the 15-second device cache hit before syncing `#ob-mic-device`. Both `#cfg-mic-device` and `#ob-mic-device` now mirror each other in both directions and avoid caching failed/empty device scans.
  - Added daemon startup coordination (`ensureDaemonRunning()`) and a headless `audio-devices` CLI fallback inside Electron's `get-audio-input-devices` IPC handler so connected microphones load cleanly even during cold startup.
- **Clean Windows Microphone Enumeration (`daemon.py`)**:
  - Fixed `sounddevice._InputOutputPair` index extraction so `is_default` (`Windows Default`) accurately reflects the active Windows default input device instead of always evaluating `False`.
  - Prioritized standard Windows audio backends (`Windows WASAPI > Windows DirectSound > MME`), filtered virtual mapper placeholders and noisy raw `Windows WDM-KS` feedback/disconnected pins when active capture endpoints exist, and folded 31-character MME-truncated device names cleanly into their full WASAPI names.
- **Live Mic Test Calibration & Multi-Backend Opening Fallback (`daemon.py`, `ui/index.html`, `ui/main.js`)**:
  - Fixed `toggleMicTestCalibration()` checking `res.ok` instead of `res.success`, which previously caused working mic tests to report `Unable to start mic test.`.
  - Forwarded the currently selected microphone (`device`) from Quick Setup Step 2 and Settings directly into `start_mic_test()` so users can test a newly picked mic before saving, and unified `start_session()` and `start_mic_test()` on shared multi-backend (`WASAPI -> DirectSound -> MME`), sample-rate, and hardware-refresh fallback logic.
- **Windows 11 Microphone Privacy Detection & One-Click Recovery (`daemon.py`, `ui/index.html`, `ui/main.js`)**:
  - Added read-only Windows WinRT `AppCapability` (`microphone`) status telemetry and clear diagnostics when Windows desktop app consent blocks capture, plus a one-click **Open Windows Mic Privacy** button (`ms-settings:privacy-microphone`) in both Settings Audio and Quick Setup Step 2.

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-2.1.1-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.1.1/AntigravityFlow-Installer-2.1.1-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-2.1.1-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.1.1/AntigravityFlow-Setup-2.1.1-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-2.1.1-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.1.1/AntigravityFlow-Setup-2.1.1-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-2.1.1-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.1.1/AntigravityFlow-Setup-2.1.1-x32.exe)**: Windows 32-bit (x86 PCs)
