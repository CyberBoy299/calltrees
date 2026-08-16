"""Identity cards: who a number belongs to, from an external directory.

A CDR feed knows a number and, at best, a line of free text about the party --
the *identification*. That is enough to label a row and not enough to recognise
a person. This package asks a directory service for a **card** instead: a
picture, a display name, a line of context, tags, and however many labelled
fields the service wants to send, all of it optional.

**Off unless switched on**, the same three switches as tree scores:

1. `config/identity.json` absent, or `"enabled": false` -> off for the
   deployment, and `GET /api/health` says so, so the UI hides the control.
2. `"identify": false` on a build request (the default) -> off for that build.
3. No cards in the result -> the views show a party exactly as they always did.

`engine/identity.py` holds the pure planning and folding; nothing there imports
this, and the arrow never points back.
"""

from .client import IdentityFetch, IdentityFetcher
from .config import (
    IdentityConfig,
    IdentityConfigLoader,
    RequestShape,
    ResponseShape,
    load_identity_config,
    load_identity_config_or_disable,
)

__all__ = [
    "IdentityConfig",
    "IdentityConfigLoader",
    "IdentityFetch",
    "IdentityFetcher",
    "RequestShape",
    "ResponseShape",
    "load_identity_config",
    "load_identity_config_or_disable",
]
