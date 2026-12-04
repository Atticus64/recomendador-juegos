"""Script idempotente para cargar juegos, usuarios simulados y calificaciones."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from db import BASE_DIR, connection_scope, run_migrations

JUEGOS_PATH = BASE_DIR / "data" / "juegos.json"
USUARIOS_PATH = BASE_DIR / "data" / "usuarios_simulados.json"
SEED_CHECKSUM_KEY = "seed_checksum"


def _load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _seed_checksum() -> str:
    """Hash del catálogo y de los usuarios simulados para evitar seeds innecesarios."""
    digest = hashlib.sha256()
    for path in (JUEGOS_PATH, USUARIOS_PATH):
        digest.update(path.read_bytes())
    return digest.hexdigest()


def run_seed(
    *,
    reset: bool = False,
    db_path: str | Path | None = None,
    migrate: bool = True,
) -> dict[str, Any]:
    """Sincroniza catálogo, usuarios simulados y calificaciones.

    Es idempotente: puede ejecutarse múltiples veces sin duplicar juegos ni usuarios
    simulados. Con `reset=True`, limpia las tablas antes de poblar. Si `migrate`
    es True, aplica antes las migraciones pendientes.
    """
    if migrate:
        run_migrations(db_path=db_path)

    juegos = _load_json(JUEGOS_PATH)
    usuarios = _load_json(USUARIOS_PATH)
    checksum = _seed_checksum()

    with connection_scope(db_path=db_path) as conn:
        cur = conn.cursor()

        if reset:
            cur.execute("DELETE FROM interacciones")
            cur.execute("DELETE FROM usuarios")
            cur.execute("DELETE FROM juegos")

        for juego in juegos:
            generos_csv = ",".join(juego["generos"])
            cur.execute(
                """
                INSERT INTO juegos (app_id, titulo, descripcion, precio, generos)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(app_id) DO UPDATE SET
                    titulo = excluded.titulo,
                    descripcion = excluded.descripcion,
                    precio = excluded.precio,
                    generos = excluded.generos
                """,
                (
                    int(juego["app_id"]),
                    juego["titulo"],
                    juego["descripcion"],
                    float(juego["precio"]),
                    generos_csv,
                ),
            )

        cur.execute("SELECT id, app_id FROM juegos")
        app_id_to_juego_id = {int(row[1]): int(row[0]) for row in cur.fetchall()}

        interacciones_cargadas = 0
        for usuario in usuarios:
            nombre = usuario["nombre"]
            generos_fav = ",".join(usuario["generos_favoritos"])

            cur.execute(
                "SELECT id FROM usuarios WHERE nombre = ? AND es_simulado = 1",
                (nombre,),
            )
            existing = cur.fetchone()
            if existing:
                usuario_id = int(existing[0])
                cur.execute(
                    "UPDATE usuarios SET generos_favoritos = ? WHERE id = ?",
                    (generos_fav, usuario_id),
                )
            else:
                cur.execute(
                    "INSERT INTO usuarios (nombre, generos_favoritos, es_simulado) VALUES (?, ?, 1)",
                    (nombre, generos_fav),
                )
                usuario_id = int(cur.lastrowid)

            for cal in usuario["calificaciones"]:
                app_id = int(cal["app_id"])
                juego_id = app_id_to_juego_id.get(app_id)
                if juego_id is None:
                    raise ValueError(
                        f"El app_id {app_id} del usuario '{nombre}' no existe en juegos.json"
                    )

                cur.execute(
                    """
                    INSERT INTO interacciones (usuario_id, juego_id, calificacion, tipo_interaccion)
                    VALUES (?, ?, ?, 'calificar')
                    ON CONFLICT(usuario_id, juego_id) DO UPDATE SET
                        calificacion = excluded.calificacion,
                        tipo_interaccion = 'calificar'
                    """,
                    (usuario_id, juego_id, float(cal["calificacion"])),
                )
                interacciones_cargadas += 1

        cur.execute(
            """
            INSERT INTO app_meta (clave, valor) VALUES (?, ?)
            ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor
            """,
            (SEED_CHECKSUM_KEY, checksum),
        )

    return {
        "juegos": len(juegos),
        "usuarios_simulados": len(usuarios),
        "interacciones": interacciones_cargadas,
        "omitido": False,
    }


def run_seed_if_needed(
    *,
    reset: bool = False,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Ejecuta el seed solo si los JSON cambiaron o la base está vacía.

    Pensado para el arranque de Render: evita reescribir todo el catálogo en
    cada cold start o reinicio del servicio.
    """
    if reset:
        return run_seed(reset=True, db_path=db_path)

    run_migrations(db_path=db_path)
    checksum = _seed_checksum()

    with connection_scope(db_path=db_path) as conn:
        cur = conn.cursor()
        cur.execute("SELECT valor FROM app_meta WHERE clave = ?", (SEED_CHECKSUM_KEY,))
        fila = cur.fetchone()
        cur.execute("SELECT COUNT(*) FROM juegos")
        total_juegos = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM usuarios WHERE es_simulado = 1")
        total_usuarios = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM interacciones")
        total_interacciones = int(cur.fetchone()[0])

    if (
        fila is not None
        and fila[0] == checksum
        and total_juegos > 0
        and total_usuarios > 0
    ):
        return {
            "juegos": total_juegos,
            "usuarios_simulados": total_usuarios,
            "interacciones": total_interacciones,
            "omitido": True,
        }

    return run_seed(db_path=db_path, migrate=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Inicializa y puebla la base de datos Steam.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Vacía las tablas existentes antes de volver a cargar los datos semilla.",
    )
    parser.add_argument(
        "--if-needed",
        action="store_true",
        help="Solo siembra si los JSON cambiaron o la base está vacía.",
    )
    args = parser.parse_args()

    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")

    if args.if_needed and not args.reset:
        resumen = run_seed_if_needed()
    else:
        resumen = run_seed(reset=args.reset)

    if resumen.get("omitido"):
        print(
            f"Seed sin cambios: {resumen['juegos']} juegos, "
            f"{resumen['usuarios_simulados']} usuarios simulados, "
            f"{resumen['interacciones']} calificaciones."
        )
    else:
        print(
            f"Seed completado: {resumen['juegos']} juegos, "
            f"{resumen['usuarios_simulados']} usuarios simulados, "
            f"{resumen['interacciones']} calificaciones."
        )


if __name__ == "__main__":
    main()
