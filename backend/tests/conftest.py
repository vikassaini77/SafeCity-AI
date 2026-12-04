"""Shared pytest fixtures for SafeCity AI backend tests."""

import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Prevent Ultralytics from writing outside the workspace in restricted sandboxes
os.environ.setdefault("YOLO_CONFIG_DIR", str(BACKEND_DIR / ".pytest_cache" / "ultralytics"))


@pytest.fixture(autouse=True)
def isolated_test_db(tmp_path, monkeypatch):
    """Route SQLAlchemy engine/SessionLocal to a clean temporary SQLite DB per test."""
    from app.utils import database

    db_file = tmp_path / "test_safecity.db"
    test_engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    test_session_local = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    monkeypatch.setattr(database, "engine", test_engine)
    monkeypatch.setattr(database, "SessionLocal", test_session_local)
    database.init_db()
    yield
    test_engine.dispose()

