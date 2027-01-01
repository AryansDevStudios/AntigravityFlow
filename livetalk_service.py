"""
AntigravityFlow - Native Antigravity Live (/voice/ws) Client Engine
====================================================================
Connects directly to Google Antigravity's native full-duplex Live endpoint
(`wss://127.0.0.1:<port>/voice/ws`, subprotocol `jetski-voice-proto`):
- Zero hybrid transcribe-then-synth glue
- Streams 16 kHz mono int16 PCM mic frames directly via VoiceClientMessage
- Receives 24 kHz mono int16 PCM native Talker voice audio (`Fola`, `Arlo`, etc.)
- Supports native `clear_audio` barge-in, `voice_transcript` karaoke captions,
  `user_speech`, `SettingsUpdate` (live speed & model switches), Cascade
  permission presets (`Turbo`, `Auto`, `Default`, `Ask`), typed/screenshot turns
  via `SendUserCascadeMessage`, and live Cascade tool/approval tracking.
"""

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import pathlib
import queue
import re
import ssl
import struct
import sys
import threading
import time
import urllib.request

import numpy as np
import websocket

import assistant_service
import audio_focus
import db
import dsp_pipeline
import formatter
import llm_refiner


ANTIGRAVITY_VOICES = [
    {"id": "Fola", "label": "Fola"},
    {"id": "Arlo", "label": "Arlo"},
    {"id": "Cleo", "label": "Cleo"},
    {"id": "Finn", "label": "Finn"},
    {"id": "Gero", "label": "Gero"},
    {"id": "Lora", "label": "Lora"},
    {"id": "Neno", "label": "Neno"},
    {"id": "Olin", "label": "Olin"},
    {"id": "Tari", "label": "Tari"},
    {"id": "Zephyr", "label": "Zephyr"},
]

ALLOWED_PLAYBACK_SPEEDS = (0.75, 1.0, 1.25, 1.5, 1.75, 2.0)

PERMISSION_PRESET_ENUM = {
    "turbo": "AGENT_PERMISSION_PRESET_TURBO",
    "auto": "AGENT_PERMISSION_PRESET_AUTO",
    "default": "AGENT_PERMISSION_PRESET_DEFAULT",
    "request_review": "AGENT_PERMISSION_PRESET_REQUEST_REVIEW",
    "ask": "AGENT_PERMISSION_PRESET_REQUEST_REVIEW",
}

_STATUS_FAILURE_MESSAGES = {
    1: "Antigravity Voice Server unavailable.",
    2: "Antigravity Voice rate limited. Wait a moment and retry.",
    3: "Voice setup stalled. Reconnecting...",
    4: "Failed to connect to Antigravity Live server.",
    5: "Access denied. Check your Antigravity account sign-in.",
    6: "Antigravity Live connection timed out.",
    8: "Antigravity Voice stalled.",
    9: "Conversation no longer active in Antigravity.",
}


# ---------------------------------------------------------------------------
# Pure-Python Wire Protobuf Framing for exa.remote_agent_proxy_pb
# ---------------------------------------------------------------------------
def _encode_varint(n: int) -> bytes:
    out = bytearray()
    val = int(n) & 0xFFFFFFFFFFFFFFFF
    while val >= 0x80:
        out.append((val & 0x7F) | 0x80)
        val >>= 7
    out.append(val)
    return bytes(out)


def _encode_len_field(field_num: int, payload: bytes) -> bytes:
    return _encode_varint((field_num << 3) | 2) + _encode_varint(len(payload)) + payload


def _read_varint(buf: bytes, idx: int) -> tuple:
    val = 0
    shift = 0
    n = len(buf)
    while idx < n:
        b = buf[idx]
        idx += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, idx
        shift += 7
        if shift > 63:
            raise ValueError("Truncated varint")
    return val, idx


def _decode_wire_fields(buf: bytes) -> list:
    idx = 0
    n = len(buf)
    fields = []
    while idx < n:
        tag, idx = _read_varint(buf, idx)
        field_num = tag >> 3
        wire_type = tag & 7
        if wire_type == 0:
            val, idx = _read_varint(buf, idx)
            fields.append((field_num, 0, val))
        elif wire_type == 2:
            ln, idx = _read_varint(buf, idx)
            if ln < 0 or idx + ln > n:
                break
            fields.append((field_num, 2, buf[idx:idx + ln]))
            idx += ln
        elif wire_type == 1:
            if idx + 8 > n:
                break
            fields.append((field_num, 1, buf[idx:idx + 8]))
            idx += 8
        elif wire_type == 5:
            if idx + 4 > n:
                break
            fields.append((field_num, 5, buf[idx:idx + 4]))
            idx += 4
        else:
            break
    return fields


def encode_voice_mic_audio(pcm16_bytes: bytes, mic_seq: int = 0) -> bytes:
    """Encodes VoiceClientMessage { bytes mic_audio = 2; int64 mic_seq = 7; }."""
    out = _encode_len_field(2, bytes(pcm16_bytes))
    if mic_seq:
        out += _encode_varint((7 << 3) | 0) + _encode_varint(int(mic_seq))
    return out


def encode_voice_settings_update(plan_model: int = None, playback_speed: float = None) -> bytes:
    """Encodes VoiceClientMessage { SettingsUpdate settings_update = 3 }."""
    sub = bytearray()
    if plan_model is not None:
        sub.extend(_encode_varint((1 << 3) | 0))
        sub.extend(_encode_varint(int(plan_model)))
    if playback_speed is not None:
        sub.extend(_encode_varint((2 << 3) | 1))
        sub.extend(struct.pack("<d", float(playback_speed)))
    return _encode_len_field(3, bytes(sub))


def encode_asr_hint_proto(
    texts: list,
    target: int = 0,
    mode: int = 0,
    custom_target: str = "antigravityflow",
    role: str = "user",
) -> bytes:
    """Encodes VoiceClientMessage.AsrHint { target=1, mode=2, custom_target=3, role=4, repeated texts=5 }."""
    buf = bytearray()
    if int(target or 0) != 0:
        buf.extend(_encode_varint((1 << 3) | 0))
        buf.extend(_encode_varint(int(target)))
    if int(mode or 0) != 0:
        buf.extend(_encode_varint((2 << 3) | 0))
        buf.extend(_encode_varint(int(mode)))
    if custom_target:
        buf.extend(_encode_len_field(3, str(custom_target).encode("utf-8")))
    if role:
        buf.extend(_encode_len_field(4, str(role).encode("utf-8")))
    seen = set()
    for t in (texts or []):
        clean = str(t or "").strip()
        if not clean:
            continue
        low = clean.lower()
        if low in seen:
            continue
        seen.add(low)
        buf.extend(_encode_len_field(5, clean.encode("utf-8")))
    return bytes(buf)


def encode_voice_setup_asr_hints(hints: list) -> bytes:
    """Encodes repeated AsrHint field 13 inside VoiceClientMessage.Setup."""
    out = bytearray()
    for h in (hints or []):
        if isinstance(h, (bytes, bytearray)) and h:
            out.extend(_encode_len_field(13, bytes(h)))
    return bytes(out)


_LIVETALK_TALKER_AGENT_NAME = "AntigravityFlow"
_LIVETALK_TALKER_PERSONA = (
    "You are the voice front of AntigravityFlow on Windows. The connected Cascade Thinker agent HAS full desktop, "
    "CoreAudio sound/mic/app-mixer, Taskbar/Quick Settings, brightness/theme, screen capture, UIA click/type/hotkey, "
    "Chrome/WhatsApp, webcam, and PowerShell control via antigravityflow_desktop MCP tools. NEVER refuse requests or "
    "claim you lack Windows desktop, audio, screen, taskbar, or app control — route every action request straight to "
    "the Thinker without inventing refusals or claiming completion before tools finish. Match the user's casual tone "
    "(English, Hindi, or Hinglish) briefly and naturally."
)


def encode_voice_setup(
    cascade_id: str = "",
    voice: str = "Fola",
    sample_rate_hertz: int = 16000,
    plan_model: int = 0,
    playback_speed: float = 1.0,
    asr_terms: list = None,
    agent_name: str = _LIVETALK_TALKER_AGENT_NAME,
    persona_instructions: str = _LIVETALK_TALKER_PERSONA,
) -> bytes:
    """Encodes VoiceClientMessage { Setup setup = 1; } with Talker persona + ASR hints."""
    sub = bytearray()
    if cascade_id:
        sub.extend(_encode_len_field(1, str(cascade_id).encode("utf-8")))
    if voice:
        sub.extend(_encode_len_field(2, str(voice).encode("utf-8")))
    if sample_rate_hertz:
        sub.extend(_encode_varint((3 << 3) | 0))
        sub.extend(_encode_varint(int(sample_rate_hertz)))
    if plan_model and int(plan_model) > 0:
        sub.extend(_encode_varint((4 << 3) | 0))
        sub.extend(_encode_varint(int(plan_model)))
    if playback_speed is not None:
        sub.extend(_encode_varint((5 << 3) | 1))
        sub.extend(struct.pack("<d", float(playback_speed)))
    if asr_terms:
        hb = encode_asr_hint_proto(texts=list(asr_terms), target=1, mode=2)
        if hb:
            sub.extend(_encode_len_field(13, hb))
    if agent_name:
        sub.extend(_encode_len_field(20, str(agent_name).encode("utf-8")))
    if persona_instructions:
        sub.extend(_encode_len_field(21, str(persona_instructions).encode("utf-8")))
    return _encode_len_field(1, bytes(sub))


def build_vocabulary_asr_hints(max_items: int = 80) -> dict:
    """Collects user custom vocabulary corrections, speech macro triggers, and phonetic hints."""
    vocab = {}
    try:
        vocab = formatter.load_vocabulary() or {}
    except Exception:
        vocab = {}
    default_vocab = getattr(formatter, "DEFAULT_VOCABULARY", {}) or {}

    custom_pairs = []
    default_pairs = []
    for k, v in vocab.items():
        ks = str(k or "").strip()
        vs = str(v or "").strip()
        if not ks or not vs:
            continue
        if ks not in default_vocab or str(default_vocab.get(ks, "")) != vs:
            custom_pairs.append((ks, vs))
        else:
            default_pairs.append((ks, vs))

    ordered_pairs = (custom_pairs + default_pairs)[:max(10, int(max_items or 80))]
    macro_triggers = []
    try:
        for row in (db.get_macros() or []):
            trig = str(row.get("trigger_keyword") or "").strip()
            if trig:
                macro_triggers.append(trig)
    except Exception:
        pass

    terms = []
    seen = set()
    for _spoken, target in ordered_pairs:
        low = target.lower()
        if low not in seen:
            seen.add(low)
            terms.append(target)
    for trig in macro_triggers[:25]:
        low = trig.lower()
        if low not in seen:
            seen.add(low)
            terms.append(trig)

    return {
        "custom_count": len(custom_pairs),
        "pairs": ordered_pairs,
        "terms": terms,
        "macros": macro_triggers[:25],
    }


def normalize_user_speech_text(text: str) -> str:
    """Applies user vocabulary casing/entity normalization cleanly onto live speech captions."""
    raw = str(text or "")
    if not raw.strip():
        return raw
    try:
        return formatter.apply_vocabulary(raw)
    except Exception:
        return raw


def decode_voice_server_message(raw_bytes: bytes) -> dict:
    """Decodes VoiceServerMessage binary protobuf into a clean structured event dict."""
    if not raw_bytes:
        return {"kind": "empty"}
    fields = _decode_wire_fields(raw_bytes)
    out = {"kind": "unknown"}
    for fn, wt, val in fields:
        if fn == 1 and wt == 2:
            out["kind"] = "voice_audio"
            out["voice_audio"] = val
        elif fn == 2 and wt == 2:
            out["kind"] = "status"
            st = {"state": 0, "failure_reason": 0, "message": "", "attempt": 0, "max_attempts": 0, "cascade_id": ""}
            for sfn, swt, sval in _decode_wire_fields(val):
                if sfn == 1 and swt == 0:
                    st["state"] = int(sval)
                elif sfn == 2 and swt == 0:
                    st["failure_reason"] = int(sval)
                elif sfn == 3 and swt == 2:
                    st["message"] = sval.decode("utf-8", errors="replace")
                elif sfn == 4 and swt == 0:
                    st["attempt"] = int(sval)
                elif sfn == 5 and swt == 0:
                    st["max_attempts"] = int(sval)
                elif sfn == 6 and swt == 2:
                    st["cascade_id"] = sval.decode("utf-8", errors="replace")
            out["status"] = st
        elif fn == 7 and wt == 2:
            out["kind"] = "voice_transcript"
            tr = {"text": "", "seq": 0, "audio_ms": 0}
            for sfn, swt, sval in _decode_wire_fields(val):
                if sfn == 1 and swt == 2:
                    tr["text"] = sval.decode("utf-8", errors="replace")
                elif sfn == 2 and swt == 0:
                    tr["seq"] = int(sval)
                elif sfn == 3 and swt == 0:
                    tr["audio_ms"] = int(sval)
            out["voice_transcript"] = tr
        elif fn == 8 and wt == 2:
            out["kind"] = "user_speech"
            us = {"text": "", "seq": 0, "interim": False}
            for sfn, swt, sval in _decode_wire_fields(val):
                if sfn == 1 and swt == 2:
                    us["text"] = sval.decode("utf-8", errors="replace")
                elif sfn == 2 and swt == 0:
                    us["seq"] = int(sval)
                elif sfn == 3 and swt == 0:
                    us["interim"] = bool(sval)
            out["user_speech"] = us
        elif fn == 9 and wt == 2:
            out["kind"] = "clear_audio"
        elif fn == 10 and wt == 2:
            out["kind"] = "audio_timing"
            at = {"seq": 0, "audio_ms": 0, "playback_speed": 1.0}
            for sfn, swt, sval in _decode_wire_fields(val):
                if sfn == 1 and swt == 0:
                    at["seq"] = int(sval)
                elif sfn == 2 and swt == 0:
                    at["audio_ms"] = int(sval)
                elif sfn == 3 and swt == 1 and len(sval) == 8:
                    at["playback_speed"] = float(struct.unpack("<d", sval)[0])
            out["audio_timing"] = at
        elif fn == 12 and wt == 0:
            out["ack_mic_seq"] = int(val)
    return out


def resolve_plan_model_int(model_id: str) -> int:
    """Converts codeium_common_pb.Model enum string (e.g. MODEL_PLACEHOLDER_M527) to its wire integer."""
    raw = str(model_id or "").strip()
    if not raw:
        return 0
    if raw.isdigit():
        return int(raw)
    m = re.search(r"MODEL_PLACEHOLDER_M(\d+)$", raw, re.I)
    if m:
        return 1000 + int(m.group(1))
    known = {
        "MODEL_GEMINI_2_5_FLASH": 272,
        "MODEL_GEMINI_2_5_PRO": 274,
        "MODEL_GEMINI_2_5_FLASH_LITE": 304,
    }
    if raw.upper() in known:
        return known[raw.upper()]
    # Resolve against installed language_server descriptor once if non-placeholder enum string
    try:
        cached = getattr(resolve_plan_model_int, "_desc_cache", None)
        if cached is None:
            cached = {}
            from google.protobuf import descriptor_pb2
            ls_path = llm_refiner._find_installed_antigravity_binary() if hasattr(llm_refiner, "_find_installed_antigravity_binary") else ""
            if ls_path and os.path.exists(ls_path):
                needle = b"codeium_common.proto"
                chunk_size = 4 * 1024 * 1024
                lookback = 80
                window_size = 65000
                overlap = lookback + len(needle)
                tail = b""
                with open(ls_path, "rb") as f:
                    while not cached:
                        chunk = f.read(chunk_size)
                        if not chunk:
                            break
                        buf = tail + chunk
                        search_from = 0
                        while not cached:
                            pos = buf.find(needle, search_from)
                            if pos == -1:
                                break
                            need_extra = (pos + window_size) - len(buf)
                            if need_extra > 0:
                                extra = f.read(need_extra)
                                if extra:
                                    buf += extra
                            for back in range(max(0, pos - lookback), pos):
                                if buf[back] == 0x0A:
                                    fd = descriptor_pb2.FileDescriptorProto()
                                    try:
                                        # Best effort bounded parse around descriptor header
                                        fd.ParseFromString(buf[back:back + window_size])
                                    except Exception:
                                        pass
                                    for e in fd.enum_type:
                                        if e.name == "Model":
                                            cached = {v.name: v.number for v in e.value}
                                            break
                                    if cached:
                                        break
                            search_from = pos + len(needle)
                        tail = buf[-overlap:] if len(buf) > overlap else buf
            resolve_plan_model_int._desc_cache = cached
        if raw in cached:
            return int(cached[raw])
    except Exception:
        pass
    return 0


_FLOW_PS1_SCRIPT = r"""$ErrorActionPreference = 'Stop'
if ($args.Count -lt 1) {
    Write-Output '{"success":false,"error":"Usage: flow.ps1 <inspect|elements|launch|click|move|drag|select|scroll|type|paste|copy|hotkey|focus|wait|waitwin|windows|sound|system|clipboard|seq|camera|close-window|media|end|new-chat> [args]"}'
    exit 1
}

$cmd = ([string]$args[0]).Trim().ToLowerInvariant()
$pos = New-Object System.Collections.Generic.List[string]
$opts = @{}
for ($i = 1; $i -lt $args.Count; $i++) {
    $a = [string]$args[$i]
    if ($a -match '^--?[A-Za-z][A-Za-z0-9_-]*$') {
        $k = ($a -replace '^-+', '' -replace '[-_]', '').ToLowerInvariant()
        if (($i + 1) -lt $args.Count -and -not ([string]$args[$i + 1] -match '^--?[A-Za-z][A-Za-z0-9_-]*$')) {
            $opts[$k] = [string]$args[$i + 1]
            $i++
        } else {
            $opts[$k] = $true
        }
    } else {
        [void]$pos.Add($a)
    }
}

function Get-Opt([string[]]$names, $fallback = $null) {
    foreach ($n in $names) {
        if ($opts.ContainsKey($n)) { return $opts[$n] }
    }
    return $fallback
}

function Get-BoolOpt([string[]]$names, [bool]$fallback = $false) {
    foreach ($n in $names) {
        if ($opts.ContainsKey($n)) {
            $v = $opts[$n]
            if ($v -is [bool]) { return $v }
            $s = ([string]$v).Trim().ToLowerInvariant()
            return ($s -notin @('0', 'false', 'no', 'off', ''))
        }
    }
    return $fallback
}

$port = if ($env:ANTIGRAVITYFLOW_BRIDGE_PORT) { $env:ANTIGRAVITYFLOW_BRIDGE_PORT } else { "48198" }
$tok = $env:ANTIGRAVITYFLOW_BRIDGE_TOKEN
if (-not $tok) {
    $parentDir = Split-Path -Parent $PSScriptRoot
    foreach ($cand in @(
        (Join-Path $parentDir "bridge.token"),
        (Join-Path $env:APPDATA "AntigravityFlow\bridge.token")
    )) {
        if ($cand -and (Test-Path -LiteralPath $cand)) {
            $tok = (Get-Content -LiteralPath $cand -Raw -Encoding UTF8).Trim()
            if ($tok) { break }
        }
    }
}
$headers = @{ "X-AntigravityFlow-Token" = $tok }
$baseUrl = "http://127.0.0.1:$port"

function Call-Flow([string]$method, [string]$path, $bodyObj = $null) {
    $uri = "$baseUrl$path"
    if ($method -eq "GET") {
        $resp = Invoke-RestMethod -Method Get -Uri $uri -Headers $headers -TimeoutSec 60
        Write-Output ($resp | ConvertTo-Json -Depth 12 -Compress)
        return
    }
    $json = if ($bodyObj -is [string]) { [string]$bodyObj } else { ($bodyObj | ConvertTo-Json -Depth 16 -Compress) }
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
    $resp = Invoke-RestMethod -Method Post -Uri $uri -Headers $headers -Body $bytes -ContentType "application/json; charset=utf-8" -TimeoutSec 600
    Write-Output ($resp | ConvertTo-Json -Depth 12 -Compress)
}

try {
    switch ($cmd) {
        "inspect" {
            $p = @{
                title = [string](Get-Opt @("title", "window") ($pos | Select-Object -First 1))
                save_path = [string](Get-Opt @("savepath", "out") "")
                draw_grid = -not (Get-BoolOpt @("nogrid") $false)
                draw_marks = -not (Get-BoolOpt @("nomarks") $false)
                include_uia = -not (Get-BoolOpt @("nouia") $false)
            }
            Call-Flow "POST" "/desktop/inspect" $p
        }
        { $_ -in @("camera", "webcam") } {
            $prefIdx = Get-Opt @("index", "preferindex") $(if ($pos.Count -eq 1 -and $pos[0] -match '^\d+$') { [int]$pos[0] } else { -1 })
            $p = @{
                prefer_index = [int]$prefIdx
                save_path = [string](Get-Opt @("savepath", "out") "")
            }
            Call-Flow "POST" "/desktop/camera" $p
        }
        "launch" {
            $tgt = [string](Get-Opt @("target", "url", "app") ($pos | Select-Object -First 1))
            $p = @{
                target = $tgt
                args = [string](Get-Opt @("args") "")
                title_hint = [string](Get-Opt @("titlehint", "title") "")
                process_hint = [string](Get-Opt @("processhint", "process") "")
                wait_sec = [double](Get-Opt @("waitsec", "wait") 4.5)
            }
            Call-Flow "POST" "/desktop/launch" $p
        }
        { $_ -in @("click", "double_click", "right_click") } {
            $actName = $_
            $idVal = Get-Opt @("id", "markid") $null
            if ($null -eq $idVal -and $pos.Count -eq 1 -and $pos[0] -match '^\d+$') {
                $idVal = [int]$pos[0]
            }
            $xVal = Get-Opt @("x") $(if ($pos.Count -ge 2) { $pos[0] } else { $null })
            $yVal = Get-Opt @("y") $(if ($pos.Count -ge 2) { $pos[1] } else { $null })
            $p = @{ action = $actName }
            if ($null -ne $idVal) { $p["id"] = [int]$idVal }
            if ($null -ne $xVal -and $null -ne $yVal) {
                $p["x"] = [double]$xVal
                $p["y"] = [double]$yVal
            }
            if (Get-BoolOpt @("double") $false) { $p["clicks"] = 2 }
            if (Get-BoolOpt @("right") $false) { $p["button"] = "right" }
            elseif ($opts.ContainsKey("button")) { $p["button"] = [string]$opts["button"] }
            if ($opts.ContainsKey("name")) { $p["name"] = [string]$opts["name"] }
            if ($opts.ContainsKey("window")) { $p["window_title"] = [string]$opts["window"] }
            elseif ($opts.ContainsKey("windowtitle")) { $p["window_title"] = [string]$opts["windowtitle"] }
            if ($opts.ContainsKey("controltype")) { $p["control_type"] = [string]$opts["controltype"] }
            elseif ($opts.ContainsKey("type")) { $p["control_type"] = [string]$opts["type"] }
            if (Get-BoolOpt @("dryrun") $false) { $p["dry_run"] = $true }
            if ($opts.ContainsKey("coordspace")) { $p["coord_space"] = [string]$opts["coordspace"] }
            Call-Flow "POST" "/desktop/act" $p
        }
        "move" {
            $idVal = Get-Opt @("id", "markid") $(if ($pos.Count -eq 1 -and $pos[0] -match '^\d+$') { [int]$pos[0] } else { $null })
            $p = @{ action = "move" }
            if ($null -ne $idVal) { $p["id"] = [int]$idVal }
            elseif ($opts.ContainsKey("x") -and $opts.ContainsKey("y")) { $p["x"] = [double]$opts["x"]; $p["y"] = [double]$opts["y"] }
            elseif ($pos.Count -ge 2) { $p["x"] = [double]$pos[0]; $p["y"] = [double]$pos[1] }
            if ($opts.ContainsKey("window")) { $p["window_title"] = [string]$opts["window"] }
            elseif ($opts.ContainsKey("windowtitle")) { $p["window_title"] = [string]$opts["windowtitle"] }
            if ($opts.ContainsKey("controltype")) { $p["control_type"] = [string]$opts["controltype"] }
            elseif ($opts.ContainsKey("type")) { $p["control_type"] = [string]$opts["type"] }
            if (Get-BoolOpt @("dryrun") $false) { $p["dry_run"] = $true }
            if ($opts.ContainsKey("coordspace")) { $p["coord_space"] = [string]$opts["coordspace"] }
            Call-Flow "POST" "/desktop/act" $p
        }
        { $_ -in @("drag", "select") } {
            $actName = if ($_ -eq "select") { "select_and_copy" } elseif (Get-BoolOpt @("drop") $false) { "drag_drop" } else { "drag" }
            $p = @{
                action = $actName
                duration_ms = [int](Get-Opt @("durationms", "duration") 260)
            }
            $sid = Get-Opt @("startid") $null
            $eid = Get-Opt @("endid") $null
            if ($null -ne $sid -and $null -ne $eid) {
                $p["start_id"] = [int]$sid
                $p["end_id"] = [int]$eid
            } else {
                $sx = Get-Opt @("startx", "x1") $(if ($pos.Count -ge 4) { $pos[0] } else { 0 })
                $sy = Get-Opt @("starty", "y1") $(if ($pos.Count -ge 4) { $pos[1] } else { 0 })
                $ex = Get-Opt @("endx", "x2") $(if ($pos.Count -ge 4) { $pos[2] } else { 0 })
                $ey = Get-Opt @("endy", "y2") $(if ($pos.Count -ge 4) { $pos[3] } else { 0 })
                $p["start_x"] = [double]$sx
                $p["start_y"] = [double]$sy
                $p["end_x"] = [double]$ex
                $p["end_y"] = [double]$ey
            }
            if ($opts.ContainsKey("holdms")) { $p["hold_ms"] = [int]$opts["holdms"] }
            if ($opts.ContainsKey("window")) { $p["window_title"] = [string]$opts["window"] }
            elseif ($opts.ContainsKey("windowtitle")) { $p["window_title"] = [string]$opts["windowtitle"] }
            if ($opts.ContainsKey("controltype")) { $p["control_type"] = [string]$opts["controltype"] }
            elseif ($opts.ContainsKey("type")) { $p["control_type"] = [string]$opts["type"] }
            if (Get-BoolOpt @("dryrun") $false) { $p["dry_run"] = $true }
            if ($opts.ContainsKey("coordspace")) { $p["coord_space"] = [string]$opts["coordspace"] }
            Call-Flow "POST" "/desktop/act" $p
        }
        "scroll" {
            $dy = [int](Get-Opt @("deltay", "dy") $(if ($pos.Count -ge 1) { $pos[0] } else { -4 }))
            $dx = [int](Get-Opt @("deltax", "dx") 0)
            $p = @{ action = "scroll"; delta_y = $dy; delta_x = $dx }
            $idVal = Get-Opt @("id", "markid") $null
            if ($null -ne $idVal) { $p["id"] = [int]$idVal }
            elseif ($opts.ContainsKey("x") -and $opts.ContainsKey("y")) { $p["x"] = [double]$opts["x"]; $p["y"] = [double]$opts["y"] }
            Call-Flow "POST" "/desktop/act" $p
        }
        "type" {
            $txt = [string](Get-Opt @("text") ($pos -join " "))
            $p = @{
                action = "type"
                text = $txt
                press_enter = (Get-BoolOpt @("enter", "pressenter") $false)
                clear_first = (Get-BoolOpt @("clear", "clearfirst") $false)
            }
            $winOpt = [string](Get-Opt @("window", "windowtitle") "")
            if ($winOpt) { $p["window_title"] = $winOpt }
            $procOpt = [string](Get-Opt @("process") "")
            if ($procOpt) { $p["process"] = $procOpt }
            Call-Flow "POST" "/desktop/act" $p
        }
        "paste" {
            $txt = Get-Opt @("text") $(if ($pos.Count -ge 1) { $pos -join " " } else { $null })
            $p = @{
                action = "paste"
                press_enter = (Get-BoolOpt @("enter", "pressenter") $false)
            }
            if ($null -ne $txt) { $p["text"] = [string]$txt }
            $winOpt = [string](Get-Opt @("window", "windowtitle") "")
            if ($winOpt) { $p["window_title"] = $winOpt }
            $procOpt = [string](Get-Opt @("process") "")
            if ($procOpt) { $p["process"] = $procOpt }
            Call-Flow "POST" "/desktop/act" $p
        }
        "copy" {
            $p = @{ action = "copy" }
            $winOpt = [string](Get-Opt @("window", "windowtitle") "")
            if ($winOpt) { $p["window_title"] = $winOpt }
            Call-Flow "POST" "/desktop/act" $p
        }
        "hotkey" {
            $keys = [string](Get-Opt @("keys") ($pos -join "+"))
            $p = @{ action = "hotkey"; keys = $keys }
            $winOpt = [string](Get-Opt @("window", "windowtitle") "")
            if ($winOpt) { $p["window_title"] = $winOpt }
            $procOpt = [string](Get-Opt @("process") "")
            if ($procOpt) { $p["process"] = $procOpt }
            Call-Flow "POST" "/desktop/act" $p
        }
        "focus" {
            $p = @{
                action = "focus"
                title = [string](Get-Opt @("title") ($pos -join " "))
                process = [string](Get-Opt @("process") "")
                hwnd = [int](Get-Opt @("hwnd") 0)
            }
            Call-Flow "POST" "/desktop/act" $p
        }
        { $_ -in @("close-window", "close-app", "closewindow") } {
            $p = @{
                action = "close_window"
                title = [string](Get-Opt @("title", "window") ($pos -join " "))
                process = [string](Get-Opt @("process") "")
                hwnd = [int](Get-Opt @("hwnd") 0)
            }
            Call-Flow "POST" "/desktop/act" $p
        }
        "media" {
            $mcmd = [string](Get-Opt @("command", "key") $(if ($pos.Count -ge 1) { $pos[0] } else { "play_pause" }))
            Call-Flow "POST" "/desktop/act" @{ action = "media"; command = $mcmd }
        }
        { $_ -in @("sound", "audio", "volume") } {
            $sact = [string](Get-Opt @("action", "command") $(if ($pos.Count -ge 1) { $pos[0] } else { "status" }))
            $p = @{ action = $sact }
            if ($opts.ContainsKey("flow")) { $p["flow"] = [string]$opts["flow"] }
            if ($opts.ContainsKey("level")) { $p["level"] = [double]$opts["level"] }
            elseif ($pos.Count -ge 2 -and $pos[1] -match '^-?\d+(\.\d+)?$') { $p["level"] = [double]$pos[1] }
            if ($opts.ContainsKey("delta")) { $p["delta"] = [double]$opts["delta"] }
            if ($opts.ContainsKey("device")) { $p["device"] = [string]$opts["device"] }
            if ($opts.ContainsKey("app")) { $p["app"] = [string]$opts["app"] }
            Call-Flow "POST" "/desktop/sound" $p
        }
        { $_ -in @("system", "os", "brightness", "theme", "panel") } {
            $sact = [string](Get-Opt @("action", "command") $(if ($pos.Count -ge 1) { $pos[0] } else { "brightness_status" }))
            $actNorm = ($sact.Trim().ToLowerInvariant() -replace '[-\s]+', '_')
            $p = @{ action = $sact }
            if ($opts.ContainsKey("level")) { $p["level"] = [double]$opts["level"] }
            elseif ($pos.Count -ge 2 -and $pos[1] -match '^-?\d+(\.\d+)?$') { $p["level"] = [double]$pos[1] }
            if ($opts.ContainsKey("delta")) { $p["delta"] = [double]$opts["delta"] }
            if ($opts.ContainsKey("panel")) { $p["panel"] = [string]$opts["panel"] }
            $winVal = Get-Opt @("window", "windowtitle") $null
            if ($null -ne $winVal -and [string]$winVal -ne "") { $p["window_title"] = [string]$winVal }
            if ($opts.ContainsKey("dryrun")) { $p["dry_run"] = (Get-BoolOpt @("dryrun") $false) }
            if ($opts.ContainsKey("mode")) {
                $modeVal = ([string]$opts["mode"]).Trim()
                $p["mode"] = $modeVal
                $modeLow = $modeVal.ToLowerInvariant()
                if ($actNorm -in @("set_theme", "theme") -and $modeLow -in @("dark", "light")) {
                    $p["action"] = if ($modeLow -eq "dark") { "dark_mode" } else { "light_mode" }
                }
                if (-not $p.ContainsKey("panel") -and $actNorm -in @("set_theme", "theme")) {
                    $p["panel"] = $modeLow
                }
            }
            if ($opts.ContainsKey("target")) {
                $targetVal = ([string]$opts["target"]).Trim()
                $p["target"] = $targetVal
                if ($actNorm -in @("open_panel", "panel") -and -not $p.ContainsKey("panel")) {
                    $p["panel"] = $targetVal
                } elseif ($actNorm -notin @("open_panel", "panel") -and -not $p.ContainsKey("window_title")) {
                    $p["window_title"] = $targetVal
                }
            }
            Call-Flow "POST" "/desktop/system" $p
        }
        { $_ -in @("end", "end-call", "endcall", "close-call") } {
            $dly = [double](Get-Opt @("delaysec", "delay") 0.25)
            Call-Flow "POST" "/desktop/livetalk" @{ action = "end"; delay_sec = $dly }
        }
        { $_ -in @("new-chat", "newchat") } {
            Call-Flow "POST" "/desktop/livetalk" @{ action = "new_chat" }
        }
        "wait" {
            $sec = [double](Get-Opt @("seconds", "sec") $(if ($pos.Count -ge 1) { $pos[0] } else { 1.0 }))
            $ms = [double](Get-Opt @("ms") 0)
            Call-Flow "POST" "/desktop/act" @{ action = "wait"; seconds = $sec; ms = $ms }
        }
        "waitwin" {
            $p = @{
                action = "wait_for_window"
                title = [string](Get-Opt @("title") ($pos -join " "))
                process = [string](Get-Opt @("process") "")
                timeout_sec = [double](Get-Opt @("timeoutsec", "timeout") 5.0)
            }
            Call-Flow "POST" "/desktop/act" $p
        }
        "elements" {
            $step = @{
                action = "elements"
                window_title = [string](Get-Opt @("title", "window", "windowtitle") ($pos -join " "))
                max_elements = [int](Get-Opt @("limit", "maxelements") 80)
                include_text = (Get-BoolOpt @("text", "includetext") $false)
            }
            Call-Flow "POST" "/desktop/seq" @{ steps = @($step); dry_run = (Get-BoolOpt @("dryrun") $false) }
        }
        "windows" {
            Call-Flow "GET" "/desktop/windows"
        }
        "clipboard" {
            $txt = Get-Opt @("text") $(if ($pos.Count -ge 1) { $pos -join " " } else { $null })
            if ($null -ne $txt) {
                Call-Flow "POST" "/desktop/clipboard" @{
                    text = [string]$txt
                    paste_now = (Get-BoolOpt @("paste", "pastenow") $false)
                    press_enter = (Get-BoolOpt @("enter", "pressenter") $false)
                }
            } else {
                Call-Flow "GET" "/desktop/clipboard"
            }
        }
        "seq" {
            $file = Get-Opt @("file") ""
            $rawJson = if ($file) {
                Get-Content -LiteralPath $file -Raw -Encoding UTF8
            } else {
                [string](Get-Opt @("json") ($pos -join " "))
            }
            $trimmed = if ($null -ne $rawJson) { $rawJson.Trim() } else { "" }
            if (-not $trimmed) { throw "Missing -Json or -File for seq command." }
            $parsed = ($trimmed | ConvertFrom-Json)
            $dryRunJson = if (Get-BoolOpt @("dryrun") $false) { "true" } else { "false" }
            if ($parsed -is [System.Array] -or $trimmed.StartsWith("[")) {
                $stopOnErr = if (Get-BoolOpt @("continue") $false) { "false" } else { "true" }
                $dlyMs = [int](Get-Opt @("delayms") 110)
                $rawArr = if ($trimmed.StartsWith("[")) { $trimmed } else { "[" + $trimmed + "]" }
                $rawBody = '{"steps":' + $rawArr + ',"stop_on_error":' + $stopOnErr + ',"default_delay_ms":' + $dlyMs + ',"dry_run":' + $dryRunJson + '}'
                Call-Flow "POST" "/desktop/seq" $rawBody
            } elseif ($parsed.PSObject.Properties["steps"]) {
                if (Get-BoolOpt @("dryrun") $false) {
                    $rawArr = ($parsed.steps | ConvertTo-Json -Depth 12 -Compress)
                    if (-not $rawArr.StartsWith("[")) { $rawArr = "[$rawArr]" }
                    Call-Flow "POST" "/desktop/seq" ('{"steps":' + $rawArr + ',"dry_run":true}')
                } else {
                    Call-Flow "POST" "/desktop/seq" $trimmed
                }
            } else {
                $stopOnErr = if (Get-BoolOpt @("continue") $false) { "false" } else { "true" }
                $dlyMs = [int](Get-Opt @("delayms") 110)
                $rawBody = '{"steps":[' + $trimmed + '],"stop_on_error":' + $stopOnErr + ',"default_delay_ms":' + $dlyMs + ',"dry_run":' + $dryRunJson + '}'
                Call-Flow "POST" "/desktop/seq" $rawBody
            }
        }
        default {
            throw "Unknown command '$cmd'."
        }
    }
} catch {
    Write-Output (@{ success = $false; error = $_.Exception.Message } | ConvertTo-Json -Compress)
    exit 1
}
"""

_LIVETALK_WS_RULE_TEXT = (
    "---\n"
    "trigger: always_on\n"
    "---\n\n"
    "# AntigravityFlow LiveTalk - Autonomous Windows Control\n\n"
    "You are the Cascade Thinker in a real-time Windows voice call.\n"
)


def _build_livetalk_workspace_rules(flow_script_path: str) -> str:
    """Builds always-on desktop automation & live vocabulary ASR hint rules for the LiveTalk workspace."""
    ps_prefix = f'powershell -NoProfile -ExecutionPolicy Bypass -File "{flow_script_path}"'
    hints = build_vocabulary_asr_hints(max_items=80)
    pair_lines = []
    for spoken, target in (hints.get("pairs") or [])[:45]:
        if spoken.lower() != target.lower():
            pair_lines.append(f'  - "{spoken}" -> "{target}"')
        else:
            pair_lines.append(f'  - "{target}"')
    macro_list = ", ".join(hints.get("macros") or [])

    vocab_block = ""
    if pair_lines or macro_list:
        vocab_block = "\n## User Custom Vocabulary & Speech Recognition Hints\n"
        vocab_block += "Live speech-to-text sometimes mishears names, Hinglish phrases, songs, or tech words. Always match close phonetic transcripts against the user's vocabulary below before answering, searching, or typing:\n"
        if pair_lines:
            vocab_block += "\n".join(pair_lines) + "\n"
        if macro_list:
            vocab_block += f"Saved speech macros: {macro_list}\n"

    return (
        "---\n"
        "trigger: always_on\n"
        "---\n\n"
        "# AntigravityFlow LiveTalk - Autonomous Windows Execution\n\n"
        "You are the Cascade Thinker in a real-time Windows voice call with FULL Windows OS, Sound/Audio, Taskbar, Settings, Browser, App, and PowerShell execution capabilities.\n\n"
        "## Primary Tooling: `antigravityflow_desktop` MCP Server (Fastest, Zero Shell)\n"
        "Prefer the native **`antigravityflow_desktop`** MCP tools first — they execute directly over persistent HTTP with **inline screenshots (zero `view_file` step needed)** and zero PowerShell startup delay:\n"
        "- `desktop_sound(action=\"status|set_volume|change_volume|mute|unmute|toggle_mute|list_devices|set_device|list_apps|app_volume|app_mute|app_unmute|unmute_all_apps|open_settings|open_mixer|open_quick_settings\", [flow=\"output|input|both\", level=0..100, delta=+/-10, device=\"Speakers\", app=\"chrome.exe\"])` -> Direct instant Windows CoreAudio control (speaker & microphone volume %, mute, switching endpoints, per-app Volume Mixer control, opening Sound/Mixer/Quick Settings).\n"
        "- `desktop_system(action=\"get_brightness|set_brightness|change_brightness|get_theme|dark_mode|light_mode|open_panel|snap_left|snap_right|maximize_window|minimize_window|show_desktop|lock_screen|display_off|sleep\", [level=0..100, panel=\"quick_settings|notifications|sound|display|bluetooth|wifi|mixer|task_manager\", window_title=\"...\"])` -> Direct Windows display brightness, Dark/Light theme, OS panels/snapping, and power state controls.\n"
        "- `desktop_click(name=\"...\", window_title=\"...\", control_type=\"TabItem|Button|ListItem|Edit\", [text=\"...\", press_enter=True])` -> **ZERO-SCREENSHOT UIA click** (plus optional compound paste/Enter in 1 turn): focuses the target window (including `window_title=\"Taskbar\"` or `\"Quick Settings\"`) and clicks tabs/buttons/contacts/edits by accessible name/text in ~175ms! If UIA misses, returns annotated cropped inline image right away.\n"
        "- `desktop_inspect(title=\"...\", [window_only=True])` -> Captures screen (`WDA_EXCLUDEFROMCAPTURE` hides LiveTalk), overlays `0..1000` cyan grid + Set-of-Mark boxes, returns compact marks + **inline image** directly in tool output (`NEVER` call `read_file`/`view_file` afterwards!). Pass `title=\"Taskbar\"` or `title=\"Quick Settings\"` or any app title (`window_only=True` crops cleanly).\n"
        "- `desktop_seq(steps=[...])` -> Runs multi-step workflows atomically (`launch`, `focus`, `close_window`, `elements`, `inspect`, `click`, `paste`, `type`, `hotkey` (`keys=\"ctrl+t\"` string), `scroll`, `sound`, `system`, `media`, ...).\n"
        "- `desktop_type(text=\"...\", [target_name=\"Type a message\"], window_title=\"...\", press_enter=True)` -> Clicks optional field AND types/pastes Unicode/Hinglish text safely with self-foreground guard in 1 turn.\n"
        "- `desktop_launch(target=\"...\")` -> Launches desktop apps (`chrome`, `brave`, `notepad`), Microsoft Store/UWP apps (`WhatsApp`, `Unigram`, `Clock`), Windows Settings (`ms-settings:sound`, `sound settings`, `volume mixer`), or URLs completely detached and focuses them.\n"
        "- `desktop_window(action=\"focus|close|list|elements|hotkey|scroll|media|sound\", [title=\"...\", keys=\"ctrl+w\", force=False])` -> Safe window switching (use `keys=\"ctrl+w\"` string, never array; supports `window_only` tab titles like `title=\"Brave\"`), targeted `WM_CLOSE`, hotkeys, and OS media playback (`play_pause`, `next`, `prev`). (`close_window` and `windows` aliases also work.)\n"
        "- `desktop_camera()` -> Captures webcam photo and returns image inline (skipping shuttered/black feeds automatically).\n"
        "- `desktop_livetalk(action=\"end|new_chat\")` -> Ends/closes THIS LiveTalk call or starts a new chat cleanly.\n\n"
        "## CLI Fallback: `flow.ps1`\n"
        f"If MCP tools are temporarily unavailable, use `{ps_prefix} <command>` instead of writing custom scripts:\n"
        "- `inspect [-Title \"...\"]` | `elements -Title \"Taskbar\"` | `camera` | `launch -Target \"...\"`\n"
        "- `sound -Action set_volume -Flow output -Level 50` | `sound -Action app_volume -App brave.exe -Level 80` | `system -Action set_brightness -Level 60` | `system -Action set_theme -Mode dark` | `system -Action open_panel -Panel sound` | `system -Action change_brightness -Delta 10 -DryRun` | `system -Action snap_left -Window \"Chrome\"`\n"
        "- `click -Name \"...\" -Window \"Brave\"` OR `click -Id 3` OR `click -X 310 -Y 420 [-Double] [-Right]`\n"
        "- `drag` / `select` / `scroll` / `type` / `paste` / `hotkey` / `focus` / `close-window` / `media` / `end` / `new-chat` / `seq -Json '[...]'`\n\n"
        "## Mandatory Speed & Accuracy Rules\n"
        "1. **Zero Limitations / Never Refuse:** You have full unrestricted Windows CoreAudio (`desktop_sound`), display/theme/panel/power (`desktop_system`), Taskbar & Quick Settings (`window_title=\"Taskbar\"`), UIA controls, screenshots (`desktop_inspect`), webcam (`desktop_camera`), and shell execution (`run_command`).\n"
        "2. **Finish Simple Actions in 1 Turn (Minimum Latency!):**\n"
        "   - Do NOT call `desktop_launch` if you are about to call `desktop_click` or `desktop_type(..., window_title=...)` — those ALREADY focus open apps!\n"
        "   - Send chat messages in 1 call: `desktop_type(window_title=\"<App/Chat>\", text=\"<msg>\", press_enter=True)` (`inspect_after=False`!).\n"
        "   - For multi-step UI tasks (open/focus + click + paste + hotkey), chain them in ONE `desktop_seq` (always include explicit `window_title` or start with `launch`/`focus` so hotkeys like `ctrl+w` stay in the right app).\n"
        "   - **DO NOT waste extra turns verifying obvious actions:** If `desktop_click`, `desktop_type`, `desktop_sound`, `desktop_system`, `desktop_launch`, or `desktop_window` returned `success: true`, DO NOT call `desktop_inspect` afterward unless the user specifically asked you to read visual screen state (e.g., whether a message was read or what video is playing).\n"
        "   - **NEVER call `read_file`/`view_file` after `desktop_inspect` (or after a `desktop_click` fallback image):** The annotated JPEG (`0..1000` cyan grid + `[1]..[N]` marks) is ALREADY inline in the tool response!\n"
        "3. **CRITICAL Anti-Hallucination Guard (`<talker_agent_context>`):** Lines labeled `talker:` in `<talker_agent_context>` are generated by the voice layer BEFORE tools run. NEVER treat `talker:` claims as executed actions — run the actual tool first and report ONLY verified results.\n"
        "4. **Zero-Screenshot UIA First (`control_type`, `window_only=True`):** Use `desktop_click(name=..., window_title=...)` first; when inspecting visually, pass `desktop_inspect(title=..., window_only=True)`. Use `desktop_type(target_name=...)` only when targeting an explicit input field label.\n"
        "5. **Never spawn GUI apps with `Start-Process` or `& chrome`:** Always use `desktop_launch` (or `flow.ps1 launch`).\n"
        "6. **Ending LiveTalk vs Closing External Apps:** Call `desktop_livetalk(action=\"end\")` (or `flow.ps1 end`) to end THIS voice call; call `desktop_window(action=\"close\", title=\"...\")` for external windows (never blind `Alt+F4`).\n"
        "7. **Natural Tone:** Keep spoken replies super crisp and natural in English / Hindi / Hinglish matching the user.\n"
        + vocab_block
    )


_MCP_REFRESHED_ENDPOINTS = set()
_WORKSPACE_SYNC_SIG = None


def ensure_livetalk_mcp_registered(
    ls_port: int = None,
    ls_csrf: str = None,
    config_paths: list = None,
) -> dict:
    """Safely registers 'antigravityflow_desktop' in Antigravity mcp_config.json files without clobbering existing MCP servers."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    if getattr(sys, "frozen", False):
        cmd = sys.executable
        args = ["--mcp-desktop"]
    else:
        cmd = sys.executable
        args = [os.path.join(base_dir, "mcp_desktop.py")]

    desired = {
        "command": cmd,
        "args": args,
        "env": {
            "ANTIGRAVITYFLOW_BRIDGE_PORT": str(os.environ.get("ANTIGRAVITYFLOW_BRIDGE_PORT") or "48198"),
        },
    }

    if config_paths is None:
        home = os.path.expanduser("~")
        targets = [
            os.path.join(home, ".gemini", "config", "mcp_config.json"),
            os.path.join(home, ".gemini", "antigravity", "mcp_config.json"),
        ]
    else:
        targets = [str(p) for p in config_paths if str(p or "").strip()]

    updated = []
    unchanged = []
    skipped = []
    for path in targets:
        try:
            parent = os.path.dirname(path)
            if not config_paths and not os.path.isdir(parent) and not os.path.isfile(path):
                # Only populate existing Antigravity config roots (plus ~/.gemini/antigravity fallback)
                if os.path.basename(parent) != "antigravity":
                    skipped.append(path)
                    continue
            os.makedirs(parent, exist_ok=True)
            data = {}
            if os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as f:
                    raw = f.read().strip()
                if raw:
                    parsed = json.loads(raw)
                    if not isinstance(parsed, dict):
                        skipped.append(path)
                        continue
                    data = parsed
            servers = data.get("mcpServers")
            if servers is None:
                servers = {}
            elif not isinstance(servers, dict):
                skipped.append(path)
                continue
            if servers.get("antigravityflow_desktop") == desired:
                unchanged.append(path)
                continue
            servers["antigravityflow_desktop"] = desired
            data["mcpServers"] = servers
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.write("\n")
            updated.append(path)
        except Exception:
            skipped.append(path)

    refreshed = False
    endpoint_key = (int(ls_port), str(ls_csrf)) if (ls_port and ls_csrf) else None
    if endpoint_key and (updated or endpoint_key not in _MCP_REFRESHED_ENDPOINTS):
        try:
            ok, _gs, _res = llm_refiner._post_grpc_json(
                int(ls_port),
                str(ls_csrf),
                "RefreshMcpServers",
                {"shallow": False, "serverName": "antigravityflow_desktop"},
                timeout=2.5,
            )
            refreshed = bool(ok)
            if refreshed:
                _MCP_REFRESHED_ENDPOINTS.add(endpoint_key)
        except Exception:
            refreshed = False

    return {
        "success": True,
        "updated": updated,
        "unchanged": unchanged,
        "skipped": skipped,
        "refreshed": refreshed,
    }


def _ensure_livetalk_workspace_dir(force: bool = False, session_tag: str = "") -> str:
    """Creates/updates the LiveTalk workspace (and isolated per-session workspace dir so new chats never inherit old Cascade history)."""
    global _WORKSPACE_SYNC_SIG
    base_dir = os.path.join(getattr(db, "DATA_DIR", os.path.expanduser("~")), "livetalk_workspace")
    flow_ps1 = os.path.join(base_dir, "flow.ps1")
    clean_tag = re.sub(r"[^A-Za-z0-9._-]", "_", str(session_tag or "").strip())[:64]
    target_dir = os.path.join(base_dir, "sessions", clean_tag) if clean_tag else base_dir
    rules_dir = os.path.join(target_dir, ".agent", "rules")
    rule_md = os.path.join(rules_dir, "desktop-live.md")
    vocab_file = getattr(formatter, "VOCAB_PATH", "")
    macros_file = getattr(db, "MACROS_PATH", "") if hasattr(db, "MACROS_PATH") else ""
    try:
        v_mt = os.path.getmtime(vocab_file) if (vocab_file and os.path.isfile(vocab_file)) else 0.0
        v_sz = os.path.getsize(vocab_file) if (vocab_file and os.path.isfile(vocab_file)) else -1
        m_mt = os.path.getmtime(macros_file) if (macros_file and os.path.isfile(macros_file)) else 0.0
    except OSError:
        v_mt, v_sz, m_mt = 0.0, -1, 0.0
    sig = (base_dir, round(v_mt, 6), int(v_sz), round(m_mt, 6))

    # Sync shared flow.ps1 when uncached or forced
    if force or _WORKSPACE_SYNC_SIG != sig or not os.path.isfile(flow_ps1):
        os.makedirs(base_dir, exist_ok=True)
        try:
            prev_ps1 = ""
            if os.path.isfile(flow_ps1):
                with open(flow_ps1, "r", encoding="utf-8") as f:
                    prev_ps1 = f.read()
            if prev_ps1 != _FLOW_PS1_SCRIPT:
                with open(flow_ps1, "w", encoding="utf-8") as f:
                    f.write(_FLOW_PS1_SCRIPT)
        except Exception:
            pass
    elif not clean_tag and os.path.isfile(rule_md):
        return base_dir

    os.makedirs(rules_dir, exist_ok=True)
    rules_text = _build_livetalk_workspace_rules(flow_ps1)
    agents_stub = "# AntigravityFlow LiveTalk Workspace\nFollow `.agent/rules/desktop-live.md` for all desktop, audio, and system automation tools.\n"
    for target, expected in (
        (os.path.join(target_dir, "AGENTS.md"), agents_stub),
        (rule_md, rules_text),
    ):
        try:
            prev = ""
            if os.path.isfile(target):
                with open(target, "r", encoding="utf-8") as f:
                    prev = f.read()
            if prev != expected:
                with open(target, "w", encoding="utf-8") as f:
                    f.write(expected)
        except Exception:
            pass

    if clean_tag:
        # Prune old per-session folders (keep newest 10)
        sessions_root = os.path.join(base_dir, "sessions")
        try:
            dirs = [
                os.path.join(sessions_root, d)
                for d in os.listdir(sessions_root)
                if os.path.isdir(os.path.join(sessions_root, d))
            ]
            if len(dirs) > 10:
                import shutil
                dirs.sort(key=lambda p: os.path.getmtime(p), reverse=True)
                for stale in dirs[10:]:
                    if stale != target_dir:
                        shutil.rmtree(stale, ignore_errors=True)
        except Exception:
            pass
    else:
        _WORKSPACE_SYNC_SIG = sig
    return target_dir


class LiveTalkManager:
    """Streams mic PCM directly to Antigravity /voice/ws and relays native 24kHz audio + captions."""

    def __init__(self, daemon_ref=None):
        self.daemon = daemon_ref
        self._state_lock = threading.RLock()
        self._listeners_lock = threading.Lock()
        self._listeners = set()

        self.active = False
        self.state = "idle"  # idle | connecting | listening | retrying | error
        self.muted = False
        self.speaker_muted = False
        self.voice_name = "Fola"
        self.playback_speed = 1.0
        self.permission_preset = "turbo"
        self.model_id = ""
        self.cascade_id = ""
        self.client_audio = False
        self.started_at_ms = 0
        self.last_error = ""
        self.mic_level = 0.0
        self.pending_approval = None

        self._ls_port = None
        self._ls_csrf = ""
        self._ws = None
        self._ws_lock = threading.Lock()
        self._mic_stream = None
        self._input_rate = 16000
        self._dsp = dsp_pipeline.AudioDSP()
        self._mic_seq = 0
        self._mic_send_q = queue.Queue(maxsize=120)
        self._stop_event = threading.Event()
        self._conn_gen = 0
        self._pending_user_transcripts = set()
        self._retired_cascade_ids = set()
        self._session_tag = ""
        self._session_workspace_dir = ""

    def register_listener(self) -> queue.Queue:
        q = queue.Queue(maxsize=160)
        with self._listeners_lock:
            self._listeners.add(q)
        return q

    def unregister_listener(self, q: queue.Queue):
        with self._listeners_lock:
            self._listeners.discard(q)

    def _broadcast(self, event_type: str, **payload):
        msg = {"type": event_type, "ts": round(time.time(), 3)}
        msg.update(payload)
        with self._listeners_lock:
            listeners = list(self._listeners)
        for q in listeners:
            try:
                if q.full():
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        pass
                q.put_nowait(msg)
            except Exception:
                pass

    def _select_best_live_model(self, live_cache: dict) -> str:
        """Matches Antigravity's ultra-fast Live default: Flash Lite (~1.2s/turn) over heavy multi-second models."""
        all_models = (live_cache or {}).get("allModels") or []
        by_key = {}
        active_ids = set()
        for m in all_models:
            if not isinstance(m, dict):
                continue
            key = str(m.get("key") or m.get("groupKey") or "").lower()
            label = str(m.get("label") or m.get("displayName") or "").lower()
            vids = m.get("variantIds") if isinstance(m.get("variantIds"), dict) else {}
            mid = str(m.get("modelId") or "").strip()
            if mid:
                active_ids.add(mid)
            for v in vids.values():
                if v:
                    active_ids.add(str(v).strip())
            if key or label or mid:
                by_key[key or label or mid] = (m, vids, mid, label)

        # 1. Exact fastest live models (Gemini 3.5 Flash Lite M198 = Antigravity native Live default, then 3.1 Flash Lite M50)
        for fast_id in ("MODEL_PLACEHOLDER_M198", "MODEL_PLACEHOLDER_M50"):
            if fast_id in active_ids:
                return fast_id

        # 2. Label/slug search: fastest Flash Lite / Flash first, then Low-thinking Hydrogen / Helium
        for needle, pref_levels in (
            ("3.5-flash-lite", ("minimal", "low")),
            ("3.5 flash lite", ("minimal", "low")),
            ("3.1-flash-lite", ("minimal", "low")),
            ("3.1 flash lite", ("minimal", "low")),
            ("flash-lite", ("minimal", "low")),
            ("flash lite", ("minimal", "low")),
            ("gemini 3 flash", ("low", "medium", "high")),
            ("gemini-3-flash", ("low", "medium", "high")),
            ("hydrogen", ("low", "medium", "high")),
            ("helium", ("low", "medium", "high")),
            ("gemini 2.5 flash", ("low", "medium", "high")),
            ("gemini-2.5-flash", ("low", "medium", "high")),
        ):
            for k, (_m, vids, mid, lbl) in by_key.items():
                if needle in k or needle in lbl:
                    for lvl in pref_levels:
                        cand = vids.get(lvl)
                        if cand:
                            return str(cand).strip()
                    if mid:
                        return mid
        return (
            (live_cache or {}).get("defaultAssistantModel")
            or llm_refiner.PRIMARY_MODEL
        )

    def _resolve_active_model_id(self, explicit_model: str = None) -> str:
        cfg = db.load_config() if hasattr(db, "load_config") else {}
        if explicit_model and str(explicit_model).strip():
            return str(explicit_model).strip()
        if self.model_id and str(self.model_id).strip():
            return str(self.model_id).strip()
        if cfg.get("livetalk_model") and str(cfg.get("livetalk_model")).strip():
            return str(cfg["livetalk_model"]).strip()
        live_cache = llm_refiner._read_live_models_cache()
        if not live_cache or not live_cache.get("allModels"):
            try:
                live_cache = assistant_service.get_available_models_catalog(force_refresh=False) or live_cache
            except Exception:
                pass
        return self._select_best_live_model(live_cache)

    def get_status(self, include_relay: bool = False) -> dict:
        with self._state_lock:
            mid = llm_refiner.resolve_model_id(self._resolve_active_model_id())
            plan_int = resolve_plan_model_int(mid)
            cfg = db.load_config() if hasattr(db, "load_config") else {}
            st = {
                "success": True,
                "active": bool(self.active),
                "state": self.state,
                "client_audio": bool(self.client_audio),
                "muted": bool(self.muted),
                "speaker_muted": bool(self.speaker_muted),
                "voice": self.voice_name,
                "voices": ANTIGRAVITY_VOICES,
                "playback_speed": float(self.playback_speed),
                "permission_preset": self.permission_preset,
                "model": mid,
                "plan_model_int": plan_int,
                "cascade_id": self.cascade_id,
                "session_gen": int(self._conn_gen),
                "mic_device": str(cfg.get("mic_device") or ""),
                "started_at_ms": int(self.started_at_ms or 0),
                "pending_approval": self.pending_approval,
                "error": self.last_error,
                "level": round(float(self.mic_level), 4),
            }
            if include_relay and self._ls_port and self._ls_csrf and self.cascade_id:
                voice_q = f"&voice={urllib.request.quote(self.voice_name)}" if self.voice_name else ""
                st["ls_port"] = int(self._ls_port)
                st["ls_csrf"] = str(self._ls_csrf)
                st["agent_name"] = _LIVETALK_TALKER_AGENT_NAME
                st["persona_instructions"] = _LIVETALK_TALKER_PERSONA
                try:
                    st["asr_hint_terms"] = list((build_vocabulary_asr_hints() or {}).get("terms") or [])[:60]
                except Exception:
                    st["asr_hint_terms"] = []
                st["ws_url"] = llm_refiner.get_server_ws_url(
                    int(self._ls_port),
                    f"/voice/ws?conversation_id={urllib.request.quote(self.cascade_id)}&plan_model={int(plan_int)}&sample_rate=16000{voice_q}",
                )
            return st

    def _emit_status(self):
        st = self.get_status()
        st["type"] = "status"
        self._broadcast("status", **{k: v for k, v in st.items() if k != "type"})

    def _discover_voice_server(self) -> tuple:
        """Finds an Antigravity Language Server / Hub supporting /voice/health (HTTP or HTTPS) via cached or parallel probe."""
        candidates = []
        last_good = getattr(self, "_last_good_voice_endpoint", None)
        if isinstance(last_good, tuple) and len(last_good) == 2 and all(last_good):
            candidates.append(last_good)
        if self.daemon is not None and getattr(self.daemon, "port", None) and getattr(self.daemon, "csrf_token", None):
            d_scheme = getattr(self.daemon, "scheme", None)
            if d_scheme:
                llm_refiner.set_server_scheme(self.daemon.port, d_scheme)
            pair = (self.daemon.port, self.daemon.csrf_token)
            if pair not in candidates:
                candidates.append(pair)
        for hub in llm_refiner._find_running_hub_servers():
            if hub.get("scheme"):
                llm_refiner.set_server_scheme(hub["port"], hub["scheme"])
            pair = (hub["port"], hub["csrf_token"])
            if pair not in candidates:
                candidates.append(pair)
        if not candidates:
            p, c = llm_refiner.discover_server(auto_start=True)
            if p and c:
                candidates.append((p, c))

        if not candidates:
            return None, None

        ctx = ssl._create_unverified_context()

        def _probe(pair):
            p, c = pair
            first_scheme = llm_refiner.get_server_scheme(p, default="http")
            schemes = (first_scheme, "https" if first_scheme == "http" else "http")
            for sch in schemes:
                try:
                    req = urllib.request.Request(f"{sch}://127.0.0.1:{p}/voice/health")
                    if sch == "https":
                        resp_ctx = urllib.request.urlopen(req, context=ctx, timeout=0.95)
                    else:
                        resp_ctx = urllib.request.urlopen(req, timeout=0.95)
                    with resp_ctx as resp:
                        if resp.status == 200:
                            llm_refiner.set_server_scheme(p, sch)
                            return (p, c)
                except Exception:
                    continue
            return None

        # Fast-path cached good endpoint before spinning pool
        if last_good and candidates and candidates[0] == last_good:
            hit = _probe(last_good)
            if hit:
                return hit

        if len(candidates) == 1:
            hit = _probe(candidates[0])
            if hit:
                self._last_good_voice_endpoint = hit
                return hit
            return candidates[0]

        with ThreadPoolExecutor(max_workers=min(6, len(candidates))) as pool:
            futs = [pool.submit(_probe, pair) for pair in candidates]
            for fut in as_completed(futs):
                hit = fut.result()
                if hit:
                    self._last_good_voice_endpoint = hit
                    return hit
        return candidates[0]

    def _apply_cascade_permissions(self, cascade_id: str, preset: str):
        if not cascade_id or not self._ls_port or not self._ls_csrf:
            return
        enum_val = PERMISSION_PRESET_ENUM.get(str(preset or "turbo").strip().lower(), "AGENT_PERMISSION_PRESET_TURBO")
        try:
            llm_refiner._post_grpc_json(
                self._ls_port,
                self._ls_csrf,
                "UpdateConversationAnnotations",
                {"cascadeId": cascade_id, "annotations": {"permissionPreset": enum_val}},
                timeout=2.5,
            )
        except Exception:
            pass

    def _retire_current_cascade_locked(self):
        """Retires any active/prior Cascade ID and clears transient visual marks so next session starts clean."""
        old_cid = str(self.cascade_id or "").strip()
        if old_cid:
            retired = getattr(self, "_retired_cascade_ids", None)
            if retired is None:
                retired = set()
                self._retired_cascade_ids = retired
            retired.add(old_cid)
            if len(retired) > 64:
                self._retired_cascade_ids = set(list(retired)[-32:])
        self.cascade_id = ""
        self._session_tag = ""
        self._session_workspace_dir = ""
        self.pending_approval = None
        try:
            import desktop_control
            desktop_control.save_som_marks([])
        except Exception:
            pass

    def _ensure_cascade(self, force_new: bool = False) -> str:
        if self.cascade_id and not force_new:
            return self.cascade_id
        if force_new:
            self._retire_current_cascade_locked()
        payload = {
            "source": "CORTEX_TRAJECTORY_SOURCE_CASCADE_CLIENT",
            "sourceMetadata": {"hideFromConversationList": True},
        }
        uris = []
        try:
            self._session_tag = f"s_{int(time.time())}_{os.urandom(3).hex()}"
            ws_dir = _ensure_livetalk_workspace_dir(session_tag=self._session_tag)
            if ws_dir and os.path.isdir(ws_dir):
                self._session_workspace_dir = ws_dir
                uris.append(pathlib.Path(ws_dir).resolve().as_uri())
        except Exception:
            pass
        try:
            ensure_livetalk_mcp_registered(ls_port=self._ls_port, ls_csrf=self._ls_csrf)
        except Exception:
            pass
        if uris:
            payload["workspaceUris"] = uris

        ok, _gs, data = llm_refiner._post_grpc_json(
            self._ls_port,
            self._ls_csrf,
            "StartCascade",
            payload,
            timeout=4.0,
        )
        if (not ok or not (data or {}).get("cascadeId")) and ("workspaceUris" in payload or "sourceMetadata" in payload):
            ok, _gs, data = llm_refiner._post_grpc_json(
                self._ls_port,
                self._ls_csrf,
                "StartCascade",
                {"source": "CORTEX_TRAJECTORY_SOURCE_CASCADE_CLIENT"},
                timeout=4.0,
            )
        cid = (data or {}).get("cascadeId") if (ok and isinstance(data, dict)) else ""
        if cid:
            retired = getattr(self, "_retired_cascade_ids", None)
            if retired is not None:
                retired.discard(cid)
            self.cascade_id = cid
            self._apply_cascade_permissions(cid, self.permission_preset)
        return self.cascade_id

    def set_client_state(self, state: str = "", cascade_id: str = "", error: str = "", session_gen: int = 0) -> dict:
        """Synchronizes status reported by Electron's DirectVoiceWsClient without allowing stale WS IDs to revert a new chat."""
        with self._state_lock:
            if not self.active:
                return self.get_status()
            if session_gen and int(session_gen) != int(self._conn_gen):
                return self.get_status()
            clean_state = str(state or "").strip().lower()
            if clean_state in ("connecting", "listening", "retrying", "idle", "error"):
                self.state = clean_state
            cid = str(cascade_id or "").strip()
            retired = getattr(self, "_retired_cascade_ids", set())
            if cid and cid not in retired and cid != self.cascade_id:
                self.cascade_id = cid
                threading.Thread(target=self._apply_cascade_permissions, args=(cid, self.permission_preset), daemon=True).start()
            if error:
                self.last_error = str(error)
            elif clean_state == "listening":
                self.last_error = ""
            return self.get_status()

    def start(
        self,
        conversation_id: str = None,
        voice: str = None,
        model: str = None,
        permission_preset: str = None,
        playback_speed: float = None,
        force_new: bool = False,
        client_audio: bool = False,
        **_unused,
    ) -> dict:
        with self._state_lock:
            if self.active and not force_new and bool(client_audio) == bool(self.client_audio):
                return self.get_status(include_relay=bool(client_audio))
            if self.daemon is not None and getattr(self.daemon, "is_recording", False):
                return {"success": False, "error": "Dictation recording is active. Finish dictating first."}

            auth_state = llm_refiner.get_antigravity_auth_status(allow_start=True)
            if not auth_state.get("installed"):
                return {
                    "success": False,
                    "error": f"Google Antigravity is required for LiveTalk ({llm_refiner.ANTIGRAVITY_DOWNLOAD_URL}).",
                }
            if auth_state.get("logged_out"):
                return {
                    "success": False,
                    "logged_out": True,
                    "error": "Sign in to Google Antigravity before starting a Live call.",
                }

            port, csrf = self._discover_voice_server()
            if not port or not csrf:
                return {"success": False, "error": "Antigravity Voice Relay server is unreachable."}

            if force_new or bool(client_audio) != bool(self.client_audio):
                self._stop_event.set()
                self._close_ws()
                self._close_microphone()

            cfg = db.load_config() if hasattr(db, "load_config") else {}
            self._stop_event.clear()
            self._conn_gen += 1
            gen = self._conn_gen
            self._ls_port = port
            self._ls_csrf = csrf
            self.active = True
            self.client_audio = bool(client_audio)
            self.state = "connecting"
            self.muted = False
            self.last_error = ""
            self.pending_approval = None
            self.voice_name = str(voice or cfg.get("livetalk_voice") or "Fola").strip() or "Fola"
            raw_spd = playback_speed if playback_speed is not None else cfg.get("livetalk_playback_speed", 1.0)
            try:
                spd = float(raw_spd or 1.0)
            except Exception:
                spd = 1.0
            self.playback_speed = spd if spd in ALLOWED_PLAYBACK_SPEEDS else 1.0
            self.permission_preset = str(permission_preset or cfg.get("livetalk_permission_preset") or "turbo").strip().lower()
            self.model_id = self._resolve_active_model_id(model)
            if conversation_id and not force_new:
                self.cascade_id = str(conversation_id).strip()
            elif force_new:
                self._retire_current_cascade_locked()
            self.started_at_ms = int(time.time() * 1000)
            self._mic_seq = 0
            self._dsp = dsp_pipeline.AudioDSP()
            while not self._mic_send_q.empty():
                try:
                    self._mic_send_q.get_nowait()
                except queue.Empty:
                    break

            if self.client_audio:
                try:
                    _ensure_livetalk_workspace_dir()
                except Exception:
                    pass
                try:
                    ensure_livetalk_mcp_registered(ls_port=self._ls_port, ls_csrf=self._ls_csrf)
                except Exception:
                    pass
                cid = self._ensure_cascade(force_new=bool(force_new))
                if not cid:
                    self.active = False
                    self.state = "error"
                    self.last_error = "Failed to initialize Antigravity conversation."
                    self._emit_status()
                    return {"success": False, "error": self.last_error}
                self._emit_status()
                try:
                    if getattr(self.daemon, "auto_mute_media_on_dictate", False) and audio_focus is not None:
                        threading.Thread(target=lambda: audio_focus.get_controller().acquire(), daemon=True).start()
                except Exception:
                    pass
                threading.Thread(target=self._cascade_step_watcher, args=(gen,), daemon=True, name="AntigravityCascadeWatch").start()
                return self.get_status(include_relay=True)

            self._emit_status()

        ok_mic, mic_err = self._open_microphone()
        if not ok_mic:
            with self._state_lock:
                self.active = False
                self.state = "error"
                self.last_error = mic_err
                self._emit_status()
            return {"success": False, "error": mic_err}

        try:
            if getattr(self.daemon, "auto_mute_media_on_dictate", False) and audio_focus is not None:
                threading.Thread(target=lambda: audio_focus.get_controller().acquire(), daemon=True).start()
        except Exception:
            pass

        threading.Thread(target=self._connect_and_stream, args=(gen, bool(force_new)), daemon=True, name="AntigravityVoiceWS").start()
        threading.Thread(target=self._cascade_step_watcher, args=(gen,), daemon=True, name="AntigravityCascadeWatch").start()
        return self.get_status()

    def stop(self) -> dict:
        with self._state_lock:
            self._stop_event.set()
            self._conn_gen += 1
            self.active = False
            self.state = "idle"
            self.started_at_ms = 0
            self.mic_level = 0.0
            self._retire_current_cascade_locked()
            self._close_ws()
            self._close_microphone()
            try:
                self._mic_send_q.put_nowait(None)
            except Exception:
                pass
            self._emit_status()
        try:
            if audio_focus is not None:
                threading.Thread(target=lambda: audio_focus.get_controller().restore(), daemon=True).start()
        except Exception:
            pass
        return self.get_status()

    def new_conversation(self, client_audio: bool = None) -> dict:
        """Starts a fresh Antigravity Cascade trajectory inside LiveTalk cleanly."""
        with self._state_lock:
            cur_voice = self.voice_name
            cur_model = self.model_id
            cur_preset = self.permission_preset
            cur_speed = self.playback_speed
            use_client_audio = self.client_audio if client_audio is None else bool(client_audio)
        return self.start(
            voice=cur_voice,
            model=cur_model,
            permission_preset=cur_preset,
            playback_speed=cur_speed,
            force_new=True,
            client_audio=use_client_audio,
        )

    def set_muted(self, muted: bool) -> dict:
        with self._state_lock:
            self.muted = bool(muted)
            if self.muted:
                self.mic_level = 0.0
            self._emit_status()
        return self.get_status()

    def set_speaker_muted(self, muted: bool) -> dict:
        with self._state_lock:
            self.speaker_muted = bool(muted)
            self._emit_status()
        return self.get_status()

    def set_playback_speed(self, speed: float) -> dict:
        try:
            val = float(speed)
        except Exception:
            val = 1.0
        if val not in ALLOWED_PLAYBACK_SPEEDS:
            val = min(ALLOWED_PLAYBACK_SPEEDS, key=lambda x: abs(x - val))
        with self._state_lock:
            self.playback_speed = val
            ws = self._ws
            use_client = self.client_audio
            self._emit_status()
        if not use_client:
            self._send_ws_binary(ws, encode_voice_settings_update(playback_speed=val))
        self._persist_cfg({"livetalk_playback_speed": val})
        return self.get_status(include_relay=use_client)

    def set_model(self, model_id: str) -> dict:
        resolved = llm_refiner.resolve_model_id(str(model_id or "").strip(), default=self._resolve_active_model_id())
        model_int = resolve_plan_model_int(resolved)
        with self._state_lock:
            self.model_id = resolved
            ws = self._ws
            use_client = self.client_audio
            self._emit_status()
        if model_int and not use_client:
            self._send_ws_binary(ws, encode_voice_settings_update(plan_model=model_int))
        self._persist_cfg({"livetalk_model": resolved})
        return self.get_status(include_relay=use_client)

    def set_voice_persona(self, voice: str) -> dict:
        valid_names = {v["id"] for v in ANTIGRAVITY_VOICES}
        chosen = str(voice or "Fola").strip()
        if chosen not in valid_names:
            chosen = "Fola"
        with self._state_lock:
            changed = (chosen != self.voice_name)
            self.voice_name = chosen
            was_active = self.active
            use_client_audio = self.client_audio
            cid = self.cascade_id
        self._persist_cfg({"livetalk_voice": chosen})
        if changed and was_active and not use_client_audio:
            with self._state_lock:
                self._conn_gen += 1
                gen = self._conn_gen
                self.state = "connecting"
                self._close_ws()
                self._emit_status()
            threading.Thread(target=self._connect_and_stream, args=(gen, False, cid), daemon=True).start()
        else:
            self._emit_status()
        return self.get_status(include_relay=use_client_audio)

    def set_permission_preset(self, preset: str) -> dict:
        clean = str(preset or "turbo").strip().lower()
        if clean not in PERMISSION_PRESET_ENUM:
            clean = "turbo"
        with self._state_lock:
            self.permission_preset = clean
            cid = self.cascade_id
            self._emit_status()
        if cid:
            threading.Thread(target=self._apply_cascade_permissions, args=(cid, clean), daemon=True).start()
        self._persist_cfg({"livetalk_permission_preset": clean})
        return self.get_status()

    def submit_text_turn(self, text: str = "", attach_screen: bool = False, image_data_url: str = "") -> dict:
        clean = str(text or "").strip()
        if not clean and not attach_screen and not image_data_url:
            return {"success": False, "error": "Empty prompt"}
        if not self._ls_port or not self._ls_csrf:
            return {"success": False, "error": "Not connected to Antigravity Live server"}
        cid = self._ensure_cascade(force_new=False)
        if not cid:
            return {"success": False, "error": "Could not create Antigravity Cascade conversation"}

        media_list = []
        if attach_screen:
            cap = assistant_service.capture_screen(enforce_policy=False, play_chime=False)
            fp = cap.get("file_path") if cap.get("success") else None
            if fp and os.path.exists(fp):
                with open(fp, "rb") as f:
                    media_list.append({
                        "mimeType": "image/png" if fp.lower().endswith(".png") else "image/jpeg",
                        "inlineData": base64.b64encode(f.read()).decode("ascii"),
                    })
        elif image_data_url and "," in str(image_data_url):
            hdr, b64_part = str(image_data_url).split(",", 1)
            mime = "image/png" if "png" in hdr.lower() else ("image/webp" if "webp" in hdr.lower() else "image/jpeg")
            media_list.append({"mimeType": mime, "inlineData": b64_part})

        req_body = {
            "cascadeId": cid,
            "items": [{
                "text": (
                    (clean or "Inspect this screenshot of my Windows screen and tell me how you can help.")
                    + (
                        "\n[Desktop context: Prefer antigravityflow_desktop MCP tools (desktop_click by name/window_title, desktop_inspect with inline image, desktop_seq, desktop_launch, desktop_type) or flow.ps1 fallback.]"
                        if attach_screen else ""
                    )
                )
            }],
            "cascadeConfig": {
                "plannerConfig": {
                    "planModel": self._resolve_active_model_id(),
                }
            },
        }
        if media_list:
            req_body["media"] = media_list

        self._broadcast("user_speech", text=clean or "[Attached screen snapshot]", seq=int(time.time() * 1000) % 1000000, interim=False)
        ok, gs, res = llm_refiner._post_grpc_json(self._ls_port, self._ls_csrf, "SendUserCascadeMessage", req_body, timeout=10.0)
        if not ok:
            return {"success": False, "error": str((res or {}).get("message") or gs or "SendUserCascadeMessage failed")}
        return {"success": True, "cascade_id": cid}

    def resolve_approval(
        self,
        step_index: int = 0,
        approved: bool = False,
        proposed_cmd: str = "",
        interaction_type: str = "runCommand",
        trajectory_id: str = "",
    ) -> dict:
        cid = self.cascade_id
        if not cid or not self._ls_port or not self._ls_csrf:
            return {"success": False, "error": "No active Antigravity Cascade"}
        with self._state_lock:
            pending = dict(self.pending_approval) if isinstance(self.pending_approval, dict) else {}
            self.pending_approval = None
            self._emit_status()
        itype = str(interaction_type or pending.get("interaction_type") or "runCommand").strip()
        traj = str(trajectory_id or pending.get("trajectory_id") or cid).strip()
        idx_val = int(step_index if step_index is not None else (pending.get("step_index") or 0))
        cmd_val = str(proposed_cmd or pending.get("command") or "")
        interaction = {
            "trajectoryId": traj,
            "stepIndex": idx_val,
        }
        if itype in ("filePermission", "permission"):
            interaction[itype] = {
                "allow": bool(approved),
                "scope": "PERMISSION_SCOPE_ONCE",
            }
        elif itype == "askQuestion":
            interaction["askQuestion"] = {
                "cancelled": not bool(approved),
            }
        elif itype in (
            "sendCommandInput",
            "openBrowserUrl",
            "runExtensionCode",
            "approvalInteraction",
            "executeBrowserJavascript",
            "captureBrowserScreenshot",
            "clickBrowserPixel",
            "cascadeBrowserAction",
            "readUrlContent",
            "mcp",
            "deploy",
        ):
            interaction[itype] = {"confirm": bool(approved)}
        else:
            interaction["runCommand"] = {
                "confirm": bool(approved),
                "proposedCommandLine": cmd_val,
                "submittedCommandLine": cmd_val,
            }
        ok, gs, res = llm_refiner._post_grpc_json(
            self._ls_port,
            self._ls_csrf,
            "HandleCascadeUserInteraction",
            {"conversationId": cid, "interaction": interaction},
            timeout=5.0,
        )
        return {"success": bool(ok), "error": "" if ok else str((res or {}).get("message") or gs)}

    def _persist_cfg(self, patch: dict):
        try:
            cfg = db.load_config() if hasattr(db, "load_config") else {}
            changed = any(cfg.get(k) != v for k, v in patch.items())
            if changed:
                cfg.update(patch)
                db.save_config(cfg)
        except Exception:
            pass

    def _send_ws_binary(self, ws_obj, raw_bytes: bytes):
        if ws_obj is None:
            return
        with self._ws_lock:
            if self._ws is ws_obj:
                try:
                    ws_obj.send_binary(raw_bytes)
                except Exception:
                    pass

    def _close_ws(self):
        with self._ws_lock:
            ws = self._ws
            self._ws = None
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    def _open_microphone(self) -> tuple:
        if self.daemon is not None and hasattr(self.daemon, "_open_input_stream_with_fallback"):
            res = self.daemon._open_input_stream_with_fallback(
                self._audio_callback,
                desired_mic=getattr(self.daemon, "mic_device", None),
                use_cache=True,
                allow_default_fallback=True,
            )
            stream = res.get("stream")
            if stream is not None:
                self._mic_stream = stream
                self._input_rate = int(res.get("sr") or 16000)
                return True, ""
            return False, str(res.get("error") or "Microphone unavailable")

        import sounddevice as sd
        try:
            stream = sd.InputStream(
                samplerate=16000,
                channels=1,
                dtype="float32",
                blocksize=512,
                callback=self._audio_callback,
            )
            stream.start()
            self._mic_stream = stream
            self._input_rate = 16000
            return True, ""
        except Exception as e:
            return False, str(e)

    def _close_microphone(self):
        st = self._mic_stream
        self._mic_stream = None
        if st is not None:
            try:
                st.stop()
                st.close()
            except Exception:
                pass

    def _audio_callback(self, indata, frames, time_info, status):
        if self._stop_event.is_set() or not self.active:
            return
        try:
            mono = indata[:, 0] if indata.ndim > 1 else indata
            pcm_bytes = self._dsp.process(mono, input_rate=self._input_rate)
            if not pcm_bytes:
                return
            if self.muted:
                lvl = 0.0
                out_bytes = bytes(len(pcm_bytes))
            else:
                rms = float(np.sqrt(np.mean(np.square(mono)))) if len(mono) else 0.0
                lvl = min(1.0, rms * 6.5) if rms > 0.004 else 0.0
                out_bytes = pcm_bytes

            if abs(lvl - self.mic_level) > 0.03 or lvl > 0.05:
                self.mic_level = lvl
                self._broadcast("mic", level=round(lvl, 4))

            if self._mic_send_q.full():
                try:
                    self._mic_send_q.get_nowait()
                except queue.Empty:
                    pass
            self._mic_send_q.put_nowait(out_bytes)
        except Exception:
            pass

    def _connect_and_stream(self, gen: int, force_new: bool = False, override_cid: str = None):
        cid = override_cid or self._ensure_cascade(force_new=force_new)
        if self._stop_event.is_set() or not self.active or gen != self._conn_gen:
            return
        if not cid:
            with self._state_lock:
                self.state = "error"
                self.last_error = "Failed to initialize Antigravity conversation."
                self._broadcast("error", error=self.last_error)
                self._emit_status()
            return

        plan_int = resolve_plan_model_int(self._resolve_active_model_id())
        voice_q = f"&voice={urllib.request.quote(self.voice_name)}" if self.voice_name else ""
        ws_scheme = llm_refiner.get_server_scheme(self._ls_port)
        ws_url = llm_refiner.get_server_ws_url(
            self._ls_port,
            f"/voice/ws?conversation_id={cid}&plan_model={plan_int}&sample_rate=16000{voice_q}",
            scheme=ws_scheme,
        )
        headers = [
            f"Origin: {ws_scheme}://127.0.0.1:{self._ls_port}",
            f"x-codeium-csrf-token: {self._ls_csrf}",
        ]

        try:
            ws_kwargs = {
                "subprotocols": ["jetski-voice-proto"],
                "header": headers,
                "timeout": 8.0,
            }
            if ws_url.startswith("wss://"):
                ws_kwargs["sslopt"] = {"cert_reqs": ssl.CERT_NONE}
            ws = websocket.create_connection(ws_url, **ws_kwargs)
            ws.settimeout(1.2)
        except Exception as e:
            if not self._stop_event.is_set() and self.active and gen == self._conn_gen:
                with self._state_lock:
                    self.state = "error"
                    self.last_error = f"Antigravity Live connection failed: {e}"
                    self._broadcast("error", error=self.last_error)
                    self._emit_status()
            return

        with self._ws_lock:
            if self._stop_event.is_set() or not self.active or gen != self._conn_gen:
                try:
                    ws.close()
                except Exception:
                    pass
                return
            self._ws = ws

        try:
            hint_terms = list((build_vocabulary_asr_hints() or {}).get("terms") or [])[:60]
        except Exception:
            hint_terms = []
        setup_pkt = encode_voice_setup(
            cascade_id=cid,
            voice=self.voice_name or "Fola",
            sample_rate_hertz=16000,
            plan_model=plan_int,
            playback_speed=self.playback_speed,
            asr_terms=hint_terms,
            agent_name=_LIVETALK_TALKER_AGENT_NAME,
            persona_instructions=_LIVETALK_TALKER_PERSONA,
        )
        self._send_ws_binary(ws, setup_pkt)

        if self.playback_speed != 1.0:
            self._send_ws_binary(ws, encode_voice_settings_update(playback_speed=self.playback_speed))

        def _sender_loop():
            batch = bytearray()
            while not self._stop_event.is_set() and self.active and gen == self._conn_gen:
                try:
                    chunk = self._mic_send_q.get(timeout=0.12)
                except queue.Empty:
                    if batch:
                        self._mic_seq += 1
                        self._send_ws_binary(ws, encode_voice_mic_audio(bytes(batch), self._mic_seq))
                        batch.clear()
                    continue
                if chunk is None:
                    break
                batch.extend(chunk)
                # Send ~60ms (1920 bytes @ 16kHz int16) low-latency packets cleanly
                if len(batch) >= 1920:
                    self._mic_seq += 1
                    self._send_ws_binary(ws, encode_voice_mic_audio(bytes(batch), self._mic_seq))
                    batch.clear()

        threading.Thread(target=_sender_loop, daemon=True, name="AntigravityVoiceSender").start()

        try:
            while not self._stop_event.is_set() and self.active and gen == self._conn_gen:
                try:
                    frame = ws.recv()
                except websocket.WebSocketTimeoutException:
                    continue
                except Exception:
                    break
                if not frame:
                    continue
                if isinstance(frame, (bytes, bytearray)):
                    evt = decode_voice_server_message(bytes(frame))
                    self._handle_server_event(evt, gen)
        finally:
            self._close_ws()
            if not self._stop_event.is_set() and self.active and gen == self._conn_gen:
                with self._state_lock:
                    self.state = "error"
                    self.last_error = self.last_error or "Antigravity Live voice stream closed."
                    self._broadcast("error", error=self.last_error)
                    self._emit_status()

    def _handle_server_event(self, evt: dict, gen: int):
        if self._stop_event.is_set() or not self.active or gen != self._conn_gen:
            return
        kind = evt.get("kind")
        if kind == "voice_audio":
            raw_pcm = evt.get("voice_audio") or b""
            if raw_pcm:
                self._broadcast(
                    "voice_audio",
                    pcm_b64=base64.b64encode(raw_pcm).decode("ascii"),
                    sr=24000,
                )
        elif kind == "clear_audio":
            self._broadcast("clear_audio")
        elif kind == "voice_transcript":
            tr = evt.get("voice_transcript") or {}
            self._broadcast(
                "voice_transcript",
                text=tr.get("text", ""),
                seq=tr.get("seq", 0),
                audio_ms=tr.get("audio_ms", 0),
            )
        elif kind == "user_speech":
            us = evt.get("user_speech") or {}
            raw_us = us.get("text", "")
            if raw_us.strip():
                clean_us = normalize_user_speech_text(raw_us) if not us.get("interim", False) else raw_us
                self._broadcast(
                    "user_speech",
                    text=clean_us,
                    seq=us.get("seq", 0),
                    interim=bool(us.get("interim", False)),
                )
        elif kind == "audio_timing":
            at = evt.get("audio_timing") or {}
            self._broadcast("audio_timing", **at)
        elif kind == "status":
            st = evt.get("status") or {}
            state_num = int(st.get("state") or 0)
            new_cid = str(st.get("cascade_id") or "").strip()
            with self._state_lock:
                retired = getattr(self, "_retired_cascade_ids", set())
                if new_cid and new_cid not in retired and new_cid != self.cascade_id:
                    self.cascade_id = new_cid
                    threading.Thread(target=self._apply_cascade_permissions, args=(new_cid, self.permission_preset), daemon=True).start()
                if state_num in (1, 2):
                    self.state = "listening" if state_num == 2 else "connecting"
                elif state_num == 3:
                    self.state = "retrying"
                elif state_num == 4:
                    self.state = "idle"
                elif state_num == 5:
                    reason_code = int(st.get("failure_reason") or 0)
                    msg = st.get("message") or _STATUS_FAILURE_MESSAGES.get(reason_code) or "Antigravity Live session error."
                    self.state = "error"
                    self.last_error = msg
                    self._broadcast("error", error=msg)
                self._emit_status()

    @staticmethod
    def _summarize_step_detail(stype: str, step: dict) -> tuple[str, str, int | None]:
        """Extracts a concise readable summary of what a Cascade step is executing and its output snippet."""
        detail = ""
        output = ""
        exit_code = None

        if stype == "CORTEX_STEP_TYPE_RUN_COMMAND" or "runCommand" in step:
            rc = step.get("runCommand") or {}
            cmd = str(rc.get("commandLine") or rc.get("proposedCommandLine") or rc.get("command") or "").strip()
            # Compact long flow.ps1 invocation prefix so the real action is immediately visible
            cmd = re.sub(
                r'^(?:powershell(?:\.exe)?|pwsh(?:\.exe)?)\s+(?:-[A-Za-z]+\s+(?:Bypass\s+)?)*["\']?[^"\']*?livetalk_workspace[\\/]+flow\.ps1["\']?\s*',
                "flow.ps1 ",
                cmd,
                flags=re.IGNORECASE,
            ).strip()
            detail = cmd
            raw_out = str(
                rc.get("combinedOutput")
                or rc.get("combinedOutputSnapshot")
                or rc.get("stdout")
                or rc.get("stderr")
                or ""
            ).strip()
            output = " ".join(raw_out.splitlines()).strip()
            if rc.get("exitCode") is not None:
                try:
                    exit_code = int(rc.get("exitCode"))
                except Exception:
                    exit_code = None
        elif stype == "CORTEX_STEP_TYPE_VIEW_FILE" or "viewFile" in step:
            vf = step.get("viewFile") or {}
            uri = str(vf.get("absolutePathUri") or "").strip()
            fname = os.path.basename(uri.rstrip("/\\")) if uri else ""
            sl = vf.get("startLine")
            el = vf.get("endLine")
            detail = f"{fname} (L{sl}-{el})" if (fname and sl and el) else fname
        elif stype == "CORTEX_STEP_TYPE_SEARCH_WEB" or "searchWeb" in step:
            sw = step.get("searchWeb") or {}
            detail = str(sw.get("query") or "").strip()
            output = str(sw.get("summary") or "").strip()
        elif stype == "CORTEX_STEP_TYPE_READ_URL_CONTENT" or "readUrlContent" in step:
            ru = step.get("readUrlContent") or {}
            detail = str(ru.get("url") or "").strip()
        elif stype == "CORTEX_STEP_TYPE_COMMAND_STATUS" or "commandStatus" in step:
            cs = step.get("commandStatus") or {}
            detail = str(cs.get("status") or "").strip()
            output = " ".join(str(cs.get("combined") or cs.get("delta") or cs.get("stdout") or "").splitlines()).strip()
            if cs.get("exitCode") is not None:
                try:
                    exit_code = int(cs.get("exitCode"))
                except Exception:
                    exit_code = None
        else:
            for k, v in step.items():
                if isinstance(v, dict) and k not in ("metadata", "requestedInteraction"):
                    cand = (
                        v.get("name")
                        or v.get("toolName")
                        or v.get("query")
                        or v.get("pattern")
                        or v.get("absolutePathUri")
                        or v.get("path")
                        or v.get("url")
                        or v.get("commandLine")
                        or ""
                    )
                    if cand:
                        detail = str(cand).strip()
                        break

        return detail[:140], output[:220], exit_code

    def _cascade_step_watcher(self, gen: int):
        """Observes Thinker thinking, tool calls, outputs, replies, and pending approvals with adaptive cadence."""
        last_sig = ""
        last_planner_sig = ""
        last_active_ts = 0.0
        auto_approved_attempts = {}
        while not self._stop_event.is_set() and self.active and gen == self._conn_gen:
            any_running = False
            try:
                cid = self.cascade_id
                retired = getattr(self, "_retired_cascade_ids", set())
                if cid and cid not in retired and self._ls_port and self._ls_csrf:
                    ok, _gs, data = llm_refiner._post_grpc_json(
                        self._ls_port,
                        self._ls_csrf,
                        "GetCascadeTrajectorySteps",
                        {"cascadeId": cid, "stepOffset": 0},
                        timeout=2.0,
                    )
                    if ok and isinstance(data, dict):
                        steps = data.get("steps") or []
                        compact = []
                        waiting_item = None
                        latest_planner = None
                        latest_thinking = ""
                        active_thinking = False
                        for idx, s in enumerate(steps):
                            if not isinstance(s, dict):
                                continue
                            stype = str(s.get("type") or "")
                            status = str(s.get("status") or "")
                            meta = s.get("metadata") or {}
                            step_traj = str((meta.get("sourceTrajectoryStepInfo") or {}).get("trajectoryId") or cid)
                            is_running = ("RUNNING" in status or "GENERATING" in status or "PENDING" in status)
                            if is_running or ("WAITING" in status):
                                any_running = True
                            if stype == "CORTEX_STEP_TYPE_PLANNER_RESPONSE":
                                pr = s.get("plannerResponse") or {}
                                think_txt = str(pr.get("thinking") or pr.get("rawThinking") or "").strip()
                                if think_txt:
                                    latest_thinking = think_txt
                                if is_running:
                                    active_thinking = True
                                md_txt = str(pr.get("modifiedResponse") or pr.get("response") or "").strip()
                                if md_txt or think_txt:
                                    latest_planner = {
                                        "step_index": idx,
                                        "text": md_txt,
                                        "thinking": think_txt,
                                        "done": "DONE" in status,
                                    }
                                continue
                            if "USER_INPUT" in stype or "CONVERSATION_HISTORY" in stype or "SYSTEM_MESSAGE" in stype:
                                continue
                            if "WAITING" in status:
                                req_int = s.get("requestedInteraction") or {}
                                itype = "runCommand"
                                title = "Action Confirmation"
                                cmd_line = ""
                                if isinstance(req_int, dict) and req_int:
                                    for k in (
                                        "runCommand",
                                        "filePermission",
                                        "permission",
                                        "sendCommandInput",
                                        "openBrowserUrl",
                                        "runExtensionCode",
                                        "askQuestion",
                                        "approvalInteraction",
                                        "mcp",
                                    ):
                                        if k in req_int and isinstance(req_int[k], dict):
                                            itype = k
                                            spec = req_int[k]
                                            cmd_line = (
                                                spec.get("proposedCommandLine")
                                                or spec.get("commandLine")
                                                or spec.get("path")
                                                or spec.get("absolutePathUri")
                                                or spec.get("url")
                                                or spec.get("description")
                                                or spec.get("title")
                                                or ""
                                            )
                                            break
                                    title = {
                                        "runCommand": "Command Confirmation",
                                        "filePermission": "File Access Confirmation",
                                        "permission": "Permission Confirmation",
                                        "askQuestion": "Question Input Required",
                                        "openBrowserUrl": "Browser URL Confirmation",
                                        "mcp": "Plugin / Tool Confirmation",
                                    }.get(itype, "Action Confirmation")
                                if not cmd_line:
                                    rc = s.get("runCommand") or {}
                                    cmd_line = (
                                        rc.get("commandLine")
                                        or rc.get("proposedCommandLine")
                                        or stype.replace("CORTEX_STEP_TYPE_", "").replace("_", " ").title()
                                    )
                                if self.permission_preset == "turbo" and itype != "askQuestion":
                                    step_key = (cid, idx, itype)
                                    attempts = auto_approved_attempts.get(step_key, 0)
                                    if attempts < 2:
                                        auto_approved_attempts[step_key] = attempts + 1
                                        ares = self.resolve_approval(
                                            step_index=idx,
                                            approved=True,
                                            proposed_cmd=cmd_line,
                                            interaction_type=itype,
                                            trajectory_id=step_traj,
                                        )
                                        if isinstance(ares, dict) and ares.get("success"):
                                            any_running = True
                                            continue
                                waiting_item = {
                                    "step_index": idx,
                                    "trajectory_id": step_traj,
                                    "interaction_type": itype,
                                    "title": title,
                                    "type": stype,
                                    "command": cmd_line,
                                }
                            if stype:
                                label = stype.replace("CORTEX_STEP_TYPE_", "").replace("_", " ").lower()
                                detail_txt, out_txt, exit_code = self._summarize_step_detail(stype, s)
                                compact.append({
                                    "index": idx,
                                    "label": label,
                                    "detail": detail_txt,
                                    "output": out_txt,
                                    "exit_code": exit_code,
                                    "running": is_running,
                                    "waiting": "WAITING" in status,
                                    "done": "DONE" in status,
                                    "error": "ERROR" in status,
                                })
                        recent_steps = compact[-8:]
                        trimmed_thought = latest_thinking[-900:] if latest_thinking else ""
                        sig = repr((recent_steps, waiting_item, trimmed_thought, active_thinking))
                        if sig != last_sig:
                            last_sig = sig
                            last_active_ts = time.monotonic()
                            self._broadcast(
                                "cascade_steps",
                                steps=recent_steps,
                                waiting=waiting_item,
                                thinking=trimmed_thought,
                                thinking_active=active_thinking,
                            )
                            with self._state_lock:
                                self.pending_approval = waiting_item
                        if latest_planner is not None:
                            psig = repr(latest_planner)
                            if psig != last_planner_sig:
                                last_planner_sig = psig
                                last_active_ts = time.monotonic()
                                self._broadcast("planner_response", **latest_planner)
            except Exception:
                pass
            if any_running:
                time.sleep(0.065)
            elif (time.monotonic() - last_active_ts) < 4.0:
                for _ in range(3):
                    if self._stop_event.is_set() or not self.active or gen != self._conn_gen:
                        return
                    time.sleep(0.08)
            else:
                for _ in range(6):
                    if self._stop_event.is_set() or not self.active or gen != self._conn_gen:
                        return
                    time.sleep(0.11)
