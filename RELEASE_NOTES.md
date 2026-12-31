## AntigravityFlow v3.1.4

**Reliable Silent Auto-Updates, Detached PowerShell Helper Fix & Standalone Landing Page.**

---

### 🔄 Auto-Updater Fix (Since v3.1.3)

- **Restored Silent Auto-Install Default ([`ui/updater.js`](ui/updater.js), [`ui/index.html`](ui/index.html))**:
  - Restored `installUpdate()` default to `{ interactive: false, silent: true, relaunch: true }` and fixed the inverted button wiring introduced in `v3.1.0`: primary actions (**Restart & Install** banner, settings button, and release-notes modal) now silently install in-place and relaunch automatically.
  - Kept the secondary **Installer Window** button (`#btn-install-update-wizard`) as an explicit visible-installer fallback.
- **Fixed Detached PowerShell Helper Exit on Windows ([`ui/updater.js`](ui/updater.js))**:
  - Replaced direct `spawn('powershell.exe', ..., { detached: true })` (which exited immediately with code `0` on Windows without running `apply_update.ps1`) with a short-lived non-detached hidden `powershell.exe -EncodedCommand "Start-Process ..."` launcher using Win32-safe argument quoting (`quoteWin32Arg`) and PowerShell single-quoting (`quotePowerShellSingle`), ensuring the helper survives `app.exit(0)` and handles spaces/quotes in paths.
  - Switched `maybeInstallOnQuit()` to `sync: true` (`spawnSync` with timeout) so the helper finishes detaching before Electron shuts down.
  - Passed `@("/S", "--updated")` to NSIS so `customCheckAppRunning` closes silently without prompts, and added `try/catch` error logging in `apply_update.ps1`.
- **Regression Coverage ([`tests/run_all_checks.py`](tests/run_all_checks.py))**:
  - Added assertions checking silent install defaults, `detached: false` + `-EncodedCommand` + `Start-Process`, `@("/S", "--updated")`, and button wiring.

---

### 🌐 Documentation & Landing Page

- Added standalone, zero-dependency landing page [`docs/index.html`](docs/index.html) (with [`docs/assets/icon.png`](docs/assets/icon.png)) ready for GitHub Pages (`/docs`).

*(Includes all v3.1.3 Antigravity `v2.43.1+` HTTP Hub compatibility, isolated standalone LS, Unified Login auth hardening, in-app Google Sign-In, and versioned API catalog features.)*

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, stdio MCP desktop engine, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-3.1.4-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.4/AntigravityFlow-Installer-3.1.4-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-3.1.4-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.4/AntigravityFlow-Setup-3.1.4-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-3.1.4-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.4/AntigravityFlow-Setup-3.1.4-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-3.1.4-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.4/AntigravityFlow-Setup-3.1.4-x32.exe)**: Windows 32-bit (x86 PCs)
