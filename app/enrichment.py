"""Async music enrichment using Deezer Public API + iTunes track search fallback."""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from typing import Callable

import httpx
import csv
import io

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

def _parse_float(val: object, lo: float | None = None, hi: float | None = None) -> float | None:
    try:
        s = str(val or "").strip().strip('"')
        if not s:
            return None
        if "," in s and "." not in s:  # polski Excel: 0,25
            s = s.replace(",", ".")
        num = float(s)
        if num != num or num in (float("inf"), float("-inf")):
            return None
        if lo is not None and num < lo:
            num = lo
        if hi is not None and num > hi:
            num = hi
        return num
    except ValueError:
        return None


def _parse_int(val: object, lo: int | None = None, hi: int | None = None) -> int | None:
    num = _parse_float(val, None if lo is None else float(lo), None if hi is None else float(hi))
    return None if num is None else int(round(num))


def _parse_bool(val: object) -> bool | None:
    s = str(val or "").strip().lower()
    if s in ("true", "1", "yes", "tak"):
        return True
    if s in ("false", "0", "no", "nie"):
        return False
    return None


def _parse_release_year(rel_date: str) -> int | None:
    s = (rel_date or "").strip()
    if len(s) >= 4 and s[:4].isdigit():
        return int(s[:4])
    m = re.search(r"\b(19\d{2}|20\d{2})\b", s)
    if m:
        return int(m.group(1))
    m2 = re.search(r"-(\d{2})$", s)
    if m2:
        yy = int(m2.group(1))
        return (2000 + yy) if yy <= 29 else (1900 + yy)
    return None


# Nagłówki kolumn (po normalizacji: małe litery, bez nawiasów) -> pole. Obsługuje oryginalny Exportify
# (angielski) oraz CSV wyeksportowany ze SpotiFlow (polsko-angielskie nagłówki).
_CSV_HEADER_ALIASES: dict[str, set[str]] = {
    "uri": {"track uri", "uri", "spotify uri"},
    "isrc": {"isrc"},
    "name": {"track name", "tytuł", "title", "name", "nazwa utworu"},
    "primary_artist": {"główny wykonawca", "primary artist"},
    "artists": {"artist names", "artist name s", "wszyscy wykonawcy", "artists", "artist", "wykonawcy", "wykonawca"},
    "album": {"album name", "album", "płyta", "nazwa albumu"},
    "year": {"release date", "rok wydania", "release year", "rok", "data wydania"},
    "duration": {"duration ms", "czas trwania ms", "duration", "czas trwania"},
    "popularity": {"popularity", "popularność"},
    "explicit": {"explicit", "wulgarny", "wulgarne"},
    "tags": {"genres", "gatunki genres", "tags", "gatunki", "genre"},
    "label": {"record label", "label", "wytwórnia"},
    "danceability": {"danceability", "danceability taneczność", "taneczność"},
    "energy": {"energy", "energy energia", "energia"},
    "key": {"key", "key tonacja", "tonacja"},
    "loudness": {"loudness", "loudness głośność db", "głośność"},
    "mode": {"mode", "mode tryb", "tryb"},
    "speechiness": {"speechiness", "speechiness mowność", "mowność"},
    "acousticness": {"acousticness", "acousticness akustyczność", "akustyczność"},
    "instrumentalness": {"instrumentalness", "instrumentalness instrumentalność", "instrumentalność"},
    "liveness": {"liveness", "liveness na żywo", "na żywo"},
    "valence": {"valence", "valence nastrój"},
    "bpm": {"tempo", "tempo bpm", "bpm"},
    "time_signature": {"time signature", "time signature metrum", "metrum"},
}
_TRACK_ID_RE = re.compile(r"spotify:track:([A-Za-z0-9]+)")
_WRAPPED_LINE_RE = re.compile(r'^\s*"spotify:track:[A-Za-z0-9]+[,;]')
_ARTIST_SPLIT_RE = re.compile(r"[;\t|]+")


def _norm_header(col: object) -> str:
    s = str(col or "").strip().strip('"').lstrip("\ufeff").lower()
    s = re.sub(r"[()\[\]]+", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _detect_header_map(cells: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for idx, col in enumerate(cells):
        norm = _norm_header(col)
        for field, aliases in _CSV_HEADER_ALIASES.items():
            if norm in aliases and field not in mapping:
                mapping[field] = idx
                break
    return mapping


def _split_header_line(line: str) -> list[str]:
    """Nagłówek bywa z doklejonymi średnikami (`...,Time Signature;;;`) albo cały w cudzysłowie."""
    line = line.strip().lstrip("\ufeff")
    line = re.sub(r"[;\s]+$", "", line)
    if line.startswith('"') and line.endswith('"') and line.count('",') == 0:
        line = line[1:-1].replace('""', '"')
    commas, semis, tabs = line.count(","), line.count(";"), line.count("\t")
    delim = ";" if semis > commas and semis >= tabs else ("\t" if tabs > commas else ",")
    return next(csv.reader([line], delimiter=delim), [])


def _rebuild_wrapped_line(line: str) -> list[str]:
    """Wiersz Exportify zapisany przez Excela jako jedna komórka (z podwojonymi cudzysłowami),
    której wielu artystów rozsypało się po kolejnych kolumnach (rozdzielonych średnikami).
    Sklejamy komórki z powrotem średnikami i parsujemy poprawnie jako zwykły wiersz z przecinkami."""
    cells = next(csv.reader([line], delimiter=";"), [])
    while cells and not cells[-1].strip():
        cells.pop()
    return next(csv.reader([";".join(cells)], delimiter=","), [])


def _align_row(row: list[str], header_len: int, artists_idx: int | None) -> list[str]:
    """Wyrównuje wiersz do liczby kolumn nagłówka. Nadmiarowe komórki to prawie zawsze artyści, którzy
    „wylali się" na kolejne kolumny — zostają scaleni z powrotem w jedną komórkę artystów."""
    while len(row) > header_len and not row[-1].strip():  # puste kolumny doklejone na końcu
        row = row[:-1]
    if len(row) > header_len and artists_idx is not None:
        extra = len(row) - header_len
        merged = ";".join(c.strip() for c in row[artists_idx : artists_idx + extra + 1] if c.strip())
        row = row[:artists_idx] + [merged] + row[artists_idx + extra + 1 :]
    if len(row) < header_len:
        row = row + [""] * (header_len - len(row))
    return row


def parse_exportify_csv(content: str) -> list[dict]:
    """Parsuje CSV z Exportify albo wyeksportowany ze SpotiFlow.

    Radzi sobie z: BOM-em, separatorami `,` `;` tab, sklejonymi plikami (powtórzone nagłówki),
    polskim przecinkiem dziesiętnym, artystami rozlanymi na kolejne kolumny oraz wierszami zapisanymi
    przez Excela jako jedna komórka. Kolumny rozpoznaje po nazwach, nie po pozycji."""
    text = (content or "").lstrip("\ufeff")
    lines = [ln for ln in text.splitlines() if ln.strip().strip(";")]
    if not lines:
        return []

    # Czy w pliku są wiersze zapisane jako jedna komórka? (URI bez zamykającego cudzysłowu, dalej przecinek)
    wrapped = any(_WRAPPED_LINE_RE.match(ln) for ln in lines)

    header_map: dict[str, int] = {}
    header_len = 0
    parsed: list[list[str]] = []

    if wrapped:
        for ln in lines:
            if _TRACK_ID_RE.search(ln[:60]) and ln.lstrip().startswith(('"spotify:track:', "spotify:track:")):
                parsed.append(_rebuild_wrapped_line(ln) if _WRAPPED_LINE_RE.match(ln) else
                              next(csv.reader([ln], delimiter=","), []))
            else:
                parsed.append(_split_header_line(ln))
    else:
        first = lines[0]
        commas, semis, tabs = first.count(","), first.count(";"), first.count("\t")
        delim = ";" if semis > commas and semis >= tabs else ("\t" if tabs > commas else ",")
        parsed = list(csv.reader(io.StringIO("\n".join(lines)), delimiter=delim))

    rows_by_id: dict[str, dict] = {}
    for cells in parsed:
        if not cells or not any(c.strip() for c in cells):
            continue
        first_cell = cells[0].strip().strip('"').lstrip("\ufeff")
        if not first_cell.startswith("spotify:track:"):
            detected = _detect_header_map(cells)
            if "uri" in detected or "name" in detected:  # (powtórzony) nagłówek
                header_map, header_len = detected, len(cells)
            continue
        if not header_map:
            continue  # dane przed jakimkolwiek nagłówkiem — nie wiemy, co jest czym

        cells = _align_row(cells, header_len, header_map.get("artists"))

        def val(field: str) -> str:
            idx = header_map.get(field)
            return cells[idx].strip() if idx is not None and idx < len(cells) else ""

        m = _TRACK_ID_RE.search(val("uri") or first_cell)
        if not m:
            continue
        track_id = m.group(1)

        artists = [a.strip() for a in _ARTIST_SPLIT_RE.split(val("artists") or val("primary_artist")) if a.strip()]
        artists = list(dict.fromkeys(artists)) or ["Unknown Artist"]
        primary = val("primary_artist") or artists[0]
        if primary not in artists:
            artists.insert(0, primary)

        tags = list(dict.fromkeys(g.strip().lower() for g in re.split(r"[,;]+", val("tags")) if g.strip()))
        bpm = _parse_float(val("bpm"))
        if bpm is not None and bpm <= 0:
            bpm = None

        row = {
            "id": track_id,
            "uri": f"spotify:track:{track_id}",
            "name": val("name") or "Unknown Track",
            "artists": artists,
            "primary_artist": primary,
            "album_name": val("album"),
            "release_year": _parse_release_year(val("year")),
            "duration_ms": _parse_int(val("duration"), 0),
            "isrc": val("isrc") or None,
            "tags": tags,
            "bpm": bpm,
            "valence": _parse_float(val("valence"), 0.0, 1.0),
            "energy": _parse_float(val("energy"), 0.0, 1.0),
            "danceability": _parse_float(val("danceability"), 0.0, 1.0),
            "acousticness": _parse_float(val("acousticness"), 0.0, 1.0),
            "instrumentalness": _parse_float(val("instrumentalness"), 0.0, 1.0),
            "speechiness": _parse_float(val("speechiness"), 0.0, 1.0),
            "liveness": _parse_float(val("liveness"), 0.0, 1.0),
            "loudness": _parse_float(val("loudness"), -60.0, 5.0),
            "key": _parse_int(val("key"), 0, 11),
            "mode": _parse_int(val("mode"), 0, 1),
            "time_signature": _parse_int(val("time_signature"), 1, 7),
            "popularity": _parse_int(val("popularity"), 0, 100),
            "explicit": _parse_bool(val("explicit")),
            "label": val("label"),
        }
        prev = rows_by_id.get(track_id)
        if prev is None:
            rows_by_id[track_id] = row
        else:  # ten sam utwór w kilku plikach: uzupełniamy braki
            for k, v in row.items():
                if prev.get(k) in (None, "", []) and v not in (None, "", []):
                    prev[k] = v
            prev["tags"] = list(dict.fromkeys((prev.get("tags") or []) + (row.get("tags") or [])))

    return list(rows_by_id.values())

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


_ALBUM_GENRE_CACHE: dict[str, str | None] = {}


async def _deezer_album_genre(client: httpx.AsyncClient, album_id: str) -> str | None:
    """Gatunek albumu z Deezera (pierwszy konkretny, bez „World"/„Music"); wyniki cache'owane w pamięci."""
    if album_id in _ALBUM_GENRE_CACHE:
        return _ALBUM_GENRE_CACHE[album_id]
    res = await _deezer_get(client, f"/album/{album_id}")
    if not res:  # błąd/limit zapytań — nie zapamiętujemy pustego wyniku
        return None
    genre: str | None = None
    for g in (res.get("genres") or {}).get("data") or []:
        name = (g.get("name") or "").strip()
        if name and name.lower() not in _AMBIGUOUS_GENRES:
            genre = name
            break
    _ALBUM_GENRE_CACHE[album_id] = genre
    return genre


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
            album_id = (best.get("album") or {}).get("id")
            if album_id:
                deezer_genre = await _deezer_album_genre(client, str(album_id))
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

    artists_needing_genres = {
        (t.get("primary_artist") or "").strip()
        for t in tracks
        if (t.get("primary_artist") or "").strip()
        and (force_refresh or (not t.get("track_tags") and not t.get("artist_genres")))
    }
    uncached_artists = [
        a for a in unique_artists
        if (force_refresh or a in artists_needing_genres)
        and _needs_artist_enrichment(a, force_refresh=force_refresh)
    ]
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