"""状态与版本：项目在磁盘上是什么、版本是多少、派生状态怎么算。

它是一件事，不拆。对外只有下面 `__all__` 这一份 interface——消费方逐个
具名导入，不再 `import *`，这样「谁依赖了什么」是可审计的。
画幅常量不在这里：画幅归做画面，见 `canvas_frame.py`。
"""
import hashlib
import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime, timezone

import canvas_frame

__all__ = [
    'PROJECT', 'CONTENT', 'REVIEW', 'VALIDATION', 'SVG', 'PNG', 'TEMPLATE_REVIEW_SNAPSHOT',
    'DIRECTION', 'ROUTES', 'WORKBENCH', 'workbench_active',
    'read', 'write', 'digest', 'sha', 'local', 'event',
    'manifest', 'content', 'sync', 'images', 'page_version', 'versions',
    'rendered', 'route', 'project_root_of', 'source_digest',
    'design_observations', 'design_observations_deck',
    'review_snapshot', 'review_current',
    'template_version', 'template_review_snapshot',
]

PROJECT = '_internal/00_project'
CONTENT = '_internal/01_content/page_content.json'
REVIEW = '_internal/05_review'
VALIDATION = '_internal/04_validation'
SVG = '_internal/02_svg_source'
PNG = '_internal/03_png_preview/pages'
WORKBENCH = '_internal/06_workbench'

def workbench_active(root):
    return (Path(root)/WORKBENCH/'head.json').is_file()
TEMPLATE_REVIEW_SNAPSHOT = 'template_review_snapshot.json'
DIRECTION = '_internal/01_content/design_direction.md'

ROUTES = ('slides',)
DEFAULT_ROUTE = 'slides'

def read(path, default=None):
    path = Path(path)
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default

def write(path, data):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.'+path.name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2); f.write('\n')
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def local(root, rel):
    root = Path(root).resolve(); p = (root / rel).resolve()
    if p == root or root not in p.parents: raise ValueError('path outside project: '+str(rel))
    return p

def event(root, kind, **details):
    p = root / PROJECT / 'flow_events.jsonl'
    with p.open('a', encoding='utf-8') as f:
        f.write(json.dumps({'time':datetime.now(timezone.utc).isoformat(),'type':kind,'details':details},ensure_ascii=False)+'\n')

def manifest(root):
    m = read(root / PROJECT / 'page_manifest.json', {})
    if m.get('version') != '5.0':
        raise ValueError('This project uses an older workflow. Finish with the archived Skill or migrate into a new v5 project; no in-place resume.')
    return m

def route(root):
    """单一 PPT 视觉工作台路线：固定返回 `slides`。"""
    return DEFAULT_ROUTE

def project_root_of(path):
    """项目里的任意路径 → 项目根（含 `_internal/00_project/page_manifest.json` 的那一层）。"""
    current = Path(path).resolve()
    for base in (current, *current.parents):
        if (base / PROJECT / 'page_manifest.json').is_file():
            return base
    return None

def content(root):
    data = read(root / CONTENT, {})
    pages = data.get('pages', [])
    if not isinstance(pages, list) or not pages: raise ValueError('Write the lightweight page_content.json first.')
    seen = set(); used = set()
    source = read(root / PROJECT / 'source/source_assets.json', {})
    available = {a['asset_id'] for a in source.get('assets', [])}
    for p in pages:
        k = p.get('page_key', '')
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}', k) or k in seen: raise ValueError('Each page needs a unique stable page_key: '+k)
        seen.add(k)
        # title 是这张页的名字，必须写；`content` 允许为空——一屏可以只有画面，没有上屏文字。
        # 这是内容层的规则，只拦「任何风格下都是缺陷」的事；真正空白的页面由检查画面的空页
        # 判据兜底（既无文字也无图）。
        if not str(p.get('title','')).strip(): raise ValueError(k+': title required')
        mode = p.get('mode')
        if mode is not None and mode not in ('讲','读'): raise ValueError(k+': mode must be 讲 or 读')
        refs = p.get('source_assets', [])
        if not isinstance(refs,list) or any(not isinstance(x,str) for x in refs): raise ValueError(k+': source_assets must contain asset IDs')
        used.update(refs)
    excluded = data.get('unused_assets', {})
    if not isinstance(excluded,dict) or any(not str(v).strip() for v in excluded.values()): raise ValueError('unused_assets maps asset ID to a reason')
    if used - available or set(excluded)-available: raise ValueError('unknown source asset IDs')
    if available - used - set(excluded): raise ValueError('Source assets not accounted for: '+', '.join(sorted(available-used-set(excluded))))
    return data

def sync(root):
    m = manifest(root); c = content(root)
    m['project'] = c.get('project','')
    m['pages'] = [{'page_key':p['page_key'],'title':p['title'],'mode':p.get('mode') or '读','svg_path':f'{SVG}/{p["page_key"]}.svg','png_path':f'{PNG}/{p["page_key"]}.png'} for p in c['pages']]
    write(root / PROJECT / 'page_manifest.json',m)
    return m

def images(root, svg):
    root=Path(root).resolve()
    result=[]
    for i,node in enumerate(ET.parse(svg).getroot().iter()):
        if node.tag.split('}')[-1] != 'image': continue
        href = node.get('href',node.get('{http://www.w3.org/1999/xlink}href',''))
        if not href or href.startswith(('data:','http:','https:','#')): raise ValueError('Use local project image files: '+href[:60])
        p = local(root, str((Path(svg).parent / href).resolve()))
        if not p.is_file(): raise ValueError('Missing image: '+str(p))
        if node.get('preserveAspectRatio') == 'none': raise ValueError('Image stretching is prohibited')
        key = node.get('data-asset-key') or node.get('id') or f'image_{i}'
        result.append({'asset_key':key,'path':p.relative_to(root).as_posix(),'sha256':sha(p),'width':float(node.get('width',1)),'height':float(node.get('height',1)), 'fit':'cover' if 'slice' in node.get('preserveAspectRatio','') else 'contain'})
    if len({x['asset_key'] for x in result}) != len(result): raise ValueError('Duplicate image asset key')
    return result

def page_version(root, p):
    """这一页的版本：只吃**这一页自己的**东西。

    `page` 记录里已经含它的 title／content／notes／mode／source_assets，加上它的 SVG、
    它引用的图、方向文件、模板与画幅——这一页变了，版本才变。

    整份 `source.md` 的哈希曾经也算在这里。代价是**改一页的字，全部页的版本一起变**：
    每一页的哈希版本号与缓存同时作废，一次改动要重渲整套页面（2026-10-07 实测：改五页标题，17 页全部重算）。
    材料级的变化由 `source_digest()` 在 `review_current()` 里单独判——那是整套审阅的事，
    不是单页版本的事。
    """
    if workbench_active(root):
        from workbench_store import get_page
        page=get_page(root,p['page_key'])
        if not page['revision']: raise ValueError('Page has no saved revision: '+p['page_key'])
        direction=root/DIRECTION
        return digest({'revision':page['revision'],'input':p,
                       'direction':sha(direction) if direction.is_file() else '',
                       'template':template_version(root), 'route':DEFAULT_ROUTE})
    svg = root / SVG / (p['page_key']+'.svg')
    m = manifest(root)
    source = read(root / PROJECT / 'source/source_assets.json', {})
    assets = {a['asset_id']:a for a in source.get('assets',[])}
    dependencies = {aid:sha(local(root,assets[aid]['normalized_path'])) for aid in p.get('source_assets',[])}
    direction = root / DIRECTION
    return digest({'page':p,'svg':sha(svg),'images':images(root,svg),'source_assets':dependencies,
        'direction':sha(direction) if direction.exists() else '',
        'mode':m.get('template_intake'), 'template':template_version(root)})

def source_digest(root):
    """材料副本 `source/source.md` 的哈希。"""
    document = root / PROJECT / 'source/source.md'
    return sha(document) if document.exists() else ''

def versions(root):
    if workbench_active(root):
        from workbench_store import ensure
        head=ensure(root)
        pages={p['page_key']:p for p in content(root)['pages']}
        return {key:page_version(root,pages[key]) for key in head['order']}
    return {p['page_key']:page_version(root,p) for p in content(root)['pages']}

def rendered(root, k, version):
    rec = read(root / VALIDATION / (k+'.json'), {})
    png = root / PNG / (k+'.png')
    return bool(rec.get('version')==version and rec.get('errors')==0 and png.is_file() and rec.get('png_sha256')==sha(png))


def design_observations(root, page_key):
    """Read-only measurements for the model's own design self-check.

    Facts about the page, not judgements: no pass/fail, no thresholds. They exist so
    the self-check in page_composition.md can be done against numbers instead of memory.
    v6.0: Honors <g>/leaf transform, inline <style>/:root vars, and measures
    lowest_content_bottom across <text>, <rect>, <image>, <circle>, <ellipse>, <line>, <path>.
    """
    svg = root / SVG / (page_key + '.svg')
    if not svg.is_file():
        return {}
    if canvas_frame.svg_frame(svg) != canvas_frame.Canvas():
        return {'measurement_scope': 'default-frame heuristics not applicable; inspect rendered page'}
    raw_text = svg.read_text(encoding='utf-8-sig')
    root_el = ET.fromstring(raw_text)

    from lib.svg_geometry import (
        _parse_path_to_points,
        compose_axis_aligned,
        parse_axis_aligned_transform,
    )
    from lib.svg_style_inline import inline_svg_styles_and_vars

    inline_svg_styles_and_vars(root_el, raw_text)

    parent_map = {child: parent for parent in root_el.iter() for child in parent}

    def tag(n):
        return n.tag.split('}')[-1]

    def num(n, attr, default=0.0):
        val = n.get(attr)
        if val is None:
            return default
        m = re.search(r"[-+]?(?:\d*\.)?\d+(?:[eE][-+]?\d+)?", str(val))
        return float(m.group(0)) if m else default

    def acc_tf(n):
        chain = []
        cur = n
        while cur is not None:
            chain.append(cur)
            cur = parent_map.get(cur)
        chain.reverse()
        acc = (0.0, 0.0, 1.0, 1.0)
        for item in chain:
            acc = compose_axis_aligned(acc, parse_axis_aligned_transform(item.get('transform', '')))
        return acc

    def eff_font_size(n, sx, sy):
        fs = num(n, 'font-size', 0.0)
        if fs <= 0:
            cur = parent_map.get(n)
            while cur is not None:
                fs = num(cur, 'font-size', 0.0)
                if fs > 0:
                    break
                cur = parent_map.get(cur)
        return fs * min(sx, sy)

    texts = [n for n in root_el.iter() if tag(n) == 'text']
    rects = [n for n in root_el.iter() if tag(n) == 'rect']
    images_el = [n for n in root_el.iter() if tag(n) == 'image']
    circles = [n for n in root_el.iter() if tag(n) in ('circle', 'ellipse')]
    lines_el = [n for n in root_el.iter() if tag(n) == 'line']
    paths_el = [n for n in root_el.iter() if tag(n) == 'path']

    sizes = set()
    for n in texts:
        _, _, sx, sy = acc_tf(n)
        fs = eff_font_size(n, sx, sy)
        if fs > 0:
            sizes.add(round(fs))
        for child in n:
            if tag(child) == 'tspan':
                cfs = num(child, 'font-size', 0.0) * min(sx, sy)
                if cfs > 0:
                    sizes.add(round(cfs))
    sizes = sorted(sizes)
    scale_ratio = round(sizes[-1] / sizes[0], 2) if len(sizes) > 1 else None

    groups = {}
    for n in rects:
        _, _, sx, sy = acc_tf(n)
        w, h = num(n, 'width') * sx, num(n, 'height') * sy
        if (w >= canvas_frame.CONTAINER_MIN_W and h >= canvas_frame.CONTAINER_MIN_H
                and not (w >= canvas_frame.FULL_BLEED_W and h >= canvas_frame.FULL_BLEED_H)):
            groups[(round(w), round(h))] = groups.get((round(w), round(h)), 0) + 1
    equal_containers = [f'{w}x{h}×{c}' for (w, h), c in sorted(groups.items()) if c >= 2]

    bottom_candidates = []
    for n in texts:
        dx, dy, sx, sy = acc_tf(n)
        ey = dy + num(n, 'y') * sy
        efs = eff_font_size(n, sx, sy)
        if ey < canvas_frame.BODY_TEXT_MAX_Y:
            bottom_candidates.append(ey + efs * 0.2)

    for n in rects + images_el:
        dx, dy, sx, sy = acc_tf(n)
        ey = dy + num(n, 'y') * sy
        ew = num(n, 'width') * sx
        eh = num(n, 'height') * sy
        if ew <= 0 or eh <= 0:
            continue
        if ew >= canvas_frame.FULL_BLEED_W and eh >= canvas_frame.FULL_BLEED_H:
            continue
        # Ignore full-height vertical grid rules
        if ew <= 4 and eh >= canvas_frame.FRAME_H * 0.75:
            continue
        if ey < canvas_frame.BODY_TEXT_MAX_Y and (ey + eh) <= canvas_frame.FOOTER_RULE_Y + 10:
            bottom_candidates.append(ey + eh)

    for n in circles:
        dx, dy, sx, sy = acc_tf(n)
        cy = dy + num(n, 'cy') * sy
        ry = (num(n, 'ry') or num(n, 'r')) * sy
        if ry > 0 and cy < canvas_frame.BODY_TEXT_MAX_Y and (cy + ry) <= canvas_frame.FOOTER_RULE_Y + 10:
            bottom_candidates.append(cy + ry)

    for n in lines_el:
        dx, dy, sx, sy = acc_tf(n)
        y1 = dy + num(n, 'y1') * sy
        y2 = dy + num(n, 'y2') * sy
        max_y = max(y1, y2)
        if max_y < canvas_frame.BODY_TEXT_MAX_Y:
            bottom_candidates.append(max_y)

    for n in paths_el:
        d = n.get('d', '')
        if not d:
            continue
        dx, dy, sx, sy = acc_tf(n)
        subpaths = _parse_path_to_points(d, dx, dy, sx, sy)
        pts = [pt for sp in subpaths for pt in sp]
        if pts:
            max_y = max(py for _, py in pts)
            min_y = min(py for _, py in pts)
            if min_y < canvas_frame.BODY_TEXT_MAX_Y and max_y <= canvas_frame.FOOTER_RULE_Y + 10:
                bottom_candidates.append(max_y)

    lowest = round(max(bottom_candidates), 1) if bottom_candidates else None
    void = round(canvas_frame.FOOTER_RULE_Y - lowest, 1) if lowest is not None else None

    # Include footer text too: the footer/folio baselines are themselves cross-page anchors.
    small = []
    for n in texts:
        dx, dy, sx, sy = acc_tf(n)
        ey = dy + num(n, 'y') * sy
        efs = eff_font_size(n, sx, sy)
        if 0 < efs <= canvas_frame.SMALL_TEXT_MAX_PX:
            small.append(round(ey))
    small = sorted(set(small))

    return {
        'type_tiers': sizes,
        'scale_ratio': scale_ratio,
        'equal_containers': equal_containers,
        'lowest_content_bottom': lowest,
        'gap_to_footer_rule': void,
        'small_text_baselines': small,
    }


def design_observations_deck(root, page_keys):
    """Per-page observations plus which small-text baselines are shared across pages."""
    obs = {k: design_observations(root, k) for k in page_keys}
    seen = {}
    for o in obs.values():
        for y in o.get('small_text_baselines', []):
            seen[y] = seen.get(y, 0) + 1
    for o in obs.values():
        o['shared_small_baselines'] = sorted(y for y in o.get('small_text_baselines', []) if seen.get(y, 0) > 1)
    return obs


def review_snapshot(root):
    return read(root / REVIEW / 'snapshot.json',{})

def review_current(root):
    try:
        snap=review_snapshot(root); v=versions(root)
        return bool(snap and snap.get('versions')==v and snap.get('order')==list(v) and
            snap.get('png_hashes')=={k: sha(root/PNG/(k+'.png')) if (root/PNG/(k+'.png')).is_file() else '' for k in v} and
            snap.get('source_sha256','')==source_digest(root) and
            snap.get('html_sha256')==sha(root/'02_visual_review.html'))
    except (OSError,ValueError,ET.ParseError): return False


def template_version(root):
    base=root/PROJECT
    paths=[base/'template_pack',base/'template_visuals']
    files=[f for p in paths for f in p.rglob('*') if f.is_file()]
    files += [base/n for n in ('template_profile.json','template_asset_registry.json') if (base/n).is_file()]
    return digest({str(f.relative_to(root)):sha(f) for f in files})


def template_review_snapshot(root):
    """模板审阅的握手快照：生成审阅页时写下，提交与发布时对照。

    页面审阅有 `snapshot.json` + `review_id`，模板审阅此前只有一个写在 HTML 里的
    内容摘要，因此旧标签页能批准新版本。这份快照把两者拉平。
    """
    return read(root / PROJECT / TEMPLATE_REVIEW_SNAPSHOT, {})
