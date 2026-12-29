#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow"]
# ///
"""hd_check.py -- Reads work/hd/hd.pak as the port does and compares every picture with the game's

Usage: hd_check.py                     what is wrong (ends with 1 if something is), and the pictures furthest from the game's
       hd_check.py sheet <out.png> <text> [n]   plain enlargement next to the pack's, for pictures whose path has <text>

Wrong: an index out of order, a size or a level that does not add up, LZ4 that does not unpack, a key of never.txt, a key that
neither the disc nor used.txt has, holes that moved (alpha), a mean colour that changed, see-through texels in what was opaque, or the
other way round, and a court's list (hd.lst) that names what the pack does not hold.
"""
import collections, ctypes, json, os, struct, sys
import numpy as np
from PIL import Image

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hd  # noqa: E402

SHOWN = 60
COLOUR, ALPHA, HOLES = 6.0, 12.0, 3.0        # (of 255) mean colour of what is seen; alpha texel by texel, reduced to the game's size; mean alpha


def entries(bad):
	d = open(hd.PACK, "rb").read()
	magic, version, n, _ = struct.unpack("<4s3I", d[:16])
	assert magic == b"FSHD" and version == 1 and 0 < n <= 65536
	last, out = (-1, -1), {}
	for i in range(n):
		key, dims, off, zsize, size, w, h, fmt, levels, amin, flags = struct.unpack("<5I2H4B", d[16 + 28 * i:44 + 28 * i])
		name = f"{key:08X}_{dims >> 12 & 4095}x{dims & 4095}_f{dims >> 24:02X}"
		if (key, dims) <= last:
			bad(name, "not in order")
		last = key, dims
		raw = d[off:off + zsize]
		if flags & 1:
			b = ctypes.create_string_buffer(size)
			if hd.LZ4.LZ4_decompress_safe(raw, b, zsize, size) != size:
				bad(name, "does not unpack")
				continue
			raw = b.raw
		sizes = [((max(w >> k, 1) + 3) // 4) * ((max(h >> k, 1) + 3) // 4) * (8 if fmt == 0x0C else 16) for k in range(levels)]
		if len(raw) != size or sum(sizes) != size or fmt not in (0x0C, 0x0F) or w & (w - 1) or h & (h - 1) or not levels:
			bad(name, f"{w}x{h} f{fmt:02X} {levels} levels in {size} bytes")
			continue
		out[last] = w, h, fmt, levels, amin, flags, raw, sizes
	if len({k[1] for k in out}) > 1000:
		bad("the pack", "more sizes than the port's table holds")
	return out


def main():
	wrong = []
	bad = lambda name, what: wrong.append((name, what))
	pack, pics, never = entries(bad), hd.disc(), hd.never()
	drawn = {x.split()[0] for x in open(os.path.join(hd.HD, "used.txt")) if x[0] != "#"} if os.path.exists(os.path.join(hd.HD, "used.txt")) else set()
	sheet = sys.argv[1:2] == ["sheet"]
	rows, tiles, unseen, told = [], [], [], set()
	for g in ("menus", "players", "courts"):
		f = os.path.join(hd.HD, g + ".json")
		if os.path.exists(f):
			told |= {k for k, v in json.load(open(f)).items() if isinstance(v, dict) and v.get("file")}
	for (key, dims), (w, h, fmt, levels, amin, flags, raw, sizes) in pack.items():
		p = pics.get((key, dims)) or hd.Pic(key, dims >> 24, dims >> 12 & 4095, dims & 4095)
		where = p.paths[0] if p.paths else "memory"
		if sheet and sys.argv[3] not in where:
			continue
		if key in never:
			bad(p.name, "in never.txt")
		if not p.tex and p.name not in drawn:
			# (letters and pictures with another palette: their group says in its .json which file it worked the key out from)
			if p.name in told:
				unseen.append(p.name)
			else:
				bad(p.name, "neither the disc nor used.txt has this key")
		a = hd.game(p)
		if a is None:
			bad(p.name, "nothing to compare it with (no src/)")
			continue
		b = hd.dxt_rgba("DXT1" if fmt == 0x0C else "DXT5", w, h, raw[:sizes[0]])
		if (fmt == 0x0C) != bool((a[:, :, 3] == 255).all()):
			bad(p.name, f"the game's is {'opaque' if fmt != 0x0C else 'not opaque'} and this one is not the same, {where}")
		if amin > max(0, int(b[:, :, 3].min())):
			bad(p.name, f"lowest alpha {b[:, :, 3].min()}, the index says {amin}")
		if w * p.h != h * p.w and p.w & (p.w - 1) == 0 == p.h & (p.h - 1):
			bad(p.name, f"{w}x{h} is not its shape, {where}")
		low = hd.smaller(b, p.w, p.h).astype(np.float32) if w > p.w or h > p.h else np.asarray(Image.fromarray(b).resize((p.w, p.h)), np.float32)
		a = a.astype(np.float32)
		seen = a[:, :, 3:] / 255
		whole = max(float(seen.sum()), 1)
		mean = lambda x: (x[:, :, :3] * x[:, :, 3:]).sum((0, 1)) / max(float(x[:, :, 3].sum()), 1)
		colour = float(np.abs(mean(low) - mean(a)).max())
		each = float((np.abs(low - a)[:, :, :3] * seen).sum() / whole / 3)
		alpha = float(np.abs(low - a)[:, :, 3].mean())
		holes = float(abs((low - a)[:, :, 3].mean()))
		if flags & 2:           # (our drawing in place of the game's: nothing to compare)
			continue
		if colour > COLOUR and whole > 0.02 * p.w * p.h:
			bad(p.name, f"mean colour off by {colour:.1f}, {where}")
		if alpha > ALPHA or holes > HOLES:
			bad(p.name, f"alpha off by {alpha:.1f}, its mean by {holes:.1f}, {where}")
		rows.append((colour, each, alpha, p.name, where))
		if sheet:
			tiles.append((a.astype(np.uint8), b))
	if sheet:
		n = int(sys.argv[4]) if len(sys.argv) > 4 else 12
		tiles, cell = tiles[::max(1, len(tiles) // n)][:n], 480
		im = Image.new("RGB", (4 * cell, -(-len(tiles) // 2) * cell), (70, 70, 110))
		for i, (a, b) in enumerate(tiles):
			for j, c in enumerate((Image.fromarray(a).resize((b.shape[1], b.shape[0]), Image.BICUBIC), Image.fromarray(b))):
				c = c.crop((0, 0, min(c.width, cell), min(c.height, cell)))
				im.paste(c, ((i % 2 * 2 + j) * cell, i // 2 * cell), c)
		im.save(sys.argv[2])
		return
	lists = collections.Counter()
	for x in open(hd.PACK[:-4] + ".lst"):
		c, k, d = x.split()
		lists[c] += 1
		if (int(k, 16), int(d, 16)) not in pack:
			bad(k, f"in {c}'s list and not in the pack")
	for c, n in lists.items():
		if n > 256:
			bad(c, f"{n} pictures in its list, the port holds 256")
	print(f"{len(pack)} pictures read, {sum(len(v[6]) for v in pack.values()) / 2 ** 20:.1f} MB unpacked; lists: {dict(lists)}")
	if rows:
		print("median: mean colour off by %.2f, each texel by %.2f, alpha by %.2f (of 255)" % tuple(np.median([r[k] for r in rows]) for k in range(3)))
	for what, k in (("mean colour", 0), ("each texel", 1), ("alpha", 2)):
		for r in sorted(rows, key=lambda r: -r[k])[:4]:
			print(f"  {what:11} {r[k]:6.2f}  {r[3]}  {r[4]}")
	if unseen:
		print(f"{len(unseen)} keys worked out by their group and never seen in the game yet:", " ".join(unseen[:12]))
	for name, what in wrong[:SHOWN]:
		print("WRONG", name, what)
	print(f"{len(wrong)} wrong")
	sys.exit(1 if wrong else 0)


if __name__ == "__main__":
	main()
