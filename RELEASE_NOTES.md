## AntigravityFlow v3.0.1

**Major Release: Native Full-Duplex Antigravity LiveTalk (`Win+Alt+L`), Zero-Latency Stdio MCP Desktop Automation (`antigravityflow_desktop`), Single-Pass UIA Control & Installer/Daemon Upgrade Hardening (Supersedes removed `v3.0.0`).**

---

### ✨ Highlights & Major New Capabilities

- **🎙️ Native Full-Duplex Antigravity LiveTalk (`Win + Alt + L`, [`livetalk_service.py`](livetalk_service.py), [`ui/livetalk.html`](ui/livetalk.html), [`ui/livetalk_ws.js`](ui/livetalk_ws.js))**:
  - Connects directly to Google Antigravity's native local `/voice/ws` binary protobuf relay (`jetski-voice-proto`) with browser WebAudio Acoustic Echo Cancellation (`16 kHz` mic PCM upstream / `24 kHz` stereo-smooth native Talker PCM downstream) and instant `clear_audio` barge-in.
  - Features 10 native voice personas (`Fola`, `Arlo`, `Cleo`, `Finn`, `Gero`, `Lora`, `Neno`, `Olin`, `Tari`, `Zephyr`), adjustable playback speed (`0.75x`–`2x`), Cascade permission presets (`Turbo`, `Auto`, `Default`, `Review`), **Live Background Thinking & Execution Peek**, word-by-word synchronized live captions, custom **Vocabulary ASR phonetic hints**, collapsible written Cascade Markdown responses, and inline action approval cards.

- **⚡ Zero-Latency Stdio MCP Desktop Server (`antigravityflow_desktop`, [`mcp_desktop.py`](mcp_desktop.py), [`desktop_control.py`](desktop_control.py))**:
  - Built-in lightweight stdio MCP server (`daemon.py --mcp-desktop`, automatically merged into Antigravity `mcp_config.json` without overwriting existing servers and live-refreshed via `RefreshMcpServers`) delivering **inline JPEG screenshots (`ImageContent`)** so Cascade sees the desktop cleanly without separate `view_file` turns or cold `powershell.exe` boots.
  - **Zero-Screenshot Single-Pass UIA Control**: `desktop_click` resolves target HWNDs in `<2ms` (`ControlFromHandle`), collects interactive and fallback text elements in a single bounded BFS pass, focuses target apps (`AllowSetForegroundWindow` + UWP child handling), and clicks buttons, browser tabs (`TabItem`), contacts, or fields in one step.
  - **1-Turn Compound Automation & Zero-Copy Cropped Vision**: `desktop_click(text=..., press_enter=True)` and `desktop_type(target_name=...)` execute click + Unicode paste + Enter + verification in a single round-trip; `desktop_inspect(..., window_only=True)` uses a zero-copy in-memory PIL/BytesIO pipeline and optional target-window cropping with accurate global `0..1000` cyan grid + Set-of-Mark coordinates.
  - Includes detached app launching (`desktop_launch`), targeted `WM_CLOSE` window closing, OS media controls, WebRTC non-black webcam probing (`desktop_camera`), self-foreground paste guards, blind `Alt+F4` blocking, and the upgraded `flow.ps1` CLI fallback (with PowerShell 5.1 raw JSON array serialization fixes).

---

### 🛡️ Stability, Security & UX Fixes (Including `v3.0.1` Hotfixes)

- **Upgrade Lock Elimination & Stale Daemon Auto-Recycle ([`ui/installer.nsh`](ui/installer.nsh), [`ui/updater.js`](ui/updater.js), [`ui/main.js`](ui/main.js), [`daemon.py`](daemon.py))**:
  - Fixed a race condition during upgrades where terminating `AntigravityFlowDaemon.exe` before closing `AntigravityFlow.exe` allowed Electron's 10s daemon supervisor to respawn the old daemon while NSIS extracted files over `_internal` / PyInstaller archives — which caused `Error -3 while decompressing data: incorrect header check`, HTTP connection drops on `/livetalk/status` and `/tts/voices`, and broken Pill/Dictation sessions after updating.
  - Added `!macro customCheckAppRunning` (UI-first shutdown before daemon teardown) in NSIS, re-ordered `Stop-AppLocks` in the silent updater, exposed non-PII `exe_sig` on `/health` for automatic stale-daemon detection & restart (`restartStaleDaemonIfNeeded`), added HTTP 500 error trapping in `do_GET`, fixed `discover_server(auto_start=True)` in `livetalk_service.py`, and fixed saved `pill_custom_x`/`pill_custom_y` position restoration in `pill.py`.
- **Selectable & Copyable Text Everywhere ([`ui/assistant.html`](ui/assistant.html), [`ui/livetalk.html`](ui/livetalk.html), [`ui/index.html`](ui/index.html), [`ui/main.js`](ui/main.js))**:
  - Enabled text selection across all Floating AI responses, Thinking traces, tool step outputs, Dashboard AI Chat bubbles, Dictation rows, and LiveTalk captions/steps, plus a native right-click **Copy / Cut / Paste / Select All** context menu and LiveTalk **Copy Transcript** / **Copy Written Response** buttons.
- **Closeable Framed Artifact & Created File Viewer ([`ui/artifact-preview.html`](ui/artifact-preview.html), [`ui/main.js`](ui/main.js), [`ui/preload.js`](ui/preload.js))**:
  - Routed clicked local files, code, Markdown, and images to a standalone native-framed **Artifact Viewer Window** (`Close [X]`, `Esc`, `Copy All`, Rendered/Source toggle, `Show in Folder`) and added `[X]` close controls to `#image-preview-modal`.
- **Disabled Debug Panel / DevTools in Production ([`ui/main.js`](ui/main.js))**:
  - Cleared the default Electron application menu (`Menu.setApplicationMenu(null)`), set `devTools: false` across all windows, and blocked `F12` / `Ctrl+Shift+I/J/C` / reloads unless `ANTIGRAVITYFLOW_ALLOW_DEVTOOLS=1` is set.
- **LiveTalk Written Details Markdown & Packaging Fixes ([`ui/livetalk.html`](ui/livetalk.html), [`requirements.txt`](requirements.txt), [`build_daemon.spec`](build_daemon.spec))**:
  - Fixed `window.AFMarkdown` -> `window.AGMarkdown` in LiveTalk's Cascade details drawer and bundled `websocket-client` explicitly for clean PyInstaller daemon builds.

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, stdio MCP desktop engine, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-3.0.1-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.0.1/AntigravityFlow-Installer-3.0.1-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-3.0.1-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.0.1/AntigravityFlow-Setup-3.0.1-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-3.0.1-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.0.1/AntigravityFlow-Setup-3.0.1-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-3.0.1-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.0.1/AntigravityFlow-Setup-3.0.1-x32.exe)**: Windows 32-bit (x86 PCs)
