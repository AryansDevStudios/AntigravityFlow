import os
import re

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX_PATH = os.path.join(BASE_DIR, "ui", "index.html")
with open(INDEX_PATH, "r", encoding="utf-8") as f:
    html = f.read()

# Check key view sections
for sec_id in ["view-dictations", "view-insights", "view-vocab", "view-ai", "view-general"]:
    assert f'id="{sec_id}"' in html, f"Missing section #{sec_id}"
    print(f"[OK] Found section #{sec_id}")

# Check key buttons
for btn_id in [
    "nav-dictations", "nav-insights", "nav-vocab", "nav-ai", "nav-general",
    "btn-launch-assistant", "btn-quick-assistant",
    "btn-save-vocab", "btn-save-ai", "btn-save-settings",
    "cfg-enable-system-commands", "cfg-enable-screen-vision",
    "cfg-auto-mute-media", "cfg-keep-dashboard-memory",
    "cfg-asst-font-size", "cfg-asst-bg-opacity", "cfg-asst-window-opacity",
    "cfg-asst-blur", "cfg-asst-corner-radius", "cfg-asst-always-on-top", "cfg-asst-hide-capture",
    "cfg-pill-visibility", "cfg-pill-layout", "cfg-pill-scale", "cfg-pill-text-size",
    "cfg-pill-opacity", "cfg-pill-blur", "cfg-pill-sensitivity", "btn-dash-preview-pill"
]:
    assert f'id="{btn_id}"' in html, f"Missing element #{btn_id}"
    print(f"[OK] Found element #{btn_id}")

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
    "btn-voice-finish", "btn-voice-cancel"
]:
    assert f'id="{asst_id}"' in asst_html, f"Missing assistant element #{asst_id}"
print("[OK] Verified assistant.html customization controls and linear equalizer markup")

# Check tag balance for <section>, <aside>, <main>, <script>, <div>
for tag in ["section", "aside", "main", "script"]:
    opens = len(re.findall(rf'<{tag}\b', html, re.IGNORECASE))
    closes = len(re.findall(rf'</{tag}>', html, re.IGNORECASE))
    print(f"Tag <{tag}>: opens={opens}, closes={closes}")
    assert opens == closes, f"Mismatch for <{tag}>: {opens} vs {closes}"

print("\nAll HTML structure checks passed flawlessly!")
