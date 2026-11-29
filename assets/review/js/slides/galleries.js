/* Slides template/layout gallery drawers and page image asset controls. */
const galleryData = (data.gallery && Array.isArray(data.gallery.templates))
  ? data.gallery
  : { applied_template_id: '', templates: [] };
let layoutFilter = '';
let uploads = 0;

function galleryTemplate(id) { return galleryData.templates.find(t => t.template_id === id) || null; }
function layoutRecord(id) {
  if (!id) return null;
  for (const t of galleryData.templates) {
    const layout = (t.layouts || []).find(x => x.layout_id === id);
    if (layout) return { template: t, layout };
  }
  return null;
}
function activeTemplate() {
  return galleryTemplate(stagedTemplate) || galleryTemplate(galleryData.applied_template_id) || galleryData.templates[0] || null;
}
function layoutShort(id) {
  const found = layoutRecord(id);
  if (!found) return '已选';
  return found.layout.number || found.layout.name || '已选';
}

function updateTemplateButtons() {
  const s = state[page()?.key] || {};
  const deckBadge = $('#deckTemplateBadge'), layoutBadge = $('#pageLayoutBadge');
  if (deckBadge) {
    deckBadge.hidden = !stagedTemplate;
    deckBadge.textContent = stagedTemplate ? '整套待提交' : '';
  }
  if (layoutBadge) {
    const current = s.layout_staged || s.layout_requested || s.layout_id || '';
    const pending = !!(s.layout_staged || (s.layout_requested && s.layout_requested !== s.layout_id));
    layoutBadge.hidden = !current;
    layoutBadge.classList.toggle('pending', pending);
    layoutBadge.classList.toggle('applied', !pending && !!s.layout_id);
    layoutBadge.textContent = current ? layoutShort(current) : '';
  }
  const pageBtn = $('#pageLayoutBtn');
  if (pageBtn) {
    const found = layoutRecord(s.layout_staged || s.layout_requested || s.layout_id);
    pageBtn.title = found ? ('本页版式：' + found.layout.name + '（参考）') : '为本页选择参考版式';
  }
  const deckBtn = $('#deckTemplateBtn');
  if (deckBtn) {
    const t = galleryTemplate(stagedTemplate);
    deckBtn.title = t ? ('整套模板待提交：' + t.name) : '选择整套模板';
  }
}

function openTemplateGallery() {
  drawTemplateGallery();
  $('#templateGalleryDialog').showModal();
}

function galleryImage(src, name) {
  const img = document.createElement('img');
  img.alt = name;
  img.loading = 'lazy';
  if (src.startsWith('data:image/svg+xml;base64,')) img.src = src;
  else assetFor(src, '').then(url => { if (url) img.src = url; });
  return img;
}

function drawTemplateGallery() {
  const grid = $('#templateGalleryGrid');
  if (!grid) return;
  grid.replaceChildren();
  const current = stagedTemplate || galleryData.applied_template_id;
  if (!galleryData.templates.length) {
    const empty = document.createElement('p');
    empty.className = 'gallery-empty';
    empty.textContent = '还没有可用的整套模板。先让模型从模板库应用或提取一套。';
    grid.append(empty);
    return;
  }
  for (const t of galleryData.templates) {
    const card = document.createElement('button');
    card.type = 'button';
    card.className = 'gallery-card' + (t.template_id === current ? ' selected' : '');
    card.disabled = !t.selectable;
    card.setAttribute('aria-pressed', t.template_id === current ? 'true' : 'false');
    const thumb = document.createElement('div');
    thumb.className = 'thumb';
    if (t.cover) {
      thumb.append(galleryImage(t.cover, t.name));
    } else {
      const num = document.createElement('span');
      num.className = 'num';
      num.textContent = (t.layouts && t.layouts.length) ? t.layouts.length + ' 个版式' : '';
      thumb.append(num);
    }
    if (t.applied) {
      const flag = document.createElement('span');
      flag.className = 'flag';
      flag.textContent = '当前';
      thumb.append(flag);
    }
    const name = document.createElement('div');
    name.className = 'name';
    name.textContent = t.name;
    const sub = document.createElement('div');
    sub.className = 'sub';
    sub.textContent = ((t.layouts && t.layouts.length) ? t.layouts.length + ' 个版式' : '') + (t.selectable ? '' : ' · 仅参考');
    card.append(thumb, name);
    if (t.description) {
      const desc = document.createElement('div');
      desc.className = 'desc';
      desc.textContent = t.description;
      card.append(desc);
    }
    card.append(sub);
    if (t.selectable) card.onclick = () => stageTemplate(t.template_id);
    grid.append(card);
  }
}

function stageTemplate(id) {
  if (id === galleryData.applied_template_id) stagedTemplate = null;
  else stagedTemplate = stagedTemplate === id ? null : id;
  for (const p of data.pages) { const s = state[p.key]; if (s && s.layout_staged) s.layout_staged = null; }
  drawTemplateGallery();
  updateTemplateButtons();
  updateRail();
  scheduleDraft();
}

function resetTemplateChoice() {
  stagedTemplate = null;
  for (const p of data.pages) { const s = state[p.key]; if (s && s.layout_staged) s.layout_staged = null; }
  drawTemplateGallery();
  updateTemplateButtons();
  updateRail();
  scheduleDraft();
}

function closeGallery(which) {
  if (which === 'template') $('#templateGalleryDialog').close();
  else {
    $('#layoutGalleryPanel').hidden = true;
    $('#reviewPanel').classList.remove('gallery-open');
    togglePanel(true);
  }
}

function openLayoutGallery() {
  if (panelCollapsed) togglePanel(true);
  $('#reviewPanel').classList.add('gallery-open');
  $('#layoutGalleryPanel').hidden = false;
  layoutFilter = '';
  if ($('#layoutSearch')) $('#layoutSearch').value = '';
  drawLayoutGallery();
}

function drawLayoutGallery() {
  const grid = $('#layoutGalleryGrid');
  if (!grid) return;
  grid.replaceChildren();
  const t = activeTemplate();
  $('#layoutGalleryTitle').textContent = '本页版式';
  const hint = $('#layoutGalleryHint');
  if (hint) hint.textContent = (t ? ('当前模板：' + t.name + '。') : '') + '版式只作参考：模型按它组织页面，不会为套骨架删掉这页的主张和证据。';
  if (!t) {
    const empty = document.createElement('p');
    empty.className = 'gallery-empty';
    empty.textContent = '先选择一套模板，才有版式可选。';
    grid.append(empty);
    return;
  }
  const s = state[page().key];
  const activeIsApplied = !stagedTemplate || stagedTemplate === galleryData.applied_template_id;
  const current = s.layout_staged || (activeIsApplied ? s.layout_id : '');
  const query = layoutFilter.toLowerCase();
  const layouts = (t.layouts || []).filter(layout => {
    if (!query) return true;
    return [layout.layout_id, layout.name, layout.number].some(value => String(value || '').toLowerCase().includes(query));
  });
  if (!layouts.length) {
    const empty = document.createElement('p');
    empty.className = 'gallery-empty';
    empty.textContent = '没有匹配的版式。';
    grid.append(empty);
    return;
  }
  for (const layout of layouts) {
    const card = document.createElement('button');
    card.type = 'button';
    card.className = 'gallery-card' + (layout.layout_id === current ? ' selected' : '');
    card.setAttribute('aria-pressed', layout.layout_id === current ? 'true' : 'false');
    const thumb = document.createElement('div');
    thumb.className = 'thumb';
    if (layout.preview) thumb.append(galleryImage(layout.preview, layout.name));
    else {
      const num = document.createElement('span');
      num.className = 'num';
      num.textContent = layout.number || '—';
      thumb.append(num);
    }
    const name = document.createElement('div');
    name.className = 'name';
    name.textContent = layout.name || layout.number || '参考版式';
    const sub = document.createElement('div');
    sub.className = 'sub';
    sub.textContent = layout.description || (layout.number ? ('版式 ' + layout.number) : '');
    card.append(thumb, name);
    if (sub.textContent) card.append(sub);
    card.onclick = () => stageLayout(layout.layout_id);
    grid.append(card);
  }
}

function stageLayout(id) {
  if (!id) return;
  const s = state[page().key];
  const activeIsApplied = !stagedTemplate || stagedTemplate === galleryData.applied_template_id;
  if (activeIsApplied && id === s.layout_id) s.layout_staged = null;
  else s.layout_staged = s.layout_staged === id ? null : id;
  drawLayoutGallery();
  updateTemplateButtons();
  updateRail();
  scheduleDraft();
}

function resetLayoutChoice() {
  state[page().key].layout_staged = null;
  drawLayoutGallery();
  updateTemplateButtons();
  updateRail();
  scheduleDraft();
}

if ($('#layoutSearch')) {
  $('#layoutSearch').oninput = e => { layoutFilter = String(e.target.value || '').trim(); drawLayoutGallery(); };
}
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && !$('#layoutGalleryPanel').hidden) { e.preventDefault(); closeGallery('layout'); }
});

/* Compact reference-image attachment chips (attached for AI redesign beside #feedback) */
const refFileNames = new Map();

function refDisplayName(asset) {
  if (asset?.path && refFileNames.has(asset.path)) return refFileNames.get(asset.path);
  const base = String(asset?.path || '').split('/').pop() || '参考图';
  return base.replace(/-[0-9a-f]{10}(\.[A-Za-z0-9]+)$/i, '$1');
}

function drawAssets() {
  const wrap = $('#refAttachments');
  if (!wrap) return;
  wrap.replaceChildren();
  const p = page();
  const list = (state[p.key]?.assets || []).filter(a => a.operation === 'add');
  wrap.hidden = !list.length;
  for (const item of list) {
    const chip = document.createElement('div');
    chip.className = 'ref-chip';
    const img = document.createElement('img');
    img.className = 'ref-chip-thumb';
    img.alt = refDisplayName(item);
    assetFor(item.path, assetVersion(item)).then(url => { if (url) img.src = url; });
    const name = document.createElement('span');
    name.className = 'ref-chip-name';
    name.textContent = refDisplayName(item);
    name.title = name.textContent;
    const removeBtn = document.createElement('button');
    removeBtn.type = 'button';
    removeBtn.className = 'ref-chip-remove';
    removeBtn.textContent = '×';
    removeBtn.title = '移除参考图';
    removeBtn.setAttribute('aria-label', '移除参考图 ' + name.textContent);
    removeBtn.onclick = () => {
      state[p.key].assets = state[p.key].assets.filter(x => x.asset_key !== item.asset_key);
      drawAssets();
      autoState();
    };
    chip.append(img, name, removeBtn);
    wrap.append(chip);
  }
}

function applyUploadCapability() {
  const can = hasCapability('asset-upload');
  canUpload = can;
  if ($('#attachRefBtn')) $('#attachRefBtn').hidden = !can;
  if (!can) note('当前环境不支持上传图片：可填写修改意见与批注', '');
  return can;
}

function extOf(name) { const match = String(name || '').match(/\.[A-Za-z0-9]+$/); return match ? match[0].toLowerCase() : '.png'; }
function safeStem(name) { return String(name || 'image').replace(/\.[^.]+$/, '').replace(/[^\p{L}\p{N}._-]+/gu, '-').slice(0, 80) || 'image'; }

async function upload(file, key, isNew) {
  if (!canUpload) { note('当前环境不支持上传图片', 'error'); return; }
  if (!file || !String(file.type || '').startsWith('image/')) { note('只支持 PNG / JPEG / WEBP / GIF 图片', 'error'); return; }
  if (file.size > 12 * 1024 * 1024) { note('图片大小需小于 12MB', 'error'); return; }
  const targetKey = page().key, existing = state[targetKey].assets.find(x => x.asset_key === key);
  uploads++;
  note('参考图上传中…');
  try {
    const suffix = uid().replace(/-/g, '').slice(0, 10);
    const rel = '_internal/05_review/uploads/' + targetKey + '/' + safeStem(file.name) + '-' + suffix + extOf(file.name);
    const result = await review.upload(file, rel);
    const sha = String((result && result.sha256) || '');
    if (file.name) refFileNames.set(rel, file.name);
    state[targetKey].assets = state[targetKey].assets.filter(x => x.asset_key !== key);
    state[targetKey].assets.push({
      asset_key: key, operation: (isNew || existing?.operation === 'add') ? 'add' : 'replace',
      path: rel, sha256: sha, fit: 'contain', ratio: 'original', anchor: 'center'
    });
    note('参考图已附上；提交修改意见时将一并发给模型', 'ok');
    if (page().key === targetKey) drawAssets();
    updateRail();
    status();
  } catch (error) {
    note('上传失败：' + error.message, 'error');
  } finally {
    uploads--;
  }
}

function handleDroppedFiles(files) {
  const file = files && [...files].find(f => String(f.type || '').startsWith('image/'));
  if (file) upload(file, 'new_' + uid(), true);
}

function handlePasteFiles(e) {
  const file = [...(e.clipboardData?.items || [])].find(x => x.kind === 'file' && String(x.type || '').startsWith('image/'))?.getAsFile();
  if (file) {
    e.preventDefault();
    upload(file, 'new_' + uid(), true);
  }
}

if ($('#attachRefBtn')) {
  $('#attachRefBtn').onclick = () => $('#newFile')?.click();
  $('#attachRefBtn').ondragover = e => e.preventDefault();
  $('#attachRefBtn').ondrop = e => { e.preventDefault(); handleDroppedFiles(e.dataTransfer?.files); };
  $('#attachRefBtn').onpaste = handlePasteFiles;
}
if ($('#feedbackComposer')) {
  $('#feedbackComposer').ondragover = e => {
    if (canUpload) { e.preventDefault(); $('#feedbackComposer').classList.add('drag-over'); }
  };
  $('#feedbackComposer').ondragleave = () => $('#feedbackComposer').classList.remove('drag-over');
  $('#feedbackComposer').ondrop = e => {
    e.preventDefault();
    $('#feedbackComposer').classList.remove('drag-over');
    handleDroppedFiles(e.dataTransfer?.files);
  };
  $('#feedbackComposer').onpaste = handlePasteFiles;
}
if ($('#newFile')) {
  $('#newFile').onchange = e => {
    if (e.target.files[0]) upload(e.target.files[0], 'new_' + uid(), true);
    e.target.value = '';
  };
}
