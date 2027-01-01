const fs = require('fs');
const path = require('path');
const http = require('http');
const https = require('https');
const crypto = require('crypto');
const { spawn, spawnSync } = require('child_process');

const DEFAULT_REPO = 'AryansDevStudios/AntigravityFlow';
const UPDATE_MANIFEST_FILENAME = 'update-manifest.json';
const MAX_REDIRECTS = 6;
const CHECK_TIMEOUT_MS = 12000;
const DOWNLOAD_TIMEOUT_MS = 30000;

/**
 * Extracts "owner/repo" from a GitHub repository URL or package.json field.
 */
function parseGithubRepo(repoField) {
  if (process.env.ANTIGRAVITYFLOW_UPDATE_REPO) {
    const envVal = String(process.env.ANTIGRAVITYFLOW_UPDATE_REPO).trim();
    if (/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(envVal)) {
      return envVal;
    }
  }
  let rawUrl = '';
  if (typeof repoField === 'string') {
    rawUrl = repoField;
  } else if (repoField && typeof repoField === 'object' && repoField.url) {
    rawUrl = String(repoField.url);
  }
  const m = rawUrl.match(/github\.com[:/]([^/\s]+\/[^/\s#?.]+?)(?:\.git)?(?:[#?/]|$)/i);
  return m ? m[1] : DEFAULT_REPO;
}

/**
 * Parses a SemVer 2.0 string (with optional leading 'v').
 */
function parseSemver(versionStr) {
  const cleaned = String(versionStr || '').trim().replace(/^v/i, '');
  const match = cleaned.match(/^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+.*)?$/);
  if (!match) return null;
  const prerelease = match[4]
    ? match[4].split('.').map((part) => (/^\d+$/.test(part) ? Number(part) : part))
    : [];
  return {
    major: Number(match[1]),
    minor: Number(match[2]),
    patch: Number(match[3]),
    prerelease,
    normalized: `${match[1]}.${match[2]}.${match[3]}${match[4] ? '-' + match[4] : ''}`,
  };
}

/**
 * Compares two SemVer strings: returns 1 if a > b, -1 if a < b, 0 if equal/unparseable.
 */
function compareSemver(aStr, bStr) {
  const a = parseSemver(aStr);
  const b = parseSemver(bStr);
  if (!a || !b) return 0;

  for (const key of ['major', 'minor', 'patch']) {
    if (a[key] > b[key]) return 1;
    if (a[key] < b[key]) return -1;
  }

  const aPre = a.prerelease;
  const bPre = b.prerelease;
  if (aPre.length === 0 && bPre.length === 0) return 0;
  if (aPre.length === 0 && bPre.length > 0) return 1;
  if (aPre.length > 0 && bPre.length === 0) return -1;

  const maxLen = Math.max(aPre.length, bPre.length);
  for (let i = 0; i < maxLen; i++) {
    if (i >= aPre.length) return -1;
    if (i >= bPre.length) return 1;
    const x = aPre[i];
    const y = bPre[i];
    if (x === y) continue;
    const xNum = typeof x === 'number';
    const yNum = typeof y === 'number';
    if (xNum && !yNum) return -1;
    if (!xNum && yNum) return 1;
    if (x > y) return 1;
    if (x < y) return -1;
  }
  return 0;
}

/**
 * Chooses the highest semantic version release matching the requested channel ('stable' | 'beta').
 */
function selectReleaseForChannel(releases, channel = 'stable') {
  if (!Array.isArray(releases)) return null;
  const allowPrerelease = channel === 'beta';
  const candidates = [];

  for (const rel of releases) {
    if (!rel || rel.draft) continue;
    const parsed = parseSemver(rel.tag_name || rel.name);
    if (!parsed) continue;
    const isPre = Boolean(rel.prerelease) || parsed.prerelease.length > 0;
    if (!allowPrerelease && isPre) continue;
    candidates.push({ release: rel, version: parsed.normalized, isPrerelease: isPre });
  }

  candidates.sort((x, y) => compareSemver(y.version, x.version));
  return candidates.length > 0 ? candidates[0] : null;
}

/**
 * Selects the matching Windows NSIS installer asset for the host architecture.
 */
function selectWindowsInstallerAsset(assets, arch = process.arch) {
  if (!Array.isArray(assets)) return null;
  const exeAssets = assets.filter((a) => {
    const name = String((a && a.name) || '').toLowerCase();
    return name.endsWith('.exe') && a.browser_download_url;
  });
  if (exeAssets.length === 0) return null;

  const findPreferred = (patterns) => {
    for (const re of patterns) {
      const setupHit = exeAssets.find((a) => re.test(a.name) && /setup/i.test(a.name));
      if (setupHit) return setupHit;
      const anyHit = exeAssets.find((a) => re.test(a.name));
      if (anyHit) return anyHit;
    }
    return null;
  };

  if (arch === 'arm64') {
    const hit = findPreferred([/-arm64\.exe$/i, /-arm\.exe$/i]);
    if (hit) return hit;
  } else if (arch === 'ia32') {
    const hit = findPreferred([/-x32\.exe$/i, /-ia32\.exe$/i, /-x86\.exe$/i]);
    if (hit) return hit;
  } else {
    const hit = findPreferred([/-x64\.exe$/i, /-amd64\.exe$/i]);
    if (hit) return hit;
  }

  return exeAssets.find((a) => /setup/i.test(a.name) && !/(arm|x32|ia32)/i.test(a.name)) || exeAssets[0];
}

/**
 * Parses SHA256SUMS.txt or single .sha256 file text to find hex digest for assetName.
 */
function parseSha256Sums(text, assetName) {
  if (!text) return null;
  const target = String(assetName || '').trim().toLowerCase();
  const lines = String(text).split(/\r?\n/);
  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const match = trimmed.match(/^([a-f0-9]{64})(?:\s+\*?(.+))?$/i);
    if (!match) continue;
    const hex = match[1].toLowerCase();
    const fname = match[2] ? path.basename(match[2].trim()).toLowerCase() : '';
    if (!fname || fname === target) {
      return hex;
    }
  }
  return null;
}

/**
 * Extracts expected SHA-256 digest from GitHub API asset.digest or checksum manifest text.
 */
function extractAssetSha256(asset, shaSumsText = '') {
  if (asset && typeof asset.digest === 'string') {
    const m = asset.digest.trim().match(/^sha256:([a-f0-9]{64})$/i);
    if (m) return m[1].toLowerCase();
  }
  if (asset && asset.name && shaSumsText) {
    return parseSha256Sums(shaSumsText, asset.name);
  }
  return null;
}

/**
 * Verifies a downloaded file starts with Windows PE 'MZ' magic bytes.
 */
function verifyPeExecutableHeader(filePath) {
  const fd = fs.openSync(filePath, 'r');
  try {
    const buf = Buffer.alloc(2);
    const read = fs.readSync(fd, buf, 0, 2, 0);
    return read === 2 && buf[0] === 0x4d && buf[1] === 0x5a;
  } finally {
    fs.closeSync(fd);
  }
}

function computeFileSha256(filePath) {
  return new Promise((resolve, reject) => {
    const hash = crypto.createHash('sha256');
    const stream = fs.createReadStream(filePath);
    stream.on('data', (chunk) => hash.update(chunk));
    stream.on('end', () => resolve(hash.digest('hex').toLowerCase()));
    stream.on('error', reject);
  });
}

function computeFileSha256Sync(filePath) {
  const hash = crypto.createHash('sha256');
  const fd = fs.openSync(filePath, 'r');
  const buf = Buffer.allocUnsafe(64 * 1024);
  try {
    let bytesRead;
    while ((bytesRead = fs.readSync(fd, buf, 0, buf.length, null)) > 0) {
      hash.update(buf.subarray(0, bytesRead));
    }
  } finally {
    fs.closeSync(fd);
  }
  return hash.digest('hex').toLowerCase();
}

function httpRequestWithRedirects(urlStr, options = {}, redirectCount = 0) {
  return new Promise((resolve, reject) => {
    let parsed;
    try {
      parsed = new URL(urlStr);
    } catch (e) {
      return reject(e);
    }
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
      return reject(new Error(`Unsupported update URL protocol: ${parsed.protocol}`));
    }
    const client = parsed.protocol === 'http:' ? http : https;
    const reqOpts = {
      protocol: parsed.protocol,
      hostname: parsed.hostname,
      port: parsed.port || undefined,
      path: `${parsed.pathname}${parsed.search}`,
      method: 'GET',
      timeout: options.timeout || CHECK_TIMEOUT_MS,
      headers: options.headers || {},
    };

    const req = client.request(reqOpts, (res) => {
      const code = res.statusCode || 0;
      if ([301, 302, 303, 307, 308].includes(code) && res.headers.location) {
        res.resume();
        if (redirectCount >= MAX_REDIRECTS) {
          return reject(new Error('Too many redirects while contacting update server.'));
        }
        const nextUrl = new URL(res.headers.location, urlStr).toString();
        let nextParsed;
        try {
          nextParsed = new URL(nextUrl);
        } catch (e) {
          return reject(e);
        }
        if (nextParsed.protocol !== 'https:' && nextParsed.protocol !== 'http:') {
          return reject(new Error(`Unsupported redirect protocol: ${nextParsed.protocol}`));
        }
        if (parsed.protocol === 'https:' && nextParsed.protocol === 'http:') {
          return reject(new Error('Refused insecure HTTPS-to-HTTP redirect from update server.'));
        }
        const nextHeaders = { ...(options.headers || {}) };
        // Drop API-specific and conditional headers across CDN redirects
        if (nextParsed.hostname !== parsed.hostname) {
          delete nextHeaders.Authorization;
          delete nextHeaders['X-GitHub-Api-Version'];
          delete nextHeaders['If-None-Match'];
        }
        httpRequestWithRedirects(nextUrl, { ...options, headers: nextHeaders }, redirectCount + 1)
          .then(resolve)
          .catch(reject);
        return;
      }
      resolve({ req, res });
    });

    req.on('timeout', () => {
      req.destroy(new Error('Update server request timed out.'));
    });
    req.on('error', reject);
    if (options.onRequest) options.onRequest(req);
    req.end();
  });
}

/**
 * Parses GitHub's releases.atom XML feed cleanly without external XML dependencies.
 */
function parseAtomReleases(atomXml, repoSlug = DEFAULT_REPO) {
  if (!atomXml || typeof atomXml !== 'string') return [];
  const entries = [];
  const entryRe = /<entry\b[\s\S]*?<\/entry>/gi;
  let m;
  while ((m = entryRe.exec(atomXml)) !== null) {
    const block = m[0];
    let rawTag = '';
    const linkMatch = block.match(/<link[^>]+href=["'][^"']*\/releases\/tag\/([^"'?#]+)["']/i);
    if (linkMatch) {
      rawTag = linkMatch[1];
    } else {
      const idMatch = block.match(/<id>[^<]*\/([^/<]+)<\/id>/i);
      if (idMatch) rawTag = idMatch[1];
    }
    if (!rawTag) continue;
    let tag = rawTag;
    try { tag = decodeURIComponent(rawTag); } catch (_) {}
    const parsedVer = parseSemver(tag);
    if (!parsedVer) continue;
    const titleMatch = block.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
    const updatedMatch = block.match(/<updated>([^<]+)<\/updated>/i);
    entries.push({
      tag,
      version: parsedVer.normalized,
      isPrerelease: parsedVer.prerelease.length > 0,
      title: titleMatch ? titleMatch[1].trim() : tag,
      updatedAt: updatedMatch ? updatedMatch[1].trim() : null,
      releaseUrl: `https://github.com/${repoSlug}/releases/tag/${encodeURIComponent(tag)}`,
    });
  }
  entries.sort((a, b) => compareSemver(b.version, a.version));
  return entries;
}

/**
 * Converts a Zero-API CDN update-manifest.json object into the canonical GitHub release shape.
 */
function normalizeManifestToRelease(manifest, repoSlug = DEFAULT_REPO) {
  if (!manifest || typeof manifest !== 'object') return null;
  const verInput = manifest.version || manifest.tag || manifest.tag_name;
  const parsed = parseSemver(verInput);
  if (!parsed || !Array.isArray(manifest.assets)) return null;
  const tag = String(manifest.tag || manifest.tag_name || `v${parsed.normalized}`);
  const isPre = Boolean(manifest.prerelease) || parsed.prerelease.length > 0;
  return {
    tag_name: tag,
    name: manifest.name || `AntigravityFlow ${tag}`,
    body: typeof manifest.notes === 'string' ? manifest.notes : (manifest.body || ''),
    published_at: manifest.published_at || null,
    html_url: manifest.release_url || `https://github.com/${repoSlug}/releases/tag/${encodeURIComponent(tag)}`,
    draft: false,
    prerelease: isPre,
    assets: manifest.assets
      .filter((a) => a && a.name)
      .map((a) => ({
        name: String(a.name),
        size: Number(a.size || 0),
        digest: a.digest || (a.sha256 ? `sha256:${String(a.sha256).toLowerCase()}` : null),
        browser_download_url:
          a.browser_download_url ||
          `https://github.com/${repoSlug}/releases/download/${encodeURIComponent(tag)}/${encodeURIComponent(a.name)}`,
      })),
  };
}

async function fetchJsonWithEtag(urlStr, userAgent, { etag = null, cachedData = null, githubApi = true } = {}) {
  const headers = {
    'User-Agent': userAgent,
    'Accept': githubApi ? 'application/vnd.github+json' : 'application/json',
  };
  if (githubApi) headers['X-GitHub-Api-Version'] = '2022-11-28';
  if (etag) headers['If-None-Match'] = etag;

  const { res } = await httpRequestWithRedirects(urlStr, {
    timeout: CHECK_TIMEOUT_MS,
    headers,
  });

  const code = res.statusCode || 0;
  const nextEtag = res.headers && res.headers.etag ? String(res.headers.etag) : etag;

  if (code === 304) {
    res.resume();
    if (cachedData !== null && cachedData !== undefined) {
      return { notModified: true, etag: nextEtag, data: cachedData };
    }
    throw new Error('Received 304 Not Modified without cached payload.');
  }

  return await new Promise((resolve, reject) => {
    let raw = '';
    res.setEncoding('utf8');
    res.on('data', (chunk) => {
      if (raw.length < 2 * 1024 * 1024) raw += chunk;
    });
    res.on('end', () => {
      if (code >= 400) {
        let msg = `Update check HTTP ${code}`;
        try {
          const parsed = JSON.parse(raw);
          if (parsed && parsed.message) msg = parsed.message;
        } catch (_) {}
        const err = new Error(msg);
        err.statusCode = code;
        if (code === 403 || code === 429) {
          const resetEpoch = Number((res.headers && res.headers['x-ratelimit-reset']) || 0);
          if (resetEpoch > 0) {
            const resetStr = new Date(resetEpoch * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
            err.message = `GitHub API rate limit reached (resets around ${resetStr}).`;
          }
        }
        return reject(err);
      }
      try {
        resolve({ notModified: false, etag: nextEtag, data: JSON.parse(raw) });
      } catch (e) {
        reject(new Error(`Invalid JSON from update server: ${e.message}`));
      }
    });
    res.on('error', reject);
  });
}

async function fetchJson(urlStr, userAgent) {
  const res = await fetchJsonWithEtag(urlStr, userAgent, { githubApi: true });
  return res.data;
}

async function fetchTextWithEtag(urlStr, userAgent, { etag = null, cachedData = null } = {}) {
  const headers = { 'User-Agent': userAgent };
  if (etag) headers['If-None-Match'] = etag;
  const { res } = await httpRequestWithRedirects(urlStr, {
    timeout: CHECK_TIMEOUT_MS,
    headers,
  });
  const code = res.statusCode || 0;
  const nextEtag = res.headers && res.headers.etag ? String(res.headers.etag) : etag;
  if (code === 304) {
    res.resume();
    return { notModified: true, etag: nextEtag, data: cachedData || '' };
  }
  return await new Promise((resolve) => {
    let raw = '';
    res.setEncoding('utf8');
    res.on('data', (chunk) => {
      if (raw.length < 512 * 1024) raw += chunk;
    });
    res.on('end', () => {
      if (code >= 400) return resolve({ notModified: false, etag: null, data: '', statusCode: code });
      resolve({ notModified: false, etag: nextEtag, data: raw, statusCode: code });
    });
    res.on('error', () => resolve({ notModified: false, etag: null, data: '', statusCode: 0 }));
  });
}

async function fetchText(urlStr, userAgent) {
  const res = await fetchTextWithEtag(urlStr, userAgent);
  return res.data;
}

function createUpdater({
  app,
  Notification,
  shell,
  iconPath,
  pkgMeta,
  readConfig,
  updateConfig,
  onOpenUpdateUi,
  onShutdownForInstall,
}) {
  const currentVersion = (pkgMeta && pkgMeta.version) || (app && typeof app.getVersion === 'function' ? app.getVersion() : '3.2.0');
  const repoSlug = parseGithubRepo(pkgMeta && pkgMeta.repository);
  const userAgent = `AntigravityFlow/${currentVersion} (${process.platform}; ${process.arch})`;
  const updatesDir = path.join(app.getPath('temp'), 'AntigravityFlowUpdates');
  const apiCachePath = path.join(updatesDir, 'api_cache.json');

  const initCfg = typeof readConfig === 'function' ? readConfig() : {};

  let state = {
    status: 'idle',
    currentVersion,
    isPackaged: Boolean(app && app.isPackaged),
    platform: process.platform,
    arch: process.arch,
    repo: repoSlug,
    channel: initCfg.update_channel === 'beta' ? 'beta' : 'stable',
    lastCheckedAt: null,
    availableVersion: null,
    releaseName: null,
    releaseNotes: '',
    publishedAt: null,
    releaseUrl: null,
    prerelease: false,
    assetName: null,
    assetUrl: null,
    assetSize: 0,
    expectedSha256: null,
    verifiedSha256: null,
    downloadedFilePath: null,
    progress: null,
    error: null,
    skippedVersion: initCfg.skipped_update_version || '',
    installOnQuitPending: false,
    checkSource: null,
  };

  function readApiCache() {
    try {
      if (fs.existsSync(apiCachePath)) {
        const parsed = JSON.parse(fs.readFileSync(apiCachePath, 'utf8') || '{}');
        if (parsed && typeof parsed === 'object') return parsed;
      }
    } catch (_) {}
    return {};
  }

  function writeApiCache(cacheObj) {
    try {
      if (!fs.existsSync(updatesDir)) fs.mkdirSync(updatesDir, { recursive: true });
      const tmp = `${apiCachePath}.${process.pid}.tmp`;
      fs.writeFileSync(tmp, JSON.stringify(cacheObj, null, 2), 'utf8');
      fs.renameSync(tmp, apiCachePath);
    } catch (_) {}
  }

  async function fetchCachedEndpointJson(urlStr, { githubApi = true } = {}) {
    const cache = readApiCache();
    const entry = cache[urlStr] || {};
    const res = await fetchJsonWithEtag(urlStr, userAgent, {
      etag: entry.etag || null,
      cachedData: entry.data !== undefined ? entry.data : null,
      githubApi,
    });
    if (!res.notModified && res.etag) {
      cache[urlStr] = {
        etag: res.etag,
        data: res.data,
        cachedAt: new Date().toISOString(),
      };
      writeApiCache(cache);
    }
    return res;
  }

  async function tryZeroApiReleaseDiscovery(activeChannel) {
    if (activeChannel === 'stable') {
      const cdnUrl = `https://github.com/${repoSlug}/releases/latest/download/${UPDATE_MANIFEST_FILENAME}`;
      try {
        const res = await fetchCachedEndpointJson(cdnUrl, { githubApi: false });
        const rel = normalizeManifestToRelease(res.data, repoSlug);
        const picked = rel ? selectReleaseForChannel([rel], 'stable') : null;
        if (picked) {
          return { picked, checkSource: res.notModified ? 'cdn-manifest-304' : 'cdn-manifest' };
        }
      } catch (_) {}
      return null;
    }

    // Beta / pre-release channel: discover latest tag via zero-API releases.atom feed, then load tag CDN manifest
    const atomUrl = `https://github.com/${repoSlug}/releases.atom`;
    try {
      const cache = readApiCache();
      const atomCache = cache[atomUrl] || {};
      const atomRes = await fetchTextWithEtag(atomUrl, userAgent, {
        etag: atomCache.etag || null,
        cachedData: atomCache.data || null,
      });
      if (!atomRes.notModified && atomRes.data && atomRes.etag) {
        cache[atomUrl] = { etag: atomRes.etag, data: atomRes.data, cachedAt: new Date().toISOString() };
        writeApiCache(cache);
      }
      const entries = parseAtomReleases(atomRes.data, repoSlug);
      if (entries.length > 0) {
        const newestEntry = entries[0];
        const tagManifestUrl = `https://github.com/${repoSlug}/releases/download/${encodeURIComponent(newestEntry.tag)}/${UPDATE_MANIFEST_FILENAME}`;
        try {
          const manRes = await fetchCachedEndpointJson(tagManifestUrl, { githubApi: false });
          const rel = normalizeManifestToRelease(manRes.data, repoSlug);
          const picked = rel ? selectReleaseForChannel([rel], 'beta') : null;
          if (picked) {
            return { picked, checkSource: manRes.notModified ? 'cdn-atom-manifest-304' : 'cdn-atom-manifest' };
          }
        } catch (_) {}
      }
    } catch (_) {}
    return null;
  }

  let activeCheckPromise = null;
  let activeDownloadPromise = null;
  let activeDownloadReq = null;
  let activeDownloadAborted = false;
  let activeReleaseAssets = [];
  let checkTimer = null;
  let startupTimer = null;
  const notifiedAvailableVersions = new Set();
  const notifiedDownloadedVersions = new Set();
  let lastProgressEmitMs = 0;

  const listeners = new Set();

  function getState() {
    return {
      ...state,
      progress: state.progress ? { ...state.progress } : null,
    };
  }

  function broadcast(patch = {}) {
    Object.assign(state, patch);
    const snapshot = getState();
    for (const cb of listeners) {
      try { cb(snapshot); } catch (_) {}
    }
    return snapshot;
  }

  function subscribe(cb) {
    listeners.add(cb);
    return () => listeners.delete(cb);
  }

  function showOsNotification(title, body) {
    const cfg = typeof readConfig === 'function' ? readConfig() : {};
    if (cfg.update_notifications === false) return;
    if (!Notification || (typeof Notification.isSupported === 'function' && !Notification.isSupported())) return;
    try {
      const note = new Notification({
        title,
        body,
        icon: iconPath && fs.existsSync(iconPath) ? iconPath : undefined,
        silent: false,
      });
      note.on('click', () => {
        if (typeof onOpenUpdateUi === 'function') {
          onOpenUpdateUi(getState());
        }
      });
      note.show();
    } catch (_) {}
  }

  function cleanupOldUpdateFiles(keepFileName = null) {
    try {
      if (!fs.existsSync(updatesDir)) return;
      for (const entry of fs.readdirSync(updatesDir)) {
        if (keepFileName && entry === keepFileName) continue;
        if (entry === 'apply_update.ps1') continue;
        if (entry.endsWith('.part') || entry.endsWith('.exe')) {
          try { fs.unlinkSync(path.join(updatesDir, entry)); } catch (_) {}
        }
      }
    } catch (_) {}
  }

  async function resolveShaForSelectedAsset(asset, assetsList) {
    let sha = extractAssetSha256(asset, '');
    if (sha) return sha;
    if (!Array.isArray(assetsList)) return null;

    const exactShaAsset = assetsList.find(
      (a) => a && a.name && a.name.toLowerCase() === `${asset.name.toLowerCase()}.sha256`
    );
    const sumsAsset = assetsList.find(
      (a) => a && a.name && /^sha256sums(\.txt)?$/i.test(a.name)
    );
    const checksumAsset = exactShaAsset || sumsAsset;
    if (checksumAsset && checksumAsset.browser_download_url) {
      const txt = await fetchText(checksumAsset.browser_download_url, userAgent);
      sha = extractAssetSha256(asset, txt);
    }
    return sha;
  }

  async function checkForUpdates({ manual = false, channel } = {}) {
    if (activeCheckPromise) return activeCheckPromise;
    if (state.status === 'downloading' || state.status === 'installing') {
      return getState();
    }

    activeCheckPromise = (async () => {
      const cfg = typeof readConfig === 'function' ? readConfig() : {};
      const activeChannel = channel || (cfg.update_channel === 'beta' ? 'beta' : 'stable');
      const skippedVer = String(cfg.skipped_update_version || '').trim();

      broadcast({
        status: 'checking',
        channel: activeChannel,
        skippedVersion: skippedVer,
        error: null,
        progress: null,
      });

      try {
        let picked = null;
        let checkSource = null;

        // Layer 1: Zero-API CDN manifest (releases/latest/download/update-manifest.json or beta atom+manifest)
        const cdnHit = await tryZeroApiReleaseDiscovery(activeChannel);
        if (cdnHit && cdnHit.picked) {
          picked = cdnHit.picked;
          checkSource = cdnHit.checkSource;
        }

        // Layer 2: api.github.com with persistent If-None-Match ETag caching (304 consumes 0 API quota)
        if (!picked) {
          const listUrl = `https://api.github.com/repos/${repoSlug}/releases?per_page=15`;
          let apiRes;
          try {
            apiRes = await fetchCachedEndpointJson(listUrl, { githubApi: true });
            checkSource = apiRes.notModified ? 'github-api-304' : 'github-api-200';
            picked = selectReleaseForChannel(apiRes.data, activeChannel);
          } catch (listErr) {
            // If rate limited and stale cached releases exist, fall back cleanly before surfacing error
            const stale = readApiCache()[listUrl];
            if ((listErr.statusCode === 403 || listErr.statusCode === 429) && stale && Array.isArray(stale.data)) {
              picked = selectReleaseForChannel(stale.data, activeChannel);
              checkSource = 'github-api-stale-cache';
            } else {
              throw listErr;
            }
          }

          if (!picked && activeChannel === 'stable') {
            try {
              const latestUrl = `https://api.github.com/repos/${repoSlug}/releases/latest`;
              const latestRes = await fetchCachedEndpointJson(latestUrl, { githubApi: true });
              picked = selectReleaseForChannel([latestRes.data], 'stable');
              checkSource = latestRes.notModified ? 'github-api-304' : 'github-api-200';
            } catch (_) {}
          }
        }

        const checkedAt = new Date().toISOString();
        if (!picked || compareSemver(picked.version, currentVersion) <= 0) {
          cleanupOldUpdateFiles(null);
          return broadcast({
            status: 'up-to-date',
            lastCheckedAt: checkedAt,
            checkSource,
            availableVersion: null,
            releaseName: picked && picked.release ? (picked.release.name || picked.release.tag_name) : null,
            releaseNotes: picked && picked.release ? (picked.release.body || '') : '',
            publishedAt: picked && picked.release ? (picked.release.published_at || null) : null,
            releaseUrl: picked && picked.release ? (picked.release.html_url || null) : `https://github.com/${repoSlug}/releases`,
            prerelease: false,
            assetName: null,
            assetUrl: null,
            assetSize: 0,
            expectedSha256: null,
            verifiedSha256: null,
            downloadedFilePath: null,
            installOnQuitPending: false,
            error: null,
          });
        }

        const rel = picked.release;
        activeReleaseAssets = Array.isArray(rel.assets) ? rel.assets : [];
        const asset = selectWindowsInstallerAsset(activeReleaseAssets, process.arch);

        // Background auto-checks respect user's Skipped Version choice
        const isSkipped = Boolean(skippedVer && compareSemver(picked.version, skippedVer) === 0);
        if (isSkipped && !manual) {
          return broadcast({
            status: 'up-to-date',
            lastCheckedAt: checkedAt,
            checkSource,
            availableVersion: null,
            releaseName: rel.name || rel.tag_name,
            releaseNotes: rel.body || '',
            publishedAt: rel.published_at || null,
            releaseUrl: rel.html_url || `https://github.com/${repoSlug}/releases`,
            prerelease: picked.isPrerelease,
            assetName: null,
            assetUrl: null,
            assetSize: 0,
            skippedVersion: skippedVer,
            error: null,
          });
        }

        let expectedSha = state.expectedSha256;
        if (asset) {
          expectedSha = await resolveShaForSelectedAsset(asset, activeReleaseAssets);
        }

        // Reuse verified cached installer if already downloaded cleanly
        if (asset) {
          const cachedPath = path.join(updatesDir, asset.name);
          if (fs.existsSync(cachedPath)) {
            try {
              const st = fs.statSync(cachedPath);
              const sizeOk = st.size > 0 && (!asset.size || st.size === Number(asset.size));
              if (sizeOk && verifyPeExecutableHeader(cachedPath)) {
                const actualSha = await computeFileSha256(cachedPath);
                if (expectedSha && actualSha === expectedSha) {
                  const nextState = broadcast({
                    status: 'downloaded',
                    lastCheckedAt: checkedAt,
                    checkSource,
                    availableVersion: picked.version,
                    releaseName: rel.name || rel.tag_name,
                    releaseNotes: rel.body || '',
                    publishedAt: rel.published_at || null,
                    releaseUrl: rel.html_url || `https://github.com/${repoSlug}/releases`,
                    prerelease: picked.isPrerelease,
                    assetName: asset.name,
                    assetUrl: asset.browser_download_url,
                    assetSize: Number(asset.size || st.size),
                    expectedSha256: expectedSha,
                    verifiedSha256: actualSha,
                    downloadedFilePath: cachedPath,
                    installOnQuitPending: Boolean(cfg.auto_install_on_quit),
                    progress: { percent: 100, transferred: st.size, total: st.size, bytesPerSecond: 0 },
                    error: null,
                  });
                  if (!notifiedDownloadedVersions.has(picked.version)) {
                    notifiedDownloadedVersions.add(picked.version);
                    showOsNotification(
                      `AntigravityFlow v${picked.version} Ready to Install`,
                      'Update installer is verified and ready. Click to restart & update.'
                    );
                  }
                  return nextState;
                }
              }
            } catch (_) {}
          }
        }

        const availState = broadcast({
          status: 'available',
          lastCheckedAt: checkedAt,
          checkSource,
          availableVersion: picked.version,
          releaseName: rel.name || rel.tag_name,
          releaseNotes: rel.body || '',
          publishedAt: rel.published_at || null,
          releaseUrl: rel.html_url || `https://github.com/${repoSlug}/releases`,
          prerelease: picked.isPrerelease,
          assetName: asset ? asset.name : null,
          assetUrl: asset ? asset.browser_download_url : null,
          assetSize: asset ? Number(asset.size || 0) : 0,
          expectedSha256: expectedSha || null,
          verifiedSha256: null,
          downloadedFilePath: null,
          installOnQuitPending: false,
          progress: null,
          error: asset ? null : `Release v${picked.version} does not have a matching ${process.arch} Windows installer asset yet.`,
        });

        // Auto-download silently in background if enabled & asset exists
        if (asset && !manual && cfg.auto_download_updates === true && !isSkipped) {
          setImmediate(() => {
            downloadUpdate().catch(() => {});
          });
          return availState;
        }

        if (asset && !isSkipped && !notifiedAvailableVersions.has(picked.version)) {
          notifiedAvailableVersions.add(picked.version);
          showOsNotification(
            `AntigravityFlow v${picked.version} Available`,
            `A new ${picked.isPrerelease ? 'pre-release' : 'release'} update is available (you have v${currentVersion}). Click to view release notes & install.`
          );
        }

        return availState;
      } catch (err) {
        return broadcast({
          status: 'error',
          lastCheckedAt: new Date().toISOString(),
          error: err && err.message ? err.message : 'Unable to check for updates.',
        });
      } finally {
        activeCheckPromise = null;
      }
    })();

    return activeCheckPromise;
  }

  async function downloadUpdate() {
    if (activeDownloadPromise) return activeDownloadPromise;
    if (!state.assetUrl || !state.assetName) {
      if (state.releaseUrl && shell && shell.openExternal) {
        shell.openExternal(state.releaseUrl).catch(() => {});
      }
      return broadcast({
        status: 'error',
        error: 'No Windows installer asset found for this release architecture.',
      });
    }

    if (!fs.existsSync(updatesDir)) {
      fs.mkdirSync(updatesDir, { recursive: true });
    }
    const finalPath = path.join(updatesDir, state.assetName);
    const partPath = `${finalPath}.part`;

    activeDownloadAborted = false;
    activeDownloadPromise = (async () => {
      broadcast({
        status: 'downloading',
        error: null,
        progress: {
          percent: 0,
          transferred: 0,
          total: state.assetSize || 0,
          bytesPerSecond: 0,
        },
      });

      let writeStream = null;
      try {
        try { if (fs.existsSync(partPath)) fs.unlinkSync(partPath); } catch (_) {}

        const expectedSha = state.expectedSha256 || await resolveShaForSelectedAsset(
          { name: state.assetName, digest: null },
          activeReleaseAssets
        );
        if (!expectedSha) {
          throw new Error('Missing SHA-256 checksum for this release asset. Update blocked for security.');
        }

        const { res } = await httpRequestWithRedirects(state.assetUrl, {
          timeout: DOWNLOAD_TIMEOUT_MS,
          headers: {
            'Accept': 'application/octet-stream',
            'User-Agent': userAgent,
          },
          onRequest: (req) => {
            activeDownloadReq = req;
          },
        });

        if ((res.statusCode || 0) >= 400) {
          res.resume();
          throw new Error(`Download failed with HTTP status ${res.statusCode}.`);
        }

        const headerLen = Number(res.headers['content-length'] || 0);
        const totalBytes = headerLen || state.assetSize || 0;
        let transferred = 0;
        const startTime = Date.now();
        writeStream = fs.createWriteStream(partPath);

        await new Promise((resolve, reject) => {
          let settled = false;
          const fail = (err) => {
            if (settled) return;
            settled = true;
            try { writeStream.destroy(); } catch (_) {}
            reject(err);
          };

          res.on('data', (chunk) => {
            if (activeDownloadAborted) {
              res.destroy();
              return fail(new Error('Download cancelled by user.'));
            }
            transferred += chunk.length;
            const now = Date.now();
            if (now - lastProgressEmitMs >= 150 || (totalBytes > 0 && transferred >= totalBytes)) {
              lastProgressEmitMs = now;
              const elapsedSec = Math.max(0.1, (now - startTime) / 1000);
              const pct = totalBytes > 0 ? Math.min(99, Math.round((transferred / totalBytes) * 100)) : 0;
              broadcast({
                progress: {
                  percent: pct,
                  transferred,
                  total: totalBytes,
                  bytesPerSecond: Math.round(transferred / elapsedSec),
                },
              });
            }
          });

          res.on('error', fail);
          writeStream.on('error', fail);
          res.pipe(writeStream);
          writeStream.on('finish', () => {
            if (settled) return;
            settled = true;
            resolve();
          });
        });

        if (activeDownloadAborted) {
          throw new Error('Download cancelled by user.');
        }

        const st = fs.statSync(partPath);
        if (st.size <= 0 || (totalBytes > 0 && st.size !== totalBytes)) {
          throw new Error(`Incomplete installer download (${st.size} of ${totalBytes} bytes).`);
        }
        if (!verifyPeExecutableHeader(partPath)) {
          throw new Error('Downloaded file is not a valid Windows executable (failed MZ header check).');
        }

        const actualSha = await computeFileSha256(partPath);
        if (!expectedSha) {
          throw new Error('Missing expected SHA-256 checksum. Update blocked for security.');
        }
        if (actualSha !== expectedSha) {
          throw new Error(`Checksum mismatch (expected ${expectedSha.slice(0, 12)}..., got ${actualSha.slice(0, 12)}...).`);
        }

        try { if (fs.existsSync(finalPath)) fs.unlinkSync(finalPath); } catch (_) {}
        fs.renameSync(partPath, finalPath);
        cleanupOldUpdateFiles(state.assetName);

        const cfg = typeof readConfig === 'function' ? readConfig() : {};
        const doneState = broadcast({
          status: 'downloaded',
          downloadedFilePath: finalPath,
          expectedSha256: expectedSha || null,
          verifiedSha256: actualSha,
          assetSize: st.size,
          installOnQuitPending: Boolean(cfg.auto_install_on_quit),
          progress: {
            percent: 100,
            transferred: st.size,
            total: st.size,
            bytesPerSecond: 0,
          },
          error: null,
        });

        const ver = state.availableVersion || 'latest';
        if (!notifiedDownloadedVersions.has(ver)) {
          notifiedDownloadedVersions.add(ver);
          const mb = (st.size / (1024 * 1024)).toFixed(1);
          showOsNotification(
            `AntigravityFlow v${ver} Ready to Install`,
            `Verified installer (${mb} MB) downloaded. Click to install & restart AntigravityFlow.`
          );
        }

        return doneState;
      } catch (err) {
        try { if (writeStream) writeStream.destroy(); } catch (_) {}
        try { if (fs.existsSync(partPath)) fs.unlinkSync(partPath); } catch (_) {}
        if (activeDownloadAborted) {
          return broadcast({
            status: 'available',
            progress: null,
            error: null,
          });
        }
        return broadcast({
          status: 'error',
          progress: null,
          error: err && err.message ? err.message : 'Update download failed.',
        });
      } finally {
        activeDownloadReq = null;
        activeDownloadPromise = null;
      }
    })();

    return activeDownloadPromise;
  }

  function cancelDownload() {
    if (state.status !== 'downloading') return getState();
    activeDownloadAborted = true;
    if (activeDownloadReq) {
      try { activeDownloadReq.destroy(); } catch (_) {}
    }
    return broadcast({
      status: 'available',
      progress: null,
      error: null,
    });
  }

  function skipVersion(versionStr) {
    const cleanVer = String(versionStr || state.availableVersion || '').trim().replace(/^v/i, '');
    if (typeof updateConfig === 'function') {
      updateConfig({ skipped_update_version: cleanVer });
    }
    if (!cleanVer) {
      return broadcast({ skippedVersion: '' });
    }
    return broadcast({
      skippedVersion: cleanVer,
      status: state.availableVersion === cleanVer && state.status === 'available' ? 'up-to-date' : state.status,
    });
  }

  function resolveWindowsPowerShellExe() {
    const winDir = process.env.WINDIR || process.env.SystemRoot || 'C:\\Windows';
    const fullPath = path.join(winDir, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe');
    return fs.existsSync(fullPath) ? fullPath : 'powershell.exe';
  }

  function quoteWin32Arg(val) {
    const s = String(val === undefined || val === null ? '' : val);
    if (!s.length) return '""';
    return `"${s.replace(/(\\*)"/g, '$1$1\\"').replace(/(\\+)$/, '$1$1')}"`;
  }

  function quotePowerShellSingle(val) {
    return `'${String(val === undefined || val === null ? '' : val).replace(/'/g, "''")}'`;
  }

  function spawnDetachedWindowsUpdateHelper({ installerPath, appExePath, relaunch = true, silent = true, sync = false }) {
    if (!fs.existsSync(updatesDir)) {
      fs.mkdirSync(updatesDir, { recursive: true });
    }
    const helperPath = path.join(updatesDir, 'apply_update.ps1');
    const installDir = appExePath ? path.dirname(appExePath) : '';
    const logPath = path.join(updatesDir, 'apply_update.log');
    const psScript = [
      'param(',
      '  [Parameter(Mandatory=$true)][string]$Installer,',
      '  [Parameter(Mandatory=$true)][int]$ParentPid,',
      '  [string]$AppExe = "",',
      '  [string]$InstallDir = "",',
      '  [string]$LogFile = "",',
      '  [int]$Relaunch = 1,',
      '  [int]$Silent = 1',
      ')',
      '$ErrorActionPreference = "SilentlyContinue"',
      'Set-Location $env:TEMP',
      'function Write-UpdLog([string]$msg) {',
      '  if ($LogFile) {',
      '    try { Add-Content -Path $LogFile -Value ("[" + (Get-Date -Format o) + "] " + $msg) -Encoding UTF8 } catch {}',
      '  }',
      '}',
      'function Stop-AppLocks([string]$targetDir) {',
      '  Get-Process -Name "AntigravityFlow" -ErrorAction SilentlyContinue | ForEach-Object {',
      '    try {',
      '      $pPath = $_.Path',
      '      if (-not $targetDir -or -not $pPath -or $pPath.StartsWith($targetDir, [System.StringComparison]::OrdinalIgnoreCase)) {',
      '        Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue',
      '      }',
      '    } catch {}',
      '  }',
      '  Start-Sleep -Milliseconds 250',
      '  Get-Process -Name "AntigravityFlowDaemon" -ErrorAction SilentlyContinue | ForEach-Object {',
      '    try { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue } catch {}',
      '  }',
      '}',
      'Write-UpdLog "Waiting for ParentPid=$ParentPid and AntigravityFlowDaemon to exit (Silent=$Silent, Relaunch=$Relaunch)"',
      '$waitStart = Get-Date',
      '$deadline = $waitStart.AddSeconds(10)',
      'while ((Get-Date) -lt $deadline) {',
      '  $pMain = Get-Process -Id $ParentPid -ErrorAction SilentlyContinue',
      '  $pAll = Get-Process -Name "AntigravityFlow" -ErrorAction SilentlyContinue',
      '  $pDaemon = Get-Process -Name "AntigravityFlowDaemon" -ErrorAction SilentlyContinue',
      '  if (-not $pMain -and -not $pAll -and -not $pDaemon) { break }',
      '  if (((Get-Date) - $waitStart).TotalSeconds -ge 2.2) { Stop-AppLocks $InstallDir }',
      '  Start-Sleep -Milliseconds 200',
      '}',
      'Stop-AppLocks $InstallDir',
      'Start-Sleep -Milliseconds 400',
      'try { Unblock-File -LiteralPath $Installer -ErrorAction SilentlyContinue } catch {}',
      'if ($Silent -ne 1) {',
      '  Write-UpdLog "Launching installer visibly: $Installer"',
      '  $proc = $null',
      '  try { $proc = Start-Process -FilePath $Installer -WorkingDirectory $env:TEMP -PassThru } catch { Write-UpdLog "Visible launch error: $_"; $proc = $null }',
      '  if (-not $proc) {',
      '    Write-UpdLog "Start-Process returned null; falling back to cmd start"',
      '    Start-Process -FilePath "$env:WINDIR\\System32\\cmd.exe" -ArgumentList @("/c", "start", """""", ("`"" + $Installer + "`"")) -WorkingDirectory $env:TEMP -WindowStyle Hidden',
      '  }',
      '  exit 0',
      '}',
      'Write-UpdLog "Running silent installer: $Installer /S --updated"',
      '$proc = $null',
      'try { $proc = Start-Process -FilePath $Installer -ArgumentList @("/S", "--updated") -WorkingDirectory $env:TEMP -Wait -PassThru } catch { Write-UpdLog "Silent pass 1 error: $_"; $proc = $null }',
      '$code = if ($proc) { [int]$proc.ExitCode } else { -1 }',
      'Write-UpdLog "First silent pass ExitCode=$code"',
      'if ($code -ne 0) {',
      '  Stop-AppLocks $InstallDir',
      '  Start-Sleep -Milliseconds 1200',
      '  Write-UpdLog "Retrying silent installer pass 2"',
      '  try { $proc = Start-Process -FilePath $Installer -ArgumentList @("/S", "--updated") -WorkingDirectory $env:TEMP -Wait -PassThru } catch { Write-UpdLog "Silent pass 2 error: $_"; $proc = $null }',
      '  $code = if ($proc) { [int]$proc.ExitCode } else { -1 }',
      '  Write-UpdLog "Second silent pass ExitCode=$code"',
      '}',
      'if ($code -ne 0) {',
      '  Write-UpdLog "Silent install returned $code; falling back to visible installer"',
      '  Start-Process -FilePath $Installer -WorkingDirectory $env:TEMP',
      '  exit 0',
      '}',
      'if ($Relaunch -eq 1) {',
      '  $targetExe = $AppExe',
      '  if (-not $targetExe -or -not (Test-Path $targetExe)) {',
      '    $candidate = Join-Path $env:LOCALAPPDATA "Programs\\AntigravityFlow\\AntigravityFlow.exe"',
      '    if (Test-Path $candidate) { $targetExe = $candidate }',
      '  }',
      '  if ($targetExe -and (Test-Path $targetExe)) {',
      '    Start-Sleep -Milliseconds 500',
      '    Write-UpdLog "Relaunching updated app: $targetExe"',
      '    Start-Process -FilePath $targetExe -WorkingDirectory (Split-Path -Parent $targetExe)',
      '  }',
      '}',
    ].join('\r\n');

    fs.writeFileSync(helperPath, psScript, 'utf8');
    // Launch apply_update.ps1 via a short-lived non-detached PowerShell Start-Process call.
    // On Windows, spawning powershell.exe directly with detached:true exits immediately (code 0)
    // without executing -File, whereas Start-Process cleanly detaches and survives app.exit(0).
    const psExe = resolveWindowsPowerShellExe();
    const argLine = [
      '-NoProfile',
      '-NonInteractive',
      '-ExecutionPolicy',
      'Bypass',
      '-WindowStyle',
      'Hidden',
      '-File',
      helperPath,
      '-Installer',
      installerPath,
      '-ParentPid',
      String(process.pid),
      '-AppExe',
      appExePath || '',
      '-InstallDir',
      installDir || '',
      '-LogFile',
      logPath,
      '-Relaunch',
      relaunch ? '1' : '0',
      '-Silent',
      silent ? '1' : '0',
    ].map(quoteWin32Arg).join(' ');
    const launchCmd = [
      "$ErrorActionPreference = 'Stop'",
      `Start-Process -FilePath ${quotePowerShellSingle(psExe)} -WindowStyle Hidden -WorkingDirectory ${quotePowerShellSingle(updatesDir)} -ArgumentList ${quotePowerShellSingle(argLine)}`,
    ].join('\r\n');
    const encodedLaunch = Buffer.from(launchCmd, 'utf16le').toString('base64');
    const launcherArgs = [
      '-NoProfile',
      '-NonInteractive',
      '-ExecutionPolicy',
      'Bypass',
      '-WindowStyle',
      'Hidden',
      '-EncodedCommand',
      encodedLaunch,
    ];

    if (sync) {
      try {
        const res = spawnSync(psExe, launcherArgs, {
          cwd: updatesDir,
          detached: false,
          stdio: 'ignore',
          windowsHide: true,
          timeout: 3000,
        });
        return !res.error && res.status === 0;
      } catch (_) {
        return false;
      }
    }

    return new Promise((resolve) => {
      let settled = false;
      let child = null;
      const done = (ok) => {
        if (settled) return;
        settled = true;
        resolve(ok);
      };
      const timer = setTimeout(() => {
        try { if (child) child.kill(); } catch (_) {}
        done(false);
      }, 4500);
      try {
        child = spawn(psExe, launcherArgs, {
          cwd: updatesDir,
          detached: false,
          stdio: 'ignore',
          windowsHide: true,
        });
        child.once('exit', (code) => {
          clearTimeout(timer);
          done(code === 0);
        });
        child.once('error', () => {
          clearTimeout(timer);
          done(false);
        });
      } catch (_) {
        clearTimeout(timer);
        done(false);
      }
    });
  }

  async function installUpdate({ interactive = false, silent = true, relaunch = true } = {}) {
    const filePath = state.downloadedFilePath;
    if (!filePath || !fs.existsSync(filePath)) {
      return { success: false, error: 'Downloaded installer file is missing. Please download the update again.' };
    }

    try {
      if (!verifyPeExecutableHeader(filePath)) {
        return { success: false, error: 'Installer verification failed (invalid PE executable).' };
      }
      if (!state.expectedSha256) {
        return { success: false, error: 'Installer SHA-256 checksum is missing. Please re-check for updates.' };
      }
      const actualSha = await computeFileSha256(filePath);
      if (actualSha !== String(state.expectedSha256).trim().toLowerCase()) {
        return { success: false, error: 'Installer SHA-256 verification failed. Please re-download.' };
      }
    } catch (e) {
      return { success: false, error: e.message };
    }

    if (typeof updateConfig === 'function') {
      updateConfig({ skipped_update_version: '' });
    }

    // In unpackaged dev checkouts, launch installer without tearing down source workspace
    if (!app.isPackaged) {
      try {
        const openErr = await shell.openPath(filePath);
        if (openErr) return { success: false, error: openErr };
        return {
          success: true,
          mode: 'interactive-dev',
          message: 'Launched downloaded installer (running from source checkout).',
        };
      } catch (err) {
        return { success: false, error: err.message };
      }
    }

    // Packaged production build: wait until UI + daemon close cleanly, then run silent NSIS in-place upgrade (+ relaunch)
    const useSilent = interactive ? false : Boolean(silent);
    broadcast({ status: 'installing', installOnQuitPending: false });
    try {
      const exePath = app.getPath('exe');
      const helperOk = await spawnDetachedWindowsUpdateHelper({
        installerPath: filePath,
        appExePath: exePath,
        relaunch,
        silent: useSilent,
      });
      if (!helperOk) {
        const openErr = await shell.openPath(filePath);
        if (openErr) {
          return broadcast({ status: 'error', error: `Failed to launch installer: ${openErr}` });
        }
      }
    } catch (err) {
      try {
        const openErr = await shell.openPath(filePath);
        if (!openErr) {
          if (typeof onShutdownForInstall === 'function') onShutdownForInstall();
          return { success: true, mode: 'shell-fallback' };
        }
      } catch (_) {}
      return broadcast({ status: 'error', error: `Failed to start update installer: ${err.message}` });
    }

    if (typeof onShutdownForInstall === 'function') {
      onShutdownForInstall();
    }
    return { success: true, mode: useSilent ? (relaunch ? 'silent-relaunch' : 'silent-quit') : 'interactive' };
  }

  function maybeInstallOnQuit() {
    if (!app.isPackaged) return false;
    if (state.status !== 'downloaded' || !state.downloadedFilePath) return false;
    const cfg = typeof readConfig === 'function' ? readConfig() : {};
    if (!cfg.auto_install_on_quit) return false;
    try {
      if (!state.expectedSha256) {
        return false;
      }
      if (!fs.existsSync(state.downloadedFilePath) || !verifyPeExecutableHeader(state.downloadedFilePath)) {
        return false;
      }
      const actualSha = computeFileSha256Sync(state.downloadedFilePath);
      if (actualSha !== String(state.expectedSha256).trim().toLowerCase()) {
        return false;
      }
      return spawnDetachedWindowsUpdateHelper({
        installerPath: state.downloadedFilePath,
        appExePath: app.getPath('exe'),
        relaunch: false,
        silent: true,
        sync: true,
      });
    } catch (_) {
      return false;
    }
  }

  function scheduleNextRecurringCheck(delayMs) {
    if (checkTimer) {
      clearTimeout(checkTimer);
      checkTimer = null;
    }
    // Cap individual setTimeout delay at 24 days to avoid 32-bit signed int overflow
    const MAX_CHUNK_MS = 20 * 24 * 3600 * 1000;
    if (delayMs > MAX_CHUNK_MS) {
      checkTimer = setTimeout(() => scheduleNextRecurringCheck(delayMs - MAX_CHUNK_MS), MAX_CHUNK_MS);
      return;
    }
    checkTimer = setTimeout(() => {
      checkForUpdates({ manual: false }).catch(() => {}).finally(() => {
        const latestCfg = typeof readConfig === 'function' ? readConfig() : {};
        configureScheduler(latestCfg, { runStartupCheck: false });
      });
    }, delayMs);
  }

  function configureScheduler(cfg = {}, { runStartupCheck = false } = {}) {
    if (checkTimer) {
      clearTimeout(checkTimer);
      checkTimer = null;
    }
    if (startupTimer) {
      clearTimeout(startupTimer);
      startupTimer = null;
    }

    const activeChannel = cfg.update_channel === 'beta' ? 'beta' : 'stable';
    const nextSkipped = cfg.skipped_update_version !== undefined ? String(cfg.skipped_update_version || '') : state.skippedVersion;
    broadcast({
      channel: activeChannel,
      skippedVersion: nextSkipped,
      installOnQuitPending: state.status === 'downloaded' && Boolean(cfg.auto_install_on_quit),
    });

    const autoCheck = cfg.auto_check_updates !== false;
    const hoursRaw = cfg.update_check_interval_hours !== undefined ? Number(cfg.update_check_interval_hours) : 24;
    if (!autoCheck || hoursRaw === 0) return;

    const intervalMs = Math.max(1, Number.isFinite(hoursRaw) ? hoursRaw : 24) * 3600 * 1000;
    if (runStartupCheck) {
      startupTimer = setTimeout(() => {
        checkForUpdates({ manual: false }).catch(() => {});
      }, 8000);
    }
    scheduleNextRecurringCheck(intervalMs);
  }

  function dispose() {
    if (checkTimer) clearTimeout(checkTimer);
    if (startupTimer) clearTimeout(startupTimer);
    checkTimer = null;
    startupTimer = null;
    if (activeDownloadReq) {
      activeDownloadAborted = true;
      try { activeDownloadReq.destroy(); } catch (_) {}
    }
  }

  return {
    getState,
    subscribe,
    checkForUpdates,
    downloadUpdate,
    cancelDownload,
    skipVersion,
    installUpdate,
    maybeInstallOnQuit,
    configureScheduler,
    dispose,
  };
}

module.exports = {
  DEFAULT_REPO,
  UPDATE_MANIFEST_FILENAME,
  parseGithubRepo,
  parseSemver,
  compareSemver,
  parseAtomReleases,
  normalizeManifestToRelease,
  selectReleaseForChannel,
  selectWindowsInstallerAsset,
  parseSha256Sums,
  extractAssetSha256,
  verifyPeExecutableHeader,
  computeFileSha256,
  createUpdater,
};
