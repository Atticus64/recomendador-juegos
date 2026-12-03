"""Endpoints JSON bajo /api, consumidos por el frontend JS."""

from __future__ import annotations

from typing import Any

from flask import Blueprint, jsonify, request

import recomendador
from db import backend_info

bp_api = Blueprint("api", __name__, url_prefix="/api")

MAX_LIMITE = 55


def _error(mensaje: str, status: int):
    return jsonify({"error": mensaje}), status


@bp_api.errorhandler(ValueError)
def _manejar_valor_invalido(error: ValueError):
    return _error(str(error), 400)


@bp_api.errorhandler(LookupError)
def _manejar_no_encontrado(error: LookupError):
    return _error(str(error), 404)


def _cuerpo_json() -> dict[str, Any]:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("El cuerpo de la petición debe ser un objeto JSON.")
    return data


def _usuario_id(valor: Any, *, obligatorio: bool = True) -> int | None:
    if valor is None or valor == "":
        if obligatorio:
            raise ValueError("Falta el parámetro 'usuario_id'.")
        return None
    try:
        return int(valor)
    except (TypeError, ValueError) as exc:
        raise ValueError("'usuario_id' debe ser un número entero.") from exc


def _limite(valor: Any) -> int:
    if valor is None or valor == "":
        return 12
    try:
        limite = int(valor)
    except (TypeError, ValueError) as exc:
        raise ValueError("'limite' debe ser un número entero.") from exc
    if limite < 1 or limite > MAX_LIMITE:
        raise ValueError(f"'limite' debe estar entre 1 y {MAX_LIMITE}.")
    return limite


@bp_api.get("/salud")
def salud():
    """Estado del servicio y motor de base de datos activo."""
    return jsonify({"estado": "ok", "backend": backend_info()})


@bp_api.get("/generos")
def generos():
    """Lista ordenada de géneros presentes en el catálogo."""
    return jsonify({"generos": recomendador.listar_generos()})


@bp_api.get("/juegos")
def juegos():
    """Catálogo completo con filtros opcionales por género, texto y usuario."""
    usuario_id = _usuario_id(request.args.get("usuario_id"), obligatorio=False)
    resultado = recomendador.listar_juegos(
        genero=request.args.get("genero") or None,
        q=request.args.get("q") or None,
        usuario_id=usuario_id,
    )
    return jsonify({"total": len(resultado), "juegos": resultado})


@bp_api.get("/juegos/<int:juego_id>")
def juego_detalle(juego_id: int):
    """Detalle enriquecido de un juego del catálogo."""
    usuario_id = _usuario_id(request.args.get("usuario_id"), obligatorio=False)
    juego = recomendador.obtener_juego(juego_id, usuario_id=usuario_id)
    if juego is None:
        raise LookupError(f"No existe el juego con id={juego_id}.")
    return jsonify(juego)


@bp_api.get("/usuarios")
def usuarios():
    """Lista de usuarios. Admite `?es_simulado=0|1` para filtrar."""
    filtro_raw = (request.args.get("es_simulado") or "").strip().lower()
    filtro: bool | None = None
    if filtro_raw in {"1", "true", "si", "sí"}:
        filtro = True
    elif filtro_raw in {"0", "false", "no"}:
        filtro = False
    return jsonify({"usuarios": recomendador.listar_usuarios(es_simulado=filtro)})


@bp_api.post("/usuarios")
def crear_usuario():
    """Registra un usuario nuevo con sus géneros favoritos."""
    data = _cuerpo_json()
    generos_favoritos = data.get("generos_favoritos", [])
    if isinstance(generos_favoritos, str):
        generos_favoritos = [g for g in generos_favoritos.split(",")]
    if not isinstance(generos_favoritos, list):
        raise ValueError("'generos_favoritos' debe ser una lista de géneros.")

    usuario = recomendador.crear_usuario(str(data.get("nombre", "")), generos_favoritos)
    return jsonify(usuario), 201


@bp_api.get("/usuarios/<int:usuario_id>")
def usuario_detalle(usuario_id: int):
    """Perfil de un usuario por su ID."""
    usuario = recomendador.obtener_usuario(usuario_id)
    if usuario is None:
        raise LookupError(f"No existe el usuario con id={usuario_id}.")
    return jsonify(usuario)


@bp_api.get("/usuarios/<int:usuario_id>/recomendaciones")
def recomendaciones(usuario_id: int):
    """Carrusel 'Para ti': arranque en frío o coseno ajustado según el historial."""
    limite = _limite(request.args.get("limite"))
    return jsonify(recomendador.obtener_recomendaciones(usuario_id, limite=limite))


@bp_api.post("/interacciones")
def registrar_interaccion():
    """Registra ver/favorito/comprar/calificar respetando la prioridad del motor."""
    data = _cuerpo_json()
    usuario_id = _usuario_id(data.get("usuario_id"))

    juego_id_raw = data.get("juego_id")
    if juego_id_raw is None:
        raise ValueError("Falta el campo 'juego_id'.")
    try:
        juego_id = int(juego_id_raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("'juego_id' debe ser un número entero.") from exc

    calificacion = data.get("calificacion")
    if calificacion is not None and not isinstance(calificacion, (int, float)):
        raise ValueError("'calificacion' debe ser numérica.")

    resultado = recomendador.registrar_interaccion(
        usuario_id,
        juego_id,
        str(data.get("tipo", "")),
        calificacion,
    )
    return jsonify(resultado)


@bp_api.get("/usuarios/<int:usuario_id>/explicacion")
def explicacion(usuario_id: int):
    """Datos de explicabilidad: calificaciones, promedios y similitudes."""
    return jsonify(recomendador.obtener_explicacion(usuario_id))
