## AntigravityFlow v3.0.0

**Major Release: Native Full-Duplex Antigravity LiveTalk (`Win+Alt+L`), Zero-Latency Stdio MCP Desktop Automation (`antigravityflow_desktop`), Single-Pass UIA Control & Production UI Hardening.**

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

### 🛡️ Production Hardening & UX Bug Fixes in v3.0.0

- **Selectable & Copyable Text Everywhere ([`ui/assistant.html`](ui/assistant.html), [`ui/livetalk.html`](ui/livetalk.html), [`ui/index.html`](ui/index.html), [`ui/main.js`](ui/main.js))**:
  - Enabled text selection across all Floating AI responses, Thinking traces, tool step outputs, Dashboard AI Chat bubbles, Dictation rows, and LiveTalk captions/background steps.
  - Added a native right-click **Copy / Cut / Paste / Select All** context menu across all Electron windows plus quick **Copy Transcript** and **Copy Written Response** buttons in LiveTalk (`#btn-lt-copy-transcript`, `#btn-lt-copy-details`).
- **Closeable Framed Artifact & Created File Viewer ([`ui/artifact-preview.html`](ui/artifact-preview.html), [`ui/main.js`](ui/main.js), [`ui/preload.js`](ui/preload.js))**:
  - Fixed clicking created files or `file://` artifacts navigating and trapping frameless floating windows at full scale without a close button.
  - Added strict per-window `will-navigate` origin containment and routed local text, Markdown, code, and image artifacts to a standalone native-framed **Artifact Viewer Window** (`Close [X]`, `Esc`, `Copy All`, Rendered/Source toggle, `Show in Folder`, selectable text, and script execution blocks). Added a top-right `[X]` close button on the floating AI image lightbox (`#btn-close-image-modal-top`).
- **Disabled Debug Panel / DevTools in Production ([`ui/main.js`](ui/main.js))**:
  - Cleared the default Electron application menu (`Menu.setApplicationMenu(null)`), set `devTools: false` across all browser windows (including Camera Probe and Artifact Viewer), and blocked `F12`, `Ctrl+Shift+I`, `Ctrl+Shift+J`, `Ctrl+Shift+C`, and accidental reloads unless `ANTIGRAVITYFLOW_ALLOW_DEVTOOLS=1` is explicitly enabled for local development.
- **LiveTalk Written Details Markdown Fix ([`ui/livetalk.html`](ui/livetalk.html))**:
  - Fixed the `window.AFMarkdown` typo to `window.AGMarkdown` so LiveTalk's expandable written Cascade response renders Markdown, tables, code formatting, and clickable artifact/web links cleanly.
- **Faster LiveTalk Startup & Watcher Responsiveness ([`livetalk_service.py`](livetalk_service.py), [`daemon.py`](daemon.py))**:
  - Pre-warmed LiveTalk workspace sync and MCP registration on daemon boot, parallelized `/voice/health` endpoint discovery, tightened Win32 focus/click delays, and switched `_cascade_step_watcher()` to adaptive polling (`0.22s` when running/waiting).

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, stdio MCP desktop engine, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-3.0.0-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.0.0/AntigravityFlow-Installer-3.0.0-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-3.0.0-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.0.0/AntigravityFlow-Setup-3.0.0-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-3.0.0-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.0.0/AntigravityFlow-Setup-3.0.0-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-3.0.0-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.0.0/AntigravityFlow-Setup-3.0.0-x32.exe)**: Windows 32-bit (x86 PCs)
