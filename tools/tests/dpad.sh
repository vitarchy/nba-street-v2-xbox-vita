#!/bin/bash
# dpad.sh -- The d-pad in the main menu of the desktop build, with overlapping presses. One picture after each step, from "Play It"
# Usage: dpad.sh <name> <ms:buttons:hold>...   (ms from the menu being up; "shot" times are the pictures: s1500)   -> work/tmp/dpad-<name>.png
P=$(cd "$(dirname "$0")/../.." && pwd); N=$1; shift
export SESSION_DIR=$P/work/tmp/dpad-$N; export SAVE=$SESSION_DIR/save; S=$P/tools/session.sh
rm -rf "$SESSION_DIR"; mkdir -p "$SAVE"
"$S" start 80 RECOMP_PRESENT_DUMP_EVERY=6
i=0; until grep -aq xlp0005.nfx "$SESSION_DIR/log" || [ $i -gt 45 ]; do "$S" press start; i=$((i + 1)); done
sleep 3
# The pad's own clock, from the log: a line may carry more steps with their own times
echo back:20 >> "$SESSION_DIR/pad"; sleep 0.4
T=$(grep -a 'live "back' "$SESSION_DIR/log" | tail -1 | sed 's/.*t=\([0-9]*\).*/\1/'); START=$(date +%s%3N); T=$((T + 1500)); START=$((START + 1100))
L=back:20; for s in "$@"; do case $s in s*) ;; *) L="$L,$((T + ${s%%:*})):${s#*:}" ;; esac; done
echo "$L" >> "$SESSION_DIR/pad"
for s in "$@"; do case $s in s*) w=$((START + ${s#s} - $(date +%s%3N))); [ $w -gt 0 ] && sleep "$(printf %d.%03d $((w / 1000)) $((w % 1000)))"; "$S" shot "$SESSION_DIR/$(printf %06d "${s#s}").png" > /dev/null ;; esac; done
"$S" stop
magick montage "$SESSION_DIR"/0*.png -crop 260x260+290+90 +repage -tile 6x -geometry 200x200+3+3 "$P/work/tmp/dpad-$N.png"
rm -f "$SESSION_DIR"/fb*
