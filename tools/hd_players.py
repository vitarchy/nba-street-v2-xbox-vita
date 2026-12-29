#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy"]
# ///
"""hd_players.py -- NBA Street Vol. 2: the HD pictures of kits, shoes, limbs, accessories, balls and effects (xf/xf000001 to 4)

Usage: hd_players.py map                    work/hd/xf-map.json (what every picture is, and whose job) and this group's part of never.txt
       hd_players.py extract                work/hd/src/players, the game's own, decoded, and work/hd/players.json
       hd_players.py build [n] [what...]    work/hd/out/players, what is missing, n batches at most (stop it and run it again: it goes on)
       hd_players.py sheet <name> <key>...  work/hd/sheets/players-<name>.png: left the game's, right the new one
       hd_players.py check                  sizes, alpha, mean colour and contrast of what is built, against the game's

The disc names its pictures by part of the body (jers, shor, shoe, head...); the nameless ones were told apart by eye.
"""
import collections, concurrent.futures, json, os, shutil, subprocess, sys, tempfile
import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as nd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hd_tex

HD = hd_tex.HD
SRC, OUT, SHEETS = os.path.join(HD, "src/players"), os.path.join(HD, "out/players"), os.path.join(HD, "sheets")

# Part of the body -> class. What a player shows of himself above the neck is never touched
PARTS = {}
for _class, _names in {
	"face": "head face eyes mout moug", "hair": "hair dred",
	"jersey": "jers shir tank shrt tors jack hody hood unds tshr", "sleeves": "slev lslv rslv slvl slvr shlt",
	"shorts": "shor shol", "trousers": "pant lpnt rpnt pntl pntr jenl jenr", "shoes": "shoe lsho rsho", "shoe-and-hand": "shhd shnd", "socks": "sock",
	"skin": "arms larm rarm arml armr hand legs lleg rleg legl legr body bely",
	"accessory": "armb brac glas band bbnd capp chan colr elbo elbr erng gogl hbnd hdbd hatt knbr knpd kpda mphn watc wris wrst zipp swwr brct",
}.items():
	for _n in _names.split():
		PARTS[_n] = _class

# The nameless pictures: archive, first, last, class, what
RANGES = [
	("xf000001", 0, 57, "jersey", "team, no number"), ("xf000001", 58, 83, "jersey", "legend"),
	("xf000001", 426, 625, "hair", "created player"), ("xf000001", 626, 633, "accessory", "created player: cap"),
	("xf000001", 634, 641, "hair", "created player: wool cap with the hair painted under it"),
	("xf000001", 642, 649, "accessory", "created player: cap"), ("xf000001", 650, 781, "hair", "created player: shaved hair and beards"),
	("xf000001", 866, 885, "shoes", "created player"), ("xf000002", 945, 952, "accessory", "sweatbands"),
	("xf000002", 1013, 1042, "shorts", "team"), ("xf000002", 1043, 1100, "jersey", "undershirt, team colours"),
]
# Whose they are, by place in the archive
WHO = [
	("xf000001", 0, 57, "teams"), ("xf000001", 58, 83, "legends"), ("xf000001", 84, 885, "created player"),
	("xf000002", 0, 724, "NBA player"), ("xf000002", 725, 751, "boss or guest"), ("xf000002", 752, 829, "legend"),
	("xf000002", 830, 929, "street player"), ("xf000002", 930, 944, "referee or announcer"), ("xf000002", 945, 1101, "teams"),
]


def classify(path):
	"""-> class, whose, group whose job it is"""
	_, pack, file, *name = path.split("/")
	name = name[-1] if name else ""
	if pack in ("xf000001", "xf000002"):
		i = int(file)
		who = next(w for p, a, b, w in WHO if p == pack and a <= i <= b)
		for p, a, b, c, what in RANGES:
			if p == pack and a <= i <= b:
				return c, what, "players"
		if (pack, i) in (("xf000001", 383), ("xf000001", 384), ("xf000001", 385)) and name in ("lleg", "rleg"):
			return "trousers", who, "players"
		return PARTS[name], who, "players"
	stem = file.split(".")[0]
	if pack == "xf000004":
		return ("leaves", "scenery", "courts") if stem.startswith("leaf") else ("shadow", "vehicles", "courts") if stem == "shdo" else \
			("litter", "scenery", "courts") if stem == "trash" else ("vehicle", "scenery", "courts")
	if stem.startswith("bal") and len(stem) == 4:
		return "ball", "", "players"
	if stem in ("net", "flag"):
		return stem, "scenery", "courts"
	if stem == "stwg":
		return "vehicle", "scenery", "courts"
	if stem == "trash":
		return "litter", "scenery", "courts"
	if stem in ("specs", "specw", "rucker_specs", "ruckrc_specs"):
		return "crowd", "spectators, faces and clothes together in one sheet", "courts"
	if "spec" in stem:
		return "shine", "lookup for the lighting", "courts"
	if stem == "onscr2":
		return "marker", "drawn over the match", "menus"
	return "accessory" if stem == "star" else "effect", "particles", "players"


def morton(w, h):
	"""Where each texel of a swizzled picture is"""
	x, y, out, bit, k = np.arange(w), np.arange(h)[:, None], np.zeros((h, w), np.int64), 0, 0
	while 1 << bit < max(w, h):
		if 1 << bit < w:
			out |= (x >> bit & 1) << k
			k += 1
		if 1 << bit < h:
			out |= (y >> bit & 1) << k
			k += 1
		bit += 1
	return out


def rgba(t):
	if t.fmt[:3] == "DXT":
		return np.array(Image.frombytes("RGBA", (t.w, t.h), bytes(t.data), "bcn", int(t.fmt[3]) // 2 + 1))
	where = morton(t.w, t.h) if t.morton else np.arange(t.w * t.h).reshape(t.h, t.w)
	if t.fmt == "P8":
		a = np.frombuffer(bytes(t.pal), np.uint8).reshape(256, 4)[np.frombuffer(bytes(t.data), np.uint8)[where]]
	else:
		a = np.frombuffer(bytes(t.data), np.uint8).reshape(-1, 4)[where]
	return a[..., [2, 1, 0, 3]].copy()


def key(t):
	k = hd_tex.key(t.data, len(t.data) // 4)
	return "%08X" % (hd_tex.key(t.pal, 256, k) if t.fmt == "P8" else k)


def pictures():
	for path, d in hd_tex.files():
		if path.startswith("xf/xf00000") and d[:4] == b"SHPX":
			yield from hd_tex.shapes(path, d)


def save_json(name, data):
	with open(os.path.join(HD, name), "w") as f:
		json.dump(data, f, indent=0, separators=(",", ":"))


def make_map():
	out, count, never = {}, collections.Counter(), {}
	for t in pictures():
		c, who, owner = classify(t.path)
		k = key(t)
		out[t.path] = {"class": c, "of": who, "group": owner, "key": k, "size": f"{t.w}x{t.h}", "format": t.fmt}
		count[owner, c] += 1
		if c in ("face", "hair"):
			never.setdefault(k, (c, who, t.path))
	summary = {f"{o}: {c}": n for (o, c), n in sorted(count.items())}
	save_json("xf-map.json", {"summary": summary, "pictures": out})
	path = os.path.join(HD, "never.txt")
	old = [l for l in open(path)] if os.path.exists(path) else []
	mark = "# players (hd_players.py map)"
	keep = [l for l in old if not l.rstrip("\n").endswith("[players]")]
	with open(path, "w") as f:
		f.writelines(l for l in keep if l.strip() != mark)
		f.write(mark + "\n")
		for k, (c, who, p) in sorted(never.items(), key=lambda x: x[1][2]):
			f.write(f"{k} {c}: {who}, {p} [players]\n")
	print(json.dumps(summary, indent=1), len(never), "never")



# ---- the pictures

TINY = 32               # smaller than this on a side: not worth its memory
SMOOTH = ("effect",)    # only a soft enlargement: a model draws scratches on smoke and glows
# How far the detail of the sharper model (weave, creases, scratches) goes over the clean lines of the other one
DETAIL = {"skin": 0.35, "ball": 0.7, "shoes": 0.3, "shoe-and-hand": 0.3, "accessory": 0.5}
CLOTH = 0.55


def mine():
	"""key -> (class, whose, first path, picture, how many times it is on the disc)"""
	out = {}
	for t in pictures():
		c, who, owner = classify(t.path)
		if owner != "players" or c in ("face", "hair") or min(t.w, t.h) < TINY:
			continue
		k = key(t)
		if k in out:
			out[k][4] += 1
		else:
			out[k] = [c, who, t.path, t, 1]
	return out


def name(k, t):
	return f"{k}_{t.w}x{t.h}_f{t.nv:02X}.png"


def times(c, t):
	"""How much bigger. Kits end 1024 wide, and the ball and the small pieces x4; at x4 the rest does not fit in the memory of a match"""
	big = max(t.w, t.h)
	return 4 if big <= (256 if c == "jersey" else 128 if c in ("ball", "effect") else 64) and c != "skin" else 2


def order(e):
	"""What a match shows, first"""
	c, who = e[0], e[1]
	first = ("NBA player", "teams", "team", "team, no number", "legend", "boss or guest", "street player", "sweatbands", "", "particles")
	return (0 if c == "ball" else 1 if who == "NBA player" else 2 if c in ("shorts", "shoes") or "undershirt" in who else 3 if who in first else 4, e[2])


def extract():
	os.makedirs(SRC, exist_ok=True)
	table = {}
	for k, (c, who, path, t, n) in mine().items():
		Image.fromarray(rgba(t)).save(os.path.join(SRC, name(k, t)), optimize=True)
		table[k] = {"file": path, "of": who, "times": n, "mips": t.levels, "material": c}
	save_json("players.json", table)
	print(len(table), "pictures")


def big(a, w, h, how=Image.LANCZOS):
	"""a, float, one or three channels, at another size"""
	a = a.astype(np.float32)
	if a.ndim == 2:
		return np.array(Image.fromarray(a).resize((w, h), how))
	return np.dstack([big(a[..., i], w, h, how) for i in range(a.shape[2])])


def blur(a, s):
	return nd.gaussian_filter(a, (s, s, 0) if a.ndim == 3 else s, mode="nearest")


def alpha(a, w, h, soft):
	"""Opaque ones with a few stray texels keep them as they are; cut-outs and glows grow without steps"""
	if a.min() == a.max():
		return np.full((h, w), a[0, 0], np.uint8)
	if (a < 255).mean() < 0.01:
		return np.array(Image.fromarray(a).resize((w, h), Image.NEAREST))
	a = a.astype(np.float32)
	out = big(blur(a, 0.7 if soft else 0.5), w, h, Image.BICUBIC)
	for _ in range(2):      # (a thin ring keeps its strength)
		out = np.clip(out + 0.8 * big(a - big(out, a.shape[1], a.shape[0], Image.BOX), w, h, Image.BICUBIC), 0, 255)
	if not soft:        # (the cut stays in its place, only sharper than the enlargement leaves it)
		lo, hi = float(a.min()), float(a.max())
		out = lo + (hi - lo) * np.clip((out - lo) / (hi - lo) * 2 - 0.5, 0, 1) if len(np.unique(a)) < 14 and hi > 200 and lo < 60 else out
	return np.clip(out + 0.5, 0, 255).astype(np.uint8)


# Sweatbands and headbands of towel, painted as noise: a model turns it into worms. The bands of colour are enlarged alone, and the
# loops are the picture's own, at their own size and as strong as they are in each band: twice or four times as many
TOWEL = "80820B7F 72F0A064 F66663BF E4CF7194 4A82498B 68D66041 653ABCCE 24CE09DB".split()


def towel(src, w, h):
	rgb = src[..., :3].astype(np.float32)
	base = nd.median_filter(rgb, (5, 5, 1), mode="nearest")
	base += blur(rgb - base, 4)
	y = (rgb - base).mean(2)
	force = np.sqrt(blur(y * y, 4)) + 0.5
	loops = np.clip(y / force, -2.2, 2.2)[3:-3, 3:-3]       # (its rim shows as a line at every joint)
	loops = np.tile(loops, (h // loops.shape[0] + 1, w // loops.shape[1] + 1))[:h, :w]
	out = big(base, w, h) + (loops * big(force, w, h) * 0.8)[..., None]
	return np.dstack([np.clip(out + 0.5, 0, 255).astype(np.uint8), alpha(src[..., 3], w, h, False)])


def compose(c, src, clean, sharp, w, h):
	rgb = src[..., :3].astype(np.float32)
	if c in SMOOTH:
		out = big(blur(rgb, 0.4), w, h, Image.BICUBIC)
	else:
		a, b = big(clean, w, h), big(sharp, w, h)
		scale = w / src.shape[1]
		fine = (b - blur(b, scale)) - (a - blur(a, scale))
		# Not on letters, numbers and seams: there the sharper model bites the edges. By how strong the clean one's edges are
		y = a.mean(2)
		edge = np.maximum(nd.gaussian_gradient_magnitude(y, 1.0), nd.gaussian_gradient_magnitude(a.max(2) - a.min(2), 1.0))
		edge = nd.gaussian_filter(nd.maximum_filter(edge, 5), 1.5)
		free = np.clip(1 - (edge - 5) / 10, 0, 1)[..., None]
		out = a + DETAIL.get(c, CLOTH) * free * np.clip(fine, -12, 12)
		# Broad colour and contrast, the game's
		for _ in range(2):
			out = np.clip(out + big(blur(rgb - big(out, src.shape[1], src.shape[0], Image.BOX), 1.5), w, h, Image.BICUBIC), 0, 255)
	return np.dstack([np.clip(out + 0.5, 0, 255).astype(np.uint8), alpha(src[..., 3], w, h, c in SMOOTH)])


def save(a, path):
	"""Opaque ones with 256 colours, a quarter of the size: 1 to 2 levels off, 32 at most, less than the DXT1 of the pack"""
	im = Image.fromarray(a)
	if a[..., 3].min() == 255:
		im = im.convert("RGB").quantize(256, method=Image.Quantize.MAXCOVERAGE, kmeans=3, dither=Image.Dither.NONE)
	im.save(path + ".tmp", "PNG", optimize=True)
	os.rename(path + ".tmp", path)


def upscale(folder, out, model):
	"""-> the pictures the model left wrong; they wait for the next run"""
	r = subprocess.run([os.path.join(hd_tex.P, "tools/upscale.sh"), folder, out, model], capture_output=True, text=True, env=os.environ | {"TMPDIR": folder[:-3]})
	if not r.returncode:
		return set()
	last = (r.stderr.strip().splitlines() or [""])[-1]
	print("  ", last[:300])
	return {n[:-4] for n in last.split() if n.endswith(".png")} or {n[:-4] for n in os.listdir(folder)}


MODELS = ("realesr-animevideov3-x4", "4xLSDIRCompactC3")      # the clean one, the sharp one


# The street ball has the best leather of the disc; these others are the same drawing, painted, with its grain almost lost: four
# of the ball's panels to a picture, or one. They take the grain from it, panel on panel, never over the seams
LEATHER = "8587AF9B"
LEATHERED = {"9C1CC851": 1, "420837CD": 1, "9951965A": 2, "3F8FC719": 2, "FD0C694F": 2, "FDD53BFB": 2}


def leather(out, k):
	"""out, one of LEATHERED, with the grain of the street ball"""
	ball = np.array(Image.open(os.path.join(OUT, LEATHER + "_128x128_f0E.png")).convert("RGB")).astype(np.float32).mean(2)
	n = LEATHERED[k]
	grain = ball - blur(ball, 5)
	grain *= np.clip(1 - blur((nd.maximum_filter(np.abs(blur(ball, 1.5) - blur(ball, 8)), 9) > 14).astype(np.float32), 3), 0, 1)
	size = out.shape[0] // n
	grain = np.tile(big(grain, size, size), (n, n))
	rgb = out[..., :3].astype(np.float32)
	y = rgb.mean(2)
	flat = np.clip(1 - blur((nd.gaussian_gradient_magnitude(y, 1.5) > 6).astype(np.float32), 3) * 1.5, 0, 1)
	# As light does on leather: more on the light panels, nothing on black
	rgb += (grain * flat * np.clip(y / 110, 0.2, 1.3))[..., None] * rgb / np.maximum(rgb.max(2), 1)[..., None]
	return np.dstack([np.clip(rgb + 0.5, 0, 255).astype(np.uint8), out[..., 3]])


def put_together(d, batch):
	for k, c, src, x, file in batch:
		two = [np.array(Image.open(f"{d}/{m}/{k}.png").convert("RGB")) for m in MODELS]
		w, h = src.shape[1] * x, src.shape[0] * x
		out = towel(src, w, h) if k in TOWEL else compose(c, src, *two, w, h)
		save(leather(out, k) if k in LEATHERED else out, os.path.join(OUT, file))
	shutil.rmtree(d)


def build(batches, only):
	os.makedirs(OUT, exist_ok=True)
	todo = [(k, e) for k, e in sorted(mine().items(), key=lambda x: order(x[1])) if (not only or e[0] in only or k in only)
		and (k in only or not os.path.exists(os.path.join(OUT, name(k, e[3]))))]
	print(len(todo), "to do")
	pool, going = concurrent.futures.ProcessPoolExecutor(2), []        # (two batches are put together while the next one is enlarged)
	while todo and batches:
		batches -= 1
		batch, area = [], 0
		while todo and area < 24 << 17:
			batch.append(todo.pop(0))
			area += batch[-1][1][3].w * batch[-1][1][3].h
		d = tempfile.mkdtemp(prefix="players-tmp-", dir=HD)
		os.mkdir(d + "/in")
		for k, e in batch:
			Image.fromarray(rgba(e[3])[..., :3]).save(f"{d}/in/{k}.png")
		wrong = set.union(*[upscale(d + "/in", f"{d}/{model}", model) for model in MODELS])
		if len(going) == 2:
			going.pop(0).result()
		going.append(pool.submit(put_together, d, [(k, e[0], rgba(e[3]), times(e[0], e[3]), name(k, e[3])) for k, e in batch if k not in wrong]))
		print(len(todo), "left", flush=True)
	for g in going:
		g.result()


def sheet(label, keys):
	"""Left the game's, enlarged with no filter, right the new one"""
	os.makedirs(SHEETS, exist_ok=True)
	m, rows = mine(), []
	for k in keys:
		t = m[k][3]
		new = Image.open(os.path.join(OUT, name(k, t))).convert("RGB")
		z = max(1, 512 // new.width)
		new = new.resize((new.width * z, new.height * z), Image.NEAREST)
		row = Image.new("RGB", (new.width * 2 + 4, new.height + 14), (90, 0, 90))
		row.paste(Image.fromarray(rgba(t)[..., :3]).resize(new.size, Image.NEAREST), (0, 14))
		row.paste(new, (new.width + 4, 14))
		ImageDraw.Draw(row).text((2, 1), f"{k} {m[k][2]} {m[k][0]}", fill=(255, 255, 255))
		rows.append(row)
	im = Image.new("RGB", (max(r.width for r in rows), sum(r.height for r in rows)))
	y = 0
	for r in rows:
		im.paste(r, (0, y))
		y += r.height
	im.save(os.path.join(SHEETS, f"players-{label}.png"))


def check():
	"""Every picture of this group, against the game's: what is missing, and what is far from it"""
	never = {l.split()[0] for l in open(os.path.join(HD, "never.txt")) if l.strip() and l[0] != "#"}
	bad, missing, off, worst, contrast, count = 0, 0, [], [], [], collections.Counter()
	expected = set()
	for k, (c, who, path, t, n) in mine().items():
		f = name(k, t)
		expected.add(f)
		if not os.path.exists(os.path.join(OUT, f)):
			missing += 1
			continue
		a, src = np.array(Image.open(os.path.join(OUT, f)).convert("RGBA")), rgba(t)
		count[c] += 1
		x = a.shape[0] // t.h
		said = []
		if x not in (2, 4) or a.shape[1] != t.w * x or max(a.shape) > 1024:
			said.append(f"size {a.shape}")
		else:
			small = a.reshape(t.h, x, t.w, x, 4).astype(np.float32).mean((1, 3))
			d = np.abs(small[..., :3].mean((0, 1)) - src[..., :3].mean((0, 1))).max()
			off.append(d)
			s = src[..., :3].mean(2).std()
			contrast.append(small[..., :3].mean(2).std() / max(s, 1))
			blocks = np.abs(blur(small[..., :3], 3) - blur(src[..., :3].astype(np.float32), 3)).max()
			worst.append((round(float(blocks), 1), f))
			if d > 2:
				said.append(f"mean colour {d:.1f} off")
			if blocks > 12:
				said.append(f"a patch {blocks:.0f} off")
			if s > 5 and not 0.9 < contrast[-1] < 1.1:
				said.append(f"contrast x{contrast[-1]:.2f}")
			if (src[..., 3].min() == 255) != (a[..., 3].min() == 255) or np.abs(small[..., 3] - src[..., 3]).mean() > 6:
				said.append("alpha")
		if k in never:
			said.append("IT IS IN never.txt")
		if said:
			bad += 1
			print(f, path, ", ".join(said))
	extra = set(os.listdir(OUT)) - expected
	print(dict(count), f"\n{sum(count.values())} built, {missing} missing, {len(extra)} that should not be there, {bad} with something to look at")
	if off:
		print(f"mean colour: median {np.median(off):.2f}, worst {max(off):.2f}; contrast: median x{np.median(contrast):.3f}, {min(contrast):.2f} to {max(contrast):.2f}; worst patches", sorted(worst)[-5:])


if __name__ == "__main__":
	what, rest = (sys.argv[1:2] or [""])[0], sys.argv[2:]
	if what == "map":
		make_map()
	elif what == "extract":
		extract()
	elif what == "build":
		n = int(rest.pop(0)) if rest and rest[0].isdigit() and len(rest[0]) < 8 else -1
		build(n, rest)
	elif what == "sheet":
		sheet(rest[0], rest[1:])
	elif what == "check":
		check()
	else:
		sys.exit(__doc__)
