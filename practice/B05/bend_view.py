"""Draw the X1 clock escape from saved top tracks, vias and exported paste apertures."""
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

INK, BOARD, TRACK, CLOCK, PAD = '#132c38', '#143c40', '#6aa9a4', '#ffcf54', '#b7d4ce'


def tile(folder):
    crop = box(38.8, 24.9, 42, 27.5)
    image = Image.new('RGB', (2304, 1872), BOARD)
    pen = ImageDraw.Draw(image)

    def paint(shape, ink):
        if shape.intersects(crop):
            pen.polygon([(round((x-38.8)*720), round((y-24.9)*720)) for x, y in shape.exterior.coords], ink)

    items = active(folder / NAME / 'pcb/PCB1.epcb2', 'PCB')
    for kind, d in items:
        if kind == 'LINE' and d['layerId'] == 1:
            line = LineString([(d[k+'X']*.0254, -d[k+'Y']*.0254) for k in ('start', 'end')])
            paint(line.buffer(d['width']*.0127), CLOCK if d['netName'] == 'IMU_SCK' else TRACK)
    with ZipFile(folder/'Gerber.zip') as z:
        for _, shape in openings(z.read('Gerber_TopPasteMaskLayer.GTP').decode()):
            paint(shape, CLOCK if shape.covers(Point(40.6, 25.4)) else PAD)
    for kind, d in items:
        if kind == 'VIA':
            point = Point(d['centerX']*.0254, -d['centerY']*.0254)
            paint(point.buffer(d['viaDiameter']*.0127), CLOCK if d['netName'] == 'IMU_SCK' else TRACK)
            paint(point.buffer(d['holeDiameter']*.0127), INK)
    return image.resize((768, 624), Image.Resampling.LANCZOS)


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
        image.paste(tile(folder), (x, 180))
        label(x+418, 182, '13', 22, CLOCK)
        label(x, 832, f'U5.13 至过孔    {result[key]["fanoutMm"]:.3f} mm', 30)
        label(x, 884, f'与 IMU_CS 最小线边距    {result[key]["traceGapMm"]:.3f} mm', 23, '#326461')
    image.save(OUT/'bend-comparison.png')


if __name__ == '__main__':
    main()
