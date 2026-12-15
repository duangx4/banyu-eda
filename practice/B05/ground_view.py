"""Render the two X1 reference pours and selected native geometry at a common scale."""
import os
import re
import sys
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageFont
from shapely import get_parts
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

if __name__ == '__main__':
    if len(sys.argv) != 2 or not re.fullmatch('X1-C-8-ground-[a-f0-9]{32}', sys.argv[1]):
        raise SystemExit('Expected X1-C-8-ground-<id>')
    os.environ.update(BANYU_X1_REV='C', BANYU_X1_RUN=sys.argv[1])

from audit_c import fills
from board_check import copper
from paste_via import openings
from rev_c8 import baseline, comparison
from verify import active, require
from x1 import NAME, OUT, load

INK, COPPER, VOID, LINE, GAP = '#142f3e', '#21605b', '#e1e9ed', '#ffdd78', '#e34f3d'


def render(folder, clock, metrics):
    items = active(folder / NAME / 'pcb/PCB1.epcb2', 'PCB')
    vias, traces, _ = copper(load(folder / 'verification.json'), items)
    with ZipFile(folder / 'Gerber.zip') as z:
        plane = fills(z, 'InnerLayer2.G2' if clock else 'TopLayer.GTL')
        pads = [p for _, p in openings(z.read('Gerber_TopPasteMaskLayer.GTP').decode())]
    x0, y0 = 35.0, 23.8 if clock else 22.43
    crop = box(x0, y0, x0+5.2, y0+3)
    im = Image.new('RGB', (1456, 840), VOID)
    pen = ImageDraw.Draw(im)

    def xy(x, y):
        return round((x-x0)*280), round((y-y0)*280)

    def draw(shape, ink, background=VOID):
        for part in get_parts(shape.intersection(crop)):
            if part.geom_type == 'Polygon' and not part.is_empty:
                pen.polygon([xy(*p) for p in part.exterior.coords], ink)
                for ring in part.interiors:
                    pen.polygon([xy(*p) for p in ring.coords], background)

    draw(plane, COPPER)
    if clock:
        ends = vias['IMU_SCK']
        ribbon = unary_union(traces['IMU_SCK', 2]).buffer(.07)
        exposed = ribbon.difference(plane).difference(unary_union([p.buffer(.65) for p in ends]))
        require(abs(exposed.area - metrics['clock']['uncoveredMm2']) < 1e-8, 'clock overlay')
    else:
        _, net, x, y, *_ = next(row for row in load(folder/'board.json')['C22']['pads'] if row[0] == '2')
        require(net == 'GND', 'C22 return')
        pad = Point(x*.0254, -y*.0254)
        ends = [min(vias['GND'], key=pad.distance)]
        aperture, = [s for s in pads if s.covers(pad)]
        draw(aperture, '#3c8179')
        line = LineString([pad, ends[0]])
        require(abs(line.length - metrics['returns']['C22']['via']) < .00001, 'return overlay')
        ribbon = line.buffer(.036)
        exposed = line.difference(plane).buffer(.036)
        draw(pad.buffer(.08), LINE)
    draw(ribbon, LINE)
    draw(exposed, GAP)
    for centre in ends:
        draw(centre.buffer(.26), LINE)
        draw(centre.buffer(.15), INK)
    return im.resize((728, 420), Image.Resampling.LANCZOS)


def main():
    result = comparison()
    require(load(OUT/'ground-result.json') == result, 'unverified render input')
    image = Image.new('RGB', (1584, 1256), '#ffffff')
    pen = ImageDraw.Draw(image)

    def text(x, y, value, size, bold=False):
        face = 'msyhbd.ttc' if bold else 'msyh.ttc'
        pen.text((x, y), value, INK, font=ImageFont.truetype('C:/Windows/Fonts/' + face, size))

    text(48, 30, 'Banyu X1   /   地孔与时钟线改版对照', 40, True)
    for x, colour, caption in [(48, COPPER, '同版铺铜'), (275, VOID, '铺铜避空'), (502, LINE, '测量线与目标过孔'),
                               (830, GAP, '缺少参考铜的部分')]:
        pen.rectangle([x, 112, x+25, 137], colour)
        text(x+40, 107, caption, 23)
    pen.line([(1360, 118), (1500, 118)], INK, 4)
    text(1398, 127, '1 mm', 20)
    for x, rev, key, folder in [(48, 'C.7', 'before', baseline()), (808, 'C.8', 'after', OUT)]:
        values = result[key]
        ret = values['returns']['C22']
        text(x, 177, f'{rev}    C22 地端至最近地孔    {ret["via"]:.3f} mm', 28, True)
        image.paste(render(folder, False, values), (x, 229))
        text(x, 664, f'顶层地铜未覆盖的直线长度    {ret["gap"]:.3f} mm', 22)
        text(x, 729, f'{rev}    IMU_SCK 底层走线    {values["clock"]["bottomMm"]:.3f} mm', 28, True)
        image.paste(render(folder, True, values), (x, 781))
        text(x, 1213, f'L3 未覆盖的走线面积    {values["clock"]["uncoveredMm2"]:.4f} mm²', 22)
    image.save(OUT/'ground-comparison.png')


if __name__ == '__main__':
    main()
