# AGENTS.md — AI Coding Assistant Guide for AntigravityFlow

> **Purpose**: Fast-start map for any AI agent working on **AntigravityFlow** so you do **not** have to re-analyze the codebase from scratch. Read this file and [`docs/ARCHITECTURE_AND_DATAFLOW.md`](docs/ARCHITECTURE_AND_DATAFLOW.md) before doing broad file discovery.

---

## 1. Current Baseline & Quick Orientation

- **Current Version**: `3.0.1` (`v3.0.1`)
- **Primary OS / Runtime**: Windows 10 / 11 (`x64`, `arm64`, `ia32`)
- **Architecture**: Hybrid Python background daemon + Electron desktop UI + Google Antigravity local Language Server (`language_server.exe`) over `127.0.0.1`.
- **Deep Technical Reference**: [`docs/ARCHITECTURE_AND_DATAFLOW.md`](docs/ARCHITECTURE_AND_DATAFLOW.md) (full startup -> IPC -> audio DSP -> gRPC-Web -> tool execution -> DPAPI vault -> auto-updater dataflow).
- **Local RPC Method Catalog**: [`docs/API_CATALOG.md`](docs/API_CATALOG.md).

---

## 2. File & Module Map (No Root-Scanning Needed)

| File | Responsibility |
|---|---|
| [`daemon.py`](daemon.py) | Single-instance Windows mutex (`AntigravityFlow_Daemon_SingleInstance_Mutex`), global low-level hotkeys (`HotkeyManager`), `sounddevice` mic stream + `start_mic_test()`, authenticated HTTP server on `127.0.0.1:48198` (`/health`, `/status`, `/assistant/*`, `/audio/mic-test/*`, `/reload-config`), tray icon (`pystray`), dictation `start_session()`/`stop_session()`, and CLI JSON subcommands. |
| [`llm_refiner.py`](llm_refiner.py) | Auth detection (`state.vscdb` `ItemTable["antigravityAuthStatus"]` read-only), `hub_*.json` & parallel loopback discovery (`_PROBE_POOL`), standalone `language_server.exe` launcher, pooled TLS keep-alive gRPC-Web JSON client (`/exa.language_server_pb.LanguageServerService/*`), `call_model_response()`, `polish_with_gemini()`. |
| [`assistant_service.py`](assistant_service.py) | Multimodal agent loop (`_run_assistant_agent_loop`), `GetModelResponse` with encrypted `thinkingSignature` preservation, zero-copy `capture_screen(..., return_image=True)`, risk classifier & human approval queue (`unrestricted` / `review_dangerous` / `always_ask`), silent `CREATE_NO_WINDOW` PowerShell/Python execution + `redact_secrets()`, web search, live model catalog discovery. |
| [`livetalk_service.py`](livetalk_service.py) | Real-time native Antigravity `/voice/ws` client engine (`LiveTalkManager`, `jetski-voice-proto` protobuf framing, `16kHz` up / `24kHz` down PCM, voice personas `Fola`..`Zephyr`, `clear_audio` barge-in, `StartCascade`, `SendUserCascadeMessage`, `HandleCascadeUserInteraction`, adaptive `_cascade_step_watcher`, vocabulary ASR hints, safe `ensure_livetalk_mcp_registered()`, and `flow.ps1` CLI helper sync). |
| [`desktop_control.py`](desktop_control.py) | Per-Monitor DPI Windows desktop engine: single-pass `ControlFromHandle` UIA element lookup & zero-screenshot `click_ui_element()`, zero-copy RAM `capture_annotated_screen()` with `0..1000` cyan grid + Set-of-Mark boxes & `window_only` cropping, multi-step `run_desktop_sequence()`, detached `launch_app_and_focus()`, `SendInput` mouse/drag/scroll/hotkeys, WebRTC camera probing hook, self-foreground guard, and blind `Alt+F4` protection. |
| [`mcp_desktop.py`](mcp_desktop.py) | Zero-dependency stdio JSON-RPC 2.0 MCP server (`antigravityflow_desktop`, launched via `daemon.py --mcp-desktop`), connecting over persistent HTTP (`127.0.0.1:48198` + `bridge.token`), returning inline JPEG `ImageContent` screenshots and supporting compound 1-turn `desktop_click` / `desktop_type` calls. |
| [`system_context.py`](system_context.py) | Sub-millisecond Win32 foreground window lookup, bounded COM/UIA context extraction (`160ms`), cursor-aware spacing/case (`adjust_text_for_cursor_context`), zero-clipboard Win32 `SendInput` Unicode typing (`KEYEVENTF_UNICODE`), multi-format clipboard snapshot/restore (`_capture_clipboard_snapshot`), and `Alt+Z` undo. |
| [`crypto_audio.py`](crypto_audio.py) | Windows User-Scoped DPAPI (`vault_key.dpapi`, survives reinstalls) wrapping 32-byte `AESGCM` master key, `AFV2` binary audio encryption (plus v1 CBC backward compatibility), `AFV2T:` text vault encryption (`protect_text`/`unprotect_text`), and `redact_secrets()` regex scrubber. |
| [`db.py`](db.py) | Thread-local pooled SQLite vault (`%APPDATA%\AntigravityFlow\flow.db`), `DEFAULT_CONFIG`, `DEFAULT_APP_PROFILE_RULES`, atomic `config.json` read/write with stat cache, encrypted dictation & assistant conversation CRUD with transparent decrypted search, macros, vocabulary, `resolve_app_profile()`, and `cleanup_audio_vault()`. |
| [`dsp_pipeline.py`](dsp_pipeline.py) | `AudioDSP`: continuous IIR DC removal, 15-tap Hann sinc phase-continuous FIR `48kHz -> 16kHz` decimation, soft-knee `tanh` limiter (`0.88` knee, `1.35x` gain) -> `int16` PCM. |
| [`accumulator.py`](accumulator.py) | `TranscriptAccumulator`: preserves multi-clause finalized segments and merges streaming ASR segments cleanly across pauses (up to 6-word boundary overlap deduplication). |
| [`batch_transcriber.py`](batch_transcriber.py) | Zero-loss recovery splitting >30s PCM at RMS silence valleys (`find_audio_split_points`) and transcribing via parallel workers. |
| [`offline_fallback.py`](offline_fallback.py) | Air-gapped fallback: local `faster_whisper` (`tiny.en` `int8`) or hidden PowerShell Windows `System.Speech.Recognition` (ASR) and `System.Speech.Synthesis` WAV (TTS). |
| [`formatter.py`](formatter.py) | Case/symbol-safe vocabulary rules, spoken formatting directives (`apply_voice_commands`: `new line`, `new paragraph`, `bullet point`, `scratch that`), number/unit normalizer, and deterministic `cleanup_transcript()`. |
| [`prompts.py`](prompts.py) | Dictation & Assistant system prompt presets + `build_context_envelope()` (automatically applies `redact_secrets()` when enabled). |
| [`quota_service.py`](quota_service.py) | Live account plan, rolling 5h/weekly quotas (`RetrieveUserQuotaSummary`, `GetUserStatus`) gated strictly on live auth state. |
| [`edge_tts_service.py`](edge_tts_service.py) | Edge Neural TTS async synthesis with retries, rate normalization, and SHA-256 disk/memory cache. |
| [`audio_focus.py`](audio_focus.py) | SMTC pause & WASAPI per-app mute focus ducking while dictating without touching Master Volume. |
| [`pill.py`](pill.py) | Floating native desktop equalizer indicator (`FloatingPill`, flat when idle, voice-reactive bands, customizable visibility/layout/blur/opacity/accent). |
| [`retranscribe.py`](retranscribe.py) | Re-transcribes stored encrypted recordings on demand. |
| [`ui/main.js`](ui/main.js) | Electron Main: `DEFAULT_APP_CONFIG`, HKCU Registry Run autostart (`setSystemAutostart`), `bridge.token` handshake (`initBridgeTokenOnStartup`), daemon process supervisor (`ensureDaemonRunning`), NDJSON `/assistant/voice-stream` & `/livetalk/stream` relays, `DirectVoiceWsClient`, HTTP callback bridge on `127.0.0.1:48199`, `WDA_EXCLUDEFROMCAPTURE` screenshots, `WebRTC` webcam prober, production `ALLOW_DEVTOOLS` guard + native right-click context menu + closeable `artifact-preview.html` window (`hardenAppWindowWebContents`), sandbox/origin/permission hardening, IPC handlers, diagnostics `.zip` & CSV/MD exports. |
| [`ui/livetalk_ws.js`](ui/livetalk_ws.js) | Pure Node TLS direct `wss://127.0.0.1:<port>/voice/ws` client (`jetski-voice-proto` protobuf framing) relaying browser-AEC microphone PCM & server 24kHz voice audio cleanly without Python relay overhead. |
| [`ui/markdown_helper.js`](ui/markdown_helper.js) | Shared `window.AGMarkdown` Markdown/KaTeX/table/syntax-highlighting utility used by Dashboard AI Chat, Floating AI Assistant, LiveTalk details, and Artifact Preview. |
| [`ui/updater.js`](ui/updater.js) | Zero-API CDN manifest (`update-manifest.json` / `releases.atom`) + ETag (`304`) GitHub API fallback + SHA-256 check (`SHA256SUMS.txt`) + staged install. |
| [`ui/preload.js`](ui/preload.js) | Sandboxed `window.api` `contextBridge` (uses ONLY `require('electron')`—do NOT add Node built-ins like `fs`/`path` here because `sandbox: true` is enforced). |
| [`ui/icons.js`](ui/icons.js) | Centralized SVG icon registry (`hydrateIcons`, `uiIcon`); never replace icons with raw emojis. |
| [`ui/index.html`](ui/index.html) | Main Dashboard (Dictations, AI Chat, LiveTalk launch, Insights, Vocabulary, Speech Macros, AI Policy, Dictation & Voice Studio, Pill Bar & Windows Settings, Privacy & Vault, Software Updates, and 8-step Quick Setup Wizard `#onboarding-modal`). Compiled CSS lives in [`ui/tailwind.css`](ui/tailwind.css). |
| [`ui/assistant.html`](ui/assistant.html) | Floating AI overlay: Continue-Chat SQLite history drawer, Pinned Prompt Snippets + popover, Policy & Appearance/Pill Bar/Dictation drawers, KaTeX/Marked code blocks + ▶ Run, Action Audit & inline approval buttons, selectable/copyable replies, and closeable attachment lightbox. |
| [`ui/livetalk.html`](ui/livetalk.html) | Floating Antigravity Live overlay (`Win+Alt+L`): full-duplex voice/AEC call stage, karaoke word-by-word captions, voice personas (`Fola`..`Zephyr`), speed (`0.75x`–`2x`), Cascade permission presets, Live Background Thinking & Step Peek pane, written Cascade Markdown drawer, transcript/details copy actions, and inline confirmation controls. |
| [`ui/artifact-preview.html`](ui/artifact-preview.html) | Native-framed closeable viewer window (`frame: true`, `Copy All`, Rendered/Source toggle, `Show in Folder`, `Esc`/Close `[X]`, selectable text) for clicked files & AI artifacts without hijacking frameless overlays. |
| [`tools/verify_index_html.py`](tools/verify_index_html.py) | Structural verifier checking required DOM IDs, CSP `<meta>` tags, zero fake wave animations, and balanced tags in HTML files. |
| [`tests/run_all_checks.py`](tests/run_all_checks.py) | Automated regression suite covering DPAPI vault/reinstall persistence, DB lookup/cleanup, bridge auth & log rotation, `SendInput`/Unicode batching, linear equalizer/VK hotkeys, fast discovery/UIA timeout, DSP/overlap/cursor/profiles/offline fallback/live pill, vault text encryption, secret redaction, voice directives, noise floor, and config completeness. |
| [`build_app.py`](build_app.py) & [`build_daemon.spec`](build_daemon.spec) | PyInstaller (`--onedir`) + `electron-builder` packaging configs. |

---

## 3. Critical Development Invariants (Avoid Common Pitfalls)

1. **Keep Config Defaults Synced in Two Places**: Every setting key in [`db.py`](db.py) (`DEFAULT_CONFIG`) MUST also exist with identical default value in [`ui/main.js`](ui/main.js) (`DEFAULT_APP_CONFIG`), plus verified in `tests/run_all_checks.py` when security/core settings change.
2. **Pre-Compiled Static Tailwind CSS**: Neither `index.html` nor `assistant.html` loads runtime Tailwind JIT. Whenever you add/change utility classes in HTML or inline JS templates, you MUST run `npm --prefix ui run build:css` to update [`ui/tailwind.css`](ui/tailwind.css).
3. **Renderer Sandbox Rules**: Both windows run with `sandbox: true` + `contextIsolation: true` + strict CSP (`default-src 'self'`).
   - Do NOT import Node modules (`fs`, `path`, `os`, `child_process`) inside `ui/preload.js`, `ui/index.html`, or `ui/assistant.html`.
   - Do NOT load external CDN scripts/styles in HTML; any new local localhost endpoint must fit `connect-src 'self' http://127.0.0.1:*`.
4. **Windows PyInstaller Bundling**: If you create a new Python module imported dynamically at runtime (inside functions or threads), add it to `hiddenimports` in [`build_daemon.spec`](build_daemon.spec) AND to the `py_compile` list in [`.github/workflows/build-windows.yml`](.github/workflows/build-windows.yml).
5. **Localhost Bridge Security**: All HTTP calls between Electron (`48199`) and Daemon (`48198`) MUST include `X-AntigravityFlow-Token` (read from `bridge.token` / `ANTIGRAVITYFLOW_BRIDGE_TOKEN`). Never relax Host/`Origin`/`Sec-Fetch-Site` rejections or return user identity on `/health`.
6. **Subprocess Windows**: Every Python `subprocess.run` / `Popen` call on Windows MUST set `CREATE_NO_WINDOW` (`0x08000000`) so black console windows never flash in front of the user.
7. **HTML Element & Script Checks**: After modifying `ui/index.html` or `ui/assistant.html`, update [`tools/verify_index_html.py`](tools/verify_index_html.py) if you add essential control IDs, and ensure all inline scripts parse cleanly via Node `vm.Script`.

---

## 4. Verification & Build Policy

- **Incremental tweaks & fine-tuning (default):** Apply targeted edits quickly and commit each completed change locally (see Section 5.1). Do **not** run `python build_app.py` or the full verification suite after small changes unless the user explicitly asks to verify, build, or prepare a release (run full checks & build at the end when requested).
- **Full verification (before push/release or when requested):** Run this complete chain after the final edit and confirm exit code `0`:

```powershell
npm --prefix ui run build:css
python -W error::SyntaxWarning -m py_compile daemon.py assistant_service.py audio_focus.py db.py llm_refiner.py quota_service.py edge_tts_service.py formatter.py retranscribe.py system_context.py batch_transcriber.py accumulator.py dsp_pipeline.py context_peeker.py desktop_control.py livetalk_service.py mcp_desktop.py pill.py prompts.py crypto_audio.py offline_fallback.py build_app.py tests/run_all_checks.py tools/verify_index_html.py
python tools/verify_index_html.py
python tests/run_all_checks.py
node --check ui/main.js
node --check ui/preload.js
node --check ui/icons.js
node --check ui/updater.js
node --check ui/markdown_helper.js
node --check ui/livetalk_ws.js
node -e "const fs=require('fs'), vm=require('vm'); for (const f of ['ui/index.html','ui/assistant.html','ui/livetalk.html','ui/artifact-preview.html']) { const html=fs.readFileSync(f,'utf8'); let idx=0; const re=/<script(?![^>]*src=)[^>]*>([\s\S]*?)<\/script>/gi; let m; while((m=re.exec(html))){ idx++; new vm.Script(m[1], {filename: f+'#'+idx}); } console.log('[OK]', f, 'inline scripts parsed:', idx); }"
```

---

## 5. Commit, Push & Release Policy

### 5.1 Commits
- **Commit locally after every change (do NOT push unless explicitly requested):** Stage touched source files and create a clean semantic commit whenever you complete a change/fix, while never pushing (`git push`) or publishing/tagging a release unless the user explicitly asks to push or release.
- **Never commit runtime/user/build artifacts**: keep `%APPDATA%\AntigravityFlow`, `data/`, `*.db*`, `bridge.token`, `*.dpapi`, `*.log`, `dist/`, `build/`, `node_modules/`, and temporary scratch files out of git.
- **Commit Message Convention** (Concise Imperative Semantic Prefixes):
  - `feat: ...` — new user-facing capability or backend module
  - `fix: ...` — bug fix, stability, or security hardening
  - `docs: ...` — documentation updates (`README.md`, `docs/*`, `AGENTS.md`)
  - `ci: ...` — GitHub Actions workflow adjustments
  - `release(vX.Y.Z): ...` — version bumps & `RELEASE_NOTES.md` right before tagging

### 5.2 Pushing & Automated CI Workflow Behavior ([`.github/workflows/build-windows.yml`](.github/workflows/build-windows.yml))
The CI workflow starts with an **`Evaluate Build & Release Triggers` (`gate`)** job that prevents unwanted builds and accidental releases:
- **Docs-only commits on `master`/`main` (`*.md`, `docs/**`, `.github/ISSUE_TEMPLATE/**`, `LICENSE`)**: `run_build=false`, `run_release=false` -> Windows builds and Release jobs are both skipped automatically.
- **Regular code commits / PRs on `master`/`main`**: `run_build=true`, `run_release=false` -> builds and verifies multi-arch Windows installers as workflow artifacts, **never** creates a GitHub Release.
- **Default branch**: Push normal work cleanly to `origin master` (`git push origin master`). Never force-push `master`.

### 5.3 Creating a New Release & Writing `RELEASE_NOTES.md`
Releases (`Publish Multi-Architecture GitHub Release`) happen **ONLY** when:
1. A tag matching `v*` (e.g., `v2.2.0`) is pushed to GitHub (`git push origin v2.2.0`), **OR**
2. A maintainer manually triggers **Actions -> `Build Windows Multi-Architecture Binaries & Installers` -> Run workflow** with **`Publish as GitHub Release` (`release_build`) = `true`**.

**Strict Release Checklist (Follow in exact order):**
1. **Bump Version Numbers Identically Across All 4 Files**:
   - [`ui/package.json`](ui/package.json): `"version": "X.Y.Z"`
   - [`ui/package-lock.json`](ui/package-lock.json): top-level `"version"` and root `packages[""].version` (do **not** alter dependency package versions inside lockfile!)
   - [`ui/index.html`](ui/index.html): fallback labels in `#upd-current-version` (`vX.Y.Z`) and `#about-app-version` (`vX.Y.Z PRODUCTION`)
   - [`ui/updater.js`](ui/updater.js): fallback string in `currentVersion` initialization (`'X.Y.Z'`)
2. **Update [`RELEASE_NOTES.md`](RELEASE_NOTES.md)** (**CRITICAL CI MATCH RULE**):
   - CI checks: ``(Get-Content "RELEASE_NOTES.md" -Raw) -match [regex]::Escape("## AntigravityFlow $tag")``
   - Your file **MUST** start with the exact heading `## AntigravityFlow vX.Y.Z` (e.g., `## AntigravityFlow v2.2.0`). If that exact header is missing, CI falls back to generic boilerplate notes.
   - Group notes cleanly into: Highlights / New Features, Stability & Security Fixes, and Architecture Download Links (`AntigravityFlow-Installer-X.Y.Z-x64.exe`, `AntigravityFlow-Setup-X.Y.Z-x64.exe`, `AntigravityFlow-Setup-X.Y.Z-arm.exe`, `AntigravityFlow-Setup-X.Y.Z-x32.exe`). Describe ONLY features and fixes verified in commits since the prior tag.
3. **Update Badges & Overview in [`README.md`](README.md)** (and [`CHANGELOG.md`](CHANGELOG.md) when appropriate) to match `vX.Y.Z`.
4. **Run the Full Section 4 Verification Suite** and ensure exit code `0`.
5. **Commit, Tag & Push**:
   ```powershell
   git add ui/package.json ui/package-lock.json ui/index.html ui/updater.js ui/tailwind.css RELEASE_NOTES.md README.md CHANGELOG.md
   git commit -m "release(vX.Y.Z): concise release summary"
   git tag -a vX.Y.Z -m "AntigravityFlow vX.Y.Z"
   git push origin master
   git push origin vX.Y.Z
   ```
6. **Verify Published Artifacts**: Monitor `gh run list -L 3` / `gh run watch <id>` and confirm `gh release view vX.Y.Z` lists `AntigravityFlow-Installer-X.Y.Z-x64.exe`, `AntigravityFlow-Setup-X.Y.Z-x64.exe`, `AntigravityFlow-Setup-X.Y.Z-arm.exe`, `AntigravityFlow-Setup-X.Y.Z-x32.exe`, `latest.yml`, `SHA256SUMS.txt`, and `update-manifest.json` cleanly (without `prerelease: true` unless `X.Y.Z-...` hyphenated tag).
