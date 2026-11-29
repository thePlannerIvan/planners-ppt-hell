/* Slides SVG selection, marquee multi-select, unified drag/snap/nudge, undo/redo, icon bar, and canvas image tools. */
var selectedReviewId = null;
let selectedReviewIds = [];
let dragState = null;
let marqueeState = null;
let resizeState = null;
let inlineEditorState = null;
let nudgeUndoBurst = { timer: null, pageKey: null, selectionKey: null };

function clearNudgeBurst() {
  if (nudgeUndoBurst.timer) clearTimeout(nudgeUndoBurst.timer);
  nudgeUndoBurst = { timer: null, pageKey: null, selectionKey: null };
}

function setSelection(ids) {
  const unique = [];
  for (const id of ids || []) {
    if (id && !unique.includes(id)) unique.push(id);
  }
  selectedReviewIds = unique;
  selectedReviewId = unique[0] || null;
}

function syncSelectionState() {
  if (selectedReviewId === null && selectedReviewIds.length) {
    selectedReviewIds = [];
    return [];
  }
  if (selectedReviewId && !selectedReviewIds.includes(selectedReviewId)) {
    selectedReviewIds = [selectedReviewId];
  }
  const alive = [];
  for (const id of selectedReviewIds) {
    const el = findSvgEl(id);
    if (el && el.dataset.deleted !== '1') alive.push(id);
  }
  selectedReviewIds = alive;
  selectedReviewId = alive[0] || null;
  return alive.map(findSvgEl);
}

function getSelectedElements() {
  return syncSelectionState();
}

function extractTextState(el) {
  const tspans = [...el.querySelectorAll(':scope > tspan')];
  if (tspans.length) {
    const lines = tspans.map(t => t.textContent || '');
    return { isMulti: true, lines, text: lines.join('\n') };
  }
  return { isMulti: false, lines: [el.textContent || ''], text: el.textContent || '' };
}

function resolveDomDyStep(el, tspans) {
  for (let i = tspans.length - 1; i >= 0; i--) {
    const rawDy = tspans[i].getAttribute('dy');
    if (rawDy) {
      const val = parseFloat(rawDy);
      if (Number.isFinite(val) && val > 0) return rawDy;
    }
  }
  if (tspans.length >= 2) {
    const y1 = parseFloat(tspans[tspans.length - 2].getAttribute('y') || 'NaN');
    const y2 = parseFloat(tspans[tspans.length - 1].getAttribute('y') || 'NaN');
    if (Number.isFinite(y1) && Number.isFinite(y2) && y2 > y1) {
      return String(Math.round((y2 - y1) * 100) / 100);
    }
  }
  return String(Math.round(readFontSize(el) * 1.35 * 100) / 100);
}

function applyTextToDom(el, newText, lines) {
  const tspans = [...el.querySelectorAll(':scope > tspan')];
  const arr = Array.isArray(lines) ? lines : String(newText ?? '').split('\n');
  if (!tspans.length && arr.length <= 1) {
    el.textContent = arr[0] ?? '';
    return;
  }
  const ns = 'http://www.w3.org/2000/svg';
  const doc = el.ownerDocument;
  const dyStep = resolveDomDyStep(el, tspans);
  if (!tspans.length) {
    el.textContent = '';
    arr.forEach((lineText, idx) => {
      const span = doc.createElementNS(ns, 'tspan');
      const xAttr = el.getAttribute('x');
      if (xAttr !== null) span.setAttribute('x', xAttr);
      span.setAttribute('dy', idx === 0 ? '0' : dyStep);
      span.textContent = lineText;
      el.appendChild(span);
    });
    return;
  }
  const count = Math.min(arr.length, tspans.length);
  for (let i = 0; i < count; i++) tspans[i].textContent = arr[i];
  if (arr.length < tspans.length) {
    for (let i = arr.length; i < tspans.length; i++) tspans[i].remove();
  } else if (arr.length > tspans.length) {
    const template = tspans[tspans.length - 1];
    for (let i = tspans.length; i < arr.length; i++) {
      const cloned = template.cloneNode(false);
      cloned.removeAttribute('id');
      cloned.removeAttribute('data-orig-id');
      cloned.removeAttribute('data-workbench-id');
      cloned.removeAttribute('data-review-id');
      cloned.removeAttribute('y');
      if (!cloned.hasAttribute('x') && el.getAttribute('x') !== null) cloned.setAttribute('x', el.getAttribute('x'));
      cloned.setAttribute('dy', dyStep);
      cloned.textContent = arr[i];
      el.appendChild(cloned);
    }
  }
}

function readFontSize(el) {
  const attr = el.getAttribute('font-size');
  if (attr && !isNaN(parseFloat(attr))) return Math.round(parseFloat(attr));
  const style = el.getAttribute('style') || '';
  const m = style.match(/font-size\s*:\s*([0-9.]+)/i);
  if (m) return Math.round(parseFloat(m[1]));
  try {
    const comp = window.getComputedStyle(el).fontSize;
    if (comp && !isNaN(parseFloat(comp))) return Math.round(parseFloat(comp));
  } catch (e) {}
  return 24;
}

function applyFontSizeToDom(el, fs) {
  const val = String(Math.round(fs));
  el.setAttribute('font-size', val);
  const st = el.getAttribute('style');
  if (st && /font-size/i.test(st)) {
    el.setAttribute('style', st.replace(/font-size\s*:\s*[^;]+/i, 'font-size:' + val + 'px'));
  }
  el.querySelectorAll(':scope > tspan[font-size]').forEach(t => t.setAttribute('font-size', val));
}

function normalizeFontWeight(raw) {
  const s = String(raw || '').trim().toLowerCase();
  if (!s || s === 'normal') return '400';
  if (s === 'bold') return '700';
  const n = parseInt(s, 10);
  return Number.isFinite(n) ? String(n) : '400';
}

function readFontWeight(el) {
  const attr = el.getAttribute('font-weight');
  if (attr) return normalizeFontWeight(attr);
  const style = el.getAttribute('style') || '';
  const m = style.match(/font-weight\s*:\s*([^;]+)/i);
  if (m) return normalizeFontWeight(m[1]);
  try {
    return normalizeFontWeight(window.getComputedStyle(el).fontWeight);
  } catch (e) {
    return '400';
  }
}

function isBoldWeight(weight) {
  const n = parseInt(normalizeFontWeight(weight), 10);
  return Number.isFinite(n) && n >= 600;
}

function applyFontWeightToDom(el, weight) {
  const val = normalizeFontWeight(weight);
  el.setAttribute('font-weight', val);
  const st = el.getAttribute('style');
  if (st && /font-weight/i.test(st)) {
    el.setAttribute('style', st.replace(/font-weight\s*:\s*[^;]+/i, 'font-weight:' + val));
  }
  el.querySelectorAll(':scope > tspan[font-weight]').forEach(t => t.setAttribute('font-weight', val));
}

function normalizeColorHex(raw) {
  const s = String(raw || '').trim();
  if (!s || s === 'none' || s === 'transparent' || /^url\(/i.test(s)) return null;
  if (/^#[0-9a-f]{6}$/i.test(s)) return s.toUpperCase();
  const short = s.match(/^#([0-9a-f]{3})$/i);
  if (short) {
    return ('#' + short[1].split('').map(c => c + c).join('')).toUpperCase();
  }
  const rgb = s.match(/^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i);
  if (rgb) {
    const hex = [rgb[1], rgb[2], rgb[3]].map(v => Math.max(0, Math.min(255, Number(v))).toString(16).padStart(2, '0')).join('');
    return '#' + hex.toUpperCase();
  }
  return null;
}

function readFillColor(el) {
  const attr = normalizeColorHex(el.getAttribute('fill'));
  if (attr) return attr;
  const style = el.getAttribute('style') || '';
  const m = style.match(/(?:^|;)\s*fill\s*:\s*([^;]+)/i);
  if (m) {
    const parsed = normalizeColorHex(m[1]);
    if (parsed) return parsed;
  }
  try {
    const comp = normalizeColorHex(window.getComputedStyle(el).fill);
    if (comp) return comp;
  } catch (e) {}
  return '#111111';
}

function applyFillToDom(el, color) {
  const val = normalizeColorHex(color) || String(color);
  el.setAttribute('fill', val);
  const st = el.getAttribute('style');
  if (st && /(?:^|;)\s*fill\s*:/i.test(st)) {
    el.setAttribute('style', st.replace(/((?:^|;)\s*)fill\s*:\s*[^;]+/i, '$1fill:' + val));
  }
  el.querySelectorAll(':scope > tspan[fill]').forEach(t => t.setAttribute('fill', val));
}

function applyDeltaToDom(el, dx, dy) {
  if (!el.dataset.origTransformSaved) {
    el.dataset.origTransform = el.getAttribute('transform') || '';
    el.dataset.origTransformSaved = '1';
  }
  const base = el.dataset.origTransform || '';
  if (Math.abs(dx) < 0.05 && Math.abs(dy) < 0.05) {
    if (base) el.setAttribute('transform', base);
    else el.removeAttribute('transform');
  } else {
    const tr = 'translate(' + Math.round(dx) + ', ' + Math.round(dy) + ')';
    el.setAttribute('transform', base ? (tr + ' ' + base) : tr);
  }
}

function applyDeleteToDom(el, deleted) {
  if (deleted) {
    el.style.display = 'none';
    el.dataset.deleted = '1';
  } else {
    el.style.display = '';
    delete el.dataset.deleted;
  }
}

function applyImageRelToDom(el, rel, ver) {
  if (!rel) return;
  const xlink = 'http://www.w3.org/1999/xlink';
  el.setAttribute('data-project-rel', rel);
  if (ver) el.setAttribute('data-project-ver', ver);
  if (typeof assetFor === 'function') {
    assetFor(rel, ver || '').then(url => {
      if (url) {
        el.setAttribute('href', url);
        el.setAttributeNS(xlink, 'xlink:href', url);
      }
    });
  }
}

function applySvgEditToElement(el, edit, { live = true } = {}) {
  if (edit.deleted) {
    if (live) applyDeleteToDom(el, true);
    else el.remove();
    return;
  }
  if (live) applyDeleteToDom(el, false);
  if (edit.text_nodes && typeof applyTextNodes === 'function') applyTextNodes(el, edit.text_nodes);
  else if (edit.text !== undefined && edit.text !== null) applyTextToDom(el, edit.text, edit.lines);
  if (edit.font_size !== undefined && edit.font_size !== null) applyFontSizeToDom(el, edit.font_size);
  if (edit.font_weight !== undefined && edit.font_weight !== null && typeof applyFontWeightToDom === 'function') {
    applyFontWeightToDom(el, edit.font_weight);
  }
  if (edit.fill !== undefined && edit.fill !== null && typeof applyFillToDom === 'function') {
    applyFillToDom(el, edit.fill);
  }
  if (edit.dx || edit.dy) applyDeltaToDom(el, edit.dx || 0, edit.dy || 0);
  if (edit.preserve_aspect_ratio) el.setAttribute('preserveAspectRatio', edit.preserve_aspect_ratio);
  if (edit.x !== undefined && edit.x !== null) el.setAttribute('x', String(edit.x));
  if (edit.y !== undefined && edit.y !== null) el.setAttribute('y', String(edit.y));
  if (edit.width !== undefined && edit.width !== null) el.setAttribute('width', String(edit.width));
  if (edit.height !== undefined && edit.height !== null) el.setAttribute('height', String(edit.height));
  if (edit.asset_rel) {
    if (live) applyImageRelToDom(el, edit.asset_rel, edit.asset_ver);
    else {
      el.setAttribute('data-project-rel', edit.asset_rel);
      if (edit.asset_ver) el.setAttribute('data-project-ver', edit.asset_ver);
    }
  }
}

function replaySvgEditsOnDom() {
  const p = page(), s = state[p.key];
  (s.svg_edits || []).forEach(edit => {
    const el = findSvgEl(edit.review_id);
    if (el) applySvgEditToElement(el, edit, { live: true });
  });
}

function getOrCreateEditRecord(el) {
  const p = page(), s = state[p.key];
  const rid = el.getAttribute('data-review-id');
  const tag = el.tagName.toLowerCase();
  let rec = s.svg_edits.find(x => x.review_id === rid);
  if (!rec) {
    const tState = tag === 'text' ? extractTextState(el) : { text: null, lines: null };
    rec = {
      review_id: rid,
      tag,
      orig_text: tState.text,
      orig_lines: tState.lines,
      orig_font_size: tag === 'text' ? readFontSize(el) : null,
      orig_font_weight: tag === 'text' ? readFontWeight(el) : null,
      orig_fill: tag === 'text' ? readFillColor(el) : null,
      dx: 0,
      dy: 0
    };
    s.svg_edits.push(rec);
  }
  return rec;
}

function pruneNoopEditRecord(rid) {
  const s = state[page().key];
  s.svg_edits = s.svg_edits.filter(rec => {
    if (rec.review_id !== rid) return true;
    const isDeleted = !!rec.deleted;
    const textChanged = (rec.text !== undefined && rec.text !== rec.orig_text)
      || (Array.isArray(rec.lines) && JSON.stringify(rec.lines) !== JSON.stringify(rec.orig_lines));
    const fsChanged = rec.font_size !== undefined && rec.font_size !== rec.orig_font_size;
    const fwChanged = rec.font_weight !== undefined && rec.font_weight !== rec.orig_font_weight;
    const fillChanged = rec.fill !== undefined && rec.fill !== rec.orig_fill;
    const posChanged = Math.abs(rec.dx || 0) >= 0.5 || Math.abs(rec.dy || 0) >= 0.5;
    const imgChanged = !!rec.asset_rel || !!rec.preserve_aspect_ratio
      || rec.x !== undefined || rec.y !== undefined
      || rec.width !== undefined || rec.height !== undefined;
    return isDeleted || textChanged || fsChanged || fwChanged || fillChanged || posChanged || imgChanged || !!rec.text_nodes;
  });
}

function pushHistorySnapshot() {
  const s = state[page().key];
  s.edit_history.push(structuredClone(s.svg_edits));
  if (s.edit_history.length > 25) s.edit_history.shift();
  s.redo_history = [];
}

function unionClientRect(elements) {
  let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
  for (const el of elements) {
    const r = el.getBoundingClientRect();
    if (!r.width && !r.height) continue;
    if (r.left < left) left = r.left;
    if (r.top < top) top = r.top;
    if (r.right > right) right = r.right;
    if (r.bottom > bottom) bottom = r.bottom;
  }
  if (!Number.isFinite(left)) return null;
  return { left, top, right, bottom, width: right - left, height: bottom - top };
}

function updateHighlightOverlay() {
  const box = $('#elHighlightBox');
  if (!box) return;
  const selectedEls = getSelectedElements();
  if (!selectedEls.length || previous) {
    box.hidden = true;
    return;
  }
  const previewRect = $('#preview').getBoundingClientRect();
  const unionRect = unionClientRect(selectedEls);
  if (!previewRect.width || !unionRect || (!unionRect.width && !unionRect.height)) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  const left = ((unionRect.left - previewRect.left) / previewRect.width) * 100;
  const top = ((unionRect.top - previewRect.top) / previewRect.height) * 100;
  const width = (unionRect.width / previewRect.width) * 100;
  const height = (unionRect.height / previewRect.height) * 100;
  Object.assign(box.style, {
    left: Math.max(0, left) + '%',
    top: Math.max(0, top) + '%',
    width: Math.min(100, Math.max(0.8, width)) + '%',
    height: Math.min(100, Math.max(0.8, height)) + '%'
  });
  const isSingleImage = selectedEls.length === 1 && selectedEls[0].tagName.toLowerCase() === 'image';
  box.querySelectorAll('.el-resize-handle').forEach(h => { h.hidden = !isSingleImage; });
}

function positionInlineCanvasEditor() {
  const session = inlineEditorState, editor = $('#inlineCanvasEditor'), el = session && session.el;
  if (!session || !el || editor.hidden) return;
  const previewRect = $('#preview').getBoundingClientRect();
  let elRect = el.getBoundingClientRect();
  if (!previewRect.width) return;
  if (elRect.width) session.lastRect = elRect;
  else elRect = session.lastRect || { left: previewRect.left, top: previewRect.top, width: 84, height: 28 };
  const left = Math.max(0, elRect.left - previewRect.left - 4);
  const top = Math.max(0, elRect.top - previewRect.top - 4);
  const width = Math.min(previewRect.width - left, Math.max(84, elRect.width + 18));
  const height = Math.max(28, elRect.height + 10);
  const style = getComputedStyle(el);
  const matrix = el.getScreenCTM();
  const fontScale = matrix ? Math.hypot(matrix.a, matrix.b) : 1;
  Object.assign(editor.style, {
    left: left + 'px', top: top + 'px', width: width + 'px', height: height + 'px',
    font: style.font, fontSize: (parseFloat(style.fontSize) * fontScale) + 'px', lineHeight: '1.12',
    letterSpacing: style.letterSpacing === 'normal' ? 'normal' : (parseFloat(style.letterSpacing) * fontScale) + 'px',
    textAlign: style.textAnchor === 'middle' ? 'center' : 'left'
  });
}

function endInlineTextEdit(commit = true) {
  const session = inlineEditorState;
  if (!session) return;
  const editor = $('#inlineCanvasEditor');
  const p = data.pages.find(p => p.key === session.pageKey), s = state[p.key];
  if (commit) commitInlineTextEditorValue();
  if (!commit && session.dirty) {
    s.svg_edits = session.historyBefore || [];
    mountInlineSvg(p);
  } else if (commit) {
    pruneNoopEditRecord(session.reviewId);
    if (session.dirty && JSON.stringify(s.svg_edits) === JSON.stringify(session.historyBefore)) s.edit_history.pop();
    updateToolbarSelection();
  }
  editor.hidden = true;
  editor.value = '';
  editor.removeAttribute('data-review-id');
  inlineEditorState = null;
  if (commit) { updateHighlightOverlay(); updateToolbarSelection(); }
}

function ensureInlineEditHistory() {
  const session = inlineEditorState;
  if (!session || session.dirty) return;
  session.historyBefore = structuredClone(state[page().key].svg_edits);
  pushHistorySnapshot();
  session.dirty = true;
}

function commitInlineTextEditorValue() {
  const session = inlineEditorState, editor = $('#inlineCanvasEditor');
  if (!session || editor.hidden) return;
  const el = session.el;
  ensureInlineEditHistory();
  const rec = getOrCreateEditRecord(el);
  delete rec.text_nodes;
  const tspans = [...el.querySelectorAll(':scope > tspan')];
  const rawVal = editor.value;
  if (tspans.length > 0 || rawVal.includes('\n')) {
    const lines = rawVal.split('\n');
    rec.lines = lines;
    rec.text = lines.join('\n');
  } else {
    rec.text = rawVal;
    delete rec.lines;
  }
  applyTextToDom(el, rec.text, rec.lines);
  pruneNoopEditRecord(session.reviewId);
  updateToolbarSelection();
  positionInlineCanvasEditor();
  updateRail([page().key]);
  status();
}

function applyInlineTextEditorValue() {
  ensureInlineEditHistory();
  retainRecoveryDraft();
  if (!inlineEditorState?.composing) commitInlineTextEditorValue();
}

function startInlineTextEdit(el) {
  if (!el || el.tagName.toLowerCase() !== 'text' || previous) return;
  if (inlineEditorState && inlineEditorState.el === el) { $('#inlineCanvasEditor').focus(); return; }
  endInlineTextEdit(true);
  setSelection([el.getAttribute('data-review-id')]);
  const text = extractTextState(el);
  const editor = $('#inlineCanvasEditor');
  inlineEditorState = { el, pageKey: page().key, reviewId: selectedReviewId, dirty: false, historyBefore: null, composing: false };
  editor.wrap = 'off';
  editor.value = text.text;
  editor.hidden = false;
  editor.setAttribute('data-review-id', selectedReviewId);
  positionInlineCanvasEditor();
  editor.focus();
  editor.select();
  updateToolbarSelection();
  positionInlineCanvasEditor();
}

$('#inlineCanvasEditor').oninput = applyInlineTextEditorValue;
$('#inlineCanvasEditor').oncompositionstart = () => { if (inlineEditorState) inlineEditorState.composing = true; };
$('#inlineCanvasEditor').oncompositionend = () => {
  if (inlineEditorState) inlineEditorState.composing = false;
  commitInlineTextEditorValue();
};
$('#inlineCanvasEditor').onkeydown = e => {
  if (e.isComposing || inlineEditorState?.composing) return;
  if (e.key === 'Escape') { e.preventDefault(); endInlineTextEdit(false); return; }
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); endInlineTextEdit(true); e.target.blur(); }
};
$('#inlineCanvasEditor').onblur = () => endInlineTextEdit(true);

function closeColorPopover() {
  const pop = $('#colorPalettePopover');
  if (pop) pop.hidden = true;
  const btn = $('#textColorBtn');
  if (btn) btn.setAttribute('aria-expanded', 'false');
}

function collectSlidePalette() {
  const seen = new Set();
  const out = [];
  const add = raw => {
    const hex = normalizeColorHex(raw);
    if (!hex || seen.has(hex)) return;
    seen.add(hex);
    out.push(hex);
  };
  const svg = currentSvgRoot();
  if (svg) {
    for (const node of [svg, ...svg.querySelectorAll('*')]) {
      add(node.getAttribute('fill'));
      add(node.getAttribute('stroke'));
      add(node.getAttribute('stop-color'));
    }
  }
  if (typeof activeTemplate === 'function') {
    const tpl = activeTemplate();
    for (const c of tpl?.palette || []) add(c);
  }
  for (const fallback of ['#111111', '#FFFFFF', '#6B7280']) add(fallback);
  return out.slice(0, 18);
}

function applyTextColor(hex) {
  const selectedEls = getSelectedElements();
  const el = selectedEls.length === 1 ? selectedEls[0] : null;
  if (!el || el.tagName.toLowerCase() !== 'text') return;
  pushHistorySnapshot();
  const rec = getOrCreateEditRecord(el);
  rec.fill = normalizeColorHex(hex) || hex;
  applyFillToDom(el, rec.fill);
  pruneNoopEditRecord(rec.review_id);
  closeColorPopover();
  updateToolbarSelection();
  updateRail([page().key]);
  status();
}

function toggleColorPopover(force) {
  const pop = $('#colorPalettePopover');
  const btn = $('#textColorBtn');
  if (!pop || !btn || btn.disabled) return;
  const open = typeof force === 'boolean' ? force : pop.hidden;
  if (!open) { closeColorPopover(); return; }
  const selectedEls = getSelectedElements();
  const currentHex = selectedEls.length === 1 ? readFillColor(selectedEls[0]) : '#111111';
  pop.replaceChildren();
  for (const hex of collectSlidePalette()) {
    const swatch = document.createElement('button');
    swatch.type = 'button';
    swatch.className = 'color-swatch-btn' + (hex === currentHex ? ' selected' : '');
    swatch.style.backgroundColor = hex;
    swatch.title = hex;
    swatch.setAttribute('aria-label', '颜色 ' + hex);
    swatch.setAttribute('role', 'option');
    swatch.setAttribute('aria-selected', hex === currentHex ? 'true' : 'false');
    swatch.onclick = () => applyTextColor(hex);
    pop.append(swatch);
  }
  pop.hidden = false;
  btn.setAttribute('aria-expanded', 'true');
}

function toggleBoldSelected() {
  const selectedEls = getSelectedElements();
  const el = selectedEls.length === 1 ? selectedEls[0] : null;
  if (!el || el.tagName.toLowerCase() !== 'text') return;
  pushHistorySnapshot();
  const rec = getOrCreateEditRecord(el);
  const current = rec.font_weight || readFontWeight(el);
  const next = isBoldWeight(current) ? '400' : '700';
  rec.font_weight = next;
  applyFontWeightToDom(el, next);
  pruneNoopEditRecord(rec.review_id);
  updateToolbarSelection();
  updateRail([page().key]);
  status();
}

function updateToolbarSelection() {
  const selectedEls = syncSelectionState();
  const s = state[page().key];
  const bar = $('#microEditBar');
  const active = selectedEls.length > 0 && !previous;
  bar.classList.toggle('contextual-active', active);
  $('#undoEditBtn').disabled = !(s.edit_history && s.edit_history.length);
  if ($('#redoEditBtn')) $('#redoEditBtn').disabled = !(s.redo_history && s.redo_history.length);
  $('#resetEditsBtn').hidden = !(s.svg_edits && s.svg_edits.length);

  if (!active) {
    closeColorPopover();
    $('#selectedBadge').textContent = previous ? '修改前预览' : '未选中';
    $('#fontDecBtn').disabled = true;
    $('#fontIncBtn').disabled = true;
    $('#fontSizeLabel').value = '';
    $('#fontSizeLabel').disabled = true;
    $('#fontBoldBtn').disabled = true;
    $('#textColorBtn').disabled = true;
    $('#imgReplaceBtn').disabled = true;
    $('#imgFitToggleBtn').disabled = true;
    $('#posDeltaBadge').textContent = 'Δx: 0, Δy: 0';
    $('#deleteElBtn').disabled = true;
    $('#commentElBtn').disabled = true;
    $('#multiSelectBadge').hidden = true;
    $('#elHighlightBox').hidden = true;
    $('#editHint').textContent = '双击文字原地编辑';
    return;
  }

  const isMulti = selectedEls.length > 1;
  const single = isMulti ? null : selectedEls[0];
  const tag = single ? single.tagName.toLowerCase() : '';
  const isText = !isMulti && tag === 'text';
  const isImage = !isMulti && tag === 'image';

  $('#deleteElBtn').disabled = false;
  $('#commentElBtn').disabled = false;
  $('#deleteElBtn').title = isMulti ? '批量删除选中项（快捷键：Delete / Backspace）' : '删除选中项（快捷键：Delete / Backspace）';
  $('#commentElBtn').title = isMulti ? '批注选中项' : '针对该元素添加批注';

  const countBadge = $('#multiSelectBadge');
  countBadge.hidden = !isMulti;
  countBadge.textContent = isMulti ? String(selectedEls.length) : '';
  if (isMulti) countBadge.title = `已选中 ${selectedEls.length} 个元素`;

  for (const id of ['fontDecBtn', 'fontSizeLabel', 'fontIncBtn', 'fontBoldBtn', 'textColorBtn']) {
    $('#' + id).hidden = !isText;
    $('#' + id).disabled = !isText;
  }
  for (const id of ['imgReplaceBtn', 'imgFitToggleBtn']) {
    $('#' + id).hidden = !isImage;
    $('#' + id).disabled = !isImage;
  }

  if (isMulti) {
    closeColorPopover();
    $('#selectedBadge').textContent = `已选 ${selectedEls.length} 项`;
    $('#fontSizeLabel').value = '';
    $('#posDeltaBadge').textContent = '';
    $('#editHint').textContent = '拖动整体移动 · 方向键微调';
  } else if (isText) {
    const editRec = s.svg_edits.find(x => x.review_id === selectedReviewId);
    const fs = (editRec && editRec.font_size) || readFontSize(single);
    const fw = (editRec && editRec.font_weight) || readFontWeight(single);
    const fill = (editRec && editRec.fill) || readFillColor(single);
    const dx = Math.round((editRec && editRec.dx) || 0);
    const dy = Math.round((editRec && editRec.dy) || 0);
    const snippet = (extractTextState(single).text || '').replace(/\s+/g, ' ').trim().slice(0, 12);
    $('#selectedBadge').textContent = `已选文本「${snippet || '空'}」`;
    $('#posDeltaBadge').textContent = `Δx: ${dx > 0 ? '+' + dx : dx}, Δy: ${dy > 0 ? '+' + dy : dy}`;
    $('#fontSizeLabel').value = fs;
    $('#fontBoldBtn').setAttribute('aria-pressed', isBoldWeight(fw) ? 'true' : 'false');
    $('#textColorDot').style.backgroundColor = fill;
    $('#editHint').textContent = inlineEditorState && inlineEditorState.el === single ? '回车完成 · Esc取消' : '双击文字原地编辑';
  } else if (isImage) {
    closeColorPopover();
    const par = single.getAttribute('preserveAspectRatio') || 'xMidYMid meet';
    const isSlice = par.includes('slice');
    const fitBtn = $('#imgFitToggleBtn');
    fitBtn.setAttribute('aria-pressed', isSlice ? 'true' : 'false');
    fitBtn.title = isSlice ? '当前裁满 (slice)，点击切换完整显示' : '当前完整显示 (meet)，点击切换裁满';
    fitBtn.setAttribute('aria-label', fitBtn.title);
    const iconSpan = fitBtn.querySelector('[data-review-icon]');
    if (iconSpan && window.ReviewUI) {
      iconSpan.dataset.reviewIcon = isSlice ? 'Minimize2' : 'Maximize2';
      ReviewUI.refresh(fitBtn);
    }
    $('#selectedBadge').textContent = '已选图片';
    $('#fontSizeLabel').value = '';
    $('#editHint').textContent = '可拖四角等比缩放，或直接拖入新图替换';
  } else {
    closeColorPopover();
    $('#selectedBadge').textContent = `已选${tagLabel(tag)}`;
    $('#fontSizeLabel').value = '';
    $('#editHint').textContent = '可拖动或方向键微调';
  }

  updateHighlightOverlay();
  positionElementToolbar();
}

function positionElementToolbar() {
  const bar = $('#microEditBar');
  const selectedEls = getSelectedElements();
  if (!selectedEls.length || !bar.classList.contains('contextual-active')) return;
  const anchor = (inlineEditorState && !$('#inlineCanvasEditor').hidden)
    ? $('#inlineCanvasEditor').getBoundingClientRect()
    : unionClientRect(selectedEls);
  if (anchor) positionFloating(bar, anchor);
}
$('#microEditBar').onpointerdown = e => e.stopPropagation();

function stepFontSize(delta) {
  const el = findSvgEl(selectedReviewId);
  if (!el || el.tagName.toLowerCase() !== 'text' || selectedReviewIds.length > 1) return;
  pushHistorySnapshot();
  const rec = getOrCreateEditRecord(el);
  const currentFs = rec.font_size || readFontSize(el);
  const nextFs = Math.max(8, Math.min(240, currentFs + delta));
  rec.font_size = nextFs;
  applyFontSizeToDom(el, nextFs);
  pruneNoopEditRecord(selectedReviewId);
  updateToolbarSelection();
  updateRail();
  status();
}

$('#fontSizeLabel').onchange = e => {
  const el = findSvgEl(selectedReviewId), value = Number(e.target.value);
  if (!el || !Number.isFinite(value)) return;
  stepFontSize(Math.max(8, Math.min(240, value)) - readFontSize(el));
};

function deleteSelectedSvgElement() {
  const selectedEls = getSelectedElements();
  if (!selectedEls.length || previous) return;
  clearNudgeBurst();
  pushHistorySnapshot();
  for (const el of selectedEls) {
    const rec = getOrCreateEditRecord(el);
    rec.deleted = true;
    applyDeleteToDom(el, true);
  }
  setSelection([]);
  updateToolbarSelection();
  updateRail();
  status();
  note('已删除（可点「撤销」恢复）', 'ok');
}

function restoreSurvivingSelection(prevIds) {
  const surviving = (prevIds || []).filter(id => {
    const el = findSvgEl(id);
    return el && el.dataset.deleted !== '1';
  });
  setSelection(surviving);
  updateToolbarSelection();
}

function undoLastSvgEdit() {
  clearNudgeBurst();
  const p = page(), s = state[p.key];
  if (!s.edit_history || !s.edit_history.length) return;
  const prevSel = [...selectedReviewIds];
  if (!Array.isArray(s.redo_history)) s.redo_history = [];
  s.redo_history.push(structuredClone(s.svg_edits));
  if (s.redo_history.length > 25) s.redo_history.shift();
  s.svg_edits = s.edit_history.pop();
  s.allow_restore = true;
  mountInlineSvg(p);
  restoreSurvivingSelection(prevSel);
  updateRail();
  status();
}

function redoLastSvgEdit() {
  clearNudgeBurst();
  const p = page(), s = state[p.key];
  if (!s.redo_history || !s.redo_history.length) return;
  const prevSel = [...selectedReviewIds];
  s.edit_history.push(structuredClone(s.svg_edits));
  if (s.edit_history.length > 25) s.edit_history.shift();
  s.svg_edits = s.redo_history.pop();
  s.allow_restore = true;
  mountInlineSvg(p);
  restoreSurvivingSelection(prevSel);
  updateRail();
  status();
}

function resetPageSvgEdits() {
  clearNudgeBurst();
  const p = page(), s = state[p.key];
  if (!s.svg_edits || !s.svg_edits.length) return;
  pushHistorySnapshot();
  s.svg_edits = [];
  s.allow_restore = true;
  mountInlineSvg(p);
  updateRail();
  status();
}

function commentOnSelected() {
  const selectedEls = getSelectedElements();
  if (!selectedEls.length) return;
  const previewRect = $('#preview').getBoundingClientRect();
  const unionRect = unionClientRect(selectedEls);
  if (!previewRect.width || !unionRect) return;
  const x = Math.max(0, Math.min(0.98, (unionRect.left - previewRect.left) / previewRect.width));
  const y = Math.max(0, Math.min(0.98, (unionRect.top - previewRect.top) / previewRect.height));
  const w = Math.max(0.02, Math.min(1 - x, unionRect.width / previewRect.width));
  const h = Math.max(0.02, Math.min(1 - y, unionRect.height / previewRect.height));
  rect = { x: Number(x.toFixed(4)), y: Number(y.toFixed(4)), w: Number(w.toFixed(4)), h: Number(h.toFixed(4)) };
  pendingTargets = selectedEls.map(el => {
    const tag = el.tagName.toLowerCase();
    const text = tag === 'text' ? (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 48) : '';
    return { review_id: el.getAttribute('data-review-id'), tag, text };
  });
  if (pendingTargets.length === 1) {
    const first = pendingTargets[0];
    pendingTargetSummary = first.text ? `文本「${first.text}」` : tagLabel(first.tag);
  } else {
    const textBits = pendingTargets.filter(t => t.text).map(t => `「${t.text.slice(0, 16)}」`);
    pendingTargetSummary = textBits.length
      ? `选中 ${pendingTargets.length} 项（${textBits.slice(0, 2).join('、')}${textBits.length > 2 ? ' 等' : ''}）`
      : `选中 ${pendingTargets.length} 项（${pendingTargets.slice(0, 3).map(t => tagLabel(t.tag)).join('、')}）`;
  }
  showRegionDialogWithHits();
}

function toggleSelectedImageFit() {
  const selectedEls = getSelectedElements();
  const el = selectedEls.length === 1 ? selectedEls[0] : null;
  if (!el || el.tagName.toLowerCase() !== 'image' || previous) return;
  pushHistorySnapshot();
  const rec = getOrCreateEditRecord(el);
  const current = rec.preserve_aspect_ratio || el.getAttribute('preserveAspectRatio') || 'xMidYMid meet';
  const next = current.includes('slice') ? 'xMidYMid meet' : 'xMidYMid slice';
  rec.preserve_aspect_ratio = next;
  el.setAttribute('preserveAspectRatio', next);
  pruneNoopEditRecord(rec.review_id);
  updateToolbarSelection();
  updateRail([page().key]);
  status();
}

function triggerCanvasImageReplace() {
  const selectedEls = getSelectedElements();
  const el = selectedEls.length === 1 ? selectedEls[0] : null;
  if (!el || el.tagName.toLowerCase() !== 'image' || previous) return;
  if (!canUpload) { note('当前环境不支持上传图片', 'error'); return; }
  $('#canvasImageFile')?.click();
}

async function replaceCanvasImage(el, file) {
  if (!el || el.tagName.toLowerCase() !== 'image' || previous) return;
  if (!canUpload) { note('当前环境不支持上传图片', 'error'); return; }
  if (!file || !String(file.type || '').startsWith('image/')) { note('只收 PNG / JPEG / WEBP / GIF', 'error'); return; }
  if (file.size > 12 * 1024 * 1024) { note('图片要小于 12MB', 'error'); return; }
  const p = page(), rid = el.getAttribute('data-review-id');
  const stem = typeof safeStem === 'function' ? safeStem(file.name) : 'image';
  const ext = typeof extOf === 'function' ? extOf(file.name) : '.png';
  const rel = '_internal/05_review/uploads/' + p.key + '/' + stem + '-' + uid().slice(0, 10) + ext;
  uploads++;
  note('正在替换画布图片…');
  try {
    const result = await review.upload(file, rel);
    const sha = String((result && result.sha256) || '');
    const ver = sha.slice(0, 12);
    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = reject;
      reader.readAsDataURL(file);
    });
    if (page().key !== p.key) return;
    const liveEl = findSvgEl(rid) || el;
    pushHistorySnapshot();
    const rec = getOrCreateEditRecord(liveEl);
    rec.asset_rel = rel;
    rec.asset_ver = ver;
    const xlink = 'http://www.w3.org/1999/xlink';
    liveEl.setAttribute('data-project-rel', rel);
    if (ver) liveEl.setAttribute('data-project-ver', ver);
    liveEl.setAttribute('href', dataUrl);
    liveEl.setAttributeNS(xlink, 'xlink:href', dataUrl);
    setSelection([rid]);
    updateToolbarSelection();
    updateRail([p.key]);
    status();
    note('图片已替换并自动保存', 'ok');
  } catch (error) {
    note('替换图片失败：' + error.message, 'error');
  } finally {
    uploads--;
  }
}

if ($('#canvasImageFile')) {
  $('#canvasImageFile').onchange = e => {
    const file = e.target.files?.[0];
    e.target.value = '';
    const selectedEls = getSelectedElements();
    const el = selectedEls.length === 1 ? selectedEls[0] : null;
    if (file && el && el.tagName.toLowerCase() === 'image') void replaceCanvasImage(el, file);
  };
}

function findImageAtPoint(clientX, clientY) {
  const svg = currentSvgRoot();
  if (!svg) return null;
  const images = [...svg.querySelectorAll('image[data-review-id]')].reverse();
  for (const img of images) {
    if (img.dataset.deleted === '1') continue;
    const r = img.getBoundingClientRect();
    if (clientX >= r.left && clientX <= r.right && clientY >= r.top && clientY <= r.bottom) return img;
  }
  return null;
}

$('#preview').addEventListener('dragover', e => {
  if (previous || marking) return;
  if (e.dataTransfer?.types && [...e.dataTransfer.types].includes('Files')) e.preventDefault();
});

$('#preview').addEventListener('drop', e => {
  if (previous || marking) return;
  const file = e.dataTransfer?.files?.[0];
  if (!file) return;
  e.preventDefault();
  const picked = pickSelectableSvgTarget(e.target);
  const target = (picked && picked.tagName.toLowerCase() === 'image')
    ? picked
    : findImageAtPoint(e.clientX, e.clientY);
  if (target) void replaceCanvasImage(target, file);
});

function canvasViewBox(svg) {
  const vb = svg?.viewBox?.baseVal;
  if (vb && vb.width > 0 && vb.height > 0) return { width: vb.width, height: vb.height };
  const w = parseFloat(svg?.getAttribute('width') || '1920');
  const h = parseFloat(svg?.getAttribute('height') || '1080');
  return { width: Number.isFinite(w) && w > 0 ? w : 1920, height: Number.isFinite(h) && h > 0 ? h : 1080 };
}

function isFullBackgroundElement(el, svg) {
  if (!el || el.tagName.toLowerCase() !== 'rect') return false;
  const vb = canvasViewBox(svg);
  const wAttr = el.getAttribute('width');
  const hAttr = el.getAttribute('height');
  if (wAttr === '100%' && hAttr === '100%') return true;
  const w = parseFloat(wAttr || '0');
  const h = parseFloat(hAttr || '0');
  if (w >= vb.width * 0.96 && h >= vb.height * 0.96) return true;
  const canvasRect = svg.getBoundingClientRect();
  if (canvasRect.width > 0 && canvasRect.height > 0) {
    const er = el.getBoundingClientRect();
    if (er.width >= canvasRect.width * 0.96 && er.height >= canvasRect.height * 0.96) return true;
  }
  return false;
}

const NON_SELECTABLE_TAGS = new Set(['g', 'defs', 'style', 'clippath', 'lineargradient', 'radialgradient', 'pattern', 'mask', 'symbol', 'marker']);

function pickSelectableSvgTarget(target) {
  const svg = currentSvgRoot();
  if (!svg || !svg.contains(target)) return null;
  let curr = target;
  while (curr && curr !== svg) {
    if (curr.dataset && curr.dataset.deleted === '1') return null;
    const tag = curr.tagName.toLowerCase();
    if (['defs', 'style', 'clippath', 'lineargradient', 'radialgradient', 'pattern', 'mask', 'symbol', 'marker'].includes(tag)) return null;
    if (tag !== 'g' && curr.hasAttribute && curr.hasAttribute('data-review-id')) {
      if (isFullBackgroundElement(curr, svg)) return null;
      if (tag === 'tspan') {
        const parent = curr.parentElement;
        if (parent && parent.tagName.toLowerCase() === 'text' && parent.hasAttribute('data-review-id')) return parent;
        return null;
      }
      return curr;
    }
    curr = curr.parentElement;
  }
  return null;
}

function snapGeometryMulti(selectedEls) {
  const svg = currentSvgRoot(), canvas = svg.getBoundingClientRect();
  const box = unionClientRect(selectedEls);
  const anchors = (a, b) => [a, (a + b) / 2, b];
  const x = [(canvas.left + canvas.right) / 2], y = [(canvas.top + canvas.bottom) / 2];
  for (const other of svg.querySelectorAll('[data-review-id]')) {
    if (selectedEls.some(sel => sel === other || other.contains(sel) || sel.contains(other))) continue;
    if (pickSelectableSvgTarget(other) !== other) continue;
    const r = other.getBoundingClientRect(), s = getComputedStyle(other);
    if ((!r.width && !r.height) || s.visibility !== 'visible' || s.opacity === '0'
        || r.right < canvas.left || r.left > canvas.right || r.bottom < canvas.top || r.top > canvas.bottom) continue;
    x.push(...anchors(r.left, r.right));
    y.push(...anchors(r.top, r.bottom));
  }
  return {
    x, y,
    fromX: box ? anchors(box.left, box.right) : [0, 0, 0],
    fromY: box ? anchors(box.top, box.bottom) : [0, 0, 0]
  };
}

function snapAxis(delta, from, targets, guide, offset, axis, free) {
  let best = 5, adjust = 0, line = null;
  if (!free) {
    for (const target of targets) {
      for (const anchor of from) {
        const diff = target - anchor - delta;
        if (Math.abs(diff) < best) { best = Math.abs(diff); adjust = diff; line = target; }
      }
    }
  }
  guide.hidden = line === null;
  if (line !== null) guide.style[axis] = (line - offset) + 'px';
  return delta + adjust;
}

function startImageResize(handle, e) {
  const selectedEls = getSelectedElements();
  const el = selectedEls.length === 1 ? selectedEls[0] : null;
  if (!el || el.tagName.toLowerCase() !== 'image') return false;
  const corner = handle.dataset.corner || 'se';
  const matrix = el.parentElement?.getScreenCTM();
  if (!matrix) return false;
  const det = matrix.a * matrix.d - matrix.b * matrix.c;
  if (!det) return false;
  let bbox = { x: 0, y: 0, width: 100, height: 100 };
  try { bbox = el.getBBox(); } catch (err) {}
  const x0 = parseFloat(el.getAttribute('x'));
  const y0 = parseFloat(el.getAttribute('y'));
  const w0 = parseFloat(el.getAttribute('width'));
  const h0 = parseFloat(el.getAttribute('height'));
  const startX = Number.isFinite(x0) ? x0 : bbox.x;
  const startY = Number.isFinite(y0) ? y0 : bbox.y;
  const startW = Number.isFinite(w0) && w0 > 0 ? w0 : Math.max(16, bbox.width);
  const startH = Number.isFinite(h0) && h0 > 0 ? h0 : Math.max(16, bbox.height);
  resizeState = {
    pointerId: e.pointerId,
    el,
    reviewId: el.getAttribute('data-review-id'),
    corner,
    clientStartX: e.clientX,
    clientStartY: e.clientY,
    startX, startY, startW, startH,
    ratio: startW / startH,
    matrix, det,
    moved: false
  };
  $('#preview').setPointerCapture(e.pointerId);
  return true;
}

function handleResizeMove(e) {
  const rs = resizeState;
  const dist = Math.hypot(e.clientX - rs.clientStartX, e.clientY - rs.clientStartY);
  if (!rs.moved && dist < 2) return;
  if (!rs.moved) {
    rs.moved = true;
    clearNudgeBurst();
    pushHistorySnapshot();
  }
  const dxScreen = e.clientX - rs.clientStartX;
  const dyScreen = e.clientY - rs.clientStartY;
  const dxSvg = (rs.matrix.d * dxScreen - rs.matrix.c * dyScreen) / rs.det;
  const dySvg = (rs.matrix.a * dyScreen - rs.matrix.b * dxScreen) / rs.det;

  const signX = rs.corner.includes('w') ? -1 : 1;
  const signY = rs.corner.includes('n') ? -1 : 1;
  const proposedW = rs.startW + signX * dxSvg;
  const proposedH = rs.startH + signY * dySvg;
  const scaleX = proposedW / rs.startW;
  const scaleY = proposedH / rs.startH;
  const minScale = Math.max(16 / rs.startW, 16 / rs.startH);
  const rawScale = Math.abs(dxSvg / rs.startW) >= Math.abs(dySvg / rs.startH) ? scaleX : scaleY;
  const scale = Math.max(minScale, rawScale);

  const newW = Math.max(16, Math.round(rs.startW * scale));
  const newH = Math.max(16, Math.round(newW / rs.ratio));
  const newX = rs.corner.includes('w') ? Math.round(rs.startX + (rs.startW - newW)) : Math.round(rs.startX);
  const newY = rs.corner.includes('n') ? Math.round(rs.startY + (rs.startH - newH)) : Math.round(rs.startY);

  const rec = getOrCreateEditRecord(rs.el);
  rec.width = newW;
  rec.height = newH;
  rs.el.setAttribute('width', String(newW));
  rs.el.setAttribute('height', String(newH));
  if (rs.corner.includes('w')) { rec.x = newX; rs.el.setAttribute('x', String(newX)); }
  if (rs.corner.includes('n')) { rec.y = newY; rs.el.setAttribute('y', String(newY)); }
  updateToolbarSelection();
}

function handleMarqueeMove(e) {
  const ms = marqueeState;
  const dist = Math.hypot(e.clientX - ms.startX, e.clientY - ms.startY);
  if (!ms.moved && dist < 3) return;
  ms.moved = true;
  const pr = $('#preview').getBoundingClientRect();
  if (!pr.width || !pr.height) return;
  const x1 = Math.max(pr.left, Math.min(pr.right, Math.min(ms.startX, e.clientX)));
  const y1 = Math.max(pr.top, Math.min(pr.bottom, Math.min(ms.startY, e.clientY)));
  const x2 = Math.max(pr.left, Math.min(pr.right, Math.max(ms.startX, e.clientX)));
  const y2 = Math.max(pr.top, Math.min(pr.bottom, Math.max(ms.startY, e.clientY)));
  ms.box = { x1, y1, x2, y2 };
  const el = $('#marqueeBox');
  if (el) {
    el.hidden = false;
    Object.assign(el.style, {
      left: ((x1 - pr.left) / pr.width * 100) + '%',
      top: ((y1 - pr.top) / pr.height * 100) + '%',
      width: ((x2 - x1) / pr.width * 100) + '%',
      height: ((y2 - y1) / pr.height * 100) + '%'
    });
  }
}

function finishMarqueeSelection() {
  const ms = marqueeState;
  if ($('#marqueeBox')) $('#marqueeBox').hidden = true;
  marqueeState = null;
  if (!ms || !ms.moved || !ms.box) return;
  const svg = currentSvgRoot();
  if (!svg) return;
  const canvas = svg.getBoundingClientRect();
  const canvasArea = canvas.width * canvas.height;
  const { x1, y1, x2, y2 } = ms.box;
  const hits = [];
  for (const el of svg.querySelectorAll('[data-review-id]')) {
    if (el === svg || el.dataset?.deleted === '1' || el.closest?.('[data-deleted="1"]')) continue;
    const tag = el.tagName.toLowerCase();
    if (NON_SELECTABLE_TAGS.has(tag) || tag === 'tspan') continue;
    if (el.closest('defs,clipPath,mask,pattern,symbol')) continue;
    if (isFullBackgroundElement(el, svg)) continue;
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility !== 'visible' || style.opacity === '0') continue;
    const er = el.getBoundingClientRect();
    if (er.width <= 0.5 && er.height <= 0.5) continue;
    const intersects = er.right >= x1 && er.left <= x2 && er.bottom >= y1 && er.top <= y2;
    if (!intersects) continue;
    const enclosed = x1 <= er.left && y1 <= er.top && x2 >= er.right && y2 >= er.bottom;
    if (tag !== 'text' && canvasArea > 0 && (er.width * er.height) / canvasArea > 0.60 && !enclosed) continue;
    const rid = el.getAttribute('data-review-id');
    if (rid) hits.push(rid);
  }
  const next = ms.shiftKey ? [...ms.baseSelection, ...hits] : hits;
  setSelection(next);
  updateToolbarSelection();
}

window.__stageInteraction = {
  isDragging: () => !!(dragState || marqueeState || resizeState),
  onPointerDown(e) {
    if (previous) return;
    clearNudgeBurst();
    const handle = e.target.closest?.('.el-resize-handle');
    if (handle && startImageResize(handle, e)) return;
    closeColorPopover();
    const picked = pickSelectableSvgTarget(e.target);
    if (!picked) {
      if (!e.shiftKey) {
        setSelection([]);
        updateToolbarSelection();
      }
      marqueeState = {
        pointerId: e.pointerId,
        startX: e.clientX,
        startY: e.clientY,
        shiftKey: !!e.shiftKey,
        baseSelection: [...selectedReviewIds],
        moved: false,
        box: null
      };
      $('#preview').setPointerCapture(e.pointerId);
      return;
    }

    const rid = picked.getAttribute('data-review-id');
    let pendingNarrowToId = null;
    if (e.shiftKey) {
      if (selectedReviewIds.includes(rid)) {
        setSelection(selectedReviewIds.filter(id => id !== rid));
        updateToolbarSelection();
        return;
      }
      setSelection([...selectedReviewIds, rid]);
      updateToolbarSelection();
    } else if (!selectedReviewIds.includes(rid)) {
      setSelection([rid]);
      updateToolbarSelection();
    } else if (selectedReviewIds.length > 1) {
      pendingNarrowToId = rid;
    }

    const selectedEls = getSelectedElements();
    if (!selectedEls.length) return;
    const s = state[page().key];
    const items = [];
    for (const el of selectedEls) {
      const id = el.getAttribute('data-review-id');
      const existing = s.svg_edits.find(x => x.review_id === id);
      const matrix = el.parentElement?.getScreenCTM();
      if (!matrix) continue;
      const det = matrix.a * matrix.d - matrix.b * matrix.c;
      if (!det) continue;
      items.push({
        el,
        reviewId: id,
        origDx: (existing && existing.dx) || 0,
        origDy: (existing && existing.dy) || 0,
        matrix,
        det
      });
    }
    if (!items.length) return;
    dragState = {
      pointerId: e.pointerId,
      items,
      pendingNarrowToId,
      snap: snapGeometryMulti(selectedEls),
      startX: e.clientX,
      startY: e.clientY,
      moved: false
    };
    $('#preview').setPointerCapture(e.pointerId);
  },
  onPointerMove(e) {
    if (resizeState && e.pointerId === resizeState.pointerId) { handleResizeMove(e); return; }
    if (marqueeState && e.pointerId === marqueeState.pointerId) { handleMarqueeMove(e); return; }
    if (!dragState || e.pointerId !== dragState.pointerId) return;
    const dist = Math.hypot(e.clientX - dragState.startX, e.clientY - dragState.startY);
    if (!dragState.moved && dist < 3) return;
    if (!dragState.moved) {
      dragState.moved = true;
      pushHistorySnapshot();
    }
    const pr = $('#preview').getBoundingClientRect();
    if (!pr.width || !pr.height) return;
    const g = dragState.snap;
    const dx = snapAxis(e.clientX - dragState.startX, g.fromX, g.x, $('#snapX'), pr.left, 'left', e.altKey);
    const dy = snapAxis(e.clientY - dragState.startY, g.fromY, g.y, $('#snapY'), pr.top, 'top', e.altKey);
    for (const item of dragState.items) {
      const newDx = item.origDx + (item.matrix.d * dx - item.matrix.c * dy) / item.det;
      const newDy = item.origDy + (item.matrix.a * dy - item.matrix.b * dx) / item.det;
      const rec = getOrCreateEditRecord(item.el);
      rec.dx = Math.round(newDx);
      rec.dy = Math.round(newDy);
      applyDeltaToDom(item.el, rec.dx, rec.dy);
    }
    updateToolbarSelection();
  },
  onPointerUp() {
    if (resizeState) {
      const moved = resizeState.moved;
      const rid = resizeState.reviewId;
      resizeState = null;
      if (moved) {
        pruneNoopEditRecord(rid);
        updateToolbarSelection();
        updateRail();
        status();
      }
      return;
    }
    if (marqueeState) {
      finishMarqueeSelection();
      return;
    }
    if (!dragState) return;
    const current = dragState;
    dragState = null;
    if (current.moved) {
      for (const item of current.items) pruneNoopEditRecord(item.reviewId);
      updateToolbarSelection();
      updateRail();
      status();
    } else if (current.pendingNarrowToId) {
      setSelection([current.pendingNarrowToId]);
      updateToolbarSelection();
    }
  },
  onDblClick(e) {
    const picked = pickSelectableSvgTarget(e.target) || findSvgEl(selectedReviewId);
    if (picked && picked.tagName.toLowerCase() === 'text') startInlineTextEdit(picked);
  }
};

function nudgeSelected(dxStep, dyStep) {
  const selectedEls = getSelectedElements();
  if (!selectedEls.length || previous) return;
  const key = page().key;
  const selKey = selectedReviewIds.join(',');
  if (!nudgeUndoBurst.timer || nudgeUndoBurst.pageKey !== key || nudgeUndoBurst.selectionKey !== selKey) {
    clearNudgeBurst();
    pushHistorySnapshot();
  } else {
    clearTimeout(nudgeUndoBurst.timer);
  }
  nudgeUndoBurst = {
    pageKey: key,
    selectionKey: selKey,
    timer: setTimeout(clearNudgeBurst, 450)
  };
  for (const el of selectedEls) {
    const rec = getOrCreateEditRecord(el);
    rec.dx = Math.round((rec.dx || 0) + dxStep);
    rec.dy = Math.round((rec.dy || 0) + dyStep);
    applyDeltaToDom(el, rec.dx, rec.dy);
    pruneNoopEditRecord(rec.review_id);
  }
  updateToolbarSelection();
  updateRail([key]);
  status();
}

window.addEventListener('keydown', e => {
  const active = document.activeElement;
  if (active && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA' || active.tagName === 'SELECT' || active.isContentEditable)) return;
  if (document.querySelector('dialog[open]')) return;

  const lower = e.key.toLowerCase();
  if (!e.metaKey && !e.ctrlKey && !e.altKey && lower === 'v') {
    e.preventDefault();
    if (typeof setMode === 'function') setMode('select');
    return;
  }
  if (previous || marking) return;

  if ((e.metaKey || e.ctrlKey) && !e.altKey && lower === 'z') {
    e.preventDefault();
    if (e.shiftKey) redoLastSvgEdit();
    else undoLastSvgEdit();
    return;
  }

  const selectedEls = getSelectedElements();
  if (!selectedEls.length) return;

  if (e.key === 'Delete' || e.key === 'Backspace') {
    e.preventDefault();
    deleteSelectedSvgElement();
    return;
  }
  const step = e.shiftKey ? 10 : 1;
  if (e.key === 'ArrowLeft') { e.preventDefault(); nudgeSelected(-step, 0); }
  else if (e.key === 'ArrowRight') { e.preventDefault(); nudgeSelected(step, 0); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); nudgeSelected(0, -step); }
  else if (e.key === 'ArrowDown') { e.preventDefault(); nudgeSelected(0, step); }
});
