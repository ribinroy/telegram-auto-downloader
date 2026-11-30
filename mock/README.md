# DownLee demo: mock data, screenshots and the product video

Everything here runs the **real** DownLee web app on **invented** data, so screenshots and the
demo video never show a real library, account, seedbox or address.

```
mock/
|- demo/
|  |- make_media.sh   # procedural videos, subtitles and files for the demo library (ffmpeg)
|  |- server.py       # the real WebApp on a seeded SQLite db + a fake seedbox / torrent clients / yt-dlp
|  '- shoot.py        # screenshots of the running demo (and the shared Playwright login)
'- video/
   |- downlee-demo.mp4   # the video: 1920x1080, 30 fps, 84 s, music, no voice-over
   |- downlee-demo.webp  # animated preview for the README (800 px, 10 fps, silent)
   |- make_video.sh      # one-shot render (optionally records the takes first)
   |- record.py          # screen recordings ("takes") of the demo server, one per chapter
   |- compose.py         # numpy/Pillow compositor -> ffmpeg
   |- make_webp.py       # the README's animated preview, from the mp4
   |- timeline.py        # the shared 120 BPM grid (picture and music)
   |- music.py           # the synthesized soundtrack
   |- render_assets.py   # caption text layers (headless Chromium)
   |- scenes/text.html   # every caption: questions, answers, brand and end card
   '- assets/            # Manrope (SIL Open Font License)
```

## 1. Run the demo

```sh
mock/demo/make_media.sh /tmp/media                       # ~5 min once: the library's files
./venv/bin/python mock/demo/server.py /tmp/downlee-demo --fresh --media /tmp/media
# -> http://127.0.0.1:4499   sign in: demo / demo-password-1
```

`server.py` sets `DATABASE_URL`, `DOWNLOAD_DIR` and `SCREENSHOTS_DIR` to the demo folders **before**
`backend.config` is imported (the same rule as `tests/conftest.py`), so the real database and
downloads are never touched. It starts only the Flask app: no Telegram, yt-dlp, SFTP, watchdog,
queue runner or torrent watcher. In their place:

- **A seeded library**: ~160 downloads across Telegram, YouTube, Vimeo and the VPS over six weeks
  (for analytics), ten finished ones with real files, thumbnails and metadata, three running, four
  waiting in the queue and one stopped. Plus source folders, watched folders, rename rules, both
  torrent clients' settings and a speed-test history.
- **A live ticker** that moves running downloads forward every second and emits the same Socket.IO
  events the real handlers do (`download:progress`, `download:status`, `stats`, `queue:changed`).
  Finished ones make room and the next waiting one starts. `POST /demo/reset` puts the live part
  back where it began (each recorded take calls it).
- **A fake outside world**, patched at its boundary: a seedbox (`FakeSFTP` over an invented tree)
  and its usage probe, Transmission and qBittorrent (`torrent_list` / `torrent_details` / actions),
  yt-dlp's `check_url` (a made-up 4K video with formats from 8K to audio-only), and the
  explorer's mount list (only the demo folders, never the host's disks).

`--media` is the folder the UI shows as the download location, so a short path reads better in
screenshots than a temp dir. `--fresh` drops the demo database and its thumbnails.

All titles, people, hosts (`seedbox.example.net`, `tracker.example.org`) and IPs (documentation
ranges) are made up. The "films" are ffmpeg's `gradients`, `mandelbrot`, `life` and `cellauto`
sources; movies are extended to a realistic size with sparse `truncate`, which costs no disk.

## 2. Screenshots

```sh
./venv/bin/python mock/demo/shoot.py OUT_DIR                   # the main pages
./venv/bin/python mock/demo/shoot.py OUT_DIR /files=explorer   # route=name pairs
```

1440×810 CSS px at a 4/3 scale (1920×1080 images). Any API answer ≥ 400 is printed, because an
error toast in a screenshot is a bad screenshot. The README's screenshots in `screenshots/` were
taken this way, with a few interactions (open the add-URL dialog, a torrent's details, the queue,
the player) scripted the same way as the takes.

## 3. The video

```sh
cd mock/video
RECORD=1 PY=/path/to/python-with-numpy-and-pillow ./make_video.sh   # record + render (~10 min)
./make_video.sh --preview                                           # 960x540 check
MUSIC=/path/to/track.wav ./make_video.sh                            # your own music
```

Needs the demo server running (for `RECORD=1`), the project venv's Playwright, a Python with
numpy + Pillow for the compositor, music and WebP preview, and ffmpeg with libx264.

**Takes** (`record.py`): each chapter is a scripted session in headless Chromium, recorded with
the DevTools screencast (every painted frame + its timestamp; frames arrive at CSS-pixel size).
Headless Chromium draws no mouse pointer, so a page script paints one, with a ripple on each
click, and the pointer glides in real time so the viewer can follow it.

**Structure** (`compose.py`, the same question → answer form as the LumenPlay demo): each
chapter opens with a question big in the centre. On beat 3½ the framed app screen zooms in while
the question shrinks into its caption, and the answer fades in under it. Inside a chapter the
recording plays at real speed. Shots cross-fade on the beat grid and may push in (`crop` /
`crop_from`) on a dialog or a menu. The 360° drag was recorded slower than real time (software
WebGL) and plays at 3×.

| Time | Chapter | Question → answer | Take |
|---|---|---|---|
| 0–2 | count-in over drifting screens | | |
| 2–10 | 01 Everything | "Downloads all over the place?" → one live list | `downloads` |
| 10–18 | 02 Links | "Just paste a link?" → pick the quality | `addurl` |
| 18–22 | logo drop | "The self-hosted download manager for your home server." | |
| 22–34 | 03 Seedbox | "Torrents on a seedbox?" → both clients, files home in a click | `seedbox` |
| 34–42 | 04 Queue | "Ten downloads, one uplink?" → limits, drag to reorder | `queue` |
| 42–48 | 05 Renaming | "Messy release names?" → clean before the first byte | `rename` |
| 48–56 | 06 Files | "Where did it all land?" → every disk, contact sheets | `files` |
| 56–66 | 07 Player | "Watch it right here?" → subtitles, details, 180°/360° VR | `player` |
| 66–74 | 08 Insight | "What happened while you were away?" → analytics | `insight` |
| 74–84 | end card: the mark, DownLee, the GitHub URL, tagline | | |

To change copy, edit `QA` / `ASSETS` in `scenes/text.html`. To change timing, edit `timeline.py`
(music and picture both follow it). To change shots, edit `SCENES` in `compose.py`. Check one
moment with `python3 compose.py TAKES ASSETS AUDIO.wav out.png --still 37.5`.

**Music** (`music.py`): an original track synthesized from scratch with numpy, with no samples
and no licensed audio. It is the LumenPlay demo's pop-punk anthem (120 BPM, gang claps, power
chords, a "whoa-oh" chant, hits on every title and landing) transposed up a tone to D minor → F
major, on the same grid. Peaks are normalised to about −1 dBFS after AAC encoding.
