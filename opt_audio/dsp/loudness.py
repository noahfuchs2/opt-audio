"""EBU R128 / ITU-R BS.1770-4 loudness normalization and 4x oversampled True-Peak limiter."""

from __future__ import annotations

import numpy as np
import pyloudnorm as pyln
from scipy import ndimage, signal


def measure_lufs(audio: np.ndarray, sample_rate: int) -> float:
    """Measure integrated loudness in LUFS (ITU-R BS.1770-4)."""
    data = np.asarray(audio, dtype=np.float64)
    if data.size == 0:
        return -70.0
    # pyloudnorm requires at least 0.4s of audio for gated loudness
    min_samples = int(0.45 * sample_rate)
    if data.shape[0] < min_samples:
        rms = float(np.sqrt(np.mean(data * data)))
        return float(20.0 * np.log10(max(rms, 1e-10)))
    try:
        meter = pyln.Meter(sample_rate)
        lufs = float(meter.integrated_loudness(data))
        if not np.isfinite(lufs):
            rms = float(np.sqrt(np.mean(data * data)))
            return float(20.0 * np.log10(max(rms, 1e-10)))
        return lufs
    except Exception:
        rms = float(np.sqrt(np.mean(data * data)))
        return float(20.0 * np.log10(max(rms, 1e-10)))


def measure_true_peak_db(audio: np.ndarray, oversample: int = 4) -> float:
    """Measure True Peak in dBTP using polyphase oversampling."""
    data = np.asarray(audio, dtype=np.float64)
    if data.size == 0:
        return -120.0
    if oversample > 1 and data.shape[0] >= 16:
        up = signal.resample_poly(data, oversample, 1, axis=0)
        peak = float(np.max(np.abs(up)))
    else:
        peak = float(np.max(np.abs(data)))
    return float(20.0 * np.log10(max(peak, 1e-10)))


def apply_true_peak_limiter(
    audio: np.ndarray,
    sample_rate: int,
    ceiling_db: float = -1.0,
    lookahead_ms: float = 4.0,
    release_ms: float = 65.0,
) -> np.ndarray:
    """Transparent lookahead True-Peak limiter using 4x oversampled peak detection."""
    data = np.asarray(audio, dtype=np.float64)
    if data.size == 0:
        return data.copy()

    was_1d = data.ndim == 1
    if was_1d:
        data = data[:, np.newaxis]

    ceiling = 10.0 ** (ceiling_db / 20.0)

    # 4x oversampled inter-sample peak envelope mapped back to sample-rate peaks
    if data.shape[0] >= 16:
        up = signal.resample_poly(data, 4, 1, axis=0)
        abs_up = np.max(np.abs(up), axis=1)
        pad = (-len(abs_up)) % 4
        if pad:
            abs_up = np.pad(abs_up, (0, pad))
        peak_env = np.max(abs_up.reshape(-1, 4), axis=1)[: data.shape[0]]
    else:
        peak_env = np.max(np.abs(data), axis=1)

    if float(np.max(peak_env)) <= ceiling:
        return data[:, 0] if was_1d else data.copy()

    # Lookahead peak hold window
    win = max(3, int(round(lookahead_ms * 0.001 * sample_rate)) * 2 + 1)
    held_peak = ndimage.maximum_filter1d(peak_env, size=win, mode="nearest")

    # Compute required linear gain
    desired_gain = np.where(held_peak > ceiling, ceiling / np.maximum(held_peak, 1e-12), 1.0)

    # Smooth release envelope (fast attack via minimum, smooth release via 1-pole filter)
    rel_samples = max(4, int(round(release_ms * 0.001 * sample_rate)))
    # Fast vectorized asymmetric smoothing: moving minimum for attack + Gaussian/box smooth for release
    attack_win = max(3, int(round(lookahead_ms * 0.001 * sample_rate)))
    gain_smooth = ndimage.minimum_filter1d(desired_gain, size=attack_win, mode="nearest")
    # Gentle low-pass smoothing on the gain curve, bounded above by desired_gain so peaks never slip through
    alpha = 1.0 - np.exp(-1.0 / rel_samples)
    b = [alpha]
    a = [1.0, -(1.0 - alpha)]
    # Forward-backward smoothing for musical release, then clamp <= desired_gain
    gain_lp = signal.lfilter(b, a, gain_smooth)
    gain = np.minimum(desired_gain, np.clip(gain_lp, 0.0, 1.0))

    # Apply gain reduction
    out = data * gain[:, np.newaxis]

    # Final safety micro-trim if 4x oversampled peak still slightly exceeds ceiling by <0.05 dB
    tp_db = measure_true_peak_db(out, oversample=4)
    if tp_db > ceiling_db:
        trim = 10.0 ** ((ceiling_db - tp_db - 0.02) / 20.0)
        out = out * trim

    return out[:, 0] if was_1d else out


def normalize_and_limit(
    audio: np.ndarray,
    sample_rate: int,
    normalize_loudness: bool = True,
    target_lufs: float = -14.0,
    true_peak_db: float = -1.0,
) -> np.ndarray:
    """Normalize integrated loudness to target LUFS and enforce True-Peak ceiling."""
    data = np.asarray(audio, dtype=np.float64)
    if data.size == 0:
        return data.copy()

    if normalize_loudness:
        current_lufs = measure_lufs(data, sample_rate)
        if current_lufs > -60.0:
            gain_db = float(np.clip(target_lufs - current_lufs, -18.0, 18.0))
            data = data * (10.0 ** (gain_db / 20.0))

    return apply_true_peak_limiter(data, sample_rate, ceiling_db=true_peak_db)
