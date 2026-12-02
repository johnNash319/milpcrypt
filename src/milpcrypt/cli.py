"""Command-line interface for milpcrypt."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .presets import get_preset, list_presets, resolve_sbox
from .report import (
    format_ddt,
    format_differentials,
    format_summary,
    write_ddt_csv,
    write_differential_report,
    write_differentials_csv,
    write_differentials_json,
)
from .sbox import ImpossibleClass
from .thesis import format_checks, run_checks

_CLASS_CHOICES = {
    "zero-nonzero": ImpossibleClass.ZERO_TO_NONZERO,
    "nonzero-zero": ImpossibleClass.NONZERO_TO_ZERO,
    "low-weight": ImpossibleClass.LOW_WEIGHT,
    "other": ImpossibleClass.OTHER,
}


def _add_sbox_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "spec",
        help=(
            "S-box preset name (present, prince, prince-inverse, klein), "
            "a file path, a hex nibble string, or a comma-separated "
            "value list"
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="milpcrypt",
        description=(
            "MILP cryptanalysis toolkit: extract possible and impossible "
            "S-box differential paths."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    presets = subparsers.add_parser(
        "presets", help="list built-in S-box presets"
    )
    presets.set_defaults(handler=_cmd_presets)

    info = subparsers.add_parser(
        "info", help="show DDT summary and impossible-path classes"
    )
    _add_sbox_argument(info)
    info.add_argument("--json", action="store_true", help="emit JSON")
    info.set_defaults(handler=_cmd_info)

    ddt = subparsers.add_parser("ddt", help="print or export the DDT")
    _add_sbox_argument(ddt)
    ddt.add_argument(
        "--csv", metavar="PATH", help="write the full DDT to a CSV file"
    )
    ddt.add_argument(
        "--max-bits",
        type=int,
        default=5,
        help="largest DDT allowed in the terminal (default: 5)",
    )
    ddt.set_defaults(handler=_cmd_ddt)

    diff = subparsers.add_parser(
        "differentials", help="list possible or impossible differential paths"
    )
    _add_sbox_argument(diff)
    diff.add_argument(
        "--kind",
        choices=("all", "possible", "impossible"),
        default="all",
        help="which paths to list (default: all)",
    )
    diff.add_argument(
        "--class",
        dest="category",
        choices=tuple(_CLASS_CHOICES),
        help="filter impossible paths by thesis class",
    )
    diff.add_argument(
        "--limit",
        type=int,
        default=60,
        help="terminal rows to show; 0 means all (default: 60)",
    )
    diff.add_argument(
        "--include-zero-path",
        action="store_true",
        help="include the (0,0) path when listing possible paths",
    )
    diff.add_argument(
        "--csv", metavar="PATH", help="write matching paths to CSV"
    )
    diff.add_argument(
        "--json", metavar="PATH", help="write matching paths to JSON"
    )
    diff.set_defaults(handler=_cmd_differentials)

    report = subparsers.add_parser(
        "report",
        help="write a Possibles/Impossibles text report",
    )
    _add_sbox_argument(report)
    report.add_argument(
        "--output",
        "-o",
        required=True,
        metavar="PATH",
        help="text file to write",
    )
    report.add_argument(
        "--skip-zero-path",
        action="store_true",
        help="omit the trivial (0,0) path from the possible section",
    )
    report.set_defaults(handler=_cmd_report)

    hull = subparsers.add_parser(
        "hull",
        help="compute convex-hull facets from a differential CSV/TXT file",
    )
    hull.add_argument(
        "input",
        help=(
            "CSV or TXT output from 'differentials' or 'report'"
        ),
    )
    hull.add_argument(
        "--set",
        dest="set_kind",
        choices=("possibles", "impossibles", "all"),
        default="possibles",
        help="which parsed set to hull (default: possibles)",
    )
    hull.add_argument(
        "--bits",
        type=int,
        help="S-box bit width when the input lacks binary columns",
    )
    hull.add_argument(
        "--output",
        "-o",
        metavar="PATH",
        help="write the text hull report",
    )
    hull.add_argument(
        "--json",
        metavar="PATH",
        help="write full facet data as JSON",
    )
    hull.add_argument(
        "--csv",
        metavar="PATH",
        help="write facet coefficients as CSV",
    )
    hull.add_argument(
        "--limit",
        type=int,
        default=20,
        help="terminal inequalities to show; 0 means all (default: 20)",
    )
    hull.set_defaults(handler=_cmd_hull)

    active = subparsers.add_parser(
        "active-sboxes",
        help="build/solve an SPN MILP model for minimum active S-boxes",
    )
    source = active.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--preset",
        choices=("present",),
        help="use a built-in SPN preset",
    )
    source.add_argument(
        "--sbox",
        metavar="SPEC",
        help="S-box preset/hex/value-list for a custom SPN",
    )
    active.add_argument(
        "--permutation",
        metavar="SPEC",
        help=(
            "bit permutation as a file or comma/space list; "
            "required with --sbox"
        ),
    )
    active.add_argument(
        "--permutation-convention",
        choices=("destination", "source"),
        default="destination",
        help=(
            "destination: permutation[i] is the output position of input i; "
            "source: permutation[j] is the input bit moved to output j"
        ),
    )
    active.add_argument(
        "--rounds",
        type=int,
        required=True,
        help="number of S-box layers/rounds",
    )
    active.add_argument(
        "--sbox-inequalities",
        choices=("milp", "greedy", "all"),
        default="milp",
        help=(
            "S-box cut set: milp set-cover, greedy, or all cutting facets "
            "(default: milp)"
        ),
    )
    active.add_argument(
        "--window-size",
        type=int,
        help=(
            "add sliding-window lower bounds from a k-round submodel; "
            "for PRESENT-10 use 5 to prove the bound 20"
        ),
    )
    active.add_argument(
        "--window-time-limit",
        type=float,
        default=600.0,
        help="time limit for each window-bound submodel (default: 600)",
    )
    active.add_argument(
        "--lp",
        metavar="PATH",
        help="write the Gurobi LP model to this file",
    )
    active.add_argument(
        "--json",
        metavar="PATH",
        help="write model summary and solution as JSON",
    )
    active.add_argument(
        "--time-limit",
        type=float,
        default=600.0,
        help="Gurobi time limit in seconds; 0 means no limit (default: 600)",
    )
    active.add_argument(
        "--mip-gap",
        type=float,
        default=0.0,
        help="relative MIP gap target (default: 0)",
    )
    active.add_argument(
        "--threads",
        type=int,
        help="optional Gurobi thread limit",
    )
    active.add_argument(
        "--verbose",
        action="store_true",
        help="show the Gurobi log",
    )
    active.add_argument(
        "--build-only",
        action="store_true",
        help="build/write the model but do not solve it",
    )
    active.set_defaults(handler=_cmd_active_sboxes)

    ui = subparsers.add_parser(
        "ui",
        help="launch the local graphical user interface",
    )
    ui.add_argument(
        "--port",
        type=int,
        default=8501,
        help="local Streamlit port (default: 8501)",
    )
    ui.set_defaults(handler=_cmd_ui)

    thesis = subparsers.add_parser(
        "thesis-check",
        help="compare computed values with the numbers printed in the thesis",
    )
    thesis.add_argument(
        "--strict",
        action="store_true",
        help="exit with status 1 if any consistency check fails",
    )
    thesis.add_argument("--json", action="store_true", help="emit JSON")
    thesis.set_defaults(handler=_cmd_thesis_check)

    return parser


def _cmd_presets(args: argparse.Namespace) -> int:
    print(
        f"{'key':<16} {'name':<16} {'bits':>4}  {'S-box':<20} source"
    )
    print("-" * 100)
    for preset in list_presets():
        sbox = get_preset(preset.key)
        print(
            f"{preset.key:<16} {preset.name:<16} {sbox.bits:>4}  "
            f"{preset.table_hex:<20} {preset.source}"
        )
    return 0


def _cmd_info(args: argparse.Namespace) -> int:
    sbox = resolve_sbox(args.spec)
    summary = sbox.summary()
    if args.json:
        payload = {
            "sbox": {
                "name": sbox.name,
                "bits": sbox.bits,
                "hex": sbox.to_hex,
                "table": list(sbox.table),
            },
            "summary": asdict(summary),
        }
        print(json.dumps(payload, indent=2))
    else:
        print(format_summary(sbox, summary))
    return 0


def _cmd_ddt(args: argparse.Namespace) -> int:
    sbox = resolve_sbox(args.spec)
    if args.csv:
        path = write_ddt_csv(args.csv, sbox)
        print(
            f"Wrote {sbox.size}x{sbox.size} DDT for {sbox.name} to {path}"
        )
        return 0
    print(format_ddt(sbox, max_bits=args.max_bits))
    return 0


def _cmd_differentials(args: argparse.Namespace) -> int:
    if args.limit < 0:
        raise ValueError("--limit must be nonnegative")
    if args.category and args.kind != "impossible":
        raise ValueError("--class can only be used with --kind impossible")

    sbox = resolve_sbox(args.spec)
    classes = sbox.classify_impossible()

    if args.kind == "possible":
        differentials = list(
            sbox.possible_differentials(
                include_zero_path=args.include_zero_path
            )
        )
        display_classes = None
        label = "possible"
        json_kind = "possible"
    elif args.kind == "impossible":
        if args.category:
            category = _CLASS_CHOICES[args.category]
            differentials = list(classes[category])
            label = f"impossible ({category.value})"
            json_kind = f"impossible:{category.value}"
        else:
            differentials = list(sbox.impossible_differentials())
            label = "impossible"
            json_kind = "impossible"
        display_classes = classes
    else:
        differentials = list(sbox.iter_all_differentials())
        display_classes = None
        label = "all"
        json_kind = "all"

    differentials.sort(key=lambda d: (d.delta_in, d.delta_out))

    exports: list[str] = []
    if args.csv:
        path = write_differentials_csv(
            args.csv,
            sbox,
            differentials,
            classes if args.kind == "impossible" else None,
        )
        exports.append(str(path))
    if args.json:
        path = write_differentials_json(
            args.json,
            sbox,
            differentials,
            classes if args.kind == "impossible" else None,
            kind=json_kind,
        )
        exports.append(str(path))

    if args.kind == "impossible":
        zero_path_text = "n/a"
    else:
        zero_path_included = args.kind == "all" or args.include_zero_path
        zero_path_text = "yes" if zero_path_included else "no"
    print(
        f"{sbox.name}: {len(differentials)} {label} differential paths "
        f"(zero path included: {zero_path_text})"
    )
    if exports:
        print("Wrote: " + ", ".join(exports))
        return 0

    limit = None if args.limit == 0 else args.limit
    print(
        format_differentials(
            sbox,
            differentials,
            limit=limit,
            classes=display_classes,
        )
    )
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    sbox = resolve_sbox(args.spec)
    path = write_differential_report(
        args.output,
        sbox,
        include_zero_path=not args.skip_zero_path,
    )
    summary = sbox.summary()
    possible_count = (
        summary.possible_nonzero
        if args.skip_zero_path
        else summary.possible
    )
    print(
        f"Wrote {possible_count} possible and {summary.impossible} "
        f"impossible differential paths for {sbox.name} to {path}"
    )
    return 0


def _cmd_hull(args: argparse.Namespace) -> int:
    if args.limit < 0:
        raise ValueError("--limit must be nonnegative")

    try:
        from .hull import (
            compute_convex_hull_from_file,
            format_hull_inequalities,
            format_hull_summary,
            write_hull_csv,
            write_hull_json,
            write_hull_report,
        )
    except ImportError as exc:
        raise RuntimeError(
            "convex-hull support requires scipy; install with "
            'python -m pip install -e ".[hull]"'
        ) from exc

    result = compute_convex_hull_from_file(
        args.input,
        set_kind=args.set_kind,
        bits=args.bits,
    )
    print(format_hull_summary(result))

    exports: list[str] = []
    if args.output:
        exports.append(str(write_hull_report(args.output, result)))
    if args.json:
        exports.append(str(write_hull_json(args.json, result)))
    if args.csv:
        exports.append(str(write_hull_csv(args.csv, result)))

    if exports:
        print("Wrote: " + ", ".join(exports))
        return 0

    print("")
    limit = None if args.limit == 0 else args.limit
    print(format_hull_inequalities(result, limit=limit))
    return 0


def _cmd_active_sboxes(args: argparse.Namespace) -> int:
    if args.rounds < 1:
        raise ValueError("--rounds must be at least 1")
    if args.sbox and not args.permutation:
        raise ValueError("--permutation is required with --sbox")
    if args.preset and args.permutation:
        raise ValueError("--permutation is only used with --sbox")

    try:
        from .spn import SPN, SPNModel, parse_permutation
    except ImportError as exc:
        raise RuntimeError(
            "SPN models require scipy and gurobipy; install with "
            'python -m pip install -e ".[milp]"'
        ) from exc

    if args.preset:
        spn = SPN.from_preset(args.preset, args.rounds)
    else:
        sbox = resolve_sbox(args.sbox)
        permutation = parse_permutation(
            args.permutation, convention=args.permutation_convention
        )
        spn = SPN(
            name=f"custom-{sbox.name}",
            sbox=sbox,
            permutation=permutation,
            rounds=args.rounds,
        )

    try:
        model = SPNModel(
            spn,
            sbox_inequalities=args.sbox_inequalities,
            window_size=args.window_size,
            window_time_limit=(
                args.window_time_limit
                if args.window_time_limit > 0
                else None
            ),
        )
    except ImportError as exc:
        raise RuntimeError(str(exc)) from exc

    summary = model.summary()
    print(summary.format_text())

    exports: list[str] = []
    if args.lp:
        exports.append(str(model.to_lp(args.lp)))
        print(f"Wrote LP model: {exports[-1]}")

    payload = {"model": asdict(summary)}
    if args.build_only:
        if args.json:
            solution_path = Path(args.json).expanduser()
            solution_path.parent.mkdir(parents=True, exist_ok=True)
            solution_path.write_text(
                json.dumps(payload, indent=2) + "\n", encoding="utf-8"
            )
            print(f"Wrote model summary: {solution_path}")
        return 0

    solution = model.solve(
        time_limit=args.time_limit if args.time_limit > 0 else None,
        mip_gap=args.mip_gap,
        output=args.verbose,
        threads=args.threads,
    )
    print("")
    print(solution.format_text())
    if not solution.is_optimal:
        print(
            "Warning: time limit reached; this is the best characteristic "
            "found, not a proof of optimality."
        )

    payload["solution"] = solution.to_dict()
    if args.json:
        path = Path(args.json).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote JSON: {path}")
    return 0


def _cmd_ui(args: argparse.Namespace) -> int:
    try:
        import streamlit  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "the UI requires streamlit; install with "
            'python -m pip install -e ".[ui]"'
        ) from exc

    app = Path(__file__).with_name("ui_app.py")
    if not app.exists():
        raise RuntimeError(f"UI app not found: {app}")

    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(app),
        "--server.address",
        "127.0.0.1",
        "--server.port",
        str(args.port),
        "--server.headless",
        "false",
        "--browser.gatherUsageStats",
        "false",
    ]
    try:
        return subprocess.call(command)
    except KeyboardInterrupt:
        return 0


def _cmd_thesis_check(args: argparse.Namespace) -> int:
    checks = run_checks()
    passed = sum(1 for check in checks if check.ok)
    failed = len(checks) - passed

    if args.json:
        payload = {
            "passed": passed,
            "failed": failed,
            "checks": [asdict(check) for check in checks],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(format_checks(checks))

    if args.strict and failed:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except (ValueError, OSError, ImportError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
