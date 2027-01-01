"""Files from the request that uploads them to the stored records, with the worker in between."""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text

from app import worker
from app.ingestion import jobs, loading
from app.ingestion.catalog import DEFAULT_CATALOG, read_catalog, store_catalog
from app.ingestion.pipeline import INGESTION_LOCK, INTERRUPTED, ingest, ingestion_engine
from app.main import create_app
from tests.conftest import IngestionDatabase, make_settings
from tests.test_interruption import wait_until
from tests.test_validation import row

pytestmark = pytest.mark.integration

URL = "/api/v1/ingestion/jobs"
BINARY = {"Content-Type": "application/octet-stream"}


def lines(*rows: dict[str, str]) -> bytes:
    return "\n".join(json.dumps(r) for r in rows).encode()


GOOD = lines(row(), row(record_id="REC-2", unit="??"))


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "uploads"


@pytest.fixture
def engine(ingestion_db: IngestionDatabase, folder: Path) -> Iterator[Engine]:
    ingestion_db.clear()
    folder.mkdir()
    engine = ingestion_engine(make_settings(ingestion_db.api_url), "labflow-worker")
    with engine.begin() as connection:
        store_catalog(connection, read_catalog(DEFAULT_CATALOG))
    yield engine
    engine.dispose()


@pytest.fixture
def client(ingestion_db: IngestionDatabase, engine: Engine, folder: Path) -> Iterator[TestClient]:
    settings = make_settings(ingestion_db.api_url, upload_dir=folder, max_upload_mb=1)
    with TestClient(create_app(settings)) as client:
        yield client


def upload(client: TestClient, content: Any = GOOD, name: str = "a.jsonl") -> tuple[int, Any]:
    response = client.post(URL, params={"name": name}, content=content, headers=BINARY)
    return response.status_code, response.json()


def job(client: TestClient, number: int = 1) -> Any:
    return client.get(f"{URL}/{number}").json()


def files(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def change(engine: Engine, sql: str) -> None:
    with engine.begin() as connection:
        connection.execute(text(sql))


def test_an_upload_waits_until_the_worker_ingests_it(
    client: TestClient, engine: Engine, folder: Path
) -> None:
    status, queued = upload(client)
    assert (status, queued["status"], queued["source_name"]) == (202, "pending", "a.jsonl")
    assert (queued["received"], queued["started_at"]) == (0, None)
    assert files(folder) == ["1.jsonl"]
    assert (folder / "1.jsonl").read_bytes() == GOOD

    assert worker.ingest_next(engine, folder)
    done = job(client)
    assert (done["status"], done["received"], done["accepted"]) == ("succeeded", 2, 1)
    assert done["source_name"] == "a.jsonl"
    assert done["reasons"] == {"unknown_unit": 1}
    assert files(folder) == []
    assert not worker.ingest_next(engine, folder)


def test_the_answer_says_where_to_follow_the_job(client: TestClient) -> None:
    response = client.post(URL, params={"name": "a.csv"}, content=b"x", headers=BINARY)
    assert client.get(f"/api/v1{response.headers['location']}").json()["id"] == 1


def test_uploads_are_ingested_in_the_order_they_came(
    client: TestClient, engine: Engine, folder: Path
) -> None:
    for n in range(11):  # As text, "10" would come before "9".
        upload(client, lines(row(record_id=f"REC-{n}", sample_id=f"SMP-{n}")))
    order = []
    while (found := jobs.next_upload(engine, folder)) is not None:
        order.append(found[0])
        assert worker.ingest_next(engine, folder)
    assert order == list(range(1, 12))


def test_the_same_content_is_ingested_once(
    client: TestClient, engine: Engine, folder: Path
) -> None:
    assert upload(client)[0] == 202
    # Still waiting, then finished. The name does not matter.
    assert upload(client, name="b.jsonl")[0] == 200
    worker.ingest_next(engine, folder)
    status, known = upload(client, name="c.jsonl")
    assert (status, known["id"], known["status"]) == (200, 1, "succeeded")
    assert files(folder) == []
    # The same bytes in another format are other rows.
    assert upload(client, name="a.csv")[1]["id"] == 2


def test_two_uploads_of_one_file_at_once_become_one_job(client: TestClient, folder: Path) -> None:
    answers: list[tuple[int, Any]] = []
    threads = [threading.Thread(target=lambda: answers.append(upload(client))) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(status for status, _ in answers) == [200, 200, 200, 200, 202]
    assert {body["id"] for _, body in answers} == {1}
    assert files(folder) == ["1.jsonl"]


def test_a_file_that_cannot_be_read_fails_with_a_reason(
    client: TestClient, engine: Engine, folder: Path
) -> None:
    upload(client, b"a,b\n1,2\n", "wrong.csv")
    worker.ingest_next(engine, folder)
    failed = job(client)
    assert failed["status"] == "failed"
    assert failed["error"].startswith("the header lacks columns: record_id")
    # Trying again would not help, so nothing is left to do.
    assert files(folder) == []
    assert not worker.ingest_next(engine, folder)

    # Someone may insist, and then the same job is used again.
    assert upload(client, b"a,b\n1,2\n", "wrong.csv")[0] == 202
    waiting = job(client)
    assert (waiting["status"], waiting["error"], waiting["finished_at"]) == ("pending", None, None)
    assert waiting["started_at"] == failed["started_at"]
    worker.ingest_next(engine, folder)
    assert (job(client)["status"], job(client)["attempts"]) == ("failed", 2)


@pytest.mark.parametrize(
    ("name", "content", "headers", "expected"),
    [
        ("a.xlsx", GOOD, BINARY, 422),
        ("../a.csv", GOOD, BINARY, 422),
        ("a\x00.csv", GOOD, BINARY, 422),
        ("a.csv", b"", BINARY, 400),
        ("a.csv", b"x" * 1_000_001, BINARY, 413),
        # A page of another site can send these types without asking.
        ("a.csv", GOOD, {}, 415),
        ("a.csv", GOOD, {"Content-Type": "text/plain"}, 415),
        ("a.csv", GOOD, {"Content-Type": "multipart/form-data; boundary=x"}, 415),
    ],
)
def test_refused_uploads_leave_nothing_behind(
    client: TestClient, folder: Path, name: str, content: bytes, headers: Any, expected: int
) -> None:
    response = client.post(URL, params={"name": name}, content=content, headers=headers)
    assert response.status_code == expected, response.text
    assert response.json()["error"]["message"]
    assert files(folder) == []
    assert client.get(URL).json()["items"] == []


def test_the_size_is_also_checked_without_an_announcement(client: TestClient, folder: Path) -> None:
    status, body = upload(client, (b"x" * 100_000 for _ in range(11)))  # sent in chunks
    assert (status, body["error"]["message"]) == (413, "A file may have at most 1 MB.")
    assert files(folder) == []
    assert upload(client, (b"x" * 100_000 for _ in range(10)))[0] == 202


def test_an_upload_must_leave_room_for_the_database(
    client: TestClient, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def free(size: int) -> None:
        monkeypatch.setattr(shutil, "disk_usage", lambda _: SimpleNamespace(free=size))

    needed = len(GOOD) + 1_000_000_000
    free(needed - 1)
    status, body = upload(client, GOOD)
    assert (status, body["error"]["code"]) == (507, "insufficient_storage")
    assert "disk space" in body["error"]["message"]
    assert files(folder) == []
    assert client.get(URL).json()["items"] == []
    free(needed)
    assert upload(client, GOOD)[0] == 202

    # Without an announced size, it could be as large as the limit.
    pieces = [b"another,", b"file\n"]
    free(1_001_000_000 - 1)
    assert upload(client, iter(pieces))[0] == 507
    free(1_001_000_000)
    assert upload(client, iter(pieces))[0] == 202


def test_an_upload_that_breaks_off_leaves_nothing_behind(
    ingestion_db: IngestionDatabase, engine: Engine, folder: Path
) -> None:
    """Over a real connection, because the test client always sends everything."""
    import http.client

    port = "8017"
    server = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "uvicorn", "--factory", "app.main:create_app", "--port", port],
        env={**os.environ, "LABFLOW_DATABASE_URL": ingestion_db.api_url,
             "LABFLOW_UPLOAD_DIR": str(folder)},
        stdout=subprocess.PIPE, text=True,
    )  # fmt: skip
    try:
        connection = http.client.HTTPConnection("127.0.0.1", int(port))

        def listening() -> bool:
            try:
                connection.connect()
            except OSError:
                return False
            return True

        wait_until(listening)
        connection.putrequest("POST", f"{URL}?name=a.csv")
        for header, value in {**BINARY, "Content-Length": "1000000"}.items():
            connection.putheader(header, value)
        connection.endheaders(b"x" * 1000)
        wait_until(lambda: len(files(folder)) == 1)
        connection.close()
        wait_until(lambda: files(folder) == [])
    finally:
        server.terminate()
        output, _ = server.communicate(timeout=20)
    assert '"status": 400' in output
    assert "unhandled" not in output
    with engine.connect() as rows:
        assert rows.scalar(text("SELECT count(*) FROM ingestion_runs")) == 0


# What the worker makes of failures


def test_an_interrupted_upload_continues(
    client: TestClient, engine: Engine, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload(client)
    original = loading.store_records

    def lost(*_: Any) -> None:
        raise SystemExit

    monkeypatch.setattr(loading, "store_records", lost)
    with pytest.raises(SystemExit):
        worker.ingest_next(engine, folder)
    assert (job(client)["status"], job(client)["error"]) == ("failed", INTERRUPTED)
    monkeypatch.setattr(loading, "store_records", original)
    # Nobody has to ask again, because the file is still there.
    assert worker.ingest_next(engine, folder)
    assert (job(client)["status"], job(client)["attempts"]) == ("succeeded", 2)


def test_a_killed_worker_continues_after_its_restart(
    client: TestClient, engine: Engine, folder: Path
) -> None:
    upload(client)
    change(engine, "UPDATE ingestion_runs SET status = 'running', started_at = now(), attempts = 1")
    # The answer to a second upload does not pretend that there is a second job.
    assert upload(client)[0] == 200
    assert worker.ingest_next(engine, folder)
    assert (job(client)["status"], job(client)["attempts"]) == ("succeeded", 2)


def test_a_file_that_brings_the_worker_down_is_given_up(
    client: TestClient, engine: Engine, folder: Path
) -> None:
    upload(client)
    change(engine, "UPDATE ingestion_runs SET status = 'running', started_at = now(), attempts = 5")
    assert not worker.ingest_next(engine, folder)
    assert (job(client)["status"], job(client)["error"]) == ("failed", INTERRUPTED)
    assert files(folder) == []
    # It can still be uploaded again.
    assert upload(client)[0] == 202
    assert worker.ingest_next(engine, folder)
    assert job(client)["status"] == "succeeded"


def test_a_lost_file_does_not_wait_forever(
    client: TestClient, engine: Engine, folder: Path
) -> None:
    upload(client)
    (folder / "1.jsonl").unlink()
    assert not worker.ingest_next(engine, folder)
    assert (job(client)["status"], job(client)["error"]) == ("failed", jobs.MISSING)


def test_uploading_a_lost_file_again_brings_it_back(client: TestClient, folder: Path) -> None:
    upload(client)
    (folder / "1.jsonl").unlink()
    status, body = upload(client)
    assert (status, body["id"], files(folder)) == (202, 1, ["1.jsonl"])


def test_a_new_upload_is_not_deleted_with_the_old_one(
    client: TestClient, engine: Engine, folder: Path
) -> None:
    upload(client)
    change(engine, "UPDATE ingestion_runs SET status = 'failed', error = 'x', started_at = now(),"
                   " finished_at = now()")  # fmt: skip
    upload(client)  # between the end of the first attempt and its cleaning up
    jobs.discard(engine, folder, 1, "jsonl")
    assert files(folder) == ["1.jsonl"]


def test_a_waiting_file_that_was_ingested_from_the_command_line(
    client: TestClient, engine: Engine, folder: Path, tmp_path: Path
) -> None:
    upload(client)
    (tmp_path / "same.jsonl").write_bytes(GOOD)
    (summary,) = ingest(engine, [tmp_path / "same.jsonl"])
    assert (summary.run_id, summary.accepted) == (1, 1)
    assert not worker.ingest_next(engine, folder)
    assert files(folder) == []


def test_a_request_is_honored_even_if_the_content_is_known(engine: Engine, tmp_path: Path) -> None:
    """A run that waits must not wait forever, whatever happened to the same content before."""
    source = tmp_path / "a.jsonl"
    source.write_bytes(GOOD)
    list(ingest(engine, [source]))
    change(
        engine,
        "INSERT INTO ingestion_runs (source_name, source_format, source_sha256)"
        " SELECT source_name, source_format, source_sha256 FROM ingestion_runs",
    )
    (summary,) = ingest(engine, [source])
    assert (summary.run_id, summary.skipped, summary.duplicates) == (2, False, 1)


# The process


def run_worker(
    engine: Engine, folder: Path, monkeypatch: pytest.MonkeyPatch, until: Callable[[], bool]
) -> None:
    monkeypatch.setattr(worker, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(worker, "PAUSE_SECONDS", 0.01)
    stop = threading.Event()
    thread = threading.Thread(target=worker.work, args=(engine, folder, stop))
    thread.start()
    try:
        wait_until(until)
    finally:
        stop.set()
        thread.join()


def test_the_analysis_follows_once_after_all_uploads(
    client: TestClient, engine: Engine, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []
    original = worker.analyse

    def analyse(engine: Engine) -> None:
        calls.append(files(folder))
        original(engine)

    monkeypatch.setattr(worker, "analyse", analyse)
    for n in range(3):
        times = {
            name: value.replace("2026-03-02", f"2026-03-0{n + 2}")
            for name, value in row().items()
            if name.endswith("_at")
        }
        upload(client, lines(row(record_id=f"REC-{n}", sample_id=f"SMP-{n}", **times)))
    run_worker(engine, folder, monkeypatch, until=lambda: bool(calls))
    assert calls == [[]]
    assert client.get("/api/v1/anomalies").json()["detector"] is not None
    assert client.get("/api/v1/forecasts").json()["run"] is not None


def test_the_worker_survives_an_outage_and_other_ingestions(
    client: TestClient, engine: Engine, folder: Path, monkeypatch: pytest.MonkeyPatch,
    ingestion_db: IngestionDatabase,
) -> None:  # fmt: skip
    failures = iter([OSError("disk"), OSError("disk")])
    original = worker.ingest_next

    def unreliable(engine: Engine, folder: Path) -> bool:
        if error := next(failures, None):
            raise error
        return original(engine, folder)

    monkeypatch.setattr(worker, "ingest_next", unreliable)
    waited: list[str] = []
    monkeypatch.setattr(worker.logger, "info", lambda text, **_: waited.append(text))
    upload(client)
    other = create_engine(ingestion_db.owner_url)
    with other.connect() as busy:
        busy.execute(text(f"SELECT pg_advisory_lock({INGESTION_LOCK})"))

        def done() -> bool:
            if len(waited) >= 3 and not busy.invalidated:
                assert job(client)["status"] == "pending"
                busy.invalidate()  # ends the other ingestion
            return bool(job(client)["status"] == "succeeded")

        run_worker(engine, folder, monkeypatch, until=done)
    other.dispose()
    assert next(failures, None) is None


def test_a_new_installation_gets_the_catalog(
    ingestion_db: IngestionDatabase, client: TestClient, engine: Engine, folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    ingestion_db.clear()
    upload(client)
    run_worker(engine, folder, monkeypatch, until=lambda: job(client)["status"] == "succeeded")
    assert job(client)["accepted"] == 1


def test_an_existing_catalog_is_left_alone(engine: Engine) -> None:
    change(engine, "UPDATE test_definitions SET category = 'Changed' WHERE code = 'K'")
    worker.ensure_catalog(engine)
    with engine.connect() as connection:
        query = "SELECT category FROM test_definitions WHERE code = 'K'"
        assert connection.scalar(text(query)) == "Changed"


def test_only_old_remains_are_removed(folder: Path) -> None:
    folder.mkdir()
    old, new, other = (folder / name for name in ("receiving-1", "receiving-2", "7.csv"))
    for path in (old, new, other):
        path.touch()
    for path in (old, other):
        os.utime(path, (time.time() - 2 * worker.DAY,) * 2)
    worker.remove_unfinished(folder)
    assert files(folder) == ["7.csv", "receiving-2"]


def test_the_process_ingests_and_stops_when_asked(
    client: TestClient, ingestion_db: IngestionDatabase, folder: Path
) -> None:
    folder.mkdir(exist_ok=True)
    (folder / "receiving-1").touch()
    os.utime(folder / "receiving-1", (time.time() - 2 * worker.DAY,) * 2)
    process = subprocess.Popen(
        [sys.executable, "-m", "app.worker"],
        env={**os.environ, "LABFLOW_DATABASE_URL": ingestion_db.api_url,
             "LABFLOW_UPLOAD_DIR": str(folder)},
        stdout=subprocess.PIPE, text=True,
    )  # fmt: skip
    try:
        upload(client)
        # Deleting the file is the last step. The run is over a moment earlier.
        wait_until(lambda: files(folder) == [])
    finally:
        process.send_signal(signal.SIGTERM)
        output, _ = process.communicate(timeout=20)
    assert process.returncode == 0
    assert '"message": "file ingested"' in output
    assert job(client)["status"] == "succeeded"
