"""Check the one-scene landscape crops and keep the red sun out of the reading card."""
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / 'miniprogram/assets/quote-landscape'
banner = Image.open(ASSETS / 'banner.png').convert('RGB')
paper = Image.open(ASSETS / 'paper.png').convert('RGB')
assert banner.size == (1388, 144)
assert paper.size == (1388, 1280)

def red_bounds(image):
    points = [(x, y) for y in range(image.height) for x in range(image.width)
              if image.getpixel((x, y))[0] - image.getpixel((x, y))[1] >= 8
              and image.getpixel((x, y))[0] - image.getpixel((x, y))[2] >= 8]
    return (min(x for x, _ in points), min(y for _, y in points),
            max(x for x, _ in points), max(y for _, y in points)) if points else None

sun = red_bounds(banner.crop((1200, 0, banner.width, banner.height)))
assert sun and sun[0] > 0 and sun[1] < 80, f'sun must be in the upper-right banner sky, got {sun}'
title = red_bounds(banner.crop((0, 0, 1200, banner.height)))
assert title and 250 < title[0] < title[2] < 1130, 'fixed title stays in the central60 percent'
assert red_bounds(paper) is None, 'the lower reading card has no sun or red decorative mark'
for image in (banner, paper):
    colors = image.getcolors(maxcolors=100000)
    assert colors is not None
    assert not any(g > r and g > b for _, (r, g, b) in colors), 'landscape must remain neutral grey, with no green tint'
print(f'continuous landscape passed: upper-right sun {sun}, no central/card sun, no green pixels')
