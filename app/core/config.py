"""Centralized application configuration.

Reads settings from environment variables (loaded from .env by main.py).
ADK 2.0 expects GOOGLE_API_KEY to be set in os.environ for Gemini access.
"""

import os


def get_model_name() -> str:
    """Return the configured Gemini model name.

    Falls back to 'gemini-2.0-flash' if GOOGLE_GENAI_MODEL is not set.
    """
    return os.environ.get("GOOGLE_GENAI_MODEL", "gemini-2.0-flash")


def get_log_level() -> str:
    """Return the configured log level.

    Falls back to 'INFO' if LOG_LEVEL is not set.
    """
    return os.environ.get("LOG_LEVEL", "INFO").upper()
