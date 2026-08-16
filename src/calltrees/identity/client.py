"""IdentityFetcher: phone numbers in, cards out.

The service half of the identity feature, split from the engine the same way
`scoring/` is: `engine/identity.py` decides what to ask and where an answer
belongs, and this talks to the network. The engine never imports this.

Three things it does that are worth knowing about:

**Everything the row carried survives.** Only the keys named in the config get
a place of their own -- picture, headline, subtitle, tags, note. Every other
key becomes a labelled field, in the order it arrived. A service that starts
returning `unit` and `last_seen` tomorrow shows both tomorrow, with no change
here and none in the viewer.

**Pictures are carried, not linked.** The HTML output makes no external
requests, so a remote photo URL would be a broken image on exactly the machines
this runs on. `inline_photos` fetches it once at build time and turns it into a
`data:` URI, capped by `max_photo_bytes`; a photo that is too big, unreachable
or not an image is simply left off the card. It is a picture, and no picture is
ever worth failing a build for.

**A failed lookup is never a failed build.** Unreachable endpoint, 500, an
answer in a shape nobody expected: the caller loses cards, not trees.
"""

from __future__ import annotations

import base64
import logging
import urllib.error
import urllib.request
from typing import Any

from calltrees.engine.identity import IdentityCard

from ..httpjson import post_json
from .config import IdentityConfig, ResponseShape

__all__ = ["IdentityFetch", "IdentityFetcher"]

logger = logging.getLogger("calltrees.identity")

_PLACEHOLDER = "{{numbers}}"
# Long enough for a sentence of context, short enough that one runaway field
# cannot push a card off the screen. Cut rather than dropped: a truncated value
# still says the field exists.
_MAX_VALUE = 400


class IdentityFetch:
    """What came back, and what did not."""

    def __init__(self, cards: dict[str, IdentityCard] | None = None,
                 error: str = "", truncated: int = 0, asked: int = 0):
        self.cards = cards or {}
        self.error = error
        self.truncated = truncated
        self.asked = asked


class IdentityFetcher:
    """Fetches a card per number from the configured service, in batches."""

    def __init__(self, config: IdentityConfig):
        self._config = config

    @property
    def config(self) -> IdentityConfig:
        return self._config

    def available(self) -> bool:
        """True when this deployment can actually look anyone up."""
        return bool(self._config.enabled and self._config.url)

    def identify(self, numbers: list[str]) -> IdentityFetch:
        if not numbers:
            return IdentityFetch()
        if not self.available():
            return IdentityFetch(
                error="identity lookup is not configured on this server"
            )

        config = self._config
        truncated = max(len(numbers) - config.max_numbers, 0)
        if truncated:
            logger.info(
                "identifying the first %d of %d number(s)",
                config.max_numbers, len(numbers),
                extra={"event": "identity.truncated", "numbers": len(numbers),
                       "max_numbers": config.max_numbers},
            )
        wanted = numbers[: config.max_numbers]
        asked = set(wanted)

        cards: dict[str, IdentityCard] = {}
        failures: list[str] = []
        for start in range(0, len(wanted), config.batch_size):
            batch = wanted[start : start + config.batch_size]
            try:
                cards.update(self._one_batch(batch, asked))
            except Exception as exc:  # noqa: BLE001 -- see the module docstring
                logger.warning(
                    "identity batch failed: %s", exc,
                    extra={"event": "identity.batch_error", "numbers": len(batch)},
                )
                failures.append(str(exc))

        error = ""
        if failures and not cards:
            error = failures[0]
        elif failures:
            error = f"{len(failures)} batch(es) failed: {failures[0]}"
        return IdentityFetch(cards=cards, error=error, truncated=truncated,
                             asked=len(wanted))

    # -- internals ---------------------------------------------------------

    def _one_batch(
        self, batch: list[str], asked: set[str]
    ) -> dict[str, IdentityCard]:
        body = self._post(self._body(batch))
        found = self._parse(body)
        # Cards for numbers we did not ask about are dropped rather than
        # trusted, exactly as stray scores are: a card on a number this forest
        # does not hold has nothing to be shown against. Counted in the log,
        # because a non-zero number here means the request and the response
        # disagree about what was asked.
        usable = {number: card for number, card in found.items() if number in asked}
        surplus = len(found) - len(usable)
        if surplus:
            logger.info(
                "identity service returned %d number(s) that were not asked for",
                surplus,
                extra={"event": "identity.unknown_numbers", "count": surplus},
            )
        return usable

    def _body(self, batch: list[str]) -> dict[str, Any]:
        shape = self._config.request
        if shape.body_template is not None:
            return _fill(shape.body_template, batch)
        return {shape.numbers_key: list(batch)}

    def _post(self, payload: dict[str, Any]) -> Any:
        config = self._config
        return post_json(
            config.url, payload,
            headers=config.headers,
            auth_token=config.auth_token,
            timeout=config.timeout_seconds,
            logger=logger,
            event="identity",
        )

    def _parse(self, body: Any) -> dict[str, IdentityCard]:
        """The response, in whatever shape this service answers in.

        Two shapes, as elsewhere: a list of rows each naming its number, or --
        with `list_key: ""` -- a bare object mapping number to row.
        """
        shape = self._config.response
        rows: list[dict[str, Any]] = []

        if not shape.list_key:
            if not isinstance(body, dict):
                raise RuntimeError(
                    "expected an object mapping number to card, got "
                    f"{type(body).__name__}"
                )
            for number, row in body.items():
                if isinstance(row, dict):
                    rows.append({**row, shape.number_key: number})
        else:
            found: Any = body
            for step in shape.list_key.split("."):
                if not isinstance(found, dict) or step not in found:
                    keys = ", ".join(sorted(body)) if isinstance(body, dict) else body
                    raise RuntimeError(
                        f"the response has no {shape.list_key!r} -- top-level "
                        f"keys were: {keys!r}"
                    )
                found = found[step]
            if isinstance(found, dict):
                for number, row in found.items():
                    if isinstance(row, dict):
                        rows.append({**row, shape.number_key: number})
            elif isinstance(found, list):
                rows = [row for row in found if isinstance(row, dict)]
            else:
                raise RuntimeError(
                    f"{shape.list_key!r} holds {type(found).__name__}, not a list"
                )

        cards: dict[str, IdentityCard] = {}
        for row in rows:
            card = self._card(row, shape)
            if card is not None:
                cards[card.number] = card
        return cards

    def _card(
        self, row: dict[str, Any], shape: ResponseShape
    ) -> IdentityCard | None:
        number = row.get(shape.number_key)
        if number is None or not str(number).strip():
            return None   # a card that cannot be filed under a number is no card
        placed = shape.placed()
        return IdentityCard(
            number=str(number).strip(),
            display=_text(row.get(shape.display_key)),
            subtitle=_text(row.get(shape.subtitle_key)),
            photo=self._photo(row.get(shape.photo_key)),
            tags=_tags(row.get(shape.tags_key)),
            fields=(
                _fields(row.get(shape.fields_key))
                # Everything the config did not place, in arrival order.
                + tuple(
                    (key, _text(value))
                    for key, value in row.items()
                    if key not in placed and value is not None and _text(value)
                )
            ),
            note=_text(row.get(shape.note_key)),
        )

    def _photo(self, value: Any) -> str:
        """A picture the page can carry, or "" -- never a remote URL.

        Three forms are accepted because three are what services send: a
        `data:` URI (kept), an http(s) URL (fetched and inlined, when
        `inline_photos` is on), and a bare base64 blob (wrapped in the
        configured mime type). Anything that fails at any point is dropped: the
        card is worth showing without its picture.
        """
        if not isinstance(value, str) or not value.strip():
            return ""
        text = value.strip()
        config = self._config
        if text.startswith("data:"):
            return text if len(text) <= config.max_photo_bytes * 2 else ""
        if text.startswith(("http://", "https://")):
            return self._inline(text) if config.inline_photos else ""
        return f"data:{config.photo_mime};base64,{text}"

    def _inline(self, url: str) -> str:
        config = self._config
        try:
            request = urllib.request.Request(url, headers=dict(config.headers))
            with urllib.request.urlopen(
                request, timeout=config.timeout_seconds
            ) as response:
                # One byte past the cap is read on purpose, so "exactly the cap"
                # and "bigger than the cap" can be told apart.
                blob = response.read(config.max_photo_bytes + 1)
                mime = response.headers.get_content_type() or config.photo_mime
        except (urllib.error.URLError, OSError, ValueError) as exc:
            logger.info(
                "identity photo not fetched from %s: %s", url, exc,
                extra={"event": "identity.photo_error", "url": url},
            )
            return ""
        if len(blob) > config.max_photo_bytes:
            logger.info(
                "identity photo past %d bytes, left off: %s",
                config.max_photo_bytes, url,
                extra={"event": "identity.photo_too_big", "url": url},
            )
            return ""
        if not mime.startswith("image/"):
            return ""
        return f"data:{mime};base64,{base64.b64encode(blob).decode('ascii')}"


def _text(value: Any) -> str:
    """One value, as a string short enough to put in a card."""
    if value is None or isinstance(value, dict | list):
        return "" if value is None else _clip(_compact(value))
    if isinstance(value, bool):
        return "yes" if value else "no"
    return _clip(str(value).strip())


def _compact(value: Any) -> str:
    """A nested value, flattened enough to read on one line."""
    if isinstance(value, list):
        return ", ".join(_text(item) for item in value if item is not None)
    return ", ".join(f"{key}: {_text(item)}" for key, item in value.items())


def _clip(text: str) -> str:
    return text if len(text) <= _MAX_VALUE else text[:_MAX_VALUE] + "…"


def _tags(value: Any) -> tuple[str, ...]:
    """Tags, from a list or from one comma-separated string."""
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    if isinstance(value, list):
        return tuple(_text(item) for item in value if _text(item))
    return (_text(value),) if _text(value) else ()


def _fields(value: Any) -> tuple[tuple[str, str], ...]:
    """Labelled rows, from a list of {label, value} or an object of label -> value."""
    if value is None:
        return ()
    if isinstance(value, dict):
        return tuple(
            (str(label), _text(item)) for label, item in value.items()
            if item is not None
        )
    if isinstance(value, list):
        rows: list[tuple[str, str]] = []
        for item in value:
            if isinstance(item, dict):
                label = item.get("label") or item.get("name") or item.get("key")
                if label is None:
                    continue
                rows.append((str(label), _text(item.get("value"))))
            elif item is not None:
                rows.append((_text(item), ""))
        return tuple(rows)
    return ()


def _fill(template: Any, batch: list[str]) -> Any:
    """Substitute {{numbers}} wherever it appears, at any depth."""
    if isinstance(template, str):
        return list(batch) if template == _PLACEHOLDER else template
    if isinstance(template, dict):
        return {key: _fill(value, batch) for key, value in template.items()}
    if isinstance(template, list):
        return [_fill(item, batch) for item in template]
    return template
