const { app, BrowserWindow, Menu, ipcMain, dialog, screen, desktopCapturer, clipboard, shell, Notification, nativeTheme, nativeImage, powerMonitor } = require('electron');
const path = require('path');
const fs = require('fs');
const os = require('os');
const http = require('http');
const crypto = require('crypto');
const { pathToFileURL, fileURLToPath } = require('url');
const { execFile } = require('child_process');
const { createUpdater } = require('./updater');
const { DirectVoiceWsClient } = require('./livetalk_ws');

const ALLOW_DEVTOOLS = process.env.ANTIGRAVITYFLOW_ALLOW_DEVTOOLS === '1';

const BASE_DIR = path.join(__dirname, '..');
const APPDATA_DIR = process.env.APPDATA;
const DATA_DIR = APPDATA_DIR ? path.join(APPDATA_DIR, 'AntigravityFlow') : path.join(BASE_DIR, 'data');
const RECORDINGS_DIR = path.join(DATA_DIR, 'recordings');
const DB_PATH = path.join(DATA_DIR, 'flow.db');
const HISTORY_PATH = path.join(DATA_DIR, 'history.json');
const CONFIG_PATH = path.join(DATA_DIR, 'config.json');
const VOCAB_PATH = path.join(DATA_DIR, 'vocabulary.json');
const USER_CACHE_PATH = path.join(DATA_DIR, 'user_cache.json');
const KEY_RECORDING_LOCK = path.join(DATA_DIR, '.key_recording');
const BRIDGE_TOKEN_PATH = path.join(DATA_DIR, 'bridge.token');
const DAEMON_PID_PATH = path.join(DATA_DIR, 'daemon.pid');
const ANTIGRAVITY_WEBSITE_URL = 'https://antigravity.google';
const ANTIGRAVITY_DOWNLOAD_URL = 'https://antigravity.google/download';

let antigravityInstallCache = null;
let antigravityInstallCacheTs = 0;

function execFileAsync(bin, args, timeoutMs = 2000) {
  return new Promise((resolve) => {
    try {
      execFile(bin, args, { windowsHide: true, timeout: timeoutMs }, (err, stdout) => {
        resolve(err ? '' : String(stdout || ''));
      });
    } catch (_) {
      resolve('');
    }
  });
}

function cleanRegistryExePath(rawVal) {
  if (!rawVal) return '';
  let s = String(rawVal).trim();
  if (s.startsWith('"')) {
    const endQ = s.indexOf('"', 1);
    if (endQ > 1) return s.slice(1, endQ);
  }
  const commaIdx = s.indexOf(',');
  if (commaIdx !== -1) s = s.slice(0, commaIdx).trim();
  return s.replace(/^"+|"+$/g, '').trim();
}

async function detectAntigravityInstallation({ refresh = false } = {}) {
  const now = Date.now();
  if (!refresh && antigravityInstallCache && (now - antigravityInstallCacheTs < 8000)) {
    return antigravityInstallCache;
  }

  const localApp = process.env.LOCALAPPDATA || '';
  const userProf = process.env.USERPROFILE || os.homedir() || '';
  const progFiles = process.env.PROGRAMFILES || '';
  const progX86 = process.env['PROGRAMFILES(X86)'] || '';

  const diskCandidates = [
    { path: path.join(localApp, 'Programs', 'Antigravity', 'Antigravity.exe'), kind: 'app', source: 'desktop_app' },
    { path: path.join(localApp, 'Programs', 'Antigravity', 'resources', 'bin', 'language_server.exe'), kind: 'ls', source: 'language_server' },
    { path: path.join(localApp, 'Programs', 'Antigravity IDE', 'Antigravity IDE.exe'), kind: 'app', source: 'ide' },
    { path: path.join(localApp, 'Programs', 'Antigravity IDE', 'resources', 'bin', 'language_server.exe'), kind: 'ls', source: 'language_server' },
    { path: path.join(localApp, 'Programs', 'Google', 'Antigravity', 'Antigravity.exe'), kind: 'app', source: 'desktop_app' },
    { path: path.join(localApp, 'agy', 'bin', 'agy.exe'), kind: 'cli', source: 'cli' },
    { path: path.join(userProf, '.gemini', 'bin', 'language_server.exe'), kind: 'ls', source: 'language_server' },
    { path: path.join(userProf, '.gemini', 'antigravity', 'bin', 'language_server.exe'), kind: 'ls', source: 'language_server' },
    { path: path.join(progFiles, 'Antigravity', 'Antigravity.exe'), kind: 'app', source: 'desktop_app' },
    { path: path.join(progFiles, 'Antigravity', 'resources', 'bin', 'language_server.exe'), kind: 'ls', source: 'language_server' },
    { path: path.join(progFiles, 'Antigravity IDE', 'Antigravity IDE.exe'), kind: 'app', source: 'ide' },
    { path: path.join(progFiles, 'Google', 'Antigravity', 'Antigravity.exe'), kind: 'app', source: 'desktop_app' },
    { path: path.join(progX86, 'Antigravity', 'Antigravity.exe'), kind: 'app', source: 'desktop_app' },
    { path: path.join(progX86, 'Antigravity IDE', 'Antigravity IDE.exe'), kind: 'app', source: 'ide' },
    { path: path.join(localApp, 'Microsoft', 'WindowsApps', 'agy.exe'), kind: 'cli', source: 'cli' },
    { path: path.join(localApp, 'Microsoft', 'WindowsApps', 'antigravity.exe'), kind: 'cli', source: 'cli' }
  ];

  let appPath = null;
  let languageServerPath = null;
  let cliPath = null;
  let source = null;

  for (const cand of diskCandidates) {
    if (!cand.path || cand.path.startsWith(path.sep)) continue;
    try {
      if (fs.existsSync(cand.path) && fs.statSync(cand.path).isFile()) {
        if (cand.kind === 'app' && !appPath) appPath = cand.path;
        if (cand.kind === 'ls' && !languageServerPath) languageServerPath = cand.path;
        if (cand.kind === 'cli' && !cliPath) cliPath = cand.path;
        if (!source) source = cand.source;
      }
    } catch (_) {}
  }

  if (!appPath && !languageServerPath && !cliPath && process.platform === 'win32') {
    const whereOut = await execFileAsync('where.exe', ['agy', 'antigravity', 'antigravity-ide'], 1500);
    for (const rawLine of whereOut.split(/\r?\n/)) {
      const line = rawLine.trim();
      if (!line || /antigravityflow/i.test(line)) continue;
      try {
        if (fs.existsSync(line) && fs.statSync(line).isFile()) {
          cliPath = line;
          source = source || 'cli';
          break;
        }
      } catch (_) {}
    }
  }

  if (!appPath && !languageServerPath && !cliPath && process.platform === 'win32') {
    const uninstallRoots = [
      'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall',
      'HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall',
      'HKLM\\Software\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall'
    ];
    for (const rootKey of uninstallRoots) {
      if (appPath) break;
      const regOut = await execFileAsync('reg', ['query', rootKey, '/s', '/f', 'Antigravity', '/d'], 2000);
      if (!regOut) continue;
      const blocks = regOut.split(/\r?\n\s*\r?\n/);
      for (const blk of blocks) {
        const dispMatch = blk.match(/DisplayName\s+REG_\w+\s+(.+)/i);
        const dispName = dispMatch ? dispMatch[1].trim() : '';
        if (!dispName || !/antigravity/i.test(dispName) || /antigravityflow/i.test(dispName)) continue;
        const iconMatch = blk.match(/DisplayIcon\s+REG_\w+\s+(.+)/i);
        const iconExe = iconMatch ? cleanRegistryExePath(iconMatch[1]) : '';
        if (iconExe && !/antigravityflow/i.test(iconExe) && !/unins/i.test(path.basename(iconExe)) && fs.existsSync(iconExe)) {
          appPath = iconExe;
          source = 'registry';
          break;
        }
        const locMatch = blk.match(/InstallLocation\s+REG_\w+\s+(.+)/i);
        const locDir = locMatch ? locMatch[1].trim().replace(/^"+|"+$/g, '') : '';
        if (locDir && !/antigravityflow/i.test(locDir) && fs.existsSync(locDir)) {
          for (const rel of ['Antigravity.exe', 'Antigravity IDE.exe', path.join('resources', 'bin', 'language_server.exe')]) {
            const c = path.join(locDir, rel);
            if (fs.existsSync(c)) {
              if (rel.includes('language_server')) languageServerPath = c;
              else appPath = c;
              source = 'registry';
              break;
            }
          }
          if (appPath || languageServerPath) break;
        }
      }
    }
  }

  const installed = Boolean(appPath || languageServerPath || cliPath);
  const result = {
    installed,
    appPath,
    languageServerPath,
    cliPath,
    source,
    downloadUrl: ANTIGRAVITY_DOWNLOAD_URL,
    websiteUrl: ANTIGRAVITY_WEBSITE_URL
  };
  antigravityInstallCache = result;
  antigravityInstallCacheTs = Date.now();
  return result;
}

process.on('uncaughtException', (err) => {
  try {
    if (!fs.existsSync(DATA_DIR)) fs.mkdirSync(DATA_DIR, { recursive: true });
    const uiCrashLog = path.join(DATA_DIR, 'ui_crash.log');
    if (fs.existsSync(uiCrashLog) && fs.statSync(uiCrashLog).size >= 2 * 1024 * 1024) {
      const bak = `${uiCrashLog}.1`;
      try { if (fs.existsSync(bak)) fs.unlinkSync(bak); } catch (_) {}
      try { fs.renameSync(uiCrashLog, bak); } catch (_) {}
    }
    fs.appendFileSync(uiCrashLog, `${new Date().toISOString()}\n${String(err && err.stack ? err.stack : err)}\n\n`);
  } catch (_) {}
});

// Dedicated cache in user profile
app.setPath('userData', path.join(app.getPath('appData'), 'AntigravityFlowUI'));

// Shared localhost HTTP control bridge authentication token
let cachedBridgeToken = null;

function readBridgeTokenFromDisk() {
  try {
    if (fs.existsSync(BRIDGE_TOKEN_PATH)) {
      const raw = fs.readFileSync(BRIDGE_TOKEN_PATH, 'utf-8').trim();
      if (raw.length >= 32) return raw;
    }
  } catch (_) {}
  return '';
}

function getBridgeToken(forceReload = false) {
  if (!forceReload && cachedBridgeToken && cachedBridgeToken.length >= 32) {
    return cachedBridgeToken;
  }
  const diskTok = readBridgeTokenFromDisk();
  if (diskTok) {
    cachedBridgeToken = diskTok;
    return cachedBridgeToken;
  }
  const envTok = String(process.env.ANTIGRAVITYFLOW_BRIDGE_TOKEN || '').trim();
  if (envTok.length >= 32) {
    cachedBridgeToken = envTok;
    return cachedBridgeToken;
  }
  const fresh = crypto.randomBytes(32).toString('hex');
  try {
    writeFileAtomicSync(BRIDGE_TOKEN_PATH, fresh);
  } catch (_) {}
  cachedBridgeToken = fresh;
  return cachedBridgeToken;
}

async function initBridgeTokenOnStartup() {
  const envTok = String(process.env.ANTIGRAVITYFLOW_BRIDGE_TOKEN || '').trim();
  if (envTok.length >= 32) {
    cachedBridgeToken = envTok;
    if (readBridgeTokenFromDisk() !== envTok) {
      try { writeFileAtomicSync(BRIDGE_TOKEN_PATH, envTok); } catch (_) {}
    }
    return cachedBridgeToken;
  }
  // If standalone daemon is already live on 48198, adopt its disk token
  const daemonUp = await new Promise((resolve) => {
    const req = http.request({ hostname: '127.0.0.1', port: 48198, path: '/health', method: 'GET', timeout: 300 }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on('error', () => resolve(false));
    req.on('timeout', () => { req.destroy(); resolve(false); });
    req.end();
  });
  if (daemonUp) {
    const diskTok = readBridgeTokenFromDisk();
    if (diskTok) {
      cachedBridgeToken = diskTok;
      return cachedBridgeToken;
    }
  }
  const fresh = crypto.randomBytes(32).toString('hex');
  try { writeFileAtomicSync(BRIDGE_TOKEN_PATH, fresh); } catch (_) {}
  cachedBridgeToken = fresh;
  return cachedBridgeToken;
}

function daemonRequestHeaders(extra = {}) {
  return { ...extra, 'X-AntigravityFlow-Token': getBridgeToken() };
}

function timingSafeTokenEqual(provided, expected) {
  if (!provided || !expected) return false;
  const a = Buffer.from(String(provided), 'utf-8');
  const b = Buffer.from(String(expected), 'utf-8');
  if (a.length !== b.length) return false;
  return crypto.timingSafeEqual(a, b);
}

function validateBridgeRequest(req, expectedPort, requireToken = true) {
  const host = String(req.headers.host || '').trim().toLowerCase();
  if (host && !['127.0.0.1', `127.0.0.1:${expectedPort}`, 'localhost', `localhost:${expectedPort}`].includes(host)) {
    return { ok: false, code: 403, error: 'Forbidden host' };
  }
  if (req.headers.origin) {
    return { ok: false, code: 403, error: 'Cross-origin requests are not allowed' };
  }
  const secFetch = String(req.headers['sec-fetch-site'] || '').trim().toLowerCase();
  if (secFetch && secFetch !== 'none') {
    return { ok: false, code: 403, error: 'Browser fetch requests are not allowed' };
  }
  if (!requireToken) return { ok: true };
  const provided = String(req.headers['x-antigravityflow-token'] || '').trim();
  if (timingSafeTokenEqual(provided, getBridgeToken())) {
    return { ok: true };
  }
  if (timingSafeTokenEqual(provided, getBridgeToken(true))) {
    return { ok: true };
  }
  return { ok: false, code: 401, error: 'Unauthorized local bridge request' };
}

// Legacy v1 static AES-256-CBC key matching crypto_audio.py fallback; AFV2 DPAPI blobs decrypt via backend.
const _SECRET = Buffer.from('AntigravityFlow_Encrypted_Audio_Storage_Vault_2026', 'utf-8');
const AES_KEY = crypto.createHash('sha256').update(_SECRET).digest();
const VAULT_MAGIC_V2 = Buffer.from('AFV2', 'ascii');

function decryptLegacyAudioBuffer(encBuffer) {
  if (encBuffer.length <= 16) {
    throw new Error('Encrypted file is too small or corrupted.');
  }
  const iv = encBuffer.subarray(0, 16);
  const ciphertext = encBuffer.subarray(16);
  const decipher = crypto.createDecipheriv('aes-256-cbc', AES_KEY, iv);
  return Buffer.concat([decipher.update(ciphertext), decipher.final()]);
}

function resolveSafeRecordingPath(id, ext = '.enc') {
  const idStr = String(id === null || id === undefined ? '' : id).trim();
  if (!/^[1-9]\d*$/.test(idStr)) {
    throw new Error('Invalid recording id.');
  }
  const baseDir = path.resolve(RECORDINGS_DIR);
  const target = path.resolve(baseDir, `${idStr}${ext}`);
  if (!target.startsWith(baseDir + path.sep)) {
    throw new Error('Invalid recording path.');
  }
  return { idStr, target };
}

async function decryptRecordingBuffer(id) {
  const { idStr, target: encPath } = resolveSafeRecordingPath(id, '.enc');
  if (!fs.existsSync(encPath)) {
    throw new Error('Recording audio file not found on disk.');
  }
  const encBuffer = fs.readFileSync(encPath);
  if (encBuffer.length >= 4 && encBuffer.subarray(0, 4).equals(VAULT_MAGIC_V2)) {
    try {
      const safeId = Number.isSafeInteger(Number(idStr)) ? Number(idStr) : idStr;
      const daemonRes = await callDaemonControl('/assistant/audio/decrypt', { id: safeId }, 8000);
      if (daemonRes && daemonRes.success && daemonRes.wav_base64) {
        return Buffer.from(daemonRes.wav_base64, 'base64');
      }
    } catch (_) {}
    const stdout = await runBackendCommand('decrypt-audio', [idStr], { timeout: 10000 });
    const parsed = parseBackendJson(stdout);
    if (!parsed || !parsed.success || !parsed.wav_base64) {
      throw new Error((parsed && parsed.error) || 'Failed to unwrap DPAPI audio vault.');
    }
    return Buffer.from(parsed.wav_base64, 'base64');
  }
  return decryptLegacyAudioBuffer(encBuffer);
}

function getPythonExecutable(preferWindowless = false) {
  if (process.env.PYTHON_PATH && fs.existsSync(process.env.PYTHON_PATH)) {
    if (preferWindowless) {
      const pyw = process.env.PYTHON_PATH.replace(/python\.exe$/i, 'pythonw.exe');
      if (pyw !== process.env.PYTHON_PATH && fs.existsSync(pyw)) return pyw;
    }
    return process.env.PYTHON_PATH;
  }
  const pyVerDirs = [
    'C:\\Program Files\\Python314',
    'C:\\Program Files\\Python313',
    'C:\\Program Files\\Python312',
    'C:\\Program Files\\Python311',
    path.join(process.env.LOCALAPPDATA || '', 'Programs', 'Python', 'Python314'),
    path.join(process.env.LOCALAPPDATA || '', 'Programs', 'Python', 'Python313'),
    path.join(process.env.LOCALAPPDATA || '', 'Programs', 'Python', 'Python312'),
    path.join(process.env.LOCALAPPDATA || '', 'Programs', 'Python', 'Python311')
  ];
  const exeNames = preferWindowless ? ['pythonw.exe', 'python.exe'] : ['python.exe'];
  for (const dir of pyVerDirs) {
    for (const binName of exeNames) {
      const candidate = path.join(dir, binName);
      if (fs.existsSync(candidate)) return candidate;
    }
  }
  return preferWindowless ? 'pythonw' : 'python';
}

function getBackendExecutable() {
  if (app.isPackaged) {
    const packagedCandidates = [
      path.join(process.resourcesPath, 'bin', 'AntigravityFlowDaemon', 'AntigravityFlowDaemon.exe'),
      path.join(process.resourcesPath, 'bin', 'AntigravityFlowDaemon.exe')
    ];
    for (const cand of packagedCandidates) {
      if (fs.existsSync(cand)) return cand;
    }
  }
  const localDistCandidates = [
    path.join(BASE_DIR, 'dist', 'AntigravityFlowDaemon', 'AntigravityFlowDaemon.exe'),
    path.join(BASE_DIR, 'dist', 'AntigravityFlowDaemon.exe')
  ];
  for (const localDistDaemon of localDistCandidates) {
    if (fs.existsSync(localDistDaemon)) {
      try {
        const exeMtime = fs.statSync(localDistDaemon).mtimeMs;
        const pySources = [
          'daemon.py', 'assistant_service.py', 'audio_focus.py', 'db.py',
          'llm_refiner.py', 'edge_tts_service.py', 'quota_service.py',
          'formatter.py', 'retranscribe.py', 'system_context.py',
          'batch_transcriber.py', 'accumulator.py', 'dsp_pipeline.py',
          'context_peeker.py', 'pill.py', 'prompts.py', 'crypto_audio.py',
          'desktop_control.py', 'mcp_desktop.py', 'livetalk_service.py',
          'gemini_byok_service.py', 'offline_fallback.py'
        ];
        const hasNewerPy = pySources.some((f) => {
          const p = path.join(BASE_DIR, f);
          return fs.existsSync(p) && fs.statSync(p).mtimeMs > exeMtime;
        });
        if (hasNewerPy) return null;
      } catch (_) {}
      return localDistDaemon;
    }
  }
  return null;
}

let isSpawningDaemon = false;
let daemonSpawnTimer = null;
let spawnedDaemonPid = null;
let inFlightDaemonWaitPromise = null;

function isProcessAlive(pid) {
  if (!pid || typeof pid !== 'number') return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (e) {
    return e && e.code === 'EPERM';
  }
}

function getSafeDaemonCwd(exe) {
  try {
    if (app.isPackaged) {
      if (!fs.existsSync(DATA_DIR)) fs.mkdirSync(DATA_DIR, { recursive: true });
      return DATA_DIR;
    }
  } catch (_) {}
  return fs.existsSync(BASE_DIR) ? BASE_DIR : (exe ? path.dirname(exe) : process.cwd());
}

function spawnDaemonProcess() {
  if (isAppQuitting) return;
  if (isSpawningDaemon) {
    if (!spawnedDaemonPid || isProcessAlive(spawnedDaemonPid)) return;
    // Previous spawn exited prematurely — allow immediate retry instead of hanging 25s
    isSpawningDaemon = false;
  }
  isSpawningDaemon = true;
  spawnedDaemonPid = null;
  if (daemonSpawnTimer) clearTimeout(daemonSpawnTimer);
  daemonSpawnTimer = setTimeout(() => {
    isSpawningDaemon = false;
    spawnedDaemonPid = null;
  }, 25000);

  const exe = getBackendExecutable();
  const { spawn } = require('child_process');
  const childEnv = {
    ...process.env,
    ANTIGRAVITYFLOW_LAUNCHED_BY_UI: '1',
    ANTIGRAVITYFLOW_BRIDGE_TOKEN: getBridgeToken()
  };

  const wireChild = (child) => {
    if (!child) return;
    spawnedDaemonPid = child.pid || null;
    child.on('exit', () => {
      if (spawnedDaemonPid === child.pid) {
        spawnedDaemonPid = null;
        isSpawningDaemon = false;
        if (daemonSpawnTimer) { clearTimeout(daemonSpawnTimer); daemonSpawnTimer = null; }
      }
    });
    child.on('error', () => {
      isSpawningDaemon = false;
      spawnedDaemonPid = null;
    });
    child.unref();
  };

  if (exe) {
    try {
      const child = spawn(exe, [], {
        cwd: getSafeDaemonCwd(exe),
        env: childEnv,
        detached: true,
        stdio: 'ignore',
        windowsHide: true
      });
      wireChild(child);
    } catch (e) {
      isSpawningDaemon = false;
      console.warn('[Daemon] Error spawning daemon executable:', e.message);
    }
  } else if (!app.isPackaged) {
    const launchPy = (pyBin) => {
      const daemonPy = path.join(BASE_DIR, 'daemon.py');
      const child = spawn(pyBin, [daemonPy], {
        cwd: BASE_DIR,
        env: childEnv,
        detached: true,
        stdio: 'ignore',
        windowsHide: true
      });
      wireChild(child);
    };
    try {
      launchPy(getPythonExecutable(true));
    } catch (e) {
      try {
        launchPy(getPythonExecutable(false));
      } catch (e2) {
        isSpawningDaemon = false;
        console.warn('[Daemon] Error spawning daemon Python worker:', e2.message);
      }
    }
  }
}

let daemonSupervisorInterval = null;
let isAppQuitting = false;
let shutdownDispatched = false;
const appBootTime = Date.now();

function parseBackendJson(stdout) {
  const trimmed = (stdout || '').trim();
  if (!trimmed) throw new Error('Empty backend output');
  try {
    return JSON.parse(trimmed);
  } catch (firstErr) {
    const lines = trimmed.split(/\r?\n/);
    for (let i = lines.length - 1; i >= 0; i--) {
      const line = lines[i].trim();
      if (line.startsWith('{') || line.startsWith('[')) {
        try {
          return JSON.parse(line);
        } catch (_) {}
      }
    }
    throw firstErr;
  }
}

let staleRestartPromise = null;
let lastStaleRestartMs = 0;

function getBackendExeSignature() {
  if (!app.isPackaged) return '';
  const exe = getBackendExecutable();
  if (!exe || !fs.existsSync(exe)) return '';
  try {
    const st = fs.statSync(exe, { bigint: true });
    return crypto.createHash('sha256').update(`${st.size}:${st.mtimeNs}`).digest('hex').slice(0, 24);
  } catch (_) {
    return '';
  }
}

function isHealthMismatch(healthData) {
  if (!app.isPackaged) return false;
  const expectedSig = getBackendExeSignature();
  if (!expectedSig) return false;
  if (!healthData || typeof healthData !== 'object') return true;
  if (healthData.frozen === false) return false;
  const actualSig = String(healthData.exe_sig || '').trim();
  return !actualSig || actualSig !== expectedSig;
}

async function restartStaleDaemonIfNeeded() {
  if (isAppQuitting || !app.isPackaged) return false;
  const now = Date.now();
  if (now - lastStaleRestartMs < 8000) return false;
  if (staleRestartPromise) return staleRestartPromise;
  lastStaleRestartMs = now;
  staleRestartPromise = (async () => {
    try {
      await new Promise((resolve) => {
        const req = http.request({
          hostname: '127.0.0.1',
          port: 48198,
          path: '/shutdown',
          method: 'POST',
          headers: daemonRequestHeaders({ 'Content-Type': 'application/json' }),
          timeout: 600,
        }, (res) => { res.resume(); resolve(); });
        req.on('error', resolve);
        req.on('timeout', () => { req.destroy(); resolve(); });
        req.write(JSON.stringify({ source: 'electron' }));
        req.end();
      });
      await new Promise((r) => setTimeout(r, 350));
      if (process.platform === 'win32') {
        const stillUp = await new Promise((resolve) => {
          const r = http.request({ hostname: '127.0.0.1', port: 48198, path: '/health', method: 'GET', timeout: 250 }, (res) => {
            res.resume();
            resolve(res.statusCode === 200);
          });
          r.on('error', () => resolve(false));
          r.on('timeout', () => { r.destroy(); resolve(false); });
          r.end();
        });
        if (stillUp) {
          let killed = false;
          try {
            const pidList = new Set();
            if (spawnedDaemonPid) pidList.add(String(spawnedDaemonPid));
            if (fs.existsSync(DAEMON_PID_PATH)) {
              const pTxt = fs.readFileSync(DAEMON_PID_PATH, 'utf8').trim();
              if (/^\d+$/.test(pTxt)) pidList.add(pTxt);
            }
            for (const pStr of pidList) {
              await execFileAsync('taskkill', ['/PID', pStr, '/T', '/F'], 1500);
              killed = true;
            }
          } catch (_) {}
          if (!killed) {
            await execFileAsync('powershell', [
              '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command',
              "Get-CimInstance Win32_Process -Filter \"Name='AntigravityFlowDaemon.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -notlike '*--mcp-desktop*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
            ], 2500);
          }
          await new Promise((r) => setTimeout(r, 300));
        }
      }
      isSpawningDaemon = false;
      spawnedDaemonPid = null;
      spawnDaemonProcess();
      return true;
    } catch (_) {
      return false;
    } finally {
      staleRestartPromise = null;
    }
  })();
  return staleRestartPromise;
}

function checkDaemonReadyOnce(timeoutMs = 450) {
  return new Promise((resolve) => {
    const req = http.request({
      hostname: '127.0.0.1',
      port: 48198,
      path: '/health',
      method: 'GET',
      timeout: timeoutMs
    }, (res) => {
      let body = '';
      res.on('data', (c) => { body += c; });
      res.on('end', () => {
        if (res.statusCode !== 200) return resolve(false);
        let parsed = null;
        try { parsed = JSON.parse(body || '{}'); } catch (_) {}
        if (isHealthMismatch(parsed)) {
          restartStaleDaemonIfNeeded().catch(() => {});
          return resolve(false);
        }
        isSpawningDaemon = false;
        resolve(true);
      });
    });
    req.on('error', () => resolve(false));
    req.on('timeout', () => { req.destroy(); resolve(false); });
    req.end();
  });
}

async function waitForDaemonReady(maxWaitMs = 15000) {
  if (isAppQuitting) return false;
  if (await checkDaemonReadyOnce(350)) return true;
  if (inFlightDaemonWaitPromise) return inFlightDaemonWaitPromise;

  const effectiveWaitMs = (Date.now() - appBootTime > 30000) ? Math.min(maxWaitMs, 2500) : maxWaitMs;
  inFlightDaemonWaitPromise = (async () => {
    try {
      const deadline = Date.now() + effectiveWaitMs;
      while (Date.now() < deadline && !isAppQuitting) {
        await new Promise(r => setTimeout(r, 150));
        if (await checkDaemonReadyOnce(350)) return true;
      }
      return false;
    } finally {
      inFlightDaemonWaitPromise = null;
    }
  })();

  return inFlightDaemonWaitPromise;
}

function ensureDaemonRunning() {
  if (isAppQuitting) return;
  const pingReq = http.request({
    hostname: '127.0.0.1',
    port: 48198,
    path: '/health',
    method: 'GET',
    timeout: 500
  }, (res) => {
    let body = '';
    res.on('data', (c) => { body += c; });
    res.on('end', () => {
      if (res.statusCode !== 200) return;
      let parsed = null;
      try { parsed = JSON.parse(body || '{}'); } catch (_) {}
      if (isHealthMismatch(parsed)) {
        restartStaleDaemonIfNeeded().catch(() => {});
        return;
      }
      isSpawningDaemon = false;
    });
  });
  pingReq.on('error', () => {
    if (!isAppQuitting) spawnDaemonProcess();
  });
  pingReq.on('timeout', () => {
    pingReq.destroy();
    if (!isAppQuitting) spawnDaemonProcess();
  });
  pingReq.end();
}

function runBackendCommand(subcommand, args = [], options = {}, callback) {
  if (typeof options === 'function') {
    callback = options;
    options = {};
  }
  const promise = new Promise((resolve, reject) => {
    const exe = getBackendExecutable();
    const finalArgs = [subcommand, ...args];
    const { timeout: customTimeout, ...restOpts } = options || {};
    const opts = { maxBuffer: 15 * 1024 * 1024, windowsHide: true, cwd: getSafeDaemonCwd(exe), ...restOpts };

    let targetBin = null;
    let targetArgs = null;
    if (exe) {
      targetBin = exe;
      targetArgs = finalArgs;
    } else if (!app.isPackaged) {
      targetBin = getPythonExecutable();
      targetArgs = [path.join(BASE_DIR, 'daemon.py'), ...finalArgs];
    } else {
      return reject(new Error('Backend daemon executable not found in application bundle.'));
    }

    let settled = false;
    let timer = null;
    const child = execFile(targetBin, targetArgs, opts, (err, stdout, stderr) => {
      if (timer) clearTimeout(timer);
      if (settled) return;
      settled = true;
      if (err) return reject(new Error(stderr || err.message));
      resolve(stdout);
    });

    if (customTimeout && customTimeout > 0) {
      timer = setTimeout(() => {
        if (settled) return;
        settled = true;
        if (child && child.pid) {
          if (process.platform === 'win32') {
            execFile('taskkill', ['/pid', String(child.pid), '/T', '/F'], { windowsHide: true }, () => {});
          } else {
            try { child.kill(); } catch (_) {}
          }
        }
        reject(new Error(`Backend command '${subcommand}' timed out after ${customTimeout}ms`));
      }, customTimeout);
    }
  });

  if (callback) {
    promise.then(out => callback(null, out, '')).catch(err => callback(err, '', err.message));
    return;
  }
  return promise;
}

let mainWindow = null;
let assistantWindow = null;
let livetalkWindow = null;

// Single Instance Lock: Prevents spawning duplicate processes, focuses existing in 0ms!
const gotTheLock = app.requestSingleInstanceLock();

// GPU & Zero-Copy Compositor Switches for ultra-low CPU/GPU usage (< 0.2% idle)
app.commandLine.appendSwitch('enable-gpu-rasterization');
app.commandLine.appendSwitch('enable-zero-copy');
app.commandLine.appendSwitch('ignore-gpu-blocklist');
app.commandLine.appendSwitch('disable-breakpad');
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');

function readMainConfigSync() {
  try {
    if (fs.existsSync(CONFIG_PATH)) {
      return JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf-8') || '{}') || {};
    }
  } catch (_) {}
  return {};
}

function writeFileAtomicSync(targetPath, content) {
  const dir = path.dirname(targetPath);
  if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
  const tmpPath = `${targetPath}.${process.pid}.tmp`;
  fs.writeFileSync(tmpPath, content, 'utf-8');
  fs.renameSync(tmpPath, targetPath);
}

function updateConfigAtomic(patch) {
  const existing = readMainConfigSync();
  const merged = { ...existing, ...(patch || {}) };
  writeFileAtomicSync(CONFIG_PATH, JSON.stringify(merged, null, 2));
  return merged;
}

function saveAssistantBoundsSync() {
  if (assistantWindow && !assistantWindow.isDestroyed()) {
    try {
      const b = assistantWindow.getBounds();
      updateConfigAtomic({ assistantBounds: b });
    } catch (_) {}
  }
}

function saveLiveTalkBoundsSync() {
  if (livetalkWindow && !livetalkWindow.isDestroyed()) {
    try {
      const b = livetalkWindow.getBounds();
      updateConfigAtomic({ livetalkBounds: b });
    } catch (_) {}
  }
}

let pendingAutostartPromise = null;
let appUpdater = null;
let installingUpdateOnExit = false;

const DEFAULT_APP_CONFIG = {
  push_to_talk_hotkey: 'windows+alt',
  toggle_hotkey: 'windows+alt+h',
  paste_last_hotkey: 'alt+v',
  hotkey: 'windows+alt+h',
  dictation_mode: 'both',
  enable_ai_hotkey: true,
  ai_ptt_hotkey: 'windows+ctrl',
  ai_toggle_hotkey: 'windows+ctrl+h',
  ai_hotkey: 'windows+ctrl',
  ai_hotkey_mode: 'both',
  enable_sound: true,
  enable_context_cascade: true,
  user_name: '',
  auto_paste: true,
  mic_device: '',
  dictation_hindi_mode: 'hinglish',
  enable_ai_polish: true,
  ai_model: 'MODEL_PLACEHOLDER_M198',
  ai_preset_mode: 'flow',
  ai_assistant_model: 'MODEL_PLACEHOLDER_M198',
  ai_assistant_thinking_level: 'high',
  ai_assistant_mode: 'general',
  enable_deep_context: true,
  tts_service: 'auto',
  tts_voice: 'en-IN-NeerjaNeural',
  tts_enabled: true,
  tts_rate: '+0%',
  tts_auto_speak_voice: true,
  theme: 'auto',
  dashboard_text_scale: 'standard',
  screen_capture_resolution: '720p',
  screen_native_resolution: false,
  enable_system_commands: true,
  ai_execution_mode: 'unrestricted',
  command_timeout_seconds: 0,
  enable_screen_vision: true,
  start_on_login: true,
  keep_dashboard_in_memory: true,
  auto_mute_media_on_dictate: true,
  stop_trailing_ms: 250,
  audio_retention_days: 0,
  dictation_retention_days: 0,
  dictation_max_count: 0,
  conversation_retention_days: 180,
  conversation_max_count: 1000,
  update_channel: 'stable',
  auto_check_updates: true,
  update_check_interval_hours: 24,
  auto_download_updates: false,
  auto_install_on_quit: false,
  update_notifications: true,
  skipped_update_version: '',
  assistant_font_size: 13,
  assistant_bg_opacity: 92,
  assistant_window_opacity: 100,
  assistant_blur: 24,
  assistant_corner_radius: 14,
  assistant_accent: 'amber',
  assistant_always_on_top: true,
  assistant_hide_from_capture: false,
  assistant_density: 'comfortable',
  assistant_auto_grow: true,
  pill_visibility: 'active_only',
  pill_layout: 'vertical',
  pill_scale: 1.0,
  pill_text_size: 11,
  pill_show_text: false,
  pill_opacity: 95,
  pill_blur: 35,
  pill_sensitivity: 1.2,
  pill_accent: 'gold',
  pill_position: 'right',
  pill_hide_from_capture: false,
  pill_show_transcript: true,
  pill_transcript_size: 12,
  pill_transcript_opacity: 58,
  pill_transcript_max_width: 320,
  pill_auto_orient: true,
  pill_custom_x: -1,
  pill_custom_y: -1,
  undo_paste_hotkey: 'alt+z',
  smart_cursor_formatting: true,
  enable_offline_fallback: true,
  enable_app_profiles: true,
  app_profile_rules: [
    { id: 'coding', name: 'Code & Terminal', match: 'code.exe,cursor.exe,antigravity.exe,windowsterminal.exe,wt.exe,powershell.exe,pwsh.exe,cmd.exe', ai_preset_mode: 'flow', ai_polish: 'inherit', enabled: true },
    { id: 'writing', name: 'Docs & Email', match: 'outlook.exe,olk.exe,winword.exe,thunderbird.exe,gmail,notion', ai_preset_mode: 'flow', ai_polish: 'inherit', enabled: true },
    { id: 'chat', name: 'Chat & Messaging', match: 'slack.exe,teams.exe,ms-teams.exe,discord.exe,whatsapp.exe,telegram.exe', ai_preset_mode: 'flow', ai_polish: 'inherit', enabled: true }
  ],
  paste_insertion_mode: 'auto',
  enable_voice_commands: true,
  mic_noise_floor: 0.0065,
  enable_secret_redaction: true,
  encrypt_text_history: true,
  onboarding_completed: false,
  enable_livetalk_hotkey: true,
  livetalk_hotkey: 'windows+alt+l',
  livetalk_voice: 'Fola',
  livetalk_playback_speed: 1.0,
  livetalk_permission_preset: 'turbo',
  livetalk_model: '',
  livetalk_always_on_top: true,
  stt_provider: 'antigravity',
  byok_stt_model: 'gemini-transcribe-live-1',
  byok_stt_smart_mode: true,
  byok_tts_model: 'gemini-4-live',
  byok_tts_voice: 'Kore',
  byok_prompt_dismissed: false,
  assistant_pinned_prompts: [
    'Look at my screen and explain what is shown.',
    'Inspect the active directory files and summarize the project status.',
    'Explain and improve the text currently on my clipboard.'
  ]
};

function sendToAllWindows(channel, payload) {
  for (const win of [mainWindow, assistantWindow, livetalkWindow]) {
    if (win && !win.isDestroyed()) {
      try { win.webContents.send(channel, payload); } catch (_) {}
    }
  }
}

function focusMainWindowAndOpenUpdates(payload) {
  const wasCreated = Boolean(mainWindow && !mainWindow.isDestroyed());
  showMainWindow();
  if (mainWindow && !mainWindow.isDestroyed()) {
    const dispatch = () => {
      try {
        if (mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.webContents.send('open-update-view', payload || (appUpdater ? appUpdater.getState() : null));
        }
      } catch (_) {}
    };
    if (wasCreated && !mainWindow.webContents.isLoading()) {
      dispatch();
    } else {
      mainWindow.webContents.once('did-finish-load', dispatch);
    }
  }
}

function shouldKeepDashboardInMemory() {
  const cfg = readMainConfigSync();
  return cfg.keep_dashboard_in_memory !== false;
}

let hiddenPrewarmTimer = null;

function showMainWindow() {
  if (hiddenPrewarmTimer) {
    clearTimeout(hiddenPrewarmTimer);
    hiddenPrewarmTimer = null;
  }
  if (!app.isReady()) {
    app.whenReady().then(() => showMainWindow());
    return;
  }
  try {
    if (mainWindow && !mainWindow.isDestroyed()) {
      try { mainWindow.webContents.setBackgroundThrottling(false); } catch (_) {}
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.focus();
      return;
    }
    createWindow(true);
  } catch (_) {}
}

if (!gotTheLock) {
  app.quit();
} else {
  app.on('second-instance', (event, argv) => {
    if (Array.isArray(argv) && argv.includes('--summon-assistant')) {
      showAssistantWindow(false);
      if (assistantWindow && !assistantWindow.isDestroyed()) {
        const dispatchFocus = () => {
          try {
            if (assistantWindow && !assistantWindow.isDestroyed()) {
              assistantWindow.webContents.send('assistant-focus-prompt');
            }
          } catch (_) {}
        };
        if (assistantWindow.webContents.isLoading()) {
          assistantWindow.webContents.once('did-finish-load', dispatchFocus);
        } else {
          dispatchFocus();
        }
      }
      return;
    }
    // Only surface Dashboard when second-instance wasn't invoked purely as --hidden
    if (Array.isArray(argv) && argv.includes('--hidden')) return;
    showMainWindow();
  });

  // Keep background daemon, tray bridge, and hotkey engine alive even if all UI windows are destroyed in Low-RAM mode
  app.on('window-all-closed', (e) => {
    if (!isAppQuitting) {
      e.preventDefault();
    }
  });

  app.on('before-quit', (e) => {
    isAppQuitting = true;
    saveAssistantBoundsSync();
    saveLiveTalkBoundsSync();
    stopDirectLiveTalkWs();
    stopDaemonLiveTalkStream();
    if (daemonSupervisorInterval) {
      clearInterval(daemonSupervisorInterval);
      daemonSupervisorInterval = null;
    }
    if (daemonVoiceStreamRetryTimer) {
      clearTimeout(daemonVoiceStreamRetryTimer);
      daemonVoiceStreamRetryTimer = null;
    }
    if (daemonVoiceStreamReq) {
      try { daemonVoiceStreamReq.destroy(); } catch (_) {}
      daemonVoiceStreamReq = null;
    }
    if (appUpdater) {
      if (!installingUpdateOnExit) {
        try { appUpdater.maybeInstallOnQuit(); } catch (_) {}
      }
      try { appUpdater.dispose(); } catch (_) {}
    }
    if (shutdownDispatched) return;
    e.preventDefault();
    shutdownDispatched = true;

    let done = false;
    const finishQuit = () => {
      if (done) return;
      done = true;
      try {
        if (livetalkWindow && !livetalkWindow.isDestroyed()) livetalkWindow.destroy();
        if (assistantWindow && !assistantWindow.isDestroyed()) assistantWindow.destroy();
        if (mainWindow && !mainWindow.isDestroyed()) mainWindow.destroy();
      } catch (_) {}
      app.exit(0);
    };

    const fallbackTimer = setTimeout(finishQuit, 800);
    try {
      const postReq = http.request({
        hostname: '127.0.0.1',
        port: 48198,
        path: '/shutdown',
        method: 'POST',
        headers: daemonRequestHeaders({ 'Content-Type': 'application/json' }),
        timeout: 700
      }, (res) => {
        res.resume();
        clearTimeout(fallbackTimer);
        finishQuit();
      });
      postReq.on('error', () => {
        if (process.platform === 'win32') {
          let targetPid = spawnedDaemonPid ? String(spawnedDaemonPid) : '';
          if (!targetPid) {
            try {
              if (fs.existsSync(DAEMON_PID_PATH)) {
                const rawPid = fs.readFileSync(DAEMON_PID_PATH, 'utf8').trim();
                if (/^\d+$/.test(rawPid)) targetPid = rawPid;
              }
            } catch (_) {}
          }
          const doneKill = () => {
            clearTimeout(fallbackTimer);
            finishQuit();
          };
          if (targetPid) {
            execFile('taskkill', ['/PID', targetPid, '/T', '/F'], { windowsHide: true }, doneKill);
          } else {
            execFile('powershell', [
              '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command',
              "Get-CimInstance Win32_Process -Filter \"Name='AntigravityFlowDaemon.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -notlike '*--mcp-desktop*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
            ], { windowsHide: true, timeout: 1500 }, doneKill);
          }
        } else {
          clearTimeout(fallbackTimer);
          finishQuit();
        }
      });
      postReq.on('timeout', () => {
        postReq.destroy();
      });
      postReq.write(JSON.stringify({ source: 'electron' }));
      postReq.end();
    } catch (_) {
      clearTimeout(fallbackTimer);
      finishQuit();
    }
  });

  app.whenReady().then(async () => {
    // Tells Windows Shell to use our black and gold emblem for the taskbar icon
    app.setAppUserModelId('com.antigravityflow.app');
    if (!ALLOW_DEVTOOLS) {
      try { Menu.setApplicationMenu(null); } catch (_) {}
    }

    // Prepare authenticated local control bridge token before spawning daemon or opening bridge port
    await initBridgeTokenOnStartup();

    // Recover audio hardware & reset stale hotkey/TLS state cleanly across Sleep/Hibernate
    try {
      powerMonitor.on('suspend', () => {
        callDaemonControl('/system/suspend', {}, 1200).catch(() => {});
      });
      powerMonitor.on('resume', () => {
        ensureDaemonRunning();
        callDaemonControl('/system/resume', {}, 2500).catch(() => {});
      });
    } catch (_) {}

    // Continuous background daemon supervisor
    ensureDaemonRunning();
    daemonSupervisorInterval = setInterval(ensureDaemonRunning, 10000);

    // Sync single unified Windows Task Scheduler + Startup registry entry without overriding Task Manager disable state
    const bootCfg = readMainConfigSync();
    let autostartSetting = true;
    if (bootCfg.start_on_login !== undefined) autostartSetting = Boolean(bootCfg.start_on_login);
    pendingAutostartPromise = setSystemAutostart(autostartSetting, { respectTaskManager: true }).catch(() => {});

    const isHiddenBoot = process.argv.includes('--hidden');
    const wantsSummonAssistant = process.argv.includes('--summon-assistant');
    const keepInMemory = bootCfg.keep_dashboard_in_memory !== false;

    startAssistantBridgeServer();
    startDaemonVoiceStream();

    if (wantsSummonAssistant) {
      showAssistantWindow(false);
      if (assistantWindow && !assistantWindow.isDestroyed()) {
        assistantWindow.webContents.once('did-finish-load', () => {
          try {
            if (assistantWindow && !assistantWindow.isDestroyed()) {
              assistantWindow.webContents.send('assistant-focus-prompt');
            }
          } catch (_) {}
        });
      }
    } else if (!isHiddenBoot) {
      createWindow(true);
      createAssistantWindow();
    } else if (keepInMemory) {
      // Hidden background pre-warm: wait for daemon readiness first so login startup avoids Chromium contention.
      hiddenPrewarmTimer = setTimeout(async () => {
        hiddenPrewarmTimer = null;
        if (isAppQuitting) return;
        await waitForDaemonReady(4000).catch(() => {});
        if (isAppQuitting) return;
        if (!mainWindow || mainWindow.isDestroyed()) {
          createWindow(false);
        }
        if (!assistantWindow || assistantWindow.isDestroyed()) {
          createAssistantWindow();
        }
      }, 1500);
    }

    // Production Auto-Updater & Desktop Notification Engine
    try {
      const pkgMeta = require('./package.json');
      appUpdater = createUpdater({
        app,
        Notification,
        shell,
        iconPath: path.join(__dirname, 'icon.ico'),
        pkgMeta,
        readConfig: readMainConfigSync,
        updateConfig: updateConfigAtomic,
        onOpenUpdateUi: (updState) => focusMainWindowAndOpenUpdates(updState),
        onShutdownForInstall: () => {
          installingUpdateOnExit = true;
          isAppQuitting = true;
          app.quit();
        },
      });
      appUpdater.subscribe((updState) => {
        sendToAllWindows('update-status', updState);
      });
      appUpdater.configureScheduler(bootCfg, { runStartupCheck: true });
    } catch (updErr) {
      console.error('[Updater] Initialization error:', updErr.message);
    }

    try {
      const { session } = require('electron');
      const isLiveTalkSender = (wc) => {
        try {
          if (!wc || !livetalkWindow || livetalkWindow.isDestroyed() || wc !== livetalkWindow.webContents) {
            return false;
          }
          const url = String(wc.getURL() || '');
          return url.startsWith('file://') && /\/livetalk\.html(?:[?#]|$)/i.test(url);
        } catch (_) {
          return false;
        }
      };
      const isCameraProbeSender = (wc) => {
        try {
          if (!wc || !activeCameraProbeWc || wc !== activeCameraProbeWc) return false;
          const url = String(wc.getURL() || '');
          return url.startsWith('file://') && /\/camera_probe\.html(?:[?#]|$)/i.test(url);
        } catch (_) {
          return false;
        }
      };
      const isLocalAppSender = (wc) => {
        try {
          if (!wc) return false;
          const known = [
            mainWindow && !mainWindow.isDestroyed() ? mainWindow.webContents : null,
            assistantWindow && !assistantWindow.isDestroyed() ? assistantWindow.webContents : null,
            livetalkWindow && !livetalkWindow.isDestroyed() ? livetalkWindow.webContents : null,
            artifactPreviewWindow && !artifactPreviewWindow.isDestroyed() ? artifactPreviewWindow.webContents : null,
          ];
          if (!known.includes(wc)) return false;
          const url = String(wc.getURL() || '');
          return url.startsWith('file://') && /\/(?:index|assistant|livetalk|artifact-preview)\.html(?:[?#]|$)/i.test(url);
        } catch (_) {
          return false;
        }
      };
      session.defaultSession.setPermissionRequestHandler((webContents, permission, callback) => {
        if (permission === 'clipboard-sanitized-write' && isLocalAppSender(webContents)) {
          return callback(true);
        }
        if ((permission === 'media' || permission === 'audioCapture') && isLiveTalkSender(webContents)) {
          return callback(true);
        }
        if (permission === 'media' && isCameraProbeSender(webContents)) {
          return callback(true);
        }
        callback(false);
      });
    } catch (_) {}

    app.on('activate', () => {
      showMainWindow();
    });
  });
}

let artifactPreviewWindow = null;

const PREVIEWABLE_TEXT_EXTS = new Set([
  'txt', 'md', 'markdown', 'mdx', 'json', 'jsonl', 'csv', 'tsv', 'log',
  'py', 'js', 'mjs', 'cjs', 'ts', 'tsx', 'jsx', 'ps1', 'psm1', 'bat', 'cmd',
  'sh', 'bash', 'zsh', 'yaml', 'yml', 'toml', 'ini', 'cfg', 'conf', 'xml',
  'html', 'htm', 'css', 'scss', 'sql', 'c', 'cc', 'cpp', 'h', 'hpp', 'rs',
  'go', 'java', 'kt', 'rb', 'php', 'env', 'gitignore', 'diff', 'patch', 'svg'
]);
const PREVIEWABLE_IMAGE_EXTS = new Set(['png', 'jpg', 'jpeg', 'webp', 'gif', 'bmp']);
const BLOCKED_EXTERNAL_EXEC_EXTS = new Set([
  'exe', 'msi', 'com', 'scr', 'bat', 'cmd', 'vbs', 'vbe', 'ps1', 'psm1',
  'wsf', 'wsh', 'hta', 'reg', 'lnk', 'url', 'jse', 'jar', 'msc', 'chm',
  'pif', 'py', 'js', 'scf', 'application', 'gadget'
]);

function resolveArtifactFilePath(rawTarget) {
  let s = String(rawTarget || '').trim();
  if (!s) return '';
  if (/^file:\/\//i.test(s)) {
    try {
      s = fileURLToPath(s.split('#')[0].split('?')[0]);
    } catch (_) {
      return '';
    }
  }
  s = s.replace(/^["']|["']$/g, '').trim();
  if (!s) return '';
  const resolved = path.resolve(s);
  try {
    if (fs.existsSync(resolved) && fs.statSync(resolved).isFile()) {
      return resolved;
    }
  } catch (_) {}
  return '';
}

function attachStandardContextMenu(win) {
  if (!win || win.isDestroyed()) return;
  win.webContents.on('context-menu', (_event, params) => {
    try {
      const template = [];
      if (params.isEditable) {
        if (params.editFlags && params.editFlags.canCut) template.push({ label: 'Cut', role: 'cut' });
        if (!params.editFlags || params.editFlags.canCopy) template.push({ label: 'Copy', role: 'copy' });
        if (params.editFlags && params.editFlags.canPaste) template.push({ label: 'Paste', role: 'paste' });
        template.push({ type: 'separator' });
        template.push({ label: 'Select All', role: 'selectAll' });
      } else if (String(params.selectionText || '').trim()) {
        template.push({ label: 'Copy', role: 'copy' });
        template.push({ label: 'Select All', role: 'selectAll' });
      }
      if (template.length > 0 && win && !win.isDestroyed()) {
        Menu.buildFromTemplate(template).popup({ window: win });
      }
    } catch (_) {}
  });
}

function hardenAppWindowWebContents(win, expectedBasename) {
  if (!win || win.isDestroyed()) return;
  const expectedUrl = pathToFileURL(path.join(__dirname, expectedBasename)).href.toLowerCase();

  win.webContents.on('will-navigate', (event, url) => {
    const cleanUrl = String(url || '').split('#')[0].split('?')[0].toLowerCase();
    if (cleanUrl && cleanUrl === expectedUrl) return;
    event.preventDefault();
    if (url && (url.startsWith('https://') || url.startsWith('http://'))) {
      shell.openExternal(url).catch(() => {});
    } else if (url && url.startsWith('file://')) {
      openArtifactPreviewWindow(url).catch(() => {});
    }
  });

  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url && (url.startsWith('https://') || url.startsWith('http://'))) {
      shell.openExternal(url).catch(() => {});
    } else if (url && url.startsWith('file://')) {
      openArtifactPreviewWindow(url).catch(() => {});
    }
    return { action: 'deny' };
  });

  win.webContents.on('before-input-event', (event, input) => {
    const k = String((input && input.key) || '').toLowerCase();
    const isDevShortcut =
      k === 'f12' ||
      (input && input.control && input.shift && (k === 'i' || k === 'j' || k === 'c'));
    if (isDevShortcut) {
      if (ALLOW_DEVTOOLS) {
        win.webContents.toggleDevTools();
      }
      event.preventDefault();
      return;
    }
    if (!ALLOW_DEVTOOLS && input && ((input.control && k === 'r') || k === 'f5')) {
      event.preventDefault();
    }
  });

  if (!ALLOW_DEVTOOLS) {
    win.webContents.on('devtools-opened', () => {
      try { win.webContents.closeDevTools(); } catch (_) {}
    });
  }

  attachStandardContextMenu(win);
}

async function openArtifactPreviewWindow(rawTarget) {
  const filePath = resolveArtifactFilePath(rawTarget);
  if (!filePath) {
    return { success: false, error: 'File not found on disk' };
  }
  let stat;
  try {
    stat = fs.statSync(filePath);
  } catch (e) {
    return { success: false, error: e.message };
  }
  const fileName = path.basename(filePath);
  const ext = path.extname(filePath).replace(/^\./, '').toLowerCase();
  const isScript = BLOCKED_EXTERNAL_EXEC_EXTS.has(ext);

  let payload = null;
  if (PREVIEWABLE_IMAGE_EXTS.has(ext) && stat.size <= 15 * 1024 * 1024) {
    const img = nativeImage.createFromPath(filePath);
    if (!img || img.isEmpty()) {
      return { success: false, error: 'Unable to decode image artifact' };
    }
    const sz = img.getSize();
    payload = {
      kind: 'image',
      filePath,
      fileName,
      ext,
      sizeBytes: stat.size,
      width: sz.width,
      height: sz.height,
      dataUrl: img.toDataURL(),
      isScript: false,
    };
  } else if (PREVIEWABLE_TEXT_EXTS.has(ext) && stat.size <= 2 * 1024 * 1024) {
    const rawText = fs.readFileSync(filePath, 'utf-8');
    payload = {
      kind: 'text',
      filePath,
      fileName,
      ext,
      sizeBytes: stat.size,
      content: rawText,
      isScript,
    };
  } else if (!ext && stat.size <= 512 * 1024) {
    const buf = fs.readFileSync(filePath);
    if (!buf.includes(0)) {
      payload = {
        kind: 'text',
        filePath,
        fileName,
        ext: 'txt',
        sizeBytes: stat.size,
        content: buf.toString('utf-8'),
        isScript: false,
      };
    }
  }

  if (!payload) {
    if (isScript) {
      shell.showItemInFolder(filePath);
      return { success: true, revealed: filePath };
    }
    const err = await shell.openPath(filePath);
    return { success: !err, openedExternal: !err, error: err || null };
  }

  const iconPath = path.join(__dirname, 'icon.ico');
  if (!artifactPreviewWindow || artifactPreviewWindow.isDestroyed()) {
    artifactPreviewWindow = new BrowserWindow({
      title: `${fileName} — AntigravityFlow`,
      width: 820,
      height: 600,
      minWidth: 480,
      minHeight: 340,
      show: false,
      focusable: false,
      frame: true,
      autoHideMenuBar: true,
      backgroundColor: '#0d0e12',
      icon: iconPath,
      webPreferences: {
        preload: path.join(__dirname, 'preload.js'),
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
        devTools: ALLOW_DEVTOOLS,
        spellcheck: false,
      },
    });
    hardenAppWindowWebContents(artifactPreviewWindow, 'artifact-preview.html');
    artifactPreviewWindow.on('closed', () => {
      artifactPreviewWindow = null;
    });
    await artifactPreviewWindow.loadFile(path.join(__dirname, 'artifact-preview.html'));
  }

  if (artifactPreviewWindow && !artifactPreviewWindow.isDestroyed()) {
    artifactPreviewWindow.setTitle(`${fileName} — AntigravityFlow`);
    artifactPreviewWindow.webContents.send('artifact-data', payload);
    if (typeof artifactPreviewWindow.showInactive === 'function') {
      artifactPreviewWindow.showInactive();
    } else {
      artifactPreviewWindow.show();
    }
  }
  return { success: true, filePath };
}

function createWindow(showOnReady = !process.argv.includes('--hidden')) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (showOnReady) showMainWindow();
    return mainWindow;
  }

  const iconPath = path.join(__dirname, 'icon.ico');

  mainWindow = new BrowserWindow({
    width: 1040,
    height: 720,
    minWidth: 860,
    minHeight: 580,
    show: false, // Instant visual readiness via ready-to-show
    frame: false,
    titleBarStyle: 'hidden',
    backgroundColor: '#0d0e12',
    icon: iconPath,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      devTools: ALLOW_DEVTOOLS,
      backgroundThrottling: !showOnReady,
      spellcheck: false
    }
  });

  mainWindow.loadFile('index.html');
  hardenAppWindowWebContents(mainWindow, 'index.html');

  // Log renderer console warnings and errors
  mainWindow.webContents.on('console-message', (event, level, message, line, sourceId) => {
    if (level >= 2) {
      console.error(`[Main Renderer Error] ${message} (${sourceId}:${line})`);
    }
  });

  mainWindow.on('show', () => {
    try { if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.setBackgroundThrottling(false); } catch (_) {}
  });
  mainWindow.on('hide', () => {
    try { if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.setBackgroundThrottling(true); } catch (_) {}
  });

  mainWindow.on('close', (e) => {
    if (!isAppQuitting && mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible()) {
      stopActiveDictationOnWindowClose('dashboard_closed');
    }
    if (isAppQuitting) return;
    if (shouldKeepDashboardInMemory()) {
      e.preventDefault();
      mainWindow.hide();
    }
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
  });

  mainWindow.once('ready-to-show', () => {
    if (mainWindow && !mainWindow.isDestroyed() && showOnReady) {
      mainWindow.show();
      mainWindow.focus();
    }
    if (mainWindow && !mainWindow.isDestroyed() && appUpdater) {
      try { mainWindow.webContents.send('update-status', appUpdater.getState()); } catch (_) {}
    }
  });

  return mainWindow;
}

let isDaemonRecording = false;
let activeRecordingSessionType = 'idle';
let daemonVoiceStreamReq = null;
let daemonVoiceStreamRetryTimer = null;
let daemonLiveTalkStreamReq = null;
let daemonLiveTalkStreamRetryTimer = null;

function stopDaemonLiveTalkStream() {
  if (daemonLiveTalkStreamRetryTimer) {
    clearTimeout(daemonLiveTalkStreamRetryTimer);
    daemonLiveTalkStreamRetryTimer = null;
  }
  if (daemonLiveTalkStreamReq) {
    try { daemonLiveTalkStreamReq.destroy(); } catch (_) {}
    daemonLiveTalkStreamReq = null;
  }
}

function startDaemonLiveTalkStream(_retriedAuth = false) {
  if (isAppQuitting) return;
  if (!livetalkWindow || livetalkWindow.isDestroyed()) return;
  stopDaemonLiveTalkStream();

  const scheduleReconnect = (delayMs = 1200, nextRetriedAuth = false) => {
    if (isAppQuitting || !livetalkWindow || livetalkWindow.isDestroyed() || !livetalkWindow.isVisible()) return;
    if (daemonLiveTalkStreamRetryTimer) clearTimeout(daemonLiveTalkStreamRetryTimer);
    daemonLiveTalkStreamRetryTimer = setTimeout(() => {
      daemonLiveTalkStreamRetryTimer = null;
      startDaemonLiveTalkStream(nextRetriedAuth);
    }, delayMs);
  };

  let req;
  try {
    req = http.request({
      hostname: '127.0.0.1',
      port: 48198,
      path: '/livetalk/events',
      method: 'GET',
      headers: daemonRequestHeaders()
    }, (res) => {
      if ((res.statusCode === 401 || res.statusCode === 403) && !_retriedAuth) {
        res.resume();
        getBridgeToken(true);
        scheduleReconnect(350, true);
        return;
      }
      if (res.statusCode !== 200) {
        res.resume();
        scheduleReconnect(1500, false);
        return;
      }
      let buf = '';
      res.setEncoding('utf-8');
      res.on('data', (chunk) => {
        buf += chunk;
        let nlIdx = buf.indexOf('\n');
        while (nlIdx !== -1) {
          const line = buf.slice(0, nlIdx).trim();
          buf = buf.slice(nlIdx + 1);
          if (line) {
            try {
              const evt = JSON.parse(line);
              if (livetalkWindow && !livetalkWindow.isDestroyed()) {
                if (evt.type === 'voice_audio' && evt.pcm_b64) {
                  livetalkWindow.webContents.send('livetalk-audio', new Uint8Array(Buffer.from(evt.pcm_b64, 'base64')));
                } else {
                  livetalkWindow.webContents.send('livetalk-event', evt);
                }
              }
              if (mainWindow && !mainWindow.isDestroyed() && (evt.type === 'status' || evt.type === 'caption')) {
                mainWindow.webContents.send('livetalk-event', evt);
              }
            } catch (_) {}
          }
          nlIdx = buf.indexOf('\n');
        }
      });
      res.on('end', () => {
        if (daemonLiveTalkStreamReq === req) daemonLiveTalkStreamReq = null;
        scheduleReconnect(1200, false);
      });
      res.on('close', () => {
        if (daemonLiveTalkStreamReq === req) daemonLiveTalkStreamReq = null;
        scheduleReconnect(1200, false);
      });
      res.on('error', () => {
        if (daemonLiveTalkStreamReq === req) daemonLiveTalkStreamReq = null;
        scheduleReconnect(1500, false);
      });
    });
  } catch (_) {
    scheduleReconnect(1500, false);
    return;
  }
  daemonLiveTalkStreamReq = req;
  req.on('error', () => {
    if (daemonLiveTalkStreamReq === req) daemonLiveTalkStreamReq = null;
    scheduleReconnect(1500, false);
  });
  req.end();
}

function applyAssistantWindowAppearance(cfgInput) {
  if (!assistantWindow || assistantWindow.isDestroyed()) return;
  const cfg = cfgInput && typeof cfgInput === 'object' ? cfgInput : readMainConfigSync();
  const rawOpacity = Number(cfg.assistant_window_opacity);
  const clampedOpacity = Number.isFinite(rawOpacity)
    ? Math.max(0.35, Math.min(1.0, rawOpacity / 100))
    : 1.0;
  try { assistantWindow.setOpacity(clampedOpacity); } catch (_) {}

  const alwaysOnTop = cfg.assistant_always_on_top !== false;
  try {
    assistantWindow.setAlwaysOnTop(alwaysOnTop, alwaysOnTop ? 'screen-saver' : 'normal');
  } catch (_) {
    try { assistantWindow.setAlwaysOnTop(alwaysOnTop); } catch (_) {}
  }

  const hideFromCapture = Boolean(cfg.assistant_hide_from_capture);
  try { assistantWindow.setContentProtection(hideFromCapture); } catch (_) {}
}

function stopActiveDictationOnWindowClose(reason = 'window_closed') {
  if (!isDaemonRecording) return;
  const sessionType = activeRecordingSessionType && activeRecordingSessionType !== 'idle'
    ? activeRecordingSessionType
    : 'ai';
  isDaemonRecording = false;
  activeRecordingSessionType = 'idle';
  sendToAllWindows('assistant-voice-level', {
    type: 'voice',
    recording: false,
    session_type: 'idle',
    level: 0,
    bands: [0, 0, 0, 0, 0, 0, 0]
  });
  sendToAllWindows('assistant-voice-state', 'idle');
  callDaemonControl('/dictation/trigger', {
    action: 'cancel',
    session_type: sessionType,
    reason
  }, 1500).catch(() => {});
}

function startDaemonVoiceStream(_retriedAuth = false) {
  if (isAppQuitting) return;
  if (daemonVoiceStreamRetryTimer) {
    clearTimeout(daemonVoiceStreamRetryTimer);
    daemonVoiceStreamRetryTimer = null;
  }
  if (daemonVoiceStreamReq) {
    try { daemonVoiceStreamReq.destroy(); } catch (_) {}
    daemonVoiceStreamReq = null;
  }

  const scheduleReconnect = (delayMs = 1500, nextRetriedAuth = false) => {
    if (isAppQuitting) return;
    if (daemonVoiceStreamRetryTimer) clearTimeout(daemonVoiceStreamRetryTimer);
    daemonVoiceStreamRetryTimer = setTimeout(() => {
      daemonVoiceStreamRetryTimer = null;
      startDaemonVoiceStream(nextRetriedAuth);
    }, delayMs);
  };

  let req;
  try {
    req = http.request({
      hostname: '127.0.0.1',
      port: 48198,
      path: '/assistant/voice-stream',
      method: 'GET',
      headers: daemonRequestHeaders()
    }, (res) => {
      if ((res.statusCode === 401 || res.statusCode === 403) && !_retriedAuth) {
        res.resume();
        getBridgeToken(true);
        scheduleReconnect(400, true);
        return;
      }
      if (res.statusCode !== 200) {
        res.resume();
        scheduleReconnect(2000, false);
        return;
      }
      let buf = '';
      res.setEncoding('utf-8');
      res.on('data', (chunk) => {
        buf += chunk;
        let nlIdx = buf.indexOf('\n');
        while (nlIdx !== -1) {
          const line = buf.slice(0, nlIdx).trim();
          buf = buf.slice(nlIdx + 1);
          if (line) {
            try {
              const evt = JSON.parse(line);
              if (typeof evt.recording === 'boolean') {
                isDaemonRecording = evt.recording;
                activeRecordingSessionType = evt.session_type || (evt.recording ? 'dictate' : 'idle');
              }
              if (evt.type === 'voice') {
                sendToAllWindows('assistant-voice-level', evt);
              } else if (evt.type === 'history_updated') {
                sendToAllWindows('history-updated', evt);
              } else if (evt.type === 'conversations_updated') {
                sendToAllWindows('conversations-updated', evt);
              }
            } catch (_) {}
          }
          nlIdx = buf.indexOf('\n');
        }
      });
      res.on('end', () => {
        if (daemonVoiceStreamReq === req) daemonVoiceStreamReq = null;
        scheduleReconnect(1200, false);
      });
      res.on('close', () => {
        if (daemonVoiceStreamReq === req) daemonVoiceStreamReq = null;
        scheduleReconnect(1200, false);
      });
      res.on('error', () => {
        if (daemonVoiceStreamReq === req) daemonVoiceStreamReq = null;
        scheduleReconnect(1500, false);
      });
    });
  } catch (_) {
    scheduleReconnect(2000, false);
    return;
  }

  daemonVoiceStreamReq = req;
  req.on('error', () => {
    if (daemonVoiceStreamReq === req) daemonVoiceStreamReq = null;
    scheduleReconnect(1500, false);
  });
  req.end();
}

function createAssistantWindow() {
  const iconPath = path.join(__dirname, 'icon.ico');

  let savedBounds = null;
  let savedCfg = {};
  if (fs.existsSync(CONFIG_PATH)) {
    try {
      const cfg = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf-8') || '{}');
      if (cfg && typeof cfg === 'object') {
        savedCfg = cfg;
        if (cfg.assistantBounds) {
          savedBounds = cfg.assistantBounds;
        }
      }
    } catch (_) {}
  }

  const winWidth = (savedBounds && savedBounds.width) ? Math.min(Math.max(savedBounds.width, 260), 1120) : 460;
  const winHeight = (savedBounds && savedBounds.height) ? Math.min(Math.max(savedBounds.height, 260), 960) : 560;

  const winOptions = {
    title: 'AntigravityFlow AI',
    width: winWidth,
    height: winHeight,
    minWidth: 260,
    minHeight: 260,
    maxWidth: 1120,
    maxHeight: 960,
    show: false,
    focusable: false,
    frame: false,
    transparent: true,
    alwaysOnTop: savedCfg.assistant_always_on_top !== false,
    skipTaskbar: false,
    resizable: true,
    hasShadow: false, // Windows native DWM shadow causes heavy composition lag on transparent windows; CSS handles the sleek shadow!
    backgroundColor: '#00000000',
    icon: iconPath,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      devTools: ALLOW_DEVTOOLS,
      backgroundThrottling: false,
      spellcheck: false
    }
  };

  if (savedBounds && typeof savedBounds.x === 'number' && typeof savedBounds.y === 'number') {
    try {
      const displays = screen.getAllDisplays();
      const isVisibleOnAnyDisplay = displays.some(d => {
        const b = d.bounds;
        return savedBounds.x >= b.x - 50 && savedBounds.x < b.x + b.width &&
               savedBounds.y >= b.y - 50 && savedBounds.y < b.y + b.height;
      });
      if (isVisibleOnAnyDisplay) {
        winOptions.x = Math.round(savedBounds.x);
        winOptions.y = Math.round(savedBounds.y);
      }
    } catch (_) {}
  }

  assistantWindow = new BrowserWindow(winOptions);
  applyAssistantWindowAppearance(savedCfg);

  assistantWindow.loadFile('assistant.html');
  hardenAppWindowWebContents(assistantWindow, 'assistant.html');

  assistantWindow.webContents.on('console-message', (event, level, message, line, sourceId) => {
    if (level >= 2) {
      console.error(`[Assistant Renderer Error] ${message} (${sourceId}:${line})`);
    }
  });

  // Debounced saving of assistant bounds
  let saveBoundsTimer = null;
  const debouncedSaveBounds = () => {
    if (saveBoundsTimer) clearTimeout(saveBoundsTimer);
    saveBoundsTimer = setTimeout(() => {
      saveAssistantBoundsSync();
    }, 400);
  };

  assistantWindow.on('resize', debouncedSaveBounds);
  assistantWindow.on('move', debouncedSaveBounds);

  assistantWindow.on('hide', () => {
    stopActiveDictationOnWindowClose('assistant_hidden');
  });

  assistantWindow.on('close', (e) => {
    if (saveBoundsTimer) clearTimeout(saveBoundsTimer);
    saveAssistantBoundsSync();
    stopActiveDictationOnWindowClose('assistant_closed');
    if (isAppQuitting) return;
    e.preventDefault();
    assistantWindow.hide();
  });

  assistantWindow.on('closed', () => {
    if (saveBoundsTimer) clearTimeout(saveBoundsTimer);
    assistantWindow = null;
  });
}

function showAssistantWindow(focus = false) {
  if (!assistantWindow || assistantWindow.isDestroyed()) {
    createAssistantWindow();
  }
  if (focus) {
    try { assistantWindow.setFocusable(true); } catch (_) {}
    assistantWindow.show();
    assistantWindow.focus();
  } else {
    try { assistantWindow.setFocusable(false); } catch (_) {}
    assistantWindow.showInactive();
  }
}

function hideAssistantWindow() {
  stopActiveDictationOnWindowClose('assistant_hidden');
  if (assistantWindow && !assistantWindow.isDestroyed()) {
    try { assistantWindow.setFocusable(false); } catch (_) {}
    assistantWindow.hide();
  }
}

function toggleAssistantWindow() {
  if (!assistantWindow || assistantWindow.isDestroyed()) {
    createAssistantWindow();
    showAssistantWindow(false);
    return;
  }
  if (assistantWindow.isVisible()) {
    stopActiveDictationOnWindowClose('assistant_toggled_off');
    try { assistantWindow.setFocusable(false); } catch (_) {}
    assistantWindow.hide();
  } else {
    try { assistantWindow.setFocusable(false); } catch (_) {}
    assistantWindow.showInactive();
  }
}

let liveTalkWsClient = null;
let liveTalkWsUrl = '';

function stopDirectLiveTalkWs() {
  liveTalkWsUrl = '';
  if (liveTalkWsClient) {
    try { liveTalkWsClient.close(false); } catch (_) {}
    liveTalkWsClient = null;
  }
}

function sanitizeLiveTalkRelayPayload(res) {
  if (!res || typeof res !== 'object') return res;
  const copy = { ...res };
  delete copy.ls_csrf;
  delete copy.ws_url;
  delete copy.ls_port;
  delete copy.persona_instructions;
  delete copy.agent_name;
  delete copy.asr_hint_terms;
  return copy;
}

function connectDirectLiveTalkWs(relayInfo, forceReconnect = false) {
  if (!relayInfo || !relayInfo.ws_url || !relayInfo.ls_csrf) return false;
  if (!forceReconnect && liveTalkWsClient && liveTalkWsClient.socket && liveTalkWsUrl === relayInfo.ws_url) {
    return true;
  }
  stopDirectLiveTalkWs();
  const sessionGen = Number(relayInfo.session_gen || 0);
  const client = new DirectVoiceWsClient({
    onAudio: (pcmUint8) => {
      if (liveTalkWsClient !== client) return;
      if (livetalkWindow && !livetalkWindow.isDestroyed()) {
        livetalkWindow.webContents.send('livetalk-audio', pcmUint8);
      }
    },
    onEvent: (evt) => {
      if (liveTalkWsClient !== client) return;
      if (evt && evt.type === 'status') {
        callDaemonControl('/livetalk/client-state', {
          state: evt.state || '',
          cascade_id: evt.cascade_id || '',
          error: evt.error || '',
          session_gen: sessionGen,
        }, 2000).catch(() => {});
      }
      if (livetalkWindow && !livetalkWindow.isDestroyed()) {
        livetalkWindow.webContents.send('livetalk-event', evt);
      }
    },
    onClose: (wasOpen) => {
      if (liveTalkWsClient === client) {
        liveTalkWsClient = null;
        liveTalkWsUrl = '';
        if (wasOpen && livetalkWindow && !livetalkWindow.isDestroyed() && livetalkWindow.isVisible()) {
          livetalkWindow.webContents.send('livetalk-event', {
            type: 'error',
            error: 'Antigravity Live stream closed.',
          });
        }
      }
    },
  });
  liveTalkWsClient = client;
  liveTalkWsUrl = relayInfo.ws_url;
  return client.connect({
    wsUrl: relayInfo.ws_url,
    csrfToken: relayInfo.ls_csrf,
    playbackSpeed: relayInfo.playback_speed || 1.0,
    planModelInt: relayInfo.plan_model_int || 0,
    cascadeId: relayInfo.cascade_id || '',
    voice: relayInfo.voice || '',
    agentName: relayInfo.agent_name || '',
    personaInstructions: relayInfo.persona_instructions || '',
    asrTerms: Array.isArray(relayInfo.asr_hint_terms) ? relayInfo.asr_hint_terms : [],
  });
}

function createLiveTalkWindow() {
  const iconPath = path.join(__dirname, 'icon.ico');
  const savedCfg = readMainConfigSync();
  const savedBounds = (savedCfg && savedCfg.livetalkBounds) || null;
  const winWidth = (savedBounds && savedBounds.width) ? Math.min(Math.max(savedBounds.width, 420), 760) : 560;
  const winHeight = (savedBounds && savedBounds.height) ? Math.min(Math.max(savedBounds.height, 150), 680) : 330;

  const winOptions = {
    title: 'AntigravityFlow Live',
    width: winWidth,
    height: winHeight,
    minWidth: 420,
    minHeight: 150,
    maxWidth: 760,
    maxHeight: 680,
    show: false,
    focusable: false,
    frame: false,
    transparent: true,
    alwaysOnTop: savedCfg.livetalk_always_on_top !== false,
    skipTaskbar: false,
    resizable: true,
    hasShadow: false,
    backgroundColor: '#00000000',
    icon: iconPath,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      devTools: ALLOW_DEVTOOLS,
      backgroundThrottling: false,
      spellcheck: false
    }
  };

  if (savedBounds && typeof savedBounds.x === 'number' && typeof savedBounds.y === 'number') {
    try {
      const displays = screen.getAllDisplays();
      const visible = displays.some(d => {
        const b = d.bounds;
        return savedBounds.x >= b.x - 50 && savedBounds.x < b.x + b.width &&
               savedBounds.y >= b.y - 50 && savedBounds.y < b.y + b.height;
      });
      if (visible) {
        winOptions.x = Math.round(savedBounds.x);
        winOptions.y = Math.round(savedBounds.y);
      }
    } catch (_) {}
  }

  livetalkWindow = new BrowserWindow(winOptions);
  try {
    const onTop = savedCfg.livetalk_always_on_top !== false;
    livetalkWindow.setAlwaysOnTop(onTop, onTop ? 'screen-saver' : 'normal');
    livetalkWindow.setContentProtection(true);
  } catch (_) {}

  livetalkWindow.loadFile('livetalk.html');
  hardenAppWindowWebContents(livetalkWindow, 'livetalk.html');

  livetalkWindow.webContents.on('console-message', (event, level, message, line, sourceId) => {
    if (level >= 2) {
      console.error(`[LiveTalk Renderer Error] ${message} (${sourceId}:${line})`);
    }
  });

  let saveTimer = null;
  const queueSave = () => {
    if (saveTimer) clearTimeout(saveTimer);
    saveTimer = setTimeout(saveLiveTalkBoundsSync, 350);
  };
  livetalkWindow.on('resize', queueSave);
  livetalkWindow.on('move', queueSave);
  livetalkWindow.on('show', () => {
    startDaemonLiveTalkStream();
  });
  livetalkWindow.on('hide', () => {
    stopDirectLiveTalkWs();
    stopDaemonLiveTalkStream();
    try {
      if (livetalkWindow && !livetalkWindow.isDestroyed()) {
        livetalkWindow.webContents.send('livetalk-event', { type: 'window_hidden' });
      }
    } catch (_) {}
    callDaemonControl('/livetalk/stop', {}, 1500).catch(() => {});
  });
  livetalkWindow.on('close', (e) => {
    if (saveTimer) clearTimeout(saveTimer);
    saveLiveTalkBoundsSync();
    if (isAppQuitting) {
      stopDirectLiveTalkWs();
      stopDaemonLiveTalkStream();
      callDaemonControl('/livetalk/stop', {}, 800).catch(() => {});
      return;
    }
    e.preventDefault();
    hideLiveTalkWindow();
  });
  livetalkWindow.on('closed', () => {
    if (saveTimer) clearTimeout(saveTimer);
    stopDirectLiveTalkWs();
    stopDaemonLiveTalkStream();
    livetalkWindow = null;
  });
}

function showLiveTalkWindow(autoStart = false, opts = {}) {
  const wasReady = Boolean(livetalkWindow && !livetalkWindow.isDestroyed() && !livetalkWindow.webContents.isLoading());
  if (!livetalkWindow || livetalkWindow.isDestroyed()) {
    createLiveTalkWindow();
  }
  const stealFocus = Boolean(opts && opts.stealFocus);
  if (stealFocus) {
    try { livetalkWindow.setFocusable(true); } catch (_) {}
    livetalkWindow.show();
    livetalkWindow.focus();
  } else if (typeof livetalkWindow.showInactive === 'function') {
    try { livetalkWindow.setFocusable(false); } catch (_) {}
    livetalkWindow.showInactive();
  } else {
    livetalkWindow.show();
  }
  startDaemonLiveTalkStream();
  if (autoStart && livetalkWindow && !livetalkWindow.isDestroyed()) {
    const dispatchStart = () => {
      try {
        if (livetalkWindow && !livetalkWindow.isDestroyed()) {
          livetalkWindow.webContents.send('livetalk-event', { type: 'auto_start', opts: opts || {} });
        }
      } catch (_) {}
    };
    if (wasReady) dispatchStart();
    else livetalkWindow.webContents.once('did-finish-load', dispatchStart);
  }
}

function hideLiveTalkWindow() {
  stopDirectLiveTalkWs();
  stopDaemonLiveTalkStream();
  if (livetalkWindow && !livetalkWindow.isDestroyed()) {
    try {
      livetalkWindow.setFocusable(false);
    } catch (_) {}
    try {
      livetalkWindow.webContents.send('livetalk-event', { type: 'window_hidden' });
    } catch (_) {}
    if (livetalkWindow.isVisible()) {
      livetalkWindow.hide();
      return;
    }
  }
  callDaemonControl('/livetalk/stop', {}, 1500).catch(() => {});
}

function toggleLiveTalkWindow() {
  if (livetalkWindow && !livetalkWindow.isDestroyed() && livetalkWindow.isVisible()) {
    hideLiveTalkWindow();
    return;
  }
  showLiveTalkWindow(true);
}

const SCREEN_CAPTURE_PRESETS = {
  '720p': { preset: '720p', maxW: 1280, maxH: 720, quality: 82 },
  '1080p': { preset: '1080p', maxW: 1920, maxH: 1080, quality: 88 },
  '1440p': { preset: '1440p', maxW: 2560, maxH: 1440, quality: 90 },
  '4k': { preset: '4k', maxW: 3840, maxH: 2160, quality: 90 },
  native: { preset: 'native', maxW: 4096, maxH: 2560, quality: 90 },
};

function resolveScreenCaptureLimits(cfg) {
  const raw = String((cfg && cfg.screen_capture_resolution) || '').trim().toLowerCase();
  return SCREEN_CAPTURE_PRESETS[raw] || SCREEN_CAPTURE_PRESETS['720p'];
}

function getPrimaryDisplayMeta() {
  try {
    const primaryDisplay = screen.getPrimaryDisplay();
    const scaleFactor = Number(primaryDisplay && primaryDisplay.scaleFactor) || 1;
    const width = Math.round(((primaryDisplay && primaryDisplay.size && primaryDisplay.size.width) || 1920) * scaleFactor);
    const height = Math.round(((primaryDisplay && primaryDisplay.size && primaryDisplay.size.height) || 1080) * scaleFactor);
    return { width, height, scaleFactor };
  } catch (_) {
    return { width: 1920, height: 1080, scaleFactor: 1 };
  }
}

async function captureCleanScreenshot() {
  let captureLimits = resolveScreenCaptureLimits({});
  try {
    if (fs.existsSync(CONFIG_PATH)) {
      const cfg = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf-8') || '{}');
      if (cfg.enable_screen_vision === false) {
        return { success: false, error: 'Screen Vision is disabled by user policy in Settings.' };
      }
      captureLimits = resolveScreenCaptureLimits(cfg);
    }
  } catch (_) {}

  const assistantWasVisible = assistantWindow && !assistantWindow.isDestroyed() && assistantWindow.isVisible();
  const livetalkWasVisible = livetalkWindow && !livetalkWindow.isDestroyed() && livetalkWindow.isVisible();
  const mainWasVisible = mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible();

  try {
    // Dynamic Invisibility: Apply Windows display affinity security flag (WDA_EXCLUDEFROMCAPTURE)
    // The window stays 100% VISIBLE on screen to the user, but Windows DWM excludes it from screen capture!
    // Never hide or alter opacity - the assistant stays completely visible and steady on screen.
    if (assistantWasVisible) {
      try { assistantWindow.setContentProtection(true); } catch (_) {}
    }
    if (livetalkWasVisible) {
      try { livetalkWindow.setContentProtection(true); } catch (_) {}
    }
    if (mainWasVisible) {
      try { mainWindow.setContentProtection(true); } catch (_) {}
    }

    if (assistantWasVisible || mainWasVisible) {
      await new Promise(r => setTimeout(r, 40));
    }

    // 1. Primary: Native Electron desktopCapturer (100% native, zero external process dependency)
    try {
      const disp = getPrimaryDisplayMeta();
      const rawW = disp.width;
      const rawH = disp.height;
      const { maxW, maxH, quality, preset } = captureLimits;
      const ratio = Math.min(1, maxW / Math.max(1, rawW), maxH / Math.max(1, rawH));
      const targetW = Math.max(320, Math.round(rawW * ratio));
      const targetH = Math.max(240, Math.round(rawH * ratio));

      const sources = await desktopCapturer.getSources({
        types: ['screen'],
        thumbnailSize: { width: targetW, height: targetH },
        fetchWindowIcons: false
      });

      if (sources && sources.length > 0) {
        const thumb = sources[0].thumbnail;
        if (!thumb.isEmpty()) {
          const imgSize = thumb.getSize();
          const jpegBuf = thumb.toJPEG(quality);
          const dataUrl = (jpegBuf && jpegBuf.length > 0)
            ? `data:image/jpeg;base64,${jpegBuf.toString('base64')}`
            : thumb.toDataURL();
          return {
            success: true,
            data_url: dataUrl,
            width: imgSize.width,
            height: imgSize.height,
            resolutionPreset: preset
          };
        }
      }
    } catch (dcErr) {
      console.warn('[ScreenCapture] Native desktopCapturer notice:', dcErr);
    }

    // 2. Secondary: Query running Daemon HTTP server on 127.0.0.1:48198
    try {
      const daemonSnap = await new Promise((resolve) => {
        const req = http.request({
          hostname: '127.0.0.1',
          port: 48198,
          path: '/assistant/screenshot',
          method: 'POST',
          headers: daemonRequestHeaders(),
          timeout: 2500
        }, (res) => {
          let body = '';
          res.on('data', chunk => body += chunk);
          res.on('end', () => {
            try { resolve(JSON.parse(body)); } catch (_) { resolve(null); }
          });
        });
        req.on('error', () => resolve(null));
        req.end();
      });
      if (daemonSnap && daemonSnap.success && daemonSnap.data_url) {
        return daemonSnap;
      }
    } catch (_) {}

    // 3. Fallback: Standalone backend daemon worker
    return await new Promise((resolve) => {
      runBackendCommand('screenshot', [], { maxBuffer: 15 * 1024 * 1024 }, (error, stdout, stderr) => {
        if (error) {
          return resolve({ success: false, error: stderr || error.message });
        }
        try {
          resolve(parseBackendJson(stdout));
        } catch (parseErr) {
          resolve({ success: false, error: `Invalid screenshot response: ${stdout}` });
        }
      });
    });
  } catch (err) {
    return { success: false, error: err.message };
  } finally {
    // Restore user's configured screen-capture protection after temporary clean capture
    const latestCfg = readMainConfigSync();
    if (assistantWasVisible && assistantWindow && !assistantWindow.isDestroyed()) {
      try { assistantWindow.setContentProtection(Boolean(latestCfg.assistant_hide_from_capture)); } catch (_) {}
    }
    if (mainWasVisible && mainWindow && !mainWindow.isDestroyed()) {
      try { mainWindow.setContentProtection(false); } catch (_) {}
    }
  }
}

let activeCameraProbeWc = null;
let camProbeChain = Promise.resolve();

function resolveSafeCameraSavePath(savePath) {
  const defaultPath = path.join(DATA_DIR, 'live_camera.jpg');
  const raw = String(savePath || '').trim();
  if (!raw) return defaultPath;
  const baseDir = path.resolve(DATA_DIR);
  const resolved = path.resolve(raw);
  const baseCmp = process.platform === 'win32' ? baseDir.toLowerCase() : baseDir;
  const resCmp = process.platform === 'win32' ? resolved.toLowerCase() : resolved;
  if (!resCmp.startsWith(baseCmp + path.sep)) {
    return defaultPath;
  }
  return resolved;
}

function captureCameraSnapshot(preferIndex = -1, savePath = '') {
  const runOnce = async () => {
    let camWin = null;
    try {
      camWin = new BrowserWindow({
        width: 480,
        height: 320,
        show: false,
        frame: false,
        skipTaskbar: true,
        webPreferences: {
          sandbox: true,
          contextIsolation: true,
          devTools: ALLOW_DEVTOOLS,
        },
      });
      activeCameraProbeWc = camWin.webContents;
      await camWin.loadFile(path.join(__dirname, 'camera_probe.html'));
      const res = await camWin.webContents.executeJavaScript(
        `window.__captureBestWebcam(${Number.isInteger(Number(preferIndex)) ? Number(preferIndex) : -1}, 1280, 720)`
      );
      if (!res || !res.success || !res.dataUrl || !String(res.dataUrl).includes(',')) {
        return { success: false, error: (res && res.error) || 'Webcam capture failed', cameras_checked: (res && res.cameras_checked) || [] };
      }
      const b64 = String(res.dataUrl).split(',', 2)[1];
      const targetPath = resolveSafeCameraSavePath(savePath);
      fs.mkdirSync(path.dirname(targetPath), { recursive: true });
      const tmpPath = `${targetPath}.${process.pid}.tmp`;
      fs.writeFileSync(tmpPath, Buffer.from(b64, 'base64'));
      fs.renameSync(tmpPath, targetPath);
      return {
        success: true,
        image_path: targetPath,
        camera: res.camera || '',
        camera_index: res.camera_index,
        width: res.width || 1280,
        height: res.height || 720,
        luma: res.luma,
        all_black: Boolean(res.all_black),
        cameras_checked: res.cameras_checked || [],
        note: res.note || '',
      };
    } catch (err) {
      return { success: false, error: (err && err.message) || 'Camera snapshot failed' };
    } finally {
      activeCameraProbeWc = null;
      if (camWin && !camWin.isDestroyed()) {
        try { camWin.destroy(); } catch (_) {}
      }
    }
  };
  const next = camProbeChain.then(runOnce, runOnce);
  camProbeChain = next.catch(() => {});
  return next;
}

function startAssistantBridgeServer() {
  const ASSISTANT_PORT = 48199;
  const server = http.createServer((req, res) => {
    const auth = validateBridgeRequest(req, ASSISTANT_PORT, req.method === 'POST');
    if (!auth.ok) {
      res.writeHead(auth.code, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
      return res.end(JSON.stringify({ success: false, error: auth.error }));
    }
    if (req.method === 'POST') {
      const MAX_BRIDGE_BODY_BYTES = 16 * 1024 * 1024;
      const contentLen = Number(req.headers['content-length'] || 0);
      if (Number.isFinite(contentLen) && contentLen > MAX_BRIDGE_BODY_BYTES) {
        res.writeHead(413, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
        res.end(JSON.stringify({ success: false, error: 'Request body too large' }));
        req.destroy();
        return;
      }
      let bodyBytes = 0;
      let bodyTooLarge = false;
      const chunks = [];
      req.on('data', (chunk) => {
        if (bodyTooLarge) return;
        bodyBytes += chunk.length;
        if (bodyBytes > MAX_BRIDGE_BODY_BYTES) {
          bodyTooLarge = true;
          res.writeHead(413, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
          res.end(JSON.stringify({ success: false, error: 'Request body too large' }));
          req.destroy();
          return;
        }
        chunks.push(chunk);
      });
      req.on('end', async () => {
        if (bodyTooLarge) return;
        const body = Buffer.concat(chunks).toString('utf8');
        try {
          const data = JSON.parse(body || '{}');
          if (data.action === 'show' || data.action === 'toggle') {
            toggleAssistantWindow();
            res.writeHead(200, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify({ success: true }));
          } else if (data.action === 'summon') {
            // Quick tap: show assistant without stealing focus from the active window
            showAssistantWindow(false);
            if (assistantWindow && !assistantWindow.isDestroyed()) {
              assistantWindow.webContents.send('assistant-focus-prompt');
            }
            res.writeHead(200, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify({ success: true }));
          } else if (data.action === 'show-dashboard') {
            showMainWindow();
            res.writeHead(200, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify({ success: true }));
          } else if (data.action === 'show-notification') {
            try {
              if (Notification && Notification.isSupported && Notification.isSupported()) {
                const n = new Notification({
                  title: String(data.title || 'AntigravityFlow'),
                  body: String(data.body || ''),
                });
                const clickAction = String(data.onClickAction || '');
                n.on('click', () => {
                  if (clickAction === 'start-login') {
                    showMainWindow();
                    if (mainWindow && !mainWindow.isDestroyed()) {
                      const dispatch = () => {
                        try {
                          if (mainWindow && !mainWindow.isDestroyed()) {
                            mainWindow.webContents.send('start-antigravity-login');
                          }
                        } catch (_) {}
                      };
                      if (!mainWindow.webContents.isLoading()) dispatch();
                      else mainWindow.webContents.once('did-finish-load', dispatch);
                    }
                  } else if (clickAction === 'open-antigravity') {
                    launchAntigravityDesktopApp();
                  } else if (clickAction === 'open-download') {
                    shell.openExternal(ANTIGRAVITY_DOWNLOAD_URL);
                  } else {
                    showMainWindow();
                  }
                });
                n.show();
                res.writeHead(200, { 'Content-Type': 'application/json' });
                return res.end(JSON.stringify({ success: true }));
              }
            } catch (_) {}
            res.writeHead(200, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify({ success: false }));
          } else if (data.action === 'check-updates') {
            focusMainWindowAndOpenUpdates(appUpdater ? appUpdater.getState() : null);
            if (appUpdater) {
              appUpdater.checkForUpdates({ manual: true }).catch(() => {});
            }
            res.writeHead(200, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify({ success: true }));
          } else if (data.action === 'livetalk-toggle') {
            toggleLiveTalkWindow();
            res.writeHead(200, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify({ success: true }));
          } else if (data.action === 'livetalk-open') {
            showLiveTalkWindow(true);
            res.writeHead(200, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify({ success: true }));
          } else if (data.action === 'livetalk-close') {
            hideLiveTalkWindow();
            res.writeHead(200, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify({ success: true }));
          } else if (data.action === 'livetalk-new-chat') {
            stopDirectLiveTalkWs();
            if (livetalkWindow && !livetalkWindow.isDestroyed()) {
              livetalkWindow.webContents.send('livetalk-event', { type: 'session_reset', cascade_id: data.text || '' });
            }
            callDaemonControlGet('/livetalk/status?include_relay=1', 3500).then((st) => {
              if (st && st.success && st.client_audio && st.ws_url && st.ls_csrf) {
                connectDirectLiveTalkWs(st, true);
              }
            }).catch(() => {});
            res.writeHead(200, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify({ success: true }));
          } else if (data.action === 'reload') {
            if (mainWindow && !mainWindow.isDestroyed()) mainWindow.reload();
            if (assistantWindow && !assistantWindow.isDestroyed()) assistantWindow.reload();
            if (livetalkWindow && !livetalkWindow.isDestroyed()) livetalkWindow.reload();
            res.writeHead(200, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify({ success: true }));
          } else if (data.action === 'capture-screenshot') {
            const snap = await captureCleanScreenshot();
            res.writeHead(snap.success ? 200 : 500, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify(snap));
          } else if (data.action === 'capture-camera') {
            const camRes = await captureCameraSnapshot(
              data.prefer_index !== undefined ? Number(data.prefer_index) : -1,
              resolveSafeCameraSavePath(data.save_path)
            );
            res.writeHead(camRes.success ? 200 : 500, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify(camRes));
          } else if (data.action === 'query') {
            // Spoken voice query received from daemon: show window without stealing keyboard focus!
            showAssistantWindow(false);
            if (assistantWindow && !assistantWindow.isDestroyed()) {
              assistantWindow.webContents.send('assistant-voice-query', data.text || '');
            }
            res.writeHead(200, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify({ success: true }));
          } else if (data.action === 'voice-state') {
            if (data.state === 'recording') {
              isDaemonRecording = true;
              activeRecordingSessionType = 'ai';
              showAssistantWindow(false);
            } else if (activeRecordingSessionType === 'ai') {
              isDaemonRecording = false;
              activeRecordingSessionType = 'idle';
            }
            if (assistantWindow && !assistantWindow.isDestroyed()) {
              assistantWindow.webContents.send('assistant-voice-state', data.state || 'idle');
            }
            res.writeHead(200, { 'Content-Type': 'application/json' });
            return res.end(JSON.stringify({ success: true }));
          } else if (data.action === 'quit') {
            isAppQuitting = true;
            shutdownDispatched = true;
            if (appUpdater) {
              if (!installingUpdateOnExit) {
                try { appUpdater.maybeInstallOnQuit(); } catch (_) {}
              }
              try { appUpdater.dispose(); } catch (_) {}
            }
            if (daemonSupervisorInterval) {
              clearInterval(daemonSupervisorInterval);
              daemonSupervisorInterval = null;
            }
            res.writeHead(200, { 'Content-Type': 'application/json' });
            res.end(JSON.stringify({ success: true }));
            setImmediate(() => {
              try {
                if (livetalkWindow && !livetalkWindow.isDestroyed()) livetalkWindow.destroy();
                if (assistantWindow && !assistantWindow.isDestroyed()) assistantWindow.destroy();
                if (mainWindow && !mainWindow.isDestroyed()) mainWindow.destroy();
              } catch (_) {}
              app.exit(0);
            });
            return;
          }
          res.writeHead(200, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ success: true }));
        } catch (err) {
          res.writeHead(400, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ error: err.message }));
        }
      });
    } else {
      res.writeHead(200);
      res.end('AntigravityFlow Assistant Bridge Active');
    }
  });

  server.on('error', (err) => {
    console.log('[Main] Assistant bridge server notice:', err.message);
  });

  try {
    server.listen(ASSISTANT_PORT, '127.0.0.1');
  } catch (_) {}
}

// IPC Handlers

// Window controls
ipcMain.handle('window-minimize', () => {
  if (mainWindow) mainWindow.minimize();
});
ipcMain.handle('window-maximize', () => {
  if (mainWindow) {
    if (mainWindow.isMaximized()) mainWindow.unmaximize();
    else mainWindow.maximize();
  }
});
ipcMain.handle('window-close', () => {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  stopActiveDictationOnWindowClose('dashboard_close_button');
  if (shouldKeepDashboardInMemory()) {
    // Keep pre-warmed for instant (< 30ms) reopen
    mainWindow.hide();
  } else {
    // Low-RAM Mode: destroy BrowserWindow and release ~150+ MB renderer memory
    mainWindow.close();
  }
});
ipcMain.handle('app-quit', () => {
  isAppQuitting = true;
  app.quit();
});

// History & Config
ipcMain.handle('get-history', async () => {
  try {
    await waitForDaemonReady(15000);
    try {
      const daemonRes = await callDaemonControlGet('/assistant/history', 2500);
      if (daemonRes && daemonRes.success && Array.isArray(daemonRes.data)) {
        daemonRes.data.sort((a, b) => (b.id || 0) - (a.id || 0));
        return daemonRes;
      }
    } catch (_) {}

    if (fs.existsSync(HISTORY_PATH)) {
      const raw = fs.readFileSync(HISTORY_PATH, 'utf-8');
      const items = JSON.parse(raw || '[]');
      items.sort((a, b) => (b.id || 0) - (a.id || 0));
      return { success: true, data: items };
    }

    try {
      const cliOut = await runBackendCommand('history-get', [], { timeout: 6000 });
      const parsed = parseBackendJson(cliOut);
      if (parsed && parsed.success && Array.isArray(parsed.data)) {
        parsed.data.sort((a, b) => (b.id || 0) - (a.id || 0));
        return parsed;
      }
    } catch (_) {}

    return { success: true, data: [] };
  } catch (err) {
    return { success: false, error: err.message };
  }
});

ipcMain.handle('delete-history-item', async (event, id) => {
  try {
    try {
      const daemonRes = await callDaemonControl('/assistant/history/delete', { id }, 3000);
      if (daemonRes && typeof daemonRes === 'object' && ('success' in daemonRes)) {
        return daemonRes;
      }
    } catch (_) {}

    try {
      const cliOut = await runBackendCommand('history-delete', [String(id)], { timeout: 6000 });
      const parsed = parseBackendJson(cliOut);
      if (parsed && typeof parsed === 'object' && ('success' in parsed)) {
        return parsed;
      }
    } catch (_) {}

    if (fs.existsSync(DB_PATH)) {
      return { success: false, error: 'Database is currently unavailable. Could not delete dictation record.' };
    }
    const { idStr } = resolveSafeRecordingPath(id, '.enc');
    if (fs.existsSync(HISTORY_PATH)) {
      const raw = fs.readFileSync(HISTORY_PATH, 'utf-8');
      let items = JSON.parse(raw || '[]');
      items = items.filter(item => String(item && item.id) !== idStr);
      fs.writeFileSync(HISTORY_PATH, JSON.stringify(items, null, 2), 'utf-8');
    }
    for (const ext of ['.wav.enc', '.enc']) {
      const { target: encPath } = resolveSafeRecordingPath(idStr, ext);
      if (fs.existsSync(encPath)) {
        try { fs.unlinkSync(encPath); } catch (_) {}
      }
    }
    return { success: true };
  } catch (err) {
    return { success: false, error: err.message };
  }
});

ipcMain.handle('clear-history', async () => {
  try {
    try {
      const daemonRes = await callDaemonControl('/assistant/history/clear', {}, 3500);
      if (daemonRes && typeof daemonRes === 'object' && ('success' in daemonRes)) {
        return daemonRes;
      }
    } catch (_) {}

    try {
      const cliOut = await runBackendCommand('history-clear', [], { timeout: 6000 });
      const parsed = parseBackendJson(cliOut);
      if (parsed && typeof parsed === 'object' && ('success' in parsed)) {
        return parsed;
      }
    } catch (_) {}

    if (fs.existsSync(DB_PATH)) {
      return { success: false, error: 'Database is currently unavailable. Could not clear dictation history.' };
    }
    fs.writeFileSync(HISTORY_PATH, JSON.stringify([], null, 2), 'utf-8');
    if (fs.existsSync(RECORDINGS_DIR)) {
      const files = fs.readdirSync(RECORDINGS_DIR);
      for (const file of files) {
        try { fs.unlinkSync(path.join(RECORDINGS_DIR, file)); } catch (_) {}
      }
    }
    return { success: true };
  } catch (err) {
    return { success: false, error: err.message };
  }
});

const RUN_KEY = 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run';
const APPROVED_KEY = 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\StartupApproved\\Run';
const LEGACY_RUN_NAMES = [
  'com.antigravityflow.app',
  'electron.app.AntigravityFlow',
  'electron.app.antigravity-flow',
  'AntigravityFlowDaemon',
];

function execRegAsync(args) {
  return new Promise((resolve) => {
    execFile('reg.exe', args, { windowsHide: true }, (err, stdout) => {
      resolve({ ok: !err, stdout: stdout || '' });
    });
  });
}

function removeStartupFolderShortcutsSync() {
  if (process.platform !== 'win32') return;
  const startupDirs = [
    path.join(process.env.APPDATA || '', 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup'),
    path.join(process.env.ProgramData || '', 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup'),
  ];
  const staleNames = new Set([
    'antigravityflow.lnk',
    'antigravity flow.lnk',
    'antigravityflowdaemon.lnk',
    'antigravityflow.vbs',
    'antigravityflow.bat',
    'run_silent.vbs',
  ]);
  for (const dir of startupDirs) {
    if (!dir || !fs.existsSync(dir)) continue;
    try {
      for (const file of fs.readdirSync(dir)) {
        if (staleNames.has(file.toLowerCase())) {
          try { fs.unlinkSync(path.join(dir, file)); } catch (_) {}
        }
      }
    } catch (_) {}
  }
}

const STARTUP_TASK_NAME = 'AntigravityFlowStartup';

function escapeXml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;');
}

function resolveAutostartSpec() {
  if (app.isPackaged) {
    const daemonExe = getBackendExecutable();
    if (daemonExe && fs.existsSync(daemonExe)) {
      return {
        command: daemonExe,
        arguments: '--autostart',
        workdir: DATA_DIR,
        regCmd: `"${daemonExe}" --autostart`,
      };
    }
    return {
      command: process.execPath,
      arguments: '--hidden',
      workdir: path.dirname(process.execPath),
      regCmd: `"${process.execPath}" --hidden`,
    };
  }
  const installRoots = [
    path.join(process.env.LOCALAPPDATA || '', 'Programs', 'AntigravityFlow'),
    path.join(process.env.ProgramFiles || '', 'AntigravityFlow'),
  ].filter(Boolean);
  for (const rootDir of installRoots) {
    const daemonCands = [
      path.join(rootDir, 'resources', 'bin', 'AntigravityFlowDaemon', 'AntigravityFlowDaemon.exe'),
      path.join(rootDir, 'resources', 'bin', 'AntigravityFlowDaemon.exe'),
    ];
    for (const de of daemonCands) {
      if (fs.existsSync(de)) {
        return {
          command: de,
          arguments: '--autostart',
          workdir: DATA_DIR,
          regCmd: `"${de}" --autostart`,
        };
      }
    }
    const uiExe = path.join(rootDir, 'AntigravityFlow.exe');
    if (fs.existsSync(uiExe)) {
      return {
        command: uiExe,
        arguments: '--hidden',
        workdir: rootDir,
        regCmd: `"${uiExe}" --hidden`,
      };
    }
  }
  const pyBin = getPythonExecutable(true);
  const daemonPy = path.join(BASE_DIR, 'daemon.py');
  if (pyBin && fs.existsSync(daemonPy)) {
    return {
      command: pyBin,
      arguments: `"${daemonPy}" --autostart`,
      workdir: BASE_DIR,
      regCmd: `"${pyBin}" "${daemonPy}" --autostart`,
    };
  }
  return {
    command: process.execPath,
    arguments: `"${__dirname}" --hidden`,
    workdir: __dirname,
    regCmd: `"${process.execPath}" "${__dirname}" --hidden`,
  };
}

function resolveRegistryLaunchCommand() {
  return resolveAutostartSpec().regCmd;
}

function buildStartupTaskXml(spec) {
  const dom = (process.env.USERDOMAIN || '').trim();
  const usr = (process.env.USERNAME || '').trim();
  const uid = (dom && usr) ? `${dom}\\${usr}` : (usr || dom);
  const uidTag = uid ? `\n      <UserId>${escapeXml(uid)}</UserId>` : '';
  const argsStr = String((spec && spec.arguments) || '').trim();
  const wdStr = String((spec && spec.workdir) || '').trim();
  const argsTag = argsStr ? `\n      <Arguments>${escapeXml(argsStr)}</Arguments>` : '';
  const wdTag = wdStr ? `\n      <WorkingDirectory>${escapeXml(wdStr)}</WorkingDirectory>` : '';
  return [
    '<?xml version="1.0" encoding="UTF-16"?>',
    '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">',
    '  <RegistrationInfo>',
    '    <Author>AntigravityFlow</Author>',
    '    <Description>Starts AntigravityFlow background dictation engine at user logon.</Description>',
    '  </RegistrationInfo>',
    '  <Triggers>',
    '    <LogonTrigger>',
    `      <Enabled>true</Enabled>${uidTag}`,
    '    </LogonTrigger>',
    '  </Triggers>',
    '  <Principals>',
    `    <Principal id="Author">${uidTag}`,
    '      <LogonType>InteractiveToken</LogonType>',
    '      <RunLevel>LeastPrivilege</RunLevel>',
    '    </Principal>',
    '  </Principals>',
    '  <Settings>',
    '    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>',
    '    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>',
    '    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>',
    '    <AllowHardTerminate>false</AllowHardTerminate>',
    '    <StartWhenAvailable>true</StartWhenAvailable>',
    '    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>',
    '    <AllowStartOnDemand>true</AllowStartOnDemand>',
    '    <Enabled>true</Enabled>',
    '    <Hidden>true</Hidden>',
    '    <RunOnlyIfIdle>false</RunOnlyIfIdle>',
    '    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>',
    '    <Priority>6</Priority>',
    '  </Settings>',
    '  <Actions Context="Author">',
    '    <Exec>',
    `      <Command>${escapeXml((spec && spec.command) || '')}</Command>${argsTag}${wdTag}`,
    '    </Exec>',
    '  </Actions>',
    '</Task>',
    ''
  ].join('\r\n');
}

function execTaskSchedulerAsync(args) {
  return new Promise((resolve) => {
    execFile('schtasks.exe', args, { windowsHide: true }, (err, stdout) => {
      resolve({ ok: !err, stdout: stdout || '' });
    });
  });
}

async function syncScheduledStartupTask(enable, spec = null) {
  if (process.platform !== 'win32') return false;
  if (!enable) {
    await execTaskSchedulerAsync(['/Delete', '/TN', STARTUP_TASK_NAME, '/F']);
    return true;
  }
  const targetSpec = spec || resolveAutostartSpec();
  const xmlText = buildStartupTaskXml(targetSpec);
  const tmpXml = path.join(os.tmpdir(), `agf_task_${process.pid}_${Date.now()}.xml`);
  try {
    const bodyBuf = Buffer.from(xmlText, 'utf16le');
    const bomBuf = Buffer.from([0xff, 0xfe]);
    fs.writeFileSync(tmpXml, Buffer.concat([bomBuf, bodyBuf]));
    const res = await execTaskSchedulerAsync(['/Create', '/TN', STARTUP_TASK_NAME, '/XML', tmpXml, '/F']);
    return Boolean(res.ok);
  } catch (_) {
    return false;
  } finally {
    try { if (fs.existsSync(tmpXml)) fs.unlinkSync(tmpXml); } catch (_) {}
  }
}

async function isTaskManagerAutostartDisabled() {
  const apprRes = await execRegAsync(['query', APPROVED_KEY, '/v', 'AntigravityFlow']);
  if (apprRes.ok && apprRes.stdout) {
    const match = apprRes.stdout.match(/REG_BINARY\s+([0-9a-fA-F]{2,})/);
    if (match) {
      const firstByte = parseInt(match[1].slice(0, 2), 16);
      if (Number.isFinite(firstByte) && (firstByte % 2 === 1)) {
        return true;
      }
    }
  }
  return false;
}

async function setSystemAutostart(enable, opts = {}) {
  const respectTaskManager = Boolean(opts && opts.respectTaskManager);
  removeStartupFolderShortcutsSync();

  // Disable Electron's built-in login item to prevent duplicate electron.app / appId Run entries
  try { app.setLoginItemSettings({ openAtLogin: false }); } catch (_) {}

  for (const oldName of LEGACY_RUN_NAMES) {
    await execRegAsync(['delete', RUN_KEY, '/v', oldName, '/f']);
    await execRegAsync(['delete', APPROVED_KEY, '/v', oldName, '/f']);
  }

  if (respectTaskManager && enable && await isTaskManagerAutostartDisabled()) {
    await syncScheduledStartupTask(false);
    return false;
  }

  if (enable) {
    const spec = resolveAutostartSpec();
    const res = await execRegAsync(['add', RUN_KEY, '/v', 'AntigravityFlow', '/t', 'REG_SZ', '/d', spec.regCmd, '/f']);
    if (!respectTaskManager) {
      // Clear any disabled marker in StartupApproved so Task Manager shows Enabled
      await execRegAsync(['delete', APPROVED_KEY, '/v', 'AntigravityFlow', '/f']);
    }
    const taskOk = await syncScheduledStartupTask(true, spec);
    return Boolean(res.ok || taskOk);
  } else {
    await execRegAsync(['delete', RUN_KEY, '/v', 'AntigravityFlow', '/f']);
    await execRegAsync(['delete', APPROVED_KEY, '/v', 'AntigravityFlow', '/f']);
    await syncScheduledStartupTask(false);
    return true;
  }
}

async function checkSystemAutostart() {
  if (await isTaskManagerAutostartDisabled()) {
    return false;
  }
  const runRes = await execRegAsync(['query', RUN_KEY, '/v', 'AntigravityFlow']);
  if (runRes.ok && runRes.stdout.includes('AntigravityFlow')) {
    return true;
  }
  const taskRes = await execTaskSchedulerAsync(['/Query', '/TN', STARTUP_TASK_NAME]);
  return Boolean(taskRes.ok && taskRes.stdout.includes(STARTUP_TASK_NAME));
}

ipcMain.handle('get-config', async () => {
  try {
    const defaults = { ...DEFAULT_APP_CONFIG };
    if (pendingAutostartPromise) {
      try { await pendingAutostartPromise; } catch (_) {}
      pendingAutostartPromise = null;
    }
    const isAutostart = await checkSystemAutostart();
    if (!fs.existsSync(CONFIG_PATH)) {
      return { success: true, data: { ...defaults, start_on_login: isAutostart } };
    }
    const raw = fs.readFileSync(CONFIG_PATH, 'utf-8');
    const parsed = JSON.parse(raw || '{}');
    return { success: true, data: { ...defaults, ...parsed, start_on_login: isAutostart } };
  } catch (err) {
    return { success: false, error: err.message };
  }
});

ipcMain.handle('save-config', async (event, config) => {
  try {
    const merged = updateConfigAtomic(config);

    if (merged.start_on_login !== undefined) {
      await setSystemAutostart(Boolean(merged.start_on_login));
    }

    callDaemonControl('/reload-config', {}, 1500).catch(() => {});
    if (appUpdater) {
      try { appUpdater.configureScheduler(merged, { runStartupCheck: false }); } catch (_) {}
    }
    applyAssistantWindowAppearance(merged);
    sendToAllWindows('config-updated', merged);

    return { success: true, data: merged };
  } catch (err) {
    return { success: false, error: err.message };
  }
});

// Key Recording Lock: Suppresses dictation triggers while recording new hotkeys
ipcMain.handle('set-key-recording-active', async (event, active) => {
  try {
    if (active) {
      if (!fs.existsSync(DATA_DIR)) fs.mkdirSync(DATA_DIR, { recursive: true });
      fs.writeFileSync(KEY_RECORDING_LOCK, '1', 'utf-8');
    } else {
      if (fs.existsSync(KEY_RECORDING_LOCK)) {
        try { fs.unlinkSync(KEY_RECORDING_LOCK); } catch (_) {}
      }
    }
    return { success: true };
  } catch (err) {
    return { success: false, error: err.message };
  }
});

// Custom Vocabulary & Technical Acronyms
ipcMain.handle('get-vocabulary', async () => {
  try {
    if (fs.existsSync(VOCAB_PATH)) {
      const raw = fs.readFileSync(VOCAB_PATH, 'utf-8');
      const parsed = JSON.parse(raw || '{}');
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        return { success: true, data: parsed };
      }
    }
    await waitForDaemonReady(15000);
    try {
      const daemonRes = await callDaemonControlGet('/assistant/vocabulary', 2500);
      if (daemonRes && daemonRes.success) {
        return daemonRes;
      }
    } catch (_) {}
    // Fallback: seed from formatter.load_vocabulary() via daemon
    return new Promise((resolve) => {
      runBackendCommand('vocab-get', [], { cwd: BASE_DIR }, (err, stdout) => {
        if (err) return resolve({ success: true, data: {} });
        try {
          const res = parseBackendJson(stdout);
          resolve(res.data ? res : { success: true, data: res });
        } catch (_) {
          resolve({ success: true, data: {} });
        }
      });
    });
  } catch (err) {
    return { success: false, error: err.message };
  }
});

ipcMain.handle('save-vocabulary', async (event, vocab) => {
  try {
    writeFileAtomicSync(VOCAB_PATH, JSON.stringify(vocab || {}, null, 2));
    return { success: true };
  } catch (err) {
    return { success: false, error: err.message };
  }
});

// Speech Macros & Snippets Engine
ipcMain.handle('get-macros', async () => {
  await waitForDaemonReady(15000);
  try {
    const daemonRes = await callDaemonControl('/assistant/macros', {}, 2500);
    if (daemonRes && daemonRes.success) {
      return daemonRes;
    }
  } catch (_) {}
  return new Promise((resolve) => {
    runBackendCommand('macro-get', [], { cwd: BASE_DIR }, (err, stdout) => {
      if (err) return resolve({ success: false, data: [] });
      try {
        const res = parseBackendJson(stdout);
        resolve(res.data ? res : { success: true, data: res });
      } catch (_) {
        resolve({ success: false, data: [] });
      }
    });
  });
});

ipcMain.handle('save-macro', async (event, macro) => {
  try {
    const daemonRes = await callDaemonControl('/assistant/macros/save', macro, 2000);
    if (daemonRes && typeof daemonRes === 'object' && ('success' in daemonRes)) return daemonRes;
  } catch (_) {}
  return new Promise((resolve) => {
    const payload = JSON.stringify(macro || {});
    runBackendCommand('macro-save', [payload], { cwd: BASE_DIR }, (err, stdout) => {
      if (err) return resolve({ success: false, error: err.message });
      try { resolve(parseBackendJson(stdout)); } catch (_) { resolve({ success: true }); }
    });
  });
});

ipcMain.handle('delete-macro', async (event, id) => {
  try {
    const daemonRes = await callDaemonControl('/assistant/macros/delete', { id }, 2000);
    if (daemonRes && typeof daemonRes === 'object' && ('success' in daemonRes)) return daemonRes;
  } catch (_) {}
  return new Promise((resolve) => {
    runBackendCommand('macro-delete', [String(id)], { cwd: BASE_DIR }, (err) => {
      resolve({ success: !err });
    });
  });
});

ipcMain.handle('expand-macro', async (event, text) => {
  try {
    const daemonRes = await callDaemonControl('/assistant/macros/expand', { text }, 2000);
    if (daemonRes && typeof daemonRes === 'object' && ('success' in daemonRes)) return daemonRes;
  } catch (_) {}
  return new Promise((resolve) => {
    const payload = JSON.stringify(text || "");
    runBackendCommand('macro-expand', [payload], { cwd: BASE_DIR }, (err, stdout) => {
      if (err) return resolve({ success: false, expanded: text });
      try { resolve(parseBackendJson(stdout)); } catch (_) { resolve({ success: true, expanded: text }); }
    });
  });
});

// Decrypt and load in-memory audio URL for inline player
ipcMain.handle('get-audio-url', async (event, id) => {
  try {
    const wavBuffer = await decryptRecordingBuffer(id);
    const b64 = wavBuffer.toString('base64');
    return { success: true, audioUrl: `data:audio/wav;base64,${b64}` };
  } catch (err) {
    return { success: false, error: `Decryption error: ${err.message}` };
  }
});

// Extract / Export decrypted WAV file to user-chosen path
ipcMain.handle('extract-audio', async (event, id) => {
  try {
    const { idStr, target: encPath } = resolveSafeRecordingPath(id, '.enc');
    if (!fs.existsSync(encPath)) {
      return { success: false, error: 'Recording not found.' };
    }

    const parentWin = (mainWindow && !mainWindow.isDestroyed()) ? mainWindow : undefined;
    const { canceled, filePath } = await dialog.showSaveDialog(parentWin, {
      title: 'Export Dictation Audio (.wav)',
      defaultPath: `Dictation_${idStr}.wav`,
      filters: [{ name: 'WAV Audio', extensions: ['wav'] }]
    });

    if (canceled || !filePath) {
      return { success: false, canceled: true };
    }

    const wavBuffer = await decryptRecordingBuffer(id);
    fs.writeFileSync(filePath, wavBuffer);

    return { success: true, filePath };
  } catch (err) {
    return { success: false, error: err.message };
  }
});

// Retry Transcription via Antigravity local server
ipcMain.handle('retry-transcription', async (event, id) => {
  try {
    const daemonRes = await callDaemonControl('/assistant/retranscribe', { id }, 45000);
    if (daemonRes && typeof daemonRes === 'object' && ('success' in daemonRes)) return daemonRes;
  } catch (_) {}
  return new Promise((resolve) => {
    runBackendCommand('retranscribe', [String(id)], (error, stdout, stderr) => {
      if (error) {
        return resolve({ success: false, error: stderr || error.message });
      }
      try {
        const res = parseBackendJson(stdout);
        resolve(res);
      } catch (parseErr) {
        resolve({ success: false, error: `Invalid runner response: ${stdout}` });
      }
    });
  });
});

// Instant User Identity & Profile Cache (< 0.1ms)
ipcMain.handle('get-user-cache', async () => {
  try {
    if (lastKnownLoggedOut) {
      return { success: true, data: { signed_out: true, name: '', user_name: '', email: '', user_email: '', planName: '', planBadge: '' } };
    }
    if (fs.existsSync(USER_CACHE_PATH)) {
      const raw = fs.readFileSync(USER_CACHE_PATH, 'utf-8');
      const parsed = JSON.parse(raw || '{}');
      if (parsed && parsed.signed_out) {
        return { success: true, data: { signed_out: true, name: '', user_name: '', email: '', user_email: '', planName: '', planBadge: '' } };
      }
      return { success: true, data: parsed };
    }
    return { success: true, data: { name: '', user_name: '', email: '', user_email: '', planName: '', planBadge: '' } };
  } catch (err) {
    return { success: true, data: { name: '', user_name: '', email: '', user_email: '', planName: '', planBadge: '' } };
  }
});

let quotaCache = null;
let quotaCacheTime = 0;
let inFlightQuotaPromise = null;
let lastKnownAntigravityEmail = '';
let lastKnownLoggedOut = false;

function reconcileMainAuthCache(isLoggedOut, liveEmail = '') {
  const cleanEmail = String(liveEmail || '').trim().toLowerCase();
  if (isLoggedOut) {
    if (!lastKnownLoggedOut) {
      quotaCache = null;
      quotaCacheTime = 0;
      modelsCache = null;
      modelsCacheTime = 0;
    }
    lastKnownLoggedOut = true;
    lastKnownAntigravityEmail = '';
    return;
  }
  if (lastKnownLoggedOut && cleanEmail) {
    quotaCache = null;
    quotaCacheTime = 0;
    modelsCache = null;
    modelsCacheTime = 0;
  }
  lastKnownLoggedOut = false;
  if (cleanEmail) {
    if (lastKnownAntigravityEmail && lastKnownAntigravityEmail !== cleanEmail) {
      quotaCache = null;
      quotaCacheTime = 0;
      modelsCache = null;
      modelsCacheTime = 0;
    }
    lastKnownAntigravityEmail = cleanEmail;
  }
}

// Retrieve live Antigravity user quota and word allowance approximations
ipcMain.handle('get-quota-summary', async (event, opts) => {
  const force = Boolean(opts && opts.force);
  const now = Date.now();
  if (!force && !lastKnownLoggedOut && quotaCache && !quotaCache.loggedOut && (now - quotaCacheTime < 20000)) {
    return quotaCache;
  }
  if (inFlightQuotaPromise) {
    return inFlightQuotaPromise;
  }

  inFlightQuotaPromise = (async () => {
    try {
      await waitForDaemonReady(15000);
      try {
        const daemonRes = await callDaemonControl('/assistant/quota', {}, 10000);
        if (daemonRes && daemonRes.success) {
          reconcileMainAuthCache(Boolean(daemonRes.loggedOut === true), daemonRes.user && daemonRes.user.email);
          if (!daemonRes.loggedOut && daemonRes.authenticated !== false) {
            quotaCache = daemonRes;
            quotaCacheTime = Date.now();
          } else {
            quotaCache = null;
            quotaCacheTime = 0;
          }
          return daemonRes;
        }
      } catch (_) {}

      return await new Promise((resolve) => {
        runBackendCommand('quota', [], { timeout: 15000 }, (error, stdout, stderr) => {
          if (error) {
            if (!lastKnownLoggedOut && fs.existsSync(USER_CACHE_PATH)) {
              try {
                const cached = JSON.parse(fs.readFileSync(USER_CACHE_PATH, 'utf-8'));
                const cEmail = (cached.email || cached.user_email || '').trim().toLowerCase();
                const hasIdentity = Boolean(cEmail || cached.name || cached.user_name);
                const emailMatches = (!lastKnownAntigravityEmail || !cEmail || cEmail === lastKnownAntigravityEmail);
                if (!cached.signed_out && hasIdentity && emailMatches) {
                  const fallbackRes = {
                    success: true,
                    authenticated: true,
                    loggedOut: false,
                    cached: true,
                    user: {
                      name: cached.name || cached.user_name || '',
                      email: cached.email || cached.user_email || '',
                      planName: cached.planName || cached.plan_name || '',
                      planBadge: cached.planBadge || cached.plan_badge || '',
                      availablePromptCredits: cached.availablePromptCredits || 0,
                      availableFlowCredits: cached.availableFlowCredits || 0
                    },
                    gemini: {
                      weeklyPercentRemaining: cached.weekly_percent !== undefined ? cached.weekly_percent : 100,
                      fiveHourPercentRemaining: cached.five_hour_percent !== undefined ? cached.five_hour_percent : 100,
                      weeklyResetHuman: cached.weekly_reset || 'Active',
                      fiveHourResetHuman: cached.five_hour_reset || 'Active'
                    },
                    thirdParty: {
                      weeklyPercentRemaining: cached.tp_weekly_percent !== undefined ? cached.tp_weekly_percent : 100,
                      fiveHourPercentRemaining: cached.tp_five_hour_percent !== undefined ? cached.tp_five_hour_percent : 100,
                      weeklyResetHuman: cached.tp_weekly_reset || 'Active',
                      fiveHourResetHuman: cached.tp_five_hour_reset || 'Active'
                    }
                  };
                  quotaCache = fallbackRes;
                  quotaCacheTime = Date.now();
                  return resolve(fallbackRes);
                }
              } catch (_) {}
            }
            return resolve({ success: false, error: stderr || error.message });
          }
          try {
            const res = parseBackendJson(stdout);
            if (res && res.success) {
              reconcileMainAuthCache(Boolean(res.loggedOut === true), res.user && res.user.email);
              if (!res.loggedOut && res.authenticated !== false) {
                quotaCache = res;
                quotaCacheTime = Date.now();
              } else {
                quotaCache = null;
                quotaCacheTime = 0;
              }
            }
            resolve(res);
          } catch (parseErr) {
            resolve({ success: false, error: `Invalid quota response: ${stdout}` });
          }
        });
      });
    } finally {
      inFlightQuotaPromise = null;
    }
  })();

  return inFlightQuotaPromise;
});

let modelsCache = null;
let modelsCacheTime = 0;
let inFlightModelsPromise = null;

const https = require('https');

const grpcKeepAliveAgent = new https.Agent({
  rejectUnauthorized: false,
  keepAlive: true,
  maxSockets: 10
});

function getLanguageServerConfig() {
  const candidatePaths = [
    path.join(DATA_DIR, '.server_cache.json'),
    path.join(BASE_DIR, 'data', '.server_cache.json')
  ];
  for (const p of candidatePaths) {
    try {
      if (fs.existsSync(p)) {
        return JSON.parse(fs.readFileSync(p, 'utf8'));
      }
    } catch (_) {}
  }
  return null;
}

function callDirectGrpcModel(port, csrfToken, prompt, model = 'MODEL_GOOGLE_GEMINI_2_5_FLASH') {
  return new Promise((resolve) => {
    const payload = JSON.stringify({ prompt, model });
    const payloadBuf = Buffer.from(payload, 'utf8');
    const header = Buffer.alloc(5);
    header.writeUInt8(0, 0);
    header.writeUInt32BE(payloadBuf.length, 1);
    const frame = Buffer.concat([header, payloadBuf]);

    const req = https.request({
      hostname: '127.0.0.1',
      port: port,
      path: '/exa.language_server_pb.LanguageServerService/GetModelResponse',
      method: 'POST',
      headers: {
        'content-type': 'application/grpc-web+json',
        'x-codeium-csrf-token': csrfToken,
        'x-grpc-web': '1',
        'content-length': frame.length
      },
      agent: grpcKeepAliveAgent,
      timeout: 20000
    }, (res) => {
      const chunks = [];
      res.on('data', chunk => chunks.push(chunk));
      res.on('end', () => {
        try {
          const fullBuf = Buffer.concat(chunks);
          if (fullBuf.length >= 5) {
            const len = fullBuf.readUInt32BE(1);
            const jsonStr = fullBuf.slice(5, 5 + len).toString('utf8');
            const data = JSON.parse(jsonStr);
            const resp = (data.response || '').trim();
            resolve({ success: true, text: resp });
          } else {
            resolve({ success: false, error: 'Empty gRPC response' });
          }
        } catch (e) {
          resolve({ success: false, error: e.message });
        }
      });
    });

    req.on('error', (e) => resolve({ success: false, error: e.message }));
    req.on('timeout', () => { req.destroy(); resolve({ success: false, error: 'gRPC request timed out' }); });
    req.write(frame);
    req.end();
  });
}

function callDaemonControl(endpoint, payload, timeoutMs = 25000, _retriedAuth = false) {
  return new Promise((resolve, reject) => {
    const postData = JSON.stringify(payload || {});
    const reqOpts = {
      hostname: '127.0.0.1',
      port: 48198,
      path: endpoint,
      method: 'POST',
      headers: daemonRequestHeaders({
        'Content-Type': 'application/json',
        'Content-Length': Buffer.byteLength(postData)
      })
    };
    if (timeoutMs && timeoutMs > 0) reqOpts.timeout = timeoutMs;
    const req = http.request(reqOpts, (res) => {
      let data = '';
      res.on('data', chunk => data += chunk);
      res.on('end', () => {
        if ((res.statusCode === 401 || res.statusCode === 403) && !_retriedAuth) {
          getBridgeToken(true);
          return callDaemonControl(endpoint, payload, timeoutMs, true).then(resolve).catch(reject);
        }
        try {
          resolve(JSON.parse(data));
        } catch (e) {
          reject(e);
        }
      });
    });
    if (!timeoutMs || timeoutMs <= 0) req.setTimeout(0);
    req.on('error', reject);
    req.on('timeout', () => {
      req.destroy();
      reject(new Error('Daemon request timed out'));
    });
    req.write(postData);
    req.end();
  });
}

function callDaemonStream(endpoint, payload, onEvent, timeoutMs = 120000, _retriedAuth = false) {
  return new Promise((resolve, reject) => {
    const postData = JSON.stringify(payload || {});
    let finalResult = null;
    let settled = false;
    let gotResponse = false;
    let gotAnyData = false;
    let lineBuf = '';

    const finishErr = (err, { preConnect = false } = {}) => {
      if (settled) return;
      settled = true;
      if (err && typeof err === 'object') {
        err.receivedData = gotAnyData;
        err.canFallback = Boolean(preConnect && !gotResponse && !gotAnyData);
      }
      reject(err);
    };
    const finishOk = (res) => {
      if (settled) return;
      settled = true;
      resolve(res);
    };

    const streamOpts = {
      hostname: '127.0.0.1',
      port: 48198,
      path: endpoint,
      method: 'POST',
      headers: daemonRequestHeaders({
        'Content-Type': 'application/json',
        'Content-Length': Buffer.byteLength(postData)
      })
    };
    if (timeoutMs && timeoutMs > 0) streamOpts.timeout = timeoutMs;
    const req = http.request(streamOpts, (res) => {
      gotResponse = true;
      if ((res.statusCode === 401 || res.statusCode === 403) && !_retriedAuth) {
        res.resume();
        settled = true;
        getBridgeToken(true);
        return callDaemonStream(endpoint, payload, onEvent, timeoutMs, true).then(resolve).catch(reject);
      }
      if (res.statusCode !== 200) {
        res.resume();
        return finishErr(new Error(`Stream HTTP ${res.statusCode}`));
      }
      res.setEncoding('utf8');
      res.on('data', (chunk) => {
        if (chunk && chunk.length > 0) gotAnyData = true;
        lineBuf += chunk;
        let idx;
        while ((idx = lineBuf.indexOf('\n')) !== -1) {
          const rawLine = lineBuf.slice(0, idx).trim();
          lineBuf = lineBuf.slice(idx + 1);
          if (!rawLine) continue;
          try {
            const evt = JSON.parse(rawLine);
            if (evt && evt.type === 'final' && evt.result) {
              finalResult = evt.result;
            } else if (evt && typeof onEvent === 'function') {
              onEvent(evt);
            }
          } catch (_) {}
        }
      });
      res.on('end', () => {
        const leftover = lineBuf.trim();
        if (leftover) {
          try {
            const evt = JSON.parse(leftover);
            if (evt && evt.type === 'final' && evt.result) finalResult = evt.result;
            else if (evt && typeof onEvent === 'function') onEvent(evt);
          } catch (_) {}
        }
        if (finalResult && typeof finalResult === 'object') {
          finishOk(finalResult);
        } else {
          finishErr(new Error('Stream ended without final payload'));
        }
      });
    });
    if (!timeoutMs || timeoutMs <= 0) req.setTimeout(0);
    req.on('error', (err) => {
      const code = err && err.code;
      const isPreConnect = !gotResponse && (code === 'ECONNREFUSED' || code === 'ENOENT');
      finishErr(err, { preConnect: isPreConnect });
    });
    req.on('timeout', () => {
      req.destroy();
      finishErr(new Error('Daemon stream timed out'));
    });
    req.write(postData);
    req.end();
  });
}

function callDaemonControlGet(endpoint, timeoutMs = 5000, _retriedAuth = false) {
  return new Promise((resolve, reject) => {
    const req = http.request({
      hostname: '127.0.0.1',
      port: 48198,
      path: endpoint,
      method: 'GET',
      headers: daemonRequestHeaders(),
      timeout: timeoutMs
    }, (res) => {
      let data = '';
      res.on('data', chunk => data += chunk);
      res.on('end', () => {
        if ((res.statusCode === 401 || res.statusCode === 403) && !_retriedAuth) {
          getBridgeToken(true);
          return callDaemonControlGet(endpoint, timeoutMs, true).then(resolve).catch(reject);
        }
        try {
          resolve(JSON.parse(data));
        } catch (e) {
          reject(e);
        }
      });
    });
    req.on('error', reject);
    req.on('timeout', () => {
      req.destroy();
      reject(new Error('Daemon request timed out'));
    });
    req.end();
  });
}

ipcMain.handle('get-available-models', async (event, opts) => {
  const forceRefresh = Boolean(opts && opts.refresh);
  const now = Date.now();
  if (lastKnownLoggedOut) {
    modelsCache = null;
    modelsCacheTime = 0;
  }
  if (!forceRefresh && !lastKnownLoggedOut && modelsCache && (now - modelsCacheTime < 30000)) {
    return modelsCache;
  }
  if (inFlightModelsPromise) {
    return inFlightModelsPromise;
  }

  inFlightModelsPromise = (async () => {
    try {
      await waitForDaemonReady(15000);
      // 1. In-process daemon control (< 1ms live query to Antigravity Language Server)
      try {
        const daemonRes = await callDaemonControl('/assistant/models', {}, 10000);
        if (daemonRes && daemonRes.loggedOut === true) {
          reconcileMainAuthCache(true);
          return daemonRes;
        }
        if (daemonRes && daemonRes.success && Array.isArray(daemonRes.allModels) && daemonRes.allModels.length > 0) {
          reconcileMainAuthCache(false, daemonRes.accountEmail);
          modelsCache = daemonRes;
          modelsCacheTime = Date.now();
          return daemonRes;
        }
      } catch (_) {}

      // 2. Standalone CLI worker query
      const workerRes = await new Promise((resolve) => {
        runBackendCommand('models', [], { timeout: 15000 }, (error, stdout) => {
          if (error || !stdout) return resolve(null);
          try {
            const res = parseBackendJson(stdout);
            return resolve(res);
          } catch (_) {
            return resolve(null);
          }
        });
      });

      if (workerRes && workerRes.loggedOut === true) {
        reconcileMainAuthCache(true);
        return workerRes;
      }

      if (workerRes && workerRes.success && Array.isArray(workerRes.allModels) && workerRes.allModels.length > 0) {
        reconcileMainAuthCache(false, workerRes.accountEmail);
        modelsCache = workerRes;
        modelsCacheTime = Date.now();
        return workerRes;
      }

      // 3. Offline fallback ONLY when signed in AND matching current account email
      const modelsCacheFile = path.join(DATA_DIR, 'models_cache.json');
      if (!lastKnownLoggedOut && fs.existsSync(modelsCacheFile)) {
        try {
          const cachedModels = JSON.parse(fs.readFileSync(modelsCacheFile, 'utf-8'));
          const cachedEmail = String(cachedModels.accountEmail || '').trim().toLowerCase();
          const emailOk = !lastKnownAntigravityEmail || !cachedEmail || cachedEmail === lastKnownAntigravityEmail;
          if (emailOk && cachedModels && cachedModels.success && (cachedModels.catalogVersion || 1) >= 2 && Array.isArray(cachedModels.allModels) && cachedModels.allModels.length > 0) {
            modelsCache = { ...cachedModels, cached: true };
            modelsCacheTime = Date.now();
            return modelsCache;
          }
        } catch (_) {}
      }

      return workerRes || { success: false, authenticated: !lastKnownLoggedOut, loggedOut: lastKnownLoggedOut, primaryModels: [], allModels: [], error: 'Failed to load models from Antigravity' };
    } finally {
      inFlightModelsPromise = null;
    }
  })();

  return inFlightModelsPromise;
});

// ===========================================================================
// Desktop Gemini Assistant & System Controls Handlers
// ===========================================================================
function resolveAuthorizedOverlayWindow(event) {
  try {
    const sender = event && event.sender;
    const url = String((event && event.senderFrame && event.senderFrame.url) || '');
    if (!sender || !url.startsWith('file://')) return null;
    if (assistantWindow && !assistantWindow.isDestroyed() && sender === assistantWindow.webContents) {
      return /\/assistant\.html(?:[?#]|$)/i.test(url) ? assistantWindow : null;
    }
    if (livetalkWindow && !livetalkWindow.isDestroyed() && sender === livetalkWindow.webContents) {
      return /\/livetalk\.html(?:[?#]|$)/i.test(url) ? livetalkWindow : null;
    }
  } catch (_) {}
  return null;
}

ipcMain.on('set-overlay-focusable-sync', (event, focusable) => {
  const win = resolveAuthorizedOverlayWindow(event);
  if (!win) {
    event.returnValue = false;
    return;
  }
  const flag = Boolean(focusable);
  try {
    win.setFocusable(flag);
    if (flag) win.focus();
    event.returnValue = true;
  } catch (_) {
    event.returnValue = false;
  }
});

ipcMain.handle('open-assistant', (event, opts) => {
  const wasReady = Boolean(assistantWindow && !assistantWindow.isDestroyed() && !assistantWindow.webContents.isLoading());
  showAssistantWindow(Boolean(opts && opts.focus));
  const convId = opts && opts.conversationId ? String(opts.conversationId) : '';
  if (convId && assistantWindow && !assistantWindow.isDestroyed()) {
    const dispatch = () => {
      try {
        if (assistantWindow && !assistantWindow.isDestroyed()) {
          assistantWindow.webContents.send('assistant-open-conversation', convId);
        }
      } catch (_) {}
    };
    if (wasReady) dispatch();
    else assistantWindow.webContents.once('did-finish-load', dispatch);
  }
  return { success: true };
});

ipcMain.handle('close-assistant', () => {
  stopActiveDictationOnWindowClose('assistant_close_button');
  hideAssistantWindow();
  return { success: true };
});

ipcMain.handle('open-livetalk', (event, opts) => {
  const autoStart = opts && opts.autoStart !== undefined ? Boolean(opts.autoStart) : true;
  showLiveTalkWindow(autoStart, opts || {});
  return { success: true };
});

ipcMain.handle('close-livetalk', async () => {
  hideLiveTalkWindow();
  return { success: true };
});

ipcMain.on('livetalk-mic-pcm', (event, pcmChunk) => {
  if (!livetalkWindow || livetalkWindow.isDestroyed() || event.sender !== livetalkWindow.webContents) {
    return;
  }
  if (liveTalkWsClient && liveTalkWsClient.connected && pcmChunk) {
    liveTalkWsClient.sendMicAudio(pcmChunk);
  }
});

ipcMain.handle('livetalk-start', async (event, opts) => {
  await waitForDaemonReady(12000).catch(() => {});
  startDaemonLiveTalkStream();
  const payload = {
    ...(opts || {}),
    client_audio: (opts && opts.client_audio === false) ? false : true,
  };
  if (payload.force_new) {
    stopDirectLiveTalkWs();
  }
  try {
    const res = await callDaemonControl('/livetalk/start', payload, 15000);
    if (res && res.success && payload.client_audio && res.ws_url && res.ls_csrf) {
      connectDirectLiveTalkWs(res, Boolean(payload.force_new));
    } else if (!payload.client_audio) {
      stopDirectLiveTalkWs();
    }
    return sanitizeLiveTalkRelayPayload(res);
  } catch (err) {
    return { success: false, error: err.message };
  }
});

ipcMain.handle('livetalk-stop', async () => {
  stopDirectLiveTalkWs();
  try {
    return await callDaemonControl('/livetalk/stop', {}, 5000);
  } catch (err) {
    return { success: false, error: err.message };
  }
});

ipcMain.handle('livetalk-status', async () => {
  try {
    return sanitizeLiveTalkRelayPayload(await callDaemonControlGet('/livetalk/status', 3500));
  } catch (err) {
    return { success: false, active: false, state: 'idle', error: err.message };
  }
});

ipcMain.handle('livetalk-control', async (event, req) => {
  const action = String((req && req.action) || '').trim().toLowerCase();
  const allowed = new Set(['mute', 'speaker-mute', 'speed', 'voice', 'model', 'policy', 'text', 'new-chat', 'approval', 'toggle']);
  if (!allowed.has(action)) {
    return { success: false, error: 'Unsupported LiveTalk action' };
  }
  const reqPayload = { ...((req && req.payload) || {}) };
  if (action === 'new-chat' && reqPayload.client_audio === undefined) {
    reqPayload.client_audio = true;
  }
  if (action === 'new-chat') {
    stopDirectLiveTalkWs();
  }
  if (action === 'speed' && liveTalkWsClient && liveTalkWsClient.connected) {
    liveTalkWsClient.sendSettingsUpdate({ playbackSpeed: Number(reqPayload.speed || 1.0) });
  }
  try {
    const res = await callDaemonControl(`/livetalk/${action}`, reqPayload, 15000);
    if (res && res.success) {
      if (action === 'model' && liveTalkWsClient && liveTalkWsClient.connected && Number(res.plan_model_int) > 0) {
        liveTalkWsClient.sendSettingsUpdate({ planModel: Number(res.plan_model_int) });
      } else if (action === 'voice') {
        if (res.client_audio && res.ws_url && res.ls_csrf) {
          connectDirectLiveTalkWs(res, true);
        } else if (!res.client_audio) {
          stopDirectLiveTalkWs();
        }
      } else if (action === 'new-chat' && res.client_audio && res.ws_url && res.ls_csrf) {
        connectDirectLiveTalkWs(res, true);
      }
    }
    return sanitizeLiveTalkRelayPayload(res);
  } catch (err) {
    return { success: false, error: err.message };
  }
});

ipcMain.handle('resize-livetalk', async (event, size) => {
  if (livetalkWindow && !livetalkWindow.isDestroyed()) {
    const b = livetalkWindow.getBounds();
    const nextW = (size && size.width) ? Math.min(Math.max(Math.round(size.width), 420), 760) : b.width;
    const nextH = (size && size.height) ? Math.min(Math.max(Math.round(size.height), 150), 680) : b.height;
    livetalkWindow.setSize(nextW, nextH, true);
    saveLiveTalkBoundsSync();
    return { success: true, width: nextW, height: nextH };
  }
  return { success: false };
});

ipcMain.handle('set-livetalk-top', async (event, onTop) => {
  const flag = Boolean(onTop);
  try { updateConfigAtomic({ livetalk_always_on_top: flag }); } catch (_) {}
  if (livetalkWindow && !livetalkWindow.isDestroyed()) {
    try { livetalkWindow.setAlwaysOnTop(flag, flag ? 'screen-saver' : 'normal'); } catch (_) {}
  }
  return { success: true, always_on_top: flag };
});

ipcMain.handle('set-assistant-appearance', (event, partialCfg) => {
  try {
    const merged = { ...DEFAULT_APP_CONFIG, ...readMainConfigSync(), ...(partialCfg || {}) };
    applyAssistantWindowAppearance(merged);
    return { success: true };
  } catch (err) {
    return { success: false, error: err.message };
  }
});

ipcMain.handle('preview-pill', async (event, opts) => {
  try {
    const duration = Number((opts && opts.duration) || 3.5);
    return await callDaemonControl('/pill/preview', { duration }, 2500);
  } catch (err) {
    return { success: false, error: err.message };
  }
});

ipcMain.handle('toggle-assistant', () => {
  toggleAssistantWindow();
  return { success: true };
});

ipcMain.handle('open-dashboard', (event, opts) => {
  const wasReady = Boolean(mainWindow && !mainWindow.isDestroyed() && !mainWindow.webContents.isLoading());
  showMainWindow();
  const targetView = opts && opts.view ? String(opts.view) : 'dictations';
  const convId = opts && opts.conversationId ? String(opts.conversationId) : '';
  if (mainWindow && !mainWindow.isDestroyed()) {
    const dispatch = () => {
      try {
        if (mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.webContents.send('open-dashboard-view', convId ? { view: targetView, conversationId: convId } : targetView);
        }
      } catch (_) {}
    };
    if (wasReady) dispatch();
    else mainWindow.webContents.once('did-finish-load', dispatch);
  }
  return { success: true };
});

ipcMain.handle('get-daemon-status', async () => {
  const agLocal = await detectAntigravityInstallation();
  try {
    const res = await callDaemonControlGet('/status', 1500);
    if (res && typeof res === 'object') {
      reconcileMainAuthCache(res.antigravity_logged_out === true, res.antigravity_email);
      return {
        success: true,
        online: true,
        ...res,
        antigravity_installed: Boolean(res.antigravity_installed || res.ls_connected || agLocal.installed),
        antigravity_authenticated: Boolean(res.antigravity_authenticated && !res.antigravity_logged_out),
        antigravity_logged_out: Boolean(res.antigravity_logged_out),
        antigravity_email: res.antigravity_email || '',
        antigravity_name: res.antigravity_name || '',
        antigravity_download_url: res.antigravity_download_url || ANTIGRAVITY_DOWNLOAD_URL,
        antigravity_website_url: res.antigravity_website_url || ANTIGRAVITY_WEBSITE_URL,
      };
    }
  } catch (_) {}
  return {
    success: true,
    online: false,
    status: 'offline',
    ls_connected: false,
    antigravity_installed: agLocal.installed,
    antigravity_authenticated: !lastKnownLoggedOut,
    antigravity_logged_out: lastKnownLoggedOut,
    antigravity_email: '',
    antigravity_name: '',
    antigravity_source: agLocal.source,
    antigravity_download_url: ANTIGRAVITY_DOWNLOAD_URL,
    antigravity_website_url: ANTIGRAVITY_WEBSITE_URL,
  };
});

ipcMain.handle('get-antigravity-status', async (event, opts) => {
  const refresh = Boolean(opts && opts.refresh);
  const localInfo = await detectAntigravityInstallation({ refresh });
  let daemonStatus = null;
  try {
    daemonStatus = await callDaemonControlGet('/status', 1200);
  } catch (_) {}

  if (daemonStatus && typeof daemonStatus === 'object') {
    reconcileMainAuthCache(daemonStatus.antigravity_logged_out === true, daemonStatus.antigravity_email);
  }

  const basePayload = {
    success: true,
    ...localInfo,
    authenticated: daemonStatus ? Boolean(daemonStatus.antigravity_authenticated && !daemonStatus.antigravity_logged_out) : !lastKnownLoggedOut,
    loggedOut: daemonStatus ? Boolean(daemonStatus.antigravity_logged_out) : lastKnownLoggedOut,
    email: (daemonStatus && daemonStatus.antigravity_email) || '',
    name: (daemonStatus && daemonStatus.antigravity_name) || '',
  };

  if (localInfo.installed) {
    return basePayload;
  }
  try {
    const daemonAg = await callDaemonControlGet('/antigravity-status', 1500);
    if (daemonAg && typeof daemonAg === 'object') {
      return {
        ...basePayload,
        ...daemonAg,
        installed: Boolean(daemonAg.installed || localInfo.installed),
        downloadUrl: ANTIGRAVITY_DOWNLOAD_URL,
        websiteUrl: ANTIGRAVITY_WEBSITE_URL,
      };
    }
  } catch (_) {}
  return basePayload;
});

ipcMain.handle('open-external-url', async (event, rawUrl) => {
  const target = String(rawUrl || '').trim();
  const isHttp = target.startsWith('https://') || target.startsWith('http://');
  const isMicPrivacy = target === 'ms-settings:privacy-microphone';
  if (!target || (!isHttp && !isMicPrivacy)) {
    return { success: false, error: 'Unsupported URL scheme' };
  }
  try {
    await shell.openExternal(target);
    return { success: true, url: target };
  } catch (e) {
    return { success: false, error: e.message };
  }
});

ipcMain.handle('open-artifact-file', async (event, rawTarget) => {
  return await openArtifactPreviewWindow(rawTarget);
});

ipcMain.handle('open-artifact-external', async (event, rawTarget) => {
  const filePath = resolveArtifactFilePath(rawTarget);
  if (!filePath) return { success: false, error: 'File not found' };
  const ext = path.extname(filePath).replace(/^\./, '').toLowerCase();
  if (BLOCKED_EXTERNAL_EXEC_EXTS.has(ext)) {
    shell.showItemInFolder(filePath);
    return { success: true, revealed: filePath };
  }
  const err = await shell.openPath(filePath);
  return { success: !err, error: err || null };
});

ipcMain.handle('show-artifact-in-folder', async (event, rawTarget) => {
  const filePath = resolveArtifactFilePath(rawTarget);
  if (!filePath) return { success: false, error: 'File not found' };
  shell.showItemInFolder(filePath);
  return { success: true };
});

ipcMain.handle('close-artifact-window', () => {
  if (artifactPreviewWindow && !artifactPreviewWindow.isDestroyed()) {
    artifactPreviewWindow.close();
  }
  return { success: true };
});

async function launchAntigravityDesktopApp() {
  try {
    const info = await detectAntigravityInstallation({ refresh: false });
    const exeTarget = info && (info.appPath || info.cliPath);
    if (exeTarget && fs.existsSync(exeTarget)) {
      const openErr = await shell.openPath(exeTarget);
      if (!openErr) return { success: true, launched: exeTarget };
    }
  } catch (_) {}
  try {
    const daemonRes = await callDaemonControl('/open-antigravity', {}, 2500);
    if (daemonRes && daemonRes.success) return daemonRes;
  } catch (_) {}
  try {
    await shell.openExternal('antigravity://');
    return { success: true, launched: 'antigravity://' };
  } catch (_) {}
  await shell.openExternal(ANTIGRAVITY_DOWNLOAD_URL);
  return { success: false, fallbackUrl: ANTIGRAVITY_DOWNLOAD_URL };
}

ipcMain.handle('open-antigravity-app', async () => {
  return launchAntigravityDesktopApp();
});

function isSafeHttpsOAuthUrl(rawUrl) {
  try {
    const s = String(rawUrl || '').trim();
    if (!s || /[\r\n\t ]/.test(s) || s.length > 4096) return false;
    const u = new URL(s);
    return u.protocol === 'https:' && Boolean(u.hostname);
  } catch (_) {
    return false;
  }
}

ipcMain.handle('antigravity-login-start', async (event, opts) => {
  try {
    await waitForDaemonReady(15000);
    const payload = { use_auth_code: Boolean(opts && opts.useAuthCode) };
    const res = await callDaemonControl('/auth/login/start', payload, 15000);
    if (res && res.phase === 'success') {
      reconcileMainAuthCache(false, res.email);
      quotaCache = null;
      quotaCacheTime = 0;
      modelsCache = null;
      modelsCacheTime = 0;
    } else if (res && res.authUrl && isSafeHttpsOAuthUrl(res.authUrl) && !(opts && opts.skipOpenBrowser)) {
      try {
        await shell.openExternal(res.authUrl);
      } catch (_) {}
    }
    return res || { success: false, phase: 'error', error: 'Failed to start sign-in.' };
  } catch (err) {
    return { success: false, phase: 'error', error: err.message || 'Sign-in service unavailable.' };
  }
});

ipcMain.handle('antigravity-login-status', async () => {
  try {
    const res = await callDaemonControlGet('/auth/login/status', 3500);
    if (res && res.phase === 'success') {
      reconcileMainAuthCache(false, res.email);
      quotaCache = null;
      quotaCacheTime = 0;
      modelsCache = null;
      modelsCacheTime = 0;
    }
    return res || { success: false, active: false, phase: 'idle' };
  } catch (err) {
    return { success: false, active: false, phase: 'idle', error: err.message };
  }
});

ipcMain.handle('antigravity-login-code-mode', async () => {
  try {
    const res = await callDaemonControl('/auth/login/auth-code-mode', {}, 6000);
    return res || { success: false, error: 'Could not switch to auth code mode.' };
  } catch (err) {
    return { success: false, error: err.message };
  }
});

ipcMain.handle('antigravity-login-submit-code', async (event, rawCode) => {
  try {
    const code = String(rawCode || '').trim();
    if (!code) return { success: false, accepted: false, error: 'Paste the authorization code first.' };
    const res = await callDaemonControl('/auth/login/code', { code }, 15000);
    if (res && res.phase === 'success') {
      reconcileMainAuthCache(false, res.email);
      quotaCache = null;
      quotaCacheTime = 0;
      modelsCache = null;
      modelsCacheTime = 0;
    }
    return res || { success: false, accepted: false, error: 'Code submission failed.' };
  } catch (err) {
    return { success: false, accepted: false, error: err.message };
  }
});

ipcMain.handle('antigravity-login-cancel', async () => {
  try {
    const res = await callDaemonControl('/auth/login/cancel', {}, 4000);
    return res || { success: true, active: false, phase: 'canceled' };
  } catch (err) {
    return { success: false, active: false, phase: 'idle', error: err.message };
  }
});

async function callDaemonOrCli(daemonEndpoint, cliSubcmd, params = {}, timeoutMs = 30000) {
  try {
    const daemonRes = await callDaemonControl(daemonEndpoint, params, timeoutMs);
    if (daemonRes && typeof daemonRes === 'object' && ('success' in daemonRes)) {
      return daemonRes;
    }
  } catch (daemonErr) {
    console.warn(`[Main] Daemon ${daemonEndpoint} unreachable, using backend runner:`, daemonErr.message);
  }

  return new Promise((resolve) => {
    const payload = JSON.stringify(params || {});
    let cliArgs = [payload];
    let tmpPayloadFile = null;
    if (Buffer.byteLength(payload, 'utf8') > 12000) {
      try {
        tmpPayloadFile = path.join(os.tmpdir(), `agflow_${cliSubcmd}_${Date.now()}_${Math.random().toString(36).slice(2)}.json`);
        fs.writeFileSync(tmpPayloadFile, payload, 'utf-8');
        cliArgs = ['--payload-file', tmpPayloadFile];
      } catch (_) {
        tmpPayloadFile = null;
      }
    }
    runBackendCommand(cliSubcmd, cliArgs, { maxBuffer: 15 * 1024 * 1024, timeout: timeoutMs }, (error, stdout, stderr) => {
      if (tmpPayloadFile) {
        try { fs.unlinkSync(tmpPayloadFile); } catch (_) {}
      }
      if (error) {
        return resolve({ success: false, error: stderr || error.message });
      }
      try {
        resolve(parseBackendJson(stdout));
      } catch (parseErr) {
        resolve({ success: false, error: `Invalid response for ${cliSubcmd}: ${stdout}` });
      }
    });
  });
}

function resolveConfiguredCommandTimeoutMs() {
  try {
    const cfg = readMainConfigSync();
    const rawSec = Number(cfg && cfg.command_timeout_seconds !== undefined ? cfg.command_timeout_seconds : 0);
    if (!Number.isFinite(rawSec) || rawSec <= 0) return 0; // 0 = Unlimited (no timeout)
    return Math.max(5000, rawSec * 1000);
  } catch (_) {
    return 0;
  }
}

ipcMain.handle('query-assistant', async (event, params) => {
  const { streamId, ...cleanParams } = params || {};
  const cmdMs = resolveConfiguredCommandTimeoutMs();
  const streamTimeoutMs = cmdMs > 0 ? cmdMs + 60000 : 0;
  if (streamId) {
    try {
      const streamed = await callDaemonStream('/assistant/query-stream', cleanParams, (evt) => {
        try { event.sender.send('assistant-stream-event', { streamId, ...evt }); } catch (_) {}
      }, streamTimeoutMs);
      if (streamed && typeof streamed === 'object' && ('success' in streamed)) {
        sendToAllWindows('conversations-updated', { conversation_id: streamed.conversation_id || cleanParams.conversation_id || '' });
        return streamed;
      }
      return { success: false, error: 'Assistant stream returned an invalid payload.' };
    } catch (err) {
      if (!err || !err.canFallback || err.receivedData) {
        return { success: false, error: (err && err.message) || 'Assistant stream interrupted.' };
      }
    }
  }
  const fallbackRes = await callDaemonOrCli('/assistant/query', 'query', cleanParams, streamTimeoutMs);
  if (fallbackRes && typeof fallbackRes === 'object' && ('success' in fallbackRes)) {
    sendToAllWindows('conversations-updated', { conversation_id: fallbackRes.conversation_id || cleanParams.conversation_id || '' });
  }
  return fallbackRes;
});

ipcMain.handle('resolve-assistant-approval', async (event, params) => {
  const { streamId, ...cleanParams } = params || {};
  const cmdMs = resolveConfiguredCommandTimeoutMs();
  const streamTimeoutMs = cmdMs > 0 ? cmdMs + 60000 : 0;
  if (streamId) {
    try {
      const streamed = await callDaemonStream('/assistant/approval/resolve-stream', cleanParams, (evt) => {
        try { event.sender.send('assistant-stream-event', { streamId, ...evt }); } catch (_) {}
      }, streamTimeoutMs);
      if (streamed && typeof streamed === 'object' && ('success' in streamed)) {
        sendToAllWindows('conversations-updated', { conversation_id: streamed.conversation_id || '' });
        return streamed;
      }
      return { success: false, error: 'Approval stream returned an invalid payload.' };
    } catch (err) {
      if (!err || !err.canFallback || err.receivedData) {
        return { success: false, error: (err && err.message) || 'Approval stream interrupted.' };
      }
    }
  }
  const fallbackApr = await callDaemonOrCli('/assistant/approval/resolve', 'approval-resolve', cleanParams, streamTimeoutMs);
  sendToAllWindows('conversations-updated', { conversation_id: (fallbackApr && fallbackApr.conversation_id) || '' });
  return fallbackApr;
});

ipcMain.handle('get-assistant-conversations', async (event, params) => {
  return await callDaemonOrCli('/assistant/conversations/list', 'conversations-list', params || {}, 10000);
});

ipcMain.handle('get-assistant-conversation', async (event, params) => {
  const payload = typeof params === 'string' ? { conversation_id: params } : (params || {});
  return await callDaemonOrCli('/assistant/conversations/get', 'conversation-get', payload, 15000);
});

ipcMain.handle('rename-assistant-conversation', async (event, params) => {
  return await callDaemonOrCli('/assistant/conversations/rename', 'conversation-rename', params || {}, 8000);
});

ipcMain.handle('pin-assistant-conversation', async (event, params) => {
  return await callDaemonOrCli('/assistant/conversations/pin', 'conversation-pin', params || {}, 8000);
});

ipcMain.handle('delete-assistant-conversation', async (event, params) => {
  const payload = typeof params === 'string' ? { conversation_id: params } : (params || {});
  return await callDaemonOrCli('/assistant/conversations/delete', 'conversation-delete', payload, 10000);
});

ipcMain.handle('clear-assistant-conversations', async () => {
  return await callDaemonOrCli('/assistant/conversations/clear', 'conversations-clear', {}, 10000);
});

ipcMain.handle('pick-assistant-image', async () => {
  try {
    const targetWin = (assistantWindow && !assistantWindow.isDestroyed()) ? assistantWindow : mainWindow;
    const picked = await dialog.showOpenDialog(targetWin || undefined, {
      title: 'Attach Image to AntigravityFlow AI',
      properties: ['openFile'],
      filters: [
        { name: 'Images', extensions: ['png', 'jpg', 'jpeg', 'webp', 'gif', 'bmp'] }
      ]
    });
    if (picked.canceled || !picked.filePaths || !picked.filePaths.length) {
      return { success: false, canceled: true };
    }
    const fpath = picked.filePaths[0];
    const img = nativeImage.createFromPath(fpath);
    if (!img || img.isEmpty()) {
      return { success: false, error: 'Selected file could not be read as an image.' };
    }
    const size = img.getSize();
    return {
      success: true,
      data_url: img.toDataURL(),
      width: size.width,
      height: size.height,
      label: path.basename(fpath)
    };
  } catch (err) {
    return { success: false, error: err.message };
  }
});

ipcMain.handle('execute-system-command', async (event, payload) => {
  const cleanCmd = (typeof payload === 'string' ? payload : (payload && payload.command ? String(payload.command) : '')).trim();
  const shellType = (typeof payload === 'object' && payload && payload.shell) ? String(payload.shell).toLowerCase() : 'powershell';
  if (!cleanCmd) {
    return { success: false, stdout: '', stderr: 'Empty command', exit_code: 1, duration: '0.00', command: '', shell: shellType };
  }
  const execTimeoutMs = resolveConfiguredCommandTimeoutMs();
  try {
    const daemonRes = await callDaemonControl('/assistant/exec', { command: cleanCmd, shell: shellType }, execTimeoutMs > 0 ? execTimeoutMs + 5000 : 0);
    if (daemonRes && typeof daemonRes === 'object' && ('success' in daemonRes)) {
      return daemonRes;
    }
  } catch (_) {}
  // Check user execution policy in Settings (fail closed when daemon is unreachable)
  try {
    if (!fs.existsSync(CONFIG_PATH)) {
      return {
        success: false,
        stdout: '',
        stderr: 'System command execution blocked while daemon is unavailable (execution policy could not be verified).',
        exit_code: -1,
        duration: '0.00',
        command: cleanCmd,
        shell: shellType
      };
    }
    const cfg = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf-8') || '{}') || {};
    const execMode = String(cfg.ai_execution_mode || '').toLowerCase();
    if (cfg.enable_system_commands === false || execMode !== 'unrestricted') {
      return {
        success: false,
        stdout: '',
        stderr: 'System command execution is blocked while daemon is unavailable under current execution policy (requires Unrestricted mode).',
        exit_code: -1,
        duration: '0.00',
        command: cleanCmd,
        shell: shellType
      };
    }
  } catch (err) {
    return {
      success: false,
      stdout: '',
      stderr: `Unable to verify execution policy: ${err.message}`,
      exit_code: -1,
      duration: '0.00',
      command: cleanCmd,
      shell: shellType
    };
  }

  // Direct hidden execution via Node.js (zero console window popup)
  return new Promise((resolve) => {
    const start = Date.now();
    let bin = 'powershell.exe';
    let args = ['-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass', '-Command', cleanCmd];
    if (shellType === 'cmd' || shellType === 'bat') {
      bin = 'cmd.exe';
      args = ['/d', '/c', cleanCmd];
    } else if (shellType === 'python' || shellType === 'py') {
      bin = getPythonExecutable(true);
      args = ['-c', cleanCmd];
    }
    const execOpts = { windowsHide: true, maxBuffer: 15 * 1024 * 1024 };
    if (execTimeoutMs > 0) execOpts.timeout = execTimeoutMs;
    execFile(bin, args, execOpts, (error, stdout, stderr) => {
      const dur = ((Date.now() - start) / 1000).toFixed(2);
      resolve({
        success: !error,
        stdout: (stdout || '').trim(),
        stderr: (stderr || (error ? error.message : '')).trim(),
        exit_code: error ? (typeof error.code === 'number' ? error.code : 1) : 0,
        duration: dur,
        command: cleanCmd,
        shell: shellType
      });
    });
  });
});

ipcMain.handle('capture-screenshot', async () => {
  return await captureCleanScreenshot();
});

ipcMain.handle('write-clipboard-text', (event, text) => {
  try {
    const url = String((event && event.senderFrame && event.senderFrame.url) || '');
    if (url && !url.startsWith('file://')) {
      return { success: false, error: 'Blocked clipboard write from non-local frame.' };
    }
    clipboard.writeText(String(text ?? ''));
    return { success: true };
  } catch (err) {
    console.error('[Clipboard] Error writing text:', err);
    return { success: false, error: err && err.message ? err.message : 'Failed to copy text' };
  }
});

ipcMain.handle('read-clipboard-image', () => {
  try {
    const img = clipboard.readImage();
    if (!img.isEmpty()) {
      const size = img.getSize();
      return {
        success: true,
        data_url: img.toDataURL(),
        width: size.width,
        height: size.height
      };
    }
  } catch (err) {
    console.error('[Clipboard] Error reading image:', err);
  }
  return { success: false };
});

ipcMain.handle('paste-to-active-window', async (event, text) => {
  try {
    const daemonRes = await callDaemonControl('/assistant/paste', { text }, 2000);
    if (daemonRes && daemonRes.success) return daemonRes;
  } catch (_) {}
  return new Promise((resolve) => {
    const payload = JSON.stringify({ text: text });
    runBackendCommand('paste', [payload], (error, stdout, stderr) => {
      if (error) {
        return resolve({ success: false, error: stderr || error.message });
      }
      try {
        resolve(parseBackendJson(stdout));
      } catch (parseErr) {
        resolve({ success: false, error: `Invalid paste response: ${stdout}` });
      }
    });
  });
});

ipcMain.handle('resize-assistant', async (event, size) => {
  if (assistantWindow && !assistantWindow.isDestroyed()) {
    const bounds = assistantWindow.getBounds();
    const rawW = (size && size.width) ? Math.round(size.width) : bounds.width;
    const rawH = (size && size.height) ? Math.round(size.height) : bounds.height;
    const newW = Math.min(Math.max(rawW, 260), 1120);
    const newH = Math.min(Math.max(rawH, 260), 960);
    assistantWindow.setSize(newW, newH, true);
    saveAssistantBoundsSync();
    return { success: true, width: newW, height: newH };
  }
  return { success: false };
});

ipcMain.handle('get-assistant-bounds', async () => {
  if (assistantWindow && !assistantWindow.isDestroyed()) {
    return assistantWindow.getBounds();
  }
  return { width: 420, height: 500 };
});

ipcMain.handle('refine-prompt', async (event, params) => {
  try {
    const daemonRes = await callDaemonControl('/assistant/refine', params, 10000);
    if (daemonRes && typeof daemonRes === 'object' && ('success' in daemonRes)) return daemonRes;
  } catch (_) {}
  return new Promise((resolve) => {
    const payload = JSON.stringify(params || {});
    runBackendCommand('refine', [payload], { maxBuffer: 10 * 1024 * 1024 }, (error, stdout, stderr) => {
      if (error) return resolve({ success: false, refined_text: (params && params.text) || '' });
      try {
        resolve(parseBackendJson(stdout));
      } catch (parseErr) {
        resolve({ success: false, refined_text: (params && params.text) || '' });
      }
    });
  });
});

ipcMain.handle('web-search', async (event, query) => {
  try {
    const daemonRes = await callDaemonControl('/assistant/search', { query }, 10000);
    if (daemonRes && daemonRes.success) return daemonRes;
  } catch (_) {}
  return new Promise((resolve) => {
    const payload = JSON.stringify({ query: query });
    runBackendCommand('search', [payload], { maxBuffer: 10 * 1024 * 1024 }, (error, stdout, stderr) => {
      if (error) return resolve({ success: false, results: [] });
      try {
        resolve(parseBackendJson(stdout));
      } catch (parseErr) {
        resolve({ success: false, results: [] });
      }
    });
  });
});

ipcMain.handle('trigger-dictation', async (event, params) => {
  try {
    const action = (params && params.action) || 'toggle';
    const sessionType = (params && params.session_type) || 'ai';
    const mode = params && params.mode ? String(params.mode) : undefined;
    const payload = { action, session_type: sessionType };
    if (mode) payload.mode = mode;
    const res = await callDaemonControl('/dictation/trigger', payload, 3000);
    if (res && typeof res.recording === 'boolean') {
      isDaemonRecording = res.recording;
      activeRecordingSessionType = res.recording ? sessionType : 'idle';
    }
    return res;
  } catch (_) {
    return { success: false, error: 'Daemon not reachable' };
  }
});

ipcMain.handle('undo-last-paste', async () => {
  try {
    return await callDaemonControl('/dictation/undo-last', {}, 2500);
  } catch (_) {
    return { success: false, error: 'Daemon not reachable' };
  }
});

ipcMain.handle('start-mic-test', async (event, opts) => {
  try {
    const duration = Number((opts && opts.duration) || 20.0);
    const payload = { duration };
    if (opts && typeof opts.device === 'string') {
      payload.device = opts.device;
    }
    ensureDaemonRunning();
    await waitForDaemonReady(4000);
    return await callDaemonControl('/audio/mic-test/start', payload, 6000);
  } catch (err) {
    return {
      success: false,
      ok: false,
      error: (err && err.message) ? `Daemon not reachable: ${err.message}` : 'Daemon not reachable',
    };
  }
});

ipcMain.handle('stop-mic-test', async () => {
  try {
    return await callDaemonControl('/audio/mic-test/stop', {}, 2000);
  } catch (_) {
    return { success: false, error: 'Daemon not reachable' };
  }
});

ipcMain.handle('get-system-theme', () => {
  return {
    shouldUseDarkColors: nativeTheme.shouldUseDarkColors,
    themeSource: nativeTheme.themeSource
  };
});

// App Metadata, Software Updates & Maintenance Handlers
ipcMain.handle('get-app-version', () => {
  let version = app.getVersion();
  try {
    const pkg = require('./package.json');
    if (pkg && pkg.version) version = pkg.version;
  } catch (_) {}
  return {
    version,
    isPackaged: app.isPackaged,
    arch: process.arch,
    platform: process.platform,
    dataDir: DATA_DIR,
    display: getPrimaryDisplayMeta(),
  };
});

ipcMain.handle('get-update-state', () => {
  return appUpdater ? appUpdater.getState() : { status: 'idle', currentVersion: app.getVersion() };
});

ipcMain.handle('check-for-updates', async (event, opts) => {
  if (!appUpdater) return { status: 'error', error: 'Updater not initialized' };
  return await appUpdater.checkForUpdates({ manual: true, ...(opts || {}) });
});

ipcMain.handle('download-update', async () => {
  if (!appUpdater) return { status: 'error', error: 'Updater not initialized' };
  return await appUpdater.downloadUpdate();
});

ipcMain.handle('cancel-update-download', () => {
  if (!appUpdater) return { status: 'idle' };
  return appUpdater.cancelDownload();
});

ipcMain.handle('install-update', async (event, opts) => {
  if (!appUpdater) return { success: false, error: 'Updater not initialized' };
  return await appUpdater.installUpdate(opts || {});
});

ipcMain.handle('skip-update-version', (event, version) => {
  if (!appUpdater) return { status: 'idle' };
  return appUpdater.skipVersion(version);
});

ipcMain.handle('open-update-center', () => {
  focusMainWindowAndOpenUpdates(appUpdater ? appUpdater.getState() : null);
  return { success: true };
});

ipcMain.handle('get-audio-input-devices', async (event, opts) => {
  const forceRefresh = Boolean(opts && opts.refresh);
  const endpoint = forceRefresh ? '/assistant/audio-devices?refresh=1' : '/assistant/audio-devices';
  ensureDaemonRunning();
  try {
    const ready = await waitForDaemonReady(forceRefresh ? 8000 : 12000);
    if (ready) {
      const res = await callDaemonControlGet(endpoint, 5000);
      if (res && res.success && Array.isArray(res.devices)) return res;
    }
  } catch (_) {}
  return new Promise((resolve) => {
    runBackendCommand('audio-devices', forceRefresh ? ['--refresh'] : [], { timeout: 10000 }, (error, stdout, stderr) => {
      if (error) return resolve({ success: false, devices: [], error: stderr || error.message });
      try {
        const parsed = parseBackendJson(stdout);
        if (parsed && parsed.success && Array.isArray(parsed.devices)) return resolve(parsed);
      } catch (_) {}
      resolve({ success: false, devices: [], error: 'Unable to enumerate audio input devices' });
    });
  });
});

ipcMain.handle('cleanup-audio-vault', async (event, opts) => {
  const payload = (opts && typeof opts === 'object') ? opts : {};
  try {
    const daemonRes = await callDaemonControl('/assistant/vault/cleanup', payload, 15000);
    if (daemonRes && daemonRes.success) return daemonRes;
  } catch (_) {}
  return new Promise((resolve) => {
    runBackendCommand('vault-cleanup', [JSON.stringify(payload)], { timeout: 15000 }, (error, stdout, stderr) => {
      if (error) return resolve({ success: false, error: stderr || error.message });
      try {
        resolve(parseBackendJson(stdout));
      } catch (_) {
        resolve({ success: false, error: 'Invalid cleanup response' });
      }
    });
  });
});

async function runVaultCommand(endpoint, cliCmd, opts, timeoutMs = 15000) {
  const payload = (opts && typeof opts === 'object') ? opts : {};
  try {
    const daemonRes = await callDaemonControl(endpoint, payload, timeoutMs);
    if (daemonRes && typeof daemonRes === 'object' && ('success' in daemonRes)) return daemonRes;
  } catch (_) {}
  return new Promise((resolve) => {
    runBackendCommand(cliCmd, [JSON.stringify(payload)], { timeout: timeoutMs }, (error, stdout, stderr) => {
      if (error) return resolve({ success: false, error: stderr || error.message });
      try {
        resolve(parseBackendJson(stdout));
      } catch (_) {
        resolve({ success: false, error: `Invalid ${cliCmd} response` });
      }
    });
  });
}

ipcMain.handle('get-storage-stats', async () => runVaultCommand('/assistant/storage/stats', 'storage-stats', {}, 10000));
ipcMain.handle('delete-all-recordings', async (event, opts) => runVaultCommand('/assistant/storage/delete-recordings', 'storage-delete-recordings', opts, 20000));
ipcMain.handle('delete-all-assistant-media', async () => runVaultCommand('/assistant/storage/delete-media', 'storage-delete-media', {}, 15000));
ipcMain.handle('apply-history-retention', async (event, opts) => runVaultCommand('/assistant/retention/apply', 'retention-apply', opts, 20000));

ipcMain.handle('open-data-folder', async () => {
  try {
    if (!fs.existsSync(DATA_DIR)) fs.mkdirSync(DATA_DIR, { recursive: true });
    const err = await shell.openPath(DATA_DIR);
    return { success: !err, error: err || null };
  } catch (e) {
    return { success: false, error: e.message };
  }
});

ipcMain.handle('open-logs-folder', async () => {
  try {
    const stdoutLog = path.join(DATA_DIR, 'daemon_stdout.log');
    const uiCrashLog = path.join(DATA_DIR, 'ui_crash.log');
    const target = fs.existsSync(stdoutLog) ? stdoutLog : (fs.existsSync(uiCrashLog) ? uiCrashLog : DATA_DIR);
    const err = await shell.openPath(target);
    return { success: !err, error: err || null };
  } catch (e) {
    return { success: false, error: e.message };
  }
});

ipcMain.handle('export-settings-bundle', async () => {
  try {
    const parentWin = (mainWindow && !mainWindow.isDestroyed()) ? mainWindow : undefined;
    const stamp = new Date().toISOString().slice(0, 10);
    const dlg = await dialog.showSaveDialog(parentWin, {
      title: 'Export AntigravityFlow Settings & Vocabulary Backup',
      defaultPath: `AntigravityFlow-Backup-${stamp}.json`,
      filters: [{ name: 'JSON Backup', extensions: ['json'] }]
    });
    if (dlg.canceled || !dlg.filePath) return { success: false, canceled: true };

    const cfg = { ...DEFAULT_APP_CONFIG, ...readMainConfigSync() };
    let vocab = {};
    if (fs.existsSync(VOCAB_PATH)) {
      try { vocab = JSON.parse(fs.readFileSync(VOCAB_PATH, 'utf-8') || '{}'); } catch (_) {}
    }
    let macros = [];
    try {
      const macroRes = await callDaemonControl('/assistant/macros', {}, 2500);
      if (macroRes && macroRes.success && Array.isArray(macroRes.data)) macros = macroRes.data;
    } catch (_) {}

    const bundle = {
      format: 'antigravityflow-backup-v1',
      exported_at: new Date().toISOString(),
      app_version: app.getVersion(),
      config: cfg,
      vocabulary: vocab,
      macros,
    };
    writeFileAtomicSync(dlg.filePath, JSON.stringify(bundle, null, 2));
    return { success: true, filePath: dlg.filePath };
  } catch (e) {
    return { success: false, error: e.message };
  }
});

function redactDiagText(raw) {
  return String(raw || '')
    .replace(/(authorization\s*:\s*bearer\s+)[A-Za-z0-9._\-+/=]{12,}/gi, '$1[REDACTED]')
    .replace(/(x-(?:codeium-csrf|antigravityflow)-token\s*[:=]\s*)[A-Za-z0-9._\-+/=]{8,}/gi, '$1[REDACTED]')
    .replace(/\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}\b/g, '[REDACTED_JWT]')
    .replace(/\b(?:sk-(?:proj-|ant-)?|ghp_|gho_|github_pat_|AIza|AKIA)[A-Za-z0-9_-]{14,}\b/g, '[REDACTED_KEY]')
    .replace(/\b([A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|API_KEY|AUTH_TOKEN|PRIVATE_KEY|ACCESS_TOKEN|ACCESS_KEY))\s*=\s*(["']?)([^\s"'`\r\n]{6,})\2/gi, '$1=[REDACTED]')
    .replace(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, '[REDACTED_EMAIL]');
}

ipcMain.handle('export-transcripts', async (event, opts) => {
  try {
    const fmt = (opts && opts.format === 'md') ? 'md' : 'csv';
    const parentWin = (mainWindow && !mainWindow.isDestroyed()) ? mainWindow : undefined;
    const stamp = new Date().toISOString().slice(0, 10);
    const dlg = await dialog.showSaveDialog(parentWin, {
      title: `Export Dictations as ${fmt.toUpperCase()}`,
      defaultPath: `AntigravityFlow-Transcripts-${stamp}.${fmt}`,
      filters: [
        fmt === 'md'
          ? { name: 'Markdown Document', extensions: ['md'] }
          : { name: 'CSV Spreadsheet', extensions: ['csv'] }
      ]
    });
    if (dlg.canceled || !dlg.filePath) return { success: false, canceled: true };

    let items = [];
    try {
      const dRes = await callDaemonControl('/assistant/history', {}, 5000);
      if (dRes && dRes.success && Array.isArray(dRes.data)) items = dRes.data;
    } catch (_) {}

    let outStr = '';
    if (fmt === 'md') {
      const lines = [`# AntigravityFlow Transcript Export (${stamp})`, '', `Total entries: ${items.length}`, ''];
      for (const it of items) {
        lines.push(`## ${it.timestamp || ''} — ${it.app_name || 'Desktop'} (${it.session_type || 'dictate'})`);
        if (it.window_title) lines.push(`*Window: ${it.window_title}*`);
        lines.push('', String(it.text || '').trim(), '');
      }
      outStr = lines.join('\n');
    } else {
      const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
      const rows = [['id', 'timestamp', 'session_type', 'app_name', 'window_title', 'duration_seconds', 'word_count', 'wpm', 'category', 'text'].map(esc).join(',')];
      for (const it of items) {
        rows.push([it.id, it.timestamp, it.session_type, it.app_name, it.window_title, it.duration_seconds, it.word_count, it.wpm, it.category, it.text].map(esc).join(','));
      }
      outStr = '\uFEFF' + rows.join('\r\n');
    }
    writeFileAtomicSync(dlg.filePath, outStr);
    return { success: true, filePath: dlg.filePath, count: items.length };
  } catch (e) {
    return { success: false, error: e.message };
  }
});

ipcMain.handle('export-diagnostics-bundle', async () => {
  const osMod = require('os');
  const stageDir = fs.mkdtempSync(path.join(osMod.tmpdir(), 'agf-diag-'));
  try {
    const parentWin = (mainWindow && !mainWindow.isDestroyed()) ? mainWindow : undefined;
    const stamp = new Date().toISOString().slice(0, 10);
    const dlg = await dialog.showSaveDialog(parentWin, {
      title: 'Export Redacted Diagnostics Bundle',
      defaultPath: `AntigravityFlow-Diagnostics-${stamp}.zip`,
      filters: [{ name: 'ZIP Archive', extensions: ['zip'] }]
    });
    if (dlg.canceled || !dlg.filePath) return { success: false, canceled: true };

    const cfgCopy = { ...DEFAULT_APP_CONFIG, ...readMainConfigSync() };
    delete cfgCopy.user_name;
    delete cfgCopy.ai_system_prompt;
    delete cfgCopy.ai_custom_prompt;
    delete cfgCopy.ai_assistant_system_prompt;
    delete cfgCopy.ai_assistant_custom_prompt;
    delete cfgCopy.ai_flow_presets;
    delete cfgCopy.ai_assistant_presets;
    delete cfgCopy.assistant_pinned_prompts;

    let daemonStatus = null;
    let audioDevs = null;
    try { daemonStatus = await callDaemonControlGet('/status', 1500); } catch (_) {}
    try { audioDevs = await callDaemonControlGet('/assistant/audio-devices?refresh=0', 1800); } catch (_) {}

    const summary = {
      generated_at: new Date().toISOString(),
      app_version: app.getVersion(),
      electron: process.versions.electron,
      node: process.versions.node,
      arch: process.arch,
      platform: process.platform,
      os_release: osMod.release(),
      daemon_status: daemonStatus ? JSON.parse(redactDiagText(JSON.stringify(daemonStatus))) : null,
      audio_devices: audioDevs ? JSON.parse(redactDiagText(JSON.stringify(audioDevs))) : null,
      sanitized_config: JSON.parse(redactDiagText(JSON.stringify(cfgCopy))),
    };
    fs.writeFileSync(path.join(stageDir, 'diagnostics_summary.json'), JSON.stringify(summary, null, 2), 'utf-8');

    for (const logName of ['daemon_stdout.log', 'daemon_crash.log', 'ui_crash.log']) {
      const lp = path.join(DATA_DIR, logName);
      if (fs.existsSync(lp)) {
        try {
          const rawLog = fs.readFileSync(lp, 'utf-8');
          const tail = rawLog.slice(-150000);
          fs.writeFileSync(path.join(stageDir, logName), redactDiagText(tail), 'utf-8');
        } catch (_) {}
      }
    }

    if (fs.existsSync(dlg.filePath)) {
      try { fs.unlinkSync(dlg.filePath); } catch (_) {}
    }
    const zipPs = `
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory('${stageDir.replace(/'/g, "''")}', '${dlg.filePath.replace(/'/g, "''")}')
`;
    const encCmd = Buffer.from(zipPs, 'utf16le').toString('base64');
    await new Promise((resolve, reject) => {
      const { execFile } = require('child_process');
      execFile('powershell.exe', ['-NoProfile', '-NonInteractive', '-EncodedCommand', encCmd], { windowsHide: true, timeout: 15000 }, (err) => {
        if (err) reject(err); else resolve();
      });
    });
    return { success: true, filePath: dlg.filePath };
  } catch (e) {
    return { success: false, error: e.message };
  } finally {
    try { fs.rmSync(stageDir, { recursive: true, force: true }); } catch (_) {}
  }
});

ipcMain.handle('import-settings-bundle', async () => {
  try {
    const parentWin = (mainWindow && !mainWindow.isDestroyed()) ? mainWindow : undefined;
    const dlg = await dialog.showOpenDialog(parentWin, {
      title: 'Import AntigravityFlow Backup',
      properties: ['openFile'],
      filters: [{ name: 'JSON Backup', extensions: ['json'] }]
    });
    if (dlg.canceled || !dlg.filePaths || !dlg.filePaths[0]) return { success: false, canceled: true };

    const raw = fs.readFileSync(dlg.filePaths[0], 'utf-8');
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || (!parsed.config && !parsed.vocabulary && !parsed.macros)) {
      return { success: false, error: 'Selected file is not a valid AntigravityFlow backup.' };
    }

    let mergedCfg = null;
    if (parsed.config && typeof parsed.config === 'object' && !Array.isArray(parsed.config)) {
      const allowedConfig = {};
      for (const [key, val] of Object.entries(parsed.config)) {
        if (Object.prototype.hasOwnProperty.call(DEFAULT_APP_CONFIG, key)) {
          allowedConfig[key] = val;
        } else if (
          (key === 'assistantBounds' || key === 'livetalkBounds')
          && val && typeof val === 'object' && !Array.isArray(val)
        ) {
          allowedConfig[key] = val;
        }
      }
      mergedCfg = updateConfigAtomic(allowedConfig);
      applyAssistantWindowAppearance(mergedCfg);
      if (mergedCfg.start_on_login !== undefined) {
        await setSystemAutostart(Boolean(mergedCfg.start_on_login));
      }
      if (appUpdater) {
        try { appUpdater.configureScheduler(mergedCfg, { runStartupCheck: false }); } catch (_) {}
      }
      callDaemonControl('/reload-config', {}, 1500).catch(() => {});
      sendToAllWindows('config-updated', mergedCfg);
    }

    if (parsed.vocabulary && typeof parsed.vocabulary === 'object') {
      writeFileAtomicSync(VOCAB_PATH, JSON.stringify(parsed.vocabulary, null, 2));
    }

    if (Array.isArray(parsed.macros)) {
      for (const m of parsed.macros) {
        if (m && m.trigger_keyword && m.expansion_text) {
          try {
            await callDaemonControl('/assistant/macros/save', {
              trigger_keyword: m.trigger_keyword,
              expansion_text: m.expansion_text,
              description: m.description || '',
              category: m.category || 'General'
            }, 2000);
          } catch (_) {}
        }
      }
    }

    return { success: true, config: mergedCfg };
  } catch (e) {
    return { success: false, error: e.message };
  }
});

ipcMain.handle('reset-default-settings', async () => {
  try {
    const existing = readMainConfigSync();
    const preservedBounds = existing.assistantBounds;
    const preservedLtBounds = existing.livetalkBounds;
    const resetCfg = { ...DEFAULT_APP_CONFIG };
    if (preservedBounds) resetCfg.assistantBounds = preservedBounds;
    if (preservedLtBounds) resetCfg.livetalkBounds = preservedLtBounds;
    writeFileAtomicSync(CONFIG_PATH, JSON.stringify(resetCfg, null, 2));
    await setSystemAutostart(Boolean(resetCfg.start_on_login));
    if (appUpdater) {
      try { appUpdater.configureScheduler(resetCfg, { runStartupCheck: false }); } catch (_) {}
    }
    callDaemonControl('/reload-config', {}, 1500).catch(() => {});
    sendToAllWindows('config-updated', resetCfg);
    return { success: true, data: resetCfg };
  } catch (e) {
    return { success: false, error: e.message };
  }
});

ipcMain.handle('get-tts-voices', async () => {
  await waitForDaemonReady(15000);
  try {
    const res = await callDaemonControlGet('/tts/voices', 6000);
    if (res && res.success) return res;
  } catch (_) {}
  return new Promise((resolve) => {
    runBackendCommand('tts-voices', [], { timeout: 12000 }, (error, stdout) => {
      if (!error && stdout) {
        try { return resolve(parseBackendJson(stdout)); } catch (_) {}
      }
      resolve({ success: false, voices: [] });
    });
  });
});

ipcMain.handle('play-tts-demo', async (event, payload) => {
  const hasVoice = payload && typeof payload === 'object' && ('voice' in payload);
  let voice = typeof payload === 'string' ? payload : (hasVoice ? String(payload.voice || '') : '');
  let rate = (payload && typeof payload === 'object' && payload.rate) ? payload.rate : null;
  let service = (payload && typeof payload === 'object' && (payload.service || payload.tts_service))
    ? (payload.service || payload.tts_service)
    : null;
  if ((!rate || !service || !voice) && fs.existsSync(CONFIG_PATH)) {
    try {
      const cfg = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf-8') || '{}');
      if (!rate) rate = cfg.tts_rate || '+0%';
      if (!service) service = cfg.tts_service || 'auto';
      if (!voice) {
        if (service === 'windows-native') {
          voice = cfg.tts_local_voice || '';
        } else if (service === 'gemini-byok') {
          voice = cfg.byok_tts_voice || 'Kore';
        } else if (service === 'edge-tts') {
          voice = cfg.tts_voice || 'en-IN-NeerjaNeural';
        }
        // For 'auto', leave voice empty so Python resolves BYOK vs Edge voice cleanly based on live key presence
      }
    } catch (_) {}
  }
  const reqPayload = { voice, rate: rate || '+0%', service: service || 'auto' };
  const demoTimeoutMs = reqPayload.service === 'windows-native' ? 10000 : 28000;
  try {
    const res = await callDaemonControl('/tts/demo', reqPayload, demoTimeoutMs);
    if (res && typeof res === 'object' && ('success' in res)) return res;
  } catch (_) {}
  return new Promise((resolve) => {
    runBackendCommand('tts-demo', [JSON.stringify(reqPayload)], { timeout: demoTimeoutMs, maxBuffer: 10 * 1024 * 1024 }, (error, stdout) => {
      if (!error && stdout) {
        try { return resolve(parseBackendJson(stdout)); } catch (_) {}
      }
      resolve({ success: false, error: 'Failed to synthesize demo audio' });
    });
  });
});

ipcMain.handle('synthesize-speech', async (event, params) => {
  const reqParams = (params && typeof params === 'object') ? { ...params } : {};
  if (!reqParams.service && reqParams.tts_service) {
    reqParams.service = reqParams.tts_service;
  }
  if (!reqParams.voice && fs.existsSync(CONFIG_PATH)) {
    try {
      const cfg = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf-8') || '{}');
      const svc = reqParams.service || cfg.tts_service || 'auto';
      if (svc === 'windows-native') {
        reqParams.voice = cfg.tts_local_voice || '';
      } else if (svc === 'gemini-byok') {
        reqParams.voice = cfg.byok_tts_voice || 'Kore';
      } else if (svc === 'edge-tts') {
        reqParams.voice = cfg.tts_voice || 'en-IN-NeerjaNeural';
      }
    } catch (_) {}
  }
  const timeoutMs = reqParams.service === 'windows-native' ? 8000 : 28000;
  try {
    const res = await callDaemonControl('/tts/synth', reqParams, timeoutMs);
    if (res && typeof res === 'object' && ('success' in res)) return res;
  } catch (_) {}
  return new Promise((resolve) => {
    runBackendCommand('tts-synth', [JSON.stringify(reqParams)], { timeout: timeoutMs, maxBuffer: 10 * 1024 * 1024 }, (error, stdout) => {
      if (!error && stdout) {
        try { return resolve(parseBackendJson(stdout)); } catch (_) {}
      }
      resolve({ success: false, error: 'Speech synthesis failed' });
    });
  });
});

// Bring Your Own Key (BYOK) Gemini API Handlers (DPAPI-sealed in Python daemon; raw key never returned)
ipcMain.handle('byok-status', async () => {
  try {
    const ready = await waitForDaemonReady(8000);
    if (ready) return await callDaemonControlGet('/byok/status', 5000);
  } catch (_) {}
  return { success: false, configured: false, masked: '', ai_studio_url: 'https://aistudio.google.com/apikey' };
});

function broadcastByokStatusChanged(payload) {
  for (const w of [mainWindow, assistantWindow, livetalkWindow]) {
    try {
      if (w && !w.isDestroyed()) {
        w.webContents.send('byok-status-changed', payload);
      }
    } catch (_) {}
  }
}

ipcMain.handle('byok-save-key', async (event, rawKey) => {
  try {
    await waitForDaemonReady(10000);
    const res = await callDaemonControl('/byok/key', { key: String(rawKey || '') }, 8000);
    if (res && res.success) {
      broadcastByokStatusChanged({ configured: true, masked: res.masked || '' });
    }
    return res;
  } catch (err) {
    return { success: false, error: err.message };
  }
});

ipcMain.handle('byok-clear-key', async () => {
  try {
    await waitForDaemonReady(10000);
    const res = await callDaemonControl('/byok/key', { action: 'clear' }, 8000);
    if (res && res.success) {
      broadcastByokStatusChanged({ configured: false, masked: '' });
    }
    return res;
  } catch (err) {
    return { success: false, error: err.message };
  }
});

ipcMain.handle('byok-test-key', async (event, candidateKey) => {
  try {
    await waitForDaemonReady(10000);
    return await callDaemonControl('/byok/test', candidateKey ? { key: String(candidateKey) } : {}, 15000);
  } catch (err) {
    return { success: false, valid: false, error: err.message };
  }
});

ipcMain.handle('byok-usage-reset', async () => {
  try {
    await waitForDaemonReady(8000);
    return await callDaemonControl('/byok/usage-reset', {}, 5000);
  } catch (err) {
    return { success: false, error: err.message };
  }
});


