"""Extract clean RPC & HTTP/WebSocket catalog from Google Antigravity language_server.exe and write docs/API_CATALOG.md."""
from __future__ import annotations

import collections
import datetime
import json
import os
import re
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
OUT_FILE = os.path.join(ROOT_DIR, "docs", "API_CATALOG.md")

TYPE_NAMES = {
    1: "double",
    2: "float",
    3: "int64",
    4: "uint64",
    5: "int32",
    6: "fixed64",
    7: "fixed32",
    8: "bool",
    9: "string",
    10: "group",
    11: "message",
    12: "bytes",
    13: "uint32",
    14: "enum",
    15: "sfixed32",
    16: "sfixed64",
    17: "sint32",
    18: "sint64",
}
LABEL_NAMES = {1: "optional", 2: "required", 3: "repeated"}


def _find_ls_binary() -> str:
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        os.path.join(local_app, "Programs", "antigravity", "resources", "bin", "language_server.exe"),
        os.path.join(local_app, "Programs", "Antigravity", "resources", "bin", "language_server.exe"),
        os.path.join(local_app, "Programs", "Antigravity IDE", "resources", "app", "extensions", "agy", "bin", "language_server_windows_x64.exe"),
        os.path.join(local_app, "Programs", "Antigravity", "resources", "app", "extensions", "antigravity", "bin", "language_server_windows_x64.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return ""


def _read_varint(buf: bytes, pos: int) -> tuple[int | None, int]:
    val = 0
    shift = 0
    n = len(buf)
    while pos < n and shift < 64:
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, pos
        shift += 7
    return None, pos


def _parse_proto_fields(buf: bytes, *, stop_on_dup_field1: bool = False) -> dict[int, list]:
    fields: dict[int, list] = collections.defaultdict(list)
    pos = 0
    n = len(buf)
    while pos < n:
        tag, p2 = _read_varint(buf, pos)
        if tag is None:
            break
        fn = tag >> 3
        wt = tag & 7
        if fn == 0 or fn > 64:
            break
        if stop_on_dup_field1 and fn == 1 and 1 in fields:
            break
        if wt == 0:
            v, p3 = _read_varint(buf, p2)
            if v is None:
                break
            fields[fn].append(v)
            pos = p3
        elif wt == 1:
            if p2 + 8 > n:
                break
            fields[fn].append(buf[p2:p2 + 8])
            pos = p2 + 8
        elif wt == 2:
            ln, p3 = _read_varint(buf, p2)
            if ln is None or ln < 0 or p3 + ln > n:
                break
            fields[fn].append(buf[p3:p3 + ln])
            pos = p3 + ln
        elif wt == 5:
            if p2 + 4 > n:
                break
            fields[fn].append(buf[p2:p2 + 4])
            pos = p2 + 4
        else:
            break
    return fields


def _pstr(val_list: list) -> str:
    if val_list and isinstance(val_list[0], (bytes, bytearray)):
        return val_list[0].decode("utf-8", "replace")
    return ""


def _decode_message_def(mbuf: bytes, prefix: str = "", out_msgs: dict | None = None, out_enums: dict | None = None):
    if out_msgs is None:
        out_msgs = {}
    if out_enums is None:
        out_enums = {}
    if not isinstance(mbuf, (bytes, bytearray)):
        return out_msgs, out_enums
    m = _parse_proto_fields(mbuf)
    mname = _pstr(m.get(1, []))
    if not mname:
        return out_msgs, out_enums
    fq = f"{prefix}.{mname}" if prefix else mname
    oneofs = [_pstr(_parse_proto_fields(ob).get(1, [])) for ob in m.get(8, []) if isinstance(ob, (bytes, bytearray))]
    flds = []
    for fb in m.get(2, []):
        if not isinstance(fb, (bytes, bytearray)):
            continue
        f = _parse_proto_fields(fb)
        oo_idx = f.get(9, [None])[0]
        flds.append({
            "name": _pstr(f.get(1, [])),
            "number": int(f.get(3, [0])[0]),
            "label": LABEL_NAMES.get(f.get(4, [1])[0], "optional"),
            "type": _pstr(f.get(6, [])) or TYPE_NAMES.get(f.get(5, [0])[0], str(f.get(5, [0])[0])),
            "oneof": oneofs[oo_idx] if (isinstance(oo_idx, int) and 0 <= oo_idx < len(oneofs)) else None,
        })
    out_msgs[fq] = flds
    for nb in m.get(3, []):
        _decode_message_def(nb, fq, out_msgs, out_enums)
    for eb in m.get(4, []):
        _decode_enum_def(eb, fq, out_enums)
    return out_msgs, out_enums


def _decode_enum_def(ebuf: bytes, prefix: str = "", out_enums: dict | None = None):
    if out_enums is None:
        out_enums = {}
    if not isinstance(ebuf, (bytes, bytearray)):
        return out_enums
    em = _parse_proto_fields(ebuf)
    ename = _pstr(em.get(1, []))
    if not ename:
        return out_enums
    fq = f"{prefix}.{ename}" if prefix else ename
    vals = []
    for vb in em.get(2, []):
        if isinstance(vb, (bytes, bytearray)):
            vv = _parse_proto_fields(vb)
            vname = _pstr(vv.get(1, []))
            if vname:
                vals.append((vname, int(vv.get(2, [0])[0])))
    out_enums[fq] = vals
    return out_enums


def extract_proto_descriptors(data: bytes) -> tuple[dict, dict, dict]:
    """Decodes embedded uncompressed protobuf FileDescriptorProto tables from LS binary."""
    services = {}  # fq_service -> {"proto": fname, "package": pkg, "methods": [...]}
    messages = {}  # fq_msg -> [field_dict, ...]
    enums = {}     # fq_enum -> [(name, number), ...]

    n = len(data)
    # Match explicit FileDescriptorProto tag 1 (\x0A) + 1-byte or 2-byte varint length + filename ending in .proto.
    # Anchoring on \x0A prevents ASCII length bytes (e.g. '1' = 49, '4' = 52, 'A' = 65) from being swallowed into the filename!
    for m in re.finditer(rb'\x0A[\x05-\x7f][a-zA-Z0-9_./-]{1,125}\.proto', data):
        start = m.start()
        ln = data[start + 1]
        cand_end = start + 2 + ln
        if cand_end > n or not data[start + 2:cand_end].endswith(b'.proto'):
            continue
        # Ensure every byte in filename is a valid proto path char
        if not re.fullmatch(rb'[a-zA-Z0-9_./-]+\.proto', data[start + 2:cand_end]):
            continue

        fd = _parse_proto_fields(data[start:min(n, start + 650000)], stop_on_dup_field1=True)
        fname = _pstr(fd.get(1, []))
        pkg = _pstr(fd.get(2, []))
        if not fname.endswith(".proto") or ("/" not in fname and "_" not in fname):
            continue

        local_msgs: dict = {}
        local_enums: dict = {}
        for eb in fd.get(5, []):
            _decode_enum_def(eb, "", local_enums)
        for mb in fd.get(4, []):
            _decode_message_def(mb, "", local_msgs, local_enums)

        for k, v in local_msgs.items():
            fq = f"{pkg}.{k}" if pkg else k
            if fq not in messages or len(v) > len(messages[fq]):
                messages[fq] = v
        for k, v in local_enums.items():
            fq = f"{pkg}.{k}" if pkg else k
            if fq not in enums or len(v) > len(enums[fq]):
                enums[fq] = v

        for sb in fd.get(6, []):
            if not isinstance(sb, (bytes, bytearray)):
                continue
            sv = _parse_proto_fields(sb)
            sname = _pstr(sv.get(1, []))
            if not sname:
                continue
            fq_svc = f"{pkg}.{sname}" if pkg else sname
            methods = []
            for rpb in sv.get(2, []):
                if not isinstance(rpb, (bytes, bytearray)):
                    continue
                rp = _parse_proto_fields(rpb)
                mname = _pstr(rp.get(1, []))
                if not mname:
                    continue
                methods.append({
                    "name": mname,
                    "input": _pstr(rp.get(2, [])),
                    "output": _pstr(rp.get(3, [])),
                    "client_streaming": bool(rp.get(5, [0])[0]),
                    "server_streaming": bool(rp.get(6, [0])[0]),
                })
            if methods:
                prev = services.get(fq_svc)
                if not prev or len(methods) > len(prev["methods"]):
                    services[fq_svc] = {"proto": fname, "package": pkg, "methods": methods}

    return services, messages, enums


def _fmt_signature(rpc: dict) -> str:
    cs = "stream " if rpc["client_streaming"] else ""
    ss = "stream " if rpc["server_streaming"] else ""
    return f"`{rpc['name']}({cs}{rpc['input']}) -> ({ss}{rpc['output']})`"


def _format_msg_block(fq_name: str, fields: list[dict]) -> list[str]:
    lines = [f"```protobuf", f"message {fq_name} {{"]
    for f in fields:
        oo = f" // oneof {f['oneof']}" if f.get("oneof") else ""
        lines.append(f"  {f['label']} {f['type']} {f['name']} = {f['number']};{oo}")
    lines.append("}")
    lines.append("```")
    return lines


def _detect_antigravity_version(ls_path: str) -> str:
    """Detects the Antigravity version associated with ls_path (falls back to llm_refiner helper)."""
    try:
        import llm_refiner
        ver = llm_refiner._get_installed_antigravity_version()
        if ver:
            return str(ver).strip().lstrip("v")
    except Exception:
        pass
    try:
        root = os.path.dirname(os.path.dirname(os.path.dirname(ls_path)))
        for rel in (
            os.path.join("resources", "app", "product.json"),
            os.path.join("resources", "app", "package.json"),
        ):
            jp = os.path.join(root, rel)
            if os.path.isfile(jp):
                with open(jp, "r", encoding="utf-8") as f:
                    pj = json.load(f) or {}
                ver = pj.get("ideVersion") or pj.get("version")
                if ver:
                    return str(ver).strip().lstrip("v")
    except Exception:
        pass
    return "unknown"


def _detect_flow_version() -> str:
    """Reads AntigravityFlow version from ui/package.json."""
    pkg = os.path.join(ROOT_DIR, "ui", "package.json")
    try:
        with open(pkg, "r", encoding="utf-8") as f:
            return str((json.load(f) or {}).get("version") or "unknown").strip().lstrip("v")
    except Exception:
        return "unknown"


def dump_catalog(
    ls_path: str = "",
    out_file: str = OUT_FILE,
    version_override: str = "",
    versioned: bool = False,
    overwrite: bool = False,
) -> int:
    ls_path = ls_path or _find_ls_binary()
    if not ls_path or not os.path.isfile(ls_path):
        print(f"ERROR: Could not find language_server executable.")
        return 1

    ag_version = (version_override or _detect_antigravity_version(ls_path)).strip().lstrip("v")
    if versioned:
        safe_ver = re.sub(r"[^0-9A-Za-z._-]+", "_", ag_version) or "unknown"
        out_file = os.path.join(ROOT_DIR, "docs", f"API_CATALOG_v{safe_ver}.md")
        if os.path.exists(out_file) and not overwrite:
            print(f"SKIP: {out_file} already exists (use --overwrite to regenerate).")
            return 0

    with open(ls_path, "rb") as f:
        data = f.read()

    services, messages, enums = extract_proto_descriptors(data)
    total_methods = sum(len(info["methods"]) for info in services.values())
    flow_version = _detect_flow_version()
    print(f"Extracted {len(services)} RPC services ({total_methods} methods), {len(messages)} messages, {len(enums)} enums from {ls_path} (Antigravity v{ag_version})")

    ls_size_mb = os.path.getsize(ls_path) / (1024 * 1024)
    gen_date = datetime.date.today().isoformat()

    lines = [
        "# Google Antigravity Local & Upstream API Catalog",
        "",
        f"> **Auto-extracted cleanly** from installed protobuf `FileDescriptorProto` tables inside `{os.path.basename(ls_path)}` ({ls_size_mb:.1f} MB) for **Google Antigravity `v{ag_version}`** (generated `{gen_date}`, AntigravityFlow `v{flow_version}`).",
        "",
        f"- **Antigravity Version**: `v{ag_version}`",
        f"- **AntigravityFlow Version**: `v{flow_version}`",
        f"- **Catalog Date**: `{gen_date}`",
        f"- **Source Binary**: `{os.path.basename(ls_path)}` ({ls_size_mb:.1f} MB)",
        "",
        "Unlike raw string/regex dumps (which concatenate adjacent Go `.rodata` string literals), this catalog decodes the compiled protobuf descriptors directly and includes both **local Connect-RPC / WebSocket endpoints** and **upstream Google Cloud / Gemini proxy services**.",
        "",
        "---",
        "",
        "## 1. Localhost Transports (Electron UI & Companion Clients <-> `language_server.exe`)",
        "",
        "| Transport | Endpoint Pattern | Auth / Subprotocol | Purpose & Runtime Status (External Desktop Builds) |",
        "|---|---|---|---|",
        "| **Connect-RPC / gRPC-Web JSON** | `POST http://127.0.0.1:<httpPort>/<Service>/<Method>` (`v2.43+` default when `--https_server_port 0` disables HTTPS) or `https://127.0.0.1:<httpsPort>/...` (`<= v2.41.1`) | `X-Codeium-Csrf-Token`, `X-Grpc-Web: 1`, `Content-Type: application/grpc-web+json` | Core local API for AI chat (`GetModelResponse`, `StreamModelResponse`), Cascades (`StartCascade`, `SendUserCascadeMessage`), STT dictation (`StreamAudioTranscription`, `SendAudioChunk`, `EndAudioSession`), auth/login (`GetAuthStatus`, `GetUserStatus`, `HasAuthToken`, `Login`, `GetLoginSession`, `SwitchLoginToAuthCode`, `SubmitLoginAuthCode`, `CancelLogin`), quotas (`RetrieveUserQuotaSummary`), models (`GetAvailableModels`), and feature flags (`GetMendelFlags`). |",
        "| **Voice Call Health (HTTP JSON)** | `GET http(s)://127.0.0.1:<port>/voice/health` | Same loopback Hub server | Verified returning `200 OK`: `{\"addr\":\"rap\",\"ready\":true,\"state\":\"ready\"}`. Confirms Voice Relay (`enable-voice-relay`) readiness. |",
        "| **Real-Time Live Voice Call (WebSocket)** | `ws(s)://127.0.0.1:<port>/voice/ws?conversation_id=<cid>&plan_model=<int>&sample_rate=16000&voice=<name>` | `Sec-WebSocket-Protocol: jetski-voice-proto`, matching loopback `Origin: http://127.0.0.1:<port>` (for `ws://`) or `https://127.0.0.1:<port>` (for `wss://`) | **Live in external builds (`101 Switching Protocols`)**. Full-duplex binary protobuf frames (`VoiceClientMessage` up / `VoiceServerMessage` down). Uploads 16 kHz mono int16 PCM mic audio; streams 24 kHz mono int16 PCM Talker audio (`voice_audio`), captions (`voice_transcript`, `user_speech`), and barge-in cancellation (`clear_audio`). Note: `Origin` scheme must match (`Origin: https://...` returns `403 Forbidden` on `v2.43+` HTTP-only Hubs). |",
        "| **Narration / Standalone TTS (Connect-RPC)** | `POST .../LanguageServerService/StartNarration` (+ `SendNarrationTurn`, `EndNarration`) | Same Connect-RPC headers | **Google-internal stub in external builds** (`rpcs_narration_stub.go`). Calling `StartNarration` on Antigravity Desktop returns HTTP `200` with `grpc-status: 12` (`unimplemented: narration is not available in external builds`). |",
        "",
        "### 1.1 Antigravity `v2.43.1` Hub Discovery & Transport Changes",
        "- `--https_server_port=0` now **disables HTTPS** (previously picked a random port). Antigravity Desktop launches its native Hub with `--https_server_port 0 --http_server_port 0 --host_bridge_url=http://127.0.0.1:<bridge> --read_host_bridge_token_from_stdin` and writes `hub_<httpPort>.json` containing `\"httpsPort\": 0, \"httpPort\": <port>`.",
        "- Companion clients must read **both** `httpPort` and `httpsPort` from `hub_*.json`, verify `mtime >= proc.create_time() - 5s` (to avoid Windows PID reuse), and match the `Origin` header scheme on `/voice/ws`.",
        "- Unified Login (`HasAuthToken.unified = true`, `GetAuthStatus.authResult.unified = true`) is authoritative over legacy `state.vscdb` `ItemTable[\"antigravityAuthStatus\"]`.",
        "",
        "---",
        "",
        "## 2. Speech, Audio Dictation, TTS & Live Voice API Architecture",
        "",
        "### 2.1 Audio Dictation (Streaming STT — Used by Antigravity & AntigravityFlow)",
        "- **`exa.language_server_pb.LanguageServerService/StreamAudioTranscription`** -> **`SendAudioChunk`** -> **`EndAudioSession`**",
        "- Sends `16 kHz` `audio/pcm;rate=16000` frames with pre/post cursor context (`AudioTranscriptionContext`) and explicit language codes (`language_codes`, `language_codes_explicit`).",
        "- Streams back `AudioStreamReady`, `TranscriptionUpdate` (`text`, `is_final`), `AudioStreamComplete`, or `AudioStreamGoAway`.",
        "",
        "### 2.2 Standalone TTS / Narration (Stubbed Externally) vs. Upstream Generative TTS",
        "- **`LanguageServerService/StartNarration`**, **`SendNarrationTurn`**, and **`EndNarration`** define a streaming TTS/narration session (`NarrationReady { session_id }`, `NarrationAudioChunk { data, mime_type }`, `NarrationComplete`), backed internally by Gemini TTS/live narration (`gemini-3.1-flash-tts-preview`, `gemini-3.8-flash-tts`, `google.ai.generativelanguage.v1main.GenerativeService/GenerateSpeech`), **but are disabled in external builds** (`grpc-status: 12 UNIMPLEMENTED: narration is not available in external builds`; Mendel flags `enable-audio-generation` and `enable-swarm-narrator` are `disabled: true`).",
        "- Consequently, **Antigravity Desktop has no standalone one-shot TTS endpoint** exposed on `LanguageServerService` for external apps; standalone UI voice reading in AntigravityFlow continues to rely cleanly on Edge Neural TTS (`edge_tts_service.py`) and local Windows `System.Speech` fallback (`offline_fallback.py`).",
        "",
        "### 2.3 Real-Time Live Voice Call (`\"Gemini Live\"`-Style Talker + Thinker Architecture)",
        "- **Client <-> Local `language_server.exe` (`/voice/ws`, subprotocol `jetski-voice-proto`)**:",
        "  - Mic audio captured via AudioWorklet at **16,000 Hz mono int16 PCM** and wrapped in binary protobuf `exa.remote_agent_proxy_pb.VoiceClientMessage` (`mic_audio` with `mic_seq`).",
        "  - Server streams back binary protobuf `exa.remote_agent_proxy_pb.VoiceServerMessage` containing **`voice_audio`** (**24,000 Hz mono int16 PCM**), **`clear_audio`** (instant barge-in ramp stop), **`voice_transcript`**, **`user_speech`**, **`audio_timing`**, **`snapshot`**, **`voice_chat`**, and **`status`** (`STARTING`, `LISTENING`, `RETRYING`, `STOPPING`, `FAILED`).",
        "  - Available Hub UI voice personas (`Voice` enum & UI list): `Fola` (`VOICE_FOLA`), `Arlo` (`VOICE_ARLO`), `Cleo` (`VOICE_CLEO`), `Finn` (`VOICE_FINN`), `Gero` (`VOICE_GERO`), `Lora` (`VOICE_LORA`), `Neno` (`VOICE_NENO`), `Olin` (`VOICE_OLIN`), `Tari` (`VOICE_TARI`), and `Zephyr` (`VOICE_ZEPHYR`).",
        "- **Local `language_server.exe` <-> Google Upstream (`JetskiRemoteAgentProxyService/StreamVoice` + `tunnel`)**:",
        "  - `language_server.exe` (`voice.rapRelay`) relays `VoiceClientMessage`/`VoiceServerMessage` bidirectionally to upstream **`google.gca.aicode.v1main.JetskiRemoteAgentProxyService/StreamVoice`** (alongside live transcription via `StreamAudioTranscription` / `audiotranscribe`).",
        "  - Upstream **Talker** (real-time conversational Gemini audio model) talks to **Thinker** (Cascade workspace agent) via **reverse RPC tunneling** (`VoiceServerMessage.language_server_call` -> `LanguageServerCall` methods `STREAM_AGENT_STATE_UPDATES`, `SEND_USER_CASCADE_MESSAGE`, `CANCEL_CASCADE_INVOCATION`, `HANDLE_CASCADE_USER_INTERACTION`, `GET_CASCADE_MODEL_CONFIG_DATA` -> local LS executes and replies via `VoiceClientMessage.language_server_reply`).",
        "  - **Reuse in AntigravityFlow**: Live Voice Call connects via `ws://127.0.0.1:<httpPort>/voice/ws` (`Origin: http://...`) on `v2.43+` HTTP-only Hubs or `wss://127.0.0.1:<httpsPort>/voice/ws` (`Origin: https://...`) on legacy HTTPS Hubs, with `Sec-WebSocket-Protocol: jetski-voice-proto`. It is **not** a drop-in replacement for stateless single-utterance TTS (`StartNarration`), because `/voice/ws` runs an interactive conversational Talker agent bound to a Cascade trajectory.",
        "",
    ]

    # Add exact decoded Audio / Narration / Voice protobuf schemas for reference
    key_msgs = [
        ("exa.language_server_pb.StartAudioTranscriptionRequest", "exa.language_server_pb.StartAudioTranscriptionRequest"),
        ("exa.language_server_pb.StreamAudioTranscriptionResponse", "exa.language_server_pb.StreamAudioTranscriptionResponse"),
        ("exa.language_server_pb.SendAudioChunkRequest", "exa.language_server_pb.SendAudioChunkRequest"),
        ("exa.language_server_pb.EndAudioSessionRequest", "exa.language_server_pb.EndAudioSessionRequest"),
        ("exa.language_server_pb.StartNarrationRequest", "exa.language_server_pb.StartNarrationRequest"),
        ("exa.language_server_pb.StreamNarrationResponse", "exa.language_server_pb.StreamNarrationResponse"),
        ("exa.language_server_pb.NarrationAudioChunk", "exa.language_server_pb.NarrationAudioChunk"),
        ("exa.language_server_pb.SendNarrationTurnRequest", "exa.language_server_pb.SendNarrationTurnRequest"),
        ("exa.language_server_pb.EndNarrationRequest", "exa.language_server_pb.EndNarrationRequest"),
        ("exa.language_server_pb.GetVoiceCallDebugRequest", "exa.language_server_pb.GetVoiceCallDebugRequest"),
        ("exa.language_server_pb.GetVoiceCallDebugResponse", "exa.language_server_pb.GetVoiceCallDebugResponse"),
        ("exa.language_server_pb.VoiceContextSnapshot", "exa.language_server_pb.VoiceContextSnapshot"),
        ("exa.remote_agent_proxy_pb.VoiceClientMessage", "exa.remote_agent_proxy_pb.VoiceClientMessage"),
        ("exa.remote_agent_proxy_pb.VoiceClientMessage.Setup", "exa.remote_agent_proxy_pb.VoiceClientMessage.Setup"),
        ("exa.remote_agent_proxy_pb.VoiceServerMessage", "exa.remote_agent_proxy_pb.VoiceServerMessage"),
        ("exa.remote_agent_proxy_pb.VoiceServerMessage.SessionStatus", "exa.remote_agent_proxy_pb.VoiceServerMessage.SessionStatus"),
        ("exa.remote_agent_proxy_pb.LanguageServerCall", "exa.remote_agent_proxy_pb.LanguageServerCall"),
        ("exa.remote_agent_proxy_pb.LanguageServerReply", "exa.remote_agent_proxy_pb.LanguageServerReply"),
    ]
    present_msgs = [(title, messages[fq]) for title, fq in key_msgs if fq in messages]
    if present_msgs:
        lines.append("### 2.4 Key Decoded Voice, Narration & Audio Message Schemas")
        lines.append("")
        for title, flds in present_msgs:
            lines.append(f"#### `{title}`")
            lines.extend(_format_msg_block(title, flds))
            lines.append("")

    if "exa.remote_agent_proxy_pb.Voice" in enums:
        enum_vals = ", ".join(f"`{n}={v}`" for n, v in enums["exa.remote_agent_proxy_pb.Voice"])
        lines.append(f"**`exa.remote_agent_proxy_pb.Voice` Enum**: {enum_vals}")
        lines.append("")

    auth_msgs = [
        ("exa.language_server_pb.LoginRequest", "exa.language_server_pb.LoginRequest"),
        ("exa.language_server_pb.LoginResponse", "exa.language_server_pb.LoginResponse"),
        ("exa.language_server_pb.GetLoginSessionResponse", "exa.language_server_pb.GetLoginSessionResponse"),
        ("exa.language_server_pb.SwitchLoginToAuthCodeRequest", "exa.language_server_pb.SwitchLoginToAuthCodeRequest"),
        ("exa.language_server_pb.SwitchLoginToAuthCodeResponse", "exa.language_server_pb.SwitchLoginToAuthCodeResponse"),
        ("exa.language_server_pb.SubmitLoginAuthCodeRequest", "exa.language_server_pb.SubmitLoginAuthCodeRequest"),
        ("exa.language_server_pb.SubmitLoginAuthCodeResponse", "exa.language_server_pb.SubmitLoginAuthCodeResponse"),
        ("exa.language_server_pb.CancelLoginRequest", "exa.language_server_pb.CancelLoginRequest"),
    ]
    present_auth = [(title, messages[fq]) for title, fq in auth_msgs if fq in messages]
    if present_auth:
        lines.append("### 2.5 Key Decoded Unified Login & OAuth Schemas")
        lines.append("")
        for title, flds in present_auth:
            lines.append(f"#### `{title}`")
            lines.extend(_format_msg_block(title, flds))
            lines.append("")
    if "exa.language_server_pb.LoginSessionMode" in enums:
        lm_vals = ", ".join(f"`{n}={v}`" for n, v in enums["exa.language_server_pb.LoginSessionMode"])
        lines.append(f"**`exa.language_server_pb.LoginSessionMode` Enum**: {lm_vals}")
        lines.append("")

    lines.extend([
        "---",
        "",
        f"## 3. Complete Extracted Service & RPC Index ({len(services)} Services, {total_methods} RPCs)",
        "",
    ])

    # Sort priority services first, then alphabetical
    priority_order = [
        "exa.language_server_pb.LanguageServerService",
        "google.gca.aicode.v1main.JetskiRemoteAgentProxyService",
        "google.internal.cloud.code.v1internal.JetskiService",
        "google.internal.cloud.code.v1internal.PredictionService",
        "google.ai.generativelanguage.v1main.GenerativeService",
        "exa.seat_management_pb.SeatManagementService",
        "exa.cascade_plugins_pb.CascadePluginsService",
        "exa.index_pb.IndexService",
        "exa.index_pb.IndexManagementService",
        "jetski.product.v1.ConversationService",
        "exa.prompt_pb.BrowserViewerService",
    ]
    ordered_svcs = [s for s in priority_order if s in services] + sorted(s for s in services if s not in priority_order)

    for svc_name in ordered_svcs:
        info = services[svc_name]
        ms = info["methods"]
        lines.append(f"### `{svc_name}` ({len(ms)} methods)")
        lines.append(f"- Source descriptor: `{info['proto']}`")
        lines.append("")
        for rpc in sorted(ms, key=lambda x: x["name"]):
            lines.append(f"- {_fmt_signature(rpc)}")
        lines.append("")

    lines.extend([
        "---",
        "",
        f"## 4. AntigravityFlow Companion MCP & Daemon Local Control API (v{flow_version})",
        "",
        f"In addition to upstream Antigravity Language Server RPCs (`StartCascade`, `SendUserCascadeMessage`, `GetCascadeTrajectorySteps`, `UpdateConversationAnnotations`, `HandleCascadeUserInteraction`, `RefreshMcpServers`, `Login`, `GetLoginSession`, `SwitchLoginToAuthCode`, `SubmitLoginAuthCode`, `CancelLogin`), AntigravityFlow `v{flow_version}` exposes its own authenticated local bridges (`127.0.0.1:48198` with `X-AntigravityFlow-Token`) and stdio MCP server (`daemon.py --mcp-desktop`):",
        "",
        "### 4.1 `antigravityflow_desktop` Stdio MCP Tools (`mcp_desktop.py`)",
        "",
        "| Tool | Purpose | Key Capabilities |",
        "|---|---|---|",
        "| `desktop_inspect` | Visual screen capture | Zero-copy RAM GDI capture (`WDA_EXCLUDEFROMCAPTURE` hides LiveTalk), `0..1000` cyan grid, up to 120 numbered Set-of-Mark boxes, optional `window_only` crop preserving global coordinates, inline JPEG `ImageContent`. |",
        "| `desktop_click` | Zero-screenshot or coordinate click | Deadline-safe single-pass UIA lookup by `name` / `control_type` / `window_title` (including Taskbar & Quick Settings), or `mark_id` / normalized `(x, y)`; supports compound `text`, `press_enter`, and `inspect_after` in 1 turn. |",
        "| `desktop_type` | Safe Unicode input | Types or pastes UTF-16/Hinglish text into external apps with automatic Z-order external focus handoff; optional `target_name` clicks input field first in 1 turn. |",
        "| `desktop_sound` | Windows CoreAudio & Mixer | Controls output speakers & input microphones (`flow=\"output|input|both\"`), volume/mute, endpoint switching (`Speakers`/`Headphones`), per-app Volume Mixer (`list_apps`, `app_volume`, `app_mute`, `app_unmute`), and Sound Settings/Quick Settings. |",
        "| `desktop_system` | Windows OS & Display control | Controls monitor brightness (`WmiMonitorBrightness`), Dark/Light theme, OS panels (`quick_settings`, `sound`, `display`, `bluetooth`, `wifi`, `mixer`, `task_manager`), window snapping, and power states. |",
        "| `desktop_seq` | Multi-step atomic workflows | Chains `launch`, `focus`, `close_window`, `elements`, `inspect`, `click`, `drag_drop`, `select_and_copy`, `scroll`, `paste`, `hotkey`, `sound`, `system`, `media`, `wait`, and `end_call`. |",
        "| `desktop_launch` | Detached process launcher | Opens Win32 apps, UWP/Store apps (`Get-StartApps`), `ms-settings:` pages, or URLs detached outside job objects and focuses them. |",
        "| `desktop_window` | Window, UIA & media ops | `list`, `focus`, `close` (targeted `WM_CLOSE`; `Alt+F4` supports `force=True`), `elements`, `hotkey`, `scroll`, `media`, `sound`, and `clipboard_read`. |",
        "| `desktop_camera` | Smart webcam snapshot | Probes physical webcams via `camera_probe.html`, skipping black/shuttered sensors and returning inline JPEG. |",
        "| `desktop_livetalk` | LiveTalk session control | `end_call`, `new_chat`, `mute`, `unmute`. |",
        "",
        "### 4.2 Daemon `/auth/login/*`, `/livetalk/*` & `/desktop/*` HTTP Control Routes (`daemon.py`)",
        "",
        "- `POST /auth/login/start`, `GET /auth/login/status`, `POST /auth/login/auth-code-mode`, `POST /auth/login/code`, `POST /auth/login/cancel`.",
        "- `POST /livetalk/start`, `/livetalk/stop`, `/livetalk/toggle`, `/livetalk/mute`, `/livetalk/speaker-mute`, `/livetalk/speed`, `/livetalk/voice`, `/livetalk/model`, `/livetalk/policy`, `/livetalk/text`, `/livetalk/new-chat`, `/livetalk/approval`, `/livetalk/client-state`, `GET /livetalk/status`, `GET /livetalk/events` (NDJSON).",
        "- `GET /desktop/windows`, `GET /desktop/clipboard`, `POST /desktop/inspect`, `/desktop/launch`, `/desktop/act`, `/desktop/seq` (with PowerShell 5.1 `{\"value\":[...]}` unwrap), `/desktop/sound`, `/desktop/system`, `/desktop/camera`, `/desktop/clipboard`, `/desktop/livetalk`.",
        "",
    ])

    os.makedirs(os.path.dirname(out_file), exist_ok=True)
    with open(out_file, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).rstrip() + "\n")

    print(f"Successfully wrote {out_file}")
    return 0


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Extract Antigravity API catalog into docs/API_CATALOG.md")
    parser.add_argument("ls_path", nargs="?", default="", help="Optional path to language_server.exe")
    parser.add_argument("--out", default=OUT_FILE, help="Output markdown path")
    parser.add_argument("--version", default="", help="Override detected Antigravity version")
    parser.add_argument("--versioned", action="store_true", help="Write docs/API_CATALOG_v<version>.md without overwriting existing version files")
    parser.add_argument("--overwrite", action="store_true", help="Allow overwriting an existing file when --versioned is set")
    args = parser.parse_args()
    raise SystemExit(
        dump_catalog(
            args.ls_path,
            out_file=args.out,
            version_override=args.version,
            versioned=args.versioned,
            overwrite=args.overwrite,
        )
    )
