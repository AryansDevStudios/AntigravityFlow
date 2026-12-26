# Contributing to AntigravityFlow

Thank you for helping improve **AntigravityFlow**!

## Development Setup

1. Fork and clone the repository:
   ```powershell
   git clone https://github.com/AryansDevStudios/AntigravityFlow.git
   cd AntigravityFlow
   ```
2. Install Python dependencies (Python 3.11 – 3.14 on Windows):
   ```powershell
   pip install -r requirements.txt
   ```
3. Install Electron UI dependencies (Node.js 20+):
   ```powershell
   cd ui
   npm install
   cd ..
   ```
4. Launch the daemon & UI locally:
   - Run `.\run.bat` for the full daemon + pre-warmed UI, or `cd ui && npm start` for UI development.

## Verification Checklist Before Opening a PR

Please run the structural, syntax, and regression checks before committing:

```powershell
# CSS compilation, Python syntax, HTML invariants, automated tests & JS/inline script checks
npm --prefix ui run build:css
python -W error::SyntaxWarning -m py_compile daemon.py assistant_service.py audio_focus.py db.py llm_refiner.py quota_service.py edge_tts_service.py formatter.py retranscribe.py system_context.py batch_transcriber.py accumulator.py dsp_pipeline.py context_peeker.py desktop_control.py livetalk_service.py mcp_desktop.py pill.py prompts.py crypto_audio.py offline_fallback.py build_app.py tests/run_all_checks.py tools/verify_index_html.py
python tools/verify_index_html.py
python tests/run_all_checks.py
```

When modifying UI files (`ui/main.js`, `ui/preload.js`, `ui/index.html`, `ui/assistant.html`, `ui/livetalk.html`, `ui/artifact-preview.html`), ensure zero uncaught JavaScript syntax errors, verify selectable/copyable text works with DevTools disabled by default, and check that floating overlays remain free of horizontal page scrollbars at compact widths (`220px–420px`).

## Pull Request Guidelines

- Keep changes focused and modular.
- Update `CHANGELOG.md` and `RELEASE_NOTES.md` when bumping `ui/package.json` version numbers.
- Do not commit local user artifacts (`data/flow.db*`, `data/config.json`, `data/recordings/`, `*.log`, `dist/`, `build/`).
