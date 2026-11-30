#!/bin/sh
# Render downlee-demo.mp4 (+ the README's animated downlee-demo.webp) from recorded takes.
# Needs: python3 with numpy + Pillow (compose/music), the project venv's Playwright (text layers,
# recordings), ffmpeg with libx264. Intermediates go to $WORK (a temp dir by default).
#
#   ./make_video.sh                 render from takes in $TAKES (default $WORK/takes)
#   RECORD=1 ./make_video.sh        record the takes first (demo server must be running, see README)
#   MUSIC=/path/track.wav ./make_video.sh   your own track instead of music.py
#   ./make_video.sh --preview       960x540 quick check into $WORK
set -e
cd "$(dirname "$0")"
PY="${PY:-python3}"                       # numpy + Pillow
PW="${PW:-../../venv/bin/python}"         # Playwright
WORK="${WORK:-$(mktemp -d -t downlee-video.XXXX)}"
TAKES="${TAKES:-$WORK/takes}"
echo "work dir: $WORK"
[ -n "$RECORD" ] && "$PW" record.py "$TAKES"
"$PW" render_assets.py "$WORK/assets"
if [ -n "$MUSIC" ]; then TRACK="$MUSIC"; else TRACK="$WORK/music.wav"; "$PY" music.py "$TRACK"; fi
OUT=downlee-demo.mp4
[ "$1" = "--preview" ] && OUT="$WORK/downlee-demo-preview.mp4"
"$PY" compose.py "$TAKES" "$WORK/assets" "$TRACK" "$OUT" "$@"
if [ "$1" != "--preview" ]; then
  "$PY" make_webp.py "$OUT" downlee-demo.webp
fi
echo "-> $OUT"
