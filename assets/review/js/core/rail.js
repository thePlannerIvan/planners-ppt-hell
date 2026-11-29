/* Core left thumbnail rail, page order management, and pointer-only drag reorder. */
let index = 0;
const initialPageOrder = [...pageOrder];
const orderedPages = () => pageOrder.map(key => data.pages.find(p => p.key === key)).filter(Boolean);
const page = () => orderedPages()[index] || data.pages[0];
const validPageOrder = order => Array.isArray(order) && order.length === data.pages.length
  && new Set(order).size === data.pages.length
  && order.every(key => data.pages.some(p => p.key === key));
const pageOrderChanged = () => pageOrder.some((key, i) => key !== initialPageOrder[i]);

const updatedPages = new Set();
let railDragState = null;
let railSuppressClick = false;
let railButtons = new Map();

function pageKeyFromHash() {
  try { return decodeURIComponent(String(location.hash || '').replace(/^#/, '')); }
  catch (error) { return ''; }
}

function syncHash() {
  const p = page();
  if (!p) return;
  if (pageKeyFromHash() !== p.key) {
    try { location.hash = p.key; } catch (error) { /* Ignore opaque origin hash restrictions */ }
  }
}

addEventListener('hashchange', () => {
  const at = pageOrder.indexOf(pageKeyFromHash());
  if (at >= 0 && at !== index && typeof selectPage === 'function') selectPage(at);
});

function railClass(i, p) {
  const s = state[p.key] || {};
  if (data.route === 'template-select') return 'rail-button' + (s.selected === false ? ' discarded' : '');
  let statusClass = s.save_status || 'clean';
  if (data.route === 'template') {
    if (s.decision === 'discard') statusClass = 'error';
    else if (s.decision === 'revise' || (s.feedback || '').trim() || (s.annotations || []).length) statusClass = 'pending';
    else statusClass = 'clean';
  }
  return statusClass + (i === index ? ' active' : '') + (updatedPages.has(p.key) ? ' updated' : '');
}

function railTagText(s) {
  if (!s) return '';
  if (data.route === 'template-select') return s.selected === false ? '舍' : '';
  if (data.route === 'template') {
    if (s.decision === 'discard') return '舍弃';
    if (s.decision === 'revise' || (s.feedback || '').trim() || (s.annotations || []).length) return '返修';
    return '';
  }
  const bits = [];
  if (s.annotations && s.annotations.length) bits.push(s.annotations.length + '批注');
  if (s.svg_edits && s.svg_edits.length) bits.push(s.svg_edits.length + '改');
  const shortFn = typeof layoutShort === 'function' ? layoutShort : id => id;
  if (s.layout_staged) bits.push('版式待提交');
  else if (s.layout_requested && s.layout_requested !== s.layout_id) bits.push('版式待应用');
  else if (s.layout_id) bits.push('版式 ' + shortFn(s.layout_id));
  return bits.join(' ');
}

function clearRailDropCue() {
  document.querySelectorAll('#rail button.drop-before,#rail button.drop-after')
    .forEach(el => el.classList.remove('drop-before', 'drop-after'));
}

function railTargetAtPoint(clientY) {
  for (const button of document.querySelectorAll('#rail button[data-key]')) {
    const box = button.getBoundingClientRect();
    if (clientY >= box.top && clientY <= box.bottom) {
      return { button, before: clientY < box.top + box.height / 2 };
    }
  }
  return null;
}

function reorderPages(sourceKey, targetKey, before) {
  if (!sourceKey || !targetKey || sourceKey === targetKey) return false;
  const currentKey = page().key;
  const from = pageOrder.indexOf(sourceKey);
  let to = pageOrder.indexOf(targetKey);
  if (from < 0 || to < 0) return false;
  pageOrder.splice(from, 1);
  if (from < to) to--;
  if (!before) to++;
  to = Math.max(0, Math.min(pageOrder.length, to));
  pageOrder.splice(to, 0, sourceKey);
  index = Math.max(0, pageOrder.indexOf(currentKey));
  drawRail();
  if (typeof status === 'function') status();
  note('页面顺序待保存');
  return true;
}

function handleRailPointerDown(e) {
  if (e.button !== 0) return;
  const button = e.target.closest && e.target.closest('#rail button[data-key]');
  if (!button) return;
  railDragState = { button, key: button.dataset.key, pointerId: e.pointerId, startY: e.clientY, moved: false, target: null };
  try { button.setPointerCapture(e.pointerId); } catch (error) {}
}

function handleRailPointerMove(e) {
  if (!railDragState || e.pointerId !== railDragState.pointerId) return;
  const distance = Math.abs(e.clientY - railDragState.startY);
  if (!railDragState.moved && distance < 5) return;
  if (!railDragState.moved) {
    railDragState.moved = true;
    railDragState.button.classList.add('dragging');
  }
  const target = railTargetAtPoint(e.clientY);
  clearRailDropCue();
  if (target && target.button !== railDragState.button) {
    target.button.classList.add(target.before ? 'drop-before' : 'drop-after');
    railDragState.target = { key: target.button.dataset.key, before: target.before };
  } else {
    railDragState.target = null;
  }
}

function handleRailPointerUp(e) {
  if (!railDragState || e.pointerId !== railDragState.pointerId) return;
  const current = railDragState;
  current.button.classList.remove('dragging');
  clearRailDropCue();
  railDragState = null;
  if (!current.moved) return;
  railSuppressClick = true;
  setTimeout(() => { railSuppressClick = false; }, 0);
  const target = current.target || railTargetAtPoint(e.clientY);
  if (target) {
    const targetKey = target.key || target.button?.dataset.key;
    if (targetKey) reorderPages(current.key, targetKey, target.before);
  }
}

function drawRail() {
  const rail = $('#rail');
  if (!rail) return;
  const keepRail = rail.scrollTop;
  const panel = $('#reviewPanel');
  const keepPanel = panel ? panel.scrollTop : 0;
  rail.replaceChildren();
  railButtons = new Map();
  orderedPages().forEach((p, i) => {
    const b = document.createElement('button');
    b.className = railClass(i, p);
    b.dataset.key = p.key;
    const titleText = p.title || ('第 ' + (i + 1) + ' 页');
    b.title = updatedPages.has(p.key) ? (titleText + '（画面已更新，待复核）') : titleText;
    b.setAttribute('aria-label', '第 ' + (i + 1) + ' 页：' + titleText);
    const img = document.createElement('img');
    img.alt = '第 ' + (i + 1) + ' 页';
    img.draggable = false;
    assetFor(p.png, p.version).then(url => { if (url && !img.src.startsWith('data:image/png')) img.src = url; });
    b.append(img);
    const meta = document.createElement('div');
    meta.className = 'rail-meta';
    const t = document.createElement('span');
    const d = document.createElement('span');
    d.className = 'dot';
    t.append(d, document.createTextNode(String(i + 1)));
    meta.append(t);
    const tag = document.createElement('small');
    tag.className = 'rail-tag';
    tag.textContent = railTagText(state[p.key]);
    meta.append(tag);
    b.append(meta);
    b.onclick = () => {
      if (railSuppressClick) return;
      if (typeof selectPage === 'function') selectPage(pageOrder.indexOf(p.key));
    };
    b.onkeydown = e => {
      if (!e.altKey || !['ArrowUp', 'ArrowDown'].includes(e.key)) return;
      e.preventDefault();
      const from = pageOrder.indexOf(p.key), to = from + (e.key === 'ArrowUp' ? -1 : 1);
      if (to < 0 || to >= pageOrder.length) return;
      reorderPages(p.key, pageOrder[to], e.key === 'ArrowUp');
      document.querySelector('#rail button[data-key="' + p.key + '"]')?.focus();
    };
    rail.append(b);
    railButtons.set(p.key, { b, tag, i });
    if (canCommand && typeof refreshThumbnail === 'function') void refreshThumbnail(p);
  });
  rail.scrollTop = keepRail;
  if (panel) panel.scrollTop = keepPanel;
  if (keepRail || keepPanel) {
    requestAnimationFrame(() => {
      if (Math.abs(rail.scrollTop - keepRail) > 1) rail.scrollTop = keepRail;
      if (panel && Math.abs(panel.scrollTop - keepPanel) > 1) panel.scrollTop = keepPanel;
    });
  }
}

$('#rail').onpointerdown = handleRailPointerDown;
document.addEventListener('pointermove', handleRailPointerMove);
document.addEventListener('pointerup', handleRailPointerUp);
document.addEventListener('pointercancel', handleRailPointerUp);

function updateRail(keys) {
  if (!railButtons.size) { drawRail(); return; }
  const targets = (keys && keys.length) ? keys : railButtons.keys();
  for (const key of targets) {
    const at = railButtons.get(key);
    if (!at) continue;
    const p = data.pages.find(p => p.key === key), s = state[key];
    if (!p) continue;
    const nextClass = railClass(at.i, p);
    if (at.b.className !== nextClass) at.b.className = nextClass;
    const titleText = p.title || ('第 ' + (at.i + 1) + ' 页');
    at.b.title = updatedPages.has(p.key) ? (titleText + '（画面已更新，待复核）') : titleText;
    at.tag.textContent = railTagText(s);
  }
}
