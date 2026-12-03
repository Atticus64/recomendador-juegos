"""Capa única de acceso a datos portable entre SQLite local y Turso (libSQL)."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SQLITE_PATH = BASE_DIR / "steam_rec.db"


def _resolve_sqlite_path(db_path: str | Path | None = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    env_path = os.getenv("SQLITE_DB_PATH")
    if env_path:
        path = Path(env_path)
        return path if path.is_absolute() else BASE_DIR / path
    return DEFAULT_SQLITE_PATH


def get_conn(db_path: str | Path | None = None) -> Any:
    """Abre una conexión a SQLite local o Turso según las variables de entorno.

    Si `db_path` se especifica explícitamente (por ejemplo en pruebas), siempre usa SQLite
    local sobre esa ruta.
    """
    turso_url = None if db_path is not None else os.getenv("TURSO_DATABASE_URL")
    if turso_url:
        import libsql  # Importación perezosa para no requerir libsql en desarrollo local

        auth_token = os.getenv("TURSO_AUTH_TOKEN")
        use_replica = os.getenv("TURSO_USE_REPLICA", "0") == "1"
        if use_replica:
            replica_path = str(_resolve_sqlite_path("local_replica.db"))
            conn = libsql.connect(
                replica_path,
                sync_url=turso_url,
                auth_token=auth_token,
            )
            conn.sync()
            return conn
        return libsql.connect(database=turso_url, auth_token=auth_token)

    sqlite_path = _resolve_sqlite_path(db_path)
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(sqlite_path))
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def connection_scope(db_path: str | Path | None = None) -> Iterator[Any]:
    """Context manager que abre, confirma/revierte y cierra la conexión."""
    conn = get_conn(db_path=db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _rows_to_dicts(cursor: Any, rows: Sequence[Sequence[Any]]) -> list[dict[str, Any]]:
    if not rows or not cursor.description:
        return []
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in rows]


def query_all(
    sql: str,
    params: Sequence[Any] = (),
    *,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Ejecuta una consulta SELECT y devuelve una lista de diccionarios."""
    with connection_scope(db_path=db_path) as conn:
        cur = conn.cursor()
        cur.execute(sql, tuple(params))
        rows = cur.fetchall()
        return _rows_to_dicts(cur, rows)


def query_one(
    sql: str,
    params: Sequence[Any] = (),
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Ejecuta una consulta SELECT y devuelve un diccionario o None."""
    with connection_scope(db_path=db_path) as conn:
        cur = conn.cursor()
        cur.execute(sql, tuple(params))
        row = cur.fetchone()
        if row is None or not cur.description:
            return None
        columns = [col[0] for col in cur.description]
        return dict(zip(columns, row))


def execute(
    sql: str,
    params: Sequence[Any] = (),
    *,
    db_path: str | Path | None = None,
) -> int:
    """Ejecuta INSERT/UPDATE/DELETE y devuelve `lastrowid` (o 0 si no aplica)."""
    with connection_scope(db_path=db_path) as conn:
        cur = conn.cursor()
        cur.execute(sql, tuple(params))
        return int(cur.lastrowid or 0)


def execute_schema(sql_text: str, *, db_path: str | Path | None = None) -> None:
    """Ejecuta sentencias DDL una por una (compatible con sqlite3 y libsql remoto)."""
    statements = [stmt.strip() for stmt in sql_text.split(";") if stmt.strip()]
    with connection_scope(db_path=db_path) as conn:
        cur = conn.cursor()
        for statement in statements:
            cur.execute(statement)


def backend_info() -> dict[str, str]:
    """Devuelve información del motor configurado sin exponer credenciales."""
    url = os.getenv("TURSO_DATABASE_URL")
    if url:
        return {"motor": "turso", "modo": "replica" if os.getenv("TURSO_USE_REPLICA") == "1" else "remoto"}
    return {"motor": "sqlite", "ruta": str(_resolve_sqlite_path())}
