#!/usr/bin/env python3
# fixgen.py -- Changes made by hand to the translated code (run after each translation)
#
# 0x164710 fills in the one structure the whole game asks for its picture and its pace (0x2DDC74, through 0x164810: some 1,400
# places). The European disc writes 576 lines and 50 Hz there; the American one, 480 and 60, which is what the Vita's screen
# runs at. g_video_pal (main.c, NBA2_PAL=1) goes back to the disc's own.
# The same structure says "this is PAL" at +0x2C. That also picks texts and files of the European disc, so it stays; only the first
# loading screen, which places its picture and its bar by it (for 576 lines), is told what the picture really is.
# Usage: fixgen.py <generated folder>       (twice does nothing the second time)
import glob, re, sys

FIELDS = ((4, '0x44100000', '0x43F00000'), (0x24, '0x32', '60'), (0x28, '0x42480000', '0x42700000'))

LOADING = ('001580C0', '00158330', '0015833E')
FLAG = 'SET_LO8(ecx, MEM8(eax + 0x2C));'


def body_of(text, name):
	at = text.find('\nvoid sub_%s(void)\n{' % name)
	return (at, text.index('\n}\n', at)) if at >= 0 else None


def loading(folder):
	left = set(LOADING)
	for f in sorted(glob.glob(folder + '/recomp_0*.c')):
		text = old = open(f).read()
		for name in LOADING:
			at = body_of(text, name)
			if not at:
				continue
			left.discard(name)
			body = text[at[0]:at[1]]
			if 'g_video_pal' in body:
				continue
			if not body.count(FLAG):
				sys.exit('fixgen: 0x%s is not as expected' % name)
			body = body.replace(FLAG, 'SET_LO8(ecx, g_video_pal);').replace('\nvoid ', '\nextern int g_video_pal;\nvoid ', 1)
			text = text[:at[0]] + body + text[at[1]:]
		if text != old:
			open(f, 'w').write(text)
	if left:
		sys.exit('fixgen: not found: ' + ' '.join(sorted(left)))


loading(sys.argv[1])
for f in sorted(glob.glob(sys.argv[1] + '/recomp_0*.c')):
	text = open(f).read()
	at = text.find('\nvoid sub_00164710(void)\n{')
	if at < 0:
		continue
	end = text.index('\n}\n', at)
	body = text[at:end]
	if 'g_video_pal' in body:
		sys.exit(0)
	for field, pal, ntsc in FIELDS:
		values = '|'.join((pal, str(int(pal, 16))))
		line = re.compile(r'MEM32\(esi \+ (?:%d|0x%X)\) = (?:%s)u?;' % (field, field, values), re.I)
		if len(line.findall(body)) != 1:
			sys.exit('fixgen: 0x164710 is not as expected (field 0x%X)' % field)
		body = line.sub('MEM32(esi + 0x%X) = g_video_pal ? %su : %su;' % (field, pal, ntsc), body)
	body = body.replace('\nvoid sub_00164710(void)\n{', '\nextern int g_video_pal;\nvoid sub_00164710(void)\n{', 1)
	open(f, 'w').write(text[:at] + body + text[end:])
	sys.exit(0)
sys.exit('fixgen: 0x164710 not found')
