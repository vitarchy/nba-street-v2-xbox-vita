// vita_pc.c -- Where the threads really are: program counters taken from the fourth core (needs CapUnlocker)
//
// NBA2_PC=<seconds to start at>: from then on, for NBA2_PC_SECS (20), the game's thread, the executor's and the GL
// queue's are stopped once a millisecond, just long enough to read their registers. ux0:data/nbastreetv2/pcs.bin,
// read by tools/pc.py. The method (suspend for VM, the context's layout found with a thread that spins in a known
// place) is the one described in NFSUG2_VITA (MIT)
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/threadmgr.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "recomp_types.h"

int sceKernelSuspendThreadForVM(SceUID id);
int sceKernelResumeThreadForVM(SceUID id);
int sceKernelGetThreadContextForVM(SceUID id, void *cpu, void *vfp);
extern SceUID __real_sceKernelCreateThread(const char *name, SceKernelThreadEntry entry, int prio, SceSize stack, SceUInt attr, int mask, const SceKernelThreadOptParam *opt);

enum { ZONES = 3 };
static volatile SceUID target[ZONES];	// game, executor, GL queue
static uint32_t cpu[128], vfp[512], size, vsize, word;
static volatile uint32_t spin = 1, spun;

__attribute__((noinline, used)) void pc_anchor(void) {
	while (spin)
		;
}

static int spinner(SceSize n, void *arg) {
	spun = 1;
	pc_anchor();
	return 0;
}

// Every thread the port makes comes through here (win32_compat.c)
void vita_pc_thread(SceUID id, const char *name, int mask) {
	if (name && !strcmp(name, "glq"))
		target[2] = id;
	else if (mask == 0x20000 && !target[1])
		target[1] = id;
}

static int context(SceUID id) {
	cpu[0] = size;
	vfp[0] = vsize;
	return sceKernelGetThreadContextForVM(id, cpu, vsize ? vfp : NULL);
}

static int calibrate(void) {
	SceUID id = __real_sceKernelCreateThread("pc_spin", spinner, 160, 0x1000, 0, 0x80000, NULL);
	int rc = -1;
	if (id < 0 || sceKernelStartThread(id, 0, NULL) < 0)
		return -1;
	for (int i = 0; i < 100 && !word; i++) {
		sceKernelDelayThread(5000);
		if (!spun || sceKernelSuspendThreadForVM(id) < 0)
			continue;
		for (int v = 0; v < 2 && rc < 0; v++)
			for (uint32_t s = 4; s <= sizeof cpu; s += 4) {
				size = s;
				vsize = v ? 0 : 268;
				if ((rc = context(id)) >= 0)
					break;
			}
		sceKernelResumeThreadForVM(id);
		for (uint32_t k = 2; rc >= 0 && k < size / 4 && !word; k++)
			if ((cpu[k] & ~1u) - ((uint32_t)pc_anchor & ~1u) < 16)
				word = k;
	}
	spin = 0;
	fprintf(stderr, "[PC] context: rc %08X, %u and %u bytes, pc at word %u\n", rc, size, vsize, word);
	return word ? 0 : -1;
}

// What the game's thread waits in: the return addresses on its own stack, the nearest ones first
#define DEEP 6
static uint32_t *game_esp;
static struct wait_site {
	uint32_t from[DEEP], times;
} sites[64];

static void note_wait(void) {
	uint32_t from[DEEP] = {0}, found = 0;
	const uint32_t esp = *game_esp;
	for (uint32_t at = esp; at < esp + 0x600 && found < DEEP; at += 4) {
		const uint32_t v = MEM32(at);
		if (v > 0x11010 && v < 0x22ACD0 && (MEM8(v - 5) == 0xE8 || MEM8(v - 6) == 0xFF || MEM8(v - 2) == 0xFF || MEM8(v - 3) == 0xFF))
			from[found++] = v;
	}
	for (uint32_t i = 0; i < 64; i++)
		if (!sites[i].times || !memcmp(sites[i].from, from, sizeof from)) {
			memcpy(sites[i].from, from, sizeof from);
			sites[i].times++;
			return;
		}
}

// NBA2_PC_STACK=1: with each sample of the game's thread, every return address on its own stack, for tools/calls.py: the
// time of a function with all it calls. ux0:data/nbastreetv2/stacks.bin: how many, the program counter, the addresses
#define STACK_WORDS (4 * 1024 * 1024 / 4)
static uint32_t *stacks, stack_words;

static void note_stack(uint32_t pc) {
	if (!stacks || stack_words + 66 > STACK_WORDS)
		return;
	uint32_t *out = &stacks[stack_words], n = 0;
	const uint32_t esp = *game_esp;
	for (uint32_t at = esp; at < esp + 0x3000 && n < 64 && at < 0x4000000 - 4; at += 4) {
		const uint32_t v = MEM32(at);
		if (v > 0x11010 && v < 0x22ACD0 && (MEM8(v - 5) == 0xE8 || MEM8(v - 6) == 0xFF || MEM8(v - 2) == 0xFF || MEM8(v - 3) == 0xFF))
			out[2 + n++] = v;
	}
	out[0] = n;
	out[1] = pc;
	stack_words += 2 + n;
}

// NBA2_WAITS=1: no thread is stopped, only looked at: every 10 s, how much each one waited, and the game's thread in what
static int waits(SceSize n, void *arg) {
	static struct { uint32_t type, id, times; } on[ZONES][16];
	sceKernelDelayThread(30 * 1000000);     // (the game's memory is not there yet)
	for (;;) {
		uint32_t rounds = 0, waiting[ZONES] = {0};
		memset(sites, 0, sizeof sites);
		memset(on, 0, sizeof on);
		const uint64_t end = sceKernelGetProcessTimeWide() + 10000000;
		for (; sceKernelGetProcessTimeWide() < end; rounds++) {
			for (uint32_t z = 0; z < ZONES; z++) {
				SceKernelThreadInfo info;
				info.size = sizeof info;
				if (!target[z] || sceKernelGetThreadInfo(target[z], &info) < 0 || !(info.status & (SCE_THREAD_WAITING | SCE_THREAD_STANDBY)))
					continue;
				waiting[z]++;
				if (!z)
					note_wait();
				for (uint32_t i = 0; i < 16; i++)
					if (!on[z][i].times || (on[z][i].type == info.waitType && on[z][i].id == (uint32_t)info.waitId)) {
						on[z][i].type = info.waitType;
						on[z][i].id = info.waitId;
						on[z][i].times++;
						break;
					}
			}
			sceKernelDelayThread(1000);
		}
		for (uint32_t z = 0; z < ZONES; z++) {
			fprintf(stderr, "[WAITS] thread %u: %u%%", z, waiting[z] * 100 / rounds);
			for (uint32_t i = 0; i < 16; i++)
				if (on[z][i].times * 50 > rounds)
					fprintf(stderr, " | type %X id %X %u%%", on[z][i].type, on[z][i].id, on[z][i].times * 100 / rounds);
			fprintf(stderr, "\n");
		}
		for (uint32_t i = 0; i < 64; i++)
			if (sites[i].times * 50 > rounds)
				fprintf(stderr, "[WAITS] game %u%% in %X < %X < %X < %X < %X < %X\n", sites[i].times * 100 / rounds, sites[i].from[0], sites[i].from[1],
					sites[i].from[2], sites[i].from[3], sites[i].from[4], sites[i].from[5]);
	}
	return 0;
}

static int sampler(SceSize n, void *arg) {
	const char *value = getenv("NBA2_PC_SECS");
	uint32_t secs = value ? atoi(value) : 20, max = secs * 1000 * ZONES, used = 0, failed = 0;
	uint32_t *out = malloc(max * 8 + 16);
	sceKernelDelayThread(atoi(getenv("NBA2_PC")) * 1000000);
	if (!out || calibrate() < 0)
		return sceKernelExitDeleteThread(0);
	if (getenv("NBA2_PC_STACK"))
		stacks = malloc(STACK_WORDS * 4);
	// Only the game's thread: with the GL queue's stopped a thousand times a second too, it once never came back from its swap.
	// NBA2_PC_ALL=1: all three
	const int all = getenv("NBA2_PC_ALL") != NULL;
	uint64_t end = sceKernelGetProcessTimeWide() + secs * 1000000ull;
	while (sceKernelGetProcessTimeWide() < end && used + ZONES <= max) {
		if (!all) {	// (the room of the two threads left out: when each sample is taken, for whoever reads them)
			out[4 + used * 2] = 3;
			out[5 + used * 2] = sceKernelGetProcessTimeLow();
			used++;
		}
		for (uint32_t z = 0; z < (all ? ZONES : 1); z++) {
			SceKernelThreadInfo info;
			info.size = sizeof info;
			if (!target[z] || sceKernelGetThreadInfo(target[z], &info) < 0)
				continue;
			uint32_t *at = &out[4 + used * 2];
			if (info.status & (SCE_THREAD_WAITING | SCE_THREAD_STANDBY)) {
				if (!z) {
					note_wait();
					note_stack(0);
				}
				at[0] = z;
				at[1] = 0;
				used++;
				continue;
			}
			if (sceKernelSuspendThreadForVM(target[z]) < 0) {
				failed++;
				continue;
			}
			int rc = context(target[z]);
			if (!z && rc >= 0)
				note_stack(cpu[word] & ~1u);
			sceKernelResumeThreadForVM(target[z]);
			if (rc < 0) {
				failed++;
				continue;
			}
			at[0] = z | (cpu[word - 1] & ~3u);	// who called, to within a word
			at[1] = cpu[word] & ~1u;
			used++;
		}
		sceKernelDelayThread(1000);
	}
	out[0] = 0x31534350;	// PCS1
	out[1] = used;
	out[2] = (uint32_t)pc_anchor & ~1u;
	out[3] = secs;
	FILE *f = fopen("ux0:data/nbastreetv2/pcs.bin", "wb");
	if (f) {
		fwrite(out, 8, used + 2, f);
		fclose(f);
	}
	if (stacks && (f = fopen("ux0:data/nbastreetv2/stacks.bin", "wb"))) {
		fwrite(stacks, 4, stack_words, f);
		fclose(f);
		fprintf(stderr, "[PC] stacks: %u KB\n", stack_words / 256);
	}
	free(stacks);
	fprintf(stderr, "[PC] %u samples in %u s, %u failed\n", used, secs, failed);
	for (uint32_t i = 0; i < 64 && sites[i].times; i++)
		if (sites[i].times >= used / ZONES / 500)
			fprintf(stderr, "[PCW] %u waits in %X < %X < %X < %X < %X < %X\n", sites[i].times, sites[i].from[0], sites[i].from[1],
				sites[i].from[2], sites[i].from[3], sites[i].from[4], sites[i].from[5]);
	free(out);
	return sceKernelExitDeleteThread(0);
}

// NBA2_STACKS=<seconds>: every so often, where each thread of the game is: its registers and the return addresses on its stack.
// Good for one that waits (its registers are written back around every call); for one that runs, only roughly
static int stacks_watch(SceSize n, void *arg) {
	(void)n;
	(void)arg;
	for (;;) {
		sceKernelDelayThread(atoi(getenv("NBA2_STACKS")) * 1000000);
		// ux0:data/nbastreetv2/peek.txt, <address>,<address>...: what the game's memory holds there. Read again every time
		char list[512];
		FILE *f = fopen("ux0:data/nbastreetv2/peek.txt", "rb");
		list[f ? fread(list, 1, sizeof(list) - 1, f) : 0] = 0;
		if (f)
			fclose(f);
		for (const char *p = list; *p; p += *p == ',') {
			char *end;
			const uint32_t va = strtoul(p, &end, 16) & ~3u;
			if (end == p)
				break;
			fprintf(stderr, "[PEEK] %06X: %08X %08X %08X %08X\n", va, MEM32(va), MEM32(va + 4), MEM32(va + 8), MEM32(va + 12));
			p = end;
		}
		for (int i = 0; i < recomp_ctx_count(); i++) {
			const RecompCtx *c = recomp_ctx_get(i);
			char line[400];
			int at = 0;
			if (!c || c->r_esp < 0x10000 || c->r_esp >= 0x4000000)
				continue;
			for (uint32_t sp = c->r_esp & ~3u, words = 0; words < 400 && at < 300 && sp < 0x4000000; sp += 4, words++) {
				const uint32_t v = MEM32(sp);
				// Pushed by a call: E8 five bytes before, or FF two, three or six
				if (v > 0x11010 && v < 0x22ACD0 && (MEM8(v - 5) == 0xE8 || MEM8(v - 2) == 0xFF || MEM8(v - 3) == 0xFF || MEM8(v - 6) == 0xFF))
					at += snprintf(line + at, sizeof(line) - at, " %X", v);
			}
			line[at] = 0;
			fprintf(stderr, "[STACK] %d eax %08X ecx %08X esi %08X edi %08X esp %08X:%s\n", i, c->r_eax, c->r_ecx, c->r_esi, c->r_edi, c->r_esp, line);
		}
	}
	return 0;
}

// NBA2_HANGPC=<seconds without a frame> (8): then, five times a second apart, the registers of the game's thread, the executor's and
// the GL queue's, and what looks like a return address on their own stacks: tools/hang.py with the ELF says where each one is
extern uint32_t vita_present_flips(void);
extern void nba2_hang_state(void);

static void threads_tell(void) {
	for (uint32_t z = 0; z < ZONES; z++) {
		SceKernelThreadInfo info;
		info.size = sizeof info;
		if (!target[z] || sceKernelGetThreadInfo(target[z], &info) < 0) {
			fprintf(stderr, "[HANGPC] %u: no thread\n", z);
			continue;
		}
		const int held = sceKernelSuspendThreadForVM(target[z]), rc = context(target[z]);
		uint32_t regs[16], found[48], words = 0;
		memcpy(regs, &cpu[word - 15], sizeof regs);
		const uint32_t low = (uint32_t)info.stack, high = low + info.stackSize;
		for (uint32_t sp = regs[13] & ~3u; rc >= 0 && sp >= low && sp < high && words < 48; sp += 4) {
			const uint32_t v = *(const uint32_t *)sp;
			if (v - 0x81000000u < 0x00C00000u)
				found[words++] = v;
		}
		if (held >= 0)
			sceKernelResumeThreadForVM(target[z]);
		fprintf(stderr, "[HANGPC] %u: status %X wait %X id %X rc %X pc %08X lr %08X sp %08X r0-3 %08X %08X %08X %08X r4-7 %08X %08X %08X %08X\n", z, info.status,
			info.waitType, info.waitId, rc, regs[15], regs[14], regs[13], regs[0], regs[1], regs[2], regs[3], regs[4], regs[5], regs[6], regs[7]);
		for (uint32_t i = 0; i < words; i += 12) {
			char line[160];
			int at = 0;
			for (uint32_t k = i; k < i + 12 && k < words; k++)
				at += snprintf(line + at, sizeof line - at, " %08X", found[k]);
			fprintf(stderr, "[HANGPC] %u stack:%s\n", z, line);
		}
	}
}

static int hang_watch(SceSize n, void *arg) {
	const uint32_t patience = atoi(getenv("NBA2_HANGPC")) > 0 ? atoi(getenv("NBA2_HANGPC")) : 8;
	uint32_t last = 0, still = 0, told = 0;
	(void)n;
	(void)arg;
	sceKernelDelayThread(20 * 1000000);
	if (calibrate() < 0)
		return sceKernelExitDeleteThread(0);
	fprintf(stderr, "[HANGPC] watching; pc_anchor at %08X\n", (uint32_t)pc_anchor & ~1u);
	for (;;) {
		sceKernelDelayThread(1000000);
		const uint32_t now = vita_present_flips();
		still = now == last ? still + 1 : 0;
		if (now != last)
			told = 0;
		last = now;
		if (still < patience || told >= 5)
			continue;
		told++;
		nba2_hang_state();
		threads_tell();
	}
	return 0;
}

// NBA2_STALL=<ms without a frame> (45): the same, for a frame that takes that long in play, up to 40 times, twice each. (Some frames of
// 60-180 ms had every core and the chip idle)
static int stall_watch(SceSize n, void *arg) {
	const uint32_t patience = (atoi(getenv("NBA2_STALL")) > 20 ? atoi(getenv("NBA2_STALL")) : 45) * 1000;
	uint32_t last = 0, since = 0, told = 0, times = 0;
	sceKernelDelayThread(75 * 1000000);	// (the loading has many)
	if (!word && calibrate() < 0)
		return sceKernelExitDeleteThread(0);
	fprintf(stderr, "[STALL] watching\n");
	while (times < 40) {
		sceKernelDelayThread(3000);
		const uint32_t now = vita_present_flips(), time = sceKernelGetProcessTimeLow();
		if (now != last || !since) {
			if (told)
				fprintf(stderr, "[STALL] over, %u us\n", (unsigned)(time - since));
			last = now, since = time, told = 0;
			continue;
		}
		if (told >= 2 || time - since < patience * (told + 1))
			continue;
		if (!told++)
			times++;
		fprintf(stderr, "[STALL] %.2f s: no frame for %u us\n", sceKernelGetProcessTimeWide() / 1e6, (unsigned)(time - since));
		threads_tell();
	}
	return sceKernelExitDeleteThread(0);
}

// On the game's thread, at the start
void vita_pc_start(void) {
	target[0] = sceKernelGetThreadId();
	game_esp = (uint32_t *)&g_esp;
	{ extern void nba2_blocks_start(void); nba2_blocks_start(); }
	if (getenv("NBA2_HANGPC")) {
		SceUID t = __real_sceKernelCreateThread("hangpc", hang_watch, 70, 0x4000, 0, 0x10000, NULL);
		if (t >= 0)
			sceKernelStartThread(t, 0, NULL);
	}
	if (getenv("NBA2_STALL")) {
		SceUID t = __real_sceKernelCreateThread("stall", stall_watch, 70, 0x4000, 0, 0x80000, NULL);
		if (t >= 0)
			sceKernelStartThread(t, 0, NULL);
	}
	if (getenv("NBA2_STACKS")) {
		SceUID t = __real_sceKernelCreateThread("stacks", stacks_watch, 100, 0x4000, 0, 0x10000, NULL);
		if (t >= 0)
			sceKernelStartThread(t, 0, NULL);
	}
	if (!getenv("NBA2_PC") && !getenv("NBA2_WAITS"))
		return;
	SceUID id = __real_sceKernelCreateThread("pc_sampler", getenv("NBA2_PC") ? sampler : waits, 100, 0x4000, 0, 0x80000, NULL);
	if (id >= 0)
		sceKernelStartThread(id, 0, NULL);
	else
		fprintf(stderr, "[PC] no thread on the fourth core: %08X\n", id);
}

/* What the game's thread waits for (NBA2_BLOCKS=1, with NBA2_LATE=1): each wait in the kernel is noted, and the [WAIT] line under a late
 * frame says how long the thread ran and was blocked since the frame before, how often another thread took its core, and the longest waits:
 * the last places of the game in its stack, and where in the host. Switched on by vita_pc_start, once env.txt is read */
#define WAITS 256u
static struct { uint32_t us, guest[5], host; } blocks[WAITS];
static uint32_t waits_n;
static int waits_on;
extern SceUID vita_game_thread_uid(void);

static int waits_mine(void) {
	return sceKernelGetThreadId() == vita_game_thread_uid();
}

// The reader of the commands and the GL thread: how long they were blocked, and the longest one, since the last frame shown
static struct { uint32_t total, count, top, host; } others[ZONES];

static void waits_other(int zone, uint32_t start, uint32_t host) {
	const uint32_t us = sceKernelGetProcessTimeLow() - start;
	others[zone].total += us;
	others[zone].count++;
	if (us > others[zone].top) {
		others[zone].top = us;
		others[zone].host = host;
	}
}

static int waits_zone(void) {
	const SceUID id = sceKernelGetThreadId();
	return id == target[1] ? 1 : id == target[2] ? 2 : 0;
}

static void waits_note(uint32_t start, uint32_t host) {
	const uint32_t now = sceKernelGetProcessTimeLow(), i = waits_n % WAITS;
	blocks[i].us = now - start;
	blocks[i].host = host;
	int n = 0;
	memset(blocks[i].guest, 0, sizeof blocks[i].guest);
	if (now - start > 300 && g_esp > 0x10000 && g_esp < 0x7FFF000)
		for (uint32_t at = g_esp & ~3u; at < g_esp + 512 && n < 5; at += 4) {
			const uint32_t w = MEM32(at);
			if (w > 0x11000 && w < 0x22ACD0)
				blocks[i].guest[n++] = w;
		}
	__atomic_store_n(&waits_n, waits_n + 1, __ATOMIC_RELEASE);
}

#define WAIT_WRAP(name, parameters, arguments) \
	extern int __real_##name parameters; \
	__attribute__((used, externally_visible)) int __wrap_##name parameters { \
		if (__builtin_expect(!waits_on, 1)) \
			return __real_##name arguments; \
		const int mine = waits_mine(), zone = mine ? 0 : waits_zone(); \
		if (!mine && !zone) \
			return __real_##name arguments; \
		const uint32_t start = sceKernelGetProcessTimeLow(); \
		const int r = __real_##name arguments; \
		if (zone) \
			waits_other(zone, start, (uint32_t)(uintptr_t)__builtin_return_address(0)); \
		else \
			waits_note(start, (uint32_t)(uintptr_t)__builtin_return_address(0)); \
		return r; \
	}
WAIT_WRAP(sceKernelDelayThread, (SceUInt us), (us))
WAIT_WRAP(sceKernelWaitSema, (SceUID id, int n, SceUInt *limit), (id, n, limit))
WAIT_WRAP(sceKernelLockMutex, (SceUID id, int n, unsigned *limit), (id, n, limit))
WAIT_WRAP(sceKernelLockLwMutex, (void *work, int n, unsigned *limit), (work, n, limit))
WAIT_WRAP(sceDisplayWaitVblankStart, (void), ())
WAIT_WRAP(sceGxmDisplayQueueAddEntry, (void *old, void *new, const void *data), (old, new, data))
WAIT_WRAP(sceGxmFinish, (void *context), (context))
WAIT_WRAP(sceGxmBeginScene, (void *c, unsigned f, const void *t, const void *v, void *vs, void *fs, const void *cs, const void *ds), (c, f, t, v, vs, fs, cs, ds))
WAIT_WRAP(sceGxmEndScene, (void *c, const void *v, const void *f), (c, v, f))

// The chip: every 0.2 ms, whether a scene handed over is still to be finished, and how many
extern struct { volatile unsigned int *address; unsigned int value; } query_fence;	// the port's vitaGL
static uint32_t chip_busy, chip_looks, chip_most, clock_fast = ~0u;	// clock_fast: us of the quickest short loop, how fast the cores really run

static int chip_watch(SceSize n, void *arg) {
	for (;;) {
		if (query_fence.address) {
			const uint32_t left = query_fence.value - *query_fence.address;
			chip_looks++;
			chip_busy += left != 0;
			if (left > chip_most)
				chip_most = left;
		}
		static uint32_t turns;
		if (++turns % 16 == 0) {
			uint32_t loops = 20000, us = sceKernelGetProcessTimeLow();
			__asm__ volatile("1: subs %0, %0, #1\n bne 1b" : "+r"(loops) : : "cc");
			us = sceKernelGetProcessTimeLow() - us;
			if (us < clock_fast)
				clock_fast = us;
		}
		sceKernelDelayThread(200);
	}
	return 0;
}

// Who else runs: every other thread of the port, by the time it had since the last frame
extern int vita_thread_list(SceUID *ids, const char **names, int *roles, int *masks, int max);

static void rest_frame(int late) {
	static struct { SceUID id; uint64_t ran; } seen[96];
	static int seen_n;
	SceUID ids[96];
	const char *names[96];
	int roles[96], masks[96], n = vita_thread_list(ids, names, roles, masks, 96);
	struct { uint32_t us; int i, prio, core; } top[5] = {{0}};
	for (int i = 0; i < n; i++) {
		SceKernelThreadInfo o = { .size = sizeof(o) };
		if (ids[i] == target[2] || ids[i] == target[1] || ids[i] == target[0] || sceKernelGetThreadInfo(ids[i], &o) < 0)
			continue;
		int k = 0;
		while (k < seen_n && seen[k].id != ids[i])
			k++;
		if (k == seen_n) {
			if (seen_n == 96)
				continue;
			seen[seen_n++].id = ids[i];
			seen[k].ran = o.runClocks;
		}
		const uint32_t us = (uint32_t)(o.runClocks - seen[k].ran);
		seen[k].ran = o.runClocks;
		for (int m = 0; m < 5; m++)
			if (us > top[m].us) {
				for (int q = 4; q > m; q--)
					top[q] = top[q - 1];
				top[m].us = us, top[m].i = i, top[m].prio = o.currentPriority, top[m].core = o.lastExecutedCpuId;
				break;
			}
	}
	if (!late)
		return;
	char text[300];
	int at = 0;
	text[0] = 0;
	for (int m = 0; m < 5 && top[m].us > 100; m++)
		at += snprintf(text + at, sizeof text - (size_t)at, "  %.1f %.20s/r%d/m%X/c%d/p%d", top[m].us / 1000.0, names[top[m].i] ? names[top[m].i] : "?", roles[top[m].i],
			(unsigned)masks[top[m].i] >> 16, top[m].core, top[m].prio);
	fprintf(stderr, "[REST]%s\n", text);
}

// Once a frame, in the thread that shows it
void nba2_waits_frame(int late) {
	static SceKernelThreadInfo last;
	static uint32_t from, time;
	static int lines;
	if (waits_on <= 0)
		return;
	SceKernelThreadInfo info = { .size = sizeof(info) };
	sceKernelGetThreadInfo(vita_game_thread_uid(), &info);
	const uint32_t to = __atomic_load_n(&waits_n, __ATOMIC_ACQUIRE), now = sceKernelGetProcessTimeLow();
	if (late && last.size && lines < 1500) {
		uint32_t total = 0, top[3] = { 0, 0, 0 };
		int at[3] = { -1, -1, -1 };
		if (to - from > WAITS)
			from = to - WAITS;
		for (uint32_t i = from; i != to; i++) {
			const uint32_t us = blocks[i % WAITS].us;
			total += us;
			for (int k = 0; k < 3; k++)
				if (us > top[k]) {
					for (int m = 2; m > k; m--)
						top[m] = top[m - 1], at[m] = at[m - 1];
					top[k] = us;
					at[k] = (int)(i % WAITS);
					break;
				}
		}
		char text[300];
		int n = 0;
		text[0] = 0;
		for (int k = 0; k < 3 && at[k] >= 0; k++)
			n += snprintf(text + n, sizeof text - (size_t)n, "  %u us %X<%X<%X<%X<%X/%08X", (unsigned)top[k], (unsigned)blocks[at[k]].guest[0], (unsigned)blocks[at[k]].guest[1],
				(unsigned)blocks[at[k]].guest[2], (unsigned)blocks[at[k]].guest[3], (unsigned)blocks[at[k]].guest[4], (unsigned)blocks[at[k]].host);
		lines++;
		fprintf(stderr, "[WAIT] %.1f ms: ran %.1f, blocked %.1f in %u, taken off %u+%u |%s\n", (now - time) / 1000.0, (info.runClocks - last.runClocks) / 1000.0, total / 1000.0,
			(unsigned)(to - from), (unsigned)(info.intrPreemptCount - last.intrPreemptCount), (unsigned)(info.threadPreemptCount - last.threadPreemptCount), text);
	}
	static SceKernelThreadInfo was[ZONES];
	for (int z = 1; z < ZONES; z++) {
		SceKernelThreadInfo o = { .size = sizeof(o) };
		if (sceKernelGetThreadInfo(target[z], &o) < 0)
			continue;
		if (late && was[z].size && lines < 1500)
			fprintf(stderr, "[WAIT%d] %s ran %.1f, blocked %.1f in %u, taken off %u+%u, longest %u us at %08X\n", z, z == 1 ? "reader" : "GL", (o.runClocks - was[z].runClocks) / 1000.0,
				others[z].total / 1000.0, (unsigned)others[z].count, (unsigned)(o.intrPreemptCount - was[z].intrPreemptCount),
				(unsigned)(o.threadPreemptCount - was[z].threadPreemptCount), (unsigned)others[z].top, (unsigned)others[z].host);
		was[z] = o;
		others[z].total = others[z].count = others[z].top = 0;
	}
	static SceKernelSystemInfo core_was;
	SceKernelSystemInfo core = { .size = sizeof(core) };
	sceKernelGetSystemInfo(&core);
	if (late && lines < 1500 && core_was.size) {
		float idle[4];
		for (int k = 0; k < 4; k++)
			idle[k] = (core.cpuInfo[k].idleClock - core_was.cpuInfo[k].idleClock) / 1000.0f;
		fprintf(stderr, "[CHIP] %.1f ms: busy %u of %u looks, up to %u scenes waiting | %u MHz | idle %.1f %.1f %.1f %.1f\n", (now - time) / 1000.0, (unsigned)chip_busy, (unsigned)chip_looks,
			(unsigned)chip_most, (unsigned)(20000 / (clock_fast ? clock_fast : 1)), idle[0], idle[1], idle[2], idle[3]);
	}
	core_was = core;
	// NBA2_BLOCKS=2: it asks for every thread each frame, and that alone costs the 60
	static int rest = -1;
	if (rest < 0)
		rest = atoi(getenv("NBA2_BLOCKS")) > 1;
	if (rest)
		rest_frame(late && lines < 1500);
	clock_fast = ~0u;
	static uint32_t frames, all_busy, all_looks;
	all_busy += chip_busy;
	all_looks += chip_looks;
	if (++frames % 300 == 0) {
		static SceKernelSystemInfo before;
		static uint32_t then;
		fprintf(stderr, "[CHIP] 300 frames: busy %u%% | idle", (unsigned)(all_busy * 100 / (all_looks ? all_looks : 1)));
		for (int k = 0; k < 4; k++)
			fprintf(stderr, " %u%%", (unsigned)((core.cpuInfo[k].idleClock - before.cpuInfo[k].idleClock) * 100 / (now - then + 1)));
		fprintf(stderr, "\n");
		before = core;
		then = now;
		all_busy = all_looks = 0;
	}
	chip_busy = chip_looks = chip_most = 0;
	last = info;
	from = to;
	time = now;
}

void nba2_blocks_start(void) {
	waits_on = getenv("NBA2_BLOCKS") != NULL;
	if (waits_on) {
		SceUID t = __real_sceKernelCreateThread("chip_watch", chip_watch, 64, 0x1000, 0, 0x80000, NULL);
		if (t >= 0)
			sceKernelStartThread(t, 0, NULL);
	}
}
