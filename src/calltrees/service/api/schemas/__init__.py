"""Request and response shapes -- the wire contract.

These mirror the library's dataclasses (`TreeParams`, `SourceConfig`,
`FieldMap`) rather than inventing a second vocabulary -- the field names on the
wire are the field names in the domain, so a config file, a CLI invocation and
an API call all read the same.
"""

from .builds import (
    BuildCreated,
    BuildParams,
    BuildRequest,
    FieldMapModel,
    FormatName,
    InlineSource,
    JobView,
)
from .health import HealthView
from .services import ServiceView

__all__ = [
    "BuildCreated",
    "BuildParams",
    "BuildRequest",
    "FieldMapModel",
    "FormatName",
    "HealthView",
    "InlineSource",
    "JobView",
    "ServiceView",
]
