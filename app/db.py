"""SQLite caching layer for Spotify playlists, tracks, and external music enrichment."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.config import DB_PATH


def init_db(db_path: Path = DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            PRAGMA journal_mode=WAL;

            CREATE TABLE IF NOT EXISTS auth_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                access_token TEXT,
                refresh_token TEXT,
                expires_at REAL,
                user_id TEXT,
                display_name TEXT,
                product TEXT,
                updated_at REAL
            );

            CREATE TABLE IF NOT EXISTS playlists (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT,
                owner_id TEXT,
                owner_name TEXT,
                is_owned INTEGER DEFAULT 0,
                is_collaborative INTEGER DEFAULT 0,
                is_public INTEGER DEFAULT 0,
                track_count INTEGER DEFAULT 0,
                image_url TEXT,
                snapshot_id TEXT,
                fetched_at REAL
            );

            CREATE TABLE IF NOT EXISTS tracks (
                id TEXT PRIMARY KEY,
                uri TEXT NOT NULL,
                name TEXT NOT NULL,
                artists_json TEXT NOT NULL,
                primary_artist TEXT NOT NULL,
                primary_artist_id TEXT,
                album_name TEXT,
                release_year INTEGER,
                duration_ms INTEGER,
                image_url TEXT,
                isrc TEXT,
                updated_at REAL
            );

            CREATE TABLE IF NOT EXISTS playlist_tracks (
                playlist_id TEXT NOT NULL,
                position INTEGER NOT NULL,
                track_id TEXT NOT NULL,
                added_at TEXT,
                PRIMARY KEY (playlist_id, position, track_id)
            );

            CREATE TABLE IF NOT EXISTS track_enrichment (
                track_id TEXT PRIMARY KEY,
                bpm REAL,
                deezer_id TEXT,
                preview_url TEXT,
                deezer_genre TEXT,
                tags_json TEXT,
                source TEXT,
                enriched_at REAL
            );

            CREATE TABLE IF NOT EXISTS artist_enrichment (
                artist_key TEXT PRIMARY KEY,
                artist_name TEXT NOT NULL,
                deezer_artist_id TEXT,
                tags_json TEXT,
                genres_json TEXT,
                related_json TEXT,
                enriched_at REAL
            );
            """

        )
        cols = {r[1] for r in conn.execute("PRAGMA table_info(artist_enrichment)").fetchall()}
        if "source" not in cols:
            conn.execute("ALTER TABLE artist_enrichment ADD COLUMN source TEXT DEFAULT ''")    
        


@contextmanager
def get_conn(db_path: Path = DB_PATH) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def get_auth_state(db_path: Path = DB_PATH) -> dict | None:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM auth_state WHERE id = 1").fetchone()
        return dict(row) if row else None


def save_auth_state(
    access_token: str,
    refresh_token: str | None,
    expires_at: float,
    user_id: str | None = None,
    display_name: str | None = None,
    product: str | None = None,
    db_path: Path = DB_PATH,
) -> None:
    existing = get_auth_state(db_path)
    effective_refresh = refresh_token or (existing.get("refresh_token") if existing else None)
    effective_uid = user_id or (existing.get("user_id") if existing else None)
    effective_name = display_name or (existing.get("display_name") if existing else None)
    effective_product = product or (existing.get("product") if existing else None)
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO auth_state (id, access_token, refresh_token, expires_at, user_id, display_name, product, updated_at)
            VALUES (1, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                access_token=excluded.access_token,
                refresh_token=excluded.refresh_token,
                expires_at=excluded.expires_at,
                user_id=excluded.user_id,
                display_name=excluded.display_name,
                product=excluded.product,
                updated_at=excluded.updated_at
            """,
            (
                access_token,
                effective_refresh,
                expires_at,
                effective_uid,
                effective_name,
                effective_product,
                time.time(),
            ),
        )


def clear_auth_state(db_path: Path = DB_PATH) -> None:
    with get_conn(db_path) as conn:
        conn.execute("DELETE FROM auth_state WHERE id = 1")


def upsert_playlists(playlists: list[dict], db_path: Path = DB_PATH) -> None:
    now = time.time()
    with get_conn(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO playlists (
                id, name, description, owner_id, owner_name,
                is_owned, is_collaborative, is_public, track_count,
                image_url, snapshot_id, fetched_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                description=excluded.description,
                owner_id=excluded.owner_id,
                owner_name=excluded.owner_name,
                is_owned=excluded.is_owned,
                is_collaborative=excluded.is_collaborative,
                is_public=excluded.is_public,
                track_count=excluded.track_count,
                image_url=excluded.image_url,
                snapshot_id=excluded.snapshot_id,
                fetched_at=excluded.fetched_at
            """,
            [
                (
                    p["id"],
                    p["name"],
                    p.get("description", ""),
                    p.get("owner_id", ""),
                    p.get("owner_name", ""),
                    1 if p.get("is_owned") else 0,
                    1 if p.get("is_collaborative") else 0,
                    1 if p.get("is_public") else 0,
                    int(p.get("track_count") or 0),
                    p.get("image_url", ""),
                    p.get("snapshot_id", ""),
                    now,
                )
                for p in playlists
            ],
        )


def list_playlists(db_path: Path = DB_PATH) -> list[dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT p.*,
                   (SELECT COUNT(*) FROM playlist_tracks pt WHERE pt.playlist_id = p.id) AS cached_count
            FROM playlists p
            ORDER BY p.is_owned DESC, p.track_count DESC, p.name COLLATE NOCASE ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def replace_playlist_tracks(
    playlist_id: str,
    tracks: list[dict],
    db_path: Path = DB_PATH,
) -> None:
    now = time.time()
    with get_conn(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO tracks (
                id, uri, name, artists_json, primary_artist, primary_artist_id,
                album_name, release_year, duration_ms, image_url, isrc, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                uri=excluded.uri,
                name=excluded.name,
                artists_json=excluded.artists_json,
                primary_artist=excluded.primary_artist,
                primary_artist_id=excluded.primary_artist_id,
                album_name=excluded.album_name,
                release_year=excluded.release_year,
                duration_ms=excluded.duration_ms,
                image_url=excluded.image_url,
                isrc=COALESCE(excluded.isrc, tracks.isrc),
                updated_at=excluded.updated_at
            """,
            [
                (
                    t["id"],
                    t["uri"],
                    t["name"],
                    json.dumps(t["artists"], ensure_ascii=False),
                    t["primary_artist"],
                    t.get("primary_artist_id", ""),
                    t.get("album_name", ""),
                    t.get("release_year"),
                    t.get("duration_ms"),
                    t.get("image_url", ""),
                    t.get("isrc"),
                    now,
                )
                for t in tracks
            ],
        )
        conn.execute("DELETE FROM playlist_tracks WHERE playlist_id = ?", (playlist_id,))
        conn.executemany(
            """
            INSERT INTO playlist_tracks (playlist_id, position, track_id, added_at)
            VALUES (?, ?, ?, ?)
            """,
            [
                (playlist_id, idx, t["id"], t.get("added_at", ""))
                for idx, t in enumerate(tracks)
            ],
        )


def get_tracks_for_playlists(
    playlist_ids: list[str],
    db_path: Path = DB_PATH,
) -> list[dict]:
    if not playlist_ids:
        return []
    placeholders = ",".join("?" for _ in playlist_ids)
    with get_conn(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT
                t.*,
                pt.playlist_id,
                pt.position,
                pt.added_at,
                p.name AS source_playlist_name,
                te.bpm,
                te.deezer_id,
                te.preview_url,
                te.deezer_genre,
                te.tags_json AS track_tags_json,
                te.enriched_at AS track_enriched_at,
                ae.tags_json AS artist_tags_json,
                ae.genres_json AS artist_genres_json,
                ae.deezer_artist_id
            FROM playlist_tracks pt
            JOIN tracks t ON t.id = pt.track_id
            LEFT JOIN playlists p ON p.id = pt.playlist_id
            LEFT JOIN track_enrichment te ON te.track_id = t.id
            LEFT JOIN artist_enrichment ae ON ae.artist_key = LOWER(TRIM(t.primary_artist))
            WHERE pt.playlist_id IN ({placeholders})
            ORDER BY pt.playlist_id, pt.position
            """,
            playlist_ids,
        ).fetchall()

    results = []
    for r in rows:
        item = dict(r)
        item["artists"] = json.loads(item.pop("artists_json") or "[]")
        item["track_tags"] = json.loads(item.pop("track_tags_json") or "[]")
        item["artist_tags"] = json.loads(item.pop("artist_tags_json") or "[]")
        item["artist_genres"] = json.loads(item.pop("artist_genres_json") or "[]")
        results.append(item)
    return results


def get_all_known_track_keys(db_path: Path = DB_PATH) -> set[tuple[str, str]]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT LOWER(TRIM(name)) AS n, LOWER(TRIM(primary_artist)) AS a FROM tracks").fetchall()
    return {(r["n"], r["a"]) for r in rows}


def get_artist_enrichment(artist_name: str, db_path: Path = DB_PATH) -> dict | None:
    key = artist_name.strip().lower()
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM artist_enrichment WHERE artist_key = ?",
            (key,),
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    d["tags"] = json.loads(d.pop("tags_json") or "[]")
    d["genres"] = json.loads(d.pop("genres_json") or "[]")
    d["related"] = json.loads(d.pop("related_json") or "[]")
    return d


def save_artist_enrichment(
    artist_name: str,
    deezer_artist_id: str | None = None,
    tags: list[str] | None = None,
    genres: list[str] | None = None,
    related: list[dict] | None = None,
    source: str = "v2",
    db_path: Path = DB_PATH,
) -> None:
    key = artist_name.strip().lower()
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO artist_enrichment (
                artist_key, artist_name, deezer_artist_id, tags_json, genres_json, related_json, source, enriched_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(artist_key) DO UPDATE SET
                deezer_artist_id=COALESCE(excluded.deezer_artist_id, artist_enrichment.deezer_artist_id),
                tags_json=CASE WHEN excluded.tags_json != '[]' THEN excluded.tags_json ELSE artist_enrichment.tags_json END,
                genres_json=CASE WHEN excluded.genres_json != '[]' THEN excluded.genres_json ELSE artist_enrichment.genres_json END,
                related_json=CASE WHEN excluded.related_json != '[]' THEN excluded.related_json ELSE artist_enrichment.related_json END,
                source=excluded.source,
                enriched_at=excluded.enriched_at
            """,
            (
                key,
                artist_name.strip(),
                deezer_artist_id,
                json.dumps(tags or [], ensure_ascii=False),
                json.dumps(genres or [], ensure_ascii=False),
                json.dumps(related or [], ensure_ascii=False),
                source,
                time.time(),
            ),
        )


def save_track_enrichment(
    track_id: str,
    bpm: float | None = None,
    deezer_id: str | None = None,
    preview_url: str | None = None,
    deezer_genre: str | None = None,
    tags: list[str] | None = None,
    source: str = "deezer",
    db_path: Path = DB_PATH,
) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO track_enrichment (
                track_id, bpm, deezer_id, preview_url, deezer_genre, tags_json, source, enriched_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(track_id) DO UPDATE SET
                bpm=COALESCE(excluded.bpm, track_enrichment.bpm),
                deezer_id=COALESCE(excluded.deezer_id, track_enrichment.deezer_id),
                preview_url=COALESCE(excluded.preview_url, track_enrichment.preview_url),
                deezer_genre=COALESCE(excluded.deezer_genre, track_enrichment.deezer_genre),
                tags_json=CASE WHEN excluded.tags_json != '[]' THEN excluded.tags_json ELSE track_enrichment.tags_json END,
                source=excluded.source,
                enriched_at=excluded.enriched_at
            """,
            (
                track_id,
                bpm,
                deezer_id,
                preview_url,
                deezer_genre,
                json.dumps(tags or [], ensure_ascii=False),
                source,
                time.time(),
            ),
        )
