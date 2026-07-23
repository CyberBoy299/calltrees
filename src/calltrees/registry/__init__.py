"""The registry of named CDR services.

You query several in-house services that all supply the same kind of call
rows, but each names its fields differently. A registry entry pairs the
transport details (`SourceConfig`) with that service's own field mapping
(`FieldMap`), so adding or re-pointing a service is a config change, never a
code change.

Split by responsibility:

    presets.py    ServicePreset -- one configured service (the entity)
    registry.py   ServiceRegistry -- lookup over loaded presets
    loader.py     RegistryLoader -- services.json + ${ENV_VAR} -> ServiceRegistry
"""

from .loader import RegistryLoader, load_registry
from .presets import ServicePreset
from .registry import ServiceRegistry

__all__ = ["RegistryLoader", "ServicePreset", "ServiceRegistry", "load_registry"]
