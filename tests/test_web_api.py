"""End-to-end API tests for opt-audio Studio web server."""

from pathlib import Path
import time
import numpy as np
from fastapi.testclient import TestClient

from opt_audio.config import CURATED_PRESETS
from opt_audio.io_audio import encode_audio
from opt_audio.web.app import create_app


def _write_demo_mp3(path: Path) -> None:
    sr = 48000
    t = np.arange(sr * 2) / sr
    left = 0.25 * np.sin(2 * np.pi * 110 * t) + 0.15 * np.sin(2 * np.pi * 2200 * t)
    right = 0.25 * np.sin(2 * np.pi * 110 * t) + 0.15 * np.sin(2 * np.pi * 3100 * t)
    encode_audio(np.column_stack([left, right]), sr, path, output_format="mp3", bitrate_kbps=192)


def test_web_api_full_flow(tmp_path: Path):
    app = create_app(cache_dir=tmp_path / "cache")
    client = TestClient(app)

    # 1. Index HTML & Meta
    r = client.get("/")
    assert r.status_code == 200
    assert "WH-ULT900N" in r.text

    meta = client.get("/api/meta").json()
    assert "ult900n_hifi_3d" in meta["presets"]
    assert "oratory1990_harman" in meta["eq_profiles"]

    # 2. EQ Curve
    cfg = CURATED_PRESETS["ult900n_hifi_3d"].config.model_dump()
    r = client.post("/api/eq-curve", json=cfg)
    assert r.status_code == 200
    eq = r.json()
    assert len(eq["freqs"]) == 128
    assert eq["preamp_db"] <= 0.0

    # 3. Upload MP3
    mp3_file = tmp_path / "track1.mp3"
    _write_demo_mp3(mp3_file)
    with mp3_file.open("rb") as f:
        r = client.post("/api/tracks/upload", files={"files": ("track1.mp3", f, "audio/mpeg")})
    assert r.status_code == 200
    added = r.json()["added"]
    assert len(added) == 1
    track_id = added[0]["id"]

    # 4. Scan local folder
    music_dir = tmp_path / "local_music"
    music_dir.mkdir()
    _write_demo_mp3(music_dir / "track2.mp3")

    r = client.get("/api/fs/browse", params={"path": str(music_dir)})
    assert r.status_code == 200
    assert r.json()["audio_count"] == 1

    r = client.post("/api/tracks/scan-folder", json={"folder_path": str(music_dir), "recursive": False})
    assert r.status_code == 200
    assert r.json()["found"] == 1
    track2_id = r.json()["added"][0]["id"]

    # 5. Render synchronized A/B preview & fetch both WAVs
    r = client.post(
        "/api/preview",
        json={
            "track_id": track_id,
            "config": cfg,
            "start_sec": 0.0,
            "duration_sec": 5.0,
            "loudness_match_original": True,
        },
    )
    assert r.status_code == 200
    prev = r.json()
    assert client.get(prev["original_url"]).status_code == 200
    assert client.get(prev["optimized_url"]).status_code == 200

    # 6. Batch optimize both tracks into explicit output folder
    out_dir = tmp_path / "optimized_out"
    r = client.post(
        "/api/jobs/optimize",
        json={
            "track_ids": [track_id, track2_id],
            "config": cfg,
            "output_dir": str(out_dir),
        },
    )
    assert r.status_code == 200
    job_id = r.json()["job_id"]

    # Poll until complete
    deadline = time.time() + 30.0
    job = None
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in {"done", "error"}:
            break
        time.sleep(0.1)

    assert job is not None
    assert job["status"] == "done", f"Job failed: {job}"
    assert len(job["items"]) == 2
    assert all(it["status"] == "done" for it in job["items"])
    assert len(list(out_dir.glob("*.flac"))) == 2

    # Download single file & ZIP archive
    assert client.get(f"/api/jobs/{job_id}/download/0").status_code == 200
    r_zip = client.get(f"/api/jobs/{job_id}/download-zip")
    assert r_zip.status_code == 200
    assert len(r_zip.content) > 1000
