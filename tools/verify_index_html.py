import os
import re

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX_PATH = os.path.join(BASE_DIR, "ui", "index.html")
with open(INDEX_PATH, "r", encoding="utf-8") as f:
    html = f.read()

# Check key view sections
for sec_id in ["view-dictations", "view-dictation", "view-insights", "view-ai-chat", "view-vocab", "view-ai", "view-general"]:
    assert f'id="{sec_id}"' in html, f"Missing section #{sec_id}"
    print(f"[OK] Found section #{sec_id}")

# Check key buttons
for btn_id in [
    "nav-dictations", "nav-dictation", "nav-insights", "nav-ai-chat", "nav-vocab", "nav-ai", "nav-general",
    "btn-launch-assistant", "btn-quick-assistant",
    "btn-launch-livetalk", "btn-quick-livetalk", "btn-ai-launch-livetalk",
    "cfg-enable-livetalk-hotkey", "cfg-livetalk-hotkey", "cfg-livetalk-voice",
    "cfg-livetalk-permission", "cfg-livetalk-speed",
    "dash-chat-conv-list", "dash-chat-input", "btn-dash-chat-send", "btn-dash-new-chat", "btn-dash-open-floating",
    "btn-save-vocab", "btn-save-ai", "btn-save-settings",
    "cfg-enable-system-commands", "cfg-enable-screen-vision",
    "cfg-auto-mute-media", "cfg-keep-dashboard-memory",
    "cfg-asst-font-size", "cfg-asst-bg-opacity", "cfg-asst-window-opacity",
    "cfg-asst-blur", "cfg-asst-corner-radius", "cfg-asst-always-on-top", "cfg-asst-hide-capture",
    "cfg-pill-visibility", "cfg-pill-layout", "cfg-pill-scale", "cfg-pill-text-size",
    "cfg-pill-opacity", "cfg-pill-blur", "cfg-pill-sensitivity", "btn-dash-preview-pill", "btn-dash-reset-pill-style",
    "cfg-pill-show-transcript", "cfg-pill-auto-orient", "cfg-pill-transcript-opacity", "cfg-pill-transcript-size", "cfg-pill-transcript-width", "btn-dash-reset-pill-pos",
    "btn-stab-windows", "card-pill-settings", "dict-mirror-pill-visibility", "dict-mirror-pill-show-transcript", "btn-jump-pill-settings", "btn-dict-preview-pill",
    "cfg-undo-paste-hotkey", "btn-record-undo-paste",
    "cfg-smart-cursor-formatting", "cfg-offline-fallback", "cfg-app-profiles-enabled",
    "cfg-paste-insertion-mode", "cfg-voice-commands", "cfg-mic-noise-floor", "btn-test-mic",
    "cfg-mic-device", "btn-refresh-mics", "cfg-mic-perm-banner", "btn-open-mic-privacy",
    "cfg-screen-capture-res", "ai-mirror-screen-res", "badge-detected-display",
    "cfg-secret-redaction", "cfg-encrypt-text-history",
    "btn-export-transcripts-csv", "btn-export-transcripts-md", "btn-export-diagnostics",
    "btn-open-onboarding", "btn-open-onboarding-maint", "onboarding-modal",
    "ob-user-name", "ob-mic-device", "btn-ob-refresh-mics", "ob-mic-perm-banner",
    "btn-ob-open-mic-privacy", "ob-btn-test-mic", "ob-ptt-hotkey", "ob-paste-mode",
    "ob-pill-visibility", "ob-tts-service", "ob-tts-voice", "ob-dictation-retention",
    "ob-conv-retention", "ob-conv-max", "ob-audio-retention", "ob-auto-check-updates",
    "macros-mirror-voice-commands", "gen-mirror-app-profiles", "ai-mirror-secret-redaction",
    "ai-pinned-prompts-list", "ai-new-pinned-input", "btn-ai-add-pinned", "about-ag-credit",
    "cfg-tts-service", "badge-tts-engine", "cfg-dashboard-scale",
    "cfg-dictation-hindi-mode", "ai-mirror-hindi-mode", "ob-dictation-hindi-mode",
    "af-toast-container", "af-confirm-modal", "af-sr-live", "btn-dash-scroll-latest",
    "btn-stab-history", "card-history-storage",
    "cfg-dictation-retention-days", "cfg-dictation-max-count",
    "cfg-conversation-retention-days", "cfg-conversation-max-count",
    "cfg-audio-retention-days", "btn-delete-recordings", "btn-delete-chat-media", "btn-apply-retention-now",
    "btn-ag-auth-signin", "ag-auth-code-input",
    "btn-stab-byok", "card-byok-settings", "byok-api-key-input",
    "btn-byok-save-key", "btn-byok-test-key", "btn-byok-clear-key",
    "cfg-stt-provider", "cfg-byok-stt-model", "cfg-byok-stt-smart",
    "cfg-byok-tts-model", "cfg-byok-tts-voice", "cfg-livetalk-provider",
    "cfg-byok-live-model", "byok-startup-modal", "btn-byok-modal-skip"
]:
    assert f'id="{btn_id}"' in html, f"Missing element #{btn_id}"
    print(f"[OK] Found element #{btn_id}")
assert 'http-equiv="Content-Security-Policy"' in html, "Missing Content-Security-Policy meta tag in index.html"

# Check assistant.html customization controls & zero fake sine-wave keyframes
ASST_PATH = os.path.join(BASE_DIR, "ui", "assistant.html")
with open(ASST_PATH, "r", encoding="utf-8") as f:
    asst_html = f.read()
assert "soundBarWave" not in asst_html, "Found removed synthetic soundBarWave animation in assistant.html"
for asst_id in [
    "btn-toggle-appearance", "ptab-appearance", "ptab-indicator",
    "asst-cust-font-size", "asst-cust-bg-opacity", "asst-cust-win-opacity", "asst-cust-blur",
    "pill-cust-visibility", "pill-cust-layout", "pill-cust-scale", "pill-cust-text-size",
    "pill-cust-opacity", "pill-cust-blur", "pill-cust-sensitivity", "btn-preview-pill",
    "pill-cust-show-transcript", "pill-cust-auto-orient", "pill-cust-transcript-opacity", "pill-cust-transcript-size", "pill-cust-transcript-width", "btn-panel-reset-pill-pos",
    "btn-voice-finish", "btn-voice-cancel", "btn-prompt-mic", "btn-asst-scroll-latest",
    "ptab-btn-dictation", "ptab-dictation", "policy-tts-voice",
    "policy-secret-redaction", "policy-screen-res",
    "policy-tts-service", "policy-dictation-hindi-mode", "asst-powered-ag", "btn-open-livetalk",
    "btn-asst-ag-signin", "asst-ag-code-input"
]:
    assert f'id="{asst_id}"' in asst_html, f"Missing assistant element #{asst_id}"
assert 'no-drag flex items-center gap-1.5 min-w-0 flex-1' not in asst_html, "Found no-drag blocking middle header bar in assistant.html"
assert 'http-equiv="Content-Security-Policy"' in asst_html, "Missing Content-Security-Policy meta tag in assistant.html"
print("[OK] Verified assistant.html customization controls and linear equalizer markup")

# Check livetalk.html structure & CSP
LT_PATH = os.path.join(BASE_DIR, "ui", "livetalk.html")
assert os.path.exists(LT_PATH), "Missing ui/livetalk.html"
with open(LT_PATH, "r", encoding="utf-8") as f:
    lt_html = f.read()
assert 'http-equiv="Content-Security-Policy"' in lt_html, "Missing Content-Security-Policy meta tag in livetalk.html"
for lt_id in [
    "lt-captions-list", "lt-policy-select", "lt-model-select", "lt-voice-select",
    "lt-approval-box", "lt-details-wrap", "lt-details-body", "lt-bg-box",
    "btn-lt-copy-transcript", "btn-lt-copy-details",
    "btn-lt-new-header", "btn-lt-mute",
    "btn-lt-speaker", "btn-lt-voice-speed", "btn-lt-collapse", "btn-lt-end",
    "btn-lt-approve", "btn-lt-deny", "lt-text-input", "btn-lt-attach-screen"
]:
    assert f'id="{lt_id}"' in lt_html, f"Missing livetalk element #{lt_id}"
assert "AFMarkdown" not in lt_html and "window.AGMarkdown" in lt_html, "LiveTalk must use window.AGMarkdown"
print("[OK] Verified livetalk.html controls, markdown helper, and CSP")

# Check assistant.html top close button & text selection
assert 'id="btn-close-image-modal-top"' in asst_html, "Missing #btn-close-image-modal-top in assistant.html"
assert "user-select: text" in asst_html, "Missing selectable text rule in assistant.html"

# Check standalone artifact preview window & production DevTools hardening
ART_PATH = os.path.join(BASE_DIR, "ui", "artifact-preview.html")
assert os.path.exists(ART_PATH), "Missing ui/artifact-preview.html"
with open(ART_PATH, "r", encoding="utf-8") as f:
    art_html = f.read()
assert 'http-equiv="Content-Security-Policy"' in art_html, "Missing CSP in artifact-preview.html"
for art_id in ["btn-close-artifact-preview", "btn-art-copy", "btn-art-folder", "btn-art-open-ext", "art-rendered", "art-raw"]:
    assert f'id="{art_id}"' in art_html, f"Missing artifact viewer element #{art_id}"
print("[OK] Verified artifact-preview.html closeable viewer and CSP")

MAIN_JS_PATH = os.path.join(BASE_DIR, "ui", "main.js")
with open(MAIN_JS_PATH, "r", encoding="utf-8") as f:
    main_js = f.read()
assert "ALLOW_DEVTOOLS = process.env.ANTIGRAVITYFLOW_ALLOW_DEVTOOLS === '1'" in main_js
assert "hardenAppWindowWebContents" in main_js and "openArtifactPreviewWindow" in main_js
assert "attachStandardContextMenu" in main_js
print("[OK] Verified main.js production DevTools guard, context menu & artifact viewer wiring")

# Check tag balance for <section>, <aside>, <main>, <script>, <div>
for tag in ["section", "aside", "main", "script"]:
    opens = len(re.findall(rf'<{tag}\b', html, re.IGNORECASE))
    closes = len(re.findall(rf'</{tag}>', html, re.IGNORECASE))
    print(f"Tag <{tag}>: opens={opens}, closes={closes}")
    assert opens == closes, f"Mismatch for <{tag}>: {opens} vs {closes}"

print("\nAll HTML structure checks passed flawlessly!")
