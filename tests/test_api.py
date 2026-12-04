from fastapi.testclient import TestClient

from app import config, db, main


def test_api_status_and_config_isolated(tmp_path, monkeypatch):
    test_db = tmp_path / "test.db"
    test_cfg = tmp_path / "config.json"

    monkeypatch.setattr(config, "CONFIG_FILE", test_cfg)
    monkeypatch.setattr(db, "DB_PATH", test_db)

    # Ensure default DB calls use patched DB_PATH
    orig_init = db.init_db
    orig_get_auth = db.get_auth_state
    orig_list_pl = db.list_playlists
    monkeypatch.setattr(db, "init_db", lambda db_path=test_db: orig_init(test_db))
    monkeypatch.setattr(db, "get_auth_state", lambda db_path=test_db: orig_get_auth(test_db))
    monkeypatch.setattr(db, "list_playlists", lambda db_path=test_db: orig_list_pl(test_db))

    with TestClient(main.app) as client:
        r_home = client.get("/")
        assert r_home.status_code == 200
        assert "SpotiFlow" in r_home.text

        r_status = client.get("/api/status")
        assert r_status.status_code == 200
        body = r_status.json()
        assert body["auth"]["connected"] is False

        r_cfg = client.post(
            "/api/config",
            json={"spotify_client_id": "test_client_123456"},
        )
        assert r_cfg.status_code == 200
        assert r_cfg.json()["config"]["has_spotify_client_id"] is True


def test_insights_endpoint_returns_dna_and_repeats(monkeypatch):
    def row(tid, pid):
        return {
            "id": tid, "uri": f"spotify:track:{tid}", "name": tid, "primary_artist": "A", "artists": ["A"],
            "playlist_id": pid, "source_playlist_name": pid, "duration_ms": 60000, "release_year": 2020,
            "artist_genres": [], "artist_tags": [], "track_tags": [],
        }

    monkeypatch.setattr(db, "get_tracks_for_playlists", lambda ids, *a, **k: [row("x", "P1"), row("x", "P2"), row("y", "P1")])
    client = TestClient(main.app)
    res = client.post("/api/insights", json={"playlist_ids": ["P1", "P2"]})
    assert res.status_code == 200
    body = res.json()
    assert body["unique_tracks"] == 2
    assert [d["id"] for d in body["repeated_tracks"]] == ["x"]
