"""Script idempotente para crear el esquema y cargar juegos y usuarios simulados."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from db import BASE_DIR, connection_scope, execute_schema

SCHEMA_PATH = BASE_DIR / "schema.sql"
JUEGOS_PATH = BASE_DIR / "data" / "juegos.json"
USUARIOS_PATH = BASE_DIR / "data" / "usuarios_simulados.json"


def _load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def run_seed(*, reset: bool = False, db_path: str | Path | None = None) -> dict[str, int]:
    """Ejecuta `schema.sql` y sincroniza catálogo, usuarios simulados y calificaciones.

    Es idempotente: puede ejecutarse múltiples veces sin duplicar juegos ni usuarios
    simulados. Con `reset=True`, limpia las tablas antes de poblar.
    """
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    execute_schema(schema_sql, db_path=db_path)

    juegos = _load_json(JUEGOS_PATH)
    usuarios = _load_json(USUARIOS_PATH)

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

    return {
        "juegos": len(juegos),
        "usuarios_simulados": len(usuarios),
        "interacciones": interacciones_cargadas,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Inicializa y puebla la base de datos Steam.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Vacía las tablas existentes antes de volver a cargar los datos semilla.",
    )
    args = parser.parse_args()
    resumen = run_seed(reset=args.reset)
    print(
        f"Seed completado: {resumen['juegos']} juegos, "
        f"{resumen['usuarios_simulados']} usuarios simulados, "
        f"{resumen['interacciones']} calificaciones."
    )


if __name__ == "__main__":
    main()
