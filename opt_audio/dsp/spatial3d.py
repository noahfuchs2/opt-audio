"""CPU Binaural 3D Headphone Spatializer for closed-back over-ear headphones (Sony WH-ULT900N).

Combines four psychoacoustic stages:
1. Linkwitz-Riley 4th-order bass-safe crossover (keeps sub-bass tight & punchy).
2. Frequency-dependent Mid/Side stereo soundstage widening (above bass_mono_hz).
3. HRTF head-shadowing crossfeed (ITD ~0.28 ms + ILD ~720 Hz head diffraction).
4. Binaural 3D early reflections (asymmetric virtual listening room via FFT convolution).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple
import numpy as np
from scipy import signal

from opt_audio.config import OptimizationConfig


@dataclass(frozen=True)
class SpatialParams:
    depth: float
    stereo_width: float
    crossfeed: float
    room_scale: float
    vocal_focus_db: float


SPATIAL_MODE_PARAMS: Dict[str, SpatialParams] = {
    "off": SpatialParams(depth=0.0, stereo_width=1.0, crossfeed=0.0, room_scale=1.0, vocal_focus_db=0.0),
    "studio": SpatialParams(depth=0.18, stereo_width=1.06, crossfeed=0.26, room_scale=0.80, vocal_focus_db=0.3),
    "concert_3d": SpatialParams(depth=0.38, stereo_width=1.18, crossfeed=0.22, room_scale=1.15, vocal_focus_db=0.6),
    "cinema_3d": SpatialParams(depth=0.58, stereo_width=1.34, crossfeed=0.20, room_scale=1.45, vocal_focus_db=0.8),
}


def _linkwitz_riley_split(audio: np.ndarray, sample_rate: int, fc: float) -> Tuple[np.ndarray, np.ndarray]:
    """Split audio into low & high bands with Linkwitz-Riley 4th-order (flat magnitude sum)."""
    nyquist = sample_rate * 0.5
    fc = float(np.clip(fc, 30.0, nyquist * 0.4))
    lp = signal.butter(2, fc, btype="lowpass", fs=sample_rate, output="sos")
    hp = signal.butter(2, fc, btype="highpass", fs=sample_rate, output="sos")
    low = signal.sosfilt(lp, signal.sosfilt(lp, audio, axis=0), axis=0)
    high = signal.sosfilt(hp, signal.sosfilt(hp, audio, axis=0), axis=0)
    return low, high


def _fractional_delay(x: np.ndarray, delay_samples: float) -> np.ndarray:
    """Apply a clean linear-interpolated fractional sample delay to a 1D array."""
    if delay_samples <= 0.0:
        return x.copy()
    d_int = int(np.floor(delay_samples))
    frac = delay_samples - d_int
    n = x.shape[0]
    out = np.zeros_like(x)
    if d_int >= n:
        return out
    out[d_int:] = x[: n - d_int] * (1.0 - frac)
    if d_int + 1 < n:
        out[d_int + 1 :] += x[: n - d_int - 1] * frac
    return out


def _apply_hrtf_crossfeed(
    left: np.ndarray,
    right: np.ndarray,
    sample_rate: int,
    amount: float,
) -> Tuple[np.ndarray, np.ndarray]:
    """Binaural head-shadowing crossfeed (ITD + ILD) with low-frequency level compensation."""
    amount = float(np.clip(amount, 0.0, 0.75))
    if amount <= 1e-4:
        return left, right

    # Head-shadow diffraction low-pass (~720 Hz) for contralateral ear
    lp_sos = signal.butter(2, 720.0, btype="lowpass", fs=sample_rate, output="sos")
    # High-pass direct slight compensation to keep mono bass gain exact
    itd_samples = 0.00028 * sample_rate  # 0.28 ms (~30 degree speaker azimuth)

    r_shadow = _fractional_delay(signal.sosfilt(lp_sos, right), itd_samples)
    l_shadow = _fractional_delay(signal.sosfilt(lp_sos, left), itd_samples)

    # Scale crossfeed gain gently so sound stays crisp and never turns mono
    k = amount * 0.42
    # Compensate direct low-end energy (in-phase mono lows sum by 1 + k)
    direct_low_l = signal.sosfilt(lp_sos, left)
    direct_low_r = signal.sosfilt(lp_sos, right)
    norm_factor = 1.0 / (1.0 + k)

    out_l = (left - direct_low_l) + (direct_low_l + k * r_shadow) * norm_factor
    out_r = (right - direct_low_r) + (direct_low_r + k * l_shadow) * norm_factor
    return out_l, out_r


def _build_binaural_early_ir(sample_rate: int, room_scale: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Create asymmetric 3D binaural early-reflection kernels (LL, LR, RL, RR).

    Models a well-treated 3D listening room with front/side/ceiling/rear reflections,
    including realistic interaural time delays (ITD) and interaural level cues (ILD).
    """
    # (delay_ms, gain, azimuth_deg: -90=left, +90=right, polarity)
    taps = [
        (5.8, 0.34, -48.0, 1.0),    # Left front wall
        (7.1, 0.32, +52.0, -1.0),   # Right front wall
        (10.4, 0.27, -75.0, 1.0),   # Left side wall
        (12.3, 0.25, +78.0, 1.0),   # Right side wall
        (15.2, 0.22, -18.0, -1.0),  # Upper ceiling left-front (elevation cue)
        (17.9, 0.21, +22.0, 1.0),   # Upper ceiling right-front
        (22.4, 0.17, -64.0, -1.0),  # Rear-left corner bounce
        (25.8, 0.16, +60.0, 1.0),   # Rear-right corner bounce
        (31.5, 0.12, -35.0, 1.0),   # Diffuse rear reflection L
        (35.2, 0.11, +38.0, -1.0),  # Diffuse rear reflection R
    ]

    max_ms = max(t[0] for t in taps) * room_scale + 4.0
    ir_len = int(np.ceil(max_ms * 0.001 * sample_rate)) + 16

    h_ll = np.zeros(ir_len, dtype=np.float64)
    h_lr = np.zeros(ir_len, dtype=np.float64)
    h_rl = np.zeros(ir_len, dtype=np.float64)
    h_rr = np.zeros(ir_len, dtype=np.float64)

    for delay_ms, gain, az_deg, pol in taps:
        d_s = delay_ms * room_scale * 0.001
        az_rad = np.deg2rad(az_deg)
        # ITD up to ~0.55 ms at +/-90 degrees
        itd_s = 0.00055 * np.sin(az_rad)
        # ILD shadow: ipsilateral slightly louder, contralateral softer
        ild_r = float(np.clip(1.0 + 0.35 * np.sin(az_rad), 0.55, 1.35))
        ild_l = float(np.clip(1.0 - 0.35 * np.sin(az_rad), 0.55, 1.35))

        idx_l = int(round((d_s + max(0.0, itd_s)) * sample_rate))
        idx_r = int(round((d_s + max(0.0, -itd_s)) * sample_rate))

        if 0 <= idx_l < ir_len:
            h_ll[idx_l] += pol * gain * ild_l * 0.72
            h_rl[idx_l] += pol * gain * ild_l * 0.42
        if 0 <= idx_r < ir_len:
            h_rr[idx_r] += pol * gain * ild_r * 0.72
            h_lr[idx_r] += pol * gain * ild_r * 0.42

    # Normalize kernel energy so wet mix level is predictable across room scales
    energy = np.sqrt(np.sum(h_ll**2 + h_lr**2 + h_rl**2 + h_rr**2) * 0.5) + 1e-12
    scale = 1.0 / energy
    return h_ll * scale, h_lr * scale, h_rl * scale, h_rr * scale


def apply_spatial_3d(
    audio: np.ndarray,
    sample_rate: int,
    config: OptimizationConfig,
) -> np.ndarray:
    """Apply 3D binaural headphone spatialization to stereo audio."""
    data = np.asarray(audio, dtype=np.float64)
    if data.size == 0:
        return data.copy()

    # Ensure stereo (N, 2)
    if data.ndim == 1:
        data = np.column_stack([data, data])
    elif data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)

    if config.spatial_mode == "off" and abs(config.stereo_width - 1.0) < 1e-3 and config.crossfeed < 1e-3:
        return data.copy()

    if config.spatial_mode in SPATIAL_MODE_PARAMS and config.spatial_mode != "custom":
        base = SPATIAL_MODE_PARAMS[config.spatial_mode]
        # Respect explicit user overrides if they moved sliders away from defaults,
        # while using the mode's room_scale & vocal focus seamlessly.
        depth = float(config.spatial_depth) if config.spatial_mode != "off" else 0.0
        stereo_width = float(config.stereo_width) if config.spatial_mode != "off" else 1.0
        crossfeed = float(config.crossfeed) if config.spatial_mode != "off" else 0.0
        room_scale = base.room_scale
        vocal_focus_db = base.vocal_focus_db
    else:
        depth = float(config.spatial_depth)
        stereo_width = float(config.stereo_width)
        crossfeed = float(config.crossfeed)
        room_scale = 0.85 + 0.65 * depth
        vocal_focus_db = 0.6 * depth

    # 1. Split low bass (< bass_mono_hz) from upper spectrum so bass stays tight & punchy
    if config.bass_mono_hz >= 30.0:
        low, high = _linkwitz_riley_split(data, sample_rate, config.bass_mono_hz)
        # Tighten sub-bass stereo image (keeps 20% natural ambience, centers 80%)
        low_m = 0.5 * (low[:, 0] + low[:, 1])
        low_s = 0.5 * (low[:, 0] - low[:, 1]) * 0.20
        low_out = np.column_stack([low_m + low_s, low_m - low_s])
    else:
        low_out = np.zeros_like(data)
        high = data

    # 2. Mid/Side stereo widening on upper band
    mid = 0.5 * (high[:, 0] + high[:, 1])
    side = 0.5 * (high[:, 0] - high[:, 1])

    # Subtle forward-stage vocal presence on Mid channel when 3D depth > 0
    if vocal_focus_db > 0.05 and depth > 0.05:
        from opt_audio.dsp.biquad import BiquadSpec, apply_sos, build_cascade_sos

        mid_sos = build_cascade_sos([BiquadSpec("PK", 3200.0, vocal_focus_db, 1.4)], sample_rate)
        mid = apply_sos(mid, mid_sos)

    w = float(np.clip(stereo_width, 0.5, 1.8))
    # Gentle gain compensation so wider soundstage doesn't inflate side loudness excessively
    side_comp = w / np.sqrt(0.5 + 0.5 * (w * w)) * np.sqrt(1.0 + 0.25 * max(0.0, w - 1.0))
    high_l = mid + side * side_comp
    high_r = mid - side * side_comp

    # Recombine bass + widened highs
    stage_l = low_out[:, 0] + high_l
    stage_r = low_out[:, 1] + high_r

    # 3. Binaural HRTF head-shadowing crossfeed
    if crossfeed > 1e-4:
        stage_l, stage_r = _apply_hrtf_crossfeed(stage_l, stage_r, sample_rate, crossfeed)

    # 4. Binaural 3D early reflections (externalizes sound outside the headphones)
    if depth > 1e-4:
        # Band-limit reflection send (220 Hz - 6.8 kHz) so room stays crystal clear & never muddy
        bp_sos = signal.butter(
            2,
            [220.0, min(6800.0, sample_rate * 0.42)],
            btype="bandpass",
            fs=sample_rate,
            output="sos",
        )
        send_l = signal.sosfilt(bp_sos, stage_l)
        send_r = signal.sosfilt(bp_sos, stage_r)

        h_ll, h_lr, h_rl, h_rr = _build_binaural_early_ir(sample_rate, room_scale)
        n = stage_l.shape[0]
        wet_l = (
            signal.fftconvolve(send_l, h_ll, mode="full")[:n]
            + signal.fftconvolve(send_r, h_lr, mode="full")[:n]
        )
        wet_r = (
            signal.fftconvolve(send_l, h_rl, mode="full")[:n]
            + signal.fftconvolve(send_r, h_rr, mode="full")[:n]
        )

        # Musical wet blend (0 .. ~0.26 linear, ~ -12 dB at full depth)
        wet_gain = depth * 0.26
        dry_gain = 1.0 / np.sqrt(1.0 + wet_gain * wet_gain)
        stage_l = stage_l * dry_gain + wet_l * wet_gain
        stage_r = stage_r * dry_gain + wet_r * wet_gain

    return np.column_stack([stage_l, stage_r])
