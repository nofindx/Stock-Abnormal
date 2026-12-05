"""Small original market backgrounds, sharing the quote page's grey ink palette.

No numbers, recommendations or real price series. These are decorative marks.
Pillow only; outputs use indexed PNG and no font or network assets.
"""
from pathlib import Path
import sys
from PIL import ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from content.quotes.build_artwork import canvas, shape, SCALE

OUT = ROOT / 'miniprogram/assets/market-home'


def line(draw, points, fill, width=1):
    draw.line([(round(x * SCALE), round(y * SCALE)) for x, y in points], fill=fill, width=round(width * SCALE), joint='curve')


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    scene = canvas(694, 724)
    draw = ImageDraw.Draw(scene)
    # Search decoration lives on the right; input text keeps a white field.
    for x in range(442, 694, 36):
        line(draw, [(x, 4), (x, 72)], '#F4F4F4')
    for y in (20, 44, 68):
        line(draw, [(432, y), (694, y)], '#F4F4F4')
    trend = [(435, 62), (458, 55), (479, 59), (502, 43), (521, 48), (543, 30), (563, 37), (585, 22), (607, 28), (632, 12), (650, 20), (678, 8)]
    line(draw, trend, '#E7D6D3', 1.5)
    # An ink ribbon and volume bars follow the bottom edge of the Home card.
    shape(scene, (0, 724), [('L', (0, 662)), ('C', (126, 671), (174, 615), (269, 642)),
          ('C', (377, 670), (433, 591), (518, 609)), ('C', (591, 627), (635, 564), (694, 566)),
          ('L', (694, 724)), ('L', (0, 724))], '#F6F6F6')
    shape(scene, (0, 724), [('L', (0, 697)), ('C', (136, 694), (198, 669), (303, 690)),
          ('C', (448, 720), (537, 658), (694, 666)), ('L', (694, 724)), ('L', (0, 724))], '#EFEFEF')
    draw = ImageDraw.Draw(scene)
    for x, h in zip(range(526, 680, 22), (18, 32, 25, 46, 37, 53, 68)):
        draw.rectangle((x*SCALE, (706-h)*SCALE, (x+9)*SCALE, 706*SCALE), fill='#E7E7E7')
    line(draw, [(18, 679), (71, 672), (115, 682), (169, 658), (216, 665), (262, 641), (309, 651), (361, 626), (409, 634), (461, 602), (508, 614), (560, 585), (605, 594), (672, 557)], '#E3E3E3', 1.2)
    # A few restrained candlesticks stay out of the central reading field.
    for x, y, h in ((616, 520, 15), (642, 493, 22), (668, 510, 17)):
        line(draw, [(x, y-10), (x, y+h+10)], '#DEDEDE')
        draw.rectangle(((x-4)*SCALE, y*SCALE, (x+4)*SCALE, (y+h)*SCALE), outline='#DADADA', width=2)
    for name, bounds in [('search.png', (0, 0, 694, 72)), ('guide.png', (0, 84, 694, 724))]:
        image = scene.crop(tuple(n*SCALE for n in bounds)).quantize(colors=32)
        path = OUT/name
        image.save(path, optimize=True)
        print(f'{path.relative_to(ROOT)}: {path.stat().st_size} bytes')


if __name__ == '__main__':
    build()
