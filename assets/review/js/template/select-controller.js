/* Template layout-family selection controller (route === 'template-select'). */
const orderedPages = () => pageOrder.map(key => data.pages.find(p => p.key === key)).filter(Boolean);

const state = Object.fromEntries(data.pages.map(p => [p.key, {
  selected: p.selected !== false,
  viewMode: 'both'
}]));

let searchQuery = '';
let globalViewMode = 'both';
const VIEW_CYCLE = ['both', 'source', 'skeleton'];
const VIEW_LABELS = { both: '并排', source: '源页', skeleton: '骨架' };

function matchesQuery(p, q) {
  if (!q) return true;
  const hay = [
    p.title,
    p.family,
    p.use_for,
    p.notes,
    ...(p.layout_names || []),
    ...(p.source_pages || []).map(String)
  ].filter(Boolean).join(' ').toLowerCase();
  return hay.includes(q);
}

function visiblePages() {
  const q = searchQuery.trim().toLowerCase();
  return orderedPages().filter(p => matchesQuery(p, q));
}

function updateSummary() {
  const all = orderedPages();
  const chosen = all.filter(p => state[p.key].selected !== false);
  const coveredUsage = chosen.reduce((sum, p) => sum + (Number(p.usage) || 0), 0);
  const summaryEl = $('#selectSummary');
  if (summaryEl) {
    summaryEl.textContent = `已选 ${chosen.length} / ${all.length} 个版式家族 · 覆盖 ${coveredUsage} 页`;
  }
  const dispatchLabel = $('#deckDispatchLabel');
  if (dispatchLabel) {
    dispatchLabel.textContent = chosen.length ? `提交版式选择 (${chosen.length})` : '提交版式选择';
  }
}

function parseSvgMarkup(markup) {
  if (!markup) return null;
  const parsed = new DOMParser().parseFromString(markup, 'image/svg+xml');
  const root = parsed.documentElement;
  if (!root || root.tagName === 'parsererror' || root.localName !== 'svg') return null;
  return document.importNode(root, true);
}

function formatSourcePages(p) {
  const pages = Array.isArray(p.source_pages) ? p.source_pages : [];
  if (!pages.length) return `使用 ${p.usage || 0} 页`;
  const shown = pages.slice(0, 8).join('、') + (pages.length > 8 ? ` 等 ${pages.length} 页` : '');
  return `使用 ${p.usage || pages.length} 页 · 第 ${shown} 页`;
}

function syncCardSelectionUI(card, key) {
  const checked = state[key].selected !== false;
  card.classList.toggle('selected', checked);
  card.classList.toggle('unselected', !checked);
  const checkbox = card.querySelector('input[type="checkbox"]');
  if (checkbox) checkbox.checked = checked;
}

function renderGrid() {
  const grid = $('#templateSelectGrid');
  const empty = $('#templateSelectEmpty');
  if (!grid) return;
  const shown = visiblePages();
  grid.replaceChildren();
  if (empty) empty.hidden = shown.length > 0;

  for (const p of shown) {
    const s = state[p.key];
    const card = document.createElement('article');
    card.className = 'select-card ' + (s.selected !== false ? 'selected' : 'unselected');
    card.dataset.family = p.key;
    card.dataset.viewMode = s.viewMode || globalViewMode;
    card.setAttribute('role', 'listitem');

    // Header: checkbox + title + usage badge + per-card view toggle
    const head = document.createElement('div');
    head.className = 'select-card-head';

    const toggle = document.createElement('label');
    toggle.className = 'select-card-toggle';
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = s.selected !== false;
    cb.setAttribute('aria-label', `收进模板：${p.title}`);
    cb.onchange = e => {
      s.selected = !!e.target.checked;
      syncCardSelectionUI(card, p.key);
      updateSummary();
    };
    const titleSpan = document.createElement('span');
    titleSpan.className = 'select-card-title';
    titleSpan.textContent = p.title || p.family || p.key;
    titleSpan.title = p.title || p.key;
    toggle.append(cb, titleSpan);

    const headActions = document.createElement('div');
    headActions.className = 'select-card-head-actions';
    const usageBadge = document.createElement('span');
    usageBadge.className = 'select-card-usage';
    usageBadge.textContent = `${p.usage || 0} 页`;
    const modeBtn = document.createElement('button');
    modeBtn.type = 'button';
    modeBtn.className = 'select-card-mode-btn';
    modeBtn.textContent = VIEW_LABELS[card.dataset.viewMode] || '并排';
    modeBtn.title = '切换并排 / 源页 / 骨架预览';
    modeBtn.onclick = e => {
      e.stopPropagation();
      const idx = VIEW_CYCLE.indexOf(s.viewMode || globalViewMode);
      const next = VIEW_CYCLE[(idx + 1) % VIEW_CYCLE.length];
      s.viewMode = next;
      card.dataset.viewMode = next;
      modeBtn.textContent = VIEW_LABELS[next];
    };
    headActions.append(usageBadge, modeBtn);
    head.append(toggle, headActions);

    // Visuals: source slide PNG + slot wireframe SVG
    const visuals = document.createElement('div');
    visuals.className = 'select-card-visuals';

    const sourcePane = document.createElement('div');
    sourcePane.className = 'select-pane select-pane-source';
    const sourceLabel = document.createElement('span');
    sourceLabel.className = 'select-pane-label';
    sourceLabel.textContent = '源页';
    if (p.png) {
      const img = document.createElement('img');
      img.alt = `${p.title || p.key} 代表源页`;
      img.draggable = false;
      assetFor(p.png, p.version).then(url => { if (url) img.src = url; });
      sourcePane.append(img);
    } else {
      const none = document.createElement('span');
      none.className = 'select-pane-empty';
      none.textContent = '暂无源页图';
      sourcePane.append(none);
    }
    sourcePane.append(sourceLabel);

    const skeletonPane = document.createElement('div');
    skeletonPane.className = 'select-pane select-pane-skeleton';
    const skeletonLabel = document.createElement('span');
    skeletonLabel.className = 'select-pane-label';
    skeletonLabel.textContent = '骨架';
    const svgNode = parseSvgMarkup(p.svgMarkup);
    if (svgNode) {
      skeletonPane.append(svgNode);
    } else {
      const none = document.createElement('span');
      none.className = 'select-pane-empty';
      none.textContent = '暂无骨架';
      skeletonPane.append(none);
    }
    skeletonPane.append(skeletonLabel);

    visuals.append(sourcePane, skeletonPane);

    // Metadata: use_for + source pages + slot count
    const meta = document.createElement('div');
    meta.className = 'select-card-meta';
    const useEl = document.createElement('div');
    useEl.className = 'select-card-use';
    useEl.textContent = p.use_for || (p.notes ? String(p.notes).split('\n')[0] : '');
    const pagesEl = document.createElement('div');
    pagesEl.className = 'select-card-pages';
    const pagesText = document.createElement('span');
    pagesText.textContent = formatSourcePages(p);
    const slotCount = Array.isArray(p.slots) ? p.slots.length : (p.slot_count || 0);
    const slotsText = document.createElement('span');
    slotsText.textContent = `${slotCount} 个槽位`;
    pagesEl.append(pagesText, slotsText);
    meta.append(useEl, pagesEl);

    card.append(head, visuals, meta);
    card.onclick = e => {
      if (e.target.closest('button, input, label')) return;
      s.selected = !(s.selected !== false);
      syncCardSelectionUI(card, p.key);
      updateSummary();
    };
    grid.append(card);
  }
  updateSummary();
}

function setGlobalViewMode(mode) {
  if (!VIEW_LABELS[mode]) return;
  globalViewMode = mode;
  for (const p of data.pages) state[p.key].viewMode = mode;
  document.querySelectorAll('.select-view-tabs button[data-preview-mode]').forEach(btn => {
    const active = btn.dataset.previewMode === mode;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-pressed', String(active));
  });
  document.querySelectorAll('#templateSelectGrid .select-card').forEach(card => {
    card.dataset.viewMode = mode;
    const modeBtn = card.querySelector('.select-card-mode-btn');
    if (modeBtn) modeBtn.textContent = VIEW_LABELS[mode];
  });
}

function selectAllVisible() {
  for (const p of visiblePages()) state[p.key].selected = true;
  renderGrid();
}

function invertVisible() {
  for (const p of visiblePages()) state[p.key].selected = !(state[p.key].selected !== false);
  renderGrid();
}

async function submitSelection() {
  if (!review) { note('本页只读：没有连上审阅宿主，选择存不进去', 'warn'); return false; }
  const selected = orderedPages().filter(p => state[p.key].selected !== false);
  if (!selected.length) { note('至少收一个版式', 'error'); return false; }
  const payload = {
    review_id: data.review_id,
    catalog_sha256: data.catalog_sha256 || '',
    source: data.source || '',
    selected: selected.map(p => p.key),
    families: Object.fromEntries(orderedPages().map(p => [p.key, {
      selected: state[p.key].selected !== false,
      title: p.title,
      family: p.family,
      usage: p.usage
    }])),
    submitted_at: new Date().toISOString(),
    provenance: {
      source: 'template_select_page',
      transport: (review && review.transport) || '',
      surface: 'planners-ppt-hell/template-select'
    }
  };
  try {
    await review.write(payload);
    const names = selected.map(p => p.title).join('、');
    let wakeRes = null;
    try {
      wakeRes = await review.wake({
        unit: '版式选择',
        text: `版式选择已提交：${selected.length} 个家族（${names}）；按选中的做 primitive，未选中的不要做。`
      });
    } catch (wakeErr) {}
    const suffix = wakeRes && wakeRes.verified ? '（已在会话日志里核对）' : '';
    note('版式选择已提交' + suffix, 'ok');
    return true;
  } catch (error) {
    note('版式选择未保存：' + error.message, 'error');
    return false;
  }
}

function askReload() {
  location.reload();
  return true;
}

function showLocalFallback() {
  if ($('#fallbackCommand')) $('#fallbackCommand').textContent = data.local_fallback_command || '';
  if ($('#fallbackDialog')) $('#fallbackDialog').showModal();
}

(async function boot() {
  document.title = (data.project ? data.project + ' · ' : '') + '版式选择';
  $('#project').textContent = (data.project || '版式选择') + ' · 版式选择';
  if ($('.ppt-toolbar')) $('.ppt-toolbar').hidden = true;
  if ($('.workspace')) $('.workspace').hidden = true;
  if ($('#templateSelectView')) $('#templateSelectView').hidden = false;
  if ($('#pagePrev')) $('#pagePrev').hidden = true;
  if ($('#pageNext')) $('#pageNext').hidden = true;
  if ($('#exportOutput')) $('#exportOutput').hidden = true;
  if ($('#pageDispatch')) $('#pageDispatch').hidden = true;
  $('#deckDispatchLabel').textContent = '提交版式选择';
  $('#deckDispatch').onclick = () => submitSelection();

  if ($('#selectSearch')) {
    $('#selectSearch').oninput = e => {
      searchQuery = e.target.value || '';
      renderGrid();
    };
  }
  if ($('#selectAllBtn')) $('#selectAllBtn').onclick = () => selectAllVisible();
  if ($('#invertSelectBtn')) $('#invertSelectBtn').onclick = () => invertVisible();
  document.querySelectorAll('.select-view-tabs button[data-preview-mode]').forEach(btn => {
    btn.onclick = () => setGlobalViewMode(btn.dataset.previewMode);
  });

  renderGrid();
  drawPulse();
  try {
    if (window.ReviewBridge) review = await connectWithTimeout(BRIDGE_TIMEOUT_MS);
  } catch (error) { review = null; }
  if (!review) {
    recoveryReady = true;
    workbenchReady = true;
    document.documentElement.dataset.workbenchReady = 'true';
    sayReadOnly(window.ReviewBridge
      ? '连不上审阅宿主（握手未落地）：本页只读 —— 内容可以看，选择存不进去。'
      : '没有加载到审阅桥：改动尚未保存。');
    if ($('#localFallback')) $('#localFallback').hidden = false;
    return;
  }
  $('#bridgeState').textContent = '已连接工作台（' + review.transport + '）';
  canCommand = false;
  recoveryReady = true;
  renderGrid();
  workbenchReady = true;
  document.documentElement.dataset.workbenchReady = 'true';
})();
