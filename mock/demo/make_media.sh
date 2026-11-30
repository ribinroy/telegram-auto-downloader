#!/bin/sh
# Invented media for the demo library: procedural clips (ffmpeg lavfi sources),
# no real titles, no downloaded footage. VP9/Opus in WebM/MKV so the open-source
# Chromium that Playwright drives can play them.
#   ./make_media.sh MEDIA_DIR      (the library folder: server.py --media MEDIA_DIR)
set -e
OUT="${1:?media dir}"
V="$OUT/Videos"; M="$OUT/Movies"; S="$OUT/VPS/Harbour Lights S01"
mkdir -p "$V" "$M" "$S" "$OUT/Music" "$OUT/Documents"

clip() { # clip OUT SECONDS VIDEO_FILTERGRAPH [TONE_HZ]
  [ -s "$1" ] && return 0
  ffmpeg -v error -y -f lavfi -i "$3" -f lavfi -i "sine=f=${4:-220}:sample_rate=48000,volume=0.05" \
    -t "$2" -map 0:v -map 1:a -c:v libvpx-vp9 -b:v 2M -deadline realtime -cpu-used 8 -row-mt 1 \
    -c:a libopus -b:a 64k -shortest "$1"
}
G=1920x1080
clip "$V/Aurora Over the Fjords 4K.webm" 24 "gradients=s=$G:c0=0x061a33:c1=0x13c28d:c2=0x6b3fd8:c3=0x0a3d62:nb_colors=4:speed=0.02:type=circular,format=yuv420p" 196
clip "$V/Deep Zoom - Mandelbrot Odyssey.webm" 20 "mandelbrot=s=$G:rate=30:end_scale=0.0005:inner=mincol,format=yuv420p" 262
clip "$V/Neon Garden - Generative Art.webm" 20 "life=s=480x270:mold=12:r=30:ratio=0.12:death_color=#2a0b4a:life_color=#38d0e6,scale=$G:flags=neighbor,format=yuv420p" 330
clip "$V/Sunset Drive (Synthwave Mix).webm" 22 "gradients=s=$G:c0=0xff7a59:c1=0xffb35c:c2=0x9b3fd8:c3=0x1a0b3a:nb_colors=4:speed=0.03:type=spiral,format=yuv420p" 147
clip "$V/Ocean Drift - Ambient Visuals.webm" 22 "gradients=s=$G:c0=0x021b3a:c1=0x0d6e9e:c2=0x38d0e6:c3=0x013040:nb_colors=4:speed=0.015:type=radial,format=yuv420p" 174
clip "$V/Cellular Dreams.webm" 18 "cellauto=s=480x270:rule=110:rate=30:random_fill_ratio=0.4,negate,colorize=hue=200:saturation=0.7,scale=$G:flags=neighbor,format=yuv420p" 294
clip "$V/Nebula Flight 360 VR.webm" 20 "gradients=s=3840x1920:c0=0x05021a:c1=0x6b3fd8:c2=0xff6fa0:c3=0x10a0c0:nb_colors=4:speed=0.02:type=radial,format=yuv420p" 110
clip "$M/The Glass Harbour (2024) 2160p.mkv" 30 "gradients=s=$G:c0=0x0b0f2a:c1=0xd98b3a:c2=0x3a6bd8:c3=0x120a20:nb_colors=4:speed=0.01:type=linear,format=yuv420p" 98
clip "$M/Paper Lanterns (2022) 1080p.mkv" 30 "gradients=s=$G:c0=0x1a0a05:c1=0xffb35c:c2=0x6b1f3a:c3=0x0a0a1a:nb_colors=4:speed=0.012:type=circular,format=yuv420p" 123
for e in 01 02 03 04 05 06; do
  clip "$S/Harbour Lights S01E$e.mkv" 10 "gradients=s=1280x720:c0=0x0a1a3a:c1=0x38d0e6:c2=0x1fd1a0:c3=0x0a0a20:nb_colors=4:speed=0.0$e:type=radial,format=yuv420p" 1$e
done
# sidecar subtitles for the player
cat > "$M/The Glass Harbour (2024) 2160p.en.srt" <<'SRT'
1
00:00:01,000 --> 00:00:05,000
The tide brings it all home.

2
00:00:06,000 --> 00:00:10,000
Even the lost lights.

3
00:00:11,000 --> 00:00:16,000
The harbour is waking up.
SRT
cp "$M/The Glass Harbour (2024) 2160p.en.srt" "$M/The Glass Harbour (2024) 2160p.de.srt"
# a few non-video files so folders look lived-in
printf 'Harbour Lights - season notes\n\nEpisodes 1-6 pulled from the seedbox.\n' > "$S/README.txt"
for i in 1 2 3; do ffmpeg -v error -y -f lavfi -i "sine=f=$((200+i*90)):d=8" "$OUT/Music/Late Night Session - Track 0$i.opus"; done
printf 'Invoice #2048\nSeedbox renewal - 12 months\n' > "$OUT/Documents/seedbox-renewal.txt"
# movies look like movies on disk: extend to a realistic size (sparse - costs no space)
truncate -s 21474836480 "$M/The Glass Harbour (2024) 2160p.mkv"
truncate -s 9126805504 "$M/Paper Lanterns (2022) 1080p.mkv"
echo "media -> $OUT"
