"""
AntigravityFlow - Per-Monitor DPI-Aware Windows Desktop GUI Controller
======================================================================
Provides live desktop inspection and GUI automation (mouse click/move/drag/scroll,
keyboard hotkeys/typing, window focus/listing, and UI Automation element lookup & clicking)
for LiveTalk and AntigravityFlow AI without external heavy binaries.
"""

from contextlib import contextmanager
from collections import deque
import ctypes
from ctypes import wintypes
import difflib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
import psutil

import system_context

user32 = ctypes.windll.user32 if os.name == "nt" else None
kernel32 = ctypes.windll.kernel32 if os.name == "nt" else None
shell32 = ctypes.windll.shell32 if os.name == "nt" else None
ole32 = ctypes.windll.ole32 if os.name == "nt" else None
try:
    dwmapi = ctypes.windll.dwmapi if os.name == "nt" else None
except Exception:
    dwmapi = None
_WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM) if os.name == "nt" else None


def _configure_win32_signatures():
    """Configures 64-bit-safe ctypes argtypes/restype so handles and HWNDs are never truncated to c_int."""
    if os.name != "nt":
        return
    if kernel32 is not None:
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.GetCurrentThreadId.argtypes = []
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    if user32 is not None:
        user32.GetForegroundWindow.argtypes = []
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.FindWindowW.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        user32.IsWindow.argtypes = [wintypes.HWND]
        user32.IsWindow.restype = wintypes.BOOL
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL
        if hasattr(user32, "IsHungAppWindow"):
            user32.IsHungAppWindow.argtypes = [wintypes.HWND]
            user32.IsHungAppWindow.restype = wintypes.BOOL
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        user32.BringWindowToTop.argtypes = [wintypes.HWND]
        user32.BringWindowToTop.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL
        if hasattr(user32, "SwitchToThisWindow"):
            user32.SwitchToThisWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
            user32.SwitchToThisWindow.restype = None
        user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        user32.AttachThreadInput.restype = wintypes.BOOL
        user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
        user32.AllowSetForegroundWindow.restype = wintypes.BOOL
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostMessageW.restype = wintypes.BOOL
        user32.SendMessageTimeoutW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            ctypes.c_void_p,
            wintypes.UINT,
            wintypes.UINT,
            ctypes.c_void_p,
        ]
        user32.SendMessageTimeoutW.restype = ctypes.c_size_t
        user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
        user32.SendInput.restype = wintypes.UINT
        user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        user32.SetCursorPos.restype = wintypes.BOOL
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.LockWorkStation.argtypes = []
        user32.LockWorkStation.restype = wintypes.BOOL
        if _WNDENUMPROC is not None:
            user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
            user32.EnumWindows.restype = wintypes.BOOL
        if hasattr(user32, "SetThreadDpiAwarenessContext"):
            user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    if shell32 is not None:
        shell32.ShellExecuteW.argtypes = [
            wintypes.HWND,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            ctypes.c_int,
        ]
        shell32.ShellExecuteW.restype = wintypes.HINSTANCE
    if dwmapi is not None:
        dwmapi.DwmGetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
    if ole32 is not None:
        ole32.PropVariantClear.argtypes = [ctypes.c_void_p]
        ole32.PropVariantClear.restype = ctypes.c_long


_configure_win32_signatures()

_SOM_STATE_LOCK = threading.Lock()
_SOM_LAST_MARKS = []
_UIA_CACHE_LOCK = threading.Lock()
_UIA_CACHE = {}  # (hwnd, scope_key) -> (ts_mono, result_dict)
_UIA_CACHE_TTL_SEC = 1.8
_UIA_MOD_LOCK = threading.Lock()
_UIA_MOD_CACHE = None


def invalidate_uia_cache(hwnd: int = 0):
    """Clears cached UIA element snapshots cleanly after input or focus mutations."""
    with _UIA_CACHE_LOCK:
        if hwnd:
            for k in [k for k in _UIA_CACHE if k[0] == int(hwnd)]:
                _UIA_CACHE.pop(k, None)
        else:
            _UIA_CACHE.clear()
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
_DETACHED_PROCESS = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
_CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
_CREATE_BREAKAWAY_FROM_JOB = 0x01000000

INPUT_MOUSE = 0
INPUT_KEYBOARD = system_context.INPUT_KEYBOARD

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

WHEEL_DELTA = 120
SW_RESTORE = 9
DWMWA_CLOAKED = 14
WM_CLOSE = 0x0010

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)

# Comprehensive VK lookup covering modifiers, navigation, function keys, and ASCII letters/digits
_VK_MAP = {
    "ctrl": 0x11,
    "control": 0x11,
    "lctrl": 0xA2,
    "rctrl": 0xA3,
    "alt": 0x12,
    "menu": 0x12,
    "lalt": 0xA4,
    "ralt": 0xA5,
    "shift": 0x10,
    "lshift": 0xA0,
    "rshift": 0xA1,
    "win": 0x5B,
    "windows": 0x5B,
    "lwin": 0x5B,
    "rwin": 0x5C,
    "super": 0x5B,
    "cmd": 0x5B,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "space": 0x20,
    "spacebar": 0x20,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "bs": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "insert": 0x2D,
    "ins": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pgup": 0x21,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "capslock": 0x14,
    "printscreen": 0x2C,
    "prtsc": 0x2C,
    "plus": 0xBB,
    "equal": 0xBB,
    "minus": 0xBD,
    "-": 0xBD,
    "comma": 0xBC,
    "period": 0xBE,
    "slash": 0xBF,
    "backslash": 0xDC,
    "volumemute": 0xAD,
    "volumedown": 0xAE,
    "volumeup": 0xAF,
    "playpause": 0xB3,
    "nexttrack": 0xB0,
    "prevtrack": 0xB1,
    "mediastop": 0xB2,
}
for _i in range(1, 25):
    _VK_MAP[f"f{_i}"] = 0x6F + _i
for _ch in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    _VK_MAP[_ch.lower()] = ord(_ch)

_INTERACTIVE_CONTROL_TYPES = {
    "ButtonControl": "Button",
    "EditControl": "Edit",
    "DocumentControl": "Document",
    "MenuItemControl": "MenuItem",
    "TabItemControl": "TabItem",
    "CheckBoxControl": "CheckBox",
    "RadioButtonControl": "RadioButton",
    "ComboBoxControl": "ComboBox",
    "ListItemControl": "ListItem",
    "TreeItemControl": "TreeItem",
    "HyperlinkControl": "Hyperlink",
    "SplitButtonControl": "SplitButton",
    "SliderControl": "Slider",
    "SwitchControl": "Switch",
    "DataItemControl": "DataItem",
}

_SEARCH_TEXT_CONTROL_TYPES = {
    **_INTERACTIVE_CONTROL_TYPES,
    "TextControl": "Text",
    "GroupControl": "Group",
    "ImageControl": "Image",
    "PaneControl": "Pane",
    "CustomControl": "Custom",
}

_UIA_INTERACTIVE_ID_MAP = {
    50000: "Button",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Hyperlink",
    50007: "ListItem",
    50011: "MenuItem",
    50013: "RadioButton",
    50015: "Slider",
    50019: "TabItem",
    50023: "TreeItem",
    50024: "DataItem",
    50030: "Document",
    50031: "SplitButton",
}
_UIA_FALLBACK_ID_MAP = {
    50020: "Text",
    50026: "Group",
}
_UIA_NAME_TO_ID = {v.lower(): k for k, v in {**_UIA_INTERACTIVE_ID_MAP, **_UIA_FALLBACK_ID_MAP}.items()}


def _get_uia_com_client():
    """Returns cached (UIAutomationCore module, CUIAutomation clsid) for zero-overhead C++ UIA queries."""
    global _UIA_MOD_CACHE
    with _UIA_MOD_LOCK:
        if _UIA_MOD_CACHE is None:
            import comtypes.client
            _UIA_MOD_CACHE = comtypes.client.GetModule("UIAutomationCore.dll")
        return _UIA_MOD_CACHE


@contextmanager
def _per_monitor_dpi_context():
    prev_ctx = None
    if os.name == "nt" and user32 is not None:
        try:
            user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            prev_ctx = user32.SetThreadDpiAwarenessContext(_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
        except Exception:
            prev_ctx = None
    try:
        yield
    finally:
        if os.name == "nt" and user32 is not None and prev_ctx is not None:
            try:
                user32.SetThreadDpiAwarenessContext(prev_ctx)
            except Exception:
                pass


def get_screen_metrics() -> dict:
    """Returns Per-Monitor DPI-aware primary & virtual desktop dimensions plus foreground app."""
    w, h = 1920, 1080
    vx, vy, vw, vh = 0, 0, 1920, 1080
    if os.name == "nt" and user32 is not None:
        with _per_monitor_dpi_context():
            try:
                w = max(1, int(user32.GetSystemMetrics(0) or 1920))
                h = max(1, int(user32.GetSystemMetrics(1) or 1080))
                vx = int(user32.GetSystemMetrics(76) or 0)
                vy = int(user32.GetSystemMetrics(77) or 0)
                vw = max(1, int(user32.GetSystemMetrics(78) or w))
                vh = max(1, int(user32.GetSystemMetrics(79) or h))
            except Exception:
                pass
    app_name, win_title = system_context.get_fast_foreground_app_info()
    return {
        "width": w,
        "height": h,
        "virtual_left": vx,
        "virtual_top": vy,
        "virtual_width": vw,
        "virtual_height": vh,
        "active_app": app_name,
        "active_window_title": win_title,
    }


def resolve_coordinates(
    x: float,
    y: float,
    coord_space: str = "normalized_1000",
    screen_w: int = None,
    screen_h: int = None,
) -> tuple:
    """Maps normalized_1000 (0..1000), normalized_1 (0..1), or pixels to clamped primary-monitor pixels."""
    if screen_w is None or screen_h is None:
        metrics = get_screen_metrics()
        screen_w = metrics["width"]
        screen_h = metrics["height"]
    sw = max(1, int(screen_w))
    sh = max(1, int(screen_h))
    space = str(coord_space or "normalized_1000").strip().lower()
    fx = float(x)
    fy = float(y)

    if space in ("normalized_1000", "norm1000", "1000", "normalized", "norm"):
        nx = max(0.0, min(1000.0, fx))
        ny = max(0.0, min(1000.0, fy))
        px = int(round((nx / 1000.0) * (sw - 1)))
        py = int(round((ny / 1000.0) * (sh - 1)))
    elif space in ("normalized_1", "norm1", "unit", "ratio"):
        rx = max(0.0, min(1.0, fx))
        ry = max(0.0, min(1.0, fy))
        px = int(round(rx * (sw - 1)))
        py = int(round(ry * (sh - 1)))
    else:
        px = max(0, min(sw - 1, int(round(fx))))
        py = max(0, min(sh - 1, int(round(fy))))

    abs_x = max(0, min(65535, int((px * 65536.0 + sw // 2) / sw)))
    abs_y = max(0, min(65535, int((py * 65536.0 + sh // 2) / sh)))
    return px, py, {
        "pixel_x": px,
        "pixel_y": py,
        "abs_x": abs_x,
        "abs_y": abs_y,
        "screen_w": sw,
        "screen_h": sh,
        "norm_x": round((px / max(1, sw - 1)) * 1000.0, 1),
        "norm_y": round((py / max(1, sh - 1)) * 1000.0, 1),
    }


def _make_mouse_input(dx: int, dy: int, dw_flags: int, mouse_data: int = 0) -> system_context._INPUT:
    item = system_context._INPUT()
    item.type = INPUT_MOUSE
    item.union.mi = system_context._MOUSEINPUT(
        dx=int(dx),
        dy=int(dy),
        mouseData=wintypes.DWORD(int(mouse_data) & 0xFFFFFFFF),
        dwFlags=int(dw_flags),
        time=0,
        dwExtraInfo=system_context.SYNTHETIC_KEY_EXTRA_INFO,
    )
    return item


def build_mouse_click_inputs(
    abs_x: int,
    abs_y: int,
    button: str = "left",
    clicks: int = 1,
) -> list:
    """Builds Win32 SendInput mouse structures for move + N clicks."""
    btn = str(button or "left").strip().lower()
    if btn == "right":
        down_flag, up_flag = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    elif btn == "middle":
        down_flag, up_flag = MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP
    else:
        down_flag, up_flag = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP

    events = [_make_mouse_input(abs_x, abs_y, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE)]
    count = max(1, min(3, int(clicks or 1)))
    for _ in range(count):
        events.append(_make_mouse_input(abs_x, abs_y, down_flag | MOUSEEVENTF_ABSOLUTE))
        events.append(_make_mouse_input(abs_x, abs_y, up_flag | MOUSEEVENTF_ABSOLUTE))
    return events


def _send_input_items(items: list) -> bool:
    if os.name != "nt" or user32 is None or not items:
        return False
    arr = (system_context._INPUT * len(items))(*items)
    sent = user32.SendInput(len(arr), arr, ctypes.sizeof(system_context._INPUT))
    return sent == len(arr)


def _foreground_dict() -> dict:
    try:
        app_name, win_title = system_context.get_fast_foreground_app_info()
    except Exception:
        app_name, win_title = "", ""
    return {"app": str(app_name or ""), "title": str(win_title or "")}


def _is_hung_window(hwnd: int) -> bool:
    if os.name != "nt" or user32 is None or not hwnd:
        return False
    try:
        if hasattr(user32, "IsHungAppWindow"):
            return bool(user32.IsHungAppWindow(int(hwnd)))
    except Exception:
        pass
    return False


def _is_antigravityflow_window(app_name: str = "", win_title: str = "") -> bool:
    app_l = str(app_name or "").strip().lower()
    tit_l = str(win_title or "").strip().lower()
    if app_l in ("antigravityflow", "antigravityflow.exe", "antigravityflowdaemon", "antigravityflowdaemon.exe"):
        return True
    if app_l and app_l not in ("electron", "electron.exe", "python", "python.exe", "pythonw", "pythonw.exe"):
        return False
    return tit_l in (
        "antigravityflow",
        "antigravityflow live",
        "antigravityflow ai",
        "antigravityflow ai assistant",
        "antigravityflow artifact preview",
    ) or tit_l.startswith("antigravityflow ")


def _prepare_input_target(
    window_title: str = "",
    process_name: str = "",
    allow_self: bool = False,
    dry_run: bool = False,
) -> tuple[bool, dict]:
    """Ensures keyboard/paste actions go to the intended external app and NEVER blindly into AntigravityFlow itself."""
    tq = str(window_title or "").strip()
    pq = str(process_name or "").strip()
    if tq or pq:
        if dry_run:
            return True, {"focused_target": {"title": tq, "process": pq}}
        fres = focus_window(title_query=tq, process_name=pq)
        if not fres.get("success"):
            return False, {
                "success": False,
                "error": fres.get("error") or f"Could not focus target window '{tq or pq}' before input.",
                "foreground": _foreground_dict(),
            }
        fg = _foreground_dict()
        if not allow_self and _is_antigravityflow_window(fg["app"], fg["title"]):
            time.sleep(0.025)
            focus_window(title_query=tq, process_name=pq)
            fg = _foreground_dict()
            if _is_antigravityflow_window(fg["app"], fg["title"]):
                return False, {
                    "success": False,
                    "error": "Target focus remained on AntigravityFlow instead of the external app.",
                    "foreground": fg,
                }
        return True, {"foreground": fg}

    if dry_run:
        return True, {}

    fg = _foreground_dict()
    if not allow_self and _is_antigravityflow_window(fg["app"], fg["title"]):
        # Automatically focus the topmost visible non-self external window in OS Z-order
        try:
            ext_wins = [
                w for w in ((list_open_windows(max_windows=30) or {}).get("windows") or [])
                if not w.get("is_minimized") and not _is_antigravityflow_window(w.get("process"), w.get("title"))
            ]
            if ext_wins:
                focus_window(hwnd=int(ext_wins[0]["hwnd"]))
                time.sleep(0.015)
                fg = _foreground_dict()
        except Exception:
            pass
        if _is_antigravityflow_window(fg["app"], fg["title"]):
            return False, {
                "success": False,
                "error": f"Active foreground window remained on AntigravityFlow ('{fg['title'] or fg['app']}') with no focusable external window.",
                "foreground": fg,
            }
    return True, {"foreground": fg}


def click_screen(
    x: float,
    y: float,
    button: str = "left",
    clicks: int = 1,
    coord_space: str = "normalized_1000",
    dry_run: bool = False,
) -> dict:
    """Clicks at the specified primary-screen coordinates using Per-Monitor DPI accuracy."""
    try:
        px, py, meta = resolve_coordinates(x, y, coord_space=coord_space)
        btn = str(button or "left").strip().lower()
        count = max(1, min(3, int(clicks or 1)))
        events = build_mouse_click_inputs(meta["abs_x"], meta["abs_y"], button=btn, clicks=count)
        if not dry_run:
            if os.name != "nt" or user32 is None:
                return {"success": False, "error": "Windows desktop required"}
            invalidate_uia_cache()
            with _per_monitor_dpi_context():
                try:
                    user32.SetCursorPos(px, py)
                    time.sleep(0.002)
                except Exception:
                    pass
                ok = _send_input_items(events)
            if not ok:
                return {"success": False, "error": "Win32 SendInput mouse click failed", **meta}
            time.sleep(0.006)
        out = {
            "success": True,
            "action": "click_screen",
            "button": btn,
            "clicks": count,
            "event_count": len(events),
            **meta,
        }
        if not dry_run:
            out["foreground_after"] = _foreground_dict()
        return out
    except Exception as e:
        return {"success": False, "error": str(e)}


def move_mouse(
    x: float,
    y: float,
    coord_space: str = "normalized_1000",
    dry_run: bool = False,
) -> dict:
    """Moves the cursor smoothly to the target primary-screen location."""
    try:
        px, py, meta = resolve_coordinates(x, y, coord_space=coord_space)
        events = [_make_mouse_input(meta["abs_x"], meta["abs_y"], MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE)]
        if not dry_run:
            if os.name != "nt" or user32 is None:
                return {"success": False, "error": "Windows desktop required"}
            with _per_monitor_dpi_context():
                user32.SetCursorPos(px, py)
                _send_input_items(events)
        return {"success": True, "action": "move_mouse", **meta}
    except Exception as e:
        return {"success": False, "error": str(e)}


def drag_mouse(
    start_x: float,
    start_y: float,
    end_x: float,
    end_y: float,
    button: str = "left",
    duration_ms: int = 240,
    coord_space: str = "normalized_1000",
    hold_ms: int = 0,
    dry_run: bool = False,
) -> dict:
    """Presses mouse button at start, smoothly interpolates to end, optionally holds, and releases."""
    try:
        sx, sy, smeta = resolve_coordinates(start_x, start_y, coord_space=coord_space)
        ex, ey, emeta = resolve_coordinates(end_x, end_y, coord_space=coord_space)
        btn = str(button or "left").strip().lower()
        down_flag = MOUSEEVENTF_RIGHTDOWN if btn == "right" else MOUSEEVENTF_LEFTDOWN
        up_flag = MOUSEEVENTF_RIGHTUP if btn == "right" else MOUSEEVENTF_LEFTUP

        if not dry_run:
            if os.name != "nt" or user32 is None:
                return {"success": False, "error": "Windows desktop required"}
            steps = max(4, min(30, int((duration_ms or 240) // 16)))
            sleep_step = max(0.008, min(0.04, (duration_ms or 240) / 1000.0 / steps))
            with _per_monitor_dpi_context():
                user32.SetCursorPos(sx, sy)
                _send_input_items([
                    _make_mouse_input(smeta["abs_x"], smeta["abs_y"], MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE),
                    _make_mouse_input(smeta["abs_x"], smeta["abs_y"], down_flag | MOUSEEVENTF_ABSOLUTE),
                ])
                if hold_ms and hold_ms > 0:
                    time.sleep(min(0.4, float(hold_ms) / 2000.0))
                for step in range(1, steps + 1):
                    t = step / float(steps)
                    cx = int(round(sx + (ex - sx) * t))
                    cy = int(round(sy + (ey - sy) * t))
                    user32.SetCursorPos(cx, cy)
                    _, _, cmeta = resolve_coordinates(cx, cy, coord_space="pixels", screen_w=smeta["screen_w"], screen_h=smeta["screen_h"])
                    _send_input_items([
                        _make_mouse_input(cmeta["abs_x"], cmeta["abs_y"], MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE)
                    ])
                    time.sleep(sleep_step)
                if hold_ms and hold_ms > 0:
                    time.sleep(min(0.6, float(hold_ms) / 1000.0))
                _send_input_items([
                    _make_mouse_input(emeta["abs_x"], emeta["abs_y"], up_flag | MOUSEEVENTF_ABSOLUTE)
                ])

        return {
            "success": True,
            "action": "drag_mouse",
            "button": btn,
            "from_pixel": [sx, sy],
            "to_pixel": [ex, ey],
            "from_norm": [smeta["norm_x"], smeta["norm_y"]],
            "to_norm": [emeta["norm_x"], emeta["norm_y"]],
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def scroll_screen(
    delta_y: int = -3,
    delta_x: int = 0,
    x: float = None,
    y: float = None,
    coord_space: str = "normalized_1000",
    dry_run: bool = False,
) -> dict:
    """Scrolls vertically (delta_y in notches: negative scrolls down, positive up) and/or horizontally."""
    try:
        moved = None
        if x is not None and y is not None:
            px, py, moved = resolve_coordinates(x, y, coord_space=coord_space)
            if not dry_run and os.name == "nt" and user32 is not None:
                with _per_monitor_dpi_context():
                    user32.SetCursorPos(px, py)
                    time.sleep(0.015)

        events = []
        dy_val = int(delta_y or 0)
        dx_val = int(delta_x or 0)
        if dy_val != 0:
            # Allow notch counts (e.g. -5..+5) or raw wheel deltas (e.g. -600)
            wheel_y = dy_val * WHEEL_DELTA if abs(dy_val) <= 30 else dy_val
            events.append(_make_mouse_input(0, 0, MOUSEEVENTF_WHEEL, mouse_data=wheel_y))
        if dx_val != 0:
            wheel_x = dx_val * WHEEL_DELTA if abs(dx_val) <= 30 else dx_val
            events.append(_make_mouse_input(0, 0, MOUSEEVENTF_HWHEEL, mouse_data=wheel_x))

        if not events:
            return {"success": False, "error": "delta_y or delta_x must be non-zero"}
        if not dry_run:
            if not _send_input_items(events):
                return {"success": False, "error": "Win32 SendInput scroll failed"}
        return {
            "success": True,
            "action": "scroll_screen",
            "delta_y": dy_val,
            "delta_x": dx_val,
            "at": moved,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def _get_process_name_for_pid(pid: int) -> str:
    if not pid:
        return ""
    try:
        if os.name == "nt" and kernel32 is not None:
            hproc = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if hproc:
                try:
                    buf = ctypes.create_unicode_buffer(520)
                    sz = wintypes.DWORD(520)
                    if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(sz)) and buf.value:
                        return os.path.basename(buf.value)
                finally:
                    kernel32.CloseHandle(hproc)
    except Exception:
        pass
    try:
        return psutil.Process(pid).name()
    except Exception:
        return ""


def _is_window_cloaked(hwnd: int) -> bool:
    if dwmapi is None:
        return False
    try:
        cloaked = wintypes.DWORD(0)
        hr = dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        return hr == 0 and bool(cloaked.value)
    except Exception:
        return False


_SHELL_WINDOW_DEFS = (
    ("Shell_TrayWnd", "Taskbar", "explorer.exe", ("taskbar", "system tray", "tray", "notification area", "start bar", "shell_traywnd")),
    ("Shell_SecondaryTrayWnd", "Secondary Taskbar", "explorer.exe", ("secondary taskbar",)),
    ("ControlCenterWindow", "Quick Settings", "ShellHost.exe", ("quick settings", "control center", "action center", "controlcenterwindow")),
    ("TopLevelWindowForOverflowXamlIsland", "System tray overflow", "explorer.exe", ("tray overflow", "hidden icons", "overflow")),
)


def _get_shell_tray_windows() -> list:
    """Returns visible Windows shell surfaces (Taskbar, Quick Settings, Tray Overflow) that have empty/special Win32 titles."""
    if os.name != "nt" or user32 is None:
        return []
    out = []
    fg_hwnd = user32.GetForegroundWindow()
    for cls_name, default_title, default_proc, aliases in _SHELL_WINDOW_DEFS:
        try:
            hwnd = int(user32.FindWindowW(cls_name, None) or 0)
        except Exception:
            hwnd = 0
        if not hwnd or not user32.IsWindowVisible(hwnd):
            continue
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        if int(rect.right - rect.left) <= 0 or int(rect.bottom - rect.top) <= 0:
            continue
        tlen = user32.GetWindowTextLengthW(hwnd)
        title = default_title
        if tlen > 0:
            buf = ctypes.create_unicode_buffer(tlen + 1)
            user32.GetWindowTextW(hwnd, buf, tlen + 1)
            if (buf.value or "").strip():
                title = buf.value.strip()
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc = _get_process_name_for_pid(int(pid.value or 0)) or default_proc
        out.append({
            "hwnd": hwnd,
            "title": title[:160],
            "process": proc,
            "pid": int(pid.value or 0),
            "rect": [int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)],
            "is_minimized": False,
            "is_foreground": int(hwnd) == int(fg_hwnd or 0),
            "is_shell": True,
            "shell_aliases": aliases,
        })
    return out


_APP_PROCESS_HINTS = {
    "brave": ("brave.exe",),
    "chrome": ("chrome.exe",),
    "google chrome": ("chrome.exe",),
    "edge": ("msedge.exe",),
    "microsoft edge": ("msedge.exe",),
    "firefox": ("firefox.exe",),
    "explorer": ("explorer.exe",),
    "file explorer": ("explorer.exe",),
    "telegram": ("telegram.exe", "unigram.exe"),
    "whatsapp": ("whatsapp.exe", "applicationframehost.exe"),
    "notepad": ("notepad.exe",),
    "antigravity": ("antigravity.exe",),
    "vscode": ("code.exe",),
    "terminal": ("windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe"),
}


def _resolve_target_window_record(title_query: str = "", process_name: str = "", hwnd: int = 0) -> dict | None:
    """Shared scorer resolving open app windows AND Windows shell surfaces (avoiding DWM ghost windows)."""
    tq = (title_query or "").strip().lower()
    pq = (process_name or "").strip().lower()
    shell_wins = _get_shell_tray_windows()
    listed = list_open_windows(max_windows=60)
    app_wins = list(listed.get("windows") or [])
    seen_hwnds = {int(w.get("hwnd", 0)) for w in app_wins}
    all_wins = app_wins + [sw for sw in shell_wins if int(sw.get("hwnd", 0)) not in seen_hwnds]

    if hwnd:
        for w in all_wins:
            if int(w.get("hwnd", 0)) == int(hwnd):
                return w
    if not tq and not pq:
        return None

    # Exact or alias match against Taskbar / Quick Settings / Tray Overflow first
    if tq:
        for sw in shell_wins:
            aliases = sw.get("shell_aliases") or ()
            if any(al == tq or (len(tq) >= 4 and (al in tq or tq in al)) for al in aliases):
                return sw

    hinted_procs = _APP_PROCESS_HINTS.get(tq, ())
    best = None
    best_score = -999
    for w in all_wins:
        wt = (w.get("title") or "").lower()
        wp = (w.get("process") or "").lower()
        wp_base = wp[:-4] if wp.endswith(".exe") else wp
        is_ghost = bool(w.get("is_hung")) or (wp == "dwm.exe" and "not responding" in wt)
        score = 0
        if pq and pq in wp:
            score += 4 if wp.startswith(pq) else 2
        if tq:
            if tq in wt:
                score += 5 if wt == tq else 3
            elif not w.get("is_shell"):
                if hinted_procs and wp in hinted_procs and wt not in ("taskbar", "secondary taskbar", "system tray overflow"):
                    score += 4
                elif len(tq) >= 3 and wp_base and (tq == wp_base or tq in wp_base) and wt not in ("taskbar", "secondary taskbar", "system tray overflow"):
                    score += 3
        if score <= 0:
            continue
        if is_ghost:
            score -= 20
        if score > best_score:
            best_score = score
            best = w
    return best


def list_open_windows(max_windows: int = 80) -> dict:
    """Enumerates visible top-level non-cloaked Windows applications cleanly (plus Taskbar/Quick Settings)."""
    if os.name != "nt" or user32 is None:
        return {"success": False, "error": "Windows desktop required", "windows": []}
    results = []
    fg_hwnd = user32.GetForegroundWindow()
    limit = max(5, min(200, int(max_windows or 80)))

    with _per_monitor_dpi_context():
        def _enum_cb(hwnd, _lparam):
            if len(results) >= limit:
                return False
            if not user32.IsWindowVisible(hwnd) or _is_window_cloaked(hwnd):
                return True
            tlen = user32.GetWindowTextLengthW(hwnd)
            if tlen <= 0:
                return True
            buf = ctypes.create_unicode_buffer(tlen + 1)
            user32.GetWindowTextW(hwnd, buf, tlen + 1)
            title = (buf.value or "").strip()
            if not title or title in ("Program Manager", "Windows Input Experience"):
                return True
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            rw = int(rect.right - rect.left)
            rh = int(rect.bottom - rect.top)
            if rw <= 0 or rh <= 0:
                return True
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            proc = _get_process_name_for_pid(int(pid.value or 0))
            results.append({
                "hwnd": int(hwnd),
                "title": title[:160],
                "process": proc,
                "pid": int(pid.value or 0),
                "rect": [int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)],
                "is_minimized": bool(user32.IsIconic(hwnd)),
                "is_foreground": int(hwnd) == int(fg_hwnd or 0),
                "is_hung": bool(_is_hung_window(hwnd) or (proc.lower() == "dwm.exe" and "(not responding)" in title.lower())),
            })
            return True

        user32.EnumWindows(_WNDENUMPROC(_enum_cb), 0)

    seen_hw = {int(w.get("hwnd", 0)) for w in results}
    for sw in _get_shell_tray_windows():
        if int(sw.get("hwnd", 0)) not in seen_hw and len(results) < limit:
            results.append({
                "hwnd": sw["hwnd"],
                "title": sw["title"],
                "process": sw["process"],
                "pid": sw["pid"],
                "rect": sw["rect"],
                "is_minimized": False,
                "is_foreground": sw["is_foreground"],
            })

    return {"success": True, "count": len(results), "windows": results}


def focus_window(title_query: str = "", process_name: str = "", hwnd: int = 0) -> dict:
    """Finds and focuses an open application window reliably (fast-pathing already-foreground windows)."""
    if os.name != "nt" or user32 is None:
        return {"success": False, "error": "Windows desktop required"}

    tq = (title_query or "").strip().lower()
    pq = (process_name or "").strip().lower()

    # Sub-millisecond fast path: avoid full EnumWindows + psutil scan when current foreground already matches
    try:
        fg_now = user32.GetForegroundWindow()
        if fg_now and not user32.IsIconic(fg_now):
            fg_info = _foreground_dict()
            fg_title = (fg_info.get("title") or "").lower()
            fg_app = (fg_info.get("app") or "").lower()
            hwnd_match = bool(hwnd and int(fg_now) == int(hwnd))
            title_ok = (not tq) or (tq in fg_title)
            proc_ok = (not pq) or (pq in fg_app)
            if hwnd_match or ((tq or pq) and title_ok and proc_ok):
                return {
                    "success": True,
                    "is_foreground": True,
                    "focused": {
                        "hwnd": int(fg_now),
                        "title": fg_info.get("title", ""),
                        "process": fg_info.get("app", ""),
                        "is_foreground": True,
                    },
                }
    except Exception:
        pass

    target_win = _resolve_target_window_record(title_query=tq, process_name=pq, hwnd=hwnd)

    if not target_win:
        return {"success": False, "error": f"No matching open window found for title='{title_query}' process='{process_name}'"}

    target_hwnd = int(target_win["hwnd"])
    try:
        GA_ROOTOWNER = 3
        with _per_monitor_dpi_context():
            try:
                user32.AllowSetForegroundWindow(0xFFFFFFFF)
            except Exception:
                pass
            if user32.IsIconic(target_hwnd):
                user32.ShowWindow(target_hwnd, SW_RESTORE)
                time.sleep(0.015)

            def _is_target_fg() -> bool:
                fg_now = user32.GetForegroundWindow()
                if not fg_now:
                    return False
                if int(fg_now) == target_hwnd:
                    return True
                try:
                    owner = user32.GetAncestor(fg_now, GA_ROOTOWNER)
                    if owner and int(owner) == target_hwnd:
                        return True
                except Exception:
                    pass
                # UWP apps (WhatsApp / Windows Camera) host CoreWindow child under ApplicationFrameWindow
                pid_fg = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(fg_now, ctypes.byref(pid_fg))
                if target_win.get("pid") and pid_fg.value == int(target_win["pid"]):
                    return True
                return False

            tgt_is_hung = bool(target_win.get("is_hung")) or _is_hung_window(target_hwnd) or ((target_win.get("process") or "").lower() == "dwm.exe")
            for attempt in range(2):
                if _is_target_fg():
                    break
                fg = user32.GetForegroundWindow()
                cur_tid = kernel32.GetCurrentThreadId() if kernel32 else 0
                fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
                tgt_tid = user32.GetWindowThreadProcessId(target_hwnd, None)
                fg_is_hung = _is_hung_window(fg) if fg else False
                attached_fg = False
                attached_tgt = False
                try:
                    if attempt > 0:
                        # Tap/release synthetic Alt key to satisfy Windows foreground lock
                        system_context._dispatch_key_events([(0x12, False), (0x12, True)])
                    if not fg_is_hung and fg_tid and cur_tid and fg_tid != cur_tid:
                        attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
                    if not tgt_is_hung and tgt_tid and cur_tid and tgt_tid != cur_tid:
                        attached_tgt = bool(user32.AttachThreadInput(cur_tid, tgt_tid, True))
                    user32.BringWindowToTop(target_hwnd)
                    user32.SetForegroundWindow(target_hwnd)
                    if not tgt_is_hung and not _is_target_fg() and hasattr(user32, "SwitchToThisWindow"):
                        user32.SwitchToThisWindow(target_hwnd, True)
                finally:
                    if attached_tgt:
                        user32.AttachThreadInput(cur_tid, tgt_tid, False)
                    if attached_fg:
                        user32.AttachThreadInput(cur_tid, fg_tid, False)
                if not _is_target_fg():
                    time.sleep(0.012)

            is_fg = _is_target_fg()
        invalidate_uia_cache(target_hwnd)
        target_out = dict(target_win)
        target_out["is_foreground"] = bool(is_fg)
        return {"success": True, "is_foreground": bool(is_fg), "focused": target_out}
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_ui_elements(
    max_elements: int = 150,
    window_title_filter: str = "",
    timeout_sec: float = 1.8,
    include_text: bool = False,
    collect_fallback_text: bool = False,
    control_type_filter: str = "",
) -> dict:
    """Inspects UIA controls via single-shot native C++ IUIAutomation FindAllBuildCache (with RAM cache & BFS fallback)."""
    if os.name != "nt":
        return {"success": False, "error": "Windows desktop required", "elements": []}

    limit = max(5, min(300, int(max_elements or 150)))
    budget = max(0.35, float(timeout_sec or 1.8))
    w_filter = (window_title_filter or "").strip().lower()
    ct_filter = (control_type_filter or "").strip().lower()
    need_fb = bool(collect_fallback_text and not include_text)
    metrics = get_screen_metrics()
    sw, sh = metrics["width"], metrics["height"]

    # Resolve target HWND in <2ms via Win32 (supporting both app windows and Taskbar/Quick Settings shell surfaces)
    matched_hwnd = 0
    matched_title = ""
    if w_filter:
        rec = _resolve_target_window_record(title_query=w_filter)
        if rec:
            matched_hwnd = int(rec.get("hwnd") or 0)
            matched_title = str(rec.get("title") or "")
    elif user32 is not None:
        matched_hwnd = int(user32.GetForegroundWindow() or 0)

    scope_key = f"{int(bool(include_text))}:{int(bool(need_fb))}:{ct_filter}"
    if matched_hwnd:
        with _UIA_CACHE_LOCK:
            cached = _UIA_CACHE.get((matched_hwnd, scope_key))
            if not cached and not include_text and not need_fb:
                cached = _UIA_CACHE.get((matched_hwnd, f"0:1:{ct_filter}"))
            if cached and (time.monotonic() - cached[0]) <= _UIA_CACHE_TTL_SEC:
                snap = dict(cached[1])
                snap["cached"] = True
                return snap

    live_items = []
    live_fallback = []
    result_box = {"window": matched_title}
    type_map = _SEARCH_TEXT_CONTROL_TYPES if include_text else _INTERACTIVE_CONTROL_TYPES
    max_depth = 15 if (include_text or need_fb) else 12
    max_visited = 2200 if (include_text or need_fb) else 1600

    def _pack_entry(name: str, ctype_short: str, auto_id: str, left: float, top: float, right: float, bottom: float) -> dict | None:
        w = right - left
        h = bottom - top
        if w <= 3 or h <= 3:
            return None
        cx = (left + right) / 2.0
        cy = (top + bottom) / 2.0
        if not (0 <= cx <= sw and 0 <= cy <= sh):
            return None
        l_px = max(0, min(sw, int(round(left))))
        t_px = max(0, min(sh, int(round(top))))
        r_px = max(l_px + 1, min(sw, int(round(right))))
        b_px = max(t_px + 1, min(sh, int(round(bottom))))
        return {
            "name": name[:100],
            "type": ctype_short,
            "automation_id": auto_id[:60],
            "center_norm": [round((cx / max(1, sw - 1)) * 1000.0, 1), round((cy / max(1, sh - 1)) * 1000.0, 1)],
            "center_px": [int(round(cx)), int(round(cy))],
            "rect_px": [l_px, t_px, r_px, b_px],
            "rect_norm": [
                round((l_px / max(1, sw - 1)) * 1000.0, 1),
                round((t_px / max(1, sh - 1)) * 1000.0, 1),
                round((r_px / max(1, sw - 1)) * 1000.0, 1),
                round((b_px / max(1, sh - 1)) * 1000.0, 1),
            ],
        }

    def _worker():
        target_hwnd = matched_hwnd
        # Two-phase C++ CUIAutomation8 FindAllBuildCache(TreeScope_Children):
        # Phase A walks browser chrome / native UI without waking heavy web DOM (~150-220ms);
        # Phase B inspects visible Document controls inside a strict COM TransactionTimeout so Chrome never freezes.
        try:
            import comtypes
            UIAutomationClient = _get_uia_com_client()
            comtypes.CoInitialize()
            try:
                with _per_monitor_dpi_context():
                    try:
                        uia = comtypes.CoCreateInstance(UIAutomationClient.CUIAutomation8._reg_clsid_, interface=UIAutomationClient.IUIAutomation)
                        try:
                            uia2 = uia.QueryInterface(UIAutomationClient.IUIAutomation2)
                            uia2.TransactionTimeout = 500
                            uia2.ConnectionTimeout = 350
                        except Exception:
                            pass
                    except Exception:
                        uia = comtypes.CoCreateInstance(UIAutomationClient.CUIAutomation._reg_clsid_, interface=UIAutomationClient.IUIAutomation)

                    root_el = None
                    if target_hwnd and not _is_hung_window(target_hwnd):
                        try:
                            root_el = uia.ElementFromHandle(target_hwnd)
                        except Exception:
                            root_el = None
                    if root_el is None and w_filter:
                        desktop_el = uia.GetRootElement()
                        ch_arr = desktop_el.FindAll(UIAutomationClient.TreeScope_Children, uia.CreateTrueCondition())
                        for ci in range(ch_arr.Length if ch_arr else 0):
                            cand = ch_arr.GetElement(ci)
                            if w_filter in (cand.CurrentName or "").lower():
                                root_el = cand
                                break
                    if root_el is None:
                        root_el = uia.GetFocusedElement()
                    if root_el is not None:
                        result_box["window"] = (getattr(root_el, "CurrentName", "") or matched_title)[:140]
                        cr = uia.CreateCacheRequest()
                        for pid in (30003, 30005, 30011, 30001, 30022):  # ControlType, Name, AutomationId, BoundingRectangle, IsOffscreen
                            cr.AddProperty(pid)
                        cond_true = uia.CreateTrueCondition()
                        t_start_cpp = time.monotonic()
                        chrome_deadline = t_start_cpp + min(0.65, max(0.30, budget * 0.50))
                        doc_deadline = t_start_cpp + max(0.35, budget * 0.85)
                        chrome_only = ct_filter in ("tabitem", "menubar", "toolbar", "titlebar")

                        q_chrome = deque([(root_el, 0)])
                        q_docs = deque()
                        visited_a = 0
                        hit_chrome_cap = False
                        while q_chrome and len(live_items) < limit and visited_a < 380:
                            if time.monotonic() >= chrome_deadline:
                                hit_chrome_cap = True
                                break
                            el, depth = q_chrome.popleft()
                            visited_a += 1
                            if depth > 10:
                                continue
                            try:
                                arr = el.FindAllBuildCache(UIAutomationClient.TreeScope_Children, cond_true, cr)
                            except Exception:
                                continue
                            n = arr.Length if arr else 0
                            for idx in range(n):
                                it = arr.GetElement(idx)
                                off = bool(it.CachedIsOffscreen)
                                if off:
                                    continue
                                ctid = int(it.CachedControlType or 0)
                                nm = (it.CachedName or "").strip()
                                if ctid == 50030:
                                    q_docs.append((it, depth))
                                    continue
                                aid = (it.CachedAutomationId or "").strip()
                                if nm or aid:
                                    st = _UIA_INTERACTIVE_ID_MAP.get(ctid)
                                    fb_st = None if st else _UIA_FALLBACK_ID_MAP.get(ctid)
                                    if include_text and fb_st:
                                        st = fb_st
                                        fb_st = None
                                    if (st or (need_fb and fb_st)) and (not ct_filter or (st or fb_st or "").lower() == ct_filter):
                                        rect = it.CachedBoundingRectangle
                                        entry = _pack_entry(nm, st or fb_st, aid, rect.left, rect.top, rect.right, rect.bottom)
                                        if entry:
                                            if st and len(live_items) < limit:
                                                live_items.append(entry)
                                            elif need_fb and fb_st and len(live_fallback) < limit:
                                                live_fallback.append(entry)
                                q_chrome.append((it, depth + 1))

                        if not chrome_only and len(live_items) < limit:
                            visited_b = 0
                            while q_docs and len(live_items) < limit and visited_b < 280:
                                if time.monotonic() >= doc_deadline:
                                    break
                                el, depth = q_docs.popleft()
                                visited_b += 1
                                if depth > 16:
                                    continue
                                try:
                                    arr = el.FindAllBuildCache(UIAutomationClient.TreeScope_Children, cond_true, cr)
                                except Exception:
                                    continue
                                n = arr.Length if arr else 0
                                for idx in range(n):
                                    it = arr.GetElement(idx)
                                    if bool(it.CachedIsOffscreen):
                                        continue
                                    ctid = int(it.CachedControlType or 0)
                                    nm = (it.CachedName or "").strip()
                                    aid = (it.CachedAutomationId or "").strip()
                                    if nm or aid:
                                        st = _UIA_INTERACTIVE_ID_MAP.get(ctid)
                                        fb_st = None if st else _UIA_FALLBACK_ID_MAP.get(ctid)
                                        if include_text and fb_st:
                                            st = fb_st
                                            fb_st = None
                                        if (st or (need_fb and fb_st)) and (not ct_filter or (st or fb_st or "").lower() == ct_filter):
                                            rect = it.CachedBoundingRectangle
                                            entry = _pack_entry(nm, st or fb_st, aid, rect.left, rect.top, rect.right, rect.bottom)
                                            if entry:
                                                if st and len(live_items) < limit:
                                                    live_items.append(entry)
                                                elif need_fb and fb_st and len(live_fallback) < limit:
                                                    live_fallback.append(entry)
                                    q_docs.append((it, depth + 1))

                        result_box["success"] = True
                        result_box["partial"] = bool(hit_chrome_cap and len(live_items) == 0)
                        result_box["elements"] = list(live_items)
                        if need_fb:
                            result_box["fallback_elements"] = list(live_fallback)
                        return
            finally:
                comtypes.CoUninitialize()
        except Exception:
            pass

        # Fallback: Python UIA BFS traversal
        import uiautomation as auto
        t_start = time.monotonic()
        soft_deadline = t_start + max(0.25, budget * 0.88)
        items = live_items
        fallback_items = live_fallback
        target_name = ""
        partial = False
        try:
            with _per_monitor_dpi_context():
                with auto.UIAutomationInitializerInThread():
                    root = None
                    if target_hwnd:
                        try:
                            root = auto.ControlFromHandle(target_hwnd)
                        except Exception:
                            root = None
                    if root is None and w_filter:
                        desktop = auto.GetRootControl()
                        for child in desktop.GetChildren():
                            nm = (getattr(child, "Name", "") or "").lower()
                            if w_filter in nm:
                                root = child
                                break
                    if root is None:
                        root = auto.GetForegroundControl()
                    if root is None:
                        result_box["error"] = "No accessible UIA foreground window"
                        return
                    target_name = (getattr(root, "Name", "") or "")[:140]
                    result_box["window"] = target_name

                    queue = deque([(root, 0)])
                    visited = 0
                    while queue and len(items) < limit and visited < max_visited:
                        if visited > 25 and time.monotonic() >= soft_deadline:
                            partial = True
                            break
                        ctrl, depth = queue.popleft()
                        visited += 1
                        if depth > max_depth:
                            continue
                        ctype = getattr(ctrl, "ControlTypeName", "") or ""
                        name = (getattr(ctrl, "Name", "") or "").strip()
                        auto_id = (getattr(ctrl, "AutomationId", "") or "").strip()
                        rect = getattr(ctrl, "BoundingRectangle", None)
                        short_type = type_map.get(ctype)
                        fb_type = None if short_type else (_SEARCH_TEXT_CONTROL_TYPES.get(ctype) if need_fb else None)

                        if (short_type or fb_type) and rect and (name or auto_id):
                            entry = _pack_entry(name, short_type or fb_type, auto_id, rect.left, rect.top, rect.right, rect.bottom)
                            if entry:
                                if short_type:
                                    items.append(entry)
                                elif len(fallback_items) < limit:
                                    fallback_items.append(entry)
                        try:
                            children = ctrl.GetChildren() or []
                            for ch in children[:60]:
                                queue.append((ch, depth + 1))
                        except Exception:
                            pass
            result_box["success"] = True
            result_box["partial"] = partial
            result_box["elements"] = list(items)
            if need_fb:
                result_box["fallback_elements"] = list(fallback_items)
        except Exception as e:
            result_box["error"] = str(e)

    th = threading.Thread(target=_worker, daemon=True)
    th.start()
    th.join(timeout=budget)
    if not result_box.get("success") and (live_items or live_fallback):
        out = {
            "success": True,
            "partial": True,
            "window": result_box.get("window", ""),
            "screen": [sw, sh],
            "count": len(live_items),
            "elements": list(live_items),
        }
        if need_fb:
            out["fallback_elements"] = list(live_fallback)
        return out
    if not result_box.get("success") and "error" not in result_box:
        return {"success": False, "error": "UI Automation inspection timed out", "elements": []}
    if result_box.get("success"):
        out = {
            "success": True,
            "partial": bool(result_box.get("partial", False)),
            "window": result_box.get("window", ""),
            "screen": [sw, sh],
            "count": len(result_box.get("elements") or []),
            "elements": result_box.get("elements") or [],
        }
        if need_fb:
            out["fallback_elements"] = result_box.get("fallback_elements") or []
        if matched_hwnd and not out["partial"]:
            with _UIA_CACHE_LOCK:
                if len(_UIA_CACHE) > 24:
                    _UIA_CACHE.clear()
                _UIA_CACHE[(matched_hwnd, scope_key)] = (time.monotonic(), dict(out))
        return out
    return {"success": False, "error": result_box.get("error", "UIA error"), "elements": []}


def _normalize_match_text(text: str) -> str:
    return re.sub(r"[^a-z0-9\s]+", " ", str(text or "").lower()).strip()


def _consonant_key(word: str) -> str:
    w = re.sub(r"[^a-z0-9]", "", word.lower())
    if len(w) <= 3:
        return w
    # Keep leading vowel/char + collapse doubled consonants & strip inner vowels for Hinglish/ASR resilience
    return re.sub(r"(.)\1+", r"\1", w[0] + re.sub(r"[aeiouh]", "", w[1:]))


def click_ui_element(
    name: str,
    control_type: str = "",
    window_title: str = "",
    double_click: bool = False,
    right_click: bool = False,
    dry_run: bool = False,
) -> dict:
    """Finds a matching Windows UI element (Tab/Button/Hyperlink/Contact/Edit/Text) via fast native C++ UIA and clicks its center."""
    query = (name or "").strip().lower()
    if not query:
        return {"success": False, "error": "Element name is required"}
    ctype_q = (control_type or "").strip().lower()

    if window_title and not dry_run:
        focus_window(title_query=window_title)

    # Single-pass native C++ UIA scan collecting interactive controls (+ fallback text when no narrow control_type filter)
    try:
        if ct_filter := (ctype_q if ctype_q in _UIA_NAME_TO_ID else ""):
            inspected = get_ui_elements(
                max_elements=180,
                window_title_filter=window_title,
                timeout_sec=1.6,
                include_text=False,
                collect_fallback_text=True,
                control_type_filter=ct_filter,
            )
        else:
            inspected = get_ui_elements(
                max_elements=180,
                window_title_filter=window_title,
                timeout_sec=1.6,
                include_text=False,
                collect_fallback_text=True,
            )
    except TypeError:
        inspected = get_ui_elements(max_elements=180, window_title_filter=window_title, timeout_sec=1.6, include_text=False)
    elements = list(inspected.get("elements") or [])

    q_norm = _normalize_match_text(query)
    q_tokens = [tok for tok in q_norm.split() if len(tok) >= 2]
    q_token_pairs = [(tok, _consonant_key(tok) if len(tok) >= 4 else "") for tok in q_tokens]
    has_q_cons = any(qc for _, qc in q_token_pairs)

    def _pick_best(cands):
        picked = None
        picked_rank = None
        for elem in cands:
            ename = (elem.get("name") or "").lower()
            eauto = (elem.get("automation_id") or "").lower()
            etype = (elem.get("type") or "").lower()
            if ctype_q and ctype_q not in etype:
                continue
            enorm = _normalize_match_text(ename)
            score = 0
            if ename == query or eauto == query or (q_norm and enorm == q_norm):
                score = 26
            elif query in ename:
                score = 20 if ename.startswith(query) else 15
            elif q_norm and q_norm in enorm:
                score = 18 if enorm.startswith(q_norm) else 14
            elif query in eauto:
                score = 12
            elif q_tokens and all(tok in enorm for tok in q_tokens):
                score = 11
            else:
                ewords = [w for w in enorm.split() if len(w) >= 2]
                if has_q_cons and ewords and all(
                    any(
                        (qc and len(ew) >= 3 and difflib.SequenceMatcher(None, qc, _consonant_key(ew)).ratio() >= 0.8)
                        or difflib.SequenceMatcher(None, qt, ew).ratio() >= 0.78
                        for ew in ewords
                    )
                    for qt, qc in q_token_pairs
                ):
                    score = 10
            if score > 0 and etype in ("tabitem", "button", "hyperlink", "listitem", "menuitem", "edit"):
                score += 2
            if score > 0:
                rp = elem.get("rect_px")
                area = max(1, (rp[2] - rp[0]) * (rp[3] - rp[1])) if (rp and len(rp) == 4) else 9999999
                # Prefer higher semantic match first, then compact leaf controls over giant wrapper panes
                rank = (score, -area)
                if picked_rank is None or rank > picked_rank:
                    picked_rank = rank
                    picked = elem
        return picked

    best = _pick_best(elements)
    if not best:
        if "fallback_elements" in inspected:
            fb = list(inspected.get("fallback_elements") or [])
            if fb:
                best = _pick_best(fb)
                if best:
                    elements = fb
        else:
            inspected2 = get_ui_elements(max_elements=130, window_title_filter=window_title, timeout_sec=1.1, include_text=True)
            ext_elems = inspected2.get("elements") or []
            if ext_elems:
                elements = ext_elems
                inspected = inspected2
                best = _pick_best(elements)

    if not best:
        return {
            "success": False,
            "error": f"UI element matching '{name}' not found in '{inspected.get('window') or 'active window'}'",
            "available_sample": [f"{e.get('type')}:{e.get('name')}" for e in elements[:16]],
        }

    px, py = best["center_px"]
    btn = "right" if right_click else "left"
    clicks = 2 if double_click else 1
    if window_title and not dry_run:
        fg_now = _foreground_dict()
        wq = window_title.strip().lower()
        if wq not in (fg_now.get("title") or "").lower() and wq not in (fg_now.get("app") or "").lower():
            focus_window(title_query=window_title)
    res = click_screen(px, py, button=btn, clicks=clicks, coord_space="pixels", dry_run=dry_run)
    if res.get("success"):
        res["element"] = best
    return res


def parse_hotkey_string(keys) -> list:
    """Parses a human hotkey expression ('ctrl+c', 'alt+tab', 'win+r') or key list (['ctrl','end']) into VK codes."""
    if isinstance(keys, (list, tuple)):
        parts = [str(p or "").strip().lower() for p in keys if str(p or "").strip()]
    else:
        raw = str(keys or "").strip()
        if not raw:
            return []
        if "+" in raw:
            parts = [p.strip().lower() for p in raw.split("+") if p.strip()]
        elif "-" in raw:
            if raw == "-":
                parts = ["-"]
            elif raw.endswith("--"):
                prefix = [p.strip().lower() for p in raw[:-2].split("-") if p.strip()]
                parts = prefix + ["-"]
            elif raw.endswith("-"):
                prefix = [p.strip().lower() for p in raw[:-1].split("-") if p.strip()]
                parts = prefix + ["-"]
            else:
                parts = [p.strip().lower() for p in raw.split("-") if p.strip()]
        elif " " in raw:
            parts = [p.strip().lower() for p in raw.split() if p.strip()]
        else:
            parts = [raw.lower()]
    if not parts:
        return []
    vks = []
    for p in parts:
        vk = _VK_MAP.get(p)
        if vk is None and len(p) == 1:
            vk = ord(p.upper()) if ("a" <= p <= "z" or "0" <= p <= "9") else None
        if vk is None:
            raise ValueError(f"Unsupported key token in hotkey: '{p}'")
        if vk not in vks:
            vks.append(vk)
    return vks


def build_hotkey_events(vks: list) -> list:
    """Builds ordered (vk, is_key_up) sequence: press all modifiers/keys down, then release in reverse."""
    events = [(vk, False) for vk in vks]
    for vk in reversed(vks):
        events.append((vk, True))
    return events


def press_hotkey(
    keys: str,
    window_title: str = "",
    process_name: str = "",
    allow_self: bool = False,
    dry_run: bool = False,
    force: bool = False,
) -> dict:
    """Dispatches a keyboard shortcut or navigation key cleanly via Win32 SendInput with full OS shell support."""
    try:
        vks = parse_hotkey_string(keys)
        if not vks:
            return {"success": False, "error": "No keys specified"}
        # Prevent accidental blind Alt+F4 closing wrong windows unless window_title/process_name or force=True is set
        vk_set = set(vks)
        is_alt_f4 = (0x12 in vk_set or 0xA4 in vk_set or 0xA5 in vk_set) and (0x73 in vk_set)
        explicit_target = bool(str(window_title or "").strip() or str(process_name or "").strip())
        if is_alt_f4 and not explicit_target and not bool(force):
            return {
                "success": False,
                "error": (
                    "Blocked blind Alt+F4 (risks closing wrong app like Brave or IDE). "
                    "Pass window_title/process or force=true, or use close_window / desktop_livetalk end_call."
                ),
            }
        # Media keys and OS-global Windows shell hotkeys (win, win+a, win+i, win+b, alt+tab, prtsc) are system-level
        has_win = (0x5B in vk_set) or (0x5C in vk_set)
        is_alt_tab = (0x12 in vk_set or 0xA4 in vk_set or 0xA5 in vk_set) and (0x09 in vk_set)
        is_media_only = bool(vk_set) and vk_set.issubset({0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3, 0x2C})
        is_global_shell = is_media_only or (not explicit_target and (has_win or is_alt_tab))
        if not is_global_shell:
            ok_t, t_err = _prepare_input_target(
                window_title=window_title,
                process_name=process_name,
                allow_self=allow_self,
                dry_run=dry_run,
            )
            if not ok_t:
                return t_err

        events = build_hotkey_events(vks)
        if not dry_run:
            if os.name != "nt" or user32 is None:
                return {"success": False, "error": "Windows desktop required"}
            invalidate_uia_cache()
            # Release any stale hotkey modifiers first so Win+Ctrl+L doesn't corrupt Ctrl+C
            system_context._dispatch_key_events([(0x10, True), (0x12, True), (0x5B, True), (0x5C, True)])
            time.sleep(0.006)
            system_context._dispatch_key_events(events)
        res = {
            "success": True,
            "action": "press_hotkey",
            "keys": keys,
            "vk_codes": vks,
            "event_count": len(events),
        }
        if not dry_run:
            res["foreground_after"] = _foreground_dict()
        return res
    except Exception as e:
        return {"success": False, "error": str(e)}


def type_text(
    text: str,
    press_enter: bool = False,
    clear_first: bool = False,
    window_title: str = "",
    process_name: str = "",
    allow_self: bool = False,
    dry_run: bool = False,
) -> dict:
    """Types text cleanly into the focused external app, refusing to accidentally type into AntigravityFlow Live."""
    try:
        s = str(text or "")
        if not s and not press_enter and not clear_first:
            return {"success": False, "error": "No text or key action provided"}
        ok_t, t_err = _prepare_input_target(
            window_title=window_title,
            process_name=process_name,
            allow_self=allow_self,
            dry_run=dry_run,
        )
        if not ok_t:
            return t_err

        if not dry_run:
            if os.name != "nt":
                return {"success": False, "error": "Windows desktop required"}
            invalidate_uia_cache()
            if clear_first:
                press_hotkey("ctrl+a", allow_self=True)
                time.sleep(0.012)
                press_hotkey("backspace", allow_self=True)
                time.sleep(0.012)
            if s:
                system_context.paste_cleanly(s, mode="auto")
                time.sleep(0.015)
            if press_enter:
                press_hotkey("enter", allow_self=True)

        res = {
            "success": True,
            "action": "type_text",
            "chars_typed": len(s),
            "press_enter": bool(press_enter),
            "clear_first": bool(clear_first),
            "dry_run": bool(dry_run),
        }
        if not dry_run:
            res["foreground_after"] = _foreground_dict()
        return res
    except Exception as e:
        return {"success": False, "error": str(e)}


def close_window(
    title_query: str = "",
    process_name: str = "",
    hwnd: int = 0,
    dry_run: bool = False,
) -> dict:
    """Closes a specific external window cleanly via targeted WM_CLOSE (never blind Alt+F4 or self-close)."""
    tq = (title_query or "").strip()
    pq = (process_name or "").strip()
    if not tq and not pq and not hwnd:
        return {"success": False, "error": "Provide title_query, process_name, or hwnd to close a window."}

    if dry_run:
        return {"success": True, "action": "close_window", "dry_run": True, "title_query": tq, "process_name": pq}
    if os.name != "nt" or user32 is None:
        return {"success": False, "error": "Windows desktop required"}

    listed = list_open_windows(max_windows=60)
    windows = listed.get("windows") or []
    target_win = None
    tql = tq.lower()
    pql = pq.lower()

    for w in windows:
        if _is_antigravityflow_window(w.get("process"), w.get("title")):
            continue
        if hwnd and int(w.get("hwnd", 0)) == int(hwnd):
            target_win = w
            break
    if not target_win and (tql or pql):
        best_score = -1
        for w in windows:
            if _is_antigravityflow_window(w.get("process"), w.get("title")):
                continue
            wt = (w.get("title") or "").lower()
            wp = (w.get("process") or "").lower()
            score = 0
            if pql and pql in wp:
                score += 4 if wp.startswith(pql) else 2
            if tql and tql in wt:
                score += 5 if wt == tql else 3
            if score > best_score and score > 0:
                best_score = score
                target_win = w

    if not target_win:
        return {"success": False, "error": f"No matching external window found for title='{tq}' process='{pq}'"}

    tgt_hwnd = int(target_win["hwnd"])
    posted = bool(user32.PostMessageW(tgt_hwnd, WM_CLOSE, 0, 0))
    closed = False
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        if not user32.IsWindow(tgt_hwnd) or not user32.IsWindowVisible(tgt_hwnd):
            closed = True
            break
        time.sleep(0.1)

    return {
        "success": bool(posted),
        "action": "close_window",
        "window": target_win,
        "closed": closed,
    }


def media_control(command: str = "play_pause", dry_run: bool = False) -> dict:
    """Dispatches OS-level hardware media keys (play_pause, next, prev, stop, mute, vol_up, vol_down)."""
    aliases = {
        "play": "playpause",
        "pause": "playpause",
        "resume": "playpause",
        "play_pause": "playpause",
        "play-pause": "playpause",
        "playpause": "playpause",
        "next": "nexttrack",
        "nexttrack": "nexttrack",
        "prev": "prevtrack",
        "previous": "prevtrack",
        "prevtrack": "prevtrack",
        "stop": "mediastop",
        "mediastop": "mediastop",
        "mute": "volumemute",
        "volumemute": "volumemute",
        "vol_up": "volumeup",
        "volup": "volumeup",
        "volumeup": "volumeup",
        "vol_down": "volumedown",
        "voldown": "volumedown",
        "volumedown": "volumedown",
    }
    norm = str(command or "play_pause").strip().lower().replace(" ", "_")
    mapped = aliases.get(norm)
    if not mapped:
        return {"success": False, "error": f"Unsupported media command '{command}'"}
    res = press_hotkey(mapped, allow_self=True, dry_run=dry_run)
    if res.get("success"):
        res["action"] = "media_control"
        res["command"] = norm
    return res


def _enumerate_coreaudio_endpoint(data_flow: int = 0, target_device: str = "") -> dict:
    """Queries or switches Windows CoreAudio playback (data_flow=0) or microphone capture (data_flow=1) devices via COM."""
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    from ctypes import POINTER, byref, c_float, c_int, c_uint
    from ctypes.wintypes import BOOL, DWORD, LPWSTR

    class _PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", GUID), ("pid", DWORD)]

    class _PROPVARIANT(ctypes.Structure):
        _fields_ = [
            ("vt", ctypes.c_ushort),
            ("r1", ctypes.c_ushort),
            ("r2", ctypes.c_ushort),
            ("r3", ctypes.c_ushort),
            ("val", ctypes.c_void_p),
            ("extra", ctypes.c_void_p),
        ]

    class _IPropertyStore(IUnknown):
        _iid_ = GUID("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(DWORD), "cProps")),
            COMMETHOD([], HRESULT, "GetAt", (["in"], DWORD, "iProp"), (["out"], POINTER(_PROPERTYKEY), "pkey")),
            COMMETHOD([], HRESULT, "GetValue", (["in"], POINTER(_PROPERTYKEY), "key"), (["out"], POINTER(_PROPVARIANT), "pv")),
        ]

    class _IAudioEndpointVolume(IUnknown):
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = [
            COMMETHOD([], HRESULT, "RegisterControlChangeNotify"),
            COMMETHOD([], HRESULT, "UnregisterControlChangeNotify"),
            COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(c_uint), "pnChannelCount")),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevel"),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float, "fLevel"), (["in"], POINTER(GUID), "pguidEventContext")),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevel"),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float), "pfLevel")),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevel"),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar"),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevel"),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar"),
            COMMETHOD([], HRESULT, "SetMute", (["in"], BOOL, "bMute"), (["in"], POINTER(GUID), "pguidEventContext")),
            COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(BOOL), "pbMute")),
        ]

    class _IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], DWORD, "dwClsCtx"), (["in"], POINTER(DWORD), "pActivationParams"), (["out"], POINTER(POINTER(IUnknown)), "ppInterface")),
            COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], DWORD, "stgmAccess"), (["out"], POINTER(POINTER(_IPropertyStore)), "ppProperties")),
            COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(LPWSTR), "ppstrId")),
            COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(DWORD), "pdwState")),
        ]

    class _IMMDeviceCollection(IUnknown):
        _iid_ = GUID("{0BD7A1BE-7A1A-44DB-8397-CC5392387B5E}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_uint), "pcDevices")),
            COMMETHOD([], HRESULT, "Item", (["in"], c_uint, "nDevice"), (["out"], POINTER(POINTER(_IMMDevice)), "ppDevice")),
        ]

    class _IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_int, "dataFlow"), (["in"], DWORD, "dwStateMask"), (["out"], POINTER(POINTER(_IMMDeviceCollection)), "ppDevices")),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_int, "dataFlow"), (["in"], c_int, "role"), (["out"], POINTER(POINTER(_IMMDevice)), "ppEndpoint")),
        ]

    class _IPolicyConfig(IUnknown):
        _iid_ = GUID("{f8679f50-850a-41cf-9c72-430f290290c8}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetMixFormat"),
            COMMETHOD([], HRESULT, "GetDeviceFormat"),
            COMMETHOD([], HRESULT, "ResetDeviceFormat"),
            COMMETHOD([], HRESULT, "SetDeviceFormat"),
            COMMETHOD([], HRESULT, "GetProcessingPeriod"),
            COMMETHOD([], HRESULT, "SetProcessingPeriod"),
            COMMETHOD([], HRESULT, "GetShareMode"),
            COMMETHOD([], HRESULT, "SetShareMode"),
            COMMETHOD([], HRESULT, "GetPropertyValue"),
            COMMETHOD([], HRESULT, "SetPropertyValue"),
            COMMETHOD([], HRESULT, "SetDefaultEndpoint", (["in"], LPWSTR, "wszDeviceId"), (["in"], c_int, "role")),
            COMMETHOD([], HRESULT, "SetEndpointVisibility"),
        ]

    pk = _PROPERTYKEY(GUID("{A45C254E-DF1C-4EFD-8020-67D146A850E0}"), 14)

    def _dev_name(dev_obj) -> str:
        pv = None
        try:
            ps = dev_obj.OpenPropertyStore(0)
            pv = ps.GetValue(byref(pk))
            if pv.vt == 31 and pv.val:
                return ctypes.wstring_at(pv.val)
        except Exception:
            pass
        finally:
            if pv is not None and ole32 is not None:
                try:
                    ole32.PropVariantClear(ctypes.byref(pv))
                except Exception:
                    pass
        return ""

    comtypes.CoInitialize()
    try:
        en = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), _IMMDeviceEnumerator)
        if target_device:
            q = target_device.strip().lower()
            col = en.EnumAudioEndpoints(int(data_flow), 1)
            chosen_id = ""
            all_names = []
            for idx in range(int(col.GetCount())):
                d = col.Item(idx)
                did = str(d.GetId() or "")
                dname = _dev_name(d) or did
                all_names.append(dname)
                if did.lower() == q or q in dname.lower():
                    chosen_id = did
                    if did.lower() == q or dname.lower().startswith(q):
                        break
            if not chosen_id:
                kind = "input" if int(data_flow) == 1 else "output"
                return {"success": False, "error": f"Audio {kind} device matching '{target_device}' not found.", "available_devices": all_names}
            pc = comtypes.CoCreateInstance(GUID("{870af99c-171d-4f9e-af0d-e63df40c2bc9}"), _IPolicyConfig)
            for role in (0, 1, 2):
                pc.SetDefaultEndpoint(chosen_id, role)
            time.sleep(0.05)

        def_dev = en.GetDefaultAudioEndpoint(int(data_flow), 1)
        def_id = str(def_dev.GetId() or "")
        def_name = _dev_name(def_dev)
        unk = def_dev.Activate(byref(_IAudioEndpointVolume._iid_), 23, None)
        ep_vol = unk.QueryInterface(_IAudioEndpointVolume)

        devices = []
        col = en.EnumAudioEndpoints(int(data_flow), 1)
        for idx in range(int(col.GetCount())):
            d = col.Item(idx)
            did = str(d.GetId() or "")
            devices.append({
                "id": did,
                "name": _dev_name(d) or did,
                "is_default": (did == def_id),
            })

        return {
            "success": True,
            "flow": "input" if int(data_flow) == 1 else "output",
            "default_device": {"id": def_id, "name": def_name},
            "volume_percent": int(round(float(ep_vol.GetMasterVolumeLevelScalar()) * 100.0)),
            "muted": bool(ep_vol.GetMute()),
            "devices": devices,
            "_ep_vol": ep_vol,
        }
    except Exception as e:
        return {
            "success": False,
            "flow": "input" if int(data_flow) == 1 else "output",
            "error": str(e),
        }
    finally:
        comtypes.CoUninitialize()


def _coreaudio_app_mixer(action: str, app_query: str = "", level: float = None) -> dict:
    """Enumerates and controls per-application Windows Audio Mixer volume/mute via CoreAudio IAudioSessionManager2."""
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    from ctypes import POINTER, byref, c_float, c_int
    from ctypes.wintypes import BOOL, DWORD, LPWSTR

    class _IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], DWORD, "dwClsCtx"), (["in"], POINTER(DWORD), "pActivationParams"), (["out"], POINTER(POINTER(IUnknown)), "ppInterface")),
            COMMETHOD([], HRESULT, "OpenPropertyStore"),
            COMMETHOD([], HRESULT, "GetId"),
            COMMETHOD([], HRESULT, "GetState"),
        ]

    class _IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints"),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_int, "dataFlow"), (["in"], c_int, "role"), (["out"], POINTER(POINTER(_IMMDevice)), "ppEndpoint")),
        ]

    class _IAudioSessionControl2(IUnknown):
        _iid_ = GUID("{bfb7ff88-7239-4fc9-8fa2-07c950be9c6d}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(c_int), "pRetVal")),
            COMMETHOD([], HRESULT, "GetDisplayName", (["out"], POINTER(LPWSTR), "pRetVal")),
            COMMETHOD([], HRESULT, "SetDisplayName"),
            COMMETHOD([], HRESULT, "GetIconPath"),
            COMMETHOD([], HRESULT, "SetIconPath"),
            COMMETHOD([], HRESULT, "GetGroupingParam"),
            COMMETHOD([], HRESULT, "SetGroupingParam"),
            COMMETHOD([], HRESULT, "RegisterAudioSessionNotification"),
            COMMETHOD([], HRESULT, "UnregisterAudioSessionNotification"),
            COMMETHOD([], HRESULT, "GetSessionIdentifier", (["out"], POINTER(LPWSTR), "pRetVal")),
            COMMETHOD([], HRESULT, "GetSessionInstanceIdentifier", (["out"], POINTER(LPWSTR), "pRetVal")),
            COMMETHOD([], HRESULT, "GetProcessId", (["out"], POINTER(DWORD), "pRetVal")),
            COMMETHOD([], HRESULT, "IsSystemSoundsSession"),
            COMMETHOD([], HRESULT, "SetDuckingPreference"),
        ]

    class _IAudioSessionEnumerator(IUnknown):
        _iid_ = GUID("{E2F5BB11-0570-40CA-ACDD-3AA01277DEE8}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_int), "SessionCount")),
            COMMETHOD([], HRESULT, "GetSession", (["in"], c_int, "SessionCount"), (["out"], POINTER(POINTER(_IAudioSessionControl2)), "Session")),
        ]

    class _IAudioSessionManager2(IUnknown):
        _iid_ = GUID("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetAudioSessionControl"),
            COMMETHOD([], HRESULT, "GetSimpleAudioVolume"),
            COMMETHOD([], HRESULT, "GetSessionEnumerator", (["out"], POINTER(POINTER(_IAudioSessionEnumerator)), "SessionEnum")),
        ]

    class _ISimpleAudioVolume(IUnknown):
        _iid_ = GUID("{87CE5498-68D6-44E5-9215-6DA47EF883D8}")
        _methods_ = [
            COMMETHOD([], HRESULT, "SetMasterVolume", (["in"], c_float, "fLevel"), (["in"], POINTER(GUID), "EventContext")),
            COMMETHOD([], HRESULT, "GetMasterVolume", (["out"], POINTER(c_float), "pfLevel")),
            COMMETHOD([], HRESULT, "SetMute", (["in"], BOOL, "bMute"), (["in"], POINTER(GUID), "EventContext")),
            COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(BOOL), "pbMute")),
        ]

    comtypes.CoInitialize()
    try:
        en = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), _IMMDeviceEnumerator)
        def_out = en.GetDefaultAudioEndpoint(0, 1)
        mgr = def_out.Activate(byref(_IAudioSessionManager2._iid_), 23, None).QueryInterface(_IAudioSessionManager2)
        s_enum = mgr.GetSessionEnumerator()
        count = int(s_enum.GetCount())
        q = str(app_query or "").strip().lower()
        apps = []
        matched = 0
        for idx in range(count):
            sc = s_enum.GetSession(idx)
            try:
                sc2 = sc.QueryInterface(_IAudioSessionControl2)
                pid = int(sc2.GetProcessId())
                sv = sc.QueryInterface(_ISimpleAudioVolume)
                pname = _get_process_name_for_pid(pid) if pid else "SystemSounds"
                is_match = (action == "unmute_all_apps") or (q and q in pname.lower())
                if is_match:
                    if action == "app_volume" and level is not None:
                        pct = max(0, min(100, int(round(float(level)))))
                        sv.SetMasterVolume(pct / 100.0, None)
                        if pct > 0 and bool(sv.GetMute()):
                            sv.SetMute(False, None)
                        matched += 1
                    elif action == "app_mute":
                        sv.SetMute(True, None)
                        matched += 1
                    elif action in ("app_unmute", "unmute_all_apps"):
                        sv.SetMute(False, None)
                        matched += 1
                apps.append({
                    "pid": pid,
                    "app": pname,
                    "volume_percent": int(round(float(sv.GetMasterVolume()) * 100.0)),
                    "muted": bool(sv.GetMute()),
                })
            except Exception:
                continue
        if action in ("app_volume", "app_mute", "app_unmute") and matched == 0:
            return {"success": False, "error": f"No active audio session matching '{app_query}'", "apps": apps}
        return {"success": True, "action": "system_sound", "command": action, "matched": matched, "apps": apps}
    finally:
        comtypes.CoUninitialize()


def system_sound(
    action: str = "status",
    level: float = None,
    delta: float = None,
    device: str = "",
    flow: str = "output",
    app: str = "",
    dry_run: bool = False,
) -> dict:
    """Controls Windows output/mic volume (0..100%), mute, devices, per-app mixer, and Sound Settings."""
    act = str(action or "status").strip().lower().replace("-", "_").replace(" ", "_")
    flow_norm = str(flow or "output").strip().lower()
    alias_map = {
        "get": "status",
        "info": "status",
        "volume": "set_volume",
        "set": "set_volume",
        "up": "change_volume",
        "down": "change_volume",
        "adjust": "change_volume",
        "vol_up": "change_volume",
        "vol_down": "change_volume",
        "devices": "list_devices",
        "switch_device": "set_device",
        "device": "set_device",
        "apps": "list_apps",
        "app_mixer": "list_apps",
        "unmute_all": "unmute_all_apps",
        "settings": "open_settings",
        "mixer": "open_mixer",
        "quick_settings": "open_quick_settings",
    }
    raw_act = act
    act = alias_map.get(act, act)

    if dry_run:
        return {
            "success": True,
            "action": "system_sound",
            "command": act,
            "flow": flow_norm,
            "level": level,
            "delta": delta,
            "device": device,
            "app": app,
            "dry_run": True,
        }

    if act == "open_settings":
        return launch_app_and_focus("ms-settings:sound", title_hint="Settings", process_hint="ApplicationFrameHost", wait_sec=3.5)
    if act == "open_mixer":
        return launch_app_and_focus("ms-settings:apps-volume", title_hint="Settings", process_hint="ApplicationFrameHost", wait_sec=3.5)
    if act == "open_quick_settings":
        return press_hotkey("win+a", allow_self=True)

    if os.name != "nt":
        return {"success": False, "error": "Windows desktop required"}

    try:
        if act in ("list_apps", "app_volume", "app_mute", "app_unmute", "unmute_all_apps"):
            return _coreaudio_app_mixer(act, app_query=app or device, level=level)

        data_flow = 1 if flow_norm in ("input", "mic", "microphone", "capture") else 0
        if act == "set_device":
            if not str(device or "").strip():
                return {"success": False, "error": "Provide device name (e.g. 'Speakers' or 'Headphones')."}
            state = _enumerate_coreaudio_endpoint(data_flow=data_flow, target_device=str(device))
            state.pop("_ep_vol", None)
            state["action"] = "system_sound"
            state["command"] = act
            return state

        import comtypes
        comtypes.CoInitialize()
        try:
            if act == "status" and flow_norm == "both":
                out_st = _enumerate_coreaudio_endpoint(data_flow=0)
                out_st.pop("_ep_vol", None)
                in_st = _enumerate_coreaudio_endpoint(data_flow=1)
                in_st.pop("_ep_vol", None)
                return {"success": True, "action": "system_sound", "command": "status", "output": out_st, "input": in_st}

            state = _enumerate_coreaudio_endpoint(data_flow=data_flow)
            ep_vol = state.pop("_ep_vol", None)
            if not state.get("success") or ep_vol is None:
                return state
            if act == "set_volume":
                if level is None:
                    return {"success": False, "error": "Provide volume level (0..100)."}
                pct = max(0, min(100, int(round(float(level)))))
                ep_vol.SetMasterVolumeLevelScalar(pct / 100.0, None)
                if pct > 0 and state.get("muted"):
                    ep_vol.SetMute(False, None)
            elif act == "change_volume":
                cur = int(state.get("volume_percent") or 0)
                if delta is not None:
                    d_val = int(round(float(delta)))
                elif level is not None:
                    d_val = int(round(float(level)))
                elif raw_act in ("down", "vol_down"):
                    d_val = -10
                else:
                    d_val = 10
                pct = max(0, min(100, cur + d_val))
                ep_vol.SetMasterVolumeLevelScalar(pct / 100.0, None)
                if pct > 0 and state.get("muted"):
                    ep_vol.SetMute(False, None)
            elif act == "mute":
                ep_vol.SetMute(True, None)
            elif act == "unmute":
                ep_vol.SetMute(False, None)
            elif act == "toggle_mute":
                ep_vol.SetMute(not bool(state.get("muted")), None)
            elif act not in ("status", "list_devices"):
                return {"success": False, "error": f"Unsupported sound action '{act}'"}

            state["volume_percent"] = int(round(float(ep_vol.GetMasterVolumeLevelScalar()) * 100.0))
            state["muted"] = bool(ep_vol.GetMute())
            state["action"] = "system_sound"
            state["command"] = act
            return state
        finally:
            comtypes.CoUninitialize()
    except Exception as e:
        return {"success": False, "error": str(e)}


_SYSTEM_PANEL_TARGETS = {
    "sound_settings": "ms-settings:sound",
    "volume_mixer": "ms-settings:apps-volume",
    "sound_devices": "ms-settings:sound-devices",
    "bluetooth": "ms-settings:bluetooth",
    "wifi": "ms-settings:network-wifi",
    "network": "ms-settings:network-wifi",
    "display": "ms-settings:display",
    "taskbar_settings": "ms-settings:taskbar",
    "power_settings": "ms-settings:powersleep",
    "privacy_mic": "ms-settings:privacy-microphone",
    "settings": "ms-settings:home",
    "task_manager": "taskmgr.exe",
    "device_manager": "devmgmt.msc",
    "control_panel": "control.exe",
}
_SYSTEM_HOTKEY_PANELS = {
    "quick_settings": "win+a",
    "notifications": "win+n",
    "start": "win",
    "search": "win+s",
    "clipboard_history": "win+v",
    "task_view": "win+tab",
}


def system_control(
    action: str = "status",
    level: float = None,
    delta: float = None,
    panel: str = "",
    window_title: str = "",
    dry_run: bool = False,
) -> dict:
    """Full Windows OS control: brightness, Dark/Light theme, panels, snapping, lock/sleep/display off."""
    act = str(action or "status").strip().lower().replace("-", "_").replace(" ", "_")
    alias = {
        "brightness": "set_brightness",
        "brightness_status": "get_brightness",
        "dark": "dark_mode",
        "light": "light_mode",
        "theme": "get_theme",
        "panel": "open_panel",
        "maximize": "maximize_window",
        "minimize": "minimize_window",
        "minimize_all": "show_desktop",
        "lock": "lock_screen",
    }
    act = alias.get(act, act)
    if act == "set_theme":
        m_low = str(panel or "").strip().lower()
        act = "dark_mode" if m_low == "dark" else ("light_mode" if m_low == "light" else "get_theme")

    if dry_run:
        return {
            "success": True,
            "action": "system_control",
            "command": act,
            "level": level,
            "delta": delta,
            "panel": panel,
            "dry_run": True,
        }
    if os.name != "nt":
        return {"success": False, "error": "Windows desktop required"}

    try:
        if act in ("get_brightness", "set_brightness", "change_brightness"):
            if act == "get_brightness":
                ps = "Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness | Select-Object -First 1 CurrentBrightness | ConvertTo-Json -Compress"
                p = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=5.0, creationflags=_NO_WINDOW)
                d = json.loads(p.stdout or "{}") if p.stdout.strip() else {}
                if "CurrentBrightness" in d:
                    return {"success": True, "action": "system_control", "command": act, "brightness": int(d["CurrentBrightness"])}
                return {"success": False, "error": p.stderr.strip() or "WMI brightness unsupported on external display (try open_panel='display')."}
            cur_r = system_control("get_brightness")
            cur_b = int(cur_r.get("brightness") if cur_r.get("success") else 50)
            if act == "set_brightness":
                if level is None:
                    return {"success": False, "error": "Provide brightness level 0..100."}
                target = max(0, min(100, int(round(float(level)))))
            else:
                d_val = int(round(float(delta if delta is not None else (level if level is not None else 10))))
                target = max(0, min(100, cur_b + d_val))
            ps = f"$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | Select-Object -First 1; Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={target}}} | Out-Null"
            p = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=5.0, creationflags=_NO_WINDOW)
            if p.returncode != 0:
                return {"success": False, "error": p.stderr.strip() or "Failed to set brightness."}
            return {"success": True, "action": "system_control", "command": act, "brightness": target}

        if act in ("get_theme", "dark_mode", "light_mode"):
            import winreg
            key_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            if act in ("dark_mode", "light_mode"):
                val = 0 if act == "dark_mode" else 1
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as k:
                    winreg.SetValueEx(k, "AppsUseLightTheme", 0, winreg.REG_DWORD, val)
                    winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, val)
                try:
                    user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, ctypes.c_wchar_p("ImmersiveColorSet"), 2, 1000, None)
                except Exception:
                    pass
                return {"success": True, "action": "system_control", "command": act, "theme": "dark" if val == 0 else "light"}
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as k:
                    apps_light, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
            except FileNotFoundError:
                apps_light = 1
            return {"success": True, "action": "system_control", "command": act, "theme": "light" if int(apps_light) else "dark"}

        if act == "open_panel":
            pname = str(panel or "").strip().lower().replace("-", "_").replace(" ", "_")
            if pname in _SYSTEM_HOTKEY_PANELS:
                return press_hotkey(_SYSTEM_HOTKEY_PANELS[pname], allow_self=True)
            if pname in _SYSTEM_PANEL_TARGETS:
                return launch_app_and_focus(_SYSTEM_PANEL_TARGETS[pname], wait_sec=3.5)
            return launch_app_and_focus(panel or "ms-settings:home", wait_sec=3.5)

        if act == "show_desktop":
            return press_hotkey("win+d", allow_self=True)
        if act == "snap_left":
            return press_hotkey("win+left", window_title=window_title)
        if act == "snap_right":
            return press_hotkey("win+right", window_title=window_title)
        if act in ("maximize_window", "minimize_window"):
            rec = _resolve_target_window_record(title_query=window_title) if window_title else None
            hwnd = int(rec["hwnd"]) if rec else int(user32.GetForegroundWindow() or 0)
            if not hwnd:
                return {"success": False, "error": "No target window to resize"}
            user32.ShowWindow(hwnd, 3 if act == "maximize_window" else 6)
            return {"success": True, "action": "system_control", "command": act, "hwnd": hwnd}
        if act == "lock_screen":
            ok = bool(user32.LockWorkStation())
            return {"success": ok, "action": "system_control", "command": act}
        if act == "display_off":
            user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)
            return {"success": True, "action": "system_control", "command": act}
        if act == "sleep":
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], creationflags=_NO_WINDOW)
            return {"success": True, "action": "system_control", "command": act}
        if act == "status":
            b = system_control("get_brightness")
            t = system_control("get_theme")
            s = system_sound("status", flow="both")
            return {
                "success": True,
                "action": "system_control",
                "command": "status",
                "brightness": b.get("brightness") if b.get("success") else None,
                "theme": t.get("theme") if t.get("success") else None,
                "audio": s,
            }
        return {"success": False, "error": f"Unsupported system action '{act}'"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def _get_data_dir() -> str:
    try:
        import db
        d = getattr(db, "DATA_DIR", "")
        if d:
            os.makedirs(d, exist_ok=True)
            return d
    except Exception:
        pass
    import tempfile
    d = os.path.join(tempfile.gettempdir(), "AntigravityFlow")
    os.makedirs(d, exist_ok=True)
    return d


def _som_marks_path() -> str:
    return os.path.join(_get_data_dir(), "som_marks.json")


def save_som_marks(marks: list):
    """Persists latest Set-of-Mark element coordinates atomically across threads and processes."""
    clean = [dict(m) for m in (marks or [])]
    with _SOM_STATE_LOCK:
        _SOM_LAST_MARKS[:] = clean
    try:
        target = _som_marks_path()
        tmp = f"{target}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "marks": clean}, f)
        os.replace(tmp, target)
    except Exception:
        pass


def load_som_marks() -> list:
    """Loads latest Set-of-Mark elements from memory or persisted snapshot."""
    with _SOM_STATE_LOCK:
        if _SOM_LAST_MARKS:
            return [dict(m) for m in _SOM_LAST_MARKS]
    try:
        target = _som_marks_path()
        if os.path.isfile(target):
            with open(target, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            marks = list(data.get("marks") or [])
            with _SOM_STATE_LOCK:
                _SOM_LAST_MARKS[:] = marks
            return marks
    except Exception:
        pass
    return []


def resolve_mark(mark_id: int) -> dict | None:
    """Finds a numbered Set-of-Mark UI element by integer ID (1-based)."""
    try:
        target_id = int(mark_id)
    except Exception:
        return None
    for m in load_som_marks():
        if int(m.get("id", -1)) == target_id:
            return m
    return None


def annotate_screenshot_image(
    raw_image,
    elements: list = None,
    draw_grid: bool = True,
    draw_marks: bool = True,
    max_marks: int = 50,
    view_norm: tuple = (0.0, 0.0, 1000.0, 1000.0),
):
    """Overlays a subtle 0-1000 global coordinate grid and numbered Set-of-Mark UI boxes onto a PIL image."""
    from PIL import Image, ImageDraw, ImageFont

    vx1, vy1, vx2, vy2 = (float(view_norm[0]), float(view_norm[1]), float(view_norm[2]), float(view_norm[3]))
    vw = max(10.0, vx2 - vx1)
    vh = max(10.0, vy2 - vy1)

    base = raw_image.convert("RGBA")
    iw, ih = base.size
    overlay = Image.new("RGBA", (iw, ih), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = ImageFont.load_default()

    def _norm_to_img_x(nx: float) -> int:
        return int(round(((nx - vx1) / vw) * max(1, iw - 1)))

    def _norm_to_img_y(ny: float) -> int:
        return int(round(((ny - vy1) / vh) * max(1, ih - 1)))

    if draw_grid:
        line_col = (56, 189, 248, 82)
        major_col = (56, 189, 248, 128)
        pill_bg = (12, 17, 24, 195)
        pill_fg = (186, 230, 253, 245)
        for val in range(100, 1000, 100):
            col = major_col if val == 500 else line_col
            lbl = str(val)
            if vx1 <= val <= vx2:
                gx = _norm_to_img_x(val)
                draw.line([(gx, 0), (gx, ih)], fill=col, width=1)
                draw.rectangle([max(0, gx - 14), 2, min(iw - 1, gx + 14), 15], fill=pill_bg)
                draw.text((max(1, gx - 10), 3), lbl, fill=pill_fg, font=font)
            if vy1 <= val <= vy2:
                gy = _norm_to_img_y(val)
                draw.line([(0, gy), (iw, gy)], fill=col, width=1)
                draw.rectangle([2, max(0, gy - 7), 30, min(ih - 1, gy + 7)], fill=pill_bg)
                draw.text((4, max(0, gy - 5)), lbl, fill=pill_fg, font=font)

    marks = []
    if elements:
        palette = [
            ((16, 185, 129, 215), (6, 95, 70, 238)),
            ((245, 158, 11, 215), (120, 53, 15, 238)),
            ((59, 130, 246, 215), (30, 58, 138, 238)),
        ]
        seen_centers = []
        idx = 0
        for el in elements:
            if idx >= max(1, int(max_marks or 50)):
                break
            cn = el.get("center_norm") or []
            if len(cn) != 2:
                continue
            cnx, cny = float(cn[0]), float(cn[1])
            if not (vx1 - 2.0 <= cnx <= vx2 + 2.0 and vy1 - 2.0 <= cny <= vy2 + 2.0):
                continue
            # Deduplicate nearly identical overlapping marks (<8 norm units apart)
            if any(abs(cnx - ox) < 8.0 and abs(cny - oy) < 8.0 for ox, oy in seen_centers):
                continue
            seen_centers.append((cnx, cny))
            idx += 1

            rn = el.get("rect_norm")
            if rn and len(rn) == 4:
                x1 = max(0, min(iw - 1, _norm_to_img_x(float(rn[0]))))
                y1 = max(0, min(ih - 1, _norm_to_img_y(float(rn[1]))))
                x2 = max(x1 + 1, min(iw - 1, _norm_to_img_x(float(rn[2]))))
                y2 = max(y1 + 1, min(ih - 1, _norm_to_img_y(float(rn[3]))))
            else:
                cx_i = _norm_to_img_x(cnx)
                cy_i = _norm_to_img_y(cny)
                x1, y1, x2, y2 = max(0, cx_i - 16), max(0, cy_i - 10), min(iw - 1, cx_i + 16), min(ih - 1, cy_i + 10)

            marks.append({
                "id": idx,
                "name": str(el.get("name") or "")[:90],
                "type": str(el.get("type") or "Control"),
                "center_norm": [round(cnx, 1), round(cny, 1)],
                "center_px": list(el.get("center_px") or [0, 0]),
                "rect_norm": list(rn) if rn else [round(cnx, 1), round(cny, 1), round(cnx, 1), round(cny, 1)],
            })

            if draw_marks:
                border_col, badge_bg = palette[(idx - 1) % len(palette)]
                draw.rectangle([x1, y1, x2, y2], outline=border_col, width=2)
                tag = f"{idx}"
                tw = 10 + 6 * len(tag)
                bx1 = max(0, min(iw - tw - 2, x1))
                by1 = max(0, y1 - 15) if y1 >= 16 else min(ih - 16, y1)
                draw.rectangle([bx1, by1, bx1 + tw, by1 + 14], fill=badge_bg)
                draw.text((bx1 + 4, by1 + 2), tag, fill=(255, 255, 255, 255), font=font)

    combined = Image.alpha_composite(base, overlay).convert("RGB")
    return combined, marks


def capture_annotated_screen(
    window_title_filter: str = "",
    save_path: str = "",
    draw_grid: bool = True,
    draw_marks: bool = True,
    include_uia: bool = True,
    include_b64: bool = False,
    window_only: bool = False,
    quality: int = 78,
) -> dict:
    """Captures screen + UIA elements in parallel via zero-copy RAM pipeline and overlays 0-1000 grid + SoM."""
    try:
        import base64
        from PIL import Image
        import assistant_service

        cap_box = {}
        uia_box = {}

        def _do_cap():
            try:
                cap_box["res"] = assistant_service.capture_screen(
                    enforce_policy=False,
                    play_chime=False,
                    include_b64=False,
                    write_disk=False,
                    return_image=True,
                )
            except TypeError:
                raw_path = os.path.join(_get_data_dir(), "live_raw_screen.jpg")
                cap_box["res"] = assistant_service.capture_screen(save_path=raw_path, enforce_policy=False, play_chime=False)

        def _do_uia():
            if include_uia:
                uia_box["res"] = get_ui_elements(max_elements=150, window_title_filter=window_title_filter, timeout_sec=1.5)
            else:
                uia_box["res"] = {"success": True, "elements": []}

        t_cap = threading.Thread(target=_do_cap, daemon=True)
        t_uia = threading.Thread(target=_do_uia, daemon=True)
        t_cap.start()
        t_uia.start()
        t_cap.join(timeout=3.5)
        t_uia.join(timeout=1.8)

        cap = cap_box.get("res") or {"success": False, "error": "Screen capture timed out"}
        if not cap.get("success"):
            return {"success": False, "error": cap.get("error") or "Screen capture failed"}

        raw_im = cap.get("pil_image")
        if raw_im is None:
            fp = cap.get("file_path") or ""
            if not fp or not os.path.isfile(fp):
                return {"success": False, "error": "Screen capture image unavailable"}
            with Image.open(fp) as disk_im:
                raw_im = disk_im.copy()

        metrics = get_screen_metrics()
        wins = list_open_windows(max_windows=80)
        uia = uia_box.get("res") or {"success": False, "elements": []}
        elements = uia.get("elements") or []
        uia_err = "" if uia.get("success") else str(uia.get("error") or "")

        view_norm = (0.0, 0.0, 1000.0, 1000.0)
        wf_low = (window_title_filter or "").strip().lower()
        if window_only and wf_low:
            sw = max(1, metrics["width"])
            sh = max(1, metrics["height"])
            w_rec = _resolve_target_window_record(title_query=window_title_filter)
            if w_rec and not w_rec.get("is_minimized"):
                r = w_rec.get("rect") or []
                if len(r) == 4:
                    cx1 = max(0, min(raw_im.width - 1, int(round((float(r[0]) / sw) * raw_im.width))))
                    cy1 = max(0, min(raw_im.height - 1, int(round((float(r[1]) / sh) * raw_im.height))))
                    cx2 = max(cx1 + 1, min(raw_im.width, int(round((float(r[2]) / sw) * raw_im.width))))
                    cy2 = max(cy1 + 1, min(raw_im.height, int(round((float(r[3]) / sh) * raw_im.height))))
                    if (cx2 - cx1) >= 80 and (cy2 - cy1) >= 24:
                        orig_w = max(1, raw_im.width - 1)
                        orig_h = max(1, raw_im.height - 1)
                        raw_im = raw_im.crop((cx1, cy1, cx2, cy2))
                        view_norm = (
                            (float(cx1) / orig_w) * 1000.0,
                            (float(cy1) / orig_h) * 1000.0,
                            (float(cx2 - 1) / orig_w) * 1000.0,
                            (float(cy2 - 1) / orig_h) * 1000.0,
                        )

        annotated, marks = annotate_screenshot_image(
            raw_im,
            elements=elements,
            draw_grid=bool(draw_grid),
            draw_marks=bool(draw_marks),
            max_marks=120,
            view_norm=view_norm,
        )

        q_val = max(55, min(95, int(quality or 78)))
        jpeg_buf = io.BytesIO()
        annotated.save(jpeg_buf, "JPEG", quality=q_val)
        jpeg_bytes = jpeg_buf.getvalue()

        explicit_save = bool(str(save_path or "").strip())
        out_path = str(save_path or "").strip() or os.path.join(_get_data_dir(), "live_annotated.jpg")

        def _persist_jpg():
            try:
                os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
                with open(out_path, "wb") as jf:
                    jf.write(jpeg_bytes)
            except Exception:
                pass

        if explicit_save or not include_b64:
            _persist_jpg()
        else:
            threading.Thread(target=_persist_jpg, daemon=True, name="WriteAnnotatedImg").start()

        save_som_marks(marks)

        compact_marks = [
            {
                "id": m["id"],
                "type": m["type"],
                "name": m["name"],
                "center_norm": m["center_norm"],
            }
            for m in marks
        ]
        compact_wins = [
            {"hwnd": w.get("hwnd"), "app": w.get("process"), "title": w.get("title")}
            for w in (wins.get("windows") or [])[:15]
        ]
        res = {
            "success": True,
            "image_path": out_path,
            "annotated_size": [annotated.width, annotated.height],
            "physical_screen": [metrics["width"], metrics["height"]],
            "active_window": {
                "app": metrics.get("active_app", ""),
                "title": metrics.get("active_window_title", ""),
            },
            "marks_count": len(compact_marks),
            "marks": compact_marks,
            "open_windows": compact_wins,
        }
        if view_norm != (0.0, 0.0, 1000.0, 1000.0):
            res["cropped_view_norm"] = [round(v, 1) for v in view_norm]
        if include_b64:
            res["image_b64"] = base64.b64encode(jpeg_bytes).decode("ascii")
            res["mime_type"] = "image/jpeg"
        if uia_err:
            res["uia_note"] = uia_err
        return res
    except Exception as e:
        return {"success": False, "error": str(e)}


def click_mark(mark_id: int, button: str = "left", clicks: int = 1, dry_run: bool = False) -> dict:
    """Clicks the dead center of a numbered Set-of-Mark UI element from the latest inspection."""
    m = resolve_mark(mark_id)
    if not m:
        return {"success": False, "error": f"Unknown mark_id={mark_id}. Run inspect first."}
    nx, ny = m["center_norm"]
    res = click_screen(nx, ny, button=button, clicks=clicks, coord_space="normalized_1000", dry_run=dry_run)
    if res.get("success"):
        res["mark"] = m
    return res


def move_to_mark(mark_id: int, dry_run: bool = False) -> dict:
    """Moves cursor to the center of a Set-of-Mark element ID."""
    m = resolve_mark(mark_id)
    if not m:
        return {"success": False, "error": f"Unknown mark_id={mark_id}. Run inspect first."}
    nx, ny = m["center_norm"]
    res = move_mouse(nx, ny, coord_space="normalized_1000", dry_run=dry_run)
    if res.get("success"):
        res["mark"] = m
    return res


def drag_marks(
    start_id: int,
    end_id: int,
    button: str = "left",
    duration_ms: int = 280,
    hold_ms: int = 60,
    dry_run: bool = False,
) -> dict:
    """Drags from one Set-of-Mark element ID to another (supports drag-and-drop and range selection)."""
    m1 = resolve_mark(start_id)
    m2 = resolve_mark(end_id)
    if not m1 or not m2:
        return {"success": False, "error": f"Invalid mark IDs: start_id={start_id}, end_id={end_id}"}
    res = drag_mouse(
        m1["center_norm"][0],
        m1["center_norm"][1],
        m2["center_norm"][0],
        m2["center_norm"][1],
        button=button,
        duration_ms=duration_ms,
        coord_space="normalized_1000",
        hold_ms=hold_ms,
        dry_run=dry_run,
    )
    if res.get("success"):
        res["start_mark"] = m1
        res["end_mark"] = m2
    return res


def read_clipboard() -> dict:
    """Reads plain Unicode text currently stored in the Windows clipboard."""
    try:
        import pyperclip
        txt = pyperclip.paste() or ""
        return {"success": True, "action": "read_clipboard", "text": txt, "chars": len(txt)}
    except Exception as e:
        return {"success": False, "error": str(e)}


def write_clipboard(
    text: str,
    paste_now: bool = False,
    press_enter: bool = False,
    window_title: str = "",
    process_name: str = "",
    allow_self: bool = False,
) -> dict:
    """Writes text privately to clipboard (excluded from Win+V history) and optionally pastes cleanly."""
    try:
        val = str(text or "")
        if paste_now:
            ok_t, t_err = _prepare_input_target(
                window_title=window_title,
                process_name=process_name,
                allow_self=allow_self,
                dry_run=False,
            )
            if not ok_t:
                return t_err
        if os.name == "nt":
            if not system_context.set_private_clipboard(val):
                import pyperclip
                pyperclip.copy(val)
        else:
            import pyperclip
            pyperclip.copy(val)
        if paste_now:
            time.sleep(0.012)
            press_hotkey("ctrl+v", allow_self=True)
            if press_enter:
                time.sleep(0.02)
                press_hotkey("enter", allow_self=True)
        res = {
            "success": True,
            "action": "write_clipboard",
            "chars": len(val),
            "pasted": bool(paste_now),
            "pressed_enter": bool(paste_now and press_enter),
        }
        if paste_now and os.name == "nt":
            res["foreground_after"] = _foreground_dict()
        return res
    except Exception as e:
        return {"success": False, "error": str(e)}


def select_and_copy(
    start_x: float = None,
    start_y: float = None,
    end_x: float = None,
    end_y: float = None,
    start_id: int = None,
    end_id: int = None,
    coord_space: str = "normalized_1000",
    duration_ms: int = 260,
    dry_run: bool = False,
) -> dict:
    """Drags across screen text (by coordinates or mark IDs), copies with Ctrl+C, and returns text."""
    try:
        if start_id is not None and end_id is not None:
            drag_res = drag_marks(int(start_id), int(end_id), duration_ms=duration_ms, hold_ms=0, dry_run=dry_run)
        elif start_x is not None and start_y is not None and end_x is not None and end_y is not None:
            drag_res = drag_mouse(
                start_x, start_y, end_x, end_y,
                duration_ms=duration_ms, coord_space=coord_space, hold_ms=0, dry_run=dry_run,
            )
        else:
            return {"success": False, "error": "Provide (start_x, start_y, end_x, end_y) or (start_id, end_id)"}
        if not drag_res.get("success"):
            return drag_res
        if dry_run:
            return {"success": True, "dry_run": True, "drag": drag_res, "action": "select_and_copy"}
        time.sleep(0.05)
        press_hotkey("ctrl+c")
        time.sleep(0.08)
        clip = read_clipboard()
        return {
            "success": True,
            "action": "select_and_copy",
            "text": clip.get("text", ""),
            "chars": clip.get("chars", 0),
            "drag": drag_res,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def wait_for_window(
    title_hint: str = "",
    process_hint: str = "",
    timeout_sec: float = 5.0,
    ignore_hwnds: set = None,
    focus_when_found: bool = True,
) -> dict:
    """Polls until a matching or newly opened window appears, restores if minimized, and focuses it."""
    if os.name != "nt" or user32 is None:
        return {"success": False, "error": "Windows desktop required"}

    tq = (title_hint or "").strip().lower()
    pq = (process_hint or "").strip().lower()
    ignored = set(ignore_hwnds or ())
    deadline = time.monotonic() + max(0.3, min(30.0, float(timeout_sec or 5.0)))
    t0 = time.monotonic()

    while time.monotonic() <= deadline:
        windows = (list_open_windows(max_windows=50) or {}).get("windows") or []
        best = None
        best_score = -1
        for w in windows:
            hwnd = int(w.get("hwnd", 0))
            wt = (w.get("title") or "").lower()
            wp = (w.get("process") or "").lower()
            is_new = hwnd not in ignored
            score = 0
            if pq and pq in wp:
                score += 6 if wp.startswith(pq) else 4
            if tq and tq in wt:
                score += 8 if tq == wt else 5
            if not tq and not pq and is_new:
                score += 3
            elif is_new and score > 0:
                score += 4
            if score > best_score and score > 0:
                best_score = score
                best = w

        if best:
            focused_info = None
            if focus_when_found:
                fres = focus_window(hwnd=int(best["hwnd"]))
                focused_info = fres.get("focused") if fres.get("success") else best
            return {
                "success": True,
                "action": "wait_for_window",
                "window": focused_info or best,
                "elapsed_ms": int((time.monotonic() - t0) * 1000),
            }
        time.sleep(0.06)

    return {
        "success": False,
        "error": f"Timed out waiting for window (title='{title_hint}', process='{process_hint}')",
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
    }


def _resolve_windows_app_exe(target: str) -> str:
    """Resolves a bare Windows app name (e.g. 'chrome', 'msedge', 'code') via PATH or App Paths Registry."""
    clean = str(target or "").strip().strip('"')
    if not clean:
        return ""
    if os.path.exists(clean):
        return clean
    found = shutil.which(clean) or (shutil.which(f"{clean}.exe") if not clean.lower().endswith(".exe") else None)
    if found:
        return found
    if os.name == "nt":
        import winreg
        exe_name = clean if clean.lower().endswith(".exe") else f"{clean}.exe"
        subkey = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, subkey) as k:
                    val, _ = winreg.QueryValueEx(k, "")
                    if val and os.path.exists(val):
                        return str(val)
            except OSError:
                continue
    return clean


def _spawn_detached_process(cmd: list):
    """Spawns a GUI executable completely detached from caller console/job objects so it never auto-closes."""
    base_flags = _DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP
    for flags in (base_flags | _CREATE_BREAKAWAY_FROM_JOB, base_flags):
        try:
            return subprocess.Popen(
                cmd,
                close_fds=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
        except OSError:
            continue
    return subprocess.Popen(
        cmd,
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=_NO_WINDOW,
    )


_WINDOWS_URI_ALIASES = {
    "settings": "ms-settings:home",
    "windows settings": "ms-settings:home",
    "sound": "ms-settings:sound",
    "sound settings": "ms-settings:sound",
    "audio settings": "ms-settings:sound",
    "volume mixer": "ms-settings:apps-volume",
    "sound devices": "ms-settings:sound-devices",
    "display settings": "ms-settings:display",
    "wifi settings": "ms-settings:network-wifi",
    "network settings": "ms-settings:network-wifi",
    "bluetooth": "ms-settings:bluetooth",
    "bluetooth settings": "ms-settings:bluetooth",
    "taskbar settings": "ms-settings:taskbar",
}
_START_APPS_CACHE = None


def _resolve_uwp_app_id(target: str) -> str:
    """Resolves Microsoft Store / UWP app names (e.g. 'WhatsApp', 'Unigram', 'Clock') with persistent disk cache (<2ms)."""
    global _START_APPS_CACHE
    clean = str(target or "").strip().lower()
    if not clean or os.name != "nt":
        return ""
    cache_path = os.path.join(_get_data_dir(), "startapps_cache.json")
    if _START_APPS_CACHE is None:
        try:
            if os.path.isfile(cache_path) and (time.time() - os.path.getmtime(cache_path)) < 86400:
                with open(cache_path, "r", encoding="utf-8") as cf:
                    loaded = json.load(cf)
                if isinstance(loaded, list) and loaded:
                    _START_APPS_CACHE = [(str(x[0]), str(x[1])) for x in loaded if isinstance(x, list) and len(x) == 2]
        except Exception:
            pass
    if _START_APPS_CACHE is None:
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Get-StartApps | ConvertTo-Json -Compress"],
                capture_output=True,
                text=True,
                timeout=4.0,
                creationflags=_NO_WINDOW,
            )
            parsed = json.loads(proc.stdout or "[]")
            if isinstance(parsed, dict):
                parsed = [parsed]
            _START_APPS_CACHE = [(str(item.get("Name") or "").strip(), str(item.get("AppID") or "").strip()) for item in (parsed or []) if item.get("AppID")]
            if _START_APPS_CACHE:
                try:
                    tmp = f"{cache_path}.{os.getpid()}.tmp"
                    with open(tmp, "w", encoding="utf-8") as cf:
                        json.dump(_START_APPS_CACHE, cf)
                    os.replace(tmp, cache_path)
                except Exception:
                    pass
        except Exception:
            _START_APPS_CACHE = []
    exact_match = ""
    prefix_match = ""
    partial_match = ""
    for name, app_id in (_START_APPS_CACHE or ()):
        nl = name.lower()
        if nl == clean:
            exact_match = app_id
            break
        if nl.startswith(clean) and not prefix_match:
            prefix_match = app_id
        elif clean in nl and not partial_match:
            partial_match = app_id
    return exact_match or prefix_match or partial_match


def launch_app_and_focus(
    target: str,
    args: str = "",
    title_hint: str = "",
    process_hint: str = "",
    wait_sec: float = 4.5,
    dry_run: bool = False,
) -> dict:
    """Launches a URL, Windows Settings URI, UWP Store app, or desktop executable cleanly and focuses it."""
    raw_target = str(target or "").strip()
    if not raw_target:
        return {"success": False, "error": "Target app, path, or URL is required"}
    raw_args = str(args or "").strip()
    mapped_uri = _WINDOWS_URI_ALIASES.get(raw_target.lower())
    if mapped_uri:
        raw_target = mapped_uri

    is_url = raw_target.lower().startswith(("http://", "https://", "ms-", "mailto:", "spotify:", "shell:"))
    # Infer reasonable title/process hints when caller leaves them blank
    inferred_proc = (process_hint or "").strip()
    inferred_title = (title_hint or "").strip()
    if not inferred_title and ("youtube.com" in raw_target.lower()):
        inferred_title = "YouTube"
    if raw_target.lower().startswith("ms-settings:"):
        if not inferred_title:
            inferred_title = "Settings"
        if not inferred_proc:
            inferred_proc = "ApplicationFrameHost"
    if not inferred_proc and not is_url:
        base_tok = os.path.basename(raw_target).lower()
        if base_tok.endswith(".exe"):
            base_tok = base_tok[:-4]
        inferred_proc = base_tok

    if dry_run:
        return {
            "success": True,
            "action": "launch_app_and_focus",
            "dry_run": True,
            "target": raw_target,
            "args": raw_args,
            "inferred_title_hint": inferred_title,
            "inferred_process_hint": inferred_proc,
        }

    if os.name != "nt":
        return {"success": False, "error": "Windows desktop required"}

    t0 = time.monotonic()
    # <20ms fast-path: if app already has an open window and no args/URL were requested, focus it directly
    if not is_url and not raw_args:
        title_q = inferred_title or (raw_target[:-4] if raw_target.lower().endswith(".exe") else raw_target)
        existing = _resolve_target_window_record(title_query=title_q, process_name=inferred_proc)
        if existing:
            fres = focus_window(hwnd=int(existing["hwnd"]))
            return {
                "success": True,
                "action": "launch_app_and_focus",
                "already_open": True,
                "target": raw_target,
                "window": fres.get("focused") or existing,
                "elapsed_ms": int((time.monotonic() - t0) * 1000),
            }

    before_wins = (list_open_windows(max_windows=50) or {}).get("windows") or []
    before_hwnds = {int(w.get("hwnd", 0)) for w in before_wins}

    try:
        resolved_exe = "" if is_url else _resolve_windows_app_exe(raw_target)
        uwp_app_id = ""
        if not is_url and not raw_args and (not resolved_exe or not os.path.isfile(resolved_exe)):
            uwp_app_id = _resolve_uwp_app_id(raw_target)

        if is_url or (not raw_args and raw_target.lower().endswith((".lnk", ".url"))):
            os.startfile(raw_target)
        elif uwp_app_id:
            if not inferred_title:
                inferred_title = str(target or "").strip()
            inferred_proc = ""
            _spawn_detached_process(["explorer.exe", f"shell:AppsFolder\\{uwp_app_id}"])
        elif resolved_exe and os.path.isfile(resolved_exe):
            cmd = [resolved_exe] + (shlex.split(raw_args, posix=False) if raw_args else [])
            _spawn_detached_process(cmd)
        elif shell32 is not None:
            rc = int(shell32.ShellExecuteW(None, "open", raw_target, raw_args or None, None, 1) or 0)
            if rc <= 32:
                cmd = [raw_target] + (shlex.split(raw_args, posix=False) if raw_args else [])
                _spawn_detached_process(cmd)
        else:
            cmd = [raw_target] + (shlex.split(raw_args, posix=False) if raw_args else [])
            _spawn_detached_process(cmd)
    except Exception as e:
        return {"success": False, "error": f"Failed to launch '{raw_target}': {e}"}

    if wait_sec <= 0:
        return {"success": True, "action": "launch_app_and_focus", "target": raw_target, "elapsed_ms": int((time.monotonic() - t0) * 1000)}

    waited = wait_for_window(
        title_hint=inferred_title,
        process_hint=inferred_proc,
        timeout_sec=float(wait_sec),
        ignore_hwnds=before_hwnds,
        focus_when_found=True,
    )
    if waited.get("success"):
        return {
            "success": True,
            "action": "launch_app_and_focus",
            "target": raw_target,
            "window": waited.get("window"),
            "elapsed_ms": int((time.monotonic() - t0) * 1000),
        }

    # Soft fallback: if already open app opened a new tab (same HWND) or focused cleanly, report live windows
    fg_app, fg_title = system_context.get_fast_foreground_app_info()
    return {
        "success": True,
        "action": "launch_app_and_focus",
        "target": raw_target,
        "window_wait_note": waited.get("error", ""),
        "foreground": {"app": fg_app, "title": fg_title},
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
    }


def _seq_step_wait(step: dict, dry_run: bool = False) -> dict:
    sec = float(step.get("seconds") or 0.0)
    ms = float(step.get("ms") or 0.0)
    delay = max(0.0, sec + ms / 1000.0)
    if not dry_run and delay > 0:
        time.sleep(min(300.0, delay))
    return {"success": True, "action": "wait", "waited_sec": round(delay, 3)}


def _seq_step_click(step: dict, dry_run: bool = False, sticky_window: str = "", sticky_process: str = "") -> dict:
    btn = str(step.get("button") or "left")
    clicks = int(step.get("clicks") or 1)
    act_name = str(step.get("action") or "").lower()
    if act_name == "double_click":
        clicks = 2
    elif act_name == "right_click":
        btn = "right"
    win_t = str(step.get("window_title") or step.get("window") or sticky_window or "")
    proc_n = str(step.get("process") or sticky_process or "")
    mid = step.get("id") if step.get("id") is not None else step.get("mark_id")
    if mid is not None:
        if (win_t or proc_n) and not dry_run:
            focus_window(title_query=win_t, process_name=proc_n)
        return click_mark(int(mid), button=btn, clicks=clicks, dry_run=dry_run)
    if step.get("name"):
        res = click_ui_element(
            str(step.get("name")),
            control_type=str(step.get("control_type") or ""),
            window_title=win_t,
            double_click=(clicks == 2),
            right_click=(btn == "right"),
            dry_run=dry_run,
        )
        if not res.get("success") and step.get("optional"):
            return {**res, "success": True, "skipped_optional": True}
        return res
    if (win_t or proc_n) and not dry_run:
        focus_window(title_query=win_t, process_name=proc_n)
    return click_screen(
        step.get("x", 500),
        step.get("y", 500),
        button=btn,
        clicks=clicks,
        coord_space=str(step.get("coord_space") or "normalized_1000"),
        dry_run=dry_run,
    )


def _seq_step_drag(step: dict, dry_run: bool = False) -> dict:
    sid = step.get("start_id")
    eid = step.get("end_id")
    act_name = str(step.get("action") or "").lower()
    default_hold = 80 if act_name == "drag_drop" else 0
    if sid is not None and eid is not None:
        return drag_marks(
            int(sid),
            int(eid),
            button=str(step.get("button") or "left"),
            duration_ms=int(step.get("duration_ms") or 280),
            hold_ms=int(step.get("hold_ms") if step.get("hold_ms") is not None else default_hold),
            dry_run=dry_run,
        )
    return drag_mouse(
        step["start_x"],
        step["start_y"],
        step["end_x"],
        step["end_y"],
        button=str(step.get("button") or "left"),
        duration_ms=int(step.get("duration_ms") or 260),
        coord_space=str(step.get("coord_space") or "normalized_1000"),
        hold_ms=int(step.get("hold_ms") if step.get("hold_ms") is not None else default_hold),
        dry_run=dry_run,
    )


def _seq_step_scroll(step: dict, dry_run: bool = False) -> dict:
    x, y = step.get("x"), step.get("y")
    mid = step.get("id") if step.get("id") is not None else step.get("mark_id")
    if mid is not None:
        m = resolve_mark(int(mid))
        if not m:
            return {"success": False, "error": f"Unknown mark_id={mid}"}
        x, y = m["center_norm"]
    return scroll_screen(
        delta_y=int(step.get("delta_y") if step.get("delta_y") is not None else -4),
        delta_x=int(step.get("delta_x") or 0),
        x=x,
        y=y,
        coord_space=str(step.get("coord_space") or "normalized_1000"),
        dry_run=dry_run,
    )


def _seq_step_paste(step: dict, dry_run: bool = False, sticky_window: str = "", sticky_process: str = "") -> dict:
    txt = step.get("text")
    enter = bool(step.get("press_enter", False))
    win_t = str(step.get("window_title") or step.get("window") or sticky_window or "")
    proc_n = str(step.get("process") or sticky_process or "")
    allow_s = bool(step.get("allow_self", False))
    if txt is not None and str(txt) != "":
        if dry_run:
            return {"success": True, "action": "paste", "dry_run": True, "chars": len(str(txt))}
        return write_clipboard(
            str(txt),
            paste_now=True,
            press_enter=enter,
            window_title=win_t,
            process_name=proc_n,
            allow_self=allow_s,
        )
    r = press_hotkey("ctrl+v", window_title=win_t, process_name=proc_n, allow_self=allow_s, dry_run=dry_run)
    if r.get("success") and enter and not dry_run:
        time.sleep(0.02)
        press_hotkey("enter", allow_self=True)
    return r


def run_desktop_sequence(
    steps: list,
    stop_on_error: bool = True,
    default_delay_ms: int = 25,
    dry_run: bool = False,
    livetalk_handler=None,
) -> dict:
    """Executes an arbitrarily long sequence of desktop automation steps synchronously with sticky target safety."""
    if not isinstance(steps, list) or not steps:
        return {"success": False, "error": "steps must be a non-empty list"}

    results = []
    last_image_path = ""
    sticky_window = ""
    sticky_process = ""
    t0 = time.monotonic()

    for idx, raw_step in enumerate(steps):
        if isinstance(raw_step, str):
            s_raw = raw_step.strip()
            sep = ":" if ":" in s_raw else (" " if " " in s_raw else "")
            if sep:
                op, arg = s_raw.split(sep, 1)
                op_l = op.strip().lower()
                arg = arg.strip()
                if op_l in ("launch", "open"):
                    raw_step = {"action": "launch", "target": arg}
                elif op_l in ("wait", "sleep"):
                    raw_step = {"action": "wait", "ms": float(arg) if arg.replace(".", "", 1).isdigit() else 300}
                elif op_l == "hotkey":
                    raw_step = {"action": "hotkey", "keys": arg}
                elif op_l in ("focus", "focus_window"):
                    raw_step = {"action": "focus", "title": arg}
                elif op_l == "close":
                    raw_step = {"action": "close_window", "title": arg}
                elif op_l == "type":
                    raw_step = {"action": "type", "text": arg}
                elif op_l == "paste":
                    raw_step = {"action": "paste", "text": arg}
            elif s_raw.lower() in ("inspect", "look", "screenshot", "windows"):
                raw_step = {"action": s_raw.lower()}
        if not isinstance(raw_step, dict):
            res = {"success": False, "error": f"Step {idx} is not an object"}
            results.append({"step": idx, **res})
            if stop_on_error:
                return {"success": False, "completed": idx, "total": len(steps), "results": results, "last_image_path": last_image_path}
            continue

        act = str(raw_step.get("action") or raw_step.get("type") or "").strip().lower()
        if act in ("wait", "sleep"):
            res = _seq_step_wait(raw_step, dry_run=dry_run)
        elif act in ("launch", "open"):
            res = launch_app_and_focus(
                target=str(raw_step.get("target") or raw_step.get("url") or raw_step.get("app") or ""),
                args=str(raw_step.get("args") or ""),
                title_hint=str(raw_step.get("title_hint") or raw_step.get("title") or ""),
                process_hint=str(raw_step.get("process_hint") or raw_step.get("process") or ""),
                wait_sec=float(raw_step.get("wait_sec") if raw_step.get("wait_sec") is not None else 4.5),
                dry_run=dry_run,
            )
            w_info = res.get("window") if isinstance(res.get("window"), dict) else {}
            if w_info.get("process") or w_info.get("title"):
                sticky_process = str(w_info.get("process") or sticky_process)
                sticky_window = str(w_info.get("title") or sticky_window)
            elif raw_step.get("title_hint") or raw_step.get("title"):
                sticky_window = str(raw_step.get("title_hint") or raw_step.get("title"))
        elif act in ("focus", "focus_window"):
            sticky_window = str(raw_step.get("title") or raw_step.get("title_hint") or sticky_window or "")
            sticky_process = str(raw_step.get("process") or sticky_process or "")
            res = focus_window(
                title_query=sticky_window,
                process_name=sticky_process,
                hwnd=int(raw_step.get("hwnd") or 0),
            )
        elif act == "wait_for_window":
            res = wait_for_window(
                title_hint=str(raw_step.get("title") or raw_step.get("title_hint") or ""),
                process_hint=str(raw_step.get("process") or ""),
                timeout_sec=float(raw_step.get("timeout_sec") or 6.0),
                focus_when_found=bool(raw_step.get("focus", True)),
            )
        elif act in ("inspect", "look", "screenshot"):
            if dry_run:
                res = {"success": True, "action": "inspect", "dry_run": True}
            else:
                res = capture_annotated_screen(
                    window_title_filter=str(raw_step.get("title") or sticky_window or ""),
                    save_path=str(raw_step.get("save_path") or ""),
                    draw_grid=bool(raw_step.get("draw_grid", True)),
                    draw_marks=bool(raw_step.get("draw_marks", True)),
                    include_uia=bool(raw_step.get("include_uia", True)),
                    include_b64=bool(raw_step.get("include_b64", False)),
                    window_only=bool(raw_step.get("window_only", False)),
                    quality=int(raw_step.get("quality") or 78),
                )
                if res.get("image_path"):
                    last_image_path = res["image_path"]
        elif act == "elements":
            if dry_run:
                res = {"success": True, "action": "elements", "dry_run": True, "elements": []}
            else:
                res = get_ui_elements(
                    max_elements=int(raw_step.get("max_elements") or 120),
                    window_title_filter=str(raw_step.get("window_title") or raw_step.get("title") or sticky_window or ""),
                    timeout_sec=float(raw_step.get("timeout_sec") or 1.2),
                    include_text=bool(raw_step.get("include_text", False)),
                )
        elif act in ("click", "double_click", "right_click"):
            if raw_step.get("window_title") or raw_step.get("window"):
                sticky_window = str(raw_step.get("window_title") or raw_step.get("window"))
            if raw_step.get("process"):
                sticky_process = str(raw_step.get("process"))
            res = _seq_step_click(raw_step, dry_run=dry_run, sticky_window=sticky_window, sticky_process=sticky_process)
            fg_a = res.get("foreground_after") if isinstance(res.get("foreground_after"), dict) else {}
            if fg_a.get("app") and not _is_antigravityflow_window(fg_a.get("app"), fg_a.get("title")):
                sticky_process = str(fg_a.get("app"))
        elif act == "move":
            mid = raw_step.get("id") if raw_step.get("id") is not None else raw_step.get("mark_id")
            if mid is not None:
                res = move_to_mark(int(mid), dry_run=dry_run)
            else:
                res = move_mouse(raw_step["x"], raw_step["y"], coord_space=str(raw_step.get("coord_space") or "normalized_1000"), dry_run=dry_run)
        elif act in ("drag", "drag_drop"):
            res = _seq_step_drag(raw_step, dry_run=dry_run)
        elif act == "select_and_copy":
            res = select_and_copy(
                start_x=raw_step.get("start_x"),
                start_y=raw_step.get("start_y"),
                end_x=raw_step.get("end_x"),
                end_y=raw_step.get("end_y"),
                start_id=raw_step.get("start_id"),
                end_id=raw_step.get("end_id"),
                coord_space=str(raw_step.get("coord_space") or "normalized_1000"),
                duration_ms=int(raw_step.get("duration_ms") or 260),
                dry_run=dry_run,
            )
        elif act == "scroll":
            if (sticky_window or sticky_process) and not (raw_step.get("window_title") or raw_step.get("window")) and not dry_run:
                focus_window(title_query=sticky_window, process_name=sticky_process)
            res = _seq_step_scroll(raw_step, dry_run=dry_run)
        elif act == "type":
            res = type_text(
                str(raw_step.get("text") or ""),
                press_enter=bool(raw_step.get("press_enter", False)),
                clear_first=bool(raw_step.get("clear_first", False)),
                window_title=str(raw_step.get("window_title") or raw_step.get("window") or sticky_window or ""),
                process_name=str(raw_step.get("process") or sticky_process or ""),
                allow_self=bool(raw_step.get("allow_self", False)),
                dry_run=dry_run,
            )
        elif act == "paste":
            res = _seq_step_paste(raw_step, dry_run=dry_run, sticky_window=sticky_window, sticky_process=sticky_process)
        elif act == "copy":
            if dry_run:
                res = {"success": True, "action": "copy", "dry_run": True}
            else:
                r = press_hotkey(
                    "ctrl+c",
                    window_title=str(raw_step.get("window_title") or raw_step.get("window") or sticky_window or ""),
                    process_name=str(raw_step.get("process") or sticky_process or ""),
                    allow_self=bool(raw_step.get("allow_self", False)),
                )
                time.sleep(0.03)
                clip = read_clipboard()
                res = {"success": bool(r.get("success")), "text": clip.get("text", ""), "chars": clip.get("chars", 0)}
                if not r.get("success") and r.get("error"):
                    res["error"] = r["error"]
        elif act == "hotkey":
            hk_val = raw_step.get("keys") if raw_step.get("keys") is not None else (raw_step.get("hotkey") if raw_step.get("hotkey") is not None else raw_step.get("key"))
            res = press_hotkey(
                hk_val,
                window_title=str(raw_step.get("window_title") or raw_step.get("window") or sticky_window or ""),
                process_name=str(raw_step.get("process") or sticky_process or ""),
                allow_self=bool(raw_step.get("allow_self", False)),
                dry_run=dry_run,
                force=bool(raw_step.get("force", False)),
            )
        elif act in ("close_window", "close_app"):
            res = close_window(
                title_query=str(raw_step.get("title") or raw_step.get("title_hint") or raw_step.get("window") or ""),
                process_name=str(raw_step.get("process") or ""),
                hwnd=int(raw_step.get("hwnd") or 0),
                dry_run=dry_run,
            )
        elif act == "media":
            res = media_control(
                command=str(raw_step.get("command") or raw_step.get("key") or "play_pause"),
                dry_run=dry_run,
            )
        elif act in ("sound", "audio", "volume"):
            res = system_sound(
                action=str(raw_step.get("subaction") or raw_step.get("command") or "status"),
                level=raw_step.get("level"),
                delta=raw_step.get("delta"),
                device=str(raw_step.get("device") or ""),
                flow=str(raw_step.get("flow") or "output"),
                app=str(raw_step.get("app") or ""),
                dry_run=dry_run,
            )
        elif act in ("system", "os", "brightness", "theme", "panel"):
            subact = str(raw_step.get("subaction") or raw_step.get("command") or ("set_brightness" if act == "brightness" else act))
            res = system_control(
                action=subact,
                level=raw_step.get("level"),
                delta=raw_step.get("delta"),
                panel=str(raw_step.get("panel") or ""),
                window_title=str(raw_step.get("window_title") or raw_step.get("title") or ""),
                dry_run=dry_run,
            )
        elif act in ("end_call", "end_livetalk", "livetalk_end", "new_chat"):
            lt_cmd = "new_chat" if act == "new_chat" else str(raw_step.get("command") or "end")
            if dry_run:
                res = {"success": True, "action": act, "dry_run": True}
            elif callable(livetalk_handler):
                res = livetalk_handler(lt_cmd, raw_step)
            else:
                res = {"success": False, "error": "LiveTalk handler unavailable outside daemon."}
        elif act == "windows":
            res = list_open_windows(max_windows=int(raw_step.get("max_windows") or 25))
        elif act == "read_clipboard":
            res = {"success": True, "action": "read_clipboard", "dry_run": True} if dry_run else read_clipboard()
        elif act in ("camera", "webcam"):
            res = {"success": True, "action": "camera", "dry_run": True} if dry_run else capture_camera_snapshot(
                save_path=str(raw_step.get("save_path") or ""),
                prefer_index=int(raw_step.get("prefer_index") if raw_step.get("prefer_index") is not None else -1),
            )
            if res.get("image_path"):
                last_image_path = res["image_path"]
        else:
            res = {"success": False, "error": f"Unsupported sequence action '{act}'"}

        results.append({"step": idx, "action": act, **res})
        if not res.get("success") and stop_on_error:
            return {
                "success": False,
                "completed": idx,
                "total": len(steps),
                "elapsed_ms": int((time.monotonic() - t0) * 1000),
                "last_image_path": last_image_path,
                "results": results,
            }
        step_delay = int(raw_step.get("delay_ms") if raw_step.get("delay_ms") is not None else default_delay_ms)
        if not dry_run and step_delay > 0 and idx < len(steps) - 1 and act not in ("wait", "sleep"):
            time.sleep(min(5.0, step_delay / 1000.0))

    return {
        "success": all(r.get("success") for r in results),
        "completed": len(results),
        "total": len(steps),
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
        "last_image_path": last_image_path,
        "results": results,
    }


def capture_camera_snapshot(save_path: str = "", prefer_index: int = -1, dry_run: bool = False) -> dict:
    """Captures a live webcam frame via AntigravityFlow UI WebRTC probe, auto-skipping black/shuttered webcams."""
    if dry_run:
        return {"success": True, "action": "camera", "dry_run": True, "prefer_index": int(prefer_index)}

    import urllib.error
    import urllib.request

    data_dir = _get_data_dir()
    out_path = str(save_path or "").strip() or os.path.join(data_dir, "live_camera.jpg")
    tok = (os.environ.get("ANTIGRAVITYFLOW_BRIDGE_TOKEN") or "").strip()
    if not tok:
        tok_file = os.path.join(data_dir, "bridge.token")
        if os.path.isfile(tok_file):
            try:
                with open(tok_file, "r", encoding="utf-8") as f:
                    tok = f.read().strip()
            except OSError:
                tok = ""

    payload = json.dumps({
        "action": "capture-camera",
        "prefer_index": int(prefer_index if prefer_index is not None else -1),
        "save_path": out_path,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if tok:
        headers["X-AntigravityFlow-Token"] = tok

    req = urllib.request.Request("http://127.0.0.1:48199", data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=18.0) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw or "{}")
        if isinstance(parsed, dict):
            return parsed
        return {"success": False, "error": "Invalid response from camera capture bridge."}
    except urllib.error.HTTPError as he:
        try:
            err_body = json.loads(he.read().decode("utf-8", errors="replace") or "{}")
            return err_body if isinstance(err_body, dict) else {"success": False, "error": f"Camera HTTP {he.code}"}
        except Exception:
            return {"success": False, "error": f"Camera HTTP {he.code}"}
    except Exception as e:
        return {"success": False, "error": f"Webcam bridge unavailable: {e}"}
