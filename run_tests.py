#!/usr/bin/env python3
"""Run the whole suite without installing anything.

    python run_tests.py            # everything
    python run_tests.py -v         # verbose
    python run_tests.py linking    # only tests whose module matches

Puts src/ on sys.path itself, so this works straight out of an unzipped copy
on a bare Python 3.11 with no pip, no venv, and no pytest.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))


def main(argv: list[str]) -> int:
    verbose = "-v" in argv or "--verbose" in argv
    patterns = [a for a in argv if not a.startswith("-")]

    loader = unittest.TestLoader()
    suite = loader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))

    if patterns:
        suite = _filter(suite, patterns)

    runner = unittest.TextTestRunner(verbosity=2 if verbose else 1)
    result = runner.run(suite)

    if result.testsRun == 0:
        print("no tests matched", file=sys.stderr)
        return 1
    return 0 if result.wasSuccessful() else 1


def _filter(suite: unittest.TestSuite, patterns: list[str]) -> unittest.TestSuite:
    keep = unittest.TestSuite()
    for test in _flatten(suite):
        name = test.id()
        if any(pattern.lower() in name.lower() for pattern in patterns):
            keep.addTest(test)
    return keep


def _flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _flatten(item)
        else:
            yield item


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
