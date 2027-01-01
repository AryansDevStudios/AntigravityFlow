import asyncio
import base64
from collections import OrderedDict
import hashlib
import os
import json
import re
import threading
import time
import edge_tts

import db
import offline_fallback

EDGE_VOICES = [
    {
        "id": "en-IN-NeerjaNeural",
        "name": "Neerja",
        "locale": "en-IN",
        "region": "India",
        "gender": "Female",
        "label": "🇮🇳 Neerja (English - India, Natural Female)",
        "sample": "Hello! I am Neerja, your conversational AI voice for India."
    },
    {
        "id": "en-IN-PrabhatNeural",
        "name": "Prabhat",
        "locale": "en-IN",
        "region": "India",
        "gender": "Male",
        "label": "🇮🇳 Prabhat (English - India, Natural Male)",
        "sample": "Hello! I am Prabhat. I will read your AI answers clearly."
    },
    {
        "id": "en-US-JennyNeural",
        "name": "Jenny",
        "locale": "en-US",
        "region": "United States",
        "gender": "Female",
        "label": "🇺🇸 Jenny (English - US, Natural Female)",
        "sample": "Hello there! I am Jenny, your friendly American assistant voice."
    },
    {
        "id": "en-US-GuyNeural",
        "name": "Guy",
        "locale": "en-US",
        "region": "United States",
        "gender": "Male",
        "label": "🇺🇸 Guy (English - US, Natural Male)",
        "sample": "Hey! I am Guy, ready to assist you with quick, clear spoken output."
    },
    {
        "id": "en-US-AriaNeural",
        "name": "Aria",
        "locale": "en-US",
        "region": "United States",
        "gender": "Female",
        "label": "🇺🇸 Aria (English - US, Expressive Female)",
        "sample": "Greetings! I am Aria, with rich and expressive neural speech."
    },
    {
        "id": "en-US-ChristopherNeural",
        "name": "Christopher",
        "locale": "en-US",
        "region": "United States",
        "gender": "Male",
        "label": "🇺🇸 Christopher (English - US, Deep Male)",
        "sample": "Hello. I am Christopher, providing professional and calm narration."
    },
    {
        "id": "en-GB-SoniaNeural",
        "name": "Sonia",
        "locale": "en-GB",
        "region": "United Kingdom",
        "gender": "Female",
        "label": "🇬🇧 Sonia (English - UK, British Female)",
        "sample": "Good day! I am Sonia, speaking in crisp British English."
    },
    {
        "id": "en-GB-RyanNeural",
        "name": "Ryan",
        "locale": "en-GB",
        "region": "United Kingdom",
        "gender": "Male",
        "label": "🇬🇧 Ryan (English - UK, British Male)",
        "sample": "Hello! I am Ryan. Ready to help you with your daily tasks."
    }
]

# In-memory LRU cache for audio snippets + persistent background asyncio loop thread
_AUDIO_CACHE = OrderedDict()
_CACHE_LOCK = threading.Lock()
_MAX_TTS_CACHE_ITEMS = 120
_MAX_TTS_CACHE_CHARS = 650

_TTS_LOOP_LOCK = threading.Lock()
_TTS_LOOP = None
_TTS_LOOP_THREAD = None


def _get_tts_event_loop() -> asyncio.AbstractEventLoop:
    """Returns a single persistent background asyncio event loop thread for Edge TTS synthesis."""
    global _TTS_LOOP, _TTS_LOOP_THREAD
    with _TTS_LOOP_LOCK:
        if _TTS_LOOP is not None and _TTS_LOOP.is_running():
            return _TTS_LOOP
        ready = threading.Event()
        holder = {}

        def _loop_runner():
            if os.name == "nt":
                try:
                    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
                except Exception:
                    pass
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            holder["loop"] = loop
            ready.set()
            try:
                loop.run_forever()
            finally:
                try:
                    loop.close()
                except Exception:
                    pass

        t = threading.Thread(target=_loop_runner, daemon=True, name="EdgeTTSLoop")
        t.start()
        ready.wait(timeout=3.0)
        _TTS_LOOP = holder.get("loop")
        _TTS_LOOP_THREAD = t
        return _TTS_LOOP


def _run_tts_coro(coro, timeout: float = 35.0):
    loop = _get_tts_event_loop()
    if loop is not None and loop.is_running():
        fut = asyncio.run_coroutine_threadsafe(coro, loop)
        return fut.result(timeout=timeout)
    return asyncio.run(coro)

def normalize_rate(rate: str) -> str:
    """Normalizes user-supplied TTS rate strings (e.g. '100', '+100', '-20%') to valid Edge TTS '[+-]N%' format."""
    if rate is None:
        return "+0%"
    s = str(rate).strip().rstrip('%').strip()
    if not s:
        return "+0%"
    m = re.match(r'^([+-]?)(\d+(?:\.\d+)?)$', s)
    if not m:
        return "+0%"
    sign = m.group(1) or "+"
    val = int(round(float(m.group(2))))
    if sign == "-":
        val = min(80, val)
        return f"-{val}%" if val > 0 else "+0%"
    val = min(150, val)
    return f"+{val}%"

def normalize_tts_service(service: str = None) -> str:
    """Normalizes TTS engine identifier to 'auto', 'gemini-byok', 'edge-tts', or 'windows-native'."""
    raw = str(service or "").strip().lower()
    if raw in ("auto", "default", "hybrid"):
        return "auto"
    if raw in ("gemini-byok", "gemini_byok", "gemini", "byok", "byok-gemini"):
        return "gemini-byok"
    if raw in ("windows-native", "windows_native", "windows", "native", "local", "offline", "sapi", "sapi5"):
        return "windows-native"
    if raw in ("edge-tts", "edge_tts", "edge", "microsoft"):
        return "edge-tts"
    return "auto"


async def _synthesize_once_async(
    text: str,
    voice: str,
    rate: str,
    pitch: str,
    connect_timeout: int = 4,
    receive_timeout: int = 7,
    attempt_timeout: float = 8.0,
) -> bytes:
    async def _collect() -> bytes:
        communicate = edge_tts.Communicate(
            text=text,
            voice=voice,
            rate=rate,
            pitch=pitch,
            connect_timeout=connect_timeout,
            receive_timeout=receive_timeout,
        )
        audio_data = bytearray()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_data.extend(chunk["data"])
        return bytes(audio_data)

    return await asyncio.wait_for(_collect(), timeout=attempt_timeout)


async def _synthesize_with_retries_async(
    text: str,
    voice: str = "en-IN-NeerjaNeural",
    rate: str = "+0%",
    pitch: str = "+0Hz",
    max_attempts: int = 2,
    allow_fallback: bool = True,
) -> tuple:
    """Synthesizes speech with tight per-attempt timeouts so transient Edge stalls fail over quickly."""
    last_err = None
    attempts = [(voice, rate, d) for d in (0.0, 0.12)[:max(1, max_attempts)]]

    if allow_fallback:
        fb_voice = "en-US-JennyNeural" if voice == "en-IN-NeerjaNeural" else "en-IN-NeerjaNeural"
        attempts.append((fb_voice, rate, 0.1))

    for idx, (target_voice, target_rate, delay_sec) in enumerate(attempts):
        if idx > 0 and delay_sec > 0:
            await asyncio.sleep(delay_sec)
        try:
            data = await _synthesize_once_async(
                text=text,
                voice=target_voice,
                rate=target_rate,
                pitch=pitch,
            )
            if data:
                return data, target_voice
            last_err = RuntimeError("Empty audio generated")
        except Exception as e:
            last_err = e

    raise last_err if last_err else RuntimeError("Edge TTS failed without returning audio.")


def clear_gemini_cache() -> None:
    """Purges cached Gemini BYOK audio snippets when API key changes or is cleared."""
    with _CACHE_LOCK:
        stale = [k for k, v in _AUDIO_CACHE.items() if isinstance(v, dict) and v.get("engine") == "gemini-byok"]
        for k in stale:
            _AUDIO_CACHE.pop(k, None)


def _store_audio_cache(cache_key: str, entry: dict) -> None:
    with _CACHE_LOCK:
        while len(_AUDIO_CACHE) >= _MAX_TTS_CACHE_ITEMS:
            _AUDIO_CACHE.popitem(last=False)
        _AUDIO_CACHE[cache_key] = entry
        _AUDIO_CACHE.move_to_end(cache_key)


def synthesize_text(
    text: str,
    voice: str = "",
    rate: str = "+0%",
    pitch: str = "+0Hz",
    allow_fallback: bool = True,
    service: str = None,
) -> dict:
    if not text or not text.strip():
        return {"success": False, "error": "Empty text"}

    clean_text = text.strip()
    norm_rate = normalize_rate(rate)
    cfg = None
    if service is None or not (voice or "").strip():
        try:
            cfg = db.load_config()
        except Exception:
            cfg = {}
    if service is None:
        service = (cfg or {}).get("tts_service", "auto")
    active_service = normalize_tts_service(service)

    byok_ready = False
    if active_service in ("auto", "gemini-byok"):
        try:
            import gemini_byok_service
            byok_ready = gemini_byok_service.has_api_key()
        except Exception:
            byok_ready = False

    req_voice = (voice or "").strip()
    if not req_voice:
        if active_service == "windows-native":
            req_voice = str((cfg or {}).get("tts_local_voice") or (cfg or {}).get("tts_voice") or "").strip()
        elif active_service == "gemini-byok" or (active_service == "auto" and byok_ready):
            req_voice = str((cfg or {}).get("byok_tts_voice") or "Kore").strip()
        else:
            req_voice = str((cfg or {}).get("tts_voice") or "en-IN-NeerjaNeural").strip()
    if active_service == "edge-tts" and not req_voice:
        req_voice = "en-IN-NeerjaNeural"
    norm_voice = req_voice or "windows-default"

    byok_model_ns = ""
    if active_service in ("auto", "gemini-byok") and byok_ready:
        try:
            cfg_now_m = cfg if isinstance(cfg, dict) else db.load_config()
            byok_model_ns = f"_{str(cfg_now_m.get('byok_tts_model') or 'gemini-4-live').strip()}"
        except Exception:
            byok_model_ns = "_gemini-4-live"
    cache_ns = f"{active_service}_byok{byok_model_ns}" if (active_service in ("auto", "gemini-byok") and byok_ready) else active_service
    text_hash = hashlib.sha256(clean_text.encode("utf-8")).hexdigest()[:24]
    cache_key = f"{cache_ns}_{norm_voice}_{norm_rate}_{pitch}_{text_hash}"
    with _CACHE_LOCK:
        cached_entry = _AUDIO_CACHE.get(cache_key)
        if cached_entry is not None:
            _AUDIO_CACHE.move_to_end(cache_key)
    if cached_entry is not None:
        if isinstance(cached_entry, dict):
            return {
                "success": True,
                "engine": cached_entry.get("engine") or active_service,
                "voice": cached_entry.get("voice") or norm_voice,
                "data_url": cached_entry.get("data_url", ""),
                "audio_b64": cached_entry.get("audio_b64", ""),
                "format": cached_entry.get("format", "audio/mp3"),
                "fallback_used": bool(cached_entry.get("fallback_used", False)),
                "cached": True
            }
        else:
            b64_part = cached_entry.split(",")[-1] if "," in cached_entry else cached_entry
            return {
                "success": True,
                "engine": active_service,
                "voice": norm_voice,
                "data_url": cached_entry,
                "audio_b64": b64_part,
                "format": "audio/mp3",
                "fallback_used": False,
                "cached": True
            }

    spoken_text = clean_text_for_speech(clean_text) or clean_text
    # Strip XML control bytes that can trigger Edge-TTS SSML rejection
    spoken_text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", spoken_text).strip()
    if not spoken_text or not re.search(r"[^\W_]", spoken_text, re.UNICODE):
        return {"success": False, "error": "No speakable words in text"}

    t0 = time.time()
    gemini_err_reason = ""
    if active_service == "gemini-byok" or (active_service == "auto" and byok_ready):
        try:
            import gemini_byok_service
            cfg_now = cfg if isinstance(cfg, dict) else db.load_config()
            g_voice = norm_voice if active_service == "gemini-byok" else str(cfg_now.get("byok_tts_voice") or "Kore")
            # Avoid passing an Edge voice id (e.g. en-IN-NeerjaNeural) into Gemini Live
            if "Neural" in g_voice or "-" in g_voice:
                g_voice = str(cfg_now.get("byok_tts_voice") or "Kore")
            g_res = gemini_byok_service.synthesize_speech(
                spoken_text,
                voice=g_voice,
                model=str(cfg_now.get("byok_tts_model") or "gemini-4-live"),
                rate=norm_rate,
            )
            if g_res.get("success"):
                g_out = {
                    **g_res,
                    "fallback_used": False,
                    "duration_sec": round(time.time() - t0, 3),
                }
                if len(clean_text) <= _MAX_TTS_CACHE_CHARS:
                    _store_audio_cache(cache_key, {
                        "engine": "gemini-byok",
                        "model": g_out.get("model"),
                        "voice": g_out.get("voice"),
                        "data_url": g_out.get("data_url", ""),
                        "audio_b64": g_out.get("audio_b64", ""),
                        "format": "audio/wav",
                        "fallback_used": False,
                    })
                return g_out
            gemini_err_reason = str(g_res.get("error") or "Gemini BYOK TTS failed")
        except Exception as ge:
            gemini_err_reason = str(ge)
        if active_service == "gemini-byok" and not allow_fallback:
            return {"success": False, "error": gemini_err_reason or "Gemini BYOK TTS failed"}

    edge_voice_for_fb = norm_voice
    if active_service in ("auto", "gemini-byok") and ("-" not in edge_voice_for_fb or "Neural" not in edge_voice_for_fb):
        try:
            cfg_now = cfg if isinstance(cfg, dict) else db.load_config()
            edge_voice_for_fb = str(cfg_now.get("tts_voice") or "en-IN-NeerjaNeural")
        except Exception:
            edge_voice_for_fb = "en-IN-NeerjaNeural"

    if active_service == "windows-native":
        local_res = offline_fallback.synthesize_wav_offline(spoken_text, rate=norm_rate, voice=norm_voice)
        if local_res.get("success"):
            out = {
                **local_res,
                "engine": "windows-native",
                "fallback_used": False,
                "offline_fallback": False,
                "duration_sec": round(time.time() - t0, 3),
            }
            if len(clean_text) <= _MAX_TTS_CACHE_CHARS:
                _store_audio_cache(cache_key, {
                    "engine": "windows-native",
                    "voice": out.get("voice"),
                    "data_url": out.get("data_url", ""),
                    "audio_b64": out.get("audio_b64", ""),
                    "format": "audio/wav",
                    "fallback_used": False,
                })
            return out
        return {"success": False, "error": local_res.get("error") or "Windows native speech synthesis failed"}

    try:
        raw_mp3, used_voice = _run_tts_coro(
            _synthesize_with_retries_async(
                spoken_text,
                voice=edge_voice_for_fb,
                rate=norm_rate,
                pitch=pitch,
                max_attempts=2,
                allow_fallback=allow_fallback,
            ),
            timeout=14.0,
        )
        if not raw_mp3:
            raise RuntimeError("Empty audio generated")

        b64 = base64.b64encode(raw_mp3).decode("ascii")
        data_url = f"data:audio/mp3;base64,{b64}"
        fb_flag = bool(gemini_err_reason)

        if len(clean_text) <= _MAX_TTS_CACHE_CHARS:
            _store_audio_cache(cache_key, {
                "engine": "edge-tts",
                "voice": used_voice,
                "data_url": data_url,
                "audio_b64": b64,
                "format": "audio/mp3",
                "fallback_used": fb_flag,
            })

        out_edge = {
            "success": True,
            "engine": "edge-tts",
            "voice": used_voice,
            "rate": norm_rate,
            "data_url": data_url,
            "audio_b64": b64,
            "format": "audio/mp3",
            "bytes_length": len(raw_mp3),
            "fallback_used": fb_flag,
            "duration_sec": round(time.time() - t0, 3)
        }
        if gemini_err_reason:
            out_edge["fallback_reason"] = gemini_err_reason
        return out_edge
    except Exception as e:
        try:
            cfg = db.load_config()
            if allow_fallback and cfg.get("enable_offline_fallback", True):
                fb = offline_fallback.synthesize_wav_offline(spoken_text, rate=norm_rate, voice=norm_voice)
                if fb.get("success"):
                    fb_out = {
                        **fb,
                        "engine": "windows-native",
                        "fallback_used": True,
                        "fallback_reason": str(e),
                        "duration_sec": round(time.time() - t0, 3),
                    }
                    if len(clean_text) <= _MAX_TTS_CACHE_CHARS:
                        _store_audio_cache(cache_key, {
                            "engine": "windows-native",
                            "voice": fb_out.get("voice"),
                            "data_url": fb_out.get("data_url", ""),
                            "audio_b64": fb_out.get("audio_b64", ""),
                            "format": "audio/wav",
                            "fallback_used": True,
                        })
                    return fb_out
        except Exception:
            pass
        return {"success": False, "error": str(e)}


def get_local_voices_catalog() -> list:
    """Returns installed Windows On-Device SAPI5/OneCore voices."""
    try:
        return offline_fallback.list_windows_voices()
    except Exception:
        return []


def get_voices_bundle() -> dict:
    """Returns Edge Neural voices, Windows On-Device voices, and Gemini BYOK voices."""
    g_voices = []
    byok_ok = False
    try:
        import gemini_byok_service
        g_voices = gemini_byok_service.BYOK_VOICES
        byok_ok = gemini_byok_service.has_api_key()
    except Exception:
        pass
    return {
        "success": True,
        "voices": EDGE_VOICES,
        "local_voices": get_local_voices_catalog(),
        "gemini_voices": g_voices,
        "byok_configured": byok_ok,
    }


def get_demo_audio(voice: str = "", rate: str = "+0%", service: str = None) -> dict:
    if service is None:
        try:
            service = db.load_config().get("tts_service", "auto")
        except Exception:
            service = "auto"
    norm_svc = normalize_tts_service(service)

    if norm_svc == "gemini-byok" or norm_svc == "auto":
        try:
            import gemini_byok_service
            if gemini_byok_service.has_api_key():
                g_voices = gemini_byok_service.BYOK_VOICES
                req_g = (voice or "").strip()
                matched_g = next((v for v in g_voices if v["id"].lower() == req_g.lower()), None)
                explicit_non_byok_edge = (
                    norm_svc == "auto"
                    and bool(req_g)
                    and matched_g is None
                    and ("-" in req_g or req_g.lower().endswith("neural"))
                )
                if not explicit_non_byok_edge:
                    chosen_g = matched_g or g_voices[0]
                    res_g = synthesize_text(
                        chosen_g["sample"],
                        voice=chosen_g["id"],
                        rate=rate,
                        allow_fallback=(norm_svc == "auto"),
                        service="gemini-byok",
                    )
                    if res_g.get("success") or norm_svc == "gemini-byok":
                        return res_g
        except Exception:
            if norm_svc == "gemini-byok":
                return {"success": False, "error": "Gemini BYOK TTS unavailable"}

    if norm_svc == "windows-native":
        local_voices = get_local_voices_catalog()
        req = (voice or "").strip()
        req_l = req.lower()
        matched = next(
            (
                v for v in local_voices
                if req and (
                    v["id"].lower() == req_l
                    or v.get("token_id", "").lower() == req_l
                    or v["name"].lower() == req_l
                    or req_l in v["id"].lower()
                )
            ),
            None,
        )
        if not matched and not req and local_voices:
            matched = local_voices[0]
        if matched:
            chosen_voice = matched["id"]
            sample_text = matched["sample"]
        else:
            chosen_voice = req or (local_voices[0]["id"] if local_voices else "")
            sample_text = f"Hello! I am {req or 'your Windows voice'}, speaking offline right on your device."
        return synthesize_text(sample_text, voice=chosen_voice, rate=rate, allow_fallback=False, service="windows-native")

    matched = next((v for v in EDGE_VOICES if v["id"] == voice), None)
    if not matched:
        matched = EDGE_VOICES[0]
    sample_text = matched["sample"]
    return synthesize_text(sample_text, voice=matched["id"], rate=rate, allow_fallback=False, service="edge-tts")


def get_voices_catalog() -> list:
    return EDGE_VOICES

def clean_text_for_speech(text: str) -> str:
    """Prepares markdown, math, and code blocks for fluid natural spoken output."""
    s = re.sub(r'```[\s\S]*?```', ' ', text)
    s = re.sub(r'`([^`]+)`', r'\1', s)
    s = re.sub(r'\$\$[\s\S]*?\$\$', ' ', s)
    s = re.sub(r'\$(?!\s)(?!\d+(?:,\d{3})*(?:\.\d+)?(?:\s|$))([^\$\n]+?)(?<!\s)\$', r'\1', s)
    s = re.sub(r'\\\[[\s\S]*?\\\]', ' ', s)
    s = re.sub(r'\\\([^\)]*?\\\)', ' ', s)
    s = re.sub(r'https?://\S+', ' ', s)
    s = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', s)
    s = re.sub(r'^\s*(?:[#>]+\s*|[-*+]\s+)', ' ', s, flags=re.MULTILINE)
    s = re.sub(r'(\*\*|__)(.*?)\1', r'\2', s)
    s = re.sub(r'(\*|_)(.*?)\1', r'\2', s)
    s = re.sub(r'<[^>]+>', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def split_speech_chunks(text: str, max_chars: int = 210) -> list:
    """Splits spoken text cleanly into natural sentence-sized chunks for low-latency LiveTalk TTS streaming."""
    cleaned = clean_text_for_speech(text or "")
    if not cleaned:
        return []
    raw_sentences = re.split(r"(?<=[.!?।])\s+|\n+", cleaned)
    chunks = []
    buf = ""
    limit = max(80, int(max_chars or 210))
    for sent in raw_sentences:
        part = sent.strip()
        if not part:
            continue
        # Sub-split overly long clauses on commas/semicolons so first audio starts quickly
        if len(part) > limit:
            subparts = re.split(r"(?<=[,;:])\s+", part)
        else:
            subparts = [part]
        for sub in subparts:
            sub = sub.strip()
            if not sub:
                continue
            if len(sub) > limit:
                words = sub.split()
                cur = ""
                for w in words:
                    if cur and len(cur) + 1 + len(w) > limit:
                        chunks.append(cur)
                        cur = w
                    else:
                        cur = f"{cur} {w}".strip()
                if cur:
                    sub = cur
                else:
                    continue
            if not buf:
                buf = sub
            elif len(buf) + 1 + len(sub) <= limit and len(buf) < 75:
                buf = f"{buf} {sub}"
            else:
                chunks.append(buf)
                buf = sub
    if buf:
        chunks.append(buf)
    return chunks


if __name__ == "__main__":
    res = get_demo_audio("en-IN-NeerjaNeural")
    print("Demo synthesized:", res.get("success"), "Length:", len(res.get("data_url", "")))
