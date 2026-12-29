#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow"]
# ///
"""hd.py -- NBA Street Vol. 2: the HD texture pack, from the pictures in work/hd/out

Usage: hd.py plan             what goes in and at which size, and each court's memory in a match
       hd.py pack             work/hd/hd.pak and work/hd/hd.lst (HD_PACK=<file>: another place)
       hd.py buttons          profile/vita/buttons.pak: only the Vita's buttons, for the game's package
       hd.py used [dumps...]  work/hd/used.txt and work/hd/area.json from the folders of NBA2_HD_DUMP runs (area.txt in them)
       hd.py test <out.pak>   every picture of the disc as loud stripes: green the menus, magenta the courts, red the players.
                              What stays as it was on the screen is what no key of ours reaches. Or, with NBA2_HD_MISS=1 and
                              hd.py test <out.pak> miss, a pack that answers nothing, so the log names every texture drawn

Reads work/disc, work/hd/out/<group>/<KEY>_<w>x<h>_f<FMT>.png, work/hd/<group>.json, never.txt and area.json.
The port reads the pack (nv2a_gpu_gl.inc, gpu_hd_*): NBA2_HD_PACK=<file>, on the Vita ux0:data/nbastreetv2/hd.pak.

  format   DXT1 when every texel is opaque, DXT5 otherwise.
  at once  what stands for another thing than the game's (the Vita and its buttons: "class": "console" in menus.json) is shown
           from its first frame, or the Xbox pad would be seen before it.
  levels   smaller levels for what is drawn in the scene (xf/ and SCENE), none for the menus and the HUD, drawn at about a
           texel a pixel: the chip would pick the half-size one and the gain would be lost. The chain ends where the game's
           own ends. Opaque pictures: averaged from the new one. Those with holes: from the game's size down, the game's
           own levels, whose holes were made for that distance.
  memory   BUDGET is all the textures of a match: the court's, the HUD's, the ball's and the effects', and those of the six players that take most.
           The pictures start without their largest levels and get them back one at a time, first those with most of the screen
           (area.json) for each byte; before them, the players' shirts and shorts, which is where one looks. A picture that several courts have has one size, that of the fullest one.
           What is left at the game's size goes in too: as DXT1 it takes half of the disc's DXT3, and an eighth of 32 bits.
"""
import collections, concurrent.futures, ctypes, glob, io, json, os, re, struct, subprocess, sys, tempfile, threading
import numpy as np
from PIL import Image

P = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(P, "tools"))
import hd_tex  # noqa: E402

HD = os.path.join(P, "work/hd")
OUT = os.path.join(HD, "out")
PACK = os.environ.get("HD_PACK") or os.path.join(HD, "hd.pak")
CACHE = os.path.join(HD, "cache")
DDS = os.environ.get("DDS_ENCODE", "dds_encode")
BUDGET = int(os.environ.get("HD_BUDGET", 32)) << 20        # MB in a match. With 16, 425 pictures stayed at the size of the game; 32 cuts nothing and leaves some 21 MB free on the console
PLAYERS = 6
FIRST = ("jers", "shor")        # parts of the players that are doubled before anything else
LOOKED_AT = 5           # a player's texel is worth these of a wall's: nobody looks at the wall
# Of fe/: drawn in the scene, at any distance
SCENE = ("fe/BALL.xsh",)
# Of fe/: in memory through a match
MATCH = ("fe/HUD.XSH", "fe/HUDfr.XSH", "fe/OFFIND.xsh", "fe/REPLAY.xsh", "fe/BALL.xsh")
NAME = re.compile(r"([0-9A-F]{8})_(\d+)x(\d+)_f([0-9A-F]{2})\.png$")
LZ4 = ctypes.CDLL("liblz4.so.1")          # (the system's)


class Pic:
	"""One texture of the game: what it is on the disc and what the pack has for it"""
	png = None
	drop = 0                # how many of the new picture's largest levels are left out
	at_once = False

	def __init__(self, key, nv, w, h):
		self.key, self.nv, self.w, self.h, self.paths, self.tex = key, nv, w, h, [], None

	dims = property(lambda s: s.nv << 24 | s.w << 12 | s.h)
	name = property(lambda s: f"{s.key:08X}_{s.w}x{s.h}_f{s.nv:02X}")
	scene = property(lambda s: any(p.startswith(("xf/",) + SCENE) for p in s.paths))
	courts = property(lambda s: {p.split("/")[1][:-4] for p in s.paths if p.split("/")[1].endswith(".viv")})

	def given(self):
		"""How many levels the port gives the chip of the game's own"""
		n = 1
		if self.tex and self.tex.fmt[:3] == "DXT":
			while n < self.tex.levels and self.w >> n >= 4 and self.h >> n >= 4:
				n += 1
		return n

	def above(self):
		"""How many levels of the new picture are larger than the game's"""
		n = 0
		while self.W >> n > self.w and self.H >> n > self.h:
			n += 1
		return n

	def now(self):
		bits = self.tex.bits if self.tex and self.tex.fmt[:3] == "DXT" else 32
		return self.w * self.h * bits // 8 * (4 / 3 if self.given() > 1 else 1)

	def size(self, drop=None):
		"""Bytes on the chip, with the pack's picture or the game's own"""
		if not self.png:
			return self.now()
		w, h = self.W >> (self.drop if drop is None else drop), self.H >> (self.drop if drop is None else drop)
		texel = 0.5 if self.opaque else 1
		if not self.scene:
			return w * h * texel
		n = self.levels(drop)
		return sum(max((w >> k) * (h >> k), 16) * texel for k in range(n))

	def levels(self, drop=None):
		return self.above() - (self.drop if drop is None else drop) + self.given() if self.scene else 1


def disc():
	pics = {}
	for t in hd_tex.textures():
		key = hd_tex.key(t.data, t.size0 // 4)
		if t.pal:
			key = hd_tex.key(t.pal, 256, key)
		p = pics.setdefault((key, t.nv << 24 | t.w << 12 | t.h), Pic(key, t.nv, t.w, t.h))
		p.tex = p.tex if p.tex and p.tex.levels >= t.levels else t
		p.paths.append(t.path)
	return pics


def never():
	f = os.path.join(HD, "never.txt")
	return {int(x.split()[0], 16) for x in open(f) if x.strip() and x[0] != "#"} if os.path.exists(f) else set()


def load(f):
	return np.asarray(Image.open(f).convert("RGBA"))


def pictures(say=print):
	"""Every texture of the disc, with its new picture where there is one"""
	pics, no, gone = disc(), never(), 0
	for f in sorted(glob.glob(os.path.join(OUT, "*/*.png"))):
		m = NAME.search(f)
		if not m:
			say(f"LEFT OUT {f}: its name is not <KEY>_<w>x<h>_f<FMT>.png")
			continue
		key, w, h, nv = int(m[1], 16), int(m[2]), int(m[3]), int(m[4], 16)
		p = pics.get((key, nv << 24 | w << 12 | h)) or Pic(key, nv, w, h)
		if key in no:
			say(f"LEFT OUT {f}: in never.txt")
			continue
		try:
			a = load(f)
		except FileNotFoundError:  # (being made again)
			gone += 1
			continue
		except Exception as e:     # (another group may be writing it)
			say(f"LEFT OUT {f}: {e}")
			continue
		p.H, p.W = a.shape[:2]
		if p.png or p.W & (p.W - 1) or p.H & (p.H - 1) or min(p.W, p.H) < 4 or max(p.W, p.H) > 2048:
			say(f"LEFT OUT {f}: " + ("twice in out/" if p.png else f"{p.W}x{p.H}"))
			continue
		p.png, p.opaque, p.group = f, bool((a[:, :, 3] == 255).all()), f.split("/")[-2]
		if not p.tex:
			p.paths = p.paths or ["memory/" + p.group]
		pics[p.key, p.dims] = p
	for f in glob.glob(os.path.join(HD, "*.json")):
		if f.endswith("area.json"):
			continue
		info = json.load(open(f))
		for name, v in info.items() if isinstance(info, dict) else ():
			if isinstance(v, dict) and (v.get("at_once") or v.get("class") == "console") and NAME.match(name.removesuffix(".png") + ".png"):
				m = NAME.match(name.removesuffix(".png") + ".png")
				p = pics.get((int(m[1], 16), int(m[4], 16) << 24 | int(m[2]) << 12 | int(m[3])))
				if p:
					p.at_once = True
	if gone:
		say(f"LEFT OUT {gone} pictures that were being made again: run this once more")
	budget(pics, say)
	return pics


def area():
	f = os.path.join(HD, "area.json")
	return json.load(open(f)) if os.path.exists(f) else {}


def players(pics):
	"""{archive/file: its pictures}, one for each player of the disc"""
	who = collections.defaultdict(list)
	for p in pics.values():
		for f in {"/".join(q.split("/")[1:3]) for q in p.paths if q.startswith("xf/xf000002/")}:
			who[f].append(p)
	return who


def match(pics):
	"""-> {court: its pictures}, {player: his}, the HUD's"""
	courts = collections.defaultdict(list)
	for p in pics.values():
		for c in p.courts:
			courts[c].append(p)
	# (the effects, the ball and the referee are the same in every court: those a match was seen to draw)
	seen = set().union(*area().values())
	hud = [p for p in pics.values() if any(q.startswith(MATCH) for q in p.paths) or not p.courts and p.name in seen and p.paths[0].startswith(("xf/xf000003", "xf/xf000004"))]
	return courts, players(pics), hud


def six(who):
	return sum(sorted((sum(p.size() for p in v) for v in who.values()), reverse=True)[:PLAYERS])


def budget(pics, say):
	courts, who, hud = match(pics)
	seen = area()
	scene = [p for p in pics.values() if p.png and p.scene]
	for p in scene:
		p.drop = p.above()
	fixed, shared = sum(p.size() for p in hud), {p.name for p in hud}

	def weight(p):
		w = [seen.get(c, {}).get(p.name, 0) for c in p.courts] or [v.get(p.name, 0) for v in seen.values()]
		w = [x for x in w if x]
		if p.courts:
			return (sum(w) / len(w) if w else 1e-5)
		# (a player's: one measured says how much of the screen that part of the body has)
		return parts.get(part(p), 1e-4) * LOOKED_AT

	def part(p):
		return p.paths[0].split("/")[-1], p.w * p.h

	parts = collections.defaultdict(list)
	for v in seen.values():
		for p in pics.values():
			if not p.courts and p.scene and p.name in v:
				parts[part(p)].append(v[p.name])
	parts = {k: sum(v) / len(v) for k, v in parts.items()}

	todo = sorted((not (d == p.above() - 1 and not p.courts and part(p)[0] in FIRST), -weight(p) / (p.size(d) - p.size(d + 1)) * (0.4 if d < p.above() - 1 else 1), p.name, d, p) for p in scene for d in range(p.above()))
	# Those of one part of the body go up together: no player looks worse than the next
	groups, order = collections.defaultdict(list), []
	for _, w, name, d, p in todo:
		g = (d, name) if p.courts or name in shared else (p.above() - d, "player") + part(p)
		if g not in groups:
			order.append(g)
		groups[g].append((p, d))
	use = {c: sum(p.size() for p in v) for c, v in courts.items()}
	six_now = six(who)
	refused = 0
	for g in sorted(order, key=lambda g: order.index(g)):
		step = [(p, d) for p, d in groups[g] if p.drop == d + 1]
		for p, d in step:
			p.drop = d
		if step and g[1] == "player":
			new, more = six(who), {}
		elif step and step[0][0].name in shared:
			new, more = six_now + step[0][0].size(step[0][1]) - step[0][0].size(step[0][1] + 1), {}
		else:
			new, more = six_now, collections.Counter({c: p.size(d) - p.size(d + 1) for p, d in step for c in p.courts})
		if max([use[c] + more.get(c, 0) for c in use if new > six_now or c in more] or [0]) + new + fixed > BUDGET:
			for p, d in step:
				p.drop = d + 1
			refused += len(step)
			continue
		if step and step[0][0].name in shared:
			fixed += new - six_now
		else:
			six_now = new
		for c in more:
			use[c] += more[c]
	say(f"six players at most {six_now / 2 ** 20:.2f} MB, HUD, ball and effects {fixed / 2 ** 20:.2f} MB; {refused} levels did not fit")
	for c, v in sorted(courts.items()):
		say(f"{c:7} {len(v):3} textures, {sum(bool(p.png) for p in v):3} new, {sum(bool(p.png) and p.drop > 0 for p in v):3} of them cut; "
			f"{sum(p.now() for p in v) / 2 ** 20:5.2f} MB as the game's, {use[c] / 2 ** 20:5.2f} MB with the pack; the match {(use[c] + six_now + fixed) / 2 ** 20:5.2f} MB")


def dxt(rgba, tmp, want=0):
	"""One level as DXT; want: 0x0C or 0x0F whatever its alpha is"""
	h, w = rgba.shape[:2]
	full = np.pad(rgba, ((0, max(0, 4 - h)), (0, max(0, 4 - w)), (0, 0)), "edge")
	png, dds = os.path.join(tmp, "t.png"), os.path.join(tmp, "t.dds")
	Image.fromarray(full).save(png, compress_level=0)
	subprocess.run([DDS, png, dds], check=True, stdout=subprocess.DEVNULL)
	d = open(dds, "rb").read()
	fmt, d = 0x0C if d[84:88] == b"DXT1" else 0x0F, d[128:]
	if fmt == 0x0C and want == 0x0F:   # (a level without see-through texels in a picture that has them)
		d = b"".join(b"\xff\xff" + bytes(6) + d[i:i + 8] for i in range(0, len(d), 8))
	elif fmt != (want or fmt):
		sys.exit(f"{png}: see-through texels in an opaque picture")
	return fmt, d


def smaller(a, w, h):
	"""An average that does not mix in the colour of what cannot be seen"""
	if (a[:, :, 3] == 255).all():
		return np.asarray(Image.fromarray(a).resize((w, h), Image.BOX))
	k = a.astype(np.float32)
	k[:, :, :3] *= (k[:, :, 3:] + 0.5) / 255.5
	b = np.dstack([np.asarray(Image.fromarray(k[:, :, c], "F").resize((w, h), Image.BOX)) for c in range(4)])
	b[:, :, :3] *= 255.5 / (b[:, :, 3:] + 0.5)
	return np.clip(b + 0.5, 0, 255).astype(np.uint8)


def dxt_rgba(fmt, w, h, data):
	head = bytearray(128)
	head[:4] = b"DDS "
	struct.pack_into("<7I", head, 4, 124, 0x81007, h, w, len(data), 0, 1)
	struct.pack_into("<2I4s", head, 76, 32, 4, fmt.encode())
	struct.pack_into("<I", head, 108, 0x1000)
	return np.array(Image.open(io.BytesIO(bytes(head) + data)).convert("RGBA"))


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


def game(p):
	"""The game's own picture: from the disc, or what its group wrote in src/ for a key the disc does not hold"""
	t = p.tex
	if not t:
		f = glob.glob(os.path.join(HD, "src/*", p.name + ".png"))
		return load(f[0]) if f else None
	if t.fmt[:3] == "DXT":
		return dxt_rgba(t.fmt, t.w, t.h, t.data)
	if t.fmt == "P8":
		a = np.frombuffer(t.pal, np.uint8).reshape(256, 4)[np.frombuffer(t.data, np.uint8)[:t.w * t.h]]
	else:
		a = np.frombuffer(t.data, np.uint8)[:t.w * t.h * 4].reshape(-1, 4)
	if t.morton and not (t.w & (t.w - 1) or t.h & (t.h - 1)):
		a = a[swizzle_map(t.w, t.h).ravel()]
	return np.ascontiguousarray(a.reshape(t.h, t.w, 4)[:, :, [2, 1, 0, 3]])


def encode(p, tmp):
	"""-> format, levels, lowest alpha, how many bytes, those bytes (LZ4 if they are fewer), from the largest level that goes in"""
	src = os.path.join(CACHE, p.name + ".dxt")
	stamp = struct.pack("<dI2B", os.path.getmtime(p.png), os.path.getsize(p.png), p.drop, p.levels())
	if os.path.exists(src):
		d = open(src, "rb").read()
		if d[:len(stamp)] == stamp:       # (made from the same picture)
			return *d[len(stamp):len(stamp) + 3], *struct.unpack("<I", d[len(stamp) + 3:len(stamp) + 7]), d[len(stamp) + 7:]
	a = load(p.png)
	want, out, low = 0x0C if p.opaque else 0x0F, [], 255
	own = p.scene and not p.opaque and p.tex
	more = p.tex.data + p.tex.more if own and p.tex.fmt[:3] == "DXT" else b""
	for k in range(p.above() + p.given() if p.scene else 1):
		w, h, g = max(p.W >> k, 1), max(p.H >> k, 1), k - p.above()
		if own and g == 0 and not more:
			lv = game(p)
			d = dxt(lv, tmp, want)[1]
		elif own and g >= 0:
			gw, gh = p.w >> g, p.h >> g
			n = ((gw + 3) // 4) * ((gh + 3) // 4) * p.tex.bits * 2
			raw, more = more[:n], more[n:]
			lv = dxt_rgba(p.tex.fmt, gw, gh, raw)
			d = dxt(lv, tmp, want)[1]
			if p.tex.fmt != "DXT1":    # its colours as the disc has them: coded again they would lose
				d = b"".join(d[i:i + 8] + raw[i + 8:i + 16] for i in range(0, len(d), 16))
		else:
			lv = smaller(a, w, h) if k else a
			if k < p.drop:
				continue
			d = dxt(lv, tmp, want)[1]
		low = min(low, int(lv[:, :, 3].min()))
		out.append(d)
	raw = b"".join(out)
	z = lz4(raw)
	res = want, len(out), 255 if want == 0x0C else max(0, low - 24), len(raw), z if len(z) < len(raw) - 64 else raw
	os.makedirs(CACHE, exist_ok=True)
	with open(src, "wb") as f:
		f.write(stamp + bytes(res[:3]) + struct.pack("<I", res[3]) + res[4])
	return res


def lz4(raw):
	out = ctypes.create_string_buffer(LZ4.LZ4_compressBound(len(raw)))
	n = LZ4.LZ4_compress_HC(raw, out, len(raw), len(out), 12)
	return out.raw[:n]


def write(entries, path):
	"""entries: (key, dims, w, h, fmt, levels, amin, flags, size unpacked, bytes)"""
	entries.sort(key=lambda e: e[:2])
	off, index, data = 16 + 28 * len(entries), [], []
	for key, dims, w, h, fmt, levels, amin, flags, size, z in entries:
		flags |= len(z) < size
		index.append(struct.pack("<5I2H4B", key, dims, off, len(z), size, w, h, fmt, levels, amin, flags))
		data.append(z)
		off += len(z)
	with open(path + ".tmp", "wb") as f:
		f.write(b"FSHD" + struct.pack("<3I", 1, len(entries), 0) + b"".join(index) + b"".join(data))
	os.rename(path + ".tmp", path)
	print(f"{path}: {len(entries)} pictures, {off / 2 ** 20:.1f} MB")


def pack(only=False):
	"""only: the Vita's buttons, our own drawings, for the game's package (app0:buttons.pak): what is read when there is no HD pack"""
	pics = [p for p in pictures().values() if p.png and (p.at_once or not only)]
	rows, entries = [], []
	with tempfile.TemporaryDirectory(prefix="nba-hd-") as tmp:
		def one(p):
			own = os.path.join(tmp, str(threading.get_ident()))
			os.makedirs(own, exist_ok=True)
			try:
				return encode(p, own)
			except (OSError, subprocess.CalledProcessError) as e:
				print(f"LEFT OUT {p.png}: {e}")
		for p, made in zip(pics, concurrent.futures.ThreadPoolExecutor(2).map(one, pics)):
			if not made:
				continue
			fmt, levels, amin, size, d = made
			drop = p.drop if p.scene else 0
			entries.append((p.key, p.dims, p.W >> drop, p.H >> drop, fmt, levels, amin, 2 if p.at_once else 0, size, d))
			rows += [(c, -size, p.key, p.dims) for c in p.courts]
	if only:
		write(entries, os.path.join(P, "profile/vita/buttons.pak"))
		return
	have = {p.name + ".dxt" for p in pics}
	for f in os.listdir(CACHE):
		if f not in have:
			os.remove(os.path.join(CACHE, f))
	if len({e[1] for e in entries if e[7]}) > 15:
		sys.exit("more than 15 sizes among the at_once ones: the port's table does not hold them")
	write(entries, PACK)
	with open(PACK[:-4] + ".lst", "w") as f:       # read while the court loads: the port holds 256 a court
		f.writelines(f"{c} {k:08x} {d:08x}\n" for c, _, k, d in sorted(rows))
	n = collections.Counter(p.group for p in pics)
	print(", ".join(f"{g} {c}" for g, c in n.items()))


def test(path, miss=False):
	pics = disc()
	if miss:
		write([(0, d, 4, 4, 0x0C, 1, 255, 0, 8, bytes(8)) for d in {p.dims for p in pics.values()}], path)
		return
	colour = lambda p: 0xF81F if p.courts else 0xF800 if p.scene else 0x07E0
	write([(p.key, p.dims, 4, 4, 0x0C, 1, 255, 0, 8, struct.pack("<2HI", colour(p), 0, 0x50505050)) for p in pics.values()], path)


def used(dirs):
	"""area.txt's lines: key, width, height, format, pixels, draws, frame, how (1 blended, 2 alpha test, 4 neither)"""
	pics, f = disc(), os.path.join(HD, "area.json")
	tables = json.load(open(f)) if os.path.exists(f) else {}
	total = collections.Counter()
	where = collections.defaultdict(set)
	for d in dirs:
		run, last = collections.Counter(), 0
		for x in open(os.path.join(d, "area.txt")):
			k, w, h, nv, px, n, frame, *how = x.split()
			run[f"{k}_{w}x{h}_f{nv}"] += int(px)
		of = collections.Counter(c for name in run for c in getattr(pics.get(ident(name)), "courts", ()))
		court = of.most_common(1)[0][0]
		scene = {n: v for n, v in run.items() if ident(n) in pics and pics[ident(n)].scene}
		whole = sum(scene.values()) or 1
		tables[court] = {n: round(v / whole, 7) for n, v in scene.items()}
		tables.setdefault("_all", {}).update({n: 0 for n in run})
	every = set().union(*tables.values())
	with open(os.path.join(HD, "used.txt"), "w") as f2:
		f2.write("# The textures the game drew in the desktop runs (hd.py used): key, size, format, share of the scene (most of any court, 0 for\n"
			"# the menus), levels on the disc, where they come from. 'memory': no file of the disc has that key\n")
		for n in sorted(every, key=lambda n: (pics[ident(n)].paths[0] if ident(n) in pics else "~", n)):
			p = pics.get(ident(n))
			f2.write(f"{n} {max(v.get(n, 0) for c, v in tables.items()):.5f} {p.tex.levels if p else 0} {' '.join(p.paths[:3]) if p else 'memory'}\n")
	json.dump(tables, open(f, "w"))
	print(len(every), "textures,", sum(ident(n) not in pics for n in every), "of them not on the disc;", ", ".join(c for c in tables if c != "_all"))


def ident(name):
	m = NAME.match(name + ".png")
	return int(m[1], 16), int(m[4], 16) << 24 | int(m[2]) << 12 | int(m[3])


def main():
	a = sys.argv[1:]
	if a == ["plan"]:
		pics = pictures()
		for p in sorted((p for p in pics.values() if p.png and p.scene and p.drop), key=lambda p: p.paths[0]):
			print(f"{p.name} made {p.W}x{p.H}, goes in " + f"{p.W >> p.drop}x{p.H >> p.drop}", p.paths[0])
	elif a == ["buttons"]:
		pack(True)
	elif a == ["pack"]:
		pack()
	elif a[:1] == ["used"]:
		used(a[1:])
	elif a[:1] == ["test"] and len(a) in (2, 3):
		test(a[1], a[2:] == ["miss"])
	else:
		sys.exit(__doc__)


if __name__ == "__main__":
	main()
