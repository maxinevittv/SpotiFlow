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

from app import clustering, db, discovery, enrichment, spotify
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
    redirect_uri: str | None = None


class AnalyzePayload(BaseModel):
    playlist_ids: list[str] = Field(min_length=1)
    mode: str = "vibes"
    num_clusters: int = Field(default=8, ge=2, le=20)
    force_refresh: bool = False
    enrich_bpm: bool = False
    exclude_presets: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    allow_overlap: bool = True
    min_cluster_size: int = Field(default=30, ge=1, le=500)
    max_tracks: int | None = Field(default=None, ge=5, le=2000)
    max_duration_minutes: int | None = Field(default=None, ge=10, le=600)
    limit_mode: str = "split"


class ReclusterPayload(BaseModel):
    playlist_ids: list[str] = Field(min_length=1)
    mode: str = "vibes"
    num_clusters: int = Field(default=8, ge=2, le=20)
    split_large_buckets: bool = False
    exclude_presets: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    allow_overlap: bool = True
    min_cluster_size: int = Field(default=30, ge=1, le=500)
    max_tracks: int | None = Field(default=None, ge=5, le=2000)
    max_duration_minutes: int | None = Field(default=None, ge=10, le=600)
    limit_mode: str = "split"


class TagsLookupPayload(BaseModel):
    playlist_ids: list[str] = Field(default_factory=list)


class PlaylistCreateItem(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = ""
    track_uris: list[str] = Field(min_length=1)
    public: bool = False


class CreatePlaylistsPayload(BaseModel):
    playlists: list[PlaylistCreateItem] = Field(min_length=1)


class AddTracksPayload(BaseModel):
    track_uris: list[str] = Field(min_length=1)


class DiscoverPayload(BaseModel):
    playlist_ids: list[str] = Field(default_factory=list)
    seed_artists: list[str] = Field(default_factory=list)
    limit: int = Field(default=24, ge=5, le=50)
    exclude_presets: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    exclude_items: list[DiscoverExcludeItem] = Field(default_factory=list)

class DiscoverExcludeItem(BaseModel):
    id: str = ""
    artist: str = ""
    name: str = ""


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


async def _run_analyze_job(job_id: str, payload: AnalyzePayload) -> None:
    job = _JOBS[job_id]
    try:
        playlists_by_id = {p["id"]: p for p in db.list_playlists()}
        total_playlists = len(payload.playlist_ids)

        for idx, pid in enumerate(payload.playlist_ids, start=1):
            p_meta = playlists_by_id.get(pid) or {}
            p_name = p_meta.get("name") or pid
            cached_count = int(p_meta.get("cached_count") or 0)
            expected_count = int(p_meta.get("track_count") or 0)

            needs_fetch = payload.force_refresh or cached_count == 0 or (
                expected_count > 0 and cached_count < expected_count * 0.9
            )
            if needs_fetch:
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
        job["phase"] = "clustering"
        job["message"] = "Układam tematyczne playlisty..."
        result = clustering.cluster_tracks(
            enriched_tracks,
            mode=payload.mode,
            num_clusters=payload.num_clusters,
            min_cluster_size=payload.min_cluster_size,
            exclude_presets=payload.exclude_presets,
            exclude_keywords=payload.exclude_keywords,
            allow_overlap=payload.allow_overlap,
            max_tracks=payload.max_tracks,
            max_duration_minutes=payload.max_duration_minutes,
            limit_mode=payload.limit_mode,
        )
        result["enrichment_stats"] = enrich_stats
        job["result"] = result
        job["phase"] = "done"
        job["done"] = True
        job["message"] = f"Gotowe! Utworzono {len(result['clusters'])} grup tematycznych."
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
    return clustering.cluster_tracks(
        tracks,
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
    )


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
    try:
        recs = await discovery.discover_recommendations(
            seed_tracks=seed_tracks,
            seed_artists=payload.seed_artists or None,
            limit=payload.limit,
            resolve_spotify=True,
            exclude_presets=payload.exclude_presets,
            exclude_keywords=payload.exclude_keywords,
            exclude_items=[item.model_dump() for item in payload.exclude_items],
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