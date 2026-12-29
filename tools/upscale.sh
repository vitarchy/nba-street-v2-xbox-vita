#!/bin/sh
# upscale.sh -- A folder of PNG through an upscaling model, one run at a time (several agents and ports share the graphics chip, and the lock)
# Usage: upscale.sh <in folder> <out folder> [model, 4xLSDIRCompactC3] [tile, 128 at most]. Always x4. On the AMD, the main chip since 19 Dec
# The model leaves whole tiles black now and then, and says nothing: each picture is compared with its original, in 8x8 blocks,
# and made again with smaller tiles. Ends with 1, and the names, if some are still wrong
A=$HOME/Applications/realesrgan
IN=$(realpath "$1") || exit 1
mkdir -p "$2" && OUT=$(realpath "$2") || exit 1
MODEL=${3:-4xLSDIRCompactC3}
# Bigger tiles kept the chip busy for so long that the kernel reset it (three times on 25 Dec), and it draws the desktop too
TILE=${4:-128}; [ "$TILE" -le 128 ] && [ "$TILE" -ge 32 ] || TILE=128
# With several sessions at work the PC ran out of memory that day: wait for 3 GB, five minutes at most
for i in $(seq 60); do
	[ "$(awk '/MemAvailable/ {print int($2 / 1024)}' /proc/meminfo)" -gt 3000 ] && break
	sleep 5
done
run() {	# <in> <out> <tile>
	VK_DRIVER_FILES=/usr/share/vulkan/icd.d/radeon_icd.json flock "${XDG_RUNTIME_DIR:-/tmp}/shrek2-upscale.lock" \
		"$A/realesrgan-ncnn-vulkan" -i "$1" -o "$2" -n "$MODEL" -m "$A/models" -s 4 -t "$3" -f png
}
wrong() {	# <name>: whether some block is far from the original's
	[ -s "$OUT/$1" ] || return 0
	magick \( "$IN/$1" -alpha off -colorspace sRGB -type TrueColor -scale '8x8!' \) \( "$OUT/$1" -alpha off -colorspace sRGB -type TrueColor -scale '8x8!' \) \
		-compose difference -composite -format '%[fx:maxima>0.12?1:0]' info: | grep -q 1
}
run "$IN" "$OUT" "$TILE" || exit 1
T=$(mktemp -d); trap 'rm -r "$T"' EXIT
for tile in 96 64 0; do
	rm -rf "$T/in"; mkdir "$T/in"
	for f in "$IN"/*.png; do
		n=${f##*/}
		if wrong "$n"; then cp "$f" "$T/in/$n"; fi
	done
	bad=$(ls "$T/in")
	[ -n "$bad" ] || exit 0
	[ $tile = 0 ] && break
	echo "upscale.sh: made again with tiles of $tile:" $bad >&2
	run "$T/in" "$OUT" $tile > /dev/null 2>&1
done
echo "upscale.sh: STILL WRONG:" $bad >&2
exit 1
