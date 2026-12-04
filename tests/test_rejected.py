from app import clustering


def _track(idx, genres=("Pop",), artist=None, **extra):
    artist = artist or f"Artist{idx % 4}"
    t = {
        "id": f"r_{idx}",
        "uri": f"spotify:track:r_{idx}",
        "name": f"Track {idx}",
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
        "playlist_id": "P1",
        "source_playlist_name": "P1",
    }
    t.update(extra)
    return t


def test_rejected_explains_exclusions_with_specific_reason():
    tracks = [
        _track(1, genres=("Death Metal",)),
        _track(2, genres=("Pop",), ex_explicit=1),
        _track(3, genres=("Pop",), af_liveness=0.9),
        *[_track(10 + i, genres=("Pop",)) for i in range(10)],
    ]
    res = clustering.cluster_tracks(
        tracks,
        mode="moods",
        min_cluster_size=5,
        exclude_presets=["metal", "explicit", "live_recordings"],
    )
    by_id = {r["id"]: r for r in res["rejected_tracks"]}
    assert by_id["r_1"]["reason_code"] == "excluded"
    assert "metal" in by_id["r_1"]["reason_label"].lower()
    assert by_id["r_2"]["reason_code"] == "excluded"
    assert "explicit" in by_id["r_2"]["reason_label"].lower()
    assert by_id["r_3"]["reason_code"] == "excluded"
    assert "live" in by_id["r_3"]["reason_label"].lower()


def test_rejected_explains_low_score_and_top3_candidates():
    # Utwory z wynikiem < 2.0 (np. niszowy tag bez pełnego dopasowania, ale z BPM)
    near = [_track(i, genres=("experimental fusion",), bpm=132) for i in range(6)]
    solid = [_track(100 + i, genres=("Heavy Metal",)) for i in range(10)]
    res = clustering.cluster_tracks(near + solid, mode="moods", min_cluster_size=5, only_thematic=True)
    by_id = {r["id"]: r for r in res["rejected_tracks"]}
    assert by_id["r_0"]["reason_code"] == "low_score"
    assert by_id["r_0"]["best_score"] == 1.2
    assert len(by_id["r_0"]["top_candidates"]) >= 1
    assert by_id["r_0"]["top_candidates"][0]["key"] == "electronic"


def test_rejected_explains_small_cluster_and_no_data():
    big = [_track(i, genres=("Techno", "Electronic")) for i in range(12)]
    small = [_track(50 + i, genres=("Jazz",)) for i in range(3)]
    no_data = [_track(90 + i, genres=()) for i in range(3)]
    res = clustering.cluster_tracks(
        big + small + no_data, mode="moods", min_cluster_size=5, only_thematic=True
    )
    by_id = {r["id"]: r for r in res["rejected_tracks"]}
    assert by_id["r_50"]["reason_code"] == "small_cluster"
    assert "3 < 5" in by_id["r_50"]["reason_label"]
    assert by_id["r_90"]["reason_code"] == "no_data"


def test_rejected_explains_trimmed_tracks_and_accounts_for_all():
    tracks = [_track(i, genres=("Techno", "Electronic")) for i in range(20)]
    res = clustering.cluster_tracks(
        tracks, mode="moods", min_cluster_size=5, max_tracks=10, limit_mode="trim"
    )
    assigned_ids = {t["id"] for c in res["clusters"] for t in c["tracks"]}
    rejected_ids = {r["id"] for r in res["rejected_tracks"]}
    assert len(assigned_ids) == 10
    assert len(rejected_ids) == 10
    assert assigned_ids.isdisjoint(rejected_ids)
    assert all(r["reason_code"] == "trimmed" for r in res["rejected_tracks"])


def test_data_coverage_counts_audio_and_missing():
    tracks = [
        _track(1, af_valence=0.5, af_energy=0.6),
        _track(2, af_danceability=0.7),
        _track(3),
        _track(4),
    ]
    res = clustering.cluster_tracks(tracks, mode="moods", min_cluster_size=1)
    cov = res["data_coverage"]
    assert cov["total_unique"] == 4
    assert cov["with_audio"] == 2
    assert cov["missing_audio"] == 2
    assert cov["audio_pct"] == 50.0
    assert {m["id"] for m in cov["missing_audio_tracks"]} == {"r_3", "r_4"}


def test_ai_mode_reports_unassigned_and_small_groups():
    groups = {
        "mg_0": [_track(i) for i in range(10)],
        "mg_1": [_track(20 + i) for i in range(3)],
        "mg_2": [_track(40 + i) for i in range(4)],
    }
    raw = [t for g in groups.values() for t in g]
    plan = [
        {"title": "Main", "description": "d", "micro_ids": ["mg_0"]},
        {"title": "Tiny", "description": "d", "micro_ids": ["mg_1"]},
    ]
    res = clustering.assemble_ai_clusters(raw, plan, groups, min_cluster_size=5, only_thematic=True)
    by_id = {r["id"]: r for r in res["rejected_tracks"]}
    assert by_id["r_20"]["reason_code"] == "small_cluster"
    assert by_id["r_40"]["reason_code"] == "ai_unassigned"
    assert len(res["rejected_tracks"]) == 7

def test_score_threshold_rescues_low_score_tracks():
    near = [_track(i, genres=("experimental fusion",), bpm=132) for i in range(6)]
    solid = [_track(100 + i, genres=("Heavy Metal",)) for i in range(10)]
    strict = clustering.cluster_tracks(near + solid, mode="moods", min_cluster_size=5, only_thematic=True, score_threshold=2.0)
    relaxed = clustering.cluster_tracks(near + solid, mode="moods", min_cluster_size=5, only_thematic=True, score_threshold=1.0)
    assert any(r["id"] == "r_0" for r in strict["rejected_tracks"])
    assert not any(r["id"] == "r_0" for r in relaxed["rejected_tracks"])


def test_artist_rule_rescues_unassigned_tracks_of_same_artist():
    assigned = [_track(i, genres=("Heavy Metal",), artist="Iron Band") for i in range(8)]
    orphan = _track(99, genres=("obscure tag",), artist="Iron Band")
    res_off = clustering.cluster_tracks(assigned + [orphan], mode="moods", min_cluster_size=5, only_thematic=True, use_artist_rule=False)
    res_on = clustering.cluster_tracks(assigned + [orphan], mode="moods", min_cluster_size=5, only_thematic=True, use_artist_rule=True)
    assert any(r["id"] == "r_99" for r in res_off["rejected_tracks"])
    assert not any(r["id"] == "r_99" for r in res_on["rejected_tracks"])


def test_pins_force_track_and_artist_into_chosen_bucket(tmp_path):
    from app import db
    path = tmp_path / "pins.db"
    db.init_db(path)
    db.add_pin("track", "r_1", "jazz_fake_ignored", db_path=path)
    db.add_pin("track", "r_1", "groove", db_path=path)
    db.add_pin("artist", "Mystery Artist", "rock", db_path=path)
    pins = db.get_pins(path)
    assert db.count_pins(path) == 2

    tracks = [
        _track(1, genres=(), artist="Solo"),
        *[_track(10 + i, genres=(), artist="Mystery Artist") for i in range(6)],
        *[_track(50 + i, genres=("Jazz",), artist=f"J{i}") for i in range(6)],
    ]
    res = clustering.cluster_tracks(tracks, mode="moods", min_cluster_size=5, only_thematic=True, pins=pins)
    where = {t["id"]: c["bucket_key"] for c in res["clusters"] for t in c["tracks"]}
    assert where["r_1"] == "groove"
    assert where["r_10"] == "rock"


def test_ai_mode_threshold_and_artist_rule_rescue_unassigned():
    groups = {
        "mg_0": [_track(i, genres=("Rock",), artist="StarBand") for i in range(10)],
        "mg_1": [_track(20 + i, genres=("Rock",), artist="OtherRock") for i in range(6)],
        "mg_2": [_track(40, genres=("Pop",), artist="StarBand")],
    }
    summaries = [
        {"id": "mg_0", "vibe_key": "global / rock / midval / intense", "avg_valence": 0.5},
        {"id": "mg_1", "vibe_key": "global / rock / midval / mideng", "avg_valence": 0.52},
        {"id": "mg_2", "vibe_key": "global / pop / happy / mideng", "avg_valence": 0.8},
    ]
    raw = [t for g in groups.values() for t in g]
    plan = [{"title": "Rock Core", "description": "d", "micro_ids": ["mg_0"]}]

    res = clustering.assemble_ai_clusters(
        raw, plan, groups, min_cluster_size=5, only_thematic=True,
        score_threshold=1.5, use_artist_rule=True, micro_summaries=summaries,
    )
    assert res["rejected_tracks"] == []
    assert res["clusters"][0]["track_count"] == 17

def _metal_plus_odd():
    rock = [_track(i, genres=("Heavy Metal",), artist="MetalBand") for i in range(12)]
    odd = [_track(100 + i, genres=("experimental fusion",), artist="Weird Guy") for i in range(3)]
    return rock + odd


def test_artist_pin_creates_group_even_below_min_cluster_size():
    # 3 utwory przypięte do pustego koszyka (< min 5) nie mogą po cichu wylądować w „za mała grupa"
    res = clustering.cluster_tracks(
        _metal_plus_odd(), mode="moods", min_cluster_size=5, only_thematic=True,
        pins=({}, {"weird guy": "electronic"}),
    )
    groups = {c["cluster_id"]: {t["id"] for t in c["tracks"]} for c in res["clusters"]}
    assert groups["electronic"] == {"r_100", "r_101", "r_102"}
    assert res["rejected_tracks"] == []


def test_track_pin_creates_group_below_min_cluster_size():
    res = clustering.cluster_tracks(
        _metal_plus_odd(), mode="moods", min_cluster_size=5, only_thematic=True,
        pins=({"r_100": "electronic"}, {}),
    )
    groups = {c["cluster_id"]: {t["id"] for t in c["tracks"]} for c in res["clusters"]}
    assert groups["electronic"] == {"r_100"}
    assert {r["id"] for r in res["rejected_tracks"]} == {"r_101", "r_102"}


def test_unpinned_small_bucket_is_still_rejected_as_small_cluster():
    res = clustering.cluster_tracks(_metal_plus_odd(), mode="moods", min_cluster_size=5, only_thematic=True)
    assert {c["cluster_id"] for c in res["clusters"]} == {"metal"}
    assert res["rejected_summary"] == {"low_score": 3}
