#!/usr/bin/env python3
"""The 'Luzes' e-ink screen (800x480, pure 1-bit): floorplan, climate, clock, one key per light.

Ported from the mockup in home-assistant-planta/eink/floorplan_eink.py; keep the two in step
when the layout changes (the HA 'eink' dashboard is generated from the mockup).

Design system: ~/00_tmp/eink_lichess_hlss/docs/INTERFACE_DESIGN.md (golden-age B/W Mac:
Chicago/Geneva, 2-px boxes with hard shadow, Bayer dither instead of gray, pt-BR copy).
Button grid: 8 cells with 6-px gaps, top strip y 4..48, footer y 430..474 (same math as
PilEngine._btn_cell), so each key-cap sits over its physical button.

Mapping rule (the whole point of the screen): the 8 bottom buttons drive the 8 lights, and
buttons are numbered in the order the lights appear left -> right on the plan. Every light has
a numbered badge on the plan; its key-cap repeats the same badge, plus a mini-map with the
light drawn on it.

Geometry comes from assets/apto.json (copy of home-assistant-planta/sh3d/apto.json) (cm, +x = north, +y = east). The plan is drawn with
north to the right, i.e. screen x = plan x, screen y = plan y (same as the architect's sheet).
"""
from __future__ import annotations

import json
import math
from collections.abc import Collection
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ASSETS = Path(__file__).resolve().parent / "assets"
APTO = json.loads((ASSETS / "apto.json").read_text(encoding="utf-8"))
FONTS = ASSETS / "fonts"

W, H = 800, 480
WHITE, BLACK = 255, 0
BTN_N, BTN_GAP = 8, 6
TOP_Y = (4, 48)
FOOT_Y = (430, 474)

# ---------------------------------------------------------------- lights / buttons
# key: name in apto.json lights; label on key-cap (<= 2 lines); badge position (plan cm, may be
# nudged off the fixture so badges read strictly left->right); kind of glyph on the plan.
LIGHTS = {
    "Cozinha":       {"label": "Cozinha",        "badge": (274, 336)},
    "Spots":         {"label": "Spots",          "badge": (406, 520)},
    "HomeIsa":       {"label": "Isa",            "badge": (455, 840)},
    "Sala Fraca":    {"label": "Fraca",    "badge": (493, 150)},
    "Sala Forte":    {"label": "Forte",    "badge": (609, 420)},
    "Quarto":        {"label": "Quarto",         "badge": (790, 790)},
    "HomeGui":       {"label": "Gui",            "badge": (872, 440)},
    "Churrasqueira": {"label": "Churras", "badge": (960, 175)},
}
ORDER = sorted(LIGHTS, key=lambda n: LIGHTS[n]["badge"][0])   # -> BTN_1..BTN_8
FIXTURES = {l["name"]: l for l in APTO["lights"]}

ROOM_LABEL = {"cozinha": "Cozinha", "estar": "Estar", "salatv": "Sala", "churras": "Churrasqueira",
              "homegui": "Gui", "isa": "Isa", "quarto": "Quarto", "hall": "Entrada",
              "lavabo": "", "areasv": "", "bwc": "", "bwcs": "", "circ": ""}
WET = {"lavabo", "areasv", "bwc", "bwcs"}
DECK = {"churras"}

# default footprints (w, d cm) for catalog pieces stored without a size
FOOTPRINT = {"eTeks#sofa2": (190, 90), "eTeks#table": (140, 80), "eTeks#chair2": (44, 48), "eTeks#sink": (100, 60),
             "eTeks#cooker": (60, 60), "eTeks#clothesWasher": (60, 60), "eTeks#toiletUnit": (40, 65),
             "eTeks#washbasin": (50, 40), "eTeks#bed140x190": (150, 205), "eTeks#bedsideTable": (42, 40),
             "eTeks#plant": (40, 40)}
SKIP_FURN = {"eTeks#hood", "eTeks#kitchenUpperCabinet", "eTeks#oven", "eTeks#plant"}


# ---------------------------------------------------------------- 1-bit helpers
_BAYER8 = [[0, 32, 8, 40, 2, 34, 10, 42], [48, 16, 56, 24, 50, 18, 58, 26],
           [12, 44, 4, 36, 14, 46, 6, 38], [60, 28, 52, 20, 62, 30, 54, 22],
           [3, 35, 11, 43, 1, 33, 9, 41], [51, 19, 59, 27, 49, 17, 57, 25],
           [15, 47, 7, 39, 13, 45, 5, 37], [63, 31, 55, 23, 61, 29, 53, 21]]


def mesh(level: int, size=(W, H)) -> Image.Image:
    """Screen-aligned Bayer dot-mesh of a gray level (0 black .. 255 white), pure 0/255."""
    w, h = size
    rows = []
    for y in range(h):
        r = _BAYER8[y & 7]
        rows.append(bytes(WHITE if level > (r[x & 7] + .5) / 64 * 255 else BLACK for x in range(w)))
    return Image.frombytes("L", size, b"".join(rows))


@lru_cache(maxsize=None)
def pattern(kind: str, size=(W, H)) -> Image.Image:
    """Deterministic textures: 'tile' (6-px dotted grid), 'deck' (boards), 'gray' (50% checker)."""
    w, h = size
    im = Image.new("L", size, WHITE)
    px = im.load()
    for y in range(h):
        for x in range(w):
            if kind == "tile" and (x % 6 == 0 and y % 2 == 0 or y % 6 == 0 and x % 2 == 0):
                px[x, y] = BLACK
            elif kind == "deck" and y % 4 == 0 and (x + (y // 4) * 13) % 31 != 0:
                px[x, y] = BLACK
            elif kind == "gray" and (x + y) & 1:
                px[x, y] = BLACK
    return im


def paste_masked(img, src, polygon):
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).polygon(polygon, fill=255)
    img.paste(src, (0, 0), m)


def cell(i: int) -> tuple[int, int]:
    bw = (W - BTN_GAP * (BTN_N + 1)) / BTN_N
    x0 = BTN_GAP + i * (bw + BTN_GAP)
    return round(x0), round(x0 + bw)


# ---------------------------------------------------------------- fonts
def _font(name, size=None):
    p = FONTS / name
    return ImageFont.load(str(p)) if name.endswith(".pil") else ImageFont.truetype(str(p), size)


F_TITLE = _font("ChicagoFLF.ttf", 20)
F_BIG = _font("ChicagoFLF.ttf", 34)
F_CLOCK = _font("ChicagoFLF.ttf", 52)
F_NUM = _font("ChicagoFLF.ttf", 14)
F_BODY = _font("Geneva_15.pil")
F_SMALL = _font("Geneva_12.pil")


def text_c(d, xy, s, f, fill=BLACK, anchor="mm"):
    """Centered text that works for bitmap .pil fonts too (they ignore anchor)."""
    x, y = xy
    lines = s.split("\n")
    hs = [d.textbbox((0, 0), ln, font=f) for ln in lines]
    lh = max(b[3] - b[1] for b in hs) + 2
    y0 = y - lh * len(lines) / 2 if anchor[1] == "m" else y
    for ln, b in zip(lines, hs):
        tw = b[2] - b[0]
        tx = x - tw / 2 - b[0] if anchor[0] == "m" else x - b[0]
        d.text((round(tx), round(y0 - b[1])), ln, font=f, fill=fill)
        y0 += lh


# ---------------------------------------------------------------- chrome
def mac_box(d, box, shadow=True, width=2):
    x0, y0, x1, y1 = box
    if shadow:
        d.rectangle([x0 + 3, y0 + 3, x1 + 3, y1 + 3], fill=BLACK)
    d.rectangle(box, fill=WHITE, outline=BLACK, width=width)


def mac_window(img, d, box, title):
    """Classic Mac window: pin-striped title bar, centred title knocked out in white."""
    x0, y0, x1, y1 = box
    mac_box(d, box, shadow=True, width=2)
    ty1 = y0 + 19
    d.line([(x0, ty1), (x1, ty1)], fill=BLACK, width=2)
    for yy in range(y0 + 5, ty1 - 3, 2):
        d.line([(x0 + 4, yy), (x1 - 4, yy)], fill=BLACK)
    # close box
    d.rectangle([x0 + 9, y0 + 5, x0 + 19, y0 + 15], fill=WHITE, outline=BLACK)
    d.rectangle([x0 + 7, y0 + 4, x0 + 21, y0 + 16], outline=WHITE)
    tw = d.textbbox((0, 0), title, font=F_SMALL)[2]
    cx = (x0 + x1) // 2
    d.rectangle([cx - tw // 2 - 7, y0 + 3, cx + tw // 2 + 7, ty1 - 2], fill=WHITE)
    text_c(d, (cx, y0 + 10), title, F_SMALL)
    return (x0 + 2, ty1 + 1, x1 - 2, y1 - 2)        # client area


# Top cells 0..1 (x 0..199) belong to the device: the firmware draws its
# system zone there (battery, charging, the device-menu chevron) over every
# frame. Cells 2..7 are the app's keys BTN_11..BTN_16, so the top strip holds
# key-caps only: a title bar there would sit over keys (INTERFACE_DESIGN §4).
SYSTEM_CELLS = 2


def key_cap(d, i, y0y1, pressed=False):
    x0, x1 = cell(i)
    y0, y1 = y0y1
    if pressed:
        d.rectangle([x0, y0, x1, y1], fill=BLACK)
        d.rectangle([x0, y0, x1, y1], outline=WHITE)
    else:
        mac_box(d, (x0, y0, x1, y1))
    return x0, y0, x1, y1


# ---------------------------------------------------------------- plan
class Plan:
    def __init__(self, ox, oy, s):
        self.ox, self.oy, self.s = ox, oy, s

    def p(self, x, y):
        return (self.ox + x * self.s, self.oy + y * self.s)

    def poly(self, pts):
        return [self.p(*q) for q in pts]


def wall_poly(w):
    (x0, y0), (x1, y1), t = w["start"], w["end"], w["thickness"]
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy) or 1
    nx, ny = -dy / L * t / 2, dx / L * t / 2
    return [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]


def rect_poly(cx, cy, w, d, ang):
    a = math.radians(ang)
    ca, sa = math.cos(a), math.sin(a)
    pts = [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]
    return [(cx + x * ca - y * sa, cy + x * sa + y * ca) for x, y in pts]


def draw_plan(img, P: Plan, lit=frozenset(), detail=True, lit_rooms=None):
    """lit: lights drawn on (badge + fixture); lit_rooms: lights whose room gets the dither (default = lit)."""
    lit_rooms = lit if lit_rooms is None else lit_rooms
    d = ImageDraw.Draw(img)
    s = P.s
    rooms = {r["id"]: r for r in APTO["rooms"]}
    # floors
    tile, deck = pattern("tile"), pattern("deck")
    for r in APTO["rooms"]:
        if r["id"] in WET and detail:
            paste_masked(img, tile, P.poly(r["points"]))
        elif r["id"] in DECK and detail:
            paste_masked(img, deck, P.poly(r["points"]))
    # light pools for lit fixtures (sparse dither = "lit" highlight of the room)
    for name in lit_rooms:
        for rid in LIT_ROOMS.get(name, []):
            paste_masked(img, LIT_MESH, P.poly(rooms[rid]["points"]))
    # furniture (thin outlines)
    if detail:
        for f in APTO["furniture"]:
            if f["catalog"] in SKIP_FURN:
                continue
            wd = f["size"][:2] if f["size"] else FOOTPRINT.get(f["catalog"])
            if not wd:
                continue
            poly = P.poly(rect_poly(f["x"], f["y"], wd[0], wd[1], f["angle"]))
            d.polygon(poly, fill=WHITE, outline=BLACK)
            if f["catalog"] == "eTeks#bed140x190":       # pillows
                cx, cy = f["x"], f["y"]
                for dx in (-35, 35):
                    d.rectangle([*P.p(cx + dx - 25, cy + 70), *P.p(cx + dx + 25, cy + 90)], outline=BLACK)
            if f["catalog"] == "eTeks#flatTV":
                d.polygon(poly, fill=BLACK)
    # walls: solid poché
    for w in APTO["walls"]:
        d.polygon(P.poly(wall_poly(w)), fill=BLACK)
    # openings: knock out, then door leaf + swing / window panes
    for o in APTO["openings"]:
        horiz = o["angle"] % 180 == 0
        hw, dep = o["width"] / 2, o["depth"] / 2 + 1.5
        x, y = o["x"], o["y"]
        box = (x - hw, y - dep, x + hw, y + dep) if horiz else (x - dep, y - hw, x + dep, y + hw)
        a, b = P.p(box[0], box[1]), P.p(box[2], box[3])
        d.rectangle([a[0], a[1], b[0], b[1]], fill=WHITE)
        if o["kind"] == "window":
            if horiz:
                for yy in (y - o["depth"] / 4, y + o["depth"] / 4):
                    d.line([P.p(x - hw, yy), P.p(x + hw, yy)], fill=BLACK)
            else:
                for xx in (x - o["depth"] / 4, x + o["depth"] / 4):
                    d.line([P.p(xx, y - hw), P.p(xx, y + hw)], fill=BLACK)
            d.rectangle([a[0], a[1], b[0], b[1]], outline=BLACK)
        # doors: just the opening (swing directions aren't surveyed, a wrong arc misleads)
    # room names (knocked out so they read over textures)
    if detail:
        for rid, lab in ROOM_LABEL.items():
            if not lab:
                continue
            r = rooms[rid]
            xs = [q[0] for q in r["points"]]; ys = [q[1] for q in r["points"]]
            cx, cy = P.p((min(xs) + max(xs)) / 2, min(ys) + 30)
            if rid in LABEL_AT:
                cx, cy = P.p(*LABEL_AT[rid])
            tw = d.textbbox((0, 0), lab, font=F_SMALL)[2]
            d.rectangle([cx - tw / 2 - 2, cy - 7, cx + tw / 2 + 2, cy + 7], fill=WHITE)
            text_c(d, (cx, cy), lab, F_SMALL)
    # fixtures + badges
    for n, name in enumerate(ORDER, 1):
        draw_fixture(d, P, name, name in lit)
    for n, name in enumerate(ORDER, 1):
        bx, by = P.p(*LIGHTS[name]["badge"])
        badge(d, bx, by, n, name in lit)
    return d


LIT_MESH = mesh(224)
LIT_ROOMS = {"Cozinha": ["cozinha"], "Spots": ["salatv"], "HomeIsa": ["isa"], "Sala Fraca": ["estar"],
             "Sala Forte": ["salatv"], "Quarto": ["quarto"], "HomeGui": ["homegui"], "Churrasqueira": ["churras"]}
LABEL_AT = {"salatv": (551, 505), "estar": (600, 40), "churras": (945, 40), "cozinha": (255, 160),
            "homegui": (790, 310), "isa": (560, 720), "quarto": (900, 720), "hall": (225, 60)}


def draw_fixture(d, P, name, on):
    fx = FIXTURES[name]
    pts = [P.p(*q) for q in fx["points"]]
    if fx["kind"] == "strip":
        if on:
            d.line(pts, fill=BLACK, width=3)
        else:
            (x0, y0), (x1, y1) = pts
            L = math.hypot(x1 - x0, y1 - y0)
            for t in range(0, int(L), 6):
                a, b = t / L, min(1, (t + 3) / L)
                d.line([(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a), (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)],
                       fill=BLACK, width=2)
    elif fx["kind"] == "spots":
        for x, y in pts:
            d.ellipse([x - 3, y - 3, x + 3, y + 3], fill=BLACK if on else WHITE, outline=BLACK)


def badge(d, x, y, n, on, r=9):
    """Numbered light badge. Off: white disc; on: black disc + 8 rays."""
    if on:
        for k in range(8):
            a = k * math.pi / 4 + math.pi / 8
            d.line([(x + math.cos(a) * (r + 3), y + math.sin(a) * (r + 3)),
                    (x + math.cos(a) * (r + 7), y + math.sin(a) * (r + 7))], fill=BLACK, width=2)
    d.ellipse([x - r - 2, y - r - 2, x + r + 2, y + r + 2], fill=WHITE)     # knock-out ring
    d.ellipse([x - r, y - r, x + r, y + r], fill=BLACK if on else WHITE, outline=BLACK, width=2)
    if str(n):
        text_c(d, (x, y), str(n), F_NUM, fill=WHITE if on else BLACK)


def minimap(img, box, name):
    """Plan silhouette in a key-cap: every room outlined 1 px, the light's room solid black,
    the fixture knocked out in white (strips as a white bar)."""
    x0, y0, x1, y1 = box
    s = min((x1 - x0) / 1090, (y1 - y0) / 1005)
    P = Plan(x0, y0, s)
    d = ImageDraw.Draw(img)
    rooms = {r["id"]: r for r in APTO["rooms"]}
    for r in APTO["rooms"]:
        d.polygon(P.poly(r["points"]), fill=WHITE, outline=BLACK)
    for rid in LIT_ROOMS[name]:
        d.polygon(P.poly(rooms[rid]["points"]), fill=BLACK)
    fx = FIXTURES[name]
    pts = [P.p(*q) for q in fx["points"]]
    if fx["kind"] == "point":
        x, y = pts[0]
        d.rectangle([x - 1, y - 1, x + 1, y + 1], fill=WHITE)
    elif fx["kind"] == "spots":
        for x, y in pts:
            d.point((x, y), fill=WHITE)
    else:
        d.line(pts, fill=WHITE, width=1)


def top_key(d, slot, label, pressed=False):
    """A labelled key-cap in the top strip; slot 2..7 is key BTN_11..BTN_16. Labels "◀" and
    "▶" are drawn as triangles (the bitmap fonts have no such glyphs)."""
    x0, y0, x1, y1 = key_cap(d, slot, TOP_Y, pressed)
    fg = WHITE if pressed else BLACK
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if label == "◀":
        d.polygon([(cx + 6, cy - 9), (cx + 6, cy + 9), (cx - 7, cy)], fill=fg)
    elif label == "▶":
        d.polygon([(cx - 6, cy - 9), (cx - 6, cy + 9), (cx + 7, cy)], fill=fg)
    else:
        text_c(d, (cx, cy), label, F_SMALL, fill=fg)


def nav_keys(d, pressed):
    """◀ / ▶ on BTN_12 / BTN_13 (slots 3, 4): previous / next screen, as in every app."""
    top_key(d, 3, "◀", "prev" in pressed)
    top_key(d, 4, "▶", "next" in pressed)


def footer(img, lit, pressed):
    """One key per light, in plan order: [mini-map | badge over label]. Same on every screen."""
    d = ImageDraw.Draw(img)
    for i, name in enumerate(ORDER):
        on, pr = name in lit, i in pressed
        x0, y0, x1, y1 = key_cap(d, i, FOOT_Y, pr)
        fg = WHITE if pr else BLACK
        if not pr:
            minimap(img, (x0 + 6, y0 + 5, x0 + 44, y1 - 4), name)
            d = ImageDraw.Draw(img)
        tx = (x0 + 46 + x1) / 2
        DYN[f"cap{i}"] = (x0, y0, x1, y1)
        if pr:      # pressed: white badge so it survives the inverted cap
            d.ellipse([tx - 8, y0 + 5, tx + 8, y0 + 21], fill=WHITE)
            text_c(d, (tx, y0 + 13), str(i + 1), F_NUM)
        else:
            badge(d, tx, y0 + 14, i + 1, on, r=8)
        text_c(d, (tx, y0 + 33), LIGHTS[name]["label"], F_SMALL, fill=fg)


# ---------------------------------------------------------------- screen
DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


# where render() put each live value (screen px), for overlays drawn by other front-ends (HA)
DYN = {}


def render(lit=frozenset(), pressed: Collection = (), temps=None, minimaps=True, now=None, values=True,
           lit_rooms=None, status=None):
    """pressed: key-caps drawn pressed (inverted): footer slot indexes 0..7 and/or "prev",
    "next", "all" (top slots 3, 4, 6). values=False leaves out everything that changes (count,
    temperatures, clock) and records their positions in DYN instead; lit_rooms overrides which
    rooms get the 'lit' dither. status replaces the 'N acesas' count under the plan legend
    (e.g. when Home Assistant is offline)."""
    temps = temps or {}
    img = Image.new("L", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    n_on = len(lit)
    count = "nenhuma acesa" if not n_on else f"{n_on} acesa" + ("s" if n_on > 1 else "")
    nav_keys(d, pressed)
    top_key(d, 6, "Apagar\ntudo", "all" in pressed)       # BTN_15: all off

    # plan window, centred
    s = 0.334
    pw, ph = 1090 * s, 1005 * s
    wx0 = round(W / 2 - pw / 2 - 8)
    win = mac_window(img, d, (wx0, 56, round(wx0 + pw + 16), 56 + 21 + round(ph) + 10), "Luzes")
    P = Plan(win[0] + 6, win[1] + 5, s)
    DYN["plan"] = (P.ox, P.oy, P.s)
    draw_plan(img, P, lit, lit_rooms=lit_rooms)
    d = ImageDraw.Draw(img)
    # legend + north arrow in the empty notch outside the flat (plan x < 300, y > 560)
    lx, ly = P.p(20, 640)
    badge(d, lx + 9, ly, "", False, r=6)
    d.text((lx + 22, ly - 6), "apagada", font=F_SMALL, fill=BLACK)
    badge(d, lx + 9, ly + 24, "", True, r=6)
    d.text((lx + 26, ly + 18), "acesa", font=F_SMALL, fill=BLACK)
    # how many are on (or why the screen is stale), under the legend
    DYN["count"] = (lx, ly + 44, "left", 15)
    if values:
        d.text((lx, ly + 44), status if status is not None else count, font=F_BODY, fill=BLACK)
    nx, ny = P.p(40, 900)
    d.line([(nx, ny), (nx + 26, ny)], fill=BLACK, width=2)
    d.polygon([(nx + 34, ny), (nx + 24, ny - 6), (nx + 24, ny + 6)], fill=BLACK)
    d.text((nx + 38, ny - 6), "N", font=F_SMALL, fill=BLACK)

    # side windows: climate outside, churrasqueira (adega + beer freezer), rooms
    lw = mac_window(img, d, (8, 56, 196, 180), "Lá fora")
    lcx = (lw[0] + lw[2]) / 2
    DYN["ext"] = (lcx, lw[1] + 38, "center", 34)
    DYN["ext_h"] = (lcx, lw[1] + 78, "center", 15)
    if values:
        text_c(d, (lcx, lw[1] + 38), temps.get("ext", "--°"), F_BIG)
        text_c(d, (lcx, lw[1] + 78), temps.get("ext_h", "--% umidade"), F_BODY)

    cw_ = mac_window(img, d, (8, 194, 196, win[3] + 2), "Churrasqueira")
    DYN["churras"] = (lcx, cw_[1] + 38, "center", 34)
    DYN["churras_h"] = (lcx, cw_[1] + 78, "center", 15)
    if values:
        text_c(d, (lcx, cw_[1] + 38), temps.get("churras", "--°"), F_BIG)
        text_c(d, (lcx, cw_[1] + 78), temps.get("churras_h", "--% umidade"), F_BODY)
    d.line([(cw_[0] + 12, cw_[1] + 100), (cw_[2] - 12, cw_[1] + 100)], fill=BLACK)
    for j, (lab, k) in enumerate((("Adega", "adega"), ("Cerveja", "cerveja"))):
        y = cw_[1] + 112 + j * 30
        d.text((cw_[0] + 14, y), lab, font=F_BODY, fill=BLACK)
        DYN[k] = (cw_[2] - 14, y + 7, "right", 15)
        if values:
            t = temps.get(k, "--°")
            d.text((cw_[2] - 14 - d.textbbox((0, 0), t, font=F_BODY)[2], y), t, font=F_BODY, fill=BLACK)

    rw = mac_window(img, d, (W - 197, 56, W - 9, 270), "Dentro")
    rows = [("Cozinha", "coz"), ("Sala de TV", "sala"), ("Gui", "gui"), ("Quarto", "quarto"), ("Isa", "isa")]
    y = rw[1] + 12
    for lab, k in rows:
        t, h = temps.get(k, ("--°", ""))
        d.text((rw[0] + 12, y), lab, font=F_BODY, fill=BLACK)
        tw = d.textbbox((0, 0), t, font=F_TITLE)[2]
        DYN[k] = (rw[2] - 12, y + 8, "right", 20)
        DYN[k + "_h"] = (rw[0] + 12, y + 23, "left", 12)
        if values:
            d.text((rw[2] - 12 - tw, y - 3), t, font=F_TITLE, fill=BLACK)
            if h:
                d.text((rw[0] + 12, y + 17), h, font=F_SMALL, fill=BLACK)
        y += 38

    # clock under "Dentro", bottom-aligned with the plan window. The HLSS re-renders once a
    # minute (on the minute); LLSS diffing means only this window changes on those ticks.
    now = now or datetime.now()
    cw = mac_window(img, d, (W - 197, 284, W - 9, win[3] + 2), "Agora")
    cx = (cw[0] + cw[2]) / 2
    DYN["clock"] = (cx, cw[1] + 40, "center", 52)
    DYN["date"] = (cx, cw[1] + 95, "center", 15)
    d.line([(cw[0] + 12, cw[1] + 76), (cw[2] - 12, cw[1] + 76)], fill=BLACK)
    if values:
        text_c(d, (cx, cw[1] + 40), now.strftime("%H:%M"), F_CLOCK)
        text_c(d, (cx, cw[1] + 95), f"{DIAS[now.weekday()]}, {now.day} {MESES[now.month - 1]}", F_BODY)

    footer(img, lit, pressed)
    return img.point(lambda v: 255 if v >= 128 else 0)



# ---------------------------------------------------------------- room screen
PLAN_BOX = (8, 56, 528, 423)          # same bottom edge as the home plan window
FADE_MESH = mesh(191)


def plan_zoom(img, box, focus, lit):
    """Whole plan, scaled and centred on the apto.json rooms in `focus`, clipped to box."""
    x0, y0, x1, y1 = box
    cw, ch = x1 - x0, y1 - y0
    rooms = {r["id"]: r for r in APTO["rooms"]}
    pts = [q for rid in focus for q in rooms[rid]["points"]]
    m = 45                                         # cm of neighbours around the room
    bx0, bx1 = min(q[0] for q in pts) - m, max(q[0] for q in pts) + m
    by0, by1 = min(q[1] for q in pts) - m, max(q[1] for q in pts) + m
    s = min(cw / (bx1 - bx0), ch / (by1 - by0), 1.1)
    tmp = Image.new("L", (W, H), WHITE)
    P = Plan(cw / 2 - (bx0 + bx1) / 2 * s, ch / 2 - (by0 + by1) / 2 * s, s)
    draw_plan(tmp, P, lit)
    # neighbours faded (1 black pixel in 4 kept) so the room reads first; its walls stay solid
    keep = Image.new("L", (W, H), 0)
    kd = ImageDraw.Draw(keep)
    for rid in focus:
        kd.polygon(P.poly(rooms[rid]["points"]), fill=255)
    keep = keep.filter(ImageFilter.MaxFilter(2 * round(20 * s) + 1))
    faded = ImageChops.lighter(tmp, FADE_MESH)
    img.paste(Image.composite(tmp, faded, keep).crop((0, 0, cw, ch)), (x0, y0))


def render_room(title, focus, lights, climate, extras=(), lit=frozenset(), pressed: Collection = (),
                now=None, status=None, climate_title="Clima"):
    """One room, opened by long-pressing one of its lights' keys.

    focus: apto.json room ids the plan zooms to; lights: light names (ORDER) listed with their
    state; climate: (temperature, humidity line); extras: (label, value) rows under the lights.
    Top strip: ◀/▶ = previous/next screen, BTN_15 = turn the room's lights off (only if one
    has an entity), BTN_16 = back home. The room's name and the clock title the plan window.
    The footer is the same as on the home screen, so every key still drives its light."""
    img = Image.new("L", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    now = now or datetime.now()
    nav_keys(d, pressed)
    if any(FIXTURES[n].get("entity") for n in lights):
        top_key(d, 6, "Apagar\ncômodo", "all" in pressed)
    top_key(d, 7, "Voltar", "esc" in pressed)

    win = mac_window(img, d, PLAN_BOX,
                     f"{title}   {status if status is not None else now.strftime('%H:%M')}")
    plan_zoom(img, (win[0] + 2, win[1] + 2, win[2] - 2, win[3] - 2), focus, lit)
    d = ImageDraw.Draw(img)

    x0, x1 = PLAN_BOX[2] + 12, W - 9
    cw = mac_window(img, d, (x0, 56, x1, 196), climate_title)
    cx = (cw[0] + cw[2]) / 2
    text_c(d, (cx, cw[1] + 42), climate[0], F_BIG)
    text_c(d, (cx, cw[1] + 86), climate[1] or " ", F_BODY)

    lw = mac_window(img, d, (x0, 210, x1, PLAN_BOX[3]), "Luzes")
    y = lw[1] + 12
    for name in lights:
        on = name in lit
        badge(d, lw[0] + 20, y + 8, ORDER.index(name) + 1, on, r=8)
        d.text((lw[0] + 40, y), LIGHTS[name]["label"], font=F_BODY, fill=BLACK)
        st = ("acesa" if on else "apagada") if FIXTURES[name].get("entity") else "sem automação"
        tw = d.textbbox((0, 0), st, font=F_SMALL)[2]
        d.text((lw[2] - 12 - tw, y + 3), st, font=F_SMALL, fill=BLACK)
        y += 32
    if extras:
        d.line([(lw[0] + 12, y), (lw[2] - 12, y)], fill=BLACK)
        y += 10
        for label, value in extras:
            d.text((lw[0] + 14, y), label, font=F_BODY, fill=BLACK)
            tw = d.textbbox((0, 0), value, font=F_BODY)[2]
            d.text((lw[2] - 12 - tw, y), value, font=F_BODY, fill=BLACK)
            y += 26

    footer(img, lit, pressed)
    return img.point(lambda v: 255 if v >= 128 else 0)
