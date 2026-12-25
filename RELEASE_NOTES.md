## AntigravityFlow v2.3.4

**Hotfix Release: Fixes `Win + Alt` Dictation Hotkey Reliability (`AltGr` / Onboarding Mode) & Restores Antigravity Account, Plan & Quota Fetch.**

---

### 🔧 Fixes Included in v2.3.4

- **`Win + Alt` Dictation Hotkey Fix (`daemon.py`, `ui/index.html`)**:
  - Fixed `Win + Right Alt` (`AltGr`, scan code `541`) being falsely blocked on English (India), UK, and International Windows keyboard layouts where Windows asserts synthetic `VK_CONTROL` (`0x11` / `0xA2`) alongside `VK_RMENU` (`0xA5`).
  - Fixed First-Launch Onboarding Step 3 saving `dictation_mode: "ptt"` instead of `"push_to_talk"`, which silently disabled `Win + Alt` dictation while keeping `Win + Ctrl` active; automatically normalizes legacy `"ptt"` settings in both the daemon and dashboard.
  - Ignored unmapped OS mask events (`vk=0xFF` / `None` / `"unknown"`) and cleared stale non-modifier keys after missed `WM_KEYUP`s so Windows menu/focus transitions cannot poison `Win + Alt`, and fixed `AltGraph` recording in Settings hotkey capture.
- **Account, Plan & Quota Fetch Restoration (`llm_refiner.py`, `quota_service.py`, `assistant_service.py`)**:
  - Fixed a regression introduced in `v2.3.2` where `_parse_grpc_web_unary_body()` coerced object-typed `response` fields (returned by `RetrieveUserQuotaSummary` and `GetAvailableModels`) to strings (`str(obj["response"])`), causing `quota_service.get_quota_summary()` to fail with `AttributeError: 'str' object has no attribute 'get'`.
  - Now preserves nested `dict` `response` objects intact while keeping multi-frame string concatenation for `GetModelResponse`, unifies `assistant_service._rpc_post_json()` onto `_parse_grpc_web_unary_body()`, and iterates through all active host-bridge Hub servers when resolving Unified Login sessions.
- **Dashboard Quota Force-Refresh & Error Handling (`daemon.py`, `ui/preload.js`, `ui/main.js`, `ui/index.html`)**:
  - Added guarded JSON error responses on `GET/POST /assistant/quota` and added `{ force: true }` cache bypass + user toast error feedback when clicking **Refresh Quota**.
- **Regression Coverage (`tests/run_all_checks.py`)**:
  - Added `test_quota_and_dict_grpc_response_parsing()` and extended `test_hp_emoji_macro_and_modifier_chord_isolation()` to cover `Win + Left Alt`, `Win + Right Alt (AltGr)`, legacy `mode="ptt"`, unmapped OS mask keys, and stale ghost key cleanup.

*(Includes all `v2.3.3`–`v2.3.0` updates: HP `F1` Emoji macro hotkey isolation, multi-frame gRPC fallback & live catalog auto-refresh, `bubbleApi` fix, always-on deterministic pre-AI & AI-Off transcript cleanup, PIL `textbbox` pill sizing, organized Pill Bar & Windows controls, and lock-free silent `/S` updater handoff.)*

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-2.3.4-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.4/AntigravityFlow-Installer-2.3.4-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-2.3.4-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.4/AntigravityFlow-Setup-2.3.4-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-2.3.4-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.4/AntigravityFlow-Setup-2.3.4-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-2.3.4-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.4/AntigravityFlow-Setup-2.3.4-x32.exe)**: Windows 32-bit (x86 PCs)
