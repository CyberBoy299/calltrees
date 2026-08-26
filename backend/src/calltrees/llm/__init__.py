"""Layer summaries: one sentence per hop, written by an LLM.

**Experimental, and off unless switched on.** The feature has four independent
switches, outermost first, so it can be hidden completely or turned off at any
level without touching the rest of the service:

1. `config/llm.json` absent, or `"enabled": false` -> off for the deployment.
2. The `anthropic` package not installed -> off, with a warning in the log.
3. `"summarize": false` on a build request (the default) -> off for that build.
4. No sentences in the result -> the views render nothing at all.

Kept in its own package for the same reason `registry/` is: it is a service
concern with an external dependency, and the engine must not grow one. The
engine's `summary.py` holds the pure grouping; nothing here is imported by it.
"""

from .config import (
    DEFAULT_SYSTEM_PROMPT,
    LlmConfig,
    LlmConfigLoader,
    load_llm_config,
    load_llm_config_or_disable,
)
from .summarizer import HopSummarizer, SummaryResult

__all__ = [
    "DEFAULT_SYSTEM_PROMPT",
    "HopSummarizer",
    "LlmConfig",
    "LlmConfigLoader",
    "SummaryResult",
    "load_llm_config",
    "load_llm_config_or_disable",
]
