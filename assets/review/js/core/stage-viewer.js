/* Core responsive stage viewer, inline SVG mounting, and server inline_svg hydration. */
let previous = false;
let historicalMarkup = null;
let historyPreviewSeq = 0;
let slideSeq = 0;
let panelCollapsed = false;

function currentSvgRoot() {
  return $('#svgStageWrap svg');
}

function findSvgEl(reviewId) {
  if (!reviewId) return null;
  const svg = currentSvgRoot();
  return svg ? [...svg.querySelectorAll('[data-review-id]')].find(el => el.getAttribute('data-review-id') === reviewId) || null : null;
}

function prepareStoredMarkup(p, record) {
  const inline = typeof record?.inline_svg === 'string' && record.inline_svg.trim() ? record.inline_svg : '';
  const raw = inline || (typeof record?.svg === 'string' ? record.svg : '');
  if (!raw.trim()) return '';
  const doc = new DOMParser().parseFromString(raw, 'image/svg+xml');
  const svg = doc.documentElement;
  if (!svg || svg.tagName === 'parsererror') throw new Error('版本 SVG 无效');
  if (inline) return inline;
  // Minimal fallback when server inline_svg is absent in unit tests: stamp data-review-id only.
  [svg, ...svg.querySelectorAll('[data-workbench-id]')].forEach(el => {
    const identity = el.getAttribute('data-workbench-id');
    if (identity) el.setAttribute('data-review-id', identity);
  });
  return new XMLSerializer().serializeToString(svg);
}

function mountInlineSvg(p) {
  const wrap = $('#svgStageWrap');
  wrap.replaceChildren();
  if (typeof window.selectedReviewId !== 'undefined') window.selectedReviewId = null;
  const markup = previous ? historicalMarkup : p.svgMarkup;
  if (!markup) {
    wrap.hidden = true;
    $('#slide').style.opacity = '1';
    if (typeof updateToolbarSelection === 'function') updateToolbarSelection();
    return;
  }
  wrap.hidden = false;
  const parsed = new DOMParser().parseFromString(markup, 'image/svg+xml');
  const source = parsed.documentElement;
  const xlink = 'http://www.w3.org/1999/xlink';
  source.querySelectorAll('image').forEach(el => {
    const href = el.getAttribute('href') || el.getAttributeNS(xlink, 'href') || '';
    if (href && !href.startsWith('data:')) {
      el.removeAttribute('href');
      el.removeAttributeNS(xlink, 'href');
    }
  });
  if (source.localName === 'svg') wrap.append(document.importNode(source, true));
  const svg = wrap.querySelector('svg');
  if (!svg) {
    wrap.hidden = true;
    $('#slide').style.opacity = '1';
    if (typeof updateToolbarSelection === 'function') updateToolbarSelection();
    return;
  }
  svg.querySelectorAll('image[data-project-rel]').forEach(imgEl => {
    const rel = imgEl.getAttribute('data-project-rel');
    const ver = imgEl.getAttribute('data-project-ver');
    if (rel) {
      assetFor(rel, ver).then(url => {
        if (url) {
          imgEl.setAttribute('href', url);
          imgEl.setAttributeNS(xlink, 'xlink:href', url);
        }
      });
    }
  });
  $('#slide').style.opacity = '0.01';
  sizePreview();
  if (!previous && typeof replaySvgEditsOnDom === 'function') replaySvgEditsOnDom();
  if (typeof updateToolbarSelection === 'function') updateToolbarSelection();
}

function positionFloating(element, anchor) {
  const margin = 8, width = element.offsetWidth, height = element.offsetHeight;
  const bounds = $('#preview').getBoundingClientRect();
  const minLeft = bounds.width >= width ? Math.max(margin, bounds.left) : margin;
  const maxLeft = bounds.width >= width ? Math.min(innerWidth - width - margin, bounds.right - width) : innerWidth - width - margin;
  const left = Math.max(minLeft, Math.min(maxLeft, anchor.left));
  let top = anchor.top - height - 8;
  if (top < Math.max(margin, bounds.top)) top = anchor.bottom + 8;
  if (top + height > Math.min(innerHeight - 68, bounds.bottom)) {
    top = Math.max(margin, Math.min(anchor.top - height - 8, innerHeight - height - 68));
  }
  element.style.left = left + 'px';
  element.style.top = top + 'px';
}

function sizePreview() {
  const stage = $('.stage'), box = $('#preview');
  if (!stage || !box) return;
  const vb = currentSvgRoot()?.viewBox?.baseVal;
  const slideEl = $('#slide');
  const ratio = vb && vb.width > 0 && vb.height > 0
    ? vb.width / vb.height
    : (slideEl && slideEl.naturalWidth && slideEl.naturalHeight ? slideEl.naturalWidth / slideEl.naturalHeight : 16 / 9);
  box.style.aspectRatio = String(ratio);
  const extraHeight = [...stage.children]
    .filter(el => el.id !== 'preview' && !el.hidden)
    .reduce((sum, el) => {
      const h = el.getBoundingClientRect().height;
      return sum + (h > 0 ? h + 8 : 0);
    }, 0);
  const availableHeight = Math.max(80, stage.clientHeight - 24 - extraHeight);
  const width = Math.max(80, Math.min(stage.clientWidth - 24, availableHeight * ratio));
  box.style.flexShrink = '0';
  box.style.maxHeight = 'none';
  box.style.width = width + 'px';
  box.style.height = (width / ratio) + 'px';
  if (typeof updateHighlightOverlay === 'function') updateHighlightOverlay();
  if (typeof positionInlineCanvasEditor === 'function') positionInlineCanvasEditor();
  if (typeof positionElementToolbar === 'function') positionElementToolbar();
}

function togglePanel(force) {
  panelCollapsed = typeof force === 'boolean' ? !force : !panelCollapsed;
  $('.workspace').classList.toggle('panel-collapsed', panelCollapsed);
  const button = $('#togglePanel');
  if (button) {
    button.setAttribute('aria-expanded', String(!panelCollapsed));
    button.title = button.ariaLabel = panelCollapsed ? '展开反馈侧栏' : '收起反馈侧栏';
    const iconEl = button.querySelector('[data-review-icon]');
    if (iconEl) iconEl.dataset.reviewIcon = panelCollapsed ? 'PanelRightOpen' : 'PanelRightClose';
    ReviewUI.refresh(button);
  }
  sizePreview();
  if (typeof scheduleDraft === 'function') scheduleDraft();
}

window.addEventListener('resize', sizePreview);
if ($('#slide')) $('#slide').onload = sizePreview;
