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

async def _synthesize_once_async(text: str, voice: str, rate: str, pitch: str) -> bytes:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    audio_data = bytearray()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_data.extend(chunk["data"])
    return bytes(audio_data)


async def _synthesize_with_retries_async(
    text: str,
    voice: str = "en-IN-NeerjaNeural",
    rate: str = "+0%",
    pitch: str = "+0Hz",
    max_attempts: int = 4,
    allow_fallback: bool = True,
) -> tuple:
    """Synthesizes speech with retries against transient Edge-TTS NoAudioReceived drops."""
    last_err = None
    attempts = [(voice, rate, d) for d in (0.0, 0.15, 0.35, 0.65)[:max_attempts]]

    if allow_fallback:
        for fb_voice in ("en-IN-NeerjaNeural", "en-US-JennyNeural"):
            if fb_voice != voice:
                attempts.append((fb_voice, rate, 0.25))

    for idx, (target_voice, target_rate, delay_sec) in enumerate(attempts):
        if idx > 0 and delay_sec > 0:
            await asyncio.sleep(delay_sec)
        try:
            data = await _synthesize_once_async(text=text, voice=target_voice, rate=target_rate, pitch=pitch)
            if data:
                return data, target_voice
            last_err = RuntimeError("Empty audio generated")
        except Exception as e:
            last_err = e

    raise last_err if last_err else RuntimeError("Edge TTS failed without returning audio.")


def synthesize_text(
    text: str,
    voice: str = "en-IN-NeerjaNeural",
    rate: str = "+0%",
    pitch: str = "+0Hz",
    allow_fallback: bool = True,
) -> dict:
    if not text or not text.strip():
        return {"success": False, "error": "Empty text"}

    clean_text = text.strip()
    norm_voice = (voice or "en-IN-NeerjaNeural").strip()
    norm_rate = normalize_rate(rate)
    text_hash = hashlib.sha256(clean_text.encode("utf-8")).hexdigest()[:24]
    cache_key = f"{norm_voice}_{norm_rate}_{pitch}_{text_hash}"
    with _CACHE_LOCK:
        cached_entry = _AUDIO_CACHE.get(cache_key)
        if cached_entry is not None:
            _AUDIO_CACHE.move_to_end(cache_key)
    if cached_entry is not None:
        if isinstance(cached_entry, dict):
            return {
                "success": True,
                "voice": cached_entry.get("voice") or norm_voice,
                "data_url": cached_entry.get("data_url", ""),
                "audio_b64": cached_entry.get("audio_b64", ""),
                "format": cached_entry.get("format", "audio/mp3"),
                "cached": True
            }
        else:
            b64_part = cached_entry.split(",")[-1] if "," in cached_entry else cached_entry
            return {
                "success": True,
                "voice": norm_voice,
                "data_url": cached_entry,
                "audio_b64": b64_part,
                "format": "audio/mp3",
                "cached": True
            }

    try:
        t0 = time.time()
        spoken_text = clean_text_for_speech(clean_text)
        if not spoken_text:
            spoken_text = clean_text
        # Strip XML control bytes that can trigger Edge-TTS SSML rejection
        spoken_text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", spoken_text).strip()
        if not spoken_text or not re.search(r"[^\W_]", spoken_text, re.UNICODE):
            return {"success": False, "error": "No speakable words in text"}

        raw_mp3, used_voice = _run_tts_coro(
            _synthesize_with_retries_async(
                spoken_text,
                voice=norm_voice,
                rate=norm_rate,
                pitch=pitch,
                max_attempts=4,
                allow_fallback=allow_fallback,
            )
        )
        if not raw_mp3:
            return {"success": False, "error": "Empty audio generated"}

        b64 = base64.b64encode(raw_mp3).decode("ascii")
        data_url = f"data:audio/mp3;base64,{b64}"

        if len(clean_text) <= _MAX_TTS_CACHE_CHARS:
            with _CACHE_LOCK:
                while len(_AUDIO_CACHE) >= _MAX_TTS_CACHE_ITEMS:
                    _AUDIO_CACHE.popitem(last=False)
                _AUDIO_CACHE[cache_key] = {
                    "voice": used_voice,
                    "data_url": data_url,
                    "audio_b64": b64,
                    "format": "audio/mp3"
                }
                _AUDIO_CACHE.move_to_end(cache_key)

        return {
            "success": True,
            "voice": used_voice,
            "rate": norm_rate,
            "data_url": data_url,
            "audio_b64": b64,
            "format": "audio/mp3",
            "bytes_length": len(raw_mp3),
            "duration_sec": round(time.time() - t0, 2)
        }
    except Exception as e:
        try:
            cfg = db.load_config()
            if allow_fallback and cfg.get("enable_offline_fallback", True):
                spoken_fb = clean_text_for_speech(clean_text) or clean_text
                fb = offline_fallback.synthesize_wav_offline(spoken_fb, rate=norm_rate)
                if fb.get("success"):
                    if len(clean_text) <= _MAX_TTS_CACHE_CHARS:
                        with _CACHE_LOCK:
                            while len(_AUDIO_CACHE) >= _MAX_TTS_CACHE_ITEMS:
                                _AUDIO_CACHE.popitem(last=False)
                            _AUDIO_CACHE[cache_key] = {
                                "voice": fb.get("voice"),
                                "data_url": fb.get("data_url", ""),
                                "audio_b64": fb.get("audio_b64", ""),
                                "format": "audio/wav",
                            }
                            _AUDIO_CACHE.move_to_end(cache_key)
                    return fb
        except Exception:
            pass
        return {"success": False, "error": str(e)}


def get_demo_audio(voice: str = "en-IN-NeerjaNeural", rate: str = "+0%") -> dict:
    matched = next((v for v in EDGE_VOICES if v["id"] == voice), None)
    if not matched:
        matched = EDGE_VOICES[0]
    sample_text = matched["sample"]
    return synthesize_text(sample_text, voice=matched["id"], rate=rate, allow_fallback=False)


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

if __name__ == "__main__":
    res = get_demo_audio("en-IN-NeerjaNeural")
    print("Demo synthesized:", res.get("success"), "Length:", len(res.get("data_url", "")))
