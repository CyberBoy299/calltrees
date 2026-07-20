#!/usr/bin/env python3
"""Write the synthetic dataset to disk.

Thin wrapper: the generator lives in the package (calltrees.sampledata) so
`python -m calltrees sample` works from an unzipped copy with nothing else
present. Run this from the repo root without installing anything.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from calltrees.sampledata import ANCHOR, SINK, build_sample  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Write sample call records.")
    parser.add_argument("--out", default="sample_calls.json")
    parser.add_argument("--background", type=int, default=120,
                        help="unrelated background calls to mix in")
    args = parser.parse_args()

    records = build_sample(background_calls=args.background)
    Path(args.out).write_text(json.dumps(records, indent=2), encoding="utf-8")

    print(f"wrote {len(records)} records -> {args.out}")
    print(f"anchor {ANCHOR.isoformat()}   sink {SINK}")
    print("try:  python -m calltrees build", args.out,
          "--time-stamp 2026-07-20T12:00:00Z --window 300",
          f"--seeds {SINK} --is-tree-up --max-layers 4 --minimal-call-length 30")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
