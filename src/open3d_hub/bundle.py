"""Prebuilt metadata index bundle pack / install & GitHub Releases downloader.

Bundles contain only asset metadata (never 3D model binaries), compressed as
records.jsonl.gz + manifest.json so a 1M+ asset catalog fits in a single ~100 MB
GitHub Release asset and installs locally in seconds.
"""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from . import __version__
from .config import DEFAULT_RELEASE_REPO, download_file, get_cache_dir, http_get_json
from .schema import init_db, rebuild_fts

COLUMNS = [
    "id",
    "source",
    "source_id",
    "title",
    "url",
    "authors",
    "licence",
    "commercial_ok",
    "redistributable",
    "credit",
    "kind",
    "style",
    "creation",
    "category",
    "tags",
    "description",
    "size_x",
    "size_y",
    "size_z",
    "max_dim_m",
    "polycount",
    "max_texture_px",
    "aesthetic_score",
    "popularity",
    "tileable",
    "rigged",
    "animated",
    "thumbnail_url",
    "acquire",
    "downloads",
    "attributes",
    "published",
]


def _log(msg: str) -> None:
    print(f"[open3d-hub] {msg}", file=sys.stderr, flush=True)


def _github_auth_headers() -> dict[str, str]:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        try:
            proc = subprocess.run(
                ["gh", "auth", "token"], capture_output=True, text=True, timeout=5, check=False
            )
            if proc.returncode == 0 and proc.stdout.strip():
                token = proc.stdout.strip()
        except Exception:
            pass
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def pack_bundle(conn: Any, out_zip: str | Path, *, tag: str | None = None) -> dict[str, Any]:
    """Export all rows in `assets` into a portable compressed metadata bundle zip."""
    out_path = Path(out_zip).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    col_sql = ", ".join(COLUMNS)

    by_source: dict[str, int] = {}
    total = 0

    with tempfile.TemporaryDirectory(prefix="open3d_pack_") as td:
        gz_path = Path(td) / "records.jsonl.gz"
        _log("Streaming SQLite catalog into records.jsonl.gz...")
        with gzip.open(gz_path, "wt", encoding="utf-8", compresslevel=6) as gz:
            cur = conn.execute(f"SELECT {col_sql} FROM assets")
            while True:
                rows = cur.fetchmany(10000)
                if not rows:
                    break
                for row in rows:
                    vals = list(row)
                    src = vals[1]
                    by_source[src] = by_source.get(src, 0) + 1
                    gz.write(json.dumps(vals, separators=(",", ":"), ensure_ascii=False) + "\n")
                    total += 1
                    if total % 200000 == 0:
                        _log(f"  Packed {total:,} records...")

        sha = hashlib.sha256()
        with gz_path.open("rb") as f:
            while chunk := f.read(1024 * 1024):
                sha.update(chunk)

        manifest = {
            "format": "open3d-hub-bundle-v1",
            "version": __version__,
            "tag": tag or f"data-v{__version__}",
            "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "columns": COLUMNS,
            "total_assets": total,
            "by_source": dict(sorted(by_source.items(), key=lambda x: -x[1])),
            "records_sha256": sha.hexdigest(),
            "records_bytes": gz_path.stat().st_size,
        }

        with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_STORED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
            zf.write(gz_path, arcname="records.jsonl.gz")

    size_mb = out_path.stat().st_size / (1024 * 1024)
    _log(f"Packed {total:,} records into {out_path} ({size_mb:.1f} MB)")
    return {"bundle": str(out_path), "size_mb": round(size_mb, 2), "manifest": manifest}


def install_bundle(conn: Any, zip_path: str | Path, *, replace: bool = True) -> dict[str, Any]:
    """Install a prebuilt open3d-hub metadata bundle zip into the local SQLite index."""
    zpath = Path(zip_path).expanduser().resolve()
    init_db(conn)

    with zipfile.ZipFile(zpath, "r") as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        cols = manifest.get("columns") or COLUMNS
        if cols != COLUMNS:
            raise ValueError(f"Bundle column mismatch: expected {len(COLUMNS)} columns")

        placeholders = ",".join("?" for _ in COLUMNS)
        sql = f"INSERT OR REPLACE INTO assets ({', '.join(COLUMNS)}) VALUES ({placeholders})"

        _log(f"Installing {manifest.get('total_assets', 0):,} records from {zpath.name}...")
        total = 0
        batch: list[tuple[Any, ...]] = []
        with conn:
            if replace:
                conn.execute("DELETE FROM assets")
            with zf.open("records.jsonl.gz") as raw_gz:
                with gzip.open(raw_gz, "rt", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        batch.append(tuple(json.loads(line)))
                        if len(batch) >= 10000:
                            conn.executemany(sql, batch)
                            total += len(batch)
                            batch.clear()
                            if total % 200000 == 0:
                                _log(f"  Inserted {total:,} records...")
            if batch:
                conn.executemany(sql, batch)
                total += len(batch)

    _log("Rebuilding FTS5 full-text search index...")
    rebuild_fts(conn)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    with conn:
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('last_built_utc', ?)", (now,))
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('bundle_tag', ?)",
            (str(manifest.get("tag") or zpath.name),),
        )
    _log(f"Installed bundle complete! Total assets: {total:,}")
    return {"total_assets": total, "manifest": manifest}


def download_release_bundle(
    repo: str = DEFAULT_RELEASE_REPO,
    tag: str = "latest",
    *,
    refresh: bool = False,
) -> Path:
    """Download the latest (or tagged) prebuilt data bundle from GitHub Releases."""
    headers = _github_auth_headers()
    api_url = (
        f"https://api.github.com/repos/{repo}/releases/latest"
        if tag == "latest"
        else f"https://api.github.com/repos/{repo}/releases/tags/{tag}"
    )
    _log(f"Checking GitHub Releases at {repo} ({tag})...")
    rel = http_get_json(api_url, headers=headers, timeout=30)
    assets = rel.get("assets") or []
    target = next(
        (a for a in assets if a.get("name", "").endswith(".zip") and "data" in a.get("name", "")),
        next((a for a in assets if a.get("name", "").endswith(".zip")), None),
    )
    if not target:
        raise FileNotFoundError(f"No data bundle .zip asset found in release {rel.get('tag_name')} of {repo}")

    name = target["name"]
    # Use API asset URL with octet-stream so private releases work seamlessly with Bearer token
    dl_url = target["url"]
    dl_headers = dict(headers)
    dl_headers["Accept"] = "application/octet-stream"
    dest = get_cache_dir() / f"release_{name}"
    if dest.exists() and not refresh and dest.stat().st_size > 0:
        _log(f"Using cached release bundle: {dest}")
        return dest
    _log(f"Downloading {name} ({target.get('size', 0) / (1024*1024):.1f} MB)...")
    return download_file(dl_url, dest, headers=dl_headers, timeout=600, overwrite=True)
