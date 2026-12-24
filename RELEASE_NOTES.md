## AntigravityFlow v2.1.0

**Enterprise-Grade Voice Dictation, DPAPI Encrypted Vault, Guided Quick Setup & Multimodal AI Assistant for Windows.**

---

### ✨ What's New in v2.1.0

#### 🚀 First-Launch Guided Onboarding & Reorganized Settings
- **6-Step Quick Setup Wizard (`#onboarding-modal`)**: Automatically launches on first startup so new users can configure name/startup, Antigravity connection check, 3-second live mic test & room noise gate, dictation hotkeys & clipboard safety, AI cleanup style, command safety level, theme, and encrypted vault in under 5 minutes. Can also be re-run anytime from **Settings → Quick Setup Wizard** or **Maintenance**.
- **Privacy & Vault Settings Section**: Dedicated **Privacy & Vault** filter tab in Settings separating DPAPI encryption toggles, audio vault retention, and pre-flight secret redaction from general appearance options.
- **Complete Settings & Menu Parity**: Mirrored **Spoken Formatting Directives** inside Speech Macros, added **Per-Application Auto-Profiles** quick toggles in Audio Settings, added **Pinned Prompt Snippets** management in AI Policy + a mid-chat quick-insert popover in AntigravityFlow AI, and exposed **Secret Redaction** & **Native 1080p Capture** toggles in the floating AI Policy drawer.

#### 🧠 Real-Time Audio DSP, Offline Fallback & Calibration
- **Zero-Clipboard Insertion & Multi-Format Clipboard Preservation**: Added Win32 `SendInput` Unicode typing (`KEYEVENTF_UNICODE`) so text inserts directly without overwriting copied images, files, HTML, or rich text, paired with Win32 clipboard snapshot/restore when clipboard fallback is selected.
- **Live Microphone Meter & Configurable Noise-Gate Calibration**: Real-time 7-band mic level meter in Settings and Onboarding with adjustable RMS noise-gate threshold (`0.0020`–`0.0250`), live linear equalizer bars (flat idle when silent, voice-reactive when speaking), and window-close dictation stop safety.
- **Stateful DSP & Parallel Chunk Transcription**: Persistent session-level acoustic state, overlap-aware multi-chunk merging, cursor-aware spacing & capitalization, Per-Application Auto-Profiles (`Code & Terminal`, `Docs & Email`, `Chat & Messaging`), Spoken Structure & Editing Directives (`new line`, `new paragraph`, `bullet point`, `scratch that`), and **Offline Local ASR & Windows `System.Speech` Fallback**.

#### 🔐 Enterprise Privacy Vault & Renderer Security
- **Windows DPAPI AES-256-GCM Text Encryption at Rest**: Encrypts new dictations (`dictations.text`), conversation previews (`assistant_conversations.last_preview`), and AI messages/thinking traces (`AFV2T:` prefix) in SQLite while keeping local full-text search working seamlessly.
- **Pre-Flight Secret & API Key Redaction**: Automatically masks `Bearer` tokens, JWTs, API keys (`sk-`, `ghp_`, `gho_`, `github_pat_`, `AIza`, `AKIA`), CSRF headers, and `.env` secrets before context or tool output reaches AI or exported logs.
- **Authenticated Local Bridge & Electron Sandboxing**: Per-session 256-bit HMAC bridge token authentication (`X-AntigravityFlow-Token`) blocking unauthorized cross-origin/local calls, strict Content-Security-Policy headers, `sandbox: true`, origin-locked `will-navigate` guards, and one-click **Export Redacted Diagnostics (.zip)** plus **CSV / Markdown** transcript exports.

#### 🤖 AntigravityFlow AI Panel, Execution Guardrails & Live Model Discovery
- **Live Antigravity Detection, Auth Validation & Dynamic Models**: Detects whether Google Antigravity is installed (with one-click official install prompt), validates active login sessions so logged-out state clears stale user/quota/email immediately, and dynamically fetches live model lists with deterministic local cleanup fallback.
- **Hidden Console Execution & 3 Command Approval Modes**: Executes PowerShell and Python silently without flashing CMD windows, with selectable **Full Automation**, **Smart Review (Allow Run confirmation for dangerous commands)**, and **Manual Approval** modes.
- **Persistent Chat History & Full Appearance Studio**: Continue-Chat drawer backed by SQLite, Markdown/code/LaTeX/image preview cards, live customization sliders (text size, glass/window opacity, blur, radius, accent colors, Hide from Screen Share), and non-blocking indicator pill rendering.

#### ⚡ Production Auto-Updater & Instant Login Startup
- **Zero-API CDN Manifest & ETag Caching**: Fetches CDN `update-manifest.json` first and caches ETags (`304 Not Modified`) to eliminate GitHub API rate limits, with SHA-256 verification and one-click in-app **Restart & Install**.
- **Fast Startup**: Switched Windows login autostart to a direct HKCU Registry Run entry with `--onedir` daemon packaging (`AntigravityFlowDaemon.exe`), sub-second Win32/UIA contextual detection, and parallel port/auth discovery.

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-2.1.0-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.1.0/AntigravityFlow-Installer-2.1.0-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-2.1.0-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.1.0/AntigravityFlow-Setup-2.1.0-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-2.1.0-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.1.0/AntigravityFlow-Setup-2.1.0-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-2.1.0-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.1.0/AntigravityFlow-Setup-2.1.0-x32.exe)**: Windows 32-bit (x86 PCs)
