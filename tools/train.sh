#!/bin/bash
# train.sh -- Plays the desktop build that counts every branch and makes the profile for the Vita build (as in FIFA Street 2 and Shrek 2)
#
# Usage: train.sh gen|build        the code the Vita runs, for the desktop, in work/build-train
#        train.sh run <n> [V=x]    one game: menus, a match, and PLAY seconds (60) in it with every button. Several at once: different <n>
#        train.sh merge            vita/pgo/nbastreetv2.profdata; then PGO=1 vita.sh build
#        train.sh calls <n> <addr>...   how many times each function ran in that game
#        train.sh clean            deletes work/build-train
{
P="$(cd "$(dirname "$0")/.." && pwd)"
V="$P/vita"; B="$P/work/build-train"; S="$P/tools/session.sh"
mkdir -p "$B"
case "$1" in
gen) nice python3 "$P/tools/train/gen.py" "$V/tools" "$V/gen" "$B/gen" && rm -f "$B/gen/recomp_types.h" ;;
build)
	cmake -S "$P/tools/train" -B "$B/build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=clang -DVITA="$V" -DGENERATED_DIR="$B/gen" > /dev/null &&
		nice ninja -C "$B/build" -j"${JOBS:-4}" nbastreetv2-train > "$B/ninja.log" 2>&1 || { grep -E 'error|undefined' "$B/ninja.log" | head -20; exit 1; } ;;
run)
	n=$2; shift 2
	export SESSION_DIR="$B/run$n" SAVE="$B/run$n/save" GAME="$B/build/nbastreetv2-train" LLVM_PROFILE_FILE="$B/raw/run$n-%p%c.profraw" SDL_AUDIODRIVER=dummy
	rm -rf "$B/run$n" "$B/raw/run$n"-*; mkdir -p "$SAVE" "$B/raw"
	LIFE=$((${PLAY:-60} + 150)) "$P/tools/play.sh" 1 "$@" &
	wait $!
	# (the game ends by itself after LIFE seconds, play.sh: menus and PLAY have to fit)
	end=$(($(date +%s) + ${PLAY:-60}))
	while [ "$(date +%s)" -lt "$end" ] && pgrep -P "$(cat "$SESSION_DIR/pid")" > /dev/null; do "$S" press lup:900 a lright:900 x b lleft:900 rt+a y ldown:600 lt+x a+x rright:300; done
	"$S" shot "$SESSION_DIR/end.png" > /dev/null; "$S" stop
	# A game that stopped halfway counts nothing but its waits
	echo "run$n: up to picture $(ls -t "$SESSION_DIR"/fb*.ppm | head -1 | sed 's/.*_f0*//; s/.ppm//')" ;;
merge)
	mkdir -p "$V/pgo"
	# Left out: the header's one-liners, which would hide what is hot
	llvm-profdata merge --sparse --no-function=':(xbox_hostaddr|recomp_shim|recomp_fp_top_ptr|recomp_fpcw_ptr|XMM_.*|MMX_.*)$' -o "$V/pgo/nbastreetv2.profdata" "$B"/raw/*.profraw ;;
calls)
	n=$2; shift 2
	llvm-profdata merge --sparse -o "$B/run$n.profdata" "$B"/raw/run"$n"-*.profraw
	for a in "$@"; do printf '%s %s\n' "$a" "$(llvm-profdata show --counts --function="sub_00$a" "$B/run$n.profdata" | grep -m1 'Function count')"; done ;;
clean) rm -rf "$B" ;;
*) sed -n '2,9p' "$0" | sed 's/^# \?//' ;;
esac
exit
}
