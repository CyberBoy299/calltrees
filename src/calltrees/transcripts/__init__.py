"""Speech to text: what was said on a call, beside the call itself.

A forest says who spoke to whom and when. What they said comes from somewhere
else -- a speech-to-text service that takes call ids and answers with segments
-- and this package is the pipe to it.

**Off unless switched on**, the same three switches as tree scores and identity
cards:

1. `config/transcripts.json` absent, or `"enabled": false` -> off for the
   deployment, and `GET /api/health` says so, so the UI hides the tab.
2. `"transcribe": false` on a build request (the default) -> off for that build.
3. No transcripts in the result -> the tab is not drawn at all.

With one thing none of the others have: a transcript can be fetched **after**
the build, one call at a time, for a reader who opens a call the sweep did not
cover. `engine/transcripts.py` holds the pure planning and folding; nothing
there imports this.
"""

from .client import TranscriptFetch, TranscriptFetcher
from .config import (
    LanguageShape,
    RequestShape,
    ResponseShape,
    TranscriptConfig,
    TranscriptConfigLoader,
    load_transcript_config,
    load_transcript_config_or_disable,
)

__all__ = [
    "LanguageShape",
    "RequestShape",
    "ResponseShape",
    "TranscriptConfig",
    "TranscriptConfigLoader",
    "TranscriptFetch",
    "TranscriptFetcher",
    "load_transcript_config",
    "load_transcript_config_or_disable",
]
