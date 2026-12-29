// host.c -- What the Vita's headers call and the desktop runtime does not have
#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

void recomp_icall_not_code_log(uint32_t va);

void recomp_icall_not_code_site(uint32_t va, uint32_t site, uint32_t esp) {
	recomp_icall_not_code_log(va);
}

// For the console's mixer (vita/src/mixer.c), that plays here too
int xbox_host_thread_start(void *(*fn)(void *), void *arg, int role, size_t stack) {
	pthread_t t;
	(void)role; (void)stack;
	return pthread_create(&t, NULL, fn, arg);
}

// The x87 depth x87.py worked out against the real one, once for each function (-DDEPTHS=ON)
void recomp_x87_wrong(const char *function, int expected, int found) {
	static const char *seen[512];
	static int n;
	for (int i = 0; i < n; i++)
		if (seen[i] == function)
			return;
	if (n < 512)
		seen[n++] = function;
	fprintf(stderr, "[X87] %s: %d expected, %d found\n", function, expected, found);
}
