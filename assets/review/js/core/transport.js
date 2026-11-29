/* Core transport, bridge connection, capability probes, asset cache, and event-driven host sync. */
if (!document.body.hasAttribute('data-ds-dark-theme') && window.matchMedia
    && window.matchMedia('(prefers-color-scheme: dark)').matches) {
  document.body.setAttribute('data-ds-dark-theme', '');
}

const $ = s => document.querySelector(s);
const uid = () => ((window.crypto && crypto.randomUUID)
  ? crypto.randomUUID()
  : 'f' + Math.random().toString(16).slice(2) + Date.now().toString(16));
const shellQuote = value => "'" + String(value).replace(/'/g, "'\\''") + "'";

let review = null;
let canCommand = false;
let canDraft = false;
let canUpload = false;
let workbenchReady = false;
let recoveryReady = false;
let noteTimer = null;
let noteLastText = '';
let pulseCount = 0;
let lastPulseAt = null;

function drawPulse() {
  const el = $('#pulseState');
  if (el) el.textContent = '变化戳：' + (pulseCount ? pulseCount + ' 次 · 最后 ' + lastPulseAt : '还没收到');
}

function note(text, kind) {
  clearTimeout(noteTimer);
  const el = $('#message');
  if (!el) return;
  el.textContent = text || '';
  el.className = kind || '';
  if (!text) { noteLastText = ''; return; }
  if (text !== noteLastText) noteLastText = text;
  const ttl = kind === 'error' ? 8000 : kind === 'warn' ? 6000 : 3200;
  noteTimer = setTimeout(() => { el.textContent = ''; el.className = ''; noteLastText = ''; }, ttl);
}

const BRIDGE_TIMEOUT_MS = 2500;
function connectWithTimeout(ms) {
  return new Promise(resolve => {
    let done = false;
    const finish = value => { if (!done) { done = true; resolve(value); } };
    setTimeout(() => finish(null), ms);
    try { ReviewBridge.connect().then(finish, () => finish(null)); } catch (error) { finish(null); }
  });
}

function sayReadOnly(why) {
  const bridgeEl = $('#bridgeState');
  if (bridgeEl) {
    bridgeEl.textContent = why;
    bridgeEl.classList.add('readonly-warn');
  }
  note(why, 'warn');
  const attachBtn = $('#attachRefBtn');
  if (attachBtn) attachBtn.hidden = true;
}

function hasCapability(cap) {
  return Array.isArray(review && review.capabilities) && review.capabilities.includes(cap);
}

async function readDraftFromBridge(draftRel) {
  if (!review) return null;
  if (typeof review.draftRead === 'function') {
    const res = await review.draftRead();
    return (res && Object.prototype.hasOwnProperty.call(res, 'draft')) ? res.draft : res;
  }
  if (typeof review.readText === 'function' && draftRel) {
    const raw = await review.readText(draftRel, { optional: true });
    return raw ? JSON.parse(raw) : null;
  }
  return null;
}

const FOCUS_SYNC_THROTTLE_MS = 2000;
let lastFocusSyncAt = 0;
function resetFocusSyncThrottle() { lastFocusSyncAt = 0; }

function registerHostSyncListener(handler) {
  if (review && typeof review.on === 'function') {
    review.on('changed', () => handler());
  }
  window.addEventListener('focus', () => {
    if (document.hidden) return;
    const now = Date.now();
    if (now - lastFocusSyncAt < FOCUS_SYNC_THROTTLE_MS) return;
    lastFocusSyncAt = now;
    void handler();
  });
}

const assetVersion = a => String((a && (a.version || a.sha256)) || '').slice(0, 12);
const assetUrls = new Map();
const assetFailures = new Set();
const missingPreviews = new Set();

function previewKeyOf(rel) {
  const m = String(rel || '').match(/_internal\/03_png_preview\/pages\/([^/]+)\.png$/);
  return m ? m[1] : '';
}

function renderPreviewMissing() {
  const box = $('#previewMissing');
  if (!box || typeof page !== 'function') return;
  box.hidden = !missingPreviews.has(page().key);
}

async function assetFor(rel, v) {
  if (!review || !rel) return '';
  const cacheKey = rel + '\u0000' + (v == null ? '' : String(v));
  if (assetUrls.has(cacheKey)) return assetUrls.get(cacheKey);
  let url = '';
  try {
    url = await review.asset(rel, v ? { v: String(v) } : undefined);
  } catch (error) {
    try { url = await review.asset(rel); } catch (fallbackError) { url = ''; }
    if (!url) {
      const key = previewKeyOf(rel);
      if (key) missingPreviews.add(key);
      if (!assetFailures.has(rel)) { assetFailures.add(rel); note('这一页的预览还没生成', 'warn'); }
      renderPreviewMissing();
      return '';
    }
  }
  if (url) {
    assetUrls.set(cacheKey, url);
    const key = previewKeyOf(rel);
    if (key) missingPreviews.delete(key);
  }
  return url;
}
