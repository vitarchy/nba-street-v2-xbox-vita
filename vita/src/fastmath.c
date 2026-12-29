/* fastmath.c -- Sine, cosine and arc tangent of the translated x87 code, with the same bits as before
 *
 * They were newlib's, called twice (the x87's pi has 66 bits, and recomp_types.h put that right with the other one of the pair).
 * The operations and their order are the same as in newlib's: s_sin.c, k_sin.c, k_cos.c, e_rem_pio2.c, s_atan.c, e_atan2.c
 * Copyright (C) 1993 by Sun Microsystems, Inc. All rights reserved.
 * Developed at SunPro, a Sun Microsystems, Inc. business.
 * Permission to use, copy, modify, and distribute this software is freely granted, provided that this notice is preserved.
 */

#include <math.h>
#include <stdint.h>

typedef union {
	double d;
	struct {
		uint32_t low, high;
	};
} bits;

static inline __attribute__((always_inline)) double sine(double x, double y, int tail) {
	const double z = x * x, v = z * x;
	const double r = 8.33333333332248946124e-03 + z * (-1.98412698298579493134e-04 + z * (2.75573137070700676789e-06
		+ z * (-2.50507602534068634195e-08 + z * 1.58969099521155010221e-10)));
	if (!tail)
		return x + v * (-1.66666666666666324348e-01 + z * r);
	return x - ((z * (0.5 * y - v * r) - y) - v * -1.66666666666666324348e-01);
}

static inline __attribute__((always_inline)) double cosine(double x, double y, uint32_t high) {
	const double z = x * x;
	const double r = z * (4.16666666666666019037e-02 + z * (-1.38888888888741095749e-03 + z * (2.48015872894767294178e-05
		+ z * (-2.75573143513906633035e-07 + z * (2.08757232129817482790e-09 + z * -1.13596475577881948265e-11)))));
	if (high < 0x3FD33333)
		return 1 - (0.5 * z - (z * r - x * y));
	bits q;
	if (high > 0x3FE90000)
		q.d = 0.28125;
	else
		q.low = 0, q.high = high - 0x00200000;
	return (1 - q.d) - ((0.5 * z - q.d) - (z * r - x * y));
}

// Quarter turns taken from x, which has more than half of one and up to 2^19, and what is left in two parts
static inline __attribute__((always_inline)) int quarters(double x, uint32_t high, double *left, double *tail) {
	const double t = fabs(x);
	const int n = (int)(t * 6.36619772367581382433e-01 + 0.5);
	const double f = n;
	double r = t - f * 1.57079632673412561417e+00, w = f * 6.07710050650619224932e-11;
	bits y;
	y.d = r - w;
	const int j = (int)(high >> 20);
	if (__builtin_expect(j - (int)(y.high >> 20 & 0x7FF) > 16, 0)) {
		double was = r;
		w = f * 6.07710050630396597660e-11;
		r = was - w;
		w = f * 2.02226624879595063154e-21 - ((was - r) - w);
		y.d = r - w;
		if (j - (int)(y.high >> 20 & 0x7FF) > 49) {
			was = r;
			w = f * 2.02226624871116645580e-21;
			r = was - w;
			w = f * 8.47842766036889956997e-32 - ((was - r) - w);
			y.d = r - w;
		}
	}
	const double rest = (r - y.d) - w;
	if (x < 0) {
		*left = -y.d;
		*tail = -rest;
		return -n;
	}
	*left = y.d;
	*tail = rest;
	return n;
}

static inline __attribute__((always_inline)) double wave(double x, int turned) {
	bits b = { x };
	const uint32_t high = b.high & 0x7FFFFFFF;
	if (high <= 0x3FE921FB) {
		if (high < 0x3E400000)
			return turned ? 1 : x;
		return turned ? cosine(x, 0, high) : sine(x, 0, 0);
	}
	if (high >= 0x413921FB)
		return turned ? cos(x) : sin(x);
	double tail;
	bits y;
	const int n = quarters(x, high, &y.d, &tail) + turned;
	const uint32_t part = y.high & 0x7FFFFFFF;
	double r;
	if (n & 1)
		r = part < 0x3E400000 ? 1 : cosine(y.d, tail, part);
	else
		r = part < 0x3E400000 ? y.d : sine(y.d, tail, 1);
	return n & 2 ? -r : r;
}

// What the x87's own pi adds is x times this and the other one of the pair, less than half of the last bit unless the result is near nothing
#define PI66 1.2874146789751208e-21

static __attribute__((noinline)) double sine_slowly(double x) {
	const double e = x * PI66, s = sin(x), c = cos(x);
	double se = e, v = 0;
	if (!(fabs(e) < 1.4901161193847656e-08)) {
		const double h = sin(0.5 * e);
		se = sin(e);
		v = 2.0 * h * h;
	}
	return s + (c * se - s * v);
}
static __attribute__((noinline)) double cosine_slowly(double x) {
	const double e = x * PI66, s = sin(x), c = cos(x);
	double se = e, v = 0;
	if (!(fabs(e) < 1.4901161193847656e-08)) {
		const double h = sin(0.5 * e);
		se = sin(e);
		v = 2.0 * h * h;
	}
	return c - (s * se + c * v);
}

double nba2_x87_sin(double x) {
	const double r = wave(x, 0), a = fabs(x);
	if (__builtin_expect(fabs(r) > a * 0x1p-13 && a < 0x1p30, 1) || !(a > 0.78539816339744830962))
		return r;
	return isfinite(x) ? sine_slowly(x) : r;
}
double nba2_x87_cos(double x) {
	const double r = wave(x, 1), a = fabs(x);
	if (__builtin_expect(fabs(r) > a * 0x1p-13 && a < 0x1p30, 1) || !(a > 0.78539816339744830962))
		return r;
	return isfinite(x) ? cosine_slowly(x) : r;
}

static const double turns[4][2] = {
	{ 4.63647609000806093515e-01, 2.26987774529616870924e-17 },
	{ 7.85398163397448278999e-01, 3.06161699786838301793e-17 },
	{ 9.82793723247329054082e-01, 1.39033110312309984516e-17 },
	{ 1.57079632679489655800e+00, 6.12323399573676603587e-17 },
};

double nba2_atan2(double y, double x) {
	const bits a = { x }, b = { y };
	const uint32_t hx = a.high & 0x7FFFFFFF, hy = b.high & 0x7FFFFFFF;
	// Zeros, infinities, what is not a number, and very different sizes
	if (__builtin_expect(hx - 0x00100000 >= 0x7FE00000 || hy - 0x00100000 >= 0x7FE00000
		|| (a.high == 0x3FF00000 && !a.low) || (int)(hy - hx) >> 20 > 60 || (int)(hy - hx) >> 20 < -60, 0))
		return atan2(y, x);
	const bits t = { fabs(y / x) };
	double v = t.d, z;
	const double *turn = 0;
	if (t.high >= 0x44100000)
		z = 1.57079632679489655800e+00 + 6.12323399573676603587e-17;
	else {
		if (t.high >= 0x3FDC0000) {
			// One division, whichever it is
			double over, under;
			if (t.high < 0x3FF30000) {
				if (t.high < 0x3FE60000)
					turn = turns[0], over = 2.0 * v - 1, under = 2.0 + v;
				else
					turn = turns[1], over = v - 1, under = v + 1;
			} else if (t.high < 0x40038000)
				turn = turns[2], over = v - 1.5, under = 1 + 1.5 * v;
			else
				turn = turns[3], over = -1.0, under = v;
			v = over / under;
		}
		if (!turn && t.high < 0x3E200000)
			z = v;
		else {
			const double q = v * v, w = q * q;
			const double s1 = q * (3.33333333333329318027e-01 + w * (1.42857142725034663711e-01 + w * (9.09088713343650656196e-02
				+ w * (6.66107313738753120669e-02 + w * (4.97687799461593236017e-02 + w * 1.62858201153657823623e-02)))));
			const double s2 = w * (-1.99999999998764832476e-01 + w * (-1.11111104054623557880e-01 + w * (-7.69187620504482999495e-02
				+ w * (-5.83357013379057348645e-02 + w * -3.65315727442169155270e-02))));
			z = turn ? turn[0] - ((v * (s1 + s2) - turn[1]) - v) : v - v * (s1 + s2);
		}
	}
	const int minus = b.high >> 31;
	if (a.high >> 31) {
		z -= 1.2246467991473531772E-16;
		return minus ? z - 3.1415926535897931160E+00 : 3.1415926535897931160E+00 - z;
	}
	return minus ? -z : z;
}
