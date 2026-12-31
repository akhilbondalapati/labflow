"""What every benchmark records about where it ran, and how it reaches the database's container."""

import os
import platform
import shutil
import subprocess
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

ROOT = Path(__file__).parent.parent
LIBRARIES = ("fastapi", "sqlalchemy", "psycopg", "numpy")
# What a result depends on. Results and documents may change between two benchmarks.
MEASURED_CODE = ("backend/app", "backend/migrations", "backend/uv.lock", "benchmarks/*.py")
IMAGE = "python:3.12-slim-trixie"  # of the API, so it is there already

DROP_FROM_MEMORY = """
import glob, os, sys
for name in glob.glob(sys.argv[1]):
    file = os.open(name, os.O_RDONLY)
    os.fsync(file)
    os.posix_fadvise(file, 0, 0, os.POSIX_FADV_DONTNEED)
    os.close(file)
"""


def output(*command: str) -> str:
    """What a program prints, or nothing if it is missing or fails."""
    if not shutil.which(command[0]):
        return ""
    done = subprocess.run(command, capture_output=True, text=True, check=False, cwd=ROOT)
    return done.stdout.strip() if done.returncode == 0 else ""


def commit() -> str:
    """The measured version of the code, and whether it was changed since."""
    changed = output("git", "status", "--porcelain", "--", *MEASURED_CODE)
    return output("git", "rev-parse", "--short=10", "HEAD") + (" with changes" if changed else "")


def power() -> str:
    """Laptops can be slower on battery. Only macOS is asked."""
    found = output("pmset", "-g", "batt")
    return "battery" if "Battery Power" in found else "mains" if "AC Power" in found else ""


def describe(connection: Connection, where: str, settings: str) -> dict[str, Any]:
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return {
        # A laptop and a server in a data center are not comparable, so this comes first.
        "where": where,
        "cpu": output("sysctl", "-n", "machdep.cpu.brand_string") or platform.processor(),
        "cpu_cores": os.cpu_count(),
        "memory_gb": round(memory / 2**30),
        "operating_system": platform.platform(terse=True),
        "docker": output(
            "docker", "info", "--format", "{{.NCPU}} CPUs, {{.MemTotal}} bytes of memory"
        ),
        "postgresql": connection.scalar(text("SHOW server_version")),
        "python": platform.python_version(),
        "libraries": {name: version(name) for name in LIBRARIES},
        "settings": settings,
        "commit": commit(),
        "power": power(),
        # Whatever else this computer was doing, as processes that wanted a core.
        "load_before": round(os.getloadavg()[0], 1),
    }


def today() -> str:
    return datetime.now(UTC).date().isoformat()


def database_container() -> str:
    """The container of PostgreSQL, or nothing if it runs elsewhere."""
    return output("docker", "compose", "ps", "--quiet", "db")


def database_cpu_seconds(container: str) -> float | None:
    """Processor time of all PostgreSQL processes since the container started."""
    if not container:
        return None
    lines = output("docker", "exec", container, "cat", "/sys/fs/cgroup/cpu.stat").splitlines()
    found = dict(line.split() for line in lines)
    return int(found["usage_usec"]) / 1_000_000 if "usage_usec" in found else None


def forget(connection: Connection, container: str, files: bool) -> None:
    """Put the connected database in the state after a restart of PostgreSQL, or with `files`, of
    the computer. The other databases of the server are left alone, so nothing has to stop."""
    # The connections of the API also remember tables and plans.
    connection.execute(
        text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
             " WHERE datname = current_database() AND pid <> pg_backend_pid()")
    )  # fmt: skip
    connection.execute(text("CREATE EXTENSION IF NOT EXISTS pg_buffercache"))
    skipped = connection.scalar(
        text("SELECT sum((pg_buffercache_evict_relation(oid)).buffers_skipped)"
             # This query itself is using a few pages of the catalog.
             " FILTER (WHERE oid >= 16384)"
             " FROM pg_class WHERE relkind IN ('r', 'i', 't', 'm')")
    )  # fmt: skip
    if skipped:
        raise RuntimeError(f"{skipped} pages stayed in memory, because something uses them")
    if files:
        folder = connection.scalar(
            text("SELECT current_setting('data_directory') || '/base/' || oid || '/*'"
                 " FROM pg_database WHERE datname = current_database()")
        )  # fmt: skip
        subprocess.run(
            ["docker", "run", "--rm", "--network", "none", "--volumes-from", f"{container}:ro",
             IMAGE, "python", "-c", DROP_FROM_MEMORY, folder],
            check=True, capture_output=True,
        )  # fmt: skip
