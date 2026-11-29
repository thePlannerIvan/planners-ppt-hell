/* Template review controller (route === 'template'). Uses shared core + annotations without slides store sync or find/replace. */
const initialPageState = p => ({
  feedback: '',
  decision: 'pass',
  explicitDecision: false,
  rewrite_elements: [],
  notes: p.notes || '',
  annotations: [],
  assets: [],
  selected: p.selected !== false
});

const state = Object.fromEntries(data.pages.map(p => [p.key, initialPageState(p)]));
let dispatchBusy = false;
let templateStale = false;

function changed(p) {
  const s = state[p.key];
  return !!(s.feedback.trim() || s.annotations.length);
}

function status() { /* No-op draft/store autosave on template review route */ }

function autoState() {
  const p = page(), s = state[p.key];
  const hasChange = !!(s.feedback.trim() || s.annotations.length);
  if (hasChange && s.decision === 'pass') {
    s.decision = 'revise';
  } else if (!hasChange && !s.explicitDecision && s.decision === 'revise') {
    s.decision = 'pass';
  }
  updateTemplateDecisionUI();
  updateRail([p.key]);
}

function updateTemplateDecisionUI() {
  const p = page(), s = state[p.key];
  const dec = s.decision || ((s.feedback.trim() || s.annotations.length) ? 'revise' : 'pass');
  s.decision = dec;
  const sec = $('#templateDecisionSection');
  if (sec) sec.setAttribute('data-decision', p.key);
  const btnPass = $('#btnDecisionPass'), btnRevise = $('#btnDecisionRevise'), btnDiscard = $('#btnDecisionDiscard');
  if (btnPass) { btnPass.classList.toggle('active', dec === 'pass'); btnPass.setAttribute('data-choice', 'pass'); }
  if (btnRevise) { btnRevise.classList.toggle('active', dec === 'revise'); btnRevise.setAttribute('data-choice', 'revise'); }
  if (btnDiscard) { btnDiscard.classList.toggle('active', dec === 'discard'); btnDiscard.setAttribute('data-choice', 'discard'); }
}

function setTemplateDecision(choice) {
  const p = page(), s = state[p.key];
  s.decision = choice;
  s.explicitDecision = true;
  if (choice === 'revise' && !s.feedback.trim() && !s.annotations.length) $('#feedback').focus();
  updateTemplateDecisionUI();
  updateRail();
}

async function render() {
  $('#pagePrev').disabled = index === 0;
  $('#pageNext').disabled = index === data.pages.length - 1;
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
  $('#title').style.display = 'block';
  $('#feedback').value = s.feedback;
  $('#notes').value = s.notes;
  updateTemplateDecisionUI();
  mountInlineSvg(p);
  if (p.png) {
    const url = await assetFor(p.png, p.version);
    if (seq === slideSeq && url) $('#slide').src = url;
  } else {
    $('#slide').removeAttribute('src');
  }
  drawRail();
  drawRegions();
}

function selectPage(next) {
  if (!$('#regionDialog').hidden) { if ($('#regionNote').value.trim()) saveRegion(); else cancelRegion(); }
  index = Math.max(0, Math.min(data.pages.length - 1, next));
  $('#pagePrev').disabled = index === 0;
  $('#pageNext').disabled = index === data.pages.length - 1;
  return render();
}

function go(d) { selectPage(index + d); }

function showSubmit() {
  if (!$('#regionDialog').hidden && $('#regionNote').value.trim()) saveRegion();
  $('#submitDialogTitle').textContent = '提交模板审阅';
  const numChanged = data.pages.filter(p => changed(p) || state[p.key].decision === 'discard' || state[p.key].decision === 'revise').length;
  $('#templateNameSection').hidden = false;
  const tInput = $('#templateNameInput');
  if (tInput && !tInput.value) tInput.value = data.template_name || data.project || '';
  if (numChanged === 0) {
    $('#stats').textContent = '所有版式均已通过，无修改要求（整套提交无意见，将直接准备入库）';
    $('#submitBatchBtn').textContent = '全部通过并提交';
  } else {
    const numDiscard = data.pages.filter(p => state[p.key].decision === 'discard').length;
    const numRevise = data.pages.filter(p => changed(p) || state[p.key].decision === 'revise').length;
    $('#stats').textContent = `${data.pages.length - numChanged} 个通过 / ${numRevise} 个返修${numDiscard ? ` / ${numDiscard} 个舍弃` : ''}`;
    $('#submitBatchBtn').textContent = '提交批次反馈';
  }
  $('#submitDialog').showModal();
}

async function checkTemplateStale() {
  if (!review || !data.snapshot || typeof review.readText !== 'function') return false;
  try {
    const raw = await review.readText(data.snapshot, { optional: true });
    if (!raw) return false;
    const snap = JSON.parse(raw);
    if (snap && snap.review_id && snap.review_id !== data.review_id) {
      templateStale = true;
      if ($('#staleNote')) {
        $('#staleNote').hidden = false;
        $('#staleNote').textContent = '模板已重建，当前审阅页已过期；请重新加载最新审阅页后再提交。';
      }
      if ($('#deckDispatch')) $('#deckDispatch').disabled = true;
      return true;
    }
  } catch (err) { /* ignore transient read error */ }
  return false;
}

function showLocalFallback() {
  if ($('#fallbackCommand')) $('#fallbackCommand').textContent = data.local_fallback_command || '';
  if ($('#fallbackDialog')) $('#fallbackDialog').showModal();
}

async function dispatchFeedback(scope) {
  if (dispatchBusy) return false;
  if (!$('#regionDialog').hidden && $('#regionNote').value.trim()) saveRegion();
  dispatchBusy = true;
  try {
    if (templateStale || await checkTemplateStale()) {
      note('模板已重建，当前审阅页已过期；请重新加载后再提交', 'error');
      return false;
    }
    const overall = scope === 'deck' ? $('#overall').value.trim() : '';
    const numChanged = data.pages.filter(p => changed(p) || state[p.key].decision === 'discard' || state[p.key].decision === 'revise').length;
    const allPass = numChanged === 0;
    const tInput = $('#templateNameInput');
    const templateName = (tInput ? tInput.value.trim() : '') || data.template_name || data.project || '';
    if (allPass && !templateName) {
      note('全部版式通过时必须填写模板名称', 'error');
      return false;
    }
    const missingFeedback = data.pages.filter(p => {
      const s = state[p.key];
      const dec = s.decision || (changed(p) ? 'revise' : 'pass');
      return dec === 'revise' && !s.feedback.trim() && !(s.annotations && s.annotations.length) && !overall;
    });
    if (missingFeedback.length) {
      note('选择返修的版式需要填写意见或标注区域', 'error');
      return false;
    }
    const layouts = {};
    for (const p of data.pages) {
      const s = state[p.key];
      const dec = s.decision || (changed(p) ? 'revise' : 'pass');
      const annNotes = (s.annotations || []).map((a, i) => `批注${i + 1}: ${a.text}`);
      const combined = [s.feedback ? s.feedback.trim() : '', ...annNotes].filter(Boolean).join('\n');
      layouts[p.key] = {
        approved: dec === 'pass',
        decision: dec,
        custom_feedback: combined,
        ...(s.annotations && s.annotations.length ? { annotations: structuredClone(s.annotations) } : {})
      };
    }
    const passedCount = data.pages.filter(p => layouts[p.key].decision === 'pass').length;
    const revisedCount = data.pages.filter(p => layouts[p.key].decision === 'revise').length;
    const discardedCount = data.pages.filter(p => layouts[p.key].decision === 'discard').length;
    const payload = {
      review_id: data.review_id,
      submission_action: allPass ? 'approve_all' : 'submit_batch',
      approved: allPass,
      all_approved: allPass,
      template_name: templateName,
      overall_feedback: overall,
      layouts,
      provenance: {
        source: 'template_review_page',
        transport: (review && review.transport) || 'none',
        surface: 'planners-ppt-hell/template',
        submitted_at: new Date().toISOString()
      }
    };
    const wake = {
      unit: '整批',
      text: allPass
        ? `模板审阅：${data.pages.length} 个 Layout 全部通过（模板名「${templateName}」）—— 可以发布模板库了。`
        : `模板审阅：${passedCount} 通过${revisedCount ? ' / ' + revisedCount + ' 返修' : ''}${discardedCount ? ' / ' + discardedCount + ' 舍弃' : ''} —— 按反馈重建模板，其余不要动。`
    };
    if (!review) {
      note('本页只读：没有连上审阅宿主，反馈存不进去', 'warn');
      return false;
    }
    await review.write(payload);
    let wakeRes = null;
    try { wakeRes = await review.wake(wake); } catch (e) {}
    const verifiedSuffix = (wakeRes && wakeRes.verified) ? '（已在会话日志里核对）' : '';
    note((allPass ? '已全部通过并提交！可在对话框中确认是否正式入库' : '修改意见已提交，模型将按反馈重建模板') + verifiedSuffix, 'ok');
    return true;
  } catch (err) {
    note('保存失败：' + err.message, 'error');
    return false;
  } finally {
    dispatchBusy = false;
  }
}

async function submitBatch() {
  if (await dispatchFeedback('deck')) $('#submitDialog').close();
  else $('#submitMessage').textContent = $('#message').textContent;
}

function pendingWork() {
  const out = [];
  data.pages.forEach(p => {
    const s = state[p.key], bits = [];
    if (s.feedback.trim()) bits.push('意见');
    if (s.annotations.length) bits.push(s.annotations.length + ' 处批注');
    if (s.decision !== 'pass') bits.push(s.decision);
    if (bits.length) out.push(p.key + '：' + bits.join('、'));
  });
  return out;
}

function askReload() {
  const work = pendingWork();
  if (work.length) {
    $('#reloadWhat').textContent = work.join('\n');
    $('#reloadDialog').showModal();
    return false;
  }
  location.reload();
  return true;
}

$('#feedback').oninput = e => {
  state[page().key].feedback = e.target.value;
  if (e.target.value.trim()) state[page().key].decision = 'revise';
  autoState();
};

(async function boot(){
  document.title = (data.project ? data.project + ' · ' : '') + '模板人工审阅工作台';
  $('#project').textContent = (data.project || '模板版式') + ' · 模板审阅';
  $('#exportOutput').hidden = true;
  $('#pageDispatch').hidden = true;
  $('#localFallback').hidden = true;
  if ($('#attachRefBtn')) $('#attachRefBtn').hidden = true;
  if ($('#notesGroup')) $('#notesGroup').hidden = true;
  if ($('#feedbackGroup .panel-group-head')) $('#feedbackGroup .panel-group-head').hidden = true;
  if ($('#templateTools')) $('#templateTools').hidden = true;
  if ($('#findToggle')) $('#findToggle').hidden = true;
  if ($('#undoEditBtn')) $('#undoEditBtn').hidden = true;
  if ($('#redoEditBtn')) $('#redoEditBtn').hidden = true;
  if ($('#versionMenu')) $('#versionMenu').hidden = true;
  $('#templateDecisionSection').hidden = false;
  const modeLabel = $('#modeSelect span:last-child');
  if (modeLabel) modeLabel.textContent = '浏览';
  if ($('#modeSelect')) $('#modeSelect').title = '浏览画布（快捷键 V）';
  $('#feedbackHeading').textContent = '版式反馈要求';
  $('#feedback').placeholder = '对此版式的反馈要求（选择返修时填写）…';
  if ($('#deckDispatchLabel')) $('#deckDispatchLabel').textContent = '提交模板审阅';

  const fromHash = pageOrder.indexOf(pageKeyFromHash());
  if (fromHash >= 0) index = fromHash;
  render();
  sizePreview();
  drawPulse();
  try {
    if (window.ReviewBridge) review = await connectWithTimeout(BRIDGE_TIMEOUT_MS);
  } catch (error) { review = null; }
  if (!review) {
    recoveryReady = true;
    workbenchReady = true;
    document.documentElement.dataset.workbenchReady = 'true';
    sayReadOnly(window.ReviewBridge
      ? '连不上审阅宿主（握手未落地）：本页只读 —— 内容可以看，反馈存不进去。'
      : '没有加载到审阅桥：改动尚未保存。');
    if ($('#localFallback')) $('#localFallback').hidden = false;
    return;
  }
  $('#bridgeState').textContent = '已连接审阅宿主（' + review.transport + '）';
  drawRail();
  await checkTemplateStale();
  registerHostSyncListener(checkTemplateStale);
  canCommand = false;
  recoveryReady = true;
  workbenchReady = true;
  document.documentElement.dataset.workbenchReady = 'true';
  updateTemplateDecisionUI();
})();
