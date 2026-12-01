from app import spotify


def test_parse_playlist_summary_2026_items_shape():
    raw = {
        "id": "pl_1",
        "name": "Big Mix",
        "description": "Test",
        "owner": {"id": "user_1", "display_name": "Kuba"},
        "collaborative": False,
        "public": True,
        "items": {"total": 1234},
        "images": [{"url": "https://img.example/cover.jpg"}],
        "snapshot_id": "snap1",
    }
    parsed = spotify.parse_playlist_summary(raw, current_user_id="user_1")
    assert parsed["is_owned"] is True
    assert parsed["track_count"] == 1234
    assert parsed["image_url"] == "https://img.example/cover.jpg"


def test_parse_playlist_track_entry_2026_and_legacy():
    entry_2026 = {
        "added_at": "2026-05-01T10:00:00Z",
        "is_local": False,
        "item": {
            "id": "tr_1",
            "uri": "spotify:track:tr_1",
            "name": "Digital Love",
            "artists": [{"id": "ar_1", "name": "Daft Punk"}],
            "album": {
                "name": "Discovery",
                "release_date": "2001-03-12",
                "images": [{"url": "lg"}, {"url": "md"}, {"url": "sm"}],
            },
            "duration_ms": 298000,
            "external_ids": {"isrc": "GBDUW0000059"},
        },
    }
    parsed = spotify.parse_playlist_track_entry(entry_2026)
    assert parsed is not None
    assert parsed["id"] == "tr_1"
    assert parsed["primary_artist"] == "Daft Punk"
    assert parsed["release_year"] == 2001
    assert parsed["isrc"] == "GBDUW0000059"
    assert parsed["image_url"] == "md"

    # Legacy `track` key + skip episode & local file
    entry_episode = {
        "is_local": False,
        "track": {"id": "ep_1", "uri": "spotify:episode:ep_1", "name": "Podcast"},
    }
    assert spotify.parse_playlist_track_entry(entry_episode) is None
    assert spotify.parse_playlist_track_entry({"is_local": True, "item": {"id": "x"}}) is None
