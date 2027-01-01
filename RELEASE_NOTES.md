## AntigravityFlow v3.2.0

**Gemini BYOK TTS/STT (DPAPI-Sealed), First-Clause Live AI Speech Streaming, Non-Activating Overlays, Native Clipboard IPC & Full-App Security/Reliability Audit Release.**

---

### ✨ Highlights & New Features (Since v3.1.5)

- **DPAPI-Protected Gemini BYOK TTS & STT ([`gemini_byok_service.py`](gemini_byok_service.py), [`ui/index.html`](ui/index.html), [`edge_tts_service.py`](edge_tts_service.py))**:
  - Optional Bring-Your-Own-Key Gemini API support sealed via Windows DPAPI, complete with model settings panel, startup prompt (with permanent dismiss), narrator WebSocket pooling/caps, cross-window status sync, and Antigravity-only LiveTalk.
  - Real-time `interimInputTranscription` streaming previews for Gemini Transcribe Live STT, plus custom vocabulary forwarding via `formatter.load_vocabulary()`.
- **First-Clause Live AI TTS Streaming & Atomic Dictation Paste**:
  - Streams AI response tokens to TTS starting from the first completed clause, resolves prefetch skips, and uses atomic dictation paste.
- **Reliable Native Electron Clipboard IPC ([`ui/main.js`](ui/main.js), [`ui/preload.js`](ui/preload.js), [`ui/assistant.html`](ui/assistant.html), [`ui/index.html`](ui/index.html), [`ui/livetalk.html`](ui/livetalk.html), [`ui/artifact-preview.html`](ui/artifact-preview.html))**:
  - Fixed Copy buttons silently failing under Electron's `setPermissionRequestHandler` by allowing `clipboard-sanitized-write` only for local app windows, adding native `write-clipboard-text` IPC, and updating every Copy button to reflect real `Copied`/`Failed` state.
- **Non-Activating Floating Overlays ([`pill.py`](pill.py), [`ui/main.js`](ui/main.js), [`ui/preload.js`](ui/preload.js), [`ui/assistant.html`](ui/assistant.html), [`ui/livetalk.html`](ui/livetalk.html))**:
  - Enforced `WS_EX_NOACTIVATE`, `WM_MOUSEACTIVATE` → `MA_NOACTIVATE`, `SW_SHOWNOACTIVATE`, and explicit `SW_HIDE` on the floating pill and live transcript caption, plus `focusable: false` and `showInactive()` defaults on AI Assistant, LiveTalk, and Artifact Viewer overlays.
  - Added scoped click-to-type temporary focus handoff only when interacting with text inputs or dropdowns (no global keyboard hooks, zero security relaxation).

### 🛡️ Security & Hardening

- **Prompt-Injection Isolation**: Isolated untrusted active-field and transcript data and blocked unintended execution in dictation & TTS flows.
- **IPC, Updater & WebSocket Hardening**: Prevented mid-stream fallback double-execution, validated recording IDs and confined camera `save_path` inside `DATA_DIR`, redacted `daemon_status`/`audio_devices` in diagnostics bundles, failed closed on non-unrestricted command fallback, capped POST body sizes (`16 MB` bridge / `25 MB` daemon), hardened `sanitizeHtmlBasic`, required `Sec-WebSocket-Accept` verification, blocked HTTPS→HTTP updater redirects, required SHA-256 verification across download/install/quit, expanded `BLOCKED_EXTERNAL_EXEC_EXTS`, and allowlisted imported settings keys.
- **Dev Proxy & Installer Hardening**: Removed wildcard CORS from `tools/cascade_openai_proxy.py` (added Host/Origin rejection and bearer auth, removed eager auto-execution and local-path `image_url` reads); removed global `taskkill` from NSIS `customInit`, scoped daemon kills to `%USERNAME%`, and preserved `StartupApproved\Run\AntigravityFlow` across upgrades.

### 🐛 Stability & Bug Fixes

- **UI & Renderers**: Hoisted `setVal` to fix TTS settings persistence, removed dead `.btn-unpin-chip` handler, unwrapped LiveTalk `getConfig()` envelope, fixed Dashboard pinned bar key (`assistant_pinned_prompts`), added confirmation on `btn-dash-clear-chats`, added delete error recovery/storage refresh, guarded stale busy flags, removed 6 duplicate icon keys, and waited for `video.readyState >= 2` in camera probe.
- **Daemon, LiveTalk & Audio**: Added 7 missing commands to `_CLI_SUBCOMMANDS`, aligned `flow.ps1 system` and `/desktop/system`, fixed `reload_config` mtime tuple mismatch, wired `cancel_event` on `/assistant/query-stream` disconnect, ensured `complete_event.set()` on stream errors in `batch_transcriber`, supported `gemini_byok` in `retranscribe`, used bounded chunk scanning with `with open` in `resolve_plan_model_int`, walked RIFF subchunks in `crypto_audio`, cached `WhisperModel`, and drew check/X glyphs on horizontal pill toasts.
- **LLM, DB, BYOK, TTS & Formatter**: Encrypted/decrypted `assistant_conversations.title` and merged FTS5 with decrypted search before sorting/limiting, fixed `_read_asar_version` (`hdr[4:8]`), respected `raise_on_error` during `_LS_SPAWN_COOLDOWN_SEC`, preserved outer quotes in replies, forwarded `voice_commands` in fallbacks, parsed multi-frame gRPC-web responses, fixed `dictation_hindi_mode` in `prompts.py`, skipped Gemini for explicit Edge voices in `get_demo_audio`, preserved empty `vocabulary.json`, protected `os.Path`/`sys.Exit` and uppercase `UM`/`ER`/`AH`, locked unique vocab temp writes, URL-encoded `nextPageToken`, locked `opened_at`, and required `turnComplete` on Live WS TTS.
- **Win32 & Tooling**: Fixed `click_ui_element` token pairing, `parse_hotkey_string` literal `'-'`, 64-bit-safe `argtypes`/`restype` on Win32 handle APIs, `PropVariantClear` in `_dev_name`, `HGLOBAL` clipboard leak fixes, `VK_RETURN` newlines in `build_unicode_sendinput_batch`, `OpenClipboard` retries, and `GET /livetalk/events` in `tools/dump_api_catalog.py`.

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, stdio MCP desktop engine, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-3.2.0-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.2.0/AntigravityFlow-Installer-3.2.0-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-3.2.0-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.2.0/AntigravityFlow-Setup-3.2.0-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-3.2.0-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.2.0/AntigravityFlow-Setup-3.2.0-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-3.2.0-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v3.2.0/AntigravityFlow-Setup-3.2.0-x32.exe)**: Windows 32-bit (x86 PCs)
