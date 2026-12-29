#!/usr/bin/env python3
# fixgen.py -- Changes made by hand to the translated code (run after each translation)
#
# 0x164710 fills in the one structure the whole game asks for its picture and its pace (0x2DDC74, through 0x164810: some 1,400
# places). The European disc writes 576 lines and 50 Hz there; the American one, 480 and 60, which is what the Vita's screen
# runs at. g_video_pal (main.c, NBA2_PAL=1) goes back to the disc's own.
# Usage: fixgen.py <generated folder>       (twice does nothing the second time)
import glob, re, sys

FIELDS = ((4, '0x44100000', '0x43F00000'), (0x24, '0x32', '60'), (0x28, '0x42480000', '0x42700000'))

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
