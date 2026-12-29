#!/usr/bin/env python3
"""player.py -- Plays the desktop build from outside, with the game's memory in view

  player.py serve <name> [VAR=value...]    runs the game (SAVE=<folder>, GAME=<binary>) until "quit"; work/tmp/player-<name>/
  player.py <name> <command>...            several in a row: press:<button[+button][:ms]>  wait:<s>  shot:<png>  dump:<file>
                                           read:<hex>[:n]  write:<hex>:<value>[:size]  file:<text of the log>:<s at most>  quit

Memory: the guest's 64 MB, by the address the game uses (dump: from 0). The desktop's pad takes one press after another
"""
import glob, os, re, socket, struct, subprocess, sys, time

P = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def folder(name):
	return f"{P}/work/tmp/player-{name}"


class Game:
	def __init__(self, name, extra):
		self.d = folder(name)
		os.makedirs(self.d + "/save", exist_ok=True)
		for f in glob.glob(self.d + "/fb*"):
			os.remove(f)
		open(self.d + "/pad", "w").close()
		env = dict(os.environ, RECOMP_MUTE="1", RECOMP_HEADLESS="1", RECOMP_PB_EXEC="1", RECOMP_VBLANK="paced", RECOMP_AC97_READY="1", RECOMP_USB="1",
			RECOMP_PAD_LIVE=self.d + "/pad", RECOMP_GPU="1", RECOMP_PRESENT_DUMP=self.d + "/fb", RECOMP_PRESENT_DUMP_EVERY="30", SDL_AUDIODRIVER="dummy")
		env.update(x.split("=", 1) for x in extra)
		self.log = open(self.d + "/log", "wb")
		self.p = subprocess.Popen([os.environ.get("GAME", P + "/work/build-pc/nbastreetv2"), P + "/work/disc", os.environ.get("SAVE", self.d + "/save")],
			cwd=P + "/work", env=env, stdout=self.log, stderr=subprocess.STDOUT)
		self.mem = None
		self.base = 0

	def at(self, a):
		if not self.mem:
			self.mem = open(f"/proc/{self.p.pid}/mem", "r+b", 0)
			# The executable's header, wherever the runtime put the guest's memory
			for line in open(f"/proc/{self.p.pid}/maps"):
				lo = int(line.split("-")[0], 16)
				for base in (lo, lo - 0x10000):
					try:
						self.mem.seek(base + 0x10000)
						if self.mem.read(4) == b"XBEH":
							self.base = base
							return base + a
					except (OSError, ValueError, OverflowError):
						pass
			raise RuntimeError("the guest's memory was not found")
		return self.base + a

	def do(self, c):
		op, _, arg = c.partition(":")
		if op == "press":
			open(self.d + "/pad", "a").write(arg + "\n")
			ms = int(arg.split(":")[1]) if ":" in arg else 150
			time.sleep((ms + 250) / 1000)
		elif op == "wait":
			time.sleep(float(arg))
		elif op == "shot":
			f = sorted(glob.glob(self.d + "/fb*"), key=os.path.getmtime)
			if len(f) < 2:
				return "no picture"
			subprocess.run(["magick", f[-2], "-resize", "640x480!", arg])
			for x in f[:-3]:
				os.remove(x)
		elif op == "dump":
			a = self.at(0)
			self.mem.seek(a + 0x10000)
			open(arg, "wb").write(bytes(0x10000) + self.mem.read(0x3FF0000))
		elif op == "read":
			a, _, n = arg.partition(":")
			self.mem or self.at(0)
			self.mem.seek(self.at(int(a, 16)))
			return " ".join("%X" % x for x in struct.unpack("<%dI" % int(n or 1), self.mem.read(4 * int(n or 1))))
		elif op == "write":
			a, v, *n = arg.split(":")
			self.mem or self.at(0)
			self.mem.seek(self.at(int(a, 16)))
			self.mem.write((int(v, 0) & 0xFFFFFFFF).to_bytes(4, "little")[:int(n[0]) if n else 4])
		elif op == "file":
			text, _, most = arg.rpartition(":")
			end = time.time() + float(most)
			while time.time() < end:
				if text.encode() in open(self.d + "/log", "rb").read():
					return "seen"
				time.sleep(0.3)
			return "not seen"
		elif op == "quit":
			self.p.kill()
		else:
			return "what?"
		return "ok"


def main():
	if sys.argv[1] == "serve":
		g = Game(sys.argv[2], sys.argv[3:])
		path = f"{g.d}/socket"
		if os.path.exists(path):
			os.remove(path)
		s = socket.socket(socket.AF_UNIX)
		s.bind(os.path.relpath(path))
		s.listen(4)
		s.settimeout(2)
		while g.p.poll() is None:
			try:
				c = s.accept()[0]
			except TimeoutError:
				continue
			for line in c.makefile():
				try:
					r = g.do(line.strip())
				except Exception as e:
					r = f"error: {e}"
				c.sendall((r + "\n").encode())
				if line.strip() == "quit":
					return
		print("ended with", g.p.returncode)
	else:
		s = socket.socket(socket.AF_UNIX)
		s.connect(os.path.relpath(folder(sys.argv[1]) + "/socket"))
		f = s.makefile()
		for c in sys.argv[2:]:
			s.sendall((c + "\n").encode())
			r = f.readline().strip()
			if r != "ok":
				print(c, "->", r)


main()
