"""Pruebas unitarias para los datos semilla, db.py y el motor recomendador.py."""

from __future__ import annotations

import math
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from db import query_all, query_one  # noqa: E402
import recomendador  # noqa: E402
from seed import run_seed  # noqa: E402


class TestSimilitudCosenoAjustado(unittest.TestCase):
    def test_calculo_manual_exacto(self) -> None:
        # Item 1: media 3.0 -> u=+2.0, v=+1.0
        # Item 2: media 3.0 -> u=-1.0, v=-2.0
        # Num = 2*1 + (-1)*(-2) = 4.0
        # Norma u = sqrt(4 + 1) = sqrt(5), Norma v = sqrt(1 + 4) = sqrt(5)
        # Sim = 4 / 5 = 0.8
        res = recomendador.similitud_coseno_ajustado_pares(
            ratings_u={1: 5.0, 2: 2.0, 3: 4.0},
            ratings_v={1: 4.0, 2: 1.0, 4: 5.0},
            promedios_items={1: 3.0, 2: 3.0, 3: 4.0, 4: 4.0},
        )
        self.assertEqual(res["juegos_en_comun"], 2)
        self.assertAlmostEqual(res["numerador"], 4.0, places=6)
        self.assertAlmostEqual(res["norma_u"], math.sqrt(5.0), places=6)
        self.assertAlmostEqual(res["norma_v"], math.sqrt(5.0), places=6)
        self.assertAlmostEqual(res["similitud"], 0.8, places=6)
        self.assertAlmostEqual(res["porcentaje"], 80.0, places=2)

    def test_similitud_opuesta_negativa(self) -> None:
        res = recomendador.similitud_coseno_ajustado_pares(
            ratings_u={1: 5.0, 2: 1.0},
            ratings_v={1: 1.0, 2: 5.0},
            promedios_items={1: 3.0, 2: 3.0},
        )
        self.assertAlmostEqual(res["similitud"], -1.0, places=6)
        self.assertAlmostEqual(res["porcentaje"], -100.0, places=2)

    def test_sin_items_en_comun_retorna_cero(self) -> None:
        res = recomendador.similitud_coseno_ajustado_pares(
            ratings_u={1: 5.0},
            ratings_v={2: 5.0},
            promedios_items={1: 4.0, 2: 4.0},
        )
        self.assertEqual(res["juegos_en_comun"], 0)
        self.assertEqual(res["similitud"], 0.0)
        self.assertEqual(res["porcentaje"], 0.0)

    def test_denominador_cero_no_genera_nan(self) -> None:
        # Todas las desviaciones de u son 0.0 porque su calificación coincide con la media
        res = recomendador.similitud_coseno_ajustado_pares(
            ratings_u={1: 3.5, 2: 4.0},
            ratings_v={1: 5.0, 2: 2.0},
            promedios_items={1: 3.5, 2: 4.0},
        )
        self.assertFalse(math.isnan(res["similitud"]))
        self.assertEqual(res["similitud"], 0.0)


class TestSeedYMotorRecomendacion(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_steam.db"
        self.resumen_seed = run_seed(db_path=self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_seed_idempotente_y_conteos(self) -> None:
        self.assertEqual(self.resumen_seed["juegos"], 55)
        self.assertEqual(self.resumen_seed["usuarios_simulados"], 10)
        self.assertGreaterEqual(self.resumen_seed["interacciones"], 120)

        # Ejecutar una segunda vez no duplica filas
        run_seed(db_path=self.db_path)
        total_juegos = query_one("SELECT COUNT(*) AS n FROM juegos", db_path=self.db_path)
        total_usuarios = query_one("SELECT COUNT(*) AS n FROM usuarios", db_path=self.db_path)
        self.assertEqual(total_juegos["n"], 55)
        self.assertEqual(total_usuarios["n"], 10)

        generos = recomendador.listar_generos(db_path=self.db_path)
        self.assertEqual(len(generos), 10)

    def test_arranque_en_frio_por_generos_favoritos(self) -> None:
        usuario = recomendador.crear_usuario(
            "Prof. Evaluador",
            ["Terror", "Aventura"],
            db_path=self.db_path,
        )
        recs = recomendador.obtener_recomendaciones(
            usuario["id"],
            limite=8,
            db_path=self.db_path,
        )
        self.assertEqual(recs["modo"], "arranque_en_frio")
        self.assertEqual(len(recs["recomendaciones"]), 8)
        # Los primeros recomendados deben incluir Terror o Aventura
        primeros_generos = set(recs["recomendaciones"][0]["generos"])
        self.assertTrue(bool(primeros_generos & {"Terror", "Aventura"}))

    def test_prioridad_interacciones_explicita_sobre_implicita(self) -> None:
        usuario = recomendador.crear_usuario("Ana", ["RPG"], db_path=self.db_path)
        juego = recomendador.listar_juegos(db_path=self.db_path)[0]
        uid, jid = usuario["id"], juego["id"]

        # ver -> 3.0
        r1 = recomendador.registrar_interaccion(uid, jid, "ver", db_path=self.db_path)
        self.assertTrue(r1["actualizado"])
        self.assertEqual(r1["calificacion"], 3.0)

        # favorito -> sube a 4.0
        r2 = recomendador.registrar_interaccion(uid, jid, "favorito", db_path=self.db_path)
        self.assertTrue(r2["actualizado"])
        self.assertEqual(r2["calificacion"], 4.0)

        # ver después de favorito -> no baja
        r3 = recomendador.registrar_interaccion(uid, jid, "ver", db_path=self.db_path)
        self.assertFalse(r3["actualizado"])
        self.assertEqual(r3["calificacion"], 4.0)

        # calificar 2.0 -> sobrescribe implícitas
        r4 = recomendador.registrar_interaccion(uid, jid, "calificar", 2.0, db_path=self.db_path)
        self.assertTrue(r4["actualizado"])
        self.assertEqual(r4["calificacion"], 2.0)

        # comprar (5.0) después de calificar (2.0) -> NO sobrescribe calificación explícita
        r5 = recomendador.registrar_interaccion(uid, jid, "comprar", db_path=self.db_path)
        self.assertFalse(r5["actualizado"])
        self.assertEqual(r5["calificacion"], 2.0)
        self.assertEqual(r5["tipo_interaccion"], "calificar")

    def test_coseno_ajustado_detecta_arquetipo_afin(self) -> None:
        usuario = recomendador.crear_usuario(
            "Jugador RPG Prueba",
            ["RPG", "Aventura"],
            db_path=self.db_path,
        )
        # Buscar juegos que Carlos (Fanático RPG) calificó alto vs bajo
        juegos_por_appid = {
            j["app_id"]: j["id"] for j in recomendador.listar_juegos(db_path=self.db_path)
        }
        # Calificar exactamente en línea con el arquetipo RPG:
        # 292030 (Witcher 3)=5, 1245620 (Elden Ring)=5, 1086940 (BG3)=5, 730 (CS2)=1.5, 1240440 (FC24)=1.0
        for app_id, rating in [
            (292030, 5.0),
            (1245620, 5.0),
            (1086940, 5.0),
            (730, 1.5),
            (1240440, 1.0),
        ]:
            recomendador.registrar_interaccion(
                usuario["id"],
                juegos_por_appid[app_id],
                "calificar",
                rating,
                db_path=self.db_path,
            )

        explicacion = recomendador.obtener_explicacion(usuario["id"], db_path=self.db_path)
        self.assertEqual(len(explicacion["calificaciones_usuario"]), 5)
        self.assertEqual(len(explicacion["similitudes"]), 10)

        # El usuario simulado más parecido debería ser Carlos (Fanático RPG) con similitud positiva alta
        top_sim = explicacion["similitudes"][0]
        self.assertEqual(top_sim["nombre"], "Carlos (Fanático RPG)")
        self.assertGreater(top_sim["similitud"], 0.7)

        recs = recomendador.obtener_recomendaciones(
            usuario["id"],
            limite=10,
            db_path=self.db_path,
        )
        self.assertIn(recs["modo"], {"coseno_ajustado", "hibrido"})
        self.assertGreater(recs["vecinos_positivos"], 0)
        # Ningún juego ya calificado por el usuario debe reaparecer en las recomendaciones
        ids_vistos = {juegos_por_appid[a] for a in (292030, 1245620, 1086940, 730, 1240440)}
        ids_rec = {j["id"] for j in recs["recomendaciones"]}
        self.assertTrue(ids_vistos.isdisjoint(ids_rec))

        # Predicción usuario-usuario: lo primero es colaborativo y usa afines y opuestos.
        primero = recs["recomendaciones"][0]
        self.assertEqual(primero["fuente"], "coseno_ajustado")
        self.assertGreaterEqual(primero["puntuacion_predicha"], 4.5)
        # Se usan todos los vecinos con similitud distinta de cero.
        self.assertEqual(
            recs["vecinos_usados"],
            recs["vecinos_positivos"] + recs["vecinos_negativos"],
        )

    def test_usuario_sin_senal_compartida_cae_en_arranque_en_frio(self) -> None:
        # Calificar exactamente en la media de los simulados deja todas las desviaciones a 0:
        # no hay vecinos con evidencia, así que el motor debe usar arranque en frío.
        fila = query_one(
            """
            SELECT i.juego_id, AVG(i.calificacion) AS media
            FROM interacciones i JOIN usuarios u ON u.id = i.usuario_id
            WHERE u.es_simulado = 1
            GROUP BY i.juego_id HAVING COUNT(*) >= 2
            LIMIT 1
            """,
            db_path=self.db_path,
        )
        usuario = recomendador.crear_usuario("Sin señal", ["RPG"], db_path=self.db_path)
        recomendador.registrar_interaccion(
            usuario["id"], fila["juego_id"], "calificar", fila["media"], db_path=self.db_path
        )
        sims = recomendador.calcular_similitudes(usuario["id"], db_path=self.db_path)
        self.assertFalse([s for s in sims if abs(s["similitud_ponderada"]) > 1e-9])

        recs = recomendador.obtener_recomendaciones(
            usuario["id"], limite=5, db_path=self.db_path
        )
        self.assertEqual(recs["modo"], "arranque_en_frio")
        self.assertEqual(recs["vecinos_positivos"], 0)
        self.assertEqual(recs["vecinos_negativos"], 0)
        self.assertEqual(recs["vecinos_usados"], 0)

    def test_promedio_item_excluye_al_usuario_activo(self) -> None:
        # Juego votado por un solo simulado: coincidir con él no debe dar similitud -1
        fila = query_one(
            """
            SELECT i.juego_id, i.usuario_id, i.calificacion
            FROM interacciones i JOIN usuarios u ON u.id = i.usuario_id
            WHERE u.es_simulado = 1
            GROUP BY i.juego_id HAVING COUNT(*) = 1
            LIMIT 1
            """,
            db_path=self.db_path,
        )
        usuario = recomendador.crear_usuario("Coincide", ["RPG"], db_path=self.db_path)
        nota = 5.0 if fila["calificacion"] >= 3.0 else 1.0
        recomendador.registrar_interaccion(
            usuario["id"], fila["juego_id"], "calificar", nota, db_path=self.db_path
        )
        sims = {
            s["usuario_simulado_id"]: s
            for s in recomendador.calcular_similitudes(usuario["id"], db_path=self.db_path)
        }
        self.assertEqual(sims[fila["usuario_id"]]["juegos_en_comun"], 1)
        self.assertNotEqual(sims[fila["usuario_id"]]["similitud"], -1.0)


if __name__ == "__main__":
    unittest.main()
