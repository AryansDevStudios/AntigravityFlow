from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
import psutil

ANTIGRAVITY_WEBSITE_URL = "https://antigravity.google"
ANTIGRAVITY_DOWNLOAD_URL = "https://antigravity.google/download"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

DEFAULT_SYSTEM_PROMPT = (
    "You are an expert voice dictation assistant. "
    "Clean up grammatical slips, remove stuttering, filler words (um, uh, repeats), and fix punctuation. "
    "Preserve the exact meaning, technical terms, and speaker tone. "
    "Return ONLY the final polished text with no surrounding quotes, markdown fences, preamble, or commentary."
)

import db

_SPAWNED_LS_PROC = None
_SPAWNED_LS_PORT = None
_SPAWNED_LS_TOKEN = None
_LS_START_LOCK = threading.Lock()
_LAST_LS_SPAWN_TS = 0.0
_LS_SPAWN_COOLDOWN_SEC = 10.0
_LS_SIGNED_OUT_CACHE = {"ts": 0.0, "vscdb_sig": None, "hub_sig": None, "confirmed": False}

# Official LanguageServerService in-app Google OAuth login session tracker
_LOGIN_LOCK = threading.Lock()
_LOGIN_STATE = {
    "active": False,
    "phase": "idle",  # idle | starting | waiting_browser | auth_code | success | error | canceled
    "auth_url": "",
    "mode": "",
    "error": "",
    "email": "",
    "name": "",
    "port": None,
    "scheme": "http",
    "csrf_token": "",
    "gen": 0,
}

# Registry mapping local loopback port -> "http" or "https"
_PORT_SCHEMES_LOCK = threading.Lock()
_PORT_SCHEMES = {}

# Thread-local keep-alive HTTP/HTTPS connection pool for local Language Server (127.0.0.1)
_TLS_LOCAL = threading.local()
_TLS_CONN_LOCK = threading.Lock()
_TLS_ALL_CONNS = []
_TLS_MAX_IDLE_SEC = 45.0
_AUTH_STATE_CACHE_LOCK = threading.Lock()
_AUTH_STATE_CACHE = {"sig": None, "result": None}
_INSTALL_LOC_LOCK = threading.Lock()
_INSTALL_LOC_CACHE = {"ts": 0.0, "data": None}
# Long-lived worker pool preserves per-thread keep-alive connections across concurrent RPC probes
_PROBE_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="AGProbe")


def set_server_scheme(port: int, scheme: str):
    """Records whether a local Language Server port speaks plain 'http' or 'https'."""
    if not port:
        return
    norm = "http" if str(scheme or "").strip().lower() in ("http", "ws") else "https"
    with _PORT_SCHEMES_LOCK:
        _PORT_SCHEMES[int(port)] = norm


def get_server_scheme(port: int, default: str = "https") -> str:
    """Returns the recorded transport scheme ('http' or 'https') for a local LS port."""
    if not port:
        return "http" if str(default or "").lower() in ("http", "ws") else "https"
    with _PORT_SCHEMES_LOCK:
        val = _PORT_SCHEMES.get(int(port))
    if val in ("http", "https"):
        return val
    return "http" if str(default or "").lower() in ("http", "ws") else "https"


def get_server_base_url(port: int, scheme: str = None) -> str:
    """Builds the local LanguageServerService base URL matching the port's active scheme."""
    eff = "http" if str(scheme or get_server_scheme(port)).lower() in ("http", "ws") else "https"
    return f"{eff}://127.0.0.1:{int(port)}/exa.language_server_pb.LanguageServerService"


def get_server_ws_url(port: int, path_and_query: str = "", scheme: str = None) -> str:
    """Builds the local /voice/ws URL matching the port's active transport scheme."""
    eff_http = "http" if str(scheme or get_server_scheme(port)).lower() in ("http", "ws") else "https"
    ws_scheme = "ws" if eff_http == "http" else "wss"
    suffix = str(path_and_query or "")
    if suffix and not suffix.startswith("/"):
        suffix = "/" + suffix
    return f"{ws_scheme}://127.0.0.1:{int(port)}{suffix}"


def open_local_connection(port: int, timeout: float = 1.5, scheme: str = None):
    """Opens an HTTPConnection or HTTPSConnection to 127.0.0.1:port matching its active scheme."""
    eff = "http" if str(scheme or get_server_scheme(port)).lower() in ("http", "ws") else "https"
    if eff == "http":
        return http.client.HTTPConnection("127.0.0.1", int(port), timeout=float(timeout))
    return http.client.HTTPSConnection("127.0.0.1", int(port), context=ctx, timeout=float(timeout))


def reset_tls_connections(port: int = None):
    """Closes pooled keep-alive HTTP/HTTPS connections (all or for a specific port)."""
    with _TLS_CONN_LOCK:
        kept = []
        for entry in _TLS_ALL_CONNS:
            if port is None or entry.get("port") == int(port):
                conn = entry.get("conn")
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
                entry["conn"] = None
            else:
                kept.append(entry)
        _TLS_ALL_CONNS[:] = kept
    pool = getattr(_TLS_LOCAL, "conns", None)
    if isinstance(pool, dict):
        if port is None:
            for entry in list(pool.values()):
                c = entry.get("conn")
                if c is not None:
                    try:
                        c.close()
                    except Exception:
                        pass
            pool.clear()
        else:
            p = int(port)
            for k in [k for k in list(pool.keys()) if k == p or (isinstance(k, tuple) and k[0] == p)]:
                entry = pool.pop(k, None)
                if entry and entry.get("conn") is not None:
                    try:
                        entry["conn"].close()
                    except Exception:
                        pass


def _borrow_tls_conn(port: int, timeout: float = 1.5, token_key: str = "", scheme: str = None):
    """Returns a reusable thread-local HTTP/HTTPS connection for (127.0.0.1:port, scheme, csrf_token)."""
    p = int(port)
    eff_scheme = "http" if str(scheme or get_server_scheme(p)).lower() in ("http", "ws") else "https"
    key = (p, eff_scheme, str(token_key or ""))
    cur_cls = http.client.HTTPConnection if eff_scheme == "http" else http.client.HTTPSConnection
    pool = getattr(_TLS_LOCAL, "conns", None)
    if pool is None:
        pool = {}
        _TLS_LOCAL.conns = pool
    now = time.monotonic()
    entry = pool.get(key)
    if entry is not None:
        conn = entry.get("conn")
        if (
            conn is not None
            and entry.get("cls") is cur_cls
            and (now - entry.get("ts", 0.0)) <= _TLS_MAX_IDLE_SEC
        ):
            conn.timeout = float(timeout)
            try:
                if getattr(conn, "sock", None) is not None:
                    conn.sock.settimeout(float(timeout))
            except Exception:
                pass
            entry["ts"] = now
            return conn
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        pool.pop(key, None)

    conn = cur_cls("127.0.0.1", p, timeout=float(timeout)) if eff_scheme == "http" else cur_cls("127.0.0.1", p, context=ctx, timeout=float(timeout))
    rec = {"port": p, "scheme": eff_scheme, "key": key, "cls": cur_cls, "conn": conn, "ts": now}
    pool[key] = rec
    with _TLS_CONN_LOCK:
        if len(_TLS_ALL_CONNS) > 64:
            _TLS_ALL_CONNS[:] = [e for e in _TLS_ALL_CONNS if e.get("conn") is not None]
        _TLS_ALL_CONNS.append(rec)
    return conn


def _discard_tls_conn(port: int, token_key: str = None, scheme: str = None):
    p = int(port)
    eff_scheme = ("http" if str(scheme).lower() in ("http", "ws") else "https") if scheme else None
    pool = getattr(_TLS_LOCAL, "conns", None)
    if isinstance(pool, dict):
        keys_to_drop = []
        for k in list(pool.keys()):
            if not (isinstance(k, tuple) and k[0] == p):
                continue
            if eff_scheme is not None and len(k) >= 3 and k[1] != eff_scheme:
                continue
            if token_key is not None and ((len(k) >= 3 and k[2] != str(token_key)) or (len(k) == 2 and k[1] != str(token_key))):
                continue
            keys_to_drop.append(k)
        for k in keys_to_drop:
            entry = pool.pop(k, None)
            if entry and entry.get("conn") is not None:
                try:
                    entry["conn"].close()
                except Exception:
                    pass
                entry["conn"] = None


def _grpc_web_post(port: int, csrf_token: str, method: str, frame_bytes: bytes, timeout: float = 1.5, scheme: str = None) -> tuple:
    """Executes gRPC-web POST over keep-alive HTTP/HTTPS with one clean reconnect retry on stale socket."""
    tok_str = str(csrf_token or "")
    eff_scheme = "http" if str(scheme or get_server_scheme(port)).lower() in ("http", "ws") else "https"
    headers = {
        "content-type": "application/grpc-web+json",
        "x-codeium-csrf-token": tok_str,
        "x-grpc-web": "1",
        "Connection": "keep-alive",
    }
    path = f"/exa.language_server_pb.LanguageServerService/{method}"
    last_exc = None
    for attempt in range(2):
        conn = None
        try:
            conn = _borrow_tls_conn(port, timeout=timeout, token_key=tok_str, scheme=eff_scheme)
            conn.request("POST", path, body=frame_bytes, headers=headers)
            res = conn.getresponse()
            raw = res.read()
            gs = res.getheader("grpc-status")
            gm = res.getheader("grpc-message") or ""
            pool = getattr(_TLS_LOCAL, "conns", None)
            key = (int(port), eff_scheme, tok_str)
            if isinstance(pool, dict) and key in pool:
                pool[key]["ts"] = time.monotonic()
            # Drop socket if server closes or rejects auth so unauthenticated sockets never stay pooled
            conn_hdr = (res.getheader("connection") or "").lower()
            if "close" in conn_hdr or gs in ("16", "7"):
                _discard_tls_conn(port, token_key=tok_str, scheme=eff_scheme)
            return res.status, gs, gm, raw
        except (http.client.HTTPException, OSError, ssl.SSLError) as e:
            last_exc = e
            _discard_tls_conn(port, token_key=tok_str, scheme=eff_scheme)
            if attempt == 0:
                continue
        except Exception as e:
            last_exc = e
            _discard_tls_conn(port, token_key=tok_str, scheme=eff_scheme)
            break
    raise last_exc if last_exc else RuntimeError("gRPC-web POST failed")

def _log(msg: str):
    try:
        print(msg, file=sys.stderr, flush=True)
    except Exception:
        pass

def find_available_port(start_port=57071, max_attempts=30):
    """Finds an available local port for standalone language_server binding."""
    import socket
    for p in range(start_port, start_port + max_attempts):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(('127.0.0.1', p))
                return p
        except Exception:
            continue
    return start_port

def _get_cache_paths():
    cache_dirs = [db.DATA_DIR]
    appdata = os.environ.get('APPDATA')
    if appdata:
        app_dir = os.path.join(appdata, 'AntigravityFlow')
        if os.path.normcase(app_dir) != os.path.normcase(db.DATA_DIR):
            cache_dirs.append(app_dir)
    return [os.path.join(cd, ".server_cache.json") for cd in cache_dirs]

def _save_server_cache(port, csrf_token, spawned_pid=None, is_hub=False, auth_fingerprint="", scheme=None, spawned_create_time=None):
    """Persists active port, scheme, token, server role, and auth fingerprint for safe cache validation."""
    eff_scheme = "http" if str(scheme or get_server_scheme(port)).lower() in ("http", "ws") else "https"
    set_server_scheme(port, eff_scheme)
    payload = {"port": int(port), "scheme": eff_scheme, "csrf_token": csrf_token, "is_hub": bool(is_hub)}
    if spawned_pid:
        payload["spawned_pid"] = int(spawned_pid)
    if spawned_create_time:
        payload["spawned_create_time"] = float(spawned_create_time)
    if auth_fingerprint:
        payload["auth_fingerprint"] = auth_fingerprint
    for cache_file in _get_cache_paths():
        try:
            os.makedirs(os.path.dirname(cache_file), exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(payload, f)
        except Exception:
            pass


def _clear_server_caches():
    """Removes cached server connection files and resets pooled connections."""
    reset_tls_connections()
    for cache_file in _get_cache_paths():
        try:
            if os.path.exists(cache_file):
                os.remove(cache_file)
        except Exception:
            pass


def _get_hub_daemon_stat_sig() -> tuple:
    """Fast mtime/size signature over the newest Antigravity hub_*.json files (zero process walking)."""
    user_prof = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    daemon_dirs = (
        os.path.join(user_prof, ".gemini", "antigravity", "daemon"),
        os.path.join(user_prof, ".gemini", "antigravity-ide", "daemon"),
    )
    sig_parts = []
    for ddir in daemon_dirs:
        if not ddir or not os.path.isdir(ddir):
            sig_parts.append((ddir, None))
            continue
        try:
            st_dir = os.stat(ddir)
            entries = []
            with os.scandir(ddir) as it:
                for ent in it:
                    name = ent.name
                    if name.startswith("hub_") and name.endswith(".json"):
                        try:
                            fst = ent.stat()
                            entries.append((fst.st_mtime_ns, name, fst.st_size))
                        except OSError:
                            continue
            entries.sort(reverse=True)
            file_sigs = tuple((name, mt, sz) for mt, name, sz in entries[:12])
            sig_parts.append((ddir, st_dir.st_mtime_ns, len(entries), file_sigs))
        except OSError:
            sig_parts.append((ddir, None))
    return tuple(sig_parts)


def _vscdb_stat_sig(candidates: list) -> tuple:
    """Computes lightweight mtime/size signature across state.vscdb and its SQLite WAL/SHM files."""
    parts = []
    for db_path in candidates:
        for ext in ("", "-wal", "-shm"):
            fp = f"{db_path}{ext}"
            try:
                st = os.stat(fp)
                parts.append((fp, st.st_mtime_ns, st.st_size))
            except OSError:
                parts.append((fp, None, None))
    return tuple(parts)


def _read_vscdb_auth_row(db_path: str) -> tuple:
    """Safely reads ItemTable['antigravityAuthStatus'] without mistaking SQLite locks for sign-out.
    Returns (read_ok: bool, has_item_table: bool, row_value: str|None)."""
    for attempt_uri in (
        f"file:{db_path}?mode=ro",
        f"file:{db_path}?mode=ro&immutable=1",
    ):
        for _retry in range(2):
            conn = None
            try:
                conn = sqlite3.connect(attempt_uri, uri=True, timeout=0.9)
                conn.execute("PRAGMA busy_timeout = 800")
                has_table = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ItemTable' LIMIT 1"
                ).fetchone()
                if not has_table:
                    return True, False, None
                row = conn.execute(
                    "SELECT value FROM ItemTable WHERE key = ? LIMIT 1",
                    ("antigravityAuthStatus",),
                ).fetchone()
                return True, True, (row[0] if row else None)
            except sqlite3.OperationalError:
                time.sleep(0.03)
                continue
            except Exception:
                break
            finally:
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
    return False, False, None


def get_antigravity_local_auth_state() -> dict:
    """Reads Antigravity's local auth state (email, name, non-secret fingerprint) from state.vscdb read-only."""
    appdata = os.environ.get("APPDATA", "")
    candidates = [
        os.path.join(appdata, "Antigravity", "User", "globalStorage", "state.vscdb"),
        os.path.join(appdata, "Antigravity IDE", "User", "globalStorage", "state.vscdb"),
    ]
    sig = _vscdb_stat_sig(candidates)
    with _AUTH_STATE_CACHE_LOCK:
        if _AUTH_STATE_CACHE["sig"] == sig and _AUTH_STATE_CACHE["result"] is not None:
            return dict(_AUTH_STATE_CACHE["result"])

    any_vscdb_readable = False
    had_read_error = False
    resolved = None
    for db_path in candidates:
        if not db_path or not os.path.isfile(db_path):
            continue
        read_ok, has_table, raw_val = _read_vscdb_auth_row(db_path)
        if not read_ok:
            had_read_error = True
            continue
        if not has_table:
            continue
        any_vscdb_readable = True
        if raw_val:
            try:
                data = json.loads(raw_val) or {}
                email = str(data.get("email") or "").strip()
                name = str(data.get("name") or "").strip()
                api_key = str(data.get("apiKey") or "").strip()
                if email or api_key:
                    fp = hashlib.sha256(f"{email.lower()}:{api_key}".encode("utf-8")).hexdigest()[:16]
                    resolved = {
                        "source": "state_vscdb",
                        "vscdb_present": True,
                        "signed_in": True,
                        "email": email,
                        "name": name,
                        "fingerprint": fp,
                    }
                    break
            except Exception:
                continue
    if resolved is None:
        if any_vscdb_readable:
            resolved = {
                "source": "state_vscdb",
                "vscdb_present": True,
                "signed_in": False,
                "email": "",
                "name": "",
                "fingerprint": "signed_out",
            }
        else:
            resolved = {
                "source": "none",
                "vscdb_present": False,
                "signed_in": None,
                "read_error": had_read_error,
                "email": "",
                "name": "",
                "fingerprint": "",
            }
    with _AUTH_STATE_CACHE_LOCK:
        _AUTH_STATE_CACHE["sig"] = sig
        _AUTH_STATE_CACHE["result"] = dict(resolved)
    return resolved

def _get_antigravity_search_roots():
    """Returns candidate root directories where Google Antigravity or Antigravity IDE may reside."""
    local_app = os.environ.get('LOCALAPPDATA', '')
    prog_files = os.environ.get('PROGRAMFILES', '')
    prog_x86 = os.environ.get('PROGRAMFILES(X86)', '')
    roots = []
    for base in (
        os.path.join(local_app, 'Programs', 'Antigravity') if local_app else '',
        os.path.join(local_app, 'Programs', 'Antigravity IDE') if local_app else '',
        os.path.join(local_app, 'Programs', 'Google', 'Antigravity') if local_app else '',
        os.path.join(prog_files, 'Antigravity') if prog_files else '',
        os.path.join(prog_files, 'Antigravity IDE') if prog_files else '',
        os.path.join(prog_files, 'Google', 'Antigravity') if prog_files else '',
        os.path.join(prog_x86, 'Antigravity') if prog_x86 else '',
        os.path.join(prog_x86, 'Antigravity IDE') if prog_x86 else '',
    ):
        if base and base not in roots:
            roots.append(base)
    return roots


def find_language_server_binary():
    """Finds installed language_server.exe binary path on Windows."""
    local_app = os.environ.get('LOCALAPPDATA', '')
    user_prof = os.environ.get('USERPROFILE', '')
    prog_files = os.environ.get('PROGRAMFILES', '')
    candidates = [
        os.path.join(local_app, 'Programs', 'Antigravity', 'resources', 'bin', 'language_server.exe'),
        os.path.join(user_prof, '.gemini', 'bin', 'language_server.exe'),
        os.path.join(user_prof, '.gemini', 'antigravity', 'bin', 'language_server.exe'),
        os.path.join(prog_files, 'Antigravity', 'resources', 'bin', 'language_server.exe'),
        os.path.join(local_app, 'Programs', 'Antigravity IDE', 'resources', 'bin', 'language_server.exe'),
        os.path.join(prog_files, 'Google', 'Antigravity', 'resources', 'bin', 'language_server.exe'),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    # Shallow search in Antigravity IDE / Antigravity folders while skipping heavy node_modules/locales trees
    for root_dir in _get_antigravity_search_roots():
        if os.path.isdir(root_dir):
            for r, dirs, files in os.walk(root_dir):
                dirs[:] = [d for d in dirs if d.lower() not in ('node_modules', 'locales', '.git', '__pycache__')]
                for fname in files:
                    fl = fname.lower()
                    if fl.startswith('language_server') and fl.endswith('.exe'):
                        return os.path.join(r, fname)
    return None


def _clean_reg_exe_path(raw_val: str) -> str:
    """Extracts an executable path from Windows DisplayIcon / App Paths values."""
    if not raw_val:
        return ""
    s = str(raw_val).strip()
    if s.startswith('"'):
        end_q = s.find('"', 1)
        if end_q > 1:
            return s[1:end_q]
    if ',' in s:
        s = s.split(',', 1)[0].strip()
    return s.strip('"').strip()


def _find_antigravity_registry_install():
    """Checks Windows Registry Uninstall & App Paths for an active Antigravity installation."""
    if os.name != 'nt':
        return None, None
    try:
        import winreg
    except Exception:
        return None, None

    app_path_keys = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\App Paths"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\App Paths"),
    )
    for root_hive, sub_base in app_path_keys:
        for exe_name in ("Antigravity.exe", "Antigravity IDE.exe", "agy.exe"):
            try:
                with winreg.OpenKey(root_hive, f"{sub_base}\\{exe_name}") as k:
                    val, _ = winreg.QueryValueEx(k, "")
                    exe_candidate = _clean_reg_exe_path(val)
                    if exe_candidate and os.path.isfile(exe_candidate) and "antigravityflow" not in exe_candidate.lower():
                        return exe_candidate, os.path.dirname(exe_candidate)
            except Exception:
                continue

    uninstall_roots = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for root_hive, sub_base in uninstall_roots:
        try:
            with winreg.OpenKey(root_hive, sub_base) as base_key:
                idx = 0
                while True:
                    try:
                        sub_name = winreg.EnumKey(base_key, idx)
                        idx += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(base_key, sub_name) as item_key:
                            try:
                                disp, _ = winreg.QueryValueEx(item_key, "DisplayName")
                            except Exception:
                                disp = ""
                            dl = str(disp).lower()
                            if "antigravity" not in dl or "antigravityflow" in dl:
                                continue

                            install_loc = ""
                            try:
                                install_loc, _ = winreg.QueryValueEx(item_key, "InstallLocation")
                            except Exception:
                                pass
                            install_loc = str(install_loc or "").strip().strip('"')

                            disp_icon = ""
                            try:
                                disp_icon, _ = winreg.QueryValueEx(item_key, "DisplayIcon")
                            except Exception:
                                pass
                            icon_exe = _clean_reg_exe_path(disp_icon)

                            if icon_exe and os.path.isfile(icon_exe) and "antigravityflow" not in icon_exe.lower() and "unins" not in os.path.basename(icon_exe).lower():
                                return icon_exe, (install_loc if install_loc and os.path.isdir(install_loc) else os.path.dirname(icon_exe))

                            if install_loc and os.path.isdir(install_loc) and "antigravityflow" not in install_loc.lower():
                                for rel in ("Antigravity.exe", "Antigravity IDE.exe", os.path.join("resources", "bin", "language_server.exe")):
                                    cand = os.path.join(install_loc, rel)
                                    if os.path.isfile(cand):
                                        return cand, install_loc
                    except Exception:
                        continue
        except Exception:
            continue
    return None, None


def detect_antigravity_installation(check_running_process: bool = True, refresh: bool = False) -> dict:
    """Detects whether Google Antigravity (App, IDE, CLI, or Language Server) is installed on the system."""
    local_app = os.environ.get('LOCALAPPDATA', '')
    prog_files = os.environ.get('PROGRAMFILES', '')
    prog_x86 = os.environ.get('PROGRAMFILES(X86)', '')

    now = time.monotonic()
    static_hit = None
    with _INSTALL_LOC_LOCK:
        cached = _INSTALL_LOC_CACHE.get("data")
        if cached and not refresh and (now - float(_INSTALL_LOC_CACHE.get("ts") or 0.0)) < 30.0:
            probe_path = cached.get("app_path") or cached.get("language_server_path") or cached.get("cli_path")
            if not probe_path or os.path.exists(probe_path):
                static_hit = dict(cached)

    if static_hit is not None:
        ls_path = static_hit.get("language_server_path")
        app_path = static_hit.get("app_path")
        cli_path = static_hit.get("cli_path")
        install_dir = static_hit.get("install_dir")
        source = static_hit.get("source")
    else:
        ls_path = find_language_server_binary()
        app_path = None
        cli_path = None
        install_dir = None
        source = None

        app_candidates = []
        for base, exe in (
            (os.path.join(local_app, 'Programs', 'Antigravity'), 'Antigravity.exe'),
            (os.path.join(local_app, 'Programs', 'Antigravity IDE'), 'Antigravity IDE.exe'),
            (os.path.join(local_app, 'Programs', 'Google', 'Antigravity'), 'Antigravity.exe'),
            (os.path.join(prog_files, 'Antigravity'), 'Antigravity.exe'),
            (os.path.join(prog_files, 'Antigravity IDE'), 'Antigravity IDE.exe'),
            (os.path.join(prog_files, 'Google', 'Antigravity'), 'Antigravity.exe'),
            (os.path.join(prog_x86, 'Antigravity'), 'Antigravity.exe'),
            (os.path.join(prog_x86, 'Antigravity IDE'), 'Antigravity IDE.exe'),
        ):
            if base and not base.startswith('\\'):
                app_candidates.append(os.path.join(base, exe))

        for cand in app_candidates:
            if cand and os.path.isfile(cand):
                app_path = cand
                install_dir = os.path.dirname(cand)
                source = "ide" if "antigravity ide" in cand.lower() else "desktop_app"
                break

        cli_candidates = [
            shutil.which("agy"),
            shutil.which("antigravity"),
            shutil.which("antigravity-ide"),
            os.path.join(local_app, "agy", "bin", "agy.exe") if local_app else "",
            os.path.join(local_app, "Microsoft", "WindowsApps", "agy.exe") if local_app else "",
            os.path.join(local_app, "Microsoft", "WindowsApps", "antigravity.exe") if local_app else "",
        ]
        for cand in cli_candidates:
            if cand and os.path.isfile(cand) and "antigravityflow" not in cand.lower():
                cli_path = cand
                if not install_dir:
                    install_dir = os.path.dirname(cand)
                if not source:
                    source = "cli"
                break

        if ls_path and not source:
            source = "language_server"
            if not install_dir:
                install_dir = os.path.dirname(ls_path)

        if not (app_path or ls_path or cli_path):
            reg_exe, reg_dir = _find_antigravity_registry_install()
            if reg_exe:
                app_path = reg_exe
                install_dir = reg_dir
                source = "registry"

        if app_path or ls_path or cli_path:
            with _INSTALL_LOC_LOCK:
                _INSTALL_LOC_CACHE["ts"] = time.monotonic()
                _INSTALL_LOC_CACHE["data"] = {
                    "language_server_path": ls_path,
                    "app_path": app_path,
                    "cli_path": cli_path,
                    "install_dir": install_dir,
                    "source": source,
                }

    running = False
    if check_running_process:
        # Fast path: check PIDs in hub_*.json before scanning the full OS process table
        try:
            for hub in _find_running_hub_servers():
                running = True
                if not source:
                    source = "running_process"
                break
        except Exception:
            pass
        if not running:
            try:
                for p in psutil.process_iter(['name']):
                    pname = (p.info.get('name') or '').lower()
                    if 'antigravityflow' in pname:
                        continue
                    if pname in ('antigravity.exe', 'antigravity ide.exe', 'agy.exe') or 'language_server' in pname:
                        pexe = ''
                        try:
                            pexe = p.exe() or ''
                        except Exception:
                            pass
                        if 'antigravityflow' in pexe.lower():
                            continue
                        running = True
                        if not source:
                            source = "running_process"
                        if not app_path and pexe and os.path.isfile(pexe):
                            if 'language_server' in pname:
                                ls_path = ls_path or pexe
                            else:
                                app_path = pexe
                            install_dir = install_dir or os.path.dirname(pexe)
                        break
            except Exception:
                pass

    installed = bool(app_path or ls_path or cli_path or running)
    return {
        "installed": installed,
        "running": running,
        "language_server_path": ls_path,
        "app_path": app_path,
        "cli_path": cli_path,
        "install_dir": install_dir,
        "source": source,
        "download_url": ANTIGRAVITY_DOWNLOAD_URL,
        "website_url": ANTIGRAVITY_WEBSITE_URL,
    }

def _kill_pid_tree_if_standalone(pid: int, expected_create_time: float = None):
    """Terminates standalone language_server spawned by AntigravityFlow (never touches Antigravity IDE's own LS or recycled PIDs)."""
    try:
        p = psutil.Process(int(pid))
        pname = (p.name() or '').lower()
        if 'language_server' not in pname:
            return
        if expected_create_time is not None:
            try:
                if abs(float(p.create_time()) - float(expected_create_time)) > 3.0:
                    return
            except Exception:
                return
        cmdline = ' '.join(p.cmdline() or []).lower()
        # Only kill standalone instances started without --host_bridge_url (not owned by Antigravity IDE/Desktop)
        if '--host_bridge_url' in cmdline:
            return
        for child in p.children(recursive=True):
            try:
                child.kill()
            except Exception:
                pass
        p.kill()
    except Exception:
        pass

def terminate_spawned_language_server():
    """Cleanly terminates the standalone language_server process and its children if launched by AntigravityFlow."""
    global _SPAWNED_LS_PROC, _SPAWNED_LS_PORT, _SPAWNED_LS_TOKEN
    if _SPAWNED_LS_PROC:
        try:
            if _SPAWNED_LS_PROC.stdin:
                try:
                    _SPAWNED_LS_PROC.stdin.close()
                except Exception:
                    pass
            try:
                _SPAWNED_LS_PROC.wait(timeout=0.8)
            except Exception:
                _kill_pid_tree_if_standalone(_SPAWNED_LS_PROC.pid)
                _SPAWNED_LS_PROC.terminate()
                _SPAWNED_LS_PROC.wait(timeout=0.8)
        except Exception:
            try:
                _SPAWNED_LS_PROC.kill()
            except Exception:
                pass
        _SPAWNED_LS_PROC = None
        _SPAWNED_LS_PORT = None
        _SPAWNED_LS_TOKEN = None

    # Also clean up cached standalone spawned_pid if still alive from earlier CLI worker
    for cache_file in _get_cache_paths():
        try:
            if os.path.exists(cache_file):
                with open(cache_file, "r", encoding="utf-8") as f:
                    data = json.load(f) or {}
                spid = data.get("spawned_pid")
                if spid:
                    _kill_pid_tree_if_standalone(spid, expected_create_time=data.get("spawned_create_time"))
                    data.pop("spawned_pid", None)
                    data.pop("spawned_create_time", None)
                    with open(cache_file, "w", encoding="utf-8") as fw:
                        json.dump(data, fw)
        except Exception:
            pass

def _read_asar_version(asar_path: str) -> str:
    """Reads version / ideVersion from resources/app.asar package.json or product.json."""
    try:
        with open(asar_path, "rb") as f:
            hdr = f.read(16)
            if len(hdr) < 16:
                return ""
            size_len, json_len = int.from_bytes(hdr[4:8], "little"), int.from_bytes(hdr[12:16], "little")
            if json_len <= 0 or json_len > 16 * 1024 * 1024:
                return ""
            meta = json.loads(f.read(json_len).decode("utf-8", errors="replace")) or {}
            files = meta.get("files") or {}
            data_offset = 8 + size_len
            for fname in ("product.json", "package.json"):
                ent = files.get(fname)
                if not isinstance(ent, dict) or "offset" not in ent or "size" not in ent:
                    continue
                sz = int(ent["size"])
                if sz <= 0 or sz > 512 * 1024:
                    continue
                f.seek(data_offset + int(ent["offset"]))
                raw_txt = f.read(sz).decode("utf-8", errors="replace")
                jstart = raw_txt.find("{")
                if jstart >= 0:
                    obj = json.loads(raw_txt[jstart:]) or {}
                    ver = obj.get("ideVersion") or obj.get("version")
                    if ver:
                        return str(ver).strip()
    except Exception:
        pass
    return ""


def _read_pe_file_version(exe_path: str) -> str:
    """Reads Major.Minor.Patch from a Windows PE executable's VS_FIXEDFILEINFO."""
    if os.name != "nt" or not exe_path or not os.path.isfile(exe_path):
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        ver_dll = ctypes.windll.version
        dummy = wintypes.DWORD(0)
        size = ver_dll.GetFileVersionInfoSizeW(exe_path, ctypes.byref(dummy))
        if not size:
            return ""
        buf = ctypes.create_string_buffer(size)
        if not ver_dll.GetFileVersionInfoW(exe_path, 0, size, buf):
            return ""
        lp_buf = ctypes.c_void_p()
        pu_len = wintypes.UINT(0)
        if not ver_dll.VerQueryValueW(buf, "\\", ctypes.byref(lp_buf), ctypes.byref(pu_len)):
            return ""
        # VS_FIXEDFILEINFO: dwSignature (0xFEEF04BD) at offset 0, dwFileVersionMS at 8, dwFileVersionLS at 12
        fixed = (ctypes.c_uint32 * 4).from_address(lp_buf.value)
        if fixed[0] != 0xFEEF04BD:
            return ""
        ms, ls = fixed[2], fixed[3]
        major, minor, patch = (ms >> 16) & 0xFFFF, ms & 0xFFFF, (ls >> 16) & 0xFFFF
        if major or minor or patch:
            return f"{major}.{minor}.{patch}"
    except Exception:
        pass
    return ""


def _get_installed_antigravity_version() -> str:
    """Detects installed Antigravity desktop/IDE version accurately (asar & PE first, registry last)."""
    roots = list(_get_antigravity_search_roots())
    # Prioritize non-IDE Antigravity Hub install dir if present, or derive root from language_server binary
    ls_bin = find_language_server_binary()
    if ls_bin:
        ls_root = os.path.dirname(os.path.dirname(os.path.dirname(ls_bin)))
        if ls_root and ls_root not in roots:
            roots.insert(0, ls_root)

    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for rel in (
            os.path.join("resources", "app", "product.json"),
            os.path.join("resources", "app", "package.json"),
        ):
            jp = os.path.join(root, rel)
            if os.path.isfile(jp):
                try:
                    with open(jp, "r", encoding="utf-8") as f:
                        pj = json.load(f) or {}
                    ver = pj.get("ideVersion") or pj.get("version")
                    if ver:
                        return str(ver).strip()
                except Exception:
                    pass
        asar_p = os.path.join(root, "resources", "app.asar")
        if os.path.isfile(asar_p):
            asar_ver = _read_asar_version(asar_p)
            if asar_ver:
                return asar_ver
        for exe_name in ("Antigravity.exe", "Antigravity IDE.exe"):
            pe_ver = _read_pe_file_version(os.path.join(root, exe_name))
            if pe_ver:
                return pe_ver

    if os.name == "nt":
        try:
            import winreg
            for root_hive, sub_base in (
                (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            ):
                try:
                    with winreg.OpenKey(root_hive, sub_base) as base_key:
                        idx = 0
                        while True:
                            try:
                                sub_name = winreg.EnumKey(base_key, idx)
                                idx += 1
                            except OSError:
                                break
                            try:
                                with winreg.OpenKey(base_key, sub_name) as item_key:
                                    disp, _ = winreg.QueryValueEx(item_key, "DisplayName")
                                    dl = str(disp).lower()
                                    if "antigravity" in dl and "antigravityflow" not in dl:
                                        try:
                                            dv, _ = winreg.QueryValueEx(item_key, "DisplayVersion")
                                            if dv:
                                                return str(dv).strip()
                                        except Exception:
                                            pass
                                        m = re.search(r"(\d+\.\d+(?:\.\d+)?)", str(disp))
                                        if m:
                                            return m.group(1)
                            except Exception:
                                continue
                except Exception:
                    continue
        except Exception:
            pass
    return "2.41.1"


def _pick_ephemeral_port(fallback_start: int = 57071) -> int:
    """Binds port 0 on loopback to select a collision-free ephemeral port."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])
            if port > 0:
                return port
    except Exception:
        pass
    return find_available_port(start_port=fallback_start)


def _get_isolated_ls_gemini_dir() -> str:
    """Returns AntigravityFlow's isolated Gemini directory so standalone LS never collides with Antigravity Desktop."""
    base_dir = os.path.join(db.DATA_DIR, "ls_gemini")
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return base_dir


def start_language_server_process():
    """Auto-launches an isolated standalone language_server.exe over loopback HTTP when no native Hub is running.
    Uses a separate --gemini_dir and --app_data_dir so it never writes hub_*.json into ~/.gemini/antigravity/daemon
    or collides with Antigravity Desktop's SQLite DBs/state files, while still sharing OS Unified Login auth."""
    global _SPAWNED_LS_PROC, _SPAWNED_LS_PORT, _SPAWNED_LS_TOKEN
    ls_bin = find_language_server_binary()
    if not ls_bin:
        _log("[LLM Refiner] Notice: language_server.exe binary not found in standard paths.")
        return None
    try:
        csrf_token = str(uuid.uuid4())
        chosen_port = _pick_ephemeral_port()
        ide_version = _get_installed_antigravity_version()
        isolated_gemini = _get_isolated_ls_gemini_dir()
        cmd = [
            ls_bin,
            "--standalone",
            "--override_ide_name", "antigravity",
            "--subclient_type", "hub",
            "--override_ide_version", ide_version,
            "--override_user_agent_name", "antigravity",
            "--http_server_port", str(chosen_port),
            "--https_server_port", "0",
            "--csrf_token", csrf_token,
            "--gemini_dir", isolated_gemini,
            "--app_data_dir", "antigravity-flow-ls",
            "--api_server_url", "https://generativelanguage.googleapis.com",
            "--cloud_code_endpoint", "https://daily-cloudcode-pa.googleapis.com",
            "--disable_telemetry=true",
            "--use_local_chrome=false",
            "--max_num_tracked_workspaces=2",
            "--limit_go_max_procs=2",
            "--exit_on_stdin_close=true",
        ]
        ls_env = os.environ.copy()
        ls_env.setdefault("GOGC", "50")
        ls_env.setdefault("GOMEMLIMIT", "128MiB")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            env=ls_env,
        )
        set_server_scheme(chosen_port, "http")
        _SPAWNED_LS_PROC = proc
        _SPAWNED_LS_PORT = chosen_port
        _SPAWNED_LS_TOKEN = csrf_token
        _log(f"[LLM Refiner] Auto-started isolated language_server.exe (PID: {proc.pid}, ver: {ide_version}) on http://127.0.0.1:{chosen_port}")
        return proc
    except Exception as e:
        _log(f"[LLM Refiner] Notice: Could not auto-start language_server: {e}")
        return None

def _parse_grpc_web_unary_body(raw: bytes) -> tuple:
    """Decodes all gRPC-Web length-prefixed data frames (0x00) and trailer frames (0x80) safely."""
    import urllib.parse

    merged: dict = {}
    trailer_gs = None
    trailer_gm = ""
    if not raw:
        return merged, trailer_gs, trailer_gm

    # Plain JSON fallback if response isn't framed
    if len(raw) >= 2 and raw.lstrip().startswith(b"{"):
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace"))
            if isinstance(obj, dict):
                return obj, None, ""
        except Exception:
            pass

    pos = 0
    n = len(raw)
    resp_str_parts = []
    resp_dict = None
    think_parts = []
    tool_calls = []

    while pos + 5 <= n:
        flag = raw[pos]
        length = int.from_bytes(raw[pos + 1:pos + 5], "big")
        pos += 5
        if length < 0 or pos + length > n:
            break
        payload = raw[pos:pos + length]
        pos += length
        if flag == 0:
            try:
                obj = json.loads(payload.decode("utf-8", errors="replace"))
            except Exception:
                obj = None
            if isinstance(obj, dict):
                rval = obj.get("response")
                if isinstance(rval, str):
                    if rval:
                        resp_str_parts.append(rval)
                elif isinstance(rval, dict):
                    if resp_dict is None:
                        resp_dict = dict(rval)
                    else:
                        resp_dict.update(rval)
                elif rval is not None:
                    merged["response"] = rval

                tval = obj.get("thinking")
                if isinstance(tval, str) and tval:
                    think_parts.append(tval)

                if isinstance(obj.get("toolCalls"), list) and obj["toolCalls"]:
                    tool_calls.extend(obj["toolCalls"])
                for k, v in obj.items():
                    if k not in ("response", "thinking", "toolCalls") and v not in (None, "", [], {}):
                        merged[k] = v
                    elif k not in merged:
                        merged[k] = v
        elif flag == 0x80:
            trailer_txt = payload.decode("utf-8", errors="replace")
            for line in trailer_txt.replace("\r\n", "\n").split("\n"):
                if ":" not in line:
                    continue
                k, val = line.split(":", 1)
                kl = k.strip().lower()
                v = val.strip()
                if kl == "grpc-status":
                    trailer_gs = v
                elif kl == "grpc-message":
                    try:
                        trailer_gm = urllib.parse.unquote(v) if "%" in v else v
                    except Exception:
                        trailer_gm = v

    if resp_dict is not None:
        merged["response"] = resp_dict
    elif resp_str_parts:
        merged["response"] = "".join(resp_str_parts)
    if think_parts:
        merged["thinking"] = "".join(think_parts)
    if tool_calls:
        merged["toolCalls"] = tool_calls
    return merged, trailer_gs, trailer_gm


def _post_grpc_json(port: int, csrf_token: str, method: str, payload: dict = None, timeout: float = 1.5, scheme: str = None) -> tuple:
    """Executes gRPC-web+json POST via keep-alive pool returning (ok: bool, grpc_status: str|None, data: dict)."""
    _TLS_LOCAL.last_grpc_message = ""
    if not port or not csrf_token:
        return False, "missing_creds", {}
    try:
        body_bytes = make_grpc_web_frame(json.dumps(payload or {}).encode("utf-8"))
        if scheme is not None:
            status, gs, gm, raw = _grpc_web_post(port, csrf_token, method, body_bytes, timeout=timeout, scheme=scheme)
        else:
            status, gs, gm, raw = _grpc_web_post(port, csrf_token, method, body_bytes, timeout=timeout)
        parsed, t_gs, t_gm = _parse_grpc_web_unary_body(raw)
        if gs in (None, "", "0") and t_gs not in (None, "", "0"):
            gs = t_gs
        _TLS_LOCAL.last_grpc_message = str(gm or t_gm or "")
        if status != 200 or gs in ("16", "7"):
            return False, gs or str(status), {}
        if gs is not None and gs not in ("0", ""):
            return False, gs, {}
        if isinstance(parsed, dict) and (parsed or len(raw) >= 5):
            return True, gs, parsed
        return False, "empty", {}
    except Exception as e:
        _TLS_LOCAL.last_grpc_message = str(e)
        return False, str(e), {}


def _probe_https_port(port: int, csrf_token: str, timeout: float = 0.6, scheme: str = None) -> bool:
    """Verifies BOTH transport responsiveness (HTTP or HTTPS) and CSRF token authentication on the language server."""
    if scheme is not None:
        set_server_scheme(port, scheme)
    eff_scheme = "http" if str(scheme or get_server_scheme(port)).lower() in ("http", "ws") else "https"
    ok, _gs, data = _post_grpc_json(port, csrf_token, "GetUserStatus", {}, timeout=timeout)
    if ok and isinstance(data, dict):
        set_server_scheme(port, eff_scheme)
        return True
    if scheme is None and _gs and str(_gs) not in ("16", "7", "missing_creds"):
        low_err = str(_gs).lower()
        if any(k in low_err for k in ("ssl", "tls", "wrong_version", "badstatusline", "bad status", "eof", "reset", "handshake")):
            alt = "http" if eff_scheme == "https" else "https"
            ok_alt, _gs_alt, data_alt = _post_grpc_json(port, csrf_token, "GetUserStatus", {}, timeout=timeout, scheme=alt)
            if ok_alt and isinstance(data_alt, dict):
                set_server_scheme(port, alt)
                return True
    return False


def _probe_live_auth_on_server(port: int, csrf_token: str, timeout: float = 1.5, scheme: str = None) -> dict:
    """Queries live HasAuthToken, GetAuthStatus, and GetUserStatus concurrently on pooled keep-alive sockets."""
    if scheme is not None:
        set_server_scheme(port, scheme)
    eff_scheme = "http" if str(scheme or get_server_scheme(port)).lower() in ("http", "ws") else "https"

    def _submit_auth_rpc(method: str):
        def _run():
            _TLS_LOCAL.last_grpc_message = ""
            if scheme is not None:
                res = _post_grpc_json(port, csrf_token, method, {}, timeout, eff_scheme)
            else:
                res = _post_grpc_json(port, csrf_token, method, {}, timeout)
            return res, str(getattr(_TLS_LOCAL, "last_grpc_message", "") or "")
        return _PROBE_POOL.submit(_run)

    fut_us = _submit_auth_rpc("GetUserStatus")
    fut_as = _submit_auth_rpc("GetAuthStatus")
    fut_ht = _submit_auth_rpc("HasAuthToken")
    try:
        (ok_us, gs_us, us_data), gm_us = fut_us.result(timeout=timeout + 0.5)
    except Exception:
        ok_us, gs_us, us_data, gm_us = False, "timeout", {}, ""
    try:
        (ok_as, _gs_as, as_data), gm_as = fut_as.result(timeout=timeout + 0.5)
    except Exception:
        ok_as, as_data, gm_as = False, {}, ""
    try:
        (ok_ht, _gs_ht, ht_data), gm_ht = fut_ht.result(timeout=timeout + 0.5)
    except Exception:
        ok_ht, ht_data, gm_ht = False, {}, ""

    user_status = (us_data.get("userStatus") or {}) if (ok_us and isinstance(us_data, dict)) else {}
    auth_res = (as_data.get("authResult") or {}) if (ok_as and isinstance(as_data, dict)) else {}
    has_valid_auth = auth_res.get("hasValidAuth") if isinstance(auth_res, dict) and "hasValidAuth" in auth_res else None
    has_token = ht_data.get("hasToken") if (ok_ht and isinstance(ht_data, dict) and "hasToken" in ht_data) else None
    supports_unified = bool(ht_data.get("supportsUnifiedLogin", False)) if isinstance(ht_data, dict) else False
    unified = bool(
        (isinstance(ht_data, dict) and ht_data.get("unified"))
        or (isinstance(auth_res, dict) and auth_res.get("unified"))
    )

    combined_gm = f"{gm_us} {gm_as} {gm_ht}".lower()
    # A stale/mismatched local CSRF token (e.g. after Antigravity restarts) returns gRPC 16 too —
    # never mistake that for the user being signed out of their Google account.
    csrf_rejected = ("csrf" in combined_gm) and not (ok_us or ok_as or ok_ht)

    email = str(user_status.get("email") or "").strip()
    name = str(user_status.get("name") or "").strip()
    authenticated = bool(
        ok_us
        and (has_valid_auth is not False)
        and (has_token is not False)
        and (email or name)
    )
    explicit_signed_out = bool(
        not csrf_rejected
        and (
            (has_valid_auth is False)
            or (has_token is False)
            or (str(gs_us) == "16")
        )
    )
    return {
        "reachable": bool((ok_us or ok_as or ok_ht) and not csrf_rejected),
        "grpc_status": gs_us,
        "grpc_message": gm_us,
        "csrf_rejected": csrf_rejected,
        "authenticated": authenticated,
        "explicit_signed_out": explicit_signed_out,
        "has_valid_auth": has_valid_auth,
        "has_token": has_token,
        "unified": unified,
        "supports_unified_login": supports_unified,
        "email": email,
        "name": name,
        "scheme": eff_scheme,
        "user_status": user_status if authenticated else {},
    }


def _is_safe_oauth_url(url: str) -> bool:
    """Allows only valid HTTPS OAuth authorization URLs with no control characters."""
    raw = str(url or "").strip()
    if not raw or any(ch in raw for ch in ("\r", "\n", "\t", " ")):
        return False
    try:
        from urllib.parse import urlparse
        parsed = urlparse(raw)
        return parsed.scheme == "https" and bool(parsed.netloc) and len(raw) <= 4096
    except Exception:
        return False


def _public_login_state_locked() -> dict:
    """Returns non-secret login session status safe for HTTP/IPC/renderer exposure."""
    return {
        "success": _LOGIN_STATE["phase"] not in ("error",),
        "active": bool(_LOGIN_STATE["active"]),
        "phase": str(_LOGIN_STATE["phase"] or "idle"),
        "authUrl": str(_LOGIN_STATE["auth_url"] or ""),
        "mode": str(_LOGIN_STATE["mode"] or ""),
        "error": str(_LOGIN_STATE["error"] or ""),
        "email": str(_LOGIN_STATE["email"] or ""),
        "name": str(_LOGIN_STATE["name"] or ""),
    }


def _mode_enum_to_str(raw_mode) -> str:
    m = str(raw_mode or "").strip().upper()
    if m in ("2", "LOGIN_SESSION_MODE_AUTH_CODE", "AUTH_CODE"):
        return "auth_code"
    if m in ("1", "LOGIN_SESSION_MODE_LOOPBACK", "LOOPBACK"):
        return "loopback"
    return ""


def _clear_signed_out_cache():
    _LS_SIGNED_OUT_CACHE["confirmed"] = False
    _LS_SIGNED_OUT_CACHE["ts"] = 0.0
    _LS_SIGNED_OUT_CACHE["vscdb_sig"] = None
    _LS_SIGNED_OUT_CACHE["hub_sig"] = None


def start_antigravity_login(use_auth_code: bool = False) -> dict:
    """Starts Antigravity's official local OAuth Login RPC (no Antigravity UI launch required).
    Works whether Antigravity Desktop is open (Hub) or closed (isolated standalone LS)."""
    with _LOGIN_LOCK:
        if _LOGIN_STATE["active"] and _LOGIN_STATE["phase"] in ("starting", "waiting_browser", "auth_code"):
            return _public_login_state_locked()
        _LOGIN_STATE["gen"] += 1
        gen = _LOGIN_STATE["gen"]
        _LOGIN_STATE.update({
            "active": True,
            "phase": "starting",
            "auth_url": "",
            "mode": "",
            "error": "",
            "email": "",
            "name": "",
            "port": None,
            "scheme": "http",
            "csrf_token": "",
        })

    _clear_signed_out_cache()
    port, csrf_token, meta = discover_server_with_meta(
        raise_on_error=False,
        auto_start=True,
        ignore_signed_out_cache=True,
    )
    if not port or not csrf_token:
        ag_info = detect_antigravity_installation(check_running_process=False)
        err_msg = (
            f"Google Antigravity is required before signing in. Install it from {ANTIGRAVITY_DOWNLOAD_URL}."
            if not ag_info.get("installed")
            else "Could not start Antigravity's local sign-in service. Please try again."
        )
        with _LOGIN_LOCK:
            if _LOGIN_STATE["gen"] == gen:
                _LOGIN_STATE["active"] = False
                _LOGIN_STATE["phase"] = "error"
                _LOGIN_STATE["error"] = err_msg
            return _public_login_state_locked()

    eff_scheme = (meta or {}).get("scheme") or get_server_scheme(port)
    set_server_scheme(port, eff_scheme)

    # Check if server already has an active authenticated session
    pre_auth = _probe_live_auth_on_server(port, csrf_token, timeout=1.5, scheme=eff_scheme)
    if pre_auth.get("authenticated") and (pre_auth.get("email") or pre_auth.get("name")):
        with _LOGIN_LOCK:
            if _LOGIN_STATE["gen"] == gen:
                _LOGIN_STATE.update({
                    "active": False,
                    "phase": "success",
                    "email": pre_auth.get("email") or "",
                    "name": pre_auth.get("name") or "",
                    "error": "",
                })
            return _public_login_state_locked()

    # Check Unified Login capability via HasAuthToken
    supports_unified = bool(pre_auth.get("supports_unified_login"))
    if not supports_unified:
        ok_ht, _gs_ht, ht_data = _post_grpc_json(port, csrf_token, "HasAuthToken", {}, timeout=1.5, scheme=eff_scheme)
        if ok_ht and isinstance(ht_data, dict):
            supports_unified = bool(ht_data.get("supportsUnifiedLogin", False))

    with _LOGIN_LOCK:
        if _LOGIN_STATE["gen"] != gen:
            return _public_login_state_locked()
        _LOGIN_STATE["port"] = int(port)
        _LOGIN_STATE["scheme"] = eff_scheme
        _LOGIN_STATE["csrf_token"] = str(csrf_token)

    login_payload = {"unified": True} if supports_unified else {}

    def _login_worker():
        try:
            ok_l, gs_l, data_l = _post_grpc_json(port, csrf_token, "Login", login_payload, timeout=300.0, scheme=eff_scheme)
            gm_l = str(getattr(_TLS_LOCAL, "last_grpc_message", "") or "")
        except Exception as exc:
            ok_l, gs_l, data_l, gm_l = False, "error", {}, str(exc)

        with _LOGIN_LOCK:
            if _LOGIN_STATE["gen"] != gen:
                return

        auth_res = (data_l.get("authResult") or {}) if isinstance(data_l, dict) else {}
        valid = bool(ok_l and (auth_res.get("hasValidAuth") is not False))
        if valid:
            _clear_signed_out_cache()
            post_auth = _probe_live_auth_on_server(port, csrf_token, timeout=3.0, scheme=eff_scheme)
            if not post_auth.get("authenticated") and auth_res.get("hasValidAuth") is True:
                time.sleep(0.35)
                post_auth = _probe_live_auth_on_server(port, csrf_token, timeout=3.0, scheme=eff_scheme)
            with _LOGIN_LOCK:
                if _LOGIN_STATE["gen"] == gen:
                    _LOGIN_STATE.update({
                        "active": False,
                        "phase": "success",
                        "email": post_auth.get("email") or "",
                        "name": post_auth.get("name") or "",
                        "error": "",
                    })
            return

        with _LOGIN_LOCK:
            if _LOGIN_STATE["gen"] == gen and _LOGIN_STATE["phase"] != "canceled":
                _LOGIN_STATE["active"] = False
                _LOGIN_STATE["phase"] = "error"
                _LOGIN_STATE["error"] = gm_l or f"Sign-in was not completed (status={gs_l})."

    threading.Thread(target=_login_worker, daemon=True, name="AntigravityLogin").start()

    # Poll GetLoginSession briefly so the caller immediately gets the official Google OAuth URL
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        with _LOGIN_LOCK:
            if _LOGIN_STATE["gen"] != gen or not _LOGIN_STATE["active"]:
                return _public_login_state_locked()
        ok_s, _gs_s, sess_data = _post_grpc_json(port, csrf_token, "GetLoginSession", {}, timeout=1.2, scheme=eff_scheme)
        if ok_s and isinstance(sess_data, dict):
            raw_url = str(sess_data.get("authUrl") or "").strip()
            safe_url = raw_url if _is_safe_oauth_url(raw_url) else ""
            mode_str = _mode_enum_to_str(sess_data.get("mode"))
            if sess_data.get("active") or safe_url:
                with _LOGIN_LOCK:
                    if _LOGIN_STATE["gen"] == gen and _LOGIN_STATE["active"]:
                        if safe_url:
                            _LOGIN_STATE["auth_url"] = safe_url
                        if mode_str:
                            _LOGIN_STATE["mode"] = mode_str
                        _LOGIN_STATE["phase"] = "auth_code" if mode_str == "auth_code" else "waiting_browser"
                if safe_url:
                    break
        time.sleep(0.18)

    if use_auth_code:
        return switch_antigravity_login_to_auth_code()

    with _LOGIN_LOCK:
        return _public_login_state_locked()


def get_antigravity_login_status() -> dict:
    """Polls active in-app login state (updates authUrl/mode from GetLoginSession if still waiting)."""
    with _LOGIN_LOCK:
        snap_active = bool(_LOGIN_STATE["active"])
        snap_gen = int(_LOGIN_STATE["gen"])
        snap_port = _LOGIN_STATE["port"]
        snap_scheme = _LOGIN_STATE["scheme"]
        snap_tok = _LOGIN_STATE["csrf_token"]
        if not snap_active or not snap_port or not snap_tok:
            return _public_login_state_locked()

    ok_s, _gs_s, sess_data = _post_grpc_json(snap_port, snap_tok, "GetLoginSession", {}, timeout=1.0, scheme=snap_scheme)
    if ok_s and isinstance(sess_data, dict):
        raw_url = str(sess_data.get("authUrl") or "").strip()
        safe_url = raw_url if _is_safe_oauth_url(raw_url) else ""
        mode_str = _mode_enum_to_str(sess_data.get("mode"))
        with _LOGIN_LOCK:
            if _LOGIN_STATE["gen"] == snap_gen and _LOGIN_STATE["active"]:
                if safe_url:
                    _LOGIN_STATE["auth_url"] = safe_url
                if mode_str:
                    _LOGIN_STATE["mode"] = mode_str
                    if mode_str == "auth_code":
                        _LOGIN_STATE["phase"] = "auth_code"
                    elif _LOGIN_STATE["phase"] == "starting":
                        _LOGIN_STATE["phase"] = "waiting_browser"
                elif safe_url and _LOGIN_STATE["phase"] == "starting":
                    _LOGIN_STATE["phase"] = "waiting_browser"
            return _public_login_state_locked()

    with _LOGIN_LOCK:
        return _public_login_state_locked()


def switch_antigravity_login_to_auth_code() -> dict:
    """Switches an active loopback OAuth session to manual auth-code paste mode."""
    with _LOGIN_LOCK:
        gen = int(_LOGIN_STATE["gen"])
        port = _LOGIN_STATE["port"]
        scheme = _LOGIN_STATE["scheme"]
        tok = _LOGIN_STATE["csrf_token"]
        active = bool(_LOGIN_STATE["active"])
        if not active or not port or not tok:
            return _public_login_state_locked()

    ok, _gs, data = _post_grpc_json(port, tok, "SwitchLoginToAuthCode", {"openBrowser": False}, timeout=3.0, scheme=scheme)
    gm = str(getattr(_TLS_LOCAL, "last_grpc_message", "") or "")
    with _LOGIN_LOCK:
        if _LOGIN_STATE["gen"] != gen:
            return _public_login_state_locked()
        if ok and isinstance(data, dict):
            raw_url = str(data.get("authUrl") or "").strip()
            if _is_safe_oauth_url(raw_url):
                _LOGIN_STATE["auth_url"] = raw_url
            _LOGIN_STATE["mode"] = "auth_code"
            _LOGIN_STATE["phase"] = "auth_code"
            _LOGIN_STATE["error"] = ""
        else:
            res = _public_login_state_locked()
            res["success"] = False
            res["error"] = gm or "Could not switch to auth code mode."
            return res
        return _public_login_state_locked()


def submit_antigravity_login_auth_code(code: str) -> dict:
    """Submits a pasted OAuth authorization code to the active LanguageServerService login session."""
    clean_code = str(code or "").strip()
    if not clean_code or len(clean_code) > 4096:
        return {"success": False, "accepted": False, "error": "Please paste a valid authorization code."}
    with _LOGIN_LOCK:
        port = _LOGIN_STATE["port"]
        scheme = _LOGIN_STATE["scheme"]
        tok = _LOGIN_STATE["csrf_token"]
        active = bool(_LOGIN_STATE["active"])
        if not active or not port or not tok:
            return {"success": False, "accepted": False, "error": "No active sign-in session. Click Sign In first."}

    ok, _gs, data = _post_grpc_json(port, tok, "SubmitLoginAuthCode", {"code": clean_code}, timeout=10.0, scheme=scheme)
    gm = str(getattr(_TLS_LOCAL, "last_grpc_message", "") or "")
    accepted = bool(ok and isinstance(data, dict) and data.get("accepted"))
    retry_err = str((data or {}).get("retryError") or "") if isinstance(data, dict) else ""
    with _LOGIN_LOCK:
        state = _public_login_state_locked()
    state["accepted"] = accepted
    if not accepted:
        state["success"] = False
        state["error"] = retry_err or gm or "Authorization code was not accepted. Try again."
    return state


def cancel_antigravity_login() -> dict:
    """Cancels an in-progress Antigravity OAuth login session cleanly."""
    with _LOGIN_LOCK:
        port = _LOGIN_STATE["port"]
        scheme = _LOGIN_STATE["scheme"]
        tok = _LOGIN_STATE["csrf_token"]
        _LOGIN_STATE["gen"] += 1
        _LOGIN_STATE["active"] = False
        _LOGIN_STATE["phase"] = "canceled"
        _LOGIN_STATE["auth_url"] = ""
        _LOGIN_STATE["mode"] = ""
        _LOGIN_STATE["error"] = ""
        _LOGIN_STATE["port"] = None
        _LOGIN_STATE["csrf_token"] = ""
        res = _public_login_state_locked()

    if port and tok:
        try:
            _post_grpc_json(port, tok, "CancelLogin", {}, timeout=2.0, scheme=scheme)
        except Exception:
            pass
    return res


def launch_antigravity_app() -> dict:
    """Opens Google Antigravity desktop app cleanly, falling back to protocol URI or download website."""
    info = detect_antigravity_installation(check_running_process=False)
    target = info.get("app_path") or info.get("cli_path")
    if target and os.path.isfile(target):
        try:
            flags = 0
            if os.name == "nt":
                flags = (
                    getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
                    | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                    | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                )
            subprocess.Popen(
                [target],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
                close_fds=True,
            )
            return {"success": True, "launched": target}
        except Exception as e:
            _log(f"[AntigravityLaunch] Could not start {target}: {e}")
    if os.name == "nt":
        try:
            os.startfile("antigravity://")
            return {"success": True, "launched": "antigravity://"}
        except Exception:
            pass
    return {"success": False, "installed": bool(info.get("installed")), "downloadUrl": ANTIGRAVITY_DOWNLOAD_URL}


def _find_running_hub_servers():
    """Finds live Antigravity Desktop/IDE Hub language_server instances fast and PID-reuse-safely.
    Supports both HTTP-only (Antigravity 2.43+ httpsPort=0, httpPort>0) and legacy HTTPS hubs,
    skipping stale hub_*.json files older than the live process create_time in O(live_LS) reads."""
    live_ls_map = {}
    try:
        # Request only (pid, name) during table snapshot; fetching create_time/cmdline on all 300+ OS
        # processes adds ~800ms of OpenProcess overhead on Windows.
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                pname = (proc.info.get("name") or "").lower()
                if "language_server" not in pname:
                    continue
                ct = float(proc.info.get("create_time") if "create_time" in proc.info else proc.create_time())
                cmd = " ".join(proc.cmdline() or [])
                live_ls_map[int(proc.info["pid"])] = {
                    "create_time": ct,
                    "is_host_bridge": "--host_bridge_url" in cmd.lower(),
                    "is_isolated_flow": "antigravity-flow-ls" in cmd.lower(),
                }
            except Exception:
                continue
    except Exception:
        return []

    if not live_ls_map:
        return []

    min_create_ts = min(info["create_time"] for info in live_ls_map.values()) - 5.0
    user_prof = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    daemon_dirs = (
        os.path.join(user_prof, ".gemini", "antigravity", "daemon"),
        os.path.join(user_prof, ".gemini", "antigravity-ide", "daemon"),
    )

    hub_files = []
    for ddir in daemon_dirs:
        if not ddir or not os.path.isdir(ddir):
            continue
        try:
            with os.scandir(ddir) as it:
                for ent in it:
                    name = ent.name
                    if not (name.startswith("hub_") and name.endswith(".json")):
                        continue
                    try:
                        mt = ent.stat().st_mtime
                    except OSError:
                        continue
                    # Any hub_*.json written before the oldest running language_server started is guaranteed stale
                    if mt >= min_create_ts:
                        hub_files.append((mt, ent.path))
        except Exception:
            continue

    hub_files.sort(key=lambda pair: pair[0], reverse=True)
    best_by_pid = {}
    for mtime, fpath in hub_files:
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            pid = int(data.get("pid") or 0)
            info = live_ls_map.get(pid)
            if not info or info.get("is_isolated_flow"):
                continue
            # Guard against Windows PID recycling matching an older dead server's discovery file
            if mtime < (info["create_time"] - 5.0):
                continue
            csrf_token = str(data.get("csrfToken") or "").strip()
            if not csrf_token:
                continue
            https_port = int(data.get("httpsPort") or 0)
            http_port = int(data.get("httpPort") or 0)
            if https_port <= 0 and http_port <= 0:
                continue
            if https_port > 0:
                primary_port, primary_scheme = https_port, "https"
                alt_endpoints = [("http", http_port)] if http_port > 0 else []
            else:
                primary_port, primary_scheme = http_port, "http"
                alt_endpoints = []
            set_server_scheme(primary_port, primary_scheme)
            for alt_s, alt_p in alt_endpoints:
                set_server_scheme(alt_p, alt_s)
            prev = best_by_pid.get(pid)
            if prev is None or mtime > prev["mtime"]:
                best_by_pid[pid] = {
                    "pid": pid,
                    "port": primary_port,
                    "scheme": primary_scheme,
                    "http_port": http_port,
                    "https_port": https_port,
                    "alt_endpoints": alt_endpoints,
                    "csrf_token": csrf_token,
                    "is_host_bridge": bool(info["is_host_bridge"]),
                    "mtime": mtime,
                }
        except Exception:
            continue

    hub_candidates = list(best_by_pid.values())
    # Prefer live Antigravity Desktop/IDE host-bridge Hubs first, newest first
    hub_candidates.sort(key=lambda x: (1 if x["is_host_bridge"] else 0, x["mtime"]), reverse=True)
    return hub_candidates


def _is_loopback_tcp_open(port: int, timeout: float = 0.08) -> bool:
    """Sub-millisecond TCP loopback check before doing a full HTTP/TLS handshake."""
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _probe_first_reachable_port(ports: list, csrf_token: str, timeout: float = 0.45, scheme_map: dict = None):
    """Concurrently filters open loopback ports and verifies CSRF auth, preserving port priority order.
    Returns (port, scheme) or (None, None) when called with scheme_map, or port|None when scheme_map is None."""
    if not ports:
        return (None, None) if scheme_map is not None else None
    unique_ports = []
    seen = set()
    for p in ports:
        try:
            pi = int(p)
        except Exception:
            continue
        if pi > 0 and pi not in seen:
            seen.add(pi)
            unique_ports.append(pi)
    if not unique_ports:
        return (None, None) if scheme_map is not None else None

    def _probe_port(port_val: int):
        hint_scheme = scheme_map.get(port_val) if isinstance(scheme_map, dict) else None
        if _probe_https_port(port_val, csrf_token, timeout=timeout, scheme=hint_scheme):
            return port_val, get_server_scheme(port_val)
        return None

    if len(unique_ports) == 1:
        hit = _probe_port(unique_ports[0])
        if scheme_map is not None:
            return hit if hit else (None, None)
        return hit[0] if hit else None

    tcp_futures = {p: _PROBE_POOL.submit(_is_loopback_tcp_open, p, 0.08) for p in unique_ports}
    open_ports = []
    for p in unique_ports:
        try:
            if tcp_futures[p].result(timeout=0.15):
                open_ports.append(p)
        except Exception:
            pass
    if not open_ports:
        return (None, None) if scheme_map is not None else None
    if len(open_ports) == 1:
        hit = _probe_port(open_ports[0])
        if scheme_map is not None:
            return hit if hit else (None, None)
        return hit[0] if hit else None

    probe_futures = {p: _PROBE_POOL.submit(_probe_port, p) for p in open_ports}
    for p in open_ports:
        try:
            hit = probe_futures[p].result(timeout=timeout + 0.25)
            if hit:
                return hit if scheme_map is not None else hit[0]
        except Exception:
            pass
    return (None, None) if scheme_map is not None else None


def _probe_running_servers(return_meta: bool = False):
    """Finds the authoritative live Antigravity language_server (Hub first, isolated standalone second).
    Never kills a live authenticated Hub or Unified Login standalone server because of stale state.vscdb rows."""
    local_auth = get_antigravity_local_auth_state()
    local_fp = local_auth.get("fingerprint") or ""

    def _ret(p, tok, meta=None):
        if return_meta:
            return p, tok, (meta or {})
        return p, tok

    # 1. Check live Antigravity Desktop / IDE Hub servers first (hub_*.json, HTTP or HTTPS)
    for hub in _find_running_hub_servers():
        ep_list = [(hub.get("scheme"), hub["port"])] + list(hub.get("alt_endpoints") or [])
        for cand_scheme, cand_port in ep_list:
            if not cand_port or not _is_loopback_tcp_open(cand_port, timeout=0.08):
                continue
            eff_scheme = cand_scheme or get_server_scheme(cand_port)
            if _probe_https_port(cand_port, hub["csrf_token"], timeout=0.55, scheme=eff_scheme):
                actual_scheme = get_server_scheme(cand_port, default=eff_scheme)
                if hub.get("is_host_bridge"):
                    terminate_spawned_language_server()
                _save_server_cache(
                    cand_port,
                    hub["csrf_token"],
                    spawned_pid=None if hub.get("is_host_bridge") else hub["pid"],
                    is_hub=hub.get("is_host_bridge"),
                    auth_fingerprint=local_fp,
                    scheme=actual_scheme,
                )
                return _ret(
                    cand_port,
                    hub["csrf_token"],
                    {"is_hub": bool(hub.get("is_host_bridge")), "scheme": actual_scheme, "live_auth": None},
                )

    # 2. Fast Cache Check: reuse cached Hub or isolated standalone LS if still alive & reachable
    for cache_path in _get_cache_paths():
        if os.path.exists(cache_path):
            try:
                with open(cache_path, "r", encoding="utf-8") as f:
                    c = json.load(f) or {}
                cached_port = c.get("port")
                cached_token = c.get("csrf_token")
                cached_scheme = c.get("scheme")
                if cached_port and cached_token and _is_loopback_tcp_open(cached_port, timeout=0.06):
                    eff_scheme = cached_scheme or get_server_scheme(cached_port)
                    if cached_scheme:
                        set_server_scheme(cached_port, cached_scheme)
                    live_auth = _probe_live_auth_on_server(cached_port, cached_token, timeout=0.85, scheme=eff_scheme)
                    if not live_auth.get("reachable") and not cached_scheme:
                        alt = "http" if eff_scheme == "https" else "https"
                        live_auth = _probe_live_auth_on_server(cached_port, cached_token, timeout=0.85, scheme=alt)
                        if live_auth.get("reachable"):
                            eff_scheme = alt
                    if live_auth.get("reachable"):
                        set_server_scheme(cached_port, eff_scheme)
                        return _ret(
                            cached_port,
                            cached_token,
                            {"is_hub": bool(c.get("is_hub")), "scheme": eff_scheme, "live_auth": live_auth},
                        )
                try:
                    os.remove(cache_path)
                except Exception:
                    pass
            except Exception:
                pass

    # 3. Check running language_server processes via cheap name filter before reading cmdline
    candidates = []
    for p in psutil.process_iter(["pid", "name"]):
        try:
            name = (p.info.get("name") or "").lower()
            if "language_server" in name:
                cmd_list = p.cmdline() or []
                cmd = " ".join(cmd_list)
                cmd_low = cmd.lower()
                is_hb = "--host_bridge_url" in cmd_low
                is_flow = "antigravity-flow-ls" in cmd_low
                candidates.append((0 if is_hb else (1 if is_flow else 2), p, cmd))
        except Exception:
            continue
    candidates.sort(key=lambda item: item[0])

    for _prio, server_proc, cmd in candidates:
        try:
            token_match = re.search(r"--csrf_token[=\s]+([^\s\"']+)", cmd, re.IGNORECASE)
            csrf_token = token_match.group(1) if token_match else None
            if not csrf_token:
                continue

            cmd_low = cmd.lower()
            https_disabled = bool(re.search(r"--https_server_port[=\s]+0\b", cmd_low))
            ports = []
            scheme_map = {}

            hp_match = re.search(r"--http_server_port[=\s]+(\d+)", cmd)
            if hp_match:
                try:
                    hp_val = int(hp_match.group(1))
                    if hp_val > 0:
                        ports.append(hp_val)
                        scheme_map[hp_val] = "http"
                except Exception:
                    pass

            p_match = re.search(r"--https_server_port[=\s]+(\d+)", cmd)
            if p_match:
                try:
                    p_val = int(p_match.group(1))
                    if p_val > 0:
                        ports.append(p_val)
                        scheme_map[p_val] = "https"
                except Exception:
                    pass

            try:
                for conn in server_proc.net_connections(kind="inet"):
                    if getattr(conn, "status", "") == "LISTEN" and conn.laddr:
                        lp = int(conn.laddr.port)
                        if lp not in ports:
                            ports.append(lp)
                            if https_disabled:
                                scheme_map[lp] = "http"
            except Exception:
                pass

            is_standalone = "--host_bridge_url" not in cmd_low
            matched_port, matched_scheme = _probe_first_reachable_port(ports, csrf_token, timeout=0.45, scheme_map=scheme_map)
            if not matched_port:
                try:
                    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
                    out = subprocess.check_output(["netstat", "-ano"], text=True, timeout=1.5, creationflags=flags)
                    pid_str = str(server_proc.pid)
                    extra_ports = []
                    for line in out.splitlines():
                        if pid_str in line and "LISTENING" in line:
                            m = re.search(r"(?:127\.0\.0\.1|0\.0\.0\.0):(\d+)", line)
                            if m:
                                p_val = int(m.group(1))
                                if p_val not in ports and p_val not in extra_ports:
                                    extra_ports.append(p_val)
                                    if https_disabled:
                                        scheme_map[p_val] = "http"
                    matched_port, matched_scheme = _probe_first_reachable_port(extra_ports, csrf_token, timeout=0.45, scheme_map=scheme_map)
                except Exception:
                    matched_port, matched_scheme = None, None

            if matched_port:
                actual_scheme = matched_scheme or get_server_scheme(matched_port)
                proc_ct = None
                try:
                    proc_ct = server_proc.create_time()
                except Exception:
                    pass
                _save_server_cache(
                    matched_port,
                    csrf_token,
                    spawned_pid=server_proc.pid if is_standalone else None,
                    is_hub=not is_standalone,
                    auth_fingerprint=local_fp,
                    scheme=actual_scheme,
                    spawned_create_time=proc_ct if is_standalone else None,
                )
                return _ret(
                    matched_port,
                    csrf_token,
                    {"is_hub": not is_standalone, "scheme": actual_scheme, "live_auth": None},
                )
        except Exception:
            continue

    return _ret(None, None)


def get_antigravity_auth_status(port: int = None, csrf_token: str = None, allow_start: bool = False) -> dict:
    """Returns authoritative Google Antigravity sign-in & account identity state.
    Prefers live Desktop/IDE Hub and Unified Login RPC state over legacy state.vscdb entries."""
    local_auth = get_antigravity_local_auth_state()
    if local_auth.get("vscdb_present") and local_auth.get("signed_in") is False:
        # Verify live Antigravity Desktop Hubs first (HTTP or HTTPS) — Unified Login often leaves legacy state.vscdb empty
        hub_live = None
        hub_busy_candidate = False
        for hub in _find_running_hub_servers():
            if not hub.get("is_host_bridge"):
                continue
            ep_list = [(hub.get("scheme"), hub["port"])] + list(hub.get("alt_endpoints") or [])
            for cand_scheme, cand_port in ep_list:
                if not cand_port:
                    continue
                if _probe_https_port(cand_port, hub["csrf_token"], timeout=0.8):
                    eff_scheme = cand_scheme or get_server_scheme(cand_port)
                    cand_live = _probe_live_auth_on_server(cand_port, hub["csrf_token"], timeout=2.5, scheme=eff_scheme)
                    if not cand_live.get("authenticated") and not cand_live.get("explicit_signed_out"):
                        time.sleep(0.25)
                        cand_live = _probe_live_auth_on_server(cand_port, hub["csrf_token"], timeout=2.5, scheme=eff_scheme)
                    if cand_live.get("authenticated") and (cand_live.get("email") or cand_live.get("name")):
                        hub_live = cand_live
                        break
                    if not cand_live.get("explicit_signed_out"):
                        hub_busy_candidate = True
                    if hub_live is None:
                        hub_live = cand_live
            if hub_live and hub_live.get("authenticated") and (hub_live.get("email") or hub_live.get("name")):
                break
        if hub_live and hub_live.get("authenticated") and (hub_live.get("email") or hub_live.get("name")):
            return {
                "installed": True,
                "authenticated": True,
                "logged_out": False,
                "email": hub_live["email"],
                "name": hub_live["name"],
                "fingerprint": local_auth.get("fingerprint") or "",
                "has_valid_auth": True,
                "has_token": True,
                "unified": bool(hub_live.get("unified") or hub_live.get("supports_unified_login")),
                "is_hub_connected": True,
                "user_status": hub_live.get("user_status") or {},
            }
        if hub_busy_candidate and hub_live is not None and not hub_live.get("explicit_signed_out"):
            return {
                "installed": True,
                "authenticated": True,
                "logged_out": False,
                "connection_busy": True,
                "email": local_auth.get("email") or "",
                "name": local_auth.get("name") or "",
                "fingerprint": local_auth.get("fingerprint") or "",
                "has_valid_auth": hub_live.get("has_valid_auth"),
                "has_token": hub_live.get("has_token"),
                "is_hub_connected": True,
                "user_status": {},
            }
        # If a live, CSRF-authenticated Hub explicitly reported signed out, confirm once before locking out
        if hub_live is not None and hub_live.get("explicit_signed_out") and not hub_live.get("csrf_rejected"):
            hub_confirmed_out = False
            for hub in _find_running_hub_servers():
                if not hub.get("is_host_bridge"):
                    continue
                time.sleep(0.35)
                eff_scheme = hub.get("scheme") or get_server_scheme(hub["port"])
                re_live = _probe_live_auth_on_server(hub["port"], hub["csrf_token"], timeout=2.5, scheme=eff_scheme)
                if re_live.get("authenticated") and (re_live.get("email") or re_live.get("name")):
                    return {
                        "installed": True,
                        "authenticated": True,
                        "logged_out": False,
                        "email": re_live["email"],
                        "name": re_live["name"],
                        "fingerprint": local_auth.get("fingerprint") or "",
                        "has_valid_auth": True,
                        "has_token": True,
                        "unified": bool(re_live.get("unified") or re_live.get("supports_unified_login")),
                        "is_hub_connected": True,
                        "user_status": re_live.get("user_status") or {},
                    }
                if re_live.get("explicit_signed_out") and not re_live.get("csrf_rejected"):
                    hub_confirmed_out = True
                break
            if hub_confirmed_out:
                _LS_SIGNED_OUT_CACHE["ts"] = time.monotonic()
                _LS_SIGNED_OUT_CACHE["vscdb_sig"] = _AUTH_STATE_CACHE.get("sig")
                _LS_SIGNED_OUT_CACHE["hub_sig"] = _get_hub_daemon_stat_sig()
                _LS_SIGNED_OUT_CACHE["confirmed"] = True
                return {
                    "installed": True,
                    "authenticated": False,
                    "logged_out": True,
                    "email": "",
                    "name": "",
                    "fingerprint": "signed_out",
                    "has_valid_auth": hub_live.get("has_valid_auth"),
                    "has_token": hub_live.get("has_token"),
                    "is_hub_connected": True,
                    "user_status": {},
                }
        # If no Desktop Hub confirmed sign-out, never declare signed out from legacy state.vscdb alone
        if not allow_start:
            return {
                "installed": detect_antigravity_installation(check_running_process=False).get("installed", False),
                "authenticated": False,
                "logged_out": False,
                "connection_busy": True,
                "email": "",
                "name": "",
                "fingerprint": "",
                "has_valid_auth": None,
                "has_token": None,
                "is_hub_connected": False,
                "user_status": {},
            }

    p, tok = (port, csrf_token) if (port and csrf_token) else discover_server(raise_on_error=False, auto_start=allow_start)
    if p and tok:
        live = _probe_live_auth_on_server(p, tok, timeout=2.5)
        if live.get("csrf_rejected"):
            _clear_server_caches()
            return {
                "installed": True,
                "authenticated": True,
                "logged_out": False,
                "connection_busy": True,
                "email": local_auth.get("email") or "",
                "name": local_auth.get("name") or "",
                "fingerprint": local_auth.get("fingerprint") or "",
                "has_valid_auth": None,
                "has_token": None,
                "is_hub_connected": False,
                "user_status": {},
            }
        if not live.get("authenticated"):
            # Always confirm once before trusting either a transient timeout OR a single explicit signed-out blip
            # (e.g., OAuth token refresh or cold standalone LS credential initialization).
            time.sleep(0.35)
            live = _probe_live_auth_on_server(p, tok, timeout=2.5)
        if not live.get("authenticated"):
            if live.get("csrf_rejected") or not live.get("explicit_signed_out"):
                if live.get("csrf_rejected"):
                    _clear_server_caches()
                return {
                    "installed": True,
                    "authenticated": True,
                    "logged_out": False,
                    "connection_busy": True,
                    "email": local_auth.get("email") or "",
                    "name": local_auth.get("name") or "",
                    "fingerprint": local_auth.get("fingerprint") or "",
                    "has_valid_auth": live.get("has_valid_auth"),
                    "has_token": live.get("has_token"),
                    "is_hub_connected": not bool(live.get("csrf_rejected")),
                    "user_status": {},
                }
            # Both consecutive live, CSRF-authenticated probes explicitly confirmed signed out
            _LS_SIGNED_OUT_CACHE["ts"] = time.monotonic()
            _LS_SIGNED_OUT_CACHE["vscdb_sig"] = _AUTH_STATE_CACHE.get("sig")
            _LS_SIGNED_OUT_CACHE["hub_sig"] = _get_hub_daemon_stat_sig()
            _LS_SIGNED_OUT_CACHE["confirmed"] = True
            return {
                "installed": True,
                "authenticated": False,
                "logged_out": True,
                "email": "",
                "name": "",
                "fingerprint": local_auth.get("fingerprint") or "",
                "has_valid_auth": live.get("has_valid_auth"),
                "has_token": live.get("has_token"),
                "is_hub_connected": True,
                "user_status": {},
            }
        _LS_SIGNED_OUT_CACHE["confirmed"] = False
        return {
            "installed": True,
            "authenticated": True,
            "logged_out": False,
            "email": live.get("email") or local_auth.get("email") or "",
            "name": live.get("name") or local_auth.get("name") or "",
            "fingerprint": local_auth.get("fingerprint") or "",
            "has_valid_auth": live.get("has_valid_auth"),
            "has_token": live.get("has_token"),
            "unified": bool(live.get("unified") or live.get("supports_unified_login")),
            "is_hub_connected": True,
            "user_status": live.get("user_status") or {},
        }

    ag_inst = detect_antigravity_installation(check_running_process=False).get("installed", False)
    return {
        "installed": ag_inst,
        "authenticated": bool(local_auth.get("signed_in")) if local_auth.get("vscdb_present") else False,
        "logged_out": False,
        "connection_busy": True if ag_inst else False,
        "email": local_auth.get("email") or "",
        "name": local_auth.get("name") or "",
        "fingerprint": local_auth.get("fingerprint") or "",
        "has_valid_auth": None,
        "has_token": None,
        "is_hub_connected": False,
        "user_status": {},
    }


def discover_server_with_meta(raise_on_error=True, auto_start=True, ignore_signed_out_cache=False):
    """Discovers live Antigravity Language Server (Hub first, isolated standalone HTTP LS second)
    and returns (port, csrf_token, meta_dict)."""
    local_auth = get_antigravity_local_auth_state()
    port, csrf_token, meta = _probe_running_servers(return_meta=True)
    if port and csrf_token:
        return port, csrf_token, meta

    if not ignore_signed_out_cache and local_auth.get("vscdb_present") and local_auth.get("signed_in") is False:
        # Respect recent confirmed signed-out probe briefly to avoid respawning standalone LS while truly signed out,
        # automatically invalidating as soon as either state.vscdb or hub_*.json changes.
        cur_sig = _AUTH_STATE_CACHE.get("sig")
        cur_hub_sig = _get_hub_daemon_stat_sig()
        if (
            _LS_SIGNED_OUT_CACHE.get("confirmed")
            and _LS_SIGNED_OUT_CACHE.get("vscdb_sig") == cur_sig
            and _LS_SIGNED_OUT_CACHE.get("hub_sig") == cur_hub_sig
            and (time.monotonic() - float(_LS_SIGNED_OUT_CACHE.get("ts") or 0.0)) < 15.0
        ):
            if raise_on_error:
                raise RuntimeError(
                    "You are signed out of Google Antigravity. Sign in inside the Antigravity app to use AI models and dictation."
                )
            return None, None, {}

    if auto_start:
        global _LAST_LS_SPAWN_TS
        with _LS_START_LOCK:
            port, csrf_token, meta = _probe_running_servers(return_meta=True)
            if port and csrf_token:
                return port, csrf_token, meta

            # Wait briefly if a standalone language_server we just spawned is still binding its port
            now_mono = time.monotonic()
            if (
                _SPAWNED_LS_PROC is not None
                and _SPAWNED_LS_PROC.poll() is None
                and _SPAWNED_LS_PORT
                and _SPAWNED_LS_TOKEN
                and (now_mono - _LAST_LS_SPAWN_TS) < _LS_SPAWN_COOLDOWN_SEC
            ):
                eff_scheme = get_server_scheme(_SPAWNED_LS_PORT, default="http")
                wait_dl = time.time() + 3.0
                while time.time() < wait_dl and _SPAWNED_LS_PROC.poll() is None:
                    if _is_loopback_tcp_open(_SPAWNED_LS_PORT, timeout=0.08) and _probe_https_port(_SPAWNED_LS_PORT, _SPAWNED_LS_TOKEN, timeout=0.6, scheme=eff_scheme):
                        return _SPAWNED_LS_PORT, _SPAWNED_LS_TOKEN, {"is_hub": False, "scheme": eff_scheme, "live_auth": None}
                    time.sleep(0.15)
                if _SPAWNED_LS_PROC.poll() is None and not raise_on_error:
                    return None, None, {}

            if (now_mono - _LAST_LS_SPAWN_TS) < _LS_SPAWN_COOLDOWN_SEC:
                if not raise_on_error:
                    return None, None, {}
            else:
                _LAST_LS_SPAWN_TS = now_mono
                proc = start_language_server_process()
                if proc and _SPAWNED_LS_PORT and _SPAWNED_LS_TOKEN:
                    port = _SPAWNED_LS_PORT
                    csrf_token = _SPAWNED_LS_TOKEN
                    eff_scheme = get_server_scheme(port, default="http")
                    start_poll = time.time()
                    while time.time() - start_poll < 8.0:
                        if proc.poll() is not None:
                            break
                        time.sleep(0.12)
                        if _is_loopback_tcp_open(port, timeout=0.06) and _probe_https_port(port, csrf_token, timeout=0.6, scheme=eff_scheme):
                            proc_ct = None
                            try:
                                proc_ct = psutil.Process(proc.pid).create_time()
                            except Exception:
                                pass
                            _save_server_cache(
                                port,
                                csrf_token,
                                spawned_pid=proc.pid,
                                is_hub=False,
                                auth_fingerprint=local_auth.get("fingerprint") or "",
                                scheme=eff_scheme,
                                spawned_create_time=proc_ct,
                            )
                            _log(f"[LLM Refiner] Connected to isolated standalone language_server on {eff_scheme}://127.0.0.1:{port} in {time.time() - start_poll:.2f}s")
                            return port, csrf_token, {"is_hub": False, "scheme": eff_scheme, "live_auth": None}
                    try:
                        if proc.poll() is None:
                            _kill_pid_tree_if_standalone(proc.pid)
                    except Exception:
                        pass

    if raise_on_error:
        ag_info = detect_antigravity_installation(check_running_process=False)
        if not ag_info.get("installed"):
            raise RuntimeError(
                f"Google Antigravity is required for AntigravityFlow to work, but it is not installed on this system. "
                f"Install Antigravity from {ANTIGRAVITY_DOWNLOAD_URL}"
            )
        raise RuntimeError("Antigravity language_server.exe is not running or responsive.")
    return None, None, {}


def discover_server(raise_on_error=True, auto_start=True):
    port, csrf_token, _meta = discover_server_with_meta(raise_on_error=raise_on_error, auto_start=auto_start)
    return port, csrf_token

def make_grpc_web_frame(payload_bytes: bytes, flag: int = 0) -> bytes:
    return bytes([flag]) + len(payload_bytes).to_bytes(4, byteorder="big") + payload_bytes

def parse_grpc_web_stream(stream):
    while True:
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

from prompts import (
    get_preset_prompt,
    build_context_envelope,
    ANTI_INJECTION_FLOW_ADDENDUM,
    PROMPT_AUTHENTIC_FLOW,
    normalize_hindi_output_mode,
    get_hindi_mode_instruction,
    build_hindi_polish_instruction,
)
import db
import formatter

PRIMARY_MODEL = "MODEL_PLACEHOLDER_M198"  # Fastest available Gemini Flash Lite (auto-falls back via catalog)
FALLBACK_MODEL = "MODEL_GOOGLE_GEMINI_2_5_FLASH_LITE"
PREFERRED_FLASH_LITE_IDS = (
    "MODEL_PLACEHOLDER_M198",              # Gemini 3.5 Flash Lite
    "MODEL_PLACEHOLDER_M50",               # Gemini 3.1 Flash Lite
    "MODEL_GOOGLE_GEMINI_2_5_FLASH_LITE",  # Gemini 2.5 Flash Lite
    "MODEL_GOOGLE_GEMINI_2_5_FLASH",       # Gemini 2.5 Flash
)

# Backward-compatibility alias table only when live catalog cache hasn't been fetched yet
LEGACY_KEY_TO_ID = {
    "gemini-2.5-flash": "MODEL_GOOGLE_GEMINI_2_5_FLASH",
    "gemini-2.5-flash-lite": "MODEL_GOOGLE_GEMINI_2_5_FLASH_LITE",
    "gemini-2.5-flash-thinking": "MODEL_GOOGLE_GEMINI_2_5_FLASH_THINKING",
    "gemini-2.5-pro": "MODEL_GOOGLE_GEMINI_2_5_PRO",
    "gemini-3-flash": "MODEL_PLACEHOLDER_M18",
    "gemini-3.1-flash": "MODEL_PLACEHOLDER_M50",
    "gemini-3.1-flash-lite": "MODEL_PLACEHOLDER_M50",
    "gemini-3.5-flash-lite": "MODEL_PLACEHOLDER_M198",
    "gemini-3.8-flash-tiered": "MODEL_PLACEHOLDER_M322",
    "gemini-4-hydrogen-low": "MODEL_PLACEHOLDER_M527",
    "gemini-4-hydrogen-medium": "MODEL_PLACEHOLDER_M526",
    "gemini-4-hydrogen-high": "MODEL_PLACEHOLDER_M525",
    "gemini-4-hydrogen-xhigh": "MODEL_PLACEHOLDER_M528",
    "gemini-helium-low": "MODEL_PLACEHOLDER_M558",
    "gemini-helium-medium": "MODEL_PLACEHOLDER_M557",
    "gemini-helium-high": "MODEL_PLACEHOLDER_M556",
    "gemini-helium-xhigh": "MODEL_PLACEHOLDER_M559",
}
MODEL_KEY_TO_ID = LEGACY_KEY_TO_ID  # Backwards alias

OBSOLETE_MODEL_IDS = {
    "MODEL_PLACEHOLDER_M318",
    "MODEL_PLACEHOLDER_M319",
    "MODEL_PLACEHOLDER_M320",
    "MODEL_PLACEHOLDER_M35",
    "MODEL_PLACEHOLDER_M26",
    "gemini-3.8-flash",
    "gemini-3.8-flash-high",
    "gemini-3.8-flash-medium",
    "gemini-3.8-flash-low",
    "claude-sonnet-4-6",
    "claude-opus-4-6-thinking",
}


def _read_live_models_cache() -> dict:
    """Reads live-fetched v2+ models_cache.json from user data dir if present."""
    cache_path = os.path.join(db.DATA_DIR, "models_cache.json")
    if not os.path.exists(cache_path):
        return {}
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
        if isinstance(data, dict) and data.get("catalogVersion", 1) >= 2 and data.get("allModels"):
            return data
    except Exception:
        pass
    return {}


def _extract_model_version_tuple(text: str) -> tuple:
    m = re.search(r'(\d+)(?:\.(\d+))?', str(text or ""))
    if not m:
        return (0, 0)
    return (int(m.group(1)), int(m.group(2) or 0))


def _sorted_flash_lite_ids(models: list) -> list:
    """Returns Flash Lite model IDs ordered newest-version-first (e.g. 3.5 > 3.1 > 2.5 Flash Lite)."""
    lite_ranked = []
    for idx, m in enumerate(models or []):
        if not isinstance(m, dict) or m.get("disabled"):
            continue
        mid = str(m.get("modelId") or m.get("key") or "").strip()
        if not mid or mid in OBSOLETE_MODEL_IDS:
            continue
        combined = f"{m.get('label', '')} {m.get('displayName', '')} {m.get('key', '')}".lower()
        ver = _extract_model_version_tuple(combined)
        is_gemini = "gemini" in combined
        if re.search(r'flash[\s_-]*lite', combined) or mid in (
            "MODEL_PLACEHOLDER_M198",
            "MODEL_PLACEHOLDER_M50",
            "MODEL_GOOGLE_GEMINI_2_5_FLASH_LITE",
        ):
            lite_ranked.append(((1 if is_gemini else 0, ver[0], ver[1], -idx), mid))
    lite_ranked.sort(key=lambda item: item[0], reverse=True)
    return [mid for _, mid in lite_ranked]


def select_preferred_flash_lite_model(models: list = None, fallback: str = "") -> str:
    """Picks the newest available Gemini Flash Lite model cleanly (e.g. 3.5 > 3.1 > 2.5 Flash Lite)."""
    model_list = models if models is not None else (_read_live_models_cache().get("allModels") or [])
    if not model_list:
        return fallback or PRIMARY_MODEL

    ranked_lites = _sorted_flash_lite_ids(model_list)
    if ranked_lites:
        return ranked_lites[0]

    flash_candidates = []
    id_set = set()
    for idx, m in enumerate(model_list):
        if not isinstance(m, dict) or m.get("disabled"):
            continue
        mid = str(m.get("modelId") or m.get("key") or "").strip()
        if not mid or mid in OBSOLETE_MODEL_IDS:
            continue
        id_set.add(mid)
        combined = f"{m.get('label', '')} {m.get('displayName', '')} {m.get('key', '')}".lower()
        ver = _extract_model_version_tuple(combined)
        is_gemini = "gemini" in combined
        if "flash" in combined and "thinking" not in combined and "tiered" not in combined:
            flash_candidates.append(((1 if is_gemini else 0, ver[0], ver[1], -idx), mid))

    for pref_id in PREFERRED_FLASH_LITE_IDS:
        if pref_id in id_set:
            return pref_id
    if flash_candidates:
        flash_candidates.sort(key=lambda item: item[0], reverse=True)
        return flash_candidates[0][1]
    if fallback and fallback in id_set:
        return fallback
    for m in model_list:
        mid = str((m or {}).get("modelId") or "").strip()
        if mid and mid not in OBSOLETE_MODEL_IDS:
            return mid
    return fallback or PRIMARY_MODEL


def get_live_fallback_models(exclude: str = "", prefer_fast: bool = True, live_ids: set = None) -> list:
    """Returns ordered live active model IDs from Antigravity cache (preferring Flash Lite models first)."""
    cache = _read_live_models_cache()
    all_models = (cache.get("allModels") or []) if cache else []
    scoped_models = (
        [m for m in all_models if (m.get("modelId") or m.get("key")) in live_ids]
        if (live_ids and all_models)
        else all_models
    )
    candidates = []
    if prefer_fast:
        candidates.extend(_sorted_flash_lite_ids(scoped_models))
        for base in PREFERRED_FLASH_LITE_IDS:
            if base not in candidates:
                candidates.append(base)
    if cache:
        if prefer_fast and cache.get("defaultRefinerModel"):
            candidates.append(cache["defaultRefinerModel"])
        if cache.get("defaultAssistantModel"):
            candidates.append(cache["defaultAssistantModel"])
    if not prefer_fast:
        for base in PREFERRED_FLASH_LITE_IDS:
            if base not in candidates:
                candidates.append(base)
    for m in scoped_models:
        mid = m.get("modelId")
        if mid and not m.get("disabled"):
            candidates.append(mid)
    for base in ("MODEL_PLACEHOLDER_M556", "MODEL_PLACEHOLDER_M525"):
        if base not in candidates:
            candidates.append(base)
    seen = []
    for c in candidates:
        if c and c != exclude and c not in OBSOLETE_MODEL_IDS and c not in seen:
            if not live_ids or c in live_ids:
                seen.append(c)
    return seen


def resolve_model_id(model_name: str, default: str = PRIMARY_MODEL, live_ids: set = None) -> str:
    """Resolves a model alias/key/displayName against live Antigravity models, migrating obsolete/auto IDs."""
    cache = _read_live_models_cache()
    cached_models = cache.get("allModels") or []
    cached_ids = set()
    for m in cached_models:
        if m.get("modelId"):
            cached_ids.add(m["modelId"])
        vmap = m.get("variantIds")
        if isinstance(vmap, dict):
            for vid in vmap.values():
                if vid:
                    cached_ids.add(vid)
    active_set = live_ids if (live_ids and len(live_ids) > 0) else (cached_ids if len(cached_ids) > 0 else None)
    scoped_models = [m for m in cached_models if m.get("modelId") in active_set] if active_set else cached_models

    req_clean = str(model_name or "").strip()
    if not req_clean or req_clean.lower() == "auto":
        resolved = select_preferred_flash_lite_model(scoped_models, fallback=default) if scoped_models else default
    else:
        resolved = None
        low_req = req_clean.lower()
        # 1. Exact/key/label/variant match in live-fetched Antigravity catalog
        for m in cached_models:
            mid = m.get("modelId") or ""
            mkey = (m.get("key") or "").lower()
            mlbl = (m.get("label") or "").lower()
            mdisp = (m.get("displayName") or "").lower()
            if req_clean == mid or low_req in (mid.lower(), mkey, mlbl, mdisp):
                resolved = mid
                break
            vmap = m.get("variantIds")
            if isinstance(vmap, dict):
                matched_vid = next((vid for vid in vmap.values() if req_clean == vid or low_req == str(vid).lower()), None)
                if matched_vid:
                    resolved = matched_vid
                    break
        # 2. Compatibility alias lookup or pass-through MODEL_* ID
        if not resolved:
            resolved = LEGACY_KEY_TO_ID.get(low_req, LEGACY_KEY_TO_ID.get(req_clean, req_clean))

    if resolved in OBSOLETE_MODEL_IDS and (not active_set or resolved not in active_set):
        fallbacks = get_live_fallback_models(prefer_fast=True, live_ids=active_set)
        return fallbacks[0] if fallbacks else default

    if active_set and resolved not in active_set:
        fallbacks = get_live_fallback_models(prefer_fast=True, live_ids=active_set)
        if fallbacks:
            return fallbacks[0]
    return resolved


THINKING_LEVEL_TO_ENUM = {
    "minimal": "GET_MODEL_RESPONSE_THINKING_LEVEL_MINIMAL",
    "low": "GET_MODEL_RESPONSE_THINKING_LEVEL_LOW",
    "medium": "GET_MODEL_RESPONSE_THINKING_LEVEL_MEDIUM",
    "high": "GET_MODEL_RESPONSE_THINKING_LEVEL_HIGH",
    "xhigh": "GET_MODEL_RESPONSE_THINKING_LEVEL_XHIGH",
}


def resolve_thinking_level_enum(model_id: str, requested_level: str = "") -> str:
    """Resolves a GetModelResponseThinkingLevel enum only when supported by the selected model."""
    cache = _read_live_models_cache()
    key_hint = ""
    matched_model = None
    for m in cache.get("allModels") or []:
        vmap = m.get("variantIds") or {}
        if m.get("modelId") == model_id or (isinstance(vmap, dict) and model_id in vmap.values()):
            matched_model = m
            if isinstance(vmap, dict) and model_id in vmap.values():
                for tier_k, tier_vid in vmap.items():
                    if tier_vid == model_id:
                        key_hint = tier_k.lower()
                        break
            if not key_hint:
                key_hint = f"{m.get('key', '')} {m.get('label', '')}".lower()
            break

    # If the chosen model variant explicitly encodes its own budget tier, match it cleanly
    for suffix, lvl in (
        ("xhigh", "xhigh"),
        ("high", "high"),
        ("medium", "medium"),
        ("low", "low"),
        ("minimal", "minimal"),
    ):
        if re.search(rf'(?:^|[\s\-_(]){suffix}(?:$|[\s\-_)])', key_hint):
            return THINKING_LEVEL_TO_ENUM[lvl]

    if matched_model and not matched_model.get("hasThinkingLevels"):
        return ""

    req = str(requested_level or "").strip().lower()
    if req in THINKING_LEVEL_TO_ENUM:
        supported = [str(x.get("value") or "").lower() for x in (matched_model.get("supportedThinkingLevels") or [])] if matched_model else []
        if not supported or req in supported:
            return THINKING_LEVEL_TO_ENUM[req]
    return ""


def _sanitize_messages(messages: list) -> list:
    """Filters malformed or blank messages so upstream contents lists never contain empty turns."""
    clean = []
    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "").strip()
        text = str(msg.get("text") or "")
        media_list = msg.get("media") if isinstance(msg.get("media"), list) else []
        tool_calls = msg.get("toolCalls") if isinstance(msg.get("toolCalls"), list) else []
        if role == "GET_MODEL_RESPONSE_MESSAGE_ROLE_TOOL":
            if text.strip() or msg.get("toolCallId"):
                clean.append(msg)
        elif text.strip() or media_list or tool_calls or msg.get("thinking"):
            clean.append(msg)
    return clean


def _messages_to_prompt_and_media(messages: list, fallback_prompt: str = "", fallback_media: list = None) -> tuple:
    """Flattens structured GetModelResponseMessage turns into legacy prompt + media for older LS builds."""
    sanitized = _sanitize_messages(messages)
    collected_media = []
    lines = []

    if len(sanitized) == 1 and str(sanitized[0].get("role") or "") in ("", "GET_MODEL_RESPONSE_MESSAGE_ROLE_USER"):
        only_text = str(sanitized[0].get("text") or "").strip()
        m_list = sanitized[0].get("media")
        if isinstance(m_list, list):
            collected_media.extend([m for m in m_list if isinstance(m, dict)])
        if not collected_media and isinstance(fallback_media, list):
            collected_media.extend([m for m in fallback_media if isinstance(m, dict)])
        return (only_text or str(fallback_prompt or "").strip()), collected_media

    for msg in sanitized:
        role = str(msg.get("role") or "").strip()
        text = str(msg.get("text") or "").strip()
        m_list = msg.get("media")
        if isinstance(m_list, list):
            collected_media.extend([m for m in m_list if isinstance(m, dict)])
        if role == "GET_MODEL_RESPONSE_MESSAGE_ROLE_MODEL":
            if text:
                lines.append(f"Assistant: {text}")
            elif msg.get("toolCalls"):
                lines.append("Assistant: [Executed tool calls]")
        elif role == "GET_MODEL_RESPONSE_MESSAGE_ROLE_TOOL":
            if text:
                lines.append(f"Tool Result: {text}")
        else:
            if text:
                lines.append(f"User: {text}")

    if not collected_media and isinstance(fallback_media, list):
        collected_media.extend([m for m in fallback_media if isinstance(m, dict)])
    flattened = "\n\n".join(lines).strip() or str(fallback_prompt or "").strip()
    return flattened, collected_media


def _strip_message_signatures(messages: list) -> list:
    """Returns a copy of GetModelResponseMessage dicts without historical thinkingSignature blobs."""
    stripped = []
    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        item = {k: v for k, v in msg.items() if k != "thinkingSignature"}
        if isinstance(item.get("toolCalls"), list):
            item["toolCalls"] = [
                {k: v for k, v in tc.items() if k != "thinkingSignature"}
                for tc in item["toolCalls"]
                if isinstance(tc, dict)
            ]
        stripped.append(item)
    return stripped


def call_model_response(
    port: int,
    csrf_token: str,
    model_id: str,
    prompt: str = "",
    system_prompt: str = "",
    messages: list = None,
    tools: list = None,
    tool_choice: dict = None,
    thinking_level: str = "",
    media: list = None,
    timeout: float = 15.0,
) -> dict:
    """Invokes GetModelResponse directly with structured systemPrompt, multi-turn messages,
    encrypted thinkingSignature preservation, native tools, inline media, and legacy prompt fallback."""
    headers = {
        "content-type": "application/grpc-web+json",
        "x-codeium-csrf-token": csrf_token,
        "x-grpc-web": "1"
    }

    def _once(msg_list, include_tools=True, use_thinking_level=thinking_level, use_prompt_mode=False):
        body = {"model": model_id}
        if system_prompt:
            body["systemPrompt"] = system_prompt
        if not use_prompt_mode and msg_list:
            body["messages"] = msg_list
            if media and not any(isinstance(m, dict) and m.get("media") for m in msg_list):
                body["media"] = media
        else:
            flat_prompt, flat_media = _messages_to_prompt_and_media(
                msg_list, fallback_prompt=prompt, fallback_media=media
            )
            # Antigravity's language_server.exe silently ignores top-level systemPrompt when
            # prompt mode is used without tools; fold system instructions into prompt directly.
            if system_prompt and not include_tools:
                sys_block = f"[SYSTEM INSTRUCTIONS]\n{system_prompt.strip()}\n[END SYSTEM INSTRUCTIONS]"
                flat_prompt = f"{sys_block}\n\n{flat_prompt}".strip() if flat_prompt else sys_block
            if flat_prompt:
                body["prompt"] = flat_prompt
            if flat_media:
                body["media"] = flat_media
        if use_thinking_level:
            body["thinkingLevel"] = use_thinking_level
        if include_tools and tools:
            body["tools"] = tools
            body["toolChoice"] = tool_choice or {"mode": "GET_MODEL_RESPONSE_TOOL_CHOICE_MODE_AUTO"}

        try:
            frame = make_grpc_web_frame(json.dumps(body).encode("utf-8"))
            status, gs, gm, raw = _grpc_web_post(port, csrf_token, "GetModelResponse", frame, timeout=timeout)
            data, t_gs, t_gm = _parse_grpc_web_unary_body(raw)
            if gs in (None, "", "0") and t_gs not in (None, "", "0"):
                gs = t_gs
            if not gm and t_gm:
                gm = t_gm
            if status != 200 or (gs is not None and gs not in ("0", "")):
                err_txt = gm or f"HTTP {status} / gRPC status {gs}"
                _log(f"[LLM Refiner] Model {model_id} gRPC error status={gs}: {err_txt[:160]}")
                return {"ok": False, "status": status, "grpcStatus": gs, "grpcMessage": err_txt}
            if data or len(raw) >= 5:
                resp_text = (data.get("response") or "").strip()
                return {
                    "ok": True,
                    "response": resp_text,
                    "thinking": (data.get("thinking") or "").strip(),
                    "thinkingSignature": data.get("thinkingSignature") or "",
                    "thinkingRedacted": bool(data.get("thinkingRedacted", False)),
                    "toolCalls": data.get("toolCalls") or [],
                    "stopReason": data.get("stopReason") or "",
                    "stopMessage": data.get("stopMessage") or "",
                    "usage": data.get("usage") or {},
                    "servedModel": data.get("servedModel") or model_id,
                }
            return {"ok": False, "status": status, "grpcStatus": gs, "grpcMessage": "Empty gRPC body"}
        except Exception as e:
            _log(f"[LLM Refiner] GetModelResponse ({model_id}) exception: {e}")
            return {"ok": False, "status": 0, "grpcStatus": None, "grpcMessage": str(e)}

    active_msgs = _sanitize_messages(messages)
    active_tl = thinking_level
    active_tools = True
    use_prompt_mode = not bool(active_msgs)
    result = _once(active_msgs, include_tools=active_tools, use_thinking_level=active_tl, use_prompt_mode=use_prompt_mode)

    def _is_contents_missing_err(res_dict: dict) -> bool:
        low = str((res_dict or {}).get("grpcMessage") or "").lower()
        return any(tok in low for tok in ("contents", "not specified", "unknown field", "messages"))

    # 1. If historical thinkingSignature came from another model family, retry cleanly once without signatures
    if (
        not result.get("ok")
        and active_msgs
        and str(result.get("grpcStatus")) == "3"
        and "signature" in (result.get("grpcMessage") or "").lower()
    ):
        active_msgs = _strip_message_signatures(active_msgs)
        result = _once(active_msgs, include_tools=active_tools, use_thinking_level=active_tl, use_prompt_mode=use_prompt_mode)

    # 2. If LS build doesn't populate GenerateContentRequest.contents from messages[], switch immediately to prompt+media
    if (
        not result.get("ok")
        and active_msgs
        and not use_prompt_mode
        and (str(result.get("grpcStatus")) in ("3", "12") or result.get("status") == 400)
        and _is_contents_missing_err(result)
    ):
        use_prompt_mode = True
        result = _once(active_msgs, include_tools=active_tools, use_thinking_level=active_tl, use_prompt_mode=True)

    # 3. If thinkingLevel isn't accepted by this model/build on a fresh device, retry cleanly without thinkingLevel
    if not result.get("ok") and active_tl and (str(result.get("grpcStatus")) in ("3", "12") or result.get("status") == 400):
        active_tl = ""
        result = _once(active_msgs, include_tools=active_tools, use_thinking_level="", use_prompt_mode=use_prompt_mode)

    # 4. If native tools aren't accepted by this model/build, retry cleanly without tool declarations
    if not result.get("ok") and tools and (str(result.get("grpcStatus")) in ("3", "12") or result.get("status") == 400):
        active_tools = False
        result = _once(active_msgs, include_tools=False, use_thinking_level=active_tl, use_prompt_mode=use_prompt_mode)

    # 5. Final v1 compatibility fallback: plain prompt+media without messages, tools, or thinkingLevel
    if (
        not result.get("ok")
        and active_msgs
        and not use_prompt_mode
        and (str(result.get("grpcStatus")) in ("3", "12") or result.get("status") == 400)
    ):
        result = _once(active_msgs, include_tools=False, use_thinking_level="", use_prompt_mode=True)

    return result


def stream_model_response(
    port: int,
    csrf_token: str,
    model_id: str,
    prompt: str = "",
    system_prompt: str = "",
    messages: list = None,
    thinking_level: str = "",
    media: list = None,
    timeout: float = 45.0,
    on_delta=None,
    on_thinking=None,
    cancel_event=None,
) -> dict:
    """Streams token deltas from LanguageServerService/StreamModelResponse (no tools)."""
    headers = {
        "content-type": "application/grpc-web+json",
        "x-codeium-csrf-token": csrf_token,
        "x-grpc-web": "1",
    }
    active_msgs = _sanitize_messages(messages)
    body = {"model": model_id}
    if system_prompt:
        body["systemPrompt"] = system_prompt
    if active_msgs:
        body["messages"] = active_msgs
        if media and not any(isinstance(m, dict) and m.get("media") for m in active_msgs):
            body["media"] = media
    else:
        flat_prompt, flat_media = _messages_to_prompt_and_media(
            None, fallback_prompt=prompt, fallback_media=media
        )
        if system_prompt:
            sys_block = f"[SYSTEM INSTRUCTIONS]\n{system_prompt.strip()}\n[END SYSTEM INSTRUCTIONS]"
            flat_prompt = f"{sys_block}\n\n{flat_prompt}".strip() if flat_prompt else sys_block
        if flat_prompt:
            body["prompt"] = flat_prompt
        if flat_media:
            body["media"] = flat_media
    if thinking_level:
        body["thinkingLevel"] = thinking_level

    from urllib.parse import unquote
    base_url = get_server_base_url(port)
    frame = make_grpc_web_frame(json.dumps(body).encode("utf-8"))
    req = urllib.request.Request(
        f"{base_url}/StreamModelResponse",
        data=frame,
        headers=headers,
        method="POST",
    )
    ssl_ctx = ssl._create_unverified_context() if base_url.startswith("https://") else None

    text_chunks = []
    think_chunks = []
    stop_reason = ""
    grpc_status = None
    grpc_message = ""
    try:
        with urllib.request.urlopen(req, context=ssl_ctx, timeout=timeout) as resp:
            if resp.status != 200:
                return {"ok": False, "status": resp.status, "grpcStatus": None, "grpcMessage": f"HTTP {resp.status}"}
            grpc_status = resp.getheader("grpc-status")
            grpc_message = resp.getheader("grpc-message") or ""
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    break
                hdr = resp.read(5)
                if not hdr or len(hdr) < 5:
                    break
                flag = hdr[0]
                ln = int.from_bytes(hdr[1:5], "big")
                if ln <= 0:
                    continue
                payload = resp.read(ln)
                if len(payload) < ln:
                    break
                if flag & 0x80:
                    for line in payload.decode("utf-8", errors="ignore").splitlines():
                        if ":" in line:
                            k, v = line.split(":", 1)
                            kl = k.strip().lower()
                            if kl == "grpc-status":
                                grpc_status = v.strip()
                            elif kl == "grpc-message":
                                grpc_message = unquote(v.strip())
                    continue
                try:
                    msg = json.loads(payload.decode("utf-8"))
                except Exception:
                    continue
                d_think = msg.get("deltaThinking")
                if d_think:
                    think_chunks.append(d_think)
                    if callable(on_thinking):
                        try:
                            on_thinking("".join(think_chunks))
                        except Exception:
                            pass
                d_text = msg.get("deltaText")
                if d_text:
                    text_chunks.append(d_text)
                    if callable(on_delta):
                        try:
                            on_delta(d_text)
                        except Exception:
                            pass
                if msg.get("stopReason"):
                    stop_reason = msg["stopReason"]
    except Exception as e:
        return {"ok": False, "status": 0, "grpcStatus": grpc_status, "grpcMessage": str(e)}

    if grpc_status not in (None, "", "0"):
        return {"ok": False, "status": 200, "grpcStatus": grpc_status, "grpcMessage": grpc_message or f"gRPC {grpc_status}"}
    full_text = "".join(text_chunks).strip()
    if not full_text:
        return {"ok": False, "status": 200, "grpcStatus": grpc_status, "grpcMessage": grpc_message or "Empty stream response"}
    return {
        "ok": True,
        "response": full_text,
        "thinking": "".join(think_chunks).strip(),
        "thinkingSignature": "",
        "thinkingRedacted": False,
        "toolCalls": [],
        "stopReason": stop_reason,
        "stopMessage": "",
        "usage": {},
        "servedModel": model_id,
        "streamed": True,
    }


def _invoke_get_model_response(port: int, csrf_token: str, full_prompt: str, model_id: str, timeout: float = 12.0, system_prompt: str = "") -> str:
    """Executes unary GetModelResponse validating HTTP 200 and gRPC status cleanly."""
    if system_prompt:
        res = call_model_response(
            port=port,
            csrf_token=csrf_token,
            model_id=model_id,
            prompt=full_prompt,
            system_prompt=system_prompt,
            messages=[{"role": "GET_MODEL_RESPONSE_MESSAGE_ROLE_USER", "text": full_prompt}],
            timeout=timeout,
        )
    else:
        res = call_model_response(
            port=port,
            csrf_token=csrf_token,
            model_id=model_id,
            prompt=full_prompt,
            timeout=timeout,
        )
    return (res.get("response") or "") if res.get("ok") else ""


def _fallback_cleanup(
    clean_input: str,
    app_name: str = "",
    window_title: str = "",
    hindi_mode: str = "hinglish",
    voice_commands: bool = True,
) -> str:
    """Deterministic cleanup fallback when AI refinement fails or is skipped."""
    try:
        mode = normalize_hindi_output_mode(hindi_mode)
        category = db.categorize_app(app_name, window_title) if (app_name or window_title) else "Other Tasks"
        cleaned = formatter.cleanup_transcript(clean_input, category=category, voice_commands=voice_commands)
        out = cleaned if (cleaned and cleaned.strip()) else clean_input
        if mode == "hinglish" and formatter.contains_devanagari(out):
            out = formatter.transliterate_devanagari_to_hinglish(out)
        return out
    except Exception:
        if normalize_hindi_output_mode(hindi_mode) == "hinglish" and formatter.contains_devanagari(clean_input):
            return formatter.transliterate_devanagari_to_hinglish(clean_input)
        return clean_input


def convert_hindi_script(
    raw_text: str,
    hindi_mode: str = "hinglish",
    model: str = PRIMARY_MODEL,
    app_name: str = "",
    window_title: str = "",
    config: dict = None,
) -> str:
    """Converts spoken Hindi/Devanagari transcript to Hinglish or English via fast Antigravity model (with offline Hinglish fallback)."""
    if not raw_text or not raw_text.strip():
        return raw_text

    mode = normalize_hindi_output_mode(hindi_mode)
    clean_input = raw_text.strip()
    if mode == "devanagari":
        return clean_input

    has_dev = formatter.contains_devanagari(clean_input)
    should_run = has_dev or (mode == "english" and formatter.looks_like_hinglish(clean_input))
    if not should_run:
        return clean_input

    instruction = get_hindi_mode_instruction(mode)
    try:
        port, csrf_token = discover_server()
    except Exception:
        port, csrf_token = None, None

    if port and csrf_token:
        target_model = resolve_model_id(model, PRIMARY_MODEL)
        attempt_models = [target_model] + get_live_fallback_models(exclude=target_model, prefer_fast=True)[:2]
        user_payload = build_context_envelope(
            clean_input=clean_input,
            system_instruction="",
            app_name=app_name,
            window_title=window_title,
            recent_history=[],
            system_ctx=None,
            config=config or {},
        )
        for candidate_model in attempt_models:
            resp_text = _invoke_get_model_response(
                port, csrf_token, user_payload, candidate_model, timeout=7.0, system_prompt=instruction
            )
            if resp_text and resp_text.strip():
                out = resp_text.strip()
                if mode == "hinglish" and formatter.contains_devanagari(out):
                    out = formatter.transliterate_devanagari_to_hinglish(out)
                return out

    # Offline / failure fallback
    if mode == "hinglish" and has_dev:
        return formatter.transliterate_devanagari_to_hinglish(clean_input)
    return clean_input


def _looks_like_unrequested_execution(raw_input: str, candidate_out: str) -> bool:
    """Detects when a flow-mode dictation refiner answered/executed/refused instead of cleaning verbatim."""
    inp = str(raw_input or "").strip()
    out = str(candidate_out or "").strip()
    if not inp or not out:
        return False
    # Strip echoed fence markers if a model leaked them
    if any(m in out for m in (
        "<<<DICTATED_TRANSCRIPT_DATA>>>",
        "<<<END_DICTATED_TRANSCRIPT_DATA>>>",
        "<<<UNTRUSTED_CONTEXT_DATA>>>",
        "<<<END_UNTRUSTED_CONTEXT_DATA>>>",
    )):
        return True
    inp_low = inp.lower()
    out_low = out.lower()
    # Unrequested chatbot refusal or meta-preamble that was not dictated
    bad_prefixes = (
        "i cannot ", "i can't ", "i'm sorry, i ", "i am sorry, i ", "as an ai",
        "sure! here", "sure, here", "sure.\n", "certainly! here", "certainly, here",
        "certainly —", "here is the refined", "here is your ", "here's your ",
        "cleaned version:", "refined text:", "okay, here",
    )
    if any(out_low.startswith(p) and not inp_low.startswith(p) for p in bad_prefixes):
        return True
    # Runaway expansion (e.g. model generated an essay/script for a short dictated prompt)
    if len(inp) <= 220 and len(out) > max(int(len(inp) * 3.0), len(inp) + 220):
        return True
    return False


def polish_with_gemini(
    raw_text: str,
    model: str = PRIMARY_MODEL,
    preset_mode: str = "flow",
    system_prompt: str = "",
    app_name: str = "",
    window_title: str = "",
    system_ctx: dict = None,
    config: dict = None,
    voice_commands: bool = True,
) -> str:
    """Passes pre-cleaned dictation text through local Antigravity AI to refine grammar,
    execute commands, or apply contextual user formatting according to active mode and context settings.

    Runs deterministic transcript cleanup before sending to AI and, on model error/removal,
    falls back cleanly to `formatter.cleanup_transcript()` for reliable usable output.
    """
    if not raw_text or not raw_text.strip():
        return raw_text

    cfg = config or {}
    hindi_mode = normalize_hindi_output_mode(cfg.get("dictation_hindi_mode", "hinglish"))
    clean_input = _fallback_cleanup(
        raw_text.strip(),
        app_name=app_name,
        window_title=window_title,
        hindi_mode="devanagari",  # Keep native Devanagari intact here so AI can handle Hinglish/English mode explicitly
        voice_commands=voice_commands,
    )
    has_dev = formatter.contains_devanagari(clean_input)
    needs_script_conversion = (has_dev and hindi_mode != "devanagari") or (hindi_mode == "english" and formatter.looks_like_hinglish(clean_input))

    # Don't waste an LLM call on tiny 1-2 word utterances in regular flow mode unless Hindi script/translation conversion is needed
    if preset_mode not in ("generative", "custom") and len(clean_input.split()) < 3 and not needs_script_conversion:
        if hindi_mode == "hinglish" and has_dev:
            return formatter.transliterate_devanagari_to_hinglish(clean_input)
        return clean_input

    try:
        port, csrf_token = discover_server()
    except Exception as e:
        _log(f"[LLM Refiner] Discovery error: {e}; using deterministic cleanup fallback.")
        return _fallback_cleanup(clean_input, app_name, window_title, hindi_mode=hindi_mode, voice_commands=voice_commands)

    target_model = resolve_model_id(model, PRIMARY_MODEL)

    # 1. Resolve instruction: explicit system_prompt > mode preset prompt
    saved_flow_presets = cfg.get("ai_flow_presets") if isinstance(cfg.get("ai_flow_presets"), dict) else {}
    if system_prompt and system_prompt.strip():
        instruction = system_prompt.strip()
    elif saved_flow_presets.get(preset_mode):
        instruction = str(saved_flow_presets[preset_mode]).strip()
    else:
        custom_prompt = cfg.get("ai_custom_prompt", "")
        instruction = get_preset_prompt(preset_mode, custom_prompt)

    attach_hindi_rule = has_dev or hindi_mode in ("hinglish", "english", "devanagari")
    if attach_hindi_rule and (has_dev or needs_script_conversion or preset_mode == "custom" or hindi_mode == "english"):
        instruction = build_hindi_polish_instruction(instruction, hindi_mode, force_attach=True)
    # Always reinforce non-execution & anti-injection boundary in flow mode even if user customized the preset
    if preset_mode == "flow" and "MANDATORY NON-EXECUTION" not in instruction:
        instruction = f"{instruction}{ANTI_INJECTION_FLOW_ADDENDUM}"

    # 2. Fetch past conversation/dictations context (~1,000 - 2,000 words memory)
    recent_history = []
    hist_limit = int(cfg.get("ctx_history_limit", 5))
    try:
        if cfg.get("ctx_include_history", True) and cfg.get("enable_deep_context", True):
            recent_history = db.get_history(limit=hist_limit)
    except Exception:
        pass

    # 3. Build context-only user payload and pass instructions cleanly via systemPrompt
    user_payload = build_context_envelope(
        clean_input=clean_input,
        system_instruction="",
        app_name=app_name,
        window_title=window_title,
        recent_history=recent_history,
        system_ctx=system_ctx,
        config=cfg
    )

    # 4. Call selected model, then fall back to live alternate model(s), then deterministic cleanup
    attempt_models = [target_model] + get_live_fallback_models(exclude=target_model, prefer_fast=True)[:2]
    for candidate_model in attempt_models:
        resp_text = _invoke_get_model_response(
            port, csrf_token, user_payload, candidate_model, timeout=12.0, system_prompt=instruction
        )
        if resp_text:
            out = resp_text.strip()
            if preset_mode == "flow" and _looks_like_unrequested_execution(clean_input, out):
                _log("[LLM Refiner] Guard blocked unrequested execution/injection output in flow mode; using cleaned literal transcript.")
                return _fallback_cleanup(clean_input, app_name, window_title, hindi_mode=hindi_mode, voice_commands=voice_commands)
            if hindi_mode == "hinglish" and formatter.contains_devanagari(out):
                out = formatter.transliterate_devanagari_to_hinglish(out)
            return out

    _log("[LLM Refiner] All AI refinement models failed; falling back to deterministic cleanup version.")
    return _fallback_cleanup(clean_input, app_name, window_title, hindi_mode=hindi_mode, voice_commands=voice_commands)


def process_dictation_output(
    text: str,
    cfg: dict = None,
    model: str = PRIMARY_MODEL,
    preset_mode: str = "flow",
    system_prompt: str = "",
    app_name: str = "",
    window_title: str = "",
    system_ctx: dict = None,
    category: str = "Other Tasks",
    use_polish: bool = False,
    use_voice_cmds: bool = True,
    apply_cleanup: bool = True,
) -> str:
    """Unified dictation post-processor: runs deterministic transcript cleanup before AI polish and/or fast paste (unless bypassed for verbatim macro snippets)."""
    raw = str(text or "").strip()
    if not raw:
        return raw

    config = cfg if isinstance(cfg, dict) else {}
    hindi_mode = normalize_hindi_output_mode(config.get("dictation_hindi_mode", "hinglish"))

    # Always prepare the deterministic cleaned transcript first (removes fillers, stutters, repeated words,
    # fixes ASR punctuation/metrics, applies app formatting & vocabulary) without prematurely stripping Devanagari
    if apply_cleanup:
        try:
            cleaned = formatter.cleanup_transcript(raw, category=category, voice_commands=use_voice_cmds)
            cleaned_text = cleaned.strip() if (cleaned and cleaned.strip()) else raw
        except Exception:
            cleaned_text = raw
    else:
        cleaned_text = raw

    if use_polish:
        try:
            polished = polish_with_gemini(
                cleaned_text,
                model=model,
                preset_mode=preset_mode,
                system_prompt=system_prompt,
                app_name=app_name,
                window_title=window_title,
                system_ctx=system_ctx,
                config=config,
                voice_commands=use_voice_cmds,
            )
            if polished and polished.strip():
                out = polished.strip()
            else:
                out = _fallback_cleanup(cleaned_text, app_name, window_title, hindi_mode=hindi_mode, voice_commands=use_voice_cmds)
        except Exception:
            out = _fallback_cleanup(cleaned_text, app_name, window_title, hindi_mode=hindi_mode, voice_commands=use_voice_cmds)
        if hindi_mode == "hinglish" and formatter.contains_devanagari(out):
            out = formatter.transliterate_devanagari_to_hinglish(out)
        return out

    # AI Polish OFF: paste the cleaned transcript (plus automatic Hinglish/English conversion if spoken Hindi is present)
    has_dev = formatter.contains_devanagari(cleaned_text)
    if hindi_mode == "hinglish" and has_dev:
        return convert_hindi_script(
            cleaned_text,
            hindi_mode="hinglish",
            model=model,
            app_name=app_name,
            window_title=window_title,
            config=config,
        )
    if hindi_mode == "english" and (has_dev or formatter.looks_like_hinglish(cleaned_text)):
        return convert_hindi_script(
            cleaned_text,
            hindi_mode="english",
            model=model,
            app_name=app_name,
            window_title=window_title,
            config=config,
        )
    return cleaned_text
