## AntigravityFlow v2.3.2

**Reliability Hotfix: Eliminates `"Empty model response"` Failures Across Fresh Installs, Quota Limits & Account Tiers via Multi-Frame gRPC Decoding, Live Catalog Auto-Refresh, Thinking/Tool Downgrade Retries & Clear Error Surfacing.**

---

### 🔧 Fixes Included in v2.3.2

- **Live Model Auto-Refresh & Quota-Aware Cascade Fallback (`assistant_service.py`)**:
  - Automatically fetches `get_available_models_catalog()` when `models_cache.json` is missing on a fresh installation or when initial candidate models fail, prioritizing healthy (`remainingFraction > 0`) models available on the active Google Antigravity account.
  - Recovers cleanly from cold standalone `language_server.exe` warm-up (`codeAssistClient is nil` / `UNAVAILABLE`) and retries once without `thinkingLevel` when a reasoning budget consumes output without emitting text.
  - Surfaces actual upstream `grpc-message`, quota, sign-in (`logged_out`), and `stopReason` diagnostics instead of collapsing every upstream failure into `"Empty model response"`.
- **Multi-Frame gRPC-Web Parsing & Compatibility Retries (`llm_refiner.py`)**:
  - Added `_parse_grpc_web_unary_body()` to decode multiple `0x00` response frames and extract `grpc-status` / percent-decoded `grpc-message` trailers (`0x80`), preventing multi-frame responses or body trailers from looking like empty JSON replies.
  - Automatically retries `GetModelResponse` without `thinkingLevel` or `tools` when a model or Antigravity version returns `INVALID_ARGUMENT` (`grpc-status: 3` / `12`).
- **Regression Coverage (`tests/run_all_checks.py`)**:
  - Added `test_assistant_cascade_error_and_multiframe_recovery()` verifying multi-frame decoding, `0x80` trailer errors, `thinkingLevel`/`tools` downgrade retries, live catalog refresh fallback, and real upstream error surfacing.

*(Includes all `v2.3.1` & `v2.3.0` updates: fixed `bubbleApi is not defined` AI panel crash, always-on deterministic pre-AI & AI-Off transcript cleanup, PIL `textbbox` pill capsule sizing, organized **Pill Bar & Windows** settings, full-width AI header drag, and lock-free silent `/S` updater handoff.)*

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-2.3.2-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.2/AntigravityFlow-Installer-2.3.2-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-2.3.2-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.2/AntigravityFlow-Setup-2.3.2-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-2.3.2-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.2/AntigravityFlow-Setup-2.3.2-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-2.3.2-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.2/AntigravityFlow-Setup-2.3.2-x32.exe)**: Windows 32-bit (x86 PCs)
