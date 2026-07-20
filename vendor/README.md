# vendor/

**`calltrees` itself needs nothing in here.** The package runs on the standard
library alone — that is deliberate, so an unzipped copy works on a locked-down
machine with no pip and no network.

This folder exists only for the optional development tools (`ruff`, `mypy`),
for an environment where pip works but the internet does not.

## Populating it

On a machine **with** internet, matching the target's Python and platform:

```bash
pip download -r ../requirements-dev.txt -d .
```

For a different target platform, be explicit — otherwise you get wheels for the
machine you are standing at:

```bash
pip download -r ../requirements-dev.txt -d . \
    --platform win_amd64 --python-version 311 --only-binary=:all:
```

Copy the folder across, then install offline:

```bash
pip install --no-index --find-links vendor -r requirements-dev.txt
```

## Do not commit the wheels

`.gitignore` excludes `*.whl` and `*.tar.gz`. Binaries bloat the repository,
go stale, and can carry licence obligations the repo does not declare. Ship
them alongside the zip instead, or rebuild them on the target.
