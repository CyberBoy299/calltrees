"""Request and response shapes -- the wire contract.

These mirror the library's dataclasses (`TreeParams`, `SourceConfig`,
`FieldMap`) rather than inventing a second vocabulary -- the field names on the
wire are the field names in the domain, so the registry, the UI and an API
call all read the same.
"""

from .builds import (
    BuildCreated,
    BuildParams,
    BuildRequest,
    FieldMapModel,
    FormatName,
    InlineSource,
    JobView,
    LangName,
)
from .health import HealthView
from .providers import ProviderView

__all__ = [
    "BuildCreated",
    "BuildParams",
    "BuildRequest",
    "FieldMapModel",
    "FormatName",
    "HealthView",
    "InlineSource",
    "JobView",
    "LangName",
    "ProviderView",
]
