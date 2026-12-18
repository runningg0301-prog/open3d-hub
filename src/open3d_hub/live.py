"""Real-time live API adapters for BlenderKit Free (zero-auth) and Poly Pizza (optional API key)."""

from __future__ import annotations

import os
import urllib.parse
import uuid
from typing import Any

from .config import BLENDERKIT_SEARCH_URL, POLYPIZZA_API_BASE_URL, http_get_json


def _bk_license_label(raw: str | None) -> tuple[str, bool, bool]:
    if raw == "cc_zero":
        return "CC0-1.0", True, True
    if raw == "royalty_free":
        return "BlenderKit Royalty-Free", True, False
    return raw or "BlenderKit", True, False


def _bk_dict_param(item: dict[str, Any], key: str) -> Any:
    dp = item.get("dictParameters")
    if isinstance(dp, dict):
        return dp.get(key)
    return None


def _normalize_blenderkit(item: dict[str, Any], full: bool = False) -> dict[str, Any]:
    asset_id = item.get("id") or item.get("assetBaseId") or ""
    lic_name, comm_ok, redist = _bk_license_label(item.get("license"))
    dx = _bk_dict_param(item, "dimensionX")
    dy = _bk_dict_param(item, "dimensionY")
    dz = _bk_dict_param(item, "dimensionZ")
    size_m = (
        [round(float(dx), 4), round(float(dz), 4), round(float(dy), 4)]
        if dx is not None and dy is not None and dz is not None
        else None
    )
    faces = _bk_dict_param(item, "faceCount")
    files = {}
    for f in item.get("files") or []:
        ft = f.get("fileType")
        du = f.get("downloadUrl")
        if ft and du:
            files[ft] = du

    out: dict[str, Any] = {
        "id": f"blenderkit:{asset_id}",
        "source": "blenderkit",
        "title": item.get("displayName") or item.get("name") or asset_id,
        "kind": item.get("assetType") or "model",
        "style": _bk_dict_param(item, "modelStyle"),
        "licence": lic_name,
        "commercial_ok": comm_ok,
        "redistributable": redist,
        "acquire": "direct",
        "size_m": size_m,
        "polycount": int(faces) if faces is not None else None,
        "aesthetic_score": item.get("score"),
        "thumbnail_url": item.get("thumbnailMiddleUrl") or item.get("thumbnailSmallUrl"),
        "url": f"https://www.blenderkit.com/get-blenderkit/{asset_id}/",
    }
    if full:
        author = item.get("author") or {}
        author_name = author.get("fullName") or author.get("firstName") or "BlenderKit Creator"
        out.update(
            {
                "source_id": asset_id,
                "authors": [author_name],
                "credit": f"{out['title']} by {author_name} on BlenderKit ({lic_name})",
                "creation": "modeled",
                "category": item.get("category") or "",
                "tags": item.get("tags") or [],
                "description": item.get("description") or "",
                "downloads": {"files": files},
                "attributes": {
                    "is_free": item.get("isFree"),
                    "rig": _bk_dict_param(item, "rig"),
                    "animated": _bk_dict_param(item, "animated"),
                },
            }
        )
    else:
        desc = (item.get("description") or "").strip()
        if desc:
            out["description"] = desc[:180]
    return out


def search_blenderkit(
    query: str,
    *,
    kind: str = "model",
    limit: int = 10,
    cc0_only: bool = False,
) -> dict[str, Any]:
    """Query BlenderKit's public search API for free assets (no API key required)."""
    q_parts = [query.strip()] if query.strip() else []
    q_parts.append(f"asset_type:{kind}")
    q_parts.append("is_free:true")
    if cc0_only:
        q_parts.append("license:cc_zero")
    params = urllib.parse.urlencode({"query": " ".join(q_parts), "page_size": max(1, min(limit, 50))})
    data = http_get_json(f"{BLENDERKIT_SEARCH_URL}?{params}", timeout=20)
    results = [_normalize_blenderkit(r, full=False) for r in (data.get("results") or [])[:limit]]
    return {"matches": int(data.get("count") or len(results)), "results": results}


def get_blenderkit_asset(asset_uuid: str) -> dict[str, Any] | None:
    """Lookup a single BlenderKit asset by UUID (or asset_base_id) via public REST API."""
    enc = urllib.parse.quote(asset_uuid.strip(), safe="")
    try:
        item = http_get_json(f"https://www.blenderkit.com/api/v1/assets/{enc}/", timeout=20)
        if isinstance(item, dict) and item.get("id"):
            return _normalize_blenderkit(item, full=True)
    except Exception:
        pass
    params = urllib.parse.urlencode({"query": f"asset_base_id:{asset_uuid}", "page_size": 1})
    data = http_get_json(f"{BLENDERKIT_SEARCH_URL}?{params}", timeout=20)
    results = data.get("results") or []
    if not results:
        return None
    return _normalize_blenderkit(results[0], full=True)


def resolve_blenderkit_download(download_api_url: str) -> str:
    """Resolve a BlenderKit free download API endpoint to a signed CDN file URL."""
    sep = "&" if "?" in download_api_url else "?"
    url = f"{download_api_url}{sep}scene_uuid={uuid.uuid4()}"
    data = http_get_json(url, timeout=20)
    file_path = data.get("filePath")
    if not file_path:
        paths = data.get("filePaths") or []
        if paths and isinstance(paths[0], dict):
            file_path = paths[0].get("url")
    if not file_path:
        raise RuntimeError(f"BlenderKit did not return a direct download URL: {data}")
    return str(file_path)


def search_polypizza(
    query: str,
    *,
    limit: int = 10,
    cc0_only: bool = False,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Query Poly Pizza REST API v1.1 (requires free POLYPIZZA_API_KEY)."""
    key = api_key or os.environ.get("POLYPIZZA_API_KEY")
    if not key:
        return {
            "matches": 0,
            "results": [],
            "note": "Set POLYPIZZA_API_KEY (free at https://poly.pizza/settings/api) to include 10,600+ Poly Pizza low-poly models.",
        }
    kw = urllib.parse.quote(query.strip() or "chair", safe="")
    qs = urllib.parse.urlencode({"Limit": max(1, min(limit, 50))})
    url = f"{POLYPIZZA_API_BASE_URL}/search/{kw}?{qs}"
    data = http_get_json(url, headers={"x-auth-token": key}, timeout=20)
    items = data.get("results") or []
    out: list[dict[str, Any]] = []
    for item in items:
        lic = item.get("Licence") or "CC-BY 3.0"
        is_cc0 = "CC0" in lic.upper()
        if cc0_only and not is_cc0:
            continue
        pid = str(item.get("ID") or "")
        out.append(
            {
                "id": f"polypizza:{pid}",
                "source": "polypizza",
                "source_id": pid,
                "title": item.get("Title") or pid,
                "kind": "model",
                "style": "lowpoly",
                "licence": lic,
                "commercial_ok": True,
                "redistributable": True,
                "acquire": "direct",
                "size_m": None,
                "polycount": item.get("Tri Count"),
                "aesthetic_score": None,
                "thumbnail_url": item.get("Thumbnail"),
                "url": f"https://poly.pizza/m/{pid}",
                "authors": [item.get("Creator") or "Poly Pizza Creator"],
                "credit": f"{item.get('Title')} by {item.get('Creator')} via Poly Pizza ({lic})",
                "downloads": {"main": f"{pid}.glb", "url": item.get("Download")},
            }
        )
    return {"matches": int(data.get("total") or len(out)), "results": out[:limit]}


def get_polypizza_asset(model_id: str, api_key: str | None = None) -> dict[str, Any] | None:
    key = api_key or os.environ.get("POLYPIZZA_API_KEY")
    if not key:
        raise RuntimeError(
            "POLYPIZZA_API_KEY environment variable is required to fetch Poly Pizza assets. "
            "Get a free key at https://poly.pizza/settings/api."
        )
    url = f"{POLYPIZZA_API_BASE_URL}/model/{urllib.parse.quote(model_id, safe='')}"
    item = http_get_json(url, headers={"x-auth-token": key}, timeout=20)
    if not item or not item.get("ID"):
        return None
    lic = item.get("Licence") or "CC-BY 3.0"
    pid = str(item["ID"])
    return {
        "id": f"polypizza:{pid}",
        "source": "polypizza",
        "source_id": pid,
        "title": item.get("Title") or pid,
        "kind": "model",
        "style": "lowpoly",
        "licence": lic,
        "commercial_ok": True,
        "redistributable": True,
        "acquire": "direct",
        "polycount": item.get("Tri Count"),
        "thumbnail_url": item.get("Thumbnail"),
        "url": f"https://poly.pizza/m/{pid}",
        "authors": [item.get("Creator") or "Poly Pizza Creator"],
        "credit": f"{item.get('Title')} by {item.get('Creator')} via Poly Pizza ({lic})",
        "downloads": {"main": f"{pid}.glb", "url": item.get("Download")},
    }
