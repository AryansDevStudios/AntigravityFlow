## AntigravityFlow v3.2.1

**Hotfix Release: Restores full interactivity, typing, closing, copy buttons, and transparency on the AI Assistant, LiveTalk, and Artifact Viewer overlays.**

---

### 🐛 Fixes (Since v3.2.0)

- **Restored Electron 43 Transparent Overlay Interaction ([`ui/main.js`](ui/main.js), [`ui/preload.js`](ui/preload.js), [`ui/assistant.html`](ui/assistant.html), [`ui/livetalk.html`](ui/livetalk.html))**:
  - Reverted `focusable: false`, dynamic `win.setFocusable(true/false)`, and synchronous `set-overlay-focusable-sync` `pointerdown` toggling introduced in `v3.2.0`, which caused Windows Electron 43 frameless transparent windows (`assistantWindow`, `livetalkWindow`, `artifactPreviewWindow`) to become unclickable/uncloseable stuck overlays.
  - Kept passive `showInactive()` behavior where non-disruptive, kept the native Win32/Tkinter non-activating floating pill & caption ([`pill.py`](pill.py)), kept native Electron clipboard IPC (`write-clipboard-text` + local-window `clipboard-sanitized-write`), and preserved all `v3.2.0` BYOK, streaming TTS, security, and audit fixes.
  - Verified live in Electron 43: AI panel close (`btn-close-assistant`), Live panel close (`btn-lt-end`), native clipboard copy, hit-testing, and zero renderer console errors.

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, stdio MCP desktop engine, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-3.2.1-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.2.1/AntigravityFlow-Installer-3.2.1-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-3.2.1-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.2.1/AntigravityFlow-Setup-3.2.1-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-3.2.1-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.2.1/AntigravityFlow-Setup-3.2.1-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-3.2.1-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.2.1/AntigravityFlow-Setup-3.2.1-x32.exe)**: Windows 32-bit (x86 PCs)
