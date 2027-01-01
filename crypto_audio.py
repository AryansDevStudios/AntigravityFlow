import base64
import ctypes
import hashlib
import os
import re
import struct
import tempfile
import threading
from ctypes import wintypes
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# Legacy v1 static AES-256-CBC key kept strictly for backward-compatible decryption
# of pre-DPAPI .enc recordings created prior to v2 vault migration.
_LEGACY_SECRET = b"AntigravityFlow_Encrypted_Audio_Storage_Vault_2026"
AES_KEY = hashlib.sha256(_LEGACY_SECRET).digest()

VAULT_MAGIC_V2 = b"AFV2"
_DPAPI_ENTROPY = b"AntigravityFlow.AudioVault.MasterKey.v2"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01

_VAULT_KEY_LOCK = threading.Lock()
_VAULT_KEY_CACHE = None


def _resolve_data_dir() -> str:
    """Resolves persistent %APPDATA%\\AntigravityFlow vault directory (survives app reinstalls)."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return os.path.join(appdata, "AntigravityFlow")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def get_vault_key_path() -> str:
    data_dir = _resolve_data_dir()
    ext = "vault_key.dpapi" if os.name == "nt" else "vault_key.bin"
    return os.path.join(data_dir, ext)


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _bytes_to_blob(data: bytes):
    if not data:
        return _DATA_BLOB(0, None), None
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    return _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))), buf


def _dpapi_protect(raw_bytes: bytes, entropy: bytes = _DPAPI_ENTROPY) -> bytes:
    """Protects bytes with Windows User-Scoped DPAPI (persists across app reinstalls under same user)."""
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _in_buf = _bytes_to_blob(raw_bytes)
    ent_blob, _ent_buf = _bytes_to_blob(entropy)
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "AntigravityFlow Audio Vault Master Key",
        ctypes.byref(ent_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err_code = ctypes.GetLastError()
        raise OSError(f"Windows DPAPI CryptProtectData failed (WinError {err_code})")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(protected_bytes: bytes, entropy: bytes = _DPAPI_ENTROPY) -> bytes:
    """Unwraps Windows User-Scoped DPAPI blob back into plaintext bytes."""
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _in_buf = _bytes_to_blob(protected_bytes)
    ent_blob, _ent_buf = _bytes_to_blob(entropy)
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err_code = ctypes.GetLastError()
        raise PermissionError(
            f"Windows DPAPI could not unwrap audio vault key (WinError {err_code}). "
            "Recordings sealed by another Windows user account cannot be unlocked here."
        )
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def _atomic_write_bytes(target_path: str, data: bytes):
    parent = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".afvault_", dir=parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp_path, target_path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise


def get_or_create_vault_key() -> bytes:
    """Returns the 32-byte AES-256 master key sealed in %APPDATA%\\AntigravityFlow via Windows DPAPI."""
    global _VAULT_KEY_CACHE
    with _VAULT_KEY_LOCK:
        if _VAULT_KEY_CACHE is not None:
            return _VAULT_KEY_CACHE

        key_path = get_vault_key_path()
        if os.path.exists(key_path):
            with open(key_path, "rb") as f:
                stored = f.read()
            if os.name == "nt":
                key = _dpapi_unprotect(stored)
            else:
                key = stored
            if len(key) != 32:
                raise ValueError("Corrupted audio vault key length")
            _VAULT_KEY_CACHE = key
            return _VAULT_KEY_CACHE

        raw_key = os.urandom(32)
        blob = _dpapi_protect(raw_key) if os.name == "nt" else raw_key
        _atomic_write_bytes(key_path, blob)
        if os.name != "nt":
            try:
                os.chmod(key_path, 0o600)
            except OSError:
                pass
        _VAULT_KEY_CACHE = raw_key
        return _VAULT_KEY_CACHE


def reset_vault_key_cache():
    """Clears in-memory vault key cache (useful when testing reinstall/reload persistence)."""
    global _VAULT_KEY_CACHE
    with _VAULT_KEY_LOCK:
        _VAULT_KEY_CACHE = None


def is_dpapi_v2_payload(enc_bytes: bytes) -> bool:
    return isinstance(enc_bytes, (bytes, bytearray)) and bytes(enc_bytes[:4]) == VAULT_MAGIC_V2


def pcm_to_wav_bytes(pcm_data: bytes, sample_rate: int = 16000, num_channels: int = 1, bits_per_sample: int = 16) -> bytes:
    """Wraps raw linear PCM mono audio into standard 44-byte RIFF WAV format."""
    data_size = len(pcm_data)
    byte_rate = sample_rate * num_channels * (bits_per_sample // 8)
    block_align = num_channels * (bits_per_sample // 8)
    chunk_size = 36 + data_size

    header = struct.pack(
        '<4sI4s4sIHHIIHH4sI',
        b'RIFF',
        chunk_size,
        b'WAVE',
        b'fmt ',
        16,                # Subchunk1Size (16 for PCM)
        1,                 # AudioFormat (1 for PCM)
        num_channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        b'data',
        data_size
    )
    return header + pcm_data


def wav_to_pcm_bytes(wav_data: bytes) -> bytes:
    """Extracts raw linear PCM audio from a RIFF WAV container."""
    if len(wav_data) < 12 or not wav_data.startswith(b'RIFF') or wav_data[8:12] != b'WAVE':
        return wav_data
    pos = 12
    total_len = len(wav_data)
    while pos + 8 <= total_len:
        chunk_id = wav_data[pos:pos + 4]
        chunk_size = struct.unpack_from('<I', wav_data, pos + 4)[0]
        data_start = pos + 8
        data_end = data_start + chunk_size
        if chunk_id == b'data':
            return wav_data[data_start:min(data_end, total_len)]
        if data_end > total_len:
            break
        pos = data_end + (chunk_size & 1)
    return wav_data[44:] if total_len >= 44 else b''


def encrypt_audio_data(data_bytes: bytes) -> bytes:
    """Encrypts audio bytes with Windows DPAPI-sealed AES-256-GCM (AFV2 format)."""
    master_key = get_or_create_vault_key()
    nonce = os.urandom(12)
    aesgcm = AESGCM(master_key)
    ciphertext = aesgcm.encrypt(nonce, data_bytes, VAULT_MAGIC_V2)
    return VAULT_MAGIC_V2 + nonce + ciphertext


def _decrypt_legacy_cbc(enc_bytes: bytes) -> bytes:
    """Decrypts legacy pre-DPAPI AES-256-CBC recordings."""
    if len(enc_bytes) <= 16:
        raise ValueError("Corrupted or empty encrypted audio payload")
    iv = enc_bytes[:16]
    ciphertext = enc_bytes[16:]
    cipher = Cipher(algorithms.AES(AES_KEY), modes.CBC(iv))
    decryptor = cipher.decryptor()
    padded_data = decryptor.update(ciphertext) + decryptor.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return unpadder.update(padded_data) + unpadder.finalize()


def decrypt_audio_data(enc_bytes: bytes) -> bytes:
    """Decrypts AFV2 (DPAPI + AES-256-GCM) or legacy v1 (AES-256-CBC) encrypted audio bytes."""
    if not enc_bytes or len(enc_bytes) <= 16:
        raise ValueError("Corrupted or empty encrypted audio payload")
    if is_dpapi_v2_payload(enc_bytes):
        if len(enc_bytes) < 4 + 12 + 16:
            raise ValueError("Corrupted AFV2 encrypted audio payload")
        nonce = enc_bytes[4:16]
        ciphertext = enc_bytes[16:]
        master_key = get_or_create_vault_key()
        aesgcm = AESGCM(master_key)
        return aesgcm.decrypt(nonce, ciphertext, VAULT_MAGIC_V2)
    return _decrypt_legacy_cbc(enc_bytes)


def save_encrypted_recording(pcm_bytes: bytes, file_path: str, sample_rate: int = 16000) -> int:
    """Converts PCM to WAV, encrypts with DPAPI-sealed AES-256-GCM, and writes atomically."""
    wav_bytes = pcm_to_wav_bytes(pcm_bytes, sample_rate=sample_rate)
    enc_data = encrypt_audio_data(wav_bytes)
    _atomic_write_bytes(file_path, enc_data)
    return len(enc_data)


def load_decrypted_wav(file_path: str) -> bytes:
    """Reads encrypted audio file and returns decrypted WAV bytes."""
    with open(file_path, "rb") as f:
        enc_bytes = f.read()
    return decrypt_audio_data(enc_bytes)


def load_decrypted_pcm(file_path: str) -> bytes:
    """Reads encrypted audio file and returns raw PCM bytes for re-transcription."""
    wav_bytes = load_decrypted_wav(file_path)
    return wav_to_pcm_bytes(wav_bytes)


_TEXT_ENC_PREFIX = "AFV2T:"
_TEXT_AAD = b"AntigravityFlow.TextVault.v2"


def protect_text(plaintext: str) -> str:
    """Encrypts non-empty UTF-8 text with the DPAPI-sealed AES-256-GCM master key."""
    s = str(plaintext or "")
    if not s:
        return ""
    if s.startswith(_TEXT_ENC_PREFIX):
        return s
    master_key = get_or_create_vault_key()
    nonce = os.urandom(12)
    ct = AESGCM(master_key).encrypt(nonce, s.encode("utf-8"), _TEXT_AAD)
    return _TEXT_ENC_PREFIX + base64.b64encode(nonce + ct).decode("ascii")


def unprotect_text(stored: str) -> str:
    """Transparently decrypts AFV2T-sealed text or returns legacy plaintext unchanged."""
    s = str(stored or "")
    if not s or not s.startswith(_TEXT_ENC_PREFIX):
        return s
    try:
        blob = base64.b64decode(s[len(_TEXT_ENC_PREFIX):])
        if len(blob) < 12 + 16:
            return ""
        nonce, ct = blob[:12], blob[12:]
        master_key = get_or_create_vault_key()
        return AESGCM(master_key).decrypt(nonce, ct, _TEXT_AAD).decode("utf-8")
    except Exception:
        return "[Encrypted with unavailable DPAPI user key]"


_SECRET_PATTERNS = (
    (re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[A-Za-z0-9._\-+/=]{12,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(x-(?:codeium-csrf|antigravityflow)-token\s*[:=]\s*)[A-Za-z0-9._\-+/=]{8,}"), r"\1[REDACTED]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}\b"), "[REDACTED_JWT]"),
    (re.compile(r"\b(?:sk-(?:proj-|ant-)?|ghp_|gho_|github_pat_|AIza|AKIA)[A-Za-z0-9_-]{14,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"(?i)\b([A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|API_KEY|AUTH_TOKEN|PRIVATE_KEY|ACCESS_TOKEN|ACCESS_KEY))\s*=\s*([\"']?)([^\s\"'`\r\n]{6,})\2"), r"\1=[REDACTED]"),
)


def redact_secrets(text: str) -> str:
    """Masks tokens, JWTs, API keys, and .env secrets before external LLM or diagnostic export."""
    out = str(text or "")
    if not out:
        return out
    for pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out
