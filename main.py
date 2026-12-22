#!/usr/bin/env python3
"""Zero-G Slurp: a corgi astronaut eating ramen, drawn with pure stdlib.

The whole picture is rasterised by hand (supersampled 2x, then box
downscaled) and written as a 1024x1024 PNG, so the entry reproduces
anywhere Python 3 runs - no Pillow, no fonts, no network.
"""
import math
import os
import random
import struct
import zlib

W = H = 1024
SS = 2                      # supersampling factor
DW, DH = W * SS, H * SS


def C(hexstr):
    h = hexstr.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


class Canvas:
    def __init__(self):
        self.px = bytearray(DW * DH * 3)
        self.clip = None    # (cx, cy, r) in logical coords, or None

    # -- low level -----------------------------------------------------
    def blend(self, x, y, color, alpha):
        if x < 0 or y < 0 or x >= DW or y >= DH:
            return
        if self.clip is not None:
            cx, cy, r = self.clip
            dx, dy = x / SS - cx, y / SS - cy
            if dx * dx + dy * dy > r * r:
                return
        i = (y * DW + x) * 3
        if alpha >= 1.0:
            self.px[i], self.px[i + 1], self.px[i + 2] = color
        else:
            a = alpha
            self.px[i] = int(self.px[i] * (1 - a) + color[0] * a)
            self.px[i + 1] = int(self.px[i + 1] * (1 - a) + color[1] * a)
            self.px[i + 2] = int(self.px[i + 2] * (1 - a) + color[2] * a)

    def gradient(self, top, bottom):
        for y in range(DH):
            t = y / (DH - 1)
            col = tuple(int(top[k] + (bottom[k] - top[k]) * t) for k in range(3))
            row = bytes(col) * DW
            self.px[y * DW * 3:(y + 1) * DW * 3] = row

    # -- shapes (logical 1024-space coords) ----------------------------
    def row_span(self, y, xa, xb, color, alpha):
        """Fill device row y between logical xa..xb (scanline fast path)."""
        if y < 0 or y >= DH:
            return
        if self.clip is not None:
            cx, cy, r = self.clip
            dy = y / SS - cy
            if abs(dy) > r:
                return
            half = math.sqrt(r * r - dy * dy)
            xa, xb = max(xa, cx - half), min(xb, cx + half)
        x0 = max(0, int(xa * SS))
        x1 = min(DW - 1, int(xb * SS))
        if x1 < x0:
            return
        if alpha >= 1.0:
            i0 = (y * DW + x0) * 3
            self.px[i0:i0 + (x1 - x0 + 1) * 3] = bytes(color) * (x1 - x0 + 1)
        else:
            # inline alpha blend: this is the hot path (light pools,
            # glass, shading), a blend() call per pixel is too slow
            px = self.px
            ia = 1.0 - alpha
            cr, cg, cb = color[0] * alpha, color[1] * alpha, color[2] * alpha
            i = (y * DW + x0) * 3
            for _ in range(x0, x1 + 1):
                px[i] = int(px[i] * ia + cr)
                px[i + 1] = int(px[i + 1] * ia + cg)
                px[i + 2] = int(px[i + 2] * ia + cb)
                i += 3

    def ellipse(self, cx, cy, rx, ry, color, alpha=1.0, rot=0.0):
        th = math.radians(rot)
        ct, st = math.cos(th), math.sin(th)
        # u=(lx*ct+ly*st)/rx, v=(-lx*st+ly*ct)/ry, u^2+v^2<=1
        # => A*lx^2 + B*lx + C <= 0 per scanline
        a = (ct / rx) ** 2 + (st / ry) ** 2
        ext = max(rx, ry) + 2
        y0, y1 = int((cy - ext) * SS), int((cy + ext) * SS)
        for y in range(y0, y1 + 1):
            ly = y / SS - cy
            b = 2 * ly * ct * st * (1 / rx ** 2 - 1 / ry ** 2)
            c = (ly * st / rx) ** 2 + (ly * ct / ry) ** 2 - 1.0
            disc = b * b - 4 * a * c
            if disc < 0:
                continue
            root = math.sqrt(disc)
            self.row_span(y, cx + (-b - root) / (2 * a),
                          cx + (-b + root) / (2 * a), color, alpha)

    def circle(self, cx, cy, r, color, alpha=1.0):
        self.ellipse(cx, cy, r, r, color, alpha)

    def poly(self, pts, color, alpha=1.0):
        ys = [p[1] for p in pts]
        y0, y1 = int(min(ys) * SS), int(max(ys) * SS)
        n = len(pts)
        for y in range(y0, y1 + 1):
            ly = y / SS
            nodes = []
            for i in range(n):
                x_a, y_a = pts[i]
                x_b, y_b = pts[(i + 1) % n]
                if (y_a <= ly < y_b) or (y_b <= ly < y_a):
                    nodes.append(x_a + (ly - y_a) / (y_b - y_a) * (x_b - x_a))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self.row_span(y, nodes[i], nodes[i + 1], color, alpha)

    def capsule(self, x1, y1, x2, y2, width, color, alpha=1.0):
        r = width / 2.0
        if alpha >= 1.0:
            # stamp scanline circles along the segment: same silhouette,
            # far cheaper than a per-pixel distance test over the bbox
            dist = math.hypot(x2 - x1, y2 - y1)
            steps = max(1, int(dist / max(1.5, width * 0.30)))
            for s in range(steps + 1):
                t = s / steps
                self.circle(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, r, color)
            return
        x0 = int((min(x1, x2) - r - 2) * SS)
        x1d = int((max(x1, x2) + r + 2) * SS)
        y0 = int((min(y1, y2) - r - 2) * SS)
        y1d = int((max(y1, y2) + r + 2) * SS)
        dx, dy = x2 - x1, y2 - y1
        seg = dx * dx + dy * dy or 1.0
        for y in range(y0, y1d + 1):
            ly = y / SS
            for x in range(x0, x1d + 1):
                lx = x / SS
                t = max(0.0, min(1.0, ((lx - x1) * dx + (ly - y1) * dy) / seg))
                ex, ey = lx - (x1 + t * dx), ly - (y1 + t * dy)
                if ex * ex + ey * ey <= r * r:
                    self.blend(x, y, color, alpha)

    def curve(self, pts, width, color, alpha=1.0):
        """Smooth polyline through pts (Catmull-Rom), round joints."""
        if len(pts) < 3:
            self.capsule(pts[0][0], pts[0][1], pts[-1][0], pts[-1][1],
                         width, color, alpha)
            return
        ext = [pts[0]] + list(pts) + [pts[-1]]
        prev = None
        for i in range(len(ext) - 3):
            p0, p1, p2, p3 = ext[i:i + 4]
            steps = 24
            for s in range(steps + 1):
                t = s / steps
                t2, t3 = t * t, t * t * t
                x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t +
                           (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                           (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
                y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t +
                           (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                           (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
                if prev is not None:
                    self.capsule(prev[0], prev[1], x, y, width, color, alpha)
                prev = (x, y)

    def arc(self, cx, cy, r, a0, a1, width, color, alpha=1.0, ry=None):
        steps = max(12, int(abs(a1 - a0) / 4))
        prev = None
        for s in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * s / steps)
            x = cx + r * math.cos(a)
            y = cy + (ry if ry is not None else r) * math.sin(a)
            if prev is not None:
                self.capsule(prev[0], prev[1], x, y, width, color, alpha)
            prev = (x, y)

    def rrect(self, x, y, w, h, r, color, alpha=1.0):
        cx, cy = x + w / 2, y + h / 2
        hx, hy = w / 2 - r, h / 2 - r
        y0, y1 = int(y * SS), int((y + h) * SS)
        for yy in range(y0, y1 + 1):
            qy = max(abs(yy / SS - cy) - hy, 0.0)
            if qy > r:
                continue
            half = hx + math.sqrt(r * r - qy * qy)
            self.row_span(yy, cx - half, cx + half, color, alpha)

    def sparkle(self, cx, cy, r, color, alpha=1.0):
        self.poly([(cx, cy - r), (cx + r * 0.22, cy - r * 0.22),
                   (cx + r, cy), (cx + r * 0.22, cy + r * 0.22),
                   (cx, cy + r), (cx - r * 0.22, cy + r * 0.22),
                   (cx - r, cy), (cx - r * 0.22, cy - r * 0.22)], color, alpha)


# 5x7 bitmap glyphs for the few words the picture needs.
FONT = {
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "C": [".####", "#....", "#....", "#....", "#....", "#....", ".####"],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "G": [".####", "#....", "#....", "#.###", "#...#", "#...#", ".###."],
    "I": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "#####"],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "M": ["#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"],
    "N": ["#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"],
    "O": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "S": [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "Z": ["#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"],
    "0": [".###.", "#..##", "#.#.#", "##..#", "#...#", "#...#", ".###."],
    "1": ["..#..", ".##..", "..#..", "..#..", "..#..", "..#..", "#####"],
    ":": [".....", "..#..", "..#..", ".....", "..#..", "..#..", "....."],
    "!": ["..#..", "..#..", "..#..", "..#..", "..#..", ".....", "..#.."],
    "-": [".....", ".....", ".....", "#####", ".....", ".....", "....."],
    " ": ["....."] * 7,
}


def draw_text(cv, text, cx, y, scale, color, alpha=1.0):
    w = len(text) * 6 * scale - scale
    x = cx - w / 2
    for ch in text:
        glyph = FONT.get(ch, FONT[" "])
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit == "#":
                    cv.rrect(x + gx * scale, y + gy * scale,
                             scale * 1.04, scale * 1.04, scale * 0.18,
                             color, alpha)
        x += 6 * scale


# palette
INK = C("#26304a")
WALL_T, WALL_B = C("#1d3a5f"), C("#101d33")
PANEL = C("#2a4a73")
STEEL, STEEL_D = C("#b9c6d4"), C("#7e90a6")
SUIT, SUIT_SH = C("#f4f6f8"), C("#ccd6e2")
ORANGE, ORANGE_D = C("#e8944a"), C("#c96f2e")
CREAM = C("#fff3e0")
PINK = C("#f6a8b8")
NOODLE, NOODLE_D = C("#ffd873"), C("#e0a83e")
RED = C("#d64541")
TEAL = C("#37b8a5")


def draw():
    cv = Canvas()
    rng = random.Random(20261223)
    cv.gradient(WALL_T, WALL_B)

    # cabin wall panels, seams, rivets, warm light pools
    for x in (128, 384, 640, 896):
        cv.capsule(x, 0, x, 1024, 3, PANEL, 0.55)
    for y in (256, 768):
        cv.capsule(0, y, 1024, y, 3, PANEL, 0.45)
    for x in range(64, 1024, 128):
        for y in (40, 984):
            cv.circle(x, y, 6, STEEL_D, 0.7)
            cv.circle(x - 2, y - 2, 2, STEEL, 0.8)
    cv.ellipse(300, 210, 420, 300, C("#ffd9a0"), 0.10)
    cv.ellipse(850, 880, 380, 260, C("#6fd3ff"), 0.08)

    # ---- porthole window with Earth --------------------------------
    wx, wy, wr = 752, 308, 252
    cv.circle(wx + 10, wy + 16, wr + 34, C("#0a1424"), 0.55)     # shadow
    cv.clip = (wx, wy, wr)
    cv.circle(wx, wy, wr, C("#050b1c"))
    for _ in range(130):                                          # stars
        a = rng.uniform(0, 2 * math.pi)
        rr = wr * math.sqrt(rng.uniform(0, 1))
        sx, sy = wx + rr * math.cos(a), wy + rr * math.sin(a)
        cv.circle(sx, sy, rng.uniform(1.2, 3.2), C("#ffffff"),
                  rng.uniform(0.45, 1.0))
    # Earth rising in the lower half of the window
    ex, ey, er = 800, 560, 330
    cv.circle(ex, ey, er, C("#2e7fd9"))
    cv.ellipse(ex - 120, ey - 190, 210, 130, C("#57b7e8"), 0.55)
    for (gx, gy, grx, gry, rot) in [
            (660, 420, 95, 55, -25), (730, 470, 70, 95, 15),
            (880, 400, 110, 60, 10), (950, 500, 80, 110, -10),
            (790, 560, 60, 40, 30)]:
        cv.ellipse(gx, gy, grx, gry, C("#4caf7d"), 0.95, rot)
        cv.ellipse(gx - 18, gy - 14, grx * 0.55, gry * 0.55,
                   C("#79c98f"), 0.8, rot)
    for (cx0, cy0, ln) in [(620, 380, 150), (760, 330, 190),
                           (900, 450, 160), (700, 520, 130),
                           (860, 580, 180)]:
        cv.capsule(cx0, cy0, cx0 + ln, cy0 - 12, 20, C("#ffffff"), 0.75)
        cv.capsule(cx0 + 30, cy0 + 16, cx0 + ln - 20, cy0 + 6, 14,
                   C("#ffffff"), 0.55)
    cv.ellipse(ex + 190, ey + 60, 260, 330, C("#0b2a52"), 0.38)   # night side
    cv.arc(ex, ey, er - 4, 180, 335, 10, C("#9fe3ff"), 0.9)       # atmosphere
    cv.arc(wx, wy, wr - 26, 115, 205, 16, C("#cfeaff"), 0.20)     # glass sheen
    cv.arc(wx, wy, wr - 58, 128, 178, 8, C("#cfeaff"), 0.16)
    cv.clip = None
    cv.arc(wx, wy, wr + 16, 0, 360, 34, STEEL)
    cv.arc(wx, wy, wr + 16, 20, 160, 34, STEEL_D, 0.55)
    cv.arc(wx, wy, wr - 2, 0, 360, 7, STEEL_D)
    for i in range(12):                                           # bolts
        a = math.radians(i * 30 + 15)
        bx, by = wx + (wr + 16) * math.cos(a), wy + (wr + 16) * math.sin(a)
        cv.circle(bx, by, 9, STEEL_D)
        cv.circle(bx - 3, by - 3, 3.5, C("#e8f0f8"))
    # drifting cabin clutter: juice pouch, taped photo, dust
    cv.curve([(96, 120), (150, 92), (196, 128), (176, 176)], 5, TEAL, 0.8)
    cv.rrect(120, 168, 74, 96, 14, C("#ffb84d"))
    cv.rrect(120, 168, 74, 30, 14, RED)
    cv.capsule(158, 168, 186, 118, 9, C("#fff3e0"))
    cv.circle(157, 224, 17, C("#fff3e0"))
    cv.circle(157, 224, 10, ORANGE)
    cv.rrect(66, 700, 118, 140, 6, C("#f4f6f8"), 0.95)
    cv.rrect(78, 712, 94, 94, 4, C("#9fd8ef"))
    cv.circle(125, 752, 26, ORANGE)                               # tiny dog in photo
    cv.poly([(104, 738), (112, 712), (126, 734)], ORANGE_D)
    cv.poly([(146, 738), (138, 712), (124, 734)], ORANGE_D)
    cv.ellipse(125, 762, 15, 11, CREAM)
    cv.circle(116, 750, 3.4, INK)
    cv.circle(134, 750, 3.4, INK)
    cv.rrect(96, 694, 58, 18, 4, C("#ffe9a8"), 0.85)              # tape
    for _ in range(46):
        cv.circle(rng.uniform(20, 1004), rng.uniform(20, 1004),
                  rng.uniform(1.4, 3.4), C("#cfeaff"), rng.uniform(0.15, 0.5))

    # ---- tether cord curling from the wall --------------------------
    cv.curve([(210, 880), (300, 950), (430, 905), (520, 955),
              (585, 880), (545, 800)], 9, C("#e8b13c"))
    cv.curve([(210, 880), (300, 950), (430, 905), (520, 955),
              (585, 880), (545, 800)], 4, C("#f7d774"))
    cv.circle(210, 880, 15, STEEL_D)
    cv.circle(210, 880, 8, STEEL)

    # ---- the corgi ---------------------------------------------------
    cv.ellipse(420, 560, 300, 320, C("#0a1424"), 0.30)            # soft shadow

    # backpack peeking behind the left shoulder
    cv.rrect(196, 470, 110, 210, 30, C("#d7e1ec"))
    cv.rrect(196, 470, 110, 54, 30, TEAL)
    cv.circle(251, 585, 20, RED)
    cv.circle(251, 585, 11, C("#ffb3ab"))

    # stubby suit legs, splayed mid-kick
    cv.capsule(360, 760, 268, 858, 86, SUIT)
    cv.capsule(360, 760, 268, 858, 86, SUIT_SH, 0.35)
    cv.capsule(500, 770, 596, 846, 86, SUIT)
    cv.ellipse(252, 878, 52, 34, RED, 1.0, -32)                   # boots
    cv.ellipse(616, 862, 52, 34, RED, 1.0, 26)
    cv.ellipse(240, 892, 46, 16, C("#8c2f2c"), 1.0, -32)
    cv.ellipse(630, 876, 46, 16, C("#8c2f2c"), 1.0, 26)
    cv.ellipse(246, 866, 20, 10, C("#ffb3ab"), 0.8, -32)
    cv.ellipse(610, 850, 20, 10, C("#ffb3ab"), 0.8, 26)
    cv.arc(300, 820, 44, 200, 330, 10, TEAL)
    cv.arc(562, 812, 44, 210, 340, 10, TEAL)

    # left arm waving, right arm raised with the chopsticks
    cv.capsule(300, 590, 196, 500, 74, SUIT)
    cv.circle(182, 486, 44, SUIT)                                 # glove
    for a in (-50, -18, 14):
        rad = math.radians(a - 90)
        cv.capsule(182, 486, 182 + 58 * math.cos(rad),
                   486 + 58 * math.sin(rad), 24, SUIT)
    cv.capsule(540, 600, 622, 522, 74, SUIT)
    cv.circle(634, 512, 42, SUIT)

    # round loaf body in its tiny suit
    cv.ellipse(425, 650, 205, 185, SUIT, 1.0, -8)
    cv.ellipse(500, 720, 150, 120, SUIT_SH, 0.45, -8)
    cv.ellipse(385, 640, 118, 128, C("#ffffff"), 0.75, -8)        # belly light
    cv.curve([(425, 500), (418, 620), (428, 760)], 6, STEEL_D, 0.8)  # zipper
    cv.arc(425, 700, 172, 22, 158, 20, RED, 1.0, ry=128)          # belt
    cv.rrect(398, 810, 54, 36, 8, C("#e8b13c"))
    # chest control pack with very important buttons
    cv.rrect(452, 566, 128, 104, 18, C("#d7e1ec"))
    cv.rrect(452, 566, 128, 104, 18, STEEL_D, 0.25)
    cv.rrect(468, 582, 62, 34, 8, C("#12314e"))
    cv.curve([(474, 600), (490, 588), (504, 606), (518, 592)], 4, TEAL)
    for i, col in enumerate([RED, C("#e8b13c"), TEAL]):
        cv.circle(478 + i * 38, 640, 13, col)
        cv.circle(474 + i * 38, 636, 4.5, C("#ffffff"), 0.85)
    cv.circle(315, 585, 30, C("#2e7fd9"))                         # mission patch
    cv.circle(315, 585, 30, C("#ffffff"), 0.0)
    cv.arc(315, 585, 24, 0, 360, 5, C("#ffffff"))
    cv.sparkle(315, 578, 13, C("#ffd873"))
    cv.ellipse(315, 600, 15, 7, C("#4caf7d"))

    # back half of the noodle strand orbiting the helmet (front half
    # is drawn after the face, so the strand truly wraps around)
    ring_back = [(420 + 238 * math.cos(math.radians(a)),
                  400 + 72 * math.sin(math.radians(a))
                  + 24 * math.cos(math.radians(a)))
                 for a in range(180, 361, 18)]
    cv.curve(ring_back, 11, NOODLE_D)
    cv.curve(ring_back, 6.5, NOODLE)

    # ears first, tall and proud inside the helmet
    cv.poly([(300, 330), (322, 168), (398, 272)], ORANGE)
    cv.poly([(540, 330), (518, 168), (442, 272)], ORANGE)
    cv.poly([(322, 300), (334, 206), (376, 272)], PINK)
    cv.poly([(518, 300), (506, 206), (464, 272)], PINK)
    cv.poly([(322, 168), (346, 214), (306, 232)], ORANGE_D)       # ear tips
    cv.poly([(518, 168), (494, 214), (534, 232)], ORANGE_D)

    # head
    cv.ellipse(420, 392, 168, 148, ORANGE)
    cv.ellipse(420, 452, 128, 96, CREAM)                          # muzzle/cheeks
    cv.poly([(392, 268), (448, 268), (436, 392), (404, 392)], CREAM)  # blaze
    cv.ellipse(306, 452, 42, 30, PINK, 0.75)                      # blush
    cv.ellipse(534, 452, 42, 30, PINK, 0.75)
    # blissful closed eyes + brows
    cv.arc(348, 392, 34, 195, 345, 11, INK)
    cv.arc(492, 392, 34, 195, 345, 11, INK)
    cv.arc(348, 348, 36, 205, 320, 8, ORANGE_D)
    cv.arc(492, 348, 36, 220, 335, 8, ORANGE_D)
    # nose and the all-important slurp mouth
    cv.ellipse(420, 438, 30, 21, C("#33303e"))
    cv.ellipse(410, 430, 10, 6, C("#8a8698"))
    cv.ellipse(420, 498, 34, 40, C("#7c2d35"))                    # open mouth
    cv.ellipse(420, 522, 24, 18, PINK)                            # tongue
    cv.rrect(402, 464, 36, 14, 6, C("#ffffff"))                   # front teeth
    cv.arc(372, 486, 30, 20, 120, 7, ORANGE_D, 0.7)               # smile creases
    cv.arc(468, 486, 30, 60, 160, 7, ORANGE_D, 0.7)

    # helmet bubble over the head
    cv.circle(420, 382, 196, C("#bfe6ff"), 0.16)
    cv.arc(420, 382, 196, 0, 360, 15, C("#e8f0f8"))
    cv.arc(420, 382, 196, 25, 150, 15, STEEL_D, 0.6)
    cv.arc(420, 382, 168, 150, 225, 13, C("#ffffff"), 0.55)       # glass shine
    cv.arc(420, 382, 150, 168, 205, 7, C("#ffffff"), 0.45)
    cv.circle(232, 430, 17, TEAL)                                 # side lamps
    cv.circle(608, 430, 17, TEAL)
    cv.circle(227, 425, 6, C("#d8fff4"))
    cv.circle(613, 425, 6, C("#d8fff4"))
    cv.capsule(540, 232, 596, 150, 8, STEEL_D)                    # antenna
    cv.circle(602, 142, 15, RED)
    cv.circle(597, 137, 5, C("#ffb3ab"))

    # ---- ramen cup, floating free ------------------------------------
    cv.ellipse(742, 806, 150, 34, C("#0a1424"), 0.30)
    cv.poly([(640, 676), (846, 676), (812, 838), (674, 838)], RED)
    cv.poly([(640, 676), (846, 676), (838, 736), (648, 736)], C("#f4f6f8"))
    cv.poly([(674, 838), (812, 838), (806, 806), (680, 806)], C("#a8322f"))
    cv.ellipse(743, 676, 108, 34, C("#f4f6f8"))                   # rim
    cv.ellipse(743, 676, 94, 27, C("#e8873a"))                    # broth
    for i in range(5):                                            # noodle swirls
        cv.arc(690 + i * 27, 672 + (i % 2) * 9, 15, 0, 300, 7, NOODLE)
    cv.circle(700, 668, 11, C("#4caf7d"))
    cv.circle(786, 682, 11, C("#4caf7d"))
    draw_text(cv, "RAMEN", 743, 752, 5.2, C("#ffffff"))
    cv.sparkle(676, 782, 12, C("#ffd873"))
    cv.sparkle(812, 782, 12, C("#ffd873"))

    # chopsticks from the raised glove toward the mouth, ends poking
    # out past the glove so they read at a glance
    cv.capsule(712, 562, 468, 452, 14, C("#7c4a26"))
    cv.capsule(700, 596, 460, 488, 14, C("#96602f"))
    cv.capsule(712, 562, 468, 452, 5, C("#c98d54"))
    cv.circle(634, 512, 40, SUIT)                                 # glove over sticks
    cv.arc(634, 512, 40, 300, 90, 9, SUIT_SH)
    for a in (-30, 5, 40):
        rad = math.radians(a)
        cv.capsule(634, 512, 634 + 52 * math.cos(rad),
                   512 + 52 * math.sin(rad), 22, SUIT)

    # noodles: escaping the cup, looping in zero-G, into the mouth
    strands = [
        [(700, 664), (640, 600), (560, 560), (500, 505), (452, 500), (426, 498)],
        [(730, 660), (676, 586), (588, 540), (516, 486), (458, 488), (428, 494)],
        [(762, 662), (716, 600), (630, 566), (540, 520), (470, 516), (432, 506)],
        [(688, 672), (612, 632), (548, 600), (496, 548), (452, 528), (430, 512)],
    ]
    for pts in strands:
        cv.curve(pts, 13, NOODLE_D)
    for pts in strands:
        cv.curve(pts, 8, NOODLE)
    # front half of the heroic helmet-orbiting strand
    ring_front = [(420 + 238 * math.cos(math.radians(a)),
                   400 + 72 * math.sin(math.radians(a))
                   + 24 * math.cos(math.radians(a)))
                  for a in range(0, 181, 18)]
    cv.curve(ring_front, 11, NOODLE_D)
    cv.curve(ring_front, 6.5, NOODLE)

    # floating toppings that got away
    cv.ellipse(872, 620, 40, 30, C("#ffffff"), 1.0, -24)          # egg half
    cv.circle(872, 620, 16, C("#ffb84d"))
    cv.circle(866, 614, 5.5, C("#ffe1a8"))
    cv.circle(150, 330, 34, C("#ffffff"))                         # narutomaki
    cv.arc(150, 330, 22, 0, 330, 8, PINK)
    cv.arc(150, 330, 11, 40, 380, 7, C("#ef7d9b"))
    for (dx, dy, dr) in [(596, 640, 13), (640, 700, 10), (560, 700, 8),
                         (880, 730, 11), (920, 660, 8), (520, 420, 9)]:
        cv.circle(dx, dy, dr, C("#ffb84d"), 0.85)                 # broth orbs
        cv.circle(dx - dr * 0.35, dy - dr * 0.35, dr * 0.32,
                  C("#ffffff"), 0.9)
    for (sx, sy, sr) in [(120, 520, 20), (930, 180, 24), (880, 880, 20),
                         (250, 110, 16), (960, 470, 16)]:
        cv.sparkle(sx, sy, sr, C("#ffd873"), 0.9)

    # caption plaque
    cv.rrect(40, 898, 524, 90, 18, C("#0e2238"), 0.92)
    cv.rrect(40, 898, 524, 90, 18, TEAL, 0.18)
    draw_text(cv, "MISSION: SLURP!", 302, 916, 5.0, C("#ffd873"))
    draw_text(cv, "ZERO-G RAMEN", 302, 956, 3.2, C("#9fe3ff"))

    return cv


def encode_png(cv):
    # box downscale SSxSS -> 1024x1024, gentle vignette on the way
    raw = bytearray()
    px = cv.px
    for y in range(H):
        raw.append(0)
        vy = (y - H / 2) / (H / 2)
        for x in range(W):
            vx = (x - W / 2) / (W / 2)
            vig = 1.0 - 0.16 * max(0.0, vx * vx + vy * vy - 0.55)
            r = g = b = 0
            for dy in range(SS):
                base = ((y * SS + dy) * DW + x * SS) * 3
                for dx in range(SS):
                    i = base + dx * 3
                    r += px[i]
                    g += px[i + 1]
                    b += px[i + 2]
            n = SS * SS
            raw += bytes((min(255, int(r / n * vig)),
                          min(255, int(g / n * vig)),
                          min(255, int(b / n * vig))))

    def chunk(tag, data):
        out = struct.pack(">I", len(data)) + tag + data
        return out + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 9)) +
            chunk(b"IEND", b""))


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    data = encode_png(draw())
    # gate self-check: whole PNG, 1024x1024, at most 1 MiB
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    assert struct.unpack(">II", data[16:24]) == (1024, 1024), "wrong size"
    assert len(data) <= 1048576, f"over 1 MiB: {len(data)}"
    path = os.path.join(out_dir, "entry.png")
    with open(path, "wb") as fh:
        fh.write(data)
    print(f"wrote {path}: {len(data)} bytes, {W}x{H}")


if __name__ == "__main__":
    main()
