"""Builds the "Busca Icons" font from the SVGs that icons.mjs exports for the bar.

The codepoint of an icon is U+100000 plus its position in bar-icons.json, so append
new icons at the end. Shapes with an opacity keep it through COLRv1 layers.
"""

import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from fontTools.colorLib.builder import buildCOLR, buildCPAL
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.svgLib.path import parse_path
from fontTools.ttLib.tables import otTables as ot
from pathops import FillType, LineCap, LineJoin, Path as Outline, union

FIRST = 0x100000
FOREGROUND = 0xFFFF
SCALE = 1000 / 24
ASCENT, DESCENT = 840, -160


def data(element):
    """The element as path data; the icon sets use a few basic shapes besides paths."""
    tag, get = element.tag.rsplit("}", 1)[-1], lambda name: float(element.get(name, 0))
    if tag in ("circle", "ellipse"):
        cx, cy = get("cx"), get("cy")
        rx, ry = (get("r"), get("r")) if tag == "circle" else (get("rx"), get("ry"))
        return f"M{cx - rx} {cy}A{rx} {ry} 0 1 0 {cx + rx} {cy}A{rx} {ry} 0 1 0 {cx - rx} {cy}Z"
    if tag == "rect":
        x, y, w, h = get("x"), get("y"), get("width"), get("height")
        r = min(get("rx") or get("ry"), w / 2, h / 2)
        if not r:
            return f"M{x} {y}H{x + w}V{y + h}H{x}Z"
        corner = lambda to_x, to_y: f"A{r} {r} 0 0 1 {to_x} {to_y}"
        return (f"M{x + r} {y}H{x + w - r}{corner(x + w, y + r)}V{y + h - r}{corner(x + w - r, y + h)}"
                f"H{x + r}{corner(x, y + h - r)}V{y + r}{corner(x + r, y)}Z")
    return element.get("d")


def outline(element):
    """The filled area of an element, drawn as a fill (Pro solid) or as a stroke (Free)."""
    path = Outline()
    parse_path(data(element), path.getPen())
    if element.get("stroke"):
        path.stroke(float(element.get("stroke-width", 1.5)), LineCap.ROUND_CAP, LineJoin.ROUND_JOIN, 4)
        path.convertConicsToQuads()
    elif element.get("fill-rule") == "evenodd":
        path.fillType = FillType.EVEN_ODD
    path.simplify()
    return path


def glyph(paths):
    pen = TTGlyphPen(None)
    flipped = TransformPen(Cu2QuPen(pen, 0.5, reverse_direction=True), (SCALE, 0, 0, -SCALE, 0, ASCENT))
    for path in paths:
        path.draw(flipped)
    return pen.glyph()


def main(source, target):
    names = list(json.loads((Path(__file__).parent / "bar-icons.json").read_text()))
    glyphs = {".notdef": TTGlyphPen(None).glyph()}
    colors, cmap = {}, {}
    for index, name in enumerate(names):
        root = ET.parse(source / f"{name}.svg").getroot()
        shapes = [(outline(e), float(e.get("opacity", 1))) for e in root.iter() if data(e)]
        whole = Outline()
        union([path for path, _ in shapes], whole.getPen())
        glyphs[name] = glyph([whole])
        layers = []
        for number, (path, alpha) in enumerate(shapes):
            layer = f"{name}.{number}"
            glyphs[layer] = glyph([path])
            layers.append({
                "Format": ot.PaintFormat.PaintGlyph,
                "Glyph": layer,
                "Paint": {"Format": ot.PaintFormat.PaintSolid, "PaletteIndex": FOREGROUND, "Alpha": alpha},
            })
        colors[name] = {"Format": ot.PaintFormat.PaintColrLayers, "Layers": layers}
        cmap[FIRST + index] = name

    font = FontBuilder(1000, isTTF=True)
    font.setupGlyphOrder(list(glyphs))
    font.setupCharacterMap(cmap)
    font.setupGlyf(glyphs)
    table = font.font["glyf"]
    font.setupHorizontalMetrics({n: (1000, getattr(table[n], "xMin", 0)) for n in glyphs})
    font.setupHorizontalHeader(ascent=ASCENT, descent=DESCENT)
    font.setupNameTable({"familyName": "Busca Icons", "styleName": "Regular"})
    font.setupOS2(sTypoAscender=ASCENT, sTypoDescender=DESCENT, usWinAscent=ASCENT, usWinDescent=-DESCENT)
    font.setupPost()
    glyph_map = font.font.getReverseGlyphMap()
    font.font["COLR"] = buildCOLR(colors, version=1, glyphMap=glyph_map)
    font.font["CPAL"] = buildCPAL([[(0, 0, 0, 1)]])

    target.parent.mkdir(parents=True, exist_ok=True)
    # a running bar maps the font: writing over it crashes the bar, renaming does not
    fresh = f"{target}.new"
    font.save(fresh)
    os.replace(fresh, target)
    subprocess.run(["fc-cache", "-f", str(target.parent)], check=True)
    print(f"{len(names)} icons in {target}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
