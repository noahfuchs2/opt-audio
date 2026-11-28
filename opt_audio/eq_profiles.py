"""Measured Sony WH-ULT900N (ULT WEAR) parametric EQ profiles and taste shaping.

Correction data sourced from OPRA / oratory1990 / AutoEq (CC BY-SA 4.0):
- oratory1990 Harman Target (active/wireless, ANC on, ULT off)
- AutoEq measured by Kuulokenurkka (active/wireless & passive wired)
- AutoEq measured by Rtings (active/wireless)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple
import numpy as np

from opt_audio.config import OptimizationConfig
from opt_audio.dsp.biquad import (
    BiquadSpec,
    apply_sos,
    build_cascade_sos,
    evaluate_frequency_response,
)


@dataclass(frozen=True)
class HeadphoneEQProfile:
    id: str
    name: str
    source: str
    description: str
    preamp_db: float
    filters: Tuple[BiquadSpec, ...]


EQ_PROFILES: Dict[str, HeadphoneEQProfile] = {
    "oratory1990_harman": HeadphoneEQProfile(
        id="oratory1990_harman",
        name="Sony WH-ULT900N · oratory1990 Harman",
        source="oratory1990 / OPRA (CC BY-SA 4.0)",
        description=(
            "Goldstandard-Harman-Zielkurve für den Sony WH-ULT900N (Bluetooth/ANC aktiv, ULT aus). "
            "Zähmt den starken Mid-Bass-Buckel (~105 Hz) und öffnet Stimmen & Detailauflösung."
        ),
        preamp_db=-6.9,
        filters=(
            BiquadSpec("LSC", 43.0, -6.8, 0.70),
            BiquadSpec("PK", 105.0, -8.5, 1.00),
            BiquadSpec("PK", 190.0, -1.7, 1.90),
            BiquadSpec("PK", 360.0, 1.1, 2.00),
            BiquadSpec("PK", 650.0, -1.2, 3.00),
            BiquadSpec("HSC", 1000.0, 5.5, 0.71),
            BiquadSpec("PK", 1280.0, -1.5, 5.00),
            BiquadSpec("PK", 4500.0, 2.0, 2.00),
            BiquadSpec("PK", 5800.0, -3.0, 5.00),
            BiquadSpec("HSC", 8000.0, -5.0, 0.71),
        ),
    ),
    "autoeq_kuulokenurkka": HeadphoneEQProfile(
        id="autoeq_kuulokenurkka",
        name="Sony WH-ULT900N · AutoEq Kuulokenurkka",
        source="AutoEq / Kuulokenurkka / OPRA (CC BY-SA 4.0)",
        description=(
            "Präzise AutoEq-Kalibrierung (aktiv/Bluetooth) mit erhaltenem Sub-Bass-Fundament "
            "um 58 Hz und frischer oberer Präsenz um 4,5 & 8,9 kHz."
        ),
        preamp_db=-6.4,
        filters=(
            BiquadSpec("LSC", 105.0, -8.4, 0.70),
            BiquadSpec("PK", 114.0, -8.4, 0.59),
            BiquadSpec("PK", 4428.0, 4.2, 0.50),
            BiquadSpec("PK", 1985.0, 2.3, 1.80),
            BiquadSpec("PK", 58.0, 6.0, 0.99),
            BiquadSpec("HSC", 10000.0, -0.8, 0.70),
            BiquadSpec("PK", 8933.0, 2.2, 2.26),
            BiquadSpec("PK", 5917.0, -5.8, 5.58),
            BiquadSpec("PK", 4655.0, 2.6, 3.33),
            BiquadSpec("PK", 650.0, -1.9, 3.80),
        ),
    ),
    "autoeq_rtings": HeadphoneEQProfile(
        id="autoeq_rtings",
        name="Sony WH-ULT900N · AutoEq Rtings",
        source="AutoEq / Rtings / OPRA (CC BY-SA 4.0)",
        description=(
            "Etwas wärmere AutoEq-Kurve auf Basis der Rtings-Messung mit klarem Vocal-Fokus "
            "(2,8–4,2 kHz) und luftigem High-Shelf ab 10 kHz."
        ),
        preamp_db=-6.2,
        filters=(
            BiquadSpec("LSC", 105.0, -6.5, 0.70),
            BiquadSpec("PK", 124.0, -6.8, 0.89),
            BiquadSpec("PK", 2871.0, 5.6, 1.45),
            BiquadSpec("PK", 60.0, 3.0, 1.43),
            BiquadSpec("PK", 4198.0, 3.9, 3.46),
            BiquadSpec("HSC", 10000.0, 3.0, 0.70),
            BiquadSpec("PK", 9001.0, -2.9, 2.15),
            BiquadSpec("PK", 768.0, 0.8, 3.47),
            BiquadSpec("PK", 345.0, 0.7, 1.89),
            BiquadSpec("PK", 209.0, -0.7, 2.71),
        ),
    ),
    "autoeq_kuulokenurkka_passive": HeadphoneEQProfile(
        id="autoeq_kuulokenurkka_passive",
        name="Sony WH-ULT900N · Kabelbetrieb (Ausgeschaltet)",
        source="AutoEq / Kuulokenurkka Passive / OPRA (CC BY-SA 4.0)",
        description=(
            "Speziell für passiven 3,5-mm-Kabelbetrieb bei ausgeschalteten Kopfhörern "
            "(kompensiert den Höhenabfall ohne internen Sony-DSP)."
        ),
        preamp_db=-6.5,
        filters=(
            BiquadSpec("LSC", 105.0, -4.0, 0.70),
            BiquadSpec("PK", 135.0, -7.4, 1.37),
            BiquadSpec("PK", 1986.0, 6.7, 1.38),
            BiquadSpec("PK", 561.0, -2.2, 0.36),
            BiquadSpec("PK", 3296.0, 4.4, 2.18),
            BiquadSpec("HSC", 10000.0, 6.3, 0.70),
            BiquadSpec("PK", 64.0, 3.8, 3.08),
            BiquadSpec("PK", 9209.0, 3.1, 1.59),
            BiquadSpec("PK", 5871.0, -8.4, 6.00),
            BiquadSpec("PK", 98.0, -2.3, 3.54),
        ),
    ),
    "none": HeadphoneEQProfile(
        id="none",
        name="Kein Kopfhörer-Profil (Neutral)",
        source="Generic / Flat",
        description="Keine kopfhörerspezifische Korrektur – es wirken nur deine persönlichen Klangregler.",
        preamp_db=0.0,
        filters=(),
    ),
}


def build_eq_specs(config: OptimizationConfig) -> Tuple[List[BiquadSpec], float]:
    """Assemble scaled headphone calibration + taste EQ filters and safe headroom preamp."""
    specs: List[BiquadSpec] = []

    profile = EQ_PROFILES.get(config.eq_profile, EQ_PROFILES["none"])
    strength = float(config.eq_strength)
    if profile.filters and strength > 1e-4:
        for f in profile.filters:
            specs.append(
                BiquadSpec(
                    filter_type=f.filter_type,
                    fc=f.fc,
                    gain_db=f.gain_db * strength,
                    q=f.q,
                )
            )

    # Personal taste shelves/bells on top of headphone calibration
    if abs(config.sub_bass_db) > 1e-4:
        specs.append(BiquadSpec("LSC", 48.0, config.sub_bass_db, 0.72))
    if abs(config.bass_warmth_db) > 1e-4:
        specs.append(BiquadSpec("PK", 115.0, config.bass_warmth_db, 0.85))
    if abs(config.vocal_clarity_db) > 1e-4:
        specs.append(BiquadSpec("PK", 2800.0, config.vocal_clarity_db, 1.10))
    if abs(config.treble_air_db) > 1e-4:
        specs.append(BiquadSpec("HSC", 9500.0, config.treble_air_db, 0.70))

    if not specs:
        return [], 0.0

    # Compute exact peak boost across 20 Hz .. 20 kHz to set safe negative preamp
    _, raw_mag_db = evaluate_frequency_response(specs, sample_rate=48000, preamp_db=0.0, num_points=256)
    max_boost_db = float(np.max(raw_mag_db))
    preamp_db = -max(0.0, max_boost_db) - 0.3 if max_boost_db > 0.0 else 0.0
    return specs, round(preamp_db, 2)


def apply_headphone_eq(
    audio: np.ndarray,
    sample_rate: int,
    config: OptimizationConfig,
) -> np.ndarray:
    """Apply the configured Sony WH-ULT900N + taste parametric EQ to stereo/mono audio."""
    specs, preamp_db = build_eq_specs(config)
    if not specs:
        return np.asarray(audio, dtype=np.float64)
    sos = build_cascade_sos(specs, sample_rate)
    return apply_sos(audio, sos, preamp_db=preamp_db)


def get_eq_curve(
    config: OptimizationConfig,
    sample_rate: int = 48000,
    num_points: int = 128,
) -> Dict[str, object]:
    """Return EQ frequency response data (including un-preamped curve for clean UI plotting)."""
    specs, preamp_db = build_eq_specs(config)
    if not specs:
        freqs = np.geomspace(20.0, 20000.0, num_points)
        zeros = np.zeros_like(freqs)
        return {
            "freqs": [round(float(f), 1) for f in freqs],
            "gain_db": [0.0 for _ in zeros],
            "gain_with_preamp_db": [0.0 for _ in zeros],
            "preamp_db": 0.0,
            "filter_count": 0,
        }

    freqs, mag_db = evaluate_frequency_response(
        specs, sample_rate=sample_rate, preamp_db=0.0, num_points=num_points
    )
    mag_pre = mag_db + preamp_db
    return {
        "freqs": [round(float(f), 1) for f in freqs],
        "gain_db": [round(float(g), 2) for g in mag_db],
        "gain_with_preamp_db": [round(float(g), 2) for g in mag_pre],
        "preamp_db": preamp_db,
        "filter_count": len(specs),
    }
