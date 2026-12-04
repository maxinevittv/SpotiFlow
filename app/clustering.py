"""Thematic & mood clustering, multi-vibe overlap, playlist size limits, and exclusion filtering."""

from __future__ import annotations

import math
import random
import re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass

from app.enrichment import clean_track_title
from app.mood import MoodProfile, estimate_mood

_POLISH_CHARS_RE = re.compile(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]")
_JAPANESE_CHARS_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff]")
_CJK_CHARS_RE = re.compile(r"[\u4e00-\u9fff]")

_CLASSICAL_TITLE_RE = re.compile(
    r"\b(?:symphony|concerto|sonata|nocturne|overture|requiem|philharmonic|orchestra|chamber music|etude|opus|op\.\s*\d+|bwv\s*\d+|kv\s*\d+)\b",
    re.IGNORECASE,
)
_OST_TITLE_RE = re.compile(
    r"(?:\bost\b|\bsoundtrack\b|\boriginal score\b|\bmain theme\b|\bfilm score\b|\bgame soundtrack\b)",
    re.IGNORECASE,
)
# Klasyka właściwa: kompozytorzy epoki klasycznej i neoklasyka (fortepian, kameralistyka).
_CLASSICAL_COMPOSERS: tuple[str, ...] = (
    "chopin", "mozart", "beethoven", "johann sebastian bach", "j.s. bach", "vivaldi",
    "tchaikovsky", "debussy", "rachmaninoff", "ravel", "liszt", "schubert", "schumann",
    "brahms", "mahler", "handel", "haydn", "verdi", "puccini", "prokofiev", "shostakovich",
    "erik satie", "ludovico einaudi", "max richter", "olafur arnalds", "yiruma",
)
# Ścieżki dźwiękowe z gier i filmów zachodnich — osobno od klasyki.
_OST_COMPOSERS: tuple[str, ...] = (
    "nobuo uematsu", "koji kondo", "yoko shimomura", "keiichi okabe", "masayoshi soken",
    "jeremy soule", "toby fox", "hans zimmer", "john williams", "howard shore", "ramin djawadi",
)
# Kompozytorzy muzyki z anime (w tym filmów Ghibli) — ich OST ma trafiać do japońskich, nie do OST.
_ANIME_COMPOSERS: tuple[str, ...] = (
    "joe hisaishi", "hiroyuki sawano", "yuki kajiura", "yoko kanno", "kenji kawai",
    "shiro sagisu", "taku iwasaki", "michiru oshima", "yasuharu takanashi", "kohei tanaka",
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


# Tokeny pomocnicze (nie opisują stylu): epoka, tempo, artysta, nastrój, cechy audio
_NON_STYLE_PREFIXES = ("era_", "tempo_", "artist:", "mood_", "feat_")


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
            "metal alternatywny", "metal progresywny", "metal symfoniczny",
            "gotycki metal", "średniowieczny metal", "melodyjny death metal",
            "groove metal", "stoner metal", "sludge metal", "drone metal",
            "speed metal", "glam metal", "rap metal", "mathcore", "trap metal",
        ),
    ),
    ExclusionPreset(
        key="classical",
        label="🎻 Klasyka & Orkiestra (symfonie, fortepian, opera)",
        keywords=(
            "classical", "orchestral", "symphony", "opera", "baroque", "neoclassical",
            "contemporary classical", "modern classical", "classical crossover",
            "chamber music", "solo piano",
            "muzyka klasyczna", "współczesna muzyka klasyczna", "neoklasycyzm",
            "minimalizm", "crossover muzyki klasycznej",
        ),
    ),
    ExclusionPreset(
        key="game_ost",
        label="🎮 OST z Gier & Filmów",
        keywords=(
            "soundtrack", "soundtracks", "films/games", "films", "games", "video game",
            "video game music", "vgm", "score", "cinematic", "ost", "film score",
            "game music", "ścieżka dźwiękowa", "ścieżki dźwiękowe",
        ),
    ),
    ExclusionPreset(
        key="japanese",
        label="🇯🇵 Japońskie / Anime / Azja",
        keywords=(
            "japanese", "j-pop", "jpop", "j-rock", "jrock", "anime",
            "vocaloid", "city pop", "shibuya-kei", "asian music", "asian",
            "k-pop", "kpop", "c-pop", "visual kei", "kayokyoku", "kayōkyoku", "enka",
            "japońskie", "japońskie indie", "japoński",
            "tajski hip-hop", "tajski pop", "tajski trap", "t-pop", "luk thung", "tajwański pop",
        ),
    ),
    ExclusionPreset(
        key="singer_songwriter",
        label="🪕 Singer-Songwriter / Folk / Akustyczne",
        keywords=(
            "singer-songwriter", "singer/songwriter", "singer & songwriter",
            "songwriter", "folk", "indie folk", "acoustic", "americana", "country",
            "wokaliści i autorzy piosenek", "akustyczny pop", "tradycyjny folk",
            "neofolk", "muzyka celtycka", "średniowiecze", "klasyki country",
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
            "eurodance", "italo disco", "italo dance", "hi-nrg", "ebm",
            "big room", "new rave", "electroclash", "dub techno",
        ),
    ),
    ExclusionPreset(
        key="hiphop",
        label="🎤 Hip-Hop / Rap / Trap",
        keywords=(
            "hip-hop", "hip hop", "rap", "trap", "drill", "grime", "boom bap",
            "emo rap", "west coast hip-hop", "norweski hip-hop", "francuski rap", "niemiecki hip-hop",
        ),
    ),
    ExclusionPreset(
        key="explicit",
        label="🔞 Wulgarne (explicit) — działa dla utworów z importu Exportify",
        keywords=(),  # obsługiwane osobno: flaga explicit z Exportify, nie słowa kluczowe
    ),
    ExclusionPreset(
        key="live_recordings",
        label="🎤 Nagrania koncertowe (Live / z publicznością)",
        keywords=("live", "live at", "live version", "remastered live"),
    ),
    ExclusionPreset(
        key="skits_spoken",
        label="🗣️ Skity / mówione wstawki bez muzyki",
        keywords=("skit", "spoken word", "dialogue", "interview"),
    ),
    ExclusionPreset(
        key="holiday_kids",
        label="🎄 Świąteczne / Dla dzieci",
        keywords=("christmas", "holiday", "xmas", "kids", "children", "lullaby", "boże narodzenie"),
    ),
)

_EXCLUSION_PRESET_MAP: dict[str, ExclusionPreset] = {p.key: p for p in EXCLUSION_PRESETS}
_EXCLUSION_PRESET_MAP["classical_ost"] = ExclusionPreset(
    "classical_ost", "Klasyka + OST",
    _EXCLUSION_PRESET_MAP["classical"].keywords + _EXCLUSION_PRESET_MAP["game_ost"].keywords,
)

MOOD_BUCKETS: tuple[MoodBucket, ...] = (
    MoodBucket("polish", "🇵🇱 Polski Klimat", "Polskie utwory — rap, rock, pop i alternatywa znad Wisły", ("polish", "polski", "polskie", "polska", "pl", "polish rap", "polish hip-hop", "polish rock", "disco polo")),
    MoodBucket("japanese", "🇯🇵 J-Pop / Anime & Azja", "Japońskie brzmienia, J-Pop, J-Rock, Anime, City Pop i muzyka azjatycka", ("japanese", "j-pop", "jpop", "j-rock", "jrock", "anime", "vocaloid", "city pop", "shibuya-kei", "asian music", "asian", "k-pop", "kpop", "c-pop", "visual kei", "kayokyoku", "kayōkyoku", "enka", "japońskie", "japońskie indie", "japoński", "tajski hip-hop", "tajski pop", "tajski trap", "t-pop", "luk thung", "tajwański pop")),
    MoodBucket("classical", "🎻 Klasyka & Orkiestra", "Muzyka klasyczna, orkiestrowa, neoklasyka i fortepian", ("classical", "orchestral", "symphony", "opera", "baroque", "neoclassical", "contemporary classical", "modern classical", "chamber music", "solo piano", "muzyka klasyczna", "współczesna muzyka klasyczna", "neoklasycyzm", "minimalizm", "crossover muzyki klasycznej")),
    MoodBucket("game_ost", "🎮 OST z Gier & Filmów", "Ścieżki dźwiękowe z gier i filmów (muzyka z anime trafia do japońskich)", ("soundtrack", "soundtracks", "films/games", "films", "games", "video game", "video game music", "vgm", "score", "cinematic", "ost", "film score", "game music", "ścieżka dźwiękowa", "ścieżki dźwiękowe")),
    MoodBucket("singer_songwriter", "🪕 Singer-Songwriter, Folk & Akustycznie", "Utwory akustyczne, folkowe, poetyckie i singer-songwriter", ("singer-songwriter", "singer/songwriter", "singer & songwriter", "songwriter", "folk", "indie folk", "acoustic", "americana", "country", "chanson", "unplugged", "folktronica", "wokaliści i autorzy piosenek", "akustyczny pop", "tradycyjny folk", "neofolk", "ambient folk", "anti-folk", "folk-pop", "muzyka celtycka", "średniowiecze", "klasyki country", "muzyka tradycyjna", "szanty", "bluegrass")),
    MoodBucket("metal", "🤘 Metal & Ciężkie Brzmienia", "Metal, metalcore, death, black, thrash i ciężkie gitarowe riffy", ("metal", "heavy metal", "death metal", "black metal", "thrash metal", "thrash", "metalcore", "deathcore", "nu metal", "doom metal", "power metal", "progressive metal", "symphonic metal", "djent", "grindcore", "hardcore", "screamo", "industrial metal", "sludge", "metal alternatywny", "metal progresywny", "metal symfoniczny", "gotycki metal", "średniowieczny metal", "melodyjny death metal", "groove metal", "stoner metal", "sludge metal", "drone metal", "speed metal", "glam metal", "rap metal", "mathcore", "trap metal")),
    MoodBucket("chill", "🌙 Nocny Chill / Ambient & Lo-Fi", "Spokojne, klimatyczne brzmienia na wieczór, skupienie i relaks", ("ambient", "chill", "chillout", "lo-fi", "lofi", "downtempo", "trip-hop", "trip hop", "chillstep", "sleep", "study", "melancholic", "sad", "dream pop", "shoegaze", "chillwave", "slowcore", "new age", "drone"), bpm_max=96.0),
    MoodBucket("electronic", "⚡ Elektronika / Energia & Klub", "Taneczne, energetyczne sety: house, techno, synthwave, EDM i trening", ("electro", "electronic", "techno", "house", "dance", "edm", "trance", "drum and bass", "dnb", "dubstep", "synthwave", "vaporwave", "club", "deep house", "organic house", "tropical house", "electronica", "idm", "hardstyle", "gym", "workout", "party", "eurodance", "italo disco", "italo dance", "hi-nrg", "big room", "new rave", "electroclash", "ebm", "witch house", "dub techno", "hyperpop", "phonk", "drift phonk"), bpm_min=124.0),
    MoodBucket("hiphop", "🎤 Hip-Hop / Rap & Trap", "Bity, rap, trap i miejski groove", ("hip-hop", "hip hop", "rap", "trap", "drill", "grime", "boom bap", "rap/hip hop", "emo rap", "west coast hip-hop", "norweski hip-hop", "francuski rap", "niemiecki hip-hop")),
    MoodBucket("rock", "🎸 Rock / Alternatywa & Indie", "Gitary, alternatywa, indie rock, punk i post-punk", ("rock", "indie", "alternative", "punk", "grunge", "post-punk", "hard rock", "classic rock", "indie rock", "emo", "garage", "britpop", "rock alternatywny", "rock klasyczny", "rock progresywny", "rock psychodeliczny", "post-grunge", "post-rock", "garage rock", "gotycki rock", "cold wave", "darkwave", "nowa fala", "art rock", "yacht rock", "soft rock", "glam rock", "pop punk", "skate punk", "hardcore punk", "riot grrrl", "queercore", "midwest emo", "lofi indie", "jangle pop", "folk rock", "celtycki rock")),
    MoodBucket("groove", "🎷 Soul / R&B / Funk & Jazz", "Ciepły groove, soul, funk, jazz i współczesne R&B", ("soul", "r&b", "rnb", "funk", "disco", "jazz", "neo-soul", "blues", "motown", "klasyczny soul", "retro soul", "philly soul", "northern soul", "quiet storm", "nu jazz", "electro swing", "swing", "afrobeats", "afrobeat", "afro r&b", "afro soul", "reggae", "roots reggae", "dub", "ska")),
    MoodBucket("pop", "🎹 Pop & Lekkie Brzmienia", "Wpadające w ucho melodie, synth-pop, indie pop i mainstream", ("pop", "synthpop", "electropop", "indie pop", "dance pop", "international pop", "art pop", "barokowy pop", "bedroom pop", "autorski pop", "soft pop", "power pop", "europop", "szwedzki pop", "norweski pop", "fiński pop", "francuski pop", "francuski indie pop", "latynoski pop", "nederpop")),
    MoodBucket("retro", "🕰️ Klasyki & Retro (<2005)", "Starsze kawałki i ponadczasowe klasyki sprzed 2005 roku", ("80s", "90s", "70s", "60s", "oldies", "classic")),
)

VIBE_BUCKETS: tuple[MoodBucket, ...] = (
    MoodBucket("late_night_chill", "🌙 Późna noc / Chill & Melancholia", "Spokojne, nocne i klimatyczne kawałki niezależnie od gatunku", ("mood_chill", "ambient", "chill", "chillout", "lo-fi", "lofi", "downtempo", "trip-hop", "trip hop", "chillstep", "sleep", "study", "melancholic", "sad", "dream pop", "shoegaze", "chillwave", "slowcore", "new age", "singer-songwriter", "singer/songwriter", "singer & songwriter", "folk", "indie folk", "acoustic", "neo-soul", "soul", "r&b", "rnb", "jazz", "quiet storm", "bedroom pop", "lofi indie"), bpm_max=104.0),
    MoodBucket("high_energy", "⚡ Adrenalina / 130+ BPM & Trening", "Szybkie, pompujące utwory: elektronika, trap, dnb, techno i mocne uderzenie", ("mood_hype", "techno", "house", "edm", "trance", "drum and bass", "dnb", "dubstep", "hardstyle", "club", "gym", "workout", "party", "trap", "drill", "electronic", "electro", "dance", "big room", "eurodance", "hi-nrg", "new rave", "hyperpop"), bpm_min=130.0),
    MoodBucket("dark_villain", "😈 Mrok / Villain Arc & Ciężki Klimat", "Mroczne, intensywne i zbuntowane brzmienia: metal, post-punk, darkwave, phonk, ciężki rap", ("metal", "heavy metal", "death metal", "black metal", "thrash", "metalcore", "deathcore", "nu metal", "industrial", "post-punk", "punk", "grunge", "emo", "darkwave", "cold wave", "deathrock", "gotycki rock", "gotycki metal", "gotyk południowy", "witch house", "ebm", "phonk", "drift phonk", "grime", "hardcore", "hard rock", "metal alternatywny", "metal symfoniczny", "średniowieczny metal", "neofolk", "trap metal")),
    MoodBucket("night_drive_groove", "🌆 Miejski Groove / Flow & Nocna Jazda", "Średnie tempo, dobry bit i płynący groove na spacer, do auta albo w trasę", ("hip-hop", "hip hop", "rap", "rap/hip hop", "boom bap", "west coast hip-hop", "norweski hip-hop", "francuski rap", "niemiecki hip-hop", "synthwave", "vaporwave", "deep house", "organic house", "city pop", "r&b", "rnb")),
    MoodBucket("serotonin_boost", "☀️ Serotonina / Lekki Vibe & Taniec", "Melodijne, wpadające w ucho i podnoszące energię brzmienia pop, indie pop i disco", ("pop", "synthpop", "electropop", "indie pop", "dance pop", "disco", "k-pop", "kpop", "international pop", "art pop", "barokowy pop", "autorski pop", "soft pop", "szwedzki pop", "norweski pop", "francuski pop", "nederpop")),
    MoodBucket("dance_club_disco", "🕺 Parkiet / House, Dance & Disco", "Taneczny puls, club, nu-disco, italo disco i parkietowe bity", ("house", "deep house", "tropical house", "dance", "disco", "nu-disco", "italo disco", "italo dance", "club", "electropop", "eurodance", "electroclash", "dance alternatywny"), bpm_min=114.0),
    MoodBucket("acoustic_daylight", "☕ Akustycznie / Indie Folk & Spokój", "Ciepłe gitary akustyczne, folk, celtyckie brzmienia i singer-songwriter na dzień", ("singer-songwriter", "singer/songwriter", "singer & songwriter", "wokaliści i autorzy piosenek", "akustyczny pop", "folk", "indie folk", "tradycyjny folk", "folk-pop", "anti-folk", "acoustic", "americana", "country", "klasyki country", "chanson", "unplugged", "muzyka celtycka", "średniowiecze", "bluegrass", "szanty")),
    MoodBucket("soul_funk_jazz", "🎷 Soul / Funk & Jazz Groove", "Ciepły groove, jazzowe akordy, neo-soul, funk i reggae/dub", ("soul", "klasyczny soul", "retro soul", "philly soul", "northern soul", "neo-soul", "funk", "jazz", "nu jazz", "blues", "motown", "bossa nova", "electro swing", "swing", "reggae", "roots reggae", "dub", "ska", "afrobeats", "afrobeat")),
    MoodBucket("indie_guitars", "🎸 Gitary / Alternatywa & Indie", "Gitarowa alternatywa, indie rock, britpop, grunge i klasyczny rock", ("rock", "indie", "alternative", "indie rock", "classic rock", "garage", "garage rock", "britpop", "rock alternatywny", "rock klasyczny", "rock progresywny", "rock psychodeliczny", "post-grunge", "art rock", "yacht rock", "soft rock", "jangle pop", "riot grrrl", "pop punk", "folk rock", "celtycki rock")),
    MoodBucket("shibuya_jpop", "🇯🇵 Shibuya / J-Pop & Anime", "Japońskie brzmienia: J-Pop, J-Rock, Anime, City Pop i muzyka z Japonii", ("japanese", "j-pop", "jpop", "j-rock", "jrock", "anime", "vocaloid", "city pop", "shibuya-kei", "asian music", "asian", "kayokyoku", "kayōkyoku", "enka", "visual kei", "japońskie", "japońskie indie", "japoński", "tajski hip-hop", "tajski pop", "tajski trap", "t-pop", "luk thung", "tajwański pop")),
    MoodBucket("polish_vibe", "🇵🇱 Polski Klimat", "Polska muzyka znad Wisły — bezsenne spacery, rap, alternatywa i pop", ("polish", "polski", "polskie", "polska", "pl", "polish rap", "polish hip-hop", "polish rock")),
    MoodBucket("classical", "🎻 Klasyka & Orkiestra", "Muzyka klasyczna, orkiestrowa, neoklasyka i fortepian", ("classical", "orchestral", "symphony", "opera", "baroque", "neoclassical", "contemporary classical", "modern classical", "chamber music", "solo piano", "muzyka klasyczna", "współczesna muzyka klasyczna", "neoklasycyzm", "minimalizm", "crossover muzyki klasycznej")),
    MoodBucket("game_ost", "🎮 OST z Gier & Filmów", "Ścieżki dźwiękowe z gier i filmów (muzyka z anime trafia do japońskich)", ("soundtrack", "soundtracks", "films/games", "films", "games", "video game", "video game music", "vgm", "score", "cinematic", "ost", "film score", "game music", "ścieżka dźwiękowa", "ścieżki dźwiękowe")),
    MoodBucket("retro_nostalgia", "🕰️ Nostalgia & Retro (<2005)", "Ponadczasowe starsze kawałki sprzed 2005 roku", ("80s", "90s", "70s", "60s", "oldies", "classic")),
)


def list_exclusion_presets() -> list[dict]:
    return [{"key": p.key, "label": p.label} for p in EXCLUSION_PRESETS]

def list_buckets() -> dict[str, list[dict]]:
    return {
        "vibes": [{"key": b.key, "title": b.title} for b in VIBE_BUCKETS],
        "moods": [{"key": b.key, "title": b.title} for b in MOOD_BUCKETS],
    }

def _exclusion_haystack(track: dict, tokens: list[str]) -> str:
    haystack_parts = [
        *(g.strip().lower() for g in (track.get("artist_genres") or [])),
        *(t.strip().lower() for t in (track.get("artist_tags") or [])),
        *(t.strip().lower() for t in (track.get("track_tags") or [])),
        (track.get("deezer_genre") or "").strip().lower(),
        *(t for t in tokens if not t.startswith(_NON_STYLE_PREFIXES)),
    ]
    if "anime" in tokens:  # OST z anime liczy się jako japońskie, nie jako klasyka/OST
        haystack_parts = [p for p in haystack_parts if p not in _OST_CLASSICAL_TOKENS]
    return " | ".join(p for p in haystack_parts if p)


def _build_labeled_exclusion_patterns(
    exclude_presets: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
) -> list[tuple[str, re.Pattern[str]]]:
    seen: set[str] = set()
    out: list[tuple[str, re.Pattern[str]]] = []
    for key in exclude_presets or []:
        preset = _EXCLUSION_PRESET_MAP.get(key.strip().lower())
        if not preset:
            continue
        for kw in preset.keywords:
            kl = kw.strip().lower()
            if kl and kl not in seen:
                seen.add(kl)
                out.append((preset.key, re.compile(r"(?<!\w)" + re.escape(kl) + r"(?!\w)")))
    for kw in exclude_keywords or []:
        kl = kw.strip().lower()
        if kl and kl not in seen:
            seen.add(kl)
            out.append((kl, re.compile(r"(?<!\w)" + re.escape(kl) + r"(?!\w)")))
    return out


def build_exclusion_patterns(
    exclude_presets: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
) -> list[re.Pattern[str]]:
    return [pat for _, pat in _build_labeled_exclusion_patterns(exclude_presets, exclude_keywords)]


def is_track_excluded(track: dict, patterns: list[re.Pattern[str]], tokens: list[str] | None = None) -> bool:
    if not patterns:
        return False
    toks = tokens if tokens is not None else _extract_track_tokens(track)
    haystack = _exclusion_haystack(track, toks)
    return bool(haystack) and any(pat.search(haystack) for pat in patterns)


def _match_exclusion_reason(
    track: dict,
    labeled_patterns: list[tuple[str, re.Pattern[str]]],
    drop_explicit: bool,
    drop_live: bool,
    drop_spoken: bool,
    tokens: list[str] | None = None,
) -> str | None:
    if drop_explicit and bool(track.get("ex_explicit")):
        return "Wykluczony: wulgarny (explicit)"
    if drop_live and (track.get("af_liveness") or 0) >= 0.8:
        return "Wykluczony: nagranie koncertowe (live)"
    if drop_spoken and (track.get("af_speechiness") or 0) >= 0.66 and (track.get("af_instrumentalness") or 0) < 0.5:
        return "Wykluczony: skit / mowa"
    if not labeled_patterns:
        return None
    toks = tokens if tokens is not None else _extract_track_tokens(track)
    haystack = _exclusion_haystack(track, toks)
    if not haystack:
        return None
    for label, pat in labeled_patterns:
        m = pat.search(haystack)
        if m:
            matched = m.group(0)
            if label == matched.lower():
                return f"Wykluczony: „{matched}”"
            return f"Wykluczony: {label} ({matched})"
    return None


def _filter_excluded_with_reasons(
    tracks: list[dict],
    exclude_presets: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
) -> tuple[list[dict], list[tuple[dict, str]]]:
    labeled_patterns = _build_labeled_exclusion_patterns(exclude_presets, exclude_keywords)
    chosen = {str(k).strip().lower() for k in (exclude_presets or [])}
    drop_explicit = "explicit" in chosen
    drop_live = "live_recordings" in chosen
    drop_spoken = "skits_spoken" in chosen
    if not labeled_patterns and not (drop_explicit or drop_live or drop_spoken):
        return tracks, []
    kept: list[dict] = []
    excluded: list[tuple[dict, str]] = []
    for t in tracks:
        reason = _match_exclusion_reason(t, labeled_patterns, drop_explicit, drop_live, drop_spoken)
        if reason is not None:
            excluded.append((t, reason))
        else:
            kept.append(t)
    return kept, excluded


def filter_excluded_tracks(
    tracks: list[dict],
    exclude_presets: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
) -> tuple[list[dict], list[dict]]:
    kept, excluded = _filter_excluded_with_reasons(tracks, exclude_presets, exclude_keywords)
    return kept, [t for t, _ in excluded]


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


# Wytwórnia płytowa mówi sporo o stylu (np. Nuclear Blast = metal). Fragment nazwy -> tokeny.
_LABEL_HINTS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("nuclear blast", "century media", "metal blade", "season of mist", "napalm records", "earache",
      "relapse records", "prosthetic", "sumerian", "spinefarm", "roadrunner", "candlelight", "peaceville",
      "osmose", "svart records", "afm records", "frontiers"), ("metal",)),
    (("aniplex", "lantis", "pony canyon", "flying dog", "sacra music", "king amusement",
      "avex", "victor entertainment", "toy's factory", "nippon columbia", "universal music japan",
      "warner music japan", "sony music entertainment (japan)", "sony music labels inc", "ariola japan",
      "emi records japan", "geneon", "bandai namco", "kadokawa", "starchild", "up-front", "stardust"), ("japanese",)),
    (("deutsche grammophon", "decca classics", "sony classical", "harmonia mundi", "erased tapes",
      "hyperion", "chandos", "naxos", "warner classics", "universal music classics", "bis records",
      "naïve", "alpha classics", "pentatone"), ("classical",)),
    (("milan records", "waxwork", "lakeshore records", "varèse sarabande", "varese sarabande",
      "sumthing else", "walt disney records", "mondo", "invada records", "sony classical soundtrack",
      "silva screen", "backlot music"), ("soundtrack",)),
    (("kayax", "agora", "mystic production", "sp records", "universal music polska", "magic records",
      "warner music poland", "sony music entertainment poland", "pomaton", "karrot kommando", "asfalt records",
      "szpalerowe"), ("polish",)),
    (("mad decent", "monstercat", "ninja tune", "warp records", "anjunabeats", "armada music", "spinnin",
      "ultra records", "ministry of sound", "defected", "toolroom", "kompakt", "drumcode"), ("electronic",)),
)


def _audio_and_label_tokens(track: dict) -> list[str]:
    """Tokeny z danych Exportify: cechy audio, wytwórnia, popularność. Wszystko opcjonalne."""
    out: list[str] = []

    def f(key: str) -> float | None:
        v = track.get(key)
        try:
            return None if v is None else float(v)
        except (TypeError, ValueError):
            return None

    acoustic, instr, speech = f("af_acousticness"), f("af_instrumentalness"), f("af_speechiness")
    dance, live, loud = f("af_danceability"), f("af_liveness"), f("af_loudness")
    energy = f("af_energy")
    mode, popularity = track.get("af_mode"), f("ex_popularity")

    if acoustic is not None and acoustic >= 0.75:
        out.append("acoustic")
    if instr is not None and instr >= 0.6:
        out.append("instrumental")
    # nuty bez wokalu, w pełni akustyczne, spokojne i ciche — to klasyka/neoklasyka, a nie lo-fi
    if (
        instr is not None and instr >= 0.7 and acoustic is not None and acoustic >= 0.85
        and (energy is None or energy < 0.5) and (loud is None or loud < -14)
    ):
        out.append("classical")
    if speech is not None and speech >= 0.3:
        out.append("rap")  # dużo mówionego/rapowanego słowa; sam gatunek artysty bywa mylący
    if dance is not None:
        out.append("feat_dance_high" if dance >= 0.7 else ("feat_dance_low" if dance < 0.35 else "feat_dance_mid"))
    if loud is not None:
        out.append("feat_loud_high" if loud >= -6 else ("feat_loud_low" if loud < -16 else "feat_loud_mid"))
    if live is not None and live >= 0.8:
        out.append("feat_live")
    if mode in (0, 1):
        out.append("feat_minor" if int(mode) == 0 else "feat_major")
    if popularity is not None:
        out.append("feat_niche" if popularity < 20 else ("feat_hit" if popularity >= 70 else "feat_mid_pop"))
    if track.get("ex_explicit"):
        out.append("feat_explicit")
    ts = track.get("af_time_signature")
    if ts in (3, 5, 6, 7):
        out.append(f"feat_meter_{int(ts)}")

    label = str(track.get("ex_label") or "").strip().lower()
    if label:
        for needles, tokens in _LABEL_HINTS:
            if any(n in label for n in needles):
                out.extend(tokens)
                break
    return out


def _audio_adjustment(bucket_key: str, track: dict) -> float:
    """Korekta kubełka na podstawie cech audio (taneczność, akustyczność, mowa)."""
    def f(key: str) -> float | None:
        v = track.get(key)
        try:
            return None if v is None else float(v)
        except (TypeError, ValueError):
            return None

    dance, acoustic, speech = f("af_danceability"), f("af_acousticness"), f("af_speechiness")
    adj = 0.0
    if bucket_key in ("dance_club_disco", "serotonin_boost", "electronic", "high_energy", "pop") and dance is not None:
        if dance >= 0.7:
            adj += 1.5
        elif dance < 0.35:
            adj -= 1.5
    if bucket_key in ("singer_songwriter", "acoustic_daylight", "late_night_chill", "chill") and acoustic is not None:
        if acoustic >= 0.6:
            adj += 1.5
        elif acoustic < 0.08 and bucket_key in ("singer_songwriter", "acoustic_daylight"):
            adj -= 1.5
    if bucket_key in ("hiphop", "night_drive_groove") and speech is not None and speech >= 0.25:
        adj += 2.0
    return adj


def _extract_track_tokens(track: dict) -> list[str]:
    tokens: list[str] = []
    genres = list(track.get("artist_genres") or [])
    # Gatunek albumu dokładamy tylko, gdy niesie nową informację — inaczej ten sam gatunek
    # (artysta + album) liczyłby się podwójnie i zawyżał punkty kubełka.
    album_genre = (track.get("deezer_genre") or "").strip()
    if album_genre and album_genre.lower() not in {g.strip().lower() for g in genres}:
        genres.append(album_genre)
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
    if artist and any(comp in artist for comp in _OST_COMPOSERS):
        tokens.extend(["soundtrack", "soundtrack"])
    if _CHILL_TITLE_RE.search(title_album):
        tokens.append("mood_chill")
    if _HYPE_TITLE_RE.search(title_album):
        tokens.append("mood_hype")

    # Nastrój na poziomie utworu (ocena LLM z cache albo heurystyki) — dla trybu auto/TF-IDF
    mood = estimate_mood(track)
    if mood.valence is not None:
        if mood.valence <= 0.4:
            tokens.extend(["mood_sad", "mood_sad"])
        elif mood.valence >= 0.65:
            tokens.extend(["mood_happy", "mood_happy"])
    for mood_tag in track.get("mood_tags") or []:
        tokens.append(f"mood_{mood_tag}")

    tokens.extend(_audio_and_label_tokens(track))

    return _route_anime_ost(tokens, artist)


_OST_CLASSICAL_TOKENS: frozenset[str] = frozenset(
    kw for b in MOOD_BUCKETS if b.key in ("classical", "game_ost") for kw in b.keywords
) | {"anime ost", "anime soundtrack"}


def _route_anime_ost(tokens: list[str], artist: str) -> list[str]:
    """Muzyka z anime (OST, openingi, kompozytorzy anime) ma lądować tylko w japońskich.

    Gdy utwór jest oznaczony jako anime albo napisał go kompozytor anime, usuwamy sygnały
    „klasyka/OST" i dokładamy sygnały „japanese" — wtedy nie wygra kubełek OST ani klasyki."""
    is_anime = any("anime" in t for t in tokens if not t.startswith(("artist:", "mood_"))) or (
        bool(artist) and any(c in artist for c in _ANIME_COMPOSERS)
    )
    if not is_anime:
        return tokens
    kept = [t for t in tokens if t not in _OST_CLASSICAL_TOKENS]
    kept.extend(["japanese", "japanese", "japanese", "anime"])
    return kept


def _has_style_tokens(tokens: list[str]) -> bool:
    return any(not t.startswith(_NON_STYLE_PREFIXES) for t in tokens)


# Rola kubełka względem nastroju utworu. Gatunek artysty mówi tylko „jaki to wykonawca",
# a nie „jaki jest ten utwór" — stąd korekta oparta na valence/energy konkretnego utworu.
_MOOD_ROLE: dict[str, str] = {
    "serotonin_boost": "light",
    "pop": "light",
    "late_night_chill": "calm",
    "chill": "calm",
    "high_energy": "energetic",
    "electronic": "energetic",
    "dark_villain": "dark",
}


def _mood_adjustment(bucket_key: str, mood: MoodProfile) -> float:
    role = _MOOD_ROLE.get(bucket_key)
    if role is None:
        return 0.0
    v, e = mood.valence, mood.energy
    adj = 0.0
    if role == "light":  # pogodne, taneczne: smutne i bardzo wolne utwory tu nie pasują
        if v is not None:
            if v < 0.35:
                adj -= 6.0
            elif v < 0.5:
                adj -= 2.5
            elif v >= 0.65:
                adj += 2.0
        if e is not None and e < 0.35:
            adj -= 2.0
    elif role == "calm":  # nocny chill i melancholia: smutne i spokojne utwory pasują
        if v is not None:
            if v < 0.4:
                adj += 4.0
            elif v < 0.5:
                adj += 1.0
        if e is not None:
            if e < 0.35:
                adj += 2.0
            elif e > 0.7:
                adj -= 2.0
    elif role == "energetic":
        if e is not None:
            if e >= 0.7:
                adj += 2.0
            elif e < 0.4:
                adj -= 3.0
    elif role == "dark":  # mrocznie i intensywnie
        if v is not None and v < 0.35 and (e is None or e >= 0.55):
            adj += 3.0
    return adj


def _score_mood_bucket(
    track: dict,
    tokens: list[str],
    bucket: MoodBucket,
    vibe_mode: bool = False,
    mood: MoodProfile | None = None,
) -> float:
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
    if mood is not None:
        score += _mood_adjustment(bucket.key, mood)
    score += _audio_adjustment(bucket.key, track)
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
            mult = 0.25 if (has_style and tok.startswith(("era_", "tempo_", "feat_"))) else 1.0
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


_ALL_BUCKET_KEYS: frozenset[str] = frozenset(b.key for b in MOOD_BUCKETS + VIBE_BUCKETS)
_PART_SUFFIX_RE = re.compile(r"-p\d+$")


def bucket_key_of(cluster_id: str) -> str | None:
    """Klucz kubełka nastroju dla id grupy (bez sufiksu „-p2"); None dla grup auto/„różne"."""
    base = _PART_SUFFIX_RE.sub("", cluster_id)
    return base if base in _ALL_BUCKET_KEYS else None


def _separate_same_artist(tracks: list[dict]) -> list[dict]:
    """Rozsuwa sąsiadujące utwory tego samego artysty, o ile da się to zrobić w pobliżu."""
    out = list(tracks)

    def artist(t: dict) -> str:
        return (t.get("primary_artist") or "").lower()

    for i in range(1, len(out)):
        if artist(out[i]) != artist(out[i - 1]):
            continue
        for j in range(i + 1, min(len(out), i + 12)):
            if artist(out[j]) != artist(out[i - 1]):
                out[i], out[j] = out[j], out[i]
                break
    return out


def _flow_order(tracks: list[dict]) -> list[dict]:
    """Układa utwory „falą": od spokojniejszych, przez szczyt energii, do wyciszenia na końcu.

    Gdy żaden utwór nie ma oceny energii, kolejność zostaje bez zmian."""
    if len(tracks) < 4:
        return tracks
    energies = [estimate_mood(t).energy for t in tracks]
    if all(e is None for e in energies):
        return tracks
    ranked = sorted(range(len(tracks)), key=lambda i: (0.5 if energies[i] is None else energies[i], i))
    rising = ranked[0::2]
    falling = ranked[1::2][::-1]
    return _separate_same_artist([tracks[i] for i in rising + falling])


def _all_genres(t: dict, limit: int = 20) -> list[str]:
    """Wszystkie znane gatunki/tagi utworu (Exportify, artysta, album) bez powtórzeń."""
    seen: dict[str, None] = {}
    for key in ("track_tags", "artist_tags", "artist_genres"):
        for g in t.get(key) or []:
            g = str(g).strip()
            if g:
                seen.setdefault(g.lower(), None)
    dz = str(t.get("deezer_genre") or "").strip()
    if dz:
        seen.setdefault(dz.lower(), None)
    return list(seen)[:limit]


def _avg_field(tracks: list[dict], key: str, ndigits: int) -> float | int | None:
    vals = [float(t[key]) for t in tracks if t.get(key) is not None]
    if not vals:
        return None
    avg = sum(vals) / len(vals)
    return round(avg) if ndigits == 0 else round(avg, ndigits)


def _summarize_cluster(cluster_id: str, title: str, description: str, tracks: list[dict]) -> dict:
    tracks = _flow_order(tracks)
    moods = [estimate_mood(t) for t in tracks]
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
        "bucket_key": bucket_key_of(cluster_id),
        "title": title,
        "description": description,
        "track_count": len(tracks),
        "total_duration_ms": total_duration_ms,
        "top_tags": [tag for tag, _ in tag_counter.most_common(6)],
        "sample_artists": [a for a, _ in artist_counter.most_common(5)],
        "bpm_min": round(min(bpms)) if bpms else None,
        "bpm_max": round(max(bpms)) if bpms else None,
        "bpm_avg": round(sum(bpms) / len(bpms)) if bpms else None,
        "popularity_avg": _avg_field(tracks, "ex_popularity", 0),
        "danceability_avg": _avg_field(tracks, "af_danceability", 2),
        "acousticness_avg": _avg_field(tracks, "af_acousticness", 2),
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
                "valence": None if m.valence is None else round(m.valence, 2),
                "energy": None if m.energy is None else round(m.energy, 2),
                "mood_source": m.source,
                "mood_tags": (t.get("mood_tags") or [])[:3],
                "popularity": t.get("ex_popularity"),
                # Pełne dane do eksportu CSV (Exportify + nasze oceny)
                "isrc": t.get("isrc"),
                "genres_all": _all_genres(t),
                "spotify_valence": t.get("af_valence"),
                "spotify_energy": t.get("af_energy"),
                "danceability": t.get("af_danceability"),
                "acousticness": t.get("af_acousticness"),
                "instrumentalness": t.get("af_instrumentalness"),
                "speechiness": t.get("af_speechiness"),
                "liveness": t.get("af_liveness"),
                "loudness": t.get("af_loudness"),
                "key": t.get("af_key"),
                "mode": t.get("af_mode"),
                "time_signature": t.get("af_time_signature"),
                "explicit": t.get("ex_explicit"),
                "label": t.get("ex_label"),
            }
            for t, m in zip(tracks, moods)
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

_REJECTED_SORT_ORDER = {
    "low_score": 0,
    "small_cluster": 1,
    "no_data": 2,
    "ai_unassigned": 3,
    "trimmed": 4,
    "excluded": 5,
}


def _has_audio_features(track: dict) -> bool:
    return any(
        track.get(col) is not None
        for col in ("af_valence", "af_energy", "af_danceability", "af_acousticness")
    )


def _build_data_coverage(deduped_tracks: list[dict]) -> dict:
    total = len(deduped_tracks)
    with_audio = sum(1 for t in deduped_tracks if _has_audio_features(t))
    missing = [t for t in deduped_tracks if not _has_audio_features(t)]
    return {
        "total_unique": total,
        "with_audio": with_audio,
        "missing_audio": len(missing),
        "audio_pct": round(100.0 * with_audio / total, 1) if total else 0.0,
        "missing_audio_tracks": [
            {
                "id": t["id"],
                "uri": t["uri"],
                "name": t["name"],
                "primary_artist": t["primary_artist"],
                "album_name": t.get("album_name", ""),
                "source_playlists": t.get("source_playlists", []),
            }
            for t in missing
        ],
    }


def _make_rejected_entry(
    track: dict,
    reason_code: str,
    reason_label: str,
    best_score: float | None = None,
    top_candidates: list[dict] | None = None,
) -> dict:
    return {
        "id": track["id"],
        "uri": track["uri"],
        "name": track["name"],
        "artists": track.get("artists") or [track.get("primary_artist", "")],
        "primary_artist": track["primary_artist"],
        "album_name": track.get("album_name", ""),
        "release_year": track.get("release_year"),
        "bpm": round(track["bpm"]) if track.get("bpm") else None,
        "image_url": track.get("image_url", ""),
        "preview_url": track.get("preview_url"),
        "tags": _all_genres(track, limit=6),
        "source_playlists": track.get("source_playlists", []),
        "has_audio": _has_audio_features(track),
        "reason_code": reason_code,
        "reason_label": reason_label,
        "best_score": best_score,
        "top_candidates": top_candidates or [],
    }


def _finalize_rejected(entries: list[dict]) -> tuple[list[dict], dict[str, int]]:
    entries.sort(
        key=lambda e: (
            _REJECTED_SORT_ORDER.get(e["reason_code"], 99),
            -(e["best_score"] if e["best_score"] is not None else -1.0),
            (e["primary_artist"] or "").lower(),
            (e["name"] or "").lower(),
        )
    )
    summary = dict(Counter(e["reason_code"] for e in entries))
    return entries, summary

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
    bans: dict[str, set[str]] | None = None,
    only_thematic: bool = False,
    score_threshold: float = 2.0,
    use_artist_rule: bool = False,
    pins: tuple[dict[str, str], dict[str, str]] | None = None,
) -> dict:
    """Cluster deduplicated tracks by vibes, genres, or auto TF-IDF.

    bans: track_id -> grupy (klucze kubełków), do których użytkownik ręcznie uznał utwór za niepasujący.
    Dotyczy trybów „moods" i „vibes"; w trybie auto id grup nie są stabilne, więc poprawki nie działają."""
    duplicates_report = find_duplicates(raw_tracks)
    deduped_tracks = _dedupe_tracks(raw_tracks)
    tracks, excluded_with_reasons = _filter_excluded_with_reasons(deduped_tracks, exclude_presets, exclude_keywords)
    excluded_tracks = [t for t, _ in excluded_with_reasons]
    data_coverage = _build_data_coverage(deduped_tracks)

    rejected_entries: list[dict] = [
        _make_rejected_entry(t, "excluded", reason) for t, reason in excluded_with_reasons
    ]

    base_meta = {
        "duplicates": duplicates_report,
        "total_unique_tracks": len(deduped_tracks),
        "filtered_tracks_count": len(tracks),
        "excluded_count": len(excluded_tracks),
        "skipped_small_count": 0,
        "available_tags": collect_available_tags(deduped_tracks),
        "data_coverage": data_coverage,
        "excluded_tracks": [
            {"id": t["id"], "name": t["name"], "primary_artist": t["primary_artist"], "tags": (t.get("artist_tags") or t.get("artist_genres") or [])[:4]}
            for t in excluded_tracks[:150]
        ],
    }

    if not tracks:
        rejected_sorted, rejected_summary = _finalize_rejected(rejected_entries)
        return {
            "clusters": [],
            "rejected_tracks": rejected_sorted,
            "rejected_summary": rejected_summary,
            **base_meta,
        }

    token_lists = [_extract_track_tokens(t) for t in tracks]
    clusters: list[dict] = []
    skipped_small_ids: set[str] = set()

    track_diag: dict[str, dict] = {}
    small_cluster_note: dict[str, tuple[str, int]] = {}
    matched_bucket_ids: set[str] = set()
    auto_untagged_ids: set[str] = set()
    auto_small_ids: set[str] = set()

    if mode == "auto":
        tagged_pairs = [(t, toks) for t, toks in zip(tracks, token_lists) if _has_style_tokens(toks)]
        untagged = [t for t, toks in zip(tracks, token_lists) if not _has_style_tokens(toks)]
        auto_untagged_ids = {t["id"] for t in untagged}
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
                    auto_small_ids.update(t["id"] for t in grp)
                else:
                    valid_groups.append(grp)

            valid_groups.sort(key=len, reverse=True)
            for idx, grp in enumerate(valid_groups):
                title, desc = _auto_label_from_tokens(grp, idx)
                _emit_cluster_with_limits(clusters, f"auto-{idx + 1}", title, desc, grp, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)

        if (not only_thematic and len(untagged) >= min_cluster_size) or not clusters:
            if untagged:
                _emit_cluster_with_limits(clusters, "untagged", "❔ Brak tagów / Do rozpoznania", "Utwory bez rozpoznanych tagów gatunkowych na Deezer/iTunes", untagged, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)
        else:
            leftover.extend(untagged)

        leftover = list({t["id"]: t for t in leftover}.values())
        if leftover:
            if (not only_thematic and len(leftover) >= min_cluster_size) or not clusters:
                _emit_cluster_with_limits(clusters, "auto-misc", "🎲 Różne / Perełki poza schematem", "Utwory z niszowych gatunków", leftover, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)
            else:
                skipped_small_ids.update(t["id"] for t in leftover)
    else:
        is_vibe_mode = mode == "vibes"
        active_buckets = VIBE_BUCKETS if is_vibe_mode else MOOD_BUCKETS
        bucket_titles = {b.key: b.title for b in active_buckets}
        active_keys = set(bucket_titles)
        track_pins, artist_pins = pins or ({}, {})

        buckets_scored: dict[str, list[tuple[float, dict]]] = defaultdict(list)
        misc_tagged: list[dict] = []
        misc_untagged: list[dict] = []
        pinned_buckets: set[str] = set()  # koszyki z ręcznym przypisaniem nie spadają poniżej minimum
        track_bucket_scores: dict[str, dict[str, float]] = {}

        for t, toks in zip(tracks, token_lists):
            mood = estimate_mood(t)
            banned = (bans or {}).get(t["id"]) or set()
            raw_scores = {
                b.key: _score_mood_bucket(t, toks, b, vibe_mode=is_vibe_mode, mood=mood)
                for b in active_buckets
                if b.key not in banned
            }
            track_bucket_scores[t["id"]] = raw_scores
            scores = sorted(raw_scores.items(), key=lambda x: x[1], reverse=True)
            best_key, best_score = scores[0] if scores else (None, 0.0)
            top_candidates = [
                {"key": k, "title": bucket_titles[k], "score": round(sc, 2)}
                for k, sc in scores[:3]
                if sc > 0
            ]
            has_style = _has_style_tokens(toks)
            track_diag[t["id"]] = {
                "best_score": round(best_score, 2) if scores else 0.0,
                "top_candidates": top_candidates,
                "has_style": has_style,
            }

            artist_low = (t.get("primary_artist") or "").strip().lower()
            pinned_key = track_pins.get(t["id"]) or artist_pins.get(artist_low)
            if pinned_key and pinned_key in active_keys and pinned_key not in banned:
                matched_bucket_ids.add(t["id"])
                pinned_buckets.add(pinned_key)
                buckets_scored[pinned_key].append((99.0, t))
                continue

            if best_key is not None and best_score >= score_threshold:
                matched_bucket_ids.add(t["id"])
                buckets_scored[best_key].append((best_score, t))
                if allow_overlap:
                    extra = 0
                    sec_floor = max(score_threshold, 1.0)
                    for sec_key, sec_score in scores[1:]:
                        if sec_score >= sec_floor and (sec_score >= score_threshold + 1.0 or sec_score >= best_score * 0.65):
                            buckets_scored[sec_key].append((sec_score, t))
                            extra += 1
                            if extra >= 2:
                                break
            elif has_style:
                misc_tagged.append(t)
            else:
                misc_untagged.append(t)

        # Reguła artysty: odrzucone utwory dołączają do dominującego koszyka tego artysty
        if use_artist_rule and (misc_tagged or misc_untagged):
            group_members = {k: [item for _, item in items] for k, items in buckets_scored.items()}
            dominant_by_artist = _find_dominant_group_by_artist(group_members)
            if dominant_by_artist:
                def _rescue(pool: list[dict]) -> list[dict]:
                    still_left: list[dict] = []
                    for t in pool:
                        artist_low = (t.get("primary_artist") or "").strip().lower()
                        dom_key = dominant_by_artist.get(artist_low)
                        banned = (bans or {}).get(t["id"]) or set()
                        sc_in_dom = track_bucket_scores.get(t["id"], {}).get(dom_key or "", 0.0)
                        if dom_key and dom_key not in banned and sc_in_dom >= 0.0:
                            matched_bucket_ids.add(t["id"])
                            buckets_scored[dom_key].append((max(sc_in_dom, score_threshold), t))
                        else:
                            still_left.append(t)
                    return still_left

                misc_tagged = _rescue(misc_tagged)
                misc_untagged = _rescue(misc_untagged)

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
            if b.key not in pinned_buckets and len(grp) < min_cluster_size and len(tracks) >= min_cluster_size * 2:
                for item in grp:
                    small_cluster_note.setdefault(item["id"], (b.title, len(grp)))
                misc_tagged.extend(grp)
                continue
            _emit_cluster_with_limits(clusters, b.key, b.title, b.description, grp, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)

        misc_tagged = list({t["id"]: t for t in misc_tagged}.values())
        misc_untagged = list({t["id"]: t for t in misc_untagged}.values())

        small_pool: list[dict] = []
        if not only_thematic and len(misc_tagged) >= min_cluster_size:
            _emit_cluster_with_limits(clusters, "misc", "🎲 Inne gatunki (niszowe)", "Utwory z tagami spoza głównych kategorii", misc_tagged, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)
        else:
            small_pool.extend(misc_tagged)

        if not only_thematic and len(misc_untagged) >= min_cluster_size:
            _emit_cluster_with_limits(clusters, "untagged", "❔ Brak tagów / Do rozpoznania", "Utwory bez rozpoznanych tagów gatunkowych na Deezer/iTunes", misc_untagged, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)
        else:
            small_pool.extend(misc_untagged)

        small_pool = list({t["id"]: t for t in small_pool}.values())
        if small_pool:
            if (not only_thematic and len(small_pool) >= min_cluster_size) or not clusters:
                _emit_cluster_with_limits(clusters, "misc-pool", "🎲 Pozostałe / Różne", "Połączone utwory z drobnych grup poniżej minimalnego progu", small_pool, max_tracks, max_duration_minutes, limit_mode, min_cluster_size)
            else:
                skipped_small_ids.update(t["id"] for t in small_pool)

    clusters.sort(key=lambda c: c["track_count"], reverse=True)

    # Pełna lista utworów, które nie trafiły do żadnej wynikowej playlisty
    assigned_ids = {tr["id"] for c in clusters for tr in c["tracks"]}
    for t in tracks:
        tid = t["id"]
        if tid in assigned_ids:
            continue
        if mode == "auto":
            if tid in auto_untagged_ids:
                rejected_entries.append(_make_rejected_entry(t, "no_data", "Brak tagów / danych gatunkowych"))
            elif tid in auto_small_ids:
                rejected_entries.append(_make_rejected_entry(t, "small_cluster", f"Grupa poniżej minimum (< {min_cluster_size})"))
            else:
                rejected_entries.append(_make_rejected_entry(t, "trimmed", "Przycięty limitem rozmiaru playlisty"))
        else:
            diag = track_diag.get(tid) or {}
            best_sc = diag.get("best_score")
            top_cands = diag.get("top_candidates") or []
            if tid in small_cluster_note:
                b_title, grp_len = small_cluster_note[tid]
                reason_code = "small_cluster"
                reason_label = f"Za mała grupa: {b_title} ({grp_len} < {min_cluster_size})"
            elif tid in matched_bucket_ids:
                reason_code = "trimmed"
                reason_label = "Przycięty limitem rozmiaru playlisty"
            elif not diag.get("has_style"):
                reason_code = "no_data"
                reason_label = "Brak tagów / danych gatunkowych"
            else:
                reason_code = "low_score"
                sc_txt = f"{best_sc:.2f}" if best_sc is not None else "0.00"
                reason_label = f"Wynik poniżej progu ({sc_txt} < {score_threshold:.2f})"
            rejected_entries.append(
                _make_rejected_entry(t, reason_code, reason_label, best_score=best_sc, top_candidates=top_cands)
            )

    rejected_sorted, rejected_summary = _finalize_rejected(rejected_entries)
    base_meta["skipped_small_count"] = len(skipped_small_ids)
    return {
        "clusters": clusters,
        "rejected_tracks": rejected_sorted,
        "rejected_summary": rejected_summary,
        **base_meta,
    }

def _find_dominant_group_by_artist(group_members: dict[str, list[dict]]) -> dict[str, str]:
    """Dla każdego artysty z >= 2 przypisanymi utworami wyznacza jego główną grupę (>= 50% jego utworów)."""
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for gkey, members in group_members.items():
        seen_ids: set[str] = set()
        for t in members:
            if t["id"] in seen_ids:
                continue
            seen_ids.add(t["id"])
            artist = (t.get("primary_artist") or "").strip().lower()
            if artist:
                counts[artist][gkey] += 1

    dominant: dict[str, str] = {}
    for artist, ctr in counts.items():
        total = sum(ctr.values())
        top_key, top_cnt = ctr.most_common(1)[0]
        if total >= 2 and top_cnt >= 2 and (top_cnt / total) >= 0.5:
            dominant[artist] = top_key
    return dominant

_MICRO_STYLE_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("metal", ("metal", "hardcore", "screamo", "djent", "thrash")),
    ("classical", ("classical", "orchestral", "symphony", "opera", "piano", "neoclassical", "klasyczna")),
    ("soundtrack", ("soundtrack", "film score", "films/games", "ścieżka dźwiękowa", "vgm", "video game")),
    ("hip-hop", ("hip-hop", "hip hop", "rap", "trap", "drill", "grime", "boom bap")),
    ("electronic", ("electronic", "electro", "techno", "house", "edm", "dance", "disco", "dubstep", "dnb", "trance", "synthwave", "phonk", "hardstyle")),
    ("rock", ("rock", "punk", "grunge", "emo", "shoegaze", "slowcore", "post-punk", "cold wave", "darkwave")),
    ("indie_alt", ("indie", "alternative", "bedroom pop", "dream pop")),
    ("soul_rnb_jazz", ("r&b", "rnb", "soul", "funk", "jazz", "blues", "motown", "swing", "reggae", "ska")),
    ("folk_acoustic", ("folk", "acoustic", "singer-songwriter", "singer & songwriter", "country", "americana", "szanty")),
    ("pop", ("pop", "city pop", "vocaloid", "kayōkyoku", "kayokyoku", "k-pop", "j-pop", "disco polo")),
)


def build_mood_micro_groups(tracks: list[dict], max_groups: int = 42) -> tuple[list[dict], dict[str, list[dict]]]:
    """Grupuje utwory lokalnie w drobne mikro-nastroje pod otwarte grupowanie AI."""
    buckets: dict[tuple[str, str, str, str], list[dict]] = defaultdict(list)
    for t in tracks:
        toks = _extract_track_tokens(t)
        m = estimate_mood(t)

        if "japanese" in toks or "anime" in toks:
            lang = "japanese"
        elif "polish" in toks:
            lang = "polish"
        else:
            lang = "global"

        v_band = "sad" if (m.valence is not None and m.valence < 0.38) else ("happy" if (m.valence is not None and m.valence >= 0.65) else "midval")
        e_band = "calm" if (m.energy is not None and m.energy < 0.42) else ("intense" if (m.energy is not None and m.energy >= 0.68) else "mideng")

        style_toks = [tok for tok in toks if not tok.startswith(_NON_STYLE_PREFIXES)]
        style = "other"
        for family, needles in _MICRO_STYLE_GROUPS:
            if any(n in tok for tok in style_toks for n in needles):
                style = family
                break

        buckets[(lang, style, v_band, e_band)].append(t)

    # 1) Małe mikro-grupki (< 8 utworów) łączymy po (lang, style, v_band)
    merged: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    final_buckets: list[tuple[tuple[str, ...], list[dict]]] = []
    for key, grp in buckets.items():
        if len(grp) < 8:
            merged[(key[0], key[1], key[2])].extend(grp)
        else:
            final_buckets.append((key, grp))
    for m_key, m_grp in merged.items():
        final_buckets.append((m_key, m_grp))

    # 2) Jeśli nadal za dużo grup, łączymy najmniejsze po (lang, style) zamiast robić worek "mixed"
    final_buckets.sort(key=lambda x: len(x[1]), reverse=True)
    if len(final_buckets) > max_groups:
        keep = final_buckets[: max_groups - 8]
        by_style: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for key, grp in final_buckets[max_groups - 8 :]:
            by_style[(key[0], key[1])].extend(grp)
        tail_groups = sorted(by_style.items(), key=lambda x: len(x[1]), reverse=True)
        final_buckets = keep + tail_groups

    if len(final_buckets) > max_groups:
        keep = final_buckets[: max_groups - 1]
        tail = [t for _, grp in final_buckets[max_groups - 1 :] for t in grp]
        keep.append((("mixed", "various", "mixed"), tail))
        final_buckets = keep

    final_buckets.sort(key=lambda x: len(x[1]), reverse=True)

    summaries: list[dict] = []
    id_to_tracks: dict[str, list[dict]] = {}
    for idx, (key, grp) in enumerate(final_buckets):
        mid = f"mg_{idx}"
        id_to_tracks[mid] = grp
        bpms = [float(t["bpm"]) for t in grp if t.get("bpm") and t["bpm"] > 0]
        m_tags = Counter(mt for t in grp for mt in (t.get("mood_tags") or []))
        genres = Counter(g.lower() for t in grp for g in (t.get("artist_genres") or []))
        artists = Counter(t["primary_artist"] for t in grp)
        summaries.append({
            "id": mid,
            "count": len(grp),
            "vibe_key": " / ".join(key),
            "mood_tags": [x for x, _ in m_tags.most_common(4)],
            "genres": [x for x, _ in genres.most_common(3)],
            "artists": [x for x, _ in artists.most_common(4)],
            "sample_tracks": [f"{t['name']} — {t['primary_artist']}" for t in grp[:4]],
            "bpm_avg": round(sum(bpms) / len(bpms)) if bpms else None,
            "avg_valence": _avg_field(
                [{"v": m.valence} for m in (estimate_mood(t) for t in grp)], "v", 2
            ),
            "danceability_avg": _avg_field(grp, "af_danceability", 2),
            "acousticness_avg": _avg_field(grp, "af_acousticness", 2),
            "popularity_avg": _avg_field(grp, "ex_popularity", 0),
        })
    return summaries, id_to_tracks


def assemble_ai_clusters(
    raw_tracks: list[dict],
    ai_plan: list[dict],
    id_to_tracks: dict[str, list[dict]],
    min_cluster_size: int = 30,
    exclude_presets: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
    max_tracks: int | None = None,
    max_duration_minutes: int | None = None,
    limit_mode: str = "split",
    allow_overlap: bool = True,
    only_thematic: bool = False,
    score_threshold: float = 2.0,
    use_artist_rule: bool = False,
    micro_summaries: list[dict] | None = None,
) -> dict:
    """Składa wynik clusteringu z otwartego planu playlist zwróconego przez AI.

    Plan to lista {title, description, micro_ids}. Playlisty, które w >= 65% pokrywają się z już
    zbudowaną, są scalane (inaczej wychodziłyby bliźniacze playlisty). Mikro-grupy, których AI nie
    przydzieliło nigdzie, trafiają do „Inne klimaty"."""
    duplicates_report = find_duplicates(raw_tracks)
    deduped_tracks = _dedupe_tracks(raw_tracks)
    tracks, excluded_with_reasons = _filter_excluded_with_reasons(deduped_tracks, exclude_presets, exclude_keywords)
    excluded_tracks = [t for t, _ in excluded_with_reasons]
    data_coverage = _build_data_coverage(deduped_tracks)

    rejected_entries: list[dict] = [
        _make_rejected_entry(t, "excluded", reason) for t, reason in excluded_with_reasons
    ]

    base_meta = {
        "duplicates": duplicates_report,
        "total_unique_tracks": len(deduped_tracks),
        "filtered_tracks_count": len(tracks),
        "excluded_count": len(excluded_tracks),
        "skipped_small_count": 0,
        "available_tags": collect_available_tags(deduped_tracks),
        "data_coverage": data_coverage,
        "excluded_tracks": [
            {"id": t["id"], "name": t["name"], "primary_artist": t["primary_artist"], "tags": (t.get("artist_tags") or t.get("artist_genres") or [])[:4]}
            for t in excluded_tracks[:150]
        ],
    }

    # 1) plan AI -> grupy utworów (z łączeniem bliźniaczych)
    resolved: list[tuple[dict, dict[str, dict]]] = []
    used_micro: set[str] = set()
    for plan in ai_plan:
        grp: dict[str, dict] = {}
        for mid in plan.get("micro_ids") or []:
            if mid not in id_to_tracks or (not allow_overlap and mid in used_micro):
                continue
            used_micro.add(mid)
            for t in id_to_tracks[mid]:
                grp[t["id"]] = t
        if not grp:
            continue
        for _, existing in resolved:
            overlap = len(grp.keys() & existing.keys()) / max(1, min(len(grp), len(existing)))
            if overlap >= 0.65:
                existing.update(grp)
                break
        else:
            resolved.append((plan, grp))

    # 1b) Jeśli użytkownik obniżył próg czułości (< 2.0), dociągamy spójne pominięte mikro-grupy do najbliższej playlisty AI
    if score_threshold < 2.0 and resolved and micro_summaries:
        summary_by_id = {s["id"]: s for s in micro_summaries}

        def _micro_meta(mid: str) -> tuple[str, str, float | None]:
            s = summary_by_id.get(mid) or {}
            parts = [p.strip() for p in (s.get("vibe_key") or "").split("/")]
            lang = parts[0] if len(parts) >= 1 else "global"
            style = parts[1] if len(parts) >= 2 else "other"
            return lang, style, s.get("avg_valence")

        # Profil każdej playlisty AI na podstawie jej mikro-grup
        playlist_profiles: list[tuple[Counter[str], Counter[str], float | None]] = []
        for plan, _ in resolved:
            langs: Counter[str] = Counter()
            styles: Counter[str] = Counter()
            vals: list[float] = []
            for mid in plan.get("micro_ids") or []:
                if mid in summary_by_id:
                    lg, st, av = _micro_meta(mid)
                    langs[lg] += 1
                    styles[st] += 1
                    if av is not None:
                        vals.append(av)
            playlist_profiles.append((langs, styles, (sum(vals) / len(vals)) if vals else None))

        for mid, grp in id_to_tracks.items():
            if mid in used_micro:
                continue
            lg, st, av = _micro_meta(mid)
            if lg == "mixed" or st == "various":
                continue
            best_idx, best_sim = -1, -99.0
            for idx_p, (p_langs, p_styles, p_val) in enumerate(playlist_profiles):
                sim = 0.0
                if p_langs.get(lg, 0) > 0:
                    sim += 1.2
                elif lg in ("japanese", "polish") and p_langs.get("japanese" if lg == "polish" else "polish", 0) > 0:
                    sim -= 2.5
                if st != "other" and p_styles.get(st, 0) > 0:
                    sim += 1.2
                if av is not None and p_val is not None:
                    sim += max(0.0, 0.8 - abs(av - p_val) * 1.6)
                if sim > best_sim:
                    best_sim, best_idx = sim, idx_p
            if best_idx >= 0 and best_sim >= score_threshold:
                used_micro.add(mid)
                for t in grp:
                    resolved[best_idx][1][t["id"]] = t

    # 1c) Reguła artysty: pominięte utwory artysty dołączają do jego głównej playlisty AI
    if use_artist_rule and resolved:
        group_members = {str(i): list(grp.values()) for i, (_, grp) in enumerate(resolved)}
        dominant_by_artist = _find_dominant_group_by_artist(group_members)
        if dominant_by_artist:
            assigned_so_far = {tid for _, grp in resolved for tid in grp}
            for mid, grp in id_to_tracks.items():
                if mid in used_micro:
                    continue
                for t in grp:
                    if t["id"] in assigned_so_far:
                        continue
                    artist_low = (t.get("primary_artist") or "").strip().lower()
                    dom_idx_str = dominant_by_artist.get(artist_low)
                    if dom_idx_str is not None:
                        resolved[int(dom_idx_str)][1][t["id"]] = t
                        assigned_so_far.add(t["id"])

    # 2) grupy -> klastry
    clusters: list[dict] = []
    small_pool: list[dict] = []
    ai_small_note: dict[str, tuple[str, int]] = {}
    ai_assigned_before_trim: set[str] = set()
    for idx, (plan, grp) in enumerate(resolved):
        members = list(grp.values())
        if len(members) < min_cluster_size and len(tracks) >= min_cluster_size * 2:
            for m in members:
                ai_small_note.setdefault(m["id"], (plan["title"], len(members)))
            small_pool.extend(members)
            continue
        ai_assigned_before_trim.update(m["id"] for m in members)
        _emit_cluster_with_limits(
            clusters, f"ai-{idx + 1}", plan["title"], plan.get("description", ""), members,
            max_tracks, max_duration_minutes, limit_mode, min_cluster_size,
        )

    # 3) mikro-grupy pominięte przez AI
    ai_unassigned_ids: set[str] = set()
    for mid, grp in id_to_tracks.items():
        if mid not in used_micro:
            for t in grp:
                ai_unassigned_ids.add(t["id"])
                small_pool.append(t)
    small_pool = list({t["id"]: t for t in small_pool}.values())

    skipped_small = 0
    if small_pool:
        if (not only_thematic and len(small_pool) >= min_cluster_size) or not clusters:
            _emit_cluster_with_limits(
                clusters, "ai-misc", "🎲 Poza schematem / Inne klimaty", "Utwory z drobnych grup spoza głównych playlist",
                small_pool, max_tracks, max_duration_minutes, limit_mode, min_cluster_size,
            )
        else:
            skipped_small = len(small_pool)

    clusters.sort(key=lambda c: c["track_count"], reverse=True)

    assigned_ids = {tr["id"] for c in clusters for tr in c["tracks"]}
    for t in tracks:
        tid = t["id"]
        if tid in assigned_ids:
            continue
        if tid in ai_small_note:
            p_title, p_len = ai_small_note[tid]
            rejected_entries.append(_make_rejected_entry(t, "small_cluster", f"Za mała grupa AI: {p_title} ({p_len} < {min_cluster_size})"))
        elif tid in ai_assigned_before_trim:
            rejected_entries.append(_make_rejected_entry(t, "trimmed", "Przycięty limitem rozmiaru playlisty"))
        elif tid in ai_unassigned_ids:
            rejected_entries.append(_make_rejected_entry(t, "ai_unassigned", "Pominięty przez AI (poza głównymi nastrojami)"))
        else:
            rejected_entries.append(_make_rejected_entry(t, "ai_unassigned", "Poza grupami tematycznymi"))

    rejected_sorted, rejected_summary = _finalize_rejected(rejected_entries)
    base_meta["skipped_small_count"] = skipped_small
    return {
        "clusters": clusters,
        "rejected_tracks": rejected_sorted,
        "rejected_summary": rejected_summary,
        **base_meta,
    }