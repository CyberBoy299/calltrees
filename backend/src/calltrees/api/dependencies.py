"""Depends() providers: how routes reach the application's state.

Routes never touch `request.app.state` directly -- they declare one of the
annotated dependencies below. That keeps every route's needs visible in its
signature and gives tests a single seam to substitute fakes through FastAPI's
dependency_overrides.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from ..builds import BuildService
from ..registry import ProviderCatalog
from ..settings import Settings

__all__ = ["BuildsDep", "CatalogDep", "SettingsDep"]


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_catalog(request: Request) -> ProviderCatalog:
    return request.app.state.catalog


def get_builds(request: Request) -> BuildService:
    return request.app.state.builds


SettingsDep = Annotated[Settings, Depends(get_settings)]
CatalogDep = Annotated[ProviderCatalog, Depends(get_catalog)]
BuildsDep = Annotated[BuildService, Depends(get_builds)]
