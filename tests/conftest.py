import os
import pytest

from app import create_app
from config import TestConfig
from database.db import db


@pytest.fixture
def app(tmp_path):
    class LocalTestConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
        UPLOAD_FOLDER = str(tmp_path / "uploads")
        EXPORT_FOLDER = str(tmp_path / "exports")
        LOG_FOLDER = str(tmp_path / "logs")
        SAMPLE_FOLDER = str(tmp_path / "samples")

    flask_app = create_app(LocalTestConfig)
    with flask_app.app_context():
        yield flask_app
        db.remove_session()


@pytest.fixture
def client(app):
    return app.test_client()
