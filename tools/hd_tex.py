#!/usr/bin/env python3
"""hd_tex.py -- The disc's textures: what there is and where

Usage: hd_tex.py files [text]     every file inside the archives, by extension (with <text>: their paths)
       hd_tex.py list             the textures, by kind and format

Reads work/disc only. Textures live in EA's SHPX files, inside BIGF / BIG4 / BIG3 / C0FB archives with RefPack.
Copied from FIFA Street 2's tools/hd_tex.py: the same formats.
"""
import collections
import ctypes
import glob
import os
import struct
import subprocess
import sys

P = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(P, "work/disc/")
HD = os.path.join(P, "work/hd")
# SHPX type: name, NV2A colour format, bits per texel
FORMATS = {0x60: ("DXT1", 0x0C, 4), 0x61: ("DXT3", 0x0E, 8), 0x62: ("DXT5", 0x0F, 8), 0x7B: ("P8", 0x0B, 8), 0x7D: ("ARGB", 0x06, 32)}

C = r"""
#include <stdint.h>
#include <string.h>
uint32_t hd_key(const uint32_t *p, uint32_t n, uint32_t h) { uint32_t i; for (i = 0; i < n; i++) h = (h ^ p[i]) * 16777619u; return h; }
int refpack(const uint8_t *s, int n, uint8_t *d, int size)
{
	int i = 2 + (s[0] & 0x80 ? 4 : 3) * (s[0] & 1 ? 2 : 1), o = 0;
	while (i < n) {
		int c = s[i], lit, count = 0, back = 0;
		if (c < 0x80) { lit = c & 3; count = (c >> 2 & 7) + 3; back = ((c & 0x60) << 3) + s[i + 1] + 1; i += 2; }
		else if (c < 0xC0) { lit = s[i + 1] >> 6; count = (c & 0x3F) + 4; back = ((s[i + 1] & 0x3F) << 8) + s[i + 2] + 1; i += 3; }
		else if (c < 0xE0) { lit = c & 3; count = ((c & 0x0C) << 6) + s[i + 3] + 5; back = ((c & 0x10) << 12) + (s[i + 1] << 8) + s[i + 2] + 1; i += 4; }
		else if (c < 0xFC) { lit = ((c & 0x1F) << 2) + 4; i++; }
		else { lit = c & 3; i++; n = 0; }
		if (o + lit + count > size) return -1;
		memcpy(d + o, s + i, lit); o += lit; i += lit;
		if (back > o) return -1;
		while (count--) { d[o] = d[o - back]; o++; }
	}
	return o;
}
"""


def library():
	so = os.path.join(HD, "hd_c.so")
	if not os.path.exists(so) or os.path.getmtime(so) < os.path.getmtime(__file__):
		os.makedirs(HD, exist_ok=True)
		tmp = f"{so}.{os.getpid()}"
		subprocess.run(["cc", "-O2", "-shared", "-fPIC", "-x", "c", "-", "-o", tmp], input=C.encode(), check=True)
		os.rename(tmp, so)
	lib = ctypes.CDLL(so)
	lib.hd_key.restype = ctypes.c_uint32
	return lib


LIB = library()


def key(data, n, h=2166136261):
	"""gpu_hd_key() of nv2a_gpu_gl.inc: FNV-1a over n words"""
	return LIB.hd_key(bytes(data), n, h)


def unpack(d):
	wide = 4 if d[0] & 0x80 else 3
	size = int.from_bytes(d[2:2 + wide], "big")
	out = ctypes.create_string_buffer(size + 1)
	if LIB.refpack(bytes(d), len(d), out, size) != size:
		raise ValueError("bad RefPack stream")
	return out.raw[:size]


def walk(path, d):
	if d[1:2] == b"\xfb" and d[0] & 0x3E == 0x10:
		d = unpack(d)
	if d[:2] == b"\xc0\xfb":
		pos = 6
		for _ in range(struct.unpack(">H", d[4:6])[0]):
			offset, size = int.from_bytes(d[pos:pos + 3], "big"), int.from_bytes(d[pos + 3:pos + 6], "big")
			end = d.index(b"\0", pos + 6)
			yield from walk(path + "/" + d[pos + 6:end].decode("latin1"), d[offset:offset + size])
			pos = end + 1
		return
	if d[:4] not in (b"BIGF", b"BIG4", b"BIG3"):
		yield path, d
		return
	n = 3 if d[3:4] == b"3" else 4      # (BIG3, what preloadz.big is: three-byte offsets)
	pos = 16
	for i in range(struct.unpack(">I", d[8:12])[0]):
		offset, size = int.from_bytes(d[pos:pos + n], "big"), int.from_bytes(d[pos + n:pos + 2 * n], "big")
		end = d.index(b"\0", pos + 2 * n)
		yield from walk(path + "/" + (d[pos + 2 * n:end].decode("latin1") or f"{i:05d}"), d[offset:offset + size])
		pos = end + 1


def files():
	for f in sorted(glob.glob(DATA + "**/*", recursive=True)):
		if not os.path.isfile(f) or f[len(DATA):].split("/")[0] in ("music", "movies", "speech", "sfx") or f.endswith((".xbe", ".json", ".xbx")):
			continue
		yield from walk(f[len(DATA):], open(f, "rb").read())


class Tex:
	"""One picture of a SHPX file: level 0, its palette, and the smaller levels behind it (DXT ones)"""

	def __init__(self, path, d, o):
		self.path, self.type = path, d[o]
		self.w, self.h = struct.unpack("<2H", d[o + 4:o + 8])
		v = struct.unpack("<I", d[o + 12:o + 16])[0]
		self.levels, self.morton = (v >> 28) + 1, bool(v & 0x2000)
		self.fmt, self.nv, self.bits = FORMATS[self.type]
		step = int.from_bytes(d[o + 1:o + 4], "little")
		self.size0 = self.w * self.h * self.bits // 8
		self.data = d[o + 16:o + 16 + self.size0]
		self.more = d[o + 16 + self.size0:o + step if step else len(d)] if self.levels > 1 and self.fmt[:3] == "DXT" else b""
		self.pal, self.colours = b"", 0
		while step and self.fmt == "P8":        # (what hangs from it: palette 0x2A, name 0x70...)
			o += step
			step = int.from_bytes(d[o + 1:o + 4], "little")
			if d[o] == 0x2A:
				self.colours = struct.unpack("<H", d[o + 4:o + 6])[0]
				self.pal = d[o + 16:o + 16 + 4 * self.colours].ljust(1024, b"\0")


def kind(path):
	"""By its file on the disc only; each hd_<group>.py says what is inside"""
	return "/".join(path.split("/")[:2]) if path.startswith("xf/xf") else path.split("/")[0]


def shapes(path, d):
	for i in range(struct.unpack("<I", d[8:12])[0]):
		o = struct.unpack("<I", d[20 + 8 * i:24 + 8 * i])[0]
		name = d[16 + 8 * i:20 + 8 * i].decode("latin1").strip("\0 ")
		if d[o] in FORMATS:
			yield Tex(path + "/" + name, d, o)
		else:
			print(f"{path}/{name}: picture type {d[o]:02x} not read", file=sys.stderr)


def textures():
	for path, d in files():
		if d[:4] == b"SHPX":
			yield from shapes(path, d)


def main():
	if sys.argv[1:2] == ["files"]:
		seen = collections.defaultdict(lambda: [0, 0, collections.Counter(), ""])
		for path, d in files():
			if len(sys.argv) > 2:
				if sys.argv[2] in path:
					print(len(d), path, d[:8])
				continue
			e = seen[path.split("/")[0] + ("/" + path.split("/")[1] if path.count("/") > 1 and path.split("/")[0] in ("aptanims", "hud", "stadium") else ""), path.split(".")[-1]]
			e[0] += 1
			e[1] += len(d)
			e[2][d[:4]] += 1
			e[3] = path
		for k, e in sorted(seen.items()):
			print(k, e[0], e[1], e[2].most_common(2), e[3])
	elif sys.argv[1:] == ["list"]:
		seen = collections.defaultdict(lambda: [0, 0, 0, 0, collections.Counter()])
		for t in textures():
			e = seen[kind(t.path), t.fmt]
			e[0] += 1
			e[1] += t.w * t.h * (t.bits if t.fmt[:3] == "DXT" else 32) // 8
			e[2] += t.levels > 1
			e[3] += t.morton
			e[4][f"{t.w}x{t.h}"] += 1
		for (k, fmt), (n, size, mips, morton, sizes) in sorted(seen.items()):
			print(f"{k:14} {fmt:5} {n:5}  {size / 1048576:7.2f} MB GPU  mips {mips:4} morton {morton:4}  " + " ".join(f"{s}:{c}" for s, c in sizes.most_common(9)))
	else:
		sys.exit(__doc__)


if __name__ == "__main__":
	main()
