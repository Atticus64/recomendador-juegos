"""CLI de migraciones y seed para SQLite local y Turso.

Uso:
    python migrate.py              # aplica migraciones pendientes
    python migrate.py --status     # muestra el estado de las migraciones
    python migrate.py --seed       # migra y siembra solo si hace falta
    python migrate.py --reset      # migra, vacía y resiembra (solo desarrollo)

Carga `backend/.env`, así que respeta TURSO_DATABASE_URL y TURSO_AUTH_TOKEN.
"""

from __future__ import annotations

import argparse

from dotenv import load_dotenv

from db import BASE_DIR, backend_info, migration_status, run_migrations
from seed import run_seed, run_seed_if_needed

load_dotenv(BASE_DIR / ".env")


def _imprimir_estado() -> None:
    info = backend_info()
    if info["motor"] == "turso":
        print(f"Motor: Turso ({info['modo']})")
    else:
        print(f"Motor: SQLite ({info['ruta']})")

    estado = migration_status()
    if estado["aplicadas"]:
        print("Aplicadas:")
        for version in estado["aplicadas"]:
            print(f"  - {version}")
    if estado["pendientes"]:
        print("Pendientes:")
        for version in estado["pendientes"]:
            print(f"  - {version}")
    if estado["modificadas"]:
        print("Modificadas (checksum distinto):")
        for version in estado["modificadas"]:
            print(f"  - {version}")
    if not estado["aplicadas"] and not estado["pendientes"]:
        print("No hay archivos de migración.")


def _imprimir_resumen(resumen: dict) -> None:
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


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Aplica migraciones y, opcionalmente, carga los datos semilla."
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Muestra migraciones aplicadas, pendientes y modificadas.",
    )
    parser.add_argument(
        "--seed",
        action="store_true",
        help="Siembra el catálogo y los usuarios simulados si hace falta.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Vacía y resiembra la base (solo desarrollo).",
    )
    args = parser.parse_args()

    if args.status:
        _imprimir_estado()
        return

    if args.reset:
        resumen = run_seed(reset=True)
        _imprimir_resumen(resumen)
        return

    if args.seed:
        resumen = run_seed_if_needed()
        _imprimir_resumen(resumen)
        return

    aplicadas = run_migrations()
    if aplicadas:
        print("Migraciones aplicadas:")
        for version in aplicadas:
            print(f"  - {version}")
    else:
        print("Sin migraciones pendientes.")


if __name__ == "__main__":
    main()
