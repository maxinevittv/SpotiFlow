"""Configuration management for SpotiFlow."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, asdict
from pathlib import Path
from dotenv import load_dotenv

if getattr(sys, "frozen", False):
    # W spakowanym .exe zasoby (static) są w _MEIPASS, a dane zapisujemy obok .exe
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    RESOURCE_DIR = BASE_DIR

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_FILE = DATA_DIR / "config.json"
DB_PATH = DATA_DIR / "cache.db"

load_dotenv(BASE_DIR / ".env")

DEFAULT_REDIRECT_URI = "http://127.0.0.1:8888/callback"
DEFAULT_LLM_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_LLM_MODEL = "z-ai/glm-5.3-flash"
SPOTIFY_SCOPES = (
    "playlist-read-private "
    "playlist-read-collaborative "
    "playlist-modify-private "
    "playlist-modify-public "
    "user-library-read "
    "user-top-read"
)


@dataclass
class AppConfig:
    spotify_client_id: str = ""
    spotify_client_secret: str = ""
    redirect_uri: str = DEFAULT_REDIRECT_URI
    lastfm_api_key: str = ""
    llm_api_key: str = ""
    llm_base_url: str = DEFAULT_LLM_BASE_URL
    llm_model: str = DEFAULT_LLM_MODEL
    port: int = 8888

    def to_public_dict(self) -> dict:
        return {
            "has_spotify_client_id": bool(self.spotify_client_id.strip()),
            "spotify_client_id_masked": _mask(self.spotify_client_id),
            "has_spotify_client_secret": bool(self.spotify_client_secret.strip()),
            "redirect_uri": self.redirect_uri,
            "has_lastfm_api_key": bool(self.lastfm_api_key.strip()),
            "has_llm_api_key": bool(self.llm_api_key.strip()),
            "llm_base_url": self.llm_base_url,
            "llm_model": self.llm_model,
            "port": self.port,
        }


def _mask(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}...{value[-4:]}"


def load_config() -> AppConfig:
    file_data: dict = {}
    if CONFIG_FILE.exists():
        try:
            file_data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            file_data = {}

    return AppConfig(
        spotify_client_id=(
            file_data.get("spotify_client_id")
            or os.getenv("SPOTIFY_CLIENT_ID", "")
        ).strip(),
        spotify_client_secret=(
            file_data.get("spotify_client_secret")
            or os.getenv("SPOTIFY_CLIENT_SECRET", "")
        ).strip(),
        redirect_uri=(
            file_data.get("redirect_uri")
            or os.getenv("SPOTIFY_REDIRECT_URI", DEFAULT_REDIRECT_URI)
        ).strip(),
        lastfm_api_key=(
            file_data.get("lastfm_api_key")
            or os.getenv("LASTFM_API_KEY", "")
        ).strip(),
        llm_api_key=(
            file_data.get("llm_api_key")
            or os.getenv("LLM_API_KEY", "")
            or os.getenv("OPENROUTER_API_KEY", "")
        ).strip(),
        llm_base_url=(
            file_data.get("llm_base_url")
            or os.getenv("LLM_BASE_URL", DEFAULT_LLM_BASE_URL)
        ).strip(),
        llm_model=(
            file_data.get("llm_model")
            or os.getenv("LLM_MODEL", DEFAULT_LLM_MODEL)
        ).strip(),
        port=int(file_data.get("port") or os.getenv("PORT", "8888")),
    )


def save_config(updates: dict) -> AppConfig:
    current = load_config()
    data = asdict(current)
    for key in (
        "spotify_client_id", "spotify_client_secret", "redirect_uri", "lastfm_api_key",
        "llm_api_key", "llm_base_url", "llm_model",
    ):
        if key in updates and updates[key] is not None:
            data[key] = str(updates[key]).strip()
    if "port" in updates and updates["port"] is not None:
        data["port"] = int(updates["port"])
    CONFIG_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return load_config()
