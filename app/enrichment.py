"""Async music enrichment using Deezer Public API (no key) + optional Last.fm API."""

from __future__ import annotations

import asyncio
import re
from typing import Callable

import httpx

from app import db
from app.config import load_config

DEEZER_BASE = "https://api.deezer.com"
LASTFM_BASE = "https://ws.audioscrobbler.com/2.0/"

_CLEAN_TITLE_RE = re.compile(
    r"\s*[\(\[](?:feat\.?|ft\.?|with|remaster(?:ed)?|radio edit|deluxe|bonus|live|acoustic|mono|stereo|version).*?[\)\]]",
    re.IGNORECASE,
)


def clean_track_title(title: str) -> str:
    cleaned = _CLEAN_TITLE_RE.sub("", title)
    if " - " in cleaned:
        left, right = cleaned.split(" - ", 1)
        if any(
            kw in right.lower()
            for kw in ("remaster", "edit", "version", "mix", "live", "feat", "acoustic")
        ):
            cleaned = left
    return cleaned.strip() or title.strip()


async def _deezer_get(client: httpx.AsyncClient, path: str, params: dict | None = None) -> dict:
    for attempt in range(4):
        try:
            resp = await client.get(f"{DEEZER_BASE}{path}", params=params)
            if resp.status_code == 429:
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            if resp.status_code >= 400:
                return {}
            data = resp.json()
            if isinstance(data, dict) and isinstance(data.get("error"), dict):
                # Deezer error code 4 = Quota limit exceeded
                if data["error"].get("code") == 4:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                return {}
            return data if isinstance(data, dict) else {}
        except httpx.HTTPError:
            await asyncio.sleep(0.5 * (attempt + 1))
    return {}


async def _lastfm_get(client: httpx.AsyncClient, api_key: str, method: str, **kwargs: str) -> dict:
    if not api_key:
        return {}
    params = {"method": method, "api_key": api_key, "format": "json", **kwargs}
    try:
        resp = await client.get(LASTFM_BASE, params=params)
        if resp.status_code != 200:
            return {}
        data = resp.json()
        return data if isinstance(data, dict) else {}
    except (httpx.HTTPError, ValueError):
        return {}


async def _enrich_single_artist(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    artist_name: str,
    lastfm_key: str,
) -> None:
    async with sem:
        deezer_artist_id: str | None = None
        genres: list[str] = []
        related: list[dict] = []
        tags: list[str] = []

        # 1. Deezer artist search -> top track album genres + related artists
        search_res = await _deezer_get(client, "/search/artist", {"q": artist_name, "limit": 1})
        artists_data = search_res.get("data") or []
        if artists_data:
            best = artists_data[0]
            deezer_artist_id = str(best.get("id") or "")
            if deezer_artist_id:
                top_task = _deezer_get(client, f"/artist/{deezer_artist_id}/top", {"limit": 5})
                rel_task = _deezer_get(client, f"/artist/{deezer_artist_id}/related", {"limit": 10})
                top_res, rel_res = await asyncio.gather(top_task, rel_task)

                top_tracks = top_res.get("data") or []
                checked_albums: set[str] = set()
                for tr in top_tracks:
                    album_id = (tr.get("album") or {}).get("id")
                    if not album_id or str(album_id) in checked_albums:
                        continue
                    checked_albums.add(str(album_id))
                    album_res = await _deezer_get(client, f"/album/{album_id}")
                    genres_data = (album_res.get("genres") or {}).get("data") or []
                    genres = [
                        g.get("name", "").strip()
                        for g in genres_data
                        if g.get("name")
                    ]
                    if genres or len(checked_albums) >= 3:
                        break
                    
                for rel in rel_res.get("data") or []:
                    if rel.get("id") and rel.get("name"):
                        related.append(
                            {
                                "id": str(rel["id"]),
                                "name": rel["name"],
                                "picture": rel.get("picture_medium", ""),
                            }
                        )

        # 2. Optional Last.fm mood/genre tags
        if lastfm_key:
            lfm_res = await _lastfm_get(
                client, lastfm_key, "artist.getTopTags", artist=artist_name, autocorrect="1"
            )
            raw_tags = (lfm_res.get("toptags") or {}).get("tag") or []
            if isinstance(raw_tags, dict):
                raw_tags = [raw_tags]
            for t in raw_tags[:10]:
                name = (t.get("name") or "").strip().lower()
                if name and name not in ("seen live", "favorites", "favourite"):
                    tags.append(name)

        db.save_artist_enrichment(
            artist_name=artist_name,
            deezer_artist_id=deezer_artist_id,
            tags=tags,
            genres=genres,
            related=related,
        )


async def _enrich_single_track(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    track: dict,
    lastfm_key: str,
    fetch_bpm: bool = True,
) -> dict:
    async with sem:
        artist = track["primary_artist"]
        title = clean_track_title(track["name"])
        query = f"{artist} {title}"
        res = await _deezer_get(client, "/search", {"q": query, "limit": 1})
        items = res.get("data") or []

        deezer_id: str | None = None
        preview_url: str | None = None
        bpm: float | None = None
        deezer_genre: str | None = None
        tags: list[str] = []

        if items:
            best = items[0]
            deezer_id = str(best.get("id") or "")
            preview_url = best.get("preview") or None
            if fetch_bpm and deezer_id:
                detail = await _deezer_get(client, f"/track/{deezer_id}")
                raw_bpm = detail.get("bpm")
                if raw_bpm and float(raw_bpm) > 0:
                    bpm = float(raw_bpm)

        if lastfm_key:
            lfm_res = await _lastfm_get(
                client,
                lastfm_key,
                "track.getTopTags",
                artist=artist,
                track=title,
                autocorrect="1",
            )
            raw_tags = (lfm_res.get("toptags") or {}).get("tag") or []
            if isinstance(raw_tags, dict):
                raw_tags = [raw_tags]
            for t in raw_tags[:8]:
                name = (t.get("name") or "").strip().lower()
                if name and name not in ("seen live", "favorites", "favourite"):
                    tags.append(name)

        db.save_track_enrichment(
            track_id=track["id"],
            bpm=bpm,
            deezer_id=deezer_id,
            preview_url=preview_url,
            deezer_genre=deezer_genre,
            tags=tags,
            source="deezer+lastfm" if lastfm_key else "deezer",
        )
        return {
            "track_id": track["id"],
            "bpm": bpm,
            "preview_url": preview_url,
            "tags": tags,
        }


async def enrich_playlist_tracks(
    tracks: list[dict],
    enrich_track_bpm: bool = False,
    max_track_details: int = 500,
    progress_cb: Callable[[str, int, int], None] | None = None,
) -> dict:
    """Enrich unique artists (fast) and optionally track BPM/previews."""
    cfg = load_config()
    lastfm_key = cfg.lastfm_api_key

    # Deduplicate artists
    unique_artists = list(
        dict.fromkeys(t["primary_artist"].strip() for t in tracks if t.get("primary_artist"))
    )
    uncached_artists = [a for a in unique_artists if not db.get_artist_enrichment(a)]

    if progress_cb:
        progress_cb("artists", 0, len(uncached_artists))

    sem = asyncio.Semaphore(6)
    async with httpx.AsyncClient(timeout=15.0) as client:
        done = 0
        batch_size = 24
        for i in range(0, len(uncached_artists), batch_size):
            batch = uncached_artists[i : i + batch_size]
            await asyncio.gather(
                *[_enrich_single_artist(client, sem, a, lastfm_key) for a in batch]
            )
            done += len(batch)
            if progress_cb:
                progress_cb("artists", done, len(uncached_artists))

        # Track-level BPM/preview enrichment for tracks missing track_enriched_at
        tracks_done = 0
        if enrich_track_bpm:
            seen_ids: set[str] = set()
            uncached_tracks = []
            for t in tracks:
                if t["id"] in seen_ids:
                    continue
                seen_ids.add(t["id"])
                if not t.get("track_enriched_at"):
                    uncached_tracks.append(t)
            target_tracks = uncached_tracks[:max_track_details]
            if progress_cb:
                progress_cb("tracks", 0, len(target_tracks))
            for i in range(0, len(target_tracks), batch_size):
                batch = target_tracks[i : i + batch_size]
                await asyncio.gather(
                    *[
                        _enrich_single_track(client, sem, t, lastfm_key, fetch_bpm=True)
                        for t in batch
                    ]
                )
                tracks_done += len(batch)
                if progress_cb:
                    progress_cb("tracks", tracks_done, len(target_tracks))

    return {
        "unique_artists": len(unique_artists),
        "newly_enriched_artists": len(uncached_artists),
        "newly_enriched_tracks": tracks_done,
    }


async def fetch_lazy_track_preview(track: dict) -> str | None:
    """Quickly fetch a 30s preview URL + BPM for a single track on demand."""
    if track.get("preview_url"):
        return track["preview_url"]
    cfg = load_config()
    sem = asyncio.Semaphore(1)
    async with httpx.AsyncClient(timeout=12.0) as client:
        res = await _enrich_single_track(client, sem, track, cfg.lastfm_api_key, fetch_bpm=True)
        return res.get("preview_url")
