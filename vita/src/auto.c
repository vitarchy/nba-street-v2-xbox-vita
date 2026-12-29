/* auto.c -- The game plays by itself: NBA2_AUTO=<seconds> goes from the start to a match, plays so long and ends the program
 *
 * It knows where it is by the files the title opens (as tools/play.sh does from outside), so a slow load does not lose it, and nothing goes
 * over the network. The same file is in the console's build and in the desktop one that runs the console's code (tools/train.sh), where it
 * can be tried first: there it writes to the live pad's file. The match is "[AUTO] match" in the log, and the scene of ab.h
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "auto.h"

static volatile int menu, setup, chosen, match;	// the backgrounds of the main menu, of User Setup and of the screen after it, the match's own data
static int seconds = -1;

int auto_on(void) {
	if (seconds < 0)
		seconds = getenv("NBA2_AUTO") ? atoi(getenv("NBA2_AUTO")) : 0;
	return seconds > 0;
}

void nba2_opened(const char *path) {
	extern void nba2_texts_opened(const char *path);
	nba2_texts_opened(path);	// (texts.c)
	if (strstr(path, "xlp0005.nfx"))
		menu = 1;
	else if (strstr(path, "xlp0004.nfx"))
		setup = 1;
	else if (strstr(path, "xlp0003.nfx"))
		chosen = 1;
	else if (strstr(path, "OFFIND.xsh"))
		match = 1;
}

__attribute__((weak)) void ab_scene(const char *name) { (void)name; }

uint32_t auto_pressed(uint32_t ms) {
	// A match with everything in it, always the same and against the clock: what is compared has to be played alike
	static const struct { uint16_t ms, what; } play[] = {
		{ 900, AUTO_LUP | AUTO_RT }, { 150, AUTO_A }, { 300, 0 }, { 900, AUTO_LRIGHT }, { 150, AUTO_X }, { 300, 0 }, { 700, AUTO_B }, { 900, AUTO_LLEFT },
		{ 400, AUTO_RT | AUTO_Y }, { 300, 0 }, { 600, AUTO_LDOWN }, { 300, AUTO_LT | AUTO_X }, { 200, 0 }, { 700, AUTO_RT | AUTO_B }, { 400, 0 },
	};
	static uint32_t began, step_at, downs, presses;
	static int stage;	// 0 before the menu, 1 to User Setup, 2 to the match, 3 its beginning, 4 playing, 5 done
	const int was = stage;
	if (!auto_on() || stage == 5)
		return 0;
	if (stage < 3 && match)
		stage = 3;
	else if (stage == 0 && menu)
		stage = 1;
	else if (stage == 1 && setup)
		stage = 2;
	else if (stage == 3 && ms - began > 12000)
		stage = 4;
	else if (stage == 4 && ms - began > (uint32_t)seconds * 1000)
		stage = 5;
	if (stage != was) {
		static const char *const names[] = { "", "menu", "user setup", "loading the match", "match", "end" };
		fprintf(stderr, "[AUTO] %u s: %s\n", (unsigned)(ms / 1000), names[stage]);
		began = step_at = ms;
		presses = downs = 0;
		if (stage >= 4)
			ab_scene(stage == 4 ? "match" : NULL);
		if (stage == 5) {
			fflush(stderr);
			_Exit(0);
		}
	}
	if (stage == 4) {
		uint32_t whole = 0, at;
		for (unsigned i = 0; i < sizeof play / sizeof *play; i++)
			whole += play[i].ms;
		at = (ms - began) % whole;
		for (unsigned i = 0; i < sizeof play / sizeof *play; i++) {
			if (at < play[i].ms)
				return play[i].what;
			at -= play[i].ms;
		}
	}
	// In the menus: a press of 120 ms every so often. In User Setup the first one is DOWN, and so is one in 14, if the
	// first came too early; not after it, where DOWN goes to a court still locked and there it stays
	const uint32_t every = stage == 0 ? 700 : 1000, since = ms - step_at;
	if (since > every) {
		step_at = ms;
		presses += stage != 2 || ms - began >= 2000;
		return 0;
	}
	if (since < every - 120)
		return 0;
	if (stage == 2 && ms - began < 1500)
		return 0;	// (the screen is still coming in: a DOWN is not heard yet)
	return stage == 0 ? AUTO_START : stage == 2 && !chosen && presses % 14 == 0 ? AUTO_DOWN : AUTO_A;
}

#ifndef __vita__
#include <pthread.h>
#include <time.h>
// The desktop's pad is a file with a press in each line
static void *press(void *arg) {
	static const char *const names[] = { "lup", "ldown", "lleft", "lright", "a", "b", "x", "y", "rt", "lt", "start", "down" };
	const char *file = getenv("RECOMP_PAD_LIVE");
	uint32_t held = 0, from = 0;
	(void)arg;
	for (;;) {
		struct timespec t, nap = { 0, 10000000 };
		clock_gettime(CLOCK_MONOTONIC, &t);
		const uint32_t ms = (uint32_t)(t.tv_sec * 1000 + t.tv_nsec / 1000000);
		const uint32_t what = auto_pressed(ms);
		if (what != held) {	// (written when it is let go, with how long it was)
			FILE *f = held ? fopen(file, "a") : NULL;
			if (f) {
				const char *plus = "";
				for (int i = 0; i < 12; i++)
					if (held >> i & 1) {
						fprintf(f, "%s%s", plus, names[i]);
						plus = "+";
					}
				fprintf(f, ":%u\n", (unsigned)(ms - from));
				fclose(f);
			}
			held = what;
			from = ms;
		}
		nanosleep(&nap, NULL);
	}
	return NULL;
}
__attribute__((constructor)) static void auto_start(void) {
	pthread_t t;
	if (auto_on() && getenv("RECOMP_PAD_LIVE"))
		pthread_create(&t, NULL, press, NULL);
}
#endif
