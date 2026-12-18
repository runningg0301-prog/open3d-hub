"""Command-line interface for open3d-hub."""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .builders import ALL_GROUPS, BUILDERS, DEFAULT_GROUPS, build_index
from .bundle import download_release_bundle, install_bundle, pack_bundle
from .config import DEFAULT_RELEASE_REPO, get_db_path, get_home_dir
from .fetch import batch_fetch, fetch_asset
from .glb import generate_viewer_html, inspect_glb
from .live import (
    get_blenderkit_asset,
    get_polypizza_asset,
    get_sketchfab_asset,
    search_blenderkit,
    search_polypizza,
    search_sketchfab,
)
from .mcp_server import run_mcp_stdio
from .schema import connect_db, get_asset, get_stats, init_db, search_assets

SOURCE_CATALOG_INFO = [
    {"group": "sozai", "sources": "polyhaven, ambientcg, mint, kaykit, polygonalmind, opensourceavatars, nasa, kenney, quaternius, megascans", "approx_count": "47,472", "acquire": "direct / zip / local_kit / manual", "auth": "none"},
    {"group": "objaverse_lvis", "sources": "objaverse (LVIS 1,156 categories, default fast subset)", "approx_count": "46,207", "acquire": "direct (.glb from HF)", "auth": "none"},
    {"group": "objaverse_full", "sources": "objaverse (ALL 800k Objaverse 1.0 with real Sketchfab CC0/CC-BY licences, tags, polycounts, thumbnails — included in --all)", "approx_count": "~798,759", "acquire": "direct (.glb from HF)", "auth": "none"},
    {"group": "abo", "sources": "abo (Amazon Berkeley Objects, CC-BY 4.0)", "approx_count": "7,953", "acquire": "direct (.glb from AWS S3)", "auth": "none"},
    {"group": "opengameart", "sources": "opengameart (OpenGameArt CC0 + CC-BY 3.0/4.0 3D packs)", "approx_count": "~4,000+", "acquire": "direct (files / zip)", "auth": "none"},
    {"group": "smithsonian", "sources": "smithsonian (Smithsonian 3D, CC0)", "approx_count": "2,407", "acquire": "direct (.glb from SI CDN)", "auth": "none"},
    {"group": "gso", "sources": "gso (Google Scanned Objects, CC-BY 4.0)", "approx_count": "1,033", "acquire": "zip (from Gazebo Fuel)", "auth": "none"},
    {"group": "khronos", "sources": "khronos (Khronos glTF 2.0 Sample Assets, PBR)", "approx_count": "~157", "acquire": "direct (.glb from GitHub)", "auth": "none"},
    {"group": "threedscans", "sources": "threedscans (ThreeDScans museum sculptures, CC0)", "approx_count": "~127", "acquire": "zip (.stl.zip)", "auth": "none"},
    {"group": "partnet_mobility", "sources": "partnet_mobility (PartNet-Mobility articulated URDF objects)", "approx_count": "2,350", "acquire": "hf_token (.zip from HF)", "auth": "HF_TOKEN"},
    {"group": "hssd", "sources": "hssd (HSSD-200 indoor objects)", "approx_count": "6,670", "acquire": "hf_token (.glb from HF)", "auth": "HF_TOKEN"},
    {"group": "3dfuture", "sources": "3dfuture (Alibaba 3D-FUTURE CAD furniture)", "approx_count": "9,472", "acquire": "local_kit (academic portal)", "auth": "manual agreement"},
    {"group": "toys4k", "sources": "toys4k (Toys4K objects)", "approx_count": "3,229", "acquire": "local_kit", "auth": "manual archive"},
    {"group": "trellis_sketchfab", "sources": "Enriches objaverse with TRELLIS-500K captions & aesthetic scores + objaverse_curated (--all)", "approx_count": "~168,000+", "acquire": "direct (.glb from HF) / manual", "auth": "none"},
    {"group": "trellis_github", "sources": "objaverse_github (TRELLIS-500K GitHub 3D models, --all)", "approx_count": "~300,000+", "acquire": "direct (raw.githubusercontent.com)", "auth": "none"},
    {"group": "live:blenderkit", "sources": "blenderkit (Free models via --live)", "approx_count": "~22,900+", "acquire": "direct (.glb / .blend)", "auth": "none"},
    {"group": "live:sketchfab", "sources": "sketchfab (Latest free downloadable Sketchfab models via --live; older ~798k already in objaverse)", "approx_count": "live", "acquire": "direct (via Objaverse mirror) / SKETCHFAB_API_TOKEN", "auth": "none for search; free token for new downloads"},
    {"group": "live:polypizza", "sources": "polypizza (Low-poly CC0/CC-BY via --live)", "approx_count": "~10,600+", "acquire": "direct (.glb)", "auth": "POLYPIZZA_API_KEY (free)"},
]


def _dump(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _open_in_browser(path: Path) -> None:
    system = platform.system()
    if system == "Darwin":
        subprocess.run(["open", str(path)], check=False)
    elif system == "Linux":
        subprocess.run(["xdg-open", str(path)], check=False)
    elif system == "Windows":
        subprocess.run(["cmd", "/c", "start", "", str(path)], check=False)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="open3d-hub",
        description="Unified open-source 3D asset index, on-demand fetcher, and MCP server.",
    )
    p.add_argument("--version", action="version", version=f"open3d-hub {__version__}")
    sub = p.add_subparsers(dest="cmd")

    # mcp
    sub.add_parser("mcp", help="Run the MCP server over stdin/stdout")

    # build
    pb = sub.add_parser("build", help="Build or update the local metadata index (no 3D model binaries downloaded)")
    pb.add_argument(
        "--sources",
        help=f"Comma-separated source groups to build. Default: {','.join(DEFAULT_GROUPS)}",
    )
    pb.add_argument(
        "--all",
        action="store_true",
        help="Build ALL groups including full 800k Objaverse 1.0 + TRELLIS-500K Sketchfab + GitHub (~1.1M+ models)",
    )
    pb.add_argument(
        "--from-release",
        action="store_true",
        help="Download & install the prebuilt full metadata bundle from GitHub Releases in seconds",
    )
    pb.add_argument(
        "--release-repo",
        default=DEFAULT_RELEASE_REPO,
        help=f"GitHub repo hosting the release bundle (default: {DEFAULT_RELEASE_REPO})",
    )
    pb.add_argument("--release-tag", default="latest", help="Release tag to install (default: latest)")
    pb.add_argument("--bundle-file", help="Install directly from a local prebuilt bundle .zip file")
    pb.add_argument("--refresh", action="store_true", help="Re-download upstream metadata caches")

    # pack
    ppack = sub.add_parser("pack", help="Export the current local SQLite index into a portable release bundle .zip")
    ppack.add_argument("out_zip", help="Output bundle zip path (e.g. open3d-hub-data-v0.2.0.zip)")
    ppack.add_argument("--tag", help="Release tag metadata stored inside manifest.json")

    # search
    ps = sub.add_parser("search", help="Search the unified 3D asset catalog")
    ps.add_argument("query", nargs="?", default="", help="Search keywords")
    ps.add_argument("--source", help="Filter by source(s), comma-separated")
    ps.add_argument("--kind", help="Filter by kind (model, material, hdri, decal, terrain, ...)")
    ps.add_argument("--style", help="Filter by style (photoreal, lowpoly, stylized)")
    ps.add_argument("--commercial-only", action="store_true", help="Only commercially usable licences")
    ps.add_argument("--redistributable-only", action="store_true", help="Only CC0 / CC-BY redistributable assets")
    ps.add_argument("--direct-only", action="store_true", help="Only directly downloadable assets (no manual steps)")
    ps.add_argument("--min-aesthetic", type=float, help="Minimum aesthetic score")
    ps.add_argument("--min-size", type=float, help="Minimum largest dimension in metres")
    ps.add_argument("--max-size", type=float, help="Maximum largest dimension in metres")
    ps.add_argument("--max-polycount", type=int, help="Maximum triangle/face count")
    ps.add_argument("--rigged", action="store_true", help="Only rigged models")
    ps.add_argument("--animated", action="store_true", help="Only animated models")
    ps.add_argument("--live", action="store_true", help="Also merge live BlenderKit Free, Sketchfab Free & Poly Pizza search results")
    ps.add_argument("--limit", type=int, default=15, help="Max results (default: 15)")
    ps.add_argument("--offset", type=int, default=0, help="Pagination offset")

    # get
    pg = sub.add_parser("get", help="Show full metadata record for one asset ID")
    pg.add_argument("asset_id")

    # fetch
    pf = sub.add_parser("fetch", help="Download one asset on demand into dest folder")
    pf.add_argument("asset_id")
    pf.add_argument("dest")
    pf.add_argument("--quality", choices=["web", "game", "film"], default="game")
    pf.add_argument("--resolution", choices=["1k", "2k", "4k", "8k"])
    pf.add_argument("--format", dest="fmt", choices=["glb", "gltf", "blend", "hdr", "exr"], default="glb")
    pf.add_argument("--local-dir", help="Local folder with downloaded kit zips (Kenney/Quaternius/3D-FUTURE/Toys4K)")
    pf.add_argument("--overwrite", action="store_true")

    # batch-fetch
    pbf = sub.add_parser("batch-fetch", help="Search direct-download assets and fetch up to N models")
    pbf.add_argument("query")
    pbf.add_argument("dest")
    pbf.add_argument("--source")
    pbf.add_argument("--kind", default="model")
    pbf.add_argument("--commercial-only", action="store_true")
    pbf.add_argument("--min-aesthetic", type=float)
    pbf.add_argument("--limit", type=int, default=5)
    pbf.add_argument("--quality", choices=["web", "game", "film"], default="game")
    pbf.add_argument("--overwrite", action="store_true")

    # stats
    sub.add_parser("stats", help="Show local index counts by source and kind")

    # sources
    sub.add_parser("sources", help="List all supported upstream 3D libraries and how they are fetched")

    # where
    sub.add_parser("where", help="Print local index and cache paths")

    # preview
    pp = sub.add_parser("preview", help="Inspect a .glb file and generate an interactive 3D viewer HTML")
    pp.add_argument("glb_path")
    pp.add_argument("--out", help="Output HTML file path (default: <glb_stem>_viewer.html)")
    pp.add_argument("--open", dest="open_browser", action="store_true", help="Open viewer in default browser")

    return p


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if not args_list and not sys.stdin.isatty():
        run_mcp_stdio()
        return 0

    parser = build_parser()
    args = parser.parse_args(args_list)

    if not args.cmd:
        parser.print_help()
        return 0

    if args.cmd == "mcp":
        run_mcp_stdio()
        return 0

    if args.cmd == "where":
        _dump({"home": str(get_home_dir()), "db": str(get_db_path())})
        return 0

    if args.cmd == "sources":
        _dump({"default_groups": DEFAULT_GROUPS, "all_groups": ALL_GROUPS, "catalogs": SOURCE_CATALOG_INFO})
        return 0

    if args.cmd == "preview":
        glb = Path(args.glb_path).expanduser().resolve()
        info = inspect_glb(glb)
        out_html = Path(args.out).expanduser().resolve() if args.out else glb.with_name(f"{glb.stem}_viewer.html")
        generate_viewer_html(glb, out_html)
        if args.open_browser:
            _open_in_browser(out_html)
        _dump({"viewer_html": str(out_html), "glb_info": info})
        return 0

    conn = connect_db()
    try:
        init_db(conn)

        if args.cmd == "pack":
            res = pack_bundle(conn, args.out_zip, tag=args.tag)
            _dump(res)
            return 0

        if args.cmd == "build":
            if args.bundle_file:
                res = install_bundle(conn, args.bundle_file)
                _dump(res)
                return 0
            if args.from_release:
                zpath = download_release_bundle(
                    repo=args.release_repo, tag=args.release_tag, refresh=args.refresh
                )
                res = install_bundle(conn, zpath)
                _dump(res)
                return 0
            if args.all:
                groups = list(ALL_GROUPS)
            elif args.sources:
                groups = [s.strip() for s in args.sources.split(",") if s.strip()]
            else:
                groups = list(DEFAULT_GROUPS)
            res = build_index(conn, groups=groups, refresh=args.refresh)
            _dump(res)
            return 0

        if args.cmd == "stats":
            _dump(get_stats(conn))
            return 0

        if args.cmd == "get":
            aid = args.asset_id
            if aid.startswith("blenderkit:"):
                res = get_blenderkit_asset(aid.split(":", 1)[1])
            elif aid.startswith("sketchfab:"):
                res = get_sketchfab_asset(aid.split(":", 1)[1])
            elif aid.startswith("polypizza:"):
                res = get_polypizza_asset(aid.split(":", 1)[1])
            else:
                res = get_asset(conn, aid)
            if res is None:
                print(f"Asset not found: {aid}", file=sys.stderr)
                return 1
            _dump(res)
            return 0

        if args.cmd == "search":
            res = search_assets(
                conn,
                args.query,
                source=args.source,
                kind=args.kind,
                style=args.style,
                commercial_only=args.commercial_only,
                redistributable_only=args.redistributable_only,
                direct_only=args.direct_only,
                min_aesthetic=args.min_aesthetic,
                min_size=args.min_size,
                max_size=args.max_size,
                max_polycount=args.max_polycount,
                rigged=args.rigged,
                animated=args.animated,
                limit=args.limit,
                offset=args.offset,
            )
            if args.live:
                live_out: dict[str, Any] = {}
                try:
                    live_out["blenderkit"] = search_blenderkit(
                        args.query,
                        kind=args.kind or "model",
                        limit=min(args.limit, 10),
                        cc0_only=args.redistributable_only,
                    )
                except Exception as exc:
                    live_out["blenderkit_error"] = str(exc)
                try:
                    live_out["sketchfab"] = search_sketchfab(
                        args.query,
                        limit=min(args.limit, 10),
                        commercial_only=args.commercial_only,
                        cc0_only=args.redistributable_only,
                        animated=args.animated,
                    )
                except Exception as exc:
                    live_out["sketchfab_error"] = str(exc)
                try:
                    live_out["polypizza"] = search_polypizza(
                        args.query,
                        limit=min(args.limit, 10),
                        cc0_only=args.redistributable_only,
                    )
                except Exception as exc:
                    live_out["polypizza_error"] = str(exc)
                res["live"] = live_out
            _dump(res)
            return 0

        if args.cmd == "fetch":
            res = fetch_asset(
                conn,
                args.asset_id,
                args.dest,
                quality=args.quality,
                resolution=args.resolution,
                fmt=args.fmt,
                local_dir=args.local_dir,
                overwrite=args.overwrite,
            )
            _dump(res)
            return 0

        if args.cmd == "batch-fetch":
            res = batch_fetch(
                conn,
                args.query,
                args.dest,
                source=args.source,
                kind=args.kind,
                commercial_only=args.commercial_only,
                min_aesthetic=args.min_aesthetic,
                limit=args.limit,
                quality=args.quality,
                overwrite=args.overwrite,
            )
            _dump(res)
            return 0

        parser.print_help()
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
