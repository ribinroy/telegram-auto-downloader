"""
The demo's shared timeline: the music (music.py) and the picture (compose.py) both sit on this grid.

120 BPM, 4/4: one beat = 0.5 s, one bar = 2.0 s. Every section starts on a bar line.
A title-led section spends its first bar (INTRO) on the question: the title shows big in the
centre (downbeat), the screen zooms in from beat 3.5 and lands on the next downbeat.
"""
BPM = 120
BEAT = 60 / BPM          # 0.5 s
BAR = BEAT * 4           # 2.0 s

# section starts, in bars
# (the names are the grid's slots, shared with music.py; the DownLee chapter in each is noted)
COUNT_IN = 0             # one bar: stomp-stomp-clap count-in over drifting screens
LAGGY = 1                # 01 Everything      - one live list
SERVERS = 6              # 02 Links           - paste a URL, pick the quality
BRAND = 10                # logo drop: "Meet DownLee"
SIGNIN = 12              # 03 Seedbox         - torrents on the VPS, pulled home
SUBS = 19                # 04 Queue           - limits, drag to reorder
DETAILS = 25             # 05 Renaming        - clean names before the first byte
LIBRARY = 28             # 06 Files           - the server's disks, contact sheets
CONTROL = 34             # 07 Player          - stream, subtitles, details, VR
SNOOZE = 39              # 08 Insight         - analytics, speed tests
END = 43                 # end card
END_BARS = 5
TOTAL_BARS = END + END_BARS
TOTAL = TOTAL_BARS * BAR            # 96.0 s

# title-led sections (each opens with its question in the centre for one bar)
TITLED = [LAGGY, SERVERS, SIGNIN, SUBS, DETAILS, LIBRARY, CONTROL, SNOOZE]
CHAPTERS = [LAGGY, SERVERS, SUBS, LIBRARY, CONTROL]   # chorus landings get the bigger hits

INTRO = BAR             # title-led intro length (s)
ZOOM_AT = 2.5 * BEAT    # the screen starts zooming in (s into the intro, an 8th-note offbeat)


def t(bar, beat=0.0):
    return bar * BAR + beat * BEAT
