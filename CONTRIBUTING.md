# Contributing

## Running things

No install, no venv, no test runner needed:

```bash
python run_tests.py            # whole suite
python run_tests.py -v         # verbose
python run_tests.py linking    # only matching modules
node web/test_builder.js       # the JS port
```

Optional, if the tools are available:

```bash
ruff check src tests
mypy
```

## The rules that matter

**No runtime dependencies.** The package must keep running on a bare Python
3.11 with no pip and no network — that is the whole point of the design, not a
preference. If you find yourself reaching for a library, reach for the standard
library instead. `requirements.txt` is empty and should stay that way.

**No external references in rendered output.** No CDN, no web fonts, no XHR.
The environments this runs in cannot reach the internet, and a visualisation
that silently fails to load is worse than none. `test_render.py` asserts this;
do not weaken the assertion.

**Two implementations of the linking rule.** `src/calltrees/linking.py` and
`web/builder.js` must agree. Change one, change the other, and run both suites.
The duplication is deliberate — see `docs/architecture.md` — but it only stays
safe because both are pinned to the same fixture.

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
