"""Command-line interface for opt-audio."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import webbrowser

from opt_audio import __version__
from opt_audio.config import CURATED_PRESETS, OptimizationConfig
from opt_audio.dsp.analyzer import analyze_audio
from opt_audio.eq_profiles import EQ_PROFILES
from opt_audio.io_audio import decode_audio, is_supported_audio_file
from opt_audio.pipeline import optimize_file


def _build_config_from_args(args: argparse.Namespace) -> OptimizationConfig:
    if getattr(args, "preset", None) and args.preset in CURATED_PRESETS:
        cfg = CURATED_PRESETS[args.preset].config.model_copy(deep=True)
    else:
        cfg = OptimizationConfig()

    if getattr(args, "eq_profile", None):
        cfg.eq_profile = args.eq_profile
    if getattr(args, "eq_strength", None) is not None:
        cfg.eq_strength = args.eq_strength
    if getattr(args, "spatial", None):
        cfg.spatial_mode = args.spatial
    if getattr(args, "air", None) is not None:
        cfg.air_exciter = args.air
    if getattr(args, "lufs", None) is not None:
        cfg.target_lufs = args.lufs
    if getattr(args, "format", None):
        cfg.output_format = args.format
    if getattr(args, "bitrate", None) is not None:
        cfg.output_bitrate_kbps = args.bitrate
    return cfg


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    url = f"http://{'127.0.0.1' if args.host == '0.0.0.0' else args.host}:{args.port}"
    print(f"opt-audio Studio v{__version__} startet auf {url}")
    if args.open:
        webbrowser.open(url)
    uvicorn.run("opt_audio.web.app:app", host=args.host, port=args.port, reload=args.reload)
    return 0


def cmd_presets(_args: argparse.Namespace) -> int:
    print("Verfügbare Klang-Presets:\n")
    for pid, p in CURATED_PRESETS.items():
        print(f"  {pid:<22} {p.name}")
        print(f"  {'':<22} {p.subtitle}\n")
    print("Verfügbare Sony WH-ULT900N EQ-Profile:\n")
    for pid, prof in EQ_PROFILES.items():
        print(f"  {pid:<28} {prof.name}")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    path = Path(args.input).expanduser().resolve()
    audio, sr = decode_audio(path, target_sample_rate=48000)
    m = analyze_audio(audio, sr)
    print(f"\nAnalyse: {path.name}")
    print(f"  Dauer:            {m.duration_sec:.2f} s ({m.sample_rate} Hz, {m.channels}ch)")
    print(f"  Lautheit:         {m.lufs:.2f} LUFS")
    print(f"  True Peak:        {m.true_peak_db:.2f} dBTP")
    print(f"  Crest / Dynamik:  {m.crest_factor_db:.2f} dB (RMS {m.rms_db:.2f} dBFS)")
    print(f"  Clipping-Samples: {m.clipped_samples}")
    print(f"  Stereo-Korrel.:   {m.stereo_correlation:.3f} (Seitenanteil {m.stereo_width_ratio * 100:.0f}%)")
    print(f"  Spektral-Cutoff:  {m.spectral_cutoff_hz / 1000:.1f} kHz (Air-Energie {m.air_energy_db:.1f} dB)\n")
    return 0


def cmd_optimize(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    cfg = _build_config_from_args(args)

    if src.is_file():
        files = [src]
        base_in = src.parent
    elif src.is_dir():
        it = src.rglob("*") if args.recursive else src.glob("*")
        files = sorted([p for p in it if is_supported_audio_file(p)])
        base_in = src
    else:
        print(f"Fehler: Pfad nicht gefunden: {src}", file=sys.stderr)
        return 1

    if not files:
        print("Keine unterstützten Audio-Dateien gefunden.", file=sys.stderr)
        return 1

    out_arg = Path(args.output).expanduser().resolve() if args.output else None
    print(f"Optimiere {len(files)} Datei(en) · Profil={cfg.eq_profile} ({int(cfg.eq_strength * 100)}%) · 3D={cfg.spatial_mode} · Format={cfg.output_format.upper()}")

    for i, fp in enumerate(files, start=1):
        if out_arg is None:
            dst = fp.with_name(f"{fp.stem}_opt.{cfg.output_format}")
        elif len(files) == 1 and out_arg.suffix:
            dst = out_arg
        else:
            rel = fp.relative_to(base_in)
            dst = (out_arg / rel).with_suffix(f".{cfg.output_format}")

        res = optimize_file(fp, dst, cfg)
        print(
            f"  [{i}/{len(files)}] {fp.name} -> {res.output_path.name} "
            f"({res.before.lufs:.1f} -> {res.after.lufs:.1f} LUFS, "
            f"Peak {res.after.true_peak_db:.1f} dBTP, {res.elapsed_sec:.2f}s)"
        )
    return 0


def cmd_download(args: argparse.Namespace) -> int:
    from opt_audio.downloader import download_from_youtube

    cfg = _build_config_from_args(args)
    out_dir = Path(args.output or "./downloads").expanduser().resolve()

    def _cb(msg: str, pct: float) -> None:
        print(f"  [{int(pct * 100):3d}%] {msg}")

    results = download_from_youtube(
        url=args.url,
        output_dir=out_dir,
        auto_optimize=not args.no_optimize,
        config=cfg,
        keep_original=not args.delete_original,
        progress_cb=_cb,
    )
    print(f"\nFertig: {len(results)} Track(s) in {out_dir}")
    for r in results:
        final = r.optimized_path or r.source_path
        print(f"  - {final.name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="opt-audio",
        description="Audio-Qualitäts-Optimierer, 3D-Spatializer & yt-dlp-Helfer für Sony WH-ULT900N.",
    )
    parser.add_argument("--version", action="version", version=f"opt-audio {__version__}")
    sub = parser.add_subparsers(dest="command")

    # serve
    p_serve = sub.add_parser("serve", help="Lokale Web-Oberfläche (Studio UI) starten")
    p_serve.add_argument("--host", default="127.0.0.1", help="Host-Adresse (Standard: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8765, help="Port (Standard: 8765)")
    p_serve.add_argument("--open", action="store_true", help="Browser automatisch öffnen")
    p_serve.add_argument("--reload", action="store_true", help="Auto-Reload für Entwicklung")
    p_serve.set_defaults(func=cmd_serve)

    # presets
    p_presets = sub.add_parser("presets", help="Alle Presets & WH-ULT900N EQ-Profile anzeigen")
    p_presets.set_defaults(func=cmd_presets)

    # analyze
    p_analyze = sub.add_parser("analyze", help="Audio-Datei analysieren (LUFS, Peak, Cutoff, Stereo)")
    p_analyze.add_argument("input", help="Pfad zur Audio-Datei")
    p_analyze.set_defaults(func=cmd_analyze)

    # optimize
    p_opt = sub.add_parser("optimize", help="Einzelne Datei oder ganzen Ordner optimieren")
    p_opt.add_argument("input", help="Audio-Datei oder Ordner")
    p_opt.add_argument("-o", "--output", help="Ausgabedatei oder Ausgabeordner")
    p_opt.add_argument("-r", "--recursive", action="store_true", help="Unterordner mit einbeziehen")
    p_opt.add_argument("--preset", choices=list(CURATED_PRESETS.keys()), default="ult900n_hifi_3d")
    p_opt.add_argument("--eq-profile", choices=list(EQ_PROFILES.keys()))
    p_opt.add_argument("--eq-strength", type=float)
    p_opt.add_argument("--spatial", choices=["off", "studio", "concert_3d", "cinema_3d", "custom"])
    p_opt.add_argument("--air", type=float, help="Air-Exciter Stärke (0.0 - 1.0)")
    p_opt.add_argument("--lufs", type=float, help="Ziel-Lautheit in LUFS (z.B. -14)")
    p_opt.add_argument("--format", choices=["flac", "opus", "m4a", "mp3", "wav"])
    p_opt.add_argument("--bitrate", type=int, help="Bitrate in kbps für Opus/M4A/MP3")
    p_opt.set_defaults(func=cmd_optimize)

    # download
    p_dl = sub.add_parser("download", help="Mit yt-dlp verlustfrei laden & direkt optimieren")
    p_dl.add_argument("url", help="YouTube / YouTube Music URL")
    p_dl.add_argument("-o", "--output", help="Zielordner (Standard: ./downloads)")
    p_dl.add_argument("--preset", choices=list(CURATED_PRESETS.keys()), default="ult900n_hifi_3d")
    p_dl.add_argument("--format", choices=["flac", "opus", "m4a", "mp3", "wav"])
    p_dl.add_argument("--no-optimize", action="store_true", help="Nur nativ herunterladen, nicht optimieren")
    p_dl.add_argument("--delete-original", action="store_true", help="Original-Download nach Optimierung löschen")
    p_dl.set_defaults(func=cmd_download)

    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        # Default convenience: print help
        parser.print_help()
        return 0
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
