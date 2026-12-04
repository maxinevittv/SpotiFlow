"""FastAPI backend for SpotiFlow."""

from __future__ import annotations

import asyncio
import secrets
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import clustering, db, discovery, enrichment, insights, mood, regions, spotify
from app.config import RESOURCE_DIR, load_config, save_config

STATIC_DIR = RESOURCE_DIR / "static"

# In-memory background job tracker
_JOBS: dict[str, dict[str, Any]] = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="SpotiFlow", version="1.0.0", lifespan=lifespan)
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class ConfigPayload(BaseModel):
    spotify_client_id: str | None = None
    lastfm_api_key: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None
    redirect_uri: str | None = None


class AnalyzePayload(BaseModel):
    playlist_ids: list[str] = Field(min_length=1)
    mode: str = "ai_vibes"
    num_clusters: int = Field(default=8, ge=2, le=20)
    force_refresh: bool = False
    enrich_bpm: bool = False
    llm_mood: bool = True
    only_thematic: bool = True
    exclude_presets: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    allow_overlap: bool = True
    min_cluster_size: int = Field(default=30, ge=1, le=500)
    max_tracks: int | None = Field(default=None, ge=5, le=2000)
    max_duration_minutes: int | None = Field(default=None, ge=10, le=600)
    limit_mode: str = "split"
    score_threshold: float = Field(default=2.0, ge=0.5, le=3.5)
    use_artist_rule: bool = True


class ReclusterPayload(BaseModel):
    only_thematic: bool = True
    playlist_ids: list[str] = Field(min_length=1)
    mode: str = "ai_vibes"
    num_clusters: int = Field(default=8, ge=2, le=20)
    split_large_buckets: bool = False
    exclude_presets: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    allow_overlap: bool = True
    min_cluster_size: int = Field(default=30, ge=1, le=500)
    max_tracks: int | None = Field(default=None, ge=5, le=2000)
    max_duration_minutes: int | None = Field(default=None, ge=10, le=600)
    limit_mode: str = "split"
    score_threshold: float = Field(default=2.0, ge=0.5, le=3.5)
    use_artist_rule: bool = True

class TagsLookupPayload(BaseModel):
    playlist_ids: list[str] = Field(default_factory=list)


class ExportifyFileItem(BaseModel):
    filename: str = ""
    content: str = ""


class ExportifyImportPayload(BaseModel):
    files: list[ExportifyFileItem] = Field(min_length=1)


class ClusterNameInput(BaseModel):
    cluster_id: str
    title: str = ""
    description: str = ""
    track_count: int = 0
    top_tags: list[str] = Field(default_factory=list)
    sample_artists: list[str] = Field(default_factory=list)
    sample_tracks: list[str] = Field(default_factory=list)
    bpm_avg: int | None = None
    year_range: str = ""
    avg_valence: float | None = None
    avg_energy: float | None = None
    popularity_avg: float | None = None
    danceability_avg: float | None = None
    acousticness_avg: float | None = None


class NameClustersPayload(BaseModel):
    clusters: list[ClusterNameInput] = Field(min_length=1)
    avoid_names: list[str] = Field(default_factory=list)


class PlaylistCreateItem(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = ""
    track_uris: list[str] = Field(min_length=1)
    public: bool = False


class CreatePlaylistsPayload(BaseModel):
    playlists: list[PlaylistCreateItem] = Field(min_length=1)


class AddTracksPayload(BaseModel):
    track_uris: list[str] = Field(min_length=1)


class DiscoverExcludeItem(BaseModel):
    id: str = ""
    artist: str = ""
    name: str = ""


class DiscoverPayload(BaseModel):
    playlist_ids: list[str] = Field(default_factory=list)
    seed_artists: list[str] = Field(default_factory=list)
    seed_track_ids: list[str] = Field(default_factory=list, max_length=400)
    limit: int = Field(default=24, ge=5, le=50)
    exclude_presets: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    exclude_items: list[DiscoverExcludeItem] = Field(default_factory=list)


class BanPayload(BaseModel):
    track_id: str = Field(min_length=1)
    bucket_key: str = Field(min_length=1)

class InsightsPayload(BaseModel):
    playlist_ids: list[str] = Field(min_length=1)


class CountriesPayload(BaseModel):
    playlist_ids: list[str] = Field(min_length=1)
    force_refresh: bool = False


class PinPayload(BaseModel):
    target_type: str = Field(default="track", pattern="^(track|artist)$")
    target_key: str = Field(min_length=1)
    bucket_key: str = Field(min_length=1)

@app.get("/")
async def index():
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h1>SpotiFlow UI missing</h1>", status_code=404)
    return FileResponse(index_path)


@app.get("/api/status")
async def get_status():
    cfg = load_config()
    auth = db.get_auth_state()
    playlists = db.list_playlists()
    return {
        "config": cfg.to_public_dict(),
        "auth": {
            "connected": bool(auth and auth.get("access_token")),
            "user_id": auth.get("user_id") if auth else None,
            "display_name": auth.get("display_name") if auth else None,
            "product": auth.get("product") if auth else None,
        },
        "playlists_count": len(playlists),
        "exclusion_presets": clustering.list_exclusion_presets(),
        "buckets": clustering.list_buckets(),
        "feedback_count": db.count_track_bans() + db.count_pins(),
    }


@app.post("/api/config")
async def update_config(payload: ConfigPayload):
    cfg = save_config(payload.model_dump())
    return {"ok": True, "config": cfg.to_public_dict()}


@app.get("/api/auth/login")
async def auth_login():
    try:
        url = spotify.build_authorize_url()
    except spotify.SpotifyAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return RedirectResponse(url)


@app.get("/callback")
async def auth_callback(code: str | None = None, state: str | None = None, error: str | None = None):
    if error:
        return HTMLResponse(
            f"""
            <html><body style="font-family:sans-serif;background:#121212;color:#fff;padding:40px;">
            <h2>Logowanie Spotify przerwane</h2>
            <p>Powód: <code>{error}</code></p>
            <p><a href="/" style="color:#1db954;">Wróć do SpotiFlow</a></p>
            </body></html>
            """,
            status_code=400,
        )
    if not code or not state:
        raise HTTPException(status_code=400, detail="Brak parametrów code/state w callbacku.")
    try:
        await spotify.exchange_code_for_token(code, state)
    except spotify.SpotifyAPIError as exc:
        return HTMLResponse(
            f"""
            <html><body style="font-family:sans-serif;background:#121212;color:#fff;padding:40px;">
            <h2>Błąd połączenia ze Spotify</h2>
            <p>{exc}</p>
            <p><a href="/" style="color:#1db954;">Wróć do SpotiFlow</a></p>
            </body></html>
            """,
            status_code=exc.status_code,
        )
    return RedirectResponse("/")


@app.post("/api/auth/logout")
async def auth_logout():
    db.clear_auth_state()
    return {"ok": True}


@app.get("/api/playlists")
async def list_playlists():
    return {"playlists": db.list_playlists()}


@app.post("/api/playlists/sync")
async def sync_playlists():
    try:
        playlists = await spotify.sync_user_playlists()
    except spotify.SpotifyAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"playlists": playlists}


@app.post("/api/import/exportify")
async def import_exportify(payload: ExportifyImportPayload):
    all_rows: dict[str, dict] = {}
    for f in payload.files:
        for row in enrichment.parse_exportify_csv(f.content):
            prev = all_rows.setdefault(row["id"], row)
            if prev is not row:  # ten sam utwór w kilku plikach — uzupełniamy braki
                for k, v in row.items():
                    if prev.get(k) in (None, "", []) and v not in (None, "", []):
                        prev[k] = v
                prev["tags"] = list(dict.fromkeys((prev.get("tags") or []) + (row.get("tags") or [])))
    if not all_rows:
        raise HTTPException(status_code=400, detail="Nie znaleziono prawidłowych utworów w przesłanych plikach CSV.")
    stats = db.save_exportify_rows(list(all_rows.values()))
    return {"ok": True, **stats}


async def _cluster_with_mode(
    tracks: list[dict],
    mode: str,
    num_clusters: int,
    min_cluster_size: int,
    split_large_buckets: bool,
    exclude_presets: list[str],
    exclude_keywords: list[str],
    allow_overlap: bool,
    max_tracks: int | None,
    max_duration_minutes: int | None,
    limit_mode: str,
    bans: dict[str, set[str]],
    only_thematic: bool = False,
    score_threshold: float = 2.0, 
    use_artist_rule: bool = True, 
    pins: tuple[dict[str, str], dict[str, str]] | None = None,
) -> dict:
    cfg = load_config()
    ai_note: str | None = None
    if mode == "ai_vibes" and not cfg.llm_api_key:
        ai_note = "Tryb AI Moods wymaga klucza w ⚙️ Ustawieniach — użyłam grupowania offline (Nastroje & Energia)."
    if mode == "ai_vibes" and cfg.llm_api_key:
        kept, _ = clustering.filter_excluded_tracks(
            clustering._dedupe_tracks(tracks),
            exclude_presets=exclude_presets,
            exclude_keywords=exclude_keywords,
        )
        if kept:
            micro_summaries, id_to_tracks = clustering.build_mood_micro_groups(kept)
            existing_names = [
                p["name"]
                for p in db.list_playlists()
                if p.get("is_owned") and p.get("id") != "__liked_songs__" and p.get("name")
            ]
            try:
                ai_plan = await mood.design_dynamic_mood_playlists(
                    micro_groups=micro_summaries,
                    existing_playlist_names=existing_names,
                    target_count=num_clusters,
                    allow_overlap=allow_overlap,
                    only_thematic=only_thematic,
                    api_key=cfg.llm_api_key,
                    model=cfg.llm_model,
                    base_url=cfg.llm_base_url,
                )
            except mood.MoodLLMError as exc:
                ai_plan = []
                ai_note = f"AI nie zwróciło planu playlist ({exc}) — użyłam grupowania offline."
            else:
                if not ai_plan:
                    ai_note = "AI nie zwróciło użytecznego planu playlist (spróbuj ponownie albo zmień model) — użyłam grupowania offline."
            if ai_plan:
                return clustering.assemble_ai_clusters(
                    raw_tracks=tracks,
                    ai_plan=ai_plan,
                    id_to_tracks=id_to_tracks,
                    min_cluster_size=min_cluster_size,
                    exclude_presets=exclude_presets,
                    exclude_keywords=exclude_keywords,
                    max_tracks=max_tracks,
                    max_duration_minutes=max_duration_minutes,
                    limit_mode=limit_mode,
                    allow_overlap=allow_overlap,
                    only_thematic=only_thematic,
                    score_threshold=score_threshold, 
                    use_artist_rule=use_artist_rule, 
                    micro_summaries=micro_summaries,
                )

    effective_mode = "vibes" if mode == "ai_vibes" else mode
    result = clustering.cluster_tracks(
        tracks,
        mode=effective_mode,
        num_clusters=num_clusters,
        min_cluster_size=min_cluster_size,
        split_large_buckets=split_large_buckets,
        exclude_presets=exclude_presets,
        exclude_keywords=exclude_keywords,
        allow_overlap=allow_overlap,
        max_tracks=max_tracks,
        max_duration_minutes=max_duration_minutes,
        limit_mode=limit_mode,
        bans=bans,
        only_thematic=only_thematic,
        score_threshold=score_threshold, 
        use_artist_rule=use_artist_rule, 
        pins=pins
    )
    if ai_note:
        result["ai_note"] = ai_note
    return result


async def _run_analyze_job(job_id: str, payload: AnalyzePayload) -> None:
    job = _JOBS[job_id]
    try:
        playlists_by_id = {p["id"]: p for p in db.list_playlists()}
        total_playlists = len(payload.playlist_ids)

        for idx, pid in enumerate(payload.playlist_ids, start=1):
            p_meta = playlists_by_id.get(pid) or {}
            p_name = p_meta.get("name") or pid
            if db.playlist_needs_fetch(p_meta, payload.force_refresh):
                job["phase"] = "fetching"
                job["message"] = f"Pobieram playlistę ({idx}/{total_playlists}): {p_name}..."
                job["current"] = idx - 1
                job["total"] = total_playlists

                def _on_fetch(done_tracks: int, total_tracks: int | None):
                    t_label = f"/{total_tracks}" if total_tracks else ""
                    job["message"] = (
                        f"Pobieram ({idx}/{total_playlists}) {p_name}: {done_tracks}{t_label} utworów..."
                    )

                await spotify.fetch_playlist_tracks(pid, progress_cb=_on_fetch)

        tracks = db.get_tracks_for_playlists(payload.playlist_ids)
        job["phase"] = "enriching"
        job["message"] = f"Analizuję gatunki i klimaty dla {len(tracks)} utworów..."
        job["current"] = 0
        job["total"] = 1

        def _on_enrich(stage: str, done: int, total: int):
            job["current"] = done
            job["total"] = max(total, 1)
            if stage == "artists":
                job["message"] = f"Rozpoznaję gatunki i tagi artystów: {done}/{total}..."
            else:
                job["message"] = f"Pobieram BPM i podglądy audio: {done}/{total}..."

        enrich_stats = await enrichment.enrich_playlist_tracks(
            tracks,
            enrich_track_bpm=payload.enrich_bpm,
            max_track_details=1500,
            force_refresh=payload.force_refresh,
            progress_cb=_on_enrich,
        )

        # Reload tracks with enrichment attached
        enriched_tracks = db.get_tracks_for_playlists(payload.playlist_ids)

        cfg = load_config()
        mood_stats = None
        if payload.llm_mood and cfg.llm_api_key:
            job["phase"] = "mood"
            job["message"] = "Oceniam nastrój utworów..."
            job["current"] = 0
            job["total"] = 1

            def _on_mood(done: int, total: int):
                job["current"] = done
                job["total"] = max(total, 1)
                job["message"] = f"Oceniam nastrój utworów: {done}/{total}..."

            mood_stats = await mood.label_tracks_with_llm(
                enriched_tracks,
                cfg.llm_api_key,
                model=cfg.llm_model,
                base_url=cfg.llm_base_url,
                force_refresh=payload.force_refresh,
                progress_cb=_on_mood,
            )
            enriched_tracks = db.get_tracks_for_playlists(payload.playlist_ids)

        job["phase"] = "clustering"
        job["message"] = "Układam tematyczne playlisty..."
        result = await _cluster_with_mode(
            tracks=enriched_tracks,
            mode=payload.mode,
            num_clusters=payload.num_clusters,
            min_cluster_size=payload.min_cluster_size,
            split_large_buckets=False,
            exclude_presets=payload.exclude_presets,
            exclude_keywords=payload.exclude_keywords,
            allow_overlap=payload.allow_overlap,
            max_tracks=payload.max_tracks,
            max_duration_minutes=payload.max_duration_minutes,
            limit_mode=payload.limit_mode,
            bans=db.get_track_bans(),
            only_thematic=payload.only_thematic,
            score_threshold=payload.score_threshold,
            use_artist_rule=payload.use_artist_rule,
            pins=db.get_pins(),
        )
        result["enrichment_stats"] = enrich_stats
        result["mood_stats"] = mood_stats
        job["result"] = result
        job["phase"] = "done"
        job["done"] = True
        job["message"] = f"Gotowe! Utworzono {len(result['clusters'])} grup tematycznych."
        if mood_stats and mood_stats.get("error"):
            job["message"] += f" Uwaga: {mood_stats['error']}"
    except Exception as exc:
        job["phase"] = "error"
        job["done"] = True
        job["error"] = str(exc)
        job["message"] = f"Błąd: {exc}"


@app.post("/api/analyze")
async def start_analyze(payload: AnalyzePayload):
    job_id = secrets.token_urlsafe(12)
    _JOBS[job_id] = {
        "job_id": job_id,
        "phase": "queued",
        "message": "Startuję analizę...",
        "current": 0,
        "total": 1,
        "done": False,
        "error": None,
        "result": None,
        "created_at": time.time(),
    }
    asyncio.create_task(_run_analyze_job(job_id, payload))
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
async def get_job_status(job_id: str):
    job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Nie znaleziono zadania.")
    return job


@app.post("/api/tags")
async def get_available_tags(payload: TagsLookupPayload):
    if not payload.playlist_ids:
        return {"tags": []}
    tracks = db.get_tracks_for_playlists(payload.playlist_ids)
    return {"tags": clustering.collect_available_tags(tracks)}


@app.post("/api/recluster")
async def recluster_cached(payload: ReclusterPayload):
    tracks = db.get_tracks_for_playlists(payload.playlist_ids)
    if not tracks:
        raise HTTPException(
            status_code=400,
            detail="Brak pobranych utworów dla wybranych playlist. Najpierw kliknij Analizuj.",
        )
    return await _cluster_with_mode(
        tracks=tracks,
        mode=payload.mode,
        num_clusters=payload.num_clusters,
        min_cluster_size=payload.min_cluster_size,
        split_large_buckets=payload.split_large_buckets,
        exclude_presets=payload.exclude_presets,
        exclude_keywords=payload.exclude_keywords,
        allow_overlap=payload.allow_overlap,
        max_tracks=payload.max_tracks,
        max_duration_minutes=payload.max_duration_minutes,
        limit_mode=payload.limit_mode,
        bans=db.get_track_bans(),
        only_thematic=payload.only_thematic,
        score_threshold=payload.score_threshold,
        use_artist_rule=payload.use_artist_rule,
        pins=db.get_pins(),
    )


@app.post("/api/insights")
async def library_insights(payload: InsightsPayload):
    """Audio DNA biblioteki + utwory powtarzające się w playlistach (z pominięciem wykluczeń i progów)."""
    rows = db.get_tracks_for_playlists(payload.playlist_ids)
    if not rows:
        raise HTTPException(
            status_code=400,
            detail="Brak pobranych utworów dla wybranych playlist. Najpierw kliknij Analizuj.",
        )
    keys = {(r.get("primary_artist") or "").strip().lower() for r in rows} - {""}
    result = insights.compute_library_insights(rows, db.get_artist_regions(keys))
    result["repeated_tracks"] = insights.find_repeated_tracks(rows)
    return result


@app.post("/api/insights/countries")
async def label_artist_countries(payload: CountriesPayload):
    """Rozpoznaje kraj pochodzenia wykonawców przez LLM (tylko tych, których jeszcze nie znamy)."""
    cfg = load_config()
    if not cfg.llm_api_key:
        raise HTTPException(status_code=400, detail="Rozpoznawanie krajów wymaga klucza API modelu AI (Ustawienia).")
    rows = db.get_tracks_for_playlists(payload.playlist_ids)
    if not rows:
        raise HTTPException(status_code=400, detail="Brak pobranych utworów. Najpierw kliknij Analizuj.")
    artists: dict[str, dict] = {}
    for r in rows:
        name = (r.get("primary_artist") or "").strip()
        key = name.lower()
        if key and key not in artists:
            artists[key] = {"name": name, "genres": list(r.get("artist_genres") or [])[:3]}
    cached = {} if payload.force_refresh else db.get_artist_regions(artists)
    # artyści, których model wcześniej pominął, nie mają wpisu — dostaną kolejną próbę
    targets = [a for k, a in artists.items() if k not in cached]
    stats = await regions.label_artists_with_llm(
        targets, cfg.llm_api_key, model=cfg.llm_model, base_url=cfg.llm_base_url
    )
    stats["total_artists"] = len(artists)
    return stats


@app.post("/api/clusters/name")
async def generate_names_for_clusters(payload: NameClustersPayload):
    cfg = load_config()
    existing_names = [
        p["name"]
        for p in db.list_playlists()
        if p.get("is_owned") and p.get("id") != "__liked_songs__" and p.get("name")
    ]
    try:
        names, used_llm = await mood.generate_cluster_names(
            clusters=[c.model_dump() for c in payload.clusters],
            existing_playlist_names=existing_names,
            avoid_names=payload.avoid_names,
            api_key=cfg.llm_api_key,
            model=cfg.llm_model,
            base_url=cfg.llm_base_url,
        )
    except mood.MoodLLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"names": names, "used_llm": used_llm}


@app.post("/api/feedback/ban")
async def ban_track_from_bucket(payload: BanPayload):
    """Zapamiętuje, że utwór nie pasuje do danej grupy — kolejne analizy go tam nie wstawią."""
    db.add_track_ban(payload.track_id, payload.bucket_key)
    return {"ok": True, "feedback_count": db.count_track_bans() + db.count_pins()}


@app.post("/api/feedback/pin")
async def pin_track_or_artist(payload: PinPayload):
    """Zapamiętuje ręczne przypisanie utworu lub artysty do wybranego koszyka."""
    db.add_pin(payload.target_type, payload.target_key, payload.bucket_key)
    return {"ok": True, "feedback_count": db.count_track_bans() + db.count_pins()}


@app.post("/api/feedback/clear")
async def clear_feedback():
    removed = db.clear_track_bans() + db.clear_pins()
    return {"ok": True, "removed": removed, "feedback_count": 0}


@app.post("/api/playlists/create")
async def create_playlists(payload: CreatePlaylistsPayload):
    created = []
    try:
        for item in payload.playlists:
            res = await spotify.create_playlist_with_tracks(
                name=item.name,
                description=item.description or "Posegregowane automatycznie w SpotiFlow",
                track_uris=item.track_uris,
                public=item.public,
            )
            created.append(res)
        await spotify.sync_user_playlists()
    except spotify.SpotifyAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"created": created}


@app.post("/api/playlists/{playlist_id}/add")
async def add_to_playlist(playlist_id: str, payload: AddTracksPayload):
    try:
        added = await spotify.add_tracks_to_playlist(playlist_id, payload.track_uris)
    except spotify.SpotifyAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"ok": True, "added_count": added}


@app.post("/api/discover")
async def discover_music(payload: DiscoverPayload):
    seed_tracks = (
        db.get_tracks_for_playlists(payload.playlist_ids) if payload.playlist_ids else None
    )
    mood_seed_tracks = db.get_tracks_by_ids(payload.seed_track_ids) if payload.seed_track_ids else None
    try:
        recs = await discovery.discover_recommendations(
            seed_tracks=seed_tracks,
            seed_artists=payload.seed_artists or None,
            limit=payload.limit,
            resolve_spotify=True,
            exclude_presets=payload.exclude_presets,
            exclude_keywords=payload.exclude_keywords,
            exclude_items=[item.model_dump() for item in payload.exclude_items],
            mood_seed_tracks=mood_seed_tracks,
        )
    except spotify.SpotifyAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"recommendations": recs}


@app.get("/api/tracks/{track_id}/preview")
async def get_track_preview(track_id: str, playlist_id: str | None = Query(default=None)):
    tracks = db.get_tracks_for_playlists([playlist_id]) if playlist_id else []
    target = next((t for t in tracks if t["id"] == track_id), None)
    if not target:
        with db.get_conn() as conn:
            row = conn.execute(
                """
                SELECT t.*, te.preview_url
                FROM tracks t
                LEFT JOIN track_enrichment te ON te.track_id = t.id
                WHERE t.id = ?
                """,
                (track_id,),
            ).fetchone()
            if row:
                target = dict(row)
    if not target:
        raise HTTPException(status_code=404, detail="Nie znaleziono utworu w bazie.")

    preview_url = await enrichment.fetch_lazy_track_preview(target)
    return {"track_id": track_id, "preview_url": preview_url}

