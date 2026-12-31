## AntigravityFlow v3.1.3

**Antigravity `v2.43.1` HTTP Hub Compatibility, Isolated Non-Interfering Standalone LS, False Sign-Out Elimination, In-App Google Sign-In & Versioned API Catalog.**

---

### 🔧 Backend Compatibility & Isolation (Antigravity `v2.43.1+` & Legacy `<= v2.41.1`)

- **HTTP-Only & HTTPS Hub Discovery ([`llm_refiner.py`](llm_refiner.py), [`daemon.py`](daemon.py), [`assistant_service.py`](assistant_service.py), [`batch_transcriber.py`](batch_transcriber.py), [`context_peeker.py`](context_peeker.py), [`livetalk_service.py`](livetalk_service.py), [`ui/livetalk_ws.js`](ui/livetalk_ws.js))**:
  - Added full dual-protocol (`http://`/`ws://` and `https://`/`wss://`) loopback transport with per-port scheme tracking, matching `Origin` scheme headers on `/voice/ws`, and protocol-aware keep-alive connection pooling — fixing complete backend disconnection after Google Antigravity `v2.43.1` changed `--https_server_port=0` to disable HTTPS.
  - Added PID-reuse-safe, fast `os.scandir` Hub discovery (`mtime >= proc.create_time() - 5s`, lightweight `(pid, name)` process snapshot, `st_mtime_ns`-sorted watcher signature), dropping cold scan latency from `~1,190ms` to `~74ms` even with thousands of leftover `hub_*.json` files.
- **Zero-Interference Standalone Fallback ([`llm_refiner.py`](llm_refiner.py))**:
  - Never spawns a duplicate `language_server.exe` when a native Antigravity Hub is running.
  - When Antigravity Desktop is closed, launches an isolated fallback with `--gemini_dir <DATA_DIR>\ls_gemini --app_data_dir antigravity-flow-ls --http_server_port <ephemeral> --https_server_port 0 --exit_on_stdin_close=true`, leaving `~/.gemini/antigravity/` untouched and exiting cleanly if the daemon terminates.

---

### 🔐 Unified Login Auth Hardening & In-App Google Sign-In

- **Eliminated False "Signed Out" States ([`llm_refiner.py`](llm_refiner.py), [`daemon.py`](daemon.py), [`quota_service.py`](quota_service.py), [`assistant_service.py`](assistant_service.py), [`ui/main.js`](ui/main.js), [`ui/index.html`](ui/index.html), [`ui/assistant.html`](ui/assistant.html))**:
  - Made live Hub / Unified Login RPC state (`HasAuthToken`, `GetAuthStatus`, `GetUserStatus`) authoritative over stale or empty legacy `state.vscdb` entries — stopping the 10-second standalone kill/respawn loop and `user_cache.json` wipes.
  - Separated stale local CSRF rejections (`gRPC 16: invalid CSRF token`) from genuine Google sign-outs, added confirmation retries + hysteresis (`>= 2` consecutive confirmed live rejections) before ever locking out, and restricted UI renderers to strict `loggedOut === true`.
- **In-App Google Sign-In ([`llm_refiner.py`](llm_refiner.py), [`daemon.py`](daemon.py), [`ui/preload.js`](ui/preload.js), [`ui/main.js`](ui/main.js), [`ui/index.html`](ui/index.html), [`ui/assistant.html`](ui/assistant.html))**:
  - Added direct in-app Google OAuth sign-in using Antigravity's official local `Login`, `GetLoginSession`, `SwitchLoginToAuthCode`, `SubmitLoginAuthCode`, and `CancelLogin` RPCs (HTTPS URL validation, manual auth-code fallback, cancel, and automatic refresh), with **Open App** kept only as a secondary link.

---

### 📚 Documentation & Tooling

- Regenerated [`docs/API_CATALOG.md`](docs/API_CATALOG.md) for **Antigravity `v2.43.1`** (`42` RPC services, `1167` methods, `7813` messages, `1618` enums) with version metadata, HTTP Hub notes, Unified Login schemas, and preserved Section 4 MCP/daemon routes.
- Added `--versioned` / `--overwrite` flags to [`tools/dump_api_catalog.py`](tools/dump_api_catalog.py) and committed snapshot [`docs/API_CATALOG_v2.43.1.md`](docs/API_CATALOG_v2.43.1.md).

*(Includes all v3.1.2 crash-proof MCP stdio, non-blocking `CUIAutomation8` UIA, and Flash Lite LiveTalk improvements.)*

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, stdio MCP desktop engine, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-3.1.3-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.3/AntigravityFlow-Installer-3.1.3-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-3.1.3-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.3/AntigravityFlow-Setup-3.1.3-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-3.1.3-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.3/AntigravityFlow-Setup-3.1.3-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-3.1.3-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.1.3/AntigravityFlow-Setup-3.1.3-x32.exe)**: Windows 32-bit (x86 PCs)
