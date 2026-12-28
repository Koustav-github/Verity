# /// script
# requires-python = ">=3.10"
# dependencies = ["fonttools[woff]==4.60.1", "shapely==2.1.2"]
# ///
"""Turns the drawings in letters.json into the site's font: uv run font.py

Each letter is a line down the middle of its stroke, so a weight is just a stroke width.
"""
import json
from pathlib import Path

from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.fontBuilder import FontBuilder
from fontTools.agl import UV2AGL
from fontTools.pens.basePen import BasePen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.svgLib.path import parse_path
from shapely import affinity
from shapely.geometry import LineString, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

HERE = Path(__file__).parent
LETTERS = json.loads((HERE / "letters.json").read_text(encoding="utf8"))
UNIT = 6.8  # font units to one drawing unit, at 1000 to the em
WEIGHTS = {"text": (400, 11.5, 23), "strong": (600, 15, 20)}  # weight, stroke, space between strokes


class Lines(BasePen):
    """Collects a path as points, with curves cut finely enough to look round at any size."""

    def __init__(self):
        super().__init__(None)
        self.lines = []

    def _moveTo(self, p):
        self.lines.append([p])

    def _lineTo(self, p):
        self.lines[-1].append(p)

    def _curveToOne(self, a, b, c):
        p = self._getCurrentPoint()
        for i in range(1, 11):
            t, s = i / 10, 1 - i / 10
            self.lines[-1].append(tuple(s**3 * p[k] + 3 * s * s * t * a[k] + 3 * s * t * t * b[k] + t**3 * c[k] for k in (0, 1)))

    def _closePath(self):
        self.lines[-1].append(self.lines[-1][0])


def outline(strokes, clip, width):
    # The drawings are for a stroke of 15. The ends that sit on a guide line move with the weight.
    half = width / 2
    guides = {-5.5: 2 - half, 32.5: 40 - half, 107.5: 100 + half, 139.5: 132 + half, 92.5: 100 + half - width * 1.1}
    shapes = []
    for d in strokes:
        pen = Lines()
        parse_path(d, pen)
        for line in pen.lines:
            points = []
            for x, y in line:
                p = (x, guides.get(round(y, 3), y))
                if not points or abs(p[0] - points[-1][0]) + abs(p[1] - points[-1][1]) > 1e-6:
                    points.append(p)
            if points[0] == points[-1]:
                # A closed ring: draw round it once more so the join is as clean as the rest.
                points.append(points[1])
            shapes.append(LineString(points).buffer(half, cap_style="flat", join_style="mitre", mitre_limit=4))
    shape = unary_union(shapes)
    if clip:
        x, y, w, h = clip
        shape = shape.intersection(box(x, guides.get(y, y), x + w, guides.get(round(y + h, 3), y + h)))
    return shape.simplify(0.04)


def glyph(shape, left):
    pen = TTGlyphPen(None)
    shape = affinity.affine_transform(shape, [UNIT, 0, 0, -UNIT, left * UNIT, 100 * UNIT])
    for part in getattr(shape, "geoms", [shape]):
        if not isinstance(part, Polygon) or part.is_empty:
            continue
        part = orient(part, -1)  # outer edges clockwise, holes the other way
        for ring in [part.exterior, *part.interiors]:
            points = [(round(x), round(y)) for x, y in ring.coords[:-1]]
            points = [p for i, p in enumerate(points) if p != points[i - 1]]
            pen.moveTo(points[0])
            for p in points[1:]:
                pen.lineTo(p)
            pen.closePath()
    return pen.glyph()


def name(c):
    return UV2AGL.get(ord(c), f"uni{ord(c):04X}")


KERN = """
@round = [a c d e g o q]; @low = [a c d e g o q m n p r s u v w x y z];
feature kern {
  pos [T Y] @low -75; pos [V W] @low -35; pos [F P] [a c d e g o q] -30;
  pos [T Y V W F P] [comma period ellipsis] -90; pos [r f] [comma period ellipsis] -70;
  pos L [T Y V W quoteright quotesingle] -80; pos r @round -30;
  pos [f] [quoteright quotesingle quotedblright parenright bracketright question] 50;
  pos t @round -20; pos f [f t a e o] -45; pos [quoteright quotesingle] s -25;
} kern;
"""

for label, (weight, stroke, gap) in WEIGHTS.items():
    side = (stroke + gap) / 2
    order, glyphs, metrics, cmap = [".notdef", "space"], {}, {}, {32: "space", 160: "space"}
    glyphs[".notdef"], metrics[".notdef"] = glyph(box(0, 2, 40, 100).difference(box(8, 10, 32, 92)), 8), (round(56 * UNIT), 0)
    glyphs["space"], metrics["space"] = TTGlyphPen(None).glyph(), (round(41 * UNIT), 0)
    for c, (width, strokes, *clip) in LETTERS.items():
        n = name(c)
        order.append(n)
        cmap[ord(c)] = n
        glyphs[n] = glyph(outline(strokes, clip[0] if clip else None, stroke), side)
        metrics[n] = (round((width + 2 * side) * UNIT), 0)
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({n: (w, getattr(glyphs[n], "xMin", 0) if glyphs[n].numberOfContours else 0) for n, (w, _) in metrics.items()})
    fb.setupHorizontalHeader(ascent=960, descent=-300)
    fb.setupNameTable({"familyName": "Verity", "styleName": "Regular" if weight == 400 else "SemiBold"})
    fb.setupOS2(version=4, sTypoAscender=960, sTypoDescender=-300, sTypoLineGap=0, usWinAscent=960, usWinDescent=300, usWeightClass=weight,
                sxHeight=round((60 + stroke / 2) * UNIT), sCapHeight=round((98 + stroke / 2) * UNIT), fsSelection=0x40 | 0x80)
    fb.setupPost(underlinePosition=-120, underlineThickness=round(stroke * UNIT * 0.7))
    addOpenTypeFeaturesFromString(fb.font, KERN)
    fb.font.flavor = "woff2"
    out = HERE / f"../site/fonts/verity-{weight}.woff2"
    fb.save(out)
    print(out.name, len(order), "characters", f"{out.stat().st_size / 1024:.1f} KB")
