import base64
import collections
import http.client
import ctypes
from ctypes import wintypes
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from PIL import Image, ImageGrab

if sys.stdout is None:
    try:
        sys.stdout = open(os.devnull, 'w', encoding='utf-8')
    except Exception:
        pass
elif hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

if sys.stderr is None:
    try:
        sys.stderr = open(os.devnull, 'w', encoding='utf-8')
    except Exception:
        pass
elif hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import db
import formatter
import llm_refiner
import system_context
import prompts

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

ASSISTANT_SYSTEM_PROMPT = prompts.PROMPT_ASSISTANT_GENERAL

_SCREEN_CAPTURE_PRESETS = {
    "720p": (1280, 720, 82, "720p"),
    "1080p": (1920, 1080, 88, "1080p"),
    "1440p": (2560, 1440, 90, "1440p"),
    "4k": (3840, 2160, 90, "4k"),
    "native": (4096, 2560, 90, "native"),
}


def resolve_screen_capture_limits(cfg: dict = None) -> tuple:
    """Resolves (max_w, max_h, jpeg_quality, preset_label) for screenshots, defaulting to fast 720p."""
    c = cfg if isinstance(cfg, dict) else {}
    raw = str(c.get("screen_capture_resolution") or "").strip().lower()
    if raw in _SCREEN_CAPTURE_PRESETS:
        return _SCREEN_CAPTURE_PRESETS[raw]
    return _SCREEN_CAPTURE_PRESETS["720p"]


def capture_screen(
    save_path: str = None,
    enforce_policy: bool = True,
    play_chime: bool = True,
    include_b64: bool = True,
    write_disk: bool = True,
    return_image: bool = False,
) -> dict:
    """Captures the primary monitor screen scaled cleanly to the configured preset (optionally zero-copy PIL in RAM)."""
    try:
        cfg = db.load_config() if hasattr(db, "load_config") else {}
        if enforce_policy and not cfg.get("enable_screen_vision", True):
            return {"success": False, "error": "Screen Vision is disabled in Settings."}
        max_w, max_h, jpg_quality, res_label = resolve_screen_capture_limits(cfg)

        # Flash visual feedback chime on manual/assistant captures, silent during continuous LiveTalk
        if play_chime:
            try:
                import winsound
                winsound.PlaySound("SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC)
            except Exception:
                pass

        captured_box = []

        def _worker():
            prev_dpi_ctx = None
            user32 = ctypes.windll.user32
            try:
                try:
                    user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
                    user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
                    prev_dpi_ctx = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
                except Exception:
                    pass
                gdi32 = ctypes.windll.gdi32

                user32.OpenDesktopW.restype = wintypes.HANDLE
                user32.OpenDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
                user32.CloseDesktop.restype = wintypes.BOOL
                user32.CloseDesktop.argtypes = [wintypes.HANDLE]
                user32.SetThreadDesktop.argtypes = [wintypes.HANDLE]

                desk_default = user32.OpenDesktopW("Default", 0, False, 0x01FF)
                if desk_default:
                    user32.SetThreadDesktop(desk_default)

                user32.GetDC.restype = wintypes.HDC
                user32.GetDC.argtypes = [wintypes.HWND]
                user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
                gdi32.CreateCompatibleDC.restype = wintypes.HDC
                gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
                gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
                gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
                gdi32.SelectObject.restype = wintypes.HGDIOBJ
                gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
                gdi32.BitBlt.restype = wintypes.BOOL
                gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
                gdi32.GetDIBits.restype = ctypes.c_int
                gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
                gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
                gdi32.DeleteDC.argtypes = [wintypes.HDC]

                w = user32.GetSystemMetrics(0)
                h = user32.GetSystemMetrics(1)

                hdc_screen = user32.GetDC(0)
                hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
                hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
                try:
                    gdi32.SelectObject(hdc_mem, hbmp)

                    # Dynamically exclude AntigravityFlow windows without clearing existing WDA_EXCLUDEFROMCAPTURE protection
                    excluded_hwnds = []
                    try:
                        def enum_cb(hwnd, lparam):
                            if user32.IsWindowVisible(hwnd):
                                cls_buff = ctypes.create_unicode_buffer(256)
                                user32.GetClassNameW(hwnd, cls_buff, 256)
                                cls_name = cls_buff.value
                                length = user32.GetWindowTextLengthW(hwnd)
                                buff = ctypes.create_unicode_buffer(length + 1)
                                user32.GetWindowTextW(hwnd, buff, length + 1)
                                title = buff.value
                                if "TkTopLevel" in cls_name or "AntigravityFlow" in title or "AntigravityFlow" in cls_name:
                                    prev_aff = wintypes.DWORD(0)
                                    has_existing = False
                                    try:
                                        if user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(prev_aff)) and int(prev_aff.value) == 0x00000011:
                                            has_existing = True
                                    except Exception:
                                        pass
                                    if not has_existing and user32.SetWindowDisplayAffinity(hwnd, 0x00000011):
                                        excluded_hwnds.append(hwnd)
                            return True
                        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
                        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
                    except Exception:
                        pass

                    # SRCCOPY (0x00CC0020) | CAPTUREBLT (0x40000000) = 0x40CC0020
                    gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, 0, 0, 0x40CC0020)

                    # Restore display affinity immediately so windows remain normal for regular desktop screen recording
                    for ehwnd in excluded_hwnds:
                        try:
                            user32.SetWindowDisplayAffinity(ehwnd, 0x00000000)
                        except Exception:
                            pass

                    class BITMAPINFOHEADER(ctypes.Structure):
                        _fields_ = [
                            ('biSize', wintypes.DWORD),
                            ('biWidth', wintypes.LONG),
                            ('biHeight', wintypes.LONG),
                            ('biPlanes', wintypes.WORD),
                            ('biBitCount', wintypes.WORD),
                            ('biCompression', wintypes.DWORD),
                            ('biSizeImage', wintypes.DWORD),
                            ('biXPelsPerMeter', wintypes.LONG),
                            ('biYPelsPerMeter', wintypes.LONG),
                            ('biClrUsed', wintypes.DWORD),
                            ('biClrImportant', wintypes.DWORD)
                        ]

                    bi = BITMAPINFOHEADER()
                    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                    bi.biWidth = w
                    bi.biHeight = -h
                    bi.biPlanes = 1
                    bi.biBitCount = 32
                    bi.biCompression = 0

                    buf = ctypes.create_string_buffer(w * h * 4)
                    gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bi), 0)

                    raw_img = Image.frombuffer('RGBA', (w, h), buf, 'raw', 'BGRA', 0, 1).convert('RGB')
                    captured_box.append(raw_img)
                finally:
                    if hbmp:
                        gdi32.DeleteObject(hbmp)
                    if hdc_mem:
                        gdi32.DeleteDC(hdc_mem)
                    if hdc_screen:
                        user32.ReleaseDC(0, hdc_screen)
                    if desk_default:
                        user32.CloseDesktop(desk_default)
                    if prev_dpi_ctx:
                        try:
                            user32.SetThreadDpiAwarenessContext(prev_dpi_ctx)
                        except Exception:
                            pass
            except Exception:
                pass

        import threading
        t = threading.Thread(target=_worker)
        t.start()
        t.join(timeout=3.0)

        img = captured_box[0] if captured_box else None
        if img is None:
            try:
                img = ImageGrab.grab()
            except Exception:
                pass

        if img is None:
            return {"success": False, "error": "Screen capture failed"}

        if img.width > max_w or img.height > max_h:
            resamp = Image.Resampling.LANCZOS if max_w <= 1920 else Image.Resampling.BILINEAR
            img.thumbnail((max_w, max_h), resamp)

        target_file = ""
        b64 = ""
        if write_disk or include_b64:
            import io
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=jpg_quality)
            jpg_bytes = buf.getvalue()
            if write_disk:
                target_file = save_path or os.path.join(db.DATA_DIR, "latest_screenshot.jpg")
                os.makedirs(os.path.dirname(target_file), exist_ok=True)
                with open(target_file, "wb") as f:
                    f.write(jpg_bytes)
            if include_b64:
                b64 = base64.b64encode(jpg_bytes).decode("ascii")

        out = {
            "success": True,
            "width": img.width,
            "height": img.height,
            "resolutionPreset": res_label,
            "file_path": target_file,
            "data_url": f"data:image/jpeg;base64,{b64}" if b64 else "",
        }
        if return_image:
            out["pil_image"] = img
        return out
    except Exception as e:
        return {"success": False, "error": str(e)}

def _strip_ansi(text: str) -> str:
    """Strips ANSI terminal escape sequences for clean UI rendering."""
    if not text:
        return ""
    return re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", str(text))


def _hidden_subprocess_kwargs() -> dict:
    """Returns Windows-safe subprocess kwargs that suppress console window popups."""
    kwargs = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "stdin": subprocess.DEVNULL,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0x00000001)
            si.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
            kwargs["startupinfo"] = si
        except Exception:
            pass
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["NO_COLOR"] = "1"
    env["TERM"] = "dumb"
    kwargs["env"] = env
    return kwargs


def _truncate_output(text: str, limit: int = 120000) -> str:
    cleaned = _strip_ansi(text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit].rstrip() + f"\n... (output truncated at {limit} chars)"


def get_effective_execution_mode(cfg: dict = None, surface: str = "assistant") -> str:
    """Resolves AI system command policy into: unrestricted | review_dangerous | always_ask | disabled."""
    if cfg is None:
        try:
            cfg = db.load_config() if hasattr(db, "load_config") else {}
        except Exception:
            cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    alias_map = {
        "unrestricted": "unrestricted",
        "full": "unrestricted",
        "auto": "unrestricted",
        "full_auto": "unrestricted",
        "review_dangerous": "review_dangerous",
        "balanced": "review_dangerous",
        "smart": "review_dangerous",
        "guarded": "review_dangerous",
        "dangerous_only": "review_dangerous",
        "always_ask": "always_ask",
        "manual": "always_ask",
        "ask": "always_ask",
        "strict": "always_ask",
        "disabled": "disabled",
        "off": "disabled",
    }
    if str(surface or "assistant").strip().lower() == "livetalk":
        lt_raw = str(cfg.get("livetalk_execution_mode") or "unrestricted").strip().lower()
        if lt_raw not in ("follow_global", "inherit", "global", "default"):
            return alias_map.get(lt_raw, "unrestricted")
    if cfg.get("enable_system_commands", True) is False:
        return "disabled"
    raw = str(cfg.get("ai_execution_mode") or "unrestricted").strip().lower()
    return alias_map.get(raw, "unrestricted")


_DANGER_SHELL_PATTERNS = [
    ("destructive", "Deletes files or directories", re.compile(r"\b(remove-item|ri|del|erase|rmdir|rd|rm|sdelete)\b", re.I)),
    ("destructive", "Formats or clears disk/file content", re.compile(r"\b(format-volume|clear-disk|clear-volume|diskpart|clear-content)\b|\bcipher\s+/w\b", re.I)),
    ("destructive", "Resets or force-overwrites Git history", re.compile(r"\bgit\s+(reset\s+--hard|clean\s+-[a-z]*f|push\b[^\n]*--force)\b", re.I)),
    ("process_control", "Terminates processes or shuts down PC", re.compile(r"\b(stop-process|kill|taskkill|stop-computer|restart-computer|shutdown|logoff)\b", re.I)),
    ("registry", "Modifies Windows Registry", re.compile(r"\breg(?:\.exe)?\s+(add|delete|import|restore)\b|\b(set-itemproperty|new-itemproperty|remove-itemproperty|new-item|remove-item)\b[^\n]*\bHK(LM|CU|CR|U|CC):\\", re.I)),
    ("service_security", "Modifies services, firewall, permissions, or accounts", re.compile(r"\b(stop-service|set-service|new-service|remove-service|disable-[a-z]+|set-executionpolicy|new-netfirewallrule|remove-netfirewallrule|netsh|icacls|takeown|cacls|bcdedit|sfc|dism)\b|\bsc(?:\.exe)?\s+(config|delete|stop|create)\b|\bnet\s+(user|localgroup|stop)\b|\bschtasks\s+/(create|delete|change)\b", re.I)),
    ("privilege_remote", "Elevates privileges or executes remote/encoded script", re.compile(r"-Verb\s+RunAs\b|\b(Invoke-Expression|iex)\b|-(EncodedCommand|enc|e)\s+[A-Za-z0-9+/=]{10,}|\b(irm|curl|wget|Invoke-WebRequest|iwr)\b[^\n]*(\||iex|Invoke-Expression|\bsh\b|\bbash\b)", re.I)),
    ("package_install", "Installs or uninstalls packages/software", re.compile(r"\b(pip\s+(install|uninstall)|npm\s+(install|uninstall)|winget\s+(install|uninstall|upgrade)|choco\s+(install|uninstall)|scoop\s+(install|uninstall)|msiexec)\b", re.I)),
    ("filesystem_write", "Writes, moves, or overwrites files", re.compile(r"\b(out-file|set-content|add-content|new-item|move-item|rename-item|mkdir|md)\b|\bcopy-item\b[^\n]*-force", re.I)),
]

_PS_MUTATING_VERB_RE = re.compile(
    r"\b(Set|Remove|Delete|Stop|Disable|Enable|Restart|Clear|New|Add|Rename|Move|Copy|Install|Uninstall|Update|Reset|Revoke|Grant|Block|Unblock|Invoke|Register|Unregister)-[A-Za-z]+\b",
    re.I,
)

_SHELL_REDIRECT_RE = re.compile(r"(?:^|[^0-9-])>{1,2}\s*(?!\$null\b|nul\b)[^\s]+", re.I)

_DANGER_PYTHON_PATTERNS = [
    ("destructive", "Deletes files or directories via Python", re.compile(r"\b(os\.remove|os\.unlink|os\.rmdir|shutil\.rmtree|Path\([^\)]*\)\.unlink|unlink\()\b")),
    ("process_control", "Spawns OS/shell commands or native APIs", re.compile(r"\b(subprocess\.|os\.system|os\.popen|winreg\.|ctypes\.)")),
    ("filesystem_write", "Writes or modifies files on disk", re.compile(r"\bopen\s*\([^)]*['\"][wax+]+['\"]|\.write_text\(|\.write_bytes\(")),
]


def classify_action_risk(tool_name: str, tool_args: dict = None, command_str: str = "") -> dict:
    """Classifies the safety risk of an AI tool call or command for approval gating."""
    args = tool_args or {}
    tname = (tool_name or "").strip().lower()
    cmd = (command_str or args.get("command") or "").strip()

    if tname in ("search_files", "list_directory", "read_file", "get_system_info", "fetch_url", "web_search", "screen_vision", "capture_fresh_screen", "get_ui_elements", "list_open_windows"):
        return {
            "risk": "safe",
            "is_dangerous": False,
            "categories": ["readonly"],
            "reason": "Read-only inspection tool",
            "requires_approval_in_balanced": False,
            "requires_approval_in_manual": False,
        }

    if tname in ("move_mouse", "scroll_screen", "focus_window"):
        return {
            "risk": "normal",
            "is_dangerous": False,
            "categories": ["gui_navigation"],
            "reason": f"Desktop GUI navigation action ({tname})",
            "requires_approval_in_balanced": False,
            "requires_approval_in_manual": True,
        }

    if tname in ("click_screen", "click_ui_element", "drag_mouse", "type_text", "press_hotkey"):
        target_hint = " ".join([
            str(args.get("name") or ""),
            str(args.get("keys") or ""),
            str(args.get("text") or ""),
            str(args.get("window_title") or ""),
        ]).lower()
        is_danger_gui = any(
            k in target_hint
            for k in ("delete", "remove", "uninstall", "format", "shutdown", "restart", "erase", "alt+f4", "win+r", "reset all", "clear all")
        )
        return {
            "risk": "dangerous" if is_danger_gui else "normal",
            "is_dangerous": is_danger_gui,
            "categories": ["gui_destructive" if is_danger_gui else "gui_input"],
            "reason": "Potentially destructive GUI input target" if is_danger_gui else f"Desktop GUI interaction ({tname})",
            "requires_approval_in_balanced": is_danger_gui,
            "requires_approval_in_manual": True,
        }

    categories = []
    reasons = []

    if tname == "write_file":
        fpath = os.path.expandvars(os.path.expanduser(str(args.get("path") or "")))
        ext = os.path.splitext(fpath)[1].lower()
        lower_fp = fpath.lower()
        if fpath and os.path.exists(fpath):
            categories.append("overwrite")
            reasons.append("Overwrites existing file")
        if ext in (".ps1", ".bat", ".cmd", ".vbs", ".reg", ".exe", ".dll", ".py", ".js", ".ts") or any(
            s in lower_fp for s in ("\\windows\\", "\\program files", "\\appdata\\", "\\startup\\")
        ):
            categories.append("sensitive_write")
            reasons.append("Writes script, executable, or system path")
        is_danger = len(categories) > 0
        return {
            "risk": "dangerous" if is_danger else "normal",
            "is_dangerous": is_danger,
            "categories": categories or ["filesystem_write"],
            "reason": "; ".join(reasons) if reasons else "Creates new local file",
            "requires_approval_in_balanced": is_danger,
            "requires_approval_in_manual": True,
        }

    if tname in ("launch_app", "open_file"):
        target = str(args.get("path") or args.get("app") or args.get("target") or "").strip()
        tl = target.lower()
        is_shell_target = any(k in tl for k in ("powershell", "pwsh", "cmd", "regedit", "diskpart", "msconfig", ".ps1", ".bat", ".cmd", ".vbs", ".msc", "runas"))
        return {
            "risk": "dangerous" if is_shell_target else "normal",
            "is_dangerous": is_shell_target,
            "categories": ["privilege_remote" if is_shell_target else "app_launch"],
            "reason": "Launches shell or admin system tool" if is_shell_target else f"Opens application/target: {target[:60]}",
            "requires_approval_in_balanced": is_shell_target,
            "requires_approval_in_manual": True,
        }

    if tname == "run_python":
        for cat, why, pat in _DANGER_PYTHON_PATTERNS:
            if pat.search(cmd):
                categories.append(cat)
                reasons.append(why)
        is_danger = len(categories) > 0
        return {
            "risk": "dangerous" if is_danger else "normal",
            "is_dangerous": is_danger,
            "categories": categories or ["python_exec"],
            "reason": "; ".join(reasons) if reasons else "Runs Python snippet",
            "requires_approval_in_balanced": is_danger,
            "requires_approval_in_manual": True,
        }

    # PowerShell / CMD execution risk scan
    for cat, why, pat in _DANGER_SHELL_PATTERNS:
        if pat.search(cmd):
            categories.append(cat)
            if why not in reasons:
                reasons.append(why)

    stripped_redirects = re.sub(r"[0-9*&]*>\s*(?:\$null|nul)\b", "", cmd, flags=re.I)
    if _SHELL_REDIRECT_RE.search(stripped_redirects):
        if "filesystem_write" not in categories:
            categories.append("filesystem_write")
            reasons.append("Redirects shell output to a file")

    if not categories and _PS_MUTATING_VERB_RE.search(cmd):
        # Allow Start-Process alone for harmless benign GUI apps only? Flag non-Get mutators safely.
        m_verb = _PS_MUTATING_VERB_RE.search(cmd)
        categories.append("state_mutation")
        reasons.append(f"Runs state-changing PowerShell cmdlet ({m_verb.group(0)})")

    is_danger = len(categories) > 0
    is_critical = any(c in categories for c in ("destructive", "registry", "service_security", "privilege_remote"))
    risk_level = "critical" if is_critical else ("dangerous" if is_danger else "normal")
    return {
        "risk": risk_level,
        "is_dangerous": is_danger,
        "categories": categories or ["shell_read"],
        "reason": "; ".join(reasons) if reasons else "Standard read-only/diagnostic command",
        "requires_approval_in_balanced": is_danger,
        "requires_approval_in_manual": True,
    }


def _resolve_python_binary() -> str:
    if not getattr(sys, "frozen", False) and sys.executable and os.path.basename(sys.executable).lower().startswith("python"):
        return sys.executable
    return shutil.which("python") or shutil.which("py") or ""


def execute_system_command(
    command: str,
    shell: str = "powershell",
    enforce_policy: bool = True,
    timeout: float = None,
    cwd: str = None,
) -> dict:
    """Runs PowerShell, CMD, or Python silently with zero console popup windows and UTF-8 output."""
    start_time = time.time()
    clean_cmd = (command or "").strip()
    shell_norm = (shell or "powershell").strip().lower()
    if not clean_cmd:
        return {"success": False, "stdout": "", "stderr": "Empty command", "exit_code": 1, "duration": 0.0, "command": "", "shell": shell_norm}

    try:
        cfg = db.load_config() if hasattr(db, "load_config") else {}
    except Exception:
        cfg = {}

    if enforce_policy:
        if get_effective_execution_mode(cfg) == "disabled":
            return {
                "success": False,
                "stdout": "",
                "stderr": "System command execution is disabled by user policy in Settings.",
                "exit_code": -1,
                "duration": 0.0,
                "command": clean_cmd,
                "shell": shell_norm,
            }

    raw_to = timeout if timeout is not None else cfg.get("command_timeout_seconds")
    try:
        eff_timeout = float(raw_to if raw_to is not None else 0.0)
    except Exception:
        eff_timeout = 0.0
    # 0 = Unlimited (for long builds/scripts); otherwise allow up to 24 hours cleanly
    eff_timeout = None if eff_timeout <= 0 else max(5.0, min(86400.0, eff_timeout))

    run_kwargs = _hidden_subprocess_kwargs()
    if eff_timeout is not None:
        run_kwargs["timeout"] = eff_timeout
    if cwd and os.path.isdir(cwd):
        run_kwargs["cwd"] = cwd

    if shell_norm in ("python", "py"):
        py_bin = _resolve_python_binary()
        if not py_bin:
            return {
                "success": False,
                "stdout": "",
                "stderr": "Python interpreter was not found on system PATH.",
                "exit_code": 1,
                "duration": 0.0,
                "command": clean_cmd,
                "shell": "python",
            }
        try:
            res = subprocess.run([py_bin, "-c", clean_cmd], **run_kwargs)
            dur = round(time.time() - start_time, 2)
            out_txt = _truncate_output(res.stdout)
            err_txt = _truncate_output(res.stderr)
            if cfg.get("enable_secret_redaction", True):
                try:
                    import crypto_audio
                    out_txt = crypto_audio.redact_secrets(out_txt)
                    err_txt = crypto_audio.redact_secrets(err_txt)
                except Exception:
                    pass
            return {
                "success": res.returncode == 0,
                "stdout": out_txt,
                "stderr": err_txt,
                "exit_code": res.returncode,
                "duration": dur,
                "command": clean_cmd,
                "shell": "python",
            }
        except subprocess.TimeoutExpired:
            to_sec = int(eff_timeout or 0)
            return {
                "success": False,
                "stdout": "",
                "stderr": f"Python execution timed out after {to_sec} seconds.",
                "exit_code": -1,
                "duration": round(float(eff_timeout or 0.0), 2),
                "command": clean_cmd,
                "shell": "python",
            }
        except Exception as e:
            return {
                "success": False,
                "stdout": "",
                "stderr": str(e),
                "exit_code": 1,
                "duration": round(time.time() - start_time, 2),
                "command": clean_cmd,
                "shell": "python",
            }

    # Auto-wrap standalone interactive GUI binary lines so they never block
    gui_names = {
        'notepad', 'notepad.exe', 'explorer', 'explorer.exe', 'calc', 'calc.exe',
        'mspaint', 'mspaint.exe', 'code', 'code.cmd', 'code.exe', 'taskmgr', 'taskmgr.exe'
    }
    code_cli_flags = ('--version', '-v', '--help', '-h', '--list-extensions', '--status', '--telemetry')
    wrapped_lines = []
    use_cmd_shell = shell_norm in ("cmd", "bat")
    for line in clean_cmd.splitlines():
        trimmed = line.strip()
        parts = trimmed.split(None, 1)
        is_compound = any(tok in trimmed for tok in ('|', ';', '&&', '||'))
        is_code_cli = bool(parts and parts[0].lower() in ('code', 'code.cmd', 'code.exe') and len(parts) > 1 and any(f in parts[1].lower() for f in code_cli_flags))
        if parts and parts[0].lower() in gui_names and not is_compound and not is_code_cli and not trimmed.lower().startswith(('start-process', 'start ', '& ')):
            indent = line[:len(line) - len(line.lstrip())]
            binary = parts[0]
            args = parts[1].strip() if len(parts) > 1 else ''
            if not use_cmd_shell:
                if args:
                    if not ((args.startswith("'") and args.endswith("'")) or (args.startswith('"') and args.endswith('"'))):
                        args = "'" + args.replace("'", "''") + "'"
                    wrapped_lines.append(f"{indent}Start-Process {binary} -ArgumentList {args}")
                else:
                    wrapped_lines.append(f"{indent}Start-Process {binary}")
            else:
                wrapped_lines.append(f'{indent}start "" {trimmed}')
        else:
            wrapped_lines.append(line)
    clean_cmd = "\n".join(wrapped_lines)

    try:
        if use_cmd_shell:
            shell_cmd = ["cmd.exe", "/d", "/c", clean_cmd]
        else:
            ps_script = (
                "$ProgressPreference = 'SilentlyContinue'; "
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "$OutputEncoding = [System.Text.Encoding]::UTF8;\n"
                f"{clean_cmd}"
            )
            shell_cmd = [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                ps_script,
            ]
        res = subprocess.run(shell_cmd, **run_kwargs)
        dur = round(time.time() - start_time, 2)
        out_txt = _truncate_output(res.stdout)
        err_txt = _truncate_output(res.stderr)
        if cfg.get("enable_secret_redaction", True):
            try:
                import crypto_audio
                out_txt = crypto_audio.redact_secrets(out_txt)
                err_txt = crypto_audio.redact_secrets(err_txt)
            except Exception:
                pass
        return {
            "success": res.returncode == 0,
            "stdout": out_txt,
            "stderr": err_txt,
            "exit_code": res.returncode,
            "duration": dur,
            "command": clean_cmd,
            "shell": "cmd" if use_cmd_shell else "powershell",
        }
    except subprocess.TimeoutExpired:
        to_sec = int(eff_timeout or 0)
        return {
            "success": False,
            "stdout": "",
            "stderr": f"Command timed out after {to_sec} seconds.",
            "exit_code": -1,
            "duration": round(float(eff_timeout or 0.0), 2),
            "command": clean_cmd,
            "shell": "cmd" if use_cmd_shell else "powershell",
        }
    except Exception as e:
        return {
            "success": False,
            "stdout": "",
            "stderr": str(e),
            "exit_code": 1,
            "duration": round(time.time() - start_time, 2),
            "command": clean_cmd,
            "shell": "cmd" if use_cmd_shell else "powershell",
        }

def execute_mcp_tool(tool_name: str, arguments: dict = None, enforce_policy: bool = True) -> dict:
    """Executes a standard Model Context Protocol (MCP) tool securely and returns structured JSON."""
    args = arguments or {}
    start_time = time.time()

    if enforce_policy and tool_name in ("execute_command", "execute_powershell", "run_python", "launch_app", "open_file", "write_file"):
        try:
            cfg = db.load_config() if hasattr(db, "load_config") else {}
            if get_effective_execution_mode(cfg) == "disabled":
                return {
                    "success": False,
                    "tool": tool_name,
                    "error": f"Tool '{tool_name}' execution is disabled by user policy in Settings.",
                    "duration": 0.0
                }
        except Exception:
            pass
    
    try:
        if tool_name == "search_files":
            search_path = os.path.expandvars(os.path.expanduser(args.get("path", ".")))
            pattern = args.get("pattern", "*")
            max_results = int(args.get("max_results", 300))
            import fnmatch
            matches = []
            skip_dirs = {'.git', 'node_modules', '__pycache__', '.venv', 'venv', '$recycle.bin', 'system volume information'}
            deadline = time.time() + 30.0
            if os.path.exists(search_path):
                for root, dirs, files in os.walk(search_path):
                    dirs[:] = [d for d in dirs if d.lower() not in skip_dirs]
                    if time.time() > deadline:
                        break
                    for fname in files:
                        if fnmatch.fnmatch(fname.lower(), pattern.lower()):
                            full_p = os.path.join(root, fname)
                            try:
                                sz = os.path.getsize(full_p)
                                mtime = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(os.path.getmtime(full_p)))
                            except Exception:
                                sz = 0
                                mtime = ""
                            matches.append({
                                "name": fname,
                                "path": full_p,
                                "size_bytes": sz,
                                "modified": mtime
                            })
                            if len(matches) >= max_results:
                                break
                    if len(matches) >= max_results:
                        break
            return {
                "success": True,
                "tool": tool_name,
                "path": search_path,
                "pattern": pattern,
                "total_found": len(matches),
                "matches": matches,
                "duration": round(time.time() - start_time, 2)
            }
            
        elif tool_name == "list_directory":
            dir_path = os.path.expandvars(os.path.expanduser(args.get("path", ".")))
            recursive = bool(args.get("recursive", False))
            items = []
            skip_dirs = {'.git', 'node_modules', '__pycache__', '.venv', 'venv'}
            if os.path.exists(dir_path) and os.path.isdir(dir_path):
                if recursive:
                    for root, dirs, files in os.walk(dir_path):
                        dirs[:] = [d for d in dirs if d.lower() not in skip_dirs]
                        rel_root = os.path.relpath(root, dir_path)
                        for d in dirs:
                            rel_p = d if rel_root == "." else os.path.join(rel_root, d)
                            items.append({"name": rel_p, "is_dir": True, "size_bytes": 0})
                            if len(items) >= 200:
                                break
                        for f in files:
                            if len(items) >= 200:
                                break
                            rel_p = f if rel_root == "." else os.path.join(rel_root, f)
                            full_p = os.path.join(root, f)
                            try:
                                sz = os.path.getsize(full_p)
                            except Exception:
                                sz = 0
                            items.append({"name": rel_p, "is_dir": False, "size_bytes": sz})
                        if len(items) >= 200:
                            break
                else:
                    with os.scandir(dir_path) as entries:
                        for entry in entries:
                            try:
                                is_dir = entry.is_dir()
                                sz = entry.stat().st_size if not is_dir else 0
                                items.append({
                                    "name": entry.name,
                                    "is_dir": is_dir,
                                    "size_bytes": sz
                                })
                            except Exception:
                                pass
                            if len(items) >= 200:
                                break
            return {
                "success": True,
                "tool": tool_name,
                "path": dir_path,
                "count": len(items),
                "items": items,
                "duration": round(time.time() - start_time, 2)
            }

        elif tool_name == "read_file":
            fpath = os.path.expandvars(os.path.expanduser(args.get("path", "")))
            max_bytes = int(args.get("max_bytes", 250000))
            if not os.path.exists(fpath):
                return {"success": False, "tool": tool_name, "error": f"File not found: {fpath}"}
            size = os.path.getsize(fpath)
            with open(fpath, "rb") as f:
                raw_bytes = f.read(max_bytes)
            try:
                content = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                content = raw_bytes.decode("latin-1", errors="replace")
            return {
                "success": True,
                "tool": tool_name,
                "path": fpath,
                "size_bytes": size,
                "truncated": size > max_bytes,
                "content": content,
                "duration": round(time.time() - start_time, 2)
            }

        elif tool_name == "write_file":
            fpath = os.path.expandvars(os.path.expanduser(args.get("path", "")))
            content = args.get("content", "")
            parent_dir = os.path.dirname(os.path.abspath(fpath))
            if parent_dir:
                os.makedirs(parent_dir, exist_ok=True)
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(content)
            return {
                "success": True,
                "tool": tool_name,
                "path": fpath,
                "bytes_written": len(content.encode("utf-8")),
                "duration": round(time.time() - start_time, 2)
            }

        elif tool_name in ("open_file", "launch_app"):
            target = os.path.expandvars(os.path.expanduser(args.get("path") or args.get("app") or args.get("target", "")))
            if not target:
                return {"success": False, "tool": tool_name, "error": "Path or application name required"}
            # Launch detached on Windows so GUI apps (e.g. Chrome) never stall waiting on inherited PowerShell pipes
            launch_err = ""
            if os.name == "nt":
                try:
                    os.startfile(target)
                    return {
                        "success": True,
                        "tool": tool_name,
                        "target": target,
                        "stdout": f"Launched {target}",
                        "stderr": "",
                        "exit_code": 0,
                        "duration": round(time.time() - start_time, 2),
                    }
                except Exception as os_err:
                    launch_err = str(os_err)
                try:
                    flags = (
                        getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
                        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                    )
                    subprocess.Popen(
                        [target],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=flags,
                        close_fds=True,
                    )
                    return {
                        "success": True,
                        "tool": tool_name,
                        "target": target,
                        "stdout": f"Launched {target}",
                        "stderr": "",
                        "exit_code": 0,
                        "duration": round(time.time() - start_time, 2),
                    }
                except Exception as popen_err:
                    launch_err = launch_err or str(popen_err)
            safe_target = target.replace("'", "''")
            res = execute_system_command(
                f"Start-Process -FilePath '{safe_target}'",
                enforce_policy=False,
                timeout=8,
            )
            return {
                "success": res["success"],
                "tool": tool_name,
                "target": target,
                "stdout": res["stdout"] or (f"Launched {target}" if res["success"] else ""),
                "stderr": res["stderr"] or (launch_err if not res["success"] else ""),
                "exit_code": res["exit_code"],
                "duration": round(time.time() - start_time, 2),
            }

        elif tool_name == "get_system_info":
            import platform
            sys_info = {
                "platform": platform.platform(),
                "processor": platform.processor(),
                "python_version": platform.python_version(),
                "user": os.environ.get("USERNAME", ""),
                "computer_name": os.environ.get("COMPUTERNAME", "")
            }
            try:
                import psutil
                mem = psutil.virtual_memory()
                disk = psutil.disk_usage('C:')
                sys_info["ram_total_gb"] = round(mem.total / (1024**3), 2)
                sys_info["ram_available_gb"] = round(mem.available / (1024**3), 2)
                sys_info["disk_c_free_gb"] = round(disk.free / (1024**3), 2)
                sys_info["cpu_percent"] = psutil.cpu_percent(interval=None)
            except Exception:
                pass
            return {
                "success": True,
                "tool": tool_name,
                "info": sys_info,
                "duration": round(time.time() - start_time, 2)
            }

        elif tool_name == "fetch_url":
            target_url = args.get("url", "")
            max_chars = int(args.get("max_chars", 100000))
            if not target_url.startswith(("http://", "https://")):
                return {"success": False, "tool": tool_name, "error": "Invalid URL protocol"}
            req = urllib.request.Request(target_url, headers={"User-Agent": "AntigravityFlowAssistant/2.0"})
            with urllib.request.urlopen(req, timeout=15.0) as resp:
                raw_html = resp.read(2_000_000).decode("utf-8", errors="replace")
                import html as _html
                import re
                clean = re.sub(r'<script[\s\S]*?</script>', '', raw_html, flags=re.I)
                clean = re.sub(r'<style[\s\S]*?</style>', '', clean, flags=re.I)
                clean = re.sub(r'<[^>]+>', ' ', clean)
                clean = _html.unescape(clean)
                clean = re.sub(r'\s+', ' ', clean).strip()
            return {
                "success": True,
                "tool": tool_name,
                "url": target_url,
                "content": clean[:max_chars],
                "duration": round(time.time() - start_time, 2)
            }

        elif tool_name == "web_search":
            query = str(args.get("query") or "").strip()
            if not query:
                return {"success": False, "tool": tool_name, "error": "Search query required"}
            try:
                max_results = max(1, min(8, int(args.get("max_results") or 5)))
            except Exception:
                max_results = 5
            search_res = search_web_unified(query, max_results=max_results)
            return {
                "success": True,
                "tool": tool_name,
                "query": search_res.get("query") or query,
                "results": search_res.get("results") or [],
                "duration": round(time.time() - start_time, 2)
            }

        elif tool_name in ("execute_command", "execute_powershell"):
            cmd = args.get("command", "")
            shell = args.get("shell", "powershell")
            cmd_res = execute_system_command(cmd, shell=shell, enforce_policy=enforce_policy)
            return {
                "success": cmd_res["success"],
                "tool": tool_name,
                "command": cmd,
                "stdout": cmd_res["stdout"],
                "stderr": cmd_res["stderr"],
                "exit_code": cmd_res["exit_code"],
                "duration": cmd_res["duration"]
            }
        elif tool_name == "run_python":
            code = args.get("code") or args.get("command") or ""
            cmd_res = execute_system_command(code, shell="python", enforce_policy=enforce_policy)
            return {
                "success": cmd_res["success"],
                "tool": tool_name,
                "command": code,
                "stdout": cmd_res["stdout"],
                "stderr": cmd_res["stderr"],
                "exit_code": cmd_res["exit_code"],
                "duration": cmd_res["duration"]
            }
        elif tool_name == "capture_fresh_screen":
            cap = capture_screen(enforce_policy=False, play_chime=False)
            if not cap.get("success") or not cap.get("file_path") or not os.path.exists(cap["file_path"]):
                return {"success": False, "tool": tool_name, "error": cap.get("error") or "Fresh screen capture failed"}
            fp = cap["file_path"]
            mime_type = "image/png" if fp.lower().endswith(".png") else "image/jpeg"
            with open(fp, "rb") as f:
                raw_b64 = base64.b64encode(f.read()).decode("ascii")
            app_nm, win_tl = system_context.get_fast_foreground_app_info()
            return {
                "success": True,
                "tool": tool_name,
                "width": cap.get("width"),
                "height": cap.get("height"),
                "active_app": app_nm,
                "active_window_title": win_tl,
                "duration": round(time.time() - start_time, 2),
                "_media_item": {"mimeType": mime_type, "inlineData": raw_b64},
            }
        elif tool_name == "list_open_windows":
            import desktop_control
            res = desktop_control.list_open_windows(max_windows=int(args.get("max_windows") or 80))
            res["tool"] = tool_name
            res["duration"] = round(time.time() - start_time, 2)
            return res
        elif tool_name == "focus_window":
            import desktop_control
            res = desktop_control.focus_window(
                title_query=str(args.get("title_query") or args.get("title") or ""),
                process_name=str(args.get("process_name") or args.get("process") or ""),
                hwnd=int(args.get("hwnd") or 0),
            )
            res["tool"] = tool_name
            res["duration"] = round(time.time() - start_time, 2)
            return res
        elif tool_name == "get_ui_elements":
            import desktop_control
            res = desktop_control.get_ui_elements(
                max_elements=int(args.get("max_elements") or 150),
                window_title_filter=str(args.get("window_title") or ""),
            )
            res["tool"] = tool_name
            res["duration"] = round(time.time() - start_time, 2)
            return res
        elif tool_name == "click_screen":
            import desktop_control
            res = desktop_control.click_screen(
                x=float(args.get("x", 500)),
                y=float(args.get("y", 500)),
                button=str(args.get("button") or "left"),
                clicks=int(args.get("clicks") or 1),
                coord_space=str(args.get("coord_space") or "normalized_1000"),
            )
            res["tool"] = tool_name
            res["duration"] = round(time.time() - start_time, 2)
            return res
        elif tool_name == "click_ui_element":
            import desktop_control
            res = desktop_control.click_ui_element(
                name=str(args.get("name") or ""),
                control_type=str(args.get("control_type") or ""),
                window_title=str(args.get("window_title") or ""),
                double_click=bool(args.get("double_click", False)),
                right_click=bool(args.get("right_click", False)),
            )
            res["tool"] = tool_name
            res["duration"] = round(time.time() - start_time, 2)
            return res
        elif tool_name == "move_mouse":
            import desktop_control
            res = desktop_control.move_mouse(
                x=float(args.get("x", 500)),
                y=float(args.get("y", 500)),
                coord_space=str(args.get("coord_space") or "normalized_1000"),
            )
            res["tool"] = tool_name
            res["duration"] = round(time.time() - start_time, 2)
            return res
        elif tool_name == "drag_mouse":
            import desktop_control
            res = desktop_control.drag_mouse(
                start_x=float(args.get("start_x", 500)),
                start_y=float(args.get("start_y", 500)),
                end_x=float(args.get("end_x", 500)),
                end_y=float(args.get("end_y", 500)),
                button=str(args.get("button") or "left"),
                coord_space=str(args.get("coord_space") or "normalized_1000"),
            )
            res["tool"] = tool_name
            res["duration"] = round(time.time() - start_time, 2)
            return res
        elif tool_name == "scroll_screen":
            import desktop_control
            res = desktop_control.scroll_screen(
                delta_y=int(args.get("delta_y", -3)),
                delta_x=int(args.get("delta_x", 0)),
                x=float(args["x"]) if args.get("x") is not None else None,
                y=float(args["y"]) if args.get("y") is not None else None,
                coord_space=str(args.get("coord_space") or "normalized_1000"),
            )
            res["tool"] = tool_name
            res["duration"] = round(time.time() - start_time, 2)
            return res
        elif tool_name == "type_text":
            import desktop_control
            res = desktop_control.type_text(
                text=str(args.get("text") or ""),
                press_enter=bool(args.get("press_enter", False)),
                clear_first=bool(args.get("clear_first", False)),
            )
            res["tool"] = tool_name
            res["duration"] = round(time.time() - start_time, 2)
            return res
        elif tool_name == "press_hotkey":
            import desktop_control
            res = desktop_control.press_hotkey(keys=str(args.get("keys") or ""))
            res["tool"] = tool_name
            res["duration"] = round(time.time() - start_time, 2)
            return res
        else:
            return {"success": False, "tool": tool_name, "error": f"Unknown MCP tool: {tool_name}"}
    except Exception as e:
        return {
            "success": False,
            "tool": tool_name,
            "error": str(e),
            "duration": round(time.time() - start_time, 2)
        }

def search_web_unified(query: str, max_results: int = 4) -> dict:
    """Searches DuckDuckGo Instant Answers and Wikipedia for real-time web citations."""
    if not query or not query.strip():
        return {"query": query, "results": []}

    clean_q = query.strip()
    # Strip common conversational preambles
    preambles = (
        "can you search the web for ", "can you search web for ", "can you search for ",
        "please search the web for ", "please search web for ", "please search for ",
        "search the web for ", "search web for ", "search the internet for ", "search for ",
        "find on the web ", "find online ", "look up on the web ", "look up online ",
        "google ", "look up ", "who is ", "what is ", "what are ", "tell me about "
    )
    for p in preambles:
        if clean_q.lower().startswith(p):
            clean_q = clean_q[len(p):].strip()
            break
    clean_q = clean_q.rstrip("?!. ")

    results = []

    # 1. DuckDuckGo Instant Answers
    try:
        import urllib.parse
        q_enc = urllib.parse.quote(clean_q)
        url = f"https://api.duckduckgo.com/?q={q_enc}&format=json&no_html=1&skip_disambig=1"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            abstract = data.get("AbstractText") or data.get("Abstract")
            abstract_url = data.get("AbstractURL")
            heading = data.get("Heading") or clean_q
            if abstract:
                results.append({
                    "title": heading,
                    "snippet": abstract,
                    "url": abstract_url or "https://duckduckgo.com",
                    "source": "DuckDuckGo"
                })
            for topic in data.get("RelatedTopics", [])[:3]:
                if isinstance(topic, dict) and "Text" in topic:
                    results.append({
                        "title": topic.get("FirstURL", "").split("/")[-1].replace("_", " ") or clean_q,
                        "snippet": topic["Text"],
                        "url": topic.get("FirstURL") or "https://duckduckgo.com",
                        "source": "Web Reference"
                    })
    except Exception:
        pass

    # 2. Wikipedia Search API
    try:
        import urllib.parse
        import re
        q_enc = urllib.parse.quote(clean_q)
        url = f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch={q_enc}&format=json&utf8=1"
        req = urllib.request.Request(url, headers={"User-Agent": "AntigravityFlowAssistant/2.0"})
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            items = data.get("query", {}).get("search", [])
            for item in items[:3]:
                title = item.get("title", "")
                snippet = re.sub(r'<[^>]+>', '', item.get("snippet", "")).strip()
                article_url = f"https://en.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
                results.append({
                    "title": title,
                    "snippet": snippet,
                    "url": article_url,
                    "source": "Wikipedia"
                })
    except Exception:
        pass

    return {
        "success": True,
        "query": clean_q,
        "results": results[:max_results]
    }

def _format_model_key_title(key: str) -> str:
    """Formats a model key slug (e.g. 'gemini-helium-high') into a clean display label."""
    parts = [p for p in str(key or "").replace("-", " ").replace("_", " ").split() if p]
    out = []
    for p in parts:
        pl = p.lower()
        if pl in ("xhigh", "gpt", "oss", "lite", "pro"):
            out.append("XHigh" if pl == "xhigh" else ("GPT" if pl == "gpt" else ("OSS" if pl == "oss" else p.capitalize())))
        elif pl == "4" and out and out[-1].lower() == "gemini":
            continue
        else:
            out.append(p.capitalize())
    return " ".join(out)


def _rpc_post_json(port: int, csrf_token: str, method: str, payload: dict = None, timeout: float = 3.0) -> dict:
    """Performs a synchronous gRPC-web+json POST validating HTTP status and gRPC headers."""
    conn = None
    try:
        headers = {
            "content-type": "application/grpc-web+json",
            "x-codeium-csrf-token": csrf_token,
            "x-grpc-web": "1"
        }
        conn = llm_refiner.open_local_connection(int(port), timeout=timeout)
        frame = llm_refiner.make_grpc_web_frame(json.dumps(payload or {}).encode("utf-8"))
        conn.request("POST", f"/exa.language_server_pb.LanguageServerService/{method}", body=frame, headers=headers)
        res = conn.getresponse()
        raw = res.read()
        gs = res.getheader("grpc-status")
        data, t_gs, _t_gm = llm_refiner._parse_grpc_web_unary_body(raw)
        if gs in (None, "", "0") and t_gs not in (None, "", "0"):
            gs = t_gs
        if res.status != 200 or (gs is not None and gs not in ("0", "")):
            return {}
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass
    return {}


def _apply_dynamic_thinking_groups(raw_models: list, user_status: dict) -> list:
    """Groups Antigravity thinking-tier model families and binds dynamic supportedThinkingLevels."""
    cc_data = (user_status.get("cascadeModelConfigData") or {}) if isinstance(user_status, dict) else {}
    grouped_raw = cc_data.get("groupedModels")
    grouped_map = grouped_raw if isinstance(grouped_raw, dict) else {}
    client_cfgs = cc_data.get("clientModelConfigs") or []
    cfg_by_id = {}
    for cfg in client_cfgs:
        if isinstance(cfg, dict):
            mid = (cfg.get("modelOrAlias") or {}).get("model")
            if mid:
                cfg_by_id[mid] = cfg

    # Index non-tiered members per groupedModel family prefix
    group_entries = {}
    consumed_ids = set()
    for g_key, g_info in grouped_map.items():
        if not isinstance(g_info, dict):
            continue
        raw_tiers = g_info.get("supportedThinkingLevels") or []
        if not isinstance(raw_tiers, list) or not raw_tiers:
            continue
        prefix = f"{g_key.lower()}-"
        tier_suffixes = {
            str(t.get("thinkingSuffix") or t.get("value") or "").strip().lower()
            for t in raw_tiers
            if isinstance(t, dict)
        }
        members = [
            m for m in raw_models
            if (m.get("key") or "").lower().startswith(prefix)
            and "-tiered-" not in (m.get("key") or "").lower()
            and (m.get("key") or "").lower()[len(prefix):] in tier_suffixes
        ]
        if not members:
            continue

        supported_levels = []
        variant_ids = {}
        matched_by_suffix = {}
        for m in members:
            mkey_l = (m.get("key") or "").lower()
            suffix = mkey_l[len(prefix):] if mkey_l.startswith(prefix) else ""
            if suffix:
                matched_by_suffix[suffix] = m
            consumed_ids.add(m.get("modelId"))

        # Suppress redundant "-tiered-" siblings covered by this dynamic group
        for m in raw_models:
            mk = (m.get("key") or "").lower()
            if mk.startswith(prefix + "tiered-"):
                consumed_ids.add(m.get("modelId"))

        for tier in raw_tiers:
            if not isinstance(tier, dict):
                continue
            s_val = str(tier.get("thinkingSuffix") or tier.get("value") or "").strip().lower()
            s_lbl = str(tier.get("thinkingDisplayName") or tier.get("label") or s_val.capitalize()).strip()
            if not s_val:
                continue
            matched_m = matched_by_suffix.get(s_val)
            m_id = (matched_m.get("modelId") if matched_m else "") or ""
            if m_id:
                variant_ids[s_val] = m_id
            supported_levels.append({"value": s_val, "label": s_lbl, "modelId": m_id})

        rep_src = (
            matched_by_suffix.get("high")
            or matched_by_suffix.get("medium")
            or matched_by_suffix.get("low")
            or members[0]
        )
        rep = dict(rep_src)
        clean_name = str(g_info.get("displayName") or "").strip() or re.sub(r"\s*\([^)]*\)\s*$", "", rep.get("label") or "").strip() or rep.get("label")
        rep["key"] = g_key
        rep["label"] = clean_name
        rep["displayName"] = clean_name
        rep["groupKey"] = g_key
        rep["hasThinkingLevels"] = bool(supported_levels)
        rep["supportedThinkingLevels"] = supported_levels
        rep["variantIds"] = variant_ids
        rep["isPrimary"] = any(mm.get("isPrimary") for mm in members)
        rep["recommended"] = any(mm.get("recommended") for mm in members)
        rep["section"] = "primary" if rep["isPrimary"] else rep.get("section", "other")
        group_entries[members[0].get("modelId")] = rep

    out = []
    for m in raw_models:
        mid = m.get("modelId")
        if mid in group_entries:
            out.append(group_entries[mid])
            continue
        if mid in consumed_ids:
            continue
        item = dict(m)
        ccfg = cfg_by_id.get(mid) or {}
        raw_lvl = ccfg.get("supportedThinkingLevels") or []
        if isinstance(raw_lvl, list) and len(raw_lvl) > 0:
            item["supportedThinkingLevels"] = [
                {
                    "value": str(t.get("thinkingSuffix") or t.get("value") or "").strip().lower(),
                    "label": str(t.get("thinkingDisplayName") or t.get("label") or "").strip(),
                    "modelId": mid,
                }
                for t in raw_lvl
                if isinstance(t, dict) and (t.get("thinkingSuffix") or t.get("value"))
            ]
            item["hasThinkingLevels"] = bool(item["supportedThinkingLevels"])
        elif ccfg.get("supportsAdaptiveThinking"):
            item["supportedThinkingLevels"] = [
                {"value": "low", "label": "Low", "modelId": mid},
                {"value": "medium", "label": "Medium", "modelId": mid},
                {"value": "high", "label": "High", "modelId": mid},
            ]
            item["hasThinkingLevels"] = True
        else:
            item["supportedThinkingLevels"] = []
            item["hasThinkingLevels"] = False
        out.append(item)
    return out


def get_available_models_catalog() -> dict:
    """Fetches live, non-disabled AI models directly from the installed Antigravity app."""
    catalog_path = os.path.join(db.DATA_DIR, "models_cache.json")
    raw_models = {}
    user_status = {}
    fetched_live = False

    auth_state = llm_refiner.get_antigravity_auth_status(allow_start=True)
    if not auth_state.get("installed"):
        db.clear_user_profile()
        return {
            "success": False,
            "catalogVersion": 4,
            "authenticated": False,
            "loggedOut": False,
            "primaryModels": [],
            "allModels": [],
            "totalCount": 0,
            "error": "Google Antigravity is not installed."
        }
    if auth_state.get("logged_out"):
        db.clear_user_profile()
        return {
            "success": False,
            "catalogVersion": 4,
            "authenticated": False,
            "loggedOut": True,
            "primaryModels": [],
            "allModels": [],
            "totalCount": 0,
            "error": "You are signed out of Google Antigravity. Sign in to load AI models."
        }

    try:
        port, csrf_token = llm_refiner.discover_server()
        us_data = _rpc_post_json(port, csrf_token, "GetUserStatus", {}, timeout=3.0)
        if isinstance(us_data, dict) and us_data.get("userStatus"):
            user_status = us_data.get("userStatus") or {}
            if (
                user_status.get("email")
                or user_status.get("name")
                or (user_status.get("cascadeModelConfigData") or {}).get("clientModelConfigs")
            ):
                fetched_live = True
        av_data = _rpc_post_json(port, csrf_token, "GetAvailableModels", {}, timeout=3.0)
        if isinstance(av_data, dict):
            raw_models = (av_data.get("response") or {}).get("models") or {}
            if raw_models and (fetched_live or auth_state.get("authenticated")):
                fetched_live = True
    except Exception:
        pass

    expected_email = (auth_state.get("email") or "").strip().lower()
    if not fetched_live:
        if os.path.exists(catalog_path):
            try:
                with open(catalog_path, "r", encoding="utf-8") as f:
                    cached = json.load(f) or {}
                cached_email = str(cached.get("accountEmail") or "").strip().lower()
                email_matches = (not expected_email) or (not cached_email) or (cached_email == expected_email)
                if email_matches and isinstance(cached, dict) and cached.get("catalogVersion", 1) >= 4 and cached.get("allModels"):
                    flash_def = llm_refiner.select_preferred_flash_lite_model(
                        cached["allModels"],
                        fallback=cached.get("defaultAssistantModel") or "",
                    )
                    if flash_def:
                        for cm in cached["allModels"]:
                            if isinstance(cm, dict):
                                cm["isDefault"] = (cm.get("modelId") == flash_def)
                        cached["defaultAssistantModel"] = flash_def
                        cached["defaultRefinerModel"] = flash_def
                    return {**cached, "cached": True, "authenticated": True, "loggedOut": False}
            except Exception:
                pass
        return {
            "success": False,
            "catalogVersion": 4,
            "authenticated": True,
            "loggedOut": False,
            "primaryModels": [],
            "allModels": [],
            "totalCount": 0,
            "offline": True,
            "error": "Antigravity backend unavailable to fetch live models."
        }

    # Index GetAvailableModels by model enum ID for metadata enrichment (quota, thinking, recommended)
    meta_by_id = {}
    display_name_counts = {}
    for k, v in (raw_models or {}).items():
        if not isinstance(v, dict):
            continue
        disp = (v.get("displayName") or "").strip()
        if disp:
            display_name_counts[disp] = display_name_counts.get(disp, 0) + 1
        mid = v.get("model") or ""
        if mid and mid not in meta_by_id:
            meta_by_id[mid] = (k, v)

    all_models = []
    seen_ids = set()

    # 1. Primary models directly from Antigravity's live clientModelConfigs (exact UI order & plan eligibility)
    cc_data = (user_status.get("cascadeModelConfigData") or {})
    default_asst_id = ((cc_data.get("defaultOverrideModelConfig") or {}).get("modelOrAlias") or {}).get("model") or ""

    for entry in (cc_data.get("clientModelConfigs") or []):
        if not isinstance(entry, dict) or entry.get("disabled"):
            continue
        moa = entry.get("modelOrAlias") or {}
        mid = moa.get("model") or moa.get("alias") or ""
        if not mid or mid in seen_ids:
            continue
        label = (entry.get("label") or "").strip()
        if not label:
            continue
        key, av_info = meta_by_id.get(mid, ("", {}))
        quota = (av_info.get("quotaInfo") or {}) if isinstance(av_info, dict) else {}
        rem_frac = quota.get("remainingFraction", 1.0)
        supports_thinking = bool(av_info.get("supportsThinking", True)) if av_info else ("(" in label or "thinking" in label.lower())
        has_explicit_tier_label = bool(re.search(r'\((low|medium|high|xhigh|minimal)\)$', label, re.I))
        seen_ids.add(mid)
        all_models.append({
            "key": key or mid,
            "modelId": mid,
            "label": label,
            "displayName": label,
            "tagTitle": entry.get("tagTitle") or (av_info.get("tagTitle") if isinstance(av_info, dict) else None),
            "supportsImages": bool(entry.get("supportsImages", True)),
            "supportsThinking": supports_thinking,
            "hasThinkingLevels": bool(supports_thinking and not has_explicit_tier_label),
            "thinkingBudget": av_info.get("thinkingBudget") if isinstance(av_info, dict) else None,
            "remainingFraction": round(float(rem_frac), 3) if rem_frac is not None else 1.0,
            "isPrimary": True,
            "isDefault": (mid == default_asst_id),
            "recommended": True,
            "section": "primary"
        })

    # 2. Additional active text/refiner models exposed by GetAvailableModels (skip disabled, tab_*, image-gen)
    for k, v in (raw_models or {}).items():
        if not isinstance(v, dict):
            continue
        kl = str(k).lower()
        if v.get("disabled") or "disabled" in kl or kl.startswith("tab_"):
            continue
        if "image" in kl or "nano-banana" in kl or kl.endswith("-tts"):
            continue
        mid = v.get("model") or ""
        if not mid or mid in seen_ids:
            continue

        raw_disp = (v.get("displayName") or "").strip()
        if not raw_disp or raw_disp == k or display_name_counts.get(raw_disp, 0) > 1:
            label = _format_model_key_title(k)
        else:
            label = raw_disp

        quota = v.get("quotaInfo") or {}
        rem_frac = quota.get("remainingFraction", 1.0)
        supports_thinking = bool(v.get("supportsThinking", False))
        has_explicit_tier_label = bool(re.search(r'(?:^|[\s\-_(])(low|medium|high|xhigh|minimal)(?:$|[\s\-_)])', f"{k} {label}", re.I))
        seen_ids.add(mid)
        all_models.append({
            "key": k,
            "modelId": mid,
            "label": label,
            "displayName": raw_disp or label,
            "tagTitle": v.get("tagTitle"),
            "supportsImages": bool(v.get("supportsImages", False)),
            "supportsThinking": supports_thinking,
            "hasThinkingLevels": bool(supports_thinking and not has_explicit_tier_label),
            "thinkingBudget": v.get("thinkingBudget"),
            "remainingFraction": round(float(rem_frac), 3) if rem_frac is not None else 1.0,
            "isPrimary": False,
            "isDefault": (mid == default_asst_id),
            "recommended": bool(v.get("recommended", False)),
            "section": "other"
        })

    # Determine optimal live defaults — prefer fastest available Gemini Flash Lite model (e.g. 3.5 > 3.1 > 2.5)
    active_ids = {m["modelId"] for m in all_models}
    ide_fallback_asst = default_asst_id if default_asst_id in active_ids else (
        next((m["modelId"] for m in all_models if m["isPrimary"]), "") or (all_models[0]["modelId"] if all_models else "")
    )
    preferred_flash_lite = llm_refiner.select_preferred_flash_lite_model(all_models, fallback=ide_fallback_asst)
    default_refiner_id = preferred_flash_lite
    default_asst_id = preferred_flash_lite

    all_models = _apply_dynamic_thinking_groups(all_models, user_status)

    for m in all_models:
        vmap = m.get("variantIds") if isinstance(m.get("variantIds"), dict) else {}
        m["isDefault"] = (m.get("modelId") == default_asst_id or default_asst_id in vmap.values())

    primary_models = [m for m in all_models if m.get("isPrimary")]
    if not primary_models:
        primary_models = all_models[:6]

    account_email = (user_status.get("email") or auth_state.get("email") or "").strip()
    result = {
        "success": True,
        "catalogVersion": 4,
        "authenticated": True,
        "loggedOut": False,
        "accountEmail": account_email,
        "fetchedAt": int(time.time()),
        "defaultAssistantModel": default_asst_id,
        "defaultRefinerModel": default_refiner_id,
        "primaryModels": primary_models,
        "allModels": all_models,
        "totalCount": len(all_models)
    }

    if len(all_models) > 0:
        try:
            os.makedirs(os.path.dirname(catalog_path), exist_ok=True)
            tmp_cat = f"{catalog_path}.{os.getpid()}.tmp"
            with open(tmp_cat, "w", encoding="utf-8") as f:
                json.dump(result, f, indent=2)
            os.replace(tmp_cat, catalog_path)
        except Exception:
            pass

    return result

get_available_models = get_available_models_catalog

def refine_voice_prompt(raw_text: str, model: str = None) -> dict:
    """Settles and polishes raw speech transcription via selected live Antigravity model,
    falling back seamlessly to alternate live models and deterministic cleanup on failure."""
    if not raw_text or not raw_text.strip():
        return {"success": False, "refined_text": "", "error": "Empty text"}

    clean_raw = raw_text.strip()
    cache = llm_refiner._read_live_models_cache()
    default_fast = cache.get("defaultRefinerModel") or llm_refiner.PRIMARY_MODEL
    requested = model or default_fast
    target_model = llm_refiner.resolve_model_id(requested, default_fast)

    sys_inst = (
        "You are an elite transcription settlement engine. The user spoke into a microphone. "
        "Clean up stutters ('I-I'), repeated words ('the the'), and verbal filler ('um', 'uh', 'like'). "
        "Format punctuation, capitalization, symbols, and numbers cleanly and naturally. "
        "Do NOT answer or fulfill the prompt—return ONLY the settled, refined user prompt text with no quotes or outer wrappers."
    )
    user_text = f"RAW SPEECH: {clean_raw}\nSETTLED PROMPT:"

    try:
        port, csrf_token = llm_refiner.discover_server()
        candidates = [target_model] + llm_refiner.get_live_fallback_models(exclude=target_model, prefer_fast=True)[:2]
        for cand in candidates:
            resp_text = llm_refiner._invoke_get_model_response(
                port, csrf_token, user_text, cand, timeout=4.5, system_prompt=sys_inst
            )
            if resp_text and resp_text.strip():
                return {
                    "success": True,
                    "refined_text": resp_text.strip(),
                    "raw_text": clean_raw,
                    "model": cand
                }
    except Exception:
        pass

    # Deterministic cleanup fallback when AI refinement fails
    cleaned_fallback = formatter.cleanup_transcript(clean_raw)
    return {
        "success": True,
        "refined_text": cleaned_fallback,
        "raw_text": clean_raw,
        "model": target_model,
        "fallback": True,
        "cleanup_fallback": True
    }

def is_screen_query(prompt: str) -> bool:
    """Detects whether a user prompt is requesting to analyze or solve something on their screen."""
    if not prompt or not prompt.strip():
        return False
    lower = prompt.lower()
    screen_triggers = (
        "on my screen", "on the screen", "on screen", "this screen", "my screen",
        "what is happening", "what's happening", "what is on", "what's on",
        "solve this question", "solve the question", "solve this problem", "solve the problem",
        "solve question", "solve problem", "look at my screen", "look at the screen",
        "look at screen", "read my screen", "read screen", "check my screen", "check screen",
        "what's on my screen", "what is on my screen", "what is on the screen",
        "what's on screen", "see my screen", "help with this question", "solve this",
        "analyze my screen", "inspect screen", "what question", "solve code on screen",
        "solve the code on my screen", "read what is on screen", "question on my screen",
        "problem on my screen", "error on my screen", "fix my screen"
    )
    return any(t in lower for t in screen_triggers)

def extract_screen_intelligence(screenshot_path: str = None) -> dict:
    """Extracts active application metadata, focused UI element,
    and text field contents from the user's active screen without OCR overhead."""
    target_img = screenshot_path or os.path.join(db.DATA_DIR, "latest_screenshot.jpg")

    sys_ctx = {}
    try:
        sys_ctx = system_context.get_active_system_context(
            include_window=True,
            include_cursor=True,
            include_focused=True,
            include_field=True,
            max_field_words=1000
        )
    except Exception as e:
        print(f"[Assistant] System context notice: {e}")

    field_content = sys_ctx.get("field_content", "")
    lines_count = len(field_content.splitlines()) if field_content else 0
    words_count = len(field_content.split()) if field_content else 0

    return {
        "app_name": sys_ctx.get("app_name", "Desktop"),
        "window_title": sys_ctx.get("window_title", ""),
        "focused_element": sys_ctx.get("focused_element", ""),
        "field_content": field_content,
        "lines_count": lines_count,
        "words_count": words_count,
        "screenshot_path": target_img if os.path.exists(target_img) else None
    }

def call_language_server_rpc(method: str, payload: dict, timeout: float = 35.0) -> dict:
    """Unified Connect-RPC / gRPC-web client for Codeium / Antigravity Language Server."""
    conn = None
    try:
        port, csrf_token = llm_refiner.discover_server()
        headers = {
            "content-type": "application/grpc-web+json",
            "x-codeium-csrf-token": csrf_token,
            "x-grpc-web": "1"
        }
        body = json.dumps(payload).encode("utf-8")
        frame = bytes([0]) + len(body).to_bytes(4, "big") + body
        conn = llm_refiner.open_local_connection(port, timeout=timeout)
        conn.request("POST", f"/exa.language_server_pb.LanguageServerService/{method}", body=frame, headers=headers)
        res = conn.getresponse()
        raw = res.read()
        gs = res.getheader("grpc-status")
        if res.status != 200 or (gs is not None and gs not in ("0", "")):
            gm = res.getheader("grpc-message") or ""
            print(f"[LanguageServer] RPC {method} gRPC error status={gs}: {gm[:140]}")
            return {}
        if len(raw) >= 5:
            pos = 0
            n = len(raw)
            while pos + 5 <= n:
                flag = raw[pos]
                length = int.from_bytes(raw[pos + 1:pos + 5], "big")
                pos += 5
                if length < 0 or pos + length > n:
                    break
                payload = raw[pos:pos + length]
                pos += length
                if flag & 0x80:
                    continue
                if flag == 0:
                    return json.loads(payload.decode("utf-8"))
    except Exception as e:
        print(f"[LanguageServer] RPC error for {method}: {e}")
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass
    return {}

def stage_media_artifact(b64_data: str, mime_type: str = "image/jpeg", display_name: str = "screen.jpg") -> str:
    """Stages an image base64 buffer into tempmediaStorage artifact and returns local URI."""
    try:
        res = call_language_server_rpc("SaveMediaAsArtifact", {
            "media": {
                "mimeType": mime_type,
                "inlineData": b64_data,
                "displayName": display_name
            }
        }, timeout=15.0)
        return res.get("uri") or ""
    except Exception as e:
        print(f"[Assistant] Error staging media artifact: {e}")
        return ""

_ASSISTANT_SESSION_LOCK = threading.Lock()
_ASSISTANT_SESSIONS = collections.OrderedDict()
_MAX_SESSION_COUNT = 100
_MAX_SESSION_MESSAGES = 200

_READONLY_TOOLS = [
    {
        "name": "search_files",
        "description": "Search files matching a glob pattern inside a folder.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Root directory path to search"},
                "pattern": {"type": "string", "description": "Glob filename pattern (e.g. '*.py')"},
                "max_results": {"type": "integer", "description": "Maximum matches to return"},
            },
            "required": ["path"],
        }),
    },
    {
        "name": "list_directory",
        "description": "List files and subdirectories in a local folder.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Directory path"},
                "recursive": {"type": "boolean", "description": "Whether to walk recursively"},
            },
            "required": ["path"],
        }),
    },
    {
        "name": "read_file",
        "description": "Read text contents of a local file.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path"},
                "max_bytes": {"type": "integer", "description": "Max bytes to read"},
            },
            "required": ["path"],
        }),
    },
    {
        "name": "get_system_info",
        "description": "Get Windows hardware, CPU, RAM, and disk space metrics.",
        "jsonSchemaString": json.dumps({"type": "object", "properties": {}, "required": []}),
    },
    {
        "name": "fetch_url",
        "description": "Fetch readable text content from an HTTP/HTTPS web URL.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Target HTTP/HTTPS URL"},
                "max_chars": {"type": "integer", "description": "Maximum characters to extract"},
            },
            "required": ["url"],
        }),
    },
    {
        "name": "web_search",
        "description": "Search the live web for current events, recent information, releases, documentation, prices, weather, or unfamiliar topics.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Concise search query"},
                "max_results": {"type": "integer", "description": "Maximum results (default 5)"},
            },
            "required": ["query"],
        }),
    },
]

_GUI_READONLY_TOOLS = [
    {
        "name": "capture_fresh_screen",
        "description": "Capture a fresh screenshot of the current Windows desktop so you can inspect the screen or verify the effect of a UI click/command.",
        "jsonSchemaString": json.dumps({"type": "object", "properties": {}, "required": []}),
    },
    {
        "name": "list_open_windows",
        "description": "List visible open application windows with titles, process names, and minimize/foreground state.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "max_windows": {"type": "integer", "description": "Maximum windows to list (default 35)"},
            },
            "required": [],
        }),
    },
    {
        "name": "get_ui_elements",
        "description": "Inspect interactive UI controls (buttons, inputs, tabs, menus) with names and normalized 0..1000 coordinates in the active or named window.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "window_title": {"type": "string", "description": "Optional substring of target window title"},
                "max_elements": {"type": "integer", "description": "Maximum elements (default 45)"},
            },
            "required": [],
        }),
    },
]

_GUI_MUTATING_TOOLS = [
    {
        "name": "focus_window",
        "description": "Bring an open Windows application window to the foreground (restoring it if minimized).",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "title_query": {"type": "string", "description": "Window title substring"},
                "process_name": {"type": "string", "description": "Process executable name such as chrome.exe or code.exe"},
            },
            "required": [],
        }),
    },
    {
        "name": "click_ui_element",
        "description": "Locate a named Windows UI control (button, tab, menu item, input box) via UI Automation and click it cleanly.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Visible label or AutomationId of the control"},
                "control_type": {"type": "string", "description": "Optional control type filter: Button, Edit, MenuItem, TabItem, CheckBox, ListItem"},
                "window_title": {"type": "string", "description": "Optional window title substring"},
                "double_click": {"type": "boolean", "description": "Set true for double-click"},
                "right_click": {"type": "boolean", "description": "Set true for right-click context menu"},
            },
            "required": ["name"],
        }),
    },
    {
        "name": "click_screen",
        "description": "Click mouse at screen coordinates (defaults to normalized_1000 where x,y are 0..1000 from top-left to bottom-right of primary screen).",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "X coordinate (0..1000 in normalized_1000)"},
                "y": {"type": "number", "description": "Y coordinate (0..1000 in normalized_1000)"},
                "button": {"type": "string", "description": "left, right, or middle (default left)"},
                "clicks": {"type": "integer", "description": "Click count: 1 single, 2 double (default 1)"},
                "coord_space": {"type": "string", "description": "normalized_1000 (default), normalized_1, or pixels"},
            },
            "required": ["x", "y"],
        }),
    },
    {
        "name": "move_mouse",
        "description": "Move the mouse cursor to screen coordinates (normalized_1000 by default).",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "coord_space": {"type": "string"},
            },
            "required": ["x", "y"],
        }),
    },
    {
        "name": "drag_mouse",
        "description": "Press and drag mouse from start_x,start_y to end_x,end_y (normalized_1000 by default).",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "start_x": {"type": "number"},
                "start_y": {"type": "number"},
                "end_x": {"type": "number"},
                "end_y": {"type": "number"},
                "button": {"type": "string"},
                "coord_space": {"type": "string"},
            },
            "required": ["start_x", "start_y", "end_x", "end_y"],
        }),
    },
    {
        "name": "scroll_screen",
        "description": "Scroll mouse wheel vertically (negative delta_y scrolls down, positive scrolls up) or horizontally.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "delta_y": {"type": "integer", "description": "Vertical scroll notches (e.g. -4 down, 4 up)"},
                "delta_x": {"type": "integer", "description": "Optional horizontal scroll notches"},
                "x": {"type": "number", "description": "Optional X to hover before scrolling"},
                "y": {"type": "number", "description": "Optional Y to hover before scrolling"},
                "coord_space": {"type": "string"},
            },
            "required": ["delta_y"],
        }),
    },
    {
        "name": "type_text",
        "description": "Type text directly into the currently focused field or editor cleanly without polling the clipboard history.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Text to enter"},
                "press_enter": {"type": "boolean", "description": "Press Enter after typing"},
                "clear_first": {"type": "boolean", "description": "Select-all and clear existing text first"},
            },
            "required": ["text"],
        }),
    },
    {
        "name": "press_hotkey",
        "description": "Send a keyboard shortcut or key such as 'ctrl+c', 'ctrl+v', 'alt+tab', 'win+r', 'enter', or 'esc'.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "keys": {"type": "string", "description": "Key combination like 'ctrl+s' or 'enter'"},
            },
            "required": ["keys"],
        }),
    },
]

_MUTATING_TOOLS = [
    {
        "name": "write_file",
        "description": "Create or overwrite a local file with the provided UTF-8 content.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Destination file path"},
                "content": {"type": "string", "description": "Full text content to write"},
            },
            "required": ["path", "content"],
        }),
    },
    {
        "name": "launch_app",
        "description": "Open a Windows application, file, or folder via Start-Process.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Executable name, file path, or URI"},
            },
            "required": ["path"],
        }),
    },
    {
        "name": "execute_powershell",
        "description": "Run a hidden Windows PowerShell command and return stdout, stderr, and exit code.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "PowerShell script or command line"},
            },
            "required": ["command"],
        }),
    },
    {
        "name": "run_python",
        "description": "Execute a silent Python snippet for calculations, data processing, or automation and return stdout/stderr.",
        "jsonSchemaString": json.dumps({
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "Python source code to execute"},
            },
            "required": ["code"],
        }),
    },
]


def _get_assistant_tools(enable_system_commands: bool, include_gui_tools: bool = True) -> list:
    tools = list(_READONLY_TOOLS)
    if include_gui_tools:
        tools.extend(_GUI_READONLY_TOOLS)
    if enable_system_commands:
        tools.extend(_MUTATING_TOOLS)
        if include_gui_tools:
            tools.extend(_GUI_MUTATING_TOOLS)
    return tools


def _prune_session_messages(messages: list) -> list:
    """Bounds session length and retains at most the 2 most recent inline media attachments."""
    trimmed = [dict(m) for m in (messages or [])[-_MAX_SESSION_MESSAGES:]]
    media_seen = 0
    for idx in range(len(trimmed) - 1, -1, -1):
        msg = trimmed[idx]
        if msg.get("media"):
            media_seen += 1
            if media_seen > 2:
                msg = {k: v for k, v in msg.items() if k != "media"}
                trimmed[idx] = msg
    return trimmed


def _load_session_messages(conversation_id: str) -> list:
    if not conversation_id:
        return []
    with _ASSISTANT_SESSION_LOCK:
        msgs = _ASSISTANT_SESSIONS.get(conversation_id)
        if msgs is None:
            return []
        _ASSISTANT_SESSIONS.move_to_end(conversation_id)
        return [dict(m) for m in msgs]


def _save_session_messages(conversation_id: str, messages: list):
    if not conversation_id:
        return
    pruned = _prune_session_messages(messages)
    with _ASSISTANT_SESSION_LOCK:
        _ASSISTANT_SESSIONS[conversation_id] = pruned
        _ASSISTANT_SESSIONS.move_to_end(conversation_id)
        while len(_ASSISTANT_SESSIONS) > _MAX_SESSION_COUNT:
            _ASSISTANT_SESSIONS.popitem(last=False)


def _history_to_proto_messages(history: list, current_prompt: str = "") -> list:
    """Converts frontend structured history turns into GetModelResponseMessage items without duplicating current turn."""
    if not isinstance(history, list) or not history:
        return []
    items = list(history)
    if (
        items
        and isinstance(items[-1], dict)
        and (items[-1].get("role") or "").lower() == "user"
        and (items[-1].get("content") or items[-1].get("text") or "").strip() == current_prompt.strip()
    ):
        items = items[:-1]

    proto_msgs = []
    for turn in items[-16:]:
        if not isinstance(turn, dict):
            continue
        role_raw = str(turn.get("role") or "user").lower()
        text = str(turn.get("content") if turn.get("content") is not None else (turn.get("text") or ""))
        if role_raw in ("assistant", "model"):
            has_tcalls = isinstance(turn.get("tool_calls"), list) and bool(turn["tool_calls"])
            has_tcalls_alt = isinstance(turn.get("toolCalls"), list) and bool(turn["toolCalls"])
            if text.strip() or turn.get("thinking") or has_tcalls or has_tcalls_alt:
                msg = {
                    "role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_MODEL",
                    "text": text,
                }
                if turn.get("thinking"):
                    msg["thinking"] = str(turn["thinking"])
                if turn.get("thinking_signature") or turn.get("thinkingSignature"):
                    msg["thinkingSignature"] = turn.get("thinking_signature") or turn.get("thinkingSignature")
                if has_tcalls:
                    msg["toolCalls"] = turn["tool_calls"]
                elif has_tcalls_alt:
                    msg["toolCalls"] = turn["toolCalls"]
                proto_msgs.append(msg)
        elif role_raw == "tool":
            msg = {
                "role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_TOOL",
                "text": text,
                "toolResultIsError": bool(turn.get("tool_result_is_error") or turn.get("toolResultIsError")),
            }
            tc_id = turn.get("tool_call_id") or turn.get("toolCallId")
            if tc_id:
                msg["toolCallId"] = tc_id
            proto_msgs.append(msg)
        else:
            if text.strip():
                proto_msgs.append({
                    "role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_USER",
                    "text": text,
                })
    return proto_msgs


def _compact_turn_messages(turn_msgs: list) -> list:
    """Produces compact JSON-safe structured turns (preserving thinking, thinking_signature, and tool calls) for UI state."""
    out = []
    for m in turn_msgs or []:
        role = m.get("role")
        if role == "GET_MODEL_RESPONSE_MESSAGE_ROLE_MODEL":
            item = {"role": "assistant", "content": m.get("text") or ""}
            if m.get("thinking"):
                item["thinking"] = m["thinking"]
            if m.get("thinkingSignature"):
                item["thinking_signature"] = m["thinkingSignature"]
            if m.get("toolCalls"):
                item["tool_calls"] = m["toolCalls"]
            out.append(item)
        elif role == "GET_MODEL_RESPONSE_MESSAGE_ROLE_TOOL":
            out.append({
                "role": "tool",
                "content": m.get("text") or "",
                "tool_call_id": m.get("toolCallId") or "",
                "tool_result_is_error": bool(m.get("toolResultIsError")),
            })
    return out


def _build_mcp_step_record(step_num: int, tool_name: str, tool_args: dict, mcp_res: dict) -> dict:
    """Formats an executed MCP/system tool result into the UI step trace card format."""
    if tool_name == "read_file":
        return {
            "step": step_num,
            "type": "file_read",
            "action": "read_file",
            "tool": "read_file",
            "target": mcp_res.get("path", tool_args.get("path", "")),
            "command": f"read_file('{mcp_res.get('path', tool_args.get('path', ''))}')",
            "stdout": f"Read {mcp_res.get('size_bytes', 0)} bytes from {os.path.basename(mcp_res.get('path', ''))}",
            "preview": (mcp_res.get("content", "")[:350] + "...") if len(mcp_res.get("content", "")) > 350 else mcp_res.get("content", ""),
            "stderr": mcp_res.get("error", "") if not mcp_res.get("success") else "",
            "exit_code": 0 if mcp_res.get("success") else 1,
            "duration": mcp_res.get("duration", 0.0),
        }
    if tool_name == "write_file":
        return {
            "step": step_num,
            "type": "file_write",
            "action": "write_file",
            "tool": "write_file",
            "target": mcp_res.get("path", tool_args.get("path", "")),
            "command": f"write_file('{mcp_res.get('path', tool_args.get('path', ''))}')",
            "stdout": f"Wrote {mcp_res.get('bytes_written', 0)} bytes to {os.path.basename(mcp_res.get('path', ''))}",
            "stderr": mcp_res.get("error", "") if not mcp_res.get("success") else "",
            "exit_code": 0 if mcp_res.get("success") else 1,
            "duration": mcp_res.get("duration", 0.0),
        }
    if tool_name in ("search_files", "list_directory"):
        return {
            "step": step_num,
            "type": "file_search",
            "action": tool_name,
            "tool": tool_name,
            "target": mcp_res.get("path", tool_args.get("path", "")),
            "command": f"{tool_name}('{tool_args.get('path', '')}', pattern='{tool_args.get('pattern', '*')}')" if tool_name == "search_files" else f"list_directory('{tool_args.get('path', '')}')",
            "stdout": f"Found {mcp_res.get('total_found') or mcp_res.get('count', 0)} items",
            "preview": json.dumps(mcp_res.get("matches") or mcp_res.get("items") or [], indent=2)[:350],
            "stderr": mcp_res.get("error", "") if not mcp_res.get("success") else "",
            "exit_code": 0 if mcp_res.get("success") else 1,
            "duration": mcp_res.get("duration", 0.0),
        }
    if tool_name in ("launch_app", "open_file"):
        return {
            "step": step_num,
            "type": "app_launch",
            "action": tool_name,
            "tool": tool_name,
            "target": mcp_res.get("target", tool_args.get("path") or tool_args.get("app", "")),
            "command": f"Start-Process '{mcp_res.get('target', '')}'",
            "stdout": f"Launched application: {mcp_res.get('target', '')}",
            "stderr": mcp_res.get("stderr", "") if not mcp_res.get("success") else "",
            "exit_code": mcp_res.get("exit_code", 0),
            "duration": mcp_res.get("duration", 0.0),
        }
    if tool_name in ("execute_powershell", "execute_command"):
        cmd_str = tool_args.get("command") or mcp_res.get("command", "")
        return {
            "step": step_num,
            "type": "powershell",
            "action": "execute_powershell",
            "command": cmd_str,
            "stdout": mcp_res.get("stdout", ""),
            "stderr": mcp_res.get("stderr", ""),
            "exit_code": mcp_res.get("exit_code", 0),
            "duration": mcp_res.get("duration", 0.0),
        }
    if tool_name == "run_python":
        code_str = tool_args.get("code") or tool_args.get("command") or mcp_res.get("command", "")
        return {
            "step": step_num,
            "type": "python",
            "action": "run_python",
            "tool": "run_python",
            "command": code_str,
            "stdout": mcp_res.get("stdout", ""),
            "stderr": mcp_res.get("stderr", ""),
            "exit_code": mcp_res.get("exit_code", 0),
            "duration": mcp_res.get("duration", 0.0),
        }
    if tool_name == "web_search":
        q_str = mcp_res.get("query") or tool_args.get("query") or ""
        results = mcp_res.get("results") or []
        return {
            "step": step_num,
            "type": "web_search",
            "action": "web_search",
            "tool": "web_search",
            "target": q_str,
            "command": f"web_search('{q_str}')",
            "stdout": f"Found {len(results)} web sources",
            "preview": json.dumps(results[:3], indent=2)[:350],
            "stderr": mcp_res.get("error", "") if not mcp_res.get("success") else "",
            "exit_code": 0 if mcp_res.get("success") else 1,
            "duration": mcp_res.get("duration", 0.0),
        }
    if tool_name == "capture_fresh_screen":
        return {
            "step": step_num,
            "type": "screen_vision",
            "action": "capture_fresh_screen",
            "tool": "capture_fresh_screen",
            "target": f"{mcp_res.get('active_app', 'Desktop')} ({mcp_res.get('width', '?')}x{mcp_res.get('height', '?')})",
            "command": "capture_fresh_screen()",
            "stdout": f"Captured {mcp_res.get('width', '?')}x{mcp_res.get('height', '?')} desktop view ({mcp_res.get('active_window_title') or mcp_res.get('active_app', '')})",
            "stderr": mcp_res.get("error", "") if not mcp_res.get("success") else "",
            "exit_code": 0 if mcp_res.get("success") else 1,
            "duration": mcp_res.get("duration", 0.0),
        }
    if tool_name in ("click_screen", "click_ui_element", "move_mouse", "drag_mouse", "scroll_screen", "type_text", "press_hotkey", "focus_window", "get_ui_elements", "list_open_windows"):
        return {
            "step": step_num,
            "type": "gui_action",
            "action": tool_name,
            "tool": tool_name,
            "target": str(tool_args.get("name") or tool_args.get("title_query") or tool_args.get("keys") or tool_args.get("text") or ""),
            "command": _format_action_command(tool_name, tool_args),
            "stdout": json.dumps({k: v for k, v in mcp_res.items() if k not in ("elements", "windows")}, ensure_ascii=False)[:320] if mcp_res.get("success") else "",
            "stderr": mcp_res.get("error", "") if not mcp_res.get("success") else "",
            "exit_code": 0 if mcp_res.get("success") else 1,
            "duration": mcp_res.get("duration", 0.0),
        }
    return {
        "step": step_num,
        "type": "mcp",
        "action": tool_name,
        "tool": tool_name,
        "target": str(tool_args),
        "command": f"mcp:{tool_name}({json.dumps(tool_args)})",
        "stdout": json.dumps(mcp_res.get("matches") or mcp_res.get("items") or mcp_res.get("content") or mcp_res.get("info") or mcp_res, indent=2) if mcp_res.get("success") else "",
        "stderr": mcp_res.get("error", "") if not mcp_res.get("success") else "",
        "exit_code": 0 if mcp_res.get("success") else 1,
        "duration": mcp_res.get("duration", 0.0),
    }


def _extract_fenced_tool_call(resp_text: str, allow_shell_fences: bool = False):
    """Detects legacy fenced ```call_mcp or ```execute_powershell blocks if a model emits text blocks."""
    mcp_match = re.search(r"```(?:call_mcp|mcp)\s*([\s\S]*?)\s*```", resp_text or "", re.IGNORECASE)
    if mcp_match:
        try:
            payload = json.loads(mcp_match.group(1).strip())
            tname = payload.get("tool", "")
            targs = payload.get("arguments", {})
            if tname:
                return "mcp", tname, (targs if isinstance(targs, dict) else {}), ""
        except Exception:
            pass

    exec_match = re.search(r"```(?:execute_powershell|execute_command|execute_cmd|run_command)\s*([\s\S]*?)\s*```", resp_text or "", re.IGNORECASE)
    if exec_match:
        candidate = exec_match.group(1).strip()
        if candidate:
            return "powershell", "execute_powershell", {}, candidate

    if allow_shell_fences:
        ps_match = re.search(r"```(?:powershell|pwsh|cmd|bash|bat)\s*([\s\S]*?)\s*```", resp_text or "", re.IGNORECASE)
        if ps_match:
            candidate = ps_match.group(1).strip()
            action_triggers = (
                "new-item", "set-content", "add-content", "start-process", "get-childitem", "get-content",
                "remove-item", "get-process", "stop-process", "notepad", "explorer", "echo ", "mkdir ", "dir ",
                "type ", "cat ", "ls ", "python ", "pip ", "curl ", "invoke-webrequest"
            )
            cl = candidate.lower()
            if candidate and any(t in cl for t in action_triggers):
                return "powershell", "execute_powershell", {}, candidate

    return None, "", {}, ""


def _quota_sort_fallbacks(candidates: list, all_models: list) -> list:
    """Orders fallback models so entries with positive remaining quota come before exhausted (0.0) models."""
    quota_by_id = {}
    for m in all_models or []:
        if not isinstance(m, dict):
            continue
        rem = float(m.get("remainingFraction", 1.0) if m.get("remainingFraction") is not None else 1.0)
        if m.get("modelId"):
            quota_by_id[m["modelId"]] = rem
        vmap = m.get("variantIds")
        if isinstance(vmap, dict):
            for vid in vmap.values():
                if vid:
                    quota_by_id[vid] = rem
    seen = set()
    healthy = []
    depleted = []
    for c in candidates:
        if not c or c in seen:
            continue
        seen.add(c)
        if quota_by_id.get(c, 1.0) > 0.0:
            healthy.append(c)
        else:
            depleted.append(c)
    return healthy + depleted


def call_model_with_cascade(
    prompt_text: str,
    current_model: str = "MODEL_PLACEHOLDER_M198",
    media_items: list = None,
    timeout_seconds: float = 180.0,
    system_prompt: str = "",
    messages: list = None,
    tools: list = None,
    thinking_level: str = "",
    return_full: bool = False,
):
    """Calls Antigravity's direct multi-turn GetModelResponse API (no StartCascade sidebar spam).
    Auto-refreshes live models on fresh/stale caches, preserves thinking & tool calls, and surfaces real errors."""
    cache = llm_refiner._read_live_models_cache()
    refreshed_live = False
    if not cache.get("allModels"):
        try:
            fresh_cat = get_available_models_catalog()
            if isinstance(fresh_cat, dict) and fresh_cat.get("allModels"):
                cache = fresh_cat
                refreshed_live = True
        except Exception:
            pass

    all_cached_models = cache.get("allModels") or []
    default_live = (
        cache.get("defaultAssistantModel")
        or llm_refiner.select_preferred_flash_lite_model(all_cached_models)
        or llm_refiner.PRIMARY_MODEL
    )
    resolved_model = llm_refiner.resolve_model_id(current_model, default_live)

    try:
        port, csrf_token = llm_refiner.discover_server()
    except Exception as e:
        print(f"[Assistant] Server discovery error: {e}")
        return ({"ok": False, "error": str(e)} if return_full else ("", ""))

    msg_payload = list(messages) if messages else None
    if not msg_payload and prompt_text:
        user_entry = {"role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_USER", "text": prompt_text}
        if media_items:
            user_entry["media"] = media_items
        msg_payload = [user_entry]

    fallback_pool = _quota_sort_fallbacks(
        llm_refiner.get_live_fallback_models(exclude=resolved_model, prefer_fast=False),
        all_cached_models,
    )
    candidates = [resolved_model] + fallback_pool[:5]

    last_error = ""
    last_auth_error = False
    tried = set()
    cold_warmup_retried = False

    def _run_candidate(cand_model: str):
        nonlocal port, csrf_token, last_error, last_auth_error, cold_warmup_retried
        if not cand_model or cand_model in tried:
            return None
        tried.add(cand_model)
        tl_enum = llm_refiner.resolve_thinking_level_enum(cand_model, thinking_level or "")
        res = llm_refiner.call_model_response(
            port=port,
            csrf_token=csrf_token,
            model_id=cand_model,
            prompt=prompt_text,
            system_prompt=system_prompt or "",
            messages=msg_payload,
            tools=tools,
            thinking_level=tl_enum,
            media=media_items,
            timeout=timeout_seconds,
        )
        # If reasoning budget consumed output leaving empty response, retry cleanly once with no thinking budget
        if res.get("ok") and not res.get("response") and not res.get("toolCalls") and tl_enum:
            res_no_tl = llm_refiner.call_model_response(
                port=port,
                csrf_token=csrf_token,
                model_id=cand_model,
                prompt=prompt_text,
                system_prompt=system_prompt or "",
                messages=msg_payload,
                tools=tools,
                thinking_level="",
                media=media_items,
                timeout=timeout_seconds,
            )
            if res_no_tl.get("ok") and (res_no_tl.get("response") or res_no_tl.get("toolCalls")):
                res = res_no_tl

        if res.get("ok") and (res.get("response") or res.get("toolCalls")):
            return res

        # Cold standalone language_server warm-up recovery (wait briefly once and re-discover)
        gm_raw = str(res.get("grpcMessage") or res.get("error") or "").strip()
        gs_str = str(res.get("grpcStatus") or "").strip()
        if not cold_warmup_retried and (
            "codeassistclient is nil" in gm_raw.lower()
            or "csrf" in gm_raw.lower()
            or gs_str in ("14", "16", "UNAVAILABLE")
        ):
            cold_warmup_retried = True
            if "csrf" in gm_raw.lower():
                llm_refiner._clear_server_caches()
            time.sleep(0.45)
            try:
                p2, t2 = llm_refiner.discover_server()
                if p2 and t2:
                    port, csrf_token = p2, t2
            except Exception:
                pass
            res_retry = llm_refiner.call_model_response(
                port=port,
                csrf_token=csrf_token,
                model_id=cand_model,
                prompt=prompt_text,
                system_prompt=system_prompt or "",
                messages=msg_payload,
                tools=tools,
                thinking_level=tl_enum,
                media=media_items,
                timeout=timeout_seconds,
            )
            if res_retry.get("ok") and (res_retry.get("response") or res_retry.get("toolCalls")):
                return res_retry
            res = res_retry
            gm_raw = str(res.get("grpcMessage") or res.get("error") or "").strip()
            gs_str = str(res.get("grpcStatus") or "").strip()

        if "csrf" not in gm_raw.lower() and (
            gs_str == "16" or any(k in gm_raw.lower() for k in ("no oauth", "token expired", "sign in"))
        ):
            last_auth_error = True
        stop_msg = str(res.get("stopMessage") or "").strip()
        stop_reason = str(res.get("stopReason") or "").strip()
        if gm_raw and gm_raw != "Empty gRPC body":
            last_error = gm_raw
        elif stop_msg:
            last_error = stop_msg
        elif res.get("ok") and res.get("thinking"):
            last_error = f"AI finished thinking without emitting a reply ({stop_reason or 'empty response'})."
        elif stop_reason and stop_reason != "STOP_REASON_UNSPECIFIED":
            last_error = f"Empty model response ({stop_reason})"
        elif not last_error and gm_raw:
            last_error = gm_raw
        return None

    for cand_model in candidates:
        matched = _run_candidate(cand_model)
        if matched is not None:
            if return_full:
                return matched
            return matched.get("response") or "", matched.get("thinking") or ""

    # If all cached/default models failed, refresh the live account catalog once and try untried eligible models
    if not refreshed_live and not last_auth_error:
        try:
            fresh_cat = get_available_models_catalog()
            fresh_models = (fresh_cat or {}).get("allModels") or []
            if fresh_models:
                live_ids = {m.get("modelId") for m in fresh_models if m.get("modelId")}
                fresh_ids = []
                if fresh_cat.get("defaultAssistantModel"):
                    fresh_ids.append(fresh_cat["defaultAssistantModel"])
                if fresh_cat.get("defaultRefinerModel"):
                    fresh_ids.append(fresh_cat["defaultRefinerModel"])
                fresh_ids.extend(llm_refiner.get_live_fallback_models(exclude=resolved_model, prefer_fast=False, live_ids=live_ids))
                for fm in fresh_models:
                    if isinstance(fm, dict) and not fm.get("disabled") and fm.get("modelId"):
                        fresh_ids.append(fm["modelId"])
                extra = _quota_sort_fallbacks(fresh_ids, fresh_models)
                extra_count = 0
                for cand_model in extra:
                    if cand_model in tried:
                        continue
                    extra_count += 1
                    matched = _run_candidate(cand_model)
                    if matched is not None:
                        if return_full:
                            return matched
                        return matched.get("response") or "", matched.get("thinking") or ""
                    if extra_count >= 3:
                        break
        except Exception:
            pass

    if last_auth_error:
        # Confirm via authoritative live auth status before ever surfacing a signed-out error
        confirmed_out = False
        try:
            st_check = llm_refiner.get_antigravity_auth_status(allow_start=False)
            confirmed_out = bool(st_check.get("logged_out"))
        except Exception:
            confirmed_out = False
        if confirmed_out:
            err_out = {
                "ok": False,
                "logged_out": True,
                "error": "Google Antigravity session is signed out or expired. Open Antigravity and sign in, then try again.",
            }
        else:
            err_out = {
                "ok": False,
                "logged_out": False,
                "error": "Antigravity connection was refreshed mid-request. Please try again.",
            }
        return err_out if return_full else ("", "")

    return ({"ok": False, "error": last_error or "Empty model response"} if return_full else ("", ""))


def _invoke_assistant_model(
    prompt_text: str,
    model_id: str,
    media_items: list = None,
    system_prompt: str = "",
    messages: list = None,
    tools: list = None,
    thinking_level: str = "",
) -> dict:
    """Invokes call_model_with_cascade handling both native structured dicts and legacy tuple mocks cleanly."""
    raw_out = call_model_with_cascade(
        prompt_text,
        model_id,
        media_items=media_items,
        system_prompt=system_prompt,
        messages=messages,
        tools=tools,
        thinking_level=thinking_level,
        return_full=True,
    )
    if isinstance(raw_out, dict):
        return raw_out
    if isinstance(raw_out, (tuple, list)):
        r_txt = str(raw_out[0] or "") if len(raw_out) > 0 else ""
        t_txt = str(raw_out[1] or "") if len(raw_out) > 1 else ""
        return {
            "ok": bool(r_txt),
            "response": r_txt,
            "thinking": t_txt,
            "thinkingSignature": "",
            "toolCalls": [],
            "servedModel": model_id,
        }
    return {"ok": False, "response": "", "thinking": "", "thinkingSignature": "", "toolCalls": []}


_PENDING_APPROVALS_LOCK = threading.Lock()
_PENDING_APPROVALS = {}
_MUTATING_TOOL_NAMES = (
    "execute_powershell",
    "execute_command",
    "run_python",
    "launch_app",
    "open_file",
    "write_file",
    "focus_window",
    "click_ui_element",
    "click_screen",
    "move_mouse",
    "drag_mouse",
    "scroll_screen",
    "type_text",
    "press_hotkey",
)


def _should_require_approval(exec_mode: str, tool_name: str, tool_args: dict, command_str: str = "") -> tuple:
    risk = classify_action_risk(tool_name, tool_args, command_str)
    if exec_mode == "always_ask":
        return bool(risk.get("requires_approval_in_manual")), risk
    if exec_mode == "review_dangerous":
        return bool(risk.get("requires_approval_in_balanced")), risk
    return False, risk


def _format_action_command(tool_name: str, tool_args: dict, fallback_cmd: str = "") -> str:
    args = tool_args or {}
    if fallback_cmd:
        return fallback_cmd
    if tool_name in ("execute_powershell", "execute_command"):
        return str(args.get("command") or "")
    if tool_name == "run_python":
        return str(args.get("code") or args.get("command") or "")
    if tool_name in ("launch_app", "open_file"):
        target = args.get("path") or args.get("app") or args.get("target") or ""
        return f"Start-Process '{target}'"
    if tool_name == "write_file":
        return f"write_file('{args.get('path', '')}')"
    return f"{tool_name}({json.dumps(args, ensure_ascii=False)})"


def _build_pending_action(approval_id: str, step_num: int, tool_name: str, tool_args: dict, cmd_preview: str, risk_info: dict, exec_mode: str) -> dict:
    args = tool_args or {}
    shell_type = "python" if tool_name == "run_python" else ("cmd" if args.get("shell") == "cmd" else "powershell")
    target = str(args.get("path") or args.get("app") or args.get("target") or "")
    preview = ""
    if tool_name == "write_file":
        content_str = str(args.get("content") or "")
        preview = content_str[:800] + ("\n... (truncated)" if len(content_str) > 800 else "")
    return {
        "approval_id": approval_id,
        "step": step_num,
        "tool": tool_name,
        "arguments": args,
        "command": _format_action_command(tool_name, args, cmd_preview),
        "shell": shell_type,
        "target": target,
        "preview": preview,
        "risk": risk_info.get("risk", "normal"),
        "is_dangerous": bool(risk_info.get("is_dangerous")),
        "reason": risk_info.get("reason", "Requires confirmation"),
        "categories": risk_info.get("categories", []),
        "execution_mode": exec_mode,
    }


def _save_pending_approval_state(approval_id: str, conversation_id: str, state: dict):
    with _PENDING_APPROVALS_LOCK:
        _PENDING_APPROVALS[approval_id] = state
    try:
        db.save_pending_approval(approval_id, conversation_id, state)
    except Exception:
        pass


def _pop_pending_approval_state(approval_id: str) -> dict | None:
    state = None
    with _PENDING_APPROVALS_LOCK:
        state = _PENDING_APPROVALS.pop(approval_id, None)
    if state is None:
        try:
            state = db.load_pending_approval(approval_id)
        except Exception:
            state = None
    try:
        db.delete_pending_approval(approval_id)
    except Exception:
        pass
    return state


def _compact_screen_intel(screen_intel):
    if not isinstance(screen_intel, dict):
        return None
    return {
        "app_name": screen_intel.get("app_name", ""),
        "window_title": screen_intel.get("window_title", ""),
        "lines_count": screen_intel.get("lines_count", 0),
        "words_count": screen_intel.get("words_count", 0),
    }


def _persist_completed_turn(state_ctx: dict, final_resp: str, thinking_parts: list, current_sig: str, working_messages: list, turn_messages: list, steps_executed: list, served_model: str):
    conv_id = state_ctx.get("conversation_id") or str(uuid.uuid4())
    _save_session_messages(conv_id, working_messages)
    if not state_ctx.get("persist_history", True):
        return
    try:
        thinking_text = "\n\n---\n\n".join(p for p in thinking_parts if p).strip()
        db.save_assistant_turn(
            conversation_id=conv_id,
            user_text=state_ctx.get("user_prompt") or "",
            user_attachments=state_ctx.get("user_attachments") or [],
            assistant_text=final_resp,
            thinking=thinking_text,
            thinking_signature=current_sig or "",
            turn_messages=_compact_turn_messages(turn_messages),
            steps=steps_executed,
            citations=state_ctx.get("web_citations") or [],
            screen_intel=_compact_screen_intel(state_ctx.get("screen_intel")),
            model_id=served_model or "",
            mode=state_ctx.get("resolved_mode") or "general",
            execution_mode=state_ctx.get("exec_mode") or "unrestricted",
            account_email=state_ctx.get("account_email") or "",
        )
    except Exception as persist_err:
        print(f"[Assistant] History save notice: {persist_err}")


def _execute_tool_item(tc_name: str, tc_args: dict, cmd_override: str = "") -> tuple:
    if tc_name == "execute_powershell":
        exec_res = execute_system_command(cmd_override or tc_args.get("command", ""), enforce_policy=False)
        return exec_res, _build_mcp_step_record(0, tc_name, {**tc_args, "command": cmd_override or tc_args.get("command", "")}, exec_res)
    if tc_name == "run_python":
        code_src = cmd_override or tc_args.get("code") or tc_args.get("command") or ""
        exec_res = execute_system_command(code_src, shell="python", enforce_policy=False)
        return exec_res, _build_mcp_step_record(0, tc_name, {**tc_args, "code": code_src}, exec_res)
    mcp_res = execute_mcp_tool(tc_name, tc_args, enforce_policy=False)
    return mcp_res, _build_mcp_step_record(0, tc_name, tc_args, mcp_res)


def _pause_for_human_approval(
    state_ctx: dict,
    kind: str,
    tool_name: str,
    tool_args: dict,
    cmd_preview: str,
    risk_info: dict,
    current_tc: dict,
    remaining_tool_calls: list,
    fenced_info: dict,
    working_messages: list,
    turn_messages: list,
    steps_executed: list,
    thinking_parts: list,
    current_sig: str,
    served_model: str,
    current_resp: str,
    step_idx: int,
) -> dict:
    conv_id = state_ctx["conversation_id"]
    approval_id = f"apr_{uuid.uuid4().hex[:14]}"
    step_num = len(steps_executed) + 1
    pending_action = _build_pending_action(
        approval_id, step_num, tool_name, tool_args, cmd_preview, risk_info, state_ctx["exec_mode"]
    )
    snapshot = {
        **state_ctx,
        "kind": kind,
        "approval_id": approval_id,
        "pending_action": pending_action,
        "current_tc": current_tc,
        "remaining_tool_calls": remaining_tool_calls or [],
        "fenced": fenced_info,
        "working_messages": working_messages,
        "turn_messages": turn_messages,
        "steps_executed": steps_executed,
        "thinking_parts": thinking_parts,
        "current_sig": current_sig,
        "served_model": served_model,
        "current_resp": current_resp,
        "step_idx": step_idx,
    }
    _save_pending_approval_state(approval_id, conv_id, snapshot)
    thinking_text = "\n\n---\n\n".join(p for p in thinking_parts if p).strip()
    return {
        "success": True,
        "status": "awaiting_approval",
        "conversation_id": conv_id,
        "approval_id": approval_id,
        "pending_action": pending_action,
        "response": (current_resp or "").strip(),
        "thinking": thinking_text,
        "thinking_signature": current_sig,
        "model": served_model,
        "execution_mode": state_ctx["exec_mode"],
        "web_search_active": len(state_ctx.get("web_citations") or []) > 0,
        "citations": state_ctx.get("web_citations") or [],
        "steps": steps_executed,
        "screen_analysis_active": bool(state_ctx.get("screen_analysis_active")),
        "screen_intel": _compact_screen_intel(state_ctx.get("screen_intel")),
    }


def _emit_stream_event(on_event, event_type: str, **fields):
    """Best-effort incremental progress emitter for streaming NDJSON responses."""
    if not callable(on_event):
        return
    try:
        payload = {"type": event_type}
        payload.update(fields)
        on_event(payload)
    except Exception:
        pass


def _run_assistant_agent_loop(
    state_ctx: dict,
    working_messages: list,
    turn_messages: list,
    steps_executed: list,
    thinking_parts: list,
    current_sig: str,
    served_model: str,
    current_resp: str,
    current_tool_calls: list,
    res_obj: dict = None,
    pending_tool_queue: list = None,
    step_idx_start: int = 1,
    on_event=None,
    cancel_event=None,
) -> dict:
    """Runs multi-step native/fenced tool execution with human-approval pause & resume."""
    exec_mode = state_ctx["exec_mode"]
    enable_system_commands = state_ctx["enable_system_commands"]
    target_model = state_ctx["target_model"]
    target_thinking_level = state_ctx["target_thinking_level"]
    system_prompt_full = state_ctx["system_prompt_full"]
    tools_def = state_ctx["tools_def"]
    is_explanatory_query = state_ctx["is_explanatory_query"]
    user_wants_action = state_ctx["user_wants_action"]

    # If resuming mid-batch after human approved/denied an earlier tool in current_tool_calls
    if pending_tool_queue is not None:
        for idx, tc in enumerate(pending_tool_queue):
            tc_id = tc.get("id") or tc.get("name") or f"call_resume_{idx}"
            tc_name = tc.get("name") or ""
            try:
                tc_args = json.loads(tc.get("argumentsJson") or "{}")
                if not isinstance(tc_args, dict):
                    tc_args = {}
            except Exception:
                tc_args = {}

            current_step_num = len(steps_executed) + 1
            if tc_name in _MUTATING_TOOL_NAMES and not enable_system_commands:
                tool_result_obj = {"success": False, "error": f"Tool '{tc_name}' is disabled by user policy in Settings."}
                steps_executed.append({
                    "step": current_step_num,
                    "type": "blocked",
                    "action": tc_name,
                    "tool": tc_name,
                    "command": _format_action_command(tc_name, tc_args),
                    "stdout": "",
                    "stderr": tool_result_obj["error"],
                    "exit_code": -1,
                    "duration": 0.0,
                })
            else:
                need_apr, risk_info = _should_require_approval(exec_mode, tc_name, tc_args)
                if need_apr:
                    return _pause_for_human_approval(
                        state_ctx=state_ctx,
                        kind="agent_tool",
                        tool_name=tc_name,
                        tool_args=tc_args,
                        cmd_preview="",
                        risk_info=risk_info,
                        current_tc=tc,
                        remaining_tool_calls=pending_tool_queue[idx + 1:],
                        fenced_info=None,
                        working_messages=working_messages,
                        turn_messages=turn_messages,
                        steps_executed=steps_executed,
                        thinking_parts=thinking_parts,
                        current_sig=current_sig,
                        served_model=served_model,
                        current_resp=current_resp,
                        step_idx=step_idx_start,
                    )
                _emit_stream_event(on_event, "status", stage="tool", label=f"Running {tc_name}...")
                tool_result_obj, step_rec = _execute_tool_item(tc_name, tc_args)
                step_rec["step"] = current_step_num
                steps_executed.append(step_rec)
                _emit_stream_event(
                    on_event,
                    "intel",
                    screen_intel=_compact_screen_intel(state_ctx.get("screen_intel")),
                    steps=list(steps_executed),
                )

            tool_msg = {
                "role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_TOOL",
                "text": json.dumps(tool_result_obj, ensure_ascii=False),
                "toolCallId": tc_id,
                "toolResultIsError": not bool(tool_result_obj.get("success", False)),
            }
            working_messages.append(tool_msg)
            turn_messages.append(tool_msg)

        _emit_stream_event(on_event, "status", stage="model", label="Synthesizing results...")
        res_obj = _invoke_assistant_model(
            "",
            target_model,
            system_prompt=system_prompt_full,
            messages=working_messages,
            tools=tools_def,
            thinking_level=target_thinking_level,
        )
        if res_obj.get("ok") and (res_obj.get("response") or res_obj.get("toolCalls")):
            current_resp = res_obj.get("response") or ""
            if res_obj.get("thinking"):
                thinking_parts.append(res_obj["thinking"])
                _emit_stream_event(on_event, "thinking", thinking="\n\n---\n\n".join(p for p in thinking_parts if p).strip())
            current_sig = res_obj.get("thinkingSignature") or current_sig
            current_tool_calls = res_obj.get("toolCalls") or []
            served_model = res_obj.get("servedModel") or served_model
        else:
            current_tool_calls = []

    for step_idx in range(step_idx_start, 50):
        if cancel_event is not None and cancel_event.is_set():
            return {"success": False, "cancelled": True, "error": "Interrupted by user"}
        # Case A: Native structured toolCalls from GetModelResponse
        if current_tool_calls:
            model_msg = {
                "role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_MODEL",
                "text": current_resp,
                "toolCalls": current_tool_calls,
            }
            if res_obj and res_obj.get("thinking"):
                model_msg["thinking"] = res_obj["thinking"]
            if current_sig:
                model_msg["thinkingSignature"] = current_sig
            working_messages.append(model_msg)
            turn_messages.append(model_msg)

            fresh_media_to_append = []
            for idx, tc in enumerate(current_tool_calls):
                if cancel_event is not None and cancel_event.is_set():
                    return {"success": False, "cancelled": True, "error": "Interrupted by user"}
                tc_id = tc.get("id") or tc.get("name") or f"call_{step_idx}"
                tc_name = tc.get("name") or ""
                try:
                    tc_args = json.loads(tc.get("argumentsJson") or "{}")
                    if not isinstance(tc_args, dict):
                        tc_args = {}
                except Exception:
                    tc_args = {}

                current_step_num = len(steps_executed) + 1
                if tc_name in _MUTATING_TOOL_NAMES and not enable_system_commands:
                    tool_result_obj = {"success": False, "error": f"Tool '{tc_name}' is disabled by user policy in Settings."}
                    steps_executed.append({
                        "step": current_step_num,
                        "type": "blocked",
                        "action": tc_name,
                        "tool": tc_name,
                        "command": _format_action_command(tc_name, tc_args),
                        "stdout": "",
                        "stderr": tool_result_obj["error"],
                        "exit_code": -1,
                        "duration": 0.0,
                    })
                else:
                    need_apr, risk_info = _should_require_approval(exec_mode, tc_name, tc_args)
                    if need_apr:
                        return _pause_for_human_approval(
                            state_ctx=state_ctx,
                            kind="agent_tool",
                            tool_name=tc_name,
                            tool_args=tc_args,
                            cmd_preview="",
                            risk_info=risk_info,
                            current_tc=tc,
                            remaining_tool_calls=current_tool_calls[idx + 1:],
                            fenced_info=None,
                            working_messages=working_messages,
                            turn_messages=turn_messages,
                            steps_executed=steps_executed,
                            thinking_parts=thinking_parts,
                            current_sig=current_sig,
                            served_model=served_model,
                            current_resp=current_resp,
                            step_idx=step_idx,
                        )
                    _emit_stream_event(on_event, "status", stage="tool", label=f"Running {tc_name}...")
                    tool_result_obj, step_rec = _execute_tool_item(tc_name, tc_args)
                    if isinstance(tool_result_obj, dict) and "_media_item" in tool_result_obj:
                        media_item = tool_result_obj.pop("_media_item", None)
                        if isinstance(media_item, dict) and media_item.get("inlineData"):
                            fresh_media_to_append.append(media_item)
                            _emit_stream_event(
                                on_event,
                                "screen_preview",
                                data_url=f"data:{media_item.get('mimeType', 'image/jpeg')};base64,{media_item['inlineData']}",
                                width=tool_result_obj.get("width"),
                                height=tool_result_obj.get("height"),
                                active_app=tool_result_obj.get("active_app", ""),
                                active_window_title=tool_result_obj.get("active_window_title", ""),
                            )
                    step_rec["step"] = current_step_num
                    steps_executed.append(step_rec)
                    if tc_name == "web_search" and isinstance(tool_result_obj.get("results"), list):
                        existing_urls = {c.get("url") for c in (state_ctx.get("web_citations") or []) if isinstance(c, dict)}
                        for cit in tool_result_obj["results"]:
                            if isinstance(cit, dict) and cit.get("url") not in existing_urls:
                                state_ctx.setdefault("web_citations", []).append(cit)
                                existing_urls.add(cit.get("url"))
                    _emit_stream_event(
                        on_event,
                        "intel",
                        screen_intel=_compact_screen_intel(state_ctx.get("screen_intel")),
                        steps=list(steps_executed),
                        citations=list(state_ctx.get("web_citations") or []),
                    )

                tool_msg = {
                    "role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_TOOL",
                    "text": json.dumps(tool_result_obj, ensure_ascii=False),
                    "toolCallId": tc_id,
                    "toolResultIsError": not bool(tool_result_obj.get("success", False)),
                }
                working_messages.append(tool_msg)
                turn_messages.append(tool_msg)

            for m_item in fresh_media_to_append[-1:]:
                obs_msg = {
                    "role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_USER",
                    "text": "[FRESH SCREENSHOT CAPTURED FOR VISUAL INSPECTION]",
                    "media": [m_item],
                }
                working_messages.append(obs_msg)
                turn_messages.append(obs_msg)

            if cancel_event is not None and cancel_event.is_set():
                return {"success": False, "cancelled": True, "error": "Interrupted by user"}
            _emit_stream_event(on_event, "status", stage="model", label="Analyzing output...")
            res_obj = _invoke_assistant_model(
                "",
                target_model,
                system_prompt=system_prompt_full,
                messages=working_messages,
                tools=tools_def,
                thinking_level=target_thinking_level,
            )
            if not res_obj.get("ok") or (not res_obj.get("response") and not res_obj.get("toolCalls")):
                break
            current_resp = res_obj.get("response") or ""
            if res_obj.get("thinking"):
                thinking_parts.append(res_obj["thinking"])
                _emit_stream_event(on_event, "thinking", thinking="\n\n---\n\n".join(p for p in thinking_parts if p).strip())
            current_sig = res_obj.get("thinkingSignature") or current_sig
            current_tool_calls = res_obj.get("toolCalls") or []
            served_model = res_obj.get("servedModel") or served_model
            continue

        # Case B: Fenced markdown tool block compatibility + explanatory/hallucination guards
        tool_type, tool_name, tool_args, cmd = _extract_fenced_tool_call(
            current_resp,
            allow_shell_fences=(step_idx == 1 and not is_explanatory_query),
        )
        if not tool_type and step_idx == 1 and user_wants_action and not any(s.get("type") != "screen_vision" for s in steps_executed):
            claim_patterns = (
                r"\bi (have|already) (created|made|written|opened|launched|executed|saved|deleted|started)\b",
                r"\bi've (created|made|written|opened|launched|executed|saved|deleted|started)\b",
                r"\b(created|saved|written) the file\b",
                r"\bopened (notepad|file explorer|explorer|the application)\b",
            )
            if any(re.search(pat, current_resp.lower()) for pat in claim_patterns):
                nudge_msgs = list(working_messages) + [
                    {"role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_MODEL", "text": current_resp},
                    {
                        "role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_USER",
                        "text": "[SYSTEM GUARDRAIL] You claimed an action was performed without calling a tool. Execute the tool now and return only the tool call or verified result.",
                    },
                ]
                nudge_res = _invoke_assistant_model(
                    "",
                    target_model,
                    system_prompt=system_prompt_full,
                    messages=nudge_msgs,
                    tools=tools_def,
                    thinking_level=target_thinking_level,
                )
                if nudge_res.get("ok"):
                    current_resp = nudge_res.get("response") or current_resp
                    if nudge_res.get("thinking"):
                        thinking_parts.append(nudge_res["thinking"])
                    current_sig = nudge_res.get("thinkingSignature") or current_sig
                    if nudge_res.get("toolCalls"):
                        res_obj = nudge_res
                        current_tool_calls = nudge_res["toolCalls"]
                        continue
                    tool_type, tool_name, tool_args, cmd = _extract_fenced_tool_call(
                        current_resp, allow_shell_fences=True
                    )

        if not tool_type or (is_explanatory_query and tool_type == "powershell"):
            break

        current_step_num = len(steps_executed) + 1
        model_msg = {"role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_MODEL", "text": current_resp}
        if res_obj and res_obj.get("thinking"):
            model_msg["thinking"] = res_obj["thinking"]
        if current_sig:
            model_msg["thinkingSignature"] = current_sig
        working_messages.append(model_msg)
        turn_messages.append(model_msg)

        eff_tname = tool_name if tool_type == "mcp" else "execute_powershell"
        if not enable_system_commands and eff_tname in _MUTATING_TOOL_NAMES:
            blocked_err = (
                f"Action blocked: Tool '{eff_tname}' execution is disabled by user policy in Settings."
                if tool_type == "mcp"
                else "Command execution blocked: System command execution is disabled by user policy in Settings."
            )
            steps_executed.append({
                "step": current_step_num,
                "type": "blocked",
                "action": eff_tname,
                "tool": eff_tname,
                "target": str((tool_args or {}).get("path") or (tool_args or {}).get("command") or cmd),
                "command": _format_action_command(eff_tname, tool_args, cmd),
                "stdout": "",
                "stderr": blocked_err,
                "exit_code": -1,
                "duration": 0.0,
            })
            result_user_msg = {
                "role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_USER",
                "text": f"[SYSTEM POLICY NOTICE] {blocked_err} Inform the user and provide manual instructions.",
            }
            working_messages.append(result_user_msg)
            turn_messages.append(result_user_msg)
            res_obj = _invoke_assistant_model(
                "",
                target_model,
                system_prompt=system_prompt_full,
                messages=working_messages,
                tools=tools_def,
                thinking_level=target_thinking_level,
            )
            if res_obj.get("ok") and res_obj.get("response"):
                current_resp = res_obj["response"]
                current_sig = res_obj.get("thinkingSignature") or current_sig
            break

        need_apr, risk_info = _should_require_approval(exec_mode, eff_tname, tool_args, cmd)
        if need_apr:
            return _pause_for_human_approval(
                state_ctx=state_ctx,
                kind="fenced_tool",
                tool_name=eff_tname,
                tool_args=tool_args,
                cmd_preview=cmd,
                risk_info=risk_info,
                current_tc=None,
                remaining_tool_calls=[],
                fenced_info={"tool_type": tool_type, "tool_name": eff_tname, "tool_args": tool_args, "cmd": cmd},
                working_messages=working_messages,
                turn_messages=turn_messages,
                steps_executed=steps_executed,
                thinking_parts=thinking_parts,
                current_sig=current_sig,
                served_model=served_model,
                current_resp=current_resp,
                step_idx=step_idx,
            )

        if tool_type == "mcp":
            _emit_stream_event(on_event, "status", stage="tool", label=f"Running {tool_name}...")
            mcp_res = execute_mcp_tool(tool_name, tool_args, enforce_policy=False)
            step_rec = _build_mcp_step_record(current_step_num, tool_name, tool_args, mcp_res)
            steps_executed.append(step_rec)
            if tool_name == "web_search" and isinstance(mcp_res.get("results"), list):
                existing_urls = {c.get("url") for c in (state_ctx.get("web_citations") or []) if isinstance(c, dict)}
                for cit in mcp_res["results"]:
                    if isinstance(cit, dict) and cit.get("url") not in existing_urls:
                        state_ctx.setdefault("web_citations", []).append(cit)
                        existing_urls.add(cit.get("url"))
            _emit_stream_event(
                on_event,
                "intel",
                screen_intel=_compact_screen_intel(state_ctx.get("screen_intel")),
                steps=list(steps_executed),
                citations=list(state_ctx.get("web_citations") or []),
            )
            result_user_msg = {
                "role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_USER",
                "text": f"[MCP TOOL RESULT - {tool_name}]\n{json.dumps(mcp_res, indent=2)}\n\nSynthesize a clean final answer or call the next tool.",
            }
        else:
            _emit_stream_event(on_event, "status", stage="tool", label="Running execute_powershell...")
            exec_res = execute_system_command(cmd, enforce_policy=False)
            step_rec = _build_mcp_step_record(current_step_num, "execute_powershell", {"command": cmd}, exec_res)
            steps_executed.append(step_rec)
            _emit_stream_event(
                on_event,
                "intel",
                screen_intel=_compact_screen_intel(state_ctx.get("screen_intel")),
                steps=list(steps_executed),
            )
            err_msg = f"Error: {exec_res['stderr']}\n" if exec_res.get("stderr") else ""
            result_user_msg = {
                "role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_USER",
                "text": f"[SYSTEM TOOL RESULT]\nCommand: {cmd}\nOutput:\n{exec_res['stdout'] or '(no stdout)'}\n{err_msg}Exit Code: {exec_res['exit_code']} ({exec_res['duration']}s)\n\nSynthesize a clean final answer or call the next tool.",
            }

        working_messages.append(result_user_msg)
        turn_messages.append(result_user_msg)
        _emit_stream_event(on_event, "status", stage="model", label="Analyzing output...")
        res_obj = _invoke_assistant_model(
            "",
            target_model,
            system_prompt=system_prompt_full,
            messages=working_messages,
            tools=tools_def,
            thinking_level=target_thinking_level,
        )
        if not res_obj.get("ok") or (not res_obj.get("response") and not res_obj.get("toolCalls")):
            break
        current_resp = res_obj.get("response") or ""
        if res_obj.get("thinking"):
            thinking_parts.append(res_obj["thinking"])
            _emit_stream_event(on_event, "thinking", thinking="\n\n---\n\n".join(p for p in thinking_parts if p).strip())
        current_sig = res_obj.get("thinkingSignature") or current_sig
        current_tool_calls = res_obj.get("toolCalls") or []
        served_model = res_obj.get("servedModel") or served_model

    final_resp = (current_resp or "").strip()
    if not final_resp and steps_executed:
        last_st = steps_executed[-1]
        if last_st.get("type") == "denied":
            final_resp = f"Action denied: `{last_st.get('command') or last_st.get('action')}` was not executed."
        else:
            out_preview = (last_st.get("stdout") or last_st.get("stderr") or "").strip()
            final_resp = (
                f"Executed `{last_st.get('command') or last_st.get('action')}` (Exit {last_st.get('exit_code', 0)})."
                + (f"\n\n```\n{out_preview[:1500]}\n```" if out_preview else "")
            )

    thinking_text = "\n\n---\n\n".join(p for p in thinking_parts if p).strip()
    if not final_resp and not steps_executed:
        last_res = res_obj or {}
        err_msg = (last_res.get("error") or last_res.get("grpcMessage") or last_res.get("stopMessage") or "").strip()
        if not err_msg:
            if thinking_text:
                err_msg = f"AI finished thinking without emitting a final reply ({last_res.get('stopReason') or 'empty response'})."
            else:
                err_msg = "Empty model response"
        return {"success": False, "error": err_msg, "logged_out": bool(last_res.get("logged_out"))}
    final_model_msg = {
        "role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_MODEL",
        "text": final_resp,
    }
    if thinking_text:
        final_model_msg["thinking"] = thinking_text
    if current_sig:
        final_model_msg["thinkingSignature"] = current_sig
    working_messages.append(final_model_msg)
    turn_messages.append(final_model_msg)

    _persist_completed_turn(
        state_ctx=state_ctx,
        final_resp=final_resp,
        thinking_parts=thinking_parts,
        current_sig=current_sig,
        working_messages=working_messages,
        turn_messages=turn_messages,
        steps_executed=steps_executed,
        served_model=served_model,
    )

    return {
        "success": True,
        "status": "completed",
        "response": final_resp,
        "thinking": thinking_text,
        "thinking_signature": current_sig,
        "conversation_id": state_ctx["conversation_id"],
        "turn_messages": _compact_turn_messages(turn_messages),
        "model": served_model,
        "execution_mode": exec_mode,
        "web_search_active": len(state_ctx.get("web_citations") or []) > 0,
        "citations": state_ctx.get("web_citations") or [],
        "steps": steps_executed,
        "screen_analysis_active": bool(state_ctx.get("screen_analysis_active")),
        "screen_intel": _compact_screen_intel(state_ctx.get("screen_intel")),
    }


def resolve_assistant_approval(approval_id: str, decision: str = "allow", edited_command: str = None, on_event=None) -> dict:
    """Resumes a paused assistant action after the user clicks Allow Run or Deny."""
    state = _pop_pending_approval_state(approval_id)
    if not state:
        return {"success": False, "error": "Approval request expired or already processed."}

    dec = str(decision or "").strip().lower()
    allowed = dec in ("allow", "approve", "approved", "run", "yes", "true", "1")
    kind = state.get("kind") or "agent_tool"
    pending_action = state.get("pending_action") or {}
    tname = pending_action.get("tool") or "execute_powershell"
    targs = dict(pending_action.get("arguments") or {})
    steps_executed = list(state.get("steps_executed") or [])
    step_num = len(steps_executed) + 1
    cmd_str = (edited_command.strip() if isinstance(edited_command, str) and edited_command.strip() else "") or pending_action.get("command") or ""

    if kind == "direct_command":
        direct_cmd = cmd_str or state.get("direct_cmd") or ""
        if allowed:
            cmd_result = execute_system_command(direct_cmd, enforce_policy=False)
            steps_executed.append({
                "step": step_num,
                "type": "powershell",
                "action": "execute_command",
                "command": direct_cmd,
                "stdout": cmd_result["stdout"],
                "stderr": cmd_result["stderr"],
                "exit_code": cmd_result["exit_code"],
                "duration": cmd_result["duration"],
                "approved_by_user": True,
            })
            output_body = (
                f"```powershell\n$ {direct_cmd}\n"
                f"{cmd_result['stdout'] if cmd_result['stdout'] else (cmd_result['stderr'] or '(Command finished with no output)')}\n"
                f"```\n"
                f"*(Execution time: {cmd_result['duration']}s • Exit Code: {cmd_result['exit_code']})*"
            )
        else:
            steps_executed.append({
                "step": step_num,
                "type": "denied",
                "action": "execute_command",
                "command": direct_cmd,
                "stdout": "",
                "stderr": "Command execution denied by user.",
                "exit_code": -1,
                "duration": 0.0,
            })
            output_body = f"Command execution cancelled: `$ {direct_cmd}`"

        turn_msgs = [{"role": "assistant", "content": output_body}]
        _persist_completed_turn(
            state_ctx=state,
            final_resp=output_body,
            thinking_parts=[],
            current_sig="",
            working_messages=list(state.get("working_messages") or []) + [{"role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_MODEL", "text": output_body}],
            turn_messages=turn_msgs,
            steps_executed=steps_executed,
            served_model=state.get("served_model") or "",
        )
        return {
            "success": True,
            "status": "completed",
            "response": output_body,
            "conversation_id": state["conversation_id"],
            "is_system_command": True,
            "execution_mode": state.get("exec_mode", "unrestricted"),
            "steps": steps_executed,
            "turn_messages": turn_msgs,
        }

    working_messages = list(state.get("working_messages") or [])
    turn_messages = list(state.get("turn_messages") or [])
    thinking_parts = list(state.get("thinking_parts") or [])
    current_sig = state.get("current_sig") or ""
    served_model = state.get("served_model") or state.get("target_model") or ""

    if allowed:
        if edited_command and edited_command.strip() and tname in ("execute_powershell", "execute_command", "run_python"):
            if tname == "run_python":
                targs["code"] = edited_command.strip()
            else:
                targs["command"] = edited_command.strip()
        _emit_stream_event(on_event, "status", stage="tool", label=f"Executing approved {tname}...")
        tool_result_obj, step_rec = _execute_tool_item(tname, targs, cmd_override=(edited_command.strip() if edited_command else ""))
        step_rec["step"] = step_num
        step_rec["approved_by_user"] = True
        steps_executed.append(step_rec)
        _emit_stream_event(
            on_event,
            "intel",
            screen_intel=_compact_screen_intel(state.get("screen_intel")),
            steps=list(steps_executed),
        )
    else:
        tool_result_obj = {
            "success": False,
            "denied_by_user": True,
            "error": "User denied execution of this action. Do not attempt to run it; acknowledge gracefully and suggest an alternative or summarize without running it.",
        }
        steps_executed.append({
            "step": step_num,
            "type": "denied",
            "action": tname,
            "tool": tname,
            "target": pending_action.get("target") or "",
            "command": cmd_str,
            "stdout": "",
            "stderr": "Action denied by user.",
            "exit_code": -1,
            "duration": 0.0,
        })

    if kind == "agent_tool":
        tc = state.get("current_tc") or {}
        tc_id = tc.get("id") or tc.get("name") or f"call_{step_num}"
        tool_msg = {
            "role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_TOOL",
            "text": json.dumps(tool_result_obj, ensure_ascii=False),
            "toolCallId": tc_id,
            "toolResultIsError": not bool(tool_result_obj.get("success", False)),
        }
        working_messages.append(tool_msg)
        turn_messages.append(tool_msg)
        return _run_assistant_agent_loop(
            state_ctx=state,
            working_messages=working_messages,
            turn_messages=turn_messages,
            steps_executed=steps_executed,
            thinking_parts=thinking_parts,
            current_sig=current_sig,
            served_model=served_model,
            current_resp=state.get("current_resp") or "",
            current_tool_calls=[],
            res_obj=None,
            pending_tool_queue=list(state.get("remaining_tool_calls") or []),
            step_idx_start=int(state.get("step_idx") or 1) + 1,
            on_event=on_event,
        )

    # Fenced tool resume
    if allowed:
        if tname in ("execute_powershell", "execute_command"):
            err_msg = f"Error: {tool_result_obj.get('stderr')}\n" if tool_result_obj.get("stderr") else ""
            res_text = f"[SYSTEM TOOL RESULT]\nCommand: {cmd_str}\nOutput:\n{tool_result_obj.get('stdout') or '(no stdout)'}\n{err_msg}Exit Code: {tool_result_obj.get('exit_code')} ({tool_result_obj.get('duration')}s)\n\nSynthesize a clean final answer or call the next tool."
        else:
            res_text = f"[MCP TOOL RESULT - {tname}]\n{json.dumps(tool_result_obj, indent=2)}\n\nSynthesize a clean final answer or call the next tool."
    else:
        res_text = f"[USER DENIED ACTION - {tname}]\nCommand: {cmd_str}\nThe user clicked Deny and refused execution. Inform the user clearly and do not run this command."

    result_user_msg = {"role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_USER", "text": res_text}
    working_messages.append(result_user_msg)
    turn_messages.append(result_user_msg)

    res_obj = _invoke_assistant_model(
        "",
        state["target_model"],
        system_prompt=state["system_prompt_full"],
        messages=working_messages,
        tools=state["tools_def"],
        thinking_level=state["target_thinking_level"],
    )
    next_resp = res_obj.get("response") or (f"Action `{tname}` was denied." if not allowed else "")
    if res_obj.get("ok") and res_obj.get("thinking"):
        thinking_parts.append(res_obj["thinking"])
    if res_obj.get("thinkingSignature"):
        current_sig = res_obj["thinkingSignature"]
    served_model = res_obj.get("servedModel") or served_model

    return _run_assistant_agent_loop(
        state_ctx=state,
        working_messages=working_messages,
        turn_messages=turn_messages,
        steps_executed=steps_executed,
        thinking_parts=thinking_parts,
        current_sig=current_sig,
        served_model=served_model,
        current_resp=next_resp,
        current_tool_calls=res_obj.get("toolCalls") or [],
        res_obj=res_obj,
        pending_tool_queue=None,
        step_idx_start=int(state.get("step_idx") or 1) + 1,
        on_event=on_event,
    )


def query_gemini_assistant(
    prompt: str,
    history: list = None,
    model: str = None,
    thinking_level: str = None,
    conversation_id: str = None,
    system_instruction: str = None,
    screenshot_info: dict = None,
    enable_web_search: bool = False,
    mode: str = None,
    persist_history: bool = True,
    on_event=None,
    surface: str = "assistant",
    allow_gui_tools: bool = True,
    cancel_event=None,
    allow_screen_vision: bool = None,
    execution_mode_override: str = None,
) -> dict:
    """Queries Gemini directly via GetModelResponse with multi-turn encrypted thinking memory
    (thinkingSignature), persistent conversation history, inline vision, and approval-gated tool execution."""
    if not prompt or not prompt.strip():
        return {"success": False, "error": "Empty prompt"}

    auth_state = llm_refiner.get_antigravity_auth_status(allow_start=True)
    if not auth_state.get("installed"):
        db.clear_user_profile()
        return {
            "success": False,
            "error": f"Google Antigravity is required for AI models to work, but it is not installed. Install it from {llm_refiner.ANTIGRAVITY_DOWNLOAD_URL}"
        }
    if auth_state.get("logged_out"):
        db.clear_user_profile()
        return {
            "success": False,
            "logged_out": True,
            "error": "You are signed out of Google Antigravity. Open Antigravity and sign in with your Google account so AI models can work."
        }

    clean_prompt = prompt.strip()
    conv_id = str(conversation_id or uuid.uuid4())
    account_email = str(auth_state.get("email") or "")

    cfg = db.load_config() if hasattr(db, "load_config") else {}
    live_cache = llm_refiner._read_live_models_cache()
    default_live_asst = (
        live_cache.get("defaultAssistantModel")
        or llm_refiner.select_preferred_flash_lite_model()
        or llm_refiner.PRIMARY_MODEL
    )
    requested_model = model or cfg.get("ai_assistant_model") or default_live_asst
    target_model = llm_refiner.resolve_model_id(requested_model, default=default_live_asst)
    target_thinking_level = thinking_level or cfg.get("ai_assistant_thinking_level") or "high"
    if execution_mode_override:
        exec_mode = get_effective_execution_mode({**cfg, "livetalk_execution_mode": execution_mode_override, "ai_execution_mode": execution_mode_override}, surface=surface)
    else:
        exec_mode = get_effective_execution_mode(cfg, surface=surface)
    enable_system_commands = (exec_mode != "disabled")
    if allow_screen_vision is not None:
        enable_screen_vision = bool(allow_screen_vision)
    else:
        enable_screen_vision = True if surface == "livetalk" else cfg.get("enable_screen_vision", True)

    resolved_mode = mode or ("livetalk" if surface == "livetalk" else cfg.get("ai_assistant_mode", "general"))
    if system_instruction and system_instruction.strip():
        instruction = system_instruction.strip()
    elif surface == "livetalk" or resolved_mode == "livetalk":
        instruction = prompts.get_livetalk_system_prompt(cfg)
    else:
        saved_presets = cfg.get("ai_assistant_presets", {}) if isinstance(cfg.get("ai_assistant_presets"), dict) else {}
        if resolved_mode == "custom":
            custom_prompt = cfg.get("ai_assistant_custom_prompt") or cfg.get("ai_assistant_system_prompt") or ""
            instruction = prompts.get_assistant_preset_prompt("custom", custom_prompt)
        elif saved_presets.get(resolved_mode):
            instruction = saved_presets[resolved_mode]
        else:
            instruction = prompts.get_assistant_preset_prompt(resolved_mode, "")

    # Check for direct system command trigger (e.g. prompt starts with '$ ' or '> ' or 'run: ')
    is_direct_command = False
    cmd_to_run = ""
    for prefix in ("$ ", "> ", "run: ", "powershell: ", "cmd: "):
        if clean_prompt.lower().startswith(prefix):
            is_direct_command = True
            cmd_to_run = clean_prompt[len(prefix):].strip()
            break

    if is_direct_command and cmd_to_run:
        if not enable_system_commands:
            output_body = (
                "⚠️ **System Command Execution Disabled**\n\n"
                f"Attempted command: `$ {cmd_to_run}`\n\n"
                "System command execution is currently disabled in your Settings. "
                "You can re-enable it anytime in **Settings** or the **Assistant Policy (⚙️)** panel."
            )
            return {
                "success": True,
                "status": "completed",
                "response": output_body,
                "conversation_id": conv_id,
                "is_system_command": True,
                "execution_mode": exec_mode,
                "command_result": {"success": False, "stderr": "Execution disabled in Settings", "exit_code": -1, "duration": 0.0, "command": cmd_to_run},
                "steps": [{
                    "step": 1,
                    "type": "blocked",
                    "action": "execute_command",
                    "command": cmd_to_run,
                    "stdout": "",
                    "stderr": "Command execution blocked: System command execution is disabled by user policy in Settings.",
                    "exit_code": -1,
                    "duration": 0.0
                }]
            }

        need_apr, risk_info = _should_require_approval(exec_mode, "execute_powershell", {"command": cmd_to_run}, cmd_to_run)
        if need_apr:
            state_ctx = {
                "conversation_id": conv_id,
                "user_prompt": clean_prompt,
                "user_attachments": [],
                "exec_mode": exec_mode,
                "resolved_mode": resolved_mode,
                "enable_system_commands": enable_system_commands,
                "target_model": target_model,
                "target_thinking_level": target_thinking_level,
                "system_prompt_full": "",
                "tools_def": [],
                "web_citations": [],
                "screen_intel": None,
                "screen_analysis_active": False,
                "is_explanatory_query": False,
                "user_wants_action": True,
                "account_email": account_email,
                "persist_history": persist_history,
                "direct_cmd": cmd_to_run,
            }
            return _pause_for_human_approval(
                state_ctx=state_ctx,
                kind="direct_command",
                tool_name="execute_powershell",
                tool_args={"command": cmd_to_run},
                cmd_preview=cmd_to_run,
                risk_info=risk_info,
                current_tc=None,
                remaining_tool_calls=[],
                fenced_info=None,
                working_messages=[],
                turn_messages=[],
                steps_executed=[],
                thinking_parts=[],
                current_sig="",
                served_model="",
                current_resp="",
                step_idx=1,
            )

        cmd_result = execute_system_command(cmd_to_run, enforce_policy=False)
        output_body = (
            f"```powershell\n$ {cmd_to_run}\n"
            f"{cmd_result['stdout'] if cmd_result['stdout'] else (cmd_result['stderr'] or '(Command finished with no output)')}\n"
            f"```\n"
            f"*(Execution time: {cmd_result['duration']}s • Exit Code: {cmd_result['exit_code']})*"
        )
        direct_steps = [{
            "step": 1,
            "type": "powershell",
            "action": "execute_command",
            "command": cmd_to_run,
            "stdout": cmd_result["stdout"],
            "stderr": cmd_result["stderr"],
            "exit_code": cmd_result["exit_code"],
            "duration": cmd_result["duration"]
        }]
        _persist_completed_turn(
            state_ctx={
                "conversation_id": conv_id,
                "user_prompt": clean_prompt,
                "user_attachments": [],
                "web_citations": [],
                "screen_intel": None,
                "resolved_mode": resolved_mode,
                "exec_mode": exec_mode,
                "account_email": account_email,
                "persist_history": persist_history,
            },
            final_resp=output_body,
            thinking_parts=[],
            current_sig="",
            working_messages=[{"role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_USER", "text": clean_prompt}, {"role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_MODEL", "text": output_body}],
            turn_messages=[{"role": "assistant", "content": output_body}],
            steps_executed=direct_steps,
            served_model=target_model,
        )
        return {
            "success": True,
            "status": "completed",
            "response": output_body,
            "conversation_id": conv_id,
            "is_system_command": True,
            "execution_mode": exec_mode,
            "command_result": cmd_result,
            "steps": direct_steps,
        }

    # Auto-detect screen analysis & question-solving intent
    is_screen_req = False
    has_explicit_image = bool(screenshot_info and (screenshot_info.get("file_path") or screenshot_info.get("data_url")))
    if has_explicit_image:
        is_screen_req = True
    elif enable_screen_vision and is_screen_query(clean_prompt):
        is_screen_req = True

    media_items = []
    raw_b64 = None
    snap_path = None
    img_mime = "image/jpeg"
    img_ext = "jpg"
    user_attachments = []

    if screenshot_info:
        data_url = screenshot_info.get("data_url") or ""
        if data_url and "," in data_url:
            header_part, raw_b64 = data_url.split(",", 1)
            if "image/png" in header_part.lower():
                img_mime = "image/png"
                img_ext = "png"
            elif "image/webp" in header_part.lower():
                img_mime = "image/webp"
                img_ext = "webp"
            try:
                snap_path = os.path.join(db.DATA_DIR, f"latest_screenshot.{img_ext}")
                os.makedirs(os.path.dirname(snap_path), exist_ok=True)
                raw_bytes = base64.b64decode(raw_b64)
                with open(snap_path, "wb") as f:
                    f.write(raw_bytes)
            except Exception as b64_err:
                print(f"[Assistant] Error saving data_url screenshot: {b64_err}")
        elif screenshot_info.get("file_path") and os.path.exists(screenshot_info["file_path"]):
            snap_path = screenshot_info["file_path"]
            if snap_path.lower().endswith(".png"):
                img_mime = "image/png"
                img_ext = "png"
            try:
                with open(snap_path, "rb") as f:
                    raw_b64 = base64.b64encode(f.read()).decode("ascii")
            except Exception:
                pass

    if not raw_b64 and is_screen_req and enable_screen_vision:
        _emit_stream_event(on_event, "status", stage="screen", label="Capturing active screen...")
        captured = capture_screen(enforce_policy=False, play_chime=(surface != "livetalk"))
        if captured.get("success"):
            snap_path = captured.get("file_path")
        if snap_path and os.path.exists(snap_path):
            try:
                with open(snap_path, "rb") as f:
                    raw_b64 = base64.b64encode(f.read()).decode("ascii")
            except Exception:
                pass

    if raw_b64 and persist_history:
        att_info = screenshot_info if (screenshot_info and (screenshot_info.get("data_url") or screenshot_info.get("file_path"))) else {
            "file_path": snap_path,
            "data_url": f"data:{img_mime};base64,{raw_b64}",
            "label": "Screen Capture",
        }
        try:
            user_attachments = db.save_assistant_media(att_info)
        except Exception:
            user_attachments = []

    ocr_extracted_text = ""
    if raw_b64:
        try:
            import io
            img_bytes = base64.b64decode(raw_b64)
            pil_img = Image.open(io.BytesIO(img_bytes))
            if user_attachments and not user_attachments[0].get("width"):
                user_attachments[0]["width"] = pil_img.width
                user_attachments[0]["height"] = pil_img.height
            try:
                import winocr
                ocr_res = winocr.recognize_pil_sync(pil_img)
                if ocr_res and isinstance(ocr_res, dict) and ocr_res.get("text"):
                    ocr_extracted_text = ocr_res["text"].strip()
            except Exception as ocr_err:
                print(f"[Assistant] winocr notice: {ocr_err}")
        except Exception as img_err:
            print(f"[Assistant] Image decoding notice: {img_err}")

        media_items.append({"mimeType": img_mime, "inlineData": raw_b64})

    screen_intel = extract_screen_intelligence(snap_path) if is_screen_req else None

    web_citations = []
    should_search = False
    lower_p = clean_prompt.lower()
    web_search_triggers = (
        "search web", "search the web", "search internet", "search the internet",
        "google ", "latest news", "who won", "current price", "weather in", "stock price",
        "recent news", "what happened today", "live score", "news on", "breakthroughs in"
    )
    if not is_screen_req:
        if enable_web_search or any(k in lower_p for k in web_search_triggers):
            should_search = True
    if should_search:
        _emit_stream_event(on_event, "status", stage="web", label="Searching live web...")
        search_res = search_web_unified(clean_prompt)
        web_citations = search_res.get("results", [])

    if exec_mode == "always_ask":
        approval_note = "Approval Policy: MANUAL APPROVAL — EVERY command or mutating action will pause for user Allow Run confirmation before executing."
    elif exec_mode == "review_dangerous":
        approval_note = "Approval Policy: SMART REVIEW — safe read-only inspections run automatically; dangerous, destructive, registry, or file-overwriting actions pause for user Allow Run approval."
    else:
        approval_note = "Approval Policy: UNRESTRICTED FULL AUTOMATION — tools and commands run autonomously."

    if enable_system_commands:
        gui_note = (
            " You also have full Windows GUI control tools (`capture_fresh_screen`, `list_open_windows`, `get_ui_elements`, "
            "`focus_window`, `click_ui_element`, `click_screen`, `move_mouse`, `drag_mouse`, `scroll_screen`, `type_text`, `press_hotkey`)."
            if allow_gui_tools else ""
        )
        tool_policy_note = (
            "\n--- SYSTEM & TOOL CAPABILITIES ---\n"
            "You have direct deterministic tools (`web_search`, `fetch_url`, `search_files`, `list_directory`, `read_file`, `write_file`, "
            "`launch_app`, `get_system_info`, `execute_powershell`, `run_python`)." + gui_note + " All commands execute silently "
            "without console popup windows. Proactively use `web_search` (and `fetch_url` when deeper detail helps) whenever the user asks about "
            "current news, live facts, recent releases, weather, prices, or uncertain external topics. Use native tool calls whenever you need to "
            "inspect files, run Python/PowerShell, check system status, launch apps, or interact with the desktop GUI.\n"
            f"{approval_note}\n"
        )
    else:
        gui_ro_note = " Plus GUI inspection (`capture_fresh_screen`, `list_open_windows`, `get_ui_elements`)." if allow_gui_tools else ""
        tool_policy_note = (
            "\n--- SYSTEM TOOL RESTRICTED POLICY ---\n"
            "NOTICE: System command execution (`execute_powershell`, `run_python`), application launching (`launch_app`), GUI input, and file writes "
            "(`write_file`) are DISABLED by user policy in Settings. Read-only tools (`web_search`, `fetch_url`, `search_files`, "
            "`list_directory`, `read_file`, `get_system_info`)" + gui_ro_note + " remain available—use `web_search` automatically when live web knowledge is needed.\n"
        )
    system_prompt_full = f"{instruction.strip()}\n{tool_policy_note}"
    tools_def = _get_assistant_tools(bool(enable_system_commands), include_gui_tools=bool(allow_gui_tools))

    turn_parts = []
    if web_citations:
        turn_parts.append("--- REAL-TIME WEB SEARCH INTELLIGENCE ---")
        for i, c in enumerate(web_citations, 1):
            turn_parts.append(f"[{i}] {c['title']} ({c.get('source', 'Web')})\nSummary: {c['snippet']}\nURL: {c['url']}")
        turn_parts.append("Use the verified web intelligence above with citations [1], [2] where relevant.\n--- END WEB SEARCH ---")

    if screen_intel:
        turn_parts.append("--- LIVE SCREEN CONTEXT ---")
        turn_parts.append(f"Active Foreground App: {screen_intel['app_name']} | Window: {screen_intel['window_title'] or 'Main Workspace'}")
        if screen_intel.get("focused_element"):
            turn_parts.append(f"Focused Control: {screen_intel['focused_element']}")
        if screen_intel.get("field_content"):
            turn_parts.append(f"ACTIVE TEXT FIELD:\n\"\"\"\n{screen_intel['field_content']}\n\"\"\"")
        turn_parts.append("[NATIVE SCREENSHOT ATTACHED]")

    if ocr_extracted_text:
        turn_parts.append(f"--- WINDOWS OCR EXTRACTED TEXT ---\n{ocr_extracted_text}\n--- END OCR TEXT ---")

    if screen_intel or ocr_extracted_text or media_items:
        turn_parts.append(
            "Analyze the displayed screen/question carefully using both the attached image and context, run tools if verification is needed, and deliver a clear step-by-step solution."
        )
    elif screenshot_info and screenshot_info.get("file_path"):
        turn_parts.append(f"[SCREENSHOT ATTACHED ({screenshot_info.get('width')}x{screenshot_info.get('height')})]")

    user_turn_text = (("\n".join(turn_parts) + f"\n\n{clean_prompt}") if turn_parts else clean_prompt)
    current_user_msg = {"role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_USER", "text": user_turn_text}
    if media_items:
        current_user_msg["media"] = media_items

    # Rehydrate prior structured turns (RAM cache -> SQLite persistent history -> frontend history)
    session_msgs = _load_session_messages(conv_id) if (conversation_id or (history and len(history) > 0)) else []
    if not session_msgs and persist_history and conversation_id:
        try:
            saved_conv = db.get_assistant_conversation(conv_id, include_media_data_urls=False)
            if saved_conv and isinstance(saved_conv.get("messages"), list):
                session_msgs = _history_to_proto_messages(saved_conv["messages"], current_prompt=clean_prompt)
        except Exception:
            pass
    history_msgs = _history_to_proto_messages(history or [], current_prompt=clean_prompt)
    if session_msgs and len(session_msgs) >= len(history_msgs):
        prior_messages = session_msgs
    else:
        prior_messages = history_msgs

    working_messages = list(prior_messages) + [current_user_msg]
    turn_messages = []

    try:
        steps_executed = []
        if is_screen_req or screen_intel or media_items:
            app_title = screen_intel.get("app_name", "Desktop") if screen_intel else "Desktop"
            win_title = screen_intel.get("window_title", "") if screen_intel else ""
            display_title = f"{app_title} ({win_title})" if win_title else app_title
            lines_c = screen_intel.get("lines_count", 0) if screen_intel else 0
            did_capture = not has_explicit_image
            _cap_w, _cap_h, _cap_q, cap_label = resolve_screen_capture_limits(cfg)
            if isinstance(screenshot_info, dict) and screenshot_info.get("width") and screenshot_info.get("height"):
                cap_desc = f"{screenshot_info.get('width')}x{screenshot_info.get('height')}"
            else:
                cap_desc = cap_label
            steps_executed.append({
                "step": 1,
                "type": "screen_vision",
                "action": "capture_screen" if did_capture else "analyze_image",
                "tool": "screen_vision",
                "target": display_title,
                "command": f"capture_screen({cap_desc})" if did_capture else "analyze_attached_image()",
                "stdout": (f"Captured and analyzed active screen: {display_title}" if did_capture else f"Analyzed attached image in context: {display_title}") + (f" ({lines_c} lines contextual text detected)" if lines_c else ""),
                "stderr": "",
                "exit_code": 0,
                "duration": 0.12
            })
            _emit_stream_event(
                on_event,
                "intel",
                screen_intel=_compact_screen_intel(screen_intel),
                steps=list(steps_executed),
            )

        if cancel_event is not None and cancel_event.is_set():
            return {"success": False, "cancelled": True, "error": "Interrupted by user"}

        lower_clean = clean_prompt.lower()
        is_explanatory_query = bool(re.match(r"^(how to|how do i|how can i|what is|what are|what does|what command|which command|explain|show me|give me|draft|write a script|create a script|generate a script|example of|tutorial)\b", lower_clean))
        action_verbs = ("create", "make", "write", "open", "launch", "run", "execute", "delete", "remove", "save", "start", "kill", "search", "list", "check", "find", "count", "click", "type", "scroll", "press", "screenshot", "capture", "install", "edit", "read")
        user_wants_action = (not is_explanatory_query) and any(re.search(r'\b' + v + r'\b', lower_clean) for v in action_verbs)
        has_path_or_url = bool(re.search(r'[a-zA-Z]:\\|https?://|/\w+/\w+', clean_prompt))

        _emit_stream_event(on_event, "status", stage="model", label="Thinking...")

        # Real-time token streaming via StreamModelResponse for conversational/explanatory turns
        # (Antigravity's StreamModelResponse rejects tools/toolChoice, so action turns use GetModelResponse)
        res_obj = None
        if callable(on_event) and (not tools_def or (not user_wants_action and not has_path_or_url)):
            try:
                s_port, s_csrf = llm_refiner.discover_server(raise_on_error=False, auto_start=False)
                if s_port and s_csrf:
                    s_cat = llm_refiner._read_live_models_cache()
                    s_models = s_cat.get("allModels") or []
                    s_default = (
                        s_cat.get("defaultAssistantModel")
                        or llm_refiner.select_preferred_flash_lite_model(s_models)
                        or llm_refiner.PRIMARY_MODEL
                    )
                    s_model = llm_refiner.resolve_model_id(target_model, s_default)
                    s_tl = llm_refiner.resolve_thinking_level_enum(s_model, target_thinking_level or "")
                    s_msgs = list(working_messages) if working_messages else None
                    emitted_delta = [False]
                    def _on_stream_delta(d):
                        emitted_delta[0] = True
                        _emit_stream_event(on_event, "delta", text=d)
                    s_res = llm_refiner.stream_model_response(
                        port=s_port,
                        csrf_token=s_csrf,
                        model_id=s_model,
                        prompt=clean_prompt,
                        system_prompt=system_prompt_full,
                        messages=s_msgs,
                        thinking_level=s_tl,
                        media=media_items,
                        timeout=60.0,
                        on_delta=_on_stream_delta,
                        on_thinking=lambda t: _emit_stream_event(on_event, "thinking", thinking=t),
                        cancel_event=cancel_event,
                    )
                    if s_res.get("ok") and s_res.get("response"):
                        res_obj = s_res
                    elif emitted_delta[0]:
                        _emit_stream_event(on_event, "stream_reset")
            except Exception:
                res_obj = None

        if res_obj is None:
            res_obj = _invoke_assistant_model(
                clean_prompt,
                target_model,
                media_items=media_items,
                system_prompt=system_prompt_full,
                messages=working_messages,
                tools=tools_def,
                thinking_level=target_thinking_level,
            )
        if cancel_event is not None and cancel_event.is_set():
            return {"success": False, "cancelled": True, "error": "Interrupted by user"}
        if not res_obj.get("ok") or (not res_obj.get("response") and not res_obj.get("toolCalls")):
            err_res = {"success": False, "error": res_obj.get("error") or "Empty model response"}
            if res_obj.get("logged_out"):
                err_res["logged_out"] = True
            return err_res

        current_resp = res_obj.get("response") or ""
        thinking_parts = [res_obj["thinking"]] if res_obj.get("thinking") else []
        if thinking_parts and not res_obj.get("streamed"):
            _emit_stream_event(on_event, "thinking", thinking=thinking_parts[0])
        current_sig = res_obj.get("thinkingSignature") or ""
        current_tool_calls = res_obj.get("toolCalls") or []
        served_model = res_obj.get("servedModel") or target_model

        state_ctx = {
            "conversation_id": conv_id,
            "user_prompt": clean_prompt,
            "user_attachments": user_attachments,
            "exec_mode": exec_mode,
            "resolved_mode": resolved_mode,
            "enable_system_commands": enable_system_commands,
            "target_model": target_model,
            "target_thinking_level": target_thinking_level,
            "system_prompt_full": system_prompt_full,
            "tools_def": tools_def,
            "web_citations": web_citations,
            "screen_intel": screen_intel,
            "screen_analysis_active": bool(screen_intel or media_items),
            "is_explanatory_query": is_explanatory_query,
            "user_wants_action": user_wants_action,
            "account_email": account_email,
            "persist_history": persist_history,
        }

        return _run_assistant_agent_loop(
            state_ctx=state_ctx,
            working_messages=working_messages,
            turn_messages=turn_messages,
            steps_executed=steps_executed,
            thinking_parts=thinking_parts,
            current_sig=current_sig,
            served_model=served_model,
            current_resp=current_resp,
            current_tool_calls=current_tool_calls,
            res_obj=res_obj,
            pending_tool_queue=None,
            step_idx_start=1,
            on_event=on_event,
            cancel_event=cancel_event,
        )
    except Exception as e:
        return {"success": False, "error": str(e)}

def paste_to_active_window(text: str) -> dict:
    """Pastes the specified text directly into the foreground window using private clipboard."""
    try:
        system_context.paste_cleanly(text)
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}

def _safe_print_json(obj):
    """Writes pure JSON safely without crashing if the caller closed stdout or timed out."""
    target = getattr(sys, "_CLI_JSON_STDOUT", None) or sys.stdout
    if target is None:
        return
    try:
        payload = json.dumps(obj, ensure_ascii=False)
        target.write(payload + "\n")
        target.flush()
    except (OSError, BrokenPipeError, ValueError):
        pass

def _read_cli_payload(argv, default="{}"):
    """Reads CLI argument payload from inline JSON or `--payload-file <path>` (cleans up temp file)."""
    if len(argv) <= 2:
        return default
    if argv[2] == "--payload-file" and len(argv) > 3:
        fpath = argv[3]
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                return f.read()
        finally:
            try:
                os.remove(fpath)
            except Exception:
                pass
    return argv[2]

def main():
    try:
        if len(sys.argv) > 1:
            cmd = sys.argv[1].lower()
            if cmd == "query":
                raw_input = _read_cli_payload(sys.argv, "{}")
                try:
                    params = json.loads(raw_input)
                except Exception:
                    params = {"prompt": raw_input}
                result = query_gemini_assistant(
                    prompt=params.get("prompt") or params.get("message", ""),
                    history=params.get("history", []),
                    model=params.get("model"),
                    thinking_level=params.get("thinking_level"),
                    conversation_id=params.get("conversation_id"),
                    system_instruction=params.get("system_instruction") or params.get("system_prompt"),
                    screenshot_info=params.get("screenshot_info"),
                    enable_web_search=params.get("enable_web_search") or params.get("web_search", False),
                    mode=params.get("mode")
                )
                _safe_print_json(result)

            elif cmd == "approval-resolve":
                raw_input = _read_cli_payload(sys.argv, "{}")
                params = json.loads(raw_input) if raw_input else {}
                result = resolve_assistant_approval(
                    approval_id=params.get("approval_id", ""),
                    decision=params.get("decision", "allow"),
                    edited_command=params.get("edited_command"),
                )
                _safe_print_json(result)

            elif cmd == "conversations-list":
                raw_input = _read_cli_payload(sys.argv, "{}")
                params = json.loads(raw_input) if raw_input else {}
                items = db.list_assistant_conversations(limit=int(params.get("limit", 0) or 0), search=params.get("search", ""))
                _safe_print_json({"success": True, "conversations": items})

            elif cmd == "conversation-get":
                raw_input = _read_cli_payload(sys.argv, "{}")
                params = json.loads(raw_input) if raw_input else {}
                conv = db.get_assistant_conversation(params.get("conversation_id", ""))
                _safe_print_json({"success": bool(conv), "conversation": conv})

            elif cmd == "conversation-rename":
                raw_input = _read_cli_payload(sys.argv, "{}")
                params = json.loads(raw_input) if raw_input else {}
                ok = db.rename_assistant_conversation(params.get("conversation_id", ""), params.get("title", ""))
                _safe_print_json({"success": ok})

            elif cmd == "conversation-pin":
                raw_input = _read_cli_payload(sys.argv, "{}")
                params = json.loads(raw_input) if raw_input else {}
                ok = db.toggle_pin_assistant_conversation(params.get("conversation_id", ""), bool(params.get("pinned", True)))
                _safe_print_json({"success": ok})

            elif cmd == "conversation-delete":
                raw_input = _read_cli_payload(sys.argv, "{}")
                params = json.loads(raw_input) if raw_input else {}
                ok = db.delete_assistant_conversation(params.get("conversation_id", ""))
                _safe_print_json({"success": ok})

            elif cmd == "conversations-clear":
                ok = db.clear_assistant_conversations()
                _safe_print_json({"success": ok})

            elif cmd == "models":
                result = get_available_models_catalog()
                _safe_print_json(result)

            elif cmd == "refine":
                raw_input = _read_cli_payload(sys.argv, "{}")
                try:
                    params = json.loads(raw_input)
                except Exception:
                    params = {"text": raw_input}
                result = refine_voice_prompt(
                    raw_text=params.get("text", ""),
                    model=params.get("model")
                )
                _safe_print_json(result)

            elif cmd == "search":
                raw_input = _read_cli_payload(sys.argv, "{}")
                try:
                    params = json.loads(raw_input)
                except Exception:
                    params = {"query": raw_input}
                result = search_web_unified(params.get("query", ""))
                _safe_print_json(result)

            elif cmd == "exec":
                raw_input = _read_cli_payload(sys.argv, "{}")
                try:
                    params = json.loads(raw_input)
                    command_str = params.get("command", "")
                    shell_type = params.get("shell", "powershell")
                except Exception:
                    command_str = raw_input
                    shell_type = "powershell"
                res = execute_system_command(command_str, shell=shell_type)
                _safe_print_json(res)

            elif cmd == "screenshot":
                res = capture_screen()
                _safe_print_json(res)

            elif cmd == "paste":
                raw_input = _read_cli_payload(sys.argv, "{}")
                try:
                    params = json.loads(raw_input)
                    text_to_paste = params.get("text", "")
                except Exception:
                    text_to_paste = raw_input
                res = paste_to_active_window(text_to_paste)
                _safe_print_json(res)

            elif cmd == "tts-synth":
                import edge_tts_service
                raw_input = _read_cli_payload(sys.argv, "{}")
                try:
                    params = json.loads(raw_input)
                except Exception:
                    params = {"text": raw_input}
                res = edge_tts_service.synthesize_text(
                    text=params.get("text", ""),
                    voice=params.get("voice", ""),
                    rate=params.get("rate", "+0%"),
                    service=params.get("service") or params.get("tts_service"),
                )
                _safe_print_json(res)

            elif cmd == "tts-demo":
                import edge_tts_service
                raw_input = _read_cli_payload(sys.argv, "{}")
                try:
                    params = json.loads(raw_input)
                    voice = params.get("voice", "")
                    rate = params.get("rate", "+0%")
                    service = params.get("service") or params.get("tts_service")
                except Exception:
                    voice = raw_input or ""
                    rate = "+0%"
                    service = None
                res = edge_tts_service.get_demo_audio(voice=voice, rate=rate, service=service)
                _safe_print_json(res)

            elif cmd == "tts-voices":
                import edge_tts_service
                bundle = edge_tts_service.get_voices_bundle()
                _safe_print_json(bundle)
            else:
                _safe_print_json({"success": False, "error": f"Unknown command: {cmd}"})
        else:
            _safe_print_json({"success": True, "status": "Assistant Service Ready"})
    except Exception as e:
        _safe_print_json({"success": False, "error": str(e)})

if __name__ == "__main__":
    main()

