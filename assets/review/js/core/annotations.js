/* Core spatial annotation mode, element hit-testing, and persistent numbered region pins. */
let marking = false;
let start = null;
let rect = null;
let pendingTargets = [];
let pendingTargetSummary = '';
let activeRegionIdx = -1;
let editingRegionIndex = -1;

const CIRCLED = ['①','②','③','④','⑤','⑥','⑦','⑧','⑨','⑩','⑪','⑫','⑬','⑭','⑮','⑯','⑰','⑱','⑲','⑳'];
const numBadge = i => CIRCLED[i] || String(i + 1);
const TAG_NAMES = {
  text: '文字', rect: '色块', line: '线条', circle: '圆形', ellipse: '椭圆',
  path: '图形', polygon: '图形', polyline: '线条', image: '图片', g: '模块'
};
const tagLabel = t => TAG_NAMES[t] || '元素';

function setMode(mode) {
  if (mode === 'mark') { startRegion(); return; }
  marking = false;
  $('#preview').classList.remove('marking');
  $('#selection').hidden = true;
  $('#modeSelect').classList.add('active');
  $('#mark').classList.remove('active');
  $('#modeSelect').setAttribute('aria-pressed', 'true');
  $('#mark').setAttribute('aria-pressed', 'false');
}

function startRegion() {
  if (previous && typeof togglePrevious === 'function') togglePrevious();
  marking = true;
  if (typeof window.selectedReviewId !== 'undefined') window.selectedReviewId = null;
  if (typeof updateToolbarSelection === 'function') updateToolbarSelection();
  $('#preview').classList.add('marking');
  $('#modeSelect').classList.remove('active');
  $('#mark').classList.add('active');
  $('#modeSelect').setAttribute('aria-pressed', 'false');
  $('#mark').setAttribute('aria-pressed', 'true');
  note('已进入批注模式：在画面上拖出批注区域（按 Esc 退出）');
}

function point(e) {
  const r = $('#preview').getBoundingClientRect();
  return {
    x: Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)),
    y: Math.max(0, Math.min(1, (e.clientY - r.top) / r.height))
  };
}

function segmentIntersectsRect(x1, y1, x2, y2, rx1, ry1, rx2, ry2) {
  const minX = Math.min(x1, x2), maxX = Math.max(x1, x2);
  const minY = Math.min(y1, y2), maxY = Math.max(y1, y2);
  if (maxX < rx1 || minX > rx2 || maxY < ry1 || minY > ry2) return false;
  let t0 = 0, t1 = 1;
  const dx = x2 - x1, dy = y2 - y1;
  const checks = [[-dx, x1 - rx1], [dx, rx2 - x1], [-dy, y1 - ry1], [dy, ry2 - y1]];
  for (const [p, q] of checks) {
    if (Math.abs(p) < 1e-9) {
      if (q < 0) return false;
    } else {
      const r = q / p;
      if (p < 0) {
        if (r > t1) return false;
        if (r > t0) t0 = r;
      } else {
        if (r < t0) return false;
        if (r < t1) t1 = r;
      }
    }
  }
  return t0 <= t1;
}

function mapSvgPoint(el, x, y) {
  const ctm = el.getScreenCTM && el.getScreenCTM();
  if (!ctm) return null;
  return { x: ctm.a * x + ctm.c * y + ctm.e, y: ctm.b * x + ctm.d * y + ctm.f };
}

function lineLikeIntersectsRect(el, tag, rx1, ry1, rx2, ry2) {
  const pad = 2;
  const px1 = rx1 - pad, py1 = ry1 - pad, px2 = rx2 + pad, py2 = ry2 + pad;
  if (tag === 'line') {
    const p1 = mapSvgPoint(el, parseFloat(el.getAttribute('x1') || '0') || 0, parseFloat(el.getAttribute('y1') || '0') || 0);
    const p2 = mapSvgPoint(el, parseFloat(el.getAttribute('x2') || '0') || 0, parseFloat(el.getAttribute('y2') || '0') || 0);
    if (p1 && p2) return segmentIntersectsRect(p1.x, p1.y, p2.x, p2.y, px1, py1, px2, py2);
  } else if (tag === 'polyline') {
    const raw = String(el.getAttribute('points') || '').trim();
    const nums = raw ? raw.split(/[\s,]+/).map(Number).filter(Number.isFinite) : [];
    if (nums.length >= 4) {
      const pts = [];
      for (let i = 0; i + 1 < nums.length; i += 2) {
        const pt = mapSvgPoint(el, nums[i], nums[i + 1]);
        if (pt) pts.push(pt);
      }
      for (let i = 0; i + 1 < pts.length; i++) {
        if (segmentIntersectsRect(pts[i].x, pts[i].y, pts[i + 1].x, pts[i + 1].y, px1, py1, px2, py2)) return true;
      }
      if (pts.length >= 2) return false;
    }
  }
  const er = el.getBoundingClientRect();
  return er.right >= px1 && er.left <= px2 && er.bottom >= py1 && er.top <= py2;
}

function summarizeTargets(hits) {
  const textHits = hits.filter(h => h.text).map(h => `「${h.text}」`);
  if (textHits.length) {
    return '文字 ' + textHits.slice(0, 3).join('、') + (textHits.length > 3 ? ` 等 ${hits.length} 项` : '');
  }
  if (hits.length) {
    return `${hits.slice(0, 3).map(h => tagLabel(h.tag)).join('、')}` + (hits.length > 3 ? ` 等 ${hits.length} 项` : '');
  }
  return '';
}

function hitTestSvgElements(normRect) {
  const svg = currentSvgRoot();
  if (!svg) return { targets: [], summary: '' };
  const pr = $('#preview').getBoundingClientRect();
  if (!pr.width || !pr.height) return { targets: [], summary: '' };
  const rx1 = pr.left + normRect.x * pr.width, ry1 = pr.top + normRect.y * pr.height;
  const rx2 = rx1 + normRect.w * pr.width, ry2 = ry1 + normRect.h * pr.height;
  const hits = [];
  svg.querySelectorAll('[data-review-id]').forEach(el => {
    if (el.dataset && el.dataset.deleted === '1') return;
    if (el.closest && el.closest('[data-deleted="1"]')) return;
    const rid = el.getAttribute('data-review-id');
    if (!rid || el === svg) return;
    const tag = el.tagName.toLowerCase();
    if (!['text', 'rect', 'image', 'path', 'polygon', 'circle', 'ellipse', 'line', 'polyline'].includes(tag)) return;
    const er = el.getBoundingClientRect();
    if (er.width <= 0.5 && er.height <= 0.5) return;
    const isLine = tag === 'line' || tag === 'polyline';
    if (!isLine && (er.width * er.height) / (pr.width * pr.height) > 0.65) return;
    let intersected = false;
    if (isLine) {
      intersected = lineLikeIntersectsRect(el, tag, rx1, ry1, rx2, ry2);
    } else {
      const ix1 = Math.max(rx1, er.left), iy1 = Math.max(ry1, er.top);
      const ix2 = Math.min(rx2, er.right), iy2 = Math.min(ry2, er.bottom);
      intersected = ix2 > ix1 && iy2 > iy1;
    }
    if (intersected) {
      const snippet = tag === 'text' ? (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 32) : '';
      hits.push({ review_id: rid, tag, text: snippet });
    }
  });
  return { targets: hits.slice(0, 24), summary: summarizeTargets(hits) };
}

function renderRegionHitChips(targets) {
  const info = $('#regionHitInfo');
  info.hidden = false;
  info.replaceChildren();
  const list = Array.isArray(targets) ? targets : [];
  if (!list.length) {
    const empty = document.createElement('span');
    empty.className = 'region-hit-chip region-hit-empty';
    empty.textContent = '已圈选空白区域';
    info.append(empty);
    return;
  }
  const shown = list.slice(0, 8);
  for (const item of shown) {
    const chip = document.createElement('span');
    const kind = item.tag === 'text' ? 'text'
      : (item.tag === 'line' || item.tag === 'polyline') ? 'line'
      : item.tag === 'image' ? 'image' : 'shape';
    chip.className = `region-hit-chip region-hit-${kind}`;
    chip.textContent = item.tag === 'text' && item.text
      ? `文字「${item.text.slice(0, 14)}」`
      : tagLabel(item.tag);
    info.append(chip);
  }
  if (list.length > shown.length) {
    const more = document.createElement('span');
    more.className = 'region-hit-chip region-hit-more';
    more.textContent = `+${list.length - shown.length}`;
    info.append(more);
  }
}

function showRegionDialogWithHits(options = {}) {
  const isEdit = !!options.isEdit;
  if (!isEdit) editingRegionIndex = -1;
  renderRegionHitChips(pendingTargets);
  if ($('#regionDialogTitle')) $('#regionDialogTitle').textContent = isEdit ? '编辑批注' : '修改意见';
  if ($('#regionSaveBtn')) $('#regionSaveBtn').textContent = isEdit ? '保存批注' : '添加批注';
  if ($('#regionDeleteBtn')) $('#regionDeleteBtn').hidden = !isEdit;
  $('#regionNote').value = options.noteText || '';
  $('#allowRewrite').checked = !!options.allowRewrite;
  const textTargets = (pendingTargets || []).filter(t => t.tag === 'text');
  $('#regionRewriteLabel').hidden = textTargets.length === 0;
  if ($('#regionRewriteText')) {
    if (textTargets.length) {
      const names = textTargets.map(t => t.text ? `「${t.text.slice(0, 12)}」` : '文字');
      const scope = names.slice(0, 3).join('、') + (names.length > 3 ? ` 等 ${textTargets.length} 处` : '');
      $('#regionRewriteText').textContent = `允许模型改写选中文字（${scope}）`;
    } else {
      $('#regionRewriteText').textContent = '允许模型改写选中文字';
    }
  }
  $('#regionDialog').hidden = false;
  if ($('#microEditBar')) $('#microEditBar').classList.remove('contextual-active');
  const preview = $('#preview').getBoundingClientRect();
  const anchor = {
    left: preview.left + rect.x * preview.width,
    top: preview.top + rect.y * preview.height,
    bottom: preview.top + (rect.y + rect.h) * preview.height
  };
  positionFloating($('#regionDialog'), anchor);
  $('#regionNote').focus();
}

function closeRegionDialog() {
  $('#regionDialog').hidden = true;
  $('#regionNote').value = '';
  $('#selection').hidden = true;
  rect = null;
  pendingTargets = [];
  pendingTargetSummary = '';
  editingRegionIndex = -1;
}

function cancelRegion() {
  closeRegionDialog();
}

function openRegionEdit(idx) {
  const s = state[page().key];
  const item = s && s.annotations && s.annotations[idx];
  if (!item) return;
  editingRegionIndex = idx;
  rect = { x: item.x, y: item.y, w: item.w, h: item.h };
  pendingTargets = structuredClone(item.targets || []);
  pendingTargetSummary = item.target_summary || summarizeTargets(pendingTargets);
  showRegionDialogWithHits({
    isEdit: true,
    noteText: item.text || '',
    allowRewrite: Array.isArray(item.rewrite_elements) && item.rewrite_elements.length > 0
  });
}

function deleteEditingRegion() {
  const s = state[page().key];
  if (!s || editingRegionIndex < 0 || editingRegionIndex >= s.annotations.length) return;
  s.annotations.splice(editingRegionIndex, 1);
  syncRewriteScope(s);
  closeRegionDialog();
  drawRegions();
  if (typeof autoState === 'function') autoState();
}

function syncRewriteScope(s) {
  s.rewrite_elements = [...new Set((s.annotations || []).flatMap(a => a.rewrite_elements || []))];
}

function collectRewriteElementIds(targets) {
  const ids = new Set();
  for (const item of targets || []) {
    if (item.tag !== 'text') continue;
    const target = findSvgEl(item.review_id);
    if (target) {
      for (const el of [target, ...target.querySelectorAll('[data-review-id]')]) {
        const rid = el.getAttribute('data-review-id');
        if (rid) ids.add(rid);
      }
    } else if (item.review_id) {
      ids.add(item.review_id);
    }
  }
  return [...ids];
}

function saveRegion() {
  const text = $('#regionNote').value.trim();
  if (!text) return;
  const s = state[page().key];
  const rewriteIds = ($('#allowRewrite').checked && !$('#regionRewriteLabel').hidden)
    ? collectRewriteElementIds(pendingTargets)
    : [];
  if (editingRegionIndex >= 0 && s.annotations[editingRegionIndex]) {
    const existing = s.annotations[editingRegionIndex];
    existing.text = text;
    if (rewriteIds.length) existing.rewrite_elements = rewriteIds;
    else delete existing.rewrite_elements;
  } else {
    const item = { id: uid(), ...rect, text };
    if (pendingTargets && pendingTargets.length) item.targets = pendingTargets;
    if (pendingTargetSummary) item.target_summary = pendingTargetSummary;
    if (rewriteIds.length) item.rewrite_elements = rewriteIds;
    s.annotations.push(item);
  }
  syncRewriteScope(s);
  closeRegionDialog();
  drawRegions();
  if (typeof autoState === 'function') autoState();
}

function highlightRegionPair(idx) {
  activeRegionIdx = idx;
  const preview = $('#preview');
  const previewTop = preview ? preview.getBoundingClientRect().top : 0;
  document.querySelectorAll('#regionOverlay .canvas-region-box').forEach((el, i) => {
    const active = i === idx;
    el.classList.toggle('active-region', active);
    if (active) {
      const badge = el.querySelector('.canvas-region-badge');
      const nearTop = (badge ? badge.getBoundingClientRect().top : el.getBoundingClientRect().top) - previewTop < 36;
      el.classList.toggle('flip-down', nearTop || el.dataset.flipDown === '1');
    }
  });
  document.querySelectorAll('#regions .annotation').forEach((el, i) => {
    el.classList.toggle('active-region', i === idx);
  });
}

function drawRegions() {
  const container = $('#regions');
  const overlay = $('#regionOverlay');
  if (!container || !overlay) return;
  container.replaceChildren();
  overlay.replaceChildren();
  const list = (state[page().key] && state[page().key].annotations) || [];
  $('#annotationHeading').hidden = !list.length;
  $('#regionCountHint').textContent = list.length ? (list.length + ' 处标注') : '';
  overlay.hidden = previous;

  list.forEach((a, i) => {
    const cbox = document.createElement('div');
    const flipDown = (a.y || 0) < 0.08;
    cbox.className = 'canvas-region-box' + (flipDown ? ' flip-down' : '');
    if (flipDown) cbox.dataset.flipDown = '1';
    Object.assign(cbox.style, {
      left: (a.x * 100) + '%',
      top: (a.y * 100) + '%',
      width: (a.w * 100) + '%',
      height: (a.h * 100) + '%'
    });
    const badge = document.createElement('span');
    badge.className = 'canvas-region-badge';
    badge.textContent = numBadge(i);
    badge.title = '点击编辑或删除批注';
    badge.onmouseenter = () => highlightRegionPair(i);
    badge.onmouseleave = () => highlightRegionPair(-1);
    badge.onpointerdown = e => e.stopPropagation();
    badge.onclick = e => { e.stopPropagation(); openRegionEdit(i); };
    const cap = document.createElement('span');
    cap.className = 'canvas-region-caption';
    cap.textContent = a.text;
    cbox.append(badge, cap);
    overlay.append(cbox);

    const d = document.createElement('div');
    d.className = 'annotation';
    if (a.target_summary) d.title = a.target_summary;
    d.textContent = (i + 1) + '. ' + a.text;
    const b = document.createElement('button');
    b.textContent = '删除';
    b.onclick = () => {
      const s = state[page().key];
      s.annotations.splice(i, 1);
      syncRewriteScope(s);
      drawRegions();
      if (typeof autoState === 'function') autoState();
    };
    d.onmouseenter = () => highlightRegionPair(i);
    d.onmouseleave = () => highlightRegionPair(-1);
    d.append(b);
    container.append(d);
  });
}

$('#preview').onpointerdown = e => {
  if (e.target === $('#inlineCanvasEditor')) return;
  if (e.target.closest && e.target.closest('.canvas-region-badge')) return;
  if (marking) {
    start = point(e);
    $('#preview').setPointerCapture(e.pointerId);
    return;
  }
  if (window.__stageInteraction?.onPointerDown) window.__stageInteraction.onPointerDown(e);
};

$('#preview').onpointermove = e => {
  if (marking) {
    if (!start) return;
    const end = point(e);
    rect = {
      x: Math.min(start.x, end.x),
      y: Math.min(start.y, end.y),
      w: Math.abs(end.x - start.x),
      h: Math.abs(end.y - start.y)
    };
    const b = $('#selection');
    b.hidden = false;
    Object.assign(b.style, {
      left: rect.x * 100 + '%',
      top: rect.y * 100 + '%',
      width: rect.w * 100 + '%',
      height: rect.h * 100 + '%'
    });
    return;
  }
  if (window.__stageInteraction?.onPointerMove) window.__stageInteraction.onPointerMove(e);
};

$('#preview').onpointerup = e => {
  if ($('#snapX')) $('#snapX').hidden = true;
  if ($('#snapY')) $('#snapY').hidden = true;
  if (marking) {
    if (!start) return;
    start = null;
    if (rect && rect.w > .005 && rect.h > .005) {
      editingRegionIndex = -1;
      const hit = hitTestSvgElements(rect);
      pendingTargets = hit.targets;
      pendingTargetSummary = hit.summary;
      showRegionDialogWithHits({ isEdit: false });
    } else {
      $('#selection').hidden = true;
      rect = null;
    }
    return;
  }
  if (window.__stageInteraction?.onPointerUp) window.__stageInteraction.onPointerUp(e);
};

$('#preview').onpointercancel = $('#preview').onlostpointercapture = () => {
  if (window.__stageInteraction?.isDragging?.() || marking) $('#preview').onpointerup();
};

$('#preview').ondblclick = e => {
  if (marking || previous) return;
  if (window.__stageInteraction?.onDblClick) window.__stageInteraction.onDblClick(e);
};

window.addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    if (!$('#regionDialog').hidden) {
      e.preventDefault();
      cancelRegion();
      return;
    }
    if (marking) {
      e.preventDefault();
      setMode('select');
      return;
    }
    return;
  }
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  const active = document.activeElement;
  if (active && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA' || active.tagName === 'SELECT' || active.isContentEditable)) return;
  if (document.querySelector('dialog[open]')) return;
  if (!$('#regionDialog').hidden) return;
  const key = String(e.key || '').toLowerCase();
  if (key === 'm' && !previous && $('#mark') && !$('#mark').hidden && !$('#mark').closest('[hidden]')) {
    e.preventDefault();
    startRegion();
  } else if (key === 'v' && $('#modeSelect') && !$('#modeSelect').hidden && !$('#modeSelect').closest('[hidden]')) {
    e.preventDefault();
    setMode('select');
  }
});
