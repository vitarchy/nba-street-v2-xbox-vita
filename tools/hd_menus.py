#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow"]
# ///
"""hd_menus.py -- HD textures of the menus, the loading screens, the scoreboard and the lettering

Usage: hd_menus.py src               the game's own pictures into work/hd/src/menus, work/hd/menus.json and our lines of work/hd/never.txt
       hd_menus.py build [text]      makes what is missing in work/hd/out/menus (with <text>: only the jobs whose name has it, again)
       hd_menus.py sheet [text]      work/hd/sheets/menus-*.png: the game's on the left, not smoothed; ours on the right
       hd_menus.py check             sizes, names, mean colour, alpha and seams of all that was made

How things are on the disc (fe/*.bin, xldscrn.bin, xpreload.bin): SHPX files without a name, called here by their order: xafebg-012-0000.
  Backgrounds   xafebg: three pictures side by side, 128 + 128 + 64 = 320 x 240, for the whole screen: x4. xafeload: five by two of 128x256,
                640 x 480: x2. Each is put together, enlarged as one and cut again, so that the pieces meet.
  Palettes      xpal_fe.bin and xpal_gm.bin have other palettes for four pictures (PALETTES); the key has the palette in it, so there
                is one picture for each. Seen in the desktop build with NBA2_HD_DUMP: nothing else changes its palette.
  Letters       xfontsen.bin: ten sheets of alpha alone (format 1F, rows, any height), two with a palette. The small ones are set again
                with the letters of the biggest of the same typeface.
What is not touched goes to never.txt: whatever shows a player, real or made up. Where such a piece meets one of ours, ours fades to the
game's own texels before the edge.
"""
import collections
import fcntl
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

P = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(P, "tools"))
import hd_tex  # noqa: E402

HD = os.path.join(P, "work/hd")
SRC, OUT, SHEETS = os.path.join(HD, "src/menus"), os.path.join(HD, "out/menus"), os.path.join(HD, "sheets")
PHOTO, DRAWN = "4xLSDIRCompactC3", "realesr-animevideov3-x4"
PAD = 8             # texels added round a picture before the model sees it, cut off afterwards
FADE = 20           # texels over which ours turns into the game's own next to a piece that stays
BATCH = 24          # pictures a run of the model
# Picture: the file with its other palettes and which SHPX of it
PALETTES = {"xacommon-000-0002": (("xpal_gm", 0), ("xpal_fe", 0)), "xafescrn-001-0000": (("xpal_fe", 1),),
	"xafescrn-000-0004": (("xpal_fe", 2),), "xafescrn-000-0002": (("xpal_fe", 3),)}
A8 = 0x64           # (a sheet of letters: alpha alone, in rows; NV2A format 1F)


# ---------------------------------------------------------------- the disc

class Pic:
	"""One picture as the GPU gets it: id, key, format, RGBA"""

	def __init__(self, id, path, w, h, nv, key, rgba, levels=1, pal=None):
		self.id, self.path, self.w, self.h, self.nv, self.key, self.rgba, self.levels, self.pal = id, path, w, h, nv, key, rgba, levels, pal
		self.name = f"{key:08X}_{w}x{h}_f{nv:02X}"


def swizzle_map(w, h):
	x, y = np.meshgrid(np.arange(w), np.arange(h))
	out, shift, bit = np.zeros((h, w), np.int64), 0, 1
	while bit < w or bit < h:
		for v, side in ((x, w), (y, h)):
			if bit < side:
				out |= ((v & bit) != 0).astype(np.int64) << shift
				shift += 1
		bit <<= 1
	return out


def decode(w, h, data, pal=None, morton=True):
	a = np.frombuffer(pal, np.uint8).reshape(256, 4)[np.frombuffer(data, np.uint8)] if pal else np.frombuffer(data, np.uint8).reshape(-1, 4)
	if morton:
		a = a[swizzle_map(w, h).ravel()]
	return np.ascontiguousarray(a.reshape(h, w, 4)[:, :, [2, 1, 0, 3]])


def palettes():
	out, n = {}, collections.Counter()
	for path, d in hd_tex.files():
		if path.startswith("fe/xpal_"):
			name = path.split("/")[1].split(".")[0]
			for i in range(struct.unpack("<I", d[8:12])[0]):
				o = struct.unpack("<I", d[20 + 8 * i:24 + 8 * i])[0]
				count = struct.unpack("<H", d[o + 4:o + 6])[0]
				out.setdefault((name, n[name]), []).append(d[o + 16:o + 16 + 4 * count].ljust(1024, b"\0"))
			n[name] += 1
	return out


def pictures():
	"""Every picture of the menus, by id, in the disc's order"""
	out, n, pals = {}, collections.Counter(), palettes()
	for path, d in hd_tex.files():
		if not path.startswith(("fe/", "xldscrn", "xpreload")) or path.startswith("fe/xpal_"):
			continue
		archive = (path.split("/")[1] if "/" in path else path).split(".")[0]
		if d[:4] == b"FNTX":
			i = n[archive]
			n[archive] += 1
			o = struct.unpack("<I", d[28:32])[0]
			w, h = struct.unpack("<2H", d[o + 4:o + 8])
			data = d[o + 16:o + 16 + w * h]
			k = hd_tex.key(data, w * h // 4)
			if d[o] == A8:
				a = np.full((h, w, 4), 255, np.uint8)
				a[:, :, 3] = np.frombuffer(data, np.uint8).reshape(h, w)
				p = Pic(f"font-{i:03d}-0000", path, w, h, 0x1F, k, a)
			else:
				s = o + int.from_bytes(d[o + 1:o + 4], "little")
				count = struct.unpack("<H", d[s + 4:s + 6])[0]
				pal = d[s + 16:s + 16 + 4 * count].ljust(1024, b"\0")
				p = Pic(f"font-{i:03d}-0000", path, w, h, 0x0B, hd_tex.key(pal, 256, k), decode(w, h, data, pal))
			p.file = d
			out[p.id] = p
			continue
		if d[:4] != b"SHPX":
			continue
		i = n[archive]
		n[archive] += 1
		for t in hd_tex.shapes(path, d):
			id = f"{archive}-{i:03d}-{t.path.split('/')[-1]}"
			if id in out:
				id += f"-{t.w}x{t.h}"
			k = hd_tex.key(t.data, t.size0 // 4)
			where = f"{path.split('//')[0].rstrip('/')} no. {i}, {t.path.split('/')[-1]}"
			if t.fmt == "P8":
				out[id] = Pic(id, where, t.w, t.h, t.nv, hd_tex.key(t.pal, 256, k), decode(t.w, t.h, t.data, t.pal, t.morton), t.levels)
				for group in PALETTES.get(id, ()):
					for j, pal in enumerate(pals[group]):
						q = Pic(f"{id}+{group[0]}-{group[1]}-{j}", where + f" with palette {group[0]} {group[1]}/{j}", t.w, t.h, t.nv,
							hd_tex.key(pal, 256, k), decode(t.w, t.h, t.data, pal, t.morton), t.levels)
						out[q.id] = q
			else:
				out[id] = Pic(id, where, t.w, t.h, t.nv, k, decode(t.w, t.h, t.data, None, t.morton), t.levels)
	return out


# ---------------------------------------------------------------- enlarging

def bleed(a, steps=2 * PAD):
	"""Colour of the texels next to see-through ones spread under them, so the model sees no dark rim"""
	rgb, known = a[:, :, :3].astype(np.float32), a[:, :, 3] > 0
	if known.all() or not known.any():
		return a[:, :, :3]
	mean = rgb[known].mean(axis=0)
	for _ in range(steps):
		total, count = np.zeros_like(rgb), np.zeros(known.shape, np.float32)
		k = np.pad(known, 1).astype(np.float32)
		c = np.pad(rgb, ((1, 1), (1, 1), (0, 0))) * k[:, :, None]
		for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
			at = (slice(1 + dy, k.shape[0] - 1 + dy), slice(1 + dx, k.shape[1] - 1 + dx))
			total += c[at]
			count += k[at]
		new = ~known & (count > 0)
		rgb[new] = total[new] / count[new][:, None]
		known = known | new
	rgb[~known] = mean
	return rgb.astype(np.uint8)


def resize(a, size, how):
	"""A float array (h, w) or (h, w, n), any size"""
	if a.ndim == 2:
		return np.asarray(Image.fromarray(a.astype(np.float32), "F").resize(size, how))
	return np.dstack([resize(a[:, :, c], size, how) for c in range(a.shape[2])])


def true_to(big, small, lo=None, hi=None):
	"""big with its mean over each of the game's texels put back to the game's value: tone stays, and pieces that meet still do"""
	h, w = small.shape[:2]
	off = small.astype(np.float32) - resize(big, (w, h), Image.BOX)
	out = big + resize(off, (big.shape[1], big.shape[0]), Image.BICUBIC)
	return np.clip(out, 0 if lo is None else lo, 255 if hi is None else hi)


def around(a, f):
	"""Smallest (or biggest) value of the 3x3 texels round each"""
	im = [Image.fromarray(a[:, :, c]) for c in range(a.shape[2])]
	return np.dstack([np.asarray(i.filter(f(3))) for i in im])


def crisp(a, scale, k=None):
	"""Drawings, letters and alpha, without a model: smooth curves, edges as narrow as the picture's size allows, no value that was not there"""
	flat = a.ndim == 2
	a = a[:, :, None] if flat else a
	h, w = a.shape[:2]
	size = (w * scale, h * scale)
	pad = np.pad(a, ((2, 2), (2, 2), (0, 0)), "edge")
	psize = ((w + 4) * scale, (h + 4) * scale)
	lo, hi = (resize(around(pad, f), psize, Image.BILINEAR) for f in (ImageFilter.MinFilter, ImageFilter.MaxFilter))
	v = resize(pad, psize, Image.BICUBIC)
	span = np.maximum(hi - lo, 1e-3)
	t = np.clip(((v - lo) / span - .5) * (k or scale) + .5, 0, 1)
	out = lo + span * t
	out = true_to(out, pad, lo, hi)
	cut = 2 * scale
	out = np.rint(out[cut:cut + size[1], cut:cut + size[0]]).astype(np.uint8)
	return out[:, :, 0] if flat else out


def model(batch, name):
	"""{id: array (h, w, 3)} through tools/upscale.sh, x4"""
	out = {}
	with tempfile.TemporaryDirectory(dir=HD) as tmp:
		os.makedirs(tmp + "/in")
		for i, a in enumerate(batch.values()):
			Image.fromarray(np.pad(a, ((PAD, PAD), (PAD, PAD), (0, 0)), "edge")).save(f"{tmp}/in/{i:03d}.png")
		r = subprocess.run(["nice", os.path.join(P, "tools/upscale.sh"), tmp + "/in", tmp + "/out", name], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
			env={**os.environ, "TMPDIR": tmp})          # (/tmp has a quota that several sessions share)
		bad = r.stderr.split("STILL WRONG:")[1].split() if "STILL WRONG:" in r.stderr else []
		for i, (id, a) in enumerate(batch.items()):
			f = f"{tmp}/out/{i:03d}.png"
			if f"{i:03d}.png" in bad or not os.path.exists(f):
				print(f"{id}: the model failed", file=sys.stderr)
				continue
			h, w = a.shape[:2]
			big = np.array(Image.open(f).convert("RGB"))[PAD * 4:PAD * 4 + h * 4, PAD * 4:PAD * 4 + w * 4]
			off = np.abs(resize(big, (max(1, w // 16), max(1, h // 16)), Image.BOX) - resize(a, (max(1, w // 16), max(1, h // 16)), Image.BOX)).max()
			if off > 30:            # (black or mixed-up tiles)
				print(f"{id}: the model's picture is wrong by {off:.0f}", file=sys.stderr)
				continue
			out[id] = big
	return out


def finish(a, big, scale):
	"""The model's x4 colour (or None: crisp) with the picture's alpha, at x<scale>"""
	h, w = a.shape[:2]
	size = (w * scale, h * scale)
	seen = bleed(a)
	if big is None:
		rgb = crisp(seen, scale).astype(np.float32)
	else:
		rgb = big.astype(np.float32) if scale == 4 else resize(big, size, Image.LANCZOS)
		rgb = true_to(rgb, seen)
	alpha = crisp(a[:, :, 3], scale) if a[:, :, 3].min() < 255 else np.full((size[1], size[0]), 255, np.uint8)
	# (under what cannot be seen, the game's own colour, but for the texels that filtering brings to the edge)
	if alpha.min() == 0:
		near = np.asarray(Image.fromarray((alpha > 0).astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(5))) > 0
		rgb = np.where(near[:, :, None], rgb, np.asarray(Image.fromarray(a[:, :, :3]).resize(size, Image.NEAREST), np.float32))
	return np.dstack([np.rint(np.clip(rgb, 0, 255)).astype(np.uint8), alpha])


def ink(a):
	"""How much of each texel is lettering or outline (0-1): what stands out of the 5x5 round it by far more than paper or cloth does"""
	grey = Image.fromarray(a[:, :, :3]).convert("L")
	span = np.asarray(ImageChops.subtract(grey.filter(ImageFilter.MaxFilter(3)), grey.filter(ImageFilter.MinFilter(3))), np.float32)
	return np.clip((span - 45) / 30, 0, 1)


# ---------------------------------------------------------------- letters

FAMILY = {f"font-{i:03d}-0000": "font-004-0000" for i in (0, 1, 2, 3, 7, 11)}    # sheet: the biggest of its typeface
RIMMED = {"font-005-0000": "font-006-0000"}     # the same for white letters with a black rim of one hard texel


def letters(p):
	"""{character: (x, y, w, h)} of a sheet"""
	count, at = struct.unpack("<H", p.file[10:12])[0], struct.unpack("<I", p.file[20:24])[0]
	out = {}
	for i in range(count):
		c, w, h, x, y = struct.unpack("<HBBHH", p.file[at + 12 * i:at + 12 * i + 8])
		if w and h:
			out[c] = (x, y, w, h)
	return out


def set_again(small, big, size, own=None):
	"""A sheet of letters set again, at size, with those of the biggest sheet of its typeface, each where and as big as it was"""
	own = small.rgba[:, :, 3] if own is None else own
	w, h = size
	sx, sy = w / small.w, h / small.h
	base = np.asarray(Image.fromarray(crisp(own, 4)).resize(size, Image.LANCZOS)).copy()
	source, k, m = Image.fromarray(crisp(np.pad(big.rgba[:, :, 3], 2), 4)), 4, 2
	table = letters(big)
	kept, errors = [], []
	for c, (x, y, gw, gh) in letters(small).items():
		cell = own[y:y + gh, x:x + gw].astype(np.float32)
		if c not in table:
			kept.append(c)
			continue
		bx, by, bw, bh = table[c]
		patch = source.crop([v * k for v in (bx, by, bx + bw + 2 * m, by + bh + 2 * m)])
		clean = Image.new("L", patch.size)        # (nothing of the letters next to it)
		clean.paste(patch.crop((m * k - 2, m * k - 2, (m + bw) * k + 2, (m + bh) * k + 2)), (m * k - 2, m * k - 2))

		def render(q, rx, ry, over=4):
			"""The letter into the cell, rx by ry pixels a texel; q: its box in the cell's texels"""
			W, H = round(gw * rx) * over, round(gh * ry) * over
			ax, ay = bw * k / ((q[2] - q[0]) * W / gw), bh * k / ((q[3] - q[1]) * H / gh)
			im = clean.transform((W, H), Image.AFFINE, (ax, 0, m * k - q[0] * W / gw * ax, 0, ay, m * k - q[1] * H / gh * ay), Image.BILINEAR)
			return np.asarray(im.resize((W // over, H // over), Image.BOX), np.float32)

		def error(q):
			return float(np.abs(render(q, 1, 1) - cell).mean())

		q = [0.0, 0.0, float(gw), float(gh)]
		best = error(q)
		for step in (.5, .25, .12):
			better = True
			while better:
				better = False
				for i in range(4):
					for s in (-step, step):
						r = list(q)
						r[i] += s
						if r[2] - r[0] > 1 and r[3] - r[1] > 1 and abs(r[i] - (0, 0, gw, gh)[i]) <= 1.5 and (e := error(r)) < best - .02:
							q, best, better = r, e, True
		if best > 22:       # (another shape: the small sheet's own, enlarged)
			kept.append(c)
			continue
		errors.append(best)
		x0, y0, x1, y1 = round(x * sx), round(y * sy), round((x + gw) * sx), round((y + gh) * sy)
		base[y0:y1, x0:x1] = np.asarray(Image.fromarray(render(q, sx, sy)).resize((x1 - x0, y1 - y0), Image.BILINEAR)).clip(0, 255).astype(np.uint8)
	print(f"{small.id}: {len(errors)} letters set again (mean difference {np.mean(errors):.1f}), {len(kept)} enlarged: " + "".join(map(chr, kept)))
	return base


def rimmed(small, big, size, over=4):
	"""A sheet of white letters with a black rim: the white set again, and a round rim a texel wide drawn round it"""
	white = small.rgba[:, :, 0] * (small.rgba[:, :, 3] > 0)
	large = set_again(small, big, (size[0] * over // 2, size[1] * over // 2), white)
	r = large.shape[0] / small.h        # pixels a texel
	# (no rim in another letter's box, as in the game's)
	room = np.zeros_like(large)
	for x, y, w, h in letters(small).values():
		room[round(y * r):round((y + h) * r), round(x * r):round((x + w) * r)] = 255
	n = int(np.ceil(r))
	pad = np.pad(large, n)
	want, best = float(small.rgba[:, :, 3].mean()), None
	for rim in (1, .9, .8, .7, .6, .5):        # (as wide as makes the letters cover what they did)
		v = np.zeros_like(large)
		for dy in range(-n, n + 1):
			for dx in range(-n, n + 1):
				if dx * dx + dy * dy <= (rim * r) ** 2:
					v = np.maximum(v, pad[n + dy:n + dy + large.shape[0], n + dx:n + dx + large.shape[1]])
		v = np.minimum(v, room)
		if best is None or abs(v.mean() - want) < best:
			best, shape = abs(float(v.mean()) - want), v
	white, shape = (np.asarray(Image.fromarray(v).resize(size, Image.BOX), np.float32) for v in (large, shape))
	out = np.zeros((size[1], size[0], 4), np.uint8)
	out[:, :, :3] = np.rint(np.clip(white / np.maximum(shape, 1), 0, 1) * 255)[:, :, None]
	out[:, :, 3] = np.rint(shape)
	return out


# ---------------------------------------------------------------- the Vita's buttons

SQUEEZE = (960 / 640) / (544 / 480)     # the screen is stretched this much wider: what is round has to be narrower in the picture
# On the sheet of buttons (xacommon-001-0000): what, the box that goes away, the middle and size of what comes
BUTTONS = [("cross", 2, 2, 30, 30, 16, 16, 19, 19), ("triangle", 34, 2, 62, 30, 48, 16, 19, 19), ("circle", 2, 34, 30, 60, 16, 48, 19, 19), ("square", 34, 34, 62, 60, 48, 48, 19, 19),
	("l", 66, 2, 94, 30, 79.5, 16, 17, 17), ("r", 98, 2, 126, 30, 111.5, 16, 17, 17),
	("select", 2, 62, 31, 94, 16.5, 77, 27, 17), ("start", 33, 62, 64, 94, 48.5, 77, 27, 17), ("touchl", 2, 98, 30, 126, 16, 112, 21, 18), ("touchr", 34, 98, 62, 126, 48, 112, 21, 18),
	("arrow2", 130, 2, 158, 30, 144, 16, 19, 19), ("arrow3", 162, 2, 190, 30, 176, 16, 19, 19), ("arrow0", 194, 2, 222, 30, 208, 16, 19, 19), ("arrow1", 226, 2, 254, 30, 240, 16, 19, 19),
	("dpad", 89, 34, 125, 73, 106.5, 53, 33, 33), ("lstick", 129, 34, 166, 70, 147.5, 52, 31, 31), ("rstick", 168, 34, 205, 70, 186.5, 52, 31, 31),
	# A stick pressed, which here is a touch of the screen. Where the word PRESS was: the control layout writes "Touch" before it
	("frontl", 96, 79, 166, 115, 113, 97, 32, 30), ("frontr", 176, 79, 247, 115, 193, 97, 32, 30)]


def buttons(a, scale=2):
	import vitadraw
	out = Image.fromarray(finish(a, None, scale))
	for what, x0, y0, x1, y1, cx, cy, w, h in BUTTONS:
		g = vitadraw.glyph(what)
		k = min(w * scale / (g.width / SQUEEZE), h * scale / g.height)
		g = g.resize((round(g.width / SQUEEZE * k), round(g.height * k)), Image.LANCZOS)
		out.paste((0, 0, 0, 0), (x0 * scale, y0 * scale, x1 * scale, y1 * scale))
		at = (round(cx * scale - g.width / 2), round(cy * scale - g.height / 2))
		cell = Image.new("RGBA", ((x1 - x0) * scale, (y1 - y0) * scale))
		here = (at[0] - x0 * scale, at[1] - y0 * scale)
		cell.paste(g, here)
		glow = cell.getchannel("A").filter(ImageFilter.GaussianBlur(scale)).point(lambda v: v * 6 // 10)
		dark = Image.merge("RGBA", [Image.new("L", cell.size, 0)] * 3 + [glow])
		out.paste(Image.alpha_composite(dark, cell), (x0 * scale, y0 * scale))
	return np.array(out)


def console(a, scale, rim=None):
	"""The Vita where the pad was, as wide as it; rim: colour of the line round it"""
	import vitadraw
	x0, y0, x1, y1 = Image.fromarray(a).getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox()
	v = vitadraw.console()
	edge = 3 * scale if rim else 0
	w = (x1 - x0) * scale - 2 * edge
	h = round(w * v.height / v.width * SQUEEZE)
	v = v.resize((w, h), Image.LANCZOS)
	out = Image.new("RGBA", (a.shape[1] * scale, a.shape[0] * scale))
	at = (x0 * scale + edge, round((y0 + y1) * scale / 2 - h / 2))
	if rim:
		solid = Image.new("L", out.size)
		solid.paste(v.getchannel("A"), at)
		solid = solid.filter(ImageFilter.MaxFilter(2 * edge - 1)).filter(ImageFilter.GaussianBlur(scale * .5))
		out = Image.merge("RGBA", [Image.new("L", out.size, c) for c in rim] + [solid])
	out.alpha_composite(v, at)
	return np.array(out)


# ---------------------------------------------------------------- what is done to each

def hexes(first, last):
	return {f"{i:04x}" for i in range(first, last + 1)}


# Loading screens (xafeload): columns with a player, above and below
HEROES = {0: "34 34", 1: "23 234", 2: "234 3", 3: "234 234", 4: "234 3", 5: "234 34", 6: "34 234", 7: "234 23", 8: "234 234", 9: "234 23", 10: "123 23",
	11: "234 234", 12: "23 23", 13: "12 123", 14: "23 234", 15: "1234 234", 16: "12 12", 17: "23 23", 18: "23 23", 19: "234 234", 20: "23 23", 21: "3 3",
	22: "23 23", 23: "23 23", 24: "23 3", 25: "234 234", 26: "123 123", 27: "123 12", 28: "123 123", 29: "23 23", 30: "123 123", 31: "234 234", 32: "23 23", 33: "123 123"}
HEROES.update({i: "234 234" for i in range(35, 47)})      # (the magazine's covers)


def never(id):
	"""Why a picture stays as the disc has it, if it does"""
	archive, i, name = id.split("+")[0].split("-")[:3]
	i = int(i)
	if archive == "xaports" and not 176 <= i <= 182:
		return "portrait of a player"
	if archive == "xaferwd" and (i <= 30 or 67 <= i <= 71 or i == 73):
		return "card with a player"
	if archive == "xafescrn" and i == 2 and name in hexes(1, 0x1E) | hexes(0x60, 0x63):
		return "card with a player"
	if archive == "xafebg" and i in (1, 2, 48, 54, 60, 90) or archive == "xafebgex" and i in (12, 13, 15) or archive == "xafebgex" and i == 14 and name in ("0000", "0001"):
		return "panel with players"
	if archive == "xldscrn":
		return "first loading screen: Jordan, Erving and another player, drawn"
	if archive == "xafeload":
		column, row = int(name, 16) % 5, int(name, 16) // 5
		if str(column) in HEROES.get(i, " ").split(" ")[row]:
			return "loading screen: piece with a player"


def left(id):
	"""Why a picture is not enlarged although it could be"""
	archive, i, name = id.split("+")[0].split("-")[:3]
	if archive == "EXPLODE":
		return "a puff of smoke of 32x32: an enlargement shows nothing the filter does not"
	if archive == "xafebg" and int(i) in (24, 25, 26) or archive == "xafebgex" and int(i) == 14:
		return "a gradient: nothing to enlarge"


def jobs(pics):
	"""(name, how, scale, [(id, x, y)]): what is enlarged as one. how: photo, drawn, card, crisp, font, buttons, console"""
	for i in range(0, 105, 3):
		if i == 51:
			yield "xafebg-051", "card", 2, [("xafebg-051-0000", 0, 0)]
			yield "xafebg-052", "card", 4, [("xafebg-052-0000", 0, 0), ("xafebg-053-0000", 128, 0)]
		else:
			yield f"xafebg-{i:03d}", "card", 4, [(f"xafebg-{i + j:03d}-0000", 128 * j, 0) for j in range(3)]
	yield "xafebgex-000", "card", 4, [(f"xafebgex-{j:03d}-0000", 128 * j, 0) for j in range(3)]
	yield "xafebgex-008", "card", 2, [(f"xafebgex-{8 + j:03d}-0000", 128 * j, 0) for j in range(4)]
	for i in range(47):
		yield f"xafeload-{i:03d}", "card", 2, [(f"xafeload-{i:03d}-{j:04x}", 128 * (j % 5), 256 * (j // 5)) for j in range(10)]
	done = {"xafebg", "xafeload"}
	for id in pics:
		archive, i, name = id.split("+")[0].split("-")[:3]
		i, how = int(i), "crisp"
		if archive in done or archive == "xafebgex" and (i < 3 or 8 <= i <= 11):
			continue
		if archive == "font":
			how = "font"
		elif archive == "xacommon" and i == 1:
			how = ("buttons", "console", "console")[int(name)]
		elif archive == "xacourts":
			how = "photo" if i < 11 or i == 12 else "drawn"
		elif archive in ("xateams", "xafebgex") or archive == "xafescrn" and i == 0 and name in ("0001", "000b", "000c", "000d", "000e", "000f"):
			how = "drawn"
		elif archive in ("xaferwd", "xarwdbk") or archive == "xafescrn" and i == 2 and name != "0000":
			how = "card"
		elif archive == "BALL" or archive == "xacommon" and i == 3:
			how = "photo"
		yield id, how, 4 if archive == "BALL" else 2, [(id, 0, 0)]


# ---------------------------------------------------------------- building

def power(n):
	return 1 << (n - 1).bit_length()


def far(shape, tiles, pics, stays):
	"""0 on the texels of pieces that stay, 1 from FADE texels of them on"""
	h, w = shape
	near = np.full((h, w), 1e9, np.float32)
	yy, xx = np.mgrid[0:h, 0:w] + .5
	for id, x, y in tiles:
		if id in stays:
			p = pics[id]
			dx, dy = np.maximum(np.maximum(x - xx, xx - x - p.w), 0), np.maximum(np.maximum(y - yy, yy - y - p.h), 0)
			near = np.minimum(near, np.hypot(dx, dy))
	return np.clip((near - 1) / FADE, 0, 1)


def make(job, canvas, big):
	"""The canvas at its scale"""
	_, how, scale, _ = job
	if how == "card":
		a, soft = finish(canvas, big, scale), finish(canvas, None, scale)
		m = resize(ink(canvas) * 255, (a.shape[1], a.shape[0]), Image.BILINEAR)
		m = np.asarray(Image.fromarray(m.astype(np.uint8)).filter(ImageFilter.MaxFilter(2 * scale + 1)).filter(ImageFilter.GaussianBlur(scale * .7)), np.float32)[:, :, None] / 255
		return np.rint(a * (1 - m) + soft * m).astype(np.uint8)
	return finish(canvas, big, scale)


def build(want=None):
	pics = pictures()
	os.makedirs(OUT, exist_ok=True)
	stays = {id for id in pics if never(id)}
	keys = {pics[id].name for id in stays}
	todo, seen = [], set()
	near = {}           # the same piece is in several screens, next to other pieces: the widest fade holds for all
	for job in jobs(pics):
		w, h = (max(at[1 + k] + (pics[at[0]].w, pics[at[0]].h)[k] for at in job[3]) for k in (0, 1))
		if len(job[3]) > 1:
			f = far((h, w), job[3], pics, stays)
			for id, x, y in job[3]:
				p = pics[id]
				cut = f[y:y + p.h, x:x + p.w]
				near[p.name] = np.minimum(near[p.name], cut) if p.name in near else cut
		tiles = [id for id, _, _ in job[3] if pics[id].name not in keys and not left(id) and pics[id].name not in seen]
		seen.update(pics[id].name for id in tiles)
		if want is None:
			tiles = [id for id in tiles if not os.path.exists(os.path.join(OUT, pics[id].name + ".png"))]
		if tiles and (want is None or want in job[0]):
			todo.append((job, tiles, w, h))
	todo.sort(key=lambda t: t[0][1])
	print(f"{len(todo)} jobs, {sum(len(t[1]) for t in todo)} pictures")
	while todo:
		how, batch, area = todo[0][0][1], [], 0
		while todo and todo[0][0][1] == how and len(batch) < BATCH and area < 1_200_000:
			batch.append(todo.pop(0))
			area += batch[-1][2] * batch[-1][3]
		canvases = {}
		for job, _, w, h in batch:
			c = np.zeros((h, w, 4), np.uint8)
			for id, x, y in job[3]:
				c[y:y + pics[id].h, x:x + pics[id].w] = pics[id].rgba
			canvases[job[0]] = c
		big = {}
		if how in ("photo", "drawn", "card"):
			big = model({n: bleed(c) for n, c in canvases.items()}, DRAWN if how == "drawn" else PHOTO)
		for job, tiles, w, h in batch:
			name, _, scale, places = job
			c = canvases[name]
			if how == "buttons":
				a = buttons(c, scale)
			elif how == "console":
				a = console(c, scale, (255, 176, 16) if c.shape[0] == 64 else None)
			elif how == "font":
				p = pics[name]
				size = (power(2 * w), power(2 * h))
				if name in FAMILY:
					a = np.full((size[1], size[0], 4), 255, np.uint8)
					a[:, :, 3] = set_again(p, pics[FAMILY[name]], size)
				elif name in RIMMED:
					a = rimmed(p, pics[RIMMED[name]], size)
				else:
					a = finish(c, None, 4)
					a = np.array(Image.fromarray(a).resize(size, Image.LANCZOS))
					if p.nv == 0x1F:
						a[:, :, :3] = 255
			elif how != "crisp" and name not in big:
				continue        # (the model failed: said already)
			else:
				a = make(job, c, big.get(name))
			for id, x, y in places:
				if id not in tiles:
					continue
				p = pics[id]
				o = a if how == "font" else a[y * scale:(y + p.h) * scale, x * scale:(x + p.w) * scale]
				f = near.get(p.name)
				if f is not None and f.min() < 1:
					f = resize(f, (o.shape[1], o.shape[0]), Image.BILINEAR)[:, :, None]
					plain = np.asarray(Image.fromarray(p.rgba).resize((o.shape[1], o.shape[0]), Image.BILINEAR), np.float32)
					o = np.rint(o * f + plain * (1 - f)).astype(np.uint8)
				Image.fromarray(o).save(os.path.join(OUT, p.name + ".png"), optimize=False, compress_level=6)
		print(f"{how}: {', '.join(b[0][0] for b in batch)[:150]}", flush=True)


def source():
	pics = pictures()
	os.makedirs(SRC, exist_ok=True)
	how = {id: (j[1], j[2], j[0]) for j in jobs(pics) for id, _, _ in j[3]}
	table, stay = {}, {}
	for id, p in pics.items():
		why = never(id)
		e = table.setdefault(p.name, {"file": p.path, "id": id, "also": [], "mips": p.levels, "class": how[id][0], "scale": how[id][1], "with": how[id][2], "left": left(id) or ""})
		if e["class"] in ("buttons", "console"):
			e["at_once"] = True         # (it stands for another thing: seen from the first frame)
		if e["id"] != id:
			e["also"].append(id)
		if why:
			e["left"] = "never: " + why
			stay[f"{p.key:08X}"] = f"{why}, {p.path}"
		f = os.path.join(SRC, p.name + ".png")
		if not os.path.exists(f):
			Image.fromarray(p.rgba).save(f)
	with open(os.path.join(HD, "menus.json"), "w") as f:
		json.dump(table, f, indent=1)
	with open(os.path.join(HD, "never.txt"), "a+") as f:       # (others write there too)
		fcntl.flock(f, fcntl.LOCK_EX)
		f.seek(0)
		rest = [line for line in f.read().splitlines() if not line.endswith("[menus]") and not line.startswith("# menus ")]
		f.seek(0)
		f.truncate()
		f.write("\n".join(rest + ["# menus (hd_menus.py src)"] + [f"{k} {v} [menus]" for k, v in stay.items()]) + "\n")
	print(f"{len(pics)} pictures, {len(table)} different; {len(stay)} never")


def check():
	pics, bad, sizes = pictures(), [], collections.Counter()
	by = {}
	for p in pics.values():
		by.setdefault(p.name, p)
	stays = {pics[id].name for id in pics if never(id)}
	worst = []
	made = {f[:-4] for f in os.listdir(OUT)}
	bad += [f"{n}: not of the disc" for n in made - set(by)] + [f"{n}: should not be there" for n in made & stays]
	missing = [p.id for n, p in by.items() if n not in made and n not in stays and not left(p.id)]
	for n in sorted(made & set(by)):
		p, a = by[n], np.array(Image.open(os.path.join(OUT, n + ".png")))
		h, w = a.shape[:2]
		sizes[f"{w // p.w}x"] += 1
		if a.shape[2] != 4 or w & (w - 1) or h & (h - 1) or max(w, h) > 1024 or w < 2 * p.w or h < 2 * p.h:
			bad.append(f"{p.id}: {w}x{h}")
		if p.id.startswith("xacommon-001"):
			continue        # (another drawing)
		s = p.rgba.astype(np.float32)
		seen = s[:, :, 3:] / 255
		b = a.astype(np.float32)
		cover = b[:, :, 3:] / 255
		mean = np.abs((s[:, :, :3] * seen).mean((0, 1)) - (b[:, :, :3] * cover).mean((0, 1))).max()
		alpha = abs(s[:, :, 3].mean() - b[:, :, 3].mean())
		texel = np.abs(resize(b[:, :, :3] * cover, (p.w, p.h), Image.BOX) - s[:, :, :3] * seen).mean()
		if p.rgba[:, :, 3].min() == 255 and a[:, :, 3].min() < 255:
			bad.append(f"{p.id}: was opaque")
		worst.append((mean, alpha, texel, p.id))
		if mean > 2 or alpha > 2.5:
			bad.append(f"{p.id}: colour {mean:.1f}, alpha {alpha:.1f}")
	print(f"{len(made)} made {dict(sizes)}, {len(missing)} missing {missing[:8]}, {len(stays)} never")
	for k, what in enumerate(("mean colour", "mean alpha", "each texel")):
		worst.sort(key=lambda v: -v[k])
		print(f"{what}: median {np.median([v[k] for v in worst]):.2f}, worst " + ", ".join(f"{v[3]} {v[k]:.1f}" for v in worst[:4]))
	# Seams: across each cut, how much more the enlarged picture jumps than the game's does
	jump = []
	for name, _, scale, places in jobs(pics):
		for id, x, y in places:
			for other, x2, y2 in places:
				p, q = pics[id], pics[other]
				if (x2, y2) != (x + p.w, y) or p.h != q.h or p.name not in made or q.name not in made:
					continue
				a, b = (np.array(Image.open(os.path.join(OUT, v.name + ".png")).convert("RGB"), np.float32) for v in (p, q))
				ours = np.abs(a[:, -1] - b[:, 0]).mean()
				inside = (np.abs(a[:, -2] - a[:, -1]).mean() + np.abs(b[:, 0] - b[:, 1]).mean()) / 2
				jump.append((ours - inside, name))
	jump.sort(reverse=True)
	print(f"{len(jump)} seams: median {np.median([j[0] for j in jump]):.2f} over the step next to it, worst {jump[:4]}")
	print("\n".join(bad) or "nothing wrong")
	return not bad


def sheets(want=""):
	"""Pairs, our picture against the game's; whole screens for what was enlarged as one"""
	pics = pictures()
	os.makedirs(SHEETS, exist_ok=True)
	groups = collections.OrderedDict()
	for name, how, scale, places in jobs(pics):
		if want in name and any(os.path.exists(os.path.join(OUT, pics[id].name + ".png")) for id, _, _ in places):
			group = name.rsplit("-", 1)[0] if len(places) == 1 else name.split("-")[0]
			group = group.split("-")[0] if name.split("-")[0] not in ("xacommon", "xafescrn") else group
			groups.setdefault(group, []).append((name, how, scale, places))
	for group, rows in groups.items():
		ims = []
		for name, how, scale, places in rows:
			W, H = (max(at[1 + k] + (pics[at[0]].w, pics[at[0]].h)[k] for at in places) for k in (0, 1))
			S = 4 if how == "font" else scale
			a, b = Image.new("RGBA", (W * S, H * S)), Image.new("RGBA", (W * S, H * S))
			for id, x, y in places:
				p = pics[id]
				f, box = os.path.join(OUT, p.name + ".png"), (p.w * S, p.h * S)
				old = Image.fromarray(p.rgba)
				a.paste(old.resize(box, Image.NEAREST), (x * S, y * S))
				b.paste(Image.open(f).resize(box, Image.BILINEAR) if os.path.exists(f) else old.resize(box, Image.BILINEAR), (x * S, y * S))
			box = ImageChops.lighter(a.getchannel("A"), b.getchannel("A")).getbbox() or (0, 0, 8, 8)
			pair = Image.new("RGBA", (2 * (box[2] - box[0]) + 8, box[3] - box[1] + 14), "#5a7a5a")
			for im, x in ((a, 0), (b, box[2] - box[0] + 8)):
				pair.alpha_composite(im.crop(box), (x, 14))
			ImageDraw.Draw(pair).text((2, 1), f"{name} {pics[places[0][0]].key:08X} {how}", fill="white")
			ims.append(pair.convert("RGB"))
		page, at, x, y, row = [], [], 0, 0, 0
		wide, tall, n = 2600, 2600, 0

		def flush():
			nonlocal page, n
			if page:
				out = Image.new("RGB", (max(px + im.width for px, _, im in page), max(py + im.height for _, py, im in page)), "#5a7a5a")
				for px, py, im in page:
					out.paste(im, (px, py))
				out.save(os.path.join(SHEETS, f"menus-{group}-{n:02d}.png"))
				n += 1
			page = []
		for im in ims:
			if x and x + im.width > wide:
				x, y, row = 0, y + row + 6, 0
			if y and y + im.height > tall:
				flush()
				x, y, row = 0, 0, 0
			page.append((x, y, im))
			x, row = x + im.width + 10, max(row, im.height)
		flush()
		print(group, len(rows), "in", n, "sheets")


def main():
	what, *rest = sys.argv[1:] or [""]
	if what == "src":
		source()
	elif what == "build":
		build(*rest[:1])
	elif what == "sheet":
		sheets(*rest[:1])
	elif what == "check":
		sys.exit(not check())
	else:
		sys.exit(__doc__)


if __name__ == "__main__":
	main()
