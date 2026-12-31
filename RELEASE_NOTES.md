## AntigravityFlow v3.1.5

**Security Hardening Release: Electron `43.10.1` (`Chrome 150` / `Node 24`), `electron-builder` `26.18.0`, and Zero `npm audit` Vulnerabilities (Preserving Windows `x64`, `ARM64`, and `x86` `ia32` Support).**

---

### 🛡️ Security & Runtime Upgrades (Since v3.1.4)

- **Upgraded `electron` `33.4.11` → `~43.10.1` ([`ui/package.json`](ui/package.json), [`ui/package-lock.json`](ui/package-lock.json))**:
  - Resolves all **45** shipped-binary Electron Dependabot advisories (including compromised eMudhra intermediate certificates, Windows `PowerMonitor` use-after-free, and `Function.prototype.bind` context-isolation bypass) plus both `extract-zip` high advisories (now uses `@electron-internal/extract-zip`).
  - Pinned to `~43.10.1` (the final Electron series shipping official `win32-ia32` binaries alongside `win32-x64` and `win32-arm64`).
- **Upgraded `electron-builder` `25.1.8` → `^26.18.0` & Patched Transitive Overrides ([`ui/package.json`](ui/package.json), [`ui/package-lock.json`](ui/package-lock.json))**:
  - Clears `app-builder-lib`, `builder-util-runtime`, and `glob` advisories.
  - Added `overrides` for `cross-spawn@^7.1.2` (fixes critical `CVE-2026-137199`), `js-yaml@^4.3.3`, `semver@^7.8.6`, `minimatch@^11.0.31`, and `tar@^8.2.3` — bringing `npm --prefix ui audit` from **85 GitHub Dependabot alerts (19 audit packages) down to `0` vulnerabilities**.

*(Includes all v3.1.4 silent auto-install fixes, detached PowerShell helper handoff, standalone landing page, and v3.1.3 Antigravity `v2.43.1+` compatibility features.)*

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, stdio MCP desktop engine, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-3.1.5-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.5/AntigravityFlow-Installer-3.1.5-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-3.1.5-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.5/AntigravityFlow-Setup-3.1.5-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-3.1.5-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.5/AntigravityFlow-Setup-3.1.5-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-3.1.5-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.5/AntigravityFlow-Setup-3.1.5-x32.exe)**: Windows 32-bit (x86 PCs)
