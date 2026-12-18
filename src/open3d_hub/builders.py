"""Catalog builders that ingest metadata from open-source 3D libraries into SQLite.

No 3D model binary files are ever downloaded during build—only lightweight metadata
catalogs (CSVs / JSON / JSONL) so the index can cover 100k–600k+ models locally
while fetching actual .glb/.zip files strictly on demand.
"""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import json
import re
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
    OBJAVERSE_BASE_URL,
    OBJAVERSE_LVIS_URL,
    OBJAVERSE_PATHS_URL,
    SOZAI_BUNDLE_URL,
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
    "objaverse_lvis",
    "hssd",
    "3dfuture",
    "toys4k",
]

ALL_GROUPS = [
    *DEFAULT_GROUPS,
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


def _log(msg: str) -> None:
    print(f"[open3d-hub] {msg}", file=sys.stderr, flush=True)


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
            # TRELLIS captions go from longest detailed caption to shortest summary at the end
            short = strs[-1] if len(strs[-1]) <= 90 else strs[0][:90]
            # Keep the richest description plus compact variants for FTS coverage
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
                            or "Fab Standard" in lic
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
                title = (cap[0] if cap and cap[0] else f"ABO Product {model_id}")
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
    """Ingest Google Scanned Objects (~1,030 CC-BY 4.0 scans) via Gazebo Fuel API."""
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
            if page > 30:  # safety guard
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
                licence="Mixed-CC (check Sketchfab page before commercial use)",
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

    total = insert_assets(conn, _iter_records())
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
    """Ingest curated high-aesthetic Sketchfab models from TRELLIS-500K (~168k models).

    Cross-references against Objaverse 1.0 object-paths so matching models get
    zero-auth direct .glb HTTPS downloads straight from Hugging Face.
    """
    paths = _load_objaverse_paths(refresh=refresh)

    def _url(fid: str) -> tuple[str, str, dict[str, Any]]:
        uid = fid.rstrip("/").rsplit("/", 1)[-1]
        rel_path = paths.get(uid)
        if rel_path:
            return (
                uid,
                fid,
                {
                    "_acquire": "direct",
                    "main": f"{uid}.glb",
                    "url": OBJAVERSE_BASE_URL + rel_path,
                    "hf_path": rel_path,
                },
            )
        return (uid, fid, {"_acquire": "manual", "sketchfab_url": fid})

    return _build_trellis_csv(
        conn,
        "objaverse_curated",
        "objaverse_sketchfab",
        licence="Mixed-CC (check Sketchfab URL before commercial use)",
        commercial_ok=False,
        redistributable=False,
        acquire="direct",
        url_builder=_url,
        category_default="Curated 3D Models (Objaverse / Sketchfab)",
        authors=["Objaverse / Sketchfab Community"],
        credit_prefix="Objaverse-XL Sketchfab",
        refresh=refresh,
    )


def build_trellis_github(conn: Any, refresh: bool = False) -> dict[str, int]:
    """Ingest curated GitHub 3D models from TRELLIS-500K (~300k models, direct raw GitHub fetch)."""
    def _url(fid: str) -> tuple[str, str, dict[str, Any]]:
        raw_url = _github_blob_to_raw(fid)
        filename = urllib.parse.unquote(raw_url.rsplit("/", 1)[-1])
        # Build stable short ID from repo + hash
        parts = fid.replace("https://github.com/", "").split("/")
        repo_slug = f"{parts[0]}_{parts[1]}" if len(parts) >= 2 else "gh"
        import hashlib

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
    "objaverse_lvis": build_objaverse_lvis,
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
