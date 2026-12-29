#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy", "lz4", "zstandard"]
# ///
"""livearea.py -- The bubble and the LiveArea, from the pictures of the user's own disc

Usage: livearea.py <folder>

Writes icon0.png (128x128), bg.png (840x500) and startup.png (280x158), 256 colours as the console asks.
Uses the HD pictures of hd_menus.py (work/hd/out/menus) when they are there, and the disc's own when not.
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hd_menus  # noqa: E402

out = sys.argv[1]
CARDS = [f"xafeload-{i:03d}" for i in range(26)]          # a legend each, all over the same rays
LOGO_BOX = (330, 250, 970, 640)
LOGO, STRETCH, BONAFIDE = "xafeload-034", "xafeload-037", "xafeload-044"
PANEL = (128, 164, 1154, 676)                              # the rays inside the card's frame
AXIS = 650                                                 # the column they are symmetrical about
DUNK, DUNK_BOX = "xafeload-031", (400, 163, 1130, 575)     # the picture of the start button, clear of the frame and its star
# The magazines' corners: top left, top right, bottom right, bottom left
QUAD = {STRETCH: ((510, 185), (1030, 69), (1186, 771), (665, 885)), BONAFIDE: ((472, 181), (951, 1), (1250, 676), (673, 876))}

pics = hd_menus.pictures()
JOBS = {j[0]: j for j in hd_menus.jobs(pics)}


def screen(name):
	"""A whole loading screen, put together from its strips"""
	_, _, s, places = JOBS[name]
	c = Image.new("RGB", (1280, 1024))
	for id, x, y in places:
		p = pics[id]
		f = os.path.join(hd_menus.OUT, p.name + ".png")
		im = Image.open(f) if os.path.exists(f) else Image.fromarray(p.rgba)
		k = 1280 // 640
		c.paste(im.convert("RGB").resize((p.w * k, p.h * k), Image.LANCZOS), (x * k, y * k))
	return c


def save(im, name):
	im.convert("RGB").quantize(256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG).save(f"{out}/{name}", optimize=True)


def paste(bg, im, width, cx, cy, shadow):
	"""im at that width, centred, over a soft black copy of itself"""
	im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
	x, y = round(cx - im.width / 2), round(cy - im.height / 2)
	layer = Image.new("L", bg.size)
	layer.paste(im.getchannel("A"), (x, y))
	soft = layer.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(shadow)).point(lambda v: min(255, int(v * 1.3)))
	bg.paste((6, 3, 8), (0, 0), soft)
	bg.paste(im.convert("RGB").filter(ImageFilter.UnsharpMask(1, 50, 2)), (x, y), im.getchannel("A"))


def cut_logo():
	"""The logo ends in a closed white line: whatever the outside reaches without crossing it is background"""
	im = screen(LOGO).crop(LOGO_BOX)
	white = np.asarray(im).min(axis=2) > 120
	zones, _ = ndimage.label(~white)
	inside = zones != zones[0, 0]
	zones, n = ndimage.label(inside)                       # (only the logo, not the crumbs around it)
	inside = zones == 1 + np.argmax(ndimage.sum(inside, zones, range(1, n + 1)))
	cut_logo.mask = Image.fromarray((inside * 255).astype(np.uint8))
	im.putalpha(Image.fromarray((inside * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(.8)))
	return im.crop(im.getchannel("A").point(lambda v: 255 * (v > 24)).getbbox())


def magazine(name):
	im, k = screen(name), 4
	mask = Image.new("L", (im.width * k, im.height * k))
	ImageDraw.Draw(mask).polygon([(x * k, y * k) for x, y in QUAD[name]], fill=255)
	im.putalpha(mask.resize(im.size, Image.LANCZOS))
	return im.crop(im.getchannel("A").getbbox())


def rays(size, width):
	"""What the cards have in common, without the legends, `width` texels of it"""
	x = (rays.panel.width - width) // 2
	return rays.panel.crop((x, 0, x + width, rays.panel.height)).resize(size, Image.LANCZOS)


# The logo's card is the clean one; behind the logo, what most of the legends' cards show there.
# Its left half has the blue star of the frame on top, so the right one is used twice.
clean = screen(LOGO).crop(PANEL)
common = Image.fromarray(np.median(np.stack([np.asarray(screen(n).crop(PANEL)) for n in CARDS]), axis=0).astype(np.uint8))
hole = Image.new("L", clean.size)
logo = cut_logo()
hole.paste(cut_logo.mask, (LOGO_BOX[0] - PANEL[0], LOGO_BOX[1] - PANEL[1]))
clean.paste(common, (0, 0), hole.filter(ImageFilter.MaxFilter(13)).filter(ImageFilter.GaussianBlur(2)))
half = clean.crop((AXIS - PANEL[0], 0, clean.width, clean.height))
rays.panel = Image.new("RGB", (2 * half.width, half.height))
rays.panel.paste(half, (half.width, 0))
rays.panel.paste(half.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (0, 0))
rays.panel = rays.panel.point(lambda v: min(255, int(v * 1.35)))

# Background: nothing that matters under the start button (x 280-560, y 139-297) nor in the 44 rows of the system's bar
bg = rays((840, 500), 940)
paste(bg, magazine(STRETCH), 290, 137, 262, 12)
paste(bg, magazine(BONAFIDE), 306, 708, 262, 12)
paste(bg, logo, 292, 420, 398, 10)
save(bg, "bg.png")

save(screen(DUNK).crop(DUNK_BOX).resize((280, 158), Image.LANCZOS).filter(ImageFilter.UnsharpMask(.8, 50, 2)), "startup.png")

# Bubble: Stretch straightened out of his cover, and the logo
q = QUAD[STRETCH]
face = screen(STRETCH).transform((520, 720), Image.Transform.QUAD, [v for i in (0, 3, 2, 1) for v in q[i]], Image.BICUBIC)
ic = face.crop((0, 145, 390, 535)).resize((512, 512), Image.LANCZOS)
paste(ic, logo, 340, 250, 390, 12)
save(ic.resize((128, 128), Image.LANCZOS).filter(ImageFilter.UnsharpMask(.6, 60, 1)), "icon0.png")
