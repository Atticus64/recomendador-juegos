"""Capa única de acceso a datos portable entre SQLite local y Turso (libSQL)."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SQLITE_PATH = BASE_DIR / "steam_rec.db"
MIGRATIONS_DIR = BASE_DIR / "migrations"
SCHEMA_MIGRATIONS_TABLE = "schema_migrations"


def _resolve_sqlite_path(db_path: str | Path | None = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    env_path = os.getenv("SQLITE_DB_PATH")
    if env_path:
        path = Path(env_path)
        return path if path.is_absolute() else BASE_DIR / path
    return DEFAULT_SQLITE_PATH


# Réplica embebida: una conexión por proceso, compartida entre threads y protegida por lock.
_replica_conn: Any = None
_replica_lock = threading.RLock()


def _usa_replica(db_path: str | Path | None) -> bool:
    return (
        db_path is None
        and bool(os.getenv("TURSO_DATABASE_URL"))
        and os.getenv("TURSO_USE_REPLICA", "0") == "1"
    )


def _get_replica_conn() -> Any:
    """Abre (una sola vez por proceso) la réplica local y la sincroniza al arrancar."""
    global _replica_conn
    if _replica_conn is None:
        import libsql

        # Un archivo por proceso: dos workers de gunicorn no deben compartir la réplica.
        replica_path = BASE_DIR / f"local_replica_{os.getpid()}.db"
        conn = libsql.connect(
            str(replica_path),
            sync_url=os.getenv("TURSO_DATABASE_URL"),
            auth_token=os.getenv("TURSO_AUTH_TOKEN") or "",
            _check_same_thread=False,
        )
        conn.sync()
        _replica_conn = conn
    return _replica_conn


def get_conn(db_path: str | Path | None = None) -> Any:
    """Abre una conexión a SQLite local o Turso remoto según las variables de entorno.

    Si `db_path` se especifica explícitamente (por ejemplo en pruebas), siempre usa SQLite
    local sobre esa ruta. El modo réplica (`TURSO_USE_REPLICA=1`) lo gestiona
    `connection_scope` con una conexión compartida.
    """
    turso_url = None if db_path is not None else os.getenv("TURSO_DATABASE_URL")
    if turso_url:
        import libsql  # Importación perezosa para no requerir libsql en desarrollo local

        return libsql.connect(database=turso_url, auth_token=os.getenv("TURSO_AUTH_TOKEN"))

    sqlite_path = _resolve_sqlite_path(db_path)
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(sqlite_path))
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def connection_scope(
    db_path: str | Path | None = None,
    *,
    sync: bool = True,
) -> Iterator[Any]:
    """Context manager que abre, confirma/revierte y cierra la conexión.

    En modo réplica reutiliza la conexión del proceso: las lecturas son locales y, tras
    confirmar, `sync=True` trae a la réplica lo escrito en el primario. Las lecturas puras
    (`query_all`, `query_one`) pasan `sync=False` y no tocan la red.
    """
    if _usa_replica(db_path):
        with _replica_lock:
            conn = _get_replica_conn()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            if sync:
                conn.sync()
        return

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
    with connection_scope(db_path=db_path, sync=False) as conn:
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
    with connection_scope(db_path=db_path, sync=False) as conn:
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


def split_sql_statements(sql_text: str) -> list[str]:
    """Divide un script SQL en sentencias, respetando cadenas y comentarios.

    `execute_schema` y el runner de migraciones lo usan para no partir por un
    `;` que esté dentro de un literal o de un comentario.
    """
    statements: list[str] = []
    current: list[str] = []
    in_single = False
    in_double = False
    in_line_comment = False
    in_block_comment = False
    i = 0
    length = len(sql_text)

    while i < length:
        ch = sql_text[i]
        nxt = sql_text[i + 1] if i + 1 < length else ""

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                current.append("\n")
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue

        if in_single:
            current.append(ch)
            if ch == "'":
                if nxt == "'":
                    current.append(nxt)
                    i += 2
                    continue
                in_single = False
            i += 1
            continue

        if in_double:
            current.append(ch)
            if ch == '"':
                if nxt == '"':
                    current.append(nxt)
                    i += 2
                    continue
                in_double = False
            i += 1
            continue

        if ch == "-" and nxt == "-":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch == "'":
            in_single = True
            current.append(ch)
            i += 1
            continue
        if ch == '"':
            in_double = True
            current.append(ch)
            i += 1
            continue
        if ch == ";":
            statement = "".join(current).strip()
            if statement:
                statements.append(statement)
            current = []
            i += 1
            continue

        current.append(ch)
        i += 1

    statement = "".join(current).strip()
    if statement:
        statements.append(statement)
    return statements


def execute_schema(sql_text: str, *, db_path: str | Path | None = None) -> None:
    """Ejecuta sentencias DDL una por una (compatible con sqlite3 y libsql remoto)."""
    statements = split_sql_statements(sql_text)
    with connection_scope(db_path=db_path) as conn:
        cur = conn.cursor()
        for statement in statements:
            cur.execute(statement)


def _table_exists(conn: Any, table_name: str) -> bool:
    cur = conn.cursor()
    cur.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    )
    return cur.fetchone() is not None


def _migration_files(migrations_dir: str | Path | None = None) -> list[Path]:
    directory = Path(migrations_dir) if migrations_dir is not None else MIGRATIONS_DIR
    return sorted(directory.glob("*.sql"))


def run_migrations(
    *,
    db_path: str | Path | None = None,
    migrations_dir: str | Path | None = None,
) -> list[str]:
    """Aplica las migraciones pendientes y devuelve sus versiones.

    Cada archivo `migrations/NNNN_descripcion.sql` se aplica una sola vez. Se
    guarda un checksum para detectar cambios posteriores en migraciones ya
    aplicadas. Funciona igual contra SQLite local y Turso remoto.
    """
    files = _migration_files(migrations_dir)
    if not files:
        return []

    applied: list[str] = []
    with connection_scope(db_path=db_path) as conn:
        cur = conn.cursor()
        if not _table_exists(conn, SCHEMA_MIGRATIONS_TABLE):
            cur.execute(
                f"""
                CREATE TABLE {SCHEMA_MIGRATIONS_TABLE} (
                    version TEXT PRIMARY KEY,
                    checksum TEXT NOT NULL,
                    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

        cur.execute(f"SELECT version, checksum FROM {SCHEMA_MIGRATIONS_TABLE}")
        registradas = {row[0]: row[1] for row in cur.fetchall()}

        for path in files:
            version = path.stem
            checksum = hashlib.sha256(path.read_bytes()).hexdigest()
            if version in registradas:
                if registradas[version] != checksum:
                    raise RuntimeError(
                        f"La migración '{version}' ya se aplicó y su contenido cambió. "
                        "Crea una migración nueva en lugar de editar una existente."
                    )
                continue

            statements = split_sql_statements(path.read_text(encoding="utf-8"))
            for statement in statements:
                cur.execute(statement)
            cur.execute(
                f"INSERT INTO {SCHEMA_MIGRATIONS_TABLE} (version, checksum) VALUES (?, ?)",
                (version, checksum),
            )
            applied.append(version)

    return applied


def migration_status(
    *,
    db_path: str | Path | None = None,
    migrations_dir: str | Path | None = None,
) -> dict[str, list[str]]:
    """Devuelve migraciones aplicadas, pendientes y modificadas."""
    files = _migration_files(migrations_dir)
    applied: list[str] = []
    pending: list[str] = []
    modified: list[str] = []

    with connection_scope(db_path=db_path) as conn:
        registradas: dict[str, str] = {}
        if _table_exists(conn, SCHEMA_MIGRATIONS_TABLE):
            cur = conn.cursor()
            cur.execute(f"SELECT version, checksum FROM {SCHEMA_MIGRATIONS_TABLE}")
            registradas = {row[0]: row[1] for row in cur.fetchall()}

    for path in files:
        version = path.stem
        checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        if version not in registradas:
            pending.append(version)
            continue
        applied.append(version)
        if registradas[version] != checksum:
            modified.append(version)

    return {"aplicadas": applied, "pendientes": pending, "modificadas": modified}


def backend_info() -> dict[str, str]:
    """Devuelve información del motor configurado sin exponer credenciales."""
    url = os.getenv("TURSO_DATABASE_URL")
    if url:
        return {"motor": "turso", "modo": "replica" if os.getenv("TURSO_USE_REPLICA") == "1" else "remoto"}
    return {"motor": "sqlite", "ruta": str(_resolve_sqlite_path())}
