"""Unified SQLite + FTS5 catalog schema and query engine."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .config import get_db_path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT,
    authors TEXT,
    licence TEXT,
    commercial_ok INTEGER NOT NULL DEFAULT 0,
    redistributable INTEGER NOT NULL DEFAULT 0,
    credit TEXT,
    kind TEXT NOT NULL DEFAULT 'model',
    style TEXT,
    creation TEXT,
    category TEXT,
    tags TEXT,
    description TEXT,
    size_x REAL,
    size_y REAL,
    size_z REAL,
    max_dim_m REAL,
    polycount INTEGER,
    max_texture_px INTEGER,
    aesthetic_score REAL,
    popularity REAL,
    tileable INTEGER,
    rigged INTEGER,
    animated INTEGER,
    thumbnail_url TEXT,
    acquire TEXT NOT NULL DEFAULT 'direct',
    downloads TEXT,
    attributes TEXT,
    published TEXT
);

CREATE INDEX IF NOT EXISTS idx_assets_source ON assets(source);
CREATE INDEX IF NOT EXISTS idx_assets_kind ON assets(kind);
CREATE INDEX IF NOT EXISTS idx_assets_acquire ON assets(acquire);
CREATE INDEX IF NOT EXISTS idx_assets_commercial ON assets(commercial_ok);
CREATE INDEX IF NOT EXISTS idx_assets_style ON assets(style);
CREATE INDEX IF NOT EXISTS idx_assets_aesthetic ON assets(aesthetic_score);
CREATE INDEX IF NOT EXISTS idx_assets_max_dim ON assets(max_dim_m);

CREATE VIRTUAL TABLE IF NOT EXISTS assets_fts USING fts5(
    title,
    category,
    tags,
    description,
    source,
    content='assets',
    content_rowid='rowid',
    tokenize='porter unicode61'
);
"""


@dataclass
class AssetRecord:
    id: str
    source: str
    source_id: str
    title: str
    url: str = ""
    authors: list[str] = field(default_factory=list)
    licence: str = "Unknown"
    commercial_ok: bool = False
    redistributable: bool = False
    credit: str = ""
    kind: str = "model"
    style: str | None = None
    creation: str | None = None
    category: str = ""
    tags: list[str] = field(default_factory=list)
    description: str = ""
    size_x: float | None = None
    size_y: float | None = None
    size_z: float | None = None
    max_dim_m: float | None = None
    polycount: int | None = None
    max_texture_px: int | None = None
    aesthetic_score: float | None = None
    popularity: float | None = None
    tileable: bool | None = None
    rigged: bool | None = None
    animated: bool | None = None
    thumbnail_url: str | None = None
    acquire: str = "direct"  # direct | zip | api_key | hf_token | local_kit | manual
    downloads: dict[str, Any] = field(default_factory=dict)
    attributes: dict[str, Any] = field(default_factory=dict)
    published: str | None = None

    def to_db_tuple(self) -> tuple[Any, ...]:
        max_dim = self.max_dim_m
        if max_dim is None:
            dims = [d for d in (self.size_x, self.size_y, self.size_z) if d is not None]
            max_dim = max(dims) if dims else None
        return (
            self.id,
            self.source,
            self.source_id,
            self.title,
            self.url,
            json.dumps(self.authors, ensure_ascii=False),
            self.licence,
            1 if self.commercial_ok else 0,
            1 if self.redistributable else 0,
            self.credit,
            self.kind,
            self.style,
            self.creation,
            self.category,
            " ".join(self.tags) if isinstance(self.tags, list) else str(self.tags or ""),
            self.description,
            self.size_x,
            self.size_y,
            self.size_z,
            max_dim,
            self.polycount,
            self.max_texture_px,
            self.aesthetic_score,
            self.popularity,
            None if self.tileable is None else (1 if self.tileable else 0),
            None if self.rigged is None else (1 if self.rigged else 0),
            None if self.animated is None else (1 if self.animated else 0),
            self.thumbnail_url,
            self.acquire,
            json.dumps(self.downloads, ensure_ascii=False),
            json.dumps(self.attributes, ensure_ascii=False),
            self.published,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def connect_db(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def clear_source(conn: sqlite3.Connection, source: str) -> None:
    conn.execute("DELETE FROM assets WHERE source = ?", (source,))


def insert_assets(conn: sqlite3.Connection, records: Iterable[AssetRecord], batch_size: int = 5000) -> int:
    sql = """
    INSERT OR REPLACE INTO assets (
        id, source, source_id, title, url, authors, licence,
        commercial_ok, redistributable, credit, kind, style, creation,
        category, tags, description, size_x, size_y, size_z, max_dim_m,
        polycount, max_texture_px, aesthetic_score, popularity,
        tileable, rigged, animated, thumbnail_url, acquire,
        downloads, attributes, published
    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """
    total = 0
    batch: list[tuple[Any, ...]] = []
    for rec in records:
        batch.append(rec.to_db_tuple())
        if len(batch) >= batch_size:
            conn.executemany(sql, batch)
            total += len(batch)
            batch.clear()
    if batch:
        conn.executemany(sql, batch)
        total += len(batch)
    return total


def rebuild_fts(conn: sqlite3.Connection) -> None:
    conn.execute("INSERT INTO assets_fts(assets_fts) VALUES('rebuild')")
    conn.commit()


def _format_fts_query(query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_]+", query.strip())
    if not tokens:
        return ""
    return " AND ".join(f'"{tok}"*' if len(tok) >= 3 else f'"{tok}"' for tok in tokens)


def row_to_public_dict(row: sqlite3.Row, full: bool = False) -> dict[str, Any]:
    size_m = (
        [round(row["size_x"], 4), round(row["size_y"], 4), round(row["size_z"], 4)]
        if row["size_x"] is not None and row["size_y"] is not None and row["size_z"] is not None
        else None
    )
    out: dict[str, Any] = {
        "id": row["id"],
        "source": row["source"],
        "title": row["title"],
        "kind": row["kind"],
        "style": row["style"],
        "licence": row["licence"],
        "commercial_ok": bool(row["commercial_ok"]),
        "redistributable": bool(row["redistributable"]),
        "acquire": row["acquire"],
        "size_m": size_m,
        "polycount": row["polycount"],
        "aesthetic_score": round(row["aesthetic_score"], 3) if row["aesthetic_score"] is not None else None,
        "thumbnail_url": row["thumbnail_url"],
        "url": row["url"],
    }
    if full:
        out.update(
            {
                "source_id": row["source_id"],
                "authors": json.loads(row["authors"]) if row["authors"] else [],
                "credit": row["credit"],
                "creation": row["creation"],
                "category": row["category"],
                "tags": row["tags"].split() if row["tags"] else [],
                "description": row["description"],
                "max_dim_m": row["max_dim_m"],
                "max_texture_px": row["max_texture_px"],
                "popularity": row["popularity"],
                "tileable": None if row["tileable"] is None else bool(row["tileable"]),
                "rigged": None if row["rigged"] is None else bool(row["rigged"]),
                "animated": None if row["animated"] is None else bool(row["animated"]),
                "downloads": json.loads(row["downloads"]) if row["downloads"] else {},
                "attributes": json.loads(row["attributes"]) if row["attributes"] else {},
                "published": row["published"],
            }
        )
    else:
        if row["description"]:
            out["description"] = row["description"][:180]
    return out


def search_assets(
    conn: sqlite3.Connection,
    query: str = "",
    *,
    source: str | None = None,
    kind: str | None = None,
    style: str | None = None,
    commercial_only: bool = False,
    redistributable_only: bool = False,
    direct_only: bool = False,
    min_aesthetic: float | None = None,
    min_size: float | None = None,
    max_size: float | None = None,
    max_polycount: int | None = None,
    rigged: bool = False,
    animated: bool = False,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    where: list[str] = []
    params: list[Any] = []

    if source:
        sources = [s.strip() for s in source.split(",") if s.strip()]
        placeholders = ",".join("?" for _ in sources)
        where.append(f"a.source IN ({placeholders})")
        params.extend(sources)
    if kind:
        where.append("a.kind = ?")
        params.append(kind)
    if style:
        where.append("a.style = ?")
        params.append(style)
    if commercial_only:
        where.append("a.commercial_ok = 1")
    if redistributable_only:
        where.append("a.redistributable = 1")
    if direct_only:
        where.append("a.acquire IN ('direct', 'zip')")
    if min_aesthetic is not None:
        where.append("a.aesthetic_score IS NOT NULL AND a.aesthetic_score >= ?")
        params.append(min_aesthetic)
    if min_size is not None:
        where.append("a.max_dim_m IS NOT NULL AND a.max_dim_m >= ?")
        params.append(min_size)
    if max_size is not None:
        where.append("a.max_dim_m IS NOT NULL AND a.max_dim_m <= ?")
        params.append(max_size)
    if max_polycount is not None:
        where.append("a.polycount IS NOT NULL AND a.polycount <= ?")
        params.append(max_polycount)
    if rigged:
        where.append("a.rigged = 1")
    if animated:
        where.append("a.animated = 1")

    fts_q = _format_fts_query(query)
    if fts_q:
        join_sql = "JOIN assets_fts ON assets_fts.rowid = a.rowid"
        where.append("assets_fts MATCH ?")
        params.append(fts_q)
        order_sql = (
            "ORDER BY (bm25(assets_fts, 4.0, 2.0, 1.5, 1.0, 0.5) "
            "- COALESCE(a.aesthetic_score, 0) * 0.25 "
            "- CASE WHEN a.acquire IN ('direct', 'zip') THEN 0.5 ELSE 0.0 END)"
        )
    else:
        join_sql = ""
        order_sql = (
            "ORDER BY COALESCE(a.aesthetic_score, 0) DESC, "
            "COALESCE(a.popularity, 0) DESC, a.id ASC"
        )

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    count_sql = f"SELECT COUNT(*) FROM assets a {join_sql} {where_sql}"
    total = conn.execute(count_sql, params).fetchone()[0]

    select_sql = f"""
        SELECT a.* FROM assets a
        {join_sql}
        {where_sql}
        {order_sql}
        LIMIT ? OFFSET ?
    """
    rows = conn.execute(select_sql, [*params, limit, offset]).fetchall()
    return {
        "matches": total,
        "returned": len(rows),
        "results": [row_to_public_dict(r, full=False) for r in rows],
    }


def get_asset(conn: sqlite3.Connection, asset_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
    if row is None:
        return None
    return row_to_public_dict(row, full=True)


def get_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    total = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
    models = conn.execute("SELECT COUNT(*) FROM assets WHERE kind = 'model'").fetchone()[0]
    direct_models = conn.execute(
        "SELECT COUNT(*) FROM assets WHERE kind = 'model' AND acquire IN ('direct', 'zip')"
    ).fetchone()[0]
    commercial_models = conn.execute(
        "SELECT COUNT(*) FROM assets WHERE kind = 'model' AND commercial_ok = 1"
    ).fetchone()[0]

    by_source: list[dict[str, Any]] = []
    for r in conn.execute(
        """
        SELECT source, acquire, COUNT(*) as total,
               SUM(CASE WHEN kind='model' THEN 1 ELSE 0 END) as models,
               SUM(CASE WHEN commercial_ok=1 THEN 1 ELSE 0 END) as commercial
        FROM assets
        GROUP BY source, acquire
        ORDER BY total DESC
        """
    ).fetchall():
        by_source.append(dict(r))

    by_kind = {
        r[0]: r[1]
        for r in conn.execute("SELECT kind, COUNT(*) FROM assets GROUP BY kind ORDER BY COUNT(*) DESC").fetchall()
    }
    meta = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM meta").fetchall()}
    return {
        "total_assets": total,
        "total_models": models,
        "direct_download_models": direct_models,
        "commercial_ok_models": commercial_models,
        "by_kind": by_kind,
        "by_source": by_source,
        "meta": meta,
    }
