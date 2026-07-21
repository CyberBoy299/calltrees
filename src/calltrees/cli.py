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
from .config import AppConfig, load_config, override
from .errors import CallTreesError, ConfigError
from .factory import make_source
from .models import DEFAULT_MAX_CALL_DURATION, TreeParams
from .render import DEFAULT_EXTENSIONS, FILE_FORMATS, FORMATS
from .sampledata import build_sample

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
            "  calltrees build records.json --start-time 2026-07-20T11:55:00Z \\\n"
            "      --end-time 2026-07-20T12:05:00Z --window 300 --seeds +15550100001 \\\n"
            "      --is-tree-up --max-layers 4 --format html --out trees.html\n"
            "  calltrees build --config job.json\n"
            "  calltrees serve --port 8000\n"
            "\n"
            "with no arguments, `calltrees` runs the server (same as `calltrees serve`).\n"
        ),
    )
    parser.add_argument("--version", action="version", version=f"calltrees {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    build = subparsers.add_parser("build", help="build and render call trees")
    build.add_argument("records", nargs="?",
                       help="path to JSON / JSON Lines records (omit when using an http source)")
    build.add_argument("--config", help="JSON config file; flags below override it")

    analysis = build.add_argument_group("analysis")
    analysis.add_argument("--start-time", dest="start_time",
                          help="range start, ISO 8601 or epoch seconds")
    analysis.add_argument("--end-time", dest="end_time",
                          help="range end, ISO 8601 or epoch seconds")
    analysis.add_argument("--window", "--time-difference-between-calls",
                          dest="time_difference_between_calls", type=float,
                          help="max gap between consecutive calls in a chain, seconds")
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

    serve = subparsers.add_parser("serve", help="run the HTTP service")
    serve.add_argument("--host", default="127.0.0.1", help="bind address")
    serve.add_argument("--port", type=int, default=8000, help="bind port")
    serve.add_argument("--registry", default=None,
                       help="path to services.json (default: config/services.json)")

    return parser


def _config_from_args(args: argparse.Namespace) -> AppConfig:
    if args.config:
        config = load_config(args.config)
    else:
        required = ("start_time", "end_time", "time_difference_between_calls",
                   "phone_numbers_expansion")
        missing = [name for name in required if getattr(args, name) is None]
        if missing:
            raise ConfigError(
                "without --config you must pass: "
                + ", ".join("--" + name.replace("_", "-") for name in missing)
            )
        config = AppConfig(
            params=TreeParams(
                start_time=args.start_time,
                end_time=args.end_time,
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
        start_time=args.start_time,
        end_time=args.end_time,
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


def _run_build(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    say = (lambda message: print(message, file=sys.stderr)) if config.verbose else (lambda m: None)

    source = make_source(config, say)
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
            "start_time": str(config.params.start_time),
            "end_time": str(config.params.end_time),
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


def _run_serve(args: argparse.Namespace) -> int:
    import os

    if args.registry:
        os.environ["CALLTREES_REGISTRY"] = args.registry
    try:
        import uvicorn
    except ImportError:
        print("the service needs its dependencies: pip install -e .", file=sys.stderr)
        return EXIT_ERROR

    print(f"calltrees service on http://{args.host}:{args.port}  (API docs at /docs)")
    uvicorn.run("calltrees.service.app:app", host=args.host, port=args.port)
    return EXIT_OK


def _default_argv(argv: list[str] | None) -> list[str]:
    """Bare `calltrees` runs the server -- the one thing you want daily.

    Only a completely empty invocation gets the default; any argument at all
    (including -h) goes through normal parsing.
    """
    if argv is None:
        argv = sys.argv[1:]
    return argv if argv else ["serve"]


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(_default_argv(argv))
    handlers = {"build": _run_build, "sample": _run_sample,
                "validate": _run_validate, "serve": _run_serve}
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
