# Contributing

## Running things

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

pytest tests -q             # whole suite
pytest tests -k linking     # only matching tests

ruff check src tests
mypy
```

## The rules that matter

**The analytical core stays dependency-light.** Third-party packages
(fastapi, pydantic) belong in `calltrees.service`; the core modules —
models, linking, parsing, sources, builder, metrics, render — import only
the standard library and each other, so the analysis stays testable without
a server and portable anywhere Python runs.

**No external references in rendered output.** No CDN, no web fonts, no XHR.
The environments this runs in cannot reach the internet, and a visualisation
that silently fails to load is worse than none. `test_render.py` asserts this;
do not weaken the assertion.

**Never commit real call records.** They identify people. `.gitignore` already
excludes the obvious names, but check `git diff --staged` before pushing. The
synthetic sample in `calltrees.sampledata` is the only dataset that belongs
here.

**Truncation is never silent.** If a code path drops data — a cap, a sample, a
limit — it must be counted and surfaced in the output. Silent trimming reads as
"we found everything" when it did not.

## Style

- Line length 96, four-space indent, `ruff` config is in `pyproject.toml`.
- Comments explain **why**, not what. If a line needs a comment to say what it
  does, rename something instead.
- Public functions get docstrings; boundary conditions get tests, not prose.

## Adding a source

Implement one method:

```python
def fetch(self, numbers, lookup, since, until) -> dict[str, list[Call]]: ...
```

Return a key for **every** requested number, with an empty list where nothing
was found — the builder relies on absence being explicit. `LocalCallSource` is
the reference implementation; new sources should agree with it on the same
input.

## Adding an output format

Add a `BuildResult -> str` function in `render/`, register it in
`render/__init__.py:FORMATS`, and add it to `FILE_FORMATS` if it is a file
rather than something to read in a terminal.
