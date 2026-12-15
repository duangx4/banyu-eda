"""Two pairs of saved X1 top-layer views. Each row has its own scale bar."""
import os
import re
import sys

from PIL import Image, ImageDraw, ImageFont

if __name__ == '__main__':
    if len(sys.argv) != 2 or not re.fullmatch('X1-C-11-power-[a-f0-9]{32}', sys.argv[1]):
        raise SystemExit('Expected X1-C-11-power-<id>')
    os.environ.update(BANYU_X1_REV='C', BANYU_X1_RUN=sys.argv[1])

from rev_c11 import USB, VOS, baseline, comparison
from bend_view import INK, tile
from verify import require
from x1 import OUT, load


def main():
    result = comparison()
    require(result == load(OUT/'power-bends-result.json'), 'review report changed')
    image = Image.new('RGB', (1664, 1480), 'white')
    pen = ImageDraw.Draw(image)

    def text(x, y, message, size=30, ink=INK):
        pen.text((x, y), message, ink, font=ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc', size))

    text(48, 26, 'Banyu X1    /    电源支线与反馈线', 44)
    text(48, 112, 'C.10    改版前', 35)
    text(848, 112, 'C.11    改版后', 35, '#156857')
    folders = [(48, baseline(), result['before']), (848, OUT, result['after'])]
    for y, net, origin, scale, pins, width, caption, key in [
        (191, USB, (16.4, 2.12), 160, ['C1.1', 'U3.6'], None, 'USB_5V   C1.1 至 U3.6', 'bypassMm'),
        (821, VOS, (8.16, 4.77), 120, ['C4.1', 'U4.6'], .17, 'VOS    C4.1 至 U4.6', 'senseMm'),
    ]:
        for x, folder, metrics in folders:
            text(x, y, f'{caption}    {metrics[key]:.3f} mm', 27)
            pen.line((x+657-scale, y+22, x+657, y+22), INK, 4)
            text(x+675, y+4, '1 mm', 24)
            image.paste(tile(folder, net, origin, scale, 528, pins, width=width, centres=True), (x, y+55))
    text(48, 1421, '黄色标出目标走线和两端钢网开口，细线为走线中心线。每行左右同尺度，标注为两端之间的顶层线长。', 24, '#326461')
    image.save(OUT/'power-bends.png')


if __name__ == '__main__':
    main()
