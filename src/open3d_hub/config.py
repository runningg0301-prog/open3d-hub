"""Configuration, paths, HTTP utilities, and safety helpers."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import __version__

USER_AGENT = f"open3d-hub/{__version__} (+https://github.com/runningg0301-prog/open3d-hub)"

# Upstream catalog URLs
SOZAI_BUNDLE_URL = (
    "https://github.com/kanaworksai-hue/sozai-search-mcp/releases/download/"
    "data-2026.12.11/sozai-data-2026.12.11.zip"
)
ABO_MODELS_CSV_URL = "https://amazon-berkeley-objects.s3.amazonaws.com/3dmodels/metadata/3dmodels.csv.gz"
ABO_GLB_BASE_URL = "https://amazon-berkeley-objects.s3.amazonaws.com/3dmodels/original/"

TRELLIS_BASE_URL = "https://huggingface.co/datasets/JeffreyXiang/TRELLIS-500K/resolve/main/"
TRELLIS_FILES = {
    "abo": "ABO.csv",
    "hssd": "HSSD.csv",
    "3dfuture": "3D-FUTURE.csv",
    "toys4k": "Toys4k.csv",
    "objaverse_sketchfab": "ObjaverseXL_sketchfab.csv",
    "objaverse_github": "ObjaverseXL_github.csv",
}

OBJAVERSE_BASE_URL = "https://huggingface.co/datasets/allenai/objaverse/resolve/main/"
OBJAVERSE_PATHS_URL = OBJAVERSE_BASE_URL + "object-paths.json.gz"
OBJAVERSE_LVIS_URL = OBJAVERSE_BASE_URL + "lvis-annotations.json.gz"
OBJAVERSE_METADATA_BASE_URL = OBJAVERSE_BASE_URL + "metadata/"

KHRONOS_INDEX_URL = "https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/main/Models/model-index.json"
KHRONOS_RAW_BASE_URL = "https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/main/Models/"
THREEDSCANS_MEDIA_API_URL = "https://threedscans.com/wp-json/wp/v2/media"
OPENGAMEART_REPOS = [
    ("nyuuzyou/OpenGameArt-CC0", "CC0-1.0"),
    ("nyuuzyou/OpenGameArt-CC-BY-3.0", "CC-BY-3.0"),
    ("nyuuzyou/OpenGameArt-CC-BY-4.0", "CC-BY-4.0"),
]
PARTNET_MOBILITY_API_URL = "https://huggingface.co/api/datasets/sapien-sim/PartNetMobility"
PARTNET_MOBILITY_BASE_URL = "https://huggingface.co/datasets/sapien-sim/PartNetMobility/resolve/main/"
DEFAULT_RELEASE_REPO = "runningg0301-prog/open3d-hub"

HSSD_GLB_BASE_URL = "https://huggingface.co/datasets/hssd/hssd-models/resolve/main/"
GSO_API_BASE_URL = "https://fuel.gazebosim.org/1.0/GoogleResearch/models"
BLENDERKIT_SEARCH_URL = "https://www.blenderkit.com/api/v1/search/"
POLYPIZZA_API_BASE_URL = "https://api.poly.pizza/v1.1"
SKETCHFAB_API_BASE_URL = "https://api.sketchfab.com/v3"


def get_home_dir() -> Path:
    """Return the local data/cache directory for open3d-hub."""
    env = os.environ.get("OPEN3D_HUB_HOME")
    if env:
        p = Path(env).expanduser()
    elif platform.system() == "Darwin":
        p = Path.home() / "Library" / "Application Support" / "open3d-hub"
    elif platform.system() == "Windows":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        p = Path(base) / "open3d-hub"
    else:
        xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        p = Path(xdg) / "open3d-hub"
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_db_path() -> Path:
    return get_home_dir() / "index.sqlite"


def get_cache_dir() -> Path:
    p = get_home_dir() / "cache"
    p.mkdir(parents=True, exist_ok=True)
    return p


def validate_https_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError(f"Only valid HTTPS URLs are permitted, got: {url!r}")
    return url


def safe_join(base_dir: Path, *parts: str) -> Path:
    """Safely join relative path segments under base_dir, preventing path traversal."""
    base_resolved = base_dir.resolve()
    cleaned: list[str] = []
    for part in parts:
        part_norm = part.replace("\\", "/").lstrip("/")
        for seg in part_norm.split("/"):
            if seg in ("", "."):
                continue
            if seg == "..":
                raise ValueError(f"Unsafe path traversal segment in {part!r}")
            cleaned.append(seg)
    target = (base_resolved.joinpath(*cleaned)).resolve()
    try:
        target.relative_to(base_resolved)
    except ValueError as exc:
        raise ValueError(f"Resolved path {target} escapes destination {base_resolved}") from exc
    return target


def http_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT}
    if extra:
        headers.update(extra)
    return headers


def http_get_bytes(url: str, headers: dict[str, str] | None = None, timeout: int = 60) -> bytes:
    validate_https_url(url)
    req = urllib.request.Request(url, headers=http_headers(headers))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def http_get_json(url: str, headers: dict[str, str] | None = None, timeout: int = 60) -> Any:
    raw = http_get_bytes(url, headers=headers, timeout=timeout)
    return json.loads(raw.decode("utf-8"))


def download_file(
    url: str,
    dest: Path,
    headers: dict[str, str] | None = None,
    timeout: int = 120,
    overwrite: bool = False,
) -> Path:
    """Stream-download an HTTPS file atomically to dest."""
    validate_https_url(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not overwrite and dest.stat().st_size > 0:
        return dest
    req = urllib.request.Request(url, headers=http_headers(headers))
    fd, tmp_name = tempfile.mkstemp(prefix=".dl_", dir=str(dest.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, tmp_path.open("wb") as out:
            shutil.copyfileobj(resp, out, length=1024 * 256)
        tmp_path.replace(dest)
        return dest
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def cached_download(
    url: str,
    cache_name: str,
    headers: dict[str, str] | None = None,
    refresh: bool = False,
    timeout: int = 300,
) -> Path:
    """Download a metadata artifact into the local cache directory."""
    dest = get_cache_dir() / cache_name
    if dest.exists() and not refresh and dest.stat().st_size > 0:
        return dest
    return download_file(url, dest, headers=headers, timeout=timeout, overwrite=True)


def short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def find_bundled_data(filename: str) -> Path | None:
    """Locate a small bundled metadata catalog either in package data or repo catalogs/."""
    candidates = [
        Path(__file__).resolve().parent / "data" / filename,
        Path(__file__).resolve().parents[2] / "catalogs" / filename,
    ]
    for c in candidates:
        if c.exists():
            return c
    return None
