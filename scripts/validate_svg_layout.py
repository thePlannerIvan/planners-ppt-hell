#!/usr/bin/env python3
"""SVG checks that protect PPT conversion and catch real defects — not design taste."""
from image_diagnostics import image_frames

import argparse
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from canvas_frame import Canvas, project_frame, FRAME_H, FRAME_H_INT, FRAME_VIEWBOX, FRAME_W, FRAME_W_INT  # noqa: E402
from lib.svg_geometry import compose_axis_aligned, parse_axis_aligned_transform
from lib.svg_style_inline import css_declarations, resolve_var_string
from project_state import digest, sha, project_root_of  # noqa: E402

def validator_fingerprint(scripts):
    """Identify the local rules that produced a cached check report."""
    paths = ('validate_svg_layout.py', 'lib/svg_geometry.py', 'lib/svg_style_inline.py',
             'image_diagnostics.py', 'canvas_frame.py', 'project_state.py')
    return digest({name: sha(scripts / name) if (scripts / name).is_file() else None
                   for name in paths})


TEXT_RE = re.compile(r"\s+")
EMOJI_RE = re.compile(
    r"[\U0001F300-\U0001FAFF\u2600-\u26FF\u2700-\u27BF\u2B50\u23F0-\u23FA]"
)

CANVAS_W = FRAME_W
CANVAS_H = FRAME_H
MARGIN = 60.0
VALID_FONT_WEIGHTS = {"normal", "bold", "100", "200", "300", "400", "500", "600", "700", "800", "900"}

# Reading mode drives the readability floor. 1 SVG px = 0.5 pt on a 13.333in slide,
# so 12px is 6pt (nothing is readable below this at any zoom) and 18px is 9pt.
MODE_FLOOR = {"讲": 18.0, "读": 12.0}
DEFAULT_MODE = "读"

# v6.0: <style>, :root var(--...), stroke-dasharray, and <tspan dy> are natively supported by native_svg_to_ppt.py!
PROHIBITED_ELEMENTS = ["foreignObject", "filter", "use", "marker", "mask", "animate"]
PROHIBITED_ATTRIBUTES = [
    "textLength", "lengthAdjust",
    "marker-start", "marker-mid", "marker-end",
]
PROHIBITED_TRANSFORMS = ["rotate(", "skew(", "skewX(", "skewY(", "matrix("]


# ── Helpers ──────────────────────────────────────────────────────

def parse_float(value, default=0.0):
    if value is None:
        return default
    m = re.search(r"[-+]?(?:\d*\.)?\d+(?:[eE][-+]?\d+)?", str(value))
    return float(m.group(0)) if m else default


def parse_color(value):
    if not value or value == "none":
        return None
    v = value.strip().upper()
    if v.startswith("URL("):
        return None
    return v


_NAMED_RGB = {
    "white": (255, 255, 255),
    "black": (0, 0, 0),
    "yellow": (255, 255, 0),
    "lightyellow": (255, 255, 224),
    "lemonchiffon": (255, 250, 205),
    "lightgoldenrodyellow": (250, 250, 210),
    "cornsilk": (255, 248, 220),
    "gold": (255, 215, 0),
    "khaki": (240, 230, 140),
    "palegoldenrod": (238, 232, 170),
    "ivory": (255, 255, 240),
    "snow": (255, 250, 250),
    "whitesmoke": (245, 245, 245),
    "aliceblue": (240, 248, 255),
    "ghostwhite": (248, 248, 255),
}


def parse_rgb_color(value, custom_properties=None):
    """Resolve CSS vars and parse hex/rgb()/rgba()/named color into (r, g, b, alpha)."""
    if not value:
        return None
    resolved = resolve_var_string(str(value).strip(), custom_properties or {}).strip()
    low = resolved.lower()
    if not low or low in ("none", "transparent") or low.startswith("url("):
        return None
    if low in _NAMED_RGB:
        r, g, b = _NAMED_RGB[low]
        return (r, g, b, 1.0)
    if re.fullmatch(r"#[0-9a-f]{3}", low):
        return (int(low[1] * 2, 16), int(low[2] * 2, 16), int(low[3] * 2, 16), 1.0)
    if re.fullmatch(r"#[0-9a-f]{6}", low):
        return (int(low[1:3], 16), int(low[3:5], 16), int(low[5:7], 16), 1.0)
    if re.fullmatch(r"#[0-9a-f]{8}", low):
        return (int(low[1:3], 16), int(low[3:5], 16), int(low[5:7], 16), int(low[7:9], 16) / 255.0)
    m = re.fullmatch(r"rgba?\(\s*([^)]+)\s*\)", low)
    if m:
        parts = [p.strip() for p in m.group(1).split(",")]
        if len(parts) in (3, 4):
            def _chan(tok):
                if tok.endswith("%"):
                    return max(0, min(255, int(round(float(tok[:-1]) * 2.55))))
                return max(0, min(255, int(round(float(tok)))))
            try:
                r, g, b = _chan(parts[0]), _chan(parts[1]), _chan(parts[2])
                a = float(parts[3]) if len(parts) == 4 else 1.0
                return (r, g, b, max(0.0, min(1.0, a)))
            except ValueError:
                return None
    return None


def srgb_luma(rgb):
    return (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255.0


def rgb_hsv(rgb):
    r, g, b = rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0
    mx, mn = max(r, g, b), min(r, g, b)
    diff = mx - mn
    if diff == 0:
        h = 0.0
    elif mx == r:
        h = (60.0 * ((g - b) / diff) + 360.0) % 360.0
    elif mx == g:
        h = (60.0 * ((b - r) / diff) + 120.0) % 360.0
    else:
        h = (60.0 * ((r - g) / diff) + 240.0) % 360.0
    s = 0.0 if mx == 0 else diff / mx
    return (h, s, mx)


def is_high_luma_yellow(rgb):
    if rgb is None or rgb[3] <= 0.1:
        return False
    h, s, _ = rgb_hsv(rgb)
    return srgb_luma(rgb) > 0.70 and 38.0 <= h <= 78.0 and s >= 0.25


def _gradient_luma(root, url_value, custom_properties):
    m = re.search(r"url\(\s*#([^)\s]+)\s*\)", str(url_value or ""))
    if not m:
        return None
    grad_id = m.group(1)
    for node in root.iter():
        tag = node.tag.split("}")[-1]
        if tag in ("linearGradient", "radialGradient") and node.get("id") == grad_id:
            lumas = []
            for stop in node:
                if stop.tag.split("}")[-1] != "stop":
                    continue
                stop_color = stop.get("stop-color") or css_declarations(stop.get("style")).get("stop-color")
                rgba = parse_rgb_color(stop_color, custom_properties)
                if rgba and rgba[3] >= 0.5:
                    lumas.append(srgb_luma(rgba))
            return min(lumas) if lumas else None
    return None


def _effective_bg_luma(point, el_z, bg_rects):
    px, py = point
    for rz, rb, bg_luma in reversed(bg_rects):
        if rz >= el_z:
            continue
        if (rb[0] - 2.0 <= px <= rb[0] + rb[2] + 2.0) and (rb[1] - 2.0 <= py <= rb[1] + rb[3] + 2.0):
            return bg_luma
    return 1.0


def _shape_sample_point(node, parent_map):
    tag = node.tag.split("}")[-1]
    dx, dy, sx, sy = get_accumulated_transform(node, parent_map)
    if tag == "line":
        x1, y1, x2, y2 = line_coords(node, parent_map)
        return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)
    if tag == "rect":
        rx, ry, rw, rh = rect_box(node, parent_map)
        return (rx + rw / 2.0, ry + rh / 2.0)
    if tag in ("circle", "ellipse"):
        return (dx + parse_float(node.get("cx")) * sx, dy + parse_float(node.get("cy")) * sy)
    raw = node.get("points") or node.get("d") or ""
    nums = [float(v) for v in re.findall(r"[-+]?(?:\d*\.)?\d+(?:[eE][-+]?\d+)?", raw)]
    if len(nums) >= 2:
        xs = nums[0::2]
        ys = nums[1::2]
        return (dx + (sum(xs) / len(xs)) * sx, dy + (sum(ys) / len(ys)) * sy)
    return (dx, dy)


def get_accumulated_transform(node, parent_map):
    """A node's absolute translate/scale, using 转换 PPT's own coordinate model.
    v6.0: Includes both ancestor <g> transforms AND the leaf node's own transform.
    """
    chain = [node]
    current = node
    while current in parent_map:
        current = parent_map[current]
        chain.append(current)
    chain.reverse()
    accumulated = (0.0, 0.0, 1.0, 1.0)
    for item in chain:
        accumulated = compose_axis_aligned(
            accumulated, parse_axis_aligned_transform(item.get("transform", "")))
    return accumulated


def build_parent_map(root):
    pm = {}
    for parent in root.iter():
        for child in parent:
            pm[child] = parent
    return pm


def is_in_non_rendering_container(node, parent_map):
    """Return True if node is inside <defs>, <clipPath>, <mask>, <pattern>, or <symbol>."""
    cur = parent_map.get(node)
    while cur is not None:
        tag = cur.tag.split("}")[-1] if "}" in cur.tag else cur.tag
        if tag in ("defs", "clipPath", "mask", "pattern", "symbol"):
            return True
        cur = parent_map.get(cur)
    return False


# ── 同一份 SVG 里内联的 <style> ─────────────────────────────────
# 页面可将 `:root` token 块与 class 规则内联进每一页，元素用 `class` + `var(--…)` 取值。
# 所以「一个 <text> 有没有填色/字体」要连样式表一起看。

XML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
STYLE_ELEMENT_RE = re.compile(r"<style\b[^>]*>(.*?)</style>", re.S | re.I)
CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
CSS_RULE_RE = re.compile(r"([^{}]+)\{([^{}]*)\}")
CSS_DECLARATION_RE = re.compile(r"var\(\s*(--[A-Za-z0-9_-]+)\s*(?:,\s*([^()]*))?\)")
# 只认由 class 组成的选择器：`.a`、`.a.b`、`.a, .b`、`.card .title`。
# 带元素名、伪类、属性选择器或 > + ~ 的一律不算数——宁可让人写显式属性，
# 也不要把「没取到值」误判成「取到了」。
CLASS_COMPOUND_RE = re.compile(r"^(?:\.[A-Za-z_][-\w]*)+$")


def class_list(node):
    return set((node.get("class") or "").split())


def selector_matches(node, parent_map, compounds):
    """后代选择器从右往左匹配：最后一个 compound 必须是元素自己，其余必须是祖先。"""
    current = node
    for index, classes in enumerate(reversed(compounds)):
        if index == 0:
            if not set(classes) <= class_list(current):
                return False
        else:
            while current is not None and not set(classes) <= class_list(current):
                current = parent_map.get(current)
            if current is None:
                return False
        current = parent_map.get(current)
    return True


def parse_stylesheet(content):
    """同一份 SVG 内联 `<style>` 的规则与自定义属性。

    返回 (规则, 自定义属性)：规则是 [(选择器列表, 声明)]；自定义属性是整份样式表里
    见过的 `--x: 值`（任何选择器上写的都算，token 通常写在 `:root` 上）。
    注释先去掉；`<style>` 在 XML 注释里的内容不算。
    """
    rules, custom = [], {}
    for block in STYLE_ELEMENT_RE.findall(XML_COMMENT_RE.sub("", content)):
        for match in CSS_RULE_RE.finditer(CSS_COMMENT_RE.sub("", block)):
            declarations = css_declarations(match.group(2))
            if not declarations:
                continue
            for name, value in declarations.items():
                if name.startswith("--"):
                    custom[name] = value
            selectors = []
            for part in match.group(1).split(","):
                compounds = part.split()
                if compounds and all(CLASS_COMPOUND_RE.match(item) for item in compounds):
                    selectors.append([item[1:].split(".") for item in compounds])
            if selectors:
                rules.append((selectors, declarations))
    return rules, custom


def element_custom_properties(root):
    """元素 `style=""` 上写的自定义属性（顶层也可以这样声明 token）。"""
    custom = {}
    for node in root.iter():
        for name, value in css_declarations(node.get("style")).items():
            if name.startswith("--"):
                custom[name] = value
    return custom


def stylesheet_value(node, parent_map, rules, prop):
    """class 命中的规则里这个属性的值；后面的规则覆盖前面的（同一份 <style> 的顺序）。"""
    found = None
    for selectors, declarations in rules:
        if prop not in declarations:
            continue
        if any(selector_matches(node, parent_map, compounds) for compounds in selectors):
            found = declarations[prop]
    return found


def text_style_value(node, parent_map, rules, prop):
    """一个文字属性最终取到的值：元素属性 > 元素 style > class 命中的样式表规则 > 祖先 <g> 继承。"""
    if node.get(prop) is not None:
        return node.get(prop)
    inline = css_declarations(node.get("style"))
    if prop in inline:
        return inline[prop]
    val = stylesheet_value(node, parent_map, rules, prop)
    if val is not None:
        return val
    cur = parent_map.get(node)
    while cur is not None:
        if cur.get(prop) is not None:
            return cur.get(prop)
        c_inline = css_declarations(cur.get("style"))
        if prop in c_inline:
            return c_inline[prop]
        cur = parent_map.get(cur)
    return None


def text_style_source(node, parent_map, rules, prop):
    if node.get(prop) is not None:
        return f"元素属性 {prop}=\"{node.get(prop)}\""
    inline = css_declarations(node.get("style"))
    if prop in inline:
        return f'元素 style 上的 {prop}: {inline[prop]}'
    value = stylesheet_value(node, parent_map, rules, prop)
    if value is not None:
        return "class 命中的 <style> 规则"
    cur = parent_map.get(node)
    while cur is not None:
        if cur.get(prop) is not None or prop in css_declarations(cur.get("style")):
            return "祖先 <g> 继承属性"
        cur = parent_map.get(cur)
    return "四处都没有"


def undefined_css_vars(value, custom_properties):
    """值里引用了、但同一份 SVG 没定义的 token。返回 [(token, 回退值或 None)]。"""
    if not value or "var(" not in str(value):
        return []
    return [(token, fallback) for token, fallback in CSS_DECLARATION_RE.findall(str(value))
            if token not in custom_properties]


def _is_pingfang_or_cjk_font(font_family):
    fam = str(font_family or "").lower()
    return any(kw in fam for kw in (
        "pingfang", "苹方", "hiragino", "yahei", "microsoft", "noto sans sc", "noto sans cjk", "source han"
    ))


_NARROW_UNICODE_SYMBOLS = frozenset("•·×÷±°§†‡")


def estimate_text_width(content, font_size, font_family=None):
    cjk_font = _is_pingfang_or_cjk_font(font_family)
    w = 0.0
    for ch in content:
        if ord(ch) < 128 or ch in _NARROW_UNICODE_SYMBOLS:
            w += font_size * 0.56
        else:
            is_cjk = ("\u4e00" <= ch <= "\u9fff") or ("\u3000" <= ch <= "\u303f") or ("\uff00" <= ch <= "\uffef")
            w += font_size * 0.92 * (1.10 if (cjk_font or is_cjk) else 1.0)
    return w


def estimate_text_box(node, parent_map, rules=None, custom_properties=None):
    """Estimated ink box. Honors text-anchor, <tspan dy> multi-line height/width,
    <tspan font-size>, font-family (PingFang SC +10% calibration), and letter-spacing."""
    dx, dy, sx, sy = get_accumulated_transform(node, parent_map)
    scale_f = min(sx, sy)
    x = dx + parse_float(node.get("x")) * sx
    y = dy + parse_float(node.get("y")) * sy
    cprops = custom_properties or {}

    raw_fs = text_style_value(node, parent_map, rules or [], "font-size")
    base_fs = parse_float(raw_fs, 24.0) * scale_f
    base_ls = parse_float(text_style_value(node, parent_map, rules or [], "letter-spacing"), 0.0) * scale_f
    raw_fam = text_style_value(node, parent_map, rules or [], "font-family")
    base_fam = resolve_var_string(str(raw_fam or ""), cprops)

    # Split into logical lines when child <tspan> has non-zero dy
    lines = [{"dy": 0.0, "w": 0.0, "max_fs": base_fs}]
    if node.text and node.text.strip():
        txt = TEXT_RE.sub(" ", node.text.strip())
        lines[-1]["w"] += estimate_text_width(txt, base_fs, base_fam) + max(0.0, base_ls) * len(txt)

    for child in node:
        ctag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
        if ctag == "tspan":
            cfs = parse_float(child.get("font-size"), base_fs / scale_f if scale_f else 24.0) * scale_f
            cls_val = parse_float(child.get("letter-spacing"), base_ls / scale_f if scale_f else 0.0) * scale_f
            cfam = resolve_var_string(str(child.get("font-family") or base_fam or ""), cprops)
            cdy_str = child.get("dy")
            cdy = 0.0
            if cdy_str:
                if str(cdy_str).strip().lower().endswith("em"):
                    cdy = parse_float(cdy_str, 0.0) * cfs
                else:
                    cdy = parse_float(cdy_str, 0.0) * sy
            if abs(cdy) > 1e-3:
                if lines[-1]["w"] > 0:
                    lines.append({"dy": cdy, "w": 0.0, "max_fs": cfs})
                else:
                    y += cdy
            if child.text and child.text.strip():
                ctxt = TEXT_RE.sub(" ", child.text.strip())
                lines[-1]["w"] += estimate_text_width(ctxt, cfs, cfam) + max(0.0, cls_val) * len(ctxt)
                lines[-1]["max_fs"] = max(lines[-1]["max_fs"], cfs)
        if child.tail and child.tail.strip():
            ttxt = TEXT_RE.sub(" ", child.tail.strip())
            lines[-1]["w"] += estimate_text_width(ttxt, base_fs, base_fam) + max(0.0, base_ls) * len(ttxt)

    non_empty_lines = [ln for ln in lines if ln["w"] > 0]
    if not non_empty_lines:
        return (x, y - base_fs, 0.0, base_fs * 1.18)

    w = max(ln["w"] for ln in non_empty_lines)
    total_dy = sum(max(0.0, ln["dy"]) for ln in non_empty_lines[1:])
    first_fs = non_empty_lines[0]["max_fs"]
    if total_dy > 0:
        h = first_fs * 1.55 + total_dy
    else:
        h = first_fs * 1.18

    anchor = (text_style_value(node, parent_map, rules or [], "text-anchor") or "start").strip()
    if anchor == "middle":
        x -= w / 2.0
    elif anchor == "end":
        x -= w
    return (x, y - first_fs, w, h)


def rect_box(node, parent_map):
    dx, dy, sx, sy = get_accumulated_transform(node, parent_map)
    return (
        dx + parse_float(node.get("x")) * sx,
        dy + parse_float(node.get("y")) * sy,
        parse_float(node.get("width")) * sx,
        parse_float(node.get("height")) * sy,
    )


def image_box(node, parent_map):
    dx, dy, sx, sy = get_accumulated_transform(node, parent_map)
    return (
        dx + parse_float(node.get("x")) * sx,
        dy + parse_float(node.get("y")) * sy,
        parse_float(node.get("width")) * sx,
        parse_float(node.get("height")) * sy,
    )


def line_coords(node, parent_map):
    dx, dy, sx, sy = get_accumulated_transform(node, parent_map)
    return (
        dx + parse_float(node.get("x1")) * sx,
        dy + parse_float(node.get("y1")) * sy,
        dx + parse_float(node.get("x2")) * sx,
        dy + parse_float(node.get("y2")) * sy,
    )


def outside_canvas(box, tolerance=5.0, frame=None):
    """同一套画布容差，rect／image／text 共用一份，免得三条检查各说一套话。"""
    x, y, w, h = box
    frame = frame or Canvas()
    return (x + w > frame.width + tolerance or y + h > frame.height + tolerance
            or x < -tolerance or y < -tolerance)


def intersects(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and ax + aw > bx and by < ay + ah and by + bh > ay


def outside_safe_margin(box, margin=MARGIN, frame=None):
    x, y, w, h = box
    frame = frame or Canvas()
    return x < margin or y < margin or x + w > frame.width - margin or y + h > frame.height - margin


def box_to_dict(box):
    return {"x": round(box[0], 1), "y": round(box[1], 1), "w": round(box[2], 1), "h": round(box[3], 1)}


def text_content(node):
    return TEXT_RE.sub(" ", "".join(node.itertext())).strip()


def is_full_canvas_rect(box, frame=None):
    x, y, w, h = box
    frame = frame or Canvas()
    return x <= 5 and y <= 5 and w >= frame.width * 0.95 and h >= frame.height * 0.95


def issue(severity, code, message, target=None, detail=None, hint=None):
    i = {"severity": severity, "code": code, "message": message}
    if target:
        i["target"] = target
    if detail:
        i["detail"] = detail
    if hint:
        i["hint"] = hint
    return i


# ── Per-file validation ──────────────────────────────────────────

def validate_file(path, page_mode=DEFAULT_MODE, margin=MARGIN, quick_mode=False, frame=None):
    frame = frame or project_frame(project_root_of(path))
    content = Path(path).read_text(encoding="utf-8-sig")
    uncommented = XML_COMMENT_RE.sub("", content)
    root = ET.fromstring(content)
    parent_map = build_parent_map(root)

    errors, warnings, infos = [], [], []
    E = lambda code, msg, **kw: errors.append(issue("error", code, msg, **kw))
    W = lambda code, msg, **kw: warnings.append(issue("warning", code, msg, **kw))
    I = lambda code, msg, **kw: infos.append(issue("info", code, msg, **kw))

    # Project canvas is a selected input, not a validator-owned constant.
    if root.get("width") != str(frame.width) or root.get("height") != str(frame.height):
        E("INVALID_CANVAS_SIZE", f'SVG root must use width="{frame.width}" and height="{frame.height}"', target="svg_root")
    if root.get("viewBox") != frame.viewbox:
        E("INVALID_VIEWBOX", f'SVG root must use viewBox="{frame.viewbox}"', target="svg_root")

    # ── SVG → PPT compatibility ──
    seen_els = {n.tag.split("}")[-1].lower() for n in root.iter()}
    for el_name in PROHIBITED_ELEMENTS:
        if el_name.lower() in seen_els or f"<{el_name}".lower() in uncommented.lower():
            E(f"PROHIBITED_{el_name.upper()}", f"SVG uses <{el_name}> — unsupported in PPT conversion",
              target="svg_structure")
    seen_attrs = {k.split("}")[-1].lower() for n in root.iter() for k in n.attrib}
    for attr in PROHIBITED_ATTRIBUTES:
        if attr.lower() in seen_attrs:
            E(f"PROHIBITED_{attr.replace('-', '_').upper()}",
              f"SVG uses {attr} — unsupported in PPT conversion", target="svg_structure")
    all_transforms = " ".join((n.get("transform") or "") for n in root.iter()).lower()
    for tf in PROHIBITED_TRANSFORMS:
        if tf.lower() in all_transforms:
            E("PROHIBITED_TRANSFORM", f"SVG uses transform with {tf} — unsupported in PPT conversion",
              target="svg_structure")
            break

    # ── Images must be real local project files, never stretched ──
    image_nodes = [
        n for n in (list(root.findall(".//{http://www.w3.org/2000/svg}image")) or list(root.findall(".//image")))
        if not is_in_non_rendering_container(n, parent_map)
    ]
    for idx, node in enumerate(image_nodes, 1):
        href = (node.get("href") or node.get("{http://www.w3.org/1999/xlink}href") or "").strip()
        if not href or href.startswith(("data:", "http://", "https://", "#")):
            continue
        if Path(href).is_absolute():
            E("ABSOLUTE_IMAGE_PATH", f"Image href must be portable and relative: {href}", target=f"image_{idx}")
        elif not (Path(path).parent / href).resolve().is_file():
            E("MISSING_IMAGE_FILE", f"Image href does not resolve from the SVG: {href}", target=f"image_{idx}")
        preserve = (node.get("preserveAspectRatio") or "xMidYMid meet").strip()
        if preserve == "none" or not re.search(r"\b(meet|slice)\b", preserve):
            E("IMAGE_ASPECT_DISTORTION",
              "Image must use preserveAspectRatio with meet or slice; 'none' stretches the bitmap",
              target=f"image_{idx}")

    # Shared fit measurements are advisory; crop intent belongs to page design.
    for image in image_frames(path):
        for diagnostic in image['issues']:
            W(diagnostic['code'], diagnostic['message'], target=image['element_id'])

    # ── Text: fill / family / weight / CSS vars (supports <style> + :root var(--...)) ──
    text_nodes = [
        n for n in (list(root.findall(".//{http://www.w3.org/2000/svg}text")) or list(root.findall(".//text")))
        if not is_in_non_rendering_container(n, parent_map)
    ]
    font_families, font_sizes = [], []
    stylesheet_rules, custom_properties = parse_stylesheet(content)
    custom_properties = {**element_custom_properties(root), **custom_properties}

    for idx, node in enumerate(text_nodes, 1):
        tid = f"text_{idx}"
        full_txt = "".join(node.itertext())
        snippet = full_txt.strip()[:40]
        fill_value = text_style_value(node, parent_map, stylesheet_rules, "fill")
        family_value = text_style_value(node, parent_map, stylesheet_rules, "font-family")
        weight_value = (text_style_value(node, parent_map, stylesheet_rules, "font-weight") or "").strip()

        if fill_value is None:
            E("MISSING_FILL",
              f"<text> 没有取到填色：元素上没有 fill、style 里没有、class 命中的 <style> 规则里也没有: "
              f"'{snippet}…'", target=tid)
        if family_value is None:
            W("MISSING_FONT_FAMILY",
              f"<text> 没有取到字体：元素上没有 font-family、style 里没有、class 命中的 <style> 规则里也没有: "
              f"'{snippet}…'", target=tid)
        else:
            font_families.append(str(family_value).strip())
        if weight_value and weight_value not in VALID_FONT_WEIGHTS:
            E("INVALID_FONT_WEIGHT", f"font-weight '{weight_value}' is not a valid value", target=tid)

        for prop, value in (("fill", fill_value), ("font-family", family_value),
                            ("font-weight", weight_value)):
            for token, fallback in undefined_css_vars(value, custom_properties):
                source = text_style_source(node, parent_map, stylesheet_rules, prop)
                if fallback:
                    detail = (f"取值方式：{source}；这一处用了没定义的 token {token}"
                              f"（回退值 {fallback.strip()} 让它看起来正常）"
                              f"——但换模板或风格文档时这一处不会跟着变，token 改了它也不动。")
                else:
                    detail = f"取值方式：{source}；这一处没有回退值，实际取不到颜色。"
                E("UNDEFINED_CSS_VAR",
                  f"这一页用了没定义的 token：<text> 的 {prop} 取 var({token})，"
                  f"但同一份 SVG 里没有定义 {token}: '{snippet}…'",
                  target=tid, detail=detail,
                  hint=f"在页内 <style> 的 :root 里定义 {token}（值从所选模板或风格文档取），或改用一个已定义的 token。")

        # ── Guard 2: EMOJI_IN_SLIDE_TEXT ──
        found_emojis = sorted(set(EMOJI_RE.findall(full_txt)))
        if found_emojis:
            E("EMOJI_IN_SLIDE_TEXT",
              f"<text> contains system bitmap emoji ({''.join(found_emojis)}): '{snippet}…' — "
              "use native SVG geometric icons or monospace index numbers (01, 02) instead",
              target=tid,
              hint="严禁用 🛡️💧🎯⚠️ 等系统 Emoji 当图标；请改用原生 SVG 几何路径或等宽数字编号。")

        _, _, sx, sy = get_accumulated_transform(node, parent_map)
        raw_fs = text_style_value(node, parent_map, stylesheet_rules, "font-size")
        fs = parse_float(raw_fs, 0) * min(sx, sy)
        if fs > 0:
            font_sizes.append(fs)

    # ── Readability floor, per declared reading mode ──
    floor = MODE_FLOOR.get(page_mode, MODE_FLOOR[DEFAULT_MODE])
    for idx, node in enumerate(text_nodes, 1):
        _, _, sx, sy = get_accumulated_transform(node, parent_map)
        raw_fs = text_style_value(node, parent_map, stylesheet_rules, "font-size")
        fs = parse_float(raw_fs, 0) * min(sx, sy)
        if 0 < fs < floor:
            snippet = "".join(node.itertext()).strip()[:30]
            E("TEXT_BELOW_READABILITY_FLOOR",
              f"font-size {fs:.0f}px is below the {page_mode} floor of {floor:.0f}px "
              f"(≈{floor * 0.5:.0f}pt): '{snippet}…'",
              target=f"text_{idx}",
              hint="Raise the size, or declare this page as a 读 page if it is meant to be read up close.")

    visible_rect_nodes = [
        n for n in (root.findall(".//{http://www.w3.org/2000/svg}rect") or root.findall(".//rect"))
        if not is_in_non_rendering_container(n, parent_map)
    ]
    visible_line_nodes = [
        n for n in (root.findall(".//{http://www.w3.org/2000/svg}line") or root.findall(".//line"))
        if not is_in_non_rendering_container(n, parent_map)
    ]

    # ── Text overlapping text & slide geometry guards ──
    if not quick_mode:
        text_boxes = []
        for idx, node in enumerate(text_nodes, 1):
            tbox = estimate_text_box(node, parent_map, stylesheet_rules, custom_properties)
            if tbox[2] > 0:
                text_boxes.append((f"text_{idx}", node, tbox, "".join(node.itertext()).strip()[:30]))
        def _is_decorative_watermark(t_node):
            _, _, sx, sy = get_accumulated_transform(t_node, parent_map)
            raw_fs = text_style_value(t_node, parent_map, stylesheet_rules, "font-size") or "20"
            for tok, fb in CSS_DECLARATION_RE.findall(str(raw_fs)):
                raw_fs = custom_properties.get(tok, fb or raw_fs)
            t_fs = parse_float(raw_fs, 20.0) * min(sx, sy)
            if t_fs < 88.0:
                return False
            t_op = parse_float(text_style_value(t_node, parent_map, stylesheet_rules, "opacity"), 1.0)
            if t_op <= 0.75:
                return True
            raw_fill = str(text_style_value(t_node, parent_map, stylesheet_rules, "fill") or "").strip()
            for tok, fb in CSS_DECLARATION_RE.findall(raw_fill):
                raw_fill = custom_properties.get(tok, fb or raw_fill)
            t_fill = raw_fill.strip().upper()
            if re.fullmatch(r"#[0-9A-F]{6}", t_fill):
                r, g, b = int(t_fill[1:3], 16), int(t_fill[3:5], 16), int(t_fill[5:7], 16)
                if min(r, g, b) >= 216:
                    return True
            return False

        for i in range(len(text_boxes)):
            for j in range(i + 1, len(text_boxes)):
                tid_a, node_a, box_a, txt_a = text_boxes[i]
                tid_b, node_b, box_b, txt_b = text_boxes[j]
                if _is_decorative_watermark(node_a) or _is_decorative_watermark(node_b):
                    continue
                if not intersects(box_a, box_b):
                    continue
                overlap_x = min(box_a[0] + box_a[2], box_b[0] + box_b[2]) - max(box_a[0], box_b[0])
                overlap_y = min(box_a[1] + box_a[3], box_b[1] + box_b[3]) - max(box_a[1], box_b[1])
                if overlap_x > 5 and overlap_y > 5:
                    W("TEXT_OVERLAP",
                      f"Text elements overlap: '{txt_a}…' and '{txt_b}…'",
                      target=tid_a,
                      detail=f"overlaps {tid_b} ({overlap_x:.0f}x{overlap_y:.0f}px)",
                      hint="Estimated boxes are approximate — confirm on the rendered PNG before rewriting the page.")

        # ── Safe margin: advisory only (full-bleed art direction is legitimate) ──
        for tid_a, _, tbox, _ in text_boxes:
            if tbox[2] > 0 and outside_safe_margin(tbox, margin, frame):
                I("OUTSIDE_SAFE_MARGIN",
                  f"Text sits outside the {margin:.0f}px safe margin — verify on the PNG",
                  target=tid_a, detail=box_to_dict(tbox))

        # ── Guard 1: LINE_CROSSES_TEXT ──
        # Build DOM z-order index so lines masked behind opaque pill/card <rect>s are not false positives
        dom_order = {n: idx for idx, n in enumerate(root.iter())}
        opaque_rects = []
        for r_node in visible_rect_nodes:
            fill_v = (text_style_value(r_node, parent_map, stylesheet_rules, "fill") or "").strip().lower()
            if not fill_v or fill_v in ("none", "transparent"):
                continue
            op_v = parse_float(text_style_value(r_node, parent_map, stylesheet_rules, "opacity"), 1.0)
            fop_v = parse_float(text_style_value(r_node, parent_map, stylesheet_rules, "fill-opacity"), 1.0)
            if op_v * fop_v < 0.75:
                continue
            rbox = rect_box(r_node, parent_map)
            if not is_full_canvas_rect(rbox, frame) and rbox[2] >= 20.0 and rbox[3] >= 16.0:
                opaque_rects.append((dom_order.get(r_node, 0), rbox))

        # Collect horizontal and vertical divider/underline segments from <line> and thin <rect>
        divider_segments = []
        for l_idx, l_node in enumerate(visible_line_nodes, 1):
            stroke_v = text_style_value(l_node, parent_map, stylesheet_rules, "stroke")
            if stroke_v == "none":
                continue
            _, _, l_sx, l_sy = get_accumulated_transform(l_node, parent_map)
            sw = parse_float(text_style_value(l_node, parent_map, stylesheet_rules, "stroke-width"), 1.0) * min(l_sx, l_sy)
            dashed = bool((text_style_value(l_node, parent_map, stylesheet_rules, "stroke-dasharray") or "").strip())
            x1, y1, x2, y2 = line_coords(l_node, parent_map)
            l_z = dom_order.get(l_node, 0)
            if abs(y1 - y2) <= 2.0 and abs(x2 - x1) >= 16.0 and sw <= 8.0:
                divider_segments.append(("horizontal", f"line_{l_idx}", min(x1, x2), max(x1, x2), (y1 + y2) / 2.0, max(0.5, sw / 2.0), l_z, dashed))
            elif abs(x1 - x2) <= 2.0 and abs(y2 - y1) >= 40.0 and sw <= 8.0:
                divider_segments.append(("vertical", f"line_{l_idx}", min(y1, y2), max(y1, y2), (x1 + x2) / 2.0, max(0.5, sw / 2.0), l_z, dashed))

        for r_idx, r_node in enumerate(visible_rect_nodes, 1):
            fill_v = text_style_value(r_node, parent_map, stylesheet_rules, "fill")
            if fill_v == "none":
                continue
            rx, ry, rw, rh = rect_box(r_node, parent_map)
            r_z = dom_order.get(r_node, 0)
            if 0.5 <= rh <= 6.0 and rw >= 16.0:
                divider_segments.append(("horizontal", f"rect_{r_idx}", rx, rx + rw, ry + rh / 2.0, rh / 2.0, r_z, False))
            elif 0.5 <= rw <= 4.0 and rh >= 40.0:
                divider_segments.append(("vertical", f"rect_{r_idx}", ry, ry + rh, rx + rw / 2.0, rw / 2.0, r_z, False))

        for tid_a, t_node, tbox, txt_a in text_boxes:
            tx, ty, tw, th = tbox
            t_z = dom_order.get(t_node, 0)
            _, _, sx, sy = get_accumulated_transform(t_node, parent_map)
            t_fs = parse_float(text_style_value(t_node, parent_map, stylesheet_rules, "font-size"), 20.0) * min(sx, sy)
            t_op = parse_float(text_style_value(t_node, parent_map, stylesheet_rules, "opacity"), 1.0)
            t_fill = (text_style_value(t_node, parent_map, stylesheet_rules, "fill") or "").strip().upper()
            # Skip giant decorative background watermark numbers (e.g. 140px #F0F0F0 or opacity <= 0.25)
            if t_fs >= 80.0 or t_op <= 0.25 or (t_fs >= 56.0 and t_fill in ("#F0F0F0", "#EEEEEE", "#F5F5F5", "#EAECEF")):
                continue

            for kind, seg_id, s_min, s_max, s_pos, half_t, seg_z, is_dashed in divider_segments:
                # If the line was drawn BEFORE an opaque pill/card rect that sits behind this text, the line is occluded
                if seg_z < t_z and any(
                    seg_z < rz < t_z
                    and rb[0] - 4.0 <= tx + tw / 2.0 <= rb[0] + rb[2] + 4.0
                    and rb[1] - 4.0 <= ty + th / 2.0 <= rb[1] + rb[3] + 4.0
                    and rb[2] < 600.0 and rb[3] < 120.0
                    for rz, rb in opaque_rects
                ):
                    continue
                if kind == "horizontal":
                    overlap_w = min(s_max, tx + tw) - max(s_min, tx)
                    bottom_hug = max(4.0, t_fs * 0.22)
                    s_top, s_bot = s_pos - half_t, s_pos + half_t
                    # Wide dashed background chart gridlines sitting below baseline are not hand-drawn underlines
                    if is_dashed and seg_z < t_z and (s_max - s_min) >= 500.0 and s_top >= (ty + t_fs):
                        continue
                    if overlap_w > 6.0 and s_bot >= (ty + 2.0) and s_top <= (ty + th + bottom_hug):
                        is_underline_zone = s_top >= (ty + th * 0.70)
                        E("LINE_CROSSES_TEXT",
                          (f"Hand-drawn underline/line ({seg_id} at y={s_pos:.0f}) hugs or cuts the bottom/baseline zone of <text> "
                           if is_underline_zone else
                           f"Horizontal divider ({seg_id} at y={s_pos:.0f}) cuts across <text> ")
                          + f"(y={ty:.0f}..{ty + th:.0f}): '{txt_a}…'",
                          target=tid_a,
                          detail={"divider": seg_id, "line_y": round(s_pos, 1), "text_box": box_to_dict(tbox)},
                          hint=("严禁用独立 <line> 或细 <rect> 手绘强调下划线（易切字/漏字）；请改用字重、底色标牌或 <tspan> 高亮。"
                                if is_underline_zone else
                                "调整分割线 y 坐标或上移/精简文本，严禁分割线切过文字包围盒。"))
                        break
                else:
                    overlap_h = min(s_max, ty + th) - max(s_min, ty)
                    if overlap_h > 6.0 and (tx + 4.0) <= s_pos <= (tx + tw - 4.0):
                        E("LINE_CROSSES_TEXT",
                          f"Vertical divider ({seg_id} at x={s_pos:.0f}) cuts across <text> "
                          f"(x={tx:.0f}..{tx + tw:.0f}): '{txt_a}…'",
                          target=tid_a,
                          detail={"divider": seg_id, "line_x": round(s_pos, 1), "text_box": box_to_dict(tbox)},
                          hint="调整竖向分割线 x 坐标或缩短文本，避免竖线从字中间劈开。")
                        break

        # ── Guard 3: TEXT_OVERFLOWS_CONTAINER ──
        container_rects = []
        for r_idx, r_node in enumerate(visible_rect_nodes, 1):
            rbox = rect_box(r_node, parent_map)
            rx, ry, rw, rh = rbox
            if is_full_canvas_rect(rbox, frame):
                continue
            if 36.0 <= rw <= 1760.0 and 22.0 <= rh <= 860.0:
                container_rects.append((f"rect_{r_idx}", rbox))

        for tid_a, t_node, tbox, txt_a in text_boxes:
            tx, ty, tw, th = tbox
            dx, dy, sx, sy = get_accumulated_transform(t_node, parent_map)
            anchor_x = dx + parse_float(t_node.get("x")) * sx
            anchor_y = dy + parse_float(t_node.get("y")) * sy
            enclosing = [
                (rid, rb) for rid, rb in container_rects
                if (rb[0] <= anchor_x <= rb[0] + rb[2]) and (rb[1] <= anchor_y <= rb[1] + rb[3])
            ]
            if not enclosing:
                continue
            smallest_id, smallest_box = min(enclosing, key=lambda item: item[1][2] * item[1][3])
            rx, ry, rw, rh = smallest_box
            # For small pill badges (rh <= 56), require at least 2px horizontal fit; for cards, allow 4px tolerance
            limit_w = rw if rh <= 56.0 else rw + 4.0
            if tw > limit_w:
                W("TEXT_OVERFLOWS_CONTAINER",
                  f"<text> estimated width ({tw:.0f}px) exceeds enclosing container {smallest_id} "
                  f"width ({rw:.0f}px): '{txt_a}…'",
                  target=tid_a,
                  detail={"container": smallest_id, "container_box": box_to_dict(smallest_box),
                          "text_box": box_to_dict(tbox)},
                  hint="加宽胶囊/卡片容器（建议 width >= 字数×字号 + 32px）、缩短文案或用 <tspan dy> 换行，防止导出 PPTX 后折行溢出。")

        # ── Guard 4: LOW_CONTRAST_YELLOW_ON_LIGHT ──
        bg_rects = []
        for r_node in visible_rect_nodes:
            rbox = rect_box(r_node, parent_map)
            if rbox[2] < 12.0 or rbox[3] < 12.0:
                continue
            op_v = parse_float(text_style_value(r_node, parent_map, stylesheet_rules, "opacity"), 1.0)
            fop_v = parse_float(text_style_value(r_node, parent_map, stylesheet_rules, "fill-opacity"), 1.0)
            if op_v * fop_v < 0.5:
                continue
            raw_fill = text_style_value(r_node, parent_map, stylesheet_rules, "fill")
            rgba = parse_rgb_color(raw_fill, custom_properties)
            if rgba is not None:
                if rgba[3] * op_v * fop_v >= 0.5:
                    bg_rects.append((dom_order.get(r_node, 0), rbox, srgb_luma(rgba)))
            elif raw_fill and "url(" in str(raw_fill).lower():
                gluma = _gradient_luma(root, raw_fill, custom_properties)
                if gluma is not None:
                    bg_rects.append((dom_order.get(r_node, 0), rbox, gluma))

        for tid_a, t_node, tbox, txt_a in text_boxes:
            t_op = parse_float(text_style_value(t_node, parent_map, stylesheet_rules, "opacity"), 1.0)
            if t_op <= 0.1:
                continue
            t_z = dom_order.get(t_node, 0)
            bg_luma = _effective_bg_luma((tbox[0] + tbox[2] / 2.0, tbox[1] + tbox[3] / 2.0), t_z, bg_rects)
            if bg_luma <= 0.78:
                continue
            fills = [text_style_value(t_node, parent_map, stylesheet_rules, "fill")]
            for child in t_node:
                if child.tag.split("}")[-1] == "tspan":
                    c_fill = text_style_value(child, parent_map, stylesheet_rules, "fill")
                    if c_fill:
                        fills.append(c_fill)
            for raw_f in fills:
                rgba = parse_rgb_color(raw_f, custom_properties)
                if is_high_luma_yellow(rgba):
                    W("LOW_CONTRAST_YELLOW_ON_LIGHT",
                      f"Low-contrast high-luminance yellow text on bright background "
                      f"(bg luma {bg_luma:.2f}, fg luma {srgb_luma(rgba):.2f}): '{txt_a}…'",
                      target=tid_a,
                      detail={"fg_color": resolve_var_string(str(raw_f), custom_properties),
                              "fg_luma": round(srgb_luma(rgba), 3), "bg_luma": round(bg_luma, 3)},
                      hint="亮底上禁用高亮度淡黄文字；请改用深色文字（如 #111111），或为荧光强调元素垫深色底牌矩形。")
                    break

        for r_idx, r_node in enumerate(visible_rect_nodes, 1):
            rx, ry, rw, rh = rect_box(r_node, parent_map)
            r_z = dom_order.get(r_node, 0)
            is_thin_rect = (0.5 <= rh <= 6.0 and rw >= 12.0) or (0.5 <= rw <= 6.0 and rh >= 12.0)
            if is_thin_rect:
                raw_fill = text_style_value(r_node, parent_map, stylesheet_rules, "fill")
                rgba = parse_rgb_color(raw_fill, custom_properties)
                bg_luma = _effective_bg_luma((rx + rw / 2.0, ry + rh / 2.0), r_z, bg_rects)
                if bg_luma > 0.78 and is_high_luma_yellow(rgba):
                    W("LOW_CONTRAST_YELLOW_ON_LIGHT",
                      f"Low-contrast high-luminance yellow thin rect (rect_{r_idx}) on bright background "
                      f"(bg luma {bg_luma:.2f}, fg luma {srgb_luma(rgba):.2f})",
                      target=f"rect_{r_idx}",
                      detail={"fg_color": resolve_var_string(str(raw_fill), custom_properties),
                              "fg_luma": round(srgb_luma(rgba), 3), "bg_luma": round(bg_luma, 3)},
                      hint="亮底上禁用淡黄细线条/色条；请改用深色线条或高对比度强调色。")
                    continue
            raw_stroke = text_style_value(r_node, parent_map, stylesheet_rules, "stroke")
            sw = parse_float(text_style_value(r_node, parent_map, stylesheet_rules, "stroke-width"), 1.0)
            s_rgba = parse_rgb_color(raw_stroke, custom_properties)
            if sw <= 6.0 and is_high_luma_yellow(s_rgba):
                bg_luma = _effective_bg_luma((rx + rw / 2.0, ry + rh / 2.0), r_z, bg_rects)
                if bg_luma > 0.78:
                    W("LOW_CONTRAST_YELLOW_ON_LIGHT",
                      f"Low-contrast yellow thin border on rect_{r_idx} over bright background",
                      target=f"rect_{r_idx}",
                      hint="亮底上禁用淡黄细描边；请改用深色描边或加深底板对比度。")

        stroke_counters = {}
        for node in root.iter():
            tag = node.tag.split("}")[-1]
            if tag not in ("line", "path", "polyline", "polygon", "circle", "ellipse"):
                continue
            if is_in_non_rendering_container(node, parent_map):
                continue
            stroke_counters[tag] = stroke_counters.get(tag, 0) + 1
            el_target = f"{tag}_{stroke_counters[tag]}"
            raw_stroke = text_style_value(node, parent_map, stylesheet_rules, "stroke")
            s_rgba = parse_rgb_color(raw_stroke, custom_properties)
            if not is_high_luma_yellow(s_rgba):
                continue
            _, _, sx, sy = get_accumulated_transform(node, parent_map)
            sw = parse_float(text_style_value(node, parent_map, stylesheet_rules, "stroke-width"), 1.0) * min(sx, sy)
            if sw > 6.0:
                continue
            pt = _shape_sample_point(node, parent_map)
            bg_luma = _effective_bg_luma(pt, dom_order.get(node, 0), bg_rects)
            if bg_luma > 0.78:
                W("LOW_CONTRAST_YELLOW_ON_LIGHT",
                  f"Low-contrast high-luminance yellow thin stroke ({el_target}) on bright background "
                  f"(bg luma {bg_luma:.2f}, fg luma {srgb_luma(s_rgba):.2f})",
                  target=el_target,
                  detail={"fg_color": resolve_var_string(str(raw_stroke), custom_properties),
                          "fg_luma": round(srgb_luma(s_rgba), 3), "bg_luma": round(bg_luma, 3)},
                  hint="亮底上禁用淡黄细线条；请改用深色描边或高对比强调色。")

    # ── Nothing may leave the canvas: rect, image, and text alike ──
    for rect_node in visible_rect_nodes:
        rbox = rect_box(rect_node, parent_map)
        if rbox[2] > 0 and rbox[3] > 0 and outside_canvas(rbox, frame=frame):
            x, y, w, h = rbox
            E("ELEMENT_OUTSIDE_CANVAS",
              f"<rect> at ({x:.0f},{y:.0f}) {w:.0f}x{h:.0f} extends beyond canvas "
              f"{frame.width}x{frame.height}",
              target="svg_structure", detail=box_to_dict(rbox))
    for img_node in image_nodes:
        ibox = image_box(img_node, parent_map)
        if ibox[2] > 0 and ibox[3] > 0 and outside_canvas(ibox, frame=frame):
            x, y, w, h = ibox
            E("IMAGE_OUTSIDE_CANVAS",
              f"<image> at ({x:.0f},{y:.0f}) {w:.0f}x{h:.0f} extends beyond canvas",
              target="svg_structure", detail=box_to_dict(ibox))
    for idx, node in enumerate(text_nodes, 1):
        tbox = estimate_text_box(node, parent_map, stylesheet_rules, custom_properties)
        if tbox[2] > 0 and outside_canvas(tbox, frame=frame):
            x, y, w, h = tbox
            snippet = "".join(node.itertext()).strip()[:30]
            E("TEXT_OUTSIDE_CANVAS",
              f"<text> at ({x:.0f},{y:.0f}) {w:.0f}x{h:.0f} extends beyond canvas "
              f"{frame.width}x{frame.height}: '{snippet}…'",
              target=f"text_{idx}", detail=box_to_dict(tbox),
              hint="重排、断行或换表达，不要靠缩字塞回去；框是估算的，先在渲染 PNG 上确认这一处。")

    # ── Empty slide ──
    # 「空」= 既没有字、也没有图。**矢量线稿也是图**（2026-10-16：纯线稿页被误报成空页，
    # 整页只有一笔滤杯线稿、按设计就是不放字）。只有「一张铺满画布的背景矩形」才算没有图。
    def _is_backdrop(node):
        if node.tag.split('}')[-1] != 'rect':
            return False
        try:
            width = float(node.get('width', 0))
            height = float(node.get('height', 0))
        except (TypeError, ValueError):
            return False
        return width >= frame.width * 0.99 and height >= frame.height * 0.99

    drawable_nodes = [node for node in root.iter()
                      if node.tag.split('}')[-1] in ('path', 'circle', 'ellipse', 'polygon',
                                                     'polyline', 'line', 'rect')
                      and not _is_backdrop(node)]
    if not text_nodes and not image_nodes and not drawable_nodes:
        W("EMPTY_SLIDE", "Page has neither text, image nor drawing — nothing to look at",
          target="svg_structure")

    all_issues = errors + warnings + infos
    if errors:
        status = "fail"
    elif warnings:
        status = "warning"
    else:
        status = "pass"
    return {
        "file": str(path),
        "page_mode": page_mode,
        "status": status,
        "summary": {"errors": len(errors), "warnings": len(warnings), "infos": len(infos)},
        "issues": all_issues,
    }


def select_svg_files(svg_path, manifest_data=None):
    if svg_path.is_file():
        return [svg_path]
    if not manifest_data:
        return sorted(svg_path.glob("*.svg"))
    return [svg_path / (p["page_key"] + ".svg") for p in manifest_data.get("pages", [])]


def main():
    parser = argparse.ArgumentParser(
        description="SVG → PPT conversion checks and real layout defects. No design-style heuristics."
    )
    parser.add_argument("svg_dir", help="Directory containing SVG files")
    parser.add_argument("--width", type=int, help="Explicit canvas width, paired with --height (frozen output)")
    parser.add_argument("--height", type=int, help="Explicit canvas height, paired with --width")
    parser.add_argument("--margin", type=float, default=MARGIN, help=f"Advisory safe margin in px (default: {MARGIN})")
    parser.add_argument("--output", default="", help="Output JSON path (default: stdout)")
    parser.add_argument("--file", default="", help="Single SVG file to validate (alternative to svg_dir)")
    parser.add_argument("--page-mode", default=DEFAULT_MODE, choices=sorted(MODE_FLOOR),
                        help="Reading mode for this page: 讲 (projected) or 读 (read up close)")
    parser.add_argument("--self-check", action="store_true",
                        help="Skip text-overlap estimation; only hard conversion errors")
    args = parser.parse_args()

    if args.file:
        svg_path = Path(args.file)
        if not svg_path.is_file() or svg_path.suffix.lower() != ".svg":
            print(json.dumps({"status": "fail", "summary": {"errors": 1, "warnings": 0, "infos": 0},
                              "reports": [{"file": str(svg_path), "status": "fail",
                                           "issues": [issue("error", "INVALID_SVG_FILE",
                                                            f"Not a valid SVG file: {svg_path}")]}]},
                             ensure_ascii=False, indent=2))
            return 1
        svg_files = [svg_path]
    else:
        svg_path = Path(args.svg_dir)
        svg_files = select_svg_files(svg_path, None)

    if not svg_files:
        print(json.dumps({"status": "fail", "summary": {"errors": 1, "warnings": 0, "infos": 0},
                          "reports": [{"file": str(svg_path), "status": "fail",
                                       "issues": [issue("error", "NO_SVG_FILES", "No SVG files found")]}]},
                         ensure_ascii=False, indent=2))
        return 1

    if (args.width is None) != (args.height is None):
        parser.error("--width and --height must be supplied together")
    try:
        frame = Canvas(args.width, args.height) if args.width is not None else None
    except ValueError as exc:
        parser.error(str(exc))

    reports = [validate_file(f, page_mode=args.page_mode, margin=args.margin,
                             quick_mode=args.self_check, frame=frame)
               for f in svg_files]

    total_errors = sum(r["summary"]["errors"] for r in reports)
    total_warnings = sum(r["summary"]["warnings"] for r in reports)
    total_infos = sum(r["summary"]["infos"] for r in reports)
    agg_status = "fail" if total_errors else ("warning" if total_warnings else "pass")

    summary = {
        "status": agg_status,
        "summary": {"errors": total_errors, "warnings": total_warnings, "infos": total_infos},
        "reports": reports,
    }

    output = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(output, encoding="utf-8")
    else:
        print(output)
    return 1 if total_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
