"""SQLite caching layer for Spotify playlists, tracks, and external music enrichment."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.config import DB_PATH


# Kolumny z Exportify (Spotify audio features + metadane), zapisywane w track_enrichment
AUDIO_COLUMNS: tuple[tuple[str, str], ...] = (
    ("af_valence", "REAL"),
    ("af_energy", "REAL"),
    ("af_danceability", "REAL"),
    ("af_acousticness", "REAL"),
    ("af_instrumentalness", "REAL"),
    ("af_speechiness", "REAL"),
    ("af_liveness", "REAL"),
    ("af_loudness", "REAL"),
    ("af_key", "INTEGER"),
    ("af_mode", "INTEGER"),
    ("af_time_signature", "INTEGER"),
    ("ex_popularity", "INTEGER"),
    ("ex_explicit", "INTEGER"),
    ("ex_label", "TEXT"),
)
_AUDIO_SELECT = ",\n                ".join(f"te.{c}" for c, _ in AUDIO_COLUMNS)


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

            CREATE TABLE IF NOT EXISTS artist_region (
                artist_key TEXT PRIMARY KEY,
                artist_name TEXT NOT NULL,
                country TEXT NOT NULL,
                source TEXT,
                updated_at REAL
            );
            """

        )
        cols = {r[1] for r in conn.execute("PRAGMA table_info(artist_enrichment)").fetchall()}
        if "source" not in cols:
            conn.execute("ALTER TABLE artist_enrichment ADD COLUMN source TEXT DEFAULT ''")

        te_cols = {r[1] for r in conn.execute("PRAGMA table_info(track_enrichment)").fetchall()}
        for col, ddl in (
            ("mood_valence", "REAL"),
            ("mood_energy", "REAL"),
            ("mood_tags_json", "TEXT"),
            ("mood_source", "TEXT"),
        ):
            if col not in te_cols:
                conn.execute(f"ALTER TABLE track_enrichment ADD COLUMN {col} {ddl}")

        # Pełne dane audio z Exportify (osobno od oceny modelu, żeby jedno nie nadpisywało drugiego)
        te_cols = {r[1] for r in conn.execute("PRAGMA table_info(track_enrichment)").fetchall()}
        for col, ddl in AUDIO_COLUMNS:
            if col not in te_cols:
                conn.execute(f"ALTER TABLE track_enrichment ADD COLUMN {col} {ddl}")
        # Starsza wersja zapisywała valence/energy z CSV jako „ocenę nastroju" — przenosimy do kolumn audio
        conn.execute(
            """
            UPDATE track_enrichment
            SET af_valence = COALESCE(af_valence, mood_valence),
                af_energy = COALESCE(af_energy, mood_energy),
                mood_valence = NULL, mood_energy = NULL, mood_source = NULL
            WHERE mood_source = 'exportify'
            """
        )

        pl_cols = {r[1] for r in conn.execute("PRAGMA table_info(playlists)").fetchall()}
        if "tracks_snapshot_id" not in pl_cols:
            conn.execute("ALTER TABLE playlists ADD COLUMN tracks_snapshot_id TEXT")

        # Ręczne poprawki „ten utwór nie pasuje do tej grupy" — pamiętane między analizami
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS track_feedback (
                track_id TEXT NOT NULL,
                bucket_key TEXT NOT NULL,
                created_at REAL NOT NULL,
                PRIMARY KEY (track_id, bucket_key)
            )
            """
        )
        # Ręczne przypisania „ten utwór / ten artysta ma trafiać do tej grupy"
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS track_pins (
                target_type TEXT NOT NULL,
                target_key TEXT NOT NULL,
                bucket_key TEXT NOT NULL,
                created_at REAL NOT NULL,
                PRIMARY KEY (target_type, target_key)
            )
            """
        
        )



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
        # zapamiętujemy, z jakiej wersji playlisty pochodzą te utwory (patrz playlist_needs_fetch)
        conn.execute(
            "UPDATE playlists SET tracks_snapshot_id = snapshot_id WHERE id = ?",
            (playlist_id,),
        )


def playlist_needs_fetch(meta: dict, force_refresh: bool = False) -> bool:
    """Czy utwory playlisty trzeba pobrać ze Spotify od nowa: brak cache, braki albo zmiana snapshotu.

    Samo porównanie liczby utworów nie wyłapuje podmiany kilku kawałków, a snapshot_id zmienia się
    przy każdej edycji playlisty. Dla starego cache (bez zapisanego snapshotu) decyduje tylko liczba.
    """
    if force_refresh:
        return True
    cached = int(meta.get("cached_count") or 0)
    expected = int(meta.get("track_count") or 0)
    if cached == 0:
        return True
    if expected > 0 and cached < expected * 0.9:
        return True
    current = meta.get("snapshot_id") or ""
    fetched = meta.get("tracks_snapshot_id") or ""
    return bool(current and fetched and current != fetched)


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
                te.mood_valence,
                te.mood_energy,
                te.mood_tags_json,
                te.mood_source,
                {_AUDIO_SELECT},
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
        item["mood_tags"] = json.loads(item.pop("mood_tags_json") or "[]")
        item["artist_tags"] = json.loads(item.pop("artist_tags_json") or "[]")
        item["artist_genres"] = json.loads(item.pop("artist_genres_json") or "[]")
        results.append(item)
    return results


def get_tracks_by_ids(track_ids: list[str], db_path: Path = DB_PATH) -> list[dict]:
    """Utwory (z danymi wzbogacającymi) po identyfikatorach — bez względu na playlistę."""
    ids = list(dict.fromkeys(i for i in track_ids if i))
    results: list[dict] = []
    with get_conn(db_path) as conn:
        for start in range(0, len(ids), 500):  # limit zmiennych SQLite
            chunk = ids[start : start + 500]
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"""
                SELECT
                    t.*,
                    te.bpm,
                    te.deezer_id,
                    te.preview_url,
                    te.deezer_genre,
                    te.tags_json AS track_tags_json,
                    te.enriched_at AS track_enriched_at,
                    te.mood_valence,
                    te.mood_energy,
                    te.mood_tags_json,
                    te.mood_source,
                    {_AUDIO_SELECT},
                    ae.tags_json AS artist_tags_json,
                    ae.genres_json AS artist_genres_json,
                    ae.deezer_artist_id
                FROM tracks t
                LEFT JOIN track_enrichment te ON te.track_id = t.id
                LEFT JOIN artist_enrichment ae ON ae.artist_key = LOWER(TRIM(t.primary_artist))
                WHERE t.id IN ({placeholders})
                """,
                chunk,
            ).fetchall()
            for r in rows:
                item = dict(r)
                item["artists"] = json.loads(item.pop("artists_json") or "[]")
                item["track_tags"] = json.loads(item.pop("track_tags_json") or "[]")
                item["mood_tags"] = json.loads(item.pop("mood_tags_json") or "[]")
                item["artist_tags"] = json.loads(item.pop("artist_tags_json") or "[]")
                item["artist_genres"] = json.loads(item.pop("artist_genres_json") or "[]")
                results.append(item)
    return results


def add_track_ban(track_id: str, bucket_key: str, db_path: Path = DB_PATH) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO track_feedback (track_id, bucket_key, created_at) VALUES (?, ?, ?)",
            (track_id, bucket_key, time.time()),
        )


def get_track_bans(db_path: Path = DB_PATH) -> dict[str, set[str]]:
    """track_id -> zbiór grup, do których ten utwór ręcznie uznano za niepasujący."""
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT track_id, bucket_key FROM track_feedback").fetchall()
    bans: dict[str, set[str]] = {}
    for r in rows:
        bans.setdefault(r["track_id"], set()).add(r["bucket_key"])
    return bans


def count_track_bans(db_path: Path = DB_PATH) -> int:
    with get_conn(db_path) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM track_feedback").fetchone()[0])


def clear_track_bans(db_path: Path = DB_PATH) -> int:
    with get_conn(db_path) as conn:
        cur = conn.execute("DELETE FROM track_feedback")
        return cur.rowcount
    
def add_pin(target_type: str, target_key: str, bucket_key: str, db_path: Path = DB_PATH) -> None:
    norm_type = "artist" if target_type == "artist" else "track"
    norm_key = target_key.strip().lower() if norm_type == "artist" else target_key.strip()
    if not norm_key or not bucket_key:
        return
    with get_conn(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO track_pins (target_type, target_key, bucket_key, created_at) VALUES (?, ?, ?, ?)",
            (norm_type, norm_key, bucket_key.strip(), time.time()),
        )


def get_pins(db_path: Path = DB_PATH) -> tuple[dict[str, str], dict[str, str]]:
    """Zwraca (track_pins, artist_pins): mapowanie id utworu lub nazwy artysty (lower) -> bucket_key."""
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT target_type, target_key, bucket_key FROM track_pins").fetchall()
    track_pins: dict[str, str] = {}
    artist_pins: dict[str, str] = {}
    for r in rows:
        if r["target_type"] == "artist":
            artist_pins[r["target_key"]] = r["bucket_key"]
        else:
            track_pins[r["target_key"]] = r["bucket_key"]
    return track_pins, artist_pins


def count_pins(db_path: Path = DB_PATH) -> int:
    with get_conn(db_path) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM track_pins").fetchone()[0])


def clear_pins(db_path: Path = DB_PATH) -> int:
    with get_conn(db_path) as conn:
        cur = conn.execute("DELETE FROM track_pins")
        return cur.rowcount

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


def get_artist_regions(artist_keys, db_path: Path = DB_PATH) -> dict[str, str]:
    """artist_key (lower/strip) -> kod kraju ISO-2 (lub "??" gdy model nie wiedział)."""
    keys = list(dict.fromkeys(k for k in artist_keys if k))
    out: dict[str, str] = {}
    with get_conn(db_path) as conn:
        for i in range(0, len(keys), 500):
            chunk = keys[i : i + 500]
            marks = ",".join("?" * len(chunk))
            for r in conn.execute(
                f"SELECT artist_key, country FROM artist_region WHERE artist_key IN ({marks})", chunk
            ):
                out[r["artist_key"]] = r["country"]
    return out


def save_artist_regions(entries: list[tuple[str, str]], source: str = "llm", db_path: Path = DB_PATH) -> None:
    """entries: (nazwa artysty, kod kraju)."""
    now = time.time()
    with get_conn(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO artist_region (artist_key, artist_name, country, source, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(artist_key) DO UPDATE SET
                country=excluded.country, source=excluded.source, updated_at=excluded.updated_at
            """,
            [(name.strip().lower(), name.strip(), country, source, now) for name, country in entries if name.strip()],
        )


def save_track_mood(
    track_id: str,
    valence: float | None,
    energy: float | None,
    tags: list[str] | None = None,
    source: str = "llm",
    db_path: Path = DB_PATH,
) -> None:
    """Zapisuje ocenę nastroju. Nie rusza enriched_at, więc BPM/podglądy nadal się dociągną."""
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO track_enrichment (track_id, mood_valence, mood_energy, mood_tags_json, mood_source)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(track_id) DO UPDATE SET
                mood_valence=excluded.mood_valence,
                mood_energy=excluded.mood_energy,
                mood_tags_json=excluded.mood_tags_json,
                mood_source=excluded.mood_source
            """,
            (track_id, valence, energy, json.dumps(tags or [], ensure_ascii=False), source),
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
def save_exportify_rows(rows: list[dict], db_path: Path = DB_PATH) -> dict:
    """Zapisuje dane z Exportify: gatunki, BPM oraz pełne audio features (valence, energy, danceability,
    acousticness, instrumentalness, speechiness, liveness, loudness, tonacja, metrum), popularność,
    flagę explicit i wytwórnię. Ocen modelu (LLM) nie rusza."""
    empty = {"imported": 0, "with_genres": 0, "with_mood": 0, "with_bpm": 0, "missing_genres": 0, "with_audio": 0}
    if not rows:
        return empty

    now = time.time()
    with_genres = sum(1 for r in rows if r.get("tags"))
    with_mood = sum(1 for r in rows if r.get("valence") is not None or r.get("energy") is not None)
    with_bpm = sum(1 for r in rows if r.get("bpm") and r["bpm"] > 0)
    with_audio = sum(1 for r in rows if r.get("acousticness") is not None or r.get("danceability") is not None)

    with get_conn(db_path) as conn:
        # Upewniamy się, że utwór istnieje w tabeli tracks (nie nadpisujemy danych pobranych ze Spotify)
        conn.executemany(
            """
            INSERT INTO tracks (
                id, uri, name, artists_json, primary_artist, primary_artist_id,
                album_name, release_year, duration_ms, image_url, isrc, updated_at
            ) VALUES (?, ?, ?, ?, ?, '', ?, ?, ?, '', ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                release_year=COALESCE(tracks.release_year, excluded.release_year),
                duration_ms=COALESCE(tracks.duration_ms, excluded.duration_ms),
                isrc=COALESCE(tracks.isrc, excluded.isrc)
            """,
            [
                (
                    r["id"], r["uri"], r["name"], json.dumps(r["artists"], ensure_ascii=False),
                    r["primary_artist"], r.get("album_name", ""), r.get("release_year"),
                    r.get("duration_ms"), r.get("isrc"), now,
                )
                for r in rows
            ],
        )

        conn.executemany(
            """
            INSERT INTO track_enrichment (
                track_id, bpm, tags_json, source, enriched_at,
                af_valence, af_energy, af_danceability, af_acousticness, af_instrumentalness,
                af_speechiness, af_liveness, af_loudness, af_key, af_mode, af_time_signature,
                ex_popularity, ex_explicit, ex_label
            ) VALUES (?, ?, ?, 'exportify', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(track_id) DO UPDATE SET
                bpm=COALESCE(excluded.bpm, track_enrichment.bpm),
                tags_json=CASE
                    WHEN excluded.tags_json != '[]' THEN excluded.tags_json
                    ELSE track_enrichment.tags_json
                END,
                source=CASE
                    WHEN excluded.tags_json != '[]' OR excluded.bpm IS NOT NULL THEN 'exportify'
                    ELSE track_enrichment.source
                END,
                enriched_at=CASE
                    WHEN excluded.bpm IS NOT NULL THEN COALESCE(track_enrichment.enriched_at, excluded.enriched_at)
                    ELSE track_enrichment.enriched_at
                END,
                af_valence=COALESCE(excluded.af_valence, track_enrichment.af_valence),
                af_energy=COALESCE(excluded.af_energy, track_enrichment.af_energy),
                af_danceability=COALESCE(excluded.af_danceability, track_enrichment.af_danceability),
                af_acousticness=COALESCE(excluded.af_acousticness, track_enrichment.af_acousticness),
                af_instrumentalness=COALESCE(excluded.af_instrumentalness, track_enrichment.af_instrumentalness),
                af_speechiness=COALESCE(excluded.af_speechiness, track_enrichment.af_speechiness),
                af_liveness=COALESCE(excluded.af_liveness, track_enrichment.af_liveness),
                af_loudness=COALESCE(excluded.af_loudness, track_enrichment.af_loudness),
                af_key=COALESCE(excluded.af_key, track_enrichment.af_key),
                af_mode=COALESCE(excluded.af_mode, track_enrichment.af_mode),
                af_time_signature=COALESCE(excluded.af_time_signature, track_enrichment.af_time_signature),
                ex_popularity=COALESCE(excluded.ex_popularity, track_enrichment.ex_popularity),
                ex_explicit=COALESCE(excluded.ex_explicit, track_enrichment.ex_explicit),
                ex_label=COALESCE(excluded.ex_label, track_enrichment.ex_label)
            """,
            [
                (
                    r["id"], r.get("bpm"), json.dumps(r.get("tags") or [], ensure_ascii=False),
                    now if r.get("bpm") else None,
                    r.get("valence"), r.get("energy"), r.get("danceability"), r.get("acousticness"),
                    r.get("instrumentalness"), r.get("speechiness"), r.get("liveness"), r.get("loudness"),
                    r.get("key"), r.get("mode"), r.get("time_signature"),
                    r.get("popularity"), None if r.get("explicit") is None else int(bool(r["explicit"])),
                    r.get("label") or None,
                )
                for r in rows
            ],
        )

    return {
        "imported": len(rows),
        "with_genres": with_genres,
        "with_mood": with_mood,
        "with_bpm": with_bpm,
        "with_audio": with_audio,
        "missing_genres": len(rows) - with_genres,
    }
