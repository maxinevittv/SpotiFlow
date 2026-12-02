"""Thematic & mood clustering, multi-vibe overlap, playlist size limits, and exclusion filtering."""

from __future__ import annotations

import math
import random
import re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass

from app.enrichment import clean_track_title

_POLISH_CHARS_RE = re.compile(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]")
_JAPANESE_CHARS_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff]")
_CJK_CHARS_RE = re.compile(r"[\u4e00-\u9fff]")

_CLASSICAL_TITLE_RE = re.compile(
    r"\b(?:symphony|concerto|sonata|nocturne|overture|requiem|philharmonic|orchestra|chamber music|etude|opus|op\.\s*\d+|bwv\s*\d+|kv\s*\d+|original (?:motion picture |game |video game )?soundtrack|film score|game soundtrack)\b",
    re.IGNORECASE,
)
_OST_TITLE_RE = re.compile(
    r"(?:\bost\b|\bsoundtrack\b|\boriginal score\b|\bmain theme\b)",
    re.IGNORECASE,
)
_CLASSICAL_COMPOSERS: tuple[str, ...] = (
    "chopin", "mozart", "beethoven", "johann sebastian bach", "j.s. bach", "vivaldi",
    "tchaikovsky", "debussy", "rachmaninoff", "ravel", "liszt", "schubert", "schumann",
    "brahms", "mahler", "handel", "haydn", "verdi", "puccini", "prokofiev", "shostakovich",
    "erik satie", "ludovico einaudi", "max richter", "olafur arnalds", "yiruma",
    "joe hisaishi", "nobuo uematsu", "hiroyuki sawano", "koji kondo", "yoko shimomura",
    "hans zimmer", "john williams", "howard shore", "ramin djawadi", "jeremy soule",
    "toby fox", "masayoshi soken", "keiichi okabe",
)

_JAPANESE_ARTISTS_HINT: set[str] = {
    "ado", "yoasobi", "yuuri", "yuri", "miki matsubara", "tatsuro yamashita",
    "mariya takeuchi", "anri", "kenshi yonezu", "lisa", "aimer", "radwimps",
    "king gnu", "eve", "zutomayo", "vaundy", "fujii kaze", "imase",
    "creepy nuts", "yorushika", "reol", "daoko", "perfume", "babymetal",
    "one ok rock", "sakanaction", "asian kung-fu generation", "hikaru utada",
    "sheena ringo", "shiina ringo", "nujabes", "lamp", "ichiko aoba",
    "kessoku band", "bump of chicken", "kana-boon", "spyair", "flow",
    "tk from ling tosite sigure", "co shu nie", "cö shu nie", "polkadot stingray",
    "mrs. green apple", "official hige dandism", "back number", "spitz",
    "aimyon", "atarashii gakko!", "kyary pamyu pamyu", "hatsune miku",
    "coldrain", "sim", "milet", "liella!", "takanori nishikawa", "tm revolution",
    "porno graffitti", "utada hikaru", "taeko onuki", "junko ohashi", "casiopea",
    "masayoshi takanaka", "ryuichi sakamoto", "haruomi hosono", "cornelius",
    "shishamo", "scandal", "ling tosite sigure", "uverworld", "man with a mission",
    "maximum the hormone", "my first story", "the oral cigarettes", "frederic",
    "minami", "kaf", "suisei hoshimachi", "hoshimachi suisei",
    "mori calliope", "yoh kamiyama", "tatsuya kitani", "naomi chiaki",
}

_CHILL_TITLE_RE = re.compile(
    r"\b(?:acoustic|unplugged|slowed|reverb|lullaby|night|midnight|moon|rain|dream|sleep|alone|lonely|sad|cry|tears|piano version|ballad|quiet|noc|nocą|sen|cisza|samotn|deszcz|smut)\b",
    re.IGNORECASE,
)
_HYPE_TITLE_RE = re.compile(
    r"\b(?:remix|club mix|extended mix|sped up|nightcore|rave|party|hyper|rage|fire|burn|fight|boss|hardstyle|phonk|gym|workout)\b",
    re.IGNORECASE,
)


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
            "neoclassical", "contemporary classical", "modern classical",
            "classical crossover", "chamber music", "solo piano",
            "soundtrack", "soundtracks", "films/games", "films", "games",
            "video game", "video game music", "vgm", "score", "cinematic",
            "ost", "anime ost", "film score", "game music",
        ),
    ),
    ExclusionPreset(
        key="japanese",
        label="🇯🇵 Japońskie / Anime / Azja",
        keywords=(
            "japanese", "j-pop", "jpop", "j-rock", "jrock", "anime",
            "vocaloid", "city pop", "shibuya-kei", "asian music", "asian",
            "k-pop", "kpop", "c-pop", "visual kei", "kayokyoku", "enka",
        ),
    ),
    ExclusionPreset(
        key="singer_songwriter",
        label="🪕 Singer-Songwriter / Folk / Akustyczne",
        keywords=(
            "singer-songwriter", "singer/songwriter", "singer & songwriter",
            "songwriter", "folk", "indie folk", "acoustic", "americana", "country",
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
    MoodBucket("polish", "🇵🇱 Polski Klimat", "Polskie utwory — rap, rock, pop i alternatywa znad Wisły", ("polish", "polski", "polskie", "polska", "pl", "polish rap", "polish hip-hop", "polish rock", "disco polo")),
    MoodBucket("japanese", "🇯🇵 J-Pop / Anime & Azja", "Japońskie brzmienia, J-Pop, J-Rock, Anime, City Pop i muzyka azjatycka", ("japanese", "j-pop", "jpop", "j-rock", "jrock", "anime", "vocaloid", "city pop", "shibuya-kei", "asian music", "asian", "k-pop", "kpop", "c-pop", "visual kei", "kayokyoku", "enka")),
    MoodBucket("classical_ost", "🎻 Klasyka, Film & Gry (OST)", "Muzyka klasyczna, orkiestrowa oraz ścieżki dźwiękowe z filmów i gier", ("classical", "orchestral", "symphony", "opera", "baroque", "neoclassical", "contemporary classical", "modern classical", "chamber music", "soundtrack", "soundtracks", "films/games", "films", "games", "video game", "video game music", "vgm", "score", "cinematic", "ost", "anime ost", "film score")),
    MoodBucket("singer_songwriter", "🪕 Singer-Songwriter, Folk & Akustycznie", "Utwory akustyczne, folkowe, poetyckie i singer-songwriter", ("singer-songwriter", "singer/songwriter", "singer & songwriter", "songwriter", "folk", "indie folk", "acoustic", "americana", "country", "chanson", "unplugged", "folktronica")),
    MoodBucket("metal", "🤘 Metal & Ciężkie Brzmienia", "Metal, metalcore, death, black, thrash i ciężkie gitarowe riffy", ("metal", "heavy metal", "death metal", "black metal", "thrash metal", "thrash", "metalcore", "deathcore", "nu metal", "doom metal", "power metal", "progressive metal", "symphonic metal", "djent", "grindcore", "hardcore", "screamo", "industrial metal", "sludge")),
    MoodBucket("chill", "🌙 Nocny Chill / Ambient & Lo-Fi", "Spokojne, klimatyczne brzmienia na wieczór, skupienie i relaks", ("ambient", "chill", "chillout", "lo-fi", "lofi", "downtempo", "trip-hop", "sleep", "study", "melancholic", "sad", "dream pop", "shoegaze", "chillwave"), bpm_max=96.0),
    MoodBucket("electronic", "⚡ Elektronika / Energia & Klub", "Taneczne, energetyczne sety: house, techno, synthwave, EDM i trening", ("electro", "electronic", "techno", "house", "dance", "edm", "trance", "drum and bass", "dnb", "dubstep", "synthwave", "club", "deep house", "electronica", "idm", "hardstyle", "gym", "workout", "party"), bpm_min=124.0),
    MoodBucket("hiphop", "🎤 Hip-Hop / Rap & Trap", "Bity, rap, trap i miejski groove", ("hip-hop", "hip hop", "rap", "trap", "drill", "grime", "boom bap", "rap/hip hop")),
    MoodBucket("rock", "🎸 Rock / Alternatywa & Indie", "Gitary, alternatywa, indie rock, punk i post-punk", ("rock", "indie", "alternative", "punk", "grunge", "post-punk", "hard rock", "classic rock", "indie rock", "emo", "garage", "britpop")),
    MoodBucket("groove", "🎷 Soul / R&B / Funk & Jazz", "Ciepły groove, soul, funk, jazz i współczesne R&B", ("soul", "r&b", "rnb", "funk", "disco", "jazz", "neo-soul", "blues", "motown")),
    MoodBucket("pop", "🎹 Pop & Lekkie Brzmienia", "Wpadające w ucho melodie, synth-pop, indie pop i mainstream", ("pop", "synthpop", "electropop", "indie pop", "dance pop", "international pop")),
    MoodBucket("retro", "🕰️ Klasyki & Retro (<2005)", "Starsze kawałki i ponadczasowe klasyki sprzed 2005 roku", ("80s", "90s", "70s", "60s", "oldies", "classic")),
)

VIBE_BUCKETS: tuple[MoodBucket, ...] = (
    MoodBucket("late_night_chill", "🌙 Późna noc / Chill & Melancholia", "Spokojne, nocne i klimatyczne kawałki niezależnie od gatunku (wolniejsze tempo, chill, akustyka, R&B)", ("mood_chill", "ambient", "chill", "chillout", "lo-fi", "lofi", "downtempo", "trip-hop", "sleep", "study", "melancholic", "sad", "dream pop", "shoegaze", "chillwave", "singer-songwriter", "singer/songwriter", "singer & songwriter", "folk", "indie folk", "acoustic", "neo-soul", "soul", "r&b", "rnb", "jazz"), bpm_max=104.0),
    MoodBucket("high_energy", "⚡ Adrenalina / 130+ BPM & Trening", "Szybkie, pompujące utwory: elektronika, trap, dnb, techno, energetyczny pop i mocne uderzenie", ("mood_hype", "techno", "house", "edm", "trance", "drum and bass", "dnb", "dubstep", "hardstyle", "club", "gym", "workout", "party", "trap", "drill", "electronic", "electro", "dance"), bpm_min=130.0),
    MoodBucket("dark_villain", "😈 Mrok / Villain Arc & Ciężki Klimat", "Mroczne, intensywne i zbuntowane brzmienia: metal, post-punk, grunge, phonk, darkwave, ciężki rap", ("metal", "heavy metal", "death metal", "black metal", "thrash", "metalcore", "deathcore", "nu metal", "industrial", "post-punk", "punk", "grunge", "emo", "darkwave", "phonk", "grime", "hardcore", "hard rock")),
    MoodBucket("night_drive_groove", "🌆 Miejski Groove / Flow & Nocna Jazda", "Średnie tempo, dobry bit i płynący groove na spacer, do auta albo w trasę", ("hip-hop", "hip hop", "rap", "rap/hip hop", "boom bap", "funk", "synthwave", "deep house", "city pop", "neo-soul", "r&b", "rnb", "soul")),
    MoodBucket("serotonin_boost", "☀️ Serotonina / Lekki Vibe & Taniec", "Melodijne, wpadające w ucho i podnoszące energię brzmienia pop, indie pop i disco", ("pop", "synthpop", "electropop", "indie pop", "dance pop", "disco", "k-pop", "kpop", "international pop")),
    MoodBucket("indie_guitars", "🎸 Gitary / Alternatywa & Indie", "Gitarowa alternatywa, indie rock, britpop i klasyczny rock", ("rock", "indie", "alternative", "indie rock", "classic rock", "garage", "britpop")),
    MoodBucket("shibuya_jpop", "🇯🇵 Shibuya / J-Pop & Anime", "Japońskie brzmienia: J-Pop, J-Rock, Anime, City Pop i muzyka z Japonii", ("japanese", "j-pop", "jpop", "j-rock", "jrock", "anime", "vocaloid", "city pop", "shibuya-kei", "asian music", "asian", "kayokyoku", "enka", "visual kei")),
    MoodBucket("polish_vibe", "🇵🇱 Polski Klimat", "Polska muzyka znad Wisły — bezsenne spacery, rap, alternatywa i pop", ("polish", "polski", "polskie", "polska", "pl", "polish rap", "polish hip-hop", "polish rock")),
    MoodBucket("classical_ost", "🎻 Klasyka, Film & Gry (OST)", "Muzyka klasyczna, orkiestrowa oraz ścieżki dźwiękowe z filmów i gier", ("classical", "orchestral", "symphony", "opera", "baroque", "neoclassical", "contemporary classical", "modern classical", "chamber music", "soundtrack", "soundtracks", "films/games", "films", "games", "video game", "video game music", "vgm", "score", "cinematic", "ost", "anime ost", "film score")),
    MoodBucket("retro_nostalgia", "🕰️ Nostalgia & Retro (<2005)", "Ponadczasowe starsze kawałki sprzed 2005 roku", ("80s", "90s", "70s", "60s", "oldies", "classic")),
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
    return [re.compile(r"(?<!\w)" + re.escape(kw) + r"(?!\w)") for kw in dict.fromkeys(raw_kws)]


def is_track_excluded(track: dict, patterns: list[re.Pattern[str]], tokens: list[str] | None = None) -> bool:
    if not patterns:
        return False
    toks = tokens if tokens is not None else _extract_track_tokens(track)
    haystack_parts = [
        *(g.strip().lower() for g in (track.get("artist_genres") or [])),
        *(t.strip().lower() for t in (track.get("artist_tags") or [])),
        *(t.strip().lower() for t in (track.get("track_tags") or [])),
        (track.get("deezer_genre") or "").strip().lower(),
        *(t for t in toks if not t.startswith(("era_", "tempo_", "artist:", "mood_"))),
    ]
    haystack = " | ".join(p for p in haystack_parts if p)
    return bool(haystack) and any(pat.search(haystack) for pat in patterns)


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
        (excluded if is_track_excluded(t, patterns) else kept).append(t)
    return kept, excluded


def collect_available_tags(tracks: list[dict], limit: int = 45) -> list[dict]:
    seen_tracks: set[str] = set()
    counts: Counter[str] = Counter()
    for t in tracks:
        tid = t.get("id")
        if tid in seen_tracks:
            continue
        if tid:
            seen_tracks.add(tid)
        raw_items = list(t.get("artist_genres") or []) + list(t.get("artist_tags") or []) + list(t.get("track_tags") or [])
        if t.get("deezer_genre"):
            raw_items.append(t["deezer_genre"])
        for tag in {str(r).strip().lower() for r in raw_items if str(r).strip()}:
            counts[tag] += 1
    return [{"tag": tag, "count": cnt} for tag, cnt in counts.most_common(limit)]


def _normalized_track_key(track: dict) -> tuple[str, str]:
    title = clean_track_title(track.get("name") or "").lower()
    title = re.sub(r"[^a-z0-9ąćęłńóśźż ]+", "", title).strip()
    artist = (track.get("primary_artist") or "").lower().strip()
    return title, artist


def find_duplicates(tracks: list[dict]) -> dict:
    by_id: dict[str, list[dict]] = defaultdict(list)
    by_norm: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for t in tracks:
        by_id[t["id"]].append(t)
        key = _normalized_track_key(t)
        if key[0] and key[1]:
            by_norm[key].append(t)

    exact_dups = [
        {
            "track_id": tid,
            "name": items[0]["name"],
            "primary_artist": items[0]["primary_artist"],
            "count": len(items),
            "playlists": sorted({i.get("source_playlist_name") or i["playlist_id"] for i in items}),
        }
        for tid, items in by_id.items() if len(items) > 1
    ]
    fuzzy_dups = [
        {
            "name": items[0]["name"],
            "primary_artist": items[0]["primary_artist"],
            "variants": sorted({i["name"] for i in items}),
            "count": len(items),
        }
        for items in by_norm.values() if len({i["id"] for i in items}) > 1
    ]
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
    for tag in (track.get("artist_tags") or []) + (track.get("track_tags") or []):
        tl = tag.strip().lower()
        if tl:
            tokens.extend([tl, tl])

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
        tokens.append(f"era_{(int(year) // 10) * 10}s")

    artist = (track.get("primary_artist") or "").strip().lower()
    if artist:
        tokens.append(f"artist:{artist}")

    text_sample = f"{track.get('name', '')} {track.get('album_name', '')} {track.get('primary_artist', '')}"
    if _POLISH_CHARS_RE.search(text_sample):
        tokens.extend(["polish", "polish"])
    if _JAPANESE_CHARS_RE.search(text_sample) or artist in _JAPANESE_ARTISTS_HINT:
        tokens.extend(["japanese", "japanese"])
    elif _CJK_CHARS_RE.search(text_sample):
        tokens.append("asian")

    title_album = f"{track.get('name', '')} {track.get('album_name', '')}"
    if _CLASSICAL_TITLE_RE.search(title_album):
        tokens.extend(["classical", "classical"])
    if _OST_TITLE_RE.search(title_album):
        tokens.extend(["soundtrack", "soundtrack"])
    if artist and any(comp in artist for comp in _CLASSICAL_COMPOSERS):
        tokens.extend(["classical", "classical"])
    if _CHILL_TITLE_RE.search(title_album):
        tokens.append("mood_chill")
    if _HYPE_TITLE_RE.search(title_album):
        tokens.append("mood_hype")

    return tokens


def _has_style_tokens(tokens: list[str]) -> bool:
    return any(not t.startswith(("era_", "tempo_", "artist:", "mood_")) for t in tokens)


def _score_mood_bucket(track: dict, tokens: list[str], bucket: MoodBucket, vibe_mode: bool = False) -> float:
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
        bpm_boost = 3.2 if vibe_mode else 1.2
        if bucket.bpm_max is not None and bpm <= bucket.bpm_max:
            score += bpm_boost
        if bucket.bpm_min is not None and bpm >= bucket.bpm_min:
            score += bpm_boost
        if vibe_mode:
            if bucket.key == "late_night_chill" and bpm >= 122:
                score -= 2.5
            if bucket.key == "high_energy" and bpm <= 98:
                score -= 2.5

    year = track.get("release_year")
    if bucket.key in ("retro", "retro_nostalgia") and year and year < 2005:
        score += 2.2
    return score


def _kmeans_tfidf(
    tracks: list[dict],
    token_lists: list[list[str]],
    k: int,
    seed: int = 42,
    allow_overlap: bool = False,
) -> list[list[int]]:
    n = len(tracks)
    if n == 0 or k <= 1:
        return [[0] for _ in range(n)]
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
            weight *= 0.15
        idf[tok] = weight

    vectors: list[dict[str, float]] = []
    for toks in token_lists:
        tf = Counter(toks)
        has_style = _has_style_tokens(toks)
        vec: dict[str, float] = {}
        norm_sq = 0.0
        for tok, cnt in tf.items():
            mult = 0.25 if (has_style and tok.startswith(("era_", "tempo_"))) else 1.0
            w = (1.0 + math.log(cnt)) * idf.get(tok, 1.0) * mult
            vec[tok] = w
            norm_sq += w * w
        norm = math.sqrt(norm_sq) or 1.0
        for tok in vec:
            vec[tok] /= norm
        vectors.append(vec)

    rng = random.Random(seed)
    centroids: list[dict[str, float]] = [dict(vectors[rng.randrange(n)])]
    for _ in range(1, k):
        dists = [max(0.0, 1.0 - max(sum(v.get(t, 0.0) * c.get(t, 0.0) for t in v) for c in centroids)) ** 2 for v in vectors]
        total_d = sum(dists)
        if total_d <= 1e-9:
            centroids.append(dict(vectors[rng.randrange(n)]))
            continue
        r, acc, chosen = rng.random() * total_d, 0.0, 0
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
            best_c = max(range(k), key=lambda c_idx: sum(val * centroids[c_idx].get(tok, 0.0) for tok, val in v.items()))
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
            else:
                c_dict = dict(new_centroids[c_idx])
                norm = math.sqrt(sum(v * v for v in c_dict.values())) or 1.0
                centroids[c_idx] = {tok: val / norm for tok, val in c_dict.items()}

    if not allow_overlap:
        return [[cid] for cid in assignments]

    multi: list[list[int]] = []
    for v in vectors:
        sims = sorted(((c_idx, sum(val * centroids[c_idx].get(tok, 0.0) for tok, val in v.items())) for c_idx in range(k)), key=lambda x: x[1], reverse=True)
        picked = [sims[0][0]]
        if len(sims) > 1 and sims[1][1] >= 0.45 and sims[1][1] >= sims[0][1] * 0.72:
            picked.append(sims[1][0])
        multi.append(picked)
    return multi


def _interleave_by_artist(tracks: list[dict]) -> list[dict]:
    by_artist: dict[str, deque[dict]] = defaultdict(deque)
    for t in tracks:
        by_artist[(t.get("primary_artist") or "").lower()].append(t)
    queues = [q for q in by_artist.values() if q]
    out: list[dict] = []
    while queues:
        next_q = []
        for q in queues:
            out.append(q.popleft())
            if q:
                next_q.append(q)
        queues = next_q
    return out


def _apply_size_limits(
    tracks: list[dict],
    max_tracks: int | None = None,
    max_duration_minutes: int | None = None,
    limit_mode: str = "split",
    min_cluster_size: int = 8,
) -> list[list[dict]]:
    if not tracks or (not max_tracks and not max_duration_minutes):
        return [tracks] if tracks else []
    ordered = _interleave_by_artist(tracks)
    target_ms = max_duration_minutes * 60_000 if max_duration_minutes else None
    max_ms = (max_duration_minutes + 5) * 60_000 if max_duration_minutes else None

    parts: list[list[dict]] = []
    current: list[dict] = []
    current_ms = 0
    for t in ordered:
        dur = int(t.get("duration_ms") or 210_000)
        hit_track = bool(max_tracks and len(current) >= max_tracks)
        hit_dur = bool(target_ms is not None and len(current) > 0 and (current_ms >= target_ms or (max_ms is not None and current_ms + dur > max_ms)))
        if hit_track or hit_dur:
            parts.append(current)
            if limit_mode == "trim":
                return parts
            current, current_ms = [], 0
        current.append(t)
        current_ms += dur
    if current:
        parts.append(current)

    if limit_mode == "split" and len(parts) >= 2:
        min_tail = max(4, min(min_cluster_size // 2, 15))
        if len(parts[-1]) < min_tail:
            prev_ms = sum(int(x.get("duration_ms") or 210_000) for x in parts[-2])
            tail_ms = sum(int(x.get("duration_ms") or 210_000) for x in parts[-1])
            fits_tracks = not max_tracks or (len(parts[-2]) + len(parts[-1]) <= max_tracks + 5)
            fits_dur = max_ms is None or (prev_ms + tail_ms <= max_ms + 3 * 60_000)
            if fits_tracks and fits_dur:
                parts[-2].extend(parts[-1])
            parts.pop()
    return parts


def _summarize_cluster(cluster_id: str, title: str, description: str, tracks: list[dict]) -> dict:
    tag_counter: Counter[str] = Counter()
    artist_counter: Counter[str] = Counter()
    bpms: list[float] = []
    years: list[int] = []
    total_duration_ms = 0

    for t in tracks:
        artist_counter[t["primary_artist"]] += 1
        for gl in {g.strip().lower() for g in (t.get("artist_tags") or []) + (t.get("track_tags") or []) + (t.get("artist_genres") or []) if g.strip()}:
            tag_counter[gl] += 1
        if t.get("bpm") and t["bpm"] > 0:
            bpms.append(float(t["bpm"]))
        if t.get("release_year"):
            years.append(int(t["release_year"]))
        total_duration_ms += int(t.get("duration_ms") or 210_000)

    return {
        "cluster_id": cluster_id,
        "title": title,
        "description": description,
        "track_count": len(tracks),
        "total_duration_ms": total_duration_ms,
        "top_tags": [tag for tag, _ in tag_counter.most_common(6)],
        "sample_artists": [a for a, _ in artist_counter.most_common(5)],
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


def _emit_cluster_with_limits(
    out_clusters: list[dict],
    cluster_id: str,
    title: str,
    description: str,
    tracks: list[dict],
    max_tracks: int | None,
    max_duration_minutes: int | None,
    limit_mode: str,
    min_cluster_size: int,
) -> None:
    parts = _apply_size_limits(tracks, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)
    if len(parts) <= 1:
        if parts:
            out_clusters.append(_summarize_cluster(cluster_id, title, description, parts[0]))
        return
    for idx, part in enumerate(parts, start=1):
        out_clusters.append(_summarize_cluster(f"{cluster_id}-p{idx}", f"{title} (cz. {idx})", description, part))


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
        return " • ".join(top[:2]) + (f" ({era})" if era else ""), f"Automatyczna grupa tematyczna: {', '.join(top)}"
    artists = Counter(t["primary_artist"] for t in tracks).most_common(2)
    return f"Klimat #{index + 1}: " + ", ".join(a for a, _ in artists), "Grupa utworów o zbliżonym profilu artystów i epoki"


def cluster_tracks(
    raw_tracks: list[dict],
    mode: str = "moods",
    num_clusters: int = 8,
    min_cluster_size: int = 8,
    split_large_buckets: bool = False,
    exclude_presets: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
    allow_overlap: bool = False,
    max_tracks: int | None = None,
    max_duration_minutes: int | None = None,
    limit_mode: str = "split",
) -> dict:
    """Cluster deduplicated tracks by vibes, genres, or auto TF-IDF."""
    duplicates_report = find_duplicates(raw_tracks)
    deduped_tracks = _dedupe_tracks(raw_tracks)
    tracks, excluded_tracks = filter_excluded_tracks(deduped_tracks, exclude_presets, exclude_keywords)

    base_meta = {
        "duplicates": duplicates_report,
        "total_unique_tracks": len(deduped_tracks),
        "filtered_tracks_count": len(tracks),
        "excluded_count": len(excluded_tracks),
        "skipped_small_count": 0,
        "available_tags": collect_available_tags(deduped_tracks),
        "excluded_tracks": [
            {"id": t["id"], "name": t["name"], "primary_artist": t["primary_artist"], "tags": (t.get("artist_tags") or t.get("artist_genres") or [])[:4]}
            for t in excluded_tracks[:150]
        ],
    }

    if not tracks:
        return {"clusters": [], **base_meta}

    token_lists = [_extract_track_tokens(t) for t in tracks]
    clusters: list[dict] = []
    skipped_small_ids: set[str] = set()

    if mode == "auto":
        tagged_pairs = [(t, toks) for t, toks in zip(tracks, token_lists) if _has_style_tokens(toks)]
        untagged = [t for t, toks in zip(tracks, token_lists) if not _has_style_tokens(toks)]
        leftover: list[dict] = []

        if tagged_pairs:
            t_list = [p[0] for p in tagged_pairs]
            tok_list = [p[1] for p in tagged_pairs]
            k = max(2, min(num_clusters, len(t_list)))
            assignments = _kmeans_tfidf(t_list, tok_list, k=k, allow_overlap=allow_overlap)
            grouped: dict[int, list[dict]] = defaultdict(list)
            for idx, cids in enumerate(assignments):
                for cid in cids:
                    grouped[cid].append(t_list[idx])

            valid_groups = []
            for grp in grouped.values():
                if len(grp) < min_cluster_size and len(grouped) > 1:
                    leftover.extend(grp)
                else:
                    valid_groups.append(grp)

            valid_groups.sort(key=len, reverse=True)
            for idx, grp in enumerate(valid_groups):
                title, desc = _auto_label_from_tokens(grp, idx)
                _emit_cluster_with_limits(clusters, f"auto-{idx + 1}", title, desc, grp, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)

        if len(untagged) >= min_cluster_size or not clusters:
            if untagged:
                _emit_cluster_with_limits(clusters, "untagged", "❔ Brak tagów / Do rozpoznania", "Utwory bez rozpoznanych tagów gatunkowych na Deezer/iTunes", untagged, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)
        else:
            leftover.extend(untagged)

        leftover = list({t["id"]: t for t in leftover}.values())
        if leftover:
            if len(leftover) >= min_cluster_size or not clusters:
                _emit_cluster_with_limits(clusters, "auto-misc", "🎲 Różne / Perełki poza schematem", "Utwory z niszowych gatunków", leftover, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)
            else:
                skipped_small_ids.update(t["id"] for t in leftover)
    else:
        is_vibe_mode = mode == "vibes"
        active_buckets = VIBE_BUCKETS if is_vibe_mode else MOOD_BUCKETS
        buckets_scored: dict[str, list[tuple[float, dict]]] = defaultdict(list)
        misc_tagged: list[dict] = []
        misc_untagged: list[dict] = []

        for t, toks in zip(tracks, token_lists):
            scores = sorted(((b.key, _score_mood_bucket(t, toks, b, vibe_mode=is_vibe_mode)) for b in active_buckets), key=lambda x: x[1], reverse=True)
            best_key, best_score = scores[0]
            if best_score >= 2.0:
                buckets_scored[best_key].append((best_score, t))
                if allow_overlap:
                    extra = 0
                    for sec_key, sec_score in scores[1:]:
                        if sec_score >= 2.2 and (sec_score >= 3.0 or sec_score >= best_score * 0.65):
                            buckets_scored[sec_key].append((sec_score, t))
                            extra += 1
                            if extra >= 2:
                                break
            elif _has_style_tokens(toks):
                misc_tagged.append(t)
            else:
                misc_untagged.append(t)

        for b in active_buckets:
            scored_items = buckets_scored.get(b.key, [])
            if not scored_items:
                continue
            scored_items.sort(key=lambda x: x[0], reverse=True)
            grp, seen_b = [], set()
            for _, item in scored_items:
                if item["id"] not in seen_b:
                    seen_b.add(item["id"])
                    grp.append(item)
            if len(grp) < min_cluster_size and len(tracks) >= min_cluster_size * 2:
                misc_tagged.extend(grp)
                continue
            _emit_cluster_with_limits(clusters, b.key, b.title, b.description, grp, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)

        misc_tagged = list({t["id"]: t for t in misc_tagged}.values())
        misc_untagged = list({t["id"]: t for t in misc_untagged}.values())

        small_pool: list[dict] = []
        if len(misc_tagged) >= min_cluster_size:
            _emit_cluster_with_limits(clusters, "misc", "🎲 Inne gatunki (niszowe)", "Utwory z tagami spoza głównych kategorii", misc_tagged, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)
        else:
            small_pool.extend(misc_tagged)

        if len(misc_untagged) >= min_cluster_size:
            _emit_cluster_with_limits(clusters, "untagged", "❔ Brak tagów / Do rozpoznania", "Utwory bez rozpoznanych tagów gatunkowych na Deezer/iTunes", misc_untagged, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)
        else:
            small_pool.extend(misc_untagged)

        small_pool = list({t["id"]: t for t in small_pool}.values())
        if small_pool:
            if len(small_pool) >= min_cluster_size or not clusters:
                _emit_cluster_with_limits(clusters, "misc-pool", "🎲 Pozostałe / Różne", "Połączone utwory z drobnych grup poniżej minimalnego progu", small_pool, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)
            else:
                skipped_small_ids.update(t["id"] for t in small_pool)

    clusters.sort(key=lambda c: c["track_count"], reverse=True)
    base_meta["skipped_small_count"] = len(skipped_small_ids)
    return {"clusters": clusters, **base_meta}