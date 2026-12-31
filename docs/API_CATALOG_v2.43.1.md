# Google Antigravity Local & Upstream API Catalog

> **Auto-extracted cleanly** from installed protobuf `FileDescriptorProto` tables inside `language_server.exe` (244.2 MB) for **Google Antigravity `v2.43.1`** (generated `2026-12-31`, AntigravityFlow `v3.1.2`).

- **Antigravity Version**: `v2.43.1`
- **AntigravityFlow Version**: `v3.1.2`
- **Catalog Date**: `2026-12-31`
- **Source Binary**: `language_server.exe` (244.2 MB)

Unlike raw string/regex dumps (which concatenate adjacent Go `.rodata` string literals), this catalog decodes the compiled protobuf descriptors directly and includes both **local Connect-RPC / WebSocket endpoints** and **upstream Google Cloud / Gemini proxy services**.

---

## 1. Localhost Transports (Electron UI & Companion Clients <-> `language_server.exe`)

| Transport | Endpoint Pattern | Auth / Subprotocol | Purpose & Runtime Status (External Desktop Builds) |
|---|---|---|---|
| **Connect-RPC / gRPC-Web JSON** | `POST http://127.0.0.1:<httpPort>/<Service>/<Method>` (`v2.43+` default when `--https_server_port 0` disables HTTPS) or `https://127.0.0.1:<httpsPort>/...` (`<= v2.41.1`) | `X-Codeium-Csrf-Token`, `X-Grpc-Web: 1`, `Content-Type: application/grpc-web+json` | Core local API for AI chat (`GetModelResponse`, `StreamModelResponse`), Cascades (`StartCascade`, `SendUserCascadeMessage`), STT dictation (`StreamAudioTranscription`, `SendAudioChunk`, `EndAudioSession`), auth/login (`GetAuthStatus`, `GetUserStatus`, `HasAuthToken`, `Login`, `GetLoginSession`, `SwitchLoginToAuthCode`, `SubmitLoginAuthCode`, `CancelLogin`), quotas (`RetrieveUserQuotaSummary`), models (`GetAvailableModels`), and feature flags (`GetMendelFlags`). |
| **Voice Call Health (HTTP JSON)** | `GET http(s)://127.0.0.1:<port>/voice/health` | Same loopback Hub server | Verified returning `200 OK`: `{"addr":"rap","ready":true,"state":"ready"}`. Confirms Voice Relay (`enable-voice-relay`) readiness. |
| **Real-Time Live Voice Call (WebSocket)** | `ws(s)://127.0.0.1:<port>/voice/ws?conversation_id=<cid>&plan_model=<int>&sample_rate=16000&voice=<name>` | `Sec-WebSocket-Protocol: jetski-voice-proto`, matching loopback `Origin: http://127.0.0.1:<port>` (for `ws://`) or `https://127.0.0.1:<port>` (for `wss://`) | **Live in external builds (`101 Switching Protocols`)**. Full-duplex binary protobuf frames (`VoiceClientMessage` up / `VoiceServerMessage` down). Uploads 16 kHz mono int16 PCM mic audio; streams 24 kHz mono int16 PCM Talker audio (`voice_audio`), captions (`voice_transcript`, `user_speech`), and barge-in cancellation (`clear_audio`). Note: `Origin` scheme must match (`Origin: https://...` returns `403 Forbidden` on `v2.43+` HTTP-only Hubs). |
| **Narration / Standalone TTS (Connect-RPC)** | `POST .../LanguageServerService/StartNarration` (+ `SendNarrationTurn`, `EndNarration`) | Same Connect-RPC headers | **Google-internal stub in external builds** (`rpcs_narration_stub.go`). Calling `StartNarration` on Antigravity Desktop returns HTTP `200` with `grpc-status: 12` (`unimplemented: narration is not available in external builds`). |

### 1.1 Antigravity `v2.43.1` Hub Discovery & Transport Changes
- `--https_server_port=0` now **disables HTTPS** (previously picked a random port). Antigravity Desktop launches its native Hub with `--https_server_port 0 --http_server_port 0 --host_bridge_url=http://127.0.0.1:<bridge> --read_host_bridge_token_from_stdin` and writes `hub_<httpPort>.json` containing `"httpsPort": 0, "httpPort": <port>`.
- Companion clients must read **both** `httpPort` and `httpsPort` from `hub_*.json`, verify `mtime >= proc.create_time() - 5s` (to avoid Windows PID reuse), and match the `Origin` header scheme on `/voice/ws`.
- Unified Login (`HasAuthToken.unified = true`, `GetAuthStatus.authResult.unified = true`) is authoritative over legacy `state.vscdb` `ItemTable["antigravityAuthStatus"]`.

---

## 2. Speech, Audio Dictation, TTS & Live Voice API Architecture

### 2.1 Audio Dictation (Streaming STT — Used by Antigravity & AntigravityFlow)
- **`exa.language_server_pb.LanguageServerService/StreamAudioTranscription`** -> **`SendAudioChunk`** -> **`EndAudioSession`**
- Sends `16 kHz` `audio/pcm;rate=16000` frames with pre/post cursor context (`AudioTranscriptionContext`) and explicit language codes (`language_codes`, `language_codes_explicit`).
- Streams back `AudioStreamReady`, `TranscriptionUpdate` (`text`, `is_final`), `AudioStreamComplete`, or `AudioStreamGoAway`.

### 2.2 Standalone TTS / Narration (Stubbed Externally) vs. Upstream Generative TTS
- **`LanguageServerService/StartNarration`**, **`SendNarrationTurn`**, and **`EndNarration`** define a streaming TTS/narration session (`NarrationReady { session_id }`, `NarrationAudioChunk { data, mime_type }`, `NarrationComplete`), backed internally by Gemini TTS/live narration (`gemini-3.1-flash-tts-preview`, `gemini-3.8-flash-tts`, `google.ai.generativelanguage.v1main.GenerativeService/GenerateSpeech`), **but are disabled in external builds** (`grpc-status: 12 UNIMPLEMENTED: narration is not available in external builds`; Mendel flags `enable-audio-generation` and `enable-swarm-narrator` are `disabled: true`).
- Consequently, **Antigravity Desktop has no standalone one-shot TTS endpoint** exposed on `LanguageServerService` for external apps; standalone UI voice reading in AntigravityFlow continues to rely cleanly on Edge Neural TTS (`edge_tts_service.py`) and local Windows `System.Speech` fallback (`offline_fallback.py`).

### 2.3 Real-Time Live Voice Call (`"Gemini Live"`-Style Talker + Thinker Architecture)
- **Client <-> Local `language_server.exe` (`/voice/ws`, subprotocol `jetski-voice-proto`)**:
  - Mic audio captured via AudioWorklet at **16,000 Hz mono int16 PCM** and wrapped in binary protobuf `exa.remote_agent_proxy_pb.VoiceClientMessage` (`mic_audio` with `mic_seq`).
  - Server streams back binary protobuf `exa.remote_agent_proxy_pb.VoiceServerMessage` containing **`voice_audio`** (**24,000 Hz mono int16 PCM**), **`clear_audio`** (instant barge-in ramp stop), **`voice_transcript`**, **`user_speech`**, **`audio_timing`**, **`snapshot`**, **`voice_chat`**, and **`status`** (`STARTING`, `LISTENING`, `RETRYING`, `STOPPING`, `FAILED`).
  - Available Hub UI voice personas (`Voice` enum & UI list): `Fola` (`VOICE_FOLA`), `Arlo` (`VOICE_ARLO`), `Cleo` (`VOICE_CLEO`), `Finn` (`VOICE_FINN`), `Gero` (`VOICE_GERO`), `Lora` (`VOICE_LORA`), `Neno` (`VOICE_NENO`), `Olin` (`VOICE_OLIN`), `Tari` (`VOICE_TARI`), and `Zephyr` (`VOICE_ZEPHYR`).
- **Local `language_server.exe` <-> Google Upstream (`JetskiRemoteAgentProxyService/StreamVoice` + `tunnel`)**:
  - `language_server.exe` (`voice.rapRelay`) relays `VoiceClientMessage`/`VoiceServerMessage` bidirectionally to upstream **`google.gca.aicode.v1main.JetskiRemoteAgentProxyService/StreamVoice`** (alongside live transcription via `StreamAudioTranscription` / `audiotranscribe`).
  - Upstream **Talker** (real-time conversational Gemini audio model) talks to **Thinker** (Cascade workspace agent) via **reverse RPC tunneling** (`VoiceServerMessage.language_server_call` -> `LanguageServerCall` methods `STREAM_AGENT_STATE_UPDATES`, `SEND_USER_CASCADE_MESSAGE`, `CANCEL_CASCADE_INVOCATION`, `HANDLE_CASCADE_USER_INTERACTION`, `GET_CASCADE_MODEL_CONFIG_DATA` -> local LS executes and replies via `VoiceClientMessage.language_server_reply`).
  - **Reuse in AntigravityFlow**: Live Voice Call connects via `ws://127.0.0.1:<httpPort>/voice/ws` (`Origin: http://...`) on `v2.43+` HTTP-only Hubs or `wss://127.0.0.1:<httpsPort>/voice/ws` (`Origin: https://...`) on legacy HTTPS Hubs, with `Sec-WebSocket-Protocol: jetski-voice-proto`. It is **not** a drop-in replacement for stateless single-utterance TTS (`StartNarration`), because `/voice/ws` runs an interactive conversational Talker agent bound to a Cascade trajectory.

### 2.4 Key Decoded Voice, Narration & Audio Message Schemas

#### `exa.language_server_pb.StartAudioTranscriptionRequest`
```protobuf
message exa.language_server_pb.StartAudioTranscriptionRequest {
  optional string mime_type = 1;
  optional string model = 2;
  optional string pre_cursor_text = 3;
  optional string post_cursor_text = 4;
  optional string cascade_id = 5;
  optional bool continuous = 6;
  repeated .exa.language_server_pb.AudioTranscriptionContext context = 7;
  repeated string language_codes = 8;
  optional bool language_codes_explicit = 9;
  optional int32 attempt = 10;
  optional int32 silence_duration_ms = 11;
}
```

#### `exa.language_server_pb.StreamAudioTranscriptionResponse`
```protobuf
message exa.language_server_pb.StreamAudioTranscriptionResponse {
  optional .exa.language_server_pb.AudioStreamReady ready = 1; // oneof message
  optional .exa.language_server_pb.TranscriptionUpdate transcription = 2; // oneof message
  optional .exa.language_server_pb.AudioStreamComplete complete = 3; // oneof message
  optional .exa.language_server_pb.AudioStreamGoAway go_away = 4; // oneof message
}
```

#### `exa.language_server_pb.SendAudioChunkRequest`
```protobuf
message exa.language_server_pb.SendAudioChunkRequest {
  optional string session_id = 1;
  optional bytes data = 2;
  optional uint32 sequence_number = 3;
}
```

#### `exa.language_server_pb.EndAudioSessionRequest`
```protobuf
message exa.language_server_pb.EndAudioSessionRequest {
  optional string session_id = 1;
  optional uint32 last_sequence_number = 2; // oneof _last_sequence_number
}
```

#### `exa.language_server_pb.StartNarrationRequest`
```protobuf
message exa.language_server_pb.StartNarrationRequest {
  optional string user_text = 1;
}
```

#### `exa.language_server_pb.StreamNarrationResponse`
```protobuf
message exa.language_server_pb.StreamNarrationResponse {
  optional .exa.language_server_pb.NarrationReady ready = 1; // oneof message
  optional .exa.language_server_pb.NarrationAudioChunk audio = 2; // oneof message
  optional .exa.language_server_pb.NarrationComplete complete = 3; // oneof message
}
```

#### `exa.language_server_pb.NarrationAudioChunk`
```protobuf
message exa.language_server_pb.NarrationAudioChunk {
  optional bytes data = 1;
  optional string mime_type = 2;
}
```

#### `exa.language_server_pb.SendNarrationTurnRequest`
```protobuf
message exa.language_server_pb.SendNarrationTurnRequest {
  optional string session_id = 1;
  optional string text = 2;
  optional string role = 3;
  optional bool turn_complete = 4;
}
```

#### `exa.language_server_pb.EndNarrationRequest`
```protobuf
message exa.language_server_pb.EndNarrationRequest {
  optional string session_id = 1;
}
```

#### `exa.language_server_pb.GetVoiceCallDebugRequest`
```protobuf
message exa.language_server_pb.GetVoiceCallDebugRequest {
  optional string cascade_id = 1;
}
```

#### `exa.language_server_pb.GetVoiceCallDebugResponse`
```protobuf
message exa.language_server_pb.GetVoiceCallDebugResponse {
  repeated .exa.language_server_pb.VoiceContextSnapshot sessions = 1;
}
```

#### `exa.language_server_pb.VoiceContextSnapshot`
```protobuf
message exa.language_server_pb.VoiceContextSnapshot {
  optional string session_id = 1;
  optional string interaction_id = 2;
  optional string recipe_id = 3;
  optional string variant_id = 4;
  optional string voice_name = 5;
  optional string actor_name = 6;
  optional int32 sample_rate = 7;
  optional .google.protobuf.Timestamp started_at = 8;
  optional .google.protobuf.Timestamp updated_at = 9;
  optional string system_instruction = 10;
  repeated .exa.language_server_pb.VoiceToolDeclaration tool_declarations = 11;
  repeated .exa.language_server_pb.VoicePromptTemplate prompt_templates = 12;
  repeated .exa.language_server_pb.VoiceContextEntry entries = 13;
  repeated .exa.language_server_pb.VoiceDebugEvent events = 14;
  optional .exa.language_server_pb.VoicePlaybackStats playback_stats = 15;
  optional string cascade_id = 17;
  optional int32 dropped_entries = 18;
}
```

#### `exa.remote_agent_proxy_pb.VoiceClientMessage`
```protobuf
message exa.remote_agent_proxy_pb.VoiceClientMessage {
  optional .exa.remote_agent_proxy_pb.VoiceClientMessage.Setup setup = 1; // oneof kind
  optional bytes mic_audio = 2; // oneof kind
  optional .exa.remote_agent_proxy_pb.VoiceClientMessage.SettingsUpdate settings_update = 3; // oneof kind
  optional .exa.remote_agent_proxy_pb.LanguageServerReply language_server_reply = 4; // oneof kind
  optional .exa.remote_agent_proxy_pb.VoiceClientMessage.UserTranscript user_transcript = 5; // oneof kind
  optional .exa.remote_agent_proxy_pb.AskQuestionProgress ask_question_progress = 6; // oneof kind
  optional int64 mic_seq = 7;
}
```

#### `exa.remote_agent_proxy_pb.VoiceClientMessage.Setup`
```protobuf
message exa.remote_agent_proxy_pb.VoiceClientMessage.Setup {
  optional string cascade_id = 1;
  optional string voice = 2;
  optional int32 sample_rate_hertz = 3;
  optional .exa.codeium_common_pb.Model plan_model = 4;
  optional double playback_speed = 5;
  optional bool sends_user_transcript = 6;
  optional .exa.codeium_common_pb.RuntimeEnvironment runtime_environment = 7;
  optional string client_version = 8;
  optional string language_server_version = 9;
  optional .exa.project_pb.BackendType backend = 10;
  optional string variant = 11;
  optional bool speak_progress = 12; // oneof _speak_progress
  repeated .exa.remote_agent_proxy_pb.VoiceClientMessage.AsrHint asr_hints = 13;
  optional .exa.remote_agent_proxy_pb.VoiceClientMessage.Setup.Drop drop = 14;
  optional string call_id = 15;
  optional bool hosted_on_proxy = 16;
  optional string agent_name = 20;
  optional string persona_instructions = 21;
  optional bool business_hybrid = 22;
}
```

#### `exa.remote_agent_proxy_pb.VoiceServerMessage`
```protobuf
message exa.remote_agent_proxy_pb.VoiceServerMessage {
  optional bytes voice_audio = 1; // oneof kind
  optional .exa.remote_agent_proxy_pb.VoiceServerMessage.SessionStatus status = 2; // oneof kind
  optional .exa.remote_agent_proxy_pb.LanguageServerCall language_server_call = 3; // oneof kind
  optional .exa.remote_agent_proxy_pb.VoiceEvent event = 4; // oneof kind
  optional .exa.jetski_cortex_pb.VoiceChat voice_chat = 5; // oneof kind
  optional .exa.language_server_pb.VoiceContextSnapshot snapshot = 6; // oneof kind
  optional .exa.remote_agent_proxy_pb.VoiceServerMessage.VoiceTranscript voice_transcript = 7; // oneof kind
  optional .exa.remote_agent_proxy_pb.VoiceServerMessage.UserSpeech user_speech = 8; // oneof kind
  optional .exa.remote_agent_proxy_pb.VoiceServerMessage.ClearAudio clear_audio = 9; // oneof kind
  optional .exa.remote_agent_proxy_pb.VoiceServerMessage.AudioTiming audio_timing = 10; // oneof kind
  optional .exa.remote_agent_proxy_pb.AskQuestionProgress ask_question_progress = 11; // oneof kind
  optional .exa.remote_agent_proxy_pb.VoiceServerMessage.AgentVoiceConversation agent_voice_conversation = 13; // oneof kind
  optional int64 ack_mic_seq = 12;
}
```

#### `exa.remote_agent_proxy_pb.VoiceServerMessage.SessionStatus`
```protobuf
message exa.remote_agent_proxy_pb.VoiceServerMessage.SessionStatus {
  optional .exa.remote_agent_proxy_pb.VoiceServerMessage.SessionStatus.State state = 1;
  optional .exa.remote_agent_proxy_pb.VoiceServerMessage.SessionStatus.FailureReason failure_reason = 2;
  optional string message = 3;
  optional int32 attempt = 4;
  optional int32 max_attempts = 5;
  optional string cascade_id = 6;
}
```

#### `exa.remote_agent_proxy_pb.LanguageServerCall`
```protobuf
message exa.remote_agent_proxy_pb.LanguageServerCall {
  optional int64 call_id = 1;
  optional .exa.remote_agent_proxy_pb.LanguageServerCall.Start start = 2; // oneof action
  optional .exa.remote_agent_proxy_pb.LanguageServerCall.Cancel cancel = 3; // oneof action
}
```

#### `exa.remote_agent_proxy_pb.LanguageServerReply`
```protobuf
message exa.remote_agent_proxy_pb.LanguageServerReply {
  optional int64 call_id = 1;
  optional bytes response = 2; // oneof reply
  optional .google.rpc.Status end = 3; // oneof reply
}
```

**`exa.remote_agent_proxy_pb.Voice` Enum**: `VOICE_UNSPECIFIED=0`, `VOICE_FOLA=1`, `VOICE_ARLO=2`, `VOICE_CLEO=3`, `VOICE_FINN=4`, `VOICE_GERO=5`, `VOICE_LORA=6`, `VOICE_NENO=7`, `VOICE_OLIN=8`, `VOICE_TARI=9`, `VOICE_ZEPHYR=10`

### 2.5 Key Decoded Unified Login & OAuth Schemas

#### `exa.language_server_pb.LoginRequest`
```protobuf
message exa.language_server_pb.LoginRequest {
  optional bool is_gcp_tos = 1;
  repeated string additional_scopes = 2;
  optional bool enable_business_login = 3;
  optional .exa.language_server_pb.WifLoginInfo wif_login_info = 4; // oneof _wif_login_info
  optional bool unified = 5;
}
```

#### `exa.language_server_pb.LoginResponse`
```protobuf
message exa.language_server_pb.LoginResponse {
  optional .exa.language_server_pb.AuthResult auth_result = 1;
}
```

#### `exa.language_server_pb.GetLoginSessionResponse`
```protobuf
message exa.language_server_pb.GetLoginSessionResponse {
  optional bool active = 1;
  optional string auth_url = 2;
  optional .exa.language_server_pb.LoginSessionMode mode = 3;
}
```

#### `exa.language_server_pb.SwitchLoginToAuthCodeRequest`
```protobuf
message exa.language_server_pb.SwitchLoginToAuthCodeRequest {
  optional bool open_browser = 1;
}
```

#### `exa.language_server_pb.SwitchLoginToAuthCodeResponse`
```protobuf
message exa.language_server_pb.SwitchLoginToAuthCodeResponse {
  optional bool active = 1;
  optional string auth_url = 2;
  optional .exa.language_server_pb.LoginSessionMode mode = 3;
}
```

#### `exa.language_server_pb.SubmitLoginAuthCodeRequest`
```protobuf
message exa.language_server_pb.SubmitLoginAuthCodeRequest {
  optional string code = 1;
}
```

#### `exa.language_server_pb.SubmitLoginAuthCodeResponse`
```protobuf
message exa.language_server_pb.SubmitLoginAuthCodeResponse {
  optional bool accepted = 1;
  optional string retry_error = 2;
}
```

#### `exa.language_server_pb.CancelLoginRequest`
```protobuf
message exa.language_server_pb.CancelLoginRequest {
}
```

**`exa.language_server_pb.LoginSessionMode` Enum**: `LOGIN_SESSION_MODE_UNSPECIFIED=0`, `LOGIN_SESSION_MODE_LOOPBACK=1`, `LOGIN_SESSION_MODE_AUTH_CODE=2`

---

## 3. Complete Extracted Service & RPC Index (42 Services, 1167 RPCs)

### `exa.language_server_pb.LanguageServerService` (435 methods)
- Source descriptor: `third_party/jetski/language_server_pb/language_server.proto`

- `AcknowledgeCascadeCodeEdit(.exa.language_server_pb.AcknowledgeCascadeCodeEditRequest) -> (.exa.language_server_pb.AcknowledgeCascadeCodeEditResponse)`
- `AcknowledgeCodeActionStep(.exa.language_server_pb.AcknowledgeCodeActionStepRequest) -> (.exa.language_server_pb.AcknowledgeCodeActionStepResponse)`
- `AddCustomMarketplace(.exa.language_server_pb.AddCustomMarketplaceRequest) -> (.exa.language_server_pb.AddCustomMarketplaceResponse)`
- `AddEnvironmentToProject(.exa.language_server_pb.AddEnvironmentToProjectRequest) -> (.exa.language_server_pb.AddEnvironmentToProjectResponse)`
- `AddTrackedWorkspace(.exa.language_server_pb.AddTrackedWorkspaceRequest) -> (.exa.language_server_pb.AddTrackedWorkspaceResponse)`
- `AppendAgentRemoteSessionMessage(.exa.language_server_pb.AppendAgentRemoteSessionMessageRequest) -> (.exa.language_server_pb.AppendAgentRemoteSessionMessageResponse)`
- `ApplyUpdate(.exa.language_server_pb.ApplyUpdateRequest) -> (.exa.language_server_pb.ApplyUpdateResponse)`
- `AuthLogout(.exa.language_server_pb.AuthLogoutRequest) -> (.exa.language_server_pb.AuthLogoutResponse)`
- `BrowserValidateCascadeOrCancelOverlay(.exa.language_server_pb.BrowserValidateCascadeOrCancelOverlayRequest) -> (.exa.language_server_pb.BrowserValidateCascadeOrCancelOverlayResponse)`
- `CallMcpAppTool(.exa.language_server_pb.CallMcpAppToolRequest) -> (.exa.language_server_pb.CallMcpAppToolResponse)`
- `CancelAgentRemoteSessionMessage(.exa.language_server_pb.CancelAgentRemoteSessionMessageRequest) -> (.exa.language_server_pb.CancelAgentRemoteSessionMessageResponse)`
- `CancelAgentTurn(.exa.language_server_pb.CancelAgentTurnRequest) -> (.exa.language_server_pb.CancelAgentTurnResponse)`
- `CancelCascadeInvocation(.exa.language_server_pb.CancelCascadeInvocationRequest) -> (.exa.language_server_pb.CancelCascadeInvocationResponse)`
- `CancelCascadeSteps(.exa.language_server_pb.CancelCascadeStepsRequest) -> (.exa.language_server_pb.CancelCascadeStepsResponse)`
- `CancelLogin(.exa.language_server_pb.CancelLoginRequest) -> (.exa.language_server_pb.CancelLoginResponse)`
- `CaptureConsoleLogs(.exa.language_server_pb.CaptureConsoleLogsRequest) -> (.exa.language_server_pb.CaptureConsoleLogsResponse)`
- `CaptureScreenshot(.exa.language_server_pb.CaptureScreenshotRequest) -> (.exa.language_server_pb.CaptureScreenshotResponse)`
- `CheckDevToolsActivePort(.exa.language_server_pb.CheckDevToolsActivePortRequest) -> (.exa.language_server_pb.CheckDevToolsActivePortResponse)`
- `CheckoutCommit(.exa.language_server_pb.CheckoutCommitRequest) -> (.exa.language_server_pb.CheckoutCommitResponse)`
- `CheckoutWorktree(.exa.language_server_pb.CheckoutWorktreeRequest) -> (.exa.language_server_pb.CheckoutWorktreeResponse)`
- `ClaimBankedQuotaReset(.exa.language_server_pb.ClaimBankedQuotaResetRequest) -> (.exa.language_server_pb.ClaimBankedQuotaResetResponse)`
- `ClearNativeMemories(.exa.language_server_pb.ClearNativeMemoriesRequest) -> (.exa.language_server_pb.ClearNativeMemoriesResponse)`
- `CloneGitHubRepo(.exa.language_server_pb.CloneGitHubRepoRequest) -> (.exa.language_server_pb.CloneGitHubRepoResponse)`
- `CloseTerminal(.exa.language_server_pb.CloseTerminalRequest) -> (.exa.language_server_pb.CloseTerminalResponse)`
- `CogCommit(.exa.language_server_pb.CogCommitRequest) -> (.exa.language_server_pb.CogCommitResponse)`
- `CogSquash(.exa.language_server_pb.CogSquashRequest) -> (.exa.language_server_pb.CogSquashResponse)`
- `CogSync(.exa.language_server_pb.CogSyncRequest) -> (.exa.language_server_pb.CogSyncResponse)`
- `CogUpload(.exa.language_server_pb.CogUploadRequest) -> (.exa.language_server_pb.CogUploadResponse)`
- `CompleteMcpOAuth(.exa.language_server_pb.CompleteMcpOAuthRequest) -> (.exa.language_server_pb.CompleteMcpOAuthResponse)`
- `ConvertTrajectoryToMarkdown(.exa.language_server_pb.ConvertTrajectoryToMarkdownRequest) -> (.exa.language_server_pb.ConvertTrajectoryToMarkdownResponse)`
- `CopyBuiltinWorkflowToWorkspace(.exa.language_server_pb.CopyBuiltinWorkflowToWorkspaceRequest) -> (.exa.language_server_pb.CopyBuiltinWorkflowToWorkspaceResponse)`
- `CreateAgentDirectory(.exa.language_server_pb.CreateAgentDirectoryRequest) -> (.exa.language_server_pb.CreateAgentDirectoryResponse)`
- `CreateAgentFeedView(.exa.language_server_pb.CreateAgentFeedViewRequest) -> (.exa.language_server_pb.CreateAgentFeedViewResponse)`
- `CreateAgentRemoteSession(.exa.language_server_pb.CreateAgentRemoteSessionRequest) -> (.exa.language_server_pb.CreateAgentRemoteSessionResponse)`
- `CreateCitcWorkspace(.exa.language_server_pb.CreateCitcWorkspaceRequest) -> (.exa.language_server_pb.CreateCitcWorkspaceResponse)`
- `CreateCustomizationFile(.exa.language_server_pb.CreateCustomizationFileRequest) -> (.exa.language_server_pb.CreateCustomizationFileResponse)`
- `CreateDebugBundle(.exa.language_server_pb.CreateDebugBundleRequest) -> (.exa.language_server_pb.CreateDebugBundleResponse)`
- `CreateDirectory(.exa.language_server_pb.CreateDirectoryRequest) -> (.exa.language_server_pb.CreateDirectoryResponse)`
- `CreateMagicProject(.exa.language_server_pb.CreateMagicProjectRequest) -> (.exa.language_server_pb.CreateMagicProjectResponse)`
- `CreateProject(.exa.language_server_pb.CreateProjectRequest) -> (.exa.language_server_pb.CreateProjectResponse)`
- `CreateRemoteAgent(.exa.language_server_pb.CreateRemoteAgentRequest) -> (.exa.language_server_pb.CreateRemoteAgentResponse)`
- `CreateScratchProjectFolder(.exa.language_server_pb.CreateScratchProjectFolderRequest) -> (.exa.language_server_pb.CreateScratchProjectFolderResponse)`
- `CreateTerminal(.exa.language_server_pb.CreateTerminalRequest) -> (.exa.language_server_pb.CreateTerminalResponse)`
- `CreateTrajectoryShare(.exa.language_server_pb.CreateTrajectoryShareRequest) -> (.exa.language_server_pb.CreateTrajectoryShareResponse)`
- `CreateTrigger(.exa.language_server_pb.CreateTriggerRequest) -> (.exa.language_server_pb.CreateTriggerResponse)`
- `CreateWorktree(.exa.language_server_pb.CreateWorktreeRequest) -> (.exa.language_server_pb.CreateWorktreeResponse)`
- `DeleteAgent(.exa.language_server_pb.DeleteAgentRequest) -> (.exa.language_server_pb.DeleteAgentResponse)`
- `DeleteAgentFeedView(.exa.language_server_pb.DeleteAgentFeedViewRequest) -> (.exa.language_server_pb.DeleteAgentFeedViewResponse)`
- `DeleteAgentFile(.exa.language_server_pb.DeleteAgentFileRequest) -> (.exa.language_server_pb.DeleteAgentFileResponse)`
- `DeleteAgentMessage(.exa.language_server_pb.DeleteAgentMessageRequest) -> (.exa.language_server_pb.DeleteAgentMessageResponse)`
- `DeleteAllUserData(.exa.language_server_pb.DeleteAllUserDataRequest) -> (.exa.language_server_pb.DeleteAllUserDataResponse)`
- `DeleteCascadeTrajectory(.exa.language_server_pb.DeleteCascadeTrajectoryRequest) -> (.exa.language_server_pb.DeleteCascadeTrajectoryResponse)`
- `DeleteFileOrDirectory(.exa.language_server_pb.DeleteFileOrDirectoryRequest) -> (.exa.language_server_pb.DeleteFileOrDirectoryResponse)`
- `DeleteMediaArtifact(.exa.language_server_pb.DeleteMediaArtifactRequest) -> (.exa.language_server_pb.DeleteMediaArtifactResponse)`
- `DeleteNativeMemory(.exa.language_server_pb.DeleteNativeMemoryRequest) -> (.exa.language_server_pb.DeleteNativeMemoryResponse)`
- `DeletePlugin(.exa.language_server_pb.DeletePluginRequest) -> (.exa.language_server_pb.DeletePluginResponse)`
- `DeleteProject(.exa.language_server_pb.DeleteProjectRequest) -> (.exa.language_server_pb.DeleteProjectResponse)`
- `DeleteQueuedUserInputStep(.exa.language_server_pb.DeleteQueuedUserInputStepRequest) -> (.exa.language_server_pb.DeleteQueuedUserInputStepResponse)`
- `DeleteRemoteSkill(.exa.language_server_pb.DeleteRemoteSkillRequest) -> (.exa.language_server_pb.DeleteRemoteSkillResponse)`
- `DeleteRemoteUserCredential(.exa.language_server_pb.DeleteRemoteUserCredentialRequest) -> (.exa.language_server_pb.DeleteRemoteUserCredentialResponse)`
- `DeleteSkill(.exa.language_server_pb.DeleteSkillRequest) -> (.exa.language_server_pb.DeleteSkillResponse)`
- `DeleteTrigger(.exa.language_server_pb.DeleteTriggerRequest) -> (.exa.language_server_pb.DeleteTriggerResponse)`
- `DeleteWorktree(.exa.language_server_pb.DeleteWorktreeRequest) -> (.exa.language_server_pb.DeleteWorktreeResponse)`
- `DetectBattleModeAutoTrigger(.exa.language_server_pb.DetectBattleModeAutoTriggerRequest) -> (.exa.language_server_pb.DetectBattleModeAutoTriggerResponse)`
- `DetectExternalAgentMigrations(.exa.language_server_pb.DetectExternalAgentMigrationsRequest) -> (.exa.language_server_pb.DetectExternalAgentMigrationsResponse)`
- `DisableAgent(.exa.language_server_pb.DisableAgentRequest) -> (.exa.language_server_pb.DisableAgentResponse)`
- `DiscardFileChanges(.exa.language_server_pb.DiscardFileChangesRequest) -> (.exa.language_server_pb.DiscardFileChangesResponse)`
- `DisconnectMcpOAuth(.exa.language_server_pb.DisconnectMcpOAuthRequest) -> (.exa.language_server_pb.DisconnectMcpOAuthResponse)`
- `DisconnectRemoteControlSession(.exa.language_server_pb.DisconnectRemoteControlSessionRequest) -> (.exa.language_server_pb.DisconnectRemoteControlSessionResponse)`
- `DisconnectRemotePlugin(.exa.language_server_pb.DisconnectRemotePluginRequest) -> (.exa.language_server_pb.DisconnectRemotePluginResponse)`
- `DismissMarketplacePluginUpdates(.exa.language_server_pb.DismissMarketplacePluginUpdatesRequest) -> (.exa.language_server_pb.DismissMarketplacePluginUpdatesResponse)`
- `DismissNuxEvent(.exa.language_server_pb.DismissNuxEventRequest) -> (.exa.language_server_pb.DismissNuxEventResponse)`
- `DownloadBuildWithGooglePlugin(.exa.language_server_pb.DownloadBuildWithGooglePluginRequest) -> (.exa.language_server_pb.DownloadBuildWithGooglePluginResponse)`
- `DumpFlightRecorder(.exa.language_server_pb.DumpFlightRecorderRequest) -> (.exa.language_server_pb.DumpFlightRecorderResponse)`
- `DumpPprof(.exa.language_server_pb.DumpPprofRequest) -> (.exa.language_server_pb.DumpPprofResponse)`
- `EliminateBattleModeArm(.exa.language_server_pb.EliminateBattleModeArmRequest) -> (.exa.language_server_pb.EliminateBattleModeArmResponse)`
- `EnableAgent(.exa.language_server_pb.EnableAgentRequest) -> (.exa.language_server_pb.EnableAgentResponse)`
- `EndAudioSession(.exa.language_server_pb.EndAudioSessionRequest) -> (.exa.language_server_pb.EndAudioSessionResponse)`
- `EndBattleMode(.exa.language_server_pb.EndBattleModeRequest) -> (.exa.language_server_pb.EndBattleModeResponse)`
- `EndNarration(.exa.language_server_pb.EndNarrationRequest) -> (.exa.language_server_pb.EndNarrationResponse)`
- `Exit(.exa.language_server_pb.ExitRequest) -> (.exa.language_server_pb.ExitResponse)`
- `FetchAdminControls(.exa.language_server_pb.FetchAdminControlsRequest) -> (.exa.language_server_pb.FetchAdminControlsResponse)`
- `FetchSandboxPort(.exa.language_server_pb.FetchSandboxPortRequest) -> (.exa.language_server_pb.FetchSandboxPortResponse)`
- `FetchUserInfo(.exa.language_server_pb.FetchUserInfoRequest) -> (.exa.language_server_pb.FetchUserInfoResponse)`
- `FigAmend(.exa.language_server_pb.FigAmendRequest) -> (.exa.language_server_pb.FigAmendResponse)`
- `FigCommit(.exa.language_server_pb.FigCommitRequest) -> (.exa.language_server_pb.FigCommitResponse)`
- `FigSync(.exa.language_server_pb.FigSyncRequest) -> (.exa.language_server_pb.FigSyncResponse)`
- `FigUpload(.exa.language_server_pb.FigUploadRequest) -> (.exa.language_server_pb.FigUploadResponse)`
- `FocusUserPage(.exa.language_server_pb.FocusUserPageRequest) -> (.exa.language_server_pb.FocusUserPageResponse)`
- `ForceStopCascadeTree(.exa.language_server_pb.ForceStopCascadeTreeRequest) -> (.exa.language_server_pb.ForceStopCascadeTreeResponse)`
- `ForkConversation(.exa.language_server_pb.ForkConversationRequest) -> (.exa.language_server_pb.ForkConversationResponse)`
- `FulfillAgentBrowserRequest(.exa.language_server_pb.FulfillAgentBrowserRequestRequest) -> (.exa.language_server_pb.FulfillAgentBrowserRequestResponse)`
- `GenerateAgentAvatars(.exa.language_server_pb.GenerateAgentAvatarsRequest) -> (.exa.language_server_pb.GenerateAgentAvatarsResponse)`
- `GenerateCommitMessage(.exa.language_server_pb.GenerateCommitMessageRequest) -> (.exa.language_server_pb.GenerateCommitMessageResponse)`
- `GenerateEnvironmentName(.exa.language_server_pb.GenerateEnvironmentNameRequest) -> (.exa.language_server_pb.GenerateEnvironmentNameResponse)`
- `GenerateSkillInstallationCL(.exa.language_server_pb.GenerateSkillInstallationCLRequest) -> (.exa.language_server_pb.GenerateSkillInstallationCLResponse)`
- `GetAgent(.exa.language_server_pb.GetAgentRequest) -> (.exa.language_server_pb.GetAgentResponse)`
- `GetAgentConfig(.exa.language_server_pb.GetAgentConfigRequest) -> (.exa.language_server_pb.GetAgentConfigResponse)`
- `GetAgentRemoteSession(.exa.language_server_pb.GetAgentRemoteSessionRequest) -> (.exa.language_server_pb.GetAgentRemoteSessionResponse)`
- `GetAgentRemoteSessionAttachment(.exa.language_server_pb.GetAgentRemoteSessionAttachmentRequest) -> (.exa.language_server_pb.GetAgentRemoteSessionAttachmentResponse)`
- `GetAgentRemoteSessionPresence(.exa.language_server_pb.GetAgentRemoteSessionPresenceRequest) -> (.exa.language_server_pb.GetAgentRemoteSessionPresenceResponse)`
- `GetAgentRemoteSessionReadReceipts(.exa.language_server_pb.GetAgentRemoteSessionReadReceiptsRequest) -> (.exa.language_server_pb.GetAgentRemoteSessionReadReceiptsResponse)`
- `GetAgentRemoteSessionUnreadStates(.exa.language_server_pb.GetAgentRemoteSessionUnreadStatesRequest) -> (.exa.language_server_pb.GetAgentRemoteSessionUnreadStatesResponse)`
- `GetAgentScripts(.exa.language_server_pb.GetAgentScriptsRequest) -> (.exa.language_server_pb.GetAgentScriptsResponse)`
- `GetAgentTeamMetadata(.exa.language_server_pb.GetAgentTeamMetadataRequest) -> (.exa.language_server_pb.GetAgentTeamMetadataResponse)`
- `GetAllCascadeTrajectories(.exa.language_server_pb.GetAllCascadeTrajectoriesRequest) -> (.exa.language_server_pb.GetAllCascadeTrajectoriesResponse)`
- `GetAllPlugins(.exa.language_server_pb.GetAllPluginsRequest) -> (.exa.language_server_pb.GetAllPluginsResponse)`
- `GetAllRules(.exa.language_server_pb.GetAllRulesRequest) -> (.exa.language_server_pb.GetAllRulesResponse)`
- `GetAllSkills(.exa.language_server_pb.GetAllSkillsRequest) -> (.exa.language_server_pb.GetAllSkillsResponse)`
- `GetAllWorkflows(.exa.language_server_pb.GetAllWorkflowsRequest) -> (.exa.language_server_pb.GetAllWorkflowsResponse)`
- `GetArtifactSnapshots(.exa.language_server_pb.GetArtifactSnapshotsRequest) -> (.exa.language_server_pb.GetArtifactSnapshotsResponse)`
- `GetAuthStatus(.exa.language_server_pb.GetAuthStatusRequest) -> (.exa.language_server_pb.GetAuthStatusResponse)`
- `GetAvailableCascadePlugins(.exa.language_server_pb.GetAvailableCascadePluginsRequest) -> (.exa.language_server_pb.GetAvailableCascadePluginsResponse)`
- `GetAvailableModels(.exa.language_server_pb.GetAvailableModelsRequest) -> (.exa.language_server_pb.GetAvailableModelsResponse)`
- `GetBattleWorktreeDiff(.exa.language_server_pb.GetBattleWorktreeDiffRequest) -> (.exa.language_server_pb.GetBattleWorktreeDiffResponse)`
- `GetBuildWithGooglePlugins(.exa.language_server_pb.GetBuildWithGooglePluginsRequest) -> (.exa.language_server_pb.GetBuildWithGooglePluginsResponse)`
- `GetCapabilities(.exa.language_server_pb.GetCapabilitiesRequest) -> (.exa.language_server_pb.GetCapabilitiesResponse)`
- `GetCascadeModelConfigData(.exa.language_server_pb.GetCascadeModelConfigDataRequest) -> (.exa.codeium_common_pb.CascadeModelConfigData)`
- `GetCascadeNuxes(.exa.language_server_pb.GetCascadeNuxesRequest) -> (.exa.language_server_pb.GetCascadeNuxesResponse)`
- `GetCascadePluginById(.exa.language_server_pb.GetCascadePluginByIdRequest) -> (.exa.language_server_pb.GetCascadePluginByIdResponse)`
- `GetCascadeTrajectory(.exa.language_server_pb.GetCascadeTrajectoryRequest) -> (.exa.language_server_pb.GetCascadeTrajectoryResponse)`
- `GetCascadeTrajectoryExecutorMetadatas(.exa.language_server_pb.GetCascadeTrajectoryExecutorMetadatasRequest) -> (.exa.language_server_pb.GetCascadeTrajectoryExecutorMetadatasResponse)`
- `GetCascadeTrajectoryGeneratorMetadata(.exa.language_server_pb.GetCascadeTrajectoryGeneratorMetadataRequest) -> (.exa.language_server_pb.GetCascadeTrajectoryGeneratorMetadataResponse)`
- `GetCascadeTrajectorySteps(.exa.language_server_pb.GetCascadeTrajectoryStepsRequest) -> (.exa.language_server_pb.GetCascadeTrajectoryStepsResponse)`
- `GetChangelistStatus(.exa.language_server_pb.GetChangelistStatusRequest) -> (.exa.language_server_pb.GetChangelistStatusResponse)`
- `GetChangelog(.exa.language_server_pb.GetChangelogRequest) -> (.exa.language_server_pb.GetChangelogResponse)`
- `GetChapterTitles(.exa.language_server_pb.GetChapterTitlesRequest) -> (.exa.language_server_pb.GetChapterTitlesResponse)`
- `GetChatskiNotificationCount(.exa.language_server_pb.GetChatskiNotificationCountRequest) -> (.exa.language_server_pb.GetChatskiNotificationCountResponse)`
- `GetClientStorageItems(.exa.language_server_pb.GetClientStorageItemsRequest) -> (.exa.language_server_pb.GetClientStorageItemsResponse)`
- `GetCodeActionDiff(.exa.language_server_pb.GetCodeActionDiffRequest) -> (.exa.language_server_pb.GetCodeActionDiffResponse)`
- `GetCodeFrequencyForRepo(.exa.language_server_pb.GetCodeFrequencyForRepoRequest) -> (.exa.language_server_pb.GetCodeFrequencyForRepoResponse)`
- `GetCodeValidationStates(.exa.language_server_pb.GetCodeValidationStatesRequest) -> (.exa.language_server_pb.GetCodeValidationStatesResponse)`
- `GetCommitDetails(.exa.language_server_pb.GetCommitDetailsRequest) -> (.exa.language_server_pb.GetCommitDetailsResponse)`
- `GetContribVariants(.exa.language_server_pb.GetContribVariantsRequest) -> (.exa.language_server_pb.GetContribVariantsResponse)`
- `GetConversationMetadata(.exa.language_server_pb.GetConversationMetadataRequest) -> (.exa.language_server_pb.GetConversationMetadataResponse)`
- `GetConversationSidecarLogs(.exa.language_server_pb.GetConversationSidecarLogsRequest) -> (.exa.language_server_pb.GetConversationSidecarLogsResponse)`
- `GetCustomizationStates(.exa.language_server_pb.GetCustomizationStatesRequest) -> (.exa.language_server_pb.GetCustomizationStatesResponse)`
- `GetDebugDiagnostics(.exa.language_server_pb.GetDebugDiagnosticsRequest) -> (.exa.language_server_pb.GetDebugDiagnosticsResponse)`
- `GetDefaultProjectDir(.exa.language_server_pb.GetDefaultProjectDirRequest) -> (.exa.language_server_pb.GetDefaultProjectDirResponse)`
- `GetDefinition(.exa.language_server_pb.GetDefinitionRequest) -> (.exa.language_server_pb.GetDefinitionResponse)`
- `GetFeedPost(.exa.language_server_pb.GetFeedPostRequest) -> (.exa.language_server_pb.GetFeedPostResponse)`
- `GetGeminiApiKeyStatus(.exa.language_server_pb.GetGeminiApiKeyStatusRequest) -> (.exa.language_server_pb.GetGeminiApiKeyStatusResponse)`
- `GetGerritChangeStatus(.exa.language_server_pb.GetGerritChangeStatusRequest) -> (.exa.language_server_pb.GetGerritChangeStatusResponse)`
- `GetGitHubPullRequests(.exa.language_server_pb.GetGitHubPullRequestsRequest) -> (.exa.language_server_pb.GetGitHubPullRequestsResponse)`
- `GetGoogleChatLinkInfo(.exa.language_server_pb.GetGoogleChatLinkInfoRequest) -> (.exa.language_server_pb.GetGoogleChatLinkInfoResponse)`
- `GetGrantedScopes(.exa.language_server_pb.GetGrantedScopesRequest) -> (.exa.language_server_pb.GetGrantedScopesResponse)`
- `GetHover(.exa.language_server_pb.GetHoverRequest) -> (.exa.language_server_pb.GetHoverResponse)`
- `GetHubOAuthAccessToken(.exa.language_server_pb.GetHubOAuthAccessTokenRequest) -> (.exa.language_server_pb.GetHubOAuthAccessTokenResponse)`
- `GetInputCompletion(.exa.language_server_pb.GetInputCompletionRequest) -> (.exa.language_server_pb.GetInputCompletionResponse)`
- `GetJJWorktrees(.exa.language_server_pb.GetJJWorktreesRequest) -> (.exa.language_server_pb.GetJJWorktreesResponse)`
- `GetLoadCodeAssist(.exa.language_server_pb.GetLoadCodeAssistRequest) -> (.exa.language_server_pb.GetLoadCodeAssistResponse)`
- `GetLocalMachineBridgeStatus(.exa.language_server_pb.GetLocalMachineBridgeStatusRequest) -> (.exa.language_server_pb.GetLocalMachineBridgeStatusResponse)`
- `GetLocalUserInfo(.exa.language_server_pb.GetLocalUserInfoRequest) -> (.exa.language_server_pb.GetLocalUserInfoResponse)`
- `GetLoginSession(.exa.language_server_pb.GetLoginSessionRequest) -> (.exa.language_server_pb.GetLoginSessionResponse)`
- `GetMarketplaceBundles(.exa.language_server_pb.GetMarketplaceBundlesRequest) -> (.exa.language_server_pb.GetMarketplaceBundlesResponse)`
- `GetMarketplaceCustomization(.exa.language_server_pb.GetMarketplaceCustomizationRequest) -> (.exa.language_server_pb.GetMarketplaceCustomizationResponse)`
- `GetMarketplaceFeatured(.exa.language_server_pb.GetMarketplaceFeaturedRequest) -> (.exa.language_server_pb.GetMarketplaceFeaturedResponse)`
- `GetMarketplacePluginUpdates(.exa.language_server_pb.GetMarketplacePluginUpdatesRequest) -> (.exa.language_server_pb.GetMarketplacePluginUpdatesResponse)`
- `GetMatchingContextScopeItems(.exa.language_server_pb.GetMatchingContextScopeItemsRequest) -> (.exa.language_server_pb.GetMatchingContextScopeItemsResponse)`
- `GetMcpAppResource(.exa.language_server_pb.GetMcpAppResourceRequest) -> (.exa.language_server_pb.GetMcpAppResourceResponse)`
- `GetMcpPrompt(.exa.language_server_pb.GetMcpPromptRequest) -> (.exa.language_server_pb.GetMcpPromptResponse)`
- `GetMcpServerStates(.exa.language_server_pb.GetMcpServerStatesRequest) -> (.exa.language_server_pb.GetMcpServerStatesResponse)`
- `GetMendelFlags(.exa.language_server_pb.GetMendelFlagsRequest) -> (.exa.language_server_pb.GetMendelFlagsResponse)`
- `GetModelResponse(.exa.language_server_pb.GetModelResponseRequest) -> (.exa.language_server_pb.GetModelResponseResponse)`
- `GetNativeMemory(.exa.language_server_pb.GetNativeMemoryRequest) -> (.exa.language_server_pb.GetNativeMemoryResponse)`
- `GetOnboardingPersonas(.exa.language_server_pb.GetOnboardingPersonasRequest) -> (.exa.language_server_pb.GetOnboardingPersonasResponse)`
- `GetOperation(.exa.language_server_pb.GetOperationRequest) -> (.exa.language_server_pb.GetOperationResponse)`
- `GetPermissionSettings(.exa.language_server_pb.GetPermissionSettingsRequest) -> (.exa.language_server_pb.GetPermissionSettingsResponse)`
- `GetPlugin(.exa.language_server_pb.GetPluginRequest) -> (.exa.language_server_pb.GetPluginResponse)`
- `GetProfileData(.exa.language_server_pb.GetProfileDataRequest) -> (.exa.language_server_pb.GetProfileDataResponse)`
- `GetProjectTrustStatus(.exa.language_server_pb.GetProjectTrustStatusRequest) -> (.exa.language_server_pb.GetProjectTrustStatusResponse)`
- `GetReferences(.exa.language_server_pb.GetReferencesRequest) -> (.exa.language_server_pb.GetReferencesResponse)`
- `GetRemoteControlInfo(.exa.language_server_pb.GetRemoteControlInfoRequest) -> (.exa.language_server_pb.GetRemoteControlInfoResponse)`
- `GetRemotePluginAccessToken(.exa.language_server_pb.GetRemotePluginAccessTokenRequest) -> (.exa.language_server_pb.GetRemotePluginAccessTokenResponse)`
- `GetRemoteUserCredentialsConfig(.exa.language_server_pb.GetRemoteUserCredentialsConfigRequest) -> (.exa.language_server_pb.GetRemoteUserCredentialsConfigResponse)`
- `GetRepoInfos(.exa.language_server_pb.GetRepoInfosRequest) -> (.exa.language_server_pb.GetRepoInfosResponse)`
- `GetRevertPreview(.exa.language_server_pb.GetRevertPreviewRequest) -> (.exa.language_server_pb.GetRevertPreviewResponse)`
- `GetServerConfiguration(.exa.language_server_pb.GetServerConfigurationRequest) -> (.exa.language_server_pb.GetServerConfigurationResponse)`
- `GetSidecarEvents(.exa.language_server_pb.GetSidecarEventsRequest) -> (.exa.language_server_pb.GetSidecarEventsResponse)`
- `GetSidecarLogs(.exa.language_server_pb.GetSidecarLogsRequest) -> (stream .exa.language_server_pb.GetSidecarLogsResponse)`
- `GetSidecars(.exa.language_server_pb.GetSidecarsRequest) -> (.exa.language_server_pb.GetSidecarsResponse)`
- `GetSlashCommands(.exa.language_server_pb.GetSlashCommandsRequest) -> (.exa.language_server_pb.GetSlashCommandsResponse)`
- `GetStandaloneDir(.exa.language_server_pb.GetStandaloneDirRequest) -> (.exa.language_server_pb.GetStandaloneDirResponse)`
- `GetStatus(.exa.language_server_pb.GetStatusRequest) -> (.exa.language_server_pb.GetStatusResponse)`
- `GetSuggestedUserInput(.exa.language_server_pb.GetSuggestedUserInputRequest) -> (.exa.language_server_pb.GetSuggestedUserInputResponse)`
- `GetTokenBase(.exa.language_server_pb.GetTokenBaseRequest) -> (.exa.language_server_pb.GetTokenBaseResponse)`
- `GetTrajectoryFileDiffs(.exa.language_server_pb.GetTrajectoryFileDiffsRequest) -> (.exa.language_server_pb.GetTrajectoryFileDiffsResponse)`
- `GetTrajectoryTurns(.exa.language_server_pb.GetTrajectoryTurnsRequest) -> (.exa.language_server_pb.GetTrajectoryTurnsResponse)`
- `GetTurnDiff(.exa.language_server_pb.GetTurnDiffRequest) -> (.exa.language_server_pb.GetTurnDiffResponse)`
- `GetUpdateStatus(.exa.language_server_pb.GetUpdateStatusRequest) -> (.exa.language_server_pb.GetUpdateStatusResponse)`
- `GetUserDataDeletionStatus(.exa.language_server_pb.GetUserDataDeletionStatusRequest) -> (.exa.language_server_pb.GetUserDataDeletionStatusResponse)`
- `GetUserQuotaSummary(.exa.language_server_pb.GetUserQuotaSummaryRequest) -> (.exa.language_server_pb.GetUserQuotaSummaryResponse)`
- `GetUserSettings(.exa.language_server_pb.GetUserSettingsRequest) -> (.exa.language_server_pb.GetUserSettingsResponse)`
- `GetUserStatus(.exa.language_server_pb.GetUserStatusRequest) -> (.exa.language_server_pb.GetUserStatusResponse)`
- `GetUserTrajectoryDebug(.exa.language_server_pb.GetUserTrajectoryDebugRequest) -> (.exa.language_server_pb.GetUserTrajectoryDebugResponse)`
- `GetVersionControlFileContent(.exa.language_server_pb.GetVersionControlFileContentRequest) -> (.exa.language_server_pb.GetVersionControlFileContentResponse)`
- `GetVoiceCallDebug(.exa.language_server_pb.GetVoiceCallDebugRequest) -> (.exa.language_server_pb.GetVoiceCallDebugResponse)`
- `GetWorkingDirectories(.exa.language_server_pb.GetWorkingDirectoriesRequest) -> (.exa.language_server_pb.GetWorkingDirectoriesResponse)`
- `GetWorkspaceChangelists(.exa.language_server_pb.GetWorkspaceChangelistsRequest) -> (.exa.language_server_pb.GetWorkspaceChangelistsResponse)`
- `GetWorkspaceInfos(.exa.language_server_pb.GetWorkspaceInfosRequest) -> (.exa.language_server_pb.GetWorkspaceInfosResponse)`
- `GetWorktreeDiff(.exa.language_server_pb.GetWorktreeDiffRequest) -> (.exa.language_server_pb.GetWorktreeDiffResponse)`
- `GitCommit(.exa.language_server_pb.GitCommitRequest) -> (.exa.language_server_pb.GitCommitResponse)`
- `GitDiscard(.exa.language_server_pb.GitDiscardRequest) -> (.exa.language_server_pb.GitDiscardResponse)`
- `GitPush(.exa.language_server_pb.GitPushRequest) -> (.exa.language_server_pb.GitPushResponse)`
- `GitStage(.exa.language_server_pb.GitStageRequest) -> (.exa.language_server_pb.GitStageResponse)`
- `GitUnstage(.exa.language_server_pb.GitUnstageRequest) -> (.exa.language_server_pb.GitUnstageResponse)`
- `HandleCascadeUserInteraction(.exa.language_server_pb.HandleCascadeUserInteractionRequest) -> (.exa.language_server_pb.HandleCascadeUserInteractionResponse)`
- `HandleScreenRecording(.exa.language_server_pb.HandleScreenRecordingRequest) -> (.exa.language_server_pb.HandleScreenRecordingResponse)`
- `HandleStreamingCommand(.exa.language_server_pb.HandleStreamingCommandRequest) -> (stream .exa.language_server_pb.HandleStreamingCommandResponse)`
- `HasAuthToken(.exa.language_server_pb.HasAuthTokenRequest) -> (.exa.language_server_pb.HasAuthTokenResponse)`
- `Heartbeat(.exa.language_server_pb.HeartbeatRequest) -> (.exa.language_server_pb.HeartbeatResponse)`
- `ImportExternalAgentMigrations(.exa.language_server_pb.ImportExternalAgentMigrationsRequest) -> (.exa.language_server_pb.ImportExternalAgentMigrationsResponse)`
- `ImportProjectFromUrl(.exa.language_server_pb.ImportProjectFromUrlRequest) -> (.exa.language_server_pb.ImportProjectFromUrlResponse)`
- `IncludeBundleMember(.exa.language_server_pb.IncludeBundleMemberRequest) -> (.exa.language_server_pb.IncludeBundleMemberResponse)`
- `InitializeCascadePanelState(.exa.language_server_pb.InitializeCascadePanelStateRequest) -> (.exa.language_server_pb.InitializeCascadePanelStateResponse)`
- `InstallCascadePlugin(.exa.language_server_pb.InstallCascadePluginRequest) -> (.exa.language_server_pb.InstallCascadePluginResponse)`
- `InstallCustomization(.exa.language_server_pb.InstallCustomizationRequest) -> (.exa.language_server_pb.InstallCustomizationResponse)`
- `JetboxDeleteSummary(.exa.language_server_pb.JetboxDeleteSummaryRequest) -> (.exa.language_server_pb.JetboxDeleteSummaryResponse)`
- `JetboxReadAppState(.exa.language_server_pb.JetboxReadAppStateRequest) -> (.exa.language_server_pb.JetboxReadAppStateResponse)`
- `JetboxReadUserConfig(.exa.language_server_pb.JetboxReadUserConfigRequest) -> (.exa.language_server_pb.JetboxReadUserConfigResponse)`
- `JetboxSubscribeToGcertState(.exa.language_server_pb.JetboxSubscribeToGcertStateRequest) -> (stream .exa.language_server_pb.JetboxSubscribeToGcertStateResponse)`
- `JetboxSubscribeToOAuthState(.exa.language_server_pb.JetboxSubscribeToOAuthStateRequest) -> (stream .exa.language_server_pb.JetboxSubscribeToOAuthStateResponse)`
- `JetboxSubscribeToState(.exa.language_server_pb.JetboxSubscribeToStateRequest) -> (stream .exa.language_server_pb.JetboxSubscribeToStateResponse)`
- `JetboxSubscribeToSummaries(.exa.language_server_pb.JetboxSubscribeToSummariesRequest) -> (stream .exa.language_server_pb.JetboxSubscribeToSummariesResponse)`
- `JetboxWriteState(.exa.language_server_pb.JetboxWriteStateRequest) -> (.exa.language_server_pb.JetboxWriteStateResponse)`
- `JetboxWriteSummary(.exa.language_server_pb.JetboxWriteSummaryRequest) -> (.exa.language_server_pb.JetboxWriteSummaryResponse)`
- `JjAbandon(.exa.language_server_pb.JjAbandonRequest) -> (.exa.language_server_pb.JjAbandonResponse)`
- `JjCommit(.exa.language_server_pb.JjCommitRequest) -> (.exa.language_server_pb.JjCommitResponse)`
- `JjSquash(.exa.language_server_pb.JjSquashRequest) -> (.exa.language_server_pb.JjSquashResponse)`
- `JjSync(.exa.language_server_pb.JjSyncRequest) -> (.exa.language_server_pb.JjSyncResponse)`
- `JjUpload(.exa.language_server_pb.JjUploadRequest) -> (.exa.language_server_pb.JjUploadResponse)`
- `LaunchMcpApp(.exa.language_server_pb.LaunchMcpAppRequest) -> (.exa.language_server_pb.LaunchMcpAppResponse)`
- `ListAgentArtifacts(.exa.language_server_pb.ListAgentArtifactsRequest) -> (.exa.language_server_pb.ListAgentArtifactsResponse)`
- `ListAgentBlueprints(.exa.language_server_pb.ListAgentBlueprintsRequest) -> (.exa.language_server_pb.ListAgentBlueprintsResponse)`
- `ListAgentConversations(.exa.language_server_pb.ListAgentConversationsRequest) -> (.exa.language_server_pb.ListAgentConversationsResponse)`
- `ListAgentCoordinationMessages(.exa.language_server_pb.ListAgentCoordinationMessagesRequest) -> (.exa.language_server_pb.ListAgentCoordinationMessagesResponse)`
- `ListAgentFeedViews(.exa.language_server_pb.ListAgentFeedViewsRequest) -> (.exa.language_server_pb.ListAgentFeedViewsResponse)`
- `ListAgentFiles(.exa.language_server_pb.ListAgentFilesRequest) -> (.exa.language_server_pb.ListAgentFilesResponse)`
- `ListAgentInvitations(.exa.language_server_pb.ListAgentInvitationsRequest) -> (.exa.language_server_pb.ListAgentInvitationsResponse)`
- `ListAgentParticipants(.exa.language_server_pb.ListAgentParticipantsRequest) -> (.exa.language_server_pb.ListAgentParticipantsResponse)`
- `ListAgentRemoteSessionMessages(.exa.language_server_pb.ListAgentRemoteSessionMessagesRequest) -> (.exa.language_server_pb.ListAgentRemoteSessionMessagesResponse)`
- `ListAgentRemoteSessions(.exa.language_server_pb.ListAgentRemoteSessionsRequest) -> (.exa.language_server_pb.ListAgentRemoteSessionsResponse)`
- `ListAgentSidecars(.exa.language_server_pb.ListAgentSidecarsRequest) -> (.exa.language_server_pb.ListAgentSidecarsResponse)`
- `ListAgentTopicMergeSuggestions(.exa.language_server_pb.ListAgentTopicMergeSuggestionsRequest) -> (.exa.language_server_pb.ListAgentTopicMergeSuggestionsResponse)`
- `ListAgentTriggers(.exa.language_server_pb.ListAgentTriggersRequest) -> (.exa.language_server_pb.ListAgentTriggersResponse)`
- `ListAgentWorkspacePermissions(.exa.language_server_pb.ListAgentWorkspacePermissionsRequest) -> (.exa.language_server_pb.ListAgentWorkspacePermissionsResponse)`
- `ListAvailableModels(.exa.language_server_pb.ListAvailableModelsRequest) -> (.exa.language_server_pb.ListAvailableModelsResponse)`
- `ListAvailableResources(.exa.language_server_pb.ListAvailableResourcesRequest) -> (.exa.language_server_pb.ListAvailableResourcesResponse)`
- `ListBackgroundTasks(.exa.language_server_pb.ListBackgroundTasksRequest) -> (.exa.language_server_pb.ListBackgroundTasksResponse)`
- `ListContextProviders(.exa.language_server_pb.ListContextProvidersRequest) -> (.exa.language_server_pb.ListContextProvidersResponse)`
- `ListConversationSidecars(.exa.language_server_pb.ListConversationSidecarsRequest) -> (.exa.language_server_pb.ListConversationSidecarsResponse)`
- `ListCustomMarketplaces(.exa.language_server_pb.ListCustomMarketplacesRequest) -> (.exa.language_server_pb.ListCustomMarketplacesResponse)`
- `ListCustomizationPathsByFile(.exa.language_server_pb.ListCustomizationPathsByFileRequest) -> (.exa.language_server_pb.ListCustomizationPathsByFileResponse)`
- `ListEnvironments(.exa.language_server_pb.ListEnvironmentsRequest) -> (.exa.language_server_pb.ListEnvironmentsResponse)`
- `ListGobRepos(.exa.language_server_pb.ListGobReposRequest) -> (.exa.language_server_pb.ListGobReposResponse)`
- `ListLicenses(.exa.language_server_pb.ListLicensesRequest) -> (.exa.language_server_pb.ListLicensesResponse)`
- `ListLocalMachines(.exa.language_server_pb.ListLocalMachinesRequest) -> (.exa.language_server_pb.ListLocalMachinesResponse)`
- `ListMcpPrompts(.exa.language_server_pb.ListMcpPromptsRequest) -> (.exa.language_server_pb.ListMcpPromptsResponse)`
- `ListMcpResources(.exa.language_server_pb.ListMcpResourcesRequest) -> (.exa.language_server_pb.ListMcpResourcesResponse)`
- `ListNativeMemories(.exa.language_server_pb.ListNativeMemoriesRequest) -> (.exa.language_server_pb.ListNativeMemoriesResponse)`
- `ListPages(.exa.language_server_pb.ListPagesRequest) -> (.exa.language_server_pb.ListPagesResponse)`
- `ListPluginAuthProviders(.exa.language_server_pb.ListPluginAuthProvidersRequest) -> (.exa.language_server_pb.ListPluginAuthProvidersResponse)`
- `ListPluginPermissionGrants(.exa.language_server_pb.ListPluginPermissionGrantsRequest) -> (.exa.language_server_pb.ListPluginPermissionGrantsResponse)`
- `ListProfiles(.exa.language_server_pb.ListProfilesRequest) -> (.exa.language_server_pb.ListProfilesResponse)`
- `ListProjects(.exa.language_server_pb.ListProjectsRequest) -> (.exa.language_server_pb.ListProjectsResponse)`
- `ListRemoteAgentIdentities(.exa.language_server_pb.ListRemoteAgentIdentitiesRequest) -> (.exa.language_server_pb.ListRemoteAgentIdentitiesResponse)`
- `ListRemoteAgents(.exa.language_server_pb.ListRemoteAgentsRequest) -> (.exa.language_server_pb.ListRemoteAgentsResponse)`
- `ListRemotePlugins(.exa.language_server_pb.ListRemotePluginsRequest) -> (.exa.language_server_pb.ListRemotePluginsResponse)`
- `ListRemoteUserCredentials(.exa.language_server_pb.ListRemoteUserCredentialsRequest) -> (.exa.language_server_pb.ListRemoteUserCredentialsResponse)`
- `ListResourceProviders(.exa.language_server_pb.ListResourceProvidersRequest) -> (.exa.language_server_pb.ListResourceProvidersResponse)`
- `ListRiftWorkspaces(.exa.language_server_pb.ListRiftWorkspacesRequest) -> (.exa.language_server_pb.ListRiftWorkspacesResponse)`
- `ListSidecarLogFiles(.exa.language_server_pb.ListSidecarLogFilesRequest) -> (.exa.language_server_pb.ListSidecarLogFilesResponse)`
- `ListTerminals(.exa.language_server_pb.ListTerminalsRequest) -> (.exa.language_server_pb.ListTerminalsResponse)`
- `ListTriggerOptions(.exa.language_server_pb.ListTriggerOptionsRequest) -> (.exa.language_server_pb.ListTriggerOptionsResponse)`
- `ListTriggers(.exa.language_server_pb.ListTriggersRequest) -> (.exa.language_server_pb.ListTriggersResponse)`
- `LoadSharedTrajectory(.exa.language_server_pb.LoadSharedTrajectoryRequest) -> (.exa.language_server_pb.LoadSharedTrajectoryResponse)`
- `LoadTrajectory(.exa.language_server_pb.LoadTrajectoryRequest) -> (.exa.language_server_pb.LoadTrajectoryResponse)`
- `Login(.exa.language_server_pb.LoginRequest) -> (.exa.language_server_pb.LoginResponse)`
- `ManageAgentMembership(.exa.language_server_pb.ManageAgentMembershipRequest) -> (.exa.language_server_pb.ManageAgentMembershipResponse)`
- `ManageConversationSidecar(.exa.language_server_pb.ManageConversationSidecarRequest) -> (.exa.language_server_pb.ManageConversationSidecarResponse)`
- `ManageSidecar(.exa.language_server_pb.ManageSidecarRequest) -> (.exa.language_server_pb.ManageSidecarResponse)`
- `MergeAgentRemoteTopics(.exa.language_server_pb.MergeAgentRemoteTopicsRequest) -> (.exa.language_server_pb.MergeAgentRemoteTopicsResponse)`
- `MigrateAgentToPool(.exa.language_server_pb.MigrateAgentToPoolRequest) -> (.exa.language_server_pb.MigrateAgentToPoolResponse)`
- `MintRemoteControlPairingSecret(.exa.language_server_pb.MintRemoteControlPairingSecretRequest) -> (.exa.language_server_pb.MintRemoteControlPairingSecretResponse)`
- `OpenRiftWorkspace(.exa.language_server_pb.OpenRiftWorkspaceRequest) -> (.exa.language_server_pb.OpenRiftWorkspaceResponse)`
- `OpenUrl(.exa.language_server_pb.OpenUrlRequest) -> (.exa.language_server_pb.OpenUrlResponse)`
- `PauseRemoteControl(.exa.language_server_pb.PauseRemoteControlRequest) -> (.exa.language_server_pb.PauseRemoteControlResponse)`
- `PreviewAgentRemoteTopicRoute(.exa.language_server_pb.PreviewAgentRemoteTopicRouteRequest) -> (.exa.language_server_pb.PreviewAgentRemoteTopicRouteResponse)`
- `ProbeMcpServerAuth(.exa.language_server_pb.ProbeMcpServerAuthRequest) -> (.exa.language_server_pb.ProbeMcpServerAuthResponse)`
- `ProjectUpdatesStream(.exa.language_server_pb.ProjectUpdatesStreamRequest) -> (stream .exa.language_server_pb.ProjectUpdatesStreamResponse)`
- `ProvideCompletionFeedback(.exa.language_server_pb.ProvideCompletionFeedbackRequest) -> (.exa.language_server_pb.ProvideCompletionFeedbackResponse)`
- `PutNativeMemory(.exa.language_server_pb.PutNativeMemoryRequest) -> (.exa.language_server_pb.PutNativeMemoryResponse)`
- `ReadAgentFile(.exa.language_server_pb.ReadAgentFileRequest) -> (.exa.language_server_pb.ReadAgentFileResponse)`
- `ReadDir(.exa.language_server_pb.ReadDirRequest) -> (.exa.language_server_pb.ReadDirResponse)`
- `ReadFile(.exa.language_server_pb.ReadFileRequest) -> (.exa.language_server_pb.ReadFileResponse)`
- `ReadProject(.exa.language_server_pb.ReadProjectRequest) -> (.exa.language_server_pb.ReadProjectResponse)`
- `ReadProjects(.exa.language_server_pb.ReadProjectsRequest) -> (.exa.language_server_pb.ReadProjectsResponse)`
- `ReconnectExtensionServer(.exa.language_server_pb.ReconnectExtensionServerRequest) -> (.exa.language_server_pb.ReconnectExtensionServerResponse)`
- `RecordAnalyticsEvent(.exa.language_server_pb.RecordAnalyticsEventRequest) -> (.exa.language_server_pb.RecordAnalyticsEventResponse)`
- `RecordCommitMessageSave(.exa.language_server_pb.RecordCommitMessageSaveRequest) -> (.exa.language_server_pb.RecordCommitMessageSaveResponse)`
- `RecordError(.exa.language_server_pb.RecordErrorRequest) -> (.exa.language_server_pb.RecordErrorResponse)`
- `RecordObservabilityData(.exa.language_server_pb.RecordObservabilityDataRequest) -> (.exa.language_server_pb.RecordObservabilityDataResponse)`
- `RecordSidecarEvent(.exa.language_server_pb.RecordSidecarEventRequest) -> (.exa.language_server_pb.RecordSidecarEventResponse)`
- `RecordUserGrep(.exa.language_server_pb.RecordUserGrepRequest) -> (.exa.language_server_pb.RecordUserGrepResponse)`
- `RefreshContextForIdeAction(.exa.language_server_pb.RefreshContextForIdeActionRequest) -> (.exa.language_server_pb.RefreshContextForIdeActionResponse)`
- `RefreshMcpServers(.exa.language_server_pb.RefreshMcpServersRequest) -> (.exa.language_server_pb.RefreshMcpServersResponse)`
- `RegisterGdmUser(.exa.language_server_pb.RegisterGdmUserRequest) -> (.exa.language_server_pb.RegisterGdmUserResponse)`
- `RegisterInteraction(.exa.language_server_pb.RegisterInteractionRequest) -> (.exa.language_server_pb.RegisterInteractionResponse)`
- `RemoveCustomMarketplace(.exa.language_server_pb.RemoveCustomMarketplaceRequest) -> (.exa.language_server_pb.RemoveCustomMarketplaceResponse)`
- `RemoveTrackedWorkspace(.exa.language_server_pb.RemoveTrackedWorkspaceRequest) -> (.exa.language_server_pb.RemoveTrackedWorkspaceResponse)`
- `RenewTriggerCredentials(.exa.language_server_pb.RenewTriggerCredentialsRequest) -> (.exa.language_server_pb.RenewTriggerCredentialsResponse)`
- `RepoAmend(.exa.language_server_pb.RepoAmendRequest) -> (.exa.language_server_pb.RepoAmendResponse)`
- `RepoCommit(.exa.language_server_pb.RepoCommitRequest) -> (.exa.language_server_pb.RepoCommitResponse)`
- `RepoSync(.exa.language_server_pb.RepoSyncRequest) -> (.exa.language_server_pb.RepoSyncResponse)`
- `RepoUpload(.exa.language_server_pb.RepoUploadRequest) -> (.exa.language_server_pb.RepoUploadResponse)`
- `ReportAgentRemoteSessionPresence(.exa.language_server_pb.ReportAgentRemoteSessionPresenceRequest) -> (.exa.language_server_pb.ReportAgentRemoteSessionPresenceResponse)`
- `RequestAgentQuota(.exa.language_server_pb.RequestAgentQuotaRequest) -> (.exa.language_server_pb.RequestAgentQuotaResponse)`
- `RequestAgentStatePageUpdate(.exa.jetski_cortex_pb.AgentStatePageUpdateRequest) -> (.exa.jetski_cortex_pb.AgentStatePageUpdateResponse)`
- `ResolveAgentTopicMergeSuggestion(.exa.language_server_pb.ResolveAgentTopicMergeSuggestionRequest) -> (.exa.language_server_pb.ResolveAgentTopicMergeSuggestionResponse)`
- `ResolveCommandPlugin(.exa.language_server_pb.ResolveCommandPluginRequest) -> (.exa.language_server_pb.ResolveCommandPluginResponse)`
- `ResolveContextUri(.exa.language_server_pb.ResolveContextUriRequest) -> (.exa.language_server_pb.ResolveContextUriResponse)`
- `ResolveFolder(.exa.language_server_pb.ResolveFolderRequest) -> (.exa.language_server_pb.ResolveFolderResponse)`
- `ResolveRemoteControlPairing(.exa.language_server_pb.ResolveRemoteControlPairingRequest) -> (.exa.language_server_pb.ResolveRemoteControlPairingResponse)`
- `ResolveSidecarConfig(.exa.language_server_pb.ResolveSidecarConfigRequest) -> (.exa.language_server_pb.ResolveSidecarConfigResponse)`
- `ResolveWorkspaceUrlPreview(.exa.language_server_pb.ResolveWorkspaceUrlPreviewRequest) -> (.exa.language_server_pb.ResolveWorkspaceUrlPreviewResponse)`
- `Restart(.exa.language_server_pb.RestartRequest) -> (.exa.language_server_pb.RestartResponse)`
- `RetrieveUserQuotaSummary(.exa.language_server_pb.RetrieveUserQuotaSummaryRequest) -> (.exa.language_server_pb.RetrieveUserQuotaSummaryResponse)`
- `RevertToCascadeStep(.exa.language_server_pb.RevertToCascadeStepRequest) -> (.exa.language_server_pb.RevertToCascadeStepResponse)`
- `RevokePluginPermissionGrant(.exa.language_server_pb.RevokePluginPermissionGrantRequest) -> (.exa.language_server_pb.RevokePluginPermissionGrantResponse)`
- `RotateRemoteControlHostIdentity(.exa.language_server_pb.RotateRemoteControlHostIdentityRequest) -> (.exa.language_server_pb.RotateRemoteControlHostIdentityResponse)`
- `RunCommand(.exa.language_server_pb.RunCommandRequest) -> (.exa.language_server_pb.RunCommandResponse)`
- `RunTrigger(.exa.language_server_pb.RunTriggerRequest) -> (.exa.language_server_pb.RunTriggerResponse)`
- `SaveMediaAsArtifact(.exa.language_server_pb.SaveMediaAsArtifactRequest) -> (.exa.language_server_pb.SaveMediaAsArtifactResponse)`
- `SaveRemoteUserCredential(.exa.language_server_pb.SaveRemoteUserCredentialRequest) -> (.exa.language_server_pb.SaveRemoteUserCredentialResponse)`
- `ScanSkillsConfigFile(.exa.language_server_pb.ScanSkillsConfigFileRequest) -> (.exa.language_server_pb.ScanSkillsConfigFileResponse)`
- `SearchAgentRemoteSessionMessages(.exa.language_server_pb.SearchAgentRemoteSessionMessagesRequest) -> (.exa.language_server_pb.SearchAgentRemoteSessionMessagesResponse)`
- `SearchAgentRemoteSessions(.exa.language_server_pb.SearchAgentRemoteSessionsRequest) -> (.exa.language_server_pb.SearchAgentRemoteSessionsResponse)`
- `SearchAgentRemoteTopics(.exa.language_server_pb.SearchAgentRemoteTopicsRequest) -> (.exa.language_server_pb.SearchAgentRemoteTopicsResponse)`
- `SearchCode(.exa.language_server_pb.SearchCodeRequest) -> (.exa.language_server_pb.SearchCodeResponse)`
- `SearchContext(.exa.language_server_pb.SearchContextRequest) -> (.exa.language_server_pb.SearchContextResponse)`
- `SearchConversations(.exa.language_server_pb.SearchConversationsRequest) -> (.exa.language_server_pb.SearchConversationsResponse)`
- `SearchDriveFiles(.exa.language_server_pb.SearchDriveFilesRequest) -> (.exa.language_server_pb.SearchDriveFilesResponse)`
- `SearchFiles(.exa.language_server_pb.SearchFilesRequest) -> (.exa.language_server_pb.SearchFilesResponse)`
- `SearchGcpProjects(.exa.language_server_pb.SearchGcpProjectsRequest) -> (.exa.language_server_pb.SearchGcpProjectsResponse)`
- `SearchMarketplace(.exa.language_server_pb.SearchMarketplaceRequest) -> (.exa.language_server_pb.SearchMarketplaceResponse)`
- `SelectLicense(.exa.language_server_pb.SelectLicenseRequest) -> (.exa.language_server_pb.SelectLicenseResponse)`
- `SelfAssignLicense(.exa.language_server_pb.SelfAssignLicenseRequest) -> (.exa.language_server_pb.SelfAssignLicenseResponse)`
- `SendActionToChatPanel(.exa.language_server_pb.SendActionToChatPanelRequest) -> (.exa.language_server_pb.SendActionToChatPanelResponse)`
- `SendAgentMessage(.exa.language_server_pb.SendAgentMessageRequest) -> (.exa.language_server_pb.SendAgentMessageResponse)`
- `SendAudioChunk(.exa.language_server_pb.SendAudioChunkRequest) -> (.exa.language_server_pb.SendAudioChunkResponse)`
- `SendInputCompletionFeedback(.exa.language_server_pb.SendInputCompletionFeedbackRequest) -> (.exa.language_server_pb.SendInputCompletionFeedbackResponse)`
- `SendNarrationTurn(.exa.language_server_pb.SendNarrationTurnRequest) -> (.exa.language_server_pb.SendNarrationTurnResponse)`
- `SendTerminalInput(.exa.language_server_pb.SendTerminalInputRequest) -> (.exa.language_server_pb.SendTerminalInputResponse)`
- `SendUserCascadeMessage(.exa.language_server_pb.SendUserCascadeMessageRequest) -> (.exa.language_server_pb.SendUserCascadeMessageResponse)`
- `SetAgentRemoteSessionMessageReaction(.exa.language_server_pb.SetAgentRemoteSessionMessageReactionRequest) -> (.exa.language_server_pb.SetAgentRemoteSessionMessageReactionResponse)`
- `SetAgentTriggerPaused(.exa.language_server_pb.SetAgentTriggerPausedRequest) -> (.exa.language_server_pb.SetAgentTriggerPausedResponse)`
- `SetAgentWorkspacePermissions(.exa.language_server_pb.SetAgentWorkspacePermissionsRequest) -> (.exa.language_server_pb.SetAgentWorkspacePermissionsResponse)`
- `SetBrowserOpenConversation(.exa.language_server_pb.SetBrowserOpenConversationRequest) -> (.exa.language_server_pb.SetBrowserOpenConversationResponse)`
- `SetCloudCodeURL(.exa.language_server_pb.SetCloudCodeURLRequest) -> (.exa.language_server_pb.SetCloudCodeURLResponse)`
- `SetDefaultPluginAuthAccount(.exa.language_server_pb.SetDefaultPluginAuthAccountRequest) -> (.exa.language_server_pb.SetDefaultPluginAuthAccountResponse)`
- `SetDefaultRemotePlugin(.exa.language_server_pb.SetDefaultRemotePluginRequest) -> (.exa.language_server_pb.SetDefaultRemotePluginResponse)`
- `SetGeminiApiKey(.exa.language_server_pb.SetGeminiApiKeyRequest) -> (.exa.language_server_pb.SetGeminiApiKeyResponse)`
- `SetLocalMachineBridgeConnected(.exa.language_server_pb.SetLocalMachineBridgeConnectedRequest) -> (.exa.language_server_pb.SetLocalMachineBridgeConnectedResponse)`
- `SetMendelFlagOverrides(.exa.language_server_pb.SetMendelFlagOverridesRequest) -> (.exa.language_server_pb.SetMendelFlagOverridesResponse)`
- `SetPluginAuthAccountLabel(.exa.language_server_pb.SetPluginAuthAccountLabelRequest) -> (.exa.language_server_pb.SetPluginAuthAccountLabelResponse)`
- `SetProjectArchived(.exa.language_server_pb.SetProjectArchivedRequest) -> (.exa.language_server_pb.SetProjectArchivedResponse)`
- `SetUserInfo(.exa.language_server_pb.SetUserInfoRequest) -> (.exa.language_server_pb.SetUserInfoResponse)`
- `SetUserSettings(.exa.language_server_pb.SetUserSettingsRequest) -> (.exa.language_server_pb.SetUserSettingsResponse)`
- `SetWorkingDirectories(.exa.language_server_pb.SetWorkingDirectoriesRequest) -> (.exa.language_server_pb.SetWorkingDirectoriesResponse)`
- `SetWorkspaceTrust(.exa.language_server_pb.SetWorkspaceTrustRequest) -> (.exa.language_server_pb.SetWorkspaceTrustResponse)`
- `SetupJetskiChat(.exa.language_server_pb.SetupJetskiChatRequest) -> (stream .exa.language_server_pb.SetupJetskiChatResponse)`
- `SignInPluginAuthProvider(.exa.language_server_pb.SignInPluginAuthProviderRequest) -> (.exa.language_server_pb.SignInPluginAuthProviderResponse)`
- `SignOutPluginAuthProvider(.exa.language_server_pb.SignOutPluginAuthProviderRequest) -> (.exa.language_server_pb.SignOutPluginAuthProviderResponse)`
- `SignalExecutableIdle(.exa.language_server_pb.SignalExecutableIdleRequest) -> (.exa.language_server_pb.SignalExecutableIdleResponse)`
- `SimulateSegFault(.exa.language_server_pb.SimulateSegFaultRequest) -> (.exa.language_server_pb.SimulateSegFaultResponse)`
- `SkipBrowserSubagent(.exa.language_server_pb.SkipBrowserSubagentRequest) -> (.exa.language_server_pb.SkipBrowserSubagentResponse)`
- `SmartFocusConversation(.exa.language_server_pb.SmartFocusConversationRequest) -> (.exa.language_server_pb.SmartFocusConversationResponse)`
- `SmartOpenBrowser(.exa.language_server_pb.SmartOpenBrowserRequest) -> (.exa.language_server_pb.SmartOpenBrowserResponse)`
- `StartBattleMode(.exa.language_server_pb.StartBattleModeRequest) -> (.exa.language_server_pb.StartBattleModeResponse)`
- `StartCascade(.exa.language_server_pb.StartCascadeRequest) -> (.exa.language_server_pb.StartCascadeResponse)`
- `StartMcpOAuthSignIn(.exa.language_server_pb.StartMcpOAuthSignInRequest) -> (.exa.language_server_pb.StartMcpOAuthSignInResponse)`
- `StartNarration(.exa.language_server_pb.StartNarrationRequest) -> (stream .exa.language_server_pb.StreamNarrationResponse)`
- `StartPluginAuthSignIn(.exa.language_server_pb.StartPluginAuthSignInRequest) -> (.exa.language_server_pb.StartPluginAuthSignInResponse)`
- `StatUri(.exa.language_server_pb.StatUriRequest) -> (.exa.language_server_pb.StatUriResponse)`
- `StreamAgentStateUpdates(.exa.jetski_cortex_pb.StreamAgentStateUpdatesRequest) -> (stream .exa.jetski_cortex_pb.StreamAgentStateUpdatesResponse)`
- `StreamAudioTranscription(.exa.language_server_pb.StartAudioTranscriptionRequest) -> (stream .exa.language_server_pb.StreamAudioTranscriptionResponse)`
- `StreamCascadeReactiveUpdates(.exa.reactive_component_pb.StreamReactiveUpdatesRequest) -> (stream .exa.reactive_component_pb.StreamReactiveUpdatesResponse)`
- `StreamModelResponse(.exa.language_server_pb.GetModelResponseRequest) -> (stream .exa.language_server_pb.StreamModelResponseResponse)`
- `StreamPreviewAgentRemoteTopicRoute(.exa.language_server_pb.PreviewAgentRemoteTopicRouteRequest) -> (stream .exa.language_server_pb.StreamPreviewAgentRemoteTopicRouteResponse)`
- `StreamSearchCode(.exa.language_server_pb.SearchCodeRequest) -> (stream .exa.language_server_pb.StreamSearchCodeResponse)`
- `StreamTerminalOutput(.exa.language_server_pb.StreamTerminalOutputRequest) -> (stream .exa.language_server_pb.StreamTerminalOutputResponse)`
- `StreamTerminalShellCommand(stream .exa.codeium_common_pb.TerminalShellCommandStreamChunk) -> (.exa.language_server_pb.StreamTerminalShellCommandResponse)`
- `SubmitLoginAuthCode(.exa.language_server_pb.SubmitLoginAuthCodeRequest) -> (.exa.language_server_pb.SubmitLoginAuthCodeResponse)`
- `SubscribeRemoteControlPendingPairings(.exa.language_server_pb.SubscribeRemoteControlPendingPairingsRequest) -> (stream .exa.language_server_pb.SubscribeRemoteControlPendingPairingsResponse)`
- `SubscribeRemoteControlSessions(.exa.language_server_pb.SubscribeRemoteControlSessionsRequest) -> (stream .exa.language_server_pb.SubscribeRemoteControlSessionsResponse)`
- `SubscribeToAgentBrowserRequests(.exa.language_server_pb.SubscribeToAgentBrowserRequestsRequest) -> (stream .exa.language_server_pb.SubscribeToAgentBrowserRequestsResponse)`
- `SubscribeToMcpServerStates(.exa.language_server_pb.SubscribeToMcpServerStatesRequest) -> (stream .exa.language_server_pb.SubscribeToMcpServerStatesResponse)`
- `SubscribeToNuxes(.exa.language_server_pb.SubscribeToNuxesRequest) -> (stream .exa.language_server_pb.SubscribeToNuxesResponse)`
- `SubscribeToPlugins(.exa.language_server_pb.SubscribeToPluginsRequest) -> (stream .exa.language_server_pb.SubscribeToPluginsResponse)`
- `SubscribeToRemoteControlLocations(.exa.language_server_pb.SubscribeToRemoteControlLocationsRequest) -> (stream .exa.language_server_pb.SubscribeToRemoteControlLocationsResponse)`
- `SubscribeToSidecars(.exa.language_server_pb.SubscribeToSidecarsRequest) -> (stream .exa.language_server_pb.SubscribeToSidecarsResponse)`
- `SwitchLoginToAuthCode(.exa.language_server_pb.SwitchLoginToAuthCodeRequest) -> (.exa.language_server_pb.SwitchLoginToAuthCodeResponse)`
- `SyncAgentEnvironment(.exa.language_server_pb.SyncAgentEnvironmentRequest) -> (.exa.language_server_pb.SyncAgentEnvironmentResponse)`
- `SyncCustomMarketplace(.exa.language_server_pb.SyncCustomMarketplaceRequest) -> (.exa.language_server_pb.SyncCustomMarketplaceResponse)`
- `ToggleMcpServer(.exa.language_server_pb.ToggleMcpServerRequest) -> (.exa.language_server_pb.ToggleMcpServerResponse)`
- `UnmergeAgentRemoteTopic(.exa.language_server_pb.UnmergeAgentRemoteTopicRequest) -> (.exa.language_server_pb.UnmergeAgentRemoteTopicResponse)`
- `UnpairRemoteControlDevice(.exa.language_server_pb.UnpairRemoteControlDeviceRequest) -> (.exa.language_server_pb.UnpairRemoteControlDeviceResponse)`
- `UpdateAgent(.exa.language_server_pb.UpdateAgentRequest) -> (.exa.language_server_pb.UpdateAgentResponse)`
- `UpdateAgentBrowserSubscription(.exa.language_server_pb.UpdateAgentBrowserSubscriptionRequest) -> (.exa.language_server_pb.UpdateAgentBrowserSubscriptionResponse)`
- `UpdateAgentConfig(.exa.language_server_pb.UpdateAgentConfigRequest) -> (.exa.language_server_pb.UpdateAgentConfigResponse)`
- `UpdateAgentFeedView(.exa.language_server_pb.UpdateAgentFeedViewRequest) -> (.exa.language_server_pb.UpdateAgentFeedViewResponse)`
- `UpdateAgentRemoteSession(.exa.language_server_pb.UpdateAgentRemoteSessionRequest) -> (.exa.language_server_pb.UpdateAgentRemoteSessionResponse)`
- `UpdateAgentRemoteSessionViewerState(.exa.language_server_pb.UpdateAgentRemoteSessionViewerStateRequest) -> (.exa.language_server_pb.UpdateAgentRemoteSessionViewerStateResponse)`
- `UpdateClientStorageItems(.exa.language_server_pb.UpdateClientStorageItemsRequest) -> (.exa.language_server_pb.UpdateClientStorageItemsResponse)`
- `UpdateConversationAnnotations(.exa.language_server_pb.UpdateConversationAnnotationsRequest) -> (.exa.language_server_pb.UpdateConversationAnnotationsResponse)`
- `UpdateCustomization(.exa.language_server_pb.UpdateCustomizationRequest) -> (.exa.language_server_pb.UpdateCustomizationResponse)`
- `UpdateCustomizationPathsFile(.exa.language_server_pb.UpdateCustomizationPathsFileRequest) -> (.exa.language_server_pb.UpdateCustomizationPathsFileResponse)`
- `UpdatePRForWorktree(.exa.language_server_pb.UpdatePRForWorktreeRequest) -> (.exa.language_server_pb.UpdatePRForWorktreeResponse)`
- `UpdatePermissionSettings(.exa.language_server_pb.UpdatePermissionSettingsRequest) -> (.exa.language_server_pb.UpdatePermissionSettingsResponse)`
- `UpdateProject(.exa.language_server_pb.UpdateProjectRequest) -> (.exa.language_server_pb.UpdateProjectResponse)`
- `UpdateTrigger(.exa.language_server_pb.UpdateTriggerRequest) -> (.exa.language_server_pb.UpdateTriggerResponse)`
- `UploadAgentRemoteSessionAttachment(.exa.language_server_pb.UploadAgentRemoteSessionAttachmentRequest) -> (.exa.language_server_pb.UploadAgentRemoteSessionAttachmentResponse)`
- `UploadRemoteSkill(.exa.language_server_pb.UploadRemoteSkillRequest) -> (.exa.language_server_pb.UploadRemoteSkillResponse)`
- `UploadToDrive(.exa.language_server_pb.UploadToDriveRequest) -> (.exa.language_server_pb.UploadToDriveResponse)`
- `ValidateProject(.exa.language_server_pb.ValidateProjectRequest) -> (.exa.language_server_pb.ValidateProjectResponse)`
- `ValidateRemotePluginSession(.exa.language_server_pb.ValidateRemotePluginSessionRequest) -> (.exa.language_server_pb.ValidateRemotePluginSessionResponse)`
- `ValidateTerminalSetupScript(.exa.language_server_pb.ValidateTerminalSetupScriptRequest) -> (.exa.language_server_pb.ValidateTerminalSetupScriptResponse)`
- `WaitForConversationFullyIdle(.exa.language_server_pb.WaitForConversationFullyIdleRequest) -> (.exa.language_server_pb.WaitForConversationFullyIdleResponse)`
- `WarmUpAgentProcess(.exa.language_server_pb.WarmUpAgentProcessRequest) -> (.exa.language_server_pb.WarmUpAgentProcessResponse)`
- `WarmUpEnvironment(.exa.language_server_pb.WarmUpEnvironmentRequest) -> (.exa.language_server_pb.WarmUpEnvironmentResponse)`
- `WatchAgentRemoteSession(.exa.language_server_pb.WatchAgentRemoteSessionRequest) -> (stream .exa.language_server_pb.WatchAgentRemoteSessionResponse)`
- `WatchDirectory(.exa.language_server_pb.WatchDirectoryRequest) -> (stream .exa.language_server_pb.WatchDirectoryResponse)`
- `WatchVersionControlState(.exa.language_server_pb.WatchVersionControlStateRequest) -> (stream .exa.language_server_pb.WatchVersionControlStateResponse)`
- `WriteAgentFile(.exa.language_server_pb.WriteAgentFileRequest) -> (.exa.language_server_pb.WriteAgentFileResponse)`
- `WriteFile(.exa.language_server_pb.WriteFileRequest) -> (.exa.language_server_pb.WriteFileResponse)`

### `google.gca.aicode.v1main.JetskiRemoteAgentProxyService` (237 methods)
- Source descriptor: `google/gca/aicode/v1main/remote_agent_proxy.proto`

- `AckAgentCoordinationMention(.google.gca.aicode.v1main.AckAgentCoordinationMentionRequest) -> (.google.gca.aicode.v1main.AckAgentCoordinationMentionResponse)`
- `AddPermissionGrants(.google.gca.aicode.v1main.AddPermissionGrantsRequest) -> (.google.gca.aicode.v1main.AddPermissionGrantsResponse)`
- `AppendAgentCoordinationMessage(.google.gca.aicode.v1main.AppendAgentCoordinationMessageRequest) -> (.google.gca.aicode.v1main.AppendAgentCoordinationMessageResponse)`
- `AppendAgentRemoteSessionMessage(.google.gca.aicode.v1main.AppendAgentRemoteSessionMessageRequest) -> (.google.gca.aicode.v1main.AppendAgentRemoteSessionMessageResponse)`
- `AskSideQuestion(.google.gca.aicode.v1main.AskSideQuestionRequest) -> (.google.gca.aicode.v1main.AskSideQuestionResponse)`
- `CallMcpAppTool(.google.gca.aicode.v1main.CallMcpAppToolRequest) -> (.google.gca.aicode.v1main.CallMcpAppToolResponse)`
- `CancelAgentRemoteSessionMessage(.google.gca.aicode.v1main.CancelAgentRemoteSessionMessageRequest) -> (.google.gca.aicode.v1main.CancelAgentRemoteSessionMessageResponse)`
- `CancelAgentTurn(.google.gca.aicode.v1main.CancelAgentTurnRequest) -> (.google.gca.aicode.v1main.CancelAgentTurnResponse)`
- `CancelCascade(.google.gca.aicode.v1main.CancelCascadeRequest) -> (.google.gca.aicode.v1main.CancelCascadeResponse)`
- `ClaimAgentEventHydrations(.google.gca.aicode.v1main.ClaimAgentEventHydrationsRequest) -> (.google.gca.aicode.v1main.ClaimAgentEventHydrationsResponse)`
- `ClaimAgentOutboundDeliveries(.google.gca.aicode.v1main.ClaimAgentOutboundDeliveriesRequest) -> (.google.gca.aicode.v1main.ClaimAgentOutboundDeliveriesResponse)`
- `ClaimTaskLease(.google.gca.aicode.v1main.ClaimTaskLeaseRequest) -> (.google.gca.aicode.v1main.ClaimTaskLeaseResponse)`
- `ClaimWatcherLease(.google.gca.aicode.v1main.ClaimWatcherLeaseRequest) -> (.google.gca.aicode.v1main.ClaimWatcherLeaseResponse)`
- `CloseTerminal(.google.gca.aicode.v1main.CloseTerminalRequest) -> (.google.gca.aicode.v1main.CloseTerminalResponse)`
- `CompleteAgentEventHydrations(.google.gca.aicode.v1main.CompleteAgentEventHydrationsRequest) -> (.google.gca.aicode.v1main.CompleteAgentEventHydrationsResponse)`
- `ConnectLocalMachine(stream .google.gca.aicode.v1main.ConnectLocalMachineRequest) -> (stream .google.gca.aicode.v1main.ConnectLocalMachineResponse)`
- `ConnectSandboxWebRtc(.google.gca.aicode.v1main.ConnectSandboxWebRtcRequest) -> (.google.gca.aicode.v1main.ConnectSandboxWebRtcResponse)`
- `CreateAgent(.google.gca.aicode.v1main.CreateAgentRequest) -> (.google.gca.aicode.v1main.CreateAgentResponse)`
- `CreateAgentDirectory(.google.gca.aicode.v1main.CreateAgentDirectoryRequest) -> (.google.gca.aicode.v1main.CreateAgentDirectoryResponse)`
- `CreateAgentFeedView(.google.gca.aicode.v1main.CreateAgentFeedViewRequest) -> (.google.gca.aicode.v1main.CreateAgentFeedViewResponse)`
- `CreateAgentRemoteSession(.google.gca.aicode.v1main.CreateAgentRemoteSessionRequest) -> (.google.gca.aicode.v1main.CreateAgentRemoteSessionResponse)`
- `CreateProject(.google.gca.aicode.v1main.CreateProjectRequest) -> (.google.gca.aicode.v1main.CreateProjectResponse)`
- `CreateSandboxWebPreview(.google.gca.aicode.v1main.CreateSandboxWebPreviewRequest) -> (.google.gca.aicode.v1main.CreateSandboxWebPreviewResponse)`
- `CreateTerminal(.google.gca.aicode.v1main.CreateTerminalRequest) -> (.google.gca.aicode.v1main.CreateTerminalResponse)`
- `CreateTrigger(.google.gca.aicode.v1main.CreateTriggerRequest) -> (.google.gca.aicode.v1main.CreateTriggerResponse)`
- `CreateUserPlugin(.google.gca.aicode.v1main.CreateUserPluginRequest) -> (.google.gca.aicode.v1main.UserPlugin)`
- `CreateWorkspace(.google.gca.aicode.v1main.CreateWorkspaceRequest) -> (.google.gca.aicode.v1main.CreateWorkspaceResponse)`
- `DeleteAgent(.google.gca.aicode.v1main.DeleteAgentRequest) -> (.google.gca.aicode.v1main.DeleteAgentResponse)`
- `DeleteAgentFeedView(.google.gca.aicode.v1main.DeleteAgentFeedViewRequest) -> (.google.gca.aicode.v1main.DeleteAgentFeedViewResponse)`
- `DeleteAgentFile(.google.gca.aicode.v1main.DeleteAgentFileRequest) -> (.google.gca.aicode.v1main.DeleteAgentFileResponse)`
- `DeleteAgentMessage(.google.gca.aicode.v1main.DeleteAgentMessageRequest) -> (.google.gca.aicode.v1main.DeleteAgentMessageResponse)`
- `DeleteAllUserData(.google.gca.aicode.v1main.DeleteAllUserDataRequest) -> (.google.gca.aicode.v1main.DeleteAllUserDataResponse)`
- `DeleteConversation(.google.gca.aicode.v1main.DeleteConversationRequest) -> (.google.gca.aicode.v1main.DeleteConversationResponse)`
- `DeleteProject(.google.gca.aicode.v1main.DeleteProjectRequest) -> (.google.gca.aicode.v1main.DeleteProjectResponse)`
- `DeleteRemoteControlCache(.google.gca.aicode.v1main.DeleteRemoteControlCacheRequest) -> (.google.gca.aicode.v1main.DeleteRemoteControlCacheResponse)`
- `DeleteSkill(.google.gca.aicode.v1main.DeleteSkillRequest) -> (.google.gca.aicode.v1main.DeleteSkillResponse)`
- `DeleteTrigger(.google.gca.aicode.v1main.DeleteTriggerRequest) -> (.google.gca.aicode.v1main.DeleteTriggerResponse)`
- `DeleteUserCredential(.google.gca.aicode.v1main.DeleteUserCredentialRequest) -> (.google.gca.aicode.v1main.DeleteUserCredentialResponse)`
- `DeleteUserPlugin(.google.gca.aicode.v1main.DeleteUserPluginRequest) -> (.google.gca.aicode.v1main.DeleteUserPluginResponse)`
- `DeleteVoiceTrajectories(.google.gca.aicode.v1main.DeleteVoiceTrajectoriesRequest) -> (.google.gca.aicode.v1main.DeleteVoiceTrajectoriesResponse)`
- `DeliverAgentEvent(.google.gca.aicode.v1main.DeliverAgentEventRequest) -> (.google.gca.aicode.v1main.DeliverAgentEventResponse)`
- `DeliverPendingAgentRemoteSessionMessages(.google.gca.aicode.v1main.DeliverPendingAgentRemoteSessionMessagesRequest) -> (.google.gca.aicode.v1main.DeliverPendingAgentRemoteSessionMessagesResponse)`
- `DeliverPendingEvents(.google.gca.aicode.v1main.DeliverPendingEventsRequest) -> (.google.gca.aicode.v1main.DeliverPendingEventsResponse)`
- `DisableAgent(.google.gca.aicode.v1main.DisableAgentRequest) -> (.google.gca.aicode.v1main.DisableAgentResponse)`
- `DiscardAgentTriggerEvents(.google.gca.aicode.v1main.DiscardAgentTriggerEventsRequest) -> (.google.gca.aicode.v1main.DiscardAgentTriggerEventsResponse)`
- `DisconnectPlugin(.google.gca.aicode.v1main.DisconnectPluginRequest) -> (.google.gca.aicode.v1main.DisconnectPluginResponse)`
- `DownloadFile(.google.gca.aicode.v1main.DownloadFileRequest) -> (.google.gca.aicode.v1main.DownloadFileResponse)`
- `EliminateBattleModeArm(.google.gca.aicode.v1main.EliminateBattleModeArmRequest) -> (.google.gca.aicode.v1main.EliminateBattleModeArmResponse)`
- `EnableAgent(.google.gca.aicode.v1main.EnableAgentRequest) -> (.google.gca.aicode.v1main.EnableAgentResponse)`
- `EndBattleMode(.google.gca.aicode.v1main.EndBattleModeRequest) -> (.google.gca.aicode.v1main.EndBattleModeResponse)`
- `EnsureEnvironment(.google.gca.aicode.v1main.EnsureEnvironmentRequest) -> (.google.gca.aicode.v1main.EnsureEnvironmentResponse)`
- `FetchAdminControls(.google.gca.aicode.v1main.FetchAdminControlsRequest) -> (.google.gca.aicode.v1main.FetchAdminControlsResponse)`
- `FetchSandboxPort(.google.gca.aicode.v1main.FetchSandboxPortRequest) -> (.google.gca.aicode.v1main.FetchSandboxPortResponse)`
- `ForkConversation(.google.gca.aicode.v1main.ForkConversationRequest) -> (.google.gca.aicode.v1main.ForkConversationResponse)`
- `GenerateAgentAvatars(.google.gca.aicode.v1main.GenerateAgentAvatarsRequest) -> (.google.gca.aicode.v1main.GenerateAgentAvatarsResponse)`
- `GenerateConversationTitle(.google.gca.aicode.v1main.GenerateConversationTitleRequest) -> (.google.gca.aicode.v1main.GenerateConversationTitleResponse)`
- `GeneratePluginAccessToken(.google.gca.aicode.v1main.GeneratePluginAccessTokenRequest) -> (.google.gca.aicode.v1main.GeneratePluginAccessTokenResponse)`
- `GenerateText(.google.gca.aicode.v1main.GenerateTextRequest) -> (.google.gca.aicode.v1main.GenerateTextResponse)`
- `GetAgent(.google.gca.aicode.v1main.GetAgentRequest) -> (.google.gca.aicode.v1main.GetAgentResponse)`
- `GetAgentConfig(.google.gca.aicode.v1main.GetAgentConfigRequest) -> (.google.gca.aicode.v1main.GetAgentConfigResponse)`
- `GetAgentFeatureFlags(.google.gca.aicode.v1main.GetAgentFeatureFlagsRequest) -> (.google.gca.aicode.v1main.GetAgentFeatureFlagsResponse)`
- `GetAgentMemory(.google.gca.aicode.v1main.GetAgentMemoryRequest) -> (.google.gca.aicode.v1main.GetAgentMemoryResponse)`
- `GetAgentRemoteSession(.google.gca.aicode.v1main.GetAgentRemoteSessionRequest) -> (.google.gca.aicode.v1main.GetAgentRemoteSessionResponse)`
- `GetAgentRemoteSessionAttachment(.google.gca.aicode.v1main.GetAgentRemoteSessionAttachmentRequest) -> (.google.gca.aicode.v1main.GetAgentRemoteSessionAttachmentResponse)`
- `GetAgentRemoteSessionPresence(.google.gca.aicode.v1main.GetAgentRemoteSessionPresenceRequest) -> (.google.gca.aicode.v1main.GetAgentRemoteSessionPresenceResponse)`
- `GetAgentRemoteSessionReadReceipts(.google.gca.aicode.v1main.GetAgentRemoteSessionReadReceiptsRequest) -> (.google.gca.aicode.v1main.GetAgentRemoteSessionReadReceiptsResponse)`
- `GetAgentRemoteSessionUnreadStates(.google.gca.aicode.v1main.GetAgentRemoteSessionUnreadStatesRequest) -> (.google.gca.aicode.v1main.GetAgentRemoteSessionUnreadStatesResponse)`
- `GetCascadeNuxes(.google.gca.aicode.v1main.GetCascadeNuxesRequest) -> (.google.gca.aicode.v1main.GetCascadeNuxesResponse)`
- `GetChangelistStatus(.google.gca.aicode.v1main.GetChangelistStatusRequest) -> (.google.gca.aicode.v1main.GetChangelistStatusResponse)`
- `GetClientStorageItems(.google.gca.aicode.v1main.GetClientStorageItemsRequest) -> (.google.gca.aicode.v1main.GetClientStorageItemsResponse)`
- `GetCodeActionDiff(.google.gca.aicode.v1main.GetCodeActionDiffRequest) -> (.google.gca.aicode.v1main.GetCodeActionDiffResponse)`
- `GetConversation(.google.gca.aicode.v1main.GetConversationRequest) -> (.google.gca.aicode.v1main.GetConversationResponse)`
- `GetConversationSidecarLogs(.google.gca.aicode.v1main.GetConversationSidecarLogsRequest) -> (.google.gca.aicode.v1main.GetConversationSidecarLogsResponse)`
- `GetGitHubPullRequests(.google.gca.aicode.v1main.GetGitHubPullRequestsRequest) -> (.google.gca.aicode.v1main.GetGitHubPullRequestsResponse)`
- `GetMarketplaceCustomization(.google.gca.aicode.v1main.GetMarketplaceCustomizationRequest) -> (.google.gca.aicode.v1main.GetMarketplaceCustomizationResponse)`
- `GetMarketplaceFeatured(.google.gca.aicode.v1main.GetMarketplaceFeaturedRequest) -> (.google.gca.aicode.v1main.GetMarketplaceFeaturedResponse)`
- `GetMcpAppResource(.google.gca.aicode.v1main.GetMcpAppResourceRequest) -> (.google.gca.aicode.v1main.GetMcpAppResourceResponse)`
- `GetMendelFlags(.google.gca.aicode.v1main.GetMendelFlagsRequest) -> (.google.gca.aicode.v1main.GetMendelFlagsResponse)`
- `GetOperation(.google.longrunning.GetOperationRequest) -> (.google.longrunning.Operation)`
- `GetPermissionSettings(.google.gca.aicode.v1main.GetPermissionSettingsRequest) -> (.google.gca.aicode.v1main.GetPermissionSettingsResponse)`
- `GetPluginDetails(.google.gca.aicode.v1main.GetPluginDetailsRequest) -> (.google.gca.aicode.v1main.GetPluginDetailsResponse)`
- `GetPortableUserSettings(.google.gca.aicode.v1main.GetPortableUserSettingsRequest) -> (.google.gca.aicode.v1main.GetPortableUserSettingsResponse)`
- `GetSwarmOverview(.google.gca.aicode.v1main.GetSwarmOverviewRequest) -> (.google.gca.aicode.v1main.GetSwarmOverviewResponse)`
- `GetTrajectoryFileDiffs(.google.gca.aicode.v1main.GetTrajectoryFileDiffsRequest) -> (.google.gca.aicode.v1main.GetTrajectoryFileDiffsResponse)`
- `GetTurnDiff(.google.gca.aicode.v1main.GetTurnDiffRequest) -> (.google.gca.aicode.v1main.GetTurnDiffResponse)`
- `GetUserAccountSettings(.google.gca.aicode.v1main.GetUserAccountSettingsRequest) -> (.google.gca.aicode.v1main.GetUserAccountSettingsResponse)`
- `GetUserDataDeletionStatus(.google.gca.aicode.v1main.GetUserDataDeletionStatusRequest) -> (.google.gca.aicode.v1main.GetUserDataDeletionStatusResponse)`
- `GetUserProfile(.google.gca.aicode.v1main.GetUserProfileRequest) -> (.google.gca.aicode.v1main.GetUserProfileResponse)`
- `GetUserQuotaSummary(.google.gca.aicode.v1main.GetUserQuotaSummaryRequest) -> (.google.gca.aicode.v1main.GetUserQuotaSummaryResponse)`
- `GetVersionControlCommitDetails(.google.gca.aicode.v1main.GetVersionControlCommitDetailsRequest) -> (.google.gca.aicode.v1main.GetVersionControlCommitDetailsResponse)`
- `GetVersionControlState(.google.gca.aicode.v1main.GetVersionControlStateRequest) -> (.google.gca.aicode.v1main.GetVersionControlStateResponse)`
- `GetVoiceTrajectoryDebug(.google.gca.aicode.v1main.GetVoiceTrajectoryDebugRequest) -> (.exa.remote_agent_proxy_pb.VoiceTrajectory)`
- `HandleCascadeUserInteraction(.google.gca.aicode.v1main.HandleCascadeUserInteractionRequest) -> (.google.gca.aicode.v1main.HandleCascadeUserInteractionResponse)`
- `InstallCustomization(.google.gca.aicode.v1main.InstallCustomizationRequest) -> (.google.gca.aicode.v1main.InstallCustomizationResponse)`
- `InstallPlugin(.google.gca.aicode.v1main.InstallPluginRequest) -> (.google.gca.aicode.v1main.InstallPluginResponse)`
- `InvokeSubservice(.google.gca.aicode.v1main.InvokeSubserviceRequest) -> (.google.gca.aicode.v1main.InvokeSubserviceResponse)`
- `LaunchMcpApp(.google.gca.aicode.v1main.LaunchMcpAppRequest) -> (.google.gca.aicode.v1main.LaunchMcpAppResponse)`
- `ListAgentArtifacts(.google.gca.aicode.v1main.ListAgentArtifactsRequest) -> (.google.gca.aicode.v1main.ListAgentArtifactsResponse)`
- `ListAgentBlueprints(.google.gca.aicode.v1main.ListAgentBlueprintsRequest) -> (.google.gca.aicode.v1main.ListAgentBlueprintsResponse)`
- `ListAgentConfiguredPlugins(.google.gca.aicode.v1main.ListAgentConfiguredPluginsRequest) -> (.google.gca.aicode.v1main.ListAgentConfiguredPluginsResponse)`
- `ListAgentConversations(.google.gca.aicode.v1main.ListAgentConversationsRequest) -> (.google.gca.aicode.v1main.ListAgentConversationsResponse)`
- `ListAgentCoordinationMessages(.google.gca.aicode.v1main.ListAgentCoordinationMessagesRequest) -> (.google.gca.aicode.v1main.ListAgentCoordinationMessagesResponse)`
- `ListAgentFeedViews(.google.gca.aicode.v1main.ListAgentFeedViewsRequest) -> (.google.gca.aicode.v1main.ListAgentFeedViewsResponse)`
- `ListAgentFiles(.google.gca.aicode.v1main.ListAgentFilesRequest) -> (.google.gca.aicode.v1main.ListAgentFilesResponse)`
- `ListAgentInvitations(.google.gca.aicode.v1main.ListAgentInvitationsRequest) -> (.google.gca.aicode.v1main.ListAgentInvitationsResponse)`
- `ListAgentMemories(.google.gca.aicode.v1main.ListAgentMemoriesRequest) -> (.google.gca.aicode.v1main.ListAgentMemoriesResponse)`
- `ListAgentMemoryGroups(.google.gca.aicode.v1main.ListAgentMemoryGroupsRequest) -> (.google.gca.aicode.v1main.ListAgentMemoryGroupsResponse)`
- `ListAgentParticipants(.google.gca.aicode.v1main.ListAgentParticipantsRequest) -> (.google.gca.aicode.v1main.ListAgentParticipantsResponse)`
- `ListAgentRemoteSessionMessages(.google.gca.aicode.v1main.ListAgentRemoteSessionMessagesRequest) -> (.google.gca.aicode.v1main.ListAgentRemoteSessionMessagesResponse)`
- `ListAgentRemoteSessions(.google.gca.aicode.v1main.ListAgentRemoteSessionsRequest) -> (.google.gca.aicode.v1main.ListAgentRemoteSessionsResponse)`
- `ListAgentRuns(.google.gca.aicode.v1main.ListAgentRunsRequest) -> (.google.gca.aicode.v1main.ListAgentRunsResponse)`
- `ListAgentSidecars(.google.gca.aicode.v1main.ListAgentSidecarsRequest) -> (.google.gca.aicode.v1main.ListAgentSidecarsResponse)`
- `ListAgentTopicMergeSuggestions(.google.gca.aicode.v1main.ListAgentTopicMergeSuggestionsRequest) -> (.google.gca.aicode.v1main.ListAgentTopicMergeSuggestionsResponse)`
- `ListAgentTriggers(.google.gca.aicode.v1main.ListAgentTriggersRequest) -> (.google.gca.aicode.v1main.ListAgentTriggersResponse)`
- `ListAgentWorkspacePermissions(.google.gca.aicode.v1main.ListAgentWorkspacePermissionsRequest) -> (.google.gca.aicode.v1main.ListAgentWorkspacePermissionsResponse)`
- `ListAgents(.google.gca.aicode.v1main.ListAgentsRequest) -> (.google.gca.aicode.v1main.ListAgentsResponse)`
- `ListAvailableModels(.google.gca.aicode.v1main.ListAvailableModelsRequest) -> (.google.gca.aicode.v1main.ListAvailableModelsResponse)`
- `ListAvailableResources(.google.gca.aicode.v1main.ListAvailableResourcesRequest) -> (.google.gca.aicode.v1main.ListAvailableResourcesResponse)`
- `ListConversationSidecars(.google.gca.aicode.v1main.ListConversationSidecarsRequest) -> (.google.gca.aicode.v1main.ListConversationSidecarsResponse)`
- `ListConversations(.google.gca.aicode.v1main.ListConversationsRequest) -> (.google.gca.aicode.v1main.ListConversationsResponse)`
- `ListCustomizations(.google.gca.aicode.v1main.ListCustomizationsRequest) -> (.google.gca.aicode.v1main.ListCustomizationsResponse)`
- `ListEnvironmentSidecars(.google.gca.aicode.v1main.ListEnvironmentSidecarsRequest) -> (.google.gca.aicode.v1main.ListEnvironmentSidecarsResponse)`
- `ListEnvironments(.google.gca.aicode.v1main.ListEnvironmentsRequest) -> (.google.gca.aicode.v1main.ListEnvironmentsResponse)`
- `ListFollowedAgentThreads(.google.gca.aicode.v1main.ListFollowedAgentThreadsRequest) -> (.google.gca.aicode.v1main.ListFollowedAgentThreadsResponse)`
- `ListIdentities(.google.gca.aicode.v1main.ListIdentitiesRequest) -> (.google.gca.aicode.v1main.ListIdentitiesResponse)`
- `ListInstalledPlugins(.google.gca.aicode.v1main.ListInstalledPluginsRequest) -> (.google.gca.aicode.v1main.ListInstalledPluginsResponse)`
- `ListLocalMachines(.google.gca.aicode.v1main.ListLocalMachinesRequest) -> (.google.gca.aicode.v1main.ListLocalMachinesResponse)`
- `ListMcpServerTools(.google.gca.aicode.v1main.ListMcpServerToolsRequest) -> (.google.gca.aicode.v1main.ListMcpServerToolsResponse)`
- `ListPluginInstallations(.google.gca.aicode.v1main.ListPluginInstallationsRequest) -> (.google.gca.aicode.v1main.ListPluginInstallationsResponse)`
- `ListPlugins(.google.gca.aicode.v1main.ListPluginsRequest) -> (.google.gca.aicode.v1main.ListPluginsResponse)`
- `ListProjectResources(.google.gca.aicode.v1main.ListProjectResourcesRequest) -> (.google.gca.aicode.v1main.ListProjectResourcesResponse)`
- `ListProjects(.google.gca.aicode.v1main.ListProjectsRequest) -> (.google.gca.aicode.v1main.ListProjectsResponse)`
- `ListResourceProviders(.google.gca.aicode.v1main.ListResourceProvidersRequest) -> (.google.gca.aicode.v1main.ListResourceProvidersResponse)`
- `ListSlashCommands(.google.gca.aicode.v1main.ListSlashCommandsRequest) -> (.google.gca.aicode.v1main.ListSlashCommandsResponse)`
- `ListSwarmMembers(.google.gca.aicode.v1main.ListSwarmMembersRequest) -> (.google.gca.aicode.v1main.ListSwarmMembersResponse)`
- `ListSwarmMessages(.google.gca.aicode.v1main.ListSwarmMessagesRequest) -> (.google.gca.aicode.v1main.ListSwarmMessagesResponse)`
- `ListTerminals(.google.gca.aicode.v1main.ListTerminalsRequest) -> (.google.gca.aicode.v1main.ListTerminalsResponse)`
- `ListTriggerOptions(.google.gca.aicode.v1main.ListTriggerOptionsRequest) -> (.google.gca.aicode.v1main.ListTriggerOptionsResponse)`
- `ListTriggers(.google.gca.aicode.v1main.ListTriggersRequest) -> (.google.gca.aicode.v1main.ListTriggersResponse)`
- `ListUserCredentials(.google.gca.aicode.v1main.ListUserCredentialsRequest) -> (.google.gca.aicode.v1main.ListUserCredentialsResponse)`
- `ListUserPlugins(.google.gca.aicode.v1main.ListUserPluginsRequest) -> (.google.gca.aicode.v1main.ListUserPluginsResponse)`
- `ListVoiceTrajectories(.google.gca.aicode.v1main.ListVoiceTrajectoriesRequest) -> (.google.gca.aicode.v1main.ListVoiceTrajectoriesResponse)`
- `ListWorkspaces(.google.gca.aicode.v1main.ListWorkspacesRequest) -> (.google.gca.aicode.v1main.ListWorkspacesResponse)`
- `LookupRemoteControlCaches(.google.gca.aicode.v1main.LookupRemoteControlCachesRequest) -> (.google.gca.aicode.v1main.LookupRemoteControlCachesResponse)`
- `ManageAgentMembership(.google.gca.aicode.v1main.ManageAgentMembershipRequest) -> (.google.gca.aicode.v1main.ManageAgentMembershipResponse)`
- `ManageConversationSidecar(.google.gca.aicode.v1main.ManageConversationSidecarRequest) -> (.google.gca.aicode.v1main.ManageConversationSidecarResponse)`
- `MergeAgentRemoteTopics(.google.gca.aicode.v1main.MergeAgentRemoteTopicsRequest) -> (.google.gca.aicode.v1main.MergeAgentRemoteTopicsResponse)`
- `MigrateAgentToPool(.google.gca.aicode.v1main.MigrateAgentToPoolRequest) -> (.google.gca.aicode.v1main.MigrateAgentToPoolResponse)`
- `NotifyAgentRemoteSessionFollowers(.google.gca.aicode.v1main.NotifyAgentRemoteSessionFollowersRequest) -> (.google.gca.aicode.v1main.NotifyAgentRemoteSessionFollowersResponse)`
- `NotifyAgentRemoteSessionParent(.google.gca.aicode.v1main.NotifyAgentRemoteSessionParentRequest) -> (.google.gca.aicode.v1main.NotifyAgentRemoteSessionParentResponse)`
- `PreviewAgentRemoteTopicRoute(.google.gca.aicode.v1main.PreviewAgentRemoteTopicRouteRequest) -> (.google.gca.aicode.v1main.PreviewAgentRemoteTopicRouteResponse)`
- `ReadAgentFile(.google.gca.aicode.v1main.ReadAgentFileRequest) -> (.google.gca.aicode.v1main.ReadAgentFileResponse)`
- `ReadDir(.google.gca.aicode.v1main.ReadDirRequest) -> (.google.gca.aicode.v1main.ReadDirResponse)`
- `ReadFile(.google.gca.aicode.v1main.ReadFileRequest) -> (.google.gca.aicode.v1main.ReadFileResponse)`
- `ReadProjectResource(.google.gca.aicode.v1main.ReadProjectResourceRequest) -> (.google.gca.aicode.v1main.ReadProjectResourceResponse)`
- `RefreshWorkspaceWatch(.google.gca.aicode.v1main.RefreshWorkspaceWatchRequest) -> (.google.gca.aicode.v1main.RefreshWorkspaceWatchResponse)`
- `RegenerateAgentAvatar(.google.gca.aicode.v1main.RegenerateAgentAvatarRequest) -> (.google.gca.aicode.v1main.RegenerateAgentAvatarResponse)`
- `ReleaseTaskLease(.google.gca.aicode.v1main.ReleaseTaskLeaseRequest) -> (.google.gca.aicode.v1main.ReleaseTaskLeaseResponse)`
- `ReleaseWatcherLease(.google.gca.aicode.v1main.ReleaseWatcherLeaseRequest) -> (.google.gca.aicode.v1main.ReleaseWatcherLeaseResponse)`
- `RemovePermissionGrants(.google.gca.aicode.v1main.RemovePermissionGrantsRequest) -> (.google.gca.aicode.v1main.RemovePermissionGrantsResponse)`
- `RenewTriggerCredentials(.google.gca.aicode.v1main.RenewTriggerCredentialsRequest) -> (.google.gca.aicode.v1main.RenewTriggerCredentialsResponse)`
- `ReportAgentRemoteSessionPresence(.google.gca.aicode.v1main.ReportAgentRemoteSessionPresenceRequest) -> (.google.gca.aicode.v1main.ReportAgentRemoteSessionPresenceResponse)`
- `ReportAgentSurfaceLatency(.google.gca.aicode.v1main.ReportAgentSurfaceLatencyRequest) -> (.google.gca.aicode.v1main.ReportAgentSurfaceLatencyResponse)`
- `ReportCapsuleEvent(.google.gca.aicode.v1main.ReportCapsuleEventRequest) -> (.google.gca.aicode.v1main.ReportCapsuleEventResponse)`
- `ReportCapsuleHeartbeat(.google.gca.aicode.v1main.ReportCapsuleHeartbeatRequest) -> (.google.gca.aicode.v1main.ReportCapsuleHeartbeatResponse)`
- `ReportConversationFocus(.google.gca.aicode.v1main.ReportConversationFocusRequest) -> (.google.gca.aicode.v1main.ReportConversationFocusResponse)`
- `ReportEnvironmentSidecars(.google.gca.aicode.v1main.ReportEnvironmentSidecarsRequest) -> (.google.gca.aicode.v1main.ReportEnvironmentSidecarsResponse)`
- `ReportEvent(.google.gca.aicode.v1main.ReportEventRequest) -> (.google.gca.aicode.v1main.ReportEventResponse)`
- `RequestAgentQuota(.google.gca.aicode.v1main.RequestAgentQuotaRequest) -> (.google.gca.aicode.v1main.RequestAgentQuotaResponse)`
- `ResolveAgentConversationTopic(.google.gca.aicode.v1main.ResolveAgentConversationTopicRequest) -> (.google.gca.aicode.v1main.ResolveAgentConversationTopicResponse)`
- `ResolveAgentTopicMergeSuggestion(.google.gca.aicode.v1main.ResolveAgentTopicMergeSuggestionRequest) -> (.google.gca.aicode.v1main.ResolveAgentTopicMergeSuggestionResponse)`
- `ResolveWorkspaceLinks(.google.gca.aicode.v1main.ResolveWorkspaceLinksRequest) -> (.google.gca.aicode.v1main.ResolveWorkspaceLinksResponse)`
- `RevertCascadeToStep(.google.gca.aicode.v1main.RevertCascadeToStepRequest) -> (.google.gca.aicode.v1main.RevertCascadeToStepResponse)`
- `RunTrigger(.google.gca.aicode.v1main.RunTriggerRequest) -> (.google.gca.aicode.v1main.RunTriggerResponse)`
- `RunVersionControlAction(.google.gca.aicode.v1main.RunVersionControlActionRequest) -> (.google.gca.aicode.v1main.RunVersionControlActionResponse)`
- `SaveUserCredential(.google.gca.aicode.v1main.SaveUserCredentialRequest) -> (.google.gca.aicode.v1main.SaveUserCredentialResponse)`
- `SearchAgentRemoteSessionMessages(.google.gca.aicode.v1main.SearchAgentRemoteSessionMessagesRequest) -> (.google.gca.aicode.v1main.SearchAgentRemoteSessionMessagesResponse)`
- `SearchAgentRemoteSessions(.google.gca.aicode.v1main.SearchAgentRemoteSessionsRequest) -> (.google.gca.aicode.v1main.SearchAgentRemoteSessionsResponse)`
- `SearchAgentRemoteTopics(.google.gca.aicode.v1main.SearchAgentRemoteTopicsRequest) -> (.google.gca.aicode.v1main.SearchAgentRemoteTopicsResponse)`
- `SearchConversations(.google.gca.aicode.v1main.SearchConversationsRequest) -> (.google.gca.aicode.v1main.SearchConversationsResponse)`
- `SearchExtensions(.google.gca.aicode.v1main.SearchExtensionsRequest) -> (.google.gca.aicode.v1main.SearchExtensionsResponse)`
- `SearchFiles(.google.gca.aicode.v1main.SearchFilesRequest) -> (.google.gca.aicode.v1main.SearchFilesResponse)`
- `SearchGobRepos(.google.gca.aicode.v1main.SearchGobReposRequest) -> (.google.gca.aicode.v1main.SearchGobReposResponse)`
- `SearchMarketplace(.google.gca.aicode.v1main.SearchMarketplaceRequest) -> (.google.gca.aicode.v1main.SearchMarketplaceResponse)`
- `SendAgentOutboundRecoveryWake(.google.gca.aicode.v1main.SendAgentOutboundRecoveryWakeRequest) -> (.google.gca.aicode.v1main.SendAgentOutboundRecoveryWakeResponse)`
- `SendTerminalInput(.google.gca.aicode.v1main.SendTerminalInputRequest) -> (.google.gca.aicode.v1main.SendTerminalInputResponse)`
- `SendUserCascadeMessage(.google.gca.aicode.v1main.SendUserCascadeMessageRequest) -> (.google.gca.aicode.v1main.SendUserCascadeMessageResponse)`
- `SetAgentRemoteSessionFollower(.google.gca.aicode.v1main.SetAgentRemoteSessionFollowerRequest) -> (.google.gca.aicode.v1main.SetAgentRemoteSessionFollowerResponse)`
- `SetAgentRemoteSessionMessageReaction(.google.gca.aicode.v1main.SetAgentRemoteSessionMessageReactionRequest) -> (.google.gca.aicode.v1main.SetAgentRemoteSessionMessageReactionResponse)`
- `SetAgentTriggerPaused(.google.gca.aicode.v1main.SetAgentTriggerPausedRequest) -> (.google.gca.aicode.v1main.SetAgentTriggerPausedResponse)`
- `SetAgentWorkspacePermissions(.google.gca.aicode.v1main.SetAgentWorkspacePermissionsRequest) -> (.google.gca.aicode.v1main.SetAgentWorkspacePermissionsResponse)`
- `SetArtifactReviewMode(.google.gca.aicode.v1main.SetArtifactReviewModeRequest) -> (.google.gca.aicode.v1main.SetArtifactReviewModeResponse)`
- `SetBrowserJsExecutionPolicy(.google.gca.aicode.v1main.SetBrowserJsExecutionPolicyRequest) -> (.google.gca.aicode.v1main.SetBrowserJsExecutionPolicyResponse)`
- `SetCliSettings(.google.gca.aicode.v1main.SetCliSettingsRequest) -> (.google.gca.aicode.v1main.SetCliSettingsResponse)`
- `SetCustomizationEnabled(.google.gca.aicode.v1main.SetCustomizationEnabledRequest) -> (.google.gca.aicode.v1main.SetCustomizationEnabledResponse)`
- `SetPermissionPreset(.google.gca.aicode.v1main.SetPermissionPresetRequest) -> (.google.gca.aicode.v1main.SetPermissionPresetResponse)`
- `SetPluginDefaultAccount(.google.gca.aicode.v1main.SetPluginDefaultAccountRequest) -> (.google.gca.aicode.v1main.SetPluginDefaultAccountResponse)`
- `SetPluginSidecarArguments(.google.gca.aicode.v1main.SetPluginSidecarArgumentsRequest) -> (.google.gca.aicode.v1main.SetPluginSidecarArgumentsResponse)`
- `SetRemoteControlCache(.google.gca.aicode.v1main.SetRemoteControlCacheRequest) -> (.google.gca.aicode.v1main.SetRemoteControlCacheResponse)`
- `SetUserAccountSettings(.google.gca.aicode.v1main.SetUserAccountSettingsRequest) -> (.google.gca.aicode.v1main.SetUserAccountSettingsResponse)`
- `StartBattleMode(.google.gca.aicode.v1main.StartBattleModeRequest) -> (.google.gca.aicode.v1main.StartBattleModeResponse)`
- `StartCascade(.google.gca.aicode.v1main.StartCascadeRequest) -> (.google.gca.aicode.v1main.StartCascadeResponse)`
- `StartLocalPluginSignIn(.google.gca.aicode.v1main.StartLocalPluginSignInRequest) -> (.google.gca.aicode.v1main.StartLocalPluginSignInResponse)`
- `StartPluginOAuth(.google.gca.aicode.v1main.StartPluginOAuthRequest) -> (.google.gca.aicode.v1main.StartPluginOAuthResponse)`
- `StreamAgentStateUpdates(.google.gca.aicode.v1main.StreamAgentStateUpdatesRequest) -> (stream .google.gca.aicode.v1main.StreamAgentStateUpdatesResponse)`
- `StreamAudioTranscription(stream .google.gca.aicode.v1main.StreamAudioTranscriptionRequest) -> (stream .google.gca.aicode.v1main.StreamAudioTranscriptionResponse)`
- `StreamPreviewAgentRemoteTopicRoute(.google.gca.aicode.v1main.PreviewAgentRemoteTopicRouteRequest) -> (stream .google.gca.aicode.v1main.StreamPreviewAgentRemoteTopicRouteResponse)`
- `StreamSubservice(.google.gca.aicode.v1main.InvokeSubserviceRequest) -> (stream .google.gca.aicode.v1main.InvokeSubserviceResponse)`
- `StreamTerminalOutput(.google.gca.aicode.v1main.StreamTerminalOutputRequest) -> (stream .google.gca.aicode.v1main.StreamTerminalOutputResponse)`
- `StreamVoice(stream .google.gca.aicode.v1main.StreamVoiceRequest) -> (stream .google.gca.aicode.v1main.StreamVoiceResponse)`
- `SummarizeVoiceChat(.google.gca.aicode.v1main.SummarizeVoiceChatRequest) -> (.google.gca.aicode.v1main.SummarizeVoiceChatResponse)`
- `SyncAgentEnvironment(.google.gca.aicode.v1main.SyncAgentEnvironmentRequest) -> (.google.gca.aicode.v1main.SyncAgentEnvironmentResponse)`
- `SyncPluginInstallations(.google.gca.aicode.v1main.SyncPluginInstallationsRequest) -> (.google.gca.aicode.v1main.SyncPluginInstallationsResponse)`
- `TranscribeAudio(.google.gca.aicode.v1main.TranscribeAudioRequest) -> (.google.gca.aicode.v1main.TranscribeAudioResponse)`
- `UninstallCustomization(.google.gca.aicode.v1main.UninstallCustomizationRequest) -> (.google.gca.aicode.v1main.UninstallCustomizationResponse)`
- `UninstallPlugin(.google.gca.aicode.v1main.UninstallPluginRequest) -> (.google.gca.aicode.v1main.UninstallPluginResponse)`
- `UnmergeAgentRemoteTopic(.google.gca.aicode.v1main.UnmergeAgentRemoteTopicRequest) -> (.google.gca.aicode.v1main.UnmergeAgentRemoteTopicResponse)`
- `UpdateAgent(.google.gca.aicode.v1main.UpdateAgentRequest) -> (.google.gca.aicode.v1main.UpdateAgentResponse)`
- `UpdateAgentAccess(.google.gca.aicode.v1main.UpdateAgentAccessRequest) -> (.google.gca.aicode.v1main.UpdateAgentAccessResponse)`
- `UpdateAgentConfig(.google.gca.aicode.v1main.UpdateAgentConfigRequest) -> (.google.gca.aicode.v1main.UpdateAgentConfigResponse)`
- `UpdateAgentFeedView(.google.gca.aicode.v1main.UpdateAgentFeedViewRequest) -> (.google.gca.aicode.v1main.UpdateAgentFeedViewResponse)`
- `UpdateAgentPlugins(.google.gca.aicode.v1main.UpdateAgentPluginsRequest) -> (.google.gca.aicode.v1main.UpdateAgentPluginsResponse)`
- `UpdateAgentRemoteSession(.google.gca.aicode.v1main.UpdateAgentRemoteSessionRequest) -> (.google.gca.aicode.v1main.UpdateAgentRemoteSessionResponse)`
- `UpdateAgentRemoteSessionViewerState(.google.gca.aicode.v1main.UpdateAgentRemoteSessionViewerStateRequest) -> (.google.gca.aicode.v1main.UpdateAgentRemoteSessionViewerStateResponse)`
- `UpdateClientStorageItems(.google.gca.aicode.v1main.UpdateClientStorageItemsRequest) -> (.google.gca.aicode.v1main.UpdateClientStorageItemsResponse)`
- `UpdatePermissionSettings(.google.gca.aicode.v1main.UpdatePermissionSettingsRequest) -> (.google.gca.aicode.v1main.UpdatePermissionSettingsResponse)`
- `UpdatePortableUserSettings(.google.gca.aicode.v1main.UpdatePortableUserSettingsRequest) -> (.google.gca.aicode.v1main.UpdatePortableUserSettingsResponse)`
- `UpdateProject(.google.gca.aicode.v1main.UpdateProjectRequest) -> (.google.gca.aicode.v1main.UpdateProjectResponse)`
- `UpdateProjectResources(.google.gca.aicode.v1main.UpdateProjectResourcesRequest) -> (.google.gca.aicode.v1main.UpdateProjectResourcesResponse)`
- `UpdateTrigger(.google.gca.aicode.v1main.UpdateTriggerRequest) -> (.google.gca.aicode.v1main.UpdateTriggerResponse)`
- `UploadAgentRemoteSessionAttachment(.google.gca.aicode.v1main.UploadAgentRemoteSessionAttachmentRequest) -> (.google.gca.aicode.v1main.UploadAgentRemoteSessionAttachmentResponse)`
- `UploadProjectFile(.google.gca.aicode.v1main.UploadProjectFileRequest) -> (.google.gca.aicode.v1main.UploadProjectFileResponse)`
- `UploadSkill(.google.gca.aicode.v1main.UploadSkillRequest) -> (.google.gca.aicode.v1main.UploadSkillResponse)`
- `UpsertAgentTopicMergeSuggestion(.google.gca.aicode.v1main.UpsertAgentTopicMergeSuggestionRequest) -> (.google.gca.aicode.v1main.UpsertAgentTopicMergeSuggestionResponse)`
- `UpsertConversationConfig(.google.gca.aicode.v1main.UpsertConversationConfigRequest) -> (.google.gca.aicode.v1main.UpsertConversationConfigResponse)`
- `WatchTopics(.google.gca.aicode.v1main.WatchTopicsRequest) -> (stream .google.gca.aicode.v1main.WatchTopicsResponse)`
- `WriteAgentFile(.google.gca.aicode.v1main.WriteAgentFileRequest) -> (.google.gca.aicode.v1main.WriteAgentFileResponse)`

### `google.internal.cloud.code.v1internal.JetskiService` (21 methods)
- Source descriptor: `google/internal/cloud/code/v1internal/jetski_service.proto`

- `BattleModeAutoTrigger(.google.internal.cloud.code.v1internal.BattleModeAutoTriggerRequest) -> (.google.internal.cloud.code.v1internal.BattleModeAutoTriggerResponse)`
- `BattleModeOverrides(.google.internal.cloud.code.v1internal.BattleModeOverridesRequest) -> (.google.internal.cloud.code.v1internal.BattleModeOverridesResponse)`
- `CheckUrlAntivirus(.google.internal.cloud.code.v1internal.CheckUrlAntivirusRequest) -> (.google.internal.cloud.code.v1internal.CheckUrlAntivirusResponse)`
- `CheckUrlDenylist(.google.internal.cloud.code.v1internal.CheckUrlDenylistRequest) -> (.google.internal.cloud.code.v1internal.CheckUrlDenylistResponse)`
- `FetchFromTrawlerCache(.google.internal.cloud.code.v1internal.FetchFromTrawlerCacheRequest) -> (.google.internal.cloud.code.v1internal.FetchFromTrawlerCacheResponse)`
- `FetchUserInfo(.google.internal.cloud.code.v1internal.FetchUserInfoRequest) -> (.google.internal.cloud.code.v1internal.FetchUserInfoResponse)`
- `GetAgentPlugin(.google.internal.cloud.code.v1internal.GetAgentPluginRequest) -> (.google.internal.cloud.code.v1internal.AgentPlugin)`
- `GetBundleWriteMint(.google.internal.cloud.code.v1internal.GetBundleWriteMintRequest) -> (.google.internal.cloud.code.v1internal.GetBundleWriteMintResponse)`
- `GetHealth(.google.internal.cloud.code.v1internal.GetHealthRequest) -> (.google.internal.cloud.code.v1internal.Health)`
- `ListAgentPlugins(.google.internal.cloud.code.v1internal.ListAgentPluginsRequest) -> (.google.internal.cloud.code.v1internal.ListAgentPluginsResponse)`
- `ListBuildWithGooglePlugins(.google.internal.cloud.code.v1internal.ListBuildWithGooglePluginsRequest) -> (.google.internal.cloud.code.v1internal.ListBuildWithGooglePluginsResponse)`
- `ListCascadeNuxes(.google.internal.cloud.code.v1internal.ListCascadeNuxesRequest) -> (.google.internal.cloud.code.v1internal.ListCascadeNuxesResponse)`
- `ListWebDocsOptions(.google.internal.cloud.code.v1internal.ListWebDocsOptionsRequest) -> (.google.internal.cloud.code.v1internal.ListWebDocsOptionsResponse)`
- `ProvisionConversationBundleDir(.google.internal.cloud.code.v1internal.ProvisionConversationBundleDirRequest) -> (.google.internal.cloud.code.v1internal.ProvisionConversationBundleDirResponse)`
- `RecordTrajectoryAnalytics(.google.internal.cloud.code.v1internal.RecordTrajectoryAnalyticsRequest) -> (.google.internal.cloud.code.v1internal.RecordTrajectoryAnalyticsResponse)`
- `RegisterInteraction(.google.internal.cloud.code.v1internal.RegisterInteractionRequest) -> (.google.internal.cloud.code.v1internal.RegisterInteractionResponse)`
- `RewriteUri(.google.internal.cloud.code.v1internal.RewriteUriRequest) -> (.google.internal.cloud.code.v1internal.RewriteUriResponse)`
- `SetUserSettings(.google.internal.cloud.code.v1internal.SetUserSettingsRequest) -> (.google.internal.cloud.code.v1internal.SetUserSettingsResponse)`
- `TabChat(.google.internal.cloud.code.v1internal.TabChatRequest) -> (stream .google.internal.cloud.code.v1internal.TabChatResponse)`
- `UploadPerformanceProfile(.google.internal.cloud.code.v1internal.UploadPerformanceProfileRequest) -> (.google.internal.cloud.code.v1internal.UploadPerformanceProfileResponse)`
- `WriteTrajectoryACLs(.google.internal.cloud.code.v1internal.WriteTrajectoryACLsRequest) -> (.google.internal.cloud.code.v1internal.WriteTrajectoryACLsResponse)`

### `google.internal.cloud.code.v1internal.PredictionService` (9 methods)
- Source descriptor: `google/internal/cloud/code/v1internal/prediction_service.proto`

- `ClaimBankedQuotaReset(.google.internal.cloud.code.v1internal.ClaimBankedQuotaResetRequest) -> (.google.internal.cloud.code.v1internal.ClaimBankedQuotaResetResponse)`
- `CountTokens(.google.internal.cloud.code.v1internal.CountTokensRequest) -> (.google.internal.cloud.code.v1internal.CountTokensResponse)`
- `FetchAvailableModels(.google.internal.cloud.code.v1internal.FetchAvailableModelsRequest) -> (.google.internal.cloud.code.v1internal.FetchAvailableModelsResponse)`
- `GenerateContent(.google.internal.cloud.code.v1internal.GenerateContentRequest) -> (.google.internal.cloud.code.v1internal.GenerateContentResponse)`
- `LookupMedia(.google.internal.cloud.code.v1internal.LookupMediaRequest) -> (.google.internal.cloud.code.v1internal.LookupMediaResponse)`
- `RetrieveUserQuota(.google.internal.cloud.code.v1internal.RetrieveUserQuotaRequest) -> (.google.internal.cloud.code.v1internal.RetrieveUserQuotaResponse)`
- `RetrieveUserQuotaSummary(.google.internal.cloud.code.v1internal.RetrieveUserQuotaSummaryRequest) -> (.google.internal.cloud.code.v1internal.RetrieveUserQuotaSummaryResponse)`
- `StreamGenerateContent(.google.internal.cloud.code.v1internal.GenerateContentRequest) -> (stream .google.internal.cloud.code.v1internal.GenerateContentResponse)`
- `UploadMedia(.google.internal.cloud.code.v1internal.UploadMediaRequest) -> (.google.internal.cloud.code.v1internal.UploadMediaResponse)`

### `google.ai.generativelanguage.v1main.GenerativeService` (22 methods)
- Source descriptor: `google/ai/generativelanguage/v1main/generative_service.proto`

- `AsyncGenerateContent(.google.ai.generativelanguage.v1main.GenerateContentRequest) -> (.google.ai.generativelanguage.v1main.AsyncGenerateContentResponse)`
- `BatchEmbedContents(.google.ai.generativelanguage.v1main.BatchEmbedContentsRequest) -> (.google.ai.generativelanguage.v1main.BatchEmbedContentsResponse)`
- `BidiGenerateContent(stream .google.ai.generativelanguage.v1main.BidiGenerateContentClientMessage) -> (stream .google.ai.generativelanguage.v1main.BidiGenerateContentServerMessage)`
- `BidiGenerateContentConstrained(stream .google.ai.generativelanguage.v1main.BidiGenerateContentClientMessage) -> (stream .google.ai.generativelanguage.v1main.BidiGenerateContentServerMessage)`
- `BidiGenerateMusic(stream .google.ai.generativelanguage.v1main.BidiGenerateMusicClientMessage) -> (stream .google.ai.generativelanguage.v1main.BidiGenerateMusicServerMessage)`
- `CancelAsyncGenerateContent(.google.ai.generativelanguage.v1main.CancelAsyncGenerateContentRequest) -> (.google.ai.generativelanguage.v1main.AsyncGenerateContentResponse)`
- `ComputeCompletionLikelihood(.google.ai.generativelanguage.v1main.ComputeCompletionLikelihoodRequest) -> (.google.ai.generativelanguage.v1main.ComputeCompletionLikelihoodResponse)`
- `CountTokens(.google.ai.generativelanguage.v1main.CountTokensRequest) -> (.google.ai.generativelanguage.v1main.CountTokensResponse)`
- `DecryptThoughtSignatures(.google.ai.generativelanguage.v1main.DecryptThoughtSignaturesRequest) -> (.google.ai.generativelanguage.v1main.DecryptThoughtSignaturesResponse)`
- `EmbedContent(.google.ai.generativelanguage.v1main.EmbedContentRequest) -> (.google.ai.generativelanguage.v1main.EmbedContentResponse)`
- `EncryptThoughtSignatures(.google.ai.generativelanguage.v1main.EncryptThoughtSignaturesRequest) -> (.google.ai.generativelanguage.v1main.EncryptThoughtSignaturesResponse)`
- `GenerateAnswer(.google.ai.generativelanguage.v1main.GenerateAnswerRequest) -> (.google.ai.generativelanguage.v1main.GenerateAnswerResponse)`
- `GenerateContent(.google.ai.generativelanguage.v1main.GenerateContentRequest) -> (.google.ai.generativelanguage.v1main.GenerateContentResponse)`
- `GenerateContentPerUserQuota(.google.ai.generativelanguage.v1main.GenerateContentRequest) -> (.google.ai.generativelanguage.v1main.GenerateContentResponse)`
- `GenerateSpeech(.google.ai.generativelanguage.v1main.GenerateSpeechRequest) -> (.google.ai.generativelanguage.v1main.GenerateSpeechResponse)`
- `GenerateVideo(.google.ai.generativelanguage.v1main.GenerateVideoRequest) -> (.google.ai.generativelanguage.v1main.GenerateVideoResponse)`
- `GetAsyncGenerateContentResponse(.google.ai.generativelanguage.v1main.GetAsyncGenerateContentRequest) -> (.google.ai.generativelanguage.v1main.AsyncGenerateContentResponse)`
- `GetUsage(.google.ai.generativelanguage.v1main.GetUsageRequest) -> (.google.ai.generativelanguage.v1main.GetUsageResponse)`
- `GetUsagePerUserQuota(.google.ai.generativelanguage.v1main.GetUsageRequest) -> (.google.ai.generativelanguage.v1main.GetUsageResponse)`
- `StreamAsyncGenerateContentResponse(.google.ai.generativelanguage.v1main.StreamAsyncGenerateContentRequest) -> (stream .google.ai.generativelanguage.v1main.AsyncGenerateContentResponse)`
- `StreamGenerateContent(.google.ai.generativelanguage.v1main.GenerateContentRequest) -> (stream .google.ai.generativelanguage.v1main.GenerateContentResponse)`
- `StreamGenerateContentPerUserQuota(.google.ai.generativelanguage.v1main.GenerateContentRequest) -> (stream .google.ai.generativelanguage.v1main.GenerateContentResponse)`

### `exa.seat_management_pb.SeatManagementService` (96 methods)
- Source descriptor: `third_party/jetski/seat_management_pb/seat_management.proto`

- `AcceptTermsOfService(.exa.seat_management_pb.AcceptTermsOfServiceRequest) -> (.exa.seat_management_pb.AcceptTermsOfServiceResponse)`
- `AddExtraFlexCreditsInternal(.exa.seat_management_pb.AddExtraFlexCreditsInternalRequest) -> (.exa.seat_management_pb.AddExtraFlexCreditsInternalResponse)`
- `AddTeamDomain(.exa.seat_management_pb.AddTeamDomainRequest) -> (.exa.seat_management_pb.AddTeamDomainResponse)`
- `AddTeamDomainInternal(.exa.seat_management_pb.AddTeamDomainInternalRequest) -> (.exa.seat_management_pb.AddTeamDomainInternalResponse)`
- `AddUserRole(.exa.seat_management_pb.AddUserRoleRequest) -> (.exa.seat_management_pb.AddUserRoleResponse)`
- `BulkEditUserApprovals(.exa.seat_management_pb.BulkEditUserApprovalsRequest) -> (.exa.seat_management_pb.BulkEditUserApprovalsResponse)`
- `BulkEditUserApprovalsInternal(.exa.seat_management_pb.BulkEditUserApprovalsInternalRequest) -> (.exa.seat_management_pb.BulkEditUserApprovalsInternalResponse)`
- `BulkUpdateUserRoles(.exa.seat_management_pb.BulkUpdateUserRolesRequest) -> (.exa.seat_management_pb.BulkUpdateUserRolesResponse)`
- `ConnectGithubAccount(.exa.seat_management_pb.ConnectGithubAccountRequest) -> (.exa.seat_management_pb.ConnectGithubAccountResponse)`
- `ConnectNetlifyAccount(.exa.seat_management_pb.ConnectNetlifyAccountRequest) -> (.exa.seat_management_pb.ConnectNetlifyAccountResponse)`
- `CreateRole(.exa.seat_management_pb.CreateRoleRequest) -> (.exa.seat_management_pb.CreateRoleResponse)`
- `CreateTeamApiSecret(.exa.seat_management_pb.CreateTeamApiSecretRequest) -> (.exa.seat_management_pb.CreateTeamApiSecretResponse)`
- `DeleteApiKey(.exa.seat_management_pb.DeleteApiKeyRequest) -> (.exa.seat_management_pb.DeleteApiKeyResponse)`
- `DeleteProfilePicture(.exa.seat_management_pb.DeleteProfilePictureRequest) -> (.exa.seat_management_pb.DeleteProfilePictureResponse)`
- `DeleteRole(.exa.seat_management_pb.DeleteRoleRequest) -> (.exa.seat_management_pb.DeleteRoleResponse)`
- `DeleteTeam(.exa.seat_management_pb.DeleteTeamRequest) -> (.exa.seat_management_pb.DeleteTeamResponse)`
- `DeleteTeamApiSecret(.exa.seat_management_pb.DeleteTeamApiSecretRequest) -> (.exa.seat_management_pb.DeleteTeamApiSecretResponse)`
- `DeleteTeamDomain(.exa.seat_management_pb.DeleteTeamDomainRequest) -> (.exa.seat_management_pb.DeleteTeamDomainResponse)`
- `DeleteTeamDomainInternal(.exa.seat_management_pb.DeleteTeamDomainInternalRequest) -> (.exa.seat_management_pb.DeleteTeamDomainInternalResponse)`
- `DeleteUser(.exa.seat_management_pb.DeleteUserRequest) -> (.exa.seat_management_pb.DeleteUserResponse)`
- `DeleteUserApiProviderKey(.exa.seat_management_pb.DeleteUserApiProviderKeyRequest) -> (.exa.seat_management_pb.DeleteUserApiProviderKeyResponse)`
- `DisconnectGithubAccount(.exa.seat_management_pb.DisconnectGithubAccountRequest) -> (.exa.seat_management_pb.DisconnectGithubAccountResponse)`
- `DisconnectNetlifyAccount(.exa.seat_management_pb.DisconnectNetlifyAccountRequest) -> (.exa.seat_management_pb.DisconnectNetlifyAccountResponse)`
- `GetAllTeamApiSecrets(.exa.seat_management_pb.GetAllTeamApiSecretsRequest) -> (.exa.seat_management_pb.GetAllTeamApiSecretsResponse)`
- `GetApiKeySummary(.exa.seat_management_pb.GetApiKeySummaryRequest) -> (.exa.seat_management_pb.GetApiKeySummaryResponse)`
- `GetCascadeAnalytics(.exa.seat_management_pb.GetCascadeAnalyticsRequest) -> (.exa.seat_management_pb.GetCascadeAnalyticsResponse)`
- `GetCurrentUser(.exa.seat_management_pb.GetCurrentUserRequest) -> (.exa.seat_management_pb.GetCurrentUserResponse)`
- `GetGitHubAccessToken(.exa.seat_management_pb.GetGitHubAccessTokenRequest) -> (.exa.seat_management_pb.GetGitHubAccessTokenResponse)`
- `GetGitHubAccountStatus(.exa.seat_management_pb.GetGitHubAccountStatusRequest) -> (.exa.seat_management_pb.GetGitHubAccountStatusResponse)`
- `GetGroups(.exa.seat_management_pb.GetGroupsRequest) -> (.exa.seat_management_pb.GetGroupsResponse)`
- `GetMucsInfo(.exa.seat_management_pb.GetMucsInfoRequest) -> (.exa.seat_management_pb.GetMucsInfoResponse)`
- `GetNetlifyAccountStatus(.exa.seat_management_pb.GetNetlifyAccountStatusRequest) -> (.exa.seat_management_pb.GetNetlifyAccountStatusResponse)`
- `GetOneTimeAuthToken(.exa.seat_management_pb.GetOneTimeAuthTokenRequest) -> (.exa.seat_management_pb.GetOneTimeAuthTokenResponse)`
- `GetPlanStatus(.exa.seat_management_pb.GetPlanStatusRequest) -> (.exa.seat_management_pb.GetPlanStatusResponse)`
- `GetPreapprovalForUser(.exa.seat_management_pb.GetPreapprovalForUserRequest) -> (.exa.seat_management_pb.GetPreapprovalForUserResponse)`
- `GetPreapprovalMetadata(.exa.seat_management_pb.GetPreapprovalMetadataRequest) -> (.exa.seat_management_pb.GetPreapprovalMetadataResponse)`
- `GetPreapprovals(.exa.seat_management_pb.GetPreapprovalsRequest) -> (.exa.seat_management_pb.GetPreapprovalsResponse)`
- `GetProfileData(.exa.seat_management_pb.GetProfileDataRequest) -> (.exa.seat_management_pb.GetProfileDataResponse)`
- `GetProfilePicturePresignedUploadUrl(.exa.seat_management_pb.GetProfilePicturePresignedUploadUrlRequest) -> (.exa.seat_management_pb.GetProfilePicturePresignedUploadUrlResponse)`
- `GetPublicProfile(.exa.seat_management_pb.GetPublicProfileRequest) -> (.exa.seat_management_pb.GetPublicProfileResponse)`
- `GetRoles(.exa.seat_management_pb.GetRolesRequest) -> (.exa.seat_management_pb.GetRolesResponse)`
- `GetRolesForUser(.exa.seat_management_pb.GetRolesForUserRequest) -> (.exa.seat_management_pb.GetRolesForUserResponse)`
- `GetSSOProvider(.exa.seat_management_pb.GetSSOProviderRequest) -> (.exa.seat_management_pb.GetSSOProviderResponse)`
- `GetSetUserApiProviderKeys(.exa.seat_management_pb.GetSetUserApiProviderKeysRequest) -> (.exa.seat_management_pb.GetSetUserApiProviderKeysResponse)`
- `GetTeamConfigRecord(.exa.seat_management_pb.GetTeamConfigRecordRequest) -> (.exa.seat_management_pb.GetTeamConfigRecordResponse)`
- `GetTeamCreditEntries(.exa.seat_management_pb.GetTeamCreditEntriesRequest) -> (.exa.seat_management_pb.GetTeamCreditEntriesResponse)`
- `GetTeamInfo(.exa.seat_management_pb.GetTeamInfoRequest) -> (.exa.seat_management_pb.GetTeamInfoResponse)`
- `GetTeamMetadata(.exa.seat_management_pb.GetTeamMetadataRequest) -> (.exa.seat_management_pb.GetTeamMetadataResponse)`
- `GetTeamSettings(.exa.seat_management_pb.GetTeamSettingsRequest) -> (.exa.seat_management_pb.GetTeamSettingsResponse)`
- `GetTeamsFeatures(.exa.seat_management_pb.GetTeamsFeaturesRequest) -> (.exa.seat_management_pb.GetTeamsFeaturesResponse)`
- `GetTeamsFeaturesInternal(.exa.seat_management_pb.GetTeamsFeaturesInternalRequest) -> (.exa.seat_management_pb.GetTeamsFeaturesInternalResponse)`
- `GetTermsOfService(.exa.seat_management_pb.GetTermsOfServiceRequest) -> (.exa.seat_management_pb.GetTermsOfServiceResponse)`
- `GetUserNotifications(.exa.seat_management_pb.GetUserNotificationsRequest) -> (.exa.seat_management_pb.GetUserNotificationsResponse)`
- `GetUserStatus(.exa.seat_management_pb.GetUserStatusRequest) -> (.exa.seat_management_pb.GetUserStatusResponse)`
- `GetUserSubscription(.exa.seat_management_pb.GetUserSubscriptionRequest) -> (.exa.seat_management_pb.GetUserSubscriptionResponse)`
- `GetUsers(.exa.seat_management_pb.GetUsersRequest) -> (.exa.seat_management_pb.GetUsersResponse)`
- `GetWrapped2024(.exa.seat_management_pb.GetWrapped2024Request) -> (.exa.seat_management_pb.GetWrapped2024Response)`
- `GrantPreapproval(.exa.seat_management_pb.GrantPreapprovalRequest) -> (.exa.seat_management_pb.GrantPreapprovalResponse)`
- `IsUsernameAvailable(.exa.seat_management_pb.IsUsernameAvailableRequest) -> (.exa.seat_management_pb.IsUsernameAvailableResponse)`
- `IsValidReferralCode(.exa.seat_management_pb.IsValidReferralCodeRequest) -> (.exa.seat_management_pb.IsValidReferralCodeResponse)`
- `ListTeamDomains(.exa.seat_management_pb.ListTeamDomainsRequest) -> (.exa.seat_management_pb.ListTeamDomainsResponse)`
- `ListTeamDomainsInternal(.exa.seat_management_pb.ListTeamDomainsInternalRequest) -> (.exa.seat_management_pb.ListTeamDomainsInternalResponse)`
- `LogOutUser(.exa.seat_management_pb.LogOutUserRequest) -> (.exa.seat_management_pb.LogOutUserResponse)`
- `MigrateApiKey(.exa.seat_management_pb.MigrateApiKeyRequest) -> (.exa.seat_management_pb.MigrateApiKeyResponse)`
- `ProcessReferralCode(.exa.seat_management_pb.ProcessReferralCodeRequest) -> (.exa.seat_management_pb.ProcessReferralCodeResponse)`
- `ProfilePictureUploadComplete(.exa.seat_management_pb.ProfilePictureUploadCompleteRequest) -> (.exa.seat_management_pb.ProfilePictureUploadCompleteResponse)`
- `RefreshTeamInviteId(.exa.seat_management_pb.RefreshTeamInviteIdRequest) -> (.exa.seat_management_pb.RefreshTeamInviteIdResponse)`
- `RegisterGdmUser(.exa.seat_management_pb.RegisterGdmUserRequest) -> (.exa.seat_management_pb.RegisterGdmUserResponse)`
- `RegisterUser(.exa.seat_management_pb.RegisterUserRequest) -> (.exa.seat_management_pb.RegisterUserResponse)`
- `RejectPreapproval(.exa.seat_management_pb.RejectPreapprovalRequest) -> (.exa.seat_management_pb.RejectPreapprovalResponse)`
- `RemoveUserFromTeam(.exa.seat_management_pb.RemoveUserFromTeamRequest) -> (.exa.seat_management_pb.RemoveUserFromTeamResponse)`
- `RemoveUserRole(.exa.seat_management_pb.RemoveUserRoleRequest) -> (.exa.seat_management_pb.RemoveUserRoleResponse)`
- `RequestTeamAccess(.exa.seat_management_pb.RequestTeamAccessRequest) -> (.exa.seat_management_pb.RequestTeamAccessResponse)`
- `RevokePreapproval(.exa.seat_management_pb.RevokePreapprovalRequest) -> (.exa.seat_management_pb.RevokePreapprovalResponse)`
- `SaveSSOProvider(.exa.seat_management_pb.SaveSSOProviderRequest) -> (.exa.seat_management_pb.SaveSSOProviderResponse)`
- `SendEmailVerification(.exa.seat_management_pb.SendEmailVerificationRequest) -> (.exa.seat_management_pb.SendEmailVerificationResponse)`
- `SendPhoneVerification(.exa.seat_management_pb.SendPhoneVerificationRequest) -> (.exa.seat_management_pb.SendPhoneVerificationResponse)`
- `SetTeamsFeatures(.exa.seat_management_pb.SetTeamsFeaturesRequest) -> (.exa.seat_management_pb.SetTeamsFeaturesResponse)`
- `SetUserApiProviderKey(.exa.seat_management_pb.SetUserApiProviderKeyRequest) -> (.exa.seat_management_pb.SetUserApiProviderKeyResponse)`
- `UpdateCascadeWebSearchEnabled(.exa.seat_management_pb.UpdateCascadeWebSearchEnabledRequest) -> (.exa.seat_management_pb.UpdateCascadeWebSearchEnabledResponse)`
- `UpdateInboundSource(.exa.seat_management_pb.UpdateInboundSourceRequest) -> (.exa.seat_management_pb.UpdateInboundSourceResponse)`
- `UpdateName(.exa.seat_management_pb.UpdateNameRequest) -> (.exa.seat_management_pb.UpdateNameResponse)`
- `UpdateOccupation(.exa.seat_management_pb.UpdateOccupationRequest) -> (.exa.seat_management_pb.UpdateOccupationResponse)`
- `UpdateProfile(.exa.seat_management_pb.UpdateProfileRequest) -> (.exa.seat_management_pb.UpdateProfileResponse)`
- `UpdateProfileVisibility(.exa.seat_management_pb.UpdateProfileVisibilityRequest) -> (.exa.seat_management_pb.UpdateProfileVisibilityResponse)`
- `UpdateRole(.exa.seat_management_pb.UpdateRoleRequest) -> (.exa.seat_management_pb.UpdateRoleResponse)`
- `UpdateTeamApiSecret(.exa.seat_management_pb.UpdateTeamApiSecretRequest) -> (.exa.seat_management_pb.UpdateTeamApiSecretResponse)`
- `UpdateTeamConfig(.exa.seat_management_pb.UpdateTeamConfigRequest) -> (.exa.seat_management_pb.UpdateTeamConfigResponse)`
- `UpdateTeamConfigExternal(.exa.seat_management_pb.UpdateTeamConfigExternalRequest) -> (.exa.seat_management_pb.UpdateTeamConfigExternalResponse)`
- `UpdateTeamsFeaturesInternal(.exa.seat_management_pb.UpdateTeamsFeaturesInternalRequest) -> (.exa.seat_management_pb.UpdateTeamsFeaturesInternalResponse)`
- `UpdateUserAccountSettings(.exa.seat_management_pb.UpdateUserAccountSettingsRequest) -> (.exa.seat_management_pb.UpdateUserAccountSettingsResponse)`
- `UpdateUserFeaturesInternal(.exa.seat_management_pb.UpdateUserFeaturesInternalRequest) -> (.exa.seat_management_pb.UpdateUserFeaturesInternalResponse)`
- `UpdateUserRoles(.exa.seat_management_pb.UpdateUserRolesRequest) -> (.exa.seat_management_pb.UpdateUserRolesResponse)`
- `UpdateUsername(.exa.seat_management_pb.UpdateUsernameRequest) -> (.exa.seat_management_pb.UpdateUsernameResponse)`
- `UserSSOLoginRedirect(.exa.seat_management_pb.UserSSOLoginRedirectRequest) -> (.exa.seat_management_pb.UserSSOLoginRedirectResponse)`
- `VerifyTeamDomain(.exa.seat_management_pb.VerifyTeamDomainRequest) -> (.exa.seat_management_pb.VerifyTeamDomainResponse)`

### `exa.cascade_plugins_pb.CascadePluginsService` (3 methods)
- Source descriptor: `third_party/jetski/cascade_plugins_pb/cascade_plugins.proto`

- `GetAvailableCascadePlugins(.exa.cascade_plugins_pb.GetAvailableCascadePluginsRequest) -> (.exa.cascade_plugins_pb.GetAvailableCascadePluginsResponse)`
- `GetCascadePluginById(.exa.cascade_plugins_pb.GetCascadePluginByIdRequest) -> (.exa.cascade_plugins_pb.GetCascadePluginByIdResponse)`
- `InstallCascadePlugin(.exa.cascade_plugins_pb.InstallCascadePluginRequest) -> (.exa.cascade_plugins_pb.InstallCascadePluginResponse)`

### `exa.index_pb.IndexService` (4 methods)
- Source descriptor: `third_party/jetski/index_pb/index.proto`

- `GetEmbeddingsForCodeContextItems(.exa.index_pb.GetEmbeddingsForCodeContextItemsRequest) -> (.exa.index_pb.GetEmbeddingsForCodeContextItemsResponse)`
- `GetIndexedRepositories(.exa.index_pb.GetIndexedRepositoriesRequest) -> (.exa.index_pb.GetIndexedRepositoriesResponse)`
- `GetMatchingFilePaths(.exa.index_pb.GetMatchingFilePathsRequest) -> (.exa.index_pb.GetMatchingFilePathsResponse)`
- `GetNearestCCIsFromEmbedding(.exa.index_pb.GetNearestCCIsFromEmbeddingRequest) -> (.exa.index_pb.GetNearestCCIsFromEmbeddingResponse)`

### `exa.index_pb.IndexManagementService` (19 methods)
- Source descriptor: `third_party/jetski/index_pb/index.proto`

- `AddIndex(.exa.index_pb.AddIndexRequest) -> (.exa.index_pb.AddIndexResponse)`
- `AddRepository(.exa.index_pb.AddRepositoryRequest) -> (.exa.index_pb.AddRepositoryResponse)`
- `CancelIndexing(.exa.index_pb.CancelIndexingRequest) -> (.exa.index_pb.CancelIndexingResponse)`
- `DeleteIndex(.exa.index_pb.DeleteIndexRequest) -> (.exa.index_pb.DeleteIndexResponse)`
- `DeleteRepository(.exa.index_pb.DeleteRepositoryRequest) -> (.exa.index_pb.DeleteRepositoryResponse)`
- `DisableIndexing(.exa.index_pb.DisableIndexingRequest) -> (.exa.index_pb.DisableIndexingResponse)`
- `EditRepository(.exa.index_pb.EditRepositoryRequest) -> (.exa.index_pb.EditRepositoryResponse)`
- `EnableIndexing(.exa.index_pb.EnableIndexingRequest) -> (.exa.index_pb.EnableIndexingResponse)`
- `GetConnectionsDebugInfo(.exa.index_pb.GetConnectionsDebugInfoRequest) -> (.exa.index_pb.GetConnectionsDebugInfoResponse)`
- `GetDatabaseStats(.exa.index_pb.GetDatabaseStatsRequest) -> (.exa.index_pb.GetDatabaseStatsResponse)`
- `GetIndex(.exa.index_pb.GetIndexRequest) -> (.exa.index_pb.GetIndexResponse)`
- `GetIndexConfig(.exa.index_pb.GetIndexConfigRequest) -> (.exa.index_pb.GetIndexConfigResponse)`
- `GetIndexes(.exa.index_pb.GetIndexesRequest) -> (.exa.index_pb.GetIndexesResponse)`
- `GetNumberConnections(.exa.index_pb.GetNumberConnectionsRequest) -> (.exa.index_pb.GetNumberConnectionsResponse)`
- `GetRemoteIndexStats(.exa.index_pb.GetRemoteIndexStatsRequest) -> (.exa.index_pb.GetRemoteIndexStatsResponse)`
- `GetRepositories(.exa.index_pb.GetRepositoriesRequest) -> (.exa.index_pb.GetRepositoriesResponse)`
- `PruneDatabase(.exa.index_pb.PruneDatabaseRequest) -> (.exa.index_pb.PruneDatabaseResponse)`
- `RetryIndexing(.exa.index_pb.RetryIndexingRequest) -> (.exa.index_pb.RetryIndexingResponse)`
- `SetIndexConfig(.exa.index_pb.SetIndexConfigRequest) -> (.exa.index_pb.SetIndexConfigResponse)`

### `jetski.product.v1.ConversationService` (5 methods)
- Source descriptor: `third_party/jetski/product_api_pb/v1/conversation_service.proto`

- `CreateConversation(.jetski.product.v1.CreateConversationRequest) -> (.jetski.product.v1.CreateConversationResponse)`
- `DeleteConversation(.jetski.product.v1.DeleteConversationRequest) -> (.jetski.product.v1.DeleteConversationResponse)`
- `GetConversation(.jetski.product.v1.GetConversationRequest) -> (.jetski.product.v1.Conversation)`
- `ListConversations(.jetski.product.v1.ListConversationsRequest) -> (.jetski.product.v1.ListConversationsResponse)`
- `UpdateConversation(.jetski.product.v1.UpdateConversationRequest) -> (.jetski.product.v1.Conversation)`

### `devtools_jetski_boq_api_proto.ApiService` (19 methods)
- Source descriptor: `devtools/jetski/boq/api/proto/api.proto`

- `ConnectInstance(stream .devtools_jetski_boq_api_proto.ConnectInstanceRequest) -> (stream .devtools_jetski_boq_api_proto.ConnectInstanceResponse)`
- `ConnectInstanceV2(stream .devtools_jetski_boq_api_proto.ConnectInstanceRequestV2) -> (stream .devtools_jetski_boq_api_proto.ConnectInstanceResponseV2)`
- `DeleteInstance(.devtools_jetski_boq_api_proto.DeleteInstanceRequest) -> (.devtools_jetski_boq_api_proto.DeleteInstanceResponse)`
- `EvictInstance(.devtools_jetski_boq_api_proto.EvictInstanceRequest) -> (.devtools_jetski_boq_api_proto.EvictInstanceResponse)`
- `ForwardProxyCommand(.devtools_jetski_boq_api_proto.ProxyCommandRequest) -> (.devtools_jetski_boq_api_proto.ProxyCommandResponse)`
- `ForwardStreamProxyCommand(.devtools_jetski_boq_api_proto.ProxyCommandRequest) -> (stream .devtools_jetski_boq_api_proto.ProxyCommandResponse)`
- `InitiateMeshSession(.devtools_jetski_boq_api_proto.InitiateMeshSessionRequest) -> (.devtools_jetski_boq_api_proto.InitiateMeshSessionResponse)`
- `ListAuthorizedDevices(.devtools_jetski_boq_api_proto.ListAuthorizedDevicesRequest) -> (.devtools_jetski_boq_api_proto.ListAuthorizedDevicesResponse)`
- `ListInstances(.devtools_jetski_boq_api_proto.ListInstancesRequest) -> (.devtools_jetski_boq_api_proto.ListInstancesResponse)`
- `NotifyUser(.devtools_jetski_boq_api_proto.NotifyUserRequest) -> (.devtools_jetski_boq_api_proto.NotifyUserResponse)`
- `PollSignalingMessages(.devtools_jetski_boq_api_proto.PollSignalingMessagesRequest) -> (.devtools_jetski_boq_api_proto.PollSignalingMessagesResponse)`
- `ProxyCommand(.devtools_jetski_boq_api_proto.ProxyCommandRequest) -> (.devtools_jetski_boq_api_proto.ProxyCommandResponse)`
- `RecordClientEvent(.devtools_jetski_boq_api_proto.RecordClientEventRequest) -> (.devtools_jetski_boq_api_proto.RecordClientEventResponse)`
- `RecordTrajectoryAnalytics(.devtools_jetski_boq_api_proto.RecordTrajectoryAnalyticsRequest) -> (.devtools_jetski_boq_api_proto.RecordTrajectoryAnalyticsResponse)`
- `RegisterWebPush(.devtools_jetski_boq_api_proto.RegisterWebPushRequest) -> (.devtools_jetski_boq_api_proto.RegisterWebPushResponse)`
- `RevokeAuthorizedDevice(.devtools_jetski_boq_api_proto.RevokeAuthorizedDeviceRequest) -> (.devtools_jetski_boq_api_proto.RevokeAuthorizedDeviceResponse)`
- `SendSignalingMessage(.devtools_jetski_boq_api_proto.SendSignalingMessageRequest) -> (.devtools_jetski_boq_api_proto.SendSignalingMessageResponse)`
- `StreamProxyCommand(.devtools_jetski_boq_api_proto.ProxyCommandRequest) -> (stream .devtools_jetski_boq_api_proto.ProxyCommandResponse)`
- `UpdateInstance(.devtools_jetski_boq_api_proto.UpdateInstanceRequest) -> (.devtools_jetski_boq_api_proto.UpdateInstanceResponse)`

### `exa.actuator_pb.ActuatorService` (4 methods)
- Source descriptor: `third_party/jetski/actuator_pb/actuator.proto`

- `Fulfill(.exa.actuator_pb.FulfillRequest) -> (.exa.actuator_pb.FulfillResponse)`
- `ReportStatus(.exa.actuator_pb.ReportStatusRequest) -> (.exa.actuator_pb.ReportStatusResponse)`
- `Subscribe(.exa.actuator_pb.SubscribeRequest) -> (stream .exa.actuator_pb.ServerMessage)`
- `Update(.exa.actuator_pb.UpdateRequest) -> (.exa.actuator_pb.UpdateResponse)`

### `exa.api_server_pb.ApiServerService` (113 methods)
- Source descriptor: `third_party/jetski/api_server_pb/api_server.proto`

- `ApplyTrajectoryHeuristics(.exa.api_server_pb.ApplyTrajectoryHeuristicsRequest) -> (.exa.api_server_pb.ApplyTrajectoryHeuristicsResponse)`
- `BatchRecordChatRequestRecords(.exa.api_server_pb.BatchRecordChatRequestRecordsRequest) -> (.exa.api_server_pb.BatchRecordChatRequestRecordsResponse)`
- `BatchRecordCompletions(.exa.analytics_pb.BatchRecordCompletionsRequest) -> (.exa.analytics_pb.BatchRecordCompletionsResponse)`
- `BatchRecordPrompts(.exa.analytics_pb.BatchRecordPromptsRequest) -> (.exa.analytics_pb.BatchRecordPromptsResponse)`
- `BatchRecordUserLastUpdateTimes(.exa.api_server_pb.BatchRecordUserLastUpdateTimesRequest) -> (.exa.api_server_pb.BatchRecordUserLastUpdateTimesResponse)`
- `CheckHybridDeploymentStatus(.exa.api_server_pb.CheckHybridDeploymentStatusRequest) -> (.exa.api_server_pb.CheckHybridDeploymentStatusResponse)`
- `ContactForm(.exa.api_server_pb.ContactFormRequest) -> (.exa.api_server_pb.ContactFormResponse)`
- `CreateHybridDeploymentInternal(.exa.api_server_pb.CreateHybridDeploymentInternalRequest) -> (.exa.api_server_pb.CreateHybridDeploymentInternalResponse)`
- `CreateTrajectoryShareStream(stream .exa.api_server_pb.CreateTrajectoryShareStreamRequest) -> (.exa.api_server_pb.CreateTrajectoryShareStreamResponse)`
- `DeleteAllowlist(.exa.api_server_pb.DeleteAllowlistRequest) -> (.exa.api_server_pb.DeleteAllowlistResponse)`
- `DeleteOidcProvider(.exa.api_server_pb.DeleteOidcProviderRequest) -> (.exa.api_server_pb.DeleteOidcProviderResponse)`
- `DeleteTeamOrganizationalControls(.exa.api_server_pb.DeleteTeamOrganizationalControlsRequest) -> (.exa.api_server_pb.DeleteTeamOrganizationalControlsResponse)`
- `DeleteTrajectoryShare(.exa.api_server_pb.DeleteTrajectoryShareRequest) -> (.exa.api_server_pb.DeleteTrajectoryShareResponse)`
- `ExchangeOidcCode(.exa.api_server_pb.ExchangeOidcCodeRequest) -> (.exa.api_server_pb.ExchangeOidcCodeResponse)`
- `FetchTrajectoryShare(.exa.api_server_pb.FetchTrajectoryShareRequest) -> (.exa.api_server_pb.FetchTrajectoryShareResponse)`
- `FetchTrajectoryShareByUser(.exa.api_server_pb.FetchTrajectoryShareByUserRequest) -> (.exa.api_server_pb.FetchTrajectoryShareByUserResponse)`
- `GenerateSyntheticRule(.exa.api_server_pb.GenerateSyntheticRuleRequest) -> (.exa.api_server_pb.GenerateSyntheticRuleResponse)`
- `GetAllOidcProviders(.exa.api_server_pb.GetAllOidcProvidersRequest) -> (.exa.api_server_pb.GetAllOidcProvidersResponse)`
- `GetAllowlist(.exa.api_server_pb.GetAllowlistRequest) -> (.exa.api_server_pb.GetAllowlistResponse)`
- `GetCascadeModelConfigs(.exa.api_server_pb.GetCascadeModelConfigsRequest) -> (.exa.api_server_pb.GetCascadeModelConfigsResponse)`
- `GetCascadeNuxes(.exa.api_server_pb.GetCascadeNuxesRequest) -> (.exa.api_server_pb.GetCascadeNuxesResponse)`
- `GetChatMessage(.exa.api_server_pb.GetChatMessageRequest) -> (stream .exa.api_server_pb.GetChatMessageResponse)`
- `GetCommandModelConfigs(.exa.api_server_pb.GetCommandModelConfigsRequest) -> (.exa.api_server_pb.GetCommandModelConfigsResponse)`
- `GetCompletionExamples(.exa.api_server_pb.GetCompletionExamplesRequest) -> (.exa.api_server_pb.GetCompletionExamplesResponse)`
- `GetDefaultWorkflowTemplates(.exa.api_server_pb.GetDefaultWorkflowTemplatesRequest) -> (.exa.api_server_pb.GetDefaultWorkflowTemplatesResponse)`
- `GetDeploymentConfig(.exa.api_server_pb.GetDeploymentConfigRequest) -> (.exa.api_server_pb.GetDeploymentConfigResponse)`
- `GetEmbeddings(.exa.api_server_pb.GetEmbeddingsRequest) -> (.exa.api_server_pb.GetEmbeddingsResponse)`
- `GetExtensionStats(.exa.api_server_pb.GetExtensionStatsRequest) -> (.exa.api_server_pb.GetExtensionStatsResponse)`
- `GetHybridDeploymentsInternal(.exa.api_server_pb.GetHybridDeploymentsInternalRequest) -> (.exa.api_server_pb.GetHybridDeploymentsInternalResponse)`
- `GetImageGeneration(.exa.api_server_pb.GetImageGenerationRequest) -> (.exa.api_server_pb.GetImageGenerationResponse)`
- `GetMQuery(.exa.api_server_pb.GetMQueryRequest) -> (.exa.api_server_pb.GetMQueryResponse)`
- `GetMcpServerTemplates(.exa.api_server_pb.GetMcpServerTemplatesRequest) -> (.exa.api_server_pb.GetMcpServerTemplatesResponse)`
- `GetModelInfos(.exa.api_server_pb.GetModelInfosRequest) -> (.exa.api_server_pb.GetModelInfosResponse)`
- `GetModelStatuses(.exa.api_server_pb.GetModelStatusesRequest) -> (.exa.api_server_pb.GetModelStatusesResponse)`
- `GetOidcAuthorizationUrl(.exa.api_server_pb.GetOidcAuthorizationUrlRequest) -> (.exa.api_server_pb.GetOidcAuthorizationUrlResponse)`
- `GetStatus(.exa.api_server_pb.GetStatusRequest) -> (.exa.api_server_pb.GetStatusResponse)`
- `GetStreamingExternalChatCompletions(.exa.api_server_pb.GetStreamingExternalChatCompletionsRequest) -> (stream .exa.api_server_pb.GetStreamingExternalChatCompletionsResponse)`
- `GetStreamingModelAPITextCompletion(.exa.api_server_pb.GetStreamingModelAPITextCompletionRequest) -> (stream .exa.api_server_pb.GetStreamingModelAPITextCompletionResponse)`
- `GetTeamOidcProviders(.exa.api_server_pb.GetTeamOidcProvidersRequest) -> (.exa.api_server_pb.GetTeamOidcProvidersResponse)`
- `GetTeamOrganizationalControls(.exa.api_server_pb.GetTeamOrganizationalControlsRequest) -> (.exa.api_server_pb.GetTeamOrganizationalControlsResponse)`
- `GetTeamOrganizationalControlsForSite(.exa.api_server_pb.GetTeamOrganizationalControlsForSiteRequest) -> (.exa.api_server_pb.GetTeamOrganizationalControlsForSiteResponse)`
- `GetTranscription(.exa.api_server_pb.GetTranscriptionRequest) -> (.exa.api_server_pb.GetTranscriptionResponse)`
- `GetUnleashContextFields(.exa.api_server_pb.GetUnleashContextFieldsRequest) -> (.exa.api_server_pb.GetUnleashContextFieldsResponse)`
- `GetUserAllowlist(.exa.api_server_pb.GetUserAllowlistRequest) -> (.exa.api_server_pb.GetUserAllowlistResponse)`
- `GetWebSearchRedirect(.exa.api_server_pb.GetWebSearchRedirectRequest) -> (.exa.api_server_pb.GetWebSearchRedirectResponse)`
- `GetWebSearchResults(.exa.api_server_pb.GetWebSearchResultsRequest) -> (.exa.api_server_pb.GetWebSearchResultsResponse)`
- `InsertAllowlist(.exa.api_server_pb.InsertAllowlistRequest) -> (.exa.api_server_pb.InsertAllowlistResponse)`
- `IsConversationSharingBlocked(.exa.api_server_pb.IsConversationSharingBlockedRequest) -> (.exa.api_server_pb.IsConversationSharingBlockedResponse)`
- `JoinWaitlist(.exa.api_server_pb.JoinWaitlistRequest) -> (.exa.api_server_pb.JoinWaitlistResponse)`
- `LogChatHybrid(.exa.api_server_pb.LogChatHybridRequest) -> (.exa.api_server_pb.LogChatHybridResponse)`
- `LogCompletionsHybrid(.exa.api_server_pb.LogCompletionsHybridRequest) -> (.exa.api_server_pb.LogCompletionsHybridResponse)`
- `LogFeedbackHybrid(.exa.api_server_pb.LogFeedbackHybridRequest) -> (.exa.api_server_pb.LogFeedbackHybridResponse)`
- `Ping(.exa.api_server_pb.PingRequest) -> (.exa.api_server_pb.PingResponse)`
- `ProvideFeedback(.exa.api_server_pb.ProvideFeedbackRequest) -> (.exa.api_server_pb.ProvideFeedbackResponse)`
- `RecordAsyncTelemetry(.exa.api_server_pb.RecordAsyncTelemetryRequest) -> (.exa.api_server_pb.RecordAsyncTelemetryResponse)`
- `RecordCascadeUsage(.exa.api_server_pb.RecordCascadeUsageRequest) -> (.exa.api_server_pb.RecordCascadeUsageResponse)`
- `RecordChat(.exa.api_server_pb.RecordChatRequest) -> (.exa.api_server_pb.RecordChatResponse)`
- `RecordChatFeedback(.exa.api_server_pb.RecordChatFeedbackRequest) -> (.exa.api_server_pb.RecordChatFeedbackResponse)`
- `RecordChatModelNodeRun(.exa.api_server_pb.RecordChatModelNodeRunRequest) -> (.exa.api_server_pb.RecordChatModelNodeRunResponse)`
- `RecordChatPanelSession(.exa.api_server_pb.RecordChatPanelSessionRequest) -> (.exa.api_server_pb.RecordChatPanelSessionResponse)`
- `RecordCodeTrackerUpdates(.exa.api_server_pb.RecordCodeTrackerUpdatesRequest) -> (.exa.api_server_pb.RecordCodeTrackerUpdatesResponse)`
- `RecordCommandUsage(.exa.analytics_pb.RecordCommandUsageRequest) -> (.exa.analytics_pb.RecordCommandUsageResponse)`
- `RecordCommitMessageGeneration(.exa.api_server_pb.RecordCommitMessageGenerationRequest) -> (.exa.api_server_pb.RecordCommitMessageGenerationResponse)`
- `RecordCommitMessageSave(.exa.api_server_pb.RecordCommitMessageSaveRequest) -> (.exa.api_server_pb.RecordCommitMessageSaveResponse)`
- `RecordCompletionExample(.exa.api_server_pb.RecordCompletionExampleRequest) -> (.exa.api_server_pb.RecordCompletionExampleResponse)`
- `RecordCompletions(.exa.analytics_pb.RecordCompletionsRequest) -> (.exa.analytics_pb.RecordCompletionsResponse)`
- `RecordContextRefresh(.exa.api_server_pb.RecordContextRefreshRequest) -> (.exa.api_server_pb.RecordContextRefreshResponse)`
- `RecordContextToPrompt(.exa.analytics_pb.RecordContextToPromptRequest) -> (.exa.analytics_pb.RecordContextToPromptResponse)`
- `RecordCortexCodingPlan(.exa.api_server_pb.RecordCortexCodingPlanRequest) -> (.exa.api_server_pb.RecordCortexCodingPlanResponse)`
- `RecordCortexCodingStep(.exa.api_server_pb.RecordCortexCodingStepRequest) -> (.exa.api_server_pb.RecordCortexCodingStepResponse)`
- `RecordCortexCodingStepFeedback(.exa.api_server_pb.RecordCortexCodingStepFeedbackRequest) -> (.exa.api_server_pb.RecordCortexCodingStepFeedbackResponse)`
- `RecordCortexError(.exa.api_server_pb.RecordCortexErrorRequest) -> (.exa.api_server_pb.RecordCortexErrorResponse)`
- `RecordCortexExecutionMetadata(.exa.api_server_pb.RecordCortexExecutionMetadataRequest) -> (.exa.api_server_pb.RecordCortexExecutionMetadataResponse)`
- `RecordCortexFeedback(.exa.api_server_pb.RecordCortexFeedbackRequest) -> (.exa.api_server_pb.RecordCortexFeedbackResponse)`
- `RecordCortexGeneratorMetadata(.exa.api_server_pb.RecordCortexGeneratorMetadataRequest) -> (.exa.api_server_pb.RecordCortexGeneratorMetadataResponse)`
- `RecordCortexStep(.exa.api_server_pb.RecordCortexStepRequest) -> (.exa.api_server_pb.RecordCortexStepResponse)`
- `RecordCortexTrajectory(.exa.analytics_pb.RecordCortexTrajectoryRequest) -> (.exa.analytics_pb.RecordCortexTrajectoryResponse)`
- `RecordCortexTrajectoryStep(.exa.analytics_pb.RecordCortexTrajectoryStepRequest) -> (.exa.analytics_pb.RecordCortexTrajectoryStepResponse)`
- `RecordDebounce(.exa.api_server_pb.RecordDebounceRequest) -> (.exa.api_server_pb.RecordDebounceResponse)`
- `RecordEvent(.exa.api_server_pb.RecordEventRequest) -> (.exa.api_server_pb.RecordEventResponse)`
- `RecordFullTrajectoryAnalytics(.exa.api_server_pb.RecordFullTrajectoryAnalyticsRequest) -> (.exa.api_server_pb.RecordFullTrajectoryAnalyticsResponse)`
- `RecordGitTelemetry(.exa.api_server_pb.RecordGitTelemetryRequest) -> (.exa.api_server_pb.RecordGitTelemetryResponse)`
- `RecordMQuery(.exa.api_server_pb.RecordMQueryRequest) -> (.exa.api_server_pb.RecordMQueryResponse)`
- `RecordNewCortexPlan(.exa.api_server_pb.RecordNewCortexPlanRequest) -> (.exa.api_server_pb.RecordNewCortexPlanResponse)`
- `RecordOpportunities(.exa.api_server_pb.RecordOpportunitiesRequest) -> (.exa.api_server_pb.RecordOpportunitiesResponse)`
- `RecordPinnedContext(.exa.api_server_pb.RecordPinnedContextRequest) -> (.exa.api_server_pb.RecordPinnedContextResponse)`
- `RecordProfilingData(stream .exa.api_server_pb.RecordProfilingDataRequest) -> (.exa.api_server_pb.RecordProfilingDataResponse)`
- `RecordReadUrlContent(.exa.api_server_pb.RecordReadUrlContentRequest) -> (.exa.api_server_pb.RecordReadUrlContentResponse)`
- `RecordSearch(.exa.api_server_pb.RecordSearchRequest) -> (.exa.api_server_pb.RecordSearchResponse)`
- `RecordSearchDocOpen(.exa.api_server_pb.RecordSearchDocOpenRequest) -> (.exa.api_server_pb.RecordSearchDocOpenResponse)`
- `RecordSearchResults(.exa.api_server_pb.RecordSearchResultsRequest) -> (.exa.api_server_pb.RecordSearchResultsResponse)`
- `RecordSearchResultsView(.exa.api_server_pb.RecordSearchResultsViewRequest) -> (.exa.api_server_pb.RecordSearchResultsViewResponse)`
- `RecordStateInitializationData(.exa.api_server_pb.RecordStateInitializationDataRequest) -> (.exa.api_server_pb.RecordStateInitializationDataResponse)`
- `RecordTrajectorySegmentAnalytics(.exa.api_server_pb.RecordTrajectorySegmentAnalyticsRequest) -> (.exa.api_server_pb.RecordTrajectorySegmentAnalyticsResponse)`
- `RecordTrajectorySegmentEvents(.exa.api_server_pb.RecordTrajectorySegmentEventsRequest) -> (.exa.api_server_pb.RecordTrajectorySegmentEventsResponse)`
- `RefreshOidcToken(.exa.api_server_pb.RefreshOidcTokenRequest) -> (.exa.api_server_pb.RefreshOidcTokenResponse)`
- `RegisterHybridDeployment(.exa.api_server_pb.RegisterHybridDeploymentRequest) -> (.exa.api_server_pb.RegisterHybridDeploymentResponse)`
- `RegisterOidcProvider(.exa.api_server_pb.RegisterOidcProviderRequest) -> (.exa.api_server_pb.RegisterOidcProviderResponse)`
- `RemoveHybridDeploymentInternal(.exa.api_server_pb.RemoveHybridDeploymentInternalRequest) -> (.exa.api_server_pb.RemoveHybridDeploymentInternalResponse)`
- `RunCodeAlignment(.exa.api_server_pb.RunCodeAlignmentRequest) -> (.exa.api_server_pb.RunCodeAlignmentResponse)`
- `SendReferralEmail(.exa.api_server_pb.SendReferralEmailRequest) -> (.exa.api_server_pb.SendReferralEmailResponse)`
- `StreamingTest(.exa.api_server_pb.StreamingTestRequest) -> (stream .exa.api_server_pb.StreamingTestResponse)`
- `Subscribe(.exa.api_server_pb.SubscribeRequest) -> (.exa.api_server_pb.SubscribeResponse)`
- `SubscribeToBlog(.exa.api_server_pb.SubscribeToBlogRequest) -> (.exa.api_server_pb.SubscribeToBlogResponse)`
- `SupportsRemoteIndexing(.exa.api_server_pb.SupportsRemoteIndexingRequest) -> (.exa.api_server_pb.SupportsRemoteIndexingResponse)`
- `UnsubscribeFromEmails(.exa.api_server_pb.UnsubscribeFromEmailsRequest) -> (.exa.api_server_pb.UnsubscribeFromEmailsResponse)`
- `UploadErrorTraces(.exa.api_server_pb.UploadErrorTracesRequest) -> (.exa.api_server_pb.UploadErrorTracesResponse)`
- `UpsertDeploymentConfig(.exa.api_server_pb.UpsertDeploymentConfigRequest) -> (.exa.api_server_pb.UpsertDeploymentConfigResponse)`
- `UpsertTeamOrganizationalControls(.exa.api_server_pb.UpsertTeamOrganizationalControlsRequest) -> (.exa.api_server_pb.UpsertTeamOrganizationalControlsResponse)`
- `UpsertTeamOrganizationalControlsForSite(.exa.api_server_pb.UpsertTeamOrganizationalControlsForSiteRequest) -> (.exa.api_server_pb.UpsertTeamOrganizationalControlsForSiteResponse)`
- `ValidateEmail(.exa.api_server_pb.ValidateEmailRequest) -> (.exa.api_server_pb.ValidateEmailResponse)`
- `ValidateRegistrationCode(.exa.api_server_pb.ValidateRegistrationCodeRequest) -> (.exa.api_server_pb.ValidateRegistrationCodeResponse)`
- `WhoAmI(.exa.api_server_pb.WhoAmIRequest) -> (.exa.api_server_pb.WhoAmIResponse)`

### `exa.api_server_pb.EvalApiServerService` (1 methods)
- Source descriptor: `third_party/jetski/api_server_pb/api_server.proto`

- `GetChatMessage(.exa.api_server_pb.GetChatMessageRequest) -> (stream .exa.api_server_pb.GetChatMessageResponse)`

### `exa.browser_viewer_pb.BrowserViewerService` (9 methods)
- Source descriptor: `third_party/jetski/language_server/browserviewerpb/browser_viewer_service.proto`

- `CloseBrowserView(.exa.browser_viewer_pb.CloseBrowserViewRequest) -> (.exa.browser_viewer_pb.CloseBrowserViewResponse)`
- `ControlBrowserTab(.exa.browser_viewer_pb.ControlBrowserTabRequest) -> (.exa.browser_viewer_pb.ControlBrowserTabResponse)`
- `ListBrowserTabs(.exa.browser_viewer_pb.ListBrowserTabsRequest) -> (.exa.browser_viewer_pb.ListBrowserTabsResponse)`
- `OpenBrowserView(.exa.browser_viewer_pb.OpenBrowserViewRequest) -> (.exa.browser_viewer_pb.OpenBrowserViewResponse)`
- `PrepareBrowserView(.exa.browser_viewer_pb.PrepareBrowserViewRequest) -> (.exa.browser_viewer_pb.PrepareBrowserViewResponse)`
- `ReadBrowserFrame(.exa.browser_viewer_pb.ReadBrowserFrameRequest) -> (.exa.browser_viewer_pb.ReadBrowserFrameResponse)`
- `ReleaseBrowserControl(.exa.browser_viewer_pb.ReleaseBrowserControlRequest) -> (.exa.browser_viewer_pb.ReleaseBrowserControlResponse)`
- `RenewBrowserView(.exa.browser_viewer_pb.RenewBrowserViewRequest) -> (.exa.browser_viewer_pb.RenewBrowserViewResponse)`
- `TakeBrowserControl(.exa.browser_viewer_pb.TakeBrowserControlRequest) -> (.exa.browser_viewer_pb.TakeBrowserControlResponse)`

### `exa.chat_client_server_pb.ChatClientServerService` (1 methods)
- Source descriptor: `third_party/jetski/chat_client_server_pb/chat_client_server.proto`

- `StartChatClientRequestStream(.exa.chat_client_server_pb.StartChatClientRequestStreamRequest) -> (stream .exa.chat_client_server_pb.ChatClientRequest)`

### `exa.computer_viewer_pb.ComputerOutcomeService` (1 methods)
- Source descriptor: `third_party/jetski/language_server/computerviewerpb/computer_viewer_service.proto`

- `GetSubagentTurnOutcome(.exa.computer_viewer_pb.GetSubagentTurnOutcomeRequest) -> (.exa.computer_viewer_pb.GetSubagentTurnOutcomeResponse)`

### `exa.computer_viewer_pb.ComputerViewerService` (5 methods)
- Source descriptor: `third_party/jetski/language_server/computerviewerpb/computer_viewer_service.proto`

- `CloseView(.exa.computer_viewer_pb.CloseViewRequest) -> (.exa.computer_viewer_pb.CloseViewResponse)`
- `ListDesktops(.exa.computer_viewer_pb.ListDesktopsRequest) -> (.exa.computer_viewer_pb.ListDesktopsResponse)`
- `OpenView(.exa.computer_viewer_pb.OpenViewRequest) -> (.exa.computer_viewer_pb.OpenViewResponse)`
- `RenewView(.exa.computer_viewer_pb.RenewViewRequest) -> (.exa.computer_viewer_pb.RenewViewResponse)`
- `WatchView(.exa.computer_viewer_pb.WatchViewRequest) -> (stream .exa.computer_viewer_pb.WatchViewResponse)`

### `exa.dev_pb.DevService` (1 methods)
- Source descriptor: `third_party/jetski/dev_pb/dev.proto`

- `Dev(.exa.dev_pb.DevRequest) -> (.exa.dev_pb.DevResponse)`

### `exa.host_bridge_pb.HostBridgeService` (3 methods)
- Source descriptor: `third_party/jetski/host_bridge_pb/host_bridge.proto`

- `ApplyUpdate(.exa.host_bridge_pb.ApplyUpdateRequest) -> (.exa.host_bridge_pb.ApplyUpdateResponse)`
- `GetOAuthToken(.exa.host_bridge_pb.GetOAuthTokenRequest) -> (.exa.host_bridge_pb.GetOAuthTokenResponse)`
- `GetUpdateStatus(.exa.host_bridge_pb.GetUpdateStatusRequest) -> (.exa.host_bridge_pb.GetUpdateStatusResponse)`

### `exa.opensearch_clients_pb.CodeIndexService` (4 methods)
- Source descriptor: `third_party/jetski/opensearch_clients_pb/opensearch_clients.proto`

- `GraphSearch(.exa.opensearch_clients_pb.GraphSearchRequest) -> (.exa.opensearch_clients_pb.GraphSearchResponse)`
- `HybridSearch(.exa.opensearch_clients_pb.HybridSearchRequest) -> (.exa.opensearch_clients_pb.HybridSearchResponse)`
- `OpenSearchAddRepository(.exa.opensearch_clients_pb.OpenSearchAddRepositoryRequest) -> (.exa.opensearch_clients_pb.OpenSearchAddRepositoryResponse)`
- `OpenSearchGetIndex(.exa.opensearch_clients_pb.OpenSearchGetIndexRequest) -> (.exa.opensearch_clients_pb.OpenSearchGetIndexResponse)`

### `exa.opensearch_clients_pb.KnowledgeBaseService` (20 methods)
- Source descriptor: `third_party/jetski/opensearch_clients_pb/opensearch_clients.proto`

- `AddGithubUsers(.exa.opensearch_clients_pb.AddGithubUsersRequest) -> (.exa.opensearch_clients_pb.AddGithubUsersResponse)`
- `AddUsers(.exa.opensearch_clients_pb.AddUsersRequest) -> (.exa.opensearch_clients_pb.AddUsersResponse)`
- `CancelKnowledgeBaseJobs(.exa.opensearch_clients_pb.CancelKnowledgeBaseJobsRequest) -> (.exa.opensearch_clients_pb.CancelKnowledgeBaseJobsResponse)`
- `ConnectKnowledgeBaseAccount(.exa.opensearch_clients_pb.ConnectKnowledgeBaseAccountRequest) -> (.exa.opensearch_clients_pb.ConnectKnowledgeBaseAccountResponse)`
- `DeleteKnowledgeBaseConnection(.exa.opensearch_clients_pb.DeleteKnowledgeBaseConnectionRequest) -> (.exa.opensearch_clients_pb.DeleteKnowledgeBaseConnectionResponse)`
- `ForwardSlackPayload(.exa.opensearch_clients_pb.ForwardSlackPayloadRequest) -> (.exa.opensearch_clients_pb.ForwardSlackPayloadResponse)`
- `GetConnectorInternalConfig(.exa.opensearch_clients_pb.GetConnectorInternalConfigRequest) -> (.exa.opensearch_clients_pb.GetConnectorInternalConfigResponse)`
- `GetKnowledgeBaseConnectorState(.exa.opensearch_clients_pb.GetKnowledgeBaseConnectorStateRequest) -> (.exa.opensearch_clients_pb.GetKnowledgeBaseConnectorStateResponse)`
- `GetKnowledgeBaseItemsFromScopeItems(.exa.opensearch_clients_pb.GetKnowledgeBaseItemsFromScopeItemsRequest) -> (.exa.opensearch_clients_pb.GetKnowledgeBaseItemsFromScopeItemsResponse)`
- `GetKnowledgeBaseJobStates(.exa.opensearch_clients_pb.GetKnowledgeBaseJobStatesRequest) -> (.exa.opensearch_clients_pb.GetKnowledgeBaseJobStatesResponse)`
- `GetKnowledgeBaseScopeItems(.exa.opensearch_clients_pb.GetKnowledgeBaseScopeItemsRequest) -> (.exa.opensearch_clients_pb.GetKnowledgeBaseScopeItemsResponse)`
- `GetKnowledgeBaseWebhookUrl(.exa.opensearch_clients_pb.GetKnowledgeBaseWebhookUrlRequest) -> (.exa.opensearch_clients_pb.GetKnowledgeBaseWebhookUrlResponse)`
- `IngestGithubData(.exa.opensearch_clients_pb.IngestGithubDataRequest) -> (.exa.opensearch_clients_pb.IngestGithubDataResponse)`
- `IngestGoogleDriveData(.exa.opensearch_clients_pb.IngestGoogleDriveDataRequest) -> (.exa.opensearch_clients_pb.IngestGoogleDriveDataResponse)`
- `IngestJiraData(.exa.opensearch_clients_pb.IngestJiraDataRequest) -> (.exa.opensearch_clients_pb.IngestJiraDataResponse)`
- `IngestJiraPayload(.exa.opensearch_clients_pb.IngestJiraPayloadRequest) -> (.exa.opensearch_clients_pb.IngestJiraPayloadResponse)`
- `IngestSlackData(.exa.opensearch_clients_pb.IngestSlackDataRequest) -> (.exa.opensearch_clients_pb.IngestSlackDataResponse)`
- `IngestSlackPayload(.exa.opensearch_clients_pb.IngestSlackPayloadRequest) -> (.exa.opensearch_clients_pb.IngestSlackPayloadResponse)`
- `KnowledgeBaseSearch(.exa.opensearch_clients_pb.KnowledgeBaseSearchRequest) -> (.exa.opensearch_clients_pb.KnowledgeBaseSearchResponse)`
- `UpdateConnectorConfig(.exa.opensearch_clients_pb.UpdateConnectorConfigRequest) -> (.exa.opensearch_clients_pb.UpdateConnectorConfigResponse)`

### `exa.plugin_context_pb.ContextProviderService` (3 methods)
- Source descriptor: `third_party/jetski/plugin_context_pb/plugin_context.proto`

- `Probe(.exa.plugin_context_pb.ProbeRequest) -> (.exa.plugin_context_pb.ProbeResponse)`
- `ResolveUri(.exa.plugin_context_pb.ResolveUriRequest) -> (.exa.plugin_context_pb.ResolveUriResponse)`
- `Search(.exa.plugin_context_pb.SearchRequest) -> (.exa.plugin_context_pb.SearchResponse)`

### `genai.InteractionService` (6 methods)
- Source descriptor: `learning/genai/api/interactions/proto/interaction_service.proto`

- `CountTokens(.genai.CreateInteractionEvent) -> (.genai.CountInteractionTokensResponse)`
- `CreateInteraction(.genai.CreateInteractionEvent) -> (.genai.Interaction)`
- `CreateInteractionBidiStream(stream .genai.ClientEventBatch) -> (stream .genai.ServerEventBatch)`
- `CreateInteractionStream(.genai.CreateInteractionEvent) -> (stream .genai.ServerEventBatch)`
- `GetActorInteraction(.genai.GetActorInteractionRequest) -> (.genai.ActorInteraction)`
- `StreamActorInteraction(.genai.StreamActorInteractionRequest) -> (stream .genai.StreamActorInteractionResponse)`

### `google.cloud.aiplatform.v1beta1.AgentService` (6 methods)
- Source descriptor: `google/cloud/aiplatform/v1beta1/agent_service.proto`

- `CreateAgent(.google.cloud.aiplatform.v1beta1.CreateAgentRequest) -> (.google.longrunning.Operation)`
- `DeleteAgent(.google.cloud.aiplatform.v1beta1.DeleteAgentRequest) -> (.google.longrunning.Operation)`
- `GetAgent(.google.cloud.aiplatform.v1beta1.GetAgentRequest) -> (.google.cloud.aiplatform.v1beta1.Agent)`
- `ListAgents(.google.cloud.aiplatform.v1beta1.ListAgentsRequest) -> (.google.cloud.aiplatform.v1beta1.ListAgentsResponse)`
- `SearchAgents(.google.cloud.aiplatform.v1beta1.SearchAgentsRequest) -> (.google.cloud.aiplatform.v1beta1.SearchAgentsResponse)`
- `UpdateAgent(.google.cloud.aiplatform.v1beta1.UpdateAgentRequest) -> (.google.longrunning.Operation)`

### `google.cloud.aiplatform.v1beta1.PredictionService` (27 methods)
- Source descriptor: `google/cloud/aiplatform/v1beta1/prediction_service.proto`

- `BatchEmbedContents(.google.cloud.aiplatform.v1beta1.BatchEmbedContentsRequest) -> (.google.cloud.aiplatform.v1beta1.BatchEmbedContentsResponse)`
- `ChatCompletions(.google.cloud.aiplatform.v1beta1.ChatCompletionsRequest) -> (stream .google.api.HttpBody)`
- `CountTokens(.google.cloud.aiplatform.v1beta1.CountTokensRequest) -> (.google.cloud.aiplatform.v1beta1.CountTokensResponse)`
- `DeleteResponse(.google.cloud.aiplatform.v1beta1.DeleteResponseRequest) -> (.google.api.HttpBody)`
- `DetectContent(.google.cloud.aiplatform.v1beta1.DetectContentRequest) -> (.google.cloud.aiplatform.v1beta1.DetectContentResponse)`
- `DirectPredict(.google.cloud.aiplatform.v1beta1.DirectPredictRequest) -> (.google.cloud.aiplatform.v1beta1.DirectPredictResponse)`
- `DirectRawPredict(.google.cloud.aiplatform.v1beta1.DirectRawPredictRequest) -> (.google.cloud.aiplatform.v1beta1.DirectRawPredictResponse)`
- `EmbedContent(.google.cloud.aiplatform.v1beta1.EmbedContentRequest) -> (.google.cloud.aiplatform.v1beta1.EmbedContentResponse)`
- `Explain(.google.cloud.aiplatform.v1beta1.ExplainRequest) -> (.google.cloud.aiplatform.v1beta1.ExplainResponse)`
- `FetchPredictOperation(.google.cloud.aiplatform.v1beta1.FetchPredictOperationRequest) -> (.google.longrunning.Operation)`
- `GenerateContent(.google.cloud.aiplatform.v1beta1.GenerateContentRequest) -> (.google.cloud.aiplatform.v1beta1.GenerateContentResponse)`
- `GetMaasModel(.google.cloud.aiplatform.v1beta1.GetMaasModelRequest) -> (.google.api.HttpBody)`
- `GetResponse(.google.cloud.aiplatform.v1beta1.GetResponseRequest) -> (.google.api.HttpBody)`
- `Invoke(.google.cloud.aiplatform.v1beta1.InvokeRequest) -> (stream .google.api.HttpBody)`
- `InvokeApi(.google.cloud.aiplatform.v1beta1.InvokeApiRequest) -> (stream .google.api.HttpBody)`
- `ListMaasModels(.google.cloud.aiplatform.v1beta1.ListMaasModelsRequest) -> (.google.api.HttpBody)`
- `Predict(.google.cloud.aiplatform.v1beta1.PredictRequest) -> (.google.cloud.aiplatform.v1beta1.PredictResponse)`
- `PredictLongRunning(.google.cloud.aiplatform.v1beta1.PredictLongRunningRequest) -> (.google.longrunning.Operation)`
- `RawPredict(.google.cloud.aiplatform.v1beta1.RawPredictRequest) -> (.google.api.HttpBody)`
- `ServerStreamingPredict(.google.cloud.aiplatform.v1beta1.StreamingPredictRequest) -> (stream .google.cloud.aiplatform.v1beta1.StreamingPredictResponse)`
- `StreamDirectPredict(stream .google.cloud.aiplatform.v1beta1.StreamDirectPredictRequest) -> (stream .google.cloud.aiplatform.v1beta1.StreamDirectPredictResponse)`
- `StreamDirectRawPredict(stream .google.cloud.aiplatform.v1beta1.StreamDirectRawPredictRequest) -> (stream .google.cloud.aiplatform.v1beta1.StreamDirectRawPredictResponse)`
- `StreamGenerateContent(.google.cloud.aiplatform.v1beta1.GenerateContentRequest) -> (stream .google.cloud.aiplatform.v1beta1.GenerateContentResponse)`
- `StreamPublisherInvoke(stream .google.cloud.aiplatform.v1beta1.StreamPublisherInvokeRequest) -> (stream .google.api.HttpBody)`
- `StreamRawPredict(.google.cloud.aiplatform.v1beta1.StreamRawPredictRequest) -> (stream .google.api.HttpBody)`
- `StreamingPredict(stream .google.cloud.aiplatform.v1beta1.StreamingPredictRequest) -> (stream .google.cloud.aiplatform.v1beta1.StreamingPredictResponse)`
- `StreamingRawPredict(stream .google.cloud.aiplatform.v1beta1.StreamingRawPredictRequest) -> (stream .google.cloud.aiplatform.v1beta1.StreamingRawPredictResponse)`

### `google.cloud.aiplatform.v1beta1.TaskService` (24 methods)
- Source descriptor: `google/cloud/aiplatform/v1beta1/task_service.proto`

- `AcquireEnvironmentControl(.google.cloud.aiplatform.v1beta1.AcquireEnvironmentControlRequest) -> (.google.cloud.aiplatform.v1beta1.EnvironmentControl)`
- `CallMcpTool(.google.cloud.aiplatform.v1beta1.CallMcpToolRequest) -> (.google.cloud.aiplatform.v1beta1.CallMcpToolResponse)`
- `CancelTask(.google.cloud.aiplatform.v1beta1.CancelTaskRequest) -> (.google.longrunning.Operation)`
- `CancelTaskLro(.google.cloud.aiplatform.v1beta1.CancelTaskRequest) -> (.google.longrunning.Operation)`
- `CreateTask(.google.cloud.aiplatform.v1beta1.CreateTaskRequest) -> (.google.cloud.aiplatform.v1beta1.Task)`
- `CreateTaskBidiStream(stream .google.cloud.aiplatform.v1beta1.TaskClientEventBatch) -> (stream .google.cloud.aiplatform.v1beta1.TaskServerEventBatch)`
- `DeleteTask(.google.cloud.aiplatform.v1beta1.DeleteTaskRequest) -> (.google.longrunning.Operation)`
- `DeleteTaskArtifact(.google.cloud.aiplatform.v1beta1.DeleteTaskArtifactRequest) -> (.google.cloud.aiplatform.v1beta1.DeleteTaskArtifactResponse)`
- `DownloadTaskArtifact(.google.cloud.aiplatform.v1beta1.DownloadTaskArtifactRequest) -> (stream .google.api.HttpBody)`
- `FetchEnvironmentIceConfig(.google.cloud.aiplatform.v1beta1.FetchEnvironmentIceConfigRequest) -> (.google.cloud.aiplatform.v1beta1.FetchEnvironmentIceConfigResponse)`
- `GetTask(.google.cloud.aiplatform.v1beta1.GetTaskRequest) -> (.google.cloud.aiplatform.v1beta1.Task)`
- `ListTaskArtifacts(.google.cloud.aiplatform.v1beta1.ListTaskArtifactsRequest) -> (.google.cloud.aiplatform.v1beta1.ListTaskArtifactsResponse)`
- `ListTaskEvents(.google.cloud.aiplatform.v1beta1.ListTaskEventsRequest) -> (.google.cloud.aiplatform.v1beta1.ListTaskEventsResponse)`
- `ListTasks(.google.cloud.aiplatform.v1beta1.ListTasksRequest) -> (.google.cloud.aiplatform.v1beta1.ListTasksResponse)`
- `ReadMcpAppResource(.google.cloud.aiplatform.v1beta1.ReadMcpAppResourceRequest) -> (.google.cloud.aiplatform.v1beta1.ReadMcpAppResourceResponse)`
- `ReleaseEnvironmentControl(.google.cloud.aiplatform.v1beta1.ReleaseEnvironmentControlRequest) -> (.google.cloud.aiplatform.v1beta1.EnvironmentControl)`
- `ResumeTask(.google.cloud.aiplatform.v1beta1.ResumeTaskRequest) -> (.google.cloud.aiplatform.v1beta1.Task)`
- `SendEnvironmentIceCandidates(.google.cloud.aiplatform.v1beta1.SendEnvironmentIceCandidatesRequest) -> (.google.cloud.aiplatform.v1beta1.SendEnvironmentIceCandidatesResponse)`
- `SendEnvironmentSdpOffer(.google.cloud.aiplatform.v1beta1.SendEnvironmentSdpOfferRequest) -> (.google.cloud.aiplatform.v1beta1.SendEnvironmentSdpOfferResponse)`
- `SteerTask(.google.cloud.aiplatform.v1beta1.SteerTaskRequest) -> (.google.cloud.aiplatform.v1beta1.SteerTaskResponse)`
- `StreamTask(.google.cloud.aiplatform.v1beta1.StreamTaskRequest) -> (stream .google.cloud.aiplatform.v1beta1.TaskServerEventBatch)`
- `SuspendTask(.google.cloud.aiplatform.v1beta1.SuspendTaskRequest) -> (.google.longrunning.Operation)`
- `UpdateTask(.google.cloud.aiplatform.v1beta1.UpdateTaskRequest) -> (.google.cloud.aiplatform.v1beta1.Task)`
- `UploadTaskArtifact(stream .google.cloud.aiplatform.v1beta1.UploadTaskArtifactRequest) -> (.google.cloud.aiplatform.v1beta1.TaskArtifactFile)`

### `google.cloud.businessaicode.v1beta.ManagementService` (6 methods)
- Source descriptor: `google/cloud/businessaicode/v1beta/management_service.proto`

- `FetchConfig(.google.cloud.businessaicode.v1beta.FetchConfigRequest) -> (.google.cloud.businessaicode.v1beta.FetchConfigResponse)`
- `FetchDefaultConfig(.google.cloud.businessaicode.v1beta.FetchDefaultConfigRequest) -> (.google.cloud.businessaicode.v1beta.FetchDefaultConfigResponse)`
- `FetchExperiences(.google.cloud.businessaicode.v1beta.FetchExperiencesRequest) -> (.google.cloud.businessaicode.v1beta.FetchExperiencesResponse)`
- `FetchLicenseLocations(.google.cloud.businessaicode.v1beta.FetchLicenseLocationsRequest) -> (.google.cloud.businessaicode.v1beta.FetchLicenseLocationsResponse)`
- `FetchLicenses(.google.cloud.businessaicode.v1beta.FetchLicensesRequest) -> (.google.cloud.businessaicode.v1beta.FetchLicensesResponse)`
- `SelfAssignLicense(.google.cloud.businessaicode.v1beta.SelfAssignLicenseRequest) -> (.google.cloud.businessaicode.v1beta.SelfAssignLicenseResponse)`

### `google.cloud.businessaicode.v1beta.PredictionService` (4 methods)
- Source descriptor: `google/cloud/businessaicode/v1beta/prediction_service.proto`

- `BidiGenerateContent(stream .google.cloud.businessaicode.v1beta.BidiGenerateContentRequest) -> (stream .google.cloud.businessaicode.v1beta.BidiGenerateContentResponse)`
- `FetchQuotaStatus(.google.cloud.businessaicode.v1beta.FetchQuotaStatusRequest) -> (.google.cloud.businessaicode.v1beta.FetchQuotaStatusResponse)`
- `GenerateContent(.google.cloud.businessaicode.v1beta.GenerateContentRequest) -> (.google.cloud.businessaicode.v1beta.GenerateContentResponse)`
- `StreamGenerateContent(.google.cloud.businessaicode.v1beta.GenerateContentRequest) -> (stream .google.cloud.businessaicode.v1beta.GenerateContentResponse)`

### `google.cloud.businessaicode.v1beta.TelemetryService` (1 methods)
- Source descriptor: `google/cloud/businessaicode/v1beta/telemetry_service.proto`

- `SendTelemetry(.google.cloud.businessaicode.v1beta.SendTelemetryRequest) -> (.google.cloud.businessaicode.v1beta.SendTelemetryResponse)`

### `google.cloud.businessaicode.v1main.PredictionService` (4 methods)
- Source descriptor: `google/cloud/businessaicode/v1main/prediction_service.proto`

- `BidiGenerateContent(stream .google.cloud.businessaicode.v1main.BidiGenerateContentRequest) -> (stream .google.cloud.businessaicode.v1main.BidiGenerateContentResponse)`
- `FetchQuotaStatus(.google.cloud.businessaicode.v1main.FetchQuotaStatusRequest) -> (.google.cloud.businessaicode.v1main.FetchQuotaStatusResponse)`
- `GenerateContent(.google.cloud.businessaicode.v1main.GenerateContentRequest) -> (.google.cloud.businessaicode.v1main.GenerateContentResponse)`
- `StreamGenerateContent(.google.cloud.businessaicode.v1main.GenerateContentRequest) -> (stream .google.cloud.businessaicode.v1main.GenerateContentResponse)`

### `google.cloud.speech.v1p1beta1.Speech` (3 methods)
- Source descriptor: `google/cloud/speech/v1p1beta1/cloud_speech.proto`

- `LongRunningRecognize(.google.cloud.speech.v1p1beta1.LongRunningRecognizeRequest) -> (.google.longrunning.Operation)`
- `Recognize(.google.cloud.speech.v1p1beta1.RecognizeRequest) -> (.google.cloud.speech.v1p1beta1.RecognizeResponse)`
- `StreamingRecognize(stream .google.cloud.speech.v1p1beta1.StreamingRecognizeRequest) -> (stream .google.cloud.speech.v1p1beta1.StreamingRecognizeResponse)`

### `google.corp.host.archboard.v1.ArchboardExchange` (4 methods)
- Source descriptor: `google/corp/host/archboard/v1/exchange.proto`

- `BatchExchange(.google.corp.host.archboard.v1.BatchExchangeRequest) -> (.google.corp.host.archboard.v1.BatchExchangeResponse)`
- `Exchange(.google.corp.host.archboard.v1.ExchangeRequest) -> (.google.corp.host.archboard.v1.ExchangeResponse)`
- `ListArchboardStars(.google.corp.host.archboard.v1.ListArchboardStarsRequest) -> (.google.corp.host.archboard.v1.ListArchboardStarsResponse)`
- `Search(.google.corp.host.archboard.v1.SearchRequest) -> (.google.corp.host.archboard.v1.SearchResponse)`

### `google.corp.host.archboard.v1.TaxonomyService` (1 methods)
- Source descriptor: `google/corp/host/archboard/v1/taxonomy.proto`

- `GetTypeData(.google.corp.host.archboard.v1.GetTypeDataRequest) -> (.google.corp.host.archboard.v1.TypeData)`

### `google.corp.host.archboard.v1.Whoami` (1 methods)
- Source descriptor: `google/corp/host/archboard/v1/whoami.proto`

- `Get(.google.corp.host.archboard.v1.GetRequest) -> (.google.corp.host.archboard.v1.GetResponse)`

### `google.gca.aicode.v1main.ManagementService` (5 methods)
- Source descriptor: `google/gca/aicode/v1main/management_service.proto`

- `FetchConfig(.google.gca.aicode.v1main.FetchConfigRequest) -> (.google.gca.aicode.v1main.FetchConfigResponse)`
- `FetchLicenses(.google.gca.aicode.v1main.FetchLicensesRequest) -> (.google.gca.aicode.v1main.FetchLicensesResponse)`
- `GetUserInfo(.google.gca.aicode.v1main.GetUserInfoRequest) -> (.google.gca.aicode.v1main.UserInfo)`
- `GetUserSettings(.google.gca.aicode.v1main.GetUserSettingsRequest) -> (.google.gca.aicode.v1main.UserSettings)`
- `UpdateUserSettings(.google.gca.aicode.v1main.UpdateUserSettingsRequest) -> (.google.gca.aicode.v1main.UserSettings)`

### `google.gca.aicode.v1main.PredictionService` (5 methods)
- Source descriptor: `google/gca/aicode/v1main/prediction_service.proto`

- `BidiGenerateContent(stream .google.gca.aicode.v1main.BidiGenerateContentClientMessage) -> (stream .google.gca.aicode.v1main.BidiGenerateContentServerMessage)`
- `ClaimBankedQuotaReset(.google.gca.aicode.v1main.ClaimBankedQuotaResetRequest) -> (.google.gca.aicode.v1main.ClaimBankedQuotaResetResponse)`
- `FetchQuotaStatus(.google.gca.aicode.v1main.FetchQuotaStatusRequest) -> (.google.gca.aicode.v1main.FetchQuotaStatusResponse)`
- `GenerateContent(.google.gca.aicode.v1main.GenerateContentRequest) -> (.google.gca.aicode.v1main.GenerateContentResponse)`
- `StreamGenerateContent(.google.gca.aicode.v1main.GenerateContentRequest) -> (stream .google.gca.aicode.v1main.GenerateContentResponse)`

### `google.internal.cloud.code.v1internal.CloudCode` (23 methods)
- Source descriptor: `google/internal/cloud/code/v1internal/cloudcode.proto`

- `CompleteCode(.google.internal.cloud.code.v1internal.CompleteCodeRequest) -> (.google.internal.cloud.code.v1internal.CompleteCodeResponse)`
- `FetchAdminControls(.google.internal.cloud.code.v1internal.FetchAdminControlsRequest) -> (.google.internal.cloud.code.v1internal.FetchAdminControlsResponse)`
- `FetchCodeCustomizationState(.google.internal.cloud.code.v1internal.FetchCodeCustomizationStateRequest) -> (.google.internal.cloud.code.v1internal.FetchCodeCustomizationStateResponse)`
- `GenerateChat(.google.internal.cloud.code.v1internal.GenerateChatRequest) -> (.google.internal.cloud.code.v1internal.GenerateChatResponse)`
- `GenerateCode(.google.internal.cloud.code.v1internal.GenerateCodeRequest) -> (.google.internal.cloud.code.v1internal.GenerateCodeResponse)`
- `GetCodeAssistGlobalUserSetting(.google.internal.cloud.code.v1internal.GetCodeAssistGlobalUserSettingRequest) -> (.google.internal.cloud.code.v1internal.CodeAssistGlobalUserSettingResponse)`
- `InternalAtomicAgenticChat(.google.internal.cloud.code.v1internal.InternalAtomicAgenticChatRequest) -> (.google.internal.cloud.code.v1internal.InternalAtomicAgenticChatResponse)`
- `ListAgents(.google.internal.cloud.code.v1internal.ListAgentsRequest) -> (.google.internal.cloud.code.v1internal.ListAgentsResponse)`
- `ListCloudAICompanionProjects(.google.internal.cloud.code.v1internal.ListCloudAICompanionProjectsRequest) -> (.google.internal.cloud.code.v1internal.ListCloudAICompanionProjectsResponse)`
- `ListExperiments(.google.internal.cloud.code.v1internal.ListExperimentsRequest) -> (.google.internal.cloud.code.v1internal.ListExperimentsResponse)`
- `ListModelConfigs(.google.internal.cloud.code.v1internal.ListModelConfigsRequest) -> (.google.internal.cloud.code.v1internal.ListModelConfigsResponse)`
- `ListRemoteRepositories(.google.internal.cloud.code.v1internal.ListRemoteRepositoriesRequest) -> (.google.internal.cloud.code.v1internal.ListRemoteRepositoriesResponse)`
- `LoadCodeAssist(.google.internal.cloud.code.v1internal.LoadCodeAssistRequest) -> (.google.internal.cloud.code.v1internal.LoadCodeAssistResponse)`
- `MigrateDatabaseCode(.google.internal.cloud.code.v1internal.MigrateDatabaseCodeRequest) -> (.google.internal.cloud.code.v1internal.MigrateDatabaseCodeResponse)`
- `OnboardUser(.google.internal.cloud.code.v1internal.OnboardUserRequest) -> (.google.longrunning.Operation)`
- `OnboardUserBackgroundTasks(.google.internal.cloud.code.v1internal.OnboardUserBackgroundTasksRequest) -> (.google.protobuf.Empty)`
- `RecordClientEvent(.google.internal.cloud.code.v1internal.RecordClientEventRequest) -> (.google.protobuf.Empty)`
- `RecordCodeAssistMetrics(.google.internal.cloud.code.v1internal.RecordCodeAssistMetricsRequest) -> (.google.protobuf.Empty)`
- `RecordSmartchoicesFeedback(.google.internal.cloud.code.v1internal.RecordSmartchoicesFeedbackRequest) -> (.google.internal.cloud.code.v1internal.RecordSmartchoicesFeedbackResponse)`
- `SearchSnippets(.google.internal.cloud.code.v1internal.SearchSnippetsRequest) -> (.google.internal.cloud.code.v1internal.SearchSnippetsResponse)`
- `SetCodeAssistGlobalUserSetting(.google.internal.cloud.code.v1internal.SetCodeAssistGlobalUserSettingRequest) -> (.google.internal.cloud.code.v1internal.CodeAssistGlobalUserSettingResponse)`
- `StreamGenerateChat(.google.internal.cloud.code.v1internal.GenerateChatRequest) -> (stream .google.internal.cloud.code.v1internal.GenerateChatResponse)`
- `TransformCode(.google.internal.cloud.code.v1internal.TransformCodeRequest) -> (.google.internal.cloud.code.v1internal.TransformCodeResponse)`

### `google.longrunning.Operations` (5 methods)
- Source descriptor: `google/longrunning/operations.proto`

- `CancelOperation(.google.longrunning.CancelOperationRequest) -> (.google.protobuf.Empty)`
- `DeleteOperation(.google.longrunning.DeleteOperationRequest) -> (.google.protobuf.Empty)`
- `GetOperation(.google.longrunning.GetOperationRequest) -> (.google.longrunning.Operation)`
- `ListOperations(.google.longrunning.ListOperationsRequest) -> (.google.longrunning.ListOperationsResponse)`
- `WaitOperation(.google.longrunning.WaitOperationRequest) -> (.google.longrunning.Operation)`

### `jetski.product.v1.ConversationGroupService` (5 methods)
- Source descriptor: `third_party/jetski/product_api_pb/v1/conversation_group_service.proto`

- `CreateConversationGroup(.jetski.product.v1.CreateConversationGroupRequest) -> (.jetski.product.v1.CreateConversationGroupResponse)`
- `DeleteConversationGroup(.jetski.product.v1.DeleteConversationGroupRequest) -> (.jetski.product.v1.DeleteConversationGroupResponse)`
- `GetConversationGroup(.jetski.product.v1.GetConversationGroupRequest) -> (.jetski.product.v1.ConversationGroup)`
- `ListConversationGroups(.jetski.product.v1.ListConversationGroupsRequest) -> (.jetski.product.v1.ListConversationGroupsResponse)`
- `UpdateConversationGroup(.jetski.product.v1.UpdateConversationGroupRequest) -> (.jetski.product.v1.ConversationGroup)`

### `s2a.proto.S2AService` (1 methods)
- Source descriptor: `security/zatar/s2a/proto/s2a.proto`

- `SetUpSession(stream .s2a.proto.SessionReq) -> (stream .s2a.proto.SessionResp)`

### `s2a.proto.v2.S2AService` (1 methods)
- Source descriptor: `third_party/s2a_proto/s2a/proto/v2/s2a.proto`

- `SetUpSession(stream .s2a.proto.v2.SessionReq) -> (stream .s2a.proto.v2.SessionResp)`

---

## 4. AntigravityFlow Companion MCP & Daemon Local Control API (v3.1.2)

In addition to upstream Antigravity Language Server RPCs (`StartCascade`, `SendUserCascadeMessage`, `GetCascadeTrajectorySteps`, `UpdateConversationAnnotations`, `HandleCascadeUserInteraction`, `RefreshMcpServers`, `Login`, `GetLoginSession`, `SwitchLoginToAuthCode`, `SubmitLoginAuthCode`, `CancelLogin`), AntigravityFlow `v3.1.2` exposes its own authenticated local bridges (`127.0.0.1:48198` with `X-AntigravityFlow-Token`) and stdio MCP server (`daemon.py --mcp-desktop`):

### 4.1 `antigravityflow_desktop` Stdio MCP Tools (`mcp_desktop.py`)

| Tool | Purpose | Key Capabilities |
|---|---|---|
| `desktop_inspect` | Visual screen capture | Zero-copy RAM GDI capture (`WDA_EXCLUDEFROMCAPTURE` hides LiveTalk), `0..1000` cyan grid, up to 120 numbered Set-of-Mark boxes, optional `window_only` crop preserving global coordinates, inline JPEG `ImageContent`. |
| `desktop_click` | Zero-screenshot or coordinate click | Deadline-safe single-pass UIA lookup by `name` / `control_type` / `window_title` (including Taskbar & Quick Settings), or `mark_id` / normalized `(x, y)`; supports compound `text`, `press_enter`, and `inspect_after` in 1 turn. |
| `desktop_type` | Safe Unicode input | Types or pastes UTF-16/Hinglish text into external apps with automatic Z-order external focus handoff; optional `target_name` clicks input field first in 1 turn. |
| `desktop_sound` | Windows CoreAudio & Mixer | Controls output speakers & input microphones (`flow="output|input|both"`), volume/mute, endpoint switching (`Speakers`/`Headphones`), per-app Volume Mixer (`list_apps`, `app_volume`, `app_mute`, `app_unmute`), and Sound Settings/Quick Settings. |
| `desktop_system` | Windows OS & Display control | Controls monitor brightness (`WmiMonitorBrightness`), Dark/Light theme, OS panels (`quick_settings`, `sound`, `display`, `bluetooth`, `wifi`, `mixer`, `task_manager`), window snapping, and power states. |
| `desktop_seq` | Multi-step atomic workflows | Chains `launch`, `focus`, `close_window`, `elements`, `inspect`, `click`, `drag_drop`, `select_and_copy`, `scroll`, `paste`, `hotkey`, `sound`, `system`, `media`, `wait`, and `end_call`. |
| `desktop_launch` | Detached process launcher | Opens Win32 apps, UWP/Store apps (`Get-StartApps`), `ms-settings:` pages, or URLs detached outside job objects and focuses them. |
| `desktop_window` | Window, UIA & media ops | `list`, `focus`, `close` (targeted `WM_CLOSE`; `Alt+F4` supports `force=True`), `elements`, `hotkey`, `scroll`, `media`, `sound`, and `clipboard_read`. |
| `desktop_camera` | Smart webcam snapshot | Probes physical webcams via `camera_probe.html`, skipping black/shuttered sensors and returning inline JPEG. |
| `desktop_livetalk` | LiveTalk session control | `end_call`, `new_chat`, `mute`, `unmute`. |

### 4.2 Daemon `/auth/login/*`, `/livetalk/*` & `/desktop/*` HTTP Control Routes (`daemon.py`)

- `POST /auth/login/start`, `GET /auth/login/status`, `POST /auth/login/auth-code-mode`, `POST /auth/login/code`, `POST /auth/login/cancel`.
- `POST /livetalk/start`, `/livetalk/stop`, `/livetalk/toggle`, `/livetalk/mute`, `/livetalk/speaker-mute`, `/livetalk/speed`, `/livetalk/voice`, `/livetalk/model`, `/livetalk/policy`, `/livetalk/text`, `/livetalk/new-chat`, `/livetalk/approval`, `/livetalk/client-state`, `GET /livetalk/status`, `GET /livetalk/stream` (NDJSON).
- `GET /desktop/windows`, `GET /desktop/clipboard`, `POST /desktop/inspect`, `/desktop/launch`, `/desktop/act`, `/desktop/seq` (with PowerShell 5.1 `{"value":[...]}` unwrap), `/desktop/sound`, `/desktop/system`, `/desktop/camera`, `/desktop/clipboard`, `/desktop/livetalk`.
