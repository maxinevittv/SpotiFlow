"""Music discovery engine using Deezer Related Artists + Top Tracks + optional Last.fm."""

from __future__ import annotations

import asyncio
import random
from collections import Counter

import httpx

from app import clustering, db, spotify
from app.config import load_config
from app.enrichment import _deezer_get, _lastfm_get, clean_track_title


def _is_known_track(artist: str, title: str, known_keys: set[tuple[str, str]]) -> bool:
    a = artist.strip().lower()
    t = title.strip().lower()
    ct = clean_track_title(title).lower()
    return (t, a) in known_keys or (ct, a) in known_keys


def _is_candidate_excluded(
    artist: str,
    title: str,
    album: str,
    exclusion_patterns: list,
) -> bool:
    if not exclusion_patterns:
        return False
    artist_meta = db.get_artist_enrichment(artist) or {}
    candidate_track = {
        "name": title,
        "primary_artist": artist,
        "album_name": album,
        "artist_genres": artist_meta.get("genres", []),
        "artist_tags": artist_meta.get("tags", []),
        "track_tags": [],
    }
    return clustering.is_track_excluded(candidate_track, exclusion_patterns)


async def discover_recommendations(
    seed_tracks: list[dict] | None = None,
    seed_artists: list[str] | None = None,
    limit: int = 24,
    resolve_spotify: bool = True,
    exclude_presets: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
) -> list[dict]:
    """Find fresh tracks matching the vibe of seed tracks/artists, excluding known & filtered genres."""
    cfg = load_config()
    known_keys = db.get_all_known_track_keys()
    exclusion_patterns = clustering.build_exclusion_patterns(
        exclude_presets=exclude_presets,
        exclude_keywords=exclude_keywords,
    )

    # Odfiltruj wykluczone gatunki z utworów źródłowych, zanim wybierzemy artystów
    if seed_tracks is not None and exclusion_patterns:
        seed_tracks, _ = clustering.filter_excluded_tracks(
            seed_tracks,
            exclude_presets=exclude_presets,
            exclude_keywords=exclude_keywords,
        )

    # Wybierz artystów bazowych
    chosen_artists: list[str] = []
    if seed_artists:
        chosen_artists = list(dict.fromkeys(a.strip() for a in seed_artists if a.strip()))
    elif seed_tracks is not None:
        if not seed_tracks:
            return []
        counts = Counter(t["primary_artist"] for t in seed_tracks if t.get("primary_artist"))
        top_pool = [a for a, _ in counts.most_common(25)]
        random.shuffle(top_pool)
        chosen_artists = top_pool[:10]
    else:
        try:
            top_artists, _ = await spotify.get_top_artists_and_tracks()
            for a in top_artists:
                name = a.get("name")
                if not name:
                    continue
                if exclusion_patterns and clustering.is_track_excluded(
                    {
                        "name": "",
                        "primary_artist": name,
                        "album_name": "",
                        "artist_genres": a.get("genres") or [],
                        "artist_tags": [],
                        "track_tags": [],
                    },
                    exclusion_patterns,
                ):
                    continue
                chosen_artists.append(name)
                if len(chosen_artists) >= 10:
                    break
        except spotify.SpotifyAPIError:
            chosen_artists = []

    if not chosen_artists:
        return []

    candidates: list[dict] = []
    seen_candidate_keys: set[tuple[str, str]] = set()
    per_artist_cap: Counter[str] = Counter()

    async with httpx.AsyncClient(timeout=15.0) as client:
        # 1. Deezer Related Artists -> Top Tracks
        related_pool: list[tuple[str, str, str]] = []  # (deezer_id, related_name, seed_artist)
        for seed_artist in chosen_artists[:8]:
            enriched = db.get_artist_enrichment(seed_artist)
            rel_list = (enriched or {}).get("related") or []
            if not rel_list:
                search_res = await _deezer_get(client, "/search/artist", {"q": seed_artist, "limit": 1})
                items = search_res.get("data") or []
                if items and items[0].get("id"):
                    dz_id = str(items[0]["id"])
                    rel_res = await _deezer_get(client, f"/artist/{dz_id}/related", {"limit": 8})
                    rel_list = [
                        {"id": str(r["id"]), "name": r["name"]}
                        for r in (rel_res.get("data") or [])
                        if r.get("id") and r.get("name")
                    ]
            for rel in rel_list[:4]:
                related_pool.append((str(rel["id"]), rel["name"], seed_artist))

        unique_related: dict[str, tuple[str, str]] = {}
        for dz_id, rel_name, seed_name in related_pool:
            if dz_id not in unique_related:
                unique_related[dz_id] = (rel_name, seed_name)

        rel_items = list(unique_related.items())
        random.shuffle(rel_items)

        sem = asyncio.Semaphore(6)

        async def _fetch_rel_top(dz_id: str, rel_name: str, seed_name: str) -> list[dict]:
            async with sem:
                top_res = await _deezer_get(client, f"/artist/{dz_id}/top", {"limit": 5})
                out = []
                for tr in top_res.get("data") or []:
                    t_name = tr.get("title") or ""
                    a_name = (tr.get("artist") or {}).get("name") or rel_name
                    if not t_name:
                        continue
                    out.append(
                        {
                            "name": t_name,
                            "artist": a_name,
                            "album": (tr.get("album") or {}).get("title", ""),
                            "image_url": (tr.get("album") or {}).get("cover_medium", ""),
                            "preview_url": tr.get("preview") or None,
                            "seed_reason": f"Podobne do: {seed_name}",
                            "source": "deezer",
                        }
                    )
                return out

        batches = await asyncio.gather(
            *[_fetch_rel_top(dz_id, r_name, s_name) for dz_id, (r_name, s_name) in rel_items[:18]]
        )
        for batch in batches:
            for item in batch:
                key = (clean_track_title(item["name"]).lower(), item["artist"].lower())
                if key in seen_candidate_keys:
                    continue
                if _is_known_track(item["artist"], item["name"], known_keys):
                    continue
                if _is_candidate_excluded(
                    item["artist"], item["name"], item.get("album", ""), exclusion_patterns
                ):
                    continue
                if per_artist_cap[item["artist"].lower()] >= 2:
                    continue
                seen_candidate_keys.add(key)
                per_artist_cap[item["artist"].lower()] += 1
                candidates.append(item)

        # 2. Opcjonalnie Last.fm (tylko jeśli ktoś ma stary klucz)
        if cfg.lastfm_api_key and seed_tracks:
            sample_seeds = random.sample(seed_tracks, min(4, len(seed_tracks)))
            for st in sample_seeds:
                lfm = await _lastfm_get(
                    client,
                    cfg.lastfm_api_key,
                    "track.getSimilar",
                    artist=st["primary_artist"],
                    track=clean_track_title(st["name"]),
                    limit="8",
                    autocorrect="1",
                )
                sim_list = (lfm.get("similartracks") or {}).get("track") or []
                for tr in sim_list:
                    t_name = tr.get("name") or ""
                    a_name = (tr.get("artist") or {}).get("name") or ""
                    if not t_name or not a_name:
                        continue
                    key = (clean_track_title(t_name).lower(), a_name.lower())
                    if key in seen_candidate_keys or _is_known_track(a_name, t_name, known_keys):
                        continue
                    if _is_candidate_excluded(a_name, t_name, "", exclusion_patterns):
                        continue
                    if per_artist_cap[a_name.lower()] >= 2:
                        continue
                    seen_candidate_keys.add(key)
                    per_artist_cap[a_name.lower()] += 1
                    candidates.append(
                        {
                            "name": t_name,
                            "artist": a_name,
                            "album": "",
                            "image_url": "",
                            "preview_url": None,
                            "seed_reason": f"W klimacie: {st['name']} — {st['primary_artist']}",
                            "source": "lastfm",
                        }
                    )

    random.shuffle(candidates)
    selected = candidates[:limit]

    if resolve_spotify and selected:
        sp_sem = asyncio.Semaphore(4)

        async def _resolve_one(item: dict) -> dict | None:
            async with sp_sem:
                try:
                    sp = await spotify.search_spotify_track(item["artist"], item["name"])
                except spotify.SpotifyAPIError:
                    sp = None
                if not sp:
                    return None
                return {
                    "id": sp["id"],
                    "uri": sp["uri"],
                    "name": sp["name"],
                    "artists": sp["artists"],
                    "primary_artist": sp["artists"][0] if sp["artists"] else item["artist"],
                    "album": item["album"],
                    "image_url": sp.get("image_url") or item["image_url"],
                    "preview_url": item["preview_url"],
                    "spotify_url": sp.get("spotify_url", ""),
                    "seed_reason": item["seed_reason"],
                    "source": item["source"],
                }

        resolved_raw = await asyncio.gather(*[_resolve_one(c) for c in selected])
        return [r for r in resolved_raw if r is not None]

    return selected