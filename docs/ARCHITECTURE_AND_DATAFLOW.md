# AntigravityFlow — Complete End-to-End Architecture & Internal Dataflow

This document is the verbose technical reference detailing **every layer, process boundary, local network bridge, cryptographic primitive, Windows OS integration, and RPC protocol** executed inside AntigravityFlow from the instant the application starts until shutdown.

---

## 1. Process Topology Overview

AntigravityFlow runs across **four cooperating runtimes** on the same Windows host (communicating strictly over `127.0.0.1` loopback HTTP/TLS and Electron IPC):

| Component | Entrypoint / Artifact | Role |
|---|---|---|
| **Python Background Daemon** | [`daemon.py`](../daemon.py) (`AntigravityFlowDaemon.exe` via PyInstaller `--onedir`) | Global keyboard hooks, audio capture & DSP, ASR streaming, LLM refinement, SQLite/DPAPI vault, tray icon (`pystray`), Tkinter status pill ([`pill.py`](../pill.py)), and authenticated HTTP server on `127.0.0.1:48198`. |
| **Electron Main Process** | [`ui/main.js`](../ui/main.js) | Window lifecycle, system autostart registry manager, clean screen capture (`WDA_EXCLUDEFROMCAPTURE`), Zero-API CDN auto-updater ([`ui/updater.js`](../ui/updater.js)), IPC router, and authenticated UI bridge server on `127.0.0.1:48199`. |
| **Sandboxed Electron Renderers** | [`ui/index.html`](../ui/index.html), [`ui/assistant.html`](../ui/assistant.html), [`ui/livetalk.html`](../ui/livetalk.html), [`ui/artifact-preview.html`](../ui/artifact-preview.html) via [`ui/preload.js`](../ui/preload.js) | Main Dashboard & Settings (`index.html`), 8-step Quick Setup Wizard, Floating AI Companion (`assistant.html`), Antigravity LiveTalk overlay (`livetalk.html`), WebRTC webcam prober (`camera_probe.html`), and framed Artifact Viewer (`artifact-preview.html`) running with `sandbox: true`, `contextIsolation: true`, disabled production DevTools, and strict CSP headers. |
| **Desktop MCP & Per-Monitor DPI Engine** | [`mcp_desktop.py`](../mcp_desktop.py), [`desktop_control.py`](../desktop_control.py), [`livetalk_service.py`](../livetalk_service.py) | Zero-dependency stdio MCP server (`antigravityflow_desktop` via `daemon.py --mcp-desktop`), single-pass UIA clicking, Set-of-Mark `0..1000` annotations, `flow.ps1` CLI fallback, and direct `/voice/ws` binary protobuf relay. |
| **Google Antigravity Language Server** | External IDE/Desktop `language_server.exe` | Local HTTPS gRPC-Web & WebSocket server discovered or launched by [`llm_refiner.py`](../llm_refiner.py), serving cloud ASR streaming, Live Voice (`/voice/ws`), live AI model catalogs, MCP loader (`RefreshMcpServers`), Cascade trajectories, user quota telemetry, and multimodal Gemini `GetModelResponse` inference. |

```text
+-------------------------------------------------------------------------+
| Sandboxed Renderers (ui/index.html, ui/assistant.html)                  |
| contextIsolation: true | sandbox: true | Strict CSP (<meta>)            |
+-----------------------------------+-------------------------------------+
                                    | contextBridge (ui/preload.js) -> ipcRenderer
                                    v
+-------------------------------------------------------------------------+
| Electron Main Process (ui/main.js)                                      |
| - Daemon supervisor (every 10s checks 127.0.0.1:48198/health)           |
| - Voice SSE/NDJSON relay (GET 127.0.0.1:48198/assistant/voice-stream)   |
| - UI Callback Bridge (POST 127.0.0.1:48199 + X-AntigravityFlow-Token)   |
| - WDA_EXCLUDEFROMCAPTURE screen capture & Zero-API Updater              |
+------------------+----------------------------------+-------------------+
                   | HTTP JSON / NDJSON               ^ POST callbacks
                   | (127.0.0.1:48198)                | (127.0.0.1:48199)
                   v                                  |
+-------------------------------------------------------------------------+
| Python Daemon (daemon.py + service modules)                             |
| - HotkeyManager (Win+Alt, Win+Alt+H, Win+Ctrl, Alt+V, Alt+Z)            |
| - AudioDSP (dsp_pipeline.py) + TranscriptAccumulator (accumulator.py)   |
| - formatter.py, system_context.py, offline_fallback.py, quota_service.py|
| - assistant_service.py (agent loop + risk classifier + hidden shell)    |
| - db.py (SQLite flow.db) + crypto_audio.py (DPAPI + AES-256-GCM vault)  |
+------------------+------------------------------------------------------+
                   | HTTPS + gRPC-Web JSON (https://127.0.0.1:<LS_PORT>)
                   | Header: x-codeium-csrf-token | Pooled keep-alive TLS
                   v
+-------------------------------------------------------------------------+
| Google Antigravity Language Server (Hub or Standalone language_server)   |
| /exa.language_server_pb.LanguageServerService/*                         |
+-------------------------------------------------------------------------+
```

---

## 2. Startup, Single-Instance Guarantees & Window Initialization

### 2.1 Fast Exit & Single-Instance Mutex (`daemon.py`)
1. When `daemon.py` / `AntigravityFlowDaemon.exe` is invoked with a CLI subcommand in `_CLI_SUBCOMMANDS`, it switches `sys.stdout` to `sys.stderr` cleanly (`_IS_CLI_MODE`) so only structured JSON reaches stdout for one-shot subprocess invocations.
2. In normal daemon mode (`__main__` and not `_IS_CLI_MODE`), before importing heavy runtime modules (`numpy`, `sounddevice`, `winrt`, `tkinter`, `psutil`), [`acquire_single_instance_mutex()`](../daemon.py#L174) calls Win32 `CreateMutexW` for `"Global\AntigravityFlow_Daemon_SingleInstance_Mutex"` (falling back to `"Local\AntigravityFlow_Daemon_SingleInstance_Mutex"`). If `GetLastError() == 183` (`ERROR_ALREADY_EXISTS`), the duplicate process exits in `< 5ms` with exit code `0`.

### 2.2 Registry Autostart & Hidden Pre-Warm (`ui/main.js`)
1. Electron disables its own `app.setLoginItemSettings({ openAtLogin: false })` and removes any legacy `.lnk` Startup-folder shortcuts via `removeStartupFolderShortcutsSync()`.
2. [`setSystemAutostart(enable)`](../ui/main.js#L1819) writes the exact launch string into Windows `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` under value `"AntigravityFlow"` and deletes any Windows Task Manager disable override in `StartupApproved\Run` so user-enabled login launch executes immediately after sign-in.
3. On hidden boot (`--hidden`), the daemon and hotkey engine initialize immediately, while Dashboard creation is deferred by `1800ms` (when `keep_dashboard_in_memory !== false`) so audio/hotkey registration claims CPU/I/O first.

### 2.3 Shared Loopback Bridge Secret (`bridge.token`)
1. At Electron startup, [`initBridgeTokenOnStartup()`](../ui/main.js#L218) checks `process.env.ANTIGRAVITYFLOW_BRIDGE_TOKEN`, or probes `http://127.0.0.1:48198/health` (timeout `300ms`). If a standalone daemon is already running, Electron adopts the existing token from `%APPDATA%\AntigravityFlow\bridge.token`; otherwise Electron generates a fresh 32-byte (`64` hex characters via `crypto.randomBytes(32)`) secret atomically before spawning the daemon.
2. When `daemon.py` starts, [`init_bridge_token()`](../daemon.py#L541) performs symmetric coordination using `secrets.token_hex(32)` written via atomic `os.replace()`.
3. Both servers enforce authentication via [`validateBridgeRequest()`](../ui/main.js#L262) (`ui/main.js`) and `_authorize()` (`daemon.py`):
   - **Host Check**: Rejects (`403`) any request whose `Host` header is not `127.0.0.1[:port]` or `localhost[:port]`.
   - **Cross-Origin Rejection**: Rejects (`403`) any request containing an `Origin` header or non-`none` `Sec-Fetch-Site` header (blocking browser CSRF/cross-origin probes).
   - **Constant-Time Token Check**: Requires `X-AntigravityFlow-Token` verified with `crypto.timingSafeEqual` (`main.js`) / `hmac.compare_digest` (`daemon.py`), falling back cleanly to disk reload if rotated. Unauthenticated `/health` returns only `{"status": "ok", "app": "AntigravityFlow"}` with zero user metadata.

### 2.4 Renderer Hardening, DevTools Lock & Safe Artifact Viewer
All Electron windows (`mainWindow`, `assistantWindow`, `livetalkWindow`, `camWin`, and `artifactPreviewWindow`) share centralized hardening in [`ui/main.js`](../ui/main.js) (`hardenAppWindowWebContents()` + `attachStandardContextMenu()`):
- `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, and `devTools: ALLOW_DEVTOOLS` (`false` in production unless `ANTIGRAVITYFLOW_ALLOW_DEVTOOLS=1` is set; `F12`, `Ctrl+Shift+I/J/C`, and default Electron menus are blocked cleanly).
- Strict `<meta http-equiv="Content-Security-Policy">` across all HTML entrypoints and a global `session.defaultSession.setPermissionRequestHandler` allowing microphone/camera capture strictly for verified `livetalk.html` and `camera_probe.html` pages while denying everything else.
- Exact-URL `will-navigate` containment prevents clicked `file://` or web links from navigating or trapping frameless floating overlays; clicked local text/markdown/code/image files route to the native-framed, closeable [`ui/artifact-preview.html`](../ui/artifact-preview.html) viewer (`openArtifactPreviewWindow()`), blocking script/executable launches cleanly.
- Native right-click **Copy / Cut / Paste / Select All** context menus and explicit CSS `user-select: text` allow selecting and copying text cleanly across AI replies, Dictation history, LiveTalk captions, and artifacts.

### 2.5 First-Launch 6-Step Onboarding Wizard
When `ui/index.html` loads configuration (`get-config`), if `cfg.onboarding_completed === false` (`DEFAULT_CONFIG` in [`db.py`](../db.py#L164) and `DEFAULT_APP_CONFIG` in [`ui/main.js`](../ui/main.js#L767)), [`maybeOpenOnboardingOnFirstLaunch()`](../ui/index.html) automatically opens `#onboarding-modal` (suppressing overlapping Antigravity notices while open) to walk through Name/Login -> Microphone & 3s Live Test -> Trigger Shortcuts & Clipboard Safety -> AI Cleanup Style -> Assistant Command Safety -> Theme & DPAPI Vault, persisting `onboarding_completed: true` upon finish or skip.

---

## 3. Loopback HTTP Bridges & Event Streaming

### 3.1 Electron Main ↔ Daemon Control Server (`127.0.0.1:48198`)
`daemon.py` runs `start_daemon_control_server()` on a multi-threaded `ThreadingHTTPServer` bound strictly to `127.0.0.1:48198`:

| Method & Endpoint | Auth Required | Purpose & Caller |
|---|---|---|
| `GET /health` | No | Lightweight liveness check used by `waitForDaemonReady()` & `ensureDaemonRunning()` supervisor (no user data exposed). |
| `GET /status` | Token | Returns `ls_connected`, `ls_port`, `recording`, `antigravity_installed`, `antigravity_running`, `antigravity_authenticated`, `antigravity_logged_out`, `antigravity_email`, and `download_url`. |
| `GET /antigravity-status` | Token | Forces refresh of installation & process detection (`detect_antigravity_installation(refresh=True)`). |
| `GET /assistant/models` & `POST /assistant/models` | Token | Fetches live non-disabled AI models (`GetUserStatus` + `GetAvailableModels`) via `assistant_service.get_available_models_catalog()`. |
| `GET /assistant/quota` | Token | Fetches rolling 5-hour & weekly credit/percentage telemetry via `quota_service.get_quota_summary()`. |
| `GET /tts/voices` | Token | Lists available Microsoft Edge Neural voices via `edge_tts_service.get_voices_catalog()`. |
| `GET /assistant/audio-devices?refresh=0\|1` | Token | Enumerates active Windows microphone input devices via `sounddevice`. |
| `GET /assistant/history` & `POST /assistant/history*` | Token | Queries, searches (including transparent decryption of `AFV2T:` encrypted rows), deletes, or clears dictation history. |
| `GET /assistant/macros` & `GET /assistant/vocabulary` | Token | Reads macro expansion snippets and case-sensitive/symbol replacement dictionary. |
| `GET /assistant/screenshot` | Token | Backend screen capture fallback if Electron `desktopCapturer` fails. |
| `GET /assistant/voice-stream` | Token | Persistent **chunked NDJSON stream** sending initial snapshot, live `type: "voice"` frames (`recording`, `session_type`, `rms`, `noise_floor`, `level`, `bands`, `partial_text`), and `12s` `ping` heartbeats. |
| `POST /audio/mic-test/start` & `POST /audio/mic-test/stop` | Token | Opens temporary mic test stream broadcasting real-time `session_type: "mic_test"` RMS/bands to `/assistant/voice-stream` for Dashboard/Onboarding calibration. |
| `POST /assistant/audio/decrypt` | Token | Decrypts `AFV2` DPAPI AES-256-GCM `.enc` audio recordings on-demand and returns base64 WAV to Electron main for in-memory `<audio>` playback or `.wav` export. |
| `POST /assistant/vault/cleanup` | Token | Executes `db.cleanup_audio_vault()` (orphan `.enc` pruning, retention expiry, SQLite WAL checkpoint & `VACUUM`). |
| `POST /assistant/query-stream` | Token | Executes multimodal AI agent loop streaming incremental NDJSON events (`status`, `thinking`, `response`, `intel`, `approval_required`, `final`) to Electron `assistant-stream-event`. |
| `POST /assistant/approval/resolve-stream` | Token | Resumes a paused AI tool execution queue after user clicks **Allow Run**, **Edit**, or **Deny**, streaming remaining tool/synthesis events as NDJSON. |
| `POST /assistant/conversations/*` | Token | Lists, loads, renames, pins, deletes, or clears persistent SQLite chat threads (`list`, `get`, `rename`, `pin`, `delete`, `clear`). |
| `POST /reload-config`, `/pill/preview`, `/system/suspend`, `/system/resume`, `/shutdown` | Token | Triggers live daemon config reload, FloatingPill visual preview, OS sleep/wake audio recovery, or coordinated shutdown. |
| `POST /livetalk/*` & `GET /livetalk/stream` | Token | Controls real-time LiveTalk sessions (`start`, `stop`, `mute`, `speaker-mute`, `speed`, `voice`, `model`, `policy`, `text`, `new-chat`, `approval`, `client-state`) and streams live NDJSON captions/status/audio events. |
| `GET/POST /desktop/*` | Token | Authenticated Per-Monitor DPI automation router (`inspect`, `windows`, `launch`, `act`, `seq`, `camera`, `clipboard`, `livetalk`) consumed by `mcp_desktop.py` and `flow.ps1`. |

### 3.2 Daemon → Electron Assistant Bridge (`127.0.0.1:48199`)
[`startAssistantBridgeServer()`](../ui/main.js#L1519) listens on `127.0.0.1:48199` so `daemon.py`'s `notify_assistant_bridge()` can push unsolicited native-hook events back into Electron:
- `action: "voice-state"` -> updates `isDaemonRecording`, shows `assistantWindow` without stealing keyboard focus (`showAssistantWindow(false)`), and pushes `assistant-voice-state` (`recording` / `idle`).
- `action: "summon"` -> brings AI panel forward and focuses `#assistant-input` (`assistant-focus-prompt`) on quick `< 320ms` hotkey tap.
- `action: "query"` -> delivers finalized spoken AI query text (`assistant-voice-query`) straight into the floating AI chat input pipeline.
- `action: "capture-screenshot"` -> asks Electron main to perform `captureCleanScreenshot()` (`WDA_EXCLUDEFROMCAPTURE` + `desktopCapturer`) on behalf of backend tool calls.
- `action: "show-dashboard"`, `"check-updates"`, `"quit"` -> coordinates tray menu actions and graceful synchronized teardown.

### 3.3 Continuous Voice Telemetry Loop (`startDaemonVoiceStream`)
[`startDaemonVoiceStream()`](../ui/main.js#L1146) holds an HTTP keep-alive connection to `GET 127.0.0.1:48198/assistant/voice-stream`, parsing newline-delimited JSON frames and broadcasting every `type === 'voice'` frame via `sendToAllWindows('assistant-voice-level', evt)` to drive:
- The 7 linear voice-reactive sound bars in `ui/assistant.html` (flat when silent, proportional to real RMS/FFT energy when speaking), and
- The **Live Microphone Meter** bars & RMS/gate readouts (`#mic-test-bars`, `#ob-mic-bars`) during calibration.

---

## 4. Antigravity Language Server Discovery, Auth Validation & Protocol

All communication with Google Antigravity is routed by [`llm_refiner.py`](../llm_refiner.py) and [`assistant_service.py`](../assistant_service.py) over **HTTPS over `127.0.0.1`** using `application/grpc-web+json` framing.

### 4.1 Read-Only Local Authentication State (`state.vscdb`)
1. [`get_antigravity_local_auth_state()`](../llm_refiner.py#L293) inspects `%APPDATA%\Antigravity\User\globalStorage\state.vscdb` and `%APPDATA%\Antigravity IDE\User\globalStorage\state.vscdb` in strict read-only SQLite URI mode (`file:<path>?mode=ro`), stat-cached by `(mtime_ns, size)`.
2. It reads `ItemTable WHERE key = 'antigravityAuthStatus'` and checks `email` / `apiKey`, computing a 16-char non-secret SHA-256 fingerprint (`fingerprint`).
3. If `state.vscdb` is present without an active email or API key, `signed_in` resolves to `False`. Both `daemon.py` and `quota_service.py` immediately invalidate any cached standalone LS, return `_signed_out_quota_response()`, clear displayed username/email/quotas, and block stale account carryover.

### 4.2 Fast Multi-Tier Server Discovery
[`_probe_running_servers()`](../llm_refiner.py#L985) locates the active Language Server in priority order:
1. **Live Hub JSON Files (`_find_running_hub_servers`)**: Scans `hub_*.json` under `%USERPROFILE%\.gemini\antigravity\daemon\` and `.gemini\antigravity-ide\daemon\` first (zero full-process scan overhead), validates the PID is a live `language_server` binary via `psutil.Process(pid)`, prefers `--host_bridge_url` desktop hubs, and probes `https://127.0.0.1:<httpsPort>` with `0.45s` timeout.
2. **Parallel Loopback & Auth Probe (`_probe_first_reachable_port`)**: For process-discovered or cached ports, performs an `0.08s` raw TCP connect filter (`_is_loopback_tcp_open`) first, then fans out concurrent TLS CSRF verification across `_PROBE_POOL` (`6` threads).
3. **Standalone Subprocess Fallback (`start_language_server_process`)**: When Antigravity is installed (`detect_antigravity_installation()`), searches `LOCALAPPDATA` / `PROGRAMFILES` / HKCU+HKLM uninstall registry for `language_server.exe`, picks an open port (`57071+`), generates a UUID `csrf_token`, sets `--disable_telemetry=true`, `GOGC=50`, `GOMEMLIMIT=128MiB`, and launches hidden (`CREATE_NO_WINDOW | DETACHED_PROCESS`) only when user is authenticated.

### 4.3 Wire Framing & Pooled Keep-Alive TLS
- Every RPC posts to `https://127.0.0.1:<port>/exa.language_server_pb.LanguageServerService/<Method>` using headers:
  - `content-type: application/grpc-web+json`
  - `x-grpc-web: 1`
  - `x-codeium-csrf-token: <token>`
- Payloads are framed in a 5-byte gRPC-Web envelope (`make_grpc_web_frame`): `1 byte flag (0x00 data / 0x80 trailer)` + `4-byte big-endian uint32 payload length` + UTF-8 JSON body.
- [`_borrow_tls_conn()`](../llm_refiner.py#L94) maintains thread-local keep-alive `http.client.HTTPSConnection` sockets (45s max idle) to eliminate repeated TLS handshake overhead across streaming ASR, unary queries, and status heartbeats.
- Meanwhile, daemon background thread `_connection_watcher()` checks `state.vscdb` and `hub_*.json` stats every `0.30s` (with a `2.5s` RPC alive check) so account logins, switches, sign-outs, and IDE restarts synchronize almost instantaneously.

---

## 5. End-to-End Voice Dictation & Transcription Pipeline

### Step 1: Global Hotkey Interception (`HotkeyManager`)
`HotkeyManager` ([`daemon.py`](../daemon.py#L1180)) listens via low-level Windows hooks and Win32 `GetAsyncKeyState` validation for:
- **Dictate Push-to-Talk** (`windows+alt`), **Dictate Toggle** (`windows+alt+h`), **AI Assistant Push-to-Talk / Quick-Tap** (`windows+ctrl`), **AI Toggle** (`windows+ctrl+h`), **Quick-Paste Last** (`alt+v`), and **Undo Last Paste** (`alt+z`).
- If Electron signals `setKeyRecordingActive(true)` while the user is configuring a shortcut in Settings or Onboarding, the hotkey dispatcher pauses triggers cleanly.
- If user clicks the close button on `ui/assistant.html` while `active_session_type == "ai"`, active voice capture stops automatically.

### Step 2: Instant Session Open, Media Ducking & Context Probe (`start_session`)
When triggered, [`DictationDaemon.start_session()`](../daemon.py#L2312) performs sub-20ms startup:
1. Stops any running calibration mic test (`stop_mic_test()`).
2. Runs a fast readiness check (`< 0.3ms` using cached auth signature + `3.0s` alive window); only invokes full `ensure_connected(auto_start=True)` if stale or offline, falling back to `offline_capture = True` if Antigravity is offline and `enable_offline_fallback` is enabled with Whisper/System.Speech ready.
3. Reads fast Win32 foreground window metadata (`system_context.get_fast_foreground_app_info()`) without blocking on slow COM/UIA calls.
4. Opens `sounddevice.InputStream` immediately (attempting cached `(device, sr, channels)` spec `_cached_mic_spec` first for ~12ms mic open, using `40ms` frames).
5. Launches in parallel:
   - Acoustic start chime (`winsound`),
   - **Focus Audio Ducking** (`audio_focus.get_controller().acquire()` — pauses media via Windows SMTC and mutes background app WASAPI sessions without altering Master Volume),
   - Shows [`FloatingPill`](../pill.py) (or updates `ui/assistant.html` voice bar if `session_type == "ai"`),
   - Background `SessionUIA` thread calling `system_context.get_active_system_context(..., timeout_ms=160.0)` to extract focused element text, caret geometry, and cursor surroundings while the user speaks.

### Step 3: Audio Callback DSP, Voice Calibration & Streaming ASR
Every `40ms` audio frame entering `audio_callback` runs through:
1. **Channel Fold & Live Equalizer (`_compute_voice_bands`)**: Downmixes stereo to mono and computes RMS energy + 7 FFT frequency bands gated cleanly against configurable `self.mic_noise_floor` (`0.0020`–`0.0250`; output is strictly `0.0` below noise floor so equalizer bars lie completely flat in silence). Pushes levels to `FloatingPill` (`set_audio_levels`) and throttled (`40ms`) to Electron SSE `/assistant/voice-stream`.
2. **Stateful Continuous DSP ([`AudioDSP.process()`](../dsp_pipeline.py#L48))**:
   - Exponential IIR DC-offset removal (`0.90 * prev + 0.10 * mean`) eliminating block-edge DC pops.
   - Phase-continuous 15-tap Hann-windowed sinc FIR anti-alias filtering + `48kHz -> 16kHz` decimation maintaining `_fir_tail` (`14` samples) and `_decim_phase` across chunk borders (with linear interpolation fallback for arbitrary rates).
   - Smooth asymptotic soft-knee `tanh` limiter above `0.88` at `1.35x` gain -> quantized to little-endian signed 16-bit PCM (`int16`).
3. **Concurrent ASR Transport**:
   - `connect_and_listen()` opens a streaming POST to `/StreamAudioTranscription` carrying `mimeType: "audio/pcm;rate=16000"`, `preCursorText`, and `cascadeId`.
   - Upon receiving `"ready"` (`sessionId`), `sender_worker()` drains `audio_queue` coalescing PCM chunks up to `32KB` per HTTP frame, base64-encodes the PCM batch, and POSTs monotonically numbered frames to `/SendAudioChunk` over a persistent pooled `HTTPSConnection`.
   - Incoming `"transcription"` messages update [`TranscriptAccumulator`](../accumulator.py#L5) (`isFinal` finalized segments vs rolling `current_partial`, deduplicating overlapping 1–6 word boundary repeats via `merge_segments()`). When Conformer emits `"complete"` after a long pause while recording continues, the accumulator finalizes current clauses and transparently opens a new stream segment with accumulated text as `preCursorText`.

### Step 4: Release, Trailing Window & Zero-Loss / Offline Recovery (`stop_session`)
Upon release (`stop_session()` in [`daemon.py`](../daemon.py#L2789)):
1. Sets pill state to `"processing"`, zeroes equalizer bars, plays stop chime, sleeps configurable `stop_trailing_ms` (`150`–`500ms`, default `250ms`) so ending syllables are captured, closes the microphone cleanly (`is_recording = False`), and restores background audio focus (`audio_focus.restore()`).
2. Enqueues one `5120`-byte (`160ms`) silence pad + `None` sentinel, waits briefly for `SessionUIA` (`150ms`) and `sender_worker` (`1.2s`), POSTs `/EndAudioSession`, and waits up to `2.0s` for stream close.
3. **Zero-Loss Discrepancy Check**: If live streaming yielded `0` text on `>8KB` PCM, or fewer words than `0.7 words/sec` on recordings `>= 4.5s`, invokes [`batch_transcriber.transcribe_audio_batch()`](../batch_transcriber.py), which splits long audio at natural `100ms` RMS silence valleys (`find_audio_split_points`) and transcribes segments concurrently—or delegates to [`offline_fallback.transcribe_pcm_offline()`](../offline_fallback.py) (`faster_whisper` `tiny.en` -> hidden PowerShell Windows `System.Speech.Recognition`) if cloud ASR is unreachable.

### Step 5: Deterministic Cleanup, Macros, Per-App Profiles & AI Polish
When `final_text` is non-empty:
1. [`format_transcript()`](../formatter.py#L271) applies custom symbol/casing vocabulary (`apply_vocabulary`) and (if `enable_voice_commands` is true) [`apply_voice_commands()`](../formatter.py) converting spoken directives (`scratch that`, `new paragraph`, `new line`, `bullet point`).
2. `db.expand_macro_text()` expands triggered speech macros interpolating `{date}`, `{time}`, `{datetime}`, `{clipboard}`, and `{cursor}`.
3. **Dual-Lane Split**:
   - **AI Lane (`session_type == "ai"`)**: Dispatches `notify_assistant_bridge("query", final_text)` to Electron port `48199` so `ui/assistant.html` immediately submits the spoken prompt, and saves the entry with `session_type="ai"` asynchronously.
   - **Dictation Lane (`session_type == "dictate"`)**: Evaluates `db.resolve_app_profile(app_name, window_title, cfg)` (overriding `enable_ai_polish` / `ai_preset_mode` for matching Code, Docs, or Chat apps), then runs [`llm_refiner.process_dictation_output()`](../llm_refiner.py#L1958):
     - Always produces a deterministic cleaned transcript first via `formatter.cleanup_transcript()` (removing fillers, stutters, repeated words, normalizing metrics/currencies, fixing punctuation spacing while preserving IPs/filenames/CamelCase, unless bypassed for a verbatim expanded speech macro).
     - When AI polish is **OFF**, this deterministic cleaned transcript (plus automatic Hinglish/English conversion if Devanagari Hindi is present) is what gets pasted.
     - When AI polish is **ON**, the cleaned transcript (rather than noisy raw ASR text) is passed inside `prompts.build_context_envelope` (scrubbed via `crypto_audio.redact_secrets()` when enabled) to `polish_with_gemini()` -> `GetModelResponse`, retrying up to 2 live fallback models and falling back to `_fallback_cleanup()` on failure.
     - If `smart_cursor_formatting` is enabled, `system_context.adjust_text_for_cursor_context()` fixes leading space and sentence casing based on trailing characters before the cursor.

### Step 6: Insertion & Background Encryption Persistence
1. [`system_context.paste_cleanly(text, mode)`](../system_context.py) injects text immediately according to `paste_insertion_mode`:
   - **`unicode` / eligible `auto`**: [`type_unicode_text()`](../system_context.py#L508) encodes text to UTF-16LE code units and injects hardware keyboard scan events with `KEYEVENTF_UNICODE` (`0x0004`) via Win32 `SendInput` in `64`-character batches—never touching the user's clipboard.
   - **`clipboard` fallback**: [`_capture_clipboard_snapshot()`](../system_context.py) snapshots safe non-delayed clipboard formats (`CF_UNICODETEXT`, `CF_HDROP`, HTML/RTF, etc.), writes `text`, sends synthetic `Ctrl+V`, waits briefly, and restores the prior clipboard snapshot via `_restore_clipboard_snapshot()`.
   - Stores undo history so `Alt+Z` triggers `trigger_undo_last_paste()` cleanly.
2. In a daemon thread, `db.save_dictation()` writes the transcript into SQLite (`AFV2T:` DPAPI AES-256-GCM encrypted if `encrypt_text_history` is enabled) and encrypts `recorded_pcm` into `%APPDATA%\AntigravityFlow\recordings\<id>.enc` (`AFV2` header).

---

## 6. AntigravityFlow AI Multimodal Agent Pipeline (`assistant_service.py`)

### 6.1 Streaming Query Execution (`/assistant/query-stream`)
1. The user types, clicks a pinned snippet chip, pastes/attaches an image, or speaks a query into `ui/assistant.html`.
2. `ui/assistant.html` -> `window.api.queryAssistant` -> Electron IPC `'query-assistant'` -> opens streaming `POST 127.0.0.1:48198/assistant/query-stream`. Every NDJSON line is relayed live to `assistant.html` (`assistant-stream-event`), showing stage transitions (`Analyzing...`, `Capturing Screen...`, `Running tool...`, `Thinking`, `Tool Audit Step`).
3. If Screen Vision is requested and permitted (`enable_screen_vision`), `assistant_service` obtains a crisp screenshot via `notify_assistant_bridge("capture-screenshot")` -> Electron's [`captureCleanScreenshot()`](../ui/main.js#L1396) (which temporarily sets `WDA_EXCLUDEFROMCAPTURE` display affinity via `setContentProtection(true)` so AntigravityFlow overlays vanish from captures cleanly without flickering, grabs `1920x1080` or `1280x720` via `desktopCapturer`, and optionally extracts OCR text).

### 6.2 Multi-Turn Tool Loop & Human-in-the-Loop Risk Guardrails
1. [`call_model_with_cascade()`](../assistant_service.py#L1735) formats multi-turn history (`GET_MODEL_RESPONSE_MESSAGE_ROLE_USER`, `MODEL`, `TOOL`), preserves encrypted `thinkingSignature` across turns (auto-stripping stale cross-family signatures if `grpcStatus == "3"`), passes `tools` + `thinkingLevel`, and calls `GetModelResponse`.
2. Returned `toolCalls` enter [`_run_assistant_agent_loop()`](../assistant_service.py#L2028), checking `classify_action_risk()` against `ai_execution_mode`:
   - `unrestricted`: executes directly.
   - `review_dangerous`: executes read/safe inspection tools silently, pauses with `approval_required` (`_pause_for_human_approval` stored in `_PENDING_APPROVALS`) whenever a mutating/destructive action (registry edits, deletion, elevated scripts, process kill, `write_file`, etc.) is detected.
   - `always_ask`: requires approval before every mutating command/script/app launch.
3. Subprocess tools run with hidden Win32 window flags (`CREATE_NO_WINDOW`) up to `command_timeout_seconds` (`30s` default); stdout/stderr pass through `crypto_audio.redact_secrets()` before returning to the model or saving into SQLite.
4. When the user clicks **Allow Run**, **Edit & Run**, or **Deny** in `ui/assistant.html`, IPC `'resolve-assistant-approval'` POSTs to `/assistant/approval/resolve-stream`, resuming the exact remaining `pending_tool_queue` and subsequent model turns.
5. Completed turns persist via `db.save_assistant_turn()` (with `AFV2T:` encryption on `last_preview`, `content`, and `thinking` when `encrypt_text_history` is enabled) so chats appear in the Continue-Chat drawer and cross-session reloads.

### 6.3 Neural Voice Replies & Barge-In (`edge_tts_service.py`)
When enabled (`tts_enabled` / `tts_auto_speak_voice`), assistant paragraphs synthesize via `edge_tts_service.py` (WebSocket neural TTS with normalized `tts_rate` + SHA-256 disk/memory cache and multi-attempt retries; falling back cleanly to offline Windows `System.Speech.Synthesis` WAV generation via `offline_fallback.synthesize_wav_offline()`). Typing or triggering voice capture immediately fires barge-in cancellation on the renderer audio queue.

---

## 7. Cryptographic Vault, Storage & Diagnostics Security

| Protection Layer | Implementation | Details |
|---|---|---|
| **Master Vault Key** | [`crypto_audio.py`](../crypto_audio.py) | 32-byte AES-256-GCM key wrapped by Windows User-Scoped DPAPI (`CryptProtectData` with `CRYPTPROTECT_UI_FORBIDDEN` & entropy `AntigravityFlow.AudioVault.MasterKey.v2`), persisted at `%APPDATA%\AntigravityFlow\vault_key.dpapi` (survives app reinstalls under the same Windows account). |
| **Encrypted Audio Vault** | `recordings/<id>.enc` | Header `b"AFV2"` (`VAULT_MAGIC_V2`, also bound as AES-GCM AAD) + 12-byte random `nonce` + AES-256-GCM authenticated ciphertext + tag. Legacy unprefixed v1 AES-256-CBC files remain decryptable seamlessly. |
| **Encrypted SQLite Text Vault** | [`db.py`](../db.py) | When `encrypt_text_history` is active, new `dictations.text`, `assistant_conversations.last_preview`, and `assistant_messages.content` / `thinking` are encrypted with `protect_text()` (`AFV2T:` + base64 nonce/ciphertext). Read paths (`get_history`, `search_history`, `list_assistant_conversations`, `get_assistant_conversation`) transparently unprotect rows in Python so search and UI remain seamless. |
| **Pre-Flight Secret Redaction** | [`redact_secrets()`](../crypto_audio.py), [`prompts.py`](../prompts.py), [`assistant_service.py`](../assistant_service.py), [`main.js`](../ui/main.js) | Masks `Authorization: Bearer ...`, `x-codeium-csrf-token` / `x-antigravityflow-token`, JWTs (`eyJ...`), `sk-`/`ghp_`/`gho_`/`github_pat_`/`AIza`/`AKIA` tokens, and `.env` `PASSWORD`/`SECRET`/`TOKEN`/`API_KEY` assignments before prompts, command output, or **Export Redacted Diagnostics (.zip)** leave local storage. |

---

## 8. Auto-Updater & CI Release Delivery (`ui/updater.js`)

1. **Zero-API CDN-First Update Discovery ([`tryZeroApiReleaseDiscovery`](../ui/updater.js#L506))**:
   - **Stable channel**: fetches `https://github.com/AryansDevStudios/AntigravityFlow/releases/latest/download/update-manifest.json` directly through GitHub's release CDN without consuming `api.github.com` rate-limit quota, caching the HTTP `ETag` (`If-None-Match` -> `304 Not Modified`).
   - **Beta channel**: polls `releases.atom`, picks the latest tag, and loads that tag's `update-manifest.json`.
   - **Fallback**: conditional ETag-cached `api.github.com` release lookup only if CDN discovery fails.
2. **Integrity Verification & Staged Install**: Selects the matching architecture executable (`x64`, `arm`, `x32`), verifies its SHA-256 digest against `update-manifest.json` / `SHA256SUMS.txt`, streams download progress to `index.html` & `assistant.html`, and applies the update either immediately via **Restart & Install** or cleanly on app exit (`auto_install_on_quit`).

---

## 9. Native Full-Duplex Antigravity LiveTalk (`livetalk_service.py`, `ui/livetalk_ws.js`)

1. **Hotkey & Window Activation (`Win + Alt + L`)**: Triggers Electron's `showLiveTalkWindow()` / daemon `livetalk_manager`, displaying the translucent non-stealing LiveTalk overlay ([`ui/livetalk.html`](../ui/livetalk.html)) protected with `WDA_EXCLUDEFROMCAPTURE` (`setContentProtection(true)`).
2. **Workspace, MCP Registration & Concurrent Discovery**:
   - `_preload_and_connect()` in `daemon.py` and `LiveTalkManager.start()` pre-warm `%APPDATA%\AntigravityFlow\livetalk_workspace` (`flow.ps1`, `AGENTS.md`, `.agent/rules/desktop-live.md`, cache-gated on vocabulary/macro stats) and merge `"antigravityflow_desktop"` cleanly into `~/.gemini/config/mcp_config.json` and `~/.gemini/antigravity/mcp_config.json`, firing `RefreshMcpServers` when needed.
   - `_discover_voice_server()` probes cached or candidate Antigravity Language Server `/voice/health` endpoints concurrently via `ThreadPoolExecutor` and creates/reuses a Cascade trajectory via `StartCascade` + `UpdateConversationAnnotations` (`AGENT_PERMISSION_PRESET_*`).
3. **Full-Duplex `/voice/ws` Streaming**:
   - **Browser-AEC Client Path (`ui/livetalk.html` -> `ui/livetalk_ws.js`)**: Captures `16 kHz` WebAudio microphone PCM with Acoustic Echo Cancellation and relays `VoiceClientMessage` binary protobuf frames directly over `DirectVoiceWsClient` (`wss://127.0.0.1:<port>/voice/ws`, subprotocol `jetski-voice-proto`), receiving `24 kHz` `voice_audio`, `clear_audio` barge-in, `voice_transcript`, `user_speech` (normalized via user vocabulary hints), and `audio_timing`.
   - **Daemon Mic Fallback**: Opens `sounddevice` input through `AudioDSP` when browser capture is unavailable.
4. **Adaptive Cascade Thinker Watcher**: `_cascade_step_watcher()` polls `GetCascadeTrajectorySteps` adaptively (`0.22s` when running/waiting, `0.44s` post-activity, `0.88s` idle) to broadcast real-time thinking traces, tool execution rows, written Cascade Markdown replies (`AGMarkdown`), and inline approval requests resolved via `HandleCascadeUserInteraction`.

---

## 10. Stdio MCP Desktop Server & Per-Monitor DPI UIA Engine (`mcp_desktop.py`, `desktop_control.py`)

1. **Zero-Dependency Stdio MCP Server (`daemon.py --mcp-desktop`)**:
   - Boots in `< 20ms` before heavy runtime imports (`mcp_desktop.serve_stdio()`), maintaining a persistent keep-alive `HTTPConnection("127.0.0.1", 48198)` authenticated via `bridge.token`.
   - Exposes `desktop_inspect`, `desktop_click`, `desktop_type`, `desktop_seq`, `desktop_launch`, `desktop_window`, `desktop_camera`, and `desktop_livetalk`, returning inline `ImageContent` (`mimeType: "image/jpeg"`) directly in `tools/call` outputs and collapsing multi-step workflows (e.g., `desktop_click(name=..., text=..., press_enter=True, inspect_after=True)`) into a single LLM round-trip.
2. **Single-Pass UIA & Zero-Copy Visual Grounding (`desktop_control.py`)**:
   - `focus_window()` uses a `< 1ms` foreground check before scanning windows and uses `AllowSetForegroundWindow`, `GA_ROOTOWNER`, UWP child PID matching, thread input attachment, and `SwitchToThisWindow`.
   - `get_ui_elements()` resolves target `HWND` via `list_open_windows()` -> `auto.ControlFromHandle()`, collecting both interactive elements and fallback text nodes in one bounded `collections.deque` BFS (`click_ui_element()`).
   - `capture_annotated_screen()` runs `assistant_service.capture_screen(..., write_disk=False, include_b64=False, return_image=True)` in parallel with UIA extraction, crops cleanly when `window_only=True` while preserving true global `0..1000` cyan grid ticks and Set-of-Mark coordinates, and encodes JPEG bytes directly in RAM (`io.BytesIO`).
   - Enforces safety invariants across all input calls: self-foreground guard blocking accidental pasting into AntigravityFlow Live, blind `Alt+F4` rejection in favor of `WM_CLOSE` (`close_window`), and `flow.ps1` raw JSON array passthrough avoiding PowerShell 5.1 `{"value": [...]}` wrapping.
