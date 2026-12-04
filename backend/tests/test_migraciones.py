"""Pruebas del runner de migraciones y del seed condicional."""

from __future__ import annotations

import pytest

import db
from seed import run_seed, run_seed_if_needed


def _tablas(db_path) -> set[str]:
    filas = db.query_all(
        "SELECT name FROM sqlite_master WHERE type = 'table'",
        db_path=db_path,
    )
    return {fila["name"] for fila in filas}


def test_migraciones_crean_esquema_y_son_idempotentes(tmp_path) -> None:
    db_path = tmp_path / "migraciones.db"

    aplicadas = db.run_migrations(db_path=db_path)
    assert "0001_esquema_inicial" in aplicadas
    assert {"juegos", "usuarios", "interacciones", "app_meta"} <= _tablas(db_path)

    assert db.run_migrations(db_path=db_path) == []
    estado = db.migration_status(db_path=db_path)
    assert estado["aplicadas"] == ["0001_esquema_inicial"]
    assert estado["pendientes"] == []
    assert estado["modificadas"] == []


def test_detecta_migracion_ya_aplicada_modificada(tmp_path) -> None:
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    migracion = migrations_dir / "0001_prueba.sql"
    migracion.write_text("CREATE TABLE prueba (id INTEGER);", encoding="utf-8")
    db_path = tmp_path / "migraciones.db"

    db.run_migrations(db_path=db_path, migrations_dir=migrations_dir)

    migracion.write_text(
        "CREATE TABLE prueba (id INTEGER, nombre TEXT);",
        encoding="utf-8",
    )

    estado = db.migration_status(db_path=db_path, migrations_dir=migrations_dir)
    assert estado["modificadas"] == ["0001_prueba"]

    with pytest.raises(RuntimeError, match="ya se aplicó"):
        db.run_migrations(db_path=db_path, migrations_dir=migrations_dir)


def test_seed_se_omite_si_los_json_no_cambiaron(tmp_path) -> None:
    db_path = tmp_path / "seed.db"

    primero = run_seed(db_path=db_path)
    assert primero["juegos"] == 55
    assert primero["usuarios_simulados"] == 10
    assert primero["omitido"] is False

    segundo = run_seed_if_needed(db_path=db_path)
    assert segundo["omitido"] is True
    assert segundo["juegos"] == 55
    assert segundo["usuarios_simulados"] == 10


def test_seed_reset_vuelve_a_cargar_todo(tmp_path) -> None:
    db_path = tmp_path / "seed.db"
    run_seed(db_path=db_path)

    resumen = run_seed_if_needed(reset=True, db_path=db_path)
    assert resumen["omitido"] is False
    assert resumen["juegos"] == 55
    assert resumen["usuarios_simulados"] == 10


def test_replica_se_abre_una_vez_y_solo_sincroniza_al_escribir(monkeypatch, tmp_path) -> None:
    """Modo réplica: lecturas locales sin red; sync al arrancar y tras cada escritura."""
    import sqlite3
    import sys
    import types

    llamadas = {"connect": 0, "sync": 0}

    class ConexionReplica:
        def __init__(self, path):
            self._conn = sqlite3.connect(path, check_same_thread=False)

        def cursor(self):
            return self._conn.cursor()

        def commit(self):
            self._conn.commit()

        def rollback(self):
            self._conn.rollback()

        def sync(self):
            llamadas["sync"] += 1

    def connect(path, **kwargs):
        llamadas["connect"] += 1
        assert kwargs["sync_url"] == "libsql://falso.turso.io"
        return ConexionReplica(path)

    monkeypatch.setitem(sys.modules, "libsql", types.SimpleNamespace(connect=connect))
    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://falso.turso.io")
    monkeypatch.setenv("TURSO_USE_REPLICA", "1")
    monkeypatch.setenv("SQLITE_DB_PATH", str(tmp_path / "x.db"))
    monkeypatch.setattr(db, "BASE_DIR", tmp_path)
    monkeypatch.setattr(db, "_replica_conn", None)

    db.execute("CREATE TABLE t (v INTEGER)")
    assert llamadas == {"connect": 1, "sync": 2}  # sync inicial + sync tras escribir

    db.execute("INSERT INTO t (v) VALUES (?)", (7,))
    assert db.query_all("SELECT v FROM t") == [{"v": 7}]
    assert db.query_one("SELECT v FROM t") == {"v": 7}
    assert llamadas == {"connect": 1, "sync": 3}  # las lecturas no tocan la red
    assert db.backend_info()["modo"] == "replica"
