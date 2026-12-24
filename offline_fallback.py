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
import wave

import numpy as np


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
        model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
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


def synthesize_wav_offline(text: str, rate: str = "+0%") -> dict:
    """Generates WAV speech audio offline via Windows System.Speech.Synthesis."""
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", str(text or "")).strip()
    if os.name != "nt" or not clean:
        return {"success": False, "error": "Offline TTS unavailable"}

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
                "voice": "Windows-SystemSpeech-Offline",
                "rate": str(rate or "+0%"),
                "data_url": f"data:audio/wav;base64,{wav_b64}",
                "audio_b64": wav_b64,
                "format": "audio/wav",
                "bytes_length": len(wav_bytes),
                "offline_fallback": True,
            }
        return {"success": False, "error": err or "Offline speech synthesis failed"}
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
