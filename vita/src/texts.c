/* texts.c -- The texts that name the Xbox or its buttons, changed as the title reads them
 *
 * Its files stay as they are. Every new text is as long as the old one: the game keeps where each one starts.
 */

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "recomp_types.h"

static int left;	// reads that may still be of a file of texts

void nba2_texts_opened(const char *path) {
	if (strstr(path, "xloc_"))
		left = 64;	// (100 KB, in pieces of 8)
}

void nba2_read(void *data, uint32_t size) {
	static const struct { const char *old, *new; } texts[] = {	// (in Latin 1)
		{ "Gamebreaker\\nWhite Button", "Gamebreaker\\nRear Touch L" },
		{ "Click and hold the left thumbstick", "Touch and hold the front left side" },
		{ "Click", "Touch" }, { "click", "touch" },	// (a stick, before its picture: only the word by itself)
		{ "turn off your Xbox console", "turn off your Vita console" },
		{ "Your Xbox doesn", "Your Vita doesn" },
		{ "Press A to continue", "Press X to continue" },
		{ "Maintiens le joystick analogique gauche enfonc\xE9", "Maintiens le doigt \xE0 gauche du tactile frontal " },
	};
	// NBA2_COURT=<six letters of xf/*.viv>: that court where the match in Uptown goes, to try them all
	static const char *court = "";
	if (court && !*court)
		court = getenv("NBA2_COURT");
	if (court && strlen(court) == 6 && size >= 400 && size <= 4096)
		for (uint8_t *p = data, *end = p + size - 6; p <= end; p++)
			if (!memcmp(p, "forest", 6)) {
				memcpy(p, court, 6);
				fprintf(stderr, "[COURT] %s\n", court);
			}
	if (left <= 0)
		return;
	left--;
	for (unsigned t = 0; t < sizeof texts / sizeof *texts; t++) {
		const uint32_t n = strlen(texts[t].old);
		uint8_t *p = data, *end = p + size;
		if (n != strlen(texts[t].new))
			continue;
		for (; end - p >= 2 * n + 2; p++) {
			uint32_t i = 0;
			while (i < n && p[2 * i] == (uint8_t)texts[t].old[i] && !p[2 * i + 1])
				i++;
			if (i < n || (n == 5 && (p[2 * n] || p[2 * n + 1])))
				continue;
			fprintf(stderr, "[TEXT] %s\n", texts[t].new);
			for (i = 0; i < n; i++)
				p[2 * i] = (uint8_t)texts[t].new[i];
		}
	}
}

// Localised text (this = the tables, out = a wide string, id: section << 8 | number). NBA2_SAY=1 tells every text that comes to the
// screen, once until it has been away for two seconds: whoever plays from outside reads there which screen it is
extern void sub_000A06B0_game(void);
void sub_000A06B0(void) {
	static int on = -1;
	static uint32_t *seen;
	const uint32_t out = MEM32(g_esp + 4), id = MEM16(g_esp + 8);
	sub_000A06B0_game();
	if (on < 0) {
		on = getenv("NBA2_SAY") && *getenv("NBA2_SAY") == '1';
		seen = on ? calloc(65536, 4) : NULL;
	}
	// Tests: NBA2_TARGET=<points> shortens the matches to 21 (the match object's points to win), to go through the long modes
	static uint32_t target = ~0u;
	if (target == ~0u)
		target = getenv("NBA2_TARGET") ? (uint32_t)atoi(getenv("NBA2_TARGET")) : 0;
	// and NBA2_LEAD=<points> gives them to the first team at the start (the score: table 1 of the match's counts, sub_0006C2A0)
	static uint32_t lead, given, second;
	if (target && MEM32(0x2C8DD4) == 21) {
		MEM32(0x2C8DD4) = target;
		const int l = getenv("NBA2_LEAD") ? atoi(getenv("NBA2_LEAD")) : 0;		// (under 0: to the second team, the player's in Be A Legend)
		second = l < 0;
		lead = (uint32_t)abs(l);
		given = 0;
	}
	if (lead && !given && MEM32(0x2C8DD4) == target && MEM32(0x2C4104)) {
		const uint32_t counts = MEM32(MEM32(0x2C4104) + 0xC8), tables = counts ? MEM32(counts + 8) : 0, points = tables ? MEM32(tables + 15 * 4 + 8) : 0;
		if (points && !MEM32(points) && !MEM32(points + 4) && id >> 8 == 0x59) {	// (0x59: the texts of a match under way)
			MEM32(points + 4 * second) = lead;
			given = 1;
			fprintf(stderr, "[TEST] a lead of %u\n", lead);
		}
	}
	if (!on || !seen || !out)
		return;
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	const uint32_t now = (uint32_t)(t.tv_sec * 1000 + t.tv_nsec / 1000000) + 5000, before = seen[id], n = MEM32(out + 0x14);
	seen[id] = now;
	if (now - before < 2000 || n > 400)
		return;
	const uint32_t at = MEM32(out + 0x18) >= 8 ? MEM32(out + 4) : out + 4;
	char line[401];
	uint32_t i;
	for (i = 0; i < n; i++) {
		const uint32_t c = MEM16(at + 2 * i);
		line[i] = c < 32 ? ' ' : c < 256 ? c : '?';
	}
	line[i] = 0;
	fprintf(stderr, "[SAY] %02X.%02X %s\n", id >> 8, id & 0xFF, line);
}

// The control layout's icons, one call each: 9 and 10 are the sticks, there both to move and to press. The Vita's sticks do not
// press, the front touch stands for it: those two lines, the ones after the triggers' (11, 12), get the sheet's "pressed" pictures.
extern void sub_000C8860_game(void);
void sub_000C8860(void) {
	static uint32_t last;
	const uint32_t icon = MEM32(g_esp + 4);
	const int l = icon == 9 && last == 12, r = icon == 10 && last == 0x109;
	last = l ? 0x109 : icon;
	if (l || r)
		MEM32(g_esp + 4) = 17 + r;
	sub_000C8860_game();
}
