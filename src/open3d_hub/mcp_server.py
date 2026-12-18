"""Zero-dependency MCP (Model Context Protocol) stdio server for open3d-hub."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .builders import ALL_GROUPS, DEFAULT_GROUPS, build_index
from .bundle import download_release_bundle, install_bundle
from .config import DEFAULT_RELEASE_REPO, get_db_path
from .fetch import batch_fetch, fetch_asset
from .live import (
    get_blenderkit_asset,
    get_polypizza_asset,
    get_sketchfab_asset,
    search_blenderkit,
    search_polypizza,
    search_sketchfab,
)
from .schema import connect_db, get_asset, get_stats, init_db, search_assets

TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_assets",
        "description": (
            "Search open-source 3D models, materials, HDRIs, and scenes across Poly Haven, "
            "ambientCG, Mint, KayKit, Polygonal Mind, Open Source Avatars, NASA, Kenney, "
            "Quaternius, Megascans, Amazon Berkeley Objects (ABO), Smithsonian 3D, Google "
            "Scanned Objects (GSO), Objaverse 1.0/XL, HSSD, 3D-FUTURE, Toys4K, plus optional "
            "live BlenderKit Free and Poly Pizza results."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "English search keywords (e.g. 'wooden chair', 'sports car')."},
                "source": {
                    "type": "string",
                    "description": "Optional source filter (comma-separated), e.g. 'polyhaven,abo,smithsonian,objaverse'.",
                },
                "kind": {
                    "type": "string",
                    "description": "Asset kind: model, material, hdri, decal, terrain, brush, substance, atlas.",
                },
                "style": {"type": "string", "description": "Style filter: photoreal, lowpoly, stylized."},
                "commercial_only": {"type": "boolean", "description": "Keep only assets whose licence permits commercial use."},
                "redistributable_only": {"type": "boolean", "description": "Keep only CC0 / CC-BY redistributable assets."},
                "direct_only": {"type": "boolean", "description": "Keep only assets directly downloadable without manual portal/keys."},
                "min_aesthetic": {"type": "number", "description": "Minimum aesthetic score (available on ABO / HSSD / TRELLIS-500K)."},
                "min_size": {"type": "number", "description": "Minimum largest dimension in metres."},
                "max_size": {"type": "number", "description": "Maximum largest dimension in metres."},
                "max_polycount": {"type": "integer", "description": "Maximum triangle/face count."},
                "rigged": {"type": "boolean", "description": "Only rigged assets."},
                "animated": {"type": "boolean", "description": "Only animated assets."},
                "include_live": {"type": "boolean", "description": "Also query live BlenderKit Free, Sketchfab Free & Poly Pizza APIs."},
                "limit": {"type": "integer", "default": 15, "description": "Max results (1-100)."},
            },
        },
    },
    {
        "name": "get_asset",
        "description": "Get full metadata (dimensions, polycount, licence, credit, download URLs) for an asset ID.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "asset_id": {"type": "string", "description": "Asset ID, e.g. 'polyhaven:Camera_01', 'abo:B01N2PLWIL', 'smithsonian:...', 'objaverse:...', 'blenderkit:...'"},
            },
            "required": ["asset_id"],
        },
    },
    {
        "name": "fetch_asset",
        "description": "Download a 3D asset on demand into an absolute local folder and record attribution in CREDITS.md.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "asset_id": {"type": "string", "description": "Asset ID to download."},
                "dest": {"type": "string", "description": "Absolute destination folder path."},
                "quality": {"type": "string", "enum": ["web", "game", "film"], "default": "game"},
                "resolution": {"type": "string", "enum": ["1k", "2k", "4k", "8k"]},
                "format": {"type": "string", "enum": ["glb", "gltf", "blend", "hdr", "exr"], "default": "glb"},
                "local_dir": {"type": "string", "description": "Optional local directory containing downloaded kit zips (Kenney/Quaternius/3D-FUTURE)."},
                "overwrite": {"type": "boolean", "default": False},
            },
            "required": ["asset_id", "dest"],
        },
    },
    {
        "name": "batch_fetch_assets",
        "description": "Search directly-downloadable assets matching a query and fetch multiple models into a folder.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "dest": {"type": "string", "description": "Absolute destination folder path."},
                "source": {"type": "string"},
                "kind": {"type": "string", "default": "model"},
                "commercial_only": {"type": "boolean", "default": False},
                "min_aesthetic": {"type": "number"},
                "limit": {"type": "integer", "default": 5},
                "quality": {"type": "string", "enum": ["web", "game", "film"], "default": "game"},
            },
            "required": ["query", "dest"],
        },
    },
    {
        "name": "library_stats",
        "description": "Show indexed asset counts grouped by source, kind, commercial status, and direct-download availability.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "build_index",
        "description": "Build or update the local unified metadata index (downloads metadata only, never 3D model binaries).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "groups": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": f"Source groups to build. Default: {DEFAULT_GROUPS}. Full: {ALL_GROUPS}.",
                },
                "all": {"type": "boolean", "default": False, "description": "Build ALL sources including full 800k Objaverse 1.0 + TRELLIS-500K (~1.1M+ assets)."},
                "from_release": {"type": "boolean", "default": False, "description": "Install the prebuilt full ~1.1M asset index from GitHub Releases."},
                "refresh": {"type": "boolean", "default": False},
            },
        },
    },
]


def _ensure_index(conn: Any) -> None:
    init_db(conn)
    count = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
    if count == 0:
        build_index(conn, groups=DEFAULT_GROUPS)


def _handle_tool_call(name: str, args: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
    conn = connect_db(db_path or get_db_path())
    try:
        if name == "build_index":
            if args.get("from_release"):
                zpath = download_release_bundle(repo=DEFAULT_RELEASE_REPO, refresh=bool(args.get("refresh", False)))
                return install_bundle(conn, zpath)
            groups = ALL_GROUPS if args.get("all") else args.get("groups")
            return build_index(conn, groups=groups, refresh=bool(args.get("refresh", False)))

        _ensure_index(conn)

        if name == "library_stats":
            return get_stats(conn)

        if name == "get_asset":
            aid = str(args["asset_id"])
            if aid.startswith("blenderkit:"):
                res = get_blenderkit_asset(aid.split(":", 1)[1])
            elif aid.startswith("sketchfab:"):
                res = get_sketchfab_asset(aid.split(":", 1)[1])
            elif aid.startswith("polypizza:"):
                res = get_polypizza_asset(aid.split(":", 1)[1])
            else:
                res = get_asset(conn, aid)
            if res is None:
                raise KeyError(f"Asset not found: {aid}")
            return res

        if name == "search_assets":
            limit = max(1, min(int(args.get("limit", 15)), 100))
            query = str(args.get("query") or "")
            res = search_assets(
                conn,
                query,
                source=args.get("source"),
                kind=args.get("kind"),
                style=args.get("style"),
                commercial_only=bool(args.get("commercial_only", False)),
                redistributable_only=bool(args.get("redistributable_only", False)),
                direct_only=bool(args.get("direct_only", False)),
                min_aesthetic=args.get("min_aesthetic"),
                min_size=args.get("min_size"),
                max_size=args.get("max_size"),
                max_polycount=args.get("max_polycount"),
                rigged=bool(args.get("rigged", False)),
                animated=bool(args.get("animated", False)),
                limit=limit,
            )
            if args.get("include_live"):
                live_out: dict[str, Any] = {}
                try:
                    live_out["blenderkit"] = search_blenderkit(
                        query,
                        kind=str(args.get("kind") or "model"),
                        limit=min(limit, 10),
                        cc0_only=bool(args.get("redistributable_only", False)),
                    )
                except Exception as exc:
                    live_out["blenderkit_error"] = str(exc)
                try:
                    live_out["sketchfab"] = search_sketchfab(
                        query,
                        limit=min(limit, 10),
                        commercial_only=bool(args.get("commercial_only", False)),
                        cc0_only=bool(args.get("redistributable_only", False)),
                        animated=bool(args.get("animated", False)),
                    )
                except Exception as exc:
                    live_out["sketchfab_error"] = str(exc)
                try:
                    live_out["polypizza"] = search_polypizza(
                        query,
                        limit=min(limit, 10),
                        cc0_only=bool(args.get("redistributable_only", False)),
                    )
                except Exception as exc:
                    live_out["polypizza_error"] = str(exc)
                res["live"] = live_out
            return res

        if name == "fetch_asset":
            return fetch_asset(
                conn,
                str(args["asset_id"]),
                str(args["dest"]),
                quality=str(args.get("quality") or "game"),
                resolution=args.get("resolution"),
                fmt=str(args.get("format") or "glb"),
                local_dir=args.get("local_dir"),
                overwrite=bool(args.get("overwrite", False)),
            )

        if name == "batch_fetch_assets":
            return batch_fetch(
                conn,
                str(args["query"]),
                str(args["dest"]),
                source=args.get("source"),
                kind=str(args.get("kind") or "model"),
                commercial_only=bool(args.get("commercial_only", False)),
                min_aesthetic=args.get("min_aesthetic"),
                limit=max(1, min(int(args.get("limit", 5)), 50)),
                quality=str(args.get("quality") or "game"),
            )

        raise ValueError(f"Unknown tool: {name}")
    finally:
        conn.close()


def handle_rpc_message(msg: dict[str, Any], db_path: Path | None = None) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 request and return the response dict (or None for notifications)."""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None

    try:
        if method == "initialize":
            client_ver = params.get("protocolVersion") or "2024-11-05"
            result: Any = {
                "protocolVersion": client_ver,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "open3d-hub", "version": __version__},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments") or {}
            try:
                payload = _handle_tool_call(tool_name, tool_args, db_path=db_path)
                result = {
                    "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                    "isError": False,
                }
            except Exception as exc:
                result = {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                }
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as exc:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32603, "message": str(exc)},
        }


def run_mcp_stdio(db_path: Path | None = None) -> None:
    """Run the newline-delimited JSON-RPC 2.0 MCP server loop on stdin/stdout."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue

        resp = handle_rpc_message(msg, db_path=db_path)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
