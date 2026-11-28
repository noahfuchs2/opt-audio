"""Configuration models and curated presets for opt-audio."""

from __future__ import annotations

from typing import Dict, Literal
from pydantic import BaseModel, Field


EQProfileId = Literal[
    "oratory1990_harman",
    "autoeq_kuulokenurkka",
    "autoeq_rtings",
    "autoeq_kuulokenurkka_passive",
    "none",
]

SpatialMode = Literal[
    "off",
    "studio",
    "concert_3d",
    "cinema_3d",
    "custom",
]

OutputFormat = Literal["flac", "opus", "m4a", "mp3", "wav"]


class OptimizationConfig(BaseModel):
    """Full DSP optimization configuration."""

    # --- Sony WH-ULT900N Headphone Calibration ---
    eq_profile: EQProfileId = Field(
        default="oratory1990_harman",
        description="Measured parametric EQ calibration for Sony WH-ULT900N (ULT WEAR).",
    )
    eq_strength: float = Field(
        default=0.80,
        ge=0.0,
        le=1.25,
        description=(
            "Strength of headphone correction (0.0 = off, 0.8 = balanced with light ULT warmth, "
            "1.0 = full Harman target)."
        ),
    )

    # --- Personal Taste EQ (dB, applied gently on top of calibration) ---
    sub_bass_db: float = Field(default=0.0, ge=-6.0, le=6.0, description="Sub-bass shelf at 45 Hz (dB).")
    bass_warmth_db: float = Field(default=0.0, ge=-6.0, le=6.0, description="Bass warmth around 110 Hz (dB).")
    vocal_clarity_db: float = Field(default=0.5, ge=-6.0, le=6.0, description="Vocal presence around 2.8 kHz (dB).")
    treble_air_db: float = Field(default=0.5, ge=-6.0, le=6.0, description="High-frequency air shelf at 10 kHz (dB).")

    # --- 3D Binaural Spatial Audio ---
    spatial_mode: SpatialMode = Field(
        default="concert_3d",
        description="3D headphone spatialization preset.",
    )
    spatial_depth: float = Field(
        default=0.38,
        ge=0.0,
        le=1.0,
        description="3D early-reflection room depth & externalization (used in custom or scaled).",
    )
    stereo_width: float = Field(
        default=1.18,
        ge=0.5,
        le=1.8,
        description="Mid/Side stereo width above 120 Hz (1.0 = original, >1.0 = wider soundstage).",
    )
    crossfeed: float = Field(
        default=0.22,
        ge=0.0,
        le=0.75,
        description="HRTF head-shadow crossfeed amount for natural out-of-head speaker imaging.",
    )
    bass_mono_hz: float = Field(
        default=120.0,
        ge=0.0,
        le=250.0,
        description="Keep sub-bass below this frequency tight & centered (0 = disabled).",
    )

    # --- Audio Restoration (especially helpful for YouTube / MP3 files) ---
    declip_enabled: bool = Field(
        default=True,
        description="Recover clipped peaks and restore transient headroom.",
    )
    air_exciter: float = Field(
        default=0.28,
        ge=0.0,
        le=1.0,
        description="Psychoacoustic high-frequency harmonic exciter (restores dull MP3/YouTube highs).",
    )
    subsonic_cleanup: bool = Field(
        default=True,
        description="Remove DC offset and inaudible sub-20 Hz rumble to keep bass drivers clean.",
    )

    # --- Loudness & True-Peak Mastering ---
    normalize_loudness: bool = Field(
        default=True,
        description="Normalize integrated loudness to target LUFS (EBU R128 / ITU-R BS.1770-4).",
    )
    target_lufs: float = Field(
        default=-14.0,
        ge=-24.0,
        le=-6.0,
        description="Target integrated loudness in LUFS (-14 LUFS = Spotify/YouTube Hi-Fi standard).",
    )
    true_peak_db: float = Field(
        default=-1.0,
        ge=-3.0,
        le=-0.1,
        description="Maximum True-Peak ceiling in dBTP (prevents Bluetooth/DAC clipping).",
    )

    # --- Output Settings ---
    output_format: OutputFormat = Field(
        default="flac",
        description="Output format. FLAC = lossless (best for LDAC), Opus = small & transparent.",
    )
    output_bitrate_kbps: int = Field(
        default=256,
        ge=96,
        le=320,
        description="Target bitrate in kbps for lossy formats (opus/m4a/mp3).",
    )
    target_sample_rate: int = Field(
        default=48000,
        description="Processing & output sample rate (44100 or 48000 Hz; 48000 matches YouTube/Opus & LDAC).",
    )


class PresetInfo(BaseModel):
    """Named high-level preset for one-click selection."""

    id: str
    name: str
    subtitle: str
    description: str
    config: OptimizationConfig


CURATED_PRESETS: Dict[str, PresetInfo] = {
    "ult900n_hifi_3d": PresetInfo(
        id="ult900n_hifi_3d",
        name="ULT900N Hi-Fi 3D (Empfohlen)",
        subtitle="Ausgewogener Studio-Klang + natürliche 3D-Bühne",
        description=(
            "Kalibriert den bassstarken WH-ULT900N in Richtung Harman-Referenz (80% Stärke, "
            "damit noch angenehmer Punch bleibt), öffnet die Bühne per binauralem 3D-Spatializer "
            "und frischt komprimierte YouTube/MP3-Höhen dezent auf."
        ),
        config=OptimizationConfig(
            eq_profile="oratory1990_harman",
            eq_strength=0.80,
            sub_bass_db=0.5,
            bass_warmth_db=0.0,
            vocal_clarity_db=0.5,
            treble_air_db=0.5,
            spatial_mode="concert_3d",
            spatial_depth=0.38,
            stereo_width=1.18,
            crossfeed=0.22,
            declip_enabled=True,
            air_exciter=0.28,
            normalize_loudness=True,
            target_lufs=-14.0,
            true_peak_db=-1.0,
            output_format="flac",
        ),
    ),
    "ult900n_pure_harman": PresetInfo(
        id="ult900n_pure_harman",
        name="ULT900N Studio-Referenz (Pur)",
        subtitle="100% oratory1990 Harman-Zielkurve + dezentes Studio-Crossfeed",
        description=(
            "Maximale Klarheit, saubere Mitten und präzise Vocals ohne Bass-Überbetonung. "
            "Ideal für Akustik, Jazz, Rock, Klassik und kritisches Hören (ULT-Taste auf AUS)."
        ),
        config=OptimizationConfig(
            eq_profile="oratory1990_harman",
            eq_strength=1.0,
            sub_bass_db=0.0,
            bass_warmth_db=0.0,
            vocal_clarity_db=0.0,
            treble_air_db=0.0,
            spatial_mode="studio",
            spatial_depth=0.18,
            stereo_width=1.05,
            crossfeed=0.28,
            declip_enabled=True,
            air_exciter=0.15,
            normalize_loudness=True,
            target_lufs=-14.0,
            true_peak_db=-1.0,
            output_format="flac",
        ),
    ),
    "ult900n_cinema_3d": PresetInfo(
        id="ult900n_cinema_3d",
        name="ULT900N Immersive 3D Kino",
        subtitle="Weite 3D-Raumklang-Bühne + kontrollierter Tiefbass",
        description=(
            "Maximaler 3D-Effekt mit binauralen Erstreflexionen, breiter Stereo-Bühne und "
            "sauber zentriertem Tiefbass. Toll für Elektronik, Film-Soundtracks, Live-Alben und Pop."
        ),
        config=OptimizationConfig(
            eq_profile="autoeq_kuulokenurkka",
            eq_strength=0.75,
            sub_bass_db=1.5,
            bass_warmth_db=-0.5,
            vocal_clarity_db=1.0,
            treble_air_db=1.0,
            spatial_mode="cinema_3d",
            spatial_depth=0.58,
            stereo_width=1.35,
            crossfeed=0.20,
            declip_enabled=True,
            air_exciter=0.35,
            normalize_loudness=True,
            target_lufs=-14.0,
            true_peak_db=-1.0,
            output_format="flac",
        ),
    ),
    "ult900n_punchy_bass": PresetInfo(
        id="ult900n_punchy_bass",
        name="ULT900N Clean Bass & Hip-Hop/EDM",
        subtitle="Satter, straffer Tiefbass ohne matschige Mitten",
        description=(
            "Zähmt den dröhnenden Mid-Bass (~100–150 Hz) des WH-ULT900N, behält aber "
            "kräftigen Sub-Bass und hebt Stimmen & Hi-Hats klar ab."
        ),
        config=OptimizationConfig(
            eq_profile="autoeq_rtings",
            eq_strength=0.70,
            sub_bass_db=2.0,
            bass_warmth_db=0.0,
            vocal_clarity_db=1.0,
            treble_air_db=0.8,
            spatial_mode="concert_3d",
            spatial_depth=0.32,
            stereo_width=1.16,
            crossfeed=0.18,
            declip_enabled=True,
            air_exciter=0.32,
            normalize_loudness=True,
            target_lufs=-13.0,
            true_peak_db=-1.0,
            output_format="flac",
        ),
    ),
    "youtube_mp3_rescue": PresetInfo(
        id="youtube_mp3_rescue",
        name="YouTube / MP3 Rescue",
        subtitle="Rettet dumpfe, übersteuerte MP3- & YouTube-Rips",
        description=(
            "Stärkere De-Clipping- und Air-Exciter-Restauration für ältere 128–192 kbps MP3s, "
            "kombiniert mit sanfter ULT900N-Korrektur und sauberer -14 LUFS Lautstärke."
        ),
        config=OptimizationConfig(
            eq_profile="oratory1990_harman",
            eq_strength=0.75,
            sub_bass_db=0.0,
            bass_warmth_db=-0.5,
            vocal_clarity_db=1.0,
            treble_air_db=1.2,
            spatial_mode="studio",
            spatial_depth=0.25,
            stereo_width=1.10,
            crossfeed=0.22,
            declip_enabled=True,
            air_exciter=0.52,
            normalize_loudness=True,
            target_lufs=-14.0,
            true_peak_db=-1.0,
            output_format="opus",
            output_bitrate_kbps=256,
        ),
    ),
    "universal_master": PresetInfo(
        id="universal_master",
        name="Universal (Alle Kopfhörer / Boxen)",
        subtitle="Keine Kopfhörer-EQ-Bindung – nur Mastering & dezentes 3D",
        description=(
            "Wenn die Dateien auch auf Lautsprechern, im Auto oder mit anderen Kopfhörern "
            "gehört werden sollen: optimiert Lautheit, Dynamik, Höhen-Frische und Headroom."
        ),
        config=OptimizationConfig(
            eq_profile="none",
            eq_strength=0.0,
            sub_bass_db=0.0,
            bass_warmth_db=0.0,
            vocal_clarity_db=0.3,
            treble_air_db=0.4,
            spatial_mode="off",
            spatial_depth=0.0,
            stereo_width=1.04,
            crossfeed=0.0,
            declip_enabled=True,
            air_exciter=0.22,
            normalize_loudness=True,
            target_lufs=-14.0,
            true_peak_db=-1.0,
            output_format="flac",
        ),
    ),
}
