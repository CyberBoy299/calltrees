"""The configured CDR providers.

This is what lets the frontend show a picker without knowing anything about
your network: it asks which providers exist and how each one names its fields.
Secrets (headers, tokens) are never included -- see CdrProvider.public().
"""

from __future__ import annotations

from fastapi import APIRouter

from ..dependencies import CatalogDep
from ..schemas import ProviderView

router = APIRouter(tags=["providers"])


@router.get("/providers", response_model=list[ProviderView])
def list_providers(catalog: CatalogDep) -> list[ProviderView]:
    return [ProviderView(**provider.public()) for provider in catalog.all()]
