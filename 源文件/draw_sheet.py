"""Three-view reference sheet for the Opus 5.5 commemorative figure.

Units: mm in model space, S px per mm on the sheet.
Conventions (as in the design doc):
  X  = distance from the base's left edge, seen from the front
  yb = distance from the base's back edge (front edge = 100)
  z  = height above the base top
"""
import math
import sys
from shapely.geometry import Polygon, Point, box
from shapely.ops import unary_union
from shapely import affinity

S = 3.0
OUT = sys.argv[1] if len(sys.argv) > 1 else "sheet.svg"

TERRA, TERRA_LIGHT = "#D97757", "#E99A7E"
CREAM, INK = "#F3ECDF", "#2E2A33"
GREEN, GREEN_DARK, GREEN_DEEP = "#1F5A3D", "#17462F", "#123A27"
GOLD, PAPER, DIM = "#C9A44C", "#FBF8F2", "#8C857D"
FONT = "Noto Sans CJK SC, Noto Sans CJK TC, sans-serif"

BASE_W, BASE_D, BASE_H = 140, 100, 14
FX, FYB = 56, 34              # footprint centre
TILT, LEAN = 8, 5             # degrees
ZC, B, N = 47, 59, 2.8        # body superellipse: centre height, half-height, exponent
A = 42                        # half-width (front view)
DF, DBK = 31, 27              # half-depth to the front / to the back (side view)


def superellipse(a_neg, a_pos, b, zc, n, steps=480):
    pts = []
    for i in range(steps):
        t = 2 * math.pi * i / steps
        c, s = math.cos(t), math.sin(t)
        a = a_pos if c >= 0 else a_neg
        x = a * abs(c) ** (2 / n) * (1 if c >= 0 else -1)
        z = zc + b * abs(s) ** (2 / n) * (1 if s >= 0 else -1)
        pts.append((x, z))
    return Polygon(pts)


def qbez(p0, p1, p2, steps=40):
    out = []
    for i in range(steps + 1):
        t = i / steps
        x = (1 - t) ** 2 * p0[0] + 2 * t * (1 - t) * p1[0] + t ** 2 * p2[0]
        y = (1 - t) ** 2 * p0[1] + 2 * t * (1 - t) * p1[1] + t ** 2 * p2[1]
        out.append((x, y))
    return out


GROUND = box(-500, 0, 500, 500)


def rot(geom, deg):
    return affinity.rotate(geom, deg, origin=(0, 0))


def rot_pt(p, deg):
    r = math.radians(deg)
    return (p[0] * math.cos(r) - p[1] * math.sin(r), p[0] * math.sin(r) + p[1] * math.cos(r))


# ---------- front-view silhouette (x relative to footprint centre) ----------
body_front = rot(superellipse(A, A, B, ZC, N), -TILT)
def left_x(geom, z):
    seg = geom.intersection(box(-500, z - 0.01, 500, z + 0.01))
    return seg.bounds[0]

TIP = (-46.0, 3.5)
tail_upper = qbez((-48.9, 5.3), (-38.5, 10.0), (left_x(body_front, 31) + 1.5, 31.0))
# lower edge: 45-degree V notch between the tip and the body bottom (printable without supports)
LOW = (TIP[0] + 3.5 * math.cos(math.radians(-45)), TIP[1] + 3.5 * math.sin(math.radians(-45)))
body_cut = body_front.intersection(GROUND)
apex = None
for k in range(1, 400):
    q = (LOW[0] + k * 0.05, LOW[1] + k * 0.05)
    if body_cut.contains(Point(q)):
        apex = q
        break
inner = (apex[0] + 3, apex[1] + 3)
tail = unary_union([
    Point(*TIP).buffer(3.5, 64),
    Polygon([LOW] + tail_upper + [(-22, 22), inner, apex]),
])
front_sil = unary_union([body_front, tail]).intersection(GROUND)

# ---------- side-view silhouette (front = negative x, drawn on the left) ----------
side_sil = rot(superellipse(DF, DBK, B, ZC, N), LEAN).intersection(GROUND)


def path_d(geom, to_px):
    polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    d = []
    for poly in polys:
        coords = list(poly.exterior.coords)
        d.append("M " + " L ".join(f"{to_px(x, y)[0]:.1f},{to_px(x, y)[1]:.1f}" for x, y in coords) + " Z")
    return " ".join(d)


svg = []


def ann(element):
    """Annotation (title, dimension, label, palette, note): kept on the sheet, left out of the clean views."""
    svg.append(element.replace(' ', ' data-ann="1" ', 1))

W, H = 1390, 1000
svg.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">')
svg.append(f'<rect width="{W}" height="{H}" fill="{PAPER}"/>')
ann(f'<text x="40" y="52" font-size="28" font-weight="700" fill="{INK}">Opus 5.5 纪念手办 · 三视图参考</text>')
ann(f'<text x="40" y="82" font-size="16" fill="{DIM}">单位 mm · 总高 120 · 左右以站在正面的观看者为准 · 各视图同一比例</text>')

Z0 = 438  # sheet y of the base top in row 1


def front_px(X, z):
    return (80 + X * S, Z0 - z * S)


def side_px(d, z):
    return (560 + d * S, Z0 - z * S)


def back_px(Xb, z):
    return (920 + Xb * S, Z0 - z * S)


def line(p, q, color=INK, w=2.0, extra=""):
    return f'<line x1="{p[0]:.1f}" y1="{p[1]:.1f}" x2="{q[0]:.1f}" y2="{q[1]:.1f}" stroke="{color}" stroke-width="{w}" {extra}/>'


def base_elev(to_px, width, text=None, text_size=0):
    x0, y0 = to_px(0, 0)
    x1, y1 = to_px(width, -BASE_H)
    out = [f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" height="{y1 - y0:.1f}" rx="3" fill="{GREEN}" stroke="{INK}" stroke-width="1.6"/>']
    if text:
        cx, cy = to_px(width / 2, -BASE_H / 2)
        out.append(f'<text x="{cx:.1f}" y="{cy + text_size * 0.36:.1f}" font-size="{text_size:.1f}" font-weight="700" fill="{CREAM}" text-anchor="middle">{text}</text>')
    return out


# ================= FRONT VIEW =================
def fpx(x, z):  # body-local x -> sheet
    return front_px(FX + x, z)


svg += base_elev(front_px, BASE_W, "版本会换，你做出来的东西会留下", 8 * S)
svg.append(f'<clipPath id="bodyclip"><path d="{path_d(front_sil, fpx)}"/></clipPath>')
svg.append(f'<path d="{path_d(front_sil, fpx)}" fill="{TERRA}"/>')
# soft highlight for volume

# note (folded paper) held at the belly
note_local = affinity.rotate(box(-17, 14, 17, 38), 6, origin=(0, 26))
note = rot(note_local, -TILT)
svg.append(f'<path d="{path_d(note, fpx)}" fill="{CREAM}" stroke="{INK}" stroke-width="1.6" stroke-linejoin="round"/>')
ang = 6 - TILT


def note_pt(x, y):  # note-local (x right, y up from note centre) -> body-local -> rotated
    p = rot_pt((x, y), 6)
    p = (p[0], p[1] + 26)
    return rot_pt(p, -TILT)


p, q = note_pt(-16.2, 10.2), note_pt(16.2, 10.2)
svg.append(line(fpx(*p), fpx(*q), "#CFC4B3", 1.6))  # fold line near the top edge
for (ly, ln) in [(3.5, 18), (-1.0, 22), (-5.5, 14)]:
    p, q = note_pt(-11, ly), note_pt(-11 + ln, ly)
    svg.append(line(fpx(*p), fpx(*q), INK, 1.0 * S, 'stroke-linecap="round"'))

# arms: relief tubes from the sides to the note's edges (clipped to the silhouette)
for sgn in (-1, 1):
    pts = [rot_pt(pp, -TILT) for pp in qbez((sgn * 37, 45), (sgn * 33, 29), (sgn * 18, 27), 30)]
    d = "M " + " L ".join(f"{fpx(*pp)[0]:.1f},{fpx(*pp)[1]:.1f}" for pp in pts)
    svg.append(f'<g clip-path="url(#bodyclip)"><path d="{d}" fill="none" stroke="{INK}" stroke-width="{11 * S + 3.2:.1f}" stroke-linecap="round"/>'
               f'<path d="{d}" fill="none" stroke="{TERRA}" stroke-width="{11 * S:.1f}" stroke-linecap="round"/></g>')

# eyes, highlights, mouth
for sx in (-12, 12):
    c = rot_pt((sx, 64), -TILT)
    cx, cy = fpx(*c)
    svg.append(f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{3.5 * S:.1f}" ry="{5 * S:.1f}" fill="{INK}" transform="rotate({TILT} {cx:.1f} {cy:.1f})"/>')
    h = rot_pt((sx - 1.3, 66.0), -TILT)
    hx, hy = fpx(*h)
    svg.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{1.25 * S:.1f}" fill="{CREAM}"/>')
m = [rot_pt(pp, -TILT) for pp in qbez((-4.5, 55), (0, 51), (4.5, 55), 24)]
svg.append('<path d="M ' + " L ".join(f"{fpx(*pp)[0]:.1f},{fpx(*pp)[1]:.1f}" for pp in m)
           + f'" fill="none" stroke="{INK}" stroke-width="{1.2 * S:.1f}" stroke-linecap="round"/>')
svg.append(f'<path d="{path_d(front_sil, fpx)}" fill="none" stroke="{INK}" stroke-width="2.2" stroke-linejoin="round"/>')

# dimensions: total height, base width
top_z = max(y for x, y in front_sil.exterior.coords)
xh = front_px(-6, 0)[0]
ann(line((xh, front_px(0, top_z)[1]), (xh, front_px(0, -BASE_H)[1]), DIM, 1.2))
for zz in (top_z, -BASE_H):
    yy = front_px(0, zz)[1]
    ann(line((xh - 5, yy), (xh + 5, yy), DIM, 1.2))
ann(f'<text x="{xh - 8:.1f}" y="{front_px(0, 50)[1]:.1f}" font-size="15" fill="{DIM}" text-anchor="end">120</text>')
yd = front_px(0, -BASE_H)[1] + 16
ann(line(front_px(0, 0)[0:1] + (yd,), front_px(BASE_W, 0)[0:1] + (yd,), DIM, 1.2))
ann(f'<text x="{front_px(BASE_W / 2, 0)[0]:.1f}" y="{yd + 20:.1f}" font-size="15" fill="{DIM}" text-anchor="middle">140</text>')
ann(f'<text x="{front_px(BASE_W / 2, 0)[0]:.1f}" y="{yd + 50:.1f}" font-size="20" font-weight="700" fill="{INK}" text-anchor="middle">正面</text>')

# ================= RIGHT SIDE VIEW (face to the left) =================
DC = BASE_D - FYB  # footprint centre in side-view coordinates (front edge at 0)


def spx(x, z):
    return side_px(DC + x, z)


svg += base_elev(side_px, BASE_D)
svg.append(f'<path d="{path_d(side_sil, spx)}" fill="{TERRA}" stroke="{INK}" stroke-width="2.2" stroke-linejoin="round"/>')
# note edge protruding at the front
note_side = rot(box(-34.0, 14, -29.5, 38), LEAN)
svg.append(f'<path d="{path_d(note_side, spx)}" fill="{CREAM}" stroke="{INK}" stroke-width="1.6"/>')
# the figure's left arm, seen on its side
pts = [rot_pt(pp, LEAN) for pp in qbez((-4, 46), (-16, 33), (-26, 27), 30)]
d = "M " + " L ".join(f"{spx(*pp)[0]:.1f},{spx(*pp)[1]:.1f}" for pp in pts)
svg.append(f'<path d="{d}" fill="none" stroke="{INK}" stroke-width="{11 * S + 3.2:.1f}" stroke-linecap="round"/>')
svg.append(f'<path d="{d}" fill="none" stroke="{TERRA}" stroke-width="{11 * S:.1f}" stroke-linecap="round"/>')
yd = side_px(0, -BASE_H)[1] + 16
ann(line((side_px(0, 0)[0], yd), (side_px(BASE_D, 0)[0], yd), DIM, 1.2))
ann(f'<text x="{side_px(BASE_D / 2, 0)[0]:.1f}" y="{yd + 20:.1f}" font-size="15" fill="{DIM}" text-anchor="middle">100</text>')
ann(f'<text x="{side_px(BASE_D / 2, 0)[0]:.1f}" y="{yd + 50:.1f}" font-size="20" font-weight="700" fill="{INK}" text-anchor="middle">右侧（脸朝左）</text>')
ann(f'<text x="{side_px(0, 0)[0]:.1f}" y="{side_px(0, -BASE_H)[1] + 36:.1f}" font-size="14" fill="{DIM}">← 前方</text>')

# ================= BACK VIEW (mirror of the front silhouette) =================
back_sil = affinity.scale(front_sil, -1, 1, origin=(0, 0))


def bpx(x, z):
    return back_px(BASE_W - FX + x, z)


svg += base_elev(back_px, BASE_W, "Opus 5.5 · 2026.10–2026.12", 6.5 * S)
svg.append(f'<path d="{path_d(back_sil, bpx)}" fill="{TERRA}" stroke="{INK}" stroke-width="2.2" stroke-linejoin="round"/>')
yd = back_px(0, -BASE_H)[1] + 16
ann(f'<text x="{back_px(BASE_W / 2, 0)[0]:.1f}" y="{yd + 50:.1f}" font-size="20" font-weight="700" fill="{INK}" text-anchor="middle">背面</text>')

# ================= TOP VIEW =================
TOX, TOY = 80, 600


def tpx(X, yb):
    return (TOX + X * S, TOY + yb * S)


x0, y0 = tpx(0, 0)
svg.append(f'<rect x="{x0}" y="{y0}" width="{BASE_W * S}" height="{BASE_D * S}" rx="{6 * S}" fill="{GREEN}" stroke="{INK}" stroke-width="1.6"/>')

# tyre tracks (engraved): tread blocks along two quadratic curves
for dx in (0, 16):
    pts = qbez((104 + dx, 100), (119 + dx, 50), (106 + dx, 0), 400)
    acc, last = 0.0, None
    for i in range(1, len(pts)):
        seg = math.dist(pts[i - 1], pts[i])
        acc += seg
        if last is None or acc - last >= 3.0:
            last = acc
            (xa, ya), (xb, yb_) = pts[i - 1], pts[i]
            ang_t = math.degrees(math.atan2(yb_ - ya, xb - xa))
            cx, cy = tpx(xb, yb_)
            if 1.5 < yb_ < 98.5:
                svg.append(f'<rect x="{cx - 0.6 * S:.1f}" y="{cy - 3 * S:.1f}" width="{1.2 * S:.1f}" height="{6 * S:.1f}" rx="1" '
                           f'fill="{GREEN_DEEP}" transform="rotate({ang_t:.1f} {cx:.1f} {cy:.1f})"/>')

# U1: empty MCU footprint
ux, uy = 30, 80
p0, p1 = tpx(ux - 7, uy - 7), tpx(ux + 7, uy + 7)
for k in range(4):
    off = -4.5 + 3 * k
    for (px_, py_, w_, h_) in [(ux + off, uy - 8.5, 1.2, 3), (ux + off, uy + 8.5, 1.2, 3), (ux - 8.5, uy + off, 3, 1.2), (ux + 8.5, uy + off, 3, 1.2)]:
        a0 = tpx(px_ - w_ / 2, py_ - h_ / 2)
        svg.append(f'<rect x="{a0[0]:.1f}" y="{a0[1]:.1f}" width="{w_ * S:.1f}" height="{h_ * S:.1f}" fill="{GOLD}"/>')
svg.append(f'<rect x="{p0[0]:.1f}" y="{p0[1]:.1f}" width="{14 * S:.1f}" height="{14 * S:.1f}" fill="none" stroke="{CREAM}" stroke-width="{0.8 * S:.1f}"/>')
c1 = tpx(ux - 5.2, uy - 5.2)
svg.append(f'<circle cx="{c1[0]:.1f}" cy="{c1[1]:.1f}" r="{0.9 * S:.1f}" fill="{CREAM}"/>')
t1 = tpx(14.6, 69.2)
svg.append(f'<text x="{t1[0]:.1f}" y="{t1[1]:.1f}" font-size="{4.4 * S:.1f}" font-weight="700" fill="{CREAM}">MCU</text>')
t2 = tpx(ux, 96.6)
svg.append(f'<text x="{t2[0]:.1f}" y="{t2[1]:.1f}" font-size="{4.4 * S:.1f}" font-weight="700" fill="{CREAM}" text-anchor="middle">DNP</text>')

# gold traces from U1's right pads to under the body, and two to the back edge
trace_w = 1.6 * S
# U1: the LM358 that does the work on the real car (DIP-8, populated)
DX, DY = 49.0, 81.0
for k in range(4):
    px_ = DX - 3.9 + 2.6 * k
    for py_ in (DY - 4.6, DY + 4.6):
        a0 = tpx(px_ - 0.7, py_ - 1.1)
        svg.append(f'<rect x="{a0[0]:.1f}" y="{a0[1]:.1f}" width="{1.4 * S:.1f}" height="{2.2 * S:.1f}" fill="{GOLD}"/>')
b0 = tpx(DX - 5.2, DY - 3.25)
svg.append(f'<rect x="{b0[0]:.1f}" y="{b0[1]:.1f}" width="{10.4 * S:.1f}" height="{6.5 * S:.1f}" rx="2" fill="{INK}"/>')
nt = tpx(DX - 5.2, DY)
svg.append(f'<circle cx="{nt[0]:.1f}" cy="{nt[1]:.1f}" r="{1.1 * S:.1f}" fill="{GREEN}"/>')
lt = tpx(DX + 0.4, DY + 1.1)
svg.append(f'<text x="{lt[0]:.1f}" y="{lt[1]:.1f}" font-size="{3.0 * S:.1f}" font-weight="700" fill="{CREAM}" text-anchor="middle">LM358</text>')
ut = tpx(DX + 6.6, DY + 1.4)
svg.append(f'<text x="{ut[0]:.1f}" y="{ut[1]:.1f}" font-size="{4.0 * S:.1f}" font-weight="700" fill="{CREAM}">U1</text>')
for pts in ([(45.1, 75.6), (45.1, 58)],
            [(47.7, 75.6), (47.7, 71), (52.7, 66), (52.7, 56)],
            [(50.3, 75.6), (50.3, 73), (58.3, 65), (58.3, 56)]):
    d = "M " + " L ".join(f"{tpx(*pp)[0]:.1f},{tpx(*pp)[1]:.1f}" for pp in pts)
    svg.append(f'<path d="{d}" fill="none" stroke="{GOLD}" stroke-width="{trace_w:.1f}" stroke-linejoin="round" stroke-linecap="round"/>')
# a line of IPA, written the way MiniTranslator writes pronunciation (US IPA between slashes)
it = tpx(80, 95.2)
svg.append(f'<text x="{it[0]:.1f}" y="{it[1]:.1f}" font-size="{5.5 * S:.1f}" font-family="DejaVu Sans" fill="{CREAM}" text-anchor="middle">/θæŋk ju/</text>')
for xx in (42, 48):
    pts = [(xx, 22), (xx, 3.5)]
    d = "M " + " L ".join(f"{tpx(*pp)[0]:.1f},{tpx(*pp)[1]:.1f}" for pp in pts)
    svg.append(f'<path d="{d}" fill="none" stroke="{GOLD}" stroke-width="{trace_w:.1f}" stroke-linecap="round"/>')
    a0 = tpx(xx - 1.4, 0.8)
    svg.append(f'<rect x="{a0[0]:.1f}" y="{a0[1]:.1f}" width="{2.8 * S:.1f}" height="{4.5 * S:.1f}" rx="2" fill="{GOLD}"/>')
for (vx, vy) in ((64, 86), (36, 12)):
    c = tpx(vx, vy)
    svg.append(f'<circle cx="{c[0]:.1f}" cy="{c[1]:.1f}" r="{1.3 * S:.1f}" fill="{GOLD}"/><circle cx="{c[0]:.1f}" cy="{c[1]:.1f}" r="{0.6 * S:.1f}" fill="{GREEN_DEEP}"/>')

# mounting holes
for (hx, hy) in ((7, 7), (BASE_W - 7, 7), (7, BASE_D - 7), (BASE_W - 7, BASE_D - 7)):
    c = tpx(hx, hy)
    svg.append(f'<circle cx="{c[0]:.1f}" cy="{c[1]:.1f}" r="{3.5 * S:.1f}" fill="{GOLD}"/><circle cx="{c[0]:.1f}" cy="{c[1]:.1f}" r="{1.7 * S:.1f}" fill="{GREEN_DEEP}"/>')

# body seen from above (tilt shifts it right, lean shifts it forward), tail tip peeking out on the left
cxw = FX + ZC * math.sin(math.radians(TILT))
cyw = FYB + ZC * math.sin(math.radians(LEAN))
top_body = superellipse(DBK, DF, A, 0, N)  # x: depth (back negative), y: width
top_body = Polygon([(cxw + y, cyw + x) for x, y in top_body.exterior.coords])
tx = FX + TIP[0]
tail_top = unary_union([Point(tx, FYB).buffer(3.5, 48), Polygon([(tx, FYB - 6), (tx + 14, FYB - 15), (tx + 14, FYB + 15), (tx, FYB + 6)])])
svg.append(f'<path d="{path_d(tail_top, tpx)}" fill="{TERRA}" stroke="{INK}" stroke-width="2"/>')
svg.append(f'<path d="{path_d(top_body, tpx)}" fill="{TERRA}" stroke="{INK}" stroke-width="2.2"/>')
_fb = body_front.intersection(GROUND).intersection(box(-500, 0, 500, 0.5)).bounds
_sb = side_sil.intersection(box(-500, 0, 500, 0.5)).bounds
FPX, FPW = FX + (_fb[0] + _fb[2]) / 2, (_fb[2] - _fb[0]) / 2
FPY, FPD = FYB - (_sb[0] + _sb[2]) / 2, (_sb[2] - _sb[0]) / 2
fp = Polygon([(FPX + FPW * math.cos(t), FPY + FPD * math.sin(t)) for t in [2 * math.pi * i / 120 for i in range(120)]])
svg.append(f'<path d="{path_d(fp, tpx)}" fill="none" stroke="{INK}" stroke-width="1.4" stroke-dasharray="6 5" opacity="0.75"/>')
lab = tpx(FPX, FPY + 1.5)
ann(f'<text x="{lab[0]:.1f}" y="{lab[1]:.1f}" font-size="13" fill="{INK}" text-anchor="middle" opacity="0.8">底面接触区</text>')

# top-view dimensions and labels
yd = tpx(0, BASE_D)[1] + 16
ann(line((tpx(0, 0)[0], yd), (tpx(BASE_W, 0)[0], yd), DIM, 1.2))
ann(f'<text x="{tpx(BASE_W / 2, 0)[0]:.1f}" y="{yd + 20:.1f}" font-size="15" fill="{DIM}" text-anchor="middle">140</text>')
xd = tpx(BASE_W, 0)[0] + 14
ann(line((xd, tpx(0, 0)[1]), (xd, tpx(0, BASE_D)[1]), DIM, 1.2))
ann(f'<text x="{xd + 8:.1f}" y="{tpx(0, 52)[1]:.1f}" font-size="15" fill="{DIM}">100</text>')
ann(f'<text x="{tpx(BASE_W / 2, 0)[0]:.1f}" y="{yd + 50:.1f}" font-size="20" font-weight="700" fill="{INK}" text-anchor="middle">俯视（前方朝下）</text>')

# ================= PALETTE + NOTES =================
PX0, PY0 = 600, 610
ann(f'<text x="{PX0}" y="{PY0}" font-size="18" font-weight="700" fill="{INK}">配色</text>')
palette = [(TERRA, "陶土橙", "#D97757", "本体、尾巴、手"), (CREAM, "米白纸色", "#F3ECDF", "纸条、高光、字和丝印"),
           (INK, "墨色", "#2E2A33", "眼睛、嘴、纸条字迹、LM358"), (GREEN, "哑光 PCB 绿", "#1F5A3D", "底座"),
           (GOLD, "沉金色", "#C9A44C", "走线、焊盘、安装孔圈")]
for i, (col, name, hexv, use) in enumerate(palette):
    y = PY0 + 26 + i * 44
    ann(f'<rect x="{PX0}" y="{y}" width="34" height="34" rx="6" fill="{col}" stroke="{INK}" stroke-width="1"/>')
    ann(f'<text x="{PX0 + 48}" y="{y + 15}" font-size="15" font-weight="700" fill="{INK}">{name}  <tspan font-weight="400" fill="{DIM}">{hexv}</tspan></text>')
    ann(f'<text x="{PX0 + 48}" y="{y + 32}" font-size="13" fill="{DIM}">{use}</text>')

NX0 = 920
notes = ["要点", "· 气泡向观看者右侧歪 8°，向前倾 5°，底部水平切平",
         "· 尾巴尖落在底座上，是第三个支点", "· 手和纸条是贴身浮雕，凸出不超过 8 mm",
         "· 正面刻字字高 7 mm，背面小字 5 mm", "· MCU 封装空着（DNP），右边一片 U1 LM358",
         "· 右侧两道车辙为下凹胎纹，深 0.6 mm", "· 前部丝印音标 /θæŋk ju/，字高约 4 mm",
         "· 分两件打印：本体 3 色，底座 4 色"]
for i, t in enumerate(notes):
    if i == 0:
        ann(f'<text x="{NX0}" y="{PY0}" font-size="18" font-weight="700" fill="{INK}">{t}</text>')
    else:
        ann(f'<text x="{NX0}" y="{PY0 + 8 + i * 30}" font-size="15" fill="{INK}">{t}</text>')

svg.append("</svg>")
open(OUT, "w", encoding="utf-8").write("\n".join(svg))
body_only = body_front.intersection(GROUND)
fb = body_only.intersection(box(-500, 0, 500, 0.5)).bounds
sb = side_sil.intersection(box(-500, 0, 500, 0.5)).bounds
print("footprint front width %.1f (x %.1f..%.1f), side depth %.1f" % (fb[2]-fb[0], fb[0], fb[2], sb[2]-sb[0]))
print("tail tip outer edge x=%.1f -> from base left %.1f; body outline at z=4: %.1f; protrusion %.1f" % (TIP[0]-3.5, FX+TIP[0]-3.5, left_x(body_only, 4), left_x(body_only, 4)-(TIP[0]-3.5)))
print("body max width %.1f" % (body_only.bounds[2]-body_only.bounds[0]))
print("notch apex (x,z): (%.1f, %.1f)" % apex)
print("footprint centre X=%.1f yb=%.1f size %.1f x %.1f" % (FPX, FPY, 2*FPW, 2*FPD))
print("wrote", OUT, "top_z=%.1f" % top_z, "front footprint x-range:",
      [round(v, 1) for v in front_sil.intersection(box(-500, 0, 500, 0.5)).bounds[::2]])


# ---------- clean single views for modelling references (10 px = 1 mm, every image 156 mm wide) ----------
import os
os.makedirs("views", exist_ok=True)
inner = "\n".join(e for e in svg[1:-1] if 'data-ann="1"' not in e and 'fill="#FBF8F2"' not in e)
VIEWS = {  # name: (viewBox region on the sheet in sheet px, canvas size in mm)
    "正面": ((front_px(-8, 112)[0], front_px(-8, 112)[1], 156 * S, 128 * S), (156, 128)),
    "右侧": ((side_px(-8, 112)[0], side_px(-8, 112)[1], 116 * S, 128 * S), (156, 128)),
    "背面": ((back_px(-8, 112)[0], back_px(-8, 112)[1], 156 * S, 128 * S), (156, 128)),
    "俯视": ((tpx(-8, -8)[0], tpx(-8, -8)[1], 156 * S, 116 * S), (156, 116)),
}
for name, ((vx, vy, vw, vh), (cw, ch)) in VIEWS.items():
    W_, H_ = cw * S, ch * S
    ox, oy = (W_ - vw) / 2, (H_ - vh) / 2
    doc = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{cw * 10}" height="{ch * 10}" viewBox="0 0 {W_:.1f} {H_:.1f}" font-family="{FONT}">'
           f'<rect width="{W_:.1f}" height="{H_:.1f}" fill="{PAPER}"/>'
           f'<svg x="{ox:.1f}" y="{oy:.1f}" width="{vw:.1f}" height="{vh:.1f}" viewBox="{vx:.1f} {vy:.1f} {vw:.1f} {vh:.1f}">\n{inner}\n</svg></svg>')
    open(f"views/{name}.svg", "w", encoding="utf-8").write(doc)
print("views written:", ", ".join(VIEWS))
