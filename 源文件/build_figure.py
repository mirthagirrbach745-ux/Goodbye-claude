"""Build the 「回信」 figure in Blender from 参数.json and 轮廓.json.

    blender -b -P build_figure.py                 # or: python build_figure.py, with the bpy package
    blender -b -P build_figure.py -- --voxel 1    # quick, coarse version
    blender -b -P build_figure.py -- --preview    # also render the pictures in 预览图/ (slow without a graphics card)

Needs Blender 4.5 or newer (Manifold boolean solver) and nothing else. Writes, next to 源文件/:
    Blender/回信.blend             the model, one object per colour, with 5.5's drawings as reference images
    打印文件/*.3mf, 打印文件/STL/   one 3MF per printed piece, plus one STL per colour

Units are mm. World frame as in 参数.json: X right, Y back, Z up, origin under the centre of the base.
"Body frame" is the bubble before it is tilted; the face, arms and note are laid out there.
"""
import argparse
import json
import math
import struct
import sys
import uuid
import zipfile
from pathlib import Path

import bpy
import bmesh  # noqa: I001  (only importable after bpy)
import numpy as np
from mathutils import Matrix, Vector
from mathutils.geometry import delaunay_2d_cdt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PARAMS = json.loads((ROOT / "参数.json").read_text(encoding="utf-8"))
OUTLINES = json.loads((HERE / "轮廓.json").read_text(encoding="utf-8"))

COLOURS = {                       # key: (name, hex)
    "terracotta": ("陶土橙", PARAMS["colors"]["terracotta"]),
    "paper_cream": ("米白", PARAMS["colors"]["paper_cream"]),
    "ink": ("墨色", PARAMS["colors"]["ink"]),
    "pcb_green": ("PCB绿", PARAMS["colors"]["pcb_green"]),
    "gold": ("沉金", PARAMS["colors"]["gold"]),
}

# Choices 参数.json leaves open. All of them are about printing without supports.
UNDERSIDE_DEG = 47                # arms and the ledge under the note slope back to the body at this angle from vertical
NOTE_FRONT = 33.9                 # front face of the note, measured from the body axis
EYE_RIM, EYE_DEPTH = 0.55, 1.6    # the eyes are beads: sunk this much at the rim, level with the skin in the middle
MOUTH_SUNK, MOUTH_DEPTH = 0.45, 1.5
LINE_DEPTH = 1.0                  # colour depth of the three lines on the note
TEXT_RAISED, TEXT_DEPTH = 0.6, 0.8
CHIP_TEXT_RAISED = 0.5


# ================================================================ implicit body
def smooth_min(a, b, k):
    h = np.maximum(k - np.abs(a - b), 0) / k
    return np.minimum(a, b) - h ** 3 * k / 6


def smooth_max(a, b, k):
    return -smooth_min(-a, -b, k)


def bezier(points, t):
    p0, p1, p2 = (np.asarray(p, float) for p in points)
    t = np.asarray(t)[:, None]
    return (1 - t) ** 2 * p0 + 2 * t * (1 - t) * p1 + t ** 2 * p2


class Figure:
    """Signed distance (mm, negative inside) of everything terracotta: bubble, tail, arms and the ledge under the note."""

    def __init__(self):
        b = PARAMS["body"]
        self.a, self.b, self.zc, self.n = b["a"], b["b"], b["zc"], b["n"]
        self.c_front, self.c_back = b["c_front"], b["c_back"]
        self.pivot = np.array(b["pivot_world"], float)
        self.floor = b["cut_plane_world_z"]
        rx, ry = (math.radians(d) for d in b["rotation_deg_xyz"][:2])
        self.R = np.array((Matrix.Rotation(ry, 3, "Y") @ Matrix.Rotation(rx, 3, "X")))
        self.lean = rx
        self._tail_setup()
        self.arms = [self._arm_path(side) for side in ("left", "right")]
        self._ledge_setup()

    # ---- frames
    def to_body(self, p):
        return (p - self.pivot) @ self.R

    def to_world(self, p):
        return np.asarray(p, float) @ self.R.T + self.pivot

    def drawn_to_body_z(self, z, y):
        """5.5's front view shows the 8 degree tilt but not the 5 degree lean, which lowers whatever sits on the belly
        by almost 3 mm. Body-frame height at depth y that ends up at the height drawn."""
        return (np.asarray(z, float) - y * math.sin(self.lean)) / math.cos(self.lean)

    # ---- bubble
    def _scaled(self, p):
        q = p - (0, 0, self.zc)
        return q, np.stack([np.full(len(p), self.a), np.where(p[:, 1] < 0, self.c_front, self.c_back),
                            np.full(len(p), self.b)], -1).astype(float)

    def bubble(self, p):
        q, s = self._scaled(p)
        u = np.abs(q / s)
        f = np.maximum((u ** self.n).sum(-1), 1e-12) ** (1 / self.n)
        g = f[:, None] ** (1 - self.n) * u ** (self.n - 1) / s
        return (f - 1) / np.maximum(np.linalg.norm(g, axis=-1), 1e-3)

    def bubble_normal(self, p):
        q, s = self._scaled(p)
        g = np.sign(q) * np.abs(q / s) ** (self.n - 1) / s
        return g / np.linalg.norm(g, axis=-1, keepdims=True)

    def skin_y(self, x, z):
        """Body-frame y of the bubble's front surface."""
        rest = 1 - np.abs(np.asarray(x) / self.a) ** self.n - np.abs((np.asarray(z) - self.zc) / self.b) ** self.n
        return -self.c_front * np.maximum(rest, 0) ** (1 / self.n)

    def on_face(self, x, z, depth):
        """World position of a point of the drawn face, pushed depth mm into the skin."""
        x, z = np.asarray(x, float), np.asarray(z, float)
        y = np.full_like(x, -self.c_front)
        for _ in range(4):
            y = self.skin_y(x, self.drawn_to_body_z(z, y))
        return self.to_world(np.column_stack([x, y + depth, self.drawn_to_body_z(z, y)]))

    # ---- tail
    def _tail_setup(self):
        """Turn the drawn outline into a string of ellipsoids: their centre line and half thickness, tip to root."""
        t = PARAMS["tail"]
        tip, tip_r = np.array(t["tip_circle"]["center"]), t["tip_circle"]["radius"]
        upper = bezier(t["upper_edge_quadratic_bezier"], np.linspace(0, 1, 200))
        low, apex = np.array(t["lower_edge"]["from"]), np.array(t["lower_edge"]["to"])
        along = (apex - low) / np.linalg.norm(apex - low)
        across = np.array([-along[1], along[0]])
        centres, radii = [], []
        for d in np.linspace(0, 19, 77):                  # circles that touch the lower edge and the upper curve
            lo, hi = 0.0, 20.0
            for _ in range(40):
                r = (lo + hi) / 2
                gap = np.linalg.norm(upper - (low + d * along + r * across), axis=1).min() - r
                lo, hi = (r, hi) if gap > 0 else (lo, r)
            centres.append(low + d * along + r * across)
            radii.append(r)
        s = np.linspace(0, 1, len(radii))
        radii = np.array(radii)
        radii[0] = tip_r
        radii = np.maximum(radii, tip_r - 0.25)           # no thin neck behind the tip
        for _ in range(30):
            radii[1:-1] = (radii[:-2] + 2 * radii[1:-1] + radii[2:]) / 4
        self.tail_centres, self.tail_radii = np.array(centres), radii
        half = np.array([t["thickness"]["tip"], t["thickness"]["root"]]) / 2
        self.tail_half = half[0] + (half[1] - half[0]) * s * s * (3 - 2 * s)
        self.tip, self.tip_r = tip, tip_r

    def tail(self, w):
        y2 = (w[:, 1] - self.pivot[1]) ** 2
        best = np.full(len(w), 1e9)
        for (cx, cz), a, b in zip(self.tail_centres, self.tail_radii, self.tail_half):
            q2 = (w[:, 0] - cx) ** 2 + (w[:, 2] - cz) ** 2
            k0 = np.sqrt(q2 / a ** 2 + y2 / b ** 2)
            k1 = np.sqrt(q2 / a ** 4 + y2 / b ** 4)
            best = np.minimum(best, k0 * (k0 - 1) / np.maximum(k1, 1e-6))
        # drop-shaped underside of the tip: a flat foot to stand on, no steeper than 25 degrees
        squeeze = self.tip_r / self.tail_half[0]
        foot = round_cone(np.stack([w[:, 0] - self.tip[0], (w[:, 1] - self.pivot[1]) * squeeze, w[:, 2] - self.tip[1]], -1),
                          self.tip_r, 0.3, (self.tip_r - 0.3) / math.sin(math.radians(25)))
        return smooth_min(best, foot, 0.8)

    # ---- arms
    def _arm_path(self, side, samples=110):
        """5.5's front-view curve, with the depth solved so that the arm lies on the belly.

        Taken literally, the front-view and side-view curves meet 3 to 6 mm below the skin. The front view is
        followed closely, the side view with half the weight.
        """
        spec = PARAMS["arms"]
        front = bezier(spec["front_view_quadratic_bezier_xz"]["right"], np.linspace(0, 1, 23))
        side_curve = bezier(spec["side_view_quadratic_bezier_yz"], np.linspace(0, 1, 400))
        side_y = np.interp(front[:, 1], side_curve[::-1, 1], side_curve[::-1, 0])
        lift = np.interp(np.linspace(0, 1, 23), [0, 0.3, 0.65, 1], [-4.4, -1.5, 1.1, 2.4])   # centre above the skin
        path = []
        for (fx, fz), sy, up in zip(front, side_y, lift):
            z = fz
            for _ in range(4):
                x = np.linspace(8, self.a, 3000)
                skin = np.stack([x, self.skin_y(x, z), np.full_like(x, z)], -1)
                skin = skin[skin[:, 1] < -1e-3]
                centre = skin + up * self.bubble_normal(skin)
                best = centre[np.argmin((centre[:, 0] - fx) ** 2 + (0.5 * (centre[:, 1] - sy)) ** 2)]
                z += self.drawn_to_body_z(fz, best[1]) - best[2]
            path.append(best)
        path = np.array(path)
        for _ in range(3):                                # take the kinks out, keep the ends
            path[1:-1] = (path[:-2] + 2 * path[1:-1] + path[2:]) / 4
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
        t = np.linspace(0, s[-1], samples)
        path = np.stack([np.interp(t, s, path[:, i]) for i in range(3)], -1)
        for _ in range(12):
            path[1:-1] = (path[:-2] + 2 * path[1:-1] + path[2:]) / 4
        if side == "left":
            path = path * (-1, 1, 1)
        start = self.to_world(path)
        inward = -(self.bubble_normal(path) @ self.R.T)
        inward[:, 2] = 0
        inward /= np.linalg.norm(inward, axis=-1, keepdims=True)
        a = math.radians(UNDERSIDE_DEG)
        sweep = inward * math.sin(a) + np.array([0, 0, -math.cos(a)])
        return start, sweep * 9.0

    def arm(self, w, path):
        start, sweep = path
        r = PARAMS["arms"]["tube_diameter"] / 2
        best = np.full(len(w), 1e9)
        L2 = (sweep ** 2).sum(-1)
        for i in range(len(start)):
            v = w - start[i]
            t = np.clip(v @ sweep[i] / L2[i], 0, 1)
            best = np.minimum(best, ((v - t[:, None] * sweep[i]) ** 2).sum(-1))
        return np.sqrt(best) - r

    # ---- backing behind the note and the ledge it rests on
    def _ledge_setup(self):
        n = PARAMS["note"]
        self.note_w, self.note_h, self.note_t = n["size"]
        c = math.radians(n["in_plane_rotation_deg"])
        cx, cz = n["center_xz"]
        # rows: right, up, outward; origin on the body axis behind the middle of the note
        self.note_axes = np.array([[math.cos(c), 0, math.sin(c)], [-math.sin(c), 0, math.cos(c)], [0, -1, 0]])
        self.note_origin = np.array([cx, 0, self.drawn_to_body_z(cz, -NOTE_FRONT)])
        down = -(self.note_axes @ self.R.T[:, 2])
        out = self.note_axes @ self.R.T @ self._level(self.R @ self.note_axes[2])
        right = self.note_axes @ self.R.T @ self._level(self.R @ self.note_axes[0])
        a, b = math.radians(UNDERSIDE_DEG), math.radians(35)
        hw, hh = self.note_w / 2, self.note_h / 2

        def plane(point, d1, d2, toward):
            nrm = np.cross(d1, d2)
            nrm = nrm / np.linalg.norm(nrm) * np.sign(nrm @ toward)
            return nrm, nrm @ np.asarray(point, float)

        ledge_top = -hh - 0.7
        self.ledge = [
            plane((0, ledge_top, NOTE_FRONT - 0.3), (1, 0, 0), down * math.cos(a) - out * math.sin(a), out),
            plane((hw - 0.3, ledge_top, 0), (0, 0, 1), down * math.cos(b) - right * math.sin(b), right),
            plane((-hw + 0.3, ledge_top, 0), (0, 0, 1), down * math.cos(b) + right * math.sin(b), -right),
            (np.array([0, 0, 1.0]), NOTE_FRONT - 0.3),
            (np.array([1.0, 0, 0]), hw - 0.3), (np.array([-1.0, 0, 0]), hw - 0.3),
            (np.array([0, 1.0, 0]), -hh + 2),
        ]

    @staticmethod
    def _level(v):
        v = np.array([v[0], v[1], 0.0])
        return v / np.linalg.norm(v)

    def to_note(self, p_body):
        return (p_body - self.note_origin) @ self.note_axes.T

    def note_to_world(self, q):
        return self.to_world(np.asarray(q, float) @ self.note_axes + self.note_origin)

    def note_bed(self, p_body):
        q = self.to_note(p_body)
        ledge = None
        for nrm, off in self.ledge:
            d = q @ nrm - off
            ledge = d if ledge is None else smooth_max(ledge, d, 1.2)
        half = np.array([self.note_w / 2 - 0.7, self.note_h / 2 - 1.0, 5.0])
        e = np.abs(q - (0, -0.4, NOTE_FRONT - self.note_t + 0.4 - half[2])) - half + 1
        backing = np.linalg.norm(np.maximum(e, 0), axis=-1) + np.minimum(e.max(-1), 0) - 1
        return np.minimum(ledge, backing)

    # ---- everything together
    def __call__(self, w):
        p = self.to_body(w)
        d = self.bubble(p)

        def blend(d, box_lo, box_hi, fn, k):
            """Merge in one part. Further from its bounding box than the fillet reaches it cannot change anything."""
            reach = np.max(k) + 1
            m = np.all((w > np.asarray(box_lo) - reach) & (w < np.asarray(box_hi) + reach), axis=-1)
            if m.any():
                d[m] = smooth_min(d[m], fn(m), k[m] if isinstance(k, np.ndarray) else k)
            return d

        # generous fillet above the tail, a tight one in the V notch below it
        above = np.clip((w[:, 2] - 24 - 0.9 * (w[:, 0] + 50)) / 6, 0, 1)
        d = blend(d, (-64, 0, 13), (-42, 32, 38), lambda m: self.tail(w[m]), 2.4 + 6 * above)
        corners = np.array([[u, v, o] for u in (-18, 18) for v in (-24, 13) for o in (18, 34)])
        cw = self.note_to_world(corners)
        d = blend(d, cw.min(0), cw.max(0), lambda m: self.note_bed(p[m]), 4.0)
        for path in self.arms:
            ends = np.vstack([path[0], path[0] + path[1]])
            d = blend(d, ends.min(0) - 5.5, ends.max(0) + 5.5, lambda m, path=path: self.arm(w[m], path), 2.2)
        return np.maximum(d, self.floor - 1 - w[:, 2])    # stop 1 mm below the cut plane

    def gradient(self, w, eps=0.02):
        g = np.empty_like(w)
        for i in range(3):
            e = np.zeros(3)
            e[i] = eps
            g[:, i] = (self(w + e) - self(w - e)) / (2 * eps)
        return g


def polygon_distance(p, poly):
    """Signed distance from 2D points to a closed polygon."""
    a, b = poly, np.roll(poly, -1, axis=0)
    best, inside = np.full(len(p), 1e18), np.zeros(len(p), bool)
    for (ax, ay), (bx, by) in zip(a, b):
        ex, ey, vx, vy = bx - ax, by - ay, p[:, 0] - ax, p[:, 1] - ay
        t = np.clip((vx * ex + vy * ey) / (ex * ex + ey * ey + 1e-18), 0, 1)
        best = np.minimum(best, (vx - t * ex) ** 2 + (vy - t * ey) ** 2)
        crosses = (ay > p[:, 1]) != (by > p[:, 1])
        with np.errstate(divide="ignore", invalid="ignore"):
            inside ^= crosses & (vx < ex * vy / (ey if ey else np.inf))
    d = np.sqrt(best)
    return np.where(inside, -d, d)


def round_cone(p, r1, r2, h):
    """Sphere r1 at the origin joined to sphere r2 at (0, 0, -h) by their common tangent cone."""
    q = np.hypot(p[:, 0], p[:, 1])
    z = -p[:, 2]
    b = (r1 - r2) / h
    a = math.sqrt(1 - b * b)
    k = -b * q + a * z
    return np.where(k < 0, np.hypot(q, z) - r1, np.where(k > a * h, np.hypot(q, z - h) - r2, q * a + z * b - r1))


def polygonise(field, lo, hi, h, relax=4):
    """Surface nets: one vertex per crossed cell, one quad per crossed grid edge, then pulled onto the exact surface."""
    axes = [np.arange(a, b + h, h) for a, b in zip(lo, hi)]
    nx, ny, nz = map(len, axes)
    X, Y = np.meshgrid(axes[0], axes[1], indexing="ij")
    d = np.empty((nx, ny, nz), np.float32)
    layer = np.empty((nx * ny, 3))
    layer[:, 0], layer[:, 1] = X.ravel(), Y.ravel()
    for k in range(0, nz, 8):
        zs = axes[2][k:k + 8]
        pts = np.concatenate([np.column_stack([layer[:, :2], np.full(nx * ny, z)]) for z in zs])
        d[:, :, k:k + 8] = field(pts).reshape(len(zs), nx, ny).transpose(1, 2, 0)
    neg = d < 0
    corner = np.zeros((nx - 1, ny - 1, nz - 1), np.int8)
    for i in (0, 1):
        for j in (0, 1):
            for k in (0, 1):
                corner += neg[i:nx - 1 + i, j:ny - 1 + j, k:nz - 1 + k]
    cells = np.argwhere((corner > 0) & (corner < 8))
    index = np.full(corner.shape, -1, np.int64)
    index[tuple(cells.T)] = np.arange(len(cells))
    pos, cnt = np.zeros((len(cells), 3)), np.zeros(len(cells))
    for ax in range(3):
        o1, o2 = [i for i in range(3) if i != ax]
        for u in (0, 1):
            for v in (0, 1):
                c0 = cells.copy()
                c0[:, o1] += u
                c0[:, o2] += v
                c1 = c0.copy()
                c1[:, ax] += 1
                d0, d1 = d[tuple(c0.T)], d[tuple(c1.T)]
                m = (d0 < 0) != (d1 < 0)
                p = c0[m].astype(float)
                p[:, ax] += d0[m] / (d0[m] - d1[m])
                pos[m] += p
                cnt[m] += 1
    verts = pos / cnt[:, None] * h + np.asarray(lo)
    quads = []
    for ax in range(3):
        o1, o2 = (ax + 1) % 3, (ax + 2) % 3
        s0 = [slice(None)] * 3
        s1 = [slice(None)] * 3
        s0[ax], s1[ax] = slice(0, -1), slice(1, None)
        e = np.argwhere(neg[tuple(s0)] != neg[tuple(s1)])
        e = e[(e[:, o1] > 0) & (e[:, o2] > 0) & (e[:, o1] < d.shape[o1] - 1) & (e[:, o2] < d.shape[o2] - 1)]
        ring = []
        for u, v in ((-1, -1), (0, -1), (0, 0), (-1, 0)):
            c = e.copy()
            c[:, o1] += u
            c[:, o2] += v
            ring.append(index[tuple(c.T)])
        q = np.stack(ring, -1)
        flip = ~neg[tuple(e.T)]
        q[flip] = q[flip][:, ::-1]
        quads.append(q)
    quads = np.concatenate(quads)

    edges = np.unique(np.sort(np.concatenate([quads[:, [0, 1]], quads[:, [1, 2]], quads[:, [2, 3]], quads[:, [3, 0]]]), 1), axis=0)
    degree = np.bincount(edges.ravel(), minlength=len(verts))[:, None]

    def pull(v):
        g = field.gradient(v)
        step = field(v)[:, None] * g / np.maximum((g ** 2).sum(-1, keepdims=True), 0.05)
        length = np.linalg.norm(step, axis=-1, keepdims=True)
        return v - step * np.minimum(1, 0.5 * h / np.maximum(length, 1e-9)), g

    verts, g = pull(verts)
    for _ in range(relax):                                # even out the quads, sliding along the surface only
        mean = np.zeros_like(verts)
        for i in range(3):
            mean[:, i] = (np.bincount(edges[:, 0], verts[edges[:, 1], i], len(verts))
                          + np.bincount(edges[:, 1], verts[edges[:, 0], i], len(verts)))
        move = mean / degree - verts
        nrm = g / np.linalg.norm(g, axis=-1, keepdims=True)
        verts, g = pull(verts + 0.6 * (move - (move * nrm).sum(-1, keepdims=True) * nrm))
    return pull(verts)[0], quads


# ================================================================ meshes
def new_object(name, verts, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(np.asarray(verts, float).tolist(), [], [list(map(int, f)) for f in faces])
    mesh.validate()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def remove(*objs):
    for o in objs:
        mesh = o.data
        bpy.data.objects.remove(o)
        bpy.data.meshes.remove(mesh)


def boolean(obj, tool, operation, keep_tool=False):
    mod = obj.modifiers.new("bool", "BOOLEAN")
    mod.operation, mod.solver, mod.object = operation, "MANIFOLD", tool
    bpy.context.view_layer.update()
    mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    old, obj.data = obj.data, mesh
    obj.modifiers.clear()
    mesh.name = old.name
    bpy.data.meshes.remove(old)
    if not len(mesh.polygons):
        raise RuntimeError(f"{operation} of {obj.name} with {tool.name} left nothing")
    if not keep_tool:
        remove(tool)
    return obj


def join(name, objs):
    verts, faces = [], []
    for o in objs:
        base = len(verts)
        verts += [tuple(o.matrix_world @ v.co) for v in o.data.vertices]
        faces += [[base + i for i in p.vertices] for p in o.data.polygons]
    out = new_object(name, verts, faces)
    remove(*objs)
    return out


def drop_slivers(obj, smallest=0.001):
    """Delete the paper-thin crumbs (under 0.001 mm3) a boolean can leave where two surfaces graze each other."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    seen, crumbs = set(), []
    for face in bm.faces:
        if face in seen:
            continue
        shell, todo = [], [face]
        seen.add(face)
        while todo:
            f = todo.pop()
            shell.append(f)
            for e in f.edges:
                for g in e.link_faces:
                    if g not in seen:
                        seen.add(g)
                        todo.append(g)
        volume = sum(a.co.dot(b.co.cross(c.co)) for f in shell
                     for a, b, c in zip([f.verts[0]] * (len(f.verts) - 2), f.verts[1:-1], f.verts[2:])) / 6
        if abs(volume) < smallest:
            crumbs += shell
    if crumbs:
        bmesh.ops.delete(bm, geom=crumbs, context="FACES")
        bm.to_mesh(obj.data)
    bm.free()


def loft(name, rings):
    """Closed solid through rings with the same number of points; first and last ring are capped."""
    m = len(rings[0])
    verts = np.concatenate(rings)
    faces = [[r * m + i, r * m + (i + 1) % m, (r + 1) * m + (i + 1) % m, (r + 1) * m + i]
             for r in range(len(rings) - 1) for i in range(m)]
    faces += [list(range(m))[::-1], [(len(rings) - 1) * m + i for i in range(m)]]
    return new_object(name, verts, faces)


def prism(name, polys, place_a, place_b):
    """Extrude flat outlines. place_a/place_b map (n, 2) outline points to 3D for the two ends.

    Outlines run counter-clockwise when seen from the b side.
    """
    verts, faces = [], []
    for poly in polys:
        rings = []
        for i, r in enumerate([poly["outer"], *poly.get("holes", [])]):
            r = np.asarray(r, float)
            area = np.sum(r[:, 0] * np.roll(r[:, 1], -1) - np.roll(r[:, 0], -1) * r[:, 1])
            rings.append(r if (area > 0) == (i == 0) else r[::-1])
        flat = np.concatenate(rings)
        base, m = len(verts), len(flat)
        verts += [*place_a(flat), *place_b(flat)]
        edges, start = [], 0
        for r in rings:
            edges += [(start + i, start + (i + 1) % len(r)) for i in range(len(r))]
            start += len(r)
        cdt = delaunay_2d_cdt([Vector(p) for p in flat], edges, [], 1, 1e-7)     # 1: triangles inside the outline
        if len(cdt[0]) != m:
            raise RuntimeError(f"{name}: outline touches itself")
        source = np.array([ids[0] for ids in cdt[3]])
        tris = source[np.array(cdt[2])]
        middle = flat[tris].mean(1)
        for hole in rings[1:]:
            tris, middle = (a[polygon_distance(middle, hole) > 0] for a in (tris, middle))
        for tri in tris.tolist():
            (ax, ay), (bx, by), (cx, cy) = flat[tri]
            if (bx - ax) * (cy - ay) - (by - ay) * (cx - ax) < 0:
                tri = tri[::-1]
            faces.append([base + m + i for i in tri])
            faces.append([base + i for i in tri[::-1]])
        start = base
        for r in rings:
            k = len(r)
            for i in range(k):
                j = (i + 1) % k
                faces.append([start + i, start + j, start + j + m, start + i + m])
            start += k
    return new_object(name, verts, faces)


def upright(z0, z1):
    return (lambda p: np.column_stack([p, np.full(len(p), z0)])), (lambda p: np.column_stack([p, np.full(len(p), z1)]))


def circle(cx, cy, r, n=64):
    t = np.arange(n) * 2 * math.pi / n
    return np.column_stack([cx + r * np.cos(t), cy + r * np.sin(t)])


def stroke(points, width, n=12):
    """Outline of a round-capped line of constant width."""
    p = np.asarray(points, float)
    d = np.gradient(p, axis=0)
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    nrm = np.column_stack([-d[:, 1], d[:, 0]]) * width / 2

    def cap(c, direction):
        a0 = math.atan2(direction[1], direction[0]) - math.pi / 2
        return [c + width / 2 * np.array([math.cos(a0 + math.pi * i / n), math.sin(a0 + math.pi * i / n)])
                for i in range(1, n)]

    return np.array([*(p - nrm), *cap(p[-1], d[-1]), *(p + nrm)[::-1], *cap(p[0], -d[0])])


# ================================================================ bubble: skin, face, note
def build_bubble(fig, voxel):
    print("bubble: implicit surface", flush=True)
    verts, quads = polygonise(fig, (-66, -26, 12), (44, 44, 122), voxel)
    skin = new_object("本体", verts, quads)
    floor = fig.floor
    boolean(skin, prism("cut", [{"outer": [(-80, -60), (80, -60), (80, 60), (-80, 60)]}], *upright(floor - 8, floor)), "DIFFERENCE")
    pegs = PARAMS["base"]["pegs"]
    hole = pegs["matching_holes_in_body"]
    boolean(skin, prism("holes", [{"outer": circle(x, y, hole["diameter"] / 2)} for x, y in pegs["centers"]],
                        *upright(floor - 1, floor + hole["depth"])), "DIFFERENCE")

    print("bubble: note", flush=True)
    note, gap, lines = build_note(fig)
    boolean(gap, skin, "DIFFERENCE", keep_tool=True)      # the two leaves only part where no hand covers the edge
    boolean(skin, note, "DIFFERENCE", keep_tool=True)
    for tool in (gap, *lines["cut"]):
        boolean(note, tool, "DIFFERENCE")

    print("bubble: face", flush=True)
    ink, cream = [*lines["fill"]], [note]
    face = PARAMS["face"]
    for cx, cz in face["eyes"]["centers"]:
        eye, socket = build_eye(fig, cx, cz)
        boolean(skin, socket, "DIFFERENCE")
        glint, glint_cut = build_glint(fig, cx, cz)
        boolean(eye, glint_cut, "DIFFERENCE")
        ink.append(eye)
        cream.append(glint)
    curve = bezier(face["mouth"]["quadratic_bezier"], np.linspace(0, 1, 40))
    outline = [{"outer": stroke(curve, face["mouth"]["line_width"])}]

    def on_skin(depth):
        return lambda p: fig.on_face(p[:, 0], p[:, 1], depth)

    ink.append(prism("嘴", outline, on_skin(MOUTH_DEPTH), on_skin(MOUTH_SUNK)))
    boolean(skin, prism("嘴槽", outline, on_skin(MOUTH_DEPTH), on_skin(-2)), "DIFFERENCE")
    return {"terracotta": [skin], "paper_cream": cream, "ink": ink}


def eye_profile(rho):
    """How far the bead lies below the skin at relative radius rho."""
    return EYE_RIM * rho ** 4


def build_eye(fig, cx, cz, n=96, k=14):
    w, h = PARAMS["face"]["eyes"]["size_wh"]
    t = -np.arange(n) * 2 * math.pi / n                   # counter-clockwise seen from inside the body

    def ring(rho, depth):
        return fig.on_face(cx + rho * w / 2 * np.cos(t), cz + rho * h / 2 * np.sin(t), depth)

    rhos = np.sin(np.linspace(0.04, 1, k) * math.pi / 2)  # denser towards the rim
    bead = loft("眼睛", [ring(r, eye_profile(r)) for r in rhos] + [ring(r, EYE_DEPTH) for r in rhos[::-1]])
    socket = loft("眼窝", [ring(r, -2) for r in rhos] + [ring(r, EYE_DEPTH) for r in rhos[::-1]])
    return bead, socket


def build_glint(fig, cx, cz, n=48):
    spec, (w, h) = PARAMS["face"]["highlights"], PARAMS["face"]["eyes"]["size_wh"]
    gx, gz = cx + spec["offset_from_eye_center"][0], cz + spec["offset_from_eye_center"][1]
    t = -np.arange(n) * 2 * math.pi / n

    def ring(rho, depth=None):
        x, z = gx + rho * spec["diameter"] / 2 * np.cos(t), gz + rho * spec["diameter"] / 2 * np.sin(t)
        if depth is None:                                 # level with the bead around it
            depth = eye_profile(np.hypot((x - cx) / (w / 2), (z - cz) / (h / 2)))
        return fig.on_face(x, z, depth)

    rhos = np.linspace(0.1, 1, 6)
    glint = loft("高光", [ring(r) for r in rhos] + [ring(r, 1.1) for r in rhos[::-1]])
    cut = loft("高光槽", [ring(r, -2) for r in rhos] + [ring(r, 1.1) for r in rhos[::-1]])
    return glint, cut


def build_note(fig):
    """A folded slip of paper: round fold on top, crease below it, and the tool that parts its two leaves."""
    hw, hh, t = fig.note_w / 2, fig.note_h / 2, fig.note_t
    mid, back = NOTE_FRONT - t / 2, NOTE_FRONT - t
    r, e = t / 2, 0.35                                    # fold radius, softening of the lower edges
    q = np.linspace(0, math.pi / 2, 7)
    prof = [(back + e - e * math.sin(a), -hh + e - e * math.cos(a)) for a in q]
    prof += [(mid - r * math.cos(a), hh - r + r * math.sin(a)) for a in np.linspace(0, math.pi, 33)]
    prof += [(NOTE_FRONT - e + e * math.cos(a), -hh + e - e * math.sin(a)) for a in q]
    # (outward, up) points; seen from the right-hand end they run clockwise, prism() turns them round
    note = prism("纸条", [{"outer": prof}],
                 lambda p: fig.note_to_world(np.column_stack([np.full(len(p), hw), p[:, 1], p[:, 0]])),
                 lambda p: fig.note_to_world(np.column_stack([np.full(len(p), -hw), p[:, 1], p[:, 0]])))

    def on_front(depth):
        return lambda p: fig.note_to_world(np.column_stack([p, np.full(len(p), NOTE_FRONT - depth)]))

    gap = [{"outer": [(s * hw - 1.0, -hh - 1), (s * hw + 1.0, -hh - 1), (s * hw + 1.0, hh - 2.8), (s * hw - 1.0, hh - 2.8)]}
           for s in (-1, 1)]
    gap = prism("纸缝", gap, on_front(t / 2 + 0.4), on_front(t / 2 - 0.4))
    crease = [{"outer": [(-hw - 1, hh - 2.2), (hw + 1, hh - 2.2), (hw + 1, hh - 1.4), (-hw - 1, hh - 1.4)]}]
    boolean(note, prism("折线", crease, on_front(0.6), on_front(-1)), "DIFFERENCE")

    spec, lines = PARAMS["note"]["ink_lines"], {"fill": [], "cut": []}
    for row in spec["rows"]:
        x = np.linspace(spec["start_x"], spec["start_x"] + row["length"], 12)
        outline = [{"outer": stroke(np.column_stack([x, np.full_like(x, row["y"])]), spec["width"])}]
        lines["fill"].append(prism("字迹", outline, on_front(LINE_DEPTH), on_front(0)))
        lines["cut"].append(prism("字迹槽", outline, on_front(LINE_DEPTH), on_front(-1)))
    return note, gap, lines


# ================================================================ base
def build_base():
    print("base", flush=True)
    b, top = PARAMS["base"], OUTLINES["top"]
    W, D, H = b["size"]
    R, F = b["plan_corner_radius"], b["top_edge_fillet"]

    def plan(inset, z, n=16):
        r, pts = R - inset, []
        for cx, cy, a0 in ((W / 2 - R, D / 2 - R, 0), (R - W / 2, D / 2 - R, 90), (R - W / 2, R - D / 2, 180), (W / 2 - R, R - D / 2, 270)):
            for i in range(n + 1):
                a = math.radians(a0 + 90 * i / n)
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a), z))
        return np.array(pts)

    foot = 0.5                                            # small chamfer against elephant's foot
    fillet = [plan(F - F * math.cos(a), H - F + F * math.sin(a)) for a in np.linspace(0, math.pi / 2, 9)]
    board = loft("底座", [plan(foot, 0), plan(0, foot), *fillet])

    p = b["pegs"]
    r, z1 = p["diameter"] / 2, H + p["height"]
    for x, y in p["centers"]:
        peg = [np.column_stack([circle(x, y, rr), np.full(64, z)]) for rr, z in ((r, H - 2), (r, z1 - 0.7), (r - 0.7, z1))]
        boolean(board, loft("定位销", peg), "UNION")

    tread = b["tyre_tracks"]["tread_block"]["depth"]
    boolean(board, prism("车辙", top["treads"], *upright(H - tread, H + 1)), "DIFFERENCE")
    for hole in OUTLINES["holes"]:
        boolean(board, prism("孔", [hole], *upright(H - hole["depth"], H + 1)), "DIFFERENCE")

    def on_side(sign, y):                                 # sign -1: front face, +1: back face (mirrored for its reader)
        return lambda q: np.column_stack([-sign * q[:, 0], np.full(len(q), sign * y), q[:, 1]])

    silk = []
    for key, sign in (("front_text", -1), ("back_text", 1)):
        text = prism(key, OUTLINES[key], on_side(sign, D / 2 - TEXT_DEPTH), on_side(sign, D / 2 + TEXT_RAISED))
        boolean(board, text, "DIFFERENCE", keep_tool=True)
        silk.append(text)

    up, chip_top = b["traces"]["raised"], H + b["u1_lm358"]["body_raised"]
    silk.append(prism("丝印", top["silk"], *upright(H, H + up)))
    silk.append(prism("LM358 字", top["chip_text"], *upright(chip_top, chip_top + CHIP_TEXT_RAISED)))
    # cream and ink come second and third, as in the bubble, so those two filaments can stay where they are
    return {"pcb_green": [board], "paper_cream": silk, "ink": [prism("LM358", top["chip"], *upright(H, chip_top))],
            "gold": [prism("走线和焊盘", top["gold"], *upright(H, H + up))]}


# ================================================================ scene
def srgb(hex_colour):
    c = np.array([int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)])
    return (*np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4), 1.0)


def make_material(key):
    name, hex_colour = COLOURS[key]
    mat = bpy.data.materials.new(f"{name} {hex_colour}")
    if not mat.node_tree:
        mat.use_nodes = True
    bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = srgb(hex_colour)
    bsdf.inputs["Roughness"].default_value = {"ink": 0.32, "gold": 0.36, "pcb_green": 0.5}.get(key, 0.6)
    bsdf.inputs["Metallic"].default_value = 0.55 if key == "gold" else 0.0
    mat.diffuse_color = srgb(hex_colour)
    return mat


def shade(obj, fig=None):
    """Smooth shading with sharp edges; on the bubble the normals come from the exact surface."""
    mesh = obj.data
    mesh.shade_smooth()
    mesh.set_sharp_from_angle(angle=math.radians(35))
    if fig is None:
        return
    co = np.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", co)
    exact = fig.gradient(co.reshape(-1, 3))
    exact /= np.maximum(np.linalg.norm(exact, axis=-1, keepdims=True), 1e-9)
    loops = np.empty(len(mesh.loops), int)
    mesh.loops.foreach_get("vertex_index", loops)
    faces = np.empty(len(mesh.polygons) * 3)
    mesh.polygons.foreach_get("normal", faces)
    sizes = np.empty(len(mesh.polygons), int)
    mesh.polygons.foreach_get("loop_total", sizes)
    per_loop = np.repeat(faces.reshape(-1, 3), sizes, axis=0)
    use = exact[loops]
    off = (use * per_loop).sum(-1) < math.cos(math.radians(30))
    use[off] = per_loop[off]
    mesh.normals_split_custom_set(use.tolist())


def reference_images(collection):
    """5.5's four clean views, placed the way README.md describes."""
    spec = {"正面": ((0, 70, 62), (90, 0, 0)), "背面": ((0, -70, 62), (90, 0, 180)),
            "右侧": ((-85, 0, 62), (90, 0, 90)), "俯视": ((0, 0, -20), (0, 0, 0))}
    for name, (loc, rot) in spec.items():
        path = ROOT / "三视图" / f"{name}.png"
        if not path.exists():
            continue
        img = bpy.data.images.load(str(path))
        img.pack()
        empty = bpy.data.objects.new(f"参考图 {name}", None)
        empty.empty_display_type, empty.data, empty.empty_display_size = "IMAGE", img, 156
        empty.location, empty.rotation_euler = loc, [math.radians(a) for a in rot]
        empty.empty_image_side, empty.show_empty_image_perspective = "FRONT", False
        empty.hide_render = True
        collection.objects.link(empty)


# ================================================================ studio
VIEWS = {                         # name: (camera position, point it looks at, focal length, how far the bubble is lifted)
    "主图": ((-190, -420, 250), (-2, -3, 53), 88, 0),
    "正面": ((0, -520, 110), (0, 0, 56), 102, 0),
    "背面": ((210, 420, 300), (1, 0, 50), 92, 0),
    "分件": ((-190, -430, 250), (-2, 0, 74), 70, 48),
    "底座": ((-60, -270, 300), (2, -5, 9), 77, None),        # without the bubble
}


def aim(obj, position, target):
    obj.location = position
    obj.rotation_euler = (Vector(target) - Vector(position)).to_track_quat("-Z", "Y").to_euler()


def studio(scene):
    """Backdrop, soft lights and a camera, so that F12 gives a finished picture."""
    col = bpy.data.collections.new("摄影棚")
    scene.collection.children.link(col)

    a = np.linspace(0, math.pi / 2, 24)
    profile = np.array([(-1500, 0), *np.column_stack([500 + 400 * np.sin(a), 400 - 400 * np.cos(a)]), (900, 1600)])
    n = len(profile)
    verts = [(x, y, z) for x in (-2000, 2000) for y, z in profile]
    sweep = new_object("背景", verts, [(i, i + n, i + n + 1, i + 1) for i in range(n - 1)])
    sweep.data.shade_smooth()
    paper = bpy.data.materials.new("背景纸")
    if not paper.node_tree:
        paper.use_nodes = True
    bsdf = next(m for m in paper.node_tree.nodes if m.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = srgb("#E8E0D2")
    bsdf.inputs["Roughness"].default_value = 0.95
    sweep.data.materials.append(paper)
    scene.collection.objects.unlink(sweep)
    col.objects.link(sweep)

    for name, position, target, size, power, colour in (
            ("主光", (-760, -640, 860), (0, 0, 50), 420, 1.2e7, (1.0, 0.975, 0.94)),
            ("补光", (900, -600, 420), (0, 0, 50), 700, 1.5e6, (0.95, 0.975, 1.0)),
            ("轮廓光", (420, 620, 560), (0, 0, 60), 420, 3.0e6, (1.0, 0.98, 0.95)),
            ("背景光", (0, 250, 1100), (0, 900, 300), 900, 5.0e6, (1.0, 0.98, 0.95))):
        light = bpy.data.lights.new(name, "AREA")
        light.size, light.energy, light.color = size, power, colour
        obj = bpy.data.objects.new(name, light)
        aim(obj, position, target)
        col.objects.link(obj)

    world = bpy.data.worlds.new("环境光")
    if not world.node_tree:
        world.use_nodes = True
    sky = next(m for m in world.node_tree.nodes if m.type == "BACKGROUND")
    sky.inputs["Color"].default_value, sky.inputs["Strength"].default_value = (1.0, 0.98, 0.96, 1), 0.32
    scene.world = world

    lens = bpy.data.cameras.new("相机")
    lens.clip_start, lens.clip_end = 10, 10000
    camera = bpy.data.objects.new("相机", lens)
    col.objects.link(camera)
    scene.camera = camera
    position, target, lens.lens, _ = VIEWS["主图"]
    aim(camera, position, target)

    render = scene.render
    render.engine = "CYCLES"
    render.resolution_x = render.resolution_y = 1600
    render.image_settings.file_format, render.image_settings.quality = "JPEG", 93
    scene.cycles.samples, scene.cycles.use_denoising = 96, True
    scene.view_settings.view_transform = "Khronos PBR Neutral"        # keeps the filament colours as they are


def set_viewports():
    """What the file shows when it is opened: the figure in its colours, close enough to orbit around."""
    layers = bpy.context.view_layer.layer_collection.children
    layers["参考图（5.5 的三视图）"].hide_viewport = True
    layers["摄影棚"].hide_viewport = True                  # still there for F12
    position, target = Vector((-190, -420, 250)), Vector((0, 0, 55))
    for screen in bpy.data.screens:
        for space in (area.spaces.active for area in screen.areas if area.type == "VIEW_3D"):
            space.clip_start, space.clip_end = 1, 10000
            space.shading.color_type = "MATERIAL"
            space.overlay.grid_scale = 10
            space.region_3d.view_perspective = "PERSP"
            space.region_3d.view_location = target
            space.region_3d.view_rotation = (target - position).to_track_quat("-Z", "Y")
            space.region_3d.view_distance = 280


def preview(scene, folder, names=VIEWS):
    folder.mkdir(parents=True, exist_ok=True)
    bubble = bpy.data.collections["本体"]
    for name in names:
        position, target, scene.camera.data.lens, lift = VIEWS[name]
        aim(scene.camera, position, target)
        bubble.hide_render = lift is None
        for obj in bubble.objects:
            obj.location.z = lift or 0
        scene.render.filepath = str(folder / f"{name}.jpg")
        bpy.ops.render.render(write_still=True)


# ================================================================ export
def triangles(obj):
    mesh = obj.data
    mesh.calc_loop_triangles()
    v = np.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", v)
    t = np.empty(len(mesh.loop_triangles) * 3, int)
    mesh.loop_triangles.foreach_get("vertices", t)
    t = t.reshape(-1, 3)
    # two n-gons that share two edges in a row can both be split across the same diagonal: a zero-volume fin
    _, group, count = np.unique(np.sort(t, 1), axis=0, return_inverse=True, return_counts=True)
    return v.reshape(-1, 3), t[count[group.ravel()] == 1]


def write_stl(path, v, t):
    tri = v[t].astype("<f4")
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-12)
    rec = np.zeros(len(t), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = n, tri
    with open(path, "wb") as f:
        f.write(b"huixin".ljust(80, b"\0") + struct.pack("<I", len(t)) + rec.tobytes())


def write_3mf(path, title, parts, settings):
    """A Bambu Studio project: one object made of one part per colour, each with its filament number.

    Bambu Studio only reads filament numbers from its own project files, and a project needs a full set of printer,
    process and filament settings. Those in 源文件/切片设置/ were saved by Bambu Studio 2.9 (A1, 0.4 mm nozzle, 0.16 mm
    layers, one PLA Matte per colour), then edited in two places: the prime tower stands further from the edge of the
    plate, and raft_first_layer_expansion is left out, because OrcaSlicer reports Bambu Studio's -1 as an error.
    OrcaSlicer opens the same file.
    """
    settings = json.loads(settings.read_text(encoding="utf-8"))
    if settings["filament_colour"] != [COLOURS[k][1].upper() for k, _, _ in parts]:
        raise RuntimeError(f"{title}: the slicer settings list other colours")
    version = settings["version"]
    bed = np.array([[float(c) for c in corner.split("x")] for corner in settings["printable_area"]])
    middle = "%g %g" % tuple((bed.min(0) + bed.max(0)) / 2)
    lo = np.min([v.min(0) for _, v, _ in parts], 0)
    hi = np.max([v.max(0) for _, v, _ in parts], 0)
    shift = np.array([-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]])
    objects, components, config = [], [], []
    for i, (key, v, t) in enumerate(parts, 1):
        vs = "".join('<vertex x="%.4f" y="%.4f" z="%.4f"/>' % tuple(p) for p in v + shift)
        ts = "".join('<triangle v1="%d" v2="%d" v3="%d"/>' % tuple(f) for f in t)
        objects.append(f'<object id="{i}" type="model" name="{COLOURS[key][0]}">'
                       f'<mesh><vertices>{vs}</vertices><triangles>{ts}</triangles></mesh></object>')
        components.append(f'<component objectid="{i}"/>')
        config.append(f'<part id="{i}" subtype="normal_part"><metadata key="name" value="{COLOURS[key][0]}"/>'
                      f'<metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>'
                      f'<metadata key="extruder" value="{i}"/></part>')
    top = len(parts) + 1
    model = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="zh-CN" '
             f'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">'
             f'<metadata name="Application">BambuStudio-{version}</metadata><metadata name="BambuStudio:3mfVersion">1</metadata>'
             f'<metadata name="Title">{title}</metadata><resources>{"".join(objects)}'
             f'<object id="{top}" type="model" name="{title}"><components>{"".join(components)}</components></object></resources>'
             f'<build><item objectid="{top}" transform="1 0 0 0 1 0 0 0 1 {middle} 0" printable="1"/></build></model>')
    config = (f'<?xml version="1.0" encoding="UTF-8"?>\n<config><object id="{top}"><metadata key="name" value="{title}"/>'
              f'<metadata key="extruder" value="1"/>{"".join(config)}</object>'
              f'<plate><metadata key="plater_id" value="1"/><metadata key="plater_name" value=""/><metadata key="locked" value="false"/>'
              f'<model_instance><metadata key="object_id" value="{top}"/><metadata key="instance_id" value="0"/>'
              f'<metadata key="identify_id" value="1"/></model_instance></plate></config>')
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                               '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
                               '<Default Extension="config" ContentType="application/octet-stream"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       '<Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
        "3D/3dmodel.model": model,
        "Metadata/model_settings.config": config,
        "Metadata/project_settings.config": json.dumps(settings, ensure_ascii=False, indent=4),
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, text in files.items():
            z.writestr(name, text)


# ================================================================ main
def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else ([] if bpy.app.background and "blender" in sys.argv[0].lower() else sys.argv[1:])
    ap = argparse.ArgumentParser()
    ap.add_argument("--voxel", type=float, default=0.5, help="grid size of the bubble in mm")
    ap.add_argument("--preview", action="store_true", help="render the pictures in 预览图/ as well")
    ap.add_argument("--out", type=Path, default=ROOT)
    args = ap.parse_args(argv)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.name = "回信"
    scene.unit_settings.system, scene.unit_settings.scale_length = "METRIC", 0.001
    scene.unit_settings.length_unit = "MILLIMETERS"

    fig = Figure()
    materials = {k: make_material(k) for k in COLOURS}
    pieces = {"本体": build_bubble(fig, args.voxel), "底座": build_base()}

    printed = args.out / "打印文件"
    (printed / "STL").mkdir(parents=True, exist_ok=True)
    (args.out / "Blender").mkdir(parents=True, exist_ok=True)
    for piece, by_colour in pieces.items():
        col = bpy.data.collections.new(piece)
        scene.collection.children.link(col)
        parts = []
        for key, objs in by_colour.items():
            name = f"{piece} {COLOURS[key][0]}"
            obj = join(name, objs)
            drop_slivers(obj)
            obj.data.name = name
            obj.data.materials.append(materials[key])
            scene.collection.objects.unlink(obj)
            col.objects.link(obj)
            v, t = triangles(obj)
            parts.append((key, v, t))
            write_stl(printed / "STL" / f"{piece}-{COLOURS[key][0]}.stl", v, t)
            shade(obj, fig if key == "terracotta" else None)
        write_3mf(printed / f"回信-{piece}-{len(parts)}色.3mf", f"回信 {piece}", parts, HERE / "切片设置" / f"{piece}.json")
        print(piece, {COLOURS[k][0]: len(t) for k, _, t in parts}, "triangles", flush=True)

    refs = bpy.data.collections.new("参考图（5.5 的三视图）")
    scene.collection.children.link(refs)
    reference_images(refs)
    studio(scene)
    set_viewports()
    blend = (args.out / "Blender" / "回信.blend").resolve()
    blend.unlink(missing_ok=True)                         # or Blender keeps the old one as 回信.blend1
    bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
    if args.preview:
        preview(scene, args.out.resolve() / "预览图")


if __name__ == "__main__":
    main()
