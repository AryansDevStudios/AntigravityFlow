## AntigravityFlow v2.3.3

**Hotfix Release: Prevents HP Laptop `F1` Emoji Key & Windows Hardware Macro Chords from Accidentally Opening AntigravityFlow AI.**

---

### 🔧 Fix Included in v2.3.3

- **HP Emoji Key / Windows Macro Chord Isolation (`daemon.py`)**:
  - Dedicated laptop Emoji/Office hardware keys (such as the HP `F1` Emoji key) emit rapid composite modifier macros (`Ctrl + Win + Alt + Shift + Space` / `Win + Ctrl + ...`) that previously matched the `Win + Ctrl` quick-tap (`< 220ms`) trigger and popped up the AntigravityFlow AI window unexpectedly.
  - Updated `HotkeyManager._blocked_keys_for()` to block all extraneous modifier keys (including `Shift`), added exact-combo validation and a `65ms` pure-modifier settle & combo-poisoning window (`_arm_pending_ptt()`, `_cancel_pending_ptt()`, `_extra_physical_keys_down()`, and an `18ms` minimum physical tap threshold) so OEM macro bursts and OS shortcuts (`Win + Ctrl + D`, `Shift + Win + Ctrl + ...`) never fire AI or dictation while clean `Win + Ctrl` taps/holds and `Win + Ctrl + H` toggles continue working normally.
  - Removed Pause/Break extended prefix scan code `57629` (`0xE11D`) from aliasing to `ctrl`.
- **Regression Coverage (`tests/run_all_checks.py`)**:
  - Added `test_hp_emoji_macro_and_modifier_chord_isolation()` verifying Emoji hardware macros (`Ctrl+Win+Alt+Shift+Space`), reversed macro order, OS chords, sub-18ms bursts, Pause scan code `57629`, and clean `Win+Ctrl` / `Win+Ctrl+H` activation.

*(Includes all `v2.3.2`–`v2.3.0` improvements: multi-frame gRPC decoding & live model auto-refresh, fixed `bubbleApi is not defined` AI panel crash, always-on deterministic pre-AI & AI-Off transcript cleanup, PIL `textbbox` pill sizing, organized Pill Bar & Windows settings, and lock-free silent `/S` updater handoff.)*

---

### 📥 Choose Your Windows Processor Architecture

Each installer below is an **all-in-one standalone installer & updater** bundling the Electron UI, native daemon, Edge TTS voices, and Antigravity bridges (no Python installation required):

- **[AntigravityFlow-Installer-2.3.3-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.3/AntigravityFlow-Installer-2.3.3-x64.exe)**: Standard 1-click Installer (Windows 64-bit)
- **[AntigravityFlow-Setup-2.3.3-x64.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.3/AntigravityFlow-Setup-2.3.3-x64.exe)**: Windows 64-bit (Intel Core / AMD Ryzen)
- **[AntigravityFlow-Setup-2.3.3-arm.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.3/AntigravityFlow-Setup-2.3.3-arm.exe)**: Windows ARM (Qualcomm Snapdragon X / Surface Copilot+ PCs)
- **[AntigravityFlow-Setup-2.3.3-x32.exe](https://github.com/AryansDevStudios/AntigravityFlow/releases/download/v2.3.3/AntigravityFlow-Setup-2.3.3-x32.exe)**: Windows 32-bit (x86 PCs)
