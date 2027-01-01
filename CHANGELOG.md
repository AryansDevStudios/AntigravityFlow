# Changelog

All notable changes to **AntigravityFlow** are documented in this file.

## [3.2.1] - 2027-01-02

### Fixed
- **Overlay Interaction, Closing & Compositing Hotfix (`bc432c4`, [`ui/main.js`](ui/main.js), [`ui/preload.js`](ui/preload.js), [`ui/assistant.html`](ui/assistant.html), [`ui/livetalk.html`](ui/livetalk.html))**:
  - Reverted `v3.2.0`'s Electron `focusable: false`, dynamic `win.setFocusable(true/false)`, and synchronous `set-overlay-focusable-sync` `pointerdown` handoff, which broke hit-testing, typing, closing, copy clicks, and DWM transparency on Electron 43 frameless transparent windows (`assistantWindow`, `livetalkWindow`, `artifactPreviewWindow`).
  - Kept `pill.py`'s Win32 `WS_EX_NOACTIVATE` / `WM_MOUSEACTIVATE` (`MA_NOACTIVATE`) / `SW_SHOWNOACTIVATE` / `SW_HIDE` behavior, native `write-clipboard-text` IPC (`1a4f868`), and all `v3.2.0` audit/security fixes intact.

## [3.2.0] - 2027-01-01

### Added
- **DPAPI-Protected Gemini BYOK TTS & STT (`gemini_byok_service.py`, `ui/index.html`, `ui/main.js`, `edge_tts_service.py`)**:
  - Added optional Bring-Your-Own-Key Gemini API integration sealed via Windows DPAPI, with BYOK model settings panel, startup prompt (with permanent dismiss), narrator WebSocket pooling/caps, cross-window sync, and Antigravity-only LiveTalk (`a3330e0`).
  - Added real-time `interimInputTranscription` streaming previews for Gemini Transcribe Live STT (`6a2d86f`) and custom vocabulary loading via `formatter.load_vocabulary()`.
- **First-Clause Live AI TTS Streaming & Atomic Dictation Paste (`eda59f9`)**:
  - Streams AI tokens directly to TTS starting from the first completed clause, fixes prefetch skips, and uses atomic dictation paste.
- **Native Electron Clipboard IPC (`ui/main.js`, `ui/preload.js`, `ui/assistant.html`, `ui/index.html`, `ui/livetalk.html`, `ui/artifact-preview.html`)**:
  - Added `write-clipboard-text` IPC using native Electron `clipboard.writeText(...)` and allowed `clipboard-sanitized-write` only for local app `file://` windows, routing every Copy button across the app through it with accurate `Copied`/`Failed` state.

### Security & Hardening
- **Prompt-Injection Isolation & Guardrails (`30a1891`)**: Isolated untrusted active-field/transcript data and blocked prompt-injection/execution behavior in dictation & TTS flows.
- **Electron, Updater & Bridge Hardening (`475a594`, `ce93118`)**: Prevented mid-stream fallback double-execution, validated recording IDs and confined camera `save_path` to `DATA_DIR`, redacted `daemon_status`/`audio_devices` in diagnostics bundles, failed closed on non-unrestricted command fallback, capped POST body sizes (`16 MB` bridge / `25 MB` daemon), hardened `sanitizeHtmlBasic`, required `Sec-WebSocket-Accept` matching, rejected HTTPS→HTTP updater redirects, required SHA-256 verification across download/install/quit, expanded `BLOCKED_EXTERNAL_EXEC_EXTS`, allowlisted imported config keys, and hardened `tools/cascade_openai_proxy.py` (removed wildcard CORS, added Host/Origin rejection + bearer token auth, removed eager auto-execution & local-path `image_url` reads).
- **Non-Activating Overlays (`pill.py`, `ui/main.js`, `ui/preload.js`, `ui/assistant.html`, `ui/livetalk.html`)**: Enforced `WS_EX_NOACTIVATE` + `WM_MOUSEACTIVATE` (`MA_NOACTIVATE`) + `SW_SHOWNOACTIVATE`/`SW_HIDE` on the pill/caption and `focusable: false` + `showInactive()` on AI Assistant, LiveTalk, and Artifact Viewer overlays, with strictly scoped click-to-type temporary focus handoff for inputs/dropdowns (no global keyboard hooks).

### Fixed
- **Full-App Audit Fixes (`61b986f`, `475a594`, `1a2c3e5`, `05e5f17`, `b5d6c57`, `ce93118`, `178a6bc`)**:
  - **UI:** Hoisted `setVal` to script scope (fixing TTS settings persistence), removed dead `.btn-unpin-chip` handler, unwrapped LiveTalk `getConfig()` envelope, fixed Dashboard pinned bar to read `assistant_pinned_prompts`, added confirm dialog on `btn-dash-clear-chats`, handled delete errors/storage refresh, guarded stale busy flags, removed 6 duplicate icon keys, and waited for `video.readyState >= 2` in camera probe.
  - **Daemon & Audio:** Added 7 missing commands to `_CLI_SUBCOMMANDS`, aligned `flow.ps1 system` and `/desktop/system`, fixed `reload_config` mtime tuple mismatch, wired `cancel_event` on `/assistant/query-stream` disconnect, added `finally: complete_event.set()` in `batch_transcriber`, supported `gemini_byok` in `retranscribe`, switched `resolve_plan_model_int` to bounded chunk scan with `with open`, replaced `find(b'data')` with RIFF chunk walking, cached `WhisperModel`, and drew check/X glyphs on horizontal pill toast.
  - **LLM, DB, BYOK & Formatter:** Encrypted/decrypted `assistant_conversations.title` and merged FTS5 with decrypted scan before sorting/limiting, fixed `_read_asar_version` off-by-4-bytes (`hdr[4:8]`), respected `raise_on_error` during `_LS_SPAWN_COOLDOWN_SEC`, preserved outer quotes in model outputs, forwarded `voice_commands` in `polish_with_gemini` fallbacks, parsed multi-frame gRPC-web responses, fixed `dictation_hindi_mode` in `prompts.py`, skipped Gemini branch for explicit Edge voices in `get_demo_audio`, preserved empty `vocabulary.json`, protected code identifiers (`os.Path`/`sys.Exit`) and uppercase `UM`/`ER`/`AH`, locked unique vocab temp writes, URL-encoded `nextPageToken`, locked `opened_at`, and required `turnComplete` on Live WS TTS.
  - **Win32 & Installer:** Fixed `click_ui_element` token pairing, `parse_hotkey_string` literal `'-'`, 64-bit-safe `argtypes`/`restype` on Win32 handle APIs, `PropVariantClear` in `_dev_name`, `HGLOBAL` leak fixes, `VK_RETURN` for newlines, `OpenClipboard` retries, removed global `taskkill` from NSIS `customInit`, scoped daemon `taskkill` to `%USERNAME%`, preserved `StartupApproved\Run\AntigravityFlow` on upgrade, fixed `GET /livetalk/events` in `tools/dump_api_catalog.py`, and documented intentional `arm64` `python_arch: 'x64'` bundling.

## [3.1.5] - 2027-01-01

### Security
- **Zero-Vulnerability Electron & Packaging Upgrade ([`ui/package.json`](ui/package.json), [`ui/package-lock.json`](ui/package-lock.json))**:
  - Upgraded `electron` `33.4.11` → `~43.10.1` (final line preserving Windows `ia32` alongside `x64` and `arm64`, fixing all 45 Electron + 2 `extract-zip` advisories).
  - Upgraded `electron-builder` `25.1.8` → `^26.18.0` and added `overrides` for `cross-spawn@^7.1.2` (`CVE-2026-137199`), `js-yaml@^4.3.3`, `semver@^7.8.6`, `minimatch@^11.0.31`, and `tar@^8.2.3` (`npm audit`: `0` vulnerabilities).

## [3.1.4] - 2026-12-31

### Added
- **Standalone Landing Page ([`docs/index.html`](docs/index.html), [`docs/assets/icon.png`](docs/assets/icon.png))**:
  - Added a zero-dependency responsive landing page with persisted dark/light theme, interactive 3-tab showcase (Voice Dictation, LiveTalk, Desktop MCP), feature bento grid, shortcut deck, security strip, 3-architecture download cards, and copyable PowerShell quick-start.

### Fixed
- **Silent Auto-Install Default & Detached PowerShell Helper ([`ui/updater.js`](ui/updater.js), [`ui/index.html`](ui/index.html), [`tests/run_all_checks.py`](tests/run_all_checks.py))**:
  - Restored `installUpdate()` default to `{ interactive: false, silent: true, relaunch: true }` and switched primary **Restart & Install** buttons back to `triggerInstallUpdate(true)` (with `#btn-install-update-wizard` kept as **Installer Window** fallback).
  - Fixed Windows silent exit of `apply_update.ps1` by replacing direct `spawn('powershell.exe', ..., { detached: true })` with a short-lived non-detached hidden `powershell.exe -EncodedCommand "Start-Process ..."` launcher with Win32-safe argument quoting (`spawnSync` for `maybeInstallOnQuit()`), passing `@("/S", "--updated")` to NSIS, and logging errors in `apply_update.ps1`.

## [3.1.3] - 2026-12-31

### Added
- **In-App Google Sign-In ([`llm_refiner.py`](llm_refiner.py), [`daemon.py`](daemon.py), [`ui/preload.js`](ui/preload.js), [`ui/main.js`](ui/main.js), [`ui/index.html`](ui/index.html), [`ui/assistant.html`](ui/assistant.html))**:
  - Implemented direct in-app Google OAuth sign-in via Antigravity's official local `Login`, `GetLoginSession`, `SwitchLoginToAuthCode`, `SubmitLoginAuthCode`, and `CancelLogin` RPCs (with HTTPS URL allowlist validation, manual auth-code paste fallback, cancel, and automatic refresh), replacing **Open Antigravity** as the primary signed-out action.
- **Versioned API Catalog Snapshots ([`tools/dump_api_catalog.py`](tools/dump_api_catalog.py), [`docs/API_CATALOG.md`](docs/API_CATALOG.md), [`docs/API_CATALOG_v2.43.1.md`](docs/API_CATALOG_v2.43.1.md))**:
  - Added Antigravity/AntigravityFlow version headers, `--versioned` / `--overwrite` flags, `v2.43.1` HTTP Hub & Unified Login schemas, and preserved Section 4 MCP + `/auth/login/*` daemon routes (`42` services / `1167` RPCs).

### Fixed
- **Antigravity `v2.43.1+` HTTP-Only Hub & Non-Interfering Standalone Isolation ([`llm_refiner.py`](llm_refiner.py), [`daemon.py`](daemon.py), [`assistant_service.py`](assistant_service.py), [`batch_transcriber.py`](batch_transcriber.py), [`context_peeker.py`](context_peeker.py), [`livetalk_service.py`](livetalk_service.py), [`ui/livetalk_ws.js`](ui/livetalk_ws.js))**:
  - Supported both `http://`/`ws://` (`v2.43.1+` when `--https_server_port=0` disables HTTPS) and `https://`/`wss://` (`<= v2.41.1`) loopback endpoints with matching `Origin` scheme headers and scheme-keyed connection pooling.
  - Added PID-reuse-safe `os.scandir` Hub discovery (`mtime >= proc.create_time() - 5s`), lightweight `(pid, name)` process snapshots, and `st_mtime_ns`-sorted watcher signatures (`~1,190ms` -> `~74ms` cold even with ~4,000 leftover `hub_*.json` files).
  - Isolated fallback standalone `language_server.exe` launches to `--gemini_dir <DATA_DIR>\ls_gemini --app_data_dir antigravity-flow-ls --http_server_port <ephemeral> --https_server_port 0 --exit_on_stdin_close=true`.
- **Unified Login Authority & False Sign-Out Elimination ([`llm_refiner.py`](llm_refiner.py), [`daemon.py`](daemon.py), [`quota_service.py`](quota_service.py), [`assistant_service.py`](assistant_service.py), [`ui/main.js`](ui/main.js), [`ui/index.html`](ui/index.html), [`ui/assistant.html`](ui/assistant.html))**:
  - Prioritized live Hub / Unified Login RPC auth over stale/empty legacy `state.vscdb`, separated `invalid CSRF token` (`gRPC 16`) from genuine sign-out, added confirmation retries + hysteresis (`>= 2` consecutive live confirmations), stopped destructive `clear_user_profile()` calls on transient/offline states, and enforced strict `loggedOut === true` checks in renderers and IPC.

## [3.1.2] - 2026-12-26

### Fixed & Improved
- **Crash-Proof `antigravityflow_desktop` MCP Server & Clean HTTP Lifecycle ([`mcp_desktop.py`](mcp_desktop.py), [`daemon.py`](daemon.py), [`ui/main.js`](ui/main.js))**:
  - Wrapped `serve_stdio()`, `handle_rpc_request()`, and `_exec_tool()` with full exception and UTF-8 surrogate handling (`_safe_int`, `_safe_float`, `_safe_json_dumps`) so invalid tool arguments or Win32 titles never terminate the stdio server (`exit status 1`).
  - Replaced the single shared `_CONN` client (which inherited stale sockets and a `5.0s` timeout across longer calls) with per-call `Connection: close` requests + explicit `Content-Length` and broken-pipe handling in `DaemonControlHandler._send_json()`, eliminating `ConnectionAbortedError` (`WinError 10053`) and spurious request drops.
  - Added `%APPDATA%\AntigravityFlow\daemon.pid` tracking so stale-daemon recycling and UI exit in `ui/main.js` only stop the background daemon and never terminate Antigravity IDE's `--mcp-desktop` server mid-conversation.
  - Compacted inline Set-of-Mark JSON payloads in `_image_to_content()` (omitting `image_path` when `image_b64` is attached inline) so Antigravity keeps screenshots inline without spilling to `output.txt`, and forwarded `hotkey` aliases (`["ctrl", "end"]`, `window_title`, `force`, `set_theme`, `brightness_status`, shorthand strings).
- **Non-Blocking Two-Phase C++ `CUIAutomation8` UIA & Ghost/Focus Safety ([`desktop_control.py`](desktop_control.py), [`livetalk_service.py`](livetalk_service.py))**:
  - Replaced unbounded `TreeScope_Descendants` + `IsOffscreen==False` predicates with two-phase `CUIAutomation8` (`IUIAutomation2` `TransactionTimeout=500ms`, `ConnectionTimeout=350ms`) `TreeScope_Children` BFS: Phase A extracts window chrome/tabs/toolbars (`~175ms`) and Phase B scans visible `Document` controls within deadline, eliminating Brave freezes and `dwm.exe` Ghost Windows.
  - Fixed `_is_antigravityflow_window()` wrongly blocking `brave.exe` and other external apps whenever a tab title contained `"AntigravityFlow"`, added `IsHungAppWindow` / `dwm.exe` ghost window deprioritization and `AttachThreadInput` guards in `focus_window()`, and added process-name fallback (`brave` -> `brave.exe`) when long tab titles omit the browser suffix.

## [3.1.1] - 2026-12-26 (Local Build)

### Improved & Fixed
- **Native C++ UIA `FindAllBuildCache` + `1.8s` Hot Cache ([`desktop_control.py`](desktop_control.py))**:
  - Replaced Python per-node COM tree walks in `get_ui_elements()` with a single native C++ `IUIAutomation::FindAllBuildCache` + `CreateCacheRequest` pass (`IsOffscreen == False`), cutting cold Brave scans to `~0.89s` (capturing page links/buttons cleanly) and warm cached lookups to `~2.9ms` with automatic input/focus cache invalidation (`invalidate_uia_cache()`).
  - Added normalized/consonant-skeleton ASR fuzzy matching (`SequenceMatcher >= 0.78`) and compact leaf bounding-box tie-breaking (`(score, -area)`) in `click_ui_element()`, `<20ms` open-window switching in `launch_app_and_focus()`, `startapps_cache.json` (`24h` TTL), `sticky_window`/`sticky_process` propagation in `run_desktop_sequence()`, and tightened Win32 settle sleeps (`default_delay_ms=25`).
- **1-Turn MCP Miss Recovery & Focus Handoff ([`mcp_desktop.py`](mcp_desktop.py))**:
  - Added inline `fallback_inspect=True` on `desktop_click(name=...)` to return cropped Set-of-Mark JPEG screenshots immediately on miss without a second `desktop_inspect` round-trip, explicit `inline_image_note` skipping redundant `read_file` calls on screenshots, `focus` before `x,y`/`mark_id` clicks when `window_title` is set, and `optional=True` handling for generic composer `target_name` hints in `desktop_type`.
- **Flash Lite Default Model & Slim LiveTalk Workspace Rules ([`livetalk_service.py`](livetalk_service.py), [`ui/livetalk.html`](ui/livetalk.html))**:
  - Switched LiveTalk default Cascade model selection (`_select_best_live_model()` and `loadLiveModels()`) to prefer Flash Lite (`MODEL_PLACEHOLDER_M198` -> `MODEL_PLACEHOLDER_M50` -> Flash Lite / 3 Flash -> `MODEL_PLACEHOLDER_M527` fallback), deduplicated `AGENTS.md` rule bloat, streamlined single-turn desktop automation rules, and tightened `_cascade_step_watcher` active poll sleep to `0.065s`.

## [3.1.0] - 2026-12-26

### Added & Improved
- **Direct Voice Talker Persona Setup & Turbo Auto-Approval (`livetalk_service.py`, `ui/livetalk_ws.js`, `ui/main.js`, `prompts.py`)**:
  - Injected `VoiceClientMessage.Setup` fields `agent_name` (`20`), `persona_instructions` (`21`), and vocabulary `asr_hints` (`13`) directly on `/voice/ws` handshake in both Python and Node relays so the front voice layer routes Windows OS, audio, screen, taskbar, and shell tasks directly to Cascade without false turn-0 refusals.
  - Added automatic step confirmation in `_cascade_step_watcher` for non-`askQuestion` `WAITING` steps when LiveTalk `permission_preset` is set to `turbo`.
- **Per-App Volume Mixer, Microphone CoreAudio & Windows OS System Control (`desktop_control.py`, `mcp_desktop.py`, `daemon.py`, `livetalk_service.py`)**:
  - Extended `desktop_sound` (`/desktop/sound` & `flow.ps1 sound`) to control microphone capture devices (`flow="input|both"`) and per-application Volume Mixer sessions (`IAudioSessionManager2`/`ISimpleAudioVolume`: `list_apps`, `app_volume`, `app_mute`, `app_unmute`, `unmute_all_apps`).
  - Added `desktop_system` (`system_control` / `/desktop/system` / `flow.ps1 system`) for display brightness (`WmiMonitorBrightness` `brightness_status`/`set_brightness`), Windows Dark/Light theme (`Personalize` + `WM_SETTINGCHANGE` `get_theme`/`set_theme`), OS panels (`open_panel`), window snapping/minimize, and power controls (`lock`, `display_off`, `sleep`, `shutdown`, `restart`).
  - Added Windows Taskbar (`Shell_TrayWnd` + `Shell_SecondaryTrayWnd`) & Quick Settings UIA resolution plus UWP `Get-StartApps` / `ms-settings:` app launching.
- **Unrestricted Limits, Deadline-Safe UIA & Auto Focus Handoff (`desktop_control.py`, `assistant_service.py`, `db.py`, `ui/main.js`)**:
  - Replaced rigid Win11 `Settings` UIA timeout drops with deadline-safe partial element harvesting (`timeout_sec=1.8`, `max_elements=150`, `max_windows=80`, `max_marks=120`) and automatic Z-order focus handoff away from `AntigravityFlow Live` onto external windows (with `force=True` option on `press_hotkey`).
  - Aligned default `ai_execution_mode` to `'unrestricted'` across `db.py`, `ui/main.js`, `assistant_service.py`, `ui/assistant.html`, and `ui/index.html`.
- **Isolated LiveTalk New-Chat Sessions (`livetalk_service.py`, `ui/livetalk.html`, `ui/main.js`)**:
  - Isolated each LiveTalk session under `%APPDATA%\AntigravityFlow\livetalk_workspace\sessions\<tag>`, retired stopped `cascade_id`s with `session_gen` stale-event guards, and added full transcript/details UI reset on **New Chat**.

### Fixed
- **In-App Update Close-and-Launch Handoff & One-Click Per-User Installer (`ui/updater.js`, `ui/index.html`, `ui/package.json`, `ui/installer.nsh`)**:
  - Fixed clicking install after downloading an update closing `AntigravityFlow.exe` without launching the downloaded installer `.exe`: all packaged install actions now wait for clean UI + daemon shutdown via detached `apply_update.ps1` (CWD in `%TEMP%`, Zone unblock, `Stop-AppLocks`, and `cmd /c start` / `shell.openPath` fallback) before launching the downloaded `.exe` visibly on screen (while keeping `-Silent` mode for `auto_install_on_quit` and the secondary **Silent Auto-Install** button).
  - Configured NSIS `oneClick: true`, `perMachine: false`, `allowElevation: false`, and strict `$LocalAppData\Programs\AntigravityFlow` resolution to remove the legacy all-users prompt.

## [3.0.1] - 2026-12-26

### Fixed
- **In-Place Upgrade Daemon Respawn Race & Zlib Header Corruption (`ui/installer.nsh`, `ui/updater.js`, `ui/main.js`, `daemon.py`)**: Fixed upgrades leaving a pre-update `AntigravityFlowDaemon.exe` process running while NSIS replaced `_internal` and `AntigravityFlowDaemon.exe` on disk (which caused `Error -3 while decompressing data: incorrect header check`, dropped HTTP responses on `/livetalk/status` & `/tts/voices`, and broken Pill/Dictation sessions). Added NSIS `!macro customCheckAppRunning` terminating `AntigravityFlow.exe` before `AntigravityFlowDaemon.exe`, updated `Stop-AppLocks` in `ui/updater.js` with the same ordering, added non-PII `exe_sig` size+mtime verification on `/health` with automatic stale-daemon restart (`restartStaleDaemonIfNeeded`) in `ui/main.js`, and added JSON HTTP `500` error handling across `DaemonControlHandler.do_GET`.
- **Saved Pill Custom Position & LiveTalk Discovery (`pill.py`, `livetalk_service.py`)**: Fixed `FloatingPill.apply_config()` skipping saved `pill_custom_x`/`pill_custom_y` coordinates on startup, and fixed `LiveTalkManager._discover_voice_server()` calling `llm_refiner.discover_server(allow_start=True)` instead of `auto_start=True`.
- **Regression Coverage (`tests/run_all_checks.py`)**: Added `test_installer_daemon_lifecycle_and_runtime_guards()` covering `/health` non-PII `exe_sig`, `do_GET` JSON 500 handling, NSIS/updater process termination order, `ui/main.js` signature recycling, `discover_server(auto_start=True)`, and `FloatingPill` saved position restoration.

## [3.0.0] - 2026-12-26 (Superseded by v3.0.1)

### Added
- **Native Full-Duplex Antigravity LiveTalk (`Win+Alt+L`, `livetalk_service.py`, `ui/livetalk.html`, `ui/livetalk_ws.js`, `daemon.py`, `ui/main.js`)**:
  - Added full-duplex real-time voice conversation directly against Google Antigravity's local `/voice/ws` binary protobuf transport (`jetski-voice-proto`, `DirectVoiceWsClient`), streaming 16 kHz AEC microphone PCM upstream and 24 kHz Talker PCM downstream with `clear_audio` barge-in, 10 selectable voice personas (`Fola`..`Zephyr`), adjustable playback speed (`0.75x`–`2x`), Cascade permission presets (`Turbo`/`Auto`/`Default`/`Review`), karaoke-synchronized captions, Live Background Thinking & Tool Step Peek, collapsible written Cascade Markdown responses, inline tool approval controls, and Vocabulary ASR phonetic hints.
- **Zero-Latency Stdio MCP Desktop Server (`antigravityflow_desktop`, `mcp_desktop.py`, `daemon.py`, `desktop_control.py`, `livetalk_service.py`)**:
  - Implemented lightweight stdlib stdio MCP server (`daemon.py --mcp-desktop`) automatically merged cleanly into Antigravity `mcp_config.json` and hot-reloaded via `RefreshMcpServers`.
  - Exposes 8 tools (`desktop_inspect`, `desktop_click`, `desktop_type`, `desktop_seq`, `desktop_launch`, `desktop_window`, `desktop_camera`, `desktop_livetalk`) returning inline JPEG `ImageContent` screenshots so Cascade inspects without `view_file` turns or `powershell.exe` startup overhead.
  - Added Per-Monitor DPI single-pass UIA tree inspection (`ControlFromHandle`, `collect_fallback_text=True`), zero-screenshot `click_ui_element()`, 1-turn compound `desktop_click(text=..., press_enter=True)` & `desktop_type(target_name=...)`, zero-copy in-memory PIL/BytesIO `capture_annotated_screen()` with global-coordinate `window_only=True` cropping, detached `launch_app_and_focus()`, non-black WebRTC webcam probing (`ui/camera_probe.html`), self-foreground paste guards, blind `Alt+F4` blocking, and `flow.ps1` CLI fallback with PowerShell 5.1 raw JSON array serialization.
- **Closeable Framed Artifact Viewer (`ui/artifact-preview.html`, `ui/main.js`, `ui/preload.js`)**:
  - Added a standalone native-framed `BrowserWindow` artifact viewer (`Close [X]`, `Esc`, `Copy All`, Rendered/Source toggle, `Show in Folder`, selectable text, and safe image preview) for clicked local `file://` links, created files, and AI artifacts.

### Changed & Fixed
- **Selectable & Copyable Text + Native Context Menus (`ui/assistant.html`, `ui/livetalk.html`, `ui/index.html`, `ui/main.js`)**: Enabled `user-select: text` across AI replies, Thinking traces, tool outputs, Dashboard AI Chat, Dictation items, and LiveTalk captions/steps; added native Electron right-click **Copy / Cut / Paste / Select All** context menus across all windows plus quick Copy Transcript & Copy Written Response buttons in LiveTalk.
- **Production DevTools Lock & Navigation Containment (`ui/main.js`, `ui/assistant.html`, `ui/livetalk.html`, `ui/index.html`)**: Disabled Electron default app menu (`Menu.setApplicationMenu(null)`), set `devTools: false` across all browser windows (including Camera Probe and Artifact Viewer), blocked `F12`, `Ctrl+Shift+I/J/C`, and accidental reloads in production, prevented `will-navigate` from replacing frameless floating windows with opened files, added a top-right `[X]` Close button to `#image-preview-modal`, and fixed LiveTalk's `window.AFMarkdown` typo to `window.AGMarkdown`.
- **Latency & Responsiveness Tuning (`desktop_control.py`, `assistant_service.py`, `livetalk_service.py`, `mcp_desktop.py`, `daemon.py`)**: Added zero-copy `capture_screen(..., return_image=True)`, foreground short-circuit in `focus_window()`, tightened Win32 click/wait sleeps, concurrent `/voice/health` endpoint discovery, daemon-boot pre-warming of workspace & MCP registration, and adaptive `0.22s` active polling in `_cascade_step_watcher()`.

## [2.3.5] - 2026-12-26

### Fixed
- **Legacy `GetModelResponse` `prompt` + `media` Recovery (`llm_refiner.py`, `assistant_service.py`)**: Fixed `transport error (InvalidArgument, HTTP 400): * GenerateContentRequest.contents: contents is not specified` on Antigravity Language Server builds that do not map `GetModelResponseRequest.messages` (`field 5`) into Gemini `contents`. Added `_sanitize_messages()`, `_messages_to_prompt_and_media()`, automatic fallback to `prompt` + `media` inside `call_model_response()`, prompt pass-through in `_invoke_get_model_response()` and `call_model_with_cascade()`, duplicate-media guard, and empty model-turn filtering in `_history_to_proto_messages()`.
- **Accurate Free / Pro / Ultra Account Plan Detection (`quota_service.py`, `ui/index.html`)**: Fixed Free/non-Pro and Google AI Ultra accounts displaying `GOOGLE AI PRO` due to reading deprecated `planStatus.planInfo.planName` (`"Pro"` / `TEAMS_TIER_PRO`) ahead of authoritative `userStatus.userTier` (`free-tier`, `standard-tier`, `consumer-free`, `g1-pro-tier`, `g1-ultra-tier`, `gcp-ge-ultra-tier`, `TEAMS_TIER_PRO_ULTIMATE`). Added `_resolve_user_plan()`, `_infer_tier_key_from_plan()`, neutral `'ACCOUNT'`/`'FREE'` fallbacks instead of `'PRO'`, and tier-specific pill styling in the Dashboard.
- **Insights & Analytics Account Card Vertical Clipping (`ui/index.html`, `ui/tailwind.css`)**: Fixed `#view-insights` slicing the bottom off the Live AI Quota & Account Card by adding `shrink-0` across direct containers, `<header>`, and top banners, removing vertical `overflow-hidden` clipping on the Insights quota card, and enforcing `flex-shrink: 0` across scrollable dashboard views.
- **Word-by-Word AI Chat Response Streaming (`ui/assistant.html`, `ui/index.html`)**: Restored readable token-by-token AI response reveal (`streamTimer` `2` tokens per `14ms`, scaling smoothly above 700 tokens) in both the Floating AI Panel (`streamText()`) and Dashboard AI Chat (`dashCreateAssistantBubble().renderResponse()`), with near-bottom smart scroll-follow so reading from the start isn't interrupted and `t=0` immediate voice synthesis (`speakFullText()`) stays fast.
- **Regression Coverage (`tests/run_all_checks.py`)**: Added tests for `GenerateContentRequest.contents` legacy prompt/media recovery, Free/Pro Trial/Ultra/Plus/Enterprise tier resolution, `#view-insights` `shrink-0` layout invariants, and word-by-word AI streaming + `t=0` TTS.

## [2.3.4] - 2026-12-25

### Fixed
- **`Win + Alt` Dictation Hotkey Reliability & `AltGr` / Onboarding Fix (`daemon.py`, `ui/index.html`, `tests/run_all_checks.py`)**:
  - Fixed `_extra_physical_keys_down()` rejecting `Win + Right Alt` (`AltGr`, scan code `541`) on English (India), UK, and International Windows layouts where the OS simultaneously asserts `VK_CONTROL` (`0x11` / `0xA2`) alongside `VK_RMENU` (`0xA5`).
  - Fixed First-Launch Onboarding Step 3 (`#ob-dictation-mode`) saving `dictation_mode: "ptt"` instead of `"push_to_talk"`, which disabled `Win + Alt` / `Win + Alt + H` while leaving `Win + Ctrl` working; added `HotkeyManager._normalize_mode()` plus UI config normalization so existing `"ptt"` configs recover automatically.
  - Hardened `HotkeyManager.handle_event()` to ignore unmapped Windows mask keys (`vk=0xFF` / `None` / `"unknown"`), prune stale non-modifier keys after dropped `WM_KEYUP`s via `GetAsyncKeyState`, and prevent `AltGraph` `event.ctrlKey` contamination during Settings hotkey recording (`setupKeyRecorder`).
- **Account & Quota Fetch Regression + gRPC Dict Response Preservation (`llm_refiner.py`, `quota_service.py`, `assistant_service.py`, `daemon.py`, `ui/preload.js`, `ui/main.js`, `ui/index.html`)**: Fixed `_parse_grpc_web_unary_body()` converting nested dictionary `response` payloads (used by `RetrieveUserQuotaSummary` and `GetAvailableModels`) into Python strings via `str(obj["response"])`, which broke `quota_service.get_quota_summary()` (`AttributeError: 'str' object has no attribute 'get'`) in `v2.3.2`–`v2.3.3`. Preserved nested `dict` payloads cleanly while keeping multi-frame string concatenation for `GetModelResponse`, unified `assistant_service._rpc_post_json()` onto `_parse_grpc_web_unary_body()`, iterated all running Hub servers when resolving Unified Login sessions, guarded `/assistant/quota` daemon HTTP error paths, and added force-refresh support on manual quota refresh (`loadQuotaSummary(true)`).
- **Regression Coverage (`tests/run_all_checks.py`)**: Added `test_quota_and_dict_grpc_response_parsing()` testing `RetrieveUserQuotaSummary` dict decoding, multi-frame text concatenation, and end-to-end `quota_service.get_quota_summary()`, and extended `test_hp_emoji_macro_and_modifier_chord_isolation()` for `Win + Left Alt`, `Win + Right Alt (AltGr)`, legacy `mode="ptt"`, unmapped OS mask events, and stale ghost key pruning.

## [2.3.3] - 2026-12-25

### Fixed
- **HP Laptop `F1` Emoji Key / Hardware Macro Conflict (`daemon.py`, `tests/run_all_checks.py`)**: Prevented Windows OEM Emoji / Office hardware macro chords (such as HP's `F1` Emoji key sending `Ctrl+Win+Alt+Shift+Space` or `Win+Ctrl+...`) and multi-key OS shortcuts (`Win+Ctrl+D`) from falsely triggering the `Win+Ctrl` AntigravityFlow AI Assistant popup or `Win+Alt` dictation. Updated `_blocked_keys_for()` to reject all unrequested modifier keys (`Shift` included), introduced a `65ms` pure-modifier chord settle & poisoning window (`_arm_pending_ptt`, `_cancel_pending_ptt`, `_extra_physical_keys_down`, `>= 18ms` tap guard), stopped aliasing extended Pause/Break scan code `57629` (`0xE11D`) to `ctrl`, and added regression test `test_hp_emoji_macro_and_modifier_chord_isolation()`.

## [2.3.2] - 2026-12-25

### Fixed
- **Empty Model Response Recovery, Multi-Frame gRPC Decoding & Live Model Refresh (`llm_refiner.py`, `assistant_service.py`, `tests/run_all_checks.py`)**:
  - Replaced single-frame assumptions in `call_model_response()` and `_post_grpc_json()` with `_parse_grpc_web_unary_body()`, cleanly scanning multiple `0x00` response frames and extracting percent-decoded `grpc-status` / `grpc-message` from `0x80` trailer frames.
  - Added automatic `INVALID_ARGUMENT` (`grpc-status: 3` / `12`) downgrade retries without `thinkingLevel` or `tools`, plus an empty-response no-thinking retry when a reasoning budget exhausts output tokens.
  - Updated `call_model_with_cascade()` to auto-refresh `get_available_models_catalog()` on empty/fresh caches and failed defaults, prioritize models with `remainingFraction > 0` (`_quota_sort_fallbacks`), recover cleanly from cold standalone `language_server.exe` warmup (`codeAssistClient is nil`), and surface actual upstream gRPC/quota/auth/stop-reason errors instead of hiding failures behind `"Empty model response"`.
  - Added regression suite `test_assistant_cascade_error_and_multiframe_recovery()` in `tests/run_all_checks.py`.

## [2.3.1] - 2026-12-25

### Fixed
- **Floating AI Assistant Response Render (`ui/assistant.html`, `tests/run_all_checks.py`)**: Fixed `ReferenceError: bubbleApi is not defined` inside `createStreamingAssistantBubble()` when `streamText()` called `bubbleApi.renderInstant(...)` on an inline object literal instead of a named binding (`const bubbleApi = { ... }; return bubbleApi;`), and added a headless Node `vm` smoke test (`test_assistant_bubble_stream_no_ref_error`) to catch streaming bubble runtime regressions automatically.

## [2.3.0] - 2026-12-25

### Added
- **Organized Pill Bar & Windows Settings + Unified Workspace Palette (`ui/index.html`, `ui/assistant.html`, `ui/tailwind.css`)**: Added a dedicated **Pill Bar & Windows** Settings sub-tab (`#btn-stab-windows`) housing full Floating Pill Bar styling controls, **Reset Pill Position**, and AI Floating Window appearance sliders alongside a **Floating Pill Bar** summary & shortcut card inside Dictation Studio, organized **System & Backup**, unified scattered rainbow UI accents into a cohesive slate palette, renamed the floating panel `Indicator` tab to **Pill Bar** with live transcript width tuning (`#pill-cust-transcript-width`) and position reset (`#btn-panel-reset-pill-pos`), and extended `-webkit-app-region: drag` across the entire AI panel top header bar.

### Fixed
- **Automatic Post-Dictation Cleanup When AI Is OFF & Pre-AI Polishing (`llm_refiner.py`, `formatter.py`, `daemon.py`, `retranscribe.py`)**: Enabled deterministic `formatter.cleanup_transcript()` directly inside `process_dictation_output()` so verbal hesitation fillers (`um`, `uh`, `er`), stutters, repeated short words, ASR pause/punctuation glitches, and unit formatting are cleaned automatically before pasting even when AI Enhancement is disabled—and cleaned before passing text to `polish_with_gemini()` when AI Enhancement is enabled (bypassed safely for verbatim speech macros). Hardened `clean_punctuation_and_flow()` to leave IPs (`127.0.0.1`), times (`12:30`), versions, filenames (`main.py`), formatted numbers (`1,000`), and CamelCase identifiers (`TypeScript`, `JavaScript`, `GitHub`) intact.
- **Floating Pill Capsule Text Clipping (`pill.py`)**: Replaced character-count width estimation with accurate PIL `textbbox` text-fit measurement (`_get_label_font_px`, `_measure_text_unscaled`, `_fit_label_for_max_width`, `_horiz_label_layout_metrics`, `_compute_dimensions`) and forced geometry resync on session/state changes so labels such as `Working...` never clip or collide with pill borders across horizontal/vertical/compact/large layouts.
- **One-Click Silent In-App Update Handoff (`ui/updater.js`, `ui/installer.nsh`)**: Fixed Restart & Install Update failing or falling back to an interactive setup wizard by launching the detached PowerShell installer helper outside `$INSTDIR` (`cwd: updatesDir`, `Set-Location $env:TEMP`), cleanly clearing background app/daemon locks (`Stop-AppLocks`, NSIS `!macro customInit`), adding `-WorkingDirectory $env:TEMP` and `apply_update.log` diagnostics, and retrying `/S` cleanly.

## [2.2.1] - 2026-12-25

### Fixed
- **Dictation Streaming Stability & Unified Login Auth Protection (`daemon.py`)**: Prevented background `/status` auth reconciliation against stale legacy `state.vscdb` entries from wiping `self.base_url`/`self.port` during live Hub sessions or active recording (`ValueError: unknown url type: '/StreamAudioTranscription'`); snapshotted immutable per-session server credentials; switched live ASR streaming to `continuous: true` with `silenceDurationMs: 10000`, `25.0s` read timeout, `goAway` handling, rollover chunk preservation, and enhanced voice-vs-ASR gap detection for automatic lossless `batch_transcriber` recovery.
- **Sticky Toggle Hotkeys & Floating Caption Word-Boundary Trimming (`daemon.py`, `pill.py`)**: Reset latched `toggle_active_press` / `ai_toggle_active_press` via Win32 `GetAsyncKeyState` sync when a prior `WM_KEYUP` is dropped, and expanded live captions up to `260` characters (`3` compact lines) trimmed cleanly at word boundaries.
- **Protobuf API Catalog Extraction (`tools/dump_api_catalog.py`, `docs/API_CATALOG.md`)**: Switched extraction to binary `FileDescriptorProto` decoding (`38` services, `1,123` RPCs) and documented verified local `/voice/health`, `/voice/ws`, and stubbed `StartNarration` transports.

## [2.2.0] - 2026-12-25

### Added
- **Hindi Dictation Output Modes — Hinglish Default, Devanagari & English Translation (`prompts.py`, `formatter.py`, `llm_refiner.py`, `daemon.py`, `retranscribe.py`, `db.py`, `ui/index.html`, `ui/assistant.html`, `ui/main.js`)**: Automatically converts spoken Hindi heard in Devanagari by ASR into natural conversational **Hinglish** by default (`dictation_hindi_mode: "hinglish"`), with selectable **Devanagari** preservation or **Translate to English** modes synced across Dictation Studio, AI Policy, Onboarding Step 4, and the Floating AI Panel, backed by deterministic offline transliteration (`transliterate_devanagari_to_hinglish()`).
- **In-App Dashboard AI Chat & Dictation Studio (`ui/index.html`, `ui/assistant.html`)**: Added a full **AI Chat & Conversations** workspace inside the main Dashboard synced with the floating overlay, a dedicated **Dictation & Voice Studio** view and floating drawer tab with automatic character voice previews, decluttered floating composer (`Ctrl+V` image paste, mic button next to Send, automated agentic web search), dynamic per-model reasoning effort levels, and Gemini Flash Lite default model selection (`select_preferred_flash_lite_model`).
- **Draggable Floating Pill & Faint Live Transcription Overlay (`pill.py`, `daemon.py`, `ui/index.html`, `ui/assistant.html`)**: Added edge drag positioning with horizontal/vertical auto-orientation and an optional subtle translucent live transcript strip beside the equalizer bar.
- **Hybrid Instant TTS & Unthrottled Rendering (`assistant_service.py`, `edge_tts_service.py`, `offline_fallback.py`, `ui/assistant.html`)**: Removed synthetic UI token typewriter delays so AI responses render immediately, pairing Microsoft Edge Neural voices with ~30ms local Windows `System.Speech` SAPI synthesis fallback/override.
- **Unlimited Dictation History, Retention Rules & Storage Telemetry (`db.py`, `daemon.py`, `ui/index.html`)**: Removed the 500-row query limit (`get_history()` / `search_history()`), added configurable age & max-count retention controls for dictations, conversations, and encrypted audio recordings, displayed on-device encrypted vault sizes, and expanded onboarding to an 8-step guided wizard with room noise preset buttons and clear DPAPI SQLite Text Vault explanations.
- **In-App UI Polish & Accessibility (`ui/index.html`, `ui/assistant.html`, `db.py`, `ui/main.js`)**: Replaced native browser `alert()`/`confirm()` dialogs with translucent bottom-right toast notifications (`#af-toast-container`) and a themed confirmation modal (`#af-confirm-modal`), added instant `Saved` header pulses, copy checkmark morphing, smooth `150ms` row deletion transitions, chronological date group dividers in Dictations, floating `↓ Latest` jump buttons, 3-level Dashboard Text Scale (`compact`/`standard`/`large` + `Ctrl` + `+`/`-`/`0`), `@media (prefers-reduced-motion: reduce)`, consistent `:focus-visible` outlines, keyboard shortcuts (`Esc`, `Ctrl+F`, `Ctrl+1..8`), ARIA tablist/live-region attributes, monitor-aware `720p`-default screenshot resolution presets, and unlimited (`0`) command execution timeout default.

### Fixed
- **Daemon-First Instant Startup & Auth Reliability (`ui/main.js`, `daemon.py`)**: Improved fast startup responsiveness, eliminated false Google Antigravity sign-out alerts during transient Language Server glitches, enabled 1-click Antigravity launching from auth notifications, switched dictation deletion to instant non-blocking removal, eliminated floating window/pill corner shadow and caption overlap glitches, removed spaces in `AryansDevStudios` About branding, and fixed `Tcl_AsyncDelete` cyclic Tk teardown during sequential checks in `tests/run_all_checks.py`.

## [2.1.1] - 2026-12-25

### Fixed
- **Connected Microphone Listing & Quick Setup Sync (`daemon.py`, `ui/main.js`, `ui/index.html`)**: Fixed `loadAudioDevicesToUI()` returning early on its 15-second cache before mirroring microphones into `#ob-mic-device` (Quick Setup Step 2), fixed `_InputOutputPair` default-input index extraction (`is_default`), ranked `WASAPI > DirectSound > MME` cleanly while filtering mapper placeholders/broken `Windows WDM-KS` pins when standard endpoints exist, folded 31-character MME-truncated names into full WASAPI names, and added an Electron `audio-devices` CLI fallback.
- **Mic Test Calibration & Multi-Backend Fallback (`daemon.py`, `ui/index.html`, `ui/main.js`)**: Fixed `toggleMicTestCalibration()` checking `res.ok` while `start_mic_test()` returned `{"success": True}`, forwarded the currently selected UI device before saving, unified `start_session()` and `start_mic_test()` on multi-backend/sample-rate/refresh fallback, and fixed `refresh_audio_devices(force=True)` during `start_session()` stream opening.
- **Windows Privacy Permission Telemetry & Recovery (`daemon.py`, `ui/main.js`, `ui/index.html`)**: Added read-only Windows WinRT `AppCapability` (`microphone`) status checks to report desktop privacy blocks clearly and surface an **Open Windows Mic Privacy** (`ms-settings:privacy-microphone`) action in Settings and Quick Setup Step 2.

## [1.5.0] - 2026-11-28

### Added
- **Focus Audio During Dictation (`audio_focus.py`, `daemon.py`, `ui/index.html`)**: Automatically pauses active playing Windows media sessions via WinRT SMTC (`winrt.windows.media.control`) and silently mutes background app & system sound sessions via WASAPI `ISimpleAudioVolume::SetMute` while dictating (without changing Windows Master Volume or triggering Mute OSD), restoring previous play/mute states on stop, cancel, or shutdown. Controlled by the new **Focus Audio During Dictation** Settings toggle (`auto_mute_media_on_dictate`).
- **Configurable Dashboard Memory Mode (`ui/main.js`, `db.py`, `ui/index.html`)**: Keeps the Dashboard pre-warmed by default (`keep_dashboard_in_memory: true`) for instant `<30ms` reopen, with a Settings opt-out (**Keep Dashboard Loaded in Memory**) enabling Low-RAM lazy creation & window destruction on close.
- **Pre-Compiled Static Tailwind CSS (`ui/tailwind.css`, `ui/package.json`)**: Replaced the runtime `tailwind.min.js` JIT compiler with a build-time minified `tailwind.css` bundle, significantly cutting Dashboard & Assistant renderer memory usage and startup CPU work.

### Improved & Fixed
- **Standalone Language Server Optimization (`llm_refiner.py`)**: Added verified non-breaking flags (`--disable_telemetry=true`, `--use_ls_chrome_devtools_mcp=false`, `--use_custom_page_actions=false`, `--mquery_for_context_module=false`, `--max_num_tracked_workspaces=2`, `--limit_go_max_procs=2`) and `GOGC=50` / `GOMEMLIMIT=128MiB` while fixing headless startup issues and startup discovery locking (`_LS_START_LOCK` + spawned PID lifecycle cleanup).
- **Resilient Edge Neural TTS (`edge_tts_service.py`, `ui/index.html`)**: Added multi-attempt async WebSocket retries (`_synthesize_with_retries_async`), speakable-text & control-byte guards, and optional fallback voice recovery to eliminate intermittent `NoAudioReceived` synthesis failures, alongside non-blocking inline error status feedback in Settings.
- **Startup & Process Lifecycle (`ui/main.js`, `daemon.py`, `assistant_service.py`, `quota_service.py`, `pill.py`)**: Deduplicated daemon readiness polling across startup IPCs to eliminate cold CLI unpack stampedes, preserved PyInstaller parent bootloader exit cleanup in `shutdown()`, switched tray exit to graceful Electron shutdown over bridge port `48199`, added thread-safe `RLock` and non-blocking callbacks, and resolved PTT release races.

---

## [1.4.1] - 2026-11-26

### Added
- **Dashboard & Assistant Feature Parity**:
  - Activity lane filter pills (**All**, **Dictations**, **✦ AI Queries**) and `✦ AI` session badges in `ui/index.html` preserving active filters across playback, retries, and deletions.
  - Live **Engine Status** (`#engine-status-badge`) and **Local Language Server** (`#ls-status-badge`) indicators powered by `GET /status`.
  - **🌐 Force Live Web Search** toggle button, interactive corner drag-resize handle, and in-app **Image Attachment Lightbox** modal in `ui/assistant.html`.
  - General Settings controls for AI Assistant trigger mode (`#cfg-ai-hotkey-mode`), IDE Cascade context biasing (`#cfg-cascade-enabled`), synced Speech Rate range slider (`-50%` to `+150%`), dynamic neural voice selector (`getTtsVoices()`), and dynamic model catalog population across both Dictation & Assistant dropdowns.
  - Real-time `onConfigUpdated` IPC broadcast and daemon `/reload-config` synchronization.
  - Crisp Light theme support across Dashboard cards and Floating Assistant typography.

### Fixed
- **Assistant Window Horizontal Overflow (`ui/assistant.html`)**: Eliminated horizontal page scrolling at standard (`340px`) and ultra-compact (`220px`) widths by adding `min-w-0` / `overflow-x-hidden` flex constraints, `overflow-wrap: anywhere`, `.table-scroll-wrapper` containers around rendered Markdown tables, responsive `grid-cols-2 sm:grid-cols-4` policy presets, and header/audit-card truncation.
- **SQLite Deletion & Migration Bug (`db.py`, `daemon.py`, `ui/main.js`)**: Prevented legacy `history.json` auto-migration from re-importing deleted items after `clear_all_history()` or deleting the final dictation record (`app_meta` flag + direct `_query_history_rows()`), synchronized dashboard history operations with SQLite, and serialized DB writes with `_DB_LOCK`.
- **Edge Neural TTS (`edge_tts_service.py`, `ui/assistant.html`)**: Normalized numeric rate values (`+100` → `+100%`), fixed `_AUDIO_CACHE` SHA-256 key collisions, stripped math/HTML/URLs cleanly, passed configured speech rates during Voice Demos, and fixed `speakFullText()` paragraph splitting & duplicate sentence queueing.
- **Hotkeys & Key Recorder (`daemon.py`, `ui/index.html`)**: Replaced hardcoded key exclusions with dynamic `_blocked_keys_for()`, fixed `ai_ptt` vs `ai_toggle` precedence when shortcuts match in `both` mode, fixed `setupKeyRecorder` multi-modifier key loss (`event.code` mapping), fixed `saveAllConfig()` overwriting AI hotkeys, reset state cleanly when LS is offline, and added `voice-state: idle` on cancel.
- **AI Service, Vision & IPC (`assistant_service.py`, `retranscribe.py`, `llm_refiner.py`, `quota_service.py`, `ui/main.js`)**:
  - Unwrapped `getConfig()` `{ success, data }` payloads cleanly in `ui/assistant.html` and stopped overwriting custom system prompts on startup.
  - Added Markdown math protection (`parseMarkdownWithMath`) so underscores/delimiters are preserved for KaTeX.
  - Fixed missing `/dictation/trigger` path in `trigger-dictation`, increased `/assistant/query` timeout to `120s`, added `--payload-file` CLI fallback for large image payloads, and relocated `uncaughtException` crash logs to `DATA_DIR`.
  - Enforced `enable_screen_vision` and resolution caps across Python & Electron capture, prevented unprompted execution on explanatory shell examples, updated `retranscribe.py` to use `llm_refiner.discover_server()` + `formatter.format_transcript()`, fixed symbol-boundary vocabulary regex (`c++`, `.net`), allowed `< 3`-word `generative`/`custom` refinements, preserved credit/3P quota fields, and bundled `avail_models.json` in `build_daemon.spec`.

---

## [1.4.0] - 2026-11-24
- Added user **Action Audit** accordion bar in the floating AI window and **Command Execution / Screen Vision** control toggles in Settings.

## [1.3.2] - 2026-11-24
- Resolved agent syntax error, removed unprompted raw gRPC bypass, and enabled non-blocking GUI process execution.

## [1.3.1] - 2026-11-24
- Upgraded autonomous execution engine, anti-hallucination guardrails, and default system prompt presets.

## [1.2.0] - 2026-11-24
- Eliminated external Python runtime dependency in standalone installers, unified Windows Task Manager autostart, and prevented Language Server startup crashes.

## [1.1.2] - 2026-11-23
- Resolved empty model response with immediate cascade delivery, robust port discovery, and daemon instance deduplication.

## [1.1.0] - 2026-11-23
- Added Edge Neural TTS full-response speech playback and native clipboard image paste / screen capture / Windows OCR multimodal vision pipeline.
