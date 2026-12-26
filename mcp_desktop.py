"""
AntigravityFlow - Zero-Latency Stdio MCP Desktop Server
=======================================================
Connects Antigravity's native MCPLoader directly to AntigravityFlowDaemon's
warm Per-Monitor DPI desktop controller over persistent keep-alive HTTP
(`127.0.0.1:48198`), returning JPEG screenshots inline via MCP ImageContent so
Cascade never wastes extra turns on cold `powershell.exe` boots or `view_file`.
"""

import base64
import http.client
import json
import os
import sys
import threading

PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "desktop_inspect",
        "description": (
            "Capture the Windows screen right now with a 0..1000 cyan coordinate grid, "
            "numbered Set-of-Mark UI boxes [1]..[N], and open windows list (including Taskbar / Quick Settings). "
            "Pass title='Taskbar' or title='Quick Settings' to inspect taskbar & tray icons. Returns the "
            "JPEG screenshot INLINE in this tool response so you see it immediately "
            "without calling read_file or view_file."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Optional window title filter for UIA boxes."},
                "window_only": {"type": "boolean", "default": False, "description": "When title is set, crop tightly to that window using true global 0..1000 coordinates for faster vision tokens."},
                "draw_grid": {"type": "boolean", "default": True},
                "draw_marks": {"type": "boolean", "default": True},
                "quality": {"type": "integer", "default": 78},
            },
        },
    },
    {
        "name": "desktop_click",
        "description": (
            "Click any UI element instantly by UIA `name` (e.g. 'Ayushman' or 'YouTube' "
            "with control_type='TabItem' and window_title='Brave', ZERO screenshot needed!), "
            "by Set-of-Mark `mark_id`, or by 0..1000 normalized `(x, y)` coordinates. "
            "If a named element is not exposed via UIA, automatically attaches a cropped inline "
            "annotated screenshot + marks when `fallback_inspect=true` so you can click `x,y` immediately in the next call. "
            "Optionally pass `text` + `press_enter=True` to click AND type/send in 1 turn."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Visible UI text/name of button, link, tab, contact, or input."},
                "control_type": {"type": "string", "description": "Optional filter: Button, Hyperlink, TabItem, ListItem, Edit, MenuItem."},
                "window_title": {"type": "string", "description": "Target window title (focuses it cleanly first)."},
                "mark_id": {"type": "integer", "description": "Numbered Set-of-Mark box ID from latest desktop_inspect."},
                "x": {"type": "number", "description": "Normalized 0..1000 X coordinate."},
                "y": {"type": "number", "description": "Normalized 0..1000 Y coordinate."},
                "button": {"type": "string", "enum": ["left", "right", "middle"], "default": "left"},
                "clicks": {"type": "integer", "default": 1},
                "text": {"type": "string", "description": "Optional text to paste/type right after clicking."},
                "press_enter": {"type": "boolean", "default": False},
                "clear_first": {"type": "boolean", "default": False},
                "paste": {"type": "boolean", "default": True},
                "inspect_after": {"type": "boolean", "default": False},
                "fallback_inspect": {"type": "boolean", "default": True, "description": "When clicking by name misses UIA, attach cropped annotated screenshot + marks inline."},
                "delay_ms": {"type": "integer", "default": 110},
            },
        },
    },
    {
        "name": "desktop_type",
        "description": (
            "Type or paste Unicode/Hinglish text safely into an external app window "
            "(refuses to type into AntigravityFlow Live itself). Optionally pass `target_name` "
            "(e.g. 'Type a message') to UIA-click the field first AND type in 1 turn."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "target_name": {"type": "string", "description": "Optional UIA field name to focus/click before typing."},
                "control_type": {"type": "string", "description": "Optional UIA control_type for target_name (e.g. 'Edit')."},
                "window_title": {"type": "string", "description": "Target window title (e.g. 'WhatsApp')."},
                "press_enter": {"type": "boolean", "default": False},
                "clear_first": {"type": "boolean", "default": False},
                "paste": {"type": "boolean", "default": True, "description": "Use clipboard paste (fast & preserves emojis/Hindi)."},
                "inspect_after": {"type": "boolean", "default": False},
            },
            "required": ["text"],
        },
    },
    {
        "name": "desktop_seq",
        "description": (
            "Execute a multi-step Windows desktop workflow in one warm call. Step actions: "
            "launch, focus, close_window, elements, inspect, click (id/name/x,y), double_click, "
            "right_click, drag, drag_drop, select_and_copy, scroll, type, paste, copy, hotkey, "
            "media, sound, system, wait, wait_for_window, windows, end_call. Any `inspect` step returns an inline screenshot."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "steps": {"type": "array", "items": {"type": "object"}},
                "stop_on_error": {"type": "boolean", "default": True},
                "default_delay_ms": {"type": "integer", "default": 20},
                "inspect_after": {"type": "boolean", "default": False},
            },
            "required": ["steps"],
        },
    },
    {
        "name": "desktop_launch",
        "description": (
            "Launch an app (Chrome, Brave, WhatsApp, Notepad) or URL completely detached "
            "from background jobs, wait until visible, un-minimize, and focus it cleanly."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string"},
                "args": {"type": "string"},
                "title_hint": {"type": "string"},
                "process_hint": {"type": "string"},
                "wait_sec": {"type": "number", "default": 4.0},
            },
            "required": ["target"],
        },
    },
    {
        "name": "desktop_window",
        "description": (
            "Control windows, tabs, Taskbar/Quick Settings, UI element discovery, scroll, hotkeys, or OS media playback "
            "(action: list, windows, focus, close, close_window, elements, hotkey, scroll, media, sound, clipboard_read)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "windows", "focus", "close", "close_window", "elements", "hotkey", "scroll", "media", "sound", "clipboard_read"],
                },
                "title": {"type": "string"},
                "process": {"type": "string"},
                "keys": {"type": "string", "description": "For hotkey, e.g. 'ctrl+l', 'ctrl+w', 'win+a', 'win+i'."},
                "command": {"type": "string", "description": "For media: play_pause, next, prev, stop, mute, vol_up, vol_down. For sound: status, set_volume, change_volume, mute, unmute, list_devices, set_device, open_settings, open_mixer, open_quick_settings."},
                "level": {"type": "number", "description": "For sound set_volume (0..100)."},
                "delta": {"type": "number", "description": "For sound change_volume (-100..100)."},
                "device": {"type": "string", "description": "For sound set_device (e.g. 'Speakers', 'Headphones')."},
                "delta_y": {"type": "integer", "default": -4},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "include_text": {"type": "boolean", "default": False},
            },
            "required": ["action"],
        },
    },
    {
        "name": "desktop_sound",
        "description": (
            "Unrestricted Windows CoreAudio control: read/set output or microphone volume (0..100%), mute/unmute, "
            "switch speakers/headphones or default microphone, control per-app volume mixer (list_apps, app_volume, "
            "app_mute, app_unmute, unmute_all_apps), or open Sound Settings / Volume Mixer / Quick Settings."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["status", "set_volume", "change_volume", "mute", "unmute", "toggle_mute", "list_devices", "set_device", "list_apps", "app_volume", "app_mute", "app_unmute", "unmute_all_apps", "open_settings", "open_mixer", "open_quick_settings"],
                },
                "flow": {"type": "string", "enum": ["output", "input", "both"], "default": "output"},
                "app": {"type": "string", "description": "App process substring for per-app mixer (e.g. 'brave', 'chrome', 'telegram')."},
                "level": {"type": "number", "description": "Target volume percentage 0..100."},
                "delta": {"type": "number", "description": "Relative volume change e.g. +15 or -15."},
                "device": {"type": "string", "description": "Output or mic device name substring (e.g. 'Speakers', 'Headphones')."},
                "inspect_after": {"type": "boolean", "default": False},
            },
            "required": ["action"],
        },
    },
    {
        "name": "desktop_system",
        "description": (
            "Unrestricted Windows OS system control: screen brightness (get/set/change 0..100), Dark/Light theme toggle, "
            "open any Windows panel (quick_settings, notifications, start, search, bluetooth, wifi, display, "
            "taskbar_settings, power_settings, privacy_mic, task_manager, device_manager, control_panel), "
            "window snap/maximize/minimize/show_desktop, lock_screen, display_off, or sleep."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["status", "get_brightness", "set_brightness", "change_brightness", "get_theme", "dark_mode", "light_mode", "open_panel", "show_desktop", "snap_left", "snap_right", "maximize_window", "minimize_window", "lock_screen", "display_off", "sleep"],
                },
                "level": {"type": "number", "description": "Brightness 0..100 for set_brightness."},
                "delta": {"type": "number", "description": "Relative brightness delta +/-10."},
                "panel": {"type": "string", "description": "Panel name for open_panel (e.g. 'wifi', 'bluetooth', 'display', 'taskbar_settings', 'quick_settings', 'task_manager')."},
                "window_title": {"type": "string"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "desktop_camera",
        "description": (
            "Capture a live webcam photo automatically selecting the active non-black camera "
            "without needing the Camera app, returning the JPEG inline."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prefer_index": {"type": "integer", "default": -1},
            },
        },
    },
    {
        "name": "desktop_livetalk",
        "description": (
            "Control the active AntigravityFlow LiveTalk call itself: end_call (closes the call "
            "cleanly without Alt+F4 or visual clicks), new_chat, mute, or unmute."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["end_call", "new_chat", "mute", "unmute"]},
            },
            "required": ["action"],
        },
    },
]

_TOKEN_LOCK = threading.Lock()
_TOKEN = ""


def _safe_int(val, default: int = 0) -> int:
    try:
        if val is None or isinstance(val, bool):
            return default
        if isinstance(val, (int, float)):
            return int(val)
        s = str(val).strip()
        if not s:
            return default
        return int(float(s))
    except Exception:
        return default


def _safe_float(val, default: float = 0.0) -> float:
    try:
        if val is None or isinstance(val, bool):
            return default
        return float(val)
    except Exception:
        return default


def _sanitize_for_utf8(obj):
    if isinstance(obj, str):
        return obj.encode("utf-8", errors="replace").decode("utf-8")
    if isinstance(obj, list):
        return [_sanitize_for_utf8(x) for x in obj]
    if isinstance(obj, tuple):
        return [_sanitize_for_utf8(x) for x in obj]
    if isinstance(obj, dict):
        return {_sanitize_for_utf8(str(k)): _sanitize_for_utf8(v) for k, v in obj.items()}
    return obj


def _safe_json_dumps(obj) -> str:
    try:
        return json.dumps(_sanitize_for_utf8(obj), ensure_ascii=False)
    except Exception:
        return json.dumps(obj, ensure_ascii=True, default=str)


def _read_bridge_token(force: bool = False) -> str:
    global _TOKEN
    with _TOKEN_LOCK:
        if _TOKEN and not force:
            return _TOKEN
        env_tok = (os.environ.get("ANTIGRAVITYFLOW_BRIDGE_TOKEN") or "").strip()
        if len(env_tok) >= 32:
            _TOKEN = env_tok
            return _TOKEN
        appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
        tok_path = os.path.join(appdata, "AntigravityFlow", "bridge.token")
        try:
            if os.path.isfile(tok_path):
                with open(tok_path, "r", encoding="utf-8") as f:
                    tok = f.read().strip()
                if len(tok) >= 32:
                    _TOKEN = tok
                    return _TOKEN
        except OSError:
            pass
        return _TOKEN or ""


def _call_daemon(method: str, path: str, payload: dict = None, timeout: float = 30.0) -> dict:
    port = _safe_int(os.environ.get("ANTIGRAVITYFLOW_BRIDGE_PORT"), 48198)
    body_bytes = _safe_json_dumps(payload or {}).encode("utf-8") if method != "GET" else None
    req_timeout = max(2.0, _safe_float(timeout, 30.0))

    last_err = None
    for attempt in range(2):
        tok = _read_bridge_token(force=(attempt > 0))
        headers = {
            "X-AntigravityFlow-Token": tok,
            "Connection": "close",
        }
        if body_bytes is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
        conn = None
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=req_timeout)
            conn.request(method, path, body=body_bytes, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            if resp.status in (401, 403) and attempt == 0:
                continue
            parsed = json.loads(raw or "{}")
            return parsed if isinstance(parsed, dict) else {"success": False, "error": raw}
        except Exception as err:
            last_err = err
            if isinstance(err, ConnectionRefusedError):
                break
            if attempt == 0:
                continue
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
    return {
        "success": False,
        "error": f"AntigravityFlow Daemon offline or refused request ({last_err}). Launch AntigravityFlow first.",
    }


def _image_to_content(res: dict) -> list:
    """Builds compact MCP content blocks, embedding JPEG inline when image_b64 or image_path exists."""
    cleaned = dict(res or {})
    img_b64 = cleaned.pop("image_b64", "") or ""
    mime = cleaned.pop("mime_type", "image/jpeg") or "image/jpeg"
    img_path = cleaned.get("image_path") or cleaned.get("last_image_path") or ""

    if not img_b64 and img_path and os.path.isfile(img_path):
        try:
            with open(img_path, "rb") as f:
                img_b64 = base64.b64encode(f.read()).decode("ascii")
        except OSError:
            img_b64 = ""

    # Keep inline JSON compact so Antigravity never spills tool text into output.txt requiring read_file
    if img_b64:
        cleaned.pop("image_path", None)
        cleaned.pop("last_image_path", None)
        raw_marks = cleaned.get("marks")
        if isinstance(raw_marks, list) and len(raw_marks) > 0:
            compact = []
            for m in raw_marks[:65]:
                if not isinstance(m, dict):
                    continue
                cn = m.get("center_norm") or [0, 0]
                compact.append({
                    "id": m.get("id"),
                    "t": m.get("type"),
                    "n": str(m.get("name") or "")[:45],
                    "x": cn[0] if len(cn) > 0 else 0,
                    "y": cn[1] if len(cn) > 1 else 0,
                })
            cleaned["marks"] = compact
        raw_wins = cleaned.get("open_windows")
        if isinstance(raw_wins, list) and len(raw_wins) > 8:
            cleaned["open_windows"] = raw_wins[:8]

    blocks = [{"type": "text", "text": _safe_json_dumps(cleaned)}]
    if img_b64:
        blocks.append({"type": "image", "data": img_b64, "mimeType": mime})
    return blocks


def _exec_tool(name: str, args: dict) -> tuple[list, bool]:
    a = dict(args or {}) if isinstance(args, dict) else {}
    if name == "desktop_inspect":
        res = _call_daemon("POST", "/desktop/inspect", {
            "title": str(a.get("title") or a.get("window_title") or ""),
            "window_only": bool(a.get("window_only", False)),
            "draw_grid": bool(a.get("draw_grid", True)),
            "draw_marks": bool(a.get("draw_marks", True)),
            "quality": _safe_int(a.get("quality"), 78),
            "include_b64": True,
        }, timeout=15.0)
        if res.get("success"):
            res["inline_image_note"] = "Screenshot is ALREADY attached inline; read marks/grid directly and NEVER call read_file/view_file."
        return _image_to_content(res), not bool(res.get("success"))

    if name == "desktop_camera":
        res = _call_daemon("POST", "/desktop/camera", {
            "prefer_index": _safe_int(a.get("prefer_index"), -1),
        }, timeout=22.0)
        return _image_to_content(res), not bool(res.get("success"))

    if name == "desktop_launch":
        res = _call_daemon("POST", "/desktop/launch", {
            "target": str(a.get("target") or a.get("app") or a.get("url") or ""),
            "args": str(a.get("args") or ""),
            "title_hint": str(a.get("title_hint") or a.get("title") or ""),
            "process_hint": str(a.get("process_hint") or a.get("process") or ""),
            "wait_sec": _safe_float(a.get("wait_sec"), 4.0),
        }, timeout=18.0)
        return [{"type": "text", "text": _safe_json_dumps(res)}], not bool(res.get("success"))

    if name == "desktop_livetalk":
        res = _call_daemon("POST", "/desktop/livetalk", {
            "action": str(a.get("action") or "end_call"),
        }, timeout=8.0)
        return [{"type": "text", "text": _safe_json_dumps(res)}], not bool(res.get("success"))

    if name == "desktop_click":
        step = {"action": "click"}
        if _safe_int(a.get("clicks"), 1) == 2:
            step["action"] = "double_click"
        elif str(a.get("button") or "").lower() == "right":
            step["action"] = "right_click"
        for k in ("name", "control_type", "window_title", "x", "y", "button"):
            if k in a and a[k] is not None and a[k] != "":
                step[k] = a[k]
        if a.get("window") and not step.get("window_title"):
            step["window_title"] = str(a["window"])
        if a.get("clicks") is not None:
            step["clicks"] = _safe_int(a.get("clicks"), 1)
        if a.get("mark_id") is not None:
            mid = _safe_int(a.get("mark_id"), -1)
            if mid <= 0:
                return [{"type": "text", "text": _safe_json_dumps({"success": False, "error": f"Invalid mark_id '{a.get('mark_id')}'"})}], True
            step["id"] = mid
        txt_after = a.get("text")
        has_text = txt_after is not None and str(txt_after) != ""
        if has_text or a.get("inspect_after"):
            steps = [step]
            if has_text:
                use_paste = bool(a.get("paste", True))
                steps.append({"action": "wait", "ms": 15})
                steps.append({
                    "action": "paste" if (use_paste and not a.get("clear_first")) else "type",
                    "text": str(txt_after),
                    "press_enter": bool(a.get("press_enter", False)),
                    "clear_first": bool(a.get("clear_first", False)),
                    "window_title": str(step.get("window_title") or ""),
                })
            if a.get("inspect_after"):
                steps.append({"action": "wait", "ms": max(10, min(5000, _safe_int(a.get("delay_ms"), 110)))})
                steps.append({"action": "inspect", "title": str(step.get("window_title") or ""), "include_b64": True})
            res = _call_daemon("POST", "/desktop/seq", {
                "steps": steps,
                "stop_on_error": bool(has_text),
                "default_delay_ms": 15,
            }, timeout=18.0)
            for item in reversed(res.get("results") or []):
                if item.get("action") == "inspect" and item.get("image_b64"):
                    res["image_b64"] = item.pop("image_b64")
                    res["mime_type"] = item.pop("mime_type", "image/jpeg")
                    break
            return _image_to_content(res), not bool(res.get("success"))
        if step.get("window_title") and step.get("name") is None and (step.get("id") is not None or (step.get("x") is not None and step.get("y") is not None)):
            res = _call_daemon("POST", "/desktop/seq", {
                "steps": [{"action": "focus", "title": str(step["window_title"])}, step],
                "stop_on_error": True,
                "default_delay_ms": 10,
            }, timeout=15.0)
            return [{"type": "text", "text": _safe_json_dumps(res)}], not bool(res.get("success"))
        res = _call_daemon("POST", "/desktop/act", step, timeout=15.0)
        if not res.get("success") and step.get("name") and a.get("fallback_inspect", True):
            win_t = str(step.get("window_title") or "")
            insp = _call_daemon("POST", "/desktop/inspect", {
                "title": win_t,
                "window_only": bool(win_t),
                "draw_grid": True,
                "draw_marks": True,
                "quality": 74,
                "include_b64": True,
            }, timeout=15.0)
            if insp.get("success") and insp.get("image_b64"):
                res["fallback_inspect"] = True
                res["marks_count"] = insp.get("marks_count", 0)
                res["marks"] = insp.get("marks") or []
                res["active_window"] = insp.get("active_window")
                res["image_b64"] = insp["image_b64"]
                res["mime_type"] = insp.get("mime_type", "image/jpeg")
                res["hint"] = "UIA name missed — annotated inline screenshot + marks are attached right here. Click mark_id or x,y directly without calling desktop_inspect or read_file."
                return _image_to_content(res), True
        return [{"type": "text", "text": _safe_json_dumps(res)}], not bool(res.get("success"))

    if name == "desktop_type":
        use_paste = bool(a.get("paste", True))
        target_name = str(a.get("target_name") or "").strip()
        win_t = str(a.get("window_title") or a.get("window") or "")
        step = {
            "action": "paste" if (use_paste and not a.get("clear_first")) else "type",
            "text": str(a.get("text") or ""),
            "press_enter": bool(a.get("press_enter", False)),
            "clear_first": bool(a.get("clear_first", False)),
            "window_title": win_t,
        }
        if target_name or a.get("inspect_after"):
            steps = []
            if target_name:
                t_low = target_name.lower()
                is_generic_composer = any(w in t_low for w in ("message", "chat", "reply", "input", "type here", "write a", "search"))
                click_step = {"action": "click", "name": target_name}
                if is_generic_composer:
                    click_step["optional"] = True
                if win_t:
                    click_step["window_title"] = win_t
                if a.get("control_type"):
                    click_step["control_type"] = str(a.get("control_type"))
                steps.append(click_step)
                steps.append({"action": "wait", "ms": 15})
            steps.append(step)
            if a.get("inspect_after"):
                steps.append({"action": "wait", "ms": 110})
                steps.append({"action": "inspect", "title": win_t, "include_b64": True})
            res = _call_daemon("POST", "/desktop/seq", {
                "steps": steps,
                "stop_on_error": True,
                "default_delay_ms": 15,
            }, timeout=18.0)
            for item in reversed(res.get("results") or []):
                if item.get("action") == "inspect" and item.get("image_b64"):
                    res["image_b64"] = item.pop("image_b64")
                    res["mime_type"] = item.pop("mime_type", "image/jpeg")
                    break
            return _image_to_content(res), not bool(res.get("success"))
        res = _call_daemon("POST", "/desktop/act", step, timeout=15.0)
        return [{"type": "text", "text": _safe_json_dumps(res)}], not bool(res.get("success"))

    if name == "desktop_seq":
        raw_steps = a.get("steps")
        steps = list(raw_steps) if isinstance(raw_steps, list) else []
        if a.get("inspect_after") and not any(
            isinstance(s, dict) and str(s.get("action") or "").lower() in ("inspect", "look")
            for s in steps[-1:]
        ):
            steps.append({"action": "inspect", "include_b64": True})
        res = _call_daemon("POST", "/desktop/seq", {
            "steps": steps,
            "stop_on_error": bool(a.get("stop_on_error", True)),
            "default_delay_ms": max(0, min(5000, _safe_int(a.get("default_delay_ms"), 20))),
        }, timeout=180.0)
        for item in reversed(res.get("results") or []):
            if isinstance(item, dict) and item.get("image_b64"):
                res["image_b64"] = item.pop("image_b64")
                res["mime_type"] = item.pop("mime_type", "image/jpeg")
                break
        return _image_to_content(res), not bool(res.get("success"))

    if name == "desktop_sound":
        payload = {
            "action": str(a.get("action") or a.get("command") or "status"),
            "flow": str(a.get("flow") or "output"),
            "app": str(a.get("app") or ""),
        }
        if a.get("level") is not None:
            payload["level"] = a["level"]
        if a.get("delta") is not None:
            payload["delta"] = a["delta"]
        if a.get("device") is not None:
            payload["device"] = str(a["device"])
        res = _call_daemon("POST", "/desktop/sound", payload, timeout=12.0)
        if a.get("inspect_after"):
            shot = _call_daemon("POST", "/desktop/inspect", {"include_b64": True}, timeout=15.0)
            if shot.get("image_b64"):
                res["image_b64"] = shot["image_b64"]
                res["mime_type"] = shot.get("mime_type", "image/jpeg")
            return _image_to_content(res), not bool(res.get("success"))
        return [{"type": "text", "text": _safe_json_dumps(res)}], not bool(res.get("success"))

    if name == "desktop_system":
        act_sys = str(a.get("action") or a.get("command") or "status")
        panel_val = str(a.get("panel") or a.get("target") or a.get("mode") or "")
        if act_sys.strip().lower() in ("set_theme", "theme") and str(a.get("mode") or "").lower() in ("dark", "light"):
            act_sys = "dark_mode" if str(a["mode"]).lower() == "dark" else "light_mode"
        payload = {
            "action": act_sys,
            "panel": panel_val,
            "window_title": str(a.get("window_title") or a.get("title") or ""),
        }
        if a.get("level") is not None:
            payload["level"] = a["level"]
        if a.get("delta") is not None:
            payload["delta"] = a["delta"]
        res = _call_daemon("POST", "/desktop/system", payload, timeout=12.0)
        return [{"type": "text", "text": _safe_json_dumps(res)}], not bool(res.get("success"))

    if name == "desktop_window":
        act = str(a.get("action") or "").strip().lower()
        win_t = str(a.get("title") or a.get("window_title") or a.get("title_hint") or "")
        proc_v = str(a.get("process") or a.get("process_hint") or "")
        if act in ("list", "windows"):
            res = _call_daemon("GET", "/desktop/windows", timeout=10.0)
        elif act == "clipboard_read":
            res = _call_daemon("GET", "/desktop/clipboard", timeout=8.0)
        elif act == "focus":
            res = _call_daemon("POST", "/desktop/act", {
                "action": "focus",
                "title": win_t,
                "process": proc_v,
            }, timeout=12.0)
        elif act in ("close", "close_window"):
            res = _call_daemon("POST", "/desktop/act", {
                "action": "close_window",
                "title": win_t,
                "process": proc_v,
            }, timeout=12.0)
        elif act == "elements":
            res = _call_daemon("POST", "/desktop/act", {
                "action": "elements",
                "window_title": win_t,
                "include_text": bool(a.get("include_text", False)),
            }, timeout=12.0)
        elif act == "hotkey":
            hk_keys = a.get("keys") if a.get("keys") is not None else (a.get("hotkey") if a.get("hotkey") is not None else a.get("key"))
            res = _call_daemon("POST", "/desktop/act", {
                "action": "hotkey",
                "keys": hk_keys if isinstance(hk_keys, list) else str(hk_keys or ""),
                "window_title": win_t,
                "process": proc_v,
                "force": bool(a.get("force", False)),
            }, timeout=12.0)
        elif act == "scroll":
            res = _call_daemon("POST", "/desktop/act", {
                "action": "scroll",
                "delta_y": _safe_int(a.get("delta_y"), -4),
                **({"x": a["x"], "y": a["y"]} if a.get("x") is not None and a.get("y") is not None else {}),
            }, timeout=12.0)
        elif act == "media":
            res = _call_daemon("POST", "/desktop/act", {
                "action": "media",
                "command": str(a.get("command") or a.get("keys") or "play_pause"),
            }, timeout=10.0)
        elif act == "sound":
            sp = {
                "action": str(a.get("command") or "status"),
                "flow": str(a.get("flow") or "output"),
                "app": str(a.get("app") or ""),
            }
            if a.get("level") is not None:
                sp["level"] = a["level"]
            if a.get("delta") is not None:
                sp["delta"] = a["delta"]
            if a.get("device") is not None:
                sp["device"] = str(a["device"])
            res = _call_daemon("POST", "/desktop/sound", sp, timeout=12.0)
        else:
            res = {"success": False, "error": f"Unknown action '{act}'"}
        return [{"type": "text", "text": _safe_json_dumps(res)}], not bool(res.get("success"))

    return [{"type": "text", "text": _safe_json_dumps({"success": False, "error": f"Unknown tool '{name}'"})}], True


def handle_rpc_request(msg: dict) -> dict | None:
    """Handles a single JSON-RPC 2.0 MCP message cleanly; returns response dict or None for notifications."""
    if not isinstance(msg, dict):
        return None
    method = str(msg.get("method") or "")
    msg_id = msg.get("id")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    if msg_id is None:
        return None

    try:
        if method == "initialize":
            req_ver = str(params.get("protocolVersion") or PROTOCOL_VERSION)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": req_ver if req_ver else PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "antigravityflow_desktop", "version": "1.1.0"},
                },
            }
        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
        if method == "resources/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"resources": []}}
        if method == "prompts/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"prompts": []}}
        if method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            try:
                content, is_err = _exec_tool(tname, targs)
            except Exception as tool_err:
                content = [{"type": "text", "text": _safe_json_dumps({"success": False, "error": f"Tool '{tname}' error: {tool_err}"})}]
                is_err = True
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": content,
                    "isError": bool(is_err),
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
    except Exception as rpc_err:
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32603, "message": f"Internal error: {rpc_err}"},
        }


def serve_stdio():
    """Runs crash-proof line-delimited JSON-RPC 2.0 MCP server loop over stdin/stdout."""
    if hasattr(sys.stdin, "reconfigure"):
        try:
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    def _write_line(obj):
        line_out = _safe_json_dumps(obj) + "\n"
        sys.stdout.write(line_out)
        sys.stdout.flush()

    while True:
        try:
            raw_line = sys.stdin.readline()
        except Exception:
            break
        if raw_line == "":
            break
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception as err:
            try:
                _write_line({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(err)}})
            except Exception:
                break
            continue

        try:
            resp = handle_rpc_request(msg)
            if resp is not None:
                _write_line(resp)
        except BrokenPipeError:
            break
        except Exception as loop_err:
            if isinstance(msg, dict) and msg.get("id") is not None:
                try:
                    _write_line({"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": str(loop_err)}})
                except Exception:
                    break


if __name__ == "__main__":
    serve_stdio()
