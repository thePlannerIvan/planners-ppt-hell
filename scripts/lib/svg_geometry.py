"""Shared axis-aligned SVG geometry and path parser for layout checking, diagnostics, and PPT export."""
import math
import re


def parse_axis_aligned_transform(transform):
    """Compose one SVG transform string's translate/scale operations without losing nested offsets.

    这是本包的**唯一坐标模型**。检查画面（validate_svg_layout）必须从这里取，
    不允许自己再写一份——两份曾经分歧到同一份输入差 100px。
    """
    sx = sy = 1.0
    ox = oy = 0.0
    for name, raw_args in re.findall(r"(translate|scale)\s*\(([^)]*)\)", transform or ""):
        values = [float(value) for value in re.findall(r"[-+]?(?:\d*\.)?\d+(?:[eE][-+]?\d+)?", raw_args)]
        if not values:
            continue
        if name == "translate":
            tx = values[0]
            ty = values[1] if len(values) > 1 else 0.0
            ox += sx * tx
            oy += sy * ty
        else:
            sx *= values[0]
            sy *= values[1] if len(values) > 1 else values[0]
    return ox, oy, sx, sy


def compose_axis_aligned(parent, local):
    """(ox,oy,sx,sy) of an outer transform composed with an inner one.

    这是 add_elements 在 <g> 递归里实际使用的合成规则，也是检查画面沿祖先链
    累计时必须用的同一条规则。
    """
    ox, oy, sx, sy = parent
    local_ox, local_oy, local_sx, local_sy = local
    return ox + sx * local_ox, oy + sy * local_oy, sx * local_sx, sy * local_sy


def _tokenize_path(d):
    """将 SVG path d 属性拆分为 token 列表。"""
    return re.findall(r'[MmLlHhVvCcSsQqTtAaZz]|[-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?', d)


def _parse_path_to_points(d, offset_x=0, offset_y=0, scale_x=1.0, scale_y=1.0):
    """解析 SVG path d 属性为一系列顶点坐标（绝对坐标）。
    支持：M, L, H, V, C, Q, S, T, A, Z（大写=绝对，小写=相对）。
    曲线命令用折线近似。
    返回：列表的列表（每个子路径一个列表）。
    """
    tokens = _tokenize_path(d)
    subpaths = []
    current_points = []
    cx, cy = 0.0, 0.0
    start_x, start_y = 0.0, 0.0
    i = 0
    last_cmd = ''
    last_control_x, last_control_y = 0.0, 0.0

    def num():
        nonlocal i
        if i < len(tokens):
            val = float(tokens[i])
            i += 1
            return val
        return 0.0

    def add_point(x, y):
        nonlocal cx, cy
        ax = offset_x + x * scale_x
        ay = offset_y + y * scale_y
        current_points.append((ax, ay))
        cx, cy = x, y

    def bezier_cubic(x0, y0, x1, y1, x2, y2, x3, y3, steps=8):
        """三次贝塞尔曲线折线近似。"""
        pts = []
        for s in range(1, steps + 1):
            t = s / steps
            t2 = t * t
            t3 = t2 * t
            mt = 1 - t
            mt2 = mt * mt
            mt3 = mt2 * mt
            px = mt3 * x0 + 3 * mt2 * t * x1 + 3 * mt * t2 * x2 + t3 * x3
            py = mt3 * y0 + 3 * mt2 * t * y1 + 3 * mt * t2 * y2 + t3 * y3
            pts.append((px, py))
        return pts

    def bezier_quad(x0, y0, x1, y1, x2, y2, steps=6):
        """二次贝塞尔曲线折线近似。"""
        pts = []
        for s in range(1, steps + 1):
            t = s / steps
            mt = 1 - t
            px = mt * mt * x0 + 2 * mt * t * x1 + t * t * x2
            py = mt * mt * y0 + 2 * mt * t * y1 + t * t * y2
            pts.append((px, py))
        return pts

    def arc_to_points(rx_a, ry_a, x_rot, large_arc, sweep, ex, ey):
        """Approximate an SVG elliptical arc using the W3C endpoint algorithm."""
        if abs(ex - cx) < 1e-9 and abs(ey - cy) < 1e-9:
            return [(ex, ey)]
        rx = abs(rx_a)
        ry = abs(ry_a)
        if rx < 1e-9 or ry < 1e-9:
            return [(ex, ey)]
        phi = math.radians(x_rot % 360.0)
        cos_phi, sin_phi = math.cos(phi), math.sin(phi)
        dx2, dy2 = (cx - ex) / 2.0, (cy - ey) / 2.0
        x1p = cos_phi * dx2 + sin_phi * dy2
        y1p = -sin_phi * dx2 + cos_phi * dy2
        radii_scale = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
        if radii_scale > 1.0:
            scale = math.sqrt(radii_scale)
            rx *= scale
            ry *= scale
        numerator = max(
            0.0,
            rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p,
        )
        denominator = rx * rx * y1p * y1p + ry * ry * x1p * x1p
        coefficient = 0.0 if denominator < 1e-12 else math.sqrt(numerator / denominator)
        if bool(large_arc) == bool(sweep):
            coefficient = -coefficient
        cxp = coefficient * (rx * y1p / ry)
        cyp = coefficient * (-ry * x1p / rx)
        center_x = cos_phi * cxp - sin_phi * cyp + (cx + ex) / 2.0
        center_y = sin_phi * cxp + cos_phi * cyp + (cy + ey) / 2.0

        def vector_angle(ux, uy, vx, vy):
            dot = ux * vx + uy * vy
            length = math.hypot(ux, uy) * math.hypot(vx, vy)
            value = max(-1.0, min(1.0, dot / length)) if length else 1.0
            angle = math.acos(value)
            return -angle if ux * vy - uy * vx < 0 else angle

        ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
        vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
        theta = vector_angle(1.0, 0.0, ux, uy)
        delta = vector_angle(ux, uy, vx, vy)
        if not sweep and delta > 0:
            delta -= 2 * math.pi
        elif sweep and delta < 0:
            delta += 2 * math.pi
        steps = max(8, int(math.ceil(abs(delta) / (math.pi / 32))))
        points = []
        for step in range(1, steps + 1):
            angle = theta + delta * step / steps
            cos_angle, sin_angle = math.cos(angle), math.sin(angle)
            px = center_x + cos_phi * rx * cos_angle - sin_phi * ry * sin_angle
            py = center_y + sin_phi * rx * cos_angle + cos_phi * ry * sin_angle
            points.append((px, py))
        points[-1] = (ex, ey)
        return points

    while i < len(tokens):
        token = tokens[i]

        if token in 'MmLlHhVvCcSsQqTtAaZz':
            cmd = token
            i += 1
        else:
            cmd = last_cmd
            if not cmd:
                i += 1
                continue

        if cmd == 'M':
            if current_points:
                subpaths.append(current_points)
                current_points = []
            x, y = num(), num()
            start_x, start_y = x, y
            add_point(x, y)
            last_cmd = 'L'
            last_control_x, last_control_y = x, y
        elif cmd == 'm':
            if current_points:
                subpaths.append(current_points)
                current_points = []
            dx, dy = num(), num()
            x, y = cx + dx, cy + dy
            start_x, start_y = x, y
            add_point(x, y)
            last_cmd = 'l'
            last_control_x, last_control_y = x, y
        elif cmd == 'L':
            x, y = num(), num()
            add_point(x, y)
            last_cmd = 'L'
            last_control_x, last_control_y = x, y
        elif cmd == 'l':
            dx, dy = num(), num()
            add_point(cx + dx, cy + dy)
            last_cmd = 'l'
            last_control_x, last_control_y = cx, cy
        elif cmd == 'H':
            x = num()
            add_point(x, cy)
            last_cmd = 'H'
            last_control_x, last_control_y = x, cy
        elif cmd == 'h':
            dx = num()
            add_point(cx + dx, cy)
            last_cmd = 'h'
            last_control_x, last_control_y = cx, cy
        elif cmd == 'V':
            y = num()
            add_point(cx, y)
            last_cmd = 'V'
            last_control_x, last_control_y = cx, y
        elif cmd == 'v':
            dy = num()
            add_point(cx, cy + dy)
            last_cmd = 'v'
            last_control_x, last_control_y = cx, cy
        elif cmd == 'C':
            x1, y1 = num(), num()
            x2, y2 = num(), num()
            x3, y3 = num(), num()
            pts = bezier_cubic(cx, cy, x1, y1, x2, y2, x3, y3)
            for px, py in pts:
                add_point(px, py)
            last_cmd = 'C'
            last_control_x, last_control_y = x2, y2
        elif cmd == 'c':
            dx1, dy1 = num(), num()
            dx2, dy2 = num(), num()
            dx3, dy3 = num(), num()
            x1, y1 = cx + dx1, cy + dy1
            x2, y2 = cx + dx2, cy + dy2
            x3, y3 = cx + dx3, cy + dy3
            pts = bezier_cubic(cx, cy, x1, y1, x2, y2, x3, y3)
            for px, py in pts:
                add_point(px, py)
            last_cmd = 'c'
            last_control_x, last_control_y = x2, y2
        elif cmd == 'S':
            rx = 2 * cx - last_control_x
            ry = 2 * cy - last_control_y
            x2, y2 = num(), num()
            x3, y3 = num(), num()
            pts = bezier_cubic(cx, cy, rx, ry, x2, y2, x3, y3)
            for px, py in pts:
                add_point(px, py)
            last_cmd = 'S'
            last_control_x, last_control_y = x2, y2
        elif cmd == 's':
            rx = 2 * cx - last_control_x
            ry = 2 * cy - last_control_y
            dx2, dy2 = num(), num()
            dx3, dy3 = num(), num()
            x2, y2 = cx + dx2, cy + dy2
            x3, y3 = cx + dx3, cy + dy3
            pts = bezier_cubic(cx, cy, rx, ry, x2, y2, x3, y3)
            for px, py in pts:
                add_point(px, py)
            last_cmd = 's'
            last_control_x, last_control_y = x2, y2
        elif cmd == 'Q':
            x1, y1 = num(), num()
            x2, y2 = num(), num()
            pts = bezier_quad(cx, cy, x1, y1, x2, y2)
            for px, py in pts:
                add_point(px, py)
            last_cmd = 'Q'
            last_control_x, last_control_y = x1, y1
        elif cmd == 'q':
            dx1, dy1 = num(), num()
            dx2, dy2 = num(), num()
            x1, y1 = cx + dx1, cy + dy1
            x2, y2 = cx + dx2, cy + dy2
            pts = bezier_quad(cx, cy, x1, y1, x2, y2)
            for px, py in pts:
                add_point(px, py)
            last_cmd = 'q'
            last_control_x, last_control_y = x1, y1
        elif cmd == 'T':
            rx = 2 * cx - last_control_x
            ry = 2 * cy - last_control_y
            x2, y2 = num(), num()
            pts = bezier_quad(cx, cy, rx, ry, x2, y2)
            for px, py in pts:
                add_point(px, py)
            last_cmd = 'T'
            last_control_x, last_control_y = rx, ry
        elif cmd == 't':
            rx = 2 * cx - last_control_x
            ry = 2 * cy - last_control_y
            dx2, dy2 = num(), num()
            x2, y2 = cx + dx2, cy + dy2
            pts = bezier_quad(cx, cy, rx, ry, x2, y2)
            for px, py in pts:
                add_point(px, py)
            last_cmd = 't'
            last_control_x, last_control_y = rx, ry
        elif cmd == 'A':
            arx, ary = num(), num()
            x_rot = num()
            large_arc = int(num())
            sweep = int(num())
            ex, ey = num(), num()
            pts = arc_to_points(arx, ary, x_rot, large_arc, sweep, ex, ey)
            for px, py in pts:
                add_point(px, py)
            last_cmd = 'A'
            last_control_x, last_control_y = ex, ey
        elif cmd == 'a':
            arx, ary = num(), num()
            x_rot = num()
            large_arc = int(num())
            sweep = int(num())
            dex, dey = num(), num()
            ex, ey = cx + dex, cy + dey
            pts = arc_to_points(arx, ary, x_rot, large_arc, sweep, ex, ey)
            for px, py in pts:
                add_point(px, py)
            last_cmd = 'a'
            last_control_x, last_control_y = ex, ey
        elif cmd in ('Z', 'z'):
            if current_points:
                add_point(start_x, start_y)
            last_cmd = cmd
            last_control_x, last_control_y = start_x, start_y
        else:
            i += 1

    if current_points:
        subpaths.append(current_points)

    return subpaths
