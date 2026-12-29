// rest.c -- rest.h on this PC: gcc -I../../vita/src rest.c && ./a.out
#include <stdio.h>
#include "rest.h"
static int bad;
#define IS(what, got, want) do { int g = (got); if (g != (want)) bad++; printf("%s  %s\n", g == (want) ? "ok  " : "FAIL", what); } while (0)
int main(void) {
	Rest r = {0};
	stick_rests(&r, 128, 60, 0, 1000);
	IS("drift, no d-pad: counts", stick_rests(&r, 128, 62, 0, 3000), 0);
	IS("drift and d-pad: ignored", stick_rests(&r, 128, 58, 1, 3100), 1);
	IS("still ignored with the d-pad let go", stick_rests(&r, 127, 61, 0, 3300), 1);
	IS("moved: counts at once", stick_rests(&r, 128, 10, 0, 3400), 0);
	IS("pushed all the way for long, and d-pad: counts", stick_rests(&r, 128, 2, 1, 9000), 0);
	stick_rests(&r, 200, 128, 0, 10000);
	IS("half pushed a moment ago, and d-pad: counts", stick_rests(&r, 200, 128, 1, 10200), 0);
	stick_rests(&r, 128, 128, 0, 11000);
	IS("centred and d-pad, then the stick: counts", (stick_rests(&r, 128, 128, 1, 12000), stick_rests(&r, 128, 80, 0, 12100)), 0);
	return bad;
}
