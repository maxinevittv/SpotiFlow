"""Thematic clustering, exclusion filtering, and deduplication for large Spotify libraries."""

from __future__ import annotations

import math
import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from app.enrichment import clean_track_title

_POLISH_CHARS_RE = re.compile(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]")
_JAPANESE_CHARS_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff]")
_CJK_CHARS_RE = re.compile(r"[\u4e00-\u9fff]")


@dataclass(frozen=True)
class MoodBucket:
    key: str
    title: str
    description: str
    keywords: tuple[str, ...]
    bpm_min: float | None = None
    bpm_max: float | None = None


@dataclass(frozen=True)
class ExclusionPreset:
    key: str
    label: str
    keywords: tuple[str, ...]


EXCLUSION_PRESETS: tuple[ExclusionPreset, ...] = (
    ExclusionPreset(
        key="metal",
        label="🤘 Turbo Metal / Ciężkie (death, black, metalcore, thrash...)",
        keywords=(
            "metal", "heavy metal", "death metal", "black metal", "thrash metal",
            "thrash", "metalcore", "deathcore", "nu metal", "doom metal",
            "power metal", "progressive metal", "symphonic metal", "djent",
            "grindcore", "hardcore", "screamo", "industrial metal", "sludge",
        ),
    ),
    ExclusionPreset(
        key="classical_ost",
        label="🎻 Klasyka / Filmowa & Growa (OST, symfonie, orkiestra)",
        keywords=(
            "classical", "orchestral", "symphony", "opera", "baroque",
            "neoclassical", "contemporary classical", "chamber music",
            "soundtrack", "films/games", "films", "games", "video game",
            "video game music", "vgm", "score", "cinematic", "ost",
            "anime ost", "film score",
        ),
    ),
    ExclusionPreset(
        key="japanese",
        label="🇯🇵 Japońskie / Anime / Azja",
        keywords=(
            "japanese", "j-pop", "jpop", "j-rock", "jrock", "anime",
            "vocaloid", "city pop", "shibuya-kei", "asian music", "asian",
            "k-pop", "kpop", "c-pop", "visual kei",
        ),
    ),
    ExclusionPreset(
        key="singer_songwriter",
        label="🪕 Singer-Songwriter / Folk / Akustyczne",
        keywords=(
            "singer-songwriter", "singer & songwriter", "songwriter",
            "folk", "indie folk", "acoustic", "americana", "country",
        ),
    ),
    ExclusionPreset(
        key="polish",
        label="🇵🇱 Polski Klimat",
        keywords=(
            "polish", "polski", "polskie", "polska",
            "polish rap", "polish hip-hop", "polish rock", "disco polo",
        ),
    ),
    ExclusionPreset(
        key="electronic",
        label="⚡ Elektronika / Techno / Hardstyle",
        keywords=(
            "electronic", "electro", "techno", "house", "edm", "trance",
            "dubstep", "hardstyle", "drum and bass", "dnb",
        ),
    ),
    ExclusionPreset(
        key="hiphop",
        label="🎤 Hip-Hop / Rap / Trap",
        keywords=("hip-hop", "hip hop", "rap", "trap", "drill", "grime", "boom bap"),
    ),
    ExclusionPreset(
        key="holiday_kids",
        label="🎄 Świąteczne / Dla dzieci",
        keywords=("christmas", "holiday", "xmas", "kids", "children", "lullaby"),
    ),
)

_EXCLUSION_PRESET_MAP: dict[str, ExclusionPreset] = {p.key: p for p in EXCLUSION_PRESETS}


MOOD_BUCKETS: tuple[MoodBucket, ...] = (
    MoodBucket(
        key="polish",
        title="🇵🇱 Polski Klimat",
        description="Polskie utwory — rap, rock, pop i alternatywa znad Wisły",
        keywords=("polish", "polski", "polskie", "polska", "pl", "polish rap", "polish hip-hop", "polish rock", "disco polo"),
    ),
    MoodBucket(
        key="japanese",
        title="🇯🇵 J-Pop / Anime & Azja",
        description="Japońskie brzmienia, J-Pop, J-Rock, Anime, City Pop i muzyka azjatycka",
        keywords=(
            "japanese", "j-pop", "jpop", "j-rock", "jrock", "anime",
            "vocaloid", "city pop", "shibuya-kei", "asian music", "asian",
            "k-pop", "kpop", "c-pop", "visual kei",
        ),
    ),
    MoodBucket(
        key="classical_ost",
        title="🎻 Klasyka, Film & Gry (OST)",
        description="Muzyka klasyczna, orkiestrowa oraz ścieżki dźwiękowe z filmów i gier",
        keywords=(
            "classical", "orchestral", "symphony", "opera", "baroque",
            "neoclassical", "contemporary classical", "chamber music",
            "soundtrack", "films/games", "films", "games", "video game",
            "video game music", "vgm", "score", "cinematic", "ost",
            "anime ost", "film score",
        ),
    ),
    MoodBucket(
        key="singer_songwriter",
        title="🪕 Singer-Songwriter, Folk & Akustycznie",
        description="Utwory akustyczne, folkowe, poetyckie i singer-songwriter",
        keywords=(
            "singer-songwriter", "singer & songwriter", "songwriter",
            "folk", "indie folk", "acoustic", "americana", "country",
            "chanson", "unplugged", "folktronica",
        ),
    ),
    MoodBucket(
        key="metal",
        title="🤘 Metal & Ciężkie Brzmienia",
        description="Metal, metalcore, death, black, thrash i ciężkie gitarowe riffy",
        keywords=(
            "metal", "heavy metal", "death metal", "black metal", "thrash metal",
            "thrash", "metalcore", "deathcore", "nu metal", "doom metal",
            "power metal", "progressive metal", "symphonic metal", "djent",
            "grindcore", "hardcore", "screamo", "industrial metal", "sludge",
        ),
    ),
    MoodBucket(
        key="chill",
        title="🌙 Nocny Chill / Ambient & Lo-Fi",
        description="Spokojne, klimatyczne brzmienia na wieczór, skupienie i relaks",
        keywords=(
            "ambient", "chill", "chillout", "lo-fi", "lofi", "downtempo", "trip-hop",
            "sleep", "study", "melancholic", "sad", "dream pop", "shoegaze", "chillwave",
        ),
        bpm_max=96.0,
    ),
    MoodBucket(
        key="electronic",
        title="⚡ Elektronika / Energia & Klub",
        description="Taneczne, energetyczne sety: house, techno, synthwave, EDM i trening",
        keywords=(
            "electro", "electronic", "techno", "house", "dance", "edm", "trance",
            "drum and bass", "dnb", "dubstep", "synthwave", "club", "deep house",
            "electronica", "idm", "hardstyle", "gym", "workout", "party",
        ),
        bpm_min=124.0,
    ),
    MoodBucket(
        key="hiphop",
        title="🎤 Hip-Hop / Rap & Trap",
        description="Bity, rap, trap i miejski groove",
        keywords=("hip-hop", "hip hop", "rap", "trap", "drill", "grime", "boom bap", "rap/hip hop"),
    ),
    MoodBucket(
        key="rock",
        title="🎸 Rock / Alternatywa & Indie",
        description="Gitary, alternatywa, indie rock, punk i post-punk",
        keywords=(
            "rock", "indie", "alternative", "punk", "grunge", "post-punk",
            "hard rock", "classic rock", "indie rock", "emo", "garage", "britpop",
        ),
    ),
    MoodBucket(
        key="groove",
        title="🎷 Soul / R&B / Funk & Jazz",
        description="Ciepły groove, soul, funk, jazz i współczesne R&B",
        keywords=("soul", "r&b", "rnb", "funk", "disco", "jazz", "neo-soul", "blues", "motown"),
    ),
    MoodBucket(
        key="pop",
        title="🎹 Pop & Lekkie Brzmienia",
        description="Wpadające w ucho melodie, synth-pop, indie pop i mainstream",
        keywords=("pop", "synthpop", "electropop", "indie pop", "dance pop", "international pop"),
    ),
    MoodBucket(
        key="retro",
        title="🕰️ Klasyki & Retro (<2005)",
        description="Starsze kawałki i ponadczasowe klasyki sprzed 2005 roku",
        keywords=("80s", "90s", "70s", "60s", "oldies", "classic"),
    ),
)


def list_exclusion_presets() -> list[dict]:
    return [{"key": p.key, "label": p.label} for p in EXCLUSION_PRESETS]


def build_exclusion_patterns(
    exclude_presets: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
) -> list[re.Pattern[str]]:
    raw_kws: list[str] = []
    for key in exclude_presets or []:
        preset = _EXCLUSION_PRESET_MAP.get(key.strip().lower())
        if preset:
            raw_kws.extend(preset.keywords)
    for kw in exclude_keywords or []:
        cleaned = kw.strip().lower()
        if cleaned:
            raw_kws.append(cleaned)

    unique_kws = list(dict.fromkeys(raw_kws))
    return [re.compile(r"(?<!\w)" + re.escape(kw) + r"(?!\w)") for kw in unique_kws]


def is_track_excluded(
    track: dict,
    patterns: list[re.Pattern[str]],
    tokens: list[str] | None = None,
) -> bool:
    if not patterns:
        return False
    toks = tokens if tokens is not None else _extract_track_tokens(track)
    haystack_parts = [
        *(g.strip().lower() for g in (track.get("artist_genres") or [])),
        *(t.strip().lower() for t in (track.get("artist_tags") or [])),
        *(t.strip().lower() for t in (track.get("track_tags") or [])),
        (track.get("deezer_genre") or "").strip().lower(),
        *(t for t in toks if not t.startswith(("era_", "tempo_", "artist:"))),
    ]
    haystack = " | ".join(p for p in haystack_parts if p)
    if not haystack:
        return False
    return any(pat.search(haystack) for pat in patterns)


def filter_excluded_tracks(
    tracks: list[dict],
    exclude_presets: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
) -> tuple[list[dict], list[dict]]:
    patterns = build_exclusion_patterns(exclude_presets, exclude_keywords)
    if not patterns:
        return tracks, []
    kept: list[dict] = []
    excluded: list[dict] = []
    for t in tracks:
        if is_track_excluded(t, patterns):
            excluded.append(t)
        else:
            kept.append(t)
    return kept, excluded


def _normalized_track_key(track: dict) -> tuple[str, str]:
    title = clean_track_title(track.get("name") or "").lower()
    title = re.sub(r"[^a-z0-9ąćęłńóśźż ]+", "", title).strip()
    artist = (track.get("primary_artist") or "").lower().strip()
    return title, artist


def find_duplicates(tracks: list[dict]) -> dict:
    """Identify duplicate tracks across selected playlists."""
    by_id: dict[str, list[dict]] = defaultdict(list)
    by_norm: dict[tuple[str, str], list[dict]] = defaultdict(list)

    for t in tracks:
        by_id[t["id"]].append(t)
        key = _normalized_track_key(t)
        if key[0] and key[1]:
            by_norm[key].append(t)

    exact_dups = []
    for tid, items in by_id.items():
        if len(items) > 1:
            exact_dups.append(
                {
                    "track_id": tid,
                    "name": items[0]["name"],
                    "primary_artist": items[0]["primary_artist"],
                    "count": len(items),
                    "playlists": sorted({i.get("source_playlist_name") or i["playlist_id"] for i in items}),
                }
            )

    fuzzy_dups = []
    for key, items in by_norm.items():
        distinct_ids = {i["id"] for i in items}
        if len(distinct_ids) > 1:
            fuzzy_dups.append(
                {
                    "name": items[0]["name"],
                    "primary_artist": items[0]["primary_artist"],
                    "variants": sorted({i["name"] for i in items}),
                    "count": len(items),
                }
            )

    return {
        "total_rows": len(tracks),
        "unique_track_ids": len(by_id),
        "exact_duplicate_instances": sum(max(0, len(v) - 1) for v in by_id.values()),
        "exact_duplicates": exact_dups[:100],
        "near_duplicates": fuzzy_dups[:100],
    }


def _dedupe_tracks(tracks: list[dict]) -> list[dict]:
    seen: dict[str, dict] = {}
    for t in tracks:
        tid = t["id"]
        if tid not in seen:
            copy = dict(t)
            copy["source_playlists"] = [t.get("source_playlist_name") or t.get("playlist_id") or ""]
            seen[tid] = copy
        else:
            src = t.get("source_playlist_name") or t.get("playlist_id") or ""
            if src and src not in seen[tid]["source_playlists"]:
                seen[tid]["source_playlists"].append(src)
    return list(seen.values())


def _extract_track_tokens(track: dict) -> list[str]:
    tokens: list[str] = []
    genres = list(track.get("artist_genres") or [])
    if track.get("deezer_genre"):
        genres.append(track["deezer_genre"])

    for g in genres:
        gl = g.strip().lower()
        if gl:
            tokens.append(gl)
            for part in re.split(r"[/,&]+", gl):
                p = part.strip()
                if p and p != gl:
                    tokens.append(p)
    for tag in track.get("artist_tags") or []:
        tl = tag.strip().lower()
        if tl:
            tokens.append(tl)
            tokens.append(tl)
    for tag in track.get("track_tags") or []:
        tl = tag.strip().lower()
        if tl:
            tokens.append(tl)
            tokens.append(tl)

    bpm = track.get("bpm")
    if bpm and bpm > 0:
        if bpm < 90:
            tokens.append("tempo_slow")
        elif bpm < 118:
            tokens.append("tempo_mid")
        elif bpm < 138:
            tokens.append("tempo_upbeat")
        else:
            tokens.append("tempo_fast")

    year = track.get("release_year")
    if year:
        decade = (int(year) // 10) * 10
        tokens.append(f"era_{decade}s")

    artist = (track.get("primary_artist") or "").strip().lower()
    if artist:
        tokens.append(f"artist:{artist}")

    text_sample = f"{track.get('name', '')} {track.get('album_name', '')} {track.get('primary_artist', '')}"
    if _POLISH_CHARS_RE.search(text_sample):
        tokens.extend(["polish", "polish"])
    if _JAPANESE_CHARS_RE.search(text_sample):
        tokens.extend(["japanese", "japanese"])
    elif _CJK_CHARS_RE.search(text_sample):
        tokens.append("asian")

    return tokens


def _has_style_tokens(tokens: list[str]) -> bool:
    return any(not t.startswith(("era_", "tempo_", "artist:")) for t in tokens)


def _score_mood_bucket(track: dict, tokens: list[str], bucket: MoodBucket) -> float:
    score = 0.0
    token_counts = Counter(tokens)
    joined = " | ".join(token_counts.keys())

    for kw in bucket.keywords:
        if kw in token_counts:
            score += 3.0 * min(token_counts[kw], 3)
        elif len(kw) > 3 and re.search(r"(?<!\w)" + re.escape(kw) + r"(?!\w)", joined):
            score += 1.5

    bpm = track.get("bpm")
    if bpm and bpm > 0:
        if bucket.bpm_max is not None and bpm <= bucket.bpm_max:
            score += 1.2
        if bucket.bpm_min is not None and bpm >= bucket.bpm_min:
            score += 1.2

    year = track.get("release_year")
    if bucket.key == "retro" and year and year < 2005:
        score += 2.2

    return score


def _kmeans_tfidf(
    tracks: list[dict],
    token_lists: list[list[str]],
    k: int,
    seed: int = 42,
) -> list[int]:
    n = len(tracks)
    if n == 0 or k <= 1:
        return [0] * n
    k = min(k, n)

    df: Counter[str] = Counter()
    for toks in token_lists:
        for t in set(toks):
            df[t] += 1

    idf: dict[str, float] = {}
    for tok, count in df.items():
        weight = math.log((n + 1) / (count + 1)) + 1.0
        if tok.startswith("artist:"):
            weight *= 0.45
        elif tok.startswith("era_") or tok.startswith("tempo_"):
            # Niska waga dla dekady/tempa, żeby nie sklejać różnych gatunków z tej samej dekady
            weight *= 0.15
        idf[tok] = weight

    vectors: list[dict[str, float]] = []
    for toks in token_lists:
        tf = Counter(toks)
        has_style = _has_style_tokens(toks)
        vec: dict[str, float] = {}
        norm_sq = 0.0
        for tok, cnt in tf.items():
            if has_style and tok.startswith(("era_", "tempo_")):
                w = (1.0 + math.log(cnt)) * idf.get(tok, 1.0) * 0.25
            else:
                w = (1.0 + math.log(cnt)) * idf.get(tok, 1.0)
            vec[tok] = w
            norm_sq += w * w
        norm = math.sqrt(norm_sq) or 1.0
        for tok in vec:
            vec[tok] /= norm
        vectors.append(vec)

    rng = random.Random(seed)
    centroids: list[dict[str, float]] = [dict(vectors[rng.randrange(n)])]
    for _ in range(1, k):
        dists = []
        for v in vectors:
            max_sim = max(
                sum(v.get(t, 0.0) * c.get(t, 0.0) for t in v)
                for c in centroids
            )
            dists.append(max(0.0, 1.0 - max_sim) ** 2)
        total_d = sum(dists)
        if total_d <= 1e-9:
            centroids.append(dict(vectors[rng.randrange(n)]))
            continue
        r = rng.random() * total_d
        acc = 0.0
        chosen = 0
        for idx, d in enumerate(dists):
            acc += d
            if acc >= r:
                chosen = idx
                break
        centroids.append(dict(vectors[chosen]))

    assignments = [0] * n
    for _ in range(18):
        changed = False
        for i, v in enumerate(vectors):
            best_c = 0
            best_sim = -1.0
            for c_idx, c in enumerate(centroids):
                sim = sum(val * c.get(tok, 0.0) for tok, val in v.items())
                if sim > best_sim:
                    best_sim = sim
                    best_c = c_idx
            if assignments[i] != best_c:
                assignments[i] = best_c
                changed = True
        if not changed:
            break

        new_centroids: list[dict[str, float]] = [defaultdict(float) for _ in range(k)]
        counts = [0] * k
        for i, c_idx in enumerate(assignments):
            counts[c_idx] += 1
            for tok, val in vectors[i].items():
                new_centroids[c_idx][tok] += val

        for c_idx in range(k):
            if counts[c_idx] == 0:
                centroids[c_idx] = dict(vectors[rng.randrange(n)])
                continue
            c_dict = dict(new_centroids[c_idx])
            norm = math.sqrt(sum(v * v for v in c_dict.values())) or 1.0
            for tok in c_dict:
                c_dict[tok] /= norm
            centroids[c_idx] = c_dict

    return assignments


def _summarize_cluster(
    cluster_id: str,
    title: str,
    description: str,
    tracks: list[dict],
) -> dict:
    tag_counter: Counter[str] = Counter()
    artist_counter: Counter[str] = Counter()
    bpms: list[float] = []
    years: list[int] = []

    for t in tracks:
        artist_counter[t["primary_artist"]] += 1
        seen_t: set[str] = set()
        for g in (t.get("artist_tags") or []) + (t.get("track_tags") or []) + (t.get("artist_genres") or []):
            gl = g.strip().lower()
            if gl and gl not in seen_t:
                seen_t.add(gl)
                tag_counter[gl] += 1
        if t.get("bpm") and t["bpm"] > 0:
            bpms.append(float(t["bpm"]))
        if t.get("release_year"):
            years.append(int(t["release_year"]))

    top_tags = [tag for tag, _ in tag_counter.most_common(6)]
    sample_artists = [a for a, _ in artist_counter.most_common(5)]

    return {
        "cluster_id": cluster_id,
        "title": title,
        "description": description,
        "track_count": len(tracks),
        "top_tags": top_tags,
        "sample_artists": sample_artists,
        "bpm_min": round(min(bpms)) if bpms else None,
        "bpm_max": round(max(bpms)) if bpms else None,
        "bpm_avg": round(sum(bpms) / len(bpms)) if bpms else None,
        "year_min": min(years) if years else None,
        "year_max": max(years) if years else None,
        "tracks": [
            {
                "id": t["id"],
                "uri": t["uri"],
                "name": t["name"],
                "artists": t["artists"],
                "primary_artist": t["primary_artist"],
                "album_name": t.get("album_name", ""),
                "release_year": t.get("release_year"),
                "duration_ms": t.get("duration_ms"),
                "image_url": t.get("image_url", ""),
                "bpm": round(t["bpm"]) if t.get("bpm") else None,
                "preview_url": t.get("preview_url"),
                "tags": (t.get("artist_tags") or t.get("artist_genres") or [])[:4],
                "source_playlists": t.get("source_playlists", []),
            }
            for t in tracks
        ],
    }


def _auto_label_from_tokens(tracks: list[dict], index: int) -> tuple[str, str]:
    tag_counts: Counter[str] = Counter()
    decades: Counter[int] = Counter()
    for t in tracks:
        for g in (t.get("artist_tags") or []) + (t.get("track_tags") or []) + (t.get("artist_genres") or []):
            gl = g.strip()
            if gl and gl.lower() not in ("international pop", "music"):
                tag_counts[gl] += 1
        if t.get("release_year"):
            decades[(int(t["release_year"]) // 10) * 10] += 1

    top = [name.title() for name, _ in tag_counts.most_common(3)]
    era = f"{decades.most_common(1)[0][0]}s" if decades else ""
    if top:
        title = " • ".join(top[:2]) + (f" ({era})" if era else "")
        desc = f"Automatyczna grupa tematyczna: {', '.join(top)}"
    else:
        artists = Counter(t["primary_artist"] for t in tracks).most_common(2)
        title = f"Klimat #{index + 1}: " + ", ".join(a for a, _ in artists)
        desc = "Grupa utworów o zbliżonym profilu artystów i epoki"
    return title, desc


def cluster_tracks(
    raw_tracks: list[dict],
    mode: str = "moods",
    num_clusters: int = 8,
    min_cluster_size: int = 8,
    split_large_buckets: bool = True,
    exclude_presets: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
) -> dict:
    """Cluster deduplicated tracks into thematic playlists after exclusion filtering."""
    duplicates_report = find_duplicates(raw_tracks)
    deduped_tracks = _dedupe_tracks(raw_tracks)
    tracks, excluded_tracks = filter_excluded_tracks(
        deduped_tracks,
        exclude_presets=exclude_presets,
        exclude_keywords=exclude_keywords,
    )

    base_meta = {
        "duplicates": duplicates_report,
        "total_unique_tracks": len(deduped_tracks),
        "filtered_tracks_count": len(tracks),
        "excluded_count": len(excluded_tracks),
        "excluded_tracks": [
            {
                "id": t["id"],
                "name": t["name"],
                "primary_artist": t["primary_artist"],
                "tags": (t.get("artist_tags") or t.get("artist_genres") or [])[:4],
            }
            for t in excluded_tracks[:150]
        ],
    }

    if not tracks:
        return {"clusters": [], **base_meta}

    token_lists = [_extract_track_tokens(t) for t in tracks]
    clusters: list[dict] = []

    if mode == "auto":
        # Nie mieszamy utworów bez żadnych tagów z otagowanymi w K-means
        tagged_pairs = [(t, toks) for t, toks in zip(tracks, token_lists) if _has_style_tokens(toks)]
        untagged = [t for t, toks in zip(tracks, token_lists) if not _has_style_tokens(toks)]

        if tagged_pairs:
            t_list = [p[0] for p in tagged_pairs]
            tok_list = [p[1] for p in tagged_pairs]
            k = max(2, min(num_clusters, len(t_list)))
            assignments = _kmeans_tfidf(t_list, tok_list, k=k)
            grouped: dict[int, list[dict]] = defaultdict(list)
            for idx, cid in enumerate(assignments):
                grouped[cid].append(t_list[idx])

            leftover: list[dict] = []
            valid_groups: list[list[dict]] = []
            for grp in grouped.values():
                if len(grp) < min_cluster_size and len(grouped) > 2:
                    leftover.extend(grp)
                else:
                    valid_groups.append(grp)

            valid_groups.sort(key=len, reverse=True)
            for idx, grp in enumerate(valid_groups):
                title, desc = _auto_label_from_tokens(grp, idx)
                clusters.append(_summarize_cluster(f"auto-{idx + 1}", title, desc, grp))
            if leftover:
                clusters.append(
                    _summarize_cluster(
                        "auto-misc",
                        "🎲 Różne / Perełki poza schematem",
                        "Utwory z niszowych gatunków, które nie pasowały do większych grup",
                        leftover,
                    )
                )

        if untagged:
            clusters.append(
                _summarize_cluster(
                    "untagged",
                    "❔ Brak tagów / Do rozpoznania",
                    "Utwory bez rozpoznanych tagów gatunkowych na Deezer/Last.fm",
                    untagged,
                )
            )
    else:
        buckets: dict[str, list[dict]] = defaultdict(list)
        misc_tagged: list[dict] = []
        misc_untagged: list[dict] = []

        for t, toks in zip(tracks, token_lists):
            best_key = None
            best_score = 0.0
            for b in MOOD_BUCKETS:
                sc = _score_mood_bucket(t, toks, b)
                if sc > best_score:
                    best_score = sc
                    best_key = b.key
            if best_key and best_score >= 2.0:
                buckets[best_key].append(t)
            elif _has_style_tokens(toks):
                misc_tagged.append(t)
            else:
                misc_untagged.append(t)

        for b in MOOD_BUCKETS:
            grp = buckets.get(b.key, [])
            if not grp:
                continue
            if len(grp) < min_cluster_size and len(tracks) >= min_cluster_size * 2:
                misc_tagged.extend(grp)
                continue

            if split_large_buckets and len(grp) > 400:
                sub_k = min(3, max(2, len(grp) // 250))
                sub_toks = [_extract_track_tokens(x) for x in grp]
                sub_assign = _kmeans_tfidf(grp, sub_toks, k=sub_k)
                sub_groups: dict[int, list[dict]] = defaultdict(list)
                for idx, scid in enumerate(sub_assign):
                    sub_groups[scid].append(grp[idx])
                for s_idx, s_grp in enumerate(
                    sorted(sub_groups.values(), key=len, reverse=True), start=1
                ):
                    sub_title, _ = _auto_label_from_tokens(s_grp, s_idx - 1)
                    clusters.append(
                        _summarize_cluster(
                            f"{b.key}-{s_idx}",
                            f"{b.title} ({s_idx}: {sub_title})",
                            b.description,
                            s_grp,
                        )
                    )
            else:
                clusters.append(_summarize_cluster(b.key, b.title, b.description, grp))

        if misc_tagged:
            if len(misc_tagged) > 250:
                sub_k = min(4, max(2, len(misc_tagged) // 150))
                sub_toks = [_extract_track_tokens(x) for x in misc_tagged]
                sub_assign = _kmeans_tfidf(misc_tagged, sub_toks, k=sub_k)
                sub_groups = defaultdict(list)
                for idx, scid in enumerate(sub_assign):
                    sub_groups[scid].append(misc_tagged[idx])
                for s_idx, s_grp in enumerate(sorted(sub_groups.values(), key=len, reverse=True)):
                    title, desc = _auto_label_from_tokens(s_grp, s_idx)
                    clusters.append(_summarize_cluster(f"misc-{s_idx + 1}", title, desc, s_grp))
            else:
                clusters.append(
                    _summarize_cluster(
                        "misc",
                        "🎲 Inne gatunki (niszowe)",
                        "Utwory z tagami spoza głównych kategorii",
                        misc_tagged,
                    )
                )

        if misc_untagged:
            clusters.append(
                _summarize_cluster(
                    "untagged",
                    "❔ Brak tagów / Do rozpoznania",
                    "Utwory bez tagów gatunkowych (np. nieznalezione na Deezer; klucz Last.fm mocno tu pomaga)",
                    misc_untagged,
                )
            )

    clusters.sort(key=lambda c: c["track_count"], reverse=True)
    return {"clusters": clusters, **base_meta}