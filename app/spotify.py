"""2026-compliant Spotify Web API client with OAuth 2.0 PKCE."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
import time
from typing import Any, Callable
from urllib.parse import urlencode

import httpx

from app import db
from app.config import SPOTIFY_SCOPES, load_config

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API_BASE = "https://api.spotify.com/v1"

# In-memory PKCE state store keyed by OAuth `state`
_PKCE_STATES: dict[str, dict[str, Any]] = {}

_RATE_LIMIT_UNTIL: float = 0.0
_LAST_REQUEST_AT: float = 0.0
_REQUEST_LOCK: asyncio.Lock | None = None

class SpotifyAPIError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _generate_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_authorize_url() -> str:
    cfg = load_config()
    if not cfg.spotify_client_id:
        raise SpotifyAPIError("Brak Spotify Client ID w konfiguracji.", 400)

    state = secrets.token_urlsafe(24)
    verifier, challenge = _generate_pkce_pair()
    _PKCE_STATES[state] = {
        "verifier": verifier,
        "created_at": time.time(),
    }
    # Clean stale states older than 15 min
    cutoff = time.time() - 900
    for key in [k for k, v in _PKCE_STATES.items() if v["created_at"] < cutoff]:
        _PKCE_STATES.pop(key, None)

    params = {
        "client_id": cfg.spotify_client_id,
        "response_type": "code",
        "redirect_uri": cfg.redirect_uri,
        "scope": SPOTIFY_SCOPES,
        "state": state,
        "code_challenge_method": "S256",
        "code_challenge": challenge,
        "show_dialog": "false",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


async def exchange_code_for_token(code: str, state: str) -> dict:
    cfg = load_config()
    pkce = _PKCE_STATES.pop(state, None)
    if not pkce:
        raise SpotifyAPIError("Nieprawidłowy lub wygasły parametr state OAuth.", 400)

    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": cfg.redirect_uri,
        "client_id": cfg.spotify_client_id,
        "code_verifier": pkce["verifier"],
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(TOKEN_URL, data=payload)
        if resp.status_code != 200:
            raise SpotifyAPIError(f"Błąd autoryzacji Spotify: {resp.text}", resp.status_code)
        token_data = resp.json()

    expires_at = time.time() + int(token_data.get("expires_in", 3600))
    db.save_auth_state(
        access_token=token_data["access_token"],
        refresh_token=token_data.get("refresh_token"),
        expires_at=expires_at,
    )
    me = await get_current_user()
    db.save_auth_state(
        access_token=token_data["access_token"],
        refresh_token=token_data.get("refresh_token"),
        expires_at=expires_at,
        user_id=me.get("id"),
        display_name=me.get("display_name") or me.get("id"),
        product=me.get("product"),
    )
    return me


async def _refresh_access_token(refresh_token: str) -> str:
    cfg = load_config()
    if not cfg.spotify_client_id:
        raise SpotifyAPIError("Brak Spotify Client ID.", 401)
    payload = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": cfg.spotify_client_id,
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(TOKEN_URL, data=payload)
        if resp.status_code != 200:
            raise SpotifyAPIError(f"Nie udało się odświeżyć tokenu Spotify: {resp.text}", resp.status_code)
        data = resp.json()

    expires_at = time.time() + int(data.get("expires_in", 3600))
    db.save_auth_state(
        access_token=data["access_token"],
        refresh_token=data.get("refresh_token"),
        expires_at=expires_at,
    )
    return data["access_token"]


async def get_valid_access_token() -> str:
    auth = db.get_auth_state()
    if not auth or not auth.get("access_token"):
        raise SpotifyAPIError("Konto Spotify nie jest jeszcze połączone.", 401)
    if (auth.get("expires_at") or 0) - 60 < time.time():
        if not auth.get("refresh_token"):
            raise SpotifyAPIError("Sesja Spotify wygasła. Zaloguj się ponownie.", 401)
        return await _refresh_access_token(auth["refresh_token"])
    return auth["access_token"]


async def _api_request(
    client: httpx.AsyncClient,
    method: str,
    path_or_url: str,
    params: dict | None = None,
    json_body: dict | None = None,
    max_retries: int = 4,
) -> dict | list | None:
    global _RATE_LIMIT_UNTIL, _LAST_REQUEST_AT, _REQUEST_LOCK
    if _REQUEST_LOCK is None:
        _REQUEST_LOCK = asyncio.Lock()

    url = path_or_url if path_or_url.startswith("http") else f"{API_BASE}{path_or_url}"

    for attempt in range(max_retries + 1):
        async with _REQUEST_LOCK:
            now = time.time()
            if _RATE_LIMIT_UNTIL > now:
                wait = _RATE_LIMIT_UNTIL - now
                if wait > 90:
                    mins = max(1, round(wait / 60))
                    raise SpotifyAPIError(
                        f"Spotify tymczasowo zablokowało zapytania (429). Odczekaj ok. {mins} min "
                        f"({int(wait)} s) i nie zaznaczaj „Odśwież cache”, jeśli playlisty są już w bazie.",
                        429,
                    )
                await asyncio.sleep(wait)

            # Łagodne tempo (ok. 5 zapytań/s) chroni przed blokadą serii w Development Mode
            since_last = time.time() - _LAST_REQUEST_AT
            if since_last < 0.18:
                await asyncio.sleep(0.18 - since_last)

            token = await get_valid_access_token()
            headers = {"Authorization": f"Bearer {token}"}
            resp = await client.request(method, url, headers=headers, params=params, json=json_body)
            _LAST_REQUEST_AT = time.time()

        if resp.status_code == 401 and attempt == 0:
            auth = db.get_auth_state()
            if auth and auth.get("refresh_token"):
                await _refresh_access_token(auth["refresh_token"])
                continue

        if resp.status_code == 429:
            try:
                retry_after = float(resp.headers.get("Retry-After", "5"))
            except ValueError:
                retry_after = 5.0
            _RATE_LIMIT_UNTIL = max(_RATE_LIMIT_UNTIL, time.time() + retry_after + 0.5)
            if retry_after > 90:
                mins = max(1, round(retry_after / 60))
                raise SpotifyAPIError(
                    f"Spotify ograniczyło zapytania (429). Odczekaj ok. {mins} min ({int(retry_after)} s). "
                    "Wskazówka: jeśli masz już pobrane playlisty lub CSV z Exportify, nie zaznaczaj „Odśwież cache”.",
                    429,
                )
            await asyncio.sleep(retry_after + 0.5)
            continue

        if resp.status_code == 204:
            return None

        if resp.status_code >= 400:
            detail = resp.text
            try:
                err_json = resp.json()
                detail = err_json.get("error", {}).get("message", detail)
            except Exception:
                pass
            raise SpotifyAPIError(detail, resp.status_code)

        return resp.json()

    raise SpotifyAPIError("Przekroczono limit zapytań Spotify API (429). Odczekaj 1–2 minuty.", 429)


async def get_current_user() -> dict:
    async with httpx.AsyncClient(timeout=20.0) as client:
        data = await _api_request(client, "GET", "/me")
        return data if isinstance(data, dict) else {}


def parse_playlist_summary(raw: dict, current_user_id: str) -> dict:
    """Parse Spotify playlist object supporting both 2026 (`items`) and legacy (`tracks`) shapes."""
    owner = raw.get("owner") or {}
    owner_id = owner.get("id", "")
    items_meta = raw.get("items") if isinstance(raw.get("items"), dict) else raw.get("tracks")
    total_count = 0
    if isinstance(items_meta, dict):
        total_count = int(items_meta.get("total") or 0)
    images = raw.get("images") or []
    image_url = images[0].get("url", "") if images and isinstance(images[0], dict) else ""

    return {
        "id": raw["id"],
        "name": raw.get("name") or "Bez nazwy",
        "description": raw.get("description") or "",
        "owner_id": owner_id,
        "owner_name": owner.get("display_name") or owner_id,
        "is_owned": bool(current_user_id and owner_id == current_user_id),
        "is_collaborative": bool(raw.get("collaborative")),
        "is_public": bool(raw.get("public")),
        "track_count": total_count,
        "image_url": image_url,
        "snapshot_id": raw.get("snapshot_id") or "",
    }


def parse_playlist_track_entry(entry: dict) -> dict | None:
    """Parse a playlist item entry supporting both 2026 (`item`) and legacy (`track`) keys."""
    if not isinstance(entry, dict):
        return None
    if entry.get("is_local"):
        return None
    track = entry.get("item") or entry.get("track")
    if not isinstance(track, dict):
        return None
    track_id = track.get("id")
    uri = track.get("uri") or ""
    # Skip podcast episodes or unavailable tracks
    if not track_id or not uri.startswith("spotify:track:"):
        return None

    artists_raw = track.get("artists") or []
    artists = [a.get("name", "").strip() for a in artists_raw if a.get("name")]
    if not artists:
        artists = ["Unknown Artist"]
    primary_artist_obj = artists_raw[0] if artists_raw else {}

    album = track.get("album") or {}
    release_date = album.get("release_date") or ""
    release_year = None
    if len(release_date) >= 4 and release_date[:4].isdigit():
        release_year = int(release_date[:4])

    album_images = album.get("images") or []
    image_url = album_images[-1].get("url", "") if album_images else ""
    if len(album_images) >= 2:
        image_url = album_images[1].get("url", image_url)

    ext_ids = track.get("external_ids") or {}

    return {
        "id": track_id,
        "uri": uri,
        "name": track.get("name") or "Unknown Track",
        "artists": artists,
        "primary_artist": artists[0],
        "primary_artist_id": primary_artist_obj.get("id", ""),
        "album_name": album.get("name") or "",
        "release_year": release_year,
        "duration_ms": track.get("duration_ms"),
        "image_url": image_url,
        "isrc": ext_ids.get("isrc"),
        "added_at": entry.get("added_at") or "",
    }


async def sync_user_playlists() -> list[dict]:
    me = await get_current_user()
    user_id = me.get("id", "")
    playlists: list[dict] = []

    async with httpx.AsyncClient(timeout=25.0) as client:
        next_url: str | None = "/me/playlists?limit=50"
        while next_url:
            page = await _api_request(client, "GET", next_url)
            if not isinstance(page, dict):
                break
            for raw in page.get("items") or []:
                if raw and raw.get("id"):
                    playlists.append(parse_playlist_summary(raw, user_id))
            next_url = page.get("next")

        # Also check Liked Songs count and expose as an optional virtual playlist
        try:
            liked_page = await _api_request(client, "GET", "/me/tracks?limit=1")
            liked_total = int(liked_page.get("total") or 0) if isinstance(liked_page, dict) else 0
            playlists.insert(
                0,
                {
                    "id": "__liked_songs__",
                    "name": "❤️ Polubione utwory (Liked Songs)",
                    "description": "Twoja biblioteka polubionych utworów",
                    "owner_id": user_id,
                    "owner_name": me.get("display_name") or user_id,
                    "is_owned": True,
                    "is_collaborative": False,
                    "is_public": False,
                    "track_count": liked_total,
                    "image_url": "",
                    "snapshot_id": f"liked-{liked_total}",
                },
            )
        except SpotifyAPIError:
            pass

    db.upsert_playlists(playlists)
    return db.list_playlists()


async def fetch_playlist_tracks(
    playlist_id: str,
    progress_cb: Callable[[int, int | None], None] | None = None,
) -> list[dict]:
    tracks: list[dict] = []
    async with httpx.AsyncClient(timeout=30.0) as client:
        if playlist_id == "__liked_songs__":
            next_url: str | None = "/me/tracks?limit=50"
        else:
            next_url = f"/playlists/{playlist_id}/items?limit=50&additional_types=track"

        used_legacy_fallback = False
        while next_url:
            try:
                page = await _api_request(client, "GET", next_url)
            except SpotifyAPIError as exc:
                if (
                    not used_legacy_fallback
                    and playlist_id != "__liked_songs__"
                    and exc.status_code == 404
                ):
                    used_legacy_fallback = True
                    next_url = f"/playlists/{playlist_id}/tracks?limit=50&additional_types=track"
                    continue
                raise

            if not isinstance(page, dict):
                break
            total = page.get("total")
            for entry in page.get("items") or []:
                parsed = parse_playlist_track_entry(entry)
                if parsed:
                    tracks.append(parsed)
            if progress_cb:
                progress_cb(len(tracks), total)
            next_url = page.get("next")

    db.replace_playlist_tracks(playlist_id, tracks)
    return tracks


async def create_playlist_with_tracks(
    name: str,
    description: str,
    track_uris: list[str],
    public: bool = False,
) -> dict:
    """Create a playlist via 2026 POST /me/playlists and add tracks in batches of 100."""
    unique_uris = list(dict.fromkeys(u for u in track_uris if u.startswith("spotify:track:")))
    async with httpx.AsyncClient(timeout=30.0) as client:
        created = await _api_request(
            client,
            "POST",
            "/me/playlists",
            json_body={
                "name": name[:100],
                "description": description[:300],
                "public": public,
            },
        )
        if not isinstance(created, dict) or not created.get("id"):
            raise SpotifyAPIError("Nie udało się utworzyć playlisty.", 500)

        playlist_id = created["id"]
        use_legacy = False
        for idx in range(0, len(unique_uris), 100):
            batch = unique_uris[idx : idx + 100]
            endpoint = (
                f"/playlists/{playlist_id}/tracks"
                if use_legacy
                else f"/playlists/{playlist_id}/items"
            )
            try:
                await _api_request(client, "POST", endpoint, json_body={"uris": batch})
            except SpotifyAPIError as exc:
                if not use_legacy and exc.status_code in (400, 404):
                    use_legacy = True
                    await _api_request(
                        client,
                        "POST",
                        f"/playlists/{playlist_id}/tracks",
                        json_body={"uris": batch},
                    )
                else:
                    raise

    return {
        "id": created["id"],
        "name": created.get("name", name),
        "url": (created.get("external_urls") or {}).get("spotify", ""),
        "added_count": len(unique_uris),
    }


async def add_tracks_to_playlist(playlist_id: str, track_uris: list[str]) -> int:
    unique_uris = list(dict.fromkeys(u for u in track_uris if u.startswith("spotify:track:")))
    if not unique_uris:
        return 0
    async with httpx.AsyncClient(timeout=30.0) as client:
        use_legacy = False
        for idx in range(0, len(unique_uris), 100):
            batch = unique_uris[idx : idx + 100]
            endpoint = (
                f"/playlists/{playlist_id}/tracks"
                if use_legacy
                else f"/playlists/{playlist_id}/items"
            )
            try:
                await _api_request(client, "POST", endpoint, json_body={"uris": batch})
            except SpotifyAPIError as exc:
                if not use_legacy and exc.status_code in (400, 404):
                    use_legacy = True
                    await _api_request(
                        client,
                        "POST",
                        f"/playlists/{playlist_id}/tracks",
                        json_body={"uris": batch},
                    )
                else:
                    raise
    return len(unique_uris)


async def search_spotify_track(artist: str, title: str) -> dict | None:
    """Search Spotify for a track, strictly respecting Feb 2026 limit<=10 cap."""
    clean_title = title.split("(")[0].split(" - ")[0].strip() or title
    query = f"track:{clean_title} artist:{artist}"
    async with httpx.AsyncClient(timeout=15.0) as client:
        data = await _api_request(
            client,
            "GET",
            "/search",
            params={"q": query, "type": "track", "limit": 5},
        )
        items = ((data or {}).get("tracks") or {}).get("items") or []
        if not items:
            # Simpler fallback search
            data = await _api_request(
                client,
                "GET",
                "/search",
                params={"q": f"{artist} {clean_title}", "type": "track", "limit": 5},
            )
            items = ((data or {}).get("tracks") or {}).get("items") or []
        if not items:
            return None
        best = items[0]
        album = best.get("album") or {}
        images = album.get("images") or []
        return {
            "id": best["id"],
            "uri": best["uri"],
            "name": best["name"],
            "artists": [a["name"] for a in (best.get("artists") or []) if a.get("name")],
            "image_url": images[1]["url"] if len(images) >= 2 else (images[0]["url"] if images else ""),
            "spotify_url": (best.get("external_urls") or {}).get("spotify", ""),
        }


async def get_top_artists_and_tracks() -> tuple[list[dict], list[dict]]:
    async with httpx.AsyncClient(timeout=20.0) as client:
        artists_resp = await _api_request(
            client,
            "GET",
            "/me/top/artists",
            params={"limit": 20, "time_range": "medium_term"},
        )
        tracks_resp = await _api_request(
            client,
            "GET",
            "/me/top/tracks",
            params={"limit": 20, "time_range": "medium_term"},
        )
        artists = (artists_resp or {}).get("items") or []
        tracks = (tracks_resp or {}).get("items") or []
        return artists, tracks
