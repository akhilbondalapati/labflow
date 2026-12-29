"""Command line: python -m app.anomaly_detection"""

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from app.anomaly_detection.config import load_config
from app.anomaly_detection.store import DetectionBusyError, DetectionSummary, run_detection
from app.core.config import Settings
from app.core.logging import configure_logging
from app.ingestion.pipeline import DATABASE_ERRORS, ingestion_engine


def describe(summary: DetectionSummary) -> str:
    if summary.checked_until is None:
        return "Nothing has been ingested yet, so there is nothing to check."
    total = summary.found.total()
    lines = [
        f"{total} anomalies in {summary.tests:,} tests up to {summary.checked_until:%Y-%m-%d %H:%M}"
        f" UTC: {summary.new} new, {summary.active} still active, in {summary.seconds:.1f} s",
        *(f"  {count:>5}  {category}" for category, count in summary.found.most_common()),
        f"Model: statistical {summary.version}",
    ]
    return "\n".join(lines)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.anomaly_detection",
        description="Look for unusual operations in everything that was ingested.",
    )
    parser.add_argument("--config", type=Path, help="TOML file with thresholds")
    args = parser.parse_args(arguments)
    configure_logging("WARNING")  # The summary below is for people.
    try:
        config = load_config(args.config)
        engine = ingestion_engine(Settings(), "labflow-anomaly-detection")
        try:
            print(describe(run_detection(engine, config)))
        finally:
            engine.dispose()
    except (DetectionBusyError, ValidationError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except DATABASE_ERRORS as error:
        cause = getattr(error, "orig", None) or error
        print(f"error: database: {type(cause).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
