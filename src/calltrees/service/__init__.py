"""The FastAPI service around the calltrees core.

Orchestration only: a registry of named CDR services, a job runner, and an
HTTP API. The analytical work all lives in the parent package; this one turns
requests into builds and builds into responses.

    uvicorn calltrees.service.app:app --host 0.0.0.0 --port 8000
"""
