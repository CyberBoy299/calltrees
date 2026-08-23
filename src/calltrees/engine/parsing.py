"""Turning raw records into Calls.

Parsing is separated from loading so the same logic serves file input, service
responses, and tests, without any of them needing a filesystem.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .domain import Call, FieldMap, field_label
from .errors import RecordError

__all__ = ["to_epoch", "normalize_number", "parse_record", "parse_records",
           "ParseReport", "iter_records", "load_calls"]

_MISSING = object()


def _lookup(record: dict[str, Any], names: Sequence[str]) -> Any:
    """The value under the first of `names` the record actually carries.

    Present-but-null counts as absent. A provider that returns every column and
    leaves the ones it has no value for as null is the whole reason a field can
    name several keys; stopping at the first name because it technically exists
    would defeat that.

    Returns the _MISSING sentinel rather than None, so "the field is not there"
    stays distinguishable from "the field is there and empty".
    """
    for name in names:
        if record.get(name) is not None:
            return record[name]
    return _MISSING


def to_epoch(value: Any) -> float:
    """Accept epoch numbers or ISO 8601 strings. Naive times are treated as UTC."""
    if isinstance(value, bool):  # bool is an int subclass; never a timestamp
        raise RecordError(f"cannot read a timestamp from {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            raise RecordError(f"cannot read a timestamp from {value!r}") from None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.timestamp()
    raise RecordError(f"cannot read a timestamp from {value!r}")


def normalize_number(raw: Any) -> str:
    """Strip formatting so '+1 (555) 010-9999' and '+15550109999' compare equal.

    This does NOT reconcile national and international forms of the same
    number -- 05551234 and +97255551234 stay distinct, because guessing a
    country code silently merges unrelated subscribers. Convert to E.164
    before loading if your data mixes the two.
    """
    if raw is None:
        return ""
    text = str(raw).strip()
    # Fast path: the overwhelming majority of rows already arrive as bare
    # digits or E.164, and this runs twice per record over a whole fetch. One
    # isdigit() on the string beats a genexpr over its characters, which was
    # the second-largest cost in parsing a large result.
    if text.startswith("+"):
        body = text[1:]
        return text if body.isdigit() else "+" + _digits(body)
    return text if text.isdigit() else _digits(text)


def _digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


def parse_record(
    record: Any,
    fields: FieldMap = FieldMap(),
    index: int | None = None,
) -> Call:
    """Build one Call, raising RecordError with position on any problem."""
    if not isinstance(record, dict):
        raise RecordError("record is not an object", index=index)

    required = fields.required()
    found = [_lookup(record, names) for names in required]
    missing = [
        field_label(names)
        for names, value in zip(required, found, strict=True)
        if value is _MISSING
    ]
    if missing:
        raise RecordError(f"missing field(s): {', '.join(missing)}", index=index)
    caller, receiver, raw_start, raw_end = found

    identifier = _lookup(record, fields.call_id)
    call_id = str(
        identifier if identifier is not _MISSING
        else (index if index is not None else "")
    )
    try:
        start = to_epoch(raw_start)
        end = to_epoch(raw_end)
    except RecordError as exc:
        # The message quotes the value, which differs on every row; the KIND
        # is what a summary should count.
        raise RecordError(exc.message, index=index, call_id=call_id,
                          kind="unreadable timestamp") from None

    if end < start:
        raise RecordError("end_time precedes start_time", index=index, call_id=call_id)

    return Call(
        start=start,
        end=end,
        call_id=call_id,
        caller=normalize_number(caller),
        receiver=normalize_number(receiver),
        # Optional display labels: absent is fine, and they are NOT run through
        # normalize_number -- a name is not a phone number.
        caller_name=_optional_text(_lookup(record, fields.caller_name)),
        receiver_name=_optional_text(_lookup(record, fields.receiver_name)),
    )


def _optional_text(value: Any) -> str:
    """A trimmed string, or '' when the field is absent or null."""
    return "" if value is None or value is _MISSING else str(value).strip()


@dataclass
class ParseReport:
    """What came out of a batch, and what did not.

    Rejected records are reported rather than dropped: a silently shrinking
    dataset is the hardest kind of bug to notice in this domain.
    """

    calls: list[Call] = field(default_factory=list)
    errors: list[RecordError] = field(default_factory=list)
    too_short: int = 0
    too_long: int = 0

    @property
    def read(self) -> int:
        return (
            len(self.calls) + len(self.errors) + self.too_short + self.too_long
        )

    def reasons(self) -> list[tuple[str, int]]:
        """Rejections grouped by cause, commonest first.

        Naming one bad row out of a hundred says nothing about the other
        ninety-nine, and a batch normally fails for several different reasons
        at once -- which ones, and in what proportion, is the whole question
        when you are working out whether it is your field mapping or their
        data.
        """
        counted: dict[str, int] = {}
        for error in self.errors:
            counted[error.kind] = counted.get(error.kind, 0) + 1
        return sorted(counted.items(), key=lambda pair: (-pair[1], pair[0]))

    def why(self, top: int = 3) -> str:
        """The rejection reasons as one line: `100x missing field(s): A; 25x ...`."""
        reasons = self.reasons()
        shown = "; ".join(f"{count}x {kind}" for kind, count in reasons[:top])
        rest = len(reasons) - top
        return f"{shown} (+{rest} other kind(s))" if rest > 0 else shown

    def summary(self) -> str:
        bits = [f"{self.read} read", f"{len(self.calls)} usable"]
        if self.too_short:
            bits.append(f"{self.too_short} below minimum length")
        if self.too_long:
            bits.append(f"{self.too_long} above maximum length")
        if self.errors:
            bits.append(f"{len(self.errors)} rejected")
        return ", ".join(bits)


def parse_records(
    records: Iterable[Any],
    fields: FieldMap = FieldMap(),
    minimal_call_length: float = 0.0,
    strict: bool = False,
    maximal_call_length: float = 0.0,
) -> ParseReport:
    """Parse many records, collecting failures instead of stopping at the first.

    Set strict=True to raise on the first bad record instead.

    The two length bounds are counted separately (`too_short` / `too_long`)
    rather than together as "filtered": they are opposite mistakes to make with
    the settings, and a run that dropped half its data wants to say which of
    them did it. `maximal_call_length` of 0 means no ceiling -- a filter that
    admitted only zero-length calls is not a thing anyone would ask for, while
    "no maximum" is the normal case.

    `maximal_call_length` sits after `strict` because `strict` is positional in
    callers older than it; anything new goes on the end.
    """
    report = ParseReport()
    for index, record in enumerate(records):
        try:
            call = parse_record(record, fields, index)
        except RecordError as exc:
            if strict:
                raise
            report.errors.append(exc)
            continue
        if call.duration < minimal_call_length:
            report.too_short += 1
            continue
        if maximal_call_length and call.duration > maximal_call_length:
            report.too_long += 1
            continue
        report.calls.append(call)
    return report


def iter_records(path: str | Path) -> Iterator[dict]:
    """Read a JSON array, an object wrapping one, or JSON Lines."""
    text = Path(path).read_text(encoding="utf-8").lstrip()
    if not text:
        return

    if text.startswith("["):
        yield from json.loads(text)
        return

    if text.startswith("{"):
        try:
            document = json.loads(text)
        except json.JSONDecodeError:
            pass  # a single line of JSON Lines also starts with '{'
        else:
            if isinstance(document, dict):
                for value in document.values():
                    if isinstance(value, list):
                        yield from value
                        return
                yield document
                return

    for line in text.splitlines():
        line = line.strip()
        if line:
            yield json.loads(line)


def load_calls(
    path: str | Path,
    fields: FieldMap = FieldMap(),
    minimal_call_length: float = 0.0,
    strict: bool = False,
    maximal_call_length: float = 0.0,
) -> ParseReport:
    """Load and parse records from disk."""
    return parse_records(
        iter_records(path), fields, minimal_call_length, strict,
        maximal_call_length,
    )
