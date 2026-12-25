import json
import os
import sys

import crypto_audio
import db
import batch_transcriber
import context_peeker
import formatter
import llm_refiner

def discover_server():
    return llm_refiner.discover_server()

def retranscribe(item_id: int):
    """Zero-Loss 1-Click Dashboard Retry (🔄 button) & Background Recovery.
    Uses unified single-shot batch transcription on decrypted audio buffer.
    """
    # Determine app metadata cleanly via single indexed primary-key lookup
    category = "Other Tasks"
    app_name = "Desktop"
    window_title = ""
    rec_path = os.path.join(db.RECORDINGS_DIR, f"{item_id}.enc")
    try:
        rec = db.get_dictation_by_id(item_id)
        if rec:
            category = rec.get("category", "Other Tasks")
            app_name = rec.get("app_name", "Desktop")
            window_title = rec.get("window_title", "")
            if rec.get("audio_file"):
                candidate = os.path.join(db.DATA_DIR, rec["audio_file"])
                if os.path.exists(candidate):
                    rec_path = candidate
    except Exception:
        pass

    if not os.path.exists(rec_path):
        raise FileNotFoundError(f"Recording file not found for ID: {item_id}")

    pcm_data = crypto_audio.load_decrypted_pcm(rec_path)
    if not pcm_data:
        raise ValueError("Decrypted audio is empty")

    port, csrf_token = discover_server()
    if not port or not csrf_token:
        raise RuntimeError("Google Antigravity server is unavailable or signed out.")
    cfg = db.load_config()

    # Determine context cascade if enabled
    cascade_id = ""
    if cfg.get("enable_context_cascade", True):
        cascade_id = context_peeker.get_active_cascade_id(port, csrf_token)

    # Batch transcription
    final_text = batch_transcriber.transcribe_audio_batch(
        pcm_data=pcm_data,
        port=port,
        csrf_token=csrf_token,
        cascade_id=cascade_id,
        category=category,
        timeout=8.0
    )

    if not final_text or not final_text.strip():
        raise RuntimeError("No transcription received from batch audio decoding.")

    use_voice_cmds = bool(cfg.get("enable_voice_commands", True))
    final_text = formatter.format_transcript(final_text.strip(), category, voice_commands=use_voice_cmds)
    macro_expanded = db.expand_macro_text(final_text)
    is_macro_expanded = (macro_expanded != final_text)
    final_text = macro_expanded

    # AI Polish + Deterministic cleanup + Hindi/Hinglish/English mode conversion
    preset_mode = cfg.get("ai_preset_mode", "flow")
    saved_flow_presets = cfg.get("ai_flow_presets") if isinstance(cfg.get("ai_flow_presets"), dict) else {}
    sys_prompt = saved_flow_presets.get(preset_mode) or cfg.get("ai_system_prompt", "")
    final_text = llm_refiner.process_dictation_output(
        final_text,
        cfg=cfg,
        model=cfg.get("ai_model", "MODEL_GOOGLE_GEMINI_2_5_FLASH_LITE"),
        preset_mode=preset_mode,
        system_prompt=sys_prompt,
        app_name=app_name,
        window_title=window_title,
        category=category,
        use_polish=bool(cfg.get("enable_ai_polish", False)),
        use_voice_cmds=use_voice_cmds,
        apply_cleanup=not is_macro_expanded,
    )

    # Update database and return full updated row
    updated = db.update_dictation_text(item_id, final_text)
    return updated

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(json.dumps({"success": False, "error": "Missing dictation ID argument"}))
        sys.exit(1)

    try:
        dict_id = int(sys.argv[1])
        updated_item = retranscribe(dict_id)
        print(json.dumps({"success": True, "data": updated_item}))
    except Exception as e:
        print(json.dumps({"success": False, "error": str(e)}))
        sys.exit(1)
