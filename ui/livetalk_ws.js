const net = require('net');
const tls = require('tls');
const crypto = require('crypto');

const VOICE_WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11';

function encodeVarint(val) {
  let v = BigInt(val) & 0xffffffffffffffffn;
  const out = [];
  while (v >= 0x80n) {
    out.push(Number((v & 0x7fn) | 0x80n));
    v >>= 7n;
  }
  out.push(Number(v));
  return Buffer.from(out);
}

function encodeLenField(fieldNum, payloadBuf) {
  const buf = Buffer.isBuffer(payloadBuf) ? payloadBuf : Buffer.from(payloadBuf || []);
  return Buffer.concat([
    encodeVarint((fieldNum << 3) | 2),
    encodeVarint(buf.length),
    buf,
  ]);
}

function readVarint(buf, startIdx) {
  let val = 0n;
  let shift = 0n;
  let idx = startIdx;
  const n = buf.length;
  while (idx < n) {
    const b = BigInt(buf[idx]);
    idx += 1;
    val |= (b & 0x7fn) << shift;
    if ((b & 0x80n) === 0n) {
      return [Number(val), idx];
    }
    shift += 7n;
    if (shift > 63n) {
      throw new Error('Truncated varint');
    }
  }
  return [Number(val), idx];
}

function decodeWireFields(buf) {
  const fields = [];
  let idx = 0;
  const n = buf.length;
  while (idx < n) {
    const [tag, nextIdx] = readVarint(buf, idx);
    idx = nextIdx;
    const fieldNum = tag >>> 3;
    const wireType = tag & 7;
    if (wireType === 0) {
      const [val, i2] = readVarint(buf, idx);
      idx = i2;
      fields.push([fieldNum, 0, val]);
    } else if (wireType === 2) {
      const [ln, i2] = readVarint(buf, idx);
      idx = i2;
      if (ln < 0 || idx + ln > n) break;
      fields.push([fieldNum, 2, buf.subarray(idx, idx + ln)]);
      idx += ln;
    } else if (wireType === 1) {
      if (idx + 8 > n) break;
      fields.push([fieldNum, 1, buf.subarray(idx, idx + 8)]);
      idx += 8;
    } else if (wireType === 5) {
      if (idx + 4 > n) break;
      fields.push([fieldNum, 5, buf.subarray(idx, idx + 4)]);
      idx += 4;
    } else {
      break;
    }
  }
  return fields;
}

function encodeVoiceMicAudio(pcmBytes, micSeq = 0) {
  const body = encodeLenField(2, pcmBytes);
  if (micSeq) {
    return Buffer.concat([body, encodeVarint((7 << 3) | 0), encodeVarint(micSeq)]);
  }
  return body;
}

function encodeVoiceSettingsUpdate({ planModel = null, playbackSpeed = null } = {}) {
  const parts = [];
  if (planModel !== null && planModel !== undefined && Number(planModel) > 0) {
    parts.push(encodeVarint((1 << 3) | 0));
    parts.push(encodeVarint(Math.trunc(Number(planModel))));
  }
  if (playbackSpeed !== null && playbackSpeed !== undefined && Number.isFinite(Number(playbackSpeed))) {
    parts.push(encodeVarint((2 << 3) | 1));
    const dbl = Buffer.allocUnsafe(8);
    dbl.writeDoubleLE(Number(playbackSpeed), 0);
    parts.push(dbl);
  }
  return encodeLenField(3, Buffer.concat(parts));
}

function encodeAsrHint({ texts = [], target = 1, mode = 2, customTarget = 'antigravityflow', role = 'user' } = {}) {
  const parts = [];
  if (target) {
    parts.push(encodeVarint((1 << 3) | 0));
    parts.push(encodeVarint(Math.trunc(Number(target))));
  }
  if (mode) {
    parts.push(encodeVarint((2 << 3) | 0));
    parts.push(encodeVarint(Math.trunc(Number(mode))));
  }
  if (customTarget) {
    parts.push(encodeLenField(3, Buffer.from(String(customTarget), 'utf8')));
  }
  if (role) {
    parts.push(encodeLenField(4, Buffer.from(String(role), 'utf8')));
  }
  const seen = new Set();
  for (const raw of (texts || [])) {
    const clean = String(raw || '').trim();
    if (!clean) continue;
    const low = clean.toLowerCase();
    if (seen.has(low)) continue;
    seen.add(low);
    parts.push(encodeLenField(5, Buffer.from(clean, 'utf8')));
  }
  return Buffer.concat(parts);
}

function encodeVoiceSetup({
  cascadeId = '',
  voice = 'Fola',
  sampleRate = 16000,
  planModel = 0,
  playbackSpeed = 1.0,
  asrTerms = [],
  agentName = '',
  personaInstructions = '',
} = {}) {
  const sub = [];
  if (cascadeId) sub.push(encodeLenField(1, Buffer.from(String(cascadeId), 'utf8')));
  if (voice) sub.push(encodeLenField(2, Buffer.from(String(voice), 'utf8')));
  if (sampleRate) {
    sub.push(encodeVarint((3 << 3) | 0));
    sub.push(encodeVarint(Math.trunc(Number(sampleRate))));
  }
  if (planModel && Number(planModel) > 0) {
    sub.push(encodeVarint((4 << 3) | 0));
    sub.push(encodeVarint(Math.trunc(Number(planModel))));
  }
  if (playbackSpeed !== null && playbackSpeed !== undefined && Number.isFinite(Number(playbackSpeed))) {
    sub.push(encodeVarint((5 << 3) | 1));
    const dbl = Buffer.allocUnsafe(8);
    dbl.writeDoubleLE(Number(playbackSpeed), 0);
    sub.push(dbl);
  }
  if (Array.isArray(asrTerms) && asrTerms.length > 0) {
    const hb = encodeAsrHint({ texts: asrTerms, target: 1, mode: 2 });
    if (hb.length > 0) sub.push(encodeLenField(13, hb));
  }
  if (agentName) sub.push(encodeLenField(20, Buffer.from(String(agentName), 'utf8')));
  if (personaInstructions) sub.push(encodeLenField(21, Buffer.from(String(personaInstructions), 'utf8')));
  return encodeLenField(1, Buffer.concat(sub));
}

function decodeVoiceServerMessage(rawBuf) {
  if (!rawBuf || rawBuf.length === 0) return { kind: 'empty' };
  const fields = decodeWireFields(rawBuf);
  const out = { kind: 'unknown' };
  for (const [fn, wt, val] of fields) {
    if (fn === 1 && wt === 2) {
      out.kind = 'voice_audio';
      out.voice_audio = Buffer.from(val);
    } else if (fn === 2 && wt === 2) {
      out.kind = 'status';
      const st = { state: 0, failure_reason: 0, message: '', attempt: 0, max_attempts: 0, cascade_id: '' };
      for (const [sfn, swt, sval] of decodeWireFields(val)) {
        if (sfn === 1 && swt === 0) st.state = sval;
        else if (sfn === 2 && swt === 0) st.failure_reason = sval;
        else if (sfn === 3 && swt === 2) st.message = sval.toString('utf8');
        else if (sfn === 4 && swt === 0) st.attempt = sval;
        else if (sfn === 5 && swt === 0) st.max_attempts = sval;
        else if (sfn === 6 && swt === 2) st.cascade_id = sval.toString('utf8');
      }
      out.status = st;
    } else if (fn === 7 && wt === 2) {
      out.kind = 'voice_transcript';
      const tr = { text: '', seq: 0, audio_ms: 0 };
      for (const [sfn, swt, sval] of decodeWireFields(val)) {
        if (sfn === 1 && swt === 2) tr.text = sval.toString('utf8');
        else if (sfn === 2 && swt === 0) tr.seq = sval;
        else if (sfn === 3 && swt === 0) tr.audio_ms = sval;
      }
      out.voice_transcript = tr;
    } else if (fn === 8 && wt === 2) {
      out.kind = 'user_speech';
      const us = { text: '', seq: 0, interim: false };
      for (const [sfn, swt, sval] of decodeWireFields(val)) {
        if (sfn === 1 && swt === 2) us.text = sval.toString('utf8');
        else if (sfn === 2 && swt === 0) us.seq = sval;
        else if (sfn === 3 && swt === 0) us.interim = Boolean(sval);
      }
      out.user_speech = us;
    } else if (fn === 9 && wt === 2) {
      out.kind = 'clear_audio';
    } else if (fn === 10 && wt === 2) {
      out.kind = 'audio_timing';
      const at = { seq: 0, audio_ms: 0, playback_speed: 1.0 };
      for (const [sfn, swt, sval] of decodeWireFields(val)) {
        if (sfn === 1 && swt === 0) at.seq = sval;
        else if (sfn === 2 && swt === 0) at.audio_ms = sval;
        else if (sfn === 3 && swt === 1 && sval.length === 8) at.playback_speed = sval.readDoubleLE(0);
      }
      out.audio_timing = at;
    } else if (fn === 12 && wt === 0) {
      out.ack_mic_seq = val;
    }
  }
  return out;
}

function buildMaskedWsFrame(opcode, payloadBuf) {
  const payload = Buffer.isBuffer(payloadBuf) ? payloadBuf : Buffer.from(payloadBuf || []);
  const len = payload.length;
  const maskKey = crypto.randomBytes(4);
  let header;
  if (len < 126) {
    header = Buffer.allocUnsafe(6);
    header[0] = 0x80 | (opcode & 0x0f);
    header[1] = 0x80 | len;
    maskKey.copy(header, 2);
  } else if (len < 65536) {
    header = Buffer.allocUnsafe(8);
    header[0] = 0x80 | (opcode & 0x0f);
    header[1] = 0x80 | 126;
    header.writeUInt16BE(len, 2);
    maskKey.copy(header, 4);
  } else {
    header = Buffer.allocUnsafe(14);
    header[0] = 0x80 | (opcode & 0x0f);
    header[1] = 0x80 | 127;
    header.writeBigUInt64BE(BigInt(len), 2);
    maskKey.copy(header, 10);
  }
  const masked = Buffer.allocUnsafe(len);
  for (let i = 0; i < len; i += 1) {
    masked[i] = payload[i] ^ maskKey[i & 3];
  }
  return Buffer.concat([header, masked]);
}

const STATUS_FAILURE_MESSAGES = {
  1: 'Antigravity Voice Server unavailable.',
  2: 'Antigravity Voice rate limited. Wait a moment and retry.',
  3: 'Voice setup stalled. Reconnecting...',
  4: 'Failed to connect to Antigravity Live server.',
  5: 'Access denied. Check your Antigravity account sign-in.',
  6: 'Antigravity Live connection timed out.',
  8: 'Antigravity Voice stalled.',
  9: 'Conversation no longer active in Antigravity.',
};

class DirectVoiceWsClient {
  constructor({ onEvent, onAudio, onClose } = {}) {
    this.onEvent = typeof onEvent === 'function' ? onEvent : () => {};
    this.onAudio = typeof onAudio === 'function' ? onAudio : () => {};
    this.onClose = typeof onClose === 'function' ? onClose : () => {};
    this.socket = null;
    this.connected = false;
    this.upgraded = false;
    this.micSeq = 0;
    this._gen = 0;
    this._rxBuf = Buffer.alloc(0);
    this._fragOpcode = 0;
    this._fragChunks = [];
  }

  connect({
    wsUrl,
    csrfToken,
    playbackSpeed = 1.0,
    planModelInt = 0,
    cascadeId = '',
    voice = '',
    agentName = '',
    personaInstructions = '',
    asrTerms = [],
  }) {
    this.close(false);
    let parsed;
    try {
      parsed = new URL(String(wsUrl || ''));
    } catch (e) {
      this.onEvent({ type: 'error', error: `Invalid LiveTalk WebSocket URL: ${e.message}` });
      return false;
    }
    const isPlainWs = parsed.protocol === 'ws:' || parsed.protocol === 'http:';
    const isSecureWs = parsed.protocol === 'wss:' || parsed.protocol === 'https:';
    if (
      (!isPlainWs && !isSecureWs)
      || parsed.hostname !== '127.0.0.1'
      || parsed.pathname !== '/voice/ws'
    ) {
      this.onEvent({ type: 'error', error: 'Refused non-loopback LiveTalk target.' });
      return false;
    }

    const port = Number(parsed.port);
    if (!Number.isInteger(port) || port <= 0 || port > 65535) {
      this.onEvent({ type: 'error', error: 'Invalid Antigravity port.' });
      return false;
    }

    this._gen += 1;
    const gen = this._gen;
    this.micSeq = 0;
    this._rxBuf = Buffer.alloc(0);
    this._fragOpcode = 0;
    this._fragChunks = [];

    const wsKey = crypto.randomBytes(16).toString('base64');
    const expectedAccept = crypto.createHash('sha1').update(wsKey + VOICE_WS_GUID).digest('base64');
    const pathAndQuery = `${parsed.pathname}${parsed.search || ''}`;
    const originScheme = isPlainWs ? 'http' : 'https';

    const onConnected = () => {
      if (gen !== this._gen) return;
      const reqLines = [
        `GET ${pathAndQuery} HTTP/1.1`,
        `Host: 127.0.0.1:${port}`,
        'Upgrade: websocket',
        'Connection: Upgrade',
        `Origin: ${originScheme}://127.0.0.1:${port}`,
        `x-codeium-csrf-token: ${String(csrfToken || '')}`,
        'Sec-WebSocket-Version: 13',
        `Sec-WebSocket-Key: ${wsKey}`,
        'Sec-WebSocket-Protocol: jetski-voice-proto',
        '',
        '',
      ].join('\r\n');
      sock.write(reqLines, 'utf8');
    };

    const sock = isPlainWs
      ? net.connect({ host: '127.0.0.1', port }, onConnected)
      : tls.connect({ host: '127.0.0.1', port, rejectUnauthorized: false }, onConnected);

    sock.setNoDelay(true);
    sock.setTimeout(25000);
    this.socket = sock;

    sock.on('data', (chunk) => {
      if (gen !== this._gen) return;
      this._rxBuf = Buffer.concat([this._rxBuf, chunk]);
      if (!this.upgraded) {
        const hdrEnd = this._rxBuf.indexOf('\r\n\r\n');
        if (hdrEnd === -1) return;
        const hdrText = this._rxBuf.subarray(0, hdrEnd).toString('utf8');
        this._rxBuf = this._rxBuf.subarray(hdrEnd + 4);
        const lines = hdrText.split('\r\n');
        const statusLine = lines[0] || '';
        const acceptHdr = lines.find((l) => l.toLowerCase().startsWith('sec-websocket-accept:'));
        const acceptVal = acceptHdr ? acceptHdr.split(':').slice(1).join(':').trim() : '';
        if (!statusLine.includes(' 101 ') || (acceptVal && acceptVal !== expectedAccept)) {
          this.onEvent({ type: 'error', error: `Antigravity Voice handshake rejected (${statusLine})` });
          this.close(false);
          return;
        }
        this.upgraded = true;
        this.connected = true;
        sock.setTimeout(0);
        const effCid = cascadeId || parsed.searchParams.get('conversation_id') || '';
        const effVoice = voice || parsed.searchParams.get('voice') || 'Fola';
        const effModel = Number(planModelInt) || Number(parsed.searchParams.get('plan_model') || 0);
        if (personaInstructions || agentName || (Array.isArray(asrTerms) && asrTerms.length > 0) || effCid) {
          this._sendRawFrame(0x2, encodeVoiceSetup({
            cascadeId: effCid,
            voice: effVoice,
            sampleRate: 16000,
            planModel: effModel,
            playbackSpeed: Number(playbackSpeed) || 1.0,
            asrTerms,
            agentName,
            personaInstructions,
          }));
        }
        if (Number(playbackSpeed) && Number(playbackSpeed) !== 1.0) {
          this.sendSettingsUpdate({ playbackSpeed: Number(playbackSpeed) });
        }
        if (effModel > 0) {
          this.sendSettingsUpdate({ planModel: effModel });
        }
      }
      this._drainFrames(gen);
    });

    sock.on('error', (err) => {
      if (gen !== this._gen) return;
      this.onEvent({ type: 'error', error: `Antigravity Voice WS error: ${err.message}` });
      this.close(true);
    });

    sock.on('close', () => {
      if (gen !== this._gen) return;
      const wasOpen = this.connected || this.upgraded;
      this.connected = false;
      this.upgraded = false;
      this.socket = null;
      this.onClose(wasOpen);
    });

    return true;
  }

  _drainFrames(gen) {
    while (gen === this._gen && this._rxBuf.length >= 2) {
      const b0 = this._rxBuf[0];
      const b1 = this._rxBuf[1];
      const fin = (b0 & 0x80) !== 0;
      const opcode = b0 & 0x0f;
      const masked = (b1 & 0x80) !== 0;
      let len = b1 & 0x7f;
      let offset = 2;

      if (len === 126) {
        if (this._rxBuf.length < offset + 2) return;
        len = this._rxBuf.readUInt16BE(offset);
        offset += 2;
      } else if (len === 127) {
        if (this._rxBuf.length < offset + 8) return;
        len = Number(this._rxBuf.readBigUInt64BE(offset));
        offset += 8;
      }
      const maskLen = masked ? 4 : 0;
      if (this._rxBuf.length < offset + maskLen + len) return;

      let payload = this._rxBuf.subarray(offset + maskLen, offset + maskLen + len);
      if (masked) {
        const key = this._rxBuf.subarray(offset, offset + 4);
        const unmasked = Buffer.allocUnsafe(len);
        for (let i = 0; i < len; i += 1) unmasked[i] = payload[i] ^ key[i & 3];
        payload = unmasked;
      } else {
        payload = Buffer.from(payload);
      }
      this._rxBuf = this._rxBuf.subarray(offset + maskLen + len);

      if (opcode === 0x8) {
        this.close(false);
        return;
      }
      if (opcode === 0x9) {
        this._sendRawFrame(0xA, payload);
        continue;
      }
      if (opcode === 0xA) {
        continue;
      }
      if (opcode === 0x0) {
        this._fragChunks.push(payload);
        if (fin) {
          const full = Buffer.concat(this._fragChunks);
          const fop = this._fragOpcode;
          this._fragChunks = [];
          this._fragOpcode = 0;
          if (fop === 0x2) this._handleBinary(full);
        }
        continue;
      }
      if (!fin) {
        this._fragOpcode = opcode;
        this._fragChunks = [payload];
        continue;
      }
      if (opcode === 0x2) {
        this._handleBinary(payload);
      }
    }
  }

  _handleBinary(buf) {
    let evt;
    try {
      evt = decodeVoiceServerMessage(buf);
    } catch (_) {
      return;
    }
    if (!evt || !evt.kind) return;
    if (evt.kind === 'voice_audio' && evt.voice_audio && evt.voice_audio.length > 0) {
      this.onAudio(new Uint8Array(evt.voice_audio));
      return;
    }
    if (evt.kind === 'clear_audio') {
      this.onEvent({ type: 'clear_audio' });
      return;
    }
    if (evt.kind === 'voice_transcript') {
      const tr = evt.voice_transcript || {};
      this.onEvent({
        type: 'voice_transcript',
        text: tr.text || '',
        seq: tr.seq || 0,
        audio_ms: tr.audio_ms || 0,
      });
      return;
    }
    if (evt.kind === 'user_speech') {
      const us = evt.user_speech || {};
      if (String(us.text || '').trim()) {
        this.onEvent({
          type: 'user_speech',
          text: us.text || '',
          seq: us.seq || 0,
          interim: Boolean(us.interim),
        });
      }
      return;
    }
    if (evt.kind === 'audio_timing') {
      this.onEvent({ type: 'audio_timing', ...(evt.audio_timing || {}) });
      return;
    }
    if (evt.kind === 'status') {
      const st = evt.status || {};
      const stateNum = Number(st.state || 0);
      let stateStr = 'connecting';
      if (stateNum === 2) stateStr = 'listening';
      else if (stateNum === 3) stateStr = 'retrying';
      else if (stateNum === 4) stateStr = 'idle';
      else if (stateNum === 5) stateStr = 'error';

      const payload = {
        type: 'status',
        state: stateStr,
        cascade_id: st.cascade_id || '',
      };
      if (stateNum === 5) {
        const msg = st.message || STATUS_FAILURE_MESSAGES[st.failure_reason] || 'Antigravity Live session error.';
        this.onEvent({ type: 'error', error: msg });
        payload.error = msg;
      }
      this.onEvent(payload);
    }
  }

  _sendRawFrame(opcode, payloadBuf) {
    if (!this.socket || !this.connected || this.socket.destroyed) return false;
    try {
      this.socket.write(buildMaskedWsFrame(opcode, payloadBuf));
      return true;
    } catch (_) {
      return false;
    }
  }

  sendMicAudio(rawPcm) {
    if (!this.connected) return false;
    const buf = Buffer.isBuffer(rawPcm) ? rawPcm : Buffer.from(rawPcm);
    if (!buf.length) return false;
    this.micSeq += 1;
    return this._sendRawFrame(0x2, encodeVoiceMicAudio(buf, this.micSeq));
  }

  sendSettingsUpdate(opts = {}) {
    if (!this.connected) return false;
    return this._sendRawFrame(0x2, encodeVoiceSettingsUpdate(opts));
  }

  close(notify = false) {
    this._gen += 1;
    const sock = this.socket;
    const wasConnected = this.connected;
    this.connected = false;
    this.upgraded = false;
    this.socket = null;
    if (sock && !sock.destroyed) {
      try {
        if (wasConnected) {
          sock.write(buildMaskedWsFrame(0x8, Buffer.alloc(0)));
        }
      } catch (_) {}
      try {
        sock.destroy();
      } catch (_) {}
    }
    if (notify) {
      this.onClose(wasConnected);
    }
  }
}

module.exports = {
  DirectVoiceWsClient,
  encodeVoiceMicAudio,
  encodeVoiceSettingsUpdate,
  encodeVoiceSetup,
  decodeVoiceServerMessage,
};
