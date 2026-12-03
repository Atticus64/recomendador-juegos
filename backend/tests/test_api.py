"""Pruebas de la API JSON (/api)."""

from __future__ import annotations

from flask.testing import FlaskClient

APP_IDS_RPG = [292030, 1245620, 1086940, 730, 1240440]


def _crear_usuario(client: FlaskClient, generos: list[str] | None = None) -> dict:
    respuesta = client.post(
        "/api/usuarios",
        json={
            "nombre": "Profesor Evaluador",
            "generos_favoritos": generos or ["RPG", "Aventura"],
        },
    )
    assert respuesta.status_code == 201, respuesta.get_json()
    return respuesta.get_json()


def _ids_por_app_id(client: FlaskClient) -> dict[int, int]:
    juegos = client.get("/api/juegos").get_json()["juegos"]
    return {juego["app_id"]: juego["id"] for juego in juegos}


def _calificar(client: FlaskClient, usuario_id: int, juego_id: int, nota: float) -> dict:
    respuesta = client.post(
        "/api/interacciones",
        json={
            "usuario_id": usuario_id,
            "juego_id": juego_id,
            "tipo": "calificar",
            "calificacion": nota,
        },
    )
    assert respuesta.status_code == 200, respuesta.get_json()
    return respuesta.get_json()


def test_salud_indica_motor_sqlite(client: FlaskClient) -> None:
    datos = client.get("/api/salud").get_json()
    assert datos["estado"] == "ok"
    assert datos["backend"]["motor"] == "sqlite"


def test_generos_del_catalogo(client: FlaskClient) -> None:
    datos = client.get("/api/generos").get_json()
    assert len(datos["generos"]) == 10
    assert "RPG" in datos["generos"]


def test_catalogo_y_filtros(client: FlaskClient) -> None:
    todos = client.get("/api/juegos").get_json()
    assert todos["total"] == 55

    terror = client.get("/api/juegos?genero=Terror").get_json()
    assert terror["total"] > 0
    assert all("Terror" in juego["generos"] for juego in terror["juegos"])

    busqueda = client.get("/api/juegos?q=witcher").get_json()
    assert any("Witcher" in juego["titulo"] for juego in busqueda["juegos"])

    sin_resultados = client.get("/api/juegos?genero=Inexistente").get_json()
    assert sin_resultados["total"] == 0


def test_detalle_juego_y_404(client: FlaskClient) -> None:
    juego = client.get("/api/juegos").get_json()["juegos"][0]
    detalle = client.get(f"/api/juegos/{juego['id']}")
    assert detalle.status_code == 200
    assert detalle.get_json()["titulo"] == juego["titulo"]

    inexistente = client.get("/api/juegos/99999")
    assert inexistente.status_code == 404
    assert "error" in inexistente.get_json()


def test_listado_de_usuarios(client: FlaskClient) -> None:
    todos = client.get("/api/usuarios").get_json()["usuarios"]
    assert len(todos) == 10

    simulados = client.get("/api/usuarios?es_simulado=1").get_json()["usuarios"]
    assert all(usuario["es_simulado"] for usuario in simulados)

    reales = client.get("/api/usuarios?es_simulado=0").get_json()["usuarios"]
    assert reales == []


def test_registro_validaciones(client: FlaskClient) -> None:
    sin_nombre = client.post(
        "/api/usuarios", json={"nombre": "  ", "generos_favoritos": ["RPG"]}
    )
    assert sin_nombre.status_code == 400

    sin_generos = client.post(
        "/api/usuarios", json={"nombre": "Ana", "generos_favoritos": []}
    )
    assert sin_generos.status_code == 400

    cuerpo_invalido = client.post("/api/usuarios", json=["RPG"])
    assert cuerpo_invalido.status_code == 400


def test_prioridad_de_interacciones(client: FlaskClient) -> None:
    usuario = _crear_usuario(client)
    juego_id = _ids_por_app_id(client)[292030]

    ver = client.post(
        "/api/interacciones",
        json={"usuario_id": usuario["id"], "juego_id": juego_id, "tipo": "ver"},
    ).get_json()
    assert ver["actualizado"] is True
    assert ver["calificacion"] == 3.0

    favorito = client.post(
        "/api/interacciones",
        json={"usuario_id": usuario["id"], "juego_id": juego_id, "tipo": "favorito"},
    ).get_json()
    assert favorito["actualizado"] is True
    assert favorito["calificacion"] == 4.0

    explicita = _calificar(client, usuario["id"], juego_id, 2.0)
    assert explicita["actualizado"] is True
    assert explicita["calificacion"] == 2.0

    comprar = client.post(
        "/api/interacciones",
        json={"usuario_id": usuario["id"], "juego_id": juego_id, "tipo": "comprar"},
    ).get_json()
    assert comprar["actualizado"] is False
    assert comprar["calificacion"] == 2.0
    assert comprar["tipo_interaccion"] == "calificar"


def test_validaciones_de_interaccion(client: FlaskClient) -> None:
    usuario = _crear_usuario(client)
    juego_id = _ids_por_app_id(client)[292030]

    tipo_invalido = client.post(
        "/api/interacciones",
        json={"usuario_id": usuario["id"], "juego_id": juego_id, "tipo": "jugar"},
    )
    assert tipo_invalido.status_code == 400

    fuera_de_rango = client.post(
        "/api/interacciones",
        json={
            "usuario_id": usuario["id"],
            "juego_id": juego_id,
            "tipo": "calificar",
            "calificacion": 9.0,
        },
    )
    assert fuera_de_rango.status_code == 400

    usuario_inexistente = client.post(
        "/api/interacciones",
        json={"usuario_id": 999, "juego_id": juego_id, "tipo": "ver"},
    )
    assert usuario_inexistente.status_code == 404


def test_flujo_completo_de_recomendaciones(client: FlaskClient) -> None:
    usuario = _crear_usuario(client)
    catalogo = _ids_por_app_id(client)

    inicial = client.get(
        f"/api/usuarios/{usuario['id']}/recomendaciones?limite=8"
    ).get_json()
    assert inicial["modo"] == "arranque_en_frio"
    assert len(inicial["recomendaciones"]) == 8
    assert inicial["total_interacciones"] == 0

    for app_id, nota in zip(APP_IDS_RPG, [5.0, 5.0, 5.0, 1.5, 1.0], strict=True):
        _calificar(client, usuario["id"], catalogo[app_id], nota)

    recomendaciones = client.get(
        f"/api/usuarios/{usuario['id']}/recomendaciones?limite=10"
    ).get_json()
    assert recomendaciones["modo"] in {"coseno_ajustado", "hibrido"}
    assert recomendaciones["vecinos_positivos"] > 0
    ya_calificados = {catalogo[app_id] for app_id in APP_IDS_RPG}
    assert ya_calificados.isdisjoint({j["id"] for j in recomendaciones["recomendaciones"]})

    explicacion = client.get(f"/api/usuarios/{usuario['id']}/explicacion").get_json()
    assert len(explicacion["calificaciones_usuario"]) == 5
    assert len(explicacion["similitudes"]) == 10
    assert explicacion["similitudes"][0]["nombre"] == "Carlos (Fanático RPG)"
    assert explicacion["similitudes"][0]["similitud"] > 0.7
    assert explicacion["resumen"]["total_interacciones"] == 5

    perfil = client.get(f"/api/usuarios/{usuario['id']}").get_json()
    assert perfil["nombre"] == "Profesor Evaluador"


def test_calificaciones_bajas_generan_opuestos_que_no_se_usan(client: FlaskClient) -> None:
    """Dar 1★ a juegos que todos valoran alto produce opuestos, pero el método solo usa afines."""
    usuario = _crear_usuario(client, generos=["RPG"])
    catalogo = _ids_por_app_id(client)

    # Estos cinco juegos no tienen ninguna calificación baja entre los simulados.
    for app_id in (292030, 1245620, 1091500, 1174180, 489830):
        _calificar(client, usuario["id"], catalogo[app_id], 1.0)

    recs = client.get(
        f"/api/usuarios/{usuario['id']}/recomendaciones?limite=5"
    ).get_json()
    # El método usuario-usuario solo afines sigue generando recomendaciones colaborativas.
    assert recs["modo"] == "coseno_ajustado"
    # Hades (RPG, muy valorado) se parece a lo que calificó con 1★: no debe recomendarse.
    assert catalogo[1145360] not in {j["id"] for j in recs["recomendaciones"]}
    # Los opuestos se detectan y se informan, pero no se usan como vecinos.
    assert recs["vecinos_negativos"] > 0
    assert recs["vecinos_usados"] == recs["vecinos_positivos"]
    assert all("contraste con" not in j["motivo"] for j in recs["recomendaciones"])

    explicacion = client.get(f"/api/usuarios/{usuario['id']}/explicacion").get_json()
    resumen = explicacion["resumen"]
    assert resumen["vecinos_negativos"] > 0
    assert resumen["vecinos_con_evidencia"] > 0
    assert resumen["metodo"] == "usuario-usuario (coseno ajustado, solo afines)"
    # La tabla marca qué vecinos se usaron: ningún negativo debe estar marcado.
    usados = [s for s in explicacion["similitudes"] if s["usado_en_prediccion"]]
    assert usados
    assert all(s["similitud_ponderada"] > 0 for s in usados)


def test_limite_y_recursos_inexistentes(client: FlaskClient) -> None:
    usuario = _crear_usuario(client)

    assert (
        client.get(f"/api/usuarios/{usuario['id']}/recomendaciones?limite=0").status_code
        == 400
    )
    assert (
        client.get(f"/api/usuarios/{usuario['id']}/recomendaciones?limite=999").status_code
        == 400
    )
    assert client.get("/api/usuarios/999").status_code == 404
    assert client.get("/api/usuarios/999/explicacion").status_code == 404
    assert client.get("/api/ruta-inexistente").status_code == 404
