## AntigravityFlow v3.1.1

**Ultra-Fast LiveTalk Desktop Automation: Native C++ UIA Element Caching, Flash Lite Default Routing, Accurate Fuzzy/Leaf Click Targeting & 1-Turn MCP Visual Recovery.**

---

### ⚡ Speed & Accuracy Improvements

- **🚀 Native C++ UIA `FindAllBuildCache` + `1.8s` Hot Cache ([`desktop_control.py`](desktop_control.py))**:
  - Replaced Python per-node COM traversal in `get_ui_elements()` with a single native C++ `IUIAutomation::FindAllBuildCache` + `CreateCacheRequest` pass (`IsOffscreen == False`) and a `1.8s` TTL `_UIA_CACHE` automatically invalidated on mouse/keyboard/focus changes.
  - Added `<20ms` open-window fast switching in `launch_app_and_focus()`, persistent `startapps_cache.json` (`24h` UWP/Start-menu resolution cache), `sticky_window`/`sticky_process` focus carry-over across `run_desktop_sequence()` steps, and tightened Win32 settle sleeps.
- **🎯 Accurate Fuzzy + Leaf Bounding-Box Click Matching ([`desktop_control.py`](desktop_control.py))**:
  - Upgraded `click_ui_element()` with normalized/consonant-skeleton ASR matching (`"Banjare"` -> `"Banjaare"`, `SequenceMatcher >= 0.78`) and compact leaf bounding-box tie-breaking (`(score, -area)`) so clicks land on the inner clickable video/link/button instead of outer containers.
- **🖼️ 1-Turn Miss Recovery & Smart Typing ([`mcp_desktop.py`](mcp_desktop.py))**:
  - When `desktop_click(name=...)` misses in UIA, `fallback_inspect=True` immediately returns the cropped Set-of-Mark JPEG screenshot + `marks` inside the same tool response so Cascade doesn't waste turns calling `desktop_inspect` or `read_file`.
  - Added automatic `focus` step before `x,y`/`mark_id` clicks when `window_title` is provided, and `optional=True` handling for generic composer `target_name` hints in `desktop_type`.
- **⚡ Flash Lite Default Model & Slim Rules ([`livetalk_service.py`](livetalk_service.py), [`ui/livetalk.html`](ui/livetalk.html))**:
  - Updated `_select_best_live_model()` and `loadLiveModels()` to prefer Flash Lite (`MODEL_PLACEHOLDER_M198` -> `M50` -> Flash Lite / 3 Flash -> `MODEL_PLACEHOLDER_M527` fallback), removed duplicate `AGENTS.md` prompt bloat, streamlined single-turn desktop instructions, and tightened `_cascade_step_watcher()` active poll interval to `0.065s`.

*(Includes all v3.1.0 CoreAudio, Display/System control, isolated New Chat, per-user installer & close-and-launch updater features.)*

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, stdio MCP desktop engine, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-3.1.1-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.1/AntigravityFlow-Installer-3.1.1-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-3.1.1-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.1/AntigravityFlow-Setup-3.1.1-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-3.1.1-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.1/AntigravityFlow-Setup-3.1.1-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-3.1.1-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.1/AntigravityFlow-Setup-3.1.1-x32.exe)**: Windows 32-bit (x86 PCs)
