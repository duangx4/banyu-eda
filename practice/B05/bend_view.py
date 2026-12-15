"""Draw X1 trace edits from saved top tracks, vias and exported paste apertures."""
import os
import re
import sys
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageFont
from shapely.geometry import LineString, Point, box

if __name__ == '__main__':
    if len(sys.argv) != 2 or not re.fullmatch('X1-C-10-bend-[a-f0-9]{32}', sys.argv[1]):
        raise SystemExit('Expected X1-C-10-bend-<id>')
    os.environ.update(BANYU_X1_REV='C', BANYU_X1_RUN=sys.argv[1])

from rev_c10 import NAME, OUT, baseline, comparison
from paste_via import openings
from verify import active, require
from x1 import load

INK, BOARD, TRACK, HIGHLIGHT, PAD = '#132c38', '#143c40', '#6aa9a4', '#ffcf54', '#b7d4ce'


def tile(folder, net, origin, scale, height, pins, *, width=None, centres=False):
    x0, y0 = origin
    crop = box(x0, y0, x0+768/scale, y0+height/scale)
    image = Image.new('RGB', (2304, height*3), BOARD)
    pen = ImageDraw.Draw(image)
    tracks = []

    def xy(x, y):
        return round((x-x0)*scale*3), round((y-y0)*scale*3)

    def paint(shape, ink):
        if shape.intersects(crop):
            pen.polygon([xy(x, y) for x, y in shape.exterior.coords], ink)

    items = active(folder / NAME / 'pcb/PCB1.epcb2', 'PCB')
    for kind, d in items:
        if kind == 'LINE' and d['layerId'] == 1:
            line = LineString([(d[k+'X']*.0254, -d[k+'Y']*.0254) for k in ('start', 'end')])
            selected = d['netName'] == net and (width is None or round(d['width']*.0254, 5) == width)
            paint(line.buffer(d['width']*.0127), HIGHLIGHT if selected else TRACK)
            if selected and centres and crop.intersects(line):
                tracks.append(line)
    targets = [Point(x*.0254, -y*.0254) for ref, part in load(folder/'board.json').items()
               for pin, n, x, y, *_ in part['pads'] if n == net and ref+'.'+pin in pins]
    require(len(targets) == len(pins) and all(crop.covers(p) for p in targets), 'target pad outside view')
    with ZipFile(folder/'Gerber.zip') as z:
        for _, shape in openings(z.read('Gerber_TopPasteMaskLayer.GTP').decode()):
            paint(shape, HIGHLIGHT if any(shape.covers(p) for p in targets) else PAD)
    for line in tracks:
        pen.line([xy(x, y) for x, y in line.coords], '#8b4315', 11)
    for kind, d in items:
        if kind == 'VIA':
            point = Point(d['centerX']*.0254, -d['centerY']*.0254)
            paint(point.buffer(d['viaDiameter']*.0127), HIGHLIGHT if d['netName'] == net and width is None else TRACK)
            paint(point.buffer(d['holeDiameter']*.0127), INK)
    return image.resize((768, height), Image.Resampling.LANCZOS)


def main():
    result = comparison()
    require(result == load(OUT/'bend-result.json'), 'review data changed')
    image = Image.new('RGB', (1664, 940), 'white')
    pen = ImageDraw.Draw(image)

    def label(x, y, value, size, ink=INK):
        pen.text((x, y), value, ink, font=ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc', size))

    label(48, 30, 'Banyu X1    /    IMU_SCK 顶层走线', 43)
    pen.line((1350, 64, 1470, 64), INK, 5)
    label(1490, 45, '0.5 mm', 27)
    for x, folder, key, caption in [(48, baseline(), 'before', 'C.9     90° 折角'),
                                    (848, OUT, 'after', 'C.10     两次 45° 转向')]:
        label(x, 116, caption, 32)
        image.paste(tile(folder, 'IMU_SCK', (38.8, 24.9), 240, 624, ['U5.13']), (x, 180))
        label(x+418, 182, '13', 22, HIGHLIGHT)
        label(x, 832, f'U5.13 至过孔    {result[key]["fanoutMm"]:.3f} mm', 30)
        label(x, 884, f'与 IMU_CS 最小线边距    {result[key]["traceGapMm"]:.3f} mm', 23, '#326461')
    image.save(OUT/'bend-comparison.png')


if __name__ == '__main__':
    main()
