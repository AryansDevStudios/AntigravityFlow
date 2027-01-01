"""
AntigravityFlow - Active System Context & Non-Polluting Input Injection
======================================================================
Extracts rich foreground application metadata, mouse cursor target, focused control,
and entire in-memory text field contents (via UI Automation) without clipboard snooping.
Provides private text injection that never pollutes Windows Clipboard History (Win+V).
"""

import ctypes
from ctypes import wintypes
import os
import re
import threading
import time
import psutil
import uiautomation as auto

# Win32 Clipboard Formats for Windows 10/11 Clipboard History Exclusion
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalSize.restype = ctypes.c_size_t
kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.restype = wintypes.HGLOBAL
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]

user32.SetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.EnumClipboardFormats.restype = wintypes.UINT
user32.EnumClipboardFormats.argtypes = [wintypes.UINT]

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
GMEM_ZEROINIT = 0x0040

try:
    CF_EXCLUDE_CLIPBOARD = user32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
    CF_CAN_INCLUDE_HISTORY = user32.RegisterClipboardFormatW("CanIncludeInClipboardHistory")
    CF_CAN_UPLOAD_CLOUD = user32.RegisterClipboardFormatW("CanUploadToCloudClipboard")
except Exception:
    CF_EXCLUDE_CLIPBOARD = 0
    CF_CAN_INCLUDE_HISTORY = 0
    CF_CAN_UPLOAD_CLOUD = 0


def get_fast_foreground_app_info() -> tuple:
    """Sub-millisecond pure Win32 foreground (app_name, window_title) lookup without COM/UIA."""
    app_name = "Desktop"
    window_title = ""
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return app_name, window_title
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            buff = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buff, length + 1)
            window_title = buff.value
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value:
            resolved = ""
            try:
                hproc = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
                if hproc:
                    try:
                        qbuf = ctypes.create_unicode_buffer(520)
                        qsz = wintypes.DWORD(520)
                        if kernel32.QueryFullProcessImageNameW(hproc, 0, qbuf, ctypes.byref(qsz)) and qbuf.value:
                            resolved = os.path.basename(qbuf.value)
                    finally:
                        kernel32.CloseHandle(hproc)
            except Exception:
                pass
            if not resolved:
                try:
                    resolved = psutil.Process(pid.value).name()
                except Exception:
                    resolved = ""
            if resolved:
                app_name = resolved
    except Exception:
        pass
    return app_name, window_title


def get_active_system_context(
    include_window: bool = True,
    include_cursor: bool = True,
    include_focused: bool = True,
    include_field: bool = True,
    max_field_words: int = 500,
    timeout_ms: float = 180.0
) -> dict:
    """Extracts foreground application, active window, mouse cursor coordinates/target,
    currently focused control, and bounded trailing text box contents (in-memory via UIA)
    without blocking callers when target apps have slow COM accessibility trees.
    """
    ctx = {
        "app_name": "Desktop",
        "window_title": "",
        "cursor_pos": (0, 0),
        "cursor_element": "",
        "focused_element": "",
        "field_content": "",
        "pre_cursor_tail": "",
        "is_editable": False
    }

    # 1. Foreground Application & Window Title (Pure Win32, zero COM dependency, <0.5ms)
    if include_window:
        app_name, window_title = get_fast_foreground_app_info()
        ctx["app_name"] = app_name
        ctx["window_title"] = window_title

    if not (include_cursor or include_focused or include_field):
        return ctx

    res_box = [None]
    done_evt = threading.Event()

    def _collect_uia():
        com_inited = False
        try:
            hr = ctypes.windll.ole32.CoInitialize(None)
            com_inited = (hr in (0, 1))
        except Exception:
            pass

        local_res = {}
        try:
            if include_cursor:
                try:
                    pt = wintypes.POINT()
                    if user32.GetCursorPos(ctypes.byref(pt)):
                        cx, cy = pt.x, pt.y
                        local_res["cursor_pos"] = (cx, cy)
                        try:
                            c_ctrl = auto.ControlFromPoint(cx, cy)
                            if c_ctrl:
                                local_res["cursor_element"] = f"{c_ctrl.ControlTypeName} ('{c_ctrl.Name or 'Unlabeled'}')"
                                if any(t in c_ctrl.ControlTypeName for t in ["Edit", "Document", "RichEdit", "ComboBox"]):
                                    local_res["is_editable"] = True
                        except Exception:
                            pass
                except Exception:
                    pass

            if include_focused or include_field:
                try:
                    f_ctrl = auto.GetFocusedControl()
                    if f_ctrl:
                        type_name = f_ctrl.ControlTypeName or "Control"
                        name_label = f_ctrl.Name or ""
                        auto_id = f_ctrl.AutomationId or ""
                        if include_focused:
                            local_res["focused_element"] = f"{type_name} (Name: '{name_label}', Id: '{auto_id}')"

                        if any(t in type_name for t in ["Edit", "Document", "RichEdit", "ComboBox"]):
                            local_res["is_editable"] = True

                        if include_field:
                            extracted = ""

                            try:
                                vp = f_ctrl.GetPattern(auto.PatternId.ValuePattern)
                                if vp:
                                    val = auto.ValuePattern(vp).Value
                                    if val and val.strip():
                                        extracted = val.strip()
                            except Exception:
                                pass

                            if not extracted:
                                try:
                                    tp = f_ctrl.GetPattern(auto.PatternId.TextPattern)
                                    if tp:
                                        tp_obj = auto.TextPattern(tp)
                                        try:
                                            sel = tp_obj.GetSelection()
                                            if sel and len(sel) > 0:
                                                pre_rng = sel[0].Clone()
                                                pre_rng.MoveEndpointByUnit(
                                                    auto.TextPatternRangeEndpoint.End,
                                                    auto.TextUnit.Character,
                                                    0,
                                                )
                                                pre_rng.MoveEndpointByUnit(
                                                    auto.TextPatternRangeEndpoint.Start,
                                                    auto.TextUnit.Character,
                                                    -120,
                                                )
                                                pre_val = pre_rng.GetText(120)
                                                if pre_val:
                                                    local_res["pre_cursor_tail"] = pre_val
                                        except Exception:
                                            pass
                                        try:
                                            val = tp_obj.DocumentRange.GetText(4000)
                                        except Exception:
                                            val = tp_obj.DocumentRange.GetText(-1)
                                        if val and val.strip():
                                            extracted = val.strip()
                                except Exception:
                                    pass

                            if not extracted:
                                try:
                                    lp = f_ctrl.GetPattern(auto.PatternId.LegacyIAccessiblePattern)
                                    if lp:
                                        val = auto.LegacyIAccessiblePattern(lp).Value
                                        if val and val.strip():
                                            extracted = val.strip()
                                except Exception:
                                    pass

                            if f_ctrl.NativeWindowHandle:
                                try:
                                    raw_win_txt = auto.GetEditText(f_ctrl.NativeWindowHandle)
                                    if raw_win_txt:
                                        if not extracted and raw_win_txt.strip():
                                            extracted = raw_win_txt.strip()
                                        if not local_res.get("pre_cursor_tail"):
                                            s_pos = wintypes.DWORD(0)
                                            e_pos = wintypes.DWORD(0)
                                            user32.SendMessageW(
                                                f_ctrl.NativeWindowHandle,
                                                0x00B0,  # EM_GETSEL
                                                ctypes.byref(s_pos),
                                                ctypes.byref(e_pos),
                                            )
                                            idx_start = int(s_pos.value)
                                            if 0 < idx_start <= len(raw_win_txt):
                                                local_res["pre_cursor_tail"] = raw_win_txt[:idx_start][-120:]
                                except Exception:
                                    pass

                            if extracted:
                                local_res["is_editable"] = True
                                words = extracted.split()
                                limit = max(50, min(2000, max_field_words))
                                if len(words) > limit:
                                    local_res["field_content"] = " ".join(words[-limit:])
                                else:
                                    local_res["field_content"] = extracted
                except Exception:
                    pass
        finally:
            if com_inited:
                try:
                    ctypes.windll.ole32.CoUninitialize()
                except Exception:
                    pass
            res_box[0] = local_res
            done_evt.set()

    t = threading.Thread(target=_collect_uia, daemon=True, name="UIAContextProbe")
    t.start()
    wait_sec = max(0.02, float(timeout_ms) / 1000.0) if (timeout_ms and timeout_ms > 0) else 0.25
    done_evt.wait(timeout=wait_sec)
    snap = res_box[0]
    if isinstance(snap, dict):
        ctx.update(snap)
    return ctx


def set_private_clipboard(text: str) -> bool:
    """Sets clipboard text with Windows 10/11 exclusion flags so Windows Clipboard History
    (Win+V) and Cloud Clipboard never record this transaction.
    """
    opened = False
    for _ in range(5):
        if user32.OpenClipboard(0):
            opened = True
            break
        time.sleep(0.01)
    if not opened:
        return False
    try:
        user32.EmptyClipboard()
        # 1. Unicode text content
        encoded = (text + '\0').encode('utf-16le')
        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not h_mem:
            return False
        ptr = kernel32.GlobalLock(h_mem)
        if not ptr:
            kernel32.GlobalFree(h_mem)
            return False
        ctypes.memmove(ptr, encoded, len(encoded))
        kernel32.GlobalUnlock(h_mem)
        if not user32.SetClipboardData(CF_UNICODETEXT, h_mem):
            kernel32.GlobalFree(h_mem)
            return False

        # 2. Exclude from monitor processing (Win+V filter)
        if CF_EXCLUDE_CLIPBOARD:
            h_ex = kernel32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, 4)
            if h_ex and not user32.SetClipboardData(CF_EXCLUDE_CLIPBOARD, h_ex):
                kernel32.GlobalFree(h_ex)

        # 3. CanIncludeInClipboardHistory = 0 (Explicitly disables Win+V recording)
        if CF_CAN_INCLUDE_HISTORY:
            h_hist = kernel32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, 4)
            if h_hist:
                ptr_hist = kernel32.GlobalLock(h_hist)
                if ptr_hist:
                    ctypes.memset(ptr_hist, 0, 4)
                    kernel32.GlobalUnlock(h_hist)
                if not user32.SetClipboardData(CF_CAN_INCLUDE_HISTORY, h_hist):
                    kernel32.GlobalFree(h_hist)

        # 4. CanUploadToCloudClipboard = 0
        if CF_CAN_UPLOAD_CLOUD:
            h_cloud = kernel32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, 4)
            if h_cloud:
                ptr_cloud = kernel32.GlobalLock(h_cloud)
                if ptr_cloud:
                    ctypes.memset(ptr_cloud, 0, 4)
                    kernel32.GlobalUnlock(h_cloud)
                if not user32.SetClipboardData(CF_CAN_UPLOAD_CLOUD, h_cloud):
                    kernel32.GlobalFree(h_cloud)

        return True
    except Exception:
        return False
    finally:
        user32.CloseClipboard()


IS_PASTING = False
_PASTE_LOCK = threading.Lock()
_PASTE_GEN = 0

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
SYNTHETIC_KEY_EXTRA_INFO = 0xAF005041


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


def build_sendinput_batch(events) -> tuple:
    """Builds an atomic Win32 SendInput _INPUT array from (vk, is_up) tuples."""
    ext_vks = {0x5B, 0x5C, 0xA3, 0xA5}
    arr = (_INPUT * len(events))()
    for idx, (vk, is_up) in enumerate(events):
        flags = KEYEVENTF_KEYUP if is_up else 0
        if vk in ext_vks:
            flags |= KEYEVENTF_EXTENDEDKEY
        try:
            scan = int(user32.MapVirtualKeyW(vk, 0))
        except Exception:
            scan = 0
        arr[idx].type = INPUT_KEYBOARD
        arr[idx].union.ki = _KEYBDINPUT(
            wVk=vk,
            wScan=scan,
            dwFlags=flags,
            time=0,
            dwExtraInfo=SYNTHETIC_KEY_EXTRA_INFO,
        )
    return arr, ctypes.sizeof(_INPUT)


def _dispatch_key_events(events):
    """Dispatches synthetic keystrokes atomically via Win32 SendInput (with keybd_event fallback)."""
    if not events:
        return
    try:
        arr, sz = build_sendinput_batch(events)
        sent = user32.SendInput(len(events), arr, sz)
        if sent == len(events):
            return
    except Exception:
        pass
    for vk, is_up in events:
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP if is_up else 0, 0)


def _capture_clipboard_snapshot() -> list:
    """Captures HGLOBAL-backed clipboard formats (text, HTML, RTF, DIB images, HDROP files)."""
    skip_formats = {2, 3, 9, 14, 0x0080, 0x0082, 0x0083, 0x008E}  # GDI / owner-display handles
    snapshot = []
    if not user32.OpenClipboard(0):
        return snapshot
    try:
        fmt = 0
        while len(snapshot) < 16:
            fmt = user32.EnumClipboardFormats(fmt)
            if not fmt:
                break
            if fmt in skip_formats:
                continue
            h_data = user32.GetClipboardData(fmt)
            if not h_data:
                continue
            sz = int(kernel32.GlobalSize(h_data) or 0)
            if sz <= 0 or sz > (12 * 1024 * 1024):
                continue
            ptr = kernel32.GlobalLock(h_data)
            if not ptr:
                continue
            try:
                raw = ctypes.string_at(ptr, sz)
                snapshot.append((int(fmt), raw))
            finally:
                kernel32.GlobalUnlock(h_data)
    except Exception:
        pass
    finally:
        user32.CloseClipboard()
    return snapshot


def _restore_clipboard_snapshot(snapshot: list) -> bool:
    """Restores previously captured clipboard formats cleanly without overwriting images/files."""
    if not snapshot:
        return False
    if not user32.OpenClipboard(0):
        return False
    try:
        user32.EmptyClipboard()
        restored = 0
        for fmt, raw in snapshot:
            if not raw:
                continue
            h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(raw))
            if not h_mem:
                continue
            ptr = kernel32.GlobalLock(h_mem)
            if not ptr:
                kernel32.GlobalFree(h_mem)
                continue
            ctypes.memmove(ptr, raw, len(raw))
            kernel32.GlobalUnlock(h_mem)
            if user32.SetClipboardData(fmt, h_mem):
                restored += 1
            else:
                kernel32.GlobalFree(h_mem)
        return restored > 0
    except Exception:
        return False
    finally:
        user32.CloseClipboard()


def build_unicode_sendinput_batch(text: str) -> tuple:
    """Builds atomic KEYEVENTF_UNICODE SendInput array from UTF-16 code units, mapping newlines to VK_RETURN."""
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    tokens = []
    for part in normalized.split("\n"):
        if part:
            encoded = part.encode("utf-16-le")
            for i in range(0, len(encoded), 2):
                tokens.append(("uni", int.from_bytes(encoded[i : i + 2], "little")))
        tokens.append(("enter", 0x0D))
    if tokens:
        tokens.pop()
    scan_enter = 0
    if any(kind == "enter" for kind, _ in tokens):
        try:
            scan_enter = int(user32.MapVirtualKeyW(0x0D, 0))
        except Exception:
            scan_enter = 0
    arr = (_INPUT * (len(tokens) * 2))()
    idx = 0
    for kind, val in tokens:
        if kind == "enter":
            for flags in (0, KEYEVENTF_KEYUP):
                arr[idx].type = INPUT_KEYBOARD
                arr[idx].union.ki = _KEYBDINPUT(
                    wVk=val,
                    wScan=scan_enter,
                    dwFlags=flags,
                    time=0,
                    dwExtraInfo=SYNTHETIC_KEY_EXTRA_INFO,
                )
                idx += 1
        else:
            for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
                arr[idx].type = INPUT_KEYBOARD
                arr[idx].union.ki = _KEYBDINPUT(
                    wVk=0,
                    wScan=val,
                    dwFlags=flags,
                    time=0,
                    dwExtraInfo=SYNTHETIC_KEY_EXTRA_INFO,
                )
                idx += 1
    return arr, ctypes.sizeof(_INPUT)


def type_unicode_text(text: str) -> bool:
    """Directly types text via Win32 SendInput KEYEVENTF_UNICODE without touching the clipboard."""
    global IS_PASTING
    s = str(text or "")
    if not s or os.name != "nt":
        return False
    with _PASTE_LOCK:
        IS_PASTING = True
        try:
            _dispatch_key_events([(0x10, True), (0x12, True), (0x5B, True), (0x5C, True)])
            time.sleep(0.015)
            # Chunk long input so OS input queue handles everything reliably
            for i in range(0, len(s), 64):
                chunk = s[i : i + 64]
                arr, sz = build_unicode_sendinput_batch(chunk)
                sent = user32.SendInput(len(arr), arr, sz)
                if sent != len(arr):
                    return False
                if i + 64 < len(s):
                    time.sleep(0.005)
            return True
        except Exception:
            return False
        finally:
            time.sleep(0.04)
            IS_PASTING = False


def paste_cleanly(text: str, mode: str = "auto"):
    """Inserts text via direct Unicode SendInput (when eligible) or preserved clipboard Ctrl+V."""
    global IS_PASTING, _PASTE_GEN
    if not text:
        return

    norm_mode = str(mode or "auto").strip().lower()
    # Default 'auto' uses atomic preserved-clipboard Ctrl+V so dictated text lands all at once
    # with zero character/chunk typing lag. Zero-clipboard SendInput Unicode stays opt-in.
    if norm_mode == "unicode":
        if type_unicode_text(text):
            return

    import pyperclip

    with _PASTE_LOCK:
        _PASTE_GEN += 1
        my_gen = _PASTE_GEN

        # Capture full multi-format clipboard snapshot first; fall back to plain text if unavailable
        clip_snap = _capture_clipboard_snapshot()
        prior_clip = ""
        if not clip_snap:
            try:
                prior_clip = pyperclip.paste()
            except Exception:
                pass

        IS_PASTING = True
        try:
            # 0. Atomically release any physically held modifier keys (Alt, Win, Shift)
            VK_SHIFT = 0x10
            VK_MENU = 0x12
            VK_LWIN = 0x5B
            VK_RWIN = 0x5C
            _dispatch_key_events([
                (VK_SHIFT, True),
                (VK_MENU, True),
                (VK_LWIN, True),
                (VK_RWIN, True),
            ])
            time.sleep(0.02)

            # 1. Set private clipboard (excluded from Win+V)
            if not set_private_clipboard(text):
                pyperclip.copy(text)

            time.sleep(0.03)

            # 2. Fire atomic Ctrl+V batch via SendInput
            VK_CONTROL = 0x11
            VK_V = 0x56
            _dispatch_key_events([
                (VK_CONTROL, False),
                (VK_V, False),
                (VK_V, True),
                (VK_CONTROL, True),
            ])

            # 3. Restore user's prior clipboard cleanly after target app finishes reading Ctrl+V
            restore_delay = 0.45 if len(text) > 500 else 0.30
            def _restore(expected_gen=my_gen, saved_snap=clip_snap, saved_clip=prior_clip, delay=restore_delay):
                time.sleep(delay)
                with _PASTE_LOCK:
                    if _PASTE_GEN != expected_gen:
                        return
                    try:
                        if saved_snap and _restore_clipboard_snapshot(saved_snap):
                            return
                        if saved_clip:
                            set_private_clipboard(saved_clip)
                        else:
                            opened = False
                            for _ in range(5):
                                if user32.OpenClipboard(0):
                                    opened = True
                                    break
                                time.sleep(0.01)
                            if opened:
                                try:
                                    user32.EmptyClipboard()
                                finally:
                                    user32.CloseClipboard()
                    except Exception:
                        pass

            threading.Thread(target=_restore, daemon=True).start()

        except Exception as e:
            print(f"[SystemContext] Paste error: {e}")
        finally:
            time.sleep(0.08)
            IS_PASTING = False


def adjust_text_for_cursor_context(text: str, system_ctx: dict = None, enabled: bool = True) -> str:
    """Applies cursor-aware spacing & mid-sentence case adjustments using pre_cursor_tail."""
    out = str(text or "")
    if not out or not enabled or not isinstance(system_ctx, dict):
        return out
    pre = str(system_ctx.get("pre_cursor_tail") or "")
    if not pre:
        return out

    # Lowercase leading ordinary starter word when inserting directly mid-sentence after comma/word (not sentence end)
    trimmed_end = pre.rstrip(" \t")
    has_trailing_space = len(pre) > len(trimmed_end)

    if trimmed_end and trimmed_end[-1] not in ".!?\n\r:\u0964":
        m = re.match(r"^([A-Z][a-z]{1,})\b", out)
        if m:
            first_word = m.group(1)
            # Only adjust standard starter words mid-sentence; keep acronyms ("API", "I") and weekdays capitalized
            if first_word not in ("I", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"):
                if trimmed_end[-1] in ",;" or re.search(r"[a-z]$", trimmed_end):
                    out = out[0].lower() + out[1:]

    # Prevent glued words when cursor immediately follows a word/comma/bracket with no space
    if not has_trailing_space and pre[-1] not in ' \t\r\n([{"\'/':
        if re.match(r'^[\w"\'\(]', out):
            out = " " + out

    return out


def undo_last_paste() -> bool:
    """Dispatches atomic Ctrl+Z via Win32 SendInput to undo the last pasted dictation."""
    global IS_PASTING
    with _PASTE_LOCK:
        IS_PASTING = True
        try:
            VK_SHIFT = 0x10
            VK_MENU = 0x12
            VK_LWIN = 0x5B
            VK_RWIN = 0x5C
            VK_CONTROL = 0x11
            VK_Z = 0x5A
            _dispatch_key_events([
                (VK_SHIFT, True),
                (VK_MENU, True),
                (VK_LWIN, True),
                (VK_RWIN, True),
            ])
            time.sleep(0.02)
            _dispatch_key_events([
                (VK_CONTROL, False),
                (VK_Z, False),
                (VK_Z, True),
                (VK_CONTROL, True),
            ])
            return True
        except Exception:
            return False
        finally:
            time.sleep(0.06)
            IS_PASTING = False
