"""Service settings, read from the environment.

Everything a deployment needs to vary -- where the service registry lives, who
may call the API, which origins the browser app is served from -- is an
environment variable, so one image drops onto any internal network unchanged.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache

__all__ = ["Settings", "get_settings"]

ENV_PREFIX = "CALLTREES_"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(ENV_PREFIX + name, default).strip()


def _split(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    # Where the server listens.
    host: str = "127.0.0.1"
    port: int = 8000
    # Logging: "text" (readable) or "json" (one object per line, for Filebeat).
    log_level: str = "info"
    log_format: str = "text"
    # Path to the JSON registry of named CDR services.
    registry_path: str = "config/providers.json"
    # Path to the LLM config that drives the experimental layer summaries.
    # A missing file means the feature is off -- see llm/config.py.
    llm_config_path: str = "config/llm.json"
    # Path to the scoring-service config that drives per-tree scores. A missing
    # file means the feature is off -- see scoring/config.py.
    scoring_config_path: str = "config/scoring.json"
    # Path to the identity-service config that puts a card to a number, and to
    # the speech-to-text config. Missing file, feature off -- same rule again.
    identity_config_path: str = "config/identity.json"
    transcripts_config_path: str = "config/transcripts.json"
    # Built frontend to serve at "/". Ignored when the directory does not
    # exist, which is the normal case in both deployments that matter: in
    # development vite serves the UI itself and proxies /api here, and in a
    # cluster the UI is a container of its own. It stays for the third case --
    # one process on a laptop, or an air-gapped box where two is one too many
    # -- and the default is where `npm run build` puts it relative to THIS
    # directory, since the service runs from `backend/`.
    frontend_dir: str = "../frontend/dist"
    # When set, every /api request must carry this in X-API-Key.
    api_key: str | None = None
    # Browser origins allowed to call the API. "*" is fine on a closed network.
    cors_origins: list[str] = field(default_factory=lambda: ["*"])
    # Concurrent builds. Each job occupies one thread for its whole run.
    max_workers: int = 4
    # Finished jobs are dropped once older than this, so memory stays bounded.
    job_ttl_seconds: float = 3600.0
    max_jobs: int = 200

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            host=_env("HOST", "127.0.0.1"),
            port=int(_env("PORT", "8000")),
            log_level=_env("LOG_LEVEL", "info"),
            log_format=_env("LOG_FORMAT", "text"),
            registry_path=_env("REGISTRY", "config/providers.json"),
            llm_config_path=_env("LLM_CONFIG", "config/llm.json"),
            scoring_config_path=_env("SCORING_CONFIG", "config/scoring.json"),
            identity_config_path=_env("IDENTITY_CONFIG", "config/identity.json"),
            transcripts_config_path=_env(
                "TRANSCRIPTS_CONFIG", "config/transcripts.json"
            ),
            frontend_dir=_env("FRONTEND", "../frontend/dist"),
            api_key=_env("API_KEY") or None,
            cors_origins=_split(_env("CORS_ORIGINS", "*")) or ["*"],
            max_workers=int(_env("MAX_WORKERS", "4")),
            job_ttl_seconds=float(_env("JOB_TTL_SECONDS", "3600")),
            max_jobs=int(_env("MAX_JOBS", "200")),
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings.from_env()
