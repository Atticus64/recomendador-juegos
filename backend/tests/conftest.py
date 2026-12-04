"""Fixtures compartidas para las pruebas de la API y de las vistas Jinja."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@pytest.fixture()
def app(tmp_path, monkeypatch):
    """Aplicación Flask apoyada en una base SQLite temporal sembrada."""
    db_path = tmp_path / "test_steam.db"
    monkeypatch.setenv("SQLITE_DB_PATH", str(db_path))
    # Se fija vacío (no se borra) para que load_dotenv de app.py no vuelva a
    # activar Turso desde backend/.env y las pruebas siempre usen SQLite.
    monkeypatch.setenv("TURSO_DATABASE_URL", "")
    monkeypatch.setenv("TURSO_AUTH_TOKEN", "")
    monkeypatch.setenv("TURSO_USE_REPLICA", "0")

    from seed import run_seed

    run_seed(db_path=db_path)

    from app import create_app

    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "clave-de-pruebas",
            "CSRF_ENABLED": False,
        }
    )


@pytest.fixture()
def client(app):
    return app.test_client()
