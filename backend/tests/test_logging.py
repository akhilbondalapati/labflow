import json
import logging

import pytest

from app.core.logging import configure_logging


def test_all_loggers_write_one_json_object_per_line(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO")
    logging.getLogger("labflow.test").info("line one\nline two", extra={"fields": {"rows": 3}})
    logging.getLogger("uvicorn.error").info("server message")
    logging.getLogger("uvicorn.access").info("replaced by our own access log")
    logging.getLogger("labflow.test").debug("below the level")

    first, second = (json.loads(line) for line in capsys.readouterr().out.splitlines())
    assert first["message"] == "line one\nline two"
    assert first["rows"] == 3
    assert first["timestamp"].endswith("+00:00")
    assert second["logger"] == "uvicorn.error"
