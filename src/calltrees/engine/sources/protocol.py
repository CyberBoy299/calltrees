"""The one interface the builder depends on.

Keeping this to a single method is deliberate: the builder must not know
whether calls come from memory, a file, or a rate-limited service, and a
narrow contract keeps new sources cheap to write and to fake in tests.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from ..domain import Call, Lookup

__all__ = ["CallSource"]


@runtime_checkable
class CallSource(Protocol):
    def fetch(
        self,
        numbers: Sequence[str],
        lookup: Lookup,
        since: float,
        until: float,
    ) -> dict[str, list[Call]]:
        """Return {number: calls} for EVERY requested number.

        Implementations must include a key for each requested number, with an
        empty list where nothing was found -- the builder relies on absence
        being explicit rather than inferred.

        `since`/`until` bound the calls worth returning. They are identical on
        every request within one build, which is what allows caching by number.
        """
        ...
