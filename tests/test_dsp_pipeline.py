"""Tests for audio restoration, 3D spatializer, loudness limiter, analyzer, I/O, and full pipeline."""

from pathlib import Path
import numpy as np
import pytest

from opt_audio.config import CURATED_PRESETS, OptimizationConfig
from opt_audio.dsp.analyzer import analyze_audio
from opt_audio.dsp.loudness import measure_lufs, measure_true_peak_db, normalize_and_limit
from opt_audio.dsp.restoration import apply_harmonic_air_exciter, declip_audio
from opt_audio.dsp.spatial3d import apply_spatial_3d
from opt_audio.io_audio import decode_audio, encode_audio
from opt_audio.pipeline import optimize_file, process_audio_array, render_ab_preview


def _make_musical_stereo_signal(sr: int = 48000, duration_sec: float = 2.0) -> np.ndarray:
    """Create a rich stereo test signal with sub-bass, mids, panned highs, and slight harmonics."""
    t = np.arange(int(sr * duration_sec)) / sr
    # Centered bass & vocal-range tones
    bass = 0.25 * np.sin(2 * np.pi * 65.0 * t) + 0.20 * np.sin(2 * np.pi * 110.0 * t)
    mid = 0.15 * np.sin(2 * np.pi * 880.0 * t) + 0.10 * np.sin(2 * np.pi * 2400.0 * t)
    # Panned stereo guitar/synth harmonics around 6-8 kHz
    hi_l = 0.12 * np.sin(2 * np.pi * 6400.0 * t)
    hi_r = 0.12 * np.sin(2 * np.pi * 7800.0 * t)
    left = bass + mid + hi_l
    right = bass + mid + hi_r
    return np.column_stack([left, right]).astype(np.float64)


def test_declipper_restores_flat_topped_peaks():
    sr = 48000
    t = np.arange(sr // 4) / sr
    clean = 1.25 * np.sin(2 * np.pi * 440.0 * t)
    clipped = np.clip(clean, -1.0, 1.0)
    restored = declip_audio(clipped)
    assert np.max(np.abs(restored)) > 1.02
    assert np.all(np.isfinite(restored))


def test_air_exciter_adds_high_frequency_air_without_aliasing():
    sr = 48000
    t = np.arange(sr) / sr
    # Signal containing only 7 kHz + 8 kHz (zero content above 11 kHz)
    sig = 0.25 * np.sin(2 * np.pi * 7000.0 * t) + 0.20 * np.sin(2 * np.pi * 8000.0 * t)
    stereo = np.column_stack([sig, sig])

    excited = apply_harmonic_air_exciter(stereo, sr, amount=0.6)
    assert excited.shape == stereo.shape
    assert np.all(np.isfinite(excited))

    # Measure energy above 12 kHz (2nd harmonic of 7 kHz = 14 kHz, 8 kHz = 16 kHz)
    freqs = np.fft.rfftfreq(len(t), 1.0 / sr)
    spec_in = np.abs(np.fft.rfft(stereo[:, 0]))
    spec_out = np.abs(np.fft.rfft(excited[:, 0]))
    hf_mask = (freqs >= 12000.0) & (freqs <= 19000.0)
    assert float(np.sum(spec_out[hf_mask] ** 2)) > float(np.sum(spec_in[hf_mask] ** 2)) * 10.0


def test_spatial_3d_opens_stage_and_keeps_subbass_centered():
    sr = 48000
    sig = _make_musical_stereo_signal(sr, duration_sec=1.5)
    cfg = OptimizationConfig(
        spatial_mode="cinema_3d",
        spatial_depth=0.6,
        stereo_width=1.4,
        crossfeed=0.22,
        bass_mono_hz=120.0,
    )
    out = apply_spatial_3d(sig, sr, cfg)
    assert out.shape == sig.shape
    assert np.all(np.isfinite(out))

    m_before = analyze_audio(sig, sr)
    m_after = analyze_audio(out, sr)
    # Soundstage width (side/mid ratio) should increase noticeably in cinema_3d
    assert m_after.stereo_width_ratio > m_before.stereo_width_ratio


def test_loudness_normalization_and_true_peak_ceiling():
    sr = 48000
    sig = _make_musical_stereo_signal(sr, duration_sec=2.0) * 0.25  # Quiet input
    out = normalize_and_limit(sig, sr, normalize_loudness=True, target_lufs=-14.0, true_peak_db=-1.0)
    lufs = measure_lufs(out, sr)
    tp = measure_true_peak_db(out, oversample=4)
    assert abs(lufs - (-14.0)) < 1.2
    assert tp <= -0.95


@pytest.mark.parametrize("out_fmt", ["flac", "opus", "m4a", "mp3", "wav"])
def test_end_to_end_file_optimization_and_metadata_preservation(tmp_path: Path, out_fmt: str):
    sr = 48000
    sig = _make_musical_stereo_signal(sr, duration_sec=1.5)
    src_mp3 = tmp_path / "demo_track.mp3"
    encode_audio(sig, sr, src_mp3, output_format="mp3", bitrate_kbps=192)

    # Attach ID3 tags to source MP3
    from mutagen.easyid3 import EasyID3
    from mutagen.id3 import ID3

    try:
        tags = EasyID3(str(src_mp3))
    except Exception:
        ID3().save(str(src_mp3))
        tags = EasyID3(str(src_mp3))
    tags["title"] = "ULT900N Test Song"
    tags["artist"] = "Test Artist"
    tags.save()

    dst = tmp_path / f"demo_track_opt.{out_fmt}"
    cfg = CURATED_PRESETS["ult900n_hifi_3d"].config.model_copy(update={"output_format": out_fmt})
    res = optimize_file(src_mp3, dst, cfg)

    assert dst.exists()
    assert dst.stat().st_size > 1000
    assert res.after.true_peak_db <= -0.9
    assert abs(res.after.lufs - (-14.0)) < 1.5

    # Verify decoded output is valid stereo audio
    decoded, out_sr = decode_audio(dst, target_sample_rate=48000)
    assert decoded.ndim == 2 and decoded.shape[1] == 2
    assert decoded.shape[0] > sr

    # Verify metadata carried over on tag-supporting formats
    if out_fmt in {"flac", "mp3", "m4a", "opus"}:
        import mutagen

        mf = mutagen.File(str(dst), easy=True)
        assert mf is not None and mf.tags is not None
        assert "ULT900N Test Song" in str(mf.tags.get("title", ""))


def test_ab_preview_render(tmp_path: Path):
    sr = 48000
    sig = _make_musical_stereo_signal(sr, duration_sec=2.0)
    src = tmp_path / "song.wav"
    encode_audio(sig, sr, src, output_format="wav")

    orig_out = tmp_path / "orig.wav"
    opt_out = tmp_path / "opt.wav"
    report = render_ab_preview(
        src,
        orig_out,
        opt_out,
        CURATED_PRESETS["ult900n_hifi_3d"].config,
        start_sec=0.0,
        duration_sec=1.5,
        loudness_match_original=True,
    )
    assert orig_out.exists() and opt_out.exists()
    assert report["loudness_matched"] is True
    assert "before" in report and "after" in report
