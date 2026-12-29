#!/usr/bin/env python3
# live.py -- What each function really needs from the register file, for the whole program
#
# calls.py says which registers a function touches. This one says which values are still wanted: registers are
# written back only if somebody reads them later, the registers a function saves for its caller are no longer copied
# through the title's stack (the caller has them in its own locals), and the return address and the inherited frame
# are stored only for those that look at them. The profile build fills everything left out with 0xBADxxxxx.
import re

import calls

PARTS = {'eax': 0x7, 'ecx': 0x38, 'edx': 0x1C0, 'ebx': 0xE00, 'esi': 0x1000, 'edi': 0x2000, 'ebp': 0x4000, 'g_ebp': 0x8000, 'g_seh_ebp': 0x10000}
LOW, HIGH8, UPPER = 0o1111, 0o2222, 0o4444	# al, ah and the rest of each of the first four
FLAGS = {'_fa': 1 << 17, '_fb': 1 << 18, '_fas': 1 << 19, '_fbs': 1 << 20, '_cf': 1 << 21, '_flags': 1 << 22}
FILE = 0x1FFFF - 0x4000		# what a call can see: all but the local ebp
ALL = 0x7FFFFF
SCRATCH, KEPT = 0x1FF, 0xE00 | 0x3000
NAMES = dict(PARTS, **FLAGS)
SAVED = ('ebx', 'esi', 'edi', 'ebp')

WORD = re.compile(r'\b(?:(LO8|HI8|LO16)\((e[abcd]x)\)|(?:g_)?(e[abcd]x|esi|edi)\b|(g_ebp|g_seh_ebp|ebp|_fas?|_fbs?|_cf|_flags)\b)')
ASSIGN = re.compile(r'(?:uint32_t |int )?(?:g_)?(eax|ecx|edx|ebx|esi|edi|ebp|seh_ebp|_fas?|_fbs?|_cf|_flags)\s*=(?!=)\s*(.*)$', re.S)
SET = re.compile(r'SET_(LO8|HI8|LO16)\((e[abcd]x), (.*)\)$', re.S)
LOW16 = re.compile(r'\((e[abcd]x) & 0xFFFF0000u\) \| (.*)$', re.S)
MASK = re.compile(r'(e[abcd]x) ([&|]) (0x[0-9A-Fa-f]+|\d+)u?$')
CONTROL = re.compile(r'\b(?:if|for|while|do|switch|case|default|else)\b')
NUMBER = r'(-?(?:0x[0-9A-Fa-f]+|\d+))u?'
PUSH = re.compile(r'PUSH32\(esp, (.*)\)$', re.S)
POP = re.compile(r'POP32\(esp, (\w+)\)$')
SHIFT = re.compile(rf'(esp|ebp) = (esp|ebp)(?: ([-+]) {NUMBER})?$')
PLUS = re.compile(rf'esp \+= {NUMBER}$')
TOUCH = re.compile(rf'\b(\w+)\((esp|ebp)(?: \+ {NUMBER})?(?=[,)])')
LEA = re.compile(rf'= (esp|ebp)(?: \+ {NUMBER})?$')
SIZE = {'8': 1, '16': 2, '32': 4, 'F': 4, 'D': 8}

def parts(kind, r):
	return PARTS[r] & (LOW if kind == 'LO8' else HIGH8 if kind == 'HI8' else LOW | HIGH8)

def reads(s):
	m = 0
	for kind, low, whole, other in WORD.findall(s):
		m |= parts(kind, low) if kind else PARTS[whole] if whole else NAMES[other]
	return m

# (killed, read, only if the result is wanted)
def effect(s):
	m = SET.match(s)
	if m:
		return parts(m[1], m[2]), reads(m[3]), True
	m = ASSIGN.match(s)
	if m and not re.search(r'[^=!<>]=[^=]', m[2]):
		name = m[1] if 'g_' + m[1] not in s[:m.start(2)] or m[1] not in ('ebp', 'seh_ebp') else 'g_' + m[1]
		e, kill = m[2], NAMES[name]
		n = LOW16.match(e)
		if n and n[1] == name:
			return kill & (LOW | HIGH8), reads(n[2]), True
		n = MASK.match(e)
		if n and n[1] == name:
			v = int(n[3], 0)
			if n[2] == '|':
				v = ~v
			p = kill & ((LOW if v & 0xFF else 0) | (HIGH8 if v & 0xFF00 else 0) | (UPPER if v & 0xFFFF0000 else 0))
			return kill, p, True
		return kill, reads(e), True
	m = PUSH.match(s)
	if m:
		return 0, reads(m[1]), False
	m = POP.match(s)
	if m and m[1] in PARTS:
		return PARTS[m[1]], 0, False
	return 0, reads(s), False

def pieces(s, start):
	"""The statements of s: (from, to)"""
	depth, a = 0, 0
	for m in re.finditer(r'[(){};]', s):
		c = m.group(0)
		if c == '(':
			depth += 1
		elif c == ')':
			depth -= 1
		elif depth <= 0:
			if s[a:m.start()].strip():
				yield a, m.start()
			a = m.end()
	if s[a:].strip():
		yield a, len(s)

class Item:
	__slots__ = ('kind', 'name', 'cond', 'line', 'start', 'end', 'text', 'kill', 'read', 'faint', 'order', 'loop')
	def __init__(self, kind, name, cond, line, start, end, text='', effect=(0, 0, False), order=-1):
		self.kind, self.name, self.cond, self.line, self.start, self.end, self.text = kind, name, cond, line, start, end, text
		self.kill, self.read, self.faint = effect
		if cond:
			self.kill = 0
			self.faint = False
		self.order = order

class Function:
	def __init__(self, text):
		text = calls.closed(text)
		self.special = bool(calls.SPECIAL.search(text))
		self.items = []
		self.labels = set()
		if self.special:
			self.calls = set(calls.DIRECT.findall(text)) if hasattr(calls, 'DIRECT') else set(re.findall(r'\bsub_[0-9A-F]{8}\b', text))
			return
		# Only the braces of a condition or a loop make what is inside them uncertain
		open_, hanging, region, order = [], False, None, 0
		for i, l in enumerate(text.split('\n')):
			if l.lstrip().startswith('#') or '_fp_value' in l or 'g_fp_top = (g_fp_top' in l and l.rstrip().endswith('\\'):
				continue
			code = l.split('/*')[0]
			if not code.strip():
				continue
			cond = any(open_) or hanging or bool(CONTROL.search(code))
			if any(open_) and region is None:
				region = len(self.items)
			at = 0
			branch = hanging or bool(CONTROL.search(code))
			for m in list(calls.EVENT.finditer(code)) + [None]:
				end = m.start() if m else len(code)
				for a, b in pieces(code[at:end], at):
					raw = code[at + a:at + b]
					s = raw.strip()
					a += len(raw) - len(raw.lstrip())
					e = effect(s)
					if s.startswith(('PUSH32(', 'POP32(')):
						order += 1
						self.items.append(Item('s', '', cond, i, at + a, at + b, s, e, order))
					elif e[0] or e[1] or 'esp' in s or calls.writes(s):
						self.items.append(Item('s', '', cond, i, at + a, at + b, s, e))
				if not m:
					break
				kind = m.lastgroup
				name = m.group('goto') or m.group('call') or m.group('tail') or m.group(0)
				at = m.end()
				if kind == 'label':
					name = name[:12]
					self.labels.add(name)
				elif kind == 'icall':
					# To the end of its arguments
					n = 1
					while n:
						n += {'(': 1, ')': -1}.get(code[at], 0)
						at += 1
				self.items.append(Item(kind, name, branch if kind in ('goto', 'ret') else cond, i, m.start(), at, code[m.start():at]))
			for c in code:
				if c == '{':
					open_.append(branch)
				elif c == '}' and open_:
					open_.pop()
			t = code.rstrip()
			hanging = t[-1] not in ';{}:' or branch and hanging and not t.endswith(';')
			if region is not None and not any(open_):
				# What a loop reads on its next turn
				r = 0
				for x in self.items[region:]:
					r |= x.read
				self.items.append(Item('s', '', True, i, 0, 0, '', (0, r, False)))
				region = None
		self.items = tuple(self.items)
		self.calls = {x.name for x in self.items if x.kind in ('call', 'tail')}

# ---- the title's stack: which pushes only keep a register for the caller, and who looks at its return address

class Mess(Exception):
	pass

class Places:
	"""Unknown depths, tied to each other by the jumps and returns"""
	def __init__(self):
		self.up = {}
	def find(self, v):
		o = 0
		while v in self.up:
			v, d = self.up[v]
			o += d
		return v, o
	def tie(self, a, b):
		(ra, oa), (rb, ob) = self.at(a), self.at(b)
		if ra == rb:
			if oa != ob:
				raise Mess
		elif ra == 0:
			self.up[rb] = (ra, oa - ob)
		else:
			self.up[ra] = (rb, ob - oa)
	def at(self, p):
		v, o = self.find(p[0])
		return v, o + p[1]

def stack(x, plain):
	"""-> (groups [(register, push orders, pop orders)], looks at its return address)"""
	places, fresh, labels, where = Places(), 0, {}, []
	aligned = set()
	esp, ebp = (0, 0), None
	frames = {}
	def reach(l):
		if l not in labels:
			labels[l] = esp
			frames[l] = ebp
		else:
			places.tie(labels[l], esp)
			if frames[l] != ebp:
				frames[l] = None if frames[l] is None or ebp is None or places.at(frames[l]) != places.at(ebp) else frames[l]
	def new():
		nonlocal fresh
		fresh += 1
		return fresh, 0
	items = x.items
	last = 0
	# ebp's place needs a second look where a loop comes back without it: twice is enough to notice, then it must hold
	for turn in range(6):
		esp, ebp, where, before = (0, 0), None, [], dict(frames)
		for n, i in enumerate(items):
			where.append((esp, ebp))
			k, s = i.kind, i.text
			if k == 'label':
				if esp is None:
					esp = labels.get(i.name)
					ebp = frames.get(i.name)
					if esp is None:
						labels[i.name] = esp = new()
						frames[i.name] = None
				else:
					reach(i.name)
					ebp = frames[i.name]
				where[-1] = (esp, ebp)
				continue
			if esp is None:
				continue
			if k == 's':
				if 'esp' not in s and not s.startswith('ebp = ') and s != 'POP32(esp, ebp)':
					continue
				if i.cond and (s.startswith(('PUSH32', 'POP32', 'esp ', 'ebp '))):
					raise Mess
				if s.startswith('PUSH32('):
					esp = (esp[0], esp[1] - 4)
				elif s.startswith('POP32('):
					if s == 'POP32(esp, ebp)':
						ebp = None
					esp = (esp[0], esp[1] + 4)
				else:
					m = SHIFT.match(s)
					p = PLUS.match(s)
					if m:
						b = esp if m[2] == 'esp' else ebp
						if b is None and m[1] == 'esp':
							raise Mess
						o = int(m[4], 0) * (-1 if m[3] == '-' else 1) if m[3] else 0
						b = b and (b[0], b[1] + o)
						if m[1] == 'esp':
							esp = b
						else:
							ebp = b
					elif p:
						esp = (esp[0], esp[1] + int(p[1], 0))
					elif re.match(r'esp = esp & ', s):
						esp = new()
						aligned.add(esp[0])
					elif re.match(r'(esp|ebp) = ', s):
						if s[2] == 'p' and s[1] == 's':
							raise Mess
						ebp = None
					elif re.match(r'esp\b', s):
						raise Mess
			elif k == 'goto':
				reach(i.name)
				if not i.cond:
					esp = None
			elif k == 'call':
				if plain.get(i.name) and plain[i.name] > 0:
					esp = (esp[0], esp[1] + plain[i.name])
				else:
					esp, ebp = new(), None
			elif k == 'icall':
				if i.name.startswith('RECOMP_ITAIL'):
					continue
				esp = new()
			elif k == 'tail':
				places.tie(esp, (0, 0))
			elif k == 'ret':
				if items[n - 1].kind == 'tail' or items[n - 1].kind == 'icall' and items[n - 1].name.startswith('RECOMP_ITAIL'):
					pass
				else:
					p = PLUS.match(items[n - 1].text)
					if not p:
						raise Mess
					places.tie(esp, (0, int(p[1], 0)))
				if not i.cond:
					esp = None
		if frames == before and turn:
			break
	else:
		raise Mess
	at = [(e and places.at(e), b and places.at(b)) for e, b in where]
	# Second part: what is saved at each point
	bad, bond, looks = set(), [], False
	states = {}
	order = 0
	def meet(l, clean, saved):
		if l not in states:
			states[l] = (clean, saved)
			return True
		c, s = states[l]
		k = {p: (r, a | saved[p][1]) for p, (r, a) in s.items() if p in saved and saved[p][0] == r}
		for q in (s, saved):
			for p, (r, a) in q.items():
				if p not in k:
					bad.update(a)
		if (c & clean, k) == (c, s):
			return False
		states[l] = (c & clean, k)
		return True
	for turn in range(50):
		clean, saved, again, bond = frozenset(SAVED), {}, False, []
		early = True
		for n, i in enumerate(items):
			k, s = i.kind, i.text
			esp, ebp = at[n]
			if k == 'label':
				if clean is not None:
					again |= meet(i.name, clean, saved)
				if i.name in states:
					clean, saved = states[i.name][0], dict(states[i.name][1])
				else:
					clean = None
				continue
			if clean is None or esp is None:
				continue
			root, top = esp
			def raised(to):
				for p in [p for p in saved if p[0] == to[0] and p[1] < to[1]]:
					bad.update(saved.pop(p)[1])
			if k == 's':
				# Whatever looks at one of the saved places
				if not s.startswith('PUSH32(esp') and not s.startswith('POP32('):
					for m in TOUCH.finditer(s):
						b = esp if m[2] == 'esp' else ebp
						if b is None:
							continue
						o = b[1] + int(m[3] or '0', 0)
						z = re.search(r'(8|16|32|F|D)$', m[1])
						z = SIZE[z[1]] if z else 16
						if b[0] == 0 and o < 4 and o + z > 0:
							looks = True
						for p, (r, a) in saved.items():
							if p[0] != b[0]:
								if p[0] not in aligned and b[0] not in aligned:
									bad.update(a)
							elif p[1] < o + z and o < p[1] + 4:
								bad.update(a)
					m = LEA.search(s)
					if m:
						b = esp if m[1] == 'esp' else ebp
						if b:
							o = b[1] + int(m[2] or '0', 0)
							for p, (r, a) in saved.items():
								if p == (b[0], o) and not s.startswith(('ebp = esp', 'esp = ')):
									bad.update(a)
				elif s.startswith('PUSH32('):
					for m in TOUCH.finditer(s[10:]):
						b = esp if m[2] == 'esp' else ebp
						if b:
							o = b[1] + int(m[3] or '0', 0)
							if b[0] == 0 and -4 < o < 4:
								looks = True
							for p, (r, a) in saved.items():
								if p[0] != b[0] and p[0] not in aligned and b[0] not in aligned or p[0] == b[0] and p[1] < o + 4 and o < p[1] + 4:
									bad.update(a)
				m = PUSH.match(s)
				if m:
					p = (root, top - 4)
					if p in saved:
						bad.update(saved.pop(p)[1])
					if m[1] in SAVED and m[1] in clean:
						saved[p] = (m[1], frozenset([i.order]))
					continue
				m = POP.match(s)
				if m:
					e = saved.pop((root, top), None)
					if e:
						if e[0] == m[1]:
							bond.append((m[1], e[1], i.order))
							clean |= {m[1]}
							continue
						bad.update(e[1])
					clean -= {m[1]}
					continue
				m = SHIFT.match(s)
				p = PLUS.match(s)
				if p:
					raised((root, top + int(p[1], 0)))
				elif m and m[1] == 'esp':
					b = esp if m[2] == 'esp' else ebp
					o = int(m[4], 0) * (-1 if m[3] == '-' else 1) if m[3] else 0
					if b and b[0] == root:
						raised((root, b[1] + o))
					elif root in aligned:
						raised((root, 1 << 30))
						if b:
							raised((b[0], b[1] + o))
					else:
						for r, a in saved.values():
							bad.update(a)
						saved = {}
				if early and s in ('ebp = g_ebp', 'ebp = g_seh_ebp', 'uint32_t ebp = 0'):
					continue
				if i.kill or i.cond:
					w = calls.writes(s)
					for r in SAVED[:3]:
						if w & calls.BITS[r]:
							clean -= {r}
					if re.search(r'(?<!_)\bebp\b\s*(?:=(?!=)|\+\+|--|[-+*/|&^]=)', s):
						clean -= {'ebp'}
				elif calls.writes(s) & 0x70 or re.search(r'(?<!_)\bebp\b\s*(?:=(?!=)|\+\+|--|[-+*/|&^]=)', s):
					clean -= {r for r in SAVED[:3] if calls.writes(s) & calls.BITS[r]}
					if re.search(r'(?<!_)\bebp\b\s*(?:=(?!=)|\+\+|--|[-+*/|&^]=)', s):
						clean -= {'ebp'}
			elif k == 'goto':
				again |= meet(i.name, clean, saved)
				if not i.cond:
					clean = None
			elif k == 'call':
				early = False
				if plain.get(i.name) and plain[i.name] > 0:
					raised((root, top + plain[i.name]))
					clean -= {r for r in SAVED[:3] if x.changes(i.name) & calls.BITS[r]}
				else:
					clean = frozenset()
					for r, a in saved.values():
						bad.update(a)
					saved = {}
			elif k == 'icall':
				early = False
				if i.name.startswith('RECOMP_ITAIL'):
					for r, a in saved.values():
						bad.update(a)
				else:
					t = at[n + 1][0] if n + 1 < len(items) else None
					if t is None or t[0] != root:
						for r, a in saved.values():
							bad.update(a)
						saved = {}
					else:
						raised(t)
			elif k in ('tail', 'ret'):
				for r, a in saved.values():
					bad.update(a)
				if k == 'ret' and not i.cond:
					clean = None
		if not again:
			break
	else:
		raise Mess
	# A pop is as good as every push that reaches it, and the other way round
	while True:
		n = len(bad)
		for r, a, o in bond:
			if a & bad or o in bad:
				bad |= a | {o}
		if len(bad) == n:
			break
	return [(r, a, o) for r, a, o in bond if o not in bad], looks

# ---- the whole program

def whole(bits):
	m = 0
	for r, b in calls.BITS.items():
		if bits & b and r != 'esp':
			m |= PARTS[r]
	return m

def back(m):
	b = 0
	for r, p in PARTS.items():
		if m & p and r in calls.BITS:
			b |= calls.BITS[r]
	return b

KEEPING = {}

class Program:
	def __init__(self, functions, known, outside, pointed, used, sure):
		"""functions: live.Function of each; known: calls.analyse's; outside: replaced by the host; pointed: called through a pointer;
		used: named in the host's own code"""
		self.f, self.known, self.outside, self.sure = functions, known, outside, sure
		_, self.read, self.change, self.vector, self.pops = known
		self.live_in, self.live_out = {}, {}
		self.drops, self.groups, self.looks = {}, {}, set()
		self.lost = []
		for n, x in functions.items():
			x.changes = lambda c: self.change.get(c, 0x1FF)
			self.live_in[n] = FILE if x.special else 0
			self.live_out[n] = 7 | whole(self.change[n] & 0x70) if n in pointed else 0
			self.groups[n] = []
			if not x.special:
				try:
					self.groups[n], looks = stack(x, self.pops)
					if looks:
						self.looks.add(n)
				except Mess:
					self.lost.append(n)
			self.drop(n)
		for n in used:
			if n in self.live_out:
				self.live_out[n] = FILE
		for n, x in functions.items():
			if x.special:
				for c in x.calls:
					if c in self.live_out:
						self.live_out[c] = FILE
		self.solve()

	def drop(self, n):
		self.drops[n] = {}
		for r, a, o in self.groups[n]:
			for p in a:
				self.drops[n][p] = r
			self.drops[n][o] = r

	def plain(self, c):
		return c in self.f and self.pops[c] is not None and self.pops[c] > 0

	# What must be in the file before the call, given what is wanted after it
	def before(self, c, after):
		"""-> (live before, reloaded, wanted from the file on the way out)"""
		if not self.plain(c):
			# (one of the title's that saves ebx, esi and edi, but whose stack is not followed, may end jumping through a pointer to
			# one that leaves them in its caller's hands)
			return ALL & ~sum(FLAGS.values()), None, FILE if c not in self.f else FILE & ~KEPT | whole(self.change[c] & 0x70)
		change = whole(self.change[c] & 0x77)
		fill = change & after
		out = fill | after & 0x18000
		x = self.calls_of[c]
		# A register that a function may write is not read after it unless it did, or saved it itself
		through = after & ~(change & SCRATCH & ~x)
		if c in self.outside:
			return through | self.live_in[c] | whole(self.read[c] & 0x77), fill, out
		return through | self.live_in[c], fill, out

	def walk(self, n, tell=None):
		x = self.f[n]
		drops = self.drops[n]
		labels = self.labels.setdefault(n, {})
		wrong = set()
		while True:
			moved = False
			cur = ALL
			base = cur
			line = -1
			for i in range(len(x.items) - 1, -1, -1):
				t = x.items[i]
				k = t.kind
				if k == 's':
					if t.order in drops:
						r = PARTS[drops[t.order]]
						if t.text[1] == 'O':	# a pop
							if cur & r:
								wrong.add(t.order)
							cur &= ~r
						if tell:
							tell(i, cur, None, None)
						continue
					if tell:
						tell(i, cur, None, None)
					if t.faint:
						if cur & t.kill:
							cur = cur & ~t.kill | t.read
					else:
						cur = cur & ~t.kill | t.read
				elif k == 'label':
					if labels.get(t.name) != cur:
						labels[t.name] = labels.get(t.name, 0) | cur
						moved = True
				elif k == 'goto':
					cur = (cur if t.cond else 0) | labels.get(t.name, 0)
				elif k == 'ret':
					if x.items[i - 1].kind == 'tail' and i:
						continue
					cur = (cur if t.cond else 0) | self.live_out[n]
				elif k == 'call':
					a = cur
					cur, fill, out = self.before(t.name, a)
					self.want(t.name, out)
					if tell:
						tell(i, a, cur, fill)
					if t.cond:
						cur |= a
				elif k == 'tail':
					ret = i + 1 < len(x.items) and x.items[i + 1].kind == 'ret'
					a = self.live_out[n] | (0 if ret else cur)
					b, fill, out = self.before(t.name, a)
					if not self.plain(t.name):
						b = ALL
					self.want(t.name, out | (a & FILE))
					if tell:
						tell(i, a, b, fill)
					cur = b | (cur if t.cond or not ret else 0)
				elif k == 'icall':
					a = cur
					if t.name.startswith('RECOMP_ITAIL'):
						cur = ALL
					else:
						self.after |= cur & SCRATCH
						if cur & SCRATCH & ~7:
							self.after_sites.add((n, i))
						cur = cur & ~(SCRATCH | 0x18000) | SCRATCH
					if tell:
						tell(i, a, cur, None)
			if not moved:
				break
		self.wrong = wrong
		return cur & FILE | (0x10000 if cur & 0x8000 else 0)

	def want(self, c, m):
		if c in self.live_out and self.live_out[c] | m != self.live_out[c]:
			self.live_out[c] |= m
			self.todo.add(c)

	def solve(self):
		self.after, self.after_sites = 0, set()
		self.labels = {}
		callers = {}
		self.calls_of = {}
		for n, x in self.f.items():
			for c in x.calls:
				callers.setdefault(c, set()).add(n)
			# (helpers that push and pop a register of their caller's)
			self.calls_of[n] = 0
			for i in x.items:
				if i.text.startswith('POP32('):
					m = POP.match(i.text)
					if m and m[1] in ('eax', 'ecx', 'edx') and any(j.text == f'PUSH32(esp, {m[1]})' for j in x.items):
						self.calls_of[n] |= PARTS[m[1]]
		self.todo = {n for n, x in self.f.items() if not x.special}
		undone = 0
		while self.todo:
			batch, self.todo = sorted(self.todo), set()
			for n in batch:
				if self.f[n].special:
					continue
				new = self.walk(n)
				if self.wrong:
					# Somebody does want the register: those stay as they were
					self.groups[n] = [g for g in self.groups[n] if g[2] not in self.wrong and not any(o in self.wrong and g[1] & a for r, a, o in self.groups[n])]
					self.drop(n)
					undone += 1
					self.todo.add(n)
				if new | self.live_in[n] != self.live_in[n]:
					self.live_in[n] |= new
					self.todo |= callers.get(n, set())
			# edx after an indirect call: the upper half of a result
			if self.after & 0x1C0 and not getattr(self, 'wide', False):
				self.wide = True
				for n in self.live_out:
					if self.live_out[n] & 7 == 7:
						self.want(n, 0x1C0)
		self.undone = undone

	# ---- the text of one function with what has been worked out

	def rewrite(self, text, n):
		x = Function(text)
		if x.special:
			return text
		x.changes = lambda c: self.change.get(c, 0x1FF)
		keep, self.f[n] = self.f[n], x
		told = {}
		self.labels[n] = {}
		todo, self.todo = getattr(self, 'todo', set()), set()
		self.walk(n, lambda i, after, before, fill: told.__setitem__(i, (after, before, fill)))
		if self.wrong:
			raise SystemExit(f'{n}: {self.wrong}')
		self.f[n], self.todo = keep, todo
		drops = self.drops[n]
		# Forwards: what the file does not have
		labels, d = {}, 0
		dirty = {}
		while True:
			moved, d = False, 0
			for i, t in enumerate(x.items):
				k = t.kind
				if k == 'label':
					if d is not None and labels.get(t.name, 0) | d != labels.get(t.name):
						labels[t.name] = labels.get(t.name, 0) | d
						moved = True
					d = labels.get(t.name)
					continue
				dirty[i] = 0x1FF if d is None else d
				if d is None:
					continue
				if k == 's':
					if t.text:
						d |= calls.writes(t.text)
				elif k == 'goto':
					if labels.get(t.name, 0) | d != labels.get(t.name):
						labels[t.name] = labels.get(t.name, 0) | d
						moved = True
					if not t.cond:
						d = None
				elif k == 'ret':
					if not t.cond:
						d = None
				elif k == 'call':
					e = d
					if self.plain(t.name):
						s, m = self.sets(t.name, told[i], d)
						c = self.change[t.name]
						d = d & ~s & ~c | 0x70 & ~c & ~8
					else:
						d = 0x70 & ~self.change[t.name] if t.name in self.f else 0
					if t.cond:
						d |= e
				elif k == 'icall':
					d = 0x70 if not t.name.startswith('RECOMP_ITAIL') else d
			if not moved:
				break
		lines = text.split('\n')
		edits = []
		for i, t in enumerate(x.items):
			new = None
			s = t.text
			if t.kind == 's':
				if t.order in drops:
					new = ('PUSHK' if s[1] == 'U' else 'POPK') + s[s.index('('):]
				elif s in ('g_ebp = ebp', 'g_seh_ebp = ebp') and not t.cond and i in told and not told[i][0] & PARTS[s[:-6]]:
					new = '(void)0'
				elif s.startswith('PUSH32(esp, 0x') and i + 1 < len(x.items) and x.items[i + 1].line == t.line:
					y = x.items[i + 1]
					# (native.c knows some of its callers by it, 0x8CEBC and 0x149B1F, and a call through a pointer may end there)
					if y.kind == 'call' and self.plain(y.name) and y.name not in self.outside and y.name not in self.looks and y.name not in self.lost:
						new = 'PUSHRA' + s[6:]
			elif t.kind == 'call' and self.plain(t.name):
				a, fill = self.sets(t.name, told[i], dirty[i])
				c = self.change[t.name]
				# Trap values: what is left out, and what the callee must not count on
				p = dirty[i] & ~a & 0x77 | 0x70 & ~c & ~back(self.live_in[t.name])
				p |= (c & 7 & ~fill) << 8
				same = 7 & ~c & ~(dirty[i] & ~a)
				new = f'RECOMP_CALL{"" if t.name in self.sure else "_N"}{"_V" if self.vector[t.name] else ""}({re.search("0x[0-9A-F]+u", s).group(0)}, {t.name}, 0x{fill:03X}, 0x{a:03X}, {self.pops[t.name]}, 0x{same:02X}, 0x{p:03X});'
			elif t.kind == 'call' and t.name in self.f and self.change[t.name] & 0x70 != 0x70:
				c = self.change[t.name] & 0x70
				new = f'RECOMP_ABI_CALL_K({re.search("0x[0-9A-F]+u", s).group(0)}, {t.name}, 0x{c:02X}, 0x{0x70 & ~c & ~back(self.live_in[t.name]):02X});'
			elif t.kind == 'icall' and re.match(r'RECOMP_ICALL_SAFE_AT(?:_CC)?\(', s):
				after = told[i][0]
				new = s[:s.index('(')] + f'_L({s[s.index("(") + 1:-1]}, 0x{dirty[i] & 0x18F:03X}, 0x{0x189 | back(after & SCRATCH):03X})'
			elif t.kind == 'ret':
				if x.items[i - 1].kind == 'tail':
					new = 'RETURN_DONE;'
				else:
					new = f'{{ RECOMP_SPILL_S(0x{dirty[i] & (back(self.live_out[n]) | 0x188):03X}); RECOMP_VSPILL(); RETURN_DONE; }}'
			elif t.kind == 'tail' and i + 1 < len(x.items) and x.items[i + 1].kind == 'ret':
				new = f'RECOMP_SPILL_S(0x{dirty[i] & (back(told[i][1]) | 0x188):03X}); RECOMP_VSPILL(); {s}'
			if new is not None:
				edits.append((t.line, t.start, t.end, new))
		for line, a, b, new in reversed(edits):
			lines[line] = lines[line][:a] + new + lines[line][b:]
		return '\n'.join(lines)

	def sets(self, c, told, d):
		"""-> (registers written back, registers reloaded)"""
		after, before, fill = told
		through = after & whole(self.change[c] & 0x77)
		need = self.live_in[c] | (whole(self.read[c] & 0x77) if c in self.outside else 0) | through & ~(SCRATCH & ~self.calls_of[c])
		return d & (back(need) | 0x188), self.change[c] & (back(fill) | 0x180)
