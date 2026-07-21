"""The configured CDR services.

This is what lets the frontend show a picker without knowing anything about
your network: it asks which services exist and how each one names its fields.
Secrets (headers, tokens) are never included -- see ServicePreset.public().
"""

from __future__ import annotations

from fastapi import APIRouter

from ..dependencies import RegistryDep
from ..schemas import ServiceView

router = APIRouter(tags=["services"])


@router.get("/services", response_model=list[ServiceView])
def list_services(registry: RegistryDep) -> list[ServiceView]:
    return [ServiceView(**preset.public()) for preset in registry.all()]
