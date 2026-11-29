"""Shared inline SVG view preparation for workbench HTML generation and Store `get`."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from lib.svg_style_inline import expand_for_inline
from project_state import SVG, local, sha

XLINK_HREF = '{http://www.w3.org/1999/xlink}href'
SVG_NS = 'http://www.w3.org/2000/svg'
_URL_REF_RE = re.compile(r'url\(\s*#([^)\s]+)\s*\)')
ET.register_namespace('', SVG_NS)
ET.register_namespace('xlink', 'http://www.w3.org/1999/xlink')


def inline_svg_document(
    raw_svg,
    svg_path,
    root_dir,
    *,
    id_prefix,
    image_mode='project_rel',
    fallback_size=(1920, 1080),
    page_key=None,
    set_review_attrs=True,
    set_explicit_size=False,
):
    """Expand `<style>`/`:root` vars, strip `<style>`, isolate IDs, and resolve image refs safely."""
    if not (raw_svg or '').strip():
        return ''
    svg_path = Path(svg_path)
    root_resolved = Path(root_dir).resolve()
    svg_root = ET.fromstring(raw_svg)
    expand_for_inline(svg_root, raw_svg_text=raw_svg)

    id_map = {}

    def walk_assign(node):
        tag = node.tag.split('}')[-1]
        if set_review_attrs:
            identity = node.get('data-workbench-id')
            if identity:
                node.set('data-review-id', identity)
            else:
                node.attrib.pop('data-review-id', None)
        orig_id = node.get('id')
        if orig_id:
            new_id = id_prefix + orig_id
            id_map[orig_id] = new_id
            if set_review_attrs:
                node.set('data-orig-id', orig_id)
            node.set('id', new_id)
        if tag == 'image':
            if image_mode == 'project_rel':
                href = node.get('href') or node.get(XLINK_HREF) or ''
                if href and not href.startswith(('data:', 'http:', 'https:', '#')):
                    img_file = local(root_resolved, str((svg_path.parent / href).resolve()))
                    try:
                        if img_file.is_file():
                            rel = img_file.relative_to(root_resolved).as_posix()
                            ver = sha(img_file)[:12]
                            node.set('data-project-rel', rel)
                            node.set('data-project-ver', ver)
                    except OSError:
                        pass
            elif image_mode == 'file_uri':
                for attr in ('href', XLINK_HREF):
                    href = (node.get(attr) or '').strip()
                    if href and not href.startswith(('data:', 'http:', 'https:', '#')):
                        img_file = local(root_resolved, str((svg_path.parent / href).resolve()))
                        node.set(attr, img_file.as_uri())
            else:
                raise ValueError(f'Unsupported image_mode: {image_mode!r}')
        for child in node:
            walk_assign(child)

    walk_assign(svg_root)

    # Rewrite url(#...) and href="#..." references to match prefixed IDs
    if id_map:
        for node in svg_root.iter():
            for attr, val in list(node.attrib.items()):
                if not isinstance(val, str):
                    continue
                if 'url(#' in val:
                    new_val = _URL_REF_RE.sub(
                        lambda m: f'url(#{id_map.get(m.group(1), m.group(1))})', val
                    )
                    node.set(attr, new_val)
                elif attr in ('href', XLINK_HREF) and val.startswith('#'):
                    ref_id = val[1:]
                    if ref_id in id_map:
                        node.set(attr, '#' + id_map[ref_id])
            if node.tag.split('}')[-1] == 'style' and node.text:
                node.text = _URL_REF_RE.sub(
                    lambda m: f'url(#{id_map.get(m.group(1), m.group(1))})', node.text
                )

    if page_key is not None:
        svg_root.set('data-review-page', page_key)
    fw, fh = fallback_size
    if not svg_root.get('viewBox'):
        w = svg_root.get('width') or str(fw)
        h = svg_root.get('height') or str(fh)
        svg_root.set('viewBox', f'0 0 {w} {h}')
    if set_explicit_size:
        svg_root.set('width', str(fw))
        svg_root.set('height', str(fh))
    return ET.tostring(svg_root, encoding='unicode')


def prepare_inline_svg(root, key, page_record=None):
    """Expand `<style>`/`:root` vars, strip `<style>`, isolate IDs, and stamp project asset refs."""
    if page_record is not None:
        record = page_record
    else:
        from workbench_store import get_page
        record = get_page(root, key)
    raw_svg = record.get('svg') or ''
    if not raw_svg.strip():
        return ''
    svg_path = Path(record.get('svg_path') or Path(root) / SVG / f'{key}.svg')
    try:
        return inline_svg_document(
            raw_svg,
            svg_path,
            root,
            id_prefix=f'rvsvg_{key}_',
            image_mode='project_rel',
            fallback_size=(1920, 1080),
            page_key=key,
            set_review_attrs=True,
            set_explicit_size=False,
        )
    except ET.ParseError:
        return ''
    except ValueError as exc:
        raise ValueError(f'{key}: {exc}') from exc
