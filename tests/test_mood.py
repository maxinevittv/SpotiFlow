import asyncio

from app import clustering, db, mood


def _track(idx, name=None, genres=("Pop",), bpm=None, **extra):
    t = {
        "id": f"m_{idx}",
        "uri": f"spotify:track:m_{idx}",
        "name": name or f"Track {idx}",
        "artists": [f"Artist{idx % 4}"],
        "primary_artist": f"Artist{idx % 4}",
        "album_name": f"Album {idx}",
        "release_year": 2021,
        "duration_ms": 200000,
        "image_url": "",
        "bpm": bpm,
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


def test_sad_pop_track_leaves_light_bucket_when_mood_is_known():
    happy = [_track(i, mood_valence=0.85, mood_energy=0.7, mood_source="llm") for i in range(12)]
    sad = [_track(i, mood_valence=0.15, mood_energy=0.3, mood_source="llm") for i in range(12, 24)]
    res = clustering.cluster_tracks(happy + sad, mode="vibes", min_cluster_size=5, allow_overlap=False)

    for t in happy:
        assert _where(res, t["id"]) == {"serotonin_boost"}
    for t in sad:
        assert _where(res, t["id"]) == {"late_night_chill"}


def test_pop_without_any_mood_signal_still_lands_in_light_bucket():
    tracks = [_track(i) for i in range(12)]
    res = clustering.cluster_tracks(tracks, mode="vibes", min_cluster_size=5, allow_overlap=False)
    assert {c["cluster_id"] for c in res["clusters"]} == {"serotonin_boost"}


def test_sad_title_words_are_enough_without_llm():
    sad = [_track(i, name=f"Tears and Goodbye {i}") for i in range(10)]
    neutral = [_track(i, name=f"Song {i}") for i in range(10, 20)]
    res = clustering.cluster_tracks(sad + neutral, mode="vibes", min_cluster_size=5, allow_overlap=False)
    for t in sad:
        assert "serotonin_boost" not in _where(res, t["id"])
    for t in neutral:
        assert _where(res, t["id"]) == {"serotonin_boost"}


def test_moods_mode_also_moves_sad_tracks_out_of_pop_bucket():
    sad = [_track(i, mood_valence=0.1, mood_energy=0.2, mood_source="llm", genres=("Pop", "Chillout")) for i in range(10)]
    pop = [_track(i, mood_valence=0.8, mood_energy=0.7, mood_source="llm") for i in range(10, 20)]
    res = clustering.cluster_tracks(sad + pop, mode="moods", min_cluster_size=5, allow_overlap=False)
    for t in sad:
        assert "pop" not in _where(res, t["id"])
    for t in pop:
        assert _where(res, t["id"]) == {"pop"}


def test_heuristic_mood_signals():
    assert mood.estimate_mood(_track(1, name="Crying in the Rain")).valence < 0.4
    assert mood.estimate_mood(_track(2, name="Smutna piosenka")).valence < 0.4
    assert mood.estimate_mood(_track(3, name="Dancing in the Sunshine")).valence > 0.65
    assert mood.estimate_mood(_track(4, artist_tags=["melancholic"])).valence < 0.4
    assert mood.estimate_mood(_track(5)).valence is None
    assert mood.estimate_mood(_track(6, genres=("Ambient",), bpm=70)).energy < 0.3
    assert mood.estimate_mood(_track(7, genres=("Techno",), bpm=140)).energy > 0.8


def test_cached_llm_mood_wins_over_heuristics():
    m = mood.estimate_mood(_track(1, name="Dancing in the Sunshine", mood_valence=0.1, mood_energy=0.2, mood_source="llm"))
    assert (m.valence, m.energy, m.source) == (0.1, 0.2, "llm")


def test_parse_llm_response_is_strict():
    text = (
        "Here you go:\n```json\n"
        '[{"i": 0, "valence": 1.7, "energy": 0.4, "tags": ["sad", "not-a-tag", "dark"]},'
        ' {"i": 1, "valence": "high", "energy": null, "tags": []},'
        ' {"i": 99, "valence": 0.5, "energy": 0.5, "tags": []},'
        ' "garbage"]\n```'
    )
    parsed = mood.parse_llm_response(text, {0, 1, 2})
    assert set(parsed) == {0, 1}
    assert parsed[0] == {"valence": 1.0, "energy": 0.4, "tags": ["sad", "dark"]}
    assert parsed[1] == {"valence": None, "energy": None, "tags": []}
    assert mood.parse_llm_response("no json here", {0}) == {}
    assert mood.parse_llm_response("[not valid json]", {0}) == {}


# --- warstwa LLM: OpenRouter / API zgodne z OpenAI oraz Anthropic ---------------------------------

class _Resp:
    def __init__(self, status, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def json(self):
        return self._payload


class _FakeClient:
    def __init__(self, resp):
        self.resp = resp
        self.calls = []

    async def post(self, url, headers=None, json=None):
        self.calls.append((url, headers, json))
        return self.resp


_REPLY = '[{"i":0,"valence":0.1,"energy":0.2,"tags":["sad"]},{"i":1,"valence":null,"energy":null,"tags":[]}]'
OPENROUTER = "https://openrouter.ai/api/v1"


def _openai_reply(text):
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


def _capture_saves(monkeypatch):
    saved = []
    monkeypatch.setattr(
        db, "save_track_mood",
        lambda track_id, valence, energy, tags=None, source="llm", db_path=None: saved.append((track_id, valence, energy, tags, source)),
    )
    return saved


def test_label_tracks_via_openrouter_saves_results_and_skips_cached(monkeypatch):
    saved = _capture_saves(monkeypatch)
    client = _FakeClient(_Resp(200, _openai_reply(_REPLY)))
    tracks = [_track(0), _track(1), _track(2, mood_source="llm", mood_valence=0.5, mood_energy=0.5)]

    stats = asyncio.run(
        mood.label_tracks_with_llm(tracks, "sk-test", model="vendor/cheap-model", base_url=OPENROUTER, client=client)
    )

    assert stats == {"requested": 2, "labeled": 1, "unknown": 1, "error": None}
    assert saved == [("m_0", 0.1, 0.2, ["sad"], "llm"), ("m_1", None, None, [], "llm")]
    url, headers, body = client.calls[0]
    assert url == "https://openrouter.ai/api/v1/chat/completions"
    assert headers["Authorization"] == "Bearer sk-test"
    assert body["model"] == "vendor/cheap-model"
    assert body["messages"][0]["role"] == "system" and body["temperature"] == 0

    again = asyncio.run(
        mood.label_tracks_with_llm([_track(0, mood_source="llm")], "sk-test", client=_FakeClient(_Resp(200)))
    )
    assert again["requested"] == 0


def test_anthropic_base_url_uses_messages_api(monkeypatch):
    _capture_saves(monkeypatch)
    client = _FakeClient(_Resp(200, {"content": [{"type": "text", "text": _REPLY}]}))
    stats = asyncio.run(
        mood.label_tracks_with_llm(
            [_track(0), _track(1)], "sk-ant-test", model="some-model", base_url="https://api.anthropic.com", client=client
        )
    )
    assert stats["labeled"] == 1 and stats["error"] is None
    url, headers, body = client.calls[0]
    assert url == "https://api.anthropic.com/v1/messages"
    assert headers["x-api-key"] == "sk-ant-test" and "anthropic-version" in headers
    assert "system" in body and body["messages"][0]["role"] == "user"


def test_build_endpoint_variants():
    assert mood.build_endpoint("https://openrouter.ai/api/v1/") == "https://openrouter.ai/api/v1/chat/completions"
    assert mood.build_endpoint("https://x.example/v1/chat/completions") == "https://x.example/v1/chat/completions"
    assert mood.build_endpoint("https://api.anthropic.com/v1") == "https://api.anthropic.com/v1/messages"
    assert mood.build_endpoint("") == "https://openrouter.ai/api/v1/chat/completions"


def test_rejected_key_is_reported(monkeypatch):
    _capture_saves(monkeypatch)
    stats = asyncio.run(mood.label_tracks_with_llm([_track(0)], "bad-key", client=_FakeClient(_Resp(401))))
    assert "401" in stats["error"] and stats["labeled"] == 0


def test_out_of_credits_is_reported(monkeypatch):
    _capture_saves(monkeypatch)
    stats = asyncio.run(mood.label_tracks_with_llm([_track(0)], "k", client=_FakeClient(_Resp(402))))
    assert "środków" in stats["error"]


def test_unknown_model_message_from_provider_is_shown(monkeypatch):
    _capture_saves(monkeypatch)
    resp = _Resp(400, {"error": {"message": "No endpoints found for vendor/typo"}})
    stats = asyncio.run(mood.label_tracks_with_llm([_track(0)], "k", model="vendor/typo", client=_FakeClient(resp)))
    assert "No endpoints found for vendor/typo" in stats["error"]
    assert "model" in stats["error"].lower()


def test_junk_reply_from_cheap_model_is_reported(monkeypatch):
    saved = _capture_saves(monkeypatch)
    client = _FakeClient(_Resp(200, _openai_reply("Sorry, I can't help with that.")))
    stats = asyncio.run(mood.label_tracks_with_llm([_track(0), _track(1)], "k", client=client))
    assert saved == []
    assert "nie zwrócił" in stats["error"]


def test_no_api_key_means_no_requests():
    client = _FakeClient(_Resp(200))
    stats = asyncio.run(mood.label_tracks_with_llm([_track(0)], "", client=client))
    assert stats["requested"] == 0 and client.calls == []


def test_mood_cache_roundtrip_does_not_block_bpm_enrichment(tmp_path):
    path = tmp_path / "t.db"
    db.init_db(path)
    track = {"id": "x1", "uri": "spotify:track:x1", "name": "Song", "artists": ["A"], "primary_artist": "A"}
    db.replace_playlist_tracks("pl", [track], db_path=path)

    db.save_track_mood("x1", 0.2, 0.3, ["sad"], source="llm", db_path=path)
    row = db.get_tracks_for_playlists(["pl"], db_path=path)[0]
    assert (row["mood_valence"], row["mood_energy"], row["mood_tags"], row["mood_source"]) == (0.2, 0.3, ["sad"], "llm")
    assert row["track_enriched_at"] is None  # BPM/podglądy nadal się dociągną

    db.save_track_enrichment("x1", bpm=90.0, db_path=path)
    row = db.get_tracks_for_playlists(["pl"], db_path=path)[0]
    assert row["bpm"] == 90.0 and row["mood_valence"] == 0.2
    assert row["track_enriched_at"] is not None
