## AntigravityFlow v2.3.1

**Hotfix Release: Fixed Floating AI Panel `bubbleApi is not defined` Response Render Error.**

---

### 🔧 Fix Included in v2.3.1

- **Floating AI Panel Response Rendering (`ui/assistant.html`)**:
  - Fixed `ReferenceError: bubbleApi is not defined` inside `createStreamingAssistantBubble()` when `streamText()` invoked `bubbleApi.renderInstant(finalRaw, citations)` after removing the delayed typewriter loop.
  - Added `test_assistant_bubble_stream_no_ref_error()` in `tests/run_all_checks.py` to execute the assistant bubble renderer under Node `vm` during automated checks.

*(Includes all `v2.3.0` features and fixes: always-on deterministic pre-AI & AI-Off transcript cleanup, PIL `textbbox` pill capsule sizing, organized **Pill Bar & Windows** controls, full-width AI header drag, and lock-free silent `/S` updater handoff.)*

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-2.3.1-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.1/AntigravityFlow-Installer-2.3.1-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-2.3.1-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.1/AntigravityFlow-Setup-2.3.1-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-2.3.1-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.1/AntigravityFlow-Setup-2.3.1-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-2.3.1-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.1/AntigravityFlow-Setup-2.3.1-x32.exe)**: Windows 32-bit (x86 PCs)
