from app.openapi import OPENAPI_FILE, describe_api


def test_the_committed_api_description_is_current() -> None:
    """The frontend's types are generated from this file. If this fails, run `make types`."""
    assert OPENAPI_FILE.read_text() == describe_api()
