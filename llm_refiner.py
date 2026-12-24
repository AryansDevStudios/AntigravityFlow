import hashlib
import http.client
import io
import json
import os
import re
import shutil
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

# Thread-local keep-alive TLS connection pool for local Language Server (127.0.0.1)
_TLS_LOCAL = threading.local()
_TLS_CONN_LOCK = threading.Lock()
_TLS_ALL_CONNS = []
_TLS_MAX_IDLE_SEC = 45.0
_AUTH_STATE_CACHE_LOCK = threading.Lock()
_AUTH_STATE_CACHE = {"sig": None, "result": None}


def reset_tls_connections(port: int = None):
    """Closes pooled keep-alive TLS connections (all or for a specific port)."""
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


def _borrow_tls_conn(port: int, timeout: float = 1.5, token_key: str = ""):
    """Returns a reusable thread-local HTTPSConnection for (127.0.0.1:port, csrf_token)."""
    p = int(port)
    key = (p, str(token_key or ""))
    cur_cls = http.client.HTTPSConnection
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

    conn = cur_cls("127.0.0.1", p, context=ctx, timeout=float(timeout))
    rec = {"port": p, "key": key, "cls": cur_cls, "conn": conn, "ts": now}
    pool[key] = rec
    with _TLS_CONN_LOCK:
        if len(_TLS_ALL_CONNS) > 64:
            _TLS_ALL_CONNS[:] = [e for e in _TLS_ALL_CONNS if e.get("conn") is not None]
        _TLS_ALL_CONNS.append(rec)
    return conn


def _discard_tls_conn(port: int, token_key: str = None):
    p = int(port)
    pool = getattr(_TLS_LOCAL, "conns", None)
    if isinstance(pool, dict):
        keys_to_drop = (
            [(p, str(token_key))]
            if token_key is not None
            else [k for k in list(pool.keys()) if isinstance(k, tuple) and k[0] == p]
        )
        for k in keys_to_drop:
            entry = pool.pop(k, None)
            if entry and entry.get("conn") is not None:
                try:
                    entry["conn"].close()
                except Exception:
                    pass
                entry["conn"] = None


def _grpc_web_post(port: int, csrf_token: str, method: str, frame_bytes: bytes, timeout: float = 1.5) -> tuple:
    """Executes gRPC-web POST over keep-alive TLS with one clean reconnect retry on stale socket."""
    tok_str = str(csrf_token or "")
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
            conn = _borrow_tls_conn(port, timeout=timeout, token_key=tok_str)
            conn.request("POST", path, body=frame_bytes, headers=headers)
            res = conn.getresponse()
            raw = res.read()
            gs = res.getheader("grpc-status")
            gm = res.getheader("grpc-message") or ""
            pool = getattr(_TLS_LOCAL, "conns", None)
            key = (int(port), tok_str)
            if isinstance(pool, dict) and key in pool:
                pool[key]["ts"] = time.monotonic()
            # Drop socket if server closes or rejects auth so unauthenticated sockets never stay pooled
            conn_hdr = (res.getheader("connection") or "").lower()
            if "close" in conn_hdr or gs in ("16", "7"):
                _discard_tls_conn(port, token_key=tok_str)
            return res.status, gs, gm, raw
        except (http.client.HTTPException, OSError, ssl.SSLError) as e:
            last_exc = e
            _discard_tls_conn(port, token_key=tok_str)
            if attempt == 0:
                continue
        except Exception as e:
            last_exc = e
            _discard_tls_conn(port, token_key=tok_str)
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

def _save_server_cache(port, csrf_token, spawned_pid=None, is_hub=False, auth_fingerprint=""):
    """Persists active port, token, server role, and auth fingerprint for safe cache validation."""
    payload = {"port": port, "csrf_token": csrf_token, "is_hub": bool(is_hub)}
    if spawned_pid:
        payload["spawned_pid"] = spawned_pid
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
    """Removes cached server connection files and resets pooled TLS sockets."""
    reset_tls_connections()
    for cache_file in _get_cache_paths():
        try:
            if os.path.exists(cache_file):
                os.remove(cache_file)
        except Exception:
            pass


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

    any_vscdb_present = False
    resolved = None
    for db_path in candidates:
        if not db_path or not os.path.isfile(db_path):
            continue
        conn = None
        try:
            uri_path = f"file:{db_path}?mode=ro"
            conn = sqlite3.connect(uri_path, uri=True, timeout=0.8)
            has_table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ItemTable' LIMIT 1"
            ).fetchone()
            if not has_table:
                continue
            any_vscdb_present = True
            row = conn.execute(
                "SELECT value FROM ItemTable WHERE key = ? LIMIT 1",
                ("antigravityAuthStatus",),
            ).fetchone()
            if row and row[0]:
                data = json.loads(row[0]) or {}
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
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    if resolved is None:
        if any_vscdb_present:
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


def detect_antigravity_installation(check_running_process: bool = True) -> dict:
    """Detects whether Google Antigravity (App, IDE, CLI, or Language Server) is installed on the system."""
    local_app = os.environ.get('LOCALAPPDATA', '')
    prog_files = os.environ.get('PROGRAMFILES', '')
    prog_x86 = os.environ.get('PROGRAMFILES(X86)', '')

    ls_path = find_language_server_binary()
    app_path = None
    cli_path = None
    install_dir = None
    source = None
    running = False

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

    if check_running_process:
        try:
            for p in psutil.process_iter(['name', 'exe']):
                pname = (p.info.get('name') or '').lower()
                pexe = (p.info.get('exe') or '')
                if 'antigravityflow' in pname or 'antigravityflow' in pexe.lower():
                    continue
                if pname in ('antigravity.exe', 'antigravity ide.exe', 'agy.exe') or 'language_server' in pname:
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

def _kill_pid_tree_if_standalone(pid: int):
    """Terminates standalone language_server spawned by AntigravityFlow (never touches Antigravity IDE's own LS)."""
    try:
        p = psutil.Process(int(pid))
        pname = (p.name() or '').lower()
        if 'language_server' not in pname:
            return
        cmdline = ' '.join(p.cmdline() or []).lower()
        # Only kill standalone instances started without --host_bridge_url (not owned by Antigravity IDE)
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
    global _SPAWNED_LS_PROC
    if _SPAWNED_LS_PROC:
        try:
            _kill_pid_tree_if_standalone(_SPAWNED_LS_PROC.pid)
            _SPAWNED_LS_PROC.terminate()
            _SPAWNED_LS_PROC.wait(timeout=1.0)
        except Exception:
            try:
                _SPAWNED_LS_PROC.kill()
            except Exception:
                pass
        _SPAWNED_LS_PROC = None

    # Also clean up cached standalone spawned_pid if still alive from earlier CLI worker
    for cache_file in _get_cache_paths():
        try:
            if os.path.exists(cache_file):
                with open(cache_file, "r", encoding="utf-8") as f:
                    data = json.load(f) or {}
                spid = data.get("spawned_pid")
                if spid:
                    _kill_pid_tree_if_standalone(spid)
                    data.pop("spawned_pid", None)
                    with open(cache_file, "w", encoding="utf-8") as fw:
                        json.dump(data, fw)
        except Exception:
            pass

def _get_installed_antigravity_version() -> str:
    """Detects installed Antigravity desktop/IDE version dynamically for LS metadata headers."""
    local_app = os.environ.get('LOCALAPPDATA', '')
    for prod_path in (
        os.path.join(local_app, 'Programs', 'Antigravity IDE', 'resources', 'app', 'product.json'),
        os.path.join(local_app, 'Programs', 'Antigravity', 'resources', 'app', 'product.json'),
    ):
        if prod_path and os.path.isfile(prod_path):
            try:
                with open(prod_path, 'r', encoding='utf-8') as f:
                    pj = json.load(f) or {}
                ver = pj.get('ideVersion') or pj.get('version')
                if ver:
                    return str(ver).strip()
            except Exception:
                pass
    if os.name == 'nt':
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
                                        m = re.search(r'(\d+\.\d+(?:\.\d+)?)', str(disp))
                                        if m:
                                            return m.group(1)
                            except Exception:
                                continue
                except Exception:
                    continue
        except Exception:
            pass
    return "2.41.1"


def start_language_server_process():
    """Attempts to auto-launch language_server.exe with explicit port and token if not running."""
    global _SPAWNED_LS_PROC, _SPAWNED_LS_PORT, _SPAWNED_LS_TOKEN
    ls_bin = find_language_server_binary()
    if not ls_bin:
        _log("[LLM Refiner] Notice: language_server.exe binary not found in standard paths.")
        return None
    try:
        csrf_token = str(uuid.uuid4())
        chosen_port = find_available_port(start_port=57071)
        ide_version = _get_installed_antigravity_version()
        cmd = [
            ls_bin,
            "--standalone",
            "--override_ide_name", "antigravity",
            "--subclient_type", "hub",
            "--override_ide_version", ide_version,
            "--override_user_agent_name", "antigravity",
            "--https_server_port", str(chosen_port),
            "--csrf_token", csrf_token,
            "--app_data_dir", "antigravity",
            "--api_server_url", "https://generativelanguage.googleapis.com",
            "--cloud_code_endpoint", "https://daily-cloudcode-pa.googleapis.com",
            "--disable_telemetry=true",
            "--use_local_chrome=false",
            "--max_num_tracked_workspaces=2",
            "--limit_go_max_procs=2"
        ]
        ls_env = os.environ.copy()
        ls_env.setdefault("GOGC", "50")
        ls_env.setdefault("GOMEMLIMIT", "128MiB")
        flags = 0
        if os.name == 'nt':
            flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000) | getattr(subprocess, 'DETACHED_PROCESS', 0x00000008)
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            env=ls_env,
            close_fds=True
        )
        _SPAWNED_LS_PROC = proc
        _SPAWNED_LS_PORT = chosen_port
        _SPAWNED_LS_TOKEN = csrf_token
        _log(f"[LLM Refiner] Auto-started language_server.exe (PID: {proc.pid}, ver: {ide_version}) on port {chosen_port}")
        return proc
    except Exception as e:
        _log(f"[LLM Refiner] Notice: Could not auto-start language_server: {e}")
        return None

def _post_grpc_json(port: int, csrf_token: str, method: str, payload: dict = None, timeout: float = 1.5) -> tuple:
    """Executes gRPC-web+json POST via keep-alive pool returning (ok: bool, grpc_status: str|None, data: dict)."""
    if not port or not csrf_token:
        return False, "missing_creds", {}
    try:
        body_bytes = make_grpc_web_frame(json.dumps(payload or {}).encode("utf-8"))
        status, gs, _gm, raw = _grpc_web_post(port, csrf_token, method, body_bytes, timeout=timeout)
        if status != 200 or gs in ("16", "7"):
            return False, gs or str(status), {}
        if gs is not None and gs not in ("0", ""):
            return False, gs, {}
        if len(raw) >= 5:
            length = int.from_bytes(raw[1:5], "big")
            parsed = json.loads(raw[5:5+length].decode("utf-8", errors="replace")) or {}
            return True, gs, parsed
        return False, "empty", {}
    except Exception as e:
        return False, str(e), {}


def _probe_https_port(port: int, csrf_token: str, timeout: float = 0.6) -> bool:
    """Verifies BOTH TLS responsiveness and CSRF token authentication on the language server."""
    ok, _gs, data = _post_grpc_json(port, csrf_token, "GetUserStatus", {}, timeout=timeout)
    return bool(ok and isinstance(data, dict))


def _probe_live_auth_on_server(port: int, csrf_token: str, timeout: float = 1.5) -> dict:
    """Queries live HasAuthToken, GetAuthStatus, and GetUserStatus on an active language server."""
    ok_us, gs_us, us_data = _post_grpc_json(port, csrf_token, "GetUserStatus", {}, timeout=timeout)
    ok_as, _gs_as, as_data = _post_grpc_json(port, csrf_token, "GetAuthStatus", {}, timeout=timeout)
    ok_ht, _gs_ht, ht_data = _post_grpc_json(port, csrf_token, "HasAuthToken", {}, timeout=timeout)

    user_status = (us_data.get("userStatus") or {}) if (ok_us and isinstance(us_data, dict)) else {}
    auth_res = (as_data.get("authResult") or {}) if (ok_as and isinstance(as_data, dict)) else {}
    has_valid_auth = auth_res.get("hasValidAuth") if isinstance(auth_res, dict) and "hasValidAuth" in auth_res else None
    has_token = ht_data.get("hasToken") if (ok_ht and isinstance(ht_data, dict) and "hasToken" in ht_data) else None
    supports_unified = bool(ht_data.get("supportsUnifiedLogin", False)) if isinstance(ht_data, dict) else False

    email = str(user_status.get("email") or "").strip()
    name = str(user_status.get("name") or "").strip()
    authenticated = bool(
        ok_us
        and (has_valid_auth is not False)
        and (has_token is not False)
        and (email or name)
    )
    return {
        "reachable": bool(ok_us or ok_as or ok_ht),
        "grpc_status": gs_us,
        "authenticated": authenticated,
        "has_valid_auth": has_valid_auth,
        "has_token": has_token,
        "supports_unified_login": supports_unified,
        "email": email,
        "name": name,
        "user_status": user_status if authenticated else {},
    }


def _find_running_hub_servers():
    """Finds live Antigravity Desktop/IDE Hub language_server instances via daemon hub_*.json discovery files."""
    user_prof = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    daemon_dirs = [
        os.path.join(user_prof, ".gemini", "antigravity", "daemon"),
        os.path.join(user_prof, ".gemini", "antigravity-ide", "daemon"),
    ]
    live_ls_procs = {}
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            pname = (p.info.get("name") or "").lower()
            if "language_server" in pname:
                cmd = " ".join(p.info.get("cmdline") or [])
                live_ls_procs[int(p.info["pid"])] = ("--host_bridge_url" in cmd.lower(), cmd)
        except Exception:
            continue

    hub_candidates = []
    for ddir in daemon_dirs:
        if not ddir or not os.path.isdir(ddir):
            continue
        try:
            for fname in os.listdir(ddir):
                if not (fname.startswith("hub_") and fname.endswith(".json")):
                    continue
                fpath = os.path.join(ddir, fname)
                try:
                    mtime = os.path.getmtime(fpath)
                    with open(fpath, "r", encoding="utf-8") as f:
                        data = json.load(f) or {}
                    pid = int(data.get("pid") or 0)
                    https_port = int(data.get("httpsPort") or 0)
                    csrf_token = str(data.get("csrfToken") or "").strip()
                    if pid not in live_ls_procs or not https_port or not csrf_token:
                        continue
                    is_host_bridge, _cmd = live_ls_procs[pid]
                    hub_candidates.append({
                        "pid": pid,
                        "port": https_port,
                        "csrf_token": csrf_token,
                        "is_host_bridge": bool(is_host_bridge),
                        "mtime": mtime,
                    })
                except Exception:
                    continue
        except Exception:
            continue

    # Prefer live Antigravity Desktop/IDE host-bridge Hubs first, newest first
    hub_candidates.sort(key=lambda x: (1 if x["is_host_bridge"] else 0, x["mtime"]), reverse=True)
    return hub_candidates


def _probe_running_servers():
    """Finds the authoritative live Antigravity language_server (Hub first, standalone second),
    automatically invalidating stale standalone processes after account switches or sign-out."""
    local_auth = get_antigravity_local_auth_state()
    local_signed_out = (local_auth.get("vscdb_present") and local_auth.get("signed_in") is False)
    local_fp = local_auth.get("fingerprint") or ""
    local_email = (local_auth.get("email") or "").strip().lower()

    # 1. Check live Antigravity Desktop / IDE Hub servers first (hub_*.json)
    # Real Hubs receive live login/logout & account-switch updates directly from Antigravity.
    for hub in _find_running_hub_servers():
        if _probe_https_port(hub["port"], hub["csrf_token"], timeout=0.55):
            # Retire any redundant detached standalone server if live Desktop Hub is active
            if hub["is_host_bridge"]:
                terminate_spawned_language_server()
            _save_server_cache(
                hub["port"],
                hub["csrf_token"],
                spawned_pid=None if hub["is_host_bridge"] else hub["pid"],
                is_hub=hub["is_host_bridge"],
                auth_fingerprint=local_fp,
            )
            return hub["port"], hub["csrf_token"]

    # If user explicitly signed out of Antigravity Desktop and no live Hub is running,
    # retire any detached standalone server so stale OAuth creds in RAM are never reused.
    if local_signed_out:
        terminate_spawned_language_server()
        _clear_server_caches()
        return None, None

    # 2. Fast Cache Check: Only reuse cached server if fingerprint & auth match current account
    for cache_path in _get_cache_paths():
        if os.path.exists(cache_path):
            try:
                with open(cache_path, "r", encoding="utf-8") as f:
                    c = json.load(f) or {}
                cached_port = c.get("port")
                cached_token = c.get("csrf_token")
                cached_fp = c.get("auth_fingerprint") or ""
                if local_fp and cached_fp and cached_fp != local_fp:
                    try:
                        os.remove(cache_path)
                    except Exception:
                        pass
                    continue
                if cached_port and cached_token and _probe_https_port(cached_port, cached_token, timeout=0.5):
                    live_auth = _probe_live_auth_on_server(cached_port, cached_token, timeout=0.8)
                    live_email = (live_auth.get("email") or "").strip().lower()
                    if local_email and live_email and live_email != local_email:
                        terminate_spawned_language_server()
                        _clear_server_caches()
                        continue
                    return cached_port, cached_token
                try:
                    os.remove(cache_path)
                except Exception:
                    pass
            except Exception:
                pass

    # 3. Check all running language_server processes on the system via psutil (standalone fallback)
    candidates = []
    for p in psutil.process_iter(['name', 'cmdline', 'pid']):
        try:
            name = (p.info.get('name') or '').lower()
            if 'language_server' in name:
                cmd = ' '.join(p.info.get('cmdline') or [])
                candidates.append((0 if '--host_bridge_url' in cmd.lower() else 1, p))
        except Exception:
            continue
    candidates.sort(key=lambda item: item[0])

    for _prio, server_proc in candidates:
        try:
            cmd_list = server_proc.info.get('cmdline') or []
            cmd = ' '.join(cmd_list)
            token_match = re.search(r'--csrf_token[=\s]+([^\s"\']+)', cmd, re.IGNORECASE)
            csrf_token = token_match.group(1) if token_match else None
            if not csrf_token:
                continue

            ports = []
            p_match = re.search(r'--https_server_port[=\s]+(\d+)', cmd)
            if p_match:
                try:
                    p_val = int(p_match.group(1))
                    if p_val > 0:
                        ports.append(p_val)
                except Exception:
                    pass

            try:
                for conn in server_proc.net_connections(kind='inet'):
                    if getattr(conn, 'status', '') == 'LISTEN' and conn.laddr:
                        lp = int(conn.laddr.port)
                        if lp not in ports:
                            ports.append(lp)
            except Exception:
                pass

            if not ports:
                try:
                    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000) if os.name == 'nt' else 0
                    out = subprocess.check_output(['netstat', '-ano'], text=True, timeout=2.0, creationflags=flags)
                    pid_str = str(server_proc.pid)
                    for line in out.splitlines():
                        if pid_str in line and 'LISTENING' in line:
                            m = re.search(r'(?:127\.0\.0\.1|0\.0\.0\.0):(\d+)', line)
                            if m:
                                p_val = int(m.group(1))
                                if p_val not in ports:
                                    ports.append(p_val)
                except Exception:
                    pass

            hb_match = re.search(r'--host_bridge_url=https?://127\.0\.0\.1:(\d+)', cmd)
            if hb_match:
                try:
                    hb_port = int(hb_match.group(1))
                    for candidate in (hb_port + 1, hb_port):
                        if candidate not in ports:
                            ports.append(candidate)
                except Exception:
                    pass

            for candidate in (57071, 57072, 57073, 57074, 57075, 61906, 61907):
                if candidate not in ports:
                    ports.append(candidate)

            is_standalone = '--host_bridge_url' not in cmd.lower()
            for port in ports:
                if _probe_https_port(port, csrf_token, timeout=0.5):
                    # Verify standalone process doesn't belong to a stale/different account
                    if is_standalone and local_email:
                        live_auth = _probe_live_auth_on_server(port, csrf_token, timeout=0.8)
                        live_email = (live_auth.get("email") or "").strip().lower()
                        if live_email and live_email != local_email:
                            _kill_pid_tree_if_standalone(server_proc.pid)
                            _clear_server_caches()
                            break
                    _save_server_cache(
                        port,
                        csrf_token,
                        spawned_pid=server_proc.pid if is_standalone else None,
                        is_hub=not is_standalone,
                        auth_fingerprint=local_fp,
                    )
                    return port, csrf_token
        except Exception:
            continue

    return None, None


def get_antigravity_auth_status(port: int = None, csrf_token: str = None, allow_start: bool = False) -> dict:
    """Returns authoritative Google Antigravity sign-in & account identity state without returning stale caches."""
    local_auth = get_antigravity_local_auth_state()
    if local_auth.get("vscdb_present") and local_auth.get("signed_in") is False:
        # Verify whether a live Antigravity Desktop Hub overrides or confirms signed-out state
        hub_live = None
        for hub in _find_running_hub_servers():
            if hub.get("is_host_bridge") and _probe_https_port(hub["port"], hub["csrf_token"], timeout=0.5):
                hub_live = _probe_live_auth_on_server(hub["port"], hub["csrf_token"], timeout=1.0)
                break
        if hub_live and hub_live.get("authenticated") and hub_live.get("email"):
            return {
                "installed": True,
                "authenticated": True,
                "logged_out": False,
                "email": hub_live["email"],
                "name": hub_live["name"],
                "fingerprint": local_auth.get("fingerprint") or "",
                "has_valid_auth": True,
                "has_token": True,
                "is_hub_connected": True,
                "user_status": hub_live.get("user_status") or {},
            }
        return {
            "installed": detect_antigravity_installation(check_running_process=False).get("installed", False),
            "authenticated": False,
            "logged_out": True,
            "email": "",
            "name": "",
            "fingerprint": "signed_out",
            "has_valid_auth": False,
            "has_token": False,
            "is_hub_connected": False,
            "user_status": {},
        }

    p, tok = (port, csrf_token) if (port and csrf_token) else discover_server(raise_on_error=False, auto_start=allow_start)
    if p and tok:
        live = _probe_live_auth_on_server(p, tok, timeout=1.5)
        if not live.get("authenticated"):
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
        return {
            "installed": True,
            "authenticated": True,
            "logged_out": False,
            "email": live.get("email") or local_auth.get("email") or "",
            "name": live.get("name") or local_auth.get("name") or "",
            "fingerprint": local_auth.get("fingerprint") or "",
            "has_valid_auth": live.get("has_valid_auth"),
            "has_token": live.get("has_token"),
            "is_hub_connected": True,
            "user_status": live.get("user_status") or {},
        }

    ag_inst = detect_antigravity_installation(check_running_process=False).get("installed", False)
    return {
        "installed": ag_inst,
        "authenticated": bool(local_auth.get("signed_in")) if local_auth.get("vscdb_present") else False,
        "logged_out": bool(local_auth.get("vscdb_present") and local_auth.get("signed_in") is False),
        "email": local_auth.get("email") or "",
        "name": local_auth.get("name") or "",
        "fingerprint": local_auth.get("fingerprint") or "",
        "has_valid_auth": None,
        "has_token": None,
        "is_hub_connected": False,
        "user_status": {},
    }


def discover_server(raise_on_error=True, auto_start=True):
    local_auth = get_antigravity_local_auth_state()
    port, csrf_token = _probe_running_servers()
    if port and csrf_token:
        return port, csrf_token

    # Do not spawn a fresh detached standalone LS when user is explicitly signed out in Antigravity
    if local_auth.get("vscdb_present") and local_auth.get("signed_in") is False:
        if raise_on_error:
            raise RuntimeError(
                "You are signed out of Google Antigravity. Sign in inside the Antigravity app to use AI models and dictation."
            )
        return None, None

    # 4. Not running or unresponsive: Auto-launch standalone process safely under lock
    if auto_start:
        with _LS_START_LOCK:
            port, csrf_token = _probe_running_servers()
            if port and csrf_token:
                return port, csrf_token

            proc = start_language_server_process()
            if proc and _SPAWNED_LS_PORT and _SPAWNED_LS_TOKEN:
                port = _SPAWNED_LS_PORT
                csrf_token = _SPAWNED_LS_TOKEN
                # Poll port for up to 8.0s with 0.8s TLS handshake allowance
                start_poll = time.time()
                while time.time() - start_poll < 8.0:
                    if proc.poll() is not None:
                        break
                    time.sleep(0.25)
                    if _probe_https_port(port, csrf_token, timeout=0.8):
                        _save_server_cache(
                            port,
                            csrf_token,
                            spawned_pid=proc.pid,
                            is_hub=False,
                            auth_fingerprint=local_auth.get("fingerprint") or "",
                        )
                        _log(f"[LLM Refiner] Connected to standalone language_server on port {port} in {time.time() - start_poll:.2f}s")
                        return port, csrf_token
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
    return None, None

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

from prompts import get_preset_prompt, build_context_envelope, PROMPT_AUTHENTIC_FLOW
import db
import formatter

PRIMARY_MODEL = "MODEL_GOOGLE_GEMINI_2_5_FLASH_LITE"
FALLBACK_MODEL = "MODEL_GOOGLE_GEMINI_2_5_FLASH"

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


def get_live_fallback_models(exclude: str = "", prefer_fast: bool = True) -> list:
    """Returns ordered live active model IDs from Antigravity cache (with safe defaults)."""
    cache = _read_live_models_cache()
    candidates = []
    if cache:
        if prefer_fast and cache.get("defaultRefinerModel"):
            candidates.append(cache["defaultRefinerModel"])
        if cache.get("defaultAssistantModel"):
            candidates.append(cache["defaultAssistantModel"])
        for m in cache.get("allModels") or []:
            mid = m.get("modelId")
            if mid and not m.get("disabled"):
                candidates.append(mid)
    for base in (PRIMARY_MODEL, FALLBACK_MODEL, "MODEL_PLACEHOLDER_M556", "MODEL_PLACEHOLDER_M525"):
        if base not in candidates:
            candidates.append(base)
    seen = []
    for c in candidates:
        if c and c != exclude and c not in OBSOLETE_MODEL_IDS and c not in seen:
            seen.append(c)
    return seen


def resolve_model_id(model_name: str, default: str = PRIMARY_MODEL, live_ids: set = None) -> str:
    """Resolves a model alias/key/displayName against live Antigravity models, migrating obsolete IDs."""
    cache = _read_live_models_cache()
    cached_models = cache.get("allModels") or []
    cached_ids = {m.get("modelId") for m in cached_models if m.get("modelId")}

    if not model_name:
        resolved = default
    else:
        resolved = None
        low_req = str(model_name).strip().lower()
        # 1. Exact/key/label match in live-fetched Antigravity catalog
        for m in cached_models:
            mid = m.get("modelId") or ""
            mkey = (m.get("key") or "").lower()
            mlbl = (m.get("label") or "").lower()
            mdisp = (m.get("displayName") or "").lower()
            if str(model_name) == mid or low_req in (mid.lower(), mkey, mlbl, mdisp):
                resolved = mid
                break
        # 2. Compatibility alias lookup or pass-through MODEL_* ID
        if not resolved:
            resolved = LEGACY_KEY_TO_ID.get(low_req, LEGACY_KEY_TO_ID.get(model_name, model_name))

    active_set = live_ids if (live_ids and len(live_ids) > 0) else (cached_ids if len(cached_ids) > 0 else None)
    if resolved in OBSOLETE_MODEL_IDS and (not active_set or resolved not in active_set):
        fallbacks = get_live_fallback_models(prefer_fast=(default == PRIMARY_MODEL))
        return fallbacks[0] if fallbacks else default

    if active_set and resolved not in active_set:
        fallbacks = get_live_fallback_models(prefer_fast=(default == PRIMARY_MODEL))
        for fb in fallbacks:
            if fb in active_set:
                return fb
    return resolved


THINKING_LEVEL_TO_ENUM = {
    "minimal": "GET_MODEL_RESPONSE_THINKING_LEVEL_MINIMAL",
    "low": "GET_MODEL_RESPONSE_THINKING_LEVEL_LOW",
    "medium": "GET_MODEL_RESPONSE_THINKING_LEVEL_MEDIUM",
    "high": "GET_MODEL_RESPONSE_THINKING_LEVEL_HIGH",
    "xhigh": "GET_MODEL_RESPONSE_THINKING_LEVEL_XHIGH",
}


def resolve_thinking_level_enum(model_id: str, requested_level: str = "") -> str:
    """Resolves a GetModelResponseThinkingLevel enum from model metadata and user preference."""
    cache = _read_live_models_cache()
    key_hint = ""
    for m in cache.get("allModels") or []:
        if m.get("modelId") == model_id:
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

    req = str(requested_level or "").strip().lower()
    if req in THINKING_LEVEL_TO_ENUM:
        return THINKING_LEVEL_TO_ENUM[req]
    return ""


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
    encrypted thinkingSignature preservation, native tools, and inline media."""
    headers = {
        "content-type": "application/grpc-web+json",
        "x-codeium-csrf-token": csrf_token,
        "x-grpc-web": "1"
    }

    def _once(msg_list, include_tools=True):
        body = {"model": model_id}
        if system_prompt:
            body["systemPrompt"] = system_prompt
        if msg_list:
            body["messages"] = msg_list
        elif prompt:
            body["prompt"] = prompt
        if media:
            body["media"] = media
        if thinking_level:
            body["thinkingLevel"] = thinking_level
        if include_tools and tools:
            body["tools"] = tools
            body["toolChoice"] = tool_choice or {"mode": "GET_MODEL_RESPONSE_TOOL_CHOICE_MODE_AUTO"}

        try:
            frame = make_grpc_web_frame(json.dumps(body).encode("utf-8"))
            status, gs, gm, raw = _grpc_web_post(port, csrf_token, "GetModelResponse", frame, timeout=timeout)
            if status != 200 or (gs is not None and gs not in ("0", "")):
                _log(f"[LLM Refiner] Model {model_id} gRPC error status={gs}: {gm[:160]}")
                return {"ok": False, "status": status, "grpcStatus": gs, "grpcMessage": gm}
            if len(raw) >= 5:
                length = int.from_bytes(raw[1:5], "big")
                data = json.loads(raw[5:5+length].decode("utf-8", errors="replace")) or {}
                resp_text = (data.get("response") or "").strip()
                if len(resp_text) >= 2 and resp_text[0] == resp_text[-1] and resp_text[0] in ('"', "'"):
                    resp_text = resp_text[1:-1].strip()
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

    result = _once(messages, include_tools=True)
    # If historical thinkingSignature came from another model family, retry cleanly once without signatures
    if (
        not result.get("ok")
        and messages
        and str(result.get("grpcStatus")) == "3"
        and "signature" in (result.get("grpcMessage") or "").lower()
    ):
        result = _once(_strip_message_signatures(messages), include_tools=True)
    return result


def _invoke_get_model_response(port: int, csrf_token: str, full_prompt: str, model_id: str, timeout: float = 12.0, system_prompt: str = "") -> str:
    """Executes unary GetModelResponse validating HTTP 200 and gRPC status cleanly."""
    if system_prompt:
        res = call_model_response(
            port=port,
            csrf_token=csrf_token,
            model_id=model_id,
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


def _fallback_cleanup(clean_input: str, app_name: str = "", window_title: str = "") -> str:
    """Deterministic cleanup fallback when AI refinement fails or is skipped."""
    try:
        category = db.categorize_app(app_name, window_title) if (app_name or window_title) else "Other Tasks"
        cleaned = formatter.cleanup_transcript(clean_input, category=category)
        return cleaned if (cleaned and cleaned.strip()) else clean_input
    except Exception:
        return clean_input


def polish_with_gemini(
    raw_text: str,
    model: str = PRIMARY_MODEL,
    preset_mode: str = "flow",
    system_prompt: str = "",
    app_name: str = "",
    window_title: str = "",
    system_ctx: dict = None,
    config: dict = None
) -> str:
    """Passes raw dictation text through local Antigravity AI to clean grammar,
    execute commands, or apply contextual user formatting according to active mode and context settings.

    On model error/removal, retries live fallback models; if all AI calls fail, falls back to
    deterministic transcript cleanup (`formatter.cleanup_transcript`) for clean usable output.
    """
    if not raw_text or not raw_text.strip():
        return raw_text

    clean_input = raw_text.strip()
    # Don't waste an LLM call on tiny 1-2 word utterances in regular flow mode — still apply local cleanup!
    if preset_mode not in ("generative", "custom") and len(clean_input.split()) < 3:
        return _fallback_cleanup(clean_input, app_name, window_title)

    try:
        port, csrf_token = discover_server()
    except Exception as e:
        _log(f"[LLM Refiner] Discovery error: {e}; using deterministic cleanup fallback.")
        return _fallback_cleanup(clean_input, app_name, window_title)

    target_model = resolve_model_id(model, PRIMARY_MODEL)

    # 1. Resolve instruction: explicit system_prompt > mode preset prompt
    cfg = config or {}
    saved_flow_presets = cfg.get("ai_flow_presets") if isinstance(cfg.get("ai_flow_presets"), dict) else {}
    if system_prompt and system_prompt.strip():
        instruction = system_prompt.strip()
    elif saved_flow_presets.get(preset_mode):
        instruction = str(saved_flow_presets[preset_mode]).strip()
    else:
        custom_prompt = cfg.get("ai_custom_prompt", "")
        instruction = get_preset_prompt(preset_mode, custom_prompt)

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
            return resp_text

    _log("[LLM Refiner] All AI refinement models failed; falling back to deterministic cleanup version.")
    return _fallback_cleanup(clean_input, app_name, window_title)
