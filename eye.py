"""The ASCII eye renderer. Knows nothing about macOS windows.

Eye units: 1.0 = half the width of the eye opening, x right, y up, z towards the viewer.
The left corner is the tear duct. Lids, skin and lashes are baked once per lid pose;
the eyeball is computed per cell for every frame:  tone = SKIN[pose] + OPEN[pose] * eyeball
"""
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from settings import CELL_H, CELL_W, EYE_WIDTH, GREY_LEVELS

F = np.float32
FONT = "C:/Windows/Fonts/consola.ttf" if sys.platform == "win32" else "/System/Library/Fonts/Menlo.ttc"
BALL_R = 1.10                         # eyeball radius
BALL_Y = 0.02
IRIS_R = 0.415
MAX_YAW, MAX_PITCH = np.radians(35), np.radians(14)
POSES, LID_MAX = 96, 1.12             # lid: 0 closed, 1 open, LID_MAX wide open
LIGHT = np.array([-0.42, 0.62, 0.66]) / np.linalg.norm([-0.42, 0.62, 0.66])

UPPER = [(-2, -.16), (-1.3, -.15), (-1, -.115), (-.93, -.065), (-.82, .055), (-.62, .225), (-.35, .355), (-.05, .41),
         (.25, .39), (.5, .315), (.75, .185), (.92, .06), (1, -.005), (1.3, -.13), (2, -.3)]
LOWER = [(-2, -.16), (-1.3, -.15), (-1, -.115), (-.93, -.145), (-.82, -.175), (-.6, -.245), (-.3, -.325), (0, -.375),
         (.3, -.385), (.55, -.335), (.78, -.205), (.92, -.075), (1, -.005), (1.3, -.13), (2, -.3)]
CREASE = [(-2, -.2), (-1.3, -.12), (-1.05, .03), (-.8, .27), (-.5, .46), (-.1, .555), (.3, .54), (.65, .425),
          (.95, .235), (1.2, .06), (1.5, -.1), (2, -.3)]


def curve(pts, x):
    """Smooth (cubic Hermite) curve through pts."""
    px, py = np.array(pts).T
    m = np.gradient(py, px)
    i = np.clip(np.searchsorted(px, x) - 1, 0, len(px) - 2)
    h = px[i + 1] - px[i]
    t = np.clip((x - px[i]) / h, 0, 1)
    return ((2*t**3 - 3*t**2 + 1) * py[i] + (t**3 - 2*t**2 + t) * h * m[i]
            + (3*t**2 - 2*t**3) * py[i + 1] + (t**3 - t**2) * h * m[i + 1])


def smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def bump(x, c, w):
    return np.exp(-((x - c) / w) ** 2)


def noise(rng, knots, shape, wrap=False):
    """Smooth 0..1 noise: random knots (rows, cols) stretched to shape. wrap: seamless in x."""
    n = rng.random(knots).astype(F)
    pad = 4 if wrap else 0
    if wrap:
        n = np.concatenate([n[:, -pad:], n, n[:, :pad]], 1)
    k = shape[1] / knots[1]
    im = Image.fromarray(n).resize((round(shape[1] + 2 * pad * k), shape[0]), Image.BICUBIC)
    out = np.asarray(im)[:, round(pad * k):round(pad * k) + shape[1]]
    return np.clip(out, 0, 1)


# ---------------------------------------------------------------- characters

class Glyphs:
    """The font's printable ASCII, sorted by measured ink, and a tone -> (glyph, grey) table."""
    VARIANTS = 4

    def __init__(self, cw, ch):
        tiles = self._rasterise(cw, ch)
        ink = tiles.mean((1, 2)) / 255
        order = np.argsort(ink, kind="stable")
        self.chars = "".join(chr(32 + i) for i in order)
        tiles, ink = tiles[order], ink[order]
        shapes = self._rasterise(2 * CELL_W, 2 * CELL_H, 1.2)[order].astype(F)
        self.shapes = shapes / np.maximum(np.sqrt((shapes ** 2).sum((1, 2), keepdims=True)), 1)
        greys = np.linspace(0.30, 1, GREY_LEVELS)
        self.tiles = (tiles[:, None] * greys[None, :, None, None]).round().astype(np.uint8)
        self.tiles = self.tiles.reshape(-1, ch, cw)           # index = glyph * GREY_LEVELS + grey

        light = (ink[:, None] * greys ** 2.0).ravel()         # what the eye averages a cell to
        grey_of = np.tile(greys, len(ink))
        self.table = np.zeros((256, self.VARIANTS), np.uint16)
        for q in range(3, 256):
            t = q / 255
            want = light.max() * t ** 1.55
            cost = np.abs(np.log(np.maximum(light, 1e-6) / want)) * 6 + np.abs(grey_of - (0.30 + 0.70 * t ** .8)) * 2
            best, seen = [], set()
            for k in np.argsort(cost):                        # near-equal glyphs give texture
                if k // GREY_LEVELS not in seen:
                    seen.add(k // GREY_LEVELS)
                    best.append(k)
                if len(best) == self.VARIANTS:
                    break
            self.table[q] = best


    @staticmethod
    def _rasterise(cw, ch, blur=0):
        font = ImageFont.truetype(FONT, 1000)
        font = ImageFont.truetype(FONT, cw * 1000 / font.getlength("M"))       # one character fills one cell
        asc, desc = font.getmetrics()
        tiles = []
        for c in map(chr, range(32, 127)):
            im = Image.new("L", (cw, ch))
            ImageDraw.Draw(im).text((0, (ch - asc - desc) / 2), c, 255, font)
            tiles.append(np.asarray(im.filter(ImageFilter.GaussianBlur(blur)) if blur else im))
        return np.array(tiles)

    def match(self, patches):
        """Glyph whose shape is closest to each patch (n, 2*CELL_H, 2*CELL_W)."""
        t = self.shapes.reshape(len(self.shapes), -1)
        p = patches.reshape(len(patches), -1)
        return (p @ t.T).argmax(1)


# ---------------------------------------------------------------- textures on the eyeball

def iris_texture(nr=96, na=1024):
    """Rows: 0 = pupil edge, 1 = limbus. Columns: angle."""
    rng = np.random.default_rng(11)
    r = np.linspace(0, 1, nr)[:, None]
    fib = lambda kr, ka: 1 - np.abs(2 * noise(rng, (kr, ka), (nr, na), True) - 1)
    fibres = .62 * fib(2, 50) + .28 * fib(3, 96) + .10 * fib(6, 26)
    fibres = smooth(.36, .80, fibres)
    edge = .30 + .13 * (noise(rng, (1, 26), (nr, na), True) - .5) + .07 * (noise(rng, (1, 70), (nr, na), True) - .5)
    ring = np.exp(-((r - edge * .62) / .13) ** 2)             # bright ring round the pupil
    body = .40 + .22 * smooth(.25, .6, r)
    t = body * (.22 + 1.38 * fibres) + ring * (.16 + .52 * fibres)
    crypts = smooth(.66, .86, noise(rng, (6, 30), (nr, na), True)) * smooth(.25, .4, r) * (1 - smooth(.75, .9, r))
    t *= 1 - .45 * crypts
    t *= 1 - .45 * bump(r, edge + .08, .035)                  # shadow under the ring
    t *= smooth(-.02, .06, r) * (1 - .96 * smooth(.86, .95, r))  # dark at pupil and limbus
    return t.astype(F)


def sclera_texture(n=512):
    """Square map of the ball seen along the gaze axis, -BALL_R..BALL_R: white plus veins."""
    rng = np.random.default_rng(5)
    im = Image.new("L", (n * 2, n * 2))
    d = ImageDraw.Draw(im)

    def vein(x, y, a, length, w):
        while length > 0 and np.hypot(x, y) > IRIS_R * 1.22:
            a += rng.normal(0, .30)
            nx, ny = x + .02 * np.cos(a), y + .02 * np.sin(a)
            d.line([(n * (1 + x / BALL_R), n * (1 - y / BALL_R)), (n * (1 + nx / BALL_R), n * (1 - ny / BALL_R))],
                   fill=int(110 + 80 * w), width=max(3, round(w * 6)))
            if rng.random() < .10 and w > .35:
                vein(nx, ny, a + rng.choice([-1, 1]) * rng.uniform(.4, .9), length * .6, w * .7)
            x, y, length, w = nx, ny, length - .02, w * .975
    for side in (0, np.pi):
        for _ in range(9):
            a = side + rng.uniform(-.55, .55)
            vein(.97 * np.cos(a), .97 * np.sin(a), a + np.pi, rng.uniform(.4, .8), rng.uniform(.6, 1))
    veins = np.asarray(im.resize((n, n), Image.BOX), F) / 255
    blotch = noise(rng, (14, 14), (n, n))
    return (.93 + .07 * blotch - .8 * veins).astype(F)


# ---------------------------------------------------------------- renderer

class Eye:
    def __init__(self, width, height, scale=2):
        self.cw, self.ch = round(CELL_W * scale), round(CELL_H * scale)
        self.cols, self.rows = int(width * scale) // self.cw, int(height * scale) // self.ch
        self.px_w, self.px_h = int(width * scale), int(height * scale)
        self.unit = min(width * EYE_WIDTH, height * 1.15) / 2       # points per eye unit
        self.glyphs = Glyphs(self.cw, self.ch)
        self.variant = np.random.default_rng(1).integers(0, Glyphs.VARIANTS, self.rows * self.cols)
        self.iris, self.white = iris_texture(), sclera_texture()
        # processes, not threads: baking needs ~500 MB that macOS would otherwise never get back
        with ProcessPoolExecutor(6) as pool:
            baked = list(pool.map(self._bake, np.linspace(0, LID_MAX, POSES), chunksize=4))
        skin = np.array([b[0].ravel() for b in baked])
        open_ = np.array([b[1].ravel() for b in baked])
        hair = np.array([b[2].ravel() for b in baked])              # glyph codes, 0 = no hair here
        # everything but the ball is finished here; at = the only cells the ball ever shows through
        self.still = np.where(hair, hair, self.glyphs.table[skin, self.variant])
        self.at = np.flatnonzero(open_.any(0))
        self.hair, self.skin = hair[:, self.at], skin[:, self.at].astype(F)
        self.open = open_[:, self.at].astype(F)
        self._ball_geometry()

    def _grid(self, sx=1, sy=1):
        x = ((np.arange(self.cols * sx) + .5) / sx - self.cols / 2) * CELL_W / self.unit
        y = (self.rows / 2 - (np.arange(self.rows * sy) + .5) / sy) * CELL_H / self.unit
        return x.astype(F), y.astype(F)[:, None]

    # -------- lids, skin, lashes

    def _lids(self, x, lid):
        lo, up = curve(LOWER, x), curve(UPPER, x)
        inside = np.clip(1 - x * x, 0, 1)
        shut = lo + .055 * inside
        lo = lo + .055 * inside * np.clip(1 - lid, 0, 1) ** 2
        return shut + (up - shut) * lid + 0 * x, lo

    def _bake(self, lid):
        sx, sy = 2, 3
        x, y = self._grid(sx, sy)
        rng = np.random.default_rng(3)
        shape = (len(y), len(x))
        up, lo = self._lids(x, lid)
        up = np.maximum(up, lo)
        inside = np.clip(1 - np.abs(x) ** 3, 0, 1)
        crease = curve(CREASE, x) - .07 * (1 - min(lid, 1)) * inside + .05 * max(lid - 1, 0) * inside
        above, below = y - up, lo - y                               # distance outside each lid edge
        aa = .010

        # skin as a height field, lit by the same light as the ball
        ends = smooth(-1.15, -.45, x) * smooth(1.55, .95, x)
        z = .62 * np.exp(-(x / 1.15) ** 2 - ((y - .02) / .60) ** 2)
        z = z + .085 * ends * smooth(-.035, .035, y - crease) * np.exp(-np.maximum(y - crease, 0) / .33)
        bag = lo - .20 * (.35 + .65 * inside)
        z = z + .030 * smooth(.05, -.05, y - bag) * np.exp(np.minimum(y - bag, 0) / .2)
        z = z + .012 * noise(rng, (26, 40), shape) + .006 * noise(rng, (70, 110), shape)
        dy, dx = np.gradient(z, float(y[0, 0] - y[1, 0]), float(x[1] - x[0]))
        dy = -dy
        light = (-dx * LIGHT[0] - dy * LIGHT[1] + LIGHT[2]) / np.sqrt(1 + dx * dx + dy * dy)
        tone = .05 + .62 * np.clip(light, 0, 1) ** 1.5 + .30 * smooth(0, .10, below)
        tone *= .90 + .20 * noise(rng, (110, 170), shape)
        tone *= 1 - (.30 + .45 * min(lid, 1)) * ends * bump(y - crease + .02 * (noise(rng, (1, 24), shape) - .5), 0, .008 + .012 * inside)
        tone *= 1 - .30 * ends * inside * bump(y - crease, .085 + .05 * x, .012)   # a second, fainter fold
        tone *= 1 - .35 * ends * smooth(.10, 0, y - crease) * (y < crease)
        tone *= 1 - .35 * smooth(.09, 0, below) * (below > 0)
        tone *= 1 - .30 * inside * bump(y - bag, 0, .022)
        fade = np.sqrt((x / 1.36) ** 2 + ((y - .07) / np.where(y > .07, .76, .90)) ** 2)
        tone *= np.clip(1.10 - fade + .16 * (noise(rng, (5, 8), shape) - .5), 0, 1) ** 1.35 * 1.35

        # lid margins: upper is a thin lit edge, lower is a bright wet shelf
        tone = tone + .20 * inside * bump(above, .012, .014) * min(lid * 1.2 + .3, 1)
        rim_w = .040 * inside + .004
        wet = smooth(-aa, aa, below + rim_w * 0) * smooth(rim_w + aa, rim_w - aa, below)
        glint = .55 + .45 * noise(rng, (1, 60), shape)
        tone = tone * (1 - wet) + wet * (.50 + .42 * glint * bump(below, .010, .014)) * smooth(-1.02, -.8, x) * inside ** .3
        if lid < .06:                                               # shut: a dark seam
            tone *= 1 - .8 * inside * bump(y, lo + .02, .02)

        opening = smooth(-aa, aa, -above) * smooth(-aa, aa, -below) * smooth(0, .03, up - lo)
        # occlusion over the ball: under the upper lid, along the lower lid, into the corners
        shade = 1 - .80 * np.exp(-np.maximum(-above, 0) / .085)
        shade *= 1 - .30 * np.exp(-np.maximum(-below, 0) / .035)
        shade *= smooth(-1.06, -.45, x) ** .8 * smooth(1.05, .50, x) ** .8

        # tear duct
        duct = smooth(-.80, -.87, x + .25 * (y + .11) ** 2) * opening
        flesh = .30 + .32 * bump(x, -.915, .035) * bump(y, -.095, .035) + .10 * noise(rng, (60, 90), shape)
        flesh += .5 * bump(x, -.925, .010) * bump(y, -.082, .012)
        tone = tone * (1 - opening) + duct * flesh
        opening = opening * (1 - duct)

        cells = lambda a: a.reshape(self.rows, sy, self.cols, sx).mean((1, 3))
        gap, hair = self._lashes(lid)
        tone = cells(tone)
        grain = np.random.default_rng(8).random(tone.shape)
        tone = np.where(tone < .02 + .17 * grain, 0, tone)          # the faintest skin thins out into black
        tone, opening = tone * (1 - gap), cells(opening * shade) * (1 - gap)
        return *((np.clip(a, 0, 1) * 255).round().astype(np.uint8) for a in (tone, opening)), hair

    def _lashes(self, lid):
        """Each lash is a 3D hair seen from the front: it leaves the lid at an elevation, curls
        upward, and tips over with the lid. Returns how much each cell is darkened around the
        hairs, and glyph codes picked by shape for the cells a hair runs through."""
        cw, ch = 2 * CELL_W, 2 * CELL_H
        w, h = self.cols * cw, self.rows * ch
        im = Image.new("L", (w, h))
        d = ImageDraw.Draw(im)
        rng = np.random.default_rng(21)
        s = np.linspace(0, 1, 14)
        scale = self.unit * 2

        def hairs(n, upper):
            roots = np.sort(np.linspace(-.74, .95 if upper else .90, n) + rng.normal(0, .010, n))
            clump = 0
            for x0 in roots:
                if rng.random() < .35:
                    clump = rng.normal(0, .19)                      # neighbours lean together
                u, l = self._lids(np.array([x0]), lid)
                y0 = max(u[0], l[0]) if upper else l[0] - .035
                size = (.38 + .62 * smooth(-.80, .1, x0)) * rng.uniform(.5, 1.15) * (1 - .38 * smooth(.5, 1, x0))
                fan = .86 * x0 + .08 + clump * smooth(-.8, -.3, x0) + rng.normal(0, .09)
                if upper:
                    length, thick = .46 * size, .0115
                    e = np.radians(-65 + 55 * min(lid, 1.1) + rng.normal(0, 9)) + np.radians(rng.uniform(62, 92)) * s
                else:
                    length, thick = .16 * size, .0045
                    e = np.radians(-32 + rng.normal(0, 9)) - np.radians(28) * s
                step = length / (len(s) - 1)
                ys = y0 + np.concatenate([[0], np.cumsum(np.sin(e[:-1]) * step)])
                xs = x0 + fan * length * (.75 * s + .25 * s * s)
                tx, ty = np.gradient(xs), np.gradient(ys)
                m = np.hypot(tx, ty) + 1e-9
                half = thick / 2 * (1 - s) ** .6 * rng.uniform(.75, 1.2) + .0009
                px = np.stack([xs - ty / m * half, xs + ty / m * half]) * scale + w / 2
                py = h / 2 - np.stack([ys + tx / m * half, ys - tx / m * half]) * scale
                lit = rng.uniform(.55, 1) * (1 if upper else .72)
                for j in range(len(s) - 1):                         # dark at the root, lit, thin tip
                    tone = lit * (.18 + .82 * min(s[j] * 2.6, 1)) * (1 - .55 * s[j] ** 2)
                    d.polygon([(px[0, j], py[0, j]), (px[0, j+1], py[0, j+1]),
                               (px[1, j+1], py[1, j+1]), (px[1, j], py[1, j])], fill=int(255 * tone))
        hairs(92, True)
        hairs(46, False)
        halo = np.asarray(im.point(lambda v: 255 if v else 0).filter(ImageFilter.GaussianBlur(cw * .55))
                          .resize((self.cols, self.rows), Image.BOX), F) / 255
        full = np.asarray(im.filter(ImageFilter.GaussianBlur(1.0)), F).reshape(self.rows, ch, self.cols, cw)
        full = full.transpose(0, 2, 1, 3).reshape(-1, ch, cw)
        ink = full.mean((1, 2)) / 255
        at = np.flatnonzero(ink > .035)
        glyph = self.glyphs.match(full[at])
        level = np.clip(full[at].max((1, 2)) / 255 * GREY_LEVELS * 1.05, 1, GREY_LEVELS - 1).astype(int)
        hair = np.zeros(self.rows * self.cols, np.uint16)
        hair[at] = glyph * GREY_LEVELS + level
        return np.clip(halo * 1.5, 0, .92), hair.reshape(self.rows, self.cols)

    # -------- eyeball

    def _ball_geometry(self):
        x, y = self._grid()
        x, y = x[self.at % self.cols], y[self.at // self.cols, 0] - BALL_Y
        z = np.sqrt(np.maximum(BALL_R ** 2 - x * x - y * y, .01))
        self.p = np.stack([x, y, z]).astype(F)
        n = self.p / BALL_R
        diffuse = np.clip(LIGHT @ n, 0, 1)
        self.light = (.26 + .80 * diffuse).astype(F)

    def ball(self, gx, gy, pupil):
        yaw, pitch = gx * MAX_YAW, gy * MAX_PITCH
        cy, sy, cp, sp = np.cos(yaw), np.sin(yaw), np.cos(pitch), np.sin(pitch)
        axes = np.array([[cy, 0, -sy], [-sy * sp, cp, -cy * sp]], F)      # the ball's own right and up
        u, v = axes @ self.p
        r = np.sqrt(u * u + v * v)
        n = self.white.shape[0]
        k = n / 2 / BALL_R
        tone = self.white[np.clip(n / 2 - v * k, 0, n - 1).astype(np.intp),
                          np.clip(n / 2 + u * k, 0, n - 1).astype(np.intp)] * .74
        tone *= 1 - .75 * np.clip(1 - (r - IRIS_R) / .030, 0, 1)            # soft limbus
        i = np.flatnonzero(r < IRIS_R)
        ri, ui, vi = r[i], u[i], v[i]
        nr, na = self.iris.shape
        rp = pupil * IRIS_R
        t = np.clip((ri - rp) / (IRIS_R - rp), 0, 1)
        ang = (np.arctan2(vi, ui) * (na / 2 / np.pi)).astype(np.intp) % na
        iris = self.iris[(t * (nr - 1)).astype(np.intp), ang]
        iris *= 1.05 + (.55 * ui - .75 * vi) / IRIS_R * .55                # light pools opposite the source
        iris *= np.clip((ri - rp) / .012 + .5, 0, 1)
        a = np.clip((IRIS_R - ri) / .012, 0, 1)
        tone[i] = tone[i] * (1 - a) + iris * a
        return tone * self.light

    # -------- whole picture

    def cells(self, gx=0., gy=0., lid=1., pupil=.38, shown=None):
        """Atlas index per cell. gx, gy: -1..1. lid: 0..LID_MAX. pupil: fraction of the iris.
        shown: the tones on screen now (updated here). Cells barely different from them are left
        alone, which stops shimmer and saves most of the redrawing."""
        pose = min(max(round(lid / LID_MAX * (POSES - 1)), 0), POSES - 1)
        q = np.minimum(self.skin[pose] + self.open[pose] * self.ball(gx, gy, pupil), 255)
        if shown is not None:
            q = np.where((np.abs(q - shown) < 9) & (q >= 9), shown, q)     # black goes fully black
            shown[:] = q
        hair = self.hair[pose]
        codes = self.still[pose].copy()
        codes[self.at] = np.where(hair, hair, self.glyphs.table[q.astype(np.uint8), self.variant[self.at]])
        return codes

    def image(self, **state):
        tiles = self.glyphs.tiles[self.cells(**state)].reshape(self.rows, self.cols, self.ch, self.cw)
        art = tiles.transpose(0, 2, 1, 3).reshape(self.rows * self.ch, self.cols * self.cw)
        out = np.zeros((self.px_h, self.px_w), np.uint8)
        top, left = (self.px_h - art.shape[0]) // 2, (self.px_w - art.shape[1]) // 2
        out[top:top + art.shape[0], left:left + art.shape[1]] = art
        return Image.fromarray(out)


def lid_for(gy):
    """The upper lid rides on the eyeball: up with an upward look, well down with a downward one."""
    return 1 + (.10 if gy > 0 else .30) * gy


STILLS = {
    "centre": {}, "left": dict(gx=-1), "right": dict(gx=1),
    "up": dict(gy=1, lid=lid_for(1)), "down": dict(gy=-1, lid=lid_for(-1)),
    "half_blink": dict(lid=.45), "closed": dict(lid=0),
}

if __name__ == "__main__":
    import pathlib
    import time
    t0 = time.time()
    eye = Eye(1512, 982)
    print(f"{eye.cols}x{eye.rows} cells, built in {time.time() - t0:.1f}s")
    out = pathlib.Path(__file__).parent / "stills"
    out.mkdir(exist_ok=True)
    for name, state in STILLS.items():
        eye.image(**state).save(out / f"{name}.png")
