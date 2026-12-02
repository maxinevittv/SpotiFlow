"""Async music enrichment using Deezer Public API + iTunes track search fallback."""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from typing import Callable

import httpx

from app import db
from app.config import load_config

DEEZER_BASE = "https://api.deezer.com"
ITUNES_BASE = "https://itunes.apple.com/search"
LASTFM_BASE = "https://ws.audioscrobbler.com/2.0/"

_CLEAN_TITLE_RE = re.compile(
    r"\s*[\(\[](?:feat\.?|ft\.?|with|remaster(?:ed)?|radio edit|deluxe|bonus|live|acoustic|mono|stereo|version).*?[\)\]]",
    re.IGNORECASE,
)

_AMBIGUOUS_GENRES = {"world", "world music", "international", "latin music", "african music", "music"}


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
                if data["error"].get("code") == 4:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                return {}
            return data if isinstance(data, dict) else {}
        except httpx.HTTPError:
            await asyncio.sleep(0.5 * (attempt + 1))
    return {}


async def _itunes_track_genre(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    artist_name: str,
    sample_title: str = "",
) -> list[str]:
    """Szuka po artyście + tytule piosenki w iTunes (eliminuje pomyłki typu Yuri/Ado)."""
    term = f"{artist_name} {sample_title}".strip() if sample_title else artist_name
    async with sem:
        for attempt in range(3):
            try:
                resp = await client.get(
                    ITUNES_BASE,
                    params={"term": term, "media": "music", "entity": "song", "limit": 5},
                )
                if resp.status_code in (403, 429):
                    await asyncio.sleep(1.2 * (attempt + 1))
                    continue
                if resp.status_code != 200:
                    return []
                data = resp.json()
                results = data.get("results") or []
                target_artist = artist_name.strip().lower()
                target_title = sample_title.strip().lower()

                genre_counts: Counter[str] = Counter()
                for item in results:
                    it_artist = (item.get("artistName") or "").strip().lower()
                    it_title = (item.get("trackName") or "").strip().lower()
                    genre = (item.get("primaryGenreName") or "").strip()
                    if not genre:
                        continue
                    artist_match = target_artist in it_artist or it_artist in target_artist
                    title_match = bool(target_title) and (target_title in it_title or it_title in target_title)
                    if artist_match and (title_match or not target_title):
                        genre_counts[genre] += 2
                    elif artist_match:
                        genre_counts[genre] += 1

                if genre_counts:
                    return [g for g, _ in genre_counts.most_common(2)]

                for item in results:
                    genre = (item.get("primaryGenreName") or "").strip()
                    if genre:
                        return [genre]
                return []
            except (httpx.HTTPError, ValueError):
                await asyncio.sleep(0.5 * (attempt + 1))
    return []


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
    itunes_sem: asyncio.Semaphore,
    artist_name: str,
    sample_title: str,
    lastfm_key: str,
) -> None:
    async with sem:
        deezer_artist_id: str | None = None
        genres: list[str] = []
        related: list[dict] = []
        tags: list[str] = []

        search_res = await _deezer_get(client, "/search/artist", {"q": artist_name, "limit": 3})
        artists_data = search_res.get("data") or []
        best = None
        target_low = artist_name.strip().lower()
        for cand in artists_data:
            if (cand.get("name") or "").strip().lower() == target_low:
                best = cand
                break
        if best is None and artists_data:
            best = artists_data[0]

        if best:
            deezer_artist_id = str(best.get("id") or "")
            if deezer_artist_id:
                top_task = _deezer_get(client, f"/artist/{deezer_artist_id}/top", {"limit": 5})
                rel_task = _deezer_get(client, f"/artist/{deezer_artist_id}/related", {"limit": 10})
                top_res, rel_res = await asyncio.gather(top_task, rel_task)

                top_tracks = top_res.get("data") or []
                checked_albums: set[str] = set()
                genre_votes: Counter[str] = Counter()
                for tr in top_tracks:
                    album_id = (tr.get("album") or {}).get("id")
                    if not album_id or str(album_id) in checked_albums:
                        continue
                    checked_albums.add(str(album_id))
                    album_res = await _deezer_get(client, f"/album/{album_id}")
                    genres_data = (album_res.get("genres") or {}).get("data") or []
                    for g in genres_data:
                        g_name = (g.get("name") or "").strip()
                        if g_name:
                            genre_votes[g_name] += 1
                    if len(checked_albums) >= 4:
                        break

                genres = [g for g, _ in genre_votes.most_common(3)]

                for rel in rel_res.get("data") or []:
                    if rel.get("id") and rel.get("name"):
                        related.append(
                            {
                                "id": str(rel["id"]),
                                "name": rel["name"],
                                "picture": rel.get("picture_medium", ""),
                            }
                        )

        # Fallback do iTunes (po artyście + tytule!) jeśli Deezer nic nie ma albo zwrócił ogólne World/Latin
        has_ambiguous = bool(genres) and all(g.lower() in _AMBIGUOUS_GENRES for g in genres)
        if not genres or has_ambiguous:
            itunes_genres = await _itunes_track_genre(client, itunes_sem, artist_name, sample_title)
            if itunes_genres:
                if has_ambiguous:
                    genres = list(dict.fromkeys(itunes_genres + genres))
                else:
                    genres = itunes_genres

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
            source="v3",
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


def _needs_artist_enrichment(artist_name: str, force_refresh: bool = False) -> bool:
    if force_refresh:
        return True
    cached = db.get_artist_enrichment(artist_name)
    if not cached:
        return True
    if cached.get("source") != "v3":
        # Odśwież stare wpisy bez gatunków albo z niejednoznacznym "World"/"Latin"
        genres_low = [g.lower() for g in (cached.get("genres") or [])]
        if not genres_low or any(g in _AMBIGUOUS_GENRES for g in genres_low):
            return True
    return False


async def enrich_playlist_tracks(
    tracks: list[dict],
    enrich_track_bpm: bool = False,
    max_track_details: int = 1500,
    force_refresh: bool = False,
    progress_cb: Callable[[str, int, int], None] | None = None,
) -> dict:
    """Enrich unique artists (fast) and optionally track BPM/previews."""
    cfg = load_config()
    lastfm_key = cfg.lastfm_api_key

    sample_title_by_artist: dict[str, str] = {}
    unique_artists: list[str] = []
    seen_artists: set[str] = set()
    for t in tracks:
        a = (t.get("primary_artist") or "").strip()
        if not a:
            continue
        if a not in sample_title_by_artist and t.get("name"):
            sample_title_by_artist[a] = clean_track_title(t["name"])
        if a not in seen_artists:
            seen_artists.add(a)
            unique_artists.append(a)

    uncached_artists = [a for a in unique_artists if _needs_artist_enrichment(a, force_refresh=force_refresh)]

    if progress_cb:
        progress_cb("artists", 0, len(uncached_artists))

    sem = asyncio.Semaphore(6)
    itunes_sem = asyncio.Semaphore(3)
    async with httpx.AsyncClient(timeout=15.0) as client:
        done = 0
        batch_size = 24
        for i in range(0, len(uncached_artists), batch_size):
            batch = uncached_artists[i : i + batch_size]
            await asyncio.gather(
                *[
                    _enrich_single_artist(
                        client, sem, itunes_sem, a, sample_title_by_artist.get(a, ""), lastfm_key
                    )
                    for a in batch
                ]
            )
            done += len(batch)
            if progress_cb:
                progress_cb("artists", done, len(uncached_artists))

        tracks_done = 0
        if enrich_track_bpm:
            seen_ids: set[str] = set()
            uncached_tracks = []
            for t in tracks:
                if t["id"] in seen_ids:
                    continue
                seen_ids.add(t["id"])
                if force_refresh or not t.get("track_enriched_at"):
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