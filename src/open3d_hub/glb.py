"""Pure-Python glTF -> GLB 2.0 packer, GLB inspector, and standalone 3D HTML previewer."""

from __future__ import annotations

import base64
import html
import json
import mimetypes
import struct
import urllib.parse
from pathlib import Path
from typing import Any

GLB_MAGIC = b"glTF"
GLB_VERSION = 2
CHUNK_JSON = b"JSON"
CHUNK_BIN = b"BIN\x00"


def _pad4(data: bytearray, pad_byte: int = 0) -> None:
    rem = len(data) % 4
    if rem:
        data.extend(bytes([pad_byte]) * (4 - rem))


def _decode_data_uri(uri: str) -> tuple[bytes, str | None]:
    header, b64 = uri.split(",", 1)
    mime = None
    if header.startswith("data:"):
        meta = header[5:]
        if ";" in meta:
            mime = meta.split(";", 1)[0] or None
    return base64.b64decode(b64), mime


def _guess_mime(path_or_uri: str) -> str:
    lower = path_or_uri.lower()
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".jpg") or lower.endswith(".jpeg"):
        return "image/jpeg"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".ktx2"):
        return "image/ktx2"
    guessed, _ = mimetypes.guess_type(path_or_uri)
    return guessed or "application/octet-stream"


def pack_gltf_to_glb(gltf_path: Path, out_glb: Path) -> Path:
    """Pack a .gltf file plus all external .bin buffers and image files into one .glb."""
    base_dir = gltf_path.parent
    gltf = json.loads(gltf_path.read_text(encoding="utf-8"))

    bin_blob = bytearray()
    buffer_views: list[dict[str, Any]] = list(gltf.get("bufferViews") or [])
    orig_buffers: list[dict[str, Any]] = list(gltf.get("buffers") or [])

    # Concatenate all existing buffers into the single GLB binary chunk, tracking offsets
    buf_offsets: list[int] = []
    for buf in orig_buffers:
        _pad4(bin_blob, 0)
        buf_offsets.append(len(bin_blob))
        uri = buf.get("uri")
        if not uri:
            raise ValueError(f"Unsupported glTF buffer without URI in {gltf_path}")
        if uri.startswith("data:"):
            raw, _ = _decode_data_uri(uri)
        else:
            rel = urllib.parse.unquote(uri)
            raw = (base_dir / rel).read_bytes()
        bin_blob.extend(raw)

    # Remap existing bufferViews to buffer 0 with updated byteOffset
    for bv in buffer_views:
        buf_idx = bv.get("buffer", 0)
        bv["buffer"] = 0
        bv["byteOffset"] = bv.get("byteOffset", 0) + buf_offsets[buf_idx]

    # Embed all external/data-URI images into the BIN chunk as new bufferViews
    images: list[dict[str, Any]] = list(gltf.get("images") or [])
    for img in images:
        uri = img.get("uri")
        if not uri:
            continue
        _pad4(bin_blob, 0)
        offset = len(bin_blob)
        if uri.startswith("data:"):
            raw, mime = _decode_data_uri(uri)
            mime_type = img.get("mimeType") or mime or "image/png"
        else:
            rel = urllib.parse.unquote(uri)
            raw = (base_dir / rel).read_bytes()
            mime_type = img.get("mimeType") or _guess_mime(rel)
        bin_blob.extend(raw)
        bv_idx = len(buffer_views)
        buffer_views.append(
            {
                "buffer": 0,
                "byteOffset": offset,
                "byteLength": len(raw),
            }
        )
        img.pop("uri", None)
        img["bufferView"] = bv_idx
        img["mimeType"] = mime_type

    _pad4(bin_blob, 0)
    gltf["bufferViews"] = buffer_views
    if images:
        gltf["images"] = images
    gltf["buffers"] = [{"byteLength": len(bin_blob)}] if bin_blob else []

    json_bytes = bytearray(json.dumps(gltf, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    _pad4(json_bytes, 0x20)

    total_len = 12 + 8 + len(json_bytes) + (8 + len(bin_blob) if bin_blob else 0)
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    with out_glb.open("wb") as f:
        f.write(struct.pack("<4sII", GLB_MAGIC, GLB_VERSION, total_len))
        f.write(struct.pack("<I4s", len(json_bytes), CHUNK_JSON))
        f.write(json_bytes)
        if bin_blob:
            f.write(struct.pack("<I4s", len(bin_blob), CHUNK_BIN))
            f.write(bin_blob)
    return out_glb


def inspect_glb(glb_path: Path) -> dict[str, Any]:
    """Read GLB 2.0 header and JSON chunk for fast metadata inspection."""
    with glb_path.open("rb") as f:
        header = f.read(12)
        if len(header) < 12:
            raise ValueError(f"Invalid GLB file (too short): {glb_path}")
        magic, version, total_len = struct.unpack("<4sII", header)
        if magic != GLB_MAGIC:
            raise ValueError(f"Not a GLB file (magic={magic!r}): {glb_path}")
        chunk_len, chunk_type = struct.unpack("<I4s", f.read(8))
        if chunk_type != CHUNK_JSON:
            raise ValueError(f"Expected JSON first chunk, got {chunk_type!r}")
        gltf = json.loads(f.read(chunk_len).decode("utf-8"))

    total_verts = 0
    total_tris = 0
    mins = [float("inf")] * 3
    maxs = [float("-inf")] * 3
    has_bounds = False

    accessors = gltf.get("accessors") or []
    for mesh in gltf.get("meshes") or []:
        for prim in mesh.get("primitives") or []:
            pos_idx = (prim.get("attributes") or {}).get("POSITION")
            if pos_idx is not None and pos_idx < len(accessors):
                pos_acc = accessors[pos_idx]
                total_verts += int(pos_acc.get("count", 0))
                if "min" in pos_acc and "max" in pos_acc:
                    has_bounds = True
                    for k in range(3):
                        mins[k] = min(mins[k], float(pos_acc["min"][k]))
                        maxs[k] = max(maxs[k], float(pos_acc["max"][k]))
            idx_idx = prim.get("indices")
            if idx_idx is not None and idx_idx < len(accessors):
                total_tris += int(accessors[idx_idx].get("count", 0)) // 3
            elif pos_idx is not None and pos_idx < len(accessors):
                total_tris += int(accessors[pos_idx].get("count", 0)) // 3

    return {
        "file": str(glb_path),
        "glb_version": version,
        "bytes": total_len,
        "generator": (gltf.get("asset") or {}).get("generator"),
        "nodes": len(gltf.get("nodes") or []),
        "meshes": len(gltf.get("meshes") or []),
        "materials": len(gltf.get("materials") or []),
        "images": len(gltf.get("images") or []),
        "vertices": total_verts,
        "triangles": total_tris,
        "bounds_m": [round(maxs[k] - mins[k], 4) for k in range(3)] if has_bounds else None,
    }


def generate_viewer_html(
    glb_path: Path,
    out_html: Path,
    title: str | None = None,
    meta: dict[str, Any] | None = None,
) -> Path:
    """Create a self-contained interactive 3D HTML preview page for a local .glb file."""
    info = inspect_glb(glb_path)
    display_title = html.escape(title or glb_path.stem)
    b64 = base64.b64encode(glb_path.read_bytes()).decode("ascii")

    rows: list[tuple[str, str]] = [
        ("File", glb_path.name),
        ("Size", f"{info['bytes'] / (1024 * 1024):.2f} MB"),
        ("Geometry", f"{info['triangles']:,} tris / {info['vertices']:,} verts"),
        ("Structure", f"{info['nodes']} nodes / {info['materials']} materials / {info['images']} images"),
    ]
    if info.get("bounds_m"):
        bx, by, bz = info["bounds_m"]
        rows.append(("Bounds (m)", f"{bx} × {by} × {bz} m"))
    if meta:
        for key in ("id", "source", "licence", "credit"):
            if meta.get(key):
                rows.append((key.capitalize(), str(meta[key])))

    kv_html = "\n".join(
        f'<div class="k">{html.escape(k)}</div><div class="v">{html.escape(v)}</div>'
        for k, v in rows
    )

    doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Open3D Hub — {display_title}</title>
  <script type="module" src="https://ajax.googleapis.com/ajax/libs/model-viewer/4.0.0/model-viewer.min.js"></script>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif;
      background: #111318;
      color: #e6e8ee;
      height: 100vh;
      display: grid;
      grid-template-columns: 1fr 320px;
    }}
    model-viewer {{
      width: 100%;
      height: 100%;
      background: radial-gradient(circle at 50% 45%, #2a2f3a 0%, #111318 75%);
    }}
    aside {{
      padding: 20px;
      border-left: 1px solid #242936;
      background: #161922;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }}
    h1 {{ font-size: 18px; font-weight: 600; word-break: break-word; }}
    .kv {{ display: grid; grid-template-columns: 92px 1fr; gap: 6px 10px; font-size: 13px; line-height: 1.5; }}
    .k {{ color: #8c95a6; }}
    .v {{ color: #e6e8ee; word-break: break-word; }}
    button {{
      padding: 8px 12px;
      border-radius: 8px;
      border: 1px solid #353d52;
      background: #222736;
      color: #e6e8ee;
      cursor: pointer;
      font-size: 13px;
    }}
    button:hover {{ background: #2c3347; }}
    .controls {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  </style>
</head>
<body>
  <model-viewer
    id="mv"
    alt="{display_title}"
    camera-controls
    auto-rotate
    shadow-intensity="1"
    exposure="1.1"
    environment-image="neutral"
  ></model-viewer>
  <aside>
    <h1>{display_title}</h1>
    <div class="controls">
      <button id="toggleRotate">Toggle Rotate</button>
      <button id="resetCam">Reset View</button>
    </div>
    <div class="kv">{kv_html}</div>
  </aside>
  <script>
    const b64 = "{b64}";
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const mv = document.getElementById("mv");
    mv.src = URL.createObjectURL(new Blob([bytes], {{ type: "model/gltf-binary" }}));
    document.getElementById("toggleRotate").addEventListener("click", () => {{
      if (mv.hasAttribute("auto-rotate")) mv.removeAttribute("auto-rotate");
      else mv.setAttribute("auto-rotate", "");
    }});
    document.getElementById("resetCam").addEventListener("click", () => {{
      mv.cameraOrbit = "auto auto auto";
      mv.fieldOfView = "auto";
    }});
  </script>
</body>
</html>
"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(doc, encoding="utf-8")
    return out_html
