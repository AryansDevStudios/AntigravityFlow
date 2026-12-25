## AntigravityFlow v2.2.1

**Hotfix & Stability Release: Zero-Drop Long Dictation Streaming, Unified Login Auth Protection, Toggle Hotkey Recovery, Word-Boundary Live Captions & Upgraded Antigravity API Catalog.**

---

### 🔧 Stability, Streaming & Bug Fixes in v2.2.1

- **Fixed Mid-Dictation Stream Cutoffs & Auth Reset Crash (`daemon.py`)**:
  - Resolved `ValueError: unknown url type: '/StreamAudioTranscription'` crashes in `connect_and_listen()` caused when background `/status` polling ran `reconcile_auth_state()` against legacy `state.vscdb` entries while Antigravity Desktop Hub was signed in via Unified Login (`_connected_is_hub`), wiping `self.base_url` and `self.port` mid-recording.
  - Snapshotted immutable per-session server connection details (`_session_port`, `_session_csrf`, `_session_headers`, `_session_base_url`) inside `start_session()`, moved `urllib.request.Request()` inside the guarded `try` block, and skipped destructive connection resets while `is_recording` is active.
  - Switched live `StreamAudioTranscription` requests to `"continuous": true` with `"silenceDurationMs": 10000` and a `25.0s` socket read timeout (matching Antigravity Hub), added explicit `goAway` handling, atomically cleared stale `session_id` during rollover without dropping buffered chunks, and improved `needs_recovery` voice-vs-ASR gap detection so `batch_transcriber` reliably recovers any missed tail segments.
- **Unstuck Toggle Hotkeys & Improved Live Pill Captions (`daemon.py`, `pill.py`)**:
  - Added Win32 `GetAsyncKeyState` synchronization for `toggle_active_press` and `ai_toggle_active_press` inside `HotkeyManager.handle_event()` so a missed `WM_KEYUP` event no longer leaves Hands-Free Toggle hotkeys stuck active.
  - Widened Floating Pill live captions up to `260` characters (`3` compact lines) with word-boundary trimming (`set_live_text()`, `_wrap_caption_lines()`) so the beginning of ongoing dictation stays legible without mid-word truncation.
- **Upgraded Antigravity API & Voice Transport Catalog (`tools/dump_api_catalog.py`, `docs/API_CATALOG.md`)**:
  - Replaced binary regex string scanning with direct protobuf `FileDescriptorProto` table extraction anchored on `0x0A` descriptor headers, cleanly cataloging `38` services (`1,123` RPCs) alongside verified Antigravity Desktop runtime notes for `/voice/health`, `/voice/ws` (`jetski-voice-proto`), and externally stubbed `StartNarration`.
- **Regression Coverage (`tests/run_all_checks.py`)**:
  - Added `test_streaming_stability_auth_and_caption_trimming()` covering Unified Login Hub auth preservation during active recording, word-boundary live caption trimming, and toggle hotkey latch recovery.

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-2.2.1-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.2.1/AntigravityFlow-Installer-2.2.1-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-2.2.1-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.2.1/AntigravityFlow-Setup-2.2.1-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-2.2.1-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.2.1/AntigravityFlow-Setup-2.2.1-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-2.2.1-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.2.1/AntigravityFlow-Setup-2.2.1-x32.exe)**: Windows 32-bit (x86 PCs)
