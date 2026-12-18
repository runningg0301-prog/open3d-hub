"""Offline unit tests for open3d-hub core functionality."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from open3d_hub.builders import SKETCHFAB_LICENSE_MAP, _github_blob_to_raw, _parse_captions, build_smithsonian
from open3d_hub.bundle import install_bundle, pack_bundle
from open3d_hub.config import safe_join, validate_https_url
from open3d_hub.fetch import _append_credit
from open3d_hub.glb import generate_viewer_html, inspect_glb, pack_gltf_to_glb
from open3d_hub.mcp_server import handle_rpc_message
from open3d_hub.schema import AssetRecord, connect_db, get_asset, get_stats, init_db, insert_assets, rebuild_fts, search_assets


def test_url_and_path_safety(tmp_path: Path) -> None:
    assert validate_https_url("https://example.com/a.glb") == "https://example.com/a.glb"
    with pytest.raises(ValueError):
        validate_https_url("http://insecure.example.com/a.glb")
    with pytest.raises(ValueError):
        validate_https_url("file:///etc/passwd")

    p = safe_join(tmp_path, "sub", "model.glb")
    assert p == (tmp_path / "sub" / "model.glb").resolve()
    with pytest.raises(ValueError):
        safe_join(tmp_path, "..", "escape.glb")


def test_caption_and_github_helpers() -> None:
    raw = json.dumps(["A detailed wooden armchair with velvet cushions.", "Wooden armchair."])
    title, desc = _parse_captions(raw)
    assert title == "Wooden armchair"
    assert "velvet cushions" in desc

    blob = "https://github.com/org/repo/blob/abc123/path/to/model.glb"
    assert _github_blob_to_raw(blob) == "https://raw.githubusercontent.com/org/repo/abc123/path/to/model.glb"


def test_sqlite_schema_search_and_mcp(tmp_path: Path) -> None:
    db_path = tmp_path / "test.sqlite"
    conn = connect_db(db_path)
    init_db(conn)

    records = [
        AssetRecord(
            id="abo:B001",
            source="abo",
            source_id="B001",
            title="Modern Oak Dining Chair",
            licence="CC-BY-4.0",
            commercial_ok=True,
            redistributable=True,
            kind="model",
            style="photoreal",
            category="Furniture",
            tags=["chair", "wood", "oak"],
            description="A modern oak dining chair with curved backrest.",
            size_x=0.5,
            size_y=0.85,
            size_z=0.52,
            polycount=4200,
            aesthetic_score=5.4,
            acquire="direct",
            downloads={"url": "https://example.com/B001.glb"},
        ),
        AssetRecord(
            id="hssd:H001",
            source="hssd",
            source_id="H001",
            title="Glass Coffee Table",
            licence="HSSD Academic",
            commercial_ok=False,
            redistributable=False,
            kind="model",
            category="Furniture",
            tags=["table", "glass"],
            description="Minimalist glass coffee table.",
            aesthetic_score=4.9,
            acquire="hf_token",
            downloads={"url": "https://example.com/H001.glb"},
        ),
    ]
    assert insert_assets(conn, records) == 2
    rebuild_fts(conn)

    res = search_assets(conn, "oak chair", commercial_only=True, direct_only=True)
    assert res["matches"] == 1
    assert res["results"][0]["id"] == "abo:B001"

    full = get_asset(conn, "abo:B001")
    assert full is not None
    assert full["size_m"] == [0.5, 0.85, 0.52]

    stats = get_stats(conn)
    assert stats["total_assets"] == 2
    assert stats["commercial_ok_models"] == 1
    conn.close()

    # MCP JSON-RPC roundtrip
    init_resp = handle_rpc_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        db_path=db_path,
    )
    assert init_resp is not None and init_resp["result"]["serverInfo"]["name"] == "open3d-hub"

    list_resp = handle_rpc_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, db_path=db_path)
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {"search_assets", "get_asset", "fetch_asset", "batch_fetch_assets", "library_stats"}.issubset(tool_names)

    call_resp = handle_rpc_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "search_assets", "arguments": {"query": "coffee table"}},
        },
        db_path=db_path,
    )
    assert call_resp["result"]["isError"] is False
    payload = json.loads(call_resp["result"]["content"][0]["text"])
    assert payload["matches"] == 1
    assert payload["results"][0]["id"] == "hssd:H001"


def test_smithsonian_bundled_builder(tmp_path: Path) -> None:
    conn = connect_db(tmp_path / "si.sqlite")
    init_db(conn)
    counts = build_smithsonian(conn)
    rebuild_fts(conn)
    assert counts["smithsonian"] > 2000
    res = search_assets(conn, "crab", source="smithsonian")
    assert res["matches"] >= 1
    conn.close()


def test_glb_pack_inspect_and_viewer(tmp_path: Path) -> None:
    # Build a minimal valid single-triangle glTF + external .bin + external .png
    verts = struct.pack("<9f", 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 2.0, 0.0)
    indices = struct.pack("<3H", 0, 1, 2)
    bin_bytes = verts + indices
    (tmp_path / "tri.bin").write_bytes(bin_bytes)
    # 1x1 PNG
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    (tmp_path / "tex.png").write_bytes(png_bytes)

    gltf = {
        "asset": {"version": "2.0", "generator": "open3d-hub-test"},
        "buffers": [{"uri": "tri.bin", "byteLength": len(bin_bytes)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(verts)},
            {"buffer": 0, "byteOffset": len(verts), "byteLength": len(indices)},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": 3,
                "type": "VEC3",
                "min": [0.0, 0.0, 0.0],
                "max": [1.0, 2.0, 0.0],
            },
            {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
        "images": [{"uri": "tex.png"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "nodes": [{"mesh": 0}],
        "scenes": [{"nodes": [0]}],
        "scene": 0,
    }
    gltf_path = tmp_path / "tri.gltf"
    gltf_path.write_text(json.dumps(gltf), encoding="utf-8")

    out_glb = tmp_path / "tri.glb"
    pack_gltf_to_glb(gltf_path, out_glb)
    info = inspect_glb(out_glb)
    assert info["vertices"] == 3
    assert info["triangles"] == 1
    assert info["images"] == 1
    assert info["bounds_m"] == [1.0, 2.0, 0.0]

    viewer = tmp_path / "viewer.html"
    generate_viewer_html(out_glb, viewer, title="Test Triangle")
    assert "model-viewer" in viewer.read_text(encoding="utf-8")

    assert _append_credit(tmp_path, "Tri", "https://example.com", "CC0") is True
    assert _append_credit(tmp_path, "Tri", "https://example.com", "CC0") is False


def test_bundle_pack_and_install_roundtrip(tmp_path: Path) -> None:
    assert SKETCHFAB_LICENSE_MAP["cc0"] == ("CC0-1.0", True, True)
    assert SKETCHFAB_LICENSE_MAP["by"] == ("CC-BY-4.0", True, True)
    assert SKETCHFAB_LICENSE_MAP["by-nc"][1] is False

    src_db = connect_db(tmp_path / "src.sqlite")
    init_db(src_db)
    build_smithsonian(src_db)
    rebuild_fts(src_db)

    bundle_zip = tmp_path / "test-bundle.zip"
    pack_res = pack_bundle(src_db, bundle_zip, tag="data-test")
    assert pack_res["manifest"]["total_assets"] > 2000
    assert bundle_zip.exists()
    src_db.close()

    dst_db = connect_db(tmp_path / "dst.sqlite")
    inst_res = install_bundle(dst_db, bundle_zip)
    assert inst_res["total_assets"] == pack_res["manifest"]["total_assets"]
    found = search_assets(dst_db, "crab", source="smithsonian")
    assert found["matches"] >= 1
    dst_db.close()


def test_sketchfab_license_normalization() -> None:
    from open3d_hub.live import _sketchfab_license_info

    assert _sketchfab_license_info({"label": "CC0 Public Domain"}) == ("CC0-1.0", True, True)
    assert _sketchfab_license_info({"label": "CC Attribution"}) == ("CC-BY-4.0", True, True)
    assert _sketchfab_license_info({"slug": "by-sa", "label": "CC Attribution-ShareAlike"}) == ("CC-BY-SA-4.0", True, True)
    assert _sketchfab_license_info({"label": "CC Attribution-NonCommercial"}) == ("CC-BY-NC-4.0", False, False)
    assert _sketchfab_license_info({"label": "CC Attribution-NonCommercial-NoDerivs"}) == ("CC-BY-NC-ND-4.0", False, False)
