"""Music bed and sound effects, synthesised here from sine waves and seeded noise (no samples, no downloads).

Everything you hear is made by this file, so there is nothing to license (own work, released CC0 with the video).
Output: 48 kHz stereo float32 numpy array; make_video.py writes it as WAV and ffmpeg loudness-normalises it.
"""
import numpy as np

SR = 48000
RNG = np.random.default_rng(20261201)  # fixed seed: the render is reproducible


def _t(sec):
    return np.arange(int(sec * SR)) / SR


def _env(n, attack=0.005, decay=0.3):
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-t / decay)


def midi(m):
    return 440.0 * 2 ** ((m - 69) / 12)


# ---------------------------------------------------------------- effects
def pop(vol=0.25):
    t = _t(0.09)
    f = 900 + 500 * np.exp(-t / 0.01)
    return vol * np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(len(t), 0.002, 0.03)


def tick(vol=0.12):
    t = _t(0.03)
    return vol * np.sin(2 * np.pi * 2400 * t) * _env(len(t), 0.001, 0.006)


def coin(vol=0.32):
    out = np.zeros(int(0.7 * SR))
    for off, f in ((0.0, 1318.5), (0.075, 1975.5)):
        t = _t(0.6)
        s = (np.sin(2 * np.pi * f * t) + 0.35 * np.sin(2 * np.pi * 2 * f * t)) * _env(len(t), 0.002, 0.18)
        i = int(off * SR)
        out[i:i + len(s)] += s[: len(out) - i]
    return vol * out


def kill(vol=0.55):
    n = int(0.9 * SR)
    t = np.arange(n) / SR
    noise = RNG.standard_normal(n)
    # crude low-pass by moving average, then a fast decay: a hard "cut" hit
    k = 18
    noise = np.convolve(noise, np.ones(k) / k, mode="same") * np.exp(-t / 0.09)
    thud = np.sin(2 * np.pi * (48 + 60 * np.exp(-t / 0.05)) * t) * np.exp(-t / 0.35)
    crush = np.sign(np.sin(2 * np.pi * 110 * t)) * np.exp(-t / 0.05) * 0.25
    return vol * (0.6 * noise + 0.9 * thud + crush)


def stamp(vol=0.5):
    n = int(0.35 * SR)
    t = np.arange(n) / SR
    thud = np.sin(2 * np.pi * (70 + 50 * np.exp(-t / 0.03)) * t) * np.exp(-t / 0.09)
    slap = RNG.standard_normal(n) * np.exp(-t / 0.012) * 0.4
    return vol * (thud + slap)


def doubt(vol=0.22):
    out = np.zeros(int(0.8 * SR))
    for off, m in ((0.0, 76), (0.22, 71)):
        t = _t(0.5)
        f = midi(m)
        tri = 2 / np.pi * np.arcsin(np.sin(2 * np.pi * f * t))
        s = tri * _env(len(t), 0.01, 0.16)
        i = int(off * SR)
        out[i:i + len(s)] += s
    return vol * out


def chime(vol=0.22):
    out = np.zeros(int(1.4 * SR))
    for k, m in enumerate((79, 83, 86, 91)):
        t = _t(1.0)
        s = (np.sin(2 * np.pi * midi(m) * t) + 0.2 * np.sin(2 * np.pi * 2 * midi(m) * t)) * _env(len(t), 0.004, 0.35)
        i = int(k * 0.07 * SR)
        out[i:i + len(s)] += s
    return vol * out


def whoosh(vol=0.10):
    n = int(0.35 * SR)
    t = np.arange(n) / SR
    noise = RNG.standard_normal(n)
    noise = np.convolve(noise, np.ones(6) / 6, mode="same")
    env = np.sin(np.pi * t / t[-1]) ** 2
    return vol * noise * env


SFX = dict(pop=pop, tick=tick, coin=coin, kill=kill, stamp=stamp, doubt=doubt, chime=chime, whoosh=whoosh)


# ---------------------------------------------------------------- music
# 92 BPM, A minor while the problem plays, C major for the guard and the end.
BPM = 92
BEAT = 60 / BPM
MINOR = [(57, 60, 64), (53, 57, 60), (48, 52, 55), (55, 59, 62)]      # Am F C G
MAJOR = [(48, 52, 55), (55, 59, 62), (57, 60, 64), (53, 57, 60)]      # C G Am F


def _pad(chord, sec, vol):
    t = _t(sec)
    s = np.zeros(len(t))
    for m in chord:
        for det in (-0.12, 0.12):
            f = midi(m) * 2 ** (det / 12)
            s += np.sin(2 * np.pi * f * t) + 0.15 * np.sin(2 * np.pi * 2 * f * t)
    env = np.clip(t / 0.35, 0, 1) * np.clip((sec - t) / 0.35, 0, 1)
    return vol * s * env / (len(chord) * 2)


def _pluck(m, vol):
    t = _t(0.45)
    f = midi(m)
    return vol * (np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * 2 * f * t)) * _env(len(t), 0.003, 0.12)


def _kick(vol):
    t = _t(0.3)
    return vol * np.sin(2 * np.pi * (45 + 70 * np.exp(-t / 0.03)) * t) * np.exp(-t / 0.12)


def music(total, sections):
    """sections: list of (start, end, mode, energy) with mode 'minor'|'major'|'silent', energy 0..3."""
    out = np.zeros(int((total + 2) * SR))

    def add(sig, at):
        i = int(at * SR)
        if i >= len(out):
            return
        j = min(len(out), i + len(sig))
        out[i:j] += sig[: j - i]

    bar = 4 * BEAT
    for (a, b, mode, energy) in sections:
        if mode == "silent":
            continue
        prog = MINOR if mode == "minor" else MAJOR
        k = 0
        t0 = a
        while t0 < b - 0.05:
            chord = prog[k % 4]
            dur = min(bar, b - t0)
            add(_pad(chord, dur + 0.3, 0.10), t0)
            if energy >= 1:   # arpeggio, eighth notes
                for e in range(int(dur / (BEAT / 2))):
                    m = chord[e % 3] + 12 + (12 if (energy >= 3 and e % 4 == 3) else 0)
                    add(_pluck(m, 0.05 + 0.01 * energy), t0 + e * BEAT / 2)
            if energy >= 2:   # soft pulse on every beat
                for e in range(int(dur / BEAT)):
                    add(_kick(0.16), t0 + e * BEAT)
            if energy >= 1:   # bass note on the bar
                add(_pluck(chord[0] - 12, 0.09), t0)
            t0 += bar
            k += 1
    return out[: int(total * SR)]


def mix(total, sections, events):
    """events: list of (time_sec, sfx_name). Returns stereo float32 (n, 2)."""
    m = music(total, sections)
    fx = np.zeros_like(m)
    for at, name in events:
        s = SFX[name]()
        i = int(at * SR)
        if i >= len(fx):
            continue
        j = min(len(fx), i + len(s))
        fx[i:j] += s[: j - i]
    # tiny fade in/out
    n = len(m)
    fade = np.ones(n)
    f = int(0.4 * SR)
    fade[:f] = np.linspace(0, 1, f)
    fade[-int(0.8 * SR):] = np.linspace(1, 0, int(0.8 * SR))
    mono = (0.8 * m + fx) * fade
    peak = np.max(np.abs(mono)) or 1.0
    mono = mono / peak * 0.89
    # slight stereo width: music a little wider than the effects
    left = mono + 0.03 * np.roll(m, 240)
    right = mono - 0.03 * np.roll(m, 240)
    st = np.stack([left, right], axis=1)
    st /= max(1.0, np.max(np.abs(st)) / 0.95)
    return st.astype(np.float32)


def write_wav(path, stereo):
    import wave
    pcm = (np.clip(stereo, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
