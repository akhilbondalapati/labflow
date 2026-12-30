"""Command line: python -m app.forecasting"""

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import configure_logging
from app.forecasting.config import load_config
from app.forecasting.model import NAME
from app.forecasting.store import ForecastBusyError, ForecastSummary, run_forecast
from app.ingestion.pipeline import DATABASE_ERRORS, ingestion_engine


def percent(value: float | None) -> str:
    return "-" if value is None else f"{value:.1%}"


def describe(summary: ForecastSummary) -> str:
    if summary.trained_to is None:
        return "There is no complete day of data yet, so there is nothing to forecast."
    ready = summary.series - summary.too_short
    lines = [
        f"{ready} forecasts for the 7 days after {summary.trained_to}, in {summary.seconds:.1f} s"
    ]
    if not summary.stored:
        lines[0] += ". Nothing changed since the last run, so nothing new was stored"
    if summary.too_short:
        lines.append(f"Places with too little history for a forecast: {summary.too_short}")
    if summary.empty_days:
        lines.append(
            f"warning: days without any records, which count as zero: {summary.empty_days}."
            " Is a file missing?"
        )
    levels = [
        (f"{level.replace('_', ' ')} ({measure})", values)
        for measure, found in summary.metrics.items()
        for level, values in found.items()
    ]
    if levels:
        lines.append(f"{'On past days':36} {'WAPE':>7} {'MAPE':>7} {'vs naive':>9} {'inside':>7}")
    for name, values in levels:
        naive = values["seasonal_naive_mae"]
        change = percent(values["mae"] / naive - 1) if naive else "-"
        lines.append(
            f"  {name:34} {percent(values['wape']):>7} {percent(values['mape']):>7}"
            f" {change:>9} {percent(values['interval_coverage']):>7}"
        )
    lines.append(f"Model: {NAME} {summary.version}")
    return "\n".join(lines)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.forecasting",
        description="Forecast the workload of the next seven days from everything ingested.",
    )
    parser.add_argument("--config", type=Path, help="TOML file with settings")
    args = parser.parse_args(arguments)
    configure_logging("WARNING")  # The summary below is for people.
    try:
        config = load_config(args.config)
        engine = ingestion_engine(Settings(), "labflow-forecasting")
        try:
            print(describe(run_forecast(engine, config)))
        finally:
            engine.dispose()
    except (ForecastBusyError, ValidationError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except DATABASE_ERRORS as error:
        cause = getattr(error, "orig", None) or error
        print(f"error: database: {type(cause).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
