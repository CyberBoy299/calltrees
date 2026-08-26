"""The registry of named CDR providers.

You query several in-house providers that all supply the same kind of call
rows, but each names its fields differently. A catalog entry pairs the
transport details (`SourceConfig`) with that provider's own field mapping
(`FieldMap`), so adding or re-pointing a provider is a config change, never a
code change.

Split by responsibility:

    provider.py   CdrProvider -- one configured provider (the entity)
    catalog.py    ProviderCatalog -- lookup over the loaded providers
    loader.py     CatalogLoader -- providers.json + ${ENV_VAR} -> ProviderCatalog
"""

from .catalog import ProviderCatalog
from .loader import CatalogLoader, load_catalog
from .provider import CdrProvider, PrefixRouteConfig

__all__ = [
    "CatalogLoader",
    "CdrProvider",
    "PrefixRouteConfig",
    "ProviderCatalog",
    "load_catalog",
]
