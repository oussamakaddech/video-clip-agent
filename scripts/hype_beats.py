"""Estime le tempo (BPM) et la phase d'un morceau, pour caler les coupes.

    python scripts/hype_beats.py output/gta6/sources/trailers/full.webm --start 61.94 --duration 12

Décode l'audio avec ffmpeg, calcule la flux spectral (attaque des sons), puis
l'autocorrélation pour trouver la période du temps, et la phase qui maximise la
somme des attaques sur la grille. Aucune dépendance hors numpy.

`--json` écrit directement la liste des temps (relatifs au segment), à coller
dans une spec `hype_edit.py` (`"beats": [...]`) ou à convertir en `bpm` +
`beat_offset`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
VENDORED = ROOT / "integrations" / "gtavi" / "scripts"
if str(VENDORED) not in sys.path:
    sys.path.insert(0, str(VENDORED))

SR = 22050
FRAME = 1024
HOP = 256


def decode(path: str | Path, start: float, duration: float, ffmpeg: str = "ffmpeg") -> np.ndarray:
    """Échantillons mono 22 kHz du segment (float32)."""
    out = subprocess.run(
        [
            ffmpeg, "-v", "error",
            "-ss", f"{start:.3f}", "-t", f"{duration:.3f}",
            "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR),
            "-f", "f32le", "-",
        ],
        capture_output=True,
    )
    if out.returncode != 0:
        raise SystemExit(out.stderr.decode("utf-8", "replace")[-500:])
    return np.frombuffer(out.stdout, dtype=np.float32)


def onset_envelope(samples: np.ndarray) -> np.ndarray:
    """Flux spectral : somme des hausses de magnitude entre deux trames."""
    if len(samples) < FRAME:
        return np.zeros(0, dtype=np.float32)
    count = 1 + (len(samples) - FRAME) // HOP
    window = np.hanning(FRAME).astype(np.float32)
    frames = np.lib.stride_tricks.as_strided(
        samples,
        shape=(count, FRAME),
        strides=(samples.strides[0] * HOP, samples.strides[0]),
    )
    spectrum = np.abs(np.fft.rfft(frames * window, axis=1))
    flux = np.diff(spectrum, axis=0)
    flux = np.maximum(flux, 0.0).sum(axis=1)
    flux = np.concatenate([[0.0], flux])
    if flux.std() > 0:
        flux = (flux - flux.mean()) / flux.std()
    return flux.astype(np.float32)


def estimate(flux: np.ndarray, *, min_bpm: float = 60, max_bpm: float = 200) -> tuple[float, float]:
    """(bpm, phase en secondes) par autocorrélation puis recherche de phase."""
    if len(flux) < 8:
        return 0.0, 0.0
    frame_rate = SR / HOP
    centered = flux - flux.mean()
    corr = np.correlate(centered, centered, mode="full")[len(centered) - 1:]
    corr[0] = 0.0

    low = int(frame_rate * 60.0 / max_bpm)
    high = int(frame_rate * 60.0 / min_bpm)
    high = min(high, len(corr) - 1)
    if high <= low:
        return 0.0, 0.0
    lag = low + int(np.argmax(corr[low:high + 1]))
    # Interpolation parabolique : le lag entier est trop grossier (4,6 ms/trame).
    if 0 < lag < len(corr) - 1:
        a, b, c = corr[lag - 1], corr[lag], corr[lag + 1]
        denom = a - 2 * b + c
        shift = 0.5 * (a - c) / denom if abs(denom) > 1e-9 else 0.0
    else:
        shift = 0.0
    period = (lag + shift) / frame_rate
    bpm = 60.0 / period

    # Phase : on décale la grille de 10 ms en 10 ms et on garde le maximum.
    step = 0.01
    best_phase, best_score = 0.0, -1.0
    beats = np.arange(0.0, len(flux) / frame_rate, period)
    for phase in np.arange(0.0, period, step):
        indexes = np.round((beats + phase) * frame_rate).astype(int)
        indexes = indexes[(indexes >= 0) & (indexes < len(flux))]
        score = float(flux[indexes].sum())
        if score > best_score:
            best_score, best_phase = score, float(phase)
    return round(bpm, 2), round(best_phase, 3)


def beat_times(bpm: float, duration: float, phase: float = 0.0) -> list[float]:
    period = 60.0 / bpm
    return [round(t, 3) for t in np.arange(phase, duration, period) if t >= 0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Estime BPM et phase d'un morceau.")
    parser.add_argument("audio")
    parser.add_argument("--start", type=float, default=0.0)
    parser.add_argument("--duration", type=float, default=12.0)
    parser.add_argument("--ffmpeg", default=None)
    parser.add_argument("--json", action="store_true", help="écrit la liste des temps")
    args = parser.parse_args(argv)

    ffmpeg = args.ffmpeg
    if not ffmpeg:
        import compat  # pont local : ffmpeg embarqué si absent du PATH

        ffmpeg = compat.resolve_tool("ffmpeg") or "ffmpeg"

    samples = decode(args.audio, args.start, args.duration, ffmpeg=ffmpeg)
    flux = onset_envelope(samples)
    bpm, phase = estimate(flux)
    if bpm <= 0:
        raise SystemExit("tempo introuvable")
    print(f"bpm {bpm:.2f}  phase {phase:.3f}s  ({len(flux) / (SR / HOP):.2f}s analysées)")
    if args.json:
        print(json.dumps(beat_times(bpm, args.duration, phase), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
