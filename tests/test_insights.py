from app import insights, regions


def _row(tid, playlist="P1", name=None, artist="Artist", **extra):
    r = {
        "id": tid,
        "uri": f"spotify:track:{tid}",
        "name": name or f"Track {tid}",
        "primary_artist": artist,
        "artists": [artist],
        "playlist_id": playlist,
        "source_playlist_name": f"Playlist {playlist}",
        "duration_ms": 180000,
        "release_year": 2015,
        "artist_genres": [],
        "artist_tags": [],
        "track_tags": [],
    }
    r.update(extra)
    return r


def test_repeated_tracks_across_playlists_and_within_one():
    rows = [
        _row("a", "P1"), _row("a", "P2"), _row("a", "P3"),   # pomost w 3 playlistach
        _row("b", "P1"), _row("b", "P1"),                      # kopia w jednej playliście
        _row("c", "P1"),                                       # unikat
    ]
    rep = {d["id"]: d for d in insights.find_repeated_tracks(rows)}
    assert set(rep) == {"a", "b"}
    assert rep["a"]["playlist_count"] == 3 and rep["a"]["occurrences"] == 3
    assert rep["b"]["playlist_count"] == 1 and rep["b"]["occurrences"] == 2
    assert insights.find_repeated_tracks(rows)[0]["id"] == "a"  # najwięcej playlist na górze


def test_liked_songs_do_not_create_bridges():
    rows = [_row("a", "P1"), _row("a", insights.LIKED_PLAYLIST_ID), _row("b", "P1"), _row("b", "P2")]
    rep = {d["id"] for d in insights.find_repeated_tracks(rows)}
    assert rep == {"b"}


def test_duration_and_top_artists_use_unique_tracks():
    rows = [_row("a", "P1"), _row("a", "P2"), _row("b", "P1", artist="Other"), _row("c", "P1")]
    res = insights.compute_library_insights(rows)
    assert res["unique_tracks"] == 3 and res["total_rows"] == 4
    assert res["duration"]["minutes"] == 9 and res["duration"]["days"] == 0
    assert res["top_artists"][0] == {"artist": "Artist", "tracks": 2}


def test_mood_buckets_only_count_measured_tracks():
    rows = [
        _row("s", af_valence=0.1, af_energy=0.2),
        _row("h", af_valence=0.9, af_energy=0.9),
        _row("n", af_valence=0.5, af_energy=0.6),
        _row("x"),  # bez danych — nie wchodzi do procentów
    ]
    res = insights.compute_library_insights(rows)
    assert res["valence"]["measured"] == 3
    pct = {b["key"]: b["pct"] for b in res["valence"]["buckets"]}
    assert pct["sad"] == pct["happy"] == pct["neutral"] == 33.3
    assert {b["key"]: b["count"] for b in res["energy"]["buckets"]} == {"calm": 1, "mid": 1, "high": 1}


def test_decades_and_missing_years():
    rows = [_row("a", release_year=1975), _row("b", release_year=1994), _row("c", release_year=2023), _row("d", release_year=None)]
    res = insights.compute_library_insights(rows)
    counts = {b["key"]: b["count"] for b in res["decades"]["buckets"]}
    assert res["decades"]["with_year"] == 3
    assert counts["pre1980"] == counts["1990s"] == counts["2020s"] == 1


def test_countries_prefer_ai_and_fall_back_to_tags():
    rows = [
        _row("a", artist="Taco Hemingway", artist_genres=["rap"]),            # AI: PL
        _row("b", artist="Yoasobi", artist_genres=["indie rock"]),            # AI: JP
        _row("c", artist="Nieznany", artist_genres=["j-pop", "anime"]),       # brak AI -> tagi: JP
        _row("d", artist="Somebody", artist_genres=["indie rock"]),               # nic -> nieznane
        _row("e", artist="Mystery", artist_genres=["polish hip hop"]),        # AI "??" -> tagi: PL
    ]
    ai = {"taco hemingway": "PL", "yoasobi": "JP", "mystery": regions.UNKNOWN}
    res = insights.compute_library_insights(rows, ai)["countries"]
    counts = {b["code"]: b["count"] for b in res["buckets"]}
    assert counts == {"PL": 2, "JP": 2}
    assert (res["known"], res["unknown"], res["via_ai"], res["via_tags"]) == (4, 1, 2, 2)
    assert res["artists_total"] == 5 and res["artists_unresolved"] == 2  # "nieznany", "somebody"


def test_countries_group_tail_into_other():
    rows = [_row(str(i), artist=f"Art{i}") for i in range(10)]
    ai = {f"art{i}": code for i, code in enumerate(["PL"] * 3 + ["US", "GB", "FR", "DE", "JP", "KR", "SE", "NO"][:7])}
    res = insights.compute_library_insights(rows, ai)["countries"]
    assert len(res["buckets"]) == insights.COUNTRY_TOP_N
    assert res["other"]["count"] == res["known"] - sum(b["count"] for b in res["buckets"])


def test_empty_input_does_not_crash():
    res = insights.compute_library_insights([])
    assert res["unique_tracks"] == 0 and res["valence"]["measured"] == 0


def test_parse_country_response_validates_codes():
    text = 'Sure: [{"i":0,"c":"pl"},{"i":1,"c":"UK"},{"i":2,"c":null},{"i":3,"c":"Poland"},{"i":9,"c":"US"}]'
    assert regions.parse_country_response(text, {0, 1, 2, 3}) == {0: "PL", 1: "GB", 2: "??", 3: "??"}
    assert regions.parse_country_response("nie json", {0}) == {}


def test_country_from_tags():
    assert regions.country_from_tags(["polish hip hop", "mood_sad"]) == "PL"
    assert regions.country_from_tags(["k-pop"]) == "KR"
    assert regions.country_from_tags(["latino", "pop"]) == regions.LATAM
    assert regions.country_from_tags(["mood_polish_vibes_xx", "rock"]) is None
