"""HopSummarizer: hop groups in, one sentence each out.

Uses the official `anthropic` SDK. The dependency is **optional** -- it is
imported inside `available()` / `summarize()`, never at module import -- so a
deployment that does not want the feature installs nothing extra and the
service starts and runs exactly as before. That is the second of the feature's
switches, under the config file and over the per-build request flag.

Two design points worth keeping:

**Structured outputs, not prose parsing.** Each request asks for a JSON object
keyed by hop id, so a sentence can never be attributed to the wrong hop and a
model that adds a preamble cannot corrupt the mapping. Splitting numbered lines
out of free text would fail silently the first time a sentence wrapped.

**A failed summary is never a failed build.** The forest is the product; the
sentences are a commentary on it. Any error -- missing package, unreachable
endpoint, bad key, a refusal -- is caught, logged, and reported to the caller
as an unavailable summary, because losing a finished forest over a flaky
sidecar would be a bad trade.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from ..engine.summary import HopGroup
from .config import LlmConfig

__all__ = ["HopSummarizer", "SummaryResult"]

logger = logging.getLogger("calltrees.llm")

# One string per hop id. `additionalProperties` carries the sentences because
# the ids are data, not a fixed schema -- the model fills in the keys it was
# given. Structured outputs still guarantees the shape (an object of strings).
_SCHEMA = {
    "type": "object",
    "properties": {
        "summaries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "The hop id, copied exactly"},
                    "sentence": {"type": "string", "description": "One short sentence"},
                },
                "required": ["key", "sentence"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["summaries"],
    "additionalProperties": False,
}


class SummaryResult:
    """What came back, and what did not.

    `sentences` maps hop key -> sentence. `error` is a human-readable reason
    when the whole attempt failed, and `truncated` counts hops that were never
    sent because the build had more than `max_hops` of them. Both are reported
    rather than hidden: a partial summary that looks complete is worse than one
    that says what it is missing.
    """

    def __init__(self, sentences: dict[str, str] | None = None,
                 error: str = "", truncated: int = 0):
        self.sentences = sentences or {}
        self.error = error
        self.truncated = truncated

    def as_dict(self) -> dict:
        return {
            "sentences": self.sentences,
            "error": self.error,
            "truncated": self.truncated,
        }


class HopSummarizer:
    """Writes one sentence per hop, in batches, via the Claude API."""

    def __init__(self, config: LlmConfig):
        self._config = config

    def available(self) -> bool:
        """True when this deployment can actually produce summaries.

        Checks the config switch and that the SDK is installed, so the API can
        advertise the feature honestly instead of offering a button that fails.
        """
        if not self._config.enabled:
            return False
        try:
            import anthropic  # noqa: F401
        except ImportError:
            logger.warning(
                "summaries are enabled in the llm config but the 'anthropic' "
                "package is not installed (pip install -r requirements-llm.txt)",
                extra={"event": "llm.missing_dependency"},
            )
            return False
        return True

    def summarize(self, hops: list[HopGroup]) -> SummaryResult:
        if not hops:
            return SummaryResult()
        if not self.available():
            return SummaryResult(error="summaries are not configured on this server")

        config = self._config
        truncated = max(len(hops) - config.max_hops, 0)
        if truncated:
            logger.info(
                "summarising the first %d of %d hops", config.max_hops, len(hops),
                extra={"event": "llm.truncated", "hops": len(hops),
                       "max_hops": config.max_hops},
            )
        wanted = hops[: config.max_hops]

        try:
            client = self._client()
        except Exception as exc:  # noqa: BLE001 -- any client error disables, never fails
            logger.warning("could not build the LLM client: %s", exc,
                           extra={"event": "llm.client_error"})
            return SummaryResult(error=str(exc), truncated=truncated)

        sentences: dict[str, str] = {}
        failures: list[str] = []
        for start in range(0, len(wanted), config.batch_size):
            batch = wanted[start : start + config.batch_size]
            try:
                sentences.update(self._one_batch(client, batch))
            except Exception as exc:  # noqa: BLE001 -- see the module docstring
                logger.warning(
                    "hop summary batch failed: %s", exc,
                    extra={"event": "llm.batch_error", "hops": len(batch)},
                )
                failures.append(str(exc))

        error = ""
        if failures and not sentences:
            error = failures[0]
        elif failures:
            error = f"{len(failures)} batch(es) failed: {failures[0]}"
        return SummaryResult(sentences=sentences, error=error, truncated=truncated)

    # -- internals ---------------------------------------------------------

    def _client(self) -> Any:
        import anthropic

        config = self._config
        options: dict[str, Any] = {"timeout": config.timeout_seconds}
        # Left unset, the SDK resolves credentials from the environment, which
        # is what a deployment using ANTHROPIC_API_KEY wants.
        if config.api_key:
            options["api_key"] = config.api_key
        if config.auth_token:
            options["auth_token"] = config.auth_token
        if config.base_url:
            options["base_url"] = config.base_url
        if config.headers:
            options["default_headers"] = dict(config.headers)
        return anthropic.Anthropic(**options)

    def _one_batch(self, client: Any, batch: list[HopGroup]) -> dict[str, str]:
        config = self._config
        response = client.messages.create(
            model=config.model,
            max_tokens=config.max_tokens,
            system=self._system(),
            output_config={
                "effort": config.effort,
                "format": {"type": "json_schema", "schema": _SCHEMA},
            },
            messages=[{"role": "user", "content": _prompt(batch)}],
        )

        # A refusal is a normal HTTP 200 with an empty or partial body, so the
        # stop reason is checked before the content is read.
        if getattr(response, "stop_reason", None) == "refusal":
            raise RuntimeError("the model declined to summarise this build")

        text = next((b.text for b in response.content if b.type == "text"), "")
        if not text:
            raise RuntimeError("the model returned no content")

        payload = json.loads(text)
        wanted = {hop.key for hop in batch}
        return {
            item["key"]: item["sentence"].strip()
            for item in payload.get("summaries", [])
            # A key we did not ask for would attach a sentence to the wrong hop.
            if item.get("key") in wanted and item.get("sentence")
        }

    def _system(self) -> str:
        extra = self._config.extra_instructions.strip()
        base = self._config.system_prompt
        return f"{base}\n\n{extra}" if extra else base


def _prompt(batch: list[HopGroup]) -> str:
    """The hops as compact JSON, with the direction spelled out per hop.

    JSON rather than prose because identifications are free text that could
    otherwise be read as instructions, and because the model has to copy the
    keys back exactly.
    """
    hops = []
    for hop in batch:
        hops.append({
            "key": hop.key,
            "relationship": "this party called them" if hop.outbound
                            else "they called this party",
            "party": hop.party.as_dict(),
            "reached": [p.as_dict() for p in hop.reached],
            "also_reached_unlisted": hop.omitted,
        })
    return (
        "Write one sentence for each hop below. Return an object with a "
        '"summaries" array holding one entry per hop, each copying the hop\'s '
        '"key" exactly.\n\n'
        + json.dumps(hops, ensure_ascii=False, indent=1)
    )
