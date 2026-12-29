/* auto.h -- The game plays by itself, to measure it or to look at it (auto.c) */
#pragma once
#include <stdint.h>

// Bits of what is pressed: the first four are the left stick
enum { AUTO_LUP = 1, AUTO_LDOWN = 2, AUTO_LLEFT = 4, AUTO_LRIGHT = 8, AUTO_A = 16, AUTO_B = 32, AUTO_X = 64, AUTO_Y = 128, AUTO_RT = 256, AUTO_LT = 512,
	AUTO_START = 1024, AUTO_DOWN = 2048 };

int auto_on(void);
uint32_t auto_pressed(uint32_t ms);	// what is pressed at that moment; it also moves the plan on
void nba2_opened(const char *path);	// every file the title opens
