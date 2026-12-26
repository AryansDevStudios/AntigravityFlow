## AntigravityFlow v3.1.2

**Fail-Proof & Ultra-Fast LiveTalk Desktop Engine: Crash-Free MCP Stdio, Non-Blocking Two-Phase C++ `CUIAutomation8` Scanning, Ghost/Tab-Focus Fixes, Flash Lite Default Routing & 1-Turn Recovery.**

---

### 🛡️ Stability, Crash-Proofing & Focus Fixes

- **Crash-Proof `antigravityflow_desktop` MCP Server & Clean Bridge HTTP ([`mcp_desktop.py`](mcp_desktop.py), [`daemon.py`](daemon.py), [`ui/main.js`](ui/main.js))**:
  - Hardened `serve_stdio()`, `handle_rpc_request()`, and `_exec_tool()` with safe numeric coercion (`_safe_int`/`_safe_float`), full exception isolation, and UTF-8 surrogate scrubbing so malformed LLM arguments or Win32 titles never crash the MCP process (`exit status 1`).
  - Eliminated stale keep-alive socket timeouts (`ConnectionAbortedError: WinError 10053` and sticky `5s` timeouts) by using per-call `Connection: close` loopback requests paired with explicit `Content-Length` + broken-pipe-safe responses in `DaemonControlHandler._send_json()`.
  - Added `%APPDATA%\AntigravityFlow\daemon.pid` lifecycle isolation in `daemon.py` and `ui/main.js` so restarting or quitting the Electron UI never kills Antigravity IDE's running `--mcp-desktop` process.
- **Non-Blocking Two-Phase C++ `CUIAutomation8` UIA ([`desktop_control.py`](desktop_control.py))**:
  - Replaced heavy `TreeScope_Descendants` queries (which could stall Chromium/Brave DOM rendering and trigger `dwm.exe` Ghost Windows) with a two-phase `CUIAutomation8` (`IUIAutomation2` `TransactionTimeout=500ms`, `ConnectionTimeout=350ms`) `FindAllBuildCache(TreeScope_Children)` walk: browser tabs/toolbars scan in `~175ms` while visible web DOM elements load cleanly inside deadline without freezing the browser.
- **Accurate Window Targeting & Input Safeguards ([`desktop_control.py`](desktop_control.py))**:
  - Fixed `_is_antigravityflow_window()` wrongly blocking `brave.exe` or IDEs whenever an open webpage/workspace title included `"AntigravityFlow"`.
  - Added `IsHungAppWindow` & `dwm.exe` Ghost Window deprioritization plus non-blocking focus safety in `focus_window()`, and process-name fallback (`"Brave"` -> `brave.exe`) when long page titles truncate `" - Brave"`.
  - Added seamless schema & hotkey aliases across `mcp_desktop.py` and `desktop_control.py` (`hotkey` / list chords `["ctrl", "end"]`, `window_title` on `desktop_window`, `force=True` forwarding, `set_theme` / `brightness_status`, and shorthand sequence steps).

---

### ⚡ Speed & LiveTalk Automation Highlights (v3.1.1 + v3.1.2)

- **1-Turn Miss Recovery & Compact Inline Screenshots ([`desktop_control.py`](desktop_control.py), [`mcp_desktop.py`](mcp_desktop.py))**:
  - Compacted inline Set-of-Mark JSON payloads in `_image_to_content()` (removing redundant `image_path` when inline JPEG is attached) so screenshots stay inline without spilling to `output.txt`, and enabled automatic `fallback_inspect=True` on UIA misses.
  - Added fuzzy/consonant-skeleton ASR matching (`"Banjare"` -> `"Banjaare"`) and leaf bounding-box preference (`(score, -area)`), `<20ms` open-window fast switching, and `24h` `startapps_cache.json` UWP resolution.
- **Flash Lite Default Model Routing & Slim Rules ([`livetalk_service.py`](livetalk_service.py), [`ui/livetalk.html`](ui/livetalk.html))**:
  - Prioritized Flash Lite (`MODEL_PLACEHOLDER_M198` -> `M50` -> Flash Lite / 3 Flash -> `MODEL_PLACEHOLDER_M527` fallback), streamlined workspace desktop rules, and tightened `_cascade_step_watcher` active poll interval to `0.065s`.

*(Includes all v3.1.0 CoreAudio, Display/System control, isolated New Chat, per-user installer & close-and-launch updater features.)*

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, stdio MCP desktop engine, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-3.1.2-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.2/AntigravityFlow-Installer-3.1.2-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-3.1.2-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.2/AntigravityFlow-Setup-3.1.2-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-3.1.2-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.2/AntigravityFlow-Setup-3.1.2-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-3.1.2-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.2/AntigravityFlow-Setup-3.1.2-x32.exe)**: Windows 32-bit (x86 PCs)
