/* input.c -- XInput replaced by the console's own buttons
 *
 * Same idea as dah2_input.c of DestroyAllHumans2-Vita (MIT): the game's USB driver never runs.
 */

#include <psp2/ctrl.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/threadmgr.h>
#include <psp2/touch.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "recomp_types.h"
#include "auto.h"

// ---- Several changes measured in one run: AB=<switch>:<A>,<B>;... (ab.h, docs/19) ----
#define AB_HERE
#include "ab.h"
extern int vita_thread_list(SceUID *ids, const char **names, int *roles, int *masks, int max);
extern uint64_t host_game_thread_cpu_us(void);
static uint32_t ab_now(void) { return sceKernelGetProcessTimeLow(); }
static void ab_clocks(uint64_t out[AB_CLOCKS]) {
	SceUID ids[96];
	const char *names[96];
	int roles[96], masks[96];
	const int n = vita_thread_list(ids, names, roles, masks, 96);
	memset(out, 0, sizeof(uint64_t) * AB_CLOCKS);
	out[0] = host_game_thread_cpu_us();
	for (int i = 0; i < n; i++) {
		SceKernelThreadInfo o = { .size = sizeof(o) };
		if (sceKernelGetThreadInfo(ids[i], &o) < 0)
			continue;
		out[3] += o.runClocks;
		if (names[i] && !strcmp(names[i], "glq"))
			out[2] += o.runClocks;
		else if (names[i] && !strncmp(names[i], "pthread", 7) && sceKernelGetThreadCpuAffinityMask(ids[i]) == SCE_KERNEL_CPU_MASK_USER_1)
			out[1] += o.runClocks;	// (the executor)
	}
}

#define ARG(n) MEM32(g_esp + 4 + 4 * (n))
#define RET(args, value) do { g_eax = (uint32_t)(value); g_esp += 4 + 4 * (args); } while (0)

#define TYPE_GAMEPAD 0x00224B8C
#define PAD_HANDLE 0xDA200001u
#define NOT_CONNECTED 1167

enum { XB_A, XB_B, XB_X, XB_Y, XB_BLACK, XB_WHITE, XB_LT, XB_RT };

// XINPUT_GAMEPAD
typedef struct {
	uint16_t buttons;
	uint8_t analog[8];
	int16_t lx, ly, rx, ry;
} Gamepad;

static int16_t stick(uint8_t v, int invert) {
	int d = v - 128;
	if (d > -16 && d < 16)
		return 0;
	d *= invert ? -256 : 256;
	return d > 32767 ? 32767 : d;
}

#include "rest.h"

// Rear touch, left and right halves: White and Black. Front touch, left and right halves: the sticks pressed, which the console
// does not have (the left one is a turbo; the right one asks for a pick, or a double team in defence). Each look takes 45 us, so the game's thread does not wait for it
static volatile uint8_t touched[2], pressed[2];
static int touch_thread(SceSize size, void *arguments) {
	(void)size;
	(void)arguments;
	for (;;) {
		SceTouchData t = { 0 };
		uint8_t on[2] = { 0 };
		sceTouchPeek(SCE_TOUCH_PORT_BACK, &t, 1);
		for (int i = 0; i < t.reportNum; i++)
			on[t.report[i].x >= 960] = 255;
		touched[0] = on[0];
		touched[1] = on[1];
		SceTouchData front = { 0 };
		on[0] = on[1] = 0;
		sceTouchPeek(SCE_TOUCH_PORT_FRONT, &front, 1);
		for (int i = 0; i < front.reportNum; i++)
			on[front.report[i].x >= 960] = 1;
		pressed[0] = on[0];
		pressed[1] = on[1];
		sceKernelDelayThread(8000);
	}
	return 0;
}

static void read_pad(Gamepad *p) {
	static const struct { uint32_t vita; uint16_t xbox; } digital[] = {
		{ SCE_CTRL_UP, 0x01 }, { SCE_CTRL_DOWN, 0x02 }, { SCE_CTRL_LEFT, 0x04 }, { SCE_CTRL_RIGHT, 0x08 },
		{ SCE_CTRL_START, 0x10 }, { SCE_CTRL_SELECT, 0x20 },
	};
	static const struct { uint32_t vita; int xbox; } analog[] = {
		{ SCE_CTRL_CROSS, XB_A }, { SCE_CTRL_CIRCLE, XB_B }, { SCE_CTRL_SQUARE, XB_X }, { SCE_CTRL_TRIANGLE, XB_Y },
		{ SCE_CTRL_LTRIGGER, XB_LT }, { SCE_CTRL_RTRIGGER, XB_RT },
	};
	static int ready;
	static SceCtrlData c = { .lx = 128, .ly = 128, .rx = 128, .ry = 128 };
	if (!ready) {
		sceCtrlSetSamplingMode(SCE_CTRL_MODE_ANALOG_WIDE);
		sceTouchSetSamplingState(SCE_TOUCH_PORT_BACK, SCE_TOUCH_SAMPLING_STATE_START);
		sceTouchSetSamplingState(SCE_TOUCH_PORT_FRONT, SCE_TOUCH_SAMPLING_STATE_START);
		SceUID thread = sceKernelCreateThread("touch", touch_thread, 100, 0x1000, 0, SCE_KERNEL_CPU_MASK_USER_0, NULL);
		if (thread >= 0)
			sceKernelStartThread(thread, 0, NULL);
		ready = 1;
	}
	memset(p, 0, sizeof(*p));
	// (a look that fails leaves the last one: all zeros would be both sticks pushed to a corner)
	SceCtrlData look;
	int got = sceCtrlPeekBufferPositive(0, &look, 1);
	if (got > 0)
		c = look;
	{	// NBA2_PADLOG=1: every change of the buttons as the console gives them
		static int on = -1;
		static uint32_t last;
		if (on < 0)
			on = getenv("NBA2_PADLOG") != NULL;
		if (on && c.buttons != last) {
			last = c.buttons;
			fprintf(stderr, "[PAD] %08X, %d read, sticks %d,%d %d,%d\n", c.buttons, got, c.lx, c.ly, c.rx, c.ry);
		}
	}
	for (int i = 0; i < sizeof(digital) / sizeof(*digital); i++)
		if (c.buttons & digital[i].vita)
			p->buttons |= digital[i].xbox;
	for (int i = 0; i < sizeof(analog) / sizeof(*analog); i++)
		if (c.buttons & analog[i].vita)
			p->analog[analog[i].xbox] = 255;
	p->buttons |= (pressed[0] ? 0x40 : 0) | (pressed[1] ? 0x80 : 0);
	p->lx = stick(c.lx, 0);
	p->ly = stick(c.ly, 1);
	p->rx = stick(c.rx, 0);
	p->ry = stick(c.ry, 1);
	{	// NBA2_REST=0: a stick that rests off its centre always counts, as the game has it
		static Rest rest;
		static int on = -1;
		if (on < 0)
			on = !(getenv("NBA2_REST") && *getenv("NBA2_REST") == '0');
		if (on && stick_rests(&rest, c.lx, c.ly, (c.buttons & (SCE_CTRL_UP | SCE_CTRL_DOWN | SCE_CTRL_LEFT | SCE_CTRL_RIGHT)) != 0, (uint32_t)(sceKernelGetProcessTimeWide() / 1000)))
			p->lx = p->ly = 0;
	}
	p->analog[XB_WHITE] = touched[0];
	p->analog[XB_BLACK] = touched[1];
}

// XInitDevices(count, types)
void sub_00225C4D(void) {
	RET(2, 0);
}

// XGetDevices(type): one gamepad in the first port, no memory units
void sub_00225C52(void) {
	RET(1, ARG(0) == TYPE_GAMEPAD);
}

// XGetDeviceChanges(type, inserted, removed)
void sub_00225C74(void) {
	static int reported;
	int inserted = ARG(0) == TYPE_GAMEPAD && !reported;
	if (inserted)
		reported = 1;
	MEM32(ARG(1)) = inserted;
	MEM32(ARG(2)) = 0;
	RET(3, inserted);
}

// XInputOpen(type, port, slot, polling)
void sub_0022594C(void) {
	RET(4, ARG(0) == TYPE_GAMEPAD && ARG(1) == 0 ? PAD_HANDLE : 0);
}

// XInputClose(handle)
void sub_002259A2(void) {
	RET(1, 0);
}

// XInputGetCapabilities(handle, out). 25 packed bytes: subtype, reserved, input and rumble masks
void sub_002259AE(void) {
	if (ARG(0) != PAD_HANDLE) {
		RET(2, NOT_CONNECTED);
		return;
	}
	memset((void *)XBOX_PTR(ARG(1)), 0xFF, 25);
	memset((void *)XBOX_PTR(ARG(1)), 0, 3);
	MEM8(ARG(1)) = 1;
	RET(2, 0);
}

// XInputGetState(handle, out)
void sub_00225B8C(void) {
	static Gamepad last;
	static uint32_t packet;
	Gamepad now;
	if (ARG(0) != PAD_HANDLE) {
		RET(2, NOT_CONNECTED);
		return;
	}
	read_pad(&now);
	if (auto_on()) {	// NBA2_AUTO: the game plays by itself (auto.c), whatever is pressed
		const uint32_t w = auto_pressed((uint32_t)(sceKernelGetProcessTimeWide() / 1000));
		memset(&now, 0, sizeof(now));
		now.buttons = (w & AUTO_START ? 0x10 : 0) | (w & AUTO_DOWN ? 0x02 : 0);
		now.analog[XB_A] = w & AUTO_A ? 255 : 0;
		now.analog[XB_B] = w & AUTO_B ? 255 : 0;
		now.analog[XB_X] = w & AUTO_X ? 255 : 0;
		now.analog[XB_Y] = w & AUTO_Y ? 255 : 0;
		now.analog[XB_RT] = w & AUTO_RT ? 255 : 0;
		now.analog[XB_LT] = w & AUTO_LT ? 255 : 0;
		now.lx = w & AUTO_LRIGHT ? 32767 : w & AUTO_LLEFT ? -32768 : 0;
		now.ly = w & AUTO_LUP ? 32767 : w & AUTO_LDOWN ? -32768 : 0;
	}
	{	// the title's own count of pictures: a turn of the A/B measure for each
		static uint32_t shown;
		if (MEM32(0x2D5F00) != shown) {
			shown = MEM32(0x2D5F00);
			ab_picture();
		}
	}
	if (memcmp(&now, &last, sizeof(now))) {
		last = now;
		packet++;
	}
	MEM32(ARG(1)) = packet;
	memcpy((void *)XBOX_PTR(ARG(1) + 4), &now, sizeof(now));
	RET(2, 0);
}

// XInputSetState(handle, feedback): no rumble motors
void sub_00225BF8(void) {
	MEM32(ARG(1)) = 0;
	RET(2, 0);
}
