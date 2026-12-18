"""Catalog builders that ingest metadata from open-source 3D libraries into SQLite.

No 3D model binary files are ever downloaded during build—only lightweight metadata
catalogs (CSVs / JSON / JSONL) so the index can cover 130k–1.1M+ models locally
while fetching actual .glb/.zip files strictly on demand.
"""

from __future__ import annotations

import concurrent.futures
import csv
import datetime as dt
import gzip
import hashlib
import json
import re
import subprocess
import sys
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any, Callable, Iterator

from .config import (
    ABO_GLB_BASE_URL,
    ABO_MODELS_CSV_URL,
    GSO_API_BASE_URL,
    HSSD_GLB_BASE_URL,
    KHRONOS_INDEX_URL,
    KHRONOS_RAW_BASE_URL,
    OBJAVERSE_BASE_URL,
    OBJAVERSE_LVIS_URL,
    OBJAVERSE_METADATA_BASE_URL,
    OBJAVERSE_PATHS_URL,
    OPENGAMEART_REPOS,
    PARTNET_MOBILITY_API_URL,
    PARTNET_MOBILITY_BASE_URL,
    SOZAI_BUNDLE_URL,
    THREEDSCANS_MEDIA_API_URL,
    TRELLIS_BASE_URL,
    TRELLIS_FILES,
    cached_download,
    find_bundled_data,
    get_cache_dir,
    http_get_json,
)
from .schema import AssetRecord, clear_source, init_db, insert_assets, rebuild_fts

# Increase CSV field size limit for rich TRELLIS-500K caption JSON arrays
csv.field_size_limit(min(sys.maxsize, 10_000_000))

DEFAULT_GROUPS = [
    "sozai",
    "abo",
    "smithsonian",
    "gso",
    "khronos",
    "threedscans",
    "opengameart",
    "partnet_mobility",
    "objaverse_lvis",
    "hssd",
    "3dfuture",
    "toys4k",
]

# Full build replaces bare objaverse_lvis with full 800k Objaverse 1.0 metadata (with real
# Sketchfab licences, tags, polycounts, thumbnails), enriches with TRELLIS-500K captions &
# aesthetic scores, and adds ~300k GitHub 3D models -> ~1.1M+ indexed assets.
ALL_GROUPS = [
    "sozai",
    "abo",
    "smithsonian",
    "gso",
    "khronos",
    "threedscans",
    "opengameart",
    "partnet_mobility",
    "hssd",
    "3dfuture",
    "toys4k",
    "objaverse_full",
    "trellis_sketchfab",
    "trellis_github",
]

SOZAI_SUBSOURCES = [
    "polyhaven",
    "ambientcg",
    "mint",
    "kaykit",
    "polygonalmind",
    "opensourceavatars",
    "nasa",
    "kenney",
    "quaternius",
    "megascans",
]

SKETCHFAB_LICENSE_MAP: dict[str, tuple[str, bool, bool]] = {
    "cc0": ("CC0-1.0", True, True),
    "by": ("CC-BY-4.0", True, True),
    "by-sa": ("CC-BY-SA-4.0", True, True),
    "by-nd": ("CC-BY-ND-4.0", True, False),
    "by-nc": ("CC-BY-NC-4.0", False, False),
    "by-nc-sa": ("CC-BY-NC-SA-4.0", False, False),
    "by-nc-nd": ("CC-BY-NC-ND-4.0", False, False),
}


def _log(msg: str) -> None:
    print(f"[open3d-hub] {msg}", file=sys.stderr, flush=True)


def _decompress_zst(path: Path) -> bytes:
    """Decompress .zst using Python 3.14 stdlib compression.zstd, optional zstandard, or zstd CLI."""
    raw = path.read_bytes()
    try:
        from compression import zstd  # type: ignore[import-not-found]

        return zstd.decompress(raw)
    except ImportError:
        pass
    try:
        import zstandard  # type: ignore[import-not-found]

        return zstandard.ZstdDecompressor().decompress(raw)
    except ImportError:
        pass
    proc = subprocess.run(["zstd", "-dc", str(path)], capture_output=True, check=True)
    return proc.stdout


def _parse_captions(raw: str) -> tuple[str, str]:
    """Parse TRELLIS-500K JSON-encoded captions list -> (short_title, full_description)."""
    if not raw or not raw.strip():
        return "", ""
    try:
        items = json.loads(raw)
        if isinstance(items, list) and items:
            strs = [str(x).strip() for x in items if str(x).strip()]
            if not strs:
                return "", ""
            short = strs[-1] if len(strs[-1]) <= 90 else strs[0][:90]
            desc = strs[0]
            return short.rstrip("."), desc
    except Exception:
        pass
    clean = raw.strip()
    return clean[:80], clean


def _parse_float(val: Any) -> float | None:
    try:
        if val is None or val == "":
            return None
        return float(val)
    except (ValueError, TypeError):
        return None


def _parse_int(val: Any) -> int | None:
    try:
        if val is None or val == "":
            return None
        return int(float(val))
    except (ValueError, TypeError):
        return None


def _github_blob_to_raw(url: str) -> str:
    """Convert github.com/{owner}/{repo}/blob/{ref}/{path} to raw.githubusercontent.com."""
    m = re.match(r"^https://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.*)$", url)
    if not m:
        return url
    owner, repo, ref, path = m.groups()
    return f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path}"


def _load_objaverse_paths(refresh: bool = False) -> dict[str, str]:
    path_gz = cached_download(OBJAVERSE_PATHS_URL, "objaverse_object_paths.json.gz", refresh=refresh)
    with gzip.open(path_gz, "rt", encoding="utf-8") as f:
        return json.load(f)


def _pick_sketchfab_thumb(meta: dict[str, Any]) -> str | None:
    thumbs = (meta.get("thumbnails") or {}).get("images") or []
    if not thumbs:
        return None
    # Prefer 256-720px width thumbnail
    sorted_t = sorted(thumbs, key=lambda x: abs(int(x.get("width") or 0) - 512))
    return sorted_t[0].get("url")


def build_sozai(conn: Any, refresh: bool = False) -> dict[str, int]:
    """Ingest the published sozai-search-mcp catalog (10 sources, ~47k assets)."""
    _log("Fetching sozai-search-mcp published catalog...")
    zip_path = cached_download(SOZAI_BUNDLE_URL, "sozai-data-2026.12.11.zip", refresh=refresh)

    for src in SOZAI_SUBSOURCES:
        clear_source(conn, src)

    counts: dict[str, int] = {}

    def _iter_records() -> Iterator[AssetRecord]:
        with zipfile.ZipFile(zip_path, "r") as zf:
            with zf.open("records.jsonl.gz") as raw_gz:
                with gzip.open(raw_gz, "rt", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        d = json.loads(line)
                        src = d["source"]
                        counts[src] = counts.get(src, 0) + 1
                        lic = d.get("licence") or "Unknown"
                        acquire_raw = d.get("acquire") or "direct"
                        if src in ("kenney", "quaternius"):
                            acquire = "local_kit"
                        elif src == "megascans":
                            acquire = "manual"
                        else:
                            acquire = acquire_raw

                        commercial_ok = (
                            bool(d.get("redistributable"))
                            or "CC0" in lic
                            or "CC-BY" in lic
                            or src == "nasa"
                        )
                        yield AssetRecord(
                            id=d["id"],
                            source=src,
                            source_id=d["source_id"],
                            title=d.get("title") or d["source_id"],
                            url=d.get("url") or "",
                            authors=d.get("authors") or [],
                            licence=lic,
                            commercial_ok=commercial_ok,
                            redistributable=bool(d.get("redistributable")),
                            credit=d.get("credit") or "",
                            kind=d.get("kind") or "model",
                            style=d.get("style"),
                            creation=d.get("creation"),
                            category=d.get("category") or "",
                            tags=d.get("tags") or [],
                            description=d.get("description") or "",
                            size_x=_parse_float(d.get("size_x")),
                            size_y=_parse_float(d.get("size_y")),
                            size_z=_parse_float(d.get("size_z")),
                            polycount=_parse_int(d.get("polycount")),
                            max_texture_px=_parse_int(d.get("max_texture_px")),
                            popularity=_parse_float(d.get("popularity")),
                            tileable=d.get("tileable"),
                            rigged=d.get("rigged"),
                            animated=d.get("animated"),
                            thumbnail_url=d.get("thumbnail_url"),
                            acquire=acquire,
                            downloads=d.get("downloads") or {},
                            attributes=d.get("attributes") or {},
                            published=d.get("published"),
                        )

    total = insert_assets(conn, _iter_records())
    _log(f"Indexed sozai: {total:,} assets across {len(counts)} sources")
    return counts


def build_abo(conn: Any, refresh: bool = False) -> dict[str, int]:
    """Ingest Amazon Berkeley Objects (7,953 PBR .glb models, CC-BY 4.0)."""
    _log("Fetching Amazon Berkeley Objects (ABO) metadata + TRELLIS captions...")
    csv_gz = cached_download(ABO_MODELS_CSV_URL, "abo_3dmodels.csv.gz", refresh=refresh)
    trellis_abo = cached_download(
        TRELLIS_BASE_URL + TRELLIS_FILES["abo"], "trellis_abo.csv", refresh=refresh
    )

    captions_by_path: dict[str, tuple[str, str, float | None, str]] = {}
    with trellis_abo.open("r", encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f):
            fid = (row.get("file_identifier") or "").strip()
            if not fid:
                continue
            title, desc = _parse_captions(row.get("captions") or "")
            score = _parse_float(row.get("aesthetic_score"))
            sha = (row.get("sha256") or "").strip()
            captions_by_path[fid] = (title, desc, score, sha)

    clear_source(conn, "abo")

    def _iter_records() -> Iterator[AssetRecord]:
        with gzip.open(csv_gz, "rt", encoding="utf-8", errors="replace") as f:
            for row in csv.DictReader(f):
                model_id = (row.get("3dmodel_id") or "").strip()
                rel_path = (row.get("path") or "").strip()
                if not model_id or not rel_path:
                    continue
                cap = captions_by_path.get(rel_path)
                title = cap[0] if cap and cap[0] else f"ABO Product {model_id}"
                desc = cap[1] if cap else ""
                aesthetic = cap[2] if cap else None
                sha = cap[3] if cap else ""
                glb_url = ABO_GLB_BASE_URL + rel_path
                yield AssetRecord(
                    id=f"abo:{model_id}",
                    source="abo",
                    source_id=model_id,
                    title=title,
                    url="https://amazon-berkeley-objects.s3.amazonaws.com/index.html",
                    authors=["Amazon Berkeley Objects"],
                    licence="CC-BY-4.0",
                    commercial_ok=True,
                    redistributable=True,
                    credit=f"Amazon Berkeley Objects ({model_id}), CC-BY-4.0",
                    kind="model",
                    style="photoreal",
                    creation="modeled",
                    category="Household & Product 3D",
                    tags=["abo", "pbr", "product", "furniture"],
                    description=desc,
                    size_x=_parse_float(row.get("extent_x")),
                    size_y=_parse_float(row.get("extent_y")),
                    size_z=_parse_float(row.get("extent_z")),
                    polycount=_parse_int(row.get("faces")),
                    max_texture_px=_parse_int(row.get("image_width_max")),
                    aesthetic_score=aesthetic,
                    acquire="direct",
                    downloads={"main": f"{model_id}.glb", "url": glb_url},
                    attributes={
                        "vertices": _parse_int(row.get("vertices")),
                        "materials": _parse_int(row.get("materials")),
                        "textures": _parse_int(row.get("textures")),
                        "sha256": sha,
                    },
                )

    total = insert_assets(conn, _iter_records())
    _log(f"Indexed abo: {total:,} models")
    return {"abo": total}


def build_smithsonian(conn: Any, refresh: bool = False) -> dict[str, int]:
    """Ingest Smithsonian 3D Open Access catalog (2,407 CC0 .glb scans)."""
    bundled = find_bundled_data("smithsonian.jsonl.gz")
    if bundled is None:
        raise FileNotFoundError(
            "Bundled smithsonian.jsonl.gz not found. Ensure catalogs/smithsonian.jsonl.gz is present."
        )
    _log(f"Indexing Smithsonian 3D from {bundled.name}...")
    clear_source(conn, "smithsonian")

    def _iter_records() -> Iterator[AssetRecord]:
        with gzip.open(bundled, "rt", encoding="utf-8") as f:
            for idx, line in enumerate(f):
                line = line.strip()
                if not line:
                    continue
                d = json.loads(line)
                url = d["url"]
                sha = d.get("sha256") or f"si-{idx}"
                sid = sha[:16]
                filename = urllib.parse.unquote(url.rsplit("/", 1)[-1])
                title = (d.get("title") or "").strip() or filename.rsplit(".", 1)[0].replace("_", " ")
                yield AssetRecord(
                    id=f"smithsonian:{sid}",
                    source="smithsonian",
                    source_id=sid,
                    title=title,
                    url="https://3d.si.edu/",
                    authors=["Smithsonian Institution"],
                    licence="CC0-1.0",
                    commercial_ok=True,
                    redistributable=True,
                    credit=f"Smithsonian 3D Digitization ({title}), CC0 1.0",
                    kind="model",
                    style="photoreal",
                    creation="scanned",
                    category="Museum & Historical Scans",
                    tags=["smithsonian", "scan", "museum", "artifact", "cc0"],
                    description=f"Smithsonian Institution 3D scan: {title}.",
                    acquire="direct",
                    downloads={"main": filename, "url": url},
                    attributes={"sha256": sha, "file_type": d.get("file_type", "glb")},
                )

    total = insert_assets(conn, _iter_records())
    _log(f"Indexed smithsonian: {total:,} models")
    return {"smithsonian": total}


def build_gso(conn: Any, refresh: bool = False) -> dict[str, int]:
    """Ingest Google Scanned Objects (1,033 CC-BY 4.0 scans) via Gazebo Fuel API."""
    cache_file = get_cache_dir() / "gso_models.json.gz"
    if cache_file.exists() and not refresh:
        with gzip.open(cache_file, "rt", encoding="utf-8") as f:
            raw_models = json.load(f)
    else:
        _log("Fetching Google Scanned Objects (GSO) index from Gazebo Fuel API...")
        raw_models = []
        page = 1
        while True:
            url = f"{GSO_API_BASE_URL}?page={page}&per_page=100"
            batch = http_get_json(url, timeout=30)
            if not batch:
                break
            raw_models.extend(batch)
            if len(batch) < 100:
                break
            page += 1
            if page > 30:
                break
        with gzip.open(cache_file, "wt", encoding="utf-8") as f:
            json.dump(raw_models, f, ensure_ascii=False)

    clear_source(conn, "gso")

    def _iter_records() -> Iterator[AssetRecord]:
        for m in raw_models:
            name = (m.get("name") or "").strip()
            if not name:
                continue
            version = m.get("version") or 1
            enc_name = urllib.parse.quote(name, safe="")
            zip_url = f"{GSO_API_BASE_URL}/{enc_name}/{version}/{enc_name}.zip"
            page_url = f"https://app.gazebosim.org/GoogleResearch/fuel/models/{enc_name}"
            thumb = f"{GSO_API_BASE_URL}/{enc_name}/{version}/files/thumbnails/1.png"
            title = name.replace("_", " ")
            cats = m.get("categories") or []
            tags = list(m.get("tags") or []) + [c.lower() for c in cats if isinstance(c, str)]
            yield AssetRecord(
                id=f"gso:{name}",
                source="gso",
                source_id=name,
                title=title,
                url=page_url,
                authors=["Google Research"],
                licence="CC-BY-4.0",
                commercial_ok=True,
                redistributable=True,
                credit=f"Google Scanned Objects ({title}), CC-BY-4.0",
                kind="model",
                style="photoreal",
                creation="scanned",
                category=", ".join(cats) if cats else "Household Scanned Objects",
                tags=["gso", "scanned", *tags],
                description=(m.get("description") or "").strip(),
                popularity=_parse_float(m.get("downloads")),
                thumbnail_url=thumb,
                acquire="zip",
                downloads={"zip_url": zip_url, "main": f"{name}.zip"},
                attributes={"filesize": m.get("filesize"), "version": version},
                published=(m.get("upload_date") or "")[:10] or None,
            )

    total = insert_assets(conn, _iter_records())
    _log(f"Indexed gso: {total:,} models")
    return {"gso": total}


def build_khronos(conn: Any, refresh: bool = False) -> dict[str, int]:
    """Ingest Khronos Group official glTF 2.0 Sample Assets (~157 PBR models)."""
    _log("Fetching Khronos glTF Sample Assets index...")
    idx_file = cached_download(KHRONOS_INDEX_URL, "khronos_model_index.json", refresh=refresh)
    items = json.loads(idx_file.read_text(encoding="utf-8"))
    clear_source(conn, "khronos")

    def _iter_records() -> Iterator[AssetRecord]:
        for item in items:
            name = (item.get("name") or "").strip()
            if not name:
                continue
            variants = item.get("variants") or {}
            enc = urllib.parse.quote(name, safe="")
            if "glTF-Binary" in variants:
                fname = variants["glTF-Binary"]
                dl_url = f"{KHRONOS_RAW_BASE_URL}{enc}/glTF-Binary/{urllib.parse.quote(fname, safe='/')}"
                dl = {"main": fname, "url": dl_url}
            elif "glTF-Embedded" in variants:
                fname = variants["glTF-Embedded"]
                dl_url = f"{KHRONOS_RAW_BASE_URL}{enc}/glTF-Embedded/{urllib.parse.quote(fname, safe='/')}"
                dl = {"main": fname, "url": dl_url}
            else:
                continue
            screenshot = item.get("screenshot")
            thumb = (
                f"{KHRONOS_RAW_BASE_URL}{enc}/{urllib.parse.quote(screenshot, safe='/')}"
                if screenshot
                else None
            )
            tags = [str(t).lower() for t in (item.get("tags") or [])]
            label = (item.get("label") or name).strip()
            yield AssetRecord(
                id=f"khronos:{name}",
                source="khronos",
                source_id=name,
                title=label,
                url=f"https://github.com/KhronosGroup/glTF-Sample-Assets/tree/main/Models/{enc}",
                authors=["Khronos Group / Contributors"],
                licence="CC0 / CC-BY-4.0 (see model README)",
                commercial_ok=True,
                redistributable=True,
                credit=f"Khronos glTF Sample Assets ({label})",
                kind="model",
                style="photoreal",
                creation="modeled",
                category="PBR Reference & Showcase",
                tags=["khronos", "gltf", "pbr", *tags],
                description=f"Official Khronos glTF 2.0 sample asset: {label}.",
                thumbnail_url=thumb,
                acquire="direct",
                downloads=dl,
                attributes={"variants": list(variants.keys())},
            )

    total = insert_assets(conn, _iter_records())
    _log(f"Indexed khronos: {total:,} models")
    return {"khronos": total}


def build_threedscans(conn: Any, refresh: bool = False) -> dict[str, int]:
    """Ingest ThreeDScans museum-grade CC0 sculpture scans (~127 .stl.zip files)."""
    cache_file = get_cache_dir() / "threedscans_media.json.gz"
    if cache_file.exists() and not refresh:
        with gzip.open(cache_file, "rt", encoding="utf-8") as f:
            items = json.load(f)
    else:
        _log("Fetching ThreeDScans CC0 sculpture catalog...")
        items = []
        page = 1
        while page <= 10:
            url = f"{THREEDSCANS_MEDIA_API_URL}?per_page=100&page={page}&mime_type=application/zip"
            try:
                batch = http_get_json(url, timeout=30)
            except Exception:
                break
            if not batch:
                break
            items.extend(batch)
            if len(batch) < 100:
                break
            page += 1
        with gzip.open(cache_file, "wt", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False)

    clear_source(conn, "threedscans")

    def _iter_records() -> Iterator[AssetRecord]:
        for item in items:
            src_url = (item.get("source_url") or "").strip()
            if not src_url or not src_url.lower().endswith(".zip"):
                continue
            mid = str(item.get("id") or "")
            raw_title = ((item.get("title") or {}).get("rendered") or "").strip()
            title = re.sub(r"\.(stl|obj|zip)$", "", raw_title, flags=re.IGNORECASE).replace("_", " ").strip()
            if not title:
                title = Path(urllib.parse.urlparse(src_url).path).stem
            yield AssetRecord(
                id=f"threedscans:{mid}",
                source="threedscans",
                source_id=mid,
                title=title,
                url=item.get("link") or "https://threedscans.com/",
                authors=["ThreeDScans (Oliver Laric)"],
                licence="CC0-1.0",
                commercial_ok=True,
                redistributable=True,
                credit=f"ThreeDScans ({title}), CC0 / Public Domain",
                kind="model",
                style="photoreal",
                creation="scanned",
                category="Sculptures & Statues",
                tags=["threedscans", "sculpture", "statue", "scan", "stl", "cc0"],
                description=f"High-resolution museum sculpture 3D scan: {title}.",
                acquire="zip",
                downloads={"zip_url": src_url, "main": Path(urllib.parse.urlparse(src_url).path).name},
                published=(item.get("date") or "")[:10] or None,
            )

    total = insert_assets(conn, _iter_records())
    _log(f"Indexed threedscans: {total:,} models")
    return {"threedscans": total}


def build_opengameart(conn: Any, refresh: bool = False) -> dict[str, int]:
    """Ingest OpenGameArt 3D assets (CC0, CC-BY 3.0, CC-BY 4.0) from Hugging Face JSONL mirrors."""
    _log("Fetching OpenGameArt CC0 + CC-BY 3D asset indexes...")
    clear_source(conn, "opengameart")
    seen: set[str] = set()

    def _iter_records() -> Iterator[AssetRecord]:
        for hf_repo, lic_label in OPENGAMEART_REPOS:
            safe_slug = hf_repo.replace("/", "_")
            zst_url = f"https://huggingface.co/datasets/{hf_repo}/resolve/main/3D_Art.jsonl.zst"
            zst_path = cached_download(zst_url, f"{safe_slug}_3d.jsonl.zst", refresh=refresh)
            raw_text = _decompress_zst(zst_path).decode("utf-8", errors="replace")
            for line in raw_text.splitlines():
                line = line.strip()
                if not line:
                    continue
                d = json.loads(line)
                page_url = (d.get("url") or "").strip()
                if not page_url or page_url in seen:
                    continue
                files_list = d.get("files") or []
                valid_files = [f for f in files_list if isinstance(f, dict) and f.get("url", "").startswith("https://")]
                if not valid_files:
                    continue
                seen.add(page_url)
                slug = page_url.rstrip("/").rsplit("/", 1)[-1]
                sid = f"{slug}_{hashlib.sha1(page_url.encode()).hexdigest()[:6]}"
                title = (d.get("title") or slug).strip()
                author = (d.get("author") or "OpenGameArt Creator").strip()
                tags = [str(t).lower() for t in (d.get("tags") or []) if t]
                previews = d.get("preview_images") or []
                thumb = previews[0] if previews else None
                desc = (d.get("description") or "").strip()[:500]
                collections = d.get("collections") or []
                category = collections[0] if collections else "OpenGameArt 3D"
                # Prefer direct 3D formats or zip archives
                files_map = {
                    (f.get("name") or Path(urllib.parse.urlparse(f["url"]).path).name): f["url"]
                    for f in valid_files
                }
                yield AssetRecord(
                    id=f"opengameart:{sid}",
                    source="opengameart",
                    source_id=sid,
                    title=title,
                    url=page_url,
                    authors=[author],
                    licence=lic_label,
                    commercial_ok=True,
                    redistributable=True,
                    credit=f"{title} by {author} on OpenGameArt ({lic_label})",
                    kind="model",
                    style="lowpoly",
                    creation="modeled",
                    category=category,
                    tags=["opengameart", *tags],
                    description=desc,
                    thumbnail_url=thumb,
                    acquire="direct",
                    downloads={"files": files_map, "main": next(iter(files_map.keys()))},
                    attributes={"collections": collections[:5], "licenses_raw": d.get("licenses") or []},
                )

    total = insert_assets(conn, _iter_records())
    _log(f"Indexed opengameart: {total:,} 3D packs (CC0 / CC-BY)")
    return {"opengameart": total}


def build_partnet_mobility(conn: Any, refresh: bool = False) -> dict[str, int]:
    """Ingest PartNet-Mobility articulated 3D objects (2,350 URDF+OBJ models on HF)."""
    cache_file = get_cache_dir() / "partnet_mobility_meta.json"
    if cache_file.exists() and not refresh:
        info = json.loads(cache_file.read_text(encoding="utf-8"))
    else:
        _log("Fetching PartNet-Mobility catalog from Hugging Face API...")
        info = http_get_json(PARTNET_MOBILITY_API_URL, timeout=30)
        cache_file.write_text(json.dumps(info), encoding="utf-8")

    clear_source(conn, "partnet_mobility")
    siblings = info.get("siblings") or []

    def _iter_records() -> Iterator[AssetRecord]:
        for s in siblings:
            fname = s.get("rfilename") or ""
            if not fname.endswith(".zip"):
                continue
            sid = fname[:-4]
            yield AssetRecord(
                id=f"partnet_mobility:{sid}",
                source="partnet_mobility",
                source_id=sid,
                title=f"PartNet-Mobility Articulated Object {sid}",
                url="https://huggingface.co/datasets/sapien-sim/PartNetMobility",
                authors=["PartNet-Mobility / SAPIEN"],
                licence="PartNet-Mobility Academic / Non-Commercial (HF gated)",
                commercial_ok=False,
                redistributable=False,
                credit=f"PartNet-Mobility ({sid}, SAPIEN)",
                kind="model",
                style="photoreal",
                creation="modeled",
                category="Articulated Interactive Objects (URDF)",
                tags=["partnet", "mobility", "articulated", "urdf", "robotics", "interactive"],
                description=f"Articulated 3D object #{sid} with kinematic joints and URDF mesh parts.",
                rigged=True,
                acquire="hf_token",
                downloads={"zip_url": PARTNET_MOBILITY_BASE_URL + fname, "main": fname},
            )

    total = insert_assets(conn, _iter_records())
    _log(f"Indexed partnet_mobility: {total:,} articulated models")
    return {"partnet_mobility": total}


def build_objaverse_lvis(conn: Any, refresh: bool = False) -> dict[str, int]:
    """Ingest Objaverse 1.0 LVIS (~46,207 directly downloadable .glb models across 1,156 categories)."""
    _log("Fetching Objaverse 1.0 LVIS annotations + object-paths...")
    lvis_gz = cached_download(OBJAVERSE_LVIS_URL, "objaverse_lvis.json.gz", refresh=refresh)
    paths = _load_objaverse_paths(refresh=refresh)

    with gzip.open(lvis_gz, "rt", encoding="utf-8") as f:
        lvis_map: dict[str, list[str]] = json.load(f)

    uid_cats: dict[str, list[str]] = {}
    for cat, uids in lvis_map.items():
        clean_cat = cat.replace("_", " ")
        for uid in uids:
            uid_cats.setdefault(uid, []).append(clean_cat)

    clear_source(conn, "objaverse")

    def _iter_records() -> Iterator[AssetRecord]:
        for uid, cats in uid_cats.items():
            rel_path = paths.get(uid)
            if not rel_path:
                continue
            primary = cats[0]
            glb_url = OBJAVERSE_BASE_URL + rel_path
            yield AssetRecord(
                id=f"objaverse:{uid}",
                source="objaverse",
                source_id=uid,
                title=f"{primary} ({uid[:8]})",
                url=f"https://sketchfab.com/3d-models/{uid}",
                authors=["Objaverse 1.0 / Sketchfab Community"],
                licence="Mixed-CC (run build --sources objaverse_full for exact licence)",
                commercial_ok=False,
                redistributable=False,
                credit=f"Objaverse 1.0 ({uid}, https://sketchfab.com/3d-models/{uid})",
                kind="model",
                style=None,
                creation="modeled",
                category=primary,
                tags=["objaverse", "lvis", *[c.lower() for c in cats]],
                description=f"Objaverse 1.0 LVIS object in categories: {', '.join(cats)}.",
                acquire="direct",
                downloads={"main": f"{uid}.glb", "url": glb_url, "hf_path": rel_path},
                attributes={"lvis_categories": cats},
            )

    total = insert_assets(conn, _iter_records())
    _log(f"Indexed objaverse (LVIS): {total:,} directly downloadable .glb models")
    return {"objaverse": total}


def build_objaverse_full(conn: Any, refresh: bool = False) -> dict[str, int]:
    """Ingest ALL ~798,759 Objaverse 1.0 models with full Sketchfab metadata & verified CC licences."""
    _log("Fetching Objaverse 1.0 paths, LVIS tags, and 160 metadata shards (~577 MB total, parallel)...")
    paths = _load_objaverse_paths(refresh=refresh)
    lvis_gz = cached_download(OBJAVERSE_LVIS_URL, "objaverse_lvis.json.gz", refresh=refresh)
    with gzip.open(lvis_gz, "rt", encoding="utf-8") as f:
        lvis_map: dict[str, list[str]] = json.load(f)
    uid_lvis: dict[str, list[str]] = {}
    for cat, uids in lvis_map.items():
        clean = cat.replace("_", " ")
        for u in uids:
            uid_lvis.setdefault(u, []).append(clean)

    shard_dir = get_cache_dir() / "objaverse_meta"
    shard_dir.mkdir(parents=True, exist_ok=True)
    shard_names = [f"000-{i:03d}.json.gz" for i in range(160)]

    def _fetch_shard(name: str) -> Path:
        return cached_download(
            OBJAVERSE_METADATA_BASE_URL + name,
            f"objaverse_meta/{name}",
            refresh=refresh,
            timeout=120,
        )

    shard_paths: list[Path] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        futs = [pool.submit(_fetch_shard, n) for n in shard_names]
        for i, fut in enumerate(concurrent.futures.as_completed(futs), 1):
            shard_paths.append(fut.result())
            if i % 40 == 0 or i == len(shard_names):
                _log(f"  Downloaded {i}/{len(shard_names)} Objaverse metadata shards")

    shard_paths.sort()
    clear_source(conn, "objaverse")

    def _iter_records() -> Iterator[AssetRecord]:
        for sp in shard_paths:
            with gzip.open(sp, "rt", encoding="utf-8", errors="replace") as f:
                chunk: dict[str, dict[str, Any]] = json.load(f)
            for uid, m in chunk.items():
                rel_path = paths.get(uid)
                if not rel_path:
                    continue
                raw_lic = (m.get("license") or "").lower().strip()
                lic_label, comm_ok, redist = SKETCHFAB_LICENSE_MAP.get(
                    raw_lic, (raw_lic or "Sketchfab-CC", False, False)
                )
                title = (m.get("name") or uid).strip()
                desc = (m.get("description") or "").strip()[:500]
                user = m.get("user") or {}
                author = (user.get("displayName") or user.get("username") or "Sketchfab Creator").strip()
                cats = [c.get("name") for c in (m.get("categories") or []) if isinstance(c, dict) and c.get("name")]
                lvis_cats = uid_lvis.get(uid) or []
                raw_tags = [
                    t.get("slug") or t.get("name")
                    for t in (m.get("tags") or [])
                    if isinstance(t, dict) and (t.get("slug") or t.get("name"))
                ]
                tags = ["objaverse", *[str(x).lower() for x in (raw_tags[:12] + lvis_cats)]]
                category = ", ".join(cats[:2]) if cats else (lvis_cats[0] if lvis_cats else "Objaverse 3D")
                anim_count = _parse_int(m.get("animationCount")) or 0
                glb_url = OBJAVERSE_BASE_URL + rel_path
                viewer_url = m.get("viewerUrl") or f"https://sketchfab.com/3d-models/{uid}"
                yield AssetRecord(
                    id=f"objaverse:{uid}",
                    source="objaverse",
                    source_id=uid,
                    title=title,
                    url=viewer_url,
                    authors=[author],
                    licence=lic_label,
                    commercial_ok=comm_ok,
                    redistributable=redist,
                    credit=f"{title} by {author} ({viewer_url}), {lic_label}",
                    kind="model",
                    style=None,
                    creation="modeled",
                    category=category,
                    tags=tags,
                    description=desc,
                    polycount=_parse_int(m.get("faceCount")),
                    popularity=_parse_float(m.get("likeCount")),
                    animated=anim_count > 0,
                    thumbnail_url=_pick_sketchfab_thumb(m),
                    acquire="direct",
                    downloads={"main": f"{uid}.glb", "url": glb_url, "hf_path": rel_path},
                    attributes={
                        "vertices": _parse_int(m.get("vertexCount")),
                        "animations": anim_count,
                        "lvis": lvis_cats,
                    },
                    published=(m.get("publishedAt") or "")[:10] or None,
                )

    total = insert_assets(conn, _iter_records(), batch_size=10000)
    _log(f"Indexed objaverse (FULL): {total:,} directly downloadable .glb models")
    return {"objaverse": total}


def _build_trellis_csv(
    conn: Any,
    source_name: str,
    csv_key: str,
    *,
    licence: str,
    commercial_ok: bool,
    redistributable: bool,
    acquire: str,
    url_builder: Callable[[str], tuple[str, str, dict[str, Any]]],
    category_default: str,
    authors: list[str],
    credit_prefix: str,
    refresh: bool = False,
) -> dict[str, int]:
    _log(f"Fetching TRELLIS-500K/{TRELLIS_FILES[csv_key]} for {source_name}...")
    csv_path = cached_download(
        TRELLIS_BASE_URL + TRELLIS_FILES[csv_key], f"trellis_{csv_key}.csv", refresh=refresh
    )
    clear_source(conn, source_name)

    def _iter_records() -> Iterator[AssetRecord]:
        with csv_path.open("r", encoding="utf-8", errors="replace") as f:
            for row in csv.DictReader(f):
                fid = (row.get("file_identifier") or "").strip()
                sha = (row.get("sha256") or "").strip()
                if not fid:
                    continue
                title, desc = _parse_captions(row.get("captions") or "")
                score = _parse_float(row.get("aesthetic_score"))
                sid, page_url, downloads = url_builder(fid)
                if not title:
                    title = sid
                actual_acquire = downloads.pop("_acquire", acquire)
                yield AssetRecord(
                    id=f"{source_name}:{sid}",
                    source=source_name,
                    source_id=sid,
                    title=title,
                    url=page_url,
                    authors=authors,
                    licence=licence,
                    commercial_ok=commercial_ok,
                    redistributable=redistributable,
                    credit=f"{credit_prefix} ({sid}), {licence}",
                    kind="model",
                    style=None,
                    creation="modeled",
                    category=category_default,
                    tags=[source_name, "trellis-500k"],
                    description=desc,
                    aesthetic_score=score,
                    acquire=actual_acquire,
                    downloads=downloads,
                    attributes={"sha256": sha, "file_identifier": fid},
                )

    total = insert_assets(conn, _iter_records(), batch_size=10000)
    _log(f"Indexed {source_name}: {total:,} models")
    return {source_name: total}


def build_hssd(conn: Any, refresh: bool = False) -> dict[str, int]:
    def _url(fid: str) -> tuple[str, str, dict[str, Any]]:
        sid = Path(fid).stem
        return (
            sid,
            "https://huggingface.co/datasets/hssd/hssd-models",
            {"main": Path(fid).name, "url": HSSD_GLB_BASE_URL + fid, "hf_path": fid},
        )

    return _build_trellis_csv(
        conn,
        "hssd",
        "hssd",
        licence="HSSD Academic / Non-Commercial (Hugging Face gated)",
        commercial_ok=False,
        redistributable=False,
        acquire="hf_token",
        url_builder=_url,
        category_default="Indoor Scene Furniture & Objects",
        authors=["HSSD / 3dlg-hcvc"],
        credit_prefix="HSSD-200",
        refresh=refresh,
    )


def build_3dfuture(conn: Any, refresh: bool = False) -> dict[str, int]:
    def _url(fid: str) -> tuple[str, str, dict[str, Any]]:
        sid = fid.rsplit("/", 1)[-1]
        return (
            sid,
            "https://tianchi.aliyun.com/specials/promotion/alibaba-3d-future",
            {"archive_member": fid, "portal": "https://tianchi.aliyun.com/specials/promotion/alibaba-3d-future"},
        )

    return _build_trellis_csv(
        conn,
        "3dfuture",
        "3dfuture",
        licence="Alibaba 3D-FUTURE Academic License (Non-Commercial)",
        commercial_ok=False,
        redistributable=False,
        acquire="local_kit",
        url_builder=_url,
        category_default="Interior Furniture CAD",
        authors=["Alibaba / 3D-FUTURE"],
        credit_prefix="3D-FUTURE",
        refresh=refresh,
    )


def build_toys4k(conn: Any, refresh: bool = False) -> dict[str, int]:
    def _url(fid: str) -> tuple[str, str, dict[str, Any]]:
        sid = fid.replace("/", "_").rsplit(".", 1)[0]
        return (
            sid,
            "https://github.com/rehg-lab/lowshot-shapebias/tree/main/toys4k",
            {"archive_member": fid, "portal": "https://github.com/rehg-lab/lowshot-shapebias/tree/main/toys4k"},
        )

    return _build_trellis_csv(
        conn,
        "toys4k",
        "toys4k",
        licence="Toys4K Academic / CC-BY (verify upstream)",
        commercial_ok=False,
        redistributable=False,
        acquire="local_kit",
        url_builder=_url,
        category_default="Objects & Toys",
        authors=["Toys4K / Rehg Lab"],
        credit_prefix="Toys4K",
        refresh=refresh,
    )


def build_trellis_sketchfab(conn: Any, refresh: bool = False) -> dict[str, int]:
    """Enrich existing Objaverse 1.0 rows with TRELLIS-500K captions & aesthetic scores,
    and insert any extra Sketchfab records as objaverse_curated."""
    _log("Fetching TRELLIS-500K/ObjaverseXL_sketchfab.csv (~168k curated models)...")
    csv_path = cached_download(
        TRELLIS_BASE_URL + TRELLIS_FILES["objaverse_sketchfab"],
        "trellis_objaverse_sketchfab.csv",
        refresh=refresh,
    )
    paths = _load_objaverse_paths(refresh=refresh)

    existing_uids = {
        r[0] for r in conn.execute("SELECT source_id FROM assets WHERE source = 'objaverse'").fetchall()
    }
    clear_source(conn, "objaverse_curated")

    updates: list[tuple[Any, ...]] = []
    extra_records: list[AssetRecord] = []
    enriched = 0

    with csv_path.open("r", encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f):
            fid = (row.get("file_identifier") or "").strip()
            if not fid:
                continue
            uid = fid.rstrip("/").rsplit("/", 1)[-1]
            title, desc = _parse_captions(row.get("captions") or "")
            score = _parse_float(row.get("aesthetic_score"))
            sha = (row.get("sha256") or "").strip()

            if uid in existing_uids:
                # Enrich existing Objaverse 1.0 record while preserving real Sketchfab licence & polycount
                updates.append((score, desc, f"objaverse:{uid}"))
                enriched += 1
                if len(updates) >= 10000:
                    conn.executemany(
                        """
                        UPDATE assets
                        SET aesthetic_score = COALESCE(?, aesthetic_score),
                            description = CASE WHEN ? != '' THEN ? ELSE description END
                        WHERE id = ?
                        """,
                        [(s, d, d, aid) for s, d, aid in updates],
                    )
                    updates.clear()
                continue

            rel_path = paths.get(uid)
            if rel_path:
                acq = "direct"
                dl = {"main": f"{uid}.glb", "url": OBJAVERSE_BASE_URL + rel_path, "hf_path": rel_path}
            else:
                acq = "manual"
                dl = {"sketchfab_url": fid}
            extra_records.append(
                AssetRecord(
                    id=f"objaverse_curated:{uid}",
                    source="objaverse_curated",
                    source_id=uid,
                    title=title or uid,
                    url=fid,
                    authors=["Objaverse-XL / Sketchfab Community"],
                    licence="Mixed-CC (check Sketchfab URL before commercial use)",
                    commercial_ok=False,
                    redistributable=False,
                    credit=f"Objaverse-XL Sketchfab ({uid}, {fid})",
                    kind="model",
                    category="Curated 3D Models (Objaverse / Sketchfab)",
                    tags=["objaverse", "trellis-500k"],
                    description=desc,
                    aesthetic_score=score,
                    acquire=acq,
                    downloads=dl,
                    attributes={"sha256": sha},
                )
            )

    if updates:
        conn.executemany(
            """
            UPDATE assets
            SET aesthetic_score = COALESCE(?, aesthetic_score),
                description = CASE WHEN ? != '' THEN ? ELSE description END
            WHERE id = ?
            """,
            [(s, d, d, aid) for s, d, aid in updates],
        )
    inserted = insert_assets(conn, extra_records, batch_size=10000)
    _log(f"TRELLIS Sketchfab: enriched {enriched:,} objaverse rows, added {inserted:,} objaverse_curated rows")
    return {"objaverse_enriched": enriched, "objaverse_curated": inserted}


def build_trellis_github(conn: Any, refresh: bool = False) -> dict[str, int]:
    """Ingest curated GitHub 3D models from TRELLIS-500K (~300k models, direct raw GitHub fetch)."""
    def _url(fid: str) -> tuple[str, str, dict[str, Any]]:
        raw_url = _github_blob_to_raw(fid)
        filename = urllib.parse.unquote(raw_url.rsplit("/", 1)[-1])
        parts = fid.replace("https://github.com/", "").split("/")
        repo_slug = f"{parts[0]}_{parts[1]}" if len(parts) >= 2 else "gh"
        h = hashlib.sha1(fid.encode("utf-8")).hexdigest()[:12]
        sid = f"{repo_slug}_{h}"
        return (sid, fid, {"main": filename, "url": raw_url})

    return _build_trellis_csv(
        conn,
        "objaverse_github",
        "objaverse_github",
        licence="Repository License (check GitHub repo before commercial use)",
        commercial_ok=False,
        redistributable=False,
        acquire="direct",
        url_builder=_url,
        category_default="Open GitHub 3D Models",
        authors=["GitHub Community / Objaverse-XL"],
        credit_prefix="Objaverse-XL GitHub",
        refresh=refresh,
    )


BUILDERS: dict[str, Callable[..., dict[str, int]]] = {
    "sozai": build_sozai,
    "abo": build_abo,
    "smithsonian": build_smithsonian,
    "gso": build_gso,
    "khronos": build_khronos,
    "threedscans": build_threedscans,
    "opengameart": build_opengameart,
    "partnet_mobility": build_partnet_mobility,
    "objaverse_lvis": build_objaverse_lvis,
    "objaverse_full": build_objaverse_full,
    "hssd": build_hssd,
    "3dfuture": build_3dfuture,
    "toys4k": build_toys4k,
    "trellis_sketchfab": build_trellis_sketchfab,
    "trellis_github": build_trellis_github,
}


def build_index(
    conn: Any,
    groups: list[str] | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    init_db(conn)
    selected = groups or list(DEFAULT_GROUPS)
    unknown = [g for g in selected if g not in BUILDERS]
    if unknown:
        raise ValueError(f"Unknown source group(s): {unknown}. Available: {list(BUILDERS.keys())}")

    summary: dict[str, int] = {}
    for group in selected:
        with conn:
            res = BUILDERS[group](conn, refresh=refresh)
            summary.update(res)

    _log("Rebuilding FTS5 full-text search index...")
    rebuild_fts(conn)

    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    with conn:
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('last_built_utc', ?)", (now,))
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('groups', ?)",
            (json.dumps(selected),),
        )
    total = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
    _log(f"Build complete! Total indexed assets: {total:,}")
    return {"total_assets": total, "built_groups": selected, "counts": summary}
