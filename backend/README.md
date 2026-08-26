# calltrees backend

The analysis engine and the HTTP service: the half of `calltrees` that reads
call detail records, builds the trees, and renders them. It deploys on its own
— see [`deploy/openshift`](../deploy/openshift) — and the React UI in
[`frontend/`](../frontend) is a separate image talking to it over HTTP.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

cp config/providers.example.json config/providers.json   # then edit

python src/main.py          # API on :8000, /docs for the interactive docs
PYTHONPATH=src pytest tests -q
```

Everything here is configured by `CALLTREES_*` environment variables and the
files in `config/`; the full list is in [`docs/service.md`](../docs/service.md),
and the design is in [`../CLAUDE.md`](../CLAUDE.md).

| | |
|---|---|
| `src/calltrees/engine/` | the analytical core — pure, standard library only |
| `src/calltrees/render/` | every output format, including the interactive page |
| `src/calltrees/api/`, `jobs/`, `builds/`, `registry/` | the service around it |
| `config/` | one file per optional service; mounted as a ConfigMap in a cluster |
| `mocks/` | a stand-in per outside service, so the stack runs with no network |
| `tools/` | development utilities (fixtures, the viewer smoke test, a bench) |
