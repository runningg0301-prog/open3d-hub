"""Unified on-demand asset fetcher across all indexed and live 3D sources."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any

from .config import download_file, http_get_json, safe_join
from .glb import pack_gltf_to_glb
from .live import (
    get_blenderkit_asset,
    get_polypizza_asset,
    get_sketchfab_asset,
    resolve_blenderkit_download,
    resolve_sketchfab_download,
)
from .schema import get_asset, search_assets

QUALITY_TO_RES = {"web": "1k", "game": "2k", "film": "4k"}


def _sanitize_filename(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip())
    return clean.strip("._") or "asset"


def _append_credit(dest_dir: Path, title: str, url: str, credit: str) -> bool:
    """Append a deduplicated attribution entry to dest_dir/CREDITS.md."""
    credits_path = dest_dir / "CREDITS.md"
    line = f"- {title} ({url}): {credit}" if url else f"- {title}: {credit}"
    if credits_path.exists():
        existing = credits_path.read_text(encoding="utf-8")
        if line in existing:
            return False
        sep = "" if existing.endswith("\n") else "\n"
        credits_path.write_text(existing + sep + line + "\n", encoding="utf-8")
    else:
        credits_path.write_text(f"# Asset credits\n\n{line}\n", encoding="utf-8")
    return True


def _pick_resolution(available: list[str], preferred: str) -> str:
    order = ["1k", "2k", "4k", "8k", "16k"]
    if preferred in available:
        return preferred
    if preferred in order:
        idx = order.index(preferred)
        for cand in order[idx:] + list(reversed(order[:idx])):
            if cand in available:
                return cand
    return available[0]


def _extract_zip_safely(zip_path: Path, dest_dir: Path) -> list[str]:
    extracted: list[str] = []
    dest_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            norm = member.filename.replace("\\", "/")
            if norm.startswith("__MACOSX/") or "/__MACOSX/" in norm or Path(norm).name.startswith("._"):
                continue
            target = safe_join(dest_dir, member.filename)
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted.append(str(target.relative_to(dest_dir)))
    return extracted


def _fetch_polyhaven(
    asset: dict[str, Any],
    dest_dir: Path,
    *,
    quality: str,
    resolution: str | None,
    fmt: str,
    overwrite: bool,
) -> dict[str, Any]:
    files_api = (asset.get("downloads") or {}).get("files_api")
    if not files_api:
        files_api = f"https://api.polyhaven.com/files/{asset['source_id']}"
    data = http_get_json(files_api, timeout=30)
    pref_res = resolution or QUALITY_TO_RES.get(quality, "2k")
    kind = asset.get("kind") or "model"

    if kind == "hdri":
        hdri_map = data.get("hdri") or {}
        res = _pick_resolution(list(hdri_map.keys()), pref_res)
        fmt_choice = "exr" if fmt == "exr" and "exr" in hdri_map[res] else ("hdr" if "hdr" in hdri_map[res] else next(iter(hdri_map[res])))
        info = hdri_map[res][fmt_choice]
        fname = f"{asset['source_id']}_{res}.{fmt_choice}"
        out = safe_join(dest_dir, fname)
        download_file(info["url"], out, overwrite=overwrite)
        return {"main_file": str(out), "files": [fname]}

    if kind == "model" and "gltf" in data:
        gltf_map = data["gltf"]
        res = _pick_resolution(list(gltf_map.keys()), pref_res)
        entry = gltf_map[res].get("gltf") or next(iter(gltf_map[res].values()))
        main_url = entry["url"]
        includes = entry.get("include") or {}

        if fmt == "gltf":
            sub = safe_join(dest_dir, f"{asset['source_id']}_{res}")
            sub.mkdir(parents=True, exist_ok=True)
            gltf_name = Path(urllib.parse.urlparse(main_url).path).name
            main_out = safe_join(sub, gltf_name)
            download_file(main_url, main_out, overwrite=overwrite)
            files = [str(main_out.relative_to(dest_dir))]
            for rel, meta in includes.items():
                inc_out = safe_join(sub, rel)
                download_file(meta["url"], inc_out, overwrite=overwrite)
                files.append(str(inc_out.relative_to(dest_dir)))
            return {"main_file": str(main_out), "files": files}

        # Default: download gltf + includes into a temp dir and pack into a single .glb
        out_name = f"{asset['source_id']}_{res}.glb"
        out_glb = safe_join(dest_dir, out_name)
        if out_glb.exists() and not overwrite:
            return {"main_file": str(out_glb), "files": [out_name]}
        with tempfile.TemporaryDirectory(prefix="open3d_ph_") as td:
            td_path = Path(td)
            gltf_name = Path(urllib.parse.urlparse(main_url).path).name
            gltf_local = safe_join(td_path, gltf_name)
            download_file(main_url, gltf_local, overwrite=True)
            for rel, meta in includes.items():
                inc_local = safe_join(td_path, rel)
                download_file(meta["url"], inc_local, overwrite=True)
            pack_gltf_to_glb(gltf_local, out_glb)
        return {"main_file": str(out_glb), "files": [out_name]}

    # Material / texture fallback via gltf package or individual map downloads
    if "gltf" in data:
        gltf_map = data["gltf"]
        res = _pick_resolution(list(gltf_map.keys()), pref_res)
        entry = gltf_map[res].get("gltf") or next(iter(gltf_map[res].values()))
        sub = safe_join(dest_dir, f"{asset['source_id']}_{res}")
        sub.mkdir(parents=True, exist_ok=True)
        files = []
        main_url = entry["url"]
        main_out = safe_join(sub, Path(urllib.parse.urlparse(main_url).path).name)
        download_file(main_url, main_out, overwrite=overwrite)
        files.append(str(main_out.relative_to(dest_dir)))
        for rel, meta in (entry.get("include") or {}).items():
            inc_out = safe_join(sub, rel)
            download_file(meta["url"], inc_out, overwrite=overwrite)
            files.append(str(inc_out.relative_to(dest_dir)))
        return {"main_file": str(main_out), "files": files}

    raise RuntimeError(f"Unsupported Poly Haven download layout for {asset['id']}: keys={list(data.keys())}")


def _fetch_ambientcg(
    asset: dict[str, Any],
    dest_dir: Path,
    *,
    quality: str,
    resolution: str | None,
    overwrite: bool,
) -> dict[str, Any]:
    zips = (asset.get("downloads") or {}).get("zips") or []
    if not zips:
        raise RuntimeError(f"No zip download records found for {asset['id']}")
    want_res = (resolution or QUALITY_TO_RES.get(quality, "2k")).upper()
    want_fmt = "PNG" if quality == "film" else "JPG"
    chosen = None
    for z in zips:
        attr = (z.get("attributes") or "").upper()
        if want_res in attr and want_fmt in attr:
            chosen = z
            break
    if chosen is None:
        for z in zips:
            if want_res in (z.get("attributes") or "").upper():
                chosen = z
                break
    chosen = chosen or zips[0]

    sub = safe_join(dest_dir, _sanitize_filename(asset["source_id"]))
    with tempfile.TemporaryDirectory(prefix="open3d_acg_") as td:
        zpath = Path(td) / "pack.zip"
        download_file(chosen["url"], zpath, overwrite=True)
        extracted = _extract_zip_safely(zpath, sub)
    main = next((f for f in extracted if f.lower().endswith((".glb", ".gltf", ".obj", ".hdr", ".exr"))), extracted[0])
    return {
        "main_file": str(sub / main),
        "files": [f"{sub.name}/{f}" for f in extracted],
    }


def _fetch_zip_asset(
    asset: dict[str, Any],
    dest_dir: Path,
    *,
    headers: dict[str, str] | None = None,
    overwrite: bool,
) -> dict[str, Any]:
    zip_url = (asset.get("downloads") or {}).get("zip_url")
    if not zip_url:
        raise RuntimeError(f"Missing zip_url for {asset['id']}")
    sub = safe_join(dest_dir, _sanitize_filename(asset["source_id"]))
    with tempfile.TemporaryDirectory(prefix="open3d_zip_") as td:
        zpath = Path(td) / "asset.zip"
        download_file(zip_url, zpath, headers=headers, overwrite=True)
        extracted = _extract_zip_safely(zpath, sub)
    if not extracted:
        raise RuntimeError(f"Downloaded zip archive was empty for {asset['id']}")
    main = next(
        (f for f in extracted if f.lower().endswith((".glb", ".gltf", ".obj", ".stl", ".dae", ".urdf"))),
        extracted[0],
    )
    return {
        "main_file": str(sub / main),
        "files": [f"{sub.name}/{f}" for f in extracted],
    }


def _fetch_direct_files(
    asset: dict[str, Any],
    dest_dir: Path,
    *,
    headers: dict[str, str] | None = None,
    overwrite: bool,
) -> dict[str, Any]:
    dl = asset.get("downloads") or {}
    if dl.get("url"):
        fname = dl.get("main") or Path(urllib.parse.urlparse(dl["url"]).path).name or f"{asset['source_id']}.glb"
        out = safe_join(dest_dir, Path(fname).name)
        download_file(dl["url"], out, headers=headers, overwrite=overwrite)
        return {"main_file": str(out), "files": [out.name]}

    files_map = dl.get("files") or {}
    if files_map:
        main_rel = dl.get("main") or next(iter(files_map.keys()))
        saved: list[str] = []
        main_out: Path | None = None
        if len(files_map) == 1:
            only_rel, only_url = next(iter(files_map.items()))
            out = safe_join(dest_dir, Path(only_rel).name)
            download_file(only_url, out, headers=headers, overwrite=overwrite)
            return {"main_file": str(out), "files": [out.name]}
        sub = safe_join(dest_dir, _sanitize_filename(asset["source_id"]))
        for rel, url in files_map.items():
            out = safe_join(sub, rel)
            download_file(url, out, headers=headers, overwrite=overwrite)
            saved.append(str(out.relative_to(dest_dir)))
            if rel == main_rel:
                main_out = out
        return {"main_file": str(main_out or sub), "files": saved}

    raise RuntimeError(f"No direct download URLs present for {asset['id']}")


def _fetch_from_local_kit(asset: dict[str, Any], dest_dir: Path, local_dir: Path) -> dict[str, Any]:
    dl = asset.get("downloads") or {}
    member = dl.get("member") or dl.get("archive_member") or asset["source_id"]
    target_stem = Path(member).name

    # Check direct files inside local_dir
    for p in local_dir.rglob(target_stem):
        if p.is_file():
            out = safe_join(dest_dir, p.name)
            shutil.copy2(p, out)
            return {"main_file": str(out), "files": [out.name]}

    # Check zip archives inside local_dir
    for zp in local_dir.rglob("*.zip"):
        try:
            with zipfile.ZipFile(zp, "r") as zf:
                for name in zf.namelist():
                    if name.endswith(member) or Path(name).name == target_stem:
                        out = safe_join(dest_dir, Path(name).name)
                        out.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(name, "r") as src, out.open("wb") as dst:
                            shutil.copyfileobj(src, dst)
                        return {"main_file": str(out), "files": [out.name]}
        except zipfile.BadZipFile:
            continue

    raise FileNotFoundError(
        f"Could not find {member!r} inside local directory {local_dir}. "
        f"Download the official kit from {asset.get('url')} first."
    )


def fetch_asset(
    conn: Any,
    asset_id: str,
    dest_dir: str | Path,
    *,
    quality: str = "game",
    resolution: str | None = None,
    fmt: str = "glb",
    local_dir: str | Path | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Download an asset on demand into dest_dir and record attribution in CREDITS.md."""
    dest = Path(dest_dir).expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)

    # Support live sources directly without needing them in SQLite
    if asset_id.startswith("blenderkit:"):
        bk_uuid = asset_id.split(":", 1)[1]
        asset = get_blenderkit_asset(bk_uuid)
        if not asset:
            raise KeyError(f"BlenderKit asset not found: {asset_id}")
        files = (asset.get("downloads") or {}).get("files") or {}
        want_key = "blend" if fmt == "blend" else ("gltf" if "gltf" in files else ("gltf_godot" if "gltf_godot" in files else next(iter(files), None)))
        if not want_key or want_key not in files:
            raise RuntimeError(f"No downloadable format found on BlenderKit for {asset_id}: {list(files.keys())}")
        signed_url = resolve_blenderkit_download(files[want_key])
        ext = ".blend" if want_key == "blend" else ".glb"
        fname = f"{_sanitize_filename(asset['title'])}_{bk_uuid[:8]}{ext}"
        out = safe_join(dest, fname)
        download_file(signed_url, out, overwrite=overwrite)
        credit_added = _append_credit(dest, asset["title"], asset["url"], asset["credit"])
        return {
            "asset_id": asset_id,
            "source": "blenderkit",
            "main_file": str(out),
            "files": [fname],
            "folder": str(dest),
            "licence": asset["licence"],
            "credit": asset["credit"],
            "credit_added": credit_added,
        }

    if asset_id.startswith("sketchfab:"):
        uid = asset_id.split(":", 1)[1].strip()
        # 1) Fast zero-auth path: if this UID is already in our local Objaverse index, fetch straight from HF!
        if conn is not None:
            local_ob = get_asset(conn, f"objaverse:{uid}")
            if local_ob and local_ob.get("acquire") == "direct":
                return fetch_asset(
                    conn,
                    f"objaverse:{uid}",
                    dest,
                    quality=quality,
                    resolution=resolution,
                    fmt=fmt,
                    local_dir=local_dir,
                    overwrite=overwrite,
                )

        # 2) Live Sketchfab Download API (requires free personal SKETCHFAB_API_TOKEN)
        sf_asset = get_sketchfab_asset(uid)
        if not sf_asset:
            raise KeyError(f"Sketchfab model not found: {asset_id}")
        token = os.environ.get("SKETCHFAB_API_TOKEN")
        if not token:
            return {
                "asset_id": asset_id,
                "source": "sketchfab",
                "status": "sketchfab_token_required",
                "licence": sf_asset["licence"],
                "url": sf_asset["url"],
                "message": (
                    f"Model {uid} is not in the Objaverse mirror. Set free SKETCHFAB_API_TOKEN "
                    f"(from https://sketchfab.com/settings/password) to download via API, or download manually at {sf_asset['url']}."
                ),
            }
        dl_info = resolve_sketchfab_download(uid, token=token)
        if "glb" in dl_info and dl_info["glb"].get("url") and fmt != "gltf":
            fname = f"{_sanitize_filename(sf_asset['title'])}_{uid[:8]}.glb"
            out = safe_join(dest, fname)
            download_file(dl_info["glb"]["url"], out, overwrite=overwrite)
            files = [fname]
            main_file = str(out)
        elif "gltf" in dl_info and dl_info["gltf"].get("url"):
            with tempfile.TemporaryDirectory(prefix="open3d_sf_") as td:
                zpath = Path(td) / "sf.zip"
                download_file(dl_info["gltf"]["url"], zpath, overwrite=True)
                if fmt == "gltf":
                    sub = safe_join(dest, f"{_sanitize_filename(sf_asset['title'])}_{uid[:8]}")
                    extracted = _extract_zip_safely(zpath, sub)
                    main_rel = next((f for f in extracted if f.lower().endswith(".gltf")), extracted[0])
                    main_file = str(sub / main_rel)
                    files = [f"{sub.name}/{f}" for f in extracted]
                else:
                    ex_dir = Path(td) / "unpacked"
                    extracted = _extract_zip_safely(zpath, ex_dir)
                    gltf_rel = next((f for f in extracted if f.lower().endswith(".gltf")), None)
                    if gltf_rel:
                        fname = f"{_sanitize_filename(sf_asset['title'])}_{uid[:8]}.glb"
                        out = safe_join(dest, fname)
                        pack_gltf_to_glb(ex_dir / gltf_rel, out)
                        main_file = str(out)
                        files = [fname]
                    else:
                        sub = safe_join(dest, f"{_sanitize_filename(sf_asset['title'])}_{uid[:8]}")
                        shutil.copytree(ex_dir, sub, dirs_exist_ok=True)
                        main_file = str(sub / extracted[0])
                        files = [f"{sub.name}/{f}" for f in extracted]
        elif "source" in dl_info and dl_info["source"].get("url"):
            sub = safe_join(dest, f"{_sanitize_filename(sf_asset['title'])}_{uid[:8]}")
            with tempfile.TemporaryDirectory(prefix="open3d_sf_") as td:
                zpath = Path(td) / "source.zip"
                download_file(dl_info["source"]["url"], zpath, overwrite=True)
                extracted = _extract_zip_safely(zpath, sub)
            main_file = str(sub / extracted[0])
            files = [f"{sub.name}/{f}" for f in extracted]
        else:
            raise RuntimeError(f"Sketchfab returned no supported download formats for {uid}: {list(dl_info.keys())}")

        credit_added = _append_credit(dest, sf_asset["title"], sf_asset["url"], sf_asset["credit"])
        return {
            "asset_id": asset_id,
            "source": "sketchfab",
            "main_file": main_file,
            "files": files,
            "folder": str(dest),
            "licence": sf_asset["licence"],
            "credit": sf_asset["credit"],
            "credit_added": credit_added,
        }

    if asset_id.startswith("polypizza:"):
        pid = asset_id.split(":", 1)[1]
        asset = get_polypizza_asset(pid)
        if not asset:
            raise KeyError(f"Poly Pizza asset not found: {asset_id}")
        dl_url = (asset.get("downloads") or {}).get("url")
        if not dl_url:
            raise RuntimeError(f"No download URL returned by Poly Pizza for {asset_id}")
        fname = f"{_sanitize_filename(asset['title'])}_{pid}.glb"
        out = safe_join(dest, fname)
        download_file(dl_url, out, overwrite=overwrite)
        credit_added = _append_credit(dest, asset["title"], asset["url"], asset["credit"])
        return {
            "asset_id": asset_id,
            "source": "polypizza",
            "main_file": str(out),
            "files": [fname],
            "folder": str(dest),
            "licence": asset["licence"],
            "credit": asset["credit"],
            "credit_added": credit_added,
        }

    asset = get_asset(conn, asset_id)
    if asset is None:
        raise KeyError(
            f"Asset {asset_id!r} not found in local index. Run `open3d-hub build` (or `--all` for TRELLIS-500K)."
        )

    source = asset["source"]
    acquire = asset["acquire"]

    if acquire == "manual":
        return {
            "asset_id": asset_id,
            "source": source,
            "status": "manual_required",
            "licence": asset["licence"],
            "url": asset["url"],
            "message": f"Source {source!r} requires manual download/claim at {asset['url']}.",
        }

    if acquire == "local_kit":
        if not local_dir:
            return {
                "asset_id": asset_id,
                "source": source,
                "status": "local_kit_required",
                "licence": asset["licence"],
                "url": asset["url"],
                "downloads": asset["downloads"],
                "message": (
                    f"Download the free kit/archive from {asset['url']} once, then re-run with "
                    f"`--local-dir /path/to/downloaded_kits` to extract {asset_id}."
                ),
            }
        res = _fetch_from_local_kit(asset, dest, Path(local_dir).expanduser())
    elif acquire == "hf_token":
        token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
        if not token:
            return {
                "asset_id": asset_id,
                "source": source,
                "status": "hf_token_required",
                "licence": asset["licence"],
                "url": asset["url"],
                "message": (
                    f"Accept the dataset terms at {asset['url']} on Hugging Face, then export HF_TOKEN=... "
                    f"and re-run `open3d-hub fetch {asset_id} {dest}`."
                ),
            }
        if (asset.get("downloads") or {}).get("zip_url"):
            res = _fetch_zip_asset(
                asset, dest, headers={"Authorization": f"Bearer {token}"}, overwrite=overwrite
            )
        else:
            res = _fetch_direct_files(
                asset, dest, headers={"Authorization": f"Bearer {token}"}, overwrite=overwrite
            )
    elif source == "polyhaven":
        res = _fetch_polyhaven(
            asset, dest, quality=quality, resolution=resolution, fmt=fmt, overwrite=overwrite
        )
    elif source == "ambientcg":
        res = _fetch_ambientcg(asset, dest, quality=quality, resolution=resolution, overwrite=overwrite)
    elif source in ("gso", "threedscans") or (acquire == "zip" and (asset.get("downloads") or {}).get("zip_url")):
        res = _fetch_zip_asset(asset, dest, overwrite=overwrite)
    else:
        res = _fetch_direct_files(asset, dest, overwrite=overwrite)

    credit_added = _append_credit(
        dest,
        asset["title"],
        asset.get("url") or "",
        asset.get("credit") or asset.get("licence") or "",
    )
    return {
        "asset_id": asset_id,
        "source": source,
        "main_file": res["main_file"],
        "files": res["files"],
        "folder": str(dest),
        "size_m": asset.get("size_m"),
        "licence": asset.get("licence"),
        "credit": asset.get("credit"),
        "credit_added": credit_added,
    }


def batch_fetch(
    conn: Any,
    query: str,
    dest_dir: str | Path,
    *,
    source: str | None = None,
    kind: str = "model",
    commercial_only: bool = False,
    min_aesthetic: float | None = None,
    limit: int = 5,
    quality: str = "game",
    overwrite: bool = False,
) -> dict[str, Any]:
    """Search directly-downloadable assets and fetch up to `limit` of them into dest_dir."""
    found = search_assets(
        conn,
        query,
        source=source,
        kind=kind,
        commercial_only=commercial_only,
        direct_only=True,
        min_aesthetic=min_aesthetic,
        limit=limit,
    )
    fetched: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for item in found["results"]:
        try:
            res = fetch_asset(
                conn,
                item["id"],
                dest_dir,
                quality=quality,
                overwrite=overwrite,
            )
            fetched.append(res)
        except Exception as exc:
            errors.append({"asset_id": item["id"], "error": str(exc)})
    return {
        "query": query,
        "matches": found["matches"],
        "fetched_count": len(fetched),
        "fetched": fetched,
        "errors": errors,
    }
