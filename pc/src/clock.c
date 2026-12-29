/* clock.c -- Does the game run at the right speed? NBA2_CLOCK=<seconds after the start, or a file to wait for>
 *
 * Four looks at the title's memory, three seconds apart. A word counts time if it grew the same per real second between each two.
 * The rates that turn up most go to the log: seconds (1.0), milliseconds (1000) and frames have to come out against the wall clock.
 * Then the same for each picture shown, which a busy PC does not disturb: a game that counts seconds adds 1/60 a picture, or 1/50.
 * Last, the words that hold the length of a picture in all four looks ([STEP]): run it at two rates (RECOMP_FLIP_HZ=20 and 40).
 * If they follow the rate, the game measures its step; if they stay at 1/60, it is fixed and the game slows down with the pictures.
 */

#include <math.h>
#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

// The title's data and heap, and then the contiguous memory: this title keeps its objects in two blocks of 24 MB there
#define FROM 0x264000u
#define LOW ((0x4000000u - FROM) / 4)
#define HIGH 0x80000000u
#define WORDS (LOW + 0x4000000u / 4)
#define PLACE(i) ((i) < LOW ? FROM + 4 * (i) : HIGH + 4 * ((i) - LOW))
#define RATES 4096
#define GAP 3

extern ptrdiff_t g_xbox_mem_offset;
extern uint32_t nv2a_gpu_frame_count(void);

static double now(void) {
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec + t.tv_nsec * 1e-9;
}

static void report(uint32_t *looks[4], const double at[4], int whole, const char *each) {
	const double least = whole ? 0.5 : *each == 'p' ? 0.002 : 0.5;
	static struct { double rate; int times; uint32_t first; } rates[RATES];
	int count = 0;
	for (uint32_t i = 0; i < WORDS; i++) {
		double v[4], r[3];
		for (int k = 0; k < 4; k++) {
			float f;
			memcpy(&f, &looks[k][i], 4);
			v[k] = whole ? (double)(int32_t)looks[k][i] : f;
		}
		for (int k = 0; k < 3; k++)
			r[k] = (v[k + 1] - v[k]) / (at[k + 1] - at[k]);
		const double mean = (r[0] + r[1] + r[2]) / 3;
		if (!isfinite(mean) || fabs(mean) < least || fabs(mean) > 100000 || fabs(r[0] - mean) > 0.02 * fabs(mean)
			|| fabs(r[1] - mean) > 0.02 * fabs(mean) || fabs(r[2] - mean) > 0.02 * fabs(mean))
			continue;
		int k = 0;
		while (k < count && fabs(rates[k].rate - mean) > 0.01 * fabs(mean))
			k++;
		if (k == RATES)
			continue;
		if (k == count) {
			rates[count].rate = mean;
			rates[count].first = PLACE(i);
			rates[count++].times = 0;
		}
		rates[k].times++;
	}
	for (int n = 0; n < 12; n++) {
		int best = -1;
		for (int k = 0; k < count; k++)
			if (rates[k].times && (best < 0 || rates[k].times > rates[best].times))
				best = k;
		if (best < 0)
			break;
		fprintf(stderr, "[CLOCK] %s %.5f a %s, %d words, the first %08X\n", whole ? "int" : "float", rates[best].rate, each, rates[best].times, rates[best].first);
		rates[best].times = 0;
	}
}

static void steps(uint32_t *looks[4], double picture) {
	static const double units[] = { 1, 1000 };
	const double lengths[] = { picture, 1 / 60., 1 / 50., 1 / 30. };
	static const char *const names[] = { "as measured", "1/60", "1/50", "1/30" };
	for (int u = 0; u < 2; u++)
		for (int n = 0; n < 4; n++) {
			const double want = lengths[n] * units[u], slack = n ? 0.0005 : 0.12;
			int words = 0, moving = 0;
			uint32_t first[6];
			for (uint32_t i = 0; i < WORDS; i++) {
				int k = 0;
				for (; k < 4; k++) {
					float f;
					memcpy(&f, &looks[k][i], 4);
					if (!(fabs(f - want) <= slack * want))
						break;
				}
				if (k < 4)
					continue;
				const int moves = looks[0][i] != looks[1][i] || looks[1][i] != looks[2][i] || looks[2][i] != looks[3][i];
				if (!n && !moves)
					continue;	// (a constant that happens to be near)
				if (words < 6)
					first[words] = PLACE(i);
				words++;
				moving += moves;
			}
			fprintf(stderr, "[STEP] %s x%.0f = %.5f: %d words, %d of them moving:", names[n], units[u], want, words, moving);
			for (int k = 0; k < words && k < 6; k++)
				fprintf(stderr, " %08X", first[k]);
			fprintf(stderr, "\n");
		}
}

static void *watch(void *arg) {
	uint32_t *looks[4];
	double at[4], shown[4];
	(void)arg;
	const char *when = getenv("NBA2_CLOCK");
	if (*when == '/')
		while (access(when, F_OK) != 0)
			usleep(200000);
	else
		sleep(atoi(when));
	for (int i = 0; i < 4; i++) {
		looks[i] = malloc(WORDS * 4);
		if (i)
			usleep(GAP * 1000000);
		at[i] = now();
		shown[i] = nv2a_gpu_frame_count();
		memcpy(looks[i], (const void *)(g_xbox_mem_offset + (uintptr_t)FROM), LOW * 4);
		memcpy(looks[i] + LOW, (const void *)(g_xbox_mem_offset + (uintptr_t)HIGH), (WORDS - LOW) * 4);
	}
	fprintf(stderr, "[CLOCK] %.2f pictures a second\n", (shown[3] - shown[0]) / (at[3] - at[0]));
	for (int whole = 0; whole < 2; whole++) {
		report(looks, at, whole, "second");
		report(looks, shown, whole, "picture");
	}
	steps(looks, (at[3] - at[0]) / (shown[3] - shown[0]));
	fprintf(stderr, "[CLOCK] done\n");
	return NULL;
}

void clock_start(void) {
	pthread_t t;
	if (getenv("NBA2_CLOCK"))
		pthread_create(&t, NULL, watch, NULL);
}
