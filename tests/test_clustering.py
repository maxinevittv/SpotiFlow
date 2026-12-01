from app import clustering


def _make_track(idx: int, artist: str, genres: list[str], bpm: float | None = None, year: int = 2020, playlist: str = "Mix"):
    return {
        "id": f"t_{idx}",
        "uri": f"spotify:track:t_{idx}",
        "name": f"Song {idx}",
        "artists": [artist],
        "primary_artist": artist,
        "album_name": f"Album {idx}",
        "release_year": year,
        "duration_ms": 200000,
        "image_url": "",
        "bpm": bpm,
        "preview_url": None,
        "artist_genres": genres,
        "artist_tags": [],
        "track_tags": [],
        "playlist_id": playlist,
        "source_playlist_name": playlist,
    }


def test_cluster_tracks_moods_and_dedupe():
    tracks = []
    for i in range(15):
        tracks.append(_make_track(i, f"TechnoArtist{i % 3}", ["Techno", "Electronic"], bpm=132, playlist="P1"))
    for i in range(15, 30):
        tracks.append(_make_track(i, f"RockArtist{i % 3}", ["Indie Rock", "Alternative"], bpm=115, playlist="P2"))
    for i in range(30, 42):
        tracks.append(_make_track(i, f"ChillArtist{i % 3}", ["Ambient", "Chillout"], bpm=78, playlist="P2"))

    # Add exact duplicate across playlists
    dup = _make_track(0, "TechnoArtist0", ["Techno", "Electronic"], bpm=132, playlist="P2")
    tracks.append(dup)

    res = clustering.cluster_tracks(tracks, mode="moods", min_cluster_size=5)
    assert res["total_unique_tracks"] == 42
    assert res["duplicates"]["exact_duplicate_instances"] == 1
    titles = [c["title"] for c in res["clusters"]]
    assert any("Elektronika" in t for t in titles)
    assert any("Rock" in t for t in titles)
    assert any("Chill" in t for t in titles)


def test_cluster_tracks_auto_kmeans():
    tracks = []
    for i in range(25):
        tracks.append(_make_track(i, f"Rapper{i % 4}", ["Hip-Hop", "Trap"], bpm=140, year=2022))
    for i in range(25, 50):
        tracks.append(_make_track(i, f"JazzMan{i % 4}", ["Jazz", "Soul"], bpm=85, year=1998))

    res = clustering.cluster_tracks(tracks, mode="auto", num_clusters=2, min_cluster_size=5)
    assert len(res["clusters"]) == 2
    assert sum(c["track_count"] for c in res["clusters"]) == 50
