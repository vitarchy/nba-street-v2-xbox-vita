#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy"]
# ///
"""hd_courts.py -- NBA Street Vol. 2: the courts' textures (xf/*.viv), read from the disc

Usage: hd_courts.py extract              work/hd/src/courts and work/hd/courts.json
       hd_courts.py contact <court>      work/hd/sheets/courts-src-<court>.png: the disc's, with their names
       hd_courts.py kinds                what each picture is, how much it grows and why some are left out, into courts.json
       hd_courts.py build [key...]       work/hd/out/courts, what is missing (stop it and run it again: it goes on); with keys, those again
       hd_courts.py check                what is made against the disc's, and what each court would take on the chip
       hd_courts.py sheet <name> <court/name | key>...    work/hd/sheets/courts-<name>.png: left the disc's, right the new one

How a picture is made
  model    4xLSDIRCompactC3 for the colour (4xNomos8kSC for the walls at x4: the other draws scribbles on the bricks, and this one
           a mesh on the roofs at x2; realesr-animevideov3-x4 for nets and wire, which the others turn into bark), realesr-animevideov3-x4 for the transparency. The edges are wrapped when the picture
           repeats (its two sides meet) and mirrored when not: the floors are a quarter of the court, mirrored by the game.
           What it gives is moved back to the disc's colour: reduced, it is the disc's picture again.
  no grain tried and dropped: the picture's own relief at half its size draws small bricks inside the bricks.
  sky      the little squares DXT left in the flat blue are smoothed away first; clouds and stars are not touched.
  hidden   colour under what cannot be seen: next to an edge, the edge's (no rims); farther, the disc's.
  size     x4 up to 128 texels a side for what is near the camera, x2 the rest and the sheets with small print (at x4 it is scribbles). The skies, 1024 wide. 1024 at most, and the nine main floors 2048x1024
           (those also at 1024x1024 in work/hd/alt/courts, in case the console cannot).
  crowd    their clothes; the faces of the sheet are only made bigger, no model draws on them.
  left out soft things (shadows, haze, reflections), flat colours, a real face (rpdj), and what already is 1024 wide.
"""
import collections, glob, json, os, re, shutil, subprocess, sys, tempfile, time
import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import distance_transform_edt, gaussian_filter, maximum_filter, minimum_filter

P = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(P, "tools"))
sys.dont_write_bytecode = True
import hd_tex

HD = os.path.join(P, "work/hd")
GROUP = "courts"
SRC, OUT, SHEETS, INFO = (os.path.join(HD, x) for x in ("src/" + GROUP, "out/" + GROUP, "sheets", GROUP + ".json"))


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


def decode(t):
	"""level 0 of a hd_tex.Tex, (h, w, 4) RGBA"""
	w, h = t.w, t.h
	if t.fmt == "DXT3":
		b = np.frombuffer(t.data, np.uint8).reshape(-1, 16)
		e = b[:, 8:12].copy().view("<u2").astype(np.int32)
		rgb = np.stack([e >> 11, e >> 5 & 63, e & 31], -1)
		rgb = np.stack([rgb[..., 0] << 3 | rgb[..., 0] >> 2, rgb[..., 1] << 2 | rgb[..., 1] >> 4, rgb[..., 2] << 3 | rgb[..., 2] >> 2], -1)
		p = np.stack([rgb[:, 0], rgb[:, 1], (2 * rgb[:, 0] + rgb[:, 1]) // 3, (rgb[:, 0] + 2 * rgb[:, 1]) // 3], 1)
		i = b[:, 12:].copy().view("<u4") >> np.arange(0, 32, 2, dtype=np.uint32) & 3
		out = np.zeros((len(b), 16, 4), np.uint8)
		out[..., :3] = np.take_along_axis(p, i[..., None].astype(np.int64), 1)
		out[..., 3] = (b[:, :8].copy().view("<u8") >> np.arange(0, 64, 4, dtype=np.uint64) & np.uint64(15)).astype(np.uint8) * 17
		return out.reshape(h // 4, w // 4, 4, 4, 4).swapaxes(1, 2).reshape(h, w, 4)
	if t.fmt == "P8":
		a = np.frombuffer(t.pal, np.uint8).reshape(256, 4)[np.frombuffer(t.data, np.uint8)]
	else:
		a = np.frombuffer(t.data, np.uint8).reshape(-1, 4)
	if t.morton:
		a = a[swizzle_map(w, h).ravel()]
	return np.ascontiguousarray(a.reshape(h, w, 4)[..., [2, 1, 0, 3]])


# Whose the loose things of xf000003 and xf000004 are, by the end of their file's name. "cl" is not known: shared
COURT = {"4": "nycage", "mw": "mosswd", "rc": "ruckrc", "rk": "rucker"}


def extract():
	os.makedirs(SRC, exist_ok=True)
	info = {}
	# (what tools/hd_players.py found of the courts in the other archives)
	more = {k for k, v in json.load(open(os.path.join(HD, "xf-map.json")))["pictures"].items() if v["group"] == "courts"}
	for path, d in hd_tex.files():
		if not path.startswith("xf/") or d[:4] != b"SHPX":
			continue
		for t in hd_tex.shapes(path, d):
			if ".viv/" not in path and t.path not in more:
				continue
			k = hd_tex.key(t.data, len(t.data) // 4)
			if t.fmt == "P8":
				k = hd_tex.key(t.pal, 256, k)
			n = "%08X_%dx%d_f%02X" % (k, t.w, t.h, t.nv)
			if n not in info:
				Image.fromarray(decode(t)).save(os.path.join(SRC, n + ".png"))
				info[n] = {"file": "/".join(path.split("/")[:2]), "at": [], "courts": [], "mipmaps": t.levels, "kind": ""}
			e, short = info[n], "/".join(path.split("/")[2:] + [t.path.split("/")[-1]])
			court = path.split("/")[1][:-4] if ".viv/" in path else COURT.get(short.split(".")[0].split("_")[-1], "shared")
			e["at"].append(short)
			if court not in e["courts"]:
				e["courts"].append(court)
	json.dump(info, open(INFO, "w"), indent=0, ensure_ascii=False)
	print(len(info), "textures")


def original(n):
	return np.asarray(Image.open(os.path.join(SRC, n + ".png")))


def ground(im):
	"""over a pink chessboard, to see the transparency"""
	im = im.convert("RGBA")
	y, x = np.mgrid[0:im.height, 0:im.width] // 16
	c = np.where(((x + y) & 1)[..., None], np.uint8([190, 90, 190]), np.uint8([110, 50, 110])).astype(np.uint8)
	b = Image.fromarray(c).convert("RGBA")
	b.alpha_composite(im)
	return b.convert("RGB")


def contact(court, cell=250):
	info = json.load(open(INFO))
	l = [(e["at"][[a.startswith(court) for a in e["at"]].index(True)], n) for n, e in info.items() if court in e["courts"]]
	cols = 8
	im = Image.new("RGB", (cols * cell, (len(l) + cols - 1) // cols * (cell + 14)), (30, 30, 30))
	d = ImageDraw.Draw(im)
	for i, (at, n) in enumerate(sorted(l)):
		p = ground(Image.fromarray(original(n)))
		k = min(cell / p.width, cell / p.height)
		p = p.resize((max(1, int(p.width * k)) - 2, max(1, int(p.height * k)) - 2), Image.LANCZOS)
		x, y = i % cols * cell, i // cols * (cell + 14)
		im.paste(p, (x, y + 13))
		a = original(n)[..., 3]
		d.text((x, y), f"{at.replace('.xsh', '')} {n.split('_')[1]} a{a.min()}-{a.max()}", fill=(255, 255, 0))
	os.makedirs(SHEETS, exist_ok=True)
	im.save(os.path.join(SHEETS, f"{GROUP}-src-{court}.png"))


# What each picture is, by its name on the disc: first match wins
SOFT = ("zdzd refl shad shdw shdo lshd blur haz1 haz2 haz3 haz4 hazp hglt godr vlit grey cshd blit myst flar cble cbl3 linb lino linv line gren "
	"center.shd2 foster.tshd indoor.pipe invt pip4").split()
FACES = ("rpdj",)
KINDS = [      # kind, importance (1 enters the pack first), names
	("floor", 1, "cort qtct crt2 crt3 crt4 ptch crck crk1 conb cond cony conz gutc gutr oils aprn logo ltrs grim"),
	("hoop", 2, "net1 onet rim1 rimr orim bkbd bbil stan pole post pol2 rpol pads spkr"),
	("fence", 3, "fncb fnc1 fnc2 chnl cage wngt efnc gate fenc fncp rail ral2 rlng mesh hral cbar trsh brac mtl4 rpl2"),
	("ground", 3, "strt sdwk sdk2 sdw1 sdw2 conc cnc1 dirt grss gras grs3 strp path drts drtj brgs san2 sand sdcr drpv ndrt strj curb dbtp soil ashf jck5 lefs manh drv3 drv4 drv5 bech"),
	("tree", 4, "thp3 thp4 trac tred tree treb trec tre1 tre2 tre3 tre4 trez trel ends wlow lef2 bush cpr2 plnt fnd1 trln"),
	("shadow", 5, "tshd shd3 bshd shd2"),
	("sky", 6, "cagb cagf cagl cagr cagu sky1 bkgd bklk bdln skyl horz frce moon watr"),
	("banner", 4, "ban1 ban2 ban3 pstr neon nprk dont alan cmp1 cmp2 pag1 pag2 pag3 tpg1 tpg2 tpg3 tpg4 opqu opql opqr opq1 opq2 auto mcmp mcrs vntk frst scnd buld truk vend bils volt tows hsig misc"),
	("wall", 4, ""),
]
WIRE = "net1 onet fncb fnc1 fnc2 chnl cage wngt gate fenc cbar rlng".split()      # nets, and fences of thin wire
CROWD = ("rucker_specs", "ruckrc_specs", "specs", "specw")      # (three rows of faces of 64 texels, and clothes below)
FAR = "apt1 apt2 aprt farb bld1 bld2 bld3 bld4 bld5 bld6 bbld bldn hosp hirz hir2 hirs blub tab1 tab5 tab8 tab9 bk_2 bk_3 hsf1 hsf2 hse3 vic1 vic2 vic3 wl01 wl03 wl05 wl06 outw dome pubs stor".split()
MODEL, MODEL_WALL, MODEL_ALPHA, PAD, DETAIL = "4xLSDIRCompactC3", "4xNomos8kSC", "realesr-animevideov3-x4", 8, 1.2


def size_of(n):
	k, wh, c = n.split("_")
	return *map(int, wh.split("x")), int(c[1:], 16)


def relief(a):
	y = a.astype(np.float32).mean(-1)
	return np.abs(y - gaussian_filter(y, 1.5, mode="wrap")).mean()


def kinds():
	"""kind, importance, size and reason to leave it out, into courts.json"""
	info, count = json.load(open(INFO)), collections.Counter()
	for n, e in info.items():
		w, h, _ = size_of(n)
		at, a = e["at"][0].split("/"), original(n)
		name, court = at[1], e["courts"][0]
		kind, first = next((k, p) for k, p, l in KINDS if name in l.split() or not l)
		if name in FAR:
			first = 5
		if ".viv" not in e["file"]:      # (cars, and what the crowd and the wind move)
			kind, first = ("crowd", 3) if at[0].split(".")[0] in CROWD else (kind, first) if kind == "hoop" else ("banner", 5)
		big = kind == "floor" and (w, h) == (1024, 512)
		s = 4 if max(w, h) <= 128 and first <= 4 and kind not in ("tree", "banner") else 2
		if name.startswith("cag") and w <= 256:      # (a side of the sky fills the screen: 4 dots a texel)
			s = 4
		why = ""
		if re.match(r"[a-z]+[123]\.xsh", at[0]) or name in SOFT or f"{court}.{name}" in SOFT:
			why = "soft: nothing to gain"
		elif name in FACES:
			why = "real face"
		elif min(w, h) < 16 or max(relief(a[..., :3]), relief(a[..., 3:])) < DETAIL * (.5 if big else .4 if kind == "sky" else .8):
			why = "without detail"
		elif max(w, h) > 512 and not big:
			why = "1024 already"
		e.update(kind=kind, wire=name in WIRE, first=first, times=0 if why else s, opaque=bool(a[..., 3].min() == 255), why=why)
		count[why or f"x{s}"] += 1
	json.dump(info, open(INFO, "w"), indent=0, ensure_ascii=False)
	print(dict(count))
	return info


def clean(a, kind):
	"""a sky without DXT's squares, where there is nothing else"""
	if kind != "sky" or a[..., 3].min() < 255:
		return a
	v = a[..., :3].astype(np.float32)
	soft = gaussian_filter(v, (2.5, 2.5, 0), mode="nearest")
	y = v @ np.float32([.299, .587, .114])
	busy = gaussian_filter(maximum_filter(np.abs(y - gaussian_filter(y, 2.5, mode="nearest")), 5), 1.5)
	m = np.clip((8 - busy) / 3, 0, 1)[..., None]
	return np.dstack([(v * (1 - m) + soft * m).round().astype(np.uint8), a[..., 3]])


def pads(a):
	"""for each side pair, wrap or mirror: whether the last column is as near to the first as to the one before it"""
	v, out = a.astype(np.float32), []
	for ax in (0, 1):
		m = np.moveaxis(v, ax, 0)
		inner = np.abs(np.diff(m, axis=0)).mean()
		out.append("wrap" if np.abs(m[0] - m[-1]).mean() < 1.5 * inner + 1 else "symmetric")
	return out


def pad(a, how):
	return np.pad(np.pad(a, ((PAD, PAD), (0, 0), (0, 0)), how[0]), ((0, 0), (PAD, PAD), (0, 0)), how[1])


def near(a):
	"""colour of the nearest seen texel under the see-through ones"""
	hole = a[..., 3] == 0
	if not hole.any() or hole.all():
		return a[..., :3], np.zeros(hole.shape, np.float32)
	dist, (y, x) = distance_transform_edt(hole, return_indices=True)
	return a[y, x, :3], np.clip(dist - 3, 0, 1).astype(np.float32)


def enlarge(pics, model, tmp):
	src, dst = os.path.join(tmp, "in"), os.path.join(tmp, "out")
	for d in (src, dst):
		shutil.rmtree(d, ignore_errors=True)
		os.makedirs(d)
	for n, a in pics.items():
		Image.fromarray(a).save(os.path.join(src, n + ".png"))
	if pics:
		subprocess.run([os.path.join(P, "tools/upscale.sh"), src, dst, model, "128"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
	return {n: np.asarray(Image.open(f).convert("RGB")) for n in pics if os.path.exists(f := os.path.join(dst, n + ".png"))}


def up(a, s, how=Image.BICUBIC):
	h, w = a.shape[:2]
	if a.ndim == 2:
		return np.asarray(Image.fromarray(a.astype(np.float32)).resize((w * s, h * s), how))
	return np.stack([up(a[..., c], s, how) for c in range(a.shape[2])], -1)


def fit(big, a, s, tint=1.3):
	"""the model's at the size asked, moved to the disc's colours; None if it is another picture (the chip's black tiles)"""
	h, w = a.shape[:2]
	im = Image.fromarray(big[PAD * 4:(PAD + h) * 4, PAD * 4:(PAD + w) * 4])
	if s != 4:
		im = im.resize((w * s, h * s), Image.LANCZOS)
	off = a.astype(np.float32) - np.asarray(im.resize((w, h), Image.BOX), np.float32)
	if np.abs(off).mean() > 22 or np.abs(gaussian_filter(off, (8, 8, 0))).max() > 30:
		return None
	if tint:      # (colour moved more softly than light: DXT leaves specks of colour that are not the picture's)
		light = off @ np.float32([.299, .587, .114])
		off = np.stack([light + gaussian_filter(off[..., c] - light, tint) for c in range(3)], -1)
	return np.asarray(im, np.float32) + up(off, s)


def reduced(rgb, al, s):
	"""a new picture at the disc's size, its colour weighed by its opacity"""
	h, w = al.shape[0] // s, al.shape[1] // s
	box = lambda v: v.reshape(h, s, w, s, -1).mean((1, 3))
	l = box(al)
	return box(rgb * al[..., None]) / np.maximum(l, .5), l[..., 0]


def shown(rgb, al):
	"""the colour that is seen round each texel"""
	l = al[..., None].astype(np.float32)
	return gaussian_filter(rgb * l, (3, 3, 0), mode="wrap") / np.maximum(gaussian_filter(l, (3, 3, 0), mode="wrap"), 1)


def finish(e, a, colour, alpha):
	"""the new picture, or None"""
	s = e["times"]
	base, far = near(a)
	rgb = fit(colour, base, s)
	if rgb is None:
		return None
	# (no light or dark rims: never far from the disc's texels round it)
	box = np.ones((s, s, 1))
	rgb = np.clip(rgb, np.kron(minimum_filter(base, (3, 3, 1), mode="wrap"), box) - 12., np.kron(maximum_filter(base, (3, 3, 1), mode="wrap"), box) + 12.)
	if e["kind"] == "crowd":
		rgb[:192 * s] = up(a[:192, :, :3], s)
	al = a[..., 3].astype(np.float32)
	if al.min() == al.max():
		big = np.full(rgb.shape[:2], al[0, 0])
	else:
		big = None if alpha is None else fit(alpha, np.repeat(a[..., 3:], 3, 2), s, 0)
		if big is None:      # (railings finer than the model can follow: enlarged as they are)
			big = up(a[..., 3:], s)
		# (what is empty or solid stays so)
		box = np.ones((s, s))
		big = np.clip(big[..., 0], 0, 255)
		for _ in range(6):      # (as much of it as in the disc, texel by texel: a wire neither thinner nor thicker)
			big = np.clip(big + up(al - big.reshape(al.shape[0], s, al.shape[1], s).mean((1, 3)), s), 0, 255)
		big[np.kron(maximum_filter(al, 3, mode="wrap"), box) == 0] = 0
		big[np.kron(minimum_filter(al, 3, mode="wrap"), box) == 255] = 255
		# (what shows, as light as in the disc: the new edge covers other texels than the old one)
		rgb = rgb.clip(0, 255) + up(shown(a[..., :3], al) - shown(*reduced(rgb.clip(0, 255), big, s)), s)
		m = up(far, s)[..., None].clip(0, 1)
		rgb = rgb * (1 - m) + up(a[..., :3], s) * m
	return np.dstack([rgb, big]).clip(0, 255).round().astype(np.uint8)


def save(im, folder, n):
	os.makedirs(folder, exist_ok=True)
	f = os.path.join(folder, n + ".png")
	Image.fromarray(im).save(f + ".tmp", "PNG", compress_level=9)
	os.rename(f + ".tmp", f)


def build(keys):
	info = kinds()
	todo = [n for n, e in info.items() if e["times"] and (any(n.startswith(k) or k in names(e) for k in keys) if keys else not os.path.exists(os.path.join(OUT, n + ".png")))]
	todo.sort(key=lambda n: info[n]["first"])
	t0 = time.time()
	with tempfile.TemporaryDirectory(dir=HD, prefix="tmp-courts-") as tmp:
		while todo and shutil.disk_usage(HD).free > 1.5e9:
			batch, texels = [], 0
			while todo and len(batch) < 24 and texels < 1 << 19:
				batch.append(todo.pop(0))
				w, h, _ = size_of(batch[-1])
				texels += w * h
			a = {n: clean(original(n), info[n]["kind"]) for n in batch}
			c, al = {}, {}
			for n in batch:
				how = pads(a[n])
				c[n] = pad(near(a[n])[0], how)
				if a[n][..., 3].min() != a[n][..., 3].max():
					al[n] = pad(np.repeat(a[n][..., 3:], 3, 2), how)
			by = collections.defaultdict(dict)
			for n, v in c.items():
				e = info[n]
				by[MODEL_ALPHA if e["wire"] else MODEL_WALL if e["kind"] == "wall" and e["times"] == 4 else MODEL][n] = v
			c = {}
			for model, v in by.items():
				c |= enlarge(v, model, tmp)
			al = enlarge(al, MODEL_ALPHA, tmp)
			bad = []
			for n in batch:
				im = finish(info[n], a[n], c[n], al.get(n)) if n in c else None
				if im is None:
					bad.append(n)
					continue
				save(im, OUT, n)
				if im.shape[1] == 2048:
					save(np.asarray(Image.fromarray(im).resize((1024, 1024), Image.BOX)), os.path.join(HD, "alt", GROUP), n)
			print(f"{len(todo)} left, {used() >> 20} MB, {time.time() - t0:.0f} s", "failed: " + " ".join(bad) if bad else "", flush=True)


def used():
	return sum(os.path.getsize(f) for f in glob.glob(os.path.join(OUT, "*.png")))


def names(e):
	"""center/cort, for each place it is at"""
	return {c + "/" + a.split("/")[1] for a in e["at"] for c in e["courts"] if a.startswith(c)} or {a.replace(".xsh", "") for a in e["at"]}


def check():
	info, bad, diff = json.load(open(INFO)), [], []
	mb = collections.Counter()
	for n, e in info.items():
		w, h, _ = size_of(n)
		f = os.path.join(OUT, n + ".png")
		s = 1
		if os.path.exists(f):
			a, b = original(n).astype(np.float32), np.asarray(Image.open(f).convert("RGBA"), np.float32)
			s = b.shape[1] // w
			if b.shape != (h * s, w * s, 4) or s != e["times"] or max(b.shape) > (2048 if e["kind"] == "floor" else 1024):
				bad.append(n + " size")
				continue
			opaque = e["opaque"] and b[..., 3].min() < 255
			rgb, al = reduced(b[..., :3], b[..., 3], s)
			o = a[..., 3:]
			d = np.abs((rgb - a[..., :3]) * o).sum() / max(1, o.sum() * 3)
			da = np.abs(al - o[..., 0]).mean()
			tone = np.abs((rgb * al[..., None]).sum((0, 1)) / max(1, al.sum()) - (a[..., :3] * o).sum((0, 1)) / max(1, o.sum())).max()
			diff.append((d, da, "/".join(sorted(names(e))[:1]), n[:8]))
			if d > 8 or da > 3 or tone > 2.5 or opaque:
				bad.append(f"{sorted(names(e))[0]} {n[:8]} colour {d:.1f} tone {tone:.1f} alpha {da:.1f}" + (" NOT OPAQUE" if opaque else ""))
		elif e["times"]:
			bad.append(n + " not made")
		for c in e["courts"]:
			mb[c] += w * h * s * s * (.5 if e["opaque"] else 1) * 4 / 3 / 1048576
	m = np.float32([x[:2] for x in diff])
	print(f"{len(diff)} made, colour off by {np.median(m[:, 0]):.2f}, worst {max(diff)[:3]}; alpha worst {m[:, 1].max():.2f}; {used() / 1048576:.0f} MB of files")
	print("On the chip (DXT1/DXT5 with mipmaps), MB:", {c: round(v, 1) for c, v in sorted(mb.items())})
	print(*bad, sep="\n")


def sheet(title, keys, cell=448):
	"""pairs in two columns: the middle of each picture at the new one's size"""
	info = json.load(open(INFO))
	l = [n for k in keys for n, e in info.items() if n.startswith(k) or k in names(e)]
	cards = []
	for n in l:
		if not os.path.exists(os.path.join(OUT, n + ".png")):
			continue
		new, old = Image.open(os.path.join(OUT, n + ".png")).convert("RGBA"), Image.fromarray(original(n))
		s = new.width // old.width
		cw, ch = min(cell, new.width) // s * s, min(cell * 3 // 5, new.height) // s * s
		x0, y0 = (new.width - cw) // 2 // s * s, (new.height - ch) // 2 // s * s
		card = Image.new("RGB", (2 * cell + 12, ch + 16), (30, 30, 30))
		for j, p in enumerate((old.resize(new.size, Image.NEAREST), new)):
			card.paste(ground(p.crop((x0, y0, x0 + cw, y0 + ch))), (j * (cell + 4), 13))
		ImageDraw.Draw(card).text((0, 0), f"{sorted(names(info[n]))[0]} {n} x{s} {info[n]['kind']}", fill=(255, 255, 0))
		cards.append(card)
	high = [0, 0]
	at = []
	for c in cards:
		k = high.index(min(high))
		at.append((k * c.width, high[k]))
		high[k] += c.height
	im = Image.new("RGB", (2 * (2 * cell + 12), max(high)), (30, 30, 30))
	for c, p in zip(cards, at):
		im.paste(c, p)
	os.makedirs(SHEETS, exist_ok=True)
	im.save(os.path.join(SHEETS, f"{GROUP}-{title}.png"))


def main():
	a = sys.argv[1:]
	os.nice(10)
	if a == ["extract"]:
		extract()
	elif len(a) == 2 and a[0] == "contact":
		contact(a[1])
	elif a == ["kinds"]:
		kinds()
	elif a[:1] == ["build"]:
		build(a[1:])
	elif a == ["check"]:
		check()
	elif len(a) > 2 and a[0] == "sheet":
		sheet(a[1], a[2:])
	else:
		sys.exit(__doc__)


if __name__ == "__main__":
	main()
