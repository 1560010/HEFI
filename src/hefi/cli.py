"""Command-line entrypoint for HEFI collectors."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from hefi.collectors import get_collector
from hefi.config import load_settings
from hefi.deliverables import ensure_deliverable_skeletons


def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hefi",
        description="HEFI Phase 1 data-collection framework",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Optional YAML config path (default: config/default.yaml)",
    )
    parser.add_argument("-v", "--verbose", action="store_true")

    sub = parser.add_subparsers(dest="command", required=True)

    smoke = sub.add_parser("smoke", help="Run smoke download(s)")
    smoke.add_argument(
        "--source",
        action="append",
        dest="sources",
        help="Source id (repeatable). Default: wb_wdi,ilostat,oecd_de",
    )

    collect = sub.add_parser("collect", help="Run a collector mode")
    collect.add_argument("--source", required=True)
    collect.add_argument("--mode", default="smoke")
    collect.add_argument(
        "--indicator",
        action="append",
        dest="indicators",
        default=[],
        help="Indicator code / id (repeatable)",
    )

    sub.add_parser("init-deliverables", help="Write empty deliverable CSV skeletons")
    sub.add_parser("list-sources", help="List registered collectors")
    sub.add_parser(
        "compute-basic",
        help="Compute Basic HEFI dimensional metrics (D1–D5; no composite)",
    )
    sub.add_parser(
        "compute-composite-trial",
        help=(
            "EXPERIMENTAL equal-weight composite from Basic dims "
            "(not official ranking; requires compute-basic outputs)"
        ),
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.verbose)
    settings = load_settings(args.config)

    if args.command == "list-sources":
        # Force registry load
        from hefi.collectors import COLLECTOR_REGISTRY

        for sid in (
            "wb_wdi",
            "ilostat",
            "oecd_de",
            "wb_pip",
            "wid",
            "eurostat",
            "bis_stats",
            "un_sdg",
            "china_nbs",
            "china_pboc",
            "faostat",
        ):
            get_collector(sid)
        for source_id, cls in sorted(COLLECTOR_REGISTRY.items()):
            print(f"{source_id}\t{cls.priority}\t{cls.__name__}")
        return 0

    if args.command == "init-deliverables":
        paths = ensure_deliverable_skeletons(settings.deliverables_dir)
        # Always report existing directory contents
        existing = sorted(settings.deliverables_dir.glob("*.csv"))
        print(f"Deliverables dir: {settings.deliverables_dir}")
        for path in existing:
            flag = "created" if path in paths else "exists"
            print(f"  [{flag}] {path.name}")
        return 0

    if args.command == "smoke":
        sources = args.sources or ["wb_wdi", "ilostat", "oecd_de"]
        ensure_deliverable_skeletons(settings.deliverables_dir)
        exit_code = 0
        for source_id in sources:
            cls = get_collector(source_id)
            collector = cls(settings)
            try:
                result = collector.smoke()
            finally:
                collector.close()
            payload = {
                "source_id": result.source_id,
                "ok": result.ok,
                "message": result.message,
                "stats": result.stats,
                "artifacts": {k: str(v) for k, v in result.artifacts.items()},
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            if not result.ok:
                exit_code = 1
        return exit_code

    if args.command == "collect":
        cls = get_collector(args.source)
        collector = cls(settings)
        kwargs = {"mode": args.mode}
        if args.indicators:
            if args.source == "ilostat":
                kwargs["indicator_ids"] = args.indicators
            else:
                kwargs["indicators"] = args.indicators
        try:
            result = collector.collect(**kwargs)
        finally:
            collector.close()
        print(
            json.dumps(
                {
                    "source_id": result.source_id,
                    "ok": result.ok,
                    "message": result.message,
                    "stats": result.stats,
                    "artifacts": {k: str(v) for k, v in result.artifacts.items()},
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if result.ok else 1

    if args.command == "compute-basic":
        from hefi.compute.pipeline import run_basic_dimensions

        summary = run_basic_dimensions(settings)
        print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
        return 0 if summary.get("validation_ok") else 1

    if args.command == "compute-composite-trial":
        from hefi.compute.composite_pipeline import run_composite_trial

        summary = run_composite_trial(settings)
        print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
        # Trial always returns structured summary; failure is missing inputs (raises).
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
