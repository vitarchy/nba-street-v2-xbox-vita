/* Promo recorder: while the file RECOMP_REC exists, every presented picture goes to an ffmpeg of its own.
 * Its first line is the path of the clip. Ring of 90 pictures; a full ring makes the game wait, never drop. */
#include <pthread.h>
#define FX_N 90
static uint8_t *fx_buf[FX_N]; static volatile unsigned fx_in, fx_out, fx_count; static volatile int fx_open;
static pthread_mutex_t fx_m = PTHREAD_MUTEX_INITIALIZER; static pthread_cond_t fx_c = PTHREAD_COND_INITIALIZER;
static size_t fx_size; static FILE *fx_p;
static void *fx_writer(void *a) {
    for (;;) {
        pthread_mutex_lock(&fx_m);
        while (fx_in == fx_out) pthread_cond_wait(&fx_c, &fx_m);
        pthread_mutex_unlock(&fx_m);
        fwrite(fx_buf[fx_out % FX_N], 1, fx_size, fx_p);
        pthread_mutex_lock(&fx_m); fx_out++; pthread_cond_broadcast(&fx_c); pthread_mutex_unlock(&fx_m);
    }
    return NULL;
}
static void rec_flip(int w, int h, unsigned frame) {
    static const char *on = (const char *)-1; static int thread, waits; static uint64_t last; 
    if (on == (const char *)-1) on = getenv("RECOMP_REC");
    if (!on) return;
    if ((frame & 7) == 0) {
        FILE *f = fopen(on, "r"); char out[400] = "", cmd[1200];
        if (f) { if (fscanf(f, "%399s", out) != 1) out[0] = 0; fclose(f); }
        if (out[0] && !fx_open) {
            const char *enc = getenv("RECOMP_REC_ENC");
            fx_size = (size_t)w * h * 3;
            for (int i = 0; i < FX_N; i++) if (!fx_buf[i]) fx_buf[i] = malloc(fx_size);
            snprintf(cmd, sizeof cmd, "LD_PRELOAD= exec ffmpeg -nostdin -v error -y -f rawvideo -pix_fmt rgb24 -s %dx%d -r 60 -i /dev/fd/3 -vf vflip %s '%s' 3<&0 </dev/null", w, h,
                     enc ? enc : "-c:v libx264 -threads 3 -preset veryfast -crf 19 -g 30 -pix_fmt yuv420p", out);
            fx_p = popen(cmd, "w"); fx_open = fx_p != NULL; fx_count = 0; waits = 0; last = 0;
            fprintf(stderr, "[REC] start %s at frame %u\n", out, frame);
        } else if (!f && fx_open) {
            pthread_mutex_lock(&fx_m); while (fx_in != fx_out) pthread_cond_wait(&fx_c, &fx_m); pthread_mutex_unlock(&fx_m);
            pclose(fx_p); fx_open = 0;
            fprintf(stderr, "[REC] stop after %u pictures, %d waits\n", fx_count, waits);
        }
        if (!thread) { pthread_t t; thread = 1; pthread_create(&t, NULL, fx_writer, NULL); }
    }
    if (!fx_open) return;
    const uint64_t now = gpu_now_us();
    pthread_mutex_lock(&fx_m);
    if (fx_in - fx_out >= FX_N) waits++;
    while (fx_in - fx_out >= FX_N) pthread_cond_wait(&fx_c, &fx_m);
    pthread_mutex_unlock(&fx_m);
    glPixelStorei(GL_PACK_ALIGNMENT, 1);
    glReadPixels(0, 0, w, h, GL_RGB, GL_UNSIGNED_BYTE, fx_buf[fx_in % FX_N]);
    pthread_mutex_lock(&fx_m); fx_in++; pthread_cond_broadcast(&fx_c); pthread_mutex_unlock(&fx_m);
    if (last && now - last > 25000) fprintf(stderr, "[REC] %u late %u us\n", fx_count, (unsigned)(now - last));
    last = now;
    if (fx_count % 60 == 0) fprintf(stderr, "[REC] %u\n", fx_count);
    fx_count++;
}
