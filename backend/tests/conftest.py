import os
import tempfile
from datetime import datetime
from pathlib import Path

SCRATCH = Path(tempfile.mkdtemp(prefix="smart-doctor-"))
os.environ["DATABASE_URL"] = f"sqlite:///{SCRATCH / 'test.db'}"
os.environ["UPLOAD_DIR"] = str(SCRATCH / "uploads")
os.environ["GROQ_API_KEY"] = "test"

import pytest

import clinic
from database import models
from database.database import Base, SessionLocal, engine
from database.setup import prepare_database


@pytest.fixture(autouse=True)
def friday(monkeypatch):
    """Friday 1 January 2027, 09:10 at the clinic."""
    monkeypatch.setattr(clinic, "now", lambda: datetime(2027, 1, 1, 9, 10))


@pytest.fixture
def db():
    Base.metadata.drop_all(engine)
    prepare_database()
    session = SessionLocal()
    session.add_all(
        [
            models.User(id=1, name="Dr. Test", email="d@test.invalid", role="doctor"),
            models.User(id=2, name="Asha", email="a@test.invalid", role="patient"),
            models.User(id=3, name="Ravi", email="r@test.invalid", role="patient"),
            models.Doctor(id=1, user_id=1, specialization="General"),
        ]
    )
    session.commit()

    yield session
    session.close()
