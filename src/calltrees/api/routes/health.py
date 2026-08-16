"""Liveness and a little context.

Deliberately outside the API-key check so a load balancer can probe it.
"""

from __future__ import annotations

from fastapi import APIRouter

from calltrees import __version__

from ..dependencies import BuildsDep, CatalogDep
from ..schemas import HealthView

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthView)
def health(catalog: CatalogDep, builds: BuildsDep) -> HealthView:
    return HealthView(
        status="ok",
        version=__version__,
        providers=len(catalog),
        jobs=len(builds),
        features={
            "summaries": builds.summaries_available(),
            "scores": builds.scores_available(),
            "identities": builds.identities_available(),
            "transcripts": builds.transcripts_available(),
        },
    )
