"""Tests de l'estimation de tempo (`scripts/hype_beats.py`).

Aucun fichier audio : les échantillons sont synthétisés.
"""

from __future__ import annotations

import numpy as np
import pytest

from scripts import hype_beats as beats


def test_beat_times_start_at_the_phase_and_cover_the_duration():
    times = beats.beat_times(120, 3.0, 0.1)
    assert times == pytest.approx([0.1, 0.6, 1.1, 1.6, 2.1, 2.6])


def test_onset_envelope_is_empty_on_a_short_signal():
    assert beats.onset_envelope(np.zeros(100, dtype=np.float32)).size == 0


def test_estimate_recovers_a_click_track():
    sr = beats.SR
    samples = np.zeros(sr * 4, dtype=np.float32)
    for at in np.arange(0.0, 4.0, 0.5):
        index = int(at * sr)
        samples[index:index + 200] = 1.0
    flux = beats.onset_envelope(samples)
    bpm, phase = beats.estimate(flux)
    assert 115.0 <= bpm <= 125.0
    assert 0.0 <= phase < 0.6
