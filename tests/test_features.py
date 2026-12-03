import asyncio
from types import SimpleNamespace

from app import clustering, db, discovery, mood
from app.mood import MoodProfile


def _track(idx, name=None, genres=("Pop",), artist=None, **extra):
    artist = artist or f"Artist{idx % 4}"
    t = {
        "id": f"f_{idx}",
        "uri": f"spotify:track:f_{idx}",
        "name": name or f"Track {idx}",
        "artists": [artist],
        "primary_artist": artist,
        "album_name": f"Album {idx}",
        "release_year": 2021,
        "duration_ms": 200000,
        "image_url": "",
        "bpm": None,
        "preview_url": None,
        "artist_genres": list(genres),
        "artist_tags": [],
        "track_tags": [],
        "playlist_id": "P",
        "source_playlist_name": "P",
    }
    t.update(extra)
    return t


def _where(res, track_id):
    return {c["cluster_id"] for c in res["clusters"] if any(x["id"] == track_id for x in c["tracks"])}


# --- odświeżanie playlist po snapshot_id --------------------------------------------------------

def test_playlist_needs_fetch_rules():
    base = {"cached_count": 10, "track_count": 10, "snapshot_id": "s1", "tracks_snapshot_id": "s1"}
    assert db.playlist_needs_fetch(base) is False
    assert db.playlist_needs_fetch(base, force_refresh=True) is True
    assert db.playlist_needs_fetch({**base, "cached_count": 0}) is True
    assert db.playlist_needs_fetch({**base, "cached_count": 5}) is True  # braki w cache
    assert db.playlist_needs_fetch({**base, "snapshot_id": "s2"}) is True  # playlistę ktoś edytował
    # stary cache bez zapisanego snapshotu: decyduje tylko liczba utworów
    assert db.playlist_needs_fetch({**base, "tracks_snapshot_id": None}) is False


def test_snapshot_is_recorded_when_tracks_are_fetched(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    pl = {"id": "pl", "name": "PL", "track_count": 1, "snapshot_id": "s1"}
    track = {"id": "x1", "uri": "spotify:track:x1", "name": "Song", "artists": ["A"], "primary_artist": "A"}

    db.upsert_playlists([pl], db_path=path)
    db.replace_playlist_tracks("pl", [track], db_path=path)
    meta = db.list_playlists(path)[0]
    assert meta["tracks_snapshot_id"] == "s1" and db.playlist_needs_fetch(meta) is False

    db.upsert_playlists([{**pl, "snapshot_id": "s2"}], db_path=path)  # edycja po stronie Spotify
    meta = db.list_playlists(path)[0]
    assert meta["tracks_snapshot_id"] == "s1" and db.playlist_needs_fetch(meta) is True

    db.replace_playlist_tracks("pl", [track], db_path=path)
    assert db.playlist_needs_fetch(db.list_playlists(path)[0]) is False


# --- gatunek albumu nie podwaja punktów ----------------------------------------------------------

def test_album_genre_is_not_double_counted_but_adds_new_information():
    plain = clustering._extract_track_tokens(_track(1))
    same = clustering._extract_track_tokens(_track(1, deezer_genre="Pop"))
    other = clustering._extract_track_tokens(_track(1, deezer_genre="Alternative"))
    assert same == plain
    assert len(other) > len(plain)


# --- kolejność w grupie: fala energii ------------------------------------------------------------

def test_flow_order_rises_to_a_peak_and_falls_again():
    energies = [0.9, 0.1, 0.5, 0.7, 0.3, 0.8, 0.2, 0.6]
    tracks = [_track(i, artist=f"Unique{i}", mood_valence=0.5, mood_energy=e, mood_source="llm") for i, e in enumerate(energies)]
    ordered = clustering._flow_order(tracks)
    seq = [t["mood_energy"] for t in ordered]
    assert sorted(t["id"] for t in ordered) == sorted(t["id"] for t in tracks)
    assert seq[0] == min(energies) and seq[-1] < max(energies)
    assert 0 < seq.index(max(seq)) < len(seq) - 1
    # rośnie do szczytu, potem opada
    peak = seq.index(max(seq))
    assert seq[: peak + 1] == sorted(seq[: peak + 1])
    assert seq[peak:] == sorted(seq[peak:], reverse=True)


def test_flow_order_keeps_order_without_energy_information():
    tracks = [_track(i) for i in range(6)]
    assert clustering._flow_order(tracks) == tracks


def test_same_artist_neighbours_are_separated():
    tracks = [_track(1, artist="A"), _track(2, artist="A"), _track(3, artist="B"), _track(4, artist="C")]
    out = clustering._separate_same_artist(tracks)
    assert sorted(t["id"] for t in out) == sorted(t["id"] for t in tracks)
    assert all(a["primary_artist"] != b["primary_artist"] for a, b in zip(out, out[1:]))
    one_artist = [_track(i, artist="A") for i in range(3)]
    assert len(clustering._separate_same_artist(one_artist)) == 3  # nie zapętla się


# --- „dlaczego tu?": dane o nastroju i klucz grupy -------------------------------------------------

def test_cluster_summary_exposes_mood_and_bucket_key():
    tracks = [_track(i, mood_valence=0.85, mood_energy=0.7, mood_source="llm", mood_tags=["happy"]) for i in range(10)]
    res = clustering.cluster_tracks(tracks, mode="vibes", min_cluster_size=5, allow_overlap=False)
    cluster = res["clusters"][0]
    assert cluster["bucket_key"] == "serotonin_boost"
    t = cluster["tracks"][0]
    assert (t["valence"], t["energy"], t["mood_source"], t["mood_tags"]) == (0.85, 0.7, "llm", ["happy"])


def test_bucket_key_of():
    assert clustering.bucket_key_of("late_night_chill") == "late_night_chill"
    assert clustering.bucket_key_of("late_night_chill-p2") == "late_night_chill"
    for cid in ("auto-1", "misc", "misc-pool", "untagged", "auto-misc"):
        assert clustering.bucket_key_of(cid) is None


# --- ręczne poprawki „nie pasuje tutaj" ------------------------------------------------------------

def test_banned_track_is_not_placed_in_that_bucket():
    tracks = [_track(i, mood_valence=0.85, mood_energy=0.7, mood_source="llm") for i in range(12)]
    banned = {"f_0": {"serotonin_boost"}, "f_1": {"serotonin_boost"}}
    res = clustering.cluster_tracks(tracks, mode="vibes", min_cluster_size=5, allow_overlap=False, bans=banned)
    assert "serotonin_boost" not in _where(res, "f_0")
    assert "serotonin_boost" not in _where(res, "f_1")
    assert _where(res, "f_2") == {"serotonin_boost"}
    # bez poprawek wszystko trafia do tej samej grupy
    assert _where(clustering.cluster_tracks(tracks, mode="vibes", min_cluster_size=5), "f_0") == {"serotonin_boost"}


def test_track_banned_everywhere_does_not_crash():
    tracks = [_track(i) for i in range(12)]
    every = {k: set(clustering._ALL_BUCKET_KEYS) for k in ("f_0",)}
    res = clustering.cluster_tracks(tracks, mode="vibes", min_cluster_size=5, bans=every)
    assert _where(res, "f_0") <= {"misc", "misc-pool", "untagged"}


def test_feedback_roundtrip_in_db(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    assert db.count_track_bans(path) == 0
    db.add_track_ban("a", "pop", db_path=path)
    db.add_track_ban("a", "pop", db_path=path)  # idempotentnie
    db.add_track_ban("a", "chill", db_path=path)
    db.add_track_ban("b", "pop", db_path=path)
    assert db.get_track_bans(path) == {"a": {"pop", "chill"}, "b": {"pop"}}
    assert db.count_track_bans(path) == 3
    assert db.clear_track_bans(path) == 3
    assert db.get_track_bans(path) == {}


def test_get_tracks_by_ids_returns_enriched_tracks(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    tracks = [
        {"id": f"x{i}", "uri": f"spotify:track:x{i}", "name": f"S{i}", "artists": ["A"], "primary_artist": "A"}
        for i in range(3)
    ]
    db.replace_playlist_tracks("pl", tracks, db_path=path)
    db.save_track_mood("x1", 0.2, 0.3, ["sad"], db_path=path)
    got = db.get_tracks_by_ids(["x1", "x2", "x1", "", "missing"], db_path=path)
    assert sorted(t["id"] for t in got) == ["x1", "x2"]
    x1 = next(t for t in got if t["id"] == "x1")
    assert x1["mood_valence"] == 0.2 and x1["mood_tags"] == ["sad"] and x1["artists"] == ["A"]


# --- odkrywanie: dobór pod nastrój wzorca ---------------------------------------------------------

class _NoRandom:
    @staticmethod
    def random():
        return 0.0


def _rated(n, valence, energy):
    return [_track(i, mood_valence=valence, mood_energy=energy, mood_source="llm") for i in range(n)]


def test_target_mood_needs_enough_rated_tracks():
    assert discovery.target_mood(_rated(4, 0.2, 0.3)) is None
    t = discovery.target_mood(_rated(6, 0.2, 0.3))
    assert (round(t.valence, 2), round(t.energy, 2)) == (0.2, 0.3)
    assert discovery.target_mood([_track(i) for i in range(10)]) is None  # brak jakichkolwiek sygnałów
    assert discovery.target_mood(None) is None


def test_rank_by_mood_drops_far_candidates_and_orders_by_distance():
    target = MoodProfile(0.2, 0.3, "target")
    cands = [
        {"name": "happy", "mood": {"valence": 0.9, "energy": 0.8}},
        {"name": "unknown"},
        {"name": "mid", "mood": {"valence": 0.4, "energy": 0.4}},
        {"name": "sad", "mood": {"valence": 0.15, "energy": 0.25}},
    ]
    out = discovery.rank_by_mood(cands, target, rng=_NoRandom)
    assert [c["name"] for c in out] == ["sad", "mid", "unknown"]


def test_rank_by_mood_never_returns_an_empty_list():
    target = MoodProfile(0.1, 0.1, "target")
    cands = [{"name": "a", "mood": {"valence": 0.9, "energy": 0.9}}]
    assert discovery.rank_by_mood(cands, target, rng=_NoRandom) == cands


def test_candidates_are_rated_with_heuristics_without_api_key(monkeypatch):
    monkeypatch.setattr(db, "get_artist_enrichment", lambda name, db_path=None: None)
    cands = [
        {"name": "Dancing in the Sunshine", "artist": "X"},
        {"name": "Tears and Goodbye", "artist": "Y"},
        {"name": "Plain Title", "artist": "Z"},
    ]
    cfg = SimpleNamespace(llm_api_key="", llm_model="m", llm_base_url="")
    target = MoodProfile(0.2, None, "target")
    out = asyncio.run(discovery.rank_candidates_by_mood(cands, target, cfg, limit=10))
    names = [c["name"] for c in out]
    assert "Dancing in the Sunshine" not in names  # wyraźnie radosny — odpada przy smutnym wzorcu
    assert names[0] == "Tears and Goodbye"
    assert "Plain Title" in names


def test_candidates_are_rated_by_the_llm_when_key_is_set(monkeypatch):
    monkeypatch.setattr(db, "get_artist_enrichment", lambda name, db_path=None: None)

    async def fake_rate_items(client, api_key, items, model=None, base_url=None):
        return {
            it["i"]: {"valence": 0.9 if it["title"] == "Cheerful One" else 0.2, "energy": 0.4, "tags": []}
            for it in items
        }

    monkeypatch.setattr(mood, "rate_items", fake_rate_items)
    cands = [{"name": "Cheerful One", "artist": "A"}, {"name": "Quiet One", "artist": "B"}]
    cfg = SimpleNamespace(llm_api_key="k", llm_model="m", llm_base_url="https://openrouter.ai/api/v1")
    out = asyncio.run(discovery.rank_candidates_by_mood(cands, MoodProfile(0.2, 0.4, "target"), cfg, limit=10))
    assert [c["name"] for c in out] == ["Quiet One"]
    assert out[0]["mood"]["source"] == "llm"


# --- klasyka osobno od OST z gier; OST z anime tylko w japońskich ------------------------------------

def _mk(n, **kw):
    return [_track(i, **kw) for i in range(n)]


def test_classical_and_game_ost_are_separate_buckets():
    classical = _mk(8, genres=("Classical",), artist="Frederic Chopin")
    for t in classical:
        t["artist_genres"] = ["classical", "solo piano"]
    games = []
    for i in range(8):
        games.append(_track(100 + i, genres=("Soundtrack", "Video Game Music"), artist="Nobuo Uematsu"))
    res = clustering.cluster_tracks(classical + games, mode="moods", min_cluster_size=5)
    keys = {c["bucket_key"] for c in res["clusters"]}
    assert {"classical", "game_ost"} <= keys
    assert _where(res, "f_0") == {"classical"}
    assert _where(res, "f_100") == {"game_ost"}


def test_anime_ost_goes_only_to_japanese():
    anime = [_track(200 + i, genres=("Soundtrack", "Anime", "Orchestral"), artist="Hiroyuki Sawano") for i in range(8)]
    games = [_track(300 + i, genres=("Soundtrack",), artist="Toby Fox") for i in range(8)]
    res = clustering.cluster_tracks(anime + games, mode="moods", min_cluster_size=5, allow_overlap=True)
    assert _where(res, "f_200") == {"japanese"}
    assert "game_ost" in _where(res, "f_300")
    # także w trybie vibes
    res = clustering.cluster_tracks(anime + games, mode="vibes", min_cluster_size=5)
    assert _where(res, "f_200") == {"shibuya_jpop"}


def test_composer_of_anime_without_genre_tags_is_japanese():
    toks = clustering._extract_track_tokens(_track(1, genres=(), artist="Joe Hisaishi", name="One Summer's Day"))
    assert "japanese" in toks and "soundtrack" not in toks and "classical" not in toks


def test_exclusions_split_and_anime_ost_not_caught_by_ost_filter():
    anime = _track(1, genres=("Soundtrack", "Anime"), artist="Yuki Kajiura")
    game = _track(2, genres=("Soundtrack",), artist="Koji Kondo")
    kept, out = clustering.filter_excluded_tracks([anime, game], exclude_presets=["game_ost"])
    assert [t["id"] for t in kept] == ["f_1"] and [t["id"] for t in out] == ["f_2"]
    kept, out = clustering.filter_excluded_tracks([anime, game], exclude_presets=["japanese"])
    assert [t["id"] for t in out] == ["f_1"]
    # stary, połączony preset nadal działa
    kept, out = clustering.filter_excluded_tracks([game], exclude_presets=["classical_ost"])
    assert out == [game]
