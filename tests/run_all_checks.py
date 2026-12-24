"""Automated verification suite for AntigravityFlow security, DPAPI, bridge auth, DB, and UI."""

import base64
import http.client
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_dpapi_vault_and_reinstall_persistence():
    import crypto_audio
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    orig_appdata = os.environ.get("APPDATA")
    tmp_dir = tempfile.mkdtemp(prefix="af_dpapi_test_")
    try:
        os.environ["APPDATA"] = tmp_dir
        crypto_audio.reset_vault_key_cache()

        pcm = b"\x01\x02\x03\x04" * 400
        enc_path = os.path.join(tmp_dir, "vault", "sample.enc")
        crypto_audio.save_encrypted_recording(pcm, enc_path, sample_rate=16000)

        with open(enc_path, "rb") as f:
            raw_enc = f.read()
        assert crypto_audio.is_dpapi_v2_payload(raw_enc), "Expected AFV2 header on new DPAPI recording"
        assert os.path.exists(crypto_audio.get_vault_key_path()), "Expected vault key file in APPDATA"

        # Simulate app reinstall / fresh process memory by wiping cached key
        crypto_audio.reset_vault_key_cache()
        recovered_pcm = crypto_audio.load_decrypted_pcm(enc_path)
        assert recovered_pcm == pcm, "Decrypted PCM after cache reset did not match original"

        # Verify AES-GCM authentication catches tampering
        tampered = bytearray(raw_enc)
        tampered[-1] ^= 0xFF
        tamper_caught = False
        try:
            crypto_audio.decrypt_audio_data(bytes(tampered))
        except Exception:
            tamper_caught = True
        assert tamper_caught, "Expected AES-GCM authentication failure on tampered ciphertext"

        # Verify legacy v1 CBC recordings remain decryptable seamlessly
        wav_bytes = crypto_audio.pcm_to_wav_bytes(pcm, sample_rate=16000)
        iv = os.urandom(16)
        padder = padding.PKCS7(128).padder()
        padded = padder.update(wav_bytes) + padder.finalize()
        enc_op = Cipher(algorithms.AES(crypto_audio.AES_KEY), modes.CBC(iv)).encryptor()
        legacy_blob = iv + enc_op.update(padded) + enc_op.finalize()
        assert not crypto_audio.is_dpapi_v2_payload(legacy_blob)
        assert crypto_audio.decrypt_audio_data(legacy_blob) == wav_bytes
        print("[PASS] DPAPI AES-256-GCM + Reinstall Key Persistence + Legacy CBC Compatibility")
    finally:
        crypto_audio.reset_vault_key_cache()
        if orig_appdata is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = orig_appdata
        shutil.rmtree(tmp_dir, ignore_errors=True)


def test_db_lookup_and_vault_cleanup():
    import crypto_audio
    import db

    tmp_dir = tempfile.mkdtemp(prefix="af_db_test_")
    orig_data = db.DATA_DIR
    orig_rec = db.RECORDINGS_DIR
    orig_hist = db.HISTORY_PATH
    orig_cfg = db.CONFIG_PATH
    orig_db_path = db.DB_PATH
    orig_init = db._DB_INITIALIZED
    orig_appdata = os.environ.get("APPDATA")
    try:
        os.environ["APPDATA"] = tmp_dir
        crypto_audio.reset_vault_key_cache()
        db.close_cached_db()
        db.DATA_DIR = os.path.join(tmp_dir, "AntigravityFlow")
        db.RECORDINGS_DIR = os.path.join(db.DATA_DIR, "recordings")
        db.HISTORY_PATH = os.path.join(db.DATA_DIR, "history.json")
        db.CONFIG_PATH = os.path.join(db.DATA_DIR, "config.json")
        db.DB_PATH = os.path.join(db.DATA_DIR, "flow.db")
        db._DB_INITIALIZED = False
        db.init_db(force=True)

        pcm = b"\x11\x22" * 320
        entry = db.save_dictation("direct lookup check", 2.5, "Code.exe", pcm_bytes=pcm)
        rec = db.get_dictation_by_id(entry["id"])
        assert rec is not None and rec["text"] == "direct lookup check"
        assert db.get_dictation_by_id(99999999) is None

        # Orphan .enc older than 10s
        orphan_path = os.path.join(db.RECORDINGS_DIR, "999999.enc")
        crypto_audio.save_encrypted_recording(pcm, orphan_path)
        old_ts = time.time() - 3600
        os.utime(orphan_path, (old_ts, old_ts))

        # Backdate live recording so retention test expires it
        live_path = os.path.join(db.DATA_DIR, rec["audio_file"])
        old_ret_ts = time.time() - (10 * 86400)
        os.utime(live_path, (old_ret_ts, old_ret_ts))

        res = db.cleanup_audio_vault(max_age_days=7, min_orphan_age_sec=60, vacuum=True)
        assert res["deleted_orphans"] == 1, f"Expected 1 orphan deleted, got {res}"
        assert res["expired_files"] == 1, f"Expected 1 expired file deleted, got {res}"
        assert not os.path.exists(orphan_path)
        assert not os.path.exists(live_path)
        rec_after = db.get_dictation_by_id(entry["id"])
        assert rec_after is not None and rec_after["audio_file"] == "", "Expected text preserved with audio_file cleared"
        db.checkpoint_and_close_db()
        print("[PASS] DB Single-Row Lookup + Orphan & Retention Vault Cleanup")
    finally:
        db.close_cached_db()
        crypto_audio.reset_vault_key_cache()
        db.DATA_DIR = orig_data
        db.RECORDINGS_DIR = orig_rec
        db.HISTORY_PATH = orig_hist
        db.CONFIG_PATH = orig_cfg
        db.DB_PATH = orig_db_path
        db._DB_INITIALIZED = orig_init
        if orig_appdata is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = orig_appdata
        shutil.rmtree(tmp_dir, ignore_errors=True)


def test_local_bridge_authentication_and_log_rotation():
    import crypto_audio
    import daemon
    import db

    tmp_dir = tempfile.mkdtemp(prefix="af_bridge_test_")
    orig_data = db.DATA_DIR
    orig_rec = db.RECORDINGS_DIR
    orig_hist = db.HISTORY_PATH
    orig_cfg = db.CONFIG_PATH
    orig_db_path = db.DB_PATH
    orig_init = db._DB_INITIALIZED
    orig_appdata = os.environ.get("APPDATA")
    orig_tok_env = os.environ.get("ANTIGRAVITYFLOW_BRIDGE_TOKEN")
    try:
        os.environ["APPDATA"] = tmp_dir
        os.environ.pop("ANTIGRAVITYFLOW_BRIDGE_TOKEN", None)
        crypto_audio.reset_vault_key_cache()
        db.close_cached_db()
        db.DATA_DIR = os.path.join(tmp_dir, "AntigravityFlow")
        db.RECORDINGS_DIR = os.path.join(db.DATA_DIR, "recordings")
        db.HISTORY_PATH = os.path.join(db.DATA_DIR, "history.json")
        db.CONFIG_PATH = os.path.join(db.DATA_DIR, "config.json")
        db.DB_PATH = os.path.join(db.DATA_DIR, "flow.db")
        db._DB_INITIALIZED = False
        db.init_db(force=True)
        daemon._BRIDGE_TOKEN_CACHE = None

        pcm = b"\x05\x06" * 300
        entry = db.save_dictation("bridge audio test", 1.5, "Desktop", pcm_bytes=pcm)

        class DummyDaemon:
            port = None
            csrf_token = None
            is_recording = False
            _auth_logged_out = False
            _auth_authenticated = False
            _auth_email = ""
            _auth_name = ""

            def reconcile_auth_state(self, _):
                pass

            def reload_config(self, connect_async=False):
                pass

            def handle_system_suspend(self):
                pass

            def handle_system_resume(self):
                pass

            def list_audio_input_devices(self, refresh=False):
                return [{"index": 0, "name": "Test Mic", "is_default": True}]

        test_port = _find_free_port()
        daemon.start_daemon_control_server(DummyDaemon(), port=test_port)
        time.sleep(0.15)
        token = daemon.get_bridge_token()
        assert len(token) >= 64, "Expected generated 256-bit hex bridge token"

        def _req(method, path, headers=None, body=None):
            conn = http.client.HTTPConnection("127.0.0.1", test_port, timeout=3.0)
            try:
                conn.request(method, path, body=body, headers=headers or {})
                res = conn.getresponse()
                return res.status, json.loads(res.read().decode("utf-8") or "{}")
            finally:
                conn.close()

        # 1. /health allows unauthenticated local liveness without user metadata
        st, js = _req("GET", "/health")
        assert st == 200 and js.get("status") == "ok" and "antigravity_email" not in js

        # 2. Protected GET and POST fail closed without token
        st, _ = _req("GET", "/status")
        assert st == 401, f"Expected 401 for unauthenticated /status, got {st}"
        st, _ = _req("POST", "/assistant/audio/decrypt", headers={"Content-Type": "application/json"}, body=b'{"id":1}')
        assert st == 401, f"Expected 401 for unauthenticated /assistant/audio/decrypt, got {st}"

        # 3. Cross-origin request rejected even with valid token
        st, _ = _req(
            "POST",
            "/reload-config",
            headers={"X-AntigravityFlow-Token": token, "Origin": "https://evil.example"},
            body=b"{}",
        )
        assert st == 403, f"Expected 403 for Origin header, got {st}"

        # 4. Authenticated /assistant/audio/decrypt succeeds and returns original WAV
        st, js = _req(
            "POST",
            "/assistant/audio/decrypt",
            headers={"Content-Type": "application/json", "X-AntigravityFlow-Token": token},
            body=json.dumps({"id": entry["id"]}).encode("utf-8"),
        )
        assert st == 200 and js.get("success") is True
        wav_out = base64.b64decode(js["wav_base64"])
        assert crypto_audio.wav_to_pcm_bytes(wav_out) == pcm

        # 5. Authenticated /system/resume + /assistant/audio-devices?refresh=1 succeed
        st, js = _req("POST", "/system/resume", headers={"X-AntigravityFlow-Token": token}, body=b"{}")
        assert st == 200 and js.get("success") is True
        st, js = _req("GET", "/assistant/audio-devices?refresh=1", headers={"X-AntigravityFlow-Token": token})
        assert st == 200 and js.get("success") is True and len(js.get("devices", [])) == 1

        # 6. Log rotation helper test
        log_file = os.path.join(tmp_dir, "test_daemon.log")
        writer = daemon._RotatingLogStream(log_file, max_bytes=120, backups=2)
        for i in range(12):
            writer.write(f"log-entry-line-{i:02d}-padding-bytes\n")
        writer.flush()
        if writer._stream:
            writer._stream.close()
        assert os.path.exists(log_file) and os.path.exists(f"{log_file}.1"), "Expected rotated backup log file"
        assert os.path.getsize(log_file) < 200
        db.checkpoint_and_close_db()
        print("[PASS] Bridge Token Auth + Origin Block + Decrypt Endpoint + Log Rotation")
    finally:
        db.close_cached_db()
        crypto_audio.reset_vault_key_cache()
        daemon._BRIDGE_TOKEN_CACHE = None
        db.DATA_DIR = orig_data
        db.RECORDINGS_DIR = orig_rec
        db.HISTORY_PATH = orig_hist
        db.CONFIG_PATH = orig_cfg
        db.DB_PATH = orig_db_path
        db._DB_INITIALIZED = orig_init
        if orig_tok_env is None:
            os.environ.pop("ANTIGRAVITYFLOW_BRIDGE_TOKEN", None)
        else:
            os.environ["ANTIGRAVITYFLOW_BRIDGE_TOKEN"] = orig_tok_env
        if orig_appdata is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = orig_appdata
        shutil.rmtree(tmp_dir, ignore_errors=True)


def test_sendinput_and_pill_geometry():
    import pill
    import system_context

    arr, sz = system_context.build_sendinput_batch([(0x11, False), (0x56, False), (0x56, True), (0x11, True)])
    assert len(arr) == 4 and sz > 0
    assert arr[0].type == system_context.INPUT_KEYBOARD
    assert arr[0].union.ki.dwExtraInfo == system_context.SYNTHETIC_KEY_EXTRA_INFO
    assert arr[2].union.ki.dwFlags & system_context.KEYEVENTF_KEYUP

    work_rect, scale = pill._get_work_area_and_scale()
    wl, wt, wr, wb = work_rect
    assert wr > wl and wb > wt
    assert 1.0 <= scale <= 2.5
    print("[PASS] Win32 SendInput Structure + Monitor Work Area Bounds")


def test_voice_equalizer_pill_and_hotkey_vk_checks():
    import numpy as np
    import daemon
    import pill

    # 1. Noise-gated linear speech analyzer: flat zero on silence/room noise, proportional FFT on voice
    sr = 16000
    t = np.arange(1024, dtype=np.float32) / float(sr)
    lvl_sil, bands_sil = daemon.DictationDaemon._compute_voice_bands(np.zeros(1024, dtype=np.float32), sr)
    assert lvl_sil == 0.0 and bands_sil == [0.0] * 7, f"Expected linear zero on silence, got {lvl_sil}, {bands_sil}"

    sub_floor = (0.002 * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)
    lvl_sub, bands_sub = daemon.DictationDaemon._compute_voice_bands(sub_floor, sr)
    assert lvl_sub == 0.0 and bands_sub == [0.0] * 7, "Sub-floor noise should stay flat at 0.0"

    speech_440 = (0.08 * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)
    lvl_sp, bands_sp = daemon.DictationDaemon._compute_voice_bands(speech_440, sr)
    assert lvl_sp > 0.25 and bands_sp[2] > 0.25 and bands_sp[2] > bands_sp[6], f"Expected peak near 400-720Hz, got {bands_sp}"

    # 2. HotkeyManager Win32 VK translation covers PTT watchdog combos
    hk = daemon.HotkeyManager(on_start=lambda *a: None, on_stop=lambda *a: None)
    for key_name in ("windows", "ctrl", "alt", "shift", "h", "v", "f8"):
        vks = hk._key_name_to_vks(key_name)
        assert len(vks) >= 1 and all(isinstance(v, int) and v > 0 for v in vks), f"Missing VKs for {key_name}"

    # 3. FloatingPill thread-safe queue, apply_config, linear silence bands, vertical/horizontal render
    p = pill.FloatingPill(is_recording_fn=lambda: False)
    try:
        p.apply_config({
            "pill_visibility": "active_only",
            "pill_layout": "vertical",
            "pill_scale": 1.15,
            "pill_text_size": 12,
            "pill_show_text": True,
            "pill_opacity": 88,
            "pill_blur": 50,
            "pill_sensitivity": 1.4,
            "pill_accent": "cyan",
            "pill_position": "left",
            "pill_hide_from_capture": False,
        })
        p.root.update()
        assert p.layout_mode == "vertical" and p.show_text is True and p.accent_name == "cyan"

        # Silent input must keep smoothed_bands linearly flat at 0.0
        p.set_audio_levels(0.0, [0.0] * 7)
        p._sample_smoothed_bands()
        assert p.smoothed_bands == [0.0] * 7

        # Real vocal bands must deflect linearly with zero synthetic sine drift
        p.state = "recording"
        p.set_audio_levels(0.65, [0.1, 0.2, 0.85, 0.45, 0.15, 0.0, 0.0])
        p._sample_smoothed_bands()
        assert p.smoothed_bands[2] > p.smoothed_bands[5] >= 0.0
        img_v = p._render_pill()
        assert img_v.width > 0 and img_v.height > 0

        p.apply_config({"pill_layout": "horizontal", "pill_position": "bottom", "pill_visibility": "hidden"})
        p.root.update()
        assert p.layout_mode == "horizontal" and p.visibility_mode == "hidden"
        img_h = p._render_pill()
        assert img_h.width > img_h.height
    finally:
        try:
            p.root.destroy()
        except Exception:
            pass
    print("[PASS] Linear Voice Bands + Hotkey VK Mapping + FloatingPill Render & Config")


def main():
    test_dpapi_vault_and_reinstall_persistence()
    test_db_lookup_and_vault_cleanup()
    test_local_bridge_authentication_and_log_rotation()
    test_sendinput_and_pill_geometry()
    test_voice_equalizer_pill_and_hotkey_vk_checks()
    print("\nAll automated security & architecture checks PASSED!")


if __name__ == "__main__":
    main()
