## AntigravityFlow v2.3.5

**Compatibility, Account Tier & UX Polish Release: Fixes Legacy `GetModelResponse` Errors, Free/Pro/Ultra Plan Detection, Insights Card Clipping & Word-by-Word AI Streaming.**

---

### 🔧 Fixes & Improvements Included in v2.3.5

- **Legacy Language Server `GetModelResponse` Recovery (`llm_refiner.py`, `assistant_service.py`)**:
  - Fixed `transport error (InvalidArgument, HTTP 400): * GenerateContentRequest.contents: contents is not specified` on Antigravity Language Server versions that ignore `GetModelResponseRequest.messages` (`field 5`).
  - `call_model_response()` now sanitizes message turns and automatically falls back to flattened `prompt` + `media` (`GetModelResponse` v1 fields `1`–`4`) whenever `contents is not specified` or unknown-field errors occur, while passing `prompt` + `media` cleanly through `call_model_with_cascade()` and `_invoke_get_model_response()`.
- **Accurate Non-Pro / Free / Pro / Ultra Plan Detection (`quota_service.py`, `ui/index.html`)**:
  - Fixed non-Pro (`free-tier`, `standard-tier`, `consumer-free`) and `Google AI Ultra` accounts showing `GOOGLE AI PRO` when reading Antigravity's deprecated `planStatus.planInfo` (`planName: "Pro"`).
  - Resolved authoritative `userStatus.userTier` first (`Google AI Free`, `Google AI Plus`, `Google AI Pro · Trial`, `Google AI Pro`, `Google AI Ultra`, `Google AI Teams`, `Google AI Enterprise`), removed hardcoded `'PRO'` UI defaults, and styled quota badges distinctly per tier.
- **Insights Card Clipping UI Fix (`ui/index.html`, `ui/tailwind.css`)**:
  - Fixed the Insights & Analytics account header card being cropped vertically on shorter viewports by adding `shrink-0` across all scrollable dashboard sections, `<header>`, and notification banners, and removing vertical `overflow-hidden` slicing from the Insights quota card.
- **Word-by-Word AI Chat Response Streaming (`ui/assistant.html`, `ui/index.html`)**:
  - Restored readable word-by-word chat reveal (`14ms` per 2-token tick) across both the Floating AI Panel and Dashboard AI Chat while keeping immediate `t=0` TTS playback and smart scroll-follow so reading from the start of long replies is uninterrupted.
- **Regression Coverage (`tests/run_all_checks.py`)**:
  - Added automated verification for `GenerateContentRequest.contents` legacy fallback recovery, Free/Pro Trial/Ultra/Plus/Enterprise tier resolution, Insights card layout guards, and token-by-token UI streaming.

*(Includes all `v2.3.4` fixes: `Win + Alt` / `AltGr` dictation hotkey reliability, Onboarding `push_to_talk` normalization, and gRPC dict response decoding.)*

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-2.3.5-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.5/AntigravityFlow-Installer-2.3.5-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-2.3.5-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.5/AntigravityFlow-Setup-2.3.5-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-2.3.5-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.5/AntigravityFlow-Setup-2.3.5-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-2.3.5-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.5/AntigravityFlow-Setup-2.3.5-x32.exe)**: Windows 32-bit (x86 PCs)
