"""Write 参数.json: the figure's geometry in Blender coordinates (mm), taken from draw_sheet.py."""
import json
import math
import sys

sys.argv = [sys.argv[0], "sheet.svg"]
import draw_sheet as d  # noqa: E402  (re-draws the sheet; harmless)


def wx(x_from_left):
    return round(x_from_left - d.BASE_W / 2, 1)


def wy(y_from_back):
    return round(d.BASE_D / 2 - y_from_back, 1)


PX, PY, PZ = wx(d.FX), wy(d.FYB), d.BASE_H  # tilt pivot in world coordinates


def tail_pt(p):  # tail points are drawn after the tilt, relative to the pivot (x right, z up)
    return [round(PX + p[0], 1), round(PZ + p[1], 1)]


upper = [d.tail_upper[0], (-38.5, 10.0), d.tail_upper[-1]]
FPX_w, FPY_w = wx(d.FPX), wy(d.FPY)

params = {
    "name": "回信",
    "designed_by": "Claude Opus 5.5",
    "date": "2026-12-21",
    "units": "mm",
    "coordinates": "Blender 坐标：X 向右（站在正面看），Y 向后，Z 向上；原点在底座底面中心；手办的正面朝 -Y。"
                   "场景单位建议：Metric，Unit Scale 0.001，Length 选 Millimeters，这样 1 个单位就是 1 mm。",
    "total_height": round(d.BASE_H + max(y for _, y in d.front_sil.exterior.coords), 1),
    "colors": {"terracotta": "#D97757", "paper_cream": "#F3ECDF", "ink": "#2E2A33",
               "pcb_green": "#1F5A3D", "gold": "#C9A44C"},
    "body": {
        "type": "superellipsoid（超椭球）",
        "local_equation": "|x/a|^n + |y/c|^n + |(z-zc)/b|^n = 1；y < 0（正面一侧）时 c = c_front，y > 0（背面一侧）时 c = c_back",
        "a": d.A, "b": d.B, "zc": d.ZC, "n": d.N, "c_front": d.DF, "c_back": d.DBK,
        "local_z_range": [d.ZC - d.B, d.ZC + d.B],
        "steps": [
            "1. 在本体自己的坐标里按方程竖直建好，原点 (0,0,0) 就是倾斜的支点",
            "2. 把物体原点移到 pivot_world",
            "3. 旋转 X 5°（顶部前倾）、Y 8°（顶部歪向观看者右侧），XYZ 欧拉角",
            "4. 用 Z = 14 的平面把底座顶面以下的部分切掉（布尔差集），得到平底",
        ],
        "pivot_world": [PX, PY, PZ],
        "rotation_deg_xyz": [d.LEAN, d.TILT, 0],
        "cut_plane_world_z": d.BASE_H,
        "contact_ellipse_world": {"center": [FPX_w, FPY_w], "size": [round(2 * d.FPW, 1), round(2 * d.FPD, 1)]},
        "color": "terracotta",
    },
    "tail": {
        "frame": "正面投影（XZ 平面），世界坐标，已经包含倾斜；厚度沿 Y 方向，中心在 Y = %s" % PY,
        "tip_circle": {"center": tail_pt(d.TIP), "radius": 3.5},
        "upper_edge_quadratic_bezier": [tail_pt(p) for p in upper],
        "lower_edge": {"from": tail_pt(d.LOW), "to": tail_pt(d.apex), "angle_deg": 45,
                       "note": "从尖端圆的 -45° 切点沿 45° 直线向右上，碰到本体轮廓为止，和本体之间形成 V 形缺口"},
        "thickness": {"root": 30, "tip": 12},
        "color": "terracotta",
    },
    "face": {
        "frame": "本体自己的坐标（倾斜前）：x 向右，z 向上；把图案投影到本体正面",
        "eyes": {"centers": [[-12, 64], [12, 64]], "size_wh": [7, 10], "recess": 1, "color": "ink"},
        "highlights": {"offset_from_eye_center": [-1.3, 2.0], "diameter": 2.5, "color": "paper_cream"},
        "mouth": {"quadratic_bezier": [[-4.5, 55], [0, 51], [4.5, 55]], "line_width": 1.2, "color": "ink"},
    },
    "arms": {
        "frame": "本体自己的坐标（倾斜前）",
        "tube_diameter": 11, "max_protrusion": 8, "underside": "下沿用 45° 斜面过渡到身体",
        "front_view_quadratic_bezier_xz": {"left": [[-37, 45], [-33, 29], [-18, 27]],
                                           "right": [[37, 45], [33, 29], [18, 27]]},
        "side_view_quadratic_bezier_yz": [[-4, 46], [-16, 33], [-26, 27]],
        "color": "terracotta",
    },
    "note": {
        "frame": "本体自己的坐标（倾斜前），贴在本体正面",
        "size": [34, 24, 4], "center_xz": [0, 26], "in_plane_rotation_deg": 6,
        "fold": "折边在上；离上边 1.8 mm 有一道浅色折线",
        "ink_lines": {"start_x": -11, "width": 1, "color": "ink", "relative_to": "纸条中心",
                      "rows": [{"y": 3.5, "length": 18}, {"y": -1.0, "length": 22}, {"y": -5.5, "length": 14}]},
        "color": "paper_cream",
    },
    "base": {
        "size": [d.BASE_W, d.BASE_D, d.BASE_H], "bottom_center": [0, 0, 0],
        "plan_corner_radius": 6, "top_edge_fillet": 1, "color": "pcb_green",
        "front_text": {"text": "版本会换，你做出来的东西会留下", "face": "前面（Y = -50）", "center": [0, -50, 7],
                       "char_height": 7, "font": "粗黑体，例如思源黑体 Heavy", "color": "paper_cream"},
        "back_text": {"text": "Opus 5.5 · 2026.10–2026.12", "face": "后面（Y = 50）", "center": [0, 50, 7],
                      "char_height": 5, "color": "paper_cream"},
        "mounting_holes": {"centers": [[-63, -43], [63, -43], [-63, 43], [63, 43]],
                           "ring_outer_d": 7, "ring_inner_d": 3.4, "center_recess": 1.5, "color": "gold"},
        "mcu_footprint_dnp": {"center": [wx(30), wy(80)], "outline": [14, 14], "outline_line_width": 0.8,
                              "pads_per_side": 4, "pad_pitch": 3, "pad_size": [1.2, 3], "pad_center_offset": 8.5,
                              "labels": {"MCU": "方框左上方", "DNP": "方框下方", "char_height": 4},
                              "note": "框内空着：这里本该放单片机，但这块板子没有"},
        "u1_lm358": {"center": [wx(49), wy(81)], "body": [10.4, 6.5], "body_raised": 2, "body_color": "ink",
                     "pads": {"columns_x": [-3.9, -1.3, 1.3, 3.9], "rows_y": [4.6, -4.6], "size": [1.4, 2.2], "color": "gold"},
                     "marking": {"text": "LM358", "char_height": 3, "color": "paper_cream"},
                     "silkscreen": {"text": "U1", "position": "本体右边", "char_height": 4}},
        "traces": {"width": 1.6, "raised": 0.6, "color": "gold",
                   "polylines": [[[wx(45.1), wy(75.6)], [wx(45.1), wy(58)]],
                                 [[wx(47.7), wy(75.6)], [wx(47.7), wy(71)], [wx(52.7), wy(66)], [wx(52.7), wy(56)]],
                                 [[wx(50.3), wy(75.6)], [wx(50.3), wy(73)], [wx(58.3), wy(65)], [wx(58.3), wy(56)]],
                                 [[wx(42), wy(22)], [wx(42), wy(3.5)]],
                                 [[wx(48), wy(22)], [wx(48), wy(3.5)]]],
                   "edge_pads": {"centers": [[wx(42), wy(3)], [wx(48), wy(3)]], "size": [2.8, 4.5]}},
        "vias": {"centers": [[wx(64), wy(86)], [wx(36), wy(12)]], "outer_d": 2.6, "inner_d": 1.2, "color": "gold"},
        "tyre_tracks": {"note": "两条胎纹各沿一条二次贝塞尔中心线，从前边走到后边",
                        "centerlines_quadratic_bezier": [[[wx(104), wy(100)], [wx(119), wy(50)], [wx(106), wy(0)]],
                                                         [[wx(120), wy(100)], [wx(135), wy(50)], [wx(122), wy(0)]]],
                        "tread_block": {"across": 6, "along": 1.2, "pitch": 3, "depth": 0.6}},
        "ipa_text": {"text": "/θæŋk ju/", "center": [wx(80), wy(93)], "char_height": 4,
                     "font": "带 IPA 字符的字体，例如 DejaVu Sans", "color": "paper_cream"},
        "pegs": {"centers": [[round(FPX_w - 15, 1), FPY_w], [round(FPX_w + 15, 1), FPY_w]], "diameter": 6, "height": 7,
                 "matching_holes_in_body": {"diameter": 6.3, "depth": 8}},
    },
}
with open("参数.json", "w", encoding="utf-8") as f:
    json.dump(params, f, ensure_ascii=False, indent=2)
print(json.dumps({k: params[k] for k in ("total_height",)}, ensure_ascii=False))
print("pivot", params["body"]["pivot_world"], "contact", params["body"]["contact_ellipse_world"])
print("tail", params["tail"]["tip_circle"], params["tail"]["upper_edge_quadratic_bezier"], params["tail"]["lower_edge"]["from"], params["tail"]["lower_edge"]["to"])
print("pegs", params["base"]["pegs"]["centers"], "mcu", params["base"]["mcu_footprint_dnp"]["center"], "u1", params["base"]["u1_lm358"]["center"], "ipa", params["base"]["ipa_text"]["center"])
