"""Command line: python -m labsim --out ../data/default"""

import argparse
import sys
import time
from pathlib import Path

from pydantic import ValidationError

from labsim.config import load_config
from labsim.output import write_simulation
from labsim.simulate import simulate


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="labsim", description="Generate synthetic laboratory records with known faults."
    )
    parser.add_argument("--out", type=Path, required=True, help="folder to create")
    parser.add_argument("--config", type=Path, help="TOML file with simulation parameters")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--days", type=int)
    parser.add_argument("--laboratories", type=int)
    parser.add_argument(
        "--first-id", type=int, help="start of the numbers, for data that is added to another run"
    )
    parser.add_argument("--format", choices=["csv", "jsonl"], default="csv")
    parser.add_argument(
        "--partition", choices=["none", "day"], default="none", help="one file, or one per day"
    )
    parser.add_argument("--force", action="store_true", help="replace an earlier output")
    args = parser.parse_args(arguments)

    started = time.perf_counter()
    try:
        config = load_config(
            args.config,
            seed=args.seed,
            days=args.days,
            laboratories=args.laboratories,
            first_id=args.first_id,
        )
        manifest = write_simulation(
            simulate(config), args.out, args.format, args.partition, replace=args.force
        )
    except (ValidationError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    expected = manifest["expected"]
    print(
        f"{expected['rows']:,} rows in {len(manifest['source_files'])} file(s) at {args.out}\n"
        f"A correct pipeline accepts {expected['accept']:,}, rejects {expected['reject']:,} "
        f"and skips {expected['duplicate']:,} duplicates.\n"
        f"Finished in {time.perf_counter() - started:.1f} s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
