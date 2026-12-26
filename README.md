<div align="center">

# ⚡ AntigravityFlow

**Real-Time Voice Dictation, Encrypted Local Audio Vault & Multimodal AI Copilot for Google Antigravity on Windows**

[![Version](https://img.shields.io/badge/version-v3.1.0-amber?style=for-the-badge)](https://github.com/AryansDevStudios/AntigravityFlow/releases/tag/v3.1.0)
[![Platform](https://img.shields.io/badge/platform-Windows%20x64%20%7C%20ARM64%20%7C%20x86-0078D6?style=for-the-badge&logo=windows)](https://github.com/AryansDevStudios/AntigravityFlow/releases/latest)
[![Build](https://img.shields.io/github/actions/workflow/status/AryansDevStudios/AntigravityFlow/build-windows.yml?branch=master&style=for-the-badge&label=Windows%20Build)](https://github.com/AryansDevStudios/AntigravityFlow/actions/workflows/build-windows.yml)
[![License](https://img.shields.io/badge/license-MIT-emerald?style=for-the-badge)](LICENSE)

[Download Latest Release](https://github.com/AryansDevStudios/AntigravityFlow/releases/latest) · [Release Notes (v3.1.0)](RELEASE_NOTES.md) · [Technical Architecture & Dataflow](docs/ARCHITECTURE_AND_DATAFLOW.md) · [Changelog](CHANGELOG.md) · [API Catalog](docs/API_CATALOG.md)

</div>

---

## ✨ Overview

**AntigravityFlow** is a Windows desktop application pairing a low-latency **Python background dictation & automation daemon** with an **Electron dashboard & floating AI overlay**. It connects directly to your local authenticated Google Antigravity Language Server session for zero-overhead AI refinement, multimodal screen understanding, multi-step Windows automation, and Microsoft Edge Neural voice synthesis.

### Key Capabilities

- **🎙️ Dual-Lane Global Voice Engine**
  - **Dictation Lane**: Hold (`Win+Alt`) or toggle (`Win+Alt+H`) to dictate anywhere on Windows with context-aware cleanup, custom vocabulary replacement, spoken formatting directives (`"new line"`, `"new paragraph"`, `"bullet point"`, `"scratch that"`), speech macros, and per-app auto-profiles (**Code & Terminal**, **Docs & Email**, **Chat & Messaging**).
  - **Hindi Output Modes (`Hinglish` Default / `Devanagari` / `English`)**: Listens to spoken Hindi in Devanagari and writes natural **Hinglish** by default, or keeps full **Devanagari** (`देवनागरी`) or translates directly into **English** — backed by an offline Devanagari-to-Hinglish transliterator fallback (`formatter.py`).
  - **Clipboard-Safe Insertion**: Direct Unicode keystroke typing keeps copied screenshots, files, and rich formatting intact, with smart clipboard snapshot/restore fallback.
  - **AntigravityFlow AI Lane**: Hold (`Win+Ctrl`) to speak directly to the floating AI assistant, or quick-tap (`< 320ms`) to summon and focus the prompt input box.
  - **Quick-Paste & Undo Recovery**: Tap `Alt+V` anytime to re-paste your latest dictation, or `Alt+Z` to undo the last paste cleanly.
  - **Draggable Floating Pill & Live Transcription ([`pill.py`](pill.py))**: Real-time linear voice-reactive equalizer pill (flat when silent, drags freely across screen edges with horizontal/vertical auto-orientation, optional faint real-time live caption overlay, and full size/opacity/blur/accent customization).
  - **Offline Resilience ([`offline_fallback.py`](offline_fallback.py))**: Automatic fallback to local Whisper or Windows Speech Recognition / Speech Synthesis whenever cloud services are unreachable.

- **🚀 Guided 8-Step Quick Setup, Unlimited History & Accessibility ([`ui/index.html`](ui/index.html))**
  - **First-Launch Setup Wizard**: Guides new users through microphone testing & room noise presets, Hinglish/Devanagari/English output preference, hotkeys, AI cleanup style, character voice preview, screenshot resolution, retention limits, and vault encryption.
  - **Built-In AI Chat & Dictation Studio**: Full multi-turn **AI Chat** workspace synced with the floating AI panel, plus a dedicated **Dictation & Voice Studio** tab with Microsoft Edge Neural & instant on-device Windows SAPI voice selection and live previews.
  - **Unlimited Vault History, Retention & Accessibility**: Unlimited dictation storage with chronological date dividers and age/count retention rules, in-app toast notifications & confirmation modals, 3-level Dashboard Text Scale (`Ctrl` + `+`/`-`/`0`), reduced-motion support, keyboard shortcuts (`Ctrl+F`, `Ctrl+1..8`, `Esc`), live quota cards, CSV/Markdown exports, and redacted diagnostics (`.zip`).

- **🎙️ Native Full-Duplex Antigravity LiveTalk ([`livetalk_service.py`](livetalk_service.py), [`ui/livetalk.html`](ui/livetalk.html), [`ui/livetalk_ws.js`](ui/livetalk_ws.js))**
  - **Real-Time Gemini Live Experience (`Win + Alt + L`)**: Streams 16 kHz WebAudio AEC microphone audio directly to Antigravity's native local `/voice/ws` binary protobuf relay (`jetski-voice-proto`) and plays back 24 kHz Talker audio with instant `clear_audio` barge-in, karaoke-synchronized live captions, custom **Vocabulary ASR hints**, 10 selectable voice personas (`Fola`..`Zephyr`), speed control (`0.75x`–`2x`), Cascade permission presets (`Turbo`/`Auto`/`Default`/`Review`), Live Background Thinking & Step Peek, written Cascade Markdown drawer, and 1-click transcript copying.
- **⚡ Autonomous Desktop MCP Engine ([`mcp_desktop.py`](mcp_desktop.py), [`desktop_control.py`](desktop_control.py))**
  - **Zero-Latency Stdio MCP Server (`antigravityflow_desktop`)**: Auto-registered in Antigravity `mcp_config.json` and hot-reloaded via `RefreshMcpServers` (`daemon.py --mcp-desktop`), delivering **inline JPEG Set-of-Mark (`0..1000` grid) screenshots**, zero-copy window-cropped vision (`window_only=True`), **zero-screenshot single-pass UIA clicking (`ControlFromHandle` with deadline-safe partial results & Taskbar/Quick Settings support)**, **CoreAudio speaker/microphone/per-app Volume Mixer (`desktop_sound`)**, **native Windows brightness, Dark/Light theme, panels, snapping & power controls (`desktop_system`)**, **1-turn compound click+type actions**, detached `desktop_launch` (including UWP/StartApps & `ms-settings:`), non-black WebRTC webcam probing, targeted `WM_CLOSE`, OS media playback keys, automatic external-window focus handoff, and `flow.ps1` CLI fallback.
- **✦ Floating AntigravityFlow AI Window ([`ui/assistant.html`](ui/assistant.html), [`ui/artifact-preview.html`](ui/artifact-preview.html))**
  - **Decluttered Multimodal Workspace & Safe Artifact Viewer**: Streamlined composer with `Ctrl+V` screenshot/image paste, voice button next to Send, automatic agentic web search, persistent SQLite chat history (**Continue Chat**), reusable **Pinned Prompt Snippets**, dynamic per-model reasoning effort levels, syntax-highlighted code blocks (**Copy** / **▶ Run**), scrollable tables, KaTeX math, full selectable/copyable text + native right-click Copy/Paste context menus, disabled DevTools debug shortcuts in production, and a dedicated closeable **Artifact Preview Window** when opening clicked files or artifacts.
  - **Human-in-the-Loop Command Guardrails**: Runs silent hidden PowerShell/Python automation (`0`-second unlimited default timeout) with selectable safety modes (**Full Automation**, **Smart Review** requiring **Allow Run** on dangerous actions, or **Manual Approval**).
  - **Screen Vision & Hybrid Voice Replies**: Capture displays invisibly (`WDA_EXCLUDEFROMCAPTURE`) with monitor-aware `720p`-default presets, instant unthrottled text rendering, and natural Edge Neural / Windows Native TTS responses.

---

> 📘 Looking for deep internal architecture details (daemon HTTP bridges, IPC channels, gRPC-Web TLS pooling, DSP resampling, DPAPI cryptography, and updater flow)? Read [**`docs/ARCHITECTURE_AND_DATAFLOW.md`**](docs/ARCHITECTURE_AND_DATAFLOW.md).

---

## ⌨️ Default Shortcuts

All shortcuts and activation modes (`both`, `hold`, `toggle`) can be customized in **General Settings**:

| Action | Default Shortcut | Behavior |
|---|---|---|
| **Dictate (Push-to-Talk)** | `Win + Alt` | Hold while speaking; release to transcribe & paste |
| **Dictate (Hands-Free Toggle)** | `Win + Alt + H` | Tap to start listening; tap again to stop & paste |
| **AntigravityFlow AI** | `Win + Ctrl` | Hold (`>= 320ms`) to speak to AI; quick tap (`< 320ms`) to focus prompt |
| **Antigravity LiveTalk** | `Win + Alt + L` | Open or toggle full-duplex native Antigravity LiveTalk voice & screen assistant |
| **Quick-Paste Last Dictation** | `Alt + V` | Pastes the most recent dictation at cursor |
| **Undo Last Paste** | `Alt + Z` | Reverts the last auto-pasted dictation cleanly |

---

## 📦 Installation

### Option 1: Standalone Windows Installer (Recommended)

No Python or Node.js installation is required. Download the installer matching your processor from [**GitHub Releases**](https://github.com/AryansDevStudios/AntigravityFlow/releases/latest):

| Architecture | Installer Asset |
|---|---|
| **Windows x64 (Standard)** | `AntigravityFlow-Installer-3.1.0-x64.exe` / `AntigravityFlow-Setup-3.1.0-x64.exe` |
| **Windows ARM64 (Snapdragon / Surface)** | `AntigravityFlow-Setup-3.1.0-arm.exe` |
| **Windows x86 (32-bit)** | `AntigravityFlow-Setup-3.1.0-x32.exe` |

> Running a newer installer updates existing installations in-place while preserving your local settings, vocabulary, macros, and encrypted recordings vault under `%APPDATA%\AntigravityFlow`.

---

### Option 2: Run from Source (Local Development)

#### Prerequisites
- **Windows 10 / 11**
- **Python 3.11 – 3.14**
- **Node.js 20+** and **npm**
- **Google Antigravity IDE** signed in (provides the local authenticated Language Server session for LLM refinement, assistant queries, and quota telemetry)

#### Setup & Launch
```powershell
# 1. Clone the repository
git clone https://github.com/AryansDevStudios/AntigravityFlow.git
cd AntigravityFlow

# 2. Install Python backend dependencies
pip install -r requirements.txt

# 3. Install Electron UI dependencies
cd ui
npm install
cd ..

# 4. Start the background daemon & UI
.\run.bat
```

Or launch only the Electron UI in development mode (automatically spawns/monitors `daemon.py`):
```powershell
cd ui
npm start
```

---

### Option 3: Build Standalone Executable & Installer

Compile the PyInstaller daemon (`dist/AntigravityFlowDaemon.exe`) and package the NSIS Windows installer via `electron-builder`:

```powershell
python build_app.py
```

Multi-architecture builds (`x64`, `arm64`, `ia32`) are also automated via GitHub Actions in [`.github/workflows/build-windows.yml`](.github/workflows/build-windows.yml).

---

## 🏗️ Project Architecture

```text
AntigravityFlow/
├── daemon.py                 # Background orchestrator: tray, hotkeys, HTTP control server (:48198), CLI
├── assistant_service.py      # Multimodal AI loop, safety approvals, hidden shell exec, zero-copy screen capture
├── livetalk_service.py       # Native Antigravity /voice/ws client, Cascade watcher, MCP sync & flow.ps1 workspace
├── desktop_control.py        # Per-Monitor DPI UIA engine, Set-of-Mark annotations, input/window/camera control
├── mcp_desktop.py            # Zero-dependency stdio MCP server ('antigravityflow_desktop') with inline JPEG images
├── llm_refiner.py            # Local Language Server discovery, auth check & gRPC-Web inference
├── quota_service.py          # Auth-validated account plan & 5h/weekly quota telemetry
├── edge_tts_service.py       # Microsoft Edge Neural TTS synthesis & SHA-256 audio cache
├── offline_fallback.py       # Local Whisper & Windows System.Speech ASR/TTS offline fallback
├── db.py                     # Thread-safe SQLite vault (flow.db), DPAPI text encryption, macros, profiles
├── formatter.py              # Vocabulary rules, voice directives, cleanup & number/unit formatting
├── retranscribe.py           # Encrypted recording recovery & re-transcription pipeline
├── batch_transcriber.py      # Parallel silence-valley audio batch transcription worker
├── system_context.py         # Bounded UIA context extraction, SendInput Unicode & clipboard snapshot/paste
├── context_peeker.py         # Foreground editor/field peeking helpers
├── crypto_audio.py           # Windows DPAPI + AES-256-GCM vault keys, binary audio, text & secret redaction
├── accumulator.py & dsp_pipeline.py  # Stateful FIR audio DSP & overlap-merging transcript accumulator
├── pill.py                   # Native desktop customizable floating equalizer pill indicator
├── prompts.py                # Dictation & Assistant system prompt presets + secret-scrubbed context envelope
├── build_app.py              # Unified PyInstaller + electron-builder production build script
├── build_daemon.spec         # PyInstaller onedir spec bundling daemon, resources & fallback modules
├── tools/                    # HTML structural verifier, API catalog dumper & OpenAI cascade proxy
├── docs/
│   ├── ARCHITECTURE_AND_DATAFLOW.md  # Full end-to-end technical flow & protocol reference
│   └── API_CATALOG.md        # Local gRPC-Web / Language Server endpoint reference
└── ui/
    ├── main.js               # Electron main, sandbox & DevTools hardening, context menus, IPC & updater bridge
    ├── updater.js            # Zero-API CDN manifest updater, ETag cache & SHA-256 verification
    ├── preload.js            # Context-isolated window.api preload script
    ├── icons.js              # SVG icon system across Dashboard, Assistant, LiveTalk & Artifact Viewer
    ├── markdown_helper.js    # Shared safe Markdown, KaTeX math, table & code highlighter utility
    ├── livetalk_ws.js        # Direct pure-Node TLS client for local Antigravity /voice/ws streams
    ├── index.html            # Main dashboard, 8-step Quick Setup wizard, Settings & Privacy Vault
    ├── assistant.html        # Floating frosted-glass AI overlay with history drawer & pinned snippets
    ├── livetalk.html         # Floating real-time Antigravity LiveTalk panel with captions & background steps
    ├── artifact-preview.html # Native-framed closeable viewer for clicked text/code/markdown/image artifacts
    ├── camera_probe.html     # Hidden WebRTC webcam selector skipping shuttered/black feeds
    └── package.json          # Electron 33, KaTeX, Marked & NSIS builder configuration
```

---

## 🔒 Privacy & Local Data

- **DPAPI Encrypted Audio & Text Vault**: Dictation audio files (`recordings/*.enc` with `AFV2` header) and stored transcripts/chat messages (`AFV2T:` prefix) are encrypted locally with **Windows DPAPI + AES-256-GCM** (`crypto_audio.py`), surviving app updates and reinstalls under `%APPDATA%\AntigravityFlow`.
- **Pre-Flight Secret Redaction**: API keys, Bearer tokens, JWTs, and `.env` credentials are automatically redacted before context or shell output reaches AI or exported diagnostics.
- **Execution, Vision & Sandbox Guardrails**: Autonomous shell commands (`Full Automation` / `Smart Review` / `Manual Approval`), LiveTalk permission presets (`Turbo` / `Auto` / `Default` / `Review`), and Screen Vision can be toggled in Settings or floating drawers; Electron renderers run sandboxed under strict CSP with disabled production DevTools (`F12`/`Ctrl+Shift+I`), safe closeable artifact previews, and 256-bit authenticated localhost bridges.

---

## ❤️ Powered by Google Antigravity & Acknowledgments

AntigravityFlow is an independent open-source companion application built by [**AryansDevStudios**](https://github.com/AryansDevStudios), powered at its core by [**Google Antigravity**](https://antigravity.google):

- **[Google Antigravity](https://antigravity.google) (`antigravity.google`)** — The foundational AI runtime and local Language Server powering real-time streaming speech recognition, dynamic model routing, Gemini multimodal inference, context awareness, and quota orchestration. *(AntigravityFlow is a community companion tool and is not officially affiliated with or endorsed by Google.)*
- **Microsoft Edge Neural Voice & Windows Speech** — Online natural TTS voice playback with offline Windows `System.Speech` synthesis & recognition fallback.
- **Open-Source Ecosystem** — [`faster-whisper`](https://github.com/SYSTRAN/faster-whisper), [Electron](https://www.electronjs.org/), [Tailwind CSS](https://tailwindcss.com/), [KaTeX](https://katex.org/), [Marked](https://marked.js.org/), and [PyInstaller](https://pyinstaller.org/).

---

## 🤝 Contributing

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request, and use the issue templates in `.github/ISSUE_TEMPLATE/` for bug reports or feature requests.

---

<div align="center">
Made with ❤️ by <a href="https://github.com/AryansDevStudios">AryansDevStudios</a> · Powered by <a href="https://antigravity.google">Google Antigravity</a> · Released under the <a href="LICENSE">MIT License</a>
</div>
