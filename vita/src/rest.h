/* rest.h -- A left stick that rests off its centre (drift) against the d-pad
 *
 * In the menus both move the same row, and while the stick asks for "up" the game does not hear the d-pad at all: the fault that
 * players told of FIFA Street. A stick that has not moved for half a second and is not pushed all the way stops counting when the
 * d-pad is used, until somebody moves it. Somebody who plays with it moves it or has it at the end of its way, so a match is as it was
 */
#pragma once
#include <stdint.h>
#include <stdlib.h>

#define REST_STILL 500	// ms
#define REST_MOVED 16	// of 128
#define REST_PUSHED 100

typedef struct { int x, y, resting; uint32_t since; } Rest;

// Whether the stick, 0-255 on each axis, is to be taken as centred
static int stick_rests(Rest *r, int x, int y, int d_pad, uint32_t now) {
	if (abs(x - r->x) >= REST_MOVED || abs(y - r->y) >= REST_MOVED) {
		r->x = x;
		r->y = y;
		r->since = now;
		r->resting = 0;
	}
	const int dx = r->x - 128, dy = r->y - 128;
	if (d_pad && now - r->since >= REST_STILL && dx * dx + dy * dy < REST_PUSHED * REST_PUSHED)
		r->resting = 1;
	return r->resting;
}
