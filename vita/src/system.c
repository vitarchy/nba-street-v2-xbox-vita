/* system.c -- Parts of the Xbox library that make no sense on this console */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "recomp_types.h"

// XMountUtilityDrive(format): lays out a cache partition on the raw disk. The path layer already places Z:
void sub_001C9824(void) {
	g_eax = 1;
	g_esp += 8;
}

// The game's own memcpy(to, from, size). It leaves both pointers at the end, eax and edx, and nothing in ecx
void sub_001A74F0(void) {
	uint32_t to = MEM32(g_esp + 4), from = MEM32(g_esp + 8), size = MEM32(g_esp + 12);
	if ((int32_t)size > 0) {
		uint8_t *d = (uint8_t *)XBOX_PTR(to);
		const uint8_t *s = (const uint8_t *)XBOX_PTR(from);
		if (d + size <= s || s + size <= d)
			memcpy(d, s, size);
		else if (d < s)
			memmove(d, s, size);
		else
			for (uint32_t i = 0; i < size; i++)
				d[i] = s[i];
		to += size;
		from += size;
	}
	g_eax = to;
	g_edx = from;
	g_ecx = 0;
	g_esp += 4;
}

// The processor tells what it is: a Pentium III with MMX and SSE (from xboxrecomp's kernel_hal.c, MIT)
void xbox_Cpuid(uint32_t leaf, uint32_t subleaf, uint32_t out[4]) {
	static const uint32_t answers[3][4] = {
		{ 2, 0x756E6547u, 0x6C65746Eu, 0x49656E69u }, { 0x683, 0, 0, 0x0383F9FFu }, { 0x03020101u, 0, 0, 0x0C040800u },
	};
	(void)subleaf;
	memcpy(out, answers[leaf > 2 ? 2 : leaf], 16);
}


/* Videos: a row of YUV 4:2:0 to 565 with a 2x2 dither. The game did two pixels at a time with MMX, half of the time each picture took.
 * Here 16 at a time, with the same bits: its tables (0x2BD900, 0x2BE100, 0x2BE900), which
 * it works out at the start (1C6630; the ones on the disc are for another kind of YUV), come out exactly of the sums below.
 * NBA2_YUV=0: a pixel at a time out of the tables; NBA2_YUV=2: both, and says where they differ */
static inline uint32_t sat8(int v) {
	return v < 0 ? 0 : v > 255 ? 255 : (uint32_t)v;
}

static void yuv_row_tables(const uint8_t *y, const uint8_t *v, const uint8_t *u, uint16_t *to, uint32_t n) {
	const int16_t *ty = (const int16_t *)XBOX_PTR(0x2BD900), *tv = (const int16_t *)XBOX_PTR(0x2BE100), *tu = (const int16_t *)XBOX_PTR(0x2BE900);
	const uint8_t *dither = (const uint8_t *)XBOX_PTR(0x2F0CC8);
	const uint32_t mask = MEM32(0x2EFCA0), times = MEM32(0x2EFCA8), blue = MEM32(0x2F0CC0);
	for (uint32_t i = 0; i < n; i++) {
		const int16_t *a = ty + y[i] * 4, *b = tv + v[i / 2] * 4, *c = tu + u[i / 2] * 4;
		uint32_t p = 0;
		for (int k = 0; k < 4; k++)
			p |= sat8((int)sat8(a[k] + b[k] + c[k]) + dither[(i & 1) * 4 + k]) << (k * 8);
		const uint32_t q = p & mask;
		to[i] = (uint16_t)(((q & 0xFFFF) * (times & 0xFFFF) + (q >> 16) * (times >> 16)) | (p & blue) >> 11);
	}
}

#if defined(__ARM_NEON) || defined(__ARM_NEON__)
#include <arm_neon.h>

static inline int16x8_t signed_as(uint16x8_t size, int16x8_t d) {
	const int16x8_t s = vshrq_n_s16(d, 15);
	return vsubq_s16(veorq_s16(vreinterpretq_s16_u16(size), s), s);
}

static inline uint16x8_t times15(uint16x8_t v, uint16_t by) {
	return vcombine_u16(vrshrn_n_u32(vmull_n_u16(vget_low_u16(v), by), 15), vrshrn_n_u32(vmull_n_u16(vget_high_u16(v), by), 15));
}

static uint32_t yuv_row_neon(const uint8_t *y, const uint8_t *v, const uint8_t *u, uint16_t *to, uint32_t n) {
	const uint8_t *dither = (const uint8_t *)XBOX_PTR(0x2F0CC8);
	const uint8x8_t g0 = vdup_n_u8(dither[0]), b0 = vdup_n_u8(dither[1]), r0 = vdup_n_u8(dither[2]);
	const uint8x8_t g1 = vdup_n_u8(dither[4]), b1 = vdup_n_u8(dither[5]), r1 = vdup_n_u8(dither[6]);
	const int16x8_t middle = vdupq_n_s16(128);
	uint32_t i = 0;
	for (; i + 16 <= n; i += 16) {
		const uint8x8x2_t ys = vld2_u8(y + i);
		const int16x8_t dv = vsubq_s16(vreinterpretq_s16_u16(vmovl_u8(vld1_u8(v + i / 2))), middle);
		const int16x8_t du = vsubq_s16(vreinterpretq_s16_u16(vmovl_u8(vld1_u8(u + i / 2))), middle);
		const uint16x8_t mv = vreinterpretq_u16_s16(vabsq_s16(dv)), mu = vreinterpretq_u16_s16(vabsq_s16(du));
		// the first table (0x2BE100): blue 1.772, green -0.3441; the second (0x2BE900): green -0.7141, red 1.402. All rounded
		const int16x8_t blue = signed_as(times15(mv, 58064), dv), red = signed_as(times15(mu, 45941), du);
		const int16x8_t green = vaddq_s16(signed_as(times15(mv, 11275), dv), signed_as(times15(mu, 23400), du));
		uint16x8x2_t out;
		for (int k = 0; k < 2; k++) {
			const int16x8_t l = vreinterpretq_s16_u16(vmovl_u8(ys.val[k]));
			const uint8x8_t r = vqadd_u8(vqmovun_s16(vaddq_s16(l, red)), k ? r1 : r0);
			const uint8x8_t g = vqadd_u8(vqmovun_s16(vsubq_s16(l, green)), k ? g1 : g0);
			const uint8x8_t b = vqadd_u8(vqmovun_s16(vaddq_s16(l, blue)), k ? b1 : b0);
			out.val[k] = vsriq_n_u16(vsriq_n_u16(vshll_n_u8(r, 8), vshll_n_u8(g, 8), 5), vshll_n_u8(b, 8), 11);
		}
		vst2q_u16(to + i, out);
	}
	return i;
}
#endif

// (y, v, u, to, end), all left for the caller to take away
void sub_001C6A80(void) {
	const uint32_t to = MEM32(g_esp + 16), n = (MEM32(g_esp + 20) - to) / 2;
	const uint8_t *y = (const uint8_t *)XBOX_PTR(MEM32(g_esp + 4)), *v = (const uint8_t *)XBOX_PTR(MEM32(g_esp + 8)), *u = (const uint8_t *)XBOX_PTR(MEM32(g_esp + 12));
	uint16_t *out = (uint16_t *)XBOX_PTR(to);
	uint32_t done = 0;
#if defined(__ARM_NEON) || defined(__ARM_NEON__)
	static int how = -1;
	if (how < 0) {
		const char *e = getenv("NBA2_YUV");
		how = e ? atoi(e) : 1;
	}
	// (565, and the tables of 1C6630 with blue in the second place: their ends tell)
	if (how && MEM32(0x2EFCA0) == 0xF800FC && MEM32(0x2BD900 + 255 * 8) == 0xFF00FF && MEM32(0x2BE100) == ((uint32_t)-227 << 16 | 44) && MEM32(0x2BE904) == (uint16_t)-179)
		done = yuv_row_neon(y, v, u, out, n);
	if (how == 2 && done && n <= 1024) {
		static uint32_t rows, bad;
		uint16_t other[1024];
		yuv_row_tables(y, v, u, other, done);
		for (uint32_t i = 0; i < done; i++)
			if (other[i] != out[i] && bad++ < 10)
				fprintf(stderr, "[YUV] row %u pixel %u: %04X, not %04X (%u %u %u)\n", rows, i, out[i], other[i], y[i], v[i / 2], u[i / 2]);
		if (!(++rows % 20000))
			fprintf(stderr, "[YUV] %u rows, %u pixels differ\n", rows, bad);
	}
#endif
	if (done < n)
		yuv_row_tables(y + done, v + done / 2, u + done / 2, out + done, n - done);
	g_eax = 0;
	g_esp += 4;
}
