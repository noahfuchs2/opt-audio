"""Lossless-minded yt-dlp downloader (avoids lossy MP3 re-encoding) + optional auto-optimization."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional
import os

from opt_audio.config import OptimizationConfig
from opt_audio.io_audio import get_ffmpeg_executable, is_supported_audio_file
from opt_audio.pipeline import OptimizationResult, optimize_file


@dataclass
class DownloadItemResult:
    source_path: Path
    optimized_path: Optional[Path] = None
    optimization: Optional[OptimizationResult] = None
    title: str = ""


def download_from_youtube(
    url: str,
    output_dir: Path | str,
    auto_optimize: bool = True,
    config: Optional[OptimizationConfig] = None,
    keep_original: bool = True,
    progress_cb: Optional[Callable[[str, float], None]] = None,
) -> List[DownloadItemResult]:
    """Download highest-quality native YouTube audio (Opus/M4A) via yt-dlp without MP3 transcode loss.

    Optionally optimizes downloaded track(s) immediately with the provided OptimizationConfig.
    """
    import yt_dlp

    out_dir = Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = out_dir / "_raw_yt" if (auto_optimize and not keep_original) else out_dir
    raw_dir.mkdir(parents=True, exist_ok=True)

    ffmpeg_exe = get_ffmpeg_executable()
    downloaded_files: List[tuple[Path, str]] = []

    def _hook(d: dict) -> None:
        status = d.get("status")
        if status == "downloading" and progress_cb:
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            pct = (done / total) * 0.5 if total > 0 else 0.1
            fname = Path(d.get("filename", "")).name
            progress_cb(f"Lade herunter: {fname}", min(0.5, pct))
        elif status == "finished":
            fp = d.get("filename")
            if fp:
                if progress_cb:
                    progress_cb(f"Download abgeschlossen: {Path(fp).name}", 0.52)

    def _pp_hook(d: dict) -> None:
        if d.get("status") == "finished":
            info = d.get("info_dict") or {}
            fp = info.get("filepath") or info.get("_filename")
            title = info.get("title") or (Path(fp).stem if fp else "")
            if fp and Path(fp).exists() and is_supported_audio_file(Path(fp)):
                p = Path(fp)
                if all(existing != p for existing, _ in downloaded_files):
                    downloaded_files.append((p, title))

    ydl_opts = {
        # Prefer best native Opus (webm/opus) or M4A (AAC) without lossy transcoding to MP3!
        "format": "bestaudio[acodec=opus]/bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": str(raw_dir / "%(artist,uploader)s - %(title)s.%(ext)s"),
        "ffmpeg_location": os.path.dirname(ffmpeg_exe),
        "noplaylist": False,
        "ignoreerrors": True,
        "writethumbnail": True,
        "addmetadata": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [_hook],
        "postprocessor_hooks": [_pp_hook],
        "postprocessors": [
            {
                # Remux/extract audio keeping native codec ('best' = zero quality loss!)
                "key": "FFmpegExtractAudio",
                "preferredcodec": "best",
                "preferredquality": "0",
            },
            {"key": "FFmpegMetadata", "add_metadata": True},
            {"key": "EmbedThumbnail", "already_have_thumbnail": False},
        ],
    }

    if progress_cb:
        progress_cb("Starte yt-dlp (bestes natives Audio ohne MP3-Verlust)...", 0.05)

    before_files = set(raw_dir.glob("*"))
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)

    # Fallback discovery in case postprocessor_hooks didn't catch a file
    if not downloaded_files:
        after_files = set(raw_dir.glob("*"))
        new_files = sorted(
            [p for p in (after_files - before_files) if is_supported_audio_file(p)],
            key=lambda p: p.stat().st_mtime,
        )
        for p in new_files:
            downloaded_files.append((p, p.stem))

    if not downloaded_files and info is not None:
        # Check if file already existed in directory
        entries = info.get("entries") if isinstance(info, dict) and "entries" in info else [info]
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            req = entry.get("requested_downloads") or []
            for rd in req:
                fp = rd.get("filepath")
                if fp and Path(fp).exists():
                    downloaded_files.append((Path(fp), entry.get("title") or Path(fp).stem))

    results: List[DownloadItemResult] = []
    cfg = config or OptimizationConfig()

    total_items = max(1, len(downloaded_files))
    for idx, (src_path, title) in enumerate(downloaded_files):
        item = DownloadItemResult(source_path=src_path, title=title)
        if auto_optimize:
            opt_name = f"{src_path.stem}_opt.{cfg.output_format}"
            opt_path = out_dir / opt_name

            def _opt_progress(p: float, msg: str) -> None:
                if progress_cb:
                    base = 0.55 + (idx / total_items) * 0.45
                    span = 0.45 / total_items
                    progress_cb(f"[{idx + 1}/{total_items}] {msg}", base + p * span)

            res = optimize_file(src_path, opt_path, cfg, progress_cb=_opt_progress)
            item.optimized_path = res.output_path
            item.optimization = res
            if not keep_original:
                try:
                    src_path.unlink(missing_ok=True)
                except Exception:
                    pass
        results.append(item)

    if progress_cb:
        progress_cb(f"Fertig ({len(results)} Track(s))", 1.0)

    return results
