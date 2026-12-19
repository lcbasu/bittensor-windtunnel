"""Royalty-free background score, synthesized from scratch with numpy (no samples, no services).

    uv run python film/music.py   ->  film/out/score.wav  (152.5 s, 48 kHz stereo)

Bright, hopeful electronic bed in D major: pad + plucked arpeggio + soft kick/hat, building at the
"run" scene and resolving on the close.
"""

import wave
from pathlib import Path

import numpy as np

SR = 48_000
TOTAL = 152.5
BPM = 112
BEAT = 60 / BPM
BAR = 4 * BEAT
N = int(TOTAL * SR)
rng = np.random.default_rng(3)
L = np.zeros(N)
R = np.zeros(N)


def hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def tt(d: float) -> np.ndarray:
    return np.arange(int(d * SR)) / SR


def add(sig: np.ndarray, at: float, gain: float = 1.0, pan: float = 0.0) -> None:
    i = int(at * SR)
    if i >= N:
        return
    s = sig[: N - i] * gain
    L[i : i + len(s)] += s * (1 - pan) / 2**0.5
    R[i : i + len(s)] += s * (1 + pan) / 2**0.5


def pad(m: float, d: float) -> np.ndarray:
    t = tt(d)
    f = hz(m)
    x = sum(np.sin(2 * np.pi * f * (1 + det) * t + ph) for det, ph in ((0, 0), (0.004, 1.1), (-0.004, 2.3)))
    x += 0.3 * np.sin(2 * np.pi * 2 * f * t)
    env = np.minimum(1, t / 1.2) * np.minimum(1, (d - t) / 1.2).clip(0)
    return x * env / 3.3


def pluck(m: float, d: float = 0.6) -> np.ndarray:
    t = tt(d)
    f = hz(m)
    w = 2 * np.pi * f * t
    x = np.sin(w) + 0.35 * np.sin(2 * w) + 0.12 * np.sin(3 * w)
    return x * np.exp(-t * 7) * np.minimum(1, t / 0.004)


def kick() -> np.ndarray:
    t = tt(0.35)
    f = 45 + 90 * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9)


def hat() -> np.ndarray:
    t = tt(0.06)
    n = rng.standard_normal(len(t))
    n = np.diff(np.concatenate([[0], n]))  # crude high-pass
    return n * np.exp(-t * 70) * 0.5


def bass(m: float, d: float) -> np.ndarray:
    t = tt(d)
    return np.sin(2 * np.pi * hz(m) * t) * np.minimum(1, t / 0.01) * np.exp(-t * 2.5)


# D  A  Bm  G  (I V vi IV), hopeful
CH = [(50, [62, 66, 69, 74]), (45, [61, 64, 69, 73]), (47, [62, 66, 71, 74]), (43, [62, 67, 71, 74])]
BUILD, DROP, OUTRO = 1.0, 43.5, 142.5  # v2: the hook opens on the arpeggio
nbars = int(TOTAL / BAR) + 1
for b in range(nbars):
    s = b * BAR
    root, voic = CH[b % 4]
    if s >= OUTRO:
        break
    for m in voic:
        add(pad(m, BAR + 1.0), s, 0.10)
    if s >= BUILD:  # arpeggio
        dens = 8 if s < DROP else 16
        for q in range(dens):
            m = voic[q % 4] + (12 if (q // 4) % 2 else 0)
            add(pluck(m), s + q * BAR / dens, 0.11 if dens == 8 else 0.08, pan=-0.35 if q % 2 else 0.35)
    if s >= DROP - 0.01:
        for q in range(4):
            add(kick(), s + q * BEAT, 0.55)
            add(hat(), s + q * BEAT + BEAT / 2, 0.35, pan=0.2)
        for q in range(8):
            add(bass(root, BEAT / 2 * 0.9), s + q * BEAT / 2, 0.22)
    elif s >= BUILD + 2 * BAR:
        add(kick(), s, 0.35)
        add(kick(), s + 2 * BEAT, 0.35)

# resolve on the close: long D major chord with a bell-like top
for m in [38, 50, 62, 66, 69, 74, 78]:
    add(pad(m, TOTAL - OUTRO), OUTRO, 0.12)
for k, m in enumerate([74, 78, 81, 86]):
    add(pluck(m, 3.0), OUTRO + 0.2 + k * 0.18, 0.12, pan=-0.3 + 0.2 * k)

# small room reverb, fades, normalise
ir = rng.standard_normal(int(1.4 * SR)) * np.exp(-np.arange(int(1.4 * SR)) / SR * 4.0)
ir[0] = 0


def verb(x: np.ndarray) -> np.ndarray:
    n = 1 << int(np.ceil(np.log2(len(x) + len(ir))))
    return np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(ir, n), n)[: len(x)] * 0.015


L, R = L + verb(L), R + verb(R)
t = np.arange(N) / SR
fade = np.minimum(1, t / 1.5) * np.minimum(1, (TOTAL - t) / 3.0).clip(0)
L, R = np.tanh(L * fade * 1.2), np.tanh(R * fade * 1.2)
peak = max(np.abs(L).max(), np.abs(R).max())
L, R = L / peak * 0.8, R / peak * 0.8
out = Path(__file__).resolve().parent / "out" / "score.wav"
out.parent.mkdir(exist_ok=True)
with wave.open(str(out), "wb") as w:
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes((np.stack([L, R], 1) * 32767).astype("<i2").tobytes())
print("score", out, TOTAL, "s")
