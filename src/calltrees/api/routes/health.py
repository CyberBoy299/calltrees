"""Liveness and a little context.

Deliberately outside the API-key check so a load balancer can probe it.
"""

from __future__ import annotations

from fastapi import APIRouter

from calltrees import __version__

from ..dependencies import BuildsDep, RegistryDep
from ..schemas import HealthView

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthView)
def health(registry: RegistryDep, builds: BuildsDep) -> HealthView:
    return HealthView(
        status="ok",
        version=__version__,
        services=len(registry),
        jobs=len(builds),
    )
