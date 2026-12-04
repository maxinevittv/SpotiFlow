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
    assert [r["id"] for r in rows] == ["AAA", "BBB"]  # powtórzony utwór scalony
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


# --- uszkodzone przez Excela pliki Exportify -------------------------------------------------------

_HDR = ("Track URI,ISRC,Track Name,Album Name,Artist Name(s),Release Date,Duration (ms),Popularity,Explicit,Added By,"
        "Added At,Genres,Record Label,Danceability,Energy,Key,Loudness,Mode,Speechiness,Acousticness,Instrumentalness,"
        "Liveness,Valence,Tempo,Time Signature")
# Wiersz zapisany przez Excela jako jedna komórka + wielu artystów rozsypanych po kolumnach (średniki)
_W1 = ('"spotify:track:2Y0iGXY6m6immVb2ktbseM,USSM11707035,""Little Dark Age"",""Little Dark Age"",""MGMT"",2018-02-09,299933,81,'
       'false,u,2022-03-25T11:52:30Z,""indie"",""Columbia"",0.705,0.712,6,-6.156,1,0.0385,0.0102,0.000855,0.1,0.62,97.512,4";;;')
_W2 = ('"spotify:track:79euI8GwQ3aM3ca6n7J3Cv,PLC592200092,""Klus Mitroh"",""Kwiat Jabłoni i goście: Wolne serca"",'
       '""Kwiat Jabłoni";"Igo"",2022-07-22,228026,18,false,u,2022-11-05T22:45:51Z,"""",""Agora S.A. / Muzeum Powstania"",'
       '0.429,0.606,7,-7.427,1,0.0553,0.113,0,0.118,0.503,74.614,4";;')
_W3 = ('"spotify:track:0uOXJ9NZF2xNWxlUZckDVw,PLI291800064,""Tamagotchi - Remix"",""0,25 mg"",""TACONAFIDE";Quebonafide;'
       'Taco Hemingway;"Dawid Podsiadło"",2018-04-23,202920,0,true,u,2022-11-05T22:49:47Z,"""",""Step Dystrybucja"",'
       '0.745,0.681,2,-6.994,1,0.149,0.505,0,0.192,0.398,112.031,4"')
_W4 = ('"spotify:track:60nwK1iMgnFCznF6FiNfts,JPE302200934,""青春コンプレックス"",""結束バンド"",""結束バンド"",2022-12-25,203626,63,'
       'false,u,2023-02-23T11:32:27Z,""j-rock,anime,j-pop"",""Aniplex Inc."",0.371,0.939,7,-2.056,0,0.12,0.00165,0.00000214,'
       '0.141,0.463,190.066,4";;;')


def test_excel_wrapped_rows_are_repaired():
    text = "﻿" + "\n".join([_HDR + ";;;", _W1, _W2, _W3, _W4])
    rows = {r["id"]: r for r in enrichment.parse_exportify_csv(text)}
    assert len(rows) == 4
    a = rows["2Y0iGXY6m6immVb2ktbseM"]
    assert (a["name"], a["artists"], a["tags"], a["label"], a["popularity"]) == ("Little Dark Age", ["MGMT"], ["indie"], "Columbia", 81)
    assert (a["danceability"], a["acousticness"], a["instrumentalness"], a["loudness"], a["valence"], a["bpm"]) == (0.705, 0.0102, 0.000855, -6.156, 0.62, 97.512)
    assert rows["79euI8GwQ3aM3ca6n7J3Cv"]["artists"] == ["Kwiat Jabłoni", "Igo"]  # artysta rozsypany po kolumnach
    assert rows["79euI8GwQ3aM3ca6n7J3Cv"]["label"].startswith("Agora") and rows["79euI8GwQ3aM3ca6n7J3Cv"]["speechiness"] == 0.0553
    t = rows["0uOXJ9NZF2xNWxlUZckDVw"]
    assert t["artists"] == ["TACONAFIDE", "Quebonafide", "Taco Hemingway", "Dawid Podsiadło"]
    assert (t["album_name"], t["explicit"], t["popularity"], t["time_signature"]) == ("0,25 mg", True, 0, 4)
    j = rows["60nwK1iMgnFCznF6FiNfts"]
    assert (j["name"], j["tags"], j["label"], j["mode"]) == ("青春コンプレックス", ["j-rock", "anime", "j-pop"], "Aniplex Inc.", 0)


def test_spilled_artist_columns_in_normal_csv_are_merged_back():
    # Zwykły CSV (z cudzysłowami), w którym Excel rozlał artystów na dodatkowe kolumny
    row = ('"spotify:track:S1","I1","Song","Alb","A1","A2","A3","2020-01-01","1000","5","false","u","t","rock","Lab",'
           '"0.5","0.6","1","-5","1","0.04","0.2","0","0.1","0.7","120","4"')
    text = _HDR + "\n" + row
    r = enrichment.parse_exportify_csv(text)[0]
    assert r["artists"] == ["A1", "A2", "A3"]
    assert (r["tags"], r["label"], r["energy"], r["valence"], r["bpm"], r["time_signature"]) == (["rock"], "Lab", 0.6, 0.7, 120.0, 4)


def test_semicolon_csv_with_decimal_commas():
    text = "Track URI;Track Name;Artist Name(s);Valence;Energy;Tempo\nspotify:track:D1;Song;A;0,25;0,8;128,5\n"
    r = enrichment.parse_exportify_csv(text)[0]
    assert (r["valence"], r["energy"], r["bpm"]) == (0.25, 0.8, 128.5)


def test_rows_before_any_header_and_foreign_lines_are_ignored():
    assert enrichment.parse_exportify_csv("spotify:track:X1,a,b\n") == []
    assert enrichment.parse_exportify_csv("") == []
    assert enrichment.parse_exportify_csv("Foo,Bar\n1,2\n") == []


def test_same_track_in_two_files_gets_filled_in():
    a = enrichment.parse_exportify_csv("Track URI,Track Name,Artist Name(s),Genres\nspotify:track:Z1,Song,A,\n")
    b = enrichment.parse_exportify_csv("Track URI,Track Name,Artist Name(s),Genres,Acousticness\nspotify:track:Z1,Song,A,pop,0.4\n")
    assert a[0]["tags"] == [] and b[0]["tags"] == ["pop"] and b[0]["acousticness"] == 0.4


# --- eksport SpotiFlow -> import (round-trip przez prawdziwy kod JS) ---------------------------------

def test_spotiflow_export_roundtrips_through_the_importer(tmp_path):
    import json, shutil, subprocess, textwrap
    if not shutil.which("node"):
        import pytest
        pytest.skip("brak node")
    root = __import__("pathlib").Path(__file__).resolve().parent.parent
    js = root / "static" / "app.js"
    tracks = [{
        "id": "RT1", "uri": "spotify:track:RT1", "isrc": "XX1", "name": 'Song; "quoted", name', "artists": ["A1", "A2"],
        "primary_artist": "A1", "album_name": "Alb", "release_year": 2021, "duration_ms": 200500, "bpm": 120,
        "popularity": 42, "explicit": True, "label": "Lab", "spotify_valence": 0.31, "spotify_energy": 0.82,
        "danceability": 0.5, "acousticness": 0.1, "instrumentalness": 0.2, "speechiness": 0.3, "liveness": 0.4,
        "loudness": -6.5, "key": 7, "mode": 0, "time_signature": 3, "genres_all": ["rock", "alt rock"],
        "valence": 0.4, "energy": 0.7, "mood_source": "llm+audio", "source_playlists": ["P1", "P2"],
    }]
    script = textwrap.dedent(f"""
        const fs = require('fs'), vm = require('vm');
        const src = fs.readFileSync({json.dumps(str(js))}, 'utf8');
        const start = src.indexOf('const CSV_COLUMNS');
        const end = src.indexOf('function saveCsv');
        const ctx = {{}}; vm.createContext(ctx);
        vm.runInContext(src.slice(start, end) + src.slice(src.indexOf('function csvEscape'), src.indexOf('function csvEscape') + 120).split('\\n}}')[0] + '\\n}}', ctx);
        process.stdout.write(vm.runInContext('tracksToCsv(' + JSON.stringify({json.dumps(tracks)}) + ')', ctx));
    """)
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout
    header = out.splitlines()[0]
    for col in ("Danceability (Taneczność)", "Acousticness (Akustyczność)", "Instrumentalness (Instrumentalność)",
                "Speechiness (Mowność)", "Liveness (Na żywo)", "Loudness (Głośność dB)", "Key (Tonacja)", "Mode (Tryb)",
                "Time Signature (Metrum)", "Gatunki (Genres)", "Popularność", "Wytwórnia"):
        assert col in header
    r = enrichment.parse_exportify_csv(out)[0]
    assert r["id"] == "RT1" and r["name"] == 'Song; "quoted", name' and r["artists"] == ["A1", "A2"]
    assert (r["valence"], r["energy"], r["danceability"], r["acousticness"], r["instrumentalness"]) == (0.31, 0.82, 0.5, 0.1, 0.2)
    assert (r["speechiness"], r["liveness"], r["loudness"], r["key"], r["mode"], r["time_signature"]) == (0.3, 0.4, -6.5, 7, 0, 3)
    assert (r["tags"], r["popularity"], r["explicit"], r["label"], r["bpm"], r["isrc"]) == (["rock", "alt rock"], 42, True, "Lab", 120.0, "XX1")
    assert r["duration_ms"] == 200500 and r["release_year"] == 2021


def test_cluster_summary_carries_every_export_field():
    t = _track(1, isrc="I", af_valence=0.3, af_energy=0.8, af_danceability=0.5, af_acousticness=0.1, af_instrumentalness=0.2,
               af_speechiness=0.3, af_liveness=0.4, af_loudness=-6, af_key=7, af_mode=0, af_time_signature=3,
               ex_popularity=40, ex_explicit=1, ex_label="L", track_tags=["emo"], artist_tags=["rock"], deezer_genre="Rock")
    tracks = [t] + [_track(i + 10, track_tags=["emo"], artist_tags=["rock"], deezer_genre="Rock") for i in range(9)]
    out = clustering.cluster_tracks(tracks, mode="vibes", min_cluster_size=1)
    got = next(x for c in out["clusters"] for x in c["tracks"] if x["id"] == "e1")
    assert (got["isrc"], got["spotify_valence"], got["danceability"], got["key"], got["time_signature"], got["label"], got["explicit"]) == ("I", 0.3, 0.5, 7, 3, "L", 1)
    assert got["genres_all"] == ["emo", "rock", "pop"]  # tagi utworu, artysty i gatunek artysty — bez powtórzeń (rock z Deezera = rock)


# --- „tylko playlisty tematyczne" i nowe filtry ------------------------------------------------------

def test_only_thematic_drops_misc_groups():
    themed = [_track(i, artist_genres=["heavy metal"], primary_artist=f"M{i}", artists=[f"M{i}"]) for i in range(10)]
    odd = [_track(100 + i, artist_genres=["zydeco polka fusion"], primary_artist=f"Z{i}", artists=[f"Z{i}"]) for i in range(10)]
    full = clustering.cluster_tracks(themed + odd, mode="moods", min_cluster_size=5)
    thematic = clustering.cluster_tracks(themed + odd, mode="moods", min_cluster_size=5, only_thematic=True)
    assert any(c["cluster_id"] in ("misc", "misc-pool") for c in full["clusters"])
    assert not any(c["cluster_id"] in ("misc", "misc-pool", "untagged") for c in thematic["clusters"])
    assert thematic["skipped_small_count"] >= 10
    only_misc = clustering.cluster_tracks(odd, mode="moods", min_cluster_size=5, only_thematic=True)
    assert only_misc["clusters"]  # gdy nic innego nie powstało, nie zwracamy pustego wyniku


def test_live_and_spoken_presets_use_audio_features():
    live, talk, song = _track(1, af_liveness=0.9), _track(2, af_speechiness=0.8, af_instrumentalness=0.0), _track(3, af_liveness=0.1)
    kept, out = clustering.filter_excluded_tracks([live, talk, song], exclude_presets=["live_recordings"])
    assert [t["id"] for t in out] == ["e1"]
    kept, out = clustering.filter_excluded_tracks([live, talk, song], exclude_presets=["skits_spoken"])
    assert [t["id"] for t in out] == ["e2"]


# --- AI Moods nie ma robić worka „Różne", gdy zaznaczono „tylko tematyczne" ------------------------

def test_catch_all_detection():
    assert mood.is_catch_all_playlist("Eclectic Leftovers", "Różnorodna mieszanka wszystkiego, co nie pasuje do innych nastrojów")
    assert mood.is_catch_all_playlist("Misc Mix")
    assert mood.is_catch_all_playlist("Grab Bag", "")
    assert not mood.is_catch_all_playlist("Midnight Rain", "Spokojne, smutne gitary na deszczową noc")
    assert not mood.is_catch_all_playlist("Gym Rage", "Ciężkie brzmienia i adrenalina na siłownię")


def _fake_client_returning(plan_json):
    import json as _json

    class Resp:
        status_code = 200
        text = ""
        def json(self):
            return {"choices": [{"message": {"content": _json.dumps(plan_json)}}]}

    class C:
        prompts = []
        async def post(self, url, headers=None, json=None, **kw):
            C.prompts.append(json)
            return Resp()
        async def aclose(self):
            pass

    return C()


def test_ai_planner_drops_catch_all_playlists_when_only_thematic():
    import asyncio
    plan = [
        {"title": "Night Rain", "description": "Spokojne smutne gitary", "micro_ids": ["mg_0"]},
        {"title": "Everything Else", "description": "Różnorodna mieszanka wszystkiego, co nie pasuje", "micro_ids": ["mg_1", "mg_2"]},
    ]
    groups = [{"id": f"mg_{i}", "count": 10} for i in range(3)]

    def run(only_thematic):
        c = _fake_client_returning(plan)
        out = asyncio.run(mood.design_dynamic_mood_playlists(groups, [], api_key="k", client=c, only_thematic=only_thematic))
        return [p["title"] for p in out], c.prompts

    titles, prompts = run(True)
    assert titles == ["Night Rain"]
    assert "Do NOT create a catch-all" in str(prompts)
    titles, prompts = run(False)
    assert titles == ["Night Rain", "Everything Else"]
    assert "Try to cover all" in str(prompts)
