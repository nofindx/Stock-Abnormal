"""Original, font-free landscape artwork for the quote page and saved poster.

Run with Pillow. Draw ONE scene, then crop the banner and card from it.
The 12px gap is skipped, matching the native layout. No downloaded imagery.
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'miniprogram/assets/quote-landscape'
SCALE = 2


def canvas(width, height):
    return Image.new('RGB', (width * SCALE, height * SCALE), 'white')


def shape(image, start, commands, fill):
    """Sample hand-authored quadratic/cubic curves before antialiasing."""
    points = [start]
    for command in commands:
        a = points[-1]
        if command[0] == 'L':
            points.append(command[1])
        else:
            b, c, end = command[1:]
            for step in range(1, 31):
                t = step / 30
                points.append(tuple((1-t)**3*a[i] + 3*(1-t)**2*t*b[i]
                                    + 3*(1-t)*t*t*c[i] + t**3*end[i] for i in [0, 1]))
    ImageDraw.Draw(image).polygon([(round(x*SCALE), round(y*SCALE)) for x, y in points], fill)


def ripple(image, bounds, color, width=1):
    ImageDraw.Draw(image).arc(tuple(round(n*SCALE) for n in bounds), 186, 348, color, round(width*SCALE))


def finish(image, name):
    # A restrained palette keeps the two decorative assets small in the package.
    image = image.quantize(colors=96)
    path = OUT / name
    image.save(path, optimize=True)
    print(f'{path.relative_to(ROOT)}: {path.stat().st_size} bytes')


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    scene = canvas(694, 724)
    # One distant horizon continues across the banner/card split at y72..84.
    shape(scene, (0, 142), [('L', (0, 55)), ('C', (30, 49), (48, 17), (69, 31)),
          ('C', (87, 47), (105, 61), (130, 47)), ('C', (157, 28), (182, 70), (231, 82)),
          ('C', (158, 89), (91, 111), (0, 142))], '#F0F0F0')
    shape(scene, (414, 111), [('C', (470, 101), (490, 66), (514, 73)),
          ('C', (543, 79), (568, 12), (590, 31)), ('C', (617, 51), (629, 63), (654, 48)),
          ('C', (670, 32), (684, 43), (694, 53)), ('L', (694, 195)),
          ('C', (645, 139), (532, 119), (414, 111))], '#E9E9E9')
    # A single river bank falls away from those hills, along the right edge.
    shape(scene, (694, 105), [('C', (660, 113), (650, 153), (673, 193)),
          ('C', (691, 229), (676, 270), (668, 309)),
          ('C', (657, 358), (686, 392), (682, 447)),
          ('C', (681, 509), (639, 563), (614, 603)),
          ('C', (649, 605), (677, 600), (694, 590)), ('L', (694, 105))], '#F5F5F5')
    # Foreground is low shoreline and water, with NO second mountain skyline.
    shape(scene, (0, 724), [('L', (0, 674)), ('C', (52, 662), (97, 671), (148, 693)),
          ('C', (190, 709), (214, 718), (256, 724)), ('L', (0, 724))], '#F0F0F0')
    shape(scene, (426, 724), [('C', (471, 709), (510, 693), (552, 677)),
          ('C', (610, 655), (648, 646), (694, 650)), ('L', (694, 724))], '#F2F2F2')
    shape(scene, (514, 724), [('C', (563, 706), (624, 689), (694, 695)),
          ('L', (694, 724))], '#EBEBEB')
    ripple(scene, (76, 649, 602, 713), '#F1F1F1')
    ripple(scene, (139, 679, 534, 725), '#EEEEEE')
    ripple(scene, (219, 699, 469, 730), '#F3F3F3')
    # White mist leaves the central typography and reading field clear.
    mist = Image.new('RGBA', scene.size, (255, 255, 255, 0))
    mask = Image.new('L', scene.size)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((145*SCALE, -45*SCALE, 552*SCALE, 157*SCALE), fill=225)
    draw.ellipse((18*SCALE, 104*SCALE, 650*SCALE, 628*SCALE), fill=245)
    mist.putalpha(mask.filter(ImageFilter.GaussianBlur(26*SCALE)))
    scene = Image.alpha_composite(scene.convert('RGBA'), mist).convert('RGB')
    # Put the small vermilion sun above the distant right ridge, entirely in
    # the banner crop; the reading card stays free of a central sun motif.
    halo = Image.new('RGBA', scene.size, (255, 255, 255, 0))
    halo_mask = Image.new('L', scene.size)
    ImageDraw.Draw(halo_mask).ellipse((624*SCALE, 4*SCALE, 660*SCALE, 40*SCALE), fill=95)
    halo.putalpha(halo_mask.filter(ImageFilter.GaussianBlur(7*SCALE)))
    scene = Image.alpha_composite(scene.convert('RGBA'), halo).convert('RGB')
    draw = ImageDraw.Draw(scene)
    draw.ellipse((632*SCALE, 12*SCALE, 652*SCALE, 32*SCALE), fill='#E8C7C2')
    draw.ellipse((637*SCALE, 17*SCALE, 647*SCALE, 27*SCALE), fill='#EBD0CC')
    # The river's lower edge also carries quiet market-volume marks. Keep all
    # marks neutral and below the reading field; they are decorative, not data.
    for x, height in zip(range(562, 670, 18), (10, 19, 14, 28, 23, 36)):
        draw.rectangle((x*SCALE, (705-height)*SCALE, (x+5)*SCALE, 705*SCALE), fill='#E6E6E6')
    # Quantize the master once so the two slices share exactly the same colours.
    scene = scene.quantize(colors=96).convert('RGB')
    banner = scene.crop((0, 0, 694*SCALE, 72*SCALE)).convert('RGBA')
    title = Image.open(Path(__file__).with_name('banner-title.png')).convert('RGBA')
    if title.size != banner.size:
        raise ValueError('Unexpected fixed banner artwork size')
    finish(Image.alpha_composite(banner, title).convert('RGB'), 'banner.png')
    finish(scene.crop((0, 84*SCALE, 694*SCALE, 724*SCALE)), 'paper.png')


if __name__ == '__main__':
    build()
