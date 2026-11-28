"""FastAPI backend for the opt-audio local web studio."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
import os
import shutil
import threading
import time
import uuid
import zipfile

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from opt_audio import __version__
from opt_audio.config import CURATED_PRESETS, OptimizationConfig
from opt_audio.dsp.spatial3d import SPATIAL_MODE_PARAMS
from opt_audio.eq_profiles import EQ_PROFILES, get_eq_curve
from opt_audio.io_audio import (
    SUPPORTED_AUDIO_EXTENSIONS,
    get_audio_quick_info,
    is_supported_audio_file,
)
from opt_audio.pipeline import optimize_file, render_ab_preview


STATIC_DIR = Path(__file__).parent / "static"


@dataclass
class TrackEntry:
    id: str
    path: Path
    source_type: str  # "upload" | "local"
    info: Dict[str, Any]


@dataclass
class JobState:
    id: str
    kind: str  # "optimize" | "download"
    status: str = "pending"  # "pending" | "running" | "done" | "error"
    progress: float = 0.0
    message: str = "Wartet..."
    created_at: float = field(default_factory=time.time)
    output_dir: Optional[str] = None
    items: List[Dict[str, Any]] = field(default_factory=list)
    error: Optional[str] = None


class PreviewRequest(BaseModel):
    track_id: str
    config: OptimizationConfig = Field(default_factory=OptimizationConfig)
    start_sec: float = Field(default=0.0, ge=0.0)
    duration_sec: float = Field(default=35.0, ge=5.0, le=120.0)
    loudness_match_original: bool = True


class FolderScanRequest(BaseModel):
    folder_path: str
    recursive: bool = False


class OptimizeJobRequest(BaseModel):
    track_ids: List[str]
    config: OptimizationConfig = Field(default_factory=OptimizationConfig)
    output_dir: Optional[str] = None
    filename_suffix: str = "_opt"


class DownloadJobRequest(BaseModel):
    url: str
    output_dir: Optional[str] = None
    auto_optimize: bool = True
    keep_original: bool = True
    config: OptimizationConfig = Field(default_factory=OptimizationConfig)


def create_app(cache_dir: Optional[Path] = None) -> FastAPI:
    app = FastAPI(
        title="opt-audio Studio",
        version=__version__,
        description="Audio-Qualitäts-Optimierer & 3D-Spatializer für Sony WH-ULT900N",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    base_cache = Path(
        cache_dir or os.environ.get("OPT_AUDIO_CACHE_DIR") or (Path.cwd() / ".opt_audio_cache")
    ).resolve()
    uploads_dir = base_cache / "uploads"
    previews_dir = base_cache / "previews"
    jobs_dir = base_cache / "jobs"
    downloads_dir = base_cache / "downloads"
    for d in (uploads_dir, previews_dir, jobs_dir, downloads_dir):
        d.mkdir(parents=True, exist_ok=True)

    tracks: Dict[str, TrackEntry] = {}
    jobs: Dict[str, JobState] = {}
    lock = threading.Lock()
    executor = ThreadPoolExecutor(max_workers=max(2, min(4, os.cpu_count() or 2)))

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse)
    def serve_index() -> HTMLResponse:
        index_file = STATIC_DIR / "index.html"
        if not index_file.exists():
            return HTMLResponse("<h1>opt-audio</h1><p>UI static files missing.</p>")
        return HTMLResponse(index_file.read_text(encoding="utf-8"))

    @app.get("/api/meta")
    def get_meta() -> Dict[str, Any]:
        return {
            "version": __version__,
            "supported_extensions": sorted(SUPPORTED_AUDIO_EXTENSIONS),
            "home_dir": str(Path.home()),
            "default_output_dir": str((Path.home() / "Music" / "opt-audio-optimized")),
            "default_download_dir": str((Path.home() / "Music" / "opt-audio-youtube")),
            "presets": {
                pid: p.model_dump() for pid, p in CURATED_PRESETS.items()
            },
            "eq_profiles": {
                pid: {
                    "id": prof.id,
                    "name": prof.name,
                    "source": prof.source,
                    "description": prof.description,
                    "preamp_db": prof.preamp_db,
                    "filter_count": len(prof.filters),
                }
                for pid, prof in EQ_PROFILES.items()
            },
            "spatial_modes": {
                mid: {
                    "id": mid,
                    "depth": params.depth,
                    "stereo_width": params.stereo_width,
                    "crossfeed": params.crossfeed,
                }
                for mid, params in SPATIAL_MODE_PARAMS.items()
            },
        }

    @app.post("/api/eq-curve")
    def api_eq_curve(config: OptimizationConfig) -> Dict[str, Any]:
        return get_eq_curve(config, sample_rate=config.target_sample_rate, num_points=128)

    @app.get("/api/tracks")
    def list_tracks() -> Dict[str, Any]:
        with lock:
            items = [
                {
                    "id": t.id,
                    "source_type": t.source_type,
                    **t.info,
                }
                for t in tracks.values()
            ]
        return {"tracks": items}

    @app.delete("/api/tracks/{track_id}")
    def delete_track(track_id: str) -> Dict[str, Any]:
        with lock:
            entry = tracks.pop(track_id, None)
        if entry is None:
            raise HTTPException(status_code=404, detail="Track nicht gefunden")
        if entry.source_type == "upload":
            try:
                entry.path.unlink(missing_ok=True)
            except Exception:
                pass
        return {"deleted": track_id}

    @app.post("/api/tracks/clear")
    def clear_tracks() -> Dict[str, Any]:
        with lock:
            entries = list(tracks.values())
            tracks.clear()
        for e in entries:
            if e.source_type == "upload":
                try:
                    e.path.unlink(missing_ok=True)
                except Exception:
                    pass
        return {"cleared": len(entries)}

    @app.post("/api/tracks/upload")
    async def upload_tracks(files: List[UploadFile] = File(...)) -> Dict[str, Any]:
        added: List[Dict[str, Any]] = []
        skipped: List[str] = []

        for f in files:
            orig_name = Path(f.filename or "audio.mp3").name
            ext = Path(orig_name).suffix.lower()
            if ext not in SUPPORTED_AUDIO_EXTENSIONS:
                skipped.append(orig_name)
                continue

            tid = uuid.uuid4().hex[:12]
            safe_name = f"{tid}_{orig_name}"
            dst = uploads_dir / safe_name
            with dst.open("wb") as out:
                while True:
                    chunk = await f.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)

            info = get_audio_quick_info(dst)
            info["name"] = orig_name
            if info["title"] == dst.stem:
                info["title"] = Path(orig_name).stem

            entry = TrackEntry(id=tid, path=dst, source_type="upload", info=info)
            with lock:
                tracks[tid] = entry
            added.append({"id": tid, "source_type": "upload", **info})

        return {"added": added, "skipped": skipped}

    @app.get("/api/fs/browse")
    def browse_filesystem(path: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        """Browse local directories for the visual folder picker."""
        target = Path(path).expanduser() if path else Path.home()
        if not target.exists() or not target.is_dir():
            target = Path.home()
        target = target.resolve()

        dirs: List[Dict[str, str]] = []
        audio_count = 0
        try:
            for item in sorted(target.iterdir(), key=lambda p: p.name.lower()):
                if item.name.startswith("."):
                    continue
                if item.is_dir():
                    dirs.append({"name": item.name, "path": str(item)})
                elif is_supported_audio_file(item):
                    audio_count += 1
        except PermissionError:
            pass

        parent = str(target.parent) if target.parent != target else None
        return {
            "current": str(target),
            "parent": parent,
            "audio_count": audio_count,
            "directories": dirs,
        }

    @app.post("/api/tracks/scan-folder")
    def scan_local_folder(req: FolderScanRequest) -> Dict[str, Any]:
        folder = Path(req.folder_path).expanduser().resolve()
        if not folder.exists() or not folder.is_dir():
            raise HTTPException(status_code=400, detail=f"Ordner existiert nicht: {folder}")

        iterator = folder.rglob("*") if req.recursive else folder.glob("*")
        found_files = sorted(
            [p for p in iterator if is_supported_audio_file(p)],
            key=lambda p: str(p).lower(),
        )

        added: List[Dict[str, Any]] = []
        with lock:
            existing_paths = {str(t.path.resolve()): t for t in tracks.values()}

        for fp in found_files[:500]:
            resolved = str(fp.resolve())
            if resolved in existing_paths:
                t = existing_paths[resolved]
                added.append({"id": t.id, "source_type": t.source_type, **t.info})
                continue
            tid = uuid.uuid4().hex[:12]
            info = get_audio_quick_info(fp)
            entry = TrackEntry(id=tid, path=fp, source_type="local", info=info)
            with lock:
                tracks[tid] = entry
            added.append({"id": tid, "source_type": "local", **info})

        return {
            "folder": str(folder),
            "found": len(found_files),
            "added": added,
        }

    @app.post("/api/preview")
    def create_ab_preview(req: PreviewRequest) -> Dict[str, Any]:
        with lock:
            entry = tracks.get(req.track_id)
        if entry is None or not entry.path.exists():
            raise HTTPException(status_code=404, detail="Track nicht gefunden")

        pid = uuid.uuid4().hex[:10]
        orig_file = previews_dir / f"{pid}_orig.wav"
        opt_file = previews_dir / f"{pid}_opt.wav"

        # Clean up old preview files if cache grows beyond 24 files
        old_previews = sorted(previews_dir.glob("*.wav"), key=lambda p: p.stat().st_mtime)
        for stale in old_previews[:-24]:
            try:
                stale.unlink(missing_ok=True)
            except Exception:
                pass

        try:
            report = render_ab_preview(
                entry.path,
                orig_file,
                opt_file,
                req.config,
                start_sec=req.start_sec,
                duration_sec=req.duration_sec,
                loudness_match_original=req.loudness_match_original,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        return {
            "preview_id": pid,
            "track_id": req.track_id,
            "track_name": entry.info.get("name", entry.path.name),
            "original_url": f"/api/preview-audio/{pid}_orig.wav",
            "optimized_url": f"/api/preview-audio/{pid}_opt.wav",
            **report,
        }

    @app.get("/api/preview-audio/{filename}")
    def serve_preview_audio(filename: str) -> FileResponse:
        safe = Path(filename).name
        fp = previews_dir / safe
        if not fp.exists():
            raise HTTPException(status_code=404, detail="Preview-Audio nicht gefunden")
        return FileResponse(str(fp), media_type="audio/wav", filename=safe)

    @app.post("/api/jobs/optimize")
    def start_optimize_job(req: OptimizeJobRequest) -> Dict[str, Any]:
        with lock:
            selected = [tracks[tid] for tid in req.track_ids if tid in tracks]
        if not selected:
            raise HTTPException(status_code=400, detail="Keine gültigen Tracks ausgewählt")

        job_id = uuid.uuid4().hex[:12]
        if req.output_dir and req.output_dir.strip():
            out_dir = Path(req.output_dir).expanduser().resolve()
        else:
            out_dir = (jobs_dir / job_id).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        job = JobState(
            id=job_id,
            kind="optimize",
            status="running",
            progress=0.0,
            message=f"Starte Optimierung von {len(selected)} Datei(en)...",
            output_dir=str(out_dir),
            items=[
                {
                    "index": idx,
                    "track_id": entry.id,
                    "name": entry.info.get("name", entry.path.name),
                    "status": "pending",
                    "progress": 0.0,
                    "stage": "Wartet",
                    "output_name": None,
                    "output_path": None,
                    "elapsed_sec": None,
                    "before": None,
                    "after": None,
                    "error": None,
                }
                for idx, entry in enumerate(selected)
            ],
        )
        with lock:
            jobs[job_id] = job

        def _run_batch() -> None:
            total = len(selected)
            completed = 0

            def _process_one(idx: int, entry: TrackEntry) -> None:
                nonlocal completed
                orig_stem = Path(entry.info.get("name", entry.path.name)).stem
                out_name = f"{orig_stem}{req.filename_suffix}.{req.config.output_format}"
                out_path = out_dir / out_name
                # Avoid colliding filenames in same batch
                if out_path.exists():
                    out_name = f"{orig_stem}{req.filename_suffix}_{idx + 1}.{req.config.output_format}"
                    out_path = out_dir / out_name

                with lock:
                    job.items[idx]["status"] = "running"
                    job.items[idx]["stage"] = "Dekodiere..."

                def _cb(pct: float, stage: str) -> None:
                    with lock:
                        job.items[idx]["progress"] = round(pct, 3)
                        job.items[idx]["stage"] = stage
                        overall = sum(it["progress"] for it in job.items) / float(total)
                        job.progress = round(overall, 3)
                        job.message = f"Optimiere ({completed}/{total}): {entry.info.get('name', '')} – {stage}"

                try:
                    res = optimize_file(entry.path, out_path, req.config, progress_cb=_cb)
                    with lock:
                        completed += 1
                        job.items[idx].update(
                            {
                                "status": "done",
                                "progress": 1.0,
                                "stage": "Fertig",
                                "output_name": res.output_path.name,
                                "output_path": str(res.output_path),
                                "elapsed_sec": round(res.elapsed_sec, 2),
                                "before": res.before.to_dict(),
                                "after": res.after.to_dict(),
                            }
                        )
                        job.progress = round(sum(it["progress"] for it in job.items) / float(total), 3)
                except Exception as exc:
                    with lock:
                        completed += 1
                        job.items[idx].update(
                            {
                                "status": "error",
                                "progress": 1.0,
                                "stage": "Fehler",
                                "error": str(exc),
                            }
                        )

            try:
                futures = [executor.submit(_process_one, idx, entry) for idx, entry in enumerate(selected)]
                for fut in futures:
                    fut.result()
                with lock:
                    errs = sum(1 for it in job.items if it["status"] == "error")
                    job.status = "done" if errs < total else "error"
                    job.progress = 1.0
                    job.message = (
                        f"Fertig! {total - errs}/{total} Datei(en) optimiert."
                        if errs
                        else f"Alle {total} Datei(en) erfolgreich optimiert!"
                    )
            except Exception as exc:
                with lock:
                    job.status = "error"
                    job.error = str(exc)
                    job.message = f"Fehler: {exc}"

        threading.Thread(target=_run_batch, daemon=True).start()
        return {"job_id": job_id, "output_dir": str(out_dir)}

    @app.post("/api/jobs/download")
    def start_download_job(req: DownloadJobRequest) -> Dict[str, Any]:
        url = req.url.strip()
        if not url:
            raise HTTPException(status_code=400, detail="Bitte eine YouTube-URL angeben")

        job_id = uuid.uuid4().hex[:12]
        if req.output_dir and req.output_dir.strip():
            out_dir = Path(req.output_dir).expanduser().resolve()
        else:
            out_dir = (downloads_dir / job_id).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        job = JobState(
            id=job_id,
            kind="download",
            status="running",
            progress=0.02,
            message="Starte yt-dlp Download...",
            output_dir=str(out_dir),
        )
        with lock:
            jobs[job_id] = job

        def _run_dl() -> None:
            from opt_audio.downloader import download_from_youtube

            def _cb(msg: str, pct: float) -> None:
                with lock:
                    job.message = msg
                    job.progress = round(float(pct), 3)

            try:
                results = download_from_youtube(
                    url=url,
                    output_dir=out_dir,
                    auto_optimize=req.auto_optimize,
                    config=req.config,
                    keep_original=req.keep_original,
                    progress_cb=_cb,
                )
                items_payload: List[Dict[str, Any]] = []
                for idx, item in enumerate(results):
                    final_path = item.optimized_path or item.source_path
                    # Register downloaded track in library automatically so user can A/B preview it!
                    if item.source_path.exists():
                        tid = uuid.uuid4().hex[:12]
                        info = get_audio_quick_info(item.source_path)
                        with lock:
                            tracks[tid] = TrackEntry(
                                id=tid,
                                path=item.source_path,
                                source_type="local",
                                info=info,
                            )
                    items_payload.append(
                        {
                            "index": idx,
                            "name": item.title or final_path.name,
                            "status": "done",
                            "progress": 1.0,
                            "stage": "Optimiert" if item.optimized_path else "Heruntergeladen",
                            "output_name": final_path.name,
                            "output_path": str(final_path),
                            "elapsed_sec": round(item.optimization.elapsed_sec, 2) if item.optimization else None,
                            "before": item.optimization.before.to_dict() if item.optimization else None,
                            "after": item.optimization.after.to_dict() if item.optimization else None,
                        }
                    )

                with lock:
                    job.items = items_payload
                    job.status = "done"
                    job.progress = 1.0
                    job.message = f"Fertig! {len(items_payload)} Track(s) geladen & bereit."
            except Exception as exc:
                with lock:
                    job.status = "error"
                    job.error = str(exc)
                    job.message = f"yt-dlp Fehler: {exc}"

        threading.Thread(target=_run_dl, daemon=True).start()
        return {"job_id": job_id, "output_dir": str(out_dir)}

    @app.get("/api/jobs/{job_id}")
    def get_job_status(job_id: str) -> Dict[str, Any]:
        with lock:
            job = jobs.get(job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job nicht gefunden")
            return {
                "id": job.id,
                "kind": job.kind,
                "status": job.status,
                "progress": job.progress,
                "message": job.message,
                "output_dir": job.output_dir,
                "items": job.items,
                "error": job.error,
            }

    @app.get("/api/jobs/{job_id}/download/{item_index}")
    def download_job_file(job_id: str, item_index: int) -> FileResponse:
        with lock:
            job = jobs.get(job_id)
        if job is None or item_index < 0 or item_index >= len(job.items):
            raise HTTPException(status_code=404, detail="Datei nicht gefunden")
        out_path = job.items[item_index].get("output_path")
        if not out_path or not Path(out_path).exists():
            raise HTTPException(status_code=404, detail="Ausgabedatei existiert nicht")
        p = Path(out_path)
        return FileResponse(str(p), filename=p.name)

    @app.get("/api/jobs/{job_id}/download-zip")
    def download_job_zip(job_id: str) -> FileResponse:
        with lock:
            job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job nicht gefunden")
        done_files = [
            Path(it["output_path"])
            for it in job.items
            if it.get("output_path") and Path(it["output_path"]).exists()
        ]
        if not done_files:
            raise HTTPException(status_code=400, detail="Keine fertigen Dateien zum Herunterladen")

        zip_path = jobs_dir / f"{job_id}_optimized.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as zf:
            for fp in done_files:
                zf.write(fp, arcname=fp.name)
        return FileResponse(str(zip_path), media_type="application/zip", filename=f"opt-audio_{job_id}.zip")

    return app


app = create_app()
