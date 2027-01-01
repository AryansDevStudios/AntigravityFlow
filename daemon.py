import base64
import ctypes
from ctypes import wintypes
import hashlib
import hmac
import secrets
import tempfile
import winreg
import http.client
import json
import sys
import os
import threading

if len(sys.argv) > 1 and sys.argv[1] == "--mcp-desktop":
    import mcp_desktop
    mcp_desktop.serve_stdio()
    sys.exit(0)

# Windows console encoding safeguard & rotating fallback logger (2 MB x 3 files max)
_appdata = os.environ.get("APPDATA")
_log_dir = os.path.join(_appdata, "AntigravityFlow") if _appdata else os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
os.makedirs(_log_dir, exist_ok=True)
DAEMON_OUT_LOG = os.path.join(_log_dir, "daemon_stdout.log")
CRASH_LOG = os.path.join(_log_dir, "daemon_crash.log")
DAEMON_PID_PATH = os.path.join(_log_dir, "daemon.pid")
_MAX_LOG_BYTES = 2 * 1024 * 1024
_LOG_BACKUP_COUNT = 2
_LOG_LOCK = threading.Lock()


def _rotate_log_files_locked(log_path: str, max_bytes: int = _MAX_LOG_BYTES, backups: int = _LOG_BACKUP_COUNT):
    try:
        if not os.path.exists(log_path) or os.path.getsize(log_path) < max_bytes:
            return
        for idx in range(backups, 0, -1):
            src = f"{log_path}.{idx}" if idx > 1 else log_path
            dst = f"{log_path}.{idx + 1}" if idx < backups else None
            if idx == backups and os.path.exists(f"{log_path}.{idx}"):
                try:
                    os.remove(f"{log_path}.{idx}")
                except OSError:
                    pass
            prev = log_path if idx == 1 else f"{log_path}.{idx - 1}"
            cur = f"{log_path}.{idx}"
            if os.path.exists(prev):
                try:
                    os.replace(prev, cur)
                except OSError:
                    pass
    except Exception:
        pass


def _append_crash_log(text: str):
    with _LOG_LOCK:
        try:
            _rotate_log_files_locked(CRASH_LOG)
            with open(CRASH_LOG, "a", encoding="utf-8", errors="replace") as f:
                f.write(text)
        except Exception:
            pass


class _RotatingLogStream:
    """Thread-safe UTF-8 rotating log writer shared by stdout and stderr when windowless."""
    encoding = "utf-8"
    errors = "replace"

    def __init__(self, log_path: str, max_bytes: int = _MAX_LOG_BYTES, backups: int = _LOG_BACKUP_COUNT):
        self.log_path = log_path
        self.max_bytes = max_bytes
        self.backups = backups
        self._stream = None
        self._open_stream_locked()

    def _open_stream_locked(self):
        _rotate_log_files_locked(self.log_path, self.max_bytes, self.backups)
        self._stream = open(self.log_path, "a", encoding="utf-8", buffering=1, errors="replace")

    def write(self, msg: str):
        if not msg:
            return 0
        with _LOG_LOCK:
            try:
                if self._stream is None:
                    self._open_stream_locked()
                self._stream.write(msg)
                self._stream.flush()
                if os.path.exists(self.log_path) and os.path.getsize(self.log_path) >= self.max_bytes:
                    self._stream.close()
                    self._stream = None
                    self._open_stream_locked()
                return len(msg)
            except Exception:
                return 0

    def flush(self):
        with _LOG_LOCK:
            if self._stream is not None:
                try:
                    self._stream.flush()
                except Exception:
                    pass

    def isatty(self):
        return False


_SHARED_OUT_STREAM = None


def compute_runtime_exe_sig(target_path: str = None) -> str:
    """Computes a non-PII size+mtime signature of the daemon runtime executable."""
    try:
        p = target_path or (sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
        if p and os.path.exists(p):
            st = os.stat(p)
            raw = f"{int(st.st_size)}:{int(st.st_mtime_ns)}".encode("utf-8")
            return hashlib.sha256(raw).hexdigest()[:24]
    except Exception:
        pass
    return ""


_DAEMON_EXE_SIG = compute_runtime_exe_sig()


def _get_shared_out_stream():
    global _SHARED_OUT_STREAM
    if _SHARED_OUT_STREAM is None:
        _SHARED_OUT_STREAM = _RotatingLogStream(DAEMON_OUT_LOG)
    return _SHARED_OUT_STREAM


def _has_valid_win_fd(fd_num: int) -> bool:
    if os.name != 'nt':
        return True
    try:
        import msvcrt
        h = msvcrt.get_osfhandle(fd_num)
        return h not in (0, -1, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF)
    except Exception:
        return False

if sys.stderr is None:
    if _has_valid_win_fd(2):
        try:
            sys.stderr = open(2, 'w', encoding='utf-8', buffering=1, errors='replace')
        except Exception:
            pass
    if sys.stderr is None:
        try:
            sys.stderr = _get_shared_out_stream()
        except Exception:
            sys.stderr = open(os.devnull, 'w', encoding='utf-8')
elif hasattr(sys.stderr, 'reconfigure'):
    try:
        sys.stderr.reconfigure(encoding='utf-8', errors='replace', line_buffering=True)
    except Exception:
        pass

if sys.stdout is None:
    if _has_valid_win_fd(1):
        try:
            sys.stdout = open(1, 'w', encoding='utf-8', errors='replace')
        except Exception:
            pass
    if sys.stdout is None:
        try:
            sys.stdout = _get_shared_out_stream()
        except Exception:
            sys.stdout = open(os.devnull, 'w', encoding='utf-8')
elif hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

_CLI_SUBCOMMANDS = {
    "quota", "retranscribe", "decrypt-audio", "vault-cleanup",
    "storage-stats", "storage-delete-recordings", "storage-delete-media", "retention-apply",
    "vocab-load", "vocab-get",
    "history-get", "history-delete", "history-clear",
    "macro-get", "macros-get", "macro-save", "macros-save",
    "macro-delete", "macros-delete", "macro-expand", "macros-expand",
    "query", "models", "search", "exec", "screenshot", "paste", "refine",
    "tts-synth", "tts-demo", "tts-voices", "antigravity-status", "audio-devices", "autostart-sync"
}
_IS_CLI_MODE = len(sys.argv) > 1 and sys.argv[1].lower() in _CLI_SUBCOMMANDS
_CLI_JSON_STDOUT = sys.stdout
if _IS_CLI_MODE:
    # Keep stdout purely for structured JSON output; route all diagnostic print() calls to stderr
    sys._CLI_JSON_STDOUT = _CLI_JSON_STDOUT
    sys.stdout = sys.stderr

_DAEMON_MUTEX = None

def acquire_single_instance_mutex():
    """Acquires a Windows named mutex immediately to block duplicate daemon boots before heavy imports."""
    global _DAEMON_MUTEX
    if _DAEMON_MUTEX is not None:
        return True
    if os.name == 'nt':
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.CreateMutexW.restype = wintypes.HANDLE
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
            for mutex_name in (
                "Global\\AntigravityFlow_Daemon_SingleInstance_Mutex",
                "Local\\AntigravityFlow_Daemon_SingleInstance_Mutex",
            ):
                mutex = kernel32.CreateMutexW(None, False, mutex_name)
                last_error = kernel32.GetLastError()
                if mutex:
                    if last_error == 183:  # ERROR_ALREADY_EXISTS
                        try:
                            kernel32.CloseHandle(mutex)
                        except Exception:
                            pass
                        return False
                    _DAEMON_MUTEX = mutex
                    return True
            return True
        except Exception:
            return True
    return True

# Exit in <5ms before importing numpy/sounddevice/winrt/tkinter if another daemon already holds the mutex
if __name__ == "__main__" and not _IS_CLI_MODE:
    if not acquire_single_instance_mutex():
        sys.exit(0)

import queue
import re
import ssl
import subprocess
import threading
import time
import urllib.request
import winsound
import keyboard
import psutil
import traceback
from xml.sax.saxutils import escape as _xml_escape

import db
from accumulator import TranscriptAccumulator

# Heavy subsystems (numpy, sounddevice, tkinter/pill, cryptography, WinRT) load on demand
# or right after global hotkeys, tray icon, and HTTP control bridge are live (< 1.5s logon ready).
_LAZY_LOCK = threading.RLock()
_HEAVY_PRELOAD_DONE = threading.Event()
_UI_LAUNCH_LOCK = threading.Lock()
_UI_LAST_LAUNCH_TS = 0.0
_IS_AUTOSTART = any(str(a).strip().lower() in ("--autostart", "--hidden") for a in sys.argv[1:])


def _import_pyperclip():
    import pyperclip
    return pyperclip


def _import_numpy():
    import numpy
    return numpy


def _import_sounddevice():
    import sounddevice
    return sounddevice


def _import_pil_image():
    from PIL import Image
    return Image


def _import_pil_draw():
    from PIL import ImageDraw
    return ImageDraw


def _import_pystray():
    import pystray
    return pystray


def _import_crypto_audio():
    import crypto_audio
    return crypto_audio


def _import_pill():
    from pill import FloatingPill
    return FloatingPill


def _import_dsp():
    from dsp_pipeline import AudioDSP
    return AudioDSP


def _import_precursor():
    from context_peeker import get_precursor_context
    return get_precursor_context


def _import_cascade():
    from context_peeker import get_active_cascade_id
    return get_active_cascade_id


def _import_fmt_tx():
    from formatter import format_transcript
    return format_transcript


def _import_cleanup_tx():
    from formatter import cleanup_transcript
    return cleanup_transcript


def _import_batch():
    import batch_transcriber
    return batch_transcriber


def _import_llm():
    import llm_refiner
    return llm_refiner


def _import_audio_focus():
    try:
        import audio_focus
        return audio_focus
    except Exception:
        return None


def _import_system_context():
    import system_context
    return system_context


def _import_formatter():
    import formatter
    return formatter


def _import_prompts():
    import prompts
    return prompts


_LAZY_LOADERS = {
    "sd": _import_sounddevice,
    "np": _import_numpy,
    "pyperclip": _import_pyperclip,
    "Image": _import_pil_image,
    "ImageDraw": _import_pil_draw,
    "pystray": _import_pystray,
    "crypto_audio": _import_crypto_audio,
    "FloatingPill": _import_pill,
    "AudioDSP": _import_dsp,
    "get_precursor_context": _import_precursor,
    "get_active_cascade_id": _import_cascade,
    "format_transcript": _import_fmt_tx,
    "cleanup_transcript": _import_cleanup_tx,
    "batch_transcriber": _import_batch,
    "llm_refiner": _import_llm,
    "audio_focus": _import_audio_focus,
    "system_context": _import_system_context,
    "formatter": _import_formatter,
    "prompts": _import_prompts,
}


def _ensure_symbol(name: str):
    """Thread-safe lazy loader preserving module-level monkeypatches/mocks."""
    g = globals()
    if name in g:
        return g[name]
    loader = _LAZY_LOADERS.get(name)
    if loader is None:
        raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
    with _LAZY_LOCK:
        if name in g:
            return g[name]
        val = loader()
        g[name] = val
        return val


def ensure_heavy_modules(names=None):
    """Ensures heavy runtime dependencies are loaded before audio capture or processing."""
    targets = names or (
        "np", "sd", "AudioDSP", "llm_refiner", "system_context",
        "audio_focus", "crypto_audio", "batch_transcriber",
        "format_transcript", "cleanup_transcript",
        "get_precursor_context", "get_active_cascade_id", "prompts",
    )
    for sym in targets:
        try:
            _ensure_symbol(sym)
        except Exception:
            pass
    if names is None:
        _HEAVY_PRELOAD_DONE.set()


def __getattr__(name: str):
    if name in _LAZY_LOADERS:
        return _ensure_symbol(name)
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")

def log_uncaught_exception(exctype, value, tb):
    err_msg = "".join(traceback.format_exception(exctype, value, tb))
    try:
        if sys.stderr:
            sys.stderr.write(f"\n[FATAL EXCEPTION] {err_msg}\n")
            sys.stderr.flush()
    except Exception:
        pass
    _append_crash_log(f"\n--- {time.ctime()} ---\n{err_msg}\n")

sys.excepthook = log_uncaught_exception
if hasattr(threading, 'excepthook'):
    threading.excepthook = lambda args: log_uncaught_exception(args.exc_type, args.exc_value, args.exc_traceback)

BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
try:
    os.chdir(_log_dir if getattr(sys, "frozen", False) else BASE_DIR)
except Exception:
    pass

UI_DIR = os.path.join(BASE_DIR, "ui")
SOUNDS_DIR = os.path.join(BASE_DIR, "sounds")

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

_PORTAUDIO_REFRESH_LOCK = threading.RLock()
_SKIP_PSEUDO_MIC_NAMES = frozenset({
    "microsoft sound mapper - input",
    "primary sound capture driver",
})
_HOSTAPI_RANK_MAP = {
    "windows wasapi": 3,
    "windows directsound": 2,
    "mme": 1,
}
_APPCAPABILITY_STATUS_MAP = {
    0: ("denied_by_system", False),
    1: ("not_declared", False),
    2: ("denied_by_user", False),
    3: ("prompt_required", False),
    4: ("allowed", True),
}


def get_microphone_permission_status() -> dict:
    """Checks read-only Windows AppCapability consent state for microphone capture without bypassing OS checks."""
    fallback = {"status": "unknown", "code": None, "can_access": True}
    if os.name != "nt":
        return fallback
    statics = ctypes.c_void_p()
    cap_obj = ctypes.c_void_p()
    hs_cls = ctypes.c_void_p()
    hs_mic = ctypes.c_void_p()
    combase = None
    ro_inited = False
    try:
        combase = ctypes.WinDLL("combase.dll")
        ole32 = ctypes.WinDLL("ole32.dll")

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        combase.RoInitialize.argtypes = [ctypes.c_int]
        combase.RoInitialize.restype = ctypes.c_long
        combase.RoUninitialize.argtypes = []
        combase.RoUninitialize.restype = None
        combase.WindowsCreateString.argtypes = [wintypes.LPCWSTR, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)]
        combase.WindowsCreateString.restype = ctypes.c_long
        combase.WindowsDeleteString.argtypes = [ctypes.c_void_p]
        combase.WindowsDeleteString.restype = ctypes.c_long
        combase.RoGetActivationFactory.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_ubyte * 16),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        combase.RoGetActivationFactory.restype = ctypes.c_long
        ole32.IIDFromString.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(_GUID)]
        ole32.IIDFromString.restype = ctypes.c_long

        def _vt_call(obj_ptr, slot, restype, *args_spec):
            vtable = ctypes.cast(obj_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            fn_t = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *[t for t, _ in args_spec])
            return fn_t(vtable[slot])(obj_ptr, *[v for _, v in args_spec])

        hr_ro = combase.RoInitialize(1)
        if hr_ro in (0, 1):
            ro_inited = True

        guid = _GUID()
        # IAppCapabilityStatics IID
        if ole32.IIDFromString("{7C353E2A-46EE-44E5-AF3D-6AD3FC49BD22}", ctypes.byref(guid)) != 0:
            return fallback
        iid_bytes = (ctypes.c_ubyte * 16).from_buffer_copy(guid)

        cls_name = "Windows.Security.Authorization.AppCapabilityAccess.AppCapability"
        if combase.WindowsCreateString(cls_name, len(cls_name), ctypes.byref(hs_cls)) != 0:
            return fallback
        if combase.WindowsCreateString("microphone", 10, ctypes.byref(hs_mic)) != 0:
            return fallback
        if combase.RoGetActivationFactory(hs_cls, ctypes.byref(iid_bytes), ctypes.byref(statics)) != 0 or not statics.value:
            return fallback
        # IAppCapabilityStatics::Create(HSTRING, IAppCapability**) at vtable slot 8
        if _vt_call(statics, 8, ctypes.c_long, (ctypes.c_void_p, hs_mic), (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(cap_obj))) != 0 or not cap_obj.value:
            return fallback
        raw_status = ctypes.c_int32(-1)
        # IAppCapability::CheckAccess(AppCapabilityAccessStatus*) at vtable slot 9
        if _vt_call(cap_obj, 9, ctypes.c_long, (ctypes.POINTER(ctypes.c_int32), ctypes.byref(raw_status))) != 0:
            return fallback
        code = int(raw_status.value)
        label, can_access = _APPCAPABILITY_STATUS_MAP.get(code, ("unknown", True))
        return {"status": label, "code": code, "can_access": can_access}
    except Exception:
        return fallback
    finally:
        for ptr in (cap_obj, statics):
            if getattr(ptr, "value", None):
                try:
                    vt = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[2])(ptr)
                except Exception:
                    pass
        if combase is not None:
            for hs in (hs_mic, hs_cls):
                if getattr(hs, "value", None):
                    try:
                        combase.WindowsDeleteString(hs)
                    except Exception:
                        pass
            if ro_inited:
                try:
                    combase.RoUninitialize()
                except Exception:
                    pass


def _hostapi_rank(api_name: str) -> int:
    return _HOSTAPI_RANK_MAP.get(str(api_name or "").strip().lower(), 0)


def _get_default_input_index() -> int:
    """Safely extracts the PortAudio default input device index from sounddevice._InputOutputPair or sequence."""
    try:
        sd_mod = _ensure_symbol("sd")
        def_dev = getattr(sd_mod.default, "device", None)
        if def_dev is None:
            return -1
        if isinstance(def_dev, int):
            return int(def_dev)
        if def_dev[0] is not None:
            val = int(def_dev[0])
            return val if val >= 0 else -1
    except Exception:
        pass
    return -1


def _refresh_portaudio_table() -> bool:
    """Re-initializes PortAudio's device table safely under lock."""
    with _PORTAUDIO_REFRESH_LOCK:
        try:
            sd_mod = _ensure_symbol("sd")
            if hasattr(sd_mod, "_terminate") and hasattr(sd_mod, "_initialize"):
                sd_mod._terminate()
                sd_mod._initialize()
                return True
        except Exception:
            pass
    return False


def _match_mme_prefix_or_exact(name_a: str, name_b: str, api_a_rank: int = 0, api_b_rank: int = 0) -> bool:
    a = str(name_a or "").strip().lower()
    b = str(name_b or "").strip().lower()
    if not a or not b:
        return False
    if a == b:
        return True
    # Windows MME caps device names at 31 characters (MAXPNAMELEN - 1).
    if api_a_rank == 1 and len(a) >= 30 and len(b) > len(a) and b.startswith(a):
        return True
    if api_b_rank == 1 and len(b) >= 30 and len(a) > len(b) and a.startswith(b):
        return True
    return False


def enumerate_audio_input_devices(refresh: bool = False) -> list:
    """Lists unique active Windows microphone input devices cleanly, preferring WASAPI/DirectSound/MME over raw WDM-KS pins."""
    sd_mod = _ensure_symbol("sd")
    if refresh:
        _refresh_portaudio_table()
    try:
        devices = sd_mod.query_devices() or []
        hostapis = sd_mod.query_hostapis() or []
        default_in_indices = set()
        global_def = _get_default_input_index()
        if global_def >= 0:
            default_in_indices.add(global_def)
        for h in hostapis:
            try:
                api_rank = _hostapi_rank(h.get("name", ""))
                def_idx = h.get("default_input_device")
                if api_rank >= 1 and def_idx is not None and int(def_idx) >= 0:
                    default_in_indices.add(int(def_idx))
            except Exception:
                pass

        default_in_name = ""
        try:
            default_info = sd_mod.query_devices(kind="input")
            if isinstance(default_info, dict):
                default_in_name = str(default_info.get("name") or "").strip().lower()
        except Exception:
            pass

        standard_entries = []
        fallback_entries = []
        for idx, d in enumerate(devices):
            if int(d.get("max_input_channels") or 0) <= 0:
                continue
            name = str(d.get("name") or f"Device {idx}").strip()
            name_low = name.lower()
            if name_low in _SKIP_PSEUDO_MIC_NAMES:
                continue
            api_idx = d.get("hostapi")
            api_name = ""
            try:
                api_name = str(hostapis[api_idx].get("name", ""))
            except Exception:
                pass
            rank = _hostapi_rank(api_name)
            is_default = (idx == global_def) or (idx in default_in_indices) or (
                bool(default_in_name) and _match_mme_prefix_or_exact(name, default_in_name, rank, 1)
            )
            entry = {
                "index": idx,
                "name": name,
                "hostapi": api_name,
                "channels": int(d.get("max_input_channels") or 1),
                "samplerate": int(round(float(d.get("default_samplerate") or 48000))),
                "is_default": bool(is_default),
                "_rank": rank,
            }
            if rank >= 1:
                standard_entries.append(entry)
            else:
                # Exclude internal WDM-KS speaker feedback pins and unexpanded disconnected INF resource paths.
                if "pc speaker" in name_low or "@system32\\" in name_low:
                    continue
                fallback_entries.append(entry)

        candidates = standard_entries if standard_entries else fallback_entries
        candidates.sort(key=lambda e: (-e["_rank"], -int(e["is_default"]), -len(e["name"]), e["index"]))

        accepted = []
        for item in candidates:
            item_low = item["name"].lower()
            matched = None
            for existing in accepted:
                if existing["name"].lower() == item_low:
                    matched = existing
                    break
            if matched is None and item["_rank"] == 1 and len(item["name"]) >= 30:
                prefix_hits = [ex for ex in accepted if ex["_rank"] > 1 and ex["name"].lower().startswith(item_low)]
                if len(prefix_hits) == 1:
                    matched = prefix_hits[0]
            if matched is not None:
                if item["is_default"]:
                    matched["is_default"] = True
            else:
                accepted.append(dict(item))

        for item in accepted:
            item.pop("_rank", None)
        return sorted(accepted, key=lambda x: (not x["is_default"], x["name"].lower()))
    except Exception:
        return []


def resolve_mic_device_candidates(device_name: str = "") -> list:
    """Returns matching sounddevice input indices for a microphone name ordered WASAPI > DirectSound > MME."""
    desired = str(device_name or "").strip()
    if not desired:
        return []
    desired_low = desired.lower()
    try:
        sd_mod = _ensure_symbol("sd")
        devices = sd_mod.query_devices() or []
        hostapis = sd_mod.query_hostapis() or []
        default_idx = _get_default_input_index()
        std_matches = []
        fb_matches = []
        for idx, d in enumerate(devices):
            if int(d.get("max_input_channels") or 0) <= 0:
                continue
            name = str(d.get("name") or "").strip()
            name_low = name.lower()
            if name_low in _SKIP_PSEUDO_MIC_NAMES:
                continue
            api_idx = d.get("hostapi")
            api_name = ""
            try:
                api_name = str(hostapis[api_idx].get("name", ""))
            except Exception:
                pass
            rank = _hostapi_rank(api_name)
            exact = name_low == desired_low
            trunc_match = _match_mme_prefix_or_exact(name, desired, rank, 1)
            if not (exact or trunc_match):
                continue
            sort_key = (0 if exact else 1, -rank, -int(idx == default_idx), idx)
            if rank >= 1:
                std_matches.append((sort_key, idx))
            elif "pc speaker" not in name_low and "@system32\\" not in name_low:
                fb_matches.append((sort_key, idx))
        matches = std_matches if std_matches else fb_matches
        matches.sort(key=lambda pair: pair[0])
        return [idx for _, idx in matches]
    except Exception:
        return []


def _build_mic_open_error_message(raw_err, perm_info=None) -> tuple:
    """Produces a clear user-facing error message and Windows permission metadata when microphone open fails."""
    perm = perm_info if isinstance(perm_info, dict) else get_microphone_permission_status()
    err_str = str(raw_err or "").strip()
    err_low = err_str.lower()
    status = str(perm.get("status") or "unknown")
    looks_like_perm = (
        not perm.get("can_access", True)
        or "0x80010108" in err_low
        or "mme error 1" in err_low
        or "access is denied" in err_low
        or "permission" in err_low
    )
    if looks_like_perm:
        if status == "denied_by_system":
            return (
                "Microphone access is turned off in Windows Privacy Settings (System-wide). Enable Microphone access and try again.",
                perm,
            )
        label = status if status != "unknown" else "desktop_consent_required"
        return (
            f"Windows blocked microphone access ({label}). Open Windows Mic Privacy and allow Desktop Apps / AntigravityFlow to use your microphone.",
            perm,
        )
    if err_str:
        return (f"Unable to open microphone ({err_str})", perm)
    return ("Unable to open microphone for testing", perm)

# ---------------------------------------------------------------------------
# 1. Fast In-Memory Discovery via psutil (< 25ms)
# ---------------------------------------------------------------------------
def discover_antigravity_server_with_meta(raise_on_error=False, auto_start=True):
    return _ensure_symbol("llm_refiner").discover_server_with_meta(raise_on_error=raise_on_error, auto_start=auto_start)


def discover_antigravity_server(raise_on_error=False, auto_start=True):
    return _ensure_symbol("llm_refiner").discover_server(raise_on_error=raise_on_error, auto_start=auto_start)


_ANTIGRAVITY_STATUS_CACHE = {"ts": 0.0, "data": None}
_ANTIGRAVITY_STATUS_LOCK = threading.Lock()


def get_antigravity_status(refresh: bool = False) -> dict:
    """Returns cached or freshly scanned Antigravity installation metadata."""
    now = time.monotonic()
    with _ANTIGRAVITY_STATUS_LOCK:
        cached = _ANTIGRAVITY_STATUS_CACHE.get("data")
        if cached is not None and not refresh and (now - float(_ANTIGRAVITY_STATUS_CACHE.get("ts") or 0.0)) < 5.0:
            return dict(cached)
    info = _ensure_symbol("llm_refiner").detect_antigravity_installation(check_running_process=True)
    with _ANTIGRAVITY_STATUS_LOCK:
        _ANTIGRAVITY_STATUS_CACHE["ts"] = time.monotonic()
        _ANTIGRAVITY_STATUS_CACHE["data"] = dict(info)
    return info


# ---------------------------------------------------------------------------
# 2. Helper Utilities: Windows Paste, App Detection, Sound
# ---------------------------------------------------------------------------
def make_grpc_web_frame(payload_bytes: bytes, flag: int = 0) -> bytes:
    return bytes([flag]) + len(payload_bytes).to_bytes(4, byteorder="big") + payload_bytes

def parse_grpc_web_stream(stream):
    while True:
        try:
            header = stream.read(5)
            if not header or len(header) < 5:
                break
            flag = header[0]
            length = int.from_bytes(header[1:5], byteorder="big")
            payload = stream.read(length)
            if flag == 0:
                try:
                    yield json.loads(payload.decode("utf-8"))
                except Exception:
                    yield payload
            elif flag == 0x80:
                yield f"TRAILER: {payload.decode('utf-8', errors='replace')}"
        except Exception:
            break

KEY_RECORDING_LOCK = db.KEY_RECORDING_LOCK

def _remove_startup_folder_shortcuts():
    """Removes legacy Startup folder shortcuts/scripts so slow StartupFolder boots never shadow instant Registry launch."""
    if os.name != "nt":
        return
    startup_dirs = [
        os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs", "Startup"),
        os.path.join(os.environ.get("ProgramData", ""), "Microsoft", "Windows", "Start Menu", "Programs", "Startup"),
    ]
    targets = {
        "antigravityflow.lnk",
        "antigravity flow.lnk",
        "antigravityflowdaemon.lnk",
        "antigravityflow.vbs",
        "antigravityflow.bat",
        "run_silent.vbs",
    }
    for sdir in startup_dirs:
        if not sdir or not os.path.isdir(sdir):
            continue
        try:
            for fname in os.listdir(sdir):
                if fname.lower() in targets:
                    try:
                        os.remove(os.path.join(sdir, fname))
                    except Exception:
                        pass
        except Exception:
            pass

def _find_packaged_ui_exe():
    """Locates installed/packaged AntigravityFlow.exe across both --onedir and --onefile layouts."""
    candidates = []
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidates.extend([
            os.path.abspath(os.path.join(exe_dir, "..", "..", "AntigravityFlow.exe")),
            os.path.abspath(os.path.join(exe_dir, "..", "..", "..", "AntigravityFlow.exe")),
            os.path.abspath(os.path.join(exe_dir, "..", "AntigravityFlow.exe")),
        ])
    appdata_local = os.environ.get("LOCALAPPDATA", "")
    prog_files = os.environ.get("ProgramFiles", "")
    if appdata_local:
        candidates.append(os.path.join(appdata_local, "Programs", "AntigravityFlow", "AntigravityFlow.exe"))
    if prog_files:
        candidates.append(os.path.join(prog_files, "AntigravityFlow", "AntigravityFlow.exe"))
    for cand in candidates:
        if cand and os.path.exists(cand):
            return cand
    return None

_STARTUP_TASK_NAME = "AntigravityFlowStartup"


def _find_packaged_daemon_exe():
    """Locates installed/packaged AntigravityFlowDaemon.exe across both --onedir and --onefile layouts."""
    candidates = []
    if getattr(sys, "frozen", False):
        cur_exe = os.path.abspath(sys.executable)
        if os.path.basename(cur_exe).lower() == "antigravityflowdaemon.exe":
            return cur_exe
        exe_dir = os.path.dirname(cur_exe)
        candidates.append(os.path.join(exe_dir, "AntigravityFlowDaemon.exe"))
    appdata_local = os.environ.get("LOCALAPPDATA", "")
    prog_files = os.environ.get("ProgramFiles", "")
    for root_dir in (
        os.path.join(appdata_local, "Programs", "AntigravityFlow") if appdata_local else "",
        os.path.join(prog_files, "AntigravityFlow") if prog_files else "",
    ):
        if root_dir:
            candidates.append(os.path.join(root_dir, "resources", "bin", "AntigravityFlowDaemon", "AntigravityFlowDaemon.exe"))
            candidates.append(os.path.join(root_dir, "resources", "bin", "AntigravityFlowDaemon.exe"))
    for cand in candidates:
        if cand and os.path.exists(cand):
            return cand
    return None


def _resolve_autostart_launch_spec() -> dict:
    """Resolves lightweight daemon-first startup binary/args so hotkeys & tray come up without browser lag."""
    daemon_exe = _find_packaged_daemon_exe()
    if daemon_exe:
        return {
            "command": daemon_exe,
            "arguments": "--autostart",
            "workdir": db.DATA_DIR,
            "reg_cmd": f'"{daemon_exe}" --autostart',
        }
    installed_ui = _find_packaged_ui_exe()
    if installed_ui:
        return {
            "command": installed_ui,
            "arguments": "--hidden",
            "workdir": os.path.dirname(installed_ui),
            "reg_cmd": f'"{installed_ui}" --hidden',
        }
    python_exe = sys.executable
    pythonw_exe = os.path.join(os.path.dirname(python_exe), "pythonw.exe")
    exec_bin = pythonw_exe if os.path.exists(pythonw_exe) else python_exe
    script_path = os.path.abspath(__file__)
    return {
        "command": exec_bin,
        "arguments": f'"{script_path}" --autostart',
        "workdir": os.path.dirname(script_path),
        "reg_cmd": f'"{exec_bin}" "{script_path}" --autostart',
    }


def _is_task_manager_autostart_disabled() -> bool:
    """Checks Windows StartupApproved\\Run binary byte so user Task Manager Disable choices are respected."""
    if os.name != "nt":
        return False
    approved_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, approved_path, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, "AntigravityFlow")
            if isinstance(val, (bytes, bytearray)) and len(val) >= 1:
                return (int(val[0]) % 2) == 1
    except FileNotFoundError:
        return False
    except Exception:
        return False
    return False


def build_startup_task_xml(spec: dict, user_id: str = "") -> str:
    """Generates per-user Task Scheduler LogonTrigger XML with zero delay and battery/unlimited lifetime flags."""
    uid = (user_id or "").strip()
    if not uid:
        dom = (os.environ.get("USERDOMAIN") or "").strip()
        usr = (os.environ.get("USERNAME") or "").strip()
        uid = f"{dom}\\{usr}" if (dom and usr) else (usr or dom)
    uid_esc = _xml_escape(uid)
    cmd_esc = _xml_escape(spec.get("command") or "")
    args_str = str(spec.get("arguments") or "").strip()
    wd_str = str(spec.get("workdir") or "").strip()
    args_tag = f"\n      <Arguments>{_xml_escape(args_str)}</Arguments>" if args_str else ""
    wd_tag = f"\n      <WorkingDirectory>{_xml_escape(wd_str)}</WorkingDirectory>" if wd_str else ""
    uid_tag = f"\n      <UserId>{uid_esc}</UserId>" if uid_esc else ""
    principal_uid = f"\n      <UserId>{uid_esc}</UserId>" if uid_esc else ""
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\r\n'
        '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\r\n'
        '  <RegistrationInfo>\r\n'
        '    <Author>AntigravityFlow</Author>\r\n'
        '    <Description>Starts AntigravityFlow background dictation engine at user logon.</Description>\r\n'
        '  </RegistrationInfo>\r\n'
        '  <Triggers>\r\n'
        '    <LogonTrigger>\r\n'
        '      <Enabled>true</Enabled>' + uid_tag + '\r\n'
        '    </LogonTrigger>\r\n'
        '  </Triggers>\r\n'
        '  <Principals>\r\n'
        '    <Principal id="Author">' + principal_uid + '\r\n'
        '      <LogonType>InteractiveToken</LogonType>\r\n'
        '      <RunLevel>LeastPrivilege</RunLevel>\r\n'
        '    </Principal>\r\n'
        '  </Principals>\r\n'
        '  <Settings>\r\n'
        '    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\r\n'
        '    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\r\n'
        '    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\r\n'
        '    <AllowHardTerminate>false</AllowHardTerminate>\r\n'
        '    <StartWhenAvailable>true</StartWhenAvailable>\r\n'
        '    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>\r\n'
        '    <AllowStartOnDemand>true</AllowStartOnDemand>\r\n'
        '    <Enabled>true</Enabled>\r\n'
        '    <Hidden>true</Hidden>\r\n'
        '    <RunOnlyIfIdle>false</RunOnlyIfIdle>\r\n'
        '    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>\r\n'
        '    <Priority>6</Priority>\r\n'
        '  </Settings>\r\n'
        '  <Actions Context="Author">\r\n'
        '    <Exec>\r\n'
        f'      <Command>{cmd_esc}</Command>{args_tag}{wd_tag}\r\n'
        '    </Exec>\r\n'
        '  </Actions>\r\n'
        '</Task>\r\n'
    )


def _sync_scheduled_startup_task(enable: bool, spec: dict = None) -> bool:
    """Creates or removes zero-delay user logon Scheduled Task without requiring admin elevation."""
    if os.name != "nt":
        return False
    creation_flags = 0x08000000
    try:
        if not enable:
            subprocess.run(
                ["schtasks.exe", "/Delete", "/TN", _STARTUP_TASK_NAME, "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
                timeout=6,
            )
            return True
        target_spec = spec or _resolve_autostart_launch_spec()
        xml_text = build_startup_task_xml(target_spec)
        fd, tmp_xml = tempfile.mkstemp(prefix="agf_task_", suffix=".xml")
        os.close(fd)
        try:
            with open(tmp_xml, "wb") as f:
                f.write(b"\xff\xfe" + xml_text.encode("utf-16-le"))
            res = subprocess.run(
                ["schtasks.exe", "/Create", "/TN", _STARTUP_TASK_NAME, "/XML", tmp_xml, "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
                timeout=8,
            )
            return res.returncode == 0
        finally:
            try:
                if os.path.exists(tmp_xml):
                    os.remove(tmp_xml)
            except OSError:
                pass
    except Exception:
        return False


def register_windows_restart(args: str = "--autostart") -> bool:
    """Registers the daemon with Windows Restart Manager for seamless OS update/recovery restarts."""
    if os.name != "nt":
        return False
    try:
        kernel32 = ctypes.windll.kernel32
        fn = getattr(kernel32, "RegisterApplicationRestart", None)
        if fn is None:
            return False
        fn.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
        fn.restype = ctypes.c_long
        return int(fn(str(args or "--autostart"), 0)) == 0
    except Exception:
        return False


def set_windows_autostart(enable: bool, respect_task_manager: bool = False):
    """Configures instant daemon-first logon via Task Scheduler LogonTrigger + HKCU Run registry key."""
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    val_name = "AntigravityFlow"
    approved_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
    legacy_names = (
        "com.antigravityflow.app",
        "electron.app.AntigravityFlow",
        "electron.app.antigravity-flow",
        "AntigravityFlowDaemon",
    )

    _remove_startup_folder_shortcuts()

    for reg_subkey in (key_path, approved_path):
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_subkey, 0, winreg.KEY_SET_VALUE)
            for old_name in legacy_names:
                try:
                    winreg.DeleteValue(k, old_name)
                except FileNotFoundError:
                    pass
            winreg.CloseKey(k)
        except Exception:
            pass

    if respect_task_manager and enable and _is_task_manager_autostart_disabled():
        _sync_scheduled_startup_task(False)
        return False

    spec = _resolve_autostart_launch_spec()
    cmd = spec["reg_cmd"]

    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE)
        if enable:
            winreg.SetValueEx(key, val_name, 0, winreg.REG_SZ, cmd)
            if not respect_task_manager:
                try:
                    appr_key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, approved_path, 0, winreg.KEY_SET_VALUE)
                    try:
                        winreg.DeleteValue(appr_key, val_name)
                    except FileNotFoundError:
                        pass
                    winreg.CloseKey(appr_key)
                except Exception:
                    pass
        else:
            try:
                winreg.DeleteValue(key, val_name)
            except FileNotFoundError:
                pass
            try:
                appr_key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, approved_path, 0, winreg.KEY_SET_VALUE)
                try:
                    winreg.DeleteValue(appr_key, val_name)
                except FileNotFoundError:
                    pass
                winreg.CloseKey(appr_key)
            except Exception:
                pass
        winreg.CloseKey(key)
        _sync_scheduled_startup_task(bool(enable), spec=spec)
        return True
    except Exception as e:
        print(f"[Autostart] Error updating startup configuration: {e}")
        return False

def play_sound(cue_type, enabled):
    if not enabled:
        return
    try:
        if cue_type == "start":
            wav_file = os.path.join(SOUNDS_DIR, "start.wav")
            if os.path.exists(wav_file):
                winsound.PlaySound(wav_file, winsound.SND_FILENAME | winsound.SND_ASYNC)
            else:
                winsound.PlaySound("SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC)
        elif cue_type == "switch":
            wav_file = os.path.join(SOUNDS_DIR, "switch.wav")
            if os.path.exists(wav_file):
                winsound.PlaySound(wav_file, winsound.SND_FILENAME | winsound.SND_ASYNC)
            else:
                winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS | winsound.SND_ASYNC)
        else: # "stop" or "done"
            wav_file = os.path.join(SOUNDS_DIR, "stop.wav")
            if os.path.exists(wav_file):
                winsound.PlaySound(wav_file, winsound.SND_FILENAME | winsound.SND_ASYNC)
            else:
                winsound.PlaySound("SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC)
    except Exception:
        pass

def get_foreground_window_info():
    app_name = "Desktop"
    window_title = ""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if hwnd:
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buff = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buff, length + 1)
                window_title = buff.value
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value:
                app_name = psutil.Process(pid.value).name()
    except Exception:
        pass
    return app_name, window_title

def get_foreground_app():
    return get_foreground_window_info()[0]

def paste_all_at_once(text: str, mode: str = "auto"):
    """Inserts formatted text via zero-clipboard SendInput Unicode (when eligible) or preserved clipboard Ctrl+V."""
    _ensure_symbol("system_context").paste_cleanly(text, mode=mode)

_BRIDGE_TOKEN_LOCK = threading.Lock()
_BRIDGE_TOKEN_CACHE = None


def _get_bridge_token_path() -> str:
    return os.path.join(db.DATA_DIR, "bridge.token")


def _read_bridge_token_from_disk() -> str:
    token_path = _get_bridge_token_path()
    try:
        if os.path.exists(token_path):
            with open(token_path, "r", encoding="utf-8") as f:
                tok = f.read().strip()
            if len(tok) >= 32:
                return tok
    except Exception:
        pass
    return ""


def _write_bridge_token_atomic(token: str):
    token_path = _get_bridge_token_path()
    os.makedirs(os.path.dirname(os.path.abspath(token_path)), exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".aftok_", dir=os.path.dirname(os.path.abspath(token_path)))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(token)
            f.flush()
        os.replace(tmp_path, token_path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass


def init_bridge_token(rotate_if_idle: bool = True) -> str:
    """Initializes or adopts the shared localhost HTTP bridge token between Daemon and Electron."""
    global _BRIDGE_TOKEN_CACHE
    with _BRIDGE_TOKEN_LOCK:
        env_tok = (os.environ.get("ANTIGRAVITYFLOW_BRIDGE_TOKEN") or "").strip()
        if len(env_tok) >= 32:
            _BRIDGE_TOKEN_CACHE = env_tok
            if _read_bridge_token_from_disk() != env_tok:
                _write_bridge_token_atomic(env_tok)
            return env_tok

        if not rotate_if_idle or _is_ui_bridge_alive(timeout=0.25):
            disk_tok = _read_bridge_token_from_disk()
            if disk_tok:
                _BRIDGE_TOKEN_CACHE = disk_tok
                return disk_tok

        tok = secrets.token_hex(32)
        _write_bridge_token_atomic(tok)
        _BRIDGE_TOKEN_CACHE = tok
        return tok


def get_bridge_token(force_reload: bool = False) -> str:
    global _BRIDGE_TOKEN_CACHE
    with _BRIDGE_TOKEN_LOCK:
        if not force_reload and _BRIDGE_TOKEN_CACHE:
            return _BRIDGE_TOKEN_CACHE
        disk_tok = _read_bridge_token_from_disk()
        if disk_tok:
            _BRIDGE_TOKEN_CACHE = disk_tok
            return disk_tok
        env_tok = (os.environ.get("ANTIGRAVITYFLOW_BRIDGE_TOKEN") or "").strip()
        if len(env_tok) >= 32:
            _BRIDGE_TOKEN_CACHE = env_tok
            return env_tok
        return _BRIDGE_TOKEN_CACHE or ""


def _post_ui_bridge(payload: dict, timeout: float = 0.35) -> bool:
    """Sends an authenticated local POST command to Electron UI bridge (127.0.0.1:48199)."""
    data = json.dumps(payload).encode("utf-8")
    for attempt in range(2):
        tok = get_bridge_token(force_reload=(attempt > 0))
        headers = {"content-type": "application/json"}
        if tok:
            headers["X-AntigravityFlow-Token"] = tok
        req = urllib.request.Request("http://127.0.0.1:48199", data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as res:
                if res.status == 200:
                    return True
        except urllib.error.HTTPError as he:
            if he.code in (401, 403) and attempt == 0:
                continue
            return False
        except Exception:
            return False
    return False


def _ensure_ui_and_replay_bridge(payload: dict):
    """Launches Electron UI quietly on demand when an interactive hotkey fires before UI pre-warm."""
    global _UI_LAST_LAUNCH_TS
    action = str(payload.get("action") or "")
    launch_args = ["--hidden", "--summon-assistant"] if action == "summon" else ["--hidden"]
    if action == "show-dashboard":
        launch_args = []
    with _UI_LAUNCH_LOCK:
        if not _is_ui_bridge_alive(timeout=0.25):
            now_m = time.monotonic()
            if (now_m - _UI_LAST_LAUNCH_TS) > 3.5:
                _UI_LAST_LAUNCH_TS = now_m
                _spawn_ui_process(launch_args)
    deadline = time.monotonic() + 7.0
    while time.monotonic() < deadline:
        if _post_ui_bridge(payload, timeout=0.35):
            return True
        time.sleep(0.15)
    return False


def notify_assistant_bridge(action: str, text: str = "", state: str = "idle"):
    """Notifies Electron Desktop Assistant window via authenticated local HTTP bridge, waking UI on demand if closed."""
    payload = {"action": action, "text": text, "state": state}
    if _post_ui_bridge(payload, timeout=0.35):
        return
    if action in ("summon", "query", "show", "toggle", "show-dashboard", "check-updates", "livetalk-toggle", "livetalk-open") or (
        action == "voice-state" and state != "idle"
    ):
        _ensure_ui_and_replay_bridge(payload)

def is_conversational_query(text: str) -> bool:
    """Detects whether spoken input is a conversational inquiry vs an active write/paste directive."""
    t = text.lower().strip()
    write_prefixes = ("write ", "type ", "insert ", "draft ", "paste ", "generate code ", "create a function ")
    if any(t.startswith(p) for p in write_prefixes):
        return False
    question_starters = ("what ", "what's ", "why ", "how ", "who ", "when ", "where ", "can you explain", "explain ", "tell me ", "is there ", "should i ", "which ", "describe ")
    if any(t.startswith(s) for s in question_starters) or t.endswith("?"):
        return True
    return False

def _handle_desktop_livetalk_cmd(daemon_instance, action_name: str, data: dict = None) -> dict:
    """Allows LiveTalk Cascade Thinker to cleanly end/restart/mute the LiveTalk voice call itself."""
    act = str(action_name or "end").strip().lower().replace("-", "_")
    payload = dict(data or {})
    if act in ("end", "end_call", "end_livetalk", "livetalk_end", "close", "close_livetalk"):
        if payload.get("dry_run"):
            return {"success": True, "action": "end_call", "dry_run": True}
        try:
            delay_s = max(0.05, min(2.0, float(payload.get("delay_sec") if payload.get("delay_sec") is not None else 0.25)))
        except Exception:
            delay_s = 0.25

        def _close_later():
            try:
                notify_assistant_bridge("livetalk-close", "")
            except Exception:
                pass
            if daemon_instance is not None:
                try:
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    lt_mgr.stop()
                except Exception:
                    pass

        threading.Timer(delay_s, _close_later).start()
        return {"success": True, "action": "end_call", "closing_in_sec": delay_s}

    if daemon_instance is None:
        return {"success": False, "error": "Daemon unavailable"}
    lt_mgr = daemon_instance.get_livetalk_manager()
    if act == "new_chat":
        if payload.get("dry_run"):
            return {"success": True, "action": "new_chat", "dry_run": True}
        res = lt_mgr.new_conversation()
        try:
            notify_assistant_bridge("livetalk-new-chat", str((res or {}).get("cascade_id") or ""))
        except Exception:
            pass
        return res
    if act == "mute":
        return lt_mgr.set_muted(True)
    if act == "unmute":
        return lt_mgr.set_muted(False)
    return {"success": False, "error": f"Unknown LiveTalk command '{action_name}'"}


def _dispatch_desktop_http(req_path: str, payload: dict = None, qs: dict = None, daemon_instance=None) -> tuple[int, dict]:
    """Dispatches authenticated /desktop/* HTTP requests to Per-Monitor DPI desktop_control."""
    import desktop_control

    data = dict(payload or {})
    query = dict(qs or {})

    def _q_str(key: str, default: str = "") -> str:
        if key in data and data[key] is not None:
            return str(data[key])
        vals = query.get(key)
        return str(vals[0]) if vals else default

    def _q_bool(key: str, default: bool = True) -> bool:
        if key in data and data[key] is not None:
            val = data[key]
            if isinstance(val, bool):
                return val
            return str(val).strip().lower() not in ("0", "false", "no", "off")
        vals = query.get(key)
        if vals:
            return str(vals[0]).strip().lower() not in ("0", "false", "no", "off")
        return default

    if req_path == "/desktop/camera":
        pref_idx = int(data.get("prefer_index") if data.get("prefer_index") is not None else (query.get("prefer_index") or [-1])[0])
        return 200, desktop_control.capture_camera_snapshot(
            save_path=_q_str("save_path", ""),
            prefer_index=pref_idx,
        )
    if req_path == "/desktop/inspect":
        raw_q = data.get("quality") if data.get("quality") is not None else (query.get("quality") or [78])[0]
        return 200, desktop_control.capture_annotated_screen(
            window_title_filter=_q_str("title", ""),
            save_path=_q_str("save_path", ""),
            draw_grid=_q_bool("draw_grid", True),
            draw_marks=_q_bool("draw_marks", True),
            include_uia=_q_bool("include_uia", True),
            include_b64=_q_bool("include_b64", False),
            window_only=_q_bool("window_only", False),
            quality=int(raw_q or 78),
        )
    if req_path == "/desktop/windows":
        max_w = int(data.get("max_windows") or (query.get("max_windows") or [25])[0] or 25)
        return 200, desktop_control.list_open_windows(max_windows=max_w)
    if req_path == "/desktop/sound":
        return 200, desktop_control.system_sound(
            action=_q_str("action", _q_str("command", "status")),
            level=data.get("level"),
            delta=data.get("delta"),
            device=_q_str("device", ""),
            flow=_q_str("flow", "output"),
            app=_q_str("app", ""),
            dry_run=bool(data.get("dry_run", False)),
        )
    if req_path == "/desktop/system":
        return 200, desktop_control.system_control(
            action=_q_str("action", _q_str("command", "status")),
            level=data.get("level"),
            delta=data.get("delta"),
            panel=_q_str("panel", ""),
            window_title=_q_str("window_title", _q_str("title", "")),
            dry_run=bool(data.get("dry_run", False)),
        )
    if req_path == "/desktop/livetalk":
        act = _q_str("action", "end")
        return 200, _handle_desktop_livetalk_cmd(daemon_instance, act, data)
    if req_path == "/desktop/clipboard":
        act = str(data.get("action") or "").strip().lower()
        if "text" in data or act in ("write", "set", "paste"):
            return 200, desktop_control.write_clipboard(
                text=str(data.get("text") or ""),
                paste_now=_q_bool("paste_now", act == "paste"),
                press_enter=_q_bool("press_enter", False),
                window_title=_q_str("window_title", _q_str("window", "")),
                process_name=_q_str("process", ""),
                allow_self=_q_bool("allow_self", False),
            )
        return 200, desktop_control.read_clipboard()
    if req_path == "/desktop/launch":
        return 200, desktop_control.launch_app_and_focus(
            target=str(data.get("target") or data.get("url") or data.get("app") or ""),
            args=str(data.get("args") or ""),
            title_hint=str(data.get("title_hint") or data.get("title") or ""),
            process_hint=str(data.get("process_hint") or data.get("process") or ""),
            wait_sec=float(data.get("wait_sec") if data.get("wait_sec") is not None else 4.5),
            dry_run=bool(data.get("dry_run", False)),
        )
    if req_path == "/desktop/act":
        res = desktop_control.run_desktop_sequence(
            [data],
            stop_on_error=True,
            default_delay_ms=0,
            dry_run=bool(data.get("dry_run", False)),
            livetalk_handler=lambda c, p: _handle_desktop_livetalk_cmd(daemon_instance, c, p),
        )
        first = (res.get("results") or [{}])[0]
        if first:
            first.setdefault("success", bool(res.get("success")))
            return 200, first
        return 200, res
    if req_path == "/desktop/seq":
        raw_steps = data.get("steps")
        # PowerShell 5.1 ConvertTo-Json wraps ConvertFrom-Json arrays as {"value": [...], "Count": N}
        if isinstance(raw_steps, dict) and isinstance(raw_steps.get("value"), list):
            raw_steps = raw_steps["value"]
        return 200, desktop_control.run_desktop_sequence(
            steps=list(raw_steps or []),
            stop_on_error=bool(data.get("stop_on_error", True)),
            default_delay_ms=int(data.get("default_delay_ms") if data.get("default_delay_ms") is not None else 110),
            dry_run=bool(data.get("dry_run", False)),
            livetalk_handler=lambda c, p: _handle_desktop_livetalk_cmd(daemon_instance, c, p),
        )
    return 404, {"success": False, "error": f"Unknown desktop endpoint: {req_path}"}


def start_daemon_control_server(daemon_instance, port=48198):
    """Starts a multi-threaded, token-authenticated local HTTP server for Electron to trigger
    or toggle dictation and run in-process AI/audio/vault requests with zero cold start."""
    init_bridge_token(rotate_if_idle=True)
    from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
    from urllib.parse import parse_qs, urlparse

    def _is_allowed_local_host(host_val: str) -> bool:
        if not host_val:
            return True
        host = host_val.strip().lower()
        return host in ("127.0.0.1", f"127.0.0.1:{port}", "localhost", f"localhost:{port}")

    class DaemonControlHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _drain_small_body(self, max_bytes: int = 65536):
            try:
                cl = int(self.headers.get("Content-Length", 0) or 0)
                if 0 < cl <= max_bytes:
                    self.rfile.read(cl)
            except Exception:
                pass

        def _authorize(self, require_token: bool = True) -> bool:
            if not _is_allowed_local_host(self.headers.get("Host", "")):
                self._drain_small_body()
                self._send_json(403, {"success": False, "error": "Forbidden host"})
                return False
            if self.headers.get("Origin"):
                self._drain_small_body()
                self._send_json(403, {"success": False, "error": "Cross-origin requests are not allowed"})
                return False
            sec_fetch = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
            if sec_fetch and sec_fetch != "none":
                self._drain_small_body()
                self._send_json(403, {"success": False, "error": "Browser fetch requests are not allowed"})
                return False
            if not require_token:
                return True
            provided = (self.headers.get("X-AntigravityFlow-Token") or "").strip()
            expected = get_bridge_token()
            if expected and provided and hmac.compare_digest(provided, expected):
                return True
            # Reload from disk once in case token was rotated on peer startup
            refreshed = get_bridge_token(force_reload=True)
            if refreshed and provided and hmac.compare_digest(provided, refreshed):
                return True
            self._drain_small_body()
            self._send_json(401, {"success": False, "error": "Unauthorized local bridge request"})
            return False

        def _send_json(self, code: int, payload):
            try:
                body = json.dumps(payload, ensure_ascii=False).encode('utf-8', errors='replace')
            except Exception:
                body = json.dumps(payload, ensure_ascii=True, default=str).encode('utf-8')
            try:
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Connection', 'close')
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(body)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass

        def do_GET(self):
            parsed_url = urlparse(self.path)
            req_path = parsed_url.path
            if req_path == "/health":
                if not self._authorize(require_token=False):
                    return
                self._send_json(200, {
                    "status": "ok",
                    "app": "AntigravityFlow",
                    "frozen": bool(getattr(sys, "frozen", False)),
                    "exe_sig": _DAEMON_EXE_SIG,
                })
                return
            if not self._authorize(require_token=True):
                return
            stream_headers_sent = False
            try:
                if req_path == "/assistant/macros":
                    macros = db.get_macros()
                    self._send_json(200, {"success": True, "data": macros})
                    return
                elif req_path == "/assistant/history":
                    qs = parse_qs(parsed_url.query or "")
                    q = (qs.get("q") or [""])[0]
                    raw_lim = (qs.get("limit") or [""])[0]
                    lim = int(raw_lim) if str(raw_lim).strip().isdigit() else None
                    items = db.search_history(q, limit=lim) if q else db.get_history(limit=lim)
                    self._send_json(200, {"success": True, "data": items})
                    return
                elif req_path == "/assistant/storage/stats":
                    self._send_json(200, db.get_storage_stats())
                    return
                elif req_path == "/assistant/models":
                    import assistant_service
                    res = assistant_service.get_available_models_catalog()
                    self._send_json(200, res)
                    return
                elif req_path == "/tts/voices":
                    import edge_tts_service
                    bundle = edge_tts_service.get_voices_bundle()
                    self._send_json(200, bundle)
                    return
                elif req_path == "/byok/status":
                    import gemini_byok_service
                    self._send_json(200, gemini_byok_service.get_status())
                    return
                elif req_path == "/status":
                    llm_mod = _ensure_symbol("llm_refiner")
                    ag_info = get_antigravity_status()
                    local_auth = llm_mod.get_antigravity_local_auth_state()
                    if not getattr(daemon_instance, "is_recording", False):
                        daemon_instance.reconcile_auth_state(local_auth)
                    ag_logged_out = bool(getattr(daemon_instance, "_auth_logged_out", False))
                    if getattr(daemon_instance, "_auth_authenticated", False) and getattr(daemon_instance, "_auth_email", ""):
                        ag_email = (getattr(daemon_instance, "_auth_email", "") or "").strip()
                        ag_name = (getattr(daemon_instance, "_auth_name", "") or local_auth.get("name") or "").strip()
                    else:
                        ag_email = (getattr(daemon_instance, "_auth_email", "") or local_auth.get("email") or "").strip()
                        ag_name = (getattr(daemon_instance, "_auth_name", "") or local_auth.get("name") or "").strip()
                    ag_authenticated = bool(
                        not ag_logged_out
                        and (
                            getattr(daemon_instance, "_auth_authenticated", False)
                            or (local_auth.get("vscdb_present") and local_auth.get("signed_in") is True)
                        )
                    )
                    status_payload = {
                        "status": "ok",
                        "app": "AntigravityFlow",
                        "frozen": bool(getattr(sys, "frozen", False)),
                        "exe_sig": _DAEMON_EXE_SIG,
                        "ls_connected": bool(daemon_instance.port and daemon_instance.csrf_token and ag_authenticated),
                        "ls_port": daemon_instance.port if ag_authenticated else None,
                        "ls_scheme": getattr(daemon_instance, "scheme", "https") if (ag_authenticated and daemon_instance.port) else None,
                        "recording": bool(daemon_instance.is_recording),
                        "antigravity_installed": bool(ag_info.get("installed")),
                        "antigravity_running": bool(ag_info.get("running")),
                        "antigravity_source": ag_info.get("source"),
                        "antigravity_authenticated": ag_authenticated,
                        "antigravity_logged_out": ag_logged_out,
                        "antigravity_email": ag_email if ag_authenticated else "",
                        "antigravity_name": ag_name if ag_authenticated else "",
                        "antigravity_download_url": ag_info.get("download_url", llm_mod.ANTIGRAVITY_DOWNLOAD_URL),
                        "antigravity_website_url": ag_info.get("website_url", llm_mod.ANTIGRAVITY_WEBSITE_URL),
                    }
                    self._send_json(200, status_payload)
                    return
                elif req_path == "/auth/login/status":
                    llm_mod = _ensure_symbol("llm_refiner")
                    res = llm_mod.get_antigravity_login_status()
                    if res.get("phase") == "success":
                        daemon_instance._consecutive_signed_out = 0
                        daemon_instance._auth_logged_out = False
                        try:
                            daemon_instance.ensure_connected(auto_start=False)
                        except Exception:
                            pass
                    self._send_json(200, res)
                    return
                elif req_path == "/antigravity-status":
                    ag_info = get_antigravity_status(refresh=True)
                    self._send_json(200, {"success": True, **ag_info})
                    return
                elif req_path == "/assistant/quota":
                    try:
                        import quota_service
                        res = quota_service.get_quota_summary()
                    except Exception as q_err:
                        res = {"success": False, "error": str(q_err)}
                    self._send_json(200, res)
                    return
                elif req_path == "/assistant/vocabulary":
                    import formatter
                    res = formatter.load_vocabulary()
                    self._send_json(200, {"success": True, "data": res})
                    return
                elif req_path == "/assistant/screenshot":
                    import assistant_service
                    res = assistant_service.capture_screen()
                    self._send_json(200, res)
                    return
                elif req_path == "/assistant/audio-devices":
                    qs = parse_qs(parsed_url.query or "")
                    do_refresh = (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes")
                    devices_out = daemon_instance.list_audio_input_devices(refresh=do_refresh)
                    self._send_json(200, {
                        "success": True,
                        "devices": devices_out,
                        "permission": get_microphone_permission_status(),
                    })
                    return
                elif req_path == "/assistant/voice-stream":
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
                    self.send_header('Cache-Control', 'no-cache')
                    self.end_headers()
                    stream_headers_sent = True
                    q = daemon_instance.register_voice_listener()
                    try:
                        snap = daemon_instance.get_voice_snapshot()
                        self.wfile.write((json.dumps(snap) + "\n").encode("utf-8"))
                        self.wfile.flush()
                        while not getattr(daemon_instance, "_shutting_down", False):
                            try:
                                evt = q.get(timeout=12.0)
                            except queue.Empty:
                                evt = {"type": "ping", "recording": bool(daemon_instance.is_recording)}
                            self.wfile.write((json.dumps(evt) + "\n").encode("utf-8"))
                            self.wfile.flush()
                    except Exception:
                        pass
                    finally:
                        daemon_instance.unregister_voice_listener(q)
                    return
                elif req_path == "/livetalk/status":
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    qs_map = parse_qs(parsed_url.query or "")
                    inc_relay = str((qs_map.get("include_relay") or [""])[0]).strip().lower() in ("1", "true", "yes")
                    byok_lt = getattr(daemon_instance, "_byok_livetalk", None)
                    if byok_lt is not None and getattr(byok_lt, "active", False):
                        self._send_json(200, byok_lt.status_payload(state="listening"))
                        return
                    self._send_json(200, lt_mgr.get_status(include_relay=inc_relay))
                    return
                elif req_path == "/livetalk/events":
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
                    self.send_header('Cache-Control', 'no-cache')
                    self.end_headers()
                    stream_headers_sent = True
                    q = lt_mgr.register_listener()
                    try:
                        snap = lt_mgr.get_status()
                        snap["type"] = "status"
                        self.wfile.write((json.dumps(snap, ensure_ascii=False) + "\n").encode("utf-8"))
                        self.wfile.flush()
                        while not getattr(daemon_instance, "_shutting_down", False):
                            try:
                                evt = q.get(timeout=12.0)
                            except queue.Empty:
                                evt = {"type": "ping", "active": bool(lt_mgr.active), "state": lt_mgr.state}
                            self.wfile.write((json.dumps(evt, ensure_ascii=False) + "\n").encode("utf-8"))
                            self.wfile.flush()
                    except Exception:
                        pass
                    finally:
                        lt_mgr.unregister_listener(q)
                    return
                elif req_path.startswith("/desktop/"):
                    qs = parse_qs(parsed_url.query or "")
                    code, resp = _dispatch_desktop_http(req_path, payload=None, qs=qs, daemon_instance=daemon_instance)
                    self._send_json(code, resp)
                    return
                self._send_json(404, {"success": False, "error": "Not found"})
            except Exception as e:
                _append_crash_log(f"\n--- {time.ctime()} GET '{req_path}' error ---\n{traceback.format_exc()}\n")
                if not stream_headers_sent:
                    try:
                        self._send_json(500, {"success": False, "error": str(e)})
                    except Exception:
                        pass

        def do_POST(self):
            if not self._authorize(require_token=True):
                return
            parsed_url = urlparse(self.path)
            req_path = parsed_url.path
            try:
                length = int(self.headers.get('Content-Length', 0) or 0)
                body = self.rfile.read(length) if length > 0 else b'{}'
                data = json.loads(body.decode('utf-8') or '{}')
                if req_path in ("/status", "/health"):
                    status_payload = {
                        "status": "ok",
                        "app": "AntigravityFlow",
                        "ls_connected": bool(daemon_instance.port and daemon_instance.csrf_token),
                        "ls_port": daemon_instance.port,
                        "recording": bool(daemon_instance.is_recording)
                    }
                    self._send_json(200, status_payload)
                    return
                elif req_path == "/reload-config":
                    threading.Thread(target=daemon_instance.reload_config, kwargs={"connect_async": True}, daemon=True).start()
                    self._send_json(200, {"success": True})
                    return
                elif req_path == "/pill/preview":
                    if daemon_instance.pill:
                        daemon_instance.pill.apply_config(db.load_config())
                        daemon_instance.pill.show_preview(float(data.get("duration", 3.5) or 3.5))
                    self._send_json(200, {"success": True})
                    return
                elif req_path == "/audio/mic-test/start":
                    res = daemon_instance.start_mic_test(
                        duration_sec=float(data.get("duration", 20.0) or 20.0),
                        device_name=data.get("device"),
                    )
                    self._send_json(200, res)
                    return
                elif req_path == "/audio/mic-test/stop":
                    daemon_instance.stop_mic_test()
                    self._send_json(200, {"success": True})
                    return
                elif req_path == "/system/suspend":
                    threading.Thread(target=daemon_instance.handle_system_suspend, daemon=True).start()
                    self._send_json(200, {"success": True})
                    return
                elif req_path == "/system/resume":
                    threading.Thread(target=daemon_instance.handle_system_resume, daemon=True).start()
                    self._send_json(200, {"success": True})
                    return
                elif req_path == "/assistant/audio/decrypt":
                    item_id = data.get("id")
                    if item_id is None:
                        self._send_json(400, {"success": False, "error": "Missing recording id"})
                        return
                    rec_path = os.path.join(db.RECORDINGS_DIR, f"{int(item_id)}.enc")
                    rec = db.get_dictation_by_id(int(item_id))
                    if rec and rec.get("audio_file"):
                        cand = os.path.join(db.DATA_DIR, rec["audio_file"])
                        if os.path.exists(cand):
                            rec_path = cand
                    if not os.path.exists(rec_path):
                        self._send_json(404, {"success": False, "error": "Recording audio file not found on disk."})
                        return
                    wav_bytes = _ensure_symbol("crypto_audio").load_decrypted_wav(rec_path)
                    self._send_json(200, {"success": True, "wav_base64": base64.b64encode(wav_bytes).decode("ascii")})
                    return
                elif req_path == "/assistant/vault/cleanup":
                    res = db.cleanup_audio_vault(
                        max_age_days=data.get("max_age_days"),
                        min_orphan_age_sec=int(data.get("min_orphan_age_sec", 60)),
                        vacuum=bool(data.get("vacuum", False)),
                    )
                    self._send_json(200, res)
                    return
                elif req_path == "/assistant/storage/stats":
                    self._send_json(200, db.get_storage_stats())
                    return
                elif req_path == "/assistant/storage/delete-recordings":
                    self._send_json(200, db.delete_all_recordings(vacuum=bool(data.get("vacuum", True))))
                    return
                elif req_path == "/assistant/storage/delete-media":
                    self._send_json(200, db.delete_all_assistant_media())
                    return
                elif req_path == "/assistant/retention/apply":
                    cfg_arg = data if isinstance(data, dict) and any(
                        k in data for k in (
                            "dictation_retention_days", "dictation_max_count",
                            "conversation_retention_days", "conversation_max_count", "audio_retention_days"
                        )
                    ) else None
                    res = db.enforce_history_retention(cfg=cfg_arg, vacuum=bool(data.get("vacuum", True)))
                    self._send_json(200, res)
                    return
                elif req_path == "/shutdown":
                    initiated_by_electron = (data.get("source") == "electron")
                    self._send_json(200, {"status": "shutting_down"})
                    threading.Thread(
                        target=daemon_instance.shutdown,
                        kwargs={"initiated_by_electron": initiated_by_electron},
                        daemon=True
                    ).start()
                    return
                elif req_path == "/assistant/history":
                    q = (data.get("query") or data.get("q") or "").strip()
                    lim = data.get("limit")
                    items = db.search_history(q, limit=lim) if q else db.get_history(limit=lim)
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": True, "data": items}, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/history/delete":
                    item_id = data.get("id")
                    ok = db.delete_dictation(int(item_id)) if item_id is not None else False
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": bool(ok)}).encode('utf-8'))
                    return
                elif req_path == "/assistant/history/clear":
                    ok = db.clear_all_history()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": bool(ok)}).encode('utf-8'))
                    return
                elif req_path in ("/assistant/query-stream", "/assistant/approval/resolve-stream"):
                    import assistant_service
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
                    self.send_header('Cache-Control', 'no-cache')
                    self.end_headers()
                    write_lock = threading.Lock()

                    def _emit_ndjson(evt):
                        try:
                            chunk = (json.dumps(evt, ensure_ascii=False) + "\n").encode('utf-8')
                            with write_lock:
                                self.wfile.write(chunk)
                                self.wfile.flush()
                        except Exception:
                            pass

                    try:
                        if req_path == "/assistant/query-stream":
                            res = assistant_service.query_gemini_assistant(
                                prompt=data.get("prompt") or data.get("message", ""),
                                history=data.get("history", []),
                                model=data.get("model"),
                                thinking_level=data.get("thinking_level"),
                                conversation_id=data.get("conversation_id"),
                                system_instruction=data.get("system_instruction") or data.get("system_prompt"),
                                screenshot_info=data.get("screenshot_info"),
                                enable_web_search=data.get("enable_web_search") or data.get("web_search", False),
                                mode=data.get("mode"),
                                on_event=_emit_ndjson,
                            )
                        else:
                            res = assistant_service.resolve_assistant_approval(
                                approval_id=data.get("approval_id", ""),
                                decision=data.get("decision", "allow"),
                                edited_command=data.get("edited_command"),
                                on_event=_emit_ndjson,
                            )
                        _emit_ndjson({"type": "final", "result": res})
                    except Exception as stream_err:
                        _emit_ndjson({"type": "final", "result": {"success": False, "error": str(stream_err)}})
                    return
                elif req_path == "/assistant/query":
                    import assistant_service
                    res = assistant_service.query_gemini_assistant(
                        prompt=data.get("prompt") or data.get("message", ""),
                        history=data.get("history", []),
                        model=data.get("model"),
                        thinking_level=data.get("thinking_level"),
                        conversation_id=data.get("conversation_id"),
                        system_instruction=data.get("system_instruction") or data.get("system_prompt"),
                        screenshot_info=data.get("screenshot_info"),
                        enable_web_search=data.get("enable_web_search") or data.get("web_search", False),
                        mode=data.get("mode")
                    )
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps(res, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/models":
                    import assistant_service
                    res = assistant_service.get_available_models_catalog()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps(res, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/screenshot":
                    import assistant_service
                    res = assistant_service.capture_screen()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps(res, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/exec":
                    import assistant_service
                    res = assistant_service.execute_system_command(
                        data.get("command", ""),
                        shell=data.get("shell", "powershell"),
                        timeout=data.get("timeout"),
                    )
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps(res, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/approval/resolve":
                    import assistant_service
                    res = assistant_service.resolve_assistant_approval(
                        approval_id=data.get("approval_id", ""),
                        decision=data.get("decision", "allow"),
                        edited_command=data.get("edited_command"),
                    )
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps(res, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/conversations/list":
                    items = db.list_assistant_conversations(
                        limit=int(data.get("limit", 0) or 0),
                        search=data.get("search", ""),
                    )
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": True, "conversations": items}, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/conversations/get":
                    conv = db.get_assistant_conversation(data.get("conversation_id", ""))
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": bool(conv), "conversation": conv}, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/conversations/rename":
                    ok = db.rename_assistant_conversation(data.get("conversation_id", ""), data.get("title", ""))
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": bool(ok)}).encode('utf-8'))
                    return
                elif req_path == "/assistant/conversations/pin":
                    ok = db.toggle_pin_assistant_conversation(data.get("conversation_id", ""), bool(data.get("pinned", True)))
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": bool(ok)}).encode('utf-8'))
                    return
                elif req_path == "/assistant/conversations/delete":
                    ok = db.delete_assistant_conversation(data.get("conversation_id", ""))
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": bool(ok)}).encode('utf-8'))
                    return
                elif req_path == "/assistant/conversations/clear":
                    ok = db.clear_assistant_conversations()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": bool(ok)}).encode('utf-8'))
                    return
                elif req_path == "/assistant/macros":
                    macros = db.get_macros()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": True, "data": macros}, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/macros/save":
                    res = db.save_macro(
                        trigger_keyword=data.get("trigger_keyword", data.get("trigger", "")),
                        expansion_text=data.get("expansion_text", data.get("expansion", "")),
                        description=data.get("description", ""),
                        category=data.get("category", "General"),
                        macro_id=data.get("id")
                    )
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps(res, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/macros/delete":
                    macro_id = data.get("id")
                    res = db.delete_macro(int(macro_id)) if macro_id is not None else False
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": res}, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/tts/synth":
                    import edge_tts_service
                    res = edge_tts_service.synthesize_text(
                        text=data.get("text", ""),
                        voice=data.get("voice", ""),
                        rate=data.get("rate", "+0%"),
                        service=data.get("service") or data.get("tts_service"),
                    )
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps(res, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/tts/demo":
                    import edge_tts_service
                    res = edge_tts_service.get_demo_audio(
                        voice=data.get("voice", ""),
                        rate=data.get("rate", "+0%"),
                        service=data.get("service") or data.get("tts_service"),
                    )
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps(res, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/byok/key":
                    import gemini_byok_service
                    if str(data.get("action") or "").strip().lower() == "clear" or ("key" in data and not str(data.get("key") or "").strip()):
                        res = gemini_byok_service.clear_api_key()
                    else:
                        res = gemini_byok_service.save_api_key(str(data.get("key") or ""))
                    self._send_json(200, res)
                    return
                elif req_path == "/byok/test":
                    import gemini_byok_service
                    cand = data.get("key")
                    res = gemini_byok_service.test_api_key(str(cand) if cand else None)
                    self._send_json(200, res)
                    return
                elif req_path == "/byok/usage-reset":
                    import gemini_byok_service
                    self._send_json(200, {"success": True, "usage_today": gemini_byok_service.reset_usage_today()})
                    return
                elif req_path == "/open-antigravity":
                    llm_mod = _ensure_symbol("llm_refiner")
                    res = llm_mod.launch_antigravity_app()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps(res, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/auth/login/start":
                    llm_mod = _ensure_symbol("llm_refiner")
                    res = llm_mod.start_antigravity_login(use_auth_code=bool(data.get("use_auth_code", False)))
                    if res.get("phase") == "success":
                        daemon_instance._consecutive_signed_out = 0
                        daemon_instance._auth_logged_out = False
                        try:
                            daemon_instance.ensure_connected(auto_start=False)
                        except Exception:
                            pass
                    self._send_json(200, res)
                    return
                elif req_path == "/auth/login/auth-code-mode":
                    llm_mod = _ensure_symbol("llm_refiner")
                    res = llm_mod.switch_antigravity_login_to_auth_code()
                    self._send_json(200, res)
                    return
                elif req_path == "/auth/login/code":
                    llm_mod = _ensure_symbol("llm_refiner")
                    res = llm_mod.submit_antigravity_login_auth_code(data.get("code", ""))
                    self._send_json(200, res)
                    return
                elif req_path == "/auth/login/cancel":
                    llm_mod = _ensure_symbol("llm_refiner")
                    res = llm_mod.cancel_antigravity_login()
                    self._send_json(200, res)
                    return
                elif req_path == "/assistant/refine":
                    import assistant_service
                    res = assistant_service.refine_voice_prompt(
                        raw_text=data.get("text", ""),
                        model=data.get("model")
                    )
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps(res, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/search":
                    import assistant_service
                    res = assistant_service.search_web_unified(data.get("query", ""))
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps(res, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/paste":
                    import assistant_service
                    res = assistant_service.paste_to_active_window(data.get("text", ""))
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps(res, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/macros/expand":
                    exp = db.expand_macro_text(data.get("text", ""))
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": True, "expanded": exp}, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/retranscribe":
                    import retranscribe
                    rec_id = int(data.get("id", 0))
                    item = retranscribe.retranscribe(rec_id)
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": bool(item), "data": item}, ensure_ascii=False).encode('utf-8'))
                    return
                elif req_path == "/assistant/quota":
                    try:
                        import quota_service
                        res = quota_service.get_quota_summary()
                    except Exception as q_err:
                        res = {"success": False, "error": str(q_err)}
                    self._send_json(200, res)
                    return
                elif req_path == "/dictation/undo-last":
                    threading.Thread(target=daemon_instance.trigger_undo_last_paste, daemon=True).start()
                    self._send_json(200, {"success": True})
                    return
                elif req_path == "/livetalk/start":
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    req_prov = str(data.get("provider") or daemon_instance.cfg.get("livetalk_provider") or "antigravity").strip().lower()
                    if req_prov == "gemini_byok":
                        res = daemon_instance.start_byok_livetalk(
                            model=str(data.get("model") or daemon_instance.cfg.get("byok_live_model") or "gemini-4-live"),
                            voice=str(data.get("voice") or daemon_instance.cfg.get("byok_tts_voice") or "Kore"),
                        )
                        self._send_json(200, res)
                        return
                    daemon_instance.stop_byok_livetalk()
                    res = lt_mgr.start(
                        conversation_id=data.get("conversation_id"),
                        voice=data.get("voice"),
                        model=data.get("model"),
                        permission_preset=data.get("permission_preset"),
                        playback_speed=data.get("playback_speed"),
                        force_new=bool(data.get("force_new", False)),
                        client_audio=bool(data.get("client_audio", False)),
                    )
                    self._send_json(200, res)
                    return
                elif req_path == "/livetalk/stop":
                    daemon_instance.stop_byok_livetalk()
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    self._send_json(200, lt_mgr.stop())
                    return
                elif req_path == "/livetalk/mic-pcm":
                    byok_lt = getattr(daemon_instance, "_byok_livetalk", None)
                    if byok_lt is not None and getattr(byok_lt, "active", False):
                        b64_pcm = data.get("pcm_b64") or ""
                        if b64_pcm:
                            try:
                                byok_lt.send_mic_pcm(base64.b64decode(b64_pcm))
                            except Exception:
                                pass
                    self._send_json(200, {"success": True})
                    return
                elif req_path == "/livetalk/toggle":
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    if daemon_instance.is_livetalk_active():
                        daemon_instance.stop_byok_livetalk()
                        res = lt_mgr.stop()
                    elif str(daemon_instance.cfg.get("livetalk_provider") or "antigravity").strip().lower() == "gemini_byok":
                        res = daemon_instance.start_byok_livetalk(
                            model=str(data.get("model") or daemon_instance.cfg.get("byok_live_model") or "gemini-4-live"),
                            voice=str(data.get("voice") or daemon_instance.cfg.get("byok_tts_voice") or "Kore"),
                        )
                    else:
                        res = lt_mgr.start(
                            conversation_id=data.get("conversation_id"),
                            voice=data.get("voice"),
                            model=data.get("model"),
                            permission_preset=data.get("permission_preset"),
                            playback_speed=data.get("playback_speed"),
                            client_audio=bool(data.get("client_audio", False)),
                        )
                    self._send_json(200, res)
                    return
                elif req_path == "/livetalk/new-chat":
                    byok_lt = getattr(daemon_instance, "_byok_livetalk", None)
                    if byok_lt is not None and getattr(byok_lt, "active", False):
                        self._send_json(200, daemon_instance.start_byok_livetalk(model=byok_lt.model, voice=byok_lt.voice))
                        return
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    client_flag = data.get("client_audio")
                    self._send_json(200, lt_mgr.new_conversation(client_audio=(None if client_flag is None else bool(client_flag))))
                    return
                elif req_path == "/livetalk/mute":
                    byok_lt = getattr(daemon_instance, "_byok_livetalk", None)
                    if byok_lt is not None and getattr(byok_lt, "active", False):
                        byok_lt.mic_muted = bool(data.get("muted", not byok_lt.mic_muted))
                        self._send_json(200, {"success": True, "muted": byok_lt.mic_muted})
                        return
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    self._send_json(200, lt_mgr.set_muted(bool(data.get("muted", not lt_mgr.muted))))
                    return
                elif req_path == "/livetalk/speaker-mute":
                    byok_lt = getattr(daemon_instance, "_byok_livetalk", None)
                    if byok_lt is not None and getattr(byok_lt, "active", False):
                        byok_lt.speaker_muted = bool(data.get("muted", not byok_lt.speaker_muted))
                        self._send_json(200, {"success": True, "speaker_muted": byok_lt.speaker_muted})
                        return
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    self._send_json(200, lt_mgr.set_speaker_muted(bool(data.get("muted", not lt_mgr.speaker_muted))))
                    return
                elif req_path == "/livetalk/speed":
                    byok_lt = getattr(daemon_instance, "_byok_livetalk", None)
                    if byok_lt is not None and getattr(byok_lt, "active", False):
                        try:
                            spd = max(0.75, min(2.0, float(data.get("speed", 1.0))))
                        except Exception:
                            spd = 1.0
                        byok_lt.playback_speed = spd
                        st_spd = byok_lt.status_payload(state="listening")
                        lt_mgr = daemon_instance.get_livetalk_manager()
                        lt_mgr._broadcast("status", **{k: v for k, v in st_spd.items() if k != "success"})
                        self._send_json(200, st_spd)
                        return
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    self._send_json(200, lt_mgr.set_playback_speed(data.get("speed", 1.0)))
                    return
                elif req_path == "/livetalk/voice":
                    byok_lt = getattr(daemon_instance, "_byok_livetalk", None)
                    if byok_lt is not None and getattr(byok_lt, "active", False):
                        self._send_json(200, daemon_instance.start_byok_livetalk(model=byok_lt.model, voice=str(data.get("voice") or "Kore")))
                        return
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    self._send_json(200, lt_mgr.set_voice_persona(data.get("voice", "Fola")))
                    return
                elif req_path == "/livetalk/model":
                    byok_lt = getattr(daemon_instance, "_byok_livetalk", None)
                    if byok_lt is not None and getattr(byok_lt, "active", False):
                        self._send_json(200, daemon_instance.start_byok_livetalk(model=str(data.get("model") or byok_lt.model), voice=byok_lt.voice))
                        return
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    self._send_json(200, lt_mgr.set_model(data.get("model", "")))
                    return
                elif req_path == "/livetalk/policy":
                    byok_lt = getattr(daemon_instance, "_byok_livetalk", None)
                    if byok_lt is not None and getattr(byok_lt, "active", False):
                        self._send_json(200, {
                            **byok_lt.status_payload(state="listening"),
                            "note": "Tool permissions apply to Antigravity Live only.",
                        })
                        return
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    self._send_json(200, lt_mgr.set_permission_preset(data.get("permission_preset") or data.get("mode") or "turbo"))
                    return
                elif req_path == "/livetalk/text":
                    byok_lt = getattr(daemon_instance, "_byok_livetalk", None)
                    if byok_lt is not None and getattr(byok_lt, "active", False):
                        self._send_json(200, byok_lt.send_text(str(data.get("text") or "")))
                        return
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    self._send_json(200, lt_mgr.submit_text_turn(
                        text=data.get("text", ""),
                        attach_screen=bool(data.get("attach_screen", False)),
                        image_data_url=str(data.get("image_data_url") or ""),
                    ))
                    return
                elif req_path == "/livetalk/approval":
                    byok_lt = getattr(daemon_instance, "_byok_livetalk", None)
                    if byok_lt is not None and getattr(byok_lt, "active", False):
                        self._send_json(200, {"success": True, "provider": "gemini_byok", "note": "Approvals apply to Antigravity Live only."})
                        return
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    self._send_json(200, lt_mgr.resolve_approval(
                        step_index=int(data.get("step_index") or 0),
                        approved=bool(data.get("approved", False)),
                        proposed_cmd=str(data.get("command") or ""),
                        interaction_type=str(data.get("interaction_type") or "runCommand"),
                        trajectory_id=str(data.get("trajectory_id") or ""),
                    ))
                    return
                elif req_path == "/livetalk/client-state":
                    lt_mgr = daemon_instance.get_livetalk_manager()
                    self._send_json(200, lt_mgr.set_client_state(
                        state=str(data.get("state") or ""),
                        cascade_id=str(data.get("cascade_id") or ""),
                        error=str(data.get("error") or ""),
                        session_gen=int(data.get("session_gen") or 0),
                    ))
                    return
                elif req_path.startswith("/desktop/"):
                    qs = parse_qs(parsed_url.query or "")
                    code, resp = _dispatch_desktop_http(req_path, payload=data, qs=qs, daemon_instance=daemon_instance)
                    self._send_json(code, resp)
                    return

                action = data.get('action', 'toggle')
                session_type = data.get('session_type', 'ai')
                req_mode = str(data.get('mode') or '').lower()
                if session_type != "ai" and daemon_instance.is_livetalk_active() and action in ("start", "toggle"):
                    daemon_instance.hotkey_mgr.sync_session_state(False)
                    self._send_json(200, {"success": False, "recording": False, "blocked": "livetalk_active"})
                    return
                if action == 'start':
                    if not daemon_instance.is_recording:
                        hk_mode = "ai_ptt" if (session_type == "ai" and req_mode == "hold") else (
                            "ptt" if (session_type != "ai" and req_mode == "hold") else (
                                "ai_toggle" if session_type == "ai" else "toggle"
                            )
                        )
                        sess_arg = "ptt" if req_mode == "hold" else "toggle"
                        daemon_instance.hotkey_mgr.sync_session_state(True, hk_mode, session_type, from_hotkey=False)
                        daemon_instance.enqueue_session_action("start", sess_arg, session_type)
                    target_recording = True
                elif action == 'stop':
                    daemon_instance.hotkey_mgr.sync_session_state(False)
                    daemon_instance.enqueue_session_action("stop", None, session_type)
                    target_recording = False
                elif action == 'toggle':
                    if daemon_instance.is_recording:
                        daemon_instance.hotkey_mgr.sync_session_state(False)
                        daemon_instance.enqueue_session_action("stop", None, session_type)
                        target_recording = False
                    else:
                        target_recording = True
                        mode_str = "ai_toggle" if session_type == "ai" else "toggle"
                        daemon_instance.hotkey_mgr.sync_session_state(True, mode_str, session_type, from_hotkey=False)
                        daemon_instance.enqueue_session_action("start", "toggle", session_type)
                elif action == 'cancel':
                    daemon_instance.hotkey_mgr.sync_session_state(False)
                    daemon_instance.enqueue_session_action("cancel", None, session_type)
                    target_recording = False
                self._send_json(200, {"success": True, "recording": target_recording})
            except Exception as e:
                try:
                    self._send_json(500, {"success": False, "error": str(e)})
                except Exception:
                    pass

    try:
        try:
            with open(DAEMON_PID_PATH, "w", encoding="utf-8") as pf:
                pf.write(str(os.getpid()))
        except OSError:
            pass
        ThreadingHTTPServer.allow_reuse_address = True
        ThreadingHTTPServer.daemon_threads = True
        server = ThreadingHTTPServer(('127.0.0.1', port), DaemonControlHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(f"[Daemon] Local Control Server listening on 127.0.0.1:{port} (multi-threaded)")
    except Exception as e:
        print(f"[Daemon] Local Control Server error: {e}")

# 3. Dual-Lane Hotkey Manager (Thought Dictation + AI Execution Hotkeys)
# ---------------------------------------------------------------------------
class HotkeyManager:
    def __init__(
        self,
        toggle_hotkey="windows+alt+h",
        ptt_hotkey="windows+alt",
        paste_last_hotkey="alt+v",
        undo_paste_hotkey="alt+z",
        mode="both",
        ai_ptt_hotkey="windows+ctrl",
        ai_toggle_hotkey="windows+ctrl+h",
        ai_hotkey="windows+ctrl+a",
        ai_mode="both",
        enable_ai_hotkey=True,
        livetalk_hotkey="windows+alt+l",
        enable_livetalk_hotkey=True,
        on_start=None,
        on_stop=None,
        on_mode_change=None,
        on_paste_last=None,
        on_undo_paste=None,
        on_cancel=None,
        on_summon=None,
        on_livetalk_toggle=None,
    ):
        self.mode_setting = self._normalize_mode(mode, default="both")  # "both", "push_to_talk", "toggle"
        self.dictate_toggle_keys = self._normalize_combo(toggle_hotkey)
        self.dictate_ptt_keys = self._normalize_combo(ptt_hotkey)
        self.paste_last_keys = self._normalize_combo(paste_last_hotkey)
        self.undo_paste_keys = self._normalize_combo(undo_paste_hotkey)
        self.dictate_toggle_raw = toggle_hotkey
        self.dictate_ptt_raw = ptt_hotkey
        self.paste_last_raw = paste_last_hotkey
        self.undo_paste_raw = undo_paste_hotkey

        # Dedicated AI Assistant Hotkey parameters
        self.ai_ptt_raw = ai_ptt_hotkey
        self.ai_toggle_raw = ai_toggle_hotkey
        self.ai_hotkey_raw = ai_hotkey
        self.ai_ptt_keys = self._normalize_combo(ai_ptt_hotkey)
        self.ai_toggle_keys = self._normalize_combo(ai_toggle_hotkey)
        self.ai_alias_keys = self._normalize_combo(ai_hotkey)
        self.ai_mode = self._normalize_mode(ai_mode, default="both", ai=True)  # "both", "hold", "toggle"
        self.enable_ai_hotkey = enable_ai_hotkey
        self.livetalk_raw = livetalk_hotkey
        self.livetalk_keys = self._normalize_combo(livetalk_hotkey)
        self.enable_livetalk_hotkey = bool(enable_livetalk_hotkey)

        self.on_start = on_start  # callback(mode, session_type="dictate"|"ai")
        self.on_stop = on_stop    # callback(mode, session_type="dictate"|"ai")
        self.on_mode_change = on_mode_change
        self.on_paste_last = on_paste_last
        self.on_undo_paste = on_undo_paste
        self.on_cancel = on_cancel
        self.on_summon = on_summon
        self.on_livetalk_toggle = on_livetalk_toggle

        self.currently_pressed = set()
        self.current_session_mode = None  # "ptt", "toggle", "ai_ptt", "ai_toggle"
        self.current_session_type = "dictate"  # "dictate" or "ai"
        self.is_recording = False
        self.session_from_hotkey = False
        self.active_ptt_combo = set()
        self._ptt_press_ts = 0.0
        self._ptt_watchdog_active = False
        self.toggle_active_press = False
        self.ai_toggle_active_press = False
        self.is_paused = False
        self._lock = threading.RLock()
        self._pending_ptt = None
        self._pending_seq = 0
        self._poisoned_combos = set()
        self._ptt_settle_sec = 0.065
        self._min_human_tap_sec = 0.018

    def _emit_summon(self):
        if callable(self.on_summon):
            self._emit_action(self.on_summon)
        else:
            threading.Thread(target=notify_assistant_bridge, args=("summon", ""), daemon=True).start()

    @staticmethod
    def _normalize_mode(mode, default: str = "both", ai: bool = False) -> str:
        raw = str(mode or "").strip().lower().replace("-", "_").replace(" ", "_")
        if raw in ("both", "dual", "auto"):
            return "both"
        if raw in ("toggle", "hands_free", "handsfree", "ai_toggle"):
            return "toggle"
        if raw in ("push_to_talk", "pushtotalk", "ptt", "hold", "ai_ptt"):
            return "hold" if ai else "push_to_talk"
        return default

    def _is_pure_modifier_combo(self, combo: set) -> bool:
        return bool(combo) and combo.issubset({"windows", "alt", "ctrl", "shift"})

    def _extra_physical_keys_down(self, combo: set) -> bool:
        """Checks Win32 async key state for extra modifiers or OS macro keys (e.g. Shift/Alt/Space/Period/F1)."""
        if os.name != "nt" or not self._is_pure_modifier_combo(combo):
            return False
        try:
            u32 = ctypes.windll.user32
            # On English (India)/UK/Intl layouts, Right Alt (AltGr) makes Windows assert VK_CONTROL (0x11)
            # and VK_LCONTROL (0xA2) alongside VK_RMENU (0xA5). Allow Win+AltGr when physical Ctrl is not held.
            altgr_synth_ctrl = (
                "alt" in combo
                and "ctrl" not in combo
                and "ctrl" not in self.currently_pressed
                and bool(u32.GetAsyncKeyState(0xA5) & 0x8000)
                and not (u32.GetAsyncKeyState(0xA3) & 0x8000)
            )
            for mod_name in ("windows", "alt", "ctrl", "shift"):
                if mod_name not in combo:
                    if mod_name == "ctrl" and altgr_synth_ctrl:
                        continue
                    for vk in self._key_name_to_vks(mod_name):
                        if u32.GetAsyncKeyState(vk) & 0x8000:
                            return True
            for extra_vk in (0x20, 0xBE, 0xBA, 0x70):  # Space, Period (.), Semicolon (;), F1
                if u32.GetAsyncKeyState(extra_vk) & 0x8000:
                    return True
        except Exception:
            pass
        return False

    def _cancel_pending_ptt(self, poison: bool = False):
        pending = self._pending_ptt
        if pending is None:
            return
        timer = pending.get("timer")
        if timer is not None:
            try:
                timer.cancel()
            except Exception:
                pass
        if poison and pending.get("combo"):
            self._poisoned_combos.add(frozenset(pending["combo"]))
        self._pending_ptt = None

    def _arm_pending_ptt(self, mode: str, session_type: str, combo_set: set):
        """Buffers pure-modifier PTT start briefly so multi-key OEM/OS macros (e.g. HP Emoji F1) can cancel cleanly."""
        self._cancel_pending_ptt(poison=False)
        self._pending_seq += 1
        token = self._pending_seq
        combo_copy = set(combo_set)
        press_mono = time.monotonic()
        press_wall = time.time()
        timer = threading.Timer(self._ptt_settle_sec, self._commit_pending_ptt, args=(token,))
        timer.daemon = True
        self._pending_ptt = {
            "token": token,
            "mode": mode,
            "session_type": session_type,
            "combo": combo_copy,
            "press_mono": press_mono,
            "press_wall": press_wall,
            "timer": timer,
        }
        timer.start()

    def _commit_pending_ptt(self, token: int):
        with self._lock:
            pending = self._pending_ptt
            if pending is None or pending.get("token") != token:
                return
            self._pending_ptt = None
            combo = pending["combo"]
            if (
                self.is_recording
                or self.is_paused
                or frozenset(combo) in self._poisoned_combos
                or self.currently_pressed != combo
                or self._extra_physical_keys_down(combo)
            ):
                return
            mode = pending["mode"]
            session_type = pending["session_type"]
            if mode == "ai_ptt":
                self.ai_ptt_press_time = pending["press_wall"]
            self.is_recording = True
            self.session_from_hotkey = True
            self.current_session_type = session_type
            self.current_session_mode = mode
            self._start_ptt_watchdog(mode, combo)
            self._emit_action(self.on_start, mode, session_type)
    def _emit_action(self, cb, *args):
        if not cb:
            return
        try:
            cb(*args)
        except Exception:
            pass

    @staticmethod
    def _key_name_to_vks(kname: str) -> tuple:
        k = (kname or "").strip().lower()
        special = {
            "windows": (0x5B, 0x5C),
            "alt": (0x12, 0xA4, 0xA5),
            "ctrl": (0x11, 0xA2, 0xA3),
            "shift": (0x10, 0xA0, 0xA1),
            "space": (0x20,),
            "caps lock": (0x14,),
            "enter": (0x0D,),
            "tab": (0x09,),
            "esc": (0x1B,),
            "escape": (0x1B,),
            "backspace": (0x08,),
        }
        if k in special:
            return special[k]
        if k.startswith("f") and k[1:].isdigit():
            fnum = int(k[1:])
            if 1 <= fnum <= 24:
                return (0x6F + fnum,)
        if len(k) == 1:
            o = ord(k.upper())
            if (0x41 <= o <= 0x5A) or (0x30 <= o <= 0x39):
                return (o,)
            try:
                vk = ctypes.windll.user32.VkKeyScanW(ord(k)) & 0xFF
                if vk and vk != 0xFF:
                    return (vk,)
            except Exception:
                pass
        return ()

    def is_combo_physically_down(self, combo_set: set) -> bool:
        """Verifies via Win32 GetAsyncKeyState whether every key in combo_set is currently held."""
        if not combo_set or os.name != "nt":
            return True
        try:
            u32 = ctypes.windll.user32
            for key_name in combo_set:
                vks = self._key_name_to_vks(key_name)
                if not vks:
                    continue
                if not any(u32.GetAsyncKeyState(vk) & 0x8000 for vk in vks):
                    return False
            return True
        except Exception:
            return True

    def _start_ptt_watchdog(self, expected_mode: str, combo_set: set):
        if os.name != "nt" or not combo_set:
            return
        self._ptt_press_ts = time.monotonic()
        self.active_ptt_combo = set(combo_set)
        if self._ptt_watchdog_active:
            return
        self._ptt_watchdog_active = True

        def _watch():
            miss_streak = 0
            try:
                while True:
                    time.sleep(0.035)
                    with self._lock:
                        if not self.is_recording or not self.session_from_hotkey:
                            break
                        cur_mode = self.current_session_mode
                        if cur_mode not in ("ptt", "ai_ptt"):
                            break
                        # Wait brief initial key settle (90ms) after down event
                        if (time.monotonic() - self._ptt_press_ts) < 0.09:
                            continue
                        target_combo = self.active_ptt_combo or (
                            self.ai_ptt_keys if cur_mode == "ai_ptt" else self.dictate_ptt_keys
                        )
                        still_held = self.is_combo_physically_down(target_combo)
                        if not still_held and cur_mode == "ai_ptt" and self.ai_alias_keys and self.ai_alias_keys != self.ai_ptt_keys:
                            still_held = self.is_combo_physically_down(self.ai_alias_keys)
                        if still_held:
                            miss_streak = 0
                            continue
                        miss_streak += 1
                        if miss_streak < 2:
                            continue

                        # Physical PTT key(s) released (Windows hook dropped WM_KEYUP): stop cleanly!
                        self.is_recording = False
                        self.current_session_mode = None
                        self.session_from_hotkey = False
                        self.active_ptt_combo = set()
                        self.currently_pressed.clear()
                        if cur_mode == "ai_ptt":
                            press_dur = time.time() - getattr(self, "ai_ptt_press_time", 0)
                            if press_dur < 0.22:
                                self._emit_action(self.on_cancel)
                                self._emit_summon()
                            else:
                                self._emit_action(self.on_stop, "ai_ptt", "ai")
                        else:
                            self._emit_action(self.on_stop, "ptt", "dictate")
                        break
            finally:
                with self._lock:
                    self._ptt_watchdog_active = False

        threading.Thread(target=_watch, daemon=True, name="PTTWatchdog").start()

    def sync_session_state(self, is_recording: bool, session_mode: str = None, session_type: str = None, from_hotkey: bool = False):
        """Synchronizes HotkeyManager recording state with daemon/pill/HTTP session transitions."""
        with self._lock:
            self.is_recording = bool(is_recording)
            self.session_from_hotkey = bool(is_recording and from_hotkey)
            if is_recording:
                if session_mode is not None:
                    self.current_session_mode = session_mode
                if session_type is not None:
                    self.current_session_type = session_type
            else:
                self._cancel_pending_ptt(poison=False)
                self.current_session_mode = None
                self.active_ptt_combo = set()
                self.toggle_active_press = False
                self.ai_toggle_active_press = False

    def update_hotkeys(
        self,
        toggle_hotkey="windows+alt+h",
        ptt_hotkey="windows+alt",
        mode="both",
        paste_last_hotkey="alt+v",
        undo_paste_hotkey="alt+z",
        ai_ptt_hotkey="windows+ctrl",
        ai_toggle_hotkey="windows+ctrl+h",
        ai_hotkey="windows+ctrl+a",
        ai_mode="both",
        enable_ai_hotkey=True,
        livetalk_hotkey="windows+alt+l",
        enable_livetalk_hotkey=True,
    ):
        with self._lock:
            self.mode_setting = self._normalize_mode(mode, default="both")
            self.dictate_toggle_keys = self._normalize_combo(toggle_hotkey)
            self.dictate_ptt_keys = self._normalize_combo(ptt_hotkey)
            self.paste_last_keys = self._normalize_combo(paste_last_hotkey)
            self.undo_paste_keys = self._normalize_combo(undo_paste_hotkey)
            self.dictate_toggle_raw = toggle_hotkey
            self.dictate_ptt_raw = ptt_hotkey
            self.paste_last_raw = paste_last_hotkey
            self.undo_paste_raw = undo_paste_hotkey

            self.ai_ptt_raw = ai_ptt_hotkey
            self.ai_toggle_raw = ai_toggle_hotkey
            self.ai_hotkey_raw = ai_hotkey
            self.ai_ptt_keys = self._normalize_combo(ai_ptt_hotkey)
            self.ai_toggle_keys = self._normalize_combo(ai_toggle_hotkey)
            self.ai_alias_keys = self._normalize_combo(ai_hotkey)
            self.ai_mode = self._normalize_mode(ai_mode, default="both", ai=True)
            self.enable_ai_hotkey = enable_ai_hotkey
            self.livetalk_raw = livetalk_hotkey
            self.livetalk_keys = self._normalize_combo(livetalk_hotkey)
            self.enable_livetalk_hotkey = bool(enable_livetalk_hotkey)

    def _normalize_combo(self, combo_str):
        if not combo_str:
            return set()
        keys = combo_str.lower().replace(" ", "").split("+")
        mapped = set()
        for k in keys:
            k = k.strip()
            if not k:
                continue
            if k in ("ctrl", "control"):
                mapped.add("ctrl")
            elif k in ("alt", "option", "menu"):
                mapped.add("alt")
            elif k in ("shift",):
                mapped.add("shift")
            elif k in ("win", "windows", "cmd", "super", "meta"):
                mapped.add("windows")
            elif k in ("caps", "capslock"):
                mapped.add("caps lock")
            else:
                mapped.add(k)
        return mapped

    def _blocked_keys_for(self, active_keys: set) -> set:
        """Returns modifier/superset keys from other enabled combos that should prevent false triggers."""
        other_combos = []
        if self.mode_setting in ("both", "toggle") and self.dictate_toggle_keys:
            other_combos.append(self.dictate_toggle_keys)
        if self.mode_setting in ("both", "push_to_talk") and self.dictate_ptt_keys:
            other_combos.append(self.dictate_ptt_keys)
        if self.enable_ai_hotkey:
            if self.ai_mode in ("both", "toggle") and self.ai_toggle_keys:
                other_combos.append(self.ai_toggle_keys)
            if self.ai_mode in ("both", "hold") and self.ai_ptt_keys:
                other_combos.append(self.ai_ptt_keys)
            if self.ai_alias_keys:
                other_combos.append(self.ai_alias_keys)
        if self.paste_last_keys:
            other_combos.append(self.paste_last_keys)
        if self.undo_paste_keys:
            other_combos.append(self.undo_paste_keys)
        if self.enable_livetalk_hotkey and self.livetalk_keys:
            other_combos.append(self.livetalk_keys)

        modifiers = {"windows", "alt", "ctrl", "shift"}
        blocked = set(modifiers - active_keys)
        for c in other_combos:
            if c == active_keys:
                continue
            blocked.update((c & modifiers) - active_keys)
            if active_keys < c:
                blocked.update(c - active_keys)
        return blocked

    def clear_pressed_keys(self):
        """Resets any stuck virtual modifier states (e.g. after Windows Sleep/Wake)."""
        with self._lock:
            self._cancel_pending_ptt(poison=False)
            self._poisoned_combos.clear()
            self.currently_pressed.clear()

    def handle_event(self, event):
        sys_ctx = globals().get("system_context")
        synth_extra = getattr(sys_ctx, "SYNTHETIC_KEY_EXTRA_INFO", None)
        if synth_extra is not None and getattr(event, "extra_info", None) == synth_extra:
            return
        name = event.name.lower().strip() if event.name else ""
        sc = getattr(event, 'scan_code', None)

        if sc in (91, 92, 57435, 57436) or "windows" in name or name in ("win", "left win", "right win") or "meta" in name:
            name = "windows"
        elif sc in (56, 57400, 541) or "alt" in name or "menu" in name:
            name = "alt"
        elif sc in (29, 57373) or "ctrl" in name or "control" in name:
            name = "ctrl"
        elif sc in (42, 54) or "shift" in name:
            name = "shift"
        elif sc in (58,) or "caps" in name:
            name = "caps lock"

        # Ignore unmapped/phantom OS mask events (e.g. vk=0xFF Start Menu suppression) so they cannot poison chords
        if not name or name == "unknown":
            return

        with self._lock:
            # 0. Temporarily disable dictation trigger while recording new keys in settings or actively pasting
            if self.is_paused or os.path.exists(KEY_RECORDING_LOCK) or getattr(sys_ctx, "IS_PASTING", False):
                if event.event_type == "up":
                    self.currently_pressed.discard(name)
                return

            if event.event_type == "down":
                # Hardware-level key synchronization to prevent ghost keys from Windows key-up drops
                try:
                    u32 = ctypes.windll.user32
                    for mod_name, vks in (
                        ("windows", (0x5B, 0x5C)),
                        ("alt", (0x12, 0xA4, 0xA5)),
                        ("ctrl", (0x11, 0xA2, 0xA3)),
                        ("shift", (0x10, 0xA0, 0xA1)),
                    ):
                        if not any(u32.GetAsyncKeyState(vk) & 0x8000 for vk in vks):
                            self.currently_pressed.discard(mod_name)
                    for pressed_k in list(self.currently_pressed):
                        if pressed_k in ("windows", "alt", "ctrl", "shift") or pressed_k == name:
                            continue
                        k_vks = self._key_name_to_vks(pressed_k)
                        if k_vks and not any(u32.GetAsyncKeyState(vk) & 0x8000 for vk in k_vks):
                            self.currently_pressed.discard(pressed_k)
                    # Reset latched toggle-press guards if Windows dropped a prior WM_KEYUP
                    if self.toggle_active_press and (not self.dictate_toggle_keys or not self.is_combo_physically_down(self.dictate_toggle_keys)):
                        self.toggle_active_press = False
                    if self.ai_toggle_active_press and (not self.ai_toggle_keys or not self.is_combo_physically_down(self.ai_toggle_keys)):
                        self.ai_toggle_active_press = False
                except Exception:
                    pass

                is_new_press = name not in self.currently_pressed
                self.currently_pressed.add(name)

                # If a pure-modifier PTT chord (e.g. Win+Ctrl / Win+Alt) is waiting to settle and any extra key
                # arrives (such as HP Emoji F1 macro keys Alt/Shift/Space/.), cancel & poison that combo cleanly.
                if self._pending_ptt is not None and name not in self._pending_ptt["combo"]:
                    self._cancel_pending_ptt(poison=True)

                # Quick-Paste Last Dictation check (e.g. Alt+V) - Absolute Top Priority
                if is_new_press and self.paste_last_keys and self.paste_last_keys.issubset(self.currently_pressed):
                    if name in self.paste_last_keys and not any(k in self.currently_pressed for k in self._blocked_keys_for(self.paste_last_keys)):
                        self.currently_pressed.clear()
                        self._emit_action(self.on_paste_last)
                        return

                # Undo Last Paste check (e.g. Alt+Z)
                if is_new_press and self.undo_paste_keys and self.undo_paste_keys.issubset(self.currently_pressed):
                    if name in self.undo_paste_keys and not any(k in self.currently_pressed for k in self._blocked_keys_for(self.undo_paste_keys)):
                        self.currently_pressed.clear()
                        self._emit_action(self.on_undo_paste)
                        return

                # LiveTalk Call Window Toggle check (e.g. Win+Alt+L), even if Win+Alt dictate PTT started briefly first
                if is_new_press and self.enable_livetalk_hotkey and self.livetalk_keys and self.livetalk_keys.issubset(self.currently_pressed):
                    if name in self.livetalk_keys and not any(k in self.currently_pressed for k in self._blocked_keys_for(self.livetalk_keys)):
                        if self.is_recording and self.current_session_mode in ("ptt", "ai_ptt"):
                            self.is_recording = False
                            self.current_session_mode = None
                            self.session_from_hotkey = False
                            self.active_ptt_combo = set()
                            self._emit_action(self.on_cancel)
                        self._cancel_pending_ptt(poison=True)
                        self.currently_pressed.clear()
                        self._emit_action(self.on_livetalk_toggle)
                        return

                # A. Dynamic Promotion: User was in normal dictation and pressed AI keys -> Switch to AI Execution!
                if self.is_recording and self.current_session_type == "dictate":
                    is_ai_hit = False
                    if self.enable_ai_hotkey:
                        if self.ai_ptt_keys and self.ai_ptt_keys.issubset(self.currently_pressed):
                            is_ai_hit = True
                        elif self.ai_alias_keys and self.ai_alias_keys.issubset(self.currently_pressed):
                            is_ai_hit = True

                    if is_ai_hit:
                        self.current_session_type = "ai"
                        if self.current_session_mode == "ptt":
                            self.current_session_mode = "ai_ptt" if self.ai_mode in ("both", "hold") else "ai_toggle"
                            self.ai_ptt_press_time = time.time()
                            if self.current_session_mode == "ai_ptt":
                                self._start_ptt_watchdog("ai_ptt", self.ai_ptt_keys)
                        else:
                            self.current_session_mode = "ai_toggle"
                        self.ai_toggle_active_press = True
                        self._emit_action(self.on_mode_change, self.current_session_mode, "ai")
                        return

                # B. Dynamic Switch: From AI PTT to AI Hands-Free Toggle (e.g. tapping 'H' while holding Win+Ctrl)
                if self.is_recording and self.current_session_mode == "ai_ptt" and self.ai_mode in ("both", "toggle"):
                    can_promote_distinct = bool(self.ai_toggle_keys and self.ai_toggle_keys != self.ai_ptt_keys and self.ai_toggle_keys.issubset(self.currently_pressed))
                    can_promote_h = (name == "h" and name not in self.ai_ptt_keys and (self.ai_toggle_keys == self.ai_ptt_keys or "h" in self.ai_toggle_keys))
                    if is_new_press and (can_promote_distinct or can_promote_h):
                        self.current_session_mode = "ai_toggle"
                        self.ai_toggle_active_press = True
                        self._emit_action(self.on_mode_change, "ai_toggle", "ai")
                        return

                # C. Dynamic Switch: From Dictate PTT to Dictate Hands-Free Toggle (e.g. tapping 'H' while holding Win+Alt)
                if self.is_recording and self.current_session_mode == "ptt" and self.mode_setting in ("both", "toggle"):
                    can_promote_distinct = bool(self.dictate_toggle_keys and self.dictate_toggle_keys != self.dictate_ptt_keys and self.dictate_toggle_keys.issubset(self.currently_pressed))
                    can_promote_h = (name == "h" and name not in self.dictate_ptt_keys and (self.dictate_toggle_keys == self.dictate_ptt_keys or "h" in self.dictate_toggle_keys))
                    if is_new_press and (can_promote_distinct or can_promote_h):
                        self.current_session_mode = "toggle"
                        self.toggle_active_press = True
                        self._emit_action(self.on_mode_change, "toggle", "dictate")
                        return

                # D. If in AI Hands-Free Toggle mode, pressing AI keys stops it!
                if self.is_recording and self.current_session_mode == "ai_toggle":
                    if is_new_press and not self.ai_toggle_active_press:
                        hit_stop = False
                        for combo in (self.ai_toggle_keys, self.ai_ptt_keys, self.ai_alias_keys):
                            if combo and name in combo and combo.issubset(self.currently_pressed):
                                if not any(k in self.currently_pressed for k in self._blocked_keys_for(combo)):
                                    hit_stop = True
                                    break

                        if hit_stop:
                            self.is_recording = False
                            self.current_session_mode = None
                            self.session_from_hotkey = False
                            self.active_ptt_combo = set()
                            self.ai_toggle_active_press = True
                            self._emit_action(self.on_stop, "ai_toggle", "ai")
                            return

                # E. If in Dictate Hands-Free Toggle mode, pressing Dictate combos stops it!
                if self.is_recording and self.current_session_mode == "toggle":
                    if is_new_press and not self.toggle_active_press:
                        hit_stop = False
                        for combo in (self.dictate_toggle_keys, self.dictate_ptt_keys):
                            if combo and name in combo and combo.issubset(self.currently_pressed):
                                if not any(k in self.currently_pressed for k in self._blocked_keys_for(combo)):
                                    hit_stop = True
                                    break

                        if hit_stop:
                            self.is_recording = False
                            self.current_session_mode = None
                            self.session_from_hotkey = False
                            self.active_ptt_combo = set()
                            self.toggle_active_press = True
                            self._emit_action(self.on_stop, "toggle", "dictate")
                            return

                # F. Idle -> Start recording
                if not self.is_recording:
                    # 1. AI Assistant Hands-Free Toggle (skip when ai_toggle_keys == ai_ptt_keys in 'both' mode so PTT hold/tap works)
                    if self.enable_ai_hotkey and self.ai_mode in ("both", "toggle"):
                        if self.ai_toggle_keys and (self.ai_mode == "toggle" or self.ai_toggle_keys != self.ai_ptt_keys) and self.ai_toggle_keys.issubset(self.currently_pressed):
                            if is_new_press and name in self.ai_toggle_keys and not self.ai_toggle_active_press and not any(k in self.currently_pressed for k in self._blocked_keys_for(self.ai_toggle_keys)):
                                self.is_recording = True
                                self.session_from_hotkey = True
                                self.current_session_type = "ai"
                                self.current_session_mode = "ai_toggle"
                                self.ai_toggle_active_press = True
                                self._emit_action(self.on_start, "ai_toggle", "ai")
                                return

                    # 2. AI Assistant Push-to-Talk Hold (e.g. Win + Ctrl)
                    if self.enable_ai_hotkey and self.ai_mode in ("both", "hold"):
                        if self.ai_ptt_keys and self.ai_ptt_keys.issubset(self.currently_pressed):
                            if (
                                is_new_press
                                and name in self.ai_ptt_keys
                                and frozenset(self.ai_ptt_keys) not in self._poisoned_combos
                                and not (self.currently_pressed - self.ai_ptt_keys)
                                and not any(k in self.currently_pressed for k in self._blocked_keys_for(self.ai_ptt_keys))
                                and not self._extra_physical_keys_down(self.ai_ptt_keys)
                            ):
                                if self._is_pure_modifier_combo(self.ai_ptt_keys):
                                    self._arm_pending_ptt("ai_ptt", "ai", self.ai_ptt_keys)
                                else:
                                    self.ai_ptt_press_time = time.time()
                                    self.is_recording = True
                                    self.session_from_hotkey = True
                                    self.current_session_type = "ai"
                                    self.current_session_mode = "ai_ptt"
                                    self._start_ptt_watchdog("ai_ptt", self.ai_ptt_keys)
                                    self._emit_action(self.on_start, "ai_ptt", "ai")
                                return

                    # 3. AI Assistant Shortcut Alias (e.g. Win + Ctrl + A) when distinct from ai_ptt/ai_toggle
                    if self.enable_ai_hotkey and self.ai_alias_keys and self.ai_alias_keys != self.ai_ptt_keys and self.ai_alias_keys != self.ai_toggle_keys:
                        if self.ai_alias_keys.issubset(self.currently_pressed):
                            if is_new_press and name in self.ai_alias_keys and not self.ai_toggle_active_press and not any(k in self.currently_pressed for k in self._blocked_keys_for(self.ai_alias_keys)):
                                self.is_recording = True
                                self.session_from_hotkey = True
                                self.current_session_type = "ai"
                                self.current_session_mode = "ai_ptt" if self.ai_mode in ("both", "hold") else "ai_toggle"
                                if self.current_session_mode == "ai_ptt":
                                    self.ai_ptt_press_time = time.time()
                                    self._start_ptt_watchdog("ai_ptt", self.ai_alias_keys)
                                self.ai_toggle_active_press = True
                                self._emit_action(self.on_start, self.current_session_mode, "ai")
                                return

                    # 4. Dictation Hands-Free Toggle (e.g. Win + Alt + H; skip if equal to ptt in 'both' mode so hold works)
                    if self.mode_setting in ("both", "toggle"):
                        if self.dictate_toggle_keys and (self.mode_setting == "toggle" or self.dictate_toggle_keys != self.dictate_ptt_keys) and self.dictate_toggle_keys.issubset(self.currently_pressed):
                            if is_new_press and name in self.dictate_toggle_keys and not self.toggle_active_press and not any(k in self.currently_pressed for k in self._blocked_keys_for(self.dictate_toggle_keys)):
                                self.is_recording = True
                                self.session_from_hotkey = True
                                self.current_session_type = "dictate"
                                self.current_session_mode = "toggle"
                                self.toggle_active_press = True
                                self._emit_action(self.on_start, "toggle", "dictate")
                                return

                    # 5. Dictation Push-to-Talk Hold (e.g. Win + Alt or Ctrl + Space)
                    if self.mode_setting in ("both", "push_to_talk"):
                        if self.dictate_ptt_keys and self.dictate_ptt_keys.issubset(self.currently_pressed):
                            if (
                                is_new_press
                                and name in self.dictate_ptt_keys
                                and frozenset(self.dictate_ptt_keys) not in self._poisoned_combos
                                and not (self.currently_pressed - self.dictate_ptt_keys)
                                and not any(k in self.currently_pressed for k in self._blocked_keys_for(self.dictate_ptt_keys))
                                and not self._extra_physical_keys_down(self.dictate_ptt_keys)
                            ):
                                if self._is_pure_modifier_combo(self.dictate_ptt_keys):
                                    self._arm_pending_ptt("ptt", "dictate", self.dictate_ptt_keys)
                                else:
                                    self.is_recording = True
                                    self.session_from_hotkey = True
                                    self.current_session_type = "dictate"
                                    self.current_session_mode = "ptt"
                                    self._start_ptt_watchdog("ptt", self.dictate_ptt_keys)
                                    self._emit_action(self.on_start, "ptt", "dictate")
                                return

            elif event.event_type == "up":
                # Handle fast clean release of a pure-modifier chord before settle timer fired
                if self._pending_ptt is not None and name in self._pending_ptt["combo"]:
                    pending = self._pending_ptt
                    hold_dur = time.monotonic() - pending["press_mono"]
                    is_clean_tap = (
                        frozenset(pending["combo"]) not in self._poisoned_combos
                        and self.currently_pressed.issubset(pending["combo"])
                        and not self._extra_physical_keys_down(pending["combo"])
                        and hold_dur >= self._min_human_tap_sec
                    )
                    self._cancel_pending_ptt(poison=False)
                    if is_clean_tap and pending["mode"] == "ai_ptt":
                        self._emit_summon()

                # If AI Push-to-Talk was recording and ANY of its combo keys is released, stop immediately!
                if self.is_recording and self.current_session_mode == "ai_ptt":
                    if name in self.ai_ptt_keys or (self.ai_alias_keys and name in self.ai_alias_keys):
                        self.is_recording = False
                        self.current_session_mode = None
                        self.session_from_hotkey = False
                        self.active_ptt_combo = set()
                        press_dur = time.time() - getattr(self, "ai_ptt_press_time", 0)
                        if press_dur < 0.22:
                            # Quick tap (< 220ms): Summon assistant and focus prompt for typing!
                            self._emit_action(self.on_cancel)
                            self._emit_summon()
                        else:
                            self._emit_action(self.on_stop, "ai_ptt", "ai")

                # If Dictation Push-to-Talk was recording and ANY of its combo keys is released, stop immediately!
                elif self.is_recording and self.current_session_mode == "ptt":
                    if name in self.dictate_ptt_keys:
                        self.is_recording = False
                        self.current_session_mode = None
                        self.session_from_hotkey = False
                        self.active_ptt_combo = set()
                        self._emit_action(self.on_stop, "ptt", "dictate")

                self.currently_pressed.discard(name)
                if self._poisoned_combos:
                    self._poisoned_combos = {c for c in self._poisoned_combos if (c & self.currently_pressed)}
                if not self.dictate_toggle_keys or not self.dictate_toggle_keys.issubset(self.currently_pressed):
                    if self.mode_setting == "toggle" or self.dictate_toggle_keys == self.dictate_ptt_keys or not self.dictate_ptt_keys or not self.dictate_ptt_keys.issubset(self.currently_pressed):
                        self.toggle_active_press = False
                if not self.ai_toggle_keys or not self.ai_toggle_keys.issubset(self.currently_pressed):
                    if self.ai_mode == "toggle" or self.ai_toggle_keys == self.ai_ptt_keys or not self.ai_ptt_keys or not self.ai_ptt_keys.issubset(self.currently_pressed):
                        self.ai_toggle_active_press = False


# ---------------------------------------------------------------------------
# 4. Core Dictation Engine: Real-Time gRPC-Web Audio Streaming
# ---------------------------------------------------------------------------
class DictationDaemon:
    def __init__(self, pill_widget: "FloatingPill" = None, defer_connect: bool = False):
        self.cfg = db.load_config()
        self.enable_sound = self.cfg.get("enable_sound", True)
        self.auto_mute_media_on_dictate = self.cfg.get("auto_mute_media_on_dictate", True)
        self.enable_context_cascade = self.cfg.get("enable_context_cascade", True)
        self.toggle_hotkey = self.cfg.get("toggle_hotkey", self.cfg.get("hotkey", "windows+alt+h"))
        self.ptt_hotkey = self.cfg.get("push_to_talk_hotkey", "windows+alt")
        self.dictation_mode = HotkeyManager._normalize_mode(self.cfg.get("dictation_mode", "both"), default="both")

        self.port = None
        self.scheme = "https"
        self.csrf_token = None
        self.headers = {}
        self.base_url = ""
        self._auth_fingerprint = ""
        self._local_vscdb_fp = ""
        self._auth_email = ""
        self._auth_name = ""
        self._auth_authenticated = False
        self._auth_logged_out = False
        self._connected_is_hub = False
        self._connected_is_unified = False
        self._consecutive_signed_out = 0

        self.pill = pill_widget
        self.is_recording = False
        self.session_lock = threading.RLock()
        self._reload_lock = threading.Lock()
        self._stream_state_lock = threading.Lock()
        self._shutdown_lock = threading.Lock()
        self._shutting_down = False
        self._shutdown_done = threading.Event()

        self.audio_queue = queue.Queue()
        self.accumulator = TranscriptAccumulator()
        self.session_ready_event = threading.Event()
        self.sender_done_event = threading.Event()
        self.stream_done_event = threading.Event()
        self.stop_requested = threading.Event()
        self.session_id = None
        self.session_seq = 0
        self.stream_response = None
        self._byok_stt_stream = None
        self._session_byok_stt = False
        self._byok_livetalk_gen = 0

        self.session_pcm_bytes = bytearray()
        self._dsp = None
        self.active_app_at_start = "Desktop"
        self.active_window_title = ""

        self.input_rate = 48000
        self.channels = 2
        self.active_input_rate = 48000
        self.active_channels = 2
        self.block_size = 1920
        self.start_time = 0.0
        self.auto_paste = self.cfg.get("auto_paste", True)
        self.mic_device = (self.cfg.get("mic_device") or "").strip()
        self.enable_ai_polish = self.cfg.get("enable_ai_polish", True)
        self.ai_model = self.cfg.get("ai_model", "MODEL_PLACEHOLDER_M198")
        self.ai_preset_mode = self.cfg.get("ai_preset_mode", "flow")
        self.ai_system_prompt = self.cfg.get("ai_system_prompt", "")
        self.paste_last_hotkey = self.cfg.get("paste_last_hotkey", "alt+v")
        self.undo_paste_hotkey = self.cfg.get("undo_paste_hotkey", "alt+z")
        self.last_dictated_text = ""
        self.active_system_ctx = None

        # Dedicated AI Assistant Shortcut Configuration
        self.enable_ai_hotkey = self.cfg.get("enable_ai_hotkey", True)
        self.ai_ptt_hotkey = self.cfg.get("ai_ptt_hotkey", "windows+ctrl")
        self.ai_toggle_hotkey = self.cfg.get("ai_toggle_hotkey", "windows+ctrl+h")
        self.ai_hotkey = self.cfg.get("ai_hotkey", "windows+ctrl+a")
        self.ai_hotkey_mode = self.cfg.get("ai_hotkey_mode", "both")
        self.enable_livetalk_hotkey = self.cfg.get("enable_livetalk_hotkey", True)
        self.livetalk_hotkey = self.cfg.get("livetalk_hotkey", "windows+alt+l")
        self.active_session_type = "dictate"
        self._livetalk_mgr = None
        self._byok_livetalk = None
        self._session_byok_stt = False

        # Deep Contextual Awareness & Granular Limits
        self.enable_deep_context = self.cfg.get("enable_deep_context", True)
        self.ctx_include_window = self.cfg.get("ctx_include_window", True)
        self.ctx_include_cursor = self.cfg.get("ctx_include_cursor", True)
        self.ctx_include_focused_control = self.cfg.get("ctx_include_focused_control", True)
        self.ctx_include_field_content = self.cfg.get("ctx_include_field_content", True)
        self.ctx_include_history = self.cfg.get("ctx_include_history", True)
        self.ctx_max_field_words = int(self.cfg.get("ctx_max_field_words") or 500)
        self.ctx_history_limit = int(self.cfg.get("ctx_history_limit") or 5)

        self.tray_icon = None
        self.input_stream = None
        self._last_hub_scan_ts = 0.0
        self._last_alive_check_ts = 0.0
        self._last_vscdb_stat_sig = None
        self._last_hub_stat_sig = None
        self._audio_dev_lock = threading.Lock()
        self._cached_mic_spec = None
        self.mic_noise_floor = max(0.001, min(0.04, float(self.cfg.get("mic_noise_floor") or 0.0065)))
        self.is_mic_test = False
        self._mic_test_stream = None
        self._mic_test_timer = None
        self._mic_test_lock = threading.Lock()
        self._sender_conn_lock = threading.Lock()
        self._sender_tls_conn = None
        self._ctx_ready_event = threading.Event()
        self._ctx_ready_event.set()
        self.stop_trailing_ms = max(100, min(1000, int(self.cfg.get("stop_trailing_ms") or 250)))
        self._voice_listeners_lock = threading.Lock()
        self._voice_listeners = set()
        self._last_voice_emit_ts = 0.0
        self._voice_bands_norm = [0.0] * 7
        self._voice_level_norm = 0.0

        # Ordered FIFO session lifecycle queue (prevents quick-release stop racing ahead of start)
        self._lifecycle_queue = queue.SimpleQueue()
        threading.Thread(target=self._lifecycle_worker, daemon=True, name="SessionLifecycle").start()

        # Safe connection initialization after all attributes are loaded
        if not defer_connect:
            self.ensure_connected(auto_start=True)
        threading.Thread(target=self._connection_watcher, daemon=True, name="LSWatcher").start()

        # Background orphan sweep / retention maintenance shortly after startup
        threading.Timer(6.0, self._run_startup_vault_maintenance).start()

        # Context cascade cache (polled periodically in background)
        self.cached_cascade_id = ""
        threading.Thread(target=self._cascade_poller, daemon=True).start()

        # Config file watcher (detects UI setting changes dynamically)
        self._last_config_mtime = 0
        threading.Thread(target=self._config_file_watcher, daemon=True).start()

        # Initialize Dual-Mode Hotkey Manager wired through ordered FIFO lifecycle queue
        self.hotkey_mgr = HotkeyManager(
            toggle_hotkey=self.toggle_hotkey,
            ptt_hotkey=self.ptt_hotkey,
            paste_last_hotkey=self.paste_last_hotkey,
            undo_paste_hotkey=self.undo_paste_hotkey,
            mode=self.dictation_mode,
            ai_ptt_hotkey=self.ai_ptt_hotkey,
            ai_toggle_hotkey=self.ai_toggle_hotkey,
            ai_hotkey=self.ai_hotkey,
            ai_mode=self.ai_hotkey_mode,
            enable_ai_hotkey=self.enable_ai_hotkey,
            livetalk_hotkey=self.livetalk_hotkey,
            enable_livetalk_hotkey=self.enable_livetalk_hotkey,
            on_start=lambda m, st="dictate": self.enqueue_session_action("start", m, st),
            on_stop=lambda m, st="dictate": self.enqueue_session_action("stop", m, st),
            on_mode_change=lambda m, st="dictate": self.enqueue_session_action("mode_change", m, st),
            on_paste_last=lambda: threading.Thread(target=self.trigger_paste_last, daemon=True).start(),
            on_undo_paste=lambda: threading.Thread(target=self.trigger_undo_last_paste, daemon=True).start(),
            on_cancel=lambda: self.enqueue_session_action("cancel", None, None),
            on_livetalk_toggle=lambda: threading.Thread(target=self.trigger_livetalk_toggle, daemon=True).start(),
        )

    def get_livetalk_manager(self):
        with self._reload_lock:
            if self._livetalk_mgr is None:
                import livetalk_service
                self._livetalk_mgr = livetalk_service.LiveTalkManager(daemon_ref=self)
            return self._livetalk_mgr

    def start_byok_livetalk(self, model: str = "gemini-4-live", voice: str = "Kore", playback_speed: float = 1.0) -> dict:
        import gemini_byok_service
        if not gemini_byok_service.has_api_key():
            return {"success": False, "error": "Gemini BYOK API key is not configured. Add it in Settings → BYOK & Models."}
        self.stop_byok_livetalk()
        lt_mgr = self.get_livetalk_manager()
        try:
            if getattr(lt_mgr, "active", False):
                lt_mgr.stop()
        except Exception:
            pass

        self._byok_livetalk_gen = int(getattr(self, "_byok_livetalk_gen", 0)) + 1
        gen = self._byok_livetalk_gen

        def _emit(evt: dict):
            ev_type = str((evt or {}).get("type") or "status")
            payload = {k: v for k, v in (evt or {}).items() if k != "type"}
            lt_mgr._broadcast(ev_type, **payload)

        sess = gemini_byok_service.GeminiByokLiveTalkSession(
            _emit,
            model=model,
            voice=voice,
            session_gen=gen,
            playback_speed=float(playback_speed or self.cfg.get("livetalk_playback_speed") or 1.0),
        )
        res = sess.start()
        if res.get("success"):
            self._byok_livetalk = sess
            return res
        return res

    def stop_byok_livetalk(self) -> None:
        sess = getattr(self, "_byok_livetalk", None)
        self._byok_livetalk = None
        if sess is not None:
            try:
                sess.stop()
            except Exception:
                pass

    def is_livetalk_active(self) -> bool:
        """Returns True while a LiveTalk voice call is active (suppresses dictation overlay/mic contention)."""
        byok_lt = getattr(self, "_byok_livetalk", None)
        if byok_lt is not None and getattr(byok_lt, "active", False):
            return True
        mgr = self._livetalk_mgr
        return bool(mgr and getattr(mgr, "active", False))

    def trigger_livetalk_toggle(self):
        notify_assistant_bridge("livetalk-toggle", "")

    def _lifecycle_worker(self):
        while not self._shutting_down:
            try:
                action, mode, session_type = self._lifecycle_queue.get()
            except Exception:
                break
            try:
                if action == "start":
                    self.start_session(mode or "toggle", session_type or "dictate")
                elif action == "stop":
                    self.stop_session(mode, session_type)
                elif action == "cancel":
                    self.cancel_session()
                elif action == "mode_change":
                    self.switch_to_hands_free_mode(mode or "toggle", session_type)
            except Exception as lc_err:
                _append_crash_log(f"\n--- {time.ctime()} lifecycle '{action}' error ---\n{traceback.format_exc()}\n")
                print(f"[Daemon] Session lifecycle '{action}' error: {lc_err}")
                if action in ("start", "stop", "cancel"):
                    self.is_recording = False
                    self.stop_requested.set()
                    try:
                        self.hotkey_mgr.sync_session_state(False)
                    except Exception:
                        pass
                    if self.pill:
                        try:
                            self.pill.hide()
                        except Exception:
                            pass

    def enqueue_session_action(self, action: str, mode: str = None, session_type: str = None):
        if action in ("start", "mode_change") and (session_type or "dictate") != "ai" and self.is_livetalk_active():
            try:
                self.hotkey_mgr.sync_session_state(False)
            except Exception:
                pass
            return
        if action == "cancel":
            # Immediately silence & hide pill before queueing teardown so X/close is always 0ms instant
            self.stop_requested.set()
            self.is_recording = False
            try:
                self.hotkey_mgr.sync_session_state(False)
            except Exception:
                pass
            self._broadcast_voice_event({"type": "voice", "recording": False, "session_type": "idle", "level": 0.0, "bands": [0.0] * 7})
            if self.pill:
                try:
                    self.pill.hide()
                except Exception:
                    pass
        self._lifecycle_queue.put((action, mode, session_type))

    def _abort_stream_async(self, active_sid: str = None, active_resp=None, port: int = 0, csrf: str = ""):
        """Ends AudioSession and shuts down any blocked HTTP stream socket off the lifecycle thread."""
        def _worker():
            llm_mod = globals().get("llm_refiner")
            if active_sid and port and csrf and llm_mod:
                try:
                    llm_mod._post_grpc_json(
                        port,
                        csrf,
                        "EndAudioSession",
                        {"sessionId": active_sid},
                        timeout=1.2,
                    )
                except Exception:
                    pass
            if active_resp is not None:
                try:
                    import socket
                    raw_fp = getattr(active_resp, "fp", None)
                    raw_sock = getattr(raw_fp, "raw", None)
                    inner_sock = getattr(raw_sock, "_sock", None) if raw_sock is not None else None
                    if inner_sock is not None:
                        try:
                            inner_sock.shutdown(socket.SHUT_RDWR)
                        except Exception:
                            pass
                        try:
                            inner_sock.close()
                        except Exception:
                            pass
                except Exception:
                    pass
                try:
                    active_resp.close()
                except Exception:
                    pass
        threading.Thread(target=_worker, daemon=True, name="AbortAudioStream").start()

    def register_voice_listener(self) -> queue.Queue:
        q = queue.Queue(maxsize=48)
        with self._voice_listeners_lock:
            self._voice_listeners.add(q)
        return q

    def unregister_voice_listener(self, q: queue.Queue):
        with self._voice_listeners_lock:
            self._voice_listeners.discard(q)

    def get_voice_snapshot(self) -> dict:
        return {
            "type": "voice",
            "recording": bool(self.is_recording),
            "session_type": self.active_session_type if self.is_recording else "idle",
            "level": round(float(self._voice_level_norm if self.is_recording else 0.0), 4),
            "bands": [round(float(x), 4) for x in (self._voice_bands_norm if self.is_recording else [0.0] * 7)],
        }

    def _broadcast_voice_event(self, payload: dict):
        with self._voice_listeners_lock:
            listeners = list(self._voice_listeners)
        for q in listeners:
            try:
                if q.full():
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        pass
                q.put_nowait(payload)
            except Exception:
                pass

    @property
    def dsp(self):
        if self._dsp is None:
            self._dsp = _ensure_symbol("AudioDSP")()
        return self._dsp

    @dsp.setter
    def dsp(self, value):
        self._dsp = value

    @staticmethod
    def _compute_voice_bands(mono: "np.ndarray", sample_rate: int, noise_floor: float = 0.0065):
        """Computes noise-gated linear speech intensity (0..1) and 7 vocal FFT frequency bands."""
        np_mod = _ensure_symbol("np")
        if mono is None or len(mono) == 0:
            return 0.0, [0.0] * 7
        rms = float(np_mod.sqrt(np_mod.mean(np_mod.square(mono))))
        gate = max(0.001, min(0.04, float(noise_floor or 0.0065)))
        if rms <= gate:
            return 0.0, [0.0] * 7

        # Smooth proportional level (silence = 0.0, speech = 0.05..1.0)
        adj_rms = rms - gate
        level = min(1.0, (adj_rms / 0.11) ** 0.72)
        if level < 0.02:
            return 0.0, [0.0] * 7

        n = len(mono)
        if n < 32 or sample_rate <= 0:
            return level, [level] * 7

        windowed = (mono - float(np_mod.mean(mono))) * np_mod.hanning(n).astype(np_mod.float32)
        spec = np_mod.abs(np_mod.fft.rfft(windowed))
        freqs = np_mod.fft.rfftfreq(n, d=1.0 / float(sample_rate))
        band_edges = (
            (85.0, 210.0),
            (210.0, 400.0),
            (400.0, 720.0),
            (720.0, 1200.0),
            (1200.0, 1900.0),
            (1900.0, 2850.0),
            (2850.0, 4200.0),
        )
        raw_vals = []
        norm_denom = max(1.0, float(n) * 0.12)
        for lo, hi in band_edges:
            mask = (freqs >= lo) & (freqs < hi)
            if np_mod.any(mask):
                mag = float(np_mod.sqrt(np_mod.mean(np_mod.square(spec[mask])))) / norm_denom
            else:
                mag = adj_rms
            raw_vals.append(min(1.0, (mag ** 0.65) * 1.15))

        max_band = max(raw_vals) if raw_vals else 0.0
        if max_band > 1e-6:
            bands = [min(1.0, (0.30 * level + 0.70 * (v / max(max_band, 0.35))) * min(1.0, level * 1.45)) for v in raw_vals]
        else:
            bands = [level] * 7
        return level, bands

    def stop_mic_test(self):
        """Stops any active microphone calibration test stream cleanly."""
        with self._mic_test_lock:
            self.is_mic_test = False
            if self._mic_test_timer:
                try:
                    self._mic_test_timer.cancel()
                except Exception:
                    pass
                self._mic_test_timer = None
            stream = self._mic_test_stream
            self._mic_test_stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        if not self.is_recording:
            self._broadcast_voice_event({"type": "voice", "recording": False, "session_type": "idle", "level": 0.0, "bands": [0.0] * 7})

    def _open_input_stream_with_fallback(self, callback, desired_mic: str = "", use_cache: bool = True, allow_default_fallback: bool = True) -> dict:
        """Opens a PortAudio InputStream trying WASAPI/DirectSound/MME backends, candidate rates/channels, and HW refresh."""
        desired_clean = str(desired_mic or "").strip()
        desired_key = desired_clean.lower()
        cached_spec = self._cached_mic_spec if (
            use_cache
            and isinstance(getattr(self, "_cached_mic_spec", None), dict)
            and self._cached_mic_spec.get("mic_key") == desired_key
        ) else None
        base_input_rate = int(getattr(self, "input_rate", 48000) or 48000)
        base_channels = max(1, int(getattr(self, "channels", 1) or 1))
        last_err = None

        for hw_retry in range(2):
            if hw_retry > 0:
                self.refresh_audio_devices(force=True)
                cached_spec = None
            candidate_indices = resolve_mic_device_candidates(desired_clean)
            device_attempts = []
            if cached_spec and cached_spec.get("device") in (candidate_indices if desired_clean else [None]):
                device_attempts.append((cached_spec["device"], [(cached_spec["sr"], cached_spec["ch"])]))
            for idx in candidate_indices:
                device_attempts.append((idx, None))
            if not desired_clean or allow_default_fallback or not candidate_indices:
                device_attempts.append((None, None))

            seen_cfg = set()
            for target_dev, pinned_rates in device_attempts:
                dev_name = str(cached_spec.get("device_name") or "") if (pinned_rates is not None and cached_spec) else ""
                if pinned_rates is not None:
                    mic_candidates = pinned_rates
                else:
                    mic_candidates = []
                    if cached_spec and cached_spec.get("device") == target_dev:
                        mic_candidates.append((cached_spec["sr"], cached_spec["ch"]))
                    sd_mod = _ensure_symbol("sd")
                    try:
                        dev_info = sd_mod.query_devices(device=target_dev) if target_dev is not None else sd_mod.query_devices(kind="input")
                        if isinstance(dev_info, dict):
                            dev_name = str(dev_info.get("name") or "").strip()
                            def_sr = int(round(float(dev_info.get("default_samplerate") or 0)))
                            max_ch = max(1, int(dev_info.get("max_input_channels") or 1))
                            if def_sr > 0:
                                mic_candidates.append((def_sr, min(2, max_ch)))
                                mic_candidates.append((def_sr, 1))
                    except Exception:
                        pass
                    mic_candidates.extend([(48000, 1), (base_input_rate, base_channels), (base_input_rate, 1), (16000, 1)])

                for sr, ch in mic_candidates:
                    if sr <= 0 or ch <= 0 or (target_dev, sr, ch) in seen_cfg:
                        continue
                    seen_cfg.add((target_dev, sr, ch))
                    try:
                        sd_mod = _ensure_symbol("sd")
                        blk = max(320, int(round(sr * 0.04)))
                        stream = sd_mod.InputStream(
                            samplerate=sr,
                            channels=ch,
                            device=target_dev,
                            dtype="float32",
                            blocksize=blk,
                            callback=callback,
                        )
                        stream.start()
                        if use_cache:
                            self._cached_mic_spec = {
                                "mic_key": desired_key,
                                "device": target_dev,
                                "device_name": dev_name or desired_clean,
                                "sr": sr,
                                "ch": ch,
                            }
                        return {
                            "stream": stream,
                            "sr": sr,
                            "ch": ch,
                            "device": target_dev,
                            "device_name": dev_name or desired_clean,
                            "fallback_used": bool(desired_clean and target_dev is None),
                            "error": None,
                        }
                    except Exception as e:
                        last_err = e
        return {
            "stream": None,
            "sr": base_input_rate,
            "ch": base_channels,
            "device": None,
            "device_name": desired_clean,
            "fallback_used": False,
            "error": last_err,
        }

    def start_mic_test(self, duration_sec: float = 20.0, device_name=None) -> dict:
        """Temporarily opens the active microphone to stream real-time level meters for Settings calibration."""
        if self.is_recording:
            return {"success": False, "ok": False, "error": "Recording already active"}
        ensure_heavy_modules(["sd", "np"])
        np_mod = _ensure_symbol("np")
        self.stop_mic_test()

        def _test_cb(indata, frames, time_info, status):
            if not self.is_mic_test or self.is_recording:
                return
            if indata.ndim > 1 and indata.shape[1] >= 2:
                mono = (indata[:, 0] + indata[:, 1]) / 2.0
            elif indata.ndim > 1:
                mono = indata[:, 0]
            else:
                mono = indata
            rms_raw = float(np_mod.sqrt(np_mod.mean(np_mod.square(mono)))) if len(mono) > 0 else 0.0
            level, bands = self._compute_voice_bands(mono, self._mic_test_rate, noise_floor=self.mic_noise_floor)
            now_m = time.monotonic()
            if (now_m - self._last_mic_test_emit) >= 0.045:
                self._last_mic_test_emit = now_m
                self._broadcast_voice_event({
                    "type": "voice",
                    "recording": False,
                    "mic_test": True,
                    "session_type": "mic_test",
                    "rms": round(rms_raw, 5),
                    "noise_floor": round(self.mic_noise_floor, 5),
                    "level": round(level, 4),
                    "bands": [round(x, 4) for x in bands],
                })

        self._last_mic_test_emit = 0.0
        self._mic_test_rate = 48000
        target_mic = self.mic_device if device_name is None else str(device_name or "").strip()
        open_res = self._open_input_stream_with_fallback(
            _test_cb,
            desired_mic=target_mic,
            use_cache=False,
            allow_default_fallback=True,
        )
        opened = open_res.get("stream")
        if opened is None:
            raw_err = open_res.get("error")
            err_msg, perm = _build_mic_open_error_message(raw_err)
            print(f"[Daemon] Mic test open failed (device='{target_mic}'): {err_msg} (raw={raw_err})")
            return {
                "success": False,
                "ok": False,
                "error": err_msg,
                "raw_error": str(raw_err or ""),
                "permission": perm,
            }

        self._mic_test_rate = int(open_res.get("sr") or 48000)
        with self._mic_test_lock:
            self.is_mic_test = True
            self._mic_test_stream = opened
            t = threading.Timer(max(3.0, min(60.0, float(duration_sec or 20.0))), self.stop_mic_test)
            t.daemon = True
            self._mic_test_timer = t
            t.start()
        return {
            "success": True,
            "ok": True,
            "status": "started",
            "device": open_res.get("device_name") or target_mic or "System Default Microphone",
            "samplerate": self._mic_test_rate,
            "fallback_used": bool(open_res.get("fallback_used")),
            "permission": get_microphone_permission_status(),
        }

    def trigger_paste_last(self):
        """Immediately pastes the most recent dictation into the currently focused window."""
        with self.session_lock:
            if self.is_recording:
                print("[Daemon] Canceling active recording to fulfill Quick-Paste (Alt+V)...")
                self.cancel_session()

        text = getattr(self, "last_dictated_text", "")
        if not text:
            # Query persistent history for the latest dictation
            recent = db.get_history(limit=1)
            if recent and recent[0].get("text"):
                text = recent[0]["text"]
                self.last_dictated_text = text

        if not text:
            print("[Daemon] No prior dictation to paste.")
            if self.pill:
                self.pill.show_toast("No history", variant="warning", duration_ms=1400)
            return

        print(f"[Daemon] Quick-Pasting last dictation ({len(text.split())} words)...")
        paste_all_at_once(text)
        play_sound("done", self.enable_sound)
        if self.pill:
            self.pill.show_toast("Re-Pasted!", variant="success", duration_ms=1100)

    def trigger_undo_last_paste(self):
        """Undoes the most recent pasted dictation in the focused window (Ctrl+Z)."""
        with self.session_lock:
            if self.is_recording:
                self.cancel_session()
        if _ensure_symbol("system_context").undo_last_paste():
            play_sound("done", self.enable_sound)
            if self.pill:
                self.pill.show_toast("Undid Paste", variant="success", duration_ms=1200)

    def switch_to_hands_free_mode(self, mode="toggle", session_type=None):
        if session_type:
            self.active_session_type = session_type
        play_sound("switch", self.enable_sound)
        if self.active_session_type == "ai":
            self.update_tray_tooltip("AntigravityFlow: AI Execution (HANDS-FREE)...")
        else:
            self.update_tray_tooltip("AntigravityFlow: Recording (HANDS-FREE)...")
        if self.pill:
            self.pill.set_session_type(self.active_session_type)
            self.pill.set_mode("toggle")

    def _reset_ls_connection(self):
        old_port = getattr(self, "port", None)
        self.port = None
        self.scheme = "https"
        self.csrf_token = None
        self.headers = {}
        self.base_url = ""
        self._connected_is_hub = False
        self._connected_is_unified = False
        self._consecutive_signed_out = 0
        self._last_alive_check_ts = 0.0
        with getattr(self, "_sender_conn_lock", threading.Lock()):
            conn = getattr(self, "_sender_tls_conn", None)
            self._sender_tls_conn = None
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        llm_mod = globals().get("llm_refiner")
        try:
            if llm_mod and hasattr(llm_mod, "reset_tls_connections"):
                llm_mod.reset_tls_connections(old_port)
        except Exception:
            pass

    def reconcile_auth_state(self, local_auth: dict = None):
        """Detects Antigravity logouts or account switches and clears stale caches immediately.
        Never disrupts an active recording session and respects Unified Login live Hub authority."""
        if getattr(self, "is_recording", False):
            return not bool(getattr(self, "_auth_logged_out", False))
        llm_mod = _ensure_symbol("llm_refiner")
        local_auth = local_auth if local_auth is not None else llm_mod.get_antigravity_local_auth_state()
        local_fp = local_auth.get("fingerprint") or ""
        local_email = (local_auth.get("email") or "").strip()
        local_name = (local_auth.get("name") or "").strip()
        signed_out_local = bool(local_auth.get("vscdb_present") and local_auth.get("signed_in") is False)
        is_hub_live = bool(getattr(self, "_connected_is_hub", False) and self.port and self.csrf_token and self._auth_authenticated)
        is_unified_live = bool(getattr(self, "_connected_is_unified", False) and self.port and self.csrf_token and self._auth_authenticated)

        # If legacy state.vscdb appears signed out, only lock when a live CSRF-authenticated server
        # actually confirms explicit_signed_out — never when Antigravity is closed/restarting/busy.
        if signed_out_local and not is_unified_live:
            hub_authenticated = False
            live_explicit_out = False
            for hub in llm_refiner._find_running_hub_servers():
                if not hub.get("is_host_bridge"):
                    continue
                if hub.get("scheme"):
                    llm_refiner.set_server_scheme(hub["port"], hub["scheme"])
                if llm_refiner._probe_https_port(hub["port"], hub["csrf_token"], timeout=0.45):
                    live_h = llm_refiner._probe_live_auth_on_server(hub["port"], hub["csrf_token"], timeout=0.9)
                    if live_h.get("csrf_rejected"):
                        continue
                    if live_h.get("authenticated") and (live_h.get("email") or live_h.get("name")):
                        hub_authenticated = True
                        self._consecutive_signed_out = 0
                        local_email = live_h.get("email") or local_email
                        local_name = live_h.get("name") or local_name
                        break
                    if not live_h.get("explicit_signed_out"):
                        self._consecutive_signed_out = 0
                        return True
                    live_explicit_out = True
            # Also check currently connected live server before giving up
            if not hub_authenticated and not live_explicit_out and self.port and self.csrf_token:
                cur_live = llm_refiner._probe_live_auth_on_server(self.port, self.csrf_token, timeout=0.9)
                if cur_live.get("authenticated") and (cur_live.get("email") or cur_live.get("name")):
                    if cur_live.get("unified") or cur_live.get("supports_unified_login"):
                        self._connected_is_unified = True
                    self._consecutive_signed_out = 0
                    return True
                if cur_live.get("explicit_signed_out") and not cur_live.get("csrf_rejected"):
                    live_explicit_out = True
            if not hub_authenticated:
                if not live_explicit_out:
                    # No live server confirmed sign-out — never falsely lock out or wipe user profile
                    return True
                self._consecutive_signed_out = int(getattr(self, "_consecutive_signed_out", 0)) + 1
                if self._consecutive_signed_out < 2:
                    return True
                was_logged_in = self._auth_authenticated or not self._auth_logged_out
                self._auth_logged_out = True
                self._auth_authenticated = False
                self._auth_email = ""
                self._auth_name = ""
                self._auth_fingerprint = "signed_out"
                if self.port is not None:
                    self._reset_ls_connection()
                    llm_refiner.terminate_spawned_language_server()
                    llm_refiner._clear_server_caches()
                if was_logged_in:
                    db.clear_user_profile()
                    self.update_tray_tooltip("AntigravityFlow (Sign in to Antigravity required)")
                return False

        # Modern Antigravity Desktop Hub / Unified Login LS is authoritative; legacy state.vscdb rows must not drop it
        if is_hub_live or is_unified_live:
            if local_fp:
                self._local_vscdb_fp = local_fp
            return True

        # Non-Hub / legacy standalone connection: verify live server before killing on stale state.vscdb mismatch
        prev_local_fp = getattr(self, "_local_vscdb_fp", "") or self._auth_fingerprint
        if (local_fp and prev_local_fp and local_fp != prev_local_fp) or (
            local_email and self._auth_email and local_email.lower() != self._auth_email.lower()
        ):
            if self.port and self.csrf_token:
                live_check = llm_refiner._probe_live_auth_on_server(self.port, self.csrf_token, timeout=0.85)
                if live_check.get("authenticated") and (live_check.get("email") or live_check.get("name")):
                    if live_check.get("unified") or live_check.get("supports_unified_login"):
                        self._connected_is_unified = True
                    self._auth_email = live_check.get("email") or self._auth_email
                    self._auth_name = live_check.get("name") or self._auth_name
                    self._auth_logged_out = False
                    if local_fp:
                        self._local_vscdb_fp = local_fp
                    return True
            self._reset_ls_connection()
            llm_refiner.terminate_spawned_language_server()
            llm_refiner._clear_server_caches()
            if self._auth_email and local_email and self._auth_email.lower() != local_email.lower():
                db.clear_user_profile()

        if local_email:
            self._auth_email = local_email
            self._auth_name = local_name
            self._auth_logged_out = False
        if local_fp:
            self._auth_fingerprint = local_fp
            self._local_vscdb_fp = local_fp
        return True

    def is_server_alive(self):
        """Checks if current connection matches current Antigravity account/auth and prefers live Hub."""
        llm_mod = _ensure_symbol("llm_refiner")
        local_auth = llm_mod.get_antigravity_local_auth_state()
        if not self.reconcile_auth_state(local_auth):
            return False
        if not self.port or not self.csrf_token:
            return False
        # Upgrade detached standalone connection to an actually reachable Desktop/IDE Hub periodically (throttled)
        if not self._connected_is_hub:
            now_mono = time.monotonic()
            if (now_mono - getattr(self, "_last_hub_scan_ts", 0.0)) >= 12.0:
                self._last_hub_scan_ts = now_mono
                for hub in llm_refiner._find_running_hub_servers():
                    if hub.get("is_host_bridge") and hub["port"] != self.port:
                        if hub.get("scheme"):
                            llm_refiner.set_server_scheme(hub["port"], hub["scheme"])
                        if llm_refiner._probe_https_port(hub["port"], hub["csrf_token"], timeout=0.45):
                            return False
        ok_us, _gs_us, us_data = llm_refiner._post_grpc_json(
            self.port,
            self.csrf_token,
            "GetUserStatus",
            {},
            timeout=1.2,
            scheme=getattr(self, "scheme", None),
        )
        if not ok_us:
            return False
        user_status = (us_data.get("userStatus") or {}) if isinstance(us_data, dict) else {}
        live_email = str(user_status.get("email") or "").strip()
        live_name = str(user_status.get("name") or "").strip()
        if not (live_email or live_name):
            return False
        if self._auth_email and live_email and live_email.lower() != self._auth_email.lower():
            return False
        return True

    def ensure_connected(self, auto_start=True):
        """Ensures active authenticated connection to language_server.exe for the current Antigravity user."""
        llm_mod = _ensure_symbol("llm_refiner")
        if self.is_server_alive() and self._auth_authenticated:
            self._last_alive_check_ts = time.monotonic()
            return True

        local_auth = llm_mod.get_antigravity_local_auth_state()
        if not self.reconcile_auth_state(local_auth):
            return False

        discover_retries = 2 if (local_auth.get("vscdb_present") and local_auth.get("signed_in") is True) else 1
        port, token, meta = None, None, {}
        for disc_attempt in range(discover_retries):
            port, token, meta = discover_antigravity_server_with_meta(raise_on_error=False, auto_start=auto_start)
            if port and token:
                break
            if disc_attempt + 1 < discover_retries:
                time.sleep(0.25)

        if port and token:
            scheme = (meta or {}).get("scheme") or llm_mod.get_server_scheme(port)
            llm_mod.set_server_scheme(port, scheme)
            live_auth = (meta or {}).get("live_auth") or llm_refiner._probe_live_auth_on_server(port, token, timeout=1.5, scheme=scheme)
            if live_auth.get("csrf_rejected"):
                llm_refiner._clear_server_caches()
                self._reset_ls_connection()
                self._auth_authenticated = False
                self._consecutive_signed_out = 0
                return False
            if live_auth.get("reachable") and not live_auth.get("authenticated"):
                # Always confirm once before trusting either a transient timeout OR a single explicit signed-out blip
                time.sleep(0.35)
                live_auth = llm_refiner._probe_live_auth_on_server(port, token, timeout=1.8, scheme=scheme)
                if not live_auth.get("authenticated"):
                    if live_auth.get("csrf_rejected") or not live_auth.get("explicit_signed_out"):
                        if live_auth.get("csrf_rejected"):
                            llm_refiner._clear_server_caches()
                        self._reset_ls_connection()
                        self._auth_authenticated = False
                        self._consecutive_signed_out = 0
                        return False
                    # Both consecutive live, CSRF-authenticated probes explicitly confirmed signed out
                    self._reset_ls_connection()
                    self._consecutive_signed_out = 2
                    self._auth_logged_out = True
                    self._auth_authenticated = False
                    self._auth_email = ""
                    self._auth_name = ""
                    db.clear_user_profile()
                    self.update_tray_tooltip("AntigravityFlow (Sign in to Antigravity required)")
                    return False

            prev_email = self._auth_email
            new_email = (live_auth.get("email") or local_auth.get("email") or "").strip()
            new_name = (live_auth.get("name") or local_auth.get("name") or "").strip()
            is_hub = bool((meta or {}).get("is_hub", False))
            is_unified = bool(live_auth.get("unified") or live_auth.get("supports_unified_login"))

            self.port = port
            self.scheme = scheme
            self.csrf_token = token
            self._connected_is_hub = is_hub
            self._connected_is_unified = is_unified
            self._consecutive_signed_out = 0
            self._auth_authenticated = True
            self._auth_logged_out = False
            self._auth_email = new_email
            self._auth_name = new_name
            self._auth_fingerprint = local_auth.get("fingerprint") or self._auth_fingerprint
            self._local_vscdb_fp = local_auth.get("fingerprint") or getattr(self, "_local_vscdb_fp", "")
            self._last_alive_check_ts = time.monotonic()

            self.headers = {
                "content-type": "application/grpc-web+json",
                "x-codeium-csrf-token": self.csrf_token,
                "x-grpc-web": "1"
            }
            self.base_url = llm_mod.get_server_base_url(self.port, self.scheme)
            print(f"[Daemon] [+] Connected to Antigravity Language Server on {self.scheme}://127.0.0.1:{self.port} (hub={is_hub}, unified={is_unified}, account={new_email or 'active'})")
            self.update_tray_tooltip(f"AntigravityFlow (Ready • Dictate: {self.ptt_hotkey.upper()}, AI: {self.ai_ptt_hotkey.upper()})")

            if new_email and prev_email and new_email.lower() != prev_email.lower():
                def _refresh_new_account():
                    try:
                        import quota_service, assistant_service
                        quota_service.get_quota_summary()
                        assistant_service.get_available_models_catalog()
                    except Exception:
                        pass
                threading.Thread(target=_refresh_new_account, daemon=True).start()
            return True
        else:
            self._reset_ls_connection()
            self._auth_authenticated = False
            ag_info = get_antigravity_status()
            if self._auth_logged_out:
                self.update_tray_tooltip("AntigravityFlow (Sign in to Antigravity required)")
            elif ag_info.get("installed"):
                self.update_tray_tooltip("AntigravityFlow (Waiting for Antigravity IDE...)")
            else:
                self.update_tray_tooltip("AntigravityFlow (Antigravity Required — antigravity.google/download)")
            return False

    def _get_vscdb_watch_sig(self):
        appdata = os.environ.get("APPDATA", "")
        return _ensure_symbol("llm_refiner")._vscdb_stat_sig([
            os.path.join(appdata, "Antigravity", "User", "globalStorage", "state.vscdb"),
            os.path.join(appdata, "Antigravity IDE", "User", "globalStorage", "state.vscdb"),
        ])

    def _connection_watcher(self):
        """Event-triggered background watcher (~300ms stat check) for instant IDE launch/login/logout detection."""
        _HEAVY_PRELOAD_DONE.wait(timeout=3.5)
        llm_mod = _ensure_symbol("llm_refiner")
        last_rpc_check_ts = 0.0
        while not self._shutting_down:
            time.sleep(0.30)
            if self.is_recording or self._shutting_down:
                continue
            try:
                cur_vscdb_sig = self._get_vscdb_watch_sig()
                cur_hub_sig = llm_mod._get_hub_daemon_stat_sig()
                auth_changed = (cur_vscdb_sig != self._last_vscdb_stat_sig)
                hub_changed = (cur_hub_sig != self._last_hub_stat_sig)
                self._last_vscdb_stat_sig = cur_vscdb_sig
                self._last_hub_stat_sig = cur_hub_sig

                now_ts = time.monotonic()
                due_heartbeat = (now_ts - last_rpc_check_ts) >= 2.5
                if not (auth_changed or hub_changed or due_heartbeat):
                    continue

                last_rpc_check_ts = now_ts
                if not self.port or not self.is_server_alive():
                    self.ensure_connected(auto_start=False)
                else:
                    self._last_alive_check_ts = now_ts
            except Exception:
                pass

    def _cascade_poller(self):
        _HEAVY_PRELOAD_DONE.wait(timeout=4.5)
        while not self._shutting_down:
            if not self.is_recording and self.enable_context_cascade and self.port and self.csrf_token:
                try:
                    cid = _ensure_symbol("get_active_cascade_id")(self.port, self.csrf_token)
                    if cid:
                        self.cached_cascade_id = cid
                except Exception:
                    pass
            time.sleep(4.0)

    def _config_file_watcher(self):
        config_path = db.CONFIG_PATH
        while True:
            try:
                if os.path.exists(config_path):
                    st = os.stat(config_path)
                    sig = (st.st_mtime_ns, st.st_size)
                    if self._last_config_mtime and sig != self._last_config_mtime:
                        print("[Daemon] Configuration updated in background; reloading settings...")
                        self.reload_config()
                    self._last_config_mtime = sig
            except Exception:
                pass
            time.sleep(4.0)

    def start_session(self, mode="toggle", session_type="dictate"):
        if (session_type or "dictate") != "ai" and self.is_livetalk_active():
            try:
                self.hotkey_mgr.sync_session_state(False)
            except Exception:
                pass
            return
        self.stop_mic_test()
        ensure_heavy_modules()
        with self.session_lock:
            if self.is_recording:
                return

            # Fast pre-flight readiness check (<0.3ms stat when recently verified live & same auth signature)
            now_mono = time.monotonic()
            vscdb_sig = self._get_vscdb_watch_sig()
            fast_ready = (
                bool(self.port and self.csrf_token and self.base_url and self.headers and self._auth_authenticated and not self._auth_logged_out)
                and (vscdb_sig == self._last_vscdb_stat_sig or self._last_vscdb_stat_sig is None)
                and (now_mono - self._last_alive_check_ts) < 3.0
            )
            self._last_vscdb_stat_sig = vscdb_sig

            offline_capture = False
            byok_stt_capture = False
            if str(self.cfg.get("stt_provider") or "antigravity").strip().lower() == "gemini_byok":
                try:
                    import gemini_byok_service
                    if gemini_byok_service.has_api_key():
                        byok_stt_capture = True
                        offline_capture = True
                        print(f"[Daemon] Using BYOK Gemini STT ({self.cfg.get('byok_stt_model') or 'gemini-transcribe-live-1'}) for dictation.")
                except Exception:
                    byok_stt_capture = False
            self._session_byok_stt = byok_stt_capture

            if not offline_capture and not fast_ready and not self.ensure_connected(auto_start=True):
                ag_info = get_antigravity_status(refresh=True)
                is_installed = bool(ag_info.get("installed"))
                is_logged_out = bool(self._auth_logged_out)
                if is_installed and not is_logged_out and self.cfg.get("enable_offline_fallback", True):
                    import offline_fallback
                    if offline_fallback.get_offline_capabilities().get("offline_asr_available"):
                        offline_capture = True
                        print("[Daemon] Antigravity Server offline; capturing audio for offline ASR fallback.")
                if not offline_capture:
                    if not is_installed:
                        print(f"[Daemon] Cannot start dictation: Google Antigravity is not installed ({llm_refiner.ANTIGRAVITY_DOWNLOAD_URL}).")
                    elif is_logged_out:
                        print("[Daemon] Cannot start dictation: User is signed out of Google Antigravity.")
                    else:
                        print("[Daemon] Cannot start dictation: Language server is not running.")
                    self.hotkey_mgr.sync_session_state(False)
                    play_sound("error", self.enable_sound)
                    if not is_installed:
                        now_ts = time.monotonic()
                        if (now_ts - float(getattr(self, "_last_antigravity_notify_ts", 0.0))) > 20.0:
                            self._last_antigravity_notify_ts = now_ts
                            sent_ui = _post_ui_bridge({
                                "action": "show-notification",
                                "title": "Antigravity Required",
                                "body": f"Google Antigravity is required for AntigravityFlow to work. Click to download.",
                                "onClickAction": "open-download",
                            }, timeout=0.45)
                            if not sent_ui and self.tray_icon and getattr(self.tray_icon, "HAS_NOTIFICATION", False):
                                try:
                                    self.tray_icon.notify(
                                        f"Google Antigravity is required for AntigravityFlow to work.\nDownload at: {llm_refiner.ANTIGRAVITY_DOWNLOAD_URL}",
                                        "Antigravity Required"
                                    )
                                except Exception:
                                    pass
                        if self.pill:
                            self.pill.show_toast("Antigravity Required", variant="warning", duration_ms=2600)
                    elif is_logged_out:
                        now_ts = time.monotonic()
                        if (now_ts - float(getattr(self, "_last_antigravity_notify_ts", 0.0))) > 20.0:
                            self._last_antigravity_notify_ts = now_ts
                            sent_ui = _post_ui_bridge({
                                "action": "show-notification",
                                "title": "Antigravity Sign-In Required",
                                "body": "You are signed out of Google Antigravity. Click here to sign in from AntigravityFlow.",
                                "onClickAction": "start-login",
                            }, timeout=0.45)
                            if not sent_ui and self.tray_icon and getattr(self.tray_icon, "HAS_NOTIFICATION", False):
                                try:
                                    self.tray_icon.notify(
                                        "You are signed out of Google Antigravity. Open Antigravity and sign in to use dictation and AI models.",
                                        "Antigravity Sign-In Required"
                                    )
                                except Exception:
                                    pass
                        if self.pill:
                            self.pill.show_toast("Sign in to Antigravity", variant="warning", duration_ms=2800)
                    elif self.pill:
                        self.pill.show_toast("Reconnecting...", variant="warning", duration_ms=2000)
                    return

            # Guard against race where user released PTT shortcut before server connection finished
            if mode in ("ptt", "ai_ptt") and not self.hotkey_mgr.is_recording:
                if self.pill:
                    self.pill.hide()
                return

            self.active_session_type = session_type
            self.start_time = time.time()
            self.stop_requested.clear()
            self.session_ready_event.clear()
            self.sender_done_event.clear()
            self.stream_done_event.clear()
            self.session_id = None
            self.session_seq = 0
            self.accumulator.reset()
            self.session_pcm_bytes = bytearray()
            self.dsp.reset()
            self._voice_level_norm = 0.0
            self._voice_bands_norm = [0.0] * 7
            self._last_live_text_sent = ""
            self._last_live_text_ts = 0.0
            self._session_last_voiced_sec = 0.0
            self._session_last_asr_sec = 0.0
            self._session_stream_had_gap = False
            self._session_port = int(self.port or 0) if not offline_capture else 0
            self._session_scheme = str(getattr(self, "scheme", "https") or "https") if not offline_capture else "https"
            self._session_csrf = str(self.csrf_token or "") if not offline_capture else ""
            self._session_headers = dict(self.headers or {}) if not offline_capture else {}
            self._session_base_url = str(self.base_url or "") if not offline_capture else ""
            if not offline_capture and self._session_port and not self._session_base_url:
                self._session_base_url = _ensure_symbol("llm_refiner").get_server_base_url(self._session_port, self._session_scheme)
            if not offline_capture and self._session_csrf and not self._session_headers:
                self._session_headers = {
                    "content-type": "application/grpc-web+json",
                    "x-codeium-csrf-token": self._session_csrf,
                    "x-grpc-web": "1",
                }
            if not offline_capture and (not self._session_port or not self._session_csrf or not self._session_base_url):
                offline_capture = True

            # Sub-millisecond Win32 foreground lookup so microphone opens immediately before slow COM UIA!
            fast_app, fast_title = system_context.get_fast_foreground_app_info()
            self.active_app_at_start = fast_app
            self.active_window_title = fast_title
            self.active_system_ctx = {
                "app_name": fast_app,
                "window_title": fast_title,
                "cursor_pos": (0, 0),
                "cursor_element": "",
                "focused_element": "",
                "field_content": "",
                "is_editable": False,
            }

            # Clear stale queue before opening microphone
            while not self.audio_queue.empty():
                try:
                    self.audio_queue.get_nowait()
                except queue.Empty:
                    break

            def audio_callback(indata, frames, time_info, status):
                if self.is_recording:
                    if indata.ndim > 1 and indata.shape[1] >= 2:
                        mono = (indata[:, 0] + indata[:, 1]) / 2.0
                    elif indata.ndim > 1:
                        mono = indata[:, 0]
                    else:
                        mono = indata
                    level, bands = self._compute_voice_bands(mono, self.active_input_rate, noise_floor=self.mic_noise_floor)
                    self._voice_level_norm = level
                    self._voice_bands_norm = bands
                    if level > 0.0:
                        self._session_last_voiced_sec = max(self._session_last_voiced_sec, time.time() - self.start_time)
                    if self.pill:
                        self.pill.set_audio_levels(level, bands)
                    now_m = time.monotonic()
                    if (now_m - self._last_voice_emit_ts) >= 0.04:
                        self._last_voice_emit_ts = now_m
                        self._broadcast_voice_event({
                            "type": "voice",
                            "recording": True,
                            "session_type": self.active_session_type,
                            "level": round(level, 4),
                            "bands": [round(x, 4) for x in bands],
                        })
                    pcm_bytes = self.dsp.process(mono, input_rate=self.active_input_rate)
                    if pcm_bytes:
                        self.session_pcm_bytes.extend(pcm_bytes)
                        byok_s = self._byok_stt_stream
                        if byok_s is not None:
                            byok_s.push_pcm(pcm_bytes)
                        else:
                            self.audio_queue.put(pcm_bytes)

            # 1. Open Microphone IMMEDIATELY (~12ms on cached spec, zero COM/UIA blocking!)
            try:
                if getattr(self, "_byok_livetalk", None) is not None and getattr(self._byok_livetalk, "active", False):
                    self.stop_byok_livetalk()
                if getattr(self, "_livetalk_mgr", None) and self._livetalk_mgr.active:
                    self._livetalk_mgr.stop()
            except Exception:
                pass
            self.is_recording = True
            self.input_stream = None
            open_res = self._open_input_stream_with_fallback(
                audio_callback,
                desired_mic=self.mic_device,
                use_cache=True,
                allow_default_fallback=True,
            )
            self.input_stream = open_res.get("stream")
            if self.stop_requested.is_set():
                if self.input_stream is not None:
                    try:
                        self.input_stream.stop()
                        self.input_stream.close()
                    except Exception:
                        pass
                    self.input_stream = None
                self.is_recording = False
                self.hotkey_mgr.sync_session_state(False)
                if self.pill:
                    self.pill.hide()
                return
            if self.input_stream is not None:
                self.active_input_rate = int(open_res.get("sr") or self.input_rate)
                self.active_channels = int(open_res.get("ch") or self.channels)
            else:
                last_mic_err = open_res.get("error")
                friendly_err, _perm = _build_mic_open_error_message(last_mic_err)
                print(f"[Daemon] Failed to open microphone: {friendly_err} (raw={last_mic_err})")
                self.is_recording = False
                self.stop_requested.set()
                self.hotkey_mgr.sync_session_state(False)
                play_sound("error", self.enable_sound)
                if self.pill:
                    self.pill.set_state("idle")
                    self.pill.hide()
                return

            # 2. Show indicator & feedback immediately while streaming & COM UIA run concurrently
            play_sound("start", self.enable_sound)
            if getattr(self, "auto_mute_media_on_dictate", True) and audio_focus is not None:
                threading.Thread(target=lambda: audio_focus.get_controller().acquire(), daemon=True).start()

            if session_type == "ai":
                self.update_tray_tooltip(f"AntigravityFlow: AI Assistant ({mode.upper()})...")
                self._broadcast_voice_event({"type": "voice", "recording": True, "session_type": "ai", "mode": mode, "level": 0.0, "bands": [0.0] * 7})
                threading.Thread(target=notify_assistant_bridge, args=("voice-state", "", "recording"), daemon=True).start()
                if self.pill:
                    self.pill.hide()
            else:
                self.update_tray_tooltip(f"AntigravityFlow: Recording ({mode.upper()})...")
                self._broadcast_voice_event({"type": "voice", "recording": True, "session_type": "dictate", "mode": mode, "level": 0.0, "bands": [0.0] * 7})
                if self.pill:
                    self.pill.set_session_type("dictate")
                    self.pill.set_mode(mode)
                    self.pill.set_state("recording")
                    self.pill.show()

            # Non-blocking background UIA context capture (finishes while user speaks)
            self._ctx_ready_event.clear()
            def _bg_context_capture():
                try:
                    if self.enable_deep_context:
                        full_ctx = system_context.get_active_system_context(
                            include_window=self.ctx_include_window,
                            include_cursor=self.ctx_include_cursor,
                            include_focused=self.ctx_include_focused_control,
                            include_field=self.ctx_include_field_content,
                            max_field_words=self.ctx_max_field_words,
                            timeout_ms=160.0,
                        )
                    else:
                        full_ctx = system_context.get_active_system_context(
                            include_window=True,
                            include_cursor=False,
                            include_focused=False,
                            include_field=False,
                            max_field_words=0,
                            timeout_ms=60.0,
                        )
                    self.active_system_ctx = full_ctx
                    if full_ctx.get("app_name"):
                        self.active_app_at_start = full_ctx["app_name"]
                    if full_ctx.get("window_title"):
                        self.active_window_title = full_ctx["window_title"]
                except Exception:
                    pass
                finally:
                    self._ctx_ready_event.set()
            threading.Thread(target=_bg_context_capture, daemon=True, name="SessionUIA").start()

            # Instant pre_ctx built from fast Win32 lookup (avoids duplicate HWND+psutil calls)
            cascade_id = self.cached_cascade_id if self.enable_context_cascade else ""
            if any(ign in fast_title.lower() for ign in ("antigravityflow", "task switching", "cortana", "search")):
                pre_ctx = ""
            else:
                clean_title = fast_title.split(" - Visual Studio Code")[0].split(" - Google Chrome")[0].strip()
                parts = [p for p in (fast_app if fast_app != "Desktop" else "", clean_title) if p]
                pre_ctx = " | ".join(parts)[:120]

            sess_port = int(getattr(self, "_session_port", 0) or 0)
            sess_scheme = str(getattr(self, "_session_scheme", "") or _ensure_symbol("llm_refiner").get_server_scheme(sess_port))
            sess_csrf = str(getattr(self, "_session_csrf", "") or "")
            sess_headers = dict(getattr(self, "_session_headers", None) or {})
            sess_base_url = str(getattr(self, "_session_base_url", "") or "")

            def _emit_live_text(live_txt: str, force: bool = False):
                if self.active_session_type != "ai" and getattr(self, "dictation_hindi_mode", "hinglish") == "hinglish":
                    fmt_mod = _ensure_symbol("formatter")
                    if fmt_mod.contains_devanagari(live_txt):
                        live_txt = fmt_mod.transliterate_devanagari_to_hinglish(live_txt)
                now_lt = time.monotonic()
                if live_txt != self._last_live_text_sent and (force or (now_lt - self._last_live_text_ts) >= 0.08):
                    self._last_live_text_sent = live_txt
                    self._last_live_text_ts = now_lt
                    if self.pill and self.active_session_type != "ai":
                        self.pill.set_live_text(live_txt)
                    self._broadcast_voice_event({
                        "type": "voice",
                        "recording": True,
                        "session_type": self.active_session_type,
                        "level": round(self._voice_level_norm, 4),
                        "bands": [round(x, 4) for x in self._voice_bands_norm],
                        "partial_text": live_txt,
                    })

            # Connect live StreamAudioTranscription with seamless auto-renewal across speech pauses
            def connect_and_listen():
                try:
                    if not sess_base_url or not sess_port:
                        self._session_stream_had_gap = True
                        return
                    while not self.stop_requested.is_set():
                        with self._stream_state_lock:
                            self.session_id = None
                            self.session_seq = 0
                        self.session_ready_event.clear()

                        resp_obj = None
                        clean_stream_end = False
                        try:
                            current_context = self.accumulator.get_full_text() or pre_ctx or ""
                            init_json = json.dumps({
                                "mimeType": "audio/pcm;rate=16000",
                                "preCursorText": current_context,
                                "postCursorText": "",
                                "cascadeId": cascade_id or "",
                                "continuous": True,
                                "silenceDurationMs": 10000,
                            }).encode("utf-8")

                            stream_req = urllib.request.Request(
                                f"{sess_base_url}/StreamAudioTranscription",
                                data=make_grpc_web_frame(init_json),
                                headers=sess_headers,
                                method="POST"
                            )
                            if sess_base_url.startswith("https://"):
                                resp_obj = urllib.request.urlopen(stream_req, context=ctx, timeout=25.0)
                            else:
                                resp_obj = urllib.request.urlopen(stream_req, timeout=25.0)
                            self.stream_response = resp_obj
                            for msg in parse_grpc_web_stream(resp_obj):
                                if isinstance(msg, dict):
                                    if "ready" in msg:
                                        with self._stream_state_lock:
                                            self.session_id = (msg.get("ready") or {}).get("sessionId")
                                            self.session_seq = 0
                                        self.session_ready_event.set()
                                    elif "transcription" in msg:
                                        self._session_last_asr_sec = max(
                                            self._session_last_asr_sec,
                                            time.time() - self.start_time,
                                        )
                                        self.accumulator.process_message(msg)
                                        _emit_live_text(self.accumulator.get_full_text(), force=False)
                                    elif "complete" in msg or "goAway" in msg:
                                        clean_stream_end = True
                                        with self._stream_state_lock:
                                            self.session_id = None
                                        if not self.stop_requested.is_set():
                                            self.session_ready_event.clear()
                                        self.accumulator.finalize_current()
                                        _emit_live_text(self.accumulator.get_full_text(), force=True)
                                        break
                            if not clean_stream_end and not self.stop_requested.is_set():
                                self._session_stream_had_gap = True
                        except Exception as stream_err:
                            self.accumulator.finalize_current()
                            if not self.stop_requested.is_set():
                                self._session_stream_had_gap = True
                                time.sleep(0.06)
                        finally:
                            if not clean_stream_end:
                                with self._stream_state_lock:
                                    self.session_id = None
                                self.accumulator.finalize_current()
                            if resp_obj is not None:
                                try:
                                    resp_obj.close()
                                except Exception:
                                    pass
                                if self.stream_response is resp_obj:
                                    self.stream_response = None
                finally:
                    self.session_ready_event.set()
                    self.stream_done_event.set()

            if byok_stt_capture:
                self.session_ready_event.set()
                self.stream_done_event.set()
                self.sender_done_event.set()
                try:
                    import gemini_byok_service
                    def _on_byok_partial(live_txt: str, is_final: bool = False):
                        if self.stop_requested.is_set() and not is_final:
                            return
                        if live_txt:
                            self._session_last_asr_sec = max(
                                self._session_last_asr_sec,
                                time.time() - self.start_time,
                            )
                            _emit_live_text(live_txt, force=bool(is_final))

                    old_bs = self._byok_stt_stream
                    if old_bs is not None:
                        old_bs.cancel()
                    byok_stream = gemini_byok_service.GeminiByokLiveTranscribeStream(
                        on_partial=_on_byok_partial,
                        model=str(self.cfg.get("byok_stt_model") or "gemini-transcribe-live-1"),
                        smart_mode=bool(self.cfg.get("byok_stt_smart_mode", True)),
                    )
                    if byok_stream.start():
                        self._byok_stt_stream = byok_stream
                except Exception as bs_err:
                    print(f"[Daemon] BYOK live STT stream init failed ({bs_err}); will transcribe on stop.")
                    self._byok_stt_stream = None
            elif offline_capture:
                self.session_ready_event.set()
                self.stream_done_event.set()
                self.sender_done_event.set()
            else:
                threading.Thread(target=connect_and_listen, daemon=True, name="StreamListen").start()

            # Worker that streams audio chunks with persistent pooled TLS & queue coalescing
            def sender_worker():
                if offline_capture or not sess_port:
                    self.sender_done_event.set()
                    return
                chunk_path = "/exa.language_server_pb.LanguageServerService/SendAudioChunk"
                chunk_headers = dict(sess_headers)
                chunk_headers["Connection"] = "keep-alive"
                stop_after_batch = False

                with self._sender_conn_lock:
                    conn = self._sender_tls_conn
                    self._sender_tls_conn = None
                if conn is None:
                    conn = llm_refiner.open_local_connection(sess_port, timeout=4.0, scheme=sess_scheme)

                try:
                    while True:
                        if not self.session_ready_event.is_set():
                            if not self.session_ready_event.wait(timeout=2.0) or not self.session_id:
                                if not self.is_recording and self.audio_queue.empty():
                                    break
                                continue

                        try:
                            raw_chunk = self.audio_queue.get(timeout=0.04)
                        except queue.Empty:
                            if not self.is_recording and self.audio_queue.empty():
                                break
                            continue

                        if raw_chunk is None:
                            break

                        # Coalesce any buffered chunks waiting in the queue (up to 32KB) to minimize HTTP roundtrips
                        buf = bytearray(raw_chunk)
                        while len(buf) < 32768:
                            try:
                                nxt = self.audio_queue.get_nowait()
                            except queue.Empty:
                                break
                            if nxt is None:
                                stop_after_batch = True
                                break
                            buf.extend(nxt)

                        with self._stream_state_lock:
                            current_session = self.session_id
                            if current_session:
                                seq = self.session_seq
                                self.session_seq += 1
                            else:
                                seq = 0

                        if not current_session:
                            # Wait briefly in case stream is mid-rollover after complete/goAway before dropping
                            if self.is_recording and not self.stop_requested.is_set():
                                self.session_ready_event.wait(timeout=0.6)
                                with self._stream_state_lock:
                                    current_session = self.session_id
                                    if current_session:
                                        seq = self.session_seq
                                        self.session_seq += 1
                            if not current_session:
                                if self.is_recording and not self.stop_requested.is_set():
                                    self._session_stream_had_gap = True
                                if stop_after_batch:
                                    break
                                continue

                        body_dict = {
                            "sessionId": current_session,
                            "data": base64.b64encode(bytes(buf)).decode("ascii")
                        }
                        if seq > 0:
                            body_dict["sequenceNumber"] = seq

                        chunk_bytes = make_grpc_web_frame(json.dumps(body_dict).encode("utf-8"))
                        try:
                            if conn is None:
                                conn = llm_refiner.open_local_connection(sess_port, timeout=4.0, scheme=sess_scheme)
                            conn.request("POST", chunk_path, body=chunk_bytes, headers=chunk_headers)
                            res = conn.getresponse()
                            raw_chunk_resp = res.read()
                            gs = res.getheader("grpc-status")
                            if gs in (None, ""):
                                _, t_gs, _ = llm_refiner._parse_grpc_web_unary_body(raw_chunk_resp)
                                if t_gs not in (None, ""):
                                    gs = t_gs
                            if gs not in (None, "0", ""):
                                self._session_stream_had_gap = True
                        except Exception:
                            try:
                                if conn is not None:
                                    conn.close()
                                conn = llm_refiner.open_local_connection(sess_port, timeout=4.0, scheme=sess_scheme)
                                conn.request("POST", chunk_path, body=chunk_bytes, headers=chunk_headers)
                                res = conn.getresponse()
                                raw_chunk_resp = res.read()
                                gs = res.getheader("grpc-status")
                                if gs in (None, ""):
                                    _, t_gs, _ = llm_refiner._parse_grpc_web_unary_body(raw_chunk_resp)
                                    if t_gs not in (None, ""):
                                        gs = t_gs
                                if gs not in (None, "0", ""):
                                    self._session_stream_had_gap = True
                            except Exception:
                                self._session_stream_had_gap = True
                                try:
                                    if conn is not None:
                                        conn.close()
                                except Exception:
                                    pass
                                conn = None
                        if stop_after_batch:
                            break
                finally:
                    # Keep clean socket pooled for instant next session unless shutting down/disconnected
                    if conn is not None and self.port == sess_port and not self._shutting_down:
                        with self._sender_conn_lock:
                            old_c = self._sender_tls_conn
                            self._sender_tls_conn = conn
                        if old_c is not None and old_c is not conn:
                            try:
                                old_c.close()
                            except Exception:
                                pass
                    elif conn is not None:
                        try:
                            conn.close()
                        except Exception:
                            pass
                    self.sender_done_event.set()

            threading.Thread(target=sender_worker, daemon=True).start()

    def stop_session(self, mode=None, session_type=None):
        with self.session_lock:
            if not self.is_recording:
                return

            if session_type:
                self.active_session_type = session_type

            # 1. Immediately switch pill visual cue to rotating processing animation!
            if self.pill and self.active_session_type != "ai":
                self.pill.set_state("processing")
            self._broadcast_voice_event({"type": "voice", "recording": False, "session_type": self.active_session_type, "level": 0.0, "bands": [0.0] * 7})

            play_sound("stop", self.enable_sound)
            if self.active_session_type == "ai":
                threading.Thread(target=notify_assistant_bridge, args=("voice-state", "", "idle"), daemon=True).start()

            try:
                # 2. Configurable trailing capture window (default 250ms) so final syllables aren't clipped
                trailing_sec = max(0.10, min(1.0, float(getattr(self, "stop_trailing_ms", 250)) / 1000.0))
                time.sleep(trailing_sec)

                # 3. Stop microphone immediately (100% Privacy - Mic is OFF)
                self.stop_requested.set()
                self.is_recording = False
                if self.input_stream:
                    try:
                        self.input_stream.stop()
                        self.input_stream.close()
                    except Exception:
                        pass
                    self.input_stream = None

                af_mod = _ensure_symbol("audio_focus")
                if af_mod is not None:
                    try:
                        af_mod.get_controller().restore()
                    except Exception as e:
                        print(f"[Daemon] Audio focus restore error: {e}")

                # 4. Inject 1 consolidated 160ms trailing silence frame (5120 bytes -> 1 RPC instead of 4)
                self.audio_queue.put(b'\x00' * 5120)

                # 5. Sentinel in queue to let sender_worker finish
                self.audio_queue.put(None)

                has_any_voice = bool(
                    float(getattr(self, "_session_last_voiced_sec", 0.0) or 0.0) > 0.0
                    or float(getattr(self, "_session_last_asr_sec", 0.0) or 0.0) > 0.0
                )

                # Wait briefly for sender_worker & stream only when speech/ASR actually occurred
                if has_any_voice:
                    self._ctx_ready_event.wait(timeout=0.15)
                    self.sender_done_event.wait(timeout=1.2)
                else:
                    self.sender_done_event.wait(timeout=0.2)

                # 7. Dispatch /EndAudioSession over pooled TLS keep-alive
                end_port = int(getattr(self, "_session_port", 0) or self.port or 0)
                end_csrf = str(getattr(self, "_session_csrf", "") or self.csrf_token or "")
                with self._stream_state_lock:
                    active_sid = self.session_id
                if has_any_voice:
                    if active_sid and end_port and end_csrf:
                        try:
                            llm_refiner._post_grpc_json(
                                end_port,
                                end_csrf,
                                "EndAudioSession",
                                {"sessionId": active_sid},
                                timeout=2.0,
                            )
                        except Exception as e:
                            print(f"[Daemon] EndAudioSession error: {e}")

                    # 8. Wait for Google stream to complete (~150-200ms); never block lifecycle on BufferedReader.close()
                    if not self.stream_done_event.wait(timeout=2.0):
                        stale_resp = self.stream_response
                        self.stream_response = None
                        if stale_resp is not None:
                            self._abort_stream_async(active_sid=None, active_resp=stale_resp)
                else:
                    stale_resp = self.stream_response
                    self.stream_response = None
                    if active_sid or stale_resp is not None:
                        self._abort_stream_async(active_sid, stale_resp, end_port, end_csrf)

                self.update_tray_tooltip("AntigravityFlow: Transcribing..." if has_any_voice else "AntigravityFlow: Idle")

                duration = max(0.3, time.time() - self.start_time)
                recorded_pcm = bytes(self.session_pcm_bytes)
                category = db.categorize_app(self.active_app_at_start, getattr(self, "active_window_title", ""))
                self.accumulator.finalize_current()
                raw_text = self.accumulator.get_full_text().strip()
                raw_words = len(raw_text.split()) if raw_text else 0

                # 8b. Optional BYOK Gemini Live STT (real-time streaming stream.finish() with batch WS fallback)
                byok_stt_succeeded = False
                active_byok_stream = self._byok_stt_stream
                self._byok_stt_stream = None
                if getattr(self, "_session_byok_stt", False) and has_any_voice and recorded_pcm:
                    try:
                        import gemini_byok_service
                        byok_res = None
                        if active_byok_stream is not None:
                            byok_res = active_byok_stream.finish(timeout=5.0)
                            if not byok_res.get("success") or not str(byok_res.get("text") or "").strip():
                                print(f"[Daemon] BYOK live stream incomplete ({byok_res.get('error') or 'empty'}); retrying via WS.")
                                byok_res = None
                        if byok_res is None:
                            byok_res = gemini_byok_service.transcribe_pcm_live(
                                recorded_pcm,
                                sample_rate=16000,
                                model=str(self.cfg.get("byok_stt_model") or "gemini-transcribe-live-1"),
                                smart_mode=bool(self.cfg.get("byok_stt_smart_mode", True)),
                            )
                        if byok_res.get("success") and str(byok_res.get("text") or "").strip():
                            raw_text = str(byok_res.get("text") or "").strip()
                            raw_words = len(raw_text.split())
                            self._session_stream_had_gap = False
                            byok_stt_succeeded = True
                        elif not byok_res.get("success"):
                            print(f"[Daemon] BYOK STT failed ({byok_res.get('error')}); falling back cleanly.")
                    except Exception as byok_err:
                        print(f"[Daemon] BYOK STT error ({byok_err}); falling back cleanly.")
                elif active_byok_stream is not None:
                    try:
                        active_byok_stream.cancel()
                    except Exception:
                        pass
                self._session_byok_stt = False

                # 9. Intelligent Zero-Loss Fallback & Discrepancy Recovery (only when voice activity occurred):
                last_voiced_sec = float(getattr(self, "_session_last_voiced_sec", 0.0) or 0.0)
                last_asr_sec = float(getattr(self, "_session_last_asr_sec", 0.0) or 0.0)
                stream_had_gap = bool(getattr(self, "_session_stream_had_gap", False))
                needs_recovery = False
                if has_any_voice and not byok_stt_succeeded:
                    if not raw_text and len(recorded_pcm) > 8000:
                        needs_recovery = True
                    elif stream_had_gap and len(recorded_pcm) > 16000:
                        needs_recovery = True
                    elif duration >= 3.0 and len(recorded_pcm) > 96000 and (last_voiced_sec - last_asr_sec) >= 2.2:
                        needs_recovery = True
                    elif duration >= 4.5 and len(recorded_pcm) > 144000:
                        expected_min_words = int(duration * 0.85)
                        if raw_words < expected_min_words:
                            needs_recovery = True

                rec_port = end_port
                rec_csrf = end_csrf
                if needs_recovery and (not rec_port or not rec_csrf):
                    try:
                        rec_port, rec_csrf = llm_refiner.discover_server(raise_on_error=False, auto_start=False)
                    except Exception:
                        rec_port, rec_csrf = None, None

                if needs_recovery and ((rec_port and rec_csrf) or self.cfg.get("enable_offline_fallback", True)):
                    print(f"[Daemon] Activating zero-loss recovery (duration: {duration:.1f}s, streamed words: {raw_words}, gap={stream_had_gap})...")
                    cascade_id = self.cached_cascade_id if self.enable_context_cascade else ""
                    pre_ctx = get_precursor_context()
                    rec_timeout = max(8.0, min(20.0, duration * 0.5 + 5.0))
                    recovered_text = batch_transcriber.transcribe_audio_batch(
                        pcm_data=recorded_pcm,
                        port=rec_port,
                        csrf_token=rec_csrf,
                        cascade_id=cascade_id,
                        pre_cursor_text=pre_ctx,
                        category=category,
                        timeout=rec_timeout
                    )
                    recovered_words = len(recovered_text.split()) if recovered_text else 0
                    if recovered_text and (
                        recovered_words >= raw_words
                        or ((stream_had_gap or (last_voiced_sec - last_asr_sec) >= 2.2) and len(recovered_text) > len(raw_text))
                    ):
                        raw_text = recovered_text

                final_text = raw_text.strip() if raw_text else ""

                if final_text:
                    # 1. Apply Custom Vocabulary, Acronyms & Voice Formatting Directives
                    use_voice_cmds = bool(self.cfg.get("enable_voice_commands", True))
                    final_text = format_transcript(final_text, category, voice_commands=use_voice_cmds)

                    # 2. Speech Macro & Snippet Expansion Engine
                    macro_expanded = db.expand_macro_text(final_text)
                    is_macro_expanded = (macro_expanded != final_text)
                    if is_macro_expanded:
                        print(f"[Daemon] Expanded speech macro: '{final_text}' -> '{macro_expanded[:60]}...'")
                        final_text = macro_expanded

                    is_ai_lane = (self.active_session_type == "ai")

                    # DUAL-LANE INTELLIGENCE:
                    # If session_type is 'ai', route strictly to AntigravityFlow AI Assistant (persisted in AI Chat history only, NOT Flow dictations).
                    if is_ai_lane:
                        print(f"[Daemon] Instantaneous routing to AntigravityFlow AI Assistant: '{final_text}'")
                        threading.Thread(target=notify_assistant_bridge, args=("query", final_text), daemon=True).start()
                    else:
                        # Direct writing / coding / dictation lane: resolve per-app profile, deterministic cleanup, optional AI polish, and paste
                        app_profile = db.resolve_app_profile(
                            self.active_app_at_start,
                            getattr(self, "active_window_title", ""),
                            self.cfg,
                        )
                        use_polish = bool(app_profile.get("enable_ai_polish", self.enable_ai_polish))
                        preset = app_profile.get("ai_preset_mode") or getattr(self, "ai_preset_mode", "flow")
                        saved_flow_presets = self.cfg.get("ai_flow_presets") if isinstance(self.cfg.get("ai_flow_presets"), dict) else {}
                        prompt = saved_flow_presets.get(preset) or (self.ai_system_prompt if preset == "custom" else "")

                        if use_polish:
                            self.update_tray_tooltip("AntigravityFlow: AI Polishing...")

                        try:
                            final_text = llm_refiner.process_dictation_output(
                                final_text,
                                cfg=self.cfg,
                                model=self.ai_model,
                                preset_mode=preset,
                                system_prompt=prompt,
                                app_name=self.active_app_at_start,
                                window_title=getattr(self, "active_window_title", ""),
                                system_ctx=getattr(self, "active_system_ctx", None),
                                category=category,
                                use_polish=use_polish,
                                use_voice_cmds=use_voice_cmds,
                                apply_cleanup=not is_macro_expanded,
                            )
                        except Exception as err:
                            print(f"[Daemon] AI Polish/Execution fallback to cleanup version: {err}")
                            final_text = cleanup_transcript(final_text, category, voice_commands=use_voice_cmds)

                        if self.cfg.get("smart_cursor_formatting", True):
                            final_text = system_context.adjust_text_for_cursor_context(
                                final_text,
                                getattr(self, "active_system_ctx", None),
                                enabled=True,
                            )

                        # Save as last dictated text for instant Alt+V replay
                        self.last_dictated_text = final_text

                        # Paste cleanly FIRST so text appears immediately, then persist & encrypt audio in background
                        if getattr(self, "auto_paste", True):
                            paste_all_at_once(final_text, mode=str(self.cfg.get("paste_insertion_mode") or "auto"))
                        else:
                            try:
                                import pyperclip
                                pyperclip.copy(final_text)
                            except Exception:
                                pass

                        def _save_and_notify_dictation(
                            txt=final_text,
                            dur=duration,
                            app_nm=self.active_app_at_start,
                            pcm=recorded_pcm,
                            win_tl=getattr(self, "active_window_title", ""),
                            sess_t=self.active_session_type,
                        ):
                            saved_entry = db.save_dictation(
                                text=txt,
                                duration=dur,
                                app_name=app_nm,
                                pcm_bytes=pcm,
                                window_title=win_tl,
                                session_type=sess_t,
                                async_json_sync=True,
                            )
                            self._broadcast_voice_event({
                                "type": "history_updated",
                                "session_type": sess_t or "dictate",
                                "id": saved_entry.get("id") if isinstance(saved_entry, dict) else None,
                            })

                        threading.Thread(target=_save_and_notify_dictation, daemon=True).start()
            except Exception as e:
                print(f"[Daemon] Error during stop_session processing: {e}")
            finally:
                self.stop_requested.set()
                self.is_recording = False
                self._voice_level_norm = 0.0
                self._voice_bands_norm = [0.0] * 7
                self._broadcast_voice_event({"type": "voice", "recording": False, "session_type": "idle", "level": 0.0, "bands": [0.0] * 7})
                self.hotkey_mgr.sync_session_state(False)
                if self.input_stream:
                    try:
                        self.input_stream.stop()
                        self.input_stream.close()
                    except Exception:
                        pass
                    self.input_stream = None
                af_mod = globals().get("audio_focus")
                if af_mod is not None:
                    try:
                        af_mod.get_controller().restore()
                    except Exception:
                        pass
                if self.pill:
                    self.pill.hide()
                self.update_tray_tooltip(f"AntigravityFlow: Idle ({self.toggle_hotkey.upper()} / {self.ptt_hotkey.upper()})")

    def cancel_session(self):
        # Hide pill and reset flags immediately even before acquiring session_lock
        self.stop_requested.set()
        self.is_recording = False
        try:
            self.hotkey_mgr.sync_session_state(False)
        except Exception:
            pass
        if self.pill:
            try:
                self.pill.hide()
            except Exception:
                pass
        with self.session_lock:
            self.hotkey_mgr.sync_session_state(False)
            self._voice_level_norm = 0.0
            self._voice_bands_norm = [0.0] * 7
            self._last_live_text_sent = ""
            self._last_live_text_ts = 0.0
            self._broadcast_voice_event({"type": "voice", "recording": False, "session_type": "idle", "level": 0.0, "bands": [0.0] * 7})
            if self.pill:
                self.pill.hide()
            if self.active_session_type == "ai":
                threading.Thread(target=notify_assistant_bridge, args=("voice-state", "", "idle"), daemon=True).start()

            stale_resp = self.stream_response
            self.stream_response = None
            stale_byok_stt = self._byok_stt_stream
            self._byok_stt_stream = None
            self._session_byok_stt = False
            if stale_byok_stt is not None:
                try:
                    stale_byok_stt.cancel()
                except Exception:
                    pass
            end_port = int(getattr(self, "_session_port", 0) or self.port or 0)
            end_csrf = str(getattr(self, "_session_csrf", "") or self.csrf_token or "")
            with self._stream_state_lock:
                active_sid = self.session_id
                self.session_id = None

            if self.input_stream:
                try:
                    self.input_stream.stop()
                    self.input_stream.close()
                except Exception:
                    pass
                self.input_stream = None
            af_mod = globals().get("audio_focus")
            if af_mod is not None:
                try:
                    af_mod.get_controller().restore()
                except Exception:
                    pass

            try:
                self.audio_queue.put_nowait(None)
            except Exception:
                pass

            # Abort HTTP stream & notify backend asynchronously so BufferedReader locks never stall close
            if active_sid or stale_resp is not None:
                self._abort_stream_async(active_sid, stale_resp, end_port, end_csrf)

            self.session_pcm_bytes.clear()
            self.accumulator.reset()
            self.dsp.reset()
            self.update_tray_tooltip(f"AntigravityFlow: Idle ({self.toggle_hotkey.upper()} / {self.ptt_hotkey.upper()})")

    def shutdown(self, initiated_by_electron: bool = False, fast_system_shutdown: bool = False):
        """Clean shutdown of daemon services, tray icon, floating pill, and child processes."""
        with self._shutdown_lock:
            if self._shutting_down:
                return
            self._shutting_down = True

        print("[Daemon] Initiating clean shutdown sequence...")
        try:
            try:
                if os.path.isfile(DAEMON_PID_PATH):
                    with open(DAEMON_PID_PATH, "r", encoding="utf-8") as pf:
                        if pf.read().strip() == str(os.getpid()):
                            os.remove(DAEMON_PID_PATH)
            except OSError:
                pass
            self.stop_mic_test()
            try:
                self.stop_requested.set()
                self.is_recording = False
                if self.input_stream:
                    try:
                        self.input_stream.stop()
                        self.input_stream.close()
                    except Exception:
                        pass
                    self.input_stream = None
            except Exception:
                pass
            af_mod = globals().get("audio_focus")
            if af_mod is not None:
                try:
                    af_mod.get_controller().restore(wait_smtc=(not fast_system_shutdown))
                except Exception:
                    pass
            try:
                keyboard.unhook_all()
            except Exception:
                pass
            try:
                if self.tray_icon:
                    self.tray_icon.stop()
            except Exception:
                pass
            try:
                if getattr(self, "_livetalk_mgr", None) and self._livetalk_mgr.active:
                    self._livetalk_mgr.stop()
            except Exception:
                pass
            llm_mod = globals().get("llm_refiner")
            if llm_mod:
                try:
                    llm_mod.terminate_spawned_language_server()
                except Exception:
                    pass

            if not initiated_by_electron and not fast_system_shutdown:
                # Ask Electron UI on authenticated bridge 48199 to quit gracefully first
                try:
                    if _post_ui_bridge({"action": "quit"}, timeout=0.6):
                        deadline = time.time() + 0.8
                        while time.time() < deadline:
                            alive = any(
                                (p.info.get("name") or "").lower() == "antigravityflow.exe"
                                for p in psutil.process_iter(["name"])
                            )
                            if not alive:
                                break
                            time.sleep(0.05)
                except Exception:
                    pass

            if not fast_system_shutdown:
                try:
                    current_pid = os.getpid()
                    parent_pid = os.getppid()
                    for p in psutil.process_iter(['pid', 'name', 'cmdline']):
                        try:
                            if p.pid == current_pid:
                                continue
                            pname = (p.info.get('name') or '').lower()
                            pcmd = ' '.join(p.info.get('cmdline') or []).lower()
                            # Never kill our own PyInstaller parent bootloader so it can clean up _MEI temp dir and exit 0
                            if p.pid == parent_pid and 'antigravityflowdaemon' in pname:
                                continue
                            if not initiated_by_electron and pname == 'antigravityflow.exe':
                                p.kill()
                            elif not initiated_by_electron and 'electron.exe' in pname and 'antigravityflow' in pcmd:
                                p.kill()
                            elif pname == 'antigravityflowdaemon.exe':
                                p.kill()
                        except Exception:
                            pass
                except Exception:
                    pass

            # Tear down Tkinter pill ONLY after all child/UI cleanups are done so mainloop() never aborts shutdown mid-flight
            try:
                if self.pill and self.pill.root:
                    self.pill.safe_after(0, self.pill.root.destroy)
                    time.sleep(0.05)
            except Exception:
                pass
            if llm_mod:
                try:
                    llm_mod.reset_tls_connections()
                except Exception:
                    pass
            try:
                db.checkpoint_and_close_db()
            except Exception:
                pass
        finally:
            self._shutdown_done.set()

        os._exit(0)

    def reload_config(self, connect_async: bool = False, sync_autostart: bool = True):
        with self._reload_lock:
            self.cfg = db.load_config()
            try:
                if os.path.exists(db.CONFIG_PATH):
                    self._last_config_mtime = os.path.getmtime(db.CONFIG_PATH)
            except Exception:
                pass
            self.toggle_hotkey = self.cfg.get("toggle_hotkey", self.cfg.get("hotkey", "windows+alt+h"))
            self.ptt_hotkey = self.cfg.get("push_to_talk_hotkey", "windows+alt")
            self.dictation_mode = HotkeyManager._normalize_mode(self.cfg.get("dictation_mode", "both"), default="both")
            self.enable_sound = self.cfg.get("enable_sound", True)
            self.auto_mute_media_on_dictate = self.cfg.get("auto_mute_media_on_dictate", True)
            if not self.auto_mute_media_on_dictate:
                af_mod = globals().get("audio_focus")
                if af_mod is not None:
                    try:
                        af_mod.get_controller().restore()
                    except Exception:
                        pass
            self.enable_context_cascade = self.cfg.get("enable_context_cascade", True)
            self.auto_paste = self.cfg.get("auto_paste", True)
            self.mic_device = (self.cfg.get("mic_device") or "").strip()
            if hasattr(self, "_cached_mic_spec"):
                self._cached_mic_spec = None
            try:
                self.mic_noise_floor = max(0.001, min(0.04, float(self.cfg.get("mic_noise_floor") or 0.0065)))
            except Exception:
                self.mic_noise_floor = 0.0065
            self.stop_trailing_ms = max(100, min(1000, int(self.cfg.get("stop_trailing_ms") or 250)))
            self.enable_ai_polish = self.cfg.get("enable_ai_polish", True)
            self.dictation_hindi_mode = _ensure_symbol("prompts").normalize_hindi_output_mode(self.cfg.get("dictation_hindi_mode", "hinglish"))
            self.ai_model = self.cfg.get("ai_model", "MODEL_PLACEHOLDER_M198")
            self.ai_assistant_model = self.cfg.get("ai_assistant_model", "MODEL_PLACEHOLDER_M198")
            self.ai_preset_mode = self.cfg.get("ai_preset_mode", "flow")
            self.ai_system_prompt = self.cfg.get("ai_system_prompt", "")
            self.start_on_login = self.cfg.get("start_on_login", True)

            # Deep Contextual Awareness & Granular Limits
            self.enable_deep_context = self.cfg.get("enable_deep_context", True)
            self.ctx_include_window = self.cfg.get("ctx_include_window", True)
            self.ctx_include_cursor = self.cfg.get("ctx_include_cursor", True)
            self.ctx_include_focused_control = self.cfg.get("ctx_include_focused_control", True)
            self.ctx_include_field_content = self.cfg.get("ctx_include_field_content", True)
            self.ctx_include_history = self.cfg.get("ctx_include_history", True)
            self.ctx_max_field_words = int(self.cfg.get("ctx_max_field_words") or 500)
            self.ctx_history_limit = int(self.cfg.get("ctx_history_limit") or 5)

            # Sync Windows Startup unless Electron parent owns unified registry sync on this launch
            if sync_autostart and os.environ.get("ANTIGRAVITYFLOW_LAUNCHED_BY_UI") != "1":
                set_windows_autostart(self.start_on_login, respect_task_manager=True)

            if connect_async:
                threading.Thread(target=lambda: self.ensure_connected(auto_start=True), daemon=True).start()
            else:
                self.ensure_connected(auto_start=True)

            self.enable_ai_hotkey = self.cfg.get("enable_ai_hotkey", True)
            self.ai_ptt_hotkey = self.cfg.get("ai_ptt_hotkey", "windows+ctrl")
            self.ai_toggle_hotkey = self.cfg.get("ai_toggle_hotkey", "windows+ctrl+h")
            self.ai_hotkey = self.cfg.get("ai_hotkey", "windows+ctrl+a")
            self.ai_hotkey_mode = self.cfg.get("ai_hotkey_mode", "both")

            self.paste_last_hotkey = self.cfg.get("paste_last_hotkey", "alt+v")
            self.undo_paste_hotkey = self.cfg.get("undo_paste_hotkey", "alt+z")
            self.enable_livetalk_hotkey = self.cfg.get("enable_livetalk_hotkey", True)
            self.livetalk_hotkey = self.cfg.get("livetalk_hotkey", "windows+alt+l")
            self.hotkey_mgr.update_hotkeys(
                toggle_hotkey=self.toggle_hotkey,
                ptt_hotkey=self.ptt_hotkey,
                mode=self.dictation_mode,
                paste_last_hotkey=self.paste_last_hotkey,
                undo_paste_hotkey=self.undo_paste_hotkey,
                ai_ptt_hotkey=self.ai_ptt_hotkey,
                ai_toggle_hotkey=self.ai_toggle_hotkey,
                ai_hotkey=self.ai_hotkey,
                ai_mode=self.ai_hotkey_mode,
                enable_ai_hotkey=self.enable_ai_hotkey,
                livetalk_hotkey=self.livetalk_hotkey,
                enable_livetalk_hotkey=self.enable_livetalk_hotkey,
            )
            self.update_tray_tooltip(f"AntigravityFlow: Idle (Dictate: {self.ptt_hotkey.upper()}, AI: {self.ai_ptt_hotkey.upper()})")
            if self.pill:
                self.pill.apply_config(self.cfg)
            print(f"[Daemon] Configuration reloaded in real time (Dictate PTT: {self.ptt_hotkey.upper()}, Dictate Toggle: {self.toggle_hotkey.upper()}, AI PTT: {self.ai_ptt_hotkey.upper()}, AI Toggle: {self.ai_toggle_hotkey.upper()}, Quick-Paste: {self.paste_last_hotkey.upper()})")

    def _run_startup_vault_maintenance(self):
        try:
            db.enforce_history_retention()
        except Exception:
            pass

    def refresh_audio_devices(self, force: bool = False):
        """Re-initializes PortAudio device table safely so hot-plugged USB/BT mics appear."""
        if not force and self.is_recording:
            return False
        if self.input_stream is not None:
            return False
        self._cached_mic_spec = None
        with self._audio_dev_lock:
            if not force and self.is_recording:
                return False
            if self.input_stream is not None:
                return False
            return _refresh_portaudio_table()

    def handle_system_suspend(self):
        """Cancels any open mic session cleanly before Windows enters Sleep/Hibernate."""
        try:
            if self.is_recording:
                self.cancel_session()
            self.hotkey_mgr.clear_pressed_keys()
        except Exception:
            pass

    def handle_system_resume(self):
        """Recovers audio devices, TLS keep-alive pools, and hotkey state after Windows wake."""
        try:
            self.hotkey_mgr.clear_pressed_keys()
            llm_refiner.reset_tls_connections()
            self.refresh_audio_devices()
            threading.Thread(target=lambda: self.ensure_connected(auto_start=False), daemon=True).start()
        except Exception:
            pass

    def list_audio_input_devices(self, refresh: bool = False) -> list:
        """Lists unique active Windows microphone input devices cleanly."""
        if refresh:
            self.refresh_audio_devices()
        return enumerate_audio_input_devices(refresh=False)

    def _resolve_mic_device_index(self, device_name=None):
        """Resolves preferred sounddevice index for configured or given microphone name, or None."""
        target = self.mic_device if device_name is None else str(device_name or "").strip()
        cands = resolve_mic_device_candidates(target)
        return cands[0] if cands else None

    def update_tray_tooltip(self, text):
        if self.tray_icon:
            try:
                safe_text = str(text or "AntigravityFlow")
                if len(safe_text) > 120:
                    safe_text = safe_text[:117] + "..."
                self.tray_icon.title = safe_text
            except Exception:
                pass


# ---------------------------------------------------------------------------
# 5. Tray Icon & Application Loop
# ---------------------------------------------------------------------------
def create_tray_image():
    img_cls = _ensure_symbol("Image")
    draw_cls = _ensure_symbol("ImageDraw")
    img = img_cls.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = draw_cls.Draw(img)
    draw.ellipse((4, 4, 60, 60), fill=(20, 22, 28, 255))
    # Elegant gold emblem
    draw.rounded_rectangle((24, 14, 40, 36), radius=8, fill=(217, 163, 62, 255))
    draw.arc((18, 22, 46, 44), start=0, end=180, fill=(245, 235, 215, 255), width=3)
    draw.line((32, 44, 32, 52), fill=(245, 235, 215, 255), width=3)
    draw.line((24, 52, 40, 52), fill=(245, 235, 215, 255), width=3)
    return img

ELECTRON_EXE = os.path.join(UI_DIR, "node_modules", "electron", "dist", "electron.exe")

def _is_ui_bridge_alive(timeout=0.3) -> bool:
    try:
        req = urllib.request.Request("http://127.0.0.1:48199")
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status == 200
    except Exception:
        return False

def _build_ui_spawn_env() -> dict:
    env = os.environ.copy()
    tok = get_bridge_token() or init_bridge_token(rotate_if_idle=False)
    if tok:
        env["ANTIGRAVITYFLOW_BRIDGE_TOKEN"] = tok
    return env


def _spawn_ui_process(cli_args=None) -> bool:
    """Unified launcher for packaged or development Electron UI with CREATE_NO_WINDOW."""
    extra = list(cli_args or [])
    cflags = 0x08000000 if os.name == "nt" else 0
    try:
        spawn_env = _build_ui_spawn_env()
        app_exe = _find_packaged_ui_exe()
        if getattr(sys, "frozen", False) and app_exe:
            subprocess.Popen([app_exe, *extra], cwd=os.path.dirname(app_exe), env=spawn_env, creationflags=cflags)
            return True
        if os.path.exists(ELECTRON_EXE) and os.path.isdir(UI_DIR):
            subprocess.Popen([ELECTRON_EXE, UI_DIR, *extra], cwd=UI_DIR, env=spawn_env, creationflags=cflags)
            return True
        if app_exe:
            subprocess.Popen([app_exe, *extra], cwd=os.path.dirname(app_exe), env=spawn_env, creationflags=cflags)
            return True
    except Exception as e:
        print(f"[Daemon] UI spawn notice: {e}")
    return False


def prewarm_ui(delay_sec: float = 0.0, keep_in_memory: bool = True):
    """Defers Chromium UI pre-warming after logon settle (skips idle Chromium RAM in Low-RAM mode)."""
    if os.environ.get("ANTIGRAVITYFLOW_LAUNCHED_BY_UI") == "1":
        return
    if not keep_in_memory:
        return
    if delay_sec and delay_sec > 0:
        time.sleep(delay_sec)
    if _is_ui_bridge_alive():
        return
    _spawn_ui_process(["--hidden"])


def open_ui():
    """Triggers instant reveal of pre-warmed dashboard window or launches UI cleanly."""
    if _post_ui_bridge({"action": "show-dashboard"}, timeout=0.35):
        return
    _spawn_ui_process([])

def check_existing_instance():
    """Checks if an existing AntigravityFlow daemon is already running and serving on port 48198."""
    try:
        req = urllib.request.Request("http://127.0.0.1:48198/health")
        with urllib.request.urlopen(req, timeout=0.4) as res:
            if res.status == 200:
                return True
    except Exception:
        pass
    return False

def safe_write_json(obj):
    """Safely writes single-line JSON to CLI stdout without raising OSError/BrokenPipeError on closed pipes."""
    target = getattr(sys, "_CLI_JSON_STDOUT", None) or _CLI_JSON_STDOUT or sys.stdout
    if target is None:
        return
    try:
        payload = json.dumps(obj, ensure_ascii=False)
        target.write(payload + "\n")
        target.flush()
    except (OSError, BrokenPipeError, ValueError):
        pass

def main():
    try:
        if not acquire_single_instance_mutex():
            print("[+] Another AntigravityFlow daemon instance is already active. Exiting cleanly.")
            sys.exit(0)

        if check_existing_instance():
            print("[+] AntigravityFlow daemon is already running on port 48198. Exiting cleanly.")
            sys.exit(0)

        register_windows_restart("--autostart")

        # Initialize daemon, HTTP control server, global hotkeys, and tray FIRST (<1.5s logon readiness)
        daemon = DictationDaemon(pill_widget=None, defer_connect=True)
        start_daemon_control_server(daemon, port=48198)
        daemon.reload_config(connect_async=False, sync_autostart=False)

        # Hook dual-mode keyboard listener immediately before heavy numpy/Tkinter initialization
        try:
            keyboard.hook(daemon.hotkey_mgr.handle_event)
        except Exception as kb_err:
            print(f"[Daemon] Keyboard hook warning: {kb_err}")

        def on_open_ui(icon, item):
            open_ui()

        def on_check_updates(icon, item):
            if _post_ui_bridge({"action": "check-updates"}, timeout=0.5):
                return
            open_ui()

        def on_reload(icon, item):
            threading.Thread(target=daemon.reload_config, kwargs={"connect_async": True}, daemon=True).start()

        def on_quit(icon, item):
            threading.Thread(target=daemon.shutdown, daemon=True).start()

        def _build_tray_menu(pystray_mod):
            return pystray_mod.Menu(
                pystray_mod.MenuItem("AntigravityFlow", lambda: None, enabled=False),
                pystray_mod.MenuItem(f"Dictate: Hold {daemon.ptt_hotkey.upper()} / Tap {daemon.toggle_hotkey.upper()}", lambda: None, enabled=False),
                pystray_mod.MenuItem(f"AI Assistant: Hold {daemon.ai_ptt_hotkey.upper()} / Tap {daemon.ai_toggle_hotkey.upper()}", lambda: None, enabled=False),
                pystray_mod.MenuItem(f"Quick Paste: Tap {daemon.paste_last_hotkey.upper()}", lambda: None, enabled=False),
                pystray_mod.MenuItem(f"Undo Last Paste ({daemon.undo_paste_hotkey.upper()})", lambda i, it: threading.Thread(target=daemon.trigger_undo_last_paste, daemon=True).start()),
                pystray_mod.Menu.SEPARATOR,
                pystray_mod.MenuItem("Open Dashboard", on_open_ui, default=True),
                pystray_mod.MenuItem("Check for Updates", on_check_updates),
                pystray_mod.MenuItem("Reload Configuration", on_reload),
                pystray_mod.Menu.SEPARATOR,
                pystray_mod.MenuItem("Exit AntigravityFlow", on_quit)
            )

        def _start_tray_with_retry():
            pystray_mod = _ensure_symbol("pystray")
            img = create_tray_image()
            # Wait briefly in small 0.25s steps if Explorer taskbar isn't ready yet during early logon
            if os.name == "nt":
                try:
                    for _ in range(20):
                        if getattr(daemon, "_shutting_down", False):
                            return
                        if ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None):
                            break
                        time.sleep(0.25)
                except Exception:
                    pass
            for idx in range(4):
                if getattr(daemon, "_shutting_down", False):
                    return
                try:
                    icon = pystray_mod.Icon(
                        "AntigravityFlow",
                        img,
                        f"AntigravityFlow (Dictate: {daemon.ptt_hotkey.upper()}, AI: {daemon.ai_ptt_hotkey.upper()})",
                        _build_tray_menu(pystray_mod)
                    )
                    icon.run_detached()
                    daemon.tray_icon = icon
                    return
                except Exception as tray_err:
                    print(f"[Daemon] Tray icon retry ({idx + 1}/4): {tray_err}")
                    time.sleep(1.5)

        threading.Thread(target=_start_tray_with_retry, daemon=True, name="TrayStartup").start()

        def _preload_and_connect():
            ensure_heavy_modules()
            if getattr(daemon, "_shutting_down", False):
                return
            try:
                _ = daemon.dsp
            except Exception:
                pass
            if os.environ.get("ANTIGRAVITYFLOW_LAUNCHED_BY_UI") != "1":
                try:
                    set_windows_autostart(daemon.start_on_login, respect_task_manager=True)
                except Exception:
                    pass
            try:
                daemon.ensure_connected(auto_start=True)
            except Exception:
                pass
            try:
                lt_mod = _ensure_symbol("livetalk_service")
                lt_mod._ensure_livetalk_workspace_dir()
                lt_mod.ensure_livetalk_mcp_registered(
                    ls_port=getattr(daemon, "port", None),
                    ls_csrf=getattr(daemon, "csrf_token", None),
                )
            except Exception:
                pass
            keep_ui = bool(daemon.cfg.get("keep_dashboard_in_memory", True))
            prewarm_ui(delay_sec=(4.5 if _IS_AUTOSTART else 0.4), keep_in_memory=keep_ui)

        threading.Thread(target=_preload_and_connect, daemon=True, name="PreloadEngine").start()

        # Initialize Tkinter floating pill cleanly with WM_QUERYENDSESSION support AFTER hotkeys & tray are active
        pill = None
        pill_cls = _ensure_symbol("FloatingPill")
        for attempt in range(3):
            try:
                pill = pill_cls(
                    is_recording_fn=lambda: daemon.is_recording,
                    on_system_shutdown=lambda: daemon.shutdown(initiated_by_electron=False, fast_system_shutdown=True),
                )
                pill.apply_config(daemon.cfg)
                if str(daemon.cfg.get("pill_visibility") or "active_only").lower() != "always":
                    pill.hide()
                break
            except Exception as pill_err:
                print(f"[Daemon] FloatingPill init retry ({attempt + 1}/3): {pill_err}")
                pill = None
                time.sleep(0.5)

        daemon.pill = pill
        if pill:
            def _save_dragged_pill_pos(cx: int, cy: int, edge: str, layout: str):
                def _persist():
                    try:
                        patch = {
                            "pill_custom_x": int(cx),
                            "pill_custom_y": int(cy),
                            "pill_position": str(edge or "right"),
                            "pill_layout": str(layout or "vertical"),
                        }
                        if isinstance(daemon.cfg, dict):
                            daemon.cfg.update(patch)
                        db.save_config(patch)
                    except Exception:
                        pass
                threading.Thread(target=_persist, daemon=True, name="PillPosSave").start()

            # Wire pill actions cleanly through ordered FIFO lifecycle queue so UI never blocks
            pill.on_cancel = lambda: daemon.enqueue_session_action("cancel", None, None)
            pill.on_confirm = lambda: daemon.enqueue_session_action("stop", None, None)
            pill.on_idle_click = lambda: (
                daemon.enqueue_session_action("start", "toggle", "dictate")
                if not daemon.is_recording else daemon.enqueue_session_action("stop", None, None)
            )
            pill.on_position_changed = _save_dragged_pill_pos
            def _handle_pill_toast_click(msg_text: str):
                low = str(msg_text or "").lower()
                if "sign in" in low:
                    threading.Thread(
                        target=lambda: _ensure_symbol("llm_refiner").launch_antigravity_app(),
                        daemon=True,
                        name="LaunchAgFromPill",
                    ).start()
                elif "antigravity required" in low:
                    try:
                        import webbrowser
                        webbrowser.open(_ensure_symbol("llm_refiner").ANTIGRAVITY_DOWNLOAD_URL)
                    except Exception:
                        pass
            pill.on_toast_click = _handle_pill_toast_click
            pill.apply_config(daemon.cfg)

        print(f"\n[+] AntigravityFlow Dual-Lane Engine Active")
        print(f"[>] Dictation: Hold [{daemon.ptt_hotkey.upper()}] to speak & paste, Tap [{daemon.toggle_hotkey.upper()}] for hands-free.")
        print(f"[>] AntigravityFlow AI: Hold [{daemon.ai_ptt_hotkey.upper()}] to speak to AI, Tap [{daemon.ai_toggle_hotkey.upper()}] for hands-free AI.")
        print(f"[>] Quick-Paste: Tap [{daemon.paste_last_hotkey.upper()}] to instantly paste last dictation.")

        if pill and getattr(pill, "root", None):
            pill.root.mainloop()
        else:
            while not getattr(daemon, "_shutting_down", False):
                time.sleep(0.5)
        if getattr(daemon, "_shutting_down", False):
            daemon._shutdown_done.wait(timeout=3.0)
    except Exception as e:
        import traceback
        err_msg = traceback.format_exc()
        _append_crash_log(f"\n[FATAL DAEMON CRASH]:\n{err_msg}\n")
        try:
            _get_shared_out_stream().write(f"\n[FATAL DAEMON CRASH]:\n{err_msg}\n")
        except Exception:
            pass
        sys.exit(1)

if __name__ == "__main__":
    if len(sys.argv) > 1:
        cmd = sys.argv[1].lower()
        try:
            if cmd == "quota":
                import quota_service
                res = quota_service.get_quota_summary()
                safe_write_json(res)
                sys.exit(0)
            elif cmd == "antigravity-status":
                res = get_antigravity_status(refresh=True)
                safe_write_json({"success": True, **res})
                sys.exit(0)
            elif cmd == "retranscribe":
                import retranscribe
                rec_id = int(sys.argv[2])
                res = retranscribe.retranscribe(rec_id)
                safe_write_json({"success": bool(res), "data": res} if res else {"success": False, "error": "Retranscription failed or recording not found."})
                sys.exit(0)
            elif cmd == "decrypt-audio":
                rec_id = int(sys.argv[2])
                rec_path = os.path.join(db.RECORDINGS_DIR, f"{rec_id}.enc")
                rec = db.get_dictation_by_id(rec_id)
                if rec and rec.get("audio_file"):
                    cand = os.path.join(db.DATA_DIR, rec["audio_file"])
                    if os.path.exists(cand):
                        rec_path = cand
                if not os.path.exists(rec_path):
                    safe_write_json({"success": False, "error": "Recording audio file not found on disk."})
                    sys.exit(1)
                wav_bytes = _ensure_symbol("crypto_audio").load_decrypted_wav(rec_path)
                safe_write_json({"success": True, "wav_base64": base64.b64encode(wav_bytes).decode("ascii")})
                sys.exit(0)
            elif cmd == "vault-cleanup":
                raw_args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
                res = db.cleanup_audio_vault(
                    max_age_days=raw_args.get("max_age_days"),
                    vacuum=bool(raw_args.get("vacuum", False)),
                )
                safe_write_json(res)
                sys.exit(0)
            elif cmd == "storage-stats":
                safe_write_json(db.get_storage_stats())
                sys.exit(0)
            elif cmd == "storage-delete-recordings":
                raw_args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
                safe_write_json(db.delete_all_recordings(vacuum=bool(raw_args.get("vacuum", True))))
                sys.exit(0)
            elif cmd == "storage-delete-media":
                safe_write_json(db.delete_all_assistant_media())
                sys.exit(0)
            elif cmd == "retention-apply":
                raw_args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
                cfg_arg = raw_args if isinstance(raw_args, dict) and any(
                    k in raw_args for k in (
                        "dictation_retention_days", "dictation_max_count",
                        "conversation_retention_days", "conversation_max_count", "audio_retention_days"
                    )
                ) else None
                safe_write_json(db.enforce_history_retention(cfg=cfg_arg, vacuum=bool(raw_args.get("vacuum", True))))
                sys.exit(0)
            elif cmd in ("history-get", "history-load"):
                safe_write_json({"success": True, "data": db.get_history()})
                sys.exit(0)
            elif cmd == "history-delete":
                rec_id = int(sys.argv[2])
                ok = db.delete_dictation(rec_id)
                safe_write_json({"success": bool(ok)})
                sys.exit(0)
            elif cmd == "history-clear":
                ok = db.clear_all_history()
                safe_write_json({"success": bool(ok)})
                sys.exit(0)
            elif cmd in ("vocab-load", "vocab-get"):
                import formatter
                safe_write_json({"success": True, "data": formatter.load_vocabulary()})
                sys.exit(0)
            elif cmd == "audio-devices":
                do_refresh = any(str(a).strip().lower() in ("--refresh", "1", "true") for a in sys.argv[2:])
                safe_write_json({
                    "success": True,
                    "devices": enumerate_audio_input_devices(refresh=do_refresh),
                    "permission": get_microphone_permission_status(),
                })
                sys.exit(0)
            elif cmd == "autostart-sync":
                cfg = db.load_config()
                want_enable = cfg.get("start_on_login", True) is not False
                force_clear = "--force" in sys.argv[2:]
                ok = set_windows_autostart(want_enable, respect_task_manager=(not force_clear))
                safe_write_json({"success": True, "enabled": want_enable, "applied": bool(ok)})
                sys.exit(0)
            elif cmd in ("macro-get", "macros-get"):
                safe_write_json({"success": True, "data": db.get_macros()})
                sys.exit(0)
            elif cmd in ("macro-save", "macros-save"):
                raw_input = sys.argv[2] if len(sys.argv) > 2 else "{}"
                m = json.loads(raw_input)
                res = db.save_macro(
                    m.get("trigger_keyword", m.get("trigger", "")),
                    m.get("expansion_text", m.get("expansion", "")),
                    m.get("description", ""),
                    m.get("category", "General"),
                    m.get("id")
                )
                safe_write_json(res)
                sys.exit(0)
            elif cmd in ("macro-delete", "macros-delete"):
                rec_id = int(sys.argv[2])
                res = db.delete_macro(rec_id)
                safe_write_json({"success": bool(res)})
                sys.exit(0)
            elif cmd in ("macro-expand", "macros-expand"):
                raw_input = sys.argv[2] if len(sys.argv) > 2 else '""'
                try:
                    t = json.loads(raw_input)
                except Exception:
                    t = raw_input
                exp = db.expand_macro_text(t)
                safe_write_json({"success": True, "expanded": exp})
                sys.exit(0)
            elif cmd in (
                "query", "models", "search", "exec", "screenshot", "paste", "refine",
                "tts-synth", "tts-demo", "tts-voices",
                "approval-resolve", "conversations-list", "conversation-get",
                "conversation-rename", "conversation-pin", "conversation-delete", "conversations-clear",
            ):
                import assistant_service
                sys.argv.pop(0)  # shift so assistant_service receives subcommand as sys.argv[1]
                sys.argv.insert(0, "assistant_service")
                assistant_service.main()
                sys.exit(0)
        except Exception as e:
            err_msg = traceback.format_exc()
            _append_crash_log(f"\n--- {time.ctime()} CLI '{cmd}' error ---\n{err_msg}\n")
            safe_write_json({"success": False, "error": str(e)})
            sys.exit(1)
    main()
