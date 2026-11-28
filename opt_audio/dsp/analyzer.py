"""Audio quality diagnostics and spectral analysis (Before vs. After comparison)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, List
import numpy as np
from scipy import signal

from opt_audio.dsp.loudness import measure_lufs, measure_true_peak_db


@dataclass
class AudioMetrics:
    duration_sec: float
    sample_rate: int
    channels: int
    lufs: float
    true_peak_db: float
    rms_db: float
    crest_factor_db: float
    clipped_samples: int
    stereo_correlation: float
    stereo_width_ratio: float
    spectral_cutoff_hz: float
    air_energy_db: float
    spectrum_freqs: List[float]
    spectrum_db: List[float]

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def analyze_audio(audio: np.ndarray, sample_rate: int, num_spectrum_bins: int = 64) -> AudioMetrics:
    """Compute perceptual, dynamic, stereo, and spectral metrics for an audio array."""
    data = np.asarray(audio, dtype=np.float64)
    if data.ndim == 1:
        data = data[:, np.newaxis]

    n_samples, n_channels = data.shape
    duration_sec = n_samples / float(sample_rate) if sample_rate > 0 else 0.0

    if n_samples == 0:
        return AudioMetrics(
            duration_sec=0.0,
            sample_rate=sample_rate,
            channels=n_channels,
            lufs=-70.0,
            true_peak_db=-120.0,
            rms_db=-120.0,
            crest_factor_db=0.0,
            clipped_samples=0,
            stereo_correlation=1.0,
            stereo_width_ratio=0.0,
            spectral_cutoff_hz=0.0,
            air_energy_db=-120.0,
            spectrum_freqs=[],
            spectrum_db=[],
        )

    lufs = measure_lufs(data, sample_rate)
    true_peak_db = measure_true_peak_db(data, oversample=4)
    rms = float(np.sqrt(np.mean(data * data)))
    rms_db = float(20.0 * np.log10(max(rms, 1e-10)))
    crest_factor_db = max(0.0, true_peak_db - rms_db)
    clipped_samples = int(np.sum(np.abs(data) >= 0.992))

    # Stereo correlation & width
    if n_channels >= 2:
        l = data[:, 0]
        r = data[:, 1]
        denom = float(np.sqrt(np.sum(l * l) * np.sum(r * r))) + 1e-12
        stereo_corr = float(np.clip(np.sum(l * r) / denom, -1.0, 1.0))
        mid = 0.5 * (l + r)
        side = 0.5 * (l - r)
        mid_rms = float(np.sqrt(np.mean(mid * mid))) + 1e-12
        side_rms = float(np.sqrt(np.mean(side * side)))
        stereo_width_ratio = float(np.clip(side_rms / mid_rms, 0.0, 3.0))
    else:
        stereo_corr = 1.0
        stereo_width_ratio = 0.0

    # Average Welch PSD on mono mix (downsample analysis slice if very long to stay fast)
    mono = np.mean(data, axis=1)
    max_analysis_samples = sample_rate * 90  # Up to 90s center window for fast spectral stats
    if len(mono) > max_analysis_samples:
        start = (len(mono) - max_analysis_samples) // 2
        mono_slice = mono[start : start + max_analysis_samples]
    else:
        mono_slice = mono

    nperseg = min(4096, max(256, len(mono_slice)))
    freqs, psd = signal.welch(mono_slice, fs=sample_rate, nperseg=nperseg, scaling="spectrum")
    psd_db = 10.0 * np.log10(np.maximum(psd, 1e-16))

    # Estimate spectral cutoff (where HF energy drops >38 dB below 1-4 kHz reference level)
    mid_mask = (freqs >= 1000.0) & (freqs <= 4000.0)
    ref_db = float(np.median(psd_db[mid_mask])) if np.any(mid_mask) else -40.0

    nyquist = sample_rate * 0.5
    cutoff_hz = min(20000.0, nyquist)
    high_freqs = freqs[freqs >= 8000.0]
    high_db = psd_db[freqs >= 8000.0]
    if len(high_freqs) > 10:
        # Smooth in 5-bin windows and find highest frequency above threshold
        kernel = np.ones(5) / 5.0
        smooth_hi = np.convolve(high_db, kernel, mode="same")
        above = high_freqs[smooth_hi > (ref_db - 42.0)]
        if len(above) > 0:
            cutoff_hz = float(min(20000.0, above[-1]))
        else:
            cutoff_hz = 8000.0

    # High-frequency air energy (12 kHz .. 19 kHz) relative to mid reference
    air_mask = (freqs >= 12000.0) & (freqs <= min(19500.0, nyquist * 0.96))
    air_energy_db = float(np.mean(psd_db[air_mask]) - ref_db) if np.any(air_mask) else -60.0

    # Log-spaced spectrum for charting (25 Hz .. 20 kHz)
    bin_edges = np.geomspace(25.0, min(20000.0, nyquist * 0.98), num_spectrum_bins + 1)
    spec_freqs: List[float] = []
    spec_vals: List[float] = []
    for i in range(num_spectrum_bins):
        f_lo, f_hi = bin_edges[i], bin_edges[i + 1]
        center = float(np.sqrt(f_lo * f_hi))
        mask = (freqs >= f_lo) & (freqs <= f_hi)
        if np.any(mask):
            val = float(np.mean(psd_db[mask]))
        else:
            idx = int(np.argmin(np.abs(freqs - center)))
            val = float(psd_db[idx])
        spec_freqs.append(round(center, 1))
        spec_vals.append(round(val, 2))

    return AudioMetrics(
        duration_sec=round(duration_sec, 2),
        sample_rate=sample_rate,
        channels=n_channels,
        lufs=round(lufs, 2),
        true_peak_db=round(true_peak_db, 2),
        rms_db=round(rms_db, 2),
        crest_factor_db=round(crest_factor_db, 2),
        clipped_samples=clipped_samples,
        stereo_correlation=round(stereo_corr, 3),
        stereo_width_ratio=round(stereo_width_ratio, 3),
        spectral_cutoff_hz=round(cutoff_hz, 0),
        air_energy_db=round(air_energy_db, 2),
        spectrum_freqs=spec_freqs,
        spectrum_db=spec_vals,
    )
