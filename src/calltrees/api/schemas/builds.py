"""Shapes for creating a build and reading it back."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from calltrees import DEFAULT_MAX_CALL_DURATION

__all__ = [
    "BuildCreated",
    "BuildParams",
    "BuildRequest",
    "FieldMapModel",
    "FormatName",
    "InlineSource",
    "JobView",
    "LangName",
]

FormatName = Literal["tree", "unicode", "json", "csv", "dot", "html"]

# The languages the HTML page is written in. Kept in step with
# calltrees.render.LANGUAGES, which also holds each one's text direction.
LangName = Literal["en", "he"]


class BuildParams(BaseModel):
    """The analysis inputs -- one-to-one with calltrees.TreeParams."""

    start_time: str | float = Field(
        ..., description="Range start: ISO 8601 or epoch seconds"
    )
    end_time: str | float = Field(
        ..., description="Range end: ISO 8601 or epoch seconds"
    )
    time_difference_between_calls: float = Field(
        ..., ge=0,
        description="Max gap between consecutive calls in a chain, seconds "
                    "(independent of the start_time/end_time range)",
    )
    phone_numbers_expansion: list[str] = Field(
        default_factory=list,
        description="Seed numbers: sinks when up, sources when down. May be empty "
                    "only when phone_numbers_circle is set (every circle number "
                    "then seeds a tree)",
    )
    phone_numbers_exclude: list[str] = Field(
        default_factory=list,
        description="Deny-list: calls whose linked party is one of these are dropped "
                    "(sent to providers as {{exclude}}, also enforced locally)",
    )
    phone_numbers_circle: list[str] = Field(
        default_factory=list,
        description="Closed circle: when set, trees may only contain these numbers "
                    "(plus the seeds). The whole circle is prefetched in one batch, "
                    "so round trips stop scaling with depth (sent to providers as "
                    "{{circle}}, also enforced locally)",
    )
    is_tree_up: bool = Field(
        True, description="true = many callers -> one; false = one -> many"
    )
    max_layers: int = Field(
        3, ge=0, description="Expansion steps; a tree has max_layers + 1 tiers"
    )
    minimal_call_length: float = Field(
        0.0, ge=0, description="Drop calls shorter than this, in seconds"
    )
    maximal_call_length: float = Field(
        0.0, ge=0,
        description="Drop calls longer than this, in seconds; 0 means no ceiling. "
                    "Not max_call_duration: this filters what enters the forest, "
                    "while that only widens the range that gets fetched",
    )
    fan_out_limit: int | None = Field(
        None, ge=1, description="Max children per node; guards against hub numbers"
    )
    minimal_tree_layers: int = Field(
        0, ge=0,
        description="Keep only trees reaching at least this many expansion steps "
                    "(same units as max_layers); 0 keeps every tree",
    )
    minimal_tree_width: int = Field(
        0, ge=0,
        description="Keep only trees with at least this many calls in their widest "
                    "tier; 0 keeps every tree",
    )
    max_call_duration: float = Field(
        DEFAULT_MAX_CALL_DURATION, gt=0, description="Longest plausible call, seconds"
    )


class FieldMapModel(BaseModel):
    """Which JSON keys hold each field, when they differ from a preset.

    A field may be one key or a list of candidate keys tried in order, for a
    provider whose rows are not uniform: `{"caller": ["calling_party",
    "a_number"]}` reads whichever of the two a given row actually carries.
    """

    call_id: str | list[str] | None = None
    caller: str | list[str] | None = None
    receiver: str | list[str] | None = None
    start: str | list[str] | None = None
    end: str | list[str] | None = None

    def overrides(self) -> dict[str, str | list[str]]:
        return {k: v for k, v in self.model_dump().items() if v}


class InlineSource(BaseModel):
    """An ad-hoc source, for targets not in the registry."""

    type: Literal["http", "file"] = "http"
    url: str | None = None
    path: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    chunk_size: int = Field(50, ge=1)
    max_workers: int = Field(4, ge=1)
    max_retries: int = Field(6, ge=0)
    timeout: float = Field(30.0, gt=0)
    start_rate: float = Field(2.0, gt=0)
    max_rate: float = Field(25.0, gt=0)
    numbers_key: str = "numbers"
    role_key: str = "role"
    role_values: tuple[str, str] = ("receiver", "caller")
    since_key: str = "start_after"
    until_key: str = "start_before"
    records_key: str = "records"
    body_template: dict[str, Any] | None = None
    time_format: Literal["epoch", "epoch_ms", "iso"] = "epoch"
    records_path: str | None = None


class BuildRequest(BaseModel):
    """Where to get calls, and what to build from them.

    Exactly one of these four identifies the data:
      provider   -- a name from the catalog (the normal path)
      source     -- an ad-hoc source, same shape as a registry entry's source
      records    -- rows supplied inline, for exploring a dataset
      from_build -- the calls an earlier build already fetched
    """

    params: BuildParams
    provider: str | None = None
    source: InlineSource | None = None
    records: list[dict[str, Any]] | None = None
    from_build: str | None = Field(
        None,
        description="Job id of a finished build. Its calls are reused instead of "
                    "being fetched again, so changing the window, the filters, "
                    "the direction or any of the commentaries costs no provider "
                    "traffic at all. Only the calls that build KEPT are "
                    "available -- widening the time range or the layer count "
                    "cannot reach data that was never fetched.",
    )
    summarize: bool = Field(
        False,
        description="Experimental: have an LLM write one short sentence per hop "
                    "('X called 3 taxi drivers and his brother'). Off by default; "
                    "ignored when the server has no LLM configured. A summary that "
                    "fails never fails the build.",
    )
    score: bool = Field(
        False,
        description="Ask the configured scoring service for a score per call and "
                    "fold one score per tree, which the HTML view then ranks and "
                    "colours by. Off by default; ignored when the server has no "
                    "scoring service configured. Scoring that fails never fails "
                    "the build.",
    )
    package_id: str | None = Field(
        None,
        max_length=200,
        description="Identifies the case, batch or dataset this build belongs to, "
                    "for a scoring service that scopes its answers by one. It is "
                    "substituted wherever config/scoring.json writes "
                    "{{package_id}} -- in the url (percent-encoded), in a header, "
                    "or in the request body. A service configured with the "
                    "placeholder will not be asked at all without it.",
    )
    identify: bool = Field(
        False,
        description="Ask the configured identity service for a card per number -- "
                    "a picture, a display name, tags, and whatever fields it "
                    "sends -- which the views show instead of eleven digits. Off "
                    "by default; ignored when the server has none configured. A "
                    "lookup that fails never fails the build.",
    )
    transcribe: bool = Field(
        False,
        description="Ask the configured speech-to-text service for what was said "
                    "on each call. Capped per build (see config/transcripts.json); "
                    "whatever the cap left out can still be fetched one call at a "
                    "time from /builds/{id}/transcript/{call_id}. Off by default; "
                    "a fetch that fails never fails the build.",
    )
    fields: FieldMapModel | None = Field(
        None, description="Field-mapping overrides applied on top of the service's own"
    )

    @model_validator(mode="after")
    def exactly_one_source(self) -> BuildRequest:
        chosen = [
            name
            for name, value in (
                ("provider", self.provider),
                ("source", self.source),
                ("records", self.records),
                ("from_build", self.from_build),
            )
            if value is not None
        ]
        if len(chosen) != 1:
            raise ValueError(
                "supply exactly one of 'provider', 'source', 'records' or "
                f"'from_build' (got: {', '.join(chosen) or 'none'})"
            )
        if self.source is not None:
            if self.source.type == "http" and not self.source.url:
                raise ValueError("an inline source of type 'http' needs a 'url'")
            if self.source.type == "file" and not self.source.path:
                raise ValueError("an inline source of type 'file' needs a 'path'")
        return self

    def source_label(self) -> str:
        """A short, secret-free description of the data source, for logs."""
        if self.provider is not None:
            return f"provider:{self.provider}"
        if self.source is not None:
            return f"source:{self.source.type}"
        if self.from_build is not None:
            return f"build:{self.from_build}"
        return "records:inline"

    def direction_label(self) -> str:
        return "up" if self.params.is_tree_up else "down"


class BuildCreated(BaseModel):
    id: str
    status: str


class JobView(BaseModel):
    id: str
    status: str
    created_at: float
    started_at: float | None = None
    finished_at: float | None = None
    progress: list[str] = Field(default_factory=list)
    error: str | None = None
    metrics: dict[str, Any] | None = None
    summary: dict[str, Any] | None = None
    source_stats: dict[str, Any] | None = None
    # How many times the growing forest has been published. A client watching a
    # build re-fetches `/result?live=true` when this changes and does nothing
    # when it does not, so polling costs one small response rather than a page.
    partial_seq: int = 0
    # What each part of the build is doing, in the order the parts run:
    # {"trees": {"state": "done", "note": "36 call(s) in 4 tree(s)"},
    #  "scores": {"state": "running", "note": ""}}.
    # "running" covers the whole build, so without this a client cannot tell a
    # forest still gaining scores from one whose scores came back empty.
    phases: dict[str, Any] = Field(default_factory=dict)
