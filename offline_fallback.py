"""
AntigravityFlow - Local Offline ASR & TTS Fallback Engine
==========================================================
Provides air-gapped / offline resilience when Cloud ASR or Edge TTS is unreachable:
  - Speech Recognition (ASR): Uses optional local Whisper/Vosk if installed, or Windows
    native System.Speech.Recognition.SpeechRecognitionEngine (hidden Win32 process).
  - Text-to-Speech (TTS): Uses Windows native System.Speech.Synthesis.SpeechSynthesizer
    to generate WAV audio completely offline with zero third-party binaries.
"""

import base64
import io
import os
import re
import subprocess
import tempfile
import threading
import wave

import numpy as np

_WHISPER_MODEL_LOCK = threading.Lock()
_WHISPER_MODEL = None


def _ps_hidden_flags() -> int:
    if os.name == "nt":
        return int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    return 0


def _run_powershell_script(script: str, timeout: float = 20.0) -> tuple:
    """Runs a PowerShell snippet silently without flashing a console window."""
    if os.name != "nt":
        return -1, "", "Non-Windows OS"
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    res = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=_ps_hidden_flags(),
    )
    return res.returncode, (res.stdout or "").strip(), (res.stderr or "").strip()


def _pcm16_to_wav_bytes(pcm_data: bytes, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm_data)
    return buf.getvalue()


def _try_whisper_offline(pcm_data: bytes, sample_rate: int = 16000) -> str:
    """Uses locally installed faster_whisper if available in the Python environment."""
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except Exception:
        return ""
    try:
        audio = np.frombuffer(pcm_data, dtype=np.int16).astype(np.float32) / 32768.0
        if len(audio) < int(sample_rate * 0.25):
            return ""
        global _WHISPER_MODEL
        with _WHISPER_MODEL_LOCK:
            if _WHISPER_MODEL is None:
                _WHISPER_MODEL = WhisperModel("tiny.en", device="cpu", compute_type="int8")
            model = _WHISPER_MODEL
        segments, _info = model.transcribe(audio, beam_size=1, vad_filter=True)
        return " ".join(s.text.strip() for s in segments if s.text and s.text.strip()).strip()
    except Exception:
        return ""


def _try_windows_speech_recognition(pcm_data: bytes, sample_rate: int = 16000, timeout: float = 12.0) -> str:
    """Transcribes PCM16 audio offline using built-in Windows System.Speech.Recognition."""
    if os.name != "nt" or not pcm_data or len(pcm_data) < 3200:
        return ""
    fd, wav_path = tempfile.mkstemp(prefix="agf_off_", suffix=".wav")
    try:
        with os.fdopen(fd, "wb") as wf:
            wf.write(_pcm16_to_wav_bytes(pcm_data, sample_rate=sample_rate))
        escaped_path = wav_path.replace("'", "''")
        ps_script = f"""
Add-Type -AssemblyName System.Speech
$rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine
try {{
  $rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
  $rec.SetInputToWaveFile('{escaped_path}')
  $chunks = @()
  while ($true) {{
    $r = $rec.Recognize()
    if ($null -eq $r) {{ break }}
    if ($r.Text) {{ $chunks += $r.Text }}
  }}
  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
  Write-Output ($chunks -join ' ')
}} finally {{
  $rec.Dispose()
}}
"""
        code, out, _err = _run_powershell_script(ps_script, timeout=timeout)
        if code == 0 and out:
            return out.strip()
    except Exception:
        pass
    finally:
        try:
            if os.path.exists(wav_path):
                os.remove(wav_path)
        except OSError:
            pass
    return ""


def transcribe_pcm_offline(pcm_data: bytes, sample_rate: int = 16000) -> str:
    """Offline fallback ASR cascade: local Whisper (if installed) -> Windows System.Speech."""
    if not pcm_data or len(pcm_data) < 1600:
        return ""
    txt = _try_whisper_offline(pcm_data, sample_rate=sample_rate)
    if txt:
        return txt
    return _try_windows_speech_recognition(pcm_data, sample_rate=sample_rate)


def _edge_rate_to_sapi_rate(rate_str: str) -> int:
    """Maps Edge TTS percentage rate strings (e.g. '+35%') to SAPI SpeechSynthesizer [-10..10] scale."""
    try:
        num = int(str(rate_str or "+0").replace("%", "").strip())
    except Exception:
        num = 0
    return max(-10, min(10, int(round(num / 10.0))))


def _pick_sapi_voice_token(tokens, preferred_voice: str = ""):
    """Selects the best matching Windows OneCore / SAPI5 voice token for the user's locale & gender."""
    if not tokens or tokens.Count <= 0:
        return None
    pref = (preferred_voice or "").strip().lower()
    want_india = "en-in" in pref or "neerja" in pref or "prabhat" in pref or "heera" in pref or "ravi" in pref
    want_male = any(k in pref for k in ("prabhat", "guy", "christopher", "ryan", "ravi", "david", "mark"))
    want_female = any(k in pref for k in ("neerja", "jenny", "aria", "sonia", "heera", "zira"))

    best_tok = tokens.Item(0)
    best_score = -999
    for idx in range(tokens.Count):
        try:
            tok = tokens.Item(idx)
            desc = (tok.GetDescription() or "").lower()
            tok_id = (getattr(tok, "Id", "") or "").lower()
            hay = f"{desc} {tok_id}"
            score = 0
            if pref and (pref == tok_id or pref in desc):
                score += 100
            if want_india and ("india" in hay or "enin" in hay or "heera" in hay or "ravi" in hay):
                score += 40
            elif not want_india and ("united states" in hay or "enus" in hay):
                score += 12
            if want_male and any(m in hay for m in ("ravi", "mark", "david")):
                score += 20
                if "ravi" in hay and want_india:
                    score += 15
                elif "mark" in hay and not want_india:
                    score += 8
            elif want_female and any(f in hay for f in ("heera", "zira")):
                score += 20
                if "heera" in hay and want_india:
                    score += 15
                elif "zira" in hay and not want_india:
                    score += 10
            if "desktop" not in hay:
                # Prefer newer Windows 10/11 OneCore voices when available
                score += 4
            if score > best_score:
                best_score = score
                best_tok = tok
        except Exception:
            continue
    return best_tok


def _parse_windows_voice_entry(desc: str, tok_id: str = "") -> dict:
    """Normalizes a Windows OneCore/SAPI5 voice token into a UI-ready voice descriptor."""
    raw_desc = str(desc or "").strip()
    raw_id = str(tok_id or raw_desc).strip()
    low = f"{raw_desc} {raw_id}".lower()

    # Friendly name extraction ("Microsoft Ravi - English (India)" -> "Ravi")
    base_part = raw_desc.split(" - ", 1)[0].strip()
    short_name = re.sub(r"^microsoft\s+", "", base_part, flags=re.IGNORECASE).strip() or raw_desc or "Windows Voice"
    short_name = re.sub(r"\s+(desktop|mobile)$", "", short_name, flags=re.IGNORECASE).strip() or short_name

    if "india" in low or "enin" in low or "en-in" in low or "heera" in low or "ravi" in low:
        locale, region = "en-IN", "India"
    elif "united kingdom" in low or "engb" in low or "en-gb" in low or "hazel" in low or "george" in low or "susan" in low:
        locale, region = "en-GB", "United Kingdom"
    elif "australia" in low or "enau" in low or "catherine" in low or "james" in low:
        locale, region = "en-AU", "Australia"
    elif "canada" in low or "enca" in low or "linda" in low or "richard" in low:
        locale, region = "en-CA", "Canada"
    else:
        locale, region = "en-US", "United States"

    if any(m in low for m in ("ravi", "david", "mark", "george", "richard", "james", "guy", "ryan")):
        gender = "Male"
    elif any(f in low for f in ("heera", "zira", "hazel", "susan", "catherine", "linda", "aria", "jenny")):
        gender = "Female"
    else:
        gender = "Natural"

    flag = {"en-IN": "🇮🇳", "en-GB": "🇬🇧", "en-AU": "🇦🇺", "en-CA": "🇨🇦"}.get(locale, "🇺🇸")
    lang_tag = f"English - {region}"
    if " - " in raw_desc:
        parsed_lang = raw_desc.split(" - ", 1)[1].strip()
        if parsed_lang:
            lang_tag = parsed_lang
    return {
        "id": raw_desc or raw_id,
        "token_id": raw_id,
        "name": short_name,
        "locale": locale,
        "region": region,
        "gender": gender,
        "label": f"{flag} {short_name} ({lang_tag}, {gender} On-Device)",
        "sample": f"Hello! I am {short_name}, running on your Windows device with zero internet latency.",
        "engine": "windows-native",
    }


def list_windows_voices() -> list:
    """Lists installed Windows OneCore and SAPI5 TTS voices in preference order."""
    if os.name != "nt":
        return []
    voices = []
    seen_names = set()

    def _add_voice(desc: str, tok_id: str):
        item = _parse_windows_voice_entry(desc, tok_id)
        key = item["name"].lower()
        if key in seen_names:
            return
        seen_names.add(key)
        voices.append(item)

    did_init = False
    try:
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore
        try:
            pythoncom.CoInitialize()
            did_init = True
        except Exception:
            pass
        try:
            cat = win32com.client.Dispatch("SAPI.SpObjectTokenCategory")
            cat.SetId(r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices", False)
            tokens = cat.EnumerateTokens()
            for idx in range(tokens.Count if tokens else 0):
                try:
                    tok = tokens.Item(idx)
                    _add_voice(tok.GetDescription() or "", getattr(tok, "Id", "") or "")
                except Exception:
                    continue
        except Exception:
            pass
        try:
            sp = win32com.client.Dispatch("SAPI.SpVoice")
            tokens = sp.GetVoices()
            for idx in range(tokens.Count if tokens else 0):
                try:
                    tok = tokens.Item(idx)
                    _add_voice(tok.GetDescription() or "", getattr(tok, "Id", "") or "")
                except Exception:
                    continue
        except Exception:
            pass
    except Exception:
        pass
    finally:
        if did_init:
            try:
                import pythoncom  # type: ignore
                pythoncom.CoUninitialize()
            except Exception:
                pass

    if not voices:
        try:
            import winreg
            for hive_path in (
                r"SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens",
                r"SOFTWARE\Microsoft\Speech\Voices\Tokens",
            ):
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, hive_path) as k:
                        idx = 0
                        while True:
                            try:
                                sub = winreg.EnumKey(k, idx)
                                idx += 1
                                with winreg.OpenKey(k, sub) as sk:
                                    try:
                                        desc, _ = winreg.QueryValueEx(sk, "")
                                    except Exception:
                                        desc = sub
                                    _add_voice(str(desc), sub)
                            except OSError:
                                break
                except Exception:
                    continue
        except Exception:
            pass

    # Prefer Indian voices first (matching app default UX), then US/UK alphabetically
    voices.sort(key=lambda v: (0 if v["locale"] == "en-IN" else 1, v["name"].lower()))
    return voices


def _synthesize_sapi_com_wav(text: str, rate: str = "+0%", voice: str = "") -> dict:
    """In-process Windows SAPI5 + OneCore COM speech synthesis (~25-60ms, zero shell spawn)."""
    if os.name != "nt":
        return {"success": False, "error": "Non-Windows OS"}
    try:
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore
    except Exception as e:
        return {"success": False, "error": str(e)}

    did_init = False
    try:
        pythoncom.CoInitialize()
        did_init = True
    except Exception:
        pass

    try:
        sp = win32com.client.Dispatch("SAPI.SpVoice")
        chosen_desc = "Windows OneCore Native"
        selected = False
        try:
            cat = win32com.client.Dispatch("SAPI.SpObjectTokenCategory")
            cat.SetId(r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices", False)
            tokens = cat.EnumerateTokens()
            if tokens and tokens.Count > 0:
                tok = _pick_sapi_voice_token(tokens, preferred_voice=voice)
                if tok is not None:
                    sp.Voice = tok
                    chosen_desc = tok.GetDescription() or chosen_desc
                    selected = True
        except Exception:
            selected = False

        if not selected:
            try:
                tokens = sp.GetVoices()
                if tokens and tokens.Count > 0:
                    tok = _pick_sapi_voice_token(tokens, preferred_voice=voice)
                    if tok is not None:
                        sp.Voice = tok
                        chosen_desc = tok.GetDescription() or "Windows SAPI5 Native"
            except Exception:
                pass

        sp.Rate = _edge_rate_to_sapi_rate(rate)
        ms = win32com.client.Dispatch("SAPI.SpMemoryStream")
        wf = ms.Format.GetWaveFormatEx()
        sp.AudioOutputStream = ms
        sp.Speak(text)
        pcm = bytes(ms.GetData() or b"")
        if not pcm:
            return {"success": False, "error": "Windows SAPI produced empty PCM"}

        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(max(1, int(getattr(wf, "Channels", 1) or 1)))
            w.setsampwidth(max(1, int(getattr(wf, "BitsPerSample", 16) or 16) // 8))
            w.setframerate(max(8000, int(getattr(wf, "SamplesPerSec", 22050) or 22050)))
            w.writeframes(pcm)
        wav_bytes = buf.getvalue()
        wav_b64 = base64.b64encode(wav_bytes).decode("ascii")
        return {
            "success": True,
            "engine": "windows-native",
            "voice": chosen_desc,
            "rate": str(rate or "+0%"),
            "data_url": f"data:audio/wav;base64,{wav_b64}",
            "audio_b64": wav_b64,
            "format": "audio/wav",
            "bytes_length": len(wav_bytes),
            "offline_fallback": True,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        if did_init:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass


def synthesize_wav_offline(text: str, rate: str = "+0%", voice: str = "") -> dict:
    """Generates WAV speech audio offline via in-process Windows SAPI5/OneCore, with PowerShell fallback."""
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", str(text or "")).strip()
    if os.name != "nt" or not clean:
        return {"success": False, "error": "Offline TTS unavailable"}

    com_res = _synthesize_sapi_com_wav(clean, rate=rate, voice=voice)
    if com_res.get("success"):
        return com_res

    sapi_rate = _edge_rate_to_sapi_rate(rate)
    b64_text = base64.b64encode(clean.encode("utf-8")).decode("ascii")
    ps_script = f"""
Add-Type -AssemblyName System.Speech
$txt = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{b64_text}'))
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$ms = New-Object System.IO.MemoryStream
try {{
  $synth.Rate = {sapi_rate}
  $synth.SetOutputToWaveStream($ms)
  $synth.Speak($txt)
  $bytes = $ms.ToArray()
  Write-Output ([System.Convert]::ToBase64String($bytes))
}} finally {{
  $ms.Dispose()
  $synth.Dispose()
}}
"""
    try:
        code, out, err = _run_powershell_script(ps_script, timeout=20.0)
        if code == 0 and out and len(out) > 64:
            wav_b64 = out.splitlines()[-1].strip()
            wav_bytes = base64.b64decode(wav_b64)
            return {
                "success": True,
                "engine": "windows-native",
                "voice": "Windows-SystemSpeech-Offline",
                "rate": str(rate or "+0%"),
                "data_url": f"data:audio/wav;base64,{wav_b64}",
                "audio_b64": wav_b64,
                "format": "audio/wav",
                "bytes_length": len(wav_bytes),
                "offline_fallback": True,
            }
        return {"success": False, "error": err or com_res.get("error") or "Offline speech synthesis failed"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_offline_capabilities() -> dict:
    """Reports local offline speech fallback backends cleanly."""
    has_whisper = False
    try:
        import importlib.util
        has_whisper = importlib.util.find_spec("faster_whisper") is not None
    except Exception:
        has_whisper = False
    return {
        "os": os.name,
        "offline_asr_available": os.name == "nt" or has_whisper,
        "offline_asr_backend": "faster_whisper" if has_whisper else ("windows_sapi" if os.name == "nt" else "none"),
        "offline_tts_available": os.name == "nt",
        "offline_tts_backend": "windows_sapi" if os.name == "nt" else "none",
    }
