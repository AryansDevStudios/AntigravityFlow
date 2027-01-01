import base64
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import ssl
import threading
import time
import psutil
import re
import urllib.request
import numpy as np

from accumulator import TranscriptAccumulator
from formatter import format_transcript
import db
import offline_fallback

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

import llm_refiner

def discover_server():
    return llm_refiner.discover_server()

def make_grpc_web_frame(payload_bytes: bytes, flag: int = 0) -> bytes:
    """Encodes a payload into a gRPC-Web binary frame with flag and 4-byte big-endian length."""
    return bytes([flag]) + len(payload_bytes).to_bytes(4, byteorder="big") + payload_bytes

def parse_grpc_web_stream(stream):
    """Parses streaming gRPC-Web chunked frames from an HTTP response stream."""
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
                yield "TRAILER"
        except Exception:
            break

def find_audio_split_points(
    pcm_data: bytes,
    sample_rate: int = 16000,
    target_seg_sec: float = 24.0,
    min_seg_sec: float = 12.0
) -> list:
    """Splits long PCM audio buffers at natural silence valleys between sentences.
    
    Prevents Google Conformer acoustic engine from triggering silence timeouts
    during long dictations or natural pauses.
    """
    samples = np.frombuffer(pcm_data, dtype=np.int16)
    total_sec = len(samples) / sample_rate
    if total_sec <= target_seg_sec * 1.25:
        return [pcm_data]

    frame_len = int(sample_rate * 0.1) # 100ms analysis frame
    num_frames = len(samples) // frame_len
    if num_frames == 0:
        return [pcm_data]

    rms = np.zeros(num_frames, dtype=np.float32)
    for i in range(num_frames):
        chunk = samples[i * frame_len : (i + 1) * frame_len]
        rms[i] = np.sqrt(np.mean(chunk.astype(np.float32)**2))

    split_indices = []
    current_sample = 0
    total_samples = len(samples)
    min_samples = int(min_seg_sec * sample_rate)
    target_samples = int(target_seg_sec * sample_rate)

    while total_samples - current_sample > target_samples * 1.2:
        search_start = current_sample + min_samples
        search_end = min(total_samples, current_sample + target_samples + int(8.0 * sample_rate))
        start_frame = search_start // frame_len
        end_frame = min(num_frames, search_end // frame_len)
        if start_frame >= end_frame:
            break
        best_frame = start_frame + int(np.argmin(rms[start_frame:end_frame]))
        split_sample = best_frame * frame_len
        split_indices.append(split_sample)
        current_sample = split_sample

    segments = []
    prev = 0
    for s in split_indices:
        segments.append(pcm_data[prev * 2 : s * 2])
        prev = s
    segments.append(pcm_data[prev * 2 :])
    return segments

def _transcribe_single_segment(
    pcm_data: bytes,
    port: int,
    csrf_token: str,
    cascade_id: str = "",
    pre_cursor_text: str = "",
    timeout: float = 8.0
) -> str:
    """Transcribes an audio segment (<= 30s) in a single fast gRPC-Web burst."""
    if not pcm_data or len(pcm_data) < 1600:
        return ""

    headers = {
        "content-type": "application/grpc-web+json",
        "x-codeium-csrf-token": csrf_token,
        "x-grpc-web": "1",
        "Connection": "keep-alive"
    }

    # 1. Initialize transcription session with active cascadeId
    init_payload = {
        "mimeType": "audio/pcm;rate=16000",
        "preCursorText": pre_cursor_text or "",
        "postCursorText": "",
        "cascadeId": cascade_id or "",
        "continuous": False
    }
    init_bytes = make_grpc_web_frame(json.dumps(init_payload).encode("utf-8"))

    conn_stream = None
    conn_sender = None
    try:
        conn_stream = llm_refiner.open_local_connection(port, timeout=timeout)
        conn_stream.request(
            "POST",
            "/exa.language_server_pb.LanguageServerService/StreamAudioTranscription",
            body=init_bytes,
            headers=headers
        )
        res_stream = conn_stream.getresponse()

        session_id = None
        session_ready_event = threading.Event()
        complete_event = threading.Event()
        accumulator = TranscriptAccumulator()

        def stream_reader():
            nonlocal session_id
            try:
                for msg in parse_grpc_web_stream(res_stream):
                    if isinstance(msg, dict):
                        if "ready" in msg:
                            session_id = (msg.get("ready") or {}).get("sessionId")
                            session_ready_event.set()
                        elif "transcription" in msg:
                            accumulator.process_message(msg)
                        elif "complete" in msg:
                            accumulator.finalize_current()
                            complete_event.set()
            finally:
                complete_event.set()

        reader_thread = threading.Thread(target=stream_reader, daemon=True)
        reader_thread.start()

        # Wait for session readiness (< 3.0s)
        if not session_ready_event.wait(timeout=3.0) or not session_id:
            return ""

        # 2. Rapid batch burst of audio chunks (16KB chunks ~ 512ms of audio per chunk)
        conn_sender = llm_refiner.open_local_connection(port, timeout=timeout)
        chunk_path = "/exa.language_server_pb.LanguageServerService/SendAudioChunk"
        chunk_size = 16384
        seq = 0

        def _send_post(path_str: str, frame_bytes: bytes):
            nonlocal conn_sender
            try:
                conn_sender.request("POST", path_str, body=frame_bytes, headers=headers)
                conn_sender.getresponse().read()
            except Exception:
                try:
                    conn_sender.close()
                except Exception:
                    pass
                conn_sender = llm_refiner.open_local_connection(port, timeout=timeout)
                conn_sender.request("POST", path_str, body=frame_bytes, headers=headers)
                conn_sender.getresponse().read()

        for offset in range(0, len(pcm_data), chunk_size):
            chunk = pcm_data[offset:offset + chunk_size]
            body_dict = {
                "sessionId": session_id,
                "data": base64.b64encode(chunk).decode("ascii"),
                "sequenceNumber": seq
            }
            seq += 1
            frame = make_grpc_web_frame(json.dumps(body_dict).encode("utf-8"))
            _send_post(chunk_path, frame)

        # 3. Comfort silence lookahead padding (320ms = 10240 bytes of 16-bit 16kHz silence)
        # Allows acoustic decoder to cleanly capture trailing syllables of the final word
        silence = b"\x00" * 10240
        silence_body = {
            "sessionId": session_id,
            "data": base64.b64encode(silence).decode("ascii"),
            "sequenceNumber": seq
        }
        frame_silence = make_grpc_web_frame(json.dumps(silence_body).encode("utf-8"))
        _send_post(chunk_path, frame_silence)

        # 4. Dispatch EndAudioSession
        end_path = "/exa.language_server_pb.LanguageServerService/EndAudioSession"
        end_frame = make_grpc_web_frame(json.dumps({"sessionId": session_id}).encode("utf-8"))
        _send_post(end_path, end_frame)

        # 5. Wait for engine to finish decoding
        complete_event.wait(timeout=timeout)
        try:
            conn_stream.close()
        except Exception:
            pass
        reader_thread.join(timeout=0.5)

        accumulator.finalize_current()
        return accumulator.get_full_text().strip()
    finally:
        if conn_sender:
            try:
                conn_sender.close()
            except Exception:
                pass
        if conn_stream:
            try:
                conn_stream.close()
            except Exception:
                pass

def transcribe_audio_batch(
    pcm_data: bytes,
    port: int = None,
    csrf_token: str = None,
    cascade_id: str = "",
    pre_cursor_text: str = "",
    category: str = "General",
    timeout: float = 8.0
) -> str:
    """Performs zero-loss batch transcription of an entire recorded PCM buffer.
    
    Automatically segments long recordings (> 28s) at natural silence valleys
    to prevent Google's Conformer acoustic silence endpointer from dropping sentences.
    """
    if not pcm_data or len(pcm_data) < 1600:
        return ""

    if not port or not csrf_token:
        try:
            port, csrf_token = discover_server()
        except Exception:
            port, csrf_token = None, None

    raw_text = ""
    if port and csrf_token:
        try:
            # If audio is longer than 28 seconds (28 * 16000 * 2 = 896,000 bytes), segment & transcribe concurrently
            if len(pcm_data) > 896000:
                segments = find_audio_split_points(pcm_data)
                if len(segments) > 1:
                    with ThreadPoolExecutor(max_workers=min(4, len(segments)), thread_name_prefix="BatchASR") as pool:
                        futs = [
                            pool.submit(
                                _transcribe_single_segment,
                                pcm_data=seg,
                                port=port,
                                csrf_token=csrf_token,
                                cascade_id=cascade_id,
                                pre_cursor_text=pre_cursor_text,
                                timeout=timeout,
                            )
                            for seg in segments
                        ]
                        segment_texts = []
                        for f in futs:
                            try:
                                seg_text = f.result(timeout=timeout + 2.0)
                                if seg_text:
                                    segment_texts.append(seg_text)
                            except Exception:
                                pass
                    raw_text = TranscriptAccumulator.merge_segments(segment_texts)
                else:
                    raw_text = _transcribe_single_segment(
                        pcm_data=pcm_data,
                        port=port,
                        csrf_token=csrf_token,
                        cascade_id=cascade_id,
                        pre_cursor_text=pre_cursor_text,
                        timeout=timeout,
                    )
            else:
                raw_text = _transcribe_single_segment(
                    pcm_data=pcm_data,
                    port=port,
                    csrf_token=csrf_token,
                    cascade_id=cascade_id,
                    pre_cursor_text=pre_cursor_text,
                    timeout=timeout,
                )
        except Exception:
            raw_text = ""

    if not (raw_text and raw_text.strip()):
        try:
            cfg = db.load_config()
            if cfg.get("enable_offline_fallback", True):
                raw_text = offline_fallback.transcribe_pcm_offline(pcm_data) or ""
        except Exception:
            pass

    if not raw_text:
        return ""

    return raw_text.strip()

# Backwards compatible alias
def batch_transcribe_pcm(pcm_bytes: bytes, cascade_id: str = "", pre_cursor_text: str = "", timeout: float = 8.0) -> str:
    return transcribe_audio_batch(
        pcm_data=pcm_bytes,
        cascade_id=cascade_id,
        pre_cursor_text=pre_cursor_text,
        timeout=timeout
    )
