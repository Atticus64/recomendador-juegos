"""Pruebas del flujo de usuario a través de las vistas Jinja."""

from __future__ import annotations

from flask.testing import FlaskClient


def _registrarse(client: FlaskClient, nombre: str = "Ana", generos=None):
    if generos is None:
        generos = ["RPG", "Aventura"]
    return client.post(
        "/registro",
        data={
            "accion": "crear",
            "nombre": nombre,
            "generos": generos,
        },
    )


def _juego_id(client: FlaskClient, app_id: int = 292030) -> int:
    juegos = client.get("/api/juegos").get_json()["juegos"]
    return next(juego["id"] for juego in juegos if juego["app_id"] == app_id)


def test_index_sin_sesion_redirige_a_registro(client: FlaskClient) -> None:
    respuesta = client.get("/")
    assert respuesta.status_code == 302
    assert "/registro" in respuesta.headers["Location"]


def test_registro_muestra_formulario_y_perfiles(client: FlaskClient) -> None:
    respuesta = client.get("/registro")
    assert respuesta.status_code == 200
    html = respuesta.get_data(as_text=True)
    assert "Crear usuario" in html
    assert "Explorar perfiles simulados" in html
    assert "Carlos (Fanático RPG)" in html


def test_registro_crea_usuario_y_arranca_en_frio(client: FlaskClient) -> None:
    respuesta = _registrarse(client, "Profesor Demo", ["RPG", "Aventura"])
    assert respuesta.status_code == 302
    assert respuesta.headers["Location"] == "/"

    html = client.get("/").get_data(as_text=True)
    assert "Hola, Profesor Demo" in html
    assert "Arranque en frío" in html
    assert "afines usados" in html
    assert "opuestos (referencia)" not in html
    assert "Para ti" in html
    assert "Más recomendaciones para ti" in html
    assert "Ver catálogo general" in html

    catalogo = client.get("/?vista=catalogo").get_data(as_text=True)
    assert "Catálogo general" in catalogo
    assert "Volver a mis recomendaciones" in catalogo
    assert 'name="vista" value="catalogo"' in catalogo


def test_registro_sin_generos_devuelve_400(client: FlaskClient) -> None:
    respuesta = _registrarse(client, "Sin Géneros", [])
    assert respuesta.status_code == 400
    assert "al menos un género" in respuesta.get_data(as_text=True).lower()


def test_entrar_con_usuario_simulado_existente(client: FlaskClient) -> None:
    respuesta = client.post(
        "/registro",
        data={"accion": "entrar", "usuario_id": "1"},
    )
    assert respuesta.status_code == 302
    assert respuesta.headers["Location"] == "/"

    html = client.get("/").get_data(as_text=True)
    assert "Hola, Carlos (Fanático RPG)" in html
    # Carlos ya tiene historial: el carrusel debe ser colaborativo.
    assert "Arranque en frío" not in html
    assert "Coseno ajustado" in html or "Híbrido" in html


def test_interaccion_prioridad_y_explicacion(client: FlaskClient) -> None:
    _registrarse(client, "Evaluador Dos", ["RPG"])
    juego_id = _juego_id(client)

    # Ver detalle desde la tarjeta registra una vista implícita (3.0).
    vista = client.post(f"/interacciones/ver/{juego_id}")
    assert vista.status_code == 302

    detalle = client.get(f"/juego/{juego_id}").get_data(as_text=True)
    assert "Tu interacción" in detalle
    assert "3.0" in detalle

    # Favorito sube a 4.0.
    client.post(f"/interacciones/favorito/{juego_id}")
    detalle = client.get(f"/juego/{juego_id}").get_data(as_text=True)
    assert "4.0" in detalle

    # Calificación explícita de 2.0 y luego favorito: debe conservarse la explícita.
    client.post(f"/interacciones/calificar/{juego_id}", data={"calificacion": "2"})
    respuesta = client.post(f"/interacciones/favorito/{juego_id}", follow_redirects=True)
    html = respuesta.get_data(as_text=True)
    assert "Se conservó la calificación explícita previa" in html
    assert "2.0" in html

    explicacion = client.get("/explicacion").get_data(as_text=True)
    assert "Tus calificaciones frente al promedio" in explicacion
    assert "Similitud con los usuarios simulados" in explicacion
    assert "Carlos (Fanático RPG)" in explicacion


def test_explicacion_sin_interacciones(client: FlaskClient) -> None:
    _registrarse(client, "Novato", ["Indie"])
    html = client.get("/explicacion").get_data(as_text=True)
    assert "Todavía no hay calificaciones" in html


def test_filtro_de_catalogo_desde_la_vista(client: FlaskClient) -> None:
    _registrarse(client, "Filtros", ["Terror"])
    html = client.get("/?genero=Terror").get_data(as_text=True)
    assert 'value="Terror" selected' in html
    assert "juego(s) encontrados" in html


def test_salir_limpia_la_sesion(client: FlaskClient) -> None:
    _registrarse(client, "Temporal", ["RPG"])
    respuesta = client.post("/salir")
    assert respuesta.status_code == 302
    assert client.get("/").status_code == 302


def test_csrf_activo_rechaza_post_sin_token(app) -> None:
    app.config["CSRF_ENABLED"] = True
    cliente = app.test_client()
    respuesta = cliente.post("/registro", data={"accion": "crear", "nombre": "X"})
    assert respuesta.status_code == 400


def test_acerca_es_publica(client: FlaskClient) -> None:
    respuesta = client.get("/acerca")
    assert respuesta.status_code == 200
    html = respuesta.get_data(as_text=True)
    assert "Sistemas de Soporte para la Decisión" in html
    assert "Integrantes del equipo" in html
    for nombre in (
        "David Hiram Montes García",
        "Jonathan Elian Alcántar Cedano",
        "Julia Itzayana Puente Valenzuela",
    ):
        assert nombre in html
    for archivo in (
        "david-montes.jpeg",
        "jonathan-alcantar.jpeg",
        "julia-puente.jpeg",
    ):
        ruta = f"/static/integrantes/{archivo}"
        assert ruta in html
        assert client.get(ruta).status_code == 200


def test_404_de_vista(client: FlaskClient) -> None:
    _registrarse(client, "Perdido", ["RPG"])
    respuesta = client.get("/juego/99999")
    assert respuesta.status_code == 404
    assert "No encontramos esa página" in respuesta.get_data(as_text=True)
