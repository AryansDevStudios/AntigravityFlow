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
    def __init__(self, on_cancel=None, on_confirm=None, on_idle_click=None, is_recording_fn=None, on_system_shutdown=None):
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
        self._non_recording_ticks = 0

        self.target_hwnd = None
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
            cur_style = GetWindowLongPtr(self.target_hwnd, GWL_EXSTYLE)
            SetWindowLongPtr(self.target_hwnd, GWL_EXSTYLE, cur_style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
            self._install_session_shutdown_hook(user32, GetWindowLongPtr, SetWindowLongPtr)
        except Exception:
            pass

        self.on_cancel = on_cancel
        self.on_confirm = on_confirm
        self.on_idle_click = on_idle_click
        self.on_system_shutdown = on_system_shutdown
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
        self._last_active_time = time.time()
        self._show_time = time.time()

        self._apply_window_alpha()
        self._apply_capture_affinity()
        self._sync_geometry_for_active_monitor(recenter_if_unpositioned=True)
        self._pump_ui_queue()

    def _install_session_shutdown_hook(self, user32, get_long_ptr, set_long_ptr):
        """Accepts Windows WM_QUERYENDSESSION immediately so background daemon never vetoes OS shutdown."""
        self._wndproc_ref = None
        self._orig_wndproc = None
        self._endsession_dispatched = False
        if not self.target_hwnd or os.name != "nt":
            return
        try:
            GWLP_WNDPROC = -4
            WM_QUERYENDSESSION = 0x0011
            WM_ENDSESSION = 0x0016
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

    def _apply_window_alpha(self):
        """Applies opacity alongside colorkey transparency using Win32 LWA_COLORKEY | LWA_ALPHA."""
        if not self.target_hwnd:
            return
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

    def _compute_dimensions(self, eff_scale: float, mode: str):
        show_lbl = self._should_render_label()
        txt_px = max(9, min(18, int(round(self.text_size))))
        lbl_str = self._status_label_text() if show_lbl else ""
        est_text_w = max(46, int(round(len(lbl_str) * txt_px * 0.60 + 18))) if show_lbl and lbl_str else 0

        if self.layout_mode == "horizontal":
            base_w = 132 if mode == "toggle" else 92
            w = int(round(base_w * eff_scale)) + (est_text_w if self.show_text or self.state == "toast" else 0)
            w = max(96, min(360, w))
            h = max(28, int(round(max(34, txt_px + 20) * eff_scale)))
            return w, h

        # Vertical layout (or vertical with integrated label pill extension)
        base_h = 108 if (mode == "toggle" and self.state != "idle") else 64
        h = max(48, int(round(base_h * eff_scale)))
        base_w = max(28, int(round(32 * eff_scale)))
        if show_lbl and lbl_str:
            w = max(base_w + est_text_w + int(round(6 * eff_scale)), int(round(120 * eff_scale)))
            w = min(320, w)
            h = max(h, int(round((txt_px + 22) * eff_scale)))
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

    def _sync_geometry_for_active_monitor(self, recenter_if_unpositioned: bool = False):
        point = None if (recenter_if_unpositioned or not self._user_dragged) else (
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

        if not self._user_dragged or recenter_if_unpositioned:
            self.x, self.y = self._edge_anchor_coords(work_rect, self.width, self.height, eff_scale)
            self.x, self.y = self._clamp_to_rect(self.x, self.y, self.width, self.height, work_rect)
        else:
            cx = self.x + (old_w // 2)
            cy = self.y + (old_h // 2)
            if cx < wl - self.width or cx > wr + self.width or cy < wt - self.height or cy > wb + self.height:
                self.x, self.y = self._edge_anchor_coords(work_rect, self.width, self.height, eff_scale)
            else:
                self.x, self.y = self._clamp_to_rect(
                    self.x,
                    cy - (self.height // 2),
                    self.width,
                    self.height,
                    work_rect,
                )

        if self.canvas:
            self.canvas.config(width=self.width, height=self.height)
        self.root.geometry(f"{self.width}x{self.height}+{self.x}+{self.y}")

    def apply_config(self, cfg: dict):
        """Applies pill appearance settings safely from any thread."""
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

            pos = str(cfg.get("pill_position") or "right").lower()
            if pos in ("right", "left", "bottom", "top"):
                if pos != self.position_edge:
                    self._user_dragged = False
                self.position_edge = pos

            self.hide_from_capture = bool(cfg.get("pill_hide_from_capture", False))
            self._apply_window_alpha()
            self._apply_capture_affinity()
            self._sync_geometry_for_active_monitor(recenter_if_unpositioned=not self._user_dragged)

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
            if state == "idle":
                self.hover_cancel = False
                self.hover_confirm = False
                with self._audio_lock:
                    self.volume_level = 0.0
                    self._raw_bands = [0.0] * 7
            if self.is_visible:
                self._sync_geometry_for_active_monitor(recenter_if_unpositioned=not self._user_dragged)
        self._run_on_ui(_do)

    def set_live_text(self, text: str = ""):
        """Updates trailing live caption shown on the pill while recording (when text label is visible)."""
        clean = " ".join(str(text or "").strip().split())
        if len(clean) > 24:
            clean = "..." + clean[-21:].lstrip()

        def _do():
            if clean == self.live_caption:
                return
            self.live_caption = clean
            if self.is_visible and self.state == "recording" and self._should_render_label():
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
                    if self.on_cancel:
                        self.on_cancel()
                    return "break"
                if x >= self.width - confirm_z:
                    if self.on_confirm:
                        self.on_confirm()
                    return "break"
            else:
                if y <= cancel_z:
                    if self.on_cancel:
                        self.on_cancel()
                    return "break"
                if y >= self.height - confirm_z:
                    if self.on_confirm:
                        self.on_confirm()
                    return "break"
        self._drag_start_x = x
        self._drag_start_y = y
        return "break"

    def _on_drag(self, event):
        dx = event.x - self._drag_start_x
        dy = event.y - self._drag_start_y
        if abs(event.x_root - self._click_press_screen[0]) > 3 or abs(event.y_root - self._click_press_screen[1]) > 3:
            self._did_drag = True
        cand_x = self.x + dx
        cand_y = self.y + dy
        work_rect, _ = _get_work_area_and_scale(
            hwnd=self.target_hwnd,
            point=(cand_x + (self.width // 2), cand_y + (self.height // 2)),
            follow_focus=False,
        )
        self.x, self.y = self._clamp_to_rect(cand_x, cand_y, self.width, self.height, work_rect)
        self._user_dragged = True
        self.root.geometry(f"+{self.x}+{self.y}")
        return "break"

    def _on_release(self, event):
        if not self._did_drag and self.state == "idle" and self.on_idle_click:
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

        pad = max(2, int(round(2.0 * S)))
        pill_rect = (pad, pad, W - pad, H - pad)
        radius = max(6, min(W, H) // 2 - pad)

        blur_pct = max(0.0, min(1.0, self.blur_amount / 100.0))
        bg_alpha = int(round(252 - (blur_pct * 48)))

        # Outer glass glow / blur halo when blur_amount > 0
        if blur_pct > 0.05:
            glow_rgb = pal["glow"]
            for layer_idx, (inset, ga) in enumerate(((0, int(35 * blur_pct)), (int(S), int(55 * blur_pct)))):
                g_rect = (inset, inset, W - inset, H - inset)
                g_rad = max(6, min(W - inset * 2, H - inset * 2) // 2)
                draw.rounded_rectangle(
                    g_rect,
                    radius=g_rad,
                    fill=(glow_rgb[0], glow_rgb[1], glow_rgb[2], ga),
                )

        draw.rounded_rectangle(
            pill_rect,
            radius=radius,
            fill=(14, 15, 19, bg_alpha),
            outline=pal["rim"],
            width=max(2, int(round(1.5 * S))),
        )

        # Subtle top glass highlight controlled by blur_amount
        if blur_pct > 0.08:
            sheen_alpha = int(round(14 + 34 * blur_pct))
            sheen_pad = pad + max(1, int(round(1.5 * S)))
            draw.rounded_rectangle(
                (sheen_pad, sheen_pad, W - sheen_pad, H // 2),
                radius=max(4, radius - int(round(1.5 * S))),
                fill=(255, 255, 255, sheen_alpha),
            )

        self._sample_smoothed_bands()
        show_lbl = self._should_render_label()
        lbl_str = self._status_label_text() if show_lbl else ""
        is_horiz = (self.layout_mode == "horizontal")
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

            bars_cx = (inner_l + inner_r) // 2 if not (show_lbl and lbl_str) else inner_l + int(round(26 * S))
            self._draw_horiz_center_indicator(draw, bars_cx, cy, S, pal)

            if show_lbl and lbl_str:
                font_px = max(12, int(round(self.text_size * self.SCALE * self._ui_scale * 0.92)))
                fnt = self._get_font(font_px)
                tx = bars_cx + int(round(24 * S))
                if fnt is not None:
                    draw.text((tx, cy), lbl_str, font=fnt, fill=(244, 244, 248, 245), anchor="lm")
        else:
            pill_core_w = int(round(32 * S)) if (show_lbl and lbl_str) else W
            cx = pill_core_w // 2
            mid_y = H // 2

            if is_toggle_active:
                cy_x = int(round(14 * S))
                csz = 3.2 * S
                x_col = (239, 68, 68, 255) if self.hover_cancel else pal["muted"]
                draw.line((cx - csz, cy_x - csz, cx + csz, cy_x + csz), fill=x_col, width=max(1, int(round(1.2 * S))))
                draw.line((cx - csz, cy_x + csz, cx + csz, cy_x - csz), fill=x_col, width=max(1, int(round(1.2 * S))))

            self._draw_vert_center_indicator(draw, cx, mid_y, pill_core_w, S, pal)

            if is_toggle_active:
                btn_y = H - int(round(14 * S))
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
                font_px = max(12, int(round(self.text_size * self.SCALE * self._ui_scale * 0.92)))
                fnt = self._get_font(font_px)
                tx = pill_core_w + int(round(4 * S))
                if fnt is not None:
                    draw.text((tx, mid_y), lbl_str, font=fnt, fill=(244, 244, 248, 245), anchor="lm")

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
            self.root.deiconify()
            self.root.attributes('-topmost', True)
            if not self.is_visible:
                self.is_visible = True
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
