/* ab.h -- Several changes measured in one run, in the same scene, with the game never closed
 *
 * The game itself turns the switches on and off every AB_FRAMES pictures, all of them at once, each to its own pattern of sixteen turns (Walsh's):
 * every two patterns agree as often as not, so what one switch does cancels out in the others, and every picture counts for them all. A scene
 * that slowly changes cancels out too. Nothing goes over the network meanwhile. scripts/ab.py reads the log and says what each one gains, and how sure.
 *
 * AB=<name>:<A>,<B>;<name>:<A>,<B>...	in the settings. Two are always there to know whether the measure is worth anything:
 *   nothing:0,0	both the same: what comes out is the noise
 *   burn:0,500		B burns 500 us of the game's thread: that much has to come out
 *
 * The port, in one .c file: #define AB_HERE before this, then
 *   ab_clocks(out)	its own: microseconds run by the threads that matter so far (AB_CLOCKS of them, the last one the whole process)
 *   ab_picture()	once a picture, by the game's thread
 *   ab_scene(name)	play begins; ab_scene(NULL): it ends, or loads
 * Anywhere: static const int *on; if (!on) on = ab_switch("SHREK_TOUCH", 1); ... if (*on)
 * Only for what can change between two pictures: not what is decided once at the start, nor what leaves things made one way or the other. */
#ifndef AB_H
#define AB_H
#include <stdint.h>
const int *ab_switch(const char *name, int otherwise);	// what the settings say, or otherwise that
void ab_picture(void);
void ab_scene(const char *name);
#endif
#ifdef AB_HERE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define AB_CLOCKS 4	// the game's thread, two more of the port's, all of them
#define AB_MOST 48
#define AB_AT_ONCE 11	// patterns that a slow change of the scene does not reach: with two bits or more
static void ab_clocks(uint64_t out[AB_CLOCKS]);
static uint32_t ab_now(void);	// microseconds
static struct { char name[28]; int value; } ab_all[AB_MOST];
static int ab_n;
static struct { const int *at; int a, b; char name[28]; } ab_try[AB_MOST];
static int ab_tries = -1, ab_frames = 8, ab_skip = 3;
static const char *ab_where;

const int *ab_switch(const char *name, int otherwise) {
	for (int i = 0; i < ab_n; i++)
		if (!strcmp(ab_all[i].name, name))
			return &ab_all[i].value;
	if (ab_n == AB_MOST) {
		fprintf(stderr, "[AB] no room for %s\n", name);
		static int none[1];
		none[0] = otherwise;
		return none;
	}
	const char *e = getenv(name);
	snprintf(ab_all[ab_n].name, sizeof ab_all[0].name, "%s", name);
	ab_all[ab_n].value = e && *e ? atoi(e) : otherwise;
	return &ab_all[ab_n++].value;
}
static void ab_set(int t, int b) { *(volatile int *)(uintptr_t)ab_try[t].at = b ? ab_try[t].b : ab_try[t].a; }
static void ab_one(const char *name, int a, int b) {
	if (ab_tries == AB_AT_ONCE) {
		fprintf(stderr, "[AB] no room for %s: another run\n", name);
		return;
	}
	snprintf(ab_try[ab_tries].name, sizeof ab_try[0].name, "%s", name);
	ab_try[ab_tries].at = ab_switch(name, a);
	ab_try[ab_tries].a = a, ab_try[ab_tries].b = b;
	ab_tries++;
}
static const int *ab_burn;
static void ab_start(void) {
	const char *e = getenv("AB"), *f = getenv("AB_FRAMES");
	ab_tries = 0;
	if (!e || !*e)
		return;
	if (f && atoi(f) >= 4)
		ab_frames = atoi(f);
	ab_one("nothing", 0, 0);
	ab_one("burn", 0, 500);
	ab_burn = ab_switch("burn", 0);
	while (*e) {
		char name[28];
		int a, b, used = 0;
		if (sscanf(e, " %27[A-Za-z0-9_]:%d,%d%n", name, &a, &b, &used) == 3)
			ab_one(name, a, b);
		else
			fprintf(stderr, "[AB] not understood: %s\n", e);
		e += used;
		e += strcspn(e, ";");
		e += *e == ';';
	}
	fprintf(stderr, "[AB] %d switches, %d pictures each time\n", ab_tries, ab_frames);
}
static const uint8_t ab_code[AB_AT_ONCE] = { 3, 5, 9, 7, 11, 13, 15, 6, 10, 14, 12 };	// the ones that change most often first
static int ab_turn, ab_in, ab_bad, ab_flip;	// which of the sixteen, pictures in it
static uint32_t ab_last, ab_from, ab_long;
static uint64_t ab_was[AB_CLOCKS];
static double ab_got[16][AB_CLOCKS + 1];
static int ab_side(int t, int turn) { return (__builtin_popcount(ab_code[t] & turn) + ab_flip) & 1; }
void ab_scene(const char *name) {
	if (ab_tries < 0)
		ab_start();
	if (ab_where && !name)
		for (int i = 0; i < ab_tries; i++)
			ab_set(i, 0);
	ab_where = name;
	ab_turn = ab_in = ab_bad = 0;
}
static void ab_tell(void) {
	const double by = 8000.0 * ab_frames;	// eight turns each side; ms a picture
	for (int t = 0; t < ab_tries; t++) {
		fprintf(stderr, "[AB] %s %s %d %d%s", ab_where, ab_try[t].name, ab_try[t].a, ab_try[t].b, ab_bad ? " spoilt" : "");
		for (int i = 0; i <= AB_CLOCKS; i++) {
			double sum[2] = { 0, 0 };
			for (int k = 0; k < 16; k++)
				sum[ab_side(t, k)] += ab_got[k][i];
			fprintf(stderr, " %.3f %.3f", sum[0] / by, sum[1] / by);
		}
		fprintf(stderr, "\n");
	}
}
void ab_picture(void) {
	if (ab_tries <= 0 || !ab_where)
		return;
	if (*ab_burn) {
		const uint32_t from = ab_now();
		while (ab_now() - from < (uint32_t)*ab_burn)
			;
	}
	uint32_t now = ab_now();
	if (ab_in > ab_skip && now - ab_last > ab_long)
		ab_long = now - ab_last;
	ab_last = now;
	if (ab_in == ab_skip + ab_frames) {
		uint64_t is[AB_CLOCKS];
		ab_clocks(is);
		ab_got[ab_turn][0] = (double)(now - ab_from);
		for (int i = 0; i < AB_CLOCKS; i++)
			ab_got[ab_turn][i + 1] = (double)(is[i] - ab_was[i]);
		ab_bad |= ab_long > 90000;	// (something was read from the card, or a picture was kept)
		ab_in = 0;
		if (++ab_turn == 16) {
			ab_tell();
			ab_turn = ab_bad = 0;
			ab_flip ^= 1;
		}
	}
	if (ab_in == 0)
		for (int i = 0; i < ab_tries; i++)
			ab_set(i, ab_side(i, ab_turn));
	if (ab_in++ == ab_skip) {
		ab_clocks(ab_was);
		ab_from = ab_last = ab_now(), ab_long = 0;
	}
}
#endif
