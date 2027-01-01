import base64
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta

_DB_LOCK = threading.RLock()
_DB_INITIALIZED = False
_DB_THREAD_LOCAL = threading.local()
_CONFIG_CACHE_LOCK = threading.Lock()
_CONFIG_CACHE = {"key": None, "cfg": None}
_SYNC_TIMER_LOCK = threading.Lock()
_SYNC_TIMER = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOCAL_DATA = os.path.join(BASE_DIR, "data")

# Persistent User Data Vault in %APPDATA% so updates never overwrite history or recordings
appdata = os.environ.get("APPDATA")
if appdata:
    DATA_DIR = os.path.join(appdata, "AntigravityFlow")
else:
    DATA_DIR = LOCAL_DATA

RECORDINGS_DIR = os.path.join(DATA_DIR, "recordings")
HISTORY_PATH = os.path.join(DATA_DIR, "history.json")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
VOCAB_PATH = os.path.join(DATA_DIR, "vocabulary.json")
USER_CACHE_PATH = os.path.join(DATA_DIR, "user_cache.json")
DB_PATH = os.path.join(DATA_DIR, "flow.db")
KEY_RECORDING_LOCK = os.path.join(DATA_DIR, ".key_recording")


def get_assistant_media_dir() -> str:
    """Returns the persistent media attachment directory inside the active DATA_DIR."""
    return os.path.join(DATA_DIR, "assistant_media")

from prompts import (
    PROMPT_AUTHENTIC_FLOW, PROMPT_DEFAULT_CUSTOM,
    PROMPT_ASSISTANT_GENERAL, PROMPT_ASSISTANT_CUSTOM
)

DEFAULT_APP_PROFILE_RULES = [
    {
        "id": "coding",
        "name": "Code & Terminal",
        "match": "code.exe,cursor.exe,antigravity.exe,windowsterminal.exe,wt.exe,powershell.exe,pwsh.exe,cmd.exe",
        "ai_preset_mode": "flow",
        "ai_polish": "inherit",
        "enabled": True,
    },
    {
        "id": "writing",
        "name": "Docs & Email",
        "match": "outlook.exe,olk.exe,winword.exe,thunderbird.exe,gmail,notion",
        "ai_preset_mode": "flow",
        "ai_polish": "inherit",
        "enabled": True,
    },
    {
        "id": "chat",
        "name": "Chat & Messaging",
        "match": "slack.exe,teams.exe,ms-teams.exe,discord.exe,whatsapp.exe,telegram.exe",
        "ai_preset_mode": "flow",
        "ai_polish": "inherit",
        "enabled": True,
    },
]

DEFAULT_CONFIG = {
    "toggle_hotkey": "windows+alt+h",
    "push_to_talk_hotkey": "windows+alt",
    "paste_last_hotkey": "alt+v",
    "undo_paste_hotkey": "alt+z",
    "hotkey": "windows+alt+h",
    "dictation_mode": "both",
    "enable_sound": True,
    "enable_context_cascade": True,
    "start_on_login": True,
    "user_name": "",
    "auto_paste": True,
    "dictation_hindi_mode": "hinglish",
    "enable_ai_polish": True,
    "ai_model": "MODEL_PLACEHOLDER_M198",
    "ai_preset_mode": "flow",
    "ai_custom_prompt": PROMPT_DEFAULT_CUSTOM,
    "ai_system_prompt": PROMPT_AUTHENTIC_FLOW,
    "enable_deep_context": True,
    "ctx_include_window": True,
    "ctx_include_cursor": True,
    "ctx_include_focused_control": True,
    "ctx_include_field_content": True,
    "ctx_include_history": True,
    "ctx_max_field_words": 500,
    "ctx_history_limit": 5,
    "enable_ai_hotkey": True,
    "ai_ptt_hotkey": "windows+ctrl",
    "ai_toggle_hotkey": "windows+ctrl+h",
    "ai_hotkey": "windows+ctrl",
    "ai_hotkey_mode": "both",
    "enable_system_commands": True,
    "ai_execution_mode": "unrestricted",
    "command_timeout_seconds": 0,
    "enable_screen_vision": True,
    "ai_assistant_model": "MODEL_PLACEHOLDER_M198",
    "ai_assistant_thinking_level": "high",
    "ai_assistant_mode": "general",
    "ai_assistant_custom_prompt": PROMPT_ASSISTANT_CUSTOM,
    "ai_assistant_system_prompt": PROMPT_ASSISTANT_GENERAL,
    "tts_service": "auto",
    "tts_voice": "en-IN-NeerjaNeural",
    "tts_local_voice": "",
    "tts_enabled": True,
    "tts_rate": "+0%",
    "tts_auto_speak_voice": True,
    "theme": "auto",
    "dashboard_text_scale": "standard",
    "screen_capture_resolution": "720p",
    "screen_native_resolution": False,
    "keep_dashboard_in_memory": True,
    "auto_mute_media_on_dictate": True,
    "mic_device": "",
    "stop_trailing_ms": 250,
    "audio_retention_days": 0,
    "dictation_retention_days": 0,
    "dictation_max_count": 0,
    "conversation_retention_days": 180,
    "conversation_max_count": 1000,
    "assistant_font_size": 13,
    "assistant_bg_opacity": 92,
    "assistant_window_opacity": 100,
    "assistant_blur": 24,
    "assistant_corner_radius": 14,
    "assistant_accent": "amber",
    "assistant_always_on_top": True,
    "assistant_hide_from_capture": False,
    "assistant_density": "comfortable",
    "assistant_auto_grow": True,
    "pill_visibility": "active_only",
    "pill_layout": "vertical",
    "pill_scale": 1.0,
    "pill_text_size": 11,
    "pill_show_text": False,
    "pill_opacity": 95,
    "pill_blur": 35,
    "pill_sensitivity": 1.2,
    "pill_accent": "gold",
    "pill_position": "right",
    "pill_hide_from_capture": False,
    "pill_show_transcript": True,
    "pill_transcript_size": 12,
    "pill_transcript_opacity": 58,
    "pill_transcript_max_width": 320,
    "pill_auto_orient": True,
    "pill_custom_x": -1,
    "pill_custom_y": -1,
    "update_channel": "stable",
    "auto_check_updates": True,
    "update_check_interval_hours": 24,
    "auto_download_updates": False,
    "auto_install_on_quit": False,
    "update_notifications": True,
    "skipped_update_version": "",
    "smart_cursor_formatting": True,
    "enable_offline_fallback": True,
    "enable_app_profiles": True,
    "app_profile_rules": DEFAULT_APP_PROFILE_RULES,
    "paste_insertion_mode": "auto",
    "enable_voice_commands": True,
    "mic_noise_floor": 0.0065,
    "enable_secret_redaction": True,
    "encrypt_text_history": True,
    "onboarding_completed": False,
    "enable_livetalk_hotkey": True,
    "livetalk_hotkey": "windows+alt+l",
    "livetalk_voice": "Fola",
    "livetalk_playback_speed": 1.0,
    "livetalk_permission_preset": "turbo",
    "livetalk_model": "",
    "livetalk_always_on_top": True,
    "stt_provider": "antigravity",
    "byok_stt_model": "gemini-transcribe-live-1",
    "byok_stt_smart_mode": True,
    "byok_tts_model": "gemini-4-live",
    "byok_tts_voice": "Kore",
    "byok_prompt_dismissed": False,
    "assistant_pinned_prompts": [
        "Look at my screen and explain what is shown.",
        "Inspect the active directory files and summarize the project status.",
        "Explain and improve the text currently on my clipboard.",
    ]
}

class _PooledConnProxy:
    """Wraps a persistent thread-local sqlite3.Connection so legacy `conn.close()` is a no-op."""
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __enter__(self):
        return self._conn.__enter__()

    def __exit__(self, exc_type, exc_val, exc_tb):
        return self._conn.__exit__(exc_type, exc_val, exc_tb)

    def close(self):
        pass


def _is_temp_db_path(target_path: str) -> bool:
    try:
        tmp_dir = os.path.normcase(os.path.abspath(tempfile.gettempdir()))
        abs_p = os.path.normcase(os.path.abspath(target_path or ""))
        return os.path.commonpath([tmp_dir, abs_p]) == tmp_dir
    except Exception:
        return False


def close_cached_db():
    """Closes the calling thread's pooled SQLite connection if any."""
    rec = getattr(_DB_THREAD_LOCAL, "pooled", None)
    _DB_THREAD_LOCAL.pooled = None
    if isinstance(rec, dict) and rec.get("conn") is not None:
        try:
            rec["conn"].close()
        except Exception:
            pass


def checkpoint_and_close_db():
    """Flushes the SQLite WAL journal cleanly and closes the current thread's cached connection."""
    with _DB_LOCK:
        try:
            conn = get_db()
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception:
                pass
        except Exception:
            pass
        finally:
            close_cached_db()


def get_db():
    """Returns a high-concurrency SQLite connection with row factory and per-thread pooling."""
    abs_db = os.path.abspath(DB_PATH)
    if _is_temp_db_path(abs_db):
        # Never hold open handles to temp test DBs so Windows temp dirs delete cleanly
        close_cached_db()
        conn = sqlite3.connect(abs_db, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA temp_store = MEMORY;")
        return conn

    rec = getattr(_DB_THREAD_LOCAL, "pooled", None)
    if isinstance(rec, dict) and rec.get("path") == abs_db and rec.get("conn") is not None:
        return _PooledConnProxy(rec["conn"])

    close_cached_db()
    conn = sqlite3.connect(abs_db, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    _DB_THREAD_LOCAL.pooled = {"path": abs_db, "conn": conn}
    return _PooledConnProxy(conn)

def init_db(force: bool = False):
    global _DB_INITIALIZED
    with _DB_LOCK:
        os.makedirs(DATA_DIR, exist_ok=True)
        os.makedirs(RECORDINGS_DIR, exist_ok=True)
        if _DB_INITIALIZED and not force and os.path.exists(DB_PATH):
            return

        # 1. Create SQLite Schema & Enable WAL once
        conn = get_db()
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
            with conn:
                conn.execute("""
                CREATE TABLE IF NOT EXISTS dictations (
                    id INTEGER PRIMARY KEY,
                    timestamp TEXT,
                    time_str TEXT,
                    date_str TEXT,
                    text TEXT NOT NULL,
                    duration_seconds REAL DEFAULT 0.0,
                    word_count INTEGER DEFAULT 0,
                    wpm INTEGER DEFAULT 0,
                    app_name TEXT DEFAULT 'Desktop',
                    window_title TEXT DEFAULT '',
                    category TEXT DEFAULT 'AI Prompts',
                    session_type TEXT DEFAULT 'dictate',
                    audio_file TEXT DEFAULT '',
                    words_corrected INTEGER DEFAULT 0,
                    dictionary_fixes INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_dictations_id ON dictations(id DESC);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_dictations_date ON dictations(date_str);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_dictations_cat ON dictations(category);")

                conn.execute("""
                CREATE TABLE IF NOT EXISTS user_profile (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    user_name TEXT DEFAULT '',
                    user_email TEXT DEFAULT '',
                    plan_name TEXT DEFAULT '',
                    plan_badge TEXT DEFAULT '',
                    weekly_percent REAL DEFAULT 100.0,
                    five_hour_percent REAL DEFAULT 100.0,
                    weekly_reset TEXT DEFAULT 'Active',
                    five_hour_reset TEXT DEFAULT 'Active',
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """)
                conn.execute("""
                INSERT OR IGNORE INTO user_profile (id, user_name, user_email, plan_name, plan_badge)
                VALUES (1, '', '', '', '');
                """)

                conn.execute("""
                CREATE TABLE IF NOT EXISTS macros (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trigger_keyword TEXT UNIQUE NOT NULL,
                    expansion_text TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    category TEXT DEFAULT 'General',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_macros_trigger ON macros(trigger_keyword);")

                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) FROM macros")
                if cursor.fetchone()[0] == 0:
                    default_macros = [
                        ("macro standup", "## Daily Standup - {date}\n1. **Yesterday:** \n2. **Today:** \n3. **Blockers:** None", "Standup meeting format", "Work"),
                        ("macro email", "Hi there,\n\nHope this email finds you well.\n\nBest regards,\n", "Professional email greeting & closing", "Communication"),
                        ("macro date", "{date}", "Current ISO Date (YYYY-MM-DD)", "General"),
                        ("macro time", "{time}", "Current Time (HH:MM)", "General"),
                        ("macro meeting", "## Meeting Notes: {date} {time}\n- **Attendees:** \n- **Key Points:** \n- **Next Steps:**\n  - [ ] ", "Quick meeting notes template", "Work"),
                        ("macro component", "import React from 'react';\n\nexport const MyComponent = () => {\n  return (\n    <div className=\"p-4\">\n      {cursor}\n    </div>\n  );\n};\n", "React component snippet", "Coding"),
                        ("macro clip", "{clipboard}", "Paste current clipboard buffer", "Utilities")
                    ]
                    for trig, exp, desc, cat in default_macros:
                        conn.execute(
                            "INSERT OR IGNORE INTO macros (trigger_keyword, expansion_text, description, category) VALUES (?, ?, ?, ?)",
                            (trig, exp, desc, cat)
                        )

                conn.execute("""
                CREATE TABLE IF NOT EXISTS app_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """)

                conn.execute("""
                CREATE TABLE IF NOT EXISTS assistant_conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT DEFAULT 'New Conversation',
                    model_id TEXT DEFAULT '',
                    mode TEXT DEFAULT 'general',
                    execution_mode TEXT DEFAULT 'unrestricted',
                    account_email TEXT DEFAULT '',
                    pinned INTEGER DEFAULT 0,
                    message_count INTEGER DEFAULT 0,
                    last_preview TEXT DEFAULT '',
                    created_at INTEGER DEFAULT 0,
                    updated_at INTEGER DEFAULT 0
                );
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_asst_conv_updated ON assistant_conversations(pinned DESC, updated_at DESC);")

                conn.execute("""
                CREATE TABLE IF NOT EXISTS assistant_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    seq INTEGER NOT NULL DEFAULT 0,
                    role TEXT NOT NULL,
                    content TEXT DEFAULT '',
                    thinking TEXT DEFAULT '',
                    thinking_signature TEXT DEFAULT '',
                    tool_calls_json TEXT DEFAULT '',
                    tool_call_id TEXT DEFAULT '',
                    tool_result_is_error INTEGER DEFAULT 0,
                    steps_json TEXT DEFAULT '[]',
                    citations_json TEXT DEFAULT '[]',
                    screen_intel_json TEXT DEFAULT '',
                    attachments_json TEXT DEFAULT '[]',
                    created_at INTEGER DEFAULT 0
                );
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_asst_msgs_conv ON assistant_messages(conversation_id, seq ASC, id ASC);")

                conn.execute("""
                CREATE TABLE IF NOT EXISTS pending_approvals (
                    approval_id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    created_at INTEGER DEFAULT 0
                );
                """)
                os.makedirs(get_assistant_media_dir(), exist_ok=True)

            # Optional FTS5 full-text indexes for instant search across dictations & chat history
            try:
                with conn:
                    conn.execute("""
                    CREATE VIRTUAL TABLE IF NOT EXISTS dictations_fts USING fts5(
                        text, app_name, window_title, content='dictations', content_rowid='id'
                    );
                    """)
                    conn.execute("""
                    CREATE TRIGGER IF NOT EXISTS trg_dictations_ai AFTER INSERT ON dictations BEGIN
                        INSERT INTO dictations_fts(rowid, text, app_name, window_title)
                        VALUES (new.id, new.text, new.app_name, new.window_title);
                    END;
                    """)
                    conn.execute("""
                    CREATE TRIGGER IF NOT EXISTS trg_dictations_ad AFTER DELETE ON dictations BEGIN
                        INSERT INTO dictations_fts(dictations_fts, rowid, text, app_name, window_title)
                        VALUES ('delete', old.id, old.text, old.app_name, old.window_title);
                    END;
                    """)
                    conn.execute("""
                    CREATE TRIGGER IF NOT EXISTS trg_dictations_au AFTER UPDATE OF text, app_name, window_title ON dictations BEGIN
                        INSERT INTO dictations_fts(dictations_fts, rowid, text, app_name, window_title)
                        VALUES ('delete', old.id, old.text, old.app_name, old.window_title);
                        INSERT INTO dictations_fts(rowid, text, app_name, window_title)
                        VALUES (new.id, new.text, new.app_name, new.window_title);
                    END;
                    """)
                    fts_cnt = conn.execute("SELECT COUNT(*) FROM dictations_fts").fetchone()[0]
                    dict_cnt = conn.execute("SELECT COUNT(*) FROM dictations").fetchone()[0]
                    if fts_cnt == 0 and dict_cnt > 0:
                        conn.execute("INSERT INTO dictations_fts(dictations_fts) VALUES('rebuild');")

                    conn.execute("""
                    CREATE VIRTUAL TABLE IF NOT EXISTS assistant_fts USING fts5(
                        conversation_id UNINDEXED, content, content='assistant_messages', content_rowid='id'
                    );
                    """)
                    conn.execute("""
                    CREATE TRIGGER IF NOT EXISTS trg_asst_msgs_ai AFTER INSERT ON assistant_messages BEGIN
                        INSERT INTO assistant_fts(rowid, conversation_id, content)
                        VALUES (new.id, new.conversation_id, new.content);
                    END;
                    """)
                    conn.execute("""
                    CREATE TRIGGER IF NOT EXISTS trg_asst_msgs_ad AFTER DELETE ON assistant_messages BEGIN
                        INSERT INTO assistant_fts(assistant_fts, rowid, conversation_id, content)
                        VALUES ('delete', old.id, old.conversation_id, old.content);
                    END;
                    """)
                    af_cnt = conn.execute("SELECT COUNT(*) FROM assistant_fts").fetchone()[0]
                    am_cnt = conn.execute("SELECT COUNT(*) FROM assistant_messages").fetchone()[0]
                    if af_cnt == 0 and am_cnt > 0:
                        conn.execute("INSERT INTO assistant_fts(assistant_fts) VALUES('rebuild');")
            except Exception:
                pass

            # 2. One-time Auto-Migration from history.json into SQLite on genuinely fresh DB
            cursor = conn.cursor()
            cursor.execute("SELECT value FROM app_meta WHERE key = 'legacy_json_migrated'")
            migrated_row = cursor.fetchone()
            cursor.execute("SELECT COUNT(*) FROM dictations")
            db_count = cursor.fetchone()[0]

            if migrated_row is None:
                if db_count == 0 and os.path.exists(HISTORY_PATH):
                    try:
                        with open(HISTORY_PATH, "r", encoding="utf-8") as f:
                            items = json.load(f)
                        with conn:
                            for it in items:
                                conn.execute("""
                                INSERT OR REPLACE INTO dictations (
                                    id, timestamp, time_str, date_str, text, duration_seconds, word_count, wpm,
                                    app_name, window_title, category, session_type, audio_file, words_corrected, dictionary_fixes
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                                """, (
                                    it.get("id"), it.get("timestamp", ""), it.get("time_str", ""), it.get("date_str", ""),
                                    it.get("text", ""), it.get("duration_seconds", 0.0), it.get("word_count", 0),
                                    it.get("wpm", 0), it.get("app_name", "Desktop"), it.get("window_title", ""),
                                    it.get("category", "AI Prompts"), it.get("session_type", "dictate"),
                                    it.get("audio_file", ""), it.get("words_corrected", 0), it.get("dictionary_fixes", 0)
                                ))
                        print(f"[DB] Successfully migrated {len(items)} dictations into SQLite flow.db!")
                    except Exception as e:
                        print(f"[DB] Migration notice: {e}")
                try:
                    with conn:
                        conn.execute(
                            "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('legacy_json_migrated', '1')"
                        )
                except Exception:
                    pass

            # One-time migration: replace legacy short 15s/30s/60s/120s default command cap with 0 (Unlimited)
            try:
                cursor.execute("SELECT value FROM app_meta WHERE key = 'cmd_timeout_unlimited_migrated'")
                if cursor.fetchone() is None:
                    if os.path.exists(CONFIG_PATH):
                        try:
                            with open(CONFIG_PATH, "r", encoding="utf-8") as cf:
                                cur_cfg = json.load(cf)
                            if isinstance(cur_cfg, dict) and cur_cfg.get("command_timeout_seconds") in (15, 30, 60, 120):
                                cur_cfg["command_timeout_seconds"] = 0
                                tmp_c = f"{CONFIG_PATH}.{os.getpid()}.tmp"
                                with open(tmp_c, "w", encoding="utf-8") as wf:
                                    json.dump(cur_cfg, wf, indent=2)
                                os.replace(tmp_c, CONFIG_PATH)
                        except Exception:
                            pass
                    with conn:
                        conn.execute(
                            "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('cmd_timeout_unlimited_migrated', '1')"
                        )
            except Exception:
                pass
            _DB_INITIALIZED = True
        finally:
            conn.close()

        # 3. Ensure fast user cache exists on disk for instant Electron loading
        if not os.path.exists(USER_CACHE_PATH):
            try:
                tmp_cache = USER_CACHE_PATH + ".tmp"
                with open(tmp_cache, "w", encoding="utf-8") as f:
                    json.dump({
                        "user_name": "",
                        "user_email": "",
                        "plan_name": "",
                        "plan_badge": "",
                        "weekly_percent": 100.0,
                        "five_hour_percent": 100.0,
                        "weekly_reset": "Active",
                        "five_hour_reset": "Active"
                    }, f, indent=2)
                os.replace(tmp_cache, USER_CACHE_PATH)
            except Exception:
                pass

_DICTATION_COLUMNS = (
    "id, timestamp, time_str, date_str, text, duration_seconds, word_count, wpm, "
    "app_name, window_title, category, session_type, audio_file, words_corrected, dictionary_fixes"
)


def _unprotect_row_fields(d: dict, fields=("text",)) -> dict:
    if not isinstance(d, dict):
        return d
    try:
        import crypto_audio
        for k in fields:
            v = d.get(k)
            if isinstance(v, str) and v.startswith("AFV2T:"):
                d[k] = crypto_audio.unprotect_text(v)
    except Exception:
        pass
    return d


def _should_encrypt_text_history() -> bool:
    try:
        return bool(load_config().get("encrypt_text_history", True))
    except Exception:
        return True


def _protect_if_enabled(value: str, encrypt_on: bool) -> str:
    s = str(value or "")
    if not s or not encrypt_on:
        return s
    try:
        import crypto_audio
        return crypto_audio.protect_text(s)
    except Exception:
        return s


def _normalize_optional_limit(limit) -> int | None:
    if limit is None:
        return None
    try:
        val = int(limit)
        return val if val > 0 else None
    except Exception:
        return None


def _query_history_rows(limit=None) -> list:
    norm_limit = _normalize_optional_limit(limit)
    conn = get_db()
    try:
        cursor = conn.cursor()
        sql = f"""
        SELECT {_DICTATION_COLUMNS}
        FROM dictations
        ORDER BY id DESC
        """
        if norm_limit is not None:
            cursor.execute(sql + "\nLIMIT ?", (norm_limit,))
        else:
            cursor.execute(sql)
        rows = cursor.fetchall()
        return [_unprotect_row_fields(dict(r), ("text",)) for r in rows]
    finally:
        conn.close()


def get_dictation_by_id(item_id: int) -> dict | None:
    """Direct indexed SQLite lookup for a single dictation record by primary key ID."""
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            row = conn.execute(
                f"SELECT {_DICTATION_COLUMNS} FROM dictations WHERE id = ? LIMIT 1",
                (int(item_id),),
            ).fetchone()
            return _unprotect_row_fields(dict(row), ("text",)) if row else None
        finally:
            conn.close()

def sync_history_json():
    """Syncs SQLite dictations to history.json for fast external readers."""
    with _DB_LOCK:
        try:
            items = _query_history_rows(limit=None)
            tmp_path = HISTORY_PATH + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(items, f, separators=(",", ":"), ensure_ascii=False)
            os.replace(tmp_path, HISTORY_PATH)
        except Exception:
            pass


def schedule_sync_history_json(delay_sec: float = 0.25):
    """Coalesces background history.json writes off the critical speech-paste path."""
    global _SYNC_TIMER
    if _is_temp_db_path(HISTORY_PATH):
        sync_history_json()
        return
    with _SYNC_TIMER_LOCK:
        if _SYNC_TIMER is not None:
            try:
                _SYNC_TIMER.cancel()
            except Exception:
                pass
        t = threading.Timer(delay_sec, sync_history_json)
        t.daemon = True
        _SYNC_TIMER = t
        t.start()


def _build_fts5_match_expr(query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_]+", (query or "").strip())
    if not tokens:
        return ""
    return " AND ".join(f'"{t}"*' for t in tokens[:8])


def search_history(query: str = "", limit=None) -> list:
    """Searches dictations across both plaintext FTS5 rows and DPAPI-encrypted rows."""
    q = (query or "").strip()
    norm_limit = _normalize_optional_limit(limit)
    if not q:
        return get_history(limit=norm_limit)
    q_low = q.lower()
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            results_by_id = {}
            match_expr = _build_fts5_match_expr(q)
            if match_expr:
                try:
                    fts_sql = """
                        SELECT d.id, d.timestamp, d.time_str, d.date_str, d.text, d.duration_seconds,
                               d.word_count, d.wpm, d.app_name, d.window_title, d.category,
                               d.session_type, d.audio_file, d.words_corrected, d.dictionary_fixes
                        FROM dictations d
                        JOIN dictations_fts f ON d.id = f.rowid
                        WHERE dictations_fts MATCH ?
                        ORDER BY d.id DESC
                    """
                    if norm_limit is not None:
                        rows = conn.execute(fts_sql + "\nLIMIT ?", (match_expr, norm_limit)).fetchall()
                    else:
                        rows = conn.execute(fts_sql, (match_expr,)).fetchall()
                    for r in rows:
                        item = _unprotect_row_fields(dict(r), ("text",))
                        results_by_id[item["id"]] = item
                except Exception:
                    pass

            # Also match encrypted rows and substring queries across all records
            scan_rows = _query_history_rows(limit=None)
            for item in scan_rows:
                hay = f"{item.get('text', '')}\n{item.get('app_name', '')}\n{item.get('window_title', '')}".lower()
                if q_low in hay:
                    results_by_id[item["id"]] = item

            ordered = sorted(results_by_id.values(), key=lambda x: x.get("id", 0), reverse=True)
            return ordered[:norm_limit] if norm_limit is not None else ordered
        finally:
            conn.close()

def get_history(limit=None) -> list:
    norm_limit = _normalize_optional_limit(limit)
    with _DB_LOCK:
        init_db()
        try:
            return _query_history_rows(limit=norm_limit)
        except Exception as e:
            print(f"[DB] get_history error: {e}")
            # Fallback to history.json if SQLite query fails
            if os.path.exists(HISTORY_PATH):
                try:
                    with open(HISTORY_PATH, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                        return loaded[:norm_limit] if norm_limit is not None else loaded
                except Exception:
                    pass
            return []

def get_user_profile() -> dict:
    """Returns cached user identity and plan details in <1ms."""
    if os.path.exists(USER_CACHE_PATH):
        try:
            with open(USER_CACHE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "user_name": "",
        "user_email": "",
        "plan_name": "",
        "plan_badge": ""
    }

def clear_user_profile():
    """Clears persisted user identity, email, and quota cache cleanly upon Antigravity sign-out."""
    with _DB_LOCK:
        init_db()
        try:
            conn = get_db()
            with conn:
                conn.execute("""
                UPDATE user_profile SET
                    user_name = '',
                    user_email = '',
                    plan_name = '',
                    plan_badge = '',
                    weekly_percent = 0.0,
                    five_hour_percent = 0.0,
                    weekly_reset = '',
                    five_hour_reset = '',
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = 1
                """)
            conn.close()
        except Exception as e:
            print(f"[DB] clear_user_profile error: {e}")

        for path_to_reset in (USER_CACHE_PATH, os.path.join(DATA_DIR, "models_cache.json")):
            try:
                if path_to_reset == USER_CACHE_PATH:
                    tmp_path = USER_CACHE_PATH + ".tmp"
                    with open(tmp_path, "w", encoding="utf-8") as f:
                        json.dump({
                            "signed_out": True,
                            "name": "",
                            "user_name": "",
                            "email": "",
                            "user_email": "",
                            "planName": "",
                            "plan_name": "",
                            "planBadge": "",
                            "plan_badge": "",
                            "availablePromptCredits": 0,
                            "availableFlowCredits": 0
                        }, f, indent=2)
                    os.replace(tmp_path, USER_CACHE_PATH)
                elif os.path.exists(path_to_reset):
                    os.remove(path_to_reset)
            except Exception:
                pass

def save_user_profile(user_data: dict):
    """Saves user identity and plan details to SQLite and disk cache, clearing model cache on account switch."""
    new_email = str(user_data.get("email") or user_data.get("user_email") or "").strip().lower()
    prev = get_user_profile()
    prev_email = str(prev.get("email") or prev.get("user_email") or "").strip().lower()
    if prev_email and new_email and prev_email != new_email:
        try:
            models_cache = os.path.join(DATA_DIR, "models_cache.json")
            if os.path.exists(models_cache):
                os.remove(models_cache)
        except Exception:
            pass

    with _DB_LOCK:
        init_db()
        try:
            conn = get_db()
            with conn:
                conn.execute("""
                UPDATE user_profile SET
                    user_name = ?,
                    user_email = ?,
                    plan_name = ?,
                    plan_badge = ?,
                    weekly_percent = ?,
                    five_hour_percent = ?,
                    weekly_reset = ?,
                    five_hour_reset = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = 1
                """, (
                    user_data.get("name") or user_data.get("user_name", ""),
                    user_data.get("email") or user_data.get("user_email", ""),
                    user_data.get("planName") or user_data.get("plan_name", ""),
                    user_data.get("planBadge") or user_data.get("plan_badge", ""),
                    float(user_data.get("weekly_percent") if user_data.get("weekly_percent") is not None else 100.0),
                    float(user_data.get("five_hour_percent") if user_data.get("five_hour_percent") is not None else 100.0),
                    str(user_data.get("weekly_reset") or "Soon"),
                    str(user_data.get("five_hour_reset") or "Soon")
                ))
            conn.close()
        except Exception as e:
            print(f"[DB] save_user_profile error: {e}")

        try:
            payload = dict(user_data or {})
            payload["signed_out"] = False
            tmp_path = USER_CACHE_PATH + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            os.replace(tmp_path, USER_CACHE_PATH)
        except Exception:
            pass

def categorize_app(app_name: str, window_title: str = "", text: str = "") -> str:
    app_lower = (app_name or "").lower()
    win_lower = (window_title or "").lower()
    text_lower = (text or "").lower()

    # 1. AI Prompts (Coding IDEs, AI tools, LLM web interfaces, coding terminals)
    ai_app_keywords = ["antigravity", "cursor", "code", "devenv", "pycharm", "sublime", "terminal", "powershell", "cmd", "bash", "wt", "craft-anything", "idea", "clion", "webstorm"]
    ai_win_keywords = ["chatgpt", "claude", "gemini", "perplexity", "copilot", "huggingface", "poe", "notebook", "jupyter", "colab", "github", "gitlab", "stackoverflow", "antigravity"]
    ai_text_patterns = [
        r"^(explain|write|generate|how to|can you|create|what is|refactor|debug|fix|prompt|build|implement)\b",
        r"\b(def |function |const |let |var |class |import |return |select |from |where |docker|kubernetes|k8s|api|sql|json|html|css|bash)\b"
    ]
    if any(k in app_lower for k in ai_app_keywords):
        return "AI Prompts"
    if any(k in win_lower for k in ai_win_keywords):
        return "AI Prompts"
    if any(re.search(p, text_lower) for p in ai_text_patterns):
        return "AI Prompts"

    # 2. Emails (Desktop mail clients, webmail)
    email_app_keywords = ["outlook", "thunderbird", "mailbird", "mail"]
    email_win_keywords = ["gmail", "inbox", "mail", "outlook", "proton", "yahoo", "fastmail"]
    email_text_patterns = [
        r"\b(dear|hello|hi team|regards|best regards|sincerely|subject:|please find attached|kindly review)\b"
    ]
    if any(k in app_lower for k in email_app_keywords):
        return "Emails"
    if any(k in win_lower for k in email_win_keywords):
        return "Emails"
    if any(re.search(p, text_lower) for p in email_text_patterns):
        return "Emails"

    # 3. Work Messages (Enterprise chat, project management)
    work_app_keywords = ["slack", "teams", "zoom", "skype", "webex", "mattermost", "chime"]
    work_win_keywords = ["slack", "teams", "jira", "linear", "confluence", "asana", "trello", "monday.com"]
    work_text_patterns = [
        r"\b(sprint|standup|ticket|pr\b|pull request|blocker|jira|linear|deployment|release|roadmap)\b"
    ]
    if any(k in app_lower for k in work_app_keywords):
        return "Work Messages"
    if any(k in win_lower for k in work_win_keywords):
        return "Work Messages"
    if any(re.search(p, text_lower) for p in work_text_patterns):
        return "Work Messages"

    # 4. Personal Messages (Social, messaging, chat)
    personal_app_keywords = ["whatsapp", "telegram", "signal", "messenger", "discord"]
    personal_win_keywords = ["whatsapp", "telegram", "discord", "reddit", "twitter", "x.com", "instagram", "facebook", "messages"]
    personal_text_patterns = [
        r"\b(hey|yo|bro|sup|see you|cool|haha|lol|tomorrow|tonight|party|dinner|movie|weekend)\b"
    ]
    if any(k in app_lower for k in personal_app_keywords):
        return "Personal Messages"
    if any(k in win_lower for k in personal_win_keywords):
        return "Personal Messages"
    if any(re.search(p, text_lower) for p in personal_text_patterns):
        return "Personal Messages"

    # 5. Documents (Word processors, note apps, PDFs, spreadsheets)
    doc_app_keywords = ["word", "winword", "notepad", "notepad++", "obsidian", "notion", "onenote", "acrobat", "excel", "powerpnt"]
    doc_win_keywords = ["google docs", "google sheets", "google slides", "docs.google", "sheets.google", "pdf", "readme", "document", "notes"]
    if any(k in app_lower for k in doc_app_keywords):
        return "Documents"
    if any(k in win_lower for k in doc_win_keywords):
        return "Documents"
    if len(text.split()) > 35:
        return "Documents"

    return "Other Tasks"

def estimate_fixes(raw_word_count: int, text: str) -> dict:
    """Estimates words corrected & punctuation/dictionary fixes formatted by Flow."""
    punct_count = sum(1 for c in text if c in '.,?!:;-"\'`()[]{}')
    capitalized_words = sum(1 for w in text.split() if w and w[0].isupper())
    return {
        "words_corrected": max(1, int(raw_word_count * 0.15) + capitalized_words),
        "dictionary_fixes": max(1, punct_count + int(raw_word_count * 0.08))
    }

def save_dictation(text: str, duration: float, app_name: str = "", pcm_bytes: bytes = None, window_title: str = "", session_type: str = "dictate", async_json_sync: bool = False) -> dict:
    if not text or not str(text).strip():
        return None
    clean_text = str(text).strip()
    with _DB_LOCK:
        init_db()

        conn = get_db()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM dictations")
            new_id = cursor.fetchone()[0]

            words = len(clean_text.split())
            now = datetime.now()
            now_str = now.strftime("%Y-%m-%d %H:%M:%S")
            time_str = now.strftime("%I:%M%p").lower()
            if time_str.startswith("0"):
                time_str = time_str[1:]
            date_str = now.strftime("%Y-%m-%d")

            wpm = round((words / (duration / 60.0))) if duration > 0.5 else round(words * 20)
            category = "AI Prompts" if session_type == "ai" else categorize_app(app_name, window_title, clean_text)
            fixes = estimate_fixes(words, clean_text)

            audio_file = ""
            if pcm_bytes:
                from crypto_audio import save_encrypted_recording
                enc_filename = f"{new_id}.enc"
                full_enc_path = os.path.join(RECORDINGS_DIR, enc_filename)
                save_encrypted_recording(pcm_bytes, full_enc_path)
                audio_file = f"recordings/{enc_filename}"

            entry = {
                "id": new_id,
                "timestamp": now_str,
                "time_str": time_str,
                "date_str": date_str,
                "text": clean_text,
                "duration_seconds": round(duration, 2),
                "word_count": words,
                "wpm": wpm,
                "app_name": app_name or "Desktop",
                "window_title": window_title or "",
                "category": category,
                "session_type": session_type,
                "audio_file": audio_file,
                "words_corrected": fixes["words_corrected"],
                "dictionary_fixes": fixes["dictionary_fixes"]
            }

            encrypt_on = _should_encrypt_text_history()
            stored_text = _protect_if_enabled(clean_text, encrypt_on)

            with conn:
                conn.execute("""
                INSERT INTO dictations (
                    id, timestamp, time_str, date_str, text, duration_seconds, word_count, wpm,
                    app_name, window_title, category, session_type, audio_file, words_corrected, dictionary_fixes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    entry["id"], entry["timestamp"], entry["time_str"], entry["date_str"], stored_text,
                    entry["duration_seconds"], entry["word_count"], entry["wpm"], entry["app_name"],
                    entry["window_title"], entry["category"], entry["session_type"], entry["audio_file"],
                    entry["words_corrected"], entry["dictionary_fixes"]
                ))
        finally:
            conn.close()

        if async_json_sync:
            schedule_sync_history_json()
        else:
            sync_history_json()
        return entry

def update_dictation_text(item_id: int, new_text: str) -> dict:
    if not new_text or not str(new_text).strip():
        return None
    clean_text = str(new_text).strip()
    with _DB_LOCK:
        init_db()
        words = len(clean_text.split())
        fixes = estimate_fixes(words, clean_text)

        conn = get_db()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT duration_seconds FROM dictations WHERE id = ?", (item_id,))
            row = cursor.fetchone()
            if not row:
                return None

            dur = row[0] or 1.0
            wpm = round((words / (dur / 60.0))) if dur > 0.5 else 90

            encrypt_on = _should_encrypt_text_history()
            stored_text = _protect_if_enabled(clean_text, encrypt_on)

            with conn:
                conn.execute("""
                UPDATE dictations SET
                    text = ?,
                    word_count = ?,
                    wpm = ?,
                    words_corrected = ?,
                    dictionary_fixes = ?
                WHERE id = ?
                """, (stored_text, words, wpm, fixes["words_corrected"], fixes["dictionary_fixes"], item_id))
            cursor.execute("""
            SELECT id, timestamp, time_str, date_str, text, duration_seconds, word_count, wpm,
                   app_name, window_title, category, session_type, audio_file, words_corrected, dictionary_fixes
            FROM dictations WHERE id = ?
            """, (item_id,))
            updated_row = cursor.fetchone()
            result = _unprotect_row_fields(dict(updated_row), ("text",)) if updated_row else {"id": item_id, "text": clean_text, "word_count": words, "wpm": wpm}
        finally:
            conn.close()

        sync_history_json()
        return result

def delete_dictation(item_id: int) -> bool:
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT audio_file FROM dictations WHERE id = ?", (item_id,))
            row = cursor.fetchone()
            if row and row[0]:
                audio_rel = row[0]
                full_path = os.path.join(DATA_DIR, audio_rel)
                if os.path.exists(full_path):
                    try:
                        os.remove(full_path)
                    except Exception:
                        pass
            else:
                fallback_enc = os.path.join(RECORDINGS_DIR, f"{item_id}.enc")
                if os.path.exists(fallback_enc):
                    try:
                        os.remove(fallback_enc)
                    except Exception:
                        pass

            with conn:
                conn.execute("DELETE FROM dictations WHERE id = ?", (item_id,))
        finally:
            conn.close()

        schedule_sync_history_json(0.35)
        return True


def clear_all_history() -> bool:
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            with conn:
                conn.execute("DELETE FROM dictations;")
        finally:
            conn.close()

        if os.path.exists(RECORDINGS_DIR):
            for fname in os.listdir(RECORDINGS_DIR):
                fpath = os.path.join(RECORDINGS_DIR, fname)
                if os.path.isfile(fpath):
                    try:
                        os.remove(fpath)
                    except Exception:
                        pass

        sync_history_json()
        return True


def _dir_size_and_count(dir_path: str) -> tuple[int, int]:
    total_bytes = 0
    file_count = 0
    if not dir_path or not os.path.isdir(dir_path):
        return 0, 0
    try:
        with os.scandir(dir_path) as it:
            for entry in it:
                try:
                    if entry.is_file(follow_symlinks=False):
                        total_bytes += int(entry.stat(follow_symlinks=False).st_size)
                        file_count += 1
                except OSError:
                    pass
    except OSError:
        pass
    return file_count, total_bytes


def get_storage_stats() -> dict:
    """Returns exact on-device byte usage and item counts for encrypted recordings, chat media, and SQLite vault."""
    with _DB_LOCK:
        init_db()
        rec_count, rec_bytes = _dir_size_and_count(RECORDINGS_DIR)
        media_dir = get_assistant_media_dir()
        media_count, media_bytes = _dir_size_and_count(media_dir)

        db_bytes = 0
        for suffix in ("", "-wal", "-shm"):
            p = DB_PATH + suffix
            if os.path.isfile(p):
                try:
                    db_bytes += int(os.path.getsize(p))
                except OSError:
                    pass

        dictations_count = 0
        conversations_count = 0
        messages_count = 0
        conn = get_db()
        try:
            dictations_count = int(conn.execute("SELECT COUNT(*) FROM dictations").fetchone()[0] or 0)
            conversations_count = int(conn.execute("SELECT COUNT(*) FROM assistant_conversations").fetchone()[0] or 0)
            messages_count = int(conn.execute("SELECT COUNT(*) FROM assistant_messages").fetchone()[0] or 0)
        except Exception:
            pass
        finally:
            conn.close()

        return {
            "success": True,
            "recordings_count": rec_count,
            "recordings_bytes": rec_bytes,
            "assistant_media_count": media_count,
            "assistant_media_bytes": media_bytes,
            "database_bytes": db_bytes,
            "total_bytes": rec_bytes + media_bytes + db_bytes,
            "dictations_count": dictations_count,
            "conversations_count": conversations_count,
            "messages_count": messages_count,
            "data_dir": DATA_DIR,
        }


def delete_all_recordings(vacuum: bool = True) -> dict:
    """Deletes all encrypted dictation voice recordings on disk while preserving text transcripts."""
    deleted_files = 0
    freed_bytes = 0
    with _DB_LOCK:
        init_db()
        if os.path.isdir(RECORDINGS_DIR):
            for fname in os.listdir(RECORDINGS_DIR):
                fpath = os.path.join(RECORDINGS_DIR, fname)
                if not os.path.isfile(fpath):
                    continue
                try:
                    sz = int(os.path.getsize(fpath))
                except OSError:
                    sz = 0
                try:
                    os.remove(fpath)
                    deleted_files += 1
                    freed_bytes += sz
                except OSError:
                    pass

        conn = get_db()
        try:
            with conn:
                conn.execute("UPDATE dictations SET audio_file = '' WHERE audio_file != ''")
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                if vacuum:
                    conn.execute("VACUUM;")
            except Exception:
                pass
        finally:
            conn.close()
        sync_history_json()
    return {"success": True, "deleted_files": deleted_files, "freed_bytes": freed_bytes}


def delete_all_assistant_media() -> dict:
    """Deletes all stored image/media attachments for AI conversations on disk."""
    deleted_files = 0
    freed_bytes = 0
    with _DB_LOCK:
        init_db()
        media_dir = get_assistant_media_dir()
        if os.path.isdir(media_dir):
            for fname in os.listdir(media_dir):
                fpath = os.path.join(media_dir, fname)
                if not os.path.isfile(fpath):
                    continue
                try:
                    sz = int(os.path.getsize(fpath))
                except OSError:
                    sz = 0
                try:
                    os.remove(fpath)
                    deleted_files += 1
                    freed_bytes += sz
                except OSError:
                    pass
        conn = get_db()
        try:
            with conn:
                conn.execute("UPDATE assistant_messages SET attachments_json = '[]' WHERE attachments_json != '[]'")
        finally:
            conn.close()
    return {"success": True, "deleted_files": deleted_files, "freed_bytes": freed_bytes}


def _parse_dictation_timestamp_sec(timestamp: str, date_str: str, created_at: str) -> float | None:
    for raw, fmts in (
        (timestamp, ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")),
        (created_at, ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")),
        (date_str, ("%Y-%m-%d",)),
    ):
        s = str(raw or "").strip()
        if not s:
            continue
        for fmt in fmts:
            try:
                return datetime.strptime(s[:19], fmt).timestamp()
            except Exception:
                pass
    return None


def _remove_dictation_audio_file(did: int, rel_path: str):
    candidates = []
    if rel_path:
        candidates.append(os.path.join(DATA_DIR, rel_path))
    candidates.append(os.path.join(RECORDINGS_DIR, f"{int(did)}.enc"))
    for p in candidates:
        try:
            if os.path.isfile(p):
                os.remove(p)
        except OSError:
            pass


def enforce_history_retention(cfg: dict = None, vacuum: bool = False) -> dict:
    """Enforces age/count auto-deletion rules for dictations, AI conversations, and encrypted audio files."""
    active_cfg = cfg if isinstance(cfg, dict) else load_config()
    try:
        dict_days = max(0, int(active_cfg.get("dictation_retention_days") or 0))
    except Exception:
        dict_days = 0
    try:
        dict_max = max(0, int(active_cfg.get("dictation_max_count") or 0))
    except Exception:
        dict_max = 0
    try:
        conv_days = max(0, int(active_cfg.get("conversation_retention_days") if active_cfg.get("conversation_retention_days") is not None else 180))
    except Exception:
        conv_days = 180
    try:
        conv_max = max(0, int(active_cfg.get("conversation_max_count") if active_cfg.get("conversation_max_count") is not None else 1000))
    except Exception:
        conv_max = 1000
    try:
        audio_days = max(0, int(active_cfg.get("audio_retention_days") or 0))
    except Exception:
        audio_days = 0

    now_sec = time.time()
    deleted_dictations = 0
    deleted_conversations = 0

    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            # 1. Dictation retention (by age, then by max count keeping newest)
            to_delete_dict: dict[int, str] = {}
            rows = conn.execute(
                "SELECT id, timestamp, date_str, created_at, audio_file FROM dictations ORDER BY id DESC"
            ).fetchall()

            if dict_days > 0:
                cutoff_sec = now_sec - (dict_days * 86400.0)
                for r in rows:
                    ts_sec = _parse_dictation_timestamp_sec(r["timestamp"], r["date_str"], r["created_at"])
                    if ts_sec is not None and ts_sec < cutoff_sec:
                        to_delete_dict[int(r["id"])] = (r["audio_file"] or "").strip()

            surviving = [r for r in rows if int(r["id"]) not in to_delete_dict]
            if dict_max > 0 and len(surviving) > dict_max:
                for r in surviving[dict_max:]:
                    to_delete_dict[int(r["id"])] = (r["audio_file"] or "").strip()

            if to_delete_dict:
                for did, rel in to_delete_dict.items():
                    _remove_dictation_audio_file(did, rel)
                with conn:
                    conn.executemany(
                        "DELETE FROM dictations WHERE id = ?",
                        [(did,) for did in to_delete_dict.keys()],
                    )
                deleted_dictations = len(to_delete_dict)

            # 2. AI Conversation retention (preserves pinned conversations)
            to_delete_convs: list[str] = []
            conv_rows = conn.execute(
                "SELECT id, pinned, updated_at, created_at FROM assistant_conversations ORDER BY updated_at DESC"
            ).fetchall()

            if conv_days > 0:
                cutoff_ms = int((now_sec - (conv_days * 86400.0)) * 1000.0)
                for r in conv_rows:
                    if r["pinned"]:
                        continue
                    ts_ms = int(r["updated_at"] or r["created_at"] or 0)
                    if ts_ms > 0 and ts_ms < cutoff_ms:
                        to_delete_convs.append(str(r["id"]))

            del_conv_set = set(to_delete_convs)
            remaining_convs = [r for r in conv_rows if str(r["id"]) not in del_conv_set]
            if conv_max > 0 and len(remaining_convs) > conv_max:
                pinned_count = sum(1 for r in remaining_convs if r["pinned"])
                allowed_unpinned = max(0, conv_max - pinned_count)
                unpinned = [r for r in remaining_convs if not r["pinned"]]
                if len(unpinned) > allowed_unpinned:
                    for r in unpinned[allowed_unpinned:]:
                        to_delete_convs.append(str(r["id"]))

            if to_delete_convs:
                for cid in to_delete_convs:
                    m_rows = conn.execute(
                        "SELECT attachments_json FROM assistant_messages WHERE conversation_id = ?",
                        (cid,),
                    ).fetchall()
                    for mr in m_rows:
                        _unlink_owned_media(_json_loads_safe(mr["attachments_json"], []))
                with conn:
                    conn.executemany(
                        "DELETE FROM assistant_messages WHERE conversation_id = ?",
                        [(cid,) for cid in to_delete_convs],
                    )
                    conn.executemany(
                        "DELETE FROM pending_approvals WHERE conversation_id = ?",
                        [(cid,) for cid in to_delete_convs],
                    )
                    conn.executemany(
                        "DELETE FROM assistant_conversations WHERE id = ?",
                        [(cid,) for cid in to_delete_convs],
                    )
                deleted_conversations = len(to_delete_convs)
        finally:
            conn.close()

        if deleted_dictations > 0:
            sync_history_json()

        vault_res = cleanup_audio_vault(max_age_days=audio_days, vacuum=vacuum)
        return {
            "success": True,
            "deleted_dictations": deleted_dictations,
            "deleted_conversations": deleted_conversations,
            "deleted_orphans": vault_res.get("deleted_orphans", 0),
            "expired_files": vault_res.get("expired_files", 0),
            "freed_bytes": vault_res.get("freed_bytes", 0),
        }


def cleanup_audio_vault(max_age_days: int = None, min_orphan_age_sec: int = 300, vacuum: bool = False) -> dict:
    """Removes orphaned .enc audio blobs, optionally enforces retention age, and checkpoints WAL."""
    deleted_orphans = 0
    expired_files = 0
    freed_bytes = 0
    cleared_ids = []

    if max_age_days is None:
        try:
            max_age_days = int(load_config().get("audio_retention_days") or 0)
        except Exception:
            max_age_days = 0
    else:
        max_age_days = max(0, int(max_age_days))

    now_ts = time.time()
    cutoff_retention = (now_ts - (max_age_days * 86400.0)) if max_age_days > 0 else None
    cutoff_orphan = now_ts - max(0, int(min_orphan_age_sec))

    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            rows = conn.execute("SELECT id, audio_file FROM dictations").fetchall()
            referenced_paths = {}
            all_ids = set()
            for r in rows:
                did = int(r["id"])
                all_ids.add(did)
                rel = (r["audio_file"] or "").strip()
                if rel:
                    full_p = os.path.normcase(os.path.abspath(os.path.join(DATA_DIR, rel)))
                    referenced_paths[full_p] = did

            if os.path.exists(RECORDINGS_DIR):
                for fname in os.listdir(RECORDINGS_DIR):
                    fpath = os.path.join(RECORDINGS_DIR, fname)
                    if not os.path.isfile(fpath) or not fname.lower().endswith(".enc"):
                        continue
                    norm_p = os.path.normcase(os.path.abspath(fpath))
                    stem = os.path.splitext(fname)[0]
                    is_live_ref = norm_p in referenced_paths
                    if not is_live_ref and stem.isdigit() and int(stem) in all_ids:
                        referenced_paths[norm_p] = int(stem)
                        is_live_ref = True

                    try:
                        st = os.stat(fpath)
                    except OSError:
                        continue

                    if not is_live_ref:
                        if st.st_mtime < cutoff_orphan:
                            try:
                                os.remove(fpath)
                                deleted_orphans += 1
                                freed_bytes += int(st.st_size)
                            except OSError:
                                pass
                    elif cutoff_retention is not None and st.st_mtime < cutoff_retention:
                        try:
                            os.remove(fpath)
                            expired_files += 1
                            freed_bytes += int(st.st_size)
                            cleared_ids.append(referenced_paths[norm_p])
                        except OSError:
                            pass

            if cleared_ids:
                with conn:
                    conn.executemany(
                        "UPDATE dictations SET audio_file = '' WHERE id = ?",
                        [(cid,) for cid in cleared_ids],
                    )

            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                if vacuum:
                    conn.execute("VACUUM;")
            except Exception:
                pass
        finally:
            conn.close()

        if cleared_ids:
            sync_history_json()

    return {
        "success": True,
        "deleted_orphans": deleted_orphans,
        "expired_files": expired_files,
        "freed_bytes": freed_bytes,
    }

def get_macros() -> list:
    """Returns all saved speech macros and snippets."""
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT id, trigger_keyword, expansion_text, description, category, created_at FROM macros ORDER BY trigger_keyword ASC")
            rows = [dict(r) for r in cursor.fetchall()]
            return rows
        finally:
            conn.close()

def save_macro(trigger_keyword: str, expansion_text: str, description: str = "", category: str = "General", macro_id: int = None) -> dict:
    """Creates or updates a speech macro snippet."""
    with _DB_LOCK:
        init_db()
        trig = (trigger_keyword or "").strip().lower()
        exp = expansion_text or ""
        desc = (description or "").strip()
        cat = (category or "General").strip() or "General"
        if not trig or not exp:
            return {"success": False, "error": "Trigger and expansion text are required"}
        conn = get_db()
        try:
            with conn:
                if macro_id:
                    conn.execute("""
                    UPDATE macros SET
                        trigger_keyword = ?,
                        expansion_text = ?,
                        description = ?,
                        category = ?
                    WHERE id = ?
                    """, (trig, exp, desc, cat, int(macro_id)))
                else:
                    conn.execute("""
                    INSERT INTO macros (trigger_keyword, expansion_text, description, category)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(trigger_keyword) DO UPDATE SET
                        expansion_text = excluded.expansion_text,
                        description = excluded.description,
                        category = excluded.category
                    """, (trig, exp, desc, cat))
            return {"success": True, "trigger": trig}
        except sqlite3.IntegrityError:
            return {"success": False, "error": f"Macro trigger '{trig}' already exists"}
        finally:
            conn.close()

def delete_macro(macro_id: int) -> bool:
    """Deletes a speech macro snippet by ID."""
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            with conn:
                conn.execute("DELETE FROM macros WHERE id = ?", (macro_id,))
            return True
        finally:
            conn.close()

def _macro_boundary_pattern(trig: str) -> re.Pattern:
    prefix = r'(?<!\w)' if (trig[0].isalnum() or trig[0] == '_') else r'(?:(?<=^)|(?<=[\s(\[{"\'/]))'
    suffix = r'(?!\w)' if (trig[-1].isalnum() or trig[-1] == '_') else r'(?=$|[\s.,!?;:\)\]\}"\'/])'
    return re.compile(prefix + re.escape(trig) + suffix, re.IGNORECASE)

def expand_macro_text(text: str) -> str:
    """Detects speech macro triggers in transcribed text and expands dynamic tags."""
    if not text or not text.strip():
        return text

    clean = text.strip()

    macros = get_macros()
    if not macros:
        return text

    # Longest trigger first to avoid substring collisions
    macros.sort(key=lambda m: len(m["trigger_keyword"]), reverse=True)

    matched_macro = None
    for m in macros:
        trig = m["trigger_keyword"].strip().lower()
        if not trig:
            continue
        pattern = _macro_boundary_pattern(trig)
        if pattern.search(clean):
            matched_macro = m
            break

    if not matched_macro:
        return text

    expansion = matched_macro["expansion_text"]

    # Dynamic variable substitution
    now = datetime.now()
    expansion = expansion.replace("{date}", now.strftime("%Y-%m-%d"))
    expansion = expansion.replace("{time}", now.strftime("%H:%M"))
    expansion = expansion.replace("{datetime}", now.strftime("%Y-%m-%d %H:%M:%S"))

    if "{clipboard}" in expansion:
        clip_content = ""
        try:
            import pyperclip
            clip_content = pyperclip.paste() or ""
        except Exception:
            pass
        expansion = expansion.replace("{clipboard}", clip_content)

    expansion = expansion.replace("{cursor}", "")

    # If the user spoke solely the macro trigger (with possible trailing/leading punctuation)
    stripped_spoken = re.sub(r'^[.,!?;:\s]+|[.,!?;:\s]+$', '', clean).strip()
    if stripped_spoken.lower() == matched_macro["trigger_keyword"].strip().lower():
        return expansion

    # Replace trigger phrase in the spoken text preserving surrounding words
    trig_raw = matched_macro["trigger_keyword"].strip()
    pattern = _macro_boundary_pattern(trig_raw)
    expanded_result = pattern.sub(lambda _: expansion, clean, count=1).strip()
    return expanded_result if expanded_result else expansion


# ==============================================================================
# Persistent AI Assistant Conversations, Media Attachments & Approvals
# ==============================================================================

def _json_loads_safe(raw, default):
    if raw is None or raw == "":
        return default
    try:
        val = json.loads(raw)
        return val if val is not None else default
    except Exception:
        return default


def _derive_conversation_title(user_text: str) -> str:
    clean = re.sub(r"\s+", " ", (user_text or "").strip())
    for pfx in ("$ ", "> ", "run: ", "powershell: ", "cmd: "):
        if clean.lower().startswith(pfx):
            clean = clean[len(pfx):].strip()
            break
    if not clean:
        return "New Conversation"
    if len(clean) <= 58:
        return clean
    trimmed = clean[:58].rsplit(" ", 1)[0].strip()
    return (trimmed or clean[:55]).rstrip(".,;:") + "…"


def save_assistant_media(screenshot_info: dict = None) -> list:
    """Persists an attached/captured image into DATA_DIR/assistant_media so DB rows stay small."""
    if not isinstance(screenshot_info, dict):
        return []
    data_url = screenshot_info.get("data_url") or ""
    src_path = screenshot_info.get("file_path") or ""
    if not data_url and (not src_path or not os.path.isfile(src_path)):
        return []

    media_dir = get_assistant_media_dir()
    os.makedirs(media_dir, exist_ok=True)

    mime = "image/jpeg"
    ext = "jpg"
    raw_bytes = None

    if data_url and "," in data_url:
        header, b64 = data_url.split(",", 1)
        hl = header.lower()
        if "image/png" in hl:
            mime, ext = "image/png", "png"
        elif "image/webp" in hl:
            mime, ext = "image/webp", "webp"
        elif "image/gif" in hl:
            mime, ext = "image/gif", "gif"
        try:
            raw_bytes = base64.b64decode(b64)
        except Exception:
            raw_bytes = None
    elif src_path and os.path.isfile(src_path):
        sl = src_path.lower()
        if sl.endswith(".png"):
            mime, ext = "image/png", "png"
        elif sl.endswith(".webp"):
            mime, ext = "image/webp", "webp"
        try:
            with open(src_path, "rb") as f:
                raw_bytes = f.read()
        except Exception:
            raw_bytes = None

    if not raw_bytes:
        return []

    media_id = uuid.uuid4().hex[:16]
    dest_path = os.path.join(media_dir, f"{media_id}.{ext}")
    try:
        with open(dest_path, "wb") as f:
            f.write(raw_bytes)
    except Exception:
        return []

    return [{
        "id": media_id,
        "file_path": dest_path,
        "mime_type": mime,
        "width": int(screenshot_info.get("width") or 0),
        "height": int(screenshot_info.get("height") or 0),
        "label": str(screenshot_info.get("label") or "Image Attachment")[:80],
    }]


def load_assistant_media_data_url(att: dict) -> str:
    """Safely hydrates a data:image URL from an owned assistant_media file."""
    if not isinstance(att, dict):
        return ""
    if att.get("data_url"):
        return att["data_url"]
    fpath = att.get("file_path") or ""
    if not fpath or not os.path.isfile(fpath):
        return ""
    try:
        media_dir = os.path.abspath(get_assistant_media_dir())
        abs_fp = os.path.abspath(fpath)
        if os.path.commonpath([media_dir, abs_fp]) != media_dir:
            return ""
        mime = att.get("mime_type") or ("image/png" if abs_fp.lower().endswith(".png") else "image/jpeg")
        with open(abs_fp, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        return f"data:{mime};base64,{b64}"
    except Exception:
        return ""


def save_assistant_turn(
    conversation_id: str,
    user_text: str = "",
    user_attachments: list = None,
    assistant_text: str = "",
    thinking: str = "",
    thinking_signature: str = "",
    turn_messages: list = None,
    steps: list = None,
    citations: list = None,
    screen_intel: dict = None,
    model_id: str = "",
    mode: str = "general",
    execution_mode: str = "unrestricted",
    account_email: str = "",
    title: str = "",
) -> dict:
    """Persists a completed user + assistant turn to SQLite so chats can be viewed & continued anytime."""
    conv_id = str(conversation_id or uuid.uuid4())
    now_ms = int(time.time() * 1000)

    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            with conn:
                row = conn.execute(
                    "SELECT id, title, created_at FROM assistant_conversations WHERE id = ?",
                    (conv_id,),
                ).fetchone()

                encrypt_on = _should_encrypt_text_history()
                resolved_title = (title or "").strip()
                if row:
                    existing_title = _unprotect_row_fields({"title": row["title"] or ""}, ("title",)).get("title", "")
                    resolved_title = resolved_title or existing_title or _derive_conversation_title(user_text)
                    created_at = row["created_at"] or now_ms
                else:
                    resolved_title = resolved_title or _derive_conversation_title(user_text)
                    created_at = now_ms

                preview_src = (assistant_text or user_text or "").strip()
                last_preview = re.sub(r"\s+", " ", preview_src)[:140]
                stored_title = _protect_if_enabled(resolved_title, encrypt_on)
                stored_preview = _protect_if_enabled(last_preview, encrypt_on)

                conn.execute(
                    """
                    INSERT INTO assistant_conversations (
                        id, title, model_id, mode, execution_mode, account_email,
                        pinned, message_count, last_preview, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, COALESCE((SELECT pinned FROM assistant_conversations WHERE id = ?), 0),
                              0, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        title = CASE WHEN TRIM(assistant_conversations.title) = '' THEN excluded.title ELSE assistant_conversations.title END,
                        model_id = CASE WHEN excluded.model_id != '' THEN excluded.model_id ELSE assistant_conversations.model_id END,
                        mode = CASE WHEN excluded.mode != '' THEN excluded.mode ELSE assistant_conversations.mode END,
                        execution_mode = CASE WHEN excluded.execution_mode != '' THEN excluded.execution_mode ELSE assistant_conversations.execution_mode END,
                        account_email = CASE WHEN excluded.account_email != '' THEN excluded.account_email ELSE assistant_conversations.account_email END,
                        last_preview = CASE WHEN excluded.last_preview != '' THEN excluded.last_preview ELSE assistant_conversations.last_preview END,
                        updated_at = excluded.updated_at
                    """,
                    (
                        conv_id,
                        stored_title,
                        model_id or "",
                        mode or "general",
                        execution_mode or "unrestricted",
                        account_email or "",
                        conv_id,
                        stored_preview,
                        created_at,
                        now_ms,
                    ),
                )

                seq_row = conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) FROM assistant_messages WHERE conversation_id = ?",
                    (conv_id,),
                ).fetchone()
                next_seq = int(seq_row[0] if seq_row else 0) + 1

                if user_text and user_text.strip():
                    conn.execute(
                        """
                        INSERT INTO assistant_messages (
                            conversation_id, seq, role, content, attachments_json, created_at
                        ) VALUES (?, ?, 'user', ?, ?, ?)
                        """,
                        (
                            conv_id,
                            next_seq,
                            _protect_if_enabled(user_text.strip(), encrypt_on),
                            json.dumps(user_attachments or [], ensure_ascii=False),
                            now_ms,
                        ),
                    )
                    next_seq += 1

                rows_to_insert = list(turn_messages or [])
                if not rows_to_insert and assistant_text:
                    rows_to_insert = [{
                        "role": "assistant",
                        "content": assistant_text,
                        "thinking": thinking or "",
                        "thinking_signature": thinking_signature or "",
                    }]

                last_asst_idx = -1
                for idx, tm in enumerate(rows_to_insert):
                    if isinstance(tm, dict) and (tm.get("role") or "").lower() in ("assistant", "model"):
                        last_asst_idx = idx

                for idx, tm in enumerate(rows_to_insert):
                    if not isinstance(tm, dict):
                        continue
                    role_val = str(tm.get("role") or "assistant").lower()
                    if role_val == "model":
                        role_val = "assistant"
                    is_final_asst = (idx == last_asst_idx)
                    msg_content = tm.get("content") if tm.get("content") is not None else (tm.get("text") or "")
                    if is_final_asst and assistant_text and not msg_content:
                        msg_content = assistant_text
                    raw_msg_text = str(msg_content or "")
                    raw_thinking_text = str((tm.get("thinking") or (thinking if is_final_asst else "")) or "")
                    conn.execute(
                        """
                        INSERT INTO assistant_messages (
                            conversation_id, seq, role, content, thinking, thinking_signature,
                            tool_calls_json, tool_call_id, tool_result_is_error,
                            steps_json, citations_json, screen_intel_json, attachments_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?)
                        """,
                        (
                            conv_id,
                            next_seq,
                            role_val,
                            _protect_if_enabled(raw_msg_text, encrypt_on),
                            _protect_if_enabled(raw_thinking_text, encrypt_on),
                            str((tm.get("thinking_signature") or tm.get("thinkingSignature") or (thinking_signature if is_final_asst else "")) or ""),
                            json.dumps(tm.get("tool_calls") or tm.get("toolCalls") or [], ensure_ascii=False),
                            str(tm.get("tool_call_id") or tm.get("toolCallId") or ""),
                            1 if (tm.get("tool_result_is_error") or tm.get("toolResultIsError")) else 0,
                            json.dumps(steps or [], ensure_ascii=False) if is_final_asst else "[]",
                            json.dumps(citations or [], ensure_ascii=False) if is_final_asst else "[]",
                            json.dumps(screen_intel, ensure_ascii=False) if (is_final_asst and screen_intel) else "",
                            now_ms + idx,
                        ),
                    )
                    next_seq += 1

                cnt_row = conn.execute(
                    """
                    SELECT COUNT(*) FROM assistant_messages
                    WHERE conversation_id = ?
                      AND (role = 'user' OR (role = 'assistant' AND TRIM(content) != ''))
                    """,
                    (conv_id,),
                ).fetchone()
                msg_count = int(cnt_row[0] if cnt_row else 0)
                conn.execute(
                    "UPDATE assistant_conversations SET message_count = ?, updated_at = ? WHERE id = ?",
                    (msg_count, now_ms, conv_id),
                )

            return {"success": True, "conversation_id": conv_id, "title": resolved_title}
        except Exception as e:
            print(f"[DB] save_assistant_turn error: {e}")
            return {"success": False, "error": str(e)}
        finally:
            conn.close()


def list_assistant_conversations(limit: int = 0, search: str = "") -> list:
    """Lists saved AntigravityFlow AI conversations ordered by pinned then most recent (limit<=0 = unlimited)."""
    norm_limit = _normalize_optional_limit(limit)
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            cur = conn.cursor()
            q = (search or "").strip()
            if q:
                like = f"%{q}%"
                match_expr = _build_fts5_match_expr(q)
                encrypt_on = _should_encrypt_text_history()
                rows = []
                fts_ok = False
                if match_expr:
                    try:
                        sql = """
                            SELECT id, title, model_id, mode, execution_mode, account_email,
                                   pinned, message_count, last_preview, created_at, updated_at
                            FROM assistant_conversations
                            WHERE title LIKE ?
                               OR last_preview LIKE ?
                               OR id IN (SELECT DISTINCT conversation_id FROM assistant_fts WHERE assistant_fts MATCH ?)
                            ORDER BY pinned DESC, updated_at DESC
                        """
                        if norm_limit is not None and not encrypt_on:
                            cur.execute(sql + "\nLIMIT ?", (like, like, match_expr, norm_limit))
                        else:
                            cur.execute(sql, (like, like, match_expr))
                        rows = [_unprotect_row_fields(dict(r), ("title", "last_preview")) for r in cur.fetchall()]
                        for r in rows:
                            r["pinned"] = bool(r.get("pinned"))
                        if not encrypt_on:
                            return rows
                        fts_ok = True
                    except Exception:
                        pass
                if not fts_ok:
                    sql2 = """
                        SELECT id, title, model_id, mode, execution_mode, account_email,
                               pinned, message_count, last_preview, created_at, updated_at
                        FROM assistant_conversations
                        WHERE title LIKE ? OR last_preview LIKE ?
                        ORDER BY pinned DESC, updated_at DESC
                    """
                    cur.execute(sql2, (like, like))
                    rows = [_unprotect_row_fields(dict(r), ("title", "last_preview")) for r in cur.fetchall()]
                    for r in rows:
                        r["pinned"] = bool(r.get("pinned"))
            else:
                sql3 = """
                    SELECT id, title, model_id, mode, execution_mode, account_email,
                           pinned, message_count, last_preview, created_at, updated_at
                    FROM assistant_conversations
                    ORDER BY pinned DESC, updated_at DESC
                """
                if norm_limit is not None:
                    cur.execute(sql3 + "\nLIMIT ?", (norm_limit,))
                else:
                    cur.execute(sql3)
                rows = [_unprotect_row_fields(dict(r), ("title", "last_preview")) for r in cur.fetchall()]
                for r in rows:
                    r["pinned"] = bool(r.get("pinned"))
            if q:
                # Ensure encrypted conversations & message previews also match search in Python
                q_low = q.lower()
                existing_ids = {r["id"] for r in rows}
                cur.execute(
                    """
                    SELECT id, title, model_id, mode, execution_mode, account_email,
                           pinned, message_count, last_preview, created_at, updated_at
                    FROM assistant_conversations
                    ORDER BY pinned DESC, updated_at DESC
                    """
                )
                all_rows = [_unprotect_row_fields(dict(r), ("title", "last_preview")) for r in cur.fetchall()]
                for r in all_rows:
                    r["pinned"] = bool(r.get("pinned"))
                    if r["id"] in existing_ids:
                        continue
                    if q_low in f"{r.get('title', '')}\n{r.get('last_preview', '')}".lower():
                        rows.append(r)
                        existing_ids.add(r["id"])
                        continue
                    m_rows = cur.execute(
                        "SELECT content FROM assistant_messages WHERE conversation_id = ?",
                        (r["id"],),
                    ).fetchall()
                    for mr in m_rows:
                        txt_dec = _unprotect_row_fields({"content": mr["content"] or ""}, ("content",)).get("content", "")
                        if q_low in txt_dec.lower():
                            rows.append(r)
                            existing_ids.add(r["id"])
                            break
                rows.sort(key=lambda r: (not bool(r.get("pinned")), -(r.get("updated_at") or 0)))
                if norm_limit is not None:
                    rows = rows[:norm_limit]
            return rows
        except Exception as e:
            print(f"[DB] list_assistant_conversations error: {e}")
            return []
        finally:
            conn.close()


def get_assistant_conversation(conversation_id: str, include_media_data_urls: bool = True) -> dict | None:
    """Fetches a full AI conversation thread with messages, tool traces, citations, and media."""
    conv_id = str(conversation_id or "").strip()
    if not conv_id:
        return None
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            conv_row = conn.execute(
                """
                SELECT id, title, model_id, mode, execution_mode, account_email,
                       pinned, message_count, last_preview, created_at, updated_at
                FROM assistant_conversations WHERE id = ?
                """,
                (conv_id,),
            ).fetchone()
            if not conv_row:
                return None

            conv = _unprotect_row_fields(dict(conv_row), ("title", "last_preview"))
            conv["pinned"] = bool(conv.get("pinned"))

            msg_rows = conn.execute(
                """
                SELECT id, conversation_id, seq, role, content, thinking, thinking_signature,
                       tool_calls_json, tool_call_id, tool_result_is_error,
                       steps_json, citations_json, screen_intel_json, attachments_json, created_at
                FROM assistant_messages
                WHERE conversation_id = ?
                ORDER BY seq ASC, id ASC
                """,
                (conv_id,),
            ).fetchall()

            messages = []
            for mr in msg_rows:
                atts = _json_loads_safe(mr["attachments_json"], [])
                if include_media_data_urls and atts:
                    hydrated = []
                    for att in atts:
                        item = dict(att)
                        durl = load_assistant_media_data_url(item)
                        if durl:
                            item["data_url"] = durl
                        hydrated.append(item)
                    atts = hydrated

                tcalls = _json_loads_safe(mr["tool_calls_json"], [])
                steps = _json_loads_safe(mr["steps_json"], [])
                cites = _json_loads_safe(mr["citations_json"], [])
                s_intel = _json_loads_safe(mr["screen_intel_json"], None)

                msg_obj = _unprotect_row_fields({
                    "id": mr["id"],
                    "seq": mr["seq"],
                    "role": mr["role"],
                    "content": mr["content"] or "",
                    "thinking": mr["thinking"] or "",
                    "thinking_signature": mr["thinking_signature"] or "",
                    "tool_calls": tcalls if isinstance(tcalls, list) else [],
                    "tool_call_id": mr["tool_call_id"] or "",
                    "tool_result_is_error": bool(mr["tool_result_is_error"]),
                    "steps": steps if isinstance(steps, list) else [],
                    "citations": cites if isinstance(cites, list) else [],
                    "screen_intel": s_intel if isinstance(s_intel, dict) else None,
                    "attachments": atts if isinstance(atts, list) else [],
                    "created_at": mr["created_at"] or 0,
                }, ("content", "thinking"))
                messages.append(msg_obj)

            conv["messages"] = messages
            return conv
        except Exception as e:
            print(f"[DB] get_assistant_conversation error: {e}")
            return None
        finally:
            conn.close()


def rename_assistant_conversation(conversation_id: str, new_title: str) -> bool:
    conv_id = str(conversation_id or "").strip()
    clean_title = re.sub(r"\s+", " ", (new_title or "").strip())[:100]
    if not conv_id or not clean_title:
        return False
    stored_title = _protect_if_enabled(clean_title, _should_encrypt_text_history())
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            with conn:
                cur = conn.execute(
                    "UPDATE assistant_conversations SET title = ? WHERE id = ?",
                    (stored_title, conv_id),
                )
            return cur.rowcount > 0
        finally:
            conn.close()


def toggle_pin_assistant_conversation(conversation_id: str, pinned: bool) -> bool:
    conv_id = str(conversation_id or "").strip()
    if not conv_id:
        return False
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            with conn:
                cur = conn.execute(
                    "UPDATE assistant_conversations SET pinned = ? WHERE id = ?",
                    (1 if pinned else 0, conv_id),
                )
            return cur.rowcount > 0
        finally:
            conn.close()


def _unlink_owned_media(attachments: list):
    media_dir = os.path.abspath(get_assistant_media_dir())
    for att in attachments or []:
        if not isinstance(att, dict):
            continue
        fp = att.get("file_path") or ""
        if not fp:
            continue
        try:
            abs_fp = os.path.abspath(fp)
            if os.path.commonpath([media_dir, abs_fp]) == media_dir and os.path.isfile(abs_fp):
                os.remove(abs_fp)
        except Exception:
            pass


def delete_assistant_conversation(conversation_id: str) -> bool:
    conv_id = str(conversation_id or "").strip()
    if not conv_id:
        return False
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            rows = conn.execute(
                "SELECT attachments_json FROM assistant_messages WHERE conversation_id = ?",
                (conv_id,),
            ).fetchall()
            for r in rows:
                _unlink_owned_media(_json_loads_safe(r["attachments_json"], []))

            with conn:
                conn.execute("DELETE FROM assistant_messages WHERE conversation_id = ?", (conv_id,))
                conn.execute("DELETE FROM pending_approvals WHERE conversation_id = ?", (conv_id,))
                cur = conn.execute("DELETE FROM assistant_conversations WHERE id = ?", (conv_id,))
            return cur.rowcount > 0
        finally:
            conn.close()


def clear_assistant_conversations() -> bool:
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            with conn:
                conn.execute("DELETE FROM assistant_messages;")
                conn.execute("DELETE FROM pending_approvals;")
                conn.execute("DELETE FROM assistant_conversations;")
            media_dir = get_assistant_media_dir()
            if os.path.isdir(media_dir):
                for fname in os.listdir(media_dir):
                    fpath = os.path.join(media_dir, fname)
                    if os.path.isfile(fpath):
                        try:
                            os.remove(fpath)
                        except Exception:
                            pass
            return True
        except Exception as e:
            print(f"[DB] clear_assistant_conversations error: {e}")
            return False
        finally:
            conn.close()


def save_pending_approval(approval_id: str, conversation_id: str, state: dict):
    now_ms = int(time.time() * 1000)
    cutoff_ms = now_ms - (24 * 3600 * 1000)
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            with conn:
                conn.execute("DELETE FROM pending_approvals WHERE created_at < ?", (cutoff_ms,))
                conn.execute(
                    """
                    INSERT OR REPLACE INTO pending_approvals (approval_id, conversation_id, state_json, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (str(approval_id), str(conversation_id or ""), json.dumps(state, ensure_ascii=False), now_ms),
                )
        finally:
            conn.close()


def load_pending_approval(approval_id: str) -> dict | None:
    aid = str(approval_id or "").strip()
    if not aid:
        return None
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            row = conn.execute(
                "SELECT state_json FROM pending_approvals WHERE approval_id = ?",
                (aid,),
            ).fetchone()
            return _json_loads_safe(row["state_json"], None) if row else None
        finally:
            conn.close()


def delete_pending_approval(approval_id: str):
    aid = str(approval_id or "").strip()
    if not aid:
        return
    with _DB_LOCK:
        init_db()
        conn = get_db()
        try:
            with conn:
                conn.execute("DELETE FROM pending_approvals WHERE approval_id = ?", (aid,))
        finally:
            conn.close()

def _copy_cfg(cfg: dict) -> dict:
    try:
        return json.loads(json.dumps(cfg))
    except Exception:
        return dict(cfg)


def load_config() -> dict:
    with _DB_LOCK:
        init_db()
        if not os.path.exists(CONFIG_PATH):
            save_config(DEFAULT_CONFIG)
            return _copy_cfg(DEFAULT_CONFIG)
        abs_cfg = os.path.abspath(CONFIG_PATH)
        try:
            st = os.stat(abs_cfg)
            stat_key = (abs_cfg, st.st_mtime_ns, st.st_size)
        except OSError:
            stat_key = None

        with _CONFIG_CACHE_LOCK:
            if stat_key is not None and _CONFIG_CACHE["key"] == stat_key and _CONFIG_CACHE["cfg"] is not None:
                return _copy_cfg(_CONFIG_CACHE["cfg"])

        for attempt in range(3):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        cfg = _copy_cfg(DEFAULT_CONFIG)
                        cfg.update(data)
                        try:
                            st2 = os.stat(abs_cfg)
                            with _CONFIG_CACHE_LOCK:
                                _CONFIG_CACHE["key"] = (abs_cfg, st2.st_mtime_ns, st2.st_size)
                                _CONFIG_CACHE["cfg"] = _copy_cfg(cfg)
                        except OSError:
                            pass
                        return cfg
            except Exception:
                if attempt < 2:
                    time.sleep(0.02)
        return _copy_cfg(DEFAULT_CONFIG)


def save_config(cfg: dict):
    with _DB_LOCK:
        init_db()
        abs_cfg = os.path.abspath(CONFIG_PATH)
        tmp_path = f"{CONFIG_PATH}.{os.getpid()}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        os.replace(tmp_path, CONFIG_PATH)
        try:
            merged = _copy_cfg(DEFAULT_CONFIG)
            if isinstance(cfg, dict):
                merged.update(cfg)
            st = os.stat(abs_cfg)
            with _CONFIG_CACHE_LOCK:
                _CONFIG_CACHE["key"] = (abs_cfg, st.st_mtime_ns, st.st_size)
                _CONFIG_CACHE["cfg"] = merged
        except OSError:
            with _CONFIG_CACHE_LOCK:
                _CONFIG_CACHE["key"] = None
                _CONFIG_CACHE["cfg"] = None

def resolve_app_profile(app_name: str = "", window_title: str = "", cfg: dict = None) -> dict:
    """Resolves matching per-application dictation formatting/AI profile overrides."""
    config = cfg if isinstance(cfg, dict) else load_config()
    base_polish = config.get("enable_ai_polish", True) is not False
    base_mode = str(config.get("ai_preset_mode") or "flow")
    result = {
        "matched": False,
        "rule_id": "",
        "rule_name": "",
        "enable_ai_polish": base_polish,
        "ai_preset_mode": base_mode,
    }
    if not config.get("enable_app_profiles", True):
        return result

    rules = config.get("app_profile_rules")
    if not isinstance(rules, list):
        rules = DEFAULT_APP_PROFILE_RULES

    app_low = str(app_name or "").strip().lower()
    title_low = str(window_title or "").strip().lower()
    haystack = f"{app_low} {title_low}".strip()
    if not haystack:
        return result

    for rule in rules:
        if not isinstance(rule, dict) or not rule.get("enabled", True):
            continue
        raw_match = str(rule.get("match") or "").strip().lower()
        if not raw_match:
            continue
        tokens = [t.strip() for t in re.split(r"[,;\n]+", raw_match) if t.strip()]
        if any((tok == app_low) or (tok in haystack) for tok in tokens):
            polish_pref = str(rule.get("ai_polish") or "inherit").strip().lower()
            eff_polish = base_polish if polish_pref == "inherit" else (polish_pref in ("on", "true", "1", "yes"))
            eff_mode = str(rule.get("ai_preset_mode") or base_mode).strip() or base_mode
            return {
                "matched": True,
                "rule_id": str(rule.get("id") or ""),
                "rule_name": str(rule.get("name") or ""),
                "enable_ai_polish": eff_polish,
                "ai_preset_mode": eff_mode,
            }
    return result


if __name__ == "__main__":
    init_db()
    h = get_history(limit=5)
    print(f"SQLite flow.db active. Total latest records: {len(h)}")
