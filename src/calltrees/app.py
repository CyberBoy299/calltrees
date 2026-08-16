"""The composition root.

The one place objects are constructed and wired together: settings -> registry
-> job store/executor -> BuildService -> middleware, error handlers, routers.
Nothing here does work; every behaviour lives in the package that owns it
(registry/, jobs/, builds/, api/). This file should stay boring.

    uvicorn calltrees.app:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from calltrees import __version__

from .api.errors import register_error_handlers
from .api.middleware import RequestLogMiddleware
from .api.routes import builds, health, providers
from .api.security import ApiKeyMiddleware
from .builds import BuildResolver, BuildService, ResultRenderer
from .identity import IdentityFetcher, load_identity_config_or_disable
from .jobs import JobExecutor, JobStore
from .llm import HopSummarizer, load_llm_config_or_disable
from .registry import CatalogLoader
from .scoring import CallScorer, load_scoring_config_or_disable
from .settings import Settings, get_settings
from .transcripts import TranscriptFetcher, load_transcript_config_or_disable

__all__ = ["create_app", "app"]

API_PREFIX = "/api"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        # Load the registry at startup so a malformed file fails fast and
        # loudly, rather than on the first build request.
        catalog = CatalogLoader().load(settings.registry_path)
        # Deliberately NOT the registry's rule. A broken providers.json is
        # fatal because the service cannot work without it; a broken llm.json
        # only costs the experimental summaries, so it is logged and the
        # feature switches itself off rather than taking the service down.
        llm = load_llm_config_or_disable(settings.llm_config_path)
        # Same rule again, and for the same reason, three more times: a broken
        # scoring.json costs the scores, a broken identity.json the cards, a
        # broken transcripts.json the words. Anything that can only stop an
        # optional feature must only stop that feature.
        scoring = load_scoring_config_or_disable(settings.scoring_config_path)
        identity = load_identity_config_or_disable(settings.identity_config_path)
        speech = load_transcript_config_or_disable(settings.transcripts_config_path)
        store = JobStore(max_jobs=settings.max_jobs, ttl_seconds=settings.job_ttl_seconds)
        executor = JobExecutor(max_workers=settings.max_workers)

        application.state.settings = settings
        application.state.catalog = catalog
        application.state.builds = BuildService(
            # The store goes to the resolver as well as to the service: a
            # re-run reads an earlier build's calls out of it, which is what
            # makes "ask that again, differently" cost no provider traffic.
            resolver=BuildResolver.default(catalog, store),
            store=store,
            executor=executor,
            renderer=ResultRenderer(),
            summarizer=HopSummarizer(llm),
            scorer=CallScorer(scoring),
            identifier=IdentityFetcher(identity),
            transcriber=TranscriptFetcher(speech),
        )
        try:
            yield
        finally:
            executor.shutdown()

    application = FastAPI(
        title="calltrees",
        version=__version__,
        summary="Build call trees from call detail records.",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if settings.api_key:
        application.add_middleware(ApiKeyMiddleware, api_key=settings.api_key)

    # Added last so it wraps outermost: a request_id is in context before any
    # other middleware or route runs, and the access line is logged last.
    application.add_middleware(RequestLogMiddleware)

    register_error_handlers(application)

    for router in (health.router, providers.router, builds.router):
        application.include_router(router, prefix=API_PREFIX)

    # Serve the built UI from the same process, when it exists: one port, one
    # origin, no CORS. Routes above win; everything else falls through here.
    frontend = Path(settings.frontend_dir)
    if frontend.is_dir():
        application.mount("/", StaticFiles(directory=frontend, html=True), name="ui")

    return application


app = create_app()
