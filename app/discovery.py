"""Music discovery engine using Deezer Related Artists + Top Tracks + optional Last.fm."""

from __future__ import annotations

import asyncio
import random
from collections import Counter

import httpx

from app import clustering, db, mood, spotify
from app.config import load_config
from app.enrichment import _deezer_get, _lastfm_get, clean_track_title
from app.mood import MoodProfile, estimate_mood

MIN_MOOD_SEEDS = 5  # tyle utworów ze znanym nastrojem potrzeba, żeby wyznaczyć „nastrój wzorca"
MOOD_DROP_VALENCE_GAP = 0.4  # kandydat o tyle smutniejszy/radośniejszy od wzorca odpada
MOOD_UNKNOWN_DISTANCE = 0.3  # kandydat bez oceny ląduje za dobrymi dopasowaniami, ale przed złymi


def target_mood(tracks: list[dict] | None) -> MoodProfile | None:
    """Średni nastrój playlisty-wzorca; None, gdy za mało utworów ma jakąkolwiek ocenę."""
    vals: list[float] = []
    ens: list[float] = []
    for t in tracks or []:
        m = estimate_mood(t)
        if m.valence is not None:
            vals.append(m.valence)
        if m.energy is not None:
            ens.append(m.energy)
    v = sum(vals) / len(vals) if len(vals) >= MIN_MOOD_SEEDS else None
    e = sum(ens) / len(ens) if len(ens) >= MIN_MOOD_SEEDS else None
    if v is None and e is None:
        return None
    return MoodProfile(v, e, "target")


def _mood_distance(target: MoodProfile, valence: float | None, energy: float | None) -> float | None:
    dist, used = 0.0, False
    if target.valence is not None and valence is not None:
        dist += abs(target.valence - valence)
        used = True
    if target.energy is not None and energy is not None:
        dist += 0.6 * abs(target.energy - energy)
        used = True
    return dist if used else None


def rank_by_mood(candidates: list[dict], target: MoodProfile, rng=random) -> list[dict]:
    """Odrzuca kandydatów o wyraźnie innym nastroju i układa resztę od najbliższych wzorcowi.

    Odrobina losowości zostaje, żeby kolejne „Dołóż kolejne 24" nie dawało zawsze tego samego."""
    scored: list[tuple[float, dict]] = []
    for c in candidates:
        m = c.get("mood") or {}
        v, e = m.get("valence"), m.get("energy")
        if target.valence is not None and v is not None and abs(target.valence - v) > MOOD_DROP_VALENCE_GAP:
            continue
        dist = _mood_distance(target, v, e)
        scored.append(((MOOD_UNKNOWN_DISTANCE if dist is None else dist) + rng.random() * 0.15, c))
    if not scored:  # nie zostawiamy użytkownika z pustą listą przez zbyt ostre sito
        return candidates
    scored.sort(key=lambda x: x[0])
    return [c for _, c in scored]


def _mood_reference_tracks(
    mood_seed_tracks: list[dict] | None,
    seed_tracks: list[dict] | None,
    seed_artists: list[str] | None,
) -> list[dict]:
    if mood_seed_tracks:
        return mood_seed_tracks
    if not seed_tracks:
        return []
    if seed_artists:
        wanted = {a.strip().lower() for a in seed_artists}
        picked = [t for t in seed_tracks if (t.get("primary_artist") or "").strip().lower() in wanted]
        if len(picked) >= MIN_MOOD_SEEDS:
            return picked
    return seed_tracks


async def _attach_candidate_moods(candidates: list[dict], cfg) -> None:
    """Dokleja kandydatom ocenę nastroju: heurystyki, a gdy jest klucz API — także model językowy."""
    for c in candidates:
        meta = db.get_artist_enrichment(c["artist"]) or {}
        m = estimate_mood(
            {
                "name": c["name"],
                "album_name": c.get("album", ""),
                "primary_artist": c["artist"],
                "artist_genres": meta.get("genres", []),
                "artist_tags": meta.get("tags", []),
            }
        )
        if m.valence is not None or m.energy is not None:
            c["mood"] = {"valence": m.valence, "energy": m.energy, "source": m.source}

    if not cfg.llm_api_key:
        return
    items = [
        mood.make_prompt_item(
            i, c["name"], c["artist"], c.get("album", ""), None,
            (db.get_artist_enrichment(c["artist"]) or {}).get("genres", []),
        )
        for i, c in enumerate(candidates)
    ]
    chunks = [items[i : i + mood.LLM_BATCH_SIZE] for i in range(0, len(items), mood.LLM_BATCH_SIZE)]
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            results = await asyncio.gather(
                *[
                    mood.rate_items(client, cfg.llm_api_key, chunk, model=cfg.llm_model, base_url=cfg.llm_base_url)
                    for chunk in chunks
                ],
                return_exceptions=True,
            )
    except Exception:
        return
    for parsed in results:
        if not isinstance(parsed, dict):  # np. MoodLLMError — zostają same heurystyki
            continue
        for i, res in parsed.items():
            if res["valence"] is not None or res["energy"] is not None:
                candidates[i]["mood"] = {"valence": res["valence"], "energy": res["energy"], "source": "llm"}


async def rank_candidates_by_mood(candidates: list[dict], target: MoodProfile, cfg, limit: int) -> list[dict]:
    head_size = min(len(candidates), max(limit * 3, 40))
    head, tail = candidates[:head_size], candidates[head_size:]
    await _attach_candidate_moods(head, cfg)
    return rank_by_mood(head, target) + tail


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
    exclude_items: list[dict] | None = None,
    mood_seed_tracks: list[dict] | None = None,
) -> list[dict]:
    """Find fresh tracks matching seed vibe, excluding known library, filtered genres & already shown items."""
    cfg = load_config()
    known_keys = db.get_all_known_track_keys()
    exclusion_patterns = clustering.build_exclusion_patterns(
        exclude_presets=exclude_presets,
        exclude_keywords=exclude_keywords,
    )

    session_excluded_ids: set[str] = set()
    session_excluded_keys: set[tuple[str, str]] = set()
    for ex in exclude_items or []:
        if ex.get("id"):
            session_excluded_ids.add(str(ex["id"]))
        ex_artist = (ex.get("artist") or "").strip().lower()
        ex_name = (ex.get("name") or "").strip().lower()
        if ex_artist and ex_name:
            session_excluded_keys.add((ex_name, ex_artist))
            session_excluded_keys.add((clean_track_title(ex_name).lower(), ex_artist))

    if seed_tracks is not None and exclusion_patterns:
        seed_tracks, _ = clustering.filter_excluded_tracks(
            seed_tracks,
            exclude_presets=exclude_presets,
            exclude_keywords=exclude_keywords,
        )

    chosen_artists: list[str] = []
    if seed_artists:
        chosen_artists = list(dict.fromkeys(a.strip() for a in seed_artists if a.strip()))
        random.shuffle(chosen_artists)
    elif seed_tracks is not None:
        if not seed_tracks:
            return []
        counts = Counter(t["primary_artist"] for t in seed_tracks if t.get("primary_artist"))
        top_pool = [a for a, _ in counts.most_common(35)]
        random.shuffle(top_pool)
        chosen_artists = top_pool[:12]
    else:
        try:
            top_artists, _ = await spotify.get_top_artists_and_tracks()
            pool = []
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
                pool.append(name)
            random.shuffle(pool)
            chosen_artists = pool[:12]
        except spotify.SpotifyAPIError:
            chosen_artists = []

    if not chosen_artists:
        return []

    candidates: list[dict] = []
    seen_candidate_keys: set[tuple[str, str]] = set(session_excluded_keys)
    per_artist_cap: Counter[str] = Counter()

    async with httpx.AsyncClient(timeout=15.0) as client:
        related_pool: list[tuple[str, str, str]] = []
        artist_limit = 10 if session_excluded_keys else 8
        rel_per_artist = 6 if session_excluded_keys else 4

        for seed_artist in chosen_artists[:artist_limit]:
            enriched = db.get_artist_enrichment(seed_artist)
            rel_list = list((enriched or {}).get("related") or [])
            if not rel_list:
                search_res = await _deezer_get(client, "/search/artist", {"q": seed_artist, "limit": 1})
                items = search_res.get("data") or []
                if items and items[0].get("id"):
                    dz_id = str(items[0]["id"])
                    rel_res = await _deezer_get(client, f"/artist/{dz_id}/related", {"limit": 10})
                    rel_list = [
                        {"id": str(r["id"]), "name": r["name"]}
                        for r in (rel_res.get("data") or [])
                        if r.get("id") and r.get("name")
                    ]
            random.shuffle(rel_list)
            for rel in rel_list[:rel_per_artist]:
                related_pool.append((str(rel["id"]), rel["name"], seed_artist))

        unique_related: dict[str, tuple[str, str]] = {}
        for dz_id, rel_name, seed_name in related_pool:
            if dz_id not in unique_related:
                unique_related[dz_id] = (rel_name, seed_name)

        rel_items = list(unique_related.items())
        random.shuffle(rel_items)

        sem = asyncio.Semaphore(6)
        max_rel_fetch = 26 if session_excluded_keys else 18

        async def _fetch_rel_top(dz_id: str, rel_name: str, seed_name: str) -> list[dict]:
            async with sem:
                top_res = await _deezer_get(client, f"/artist/{dz_id}/top", {"limit": 8})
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
            *[_fetch_rel_top(dz_id, r_name, s_name) for dz_id, (r_name, s_name) in rel_items[:max_rel_fetch]]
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

    # Dobór pod nastrój wzorca: smutna playlista nie dostaje wesołych propozycji (i odwrotnie)
    target = target_mood(_mood_reference_tracks(mood_seed_tracks, seed_tracks, seed_artists))
    if target is not None and candidates:
        candidates = await rank_candidates_by_mood(candidates, target, cfg, limit)

    if resolve_spotify and candidates:
        sp_sem = asyncio.Semaphore(1)
        seen_ids: set[str] = set(session_excluded_ids)
        out: list[dict] = []

        async def _resolve_one(item: dict) -> dict | None:
            async with sp_sem:
                try:
                    sp = await spotify.search_spotify_track(item["artist"], item["name"])
                except spotify.SpotifyAPIError as exc:
                    if exc.status_code == 429:
                        raise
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
                    "mood": item.get("mood"),
                }

        offset = 0
        max_to_try = min(len(candidates), limit * 2)
        while len(out) < limit and offset < max_to_try:
            needed = limit - len(out)
            batch_size = needed if offset == 0 else min(needed + 4, max_to_try - offset)
            batch = candidates[offset : offset + batch_size]
            offset += len(batch)

            resolved_raw = await asyncio.gather(*[_resolve_one(c) for c in batch])
            for r in resolved_raw:
                if r is not None and r["id"] not in seen_ids:
                    seen_ids.add(r["id"])
                    out.append(r)
                    if len(out) >= limit:
                        break

        return out[:limit]

    return candidates[:limit]