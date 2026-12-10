"""Runtime configuration and environment helpers."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
STATIC_DIR = Path(__file__).resolve().parent / "static"

DEFAULT_GEMINI_MODEL = "gemini-3.6-flash"
GEMINI_FALLBACK_MODELS = [
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
]


def get_data_dir() -> Path:
    """Return the active data directory, honoring RESUME_ENGINE_DATA_DIR if set."""
    override = os.environ.get("RESUME_ENGINE_DATA_DIR", "").strip()
    return Path(override) if override else DATA_DIR


def get_gemini_api_key() -> str:
    """Return the configured Gemini API key from environment."""
    return os.environ.get("GEMINI_API_KEY", "").strip()


def get_gemini_model() -> str:
    """Return the primary Gemini model name."""
    return os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL


def get_gemini_vertexai() -> bool:
    """Return whether Vertex AI mode is enabled via GEMINI_VERTEXAI."""
    raw = os.environ.get("GEMINI_VERTEXAI", "false").strip().lower()
    return raw in {"1", "true", "yes", "on"}
