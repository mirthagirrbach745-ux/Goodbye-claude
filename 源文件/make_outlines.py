"""Write 轮廓.json: every flat outline on the base (lettering, silkscreen, copper, tyre treads), in mm.

build_figure.py only extrudes these polygons, so Blender needs neither the fonts nor extra packages.
Run this again only after changing the texts, the board layout or 参数.json:

    pip install fonttools shapely
    python make_outlines.py [--cjk NotoSansCJK-Bold.ttc] [--ipa DejaVuSans-Bold.ttf]

Fonts: Noto Sans CJK SC Bold (= 思源黑体 Bold) and DejaVu Sans Bold.
"""
import argparse
import json
import math
from pathlib import Path

from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.ttLib import TTCollection, TTFont
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
PARAMS = json.loads((HERE.parent / "参数.json").read_text(encoding="utf-8"))
BASE, BODY = PARAMS["base"], PARAMS["body"]

FRONT_EM, BACK_EM, IPA_EM = 8.0, 6.5, 5.5   # em sizes used in draw_sheet.py
SILK_W = 0.8                                # silkscreen line width
CHIP_TEXT_W = 0.48                          # one nozzle line: the only strokes below 0.8 mm
TRACE_CLEARANCE = 0.25                      # gap between the raised traces and the bubble


# ---------------------------------------------------------------- lettering
def load_font(path, want=None):
    if str(path).lower().endswith((".ttc", ".otc")):
        for font in TTCollection(str(path)).fonts:
            name = font["name"].getDebugName(4)
            if want in name and "Mono" not in name:
                return font
        raise SystemExit(f"{path}: no face matching {want!r}")
    return TTFont(str(path))


def flatten(commands, steps=8):
    contours, cur = [], []
    for op, args in commands:
        if op == "moveTo":
            cur = [args[0]]
        elif op == "lineTo":
            cur.append(args[0])
        elif op == "curveTo":
            (x0, y0), (x1, y1), (x2, y2), (x3, y3) = cur[-1], *args
            for i in range(1, steps + 1):
                t = i / steps
                a, b, c, d = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
                cur.append((a * x0 + b * x1 + c * x2 + d * x3, a * y0 + b * y1 + c * y2 + d * y3))
        elif op == "qCurveTo":
            p0 = cur[-1]
            for i, ctrl in enumerate(args[:-1]):
                last = i == len(args) - 2
                end = args[-1] if last else ((ctrl[0] + args[i + 1][0]) / 2, (ctrl[1] + args[i + 1][1]) / 2)
                for k in range(1, steps + 1):
                    t = k / steps
                    a, b, c = (1 - t) ** 2, 2 * t * (1 - t), t * t
                    cur.append((a * p0[0] + b * ctrl[0] + c * end[0], a * p0[1] + b * ctrl[1] + c * end[1]))
                p0 = end
        elif op in ("closePath", "endPath"):
            contours.append(cur)
    return contours


def text_shape(font, text, em):
    """One line of text, horizontally centred on x = 0, baseline at y = 0."""
    glyphs, cmap = font.getGlyphSet(), font.getBestCmap()
    k, x, parts = em / font["head"].unitsPerEm, 0.0, []
    for ch in text:
        name = cmap[ord(ch)]
        pen = DecomposingRecordingPen(glyphs)
        glyphs[name].draw(pen)
        shape = Polygon()
        for contour in flatten(pen.value):
            if len(contour) > 2:
                shape = shape.symmetric_difference(Polygon(contour).buffer(0))
        parts.append(affinity.translate(affinity.scale(shape, k, k, origin=(0, 0)), x, 0))
        x += glyphs[name].width * k
    shape = unary_union(parts)
    x0, _, x1, _ = shape.bounds
    return affinity.translate(shape, -(x0 + x1) / 2, 0)


def centred(shape, cx, cy):
    x0, y0, x1, y1 = shape.bounds
    return affinity.translate(shape, cx - (x0 + x1) / 2, cy - (y0 + y1) / 2)


# A single-line font like the one PCB tools put on silkscreen. Unit box: x right, y up, cap height 1.
def arc(cx, cy, rx, ry, a0, a1, n=14):
    return [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


STROKES = {
    "M": (0.92, [[(0, 0), (0, 1), (0.46, 0.40), (0.92, 1), (0.92, 0)]]),
    "C": (0.72, [arc(0.42, 0.68, 0.30, 0.32, 20, 90) + arc(0.34, 0.66, 0.34, 0.34, 90, 180)
                 + arc(0.34, 0.34, 0.34, 0.34, 180, 270) + arc(0.42, 0.32, 0.30, 0.32, 270, 340)]),
    "U": (0.74, [[(0, 1)] + arc(0.37, 0.36, 0.37, 0.36, 180, 360) + [(0.74, 1)]]),
    "D": (0.74, [[(0, 0), (0, 1), (0.32, 1)] + arc(0.32, 0.58, 0.42, 0.42, 90, 0)
                 + arc(0.32, 0.42, 0.42, 0.42, 0, -90) + [(0, 0)]]),
    "N": (0.74, [[(0, 0), (0, 1), (0.74, 0), (0.74, 1)]]),
    "P": (0.70, [[(0, 0), (0, 1), (0.42, 1)] + arc(0.42, 0.73, 0.28, 0.27, 90, -90) + [(0, 0.46)]]),
    "L": (0.58, [[(0, 1), (0, 0), (0.58, 0)]]),
    "1": (0.28, [[(0, 0.76), (0.28, 1), (0.28, 0)]]),
    "3": (0.62, [arc(0.29, 0.765, 0.27, 0.235, 155, -90) + arc(0.29, 0.265, 0.33, 0.265, 90, -155)]),
    "5": (0.62, [[(0.56, 1), (0.08, 1), (0.03, 0.54)] + arc(0.29, 0.315, 0.33, 0.315, 128, -150)]),
    "8": (0.62, [arc(0.31, 0.765, 0.25, 0.235, 0, 360, 28), arc(0.31, 0.265, 0.31, 0.265, 0, 360, 28)]),
}


def stroke_text(text, height, line, gap, squeeze=1.0):
    """Single-line lettering; height is the finished cap height including the line width."""
    h, x, parts = height - line, 0.0, []
    for ch in text:
        width, strokes = STROKES[ch]
        for pts in strokes:
            parts.append(LineString([(x + px * h * squeeze, py * h) for px, py in pts]).buffer(line / 2, 8))
        x += width * h * squeeze + line + gap
    return unary_union(parts)


# ---------------------------------------------------------------- board
def rect(cx, cy, w, h, r=0.0):
    shape = box(cx - w / 2 + r, cy - h / 2 + r, cx + w / 2 - r, cy + h / 2 - r)
    return shape.buffer(r, 8) if r else shape


def ring(cx, cy, outer_d, inner_d):
    return Point(cx, cy).buffer(outer_d / 2, 24).difference(Point(cx, cy).buffer(inner_d / 2, 24))


def bubble_section(z):
    """Outline of the tilted bubble at world height z."""
    rx, ry = (math.radians(BODY["rotation_deg_xyz"][i]) for i in (0, 1))
    a, b, zc, n = BODY["a"], BODY["b"], BODY["zc"], BODY["n"]
    px, py, pz = BODY["pivot_world"]

    def inside(x, y):
        # world -> body frame: undo the Y tilt, then the X lean
        dx, dy, dz = x - px, y - py, z - pz
        lx, tz = dx * math.cos(ry) - dz * math.sin(ry), dx * math.sin(ry) + dz * math.cos(ry)
        ly, lz = dy * math.cos(rx) + tz * math.sin(rx), -dy * math.sin(rx) + tz * math.cos(rx)
        c = BODY["c_front"] if ly < 0 else BODY["c_back"]
        return abs(lx / a) ** n + abs(ly / c) ** n + abs((lz - zc) / b) ** n < 1

    cx, cy = BODY["contact_ellipse_world"]["center"]
    pts = []
    for i in range(240):
        t = 2 * math.pi * i / 240
        lo, hi = 0.0, 60.0
        for _ in range(40):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if inside(cx + mid * math.cos(t), cy + mid * math.sin(t)) else (lo, mid)
        pts.append((cx + lo * math.cos(t), cy + lo * math.sin(t)))
    return Polygon(pts)


def treads():
    spec = BASE["tyre_tracks"]
    block, out = spec["tread_block"], []
    limit = BASE["size"][1] / 2 - 1.5
    for p0, p1, p2 in spec["centerlines_quadratic_bezier"]:
        pts = [tuple((1 - t) ** 2 * a + 2 * t * (1 - t) * b + t * t * c for a, b, c in zip(p0, p1, p2))
               for t in (i / 400 for i in range(401))]
        run, last = 0.0, None
        for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
            run += math.dist((xa, ya), (xb, yb))
            if last is None or run - last >= block["pitch"]:
                last = run
                if abs(yb) < limit:
                    shape = affinity.rotate(rect(0, 0, block["along"], block["across"], 0.3),
                                            math.degrees(math.atan2(yb - ya, xb - xa)), origin=(0, 0))
                    out.append(affinity.translate(shape, xb, yb))
    return unary_union(out)


def board():
    foot = bubble_section(BASE["size"][2] + BASE["traces"]["raised"]).buffer(TRACE_CLEARANCE)
    gold, silk, holes = [], [], []

    # empty MCU footprint: pads, frame, pin-1 dot, labels
    m = BASE["mcu_footprint_dnp"]
    mx, my = m["center"]
    pw, pl = m["pad_size"]
    for k in range(m["pads_per_side"]):
        off = (k - (m["pads_per_side"] - 1) / 2) * m["pad_pitch"]
        for s in (-1, 1):
            gold.append(rect(mx + off, my + s * m["pad_center_offset"], pw, pl))
            gold.append(rect(mx + s * m["pad_center_offset"], my + off, pl, pw))
    lw = m["outline_line_width"]
    frame = rect(mx, my, m["outline"][0] + lw, m["outline"][1] + lw, 0.2).difference(
        rect(mx, my, m["outline"][0] - lw, m["outline"][1] - lw))
    silk += [frame, Point(mx - 5.2 + 0.2, my + 5.2 - 0.2).buffer(0.9, 16)]
    label_h = m["labels"]["char_height"]
    mcu = stroke_text("MCU", label_h, SILK_W, 0.75)
    silk.append(affinity.translate(mcu, mx - 15.0, my + 11.3 + SILK_W / 2))
    silk.append(centred(stroke_text("DNP", label_h, SILK_W, 0.75), mx, my - 14.6))

    # U1: the LM358 in its DIP-8 outline
    u = BASE["u1_lm358"]
    ux, uy = u["center"]
    bw, bh = u["body"]
    for px in u["pads"]["columns_x"]:
        for py in u["pads"]["rows_y"]:
            gold.append(rect(ux + px, uy + py, *u["pads"]["size"]))
    chip = rect(ux, uy, bw, bh, 0.4)
    notch = Point(ux - bw / 2, uy).buffer(1.1, 24).intersection(chip)
    chip_text = centred(stroke_text("LM358", 2.9, CHIP_TEXT_W, 0.30, squeeze=0.64), ux + 0.48, uy)
    u1 = stroke_text("U1", u["silkscreen"]["char_height"], SILK_W, 0.75)
    silk.append(centred(u1, ux + bw / 2 + 1.4 + (u1.bounds[2] - u1.bounds[0]) / 2, uy))

    # traces run on under the bubble and stop just short of its foot
    t = BASE["traces"]
    lines = []
    for pts in t["polylines"]:
        pts = [tuple(p) for p in pts]
        pts = pts + [(pts[-1][0], 6.0)] if pts[0][1] < 0 else [(pts[0][0], 20.0)] + pts
        lines.append(LineString(pts).buffer(t["width"] / 2, 12))
    gold.append(unary_union(lines).difference(foot))
    for cx, cy in t["edge_pads"]["centers"]:
        w, h = t["edge_pads"]["size"]
        top = min(cy + h / 2, BASE["size"][1] / 2 - BASE["top_edge_fillet"])   # keep off the rounded edge
        gold.append(rect(cx, (cy - h / 2 + top) / 2, w, top - cy + h / 2, 0.5))

    v = BASE["vias"]
    for cx, cy in v["centers"]:
        gold.append(ring(cx, cy, v["outer_d"], v["inner_d"]))
        holes.append({"shape": Point(cx, cy).buffer(v["inner_d"] / 2, 24), "depth": 0.8})
    h = BASE["mounting_holes"]
    for cx, cy in h["centers"]:
        gold.append(ring(cx, cy, h["ring_outer_d"], h["ring_inner_d"]))
        holes.append({"shape": Point(cx, cy).buffer(h["ring_inner_d"] / 2, 24), "depth": h["center_recess"]})

    silk = unary_union(silk)
    return dict(gold=unary_union(gold).difference(silk), silk=silk, chip=chip.difference(notch),
                chip_notch=notch, chip_text=chip_text, treads=treads(), holes=holes)


# ---------------------------------------------------------------- output
def dump(shape):
    polys = [shape] if shape.geom_type == "Polygon" else list(shape.geoms)
    out = []
    for p in polys:
        p = p.simplify(0.004)
        if p.area < 0.02:
            continue
        ring_pts = [[[round(x, 4), round(y, 4)] for x, y in r.coords[:-1]] for r in (p.exterior, *p.interiors)]
        out.append({"outer": ring_pts[0], "holes": ring_pts[1:]})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cjk", default="/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc")
    ap.add_argument("--ipa", default="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    args = ap.parse_args()
    cjk, ipa = load_font(args.cjk, "CJK SC"), load_font(args.ipa)

    parts = board()
    ix, iy = BASE["ipa_text"]["center"]
    ipa_shape = centred(text_shape(ipa, BASE["ipa_text"]["text"], IPA_EM), ix, iy)
    silk = unary_union([parts["silk"], ipa_shape])
    # +0.02 mm brings the thinnest strokes of 留 up to 0.8 mm
    front = centred(text_shape(cjk, BASE["front_text"]["text"], FRONT_EM), 0, BASE["front_text"]["center"][2]).buffer(0.02)
    back = centred(text_shape(cjk, BASE["back_text"]["text"], BACK_EM), 0, BASE["back_text"]["center"][2])

    data = {
        "units": "mm",
        "note": "由 make_outlines.py 生成。top: 底座顶面的世界坐标 (x, y)；front_text / back_text: 正对该面看时的 (右, 上)",
        "top": {k: dump(silk if k == "silk" else parts[k])
                for k in ("gold", "silk", "chip", "chip_notch", "chip_text", "treads")},
        "holes": [{"depth": h["depth"], **dump(h["shape"])[0]} for h in parts["holes"]],
        "front_text": dump(front),
        "back_text": dump(back),
    }
    (HERE / "轮廓.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("front text %.1f x %.1f mm, back text %.1f x %.1f mm" % (
        front.bounds[2] - front.bounds[0], front.bounds[3] - front.bounds[1],
        back.bounds[2] - back.bounds[0], back.bounds[3] - back.bounds[1]))
    print({k: len(v) for k, v in data["top"].items()})


if __name__ == "__main__":
    main()
