const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('api', {
  // Window controls
  minimize: () => ipcRenderer.invoke('window-minimize'),
  maximize: () => ipcRenderer.invoke('window-maximize'),
  close: () => ipcRenderer.invoke('window-close'),
  quitApp: () => ipcRenderer.invoke('app-quit'),

  // History & Config
  getHistory: () => ipcRenderer.invoke('get-history'),
  deleteHistoryItem: (id) => ipcRenderer.invoke('delete-history-item', id),
  clearHistory: () => ipcRenderer.invoke('clear-history'),
  getConfig: () => ipcRenderer.invoke('get-config'),
  saveConfig: (cfg) => ipcRenderer.invoke('save-config', cfg),
  setKeyRecordingActive: (active) => ipcRenderer.invoke('set-key-recording-active', active),

  // Audio & Transcription
  getAudioUrl: (id) => ipcRenderer.invoke('get-audio-url', id),
  extractAudio: (id) => ipcRenderer.invoke('extract-audio', id),
  retryTranscription: (id) => ipcRenderer.invoke('retry-transcription', id),

  // Vocabulary & Technical Acronyms
  getVocabulary: () => ipcRenderer.invoke('get-vocabulary'),
  saveVocabulary: (vocab) => ipcRenderer.invoke('save-vocabulary', vocab),

  // Quota & User Allowance Summary
  getQuotaSummary: (opts) => ipcRenderer.invoke('get-quota-summary', opts),
  getUserCache: () => ipcRenderer.invoke('get-user-cache'),
  getAvailableModels: (opts) => ipcRenderer.invoke('get-available-models', opts),
  getDaemonStatus: () => ipcRenderer.invoke('get-daemon-status'),
  getAntigravityStatus: (opts) => ipcRenderer.invoke('get-antigravity-status', opts),
  openAntigravityApp: () => ipcRenderer.invoke('open-antigravity-app'),
  startAntigravityLogin: (opts) => ipcRenderer.invoke('antigravity-login-start', opts),
  getAntigravityLoginStatus: () => ipcRenderer.invoke('antigravity-login-status'),
  switchAntigravityLoginToCode: () => ipcRenderer.invoke('antigravity-login-code-mode'),
  submitAntigravityLoginCode: (code) => ipcRenderer.invoke('antigravity-login-submit-code', code),
  cancelAntigravityLogin: () => ipcRenderer.invoke('antigravity-login-cancel'),
  openExternalUrl: (url) => ipcRenderer.invoke('open-external-url', url),
  openArtifactFile: (target) => ipcRenderer.invoke('open-artifact-file', target),
  openArtifactExternal: (target) => ipcRenderer.invoke('open-artifact-external', target),
  showArtifactInFolder: (target) => ipcRenderer.invoke('show-artifact-in-folder', target),
  closeArtifactWindow: () => ipcRenderer.invoke('close-artifact-window'),
  onArtifactData: (callback) => {
    const fn = (_, data) => callback(data);
    ipcRenderer.on('artifact-data', fn);
    return () => ipcRenderer.removeListener('artifact-data', fn);
  },

  // Speech Macros & Snippets Engine
  getMacros: () => ipcRenderer.invoke('get-macros'),
  saveMacro: (macro) => ipcRenderer.invoke('save-macro', macro),
  deleteMacro: (id) => ipcRenderer.invoke('delete-macro', id),
  expandMacro: (text) => ipcRenderer.invoke('expand-macro', text),

  // Desktop Gemini Assistant & System Controls
  openAssistant: (opts) => ipcRenderer.invoke('open-assistant', opts),
  closeAssistant: () => ipcRenderer.invoke('close-assistant'),
  toggleAssistant: () => ipcRenderer.invoke('toggle-assistant'),
  openDashboard: (opts) => ipcRenderer.invoke('open-dashboard', opts),
  resizeAssistant: (size) => ipcRenderer.invoke('resize-assistant', size),
  getAssistantBounds: () => ipcRenderer.invoke('get-assistant-bounds'),
  setAssistantAppearance: (cfg) => ipcRenderer.invoke('set-assistant-appearance', cfg),
  setOverlayFocusable: (flag) => ipcRenderer.sendSync('set-overlay-focusable-sync', Boolean(flag)),
  previewPill: (opts) => ipcRenderer.invoke('preview-pill', opts),
  refinePrompt: (params) => ipcRenderer.invoke('refine-prompt', params),
  webSearch: (query) => ipcRenderer.invoke('web-search', query),
  triggerDictation: (params) => ipcRenderer.invoke('trigger-dictation', params),
  undoLastPaste: () => ipcRenderer.invoke('undo-last-paste'),
  startMicTest: (opts) => ipcRenderer.invoke('start-mic-test', opts),
  stopMicTest: () => ipcRenderer.invoke('stop-mic-test'),
  queryAssistant: (params) => ipcRenderer.invoke('query-assistant', params),
  resolveAssistantApproval: (params) => ipcRenderer.invoke('resolve-assistant-approval', params),
  getAssistantConversations: (params) => ipcRenderer.invoke('get-assistant-conversations', params),
  getAssistantConversation: (params) => ipcRenderer.invoke('get-assistant-conversation', params),
  renameAssistantConversation: (params) => ipcRenderer.invoke('rename-assistant-conversation', params),
  pinAssistantConversation: (params) => ipcRenderer.invoke('pin-assistant-conversation', params),
  deleteAssistantConversation: (params) => ipcRenderer.invoke('delete-assistant-conversation', params),
  clearAssistantConversations: () => ipcRenderer.invoke('clear-assistant-conversations'),
  pickAssistantImage: () => ipcRenderer.invoke('pick-assistant-image'),
  executeSystemCommand: (command) => ipcRenderer.invoke('execute-system-command', command),
  captureScreenshot: () => ipcRenderer.invoke('capture-screenshot'),
  writeClipboardText: (text) => ipcRenderer.invoke('write-clipboard-text', text),
  readClipboardImage: () => ipcRenderer.invoke('read-clipboard-image'),
  pasteToActiveWindow: (text) => ipcRenderer.invoke('paste-to-active-window', text),
  // Edge TTS Online Speech Engine
  getTtsVoices: () => ipcRenderer.invoke('get-tts-voices'),
  playTtsDemo: (payload) => ipcRenderer.invoke('play-tts-demo', payload),
  synthesizeSpeech: (params) => ipcRenderer.invoke('synthesize-speech', params),
  getSystemTheme: () => ipcRenderer.invoke('get-system-theme'),

  // Bring Your Own Key (BYOK) Gemini API (DPAPI-encrypted in backend)
  getByokStatus: () => ipcRenderer.invoke('byok-status'),
  saveByokKey: (key) => ipcRenderer.invoke('byok-save-key', key),
  clearByokKey: () => ipcRenderer.invoke('byok-clear-key'),
  testByokKey: (key) => ipcRenderer.invoke('byok-test-key', key),
  resetByokUsage: () => ipcRenderer.invoke('byok-usage-reset'),

  // App Info, Auto-Updater & Maintenance
  getAppVersion: () => ipcRenderer.invoke('get-app-version'),
  getUpdateState: () => ipcRenderer.invoke('get-update-state'),
  checkForUpdates: (opts) => ipcRenderer.invoke('check-for-updates', opts),
  downloadUpdate: () => ipcRenderer.invoke('download-update'),
  cancelUpdateDownload: () => ipcRenderer.invoke('cancel-update-download'),
  installUpdate: (opts) => ipcRenderer.invoke('install-update', opts),
  skipUpdateVersion: (ver) => ipcRenderer.invoke('skip-update-version', ver),
  openUpdateCenter: () => ipcRenderer.invoke('open-update-center'),
  getAudioInputDevices: (opts) => ipcRenderer.invoke('get-audio-input-devices', opts),
  cleanupAudioVault: (opts) => ipcRenderer.invoke('cleanup-audio-vault', opts),
  getStorageStats: () => ipcRenderer.invoke('get-storage-stats'),
  deleteAllRecordings: (opts) => ipcRenderer.invoke('delete-all-recordings', opts),
  deleteAllAssistantMedia: () => ipcRenderer.invoke('delete-all-assistant-media'),
  applyHistoryRetention: (opts) => ipcRenderer.invoke('apply-history-retention', opts),
  openDataFolder: () => ipcRenderer.invoke('open-data-folder'),
  openLogsFolder: () => ipcRenderer.invoke('open-logs-folder'),
  exportSettingsBundle: () => ipcRenderer.invoke('export-settings-bundle'),
  importSettingsBundle: () => ipcRenderer.invoke('import-settings-bundle'),
  exportTranscripts: (opts) => ipcRenderer.invoke('export-transcripts', opts),
  exportDiagnosticsBundle: () => ipcRenderer.invoke('export-diagnostics-bundle'),
  resetDefaultSettings: () => ipcRenderer.invoke('reset-default-settings'),

  // Event Listeners
  onAssistantVoiceQuery: (callback) => ipcRenderer.on('assistant-voice-query', (_, text) => callback(text)),
  onAssistantVoiceState: (callback) => ipcRenderer.on('assistant-voice-state', (_, state) => callback(state)),
  onAssistantVoiceLevel: (callback) => {
    const fn = (_, evt) => callback(evt);
    ipcRenderer.on('assistant-voice-level', fn);
    return () => ipcRenderer.removeListener('assistant-voice-level', fn);
  },
  onAssistantFocusPrompt: (callback) => ipcRenderer.on('assistant-focus-prompt', (_, data) => callback(data)),
  onOpenAssistantConversation: (callback) => ipcRenderer.on('assistant-open-conversation', (_, id) => callback(id)),
  onAssistantStreamEvent: (callback) => {
    const fn = (_, evt) => callback(evt);
    ipcRenderer.on('assistant-stream-event', fn);
    return () => ipcRenderer.removeListener('assistant-stream-event', fn);
  },
  onConfigUpdated: (callback) => ipcRenderer.on('config-updated', (_, cfg) => callback(cfg)),
  onHistoryUpdated: (callback) => {
    const fn = (_, evt) => callback(evt);
    ipcRenderer.on('history-updated', fn);
    return () => ipcRenderer.removeListener('history-updated', fn);
  },
  onConversationsUpdated: (callback) => {
    const fn = (_, evt) => callback(evt);
    ipcRenderer.on('conversations-updated', fn);
    return () => ipcRenderer.removeListener('conversations-updated', fn);
  },
  onUpdateStatus: (callback) => ipcRenderer.on('update-status', (_, state) => callback(state)),
  onOpenUpdateView: (callback) => ipcRenderer.on('open-update-view', (_, state) => callback(state)),
  onOpenDashboardView: (callback) => ipcRenderer.on('open-dashboard-view', (_, view) => callback(view)),
  onStartAntigravityLogin: (callback) => ipcRenderer.on('start-antigravity-login', () => callback()),
  onByokStatusChanged: (callback) => {
    const fn = (_, st) => callback(st);
    ipcRenderer.on('byok-status-changed', fn);
    return () => ipcRenderer.removeListener('byok-status-changed', fn);
  },

  // LiveTalk Real-Time Voice & Desktop Control
  openLiveTalk: (opts) => ipcRenderer.invoke('open-livetalk', opts),
  closeLiveTalk: () => ipcRenderer.invoke('close-livetalk'),
  startLiveTalk: (opts) => ipcRenderer.invoke('livetalk-start', opts),
  stopLiveTalk: () => ipcRenderer.invoke('livetalk-stop'),
  getLiveTalkStatus: () => ipcRenderer.invoke('livetalk-status'),
  controlLiveTalk: (action, payload) => ipcRenderer.invoke('livetalk-control', { action, payload }),
  resizeLiveTalk: (size) => ipcRenderer.invoke('resize-livetalk', size),
  setLiveTalkAlwaysOnTop: (flag) => ipcRenderer.invoke('set-livetalk-top', Boolean(flag)),
  sendLiveTalkMicPcm: (pcmBuf) => ipcRenderer.send('livetalk-mic-pcm', pcmBuf),
  onLiveTalkAudio: (callback) => {
    const fn = (_, pcmUint8) => callback(pcmUint8);
    ipcRenderer.on('livetalk-audio', fn);
    return () => ipcRenderer.removeListener('livetalk-audio', fn);
  },
  onLiveTalkEvent: (callback) => {
    const fn = (_, evt) => callback(evt);
    ipcRenderer.on('livetalk-event', fn);
    return () => ipcRenderer.removeListener('livetalk-event', fn);
  }
});
