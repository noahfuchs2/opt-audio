"""Audio decoding, encoding, resampling, and metadata/cover-art preservation."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional, Tuple
import shutil
import subprocess
import tempfile

import numpy as np
import soundfile as sf


SUPPORTED_AUDIO_EXTENSIONS = {
    ".mp3",
    ".flac",
    ".wav",
    ".m4a",
    ".aac",
    ".opus",
    ".ogg",
    ".webm",
    ".aiff",
    ".aif",
    ".wma",
}


def get_ffmpeg_executable() -> str:
    """Return path to FFmpeg binary (system PATH or bundled imageio-ffmpeg)."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise RuntimeError(
            "FFmpeg nicht gefunden. Bitte installiere ffmpeg oder 'pip install imageio-ffmpeg'."
        ) from exc


def is_supported_audio_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS


def decode_audio(
    input_path: Path | str,
    target_sample_rate: int = 48000,
    max_duration_sec: Optional[float] = None,
    start_sec: float = 0.0,
) -> Tuple[np.ndarray, int]:
    """Decode any supported audio file to stereo float64 array at target_sample_rate."""
    src = Path(input_path)
    if not src.exists():
        raise FileNotFoundError(f"Audio-Datei nicht gefunden: {src}")

    # Fast path for WAV/FLAC when no resampling or slicing is needed
    if (
        src.suffix.lower() in {".wav", ".flac", ".ogg", ".aiff", ".aif"}
        and start_sec <= 0.0
        and max_duration_sec is None
    ):
        try:
            info = sf.info(str(src))
            if info.samplerate == target_sample_rate:
                data, sr = sf.read(str(src), dtype="float64", always_2d=True)
                if data.shape[1] == 1:
                    data = np.repeat(data, 2, axis=1)
                elif data.shape[1] > 2:
                    data = data[:, :2]
                return data, sr
        except Exception:
            pass

    ffmpeg = get_ffmpeg_executable()
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error"]
    if start_sec > 0.0:
        cmd += ["-ss", f"{start_sec:.3f}"]
    cmd += ["-i", str(src)]
    if max_duration_sec is not None and max_duration_sec > 0.0:
        cmd += ["-t", f"{max_duration_sec:.3f}"]
    cmd += [
        "-vn",
        "-ac",
        "2",
        "-ar",
        str(target_sample_rate),
        "-f",
        "f64le",
        "-acodec",
        "pcm_f64le",
        "pipe:1",
    ]

    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"FFmpeg konnte '{src.name}' nicht dekodieren: {err}")

    raw = proc.stdout
    if not raw:
        raise RuntimeError(f"Leere Audio-Daten beim Dekodieren von '{src.name}'.")

    samples = np.frombuffer(raw, dtype="<f8")
    n_frames = len(samples) // 2
    audio = samples[: n_frames * 2].reshape(n_frames, 2).copy()
    return audio, target_sample_rate


def _extract_tags_and_cover(src_path: Path) -> Tuple[Dict[str, str], Optional[Tuple[bytes, str]]]:
    """Extract standard metadata tags and embedded album artwork using mutagen."""
    tags: Dict[str, str] = {}
    cover: Optional[Tuple[bytes, str]] = None
    try:
        import mutagen

        mf = mutagen.File(str(src_path), easy=True)
        if mf is not None and mf.tags:
            for key in ("title", "artist", "album", "albumartist", "date", "genre", "tracknumber"):
                val = mf.tags.get(key)
                if val:
                    tags[key] = str(val[0]) if isinstance(val, list) else str(val)

        # Extract embedded cover art from raw mutagen object
        raw_mf = mutagen.File(str(src_path))
        if raw_mf is not None:
            # ID3 (MP3)
            if hasattr(raw_mf, "tags") and raw_mf.tags is not None:
                for k, v in raw_mf.tags.items():
                    if k.startswith("APIC"):
                        cover = (bytes(v.data), getattr(v, "mime", "image/jpeg") or "image/jpeg")
                        break
                # MP4/M4A covr
                if cover is None and "covr" in raw_mf.tags:
                    covr = raw_mf.tags["covr"]
                    if covr:
                        item = covr[0]
                        mime = "image/png" if getattr(item, "imageformat", 13) == 14 else "image/jpeg"
                        cover = (bytes(item), mime)
            # FLAC pictures
            if cover is None and hasattr(raw_mf, "pictures") and raw_mf.pictures:
                pic = raw_mf.pictures[0]
                cover = (bytes(pic.data), pic.mime or "image/jpeg")
    except Exception:
        pass
    return tags, cover


def _apply_tags_and_cover(
    dst_path: Path,
    tags: Dict[str, str],
    cover: Optional[Tuple[bytes, str]],
) -> None:
    """Write extracted metadata tags and cover art onto the encoded output file."""
    if not tags and cover is None:
        return
    try:
        ext = dst_path.suffix.lower()
        if ext == ".flac":
            from mutagen.flac import FLAC, Picture

            audio = FLAC(str(dst_path))
            for k, v in tags.items():
                audio[k] = v
            if cover is not None:
                pic = Picture()
                pic.type = 3
                pic.mime = cover[1]
                pic.data = cover[0]
                audio.clear_pictures()
                audio.add_picture(pic)
            audio.save()
        elif ext == ".mp3":
            from mutagen.easyid3 import EasyID3
            from mutagen.id3 import APIC, ID3

            try:
                easy = EasyID3(str(dst_path))
            except Exception:
                id3 = ID3()
                id3.save(str(dst_path))
                easy = EasyID3(str(dst_path))
            for k, v in tags.items():
                if k in EasyID3.valid_keys:
                    easy[k] = v
            easy.save()
            if cover is not None:
                id3 = ID3(str(dst_path))
                id3.delall("APIC")
                id3.add(APIC(encoding=3, mime=cover[1], type=3, desc="Cover", data=cover[0]))
                id3.save()
        elif ext in {".m4a", ".mp4"}:
            from mutagen.mp4 import MP4, MP4Cover

            audio = MP4(str(dst_path))
            mp4_map = {
                "title": "\xa9nam",
                "artist": "\xa9ART",
                "album": "\xa9alb",
                "albumartist": "aART",
                "date": "\xa9day",
                "genre": "\xa9gen",
            }
            for k, v in tags.items():
                if k in mp4_map:
                    audio[mp4_map[k]] = [v]
            if cover is not None:
                fmt = MP4Cover.FORMAT_PNG if "png" in cover[1].lower() else MP4Cover.FORMAT_JPEG
                audio["covr"] = [MP4Cover(cover[0], imageformat=fmt)]
            audio.save()
        elif ext in {".opus", ".ogg"}:
            import base64
            from mutagen.flac import Picture
            import mutagen

            audio = mutagen.File(str(dst_path))
            if audio is not None:
                for k, v in tags.items():
                    audio[k] = v
                if cover is not None:
                    pic = Picture()
                    pic.type = 3
                    pic.mime = cover[1]
                    pic.data = cover[0]
                    audio["metadata_block_picture"] = [
                        base64.b64encode(pic.write()).decode("ascii")
                    ]
                audio.save()
    except Exception:
        # Never fail an optimization because of non-standard metadata
        pass


def encode_audio(
    audio: np.ndarray,
    sample_rate: int,
    output_path: Path | str,
    output_format: str = "flac",
    bitrate_kbps: int = 256,
    source_for_metadata: Optional[Path | str] = None,
) -> Path:
    """Encode stereo float64 audio to the requested format and copy metadata/artwork."""
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    data = np.clip(np.asarray(audio, dtype=np.float64), -1.0, 1.0)
    if data.ndim == 1:
        data = np.column_stack([data, data])

    fmt = output_format.lower().lstrip(".")

    # Direct lossless write via soundfile for WAV & FLAC (super fast, 24-bit PCM!)
    if fmt == "wav":
        sf.write(str(dst), data, sample_rate, subtype="PCM_24", format="WAV")
    elif fmt == "flac":
        sf.write(str(dst), data, sample_rate, subtype="PCM_24", format="FLAC")
    else:
        ffmpeg = get_ffmpeg_executable()
        # Pipe 32-bit float PCM into FFmpeg for Opus / AAC / MP3
        pcm_f32 = np.ascontiguousarray(data, dtype="<f4").tobytes()
        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "f32le",
            "-ar",
            str(sample_rate),
            "-ac",
            "2",
            "-i",
            "pipe:0",
        ]
        if fmt == "opus":
            # Opus uses 48 kHz natively
            cmd += ["-c:a", "libopus", "-b:a", f"{bitrate_kbps}k", "-vbr", "on", "-ar", "48000"]
        elif fmt == "m4a":
            cmd += ["-c:a", "aac", "-b:a", f"{bitrate_kbps}k", "-movflags", "+faststart"]
        elif fmt == "mp3":
            cmd += ["-c:a", "libmp3lame", "-b:a", f"{bitrate_kbps}k", "-q:a", "0"]
        else:
            raise ValueError(f"Nicht unterstütztes Ausgabeformat: {fmt}")

        cmd.append(str(dst))
        proc = subprocess.run(cmd, input=pcm_f32, capture_output=True, check=False)
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"FFmpeg Encoding nach {fmt} fehlgeschlagen: {err}")

    if source_for_metadata is not None:
        tags, cover = _extract_tags_and_cover(Path(source_for_metadata))
        _apply_tags_and_cover(dst, tags, cover)

    return dst


def get_audio_quick_info(path: Path | str) -> Dict[str, object]:
    """Read lightweight file info + tags without full audio decoding."""
    src = Path(path)
    tags, cover = _extract_tags_and_cover(src)
    duration = None
    bitrate = None
    sample_rate = None
    try:
        import mutagen

        mf = mutagen.File(str(src))
        if mf is not None and getattr(mf, "info", None) is not None:
            info = mf.info
            duration = round(float(getattr(info, "length", 0.0)), 2) or None
            br = getattr(info, "bitrate", None)
            bitrate = int(round(br / 1000)) if br else None
            sample_rate = getattr(info, "sample_rate", None)
    except Exception:
        pass

    return {
        "name": src.name,
        "path": str(src),
        "extension": src.suffix.lower().lstrip("."),
        "size_bytes": src.stat().st_size if src.exists() else 0,
        "duration_sec": duration,
        "bitrate_kbps": bitrate,
        "sample_rate": sample_rate,
        "title": tags.get("title") or src.stem,
        "artist": tags.get("artist") or "",
        "album": tags.get("album") or "",
        "has_cover": cover is not None,
    }
