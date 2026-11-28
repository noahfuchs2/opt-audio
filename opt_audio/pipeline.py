"""End-to-end modular audio optimization pipeline (CPU-native, extensible for future AI stages)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional
import time
import numpy as np

from opt_audio.config import OptimizationConfig
from opt_audio.dsp.analyzer import AudioMetrics, analyze_audio
from opt_audio.dsp.loudness import normalize_and_limit
from opt_audio.dsp.restoration import (
    apply_harmonic_air_exciter,
    declip_audio,
    remove_dc_and_subsonic,
)
from opt_audio.dsp.spatial3d import apply_spatial_3d
from opt_audio.eq_profiles import apply_headphone_eq
from opt_audio.io_audio import decode_audio, encode_audio


@dataclass
class OptimizationResult:
    input_path: Path
    output_path: Path
    elapsed_sec: float
    before: AudioMetrics
    after: AudioMetrics

    def to_dict(self) -> dict:
        return {
            "input_path": str(self.input_path),
            "output_path": str(self.output_path),
            "elapsed_sec": round(self.elapsed_sec, 2),
            "before": self.before.to_dict(),
            "after": self.after.to_dict(),
        }


def process_audio_array(
    audio: np.ndarray,
    sample_rate: int,
    config: OptimizationConfig,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> np.ndarray:
    """Run all configured DSP optimization stages on a stereo float64 array."""
    x = np.asarray(audio, dtype=np.float64)
    if x.ndim == 1:
        x = np.column_stack([x, x])

    def _report(pct: float, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    # 1. Subsonic / DC cleanup
    if config.subsonic_cleanup:
        _report(0.15, "DC-Offset & Subsonic-Filter")
        x = remove_dc_and_subsonic(x, sample_rate, cutoff_hz=20.0)

    # 2. De-clipping / Peak restoration
    if config.declip_enabled:
        _report(0.28, "De-Clipping & Transienten-Schutz")
        x = declip_audio(x)

    # 3. Psychoacoustic High-Frequency Air Exciter
    if config.air_exciter > 1e-3:
        _report(0.45, "Höhen-Restauration (Air Exciter)")
        x = apply_harmonic_air_exciter(x, sample_rate, amount=config.air_exciter)

    # 4. Sony WH-ULT900N Parametric EQ + Taste Shaping
    _report(0.60, "Sony WH-ULT900N Kalibrierung (Parametric EQ)")
    x = apply_headphone_eq(x, sample_rate, config)

    # 5. 3D Binaural Spatializer
    _report(0.76, "3D Binaural Spatializer")
    x = apply_spatial_3d(x, sample_rate, config)

    # 6. Loudness Normalization (EBU R128) + 4x True-Peak Limiter
    _report(0.90, "Loudness-Normalisierung & True-Peak Limiter")
    x = normalize_and_limit(
        x,
        sample_rate,
        normalize_loudness=config.normalize_loudness,
        target_lufs=config.target_lufs,
        true_peak_db=config.true_peak_db,
    )

    return np.clip(x, -1.0, 1.0)


def optimize_file(
    input_path: Path | str,
    output_path: Optional[Path | str] = None,
    config: Optional[OptimizationConfig] = None,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> OptimizationResult:
    """Decode, analyze, optimize, re-analyze, and encode an audio file with metadata."""
    t0 = time.perf_counter()
    cfg = config or OptimizationConfig()
    src = Path(input_path)

    if output_path is None:
        dst = src.with_name(f"{src.stem}_opt.{cfg.output_format}")
    else:
        dst = Path(output_path)

    if progress_cb:
        progress_cb(0.05, f"Dekodiere {src.name}")

    audio, sr = decode_audio(src, target_sample_rate=cfg.target_sample_rate)
    before = analyze_audio(audio, sr)

    optimized = process_audio_array(audio, sr, cfg, progress_cb=progress_cb)
    after = analyze_audio(optimized, sr)

    if progress_cb:
        progress_cb(0.95, f"Exportiere als {cfg.output_format.upper()}")

    encode_audio(
        optimized,
        sr,
        dst,
        output_format=cfg.output_format,
        bitrate_kbps=cfg.output_bitrate_kbps,
        source_for_metadata=src,
    )

    elapsed = time.perf_counter() - t0
    if progress_cb:
        progress_cb(1.0, "Fertig")

    return OptimizationResult(
        input_path=src,
        output_path=dst,
        elapsed_sec=elapsed,
        before=before,
        after=after,
    )


def render_ab_preview(
    input_path: Path | str,
    original_out: Path | str,
    optimized_out: Path | str,
    config: OptimizationConfig,
    start_sec: float = 0.0,
    duration_sec: float = 35.0,
    loudness_match_original: bool = True,
) -> dict:
    """Render synchronized Original vs. Optimized WAV previews for instant A/B listening.

    When loudness_match_original=True, the Original preview is matched to the same
    integrated LUFS as the Optimized preview so louder != automatically better.
    """
    t0 = time.perf_counter()
    src = Path(input_path)
    audio, sr = decode_audio(
        src,
        target_sample_rate=config.target_sample_rate,
        start_sec=start_sec,
        max_duration_sec=duration_sec,
    )

    before = analyze_audio(audio, sr)
    optimized = process_audio_array(audio, sr, config)
    after = analyze_audio(optimized, sr)

    orig_for_play = audio
    if loudness_match_original and config.normalize_loudness:
        orig_for_play = normalize_and_limit(
            audio,
            sr,
            normalize_loudness=True,
            target_lufs=after.lufs,
            true_peak_db=-0.5,
        )

    # Export browser-ready 16-bit/24-bit WAV (or FLAC) for crisp zero-re-compression A/B comparison
    encode_audio(orig_for_play, sr, original_out, output_format="wav")
    encode_audio(optimized, sr, optimized_out, output_format="wav")

    return {
        "elapsed_sec": round(time.perf_counter() - t0, 2),
        "start_sec": start_sec,
        "duration_sec": round(len(audio) / float(sr), 2),
        "loudness_matched": loudness_match_original,
        "before": before.to_dict(),
        "after": after.to_dict(),
    }
