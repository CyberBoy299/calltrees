"""The HTTP layer.

Everything FastAPI-specific lives under this package:

    schemas/         request/response models -- the wire contract
    routes/          thin controllers, one module per resource
    dependencies.py  Depends() providers -- how routes reach the services
    errors.py        exception -> HTTP status translation, in one place
    security.py      optional X-API-Key middleware
    streams.py       SSE progress stream for a job

Routes hold no logic: they call BuildService / ServiceRegistry and let the
error handlers translate failures. If you find yourself writing an `if` in a
route, it probably belongs in `builds/`.
"""
