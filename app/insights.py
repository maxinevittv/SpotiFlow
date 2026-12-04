"""Statystyki biblioteki („Audio DNA") i raport utworów powtarzających się w playlistach.

Wejście to surowe wiersze z db.get_tracks_for_playlists (jeden wiersz = jedno wystąpienie utworu
w jednej playliście). Moduł nie dotyka sieci ani bazy, więc łatwo go testować.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from app.clustering import _extract_track_tokens
from app import regions
from app.mood import AUDIO_SOURCE, BLEND_SOURCE, LLM_SOURCE, estimate_mood

MEASURED_SOURCES = {AUDIO_SOURCE, BLEND_SOURCE, LLM_SOURCE}

LIKED_PLAYLIST_ID = "__liked_songs__"

VALENCE_SAD_MAX = 0.40
VALENCE_HAPPY_MIN = 0.65
ENERGY_CALM_MAX = 0.45
ENERGY_HIGH_MIN = 0.70

# (klucz, etykieta, pierwszy rok włącznie, ostatni rok włącznie)
_DECADES: tuple[tuple[str, str, int, int], ...] = (
    ("pre1980", "Przed 1980", 0, 1979),
    ("1980s", "Lata 80.", 1980, 1989),
    ("1990s", "Lata 90.", 1990, 1999),
    ("2000s", "Lata 2000.", 2000, 2009),
    ("2010s", "Lata 2010.", 2010, 2019),
    ("2020s", "Lata 2020.", 2020, 2099),
)


def _playlist_label(row: dict) -> str:
    return row.get("source_playlist_name") or row.get("playlist_id") or "?"


def _pct(part: int, whole: int) -> float:
    return round(100.0 * part / whole, 1) if whole else 0.0


def group_tracks_by_id(rows: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r.get("id"):
            grouped[r["id"]].append(r)
    return grouped


def find_repeated_tracks(rows: list[dict]) -> list[dict]:
    """Utwory występujące więcej niż raz: w kilku playlistach („pomosty") i/lub kilka razy w jednej.

    „Polubione utwory" nie liczą się jako osobna playlista do pomostów — prawie każdy utwór z
    playlisty jest też polubiony i lista byłaby szumem. Liczba wystąpień
    (`occurrences`) też pomija Polubione."""
    result = []
    for tid, items in group_tracks_by_id(rows).items():
        real = [i for i in items if i.get("playlist_id") != LIKED_PLAYLIST_ID]
        if len(real) < 2:
            continue
        first = real[0]
        result.append({
            "id": tid,
            "uri": first.get("uri") or f"spotify:track:{tid}",
            "name": first.get("name") or "",
            "primary_artist": first.get("primary_artist") or "",
            "occurrences": len(real),
            "playlist_count": len({i.get("playlist_id") for i in real}),
            "playlists": sorted({_playlist_label(i) for i in real}),
        })
    result.sort(key=lambda d: (-d["playlist_count"], -d["occurrences"], d["primary_artist"].lower(), d["name"].lower()))
    return result


def _duration_parts(total_ms: int) -> dict:
    total_minutes = total_ms // 60000
    days, rest = divmod(total_minutes, 60 * 24)
    hours, minutes = divmod(rest, 60)
    return {"days": days, "hours": hours, "minutes": minutes, "total_hours": round(total_ms / 3_600_000, 1)}


COUNTRY_TOP_N = 8


def _artist_key(track: dict) -> str:
    return (track.get("primary_artist") or "").strip().lower()


def _track_country(track: dict, artist_regions: dict[str, str]) -> tuple[str | None, str | None]:
    """(kod kraju, źródło: "ai" | "tags" | None). AI ma pierwszeństwo, tagi to zapas."""
    code = artist_regions.get(_artist_key(track))
    if code and code != regions.UNKNOWN:
        return code, "ai"
    code = regions.country_from_tags(_extract_track_tokens(track))
    return (code, "tags") if code else (None, None)


def compute_library_insights(rows: list[dict], artist_regions: dict[str, str] | None = None) -> dict:
    artist_regions = artist_regions or {}
    grouped = group_tracks_by_id(rows)
    uniques = [items[0] for items in grouped.values()]
    n = len(uniques)

    # A. czas
    known_ms = sum(int(t.get("duration_ms") or 0) for t in uniques)
    with_duration = sum(1 for t in uniques if t.get("duration_ms"))

    # B. nastrój i energia (dane audio z Exportify lub ocena AI; heurystyki nie liczą się do pokrycia)
    valence_counts = {"sad": 0, "neutral": 0, "happy": 0}
    energy_counts = {"calm": 0, "mid": 0, "high": 0}
    mood_measured = 0
    energy_measured = 0
    for t in uniques:
        m = estimate_mood(t)
        if m.source not in MEASURED_SOURCES:
            continue
        if m.valence is not None:
            mood_measured += 1
            if m.valence < VALENCE_SAD_MAX:
                valence_counts["sad"] += 1
            elif m.valence > VALENCE_HAPPY_MIN:
                valence_counts["happy"] += 1
            else:
                valence_counts["neutral"] += 1
        if m.energy is not None:
            energy_measured += 1
            if m.energy < ENERGY_CALM_MAX:
                energy_counts["calm"] += 1
            elif m.energy > ENERGY_HIGH_MIN:
                energy_counts["high"] += 1
            else:
                energy_counts["mid"] += 1

    # C. dekady
    decade_counts = {key: 0 for key, *_ in _DECADES}
    with_year = 0
    for t in uniques:
        y = t.get("release_year")
        if not y:
            continue
        with_year += 1
        for key, _label, lo, hi in _DECADES:
            if lo <= y <= hi:
                decade_counts[key] += 1
                break

    # D. „osobisty hymn": utwory w największej liczbie playlist (bez Polubionych)
    most_wanted = [d for d in find_repeated_tracks(rows) if d["playlist_count"] >= 2][:5]

    # E. top artyści (unikalne utwory głównego wykonawcy)
    artist_counter = Counter((t.get("primary_artist") or "").strip() for t in uniques)
    artist_counter.pop("", None)
    top_artists = [{"artist": a, "tracks": c} for a, c in artist_counter.most_common(5)]

    # F. kraje wykonawców (AI po nazwie artysty, zapas: tagi gatunkowe)
    country_counts: Counter = Counter()
    via = Counter()
    for t in uniques:
        code, source = _track_country(t, artist_regions)
        if code:
            country_counts[code] += 1
            via[source] += 1
    known = sum(country_counts.values())
    top_countries = country_counts.most_common(COUNTRY_TOP_N)
    other_count = known - sum(c for _, c in top_countries)
    artist_keys = {_artist_key(t) for t in uniques} - {""}

    return {
        "unique_tracks": n,
        "total_rows": len(rows),
        "duration": {**_duration_parts(known_ms), "tracks_with_duration": with_duration},
        "valence": {
            "measured": mood_measured,
            "buckets": [
                {"key": "sad", "label": "😢 Smutne / mroczne", "count": valence_counts["sad"],
                 "pct": _pct(valence_counts["sad"], mood_measured)},
                {"key": "neutral", "label": "😐 Neutralne", "count": valence_counts["neutral"],
                 "pct": _pct(valence_counts["neutral"], mood_measured)},
                {"key": "happy", "label": "😊 Radosne", "count": valence_counts["happy"],
                 "pct": _pct(valence_counts["happy"], mood_measured)},
            ],
        },
        "energy": {
            "measured": energy_measured,
            "buckets": [
                {"key": "calm", "label": "🌙 Chill i spokój", "count": energy_counts["calm"],
                 "pct": _pct(energy_counts["calm"], energy_measured)},
                {"key": "mid", "label": "🎧 Środek", "count": energy_counts["mid"],
                 "pct": _pct(energy_counts["mid"], energy_measured)},
                {"key": "high", "label": "⚡ Pęd i adrenalina", "count": energy_counts["high"],
                 "pct": _pct(energy_counts["high"], energy_measured)},
            ],
        },
        "decades": {
            "with_year": with_year,
            "buckets": [
                {"key": key, "label": label, "count": decade_counts[key], "pct": _pct(decade_counts[key], with_year)}
                for key, label, _lo, _hi in _DECADES
            ],
        },
        "most_wanted": most_wanted,
        "top_artists": top_artists,
        "countries": {
            "known": known,
            "unknown": n - known,
            "via_ai": via["ai"],
            "via_tags": via["tags"],
            "artists_total": len(artist_keys),
            "artists_unresolved": len(artist_keys - set(artist_regions)),
            "buckets": [{"code": code, "count": c, "pct": _pct(c, known)} for code, c in top_countries],
            "other": {"count": other_count, "pct": _pct(other_count, known)},
        },
    }
