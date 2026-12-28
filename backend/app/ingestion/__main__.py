"""Command line: python -m app.ingestion files ../data/default/source"""

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import configure_logging
from app.ingestion.catalog import DEFAULT_CATALOG, CatalogError, read_catalog, store_catalog
from app.ingestion.pipeline import (
    DATABASE_ERRORS,
    DEFAULT_BATCH_SIZE,
    IngestionBusyError,
    RunSummary,
    ingest,
    ingestion_engine,
)
from app.ingestion.sources import SourceError


def positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def parse(arguments: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.ingestion", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    catalog = commands.add_parser("catalog", help="load the known laboratories and tests")
    catalog.add_argument("file", type=Path, nargs="?", default=DEFAULT_CATALOG)
    files = commands.add_parser("files", help="ingest CSV, JSON or JSON Lines files")
    files.add_argument("paths", type=Path, nargs="+", help="files, or folders of files")
    files.add_argument("--batch-size", type=positive, default=DEFAULT_BATCH_SIZE)
    files.add_argument(
        "--again", action="store_true", help="start over, even if a file was already ingested"
    )
    return parser.parse_args(arguments)


def describe(run: RunSummary) -> str:
    if run.skipped:
        return f"{run.source}: already ingested, skipped"
    resumed = f"{run.source}: resumed after line {run.resumed_after}\n"
    text = (
        f"{resumed if run.resumed_after is not None else ''}"
        f"{run.source}: {run.received:,} received = {run.accepted:,} accepted"
        f" + {run.rejected:,} rejected + {run.duplicates:,} duplicates,"
        f" in {run.seconds:.1f} s ({run.records_per_second:,.0f} records/s)"
        f"{f'\n{run.source}: stopped: {run.error}' if run.error else ''}"
    )
    return "\n".join([text, *(f"  {n:>7,}  {reason}" for reason, n in run.reasons.most_common())])


def main(arguments: list[str] | None = None) -> int:
    args = parse(arguments)
    failed = False
    configure_logging("WARNING")  # The summary below is for people. Runs are in the database.
    try:
        engine = ingestion_engine(Settings())
        try:
            if args.command == "catalog":
                catalog = read_catalog(args.file)
                with engine.begin() as connection:
                    store_catalog(connection, catalog)
                print(
                    f"{len(catalog.tests)} tests and {len(catalog.laboratories)} laboratories"
                    " are up to date"
                )
            else:
                for run in ingest(engine, args.paths, args.batch_size, args.again):
                    print(describe(run), flush=True)
                    failed = failed or run.error is not None
        finally:
            engine.dispose()
    except (CatalogError, SourceError, IngestionBusyError, ValidationError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except DATABASE_ERRORS as error:
        # Its full text can contain rows and connection details.
        cause = getattr(error, "orig", None) or error
        print(f"error: database: {type(cause).__name__}", file=sys.stderr)
        return 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
