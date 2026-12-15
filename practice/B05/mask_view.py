"""Compare the four X1 via locations against the exported top mask at the same scale."""
import os
import re
import sys
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageFont
from shapely import get_parts
from shapely.geometry import Point, box
from shapely.ops import unary_union

if __name__ == '__main__':
    if len(sys.argv) != 2 or not re.fullmatch('X1-C-9-mask-[a-f0-9]{32}', sys.argv[1]):
        raise SystemExit('Expected X1-C-9-mask-<id>')
    os.environ.update(BANYU_X1_REV='C', BANYU_X1_RUN=sys.argv[1])

from paste_via import mask_openings
from rev_c9 import OUT, baseline, comparison
from verify import require
from x1 import load

INK, MASK, OPEN, RING, HIT = '#122e3d', '#206059', '#b9e6de', '#ffda79', '#f0543c'
VIEWS = [('C1', 'C1.2', 18.69, 1.46), ('C4', 'C4.2', 11.95, 6.65),
         ('C5', 'C5.2', 6.98, 10.98), ('U5', 'U5.8 / C22.1', 38.68, 23.65)]


def tile(shapes, row, x, y):
    crop = box(x-1.2, y-.8, x+1.2, y+.8)
    holes = unary_union([s.buffer(r, quad_segs=96) if r else s for s, r in shapes if s.distance(crop) <= r])
    via = Point(row['xy'])
    ring = via.buffer(.26, quad_segs=96)
    require(crop.contains(ring) and abs(via.distance(holes) - .26 - row['top']['ringMm']) < .00001,
            'mask drawing differs from measurement')
    image = Image.new('RGB', (1440, 960), MASK)
    pen = ImageDraw.Draw(image)

    def draw(geometry, ink):
        for poly in get_parts(geometry.intersection(crop)):
            if poly.geom_type == 'Polygon' and not poly.is_empty:
                pen.polygon([(round((a-x)*600+720), round((b-y)*600+480)) for a, b in poly.exterior.coords], ink)

    draw(holes, OPEN)
    draw(ring, RING)
    draw(holes.intersection(ring), HIT)
    draw(via.buffer(.15, quad_segs=96), INK)
    return image.resize((432, 288), Image.Resampling.LANCZOS)


def main():
    data = comparison()
    require(data == load(OUT/'mask-result.json'), 'review package metrics changed')
    image = Image.new('RGB', (1920, 1080), '#ffffff')
    pen = ImageDraw.Draw(image)

    def label(x, y, value, size, bold=False, ink=INK):
        face = 'msyhbd.ttc' if bold else 'msyh.ttc'
        pen.text((x, y), value, ink, font=ImageFont.truetype('C:/Windows/Fonts/' + face, size))

    label(54, 28, 'Banyu X1    /    过孔与顶层阻焊开口', 43, True)
    for left, colour, caption in [(56, MASK, '阻焊'), (235, OPEN, '开口'), (413, RING, '目标孔环'),
                                  (630, INK, '钻孔'), (805, HIT, '孔环与开口重叠')]:
        pen.rectangle([left, 114, left+26, 140], colour)
        label(left+40, 108, caption, 24)
    label(1200, 108, '孔环外缘至开口净距  /  mm', 24)
    pen.line([(1628, 126), (1718, 126)], INK, 5)
    label(1735, 108, '0.5 mm', 24)
    for folder, rev, key, y0 in [(baseline(), 'C.8', 'before', 234), (OUT, 'C.9', 'after', 635)]:
        with ZipFile(folder/'Gerber.zip') as z:
            shapes = list(mask_openings(z.read('Gerber_TopSolderMaskLayer.GTS').decode()))
        for i, (ref, name, cx, cy) in enumerate(VIEWS):
            left = 54 + 460*i
            row = data[key]['targets'][ref]
            gap = row['top']['ringMm']
            if key == 'before':
                label(left, 175, name, 32, True)
            image.paste(tile(shapes, row, cx, cy), (left, y0))
            label(left, y0+301, rev, 29, True)
            label(left+105, y0+301, f'{gap:+.6f} mm', 29, True, '#b63d26' if gap < 0 else '#146d54')
    label(54, 1010, '两版采用相同窗口和比例。负值表示投影重叠。微小重叠以数值为准。图中仅标出本次移动的孔。', 24)
    image.save(OUT/'mask-comparison.png')


if __name__ == '__main__':
    main()
