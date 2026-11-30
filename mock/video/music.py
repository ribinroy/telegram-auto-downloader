#!/usr/bin/env python3
"""
Original music for the DownLee demo video (the LumenPlay demo anthem, transposed up a tone), synthesized from scratch with numpy
(no samples, no downloaded or licensed material).

"Lumen (anthem)": a pop-punk arena anthem, 120 BPM (1 bar = 2.0 s), C minor -> E-flat major,
on the shared grid in timeline.py, so every cut, title arrival and screen landing hits the beat.
  - big drums: heavy kick, a huge snare in its own big room reverb, gang claps, floor stomps, toms
  - synthesized distorted power-chord guitars, double-tracked left / right: palm-muted 8ths in
    the verses, open ringing chords in the choruses
  - a punchy picked bass, a soaring saturated lead hook (octave-doubled at the peak)
  - a "whoa-oh" gang-chant choir: detuned saw voices through moving vowel formants (no words)
  - every title-led section: a full open-chord hit + crash on the title's downbeat, the band
    chokes on beat 3.5 under a tom / snare fill and a whoosh, then a crash + boom as the screen
    lands on the next downbeat (bigger on chorus landings)
  - riser, reverse crash and impacts into the logo drop and the end card; glue compression,
    soft clip, peaks at -1 dBFS

Chords:  verse   Cm - Ab - Eb - Bb      (i - VI - III - VII), palm-muted
         chorus  Ab - Bb - Cm - Eb      (VI - VII - i - III), open
         section turnarounds on Fm - Bb; the end card lands on E-flat major.

Arc (bars of 2.0 s): 0 count-in (stomp, stomp, clap) | 1-4 Smooth: verse | 5-8 One app: chorus,
whoa-oh | 9-10 logo drop: half-time stomp, the hook | 11-16 Sign-in: verse | 17-20 Subtitles:
chorus | 21-23 Versions: verse | 24-27 Library: chorus | 28-32 Control: peak chorus, hook in
octaves | 33-36 Screensaver: half-time stomp, whoa-oh, build, half-beat drop | 37- end card.

    python3 music.py OUT.wav [--seconds S] [--stems]   (--stems: print per-section stem levels)
"""
import sys
import wave

import numpy as np

import timeline as grid

SR = 44100
BPM = grid.BPM
BEAT = grid.BEAT
BAR = grid.BAR
SECONDS = float(sys.argv[sys.argv.index("--seconds") + 1]) if "--seconds" in sys.argv else grid.TOTAL
N = int(SECONDS * SR)
rng = np.random.default_rng(11)
END = grid.END
LIFT_BARS = set(grid.TITLED)  # title-led intro bars


def T(bar, beat=0.0):
    return bar * BAR + beat * BEAT


TRANSPOSE = 2  # D minor -> F major: the DownLee cut of the anthem (LumenPlay's sits in C minor)


def midi(m):
    return 440.0 * 2 ** ((m + TRANSPOSE - 69) / 12)


# per bar: section style
STYLE = {}


def style_range(a, b, name):
    for x in range(a, b):
        STYLE[x] = name


style_range(0, 1, "count")
style_range(grid.LAGGY, grid.SERVERS, "verse")
style_range(grid.SERVERS, grid.BRAND, "chorus")
style_range(grid.BRAND, grid.SIGNIN, "stomp")
style_range(grid.SIGNIN, grid.SUBS, "verse")
style_range(grid.SUBS, grid.DETAILS, "chorus")
style_range(grid.DETAILS, grid.LIBRARY, "verse")
style_range(grid.LIBRARY, grid.CONTROL, "chorus")
style_range(grid.CONTROL, grid.SNOOZE, "peak")
style_range(grid.SNOOZE, grid.END, "stomp")


def style(b):
    return STYLE.get(b, "end")


# ------------------------------------------------------------------ harmony

CH = {  # guitar power-chord root, bass root
    "Cm": (48, 36), "Ab": (44, 32), "Eb": (51, 39), "Bb": (46, 34), "Fm": (41, 29), "Eb_lo": (39, 27),
}
VERSE = ["Cm", "Ab", "Eb", "Bb"]
CHORUS = ["Ab", "Bb", "Cm", "Eb"]
PROG = {0: [(0, "Cm")]}


def fill(start, end, cyc, turn=((0, "Fm"), (2, "Bb"))):
    for i, b in enumerate(range(start, end)):
        PROG[b] = list(turn) if (b == end - 1 and end - start > 3) else [(0, cyc[i % 4])]


fill(grid.LAGGY, grid.SERVERS, VERSE)
fill(grid.SERVERS, grid.BRAND, CHORUS)
PROG[grid.BRAND], PROG[grid.BRAND + 1] = [(0, "Ab")], [(0, "Bb")]
fill(grid.SIGNIN, grid.SUBS, VERSE)
fill(grid.SUBS, grid.DETAILS, CHORUS)
fill(grid.DETAILS, grid.LIBRARY, ["Cm", "Ab", "Bb", "Bb"])
fill(grid.LIBRARY, grid.CONTROL, CHORUS)
fill(grid.CONTROL, grid.SNOOZE, CHORUS)
fill(grid.SNOOZE, grid.END, ["Ab", "Bb", "Cm", "Bb"], ((0, "Ab"), (2, "Bb")))


def chords_in(b):
    """[(t_start, dur, chord)] for bar b."""
    seq = PROG.get(b, [(0, "Eb")])
    out = []
    for i, (beat, c) in enumerate(seq):
        nxt = seq[i + 1][0] if i + 1 < len(seq) else 4
        out.append((T(b, beat), (nxt - beat) * BEAT, c))
    return out


def chord_at(b, beat):
    seq = PROG.get(b, [(0, "Eb")])
    return [c for bt, c in seq if bt <= beat + 1e-6][-1]


# the hook (original): two 2-bar phrases over the chorus, (beat, beats, midi)
H1 = [(0, .5, 72), (.5, .5, 75), (1, 1.5, 77), (2.5, .5, 75), (3, 1, 72),            # Ab
      (4, 1.5, 74), (5.5, .5, 72), (6, 2, 70)]                                       # Bb
H2 = [(0, .5, 72), (.5, .5, 75), (1, 1.5, 79), (2.5, .5, 77), (3, 1, 75),            # Cm
      (4, 1, 79), (5, .5, 77), (5.5, .5, 75), (6, 2, 75)]                            # Eb
H_END = [(0, .5, 72), (.5, .5, 75), (1, 1.5, 77), (2.5, .5, 79), (3, 1, 82),         # -> Bb
         (4, 1.5, 79), (5.5, .5, 77), (6, 1, 75), (7, 1, 74)]
RESOLVE = [(0, 6, 75)]
# whoa-oh chant: per 2 bars (beat, beats, syllable, midi); sung in unison + an octave below
WHOA_A = [(0, 1.5, "whoa", 72), (1.5, .5, "oh", 70), (2, 2, "oh", 68),
          (4, 1.5, "whoa", 74), (5.5, .5, "oh", 72), (6, 2, "oh", 70)]
WHOA_B = [(0, 1.5, "whoa", 75), (1.5, .5, "oh", 74), (2, 2, "oh", 72),
          (4, 1.5, "whoa", 70), (5.5, .5, "oh", 72), (6, 2, "oh", 75)]


# ------------------------------------------------------------------ DSP helpers

def place(buf, sig, t, gain=1.0):
    i = int(round(t * SR))
    if i >= len(buf) or gain == 0:
        return
    if i < 0:
        sig, i = sig[-i:], 0
    j = min(len(buf), i + len(sig))
    buf[i:j] += sig[:j - i] * gain


def nfft(n):
    return 1 << int(np.ceil(np.log2(max(2, n))))


def fft_filter(x, lo=None, hi=None, k=2):
    """Zero-phase Butterworth-shaped high/low/band-pass via FFT."""
    n = nfft(len(x))
    X = np.fft.rfft(x, n)
    f = np.fft.rfftfreq(n, 1 / SR) + 1e-6
    g = np.ones_like(f)
    if lo:
        g /= np.sqrt(1 + (lo / f) ** (2 * k))
    if hi:
        g /= np.sqrt(1 + (f / hi) ** (2 * k))
    return np.fft.irfft(X * g, n)[:len(x)]


def fft_conv(a, b):
    n = nfft(len(a) + len(b))
    return np.fft.irfft(np.fft.rfft(a, n) * np.fft.rfft(b, n), n)[:len(a) + len(b) - 1]


def tv_filter(x, gain_fn, frame=2048, hop=512):
    """Time-varying zero-phase filter (STFT overlap-add). gain_fn(freqs[None], times[:, None])."""
    pad = np.concatenate([np.zeros(frame), x, np.zeros(frame)])
    win = np.hanning(frame + 1)[:-1]
    out = np.zeros(len(pad))
    freqs = np.fft.rfftfreq(frame, 1 / SR)[None, :] + 1e-6
    starts = np.arange(0, len(pad) - frame, hop)
    for c0 in range(0, len(starts), 512):  # chunks of frames to bound memory
        st = starts[c0:c0 + 512]
        frames = np.lib.stride_tricks.sliding_window_view(pad, frame)[st] * win
        times = ((st + frame / 2 - frame) / SR)[:, None]
        spec = np.fft.rfft(frames, axis=1) * gain_fn(freqs, times)
        rec = np.fft.irfft(spec, frame, axis=1)
        for k, s in enumerate(st):
            out[s:s + frame] += rec[k]
    return out[frame:frame + len(x)] / 2.0  # Hann at hop/4 sums to 2


def lp_gain(cut, k=2):
    return lambda f, t: 1 / np.sqrt(1 + (f / cut(t)) ** (2 * k))


def adsr(n, a, d, s, rel_at, r):
    """Vectorized ADSR: attack a, decay d to level s, release r starting at sample rel_at."""
    t = np.arange(n) / SR
    e = np.where(t < a, t / max(a, 1e-4), s + (1 - s) * np.exp(-(t - a) / max(d, 1e-4)))
    tr = t - rel_at / SR
    e = e * np.where(tr > 0, np.exp(-np.maximum(tr, 0) / max(r, 1e-4) * 4.6), 1)
    return e


TL = 4096
_tabs = {}


def table(nh, tilt=1.0):
    key = (nh, tilt)
    if key not in _tabs:
        x = np.arange(TL) / TL
        h = np.arange(1, nh + 1)[:, None]
        tab = (np.sin(2 * np.pi * h * x) / h ** tilt).sum(0)
        _tabs[key] = tab / np.max(np.abs(tab))
    return _tabs[key]


def wt(freq, n, fmax, tilt=1.0, ph0=0.0, nh_cap=60, limit=12000.0):
    """Band-limited wavetable oscillator; freq is a scalar or an array of length n."""
    nh = int(max(1, min(nh_cap, limit // max(fmax, 1.0))))
    if np.isscalar(freq):
        ph = ph0 + freq * np.arange(n) / SR
    else:
        ph = ph0 + np.cumsum(freq) / SR
    return table(nh, tilt)[((ph % 1.0) * TL).astype(np.int64) & (TL - 1)]


# ------------------------------------------------------------------ instruments

def lead_phrase(notes, t0, dur_beats, octave=0):
    """Continuous soft-synth line with portamento; notes = [(beat, beats, midi)]. Returns signal."""
    n = int((dur_beats * BEAT + 1.2) * SR)
    t = np.arange(n) / SR
    pitch = np.full(n, np.nan)
    amp = np.zeros(n)
    for beat, ln, m in notes:
        i0 = int(beat * BEAT * SR)
        nl = int(ln * BEAT * SR * 0.94)
        tail = int(0.35 * SR)
        pitch[i0:] = m + 12 * octave
        e = adsr(nl + tail, 0.012, 0.35, 0.72, nl, 0.18)
        seg = amp[i0:i0 + nl + tail]
        amp[i0:i0 + nl + tail] = np.maximum(seg, e[:len(seg)])
    first = notes[0][2] + 12 * octave
    pitch = np.where(np.isnan(pitch), first, pitch)
    # portamento: smooth the pitch curve with a short one-sided exponential kernel
    kn = int(0.035 * SR)
    ker = np.exp(-np.arange(kn) / (kn / 4))
    ker /= ker.sum()
    sm = fft_conv(np.concatenate([np.full(kn, pitch[0]), pitch]), ker)[kn:kn + n]
    # delayed vibrato per note
    vib = 0.12 * np.sin(2 * np.pi * 5.4 * t) * np.clip((t % (BEAT * 2)) / 0.5 - 0.3, 0, 1)
    f = 440.0 * 2 ** ((sm + vib + TRANSPOSE - 69) / 12)
    fmax = midi(max(m for _, _, m in notes) + 12 * octave)
    s = (0.55 * wt(f * 1.003, n, fmax, 1.15, 0.0, limit=6000)
         + 0.55 * wt(f * 0.997, n, fmax, 1.15, 0.37, limit=6000)
         + 0.35 * wt(f * 0.5, n, fmax, 2.0, 0.1, nh_cap=6)       # soft square-ish body an octave down
         + 0.25 * np.sin(2 * np.pi * np.cumsum(f) / SR))
    return s * amp


def bell(f, dur=2.5):
    n = int((dur + 0.5) * SR)
    t = np.arange(n) / SR
    mod = np.sin(2 * np.pi * f * 3.5 * t) * 1.8 * np.exp(-t * 3.0)
    return np.sin(2 * np.pi * f * t + mod) * np.exp(-t * 1.5) * np.minimum(1, t / 0.002)


def bass_note(m, dur, glide_from=None):
    n = int((dur + 0.15) * SR)
    t = np.arange(n) / SR
    f0 = midi(m)
    f = np.full(n, f0) if glide_from is None else f0 * 2 ** ((glide_from - m) / 12 * np.exp(-t * 40))
    sub = np.sin(2 * np.pi * np.cumsum(f) / SR)
    saw = wt(f, n, f0 * 1.2, 1.0, 0.0, limit=1400)
    env = adsr(n, 0.004, 0.25, 0.75, int(dur * SR), 0.08)
    return np.tanh((sub + 0.45 * saw) * 1.3) * env


def kick():
    """Punchy: fast pitch drop, a hard click and a little drive."""
    n = int(0.42 * SR)
    t = np.arange(n) / SR
    f = 46 + 170 * np.exp(-t * 38) + 90 * np.exp(-t * 260)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 8.5)
    click = fft_filter(rng.normal(0, 1, n), 1800, 9000) * np.exp(-t * 320) * 0.9
    return np.tanh((body + click) * 2.4) / np.tanh(2.4)


def snare():
    n = int(0.32 * SR)
    t = np.arange(n) / SR
    tone = (np.sin(2 * np.pi * (200 + 60 * np.exp(-t * 60)) * t) + 0.5 * np.sin(2 * np.pi * 340 * t)) * np.exp(-t * 24)
    noise = fft_filter(rng.normal(0, 1, n), 1500, 10000) * np.exp(-t * 15)
    return np.tanh((0.7 * tone + 1.0 * noise) * 1.5)


def clap():
    n = int(0.4 * SR)
    t = np.arange(n) / SR
    noise = fft_filter(rng.normal(0, 1, n), 900, 4500)
    e = sum(np.exp(-np.maximum(t - d, 0) * 120) * (t >= d) for d in (0.0, 0.011, 0.022))
    e = e * 0.6 + (t >= 0.03) * np.exp(-np.maximum(t - 0.03, 0) * 14)
    return noise * e


def hat(length=0.05, decay=70):
    n = int(length * SR * 3)
    t = np.arange(n) / SR
    return fft_filter(rng.normal(0, 1, n), 7000, None, 3) * np.exp(-t * decay)


def crash(dur=2.6):
    n = int(dur * SR)
    t = np.arange(n) / SR
    noise = fft_filter(rng.normal(0, 1, n), 3500, 14000)
    metal = sum(np.sign(np.sin(2 * np.pi * fr * t)) for fr in (527, 811, 1043, 1399, 1747)) / 5
    metal = fft_filter(metal, 3000, 12000)
    return (noise + 0.5 * metal) * np.exp(-t * 2.2) * np.minimum(1, t / 0.003)


def riser(dur):
    n = int(dur * SR)
    noise = rng.normal(0, 1, n)

    def g(f, tt):
        u = np.clip(tt / dur, 0, 1)
        c = 300 * (9000 / 300) ** u
        return np.exp(-np.log(f / c) ** 2 / 0.5)

    s = tv_filter(noise, g)
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * np.cumsum(220 * 2 ** (2.5 * t / dur)) / SR) * 0.15
    return (s * 1.6 + tone) * (t / dur) ** 2.2


def impact():
    n = int(3.5 * SR)
    t = np.arange(n) / SR
    f = 30 + 70 * np.exp(-t * 7)
    boom = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 1.4)
    noise = fft_filter(rng.normal(0, 1, n), None, 1800) * np.exp(-t * 3) * 0.5
    return np.tanh((boom + noise) * 1.4)




def whoosh(dur):
    """Band-passed noise sweeping up (the screen zoom-in), swelling to the landing."""
    n = int(dur * SR)
    t = np.arange(n) / SR

    def g(f, tt):
        u = np.clip(tt / dur, 0, 1)
        c = 600 * (8000 / 600) ** u
        return np.exp(-np.log(f / c) ** 2 / 0.35)

    s = tv_filter(rng.normal(0, 1, n), g, frame=1024, hop=256)
    return s * (t / dur) ** 1.6 * np.minimum(1, (dur - t) / 0.01 + 0.0)


def boom():
    """Short low hit for the screen landing."""
    n = int(1.2 * SR)
    t = np.arange(n) / SR
    f = 38 + 80 * np.exp(-t * 14)
    return np.tanh(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 3.2) * 1.6)




def power_chord(root, dur, muted=False, cents=0.0, drive=7.0):
    """A distorted power chord (root, fifth, octave). Palm-muted: dark, short and chuggy;
    open: bright and ringing. The distortion sits after the pick envelope, like a real amp."""
    ring = 0.06 if muted else 0.35
    n = int((dur + ring) * SR)
    t = np.arange(n) / SR
    notes = (root, root + 7) if muted else (root, root + 7, root + 12)
    x = np.zeros(n)
    for k, m in enumerate(notes):
        f = midi(m) * 2 ** (cents / 1200)
        fv = f * (1 + 0.0015 * np.sin(2 * np.pi * (4.5 + k) * t + rng.uniform(0, 6.3)))
        x += wt(fv, n, f * 1.01, 1.0, rng.uniform(0, 1), limit=1600 if muted else 6000)
    pick = fft_filter(rng.normal(0, 1, n), 1500, 6000) * np.exp(-t * 120) * 0.6
    if muted:
        env = np.exp(-t * 16) * np.minimum(1, t / 0.002)
    else:
        env = (0.55 + 0.45 * np.exp(-t * 3)) * np.exp(-t * 0.25) * np.minimum(1, t / 0.003)
    y = np.tanh(drive * (x / len(notes) + pick) * env)
    rel = np.where(t > dur, np.exp(-(t - dur) * (60 if muted else 14)), 1)
    return y * rel * (1.25 if muted else 1.0)


def stomp():
    """A floor stomp: a low thud plus a dull wooden knock."""
    n = int(0.5 * SR)
    t = np.arange(n) / SR
    thud = np.sin(2 * np.pi * np.cumsum(52 + 70 * np.exp(-t * 35)) / SR) * np.exp(-t * 10)
    knock = fft_filter(rng.normal(0, 1, n), 120, 1100) * np.exp(-t * 22) * 0.7
    return np.tanh((thud + knock) * 1.8)


def gang_clap():
    """Several clappers a few ms apart."""
    out = np.zeros(int(0.45 * SR))
    for k in range(5):
        c = clap()
        d = int(rng.uniform(0, 0.012) * SR)
        out[d:d + len(c)] += c[:len(out) - d] * rng.uniform(0.6, 1.0)
    return out / 3


def tom(f0):
    n = int(0.6 * SR)
    t = np.arange(n) / SR
    body = np.sin(2 * np.pi * np.cumsum(f0 * (1 + 0.6 * np.exp(-t * 25))) / SR) * np.exp(-t * 6)
    hit = fft_filter(rng.normal(0, 1, n), 300, 3000) * np.exp(-t * 40) * 0.3
    return np.tanh((body + hit) * 1.5)


VOWELS = {  # formants (Hz, gain): a broad gang-vocal approximation
    "u": [(320, 1.0), (800, 0.35), (2300, 0.08)],
    "o": [(520, 1.0), (880, 0.7), (2500, 0.12)],
    "a": [(720, 1.0), (1150, 0.75), (2550, 0.18)],
}


def choir(m, dur, syl):
    """One chant syllable from a crowd: detuned saw voices (unison + an octave below) through
    moving vowel formants. "whoa" glides u -> o -> a-ish; "oh" holds o."""
    n = int((dur + 0.4) * SR)
    t = np.arange(n) / SR
    src = np.zeros(n)
    for v in range(8):
        mm = m - (12 if v >= 5 else 0)
        f = midi(mm) * 2 ** (rng.uniform(-14, 14) / 1200)
        fv = f * (1 + 0.005 * np.sin(2 * np.pi * rng.uniform(4.6, 5.8) * t + rng.uniform(0, 6.3)))
        d = int(rng.uniform(0, 0.03) * SR)  # not everyone comes in together
        src[d:] += wt(fv, n, f * 1.01, 1.0, rng.uniform(0, 1), limit=7000)[:n - d]
    env = adsr(n, 0.06, 0.4, 0.85, int(dur * SR), 0.25)
    path = ["u", "o", "a"] if syl == "whoa" else ["o", "o", "o"]

    def g(f, tt):
        u = np.clip(tt / 0.22, 0, 2)  # 0..1: first -> second vowel, 1..2: second -> third
        out = 0.015
        for k in range(3):
            (F0, a0), (F1, a1), (F2, a2) = (VOWELS[path[0]][k], VOWELS[path[1]][k], VOWELS[path[2]][k])
            Fc = np.where(u < 1, F0 + (F1 - F0) * u, F1 + (F2 - F1) * (u - 1) * 0.5)
            a = np.where(u < 1, a0 + (a1 - a0) * u, a1 + (a2 - a1) * (u - 1) * 0.5)
            bw = 0.11 * Fc + 50
            out = out + a * np.exp(-((f - Fc) / bw) ** 2)
        return out

    return tv_filter(src * env, g, frame=1024, hop=256)


# ------------------------------------------------------------------ arrangement

def stem():
    return np.zeros(N)


gtrL, gtrR = stem(), stem()
lead, leadhi, choirL, choirR = stem(), stem(), stem(), stem()
bass, kickbus, snarebus, perc, hats, fx = stem(), stem(), stem(), stem(), stem(), stem()
send = stem()  # general reverb send
duck = np.ones(N)

K, SN, CR = kick(), snare(), crash()
GC, ST, HC, HO = gang_clap(), stomp(), hat(), hat(0.25, 13)
TOMS = [tom(f) for f in (180, 140, 105, 80)]


def kick_at(t, g, depth=0.4):
    place(kickbus, K, t, g)
    i = int(t * SR)
    dn = int(0.3 * SR)
    if 0 <= i and i + dn < N:
        d = 1 - depth * np.exp(-np.arange(dn) / SR * 13)
        duck[i:i + dn] = np.minimum(duck[i:i + dn], d)


def snare_at(t, g):
    place(snarebus, SN, t, g)


# --- guitars
for b in range(0, END):
    st = style(b)
    lift = b in LIFT_BARS
    for t0, dur, c in chords_in(b):
        root = CH[c][0]
        b0 = (t0 - T(b)) / BEAT
        if lift and b0 == 0:
            # title downbeat: one big open hit, choked on beat 2.5 for the fill
            for side, cents, dt in ((gtrL, -7, 0.0), (gtrR, 6, 0.009)):
                place(side, power_chord(root, BEAT * 2.4, cents=cents), t0 + dt, 0.9)
            continue
        if lift:
            continue
        if st in ("verse",):
            for k in range(int(round(dur / BEAT * 2))):
                acc = 1.0 if k % 2 == 0 else 0.8
                for side, cents, dt in ((gtrL, -7, 0.0), (gtrR, 6, 0.007)):
                    place(side, power_chord(root, BEAT * 0.42, muted=True, cents=cents), t0 + k * BEAT / 2 + dt,
                          acc * rng.uniform(0.92, 1.0))
        elif st in ("chorus", "peak", "stomp"):
            # open chord, re-struck on the "and" of 2 for push
            for side, cents, dt in ((gtrL, -7, 0.0), (gtrR, 6, 0.009)):
                if dur > BEAT * 2.5:
                    place(side, power_chord(root, BEAT * 1.45, cents=cents), t0 + dt, 0.9)
                    place(side, power_chord(root, dur - BEAT * 1.5, cents=cents), t0 + BEAT * 1.5 + dt, 0.8)
                else:
                    place(side, power_chord(root, dur * 0.97, cents=cents), t0 + dt, 0.9)
# count-in: one muted chug on the last 8th, the band comes in with the first title
for side, cents, dt in ((gtrL, -7, 0.0), (gtrR, 6, 0.007)):
    place(side, power_chord(48, BEAT * 0.4, muted=True, cents=cents), T(0, 3.5) + dt, 0.9)
# end card: the final open chord rings
for side, cents, dt in ((gtrL, -7, 0.0), (gtrR, 6, 0.012)):
    place(side, power_chord(39, SECONDS - T(END), cents=cents, drive=5.0), T(END) + dt, 1.0)
    place(side, power_chord(51, SECONDS - T(END), cents=cents, drive=5.0), T(END) + dt, 0.6)

# --- bass: picked 8ths on the root (octave pops in choruses), sustained in the stomps
for b in range(1, END):
    st = style(b)
    lift = b in LIFT_BARS
    for t0, dur, c in chords_in(b):
        r = CH[c][1]
        b0 = (t0 - T(b)) / BEAT
        for k in range(int(round(dur / BEAT * 2))):
            beat = b0 + k / 2
            if lift and beat >= 2.5:
                break
            if st == "stomp" and k % 4:
                continue
            m = r + (12 if st in ("chorus", "peak") and k % 4 == 3 else 0)
            ln = BEAT * (1.8 if st == "stomp" else 0.42)
            place(bass, bass_note(m, ln), T(b, beat), 0.12 if k % 2 == 0 else 0.1)
place(bass, bass_note(27, SECONDS - T(END)), T(END), 0.2)

# --- drums
for b in range(0, END):
    st = style(b)
    lift = b in LIFT_BARS
    if st == "count":  # stomp, stomp, clap ... stomp
        for beat, what in ((0, ST), (1, ST), (2, GC), (3, ST)):
            place(perc, what, T(b, beat), 0.5)
        continue
    for beat in range(4):
        t = T(b, beat)
        if lift and beat >= 3:
            continue
        if b == END - 1 and beat == 3:
            continue  # half-beat drop before the end card
        if st == "verse":
            if beat in (0, 2):
                kick_at(t, 0.34)
            if beat == 1:
                kick_at(T(b, 1.5), 0.24)
            if beat in (1, 3):
                snare_at(t, 0.36)
            for s8 in (0, 0.5):
                place(hats, HC, T(b, beat + s8), 0.11 if s8 == 0 else 0.07)
        elif st in ("chorus", "peak"):
            kick_at(t, 0.36)
            if beat in (1, 3):
                snare_at(t, 0.4)
                place(perc, GC, t, 0.22)
            place(hats, HO, T(b, beat + .5), 0.09 if st == "chorus" else 0.11)
            place(hats, HC, t, 0.06)
        elif st == "stomp":  # half-time: kick 1 (+ the "and" of 2), huge snare on 3, stomps
            if beat == 0:
                kick_at(t, 0.4, 0.5)
            if beat == 1:
                kick_at(T(b, 1.5), 0.3, 0.3)
            if beat == 2:
                snare_at(t, 0.5)
                place(perc, GC, t, 0.3)
            if beat in (0, 1):
                place(perc, ST, t, 0.35)
            place(hats, HC, T(b, beat), 0.08)
            place(hats, HC, T(b, beat + .5), 0.05)
    if st in ("chorus", "peak") and (b - min(x for x in STYLE if STYLE[x] == st)) % 2 == 0:
        place(hats, CR, T(b), 0.13)

# title-led sections: hit on the title, fill + whoosh, crash + boom on the landing
for b in grid.TITLED:
    big = b in grid.CHAPTERS
    kick_at(T(b), 0.4, 0.5)
    place(hats, CR, T(b), 0.16)
    place(send, CR, T(b), 0.03)
    snare_at(T(b, 1), 0.3)
    for k in range(6):  # 16th fill over beats 2.5..4: snare, then down the toms
        tt = T(b, 2.5 + k / 4)
        if k < 2:
            snare_at(tt, 0.18 + 0.05 * k)
        else:
            place(perc, TOMS[k - 2], tt, 0.32 + 0.04 * k)
    place(fx, whoosh(BEAT * 1.5), T(b, 2.5), 0.10 if big else 0.07)
    place(hats, CR, T(b + 1), 0.2 if big else 0.14)
    place(send, CR, T(b + 1), 0.04)
    place(fx, boom(), T(b + 1), 0.26 if big else 0.16)

# into the logo drop and the end card: snare build, riser, reverse crash, impact
for target in (grid.BRAND, END):
    for k in range(8):
        snare_at(T(target - 1, k / 2), 0.08 + 0.02 * k)
    for k in range(8):
        snare_at(T(target - 1, 2 + k / 4), 0.2 + 0.03 * k)
rc = crash(2.0)[::-1] * np.linspace(0, 1, int(2.0 * SR)) ** 2
for target, g in ((grid.BRAND, 0.32), (END, 0.34)):
    place(fx, riser(BAR), T(target) - BAR, 0.14)
    place(fx, rc, T(target) - 2.0, 0.12)
    place(fx, impact(), T(target), g)
    place(hats, crash(4.0), T(target), 0.2)
    place(send, crash(4.0), T(target), 0.05)
    kick_at(T(target), 0.45, 0.6)
    place(perc, GC, T(target), 0.3)


# --- lead hook
def put_lead(notes, b, beats, gain, octave_double=0.0):
    s = np.tanh(2.2 * lead_phrase(notes, T(b), beats)) / np.tanh(2.2)  # saturated, singing
    place(lead, s, T(b), gain)
    if octave_double:
        s2 = np.tanh(2.0 * lead_phrase(notes, T(b), beats, octave=1)) / np.tanh(2.0)
        place(leadhi, s2, T(b), octave_double)


# music only: the hook carries each chorus, starting as the screen lands (a section's 2nd bar)
put_lead(H1, grid.BRAND, 8, 0.14)                     # the logo drop
put_lead(H1, grid.SUBS + 1, 8, 0.13)
put_lead(H2, grid.LIBRARY + 1, 8, 0.13)
put_lead(H1, grid.CONTROL + 1, 8, 0.14, 0.06)         # peak: octaves
put_lead(H2, grid.CONTROL + 3, 8, 0.14, 0.06)
put_lead(H_END, END - 2, 8, 0.14, 0.06)
put_lead(RESOLVE, END, 6, 0.13, 0.06)

# --- whoa-oh chant
def put_choir(phrase, b, gain):
    for beat, ln, syl, m in phrase:
        s = choir(m, ln * BEAT * 0.95, syl)
        pan = rng.uniform(-0.25, 0.25)
        place(choirL, s, T(b, beat), gain * (1 - pan))
        place(choirR, s, T(b, beat) + 0.006, gain * (1 + pan))


put_choir([(0, 3, "whoa", 72)], 0, 0.05)                       # count-in swell
put_choir(WHOA_A, grid.SERVERS + 1, 0.065)                     # chorus 1: the chant answers the question
put_choir(WHOA_A, grid.BRAND, 0.06)                             # logo drop, under the hook
put_choir(WHOA_B[:3], grid.SUBS + 3, 0.065)                    # each chorus: hook, then the chant
put_choir(WHOA_B[:3], grid.LIBRARY + 3, 0.065)
put_choir(WHOA_A[:3], grid.SNOOZE + 1, 0.07)                   # half-time stomp
put_choir([(0, 6, "whoa", 75), (6, 12, "oh", 79)], END, 0.07)   # end card

# ------------------------------------------------------------------ processing + mix

t_all = np.arange(N) / SR

# guitars: amp cabinet (no fizz, no mud), a small mid push
for g in (gtrL, gtrR):
    g[:] = fft_filter(g, 85, 5200, 3) + 0.35 * fft_filter(g, 700, 2200, 1)
bass = np.tanh(1.6 * fft_filter(bass, 35, 2800))
hats = fft_filter(hats, 400, None)
choirL = fft_filter(choirL, 150, 7000)
choirR = fft_filter(choirR, 150, 7000)

# ping-pong delay on the lead (dotted 8th), darkened
dly = int(BEAT * 0.75 * SR)
leadsum = lead + leadhi
echoL, echoR = np.zeros(N), np.zeros(N)
for e in range(1, 4):
    sh = e * dly
    (echoL if e % 2 else echoR)[sh:] += leadsum[:-sh] * 0.32 ** e
echoL = fft_filter(echoL, 300, 3500)
echoR = fft_filter(echoR, 300, 3500)

# light side-chain from the kick
for x in (gtrL, gtrR, choirL, choirR):
    x *= 0.6 + 0.4 * duck
bass *= 0.4 + 0.6 * duck


def ir(seconds, seed, bright=7000):
    r = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    hi = fft_filter(r.normal(0, 1, n), 200, bright) * np.exp(-t * 6.9 / (seconds * 0.45))
    lo = fft_filter(r.normal(0, 1, n), 150, 2200) * np.exp(-t * 6.9 / seconds)
    h = (0.6 * hi + lo) * np.minimum(1, t / 0.012)
    h = np.concatenate([np.zeros(int(0.02 * SR)), h])
    return h / np.sqrt(np.sum(h ** 2))


# the snare's big room (arena), and a general plate for everything else
roomL = fft_conv(snarebus + 0.4 * perc, ir(1.6, 21, 9000))[:N]
roomR = fft_conv(snarebus + 0.4 * perc, ir(1.6, 22, 9000))[:N]
send += 0.3 * (choirL + choirR) * 0.5 + 0.25 * leadsum + 0.08 * (gtrL + gtrR) * 0.5 + 0.3 * fx
wetL = fft_conv(send, ir(2.2, 11))[:N]
wetR = fft_conv(send, ir(2.2, 12))[:N]

G, CHO, LD = 0.2, 2.4, 1.3
L = G * gtrL + CHO * choirL + LD * (lead + 0.8 * leadhi) + echoL + bass + kickbus + snarebus + perc + hats + fx \
    + 0.55 * roomL + 0.5 * wetL
R = G * gtrR + CHO * choirR + LD * (lead + 0.8 * leadhi) + echoR + bass + kickbus + snarebus + perc + hats + fx \
    + 0.55 * roomR + 0.5 * wetR

SEC = [(0, 1), (grid.LAGGY, grid.SERVERS), (grid.SERVERS, grid.BRAND), (grid.BRAND, grid.SIGNIN),
       (grid.SIGNIN, grid.SUBS), (grid.CONTROL, grid.SNOOZE), (grid.SNOOZE, END), (END, END + 3)]
if "--stems" in sys.argv:
    def _db(a, t0, t1):
        a = a[int(t0 * SR):int(t1 * SR)]
        return 20 * np.log10(np.sqrt(np.mean(a ** 2)) + 1e-9)
    print("bars    ", " ".join(f"{s0:>3d}-{s1:<3d}" for s0, s1 in SEC))
    for name, a in (("guitar", G * gtrL), ("choir", CHO * choirL), ("lead", LD * lead), ("echo", echoL),
                    ("bass", bass), ("kick", kickbus), ("snare", snarebus), ("perc", perc), ("hats", hats),
                    ("fx", fx), ("room", 0.55 * roomL), ("wet", 0.5 * wetL)):
        print(f"{name:8s}", " ".join(f"{_db(a, T(s0), T(s1)):7.1f}" for s0, s1 in SEC))
mix = np.stack([L, R], 1)
mix -= mix.mean(0)
mix[:, 0] = fft_filter(mix[:, 0], 28, None)
mix[:, 1] = fft_filter(mix[:, 1], 28, None)

# glue compression (RMS detector, smoothed gain)
win = int(0.03 * SR)
pw = np.max(mix ** 2, axis=1)
cs = np.concatenate([[0], np.cumsum(pw)])
rms = np.sqrt(np.maximum((cs[win:] - cs[:-win]) / win, 1e-12))
rms = np.concatenate([np.full(win // 2, rms[0]), rms, np.full(N - len(rms) - win // 2, rms[-1])])
thr = np.percentile(rms[int(T(grid.SERVERS) * SR):int(T(END) * SR)], 80)
gain = np.minimum(1.0, (thr / rms) ** 0.45)
gw = int(0.06 * SR)
cg = np.concatenate([[0], np.cumsum(gain)])
gain = np.concatenate([np.full(gw // 2, gain[0]), (cg[gw:] - cg[:-gw]) / gw, np.full(N - (len(cg) - gw) - gw // 2, gain[-1])])
mix *= gain[:N, None]

# fades: short fade in; the end card rings out to silence
fi = int(0.05 * SR)
mix[:fi] *= np.linspace(0, 1, fi)[:, None]
fo_start = min(T(END) + 4.0, SECONDS - 1.0)
fo = np.clip((t_all - fo_start) / (SECONDS - fo_start), 0, 1)
mix *= ((1 - fo) ** 2)[:, None]

# soft clip, then normalize peaks to -1 dBFS
mix /= np.max(np.abs(mix))
mix = np.tanh(mix * 2.0) / np.tanh(2.0)
mix *= 10 ** (-1 / 20) / np.max(np.abs(mix))

out = sys.argv[1]
with wave.open(out, "wb") as w:
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes(np.round(mix * 32767).astype(np.int16).tobytes())
print(out, f"{SECONDS:.1f}s")
