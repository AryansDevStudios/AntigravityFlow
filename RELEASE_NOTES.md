## AntigravityFlow v3.1.0

**Unrestricted LiveTalk System Control, Full CoreAudio & Display Automation, Isolated New-Chat Sessions, Single-User One-Click Installer & Reliable In-App Updater Handoff.**

---

### ✨ Highlights & New Features

- **🎙️ Zero-Refusal LiveTalk Talker Persona & Turbo Auto-Approval ([`livetalk_service.py`](livetalk_service.py), [`ui/livetalk_ws.js`](ui/livetalk_ws.js), [`ui/main.js`](ui/main.js), [`prompts.py`](prompts.py))**:
  - Encodes `VoiceClientMessage.Setup` directly at `/voice/ws` connect time (`agent_name`, `persona_instructions`, and vocabulary `asr_hints`) so the voice Talker routes Windows OS, sound, display, taskbar, and shell requests straight to Cascade instead of refusing on turn 0.
  - Automatically approves non-`askQuestion` `WAITING` steps in `_cascade_step_watcher` when LiveTalk's permission preset is set to **Turbo**.
- **🔊 Complete Windows CoreAudio, Microphone & Per-App Volume Mixer ([`desktop_control.py`](desktop_control.py), [`mcp_desktop.py`](mcp_desktop.py), [`daemon.py`](daemon.py))**:
  - Upgraded `desktop_sound` (`/desktop/sound` & `flow.ps1 sound`) to manage both playback (`output`) and microphone capture (`input` / `both`) endpoints as well as per-application Volume Mixer sessions (`list_apps`, `app_volume`, `app_mute`, `app_unmute`, `unmute_all_apps`).
- **🖥️ Native Windows System, Brightness, Theme & Taskbar Controls ([`desktop_control.py`](desktop_control.py), [`mcp_desktop.py`](mcp_desktop.py))**:
  - Added `desktop_system` (`system_control` / `/desktop/system` / `flow.ps1 system`) for display brightness (`WmiMonitorBrightness`), Dark/Light theme switching (`Personalize` + `WM_SETTINGCHANGE`), OS panels (`quick_settings`, `sound`, `display`, `bluetooth`, `wifi`, `mixer`, `task_manager`), window snapping/minimize, and power controls (`lock`, `display_off`, `sleep`, `shutdown`, `restart`).
  - Added Windows Taskbar (`Shell_TrayWnd` + `Shell_SecondaryTrayWnd`) & Quick Settings UIA resolution plus UWP/Start-menu (`Get-StartApps`) and `ms-settings:` launching.
- **🔒 True LiveTalk New-Chat Isolation & Unrestricted Desktop Capabilities ([`livetalk_service.py`](livetalk_service.py), [`ui/livetalk.html`](ui/livetalk.html), [`desktop_control.py`](desktop_control.py), [`db.py`](db.py))**:
  - Gives each LiveTalk session its own isolated workspace under `%APPDATA%\AntigravityFlow\livetalk_workspace\sessions\<tag>`, retires stopped `cascade_id`s against late WebSocket events (`session_gen`), and clears transcript/thinking/details panels cleanly on **New Chat**.
  - Added deadline-safe partial UIA harvesting (resolving Windows 11 Settings UIA cleanly), automatic Z-order focus handoff away from LiveTalk onto external apps, raised window/element/SoM limits (`80`/`150`/`120`), and synced `'unrestricted'` default execution across `db.py` and `ui/main.js`.

---

### 🛡️ Updater & Installer Fixes

- **Reliable Close-and-Launch Updater Handoff ([`ui/updater.js`](ui/updater.js), [`ui/index.html`](ui/index.html))**:
  - Fixed downloaded updates closing `AntigravityFlow.exe` without launching the downloaded installer `.exe`: clicking **Close & Install Update** now waits for helper spawn confirmation (`powershell.exe` in `%TEMP%\AntigravityFlowUpdates` with `Zone.Identifier` unblocking and `cmd /c start` / `shell.openPath` fallback), shuts down the UI and daemon cleanly to release `%LOCALAPPDATA%\Programs\AntigravityFlow`, and launches the downloaded installer `.exe` directly on screen (with `-Silent` `/S` mode preserved for **Silent Auto-Install** and `auto_install_on_quit`).
- **Streamlined Current-User One-Click Installer ([`ui/package.json`](ui/package.json), [`ui/installer.nsh`](ui/installer.nsh))**:
  - Removed the legacy system-wide / all-users install option (`oneClick: true`, `perMachine: false`, `allowElevation: false`), ensuring fast single-user installation under `%LOCALAPPDATA%\Programs\AntigravityFlow` with clean daemon lock cleanup.

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, stdio MCP desktop engine, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-3.1.0-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.0/AntigravityFlow-Installer-3.1.0-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-3.1.0-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.0/AntigravityFlow-Setup-3.1.0-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-3.1.0-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.0/AntigravityFlow-Setup-3.1.0-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-3.1.0-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.0/AntigravityFlow-Setup-3.1.0-x32.exe)**: Windows 32-bit (x86 PCs)
