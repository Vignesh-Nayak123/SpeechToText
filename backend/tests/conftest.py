import os
import sys
import tempfile
from pathlib import Path

# Configure the app for tests *before* it is imported: temp SQLite DB, no Whisper model.
_db_file = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_db_file.as_posix()}"
os.environ["STT_ENABLED"] = "false"
os.environ["OUTPUT_SCRIPT"] = "roman"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    with TestClient(app) as c:  # runs the lifespan (creates tables)
        yield c
