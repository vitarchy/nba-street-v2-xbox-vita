/* sound.c -- DirectSound replaced by the host mixer
 *
 * Object layout and mix bin handling follow dah2_dsound.c of DestroyAllHumans2-Vita (MIT).
 * This game only plays buffers, no streams. All entries are stdcall.
 */

#include <math.h>
#ifdef __vita__
#include <psp2/kernel/processmgr.h>
#endif
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "recomp_types.h"
#include "mixer.h"

#define ARG(n) MEM32(g_esp + 4 + 4 * (n))
#define RET(args, value) do { g_eax = (uint32_t)(value); g_esp += 4 + 4 * (args); } while (0)
#define VOICE(o) ((int)MEM32((o) + 40) - 1)

// NBA2_SOUND_TRACE=<lines>: the calls that move a buffer
static int trace_left = -1;
#define TRACE(...) do { \
	if (trace_left < 0) \
		trace_left = getenv("NBA2_SOUND_TRACE") ? atoi(getenv("NBA2_SOUND_TRACE")) : 0; \
	if (trace_left > 0) { \
		trace_left--; \
		fprintf(stderr, "[SOUND] %u " __VA_ARGS__); \
	} \
} while (0)
#define NOW now_ms()
static uint32_t now_ms(void) {
#ifdef __vita__
	return (uint32_t)(sceKernelGetProcessTimeWide() / 1000);
#else	// (the desktop build that plays this same sound, tools/train.sh)
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return (uint32_t)(t.tv_sec * 1000 + t.tv_nsec / 1000000);
#endif
}

extern uint32_t xbox_HeapAlloc(uint32_t size, uint32_t alignment);

// Offsets: 4 references, 28 data, 32 size, 40 voice + 1, 64 the volume of each speaker
static uint32_t new_object(void) {
	uint32_t o = xbox_HeapAlloc(96, 16);
	memset((void *)XBOX_PTR(o), 0, 96);
	MEM32(o + 4) = 1;
	return o;
}

static float gain(int32_t volume) {
	return volume >= 0 ? 1.0f : volume <= -10000 ? 0.0f : powf(10.0f, volume / 2000.0f);
}

// The volume of each speaker's bin is kept in the object: front, centre, low, rear
static void set_mix_bins(uint32_t o, uint32_t bins, int all) {
	if (!o || VOICE(o) < 0 || !bins || MEM32(bins) > 16)
		return;
	const uint32_t pairs = MEM32(bins + 4), count = pairs ? MEM32(bins) : 0;
	if (all)
		for (uint32_t i = 0; i < 6; i++)
			MEM32(o + 64 + 4 * i) = (uint32_t)-10000;
	int speakers = 0;
	for (uint32_t i = 0; i < count; i++)
		if (MEM32(pairs + 8 * i) < 6) {
			MEM32(o + 64 + 4 * MEM32(pairs + 8 * i)) = MEM32(pairs + 8 * i + 4);
			speakers = 1;
		}
	if (!speakers)
		return;
	const float centre = 0.707f * gain(MEM32(o + 72));
	const float l = gain(MEM32(o + 64)) + gain(MEM32(o + 80)) + centre, r = gain(MEM32(o + 68)) + gain(MEM32(o + 84)) + centre;
	dah2_voice_mix2d(VOICE(o), l > 1.0f ? 1.0f : l, r > 1.0f ? 1.0f : r);
}

static uint32_t create_buffer(uint32_t desc) {
	uint32_t o = new_object();
	uint32_t bytes = MEM32(desc + 8), wfx = MEM32(desc + 12);
	int voice = wfx ? dah2_voice_new(0, MEM16(wfx), MEM16(wfx + 2), MEM32(wfx + 4), MEM16(wfx + 14), MEM16(wfx + 12)) : -1;
	static int shown;
	if (shown++ < 4 || voice < 0 || MEM16(wfx) != 0x69)
		fprintf(stderr, "[SOUND] buffer %08X voice %d format %X channels %d rate %u bytes %u flags %X\n", o, voice,
			wfx ? MEM16(wfx) : 0, wfx ? MEM16(wfx + 2) : 0, wfx ? MEM32(wfx + 4) : 0, bytes, MEM32(desc + 4));
	MEM32(o + 40) = voice + 1;
	set_mix_bins(o, MEM32(desc + 16), 1);
	if (bytes) {
		uint32_t data = xbox_HeapAlloc(bytes, 32);
		memset((void *)XBOX_PTR(data), 0, bytes);
		MEM32(o + 28) = data;
		MEM32(o + 32) = bytes;
		if (voice >= 0)
			dah2_voice_set_data(voice, (const uint8_t *)XBOX_PTR(data), bytes);
	}
	return o;
}

// The title's own mixer (EA's, the same as FIFA Street's): its six buffers, the ring's length and how far past the cursor it writes, in frames
#define RING_BUFFER 0x002ED178
#define RING_LENGTH 0x002ED1A8
#define RING_LEAD   0x002ED1AC
#define RING_LEAST  1536

// DirectSoundCreate(guid, out, unknown)
void sub_0021D75E(void) {
	MEM32(ARG(1)) = new_object();
	dah2_audio_start();
	RET(3, 0);
}

// DirectSoundCreateBuffer(desc, out)
void sub_0021D7A5(void) {
	MEM32(ARG(1)) = create_buffer(ARG(0));
	RET(2, 0);
}

// IDirectSound_CreateSoundBuffer(this, desc, out, unknown)
void sub_0021D594(void) {
	if (ARG(2) == RING_BUFFER) {	// (the first of the six; the game allocates, hands over and clears each by the size it keeps in ebx)
		MEM32(RING_LENGTH) *= 3;
		g_ebx *= 3;
	}
	MEM32(ARG(2)) = create_buffer(ARG(1));
	RET(4, 0);
}

// IDirectSound_Release
void sub_0021C1FE(void) {
	RET(1, 0);
}

// IDirectSoundBuffer_Release
void sub_0021C214(void) {
	uint32_t o = ARG(0);
	if (o && MEM32(o + 4) && !--MEM32(o + 4) && VOICE(o) >= 0) {
		dah2_voice_free(VOICE(o));
		MEM32(o + 40) = 0;
	}
	RET(1, o ? MEM32(o + 4) : 0);
}

// IDirectSound_DownloadEffectsImage(this, image, size, location, out). 32 effect maps over a scratch block
void sub_0021CA6E(void) {
	static uint32_t desc;
	if (!desc) {
		uint32_t scratch = xbox_HeapAlloc(0x10000, 16);
		memset((void *)XBOX_PTR(scratch), 0, 0x10000);
		desc = xbox_HeapAlloc(8 + 32 * 32, 16);
		MEM32(desc) = 32;
		MEM32(desc + 4) = 0x10000;
		for (uint32_t i = 0; i < 32 * 8; i++)
			MEM32(desc + 8 + 4 * i) = i & 1 ? 0x1000 : scratch;
	}
	if (ARG(4))
		MEM32(ARG(4)) = desc;
	RET(5, 0);
}

// IDirectSound_SetI3DL2Listener(this, listener, apply) and IDirectSoundBuffer_SetFilter(this, filter): accepted and ignored
void sub_0021D310(void) { RET(3, 0); }
void sub_0021CAB1(void) { RET(2, 0); }

// IDirectSoundBuffer_SetMixBins: only these from now on. SetMixBinVolumes: the others stay as they were
void sub_0021CACD(void) { set_mix_bins(ARG(0), ARG(1), 1); RET(2, 0); }
void sub_0021CAE9(void) { set_mix_bins(ARG(0), ARG(1), 0); RET(2, 0); }

// IDirectSoundBuffer_SetVolume(this, volume)
void sub_0021CA95(void) {
	if (ARG(0) && VOICE(ARG(0)) >= 0)
		dah2_voice_volume(VOICE(ARG(0)), (int32_t)ARG(1));
	RET(2, 0);
}

// IDirectSoundBuffer_Play(this, reserved, reserved, flags)
void sub_0021CB05(void) {
	TRACE("play %d flags %X\n", NOW, VOICE(ARG(0)), ARG(3));
	uint32_t o = ARG(0), flags = ARG(3);
	if (o && VOICE(o) >= 0)
		dah2_voice_play(VOICE(o), flags & 1, (flags & 2) != 0);
	RET(4, 0);
}

static void stop(uint32_t o) {
	TRACE("stop %d\n", NOW, o ? VOICE(o) : -1);
	if (o && VOICE(o) >= 0)
		dah2_voice_stop(VOICE(o));
}

// IDirectSoundBuffer_Stop(this)
void sub_0021CB29(void) { stop(ARG(0)); RET(1, 0); }

// IDirectSoundBuffer_SetLoopRegion(this, start, bytes)
void sub_0021CB41(void) {
	TRACE("loop %d from %u bytes %u\n", NOW, VOICE(ARG(0)), ARG(1), ARG(2));
	if (ARG(0) && VOICE(ARG(0)) >= 0)
		dah2_voice_loop(VOICE(ARG(0)), ARG(1), ARG(2));
	RET(3, 0);
}

// IDirectSoundBuffer_GetStatus(this, out): 1 playing, 4 looping
void sub_0021CB61(void) {
	int state = ARG(0) && VOICE(ARG(0)) >= 0 ? dah2_voice_playing(VOICE(ARG(0))) : 0;
	if (ARG(1))
		MEM32(ARG(1)) = state == 3 ? 5 : state;
	RET(2, 0);
}

// From FIFA Street. The title's mixer kept a ring of 50 ms written 20 ms past the play cursor. When its thread comes back later than
// that, what is heard is the ring's old sound: a click at each end. The ring is three times as long, and the lead grows as soon as the
// thread is late; it keeps to what the last 15 to 30 s asked for, and then comes down slowly, so that the match's sounds are not held
// back for nothing. NBA2_SOUND_LEAD=<frames> fixes it
static void ring_lead(uint32_t cursor) {
	static int fixed = -1;
	static uint32_t last, before, start, late, longest, calls, since, need_now, need_past;
	if (fixed < 0)
		fixed = getenv("NBA2_SOUND_LEAD") ? atoi(getenv("NBA2_SOUND_LEAD")) : 0;
	const uint32_t most = MEM32(RING_LENGTH) - 336, now = NOW, gap = last ? now - last : 0;
	uint32_t lead = MEM32(RING_LEAD);
	last = now;
	// What the next grain reads has to be there as well: 11 ms more than the wait
	const uint32_t need = (gap + 11) * 48;
	if (gap > longest)
		longest = gap;
	late += need > lead;
	// (not what a load does: over 100 ms is not remembered, the bounces would sound late)
	if (now - since > 15000) {
		need_past = now - since > 30000 ? 0 : need_now;
		need_now = 0;
		since = now;
	}
	if (need > need_now && need <= 100 * 48)
		need_now = need;
	const uint32_t kept = need_now > need_past ? need_now : need_past, least = kept + 240 > RING_LEAST ? (kept + 240) & ~15u : RING_LEAST;
	if (fixed)
		lead = fixed;
	else if (need > lead)
		lead = (need + 240) & ~15u;
	else if (lead > least && cursor != before && !(++calls & 15))	// (only with the cursor ahead: the end never goes back)
		lead -= 16;
	before = cursor;
	if (lead < RING_LEAST && !fixed)
		lead = RING_LEAST;
	MEM32(RING_LEAD) = lead < most ? lead : most;
	if (now - start > 10000) {
		if (late)
			fprintf(stderr, "[SOUND] refilled too late %u times in 10 s (longest wait %u ms); now %u ms ahead\n", late, longest, lead / 48);
		start = now;
		late = longest = 0;
	}
}

// IDirectSoundBuffer_GetCurrentPosition(this, play, write)
void sub_0021CB7D(void) {
	uint32_t cursor = ARG(0) && VOICE(ARG(0)) >= 0 ? dah2_voice_get_cursor(VOICE(ARG(0))) : 0;
	if (ARG(0) == MEM32(RING_BUFFER))
		ring_lead(cursor);
	TRACE("cursor %d %u\n", NOW, ARG(0) ? VOICE(ARG(0)) : -1, cursor);
	if (ARG(1))
		MEM32(ARG(1)) = cursor;
	if (ARG(2))
		MEM32(ARG(2)) = cursor;
	RET(3, 0);
}

// IDirectSoundBuffer_SetCurrentPosition(this, offset)
void sub_0021CB9D(void) {
	TRACE("seek %d to %u\n", NOW, VOICE(ARG(0)), ARG(1));
	if (ARG(0) && VOICE(ARG(0)) >= 0)
		dah2_voice_set_cursor(VOICE(ARG(0)), ARG(1));
	RET(2, 0);
}

// IDirectSoundBuffer_SetFrequency(this, hertz)
void sub_0021CE94(void) {
	TRACE("frequency %d %u\n", NOW, VOICE(ARG(0)), ARG(1));
	if (ARG(0) && VOICE(ARG(0)) >= 0)
		dah2_voice_frequency(VOICE(ARG(0)), ARG(1));
	RET(2, 0);
}

// IDirectSoundBuffer_SetBufferData(this, data, bytes)
void sub_0021D330(void) {
	TRACE("data %d %08X bytes %u\n", NOW, VOICE(ARG(0)), ARG(1), ARG(2));
	uint32_t o = ARG(0), data = ARG(1), bytes = ARG(2);
	if (o) {
		MEM32(o + 28) = data;
		MEM32(o + 32) = bytes;
		if (VOICE(o) >= 0)
			dah2_voice_set_data(VOICE(o), data ? (const uint8_t *)XBOX_PTR(data) : NULL, data ? bytes : 0);
	}
	RET(3, 0);
}
