"""Vistas Jinja de prueba: recorren el flujo completo sin necesidad del frontend JS."""

from __future__ import annotations

import secrets
from urllib.parse import urlsplit

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

import recomendador

bp_vistas = Blueprint("vistas", __name__)

MODO_INFO: dict[str, tuple[str, str]] = {
    "arranque_en_frio": (
        "Arranque en frío",
        "Todavía no hay interacciones suficientes: mostramos los juegos mejor valorados "
        "de tus géneros favoritos.",
    ),
    "coseno_ajustado": (
        "Coseno ajustado (usuario–usuario)",
        "Juegos afines a lo que valoran usuarios parecidos a ti y alejados de los opuestos.",
    ),
    "hibrido": (
        "Híbrido",
        "Juegos recomendados por usuarios afines y opuestos, completados por arranque en frío.",
    ),
}

ETIQUETAS_ACCION = {
    "ver": "Vista registrada",
    "favorito": "Añadido a favoritos",
    "comprar": "Compra registrada",
    "calificar": "Calificación guardada",
}


def _csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@bp_vistas.app_template_global("csrf_token")
def csrf_token() -> str:
    return _csrf_token()


@bp_vistas.before_request
def _cargar_usuario() -> None:
    g.usuario = None
    usuario_id = session.get("usuario_id")
    if usuario_id is None:
        return
    try:
        usuario = recomendador.obtener_usuario(int(usuario_id))
    except (TypeError, ValueError):
        usuario = None
    if usuario is None:
        session.pop("usuario_id", None)
        return
    g.usuario = usuario


def _validar_csrf() -> None:
    if not current_app.config.get("CSRF_ENABLED", True):
        return
    esperado = session.get("_csrf_token", "")
    enviado = request.form.get("csrf_token", "")
    if not esperado or not secrets.compare_digest(esperado, enviado):
        abort(400, description="Token CSRF inválido o expirado. Recarga la página.")


def _requiere_usuario():
    if g.usuario is None:
        flash("Selecciona o crea un usuario para comenzar.", "info")
        return redirect(url_for("vistas.registro"))
    return None


def _destino_seguro(destino: str | None, por_defecto: str) -> str:
    if not destino:
        return por_defecto
    partes = urlsplit(destino)
    if partes.scheme or partes.netloc or not destino.startswith("/"):
        return por_defecto
    return destino


def _url_index(genero: str = "", q: str = "", vista: str = "") -> str:
    parametros = {}
    if vista:
        parametros["vista"] = vista
    if genero:
        parametros["genero"] = genero
    if q:
        parametros["q"] = q
    return url_for("vistas.index", **parametros)


def _contexto_registro(nombre_valor: str = "", generos_sel: list[str] | None = None) -> dict:
    usuarios = recomendador.listar_usuarios()
    return {
        "generos": recomendador.listar_generos(),
        "usuarios_reales": [u for u in usuarios if not u["es_simulado"]],
        "usuarios_simulados": [u for u in usuarios if u["es_simulado"]],
        "nombre_valor": nombre_valor,
        "generos_sel": generos_sel or [],
    }


@bp_vistas.get("/")
def index():
    redireccion = _requiere_usuario()
    if redireccion:
        return redireccion

    genero = (request.args.get("genero") or "").strip()
    q = (request.args.get("q") or "").strip()
    vista = "catalogo" if request.args.get("vista") == "catalogo" else ""
    usuario = g.usuario

    # Ranking global: todo el catálogo no calificado, ordenado por el motor.
    recomendaciones = recomendador.obtener_recomendaciones(
        usuario["id"], limite=len(recomendador.listar_juegos())
    )
    ranking = recomendaciones["recomendaciones"]
    carrusel = ranking[:8]
    modo = recomendaciones["modo"]
    if modo == "hibrido" and all(j["fuente"] == "coseno_ajustado" for j in carrusel):
        modo = "coseno_ajustado"  # el relleno solo aparece más abajo del carrusel
    etiqueta_modo, descripcion_modo = MODO_INFO.get(
        modo,
        ("Recomendaciones", "Resultados generados por el motor de recomendación."),
    )

    juegos = recomendador.listar_juegos(
        genero=genero or None,
        q=q or None,
        usuario_id=usuario["id"],
    )
    if vista:
        juegos.sort(key=lambda j: (-j["promedio_calificacion"], -j["total_votos"], j["titulo"]))
    else:
        # Orden del ranking; los calificados o descartados por el motor van al final.
        por_id = {j["id"]: j for j in ranking}
        posicion = {j["id"]: n for n, j in enumerate(ranking)}
        en_carrusel = set() if genero or q else {j["id"] for j in carrusel}
        juegos = sorted(
            (por_id.get(j["id"], j) for j in juegos if j["id"] not in en_carrusel),
            key=lambda j: posicion.get(j["id"], len(posicion)),
        )

    return render_template(
        "index.html",
        usuario=usuario,
        recomendaciones={**recomendaciones, "recomendaciones": carrusel},
        juegos=juegos,
        generos=recomendador.listar_generos(),
        genero_sel=genero,
        busqueda=q,
        vista=vista,
        volver=_url_index(genero, q, vista),
        etiqueta_modo=etiqueta_modo,
        descripcion_modo=descripcion_modo,
    )


@bp_vistas.route("/registro", methods=["GET", "POST"])
def registro():
    if request.method == "POST":
        _validar_csrf()
        accion = request.form.get("accion", "crear")

        if accion == "entrar":
            usuario_id = request.form.get("usuario_id", "")
            usuario = (
                recomendador.obtener_usuario(int(usuario_id))
                if usuario_id.isdigit()
                else None
            )
            if usuario is None:
                flash("El usuario seleccionado no existe.", "error")
            else:
                session["usuario_id"] = usuario["id"]
                flash(f"Sesión iniciada como {usuario['nombre']}.", "exito")
                return redirect(url_for("vistas.index"))
        else:
            nombre = request.form.get("nombre", "").strip()
            elegidos = request.form.getlist("generos")
            try:
                usuario = recomendador.crear_usuario(nombre, elegidos)
            except ValueError as exc:
                flash(str(exc), "error")
                return (
                    render_template(
                        "registro.html",
                        **_contexto_registro(nombre, elegidos),
                    ),
                    400,
                )
            session["usuario_id"] = usuario["id"]
            flash(
                f"¡Bienvenido, {usuario['nombre']}! Estas son tus primeras recomendaciones.",
                "exito",
            )
            return redirect(url_for("vistas.index"))

    return render_template("registro.html", **_contexto_registro())


@bp_vistas.post("/salir")
def salir():
    _validar_csrf()
    session.pop("usuario_id", None)
    flash("Sesión cerrada. Puedes entrar con otro usuario.", "info")
    return redirect(url_for("vistas.registro"))


@bp_vistas.post("/interacciones/<tipo>/<int:juego_id>")
def interaccion(tipo: str, juego_id: int):
    redireccion = _requiere_usuario()
    if redireccion:
        return redireccion
    _validar_csrf()

    calificacion_raw = request.form.get("calificacion")
    try:
        calificacion = (
            float(calificacion_raw) if calificacion_raw not in (None, "") else None
        )
    except ValueError:
        flash("La calificación debe ser un número entre 1 y 5.", "error")
        return redirect(_destino_seguro(request.form.get("next"), url_for("vistas.index")))

    try:
        resultado = recomendador.registrar_interaccion(
            g.usuario["id"],
            juego_id,
            tipo,
            calificacion,
        )
    except (ValueError, LookupError) as exc:
        flash(str(exc), "error")
        return redirect(_destino_seguro(request.form.get("next"), url_for("vistas.index")))

    etiqueta = ETIQUETAS_ACCION.get(tipo, tipo)
    if resultado["actualizado"]:
        flash(
            f"{etiqueta}: {resultado['calificacion']:.1f} ★ — {resultado['motivo']}",
            "exito",
        )
    else:
        flash(resultado["motivo"], "aviso")

    return redirect(_destino_seguro(request.form.get("next"), url_for("vistas.index")))


@bp_vistas.get("/juego/<int:juego_id>")
def juego(juego_id: int):
    redireccion = _requiere_usuario()
    if redireccion:
        return redireccion

    detalle = recomendador.obtener_juego(juego_id, usuario_id=g.usuario["id"])
    if detalle is None:
        abort(404, description="El juego solicitado no existe.")

    return render_template(
        "juego.html",
        juego=detalle,
        usuario=g.usuario,
        volver=_destino_seguro(request.args.get("next"), url_for("vistas.index")),
    )


@bp_vistas.get("/explicacion")
def explicacion():
    redireccion = _requiere_usuario()
    if redireccion:
        return redireccion

    return render_template(
        "explicacion.html",
        usuario=g.usuario,
        explicacion=recomendador.obtener_explicacion(g.usuario["id"]),
    )


@bp_vistas.get("/acerca")
def acerca():
    return render_template("acerca.html")
