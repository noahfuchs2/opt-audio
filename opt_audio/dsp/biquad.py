"""RBJ Audio EQ Cookbook biquad filters in 64-bit SOS form."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Literal, Sequence
import math
import numpy as np
from scipy import signal


FilterType = Literal["PK", "LSC", "HSC", "LPF", "HPF"]


@dataclass(frozen=True)
class BiquadSpec:
    """Single parametric biquad filter specification (Equalizer APO / AutoEq compatible)."""

    filter_type: FilterType
    fc: float
    gain_db: float = 0.0
    q: float = 0.7071067811865476


def design_biquad_sos(spec: BiquadSpec, sample_rate: int) -> np.ndarray:
    """Design a single biquad filter as a 1x6 SOS array [b0, b1, b2, 1.0, a1, a2]."""
    nyquist = sample_rate * 0.5
    fc = float(np.clip(spec.fc, 5.0, nyquist * 0.98))
    q = max(float(spec.q), 0.1)
    gain_db = float(spec.gain_db)

    if spec.filter_type in ("PK", "LSC", "HSC") and abs(gain_db) < 1e-6:
        return np.array([[1.0, 0.0, 0.0, 1.0, 0.0, 0.0]], dtype=np.float64)

    w0 = 2.0 * math.pi * fc / float(sample_rate)
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    alpha = sin_w0 / (2.0 * q)

    if spec.filter_type == "PK":
        a_amp = 10.0 ** (gain_db / 40.0)
        b0 = 1.0 + alpha * a_amp
        b1 = -2.0 * cos_w0
        b2 = 1.0 - alpha * a_amp
        a0 = 1.0 + alpha / a_amp
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha / a_amp
    elif spec.filter_type == "LSC":
        a_amp = 10.0 ** (gain_db / 40.0)
        two_sqrt_a_alpha = 2.0 * math.sqrt(a_amp) * alpha
        b0 = a_amp * ((a_amp + 1.0) - (a_amp - 1.0) * cos_w0 + two_sqrt_a_alpha)
        b1 = 2.0 * a_amp * ((a_amp - 1.0) - (a_amp + 1.0) * cos_w0)
        b2 = a_amp * ((a_amp + 1.0) - (a_amp - 1.0) * cos_w0 - two_sqrt_a_alpha)
        a0 = (a_amp + 1.0) + (a_amp - 1.0) * cos_w0 + two_sqrt_a_alpha
        a1 = -2.0 * ((a_amp - 1.0) + (a_amp + 1.0) * cos_w0)
        a2 = (a_amp + 1.0) + (a_amp - 1.0) * cos_w0 - two_sqrt_a_alpha
    elif spec.filter_type == "HSC":
        a_amp = 10.0 ** (gain_db / 40.0)
        two_sqrt_a_alpha = 2.0 * math.sqrt(a_amp) * alpha
        b0 = a_amp * ((a_amp + 1.0) + (a_amp - 1.0) * cos_w0 + two_sqrt_a_alpha)
        b1 = -2.0 * a_amp * ((a_amp - 1.0) + (a_amp + 1.0) * cos_w0)
        b2 = a_amp * ((a_amp + 1.0) + (a_amp - 1.0) * cos_w0 - two_sqrt_a_alpha)
        a0 = (a_amp + 1.0) - (a_amp - 1.0) * cos_w0 + two_sqrt_a_alpha
        a1 = 2.0 * ((a_amp - 1.0) - (a_amp + 1.0) * cos_w0)
        a2 = (a_amp + 1.0) - (a_amp - 1.0) * cos_w0 - two_sqrt_a_alpha
    elif spec.filter_type == "LPF":
        b0 = (1.0 - cos_w0) * 0.5
        b1 = 1.0 - cos_w0
        b2 = (1.0 - cos_w0) * 0.5
        a0 = 1.0 + alpha
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha
    elif spec.filter_type == "HPF":
        b0 = (1.0 + cos_w0) * 0.5
        b1 = -(1.0 + cos_w0)
        b2 = (1.0 + cos_w0) * 0.5
        a0 = 1.0 + alpha
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha
    else:
        raise ValueError(f"Unsupported filter type: {spec.filter_type}")

    return np.array(
        [[b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]],
        dtype=np.float64,
    )


def build_cascade_sos(specs: Iterable[BiquadSpec], sample_rate: int) -> np.ndarray:
    """Build a stacked Nx6 SOS matrix from multiple biquad specs."""
    sections = [design_biquad_sos(spec, sample_rate) for spec in specs]
    if not sections:
        return np.array([[1.0, 0.0, 0.0, 1.0, 0.0, 0.0]], dtype=np.float64)
    return np.vstack(sections)


def apply_sos(audio: np.ndarray, sos: np.ndarray, preamp_db: float = 0.0) -> np.ndarray:
    """Apply a biquad SOS cascade to mono (N,) or stereo (N, C) audio in 64-bit precision."""
    if audio.size == 0:
        return audio.copy()
    data = np.asarray(audio, dtype=np.float64)
    if abs(preamp_db) > 1e-6:
        data = data * (10.0 ** (preamp_db / 20.0))
    filtered = signal.sosfilt(sos, data, axis=0)
    return filtered.astype(np.float64, copy=False)


def evaluate_frequency_response(
    specs: Sequence[BiquadSpec],
    sample_rate: int = 48000,
    preamp_db: float = 0.0,
    num_points: int = 160,
    f_min: float = 20.0,
    f_max: float = 20000.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute log-spaced frequency points (Hz) and magnitude response (dB)."""
    freqs = np.geomspace(f_min, min(f_max, sample_rate * 0.495), num_points)
    sos = build_cascade_sos(specs, sample_rate)
    _, h = signal.sosfreqz(sos, worN=freqs, fs=sample_rate)
    mag_db = 20.0 * np.log10(np.maximum(np.abs(h), 1e-12)) + preamp_db
    return freqs, mag_db
