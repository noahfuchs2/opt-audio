"""Audio restoration DSP: subsonic cleanup, soft declipper, and anti-aliased harmonic air exciter."""

from __future__ import annotations

import numpy as np
from scipy import interpolate, signal


def remove_dc_and_subsonic(audio: np.ndarray, sample_rate: int, cutoff_hz: float = 20.0) -> np.ndarray:
    """Remove DC offset and inaudible sub-20 Hz rumble via zero-ripple Butterworth HPF."""
    data = np.asarray(audio, dtype=np.float64)
    if data.size == 0:
        return data.copy()
    data = data - np.mean(data, axis=0, keepdims=True)
    sos = signal.butter(2, cutoff_hz, btype="highpass", fs=sample_rate, output="sos")
    return signal.sosfilt(sos, data, axis=0)


def declip_audio(
    audio: np.ndarray,
    threshold: float = 0.985,
    max_run_samples: int = 32,
) -> np.ndarray:
    """Reconstruct flat-topped digital clipping runs using smooth cubic interpolation.

    If a track was brickwall-clipped at 0 dBFS (very common in MP3/YouTube rips),
    this smoothly restores rounded transient peaks and reduces harsh odd harmonics.
    """
    data = np.asarray(audio, dtype=np.float64).copy()
    if data.size == 0:
        return data

    was_1d = data.ndim == 1
    if was_1d:
        data = data[:, np.newaxis]

    n_samples, n_channels = data.shape
    for ch in range(n_channels):
        x = data[:, ch]
        clipped = np.abs(x) >= threshold
        if not np.any(clipped):
            continue

        # Identify contiguous clipped runs
        padded = np.concatenate(([False], clipped, [False]))
        diffs = np.diff(padded.astype(np.int8))
        starts = np.where(diffs == 1)[0]
        ends = np.where(diffs == -1)[0]

        for start, end in zip(starts, ends):
            run_len = end - start
            # Only reconstruct true flat-topped clips (2..max_run_samples) with context on both sides
            if run_len < 2 or run_len > max_run_samples:
                continue
            left = max(0, start - 4)
            right = min(n_samples, end + 4)
            if start - left < 2 or right - end < 2:
                continue

            anchor_idx = np.concatenate((np.arange(left, start), np.arange(end, right)))
            anchor_val = x[anchor_idx]
            try:
                cs = interpolate.CubicSpline(anchor_idx, anchor_val, bc_type="natural")
                reconstructed = cs(np.arange(start, end))
                # Cap extreme overshoot to keep restoration natural (+3 dB max overshoot)
                sign = np.sign(x[start]) if x[start] != 0 else 1.0
                max_mag = 1.42
                reconstructed = np.clip(reconstructed, -max_mag, max_mag)
                # Ensure reconstructed peak stays on the clipped side
                if sign > 0:
                    reconstructed = np.maximum(reconstructed, threshold * 0.99)
                else:
                    reconstructed = np.minimum(reconstructed, -threshold * 0.99)
                x[start:end] = reconstructed
            except Exception:
                continue

    return data[:, 0] if was_1d else data


def apply_harmonic_air_exciter(
    audio: np.ndarray,
    sample_rate: int,
    amount: float = 0.28,
) -> np.ndarray:
    """Psychoacoustic high-frequency harmonic exciter (anti-aliased via 2x oversampling).

    Generates subtle 2nd & 3rd harmonics from 5.5–11 kHz material and filters them
    above 11.5 kHz to restore sparkle & air lost in MP3/YouTube lossy compression.
    """
    amount = float(np.clip(amount, 0.0, 1.0))
    data = np.asarray(audio, dtype=np.float64)
    if amount <= 1e-4 or data.size == 0 or sample_rate < 32000:
        return data.copy()

    nyquist = sample_rate * 0.5
    low_cut = 5500.0
    high_cut = min(11500.0, nyquist * 0.55)
    if low_cut >= high_cut:
        return data.copy()

    # 1. Isolate upper-mid source band (5.5 - 11.5 kHz) whose 2x/3x harmonics fall in 11 - 20 kHz
    bp_sos = signal.butter(3, [low_cut, high_cut], btype="bandpass", fs=sample_rate, output="sos")
    band = signal.sosfilt(bp_sos, data, axis=0)

    # Normalize drive relative to RMS of the high band so exciter adapts to quiet & loud songs
    band_rms = float(np.sqrt(np.mean(band * band))) + 1e-9
    norm_gain = np.clip(0.12 / band_rms, 0.5, 8.0)
    driven = band * norm_gain

    # 2. 2x polyphase oversampling so generated harmonics never alias back into audible mids
    up = signal.resample_poly(driven, 2, 1, axis=0)
    # Asymmetric soft saturation creates natural even (warm 2nd) + gentle odd (3rd) harmonics
    sat = np.tanh(1.8 * up) + 0.22 * (up * up) / (1.0 + np.abs(up))
    sat = sat - np.mean(sat, axis=0, keepdims=True)
    down = signal.resample_poly(sat, 1, 2, axis=0)

    # Match length strictly after polyphase resampling
    n = data.shape[0]
    if down.shape[0] > n:
        down = down[:n]
    elif down.shape[0] < n:
        pad_shape = ((0, n - down.shape[0]),) + ((0, 0),) * (data.ndim - 1)
        down = np.pad(down, pad_shape)

    # 3. Keep only newly synthesized air harmonics (11.5 kHz .. 19.2 kHz)
    air_low = min(11500.0, nyquist * 0.62)
    air_high = min(19200.0, nyquist * 0.94)
    if air_low >= air_high:
        return data.copy()

    air_sos = signal.butter(3, [air_low, air_high], btype="bandpass", fs=sample_rate, output="sos")
    air = signal.sosfilt(air_sos, down, axis=0) / norm_gain

    # Scale blend subtly (max ~ -10 dB relative to source band at amount=1.0)
    blend = amount * 0.34
    return data + air * blend
