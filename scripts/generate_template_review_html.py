#!/usr/bin/env python3
"""Generate the template review page using the unified modular review workbench.

模板审阅复用 `assets/review/shell.html` 共享底座与模板审阅控制器，保持与页面审阅一致的
左侧缩略图轨、中央 SVG 预览、右侧反馈与处理决定、顶部工具栏与 DSH 设计令牌，
实现统一的人工审阅体验。
"""
import argparse
import html
import json
import shlex
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from lib.review_html_builder import build_review_html
from project_state import PROJECT, TEMPLATE_REVIEW_SNAPSHOT, sha, template_version, write

ET.register_namespace('', 'http://www.w3.org/2000/svg')
ET.register_namespace('xlink', 'http://www.w3.org/1999/xlink')


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def esc(value):
    return html.escape(str(value or ""), quote=True)


_HIT_TEST_TAGS = frozenset({'text', 'rect', 'image', 'path', 'polygon', 'circle', 'ellipse', 'line', 'polyline'})
_NON_RENDER_CONTAINERS = frozenset({'defs', 'clipPath', 'mask', 'pattern', 'marker', 'symbol'})


def _stamp_template_review_ids(tree):
    counter = 0

    def walk(node, inside_defs):
        nonlocal counter
        tag = node.tag.split('}')[-1]
        in_defs = inside_defs or (tag in _NON_RENDER_CONTAINERS)
        if not in_defs and tag in _HIT_TEST_TAGS:
            counter += 1
            rid = node.get('data-review-id') or node.get('data-workbench-id') or node.get('id') or f'tpl_{counter}'
            node.set('data-review-id', rid)
        for child in node:
            walk(child, in_defs)

    walk(tree, False)


def inline_pack_canvas(root, path, tokens=''):
    tree = ET.parse(path).getroot()
    if not tree.get('viewBox'):
        w = tree.get('width') or '1920'
        h = tree.get('height') or '1080'
        tree.set('viewBox', f'0 0 {w} {h}')
    _stamp_template_review_ids(tree)
    if tokens:
        # 作用域限定：将 :root 替换为 svg，避免污染外层工作台宿主 DOM
        scoped_tokens = tokens.replace(':root', 'svg')
        style = ET.Element('{http://www.w3.org/2000/svg}style')
        style.text = scoped_tokens
        tree.insert(0, style)
    for node in tree.iter():
        if node.tag.split('}')[-1] != 'image':
            continue
        attr = 'href' if 'href' in node.attrib else '{http://www.w3.org/1999/xlink}href'
        href = node.get(attr, '')
        if href.startswith('data:') or href.startswith('http'):
            continue
        target = (path.parent / href).resolve()
        if root not in target.parents or not target.is_file():
            raise ValueError('Template image must resolve inside project: ' + href)
        rel = target.relative_to(root).as_posix()
        node.set(attr, rel)
        node.set('data-asset', rel)
        node.set('data-project-rel', rel)
        node.set('data-project-ver', sha(target)[:12])
    return ET.tostring(tree, encoding='unicode')


def layout_title(identity):
    stem = Path(identity).stem
    names = {
        'skyline_shell': 'Skyline Shell (基底板)',
        'p01_cover_dark': 'P01 深色封面',
        'p02_cover_white': 'P02 浅色封面',
        'p03_content_split': 'P03 左右对称对比',
        'p04_data_cards': 'P04 数据指标卡片',
        'p05_three_pillars': 'P05 三列立柱框架',
        'p06_chapter_divider': 'P06 章节过渡页',
    }
    if stem in names:
        return names[stem]
    return stem.replace('_', ' ').title()


def assemble_review_html(data):
    route = str((data or {}).get('route') or 'template')
    return build_review_html(route, data)


def _write_template_review_html(root, template_name, pages, layouts, package_format):
    """Assemble and write `00_template_review.html` and its snapshot record."""
    version = template_version(root)
    review_id = uuid.uuid4().hex
    data = {
        'project': template_name,
        'template_name': template_name,
        'review_id': review_id,
        'snapshot': f'{PROJECT}/{TEMPLATE_REVIEW_SNAPSHOT}',
        'order': layouts,
        'workbench_root': str(root),
        'route': 'template',
        'local_fallback_command': (
            f'python3 {shlex.quote(str(Path(__file__).with_name("review_surface.py")))} '
            f'{shlex.quote(str(root))} --face template'
        ),
        'pages': pages,
    }
    out = root / '00_template_review.html'
    out.write_text(assemble_review_html(data), encoding='utf-8')
    write(
        root / PROJECT / TEMPLATE_REVIEW_SNAPSHOT,
        {
            'review_id': review_id,
            'template_version': version,
            'html_sha256': sha(out),
            'layouts': layouts,
            'package_format': package_format,
        },
    )
    return out


def generate_layout_pack_review(root, pack, tokens, declared_layouts):
    """有 `layouts.json` 的包：按版式（不是 shell + primitive 路径）审阅。

    版式条目的 key 是 layout_id；每个 primitive 必须是已经做好的文件，否则审阅页没有可看的实现。
    """
    records = [item for item in declared_layouts(pack) if item.get('selected', True)]
    if not records:
        raise ValueError('layouts.json has no selected layouts')
    pages = []
    for record in records:
        primitive = pack / str(record.get('primitive') or '')
        if not str(record.get('primitive') or '') or not primitive.is_file():
            raise ValueError(f"layout {record['layout_id']} has no authored primitive; make primitives/ before review")
        relative_primitive = primitive.resolve().relative_to(pack.resolve())
        markup = inline_pack_canvas(root, primitive, tokens)
        preview = str(record.get('preview') or '')
        png = f'{PROJECT}/template_pack/{preview}' if preview and (pack / preview).is_file() else ''
        source_pages = record.get('source_pages') or []
        source_names = '、'.join(
            str(item.get('name') or '') for item in record.get('source_layouts') or [] if item.get('name'))
        pages.append({
            'key': record['layout_id'],
            'title': record['name'],
            'png': png,
            'svg': f'{PROJECT}/template_pack/{relative_primitive.as_posix()}',
            'svgMarkup': markup,
            'revision': 1,
            'version': sha(primitive)[:12],
            'notes': f"{record.get('use_for') or ''}\n源使用 {record.get('usage', 0)} 页：{', '.join(str(page) for page in source_pages[:10]) or '—'}\n源版式：{source_names or '—'}",
            'assets': [],
            'family': record.get('family') or '',
            'usage': record.get('usage') or 0,
        })
    manifest = load(pack / 'manifest.json')
    template_name = manifest.get('name') or root.name
    return _write_template_review_html(
        root, template_name, pages, [page['key'] for page in pages], 'four_piece_layouts'
    )


def generate_pack_review(root):
    from template.template_library import validate_pack_dir
    from template.layout_index import declared_layouts
    pack = root / PROJECT / 'template_pack'
    validation = validate_pack_dir(pack)
    if not validation['valid']:
        raise ValueError('Incomplete template pack: ' + str(validation['issues']))
    tokens = (pack / 'tokens.css').read_text(encoding='utf-8') if (pack / 'tokens.css').is_file() else ''
    if (pack / 'layouts.json').is_file():
        return generate_layout_pack_review(root, pack, tokens, declared_layouts)
    paths = [pack / 'skyline_shell.svg', *sorted((pack / 'primitives').glob('*.svg'))]
    layouts = [path.relative_to(pack).as_posix() for path in paths]

    manifest = load(pack / 'manifest.json')
    template_name = manifest.get('name') or root.name

    anchors = sorted((pack / 'anchors').glob('*.png'))
    anchor_map = {}
    for i, p in enumerate(paths):
        stem = p.stem
        direct_anchor = pack / 'anchors' / f'{stem}.png'
        if direct_anchor.is_file():
            anchor_map[p] = direct_anchor.relative_to(root).as_posix()
        elif i < len(anchors):
            anchor_map[p] = anchors[i].relative_to(root).as_posix()
        else:
            anchor_map[p] = ''

    pages = []
    for path, identity in zip(paths, layouts):
        v = sha(path)[:12]
        markup = inline_pack_canvas(root, path, tokens)
        pages.append({
            'key': identity,
            'title': layout_title(identity),
            'png': anchor_map.get(path, ''),
            'svg': path.relative_to(root).as_posix(),
            'svgMarkup': markup,
            'revision': 1,
            'version': v,
            'notes': f'模板原语: {identity}\n规范与约束见 SPEC.md',
            'assets': [],
        })

    return _write_template_review_html(root, template_name, pages, layouts, 'four_piece')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("project_dir")
    args = parser.parse_args()
    root = Path(args.project_dir).resolve()
    print(generate_pack_review(root))


if __name__ == "__main__":
    main()
