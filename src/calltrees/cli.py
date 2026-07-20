"""Command line interface.

Three subcommands:
    build     grow trees and render them
    sample    write the synthetic dataset
    validate  resolve config and report what would run, without running it
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .builder import build_trees
from .config import AppConfig, SourceConfig, load_config, override
from .errors import CallTreesError, ConfigError
from .models import DEFAULT_MAX_CALL_DURATION, FieldMap, TreeParams
from .parsing import load_calls
from .render import DEFAULT_EXTENSIONS, FILE_FORMATS, FORMATS
from .sampledata import build_sample
from .sources import AdaptiveLimiter, LocalCallSource, RemoteCallSource, http_json_fetcher

__all__ = ["main", "build_parser"]

EXIT_OK, EXIT_ERROR, EXIT_USAGE = 0, 1, 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="calltrees",
        description="Build call trees from call detail records.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            "  calltrees sample --out records.json\n"
            "  calltrees build records.json --time-stamp 2026-07-20T12:00:00Z \\\n"
            "      --window 300 --seeds +15550100001 --is-tree-up --max-layers 4 \\\n"
            "      --format html --out trees.html\n"
            "  calltrees build --config job.json\n"
        ),
    )
    parser.add_argument("--version", action="version", version=f"calltrees {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    build = subparsers.add_parser("build", help="build and render call trees")
    build.add_argument("records", nargs="?",
                       help="path to JSON / JSON Lines records (omit when using an http source)")
    build.add_argument("--config", help="JSON config file; flags below override it")

    analysis = build.add_argument_group("analysis")
    analysis.add_argument("--time-stamp", dest="time_stamp",
                          help="anchor time, ISO 8601 or epoch seconds")
    analysis.add_argument("--window", "--time-difference-between-calls",
                          dest="time_difference_between_calls", type=float,
                          help="linking window, in seconds")
    analysis.add_argument("--seeds", "--phone-numbers-expansion", nargs="+",
                          dest="phone_numbers_expansion",
                          help="seed number(s): tree sinks when up, sources when down")
    direction = analysis.add_mutually_exclusive_group()
    direction.add_argument("--is-tree-up", dest="is_tree_up", action="store_true",
                           default=None, help="walk backwards (many callers -> one)")
    direction.add_argument("--is-tree-down", dest="is_tree_up", action="store_false",
                           help="walk forwards (one caller -> many)")
    analysis.add_argument("--max-layers", dest="max_layers", type=int,
                          help="expansion steps; a tree has max_layers + 1 tiers")
    analysis.add_argument("--minimal-call-length", dest="minimal_call_length", type=float,
                          help="drop calls shorter than this, in seconds")
    analysis.add_argument("--fan-out-limit", dest="fan_out_limit", type=int,
                          help="cap children per node; guards against hub numbers")
    analysis.add_argument("--max-call-duration", dest="max_call_duration", type=float,
                          help=f"longest plausible call, seconds "
                               f"(default {DEFAULT_MAX_CALL_DURATION:.0f})")

    schema = build.add_argument_group("record schema")
    for name in ("call-id", "caller", "receiver", "start", "end"):
        schema.add_argument(f"--field-{name}", dest=f"field_{name.replace('-', '_')}",
                            help=f"JSON key holding the {name.replace('-', ' ')}")

    output = build.add_argument_group("output")
    output.add_argument("--format", dest="output_format", choices=sorted(FORMATS),
                        help="tree (default), unicode, json, csv, dot, html")
    output.add_argument("--out", dest="output_path", help="write here instead of stdout")
    output.add_argument("-v", "--verbose", action="store_true", default=None,
                        help="report fetching and expansion progress on stderr")

    sample = subparsers.add_parser("sample", help="write the synthetic dataset")
    sample.add_argument("--out", default="sample_calls.json", help="destination path")
    sample.add_argument("--background", type=int, default=120,
                        help="number of unrelated background calls")

    validate = subparsers.add_parser("validate", help="check a config without running it")
    validate.add_argument("config", help="JSON config file")

    return parser


def _config_from_args(args: argparse.Namespace) -> AppConfig:
    if args.config:
        config = load_config(args.config)
    else:
        required = ("time_stamp", "time_difference_between_calls", "phone_numbers_expansion")
        missing = [name for name in required if getattr(args, name) is None]
        if missing:
            raise ConfigError(
                "without --config you must pass: "
                + ", ".join("--" + name.replace("_", "-") for name in missing)
            )
        config = AppConfig(
            params=TreeParams(
                time_stamp=args.time_stamp,
                time_difference_between_calls=args.time_difference_between_calls,
                phone_numbers_expansion=args.phone_numbers_expansion,
                is_tree_up=True if args.is_tree_up is None else args.is_tree_up,
                max_layers=args.max_layers if args.max_layers is not None else 3,
                minimal_call_length=args.minimal_call_length or 0.0,
                fan_out_limit=args.fan_out_limit,
                max_call_duration=args.max_call_duration or DEFAULT_MAX_CALL_DURATION,
            )
        )

    config = override(
        config,
        time_stamp=args.time_stamp,
        time_difference_between_calls=args.time_difference_between_calls,
        phone_numbers_expansion=args.phone_numbers_expansion,
        is_tree_up=args.is_tree_up,
        max_layers=args.max_layers,
        minimal_call_length=args.minimal_call_length,
        fan_out_limit=args.fan_out_limit,
        max_call_duration=args.max_call_duration,
        output_format=args.output_format,
        output_path=args.output_path,
        verbose=args.verbose,
    )

    overrides = {
        attr: getattr(args, f"field_{attr}")
        for attr in ("call_id", "caller", "receiver", "start", "end")
        if getattr(args, f"field_{attr}", None)
    }
    if overrides:
        from dataclasses import replace as _replace
        config = _replace(config, fields=_replace(config.fields, **overrides))

    if args.records:
        from dataclasses import replace as _replace
        config = _replace(config, source=_replace(config.source, type="file",
                                                  path=args.records))

    config.validate()
    return config


def _make_source(config: AppConfig, say):
    if config.source.type == "file":
        report = load_calls(config.source.path, config.fields,
                            config.params.minimal_call_length)
        say(f"loaded {config.source.path}: {report.summary()}")
        for error in report.errors[:5]:
            say(f"  rejected: {error}")
        if len(report.errors) > 5:
            say(f"  ... and {len(report.errors) - 5} more")
        return LocalCallSource(report.calls)

    source = config.source
    fetcher = http_json_fetcher(
        source.url, headers=source.headers, timeout=source.timeout,
        numbers_key=source.numbers_key, role_key=source.role_key,
        role_values=source.role_values, since_key=source.since_key,
        until_key=source.until_key, records_key=source.records_key,
    )
    return RemoteCallSource(
        fetcher, fields=config.fields,
        minimal_call_length=config.params.minimal_call_length,
        chunk_size=source.chunk_size, max_workers=source.max_workers,
        max_retries=source.max_retries,
        limiter=AdaptiveLimiter(start_rate=source.start_rate, max_rate=source.max_rate),
        progress=say,
    )


def _run_build(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    say = (lambda message: print(message, file=sys.stderr)) if config.verbose else (lambda m: None)

    source = _make_source(config, say)
    result = build_trees(source, config.params, progress=say)

    fmt = config.output_format
    text = FORMATS[fmt](result)

    destination = config.output_path
    if destination is None and fmt in FILE_FORMATS:
        destination = "call_trees" + DEFAULT_EXTENSIONS[fmt]

    if destination:
        Path(destination).write_text(text, encoding="utf-8")
        print(f"{result.size()} call(s) in {result.tree_count()} tree(s) -> {destination}")
    else:
        print(text)

    stats = getattr(source, "stats", None)
    if stats is not None and config.verbose:
        say(f"source: {stats.as_dict()}")
    return EXIT_OK


def _run_sample(args: argparse.Namespace) -> int:
    records = build_sample(background_calls=args.background)
    Path(args.out).write_text(json.dumps(records, indent=2), encoding="utf-8")
    print(f"wrote {len(records)} records -> {args.out}")
    return EXIT_OK


def _run_validate(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    print(json.dumps({
        "params": {
            "time_stamp": str(config.params.time_stamp),
            "window_sec": config.params.time_difference_between_calls,
            "seeds": list(config.params.phone_numbers_expansion),
            "direction": config.params.direction,
            "max_layers": config.params.max_layers,
            "tiers": config.params.max_layers + 1,
            "minimal_call_length": config.params.minimal_call_length,
            "fan_out_limit": config.params.fan_out_limit,
        },
        "source": {"type": config.source.type,
                   "target": config.source.path or config.source.url},
        "output": {"format": config.output_format, "path": config.output_path},
    }, indent=2))
    print("config is valid", file=sys.stderr)
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {"build": _run_build, "sample": _run_sample, "validate": _run_validate}
    try:
        return handlers[args.command](args)
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except CallTreesError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except FileNotFoundError as exc:
        print(f"error: no such file: {exc.filename}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
