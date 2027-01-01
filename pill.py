import ctypes
from ctypes import wintypes
import math
import os
import queue
import sys
import threading
import time
import tkinter as tk
from PIL import Image, ImageDraw, ImageFont, ImageTk

_MONITOR_DEFAULTTONEAREST = 2
_LWA_COLORKEY = 0x00000001
_LWA_ALPHA = 0x00000002

_ACCENT_PALETTES = {
    "gold": {
        "rim": (217, 163, 62, 240),
        "glow": (245, 180, 55),
        "bar": (245, 188, 52, 248),
        "btn": (245, 158, 11, 255),
        "btn_hover": (251, 191, 36, 255),
        "muted": (175, 155, 110, 210),
        "guide": (65, 52, 26, 150),
    },
    "emerald": {
        "rim": (16, 185, 129, 240),
        "glow": (52, 211, 153),
        "bar": (52, 211, 153, 248),
        "btn": (16, 185, 129, 255),
        "btn_hover": (52, 211, 153, 255),
        "muted": (110, 195, 165, 210),
        "guide": (20, 62, 48, 150),
    },
    "cyan": {
        "rim": (6, 182, 212, 240),
        "glow": (34, 211, 238),
        "bar": (56, 216, 242, 248),
        "btn": (8, 145, 178, 255),
        "btn_hover": (34, 211, 238, 255),
        "muted": (125, 195, 215, 210),
        "guide": (20, 54, 68, 150),
    },
    "violet": {
        "rim": (168, 85, 247, 245),
        "glow": (192, 132, 252),
        "bar": (196, 138, 255, 248),
        "btn": (147, 51, 234, 255),
        "btn_hover": (168, 85, 247, 255),
        "muted": (185, 140, 245, 210),
        "guide": (52, 24, 78, 150),
    },
    "rose": {
        "rim": (244, 63, 94, 240),
        "glow": (251, 113, 133),
        "bar": (251, 113, 133, 248),
        "btn": (225, 29, 72, 255),
        "btn_hover": (244, 63, 94, 255),
        "muted": (215, 135, 150, 210),
        "guide": (68, 22, 34, 150),
    },
}


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def _get_work_area_and_scale(hwnd=None, point=None, follow_focus=True):
    """Returns ((work_left, work_top, work_right, work_bottom), dpi_scale) for the active monitor."""
    default_rect = (0, 0, 1920, 1040)
    try:
        user32 = ctypes.windll.user32
        tx = None
        ty = None
        if point is not None:
            tx, ty = int(point[0]), int(point[1])
        elif follow_focus:
            fg = user32.GetForegroundWindow()
            if fg and fg != hwnd:
                fg_rect = _RECT()
                if user32.GetWindowRect(fg, ctypes.byref(fg_rect)):
                    if fg_rect.right > fg_rect.left and fg_rect.bottom > fg_rect.top:
                        tx = (fg_rect.left + fg_rect.right) // 2
                        ty = (fg_rect.top + fg_rect.bottom) // 2
        if tx is None or ty is None:
            pt = wintypes.POINT()
            if user32.GetCursorPos(ctypes.byref(pt)):
                tx, ty = pt.x, pt.y
            else:
                tx, ty = 0, 0

        pt_lookup = wintypes.POINT(tx, ty)
        hmon = user32.MonitorFromPoint(pt_lookup, _MONITOR_DEFAULTTONEAREST)
        work_rect = default_rect
        if hmon:
            mi = _MONITORINFO()
            mi.cbSize = ctypes.sizeof(_MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                work_rect = (
                    int(mi.rcWork.left),
                    int(mi.rcWork.top),
                    int(mi.rcWork.right),
                    int(mi.rcWork.bottom),
                )

        dpi = 96
        if hwnd:
            try:
                aware_fn = getattr(user32, "IsWindow", None)
                get_dpi_win = getattr(user32, "GetDpiForWindow", None)
                if aware_fn and get_dpi_win and aware_fn(hwnd):
                    wdpi = int(get_dpi_win(hwnd) or 96)
                    if wdpi >= 96:
                        dpi = wdpi
            except Exception:
                pass
        dpi_scale = max(1.0, min(2.5, dpi / 96.0))
        return work_rect, dpi_scale
    except Exception:
        return default_rect, 1.0


def _load_ui_font(pixel_size: int):
    px = max(10, int(round(pixel_size)))
    win_fonts = os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts")
    for fname in ("seguisb.ttf", "segoeui.ttf", "arial.ttf"):
        fpath = os.path.join(win_fonts, fname)
        if os.path.exists(fpath):
            try:
                return ImageFont.truetype(fpath, px)
            except Exception:
                pass
    try:
        return ImageFont.load_default()
    except Exception:
        return None


class FloatingPill:
    def __init__(self, on_cancel=None, on_confirm=None, on_idle_click=None, is_recording_fn=None, on_system_shutdown=None, on_position_changed=None, on_toast_click=None):
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes('-topmost', True)

        self.TRANS_COLOR = "#000001"
        self.root.config(bg=self.TRANS_COLOR)
        self.root.attributes('-transparentcolor', self.TRANS_COLOR)

        self._tk_thread_id = threading.get_ident()
        self._ui_queue = queue.SimpleQueue()
        self._audio_lock = threading.Lock()
        self._hide_gen = 0
        self._preview_gen = 0
        self._font_cache = {}
        self._measure_draw = None
        self._non_recording_ticks = 0

        self.target_hwnd = None
        self._caption_win = None
        self._caption_canvas = None
        self._caption_hwnd = None
        self._caption_photo = None
        self._caption_dims = (0, 0)
        self._caption_img_id = None
        self._caption_visible = False
        self._caption_dirty = False
        self._caption_w = 180
        self._caption_h = 34

        self._ui_scale = 1.0
        self.SCALE = 4  # 4x supersampling for crisp edges
        self.mode = "toggle"          # "toggle" | "ptt"
        self.state = "idle"           # "idle" | "recording" | "processing" | "toast"
        self.session_type = "dictate" # "dictate" | "ai"
        self.toast_variant = "success"
        self._user_dragged = False
        self._preview_active = False

        # Customization options
        self.visibility_mode = "active_only"  # "active_only" | "always" | "hidden"
        self.layout_mode = "vertical"         # "vertical" | "horizontal"
        self.user_scale = 1.0
        self.text_size = 11
        self.show_text = False
        self.opacity = 0.95
        self.blur_amount = 35                 # 0..100
        self.sensitivity = 1.2
        self.accent_name = "gold"
        self.position_edge = "right"          # "right" | "left" | "bottom" | "top"
        self.hide_from_capture = False

        # Live side transcription & auto-orient drag preferences
        self.show_transcript = True
        self.transcript_size = 12
        self.transcript_opacity = 0.58
        self.transcript_max_width = 320
        self.auto_orient_on_drag = True
        self.custom_x = -1
        self.custom_y = -1

        self.width = 32
        self.height = 108
        self.x = 0
        self.y = 0

        try:
            self.root.update_idletasks()
            hwnd = self.root.winfo_id()
            user32 = ctypes.windll.user32
            parent_hwnd = user32.GetParent(hwnd)
            self.target_hwnd = parent_hwnd if parent_hwnd else hwnd

            GWL_EXSTYLE = -20
            WS_EX_NOACTIVATE = 0x08000000
            WS_EX_TOOLWINDOW = 0x00000080

            GetWindowLongPtr = getattr(user32, 'GetWindowLongPtrW', user32.GetWindowLongW)
            SetWindowLongPtr = getattr(user32, 'SetWindowLongPtrW', user32.SetWindowLongW)
            self._configure_noactivate_win32_apis(user32, GetWindowLongPtr, SetWindowLongPtr)
            cur_style = GetWindowLongPtr(self.target_hwnd, GWL_EXSTYLE)
            SetWindowLongPtr(self.target_hwnd, GWL_EXSTYLE, cur_style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
            self._flush_noactivate_frame(user32, self.target_hwnd)
            self._install_session_shutdown_hook(user32, GetWindowLongPtr, SetWindowLongPtr)
        except Exception:
            pass

        self.on_cancel = on_cancel
        self.on_confirm = on_confirm
        self.on_idle_click = on_idle_click
        self.on_system_shutdown = on_system_shutdown
        self.on_position_changed = on_position_changed
        self.on_toast_click = on_toast_click
        self.is_recording_fn = is_recording_fn

        # Real-time linear voice intensity & frequency band state (zero fake sine wave)
        self.volume_level = 0.0
        self.smoothed_vol = 0.0
        self._raw_bands = [0.0] * 7
        self.smoothed_bands = [0.0] * 7
        self.anim_phase = 0.0
        self.hover_cancel = False
        self.hover_confirm = False

        self._drag_start_x = 0
        self._drag_start_y = 0
        self._drag_grab_rx = 0.5
        self._drag_grab_ry = 0.5
        self._click_press_screen = (0, 0)
        self._did_drag = False

        self.canvas = tk.Canvas(
            self.root,
            width=self.width,
            height=self.height,
            bg=self.TRANS_COLOR,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill='both', expand=True)

        self.canvas.bind('<ButtonPress-1>', self._on_click)
        self.canvas.bind('<B1-Motion>', self._on_drag)
        self.canvas.bind('<ButtonRelease-1>', self._on_release)
        self.canvas.bind('<Motion>', self._on_hover)

        self.photo_img = None
        self._photo_dims = (0, 0)
        self._canvas_img_id = None
        self.is_visible = False
        self.anim_job = None
        self._pump_job = None
        self.text = ""
        self.live_caption = ""
        self.full_live_transcript = ""
        self._last_active_time = time.time()
        self._show_time = time.time()

        self._init_caption_window()
        self._apply_window_alpha()
        self._apply_capture_affinity()
        self._sync_geometry_for_active_monitor(recenter_if_unpositioned=True)
        self._pump_ui_queue()

    @staticmethod
    def _configure_noactivate_win32_apis(user32, get_long_ptr, set_long_ptr):
        """Sets 64-bit-safe signatures for non-activating Win32 window calls."""
        if os.name != "nt":
            return
        try:
            get_long_ptr.argtypes = [wintypes.HWND, ctypes.c_int]
            get_long_ptr.restype = ctypes.c_ssize_t
            set_long_ptr.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            set_long_ptr.restype = ctypes.c_void_p
            user32.SetWindowPos.argtypes = [
                wintypes.HWND,
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.UINT,
            ]
            user32.SetWindowPos.restype = wintypes.BOOL
            user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.ShowWindow.restype = wintypes.BOOL
        except Exception:
            pass

    @staticmethod
    def _flush_noactivate_frame(user32, hwnd):
        if os.name != "nt" or not hwnd:
            return
        try:
            HWND_TOPMOST = wintypes.HWND(-1)
            SWP_NOSIZE = 0x0001
            SWP_NOMOVE = 0x0002
            SWP_NOACTIVATE = 0x0010
            SWP_FRAMECHANGED = 0x0020
            user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
        except Exception:
            pass

    @staticmethod
    def _show_hwnd_noactivate(hwnd):
        """Shows a topmost Win32 window without stealing keyboard or foreground focus."""
        if os.name != "nt" or not hwnd:
            return False
        try:
            user32 = ctypes.windll.user32
            SW_SHOWNOACTIVATE = 4
            HWND_TOPMOST = wintypes.HWND(-1)
            SWP_NOSIZE = 0x0001
            SWP_NOMOVE = 0x0002
            SWP_NOACTIVATE = 0x0010
            SWP_SHOWWINDOW = 0x0040
            user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )
            return True
        except Exception:
            return False

    @staticmethod
    def _hide_hwnd(hwnd):
        """Explicitly hides a Win32 window even if Tk's internal state remained 'withdrawn'."""
        if os.name != "nt" or not hwnd:
            return
        try:
            ctypes.windll.user32.ShowWindow(hwnd, 0)  # SW_HIDE
        except Exception:
            pass

    def _install_session_shutdown_hook(self, user32, get_long_ptr, set_long_ptr):
        """Accepts WM_QUERYENDSESSION immediately and refuses click activation (WM_MOUSEACTIVATE -> MA_NOACTIVATE)."""
        self._wndproc_ref = None
        self._orig_wndproc = None
        self._endsession_dispatched = False
        if not self.target_hwnd or os.name != "nt":
            return
        try:
            GWLP_WNDPROC = -4
            WM_QUERYENDSESSION = 0x0011
            WM_ENDSESSION = 0x0016
            WM_MOUSEACTIVATE = 0x0021
            MA_NOACTIVATE = 3
            WNDPROC_T = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
            user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.CallWindowProcW.restype = ctypes.c_ssize_t
            set_long_ptr.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            set_long_ptr.restype = ctypes.c_void_p
            get_long_ptr.argtypes = [wintypes.HWND, ctypes.c_int]
            get_long_ptr.restype = ctypes.c_void_p

            orig_proc = get_long_ptr(self.target_hwnd, GWLP_WNDPROC)
            if not orig_proc:
                return

            def _wnd_proc(hwnd, msg, wparam, lparam):
                if msg == WM_MOUSEACTIVATE:
                    return MA_NOACTIVATE
                if msg == WM_QUERYENDSESSION:
                    return 1
                if msg == WM_ENDSESSION:
                    if wparam and not self._endsession_dispatched:
                        self._endsession_dispatched = True
                        cb = getattr(self, "on_system_shutdown", None)
                        if callable(cb):
                            threading.Thread(target=cb, daemon=True, name="OSShutdown").start()
                    return 0
                return user32.CallWindowProcW(orig_proc, hwnd, msg, wparam, lparam)

            cb_ref = WNDPROC_T(_wnd_proc)
            self._orig_wndproc = orig_proc
            self._wndproc_ref = cb_ref
            set_long_ptr(self.target_hwnd, GWLP_WNDPROC, ctypes.cast(cb_ref, ctypes.c_void_p))
        except Exception:
            pass

    def _run_on_ui(self, fn):
        if threading.get_ident() == self._tk_thread_id:
            try:
                fn()
            except Exception:
                pass
        else:
            self._ui_queue.put((0, fn))

    def _pump_ui_queue(self):
        try:
            for _ in range(64):
                try:
                    delay_ms, cb = self._ui_queue.get_nowait()
                except queue.Empty:
                    break
                try:
                    if delay_ms and delay_ms > 0:
                        if self.root and self.root.winfo_exists():
                            self.root.after(int(delay_ms), cb)
                    else:
                        cb()
                except Exception:
                    pass
        except Exception:
            pass
        try:
            if self.root and self.root.winfo_exists():
                self._pump_job = self.root.after(28, self._pump_ui_queue)
        except Exception:
            pass

    def safe_after(self, delay_ms, callback):
        try:
            if threading.get_ident() == self._tk_thread_id:
                if self.root and self.root.winfo_exists():
                    return self.root.after(max(0, int(delay_ms)), callback)
            else:
                self._ui_queue.put((max(0, int(delay_ms)), callback))
        except Exception:
            pass
        return None

    def _init_caption_window(self):
        """Creates the separate faint, click-through live transcription overlay beside the bar."""
        try:
            win = tk.Toplevel(self.root)
            win.overrideredirect(True)
            win.attributes('-topmost', True)
            win.config(bg=self.TRANS_COLOR)
            win.attributes('-transparentcolor', self.TRANS_COLOR)
            win.withdraw()
            canv = tk.Canvas(
                win,
                width=self._caption_w,
                height=self._caption_h,
                bg=self.TRANS_COLOR,
                highlightthickness=0,
                bd=0,
            )
            canv.pack(fill='both', expand=True)
            win.update_idletasks()
            hwnd = win.winfo_id()
            user32 = ctypes.windll.user32
            parent_hwnd = user32.GetParent(hwnd)
            cap_hwnd = parent_hwnd if parent_hwnd else hwnd
            GWL_EXSTYLE = -20
            WS_EX_NOACTIVATE = 0x08000000
            WS_EX_TOOLWINDOW = 0x00000080
            WS_EX_TRANSPARENT = 0x00000020
            GetWindowLongPtr = getattr(user32, 'GetWindowLongPtrW', user32.GetWindowLongW)
            SetWindowLongPtr = getattr(user32, 'SetWindowLongPtrW', user32.SetWindowLongW)
            self._configure_noactivate_win32_apis(user32, GetWindowLongPtr, SetWindowLongPtr)
            cur_style = GetWindowLongPtr(cap_hwnd, GWL_EXSTYLE)
            SetWindowLongPtr(
                cap_hwnd,
                GWL_EXSTYLE,
                cur_style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT,
            )
            self._flush_noactivate_frame(user32, cap_hwnd)
            self._caption_win = win
            self._caption_canvas = canv
            self._caption_hwnd = cap_hwnd
        except Exception:
            self._caption_win = None
            self._caption_canvas = None
            self._caption_hwnd = None

    def _apply_window_alpha(self):
        """Applies opacity alongside colorkey transparency using Win32 LWA_COLORKEY | LWA_ALPHA."""
        if self.target_hwnd:
            try:
                alpha_byte = max(60, min(255, int(round(self.opacity * 255.0))))
                # #000001 -> RGB(0, 0, 1) -> Win32 COLORREF = 0x00010000
                ctypes.windll.user32.SetLayeredWindowAttributes(
                    self.target_hwnd,
                    0x00010000,
                    alpha_byte,
                    _LWA_COLORKEY | _LWA_ALPHA,
                )
            except Exception:
                try:
                    self.root.attributes('-alpha', self.opacity)
                except Exception:
                    pass
        if self._caption_hwnd:
            try:
                cap_alpha = max(45, min(245, int(round(self.transcript_opacity * 255.0))))
                ctypes.windll.user32.SetLayeredWindowAttributes(
                    self._caption_hwnd,
                    0x00010000,
                    cap_alpha,
                    _LWA_COLORKEY | _LWA_ALPHA,
                )
            except Exception:
                try:
                    if self._caption_win:
                        self._caption_win.attributes('-alpha', self.transcript_opacity)
                except Exception:
                    pass

    def _apply_capture_affinity(self):
        self.set_display_affinity(self.hide_from_capture)

    def _effective_scale(self) -> float:
        return max(0.75, min(2.5, self._ui_scale * self.user_scale))

    def _should_render_label(self) -> bool:
        if self.state == "toast" and (self.text or "").strip():
            return True
        if self.layout_mode == "horizontal":
            return True
        return bool(self.show_text)

    def _status_label_text(self) -> str:
        if self.state == "toast":
            return (self.text or "Done").strip()
        if self._preview_active:
            return "Preview"
        if self.state == "processing":
            return "AI..." if self.session_type == "ai" else "Working..."
        if self.state == "recording":
            if self.live_caption:
                return self.live_caption
            return "Listening"
        if self.state == "idle":
            return "Ready"
        return ""

    def _get_label_font_px(self, eff_scale: float) -> int:
        return max(12, int(round(self.text_size * self.SCALE * eff_scale * 0.94)))

    def _get_measure_draw(self):
        if self._measure_draw is None:
            dummy = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
            self._measure_draw = ImageDraw.Draw(dummy)
        return self._measure_draw

    def _measure_text_unscaled(self, text: str, eff_scale: float) -> int:
        if not text:
            return 0
        fnt = self._get_font(self._get_label_font_px(eff_scale))
        if fnt is not None:
            try:
                bbox = self._get_measure_draw().textbbox((0, 0), text, font=fnt)
                px_w = max(0.0, float(bbox[2] - bbox[0]))
                if px_w > 0:
                    return max(10, int(math.ceil(px_w / float(self.SCALE))))
            except Exception:
                pass
        txt_px = max(9, min(18, int(round(self.text_size))))
        return max(14, int(math.ceil(len(text) * txt_px * eff_scale * 0.68)))

    def _fit_label_for_max_width(self, lbl_str: str, eff_scale: float, max_text_w: int) -> str:
        s = str(lbl_str or "")
        if not s or max_text_w <= 0:
            return s
        if self._measure_text_unscaled(s, eff_scale) <= max_text_w:
            return s
        ell = "..."
        lo, hi = 1, len(s)
        best = ell
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = s[:mid].rstrip() + ell
            if self._measure_text_unscaled(cand, eff_scale) <= max_text_w:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        return best

    def _horiz_label_layout_metrics(self, eff_scale: float, mode: str, h: int, show_lbl: bool, lbl_str: str):
        S = self.SCALE * eff_scale
        pad = max(2, int(round(1.5 * S)))
        is_toggle_active = (mode == "toggle" and self.state in ("recording", "processing"))
        left_x = pad + int(round(11 * S))
        inner_l = left_x + (int(round(14 * S)) if is_toggle_active else 0)
        bars_offset = 14 if self.state in ("processing", "toast") else 22
        bars_cx = inner_l + int(round(bars_offset * S))
        ind_right = bars_cx + int(round((12 if self.state in ("processing", "toast") else 18) * S))
        tx = ind_right + int(round(6 * S))
        tx_unscaled = int(math.ceil(tx / float(self.SCALE)))
        if is_toggle_active:
            right_reserve = max(26, int(math.ceil(28 * eff_scale)))
        else:
            right_reserve = max(16, int(math.ceil(max(16 * eff_scale, 0.42 * h))))
        return tx, tx_unscaled, bars_cx, right_reserve

    def _compute_dimensions(self, eff_scale: float, mode: str):
        show_lbl = self._should_render_label()
        txt_px = max(9, min(18, int(round(self.text_size))))
        lbl_str = self._status_label_text() if show_lbl else ""

        if self.layout_mode == "horizontal":
            base_w = 132 if mode == "toggle" else 92
            h = max(28, int(round(max(34, txt_px + 20) * eff_scale)))
            if show_lbl and lbl_str:
                _, tx_unscaled, _, right_reserve = self._horiz_label_layout_metrics(eff_scale, mode, h, show_lbl, lbl_str)
                max_w_cap = int(round(460 * max(1.0, eff_scale * 0.85)))
                max_text_w = max(48, max_w_cap - tx_unscaled - right_reserve)
                fitted = self._fit_label_for_max_width(lbl_str, eff_scale, max_text_w)
                meas_w = self._measure_text_unscaled(fitted, eff_scale)
                w = max(int(round(base_w * eff_scale)), min(max_w_cap, tx_unscaled + meas_w + right_reserve))
            else:
                w = max(96, min(360, int(round(base_w * eff_scale))))
            return w, h

        # Vertical layout: keep capsule sleek even if expanded for label
        base_h = 104 if (mode == "toggle" and self.state != "idle") else 64
        h = max(48, int(round(base_h * eff_scale)))
        base_w = max(28, int(round(32 * eff_scale)))
        if show_lbl and lbl_str:
            tx_unscaled = int(math.ceil(42 * eff_scale))
            right_reserve = max(18, int(math.ceil(18 * eff_scale)))
            max_w_cap = int(round(400 * max(1.0, eff_scale * 0.85)))
            max_text_w = max(48, max_w_cap - tx_unscaled - right_reserve)
            fitted = self._fit_label_for_max_width(lbl_str, eff_scale, max_text_w)
            meas_w = self._measure_text_unscaled(fitted, eff_scale)
            w = max(int(round(124 * eff_scale)), min(max_w_cap, tx_unscaled + meas_w + right_reserve))
            h = max(int(round(88 * eff_scale)) if (mode == "toggle" and self.state != "idle") else h, int(round((txt_px + 26) * eff_scale)))
        else:
            w = base_w
        return w, h

    def _clamp_to_rect(self, x: int, y: int, w: int, h: int, work_rect):
        wl, wt, wr, wb = work_rect
        max_x = max(wl, wr - w)
        max_y = max(wt, wb - h)
        return max(wl, min(max_x, int(x))), max(wt, min(max_y, int(y)))

    def _edge_anchor_coords(self, work_rect, w: int, h: int, scale: float):
        wl, wt, wr, wb = work_rect
        margin = max(14, int(round(20 * scale)))
        edge = (self.position_edge or "right").lower()
        if edge == "left":
            return wl + margin, wt + ((wb - wt) - h) // 2
        if edge == "bottom":
            return wl + ((wr - wl) - w) // 2, wb - h - margin
        if edge == "top":
            return wl + ((wr - wl) - w) // 2, wt + margin
        return wr - w - margin, wt + ((wb - wt) - h) // 2

    def _infer_edge_for_point(self, cx: int, cy: int, work_rect):
        """Infers nearest screen side and natural orientation: left/right -> vertical, top/bottom -> horizontal."""
        wl, wt, wr, wb = work_rect
        work_w = max(200, wr - wl)
        work_h = max(200, wb - wt)
        left_f = max(0.0, (cx - wl) / float(work_w))
        right_f = max(0.0, (wr - cx) / float(work_w))
        top_f = max(0.0, (cy - wt) / float(work_h))
        bot_f = max(0.0, (wb - cy) / float(work_h))

        candidates = (
            (left_f, "left", "vertical"),
            (right_f, "right", "vertical"),
            (top_f, "top", "horizontal"),
            (bot_f, "bottom", "horizontal"),
        )
        _, best_edge, best_layout = min(candidates, key=lambda item: item[0])
        return best_edge, best_layout

    def _sync_geometry_for_active_monitor(self, recenter_if_unpositioned: bool = False):
        if recenter_if_unpositioned and self.custom_x >= 0 and self.custom_y >= 0:
            self._user_dragged = True
            self.x = int(self.custom_x)
            self.y = int(self.custom_y)
        point = None if (recenter_if_unpositioned and not self._user_dragged) or not self._user_dragged else (
            self.x + (self.width // 2),
            self.y + (self.height // 2),
        )
        work_rect, dpi_scale = _get_work_area_and_scale(
            hwnd=self.target_hwnd,
            point=point,
            follow_focus=(point is None),
        )
        wl, wt, wr, wb = work_rect
        if wr - wl < 200 or wb - wt < 200:
            sw = max(640, self.root.winfo_screenwidth())
            sh = max(480, self.root.winfo_screenheight())
            work_rect = (0, 0, sw, sh)
            wl, wt, wr, wb = work_rect

        old_w, old_h = self.width, self.height
        self._ui_scale = dpi_scale
        eff_scale = self._effective_scale()
        new_w, new_h = self._compute_dimensions(eff_scale, self.mode)
        self.width = new_w
        self.height = new_h

        if not self._user_dragged or (recenter_if_unpositioned and (self.custom_x < 0 or self.custom_y < 0)):
            self.x, self.y = self._edge_anchor_coords(work_rect, self.width, self.height, eff_scale)
            self.x, self.y = self._clamp_to_rect(self.x, self.y, self.width, self.height, work_rect)
        else:
            if recenter_if_unpositioned and self.custom_x >= 0 and self.custom_y >= 0:
                cx = self.custom_x + (self.width // 2)
                cy = self.custom_y + (self.height // 2)
                anchor_x = self.custom_x
            else:
                cx = self.x + (old_w // 2)
                cy = self.y + (old_h // 2)
                anchor_x = self.x
            if cx < wl - self.width or cx > wr + self.width or cy < wt - self.height or cy > wb + self.height:
                self.x, self.y = self._edge_anchor_coords(work_rect, self.width, self.height, eff_scale)
            else:
                self.x, self.y = self._clamp_to_rect(
                    anchor_x,
                    cy - (self.height // 2),
                    self.width,
                    self.height,
                    work_rect,
                )

        if self.canvas:
            self.canvas.config(width=self.width, height=self.height)
        self.root.geometry(f"{self.width}x{self.height}+{self.x}+{self.y}")
        self._update_caption_overlay()

    def apply_config(self, cfg: dict):
        """Applies pill appearance and live transcription settings safely from any thread."""
        if not isinstance(cfg, dict):
            return

        def _do():
            vis = str(cfg.get("pill_visibility") or "active_only").lower()
            if vis not in ("active_only", "always", "hidden"):
                vis = "active_only"
            self.visibility_mode = vis

            lay = str(cfg.get("pill_layout") or "vertical").lower()
            self.layout_mode = "horizontal" if lay == "horizontal" else "vertical"

            try:
                self.user_scale = max(0.75, min(1.80, float(cfg.get("pill_scale") or 1.0)))
            except Exception:
                self.user_scale = 1.0

            try:
                self.text_size = max(9, min(16, int(round(float(cfg.get("pill_text_size") or 11)))))
            except Exception:
                self.text_size = 11

            self.show_text = bool(cfg.get("pill_show_text", False))

            try:
                op_raw = float(cfg.get("pill_opacity") if cfg.get("pill_opacity") is not None else 95)
                if op_raw > 1.0:
                    op_raw = op_raw / 100.0
                self.opacity = max(0.30, min(1.0, op_raw))
            except Exception:
                self.opacity = 0.95

            try:
                self.blur_amount = max(0, min(100, int(round(float(cfg.get("pill_blur") if cfg.get("pill_blur") is not None else 35)))))
            except Exception:
                self.blur_amount = 35

            try:
                self.sensitivity = max(0.5, min(2.5, float(cfg.get("pill_sensitivity") or 1.2)))
            except Exception:
                self.sensitivity = 1.2

            acc = str(cfg.get("pill_accent") or "gold").lower()
            self.accent_name = acc if acc in _ACCENT_PALETTES else "gold"

            self.show_transcript = bool(cfg.get("pill_show_transcript", True))
            try:
                self.transcript_size = max(9, min(22, int(round(float(cfg.get("pill_transcript_size") or 12)))))
            except Exception:
                self.transcript_size = 12
            try:
                t_op = float(cfg.get("pill_transcript_opacity") if cfg.get("pill_transcript_opacity") is not None else 58)
                if t_op > 1.0:
                    t_op = t_op / 100.0
                self.transcript_opacity = max(0.18, min(0.95, t_op))
            except Exception:
                self.transcript_opacity = 0.58
            try:
                self.transcript_max_width = max(180, min(560, int(round(float(cfg.get("pill_transcript_max_width") or 320)))))
            except Exception:
                self.transcript_max_width = 320
            self.auto_orient_on_drag = bool(cfg.get("pill_auto_orient", True))

            cx_cfg = cfg.get("pill_custom_x", -1)
            cy_cfg = cfg.get("pill_custom_y", -1)
            try:
                cx_val = int(cx_cfg if cx_cfg is not None else -1)
                cy_val = int(cy_cfg if cy_cfg is not None else -1)
            except Exception:
                cx_val, cy_val = -1, -1

            if cx_val >= 0 and cy_val >= 0:
                self.custom_x = cx_val
                self.custom_y = cy_val
                self._user_dragged = True
            else:
                self.custom_x = -1
                self.custom_y = -1
                self._user_dragged = False

            pos = str(cfg.get("pill_position") or "right").lower()
            if pos in ("right", "left", "bottom", "top"):
                self.position_edge = pos

            self.hide_from_capture = bool(cfg.get("pill_hide_from_capture", False))
            self._caption_dirty = True
            self._apply_window_alpha()
            self._apply_capture_affinity()
            self._sync_geometry_for_active_monitor(recenter_if_unpositioned=True)

            if self.state == "idle":
                if self.visibility_mode == "always":
                    self._show_now()
                elif not self._preview_active:
                    self._hide_now()
            elif self.visibility_mode == "hidden":
                self._hide_now()

        self._run_on_ui(_do)

    def show_preview(self, duration_sec: float = 3.5):
        """Displays a brief live preview of the Flow Indicator cleanly on screen."""
        def _do():
            if self.state in ("recording", "processing"):
                self._sync_geometry_for_active_monitor(recenter_if_unpositioned=not self._user_dragged)
                return
            self._preview_active = True
            self._preview_gen += 1
            my_prev_gen = self._preview_gen
            self.state = "recording"
            self.mode = "toggle"
            self.session_type = "dictate"
            self.full_live_transcript = "Live transcription preview beside bar..."
            self._caption_dirty = True
            with self._audio_lock:
                self._raw_bands = [0.22, 0.45, 0.72, 0.85, 0.65, 0.40, 0.18]
                self.volume_level = 0.55
            self._show_now()

            def _end_preview():
                if self._preview_gen != my_prev_gen:
                    return
                self._preview_active = False
                if self.is_recording_fn and self.is_recording_fn():
                    return
                with self._audio_lock:
                    self._raw_bands = [0.0] * 7
                    self.volume_level = 0.0
                self.state = "idle"
                self.full_live_transcript = ""
                self._hide_caption_now()
                if self.visibility_mode == "always":
                    self._sync_geometry_for_active_monitor(recenter_if_unpositioned=not self._user_dragged)
                else:
                    self._hide_now()

            if self.root and self.root.winfo_exists():
                self.root.after(max(800, int(duration_sec * 1000)), _end_preview)

        self._run_on_ui(_do)

    def show_toast(self, text: str, variant: str = "success", duration_ms: int = 2400):
        """Displays a timed notification badge on the pill cleanly without race timers."""
        def _do():
            if self.visibility_mode == "hidden":
                return
            self._preview_active = False
            self._preview_gen += 1
            self.set_toast(text, variant=variant)
            self.state = "toast"
            self._show_now()
            my_gen = self._hide_gen

            def _auto_dismiss():
                if self._hide_gen != my_gen or self.state != "toast":
                    return
                if self.visibility_mode == "always":
                    self.state = "idle"
                    self._sync_geometry_for_active_monitor(recenter_if_unpositioned=not self._user_dragged)
                else:
                    self._hide_now()

            if self.root and self.root.winfo_exists():
                self.root.after(max(500, int(duration_ms)), _auto_dismiss)

        self._run_on_ui(_do)

    def set_mode(self, mode: str):
        def _do():
            self.mode = mode
            self._sync_geometry_for_active_monitor(recenter_if_unpositioned=not self._user_dragged)
        self._run_on_ui(_do)

    def set_session_type(self, session_type: str):
        def _do():
            self.session_type = session_type
            if self.is_visible or self.state != "idle":
                self._sync_geometry_for_active_monitor(recenter_if_unpositioned=not self._user_dragged)
        self._run_on_ui(_do)

    def set_state(self, state: str):
        def _do():
            if state in ("recording", "processing"):
                self._preview_active = False
                self._preview_gen += 1
            self.state = state
            self._last_active_time = time.time()
            self._non_recording_ticks = 0
            if state != "recording":
                self.live_caption = ""
                self.full_live_transcript = ""
                self._hide_caption_now()
            if state == "idle":
                self.hover_cancel = False
                self.hover_confirm = False
                with self._audio_lock:
                    self.volume_level = 0.0
                    self._raw_bands = [0.0] * 7
            if self.is_visible or self.state != "idle":
                self._sync_geometry_for_active_monitor(recenter_if_unpositioned=not self._user_dragged)
        self._run_on_ui(_do)

    def set_live_text(self, text: str = ""):
        """Updates trailing live caption shown both inside the badge (if enabled) and as faint side overlay."""
        full_clean = " ".join(str(text or "").strip().split())
        if len(full_clean) > 260:
            tail = full_clean[-255:]
            sp = tail.find(" ")
            if 0 < sp < 40:
                tail = tail[sp + 1:]
            full_clean = "..." + tail.lstrip()
        compact = full_clean
        if len(compact) > 24:
            ctail = compact[-21:]
            csp = ctail.find(" ")
            if 0 < csp <= 8:
                ctail = ctail[csp + 1:]
            compact = "..." + ctail.lstrip()

        def _do():
            changed_compact = (compact != self.live_caption)
            changed_full = (full_clean != self.full_live_transcript)
            self.live_caption = compact
            self.full_live_transcript = full_clean
            if changed_full:
                self._caption_dirty = True
                self._update_caption_overlay()
            if changed_compact and self.is_visible and self.state == "recording" and self._should_render_label():
                self._sync_geometry_for_active_monitor(recenter_if_unpositioned=not self._user_dragged)
        self._run_on_ui(_do)

    def set_text(self, text: str = ""):
        def _do():
            self.text = text
            low = str(text or "").strip().lower()
            if low.startswith(("no ", "sign in", "antigravity required")):
                self.toast_variant = "warning"
            else:
                self.toast_variant = "success"
            self._last_active_time = time.time()
        self._run_on_ui(_do)

    def set_toast(self, text: str = "", variant: str = "success"):
        def _do():
            self.text = text
            self.toast_variant = "warning" if variant == "warning" else "success"
            self._last_active_time = time.time()
        self._run_on_ui(_do)

    def reset_and_hide(self):
        self.hide()

    def set_display_affinity(self, exclude: bool):
        """Sets WDA_EXCLUDEFROMCAPTURE (0x11) or 0x00 dynamically on Windows."""
        def _do():
            try:
                eff_exclude = bool(exclude or self.hide_from_capture)
                if not self.target_hwnd and self.root and self.root.winfo_exists():
                    hwnd = self.root.winfo_id()
                    user32 = ctypes.windll.user32
                    parent = user32.GetParent(hwnd)
                    self.target_hwnd = parent if parent else hwnd
                if self.target_hwnd:
                    ctypes.windll.user32.SetWindowDisplayAffinity(
                        self.target_hwnd, 0x00000011 if eff_exclude else 0x00000000
                    )
                if self._caption_hwnd:
                    ctypes.windll.user32.SetWindowDisplayAffinity(
                        self._caption_hwnd, 0x00000011 if eff_exclude else 0x00000000
                    )
            except Exception:
                pass
        self._run_on_ui(_do)

    def set_audio_levels(self, level: float, bands=None):
        """Thread-safe high-frequency update from PortAudio callback."""
        now = time.time()
        lv = max(0.0, min(1.0, float(level or 0.0)))
        if bands is not None and len(bands) > 0:
            norm_b = [max(0.0, min(1.0, float(bands[i % len(bands)]))) for i in range(7)]
        else:
            norm_b = [lv * w for w in (0.55, 0.78, 0.94, 1.0, 0.94, 0.78, 0.55)]
        with self._audio_lock:
            self.volume_level = lv
            self._raw_bands = norm_b
            self._last_active_time = now

    def set_volume(self, vol: float):
        """Backward-compatible wrapper mapped onto noise-gated linear levels."""
        lv = max(0.0, min(1.0, float(vol or 0.0)))
        if lv < 0.03:
            lv = 0.0
        self.set_audio_levels(lv, None)

    def _hit_zones(self):
        eff = self._effective_scale()
        if self.layout_mode == "horizontal":
            return int(round(26 * eff)), int(round(28 * eff))
        return int(round(26 * eff)), int(round(28 * eff))

    def _on_click(self, event):
        x, y = event.x, event.y
        self._click_press_screen = (event.x_root, event.y_root)
        self._did_drag = False
        if self.mode == "toggle" and self.state in ("recording", "processing"):
            cancel_z, confirm_z = self._hit_zones()
            if self.layout_mode == "horizontal":
                if x <= cancel_z:
                    self._hide_now()
                    if self.on_cancel:
                        self.on_cancel()
                    return "break"
                if x >= self.width - confirm_z:
                    self.state = "processing"
                    if self.on_confirm:
                        self.on_confirm()
                    return "break"
            else:
                if y <= cancel_z:
                    self._hide_now()
                    if self.on_cancel:
                        self.on_cancel()
                    return "break"
                if y >= self.height - confirm_z:
                    self.state = "processing"
                    if self.on_confirm:
                        self.on_confirm()
                    return "break"
        self._drag_start_x = x
        self._drag_start_y = y
        self._drag_grab_rx = x / float(max(1, self.width))
        self._drag_grab_ry = y / float(max(1, self.height))
        return "break"

    def _on_drag(self, event):
        dx = event.x - self._drag_start_x
        dy = event.y - self._drag_start_y
        if abs(event.x_root - self._click_press_screen[0]) > 3 or abs(event.y_root - self._click_press_screen[1]) > 3:
            self._did_drag = True
        cand_x = self.x + dx
        cand_y = self.y + dy
        work_rect, dpi_scale = _get_work_area_and_scale(
            hwnd=self.target_hwnd,
            point=(cand_x + (self.width // 2), cand_y + (self.height // 2)),
            follow_focus=False,
        )
        self._ui_scale = dpi_scale
        eff_scale = self._effective_scale()
        edge, target_layout = self._infer_edge_for_point(
            cand_x + (self.width // 2),
            cand_y + (self.height // 2),
            work_rect,
        )
        self.position_edge = edge

        if self.auto_orient_on_drag and target_layout != self.layout_mode:
            self.layout_mode = target_layout
            new_w, new_h = self._compute_dimensions(eff_scale, self.mode)
            self.width = new_w
            self.height = new_h
            # Keep pointer anchored comfortably inside the rotated bar
            new_start_x = int(round(new_w * 0.5))
            new_start_y = int(round(new_h * 0.5))
            self._drag_start_x = new_start_x
            self._drag_start_y = new_start_y
            cand_x = event.x_root - new_start_x
            cand_y = event.y_root - new_start_y
            if self.canvas:
                self.canvas.config(width=self.width, height=self.height)
            self._x_force_redraw = True
        self.x, self.y = self._clamp_to_rect(cand_x, cand_y, self.width, self.height, work_rect)
        self.custom_x = self.x
        self.custom_y = self.y
        self._user_dragged = True
        self.root.geometry(f"{self.width}x{self.height}+{self.x}+{self.y}")
        self._position_caption_window(work_rect)
        if getattr(self, "_x_force_redraw", False):
            self._x_force_redraw = False
            self._update_caption_overlay()
        return "break"

    def _on_release(self, event):
        if self._did_drag:
            self.custom_x = int(self.x)
            self.custom_y = int(self.y)
            cb = getattr(self, "on_position_changed", None)
            if callable(cb):
                try:
                    cb(self.custom_x, self.custom_y, self.position_edge, self.layout_mode)
                except Exception:
                    pass
        elif self.state == "toast" and callable(getattr(self, "on_toast_click", None)):
            try:
                self.on_toast_click(self.text)
            except Exception:
                pass
        elif self.state == "idle" and self.on_idle_click:
            self.on_idle_click()
        return "break"

    def _on_hover(self, event):
        if self.mode != "toggle" or self.state not in ("recording", "processing"):
            self.hover_cancel = False
            self.hover_confirm = False
            return
        cancel_z, confirm_z = self._hit_zones()
        if self.layout_mode == "horizontal":
            new_cancel = (event.x <= cancel_z)
            new_confirm = (event.x >= self.width - confirm_z)
        else:
            new_cancel = (event.y <= cancel_z)
            new_confirm = (event.y >= self.height - confirm_z)
        if new_cancel != self.hover_cancel or new_confirm != self.hover_confirm:
            self.hover_cancel = new_cancel
            self.hover_confirm = new_confirm

    def _get_font(self, pixel_size: int):
        key = max(10, int(pixel_size))
        fnt = self._font_cache.get(key)
        if fnt is None:
            fnt = _load_ui_font(key)
            self._font_cache[key] = fnt
        return fnt

    def _wrap_caption_lines(self, text: str, fnt, max_text_px: int):
        words = str(text or "").split()
        if not words or fnt is None:
            return [text] if text else []
        lines = []
        cur = ""
        dummy = Image.new("RGBA", (8, 8))
        d = ImageDraw.Draw(dummy)
        for w in words:
            cand = f"{cur} {w}".strip() if cur else w
            bbox = d.textbbox((0, 0), cand, font=fnt)
            tw = bbox[2] - bbox[0]
            if cur and tw > max_text_px:
                lines.append(cur)
                cur = w
            else:
                cur = cand
        if cur:
            lines.append(cur)
        # Keep up to the latest 3 compact lines so multi-sentence dictation stays readable without covering the screen
        if len(lines) > 3:
            lines = lines[-3:]
            if not lines[0].startswith("..."):
                lines[0] = "..." + lines[0].lstrip()
        return lines

    def _render_caption_image(self):
        text_str = (self.full_live_transcript or "").strip()
        if not text_str:
            return None, 0, 0
        eff_ui = max(1.0, self._ui_scale)
        cap_scale = self.SCALE
        font_px = max(12, int(round(self.transcript_size * eff_ui * cap_scale)))
        fnt = self._get_font(font_px)
        max_box_w = int(round(self.transcript_max_width * eff_ui))
        pad_x = int(round(12 * eff_ui * cap_scale))
        pad_y = int(round(7 * eff_ui * cap_scale))
        dot_gap = int(round(11 * eff_ui * cap_scale))
        max_text_w = max(80 * cap_scale, (max_box_w * cap_scale) - pad_x * 2 - dot_gap)

        lines = self._wrap_caption_lines(text_str, fnt, max_text_w)
        if not lines:
            return None, 0, 0

        dummy = Image.new("RGBA", (8, 8))
        d = ImageDraw.Draw(dummy)
        line_widths = []
        line_heights = []
        for ln in lines:
            bb = d.textbbox((0, 0), ln, font=fnt)
            line_widths.append(max(1, bb[2] - bb[0]))
            line_heights.append(max(font_px, bb[3] - bb[1]))

        line_gap = max(2 * cap_scale, int(round(font_px * 0.25)))
        content_w = max(line_widths)
        content_h = sum(line_heights) + line_gap * max(0, len(lines) - 1)
        W = max(24 * cap_scale, content_w + pad_x * 2 + dot_gap)
        H = max(20 * cap_scale, content_h + pad_y * 2)

        disp_w = max(48, min(max_box_w + 16, int(round(W / float(cap_scale)))))
        disp_h = max(24, int(round(H / float(cap_scale))))
        W = disp_w * cap_scale
        H = disp_h * cap_scale

        is_ai = (self.session_type == "ai")
        pal_key = "violet" if (is_ai and self.accent_name == "gold") else self.accent_name
        pal = _ACCENT_PALETTES.get(pal_key, _ACCENT_PALETTES["gold"])

        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        rad = min(H // 2, int(round(12 * eff_ui * cap_scale)))
        rim_col = (pal["rim"][0], pal["rim"][1], pal["rim"][2], 140)
        draw.rounded_rectangle(
            (cap_scale, cap_scale, W - cap_scale, H - cap_scale),
            radius=max(6 * cap_scale, rad),
            fill=(14, 15, 20, 205),
            outline=rim_col,
            width=max(2, cap_scale),
        )

        # Subtle live accent indicator dot + crisp transcript lines
        dot_r = max(2, int(round(2.6 * eff_ui * cap_scale)))
        dot_cx = pad_x + dot_r
        dot_cy = H // 2
        draw.ellipse((dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r), fill=pal["bar"])

        tx = pad_x + dot_gap
        ty = (H - content_h) // 2
        for idx, ln in enumerate(lines):
            if fnt is not None:
                draw.text((tx, ty), ln, font=fnt, fill=(244, 245, 249, 245))
            ty += line_heights[idx] + line_gap

        smooth = img.resize((disp_w, disp_h), Image.Resampling.BILINEAR)
        out = Image.new("RGB", (disp_w, disp_h), (0, 0, 1))
        out.paste(smooth, (0, 0), smooth)
        return out, disp_w, disp_h

    def _position_caption_window(self, work_rect=None):
        if not self._caption_win or not self._caption_visible:
            return
        try:
            if work_rect is None:
                work_rect, _ = _get_work_area_and_scale(
                    hwnd=self.target_hwnd,
                    point=(self.x + (self.width // 2), self.y + (self.height // 2)),
                    follow_focus=False,
                )
            wl, wt, wr, wb = work_rect
            gap = max(8, int(round(10 * self._ui_scale)))
            cw = self._caption_w
            ch = self._caption_h
            cx_pill = self.x + (self.width // 2)
            cy_pill = self.y + (self.height // 2)

            if self.layout_mode == "vertical":
                on_left_half = (self.position_edge == "left") or (cx_pill < (wl + wr) // 2)
                if on_left_half and (self.x + self.width + gap + cw <= wr):
                    cap_x = self.x + self.width + gap
                elif (self.x - gap - cw) >= wl:
                    cap_x = self.x - gap - cw
                elif (self.x + self.width + gap + cw) <= wr:
                    cap_x = self.x + self.width + gap
                else:
                    cap_x = self.x + self.width + gap
                cap_y = cy_pill - (ch // 2)
                cap_x, cap_y = self._clamp_to_rect(cap_x, cap_y, cw, ch, work_rect)
                # Ensure caption never covers the pill itself when near horizontal screen limits
                if not (cap_x >= self.x + self.width or cap_x + cw <= self.x):
                    if (self.y - gap - ch) >= wt:
                        cap_y = self.y - gap - ch
                    elif (self.y + self.height + gap + ch) <= wb:
                        cap_y = self.y + self.height + gap
                    cap_x, cap_y = self._clamp_to_rect(cap_x, cap_y, cw, ch, work_rect)
            else:
                on_top_half = (self.position_edge == "top") or (cy_pill < (wt + wb) // 2)
                if on_top_half and (self.y + self.height + gap + ch <= wb):
                    cap_y = self.y + self.height + gap
                elif (self.y - gap - ch) >= wt:
                    cap_y = self.y - gap - ch
                elif (self.y + self.height + gap + ch) <= wb:
                    cap_y = self.y + self.height + gap
                else:
                    cap_y = self.y + self.height + gap
                cap_x = cx_pill - (cw // 2)
                cap_x, cap_y = self._clamp_to_rect(cap_x, cap_y, cw, ch, work_rect)
            self._caption_win.geometry(f"{cw}x{ch}+{cap_x}+{cap_y}")
        except Exception:
            pass

    def _hide_caption_now(self):
        self._caption_visible = False
        try:
            if self._caption_win and self._caption_win.winfo_exists():
                self._caption_win.withdraw()
            self._hide_hwnd(self._caption_hwnd)
        except Exception:
            pass

    def _update_caption_overlay(self):
        should_show = (
            self.is_visible
            and self.show_transcript
            and self.visibility_mode != "hidden"
            and self.state == "recording"
            and bool((self.full_live_transcript or "").strip())
        )
        if not should_show or not self._caption_win or not self._caption_canvas:
            self._hide_caption_now()
            return
        try:
            if self._caption_dirty or not self._caption_visible:
                img, cw, ch = self._render_caption_image()
                if img is None or cw <= 0 or ch <= 0:
                    self._hide_caption_now()
                    return
                self._caption_dirty = False
                self._caption_w = cw
                self._caption_h = ch
                if self._caption_photo is None or self._caption_dims != (cw, ch) or self._caption_img_id is None:
                    self._caption_canvas.config(width=cw, height=ch)
                    self._caption_photo = ImageTk.PhotoImage(img)
                    self._caption_dims = (cw, ch)
                    self._caption_canvas.delete("all")
                    self._caption_img_id = self._caption_canvas.create_image(0, 0, anchor="nw", image=self._caption_photo)
                else:
                    self._caption_photo.paste(img)
            self._caption_visible = True
            self._position_caption_window()
            if not self._show_hwnd_noactivate(self._caption_hwnd):
                self._caption_win.deiconify()
                self._caption_win.attributes('-topmost', True)
            self._apply_window_alpha()
        except Exception:
            pass

    def _sample_smoothed_bands(self):
        with self._audio_lock:
            target_vol = self.volume_level
            raw_bands = list(self._raw_bands)
        sens = self.sensitivity
        scaled_vol = max(0.0, min(1.0, target_vol * sens))
        atk_v = 0.62 if scaled_vol > self.smoothed_vol else 0.30
        self.smoothed_vol += (scaled_vol - self.smoothed_vol) * atk_v
        if self.smoothed_vol < 0.012:
            self.smoothed_vol = 0.0

        for i in range(7):
            tv = max(0.0, min(1.0, raw_bands[i] * sens))
            cur = self.smoothed_bands[i]
            rate = 0.65 if tv > cur else 0.30
            nxt = cur + (tv - cur) * rate
            self.smoothed_bands[i] = 0.0 if nxt < 0.012 else nxt

    def _render_pill(self):
        eff = self._effective_scale()
        S = self.SCALE * eff
        W = max(4, int(round(self.width * self.SCALE)))
        H = max(4, int(round(self.height * self.SCALE)))

        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        is_ai = (self.session_type == "ai")
        pal_key = "violet" if (is_ai and self.accent_name == "gold") else self.accent_name
        pal = _ACCENT_PALETTES.get(pal_key, _ACCENT_PALETTES["gold"])

        pad = max(2, int(round(1.5 * S)))
        pill_rect = (pad, pad, W - pad, H - pad)
        is_horiz = (self.layout_mode == "horizontal")
        is_expanded_vertical = (not is_horiz and W > int(H * 0.65))
        if is_expanded_vertical:
            # Wide vertical+label panel uses clean rounded corners so top/bottom controls never collide with arc
            radius = max(6, min(int(round(14 * S)), min(W, H) // 2 - pad))
        else:
            radius = max(6, min(W, H) // 2 - pad)

        blur_pct = max(0.0, min(1.0, self.blur_amount / 100.0))
        bg_alpha = int(round(252 - (blur_pct * 40)))

        draw.rounded_rectangle(
            pill_rect,
            radius=radius,
            fill=(14, 15, 19, bg_alpha),
            outline=pal["rim"],
            width=max(2, int(round(1.5 * S))),
        )

        # Clean inner hairline border (avoids ugly half-height dark/grey horizontal step across content)
        if blur_pct > 0.08:
            sheen_alpha = int(round(18 + 26 * blur_pct))
            sheen_pad = pad + max(1, int(round(1.5 * S)))
            draw.rounded_rectangle(
                (sheen_pad, sheen_pad, W - sheen_pad, H - sheen_pad),
                radius=max(4, radius - int(round(1.5 * S))),
                outline=(255, 255, 255, sheen_alpha),
                width=max(1, int(round(0.9 * S))),
            )

        self._sample_smoothed_bands()
        show_lbl = self._should_render_label()
        lbl_str = self._status_label_text() if show_lbl else ""
        is_toggle_active = (self.mode == "toggle" and self.state in ("recording", "processing"))

        if is_horiz:
            cy = H // 2
            left_x = pad + int(round(11 * S))
            right_x = W - pad - int(round(11 * S))
            if is_toggle_active:
                csz = 3.2 * S
                x_col = (239, 68, 68, 255) if self.hover_cancel else pal["muted"]
                draw.line((left_x - csz, cy - csz, left_x + csz, cy + csz), fill=x_col, width=max(1, int(round(1.3 * S))))
                draw.line((left_x - csz, cy + csz, left_x + csz, cy - csz), fill=x_col, width=max(1, int(round(1.3 * S))))

                btn_r = 7.0 * S
                btn_bg = pal["btn_hover"] if self.hover_confirm else pal["btn"]
                draw.ellipse((right_x - btn_r, cy - btn_r, right_x + btn_r, cy + btn_r), fill=btn_bg)
                chk_c = (14, 15, 19, 255)
                draw.line(
                    [(right_x - 3.0 * S, cy + 0.1 * S), (right_x - 1.0 * S, cy + 2.3 * S), (right_x + 3.2 * S, cy - 2.3 * S)],
                    fill=chk_c,
                    width=max(1, int(round(1.3 * S))),
                    joint="curve",
                )
                inner_l = left_x + int(round(14 * S))
                inner_r = right_x - int(round(14 * S))
            else:
                inner_l = left_x
                inner_r = right_x

            if show_lbl and lbl_str:
                tx, tx_unscaled, bars_cx, right_reserve = self._horiz_label_layout_metrics(
                    eff, self.mode, self.height, show_lbl, lbl_str
                )
                self._draw_horiz_center_indicator(draw, bars_cx, cy, S, pal)
                max_text_w = max(36, self.width - tx_unscaled - right_reserve)
                draw_lbl = self._fit_label_for_max_width(lbl_str, eff, max_text_w)
                fnt = self._get_font(self._get_label_font_px(eff))
                if fnt is not None:
                    draw.text((tx, cy), draw_lbl, font=fnt, fill=(244, 244, 248, 245), anchor="lm")
            else:
                bars_cx = (inner_l + inner_r) // 2
                self._draw_horiz_center_indicator(draw, bars_cx, cy, S, pal)
        else:
            pill_core_w = int(round(36 * S)) if (show_lbl and lbl_str) else W
            cx = (pad + int(round(18 * S))) if (show_lbl and lbl_str) else (W // 2)
            mid_y = H // 2

            if is_toggle_active:
                cy_x = pad + int(round(12 * S))
                csz = 3.2 * S
                x_col = (239, 68, 68, 255) if self.hover_cancel else pal["muted"]
                draw.line((cx - csz, cy_x - csz, cx + csz, cy_x + csz), fill=x_col, width=max(1, int(round(1.2 * S))))
                draw.line((cx - csz, cy_x + csz, cx + csz, cy_x - csz), fill=x_col, width=max(1, int(round(1.2 * S))))

            self._draw_vert_center_indicator(draw, cx, mid_y, pill_core_w, S, pal)

            if is_toggle_active:
                btn_y = H - pad - int(round(12 * S))
                btn_r = 7.0 * S
                btn_bg = pal["btn_hover"] if self.hover_confirm else pal["btn"]
                draw.ellipse((cx - btn_r, btn_y - btn_r, cx + btn_r, btn_y + btn_r), fill=btn_bg)
                chk_c = (14, 15, 19, 255)
                draw.line(
                    [(cx - 3.0 * S, btn_y + 0.1 * S), (cx - 1.0 * S, btn_y + 2.3 * S), (cx + 3.2 * S, btn_y - 2.3 * S)],
                    fill=chk_c,
                    width=max(1, int(round(1.3 * S))),
                    joint="curve",
                )

            if show_lbl and lbl_str:
                fnt = self._get_font(self._get_label_font_px(eff))
                tx_unscaled = int(math.ceil(42 * eff))
                right_reserve = max(18, int(math.ceil(18 * eff)))
                max_text_w = max(36, self.width - tx_unscaled - right_reserve)
                draw_lbl = self._fit_label_for_max_width(lbl_str, eff, max_text_w)
                tx = pill_core_w + int(round(6 * S))
                if fnt is not None:
                    draw.text((tx, mid_y), draw_lbl, font=fnt, fill=(244, 244, 248, 245), anchor="lm")

        smooth_img = img.resize((self.width, self.height), Image.Resampling.BILINEAR)
        final_img = Image.new("RGB", (self.width, self.height), (0, 0, 1))
        final_img.paste(smooth_img, (0, 0), smooth_img)
        return final_img

    def _draw_vert_center_indicator(self, draw, cx: int, mid_y: int, core_w: int, S: float, pal: dict):
        if self.state == "toast":
            is_warning = (self.toast_variant == "warning") or ("No " in (self.text or ""))
            btn_r = 7.5 * S
            btn_bg = (245, 158, 11, 255) if is_warning else (16, 185, 129, 255)
            draw.ellipse((cx - btn_r, mid_y - btn_r, cx + btn_r, mid_y + btn_r), fill=btn_bg)
            chk_color = (14, 15, 18, 255)
            if is_warning:
                csz = 3.0 * S
                draw.line((cx - csz, mid_y - csz, cx + csz, mid_y + csz), fill=chk_color, width=max(1, int(round(1.4 * S))))
                draw.line((cx - csz, mid_y + csz, cx + csz, mid_y - csz), fill=chk_color, width=max(1, int(round(1.4 * S))))
            else:
                draw.line(
                    [(cx - 3.2 * S, mid_y + 0.1 * S), (cx - 1.0 * S, mid_y + 2.4 * S), (cx + 3.4 * S, mid_y - 2.4 * S)],
                    fill=chk_color,
                    width=max(1, int(round(1.4 * S))),
                    joint="curve",
                )
            return

        if self.state == "processing":
            self.anim_phase += 0.35
            spin_r = 8.5 * S
            spin_box = (cx - spin_r, mid_y - spin_r, cx + spin_r, mid_y + spin_r)
            draw.ellipse(spin_box, outline=pal["guide"], width=max(1, int(round(1.8 * S))))
            start_deg = (self.anim_phase * 22.0) % 360
            draw.arc(spin_box, start=start_deg, end=start_deg + 110, fill=pal["bar"], width=max(2, int(round(2.4 * S))))
            dot_r = (2.2 + 0.6 * math.sin(self.anim_phase * 1.5)) * S
            draw.ellipse((cx - dot_r, mid_y - dot_r, cx + dot_r, mid_y + dot_r), fill=pal["bar"])
            return

        # Idle or Recording: Strictly LINEAR baseline in silence; proportional deflection ONLY when voice comes in
        num_bars = 7 if (self.mode == "toggle" and self.state != "idle") else 5
        bar_spacing = 4.6 * S
        start_y = mid_y - ((num_bars - 1) * 0.5) * bar_spacing
        min_w = max(2.0, 3.2 * S)
        max_w = max(min_w + 2.0, core_w - 11.0 * S)
        band_indices = [0, 1, 2, 3, 4, 5, 6] if num_bars == 7 else [1, 2, 3, 4, 5]

        for i, b_idx in enumerate(band_indices):
            by = int(round(start_y + i * bar_spacing))
            amp = self.smoothed_bands[b_idx] if self.state == "recording" else 0.0
            bar_w = int(round(min_w + (max_w - min_w) * amp))
            bx1 = cx - (bar_w // 2)
            bx2 = bx1 + bar_w
            col = pal["muted"] if amp <= 0.01 else pal["bar"]
            draw.rounded_rectangle(
                (bx1, by - int(round(0.9 * S)), bx2, by + int(round(0.9 * S))),
                radius=max(1, int(round(0.9 * S))),
                fill=col,
            )

    def _draw_horiz_center_indicator(self, draw, bars_cx: int, cy: int, S: float, pal: dict):
        if self.state == "toast":
            is_warning = (self.toast_variant == "warning") or ("No " in (self.text or ""))
            btn_r = 7.0 * S
            btn_bg = (245, 158, 11, 255) if is_warning else (16, 185, 129, 255)
            draw.ellipse((bars_cx - btn_r, cy - btn_r, bars_cx + btn_r, cy + btn_r), fill=btn_bg)
            chk_color = (14, 15, 18, 255)
            if is_warning:
                csz = 2.8 * S
                draw.line((bars_cx - csz, cy - csz, bars_cx + csz, cy + csz), fill=chk_color, width=max(1, int(round(1.4 * S))))
                draw.line((bars_cx - csz, cy + csz, bars_cx + csz, cy - csz), fill=chk_color, width=max(1, int(round(1.4 * S))))
            else:
                draw.line(
                    [(bars_cx - 3.0 * S, cy + 0.1 * S), (bars_cx - 1.0 * S, cy + 2.2 * S), (bars_cx + 3.2 * S, cy - 2.2 * S)],
                    fill=chk_color,
                    width=max(1, int(round(1.4 * S))),
                    joint="curve",
                )
            return

        if self.state == "processing":
            self.anim_phase += 0.35
            spin_r = 7.5 * S
            spin_box = (bars_cx - spin_r, cy - spin_r, bars_cx + spin_r, cy + spin_r)
            draw.ellipse(spin_box, outline=pal["guide"], width=max(1, int(round(1.6 * S))))
            start_deg = (self.anim_phase * 22.0) % 360
            draw.arc(spin_box, start=start_deg, end=start_deg + 110, fill=pal["bar"], width=max(2, int(round(2.2 * S))))
            return

        num_bars = 7
        spacing = 5.0 * S
        start_x = bars_cx - ((num_bars - 1) * 0.5) * spacing
        min_h = max(2.0, 3.2 * S)
        max_h = max(min_h + 2.0, self.height * self.SCALE - 11.0 * S)

        for i in range(num_bars):
            bx = int(round(start_x + i * spacing))
            amp = self.smoothed_bands[i] if self.state == "recording" else 0.0
            bar_h = int(round(min_h + (max_h - min_h) * amp))
            by1 = cy - (bar_h // 2)
            by2 = by1 + bar_h
            col = pal["muted"] if amp <= 0.01 else pal["bar"]
            draw.rounded_rectangle(
                (bx - int(round(0.95 * S)), by1, bx + int(round(0.95 * S)), by2),
                radius=max(1, int(round(0.95 * S))),
                fill=col,
            )

    def _animate(self):
        self.anim_job = None
        if not self.is_visible:
            return
        try:
            if not self.root or not self.root.winfo_exists():
                return

            now = time.time()
            # Reconcile state cleanly against live daemon recording flag without killing real long dictations
            if self.state == "recording" and not self._preview_active:
                if self.is_recording_fn is not None:
                    try:
                        if not self.is_recording_fn():
                            self._non_recording_ticks += 1
                            if self._non_recording_ticks > 80:  # > ~2.4s genuinely stopped without hide
                                self._hide_now()
                                return
                        else:
                            self._non_recording_ticks = 0
                    except Exception:
                        pass
                elif (now - self._show_time > 7200.0):
                    self._hide_now()
                    return
            elif self.state == "processing" and (now - self._last_active_time > 60.0):
                self._hide_now()
                return
            elif self.state == "toast" and (now - self._show_time > 6.0):
                self._hide_now()
                return
            elif self.state == "idle" and self.visibility_mode != "always":
                self._hide_now()
                return

            rendered = self._render_pill()
            cur_dims = (self.width, self.height)
            if self.photo_img is None or self._photo_dims != cur_dims or self._canvas_img_id is None:
                self.photo_img = ImageTk.PhotoImage(rendered)
                self._photo_dims = cur_dims
                self.canvas.delete("all")
                self._canvas_img_id = self.canvas.create_image(0, 0, anchor="nw", image=self.photo_img)
            else:
                self.photo_img.paste(rendered)
        except Exception as err:
            try:
                sys.stderr.write(f"[Pill] Frame render notice: {err}\n")
            except Exception:
                pass

        if self.is_visible and self.root and self.root.winfo_exists():
            # Slow down refresh cadence to save CPU when sitting calmly in 'always' idle mode
            tick_ms = 120 if self.state == "idle" else 28
            try:
                self.anim_job = self.root.after(tick_ms, self._animate)
            except Exception:
                pass

    def _show_now(self):
        try:
            if not self.root or not self.root.winfo_exists():
                return
            if self.visibility_mode == "hidden" and not self._preview_active:
                self._hide_now()
                return
            self._hide_gen += 1
            self._sync_geometry_for_active_monitor(recenter_if_unpositioned=not self._user_dragged)
            self._show_time = time.time()
            self._last_active_time = time.time()
            self._non_recording_ticks = 0
            if not self._show_hwnd_noactivate(self.target_hwnd):
                self.root.deiconify()
                self.root.attributes('-topmost', True)
            if not self.is_visible:
                self.is_visible = True
            self._update_caption_overlay()
            if not self.anim_job:
                self._animate()
        except Exception:
            pass

    def _hide_now(self):
        try:
            self._hide_gen += 1
            self._preview_active = False
            self.state = "idle"
            self.text = ""
            if self.visibility_mode == "always":
                self._sync_geometry_for_active_monitor(recenter_if_unpositioned=not self._user_dragged)
                return
            self.is_visible = False
            if self.anim_job and self.root and self.root.winfo_exists():
                try:
                    self.root.after_cancel(self.anim_job)
                except Exception:
                    pass
                self.anim_job = None
            if self.root and self.root.winfo_exists():
                self.root.withdraw()
                self.root.update_idletasks()
            self._hide_hwnd(self.target_hwnd)
            self._hide_caption_now()
        except Exception:
            pass

    def show(self):
        self._run_on_ui(self._show_now)

    def hide(self):
        self._run_on_ui(self._hide_now)


if __name__ == "__main__":
    pill = FloatingPill()
    pill.set_volume(0.5)
    pill.root.mainloop()
