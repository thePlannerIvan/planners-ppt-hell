/* Slides main workbench controller, navigation, history preview, feedback dispatch, and boot. */
$('#project').textContent = (data.project || '项目') + ' · 页面工作台';

async function render() {
  $('#pagePrev').disabled = index === 0;
  $('#pageNext').disabled = index === data.pages.length - 1;
  endInlineTextEdit(true);
  if (!$('#regionDialog').hidden) { if ($('#regionNote').value.trim()) saveRegion(); else cancelRegion(); }
  const seq = ++slideSeq;
  const regionGesture = marking && start;
  if (!regionGesture) {
    marking = false;
    previous = false;
    historicalMarkup = null;
    historyPreviewSeq++;
    $('#preview').classList.remove('marking');
    $('#selection').hidden = true;
    $('#modeSelect').classList.add('active');
    $('#mark').classList.remove('active');
    $('#modeSelect').setAttribute('aria-pressed', 'true');
    $('#mark').setAttribute('aria-pressed', 'false');
  }
  const p = page(), s = state[p.key];
  syncHash();
  const slideTitle = (index + 1) + ' / ' + data.pages.length + ' · ' + p.title;
  $('#title').textContent = slideTitle;
  if ($('#headerSlideTitle')) $('#headerSlideTitle').textContent = slideTitle;
  $('#feedback').value = s.feedback;
  if (updatedPages.delete(p.key)) note('这一页已更新到最新版本', 'ok');
  $('#notes').value = s.notes;
  drawHistory(p);
  updateHistoryBanner(p);
  $('#compare').disabled = !p.parent && !p.previous;
  $('#compare').textContent = '查看修改前';
  mountInlineSvg(p);
  const url = await assetFor(p.png, p.version);
  if (seq === slideSeq && url) $('#slide').src = url;
  drawRail();
  drawAssets();
  drawRegions();
  drawFeedbackTasks();
  status();
  drawStale();
  if (!$('#layoutGalleryPanel').hidden) drawLayoutGallery();
  if (!$('#findPanel').hidden) updateFindMatches();
}

function selectPage(next) {
  const before = page();
  endInlineTextEdit(true);
  if (!$('#regionDialog').hidden) { if ($('#regionNote').value.trim()) saveRegion(); else cancelRegion(); }
  void savePage(before);
  void saveDraft();
  index = Math.max(0, Math.min(data.pages.length - 1, next));
  $('#pagePrev').disabled = index === 0;
  $('#pageNext').disabled = index === data.pages.length - 1;
  return render();
}

function go(d) { selectPage(index + d); }

const HISTORY_AUTHOR_LABELS = { human: '自动保存', model: 'AI 生成', import: '导入' };

function formatHistoryTimestamp(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const pad = n => String(n).padStart(2, '0');
  return `${pad(d.getMonth() + 1)}/${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function formatHistoryLabel(entry, p, historyIndex) {
  if (entry.revision === p.revision) return '当前版本';
  const stamp = formatHistoryTimestamp(entry.created_at);
  const author = HISTORY_AUTHOR_LABELS[entry.author] || '历史记录';
  return stamp ? `${stamp} · ${author}` : `${author} #${historyIndex}`;
}

function updateHistoryBanner(p) {
  const banner = $('#historyReadonlyBanner');
  if (!banner) return;
  banner.hidden = !previous;
  if (previous) {
    const select = $('#historyRevision');
    const selectedLabel = select && select.selectedOptions && select.selectedOptions[0]
      ? select.selectedOptions[0].textContent
      : '';
    const textEl = $('#historyReadonlyText');
    if (textEl) {
      textEl.textContent = selectedLabel && selectedLabel !== '当前版本'
        ? `正在预览历史版本（${selectedLabel}）· 只读`
        : '正在预览历史版本（只读，不可直接修改画布）';
    }
    const restoreBtn = $('#historyRestoreBtn');
    if (restoreBtn) restoreBtn.hidden = !select || !select.value || select.value === p.revision;
  }
  sizePreview();
}

function drawHistory(p) {
  const select = $('#historyRevision');
  const selected = select.value;
  select.replaceChildren();
  for (const [historyIndex, entry] of (p.history || [{ revision: p.revision, author: 'current' }]).entries()) {
    const option = document.createElement('option');
    option.value = entry.revision || '';
    option.textContent = formatHistoryLabel(entry, p, historyIndex);
    select.append(option);
  }
  if ([...select.options].some(option => option.value === selected)) select.value = selected;
  $('#restoreRevision').disabled = !select.value || select.value === p.revision;
  $('#compare').disabled = !p.parent && !p.previous;
}

async function previewHistoricalVersion(revision) {
  const p = page();
  endInlineTextEdit(true);
  if (!await flushWorkbench([p])) return false;
  const seq = ++historyPreviewSeq;
  if (!revision || revision === p.revision) {
    previous = false;
    historicalMarkup = null;
  } else {
    try {
      const record = await workbenchCommand({ op: 'get', page_key: p.key, revision });
      if (seq !== historyPreviewSeq || page().key !== p.key) return false;
      historicalMarkup = prepareStoredMarkup(p, record);
      previous = true;
    } catch (error) {
      note('历史版本读取失败：' + error.message, 'error');
      return false;
    }
  }
  $('#restoreRevision').disabled = !previous;
  $('#compare').textContent = previous ? '查看当前版本' : '查看修改前';
  marking = false;
  $('#selection').hidden = true;
  mountInlineSvg(p);
  drawRegions();
  updateHistoryBanner(p);
  return true;
}

async function returnToCurrentRevision() {
  const p = page();
  if ($('#historyRevision')) $('#historyRevision').value = p.revision || '';
  if (previous && !p.parent && p.previous) {
    await togglePrevious();
    return;
  }
  await previewHistoricalVersion(p.revision);
}

async function togglePrevious() {
  const p = page();
  const revision = previous ? p.revision : p.parent;
  if (revision) {
    await previewHistoricalVersion(revision);
    $('#historyRevision').value = revision;
    updateHistoryBanner(p);
  } else if (p.previous) {
    endInlineTextEdit(true);
    previous = !previous;
    historicalMarkup = null;
    mountInlineSvg(p);
    drawRegions();
    updateHistoryBanner(p);
    assetFor(previous ? p.previous : p.png, previous ? undefined : p.version).then(url => { if (url) $('#slide').src = url; });
  }
}

function confirmHistoricalRestore() {
  const p = page(), revision = $('#historyRevision').value;
  if (!revision || revision === p.revision) return;
  $('#restoreDialog').showModal();
}

async function restoreHistoricalRevision() {
  const p = page(), s = state[p.key], revision = $('#historyRevision').value;
  if (!revision || revision === p.revision) return;
  if (!await flushWorkbench([p])) return;
  try {
    if (!s.pending_history) {
      s.pending_history = { op: 'restore', operation_id: 'history_' + uid(), page_key: p.key, base_revision: p.revision, revision };
    }
    const receipt = await workbenchCommand(s.pending_history);
    if (!receipt.revision) throw new Error('没有收到历史恢复回执');
    const stored = await workbenchCommand({ op: 'get', page_key: p.key });
    if (stored.revision !== receipt.revision) throw new Error('恢复后又有新版本，恢复草稿已保留');
    s.pending_history = null;
    await mergeStoredPage(p, stored);
    p.preview_pending = true;
    previous = false;
    historicalMarkup = null;
    mountInlineSvg(p);
    drawHistory(p);
    updateHistoryBanner(p);
    $('#historyRevision').value = p.revision;
    $('#restoreRevision').disabled = true;
    status();
    await saveDraft();
    note('已恢复历史版本，历史仍保留', 'ok');
  } catch (error) {
    retainRecoveryDraft();
    note('恢复未完成：' + error.message, 'error');
  }
}

function reopenFeedback(task, key) {
  const source = task.pages?.[key], s = state[key];
  if (!source || !s) return;
  s.feedback = [s.feedback, source.feedback, task.overall_feedback].filter(Boolean).join('\n');
  const oldNotes = (source.annotations || []).map(a => '批注：' + a.text);
  if (oldNotes.length) s.feedback = [s.feedback, ...oldNotes].filter(Boolean).join('\n');
  s.assets.push(...(source.assets || []).filter(a => !s.assets.some(next => next.asset_key === a.asset_key)).map(a => structuredClone(a)));
  if (source.layout_id) s.layout_staged = source.layout_id;
  if (page().key === key) { $('#feedback').value = s.feedback; drawAssets(); togglePanel(true); }
  updateTemplateButtons();
  updateRail();
  autoState();
  note('已转为新修改意见，尚未提交', 'ok');
}

function detachSubmittedDraft(command) {
  for (const [key, item] of Object.entries(command.pages)) {
    const s = state[key];
    if (s.feedback === item.feedback) s.feedback = '';
    const sent = new Set((item.annotations || []).map(a => a.id || JSON.stringify(a)));
    s.annotations = s.annotations.filter(a => !sent.has(a.id || JSON.stringify(a)));
    s.assets = s.assets.filter(a => !(item.assets || []).some(sentItem => JSON.stringify(a) === JSON.stringify(sentItem)));
    syncRewriteScope(s);
  }
  if (command.scope === 'deck' && $('#overall').value.trim() === command.overall_feedback) $('#overall').value = '';
  $('#feedback').value = state[page().key].feedback;
  drawRegions();
  drawAssets();
  updateRail();
}

async function notifyTask(task) {
  try {
    const layoutCount = Object.values(task.pages || {}).filter(item => item.layout_id).length;
    const bits = [];
    if (task.template_id) bits.push('整套模板 ' + task.template_id);
    if (layoutCount) bits.push(layoutCount + ' 页参考版式');
    const detail = bits.length ? ('（' + bits.join('、') + '）') : '';
    if (review?.transport === 'postMessage') {
      await review.wake({
        unit: task.scope === 'page' ? Object.keys(task.pages)[0] : '整套',
        text: '工作台修改任务 ' + task.task_id + ' 已持久保存' + detail + '；读取持久任务及其页面绑定，只修改任务范围，版式按参考处理。'
      });
    }
    task.notification_failed = false;
    note(review?.transport === 'postMessage' ? '修改任务已提交' : '已保存为待处理任务；回到对话让模型读取后再改', 'ok');
    return true;
  } catch (error) {
    task.notification_failed = true;
    note('修改任务已提交，通知失败；可重试通知', 'warn');
    return false;
  } finally {
    drawFeedbackTasks();
    void saveDraft();
  }
}

async function dispatchFeedback(scope) {
  if (dispatchBusy) return false;
  if (!$('#regionDialog').hidden && $('#regionNote').value.trim()) saveRegion();
  if (!canCommand) { note('当前环境不支持提交修改任务', 'error'); return false; }
  if (scope === 'page' && stagedTemplate) { note('已选整套模板：请用「提交整套修改」一起提交，模型才能先切换模板再改页', 'error'); return false; }
  const overall = scope === 'deck' ? $('#overall').value.trim() : '';
  const pendingTemplate = scope === 'deck' ? stagedTemplate : null;
  const targets = pendingDispatch
    ? data.pages.filter(p => Object.hasOwn(pendingDispatch.pages, p.key))
    : (scope === 'page' ? [page()] : orderedPages()).filter(p => changed(p) || overall);
  if (!pendingDispatch && !targets.length && !pendingTemplate) {
    note('先填写修改意见、添加批注、选一个版式或换一套模板', 'error');
    return false;
  }
  if (uploads) { note('请等待图片上传完成', 'error'); return false; }
  dispatchBusy = true;
  try {
    const pagesSaved = await flushPages(targets);
    if (!pagesSaved) { note('意见还没能存上：先点「刷新工作台」同步一次再提交；你写的东西都留着', 'error'); return false; }
    if (pageOrderChanged() && !await saveOrder()) {
      note('页序暂未保存（不影响这次提交）：提交后点「刷新工作台」再同步一次。', 'warn');
    }
    if (!pendingDispatch) {
      const pages = {};
      for (const p of targets) {
        const s = state[p.key];
        const entry = {
          revision: p.revision, feedback: s.feedback,
          annotations: structuredClone(s.annotations), assets: structuredClone(s.assets),
          rewrite_elements: [...s.rewrite_elements]
        };
        if (s.layout_staged) entry.layout_id = s.layout_staged;
        pages[p.key] = entry;
      }
      pendingDispatch = {
        op: 'feedback', operation_id: 'feedback_' + uid(), scope, pages,
        overall_feedback: scope === 'deck' ? $('#overall').value.trim() : '',
        ...(pendingTemplate ? { template_id: pendingTemplate } : {})
      };
      detachSubmittedDraft(pendingDispatch);
      retainRecoveryDraft();
      drawFeedbackTasks();
      if (!await saveDraft()) return false;
    }
    const command = pendingDispatch;
    const receipt = await workbenchCommand(command);
    if (!receipt.task_id) throw new Error('没有收到持久任务 ID');
    for (const key of Object.keys(command.pages)) state[key].task = { id: receipt.task_id, status: 'pending' };
    const task = {
      task_id: receipt.task_id, scope: command.scope, pages: structuredClone(command.pages),
      template_id: command.template_id || '', overall_feedback: command.overall_feedback,
      status: 'pending', created_at: new Date().toISOString()
    };
    feedbackTasks[task.task_id] = task;
    for (const key of Object.keys(command.pages)) {
      const s = state[key], layout = command.pages[key]?.layout_id;
      if (s && layout) { s.layout_requested = layout; s.layout_staged = null; }
    }
    if (command.template_id) {
      galleryData.applied_template_id = command.template_id;
      for (const t of galleryData.templates) t.applied = t.template_id === command.template_id;
      stagedTemplate = null;
    }
    pendingDispatch = null;
    retainRecoveryDraft();
    await saveDraft();
    status();
    updateRail();
    await notifyTask(task);
    return true;
  } catch (error) {
    retainRecoveryDraft();
    note('任务未提交：' + error.message + '；意见已保留', 'error');
    return false;
  } finally {
    dispatchBusy = false;
    drawFeedbackTasks();
  }
}

function showSubmit() {
  endInlineTextEdit(true);
  if (!$('#regionDialog').hidden && $('#regionNote').value.trim()) saveRegion();
  $('#submitDialogTitle').textContent = '整套修改任务';
  $('#templateNameSection').hidden = true;
  const feedbackPages = data.pages.filter(p => { const s = state[p.key]; return !!(s.feedback.trim() || s.annotations.length || s.assets.length); }).length;
  const layoutTargets = data.pages.filter(p => state[p.key].layout_staged);
  const parts = [];
  if (feedbackPages) parts.push(feedbackPages + ' 页修改意见');
  if (layoutTargets.length) {
    const detail = layoutTargets.slice(0, 4).map(p => (p.title || p.key) + ' · ' + layoutShort(state[p.key].layout_staged)).join('、');
    parts.push(layoutTargets.length + ' 页参考版式（' + detail + (layoutTargets.length > 4 ? ' 等' : '') + '）');
  }
  const tpl = galleryTemplate(stagedTemplate);
  if (tpl) parts.push('整套模板 → ' + tpl.name);
  $('#stats').textContent = parts.length ? parts.join(' · ') : '还没有可提交的修改';
  $('#submitBatchBtn').textContent = '提交整套修改任务';
  $('#submitDialog').showModal();
}

async function submitBatch() {
  if (await dispatchFeedback('deck')) $('#submitDialog').close();
  else $('#submitMessage').textContent = $('#message').textContent;
}

$('#feedback').oninput = e => { state[page().key].feedback = e.target.value; autoState(); };
$('#notes').oninput = e => { state[page().key].notes = e.target.value; status(); };
$('#allowRewrite').onchange = () => scheduleDraft();
$('#regionNote').oninput = () => scheduleDraft();
$('#overall').oninput = () => scheduleDraft();

window.addEventListener('beforeunload', e => {
  retainRecoveryDraft();
  if (pageOrderChanged() || data.pages.some(pageDirty) || inlineEditorState?.dirty || (canDraft && draftSignature() !== lastDraftSaved)) {
    e.preventDefault();
    e.returnValue = '';
  }
});
window.addEventListener('pagehide', () => { retainRecoveryDraft(); });

(async function boot(){
  $('#exportLabel').textContent = '导出 PPT';
  const fromHash = pageOrder.indexOf(pageKeyFromHash());
  if (fromHash >= 0) index = fromHash;
  render();
  sizePreview();
  drawPulse();
  try {
    if (window.ReviewBridge) review = await connectWithTimeout(BRIDGE_TIMEOUT_MS);
  } catch (error) { review = null; }
  if (!review) {
    await restoreDraft();
    recoveryReady = true;
    if (!inlineEditorState) {
      await render();
    } else {
      drawRail();
      drawAssets();
      drawRegions();
      drawFeedbackTasks();
      status();
      drawStale();
    }
    workbenchReady = true;
    document.documentElement.dataset.workbenchReady = 'true';
    sayReadOnly(window.ReviewBridge
      ? '连不上审阅宿主（握手未落地）：本页只读 —— 内容可以看，反馈存不进去。'
      : '没有加载到审阅桥：改动尚未保存。');
    $('#localFallback').hidden = false;
    return;
  }
  const can = applyUploadCapability();
  $('#bridgeState').textContent = '已连接工作台（' + review.transport + '）' + (can ? ' · 可上传图片' : ' · 这个宿主不支持上传');
  drawRail();
  canDraft = DRAFT_REL !== '' && hasCapability('draft');
  await restoreDraft();
  recoveryReady = true;
  canCommand = hasCapability('command') && typeof review.command === 'function';
  $('#pageDispatch').hidden = !canCommand;
  if (!canCommand) commandUnsupported('当前页面不支持持久保存');
  else {
    try {
      const head = await workbenchCommand({ op: 'state' });
      const failedNotifications = new Set(Object.values(feedbackTasks).filter(t => t.notification_failed).map(t => t.task_id));
      feedbackTasks = { ...feedbackTasks, ...(head.tasks || {}) };
      for (const task of Object.values(feedbackTasks)) if (failedNotifications.has(task.task_id)) task.notification_failed = true;
      if (restoredDraftMeta) {
        for (const id of restoredDraftMeta.notification_failures || []) if (feedbackTasks[id]) feedbackTasks[id].notification_failed = true;
        if (restoredDraftMeta.feedback_schema !== 2) {
          for (const task of Object.values(feedbackTasks)) {
            const legacy = { ...task, pages: Object.fromEntries(Object.entries(task.pages || {}).filter(([key]) => state[key]?.task?.id === task.task_id)) };
            if (Object.keys(legacy.pages).length) detachSubmittedDraft(legacy);
          }
        }
      }
      for (const p of data.pages) {
        if (!pageDirty(p)) await mergeStoredPage(p, await workbenchCommand({ op: 'get', page_key: p.key }));
        else if (!state[p.key].pending_save) state[p.key].save_status = p.revision !== head.pages?.[p.key]?.revision ? 'conflict' : 'pending';
      }
      if (validPageOrder(head.order) && !pageOrderChanged()) {
        const key = page().key;
        pageOrder = [...head.order];
        initialPageOrder.splice(0, initialPageOrder.length, ...head.order);
        index = pageOrder.indexOf(key);
      }
    } catch (error) { commandUnsupported(error.message); }
  }
  if (!inlineEditorState) {
    await render();
  } else {
    drawRail();
    drawAssets();
    drawRegions();
    drawFeedbackTasks();
    status();
    drawStale();
  }
  if (restoredDraftMeta?.region_draft?.page_key === page().key) {
    const saved = restoredDraftMeta.region_draft;
    rect = saved.rect;
    pendingTargets = saved.targets || [];
    pendingTargetSummary = saved.summary || '';
    showRegionDialogWithHits();
    $('#regionNote').value = saved.text || '';
    $('#allowRewrite').checked = !!saved.rewrite;
  }
  workbenchReady = true;
  document.documentElement.dataset.workbenchReady = 'true';
  registerHostSyncListener(onHostChanged);
})();
