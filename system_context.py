"""
AntigravityFlow - Active System Context & Non-Polluting Input Injection
======================================================================
Extracts rich foreground application metadata, mouse cursor target, focused control,
and entire in-memory text field contents (via UI Automation) without clipboard snooping.
Provides private text injection that never pollutes Windows Clipboard History (Win+V).
"""

import ctypes
from ctypes import wintypes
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

user32.SetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]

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


def get_active_system_context(
    include_window: bool = True,
    include_cursor: bool = True,
    include_focused: bool = True,
    include_field: bool = True,
    max_field_words: int = 500
) -> dict:
    """Extracts foreground application, active window, mouse cursor coordinates/target,
    currently focused control, and the trailing text field contents (in-memory via UIA)
    without copy-pasting or notifying the user, respecting user-configured limits.
    """
    ctx = {
        "app_name": "Desktop",
        "window_title": "",
        "cursor_pos": (0, 0),
        "cursor_element": "",
        "focused_element": "",
        "field_content": "",
        "is_editable": False
    }

    com_inited = False
    try:
        hr = ctypes.windll.ole32.CoInitialize(None)
        com_inited = (hr in (0, 1))  # S_OK or S_FALSE (already initialized on this thread)
    except Exception:
        pass

    try:
        # 1. Foreground Application & Window Title (Pure Win32, zero COM dependency)
        if include_window:
            try:
                hwnd = user32.GetForegroundWindow()
                if hwnd:
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buff = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buff, length + 1)
                        ctx["window_title"] = buff.value
                    pid = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    if pid.value:
                        ctx["app_name"] = psutil.Process(pid.value).name()
            except Exception:
                pass

        # 2. Mouse Cursor Position & Target Element Under Cursor
        if include_cursor:
            try:
                # Fast native Win32 GetCursorPos
                pt = wintypes.POINT()
                if user32.GetCursorPos(ctypes.byref(pt)):
                    cx, cy = pt.x, pt.y
                    ctx["cursor_pos"] = (cx, cy)
                    try:
                        c_ctrl = auto.ControlFromPoint(cx, cy)
                        if c_ctrl:
                            ctx["cursor_element"] = f"{c_ctrl.ControlTypeName} ('{c_ctrl.Name or 'Unlabeled'}')"
                            if any(t in c_ctrl.ControlTypeName for t in ["Edit", "Document", "RichEdit", "ComboBox"]):
                                ctx["is_editable"] = True
                    except Exception:
                        pass
            except Exception:
                pass

        # 3. Focused UI Element & Trailing Text Box Content Extraction (in-memory via UIA)
        if include_focused or include_field:
            try:
                f_ctrl = auto.GetFocusedControl()
                if f_ctrl:
                    type_name = f_ctrl.ControlTypeName or "Control"
                    name_label = f_ctrl.Name or ""
                    auto_id = f_ctrl.AutomationId or ""
                    if include_focused:
                        ctx["focused_element"] = f"{type_name} (Name: '{name_label}', Id: '{auto_id}')"

                    if any(t in type_name for t in ["Edit", "Document", "RichEdit", "ComboBox"]):
                        ctx["is_editable"] = True

                    if include_field:
                        extracted = ""

                        # Pattern A: ValuePattern (Standard text boxes, search fields, address bars)
                        try:
                            vp = f_ctrl.GetPattern(auto.PatternId.ValuePattern)
                            if vp:
                                val = auto.ValuePattern(vp).Value
                                if val and val.strip():
                                    extracted = val.strip()
                        except Exception:
                            pass

                        # Pattern B: TextPattern (Rich text editors, VS Code, Word, document controls)
                        if not extracted:
                            try:
                                tp = f_ctrl.GetPattern(auto.PatternId.TextPattern)
                                if tp:
                                    val = auto.TextPattern(tp).DocumentRange.GetText(-1)
                                    if val and val.strip():
                                        extracted = val.strip()
                            except Exception:
                                pass

                        # Pattern C: LegacyIAccessiblePattern (Older Win32 / custom controls)
                        if not extracted:
                            try:
                                lp = f_ctrl.GetPattern(auto.PatternId.LegacyIAccessiblePattern)
                                if lp:
                                    val = auto.LegacyIAccessiblePattern(lp).Value
                                    if val and val.strip():
                                        extracted = val.strip()
                            except Exception:
                                pass

                        # Pattern D: Win32 Edit Handle direct WM_GETTEXT
                        if not extracted and f_ctrl.NativeWindowHandle:
                            try:
                                val = auto.GetEditText(f_ctrl.NativeWindowHandle)
                                if val and val.strip():
                                    extracted = val.strip()
                            except Exception:
                                pass

                        if extracted:
                            ctx["is_editable"] = True
                            words = extracted.split()
                            limit = max(50, min(2000, max_field_words))
                            if len(words) > limit:
                                ctx["field_content"] = " ".join(words[-limit:])
                            else:
                                ctx["field_content"] = extracted
            except Exception:
                pass

    finally:
        if com_inited:
            try:
                ctypes.windll.ole32.CoUninitialize()
            except Exception:
                pass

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
            return False
        ctypes.memmove(ptr, encoded, len(encoded))
        kernel32.GlobalUnlock(h_mem)
        user32.SetClipboardData(CF_UNICODETEXT, h_mem)

        # 2. Exclude from monitor processing (Win+V filter)
        if CF_EXCLUDE_CLIPBOARD:
            h_ex = kernel32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, 4)
            if h_ex:
                user32.SetClipboardData(CF_EXCLUDE_CLIPBOARD, h_ex)

        # 3. CanIncludeInClipboardHistory = 0 (Explicitly disables Win+V recording)
        if CF_CAN_INCLUDE_HISTORY:
            h_hist = kernel32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, 4)
            if h_hist:
                ptr_hist = kernel32.GlobalLock(h_hist)
                if ptr_hist:
                    ctypes.memset(ptr_hist, 0, 4)
                    kernel32.GlobalUnlock(h_hist)
                user32.SetClipboardData(CF_CAN_INCLUDE_HISTORY, h_hist)

        # 4. CanUploadToCloudClipboard = 0
        if CF_CAN_UPLOAD_CLOUD:
            h_cloud = kernel32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, 4)
            if h_cloud:
                ptr_cloud = kernel32.GlobalLock(h_cloud)
                if ptr_cloud:
                    ctypes.memset(ptr_cloud, 0, 4)
                    kernel32.GlobalUnlock(h_cloud)
                user32.SetClipboardData(CF_CAN_UPLOAD_CLOUD, h_cloud)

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


def paste_cleanly(text: str):
    """Puts text on clipboard tagged with Win+V exclusion flags, sends atomic Ctrl+V via SendInput,
    and restores user's prior clipboard without polluting Win+V history or triggering hotkey hooks.
    """
    global IS_PASTING, _PASTE_GEN
    if not text:
        return

    import pyperclip

    with _PASTE_LOCK:
        _PASTE_GEN += 1
        my_gen = _PASTE_GEN

        # Capture prior user clipboard
        prior_clip = ""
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

            # 3. Restore user's prior clipboard content cleanly after target app reads it
            def _restore(expected_gen=my_gen, saved_clip=prior_clip):
                time.sleep(0.24)
                with _PASTE_LOCK:
                    if _PASTE_GEN != expected_gen:
                        return
                    try:
                        if saved_clip:
                            set_private_clipboard(saved_clip)
                        else:
                            if user32.OpenClipboard(0):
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
