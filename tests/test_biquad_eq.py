"""Tests for RBJ biquads and Sony WH-ULT900N AutoEq parametric EQ profiles."""

import numpy as np
import pytest

from opt_audio.config import OptimizationConfig
from opt_audio.dsp.biquad import BiquadSpec, evaluate_frequency_response
from opt_audio.eq_profiles import EQ_PROFILES, apply_headphone_eq, get_eq_curve


def test_biquad_peaking_and_shelves_accuracy():
    sr = 48000
    # +6 dB peaking at 1 kHz
    freqs, mag = evaluate_frequency_response([BiquadSpec("PK", 1000.0, 6.0, 1.5)], sr, num_points=256)
    idx_1k = int(np.argmin(np.abs(freqs - 1000.0)))
    assert abs(mag[idx_1k] - 6.0) < 0.15
    assert abs(mag[0]) < 0.2  # 20 Hz untouched

    # -6 dB low shelf at 100 Hz
    freqs, mag = evaluate_frequency_response([BiquadSpec("LSC", 100.0, -6.0, 0.707)], sr, num_points=256)
    assert abs(mag[0] - (-6.0)) < 0.5  # Deep bass attenuated by ~6 dB
    assert abs(mag[-1]) < 0.2  # Treble untouched

    # +4 dB high shelf at 8 kHz
    freqs, mag = evaluate_frequency_response([BiquadSpec("HSC", 8000.0, 4.0, 0.707)], sr, num_points=256)
    assert abs(mag[0]) < 0.2
    assert mag[-1] > 3.0


@pytest.mark.parametrize(
    "profile_id",
    [
        "oratory1990_harman",
        "autoeq_kuulokenurkka",
        "autoeq_rtings",
        "autoeq_kuulokenurkka_passive",
    ],
)
def test_ult900n_profiles_tame_midbass_and_set_safe_preamp(profile_id):
    cfg = OptimizationConfig(
        eq_profile=profile_id,
        eq_strength=1.0,
        sub_bass_db=0.0,
        bass_warmth_db=0.0,
        vocal_clarity_db=0.0,
        treble_air_db=0.0,
    )
    curve = get_eq_curve(cfg, sample_rate=48000, num_points=256)
    freqs = np.array(curve["freqs"])
    gain_db = np.array(curve["gain_db"])
    gain_with_pre = np.array(curve["gain_with_preamp_db"])

    # Sony WH-ULT900N has a huge mid-bass hump around 100-130 Hz; all profiles must cut it significantly
    idx_110 = int(np.argmin(np.abs(freqs - 110.0)))
    assert gain_db[idx_110] < -5.0

    # Preamp must keep max gain <= 0 dB across the entire spectrum
    assert float(np.max(gain_with_pre)) <= 0.05


def test_eq_strength_scales_linearly_and_outputs_finite_audio():
    sr = 48000
    t = np.arange(sr // 2) / sr
    stereo = np.column_stack([0.3 * np.sin(2 * np.pi * 110 * t), 0.3 * np.sin(2 * np.pi * 1000 * t)])

    cfg_zero = OptimizationConfig(
        eq_profile="oratory1990_harman",
        eq_strength=0.0,
        sub_bass_db=0.0,
        bass_warmth_db=0.0,
        vocal_clarity_db=0.0,
        treble_air_db=0.0,
    )
    out_zero = apply_headphone_eq(stereo, sr, cfg_zero)
    assert np.allclose(out_zero, stereo, atol=1e-6)

    cfg_full = cfg_zero.model_copy(update={"eq_strength": 1.0})
    out_full = apply_headphone_eq(stereo, sr, cfg_full)
    assert np.all(np.isfinite(out_full))
    # 110 Hz left channel should be noticeably quieter relative to 1 kHz right channel after ULT900N EQ
    ratio_before = np.sqrt(np.mean(stereo[:, 0] ** 2)) / np.sqrt(np.mean(stereo[:, 1] ** 2))
    ratio_after = np.sqrt(np.mean(out_full[:, 0] ** 2)) / np.sqrt(np.mean(out_full[:, 1] ** 2))
    assert ratio_after < ratio_before * 0.5
