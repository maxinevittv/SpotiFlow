import sqlite3

from app import clustering, db, enrichment, mood

HEADER = (
    "Track URI;ISRC;Track Name;Album Name;Artist Name(s);Release Date;Duration (ms);Popularity;Explicit;"
    "Added By;Added At;Genres;Record Label;Danceability;Energy;Key;Loudness;Mode;Speechiness;Acousticness;"
    "Instrumentalness;Liveness;Valence;Tempo;Time Signature"
)
ROW_A = (
    "spotify:track:AAA;PLA811400026;Beksa;Skladam sie;Artur Rojek;2014-04-04;241880;0;true;u;2026-05-15T08:00:17Z;"
    "norweski pop,art pop;Nuclear Blast;0.518;0.541;0;-6.61;1;0.0321;0.742;0.9;0.137;0.289;145.744;3"
)
ROW_B = (
    "spotify:track:BBB;GBUM71803967;Forgotten Love;Infections;AURORA;2018-09-28;208560;51;false;u;2026-05-15T08:00:25Z;"
    ";;0.603;0.716;6;-8.756;0;0.0568;0.0282;0.0348;0.135;0.416;123.979;4"
)
CSV_TEXT = "﻿" + "\n".join([HEADER, ROW_A, ROW_B, HEADER, ROW_A])  # BOM + powtórzony nagłówek (sklejone pliki)


def _track(i=0, **kw):
    t = {
        "id": f"e{i}", "uri": f"spotify:track:e{i}", "name": f"Song {i}", "artists": [f"Art{i % 3}"],
        "primary_artist": f"Art{i % 3}", "album_name": "A", "release_year": 2020, "duration_ms": 200000,
        "artist_genres": ["pop"], "artist_tags": [], "track_tags": [],
        "playlist_id": "P", "source_playlist_name": "P",
    }
    t.update(kw)
    return t


def test_parse_reads_all_columns_and_skips_repeated_headers():
    rows = enrichment.parse_exportify_csv(CSV_TEXT)
    assert [r["id"] for r in rows] == ["AAA", "BBB", "AAA"]
    a = rows[0]
    assert a["tags"] == ["norweski pop", "art pop"] and a["bpm"] == 145.744
    assert (a["valence"], a["energy"], a["danceability"]) == (0.289, 0.541, 0.518)
    assert (a["acousticness"], a["instrumentalness"], a["speechiness"], a["liveness"]) == (0.742, 0.9, 0.0321, 0.137)
    assert (a["loudness"], a["key"], a["mode"], a["time_signature"]) == (-6.61, 0, 1, 3)
    assert (a["popularity"], a["explicit"], a["label"]) == (0, True, "Nuclear Blast")
    assert rows[1]["explicit"] is False and rows[1]["tags"] == []


def test_parse_handles_commas_and_garbage_numbers():
    text = "Track URI,Track Name,Artist Name(s),Valence,Energy,Duration (ms),Key\nspotify:track:X1,S,A;B,abc,2,oops,99\n"
    r = enrichment.parse_exportify_csv(text)[0]
    assert r["artists"] == ["A", "B"] and r["valence"] is None and r["energy"] == 1.0  # 2 -> przycięte do 1
    assert r["duration_ms"] is None and r["key"] == 11


def test_import_roundtrip_keeps_llm_rating_separate(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    db.replace_playlist_tracks("pl", [{"id": "AAA", "uri": "spotify:track:AAA", "name": "Beksa", "artists": ["Artur Rojek"], "primary_artist": "Artur Rojek"}], db_path=path)
    db.save_track_mood("AAA", 0.2, 0.3, ["sad"], db_path=path)
    stats = db.save_exportify_rows(enrichment.parse_exportify_csv(CSV_TEXT)[:1], db_path=path)
    assert stats["imported"] == 1 and stats["with_audio"] == 1 and stats["with_genres"] == 1
    t = db.get_tracks_by_ids(["AAA"], db_path=path)[0]
    assert (t["mood_valence"], t["mood_source"]) == (0.2, "llm")  # ocena modelu nietknięta
    assert (t["af_valence"], t["af_acousticness"], t["ex_label"], t["ex_explicit"], t["ex_popularity"]) == (0.289, 0.742, "Nuclear Blast", 1, 0)
    t2 = db.get_tracks_for_playlists(["pl"], db_path=path)[0]
    assert t2["af_danceability"] == 0.518 and t2["track_tags"] == ["norweski pop", "art pop"]
    # ponowny import nie gubi danych, a brakujące pola nie kasują istniejących
    db.save_exportify_rows([{**enrichment.parse_exportify_csv(CSV_TEXT)[0], "acousticness": None, "label": ""}], db_path=path)
    assert db.get_tracks_by_ids(["AAA"], db_path=path)[0]["af_acousticness"] == 0.742


def test_old_exportify_mood_rows_are_migrated(tmp_path):
    path = tmp_path / "old.db"
    db.init_db(path)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO track_enrichment (track_id, mood_valence, mood_energy, mood_source) VALUES ('o1', 0.3, 0.8, 'exportify')")
        conn.execute("INSERT INTO track_enrichment (track_id, mood_valence, mood_energy, mood_source) VALUES ('o2', 0.1, 0.1, 'llm')")
    db.init_db(path)  # migracja przy starcie
    with sqlite3.connect(path) as conn:
        row = conn.execute("SELECT af_valence, af_energy, mood_valence, mood_source FROM track_enrichment WHERE track_id='o1'").fetchone()
        llm = conn.execute("SELECT af_valence, mood_valence, mood_source FROM track_enrichment WHERE track_id='o2'").fetchone()
    assert row == (0.3, 0.8, None, None)
    assert llm == (None, 0.1, "llm")


def test_mood_blend_of_llm_and_audio():
    sad_theme_happy_sound = _track(mood_valence=0.2, mood_energy=0.3, af_valence=0.8, af_energy=0.9)
    m = mood.estimate_mood(sad_theme_happy_sound)
    assert m.source == "llm+audio"
    assert abs(m.valence - (0.6 * 0.2 + 0.4 * 0.8)) < 1e-9  # temat z modelu waży więcej
    assert abs(m.energy - (0.3 * 0.3 + 0.7 * 0.9)) < 1e-9   # energię lepiej mierzy audio
    audio_only = mood.estimate_mood(_track(af_valence=0.1, af_energy=0.2))
    assert (audio_only.valence, audio_only.energy, audio_only.source) == (0.1, 0.2, "audio")
    llm_only = mood.estimate_mood(_track(mood_valence=0.4, mood_energy=0.6))
    assert llm_only.source == "llm"
    assert mood.estimate_mood(_track()).source in ("heuristic", "none")


def test_llm_still_labels_tracks_that_only_have_audio_data():
    seen = []

    class FakeClient:
        pass

    async def fake_rate(client, api_key, items, model=None, base_url=None):
        seen.extend(it["title"] for it in items)
        return {it["i"]: {"valence": 0.5, "energy": 0.5, "tags": []} for it in items}

    import asyncio
    orig = mood.rate_items
    mood.rate_items = fake_rate
    orig_save = db.save_track_mood
    db.save_track_mood = lambda *a, **k: None
    try:
        tracks = [_track(1, af_valence=0.5, af_energy=0.5, mood_source=None), _track(2, mood_source="llm", mood_valence=0.2, mood_energy=0.2)]
        asyncio.run(mood.label_tracks_with_llm(tracks, "key", client=FakeClient()))
    finally:
        mood.rate_items = orig
        db.save_track_mood = orig_save
    assert seen == ["Song 1"]


def test_audio_features_become_tokens_and_label_hints():
    toks = clustering._extract_track_tokens(_track(
        af_acousticness=0.9, af_instrumentalness=0.9, af_energy=0.2, af_loudness=-22, af_speechiness=0.05,
        af_danceability=0.2, af_mode=0, ex_popularity=5, ex_explicit=1, ex_label="Deutsche Grammophon (DG)", af_time_signature=3,
    ))
    for expected in ("acoustic", "instrumental", "classical", "feat_dance_low", "feat_loud_low", "feat_minor",
                     "feat_niche", "feat_explicit", "feat_meter_3"):
        assert expected in toks, expected
    assert "rap" not in toks
    metal = clustering._extract_track_tokens(_track(ex_label="Nuclear Blast Entertainment"))
    assert "metal" in metal
    rap = clustering._extract_track_tokens(_track(af_speechiness=0.4))
    assert "rap" in rap
    # bez danych z Exportify nic się nie zmienia
    assert not any(t.startswith("feat_") for t in clustering._extract_track_tokens(_track()))


def test_feat_tokens_do_not_count_as_style():
    assert clustering._has_style_tokens(["feat_dance_high", "era_2020s"]) is False
    assert clustering._has_style_tokens(["feat_dance_high", "pop"]) is True


def test_danceability_and_acousticness_steer_buckets():
    club = _track(1, af_danceability=0.9)
    flat = _track(2, af_danceability=0.2)
    toks = ["pop"]
    b = next(x for x in clustering.VIBE_BUCKETS if x.key == "serotonin_boost")
    assert clustering._score_mood_bucket(club, toks, b, True) > clustering._score_mood_bucket(flat, toks, b, True)
    assert clustering._audio_adjustment("acoustic_daylight", _track(af_acousticness=0.9)) > 0
    assert clustering._audio_adjustment("hiphop", _track(af_speechiness=0.4)) > 0
    assert clustering._audio_adjustment("hiphop", _track()) == 0


def test_explicit_exclusion_uses_exportify_flag():
    clean, dirty, unknown = _track(1, ex_explicit=0), _track(2, ex_explicit=1), _track(3)
    kept, out = clustering.filter_excluded_tracks([clean, dirty, unknown], exclude_presets=["explicit"])
    assert [t["id"] for t in out] == ["e2"] and len(kept) == 2
    assert "explicit" in {p["key"] for p in clustering.list_exclusion_presets()}


def test_cluster_summary_has_popularity_and_audio_averages():
    tracks = [_track(i, ex_popularity=60 + i, af_danceability=0.5, af_acousticness=0.1, mood_valence=0.8, mood_energy=0.7, mood_source="llm") for i in range(10)]
    res = clustering.cluster_tracks(tracks, mode="vibes", min_cluster_size=5)
    c = res["clusters"][0]
    assert abs(c["popularity_avg"] - 64.5) <= 0.5 and c["danceability_avg"] == 0.5 and c["acousticness_avg"] == 0.1
    assert c["tracks"][0]["popularity"] is not None


# --- AI Moods: składanie planu playlist --------------------------------------------------------

def _groups(n_groups=4, per=12):
    return {f"mg_{g}": [_track(g * 100 + i) | {"id": f"g{g}_{i}", "uri": f"spotify:track:g{g}_{i}"} for i in range(per)] for g in range(n_groups)}


def _assemble(plan, groups, **kw):
    raw = [t for grp in groups.values() for t in grp]
    return clustering.assemble_ai_clusters(raw, plan, groups, min_cluster_size=kw.pop("min_cluster_size", 5), **kw)


def test_ai_plan_produces_one_cluster_per_playlist_without_duplicates():
    groups = _groups()
    plan = [{"title": "Night shift", "description": "d", "micro_ids": ["mg_0", "mg_1"]},
            {"title": "Gym rage", "description": "d", "micro_ids": ["mg_2"]}]
    res = _assemble(plan, groups)
    titles = [c["title"] for c in res["clusters"]]
    assert sorted(titles) == sorted(["Night shift", "Gym rage", "🎲 Poza schematem / Inne klimaty"])
    assert len(titles) == len(set(titles))  # żadnych zdublowanych playlist
    by_title = {c["title"]: c for c in res["clusters"]}
    assert by_title["Night shift"]["track_count"] == 24 and by_title["Gym rage"]["track_count"] == 12
    assert by_title["🎲 Poza schematem / Inne klimaty"]["track_count"] == 12  # mg_3 pominięte przez AI


def test_ai_twin_playlists_are_merged():
    groups = _groups()
    plan = [{"title": "A", "micro_ids": ["mg_0", "mg_1"]}, {"title": "A twin", "micro_ids": ["mg_0"]}, {"title": "B", "micro_ids": ["mg_2", "mg_3"]}]
    res = _assemble(plan, groups)
    assert sorted(c["title"] for c in res["clusters"]) == ["A", "B"]


def test_ai_plan_respects_no_overlap_and_ignores_unknown_ids():
    groups = _groups(3)
    plan = [{"title": "One", "micro_ids": ["mg_0", "mg_1"]}, {"title": "Two", "micro_ids": ["mg_1", "mg_2", "nope"]}]
    res = _assemble(plan, groups, allow_overlap=False)
    by = {c["title"]: c["track_count"] for c in res["clusters"]}
    assert by == {"One": 24, "Two": 12}
    res = _assemble(plan, groups, allow_overlap=True)
    assert {c["title"]: c["track_count"] for c in res["clusters"]} == {"One": 24, "Two": 24}


def test_micro_groups_roundtrip_covers_every_track():
    tracks = [_track(i, af_valence=0.1 if i % 2 else 0.9, af_energy=0.2 if i % 2 else 0.9) | {"id": f"m{i}"} for i in range(60)]
    summaries, id_to_tracks = clustering.build_mood_micro_groups(tracks)
    assert sum(len(v) for v in id_to_tracks.values()) == 60
    assert all({"id", "count", "avg_valence", "danceability_avg"} <= set(s) for s in summaries)
