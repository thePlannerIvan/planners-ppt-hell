/* Slides page state store, autosave, recovery draft, CAS conflict rebase, and host sync. */
const initialPageState = p => ({
  feedback: '',
  decision: 'pass',
  rewrite_elements: [],
  notes: p.notes || '',
  annotations: [],
  assets: [],
  svg_edits: [],
  edit_history: [],
  redo_history: [],
  saved_edits: [],
  saved_notes: p.notes || '',
  save_status: 'clean',
  pending_save: null,
  task: null,
  layout_id: p.layout_id || '',
  layout_staged: null,
  layout_requested: null,
  selected: p.selected !== false
});

const state = Object.fromEntries(data.pages.map(p => [p.key, initialPageState(p)]));

let feedbackTasks = {};
let syncBusy = false;
let hostSync = null;
let feedbackSaveStatus = 'clean';
let stale = false;
let staleKeys = [];
let dispatchBusy = false;
let pendingDispatch = null;
let stagedTemplate = null;
let lastReplaceBatch = null;
let restoredDraftMeta = null;

const SAVE_DELAY_MS = 500;
const saveQueues = new Map();
let saveTimer = null;
let orderCommand = null;
let orderSavePromise = null;
let orderSaveError = false;
let pendingSnapshot = null;
let lastOutput = null;
let exportBusy = false;
let lastInteractionAt = 0;

function markInteraction() { lastInteractionAt = Date.now(); }
for (const evt of ['pointerdown', 'keydown', 'input', 'wheel']) {
  document.addEventListener(evt, markInteraction, { passive: true, capture: true });
}

const editSignature = edits => JSON.stringify(edits || []);
function pageDirty(p) {
  const s = state[p.key];
  return editSignature(s.svg_edits) !== editSignature(s.saved_edits) || s.notes !== s.saved_notes || !!s.pending_save;
}

function changed(p) {
  const s = state[p.key];
  return !!(s.feedback.trim() || s.annotations.length || s.assets.length || s.layout_staged);
}

function showLocalFallback() {
  $('#fallbackCommand').textContent = data.local_fallback_command || '请让主任务用同一项目目录启动 review_surface.py。';
  $('#fallbackDialog').showModal();
}

function commandUnsupported(message) {
  canCommand = false;
  if ($('#pageDispatch')) $('#pageDispatch').hidden = true;
  $('#localFallback').hidden = false;
  $('#bridgeState').classList.add('readonly-warn');
  $('#bridgeState').textContent = '持久保存不可用';
  note('未保存：' + message + '。请使用同一项目的本地工作台。', 'error');
}

async function workbenchCommand(command) {
  if (!canCommand || !review || typeof review.command !== 'function') throw new Error('当前环境不支持保存操作');
  const receipt = await review.command(command);
  if (!receipt || receipt.ok !== true) {
    const error = new Error(receipt?.error || '后端没有确认持久保存');
    error.receipt = receipt || {};
    if (/unsupported|capability|backend/.test(String(receipt?.code || ''))) commandUnsupported(error.message);
    throw error;
  }
  return receipt;
}

function drawSaveStatus() {
  const states = Object.values(state).map(s => s.save_status);
  const draftPending = canDraft && draftSignature() !== lastDraftSaved;
  const st = states.includes('conflict') ? 'conflict'
    : (states.includes('error') || feedbackSaveStatus === 'error' || orderSaveError) ? 'error'
    : (states.includes('saving') || states.includes('pending') || data.pages.some(pageDirty) || pageOrderChanged() || orderSavePromise || draftPending) ? 'saving'
    : 'clean';
  const label = { clean: '已保存', saving: '保存中', error: '保存失败', conflict: '版本冲突' };
  const el = $('#pageStatus');
  if (el) {
    el.textContent = label[st] || '已保存';
    el.className = 'header-status ' + st;
  }
  const retry = $('#retrySave');
  if (retry) retry.hidden = st !== 'conflict' && st !== 'error';
}

function pageLabel(key) {
  const found = data.pages.find(p => p.key === key);
  return (found && found.title) || key;
}

function drawStale() {
  const box = $('#staleNote');
  if (!box) return;
  box.hidden = !stale;
  if (stale) {
    box.textContent = '新版本与未保存内容冲突：' + staleKeys.map(pageLabel).join('、') + '。你的输入没丢，点「重试保存」把它接到最新版本上（新版本里别的改动不会被覆盖）。';
  }
}

function markStaleFromPages() {
  staleKeys = data.pages.filter(p => state[p.key].save_status === 'conflict').map(p => p.key);
  stale = !!staleKeys.length;
  drawStale();
}

function drawTaskState() {
  const tasks = Object.values(feedbackTasks).filter(t => t.pages?.[page().key]);
  const pending = tasks.filter(t => t.status === 'pending').length;
  const deckTemplate = Object.values(feedbackTasks).filter(t => t.status === 'pending' && t.template_id && !Object.keys(t.pages || {}).length).length;
  $('#taskState').textContent = pending ? `${pending} 项修改已提交`
    : deckTemplate ? '整套模板已提交，等待模型切换'
    : tasks.some(t => t.status === 'resolved') ? '修改已处理' : '';
}

function drawFeedbackTasks() {
  const key = page().key;
  const tasks = Object.values(feedbackTasks).filter(t => t.pages?.[key]).reverse();
  const pending = tasks.filter(t => t.status === 'pending'), history = tasks.filter(t => t.status === 'resolved');
  const makeRecord = (task, isHistory) => {
    const record = document.createElement('div');
    record.className = 'feedback-record';
    const item = task.pages[key] || {};
    const heading = document.createElement('div');
    heading.className = 'record-head';
    const label = document.createElement('span');
    label.textContent = isHistory ? '已处理' : task.notification_failed ? '已提交 · 通知失败' : '已提交';
    const date = document.createElement('time');
    const stamp = task.resolved_at || task.created_at;
    if (stamp) {
      date.dateTime = stamp;
      date.textContent = new Date(stamp).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    }
    heading.append(label, date);
    record.append(heading);
    const add = text => { if (text) { const p = document.createElement('p'); p.textContent = text; record.append(p); } };
    if (item.layout_id) {
      const found = typeof layoutRecord === 'function' ? layoutRecord(item.layout_id) : null;
      add('参考版式：' + (found ? found.layout.name : item.layout_id));
    }
    if (task.template_id) {
      const found = typeof galleryTemplate === 'function' ? galleryTemplate(task.template_id) : null;
      add('整套模板：' + (found ? found.name : task.template_id));
    }
    add(item.feedback);
    for (const annotation of item.annotations || []) add('批注：' + annotation.text);
    if (item.assets?.length) add('图片调整：' + item.assets.length + ' 处');
    add(task.overall_feedback);
    if (isHistory) {
      add(task.note);
      const button = document.createElement('button');
      button.className = 'review-secondary-action';
      button.textContent = '重新开启';
      button.onclick = () => reopenFeedback(task, key);
      record.append(button);
    } else if (task.notification_failed) {
      const button = document.createElement('button');
      button.className = 'review-secondary-action';
      button.textContent = '重试通知';
      button.onclick = () => notifyTask(task);
      record.append(button);
    }
    return record;
  };
  $('#pendingTasks').replaceChildren(...pending.map(t => makeRecord(t, false)));
  $('#feedbackHistory').replaceChildren(...history.map(t => makeRecord(t, true)));
  if (pendingDispatch?.pages?.[key]) {
    const record = document.createElement('div');
    record.className = 'feedback-record';
    const label = document.createElement('p');
    label.textContent = dispatchBusy ? '正在提交修改意见' : '修改意见尚未确认提交';
    const text = document.createElement('p');
    text.textContent = pendingDispatch.pages[key].feedback || '';
    const retry = document.createElement('button');
    retry.className = 'review-secondary-action';
    retry.textContent = '重试提交';
    retry.disabled = dispatchBusy;
    retry.onclick = () => dispatchFeedback(pendingDispatch.scope);
    record.append(label, text);
    for (const a of pendingDispatch.pages[key].annotations || []) {
      const p = document.createElement('p');
      p.textContent = '批注：' + a.text;
      record.append(p);
    }
    record.append(retry);
    $('#pendingTasks').prepend(record);
  }
  const pendingCount = pending.length + (pendingDispatch?.pages?.[key] ? 1 : 0);
  $('#pendingTaskSection').hidden = !pendingCount;
  $('#pendingCount').textContent = pendingCount;
  $('#historySection').hidden = !history.length;
  $('#historyCount').textContent = history.length;
  drawTaskState();
}

function status() {
  drawSaveStatus();
  drawTaskState();
  if (typeof updateTemplateButtons === 'function') updateTemplateButtons();
  scheduleWorkbench();
  scheduleDraft();
}

function autoState() {
  const p = page();
  updateRail([p.key]);
  status();
}

function baselineElement(p, id) {
  const doc = new DOMParser().parseFromString(p.svgMarkup || '', 'image/svg+xml');
  return [...doc.querySelectorAll('[data-workbench-id]')].find(el => el.getAttribute('data-workbench-id') === id);
}

function patchEdits(p, desired, acknowledged) {
  const output = [];
  const ids = new Set([...desired, ...acknowledged].map(rec => rec.review_id));
  for (const id of ids) {
    const after = desired.find(rec => rec.review_id === id) || {};
    const before = acknowledged.find(rec => rec.review_id === id) || {};
    if (JSON.stringify(after) === JSON.stringify(before)) continue;
    const base = baselineElement(p, id);
    if (!base) throw new Error('部分页面元素已变更；恢复草稿已保留');
    if (after.deleted) { if (!before.deleted) output.push({ element_id: id, kind: 'delete' }); continue; }
    if (before.deleted) throw new Error('已保存的删除需要先恢复历史版本');
    const original = extractTextState(base);
    const beforeText = before.text === undefined ? original.text : before.text;
    const afterText = after.text === undefined ? original.text : after.text;
    if (after.text_nodes || before.text_nodes) {
      if (!after.text_nodes && after.text !== undefined) applyTextToDom(base, after.text, after.lines);
      const nodes = after.text_nodes || svgTextNodes(base).nodes.map(({ element_id, slot, value }) => ({ element_id, slot, value }));
      if (JSON.stringify(nodes) !== JSON.stringify(before.text_nodes)) output.push({ element_id: id, kind: 'text_nodes', nodes });
    } else if (beforeText !== afterText || JSON.stringify(before.lines || null) !== JSON.stringify(after.lines || null)) {
      const spans = [...base.querySelectorAll(':scope > tspan')];
      const lines = Array.isArray(after.lines) ? after.lines : String(afterText).split('\n');
      if (Array.isArray(after.lines) || spans.length > 0 || String(afterText).includes('\n')) {
        output.push({ element_id: id, kind: 'text_lines', lines });
      } else {
        output.push({ element_id: id, kind: 'text', value: afterText });
      }
    }
    const attributes = {};
    if (before.font_size !== after.font_size) {
      attributes['font-size'] = after.font_size === undefined ? base.getAttribute('font-size') : String(after.font_size);
      base.querySelectorAll(':scope > tspan[font-size]').forEach(el => {
        output.push({
          element_id: el.getAttribute('data-workbench-id'),
          kind: 'attributes',
          attributes: { 'font-size': after.font_size === undefined ? el.getAttribute('font-size') : String(after.font_size) }
        });
      });
    }
    if (before.font_weight !== after.font_weight) {
      attributes['font-weight'] = after.font_weight === undefined ? base.getAttribute('font-weight') : String(after.font_weight);
      base.querySelectorAll(':scope > tspan[font-weight]').forEach(el => {
        output.push({
          element_id: el.getAttribute('data-workbench-id'),
          kind: 'attributes',
          attributes: { 'font-weight': after.font_weight === undefined ? el.getAttribute('font-weight') : String(after.font_weight) }
        });
      });
    }
    if (before.fill !== after.fill) {
      attributes.fill = after.fill === undefined ? base.getAttribute('fill') : String(after.fill);
      base.querySelectorAll(':scope > tspan[fill]').forEach(el => {
        output.push({
          element_id: el.getAttribute('data-workbench-id'),
          kind: 'attributes',
          attributes: { fill: after.fill === undefined ? el.getAttribute('fill') : String(after.fill) }
        });
      });
    }
    if ((before.dx || 0) !== (after.dx || 0) || (before.dy || 0) !== (after.dy || 0)) {
      const originalTransform = base.getAttribute('transform');
      const delta = (after.dx || after.dy) ? 'translate(' + Math.round(after.dx || 0) + ', ' + Math.round(after.dy || 0) + ')' : '';
      attributes.transform = delta ? (delta + (originalTransform ? ' ' + originalTransform : '')) : originalTransform;
    }
    for (const attr of ['x', 'y', 'width', 'height']) {
      if (before[attr] !== after[attr]) {
        attributes[attr] = after[attr] === undefined ? base.getAttribute(attr) : String(after[attr]);
      }
    }
    const assetChanged = after.asset_rel && after.asset_rel !== before.asset_rel;
    const parChanged = before.preserve_aspect_ratio !== after.preserve_aspect_ratio;
    const validPar = after.preserve_aspect_ratio === 'xMidYMid slice' || after.preserve_aspect_ratio === 'xMidYMid meet';
    if (assetChanged || (parChanged && validPar)) {
      const imgEdit = { element_id: id, kind: 'image' };
      if (assetChanged) imgEdit.asset_rel = after.asset_rel;
      if (parChanged && validPar) imgEdit.preserve_aspect_ratio = after.preserve_aspect_ratio;
      output.push(imgEdit);
    } else if (parChanged) {
      attributes.preserveAspectRatio = after.preserve_aspect_ratio === undefined
        ? base.getAttribute('preserveAspectRatio')
        : String(after.preserve_aspect_ratio);
    }
    if (Object.keys(attributes).length) output.push({ element_id: id, kind: 'attributes', attributes });
  }
  return output;
}

function scheduleWorkbench() {
  retainRecoveryDraft();
  clearTimeout(saveTimer);
  if (!canCommand) return;
  saveTimer = setTimeout(() => {
    for (const p of data.pages) {
      if (pageDirty(p) && state[p.key].save_status !== 'conflict'
          && !(inlineEditorState?.pageKey === p.key && inlineEditorState.composing)) {
        void savePage(p);
      }
    }
    if (pageOrderChanged()) void saveOrder();
  }, SAVE_DELAY_MS);
}

async function savePage(p) {
  if (!p) return false;
  const s = state[p.key];
  if (saveQueues.has(p.key)) return saveQueues.get(p.key);
  if (!pageDirty(p)) return true;
  if (!canCommand) { s.save_status = 'error'; commandUnsupported('宿主没有持久保存能力'); return false; }
  if (s.save_status === 'conflict') {
    note(p.key + ' 在宿主侧已经前进了一版：输入还在这页的恢复草稿里，点「重试保存」接到最新版本上', 'error');
    return false;
  }
  const work = (async () => {
    try {
      while (pageDirty(p)) {
        if (!s.pending_save) {
          const restoring = s.allow_restore && s.saved_edits.some(rec => {
            const next = s.svg_edits.find(n => n.review_id === rec.review_id);
            return (rec.deleted && !next?.deleted) || (rec.asset_rel && next?.asset_rel !== rec.asset_rel);
          });
          if (restoring) {
            if (!p.session_revision) throw new Error('没有可恢复的基版');
            if (!s.pending_restore) {
              s.pending_restore = { op: 'restore', operation_id: 'restore_' + uid(), page_key: p.key, base_revision: p.revision, revision: p.session_revision };
            }
            const restored = await workbenchCommand(s.pending_restore);
            if (!restored.revision) throw new Error('缺少恢复保存回执');
            p.revision = restored.revision;
            s.saved_edits = [];
            s.pending_restore = null;
          }
          s.allow_restore = false;
          s.pending_save = {
            command: {
              op: 'save', operation_id: 'save_' + uid(), page_key: p.key, base_revision: p.revision, author: 'human',
              render: true, edits: patchEdits(p, s.svg_edits, s.saved_edits), notes: s.notes
            },
            edits: structuredClone(s.svg_edits),
            notes: s.notes
          };
        }
        const pending = s.pending_save;
        s.save_status = 'saving';
        retainRecoveryDraft();
        drawSaveStatus();
        const receipt = await workbenchCommand(pending.command);
        if (!receipt.revision || receipt.page_key !== p.key) throw new Error('缺少页面版本保存回执');
        p.session_revision = p.session_revision || p.revision;
        p.revision = receipt.revision;
        p.preview_pending = receipt.rendered !== true;
        s.saved_edits = pending.edits;
        s.saved_notes = pending.notes;
        s.pending_save = null;
        s.save_status = pageDirty(p) ? 'pending' : 'clean';
        if (typeof refreshThumbnail === 'function') void refreshThumbnail(p);
        retainRecoveryDraft();
        void saveDraft();
        drawSaveStatus();
        try {
          const current = await workbenchCommand({ op: 'get', page_key: p.key });
          if (current.revision === p.revision) {
            p.history = current.history || [];
            p.parent = current.parent;
            if (page().key === p.key && typeof drawHistory === 'function') drawHistory(p);
          }
        } catch (error) { /* Save receipt remains authoritative even if history refresh fails. */ }
      }
      return true;
    } catch (error) {
      s.save_status = error.receipt?.code === 'conflict' ? 'conflict' : 'error';
      s.current_revision = error.receipt?.current_revision;
      s.recovery = error.receipt?.recovery;
      retainRecoveryDraft();
      void saveDraft();
      markStaleFromPages();
      drawSaveStatus();
      note(p.key + ' 未保存：' + error.message + (s.save_status === 'conflict'
        ? '；这一页在宿主侧已经前进了一版，点「重试保存」把输入接到最新版本上'
        : '；输入已保留'), 'error');
      return false;
    }
  })();
  saveQueues.set(p.key, work);
  try { return await work; } finally { saveQueues.delete(p.key); }
}

function adoptOrderFromHost(hostOrder) {
  const host = Array.isArray(hostOrder) ? hostOrder : [];
  const wanted = pageOrder.filter(key => host.includes(key));
  for (const key of host) if (!wanted.includes(key)) wanted.push(key);
  const isChanged = wanted.length !== pageOrder.length || wanted.some((key, i) => key !== pageOrder[i]);
  pageOrder = wanted;
  initialPageOrder.splice(0, initialPageOrder.length, ...host);
  orderCommand = null;
  return isChanged;
}

async function reconcileOrderFromHost() {
  const head = await workbenchCommand({ op: 'state' });
  return adoptOrderFromHost(head.order);
}

async function saveOrder() {
  if (orderSavePromise) return orderSavePromise;
  if (!pageOrderChanged()) return true;
  orderSaveError = false;
  const work = (async () => {
    let resynced = false;
    try {
      while (pageOrderChanged()) {
        if (!orderCommand) orderCommand = { op: 'order', operation_id: 'order_' + uid(), order: [...pageOrder], base_order: [...initialPageOrder] };
        try {
          const receipt = await workbenchCommand(orderCommand);
          if (!validPageOrder(receipt.order)) throw new Error('未收到页序保存回执');
          initialPageOrder.splice(0, initialPageOrder.length, ...receipt.order);
          orderCommand = null;
          retainRecoveryDraft();
        } catch (error) {
          if (error.receipt && error.receipt.code === 'conflict' && !resynced) {
            resynced = true;
            if (await reconcileOrderFromHost()) continue;
          }
          throw error;
        }
      }
      return true;
    } catch (error) {
      orderSaveError = true;
      note('页序未保存：' + error.message, 'error');
      retainRecoveryDraft();
      return false;
    }
  })();
  orderSavePromise = work;
  try { return await work; } finally { orderSavePromise = null; drawSaveStatus(); }
}

async function flushPages(pages = data.pages) {
  endInlineTextEdit(true);
  clearTimeout(saveTimer);
  if (!$('#regionDialog').hidden && $('#regionNote').value.trim()) saveRegion();
  let saved = true;
  for (const p of pages) if (!await savePage(p)) saved = false;
  return saved;
}

async function flushWorkbench(pages = data.pages) {
  let saved = await flushPages(pages);
  if (pageOrderChanged() && !await saveOrder()) saved = false;
  if (!await saveDraft()) saved = false;
  drawSaveStatus();
  return saved;
}

function unsavedEdits(s) {
  const acknowledged = s.saved_edits || [];
  return (s.svg_edits || []).filter(rec => {
    const before = acknowledged.find(x => x.review_id === rec.review_id);
    return !before || JSON.stringify(before) !== JSON.stringify(rec);
  });
}

async function rebasePageOnHost(p) {
  const s = state[p.key];
  const record = await workbenchCommand({ op: 'get', page_key: p.key });
  if (!record || !record.revision) throw new Error('没有读到宿主当前版本');
  const unsaved = unsavedEdits(s);
  const keepNotes = s.notes !== s.saved_notes ? s.notes : null;
  s.svg_edits = [];
  s.saved_edits = [];
  s.notes = s.saved_notes;
  s.pending_save = null;
  s.pending_restore = null;
  s.pending_history = null;
  s.allow_restore = false;
  if (!await mergeStoredPage(p, record)) throw new Error('宿主当前版本没有接上');
  s.svg_edits = unsaved.filter(rec => !(rec.deleted && !baselineElement(p, rec.review_id)));
  s.saved_edits = [];
  const missing = s.svg_edits.filter(rec => !baselineElement(p, rec.review_id))
    .map(rec => rec.orig_text ? ('文字「' + rec.orig_text.slice(0, 10) + '」') : '图形元素');
  if (keepNotes !== null) s.notes = keepNotes;
  s.current_revision = null;
  s.recovery = null;
  s.save_status = pageDirty(p) ? 'pending' : 'clean';
  if (page().key === p.key) {
    if (previous) { previous = false; historicalMarkup = null; }
    $('#notes').value = s.notes;
    await render();
  }
  await saveDraft();
  drawSaveStatus();
  if (missing.length) throw new Error('新版本里已经没有这些元素：' + missing.join('、') + '；你的输入还在这页的恢复草稿里，没有丢');
  return true;
}

async function retryAutosave() {
  endInlineTextEdit(true);
  const stuck = data.pages.filter(p => state[p.key].save_status === 'conflict');
  let rebased = 0;
  for (const p of stuck) {
    try { await rebasePageOnHost(p); rebased++; }
    catch (error) { note(p.key + ' 接不到最新版本：' + error.message, 'error'); retainRecoveryDraft(); await saveDraft(); }
  }
  staleKeys = data.pages.filter(p => state[p.key].save_status === 'conflict').map(p => p.key);
  stale = !!staleKeys.length;
  drawStale();
  const leftToSave = data.pages.filter(pageDirty).length;
  if (await flushWorkbench()) {
    note(rebased
      ? (leftToSave ? ('已把 ' + rebased + ' 页的输入接到最新版本上并保存') : ('已把 ' + rebased + ' 页接到最新版本上：输入本来就在最新版本里'))
      : '已保存', 'ok');
  }
}

async function mergeStoredPage(p, record) {
  if (pageDirty(p)) return false;
  p.svgMarkup = prepareStoredMarkup(p, record);
  const svg = new DOMParser().parseFromString(p.svgMarkup, 'image/svg+xml').documentElement;
  p.assets = [svg, ...svg.querySelectorAll('*')].flatMap((el, i) => {
    if (el.localName !== 'image' || !el.getAttribute('data-project-rel')) return [];
    const key = el.getAttribute('data-asset-key') || el.getAttribute('data-orig-id') || 'image_' + i;
    const rel = el.getAttribute('data-project-rel'), version = el.getAttribute('data-project-ver') || '';
    return [{
      asset_key: key, path: rel, version,
      width: Number(el.getAttribute('width') || 1), height: Number(el.getAttribute('height') || 1),
      fit: (el.getAttribute('preserveAspectRatio') || '').includes('slice') ? 'cover' : 'contain'
    }];
  });
  p.revision = record.revision;
  p.svg_path = record.svg_path;
  p.protected = record.protected;
  p.session_revision = null;
  p.history = record.history || [];
  p.parent = record.parent;
  if (typeof record.layout_id === 'string') p.layout_id = record.layout_id;
  const s = state[p.key];
  s.svg_edits = [];
  s.saved_edits = [];
  s.edit_history = [];
  s.redo_history = [];
  s.notes = record.notes || '';
  s.saved_notes = s.notes;
  s.save_status = 'clean';
  if (s.layout_requested && s.layout_requested === p.layout_id) s.layout_requested = null;
  if (page().key === p.key) {
    $('#notes').value = s.notes;
    if (typeof drawAssets === 'function') drawAssets();
  }
  if (typeof updateTemplateButtons === 'function') updateTemplateButtons();
  updateRail();
  return true;
}

async function onHostChanged(force) {
  if (hostSync) return hostSync;
  hostSync = syncFromHost(force);
  try { return await hostSync; } finally { hostSync = null; }
}

function busyWithInput() {
  if (inlineEditorState || dragState || marking) return true;
  if (Date.now() - lastInteractionAt < 1200) return true;
  return Object.values(state).some(s => s.pending_save);
}

let syncRetryTimer = null;
function scheduleSyncRetry() {
  if (syncRetryTimer) return;
  syncRetryTimer = setTimeout(() => { syncRetryTimer = null; void onHostChanged(); }, 1500);
}

async function syncFromHost(force) {
  pulseCount++;
  lastPulseAt = new Date().toLocaleTimeString('zh-CN', { hour12: false });
  drawPulse();
  if (!canCommand) return;
  if (!force && busyWithInput()) { scheduleSyncRetry(); return false; }
  try {
    const head = await workbenchCommand({ op: 'state' });
    const collectionChanged = head.order.length !== data.pages.length || head.order.some(key => !state[key]);
    if (collectionChanged) {
      if (inlineEditorState) {
        retainRecoveryDraft();
        note('正在原地改字：先收起编辑框，再同步页面集合。', 'error');
        return false;
      }
      const dropped = data.pages.filter(p => !head.order.includes(p.key) && pageDirty(p)).map(p => p.key);
      adoptOrderFromHost(head.order);
      if (dropped.length) {
        retainRecoveryDraft();
        note('有页面在宿主侧被删掉了：' + dropped.join('、') + ' 上未保存的输入留在恢复草稿里。', 'warn');
      }
      const selected = page()?.key;
      for (const key of head.order) {
        if (state[key]) continue;
        const p = {
          key, title: head.pages[key].title || key, assets: [], notes: '', history: [],
          layout_id: head.pages[key].layout_id || '',
          png: '_internal/03_png_preview/pages/' + key + '.png', svg: '_internal/02_svg_source/' + key + '.svg',
          version: head.pages[key].revision, preview_pending: true
        };
        state[key] = initialPageState(p);
        data.pages.push(p);
        await mergeStoredPage(p, await workbenchCommand({ op: 'get', page_key: key }));
      }
      data.pages = data.pages.filter(p => head.order.includes(p.key));
      for (const key of Object.keys(state)) if (!head.pages[key]) delete state[key];
      pageOrder = [...head.order];
      initialPageOrder.splice(0, initialPageOrder.length, ...head.order);
      index = Math.max(0, pageOrder.indexOf(selected));
      drawRail();
      await render();
    }
    const newlyUpdated = new Set();
    for (const p of data.pages) {
      const revision = head.pages?.[p.key]?.revision;
      if (!revision || revision === p.revision || saveQueues.has(p.key)) continue;
      if (pageDirty(p) || inlineEditorState?.pageKey === p.key) {
        scheduleSyncRetry();
        continue;
      }
      const record = await workbenchCommand({ op: 'get', page_key: p.key });
      await mergeStoredPage(p, record);
      updatedPages.add(p.key);
      newlyUpdated.add(p.key);
    }
    if (validPageOrder(head.order) && !pageOrderChanged()) {
      const selected = page().key;
      pageOrder = [...head.order];
      initialPageOrder.splice(0, initialPageOrder.length, ...head.order);
      index = pageOrder.indexOf(selected);
    }
    const failedNotifications = new Set(Object.values(feedbackTasks).filter(t => t.notification_failed).map(t => t.task_id));
    feedbackTasks = { ...feedbackTasks, ...head.tasks };
    for (const task of Object.values(feedbackTasks)) {
      if (failedNotifications.has(task.task_id)) task.notification_failed = true;
      for (const key of Object.keys(task.pages || {})) {
        if (state[key] && (!state[key].task || state[key].task.id === task.task_id)) {
          state[key].task = { id: task.task_id, status: task.status };
        }
        const layout = task.pages?.[key]?.layout_id;
        if (layout && task.status === 'pending' && state[key] && state[key].layout_id !== layout) {
          state[key].layout_requested = layout;
        }
      }
    }
    staleKeys = data.pages.filter(p => state[p.key].save_status === 'conflict').map(p => p.key);
    stale = !!staleKeys.length;
    drawStale();
    if (updatedPages.has(page().key) && !pageDirty(page()) && !inlineEditorState) {
      mountInlineSvg(page());
      updatedPages.delete(page().key);
    }
    for (const key of newlyUpdated) {
      const p = data.pages.find(p => p.key === key);
      if (p && typeof refreshThumbnail === 'function') void refreshThumbnail(p);
    }
    drawFeedbackTasks();
    drawRegions();
    if (typeof drawHistory === 'function') drawHistory(page());
    updateRail();
    status();
    if (!$('#findPanel').hidden && typeof updateFindMatches === 'function') updateFindMatches();
    return !stale;
  } catch (error) {
    note('读取新版本失败：' + error.message, 'error');
    return false;
  }
}

/* Recovery drafts */
const DRAFT_REL = data.draft || '';
const DRAFT_DEBOUNCE_MS = 800;
let draftTimer = null;
let draftPromise = null;
let lastDraftSaved = '';
let memoryRecoveryDraft = null;

function retainRecoveryDraft() {
  if (!recoveryReady) return;
  memoryRecoveryDraft = draftPayload();
}

function draftPayload(pages) {
  const out = {};
  data.pages.forEach(p => {
    const s = state[p.key];
    out[p.key] = {
      feedback: s.feedback, rewrite_elements: s.rewrite_elements, annotations: s.annotations,
      notes: s.notes, saved_notes: s.saved_notes,
      assets: s.assets.map(a => ({ ...a })), svg_edits: s.svg_edits, saved_edits: s.saved_edits,
      version: p.version, revision: p.revision, base_markup: p.svgMarkup, session_revision: p.session_revision,
      layout_id: s.layout_id, layout_staged: s.layout_staged, layout_requested: s.layout_requested,
      pending_save: s.pending_save, pending_restore: s.pending_restore, pending_history: s.pending_history,
      allow_restore: s.allow_restore, save_status: s.save_status, task: s.task
    };
  });
  return {
    review_id: data.review_id, feedback_schema: 2, page_order: [...pageOrder],
    at: new Date().toISOString(), pages: pages || out,
    staged_template: stagedTemplate,
    panel_collapsed: panelCollapsed,
    notification_failures: Object.values(feedbackTasks).filter(t => t.notification_failed).map(t => t.task_id),
    replace_batch: lastReplaceBatch,
    region_draft: !$('#regionDialog').hidden
      ? { page_key: page().key, rect, targets: pendingTargets, summary: pendingTargetSummary, text: $('#regionNote').value, rewrite: $('#allowRewrite').checked }
      : null,
    overall_feedback: $('#overall').value,
    pending_dispatch: pendingDispatch, order_command: orderCommand,
    pending_snapshot: pendingSnapshot, last_output: lastOutput,
    inline_editor: inlineEditorState
      ? { page_key: inlineEditorState.pageKey, element_id: inlineEditorState.reviewId, value: $('#inlineCanvasEditor').value }
      : null
  };
}

function draftSignature() {
  const payload = draftPayload();
  return JSON.stringify({ ...payload, at: undefined });
}

function scheduleDraft() {
  retainRecoveryDraft();
  if (!recoveryReady || !DRAFT_REL || !review || !canDraft) return;
  clearTimeout(draftTimer);
  draftTimer = setTimeout(saveDraft, DRAFT_DEBOUNCE_MS);
}

async function saveDraft() {
  retainRecoveryDraft();
  if (!recoveryReady || !DRAFT_REL || !review || !canDraft) return false;
  if (draftPromise) { await draftPromise; return saveDraft(); }
  const payload = draftPayload();
  const signature = JSON.stringify({ ...payload, at: undefined });
  if (signature === lastDraftSaved) { feedbackSaveStatus = 'clean'; drawSaveStatus(); return true; }
  feedbackSaveStatus = 'saving';
  drawSaveStatus();
  draftPromise = (async () => {
    try {
      const receipt = await review.draft(payload);
      if (receipt?.ok === false) throw new Error(receipt.error || '草稿未保存');
      lastDraftSaved = signature;
      feedbackSaveStatus = 'clean';
      drawSaveStatus();
      return true;
    } catch (error) {
      feedbackSaveStatus = 'error';
      drawSaveStatus();
      note('意见尚未保存：' + error.message + '；输入已保留，请重试。', 'warn');
      return false;
    }
  })();
  try { return await draftPromise; } finally { draftPromise = null; }
}

async function restoreDraft() {
  let draft = null;
  if (DRAFT_REL && review && canDraft) {
    try { draft = await readDraftFromBridge(DRAFT_REL); } catch (error) {}
  }
  if (memoryRecoveryDraft && (!draft || memoryRecoveryDraft.at > draft.at)) draft = memoryRecoveryDraft;
  if (!draft || typeof draft !== 'object' || !draft.pages) return;
  if (typeof draft.overall_feedback === 'string') $('#overall').value = draft.overall_feedback;
  let restored = 0;
  let orderRestored = false;
  if (validPageOrder(draft.page_order)) {
    pageOrder = [...draft.page_order];
    index = Math.max(0, pageOrder.indexOf(pageKeyFromHash()) >= 0 ? pageOrder.indexOf(pageKeyFromHash()) : index);
    orderRestored = pageOrder.some((key, i) => key !== initialPageOrder[i]);
  }
  data.pages.forEach(p => {
    const saved = draft.pages[p.key];
    if (!saved || typeof saved !== 'object') return;
    const s = state[p.key];
    if (typeof saved.feedback === 'string' && saved.feedback.trim()) { s.feedback = saved.feedback; restored++; }
    if (Array.isArray(saved.annotations) && saved.annotations.length) s.annotations = saved.annotations;
    if (Array.isArray(saved.assets) && saved.assets.length) s.assets = saved.assets;
    if (saved.task) s.task = saved.task;
    if (typeof saved.layout_staged === 'string') s.layout_staged = saved.layout_staged;
    if (typeof saved.layout_requested === 'string') s.layout_requested = saved.layout_requested;
    if (typeof saved.layout_id === 'string' && saved.layout_id) p.layout_id = saved.layout_id;
    s.pending_history = saved.pending_history || null;
    s.rewrite_elements = Array.isArray(saved.rewrite_elements) ? saved.rewrite_elements : [];
    const pending = !!saved.pending_save || editSignature(saved.svg_edits) !== editSignature(saved.saved_edits)
      || saved.notes !== saved.saved_notes || draft.inline_editor?.page_key === p.key;
    if (pending) {
      const staleEdits = typeof saved.version === 'string' && p.version !== undefined && saved.version !== p.version;
      s.svg_edits = staleEdits ? [] : (saved.svg_edits || []);
      s.saved_edits = staleEdits ? [] : (saved.saved_edits || []);
      s.notes = saved.notes || '';
      s.saved_notes = saved.saved_notes || '';
      s.pending_save = saved.pending_save || null;
      s.pending_restore = saved.pending_restore || null;
      s.allow_restore = !!saved.allow_restore;
      if (saved.base_markup) p.svgMarkup = saved.base_markup;
      p.session_revision = saved.session_revision;
      const current = p.revision;
      p.revision = saved.revision;
      s.save_status = current !== saved.revision && !s.pending_save ? 'conflict' : 'pending';
      if (s.save_status === 'conflict') s.current_revision = current;
      const editor = draft.inline_editor;
      if (editor?.page_key === p.key) {
        const base = baselineElement(p, editor.element_id);
        if (base) {
          const rec = s.svg_edits.find(rec => rec.review_id === editor.element_id)
            || { review_id: editor.element_id, tag: 'text', orig_text: extractTextState(base).text, dx: 0, dy: 0 };
          rec.text = editor.value;
          rec.lines = editor.value.split('\n');
          if (!s.svg_edits.includes(rec)) s.svg_edits.push(rec);
        }
      }
      restored++;
    }
  });
  pendingDispatch = draft.pending_dispatch || null;
  orderCommand = draft.order_command || null;
  if (typeof draft.staged_template === 'string' && draft.staged_template) stagedTemplate = draft.staged_template;
  lastReplaceBatch = draft.replace_batch || null;
  $('#undoReplace').disabled = !lastReplaceBatch;
  panelCollapsed = !!draft.panel_collapsed;
  togglePanel(!panelCollapsed);
  restoredDraftMeta = draft;
  pendingSnapshot = draft.pending_snapshot || null;
  lastOutput = draft.last_output || null;
  if (restored || orderRestored) {
    note('已读回恢复草稿（' + (restored ? restored + ' 页' : '页面顺序') + '），冲突内容不会自动覆盖新版本。', 'warn');
  }
}

function pendingWork() {
  const out = [];
  if (pageOrderChanged()) out.push('页面顺序已调整');
  data.pages.forEach(p => {
    const s = state[p.key], bits = [];
    if (s.feedback.trim()) bits.push('意见');
    if (s.annotations.length) bits.push(s.annotations.length + ' 处批注');
    if (s.svg_edits.length) bits.push(s.svg_edits.length + ' 处直改');
    if (s.assets.length) bits.push(s.assets.length + ' 张参考图');
    if (s.layout_staged) bits.push('版式');
    if (s.notes !== s.saved_notes) bits.push('备注');
    if (bits.length) out.push(pageLabel(p.key) + '：' + bits.join('、'));
  });
  return out;
}

async function askReload() {
  if (syncBusy) return false;
  if (!canDraft) {
    const work = pendingWork();
    if (work.length) {
      $('#reloadWhat').textContent = work.join('\n');
      $('#reloadDialog').showModal();
      return false;
    }
  }
  const btn = $('#reload') || $('#reloadButton');
  syncBusy = true;
  if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); }
  const railScroll = $('#rail').scrollTop, panelScroll = $('#reviewPanel').scrollTop;
  try {
    note('正在保存并同步…');
    const flushed = await flushWorkbench();
    if (!flushed) retainRecoveryDraft();
    const synced = await onHostChanged(true);
    if (!await saveDraft()) return false;
    if (!synced) note('已同步页面集合，但仍有没存上的输入；点「重试保存」把它们接到最新版本上', 'warn');
    else note(flushed ? '已同步最新页面' : '已同步页面集合；没存上的输入留在恢复草稿里', 'ok');
    return true;
  } finally {
    $('#rail').scrollTop = railScroll;
    $('#reviewPanel').scrollTop = panelScroll;
    syncBusy = false;
    if (btn) { btn.disabled = false; btn.removeAttribute('aria-busy'); }
  }
}

async function exportWorkbench() {
  if (exportBusy) return false;
  exportBusy = true;
  $('#exportOutput').disabled = true;
  try {
    if (!await flushWorkbench()) return false;
    if (!pendingSnapshot) pendingSnapshot = { op: 'snapshot', operation_id: 'snapshot_' + uid(), purpose: data.route || 'slides' };
    retainRecoveryDraft();
    await saveDraft();
    const receipt = await workbenchCommand(pendingSnapshot);
    if (!receipt.snapshot_id || !receipt.path) throw new Error('没有收到完整的快照回执');
    lastOutput = receipt;
    pendingSnapshot = null;
    retainRecoveryDraft();
    await saveDraft();
    const command = (data.export_command_base || 'ppt_pipeline export') + ' --snapshot ' + shellQuote(receipt.path);
    $('#exportPath').textContent = receipt.path;
    $('#exportCommand').textContent = command;
    $('#exportState').textContent = '输出快照已固定 · 尚未生成输出文件';
    const cmdDetails = $('#exportCommandDetails');
    if (review.transport === 'postMessage') {
      try {
        await review.wake({
          unit: '输出',
          text: '输出快照 ' + receipt.snapshot_id + ' 已持久保存。执行 ' + command + '。必须通过 load_snapshot 核验并消费此确切快照路径，不得新建快照或读取变化中的当前页；无需页面批准或反馈任务。'
        });
        $('#exportState').textContent = '快照已固定 · 已通知助手开始导出';
        if (cmdDetails) cmdDetails.open = false;
      } catch (error) {
        $('#exportState').textContent = '快照已固定 · 自动通知失败：' + error.message;
        if (cmdDetails) cmdDetails.open = true;
      }
    } else {
      $('#exportState').textContent = '快照已固定 · 请回到对话执行下方导出命令';
      if (cmdDetails) cmdDetails.open = true;
    }
    $('#exportDialog').showModal();
    return true;
  } catch (error) {
    retainRecoveryDraft();
    note('输出快照未确认：' + error.message + '；已保留重试记录', 'error');
    return false;
  } finally {
    exportBusy = false;
    $('#exportOutput').disabled = false;
  }
}
