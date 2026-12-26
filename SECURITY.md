# Security Policy

## Local Data, Sandbox & Privacy Model

- **Local Storage**: Configuration, SQLite vault (`flow.db`), vocabulary, and macros remain local under `%APPDATA%\AntigravityFlow\`.
- **Windows DPAPI + AES-256-GCM Audio & Text Vault (`crypto_audio.py`, `db.py`)**: Master vault keys are sealed using Windows User-Scoped DPAPI (`vault_key.dpapi`, surviving reinstalls under the same user account). Recordings (`AFV2`) and stored transcripts/assistant conversations (`AFV2T:` when enabled) are authenticated and encrypted with AES-256-GCM (maintaining seamless legacy v1 AES-256-CBC decryption).
- **Pre-Flight Secret Redaction**: API keys, Bearer tokens, JWTs, local bridge/CSRF headers, and `.env` secrets are redacted before prompts, command output, or exported diagnostics leave local storage.
- **Production Renderer & Debug Hardening (`ui/main.js`)**: All Electron windows enforce `sandbox: true`, `contextIsolation: true`, `nodeIntegration: false`, strict Content-Security-Policy headers, strict `will-navigate` containment, and disabled Chrome DevTools (`F12`, `Ctrl+Shift+I/J/C`) in production unless explicitly opted into during development (`ANTIGRAVITYFLOW_ALLOW_DEVTOOLS=1`).
- **Safe Artifact Viewing (`ui/artifact-preview.html`)**: Clicked local `file://` text, markdown, code, and image artifacts open read-only inside a separate framed, closeable preview window rather than navigating frameless overlays; clickable executable/script suffixes (`.exe`, `.msi`, `.ps1`, `.bat`, `.cmd`, etc.) are blocked from direct shell execution.
- **Execution, Vision & Desktop Automation Guardrails**: Autonomous shell commands (`Full Automation` / `Smart Review` / `Manual Approval`), Screen Vision, and LiveTalk permission presets (`Turbo` / `Auto` / `Default` / `Review`) can be constrained at any time in Settings or floating drawers. `desktop_control.py` enforces a self-foreground typing guard (refusing to paste into AntigravityFlow Live itself) and blocks blind `Alt+F4` hotkeys in favor of targeted `WM_CLOSE`.
- **Authenticated Loopback Services**: Daemon HTTP control (`127.0.0.1:48198`) and UI bridge (`127.0.0.1:48199`) bind strictly to localhost loopback (`127.0.0.1`), enforce Host / `Origin` / `Sec-Fetch-Site` rejections, and verify constant-time 256-bit tokens (`X-AntigravityFlow-Token`).

## Reporting a Vulnerability

If you discover a security issue, please avoid disclosing exploit details publicly in standard issues. Open a private report via GitHub Security Advisories on [`AryansDevStudios/AntigravityFlow`](https://github.com/AryansDevStudios/AntigravityFlow/security/advisories) or contact the maintainers directly with steps to reproduce and affected versions.
