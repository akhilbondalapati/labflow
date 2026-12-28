"""Write the API description that the frontend's types are generated from.

Run with `make types`. A test fails if the committed file no longer matches the API.
"""

import json
import sys
from pathlib import Path

from app.core.config import Settings
from app.main import create_app

OPENAPI_FILE = Path(__file__).parents[2] / "frontend" / "openapi.json"


def describe_api() -> str:
    # The description does not depend on the settings, and no connection is opened.
    settings = Settings.model_validate(
        {"database_url": "postgresql+psycopg://nobody@localhost/nothing", "log_level": "ERROR"}
    )
    return json.dumps(create_app(settings).openapi(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    OPENAPI_FILE.write_text(describe_api())
    print(f"wrote {OPENAPI_FILE}", file=sys.stderr)
