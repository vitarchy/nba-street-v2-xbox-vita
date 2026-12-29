/* without_native.c -- What a port's own versions of the game's functions give the rest: this one has none yet, and these are the neutral values */
#include <stdint.h>
#include <stdlib.h>
#include <psp2/apputil.h>
#include <psp2/system_param.h>

int g_nba2_box_wanted, g_nba2_ahead, g_nba2_cull, g_nba2_skin;
void nba2_box_draw(uint32_t indices, uint32_t count) { (void)indices; (void)count; }
void nba2_hang_state(void) {}
uint32_t g_nba2_pieces, g_nba2_pieces_out, g_nba2_skin_wait_us, g_nba2_skin_game_us, g_nba2_skin_jobs, g_nba2_skin_wrong, skin_spins;

// The game's own Direct3D runs: no command of ours in its lists
int d3d_index_ref, d3d_const_merge;

// The console's language, as XGetLanguage says it. The European disc has English (1) and French (4). NBA2_LANG=<n> fixes it
int xbox_language(void) {
	static int language;
	if (!language) {
		const char *e = getenv("NBA2_LANG");
		int own = -1;
		SceAppUtilInitParam init = { 0 };
		SceAppUtilBootParam boot = { 0 };
		sceAppUtilInit(&init, &boot);
		sceAppUtilSystemParamGetInt(SCE_SYSTEM_PARAM_ID_LANG, &own);
		language = e ? atoi(e) : own == SCE_SYSTEM_PARAM_LANG_FRENCH ? 4 : 1;
	}
	return language;
}
